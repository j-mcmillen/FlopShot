"""The complete session calibration in stream mode (issues #79 and #527): the real core with its
threads, the real tee watcher and the real fixture solver, the simulated controller and the test
cameras of ``make_sim_setup(stream=...)``. The user arms with the Ready key.

The picture of the fixture is synthetic (``flopshot.synth.replay``), at the full size: the fixture
of the example definition at 0.6 m. The test cameras give stream frames all the time; the
calibration flashes of the simulated controller light the picture, and one sequence is in one or two
frames. The simulated controller is not the firmware, and it gives calibration frames without
shutter signals, as the trial of issue #527 with the real cameras.
"""

from __future__ import annotations

import contextlib
import functools
import json
import math
import os
import re
import time
import warnings
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from core_rig import tee_problems
from integration_rig import Events, start_app, usual_switch_interval  # noqa: F401
from test_calibration_calframes import SYNC, SYNC_BACK
from test_calibration_integration import _write_test_fixture
from test_core_arm_sim import push_ready
from test_core_safety import is_arm_command
from test_tee_integration import _sent
from test_tee_integration import _wait as _wait_for

from flopshot.calibration.store import save_camera_calibration
from flopshot.cameras.test_layer import STREAM_KEPT_FRAMES, ReaderFrames, TestCameraLayer
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import CaptureApp
from flopshot.core.frame_pictures import grey_picture
from flopshot.runner.simulate import SimSetup, make_sim_setup
from flopshot.sim.play import load_source
from flopshot.sim.stream import StreamShutters
from flopshot.storage.model import FrameRecord
from flopshot.storage.reader import load_frame_image
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.camcal import exact_result
from flopshot.synth.cli import main as synth_main
from flopshot.synth.objects.watch import WatchSettings
from flopshot.synth.replay import ReplayScene, calibration_frames, replay_scene, watch_images
from flopshot.teewatch.types import TeeWatchConfig, TeeZone

pytestmark = pytest.mark.usefixtures("usual_switch_interval")

CALFRAMES = "calframes 8"
#: The limits of ``test_fixture_solver_study_arrangement_limits``.
LIMIT_DEG = 0.1
LIMIT_MM = 5.0
Images = dict[str, np.ndarray]
#: Lost frames: the camera, and the first and the last time (``time.perf_counter_ns``).
type Loss = tuple[str, int, int]
#: The limit of each wait for an event or a state. It is only for a fault: a busy computer needs
#: more than 20 s for the pictures and the solve job of one session calibration.
LIMIT_S = 60.0
#: The number of tries of a test in which the test cameras lost calibration pictures.
TRIES = 3
#: The watch flashes light the mat, but they do not show the fixture (a test of the fixture in the
#: watch flashes sets its own picture). Without a picture, ``StreamScene`` gives 0.2 of the light of
#: the fixture: less than 1 grey level above the dark frames, which the app does not see as light
#: (``WATCH_LIGHT_MIN``). The health check then stops the strobe after 4 s of watch flashes ("Watch
#: flash not seen"): a test passed only if it ended before that time (issue #636).
WATCH_LEVEL = 8
#: Slower than the real cameras (8 ms), for the computer of the tests: a sequence of 10.5 ms is in
#: one or two exposures.
SHUTTERS = StreamShutters(
    period_us=15_000, exposure_us=14_300, phase_us={"a": 1000, "b": 8500}, delay_us=30_000
)


def _wait(cond: Callable[[], Any], what: str) -> None:
    _wait_for(cond, LIMIT_S, what)


@dataclass(frozen=True)
class Source:
    """A synthetic shot, and the fixture at the place of its ball."""

    truth: dict[str, Any]
    scene: ReplayScene
    fixture: Images


