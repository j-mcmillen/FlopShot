"""The label editor of the shot browser (owner decisions of milestone 6).

One record selected: club, ball, player, note and the two reports, and Undo. Each change of
the user is one ``LabelEdit`` (one change in the history of labels.json): a choice in a list,
Enter in a text field, the "Save note" button or a click on a report box. Several records
selected: club, ball and player for all of them (after a question), and "Mark bad" / "Mark
good" (``reports.bad_capture``). Nothing is ever deleted.

The panel only emits requests. The window does the edits in a worker thread and shows the
result.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from flopshot.ui.keys import BALL_TYPES

#: The text of "no value" (None) in the lists.
NONE_TEXT = "-"
#: The value of a field that differs between the selected records.
SEVERAL = object()


def value_of(text: str) -> str | None:
    text = text.strip()
    return None if text in ("", NONE_TEXT) else text


def common_value(records: Sequence[Any], name: str) -> Any:
    """The value of a field if all records have it, else ``SEVERAL``."""
    values = {getattr(r, name) for r in records}
    return values.pop() if len(values) == 1 else SEVERAL


class EditPanel(QGroupBox):
    """Requests: ``edit_requested(field, value)``, ``undo_requested()``,
    ``mark_requested(bad)``. ``confirm`` asks before a change of several records (tests
    replace it)."""

    edit_requested = Signal(str, object)
    undo_requested = Signal()
    mark_requested = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Labels", parent)
        self.records: list[Any] = []
        self.current: dict[str, Any] = {}
        self.confirm: Callable[[str], bool] = lambda _text: True
        self._updating = False
        layout = QVBoxLayout(self)
        self.title = QLabel("No record selected")
        self.title.setWordWrap(True)
        layout.addWidget(self.title)
        form = QFormLayout()
        self.club = self._combo(editable=True)
        self.ball = self._combo(editable=False)
        self.ball.addItems([NONE_TEXT, *BALL_TYPES])
        self.player = self._combo(editable=True)
        form.addRow("Club", self.club)
        form.addRow("Ball", self.ball)
        form.addRow("Player", self.player)
        self.note = QLineEdit()
        self.note.setPlaceholderText("Note (Enter saves it)")
        self.note.returnPressed.connect(self._note_entered)
        self.save_note = QPushButton("Save note")
        self.save_note.clicked.connect(self._note_entered)
        note_row = QHBoxLayout()
        note_row.addWidget(self.note, 1)
        note_row.addWidget(self.save_note)
        form.addRow("Note", note_row)
        layout.addLayout(form)
        self.false_trigger = QCheckBox("False trigger")
        self.bad_capture = QCheckBox("Bad capture")
        self.false_trigger.clicked.connect(
            lambda on: self._request("reports.false_trigger", bool(on))
        )
        self.bad_capture.clicked.connect(lambda on: self._request("reports.bad_capture", bool(on)))
        reports = QHBoxLayout()
        reports.addWidget(self.false_trigger)
        reports.addWidget(self.bad_capture)
        reports.addStretch(1)
        layout.addLayout(reports)
        buttons = QHBoxLayout()
        self.undo_button = QPushButton("Undo")
        self.undo_button.setToolTip("Undo the last label change of the selected record")
        self.undo_button.clicked.connect(self.undo_requested.emit)
        self.mark_bad = QPushButton("Mark bad")
        self.mark_bad.setToolTip("Bad capture: true for each selected record")
        self.mark_bad.clicked.connect(lambda: self._mark(True))
        self.mark_good = QPushButton("Mark good")
        self.mark_good.setToolTip("Bad capture: false for each selected record")
        self.mark_good.clicked.connect(lambda: self._mark(False))
        for button in (self.undo_button, self.mark_bad, self.mark_good):
            buttons.addWidget(button)
        layout.addLayout(buttons)
        layout.addStretch(1)
        self.club.textActivated.connect(lambda text: self._request("club", value_of(text)))
        self.player.textActivated.connect(lambda text: self._request("player", value_of(text)))
        self.ball.textActivated.connect(lambda text: self._request("ball", value_of(text)))
        for combo, name in ((self.club, "club"), (self.player, "player")):
            line = combo.lineEdit()
            assert line is not None
            line.returnPressed.connect(
                lambda c=combo, n=name: self._request(n, value_of(c.currentText()))
            )
        self.show_records([])

    @staticmethod
    def _combo(editable: bool) -> QComboBox:
        combo = QComboBox()
        combo.setEditable(editable)
        if editable:
            combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            completer = combo.completer()
            if completer is not None:  # "DR" and "Dr" are different labels
                completer.setCaseSensitivity(Qt.CaseSensitivity.CaseSensitive)
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(8)
        return combo

    def set_lists(self, clubs: Iterable[str], players: Iterable[str]) -> None:
        """The choices of the club and player lists (the text field takes other values)."""
        self._updating = True
        try:
            for combo, values in ((self.club, clubs), (self.player, players)):
                text = combo.currentText()
                combo.clear()
                combo.addItems([NONE_TEXT, *dict.fromkeys(v for v in values if v)])
                combo.setCurrentText(text)
        finally:
            self._updating = False

    # ----- state ----------------------------------------------------------------------------

    @property
    def multi(self) -> bool:
        return len(self.records) > 1

    def show_records(self, records: Sequence[Any]) -> None:
        """The selected records: none, one or several."""
        self.records = list(records)
        self._updating = True
        try:
            count = len(self.records)
            if count == 0:
                self.title.setText("No record selected")
            elif count == 1:
                r = self.records[0]
                self.title.setText(f"{r.session_name}  #{r.number:04d}")
            else:
                self.title.setText(
                    f"{count} records selected: club, ball and player change for all of them"
                )
            self.current = {}
            for name, combo in (("club", self.club), ("ball", self.ball), ("player", self.player)):
                value = common_value(self.records, name) if count else SEVERAL
                self.current[name] = value
                if value is SEVERAL:
                    combo.setCurrentIndex(-1)
                    if combo.isEditable():
                        combo.setEditText("")
                else:
                    combo.setCurrentText(NONE_TEXT if value is None else str(value))
                combo.setEnabled(count > 0)
            single = count == 1
            note = (self.records[0].note or "") if single else ""
            self.current["note"] = note if single else SEVERAL
            self.note.setText(note)
            for widget in (self.note, self.save_note, self.undo_button):
                widget.setEnabled(single)
            for box, name in (
                (self.false_trigger, "false_trigger"),
                (self.bad_capture, "bad_capture"),
            ):
                box.setChecked(single and bool(getattr(self.records[0], name)))
                box.setEnabled(single)
                self.current[f"reports.{name}"] = box.isChecked() if single else SEVERAL
            self.mark_bad.setEnabled(count > 0)
            self.mark_good.setEnabled(count > 0)
        finally:
            self._updating = False

    # ----- requests -------------------------------------------------------------------------

    def _note_entered(self) -> None:
        self._request("note", self.note.text().strip())

    def _request(self, name: str, value: Any) -> None:
        if self._updating or not self.records:
            return
        if self.current.get(name, SEVERAL) == value:
            return  # no change (also the second signal of one Enter)
        if self.multi:
            shown = NONE_TEXT if value is None else value
            if not self.confirm(f"Set {name} = {shown} for {len(self.records)} records?"):
                self.show_records(self.records)
                return
        self.current[name] = value
        self.edit_requested.emit(name, value)

    def _mark(self, bad: bool) -> None:
        if not self.records:
            return
        if self.multi:
            text = "bad" if bad else "good"
            if not self.confirm(f"Mark {len(self.records)} records as {text}?"):
                return
        self.mark_requested.emit(bad)
