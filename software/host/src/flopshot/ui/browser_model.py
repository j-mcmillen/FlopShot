"""The records table of the shot browser: texts, colours and sorting of ``RecordSummary`` rows.

The rows are ``flopshot.dataset.index.RecordSummary`` objects (contract of milestone 6). The
model sorts itself (``sort``): a Python sort of the whole list is fast for 25 000 rows, and the
selection stays on the same records (persistent indexes).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QPersistentModelIndex, Qt
from PySide6.QtGui import QBrush, QColor, QPainter
from PySide6.QtWidgets import QStyle, QStyledItemDelegate, QStyleOptionViewItem

from flopshot.dataset.reference_entry import reading_text
from flopshot.dataset.reference_index import reference_of
from flopshot.storage.reference import NO_READING, NONE, VALUES
from flopshot.ui import style
from flopshot.ui.history import failed_check_text

RecordKey = tuple[str, int, str]
Index = QModelIndex | QPersistentModelIndex

#: (header, tooltip) of each column.
COLUMNS: tuple[tuple[str, str], ...] = (
    ("Session", "The session name"),
    ("#", "The record number in the session"),
    ("Time", "The date and time of the record (local time)"),
    ("Verdict", "PASS, FAIL or MISSED (missed-shot record)"),
    ("Trigger", "The trigger source"),
    ("Club", "The club label"),
    ("Ball", "The ball type label"),
    ("Player", "The player label"),
    (
        "Reference",
        "The reference data of the second launch monitor: values, no reading, or file error",
    ),
    ("Reports", "False trigger, bad capture"),
    ("Failed checks", "The checks that failed"),
    ("Note", "The note of the record"),
)
COL_SESSION, COL_NUMBER, COL_TIME, COL_VERDICT = 0, 1, 2, 3
COL_TRIGGER, COL_CLUB, COL_BALL, COL_PLAYER = 4, 5, 6, 7
COL_REFERENCE, COL_REPORTS, COL_FAILED, COL_NOTE = 8, 9, 10, 11


def record_key(record: Any) -> RecordKey:
    """The identity of a record in the browser: (session folder, number, kind)."""
    return (str(record.session_folder), int(record.number), str(record.kind))


def local_datetime(utc_text: str | None) -> datetime | None:
    if not utc_text:
        return None
    try:
        return datetime.fromisoformat(utc_text).astimezone()
    except ValueError:
        return None


def local_text(utc_text: str | None, fmt: str = "%Y-%m-%d %H:%M:%S") -> str:
    """The local time of an ISO 8601 UTC time in ``fmt``, or ``""``."""
    moment = local_datetime(utc_text)
    return "" if moment is None else moment.strftime(fmt)


def verdict_text(record: Any) -> str:
    if record.kind == "missed":
        return "MISSED"
    return (record.verdict or "-").upper()


def verdict_colour(record: Any) -> str:
    if record.kind == "missed":
        return style.MISSED
    return {"pass": style.PASS, "fail": style.FAIL}.get(record.verdict or "", style.NEUTRAL)


def reports_text(record: Any) -> str:
    parts = []
    if record.false_trigger:
        parts.append("false trigger")
    if record.bad_capture:
        parts.append("bad capture")
    return ", ".join(parts)


def failed_text(record: Any) -> str:
    return ", ".join(failed_check_text(name) for name in record.failed_checks)


#: The texts of the column "Reference" for each reading of the reference data.
REFERENCE_TEXTS = {VALUES: "values", NO_READING: "no reading", NONE: ""}


def reference_text(record: Any) -> str:
    """``values``, ``no reading``, ``file error`` (reference.json cannot be read), or empty."""
    found = reference_of(record)
    return "file error" if found.error is not None else REFERENCE_TEXTS[found.reading]


def reference_tip(record: Any) -> str | None:
    """The values as the device showed them, and the problems of the file."""
    found = reference_of(record)
    lines = [reading_text(found.state)] if found.has_data else []
    return "\n".join([*lines, *found.notes]) or None


#: The mark of a synthetic session (shot record format, section 6.1) in the browser.
SYNTHETIC_MARK = "[synthetic]"


def is_synthetic(item: Any) -> bool:
    """A session or a record of a synthetic session. Old data and fakes without the field:
    real."""
    return getattr(item, "synthetic", False) is True


def session_title(session: Any) -> str:
    """The name of a session, with the mark of a synthetic session (statistics columns)."""
    name = str(session.name)
    return f"{name} {SYNTHETIC_MARK}" if is_synthetic(session) else name


def session_name_text(record: Any) -> str:
    """The session name of a record, with the mark of a synthetic session."""
    name = str(record.session_name)
    return f"{name} {SYNTHETIC_MARK}" if is_synthetic(record) else name


def cell_text(record: Any, column: int) -> str:
    if column == COL_SESSION:
        return session_name_text(record)
    if column == COL_NUMBER:
        return f"{record.number:04d}"
    if column == COL_TIME:
        return local_text(record.created_utc, "%Y-%m-%d %H:%M:%S")
    if column == COL_VERDICT:
        return verdict_text(record)
    if column == COL_TRIGGER:
        return record.trigger or "-"
    if column == COL_CLUB:
        return record.club or "-"
    if column == COL_BALL:
        return record.ball or "-"
    if column == COL_PLAYER:
        return record.player or "-"
    if column == COL_REPORTS:
        return reports_text(record)
    if column == COL_FAILED:
        return failed_text(record)
    if column == COL_REFERENCE:
        return reference_text(record)
    if column == COL_NOTE:
        return record.note or ""
    return ""


def sort_key(column: int) -> Callable[[Any], Any]:
    """The sort key of a column. The session and the number break a tie."""

    def tie(record: Any) -> tuple[str, str, int]:
        return (str(record.session_start_utc or ""), str(record.session_folder), record.number)

    if column == COL_NUMBER:
        return lambda r: (r.number, tie(r))
    if column == COL_TIME:
        return lambda r: (str(r.created_utc or ""), tie(r))
    if column == COL_SESSION:
        return tie
    return lambda r: (cell_text(r, column).lower(), tie(r))


class RecordsModel(QAbstractTableModel):
    """The rows of the records table."""

    def __init__(self, parent: Any = None) -> None:
        super().__init__(parent)
        self.records: list[Any] = []
        self.sort_column = COL_TIME
        self.sort_order = Qt.SortOrder.AscendingOrder

    # ----- Qt model ---------------------------------------------------------------------------

    def rowCount(self, parent: Index = QModelIndex()) -> int:  # noqa: B008, N802 (Qt name)
        return 0 if parent.isValid() else len(self.records)

    def columnCount(self, parent: Index = QModelIndex()) -> int:  # noqa: B008, N802 (Qt name)
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(  # noqa: N802 (Qt name)
        self, section: int, orientation: Qt.Orientation, role: int = Qt.ItemDataRole.DisplayRole
    ) -> Any:
        if orientation != Qt.Orientation.Horizontal or not 0 <= section < len(COLUMNS):
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return COLUMNS[section][0]
        if role == Qt.ItemDataRole.ToolTipRole:
            return COLUMNS[section][1]
        return None

    def data(self, index: Index, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not 0 <= index.row() < len(self.records):
            return None
        record = self.records[index.row()]
        column = index.column()
        if role == Qt.ItemDataRole.DisplayRole:
            return cell_text(record, column)
        if role == Qt.ItemDataRole.ToolTipRole:
            if column == COL_TIME:
                return local_text(record.created_utc)
            if column == COL_SESSION:
                return str(record.session_folder)
            if column == COL_REFERENCE:
                return reference_tip(record)
            return cell_text(record, column) or None
        if column == COL_VERDICT:
            if role == Qt.ItemDataRole.BackgroundRole:
                return QBrush(QColor(verdict_colour(record)))
            if role == Qt.ItemDataRole.ForegroundRole:
                return QBrush(QColor("#ffffff"))
            if role == Qt.ItemDataRole.TextAlignmentRole:
                return Qt.AlignmentFlag.AlignCenter
        if (
            column == COL_REPORTS
            and role == Qt.ItemDataRole.ForegroundRole
            and (record.false_trigger or record.bad_capture)
        ):
            return QBrush(QColor(style.WARNING))
        if role == Qt.ItemDataRole.UserRole:
            return record_key(record)
        return None

    def sort(self, column: int, order: Qt.SortOrder = Qt.SortOrder.AscendingOrder) -> None:
        self.sort_column, self.sort_order = column, order
        if not self.records:
            return
        self.layoutAboutToBeChanged.emit()
        old_rows = {id(r): row for row, r in enumerate(self.records)}
        self._sort_list()
        new_rows = {old_rows[id(r)]: row for row, r in enumerate(self.records)}
        old = self.persistentIndexList()
        new = [self.index(new_rows.get(i.row(), i.row()), i.column()) for i in old]
        self.changePersistentIndexList(old, new)
        self.layoutChanged.emit()

    def _sort_list(self) -> None:
        reverse = self.sort_order == Qt.SortOrder.DescendingOrder
        self.records.sort(key=sort_key(self.sort_column), reverse=reverse)

    # ----- browser ----------------------------------------------------------------------------

    def set_records(self, records: Sequence[Any]) -> None:
        """New rows, in the current sort order."""
        self.beginResetModel()
        self.records = list(records)
        self._sort_list()
        self.endResetModel()

    def record_at(self, row: int) -> Any | None:
        return self.records[row] if 0 <= row < len(self.records) else None

    def row_of(self, key: RecordKey) -> int | None:
        for row, record in enumerate(self.records):
            if record_key(record) == key:
                return row
        return None

    def rows_of(self, keys: set[RecordKey]) -> list[int]:
        return [row for row, record in enumerate(self.records) if record_key(record) in keys]


class VerdictDelegate(QStyledItemDelegate):
    """The verdict cell keeps its colour also when its row is selected."""

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: Index) -> None:
        plain = QStyleOptionViewItem(option)
        plain.state &= ~QStyle.StateFlag.State_Selected
        super().paint(painter, plain, index)


def session_text(session: Any, own_folder: Path | None) -> str:
    """The text of a session in the sessions list: name, local start, records, marker."""
    start = local_text(session.start_utc, "%Y-%m-%d %H:%M")
    marker = ""
    if own_folder is not None and Path(session.folder) == Path(own_folder):
        marker = "   [recording]"
    elif session.is_running:
        marker = "   [in use]"
    if is_synthetic(session):
        marker += f"   {SYNTHETIC_MARK}"
    return f"{session.name}   {start}   {session.records} records{marker}"