@pytest.fixture(scope="module")
def source(tmp_path_factory: pytest.TempPathFactory) -> Source:
    out_dir = tmp_path_factory.mktemp("sets")
    args = ["sets", str(out_dir), "--size", "ci", "--set", "full-driver", "--distance", "0.6"]
    assert synth_main([*args, "--scale", "1.0", "--count", "1"]) == 0
    (folder,) = (out_dir / "study" / "full-driver" / "0.60m").iterdir()
    truth = load_source(folder).records[0].truth
    assert truth is not None
    scene = replay_scene(truth)
    (frame,) = calibration_frames(scene)
    return Source(truth, scene, dict(frame.images))


@dataclass
class Rig:
    s: SimSetup
    source: Source
    app: CaptureApp
    events: Events
    #: The cameras that see no flash.
    dark: str = ""
    ended: bool = False

    @property
    def ctl(self) -> Any:
        return self.s.server.controller

    @property
    def cal(self) -> Any:
        assert self.app.core is not None
        return self.app.core.calibration

    def arm(self) -> None:
        """The Ready key, with the ball gate closed. The records of the arm can come before the
        result of the arm command: only after it, the app knows that the tee watcher operates."""
        push_ready(self.app)
        _wait(lambda: self.ctl.armed and self.app.core.arm.controller == "armed", what="the arm")
        tee = self.app.core.tee
        _wait(lambda: tee.active and tee.gate == "closed", what="the closed gate")

    def synced(self) -> None:
        """``camera_sync`` of the controller stays that of the session in stream mode."""
        assert self.ctl.settings["camera_sync"] == "delay"

    def tee_watch(self, on: bool) -> None:
        ball = self.source.truth["ball_at_rest"]["cameras"]
        zones = {c: TeeZone(ball[c]["x"], ball[c]["y"], 30.0) for c in ("a", "b")}
        self.app.command(cmd.SetTeeWatch(on, TeeWatchConfig(zones=zones)))  # type: ignore[arg-type]
        self.events.wait(out.TeeEvent, pred=lambda e: e.enabled is on, timeout=LIMIT_S)

    def run(self) -> None:
        self.app.command(cmd.RunSessionCalibration(level_reference="mat"))

    def end(self) -> None:
        if not self.ended:
            self.ended = True
            self.app.end()

    def folder(self) -> Path:
        assert self.app.session is not None
        return self.app.session.folder

    def record(self, number: int) -> dict[str, Any]:
        path = self.folder() / "calibrations" / f"{number:04d}_calibration" / "calibration.json"
        _wait(path.is_file, what=f"calibration record {number}")
        return json.loads(path.read_text("utf-8"))

    def results(self, n: int = 1) -> list[Any]:
        """``n`` events with the result of a solve job."""
        return self.events.wait(
            out.CalibrationStatusEvent,
            n,
            timeout=LIMIT_S,
            pred=lambda e: e.text.startswith("Session calibration ok ("),
        )

    def message(self, text: str) -> str:
        """The first message for the user that has ``text``."""
        return self.events.wait(out.Message, pred=lambda e: text in e.text, timeout=LIMIT_S)[0].text

    def arm_lines(self) -> list[str]:
        """The commands that arm, extend, open the gate or flash (after the end of the app)."""
        return [c for c in _sent(self.app) if is_arm_command(c)]


@dataclass
class Start:
    """Starts a rig in a new data folder."""

    tmp_path: Path
    source: Source
    made: list[Rig] = field(default_factory=list)
    starts: int = 0
    #: The frames that the test cameras lost since the last start.
    lost: Counter[str] = field(default_factory=Counter)
    #: The camera, and the due times of the first and the last frame, of each such loss.
    losses: list[Loss] = field(default_factory=list)

    def __call__(
        self, proto: int = 9, *, tee_watch: bool = True, dark: str = "", rotation: int | None = None
    ) -> Rig:
        self.starts += 1
        root = self.tmp_path / f"start{self.starts}"
        root.mkdir()
        s = _setup(self.source, proto, dark, rotation)
        self.lost, self.losses = Counter(), []
        for camera, layer in s.layers.items():
            count_lost_frames(camera, layer, self.lost, self.losses)
        try:
            _store(root, self.source, rotation or 0)
            app, events = start_app(root, s)
        except BaseException:
            s.close()
            raise
        rig = Rig(s, self.source, app, events, dark)
        self.made.append(rig)
        if tee_watch:
            rig.tee_watch(True)
        return rig

    def end(self) -> None:
        for rig in self.made:
            rig.end()
            rig.s.close()
        self.made.clear()


