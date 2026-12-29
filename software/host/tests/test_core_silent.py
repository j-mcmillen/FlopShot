"""The controller does not answer while the port stays open (design 12, issue #426): the
status, the one warning, the arm rules and the manual reconnect of the core. The link is the
fake link of the rig: the events are those of the link client."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import core_rig
import pytest
from core_rig import Rig, S, make_hello
from test_core_safety import is_arm_command

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.arm import ARM_END_GRACE_NS
from flopshot.core.core import (
    DISCONNECT_TEXT,
    NO_ANSWER_TEXT,
    RECONNECT_ARMED_TEXT,
    RECONNECT_RECORD_TEXT,
    RECONNECT_TEXT,
    RELEASED_TEXT,
)
from flopshot.link.client import (
    NO_ANSWER_REASON,
    LinkConnected,
    LinkDisconnected,
    LinkProblem,
    LinkRefused,
    LinkReleased,
    RequestTimeout,
)
from flopshot.link.protocol import dumps_record
from flopshot.link.transport import FalseReads

PORT = "COM_TEST_SILENT"
NO_HELLO = "no hello record after 'info'"
NO_CLOCK = "clock relation: no clock ack in 8 tries"


def no_answer_item(t_ns: int) -> LinkDisconnected:
    """The event of the link client for a controller that does not answer."""
    return LinkDisconnected(t_ns, PORT, f"{NO_ANSWER_REASON}: test", no_answer=True)


class PortLink(core_rig.FakeLink):
    """The fake link with the port methods of the link client."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[str] = []

    def reconnect_now(self, force: bool = False) -> None:
        self.calls.append("reconnect force" if force else "reconnect")

    def release_port(self) -> None:
        self.calls.append("release")

    def resume_port(self) -> None:
        self.calls.append("resume")


@pytest.fixture
def rig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Rig:
    monkeypatch.setattr(core_rig, "FakeLink", PortLink)
    return ready_rig(tmp_path)


def ready_rig(path: Path) -> Rig:
    r = Rig(path)
    r.core.handle(LinkConnected(r.clock.now_ns(), PORT))
    r.ready()
    idle(r)
    r.run_jobs()
    return r


def idle(r: Rig) -> None:
    """The controller reports that the strobe is not armed."""
    r.feed([dumps_record({"t": "state", "state": "idle", "reason": "test"})])


def calls(r: Rig) -> list[str]:
    link: Any = r.link
    return link.calls


def silent(r: Rig) -> None:
    r.core.handle(no_answer_item(r.clock.now_ns()))
    r.run_jobs()


def gone(r: Rig, reason: str = "the port disappeared") -> None:
    r.core.handle(LinkDisconnected(r.clock.now_ns(), PORT, reason))
    r.run_jobs()


def opened(r: Rig) -> None:
    r.core.handle(LinkConnected(r.clock.now_ns(), PORT))


def cycle(r: Rig) -> None:
    """One new connection that does not become ready (rule B of the link client)."""
    opened(r)
    for _ in range(2):
        r.core.handle(LinkProblem(r.clock.now_ns(), NO_HELLO))
    silent(r)


def last(r: Rig) -> out.LinkStatus:
    return r.of(out.LinkStatus)[-1]


# ---------------------------------------------------------------- the status and the warnings


def test_no_answer_gives_the_status_and_one_warning(rig: Rig) -> None:
    before = len(rig.messages("warning"))
    silent(rig)
    status = last(rig)
    assert status.no_answer and not status.connected and not status.ready
    assert not status.released and status.port == PORT
    assert status.text.startswith(NO_ANSWER_TEXT) and "test" in status.text
    assert rig.messages("warning")[before:] == [NO_ANSWER_TEXT]
    assert (
        "opens it again after 2 s" in NO_ANSWER_TEXT
        and "stays armed until the end" in NO_ANSWER_TEXT
    )
    assert not rig.core.link_ready
    line = rig.jsonl()[-1]
    assert line["event"] == "disconnect"
    assert line["reason"] == f"{NO_ANSWER_REASON}: test" and "no_answer" not in line


