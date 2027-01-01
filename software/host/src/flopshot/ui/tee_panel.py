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
- The arrow goes from the ball to the centre when the user must move the ball: the state of the tee
  is "outside" (then the placement help gives the direction too), and the offset is ``HINT_MIN_MM``
  or more. That is the limit of the words of the placement help. A ball in the zone gets no arrow,
  also not when it moves ("Keep the ball still"): the tee watcher accepts each position in the zone.

One camera is in the drawing: the first camera (A before B) that sees a ball. The placement help
gives the directions in the image of camera A too, thus the arrow and the words agree. When the
state comes from the other camera, the small line tells it.

The drawing never shows a ball as a present result without one: not for a status that is "stale" or
that has an old view (``VIEW_MAX_AGE_S``; the core keeps the last status after the end of the watch
frames), not after a problem of the tee watcher, and not when the tee watcher is off. Then the
outline of the zone is a line of dashes, with the state in words.

One old ball shows, in its own style (``_is_held``): while the ball gate is open, the controller
makes no watch frames, and the core keeps the status of the moment when the gate opened. The zone
and the ball of that moment are lines of dashes, the ball has no green, and the small line tells
"Ball seen when the gate opened.". It goes away when the gate closes, or when the core does not know
the gate.

The panel has not always the space for all the texts. The state is always complete. Then come the
lines that tell what the app did to the strobe, that a trigger starts a shot, and that the ball is
not a present one (``must_text``): the word gets smaller before such a line goes away. The small
line never has the words "off" and "safe" (the safety rules of the tee indicator).