def count_lost_frames(
    camera: str, layer: TestCameraLayer, lost: Counter[str], losses: list[Loss]
) -> None:
    """Count the frames that a test camera loses: its thread was late by more than
    ``STREAM_KEPT_FRAMES`` frames, as the thread of a real camera on a busy computer. A loss starts
    with the frame that the thread takes too late: the app possibly does not wait for it."""
    consume = layer._consume

    def counted(now: int) -> object:
        before, due = layer._lost, layer._next_ns
        tag = consume(now)
        if layer._lost > before:
            lost[camera] += layer._lost - before
            losses.append((camera, due, layer._next_ns - 1))
        return tag

    layer._consume = counted  # type: ignore[method-assign]


def lost_pictures(rig: Rig, losses: list[Loss]) -> str:
    """The good pictures that the app does not have because a test camera lost frames, as a text.
    Empty: no picture is missing, or a lost frame is not the cause of each missing picture.

    The app tells "Good pictures: " when a camera has fewer than 8, and the calibration record tells
    which ones. A lost frame can be the cause only if the same camera lost it in the time in which
    the app looks for this picture: from the camera trigger of the calibration frame to
    ``stream_delay_max_ms`` after its last flash. A camera with no light is not examined."""
    clock, core = rig.ctl.clock, rig.app.core
    assert core is not None
    delay_us = core.config.stream_delay_max_ms * 1000
    found = []
    for message in rig.events.of(out.Message, lambda e: "Good pictures: " in e.text):
        number = re.match(r"Session calibration #(\d+)", message.text)
        assert number is not None, message.text
        cameras = rig.record(int(number[1]))["cameras"]
        for camera in sorted({"a", "b"} - set(rig.dark)):
            frames = {f["frame"]: f for f in cameras[camera]["frames"]}
            for k in range(8):
                frame = frames.get(k)
                if frame is not None and frame["status"] == "ok":
                    continue
                if frame is None or frame["trigger_us"] is None or not frame["flash_us"]:
                    return ""  # the controller gave no flashes
                start = clock.to_perf_ns(frame["trigger_us"])
                end = clock.to_perf_ns(frame["flash_us"][-1] + round(delay_us))
                if not any(c == camera and t0 <= end and t1 >= start for c, t0, t1 in losses):
                    return ""
                found.append(f"{k} of camera {camera.upper()}")
    return ", ".join(found)


def tell_on_github(text: str) -> None:
    """One line in the summary of the job on GitHub. Elsewhere, this writes nothing."""
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with contextlib.suppress(OSError), open(path, "a", encoding="utf-8") as summary:
            summary.write(f"- {' '.join(text.split())}\n")


type Body[**P] = Callable[P, None]


