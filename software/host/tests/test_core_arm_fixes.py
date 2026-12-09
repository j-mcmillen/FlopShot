"""Regression tests of the milestone 4 arm review (core-arm, core-verify): the reviewers'
proofs with the assertions inverted to the safe behaviour, and the fix set of core-verify
(rules 1 to 6, owner decision 1: only Ready extends).

The rig runs the arm jobs by hand. ``take_job`` removes a job from the queue as the runner
thread would take it, so that a test can change the state between the take and the send.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from core_rig import S, ball_image, make_hello, reply
from test_core_arm import (
    CAM,
    Controller,
    after_start,
    arm_commands,
    armed_rig,
    last_arm,
    make,
    real_shot,
)

from flopshot.core import commands as cmd
from flopshot.core.arm import TAG_ARM, ArmNotSent, Sent
from flopshot.core.jobs import JobDone, run_job
from flopshot.link.client import (
    ControllerRestart,
    LinkDisconnected,
    LinkNotConnected,
    Reply,
    RequestTimeout,
)
from flopshot.link.protocol import dumps_record


def take_job(rig: Any) -> tuple[str, Any, dict[str, Any]]:
    """The arm runner takes the first job (it is on its way: not in the queue any more)."""
    return rig.arm_jobs.queued.pop(0)


def finish(rig: Any, job: tuple[str, Any, dict[str, Any]]) -> JobDone:
    """The runner runs the job that it took; the core gets the result."""
    done = run_job(*job)
    rig.core.handle(done)
    rig.run_jobs()
    return done


def late_ack(rig: Any, ctl: Controller, prefix: str = "ready") -> Any:
    """The controller does the command, but its ack does not arrive in time."""
    inner = ctl.request

    def late(command: str, timeout: float | None = None) -> Reply:
        r = inner(command, timeout)
        if command.startswith(prefix):
            raise RequestTimeout(f"no ack for '{command}' in 0.5 s")
        return r

    rig.link.request = late  # type: ignore[method-assign]
    return inner


def lose_link(rig: Any, ctl: Controller) -> Any:
    rig.core.handle(LinkDisconnected(rig.clock.now_ns(), "tcp", "gone"))
    inner = ctl.request

    def down(command: str, timeout: float | None = None) -> Reply:
        rig.link.commands.append("(not sent) " + command)
        raise LinkNotConnected("the link is not connected")

    rig.link.request = down  # type: ignore[method-assign]
    return inner


# ====================================================================== core-arm F1, rules 1 and 4


def test_preview_open_after_ready_before_send_does_not_arm(tmp_path: Path) -> None:
    rig, ctl = make(tmp_path)
    rig.core.handle(cmd.Ready())  # queued on the arm runner
    rig.core.handle(cmd.SetPreview(True))
    rig.run_jobs()
    assert not ctl.armed and arm_commands(rig) == []
    assert rig.link.commands[-1] == "stop"  # rule 4: the preview always sends stop
    assert not last_arm(rig).armed and rig.core.preview_open


def test_preview_open_while_ready_is_on_its_way_is_checked_at_the_send(tmp_path: Path) -> None:
    rig, ctl = make(tmp_path)
    rig.core.handle(cmd.Ready())
    job = take_job(rig)  # the runner took it; it did not send yet
    rig.core.handle(cmd.SetPreview(True))
    done = finish(rig, job)
    assert isinstance(done.error, ArmNotSent) and "preview" in str(done.error)
    assert not ctl.armed and arm_commands(rig) == []


def test_bench_queued_or_on_its_way_then_preview_open(tmp_path: Path) -> None:
    rig, ctl = make(tmp_path)
    rig.core.handle(cmd.BenchArm(60, confirmed=True))
    rig.core.handle(cmd.SetPreview(True))
    rig.run_jobs()
    assert not ctl.armed and arm_commands(rig) == []
    rig.core.handle(cmd.SetPreview(False))
    rig.core.handle(cmd.BenchArm(60, confirmed=True))
    job = take_job(rig)
    rig.core.handle(cmd.SetPreview(True))
    assert isinstance(finish(rig, job).error, ArmNotSent)
    assert not ctl.armed and arm_commands(rig) == []


def test_disk_critical_after_ready_before_send_does_not_arm(tmp_path: Path) -> None:
    rig, ctl = make(tmp_path)
    rig.core.handle(cmd.Ready())
    job = take_job(rig)
    rig.free_gb = 1.0
    rig.core.check_disk()
    for done in rig.disk_jobs.run():  # the disk result comes while 'ready 300' waits
        rig.core.handle(done)
    assert rig.core.no_arm
    finish(rig, job)
    assert not ctl.armed and arm_commands(rig) == []
    assert "stop" in rig.link.commands  # rule 4: stop also when the app thinks it is idle


def test_arm_ack_while_the_fault_window_is_open_gets_a_stop(tmp_path: Path) -> None:
    """Rule 5: an arm ack that arrives while the fault window is open (its stop is done)
    gets one more stop."""
    rig, ctl = make(tmp_path)
    rig.feed([dumps_record({"t": "fault", "text": "The bank voltage measurement failed."})])
    rig.run_jobs()
    n = rig.link.commands.count("stop")
    ack = reply("ready", text="ARMED (normal arm) for 300 s.")
    rig.core.handle(JobDone(TAG_ARM, Sent(ack, rig.clock.now_ns()), None, {"t_ns": 0}))
    rig.run_jobs()
    assert rig.link.commands.count("stop") == n + 1
    assert last_arm(rig).state == "fault"


# ====================================================================== core-arm F2, decision 1


def test_user_activity_cannot_arm_an_idle_controller(tmp_path: Path) -> None:
    """F2 proof: the firmware disarmed and its idle record was lost. A key other than R sends
    nothing (owner decision 1), also when the ack would time out."""
    rig, ctl = armed_rig(tmp_path)
    ctl.mode = None
    late_ack(rig, ctl)
    rig.at(20.0)
    rig.core.handle(cmd.UserActivity())
    rig.run_jobs()
    assert not ctl.armed and arm_commands(rig) == ["ready 300"]


def test_queued_automatic_extension_is_not_sent_after_state_idle(tmp_path: Path) -> None:
    """F2b with the only extension that a key cannot start: 'ready auto' waits in the queue,
    the arm ends meanwhile. The job checks the arm session at the send: not sent."""
    rig, ctl = armed_rig(tmp_path)
    image = ball_image()
    rig.frame("a", 4.0 + CAM + 0.03, image=image)
    rig.frame("b", 4.0 + CAM + 0.03, image=image)
    rig.feed(rig.lines(1, 4.0), at_s=4.2)
    assert rig.arm_jobs.queued and rig.arm_jobs.queued[0][0] == "arm_auto"
    ctl.mode = None
    rig.feed([dumps_record({"t": "state", "state": "idle", "reason": "The arm time ended."})])
    rig.run_jobs()
    assert arm_commands(rig) == ["ready 300"]
    assert any("Automatic extension not sent" in m for m in rig.messages("info"))


def test_queued_ready_extension_after_state_idle_is_not_sent(tmp_path: Path) -> None:
    """Final check finding F6 (this test said "R means arm" before): a user extension of an
    arm session that ended is not sent. From IDLE it armed without the tee watcher settings of
    an arm from IDLE. The user is told to push R again (an arm from IDLE with the settings)."""
    rig, ctl = armed_rig(tmp_path)
    rig.core.handle(cmd.Ready())  # an extension, queued
    ctl.mode = None
    rig.feed([dumps_record({"t": "state", "state": "idle", "reason": "The arm time ended."})])
    rig.run_jobs()
    assert not ctl.armed and arm_commands(rig) == ["ready 300"]
    assert last_arm(rig).state == "idle"
    assert any("User extension not sent" in m and "Push R" in m for m in rig.messages("info"))
    rig.core.handle(cmd.Ready())  # R again: an arm from IDLE
    rig.run_jobs()
    assert ctl.armed and arm_commands(rig) == ["ready 300", "ready 300"]


# ====================================================================== core-arm F3, rule 2


def test_stop_timeout_then_other_keys_do_not_rearm(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    ctl.lose_state = True  # the idle record of the stop is lost
    late_ack(rig, ctl, "stop")
    rig.at(10.0)
    rig.core.handle(cmd.Stop())
    rig.run_jobs()
    assert not ctl.armed
    state = last_arm(rig)
    assert state.armed and state.state == "stopped" and state.unconfirmed
    assert not rig.core.arm.owned
    rig.at(11.0)
    rig.core.handle(cmd.UserActivity())  # for example a label key after Stop
    real_shot(rig, 1, 12.0)  # a real shot: no automatic extension either
    rig.run_jobs()
    later = after_start(rig)
    assert "ready" not in " ".join(later[later.index("stop") :])
    assert not ctl.armed


def test_fault_stop_fails_then_acknowledge_then_key_does_not_rearm(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    ctl.mode = None  # the monitor disarmed (fault, not latched)
    ctl.stop_error = RequestTimeout("no ack for 'stop'")
    rig.feed(
        [
            dumps_record(
                {
                    "t": "fault",
                    "text": "The bank voltage measurement failed. The strobe is disarmed.",
                }
            )
        ]
    )
    rig.run_jobs()
    ctl.stop_error = None
    rig.core.handle(cmd.AcknowledgeFault())
    rig.at(30.0)
    rig.core.handle(cmd.UserActivity())
    rig.run_jobs()
    assert rig.link.commands.count("ready 300") == 1
    assert not ctl.armed


def test_link_back_after_a_disarm_other_keys_do_not_rearm(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    rig.at(10.0)
    rig.core.handle(LinkDisconnected(rig.clock.now_ns(), "tcp", "gone"))
    assert not rig.core.arm.owned  # a lost link ends the app's arm
    ctl.mode = None  # during the loss: a fault disarmed the strobe; its records were lost
    rig.at(15.0)
    rig.ready()
    rig.core.handle(cmd.UserActivity())
    real_shot(rig, 1, 16.0)
    rig.run_jobs()
    assert rig.link.commands.count("ready 300") == 1 and arm_commands(rig) == ["ready 300"]


# ====================================================================== core-arm F4/F6, rule 3


def test_extension_without_ack_and_lost_state_stays_armed_unconfirmed(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)  # armed at 1 s, end 301 s
    rig.at(250.0)
    ctl.lose_state = True
    inner = late_ack(rig, ctl)
    rig.core.handle(cmd.Ready())  # the firmware extends to 550 s; no ack, no state record
    rig.run_jobs()
    rig.link.request = inner  # type: ignore[method-assign]
    for t in range(251, 320):
        rig.at(float(t))
    state = last_arm(rig)
    assert ctl.armed and state.armed and state.state == "armed" and state.unconfirmed
    assert state.arm_end_ns is not None and state.arm_end_ns >= ctl.end_ns
    assert "Possibly armed" in state.text
    rig.at(state.arm_end_ns / S + 2.5)
    assert not ctl.armed and not last_arm(rig).armed


def test_user_activity_near_the_end_gives_nothing(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    late_ack(rig, ctl)
    rig.at(250.0)
    rig.core.handle(cmd.UserActivity())
    rig.run_jobs()
    assert arm_commands(rig) == ["ready 300"] and last_arm(rig).arm_end_ns == 301 * S


def test_arm_without_ack_and_without_state_record_is_possibly_armed(tmp_path: Path) -> None:
    rig, ctl = make(tmp_path)
    ctl.lose_state = True
    late_ack(rig, ctl)
    rig.at(3.0)
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    state = last_arm(rig)
    assert state.armed and state.state == "armed" and state.unconfirmed
    assert state.arm_end_ns == 303 * S and not rig.core.arm.owned
    assert any("Push R again" in m for m in rig.messages("warning"))
    # A state record confirms the arm.
    rig.feed([dumps_record({"t": "state", "state": "ready", "mode": "normal", "seconds": 290})])
    assert not last_arm(rig).unconfirmed


def test_bench_without_ack_is_possibly_a_bench_arm(tmp_path: Path) -> None:
    rig, ctl = make(tmp_path)
    ctl.lose_state = True
    late_ack(rig, ctl)
    rig.core.handle(cmd.BenchArm(60, confirmed=True))
    rig.run_jobs()
    state = last_arm(rig)
    assert (state.state, state.armed, state.unconfirmed) == ("bench", True, True)


def test_arm_not_sent_is_not_possibly_done(tmp_path: Path) -> None:
    rig, ctl = make(tmp_path)
    rig.core.handle(cmd.Ready())
    job = take_job(rig)
    rig.core.handle(LinkDisconnected(rig.clock.now_ns(), "tcp", "gone"))
    finish(rig, job)
    state = last_arm(rig)
    assert not state.armed and not state.unconfirmed and arm_commands(rig) == []


# ====================================================================== core-arm F5, F7, F8, F9


def test_arm_ack_timeout_with_state_record_is_the_apps_arm(tmp_path: Path) -> None:
    """F5: the state record arrived, the ack was late: the arm is the app's arm, so a real
    shot gives the automatic extension. UserActivity still gives nothing."""
    rig, ctl = make(tmp_path)
    inner = late_ack(rig, ctl)
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    rig.link.request = inner  # type: ignore[method-assign]
    state = last_arm(rig)
    assert state.armed and not state.unconfirmed and rig.core.arm.owned
    assert state.auto_end_ns is not None
    rig.at(20.0)
    rig.core.handle(cmd.UserActivity())
    rig.run_jobs()
    assert arm_commands(rig) == ["ready 300"]
    real_shot(rig, 1, 22.0)
    assert arm_commands(rig) == ["ready 300", "ready auto 300"]


def test_r_after_user_activity_counts_as_ready(tmp_path: Path) -> None:
    """F7: the R key sends UserActivity, then Ready. Near the arm end the controller can be in
    IDLE: Ready arms, and the app keeps the arm (no stop)."""
    rig, ctl = armed_rig(tmp_path)
    ctl.mode = None  # the arm ended; the idle record is still on its way
    rig.at(300.5)
    rig.core.handle(cmd.UserActivity())
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert ctl.armed and arm_commands(rig) == ["ready 300", "ready 300"]
    assert "stop" not in after_start(rig)
    assert last_arm(rig).state == "armed" and rig.core.arm.owned


def test_auto_end_comes_from_the_send_time(tmp_path: Path) -> None:
    """F8: the job waited 0.8 s in the queue: the auto end starts at the send."""
    rig, ctl = make(tmp_path)
    rig.at(5.0)
    rig.core.handle(cmd.Ready())
    rig.at(5.8)
    rig.run_jobs()
    assert last_arm(rig).auto_end_ns == round(5.8 * S) + 3600 * S


def test_stop_drops_a_queued_trig(tmp_path: Path) -> None:
    """F9: Ctrl+T, Esc, R: the trig that waited must not fire on the new arm."""
    rig, ctl = armed_rig(tmp_path)
    rig.core.handle(cmd.ManualTrigger())
    assert "trig" in [t for t, _, _ in rig.link_jobs.queued]
    rig.core.handle(cmd.Stop())
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert "trig" not in rig.link.commands
    assert rig.link.commands[-2:] == ["stop", "ready 300"] and ctl.armed


def test_restart_drops_a_queued_ready(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    rig.at(10.0)
    rig.core.handle(cmd.UserActivity())  # nothing
    rig.core.handle(cmd.Ready())  # queued
    ctl.mode = None  # the controller restarted: IDLE
    rig.core.handle(ControllerRestart(rig.clock.now_ns(), 1234567, 9, make_hello(9), 1))
    assert rig.arm_jobs.queued == []
    rig.run_jobs()
    assert arm_commands(rig) == ["ready 300"] and not ctl.armed
    assert "Push R again" in last_arm(rig).text


# ====================================================================== core-verify N1


def test_n1_preview_opened_while_link_lost_then_link_back_sends_stop(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    rig.at(10.0)
    inner = lose_link(rig, ctl)
    rig.core.handle(cmd.SetPreview(True))
    rig.run_jobs()
    assert last_arm(rig).state == "stopped" and last_arm(rig).armed
    rig.link.request = inner  # type: ignore[method-assign]
    rig.at(12.0)
    rig.ready()
    rig.run_jobs()
    for t in range(13, 60):
        rig.at(float(t))
        rig.run_jobs()
    assert not ctl.armed and "stop" in rig.link.commands
    assert last_arm(rig).state == "idle" and rig.core.preview_open


def test_n1_user_stop_while_link_lost_then_link_back_sends_stop(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    rig.at(10.0)
    inner = lose_link(rig, ctl)
    rig.core.handle(cmd.Stop())
    rig.run_jobs()
    rig.link.request = inner  # type: ignore[method-assign]
    rig.at(12.0)
    rig.ready()
    rig.run_jobs()
    for t in range(13, 60):
        rig.at(float(t))
        rig.run_jobs()
    assert not ctl.armed and "stop" in rig.link.commands
    assert arm_commands(rig) == ["ready 300"] and not rig.core.arm.owned


def test_n1_fault_stop_while_link_lost_then_link_back_sends_stop(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    inner = lose_link(rig, ctl)
    rig.feed([dumps_record({"t": "fault", "text": "The bank voltage measurement failed."})])
    rig.run_jobs()
    rig.link.request = inner  # type: ignore[method-assign]
    rig.ready()
    rig.run_jobs()
    assert not ctl.armed and "stop" in rig.link.commands


def test_n1_state_ready_while_the_fault_window_is_open_gets_a_stop(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    rig.feed([dumps_record({"t": "fault", "text": "The bank voltage measurement failed."})])
    rig.run_jobs()
    n = rig.link.commands.count("stop")
    ctl.mode = "normal"
    ctl.end_ns = rig.clock.now_ns() + 300 * S
    rig.feed([dumps_record({"t": "state", "state": "ready", "mode": "normal", "seconds": 300})])
    rig.run_jobs()
    assert rig.core.arm.fault_active
    assert rig.link.commands.count("stop") == n + 1 and not ctl.armed


def test_ready_after_a_pending_stop_sends_the_stop_first(tmp_path: Path) -> None:
    """Rule 2: Ready ends the stop intention; the runner sends the waiting stop first."""
    rig, ctl = armed_rig(tmp_path)
    rig.core.handle(cmd.Stop())
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert rig.link.commands[-2:] == ["stop", "ready 300"] and ctl.armed
    assert last_arm(rig).state == "armed" and not last_arm(rig).unconfirmed


def test_repeated_stop_sends_one_stop(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    for _ in range(3):
        rig.core.handle(cmd.Stop())
    rig.run_jobs()
    assert after_start(rig).count("stop") == 1 and not ctl.armed


def test_preview_stop_while_idle_and_link_lost_is_sent_when_the_link_is_back(
    tmp_path: Path,
) -> None:
    """The app thinks that the strobe is idle, but an arm can be on its way: the preview stop
    stays an intention until the link is back."""
    rig, ctl = make(tmp_path)
    inner = lose_link(rig, ctl)
    rig.core.handle(cmd.SetPreview(True))
    rig.run_jobs()
    assert "stop" not in after_start(rig) and rig.core.arm.stop_pending
    rig.link.request = inner  # type: ignore[method-assign]
    rig.ready()
    assert rig.link.commands[-1] == "stop" and not rig.core.arm.stop_pending
