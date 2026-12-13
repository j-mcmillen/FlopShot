"""The shot data row of the main window (design 10.1, issue #91).

The row is below the verdict bar. It shows the shot data of the record that the window shows:
five tiles (BALL, VLA, HLA, CLUB, SPIN) with a large number, the unit and, below the number,
the marks ("measured", "estimated", "low confidence"). A speed shows in mph (large) and in m/s
(small). At the left, the row gives one line about the result ("Shot data: ok", "Shot data:
partial, one camera (b)", "Shot data: failed", "No shot data") and, below it, the record
number with the calibration and the time of the calculation, or with the reason why the record
has no values. A record without values shows no tiles: the reason uses the width of the row.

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

from PySide6.QtCore import QEvent, QRect, QSize, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QFrame, QLayout, QLayoutItem, QVBoxLayout, QWidget

from flopshot.dataset.shotdata import (
    ESTIMATED,
    MAIN_WINDOW_KEYS,
    MEASURED,
    NONE,
    ShotData,
    ShotValue,
    no_shot_data,
    shot_data_from_shot,
    shot_value,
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
        self._side = side
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(0, 0, 0, 0)
        side_layout.setSpacing(0)
        side_layout.addStretch(1)
        side_layout.addWidget(self.unit_label)
        side_layout.addWidget(self.second_label)
        side_layout.addStretch(1)
        top = QWidget()
        # The number gets the width first, then the name, then the unit and the m/s text: in
        # a narrow tile the unit and the m/s text show less first.
        row = PriorityRow(top)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        row.add(self.name_label, priority=1)
        row.add(self.number_label, priority=0)
        row.add(side, priority=2)
        layout.addWidget(top)
        layout.addWidget(self.marks_label)
        self.show_value(None)

    def core_width(self) -> int:
        """The width in which the tile shows its complete name and its complete number. The
        unit, the m/s text and the marks can show less in this width: the tooltip of the tile
        gives all of them. This is not the minimum width of the tile: with very wide fonts,
        the tile can be narrower, and then the name and the number show less too."""
        names = (self.name_label, self.number_label)
        minimum = sum(label.minimumSizeHint().width() for label in names)
        complete = sum(label.sizeHint().width() for label in names)
        return self.minimumSizeHint().width() - minimum + complete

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
        # The height of the tile does not change with its texts: the unit and the m/s text
        # always have the height of their two lines, also when the m/s text is hidden.
        lines = (self.unit_label, self.second_label)
        self._side.setMinimumHeight(sum(label.fontMetrics().height() for label in lines))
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
        # The border and the padding are 2 pixels together: the size of the tile does not
        # change with the confidence.
        border = f"1px solid {style.NEUTRAL}; padding: 1px"
        if self.low_confidence:
            border = f"2px dashed {LOW_CONFIDENCE_COLOUR}; padding: 0px"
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


class ShotRowLayout(QLayout):
    """The layout of the row: the result text at the left, then the tiles.

    When the width is sufficient, each widget gets the part of the width of its stretch
    (``HEAD_STRETCH``, ``TILE_STRETCH``). When it is not, the texts give way in this order
    (review R5):

    1. The unit, the m/s text and the marks of the tiles. Each tile becomes narrower, down to
       the width of its complete name and its complete number (``ShotTile.core_width``). The
       result text keeps its part of the width.
    2. The result text. It becomes narrower, down to its minimum width.
    3. The names and the numbers of the tiles. This occurs only when the fonts are very wide.

    When the tiles are hidden (a record without values), the result text gets all the width.
    The height of the layout is the same with and without the tiles: the hidden tiles are a
    part of the height.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        #: [item, stretch] in the order of the row. The first item is the result text.
        self._items: list[list[Any]] = []
        self._next = 0

    def add(self, widget: QWidget, stretch: int) -> None:
        """Add ``widget`` at the end of the row."""
        self._next = stretch
        self.addWidget(widget)

    # QLayout interface ------------------------------------------------------------------

    def addItem(self, item: QLayoutItem) -> None:  # noqa: N802 (Qt name)
        self._items.append([item, self._next])
        self.invalidate()

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:  # noqa: N802 (Qt name)
        return self._items[index][0] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> QLayoutItem | None:  # noqa: N802 (Qt name)
        if not 0 <= index < len(self._items):
            return None
        item = self._items.pop(index)[0]
        self.invalidate()
        return item

    def expandingDirections(self) -> Qt.Orientation:  # noqa: N802 (Qt name)
        return Qt.Orientation(0)

    def _shown(self) -> list[list[Any]]:
        return [entry for entry in self._items if not entry[0].isEmpty()]

    def _size(self, minimum: bool) -> QSize:
        # The width: the widgets that show. The height: all the widgets, also the hidden
        # tiles (a hidden widget gives no size through its layout item).
        def size(widget: QWidget) -> QSize:
            small = widget.minimumSizeHint()
            return small if minimum else widget.sizeHint().expandedTo(small)

        m = self.contentsMargins()
        shown = self._shown()
        width = sum(size(entry[0].widget()).width() for entry in shown)
        width += self.spacing() * max(0, len(shown) - 1) + m.left() + m.right()
        heights = [size(entry[0].widget()).height() for entry in self._items]
        return QSize(width, max(heights, default=0) + m.top() + m.bottom())

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        return self._size(minimum=False)

    def minimumSize(self) -> QSize:  # noqa: N802 (Qt name)
        return self._size(minimum=True)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802 (Qt name)
        super().setGeometry(rect)
        m = self.contentsMargins()
        inner = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        shown = self._shown()
        if not shown:
            return
        free = inner.width() - self.spacing() * (len(shown) - 1)
        widths = row_widths(
            free,
            [entry[1] for entry in shown],
            [entry[0].minimumSize().width() for entry in shown],
            [_core_width(entry[0].widget()) for entry in shown],
        )
        x = inner.x()
        for entry, width in zip(shown, widths, strict=True):
            entry[0].setGeometry(QRect(x, inner.y(), width, inner.height()))
            x += width + self.spacing()


