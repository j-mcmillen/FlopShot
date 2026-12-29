"""The parts of the play screen around the shot data panel (design 10.1, issue #576).

- ``ShotHeader``: two lines above the shot data panel. The first line tells which record the panel
  shows, with its time, its trigger, its labels and its reports. The second line tells the result
  of the analysis, the send state of the OpenGolfSim output (issue #425), and what the app does
  now: a shot in work, or the progress of a missed-shot transfer.
- ``CaptureChecks``: the list of the capture checks, with the verdict in its title (owner decision
  D4: the verdict is not the largest text of the window).
- ``ShotColumn``: the left column: the header, the panel and the history table.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QFontMetrics, QResizeEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from flopshot.output.sendstate import RecordSendState
from flopshot.ui import style
from flopshot.ui.fit import ELLIPSIS, ElidedLabel, PriorityRow, text_width
from flopshot.ui.history import RecordSummary, send_detail, send_text
from flopshot.ui.last_shot import TRIGGER_TEXT, ChecksList, dump_progress_text
from flopshot.ui.shot_entry import ShotDataEntry
from flopshot.ui.shot_history import HistoryTable
from flopshot.ui.shot_panel import GAP_PX, ShotPanel, pixel_font
from flopshot.ui.top_bar import scaled

SEND_COLOURS = {
    RecordSendState.PENDING: style.MUTED,
    RecordSendState.SENT: style.OK,
    RecordSendState.NOT_SENT: style.WARNING,
}
#: The space at the left and at the right in ``style.badge_css``.
BADGE_PADDING_PX = 8
NO_RECORD_TEXT = "No record yet"
ANALYSIS_RUNS_TEXT = "Shot data: analysis..."
#: (small, large): the letters of the two lines (px).
TITLE_PX, INFO_PX, LINE_PX = (18, 25), (13, 18), (12, 16)


def _set_px(widget: QWidget, pixels: int, bold: bool = False) -> None:
    font = widget.font()
    font.setPixelSize(pixels)
    font.setBold(bold)
    widget.setFont(font)


class ShotHeader(QFrame):
    """The two lines above the shot data panel. Each text can be narrower than its words: the
    tooltip then gives all of it, and the height never changes."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.summary: RecordSummary | None = None
        self.dump_number: int | None = None
        self._last: int | None = None
        self._in_memory = True
        self._work: int | None = None
        self.title_label = ElidedLabel(min_text="#0000")
        self.reports_label = ElidedLabel()
        self.reports_label.setStyleSheet(f"color: {style.MISSED};")
        self.info_label = ElidedLabel()
        self.info_label.setStyleSheet("color: #c3c7ce;")
        self.result_label = ElidedLabel(min_text="Shot")
        self.older_label = ElidedLabel()
        self.older_label.setStyleSheet(f"color: {style.WARNING};")
        self.detail_label = ElidedLabel()
        self.detail_label.setStyleSheet("color: #a4a9b2;")
        self.send_label = ElidedLabel(min_text="OpenGolfSim")
        self.activity_label = ElidedLabel()
        self.activity_label.setStyleSheet(f"color: {style.TEXT};")
        self.dump_label = ElidedLabel(min_text="#0000")
        self.dump_label.setStyleSheet(f"color: {style.MISSED};")
        self.dump_bar = QProgressBar()
        self.dump_bar.setMinimumWidth(80)
        self.dump_bar.setMaximumWidth(260)
        first, second = PriorityRow(), PriorityRow()
        first.setContentsMargins(2, 0, 2, 0)
        second.setContentsMargins(2, 0, 2, 0)
        for row in (first, second):
            row.setSpacing(12)
        # The record and its reports come before its labels.
        first.add(self.title_label, priority=0)
        first.add(self.reports_label, priority=1)
        first.add(self.info_label, priority=2, stretch=1)
        # What the app does now, then the rule of an older record, then the send state (its reason
        # can be long), and at last the calibration and the time of the calculation.
        second.add(self.result_label, priority=1)
        second.add(self.older_label, priority=1)
        second.add(self.send_label, priority=2)
        second.add(self.detail_label, priority=3, stretch=1)
        second.add(self.activity_label, priority=0)
        second.add(self.dump_label, priority=0)
        second.add(self.dump_bar, priority=0)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(1)
        layout.addLayout(first)
        layout.addLayout(second)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._set_sizes()
        self.clear()

    def _set_sizes(self) -> None:
        width = self.window().width()
        title, info, line = (scaled(px, width) for px in (TITLE_PX, INFO_PX, LINE_PX))
        _set_px(self.title_label, title, bold=True)
        _set_px(self.reports_label, info, bold=True)
        _set_px(self.info_label, info)
        for label in (self.detail_label, self.activity_label):
            _set_px(label, line)
        for label in (self.result_label, self.older_label, self.send_label, self.dump_label):
            _set_px(label, line, bold=True)
        _set_px(self.dump_bar, line)
        # The progress bar does not make the line higher.
        self.dump_bar.setFixedHeight(self.dump_label.fontMetrics().height())
        for label in (self.title_label, self.reports_label, self.info_label):
            label.setFixedHeight(self.title_label.fontMetrics().height())
        for label in (
            self.result_label,
            self.older_label,
            self.send_label,
            self.detail_label,
            self.activity_label,
        ):
            label.setFixedHeight(self.dump_label.fontMetrics().height())

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        self._set_sizes()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        """It depends neither on the texts nor on the width of the window."""
        return QSize(320, self._height_for(TITLE_PX[0], LINE_PX[0]))

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        width = self.window().width()
        return QSize(640, self._height_for(scaled(TITLE_PX, width), scaled(LINE_PX, width)))

    def _height_for(self, title: int, line: int) -> int:
        fonts = (pixel_font(self, px, bold=True) for px in (title, line))
        return sum(QFontMetrics(font).height() for font in fonts) + 1

    def clear(self) -> None:
        """No record yet."""
        self.summary, self._last, self._in_memory, self._work = None, None, True, None
        self._show_title()
        self.info_label.setText("")
        self._show_reports(None)
        self.show_entry(None)
        self.show_send(None)
        self.set_activity("")
        self.clear_dump()

    # ---- the record

    def show_summary(
        self, summary: RecordSummary, in_memory: bool = True, last_number: int | None = None
    ) -> None:
        """Show a record. ``last_number``: the newest record; if the shown record is older, the
        header says that the keys F, B, L and N change the newest record (core rule)."""
        self.summary, self._in_memory, self._last = summary, in_memory, last_number
        self._show_title()
        self.show_labels(summary)
        self.show_send(summary)

    def set_shot_in_work(self, number: int | None) -> None:
        """A newer shot than the shown record is in work, or None."""
        if number != self._work:
            self._work = number
            self._show_title()

    @property
    def older(self) -> bool:
        """The shown record is not the newest one."""
        number = None if self.summary is None else self.summary.number
        return number is not None and self._last is not None and number != self._last

    def _show_title(self) -> None:
        summary = self.summary
        if summary is None:
            self.title_label.setText(NO_RECORD_TEXT)
            self.older_label.setText("")
            self.older_label.hide()
            return
        kind = "Missed shot" if summary.kind == "missed" else "Shot"
        if self._work is not None and not self.older:
            kind = "Last missed shot" if summary.kind == "missed" else "Last shot"
        self.title_label.setText(f"{kind} #{summary.number:04d}")
        texts = []
        if self.older:
            texts.append(
                f"Not the last record. F, B, L, N change the last record #{self._last:04d}"
            )
        if not self._in_memory:
            texts.append("(summary only)")
        self.older_label.setText("  ".join(texts))
        self.older_label.setVisible(bool(texts))

    def show_labels(self, summary: RecordSummary) -> None:
        self.summary = summary
        parts = [summary.time_text] if summary.time_text else []
        if summary.trigger:
            parts.append(TRIGGER_TEXT.get(summary.trigger, f"{summary.trigger} trigger"))
        parts += [f"Club {summary.club or '-'}", f"Ball {summary.ball or '-'}"]
        parts.append(f"Player {summary.player}" if summary.player else "no player")
        if summary.note:
            parts.append(f"Note: {summary.note}")
        self.info_label.setText("   ".join(parts))
        self._show_reports(summary)

    def _show_reports(self, summary: RecordSummary | None) -> None:
        parts, tips = [], []
        if summary is not None:
            if summary.false_trigger:
                # The app reports a false trigger itself when the ball is still on the tee after
                # the shot (tee watcher). Key F removes it (a change of the user).
                auto = summary.false_trigger_auto
                parts.append("FALSE TRIGGER (auto)" if auto else "FALSE TRIGGER")
            if summary.bad_capture:
                parts.append("BAD CAPTURE")
            if summary.tee_text:
                parts.append(summary.tee_text)
            if summary.pending:
                parts.append("(change pending)")
            if summary.false_trigger_auto:
                tips.append(
                    "The app reported the false trigger: the ball was still on the tee after the "
                    "trigger. Push F to remove the report."
                )
            if summary.tee_detail:
                tips.append(summary.tee_detail)
        self.reports_label.setText("   ".join(parts))
        self.reports_label.setToolTip("\n".join(tips))
        self.reports_label.setVisible(bool(parts))

    def show_entry(self, entry: ShotDataEntry | None) -> None:
        """The result of the analysis: one line, with the calibration and the time."""
        if entry is None:
            text, colour, detail, tip = "", style.TEXT, "", ""
        elif entry.data is None:
            text, colour, detail, tip = ANALYSIS_RUNS_TEXT, style.TEXT, "", ""
        else:
            data = entry.data
            # The panel shows the reason of a record without values in large letters.
            text = replace(data, error=None).headline
            colour, detail, tip = style.TEXT, entry.detail, data.headline
            if data.result is None:
                colour = "#a4a9b2"
            elif data.result == "failed":
                colour = style.LEVEL_COLOURS["error"]
        self.result_label.setText(text)
        self.result_label.setStyleSheet(f"color: {colour};")
        self.result_label.setToolTip(tip)
        self.result_label.setVisible(bool(text))
        self.detail_label.setText(detail)
        self.detail_label.setToolTip(detail)

    def show_send(self, summary: RecordSummary | None) -> None:
        """The send state of the record in the OpenGolfSim output. A record without one (the
        output is off) shows nothing."""
        send = None if summary is None else summary.send
        self.send_label.setText(send_text(send))
        self.send_label.setToolTip(send_detail(send))
        if send is not None:
            self.send_label.setStyleSheet(f"color: {SEND_COLOURS[send.state]};")
        self.send_label.setVisible(send is not None)

    # ---- what the app does now

    def set_activity(self, text: str) -> None:
        self.activity_label.setText(text)
        self.activity_label.setVisible(bool(text))

    def show_dump(self, progress: Any) -> None:
        text, value, maximum = dump_progress_text(progress)
        self.dump_number = progress.number
        self.dump_label.setText(f"#{progress.number:04d} Missed shot: receiving data")
        self.dump_label.setToolTip(text)
        self.dump_bar.setToolTip(text)
        self.dump_bar.setRange(0, maximum)
        self.dump_bar.setValue(value)
        self.dump_bar.setFormat(text if maximum == 0 else "%p %")
        self.dump_label.setVisible(True)
        self.dump_bar.setVisible(True)

    def clear_dump(self) -> None:
        self.dump_number = None
        self.dump_label.setVisible(False)
        self.dump_bar.setVisible(False)


