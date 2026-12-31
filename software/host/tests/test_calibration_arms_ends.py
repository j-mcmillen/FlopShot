"""Issue #614, the review of pull request 617: what ends the arm of a calibration step, what extends
it, the refusals that must not trap the user, and no arm without a ball gate in the state "session
calibration". The rigs of ``test_calibration_arms.py``, and the simulated controller."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from core_rig import S, reply
from integration_rig import start_app, usual_switch_interval  # noqa: F401
from test_calibration_arms import (
    CAMERA,
    FOCUS,
    SESSION,
    SETS,
    STATE,
    STEPS,
    PictureRig,
    StepRig,
    _modes,
    _session_rig,
    t,  # noqa: F401
)
from test_calibration_arms_sim import _on, setup  # noqa: F401
from test_tee_integration import _config, _sent, _wait
from test_watch_light import LIGHT_SETS

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core import watch_light
from flopshot.core.arm import TAG_AUTO, TAG_EXTEND
from flopshot.link.client import RequestTimeout
from flopshot.link.protocol import dumps_record
from flopshot.runner.simulate import SimSetup, make_sim_setup
from flopshot.ui.status import auto_text

NO_FOCUS = cmd.SetFocusStep(False)
NO_STATE = cmd.SetSessionCalibrationState(False)


# ====================================================================== the trigger mode


@pytest.mark.parametrize("zone", [False, True])
@pytest.mark.parametrize("ask", [None, CAMERA, "light"])
def test_the_focus_step_in_the_trigger_mode(tmp_path: Path, zone: bool, ask: Any) -> None:
    """Each cell of the table of the reviewer."""
    t = StepRig(tmp_path, mode="trigger")  # noqa: F811
    if zone:
        t.enable()
    t.do(FOCUS)
    if ask == "light":
        t.do(cmd.SetWatchLight("calibration", True))
    elif ask is not None:
        t.do(ask)
        assert t.arms() == ["ready 300"] and not t.refused
    t.do(cmd.Ready())
    gate = zone or ask is not None
    n_arms = 0 if not gate else 2 if ask is CAMERA else 1
    assert t.arms() == ["ready 300"] * n_arms  # the second one is the extension of the user
    assert t.armed.can_arm is gate
    if gate:
        assert t.rig.link.settings["ball_gate"] == 1


@pytest.mark.parametrize("cause", ["trigger", "mixed", "firmware"])
@pytest.mark.parametrize("zone", [False, True])
def test_a_refusal_that_the_user_cannot_change(tmp_path: Path, cause: str, zone: bool) -> None:
    """The text names the way out, and R operates as before the command. Without a tee zone, the
    rule of issue #605 still refuses the arm."""
    t = StepRig(  # noqa: F811
        tmp_path, "trigger" if cause == "trigger" else "stream", 5 if cause == "firmware" else 9
    )
    if zone:
        t.enable()
    if cause == "mixed":
        _modes(t)
    t.do(STATE, SESSION)
    assert t.arms() == [] and "cannot operate in this session" in t.refused[-1]
    assert "leave the session calibration state" in t.refused[-1]
    assert "again." not in t.refused[-1]
    can = zone and cause != "mixed"  # the tee watcher needs one mode too
    assert t.armed.can_arm is can
    t.do(cmd.Ready())
    assert t.arms() == (["ready 300"] if can else [])


def test_the_pictures_need_the_stream_mode(tmp_path: Path) -> None:
    """The command for the pictures (also their pause) is refused, and R is not blocked by it."""
    t = StepRig(tmp_path, mode="trigger")  # noqa: F811
    t.enable()
    t.core.board._set("paused", "")
    t.do(CAMERA)
    assert t.arms() == [] and watch_light.STEP_STREAM in t.refused[-1]
    assert "end the focus step and the pictures of the board" in t.refused[-1]
    t.do(cmd.Ready())
    assert t.arms() == ["ready 300"]


def test_the_focus_event_tells_the_state_of_the_light(tmp_path: Path) -> None:
    """Not "needs the stream mode" while the light of the trigger mode is on its way."""
    t = StepRig(tmp_path, mode="trigger")  # noqa: F811
    t.do(FOCUS)
    t.wait(2.5)
    assert "stream mode" in t.rig.of(out.FocusEvent)[-1].text
    t.do(CAMERA)
    t.wait(0.1)
    assert t.rig.of(out.FocusEvent)[-1].text == t.light.text == watch_light.GATE_WAIT


