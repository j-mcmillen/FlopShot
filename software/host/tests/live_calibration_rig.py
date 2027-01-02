"""The rig of the live calibration tests (issue #411; capture-app-design.md section 16.1).

A synthetic session is played through the app core, with the simulated controller in the process
and the test cameras. The live analysis gets ``calibration="real"``: it uses the STORED
calibration files of a temporary data root, not the synthetic calibration of the player. Then
``flopshot-analyse --calibration real`` runs on a copy of the same session, and the tests compare
the two results of each record.

How the stored files are made:

- the camera calibration: ``camera_result`` gives the exact values of the synthetic rig (the
  object ``rig`` of the first ``truth.json``) as a ``CalibrationResult`` file, and
  ``make_store`` keeps it with ``save_camera_calibration`` in ``<data root>/calibrations``;
- the session calibration: the calibration flow of the app. The step ``Calibrate`` gives frames of
  the fixture at the geometry of the session (``flopshot.synth.replay``) to the core command
  ``RunSessionCalibration``. The fixture solver solves them, and the core writes the files into
  the session folder.

Only this test code reads ``truth.json``. ``replay`` removes it from the copy, thus the replay
tool cannot use it.

``play`` does its steps in sequence. A ``Shot`` step plays the next record of the source with the
command ``ManualTrigger`` (the strobe is never armed) and waits for the live result. Thus a
calibration step between two shots is always between these two shots, on a slow computer too.
"""

from __future__ import annotations

import dataclasses
import json
import shutil
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from integration_rig import Events
from test_core_safety import is_arm_command

from flopshot.analysis import cli as analyse_cli
from flopshot.calibration.result import CalibrationResult
from flopshot.calibration.store import calibration_root_for, save_camera_calibration
from flopshot.core import analysis as live_module
from flopshot.core import calibration as core_calibration
from flopshot.core import commands as cmd
from flopshot.core import core as core_module
from flopshot.core import outputs as out
from flopshot.core.app import CaptureApp, SessionParams
from flopshot.link.transport import TcpTransport
from flopshot.runner.play import TruthWriter, played_params
from flopshot.runner.simulate import make_sim_setup
from flopshot.sim.play import SessionPlayer, load_source
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.camcal import exact_result
from flopshot.synth.cli import full_swing_session
from flopshot.synth.cli import main as synth_main
from flopshot.synth.objects import (
    BackgroundOptions,
    SceneOptions,
    make_background,
    make_fixture,
    record_spec,
    render_calibration_frames,
)
from flopshot.synth.objects.fixture import DEFAULT_FIXTURE_DEFINITION
from flopshot.synth.replay import calibration_frames, replay_scene
from flopshot.synth.session import write_session
from flopshot.synth.sets.build import moved_geometry
from flopshot.synth.truth import read_truth

#: The longest wait for one step (a loaded computer).
WAIT_S = 60.0
#: The turn of the unit between the two shots of ``make_moved_source``.
MOVED_DEG = 1.0


# ---------------------------------------------------------------- the source and the store


def make_source(folder: Path) -> Path:
    """The ``ci`` session of the set full-driver at 0.6 m (320 x 200, two shots)."""
    args = ["sets", str(folder), "--size", "ci", "--set", "full-driver", "--distance", "0.6"]
    assert synth_main([*args, "--profile", "study"]) == 0
    (session,) = (folder / "study" / "full-driver" / "0.60m").iterdir()
    return session


def make_moved_source(folder: Path) -> Path:
    """Two shots with a background (640 x 400: the movement check finds no background region in
    320 x 200). The unit turns by ``MOVED_DEG`` between them."""
    options = SceneOptions(background=BackgroundOptions())
    spec = full_swing_session(seed=7, shots=2, scale=0.5, objects=options, unit="study")
    second = spec.items[1]
    moved = record_spec(
        second.shot,
        second.pattern,
        options,
        rig=spec.rig,
        geometry=moved_geometry(spec.geometry, "turn", MOVED_DEG),
        club=second.club,
        player=second.player,
    )
    return write_session(dataclasses.replace(spec, items=(spec.items[0], moved)), folder).folder


def _first_truth(source: Path) -> dict[str, Any]:
    return read_truth(source / "records" / "0001_shot")


