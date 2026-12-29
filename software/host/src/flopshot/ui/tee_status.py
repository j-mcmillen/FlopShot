"""The tee indicator of the top bar (design 10.1; issues #53 and #54).

The indicator shows the last ``TeeEvent`` of the core: where the ball is, and when the ball
gate of the controller is open ("TEE READY": a trigger can start a shot now). Its second line
gives the placement help of the detector (``TeeStatus.hint``).

Safety: the watch frames have watch flashes, thus the strobe flashes while the tee watcher
watches. The arm badge keeps its rules (it shows "ARMED"). The tee indicator never says
"safe" or "off": the off state is "TEE NOT WATCHED", and a dark tee zone is "TEE TOO DARK"
(not "no light"). While the strobe can be armed and the controller makes watch frames, the
tooltip says if the watch frames have watch flashes (``TeeEvent.lit``, the value of the
firmware), also when the tee watcher of the app is off. A display text never starts with the
word of the arm command (the source scan of tests/test_core_safety.py): the open-gate state
is "TEE READY". Only a closed gate (``TeeEvent.gate`` "closed") gives the text that a trigger
does not start a shot: without a gate (None) the controller does not block the triggers.
The gate value counts only while the arm state says that the strobe is (or can be) armed
(review finding X7): an old "open" after the arm ended, or after a link loss, does not give
"TEE READY". Without the arm, the gate is shown as not known (as None).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QLabel, QWidget

from flopshot.ui import style
from flopshot.ui.fit import ELIDE_SLACK, lines_width, shown_text, wrap_words

OFF_TEXT = "TEE NOT WATCHED"
NO_ZONE_TEXT = "NO TEE ZONE"
NO_IMAGE_TEXT = "NO TEE IMAGE"
NO_BALL_TEXT = "NO BALL"
SEVERAL_TEXT = "ONE BALL ONLY"
STILL_TEXT = "KEEP STILL"
PLACED_TEXT = "BALL PLACED"
GATE_OPEN_TEXT = "TEE READY"
DARK_TEXT = "TEE TOO DARK"
FLASH_FAULT_TEXT = "WATCH FLASH NOT SEEN"
FRAMES_FAULT_TEXT = "NO WATCH FRAMES"

#: Each state text. The badge is wide enough to show each of them (``TeeBadge.LINES``).
STATE_TEXTS: tuple[str, ...] = (
    OFF_TEXT,
    NO_ZONE_TEXT,
    NO_IMAGE_TEXT,
    NO_BALL_TEXT,
    SEVERAL_TEXT,
    STILL_TEXT,
    PLACED_TEXT,
    GATE_OPEN_TEXT,
    DARK_TEXT,
    FLASH_FAULT_TEXT,
    FRAMES_FAULT_TEXT,
)

#: The badge colour of each state text.
STATE_COLOURS: dict[str, str] = {
    OFF_TEXT: style.NEUTRAL,
    NO_ZONE_TEXT: style.NEUTRAL,
    NO_IMAGE_TEXT: style.NEUTRAL,
    NO_BALL_TEXT: style.WARNING,
    SEVERAL_TEXT: style.WARNING,
    STILL_TEXT: style.WARNING,
    PLACED_TEXT: style.NEUTRAL,
    GATE_OPEN_TEXT: style.PASS,
    DARK_TEXT: style.WARNING,
    FLASH_FAULT_TEXT: style.FAIL,
    FRAMES_FAULT_TEXT: style.FAIL,
}

OFF_DETAIL = "The tee watcher is off. Set a tee zone for each camera in the setup preview."
FAULT_DETAIL = (
    "The app sent stop. Look at the arm state: the strobe can stay armed until the controller "
    "confirms the stop. Find the cause. Push R to arm again."
)
FAULT_HINT = "Push R to arm again"
WATCH_FLASH_DETAIL = (
    "The strobe is armed. The watch frames have watch flashes (10 each second or fewer)."
)
WATCH_DARK_DETAIL = "The strobe is armed. The watch frames have no watch flashes."
GATE_OPEN_DETAIL = (
    "The ball is in the tee zone and still. The ball gate of the controller is open: a "
    "trigger starts a shot now."
)
#: The gate is open, but the detector status is old ("stale": no new frames). The indicator
#: does not say "TEE READY"; the tooltip says that the gate is open (a doubt shows as live).
GATE_OPEN_STALE_DETAIL = (
    "No new tee image. The ball gate of the controller is open: a trigger starts a shot now."
)
PLACED_DETAIL = (
    "The ball is in the tee zone and still. The ball gate of the controller is not open: a "
    "trigger does not start a shot."
)
#: Placed without a ball gate (``TeeEvent.gate`` None): not armed, a bench arm, or the gate
#: is not in use. The text does not say that a trigger is blocked.
PLACED_NO_GATE_DETAIL = "The ball is in the tee zone and still."


@dataclass(frozen=True, slots=True)
class TeeIndicator:
    text: str  # the state, one of STATE_TEXTS
    hint: str  # placement help (second line), or ""
    colour: str
    detail: str  # the tooltip


def _status_texts(status: Any, armed: bool) -> tuple[str, str]:
    """(state text, default hint) for the detector status."""
    state = getattr(status, "state", None)
    if state is None or state == "stale":
        if armed:
            return NO_IMAGE_TEXT, "Wait for the watch frames"
        return NO_IMAGE_TEXT, "The watch starts at the arm (R)"
    if state == "off":
        return NO_ZONE_TEXT, "Set the zones in the setup preview"
    if state in ("no_ball", "outside"):
        return NO_BALL_TEXT, ""
    if state == "several":
        return SEVERAL_TEXT, "More than one ball near the tee"
    if state == "moving":
        return STILL_TEXT, ""
    if state == "dark":
        return DARK_TEXT, "No usable image of the tee zone"
    if state == "placed":
        return PLACED_TEXT, "" if armed else "Push R to arm"
    return NO_IMAGE_TEXT, str(state)


def _watch_detail(event: Any, armed: bool) -> list[str]:
    """The tooltip line about the watch flashes while the controller makes watch frames."""
    if armed and getattr(event, "watch", False):
        return [WATCH_FLASH_DETAIL if getattr(event, "lit", False) else WATCH_DARK_DETAIL]
    return []


def tee_indicator(event: Any | None, armed: bool = False) -> TeeIndicator:
    """The indicator for a ``TeeEvent`` (or None: no event yet). ``armed``: the strobe is
    armed or can be armed (``status.can_be_armed`` of the ``ArmState``)."""
    if event is None or not event.enabled:
        reason = "" if event is None else (event.reason or "")
        details = [reason] if reason else []
        details.append(OFF_DETAIL)
        if event is not None:
            details += _watch_detail(event, armed)
        return TeeIndicator(OFF_TEXT, "", STATE_COLOURS[OFF_TEXT], "\n".join(details))
    details = []
    if event.reason:
        details.append(event.reason)
    if event.flash_ok is False:
        text = FLASH_FAULT_TEXT
        if "no watch frames" in (event.reason or "").lower():
            text = FRAMES_FAULT_TEXT
        details.append(FAULT_DETAIL)
        return TeeIndicator(text, FAULT_HINT, STATE_COLOURS[text], "\n".join(details))
    status = event.status
    gate = event.gate if armed else None  # X7: an old gate value after the arm is not shown
    stale = getattr(status, "state", None) == "stale"
    if gate == "open" and stale:
        # The core reports an old status as "stale": never "TEE READY" from it.
        text, hint = _status_texts(status, armed)
        details.append(GATE_OPEN_STALE_DETAIL)
    elif gate == "open":
        text, hint = GATE_OPEN_TEXT, ""
        details.append(GATE_OPEN_DETAIL)
    else:
        text, hint = _status_texts(status, armed)
        status_hint = getattr(status, "hint", "") or ""
        hint = status_hint or hint
        if text == PLACED_TEXT:
            details.append(PLACED_DETAIL if gate == "closed" else PLACED_NO_GATE_DETAIL)
        if status is not None and text == STILL_TEXT:
            details.append(f"The ball is still for {status.still_for_s:.1f} s.")
    details += _watch_detail(event, armed)
    return TeeIndicator(text, hint, STATE_COLOURS[text], "\n".join(details))


class TeeBadge(QLabel):
    """The tee indicator: the state text, then the hint, in ``LINES`` lines at most.

    The badge puts the lines itself (no word wrap of Qt). It is wide enough to show each state
    text in ``LINES`` lines; it is as high as ``LINES`` lines. The hint gets the lines that
    the state text does not use (its last line is shortened with "..." if it is too long; the
    tooltip gives all of it). The text is never cut.
    """

    LINES = 3
    POINT_SIZE = 14

    def __init__(
        self, parent: QWidget | None = None, *, point_size: int = POINT_SIZE, lines: int = LINES
    ) -> None:
        super().__init__(parent)
        self.POINT_SIZE, self.LINES = point_size, lines
        style.set_font(self, self.POINT_SIZE, bold=True)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.state_text = ""
        self.hint_text = ""
        self.detail = ""
        self.indicator: TeeIndicator | None = None

    def show_indicator(self, view: TeeIndicator) -> None:
        if view == self.indicator:
            return  # the top bar calls this at each tick of the countdown
        self.indicator = view
        self.state_text, self.hint_text, self.detail = view.text, view.hint, view.detail
        self.setStyleSheet(style.badge_css(view.colour))
        tip = view.detail
        if view.hint:
            tip = f"{view.hint}\n{tip}" if tip else view.hint
        self.setToolTip(tip)
        self.updateGeometry()
        self._render()

    def _padding(self) -> tuple[int, int]:
        """(width, height) of the frame, the style sheet padding and the margins."""
        contents = self.contentsRect()
        return (
            self.width() - contents.width() + 2 * self.margin(),
            self.height() - contents.height() + 2 * self.margin(),
        )

    def shown_lines(self) -> list[str]:
        """The lines on the screen for the width of the badge now."""
        fm = self.fontMetrics()
        width = self.contentsRect().width() - 2 * self.margin()
        lines = wrap_words(fm, self.state_text, width)
        free = self.LINES - len(lines)
        if free > 0 and self.hint_text:
            hint = wrap_words(fm, self.hint_text, width - ELIDE_SLACK)
            if len(hint) > free:
                rest = " ".join(hint[free - 1 :])
                hint = [*hint[: free - 1], shown_text(fm, rest, width - ELIDE_SLACK)]
            lines += hint
        return lines

    def shown_hint(self) -> str:
        """The hint on the screen (its lines in one text), or ``""``."""
        state_lines = len(wrap_words(self.fontMetrics(), self.state_text, self._text_width()))
        return " ".join(self.shown_lines()[state_lines:])

    def _text_width(self) -> int:
        return self.contentsRect().width() - 2 * self.margin()

    def _render(self) -> None:
        text = "\n".join(self.shown_lines())
        if text != QLabel.text(self):
            QLabel.setText(self, text)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        self._render()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        fm = self.fontMetrics()
        pad_w, pad_h = self._padding()
        width = max(lines_width(fm, text, self.LINES) for text in STATE_TEXTS)
        return QSize(width + pad_w, self.LINES * fm.lineSpacing() + pad_h)

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        # Wide enough for the state and the hint in one line each, but not more than two
        # times the minimum: the connections get the free width first.
        minimum = self.minimumSizeHint()
        fm = self.fontMetrics()
        wanted = max(fm.horizontalAdvance(self.state_text), fm.horizontalAdvance(self.hint_text))
        wanted += self._padding()[0] + ELIDE_SLACK
        return QSize(min(max(minimum.width(), wanted), 2 * minimum.width()), minimum.height())
