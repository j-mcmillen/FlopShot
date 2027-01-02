"""The club panel of the play screen (design 10.1, issue #689): a small box beside the radar plot.

It shows the object ``club`` of the analysis result: the contact class ("Solid" or "Topped", always
an estimate), the attack angle with its mark, and a small side view. The side view has the ground,
the ball, the line of the ball at the vertical launch angle and the line of the club at the attack
angle. The angles are those of the values; the target is at the right. A line whose value is missing
is not there. Without a club track the panel tells it in neutral words.

The panel draws its texts itself, as the tiles of the shot data panel: a text that does not fit gets
smaller, then it ends with "...", and the tooltip has all of it.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPaintEvent, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget

from flopshot.dataset.shotdata import ESTIMATED, NONE, KeyInfo, ShotValue, value_of
from flopshot.ui.fit import shown_text, text_width
from flopshot.ui.shot_entry import ShotDataEntry
from flopshot.ui.shot_panel import (
    ANALYSIS_TEXT,
    DETAIL_COLOUR,
    DIM_NUMBER,
    DIM_TEXT,
    MARK_COLOURS,
    NAME_COLOUR,
    NO_SHOT_TEXT,
    NOT_AVAILABLE,
    SMALL_NAME_PX,
    STATUS_COLOURS,
    MarkSymbol,
    PaintedBox,
    draw_mark,
    pixel_font,
    uncertainty_text,
    value_symbol,
)

ATTACK = KeyInfo("attack_angle_deg", "Attack angle", "ATTACK", "°", 1)
HEIGHT = KeyInfo("height_at_impact_mm", "Height of the club", "HEIGHT", "mm", 0)
CONTACTS = {"solid": "Solid", "topped": "Topped"}

#: ``method`` of an angle that is not the angle at the impact (shot record format, section 12.4).
LAST_INTERVAL = "last_interval"
BEFORE_IMPACT = "before impact"
BEFORE_IMPACT_TIP = (
    "The attack angle is measured before the impact, between the last two club points. The club "
    "still turns up until the impact: the angle is usually too much down."
)
NO_TRACK_TEXT = "no club track"
NO_CONTACT_TEXT = "contact not known"
CONTACT_TIP = (
    "The contact is an estimate from the height of the club at the impact. The limit comes from 40 "
    "shots with a foam ball and one 6 iron."
)
POINT_TIP = (
    "The club point is a bright edge near the toe and the sole of the club, not the centre of the "
    "face."
)

#: (small, large), as in ``shot_panel``.
WORD_PX, LINE_PX = (20, 32), (13, 17)
LINE_MIN_PX = 9
#: The part of the width for the texts. The side view has the rest.
TEXT_PART = 0.54
#: The same minimum height as the radar plot beside it.
MIN_SIZE = QSize(140, 92)
GROUND_COLOUR, BALL_COLOUR, CLUB_COLOUR = "#5d6470", "#ffffff", "#35c4ff"


@dataclass(frozen=True, slots=True)
class ClubContent:
    """All that the panel shows. ``contact_word``: the large word, or the neutral text. ``attack``
    and ``launch``: the angles of the side view (degrees, positive up), or None."""

    contact_word: str
    contact_status: str = NONE
    attack_text: str = ""
    #: Below the angle: "before impact" for an angle that is not the angle at the impact.
    attack_note: str = ""
    attack_sigma: str = ""
    attack_mark: str = ""
    attack_status: str = NONE
    attack: float | None = None
    launch: float | None = None
    tip: str = ""


def angle_text(value: ShotValue) -> str:
    """``3.9° down``, ``1.2° up`` or ``0.0°``: words are easier to read than a sign."""
    assert value.value is not None
    text = f"{abs(value.value):.1f}"
    zero = float(text) == 0.0
    text += "°" if zero else "° up" if value.value > 0 else "° down"
    return text


def club_content(entry: ShotDataEntry | None) -> ClubContent:
    """The content for the shown record. None: no record yet."""
    if entry is None or entry.data is None:
        text = NO_SHOT_TEXT if entry is None else ANALYSIS_TEXT
        return ClubContent(text, tip=f"Club: {text}")
    launch = entry.data.value("vla_deg")
    ball = launch.value if launch.has_value else None
    club = entry.club
    if not isinstance(club, Mapping):
        # No result, or the result of an analysis that did not calculate these values.
        return ClubContent(NOT_AVAILABLE, launch=ball, tip=f"Club: {NOT_AVAILABLE}")
    attack = value_of(ATTACK, club.get(ATTACK.key))
    height = value_of(HEIGHT, club.get(HEIGHT.key))
    word = CONTACTS.get(str(club.get("contact")))
    if word is None and not attack.has_value:
        text = NO_TRACK_TEXT if not club.get("points") else NOT_AVAILABLE
        return ClubContent(text, launch=ball, tip=f"Club: {text}")
    tips = [f"Contact: {word}, {ESTIMATED}. {CONTACT_TIP}" if word else f"Club: {NO_CONTACT_TEXT}"]
    if height.has_value and height.value is not None:
        side = "above" if height.value >= 0 else "below"
        sigma = uncertainty_text(height)
        tips.append(
            f"At the impact the club point is {abs(height.value):.0f} mm {side} the centre of the "
            f"ball{f' ({sigma} mm)' if sigma else ''}. {POINT_TIP}"
        )
    content = ClubContent(
        word or NO_CONTACT_TEXT, ESTIMATED if word else NONE, launch=ball, tip="\n".join(tips)
    )
    if not attack.has_value:
        return content
    sigma, mark = uncertainty_text(attack), ", ".join(attack.marks)
    tips.append(f"{ATTACK.label}: {angle_text(attack)}, {mark} (method: {attack.method})")
    if attack.method == LAST_INTERVAL:
        tips.append(BEFORE_IMPACT_TIP)
    if sigma:
        tips.append(f"Uncertainty (1 sigma): {sigma} deg")
    return ClubContent(
        content.contact_word,
        content.contact_status,
        angle_text(attack),
        BEFORE_IMPACT if attack.method == LAST_INTERVAL else "",
        sigma,
        mark,
        attack.status,
        attack.value,
        ball,
        "\n".join(tips),
    )


@dataclass(frozen=True, slots=True)
class _Line:
    text: str
    font: QFont
    colour: str
    symbol: MarkSymbol = ""
    mark: bool = False

    @property
    def height(self) -> int:
        return QFontMetrics(self.font).height()

    @property
    def shift(self) -> int:
        """The space of the symbol before the text."""
        return round(self.font.pixelSize() * 1.3) if self.symbol else 0

    def width(self) -> int:
        return self.shift + text_width(QFontMetrics(self.font), self.text)


class ClubPanel(PaintedBox):
    """The contact class, the attack angle and the side view of the shown record."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.dimmed = False
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(MIN_SIZE)
        self.show_entry(None)

    def show_entry(self, entry: ShotDataEntry | None) -> None:
        self.content = content = club_content(entry)
        self.setToolTip(content.tip)
        angle = ", ".join(w for w in (content.attack_text, content.attack_note) if w)
        words = ("Club", content.contact_word, angle, content.attack_mark)
        self.setAccessibleName(" ".join(w for w in words if w))
        self.update()

    def set_dimmed(self, dimmed: bool) -> None:
        """A newer shot is in work: the values are not the values of that shot."""
        if dimmed != self.dimmed:
            self.dimmed = dimmed
            self.update()

    # ---- the texts

    def _text_area(self) -> QRect:
        inner = self._inner()
        return QRect(inner.x(), inner.y(), round(inner.width() * TEXT_PART), inner.height())

    def _fitted(self, text: str, px: int, width: int, **look: Any) -> QFont:
        """The font of ``px`` or smaller with which ``text`` fits in ``width``."""
        font = pixel_font(self, px, **look)
        while px > LINE_MIN_PX and text_width(QFontMetrics(font), text) > width:
            px -= 1
            font = pixel_font(self, px, **look)
        return font

    def _lines(self, part: float) -> list[_Line]:
        """The lines with ``part`` of the sizes of the design."""
        content, width = self.content, self._text_area().width()
        word_px = max(round(self._scaled(WORD_PX) * part), LINE_MIN_PX)
        line_px = max(round(self._scaled(LINE_PX) * part), LINE_MIN_PX)
        name_px = max(round(self._scaled(SMALL_NAME_PX) * part), LINE_MIN_PX)
        estimated = content.contact_status == ESTIMATED
        if not estimated:
            word_px = line_px  # a neutral text is not a value
        word = self._fitted(content.contact_word, word_px, width, bold=estimated, italic=estimated)
        colour = STATUS_COLOURS[ESTIMATED] if estimated else DETAIL_COLOUR
        lines = [
            _Line("CLUB", pixel_font(self, name_px, bold=True), NAME_COLOUR),
            _Line(content.contact_word, word, colour),
        ]

        def mark(text: str, status: str) -> _Line:
            symbol = value_symbol(status)
            room = width - round(line_px * 1.3)
            font = self._fitted(text, line_px, room)
            return _Line(text, font, MARK_COLOURS[status], symbol, True)

        if estimated:
            lines.append(mark(ESTIMATED, ESTIMATED))
        if content.attack_text:
            text = f"{content.attack_text}  {content.attack_sigma}".rstrip()
            look = {"bold": True, "italic": content.attack_status == ESTIMATED}
            if text_width(QFontMetrics(pixel_font(self, line_px, **look)), text) > width:
                text = content.attack_text  # the tooltip has the uncertainty
            font = self._fitted(text, line_px, width, **look)
            lines.append(_Line(text, font, STATUS_COLOURS[content.attack_status]))
            if content.attack_note:
                font = self._fitted(content.attack_note, line_px, width)
                lines.append(_Line(content.attack_note, font, DETAIL_COLOUR))
            lines.append(mark(content.attack_mark, content.attack_status))
        return lines

    def lines(self) -> list[_Line]:
        """The lines on the screen: with smaller letters when the box is low."""
        height = self._text_area().height()
        lines = self._lines(1.0)
        for percent in range(95, 35, -5):
            if sum(line.height for line in lines) <= height:
                break
            lines = self._lines(percent / 100)
        return lines

    def texts(self) -> list[str]:
        """For tests: the texts on the screen."""
        width = self._text_area().width()
        return [
            shown_text(QFontMetrics(line.font), line.text, width - line.shift)
            for line in self.lines()
        ]

    # ---- the side view

    def view_lines(self) -> tuple[QRectF, QPointF, float, dict[str, tuple[QPointF, QPointF]]]:
        """The area, the centre and the radius of the ball, and the start and the end of the lines
        ``"club"`` and ``"ball"``. The club comes from the left to the ball."""
        inner = QRectF(self._inner())
        left = inner.x() + inner.width() * TEXT_PART + 4
        area = QRectF(left, inner.y(), max(inner.right() - left, 1.0), inner.height())
        radius = max(min(area.width(), area.height()) * 0.07, 3.0)
        centre = QPointF(area.center().x(), area.y() + 0.6 * area.height())
        content = self.content
        out: dict[str, tuple[QPointF, QPointF]] = {}
        for name, angle, side in (("club", content.attack, -1), ("ball", content.launch, 1)):
            if angle is None:
                continue
            # The unit vector away from the ball, with y down.
            x = side * math.cos(math.radians(angle))
            y = -side * math.sin(math.radians(angle))
            room = [area.width() / 2]
            if abs(x) > 1e-6:
                room.append((area.width() / 2) / abs(x))
            if abs(y) > 1e-6:
                edge = centre.y() - area.top() if y < 0 else area.bottom() - centre.y()
                room.append(edge / abs(y))
            far, near = min(room), 1.5 * radius
            points = [QPointF(centre.x() + d * x, centre.y() + d * y) for d in (near, far)]
            out[name] = (points[1], points[0]) if name == "club" else (points[0], points[1])
        return area, centre, radius, out

    def _arrow(self, painter: QPainter, start: QPointF, end: QPointF, colour: str) -> None:
        angle = math.atan2(end.y() - start.y(), end.x() - start.x())
        size = self._scaled((6, 9))
        painter.setPen(QPen(QColor(colour), 2))
        painter.drawLine(start, end)
        tip = [end]
        for turn in (2.65, -2.65):
            tip.append(
                QPointF(
                    end.x() + size * math.cos(angle + turn), end.y() + size * math.sin(angle + turn)
                )
            )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(colour))
        painter.drawPolygon(QPolygonF(tip))

    def _draw_view(self, painter: QPainter) -> None:
        area, centre, radius, lines = self.view_lines()
        ground = centre.y() + radius
        painter.setPen(QPen(QColor(GROUND_COLOUR), 2))
        painter.drawLine(QPointF(area.left(), ground), QPointF(area.right(), ground))
        if "ball" in lines:
            self._arrow(painter, *lines["ball"], BALL_COLOUR)
        if "club" in lines:
            self._arrow(painter, *lines["club"], CLUB_COLOUR)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(BALL_COLOUR))
        painter.drawEllipse(centre, radius, radius)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt name)
        painter = QPainter(self)
        self._box(painter, False)
        area = self._text_area()
        y = area.y()
        for index, line in enumerate(self.lines()):
            if y + line.height > area.bottom() + 2:
                break  # the tooltip has all the texts
            if index:  # the name of the box is never dim
                dim = DIM_TEXT if line.mark else DIM_NUMBER
                painter.setOpacity(dim if self.dimmed else 1.0)
            if line.symbol:
                size = line.font.pixelSize() * 0.95
                place = QRectF(area.x(), y + (line.height - size) / 2, size, size)
                draw_mark(painter, line.symbol, place, QColor(line.colour))
            painter.setFont(line.font)
            painter.setPen(QColor(line.colour))
            width = area.width() - line.shift
            text = shown_text(QFontMetrics(line.font), line.text, width)
            place_text = QRect(area.x() + line.shift, y, width, line.height)
            painter.drawText(place_text, Qt.AlignmentFlag.AlignLeft, text)
            y += line.height
        painter.setOpacity(DIM_NUMBER if self.dimmed else 1.0)
        self._draw_view(painter)


__all__ = ["ClubContent", "ClubPanel", "angle_text", "club_content"]
