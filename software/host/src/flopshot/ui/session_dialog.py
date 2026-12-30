"""The start-session window (design 10.2).

The short form (issue #593, owner decision D14): name, current player, current club, ball type
and mode. "More..." opens the other values in the same window: players, club list, notes
(location, light, setup, text), and the settings of the reference data (design 10.3, issue #140).
They keep their values of the last session. ``session_params()`` gives the ``SessionParams`` of
the core; ``clubs()`` gives the club list of the session (a UI setting: keys 1 to 9, 0 and C use
it).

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
    QPushButton,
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
#: The smallest width of the short form, and of the part at the right that "More..." opens (px).
SHORT_WIDTH_PX = 560
MORE_WIDTH_PX = 440
MORE_TEXT = "More..."
LESS_TEXT = "Less"
NOT_USED_TEXT = (
    'Or start a new session with the values below. "Continue the session" does not use them: the '
    "session keeps its own values."
)


def params_of(prefs: Preferences, data_root: Path | None, text: str = "") -> SessionParams:
    """The parameters of a new session with these values: for the start-session window, and for
    "New session with the same values". ``text``: the notes, which the app does not keep. The
    club and the player must be in their lists, as in the window."""
    players = list(prefs.players)
    return SessionParams(
        prefs.name.strip(),
        data_root,
        players=players,
        notes=SessionNotes(
            location=prefs.location, light=prefs.light, setup=prefs.setup, text=text
        ),
        club=prefs.club if prefs.club in prefs.clubs else None,
        ball=prefs.ball,
        player=prefs.player if prefs.player in players else None,
        mode=prefs.mode,
        reference=prefs.reference,
    )


class FieldError(QLabel):
    """The problem of a field, in the line below it. Without a problem it takes no space."""

    def __init__(self) -> None:
        super().__init__()
        self.setWordWrap(True)
        self.setStyleSheet(f"color: {style.LEVEL_COLOURS['error']};")
        self.hide()

    def show_problem(self, text: str) -> None:
        self.setText(text)
        self.setVisible(bool(text))


class SessionDialog(QDialog):
    def __init__(
        self,
        prefs: Preferences,
        data_root: Path | None = None,
        parent: QWidget | None = None,
        *,
        offer_root: Path | None = None,
        mode: str | None = None,
    ) -> None:
        """``mode``: the mode that the window shows first (``--opengolfsim``: OpenGolfSim mode).
        None: the mode of the last session. The user can change it."""
        super().__init__(parent)
        self.setWindowTitle("FlopShot: start a session")
        self.data_root = data_root
        outer = QVBoxLayout(self)
        columns = QHBoxLayout()  # two columns: the window fits a 1366 x 768 screen
        outer.addLayout(columns)
        left = QVBoxLayout()  # the offer, the short form and a part of "More"
        left.addStrut(SHORT_WIDTH_PX)  # not setMinimumWidth: the texts can need more
        columns.addLayout(left, 1)
        self._prefs = prefs
        self._continue_params: SessionParams | None = None
        #: The sessions with no end, or None without ``offer_root``.
        self.offer: ContinueOffer | None = None
        self.new_label = QLabel(NOT_USED_TEXT)
        self.new_label.setWordWrap(True)
        self.new_label.hide()
        if offer_root is not None:
            self.offer = ContinueOffer(offer_root, self)
            self.offer.continue_requested.connect(self._on_continue)
            self.offer.changed.connect(self._on_offer_changed)
            left.addWidget(self.offer)
            left.addWidget(self.new_label)
        self._build_short_form(left, prefs, mode)
        self._build_more(left, columns, prefs)
        left.addStretch(1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Start the session")
        buttons.accepted.connect(self._on_ok)
        buttons.rejected.connect(self.reject)
        self.more_button = QPushButton(MORE_TEXT)
        self.more_button.setAutoDefault(False)  # Enter starts the session, never this button
        self.more_button.setToolTip(
            "Players, club list, notes, location, light, setup and the reference device. "
            "The app uses the values of the last session."
        )
        self.more_button.clicked.connect(lambda: self.show_more(self.more_left.isHidden()))
        last = QHBoxLayout()
        last.addWidget(self.more_button)
        last.addWidget(buttons, 1)
        outer.addLayout(last)
        self._fill_players(prefs.player)
        self._fill_clubs(prefs.club)
        self.players_edit.textChanged.connect(lambda _t: self._fill_players(self.player()))
        self.clubs_edit.textChanged.connect(lambda _t: self._fill_clubs(self.club()))
        # A text that changes clears the problem of its field.
        self.name_edit.textChanged.connect(lambda _t: self.name_error.show_problem(""))
        self.clubs_edit.textChanged.connect(lambda _t: self.clubs_error.show_problem(""))
        for edit in self.reference_form.findChildren(QLineEdit):
            edit.textChanged.connect(lambda _t: self.reference_error.show_problem(""))
        self.name_edit.setFocus()

    def _build_short_form(self, column: QVBoxLayout, prefs: Preferences, mode: str | None) -> None:
        """The values that a user changes from one session to the next (owner decision D14)."""
        form = QFormLayout()
        column.addLayout(form)
        self.name_edit = QLineEdit(prefs.name)
        self.name_error = FieldError()
        self.player_combo = QComboBox()
        self.club_combo = QComboBox()
        self.ball_combo = QComboBox()
        self.ball_combo.addItems(list(BALL_TYPES))
        self.ball_combo.setCurrentText(prefs.ball if prefs.ball in BALL_TYPES else "normal")
        self.mode_combo = QComboBox()
        for value, text in MODE_TEXTS.items():
            self.mode_combo.addItem(text, value)
        self.mode_combo.setCurrentIndex(max(0, self.mode_combo.findData(mode or prefs.mode)))
        self.mode_combo.setToolTip(
            "Capture mode: you can type the data of the reference device, and the OpenGolfSim "
            "output is off. OpenGolfSim mode: the output can send the shots."
        )
        form.addRow("Session name", self.name_edit)
        form.addRow(self.name_error)
        self.no_players_label = QLabel('To add players, push "More...".')
        self.no_players_label.setStyleSheet(f"color: {style.MUTED};")
        form.addRow("Current player", self.player_combo)
        form.addRow("", self.no_players_label)
        form.addRow("Current club", self.club_combo)
        form.addRow("Ball type", self.ball_combo)
        form.addRow("Mode", self.mode_combo)

    def _build_more(self, left: QVBoxLayout, columns: QHBoxLayout, prefs: Preferences) -> None:
        """The other values, hidden until the user pushes "More...": one part below the short
        form, one part at the right."""
        self.players_edit = QLineEdit(", ".join(prefs.players))
        self.players_edit.setPlaceholderText("Names, separated by commas")
        self.clubs_edit = QLineEdit(", ".join(prefs.clubs))
        self.clubs_edit.setToolTip(
            "The club list of the session, separated by commas. Keys 1 to 9 and 0 select the "
            "first 10 clubs. C and Shift+C select the next and the previous club."
        )
        self.clubs_error = FieldError()
        self.location_edit = QLineEdit(prefs.location)
        self.light_edit = QLineEdit(prefs.light)
        self.setup_edit = QLineEdit(prefs.setup)
        self.text_edit = QPlainTextEdit()
        self.text_edit.setFixedHeight(70)
        self.text_edit.setTabChangesFocus(True)
        root = "default (%USERPROFILE%\\FlopShot\\data)"
        root_label = ElidedLabel(root if self.data_root is None else str(self.data_root))
        # A long path does not make the window wider.
        root_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.reference_form = ReferenceSettingsForm(prefs.reference)
        self.reference_error = FieldError()
        self.more_left = QWidget()
        form = QFormLayout(self.more_left)
        form.setContentsMargins(0, 0, 0, 0)
        form.addRow("Players", self.players_edit)
        form.addRow("Club list", self.clubs_edit)
        form.addRow(self.clubs_error)
        form.addRow("Notes", self.text_edit)
        left.addWidget(self.more_left)
        self.more_right = QWidget()
        right = QVBoxLayout(self.more_right)
        right.setContentsMargins(0, 0, 0, 0)
        right.addStrut(MORE_WIDTH_PX)
        place = QFormLayout()
        place.addRow("Location", self.location_edit)
        place.addRow("Light", self.light_edit)
        place.addRow("Setup", self.setup_edit)
        place.addRow("Data root", root_label)
        right.addLayout(place)
        right.addWidget(self.reference_form)
        right.addWidget(self.reference_error)
        right.addStretch(1)
        columns.addWidget(self.more_right, 1)
        self.more_left.hide()
        self.more_right.hide()

    def show_more(self, shown: bool) -> None:
        """Open or close the part "More". Its values stay, and the session uses them also while
        the part is closed."""
        self.more_left.setVisible(shown)
        self.more_right.setVisible(shown)
        self.more_button.setText(LESS_TEXT if shown else MORE_TEXT)
        self.no_players_label.setVisible(not shown and not self.players())
        self._fit()

    def _fit(self) -> None:
        """The window gets the size for its parts. It must fit a 1366 x 768 screen."""
        # ``activate`` alone does nothing here: the layout is active already.
        self.layout().invalidate()
        self.layout().activate()
        self.adjustSize()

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
        self.no_players_label.setVisible(not players and self.more_left.isHidden())

    def _fill_clubs(self, keep: str | None) -> None:
        clubs = self.clubs()
        self.club_combo.blockSignals(True)
        self.club_combo.clear()
        self.club_combo.addItems([NONE_TEXT, *clubs])
        self.club_combo.setCurrentText(keep if keep in clubs else NONE_TEXT)
        self.club_combo.blockSignals(False)

    def validate(self) -> str | None:
        """The first problem in words, or None."""
        problems = self._problems()
        return problems[0][1] if problems else None

    def _problems(self) -> list[tuple[FieldError, str, QWidget]]:
        """Each problem: its line, its text, and the field that gets the focus."""
        found: list[tuple[FieldError, str, QWidget]] = []
        if not self.name_edit.text().strip():
            found.append((self.name_error, "Type a session name.", self.name_edit))
        if not self.clubs():
            text = "Type at least one club in the club list."
            found.append((self.clubs_error, text, self.clubs_edit))
        reference = self.reference_form.problem()
        if reference:
            found.append((self.reference_error, reference, self.reference_form))
        return found

    def error_text(self) -> str:
        """The problems that the window shows now."""
        lines = (self.name_error, self.clubs_error, self.reference_error)
        return " ".join(line.text() for line in lines if line.text())

    def _on_ok(self) -> None:
        problems = self._problems()
        for line in (self.name_error, self.clubs_error, self.reference_error):
            line.show_problem(next((text for own, text, _ in problems if own is line), ""))
        if not problems:
            self.accept()
            return
        # A problem of a hidden field opens "More": the user must see the field.
        if any(line is not self.name_error for line, _, _ in problems):
            self.show_more(True)
        self._fit()
        problems[0][2].setFocus()

    def _on_offer_changed(self) -> None:
        assert self.offer is not None
        shown = not self.offer.isHidden()
        self.new_label.setVisible(shown)
        self.text_edit.setFixedHeight(40 if shown else 70)
        self._fit()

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
        text = self.text_edit.toPlainText().strip()
        return params_of(self._values(), self.data_root, text)

    def preferences(self) -> Preferences:
        """The values to keep for the next start. A continued session does not change them."""
        return self._prefs if self._continue_params is not None else self._values()

    def _values(self) -> Preferences:
        return Preferences(
            clubs=self.clubs(),
            players=self.players(),
            name=self.name_edit.text().strip(),
            club=self.club(),
            ball=self.ball_combo.currentText(),
            player=self.player(),
            location=self.location_edit.text().strip(),
            light=self.light_edit.text().strip(),
            setup=self.setup_edit.text().strip(),
            reference=self.reference_form.settings(),
            mode=str(self.mode_combo.currentData()),
        )
