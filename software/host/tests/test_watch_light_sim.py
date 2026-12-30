"""The setup light (issue #557) with the simulated controller, the test cameras and the core with
its threads: no tee zone, light in the pictures, and a trigger that starts no shot."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pytest
from integration_rig import crash, session_folder, start_app, usual_switch_interval  # noqa: F401
from tee_fake import FakeTeeWatcher
from test_calibration_calframes_e2e import SHUTTERS
from test_core_arm_sim import push_ready
from test_core_safety import is_arm_command
from test_tee_integration import TEE_ON_SETS, _sent, _sent_without_clock, _wait

from flopshot.core import board_capture, watch_light
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.frame_pictures import mean_level
from flopshot.runner.simulate import SimSetup, make_sim_setup
from flopshot.storage.reader import read_session
from flopshot.synth.camcal import FastBoardRenderer, board_poses, calibration_rig


def _on(e: out.WatchLightEvent) -> bool:
    return e.state == "on"


def _levels(app: object, seconds: float) -> list[float]:
    """The levels of the pictures that a window gets."""
    levels: dict[int, float] = {}
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        frame = app.latest_frame("a")  # type: ignore[attr-defined]
        if frame is not None and frame.sequence not in levels:
            levels[frame.sequence] = mean_level(frame.payload) or 0.0
        time.sleep(0.02)
    return list(levels.values())


def test_the_preview_with_the_light_and_a_trigger(tmp_path: Path, tee_sim_setup: SimSetup) -> None:
    s = tee_sim_setup
    sim = s.server.controller
    app, events = start_app(tmp_path, s, tee_factory=FakeTeeWatcher)
    try:
        app.command(cmd.SetPreview(True))
        app.command(cmd.SetWatchLight("preview", True))
        events.wait(out.WatchLightEvent, pred=lambda e: e.state == "waiting")
        time.sleep(0.5)
        assert not sim.armed and not [c for c in _sent(app) if is_arm_command(c)]
        push_ready(app)
        events.wait(out.WatchLightEvent, pred=_on)
        _wait(lambda: app.core.light.latest("a") is not None, what="a picture")  # type: ignore[union-attr]
        levels = _levels(app, 1.5)
        assert len(levels) >= 5 and max(levels) - min(levels) < 1.0  # no dark picture
        assert sim.watch_on and not sim.gate_open
        for source in ("radar", "mic"):
            assert not sim.inject_shot(source)
        app.command(cmd.ManualTrigger())
        _wait(lambda: sim.gated_triggers == 3, what="the blocked manual trigger")
        events.wait(out.TriggerBlocked)
        assert not events.of(out.ShotStarted) and not events.of(out.RecordCompleted)
        app.command(cmd.SetPreview(False))
        _wait(lambda: not sim.armed, what="disarmed")
        # The settings go back, then a normal Ready has no gate and no watch flashes.
        _wait(lambda: sim.settings["ball_gate"] == 0, what="the settings of before")
    finally:
        app.end()
    sent = [c for c in _sent_without_clock(app) if c.startswith(("set ", "ready", "ball", "stop"))]
    i = sent.index("ready 300")
    assert sent[i - 5 : i] == TEE_ON_SETS and sent[i + 1] == "stop"
    assert [c for c in sent if is_arm_command(c)] == ["ready 300"]
    assert not [c for c in sent if c.startswith("ball ")]
    data = read_session(session_folder(tmp_path))
    assert data.records == [] and data.orphans == []


def test_an_old_firmware_gives_no_light(tmp_path: Path) -> None:
    s = make_sim_setup(seed=19, tee_scene=True, proto=2)
    try:
        app, events = start_app(tmp_path, s)
        try:
            app.command(cmd.SetPreview(True))
            app.command(cmd.SetWatchLight("preview", True))
            (event,) = events.wait(out.WatchLightEvent)
            assert event.refused == "preview" and event.text == watch_light.OLD_FIRMWARE
            push_ready(app)
            events.wait(out.ArmState, pred=lambda e: "preview" in e.reason)
            time.sleep(0.3)
            assert not s.server.controller.armed
        finally:
            app.end()
        assert not [c for c in _sent(app) if is_arm_command(c) or c.startswith("set ")]
    finally:
        s.close()


@pytest.mark.usefixtures("usual_switch_interval")
def test_the_focus_step_and_the_pictures_of_the_board_without_a_zone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(board_capture, "POSE_MIN_S", 1.0)
    monkeypatch.setattr(board_capture, "HOLD_S", 0.4)
    poses = board_poses(1, seed=3)
    images = [i for _, i in FastBoardRenderer(calibration_rig()).pictures(poses, seed=1)][0]
    s = make_sim_setup(seed=13, stream=SHUTTERS, calibration_images=images, proto=9)
    assert s.stream_scenes is not None
    for c, scene in s.stream_scenes.items():
        scene.watch = (images[c] * 0.3).astype(np.uint8)
    sim = s.server.controller
    try:
        app, events = start_app(tmp_path, s)
        try:
            app.command(cmd.SetFocusStep(True))
            app.command(cmd.SetWatchLight("calibration", True))
            push_ready(app)
            for c in "ab":
                events.wait(out.FocusEvent, 2, timeout=20, pred=lambda e, c=c: c in e.cameras)
            assert not sim.inject_shot("radar")
            for scene in s.stream_scenes.values():
                scene.watch = None  # the light of one flash on the board
            app.command(cmd.StartBoardCapture(pose_s=1.5, start_delay_s=0.5, uncertainty=False))
            events.wait(out.BoardCaptureEvent, timeout=30, pred=lambda e: e.pictures >= 1)
            assert not sim.inject_shot("mic") and sim.armed and not sim.gate_open
            app.command(cmd.EndBoardCapture(False))
            _wait(lambda: not sim.armed, what="the stop at the end of the calibration")
            assert not events.of(out.ShotStarted)
        finally:
            app.end()
    finally:
        s.close()
    assert app.session is not None
    folder = app.session.folder
    arms = [c for c in _sent(app) if is_arm_command(c)]
    assert arms[0] == "ready 300" and set(arms[1:]) == {"calframes 1"}
    assert read_session(folder).orphans == []


def test_a_refused_request_gives_no_arm(tmp_path: Path, tee_sim_setup: SimSetup) -> None:
    """The request comes while the controller is not connected. After the link is back, Ready does
    not arm until the focus step asks again; then the arm has a closed gate."""
    s = tee_sim_setup
    sim = s.server.controller
    app, events = start_app(tmp_path, s, tee_factory=FakeTeeWatcher)
    try:
        app.command(cmd.SetFocusStep(True))
        app.core.link_ready = False  # type: ignore[union-attr]
        app.command(cmd.SetWatchLight("calibration", True))
        (event,) = events.wait(out.WatchLightEvent)
        assert event.refused == "calibration"
        app.core.link_ready = True  # type: ignore[union-attr]
        push_ready(app)
        time.sleep(0.5)
        assert not sim.armed and not [c for c in _sent(app) if is_arm_command(c)]
        app.command(cmd.SetWatchLight("calibration", True))
        push_ready(app)
        events.wait(out.WatchLightEvent, pred=_on)
        assert sim.armed and not sim.gate_open and not sim.inject_shot("radar")
    finally:
        app.end()


def test_no_camera_error_after_the_light(tmp_path: Path, tee_sim_setup: SimSetup) -> None:
    """Short arms for the light: no error "streams in trigger mode" of the camera services."""
    s = tee_sim_setup
    app, events = start_app(tmp_path, s, tee_factory=FakeTeeWatcher)
    try:
        for k in range(3):
            app.command(cmd.SetFocusStep(True))
            app.command(cmd.SetWatchLight("calibration", True))
            push_ready(app)
            _wait(lambda: s.server.controller.watch_on, what="watch frames")
            time.sleep(1.6)
            app.command(cmd.SetFocusStep(False))
            _wait(lambda: not s.server.controller.armed, what=f"the end of arm {k}")
            time.sleep(1.2)
    finally:
        app.end()
    assert not [e.text for e in events.of(out.Message) if "streams in trigger" in e.text]
    last = events.of(out.WatchLightEvent)[-1]
    assert last.state == "off" and not last.possibly_on


def test_a_crash_of_the_app_in_a_light_arm(tmp_path: Path, tee_sim_setup: SimSetup) -> None:
    """docs/safety.md 2.3, point 6: no 'stop'. The watch flashes go on with the closed gate until
    the controller ends the arm time."""
    s = tee_sim_setup
    sim = s.server.controller
    app, events = start_app(tmp_path, s, tee_factory=FakeTeeWatcher)
    app.command(cmd.SetArmTime(10))
    app.command(cmd.SetFocusStep(True))
    app.command(cmd.SetWatchLight("calibration", True))
    push_ready(app)
    events.wait(out.WatchLightEvent, pred=_on)
    armed = time.monotonic()
    crash(app)
    time.sleep(1.0)
    assert sim.armed and sim.watch_on and not sim.gate_open
    assert not sim.inject_shot("radar") and sim.gated_triggers == 1
    _wait(lambda: not sim.armed, timeout=12.0, what="the end of the arm time")
    assert time.monotonic() - armed > 7.0 and not sim.watch_on
