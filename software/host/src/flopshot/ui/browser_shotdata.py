"""The shot data of the selected record in the record tab of the shot browser (issue #92).

The panel shows the best analysis result of the record, which the index read
(``RecordSummary.analysis``, ``flopshot.dataset.analysis_index.RecordAnalysis``):

- One line: the result word, "one camera" when it applies, and the reason of a failed result
  (``ShotData.headline``); then the result file, the run, the origin and the analysis version.
- All six shot data keys, each with its value, its status and the mark "low confidence". A
  speed shows in mph first, then in m/s. The texts come from ``flopshot.dataset.shotdata``,
  the same module as the main window uses. In a narrow cell the number has the priority: the
  name becomes the short name (``VLA``) first, and the number and its unit stay complete.
- One line with the notes of the result files that do not count (for example a file of a
  later format: a newer result exists), then the names of the quality flags. The notes are
  first, so that a long list of flags never cuts them. The tooltip gives the full text and
  the text of each flag.
- ``No shot data`` for a record without a result (also for a missed-shot record). If a result
  file is there but cannot be read, the line gives the reason.

The panel has the same height for each record, so that the images below do not move when the
user goes from one record to the next.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QEvent, QRect, QSize, Qt
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from flopshot.ui import style
from flopshot.ui.fit import ElidedLabel, shown_text, text_width

#: The cells of the values in one row of the panel (two rows for the six keys).
COLUMNS = 3
NO_FLAGS_TEXT = "Flags: none"
LOW_CONFIDENCE_TIP = "Low confidence: the confidence of the value is less than 0.8."


def analysis_of(summary: Any) -> Any:
    """The ``RecordAnalysis`` of a record summary. A summary without the field (a test fake,
    an older dataset package) has no analysis result."""
    found = getattr(summary, "analysis", None)
    if found is not None and hasattr(found, "shot_data"):
        return found
    from flopshot.dataset.analysis_index import NO_ANALYSIS

    return NO_ANALYSIS


def source_text(analysis: Any) -> str:
    """``analysis_2.json   run 2   replay   analysis 0.6.0   2 result files``, or ``""``."""
    data = analysis.shot_data
    if data.result is None:
        count = len(analysis.files)
        return "" if count == 0 else f"{count} result file{'s' if count != 1 else ''}"
    parts = [str(data.file or "-")]
    if data.run is not None:
        parts.append(f"run {data.run}")
    if data.origin:
        parts.append(str(data.origin))
    if data.analysis_version:
        parts.append(f"analysis {data.analysis_version}")
    if len(analysis.files) > 1:
        parts.append(f"{len(analysis.files)} result files")
    return "   ".join(parts)


def flags_text(analysis: Any) -> str:
    """``Flags: one_camera, club_overlap``. The notes of the result files that do not count
    come before the flags (``Note: <text>   Flags: ...``): the line is cut at its end, and a
    note tells the user that a newer result exists (shot record format, section 12.2)."""
    data = analysis.shot_data
    notes = [str(n) for n in analysis.notes]
    if data.result is None:
        return ""  # the headline gives the notes
    text = f"Flags: {', '.join(data.flags)}" if data.flags else NO_FLAGS_TEXT
    return "".join(f"Note: {n}   " for n in notes) + text


def flags_tip(analysis: Any) -> str:
    """One line for each flag: the name and the text of the result file. Then one line for
    each note."""
    data = analysis.shot_data
    texts = [*analysis.flag_texts, *([""] * len(data.flags))][: len(data.flags)]
    lines = [
        f"{name}: {text}" if text else str(name)
        for name, text in zip(data.flags, texts, strict=True)
    ]
    lines.extend(str(n) for n in analysis.notes)
    return "\n".join(lines)


def value_tip(value: Any) -> str:
    """The tooltip of one value: the long name, the full line, the method, the confidence and
    the uncertainty."""
    lines = [f"{value.info.label}: {value.line}"]
    if value.has_value:
        if value.method:
            lines.append(f"Method: {value.method}")
        if value.confidence is not None:
            lines.append(f"Confidence: {value.confidence:.2f}")
        if value.low_confidence:
            lines.append(LOW_CONFIDENCE_TIP)
    return "\n".join(lines)


class NameNumberRow(QWidget):
    """The first line of a value cell: the name, then the number.

    The number has the priority: it gets its full width first. The name gets the width that
    remains: the long name if it fits, else the short name, else the start of the short name.
    The number comes immediately after the name that shows."""

    SPACING = 6

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.name = NameLabel(self)
        self.number = ElidedLabel(parent=self)

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        name, number = self.name.sizeHint(), self.number.sizeHint()
        return QSize(
            name.width() + self.SPACING + number.width(), max(name.height(), number.height())
        )

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        name, number = self.name.minimumSizeHint(), self.number.minimumSizeHint()
        return QSize(
            name.width() + self.SPACING + number.width(), max(name.height(), number.height())
        )

    def place(self) -> None:
        """Give the width of the row to the number first, then to the name."""
        width, height = self.width(), self.height()
        least = self.name.minimumSizeHint().width()
        number = min(self.number.sizeHint().width(), max(0, width - self.SPACING - least))
        free = max(0, width - self.SPACING - number)
        name = self.name.sizeHint().width()  # the long name
        if name > free:
            name = min(self.name.short_width(), free)
        self.name.setGeometry(QRect(0, 0, name, height))
        left = name + self.SPACING
        self.number.setGeometry(QRect(left, 0, max(0, width - left), height))

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        self.place()

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.LayoutRequest:  # a text or a font of a label changed
            self.updateGeometry()
            self.place()
        return super().event(event)


class NameLabel(ElidedLabel):
    """The name of a shot data key. It shows the long name (``Vertical launch angle``) if the
    width is sufficient, else the short name (``VLA``), else the start of the short name.
    ``text()`` gives the long name. The size hint is for the long name."""

    def __init__(self, parent: QWidget | None = None) -> None:
        self.short = ""
        super().__init__("", parent)

    def set_names(self, long: str, short: str) -> None:
        self.short = short
        self.setText(long)

    def short_width(self) -> int:
        """The width that shows the complete short name."""
        return self._padding() + text_width(self.fontMetrics(), self.short or self._full)

    def _elide(self) -> None:
        fm = self.fontMetrics()
        width = self.width() - self._padding()
        text = self._full
        if text_width(fm, text) > width:
            text = shown_text(fm, self.short or self._full, width)
        if text != self._qt_text():
            self._qt_set_text(text)


class ValueCell(QWidget):
    """One shot data key: the name and the value in the first line, the marks in the second.

    The number has the priority in the first line (``NameNumberRow``)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.first = NameNumberRow()
        self.name = self.first.name
        self.name.setStyleSheet(f"color: {style.MUTED};")
        self.number = self.first.number
        style.set_font(self.number, 11, bold=True)
        layout.addWidget(self.first)
        self.marks = ElidedLabel()
        layout.addWidget(self.marks)

    def show_value(self, value: Any) -> None:
        self.name.set_names(str(value.info.label), str(value.info.short))
        # ``ShotValue.line`` is the number, then the marks: ``125.3 mph (56.0 m/s), estimated``.
        self.number.setText(value.line.partition(", ")[0])
        self.first.place()
        self.marks.setText(", ".join(value.marks))
        colour = style.WARNING if value.low_confidence else style.MUTED
        self.marks.setStyleSheet(f"color: {colour};")
        tip = value_tip(value)
        for widget in (self, self.name, self.number, self.marks):
            widget.setToolTip(tip)