@pytest.mark.parametrize("counts", [FalseReads(5, 12), None])
def test_a_lost_link_writes_its_cause_to_the_log_and_to_the_session(
    rig: Rig, caplog: pytest.LogCaptureFixture, counts: FalseReads | None
) -> None:
    """Issue #545: the error text of the serial port and the counts of the false read errors. The
    text for the user does not change. A link that is not a serial port has no counts."""
    error = "COM_TEST: ReadFile failed (OSError(22, 'The operation completed.', None, 0))"
    before = len(rig.messages("warning"))
    rig.core.handle(LinkDisconnected(rig.clock.now_ns(), PORT, error, false_reads=counts))
    assert rig.messages("warning")[before:] == [DISCONNECT_TEXT]
    (record,) = [r for r in caplog.records if DISCONNECT_TEXT in r.getMessage()]
    assert record.levelname == "WARNING" and error in record.getMessage()
    told = "False read errors: 5 in sequence before it, 12 since the start" in record.getMessage()
    assert told is (counts is not None)
    line = rig.jsonl()[-1]
    assert (line["type"], line["event"], line["reason"]) == ("controller", "disconnect", error)
    found = (line["false_reads_in_sequence"], line["false_reads_total"])
    assert found == (tuple(counts) if counts is not None else (None, None))


def test_the_next_cycles_change_no_status_and_fill_no_list(rig: Rig) -> None:
    silent(rig)
    count = len(rig.of(out.LinkStatus))
    before = len(rig.messages("warning"))
    for _ in range(5):
        cycle(rig)
        rig.core.handle(LinkProblem(rig.clock.now_ns(), NO_CLOCK))
    assert len(rig.of(out.LinkStatus)) == count and last(rig).no_answer
    # Each text of a problem one time, and no second "does not answer".
    assert rig.messages("warning")[before:] == [NO_HELLO, NO_CLOCK]


def test_a_new_silent_period_after_ready_warns_again(rig: Rig) -> None:
    silent(rig)
    cycle(rig)
    opened(rig)
    rig.ready()
    assert last(rig).ready and not last(rig).no_answer
    rig.core.handle(LinkProblem(rig.clock.now_ns(), NO_CLOCK))
    rig.core.handle(LinkProblem(rig.clock.now_ns(), NO_CLOCK))
    assert rig.messages("warning").count(NO_CLOCK) == 2  # as before, while the link is ready
    silent(rig)
    assert last(rig).no_answer
    assert rig.messages("warning").count(NO_ANSWER_TEXT) == 2


def test_a_normal_disconnect_keeps_its_text(rig: Rig) -> None:
    gone(rig)
    status = last(rig)
    assert not status.no_answer
    assert status.text == f"{DISCONNECT_TEXT} (the port disappeared)"
    assert rig.messages("warning")[-1] == DISCONNECT_TEXT
    opened(rig)
    assert last(rig).connected and last(rig).text == f"Port {PORT} is open."


def test_the_port_disappears_while_the_controller_is_silent(rig: Rig) -> None:
    """The status tells the disconnect. The same silent period gives no second warning."""
    silent(rig)
    opened(rig)
    gone(rig)
    assert not last(rig).no_answer and last(rig).text.startswith(DISCONNECT_TEXT)
    cycle(rig)
    assert last(rig).no_answer
    assert rig.messages("warning").count(NO_ANSWER_TEXT) == 1


# ---------------------------------------------------------------- the arm rules


def _arm_run(r: Rig, lose: Callable[[Rig], None]) -> tuple[list[Any], list[str]]:
    """Armed, the link is lost, Ready and Stop without a link, the link is ready again. Gives
    the arm states and the commands."""
    r.core.handle(cmd.Ready())
    r.run_jobs()
    r.state_ready()
    assert r.core.arm.armed and r.core.arm.owned
    r.at(5.0)
    r.link.replies["stop"] = RequestTimeout("no ack")
    lose(r)
    assert r.core.arm.armed and not r.core.arm.owned  # no automatic extension from now on
    state = r.of(out.ArmState)[-1]
    assert not state.can_arm and "not connected" in state.reason
    r.core.handle(cmd.Ready())
    r.core.handle(cmd.Stop())
    r.run_jobs()
    assert r.core.arm.armed and r.core.arm.stop_pending
    r.at(8.0)
    del r.link.replies["stop"]
    opened(r)
    r.ready()  # the stop that failed goes again
    assert not r.core.arm.stop_pending
    idle(r)
    r.run_jobs()
    states = [
        (a.state, a.armed, a.unconfirmed, a.can_arm, a.arm_end_ns, a.text, a.reason)
        for a in r.of(out.ArmState)
    ]
    return states, list(r.link.commands)


