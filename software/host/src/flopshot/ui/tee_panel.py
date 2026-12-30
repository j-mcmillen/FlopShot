"""The tee panel of the play screen (design 10.1, issue #588): the drawing of the tee zone at the
left, and the state of the tee watcher in words at the right.

The words are the words, the colour and the rules of the tee indicator
(``tee_status.tee_indicator``): the state, then the placement help, then a small line with the
detail that is important now (``detail_text``). The tooltip has all the details.

The drawing is a schematic from the numbers of the last ``TeeEvent``. It is not a camera picture:

- The circle is the zone (``TeeEvent.config``) of one camera, with a cross at its centre.
- The ball is the ball of the ``TeeView`` of this camera (``TeeEvent.status``): its position and
  its size are to the scale of the zone. A word tells its state, thus no colour is alone: "still"
  (green), "moves" or "outside" (yellow).
- The arrow goes from the ball to the centre while the user places the ball: the state of the tee is
  "outside" or "moving", this camera does not see a still ball in the zone, and the offset is
  ``HINT_MIN_MM`` or more. That is the limit of the words of the placement help. A ball that is
  still in the zone gets no arrow: the tee watcher accepts each position in the zone.

One camera is in the drawing: the first camera (A before B) that sees a ball. The placement help
gives the directions in the image of camera A too, thus the arrow and the words agree. When the
state comes from the other camera, the small line tells it.

The drawing never shows a ball without a present result: not for a status that is "stale" or that
has an old view (``VIEW_MAX_AGE_S``; the core keeps the last status after the end of the watch
frames), not after a problem of the tee watcher, and not when the tee watcher is off. Then the
outline of the zone is a line of dashes, with the state in words.

The panel has no button, takes no keyboard focus and sends nothing.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Literal

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QFontMetrics,
    QPainter,
    QPaintEvent,
    QPen,
    QPolygonF,
    QResizeEvent,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from flopshot.teewatch.hints import HINT_MIN_MM
from flopshot.ui import style
from flopshot.ui.fit import lines_width, shown_text, wrap_words
from flopshot.ui.hit_state import sentence
from flopshot.ui.shot_panel import pixel_font
from flopshot.ui.tee_status import (
    DARK_TEXT,
    FAULT_DETAIL,
    FLASH_FAULT_TEXT,
    FRAMES_FAULT_TEXT,
    GATE_OPEN_DETAIL,
    GATE_OPEN_STALE_DETAIL,
    NO_BALL_TEXT,
    NO_IMAGE_TEXT,
    NO_ZONE_TEXT,
    OFF_DETAIL,
    OFF_TEXT,
    PLACED_DETAIL,
    PLACED_NO_GATE_DETAIL,
    SEVERAL_TEXT,
    STATE_TEXTS,
    WATCH_DARK_DETAIL,
    WATCH_FLASH_DETAIL,
    TeeIndicator,
    tee_indicator,
)
from flopshot.ui.tee_zone import STATE_WORDS
from flopshot.ui.top_bar import DARK_INK, LIGHT_COLOURS, scaled

#: A ball of a view that is older than this is not in the drawing. It is longer than each limit of
#: the core for a "stale" status (0.5 s, and 1 s between two watch flashes).
VIEW_MAX_AGE_S = 2.0
S_NS = 1_000_000_000

ZONE_COLOUR, CROSS_COLOUR, EMPTY_COLOUR = "#35c8e0", "#4a505b", "#8a8f98"
SKETCH_COLOUR = "#14161a"
STILL_COLOUR, MOVES_COLOUR = "#3cdc5a", "#ffc800"
#: The word at the ball for each state of a view with one ball.
BALL_WORDS = {"still": "still", "moving": "moves", "outside": "outside"}
#: The words in the empty zone for each state of the tee indicator without a ball in the drawing.
EMPTY_WORDS = {
    OFF_TEXT: "not watched",
    NO_ZONE_TEXT: "no zone",
    NO_IMAGE_TEXT: "no image",
    NO_BALL_TEXT: "no ball",
    SEVERAL_TEXT: "more than one ball",
    DARK_TEXT: "too dark",
    FLASH_FAULT_TEXT: "no result",
    FRAMES_FAULT_TEXT: "no result",
}
#: The states in which the tee watcher has no result: no ball, and an outline of dashes.
NO_RESULT = frozenset(
    {OFF_TEXT, NO_ZONE_TEXT, NO_IMAGE_TEXT, DARK_TEXT, FLASH_FAULT_TEXT, FRAMES_FAULT_TEXT}
)

#: The small line for the details of the indicator, the most important first. "": the state or the
#: placement help tells it. A detail that is not here shows as it is.
SMALL_DETAILS: dict[str, str] = {
    GATE_OPEN_STALE_DETAIL: "The ball gate is open: a trigger starts a shot.",
    FAULT_DETAIL: "The app sent stop. Look at the arm state.",
    WATCH_FLASH_DETAIL: "The watch frames have watch flashes.",
    WATCH_DARK_DETAIL: WATCH_DARK_DETAIL,
    PLACED_DETAIL: "The ball gate is not open.",
    OFF_DETAIL: "Set the tee zones in the setup preview.",
    GATE_OPEN_DETAIL: "",
    PLACED_NO_GATE_DETAIL: "",
}

FIRST_DETAILS = (GATE_OPEN_STALE_DETAIL, FAULT_DETAIL, WATCH_FLASH_DETAIL, WATCH_DARK_DETAIL)

#: (small, large): the letters (px) at a window width of 1366 and of 1920.
WORD_PX, HINT_PX, SMALL_PX = (22, 30), (14, 18), (12, 15)
WORD_MIN_PX, HINT_MIN_PX, SMALL_MIN_PX = 12, 11, 10
#: The word keeps this part of its size before the small line loses words.
WORD_KEEP = 0.8
SKETCH_MIN, SKETCH_MAX = 60, 220
MIN_HEIGHT = 72
PAD, GAP = 4, 8
#: The part of the drawing that the zone uses when the ball is in it.
ZONE_PART = 0.76


@dataclass(frozen=True, slots=True)
class DrawnBall:
    """The ball in parts of the zone radius, from the centre of the zone. +x is right and +y is
    down in the image, as the arrow and the words of the placement help."""

    x: float
    y: float
    r: float
    state: str  # a key of ``BALL_WORDS``
    arrow: bool

    @property
    def word(self) -> str:
        return BALL_WORDS[self.state]

    @property
    def colour(self) -> str:
        return STILL_COLOUR if self.state == "still" else MOVES_COLOUR


@dataclass(frozen=True, slots=True)
class Sketch:
    """What the drawing shows. ``camera``: the camera of the zone, or "". ``zone``: "solid" (the
    tee watcher has a result) or "dashes". ``words``: the state in the zone without a ball.
    ``other``: what the other camera sees when the state comes from it."""

    camera: str = ""
    zone: Literal["solid", "dashes"] = "dashes"
    ball: DrawnBall | None = None
    words: str = ""
    other: str = ""


def _ball_of(view: Any, zone: Any, tee_state: str) -> DrawnBall:
    ball = view.ball
    offset = max(round(abs(ball.dx_mm)), round(abs(ball.dy_mm)))  # as ``hints.move_hint``
    places = tee_state == "outside" or (tee_state == "moving" and view.state != "still")
    return DrawnBall(
        (ball.x - zone.cx) / zone.r,
        (ball.y - zone.cy) / zone.r,
        ball.r / zone.r,
        view.state,
        places and offset >= HINT_MIN_MM,
    )


def sketch(event: Any | None, view: TeeIndicator, now_ns: int) -> Sketch:
    """The drawing for the last ``TeeEvent`` and its indicator (the module text has the rules)."""
    words = EMPTY_WORDS.get(view.text, "no ball in view")
    config = getattr(event, "config", None)
    zones = {c: z for c, z in (getattr(config, "zones", None) or {}).items() if z.r > 0}
    first = min(zones, default="")
    if config is not None and not zones and view.text not in (FLASH_FAULT_TEXT, FRAMES_FAULT_TEXT):
        return Sketch(words="no zone")  # also while the core tells "off" or no image
    if event is None or view.text in NO_RESULT:
        return Sketch("" if view.text in (OFF_TEXT, NO_ZONE_TEXT) else first, words=words)
    status = event.status
    if status is None or status.state == "stale":
        return Sketch(first, words="no result")
    now_s = now_ns / S_NS
    found = {
        camera: v
        for camera, v in sorted(status.views.items())
        if camera in zones
        and v.ball is not None
        and v.state in BALL_WORDS
        and all(math.isfinite(n) for n in (v.ball.x, v.ball.y, v.ball.r))
        and now_s - v.t <= VIEW_MAX_AGE_S
    }
    old = status.views and all(now_s - v.t > VIEW_MAX_AGE_S for v in status.views.values())
    if old:
        return Sketch(first, words="no new image")
    if not found:
        return Sketch(first, "solid", words=words)
    camera, shown = next(iter(found.items()))
    other = next(
        (
            f"Camera {c.upper()}: {STATE_WORDS.get(v.state, v.state)}."
            for c, v in sorted(status.views.items())
            if c != camera and c in zones and v.state not in (shown.state, "still")
        ),
        "",
    )
    return Sketch(camera, "solid", _ball_of(shown, zones[camera], status.state), other=other)


def detail_text(view: TeeIndicator, other: str = "") -> str:
    """The small line: ``other`` (the other camera), then the details in their sequence."""
    lines = [line for line in view.detail.split("\n") if line]
    known = [(detail, text) for detail, text in SMALL_DETAILS.items() if detail in lines and text]
    first = [text for detail, text in known if detail in FIRST_DETAILS]
    last = [text for detail, text in known if detail not in FIRST_DETAILS]
    # Between them: the reason of the core, and the time that the ball is still.
    rest = [sentence(line) for line in lines if line not in SMALL_DETAILS]
    if any("setup preview" in line for line in rest):
        last = []  # the reason of the core tells the same
    return " ".join(t for t in (other, *first, *rest, *last) if t)


class TeePanel(QWidget):
    """The drawing and the words. ``state_text``, ``hint_text`` and ``detail``: the full texts of
    the tee indicator, also when the panel has no space for all of them."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.indicator = tee_indicator(None)
        self.sketch = Sketch()
        self.word_px, self.hint_px, self.small_px = WORD_PX[0], HINT_PX[0], SMALL_PX[0]
        self.word_lines: list[str] = []
        self.hint_lines: list[str] = []
        self.small_lines: list[str] = []
        self.show_tee(None, self.indicator, 0, force=True)

    # ---- the texts

    @property
    def state_text(self) -> str:
        return self.indicator.text

    @property
    def hint_text(self) -> str:
        return self.indicator.hint

    @property
    def small_text(self) -> str:
        return detail_text(self.indicator, self.sketch.other)

    @property
    def title(self) -> str:
        """Which camera the drawing is for."""
        return f"TEE   camera {self.sketch.camera.upper()}" if self.sketch.camera else "TEE"

    def show_tee(
        self, event: Any | None, view: TeeIndicator, now_ns: int, *, force: bool = False
    ) -> None:
        """The last ``TeeEvent`` and its indicator. The window calls this at each event and at each
        tick of the countdown: a view gets old without an event."""
        drawing = sketch(event, view, now_ns)
        if (view, drawing) == (self.indicator, self.sketch) and not force:
            return
        texts = force or view != self.indicator or drawing.other != self.sketch.other
        self.indicator, self.sketch = view, drawing
        if texts:
            tip = "\n".join(t for t in (view.text, view.hint, drawing.other, view.detail) if t)
            self.setToolTip(tip)
            self.setAccessibleName(tip)
            self._fit()
        self.update()

    # ---- the layout

    def _sketch_side(self) -> int:
        height = self.height() - 2 * PAD
        return max(min(height, self.width() * 2 // 5, SKETCH_MAX), SKETCH_MIN)

    def _text_rect(self) -> QRect:
        left = PAD + self._sketch_side() + GAP
        return QRect(left, PAD, max(self.width() - left - PAD, 1), self.height() - 2 * PAD)

    def _metrics(self, pixels: int, bold: bool) -> QFontMetrics:
        return QFontMetrics(pixel_font(self, pixels, bold=bold))

    def _title_height(self) -> int:
        return self._metrics(self.small_px, True).height()

    def _fit(self) -> None:
        """The largest letters that show all the texts. The state is always complete. When the
        space is small, first the small letters get smaller, then the word (to ``WORD_KEEP``),
        then the small line and at last the placement help end with "..."."""
        width = self.window().width()
        target, hint_px, small_px = (scaled(p, width) for p in (WORD_PX, HINT_PX, SMALL_PX))
        keep = max(round(target * WORD_KEEP), WORD_MIN_PX)
        sizes = [
            (max(hint_px - n, HINT_MIN_PX), max(small_px - n, SMALL_MIN_PX))
            for n in range(max(hint_px - HINT_MIN_PX, small_px - SMALL_MIN_PX) + 1)
        ]
        for words in range(target, keep - 1, -1):
            for hint, small in sizes:
                if self._try(words, hint, small, cut=False):
                    return
        for words in range(target, WORD_MIN_PX - 1, -1):
            if self._try(words, *sizes[-1], cut=True):
                return
        self._try(WORD_MIN_PX, *sizes[-1], cut=True, always=True)

    def _try(self, word: int, hint: int, small: int, *, cut: bool, always: bool = False) -> bool:
        """Put the texts in lines with these sizes. False: they do not fit. ``cut``: the small line
        can lose words."""
        room = self._text_rect()
        fms = (self._metrics(word, True), self._metrics(hint, True), self._metrics(small, False))
        inner = room.width() - 2 * PAD  # the word is on a background with its colour
        lines = (
            wrap_words(fms[0], self.indicator.text, inner),
            wrap_words(fms[1], self.indicator.hint, room.width()),
            wrap_words(fms[2], self.small_text, room.width()),
        )
        fits = all(fms[0].horizontalAdvance(t) <= inner for t in lines[0])
        free = room.height() - self._metrics(small, True).height()
        free -= self._word_box(word, len(lines[0]))
        rows = max(free // fms[1].height(), 0)
        wide = any(
            fm.horizontalAdvance(t) > room.width()
            for fm, part in zip(fms[1:], lines[1:], strict=True)
            for t in part
        )
        used = len(lines[1]) * fms[1].height()
        small_rows = max((free - used) // fms[2].height(), 0)
        if not cut and (wide or not fits or used > free or small_rows < len(lines[2])):
            return False
        if cut and not always and (not fits or free < 0 or rows < len(lines[1])):
            return False
        self.word_px, self.hint_px, self.small_px = word, hint, small
        self.word_lines = lines[0]
        self.hint_lines = _cut(fms[1], lines[1], rows, room.width())
        self.small_lines = _cut(fms[2], lines[2], small_rows, room.width())
        return True

    def _word_box(self, pixels: int, lines: int) -> int:
        """The height of the background of the state. The words have only capital letters."""
        return round(pixels * (1.02 * lines + 0.24))

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        self._fit()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        """It does not depend on the state: each state fits in three lines."""
        fm = self._metrics(WORD_MIN_PX, True)
        widest = max(lines_width(fm, text, 3) for text in STATE_TEXTS)
        return QSize(PAD + SKETCH_MIN + GAP + widest + 3 * PAD, MIN_HEIGHT)

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        return QSize(260, 120)

    # ---- the painting

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt name)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(style.PANEL))
        side = self._sketch_side()
        top = (self.height() - side) / 2
        self._paint_sketch(painter, QRectF(PAD, top, side, side))
        self._paint_texts(painter)
        painter.end()

    def _paint_texts(self, painter: QPainter) -> None:
        room = self._text_rect()
        y = float(room.top())
        y = self._paint_lines(painter, [self.title], self.small_px, True, "#a4a9b2", y)
        background = QColor(self.indicator.colour)
        box = QRectF(room.left(), y, room.width(), self._word_box(self.word_px, 0))
        box.setHeight(self._word_box(self.word_px, len(self.word_lines)))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(background)
        painter.drawRoundedRect(box, 4, 4)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        ink = DARK_INK if self.indicator.colour in LIGHT_COLOURS else "#ffffff"
        font = pixel_font(self, self.word_px, bold=True)
        painter.setFont(font)
        painter.setPen(QColor(ink))
        step = 1.02 * self.word_px
        capitals = QFontMetrics(font).capHeight()
        base = y + 0.12 * self.word_px + (step + capitals) / 2
        for text in self.word_lines:
            painter.drawText(QPointF(room.left() + PAD, base), text)
            base += step
        y = box.bottom()
        y = self._paint_lines(painter, self.hint_lines, self.hint_px, True, style.TEXT, y)
        self._paint_lines(painter, self.small_lines, self.small_px, False, "#a4a9b2", y)

    def _paint_lines(
        self, painter: QPainter, lines: list[str], pixels: int, bold: bool, colour: str, y: float
    ) -> float:
        font = pixel_font(self, pixels, bold=bold)
        fm = QFontMetrics(font)
        painter.setFont(font)
        painter.setPen(QColor(colour))
        for text in lines:
            painter.drawText(QPointF(self._text_rect().left(), y + fm.ascent()), text)
            y += fm.height()
        return y

    def _paint_sketch(self, painter: QPainter, box: QRectF) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(SKETCH_COLOUR))
        painter.drawRoundedRect(box, 6, 6)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        centre, half = box.center(), box.width() / 2
        line = max(box.width() / 45, 1.5)
        ball = self.sketch.ball
        radius = half * ZONE_PART
        if ball is not None:  # all of the ball is in the drawing, and the scale is one scale
            reach = max(abs(ball.x), abs(ball.y)) + ball.r
            radius = min(radius, (half - 2 * line) / reach)
        solid = self.sketch.zone == "solid"
        pen = QPen(QColor(ZONE_COLOUR if solid else EMPTY_COLOUR), line)
        if not solid:
            pen.setDashPattern([3, 2.5])
        painter.setPen(pen)
        painter.drawEllipse(centre, radius, radius)
        if ball is None:
            self._paint_words(painter, box, 2 * radius - 4 * line)
            return
        painter.setPen(QPen(QColor(CROSS_COLOUR if ball.r > 0.5 else EMPTY_COLOUR), line / 2))
        painter.drawLine(QPointF(centre.x() - radius, centre.y()), centre + QPointF(radius, 0))
        painter.drawLine(QPointF(centre.x(), centre.y() - radius), centre + QPointF(0, radius))
        place = centre + QPointF(ball.x * radius, ball.y * radius)
        colour = QColor(ball.colour)
        fill = QColor(colour)
        fill.setAlphaF(0.35)
        painter.setPen(QPen(colour, line))
        painter.setBrush(fill)
        size = max(ball.r * radius, 2.0)
        painter.drawEllipse(place, size, size)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if ball.arrow:
            self._paint_arrow(painter, place, centre, line)
        self._paint_ball_word(painter, box, ball)

    @staticmethod
    def _paint_arrow(painter: QPainter, start: QPointF, end: QPointF, line: float) -> None:
        """From the centre of the ball to the centre of the zone."""
        dx, dy = end.x() - start.x(), end.y() - start.y()
        length = math.hypot(dx, dy)
        if length < 1:
            return
        ux, uy = dx / length, dy / length
        head = min(4.5 * line, 0.8 * length)
        base = QPointF(end.x() - ux * head, end.y() - uy * head)
        white = QColor("#ffffff")
        painter.setPen(QPen(white, line))
        painter.drawLine(start, base)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(white)
        wide = 0.5 * head
        side = QPointF(-uy * wide, ux * wide)
        painter.drawPolygon(QPolygonF([end, base + side, base - side]))
        painter.setBrush(Qt.BrushStyle.NoBrush)

    def _word_font_px(self, texts: list[str], width: float, height: float) -> int:
        """The largest letters for the words in the drawing, 14 px at most."""
        for pixels in range(max(min(14, self.small_px + 1), 7), 6, -1):
            fm = self._metrics(pixels, True)
            high = len(texts) * fm.height() <= height
            if high and all(fm.horizontalAdvance(t) <= width for t in texts):
                return pixels
        return 6

    def _paint_ball_word(self, painter: QPainter, box: QRectF, ball: DrawnBall) -> None:
        """The word is in the corner of the drawing that is the farthest from the ball."""
        pixels = self._word_font_px([ball.word], box.width() - 6, box.height() / 3)
        font = pixel_font(self, pixels, bold=True)
        fm = QFontMetrics(font)
        x = box.right() - 3 - fm.horizontalAdvance(ball.word) if ball.x < 0 else box.left() + 3
        y = box.bottom() - 2 - fm.descent() if ball.y <= 0 else box.top() + 1 + fm.ascent()
        painter.setFont(font)
        painter.setPen(QColor(ball.colour))
        painter.drawText(QPointF(x, y), ball.word)

    def _paint_words(self, painter: QPainter, box: QRectF, width: float) -> None:
        texts = self.sketch.words.split()
        if len(texts) > 3:  # "more than one ball"
            texts = [" ".join(texts[:2]), " ".join(texts[2:])]
        pixels = self._word_font_px(texts, width, width)
        font = pixel_font(self, pixels, bold=True)
        fm = QFontMetrics(font)
        painter.setFont(font)
        painter.setPen(QColor(EMPTY_COLOUR))
        y = box.center().y() - len(texts) * fm.height() / 2
        for text in texts:
            x = box.center().x() - fm.horizontalAdvance(text) / 2
            painter.drawText(QPointF(x, y + fm.ascent()), text)
            y += fm.height()


def _cut(fm: QFontMetrics, lines: list[str], rows: int, width: int) -> list[str]:
    """``rows`` lines at most. The last one ends with "..." when the text is longer."""
    if len(lines) > rows:
        lines = [*lines[: rows - 1], " ".join(lines[rows - 1 :])] if rows else []
    return [shown_text(fm, text, width) for text in lines]
