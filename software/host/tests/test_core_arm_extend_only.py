"""The extend-only command (issue #50, protocol 5): a key of the main window other than Ready
extends the app's arm, and it never arms. The rig of tests/test_core_arm.py with a fake
controller that has the command as firmware 0.7.0. The fallback (protocol 4 or less) is in
tests/test_core_arm.py."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
import test_core_arm
from core_rig import Rig, S, make_hello, reply
from test_core_arm import (
    ARM_END_GRACE_NS,
    Controller,
    arm_commands,
    last_arm,
    real_shot,
)
from test_core_arm_fixes import finish, late_ack, take_job
from test_core_stop_path import Rig as ThreadRig
from test_core_stop_path import SlowLink

from flopshot.core import commands as cmd
from flopshot.core.arm import TAG_AUTO, TAG_EXTEND, ArmNotSent
from flopshot.core.jobs import run_job
from flopshot.link.client import ControllerRestart, LinkDisconnected, Reply, RequestTimeout
from flopshot.link.protocol import dumps_record

EXTEND = "ready extend 300"
UNEXPECTED = "armed for an extension by a key"


class Controller5(Controller):
    """Firmware 0.7.0: ``ready extend`` only extends a normal arm."""

    def ready(self, args: list[str]) -> Reply:
        if args[0] != "extend":
            return super().ready(args)
        if not self.armed:
            self.mode = None
            return reply(
                "ready",
                ok=False,
                text="Refused: An extend-only command cannot start an arm. Use 'ready [seconds]'.",
            )
        return super().ready(args[1:])  # armed: a user extension (or a bench arm: refused)


@pytest.fixture(autouse=True)
def _controller5(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(test_core_arm, "Controller", Controller5)


def make(tmp_path: Path) -> tuple[Rig, Controller]:
    return test_core_arm.make(tmp_path, proto=5)


def armed_rig(tmp_path: Path) -> tuple[Rig, Controller]:
    """Armed at 1 s, until 301 s."""
    rig, ctl = make(tmp_path)
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert ctl.armed and rig.core.arm.owned and arm_commands(rig) == ["ready 300"]
    return rig, ctl


def after_start(rig: Rig) -> list[str]:
    """Without ``get``: the tee watcher settings before an arm from IDLE (protocol 3)."""
    return [c for c in test_core_arm.after_start(rig) if c != "get"]


def key(rig: Rig) -> None:
    rig.core.handle(cmd.UserActivity())


def idle(rig: Rig, reason: str = "The arm time ended.") -> None:
    rig.feed([dumps_record({"t": "state", "state": "idle", "reason": reason})])


def on_wire(rig: Rig, ctl: Controller, during: Any) -> None:
    """``during(command)`` runs while the command is on its way, before the controller."""
    inner = ctl.request

    def wrapped(command: str, timeout: float | None = None) -> Reply:
        during(command)
        return inner(command, timeout)

    rig.link.request = wrapped  # type: ignore[method-assign]


# ====================================================================== it extends


def test_a_key_extends_the_apps_arm(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    rig.at(10.0)
    key(rig)
    key(rig)  # the first one waits in the queue: absorbed
    rig.at(10.3)
    rig.run_jobs()
    assert arm_commands(rig) == ["ready 300", EXTEND]
    state = last_arm(rig)
    assert state.state == "armed" and not state.unconfirmed
    assert state.arm_end_ns == ctl.end_ns == round(10.3 * S) + 300 * S
    assert state.auto_end_ns == round(10.3 * S) + 3600 * S  # the time of the last key
    rig.at(20.0)
    key(rig)
    rig.run_jobs()
    assert arm_commands(rig)[-2:] == [EXTEND, EXTEND]


def test_it_uses_the_arm_time_setting(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    rig.core.handle(cmd.SetArmTime(120))
    rig.run_jobs()
    assert arm_commands(rig) == ["ready 300"]  # the setting alone sends nothing
    key(rig)
    rig.run_jobs()
    assert arm_commands(rig)[-1] == "ready extend 120"


def test_the_ready_key_still_sends_ready(tmp_path: Path) -> None:
    """R: UserActivity, then Ready. The extension that waits goes away; ``ready`` goes. One
    that is on its way does not absorb Ready."""
    rig, ctl = armed_rig(tmp_path)
    key(rig)
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert arm_commands(rig) == ["ready 300", "ready 300"]
    assert rig.core.arm._arm_running == [] and not rig.core.arm.arm_jobs_out
    key(rig)
    job = take_job(rig)
    rig.core.handle(cmd.Ready())
    key(rig)  # Ready waits: absorbed
    finish(rig, job)
    assert arm_commands(rig)[2:] == [EXTEND, "ready 300"]


def test_ready_drops_only_the_extend_only_job(tmp_path: Path) -> None:
    """The jobs that Ready does not drop keep their place in the list of the jobs on their
    way: a stop still finds the automatic extension that crossed it."""
    rig, ctl = armed_rig(tmp_path)
    key(rig)
    results = [{"name": n, "pass": True} for n in test_core_arm.REAL]
    rig.core.arm.on_record("shot", {"results": results})
    rig.core.handle(cmd.Ready())
    assert [j[0] for j in rig.arm_jobs.queued] == [TAG_AUTO, "arm_user"]
    assert [j.tag for j in rig.core.arm._arm_running] == [TAG_AUTO, "arm_user"]


# ====================================================================== it never arms


def test_nothing_goes_when_the_strobe_is_not_armed(tmp_path: Path) -> None:
    rig, ctl = make(tmp_path)
    n = len(rig.messages())
    key(rig)
    rig.run_jobs()
    assert arm_commands(rig) == [] and not ctl.armed
    assert len(rig.messages()) == n  # no warning: the user did not ask for an arm


def test_the_race_of_issue_50(tmp_path: Path) -> None:
    """The controller disarms while the extension is on its way: refused, still disarmed, and
    the app sends nothing in its place (no Ready, no stop)."""
    rig, ctl = armed_rig(tmp_path)
    rig.at(100.0)

    def disarm(command: str) -> None:
        if command == EXTEND:
            ctl.mode = None

    on_wire(rig, ctl, disarm)
    key(rig)
    rig.run_jobs()
    idle(rig)
    rig.run_jobs()
    assert not ctl.armed and after_start(rig) == ["ready 300", EXTEND]
    assert last_arm(rig).state == "idle"
    assert any("Extension by a key refused" in m for m in rig.messages("info"))
    assert not any("Extension by a key" in m for m in rig.messages("warning"))


def test_idle_record_before_the_send_sends_nothing_and_does_not_arm_again(
    tmp_path: Path,
) -> None:
    """The arm session ended while the extension waited: not sent. The Ready key arms again
    in this case (``_rearm``); another key must not."""
    rig, ctl = armed_rig(tmp_path)
    key(rig)
    job = take_job(rig)
    ctl.mode = None
    idle(rig)
    assert isinstance(finish(rig, job).error, ArmNotSent)
    assert after_start(rig) == ["ready 300"] and not ctl.armed


def test_a_new_arm_session_does_not_get_the_old_extension(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    key(rig)
    job = take_job(rig)
    idle(rig)
    rig.state_ready(seconds=200)
    rig.core.arm.owned = True
    assert isinstance(finish(rig, job).error, ArmNotSent)
    assert EXTEND not in arm_commands(rig)


def test_an_ack_that_shows_a_new_arm_gets_a_stop(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    inner = ctl.request

    def fresh(command: str, timeout: float | None = None) -> Reply:
        if command == EXTEND:
            rig.link.commands.append(command)
            return reply("ready", text="ARMED (normal arm) for 300 s.")
        return inner(command, timeout)

    rig.link.request = fresh  # type: ignore[method-assign]
    key(rig)
    rig.run_jobs()
    assert rig.link.commands[-2:] == [EXTEND, "stop"] and not ctl.armed
    assert any("armed for an extension by a key" in m for m in rig.messages("warning"))


@pytest.mark.parametrize("timed_out", [False, True])
def test_a_state_record_that_shows_a_new_arm_gets_a_stop(tmp_path: Path, timed_out: bool) -> None:
    """The records say idle, then ready, and the user did not push Ready: a new arm. Also
    after the time-out of the extension."""
    rig, ctl = armed_rig(tmp_path)

    def lost(command: str) -> None:
        if command == EXTEND:
            raise RequestTimeout("no ack")

    on_wire(rig, ctl, lost)
    key(rig)
    job = take_job(rig)
    if timed_out:
        finish(rig, job)
    idle(rig)
    rig.state_ready()
    rig.run_jobs()
    assert after_start(rig)[-1] == "stop" and not ctl.armed
    if not timed_out:  # its result is not known yet: the stop stays (a doubt shows as armed)
        assert last_arm(rig).state == "stopped"
        assert isinstance(finish(rig, job).error, ArmNotSent)
    assert last_arm(rig).state == "idle"


def test_ready_after_an_unanswered_extension_is_a_normal_arm(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    inner = late_ack(rig, ctl, EXTEND)
    key(rig)
    rig.run_jobs()
    rig.link.request = inner  # type: ignore[method-assign]
    ctl.mode = None
    idle(rig)
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert ctl.armed and last_arm(rig).state == "armed" and "stop" not in after_start(rig)


def test_a_key_after_stop_and_ready_does_not_stop_the_arm_of_ready(tmp_path: Path) -> None:
    """Esc, R, a late ``state`` record, one more key, all before the result of the ``stop``.
    The arm after the ``idle`` is the arm of the R, not an arm by the extension."""
    rig, ctl = armed_rig(tmp_path)
    rig.core.handle(cmd.Stop())
    rig.core.handle(cmd.Ready())
    rig.state_ready()  # it was on its way before the stop (for example the ball gate)
    key(rig)
    rig.run_jobs()
    assert after_start(rig) == ["ready 300", "stop", "ready 300"]
    assert_armed_by_ready(rig, ctl)


def test_a_key_before_and_after_stop_and_ready_does_not_stop_the_arm(tmp_path: Path) -> None:
    """The same with an extension on its way: Esc and R come before the controller does it,
    and its ``state`` record and its ``ack`` come after the R."""
    rig, ctl = armed_rig(tmp_path)

    def esc_and_r(command: str) -> None:
        if command == EXTEND:
            rig.core.handle(cmd.Stop())
            rig.core.handle(cmd.Ready())

    inner = ctl.request
    on_wire(rig, ctl, esc_and_r)
    key(rig)
    _, fn, data = take_job(rig)
    rig.core.handle(run_job(TAG_EXTEND, fn, data))
    rig.link.request = inner  # type: ignore[method-assign]
    key(rig)
    rig.run_jobs()
    assert after_start(rig) == ["ready 300", EXTEND, "stop", "ready 300"]
    assert_armed_by_ready(rig, ctl)


def assert_armed_by_ready(rig: Rig, ctl: Controller) -> None:
    state = last_arm(rig)
    assert ctl.armed and state.state == "armed" and not state.unconfirmed
    assert rig.core.arm.owned and not rig.core.arm.stop_pending
    assert not any(UNEXPECTED in m for m in rig.messages("warning"))
    # An arm that nobody asked for still gets a stop: the next one after an extension that
    # got no answer.
    late_ack(rig, ctl, EXTEND)
    key(rig)
    rig.run_jobs()
    ctl.mode = None
    idle(rig)
    rig.state_ready()
    rig.run_jobs()
    assert after_start(rig)[-1] == "stop"
    assert any(UNEXPECTED in m for m in rig.messages("warning"))


@pytest.mark.parametrize("event", ["restart", "link"])
def test_a_restart_or_a_lost_link_ends_the_wait_for_the_extension(
    tmp_path: Path, event: str
) -> None:
    """An extension without an answer, then a restart or a lost link: a later arm of somebody
    else (the simulated controller can arm itself) is not an arm by that extension."""
    rig, ctl = armed_rig(tmp_path)
    late_ack(rig, ctl, EXTEND)
    key(rig)
    rig.run_jobs()
    assert rig.core.arm._extend_unanswered
    ctl.mode = None
    if event == "restart":
        hello = make_hello(9, "0.7.0", 5)
        rig.core.handle(ControllerRestart(rig.clock.now_ns(), 1234567, 9, hello, 1))
    else:
        rig.core.handle(LinkDisconnected(rig.clock.now_ns(), "tcp", "gone"))
        rig.ready(proto=5)
        idle(rig)
    rig.run_jobs()
    assert last_arm(rig).state == "idle"
    rig.state_ready()
    rig.run_jobs()
    assert "stop" not in after_start(rig)
    assert last_arm(rig).state == "armed" and not rig.core.arm.owned
    assert not any(UNEXPECTED in m for m in rig.messages("warning"))


# ====================================================================== the guards


def test_stop_drops_the_extension_and_no_key_extends_after_it(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    key(rig)
    rig.core.handle(cmd.Stop())
    key(rig)  # the stop waits
    rig.run_jobs()
    key(rig)  # the stop is confirmed
    rig.run_jobs()
    assert after_start(rig) == ["ready 300", "stop"] and not ctl.armed


def test_a_stop_that_fails_blocks_the_extension(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    ctl.stop_error = RequestTimeout("no ack for 'stop'")
    rig.core.handle(cmd.Stop())
    rig.run_jobs()
    assert last_arm(rig).state == "stopped" and last_arm(rig).armed
    key(rig)
    rig.run_jobs()
    assert arm_commands(rig) == ["ready 300"]


def test_an_extension_that_crossed_a_stop_gets_one_more_stop(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)

    def esc(command: str) -> None:
        if command == EXTEND:
            rig.core.handle(cmd.Stop())

    on_wire(rig, ctl, esc)
    key(rig)
    rig.run_jobs()
    assert after_start(rig)[1] == EXTEND and set(after_start(rig)[2:]) == {"stop"}
    assert not ctl.armed and last_arm(rig).state == "idle"
    assert not rig.core.arm.stop_pending


@pytest.mark.parametrize("answer", ["extended", "no ack", "armed"])
def test_the_text_of_an_extension_that_crossed_a_stop(tmp_path: Path, answer: str) -> None:
    """The extend-only command cannot arm, thus the text does not say that the controller
    possibly armed. The exception: an ack that shows a new arm. The stops do not change."""
    rig, ctl = armed_rig(tmp_path)
    inner = ctl.request

    def request(command: str, timeout: float | None = None) -> Reply:
        if command != EXTEND:
            return inner(command, timeout)
        rig.core.handle(cmd.Stop())
        r = inner(command, timeout)
        if answer == "no ack":
            raise RequestTimeout("no ack")
        return r if answer == "extended" else reply("ready", text="ARMED (normal arm) for 300 s.")

    rig.link.request = request  # type: ignore[method-assign]
    key(rig)
    rig.run_jobs()
    assert after_start(rig) == ["ready 300", EXTEND, "stop", "stop"]
    assert not ctl.armed and last_arm(rig).state == "idle"
    texts = [m for m in rig.messages("warning") if "sends 'stop' again" in m]
    assert len(texts) == 1
    if answer == "armed":
        assert "possibly armed after the stop" in texts[0]
    else:
        assert "possibly armed" not in texts[0] and "cannot arm" in texts[0]


def test_the_text_of_a_ready_that_crossed_a_stop_does_not_change(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)

    def esc(command: str) -> None:
        if command == "ready 300":
            rig.core.handle(cmd.Stop())

    on_wire(rig, ctl, esc)
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    assert not ctl.armed
    assert any(
        "User extension was on its way when 'stop' came: the controller possibly armed after "
        "the stop. The app sends 'stop' again." in m
        for m in rig.messages("warning")
    )


def test_fault_preview_disk_link_and_restart_block_the_extension(tmp_path: Path) -> None:
    def fault(rig: Rig) -> None:
        rig.feed([dumps_record({"t": "fault", "text": "The bank voltage measurement failed."})])

    def preview(rig: Rig) -> None:
        rig.core.handle(cmd.SetPreview(True))

    def link(rig: Rig) -> None:
        rig.core.handle(LinkDisconnected(rig.clock.now_ns(), "tcp", "gone"))

    def link_back(rig: Rig) -> None:
        link(rig)
        rig.ready(proto=5)  # armed all the same, but no longer the app's arm
        assert last_arm(rig).armed

    def restart(rig: Rig) -> None:
        hello = make_hello(9, "0.7.0", 5)
        rig.core.handle(ControllerRestart(rig.clock.now_ns(), 1234567, 9, hello, 1))

    def disk(rig: Rig) -> None:
        rig.core.no_arm = True

    for i, event in enumerate((fault, preview, link, link_back, restart, disk)):
        for in_queue in (False, True):
            folder = tmp_path / f"{i}{in_queue}"
            folder.mkdir()
            rig, _ = armed_rig(folder)
            if in_queue:  # the check at the send
                key(rig)
                job = take_job(rig)
                event(rig)
                assert isinstance(finish(rig, job).error, ArmNotSent), event.__name__
            else:
                event(rig)
                key(rig)
                rig.run_jobs()
            assert arm_commands(rig) == ["ready 300"], event.__name__


def test_a_stop_that_waits_for_the_record_blocks_the_extension(tmp_path: Path) -> None:
    rig, _ = armed_rig(tmp_path)
    rig.core.arm.stop_after_record = True
    rig.core.arm.user_activity()
    assert rig.arm_jobs.queued == []


def test_bench_arm_and_an_arm_of_somebody_else_get_no_extension(tmp_path: Path) -> None:
    rig, ctl = make(tmp_path)
    rig.state_ready(seconds=300)  # for example the simulator armed itself
    key(rig)
    rig.run_jobs()
    assert arm_commands(rig) == []
    idle(rig)
    rig.core.handle(cmd.BenchArm(60, confirmed=True))
    rig.run_jobs()
    key(rig)
    rig.run_jobs()
    assert arm_commands(rig) == ["ready bench 60"] and ctl.mode == "bench"


def test_older_firmware_at_the_send_does_not_get_the_text(tmp_path: Path) -> None:
    rig, _ = armed_rig(tmp_path)
    key(rig)
    job = take_job(rig)
    rig.core.hello = make_hello(proto=4)
    assert isinstance(finish(rig, job).error, ArmNotSent)
    rig.core.hello = None
    key(rig)
    rig.run_jobs()
    assert arm_commands(rig) == ["ready 300"]


def test_no_automatic_event_sends_the_extension(tmp_path: Path) -> None:
    """A timer, a shot, a record without a ball, a refresh of the settings: no extend-only
    command. Only a key gives it."""
    rig, _ = armed_rig(tmp_path)
    real_shot(rig, 1, 4.0)
    real_shot(rig, 2, 8.0, balls=False)
    rig.core.handle(cmd.ReadSettings())
    rig.state_ready(seconds=290)
    for k in range(12, 400):
        rig.at(float(k))
    rig.run_jobs()
    assert TAG_EXTEND not in rig.arm_jobs.tags
    assert arm_commands(rig) == ["ready 300", "ready auto 300"]
    assert last_arm(rig).state == "idle"


def test_the_session_end_drops_the_extension(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)
    key(rig)
    rig.core.handle(cmd.EndSession())
    rig.core.arm.user_activity()
    assert rig.link.commands[-1] == "stop" and arm_commands(rig) == ["ready 300"]


# ====================================================================== no answer


def test_a_lost_ack_shows_the_longer_arm_and_sends_nothing_more(tmp_path: Path) -> None:
    """The extension is possibly done: the end moves later and the arm is unconfirmed. The
    time of the last key does not move (the firmware possibly did not get it)."""
    rig, ctl = armed_rig(tmp_path)
    auto_end = last_arm(rig).auto_end_ns
    rig.at(250.0)
    ctl.lose_state = True
    late_ack(rig, ctl, EXTEND)
    key(rig)
    rig.run_jobs()
    state = last_arm(rig)
    assert state.armed and state.unconfirmed and state.auto_end_ns == auto_end
    assert state.arm_end_ns is not None and state.arm_end_ns >= ctl.end_ns == 550 * S
    assert arm_commands(rig) == ["ready 300", EXTEND] and "stop" not in after_start(rig)
    rig.at((state.arm_end_ns + ARM_END_GRACE_NS) / S + 0.1)
    assert not last_arm(rig).armed


def test_a_lost_ack_after_the_disarm_does_not_show_an_arm(tmp_path: Path) -> None:
    rig, ctl = armed_rig(tmp_path)

    def disarm(command: str) -> None:
        if command == EXTEND:
            rig.link.commands.append(command)
            ctl.mode = None
            idle(rig)
            raise RequestTimeout("no ack")

    on_wire(rig, ctl, disarm)
    key(rig)
    rig.run_jobs()
    state = last_arm(rig)
    assert (state.state, state.armed, state.unconfirmed, state.arm_end_ns) == (
        "idle",
        False,
        False,
        None,
    )
    assert after_start(rig) == ["ready 300", EXTEND]


def test_an_ack_that_the_core_gets_after_the_disarm_does_not_show_an_arm(tmp_path: Path) -> None:
    """The controller extended, then it disarmed. The core gets the idle record first."""
    rig, ctl = armed_rig(tmp_path)
    key(rig)
    _, fn, data = take_job(rig)
    done = run_job(TAG_EXTEND, fn, data)
    assert done.error is None and ctl.armed
    ctl.mode = None
    idle(rig)
    rig.core.handle(done)
    rig.run_jobs()
    assert last_arm(rig).state == "idle" and not rig.core.arm.owned
    assert after_start(rig) == ["ready 300", EXTEND]


# ====================================================================== real threads


def test_an_extension_behind_ball_present_does_not_go_after_a_stop() -> None:
    """The extension waits for the send lock of the ArmLink; Esc: ``stop`` goes at once and
    the extension never goes."""
    link = SlowLink({"ball present": 1.0})
    rig = ThreadRig(link)
    arm = rig.arm
    rig.host.hello = make_hello(proto=5)  # type: ignore[assignment]
    try:
        rig.armed()
        assert arm.ball_present()
        rig.pump_until(lambda: "ball present" in link.commands())
        arm.user_activity()
        time.sleep(0.1)
        arm.stop("user")
        rig.pump_until(lambda: not arm._arm_running and arm._stops_out == 0, 4.0)
        cmds = link.commands()
        assert "stop" in cmds and EXTEND not in cmds
        assert arm.controller == "idle" and not arm.stop_pending
    finally:
        rig.close()