@pytest.mark.usefixtures("usual_switch_interval")
def test_the_focus_values_in_the_trigger_mode_with_the_simulator(tmp_path: Path) -> None:
    s = make_sim_setup(seed=13, proto=9, tee_scene=True)
    sim = s.server.controller
    app, events = start_app(tmp_path, s)
    try:
        app.command(FOCUS)
        app.command(CAMERA)
        events.wait(out.WatchLightEvent, pred=_on, timeout=15)
        assert sim.armed and sim.settings["ball_gate"] == 1 and not sim.gate_open
        assert not sim.inject_shot("radar") and not sim.inject_shot("mic")
        for c in "ab":
            events.wait(out.FocusEvent, 3, timeout=20, pred=lambda e, c=c: c in e.cameras)
        app.command(NO_FOCUS)
        _wait(lambda: not sim.armed, what="the stop")
        assert not events.of(out.ShotStarted)
    finally:
        app.end()
        s.close()


# ====================================================================== a refused start


def test_a_refused_session_calibration_ends_its_arm(t: StepRig) -> None:  # noqa: F811
    t.do(STATE, SESSION)
    t.on()
    n = len(t.sent())
    t.do(cmd.RunSessionCalibration())  # no camera calibration exists
    assert t.since(n) == ["stop"] and not t.core.light.requested and t.light.state == "off"
    assert "the session calibration did not start" in t.light.text


def test_a_refused_session_calibration_before_the_arm(t: StepRig) -> None:  # noqa: F811
    """The refusal comes while the arm job waits in its queue: no arm."""
    for c in (STATE, SESSION, cmd.RunSessionCalibration()):
        t.core.handle(c)
    t.rig.run_jobs()
    t.wait(2.0)
    assert t.arms() == [] and not t.core.light.requested


@pytest.mark.parametrize("resume", [False, True])
def test_refused_pictures_end_the_arm(tmp_path: Path, resume: bool) -> None:
    t = PictureRig(tmp_path)  # noqa: F811
    t.core.handle(FOCUS)
    if resume:
        t.board._set("paused", "")
    t.light()
    assert t.core.light.requested and t.core.arm.armed
    n = len(t.sent())
    pose = {} if resume else {"pose_s": 0.1}
    t.core.handle(cmd.StartBoardCapture(resume=resume, **pose))  # type: ignore[arg-type]
    t.rig.run_jobs()
    assert "stop" in t.sent()[n:] and not t.core.light.requested
    assert "did not start" in t.core.light.text


def test_a_second_start_does_not_end_the_arm(tmp_path: Path, monkeypatch: Any) -> None:
    """A start that is refused because the pictures or the frames are in progress already."""
    t = PictureRig(tmp_path / "board")  # noqa: F811
    t.core.handle(FOCUS)
    t.light()
    t.begin()
    t.core.handle(cmd.StartBoardCapture())
    t.rig.run_jobs()
    assert t.core.light.requested and t.core.arm.armed
    s = _session_rig(tmp_path / "session", monkeypatch)
    s.run()
    s.run()
    assert s.core.light.has("session_calibration") and "stop" not in s.sent()[-3:]


def test_a_refused_start_in_an_arm_of_the_tee_watcher(t: StepRig) -> None:  # noqa: F811
    """The step only uses this arm: it goes on."""
    t.enable()
    t.arm()
    t.on()
    t.do(STATE, SESSION)
    n = len(t.sent())
    t.do(cmd.RunSessionCalibration())
    assert "stop" not in t.since(n) and t.core.arm.armed


# ====================================================================== the arm time


@STEPS
def test_a_key_does_not_extend_the_arm_of_a_step(
    t: StepRig,  # noqa: F811
    start: Any,
    arm: Any,
) -> None:
    t.do(start, arm)
    t.on()
    n = len(t.sent())
    n_messages, n_states = len(t.rig.of(out.Message)), len(t.rig.of(out.ArmState))
    for _ in range(5):
        t.do(cmd.UserActivity())
    assert t.since(n) == [] and len(t.rig.of(out.Message)) == n_messages  # nobody is told
    assert len(t.rig.of(out.ArmState)) == n_states
    assert t.core.arm._send_check(TAG_EXTEND, t.core.arm.arm_no) != ""
    assert t.core.arm._send_check(TAG_AUTO, t.core.arm.arm_no) != ""
    t.core.arm.on_record("shot", {"moving_ball": True})
    t.rig.run_jobs()
    assert t.since(n) == []