def lost_frames[**P](tries: int) -> Callable[[Body[P]], Body[P]]:
    """For a test with calibration frames: tell in a failure that the test cameras lost frames, and
    do the test again in a new session if this took calibration pictures from the app (issue #636).

    A test camera whose thread is late on a busy computer loses frames, as a real camera. If the
    light of a calibration frame is in them, the app correctly tells that it has fewer good
    pictures, and the test cannot examine the rest.

    A failure starts a new try only if all of these are true:

    - the app told "Good pictures: ", and a camera that sees the flashes has fewer than 8;
    - for each missing picture of these cameras, the same camera lost frames in the time in which
      the app looks for this picture (``lost_pictures``);
    - the app did not send ``ball present``, the command that opens the ball gate;
    - it was not the last try.

    All other failures are failures at once, also if the cameras lost frames at another time. The
    code does not examine which check of the test failed. Each new try gives a warning, and a line
    in the summary of the job on GitHub. ``tries`` 1: only the text, for a test that does not need
    each calibration picture."""

    def decorate(test: Body[P]) -> Body[P]:
        @functools.wraps(test)
        def run(*args: P.args, **kwargs: P.kwargs) -> None:
            start = kwargs["start"]
            assert isinstance(start, Start)
            for n in range(1, tries + 1):
                try:
                    return test(*args, **kwargs)
                except (AssertionError, pytest.fail.Exception) as exc:
                    if not start.made or not start.losses:
                        raise
                    late_ms = STREAM_KEPT_FRAMES * SHUTTERS.period_us / 1000
                    text = (
                        f"Try {n} of {tries}: the test cameras lost frames ({dict(+start.lost)}). "
                        f"Their threads were more than {late_ms:.0f} ms late: the computer is too "
                        "busy for this test, or the app stops the threads of the cameras."
                    )
                    exc.add_note(text)
                    rig = start.made[-1]
                    try:
                        pictures = lost_pictures(rig, list(start.losses))
                    except Exception as error:  # the failure of the test is the important one
                        exc.add_note(f"The calibration record cannot be examined: {error!r}")
                        raise exc from None
                    if not pictures:
                        exc.add_note(
                            "No new try: no calibration picture is missing, or the lost frames are "
                            "not the cause of each missing one."
                        )
                        raise
                    pictures = f"This took calibration pictures from the app: {pictures}."
                    exc.add_note(pictures)
                    if n == tries or "ball present" in _sent(rig.app):
                        raise
                    text = f"{text} {pictures} The test starts again."
                    warnings.warn(text, stacklevel=1)
                    tell_on_github(f"{os.environ.get('PYTEST_CURRENT_TEST', '')}: {text}")
                    start.end()

        return run

    return decorate


def _store(root: Path, source: Source, rotation: int = 0) -> Path:
    """The calibration store of a data root: the exact cameras of the scene, the fixture."""
    store = root / "calibrations"
    cam = synthetic_camera_calibration(source.scene.rig, calibration_id="cam-exact")
    turns = {"a": rotation, "b": rotation}
    save_camera_calibration(exact_result(cam, rotation=turns), store, active=True)
    _write_test_fixture(store)
    return store


class TurnedCamera:
    """The scene for a camera that is mounted upside down."""

    def __init__(self, scene: Any) -> None:
        self.scene = scene
        self.description = scene.description

    def image(self, index: int, t_ns: int = 0) -> tuple[Any, Any, int, int]:
        image, *rest = self.scene.image(index, t_ns)
        return np.rot90(image, 2).copy(), *rest


def turn_cameras(s: SimSetup) -> None:
    """The cameras are upside down, and their layers turn the frames."""
    for layer in s.layers.values():
        layer.source = TurnedCamera(layer.source)
        layer.set_rotation(180)


def _setup(source: Source, proto: int, dark: str = "", rotation: int | None = None) -> SimSetup:
    """``rotation``: with the frames of the camera reader (issue #603), turned by this angle."""
    images = {c: im for c, im in source.fixture.items() if c not in dark}
    reader = None if rotation is None else ReaderFrames()
    s = make_sim_setup(
        seed=13, stream=SHUTTERS, calibration_images=images, proto=proto, reader=reader
    )
    if rotation:
        turn_cameras(s)
    assert s.stream_scenes is not None
    for camera, image in images.items():
        s.stream_scenes[camera].watch = np.full(image.shape, WATCH_LEVEL, np.uint8)
    for camera in dark:
        s.layers[camera].source.LIGHT = 0  # type: ignore[attr-defined]
    return s


@pytest.fixture
def start(tmp_path: Path, source: Source) -> Iterator[Start]:
    starts = Start(tmp_path, source)
    yield starts
    starts.end()


def _angle_deg(a: np.ndarray, b: np.ndarray) -> float:
    return math.degrees(math.acos(float(np.clip(np.dot(a, b), -1.0, 1.0))))


