"""The filter panel of the shot browser (owner decisions of milestone 6).

The panel gives the fields of ``flopshot.dataset.index.Filter`` (contract): AND between the
fields, OR inside a set. An empty set or "any" is no condition. The window adds ``sessions``
(the selected sessions). ``describe_filter`` gives the text for the export window.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any

from PySide6.QtCore import QDate, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from flopshot.dataset.reference_index import reference_of
from flopshot.storage.reference import SOURCES
from flopshot.ui.history import failed_check_text

VERDICTS: tuple[tuple[str, str], ...] = (("pass", "Pass"), ("fail", "Fail"), ("missed", "Missed"))
#: The choices of a report filter: (text, value of the Filter field).
REPORT_CHOICES: tuple[tuple[str, bool | None], ...] = (("Any", None), ("Yes", True), ("No", False))
LIST_HEIGHT = 74
#: The text of the records without a value (club, ball or player not known).
NONE_TEXT = "(none)"


def value_text(value: Any) -> str:
    return NONE_TEXT if value is None else str(value)


def _order(value: Any) -> tuple[int, str]:
    return (0, "") if value is None else (1, str(value).lower())


class CheckList(QListWidget):
    """A short list of values with check boxes (several values: OR). The value None is the
    entry "(none)": the records without a value."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMaximumHeight(LIST_HEIGHT)
        self.itemChanged.connect(lambda _item: self.changed.emit())

    def set_values(self, values: Iterable[str | None], text_of: Any = value_text) -> None:
        """Show these values. A checked value stays (also if no record has it now)."""
        checked = self.checked()
        self.blockSignals(True)
        self.clear()
        self._values: list[str | None] = sorted(set(values) | checked, key=_order)
        for value in self._values:
            text = NONE_TEXT if value is None else text_of(value)
            item = QListWidgetItem(text)
            item.setToolTip(text)
            item.setData(Qt.ItemDataRole.UserRole, value)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            state = Qt.CheckState.Checked if value in checked else Qt.CheckState.Unchecked
            item.setCheckState(state)
            self.addItem(item)
        self.blockSignals(False)

    def _value(self, row: int) -> str | None:
        values = getattr(self, "_values", [])
        return values[row] if row < len(values) else None

    def checked(self) -> set[str | None]:
        out: set[str | None] = set()
        for row in range(self.count()):
            if self.item(row).checkState() == Qt.CheckState.Checked:
                out.add(self._value(row))
        return out

    def set_checked(self, values: Iterable[str | None]) -> None:
        wanted = set(values)
        self.blockSignals(True)
        for row in range(self.count()):
            on = self._value(row) in wanted
            state = Qt.CheckState.Checked if on else Qt.CheckState.Unchecked
            self.item(row).setCheckState(state)
        self.blockSignals(False)
        self.changed.emit()

    def values(self) -> list[str | None]:
        return [self._value(row) for row in range(self.count())]