def camera_result(source: Path, *, rotation: Mapping[str, int] | None = None) -> CalibrationResult:
    """The camera calibration file with the exact values of the rig of ``source``.
    ``rotation``: the rotation of the images of each camera (default: 0, as the frames)."""
    rig = replay_scene(_first_truth(source)).rig
    result: CalibrationResult = exact_result(
        synthetic_camera_calibration(rig), rotation=dict(rotation) if rotation else None
    )
    return result


def changed_camera_result(result: CalibrationResult, focal: float = 1.002) -> CalibrationResult:
    """Another camera calibration (another identifier): the focal lengths times ``focal``."""
    cameras = {
        c: dataclasses.replace(lens, fx_px=lens.fx_px * focal, fy_px=lens.fy_px * focal)
        for c, lens in result.cameras.items()
    }
    return dataclasses.replace(result, cameras=cameras).with_identifier()


def make_store(data_root: Path, camera: CalibrationResult | None) -> Path:
    """The calibration store of ``data_root``: the fixture definition and, if given, the
    active camera calibration."""
    root = calibration_root_for(data_root)
    root.mkdir(parents=True, exist_ok=True)
    (root / "fixture.json").write_text(json.dumps(DEFAULT_FIXTURE_DEFINITION), encoding="utf-8")
    if camera is not None:
        save_camera_calibration(camera, root, active=True)
    return root


def turned_calibration_images(source: Path, turn_deg: float) -> dict[str, np.ndarray]:
    """One pair of calibration frames with the unit turned ``turn_deg``: another aim."""
    scene = replay_scene(_first_truth(source))
    geometry = moved_geometry(scene.geometry, "turn", turn_deg)
    (frame,) = calibration_frames(dataclasses.replace(scene, geometry=geometry))
    return dict(frame.images)


def background_calibration_images(source: Path) -> dict[str, np.ndarray]:
    """One pair of calibration frames with the background of ``make_moved_source`` (the frames
    of the player have none): the reference images of the movement check."""
    scene = replay_scene(_first_truth(source))
    (frame,) = render_calibration_frames(
        make_fixture(scene.geometry),
        scene.rig,
        first_us=0,
        frames=1,
        seed=scene.seed,
        mat=scene.mat,
        strobe=scene.strobe,
        extra=(make_background(scene.geometry, BackgroundOptions()),),
    )
    return dict(frame.images)


# ---------------------------------------------------------------- the steps of a play


@dataclass(frozen=True)
class Shot:
    """Play the next record of the source and wait for its live result."""


@dataclass(frozen=True)
class Calibrate:
    """Do a session calibration with the flow of the app. ``turn_deg``: the frames show a unit
    that is turned by this angle (0: the geometry of the session). ``fail``: without a
    fixture definition, thus the result has the status ``fail``. ``background``: the frames of
    ``background_calibration_images``."""

    turn_deg: float = 0.0
    fail: bool = False
    background: bool = False


@dataclass(frozen=True)
class StoreCamera:
    """Keep a camera calibration in the store during the session and make it active, as the
    calibration window does. ``solves_again``: the app then solves the session calibration
    again; wait for its result."""

    result: CalibrationResult
    solves_again: bool = False


@dataclass(frozen=True)
class Turn:
    """``SetCameraRotation`` during the session (issue #556), with the strobe not armed."""

    camera: str
    rotation: int


Step = Shot | Calibrate | StoreCamera | Turn


@dataclass
class Played:
    """A played session. ``live``: record number to its live ``analysis.json``.
    ``calibrations``: record number to ``LiveWrite.calibration``. ``session_calibrations``: the
    identifiers of the ``Calibrate`` steps, in sequence. ``solved_again``: those of the
    ``StoreCamera`` steps with ``solves_again``."""

    folder: Path
    events: Events
    live: dict[int, dict[str, Any]] = field(default_factory=dict)
    calibrations: dict[int, Any] = field(default_factory=dict)
    session_calibrations: list[str] = field(default_factory=list)
    solved_again: list[str] = field(default_factory=list)
    end_errors: list[str] = field(default_factory=list)

    @property
    def modes(self) -> list[str]:
        """The modes of the events ``LiveCalibrationStatus``, in sequence, without "unknown"
        and without a repeat."""
        found: list[str] = []
        for event in self.events.of(out.LiveCalibrationStatus):
            if event.mode != "unknown" and (not found or found[-1] != event.mode):
                found.append(event.mode)
        return found