def _check_result(rig: Rig, result: dict[str, Any]) -> None:
    """The aim, the level, the distance and the position of the fixture against the truth."""
    truth = rig.source.scene.geometry
    assert result["status"] == "ok" and result["reasons"] == []
    r = np.asarray(result["R_unit_fixture"], dtype=float)
    t = np.asarray(result["t_unit_fixture"], dtype=float)
    assert _angle_deg(r[:, 0], truth.R_unit_fixture[:, 0]) < LIMIT_DEG  # the aim
    assert _angle_deg(r[:, 2], truth.R_unit_fixture[:, 2]) < LIMIT_DEG  # the level
    assert abs(result["distance_m"] - truth.distance_m) * 1000.0 < LIMIT_MM
    assert np.linalg.norm(t - truth.t_unit_fixture) * 1000.0 < LIMIT_MM


def _result_file(rig: Rig, record: dict[str, Any]) -> Path:
    return rig.folder() / "calibrations" / f"{record['session_calibration_id']}.json"


@pytest.mark.parametrize("rotation", [None, 180])
@lost_frames(TRIES)
def test_the_session_records_its_aim_its_level_and_its_distance(
    start: Start, rotation: int | None
) -> None:
    """The complete flow, from the Ready key to the result."""
    rig = start(rotation=rotation)
    ctl, cal, events = rig.ctl, rig.cal, rig.events
    rig.arm()
    end_us = ctl._arm_end_us
    rig.run()
    _wait(lambda: len(ctl._cal_starts) >= 2, what="calibration frame 2")
    assert cal.session_cal_active and rig.app.core.tee_may_open() != ""  # the lock
    assert ctl.settings["camera_sync"] == "delay"
    (event,) = rig.results()
    assert event.session_cal_active is True
    assert abs(event.distance_m - 0.6) * 1000.0 < LIMIT_MM
    rig.synced()
    assert ctl.armed and ctl._arm_end_us == end_us and not ctl.gate_open
    # The fixture stays on the mat: the user ends the state.
    rig.app.command(cmd.SetSessionCalibrationState(False))
    _wait(lambda: not cal.session_cal_active, what="the end of the state")
    assert events.of(out.CalibrationStatusEvent)[-1].status == "ok"
    assert tee_problems(events) == []
    rig.end()

    assert rig.arm_lines() == ["ready 300", CALFRAMES]
    sent = _sent(rig.app)
    assert sent.index(SYNC) < sent.index("ready 300") < sent.index(CALFRAMES)
    assert sent.index(CALFRAMES) < sent.index(SYNC_BACK)  # the session end
    assert sent.count(SYNC) == sent.count(SYNC_BACK) == 1 and sent[-1] == "stop"

    record = rig.record(1)
    folder = rig.folder() / "calibrations" / "0001_calibration"
    assert record["status"] == "ok" and record["error"] is None
    lines = [json.loads(ln[1:]) for ln in (folder / "link.txt").read_text("utf-8").splitlines()]
    (end,) = [r for r in lines if r["t"] == "cal" and r["ev"] == "end"]
    assert (end["frames"], end["flashes"], end["complete"]) == (8, 64, True)
    calframes = [r for r in lines if r["t"] == "calframe"]
    assert [r["frame"] for r in calframes] == list(range(8))
    assert record["format_version"] == (1 if rotation is None else 2)
    for camera in ("a", "b"):
        frames = record["cameras"][camera]["frames"]
        assert all(f.get("file_rotation", 0) == (rotation or 0) for f in frames)
        assert [f["status"] for f in frames] == ["ok"] * 8
        assert [f["trigger_us"] for f in frames] == [r["camera_us"] for r in calframes]
        assert [f["flash_us"] for f in frames] == [r["flash_us"] for r in calframes]
        assert all(f["level"] > 2 for f in frames)
        # The brightest stream frame of the sequence: half of the 8 flashes or more.
        full = rig.source.fixture[camera]
        for k in range(8):
            image = grey_picture(load_frame_image(folder, FrameRecord.from_json(frames[k])))
            assert image is not None and image.mean() > 0.7 * full.mean()
    assert record["settings"]["controller"]["camera_sync"] == "delay"

    _check_result(rig, json.loads(_result_file(rig, record).read_text("utf-8")))
    session = json.loads((rig.folder() / "session.json").read_text("utf-8"))
    (entry,) = session["session_calibrations"]
    assert entry["session_calibration_id"] == record["session_calibration_id"]
    assert entry["calibration_number"] == 1
    _check_result(rig, entry)


