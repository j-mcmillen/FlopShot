"""The shot data row of the main window (design 10.1, issue #91).

The row is below the verdict bar. It shows the shot data of the record that the window shows:
five tiles (BALL, VLA, HLA, CLUB, SPIN) with a large number, the unit and, below the number,
the marks ("measured", "estimated", "low confidence"). A speed shows in mph (large) and in m/s
(small). At the left, the row gives one line about the result ("Shot data: ok", "Shot data:
partial, one camera (b)", "Shot data: failed", "No shot data") and, below it, the record
number with the calibration and the time of the calculation, or with the reason why the record
has no values.

All the texts of the values come from ``flopshot.dataset.shotdata``: the shot browser uses the
same texts. This module adds only the states that the browser does not have: no record, and
"the analysis runs".

A value that is "estimated" is different from a value that is "measured" in three ways: the
mark below the number, the colour of the number, and italic letters. A value with a low
confidence has the mark "low confidence" and a tile with a broken orange border. Thus the row
does not rely on a colour alone.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from flopshot.dataset.shotdata import (
    ESTIMATED,
    MAIN_WINDOW_KEYS,
    MEASURED,
    NONE,
    ShotData,
    ShotValue,
    no_shot_data,
    shot_data_from_shot,
)
from flopshot.ui import style
from flopshot.ui.fit import ElidedLabel, PriorityRow

NO_RECORD_TEXT = "Shot data: no record yet"
ANALYSIS_RUNS_TEXT = "Shot data: analysis..."
MISSED_TEXT = "a missed-shot record has no analysis"
LIVE_OFF_TEXT = "the live analysis is off"
NOT_WRITTEN_TEXT = "the record was not written"
SESSION_ENDED_TEXT = "the session ended before the analysis was done"

#: The point sizes of the texts of a tile. The row is about 60 pixels high.
NUMBER_POINTS = 22
NAME_POINTS = 12
UNIT_POINTS = 11
SECOND_POINTS = 10
MARKS_POINTS = 10

#: The colour of the number and of the marks for each status.
STATUS_COLOURS = {MEASURED: style.TEXT, ESTIMATED: style.WARNING, NONE: style.MUTED}
MARKS_COLOURS = {MEASURED: style.OK, ESTIMATED: style.WARNING, NONE: style.MUTED}
LOW_CONFIDENCE_COLOUR = style.MISSED

#: The part of the row width of the result text and of each tile: the pixels at a window
#: width of 1366. A speed needs more width (the m/s value), and the spin rate has five
#: digits. Each tile shows "estimated, low confidence" in one line.
HEAD_STRETCH = 330
TILE_STRETCH = {
    "ball_speed_mps": 213,
    "vla_deg": 180,
    "hla_deg": 185,
    "club_speed_mps": 213,
    "spin_rate_rpm": 195,
}


@dataclass(frozen=True, slots=True)
class ShotDataEntry:
    """What the main window keeps for a record of the history. ``data`` None: the analysis of
    the record runs. ``detail``: the second line of the result text (without the record
    number)."""

    data: ShotData | None
    detail: str = ""

    @property
    def pending(self) -> bool:
        return self.data is None


PENDING = ShotDataEntry(None)


def no_data_entry(reason: str) -> ShotDataEntry:
    return ShotDataEntry(no_shot_data(reason))


def event_reason(event: Any) -> str:
    """The reason in the text of an ``AnalysisWritten`` event without a result, or with a
    failed result: the text without the record number and without the file name."""
    text = str(getattr(event, "text", "") or "")
    _, found, reason = text.partition(": failed: ")
    if found:
        return reason
    prefix = f"record {event.number}: "
    return text[len(prefix) :] if text.startswith(prefix) else text


def entry_of_event(event: Any) -> ShotDataEntry:
    """The entry of an ``AnalysisWritten`` event (``flopshot.core.outputs``)."""
    if not event.ok or event.result not in ("ok", "partial", "failed"):
        return no_data_entry(event_reason(event))
    data = shot_data_from_shot(
        event.shot,
        event.result,
        cameras_used=getattr(event, "cameras_used", None),
        file=event.file,
        error=event_reason(event) if event.result == "failed" else None,
    )
    calibration = "nominal" if event.calibration_id is None else str(event.calibration_id)
    parts = [f"{calibration} calibration"]
    if event.duration_ms is not None:
        parts.append(f"{event.duration_ms} ms")
    return ShotDataEntry(data, ", ".join(parts))


def _label(points: int, *, bold: bool = False, min_text: str = "") -> ElidedLabel:
    label = ElidedLabel(min_text=min_text)
    style.set_font(label, points, bold=bold)
    return label


class ShotTile(QFrame):
    """One value: the short name, the large number, the unit and the marks."""

    def __init__(self, key: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.key = key
        self.value: ShotValue | None = None
        self.setObjectName("shotTile")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 1, 6, 2)
        layout.setSpacing(0)
        self.name_label = _label(NAME_POINTS, bold=True)
        self.name_label.setStyleSheet(f"color: {style.MUTED};")
        self.number_label = _label(NUMBER_POINTS, bold=True)
        self.unit_label = _label(UNIT_POINTS)
        self.second_label = _label(SECOND_POINTS)
        self.second_label.setStyleSheet(f"color: {style.MUTED};")
        self.marks_label = _label(MARKS_POINTS)
        side = QWidget()
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(0, 0, 0, 0)
        side_layout.setSpacing(0)
        side_layout.addStretch(1)
        side_layout.addWidget(self.unit_label)
        side_layout.addWidget(self.second_label)
        side_layout.addStretch(1)
        top = QWidget()
        # The number gets the width first: in a narrow tile the name and the unit show less.
        row = PriorityRow(top)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        row.add(self.name_label, priority=1)
        row.add(self.number_label, priority=0)
        row.add(side, priority=2)
        layout.addWidget(top)
        layout.addWidget(self.marks_label)
        self.show_value(None)

    @property
    def status(self) -> str:
        return NONE if self.value is None else self.value.status

    @property
    def low_confidence(self) -> bool:
        return self.value is not None and self.value.low_confidence

    def show_value(self, value: ShotValue | None, name: str | None = None) -> None:
        """Show ``value``. None: the tile keeps its name and shows ``-``."""
        self.value = value
        if name is not None:
            self.name_label.setText(name)
        if value is None:
            number, unit, second, marks, tip = "-", "", "", "", ""
        else:
            number, unit, second = value.text, value.unit, value.second_text
            marks = ", ".join(value.marks)
            tip = f"{value.info.label}: {value.line}"
            if value.has_value and value.method:
                tip += f" (method: {value.method})"
        status = self.status
        self.number_label.setText(number)
        self.unit_label.setText(unit)
        self.second_label.setText(second)
        self.second_label.setVisible(bool(second))
        self.marks_label.setText(marks)
        self.setToolTip(tip)
        font = QFont(self.number_label.font())
        font.setItalic(status == ESTIMATED)
        self.number_label.setFont(font)
        self.number_label.setStyleSheet(f"color: {STATUS_COLOURS[status]};")
        self.unit_label.setStyleSheet(f"color: {STATUS_COLOURS[status]};")
        self.marks_label.setStyleSheet(f"color: {MARKS_COLOURS[status]};")
        border = f"1px solid {style.NEUTRAL}"
        if self.low_confidence:
            border = f"2px dashed {LOW_CONFIDENCE_COLOUR}"
        self.setStyleSheet(
            f"QFrame#shotTile {{ background-color: {style.PANEL}; border: {border}; "
            "border-radius: 4px; }"
        )

    def texts(self) -> tuple[str, str, str, str]:
        """For tests: the number, the unit, the second text and the marks."""
        return (
            self.number_label.text(),
            self.unit_label.text(),
            self.second_label.text(),
            self.marks_label.text(),
        )


class ShotDataRow(QFrame):
    """The row of the five tiles and the result text."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.number: int | None = None
        self.entry: ShotDataEntry | None = None
        self._headline = ""
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.setSpacing(6)
        head = QWidget()
        head_layout = QVBoxLayout(head)
        head_layout.setContentsMargins(2, 0, 2, 0)
        head_layout.setSpacing(0)
        self.headline_label = _label(13, bold=True, min_text="Shot")
        self.detail_label = _label(11)
        self.detail_label.setStyleSheet(f"color: {style.MUTED};")
        head_layout.addStretch(1)
        head_layout.addWidget(self.headline_label)
        head_layout.addWidget(self.detail_label)
        head_layout.addStretch(1)
        layout.addWidget(head, HEAD_STRETCH)
        self.tiles: dict[str, ShotTile] = {}
        for key in MAIN_WINDOW_KEYS:
            tile = ShotTile(key)
            self.tiles[key] = tile
            layout.addWidget(tile, TILE_STRETCH[key])
        self.clear()

    @property
    def headline(self) -> str:
        """The result text of the row: the first line, with the reason of the second line."""
        return self._headline

    @property
    def pending(self) -> bool:
        return self.entry is not None and self.entry.pending

    def clear(self) -> None:
        """No record: each value is ``-``."""
        self.number = None
        self.entry = None
        self._show(no_shot_data(), NO_RECORD_TEXT, "", style.MUTED)

    def show_entry(self, number: int, entry: ShotDataEntry) -> None:
        """Show the shot data of record ``number``."""
        self.number = number
        self.entry = entry
        detail = f"#{number:04d}"
        if entry.data is None:
            self._show(no_shot_data(), ANALYSIS_RUNS_TEXT, detail, style.TEXT)
            return
        data = entry.data
        colour = style.TEXT
        if data.result is None:
            colour = style.MUTED
        elif data.result == "failed":
            colour = style.LEVEL_COLOURS["error"]
        if data.error:
            # The reason is long: it goes in the second line. The tooltip gives all of it.
            headline = replace(data, error=None).headline
            self._show(data, headline, f"{detail}: {data.error}", colour, data.headline)
            return
        if entry.detail:
            detail += f", {entry.detail}"
        self._show(data, data.headline, detail, colour)

    def _show(self, data: ShotData, headline: str, detail: str, colour: str, tip: str = "") -> None:
        self._headline = tip or headline
        self.headline_label.setText(headline)
        self.headline_label.setStyleSheet(f"color: {colour};")
        self.headline_label.setToolTip(tip or headline)
        self.detail_label.setText(detail)
        self.detail_label.setToolTip(tip or detail)
        for key, tile in self.tiles.items():
            value = data.value(key)
            tile.show_value(value, value.info.short)

    def texts(self) -> dict[str, tuple[str, str, str, str]]:
        """For tests: the texts of each tile (``ShotTile.texts``)."""
        return {key: tile.texts() for key, tile in self.tiles.items()}