@STEPS
def test_ready_extends_the_arm_of_a_step(t: StepRig, start: Any, arm: Any) -> None:  # noqa: F811
    """R is an explicit action. The arm stays the arm of the step: a key does not extend it, and it
    ends with the step."""
    t.do(start, arm)
    t.on()
    n = len(t.sent())
    t.do(cmd.Ready())
    t.on()
    assert t.since(n) == ["ready 300"] and t.armed.step == arm.step
    assert t.core.tee.light_arm and t.rig.link.settings["ball_gate"] == 1
    t.do(cmd.UserActivity())
    assert t.since(n) == ["ready 300"]
    t.do(NO_FOCUS if arm is CAMERA else NO_STATE)
    assert "stop" in t.since(n) and not t.core.light.requested


def test_ready_at_the_end_of_the_step_does_not_arm_again(t: StepRig) -> None:  # noqa: F811
    """R waits in its queue when the arm of the step ends: no new arm goes in its place."""
    t.do(FOCUS, CAMERA)
    t.on()
    t.core.handle(cmd.Ready())
    t.rig.feed(
        [dumps_record({"t": "state", "state": "idle", "reason": "time limit", "fault": False})]
    )
    t.rig.run_jobs()
    t.wait(1.0)
    assert t.arms() == ["ready 300"] and not t.armed.armed


@STEPS
def test_no_automatic_end_for_the_arm_of_a_step(
    t: StepRig,  # noqa: F811
    start: Any,
    arm: Any,
) -> None:
    """Issue #633: nothing extends this arm automatically, thus ``ArmState`` gives no end of the
    automatic extensions, and the top bar shows none ("auto 59 min"). The arm time stays."""
    n = len(t.rig.of(out.ArmState))
    t.do(start, arm)  # also before the record of the closed gate
    t.on()
    t.do(cmd.Ready(), cmd.UserActivity())
    t.on()
    states = [e for e in t.rig.of(out.ArmState)[n:] if e.armed]
    assert states and all(e.auto_end_ns is None for e in states)
    now = t.rig.clock.now_ns()
    assert t.armed.arm_end_ns is not None and now < t.armed.arm_end_ns <= now + 300 * S
    assert auto_text(t.armed, now) == "-"


def test_the_automatic_end_of_an_arm_that_a_step_only_uses(t: StepRig) -> None:  # noqa: F811
    t.enable()
    t.arm()
    t.on()
    end = t.armed.auto_end_ns
    t.do(FOCUS, CAMERA)
    assert end is not None and t.armed.auto_end_ns == end and t.armed.step is None


def test_an_arm_that_a_step_only_uses_keeps_its_rules(t: StepRig) -> None:  # noqa: F811
    t.enable()
    t.arm()
    t.on()
    t.do(FOCUS, CAMERA)
    n = len(t.sent())
    text = "Extension of the arm time: 300 s."
    t.rig.link.replies["ready extend 300"] = reply("ready", text=text)
    t.do(cmd.UserActivity())
    assert t.armed.step is None and t.since(n) == ["ready extend 300"]


@pytest.mark.usefixtures("usual_switch_interval")
def test_the_arm_time_ends_the_arm_of_a_step_also_with_keys(
    tmp_path: Path,
    setup: SimSetup,  # noqa: F811
) -> None:
    """The run of the reviewer, shorter: the arm time is 10 s, a key each second."""
    sim = setup.server.controller
    app, events = start_app(tmp_path, setup)
    try:
        app.command(cmd.SetArmTime(10))
        app.command(STATE)
        app.command(SESSION)
        events.wait(out.WatchLightEvent, pred=_on)
        t0 = time.monotonic()
        while sim.armed and time.monotonic() - t0 < 14.0:
            app.command(cmd.UserActivity())
            time.sleep(1.0)
        assert not sim.armed and time.monotonic() - t0 < 13.0
        assert not [c for c in _sent(app) if c.startswith("ready extend")]
    finally:
        app.end()


# ====================================================================== the setup preview


@pytest.mark.parametrize("flying", [False, True])
def test_the_end_of_the_step_stops_also_with_the_preview(
    t: StepRig,  # noqa: F811
    flying: bool,
) -> None:
    """The sequence of the reviewer. The preview keeps its request and waits for its own R."""
    t.do(cmd.SetPreview(True), cmd.SetWatchLight("preview", True), FOCUS)
    t.idle()
    if flying:
        t.core.handle(CAMERA)
    else:
        t.do(CAMERA)
        t.on()
    n = len(t.sent())
    t.core.handle(NO_FOCUS)
    if not flying:
        assert t.core.arm.stop_pending and t.light.text == watch_light.STOP_WAITS
    t.rig.run_jobs()
    t.idle()
    t.wait(1.0)
    assert "stop" in t.since(n) and "ready 300" not in t.since(n) and not t.armed.armed
    assert t.light.state == "waiting" and t.light.users == ("preview",)
    assert t.light.text == watch_light.WAIT_TEXT and t.core.light.latest("a") is None
    n = len(t.sent())
    t.do(cmd.Ready())
    t.on()
    assert t.since(n) == [*SETS, "ready 300"] and t.light.state == "on"
    assert t.armed.step is None


