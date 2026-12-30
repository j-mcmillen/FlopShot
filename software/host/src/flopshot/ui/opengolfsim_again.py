"""The action "Send the last shot again" of the UI (issue #425, docs/opengolfsim-output.md,
section 12.2).

- ``again_state``, ``question_text``: pure functions from an ``OpenGolfSimStatus`` (its fields
  ``sends`` and ``last_record``) to the state of the action and to the text of the question. No
  widget. The record of the action is the last shot record of the session, also when it
  has no send state (the output was off at the shot).
- ``SendAgainAction``: the action itself, one object for the run of the app
  (``OpenGolfSimControl.again``). The button of the section "OpenGolfSim" and an action of the main
  window use the same object: ``state()`` for the display, ``trigger(parent)`` for the click.

Only ``trigger`` sends ``SendOpenGolfSimAgain``, and only a click of the user calls it: no
event of the core sends a shot again. A record that OpenGolfSim has or possibly has
(``SendAgain.CONFIRM``) goes only after the user answered the question with Yes. The command
goes through the app proxy: the UI thread opens no socket and does not wait on the network.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any, Protocol

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QMessageBox, QWidget

from flopshot.core import commands as cmd
from flopshot.core.referencing import OUTPUT_OFF_TEXT
from flopshot.output.opengolfsim import SendKind
from flopshot.output.sendstate import RecordSend, RecordSendState, SendAgain
from flopshot.output.shotvalues import REASON_NO_SPIN_LIVE

BUTTON_TEXT = "Send the last shot again"
OFF_TEXT = "The OpenGolfSim output is off, or there is no session."
NO_RECORD_TEXT = "There is no shot record in this session yet."
#: The state of a record without a send state (the output was off at the shot).
NO_ATTEMPT_TEXT = "no attempt to send yet"
SETTINGS_TEXT = "The rule of the values applies with the settings of now."
CLUB_TEXT = (
    "A club that you select after the shot does not change this shot. To send it, change "
    "'When a shot has no spin' in the page Settings first."
)
HELD_TEXT = (
    "The output holds the shots of this played session back. To send them, push Disconnect, then "
    "Connect in the page Settings (OpenGolfSim), and answer the question with Yes."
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
    is not possible. ``record``: the record of the action (None: no record). ``send``: its send
    state (None: it had no attempt)."""

    enabled: bool
    detail: str
    tooltip: str
    record: int | None = None
    send: RecordSend | None = None
    text: str = BUTTON_TEXT


#: A shot record and its send state (None: it had no attempt).
Shot = tuple[int, RecordSend | None]


def last_shot(status: Any) -> Shot | None:
    """The last shot record of the session. A record that was made while the output was
    off has no send state: only ``last_record`` tells it."""
    if status is None:
        return None
    send = status.sends[-1] if status.sends else None
    number = status.last_record
    if number is not None and (send is None or number > send.record):
        return number, None
    return None if send is None else (send.record, send)


def _sentence(text: str) -> str:
    return text.rstrip(".") + "."


def _sent_notice(shot: Shot) -> str:
    return f"Record {shot[0]}: the app sends it{'' if shot[1] is None else ' again'}."


def again_state(status: Any, *, on: bool = True, waiting: bool = False) -> AgainState:
    """The state of the action. ``status``: the last ``OpenGolfSimStatus`` or None. ``on``: the
    user turned the output on and a session operates. ``waiting``: a click waits for its new
    send state."""
    if not on or (status is not None and not status.enabled):
        return AgainState(False, OFF_TEXT, OFF_TEXT)
    shot = last_shot(status)
    if shot is None:
        return AgainState(False, NO_RECORD_TEXT, NO_RECORD_TEXT)
    number, send = shot
    again = "" if send is None else " again"
    detail = _sentence(f"Record {number}: {NO_ATTEMPT_TEXT if send is None else send.text}")

    def off(why: str) -> AgainState:
        return AgainState(False, detail, f"{detail} {why}", number, send)

    if waiting:
        return off(f"The app sends it{again} now.")
    if send is not None and send.state is RecordSendState.PENDING:
        return off("The shot has no outcome yet.")
    refusal = status.last_record_refusal if status.last_record == number else ""
    if refusal or (send is not None and send.again is SendAgain.NO):
        return off(f"This record cannot be sent{f': {refusal}' if refusal else ''}.")
    if status.played_held:
        return off(HELD_TEXT)
    parts = [detail, f"Send record {number} to OpenGolfSim{again}.", SETTINGS_TEXT]
    if send is not None and REASON_NO_SPIN_LIVE in send.reason:
        parts.append(CLUB_TEXT)
    if send is not None and send.again is SendAgain.CONFIRM:
        parts.append(ASK_TEXT)
    return AgainState(True, detail, " ".join(parts), number, send)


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
            went = "went" if send.earlier == "sent" else "possibly went"
            why = f"The last send of record {n} did not go, but an earlier send {went}."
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

    def send_command(self, command: Any, *, activity: bool = False) -> bool: ...


