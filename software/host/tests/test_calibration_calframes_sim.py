"""The session calibration with the calibration frames (issue #79) and the threads of the app: the
real core and link client, the simulated controller and the test cameras. The solver does not
run (tests/test_calibration_calframes.py has it). The simulated controller is not the firmware:
these tests do not examine a board."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from integration_rig import Events
from test_calibration_calframes import CALFRAMES, cal_image
from test_calibration_integration import _write_test_fixture
from test_core_arm_sim import push_ready
from test_core_safety import is_arm_command
from test_tee_integration import _sent, _start, _wait

from flopshot.calibration.store import save_camera_calibration
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.app import CaptureApp
from flopshot.core.calibration import CalibrationManager
from flopshot.runner.simulate import SimSetup, make_sim_setup
from flopshot.synth.arrangement import Arrangement, place
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.camcal import exact_result

Setup = Callable[[int], SimSetup]


@pytest.fixture
def setup(monkeypatch: pytest.MonkeyPatch) -> Iterator[Setup]:
    """A simulated controller of a protocol version, with the test cameras: a calibration frame
    gives an image with its index."""
    made: list[SimSetup] = []

    def make(proto: int) -> SimSetup:
        s = make_sim_setup(seed=13, tee_scene=True, proto=proto)
        made.append(s)
        clock = s.server.controller.clock
        assert s.scenes is not None
        for camera, scene in s.scenes.items():

            def image_for(
                index: int, t_ns: int, tag: object, camera: str = camera, old: Any = scene.image_for
            ) -> Any:
                if isinstance(tag, tuple):
                    return cal_image(camera, tag[1]), "png-gray8", 1280, 800
                return old(index, t_ns, tag)

            monkeypatch.setattr(scene, "image_for", image_for)

        def on_cal_frame(c_us: int, index: int, number: int) -> None:
            for layer in s.layers.values():
                layer.trigger(clock.to_perf_ns(c_us), ("cal", index))

        s.server.controller.on_cal_frame = on_cal_frame
        return s

    yield make
    for s in made:
        s.close()


def _armed(
    tmp_path: Path, s: SimSetup, monkeypatch: pytest.MonkeyPatch
) -> tuple[CaptureApp, Events, list[list[list[int]]]]:
    """The app with the tee watch, armed with R, in the state "session calibration" (the gate
    stays closed). The list gets the frames (camera A, camera B) of each solve job."""
    solves: list[list[list[int]]] = []

    def solve(self: Any, command: Any, number: int, *args: Any) -> None:
        solves.append([[int(im[0, 0]) - 100 for im in images] for images in args[-2:]])

    monkeypatch.setattr(CalibrationManager, "_submit_solve", solve)
    store = tmp_path / "calibrations"
    p = place(Arrangement(0.25, "toed"), 0.60)
    cam_cal = exact_result(synthetic_camera_calibration(p.rig, calibration_id="cam-exact"))
    save_camera_calibration(cam_cal, store, active=True)
    _write_test_fixture(store)
    app, events, _ = _start(tmp_path, s)
    app.command(cmd.SetSessionCalibrationState(True))
    push_ready(app)
    core = app.core
    assert core is not None
    _wait(lambda: all(len(q) >= 3 for q in core.calibration._lit_watch.values()), what="lit frames")
    return app, events, solves


def _record(app: CaptureApp) -> dict[str, Any]:
    assert app.session is not None
    path = app.session.folder / "calibrations" / "0001_calibration" / "calibration.json"
    _wait(path.is_file, what="calibration.json")
    return json.loads(path.read_text("utf-8"))


def test_the_app_gets_the_eight_frames(
    tmp_path: Path, setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(6)
    ctl = s.server.controller
    app, events, solves = _armed(tmp_path, s, monkeypatch)
    try:
        assert events.of(out.CalibrationStatusEvent)[-1].calibration_frames is True
        end_us = ctl._arm_end_us
        app.command(cmd.RunSessionCalibration())
        rec = _record(app)
        assert rec["status"] == "ok", rec["error"]
        assert solves == [[list(range(8)), list(range(8))]]
        for camera, delay_ms in (("a", 30.0), ("b", 34.0)):
            frames = rec["cameras"][camera]["frames"]
            assert [len(f["flash_us"]) for f in frames] == [8] * 8
            assert all(abs(f["frame_delay_ms"] - delay_ms) < 3 for f in frames)
        # The watch frames come again: no fault, the same arm, the gate closed.
        n = ctl.watch_frames_total
        _wait(lambda: ctl.watch_frames_total > n + 20, what="watch frames")
        assert events.of(out.FaultRaised) == []
        assert ctl.armed and ctl._arm_end_us == end_us and not ctl.gate_open
        core = app.core
        assert core is not None
        lit = [im for q in core.calibration._lit_watch.values() for _, im in list(q)]
        assert lit and not [im for im in lit if im[0, 1] in (ord("a"), ord("b"))]
    finally:
        app.end()
    sent = _sent(app)
    assert [c for c in sent if is_arm_command(c)] == ["ready 300", CALFRAMES]
    assert sent[-1] == "stop"


def test_stop_during_the_frames(
    tmp_path: Path, setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    s = setup(6)
    ctl = s.server.controller
    app, events, solves = _armed(tmp_path, s, monkeypatch)
    try:
        app.command(cmd.RunSessionCalibration())
        _wait(lambda: (run := ctl._cal) is not None and run.triggered >= 2, what="frame 2")
        app.command(cmd.Stop())
        rec = _record(app)
        assert rec["status"] in ("partial", "failed") and "stopped" in rec["error"]
        _wait(lambda: not ctl.armed, what="disarmed")
        assert solves == [] and ctl._cal_flashes < 64
        assert app.core is not None and app.core.calibration._run is None
    finally:
        app.end()
    sent = _sent(app)
    assert [c for c in sent if is_arm_command(c)] == ["ready 300", CALFRAMES]
    assert "stop" in sent[sent.index(CALFRAMES) :]


def test_protocol_5_uses_the_lit_watch_frames(
    tmp_path: Path, setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, events, solves = _armed(tmp_path, setup(5), monkeypatch)
    try:
        assert events.of(out.CalibrationStatusEvent)[-1].calibration_frames is False
        app.command(cmd.RunSessionCalibration())
        _wait(lambda: solves, what="the solve job")
        assert _record(app)["cameras"]["a"]["frames"][0]["trigger_us"] is None
    finally:
        app.end()
    assert [c for c in _sent(app) if is_arm_command(c)] == ["ready 300"]