def _live_class(calibration: str, played: Played) -> type[live_module.LiveAnalysis]:
    """``LiveAnalysis`` with the calibration choice of the test. The app has no option for it:
    the core makes the object itself. The class also keeps each ``LiveWrite.calibration``."""

    class RigLiveAnalysis(live_module.LiveAnalysis):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            submit = kwargs["submit_write"]

            def submit_write(fn: Any, *, name: str) -> None:
                def write() -> Any:
                    value = fn()
                    if isinstance(value, live_module.LiveWrite):
                        played.calibrations[value.number] = value.calibration
                    return value

                submit(write, name=name)

            kwargs.update(submit_write=submit_write, calibration=calibration)
            super().__init__(*args, **kwargs)

    return RigLiveAnalysis


def play(
    source: Path,
    data_root: Path,
    steps: Sequence[Step],
    *,
    calibration: str,
    linked_id: str | None = None,
    movement_delay_s: float = 0.0,
) -> Played:
    """Play ``source`` into a new session in ``data_root``. ``calibration``: the choice of the
    live analysis. ``linked_id``: the session names this camera calibration from its start
    (``calibration_id`` of ``session.json``), as a session that the app linked before.
    ``movement_delay_s``: each movement check of the core takes at least this time, thus an
    analysis that does not wait for it always comes before ``movement.json``."""
    player = SessionPlayer(load_source(source), every_s=3600.0, watch=False)
    params = played_params(SessionParams("played", data_root, players=["Synth"]), player)
    if linked_id is not None:
        extra = {**params.extra, "calibration_id": linked_id, "calibration_ids": [linked_id]}
        params = dataclasses.replace(params, extra=extra)
    events = Events()
    played = Played(Path(), events)
    truth_writer = TruthWriter(player)
    sim = make_sim_setup(seed=5, player=player)
    sim.server.controller.settings["lockout_ms"] = 100
    app = CaptureApp(
        params,
        TcpTransport("127.0.0.1", sim.server.port),
        sim.cameras,
        listeners=[events, truth_writer],
        link_options={"reconnect_s": 0.2},
        live_analysis=True,
    )
    truth_writer.bind(app)
    real_check = core_calibration.check_movement

    def slow_check(*args: Any, **kwargs: Any) -> Any:
        time.sleep(movement_delay_s)
        return real_check(*args, **kwargs)

    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(core_module, "LiveAnalysis", _live_class(calibration, played))
            patch.setattr(core_calibration, "check_movement", slow_check)
            app.start()
            assert app.session is not None
            played.folder = app.session.folder
            events.wait(out.LinkStatus, pred=lambda e: e.ready, timeout=WAIT_S)
            events.wait(
                out.ArmState,
                pred=lambda e: e.state != "stopped" and not e.unconfirmed,
                timeout=WAIT_S,
            )
            events.wait(out.CameraStatus, 2, pred=lambda e: e.connected, timeout=WAIT_S)
            sim.server.controller.test_ready()
            for step in steps:
                _do(step, source, app, sim, played)
    finally:
        app.end()
        sim.close()
    played.end_errors = list(app.end_errors)
    assert not [ln for ln in sim.server.controller.lines_received if is_arm_command(ln)]
    for path in sorted(played.folder.glob("records/*_shot/analysis.json")):
        obj = json.loads(path.read_text(encoding="utf-8"))
        played.live[obj["record"]] = obj
    return played


