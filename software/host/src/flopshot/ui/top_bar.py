"""The top bar of the main window (design 10.1, issue #554).

``TopBar`` has three parts, from left to right:

- ``HitStateBanner``: one large word that tells if a hit is recorded now, and the next action
  (``ui/hit_state.py`` calculates it). Its button opens a window, or does the function of key M
  after a blocked trigger; it never arms, stops or triggers.
- ``ConnectionMarks``: the controller, camera A, camera B, the free disk space, the calibration
  and the link to OpenGolfSim (issue #425). A device that is not connected has the button
  "Connect" (``Reconnect``). The tee indicator is not here: it is in the tee panel
  (``ui/tee_panel.py``).
- ``SafetyBlock``: the arm state with its time (``status.arm_view``: the rules are there), the
  time as a bar, the time that remains for automatic extensions, and the buttons Ready and Stop
  of the main window. When the link is lost while the strobe is, or can be, armed, the block
  tells in a visible line that the app cannot stop the strobe. After the end of a session whose
  stop was not confirmed, the line tells that the app cannot send stop.

The word and the arm text get larger with the width of the window. The minimum size does not
depend on the width: the window fits a 1366 x 768 screen.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any, cast

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt, Signal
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
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from flopshot.output.sendstate import LinkState
from flopshot.ui import style
from flopshot.ui.fit import (
    ELIDE_SLACK,
    ELLIPSIS,
    ElidedButton,
    ElidedLabel,
    PriorityRow,
    shown_text,
    text_width,
    two_line_width,
    wrap_words,
)
from flopshot.ui.hit_state import HitInputs, HitState, Symbol, hit_state
from flopshot.ui.status import (
    LINK_LOST_DETAIL,
    NO_SESSION_TEXT,
    OPENGOLFSIM_BADGES,
    OPENGOLFSIM_CAPTURE_TIP,
    OPENGOLFSIM_OFF_TIP,
    ArmBadge,
    arm_view,
    auto_text,
    badge,
    calibration_text,
    camera_text,
    can_be_armed,
    disk_min_text,
    disk_text,
    link_text,
    link_tooltip,
    opengolfsim_text,
    set_badge,
)
from flopshot.ui.stop_path import NO_SESSION_STOP_TEXT

#: The two window widths of the design (px). Between them the sizes change in proportion.
SMALL_WIDTH, LARGE_WIDTH = 1366, 1920
#: The minimum height of the bar (px), also in the smallest window.
BAR_MIN_HEIGHT = 88
#: (small, large): the height of the bar when the window has the space for it, the word, the next
#: action and the arm text (px).
BAR_HEIGHT = (104, 150)
WORD_PX = (46, 64)
ACTION_PX = (18, 26)
ARM_PX = (24, 34)
#: (small, large): the width that the banner gets before the marks (px).
BANNER_WIDTH = (580, 800)
#: The word gets smaller only when the banner is too narrow for it.
WORD_MIN_PX = 12
SYMBOL_MIN_PX = 30
ACTION_MIN_PX = 12
#: The second line, in parts of the size of the next action.
DETAIL_PART = 0.8
LOST_PX = (11, 16)  # the smallest and the largest size of the line about the lost link
#: The line after the end of a session whose stop was not confirmed. Without a session the app
#: sends no command at all (``AppProxy.command``), thus Stop does nothing, with or without a link.
#: The arm text above the line gives the end of the arm time.
NO_SESSION_LOST_TEXT = f"{NO_SESSION_STOP_TEXT} Keep away from the emitters."
LOST_TEXTS = (LINK_LOST_DETAIL, NO_SESSION_LOST_TEXT)
MARK_POINTS = 10
#: The space between two values of a result (``values_text``).
GAP = "   "
BUTTON_POINTS = 14  # Ready and Stop
#: Stop is the easiest control to hit: two times as high as Ready. The minimum heights, and
#: (small, large) the width of the two buttons (px).
READY_MIN_PX, STOP_MIN_PX = 26, 52
BUTTON_WIDTH = (150, 210)
SAFETY_WIDTH = (460, 620)

DARK_INK = "#16181c"
#: The backgrounds that need dark letters.
LIGHT_COLOURS = frozenset({style.MISSED, style.WARNING})

ACTION_BUTTONS: dict[str, tuple[str, str]] = {
    "start_session": ("Start a session...", "Open the window for a new session"),
    "calibration": ("Calibration...", "Open the calibration window"),
    "tee_zones": ("Setup preview...", "Open the setup preview: set the tee zones there"),
    "missed": ("M  Record it as a missed shot", "Record a missed shot now (key M)"),
}
#: A second text for a banner that is too narrow for the first one.
SHORT_BUTTONS = {"missed": "M  Missed shot"}
#: The widest words of the hit state: the banner has a minimum width for each of them.
WIDEST_WORDS = ("TEE NOT WATCHED", "NOT CALIBRATED", "NOT CONNECTED", "RESULT #0000")


def scaled(sizes: tuple[int, int], window_width: int) -> int:
    """The size for this width of the window."""
    part = (window_width - SMALL_WIDTH) / (LARGE_WIDTH - SMALL_WIDTH)
    return round(sizes[0] + (sizes[1] - sizes[0]) * min(max(part, 0.0), 1.0))


def _pixel_font(widget: QWidget, pixels: int, bold: bool = True) -> QFont:
    font = QFont(widget.font())
    font.setPixelSize(pixels)
    font.setBold(bold)
    return font


def _wrap(fm: QFontMetrics, text: str, width: int) -> list[str]:
    """As ``wrap_words``, but the values of a result (with gaps of three spaces between them)
    keep their gaps, and a line does not end in a value: "2.7 deg" without its "R" is wrong."""
    values = text.split(GAP) if text else []
    if any(fm.horizontalAdvance(value) > width for value in values):
        return wrap_words(fm, text, width)
    lines: list[str] = []
    for value in values:
        if lines and fm.horizontalAdvance(f"{lines[-1]}{GAP}{value}") <= width:
            lines[-1] = f"{lines[-1]}{GAP}{value}"
        else:
            lines.append(value)
    return lines


# ---------------------------------------------------------------- the symbols


def draw_symbol(painter: QPainter, symbol: Symbol, rect: QRectF, colour: QColor) -> None:
    """Draw ``symbol`` with lines (no font has to have it). Each state has another shape, thus
    the banner does not rely on a colour alone."""
    painter.save()
    painter.translate(rect.topLeft())
    painter.scale(rect.width() / 100, rect.height() / 100)
    pen = QPen(colour, 9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    def lines(*points: tuple[float, float]) -> None:
        painter.drawPolyline([QPointF(*p) for p in points])

    def dot(x: float, y: float, r: float) -> None:
        painter.setBrush(colour)
        painter.drawEllipse(QPointF(x, y), r, r)
        painter.setBrush(Qt.BrushStyle.NoBrush)

    ring = QRectF(8, 8, 84, 84)
    if symbol == "check":
        painter.drawEllipse(ring)
        lines((30, 52), (45, 67), (71, 36))
    elif symbol == "cross":
        painter.drawEllipse(ring)
        lines((35, 35), (65, 65))
        lines((65, 35), (35, 65))
    elif symbol == "pause":
        painter.drawEllipse(ring)
        lines((39, 34), (39, 66))
        lines((61, 34), (61, 66))
    elif symbol == "question":
        painter.drawEllipse(ring)
        path = QPainterPath(QPointF(37, 40))
        path.cubicTo(37, 22, 65, 22, 63, 42)
        path.cubicTo(62, 52, 50, 50, 50, 60)
        painter.drawPath(path)
        dot(50, 74, 2)
    elif symbol == "dots":
        painter.drawEllipse(ring)
        for x in (30, 50, 70):
            dot(x, 50, 3)
    elif symbol == "target":
        painter.drawEllipse(QRectF(22, 22, 56, 56))
        for a, b in (((50, 6), (50, 36)), ((50, 64), (50, 94))):
            lines(a, b)
            lines((a[1], a[0]), (b[1], b[0]))
    elif symbol == "alert":
        lines((50, 10), (94, 88), (6, 88), (50, 10))
        lines((50, 38), (50, 60))
        dot(50, 74, 2)
    elif symbol == "flag":
        lines((26, 94), (26, 10), (80, 28), (26, 48))
    elif symbol == "plug":
        lines((36, 8), (36, 30))
        lines((64, 8), (64, 30))
        lines((22, 32), (78, 32), (78, 50), (62, 68), (38, 68), (22, 50), (22, 32))
        lines((50, 70), (50, 94))
    elif symbol == "eye_off":
        path = QPainterPath(QPointF(6, 50))
        path.quadTo(50, 4, 94, 50)
        path.quadTo(50, 96, 6, 50)
        painter.drawPath(path)
        painter.drawEllipse(QPointF(50, 50), 12, 12)
        lines((16, 90), (84, 10))
    painter.restore()


# ---------------------------------------------------------------- the banner


class HitStateBanner(QWidget):
    """The hit state: the symbol, the large word, the next action and a smaller second line.

    The widget draws the texts itself: the word is never cut (it gets smaller in a narrow
    window), and the next action gets smaller letters, then more than one line, and at last an
    ellipsis. The tooltip gives all the texts.

    The texts have priority over the button: when they do not all fit beside it (also with the
    smallest letters), the button first gets its short text (``SHORT_BUTTONS``), then it hides and
    the texts get its space. The menus and the button bar have the same functions."""

    #: The action of the button (``HitState.button``). A click on the banner does nothing.
    action_requested = Signal(str)

    PAD = 10

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.state = HitState(*_EMPTY)
        self.window_width = SMALL_WIDTH
        self.button = QPushButton(self)
        self.button.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # Space never pushes a button
        self.button.setStyleSheet(
            f"QPushButton {{ background-color: #f2f2f2; color: {DARK_INK}; border-radius: 4px; "
            "padding: 4px 10px; } QPushButton:pressed { background-color: #b9b9b9; }"
        )
        self.button.clicked.connect(self._on_button)
        self.word_px = WORD_PX[0]
        self.action_px = ACTION_PX[0]
        self.action_lines: list[str] = []
        self.detail_lines: list[str] = []
        #: False when an ellipsis or a missing second line hides a part of the texts.
        self.complete = True
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        self.show_state(hit_state(HitInputs(0)))

    def show_state(self, state: HitState) -> None:
        if state == self.state:
            return  # the window calls this at each tick of the countdown
        self.state = state
        self.setToolTip(state.text)
        self.setAccessibleName(state.text)
        if state.button is not None:
            self.button.setToolTip(ACTION_BUTTONS[state.button][1])
        self._fit()

    def set_window_width(self, width: int) -> None:
        self.window_width = width
        self.updateGeometry()
        self._fit()

    def _on_button(self) -> None:
        if self.state.button is not None:
            self.action_requested.emit(self.state.button)

    def second_line(self) -> str:
        """The second line: the mark about the calibration first, then the detail."""
        mark = self.state.mark
        return "   ".join(t for t in (mark[:1].upper() + mark[1:], self.state.detail) if t)

    def shown_texts(self) -> str:
        """The word and the lines on the screen, in one text."""
        return " ".join([self.state.word, *self.action_lines, *self.detail_lines])

    # The layout of the texts ------------------------------------------------------------

    def _symbol_side(self) -> int:
        side = min(self.height() - 2 * self.PAD, round(1.1 * scaled(WORD_PX, self.window_width)))
        return min(side, max(self.width() // 8, SYMBOL_MIN_PX))

    def _text_left(self) -> int:
        return self.PAD + max(self._symbol_side(), 0) + self.PAD

    def _fit(self) -> None:
        """Calculate the font sizes and the lines for the size of the banner now."""
        width = self.width() - self._text_left() - self.PAD
        target = scaled(WORD_PX, self.window_width)
        self.word_px = WORD_MIN_PX
        for pixels in range(target, WORD_MIN_PX - 1, -1):
            fm = QFontMetrics(_pixel_font(self, pixels))
            if fm.horizontalAdvance(self.state.word) <= width:
                self.word_px = pixels
                break
        top = self._word_height() + self.PAD // 2
        height = self.height() - top - self.PAD // 2
        beside = False
        for text in self._button_texts():
            self.button.setText(text)
            self.button.setFont(_pixel_font(self, max(13, scaled((14, 18), self.window_width))))
            size = self.button.sizeHint()
            size.setHeight(max(min(size.height(), height), 0))
            self.button.setGeometry(
                self.width() - self.PAD - size.width(),
                self.height() - self.PAD // 2 - size.height(),
                size.width(),
                size.height(),
            )
            beside = self._fit_lines(width - size.width() - self.PAD, height)
            if beside:
                break
        self.button.setVisible(beside)
        if not beside:
            self._fit_lines(max(width, 1), height)
        self.update()

    def _button_texts(self) -> list[str]:
        """The texts of the button, the best one first."""
        button = self.state.button
        if button is None:
            return []
        short = SHORT_BUTTONS.get(button)
        return [ACTION_BUTTONS[button][0], *([short] if short else [])]

    def _word_height(self) -> int:
        """The height of the line of the word. The words have only capital letters and digits:
        the space for the tails of small letters is not necessary."""
        return round(self.word_px * 0.92)

    def _free_height(self) -> int:
        """The height that the texts do not use: they are in the middle of the banner."""
        large, small = self._line_fonts(self.action_px)
        used = self._word_height() + self.PAD
        used += len(self.action_lines) * large.height() + len(self.detail_lines) * small.height()
        return max(self.height() - used, 0)

    def _fit_lines(self, width: int, height: int) -> bool:
        """The largest letters that show all of the texts in this space. False: the space is too
        small, and the smallest letters show the start of the texts."""
        second = self.second_line()
        for pixels in range(scaled(ACTION_PX, self.window_width), ACTION_MIN_PX - 1, -1):
            large, small = self._line_fonts(pixels)
            action = _wrap(large, self.state.action, width)
            detail = _wrap(small, second, width)
            needed = len(action) * large.height() + len(detail) * small.height()
            if needed <= height and all(large.horizontalAdvance(t) <= width for t in action):
                self.action_px, self.action_lines, self.detail_lines = pixels, action, detail
                self.complete = True
                return True
        self.action_px, self.complete = ACTION_MIN_PX, False
        large, small = self._line_fonts(ACTION_MIN_PX)
        room = max(height // large.height(), 1)
        action = _wrap(large, self.state.action, width)
        if len(action) > room:
            action = [*action[: room - 1], " ".join(action[room - 1 :])]
        self.action_lines = [shown_text(large, t, width) for t in action]
        rest = height - len(action) * large.height()
        self.detail_lines = [shown_text(small, second, width)] if rest >= small.height() else []
        return False

    def _line_fonts(self, pixels: int) -> tuple[QFontMetrics, QFontMetrics]:
        return (
            QFontMetrics(_pixel_font(self, pixels)),
            QFontMetrics(_pixel_font(self, self._detail_px(pixels), False)),
        )

    @staticmethod
    def _detail_px(action_px: int) -> int:
        return max(round(action_px * DETAIL_PART), 11)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt name)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self.state.colour))
        painter.drawRoundedRect(QRectF(self.rect()), 8, 8)
        ink = QColor(DARK_INK if self.state.colour in LIGHT_COLOURS else "#ffffff")
        side = self._symbol_side()
        if side > 0:
            top = (self.height() - side) / 2
            draw_symbol(painter, self.state.symbol, QRectF(self.PAD, top, side, side), ink)
        painter.setPen(ink)
        left = self._text_left()
        font = _pixel_font(self, self.word_px)
        painter.setFont(font)
        # The base line: the capital letters are in the middle of the line of the word.
        capitals = QFontMetrics(font).capHeight()
        top = self.PAD // 2 + self._free_height() // 2
        base = top + (self._word_height() + capitals) // 2
        painter.drawText(QPointF(left, base), self.state.word)
        y = top + self._word_height()
        for lines, pixels, bold in (
            (self.action_lines, self.action_px, True),
            (self.detail_lines, self._detail_px(self.action_px), False),
        ):
            font = _pixel_font(self, pixels, bold)
            painter.setFont(font)
            fm = QFontMetrics(font)
            for text in lines:
                painter.drawText(QPointF(left, y + fm.ascent()), text)
                y += fm.height()
        painter.end()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        self._fit()

    def _width_for(self, word_px: int, symbol: int) -> int:
        fm = QFontMetrics(_pixel_font(self, word_px))
        return max(fm.horizontalAdvance(w) for w in WIDEST_WORDS) + symbol + 3 * self.PAD + 2

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        return QSize(self._width_for(WORD_MIN_PX, SYMBOL_MIN_PX), BAR_MIN_HEIGHT - 4)

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        word = scaled(WORD_PX, self.window_width)
        height = scaled(BAR_HEIGHT, self.window_width) - 4
        width = scaled(BANNER_WIDTH, self.window_width)
        return QSize(max(self._width_for(word, round(1.1 * word)), width), height)


_EMPTY = (None, "", "", style.NEUTRAL, "dots")


# ---------------------------------------------------------------- the connections


def _keep_width(label: ElidedLabel, texts: list[str]) -> None:
    """The minimum width of ``label`` is the width of the widest of ``texts``."""
    label.ensurePolished()  # the padding of the style sheet counts
    pad = label.width() - label.contentsRect().width()
    widest = max(text_width(label.fontMetrics(), text) for text in texts)
    label.setMinimumWidth(widest + pad + ELIDE_SLACK)


class ConnectionMarks(QWidget):
    """The marks of the devices. "Connect" shows only for a device that is not connected (the
    menu Connection has the command at all times)."""

    reconnect = Signal(str)  # "controller", "a" or "b"
    calibration_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(4)
        layout.setVerticalSpacing(2)
        self.controller_label = badge(MARK_POINTS)
        self.camera_labels = {"a": badge(MARK_POINTS), "b": badge(MARK_POINTS)}
        self.disk_label = cast(ElidedLabel, badge(MARK_POINTS))
        self.cal_button = ElidedButton("Calibration", min_text="Cal")
        self.cal_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.cal_button.clicked.connect(self.calibration_clicked.emit)
        self.opengolfsim_label = cast(ElidedLabel, badge(MARK_POINTS - 1))
        style.set_font(self.cal_button, MARK_POINTS, bold=True)
        self.reconnect_buttons: dict[str, ElidedButton] = {}
        for line, (target, label) in enumerate(
            (
                ("controller", self.controller_label),
                ("a", self.camera_labels["a"]),
                ("b", self.camera_labels["b"]),
            )
        ):
            cell = PriorityRow()
            cell.setContentsMargins(0, 0, 0, 0)
            cell.setSpacing(2)
            cell.add(label, priority=1, stretch=1)
            button = ElidedButton("Connect", min_text="Connect")
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            style.set_font(button, MARK_POINTS, bold=True)
            button.setStyleSheet(style.button_css(style.NEUTRAL, padding=1))
            what = "the controller" if target == "controller" else f"camera {target.upper()}"
            button.setToolTip(f"Connect {what} again now")
            button.clicked.connect(lambda _=False, t=target: self.reconnect.emit(t))
            button.hide()
            self.reconnect_buttons[target] = button
            cell.add(button, priority=0)
            # The calibration is beside the controller; the other rows have all the width.
            layout.addLayout(cell, line, 0, 1, 1 if line == 0 else 2)
        small = PriorityRow()
        small.setContentsMargins(0, 0, 0, 0)
        small.setSpacing(4)
        small.add(self.disk_label, stretch=1)
        small.add(self.opengolfsim_label)
        layout.addLayout(small, 3, 0, 1, 2)
        layout.addWidget(self.cal_button, 0, 1)
        layout.setColumnStretch(0, 1)
        policy = self.cal_button.sizePolicy()
        policy.setVerticalPolicy(QSizePolicy.Policy.Preferred)  # as high as the other marks
        self.cal_button.setSizePolicy(policy)
        for line in range(4):
            layout.setRowStretch(line, 1)

    def show_link(self, status: Any | None) -> None:
        text, colour = link_text(status)
        set_badge(self.controller_label, text, colour, link_tooltip(status))
        self._show_button("controller", status)

    def show_camera(self, camera: str, status: Any | None) -> None:
        text, colour = camera_text(camera, status)
        tip = "" if status is None else status.text
        set_badge(self.camera_labels[camera], text, colour, tip)
        self._show_button(camera, status)

    def _show_button(self, target: str, status: Any | None) -> None:
        lost = status is not None and not status.connected
        self.reconnect_buttons[target].setVisible(lost)

    def show_calibration(self, status: Any | None) -> None:
        text, colour, tip = calibration_text(status)
        self.cal_button.setText(text)
        self.cal_button.setToolTip(tip)
        self.cal_button.setStyleSheet(style.button_css(colour, padding=1))

    def show_disk(self, status: Any | None) -> None:
        text, colour = disk_text(status)
        # The minimum text first: setText updates the geometry.
        self.disk_label.min_text = disk_min_text(status)
        set_badge(self.disk_label, text, colour, "" if status is None else status.text)
        # Always the width of the widest number: the minimum width of the window does not change
        # with the free space.
        _keep_width(self.disk_label, [f"00.0{ELLIPSIS}"])

    def show_opengolfsim(self, status: Any | None, error: str | None, capture_mode: bool) -> None:
        # ``.link`` only from the event here: the scan of tests/test_core_safety.py permits it
        # only for the own objects of a widget.
        self.status = status
        link = LinkState.OFF if self.status is None else self.status.link
        text, colour, tip = opengolfsim_text(link, status, error)
        if capture_mode:
            tip = tip.replace(OPENGOLFSIM_OFF_TIP, OPENGOLFSIM_CAPTURE_TIP)
        self.opengolfsim_label.min_text = text  # the text is short: show all of it
        set_badge(self.opengolfsim_label, text, colour, tip)
        # The width of the widest state: the minimum width of the window does not change with
        # the link ("OGS OK" is narrower than "OGS OFF").
        _keep_width(self.opengolfsim_label, [badge[0] for badge in OPENGOLFSIM_BADGES.values()])


# ---------------------------------------------------------------- the safety block


class TimeBar(QWidget):
    """The arm time that remains, as a thin bar. Empty without an arm time."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.fraction = 0.0
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    def set_fraction(self, fraction: float) -> None:
        fraction = min(max(fraction, 0.0), 1.0)
        if fraction != self.fraction:
            self.fraction = fraction
            self.update()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        return QSize(40, 6)

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        return QSize(120, 6)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 (Qt name)
        painter = QPainter(self)
        bar = QRect(0, (self.height() - 6) // 2, self.width(), 6)
        painter.fillRect(bar, QColor("#4a1a18" if self.fraction > 0 else style.NEUTRAL))
        bar.setWidth(round(self.width() * self.fraction))
        painter.fillRect(bar, QColor("#ffb3ad"))
        painter.end()


class LostLabel(QLabel):
    """The line that tells why the app cannot stop the strobe (``LOST_TEXTS``). Its minimum size
    shows each of the texts in two lines with the smallest letters: the text is never cut. With
    more space the letters are larger."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(LINK_LOST_DETAIL, parent)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setStyleSheet(f"color: {style.LEVEL_COLOURS['error']};")
        self.setFont(_pixel_font(self, LOST_PX[0]))

    def show_text(self, text: str) -> None:
        """One of ``LOST_TEXTS``, or "": the line hides."""
        if text and text != self.text():
            self.setText(text)
            self._fit()
        self.setVisible(bool(text))

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        for pixels in range(LOST_PX[1], LOST_PX[0] - 1, -1):
            font = _pixel_font(self, pixels)
            fm = QFontMetrics(font)
            # One space less: the line breaking of Qt can measure a little differently.
            lines = wrap_words(fm, self.text(), self.width() - fm.horizontalAdvance(" "))
            if len(lines) * fm.lineSpacing() <= self.height() or pixels == LOST_PX[0]:
                if font != self.font():
                    self.setFont(font)
                return

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        fm = QFontMetrics(_pixel_font(self, LOST_PX[0]))
        width = max(two_line_width(fm, text) for text in LOST_TEXTS)
        return QSize(width, 2 * fm.lineSpacing())

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        return self.minimumSizeHint()

    def hasHeightForWidth(self) -> bool:  # noqa: N802 (Qt name)
        return False  # the block gives the height; the letters follow it


class ButtonColumn(QWidget):
    """Ready, and below it Stop with two times its height: Stop is the easiest control to hit.
    The column has the width of ``BUTTON_WIDTH`` when the window has the space for it."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.window_width = SMALL_WIDTH
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)

    def add_buttons(self, ready: QPushButton, stop: QPushButton) -> None:
        for button, height, stretch in ((ready, READY_MIN_PX, 1), (stop, STOP_MIN_PX, 2)):
            # Ignored: the stretch gives the heights. The minimum heights stay.
            button.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Ignored)
            button.setMinimumHeight(height)
            style.set_font(button, BUTTON_POINTS, bold=True)
            self.layout().addWidget(button, stretch)

    def set_window_width(self, width: int) -> None:
        self.window_width = width
        self.updateGeometry()

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        width = scaled(BUTTON_WIDTH, self.window_width)
        return super().sizeHint().expandedTo(QSize(width, 0))


