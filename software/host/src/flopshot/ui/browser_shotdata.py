"""The shot data of the selected record in the record tab of the shot browser (issue #92).

The panel shows the best analysis result of the record, which the index read
(``RecordSummary.analysis``, ``flopshot.dataset.analysis_index.RecordAnalysis``):

- One line: the result word, "one camera" when it applies, and the reason of a failed result
  (``ShotData.headline``); then the result file, the run, the origin and the analysis version.
- All six shot data keys, each with its value, its status and the mark "low confidence". A
  speed shows in mph first, then in m/s. The texts come from ``flopshot.dataset.shotdata``,
  the same module as the main window uses.
- One line with the names of the quality flags. The tooltip gives the text of each flag.
- ``No shot data`` for a record without a result (also for a missed-shot record). If a result
  file is there but cannot be read, the line gives the reason.

The panel has the same height for each record, so that the images below do not move when the
user goes from one record to the next.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from flopshot.ui import style
from flopshot.ui.fit import ElidedLabel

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
    come after the flags."""
    data = analysis.shot_data
    notes = [str(n) for n in analysis.notes]
    if data.result is None:
        return ""  # the headline gives the notes
    text = f"Flags: {', '.join(data.flags)}" if data.flags else NO_FLAGS_TEXT
    return text + "".join(f"   Note: {n}" for n in notes)


def flags_tip(analysis: Any) -> str:
    """One line for each flag: the name and the text of the result file."""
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


class ValueCell(QWidget):
    """One shot data key: the name and the value in the first line, the marks in the second."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        first = QHBoxLayout()
        first.setSpacing(6)
        self.name = QLabel("")
        self.name.setStyleSheet(f"color: {style.MUTED};")
        self.number = ElidedLabel()
        style.set_font(self.number, 11, bold=True)
        first.addWidget(self.name)
        first.addWidget(self.number, 1)
        layout.addLayout(first)
        self.marks = ElidedLabel()
        layout.addWidget(self.marks)

    def show_value(self, value: Any) -> None:
        self.name.setText(str(value.info.label))
        # ``ShotValue.line`` is the number, then the marks: ``125.3 mph (56.0 m/s), estimated``.
        self.number.setText(value.line.partition(", ")[0])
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