# ====================================================================== the stop of the arm before


@STEPS
def test_a_lost_stop_of_the_arm_before(t: StepRig, start: Any, arm: Any) -> None:  # noqa: F811
    t.arm()
    n = len(t.sent())
    t.rig.link.replies["stop"] = RequestTimeout("no ack")
    for name in SETS:
        t.rig.link.replies[name] = reply("set", ok=False, text="Refused: armed.")
    t.do(start, arm)
    t.wait(0.1)
    assert "ready 300" not in t.since(n) and not t.core.light.requested
    assert watch_light.OLD_STOP_LOST in t.light.text and "another arm" not in t.light.text
    assert t.light.text.count("Push Stop") == 1 and t.light.possibly_on


# ====================================================================== the session state

OFF = (
    "Leave the session calibration state or set a tee zone. Then push R. The tee watcher must be "
    "on. (The tee watcher is off. Without the ball gate, a trigger could start a shot while a "
    "person is at the unit)."
)


@pytest.mark.parametrize("restored", [False, True])
def test_no_ready_without_a_gate_in_the_session_state(
    t: StepRig,  # noqa: F811
    restored: bool,
) -> None:
    if restored:
        t.core.calibration.session_cal_active = True  # as from session.json
        t.wait(0.1)
    else:
        t.do(STATE)
    assert not t.armed.can_arm and t.armed.reason == OFF
    t.do(cmd.Ready(), cmd.UserActivity())
    t.wait(5.0)
    assert t.arms() == []
    t.do(NO_STATE)
    assert t.armed.can_arm and t.armed.reason == ""
    t.do(cmd.Ready())
    assert t.arms() == ["ready 300"]


def test_an_arm_without_a_gate_gets_a_stop_in_the_session_state(t: StepRig) -> None:  # noqa: F811
    t.arm()
    n = len(t.sent())
    t.do(STATE)
    assert t.since(n) == ["stop"]
    text = t.rig.of(out.Message)[-1].text
    texts = [m.text for m in t.rig.of(out.Message)]
    assert any("the session calibration state is active, and this arm has no" in x for x in texts)
    assert not any("camera calibration is active" in x for x in texts), text


def test_the_controller_refuses_the_gate_in_the_session_state(t: StepRig) -> None:  # noqa: F811
    t.enable()
    t.wait(1.1)
    t.rig.link.replies["set ball_gate 1"] = reply("set", ok=False, text="Refused: no.")
    t.do(STATE, cmd.Ready())
    assert t.arms() == [] and "Refused: no." in t.armed.text


def test_what_the_session_state_does_not_block(t: StepRig) -> None:  # noqa: F811
    t.do(STATE, cmd.BenchArm(60, confirmed=True))
    t.wait(1.0)
    assert t.new() == ["ready bench 60"]  # its own rules
    t.do(cmd.Stop())
    t.idle()
    t.wait(2.0)
    t.enable()
    t.do(cmd.Ready())  # the tee watcher has the gate
    t.on()
    t.wait(1.0)
    assert t.arms()[-1] == "ready 300" and t.core.arm.armed


@pytest.mark.usefixtures("usual_switch_interval")
@pytest.mark.parametrize("zone", [False, True])
def test_ready_in_the_session_state_with_the_simulator(
    tmp_path: Path,
    setup: SimSetup,  # noqa: F811
    zone: bool,
) -> None:
    sim = setup.server.controller
    app, _events = start_app(tmp_path, setup)
    try:
        if zone:
            app.command(cmd.SetTeeWatch(True, _config()))
        app.command(STATE)
        app.command(cmd.Ready())
        if zone:
            _wait(lambda: sim.armed, what="the arm")
        time.sleep(0.5)
        assert sim.armed is zone and not sim.inject_shot("radar")
    finally:
        app.end()


def test_the_light_of_the_preview_in_the_trigger_mode_is_the_same(tmp_path: Path) -> None:
    """``SetWatchLight`` and R did not change."""
    t = StepRig(tmp_path, mode="trigger")  # noqa: F811
    t.do(FOCUS, cmd.SetWatchLight("calibration", True), cmd.Ready())
    assert t.new() == [*LIGHT_SETS, "ready 300"]
