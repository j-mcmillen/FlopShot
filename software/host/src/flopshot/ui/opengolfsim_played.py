"""The question before the shots of a played session go to OpenGolfSim (issue #425, part 5;
docs/opengolfsim-output.md, section 13).

A played session (``flopshot --sim --play``) has synthetic shots. OpenGolfSim plays each shot
as a real shot. Thus the output holds the records of a played session back
(``OpenGolfSimStatus.played_held``) until the user permits them.

``PlayedQuestion`` reads the status of the output and asks the user one time for each session.
Yes: ``OpenGolfSimControl.send_played`` is on, and ``SetOpenGolfSim`` goes to the core with the
configuration of now. No: no command goes, and a message tells how to permit the shots later.
After Disconnect the permission is off, and the question comes again at the next Connect.

The permission is for one session. The control sets it back at Disconnect, at the start and at
the end of a session. The preference store never gets it.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QMessageBox, QWidget

from flopshot.core import commands as cmd

#: The question to the user. Yes permits the shots; the default is No.
Ask = Callable[[str], bool]
#: ``MessageArea.add`` of the main window: level, source, text.
Report = Callable[[str, str, str], None]

SOURCE = "opengolfsim"

QUESTION_TEXT = (
    "This session is played: the shots are synthetic. OpenGolfSim plays each shot as a real "
    "shot (its shot list, the score of a round). Send the played shots to OpenGolfSim?"
)
YES_TEXT = (
    "The played shots go to OpenGolfSim as real shots until Disconnect or the end of this "
    "session. A shot that was held back before does not go by itself."
)
NO_TEXT = (
    "The played shots are not sent to OpenGolfSim. To send them: menu Connection, OpenGolfSim, "
    "push Disconnect, then Connect. The question comes again."
)
TOO_LATE_TEXT = (
    "The played shots are not sent to OpenGolfSim: the session or the connection changed "
    "before the answer."
)


def ask_box(parent: QWidget | None, text: str) -> bool:
    """The question as a window. The default button and Esc are No."""
    buttons = QMessageBox.StandardButton
    answer = QMessageBox.question(parent, "FlopShot", text, buttons.Yes | buttons.No, buttons.No)
    return answer == buttons.Yes


class PlayedQuestion(QObject):
    """Asks one time for each played session (see the module).

    ``control``: the ``OpenGolfSimControl`` of the main window. ``ask``: the question (the
    tests give their own function; the default opens a window). ``report``: shows a message."""

    def __init__(
        self,
        control: Any,
        report: Report,
        *,
        ask: Ask | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.control = control
        self.report = report
        self.ask: Ask = ask if ask is not None else lambda text: ask_box(parent, text)
        self._asked = False
        #: Changes at each new session, session end and Disconnect: an answer to an older
        #: question does not count.
        self._period = 0
        # The question opens in its own event, not in the slot of the status: Qt does not
        # start the drain timer of ``AppProxy`` again while its slot waits for an answer, and
        # the main window must get the events of the core during the question.
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._question)
        # The control connected its slots before: its state is up to date in these slots.
        events = control.proxy.events
        events.opengolfsim_status.connect(self.on_status)
        events.app_started.connect(self._new_period)
        events.app_ended.connect(self._new_period)
        control.changed.connect(self._on_control_changed)

    def on_status(self, status: Any) -> None:
        held = bool(status.enabled and status.played_held)
        if not held or self._asked or not self.control.wanted or self.control.send_played:
            return
        self._asked = True
        self._timer.start()

    def _on_control_changed(self) -> None:
        if not self.control.wanted:  # Disconnect: the next Connect asks again
            self._new_period()

    def _new_period(self, _event: object = None) -> None:
        self._period += 1
        self._asked = False
        self._timer.stop()

    def _question(self) -> None:
        period = self._period
        yes = self.ask(QUESTION_TEXT)
        if not yes:
            self.report("warning", SOURCE, NO_TEXT)
            return
        control = self.control
        # The window of the question has its own event loop: the state can be different now.
        if period != self._period or not control.wanted or not control.running:
            self.report("warning", SOURCE, TOO_LATE_TEXT)
            return
        control.send_played = True
        if not control.proxy.command(cmd.SetOpenGolfSim(control.config())):
            control.send_played = False
            self.report("warning", SOURCE, TOO_LATE_TEXT)
            return
        self.report("warning", SOURCE, YES_TEXT)
