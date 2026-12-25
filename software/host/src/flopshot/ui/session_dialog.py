"""The start-session window (design 10.2).

Name, players, current player, club list, current club, ball type, notes (location, light,
setup, text), and at the right the mode of the session and the settings of the reference data
(design 10.3, issue #140). ``session_params()`` gives the ``SessionParams`` of the core; ``clubs()``
gives the club list of the session (a UI setting: keys 1 to 9, 0 and C use it).

With ``offer_root``, the window shows the sessions of that data root that have no end
(``ContinueOffer``, issue #428). "Continue the session" closes the window; ``session_params()``
then gives the parameters that continue it, and the values of the form are not used.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from flopshot.core.app import SessionParams
from flopshot.storage.model import SessionNotes
from flopshot.ui import style
from flopshot.ui.continue_offer import ContinueOffer
from flopshot.ui.fit import ElidedLabel
from flopshot.ui.keys import BALL_TYPES
from flopshot.ui.preferences import Preferences, split_list
from flopshot.ui.reference_settings import ReferenceSettingsForm
from flopshot.ui.status import MODE_TEXTS

NONE_TEXT = "(none)"
MIN_WIDTH_PX = 1000


class SessionDialog(QDialog):
    def __init__(
        self,
        prefs: Preferences,
        data_root: Path | None = None,
        parent: QWidget | None = None,
        *,
        offer_root: Path | None = None,
        mode: str = "capture",
    ) -> None:
        """``mode``: the mode that the window shows first (``--opengolfsim``: OpenGolfSim
        mode). The user can change it."""
        super().__init__(parent)
        self.setWindowTitle("FlopShot: start a session")
        self.data_root = data_root
        outer = QVBoxLayout(self)
        outer.addStrut(MIN_WIDTH_PX)  # not setMinimumWidth: the texts can need more
        columns = QHBoxLayout()  # two columns: the window fits a 1366 x 768 screen
        outer.addLayout(columns)
        left = QVBoxLayout()  # the offer and the form
        columns.addLayout(left, 1)
        self._prefs = prefs
        self._continue_params: SessionParams | None = None
        #: The sessions with no end, or None without ``offer_root``.
        self.offer: ContinueOffer | None = None
        if offer_root is not None:
            self.offer = ContinueOffer(offer_root, self)
            self.offer.continue_requested.connect(self._on_continue)
            self.offer.changed.connect(self._on_offer_changed)
            left.addWidget(self.offer)
        form = QFormLayout()
        left.addLayout(form)
        left.addStretch(1)
        self.name_edit = QLineEdit(prefs.name)
        self.players_edit = QLineEdit(", ".join(prefs.players))
        self.players_edit.setPlaceholderText("Names, separated by commas")
        self.player_combo = QComboBox()
        self.clubs_edit = QLineEdit(", ".join(prefs.clubs))
        self.clubs_edit.setToolTip(
            "The club list of the session, separated by commas. Keys 1 to 9 and 0 select the "
            "first 10 clubs. C and Shift+C select the next and the previous club."
        )
        self.club_combo = QComboBox()
        self.ball_combo = QComboBox()
        self.ball_combo.addItems(list(BALL_TYPES))
        self.ball_combo.setCurrentText(prefs.ball if prefs.ball in BALL_TYPES else "normal")
        self.location_edit = QLineEdit(prefs.location)
        self.light_edit = QLineEdit(prefs.light)
        self.setup_edit = QLineEdit(prefs.setup)
        self.text_edit = QPlainTextEdit()
        self.text_edit.setFixedHeight(70)
        form.addRow("Session name", self.name_edit)
        form.addRow("Players", self.players_edit)
        form.addRow("Current player", self.player_combo)
        form.addRow("Club list", self.clubs_edit)
        form.addRow("Current club", self.club_combo)
        form.addRow("Ball type", self.ball_combo)
        form.addRow("Location", self.location_edit)
        form.addRow("Light", self.light_edit)
        form.addRow("Setup", self.setup_edit)
        form.addRow("Notes", self.text_edit)
        root = "default (%USERPROFILE%\\FlopShot\\data)" if data_root is None else str(data_root)
        root_label = ElidedLabel(root)  # a long path does not make the window wider
        root_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        form.addRow("Data root", root_label)
        right = QVBoxLayout()
        columns.addLayout(right, 1)
        self.mode_combo = QComboBox()
        for value, text in MODE_TEXTS.items():
            self.mode_combo.addItem(text, value)
        self.mode_combo.setCurrentIndex(max(0, self.mode_combo.findData(mode)))
        self.mode_combo.setToolTip(
            "Capture mode: you can type the data of the reference device, and the OpenGolfSim "
            "output is off. OpenGolfSim mode: the output can send the shots."
        )
        mode_row = QFormLayout()
        mode_row.addRow("Mode", self.mode_combo)
        right.addLayout(mode_row)
        self.reference_form = ReferenceSettingsForm(prefs.reference)
        right.addWidget(self.reference_form)
        right.addStretch(1)
        self.error_label = QLabel()
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet(f"color: {style.LEVEL_COLOURS['error']};")
        outer.addWidget(self.error_label)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Start the session")
        buttons.accepted.connect(self._on_ok)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        self._fill_players(prefs.player)
        self._fill_clubs(prefs.club)
        self.players_edit.textChanged.connect(lambda _t: self._fill_players(self.player()))
        self.clubs_edit.textChanged.connect(lambda _t: self._fill_clubs(self.club()))
        self.name_edit.setFocus()

    # ------------------------------------------------------------------ values

    def players(self) -> list[str]:
        return split_list(self.players_edit.text())

    def clubs(self) -> list[str]:
        return split_list(self.clubs_edit.text())

    def player(self) -> str | None:
        text = self.player_combo.currentText()
        return None if not text or text == NONE_TEXT else text

    def club(self) -> str | None:
        text = self.club_combo.currentText()
        return None if not text or text == NONE_TEXT else text

    def _fill_players(self, keep: str | None) -> None:
        players = self.players()
        self.player_combo.blockSignals(True)
        self.player_combo.clear()
        self.player_combo.addItems([NONE_TEXT, *players])
        self.player_combo.setCurrentText(keep if keep in players else (players or [NONE_TEXT])[0])
        self.player_combo.blockSignals(False)

    def _fill_clubs(self, keep: str | None) -> None:
        clubs = self.clubs()
        self.club_combo.blockSignals(True)
        self.club_combo.clear()
        self.club_combo.addItems([NONE_TEXT, *clubs])
        self.club_combo.setCurrentText(keep if keep in clubs else NONE_TEXT)
        self.club_combo.blockSignals(False)

    def validate(self) -> str | None:
        """The problem in words, or None."""
        if not self.name_edit.text().strip():
            return "Type a session name."
        if not self.clubs():
            return "Type at least one club in the club list."
        return self.reference_form.problem()

    def _on_ok(self) -> None:
        problem = self.validate()
        if problem is not None:
            self.error_label.setText(problem)
            return
        self.accept()

    def _on_offer_changed(self) -> None:
        """The window gets the size for the offer. It must fit a 1366 x 768 screen."""
        assert self.offer is not None
        shown = not self.offer.isHidden()
        self.text_edit.setFixedHeight(40 if shown else 70)
        # The width comes from the layout: the offer has its minimum width in the left column.
        # ``activate`` alone does nothing here: the layout is active already.
        self.layout().invalidate()
        self.layout().activate()
        self.adjustSize()

    def _on_continue(self, _folder: Path) -> None:
        assert self.offer is not None
        self._continue_params = self.offer.session_params()
        if self._continue_params is not None:
            self.accept()

    def done(self, result: int) -> None:
        if self.offer is not None:
            self.offer.stop()
        super().done(result)

    def session_params(self) -> SessionParams:
        if self._continue_params is not None:
            return self._continue_params
        notes = SessionNotes(
            location=self.location_edit.text().strip(),
            light=self.light_edit.text().strip(),
            setup=self.setup_edit.text().strip(),
            text=self.text_edit.toPlainText().strip(),
        )
        return SessionParams(
            self.name_edit.text().strip(),
            self.data_root,
            players=self.players(),
            notes=notes,
            club=self.club(),
            ball=self.ball_combo.currentText(),
            player=self.player(),
            mode=str(self.mode_combo.currentData()),
            reference=self.reference_form.settings(),
        )

    def preferences(self) -> Preferences:
        """The values to keep for the next start. A continued session does not change them."""
        if self._continue_params is not None:
            return self._prefs
        params = self.session_params()
        return Preferences(
            clubs=self.clubs(),
            players=self.players(),
            name=params.name,
            club=params.club,
            ball=params.ball or "normal",
            player=params.player,
            location=params.notes.location,
            light=params.notes.light,
            setup=params.notes.setup,
            reference=self.reference_form.settings(),
        )