@pytest.mark.parametrize("rotation", [None, 0, 180])
@lost_frames(tries=1)
def test_calibration_tee_watcher_and_shot_in_one_stream_session(
    start: Start, rotation: int | None
) -> None:
    """Issue #527: no change of the camera mode and no "Leave calibration state". The watch flashes
    show the app that the fixture is gone, then a ball on the tee opens the gate."""
    rig = start(rotation=rotation)
    ctl, cal, events = rig.ctl, rig.cal, rig.events
    scenes = rig.s.stream_scenes
    assert scenes is not None

    # The pictures are made here: to make one can take longer than the time from the shot to the
    # first frames of the gone check, which then show the ball of before the shot (issue #636).
    settings = WatchSettings(watch_flash_width_us=40)
    pictures = {
        "absent": watch_images(rig.source.scene, "absent", watch=settings)[True],
        "on_tee": watch_images(rig.source.scene, "on_tee", watch=settings)[True],
    }

    def show(state: str) -> None:
        for camera, image in pictures[state].items():
            scenes[camera].watch = image

    for camera, image in rig.source.fixture.items():  # one flash: less light than the sequence
        scenes[camera].watch = (image * 0.7).astype(np.uint8)
    rig.arm()
    _wait(lambda: rig.app.core.tee.flash_ok is True, what="the light of a watch flash")
    rig.run()
    rig.results()
    time.sleep(3.0)  # the fixture stays on the mat: the state stays
    assert cal.session_cal_active and rig.app.core.tee.gate == "closed"
    show("absent")
    _wait(lambda: not cal.session_cal_active, what="the end of the state")
    time.sleep(1.0)
    assert not ctl.gate_open  # an empty mat
    show("on_tee")
    _wait(lambda: ctl.gate_open, what="the open gate")
    assert ctl.inject_shot("radar")
    show("absent")
    (done,) = events.wait(out.RecordCompleted, pred=lambda e: e.kind == "shot", timeout=LIMIT_S)
    gone = events.wait(
        out.LabelsChanged,
        pred=lambda e: e.labels.tee is not None and e.labels.tee.gone,
        timeout=LIMIT_S,
    )[0]
    assert gone.labels.tee.gone == "gone", gone.labels.tee.gone_reason
    assert not gone.labels.false_trigger
    assert tee_problems(events) == []
    results = {r["name"]: r for r in done.record.checks["results"]}
    assert results["flashes_in_exposure"]["pass"]
    assert done.record.controller_record["flash_us"] != []
    assert done.record.tee.gate == "open" and done.record.tee.lit is True
    for cam in done.record.cameras.values():
        clock = {None: {None}, 0: {"frame_clock"}, 180: {"frame_clock"}}[rotation]
        assert {f.frame_time_source for f in cam.frames} == clock
        # The last watch flash before the shot can be in the window: light without a flash.
        assert cam.stream.delay_source == "light" and cam.stream.flash_without_light == 0
    rig.end()
    # One arm of the user for all of it (after the shot comes the usual new arm time).
    lines = [c for c in rig.arm_lines() if c != "ball present"]
    assert lines == ["ready 300", CALFRAMES, "ready auto 300"]


@pytest.mark.parametrize("light", [0.1, 0.2, 0.3])
@lost_frames(tries=1)
def test_a_fixture_in_dim_watch_light_keeps_the_gate_closed(start: Start, light: float) -> None:
    """Review of pull request 529: the ball finder does not find the fixture in dim watch flashes.
    With 0.2 of the light, the state ended and the ball gate opened with the fixture on the mat."""
    rig = start()
    scenes = rig.s.stream_scenes
    assert scenes is not None
    for camera, image in rig.source.fixture.items():  # + 4: for the search of the lit frame
        scenes[camera].watch = (image * light + 4.0).clip(0, 255).astype(np.uint8)
    rig.arm()
    _wait(lambda: rig.app.core.tee.flash_ok is True, what="the light of a watch flash")
    rig.run()
    rig.results()
    end = time.monotonic() + 5.0
    while time.monotonic() < end:
        assert rig.cal.session_cal_active and not rig.ctl.gate_open
        time.sleep(0.02)
    rig.end()
    assert "ball present" not in _sent(rig.app)


