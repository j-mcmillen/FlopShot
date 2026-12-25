"""The offer to continue a session that has no end (issue #428, design 10.2).

``ContinueOffer`` is a widget of its own: the start-session window shows it, and another window
can show it too. The data root goes in; the folder of the selected session comes out
(``continue_requested``, ``selected_folder``, ``session_params``). It starts no session itself.

The widget is hidden while the data root has no session with no end. The file work runs in a
worker thread (``browser_jobs.JobRunner``). It first completes the ``.partial`` records of each
such session: thus the shot browser shows them also if the user does not continue the session.
It writes no end: only the button "End the session" does that.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from flopshot.calibration.store import calibration_root_for
from flopshot.core.app import SessionParams
from flopshot.core.calibration import SessionCalibrationCheck, check_session_calibration
from flopshot.storage.lock import SessionInUseError
from flopshot.storage.recovery import (
    OpenSession,
    complete_session,
    end_open_session,
    find_open_sessions,
)
from flopshot.ui.browser_jobs import JobRunner

log = logging.getLogger(__name__)

TITLE = "Sessions with no end"
HELP_TEXT = "The app stopped before the end of these sessions. Select one to continue it."
SYNTHETIC_TEXT = "This is a synthetic session. The app does not continue it."
LIST_HEIGHT = 64
MIN_WIDTH = 680
#: The lines of the longest calibration text at the minimum width.
DETAIL_LINES = 3
_LANE = "files"


@dataclass(frozen=True, slots=True)
class OfferedSession:
    """One line of the offer. ``calibration`` None: a synthetic session."""

    session: OpenSession
    calibration: SessionCalibrationCheck | None

    @property
    def title(self) -> str:
        s = self.session
        start = datetime.fromisoformat(s.start_utc).astimezone().strftime("%Y-%m-%d %H:%M")
        text = f"{s.name}   {start}   {s.records} record{'' if s.records == 1 else 's'}"
        return f"{text}, {s.partial} not complete" if s.partial else text

    @property
    def detail(self) -> str:
        return SYNTHETIC_TEXT if self.calibration is None else self.calibration.text


def examine_open_sessions(data_root: Path) -> list[OfferedSession]:
    """Complete the ``.partial`` records of the sessions with no end, then list the sessions,
    the newest first. A problem of one session gives a line in the log. Not in the UI thread:
    a rename that Windows refuses can take some seconds."""
    for session in find_open_sessions(data_root):
        try:
            complete_session(session.folder)
        except (OSError, SessionInUseError, ValueError) as exc:
            log.warning("session %s was not completed: %s", session.folder.name, exc)
    root = calibration_root_for(data_root)
    offered = []
    for session in find_open_sessions(data_root):
        try:
            check = None if session.synthetic else check_session_calibration(session.folder, root)
        except Exception as exc:  # a damaged file must not stop the offer
            log.warning("session calibration of %s: %s", session.folder.name, exc)
            check = SessionCalibrationCheck(False, f"The session calibration is not known: {exc}")
        offered.append(OfferedSession(session, check))
    return offered


class ContinueOffer(QGroupBox):
    #: The user pushed "Continue the session": the folder of the session (``Path``).
    continue_requested = Signal(object)
    #: The list of the sessions was read again (the widget is now visible or hidden).
    changed = Signal()

    def __init__(self, data_root: Path, parent: QWidget | None = None) -> None:
        super().__init__(TITLE, parent)
        self.data_root = Path(data_root)
        self.offered: list[OfferedSession] = []
        self._busy = False
        self._jobs = JobRunner(self)
        layout = QVBoxLayout(self)
        layout.addWidget(self._label(HELP_TEXT))
        self.list = QListWidget()
        self.list.setFixedHeight(LIST_HEIGHT)
        self.list.currentRowChanged.connect(lambda _row: self._show_selected())
        layout.addWidget(self.list)
        self.detail_label = self._label("")
        # The layout of a dialog can give a text with line breaks less height than it needs.
        self.detail_label.setMinimumHeight(
            DETAIL_LINES * self.detail_label.fontMetrics().lineSpacing() + 4
        )
        self.setMinimumWidth(MIN_WIDTH)
        layout.addWidget(self.detail_label)
        self.continue_button = QPushButton("Continue the session")
        self.continue_button.clicked.connect(self._on_continue)
        self.end_button = QPushButton("End the session")
        self.end_button.setToolTip(
            "Write the end of the session. The time of the end is the time of its last event. "
            "The records stay."
        )
        self.end_button.clicked.connect(self._on_end)
        row = QHBoxLayout()
        for button in (self.continue_button, self.end_button):
            button.setAutoDefault(False)  # Enter in a text field does not push it
            row.addWidget(button)
        row.addStretch(1)
        layout.addLayout(row)
        self.hide()
        self.refresh()

    @staticmethod
    def _label(text: str) -> QLabel:
        label = QLabel(text)
        label.setWordWrap(True)
        return label

    # ------------------------------------------------------------------ interface

    def selected(self) -> OfferedSession | None:
        row = self.list.currentRow()
        return self.offered[row] if 0 <= row < len(self.offered) else None

    def selected_folder(self) -> Path | None:
        """The folder of the selected session, or None."""
        item = self.selected()
        return None if item is None else item.session.folder

    def session_params(self) -> SessionParams | None:
        """The parameters that continue the selected session (``bridge.start_session``)."""
        item = self.selected()
        if item is None:
            return None
        s = item.session
        return SessionParams(
            s.name, s.folder.parent, players=list(s.players), continue_folder=s.folder
        )

    def refresh(self) -> None:
        """Examine the data root again, in the worker thread."""
        self._run(partial(examine_open_sessions, self.data_root), self._show_offered)

    def stop(self) -> None:
        """The window closes: no more results. A job that runs completes its file work."""
        self._jobs.close()

    def wait_idle(self, timeout: float = 10.0) -> bool:
        """For tests: wait for the worker thread and show its results."""
        return self._jobs.wait_idle(timeout)

    # ------------------------------------------------------------------ work

    def _run(self, job, on_done) -> None:  # noqa: ANN001
        self._set_busy(True)

        def failed(exc: BaseException) -> None:
            log.warning("sessions with no end: %s", exc)
            self._set_busy(False)
            self.detail_label.setText(f"Not done: {exc}")

        if not self._jobs.submit(_LANE, job, on_done, failed):
            self._set_busy(False)

    def _set_busy(self, busy: bool) -> None:
        """While the worker uses the sessions, the buttons do not operate: it has their lock."""
        self._busy = busy
        self._update_buttons()

    def _show_offered(self, offered: list[OfferedSession]) -> None:
        keep = self.selected_folder()
        self.offered = offered
        self.list.blockSignals(True)
        self.list.clear()
        self.list.addItems([item.title for item in offered])
        folders = [item.session.folder for item in offered]
        if folders:
            self.list.setCurrentRow(folders.index(keep) if keep in folders else 0)
        self.list.blockSignals(False)
        self._busy = False
        self._show_selected()
        self.setVisible(bool(offered))
        self.changed.emit()

    def _show_selected(self) -> None:
        item = self.selected()
        self.detail_label.setText("" if item is None else item.detail)
        self._update_buttons()

    def _update_buttons(self) -> None:
        item = self.selected()
        self.end_button.setEnabled(item is not None and not self._busy)
        self.continue_button.setEnabled(
            item is not None and not self._busy and not item.session.synthetic
        )

    def _on_continue(self) -> None:
        folder = self.selected_folder()
        if folder is not None and not self._busy:
            self.continue_requested.emit(folder)

    def _on_end(self) -> None:
        folder = self.selected_folder()
        if folder is not None and not self._busy:
            self._run(partial(end_open_session, folder), lambda _info: self.refresh())
