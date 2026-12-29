"""A problem of the tee watcher is not a fault of the strobe (issue #560, decision D13).

The ``stop`` is the same as for a fault of the controller, but there is no fault window and no
acknowledgement. Thus these tests show that nothing except a ``Ready`` (or a bench arm) of the
user after the problem arms the strobe again or keeps it armed.

``Controller`` is the arm part of the firmware. The first part gives the problem direct to the
arm manager; the second part gets it from the health check of the tee watcher.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from core_rig import S, reply, tee_problems
from test_board_capture import ONE, BoardRig, Images, pictures  # noqa: F401
from test_calibration_calframes import CALFRAMES, CalRig
from test_core_arm import (
    FW_MEASURE,
    Controller,
    arm_commands,
    armed_rig,
    last_arm,
    real_shot,
)
from test_core_arm_fixes import finish, late_ack, lose_link, take_job
from test_tee_core import TeeRig, _armed_and_watching
from test_tee_stream_flashes import StreamRig

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.arm import TAG_ARM, ArmNotSent, Sent
from flopshot.core.jobs import JobDone, run_job
from flopshot.link.client import LinkDisconnected, LinkNotConnected, RequestTimeout
from flopshot.link.protocol import dumps_record

TEXT = "Watch flash not seen. The app stopped the strobe. Push R to arm again."


def problem(rig: Any) -> None:
    rig.core.arm.tee_problem("flash_not_seen", TEXT, None)


def fault(rig: Any, text: str = FW_MEASURE) -> None:
    rig.feed([dumps_record({"t": "fault", "text": text})])


def stops(rig: Any) -> int:
    return rig.link.commands.count("stop")


def foreign_arm(rig: Any, ctl: Controller) -> None:
    """The controller arms, and no command of the app asked for it."""
    ctl.mode, ctl.end_ns = "normal", rig.clock.now_ns() + 300 * S
    rig.state_ready()
    rig.run_jobs()


def other_input(rig: Any, t: float) -> None:
    """All that can extend an arm, but not Ready: keys, a real shot, ticks."""
    rig.at(t)
    rig.core.handle(cmd.UserActivity())
    real_shot(rig, 1, t + 1.0)
    for k in range(2, 20):
        rig.at(t + k)
        rig.core.handle(cmd.UserActivity())
        rig.run_jobs()


# ====================================================================== the stop


def test_one_stop_one_event_and_no_fault_window(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    n = stops(rig)
    problem(rig)
    # The stop intention at once, as for Stop: armed until the controller confirms it.
    state = last_arm(rig)
    assert (state.state, state.armed, state.unconfirmed) == ("stopped", True, True)
    assert not rig.core.arm.owned and rig.core.arm.stop_pending
    rig.run_jobs()
    assert stops(rig) == n + 1 and not ctl.armed
    (event,) = tee_problems(rig)
    assert (event.kind, event.text, event.camera) == ("flash_not_seen", TEXT, None)
    state = last_arm(rig)
    assert (state.state, state.armed, state.can_arm, state.reason) == ("idle", False, True, "")
    for text in [state.text, *[e.text for e in rig.of(out.ArmState)]]:
        assert "fault" not in text.lower()
    assert "tee watcher" in state.text and "Push R to arm again." in state.text
    assert rig.messages("error") == [TEXT]
    # A tick, a key and a shot send nothing more.
    other_input(rig, 10.0)
    assert stops(rig) == n + 1 and arm_commands(rig) == ["ready 300"]
    # An acknowledgement of a fault window that does not exist does nothing.
    rig.core.handle(cmd.AcknowledgeFault())
    assert not rig.of(out.FaultCleared) and rig.core.arm.tee_stopped


def test_the_same_stop_as_for_a_fault(tmp_path: Path) -> None:
    """The commands and the arm states up to the confirmation are those of ``Stop``, and the
    queued ``ready``, ``ball present`` and ``trig`` do not go."""

    def commands(folder: str, give: Any) -> list[str]:
        path = tmp_path / folder
        path.mkdir()
        rig, _ = armed_rig(path)
        rig.core.handle(cmd.Ready())  # an extension in the queue
        rig.core.handle(cmd.ManualTrigger())
        rig.core.arm._gate_jobs.submit("gate_open", lambda: rig.link.request("ball present"))
        rig.core.arm._gate_open_out = 1
        give(rig)
        assert rig.core.arm._gate_open_out == 0
        rig.run_jobs()
        return list(rig.link.commands)

    want = commands("fault", fault)
    assert commands("problem", problem) == want
    assert commands("stop", lambda rig: rig.core.handle(cmd.Stop())) == want
    assert want[-1] == "stop" and "trig" not in want and "ball present" not in want


# ====================================================================== a Ready of before


def test_a_ready_that_waits_does_not_go(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    rig.core.handle(cmd.Ready())
    problem(rig)
    rig.run_jobs()
    assert arm_commands(rig) == ["ready 300"] and not ctl.armed
    assert last_arm(rig).state == "idle"


def test_a_ready_that_the_runner_took_does_not_go(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    rig.core.handle(cmd.Ready())
    job = take_job(rig)
    problem(rig)
    done = finish(rig, job)
    assert isinstance(done.error, ArmNotSent) and not ctl.armed
    assert arm_commands(rig) == ["ready 300"] and last_arm(rig).state == "idle"


@pytest.mark.parametrize("answer", ["ack", "no answer"])
def test_a_ready_that_crossed_the_stop_gets_one_more_stop(tmp_path: Path, answer: str) -> None:
    """The arm command is on the wire at the problem and arrives after the ``stop``."""
    rig, ctl = armed_rig(tmp_path)
    n = stops(rig)
    rig.core.handle(cmd.Ready())
    job = take_job(rig)
    if answer == "no answer":
        late_ack(rig, ctl)
    done: list[JobDone] = []
    inner = rig.link.request

    def request(command: str, timeout: float | None = None) -> Any:
        if command.startswith("ready"):  # past the last check: the problem comes now
            problem(rig)
            for d in rig.stop_jobs.run():
                rig.core.handle(d)
            assert not ctl.armed and last_arm(rig).state == "stopped"
        return inner(command, timeout)

    rig.link.request = request  # type: ignore[method-assign]
    done.append(run_job(*job))
    assert ctl.armed  # it armed after the stop
    rig.core.handle(done[0])
    rig.run_jobs()
    assert not ctl.armed and stops(rig) >= n + 2
    assert last_arm(rig).state == "idle" and len(tee_problems(rig)) == 1
    other_input(rig, 10.0)
    assert not ctl.armed


def test_an_automatic_extension_that_waits_does_not_go(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    n = stops(rig)
    run_jobs = rig.run_jobs
    rig.run_jobs = lambda: None  # type: ignore[method-assign]
    real_shot(rig, 1, 10.0)
    rig.run_jobs = run_jobs  # type: ignore[method-assign]
    assert [tag for tag, *_ in rig.arm_jobs.queued] == ["arm_auto"]
    problem(rig)
    rig.run_jobs()
    assert arm_commands(rig) == ["ready 300"] and stops(rig) == n + 1 and not ctl.armed


# ====================================================================== later signs of an arm


def test_an_arm_without_a_new_ready_gets_a_stop(tmp_path: Path) -> None:
    """As with an open fault window before: an arm that shows after the confirmed ``stop``."""
    rig, ctl = armed_rig(tmp_path)
    problem(rig)
    rig.run_jobs()
    n = stops(rig)
    foreign_arm(rig, ctl)
    assert stops(rig) == n + 1 and not ctl.armed
    ack = reply("ready", text="ARMED (normal arm) for 300 s.")
    rig.core.handle(JobDone(TAG_ARM, Sent(ack, rig.clock.now_ns()), None, {"t_ns": 0}))
    rig.run_jobs()
    assert stops(rig) == n + 2 and last_arm(rig).state == "idle"
    assert len(tee_problems(rig)) == 1  # one event for the problem


def test_after_a_restart_too(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    problem(rig)
    rig.core.arm.on_restart()
    rig.run_jobs()
    n = stops(rig)
    foreign_arm(rig, ctl)
    assert stops(rig) == n + 1 and not ctl.armed


def test_a_stop_that_gets_no_answer(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    end = last_arm(rig).arm_end_ns
    ctl.stop_error = RequestTimeout("no ack for 'stop'")
    problem(rig)
    rig.run_jobs()
    state = last_arm(rig)
    assert rig.stop_jobs.tags.count("arm_stop") == 1 + 2  # at once one more time
    assert (state.state, state.armed, state.unconfirmed) == ("stopped", True, True)
    assert state.arm_end_ns == end and ctl.armed
    other_input(rig, 10.0)  # nothing extends the arm that the stop did not reach
    assert arm_commands(rig) == ["ready 300"] and last_arm(rig).arm_end_ns == end
    ctl.stop_error = None
    rig.state_ready(290)  # a record shows that it is armed still
    rig.run_jobs()
    assert not ctl.armed and last_arm(rig).state == "idle"


def test_a_link_that_is_lost_at_the_problem_and_comes_back(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    inner = lose_link(rig, ctl)
    problem(rig)
    rig.run_jobs()
    state = last_arm(rig)
    assert (state.state, state.armed) == ("stopped", True) and ctl.armed
    rig.core.handle(cmd.Ready())  # refused: no link. It does not end the stop intention.
    rig.run_jobs()
    assert rig.core.arm.stop_pending and rig.core.arm.tee_stopped
    rig.link.request = inner  # type: ignore[method-assign]
    rig.at(12.0)
    rig.ready()
    rig.run_jobs()
    assert not ctl.armed and rig.link.commands[-1] == "stop"
    other_input(rig, 20.0)
    assert not ctl.armed and arm_commands(rig) == ["ready 300"]


def test_a_link_that_comes_back_after_the_end_of_the_arm_time(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    inner = lose_link(rig, ctl)
    problem(rig)
    rig.run_jobs()
    rig.at(400.0)
    assert last_arm(rig).state == "idle"
    rig.link.request = inner  # type: ignore[method-assign]
    rig.ready()
    rig.run_jobs()
    n = stops(rig)
    foreign_arm(rig, ctl)
    assert stops(rig) == n + 1 and not ctl.armed


# ====================================================================== R after the problem


def test_ready_arms_with_no_acknowledgement(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    problem(rig)
    rig.run_jobs()
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert ctl.armed and arm_commands(rig) == ["ready 300", "ready 300"]
    state = last_arm(rig)
    assert state.state == "armed" and "tee watcher" not in state.text
    assert rig.core.arm.owned and not rig.core.arm.tee_stopped


def test_ready_before_the_confirmation_goes_after_the_stop(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    problem(rig)
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert rig.link.commands[-2:] == ["stop", "ready 300"] and ctl.armed


def test_bench_arm_after_the_problem(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    problem(rig)
    rig.run_jobs()
    rig.core.handle(cmd.BenchArm(60, confirmed=False))
    assert rig.core.arm.tee_stopped  # refused: not a decision of the user
    rig.core.handle(cmd.BenchArm(60, confirmed=True))
    rig.run_jobs()
    assert ctl.mode == "bench" and last_arm(rig).state == "bench"


def test_the_usual_checks_refuse_the_ready(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    problem(rig)
    rig.run_jobs()
    rig.core.handle(cmd.SetPreview(True))
    rig.run_jobs()
    assert not last_arm(rig).can_arm
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert not ctl.armed and arm_commands(rig) == ["ready 300"]
    assert rig.core.arm.tee_stopped


# ====================================================================== with a controller fault


def test_a_controller_fault_after_the_problem_has_its_window(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    problem(rig)
    fault(rig)  # before the stop is confirmed
    assert [f.text for f in rig.of(out.FaultRaised)] == [FW_MEASURE]
    assert last_arm(rig).state == "fault"
    rig.run_jobs()
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert not ctl.armed and "Close the fault window first" in rig.messages("warning")[-1]
    rig.core.handle(cmd.AcknowledgeFault())
    assert len(rig.of(out.FaultCleared)) == 1 and last_arm(rig).state == "idle"
    n = stops(rig)
    foreign_arm(rig, ctl)  # the acknowledgement is not a Ready
    assert not ctl.armed and stops(rig) == n + 1
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert ctl.armed


def test_a_controller_fault_after_the_confirmed_stop(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    problem(rig)
    rig.run_jobs()
    fault(rig)
    rig.run_jobs()
    assert len(rig.of(out.FaultRaised)) == 1 and last_arm(rig).state == "fault"
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert not ctl.armed


def test_a_problem_while_a_controller_fault_is_open(tmp_path: Path) -> None:
    """The ``stop`` of the fault went. The fault window tells what to do: no second event that
    tells "Push R". The message area tells the problem."""
    rig, ctl = armed_rig(tmp_path)
    fault(rig)
    problem(rig)
    rig.run_jobs()
    n = stops(rig)
    assert len(rig.of(out.FaultRaised)) == 1 and not rig.of(out.TeeWatchProblem)
    assert rig.messages("error") == [FW_MEASURE, TEXT] and not ctl.armed
    assert last_arm(rig).state == "fault" and "tee watcher" not in last_arm(rig).text
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert not ctl.armed and stops(rig) == n  # refused: the window is open
    rig.core.handle(cmd.AcknowledgeFault())
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert ctl.armed


def test_a_problem_in_a_new_arm_while_the_window_of_a_fault_is_open(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    fault(rig)
    rig.run_jobs()
    ctl.mode, ctl.end_ns = "normal", rig.clock.now_ns() + 300 * S
    ctl.stop_error = RequestTimeout("no ack for 'stop'")
    rig.state_ready()  # an arm that the app did not start: the stop fails
    rig.run_jobs()
    ctl.stop_error = None
    problem(rig)
    rig.run_jobs()
    assert not ctl.armed and len(rig.of(out.TeeWatchProblem)) == 1
    assert last_arm(rig).state == "fault"


# ====================================================================== the health check


def _dark(tmp_path: Path) -> TeeRig:
    """Armed and watching with a dark strobe until the problem."""
    t = _armed_and_watching(tmp_path)
    t.scene.remove()
    t.watch_frames(4.3, lit_ok=False)
    assert len(tee_problems(t.rig)) == 1
    return t


def _refuse_settings(t: TeeRig) -> None:
    """The controller is armed still: it refuses the watch settings of an arm job."""
    refused = "Refused: change the watch settings while the strobe is disarmed."
    for c in ("watch_hz", "ball_gate", "watch_flash_div"):
        for v in (0, 1, 2, 19):
            t.rig.link.replies[f"set {c} {v}"] = reply("set", ok=False, text=refused)


def test_the_tee_state_keeps_the_problem_until_the_next_arm(tmp_path: Path) -> None:
    t = _dark(tmp_path)
    event = t.tee_events()[-1]
    assert event.flash_ok is False
    assert event.reason == "Watch flash not seen. Push R to arm again."
    text = tee_problems(t.rig)[0].text
    assert text.endswith("Push R to arm again.") and "fault" not in text.lower()
    assert text in t.rig.messages("error")
    t.tick(20.0)
    assert t.tee_events()[-1].flash_ok is False
    t.arm()
    event = t.tee_events()[-1]
    assert event.flash_ok is None and event.reason == ""


def test_the_health_check_operates_again_after_the_next_ready(tmp_path: Path) -> None:
    t = _dark(tmp_path)
    n = t.sent().count("stop")
    t.tick(8.0)
    t.arm()
    assert t.sent()[-1] == "ready 300"
    t.watch_start(9.0)
    t.state(gate="closed", watch=True)
    t.watch_frames(1.9, lit_ok=False)
    assert len(tee_problems(t.rig)) == 1 and t.sent().count("stop") == n  # the first 2 s
    t.watch_frames(2.4, lit_ok=False)
    assert len(tee_problems(t.rig)) == 2 and t.sent().count("stop") == n + 1
    # And a working strobe is not stopped.
    t.tick(20.0)
    t.arm()
    t.watch_start(21.0)
    t.state(gate="closed", watch=True)
    t.watch_frames(5.0)
    assert len(tee_problems(t.rig)) == 2 and t.tee_events()[-1].flash_ok is True


def test_ready_when_the_stop_did_not_reach_the_controller(tmp_path: Path) -> None:
    """The strobe stayed armed, thus R extends the arm and the same watch run goes on. The
    health check must not stay off for it."""
    t = _armed_and_watching(tmp_path)
    t.scene.remove()
    t.rig.link.replies["stop"] = RequestTimeout("no ack for 'stop'")
    t.watch_frames(4.3, lit_ok=False)
    assert len(tee_problems(t.rig)) == 1
    assert t.rig.of(out.ArmState)[-1].state == "stopped"
    del t.rig.link.replies["stop"]
    _refuse_settings(t)
    t.core.handle(cmd.Ready())
    t.rig.run_jobs()
    t.state(gate="closed", watch=True)  # an extension: the watch run did not end
    assert t.core.tee.active and t.core.arm.controller == "armed"
    n = t.sent().count("stop")
    t.watch_frames(1.8, lit_ok=False)
    assert t.sent().count("stop") == n  # 2 s for the new arm
    t.watch_frames(0.6, lit_ok=False)
    assert len(tee_problems(t.rig)) == 2 and t.sent().count("stop") == n + 1


def _ready_that_does_not_go(t: TeeRig) -> None:
    """R, then the link is lost before its job runs. The link comes back."""
    t.core.handle(cmd.Ready())
    t.core.handle(LinkDisconnected(t.rig.clock.now_ns(), "x", "lost"))
    t.rig.link.replies["get"] = LinkNotConnected("lost")
    t.rig.run_jobs()
    assert "Ready not sent" in last_arm(t.rig).text
    del t.rig.link.replies["stop"], t.rig.link.replies["get"]
    t.rig.ready(proto=3)
    t.rig.run_jobs()
    t.state(gate="closed", watch=True)
    assert last_arm(t.rig).state == "armed" and t.core.tee.active


def _armed_after_a_lost_stop_and_a_lost_ready(tmp_path: Path) -> TeeRig:
    """The ``stop`` of the problem gets no answer, and the link is lost before the job of the
    next R runs. The link is back: the strobe is armed still, with the same watch run."""
    t = _armed_and_watching(tmp_path)
    t.scene.remove()
    t.rig.link.replies["stop"] = RequestTimeout("no ack for 'stop'")
    t.watch_frames(4.3, lit_ok=False)
    assert len(tee_problems(t.rig)) == 1
    _ready_that_does_not_go(t)
    return t


def test_the_health_check_operates_again_after_a_ready_that_did_not_go(tmp_path: Path) -> None:
    """The first R did not go. The second R is an extension with no tee watcher settings."""
    t = _armed_after_a_lost_stop_and_a_lost_ready(tmp_path)
    n = t.sent().count("stop")
    t.core.handle(cmd.Ready())
    t.rig.run_jobs()
    assert t.sent()[-1] == "ready 300" and t.sent().count("stop") == n
    event = t.tee_events()[-1]
    assert event.flash_ok is None and event.reason == ""
    t.watch_frames(1.8, lit_ok=False)
    assert t.sent().count("stop") == n  # 2 s for the extension
    t.watch_frames(0.6, lit_ok=False)
    assert len(tee_problems(t.rig)) == 2 and t.sent().count("stop") == n + 1


def test_a_working_strobe_is_not_stopped_after_that_ready(tmp_path: Path) -> None:
    t = _armed_after_a_lost_stop_and_a_lost_ready(tmp_path)
    n = t.sent().count("stop")
    t.core.handle(cmd.Ready())
    t.rig.run_jobs()
    t.watch_frames(5.0)
    assert len(tee_problems(t.rig)) == 1 and t.sent().count("stop") == n
    assert t.tee_events()[-1].flash_ok is True


@pytest.mark.parametrize("late", [False, True])
def test_a_state_record_confirms_the_ready_when_its_ack_is_lost(tmp_path: Path, late: bool) -> None:
    t = _armed_after_a_lost_stop_and_a_lost_ready(tmp_path)
    n = t.sent().count("stop")
    t.rig.link.replies["ready"] = RequestTimeout("no ack for 'ready'")
    t.watch_frames(0.3, lit_ok=False)
    t.core.handle(cmd.Ready())
    if late:
        t.rig.run_jobs()
        assert t.core.tee.flash_ok is False  # the controller confirmed nothing yet
    t.state(gate="closed", watch=True)
    assert t.core.tee.flash_ok is None
    t.watch_frames(2.4, lit_ok=False)
    assert len(tee_problems(t.rig)) == 2 and t.sent().count("stop") == n + 1


def test_an_older_ready_without_an_answer_does_not_count(tmp_path: Path) -> None:
    """The R of before the problem got no answer. The R after the problem did not go."""
    t = _armed_after_a_lost_stop_and_a_lost_ready(tmp_path)
    t.rig.link.replies["ready"] = RequestTimeout("no ack for 'ready'")
    t.watch_frames(0.3, lit_ok=False)
    t.core.handle(cmd.Ready())
    t.rig.run_jobs()
    assert last_arm(t.rig).unconfirmed
    t.rig.link.replies["stop"] = RequestTimeout("no ack for 'stop'")
    problem(t.rig)
    t.rig.run_jobs()
    _ready_that_does_not_go(t)
    assert t.core.tee.runs[-1].faulted and t.core.tee.flash_ok is False


def test_only_a_confirmed_ready_starts_the_health_check_again(tmp_path: Path) -> None:
    """Not the link that comes back, not a refused extension, and nothing after a new problem."""
    t = _armed_after_a_lost_stop_and_a_lost_ready(tmp_path)
    run = t.core.tee.runs[-1]
    assert run.faulted and t.core.tee.flash_ok is False
    t.rig.link.replies["ready"] = reply("ready", ok=False, text="Refused: bank low")
    t.core.handle(cmd.Ready())
    t.rig.run_jobs()
    assert run.faulted and t.core.tee.flash_ok is False
    problem(t.rig)
    t.core.tee.on_user_arm()
    assert run.faulted and t.core.tee.flash_ok is False


def test_the_health_check_in_stream_mode_after_a_lost_stop(tmp_path: Path) -> None:
    """As in trigger mode, the check starts again 2 s after the R: the dark windows of before do
    not count for a strobe that operates again."""
    t = StreamRig(tmp_path)
    t.scene.remove()
    t.dark = "ab"
    t.watch_on()
    t.rig.link.replies["stop"] = RequestTimeout("no ack for 'stop'")
    t.run(4.7)
    assert len(tee_problems(t.rig)) == 1
    del t.rig.link.replies["stop"]
    _refuse_settings(t)
    t.core.handle(cmd.Ready())
    t.rig.run_jobs()
    n = t.sent().count("stop")
    t.dark = ""
    t.run(5.0)
    assert len(tee_problems(t.rig)) == 1 and t.sent().count("stop") == n
    assert t.core.tee.flash_ok is True and t.core.arm.controller == "armed"
    t.dark = "ab"
    t.run(3.0)
    assert len(tee_problems(t.rig)) == 2 and t.sent().count("stop") == n + 1


def test_the_result_of_an_older_ready_does_not_hide_the_problem(tmp_path: Path) -> None:
    """The job of a Ready (R after Esc) sends its settings when the old run gives the problem.
    The job stops, and its result comes to the tee watcher after the problem."""
    t = _armed_and_watching(tmp_path)
    t.scene.remove()
    t.watch_frames(4.0)
    t.core.handle(cmd.Stop())
    t.core.handle(cmd.Ready())
    run = t.core.tee.runs[-1]
    inner = t.rig.link.request
    prepared: list[object] = []
    on_arm_prep = t.core.tee.on_arm_prep
    given: list[str] = []

    def request(command: str, timeout: float | None = None) -> Any:
        if command == "get" and not given:
            given.append(command)
            t.core.tee._problem(run, "no_frames", "No watch frames (camera B)", "b")
        return inner(command, timeout)

    def result(prep: object) -> None:
        prepared.append(prep)
        on_arm_prep(prep)

    t.rig.link.request = request  # type: ignore[method-assign]
    t.core.tee.on_arm_prep = result  # type: ignore[method-assign]
    t.rig.run_jobs()
    assert given and len(prepared) == 1  # the result came after the problem
    assert not [c for c in t.sent() if c.startswith("ready")][1:]  # the arm command did not go
    event = t.tee_events()[-1]
    assert event.flash_ok is False and "No watch frames (camera B)" in event.reason
    assert tee_problems(t.rig)[0].camera == "b"


# ====================================================================== the calibrations


def test_during_the_calibration_frames(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    t = CalRig(tmp_path, monkeypatch)
    t.run()
    t.frames(t.start(), 3)
    problem(t.rig)
    t.wait(0.05)
    assert t.solves == [] and t.sent().count(CALFRAMES) == 1
    record = t.calibration_record()
    assert record["status"] == "partial"
    assert "the tee watcher stopped the strobe" in record["error"]
    t.wait(5.0)
    assert t.sent().count(CALFRAMES) == 1 and not t.rig.of(out.FaultRaised)
    assert t.cal.session_cal_active  # the ball gate stays closed


def test_during_the_pictures_of_the_board(
    tmp_path: Path,
    pictures: list[Images],  # noqa: F811
) -> None:
    t = BoardRig(tmp_path)
    t.begin()
    t.pose(pictures[0])
    problem(t.rig)
    t.rig.run_jobs()
    t.disarm()
    t.wait(0.05)
    event = t.last()
    assert event.phase == "paused" and event.can_continue and event.pictures == 1
    assert "The tee watcher stopped the strobe" in event.text
    count = t.sent().count(ONE)
    t.wait(10.0)
    assert t.sent().count(ONE) == count and t.sent().count("ready 300") == 1
    t.arm()
    t.begin(resume=True)
    assert t.pose(pictures[1]).pictures == 2