@lost_frames(TRIES)
def test_a_camera_with_no_light(start: Start) -> None:
    """The flashes of the controller are complete, but camera B sees none of them."""
    rig = start(dark="b")
    rig.arm()
    rig.run()
    text = rig.message("Session calibration #1 not done: ")
    assert "Good pictures: 8 of 8 of camera A, 0 of 8 of camera B." in text
    assert "Each camera needs 4 or more." in text
    rig.synced()
    rig.end()
    record = rig.record(1)
    assert record["status"] == "partial"
    assert [record["cameras"][c]["status"] for c in ("a", "b")] == ["ok", "missing"]
    assert not _result_file(rig, record).exists()


@lost_frames(TRIES)
def test_the_app_refuses_camera_sync_strobe(start: Start) -> None:
    """Issue #527: with ``strobe`` the controller gives no flash for cameras in stream mode."""
    rig = start()
    rig.arm()
    rig.app.command(cmd.ChangeSetting("camera_sync", "strobe"))
    assert "With 'strobe' the strobe gives no flash." in rig.message("camera_sync not changed.")
    rig.run()
    rig.results()
    rig.synced()


@lost_frames(TRIES)
def test_stop_ends_the_frames_and_the_next_arm_calibrates(start: Start) -> None:
    rig = start()
    ctl = rig.ctl
    rig.arm()
    rig.run()
    _wait(lambda: len(ctl._cal_starts) >= 2, what="calibration frame 2")
    rig.app.command(cmd.Stop())
    text = rig.message("Session calibration #1 not done: ")
    assert "the strobe was stopped (Stop)." in text
    _wait(lambda: not ctl.armed and ctl._cal is None, what="disarmed")
    rig.synced()
    first = len(ctl._cal_starts)
    assert 1 <= first < 8
    record = rig.record(1)
    assert record["status"] in ("partial", "failed") and "stopped" in record["error"]
    assert not _result_file(rig, record).exists() and rig.cal.solve_result is None

    # The next arm: 8 more frames (less than 16 in 60 s with those of the first command).
    rig.arm()
    rig.run()
    (result,) = rig.results()
    assert len(ctl._cal_starts) == first + 8
    assert rig.record(2)["status"] == "ok"
    rig.end()
    assert rig.arm_lines() == ["ready 300", CALFRAMES, "ready 300", CALFRAMES]
    sent = _sent(rig.app)
    k = sent.index(CALFRAMES)
    # The first arm command after the stop is the Ready key of the user.
    after = sent[sent.index("stop", k) :]
    assert [c for c in after if is_arm_command(c)] == ["ready 300", CALFRAMES]
    session = json.loads((rig.folder() / "session.json").read_text("utf-8"))
    (entry,) = session["session_calibrations"]
    assert entry["session_calibration_id"] == result.session_calibration_id
    assert entry["calibration_number"] == 2


def test_the_session_end_during_the_frames_sets_camera_sync_back(start: Start) -> None:
    rig = start()
    rig.arm()
    rig.run()
    _wait(lambda: len(rig.ctl._cal_starts) >= 1, what="frame 0")
    rig.end()
    assert rig.ctl.settings["camera_sync"] == "strobe" and not rig.ctl.armed
    sent = _sent(rig.app)
    k = sent.index(SYNC_BACK)
    assert sent[k - 1] == "stop" and sent[-1] == "stop"


