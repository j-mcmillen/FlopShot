"""The shot data panel of the play screen (design 10.1, issue #576).

Six large tiles in two rows show the values of the live analysis: BALL SPEED, LAUNCH and DIRECTION,
then CLUB SPEED, SPIN and SPIN AXIS. A second, lower row shows the SMASH FACTOR, which this module
calculates, and, while the OpenGolfSim output is on, the tile CARRY. That tile shows no number until
the carry is checked with the real program (``SHOW_OPENGOLFSIM_CARRY``).

Each tile has its name and its unit above the number. Below the number it has a mark in words with
a symbol, and at the right the uncertainty (1 sigma) and, for a speed, the value in m/s. A value
that is "estimated" differs from a value that is "measured" in the words, the symbol, the colour
and the italic letters. A value with a low confidence also has a broken border. A missing value
has a dash and "not available", with the reason only when the data of the window proves it
(``shot_entry.missing_reason``).

A record without any value has no tiles: the panel shows the reason in large letters.

The tiles draw their texts themselves. Thus the numbers get as large as the space permits, and the
minimum size of the panel never depends on the texts. When the space is small, the texts below the
number use more lines and then smaller letters. A text that is not complete ends with "...", and
the tooltip of the tile always gives all of it.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPaintEvent,
    QPen,
    QResizeEvent,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from flopshot.dataset.shotdata import (
    BOUNCED_REASON,
    ESTIMATED,
    LOW_CONFIDENCE_TEXT,
    MEASURED,
    MPS_PER_MPH,
    NO_VALUE_TEXT,
    NONE,
    ShotData,
    ShotValue,
    no_shot_data,
)
from flopshot.output.sendstate import RecordSend
from flopshot.ui import style
from flopshot.ui.fit import shown_text, text_width, wrap_words
from flopshot.ui.shot_entry import ShotDataEntry, missing_reason
from flopshot.ui.top_bar import scaled

#: The main tiles, row by row: the key and the name.
MAIN_TILES: tuple[tuple[tuple[str, str], ...], ...] = (
    (("ball_speed_mps", "BALL SPEED"), ("vla_deg", "LAUNCH"), ("hla_deg", "DIRECTION")),
    (("club_speed_mps", "CLUB SPEED"), ("spin_rate_rpm", "SPIN"), ("spin_axis_deg", "SPIN AXIS")),
)
#: The unit in words: "deg" is easier to read than a small degree sign.
UNITS = {"mph": "mph", "°": "deg", "rpm": "rpm"}
SMASH, CARRY = "smash_factor", "carry"

NO_SHOT_TEXT = "no shot yet"
ANALYSIS_TEXT = "analysis..."
NOT_AVAILABLE = "not available"
SMASH_MARK = "calculated: ball speed / club speed"
SMASH_REASON = "needs two measured speeds"
#: The switch of the number in the tile CARRY. The owner decides it (30 December 2026: off). Before
#: it changes to True, one real result line of OpenGolfSim must confirm the form of the result and
#: the unit of the carry (issue #435; docs/opengolfsim-output.md, section 2.1). The owner then also
#: decides the unit that the tile shows. While it is False, the tile never shows a number.
SHOW_OPENGOLFSIM_CARRY = False
#: Short, because the tile is small. ``CARRY_TIP`` (the tooltip) gives all of it.
CARRY_REASON = "not checked with OpenGolfSim yet"
CARRY_TIP = (
    "The carry that OpenGolfSim sends back is not checked with the real program yet: neither the "
    "form of the result nor the unit. Thus the app does not show it. Issue #435 has this check."
)
#: Neutral: the app does not know which of the reasons of ``NO_CARRY_TIP`` (the tooltip) applies.
NO_CARRY = "no carry from OpenGolfSim for this shot"
NO_CARRY_TIP = (
    "Carry: no carry from OpenGolfSim for this shot. Possible reasons: the shot was not sent; the "
    "result did not come yet; the result does not have the values of the shot; two shots have the "
    "same values; the carry is not between 0 and 1000."
)
#: The help pages of OpenGolfSim tell the metre. Nobody checked it with the real program
#: (docs/opengolfsim-output.md, section 2.1), thus the tile does not convert the number.
CARRY_UNIT = "m"
CARRY_MARK = f"{CARRY_UNIT}, from OpenGolfSim"
M_PER_YD = 0.9144

#: The colour of an estimated number and of its mark: orange, with a good contrast on the panel.
ESTIMATED_COLOUR = "#ff9a3d"
STATUS_COLOURS = {MEASURED: style.TEXT, ESTIMATED: ESTIMATED_COLOUR, NONE: style.DISABLED_TEXT}
MARK_COLOURS = {MEASURED: style.OK, ESTIMATED: ESTIMATED_COLOUR, NONE: "#a4a9b2"}
DETAIL_COLOUR = "#a4a9b2"
NAME_COLOUR = "#c3c7ce"

#: (small, large): the sizes (px) at a width of 1366 and of 1920 (``top_bar.scaled``). The width is
#: ``space_width``: in a low window it is smaller than the width of the window.
NUMBER_PX = (72, 108)
NAME_PX = (14, 19)
FOOT_PX = (13, 16)
SMALL_NAME_PX = (12, 15)
SMALL_NUMBER_PX = (26, 40)
SMALL_HEIGHT = (46, 70)
GAP_PX = (5, 8)
PAD_X, PAD_Y = (8, 14), (4, 7)
#: The letters below the number do not get smaller than this. The number gives way before them.
FOOT_MIN_PX = 10
NUMBER_MIN_PX = 16
#: The smallest letters of the name and of the unit, and the space between them.
HEAD_MIN_PX, HEAD_GAP_PX = 9, 8
#: The part of the size of a number that its digits need as height, with a small space.
DIGIT_PART = 0.84
#: The letter R or L after the number, and the space before it.
SIDE_PART, SIDE_GAP = 0.55, 0.1
MIN_TILE = QSize(120, 66)
DIM_NUMBER, DIM_TEXT = 0.42, 0.65
DETAIL_GAP = "   "

MarkSymbol = Literal["", "check", "about"]


@dataclass(frozen=True, slots=True)
class TileContent:
    """All the texts of a tile. ``side``: the letter after the number. ``detail``: the uncertainty,
    at the right below the number. ``second``: the value in m/s, beside the unit."""

    name: str
    unit: str = ""
    number: str = NO_VALUE_TEXT
    side: str = ""
    mark: str = ""
    detail: str = ""
    status: str = NONE
    low_confidence: bool = False
    symbol: MarkSymbol = ""
    tip: str = ""
    second: str = ""

    @property
    def details(self) -> str:
        return DETAIL_GAP.join(t for t in (self.detail, self.second) if t)


def space_width(widget: QWidget) -> int:
    """The width for ``top_bar.scaled``: the ``space_width`` of the column that has the widget
    (``play_screen.ShotColumn``: it also counts the height), else the width of the window."""
    parent: QWidget | None = widget
    while parent is not None:
        width = getattr(parent, "space_width", 0)
        if width:
            return int(width)
        parent = parent.parentWidget()
    return widget.window().width()


def not_available(reason: str) -> str:
    return f"{NOT_AVAILABLE}: {reason}" if reason else NOT_AVAILABLE


def uncertainty_text(value: ShotValue) -> str:
    """``± 0.4``: the uncertainty (1 sigma) in the unit of the number, or ``""``. An uncertainty
    that rounds to zero shows as ``± <0.1``: a value is never exact."""
    sigma = value.uncertainty
    if not value.has_value or sigma is None or sigma <= 0:
        return ""
    if value.second_text:  # a speed: the file has m/s, the number is in mph
        sigma /= MPS_PER_MPH
    text = f"{sigma:.{value.info.digits}f}"
    if float(text) == 0.0:
        text = f"<{10**-value.info.digits:g}"
    return f"± {text}"


def value_symbol(status: str) -> MarkSymbol:
    if status == MEASURED:
        return "check"
    return "about" if status == ESTIMATED else ""


def value_content(name: str, value: ShotValue, reason: str = "") -> TileContent:
    """The tile of a value of the analysis. ``reason``: why the value is missing, if known."""
    unit = UNITS[value.info.unit]
    if not value.has_value:
        mark = not_available(reason)
        return TileContent(name, unit, mark=mark, tip=f"{value.info.label}: {mark}")
    number, _, side = value.text.partition(" ")
    sigma = uncertainty_text(value)
    tip = f"{value.info.label}: {value.line}"
    if value.method:
        tip += f" (method: {value.method})"
    if sigma:
        tip += f"\nUncertainty (1 sigma): {sigma} {unit}"
    return TileContent(
        name,
        unit,
        number,
        side,
        ", ".join(value.marks),
        sigma,
        value.status,
        value.low_confidence,
        value_symbol(value.status),
        tip,
        value.second_text,
    )


def smash_content(data: ShotData) -> TileContent:
    """Ball speed / club speed. Only two measured speeds give a number (owner decision D5). A ball
    speed after a bounce on the mat gives none (issue #627): it is not the speed at the club."""
    name = "SMASH FACTOR"
    ball, club = data.value("ball_speed_mps"), data.value("club_speed_mps")
    measured = ball.status == MEASURED and club.status == MEASURED
    if data.bounced or not measured or not ball.value or not club.value or club.value <= 0:
        mark = not_available(BOUNCED_REASON if data.bounced else SMASH_REASON)
        return TileContent(name, mark=mark, tip=f"Smash factor: {mark}")
    low = ball.low_confidence or club.low_confidence
    mark = f"{SMASH_MARK}, {LOW_CONFIDENCE_TEXT}" if low else SMASH_MARK
    number = f"{ball.value / club.value:.2f}"
    return TileContent(
        name,
        number=number,
        mark=mark,
        status=MEASURED,
        low_confidence=low,
        tip=f"Smash factor: {number}, {mark}",
    )


def carry_content(carry: float | None = None) -> TileContent:
    """The carry that OpenGolfSim calculated for the shown record (``RecordSend.carry_m``), as
    OpenGolfSim sent it. None: the app has no carry that belongs to this record with certainty.
    While ``SHOW_OPENGOLFSIM_CARRY`` is False, the content is the same for each carry: no number."""
    if not SHOW_OPENGOLFSIM_CARRY:
        mark = not_available(CARRY_REASON)
        return TileContent("CARRY", mark=mark, tip=f"Carry: {NOT_AVAILABLE}. {CARRY_TIP}")
    if carry is None:
        return TileContent("CARRY", CARRY_UNIT, mark=NO_CARRY, tip=NO_CARRY_TIP)
    tip = (
        f"Carry: {carry:.2f}, from OpenGolfSim. This is the number as OpenGolfSim sent it. The "
        "help pages of OpenGolfSim tell that the unit is the metre. This is not checked with the "
        f"real program. If it is metres, it is {carry / M_PER_YD:.0f} yd. OpenGolfSim calculated "
        "the carry with the values that the app sent for this shot. The app did not measure it."
    )
    return TileContent(
        "CARRY", CARRY_UNIT, f"{carry:.0f}", mark=CARRY_MARK, status=MEASURED, tip=tip
    )


def pixel_font(
    widget: QWidget, pixels: float, *, bold: bool = False, italic: bool = False
) -> QFont:
    font = QFont(widget.font())
    font.setPixelSize(max(round(pixels), 1))
    font.setBold(bold)
    font.setItalic(italic)
    return font


def draw_mark(painter: QPainter, symbol: MarkSymbol, rect: QRectF, colour: QColor) -> None:
    """The symbol before the words, as lines (no font has to have it): a check for a measured
    value, two waves ("about") for an estimated value."""
    painter.save()
    painter.translate(rect.topLeft())
    painter.scale(rect.width() / 10, rect.height() / 10)
    pen = QPen(colour, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if symbol == "check":
        painter.drawPolyline([QPointF(1, 5.5), QPointF(3.8, 8.2), QPointF(9, 2)])
    elif symbol == "about":
        for y in (3.4, 7.0):
            path = QPainterPath(QPointF(1, y + 0.7))
            path.cubicTo(3, y - 2.4, 6.5, y + 2.6, 9, y - 0.7)
            painter.drawPath(path)
    painter.restore()


class PaintedBox(QWidget):
    """A box of the panel that draws its texts. It never takes the focus of the keyboard."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)

    def _scaled(self, sizes: tuple[int, int]) -> int:
        return scaled(sizes, space_width(self))

    def _inner(self) -> QRect:
        x, y = self._scaled(PAD_X), self._scaled(PAD_Y)
        return self.rect().adjusted(x, y, -x, -y)

    def _box(self, painter: QPainter, broken: bool, dimmed: bool = False) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(style.NEUTRAL), 1)
        if broken:
            colour = QColor(ESTIMATED_COLOUR)
            colour.setAlphaF(DIM_NUMBER if dimmed else 1.0)
            pen = QPen(colour, 2)
            pen.setStyle(Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.setBrush(QColor(style.PANEL))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 5, 5)


@dataclass(frozen=True, slots=True)
class FootLayout:
    """The lines below the number: ``mark`` lines from the left, and the detail at the right of
    the last line, or in a line of its own (``detail_line``)."""

    px: int
    mark: tuple[str, ...]
    detail: str
    detail_line: bool

    @property
    def count(self) -> int:
        return len(self.mark) + self.detail_line

    @property
    def text(self) -> str:
        return DETAIL_GAP.join(t for t in (" ".join(self.mark), self.detail) if t)


class ShotTile(PaintedBox):
    """One of the six main values."""

    def __init__(self, key: str, content: TileContent, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.key = key
        self.content = content
        self.dimmed = False
        #: The panel gives the size of the numbers (px) and the height of their box: the same for
        #: the tiles of a row.
        self.number_px = NUMBER_PX[0]
        self.box_height = 0

    def show_content(self, content: TileContent, dimmed: bool) -> None:
        self.content, self.dimmed = content, dimmed
        self.setToolTip(content.tip)
        self.setAccessibleName(
            " ".join(t for t in (content.name, content.number, content.side, content.mark) if t)
        )
        self.update()

    # ---- the sizes

    def _name_height(self) -> int:
        return QFontMetrics(pixel_font(self, self._scaled(NAME_PX), bold=True)).height()

    def unit_text(self) -> str:
        """The unit, with the value in m/s when the line of the name has the space for it. If not,
        that value is below the number."""
        content = self.content
        if content.second:
            text = f"{content.unit} ({content.second})"
            name = QFontMetrics(pixel_font(self, self._scaled(NAME_PX), bold=True))
            unit = QFontMetrics(pixel_font(self, self._scaled(NAME_PX)))
            used = text_width(name, content.name) + HEAD_GAP_PX + text_width(unit, text)
            if used <= self._inner().width():
                return text
        return content.unit

    def head(self) -> tuple[int, str, str]:
        """The line above the number: the size of its letters (px), the name and the unit. The unit
        is always complete: a number without its unit is not a value. In a narrow tile the letters
        get smaller first, then the name ends with "..."."""
        width, unit = self._inner().width(), self.unit_text()
        name, rest, size = self.content.name, 0, self._scaled(NAME_PX)
        for px in range(size, HEAD_MIN_PX - 1, -1):
            size = px
            rest = width - text_width(QFontMetrics(pixel_font(self, px)), unit) - HEAD_GAP_PX
            if text_width(QFontMetrics(pixel_font(self, px, bold=True)), name) <= rest:
                return px, name, unit
        fm = QFontMetrics(pixel_font(self, size, bold=True))
        return size, shown_text(fm, name, rest), unit

    def _detail(self) -> str:
        """The text at the right below the number."""
        content = self.content
        return content.details if self.unit_text() == content.unit else content.detail

    def _symbol_width(self, px: int) -> int:
        return round(px * 1.3) if self.content.symbol else 0

    def _foot(self, px: int) -> FootLayout:
        """The complete texts with letters of ``px``, in the fewest lines."""
        width, content = self._inner().width(), self.content
        fm = QFontMetrics(pixel_font(self, px, bold=bool(content.symbol)))
        small = QFontMetrics(pixel_font(self, px))
        first = self._symbol_width(px)
        lines = wrap_words(fm, content.mark, width - first)
        detail = self._detail()
        if not detail:
            return FootLayout(px, tuple(lines), "", False)
        used = first + fm.horizontalAdvance(lines[-1]) if lines else 0
        fits = used + px + small.horizontalAdvance(detail) <= width
        return FootLayout(px, tuple(lines), detail, bool(lines) and not fits)

    def _foot_fits(self, foot: FootLayout) -> bool:
        """No word and no detail is wider than the tile."""
        width, content = self._inner().width(), self.content
        fm = QFontMetrics(pixel_font(self, foot.px, bold=bool(content.symbol)))
        small = QFontMetrics(pixel_font(self, foot.px))
        first = self._symbol_width(foot.px)
        return (
            all(first + fm.horizontalAdvance(line) <= width for line in foot.mark)
            and small.horizontalAdvance(foot.detail) <= width
        )

    def foot(self) -> FootLayout:
        """The lines below the number: one line with a little smaller letters is better than two
        lines. The number keeps ``NUMBER_MIN_PX``: when the tile is too low for all the lines, the
        letters get smaller, and at last the text ends with "..."."""
        size = self._scaled(FOOT_PX)
        near = max(round(0.85 * size), FOOT_MIN_PX)
        room = self._inner().height() - self._name_height() - round(NUMBER_MIN_PX * DIGIT_PART)
        best: FootLayout | None = None
        for count in (1, 2, 3, 4, 5):
            low = near if count < 3 else FOOT_MIN_PX
            for px in range(size, low - 1, -1):
                foot = self._foot(px)
                height = foot.count * QFontMetrics(pixel_font(self, px)).height()
                if foot.count <= count and height <= room and self._foot_fits(foot):
                    return foot
                best = foot
        assert best is not None
        fm = QFontMetrics(pixel_font(self, best.px, bold=bool(self.content.symbol)))
        lines = max(room // max(fm.height(), 1), 1)
        width = self._inner().width() - self._symbol_width(best.px)
        kept = list(best.mark[:lines])
        if len(best.mark) > lines:
            kept[-1] = shown_text(fm, " ".join(best.mark[lines - 1 :]), width)
        kept = [shown_text(fm, line, width) for line in kept]
        own = best.detail_line and len(kept) < lines
        detail = best.detail if own or not best.detail_line else ""
        return FootLayout(best.px, tuple(kept), detail, own)

    def _foot_height(self, foot: FootLayout) -> int:
        fm = QFontMetrics(pixel_font(self, foot.px, bold=True))
        return foot.count * fm.height()

    def free_height(self) -> int:
        """The height between the name and the texts below the number."""
        return self._inner().height() - self._name_height() - self._foot_height(self.foot())

    def _number_font(self, px: float) -> QFont:
        return pixel_font(self, px, bold=True, italic=self.content.status == ESTIMATED)

    def number_width(self, px: float) -> float:
        fm = QFontMetrics(self._number_font(px))
        width: float = fm.horizontalAdvance(self.content.number)
        if self.content.side:
            side = QFontMetrics(self._number_font(px * SIDE_PART))
            width += px * SIDE_GAP + side.horizontalAdvance(self.content.side)
        return width + (px * 0.08 if self.content.status == ESTIMATED else 0)

    def largest_number(self, limit: int) -> int:
        """The largest size (px), ``limit`` at most, with which the complete number fits."""
        width = self._inner().width()
        px = min(limit, int(self.free_height() / DIGIT_PART))
        while px > NUMBER_MIN_PX and self.number_width(px) > width:
            px -= 1
        return max(px, NUMBER_MIN_PX)

    # ---- the drawing

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt name)
        painter = QPainter(self)
        content, inner = self.content, self._inner()
        self._box(painter, content.low_confidence, self.dimmed)
        left, right = Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignRight
        middle = Qt.AlignmentFlag.AlignVCenter
        # The name and the unit.
        name_height = self._name_height()
        line = QRect(inner.x(), inner.y(), inner.width(), name_height)
        px, name, unit = self.head()
        painter.setFont(pixel_font(self, px, bold=True))
        painter.setPen(QColor(NAME_COLOUR))
        painter.drawText(line, left | middle, name)
        painter.setFont(pixel_font(self, px))
        painter.setPen(QColor(DETAIL_COLOUR))
        painter.drawText(line, right | middle, unit)
        # The number.
        painter.setOpacity(DIM_NUMBER if self.dimmed else 1.0)
        box = QRect(inner.x(), inner.y() + name_height, inner.width(), self.box_height)
        colour = QColor(STATUS_COLOURS[content.status])
        painter.setPen(colour)
        if content.number == NO_VALUE_TEXT:
            dash = QRectF(box.x() + 2, box.center().y() - 2, self._scaled((22, 34)), 6)
            painter.fillRect(dash, colour)
        else:
            font = self._number_font(self.number_px)
            fm = QFontMetrics(font)
            digits = fm.tightBoundingRect("0123456789")
            base = box.y() + (box.height() - digits.height()) / 2 - digits.top()
            painter.setFont(font)
            painter.drawText(QPointF(box.x(), base), content.number)
            if content.side:
                x = box.x() + fm.horizontalAdvance(content.number) + self.number_px * SIDE_GAP
                painter.setFont(self._number_font(self.number_px * SIDE_PART))
                painter.drawText(QPointF(x, base), content.side)
        # The mark and the detail.
        painter.setOpacity(DIM_TEXT if self.dimmed else 1.0)
        foot = self.foot()
        bold = pixel_font(self, foot.px, bold=bool(content.symbol))
        height = QFontMetrics(pixel_font(self, foot.px, bold=True)).height()
        y = inner.bottom() + 1 - foot.count * height
        shift = self._symbol_width(foot.px)
        colour = QColor(MARK_COLOURS[content.status])
        if content.symbol:
            size = foot.px * 0.95
            draw_mark(
                painter,
                content.symbol,
                QRectF(inner.x(), y + (height - size) / 2, size, size),
                colour,
            )
        painter.setPen(colour)
        painter.setFont(bold)
        for text in foot.mark:
            painter.drawText(QRect(inner.x() + shift, y, inner.width(), height), left, text)
            y += height
        if foot.detail:
            if not foot.detail_line:
                y -= height
            painter.setPen(QColor(DETAIL_COLOUR))
            painter.setFont(pixel_font(self, foot.px))
            painter.drawText(QRect(inner.x(), y, inner.width(), height), right, foot.detail)


class SmallTile(PaintedBox):
    """The smash factor or the carry: the name, and below it the number with the mark beside it."""

    def __init__(self, key: str, content: TileContent, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.key = key
        self.content = content
        self.dimmed = False

    show_content = ShotTile.show_content

    def _parts(self) -> tuple[QFont, QFont, int, list[str]]:
        """The font of the number, the font of the mark, the start of the mark (px from the left)
        and the lines of the mark. The complete number comes first."""
        inner, content = self._inner(), self.content
        name = QFontMetrics(pixel_font(self, self._scaled(SMALL_NAME_PX), bold=True)).height()
        height = inner.height() - name
        px = min(self._scaled(SMALL_NUMBER_PX), int(height / DIGIT_PART))
        number = pixel_font(self, px, bold=True)
        start = self._scaled((22, 34))
        if content.number != NO_VALUE_TEXT:
            start = QFontMetrics(number).horizontalAdvance(content.number)
            while start > inner.width() and px > NUMBER_MIN_PX:
                px -= 1
                number = pixel_font(self, px, bold=True)
                start = QFontMetrics(number).horizontalAdvance(content.number)
        start += self._scaled((8, 14))
        width = max(inner.width() - start, 1)
        lines: list[str] = []
        font = pixel_font(self, FOOT_MIN_PX)
        for size in range(self._scaled(FOOT_PX), FOOT_MIN_PX - 1, -1):
            font = pixel_font(self, size)
            fm = QFontMetrics(font)
            lines = wrap_words(fm, content.mark, width)
            if len(lines) * fm.height() <= height + 2 and all(
                fm.horizontalAdvance(line) <= width for line in lines
            ):
                return number, font, start, lines
        fm = QFontMetrics(font)
        count = max(height // fm.height(), 1)
        rest = " ".join(lines[count - 1 :])
        return number, font, start, [*lines[: count - 1], shown_text(fm, rest, width)]

    def shown_mark(self) -> str:
        """For tests: the words of the mark on the screen."""
        return " ".join(self._parts()[3])

    def number_fits(self) -> bool:
        number = self._parts()[0]
        return QFontMetrics(number).horizontalAdvance(self.content.number) <= self._inner().width()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt name)
        painter = QPainter(self)
        content, inner = self.content, self._inner()
        self._box(painter, content.low_confidence, self.dimmed)
        name = pixel_font(self, self._scaled(SMALL_NAME_PX), bold=True)
        fm = QFontMetrics(name)
        painter.setFont(name)
        painter.setPen(QColor(NAME_COLOUR))
        top = QRect(inner.x(), inner.y(), inner.width(), fm.height())
        painter.drawText(top, Qt.AlignmentFlag.AlignLeft, shown_text(fm, content.name, top.width()))
        number, font, start, lines = self._parts()
        box = inner.adjusted(0, fm.height(), 0, 0)
        colour = QColor(STATUS_COLOURS[content.status])
        painter.setOpacity(DIM_NUMBER if self.dimmed else 1.0)
        middle = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
        if content.number == NO_VALUE_TEXT:
            width = self._scaled((16, 24))
            painter.fillRect(QRectF(box.x() + 2, box.center().y() - 1, width, 4), colour)
        else:
            painter.setPen(colour)
            painter.setFont(number)
            painter.drawText(box, middle | Qt.TextFlag.TextDontClip, content.number)
        painter.setOpacity(DIM_TEXT if self.dimmed else 1.0)
        painter.setPen(QColor(DETAIL_COLOUR))
        painter.setFont(font)
        height = QFontMetrics(font).height()
        y = box.center().y() - len(lines) * height // 2 + 1
        for line in lines:
            area = QRect(box.x() + start, y, box.width() - start, height)
            painter.drawText(area, Qt.AlignmentFlag.AlignLeft, line)
            y += height


class ReasonBox(PaintedBox):
    """A record without any value: the result, and the reason in large letters."""

    HEAD_PX, REASON_PX = (30, 42), (20, 28)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.headline = self.reason = ""
        self.colour = style.TEXT
        self.dimmed = False

    def show_reason(self, headline: str, reason: str, colour: str, dimmed: bool) -> None:
        self.headline, self.reason = headline, reason
        self.colour, self.dimmed = colour, dimmed
        text = f"{headline}: {reason}" if reason else headline
        self.setToolTip(text)
        self.setAccessibleName(text)
        self.update()

    def reason_lines(self) -> tuple[int, list[str]]:
        """The size of the letters (px) and the lines. The letters are never smaller than the
        name of a tile."""
        inner = self._inner()
        head = QFontMetrics(pixel_font(self, self._scaled(self.HEAD_PX), bold=True)).height()
        room = inner.height() - head
        low = self._scaled(NAME_PX)
        fm, lines = QFontMetrics(pixel_font(self, low)), [""]
        for px in range(self._scaled(self.REASON_PX), low - 1, -1):
            fm = QFontMetrics(pixel_font(self, px))
            lines = wrap_words(fm, self.reason, inner.width())
            wide = any(fm.horizontalAdvance(line) > inner.width() for line in lines)
            if len(lines) * fm.height() <= room and not wide:
                return px, lines
        count = max(room // fm.height(), 1)
        rest = shown_text(fm, " ".join(lines[count - 1 :]), inner.width())
        kept = [shown_text(fm, line, inner.width()) for line in lines[: count - 1]]
        return low, [*kept, rest]

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt name)
        painter = QPainter(self)
        self._box(painter, False)
        inner = self._inner()
        head = pixel_font(self, self._scaled(self.HEAD_PX), bold=True)
        fm = QFontMetrics(head)
        px, lines = self.reason_lines()
        font = pixel_font(self, px)
        height = QFontMetrics(font).height()
        y = inner.y() + max((inner.height() - fm.height() - len(lines) * height) // 2, 0)
        painter.setOpacity(DIM_TEXT if self.dimmed else 1.0)
        painter.setFont(head)
        painter.setPen(QColor(self.colour))
        centre = Qt.AlignmentFlag.AlignHCenter
        area = QRect(inner.x(), y, inner.width(), fm.height())
        painter.drawText(area, centre, shown_text(fm, self.headline, inner.width()))
        painter.setFont(font)
        painter.setPen(QColor(style.TEXT))
        y += fm.height()
        for line in lines:
            painter.drawText(QRect(inner.x(), y, inner.width(), height), centre, line)
            y += height


class ShotPanel(QWidget):
    """The tiles, or the reason box, of the record that the window shows."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.number: int | None = None
        self.entry: ShotDataEntry | None = None
        self.ball: str | None = None
        self.dimmed = False
        self.carry_on = False
        #: The carry of each record that OpenGolfSim gave a proved result for.
        self.carries: dict[int, float] = {}
        self.reason_box = ReasonBox(self)
        self.tiles: dict[str, ShotTile] = {
            key: ShotTile(key, TileContent(name), self) for row in MAIN_TILES for key, name in row
        }
        self.small: dict[str, SmallTile] = {
            SMASH: SmallTile(SMASH, TileContent("SMASH FACTOR"), self),
            CARRY: SmallTile(CARRY, carry_content(), self),
        }
        self.clear()

    # ---- the content

    @property
    def pending(self) -> bool:
        return self.entry is not None and self.entry.pending

    @property
    def tiles_shown(self) -> bool:
        return self.reason_box.isHidden()

    def clear(self) -> None:
        """No record yet."""
        self.number = self.entry = self.ball = None
        self.carries = {}
        self.dimmed = False
        self._show()

    def show_entry(self, number: int, entry: ShotDataEntry, ball: str | None = None) -> None:
        """Show the shot data of record ``number``. ``ball``: the ball type of the record."""
        self.number, self.entry, self.ball = number, entry, ball
        self._show()

    def set_dimmed(self, dimmed: bool) -> None:
        """A newer shot is in work: the values are not the values of that shot."""
        if dimmed != self.dimmed:
            self.dimmed = dimmed
            self._show()

    def set_carry(self, on: bool) -> None:
        """The tile CARRY shows while the OpenGolfSim output is on."""
        if on != self.carry_on:
            self.carry_on = on
            self._show()

    def set_sends(self, sends: Iterable[RecordSend]) -> None:
        """The send states of the records: each has the carry of its own record."""
        carries = {s.record: s.carry_m for s in sends if s.carry_m is not None}
        if carries != self.carries:
            self.carries = carries
            self._show()

    def _show(self) -> None:
        entry = self.entry
        data = no_shot_data() if entry is None or entry.data is None else entry.data
        waiting = NO_SHOT_TEXT if entry is None else ANALYSIS_TEXT if entry.pending else ""
        for row in MAIN_TILES:
            for key, name in row:
                value = data.value(key)
                if waiting or entry is None:
                    unit = UNITS[value.info.unit]
                    tip = f"{value.info.label}: {waiting}"
                    content = TileContent(name, unit, mark=waiting, tip=tip)
                else:
                    content = value_content(name, value, missing_reason(entry, key, self.ball))
                self.tiles[key].show_content(content, self.dimmed)
        smash = smash_content(data)
        if waiting:
            smash = TileContent(smash.name, mark=waiting, tip=f"Smash factor: {waiting}")
        self.small[SMASH].show_content(smash, self.dimmed)
        carry = None if waiting or self.number is None else self.carries.get(self.number)
        self.small[CARRY].show_content(carry_content(carry), self.dimmed)
        # A result "ok" or "partial" keeps its tiles: each of them tells "not available".
        no_value = data.result in (None, "failed") and not any(v.has_value for v in data.values)
        no_value = no_value and not waiting
        if no_value:
            failed = data.result == "failed"
            colour = style.LEVEL_COLOURS["error"] if failed else style.TEXT
            head = "Shot data: failed" if failed else "No shot data"
            self.reason_box.show_reason(head, data.error or "", colour, self.dimmed)
        self.reason_box.setVisible(no_value)
        for tile in self.tiles.values():
            tile.setVisible(not no_value)
        self.small[SMASH].setVisible(not no_value)
        self.small[CARRY].setVisible(not no_value and self.carry_on)
        self._arrange()

    # ---- the sizes

    def _scaled(self, sizes: tuple[int, int]) -> int:
        return scaled(sizes, space_width(self))

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        """It does not depend on the texts, on the state or on the width of the window."""
        gap = GAP_PX[0]
        return QSize(
            3 * MIN_TILE.width() + 2 * gap, 2 * MIN_TILE.height() + SMALL_HEIGHT[0] + 2 * gap
        )

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        return QSize(self.minimumSizeHint().width(), self.design_height(space_width(self)))

    def design_height(self, width: int) -> int:
        """The height in which each number has the size of the design for ``width``
        (``space_width``), with one line below it."""

        def size(sizes: tuple[int, int]) -> int:
            return scaled(sizes, width)

        height = QFontMetrics(pixel_font(self, size(NAME_PX), bold=True)).height()
        height += QFontMetrics(pixel_font(self, size(FOOT_PX), bold=True)).height()
        height += round(size(NUMBER_PX) * DIGIT_PART) + 1 + 2 * size(PAD_Y)
        total = 2 * height + size(SMALL_HEIGHT) + 2 * size(GAP_PX)
        return max(total, self.minimumSizeHint().height())

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        self._arrange()

    def set_sizes(self) -> None:
        """The ``space_width`` changed."""
        self._arrange()

    def _arrange(self) -> None:
        """Put the tiles in their places, and give the numbers one size: the largest one with
        which each number is complete."""
        width, height, gap = self.width(), self.height(), self._scaled(GAP_PX)
        self.reason_box.setGeometry(self.rect())
        small = self._scaled(SMALL_HEIGHT)
        spare = height - self.minimumSizeHint().height()
        small = min(small, SMALL_HEIGHT[0] + max(spare, 0) // 4)
        tile_height = max((height - small - 2 * gap) // 2, 1)
        xs = [round(i * (width + gap) / 3) for i in range(4)]
        for r, row in enumerate(MAIN_TILES):
            for c, (key, _) in enumerate(row):
                y = r * (tile_height + gap)
                self.tiles[key].setGeometry(xs[c], y, xs[c + 1] - xs[c] - gap, tile_height)
        y = 2 * (tile_height + gap)
        half = (width - gap) // 2 if self.carry_on else width
        self.small[SMASH].setGeometry(0, y, half, height - y)
        self.small[CARRY].setGeometry(half + gap, y, max(width - half - gap, 0), height - y)
        limit = self._scaled(NUMBER_PX)
        numbers = [t for t in self.tiles.values() if t.content.number != NO_VALUE_TEXT]
        px = min((t.largest_number(limit) for t in numbers), default=limit)
        for row in MAIN_TILES:
            tiles = [self.tiles[key] for key, _ in row]
            box = (
                min(t.free_height() for t in tiles if t in numbers)
                if any(t in numbers for t in tiles)
                else min(t.free_height() for t in tiles)
            )
            for tile in tiles:
                tile.number_px, tile.box_height = px, max(box, 1)
                tile.update()

    # ---- for tests

    def texts(self) -> dict[str, tuple[str, str, str, str]]:
        """The number with its side, the unit, the detail and the mark of each tile that shows."""
        tiles: list[ShotTile | SmallTile] = [*self.tiles.values(), *self.small.values()]
        return {
            t.key: (
                f"{t.content.number} {t.content.side}".strip(),
                t.content.unit,
                t.content.details,
                t.content.mark,
            )
            for t in tiles
            if not t.isHidden()
        }