def _core_width(widget: QWidget) -> int:
    return widget.core_width() if isinstance(widget, ShotTile) else 0


def row_widths(free: int, stretch: list[int], minimum: list[int], core: list[int]) -> list[int]:
    """The widths of the widgets of the row for ``free`` pixels (see ``ShotRowLayout``).

    The first widget is the result text, the others are the tiles. ``stretch``: the part of
    the width of each widget. ``minimum``: the smallest width of each widget. ``core``: the
    width that a tile needs for its complete name and number.
    """
    count = len(stretch)
    core = [max(c, low) for c, low in zip(core, minimum, strict=True)]
    tiles = list(range(1, count))
    if count == 1:
        return [max(free, minimum[0])]
    if free < minimum[0] + sum(core[i] for i in tiles):
        # Step 3: the result text has its minimum width, and the tiles are narrower than
        # their core width. Each tile gets its minimum width, then equal parts of the rest.
        widths = list(minimum)
        rest = free - sum(widths)
        todo = [i for i in tiles if widths[i] < core[i]]
        while rest > 0 and todo:
            part = max(1, rest // len(todo))
            for i in list(todo):
                give = min(part, core[i] - widths[i], rest)
                widths[i] += give
                rest -= give
                if widths[i] >= core[i]:
                    todo.remove(i)
                if rest <= 0:
                    break
        return widths
    # Steps 1 and 2: the result text keeps its part of the width while the tiles have their
    # core width at least.
    head = min(free * stretch[0] // sum(stretch), free - sum(core[i] for i in tiles))
    widths = [max(head, minimum[0])] + [0] * len(tiles)
    rest = free - widths[0]
    # Each tile gets the part of its stretch. A tile whose part is less than its core width
    # gets its core width, and the other tiles divide the rest.
    todo = list(tiles)
    while todo:
        total = sum(stretch[i] for i in todo)
        small = [i for i in todo if rest * stretch[i] < core[i] * total]
        if not small or total <= 0:
            break
        for i in small:
            widths[i] = core[i]
            rest -= core[i]
            todo.remove(i)
    total = sum(stretch[i] for i in todo)
    left = rest
    for i in todo:
        widths[i] = rest * stretch[i] // total if total > 0 else rest // len(todo)
        left -= widths[i]
    if todo:
        widths[todo[-1]] += left  # the pixels of the rounding
    return widths


class ShotDataRow(QFrame):
    """The row of the five tiles and the result text."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.number: int | None = None
        self.entry: ShotDataEntry | None = None
        self._headline = ""
        layout = ShotRowLayout(self)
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
        layout.add(head, HEAD_STRETCH)
        self.tiles: dict[str, ShotTile] = {}
        for key in MAIN_WINDOW_KEYS:
            tile = ShotTile(key)
            self.tiles[key] = tile
            layout.add(tile, TILE_STRETCH[key])
        self.clear()
        self._reserve_height()

    @property
    def headline(self) -> str:
        """The result text of the row: the first line, with the reason of the second line."""
        return self._headline

    @property
    def pending(self) -> bool:
        return self.entry is not None and self.entry.pending

    @property
    def tiles_shown(self) -> bool:
        """False when the row shows a record without values: the tiles are hidden, and the
        result text and the reason use all the width of the row."""
        return not any(tile.isHidden() for tile in self.tiles.values())

    def _reserve_height(self) -> None:
        """Give the row one height for each state: the largest height that the tiles need.

        The height of a tile can change with its texts (without a value, with a measured
        value, with an estimated value and a low confidence). On the test platform without
        fonts the difference was 2 pixels, and the rows below moved. Thus the row measures
        these states one time and keeps the largest height."""
        samples: tuple[dict[str, Any] | None, ...] = (
            None,
            {"value": 1.0, "status": "measured", "confidence": 1.0, "method": "stereo"},
            {"value": 1.0, "status": "estimated", "confidence": 0.0, "method": "radius"},
        )
        layout = self.layout()
        height = 0
        for sample in samples:
            for key, tile in self.tiles.items():
                value = shot_value(key, sample)
                tile.show_value(value, value.info.short)
                tile.ensurePolished()
            layout.invalidate()
            height = max(height, layout.sizeHint().height())
        self.setFixedHeight(height)
        if self.number is not None and self.entry is not None:
            self.show_entry(self.number, self.entry)
        else:
            self.clear()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 (Qt name)
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange) and self.tiles:
            self._reserve_height()

    def clear(self) -> None:
        """No record: each value is ``-``."""
        self.number = None
        self.entry = None
        self._show(no_shot_data(), NO_RECORD_TEXT, "", style.MUTED)

    def show_entry(self, number: int, entry: ShotDataEntry) -> None:
        """Show the shot data of record ``number``.

        While the analysis runs, the tiles show ``-``: the tiles stay in the row from shot to
        shot. A record that has no result or a failed result, and thus no value, has no
        tiles: the reason uses all the width of the row (review R6). The height of the row
        does not change."""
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
        reason = data.result in (None, "failed")
        if data.error:
            # The reason is long: it goes in the second line. The tooltip gives all of it.
            headline = replace(data, error=None).headline
            detail = f"{detail}: {data.error}"
            self._show(data, headline, detail, colour, data.headline, reason=reason)
            return
        if entry.detail:
            detail += f", {entry.detail}"
        self._show(data, data.headline, detail, colour, reason=reason)

    def _show(
        self,
        data: ShotData,
        headline: str,
        detail: str,
        colour: str,
        tip: str = "",
        *,
        reason: bool = False,
    ) -> None:
        """``reason``: the record has no result or a failed result (not: no record, and not:
        the analysis runs)."""
        self._headline = tip or headline
        self.headline_label.setText(headline)
        self.headline_label.setStyleSheet(f"color: {colour};")
        self.headline_label.setToolTip(tip or headline)
        self.detail_label.setText(detail)
        self.detail_label.setToolTip(tip or detail)
        for key, tile in self.tiles.items():
            value = data.value(key)
            tile.show_value(value, value.info.short)
        # A reason replaces the tiles only when no tile has a value. A value with the status
        # "none" in a result that has other values shows "-" in its tile.
        no_value = not any(data.value(key).has_value for key in self.tiles)
        for tile in self.tiles.values():
            tile.setVisible(not (reason and no_value))

    def texts(self) -> dict[str, tuple[str, str, str, str]]:
        """For tests: the texts of each tile (``ShotTile.texts``)."""
        return {key: tile.texts() for key, tile in self.tiles.items()}