class SafetyBlock(QFrame):
    """The arm state, its time, and the buttons Ready and Stop. It shows at all times."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("safetyBlock")
        self.setStyleSheet(f"#safetyBlock {{ background: {style.PANEL}; border-radius: 6px; }}")
        self.window_width = SMALL_WIDTH
        self.arm_label = ArmBadge()
        self.lost_label = LostLabel()
        self.lost_label.hide()
        self.time_bar = TimeBar()
        self.auto_label = QLabel()
        self.auto_label.setTextFormat(Qt.TextFormat.PlainText)
        self.auto_label.setToolTip(
            "Time that remains for automatic extensions of the arm time after real shots"
        )
        self.auto_label.setFont(_pixel_font(self, 12, bold=False))
        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 1, 3, 1)
        layout.setSpacing(6)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        texts.addWidget(self.arm_label, 1)
        texts.addWidget(self.lost_label, 1)
        # The block always has the width for the line about the lost link: the minimum width of
        # the window does not change when the line shows.
        texts.addStrut(self.lost_label.minimumSizeHint().width())
        times = QHBoxLayout()
        times.setSpacing(6)
        times.addWidget(self.time_bar, 1)
        times.addWidget(self.auto_label)
        texts.addLayout(times)
        layout.addLayout(texts, 1)
        self.button_column = ButtonColumn()
        layout.addWidget(self.button_column)
        #: The longest time to the end of the arm that the block saw, for an arm without
        #: ``arm_time_s`` (a bench arm).
        self._longest_ns = 0

    def add_buttons(self, ready: QPushButton, stop: QPushButton) -> None:
        """The two buttons of the main window: it makes them and connects them."""
        self.button_column.add_buttons(ready, stop)

    def set_window_width(self, width: int) -> None:
        self.window_width = width
        self.updateGeometry()
        self.button_column.set_window_width(width)
        self.arm_label.set_target_px(scaled(ARM_PX, width))

    def show_arm(
        self,
        arm: Any | None,
        now_ns: int,
        connected: bool,
        *,
        wall_now_s: float,
        maybe_armed_until_s: float | None,
        not_sent: str,
    ) -> None:
        view = arm_view(
            arm,
            now_ns,
            connected,
            wall_now_s=wall_now_s,
            maybe_armed_until_s=maybe_armed_until_s,
            not_sent=not_sent,
        )
        set_badge(self.arm_label, view.text, view.colour, view.detail)
        self.arm_label.fit()
        lost = LINK_LOST_DETAIL if not connected and can_be_armed(arm) else ""
        if arm is None and view.text != NO_SESSION_TEXT:
            lost = NO_SESSION_LOST_TEXT  # "MAYBE ARMED until ..." of the last session
        self.lost_label.show_text(lost)
        self.time_bar.set_fraction(self._fraction(arm, now_ns))
        auto = auto_text(arm, now_ns)
        self.auto_label.setText("" if auto == "-" else f"auto {auto}")
        # Without the link there is no extension: the line about the link gets the height.
        self.auto_label.setVisible(connected)

    def _fraction(self, arm: Any | None, now_ns: int) -> float:
        if arm is None or not can_be_armed(arm) or arm.arm_end_ns is None:
            self._longest_ns = 0
            return 0.0
        left = max(arm.arm_end_ns - now_ns, 0)
        full = arm.arm_time_s * 1_000_000_000 if arm.state == "armed" and arm.arm_time_s else 0
        self._longest_ns = max(self._longest_ns, left)
        return left / (full or self._longest_ns or 1)

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        hint = super().sizeHint()
        return hint.expandedTo(QSize(scaled(SAFETY_WIDTH, self.window_width), 0))


# ---------------------------------------------------------------- the bar


class TopBar(QFrame):
    """The hit state, the connections and the safety block. The bar keeps the last event of
    each kind for its parts."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.link_status: Any | None = None
        self.cameras: dict[str, Any | None] = {"a": None, "b": None}
        self.arm: Any | None = None
        self.maybe_armed_until_s: float | None = None
        self.tee: Any | None = None
        self.disk: Any | None = None
        self.cal_status: Any | None = None
        self.opengolfsim: Any | None = None
        self.opengolfsim_error: str | None = None
        #: The session is in capture mode: the output stays off (issue #140).
        self.capture_mode = False
        #: The core message of an arm request that did not arm, after the last ``ArmState``
        #: (review note N13), or "".
        self.arm_not_sent = ""
        self.wall_clock: Callable[[], float] = time.time
        self._now_ns = 0
        self.banner = HitStateBanner()
        self.marks = ConnectionMarks()
        self.safety = SafetyBlock()
        # The safety block and the word get their width first; the marks can elide.
        layout = PriorityRow(self)
        layout.setContentsMargins(0, 2, 0, 2)
        layout.setSpacing(6)
        layout.add(self.banner, priority=0, stretch=1)
        layout.add(self.marks, priority=1)
        layout.add(self.safety, priority=0)
        self.reconnect = self.marks.reconnect
        self.calibration_clicked = self.marks.calibration_clicked
        self.controller_label = self.marks.controller_label
        self.camera_labels = self.marks.camera_labels
        self.reconnect_buttons = self.marks.reconnect_buttons
        self.disk_label = self.marks.disk_label
        self.cal_button = self.marks.cal_button
        self.opengolfsim_label = self.marks.opengolfsim_label
        self.arm_label = self.safety.arm_label
        self.auto_label = self.safety.auto_label
        self.refresh()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            width = self.window().width()
            self.banner.set_window_width(width)
            self.safety.set_window_width(width)

    def set_link(self, status: Any) -> None:
        self.link_status = status
        self.refresh()

    def set_camera(self, status: Any) -> None:
        if status.camera in self.cameras:
            self.cameras[status.camera] = status
        self.refresh()

    def set_arm(self, arm: Any, maybe_armed_until_s: float | None = None) -> None:
        """The arm state of the session. ``maybe_armed_until_s``: the arm of the last session
        that can still be on (``AppProxy.maybe_armed_until_s``), until the controller confirms
        the stop of the session start."""
        self.arm = arm
        self.maybe_armed_until_s = maybe_armed_until_s
        self.arm_not_sent = ""  # a new arm state: the core text is current again
        self.refresh()

    def set_arm_not_sent(self, text: str) -> None:
        """The core message of an arm request that did not arm (``is_arm_not_sent``). It
        stays until the next ``ArmState`` or the next Ready of the user."""
        self.arm_not_sent = text
        self._refresh_arm()

    def set_disk(self, status: Any) -> None:
        """The last ``DiskStatusEvent`` of the core."""
        self.disk = status
        self.marks.show_disk(status)

    def set_tee(self, event: Any) -> None:
        """The last ``TeeEvent`` of the core, for the hit state and for the tee panel. The bar shows
        no tee state itself."""
        self.tee = event

    def set_calibration(self, event: Any) -> None:
        """Update the calibration and movement indicator."""
        self.cal_status = event
        self.marks.show_calibration(event)

    def set_opengolfsim(self, status: Any | None, last_error: str | None = None) -> None:
        """The last ``OpenGolfSimStatus`` of the core (issue #425), and the last error that the
        OpenGolfSim tab shows. ``status`` None: OFF."""
        self.opengolfsim = status
        self.opengolfsim_error = last_error
        self._refresh_opengolfsim()

    def set_capture_mode(self, on: bool) -> None:
        """In capture mode the tooltip of the OpenGolfSim badge tells why the output is off."""
        self.capture_mode = on
        self._refresh_opengolfsim()

    def clear(self, maybe_armed_until_s: float | None = None) -> None:
        """No session. ``maybe_armed_until_s``: the arm of the last session that can still
        be on (``AppProxy.maybe_armed_until_s``)."""
        self.link_status = self.arm = self.tee = self.disk = self.cal_status = None
        self.opengolfsim = None
        self.arm_not_sent = ""
        self.maybe_armed_until_s = maybe_armed_until_s
        self.cameras = {"a": None, "b": None}
        self.refresh()

    def tick(self, now_ns: int) -> None:
        self._now_ns = now_ns
        self._refresh_arm()

    def refresh(self) -> None:
        self.marks.show_link(self.link_status)
        for camera, status in self.cameras.items():
            self.marks.show_camera(camera, status)
        self.marks.show_disk(self.disk)
        self.marks.show_calibration(self.cal_status)
        self._refresh_opengolfsim()
        self._refresh_arm()

    def _refresh_opengolfsim(self) -> None:
        self.marks.show_opengolfsim(self.opengolfsim, self.opengolfsim_error, self.capture_mode)

    def _refresh_arm(self) -> None:
        link = self.link_status
        self.safety.show_arm(
            self.arm,
            self._now_ns,
            link is None or bool(link.connected),
            wall_now_s=self.wall_clock(),
            maybe_armed_until_s=self.maybe_armed_until_s,
            not_sent=self.arm_not_sent,
        )
