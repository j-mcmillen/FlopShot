"""The current club, ball type and player, and the note of the last record (issue #34).

The selectors show the current values that the core reports (``CurrentValues``). A change
by the user gives ``current_changed(field, value)``; the main window sends ``SetCurrent``.
The note field: key N opens it, Enter (or the button) gives ``note_entered(text)``.
"""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QWidget,
)

from flopshot.ui import style
from flopshot.ui.fit import ElidedButton
from flopshot.ui.keys import BALL_TYPES

NONE_TEXT = "-"


class LabelsBar(QFrame):
    current_changed = Signal(str, object)  # field, value (None: not known)
    apply_requested = Signal()
    note_entered = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 2, 4, 2)
        self.combos: dict[str, QComboBox] = {}
        for field, title in (("club", "Club"), ("ball", "Ball"), ("player", "Player")):
            label = QLabel(title)
            style.set_font(label, 13)
            combo = QComboBox()
            style.set_font(combo, 14, bold=True)
            combo.setMinimumWidth(110)
            combo.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
            combo.activated.connect(lambda _i, f=field: self._user_changed(f))
            self.combos[field] = combo
            layout.addWidget(label)
            layout.addWidget(combo)
        self.combos["ball"].addItems([NONE_TEXT, *BALL_TYPES])
        self.apply_button = ElidedButton(min_text="L")
        self.apply_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.apply_button.clicked.connect(self.apply_requested.emit)
        layout.addWidget(self.apply_button)
        layout.addSpacing(16)
        self.note_edit = QLineEdit()
        self.note_edit.setMinimumWidth(160)
        self.note_edit.returnPressed.connect(self._on_note)
        self.note_button = QPushButton("Save note")
        self.note_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.note_button.clicked.connect(self._on_note)
        layout.addWidget(self.note_edit, 1)
        layout.addWidget(self.note_button)
        self.set_last(None)
        self.set_lists([], [])

    def set_last(self, number: int | None) -> None:
        """The record that key L and the note change (the last record of the core). The texts give
        its number: while a shot is in work, the window still shows the record before."""
        record = "the last record" if number is None else f"#{number:04d}"
        self.apply_button.setText(f"L  Apply to {record}")
        self.apply_button.setToolTip(
            "Apply the current club, ball type and player to the last record (key L)"
            + ("" if number is None else f": {record}")
        )
        self.note_edit.setPlaceholderText(f"N: note for {record}, then Enter")

    def set_lists(self, clubs: Sequence[str], players: Sequence[str]) -> None:
        for field, items in (("club", clubs), ("player", players)):
            combo = self.combos[field]
            keep = combo.currentText()
            combo.blockSignals(True)
            combo.clear()
            combo.addItems([NONE_TEXT, *items])
            combo.setCurrentText(keep if keep in items else NONE_TEXT)
            combo.blockSignals(False)

    def set_current(self, club: str | None, ball: str | None, player: str | None) -> None:
        for field, value in (("club", club), ("ball", ball), ("player", player)):
            combo = self.combos[field]
            combo.blockSignals(True)
            text = value if value is not None else NONE_TEXT
            if combo.findText(text) < 0:
                combo.addItem(text)  # a value from outside the list (for example a restart)
            combo.setCurrentText(text)
            combo.blockSignals(False)

    def current(self, field: str) -> str | None:
        text = self.combos[field].currentText()
        return None if text in ("", NONE_TEXT) else text

    def _user_changed(self, field: str) -> None:
        self.current_changed.emit(field, self.current(field))

    def open_note(self, text: str = "") -> None:
        """Key N: put the focus in the note field."""
        if text and not self.note_edit.text():
            self.note_edit.setText(text)
        self.note_edit.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.note_edit.selectAll()

    def _on_note(self) -> None:
        text = self.note_edit.text().strip()
        if text:  # an empty field does not clear the note of the record
            self.note_entered.emit(text)
        self.note_edit.clear()
        self.note_edit.clearFocus()
