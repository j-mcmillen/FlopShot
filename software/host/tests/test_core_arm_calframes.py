"""The arm manager and the calibration frames (issue #79, protocol 6): each rule when the command
is queued and again at the send. The command makes the strobe flash, but it never arms, never
extends the arm time and never opens the ball gate."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from core_rig import S, make_hello, reply
from test_calibration_calframes import CALFRAMES, SYNC_BACK, CalRig, queue_command
from test_calibration_calframes_gate import placed
from test_core_safety import is_arm_command

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.arm import TAG_CAL_FRAMES
from flopshot.core.core import APPLY_ARMED_TEXT
from flopshot.core.jobs import run_job


@pytest.fixture
def t(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> CalRig:
    return CalRig(tmp_path, monkeypatch)


def _set(name: str, value: Any) -> Callable[[CalRig], None]:
    return lambda t: setattr(t.core.arm, name, value)


def _proto(proto: int) -> Callable[[CalRig], None]:
    return lambda t: setattr(t.core, "hello", make_hello(proto=proto))


#: Each rule: a change of the state, and a part of the reason.
RULES: dict[str, tuple[Callable[[CalRig], None], str]] = {
    "link": (lambda t: setattr(t.core, "link_ready", False), "not connected"),
    "protocol 5": (_proto(5), "firmware 0.8.0 or later"),
    "no hello": (lambda t: setattr(t.core, "hello", None), "protocol version 1"),
    "not armed": (_set("controller", "idle"), "not armed"),
    "bench": (_set("controller", "bench"), "bench arm"),
    "not the app's arm": (_set("owned", False), "did not start this arm"),
    "not confirmed": (_set("_assumed", True), "did not confirm the arm"),
    "stop intention": (_set("stop_pending", True), "A stop waits"),
    "stop on its way": (_set("_stops_out", 1), "A stop waits"),
    "fault": (_set("fault_active", True), "fault"),
    "preview": (_set("preview_open", True), "setup preview"),
    "disk": (lambda t: setattr(t.core, "no_arm", True), "free disk space"),
    "stop after the record": (_set("stop_after_record", True), "after the current record"),
    "arm time ended": (lambda t: setattr(t.core.arm, "arm_end_ns", 1), "arm time ended"),
    "session end": (_set("ended", True), "session ends"),
    "ball present": (_set("_gate_open_out", 1), "opens the ball gate"),
    "tee watch": (lambda t: setattr(t.core.tee, "arm_prep", None), "has the ball gate"),
    "gate open": (lambda t: setattr(t.core.tee, "gate", "open"), "not closed"),
    "gate not known": (lambda t: setattr(t.core.tee, "_gate_unknown", True), "not closed"),
    "no gate": (lambda t: setattr(t.core.tee, "gate", None), "not known"),
}


def ask(t: CalRig) -> None:
    """A session calibration with its command in the queue."""
    queue_command(t)
    assert [tag for tag, *_ in t.rig.arm_jobs.queued] == [TAG_CAL_FRAMES]


def queued_job(t: CalRig) -> tuple[str, Any, dict[str, Any]]:
    return t.rig.arm_jobs.queued.pop(0)


@pytest.mark.parametrize("rule", RULES)
def test_each_rule_when_queued(t: CalRig, rule: str) -> None:
    ask(t)
    queued_job(t)
    t.core.arm._cal_out = False
    assert t.core.arm.calibration_reason(at_send=True) == ""
    change, text = RULES[rule]
    change(t)
    assert text.lower() in t.core.arm.calibration_frames(8).lower()
    assert t.rig.arm_jobs.queued == [] and t.number() == 0
    assert not t.core.arm.calibration_frames_out


@pytest.mark.parametrize("rule", RULES)
def test_each_rule_again_at_the_send(t: CalRig, rule: str) -> None:
    ask(t)
    change, text = RULES[rule]
    change(t)
    done = run_job(*queued_job(t))
    assert text.lower() in str(done.error).lower()
    assert t.number() == 0


@pytest.mark.parametrize("name", ["_arm_no", "_stop_no"])
def test_the_arm_session_and_the_stops_at_the_send(t: CalRig, name: str) -> None:
    ask(t)
    setattr(t.core.arm, name, getattr(t.core.arm, name) + 1)
    done = run_job(*queued_job(t))
    assert "arm session" in str(done.error) and t.number() == 0
    t.core.handle(done)
    assert t.cal._run is None


def test_only_a_session_calibration_that_waits(t: CalRig) -> None:
    assert "No session calibration" in t.core.arm.calibration_frames(8)
    ask(t)
    job = queued_job(t)
    t.cal._run = None
    assert "No session calibration" in str(run_job(*job).error) and t.number() == 0


def test_one_at_a_time_and_the_number(t: CalRig) -> None:
    ask(t)
    assert "already requested" in t.core.arm.calibration_frames(8)
    queued_job(t)
    t.core.arm._cal_out = False
    for frames in (0, 9, -1, True, "8", 8.0):
        assert "1 to 8" in t.core.arm.calibration_frames(frames)  # type: ignore[arg-type]
    assert t.rig.arm_jobs.queued == []


def test_stop_drops_the_queued_command(t: CalRig) -> None:
    ask(t)
    t.core.handle(cmd.Stop())
    assert t.rig.arm_jobs.queued == [] and not t.core.arm.calibration_frames_out
    t.rig.run_jobs()
    t.wait(1.0)
    assert t.number() == 0
    # Ready after the stop: an arm, but no calibration frames.
    t.core.handle(cmd.Ready())
    t.rig.run_jobs()
    t.wait(1.0)
    assert [c for c in t.sent() if is_arm_command(c)][-1] == "ready 300" and t.number() == 0


def test_a_command_that_crossed_a_stop_does_not_show_an_arm(t: CalRig) -> None:
    """It was on the wire when Stop came. The firmware refuses it in IDLE: no second stop, and
    the state is "idle" after the ack of the stop."""
    ask(t)
    done = run_job(*queued_job(t))
    assert t.number() == 1
    stops = t.sent().count("stop")
    t.core.handle(cmd.Stop())
    t.core.handle(done)
    t.rig.run_jobs()
    assert t.sent().count("stop") == stops + 1
    assert t.core.arm.state == "idle" and not t.core.arm.armed
    assert t.cal._run is None or not t.cal.frames_wanted


@pytest.mark.parametrize("ok", [True, False])
def test_the_answer_does_not_change_the_arm_state(t: CalRig, ok: bool) -> None:
    arm = t.core.arm
    before = (arm.state, arm.arm_end_ns, arm.last_user_ns, arm.owned, arm.unconfirmed)
    # The text of an extension in an answer has no effect.
    text = "User extension: the strobe stays armed for 600 s."
    t.rig.link.replies[CALFRAMES] = reply("calframes", ok=ok, text=text)
    t.run()
    after = (arm.state, arm.arm_end_ns, arm.last_user_ns, arm.owned, arm.unconfirmed)
    assert after == before and not arm.arm_jobs_out


def test_the_session_calibration_sends_no_arm_and_opens_no_gate(t: CalRig) -> None:
    n = len(t.sent())
    t.run()
    t.frames(t.start())
    t.end()
    placed(t)  # a still ball: only the lock stops 'ball present'
    assert t.core.tee.may_open() == ""
    assert t.core.tee_may_open().startswith("Session calibration is active")
    assert "ball present" not in t.sent() and t.core.tee.gate == "closed"
    assert [c for c in t.sent()[n:] if is_arm_command(c)] == [CALFRAMES]


def test_the_session_end_drops_it(t: CalRig) -> None:
    ask(t)
    t.core.handle(cmd.EndSession())
    assert t.number() == 0
    assert t.sent()[-3:] == ["stop", SYNC_BACK, "stop"]


def test_low_disk_space_during_a_shot_record_drops_it(
    t: CalRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    ask(t)
    monkeypatch.setattr(t.core, "record_in_progress", lambda: True)
    t.core.arm.on_disk(True)
    assert t.rig.arm_jobs.queued == [] and t.core.arm.stop_after_record
    t.rig.clock.set_ns(t.rig.clock.now_ns() + S // 20)
    t.cal.poll()
    t.failed("was not sent")
    assert t.number() == 0


def test_the_settings_of_a_profile_do_not_go_during_the_frames(t: CalRig) -> None:
    """``calframes`` reads the calibration flash settings. ``ApplySettings`` (issue #427) goes
    only while the strobe is not armed, and the frames are only in an arm: the core refuses it
    while the command waits, and while the frames run."""
    values = {"cal_flash_count": 4, "cal_flash_width_us": 20, "cal_flash_period_us": 2000}

    def refused() -> None:
        n = len(t.rig.of(out.SettingsApplied))
        t.core.handle(cmd.ApplySettings(values))
        (answer,) = t.rig.of(out.SettingsApplied)[n:]
        assert answer.text == APPLY_ARMED_TEXT
        assert {o.state for o in answer.outcomes} == {"not_sent"}
        assert not [c for c in t.rig.link.commands if c.startswith("set cal_")]

    ask(t)
    refused()
    job = queued_job(t)
    done = run_job(*job)
    assert t.sent()[-1] == CALFRAMES
    refused()  # the controller has the command, the core does not have the answer
    t.core.handle(done)
    refused()  # the frames run
