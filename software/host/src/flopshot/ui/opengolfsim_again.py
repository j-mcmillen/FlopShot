"""The action "Send the last shot again" of the UI (issue #425, docs/opengolfsim-output.md,
section 12.2).

- ``again_state``, ``question_text``: pure functions from an ``OpenGolfSimStatus`` (its field
  ``sends``) to the state of the action and to the text of the question. No widget.
- ``SendAgainAction``: the action itself, one object for the run of the app
  (``OpenGolfSimControl.again``). The button of the OpenGolfSim tab and an action of the main
  window use the same object: ``state()`` for the display, ``trigger(parent)`` for the click.

Only ``trigger`` sends ``SendOpenGolfSimAgain``, and only a click of the user calls it: no
event of the core sends a shot again. A record that OpenGolfSim has or possibly has
(``SendAgain.CONFIRM``) goes only after the user answered the question with Yes. The command
goes through the app proxy: the UI thread opens no socket and does not wait on the network.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QMessageBox, QWidget

from flopshot.core import commands as cmd
from flopshot.output.opengolfsim import SendKind
from flopshot.output.sendstate import RecordSend, RecordSendState, SendAgain
from flopshot.output.shotvalues import REASON_NO_SPIN_LIVE

BUTTON_TEXT = "Send the last shot again"
OFF_TEXT = "The OpenGolfSim output is off, or there is no session."
NO_RECORD_TEXT = "The OpenGolfSim output has no shot record of this session yet."
SETTINGS_TEXT = "The rule of the values applies with the settings of now."
CLUB_TEXT = (
    "A club that you select after the shot does not change this shot. To send it, change "
    "'When a shot has no spin' in the OpenGolfSim tab first."
)
ASK_TEXT = "A question comes before the send."
RECENT_SHOTS_TEXT = "Look at RECENT SHOTS in OpenGolfSim first."

#: After a click the action waits for a new send state of the record. If none comes in this
#: time (for example the bridge refused the command), the action is possible again.
WAIT_MS = 3000

#: The answer text of the output for a sent shot that OpenGolfSim did not answer.
_NO_ANSWER = "no acknowledgement"

AskFunction = Callable[[QWidget | None, str], bool]


@dataclass(frozen=True, slots=True)
class AgainState:
    """What the button and the menu action show. ``detail``: the last shot record and its send
    state, or why there is none. ``tooltip``: ``detail`` and what a click does, or why a click
    is not possible. ``send``: the record of the action (None: no record)."""

    enabled: bool
    detail: str
    tooltip: str
    send: RecordSend | None = None
    text: str = BUTTON_TEXT


def last_send(status: Any) -> RecordSend | None:
    """The last shot record that the output knows."""
    sends = getattr(status, "sends", ()) if status is not None else ()
    return sends[-1] if sends else None


def _sentence(text: str) -> str:
    return text.rstrip(".") + "."


def _sent_notice(send: RecordSend) -> str:
    return f"Record {send.record}: the app sends it again."


def again_state(status: Any, *, on: bool = True, waiting: bool = False) -> AgainState:
    """The state of the action. ``status``: the last ``OpenGolfSimStatus`` or None. ``on``: the
    user turned the output on and a session operates. ``waiting``: a click waits for its new
    send state."""
    if not on or (status is not None and not status.enabled):
        return AgainState(False, OFF_TEXT, OFF_TEXT)
    send = last_send(status)
    if send is None:
        return AgainState(False, NO_RECORD_TEXT, NO_RECORD_TEXT)
    detail = _sentence(f"Record {send.record}: {send.text}")
    if waiting:
        return AgainState(False, detail, f"{detail} The app sends it again now.", send)
    if send.state is RecordSendState.PENDING:
        return AgainState(False, detail, f"{detail} The shot has no outcome yet.", send)
    if send.again is SendAgain.NO:
        return AgainState(False, detail, f"{detail} This record cannot be sent.", send)
    parts = [detail, f"Send record {send.record} to OpenGolfSim again.", SETTINGS_TEXT]
    if REASON_NO_SPIN_LIVE in send.reason:
        parts.append(CLUB_TEXT)
    if send.again is SendAgain.CONFIRM:
        parts.append(ASK_TEXT)
    return AgainState(True, detail, " ".join(parts), send)


def question_text(send: RecordSend) -> str:
    """The question before the send of a record that OpenGolfSim has or possibly has."""
    n = send.record
    if send.acknowledged and send.answer.rstrip(".") != _NO_ANSWER:
        text = f"OpenGolfSim has record {n}. A second send gives the shot two times in OpenGolfSim."
    else:
        if send.sent:
            why = f"Record {n} was sent, but OpenGolfSim gave no acknowledgement."
        elif send.kind is SendKind.FAILED:
            fault = f": {send.reason.rstrip('.')}" if send.reason else ""
            why = f"The send of record {n} had a fault during or after the write{fault}."
        else:
            why = f"The last send of record {n} did not go, but an earlier send possibly went."
        text = (
            f"{why} The shot is possibly in OpenGolfSim. {RECENT_SHOTS_TEXT} If the shot is "
            "there, a second send gives it two times."
        )
    return f"{text}\n\nSend record {n} again?"


def ask_user(parent: QWidget | None, text: str) -> bool:
    """The question dialog. The default button is No."""
    buttons = QMessageBox.StandardButton
    answer = QMessageBox.question(parent, BUTTON_TEXT, text, buttons.Yes | buttons.No, buttons.No)
    return answer == buttons.Yes


class Control(Protocol):
    """The part of ``OpenGolfSimControl`` that the action uses."""

    status: Any
    notice: str
    changed: Any

    @property
    def output_on(self) -> bool: ...

    def send_command(self, command: Any) -> bool: ...


class SendAgainAction(QObject):
    """The action "Send the last shot again" (see the module)."""

    def __init__(self, control: Control, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.control = control
        #: Asks the user (Yes: True). A test replaces it: no dialog opens.
        self.ask: AskFunction = ask_user
        self._asking = False
        #: The record state at the click, until a new state of the record comes.
        self._waiting_for: RecordSend | None = None
        #: The records of the session that went or possibly went in one of their attempts. A
        #: later attempt that did not go does not take the shot out of OpenGolfSim.
        self._possibly_there: set[int] = set()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(WAIT_MS)
        self._timer.timeout.connect(self._wait_over)

    def state(self) -> AgainState:
        waiting, last = self._waiting_for, last_send(self.control.status)
        state = again_state(
            self.control.status,
            on=self.control.output_on,
            # A newer record does not wait for the click on the record before it.
            waiting=waiting is not None and last is not None and last.record == waiting.record,
        )
        if state.enabled and self._needs_question(state.send) and ASK_TEXT not in state.tooltip:
            return AgainState(True, state.detail, f"{state.tooltip} {ASK_TEXT}", state.send)
        return state

    def trigger(self, parent: QWidget | None = None) -> bool:
        """The click of the user: ask if necessary, then send one command. Returns True if the
        command went to the core."""
        state = self.state()
        send = state.send
        if self._asking or not state.enabled or send is None:
            return False
        confirmed = False
        if self._needs_question(send):
            self._asking = True
            try:
                confirmed = self.ask(parent, question_text(send))
            finally:
                self._asking = False
            if not confirmed:
                return False
            # The events of the core continue while the dialog is open: the answer is only
            # for the state that the question told.
            if not self.control.output_on or send not in getattr(self.control.status, "sends", ()):
                self._notice(f"Record {send.record} not sent again: its state changed.")
                return False
        if not self.control.send_command(
            cmd.SendOpenGolfSimAgain(record=send.record, confirmed=confirmed)
        ):
            self.control.changed.emit()  # the control has the notice
            return False
        self._waiting_for = send
        self._timer.start()
        self._notice(_sent_notice(send))
        return True

    def on_status(self, status: Any) -> None:
        """A new status of the core (the control calls it before ``changed``)."""
        sends = getattr(status, "sends", ())
        self._possibly_there.update(s.record for s in sends if s.again is SendAgain.CONFIRM)
        waiting = self._waiting_for
        if waiting is not None and waiting not in sends:
            self._stop_waiting()
            if self.control.notice == _sent_notice(waiting):
                self.control.notice = ""  # the send state of the record tells the rest

    def reset(self) -> None:
        """A session starts or ends: its records are not those of the session before."""
        self._stop_waiting()
        self._possibly_there.clear()

    def _needs_question(self, send: RecordSend | None) -> bool:
        return send is not None and (
            send.again is SendAgain.CONFIRM or send.record in self._possibly_there
        )

    def _stop_waiting(self) -> None:
        self._waiting_for = None
        self._timer.stop()

    def _wait_over(self) -> None:
        waiting = self._waiting_for
        if waiting is None:
            return
        self._stop_waiting()
        self._notice(f"Record {waiting.record}: no new send state. Look at the messages.")

    def _notice(self, text: str) -> None:
        self.control.notice = text
        self.control.changed.emit()
