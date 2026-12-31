"""Issue #614: ``ArmForCalibration`` with the simulated controller, the test cameras and the core
with its threads: the lines on the wire, triggers that start no shot, and Stop at each time."""

from __future__ import annotations

import random
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from integration_rig import Events, crash, start_app, usual_switch_interval  # noqa: F401
from test_calibration_arms import CAMERA, FOCUS, SESSION, SETS, STATE
from test_calibration_calframes_e2e import (  # noqa: F401
    CALFRAMES,
    SHUTTERS,
    Start,
    source,
    start,
)
from test_core_arm_sim import push_ready
from test_core_safety import is_arm_command
from test_tee_integration import _sent, _wait

from flopshot.core import arm, board_capture, watch_light
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.runner.simulate import SimSetup, make_sim_setup
from flopshot.sim.controller import SimController
from flopshot.synth.camcal import FastBoardRenderer, board_poses, calibration_rig
from flopshot.teewatch.types import TeeWatchConfig, TeeZone

pytestmark = pytest.mark.usefixtures("usual_switch_interval")

BURST = ["set cal_flash_count 4", "set cal_flash_period_us 450"]


@pytest.fixture
def setup(monkeypatch: pytest.MonkeyPatch) -> Iterator[SimSetup]:
    """Stream mode; the watch flashes and the calibration flashes show the board."""
    monkeypatch.setattr(board_capture, "POSE_MIN_S", 1.0)
    monkeypatch.setattr(board_capture, "HOLD_S", 0.4)
    poses = board_poses(1, seed=3)
    images = [i for _, i in FastBoardRenderer(calibration_rig()).pictures(poses, seed=1)][0]
    s = make_sim_setup(seed=13, stream=SHUTTERS, calibration_images=images, proto=9)
    assert s.stream_scenes is not None
    for c, scene in s.stream_scenes.items():
        scene.watch = (images[c] * 0.3).astype(np.uint8)
    yield s
    s.close()


def _on(e: out.WatchLightEvent) -> bool:
    return e.state == "on"


def _three_triggers(app: Any, sim: SimController, events: Events) -> None:
    """A radar, a microphone and the manual trigger start no shot."""
    assert not sim.inject_shot("radar") and not sim.inject_shot("mic")
    n = sim.gated_triggers
    app.command(cmd.ManualTrigger())
    _wait(lambda: sim.gated_triggers > n, what="the blocked manual trigger")
    assert not events.of(out.ShotStarted) and sim.armed and not sim.gate_open


def _lines(app: Any) -> list[str]:
    words = ("set ", "ready", "ball", "stop", "calframes")
    return [c for c in _sent(app) if c.startswith(words)]


def _focus_then_pictures(app: Any, events: Events, s: SimSetup) -> None:
    for c in "ab":
        events.wait(out.FocusEvent, 2, timeout=20, pred=lambda e, c=c: c in e.cameras)
    _three_triggers(app, s.server.controller, events)
    for scene in (s.stream_scenes or {}).values():
        scene.watch = None  # the light of one flash on the board
    app.command(cmd.StartBoardCapture(pose_s=1.5, start_delay_s=0.5, uncertainty=False))
    events.wait(out.BoardCaptureEvent, timeout=30, pred=lambda e: e.pictures >= 1)
    _three_triggers(app, s.server.controller, events)


def test_the_focus_step_and_the_pictures_without_a_zone(tmp_path: Path, setup: SimSetup) -> None:
    sim = setup.server.controller
    app, events = start_app(tmp_path, setup)
    try:
        app.command(FOCUS)
        time.sleep(0.5)
        assert not sim.armed and not [c for c in _sent(app) if is_arm_command(c)]
        app.command(CAMERA)
        events.wait(out.WatchLightEvent, pred=_on)
        (state, *_) = events.wait(out.ArmState, pred=lambda e: e.step == "calibration")
        assert state.armed and state.arm_end_ns is not None
        _focus_then_pictures(app, events, setup)
        app.command(cmd.EndBoardCapture(False))
        _wait(lambda: not sim.armed, what="the stop at the end")
        time.sleep(1.0)
        assert not sim.armed and not events.of(out.ShotStarted)
    finally:
        app.end()
    sent = _lines(app)
    print("\nWITHOUT A ZONE", sent)
    i = sent.index("ready 300")
    assert sent[i - 5 : i] == SETS and sent[i + 1 : i + 3] == BURST
    j = sent.index("stop", i)
    assert set(sent[i + 3 : j]) == {"calframes 1"}
    assert [c for c in sent if c.startswith("ready")] == ["ready 300"]
    assert not [c for c in sent if c.startswith("ball")]


def test_the_same_in_an_arm_of_the_tee_watcher(tmp_path: Path, setup: SimSetup) -> None:
    sim = setup.server.controller
    app, events = start_app(tmp_path, setup)
    try:
        zones = {c: TeeZone(640.0, 600.0, 30.0) for c in ("a", "b")}
        app.command(cmd.SetTeeWatch(True, TeeWatchConfig(zones=zones)))  # type: ignore[arg-type]
        events.wait(out.TeeEvent, pred=lambda e: e.enabled)
        push_ready(app)
        _wait(lambda: sim.armed and sim.watch_on, what="the arm of the user")
        app.command(FOCUS)
        app.command(cmd.UserActivity())  # before the button, as the main window
        app.command(CAMERA)
        events.wait(out.WatchLightEvent, pred=_on)
        assert not events.of(out.WatchLightEvent, lambda e: e.refused is not None)
        _focus_then_pictures(app, events, setup)
        app.command(cmd.EndBoardCapture(False))
        events.wait(out.WatchLightEvent, pred=lambda e: e.state == "off")
        time.sleep(0.5)
        assert sim.armed  # the arm of the user goes on
        assert not events.of(out.ArmState, lambda e: e.step is not None)
    finally:
        app.end()
    sent = _lines(app)
    print("\nWITH A ZONE", sent)
    assert sent.count("ready 300") == 1 and "ready extend 300" in sent
    i = sent.index("ready 300")
    assert sent[i - 5 : i] == SETS and "ball present" not in sent
    k = sent.index("set cal_flash_count 8")
    assert set(sent[sent.index(BURST[1]) + 1 : k]) == {"calframes 1"}  # no 'stop' at the end


