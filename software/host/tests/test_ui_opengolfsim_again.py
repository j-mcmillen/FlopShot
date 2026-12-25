"""The action "Send the last shot again" of the UI (ui/opengolfsim_again.py, issue #425).

Qt runs offscreen. The first tests examine the pure functions with hand-made
``OpenGolfSimStatus`` objects. The other tests use the button of the OpenGolfSim tab over the
fake app: no socket opens, and no question dialog opens (the tests replace ``ask``).
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox
from ui_rig import UiRig, process_events

from flopshot.core import commands as cmd
from flopshot.core.outputs import OpenGolfSimStatus
from flopshot.output.opengolfsim import SendKind
from flopshot.output.sendstate import (
    RecordSend,
    RecordSendState,
    SendAgain,
    send_again_rule,
)
from flopshot.ui import opengolfsim_again as again
from flopshot.ui import settings_window
from flopshot.ui.opengolfsim_panel import OpenGolfSimTab

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

NO_SPIN = "the spin rate is none: no spin: select a club"


def send(
    record: int = 3,
    kind: SendKind | None = None,
    *,
    state: RecordSendState | None = None,
    **kwargs: Any,
) -> RecordSend:
    """A ``RecordSend`` with the ``again`` of the contract rule."""
    if state is None:
        state = RecordSendState.SENT if kind is SendKind.SENT else RecordSendState.NOT_SENT
    kwargs.setdefault("again", send_again_rule(state, kind))
    return RecordSend(record, state, kind=kind, **kwargs)


REFUSED = send(reason=NO_SPIN)
NO_CONNECTION = send(kind=SendKind.NOT_SENT, reason="timed out")
PENDING = send(state=RecordSendState.PENDING)
SENT = send(kind=SendKind.SENT, answer="shot echoed")
NO_ACK = send(kind=SendKind.SENT)
FAULT = send(kind=SendKind.FAILED, reason="OpenGolfSim returned invalid JSON")


def status(*sends: RecordSend, enabled: bool = True, **fields: Any) -> OpenGolfSimStatus:
    return OpenGolfSimStatus(
        1, enabled, True, "127.0.0.1", 3999, "connected", "", sends=sends, **fields
    )


# ---------------------------------------------------------------- the pure functions


@pytest.mark.parametrize(
    ("event", "on", "detail"),
    [
        (status(REFUSED), False, again.OFF_TEXT),
        (status(REFUSED, enabled=False), True, again.OFF_TEXT),
        (None, True, again.NO_RECORD_TEXT),
        (status(), True, again.NO_RECORD_TEXT),
        (status(PENDING), True, "Record 3: sending..."),
        (
            status(send(reason="bad capture", again=SendAgain.NO)),
            True,
            "Record 3: not sent: bad capture.",
        ),
        # The output was off at the last shot: never the older record of ``sends``.
        (
            status(SENT, last_record=4, last_record_refusal="false trigger"),
            True,
            "Record 4: no attempt to send yet.",
        ),
        (status(REFUSED, played_held=True), True, f"Record 3: not sent: {NO_SPIN}."),
        (status(last_record=1, played_held=True), True, "Record 1: no attempt to send yet."),
    ],
)
def test_the_action_is_not_possible_and_the_tooltip_tells_why(
    event: Any, on: bool, detail: str
) -> None:
    state = again.again_state(event, on=on)
    assert not state.enabled
    assert state.detail.startswith(detail.rstrip("."))
    assert state.tooltip.startswith(state.detail)


def test_the_tooltip_tells_why_a_record_cannot_be_sent() -> None:
    labelled = send(kind=SendKind.SENT, answer="shot echoed", again=SendAgain.NO)
    event = status(labelled, last_record=3, last_record_refusal="false trigger")
    assert again.again_state(event).tooltip == (
        "Record 3: sent. This record cannot be sent: false trigger."
    )
    held = again.again_state(status(REFUSED, played_held=True))
    assert held.tooltip == f"Record 3: not sent: {NO_SPIN}. {again.HELD_TEXT}"


@pytest.mark.parametrize("sends", [(), (SENT,)])
def test_the_last_shot_without_an_attempt_is_the_record_of_the_action(sends: Any) -> None:
    state = again.again_state(status(*sends, last_record=4))
    assert state.enabled and (state.record, state.send) == (4, None)
    assert state.detail == "Record 4: no attempt to send yet."
    assert "Send record 4 to OpenGolfSim." in state.tooltip
    assert again.ASK_TEXT not in state.tooltip


@pytest.mark.parametrize("last", [REFUSED, NO_CONNECTION, SENT, NO_ACK, FAULT])
def test_the_action_uses_the_last_record_and_tells_its_send_state(last: RecordSend) -> None:
    older = send(2, SendKind.SENT, answer="shot echoed")
    state = again.again_state(status(older, last))
    assert state.enabled and state.send is last
    assert state.text == "Send the last shot again"
    assert state.detail == f"Record 3: {last.text}."
    assert (again.ASK_TEXT in state.tooltip) is (last.again is SendAgain.CONFIRM)
    # A later club selection does not change analysis.json: the tooltip must not promise it.
    assert (again.CLUB_TEXT in state.tooltip) is (last is REFUSED)


def test_the_question_has_a_text_for_each_case() -> None:
    assert again.question_text(SENT).startswith(
        "OpenGolfSim has record 3. A second send gives the shot two times in OpenGolfSim."
    )
    no_ack = again.question_text(NO_ACK)
    assert no_ack.startswith("Record 3 was sent, but OpenGolfSim gave no acknowledgement.")
    # The output gives this text as the answer of a shot without acknowledgement.
    marked = send(kind=SendKind.SENT, answer="no acknowledgement")
    assert again.question_text(marked) == no_ack
    fault = again.question_text(FAULT)
    assert "fault during or after the write: OpenGolfSim returned invalid JSON." in fault
    earlier = again.question_text(NO_CONNECTION)
    assert "an earlier send possibly went" in earlier
    for text in (no_ack, fault, earlier):
        assert "possibly in OpenGolfSim" in text and "RECENT SHOTS" in text


def test_the_dialog_has_the_default_button_no(monkeypatch: pytest.MonkeyPatch) -> None:
    buttons = QMessageBox.StandardButton
    calls: list[tuple[Any, ...]] = []

    def question(*args: Any) -> Any:
        calls.append(args)
        return buttons.Yes if len(calls) == 1 else buttons.No

    monkeypatch.setattr(QMessageBox, "question", question)
    assert again.ask_user(None, "text") is True
    assert again.ask_user(None, "text") is False
    assert calls[0][2:] == ("text", buttons.Yes | buttons.No, buttons.No)


# ---------------------------------------------------------------- the button of the tab


class Asked:
    """The answer of the user to each question."""

    def __init__(self, answer: bool) -> None:
        self.answer = answer
        self.texts: list[str] = []

    def __call__(self, _parent: Any, text: str) -> bool:
        self.texts.append(text)
        return self.answer


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r
        found = settings_window.find_settings(r.window)
        if found is not None:
            found.close()


def open_tab(rig: UiRig, *, answer: bool = False) -> tuple[OpenGolfSimTab, Asked]:
    """The tab in a session with the output on. The port is not 3111, and nothing connects."""
    rig.start(mode="opengolfsim")
    rig.window.open_opengolfsim()
    process_events()
    found = settings_window.find_settings(rig.window)
    assert found is not None and found.opengolfsim_tab is not None
    tab = found.opengolfsim_tab
    tab.port.setText("3999")
    tab.connect_button.click()
    asked = Asked(answer)
    tab.control.again.ask = asked
    return tab, asked


def sent_again(rig: UiRig) -> list[cmd.SendOpenGolfSimAgain]:
    return [c for c in rig.fake_app.commands if isinstance(c, cmd.SendOpenGolfSimAgain)]


def test_a_free_record_goes_one_time_without_a_question(rig: UiRig) -> None:
    tab, asked = open_tab(rig)
    assert not tab.again_button.isEnabled()
    rig.emit(status(REFUSED))
    assert tab.again_button.isEnabled()
    assert tab.again_text.text() == f"Record 3: not sent: {NO_SPIN}."
    tab.again_button.click()
    tab.again_button.click()  # a double click
    assert tab.control.again.trigger() is False  # the menu action uses the same object
    assert sent_again(rig) == [cmd.SendOpenGolfSimAgain(3, confirmed=False)]
    assert asked.texts == []
    assert not tab.again_button.isEnabled()
    # A status that does not change the record keeps the button off; the new attempt does not.
    rig.emit(status(REFUSED))
    assert not tab.again_button.isEnabled()
    rig.emit(status(send(state=RecordSendState.PENDING, attempt=2)))
    assert not tab.again_button.isEnabled()
    rig.emit(status(send(reason=NO_SPIN, attempt=2)))
    assert tab.again_button.isEnabled()
    assert tab.notice.text() == ""
    assert len(sent_again(rig)) == 1


@pytest.mark.parametrize("last", [SENT, NO_ACK, FAULT])
@pytest.mark.parametrize("answer", [False, True])
def test_a_record_that_is_possibly_there_goes_only_after_a_yes(
    rig: UiRig, last: RecordSend, answer: bool
) -> None:
    tab, asked = open_tab(rig, answer=answer)
    rig.emit(status(last))
    tab.again_button.click()
    assert asked.texts == [again.question_text(last)]
    expected = [cmd.SendOpenGolfSimAgain(3, confirmed=True)] if answer else []
    assert sent_again(rig) == expected
    assert tab.again_button.isEnabled() is not answer


def test_an_earlier_attempt_that_went_keeps_the_question(rig: UiRig) -> None:
    tab, asked = open_tab(rig)
    rig.emit(status(SENT))
    failed = send(kind=SendKind.NOT_SENT, reason="timed out", attempt=2)
    assert failed.again is SendAgain.FREE
    rig.emit(status(failed))
    assert again.ASK_TEXT in tab.again_button.toolTip()
    tab.again_button.click()
    assert len(asked.texts) == 1 and "earlier send" in asked.texts[0]
    assert sent_again(rig) == []


def test_a_shot_that_was_made_while_the_output_was_off_goes_without_a_question(
    rig: UiRig,
) -> None:
    tab, asked = open_tab(rig)
    rig.emit(status(SENT, last_record=4))
    assert tab.again_text.text() == "Record 4: no attempt to send yet."
    tab.again_button.click()
    tab.again_button.click()  # a double click
    assert sent_again(rig) == [cmd.SendOpenGolfSimAgain(4, confirmed=False)]
    assert asked.texts == [] and not tab.again_button.isEnabled()
    assert tab.notice.text() == "Record 4: the app sends it."
    rig.emit(status(SENT, last_record=4))  # no change of record 4
    assert not tab.again_button.isEnabled()
    rig.emit(status(SENT, send(4, SendKind.SENT, answer="shot echoed"), last_record=4))
    assert tab.again_button.isEnabled() and tab.notice.text() == ""


@pytest.mark.parametrize("change", ["state", "new session"])
def test_a_yes_for_an_old_state_sends_nothing(rig: UiRig, change: str) -> None:
    tab, _ = open_tab(rig)
    rig.emit(status(SENT))

    def ask(_parent: Any, _text: str) -> bool:
        if change == "state":
            rig.emit(status(send(kind=SendKind.SENT, answer="shot echoed", attempt=2)))
        else:
            rig.proxy.end_session()
            assert rig.proxy.wait_worker(5.0)
            rig.drain()
            rig.start("second", mode="opengolfsim")
        return True

    tab.control.again.ask = ask
    tab.again_button.click()
    assert sent_again(rig) == []
    assert "its state changed" in tab.notice.text()


@pytest.mark.parametrize(
    "newer", [status(SENT, send(4, reason=NO_SPIN)), status(SENT, last_record=4)]
)
def test_a_yes_after_a_newer_record_sends_nothing(rig: UiRig, newer: OpenGolfSimStatus) -> None:
    tab, _ = open_tab(rig, answer=True)

    def ask(_parent: Any, _text: str) -> bool:
        assert tab.control.again.trigger() is False  # no second question over the first
        rig.emit(newer)
        return True

    rig.emit(status(SENT))
    tab.control.again.ask = ask
    tab.again_button.click()
    # The user answered for record 3, and record 3 is not the last shot now.
    assert sent_again(rig) == []
    assert tab.notice.text() == ("Record 3 not sent again: its state changed (the last shot is 4).")
    assert tab.again_button.isEnabled()  # for record 4
    assert tab.again_text.text().startswith("Record 4:")


def test_the_button_comes_back_when_the_bridge_gives_no_new_state(rig: UiRig) -> None:
    tab, _ = open_tab(rig)
    tab.control.again._timer.setInterval(20)
    rig.emit(status(REFUSED))
    tab.again_button.click()
    assert not tab.again_button.isEnabled()
    end = time.monotonic() + 5.0
    while not tab.again_button.isEnabled() and time.monotonic() < end:
        QTest.qWait(10)
    assert tab.again_button.isEnabled()
    assert "no new send state" in tab.notice.text()
    assert len(sent_again(rig)) == 1


def test_no_event_sends_a_shot_again_without_a_click(rig: UiRig) -> None:
    tab, asked = open_tab(rig, answer=True)
    for last in (REFUSED, NO_CONNECTION, PENDING, SENT, NO_ACK, FAULT):
        rig.emit(status(last, enabled=False), status(), status(last))
    tab.connect_button.click()  # Disconnect
    assert not tab.again_button.isEnabled()
    tab.connect_button.click()  # Connect
    tab.estimated.setChecked(not tab.estimated.isChecked())
    rig.emit(status(FAULT))
    assert sent_again(rig) == []
    assert asked.texts == []


# ---------------------------------------------------------------- the menu action


def test_the_menu_action_is_the_same_action_as_the_button(rig: UiRig) -> None:
    action = rig.window.ogs_again_action
    assert action.text() == again.BUTTON_TEXT
    assert not action.isEnabled() and action.toolTip() == again.OFF_TEXT
    tab, asked = open_tab(rig, answer=True)
    rig.emit(status(REFUSED))
    assert action.isEnabled() and again.CLUB_TEXT in action.toolTip()
    action.trigger()
    assert sent_again(rig) == [cmd.SendOpenGolfSimAgain(3, confirmed=False)]
    assert not action.isEnabled() and not tab.again_button.isEnabled()
    action.trigger()  # a second click
    assert len(sent_again(rig)) == 1 and asked.texts == []
    rig.emit(status(send(kind=SendKind.SENT, answer="shot echoed", attempt=2)))
    action.trigger()
    assert len(asked.texts) == 1
    assert sent_again(rig)[1:] == [cmd.SendOpenGolfSimAgain(3, confirmed=True)]