class SendAgainAction(QObject):
    """The action "Send the last shot again" (see the module)."""

    def __init__(self, control: Control, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.control = control
        #: Asks the user (Yes: True). A test replaces it: no dialog opens.
        self.ask: AskFunction = ask_user
        self._asking = False
        #: The record and its send state at the click, until a new state of the record comes.
        self._waiting_for: Shot | None = None
        #: The records of the session that went or possibly went in one of their attempts. A
        #: later attempt that did not go does not take the shot out of OpenGolfSim.
        self._possibly_there: set[int] = set()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(WAIT_MS)
        self._timer.timeout.connect(self._wait_over)

    def state(self) -> AgainState:
        waiting, last = self._waiting_for, last_shot(self.control.status)
        state = again_state(
            self.control.status,
            on=self.control.output_on,
            # A newer record does not wait for the click on the record before it.
            waiting=waiting is not None and last is not None and last[0] == waiting[0],
        )
        if not state.enabled and getattr(self.control, "capture_mode", False):
            return replace(state, tooltip=OUTPUT_OFF_TEXT)  # the mode is the reason (#140)
        if state.enabled and self._needs_question(state.send) and ASK_TEXT not in state.tooltip:
            return replace(state, tooltip=f"{state.tooltip} {ASK_TEXT}")
        return state

    def trigger(self, parent: QWidget | None = None, *, activity: bool = False) -> bool:
        """The click of the user: ask if necessary, then send one command. Returns True if the
        command went to the core. ``activity``: a button of the main window, which sends the user
        activity before its command (design 9.1)."""
        state = self.state()
        number, send = state.record, state.send
        if self._asking or not state.enabled or number is None:
            return False
        shot = (number, send)
        confirmed = False
        if send is not None and self._needs_question(send):
            self._asking = True
            try:
                confirmed = self.ask(parent, question_text(send))
            finally:
                self._asking = False
            if not confirmed:
                return False
            # The events of the core continue while the dialog is open: the answer is only
            # for the state that the question told, and only while the record is the last shot.
            now = last_shot(self.control.status) if self.control.output_on else None
            if now != shot:
                newer = "" if now is None or now[0] == number else f" (the last shot is {now[0]})"
                self._notice(f"Record {number} not sent again: its state changed{newer}.")
                return False
        command = cmd.SendOpenGolfSimAgain(record=number, confirmed=confirmed)
        if not self.control.send_command(command, activity=activity):
            self.control.changed.emit()  # the control has the notice
            return False
        self._waiting_for = shot
        self._timer.start()
        self._notice(_sent_notice(shot))
        return True

    def on_status(self, status: Any) -> None:
        """A new status of the core (the control calls it before ``changed``)."""
        sends = getattr(status, "sends", ())
        self._possibly_there.update(s.record for s in sends if s.again is SendAgain.CONFIRM)
        waiting = self._waiting_for
        if waiting is None:
            return
        if next((s for s in sends if s.record == waiting[0]), None) != waiting[1]:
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
        self._notice(f"Record {waiting[0]}: no new send state. Look at the messages.")

    def _notice(self, text: str) -> None:
        self.control.notice = text
        self.control.changed.emit()