def test_the_session_calibration_without_a_zone(start: Start) -> None:  # noqa: F811
    rig = start(tee_watch=False)
    sim = rig.ctl
    rig.app.command(STATE)
    rig.app.command(SESSION)
    rig.events.wait(out.WatchLightEvent, pred=_on)
    _three_triggers(rig.app, sim, rig.events)
    rig.run()
    rig.results()
    _wait(lambda: not sim.armed, what="the stop after the frames")
    assert not rig.events.of(out.ShotStarted) and rig.cal.session_cal_active
    rig.end()
    sent = _lines(rig.app)
    print("\nSESSION CALIBRATION", sent)
    i = sent.index("ready 300")
    assert sent[i - 5 : i] == SETS and sent[i + 1 : i + 3] == [CALFRAMES, "stop"]
    assert rig.arm_lines() == ["ready 300", CALFRAMES]


def test_an_arm_without_a_gate_is_replaced(tmp_path: Path, setup: SimSetup) -> None:
    sim = setup.server.controller
    app, events = start_app(tmp_path, setup)
    try:
        push_ready(app)
        _wait(lambda: sim.armed, what="the arm without a gate")
        assert sim.settings["ball_gate"] == 0
        app.command(STATE)
        app.command(SESSION)
        events.wait(out.WatchLightEvent, pred=_on)
        assert sim.settings["ball_gate"] == 1
        _three_triggers(app, sim, events)
    finally:
        app.end()
    sent = _lines(app)
    i = sent.index("ready 300")
    assert sent[i : i + 8] == ["ready 300", "stop", *SETS, "ready 300"]


def test_50_races_with_stop(
    tmp_path: Path, setup: SimSetup, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The command and Stop, in the two sequences, 0 to 20 ms apart: no arm stays, and none comes
    later."""
    monkeypatch.setattr(arm, "STEP_AFTER_STOP_S", 0.3)
    sim = setup.server.controller
    app, events = start_app(tmp_path, setup)
    rng = random.Random(614)
    core: Any = app.core
    went = 0

    def quiet() -> bool:
        manager = core.arm
        return not (sim.armed or manager.ready_or_stop_out or manager.stop_pending)

    try:
        app.command(FOCUS)
        for k in range(50):
            pair = (CAMERA, cmd.Stop()) if k % 2 else (cmd.Stop(), CAMERA)
            n = _sent(app).count("ready 300")
            answers = len(events.of(out.WatchLightEvent))
            app.command(pair[0])
            time.sleep(rng.uniform(0.0, 0.02))
            app.command(pair[1])
            events.wait(out.WatchLightEvent, answers + 1)
            _wait(quiet, what=f"race {k}: the strobe off")
            time.sleep(0.35)
            assert quiet() and not core.light.requested, k
            went += _sent(app).count("ready 300") > n
        time.sleep(1.0)
        assert not sim.armed
    finally:
        app.end()
    print("\nRACES with 'ready' on the wire:", went, "of 50")


def test_old_firmware(tmp_path: Path) -> None:
    s = make_sim_setup(seed=19, stream=SHUTTERS, proto=2)
    try:
        app, events = start_app(tmp_path, s)
        try:
            app.command(FOCUS)
            app.command(CAMERA)
            (event, *_) = events.wait(out.WatchLightEvent)
            assert event.refused == "calibration" and "firmware" in event.text
            time.sleep(0.5)
            assert not s.server.controller.armed
        finally:
            app.end()
        assert not [c for c in _sent(app) if is_arm_command(c)]
    finally:
        s.close()


def test_a_crash_of_the_app(tmp_path: Path, setup: SimSetup) -> None:
    """No 'stop' can go. The gate stays closed until the controller ends the arm time."""
    sim = setup.server.controller
    app, events = start_app(tmp_path, setup)
    app.command(cmd.SetArmTime(10))
    app.command(FOCUS)
    app.command(CAMERA)
    events.wait(out.WatchLightEvent, pred=_on)
    crash(app)
    time.sleep(1.0)
    assert sim.armed and not sim.gate_open and not sim.inject_shot("radar")
    _wait(lambda: not sim.armed, timeout=12.0, what="the end of the arm time")


def test_no_light_stops_the_arm(tmp_path: Path, setup: SimSetup) -> None:
    for scene in (setup.stream_scenes or {}).values():
        scene.watch = np.zeros((800, 1280), dtype=np.uint8)
    app, events = start_app(tmp_path, setup)
    try:
        app.command(FOCUS)
        app.command(CAMERA)
        _wait(lambda: setup.server.controller.armed, what="the arm")
        _wait(lambda: not setup.server.controller.armed, what="the stop")
        assert watch_light.NO_LIGHT in events.of(out.WatchLightEvent)[-1].text
    finally:
        app.end()