@lost_frames(TRIES)
def test_the_controller_refuses_the_third_command_in_60_s(start: Start) -> None:
    """16 calibration frames in each 60 s (rule R14): the user gets the text of the controller,
    and the app does not send the command again."""
    rig = start()
    rig.arm()
    for n in (1, 2):
        rig.run()
        rig.results(n)
    rig.run()
    text = rig.message("Session calibration #3 not done: ")
    assert "No more calibration frames are permitted in this 60 s (16 in each 60 s)." in text
    assert len(rig.ctl._cal_starts) == 16
    assert rig.ctl.armed and rig.cal.session_cal_active and not rig.ctl.gate_open
    rig.synced()
    assert rig.cal._run is None
    assert rig.events.of(out.CalibrationStatusEvent)[-1].status == "ok"  # the result of #2
    rig.end()
    assert rig.arm_lines() == ["ready 300", CALFRAMES, CALFRAMES, CALFRAMES]
    assert [rig.record(n)["status"] for n in (1, 2, 3)] == ["ok", "ok", "failed"]


@pytest.mark.parametrize(
    ("case", "text", "arm"),
    [
        ("no arm", "the strobe is not armed. Arm the strobe (Ready key)", []),
        ("old firmware", "needs the controller firmware 0.8.0 or later", ["ready 300"]),
        ("no tee watch", "the tee watch does not operate for this arm.", ["ready 300"]),
        ("bench arm", "a bench arm has no calibration frames.", ["ready bench 300"]),
    ],
)
def test_a_refusal_sends_nothing(start: Start, case: str, text: str, arm: list[str]) -> None:
    rig = start(5 if case == "old firmware" else 9, tee_watch=case != "no tee watch")
    if case == "bench arm":
        rig.app.command(cmd.BenchArm(seconds=300, confirmed=True))
        _wait(lambda: rig.app.core.arm.controller == "bench", what="the bench arm")
    elif arm:
        push_ready(rig.app)
        _wait(lambda: rig.app.core.arm.controller == "armed", what="the arm")
    rig.run()
    assert text in rig.message("Session calibration not started: ")
    assert not rig.cal.session_cal_active and rig.cal._run is None
    rig.end()
    assert rig.arm_lines() == arm
    assert not (rig.folder() / "calibrations").exists()


@pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")
@pytest.mark.parametrize("proto", [9, 5])
def test_the_window_shows_the_refusal(tmp_path: Path, source: Source, proto: int) -> None:
    """The calibration window with the real core: the refusal of a session calibration without an
    arm, and with an old controller."""
    from ui_rig import process_events, qapp

    from flopshot.core.app import SessionParams
    from flopshot.link.transport import TcpTransport
    from flopshot.ui.bridge import AppProxy
    from flopshot.ui.calibration_window import CalibrationWindow

    qapp()
    s = _setup(source, proto)
    store = _store(tmp_path, source)

    def factory(params: Any, listeners: Any) -> CaptureApp:
        return CaptureApp(
            params, TcpTransport("127.0.0.1", s.server.port), s.cameras, listeners=listeners
        )

    proxy = AppProxy(factory, autostart_timer=False)
    win = CalibrationWindow(proxy, calibration_root=store)

    def shows(pred: Callable[[], bool]) -> Callable[[], bool]:
        def check() -> bool:
            proxy.drain()
            process_events()
            return pred()

        return check

    try:
        assert proxy.start_session(SessionParams("window", tmp_path, players=["Jordan"]))
        _wait(
            shows(lambda: proxy.running and getattr(proxy.link_status, "ready", False)),
            what="the link",
        )
        win.run_session_calibration()  # the button, without an arm
        refusal = "The strobe is not armed" if proto == 9 else "firmware 0.8.0 or later"

        def refused() -> bool:
            text = win.sess_reasons_label.text().lower()
            if "a stop waits for" in text:  # the stop of the session start (a busy computer)
                win.run_session_calibration()
            return refusal.lower() in text

        _wait(shows(refused), what="the refusal")
    finally:
        proxy.end_session()
        proxy.wait_worker(30.0)
        proxy.drain()
        win.close()
        s.close()
    assert not [ln for ln in s.server.controller.lines_received if is_arm_command(ln)]