class ShotDataPanel(QFrame):
    """The shot data of one record (see the module text)."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("shotData")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        #: The ``ShotData`` that the panel shows (None: no record).
        self.shot_data: Any = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(2)
        top = QHBoxLayout()
        self.headline = ElidedLabel()
        style.set_font(self.headline, 11, bold=True)
        self.source = ElidedLabel()
        self.source.setStyleSheet(f"color: {style.MUTED};")
        self.source.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        top.setSpacing(12)
        top.addWidget(self.headline, 1)
        top.addWidget(self.source)  # its full width while the row has space
        layout.addLayout(top)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(2)
        self.cells: dict[str, ValueCell] = {}
        self._grid = grid
        layout.addLayout(grid)
        self.flags = ElidedLabel()
        self.flags.setStyleSheet(f"color: {style.MUTED};")
        layout.addWidget(self.flags)
        self.show_none()

    def _cell(self, key: str) -> ValueCell:
        cell = self.cells.get(key)
        if cell is None:
            cell = ValueCell()
            position = len(self.cells)
            self._grid.addWidget(cell, position // COLUMNS, position % COLUMNS)
            self._grid.setColumnStretch(position % COLUMNS, 1)
            self.cells[key] = cell
        return cell

    def show_none(self) -> None:
        """No record is selected: the values show ``-``."""
        from flopshot.dataset.analysis_index import NO_ANALYSIS

        self.show_analysis(NO_ANALYSIS, record=False)

    def show_summary(self, summary: Any) -> None:
        self.show_analysis(analysis_of(summary))

    def show_analysis(self, analysis: Any, record: bool = True) -> None:
        data = analysis.shot_data
        self.shot_data = data if record else None
        self.headline.setText(data.headline if record else "")
        self.headline.setToolTip(data.headline if record else "")
        source = source_text(analysis)
        self.source.setText(source)
        self.source.setToolTip("\n".join([source, *(str(n) for n in analysis.notes)]).strip())
        for value in data.values:
            self._cell(value.key).show_value(value)
        self.flags.setText(flags_text(analysis))
        self.flags.setToolTip(flags_tip(analysis))

    def texts(self) -> dict[str, str]:
        """The texts of the values that the panel shows: key -> ``number | marks`` (tests)."""
        return {
            key: f"{cell.number.text()} | {cell.marks.text()}" for key, cell in self.cells.items()
        }
