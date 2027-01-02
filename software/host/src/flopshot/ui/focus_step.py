"""The step "Focus of the lenses" as a page (design 10.1, issue #630; docs/safety.md, section 2.3).

At the left: what is necessary, the state of
the light, the warnings and the buttons. At the right, for each camera: the focus value as the
largest element, its mark against the best value, and the picture with the found board. The user
stands at the lens, 1 m to 2 m from the screen.

SAFETY. This page can arm the strobe while a person goes to the unit. The rules:

- **Only a click on ``start_button`` arms** (``FocusStep.start``). Its text tells it, and the
  complete warning shows above it. No event, no timer and no page that shows calls ``start``.
- The sequence: ``UserActivity``, ``SetFocusStep(True)``, ``ArmForCalibration``. The core accepts
  the third one only for a step that is active. The arm has the closed ball gate: no shot.
- **The step ends one time** (``FocusStep.release``): with the buttons, when the page hides, when
  another window of the app opens, when the app window is made small, at the end of the session and
  of the app; also after a refused start, after the end of the light, and when a camera is lost. An
  end sends only ``SetFocusStep(False)``. The core then stops the strobe, except an arm of the tee
  watcher from before the step: that one goes on.
- **An end counts only when the core confirms it** (``FocusEvent.active`` False). Without the answer
  the state is "late": the word is "possibly on", no start is possible, and the button and each way
  out send the end again. The same applies to a step of the core that the page does not have
  (``FocusStep.loose``).
- After an end, only a new click starts the step again.
- While the light is not on, the page never tells to go to the unit. With a lost link the word is
  "possibly on" while the strobe is armed or not known. It is "off" only if the controller told
  "not armed" before.

The best value is of this page: the largest value for each camera since the start of the page or
since "Reset best focus". The core has a best value too, but it can only forget it with a new step,
which would stop the strobe.

``focus_view`` and ``picture_reason`` are pure functions: the words of the page.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from PySide6.QtCore import QObject, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QHideEvent, QPainter, QPaintEvent, QPolygonF, QResizeEvent
from PySide6.QtWidgets import QBoxLayout, QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget

from flopshot.core import commands as cmd
from flopshot.core.watch_light import POSSIBLY_ON as STOP_DOUBT
from flopshot.ui import style
from flopshot.ui.board_capture import CYCLE, SAFETY_TEXT, TRENDS, PictureLabel
from flopshot.ui.board_settings import WHERE_TEXT, KeptBoard
from flopshot.ui.fit import ElidedButton, ElidedLabel
from flopshot.ui.page_names import page_names
from flopshot.ui.setting_editors import set_css, text_label
from flopshot.ui.setup_light import EYES_TEXT, POSSIBLY_ON_WORD
from flopshot.ui.setup_steps import StepKey
from flopshot.ui.status import can_be_armed, is_unconfirmed
from flopshot.ui.step_page import TEXT_PX, Card, StepPage, push_button, set_px
from flopshot.ui.top_bar import scaled

log = logging.getLogger(__name__)

STEP = "calibration"  # ``ArmForCalibration``: the focus step is a part of the camera calibration
CAMERAS = ("a", "b")

INTRO_TEXT = (
    "Set the focus of the two lenses here, and only here: the focus value on the page Tee zones is "
    "only a check. A new focus makes each earlier camera calibration not valid."
)
CARD_TITLE = "Light and strobe"
START_BUTTON = "Start the focus step: this arms the strobe"
AGAIN_BUTTON = "Start it again: this arms the strobe"
DONE_BUTTON = "The focus is set"
END_BUTTON = "End the focus step"
RESET_BUTTON = "Reset best focus"
BOARD_BUTTON = "Change the board..."
NO_START_TEXT = "The focus step cannot start."

#: Above the button (docs/safety.md, section 2.3, "The arm of a calibration step").
CAUTION_TEXT = (
    "CAUTION: this button arms the strobe. The flashes start immediately after the click, or some "
    "seconds after it. Before you click: no eyes nearer than 100 mm to the emitters."
)
BEFORE_TEXT = (
    "The button stops an arm that is on, also a shot that is in work. Then the strobe flashes only "
    "for the pictures (approximately 10 times each second), and the ball gate stays closed: no "
    "shot. You do not push R. When you leave this page, the app ends the step."
)
#: In place of it for an arm of the tee watcher with watch flashes: the core does not stop that one.
TEE_BEFORE_TEXT = (
    "This is an arm of the tee watcher, and the button does not stop it. The app closes the ball "
    "gate for the step: no shot when the light is on. You do not push R. The strobe stays armed "
    "after the step, also when you leave this page. Push Stop (Esc) to stop it."
)
WAIT_NOTE = "Do not go to the unit before the light is on."
WAIT_TRIGGER = "Until the light is on, a trigger can still start a shot."
ON_TEXT = (
    "The strobe flashes only for the pictures. The ball gate stays closed: no shot. Hold the board "
    "in front of the unit. Turn the lens until the value is at its best, then lock the lens."
)
ENDED_TEXT = "The focus step ended."
LEFT_TEXT = "The focus step ended: its page does not show any more."
DONE_TEXT = "The focus is set. The step ended."
R_TEXT = "R now arms for a shot."
NO_R_TEXT = "R does not arm now."  # then the reason of the core
STILL_ARMED_TEXT = (
    "The strobe is still armed, and R now arms for a shot. Push Stop (Esc) before you go to the "
    "unit."
)
STILL_ARMED_NO_R_TEXT = "The strobe is still armed. Push Stop (Esc) before you go to the unit."
#: The core did not confirm the end, or it has a step that this page does not have.
LOOSE_TEXT = (
    "The app did not confirm the end of the focus step. The strobe possibly flashes: keep away "
    'from the emitters. Push "End the focus step" again, or push Stop (Esc).'
)
ENDS_TEXT = "The step ends. Wait."
STARTS_TEXT = "The app starts the step. Wait."
NO_SESSION_TEXT = "Start a session first."
NO_LINK_TEXT = "The controller is not connected."
LOST_TEXT = (
    "The controller is not connected: the app cannot stop the strobe now. The strobe possibly "
    "flashes until the link is back or the arm time ends. Keep away from the emitters."
)
FIRMWARE_TEXT = "A firmware update uses the controller. Wait until it is complete."
BOARD_BUSY_TEXT = "The pictures of the board are in work. End them on the page Camera calibration."
BOARD_ARMED_TEXT = "The pictures of the board are in work and use the strobe. It is armed."
GATE_CLOSED_TEXT = "The ball gate is closed: no shot."
BOARD_END_TEXT = "End the pictures on the page Camera calibration."
#: The page "Session calibration" (issue #655) uses the strobe, or its end is not confirmed.
SESSION_BUSY_TEXT = "The session calibration is in work or ends. Wait, or end it on its page."
#: The state "session calibration" of the core holds the ball gate: R never arms for a shot.
ARMED_LOCKED_TEXT = (
    "The strobe is armed. Push Stop (Esc) before you go to the unit. The ball gate is locked for "
    "the calibration fixture: no shot."
)
R_LOCKED_TEXT = (
    "R arms the strobe, but the ball gate stays locked for the calibration fixture until the "
    "calibration state ends: no shot."
)
BOARD_REASON = "The pictures of the board are in work. See the page Camera calibration."
#: The core tells to end "the focus step and the pictures": this page did it.
CORE_NO_WAY = "To go on without it, end the focus step and the pictures of the board."
NO_WAY_TEXT = (
    "The focus step is ended, and R operates as before. Go on with the next step of the setup, or "
    "end the session, correct the reason and start a new one."
)
CORE_AGAIN = "Then push the button of the calibration step again."
AGAIN_TEXT = f'Then push "{AGAIN_BUTTON}".'
#: What the core tells while the light is on and a camera sees none of it.
DARK_CAMERA = re.compile(r"No light in the pictures of camera ([^:]*):[^.]*\.")
#: Less than this time of the arm: the page tells how to keep the light. It sends nothing.
KEEP_S = 60
KEEP_TEXT = "Push R to keep the light: the arm time ends in {seconds} s."
#: Without a new value for this time, the page shows the reason, not the old value.
FRESH_NS = 2_000_000_000
#: After an end, the core tells that the step ended. Without this answer the state is "late".
END_ANSWER_MS = 3000
#: The board pictures use the light: the core refuses the focus step, or both would share it.
BUSY_PHASES = CYCLE | {"paused", "calculating"}

#: (small, large): the letters of the focus value, and of its words (px).
VALUE_PX, WORD_PX = (56, 116), (20, 38)
WIDE_PX = 900
LEFT_PART, RIGHT_PART = 34, 66
PICTURE_PX = 130
SYMBOLS = {
    "better": "\N{BLACK UP-POINTING TRIANGLE}",
    "worse": "\N{BLACK DOWN-POINTING TRIANGLE}",
    "same": "=",
}
SOURCE_TEXTS = {
    "board": "board found",
    "centre": "NO BOARD FOUND: value of the picture centre",
}
GREY, GREEN, RED, AMBER = "#a4a9b2", "#4cd27a", "#ff6a63", "#f0a03c"


def number(value: float) -> str:
    return f"{value:.0f}" if value >= 100 else f"{value:.1f}"


# ---------------------------------------------------------------- the words


@dataclass(frozen=True, slots=True)
class FocusInputs:
    """What the main window knows, and the state of ``FocusStep``."""

    session: str = "none"
    connected: bool = False
    firmware_busy: bool = False
    #: The text of a camera that is not connected, or "".
    camera_problem: str = ""
    board_ok: bool = False
    board_text: str = ""
    board_busy: bool = False
    state: str = "idle"  # ``FocusStep.state``
    light: Any | None = None  # the last ``WatchLightEvent``
    armed: bool = False  # the strobe is armed, or it possibly is
    unconfirmed: bool = False
    seconds: int | None = None  # of the arm time
    refused: str = ""
    ended: str = ""
    was_done: bool = False
    loose: bool = False  # ``FocusStep.loose``
    can_arm: bool = False  # ``ArmState.can_arm``: R arms, or extends
    no_arm: str = ""  # the reason of the core, if not
    tee_arm: bool = False  # ``goes_on``
    gate_closed: bool = False  # a record of the controller showed it for this arm
    session_busy: bool = False  # ``SessionStep.busy``: it has the strobe
    session_active: bool = False  # the state "session calibration" of the core


def goes_on(arm: Any, tee: Any) -> bool:
    """This arm is of the tee watcher and has watch flashes: ``ArmForCalibration`` does not stop
    it, and it goes on after the step."""
    if arm is None or arm.state != "armed" or is_unconfirmed(arm) or arm.step is not None:
        return False
    lit = getattr(tee, "lit", False) or getattr(getattr(tee, "config", None), "lit", False)
    return bool(getattr(tee, "enabled", False) and tee.gate is not None and lit)


@dataclass(frozen=True, slots=True)
class FocusView:
    word: str
    colour: str
    text: str
    conditions: tuple[tuple[bool, str], ...] = ()
    start: str = ""  # the text of the button that arms, or "": no button
    start_enabled: bool = False
    held: bool = False  # the step is in work: the buttons that end it show
    keep: str = ""
    problem: bool = False
    lit: bool = False


def base_conditions(i: FocusInputs, where: str = WHERE_TEXT) -> tuple[tuple[bool, str], ...]:
    """What the two pages that arm need (also ``ui/calibration_step.py``). ``where``: where the
    user gives the board."""
    running = i.session == "running"
    link = running and i.connected and not i.firmware_busy
    link_text = FIRMWARE_TEXT if i.firmware_busy else NO_LINK_TEXT
    cameras = running and not i.camera_problem
    board = i.board_ok and not i.board_busy
    board_text = f"Board {i.board_text}" if i.board_ok else f"{i.board_text} {where}"
    found = (
        (running, "The session is on." if running else NO_SESSION_TEXT),
        (link, "The controller is connected." if link else link_text),
        (cameras, "The two cameras are connected." if cameras else i.camera_problem or "Cameras."),
        (board, BOARD_BUSY_TEXT if i.board_busy else board_text),
    )
    return (*found, (False, SESSION_BUSY_TEXT)) if i.session_busy else found


def possibly_on(i: FocusInputs, held: bool) -> bool:
    """The strobe possibly flashes, and the app cannot tell. ``held``: the step has the strobe."""
    if i.connected and i.armed and not i.unconfirmed and not held:
        return False  # another arm is known to be on, for example of the tee watcher
    # With "on", the light is confirmed. The flag then only tells that an arm of before goes on.
    if getattr(i.light, "possibly_on", False) and getattr(i.light, "state", "off") != "on":
        return True
    return i.session == "running" and not i.connected and i.armed


def _possibly_on(i: FocusInputs) -> bool:
    return possibly_on(i, i.state in ("starting", "active"))


def r_text(i: FocusInputs) -> str:
    """What R does after the end of the step. Nothing while the link is lost."""
    if not i.connected:
        return ""
    if i.session_active and (i.armed or i.can_arm):
        return ARMED_LOCKED_TEXT if i.armed else R_LOCKED_TEXT
    if i.can_arm:
        return STILL_ARMED_TEXT if i.armed else R_TEXT
    text = f"{NO_R_TEXT} {page_names(i.no_arm)}".strip()
    return f"{STILL_ARMED_NO_R_TEXT} {text}" if i.armed else text


def focus_view(i: FocusInputs) -> FocusView:
    conditions = base_conditions(i)
    ready = all(ok for ok, _ in conditions)
    light = getattr(i.light, "state", "off")
    held = i.state in ("starting", "active")
    keep = ""
    if held and light != "off" and i.seconds is not None and i.seconds < KEEP_S and i.connected:
        keep = KEEP_TEXT.format(seconds=i.seconds)
    if i.loose or _possibly_on(i):
        text = LOOSE_TEXT if i.loose else page_names(getattr(i.light, "text", ""))
        text = text if i.connected else LOST_TEXT
        again = "" if held or i.loose else AGAIN_BUTTON
        enabled = bool(again) and ready and i.state == "idle"
        return FocusView(
            POSSIBLY_ON_WORD, style.WARNING, text, conditions, again, enabled, held, problem=True
        )
    if held:
        if light == "on" and i.state == "active":  # else it is of the step before
            text = ON_TEXT
            dark = DARK_CAMERA.search(getattr(i.light, "text", ""))
            if dark is not None:
                text = f"{dark[0]} {ON_TEXT}"
            return FocusView("on", GREEN, text, conditions, held=True, keep=keep, lit=True)
        text = page_names(i.light.text) if light == "waiting" and i.light else STARTS_TEXT
        note = WAIT_NOTE if "trigger can still" in text else f"{WAIT_TRIGGER} {WAIT_NOTE}"
        return FocusView("wait", AMBER, f"{text} {note}", conditions, held=True, keep=keep)
    if i.session != "running":
        return FocusView("no session", GREY, NO_SESSION_TEXT, conditions, START_BUTTON)
    idle = ready and i.state == "idle"
    if i.refused:
        text = _refusal(i.refused)
        return FocusView("refused", RED, text, conditions, AGAIN_BUTTON, idle, problem=True)
    if i.state == "ending":
        return FocusView("wait", GREY, ENDS_TEXT, conditions, AGAIN_BUTTON)
    word = "not known" if i.unconfirmed else "armed" if i.armed else "off"
    if i.board_busy:  # they can use the arm of the step that ended
        gate = f" {GATE_CLOSED_TEXT}" if i.gate_closed else ""
        text = f"{BOARD_ARMED_TEXT}{gate} {BOARD_END_TEXT}" if i.armed else BOARD_BUSY_TEXT
        button = AGAIN_BUTTON if i.ended or i.was_done else START_BUTTON
        return FocusView(word, GREY, text, conditions, button)
    if i.ended:
        # Another part of the app can have an arm (the tee watcher): then it is not "off".
        # The doubt of the event is over here: else the word above is "possibly on".
        text = page_names(i.ended.replace(STOP_DOUBT, "").strip())
        word = "armed" if i.armed else "off"
        text = f"{text} {r_text(i)}".strip()
        return FocusView(word, GREY, text, conditions, AGAIN_BUTTON, ready)
    now = "The strobe is armed now. " if i.armed else ""
    missing = [text for ok, text in conditions if not ok]
    if ready:
        text = f"{now}{TEE_BEFORE_TEXT if i.tee_arm else BEFORE_TEXT}"
    elif not i.board_ok and len(missing) == 1:
        text = f"{NO_START_TEXT} {missing[0]}"  # the user did not see it in the list (issue #676)
    else:
        text = "Something is missing: see the list below."
    button = AGAIN_BUTTON if i.was_done else START_BUTTON
    return FocusView(word, GREY, text, conditions, button, ready)


def _refusal(text: str) -> str:
    """The reason of the core, with the way out of this page."""
    text = page_names(text).replace(CORE_NO_WAY, NO_WAY_TEXT)
    return text.replace(CORE_AGAIN, AGAIN_TEXT)


def picture_reason(camera: str, i: FocusInputs, connected: bool, step_text: str) -> str:
    """Why there is no picture of this camera now. ``step_text``: the last text of the core about
    the focus step."""
    if i.session != "running":
        return f"No session. {NO_SESSION_TEXT}"
    if not connected:
        return "This camera is not connected."
    if i.loose:
        return "The end of the focus step is not confirmed."
    if _possibly_on(i):
        return "The controller did not confirm the state of the strobe."
    if i.state in ("starting", "active"):
        if getattr(i.light, "state", "off") != "on" or i.state == "starting":
            return "The light is not on yet. Wait."
        name = f"camera {camera.upper()}"
        # The core tells "No light in the pictures of camera A: ...", also with two cameras.
        dark = DARK_CAMERA.search(getattr(i.light, "text", ""))
        if dark is not None and camera.upper() in dark[1]:
            return f"No light in this picture. Examine the exposure and the lens of {name}."
        return page_names(step_text) or "No new picture with light. Wait."
    if i.state == "ending":
        return ENDS_TEXT
    if i.board_busy:
        return BOARD_REASON
    if i.refused:
        return "The strobe did not arm: no light. See the reason at the left."
    if i.ended:
        return "The light ended."
    return "No light: the focus step did not start."


# ---------------------------------------------------------------- the step


@dataclass(slots=True)
class Shown:
    """The last value of one camera."""

    reading: Any
    t_ns: int
    best: float


@dataclass(slots=True)
class _Run:
    """One start of the step."""

    lit: bool = False  # the core accepted the light: its state was not "off"
    #: For each camera its last value.
    values: dict[str, Shown] = field(default_factory=dict)
    text: str = ""


class FocusStep(QObject):
    """The commands of the page. ``state``: idle, starting (the click), active (the core told that
    the step is active), ending (the end is sent), or late (the core did not confirm the end)."""

    changed = Signal()
    #: The light of the step is on: from now, the user possibly turns a lens (issue #616).
    lenses_open = Signal()

    def __init__(self, proxy: Any, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.proxy = proxy
        self.state = "idle"
        self.light: Any | None = None
        self.refused = ""
        self.ended = ""
        #: The user told in this session that the focus is set.
        self.done = False
        self.phase = "off"  # of the pictures of the board
        #: The page "Camera calibration" has the focus step of the core, for its light. The main
        #: window sets it.
        self.taken: Callable[[], bool] = lambda: False
        self.best: dict[tuple[str, str], float] = {}
        self.run = _Run()
        self.core_active = False  # the last ``FocusEvent``
        self._arm_step = False  # the last ``ArmState`` is of the step; False after its end
        self._by_arm = False  # the end that waits is for a step that only the arm state showed
        self._timer = QTimer(self)  # it sends nothing: it only makes the state "late"
        self._timer.setSingleShot(True)
        self._timer.setInterval(END_ANSWER_MS)
        self._timer.timeout.connect(self._no_answer)
        events = proxy.events
        events.focus_step.connect(self._on_focus)
        events.watch_light.connect(self._on_light)
        events.arm_state.connect(self._on_arm)
        events.board_capture.connect(self._on_board)
        events.camera_status.connect(self._on_camera)

    @property
    def held(self) -> bool:
        """The page has the focus step of the core."""
        return self.state in ("starting", "active")

    @property
    def loose(self) -> bool:
        """The core has, or possibly has, a focus step that the page does not hold: its end was not
        confirmed, or the page did not start it. It blocks the start. The button and each way out
        send its end."""
        if self.state != "idle":
            return self.state == "late"
        if self.taken():
            return False
        # The pictures of the board use the same arm (``ArmState.step``).
        return self.core_active or (self._arm_step and self.phase not in BUSY_PHASES)

    @property
    def busy(self) -> bool:
        """The core has a focus step of this page, or possibly has one."""
        return self.state != "idle" or self.loose

    @property
    def can_be_set(self) -> bool:
        """The user saw a value in this run. Also after its end: the arm time can end while the
        user is at the unit."""
        return self.state not in ("ending", "late") and bool(self.run.values)

    # ------------------------------------------------------------------ the buttons

    def start(self, board: Any) -> None:
        """SAFETY: the click on the button that arms, and nothing else, calls this."""
        if self.busy or self.taken() or self.phase in BUSY_PHASES:
            return
        self.refused = self.ended = ""
        self.light, self.run = None, _Run()
        if self.proxy.command(cmd.UserActivity()) is False:
            return
        if self.proxy.command(cmd.SetFocusStep(True, board)) is False:
            return
        self.state = "starting"
        if self.proxy.command(cmd.ArmForCalibration(STEP)) is False:
            self.release()
        self.changed.emit()

    def set_done(self) -> None:
        """ "The focus is set"."""
        if self.can_be_set:
            self.done = True
            held = self.held
            self.end(DONE_TEXT)
            self.run = _Run()
            if not held:
                self.changed.emit()

    def end(self, why: str = ENDED_TEXT) -> None:
        """ "End the focus step". Also again, after an end without an answer."""
        if self.held or self.loose:
            self.proxy.command(cmd.UserActivity())
            self.release(why)

    def reset_best(self) -> None:
        """It sends nothing."""
        self.best.clear()
        for camera, shown in self.run.values.items():
            shown.best = shown.reading.value
            self.best[camera, shown.reading.source] = shown.best
        self.changed.emit()

    # ------------------------------------------------------------------ the end

    def release(
        self, why: str = ENDED_TEXT, *, refused: str = "", never_there: bool = False
    ) -> None:
        """End the step of the core, one time; again only after an end without an answer. Never
        raises: a page that hides must hide. ``never_there``: the core refused the start of the
        step, thus it has no end to confirm."""
        if not (self.held or self.loose):
            return
        self._by_arm = self.state == "idle" and not self.core_active
        self.state = "ending"
        self.refused, self.ended = refused, "" if refused else why
        self._timer.start()
        try:
            sent = self.proxy.command(cmd.SetFocusStep(False)) is not False
            if never_there or (not sent and self.proxy.state == "none"):  # no core: no step
                self._ended()
        except Exception:
            log.exception("the end of the focus step")
        self.changed.emit()

    def _ended(self) -> None:
        """The core has no step."""
        self._timer.stop()
        if self.state in ("ending", "late"):
            self.state = "idle"
            self.changed.emit()

    def _no_answer(self) -> None:
        """SAFETY: this is not an end. The strobe is possibly armed by the step."""
        if self.state == "ending":
            self.state = "late"
            self.changed.emit()

    def forget_end(self) -> None:
        """The user left the page: there is nothing to tell."""
        self.ended = self.refused = ""
        self.run = _Run()
        self.changed.emit()

    def session_gone(self) -> None:
        self._timer.stop()
        self.state, self.phase = "idle", "off"
        self.core_active = self._arm_step = False
        self.light, self.done, self.run = None, False, _Run()
        self.refused = self.ended = ""
        self.best.clear()
        self.changed.emit()

    # ------------------------------------------------------------------ the events

    def _on_focus(self, event: Any) -> None:
        self.core_active = event.active
        if not event.active:
            self._arm_step = False  # the arm state of before it does not count
            if self.state == "active":  # the core ended it
                self.state, self.ended = "idle", event.text or ENDED_TEXT
            elif self.state != "starting":  # else it is the end of the step before
                self._ended()
        elif self.held:
            self.state = "active"
            self.run.text = event.text
            if event.cameras:
                self.lenses_open.emit()
            for camera, reading in event.cameras.items():
                key = camera, reading.source
                self.best[key] = max(self.best.get(key, 0.0), reading.value)
                self.run.values[camera] = Shown(reading, event.t_ns, self.best[key])
        self.changed.emit()

    def _on_arm(self, arm: Any) -> None:
        self._arm_step = arm.step == STEP and can_be_armed(arm)
        if self._by_arm and not (self._arm_step or self.core_active):
            self._ended()

    def _on_light(self, event: Any) -> None:
        self.light = event
        if self.held and event.refused == STEP:
            # The core handles the start of the step first: without its event it has no step.
            self.release(refused=event.text, never_there=self.state == "starting")
            return
        if self.state == "active":  # before that, the event is of the step before
            if event.state != "off":
                self.run.lit = True
                if event.state == "on":
                    self.lenses_open.emit()
            elif self.run.lit:
                self.release(event.text or ENDED_TEXT)
                return
        self.changed.emit()

    def _on_board(self, event: Any) -> None:
        ended = self.phase in BUSY_PHASES and event.phase not in BUSY_PHASES
        if ended or event.start == "refused":
            self._arm_step = False  # the arm was for the pictures
        self.phase = event.phase
        if self.state == "starting" and event.phase in BUSY_PHASES:
            # In a pause, the core accepts the step: then its end has an answer.
            self.release(refused=event.text or BOARD_BUSY_TEXT, never_there=event.phase != "paused")
            return
        self.changed.emit()

    def _on_camera(self, status: Any) -> None:
        if self.held and not status.connected:
            self.release(f"Camera {status.camera.upper()} is not connected: the focus step ended.")


# ---------------------------------------------------------------- the display


class BestBar(QWidget):
    """The value against the best value: the filled part is the value, the mark with its triangle
    is the best value."""

    def __init__(self) -> None:
        super().__init__()
        self.part = 0.0
        self.colour = GREY
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:  # noqa: N802 (Qt name)
        return QSize(120, 30)

    def show_part(self, part: float, colour: str) -> None:
        self.part, self.colour = min(max(part, 0.0), 1.0), colour
        self.update()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 (Qt name)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        best = self.width() - 10.0
        track = QRectF(0, 10, best, self.height() - 10)
        painter.setBrush(QColor(style.NEUTRAL))
        painter.drawRect(track)
        painter.setBrush(QColor(self.colour))
        painter.drawRect(QRectF(0, 10, best * self.part, self.height() - 10))
        painter.setBrush(QColor("#ffffff"))
        painter.drawRect(QRectF(best - 2, 6, 4, self.height() - 6))
        painter.drawPolygon(
            QPolygonF([QPointF(best - 8, 0), QPointF(best + 8, 0), QPointF(best, 9)])
        )


class FocusPanel(QWidget):
    """One camera. The value is first: it stays on the screen when the page scrolls."""

    def __init__(self, camera: str) -> None:
        super().__init__()
        self.camera = camera
        self.title = ElidedLabel(f"Camera {camera.upper()}")
        self.value = ElidedLabel("-")
        self.word = ElidedLabel()
        self.bar = BestBar()
        self.best = ElidedLabel(min_text="best")
        self.source = text_label(name=f"focus_{camera}_source")
        self.picture = PictureLabel()
        self.picture.setMinimumSize(120, PICTURE_PX)
        self.reason = text_label(name=f"focus_{camera}_reason")
        self.reason.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.reason.setStyleSheet("background-color: #000000; padding: 6px;")
        self.reason.setMinimumHeight(PICTURE_PX)
        self.reason.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.MinimumExpanding)
        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(self.value)
        row.addWidget(self.word, 1)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(self.title)
        layout.addLayout(row)
        layout.addWidget(self.bar)
        layout.addWidget(self.best)
        layout.addWidget(self.source)
        layout.addWidget(self.picture, 1)
        layout.addWidget(self.reason, 1)
        self.setMinimumWidth(180)
        self._view: Any = None
        self.show_value(None, "")

    def show_value(self, shown: Shown | None, reason: str) -> None:
        """``shown`` None: no value now, for ``reason``. An old value never shows as a new one."""
        self.reason.setText("" if shown is not None else reason)
        self.reason.setVisible(shown is None)
        self.picture.setVisible(shown is not None)
        self.source.setVisible(shown is not None)
        if shown is None:
            self._view = None
            self.value.setText("-")
            self.word.setText("NO VALUE")
            set_css(self.word, f"color: {GREY};")
            self.bar.show_part(0.0, GREY)
            self.best.setText("best -")
            return
        reading = shown.reading
        text, colour = TRENDS[reading.trend]
        self.value.setText(number(reading.value))
        self.word.setText(f"{SYMBOLS[reading.trend]} {text}")
        set_css(self.word, f"color: {colour};")
        part = reading.value / shown.best if shown.best > 0 else 0.0
        self.bar.show_part(part, colour)
        self.best.setText(f"best {number(shown.best)}  ({round(100 * part)} % of it now)")
        self.source.setText(SOURCE_TEXTS[reading.source])
        set_css(self.source, f"color: {GREEN if reading.source == 'board' else style.WARNING};")
        if reading.view is not self._view:
            self._view = reading.view
            self.picture.show_view(reading.view)

    def set_window_width(self, width: int) -> None:
        set_px(self.title, scaled(WORD_PX, width) * 2 // 3, True)
        set_px(self.value, scaled(VALUE_PX, width), True)
        set_px(self.word, scaled(WORD_PX, width), True)
        set_px(self.best, scaled(WORD_PX, width) * 2 // 3, True)
        set_px(self.source, scaled(WORD_PX, width) // 2, True)
        set_px(self.reason, scaled(WORD_PX, width) * 2 // 3, True)


class FocusStepPage(StepPage):
    """The page (module text)."""

    reported = Signal(str)  # a text for the messages of the window

    def __init__(
        self, proxy: Any, step: FocusStep, store: Any, parent: QWidget | None = None
    ) -> None:
        super().__init__(StepKey.FOCUS, INTRO_TEXT, parent)
        self.proxy = proxy
        self.step = step
        self.kept = KeptBoard(store)
        #: What the widgets show now: see ``show_state``.
        self._shown: tuple[Any, ...] | None = None
        self._readings: list[Any] = [None, None]
        self.card = Card(CARD_TITLE)
        self.state_label = text_label(name="focus_text")
        self.keep_label = text_label(colour=AMBER, name="focus_keep")
        self.conditions_label = text_label(name="focus_conditions")
        self.caution_label = text_label(CAUTION_TEXT, style.WARNING, name="focus_caution")
        self.eyes_label = text_label(EYES_TEXT, style.WARNING)
        self.safety_label = text_label(SAFETY_TEXT, style.WARNING)
        self.start_button = push_button(START_BUTTON)
        self.start_button.clicked.connect(self._start)
        self.done_button = push_button(DONE_BUTTON, "End the step and mark it as done")
        self.done_button.clicked.connect(step.set_done)
        self.end_button = push_button(END_BUTTON, "The app ends the step without a mark")
        self.end_button.clicked.connect(lambda: step.end())
        self.board_button = push_button(
            BOARD_BUTTON, "Show the page Camera calibration: field Board"
        )
        self.board_button.clicked.connect(lambda: self.ask_main_window("camera_calibration"))
        for widget in (
            self.state_label,
            self.keep_label,
            self.caution_label,
            self.eyes_label,
            self.safety_label,
            self.start_button,
            self.done_button,
            self.end_button,
            self.conditions_label,
            self.board_button,
        ):
            self.card.rows.addWidget(widget)
        self.card.rows.addStretch(1)
        self.panels = {camera: FocusPanel(camera) for camera in CAMERAS}
        self.reset_button = push_button(RESET_BUTTON, "The best value starts again. No command.")
        self.reset_button.clicked.connect(step.reset_best)
        cameras = QHBoxLayout()
        cameras.setSpacing(12)
        for panel in self.panels.values():
            cameras.addWidget(panel, 1)
        right = QWidget()
        lines = QVBoxLayout(right)
        lines.setContentsMargins(0, 0, 0, 0)
        lines.addLayout(cameras, 1)
        lines.addWidget(self.reset_button, 0, Qt.AlignmentFlag.AlignRight)
        self._wide = True
        self.columns = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.columns.setSpacing(12)
        self.columns.addWidget(self.card, LEFT_PART)
        self.columns.addWidget(right, RIGHT_PART)
        self.body.addLayout(self.columns, 1)

    def _start(self) -> None:
        """SAFETY: the click, and the only call of the function that arms."""
        self.kept.look()
        if self.kept.board is not None:
            self.step.start(self.kept.board)

    def inputs(self, state: Mapping[str, Any]) -> FocusInputs:
        """``state``: what the main window knows."""
        step = self.step
        self.kept.look()
        return FocusInputs(
            board_ok=self.kept.board is not None,
            board_text=self.kept.text,
            board_busy=step.phase in BUSY_PHASES or step.taken(),
            state=step.state,
            light=step.light,
            refused=step.refused,
            ended=step.ended,
            was_done=step.done,
            loose=step.loose,
            **state,
        )

    def show_state(self, i: FocusInputs, connected: Mapping[str, bool]) -> None:
        """It changes the widgets only after a change, as ``CalibrationStepPage.show_state`` (issue
        #675)."""
        view, step, now = focus_view(i), self.step, self.proxy.now_ns()
        shown = {c: step.run.values.get(c) if view.lit else None for c in self.panels}
        shown = {
            c: None if one is None or now - one.t_ns > FRESH_NS else one for c, one in shown.items()
        }
        reasons = {
            c: picture_reason(c, i, connected.get(c, False), step.run.text) for c in self.panels
        }
        # A reading has an array: the object itself is compared, never with ``==``.
        readings = [None if one is None else one.reading for one in shown.values()]
        best = [None if one is None else one.best for one in shown.values()]
        reads = (view, i.loose, step.can_be_set, bool(step.run.values), best, reasons)
        same = all(a is b for a, b in zip(readings, self._readings, strict=True))
        if same and reads == self._shown:
            return
        self._shown, self._readings = reads, readings
        self.card.show_word(view.word, view.colour)
        self.state_label.setText(view.text)
        set_css(self.state_label, "color: #ffb0ab; font-weight: bold;" if view.problem else "")
        self.keep_label.setText(view.keep)
        self.keep_label.setVisible(bool(view.keep))
        self.conditions_label.setText(
            "\n".join(
                f"{'\N{CHECK MARK}' if ok else '\N{MULTIPLICATION X} MISSING:'} {text}"
                for ok, text in view.conditions
            )
        )
        self.conditions_label.setVisible(not view.held)
        self.start_button.setText(view.start)
        self.start_button.setVisible(bool(view.start))
        self.start_button.setEnabled(view.start_enabled)
        self.start_button.setToolTip(view.start)
        self.caution_label.setVisible(bool(view.start))
        self.board_button.setVisible(not view.held)
        self.done_button.setVisible(view.held or self.step.can_be_set)
        self.done_button.setEnabled(self.step.can_be_set)
        self.end_button.setVisible(view.held or i.loose)
        self.reset_button.setEnabled(bool(self.step.run.values))
        for camera, panel in self.panels.items():
            panel.show_value(shown[camera], reasons[camera])

    # ------------------------------------------------------------------ the end and the size

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802 (Qt name)
        """Each way that hides the page ends the step: another page, the list, a minimised window,
        the end of the app."""
        super().hideEvent(event)
        held = self.step.held
        self.step.release()
        if not event.spontaneous():  # else the user made the window small: the page comes back
            if held:
                self.reported.emit(LEFT_TEXT)
            self.step.forget_end()

    def set_window_width(self, width: int) -> None:
        super().set_window_width(width)
        for panel in self.panels.values():
            panel.set_window_width(width)
        set_px(self.keep_label, scaled(WORD_PX, width) * 2 // 3, True)
        for button in self.findChildren(ElidedButton):
            if button is not self.back_button:
                set_px(button, scaled(TEXT_PX, width), True)

    def complete_width(self) -> int:
        """The width that shows the longest button of the card complete."""
        margins = self.card.rows.contentsMargins()
        texts = (START_BUTTON, AGAIN_BUTTON, DONE_BUTTON, END_BUTTON, BOARD_BUTTON)
        widest = max(self.start_button.width_for(text) for text in texts)
        return widest + margins.left() + margins.right()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        part = self.width() * LEFT_PART / (LEFT_PART + RIGHT_PART)
        wide = self.width() >= WIDE_PX and part - 20 >= self.complete_width()
        if wide is not self._wide:
            self._wide = wide
            direction = QBoxLayout.Direction
            self.columns.setDirection(direction.LeftToRight if wide else direction.TopToBottom)