class FilterPanel(QWidget):
    """The filters. ``changed`` after each change of the user."""

    changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._building = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.form = form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        verdicts = QHBoxLayout()
        self.verdict_boxes: dict[str, QCheckBox] = {}
        for value, text in VERDICTS:
            box = QCheckBox(text)
            box.toggled.connect(self._emit)
            self.verdict_boxes[value] = box
            verdicts.addWidget(box)
        verdicts.addStretch(1)
        form.addRow("Verdict", verdicts)
        self._add_date_and_note_rows(form)  # short rows first: visible without a scroll
        self.clubs = CheckList()
        self.balls = CheckList()
        self.players = CheckList()
        self.failed = CheckList()
        for widget in (self.clubs, self.balls, self.players, self.failed):
            widget.changed.connect(self._emit)
        form.addRow("Club", self.clubs)
        form.addRow("Ball", self.balls)
        form.addRow("Player", self.players)
        self.false_trigger = QComboBox()
        self.bad_capture = QComboBox()
        for combo in (self.false_trigger, self.bad_capture):
            for text, value in REPORT_CHOICES:
                combo.addItem(text, value)
            combo.currentIndexChanged.connect(self._emit)
        form.addRow("False trigger", self.false_trigger)
        form.addRow("Bad capture", self.bad_capture)
        form.addRow("Failed check", self.failed)
        self._add_reference_rows(form)
        layout.addLayout(form)
        layout.addStretch(1)
        # The count and the clear button: the window shows them below the (scrolled) panel.
        self.footer = QWidget()
        bottom = QHBoxLayout(self.footer)
        bottom.setContentsMargins(0, 0, 0, 0)
        self.count_label = QLabel("")
        self.clear_button = QPushButton("Clear filters")
        self.clear_button.clicked.connect(self.clear)
        bottom.addWidget(self.count_label, 1)
        bottom.addWidget(self.clear_button)

    def _add_reference_rows(self, form: QFormLayout) -> None:
        """The reference data of a second launch monitor (issue #144)."""
        self.has_reference = QComboBox()
        self.has_reference.setToolTip('Yes: values, or the mark "no reading"')
        self.no_reading = QComboBox()
        self.no_reading.setToolTip("Yes: the device did not read the shot")
        for combo in (self.has_reference, self.no_reading):
            for text, value in REPORT_CHOICES:
                combo.addItem(text, value)
            combo.currentIndexChanged.connect(self._emit)
        self.reference_sources = CheckList()
        self.reference_sources.set_values(SOURCES)
        self.reference_sources.changed.connect(self._emit)
        form.addRow("Reference", self.has_reference)
        form.addRow("No reading", self.no_reading)
        form.addRow("Ref. source", self.reference_sources)

    def _add_date_and_note_rows(self, form: QFormLayout) -> None:
        today = QDate.currentDate()
        self.from_box, self.date_from = QCheckBox("From"), QDateEdit(today)
        self.to_box, self.date_to = QCheckBox("To"), QDateEdit(today)
        for box, edit in ((self.from_box, self.date_from), (self.to_box, self.date_to)):
            edit.setCalendarPopup(True)
            edit.setDisplayFormat("yyyy-MM-dd")
            edit.setEnabled(False)
            box.toggled.connect(edit.setEnabled)
            box.toggled.connect(self._emit)
            edit.dateChanged.connect(self._emit)
        for box, edit in ((self.from_box, self.date_from), (self.to_box, self.date_to)):
            row = QHBoxLayout()
            row.addWidget(box)
            row.addWidget(edit, 1)
            form.addRow("Date" if box is self.from_box else "", row)
        self.text = QLineEdit()
        self.text.setPlaceholderText("Text in the note")
        self.text.setClearButtonEnabled(True)
        self.text.textChanged.connect(self._emit)
        form.addRow("Note", self.text)

    def _emit(self, *_args: Any) -> None:
        if not self._building:
            self.changed.emit()

    def set_values(self, records: Iterable[Any]) -> None:
        """The values of the lists, from the loaded records."""
        records = list(records)
        self._building = True
        try:
            self.clubs.set_values({r.club or None for r in records})
            self.balls.set_values({r.ball or None for r in records})
            self.players.set_values({r.player or None for r in records})
            names = {name for r in records for name in r.failed_checks}
            self.failed.set_values(names, lambda n: f"{n} ({failed_check_text(n)})")
            found = {source for r in records if (source := reference_of(r).source) is not None}
            self.reference_sources.set_values({*SOURCES, *found})
        finally:
            self._building = False

    def clear(self) -> None:
        """All filters off (the sessions stay selected)."""
        self._building = True
        try:
            for box in self.verdict_boxes.values():
                box.setChecked(False)
            for widget in (
                self.clubs,
                self.balls,
                self.players,
                self.failed,
                self.reference_sources,
            ):
                widget.set_checked(())
            for combo in (
                self.false_trigger,
                self.bad_capture,
                self.has_reference,
                self.no_reading,
            ):
                combo.setCurrentIndex(0)
            self.from_box.setChecked(False)
            self.to_box.setChecked(False)
            self.text.clear()
        finally:
            self._building = False
        self.changed.emit()

    def set_count(self, shown: int, total: int) -> None:
        self.count_label.setText(f"{shown} of {total} records")

    def filter_fields(self) -> dict[str, Any]:
        """The active fields of the Filter (contract names); no entry for "any"."""
        fields: dict[str, Any] = {}
        verdicts = {value for value, box in self.verdict_boxes.items() if box.isChecked()}
        if verdicts:
            fields["verdicts"] = verdicts
        for name, widget in (
            ("clubs", self.clubs),
            ("balls", self.balls),
            ("players", self.players),
            ("failed_check", self.failed),
            ("reference_sources", self.reference_sources),
        ):
            values = widget.checked()
            if values:
                fields[name] = values
        reports = (
            ("false_trigger", self.false_trigger),
            ("bad_capture", self.bad_capture),
            ("has_reference", self.has_reference),
            ("no_reading", self.no_reading),
        )
        for name, combo in reports:
            value = combo.currentData()
            if value is not None:
                fields[name] = bool(value)
        if self.from_box.isChecked():
            fields["date_from"] = _to_date(self.date_from.date())
        if self.to_box.isChecked():
            fields["date_to"] = _to_date(self.date_to.date())
        text = self.text.text().strip()
        if text:
            fields["text"] = text
        return fields


def _to_date(value: QDate) -> date:
    return date(value.year(), value.month(), value.day())


def _set_text(values: Iterable[Any]) -> str:
    return ", ".join(value_text(v) for v in sorted(values, key=_order))


def describe_filter(fields: Mapping[str, Any], session_names: Iterable[str]) -> str:
    """A text that a person can read: the sessions and each active filter."""
    names = list(session_names)
    parts = [f"Sessions ({len(names)}): {', '.join(names) if names else 'none'}"]
    labels = (
        ("verdicts", "verdict"),
        ("clubs", "club"),
        ("balls", "ball"),
        ("players", "player"),
        ("failed_check", "failed check"),
        ("reference_sources", "reference source"),
    )
    for name, label in labels:
        if fields.get(name):
            parts.append(f"{label}: {_set_text(fields[name])}")
    for name, label in (
        ("false_trigger", "false trigger"),
        ("bad_capture", "bad capture"),
        ("has_reference", "reference data"),
        ("no_reading", "no reading"),
    ):
        if fields.get(name) is not None:
            parts.append(f"{label}: {'yes' if fields[name] else 'no'}")
    if fields.get("date_from") is not None:
        parts.append(f"from {fields['date_from'].isoformat()}")
    if fields.get("date_to") is not None:
        parts.append(f"to {fields['date_to'].isoformat()}")
    if fields.get("text"):
        parts.append(f"note contains '{fields['text']}'")
    if len(parts) == 1:
        parts.append("no other filter")
    return "; ".join(parts)