class CaptureChecks(QFrame):
    """The box "CAPTURE CHECKS": the verdict PASS, FAIL or MISSED in the title, then the list."""

    def __init__(self, checks: ChecksList, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("captureChecks")
        self.setStyleSheet(f"#captureChecks {{ background-color: {style.PANEL}; }}")
        self.checks_list = checks
        checks.setFrameShape(QFrame.Shape.NoFrame)
        self.title_label = QLabel("CAPTURE CHECKS")
        style.set_font(self.title_label, 11, bold=True)
        self.title_label.setStyleSheet("color: #a4a9b2;")
        self.verdict_label = ElidedLabel(min_text="PASS")
        style.set_font(self.verdict_label, 13, bold=True)
        self.verdict_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        # One minimum width for each verdict: the minimum width of the window does not change.
        widest = text_width(self.verdict_label.fontMetrics(), f"MISSED{ELLIPSIS}")
        self.verdict_label.setMinimumWidth(widest + 2 * BADGE_PADDING_PX)
        title = QHBoxLayout()
        title.setContentsMargins(6, 0, 0, 0)
        title.setSpacing(8)
        title.addWidget(self.title_label)
        title.addWidget(self.verdict_label)
        title.addStretch(1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 0)
        layout.setSpacing(2)
        layout.addLayout(title)
        layout.addWidget(checks, 1)
        checks.setHeaderHidden(True)  # the words need no names of the columns
        # The title and approximately two checks.
        checks.setMinimumHeight(48)
        self.show_verdict(None)

    @property
    def verdict_text(self) -> str:
        return self.verdict_label.text()

    def show_verdict(self, summary: RecordSummary | None) -> None:
        text = "-" if summary is None else summary.verdict_text
        colour = style.NEUTRAL if summary is None else summary.colour
        self.verdict_label.setText(text)
        self.verdict_label.setStyleSheet(style.badge_css(colour))


class ShotColumn(QWidget):
    """The header, the shot data panel and the history table, one above the other.

    With sufficient height, the numbers have their size of the design and the table shows the rows
    of the design (4 to 8). More height gives more rows, then larger tiles. With less height, the
    table first gives up its rows down to 3, then the tiles get lower, and at last the table has 2
    rows. A scroll bar gives the other rows."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.header = ShotHeader(self)
        self.panel = ShotPanel(self)
        self.history = HistoryTable(self)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def _gap(self) -> int:
        return scaled(GAP_PX, self.window().width())

    def _sum(self, sizes: list[QSize], gap: int) -> QSize:
        width = max(size.width() for size in sizes)
        return QSize(width, sum(size.height() for size in sizes) + gap * (len(sizes) - 1))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        parts = (self.header, self.panel, self.history)
        return self._sum([part.minimumSizeHint() for part in parts], GAP_PX[0])

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        parts = (self.header, self.panel, self.history)
        return self._sum([part.sizeHint() for part in parts], self._gap())

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        self.arrange()

    def arrange(self) -> None:
        width, gap = self.width(), self._gap()
        head = self.header.sizeHint().height()
        room = self.height() - head - 2 * gap
        panel, rows = self.panel.sizeHint().height(), self.history.sizeHint().height()
        low_rows = self.history.minimumSizeHint().height()
        three = min(self.history.height_of(3), rows)
        if room >= panel + rows:
            rows = min(room - panel, self.history.largest_height())
        elif room >= panel + three:
            rows = room - panel
        else:
            low_panel = self.panel.minimumSizeHint().height()
            rows = max(min(three, room - low_panel), low_rows)
        rows = max(self.history.whole_rows(rows), low_rows)
        self.header.setGeometry(0, 0, width, head)
        self.panel.setGeometry(0, head + gap, width, max(room - rows, 0))
        self.history.setGeometry(0, self.height() - rows, width, rows)
