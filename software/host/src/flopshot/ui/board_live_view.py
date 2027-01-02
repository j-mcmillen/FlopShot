"""The live view of the calibration board on the page "Camera calibration" (issue #665;
software/docs/calibration.md section 5.5). ``ui/board_capture.py`` has the display that uses it.

This module draws a picture of a camera with the found board, the areas that have corners already
(``CameraState.cells``) and the box for the next pose (``BoardTarget``), and it gives the words for
the state of the automatic picture (``BoardLiveEvent``). All the values are those of the core:
nothing here decides if a pose is good, and nothing here sends a command.

**Left and right.** The core tells left and right of the picture. The cameras look at the user, thus
the right side of the picture is at the left of a person who looks at the unit (camera A is on the
right, seen from the front). The page shows each picture as a mirror, with the marks, and
``user_side`` exchanges the two words in the texts of the core that are about the place of the board
in the picture. Then the left side of the picture is the left side of the user. It knows these texts
by their forms (issue #668: codes from the core), and each other text stays as the core gives it:
"camera B is on the left side of camera A" must not change. No text is in the pictures of the core,
thus nothing in them is reversed except the printed board.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPen, QPixmap, QPolygonF

from flopshot.calibration.board_live import NO_PICTURE
from flopshot.calibration.board_target import DEFAULT_SIZE, BoardTarget
from flopshot.calibration.guidance import NOMINAL_FOCAL_PX
from flopshot.ui import style

S_NS = 1_000_000_000
#: No newer result for this time: the page tells the age of the picture, and the words of the
#: automatic picture do not show any more. The core gives 5 results or less each second, and none
#: during the bursts of a pose and its examination.
LIVE_OLD_NS = 2 * S_NS

MIRROR_TEXT = "The pictures are a mirror: your left is at the left."
HERE_TEXT = "Put the board here"
#: The large word for ``BoardLiveEvent.waits``, in the phase "move". The phase "wait" has its own.
HOLD = ("HOLD STILL", style.FAIL)
LIVE_WORDS: dict[str, tuple[str, str]] = {
    "board": ("SHOW THE BOARD", style.MISSED),
    "target": ("MOVE TO THE BOX", style.PASS),
    "still": HOLD,
    "same": ("MOVE", style.PASS),
    "time": HOLD,
    "now": HOLD,
}
TILT_WORD = ("TILT THE BOARD", style.PASS)

BOX, FOUND, GRID, DONE = "#3fd0e0", "#4cd27a", "#8a8f98", "#2fb35a"

# ---------------------------------------------------------------- the words

#: After an area of the picture, in a text that also shows without the pictures beside it.
MIRROR_NOTE = " (as in the mirror pictures)"
_SIDES = {"left": "right", "right": "left"}
_SIDE = re.compile(r"\b(left|right)\b")
_OF_PICTURE = re.compile(r"\b(at|to) the (left|right) of the picture\b")
_AREA = "(?:(?:top|bottom)(?: left| right)?|left|right|centre)"
_STEP = (
    "(?:up|down|to the (?:left|right) of the picture|nearer to the unit|farther away from the unit)"
)
#: ``guidance``, ``targets`` and ``calibrate``: the areas without corners.
_AREAS = re.compile(rf"\bshow the board in the {_AREA}(?:, {_AREA})* of the (?:image|picture)\b")
#: ``change_text`` and the tilt of ``BoardTarget.text``.
_MOVES = re.compile(rf"\b[Mm]ove the board {_STEP}(?: and {_STEP})*")
_EDGE = re.compile(r"\bits edge at the (?:left|right) of the picture farther away\b")


def user_side(text: str, note: str = "") -> str:
    """A text of the core with the left and the right of the user, only where it tells the place of
    the board in the picture (module text). ``note``: after the areas with another side."""

    def turned(found: re.Match[str]) -> str:
        return _OF_PICTURE.sub(r"\1 your \2", _SIDE.sub(lambda m: _SIDES[m[1]], found[0]))

    def area(found: re.Match[str]) -> str:
        new = turned(found)
        return new if new == found[0] else new + note

    return _EDGE.sub(turned, _MOVES.sub(turned, _AREAS.sub(area, text)))


def live_word(live: Any, change: Sequence[str]) -> tuple[str, str] | None:
    """The large word and its colour. ``change``: that of the camera of the target. None: the word
    of the phase."""
    if live.waits == "target" and change and all(c.startswith("tilt_") for c in change):
        return TILT_WORD
    return LIVE_WORDS.get(live.waits)


def sight_title(camera: str, sight: Any, now_ns: int) -> tuple[str, str]:
    """The line above a live picture, and its colour: the distance and the tilt of the core."""
    name = f"Camera {camera.upper()}"
    if sight is None:
        return name, ""
    if sight.reason == NO_PICTURE:
        return f"{name}: no light", style.WARNING
    age = 0 if sight.t_ns is None else now_ns - sight.t_ns
    if age > LIVE_OLD_NS:
        return f"{name}: picture of {age // S_NS} s ago", style.WARNING
    if not sight.found:
        return f"{name}: no board found", style.WARNING
    text = f"{name}: {sight.distance_m:.2f} m, tilt {sight.tilt_deg:.0f}\N{DEGREE SIGN}"
    if sight.reason is not None:  # "saturated": the core does not take a picture then
        return f"{text}, too bright", style.WARNING
    return text, FOUND


def needed_cells(state: Any) -> tuple[tuple[bool, ...], ...]:
    """The areas that the coverage needs (``CameraState.required``). Empty there: all of them."""
    return getattr(state, "required", ()) or tuple((True,) * len(row) for row in state.cells)


def areas_text(coverage: Mapping[str, Any]) -> str:
    """How many areas of the picture of each camera have corners."""
    parts = []
    for camera, state in sorted(coverage.items()):
        cells = [
            n
            for row, needed in zip(state.cells, needed_cells(state), strict=True)
            for n, wanted in zip(row, needed, strict=True)
            if wanted
        ]
        if cells:
            done = sum(n > 0 for n in cells)
            parts.append(f"camera {camera.upper()} {done} of {len(cells)}")
    return f"Areas with corners: {', '.join(parts)}." if parts else ""


# ---------------------------------------------------------------- the drawing


@dataclass(frozen=True, slots=True, eq=False)
class Marks:
    """What to draw on a picture. ``cells``: those of ``CameraState``. ``target``: only for its own
    camera. ``sight``: the found board of this picture, with ``in_target`` for the target with the
    number ``sight_target``: after a change of the target it is that of before."""

    cells: tuple[tuple[int, ...], ...] = ()
    target: BoardTarget | None = None
    sight: Any = None
    sight_target: int | None = None
    #: ``needed_cells``. Another area is below the mat: it gets no lines.
    needed: tuple[tuple[bool, ...], ...] = ()

    @property
    def empty(self) -> bool:
        return not self.cells and self.target is None

    @property
    def size(self) -> tuple[int, int]:
        """The size of the complete picture: the positions are in its pixels."""
        for item in (self.sight, self.target):
            if item is not None and item.width_px:
                return item.width_px, item.height_px
        return DEFAULT_SIZE


def box_points(target: BoardTarget) -> np.ndarray:
    """The four corners of the board in the target, with its tilt: the edge that is farther away is
    shorter. The same model as that of the core (the nominal lens), in pixels, shape (4, 2)."""
    x0, y0, x1, y1 = target.box_px
    points = np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]])
    if target.tilt == "any":
        return points
    centre = np.array(target.centre_px)
    middle = (np.array([target.width_px, target.height_px]) - 1) / 2
    plane = (points - centre) * target.distance_m / NOMINAL_FOCAL_PX  # m, on the board
    k = 1 if target.tilt in ("top_away", "bottom_away") else 0
    sign = 1 if target.tilt in ("top_away", "left_away") else -1
    angle = math.radians(target.tilt_deg)
    depth = target.distance_m - sign * plane[:, k] * math.sin(angle)
    plane[:, k] *= math.cos(angle)
    ray = (centre - middle) / NOMINAL_FOCAL_PX * target.distance_m
    return middle + NOMINAL_FOCAL_PX * (plane + ray) / depth[:, None]


def draw_picture(view: np.ndarray | None, marks: Marks, width: int, height: int) -> QPixmap | None:
    """The picture as a mirror with its marks, as large as possible in ``width`` x ``height``.
    ``view`` None: only the marks on black. None: there is nothing to draw."""
    if (view is None and marks.empty) or width < 8 or height < 8:
        return None
    import cv2  # the entry point has set the OpenCV environment before

    full_w, full_h = marks.size if view is None else (view.shape[1], view.shape[0])
    scale = min(width / full_w, height / full_h)
    w, h = max(1, round(full_w * scale)), max(1, round(full_h * scale))
    pixmap = QPixmap(w, h)
    pixmap.fill(QColor("#000000"))
    painter = QPainter(pixmap)
    try:
        if view is not None:
            # Two times faster than the smooth ``QImage.scaled`` (measured: 0.4 ms and 0.9 ms).
            small = cv2.resize(view, (w, h), interpolation=cv2.INTER_LINEAR)
            data = cv2.flip(small, 1)  # the mirror; the other threads run during the two calls
            image = QImage(data.data, w, h, data.strides[0], QImage.Format.Format_BGR888)
            painter.drawImage(0, 0, image)  # its pixels are those of ``data``
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        _Marker(painter, marks, w, h).draw()
    finally:
        painter.end()
    return pixmap


class _Marker:
    """Draws ``Marks``. ``at`` is the only place that makes the mirror for them."""

    def __init__(self, painter: QPainter, marks: Marks, width: int, height: int) -> None:
        self.painter, self.marks = painter, marks
        self.width, self.height = width, height
        self.unit = max(1.0, height / 200)  # the width of a line

    def at(self, point: Any) -> QPointF:
        full_w, full_h = self.marks.size
        x = (float(point[0]) + 0.5) / full_w * self.width
        return QPointF(self.width - x, (float(point[1]) + 0.5) / full_h * self.height)

    def draw(self) -> None:
        self._grid()
        target, sight = self.marks.target, self.marks.sight
        found = sight is not None and sight.found
        inside = target is not None and found and sight.in_target is True
        inside = inside and self.marks.sight_target == target.number
        if target is not None:
            self._box(target, inside, not found)
        if found:
            self._board(sight, inside)
            if target is not None and not inside:
                self._arrow(sight.outline_px.mean(axis=0), target)

    def _pen(self, colour: str, lines: float, dashed: bool = False) -> QPen:
        pen = QPen(QColor(colour), lines * self.unit)
        pen.setStyle(Qt.PenStyle.DashLine if dashed else Qt.PenStyle.SolidLine)
        return pen

    def _grid(self) -> None:
        """The areas: a green one with a mark has corners. The colour does not tell it alone."""
        painter, cells = self.painter, self.marks.cells
        if not cells:
            return
        rows, cols = len(cells), len(cells[0])
        step_x, step_y = self.width / cols, self.height / rows
        line = QColor(GRID)
        line.setAlpha(110)
        fill = QColor(DONE)
        fill.setAlpha(60)
        for row, counts in enumerate(cells):
            for col, count in enumerate(counts):
                if not count and self.marks.needed and not self.marks.needed[row][col]:
                    continue
                left = self.width - (col + 1) * step_x  # the mirror
                area = QRectF(left, row * step_y, step_x, step_y)
                if count:
                    painter.fillRect(area, fill)
                painter.setPen(QPen(line, 1))
                painter.drawRect(area)
                if count:
                    s = min(step_x, step_y) * 0.3
                    x, y = area.left() + 0.35 * s, area.top() + 0.9 * s
                    painter.setPen(self._pen(FOUND, 1.0))
                    painter.drawPolyline(
                        QPolygonF(
                            [
                                QPointF(x, y),
                                QPointF(x + 0.35 * s, y + 0.35 * s),
                                QPointF(x + s, y - 0.4 * s),
                            ]
                        )
                    )

    def _box(self, target: BoardTarget, inside: bool, words: bool) -> None:
        painter = self.painter
        shape = QPolygonF([self.at(p) for p in box_points(target)])
        colour = QColor(FOUND if inside else BOX)
        fill = QColor(colour)
        fill.setAlpha(50)
        painter.setPen(self._pen(colour.name(), 2.5, dashed=not inside))
        painter.setBrush(fill)
        painter.drawPolygon(shape)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if not words:
            return
        font = QFont(painter.font())
        font.setPixelSize(max(9, round(self.height * 0.075)))
        font.setBold(True)
        area = shape.boundingRect()
        if QFontMetrics(font).horizontalAdvance(HERE_TEXT) <= area.width() - 6:
            painter.setFont(font)
            painter.setPen(QColor("#ffffff"))
            painter.drawText(area, Qt.AlignmentFlag.AlignCenter, HERE_TEXT)

    def _board(self, sight: Any, inside: bool) -> None:
        painter = self.painter
        painter.setPen(self._pen(FOUND, 3.0 if inside else 1.8))
        painter.drawPolygon(QPolygonF([self.at(p) for p in sight.outline_px]))
        r = 1.2 * self.unit
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(FOUND))
        for point in sight.corners_px:
            painter.drawEllipse(self.at(point), r, r)
        painter.setBrush(Qt.BrushStyle.NoBrush)

    def _arrow(self, centre: Any, target: BoardTarget) -> None:
        """From the board to the box. Not for a short way: then the distance or the tilt is wrong,
        and the text tells it."""
        start, end = self.at(centre), self.at(target.centre_px)
        dx, dy = end.x() - start.x(), end.y() - start.y()
        length = math.hypot(dx, dy)
        if length < 0.12 * self.height:
            return
        ux, uy = dx / length, dy / length
        head = 7 * self.unit
        neck = QPointF(end.x() - ux * head, end.y() - uy * head)
        painter = self.painter
        painter.setPen(self._pen("#ffffff", 2.5))
        painter.drawLine(start, neck)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#ffffff"))
        side = QPointF(-uy * head * 0.7, ux * head * 0.7)
        painter.drawPolygon(QPolygonF([end, neck + side, neck - side]))
        painter.setBrush(Qt.BrushStyle.NoBrush)


__all__ = [
    "LIVE_OLD_NS",
    "MIRROR_NOTE",
    "MIRROR_TEXT",
    "Marks",
    "areas_text",
    "box_points",
    "draw_picture",
    "live_word",
    "needed_cells",
    "sight_title",
    "user_side",
]