The panel has no button, takes no keyboard focus and sends nothing.
"""

from __future__ import annotations

import math
import re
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
from flopshot.ui.fit import cut_lines, lines_width, text_width, wrap_words
from flopshot.ui.hit_state import sentence
from flopshot.ui.shot_panel import pixel_font
from flopshot.ui.tee_status import (
    DARK_TEXT,
    FAULT_DETAIL,
    FLASH_FAULT_TEXT,
    FRAMES_FAULT_TEXT,
    GATE_OPEN_DETAIL,
    GATE_OPEN_STALE_DETAIL,
    GATE_OPEN_TEXT,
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
#: The ball of the moment when the ball gate opened: not a colour of a present ball.
HELD_COLOUR = "#c3c7ce"
HELD_WORD = "earlier"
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
    OFF_DETAIL: "Set the tee zones on the page Tee zones.",
    GATE_OPEN_DETAIL: "",
    PLACED_NO_GATE_DETAIL: "",
}

FIRST_DETAILS = (GATE_OPEN_STALE_DETAIL, FAULT_DETAIL, WATCH_FLASH_DETAIL, WATCH_DARK_DETAIL)
HELD_TEXT = "Ball seen when the gate opened."
#: The end of a reason of the core (core/tee_fw.py) that tells what the app did to the strobe.
DID_NOT_ARM_TEXT = "The app did not arm."
#: The lines that come before the size of the word (``TeePanel._fit``).
MUST_DETAILS = (GATE_OPEN_STALE_DETAIL, FAULT_DETAIL)
#: The states with such a line: the panel has the space for them also at its minimum size.
MUST_STATES = (
    (FLASH_FAULT_TEXT, SMALL_DETAILS[FAULT_DETAIL]),
    (FRAMES_FAULT_TEXT, SMALL_DETAILS[FAULT_DETAIL]),
    (NO_IMAGE_TEXT, SMALL_DETAILS[GATE_OPEN_STALE_DETAIL]),
    (GATE_OPEN_TEXT, HELD_TEXT),
)
#: The small line in place of a reason of the core with one of ``REFUSED_WORDS``.
NOT_WATCHING_TEXT = "The app does not watch the tee."
REFUSED_WORDS = re.compile(r"\b(off|safe)\b", re.IGNORECASE)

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
DASHES = (3.0, 2.5)


@dataclass(frozen=True, slots=True)
class DrawnBall:
    """The ball in parts of the zone radius, from the centre of the zone. +x is right and +y is
    down in the image, as the arrow and the words of the placement help. ``held``: the ball of the
    moment when the ball gate opened, not a present one."""

    x: float
    y: float
    r: float
    state: str  # a key of ``BALL_WORDS``
    arrow: bool
    held: bool = False

    @property
    def word(self) -> str:
        return HELD_WORD if self.held else BALL_WORDS[self.state]

    @property
    def colour(self) -> str:
        if self.held:
            return HELD_COLOUR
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


def _is_held(event: Any, view: TeeIndicator) -> bool:
    """The gate is open now ("TEE READY": the strobe is armed or can be armed), the core knows this,
    and it keeps the status of the moment when the gate opened."""
    return (
        view.text == GATE_OPEN_TEXT
        and event.gate == "open"
        and getattr(event, "gate_known", True)
        and event.status.state == "placed"
    )


def _ball_of(view: Any, zone: Any, tee_state: str, held: bool) -> DrawnBall:
    ball = view.ball
    offset = max(round(abs(ball.dx_mm)), round(abs(ball.dy_mm)))  # as ``hints.move_hint``
    return DrawnBall(
        (ball.x - zone.cx) / zone.r,
        (ball.y - zone.cy) / zone.r,
        ball.r / zone.r,
        view.state,
        tee_state == "outside" and offset >= HINT_MIN_MM,
        held,
    )


def zones_in_use(event: Any | None) -> dict[Any, Any]:
    """The zones of ``TeeEvent.config``: the camera and its zone."""
    config = getattr(event, "config", None)
    return {c: z for c, z in (getattr(config, "zones", None) or {}).items() if z.r > 0}


def ball_views(
    event: Any | None, view: TeeIndicator, now_ns: int, *, held: bool = False
) -> dict[Any, Any]:
    """The ``TeeView`` with a ball of each camera that a drawing can show as a ball of now: not from
    a status without a result, not from a "stale" status, and not from a view that is older than
    ``VIEW_MAX_AGE_S``. ``held``: also an old view (``_is_held``). The page Setup uses it too
    (``ui/setup_pictures.py``)."""
    status = getattr(event, "status", None)
    if status is None or status.state == "stale" or view.text in NO_RESULT:
        return {}
    zones, now_s = zones_in_use(event), now_ns / S_NS
    return {
        camera: v
        for camera, v in sorted(status.views.items())
        if camera in zones
        and v.ball is not None
        and v.state in BALL_WORDS
        and all(math.isfinite(n) for n in (v.ball.x, v.ball.y, v.ball.r))
        and v.ball.r > 0
        and (held or now_s - v.t <= VIEW_MAX_AGE_S)
    }


def sketch(event: Any | None, view: TeeIndicator, now_ns: int) -> Sketch:
    """The drawing for the last ``TeeEvent`` and its indicator (the module text has the rules)."""
    words = EMPTY_WORDS.get(view.text, "no ball in view")
    config = getattr(event, "config", None)
    zones = zones_in_use(event)
    first = min(zones, default="")
    if config is not None and not zones and view.text not in (FLASH_FAULT_TEXT, FRAMES_FAULT_TEXT):
        return Sketch(words="no zone")  # also while the core tells "off" or no image
    if event is None or view.text in NO_RESULT:
        return Sketch("" if view.text in (OFF_TEXT, NO_ZONE_TEXT) else first, words=words)
    status = event.status
    if status is None or status.state == "stale":
        return Sketch(first, words="no result")
    now_s, held = now_ns / S_NS, _is_held(event, view)
    found = ball_views(event, view, now_ns, held=held)
    old = status.views and all(now_s - v.t > VIEW_MAX_AGE_S for v in status.views.values())
    if old and not (held and found):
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
    earlier = now_s - shown.t > VIEW_MAX_AGE_S
    ball = _ball_of(shown, zones[camera], status.state, earlier)
    return Sketch(camera, "dashes" if earlier else "solid", ball, other=other)


def reason_text(line: str, state: str) -> str:
    """A reason of the core for the small line: without a sentence that has "off" or "safe" (the
    tooltip has it). ``state``: the state text of the indicator."""
    parts = re.split(r"(?<=[.!?])\s+", sentence(line))
    good = " ".join(part for part in parts if not REFUSED_WORDS.search(part))
    return good or (NOT_WATCHING_TEXT if state == OFF_TEXT else "")


def must_text(view: TeeIndicator, held: bool = False) -> str:
    """The start of the small line that shows before the word gets its size (``MUST_DETAILS``).
    ``held``: the drawing shows the ball of the moment when the gate opened."""
    lines = [line for line in view.detail.split("\n") if line]
    texts = [HELD_TEXT] if held else []
    texts += [SMALL_DETAILS[detail] for detail in MUST_DETAILS if detail in lines]
    if any(DID_NOT_ARM_TEXT in line for line in lines):
        texts.append(DID_NOT_ARM_TEXT)
    return " ".join(texts)


def detail_text(view: TeeIndicator, other: str = "", held: bool = False) -> str:
    """The small line: ``must_text``, then ``other`` (the other camera), then the details in their
    sequence."""
    must = must_text(view, held)
    lines = [line for line in view.detail.replace(DID_NOT_ARM_TEXT, "").split("\n") if line]
    known = [(detail, text) for detail, text in SMALL_DETAILS.items() if detail in lines and text]
    first = [text for detail, text in known if detail in FIRST_DETAILS and text not in must]
    last = [text for detail, text in known if detail not in FIRST_DETAILS]
    # Between them: the reason of the core, and the time that the ball is still.
    rest = [reason_text(line, view.text) for line in lines if line not in SMALL_DETAILS]
    if any("page Tee zones" in line for line in rest):
        last = []  # the reason of the core tells the same
    return " ".join(t for t in (must, other, *first, *rest, *last) if t)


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
        self.has_title = True
        self._side = SKETCH_MIN
        self._least: tuple[object, int] | None = None  # ``_least_text_width`` and its key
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
        return detail_text(self.indicator, self.sketch.other, self.held)

    @property
    def held(self) -> bool:
        """The drawing shows the ball of the moment when the ball gate opened."""
        return self.sketch.ball is not None and self.sketch.ball.held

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
        before = self.indicator, self.small_text
        self.indicator, self.sketch = view, drawing
        if force or before != (view, self.small_text):
            held = HELD_TEXT if self.held else ""
            parts = (view.text, view.hint, held, drawing.other, view.detail)
            tip = "\n".join(t for t in parts if t)
            self.setToolTip(tip)
            self.setAccessibleName(tip)
            self._fit()
        self.update()

    # ---- the layout

    def _sketch_side(self) -> int:
        return self._side

    def _find_side(self) -> int:
        """The side of the drawing: the texts keep the width of the minimum size."""
        room = self.width() - 2 * PAD - GAP - self._least_text_width()
        height = self.height() - 2 * PAD
        return max(min(height, room, self.width() * 2 // 5, SKETCH_MAX), SKETCH_MIN)

    def _least_text_width(self) -> int:
        """Each state fits in three lines with the smallest letters. The result stays for the same
        font and screen: each new state asks for it."""
        font = pixel_font(self, WORD_MIN_PX, bold=True)
        key = (font.key(), self.logicalDpiX(), self.devicePixelRatioF())
        if self._least is None or self._least[0] != key:
            fm = QFontMetrics(font)
            self._least = key, max(lines_width(fm, text, 3) for text in STATE_TEXTS) + 2 * PAD
        return self._least[1]

    def _text_rect(self) -> QRect:
        left = PAD + self._sketch_side() + GAP
        return QRect(left, PAD, max(self.width() - left - PAD, 1), self.height() - 2 * PAD)

    def _metrics(self, pixels: int, bold: bool) -> QFontMetrics:
        return QFontMetrics(pixel_font(self, pixels, bold=bold))

    def _title_height(self) -> int:
        return self._metrics(self.small_px, True).height()

    def _fit(self) -> None:
        """The largest letters that show all the texts. The state is always complete. When the
        space is small, the small letters get smaller, then the word (to ``WORD_KEEP``), and then:

        1. The texts after ``must_text`` end with "...".
        2. The title goes away.
        3. The word gets smaller than ``WORD_KEEP``.
        4. The placement help ends with "...", and at last ``must_text``."""
        self._side = self._find_side()
        width = self.window().width()
        target, hint_px, small_px = (scaled(p, width) for p in (WORD_PX, HINT_PX, SMALL_PX))
        keep = max(round(target * WORD_KEEP), WORD_MIN_PX)
        sizes = [
            (max(hint_px - n, HINT_MIN_PX), max(small_px - n, SMALL_MIN_PX))
            for n in range(max(hint_px - HINT_MIN_PX, small_px - SMALL_MIN_PX) + 1)
        ]
        for word in range(target, keep - 1, -1):
            for hint, small in sizes:
                if self._try(word, hint, small, "all"):
                    return
        for words in (range(target, keep - 1, -1), range(keep - 1, WORD_MIN_PX - 1, -1)):
            for title in (True, False):
                for word in words:
                    if self._try(word, *sizes[-1], "must", title):
                        return
        self._try(WORD_MIN_PX, *sizes[-1], "what fits", False)

    def _try(
        self,
        word: int,
        hint: int,
        small: int,
        shows: Literal["all", "must", "what fits"],
        title: bool = True,
    ) -> bool:
        """Put the texts in lines with these sizes. False: they do not fit. ``shows``: "all" the
        texts, or the state, the placement help and ``must_text`` ("must")."""
        room = self._text_rect()
        width = room.width()
        fms = (self._metrics(word, True), self._metrics(hint, True), self._metrics(small, False))
        state = wrap_words(fms[0], self.indicator.text, width - 2 * PAD)  # in its background
        help_lines = wrap_words(fms[1], self.indicator.hint, width)
        rows = wrap_words(fms[2], self.small_text, width)
        first = must_text(self.indicator, self.held)
        first_rows = wrap_words(fms[2], first, width)
        must = len(first_rows)
        needed = len(rows) if shows == "all" else must
        free = room.height() - self._word_box(word, len(state))
        if title:
            free -= self._metrics(small, True).height()
        used = len(help_lines) * fms[1].height() + needed * fms[2].height()
        if shows != "what fits":
            parts = ((fms[1], help_lines), (fms[2], rows[:needed]))
            if (
                used > free
                or any(text_width(fms[0], t) > width - 2 * PAD for t in state)
                or any(text_width(fm, t) > width for fm, part in parts for t in part)
            ):
                return False
        else:  # the lines about the strobe come before the placement help
            left = max(free - min(must * fms[2].height(), free), 0)
            help_lines = cut_lines(fms[1], help_lines, left // fms[1].height(), width)
        free = max(free - len(help_lines) * fms[1].height(), 0)
        self.word_px, self.hint_px, self.small_px, self.has_title = word, hint, small, title
        self.word_lines, self.hint_lines = state, help_lines
        self.small_lines = cut_lines(fms[2], rows, free // fms[2].height(), width)
        if not " ".join(self.small_lines).startswith(first):  # no "..." in place of its last word
            self.small_lines = cut_lines(fms[2], first_rows, free // fms[2].height(), width)
        return True

    def _word_box(self, pixels: int, lines: int) -> int:
        """The height of the background of the state. The words have only capital letters."""
        return round(pixels * (1.02 * lines + 0.24))

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        self._fit()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        """It does not depend on the state: each state fits in three lines, and there is space for
        the word and for the lines of ``must_text``."""
        width = self._least_text_width()
        word, small = self._metrics(WORD_MIN_PX, True), self._metrics(SMALL_MIN_PX, False)
        heights = [
            self._word_box(WORD_MIN_PX, len(wrap_words(word, state, width - 2 * PAD)))
            + len(wrap_words(small, text, width)) * small.height()
            for state, text in MUST_STATES
        ]
        return QSize(2 * PAD + SKETCH_MIN + GAP + width, max(MIN_HEIGHT, max(heights) + 2 * PAD))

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
        if self.has_title:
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
            radius = min(radius, (half - 2 * line) / reach) if reach > 0 else radius
        solid = self.sketch.zone == "solid"
        pen = QPen(QColor(EMPTY_COLOUR if ball is None and not solid else ZONE_COLOUR), line)
        if not solid:
            pen.setDashPattern(DASHES)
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
        pen = QPen(colour, line)
        if ball.held:  # not the full circle of a present ball
            pen.setDashPattern(DASHES)
            fill.setAlphaF(0.0)
        painter.setPen(pen)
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
            if high and all(text_width(fm, t) <= width for t in texts):
                return pixels
        return 6

    def _paint_ball_word(self, painter: QPainter, box: QRectF, ball: DrawnBall) -> None:
        """The word is in the corner of the drawing that is the farthest from the ball."""
        pixels = self._word_font_px([ball.word], box.width() - 6, box.height() / 3)
        font = pixel_font(self, pixels, bold=True)
        fm = QFontMetrics(font)
        x = box.right() - 3 - text_width(fm, ball.word) if ball.x < 0 else box.left() + 3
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
            x = box.center().x() - text_width(fm, text) / 2
            painter.drawText(QPointF(x, y + fm.ascent()), text)
            y += fm.height()
