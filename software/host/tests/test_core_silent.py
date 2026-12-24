"""The controller does not answer while the port stays open (design 12, issue #426): the
status, the one warning, the arm rules and the manual reconnect of the core. The link is the
fake link of the rig: the events are those of the link client."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import core_rig
import pytest
from core_rig import Rig, S

from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.arm import ARM_END_GRACE_NS
from flopshot.core.core import (
    DISCONNECT_TEXT,
    NO_ANSWER_TEXT,
    RECONNECT_ARMED_TEXT,
    RECONNECT_TEXT,
    RELEASED_TEXT,
)
from flopshot.link.client import (
    LinkConnected,
    LinkDisconnected,
    LinkProblem,
    LinkReleased,
    RequestTimeout,
)
from flopshot.link.protocol import dumps_record

PORT = "COM_TEST_SILENT"
NO_HELLO = "no hello record after 'info'"
NO_CLOCK = "clock relation: no clock ack in 8 tries"


@dataclass(frozen=True)
class _NoAnswer(LinkDisconnected):  # JOIN: remove this class
    no_answer: bool = True


def no_answer_item(t_ns: int) -> LinkDisconnected:
    """The event of the link client for a controller that does not answer.

    JOIN: ``LinkDisconnected(t_ns, PORT, "...", no_answer=True)``."""
    return _NoAnswer(t_ns, PORT, "the controller does not answer: test")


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
    assert "each 2 s" in NO_ANSWER_TEXT and "stays armed until the end" in NO_ANSWER_TEXT
    assert not rig.core.link_ready
    line = rig.jsonl()[-1]  # the format does not change: no field for the cause
    assert line["event"] == "disconnect"
    assert not {"no_answer", "reason"} & set(line)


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
    assert last(rig).text == RECONNECT_TEXT and not last(rig).connected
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