def test_the_arm_rules_are_those_of_a_lost_link(tmp_path: Path) -> None:
    normal = _arm_run(ready_rig(tmp_path / "normal"), gone)
    no_answer = _arm_run(ready_rig(tmp_path / "silent"), silent)
    assert no_answer == normal
    assert no_answer[1].count("ready 300") == 1 and no_answer[1][-1] == "stop"


def test_the_strobe_shows_armed_until_the_end_of_the_arm_time(rig: Rig) -> None:
    rig.core.handle(cmd.Ready())
    rig.run_jobs()
    rig.state_ready()
    end = rig.of(out.ArmState)[-1].arm_end_ns
    silent(rig)
    cycle(rig)
    assert rig.of(out.ArmState)[-1].armed
    rig.at((end + ARM_END_GRACE_NS) / S - 0.1)
    assert rig.of(out.ArmState)[-1].armed
    rig.at((end + ARM_END_GRACE_NS) / S + 0.1)
    assert not rig.of(out.ArmState)[-1].armed


# ---------------------------------------------------------------- Reconnect("controller")


def test_reconnect_with_a_ready_link_that_is_not_armed(rig: Rig) -> None:
    """The port closes and opens again. The close that the user asked for gives no warning."""
    before = len(rig.messages("warning"))
    sent = list(rig.link.commands)
    rig.core.handle(cmd.Reconnect("controller"))
    assert calls(rig) == ["reconnect force"] and rig.link.commands == sent
    assert rig.messages("info")[-1] == RECONNECT_TEXT
    gone(rig, "a new connection on request")
    assert last(rig).text == RECONNECT_TEXT and not last(rig).connected and last(rig).asked
    opened(rig)
    rig.ready()
    assert last(rig).ready and rig.messages("warning")[before:] == []
    gone(rig)  # the request is done: this one is a real disconnect
    assert rig.messages("warning")[before:] == [DISCONNECT_TEXT]


def _armed(r: Rig) -> None:
    r.core.handle(cmd.Ready())
    r.run_jobs()
    r.state_ready()
    assert r.core.arm.armed


def _foreign_arm(r: Rig) -> None:
    r.state_ready(30, "bench")  # an arm that the app did not start
    assert r.core.arm.armed and not r.core.arm.owned


def _ready_on_its_way(r: Rig) -> None:
    r.core.handle(cmd.Ready())  # its job did not run yet
    assert not r.core.arm.armed and r.core.arm.arm_jobs_out


def _ready_without_answer(r: Rig) -> None:
    r.link.replies["ready"] = RequestTimeout("no ack")
    r.core.handle(cmd.Ready())
    r.run_jobs()
    assert r.core.arm.unconfirmed


def _stop_on_its_way(r: Rig) -> None:
    r.core.handle(cmd.Stop())
    assert not r.core.arm.armed and r.core.arm.stop_pending


def _stop_confirmed_before_its_ack(r: Rig) -> None:
    r.core.handle(cmd.Stop())
    idle(r)
    assert not r.core.arm.armed and not r.core.arm.stop_pending


@pytest.mark.parametrize(
    "prepare",
    [
        _armed,
        _foreign_arm,
        _ready_on_its_way,
        _ready_without_answer,
        _stop_on_its_way,
        _stop_confirmed_before_its_ack,
    ],
)
def test_reconnect_is_refused_while_the_strobe_can_be_armed(
    rig: Rig, prepare: Callable[[Rig], None]
) -> None:
    prepare(rig)
    sent = list(rig.link.commands)
    count = len(rig.of(out.LinkStatus))
    rig.core.handle(cmd.Reconnect("controller"))
    assert calls(rig) == [] and rig.link.commands == sent and rig.core.link_ready
    assert rig.messages("warning")[-1] == RECONNECT_ARMED_TEXT and "Stop" in RECONNECT_ARMED_TEXT
    assert len(rig.of(out.LinkStatus)) == count