def _do(step: Step, source: Path, app: CaptureApp, sim: Any, played: Played) -> None:
    events = played.events
    if isinstance(step, Shot):
        n = len(events.of(out.AnalysisWritten)) + 1
        app.command(cmd.ManualTrigger())
        events.wait(out.AnalysisWritten, n, timeout=WAIT_S)
        sim.server.controller.test_ready()
    elif isinstance(step, Turn):
        app.command(cmd.StopController())
        n = len(events.of(out.CameraRotationChanged))
        deadline = time.monotonic() + WAIT_S
        while not (answers := events.of(out.CameraRotationChanged)[n:]) or not answers[-1].ok:
            assert time.monotonic() < deadline, answers
            app.command(cmd.SetCameraRotation(step.camera, step.rotation))  # type: ignore[arg-type]
            time.sleep(0.3)
        assert app.writer is not None and app.writer.wait_idle(WAIT_S)  # session.json
        sim.server.controller.test_ready()
    elif isinstance(step, StoreCamera):
        save_camera_calibration(step.result, calibration_root_for(app.params.data_root))
        app.command(cmd.ReloadCameraCalibration())
        events.wait(
            out.CalibrationStatusEvent,
            timeout=WAIT_S,
            pred=lambda e: e.camera_calibration_id == step.result.calibration_id,
        )
        if step.solves_again:
            before = {*played.session_calibrations, *played.solved_again}
            found = _new_session_calibration(events, before)
            assert found.status != "fail", found
            played.solved_again.append(found.session_calibration_id)
        assert app.writer is not None and app.writer.wait_idle(WAIT_S)  # session.json
    else:
        if step.background:
            images = background_calibration_images(source)
        else:
            images = turned_calibration_images(source, step.turn_deg)
        before = {*played.session_calibrations, *played.solved_again}
        app.command(
            cmd.RunSessionCalibration(
                fixture_path=str(played.folder / "no-fixture.json") if step.fail else None,
                frames_a=(images["a"],),
                frames_b=(images["b"],),
            )
        )
        found = _new_session_calibration(events, before)
        assert (found.status == "fail") is step.fail, found
        played.session_calibrations.append(found.session_calibration_id)
        app.command(cmd.SetSessionCalibrationState(False))
        events.wait(
            out.CalibrationStatusEvent,
            len(played.session_calibrations),
            timeout=WAIT_S,
            pred=lambda e: e.text == "Session calibration idle.",
        )
        # The state stopped the arm: this rig has no ball gate (issue #614).
        sim.server.controller.test_ready()
        assert app.writer is not None and app.writer.wait_idle(WAIT_S)  # session.json


def _new_session_calibration(events: Events, before: set[str]) -> out.CalibrationStatusEvent:
    """Wait for the result of a session calibration that is not in ``before``."""
    return events.wait(
        out.CalibrationStatusEvent,
        timeout=WAIT_S,
        pred=lambda e: (
            e.session_calibration_id is not None and e.session_calibration_id not in before
        ),
    )[-1]


# ---------------------------------------------------------------- the replay and the comparison


def replay(
    played: Played, target: Path, calibration: str, *extra: str
) -> dict[int, dict[str, Any]]:
    """``flopshot-analyse --calibration <calibration>`` on a copy of the data root (the session
    and the calibration store) in ``target``. The copy has no live result and no ``truth.json``.
    ``extra``: more arguments. Returns record number to ``analysis.json``."""
    shutil.copytree(
        played.folder.parent,
        target,
        ignore=shutil.ignore_patterns("analysis*.json", "truth.json", "*.lock"),
    )
    folder = target / played.folder.name
    analyse_cli.main([str(folder), "--calibration", calibration, *extra])
    results = {}
    for path in sorted(folder.glob("records/*_shot/analysis.json")):
        obj = json.loads(path.read_text(encoding="utf-8"))
        assert obj["origin"] == "replay"
        results[obj["record"]] = obj
    return results


#: The fields of ``analysis.json`` that differ by design between a live result and a replay of
#: the same record: who made it and when.
DIFFERENT_BY_DESIGN = ("origin", "run", "created_utc", "times")


def comparable(obj: Mapping[str, Any]) -> dict[str, Any]:
    """The part of a result that must be equal, with no tolerance: ALL fields but
    ``DIFFERENT_BY_DESIGN``. Thus the shot values with their uncertainty, status and method,
    the calibration identifiers, the cameras, the flags, the causes and the versions."""
    return {k: v for k, v in obj.items() if k not in DIFFERENT_BY_DESIGN}


def flags(obj: Mapping[str, Any]) -> set[str]:
    return {f["name"] for f in obj["quality"]["flags"]}


def record_rotation(folder: Path, number: int) -> dict[str, int]:
    """The rotation of each camera in the settings of the record."""
    (path,) = folder.glob(f"records/{number:04d}_*/shot.json")
    cameras = json.loads(path.read_text(encoding="utf-8"))["settings"]["cameras"]
    return {c: s["rotation"] for c, s in cameras.items()}
