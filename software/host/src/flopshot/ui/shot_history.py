"""The history table of the play screen (design 10.1, issue #576): the last 10 records, the newest
first, with their values and their result.

A click on a row asks the main window to show that record. The main window keeps only the newest
records in memory (with images and radar data); for an older record it shows the summary and the
shot data.

A trigger that the closed ball gate blocked also gets a row (issue #588), with its time and "no
record: <reason>". It is not a record: it has no number, and a click on it selects nothing. When the
user pushes M for it, the missed-shot record replaces the row: one hit has one row. ``row_of_press``
has the rule for which row, and ``BlockedRow.joined`` the rule for two events of one hit. The window
tells each open ball gate (``set_gate``): a push after it is for a different hit.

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
    PRESS_SLACK_S,
    BlockedRow,
    RecordSummary,
    failed_check_text,
    row_of_press,
    send_detail,
)
from flopshot.ui.shot_entry import EARLIER_TEXT, LIVE_OFF_TEXT, ShotDataEntry
from flopshot.ui.shot_panel import ESTIMATED_COLOUR, pixel_font, space_width
from flopshot.ui.top_bar import scaled

COLUMNS = ("Shot", "Time", "Club", "Ball speed", "Launch", "Direct.", "Spin", "Result")
#: The columns of the values, with their keys. A record without values has its result across them.
VALUE_COLUMNS: tuple[tuple[int, str], ...] = (
    (3, "ball_speed_mps"),
    (4, "vla_deg"),
    (5, "hla_deg"),
    (6, "spin_rate_rpm"),
)
TIME, CLUB, FIRST_VALUE, RESULT = 1, 2, 3, 7
#: The signs of a value in its cell (the panel has the words). The header explains them.
ESTIMATED_SIGN, LOW_SIGN = "~", "?"
#: The header of the last column with the legend of the signs: the first one that fits. The tooltip
#: always gives the legend.
RESULT_HEADS = ("Result (~ estimated, ? low confidence)", "Result (~ est., ? low conf.)", "Result")
LEGEND_TIP = "~ : the value is estimated\n? : the value has a low confidence"
#: The headers of the values when their cells have no unit (a narrow table).
UNIT_HEADS = {3: "Ball mph", 6: "Spin rpm"}
UNITS = {3: " mph", 6: " rpm"}
#: The texts that give each column its width (the last column gets the rest). The signs count.
SAMPLES = ("#0000", "00:00:00", "PW", "~000.0 mph ?", "~00.0 ?", "~00.0 R ?", "~00000 rpm ?")
#: The column "Result" shows this text at least, before a narrow table keeps the time and the club.
RESULT_SAMPLE = "FAIL: no frame B"
CELL_SPACE_PX, NARROW_SPACE_PX = 12, 6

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
#: The number of a row that is not a record, and the start of its result.
NO_NUMBER, NO_RECORD_TEXT = "-", "no record"
#: The newest blocked triggers that show. A person who moves near the radar can give many, and they
#: must not hide the records.
BLOCKED_ROWS = 3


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
            parts += data.remarks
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
        self.blocked: list[BlockedRow] = []  # newest first
        self._gate_open_s: float | None = None  # since when the ball gate is open, or None
        #: What each row of the table shows.
        self.lines: list[RecordSummary | BlockedRow] = []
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
        self._units = True  # the cells of the speed and of the spin have their unit
        self.set_sizes()

    # ---- the records (the main window calls these)

    def set_gate(self, is_open: bool, at_s: float) -> None:
        """The ball gate at this UTC time (s)."""
        if is_open and self._gate_open_s is None:
            self._gate_open_s = at_s
            self.blocked = [
                replace(row, opened_s=at_s) if row.opened_s is None else row for row in self.blocked
            ]
        elif not is_open:
            self._gate_open_s = None

    def add_blocked(self, row: BlockedRow) -> bool:
        """A blocked trigger. False: the missed-shot record of this hit is here already (the event
        came after the press of key M), thus there is no row."""
        presses = (s.utc_s for s in self.summaries if s.kind == "missed" and s.utc_s is not None)
        if any(row.since_s - PRESS_SLACK_S <= press <= row.end_s for press in presses):
            return False
        joined = self.blocked[0].joined(row) if self.blocked else None
        if joined is not None:
            row = joined
            del self.blocked[0]
        # The last count before the gate opened can come after the event of the open gate.
        self.blocked.insert(0, replace(row, opened_s=self._gate_open_s))
        del self.blocked[BLOCKED_ROWS:]
        self._rebuild()
        self.scrollToTop()
        return True

    def _replace_blocked(self, summary: RecordSummary) -> None:
        """The missed-shot record of a blocked trigger takes the place of its row."""
        press = summary.utc_s
        if summary.kind != "missed" or press is None:
            return
        row = row_of_press(self.blocked, press)
        if row is not None:
            self.blocked.remove(row)

    def add(self, summary: RecordSummary, entry: ShotDataEntry | None = None) -> None:
        if self.summary(summary.number) is None:
            self._replace_blocked(summary)
        self.summaries = [s for s in self.summaries if s.number != summary.number]
        self.summaries.append(summary)
        # The order of the numbers: an older missed-shot transfer can end after a newer shot.
        self.summaries.sort(key=lambda s: s.number, reverse=True)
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
        self.blocked = []
        self._gate_open_s = None
        self.entries = {}
        self.shown_number = None
        self._rebuild()

    # ---- for tests

    def row_texts(self) -> list[tuple[str, ...]]:
        """The texts of each row. A text across the columns of the values is the last one."""
        return [
            tuple(item.text() for c in range(len(COLUMNS)) if (item := self.item(r, c)) is not None)
            for r in range(len(self.lines))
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
        line = self.lines[row] if 0 <= row < len(self.lines) else None
        if isinstance(line, RecordSummary):
            self.selected.emit(line.number)

    def _in_sequence(self) -> list[RecordSummary | BlockedRow]:
        """The records in the sequence of their numbers, and each blocked trigger above the records
        that are older."""
        lines: list[RecordSummary | BlockedRow] = list(self.summaries)
        for row in reversed(self.blocked):  # the oldest first: a newer one goes above it
            place = next(
                (
                    n
                    for n, line in enumerate(lines)
                    if isinstance(line, BlockedRow)
                    or (line.utc_s is not None and line.utc_s <= row.end_s)
                ),
                len(lines),
            )
            lines.insert(place, row)
        return lines

    def _rebuild(self) -> None:
        self.clearSpans()
        self.clearContents()
        self.lines = self._in_sequence()
        if not self.lines:
            self.setRowCount(1)
            self._put(0, 0, "No records yet", colour="#a4a9b2")
            self.setSpan(0, 0, 1, len(COLUMNS))
            self.setRowHeight(0, self._row_height())
            return
        self.setRowCount(len(self.lines))
        for row, line in enumerate(self.lines):
            if isinstance(line, BlockedRow):
                self._fill_blocked(row, line)
            else:
                self._fill(row, line, self.entries.get(line.number))
            self.setRowHeight(row, self._row_height())

    def _fill_blocked(self, row: int, line: BlockedRow) -> None:
        for column, text in enumerate((NO_NUMBER, line.time_text, line.club or "-")):
            self._put(row, column, text, tip=line.tip, background=MISSED_ROW)
        text = f"{NO_RECORD_TEXT}: {line.why}"
        tip, colour = line.tip, MISSED_TEXT_COLOUR
        self._put(row, FIRST_VALUE, text, tip=tip, background=MISSED_ROW, colour=colour)
        self.setSpan(row, FIRST_VALUE, 1, len(COLUMNS) - FIRST_VALUE)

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
            unit = UNITS.get(column, "") if value.has_value and self._units else ""
            self._put(
                row,
                column,
                (ESTIMATED_SIGN if estimated else "")
                + value.text
                + unit
                + (f" {LOW_SIGN}" if value.low_confidence else ""),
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
        return scaled(sizes, space_width(self))

    def _row_height(self, width: int = 0) -> int:
        """``width``: for this ``space_width``, or 0: for the present one."""
        width = width or space_width(self)
        text = QFontMetrics(pixel_font(self, scaled(TEXT_PX, width))).height()
        return max(scaled(ROW_PX, width), text + 2)

    def height_of(self, rows: int, width: int = 0) -> int:
        return self._head_height(width) + rows * self._row_height(width)

    def _head_height(self, width: int = 0) -> int:
        """The table sets this height itself: the size hint of the header is for its old font."""
        font = pixel_font(self, scaled(HEAD_PX, width or space_width(self)), bold=True)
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
        self.set_sizes()

    def set_sizes(self) -> None:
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
        elif self.rowCount() and self.rowHeight(0) != self._row_height():
            for row in range(self.rowCount()):  # the letters stay, but the rows get another height
                self.setRowHeight(row, self._row_height())
        self._set_columns()

    def _set_columns(self) -> None:
        """Each column gets the width of its sample, and "Result" gets the rest. In a narrow table
        the result comes first: the time goes away, then the club, then the units of the values
        go from the cells into the header."""
        cell = QFontMetrics(pixel_font(self, self._font_px, bold=True))
        head = QFontMetrics(pixel_font(self, self._head_px, bold=True))
        room = self.viewport().width()
        wanted = cell.horizontalAdvance(RESULT_SAMPLE) + CELL_SPACE_PX
        widths: list[int] = []
        units, hidden = True, 0
        for units, hidden in ((True, 0), (True, 1), (True, 2), (False, 2)):
            widths = self._widths(cell, head, units, hidden)
            if room - sum(widths) >= wanted:
                break
        if units != self._units:
            self._units = units
            self._rebuild()
        for column, width in enumerate(widths):
            self.setColumnHidden(column, width == 0)
            self.setColumnWidth(column, width)
        left = max(room - sum(widths), 40)
        self.setColumnWidth(RESULT, left)
        for column in range(len(COLUMNS)):
            self._set_head(column, self._head_text(column, units))
        fits = (t for t in RESULT_HEADS if head.horizontalAdvance(t) + NARROW_SPACE_PX <= left)
        self._set_head(RESULT, next(fits, RESULT_HEADS[-1]))

    @staticmethod
    def _head_text(column: int, units: bool) -> str:
        return COLUMNS[column] if units else UNIT_HEADS.get(column, COLUMNS[column])

    def _widths(
        self, cell: QFontMetrics, head: QFontMetrics, units: bool, hidden: int
    ) -> list[int]:
        """The widths of the columns before "Result". ``hidden``: 1: without the time, 2: also
        without the club."""
        widths = []
        for column, sample in enumerate(SAMPLES):
            if column in (TIME, CLUB)[:hidden]:
                widths.append(0)
                continue
            text = sample if units else sample.replace(UNITS.get(column, " mph"), "")
            title = self._head_text(column, units)
            space = CELL_SPACE_PX if units else NARROW_SPACE_PX
            widths.append(max(cell.horizontalAdvance(text), head.horizontalAdvance(title)) + space)
        return widths

    def _set_head(self, column: int, text: str) -> None:
        item = self.horizontalHeaderItem(column)
        if item.text() != text:
            item.setText(text)
        item.setToolTip(LEGEND_TIP)