def test_reconnect_is_refused_until_the_arm_state_is_known(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The session start: the controller did not confirm the stop yet."""
    monkeypatch.setattr(core_rig, "FakeLink", PortLink)
    r = Rig(tmp_path)
    r.link.replies["stop"] = RequestTimeout("no ack")
    r.ready()
    assert r.core.arm.start_unknown and not r.core.arm.armed
    r.core.handle(cmd.Reconnect("controller"))
    assert calls(r) == [] and r.messages("warning")[-1] == RECONNECT_ARMED_TEXT


def test_reconnect_after_the_stop_is_confirmed(rig: Rig) -> None:
    _armed(rig)
    rig.core.handle(cmd.Stop())
    rig.run_jobs()
    idle(rig)
    rig.core.handle(cmd.Reconnect("controller"))
    assert calls(rig) == ["reconnect force"]


def test_reconnect_while_the_port_is_open_but_not_ready(rig: Rig) -> None:
    """The client closes the port and opens it again: the status stays "no answer", and the
    close that the user asked for gives no "disconnected" warning."""
    silent(rig)
    opened(rig)
    before = len(rig.messages("warning"))
    rig.core.handle(cmd.Reconnect("controller"))
    assert calls(rig) == ["reconnect"]
    assert rig.messages("info")[-1] == "The app tries to connect to the controller now."
    gone(rig, "a new connection on request")
    assert last(rig).no_answer
    opened(rig)
    assert last(rig).no_answer and rig.messages("warning")[before:] == []
    gone(rig)  # the request is done: this one is a real disconnect
    assert not last(rig).no_answer and rig.messages("warning")[before:] == [DISCONNECT_TEXT]


def test_reconnect_while_the_port_is_closed(rig: Rig) -> None:
    silent(rig)
    rig.core.handle(cmd.Reconnect("controller"))
    assert calls(rig) == ["reconnect"]
    opened(rig)
    rig.ready()
    assert last(rig).ready


def test_release_while_silent(rig: Rig) -> None:
    """RELEASED replaces "no answer", and a request does not open the port."""
    silent(rig)
    opened(rig)
    rig.core.handle(cmd.ReleaseController(True))
    gone(rig, "released")
    rig.core.handle(LinkReleased(rig.clock.now_ns(), PORT))
    assert last(rig).released and not last(rig).no_answer and last(rig).text == RELEASED_TEXT
    rig.core.handle(cmd.Reconnect("controller"))
    assert calls(rig) == ["release"]
    rig.core.handle(cmd.ReleaseController(False))
    opened(rig)
    assert last(rig).connected and not last(rig).no_answer
    silent(rig)  # after the update: a new silent period
    assert rig.messages("warning").count(NO_ANSWER_TEXT) == 2


# ---------------------------------------------------------------- the review of issue #426


def _arm_commands(r: Rig) -> list[str]:
    return [c for c in r.link.commands if is_arm_command(c)]


@pytest.mark.parametrize("command", [cmd.Ready(), cmd.BenchArm(30, True)])
def test_no_arm_command_goes_out_after_the_request(rig: Rig, command: cmd.Command) -> None:
    """Core 1: from the request until the next LinkReady the core does not arm."""
    rig.core.handle(cmd.Reconnect("controller"))
    assert calls(rig) == ["reconnect force"] and not rig.core.link_ready
    assert not rig.of(out.ArmState)[-1].can_arm

    def try_it() -> None:
        rig.core.handle(command)
        rig.run_jobs()
        assert _arm_commands(rig) == []

    try_it()  # the port is still open
    gone(rig, "a new connection on request")
    try_it()
    opened(rig)
    try_it()
    rig.ready()
    rig.core.handle(command)
    rig.run_jobs()
    assert len(_arm_commands(rig)) == 1


def test_a_request_that_the_client_ignores_does_not_hide_a_later_disconnect(rig: Rig) -> None:
    """Core 2: the handshake was complete when the request came, thus the port stays open."""
    gone(rig)
    opened(rig)
    rig.core.handle(cmd.Reconnect("controller"))
    rig.ready()
    before = len(rig.messages("warning"))
    gone(rig, "cable pulled")
    assert rig.messages("warning")[before:] == [DISCONNECT_TEXT]
    assert last(rig).text.startswith(DISCONNECT_TEXT) and not last(rig).asked


def test_a_request_ends_when_the_port_opens(rig: Rig) -> None:
    """Core 8: the port was closed at the request. The new connection is then lost."""
    gone(rig)
    rig.core.handle(cmd.Reconnect("controller"))
    opened(rig)
    before = len(rig.messages("warning"))
    gone(rig, "cable pulled")
    assert rig.messages("warning")[before:] == [DISCONNECT_TEXT] and not last(rig).asked


def _refused(r: Rig) -> None:
    r.core.handle(LinkRefused(r.clock.now_ns(), make_hello(proto=1), "protocol 1 refused"))


def test_a_refused_version_ends_a_request(rig: Rig) -> None:
    gone(rig)
    opened(rig)
    rig.core.handle(cmd.Reconnect("controller"))
    _refused(rig)
    gone(rig, "protocol version refused")
    assert not last(rig).asked and last(rig).text != RECONNECT_TEXT


def test_a_refused_version_ends_the_silent_period(rig: Rig) -> None:
    """Core 7: the controller answered, thus NO ANSWER goes. Core 8: a new silent period gives
    a new warning."""
    silent(rig)
    opened(rig)
    _refused(rig)
    status = last(rig)
    assert not status.no_answer and not status.connected and status.text == "protocol 1 refused"
    assert status.port == PORT and not rig.core.link_silent
    silent(rig)
    assert last(rig).no_answer and rig.messages("warning").count(NO_ANSWER_TEXT) == 2


def _open_shot(r: Rig) -> None:
    r.feed(r.lines(1, 5.0)[:1])
    assert r.core.record_in_progress()


def _open_dump(r: Rig) -> None:
    r.core.handle(cmd.MissedShot())
    r.run_jobs()
    assert r.core.dumps.active


@pytest.mark.parametrize("prepare", [_open_shot, _open_dump])
def test_reconnect_is_refused_while_a_record_is_open(
    rig: Rig, prepare: Callable[[Rig], None]
) -> None:
    """Core 4: the close of the port loses the records that come. Without a ready link there
    is nothing to lose: permitted."""
    prepare(rig)
    assert rig.core._surely_not_armed()
    rig.core.handle(cmd.Reconnect("controller"))
    assert calls(rig) == [] and rig.core.link_ready
    assert rig.messages("warning")[-1] == RECONNECT_RECORD_TEXT
    gone(rig)
    rig.core.handle(cmd.Reconnect("controller"))
    assert calls(rig) == ["reconnect"]


def test_reconnect_is_refused_after_a_stop_that_failed_two_times(rig: Rig) -> None:
    """Core 8: only ``stop_pending`` tells it."""
    rig.link.replies["stop"] = RequestTimeout("no ack")
    rig.core.handle(cmd.Stop())
    rig.run_jobs()
    arm = rig.core.arm
    assert arm.stop_pending
    assert not (arm.armed or arm.unconfirmed or arm.arm_jobs_out or arm._stops_out)
    rig.core.handle(cmd.Reconnect("controller"))
    assert calls(rig) == [] and rig.messages("warning")[-1] == RECONNECT_ARMED_TEXT


def test_reconnect_is_refused_when_only_the_arm_state_is_not_known(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Core 8: only ``unconfirmed`` tells it (the stop of the session start failed, then the
    controller refused Ready)."""
    monkeypatch.setattr(core_rig, "FakeLink", PortLink)
    r = Rig(tmp_path)
    r.link.replies["stop"] = RequestTimeout("no ack")
    r.ready()
    r.link.replies["ready"] = core_rig.reply("ready", False, "refused (test)")
    r.core.handle(cmd.Ready())
    r.run_jobs()
    arm = r.core.arm
    assert arm.unconfirmed
    assert not (arm.armed or arm.stop_pending or arm.arm_jobs_out or arm._stops_out)
    r.core.handle(cmd.Reconnect("controller"))
    assert calls(r) == [] and r.messages("warning")[-1] == RECONNECT_ARMED_TEXT


def test_a_silent_controller_ends_the_dump_and_the_gate_of_the_tee_watcher(rig: Rig) -> None:
    """Core 8: as for a lost link."""
    _open_dump(rig)
    rig.core.tee.gate, rig.core.tee.watch = "closed", True
    silent(rig)
    assert not rig.core.dumps.active
    assert rig.core.tee.gate is None and rig.core.tee.watch is False
