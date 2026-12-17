"""The label editor of the shot browser (owner decisions of milestone 6).

One record selected: club, ball, player, note and the two reports, and Undo. Each change of
the user is one ``LabelEdit`` (one change in the history of labels.json): a choice in a list,
Enter in a text field, the "Save note" button or a click on a report box. Several records
selected: club, ball and player for all of them (after a question), and "Mark bad" / "Mark
good" (``reports.bad_capture``). Nothing is ever deleted.

The panel only emits requests. The window does the edits in a worker thread and shows the
result.

The window shows the records again after each refresh (a new record of the running session,
a label change). For the same selected records the panel never changes a field that the user
edits: a field with the keyboard focus, a text that the user changed and did not send, or a
value that waits for the change (until the records show it, or ``reset_fields``).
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
#: The fields of the panel (the names of ``LabelEdit``).
FIELDS = ("club", "ball", "player", "note", "reports.false_trigger", "reports.bad_capture")


def record_identity(record: Any) -> tuple[str, int, str]:
    return (str(record.session_folder), int(record.number), str(record.kind))


def value_of(text: str) -> str | None:
    text = text.strip()
    return None if text in ("", NONE_TEXT) else text


def common_value(records: Sequence[Any], name: str) -> Any:
    """The value of a field if all records have it, else ``SEVERAL``."""
    values = {getattr(r, name) for r in records}
    return values.pop() if len(values) == 1 else SEVERAL


#: ``ask(text, answer)``: show a yes/no question; call ``answer(yes)`` later (not modal).
Ask = Callable[[str, Callable[[bool], None]], None]


class EditPanel(QGroupBox):
    """Requests: ``edit_requested(field, value, records)``, ``undo_requested(records)``,
    ``mark_requested(bad, records)``; ``records`` are the selected records when the user
    asked. ``ask`` asks before a change of several records; the window shows a question
    that is not modal, so the Stop button of the main window stays usable (tests replace
    it)."""

    edit_requested = Signal(str, object, object)
    undo_requested = Signal(object)
    mark_requested = Signal(bool, object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("Labels", parent)
        self.records: list[Any] = []
        self.current: dict[str, Any] = {}
        # The values that the user asked for and that the records do not show yet.
        self.requested: dict[str, Any] = {}
        self.ask: Ask = lambda _text, answer: answer(True)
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
        self.undo_button.clicked.connect(lambda: self.undo_requested.emit(list(self.records)))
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

    def _ball_items(self, text: str) -> None:
        """The list of the ball types, plus ``text`` if it is not a known ball type (for
        example a ball type of a later app): the panel shows the stored value as it is."""
        items = [NONE_TEXT, *BALL_TYPES]
        if text not in items:
            items.append(text)
        if [self.ball.itemText(i) for i in range(self.ball.count())] != items:
            self.ball.clear()
            self.ball.addItems(items)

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
        """The choices of the club and player lists (the text field takes other values).
        The text in the field, its cursor and its "changed by the user" flag stay."""
        self._updating = True
        try:
            for combo, values in ((self.club, clubs), (self.player, players)):
                items = [NONE_TEXT, *dict.fromkeys(v for v in values if v)]
                if items == [combo.itemText(i) for i in range(combo.count())]:
                    continue
                line = combo.lineEdit()
                assert line is not None
                text, cursor, modified = line.text(), line.cursorPosition(), line.isModified()
                combo.blockSignals(True)
                combo.clear()
                combo.addItems(items)
                combo.setEditText(text)
                combo.blockSignals(False)
                line.setCursorPosition(cursor)
                line.setModified(modified)
        finally:
            self._updating = False

    # ----- state ----------------------------------------------------------------------------

    @property
    def multi(self) -> bool:
        return len(self.records) > 1

    def show_records(self, records: Sequence[Any]) -> None:
        """The selected records: none, one or several. For the same records as before (a
        refresh), only the fields that the user does not edit change (``update_values``)."""
        same = [record_identity(r) for r in records] == [record_identity(r) for r in self.records]
        if same and self.records:
            self.records = list(records)
            self.update_values()
            return
        self.records = list(records)
        self.requested = {}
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
            for name in FIELDS:
                self._show_field(name)
            single = count == 1
            for combo in (self.club, self.ball, self.player):
                combo.setEnabled(count > 0)
            for widget in (self.note, self.save_note, self.false_trigger, self.bad_capture):
                widget.setEnabled(single)
            self.undo_button.setEnabled(single and bool(getattr(self.records[0], "can_undo", True)))
            self.mark_bad.setEnabled(count > 0)
            self.mark_good.setEnabled(count > 0)
        finally:
            self._updating = False

    # ----- values of the fields ---------------------------------------------------------------

    def stored_value(self, name: str) -> Any:
        """The value of a field in the selected records (``SEVERAL`` if they differ)."""
        if not self.records:
            return SEVERAL
        if name == "note":
            return (self.records[0].note or "") if len(self.records) == 1 else SEVERAL
        if name.startswith("reports."):
            if len(self.records) != 1:
                return SEVERAL
            return bool(getattr(self.records[0], name.removeprefix("reports.")))
        return common_value(self.records, name)

    def _editor_of(self, name: str) -> QWidget:
        return {
            "club": self.club,
            "ball": self.ball,
            "player": self.player,
            "note": self.note,
            "reports.false_trigger": self.false_trigger,
            "reports.bad_capture": self.bad_capture,
        }[name]

    def is_busy(self, name: str) -> bool:
        """The user edits the field: it waits for a requested value, it has the keyboard
        focus, its text was changed and not sent, or its list is open."""
        if name in self.requested:
            return True
        widget = self._editor_of(name)
        if isinstance(widget, QComboBox):
            line = widget.lineEdit()
            if widget.view().isVisible():
                return True
            if line is not None and (line.hasFocus() or line.isModified()):
                return True
            return widget.hasFocus() and widget.isEditable()
        if isinstance(widget, QLineEdit):
            return widget.hasFocus() or widget.isModified()
        return False

    def _show_field(self, name: str) -> None:
        """Show the stored value of a field (``_updating`` must be set)."""
        value = self.stored_value(name)
        self.current[name] = value
        widget = self._editor_of(name)
        if isinstance(widget, QComboBox):
            if value is SEVERAL:
                widget.setCurrentIndex(-1)
                if widget.isEditable():
                    widget.setEditText("")
            else:
                text = NONE_TEXT if value is None else str(value)
                if widget is self.ball:
                    self._ball_items(text)
                widget.setCurrentText(text)
            line = widget.lineEdit()
            if line is not None:
                line.setModified(False)
        elif isinstance(widget, QLineEdit):
            widget.setText("" if value is SEVERAL else str(value))
            widget.setModified(False)
        elif isinstance(widget, QCheckBox):
            widget.setChecked(value is True)

    def update_values(self) -> None:
        """A refresh of the same records: show the stored values, except in the fields that
        the user edits (``is_busy``). A requested value that the records show now is done."""
        self._updating = True
        try:
            for name in FIELDS:
                if name in self.requested and self.stored_value(name) == self.requested[name]:
                    del self.requested[name]  # the change is in the records now
                if self.is_busy(name):
                    stored = self.stored_value(name)
                    if name not in self.requested:
                        self.current[name] = stored  # "no change" compares with the records
                    continue
                self._show_field(name)
            single = len(self.records) == 1
            can_undo = single and bool(getattr(self.records[0], "can_undo", True))
            self.undo_button.setEnabled(can_undo)
        finally:
            self._updating = False

    def reset_fields(self, names: Iterable[str]) -> None:
        """Show the stored values of these fields also if the user edits them (the change was
        refused or not done)."""
        self._updating = True
        try:
            for name in names:
                self.requested.pop(name, None)
                self._show_field(name)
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
        records = list(self.records)
        keys = [record_identity(r) for r in records]
        self.current[name] = value
        self.requested[name] = value
        widget = self._editor_of(name)
        line = widget.lineEdit() if isinstance(widget, QComboBox) else widget
        if isinstance(line, QLineEdit):
            line.setModified(False)  # sent: ``requested`` keeps the field until it is done

        def answer(yes: bool) -> None:
            same = keys == [record_identity(r) for r in self.records]
            if not yes:
                if same:
                    self.reset_fields([name])
                return
            self.edit_requested.emit(name, value, records)

        if len(records) > 1:
            shown = NONE_TEXT if value is None else value
            self.ask(f"Set {name} = {shown} for {len(records)} records?", answer)
        else:
            answer(True)

    def _mark(self, bad: bool) -> None:
        if not self.records:
            return
        records = list(self.records)
        if len(records) > 1:
            text = "bad" if bad else "good"
            self.ask(
                f"Mark {len(records)} records as {text}?",
                lambda yes: self.mark_requested.emit(bad, records) if yes else None,
            )
            return
        self.mark_requested.emit(bad, records)
