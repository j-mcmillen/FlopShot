"""The history table of the play screen (design 10.1, issue #576): the last 10 records, the newest
first, with their values and their result.

A click on a row asks the main window to show that record. The main window keeps only the newest
records in memory (with images and radar data); for an older record it shows the summary and the
shot data.

The table never takes the focus of the keyboard: the letter keys and Esc stay with the main window.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QResizeEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHeaderView,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from flopshot.dataset.shotdata import ESTIMATED, ShotData
from flopshot.output.sendstate import RecordSend, RecordSendState
from flopshot.ui import style
from flopshot.ui.history import (
    HISTORY_LENGTH,
    NOT_SENT_MARK,
    RecordSummary,
    failed_check_text,
    send_detail,
)
from flopshot.ui.shot_entry import EARLIER_TEXT, LIVE_OFF_TEXT, ShotDataEntry
from flopshot.ui.shot_panel import ESTIMATED_COLOUR, pixel_font
from flopshot.ui.top_bar import scaled

COLUMNS = ("Shot", "Time", "Club", "Ball speed", "Launch", "Direct.", "Spin", "Result")
#: The columns of the values, with their keys. A record without values has its result across them.
VALUE_COLUMNS: tuple[tuple[int, str], ...] = (
    (3, "ball_speed_mps"),
    (4, "vla_deg"),
    (5, "hla_deg"),
    (6, "spin_rate_rpm"),
)
FIRST_VALUE, RESULT = 3, 7
#: The texts that give each column its width (the last column gets the rest).
SAMPLES = ("#0000", "00:00:00", "PW", "000.0 mph", "00.0", "00.0 R", "00000 rpm")

#: (small, large): the letters and the height of a row (px) at a window width of 1366 and 1920.
TEXT_PX = (13, 17)
ROW_PX = (21, 26)
HEAD_PX, HEAD_SPACE_PX = (12, 16), 4
#: (small, large): the rows that show when the window has the space.
ROWS_SHOWN = (4, 8)
MIN_ROWS = 2

#: The background of a row (on ``style.PANEL``). The words of the row tell the same.
SHOWN_ROW, FAIL_ROW, MISSED_ROW = "#243a63", "#4a2529", "#473424"
FAIL_TEXT, MISSED_TEXT_COLOUR = "#ff9d97", "#ffb066"
PENDING_TEXT = "analysis..."


@dataclass(frozen=True, slots=True)
class RowResult:
    """The column "Result". ``across``: the record has no values: the text also uses the columns of
    the values."""

    text: str
    across: bool


def _reports(summary: RecordSummary) -> list[str]:
    """The reports, the send state and the mark of a change that waits for the writer."""
    parts = []
    if summary.false_trigger:
        parts.append("FT auto" if summary.false_trigger_auto else "FT")
    if summary.bad_capture:
        parts.append("BAD")
    send = summary.send
    if summary.not_sent:
        parts.append(NOT_SENT_MARK)
    elif send is not None and send.state is RecordSendState.SENT:
        parts.append(send.text.replace("sent", "sent to OpenGolfSim", 1))
    if summary.pending:
        parts.append("*")
    return parts


def row_result(summary: RecordSummary, entry: ShotDataEntry | None) -> RowResult:
    """The words of the column "Result" for a record."""
    data: ShotData | None = None if entry is None else entry.data
    values = data is not None and any(v.has_value for v in data.values)
    parts: list[str] = []
    if summary.kind == "missed":
        parts.append(summary.verdict_text)
    else:
        if summary.verdict != "pass":
            check = failed_check_text(summary.failed[0]) if summary.failed else ""
            parts.append(f"{summary.verdict_text}: {check}" if check else summary.verdict_text)
        if entry is None or data is None:
            parts.append(PENDING_TEXT)
        elif values:
            if summary.verdict == "pass":
                parts.append(data.result or "ok")
        elif data.error in (EARLIER_TEXT, LIVE_OFF_TEXT):  # not a fault of this shot
            parts = parts or [summary.verdict_text]
            parts.append(data.error)
        else:
            parts.append("NO RESULT" + (f": {data.error}" if data.error else ""))
    return RowResult(", ".join(parts + _reports(summary)), not values)


def row_tooltip(summary: RecordSummary, entry: ShotDataEntry | None) -> str:
    """All about the record: the verdict, the failed checks, the values, the reports, the send."""
    tip = f"Record {summary.number}: {summary.verdict_text} {summary.time_text}"
    if summary.failed:
        tip += "\nFailed: " + ", ".join(summary.failed)
    data = None if entry is None else entry.data
    if data is not None:
        tip += f"\n{data.headline}"
        for value in data.values:
            if value.has_value:
                tip += f"\n{value.info.label}: {value.line}"
    if summary.tee_text:
        tip += f"\n{summary.tee_text}"
    if summary.false_trigger_auto:
        tip += "\nFalse trigger: reported by the app (ball still on the tee)"
    if summary.note:
        tip += f"\nNote: {summary.note}"
    if summary.send is not None:
        tip += f"\n{send_detail(summary.send)}"
    if summary.pending:
        tip += "\n*: a change of the labels waits for the writer"
    return tip


class HistoryTable(QTableWidget):
    """The last 10 records, the newest first. ``selected`` gives the record number."""

    selected = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(0, len(COLUMNS), parent)
        self.summaries: list[RecordSummary] = []  # newest first
        self.entries: dict[int, ShotDataEntry] = {}
        self.shown_number: int | None = None
        self.setHorizontalHeaderLabels(COLUMNS)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerItem)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.verticalHeader().hide()
        self.verticalHeader().setMinimumSectionSize(1)
        header = self.horizontalHeader()
        header.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        header.setSectionsClickable(False)
        header.setHighlightSections(False)
        header.setMinimumSectionSize(10)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        self.cellClicked.connect(self._on_click)
        self._font_px = self._head_px = 0
        self._set_sizes()

    # ---- the records (the main window calls these)

    def add(self, summary: RecordSummary, entry: ShotDataEntry | None = None) -> None:
        self.summaries = [s for s in self.summaries if s.number != summary.number]
        self.summaries.insert(0, summary)
        del self.summaries[HISTORY_LENGTH:]
        if entry is not None:
            self.entries[summary.number] = entry
        numbers = {s.number for s in self.summaries}
        self.entries = {n: e for n, e in self.entries.items() if n in numbers}
        self._rebuild()
        self.scrollToTop()

    def set_entry(self, number: int, entry: ShotDataEntry) -> None:
        """The shot data of a record, or the reason why it has none."""
        if self.summary(number) is not None:
            self.entries[number] = entry
            self._rebuild()

    def update_labels(self, number: int, labels: Any, pending: bool) -> RecordSummary | None:
        summary = self.summary(number)
        return None if summary is None else self._replace(summary.with_labels(labels, pending))

    def set_send(self, number: int, send: RecordSend) -> RecordSummary | None:
        """The send state of a record (issue #425). Returns the new summary, or None when the
        record is not in the history or its state did not change."""
        summary = self.summary(number)
        if summary is None or summary.send == send:
            return None
        return self._replace(replace(summary, send=send))

    def set_pending(self, number: int, pending: bool) -> RecordSummary | None:
        summary = self.summary(number)
        return None if summary is None else self._replace(replace(summary, pending=pending))

    def _replace(self, summary: RecordSummary) -> RecordSummary:
        index = next(i for i, s in enumerate(self.summaries) if s.number == summary.number)
        self.summaries[index] = summary
        self._rebuild()
        return summary

    def summary(self, number: int) -> RecordSummary | None:
        return next((s for s in self.summaries if s.number == number), None)

    def set_shown(self, number: int | None) -> None:
        """The record that the window shows: its row has another background and bold letters."""
        if number != self.shown_number:
            self.shown_number = number
            self._rebuild()

    def clear_records(self) -> None:
        self.summaries = []
        self.entries = {}
        self.shown_number = None
        self._rebuild()

    # ---- for tests

    def row_texts(self) -> list[tuple[str, ...]]:
        """The texts of each row. A text across the columns of the values is the last one."""
        return [
            tuple(item.text() for c in range(len(COLUMNS)) if (item := self.item(r, c)) is not None)
            for r in range(len(self.summaries))
        ]

    def results(self) -> list[str]:
        return [row[-1] for row in self.row_texts()]

    def click(self, index: int) -> None:
        """A click on a row (0 = newest)."""
        self._on_click(index, 0)

    def rows_visible(self) -> int:
        """The complete rows that fit without the scroll bar."""
        return self.viewport().height() // max(self._row_height(), 1)

    # ---- the rows

    def _on_click(self, row: int, _column: int) -> None:
        if 0 <= row < len(self.summaries):
            self.selected.emit(self.summaries[row].number)

    def _rebuild(self) -> None:
        self.clearSpans()
        self.clearContents()
        if not self.summaries:
            self.setRowCount(1)
            self._put(0, 0, "No records yet", colour="#a4a9b2")
            self.setSpan(0, 0, 1, len(COLUMNS))
            self.setRowHeight(0, self._row_height())
            return
        self.setRowCount(len(self.summaries))
        for row, summary in enumerate(self.summaries):
            self._fill(row, summary, self.entries.get(summary.number))
            self.setRowHeight(row, self._row_height())

    def _fill(self, row: int, summary: RecordSummary, entry: ShotDataEntry | None) -> None:
        result = row_result(summary, entry)
        tip = row_tooltip(summary, entry)
        shown = summary.number == self.shown_number
        colour, background = style.TEXT, ""
        if summary.kind == "missed":
            colour, background = MISSED_TEXT_COLOUR, MISSED_ROW
        elif summary.verdict != "pass" or "NO RESULT" in result.text:
            colour, background = FAIL_TEXT, FAIL_ROW
        elif summary.not_sent:
            colour = style.WARNING
        background = SHOWN_ROW if shown else background
        for column, text in enumerate(
            (f"#{summary.number:04d}", summary.time_text or "-", summary.club or "-")
        ):
            self._put(row, column, text, tip=tip, background=background, bold=shown)
        if result.across:
            self._put(
                row,
                FIRST_VALUE,
                result.text,
                tip=tip,
                background=background,
                colour=colour,
                bold=shown,
            )
            self.setSpan(row, FIRST_VALUE, 1, len(COLUMNS) - FIRST_VALUE)
            return
        assert entry is not None and entry.data is not None
        for column, key in VALUE_COLUMNS:
            value = entry.data.value(key)
            estimated = value.status == ESTIMATED
            unit = f" {value.unit}" if value.unit in ("mph", "rpm") else ""
            self._put(
                row,
                column,
                value.text + unit,
                tip=tip,
                background=background,
                colour=ESTIMATED_COLOUR if estimated else style.TEXT,
                bold=shown,
                italic=estimated,
            )
        self._put(
            row, RESULT, result.text, tip=tip, background=background, colour=colour, bold=shown
        )

    def _put(
        self,
        row: int,
        column: int,
        text: str,
        *,
        tip: str = "",
        background: str = "",
        colour: str = style.TEXT,
        bold: bool = False,
        italic: bool = False,
    ) -> None:
        item = QTableWidgetItem(text)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        item.setToolTip(tip)
        item.setForeground(QBrush(QColor(colour)))
        if background:
            item.setBackground(QBrush(QColor(background)))
        font = QFont(self.font())
        font.setBold(bold)
        font.setItalic(italic)
        item.setFont(font)
        self.setItem(row, column, item)

    # ---- the sizes

    def _scaled(self, sizes: tuple[int, int]) -> int:
        return scaled(sizes, self.window().width())

    def _row_height(self) -> int:
        return max(self._scaled(ROW_PX), self.fontMetrics().height() + 2)

    def height_of(self, rows: int) -> int:
        return self._head_height() + rows * self._row_height()

    def _head_height(self) -> int:
        """The table sets this height itself: the size hint of the header is for its old font."""
        font = pixel_font(self, self._head_px, bold=True)
        return QFontMetrics(font).height() + HEAD_SPACE_PX

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        """It depends neither on the records nor on the width of the window."""
        fonts = (pixel_font(self, TEXT_PX[0]), pixel_font(self, HEAD_PX[0], bold=True))
        text, head = (QFontMetrics(font).height() for font in fonts)
        rows = MIN_ROWS * max(ROW_PX[0], text + 2)
        return QSize(360, head + HEAD_SPACE_PX + rows)

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        """The rows of the design: 4 at 768 px high, 8 at 1080 px high."""
        return QSize(640, self.height_of(self._scaled(ROWS_SHOWN)))

    def whole_rows(self, height: int) -> int:
        """``height`` without the part of a row that is not complete."""
        base = self.height_of(0)
        return base + max(height - base, 0) // self._row_height() * self._row_height()

    def largest_height(self) -> int:
        """The height with all the records."""
        return self.height_of(HISTORY_LENGTH)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        self._set_sizes()

    def _set_sizes(self) -> None:
        px = self._scaled(TEXT_PX)
        if px != self._font_px:
            self._font_px = px
            font = QFont(self.font())
            font.setPixelSize(px)
            self.setFont(font)
            # The style sheet of the header gives its letters: without a size here it takes the
            # letters of the app.
            self._head_px = self._scaled(HEAD_PX)
            self.horizontalHeader().setFixedHeight(self._head_height())
            self.setStyleSheet(
                f"QTableWidget {{ background-color: {style.PANEL}; }}"
                f"QHeaderView::section {{ background-color: {style.PANEL}; color: #a4a9b2; "
                f"font-size: {self._head_px}px; font-weight: bold; border: none; "
                "padding: 1px 2px; }"
            )
            self._rebuild()
        bold = QFont(self.font())
        bold.setBold(True)
        fm = QFontMetrics(bold)
        head_fm = QFontMetrics(pixel_font(self, self._head_px, bold=True))
        left = self.viewport().width()
        for column, sample in enumerate(SAMPLES):
            width = max(fm.horizontalAdvance(sample), head_fm.horizontalAdvance(COLUMNS[column]))
            self.setColumnWidth(column, width + 12)
            left -= width + 12
        self.setColumnWidth(RESULT, max(left, 40))
