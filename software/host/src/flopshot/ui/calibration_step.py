"""The step "Camera calibration" as a page (design 10.1, issue #637; docs/safety.md, section 2.3).

It replaced the tabs "Camera calibration" and "Pictures of the board" of the calibration window. At
the left: the state of the strobe, the warnings, the buttons and what is necessary. At the right:
the display of the pictures (``ui/board_capture.py``), which a person reads from the unit, 1 m to
2 m from the screen; the result with its reasons; and the values of the board
(``ui/calibration_values.py``). Below: the kept calibrations and the calculation from a folder
(``ui/calibration_files.py``).

SAFETY. This page can arm the strobe while a person goes to the unit. The rules:

- **Only a click on ``start_button`` arms** (``BoardStep.start``). Its text tells it, and the
  complete warning shows above it. No event, no timer, no key and no page that shows calls it.
- The click sends ``UserActivity`` and ``ArmAndStartBoardCapture``, and nothing else follows it: no
  event of the light sends a command. The core arms, waits for the light and starts the pictures,
  or it refuses (issue #638). ``BoardStep.asked`` is true until the answer to the click: the phase
  "start" (or another phase of the pictures, if they are in work already), or an event with
  ``start`` "refused". During the calculation the core does nothing with the command, and its answer
  is one more event with the phase "calculating" and no ``start``: the start did not go.
- **After "Calculate now"** a click on "Continue" sends nothing until the core answers.
- **The step ends one time** (``BoardStep.release``): with the button, when the page hides, when
  another window of the app opens, when the app window is made small, at the end of the session and
  of the app (``leave``); also when a camera is lost during the pictures. The end is
  ``EndBoardCapture(False)``, for the pictures and for a start that waits for its light, also for
  those that the page did not start.
- **After a pause**, ``EndBoardCapture(False)`` would drop the pictures that the core keeps. Thus a
  way out while "Continue" waits for the light sends ``Stop``, the command of the Stop button: it
  cancels the start, ends the arm and keeps the pictures. It never arms.
- **A refusal** (also a lost camera, a lost link, or 20 s without the light) ends the start and its
  arm in the core (issue #642): the page sends nothing. It shows "possibly on" until the core tells
  that this arm ended.
- **A way out in a pause or after a refused result keeps the pictures** (decision of the owner):
  the page sends no ``EndBoardCapture(False)``, and ``Stop`` if the strobe is not known to be off.
  Only the button "End without a result" drops them. When the page shows again, nothing starts:
  only a new click on "Continue" arms.
- **A fault** opens its window without a click of the user. It keeps the pictures too, also those of
  a cycle that runs (``fault``).
- **An end counts only when the core confirms it**: the answer to the click, the phase "off", and
  after a ``Stop`` the arm state that the controller confirmed.
  Without the answer the state is "late": the word is "possibly on", no start is possible, and the
  button and each way out send the end again.
- Stop (Esc) makes a pause: the pictures stay, and only a new click on the button continues.
- **The live view sends nothing** (issue #665). ``BoardLiveEvent`` goes to the display only. In the
  mode "still" the core starts each pose, not the page. ``set_pose_time`` sends only
  ``SetBoardPoseTime``, at a click, and the core refuses it when the pictures do not run by the
  time: it never arms, starts or flashes.

``board_view`` is a pure function: the words of the page.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QHideEvent, QResizeEvent, QShowEvent
from PySide6.QtWidgets import QBoxLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from flopshot.core import commands as cmd
from flopshot.core.board_capture import OTHER_STILL_S
from flopshot.core.watch_light import POSSIBLY_ON as STOP_DOUBT
from flopshot.ui import style
from flopshot.ui.board_capture import CYCLE, SAFETY_TEXT, PoseDisplay, ResultCard, TextRuler
from flopshot.ui.board_mode import CONTINUE_TEXTS, STILL, TIME, PoseTimeRow
from flopshot.ui.calibration_files import FolderCard, StoredCard
from flopshot.ui.calibration_values import (
    CaptureValues,
    SpacingOffer,
    ValuesCard,
    optics_text,
)
from flopshot.ui.fit import LOOK_CHANGES, ElidedButton
from flopshot.ui.focus_step import (
    AMBER,
    CORE_AGAIN,
    CORE_NO_WAY,
    END_ANSWER_MS,
    GREEN,
    GREY,
    KEEP_S,
    KEEP_TEXT,
    LOST_TEXT,
    NO_R_TEXT,
    NO_SESSION_TEXT,
    RED,
    STILL_ARMED_NO_R_TEXT,
    TEE_BEFORE_TEXT,
    WAIT_NOTE,
    WAIT_TRIGGER,
    FocusInputs,
    FocusStep,
    base_conditions,
    possibly_on,
    r_text,
)
from flopshot.ui.page_names import page_names
from flopshot.ui.setting_editors import set_css, text_label
from flopshot.ui.setup_light import POSSIBLY_ON_WORD
from flopshot.ui.setup_steps import StepKey
from flopshot.ui.status import is_unconfirmed
from flopshot.ui.step_page import TEXT_PX, Card, StepPage, push_button, set_px
from flopshot.ui.stop_path import send_stop
from flopshot.ui.top_bar import scaled

log = logging.getLogger(__name__)

STEP = "calibration"  # ``ArmState.step``

INTRO_TEXT = (
    "The app takes pictures of the board with the strobe and calculates the lenses and the "
    "position of the two cameras. Set the focus of the lenses first: a new focus makes each "
    "earlier camera calibration not valid."
)
CARD_TITLE = "Light and strobe"
START_BUTTON = "Start the pictures: this arms the strobe"
AGAIN_BUTTON = "Start them again: this arms the strobe"
CONTINUE_BUTTON = "Continue with these pictures: this arms the strobe"
CALCULATE_BUTTON = "Calculate now"
NO_RESULT_BUTTON = "End without a result"
END_BUTTON = "End"
FOCUS_BUTTON = "Focus of the lenses..."

#: Above the button (docs/safety.md, section 2.3, "The arm of a calibration step").
CAUTION_TEXT = (
    "CAUTION: this button arms the strobe. The flashes start immediately after the click, or some "
    "seconds after it. Then the calibration flashes come without a key, possibly without a "
    "countdown. Before you click: no eyes nearer than 100 mm to the emitters."
)
#: The other sentences for the eyes are in ``SAFETY_TEXT``.
EYES_TEXT = "A person is at the unit while the strobe is armed. You cannot see the flashes."
FIELD_TEXT = "Give its file in the field Board of this page, and its measured sizes."
BEFORE_TEXT = (
    "The button stops an arm that is on, also a shot that is in work. Then the strobe flashes only "
    "for the pictures, and the ball gate stays closed: no shot. You do not push R. When you leave "
    "this page, the app ends the step."
)
ON_TEXT = (
    "The strobe flashes only for the pictures: watch flashes, and two short calibration flash "
    "sequences for each pose. The ball gate stays closed: no shot. Stop (Esc) makes a pause and "
    "keeps the pictures. When you leave this page, the app ends the step."
)
#: In the mode "still" (docs/safety.md, section 2.5, "The automatic picture").
ON_STILL_TEXT = (
    "The calibration flashes come without a countdown when the board is still: in the box, or for "
    f"{OTHER_STILL_S:.0f} s at another place."
)
STARTS_TEXT = "The app starts the step. Wait."
ENDS_TEXT = "The step ends. Wait."
ENDED_TEXT = "The camera calibration step ended."
LOOSE_TEXT = (
    "The app did not confirm the end of the camera calibration step. The strobe possibly flashes: "
    f'keep away from the emitters. Push "{NO_RESULT_BUTTON}" again, or push Stop (Esc).'
)
FOCUS_LOOSE_TEXT = (
    "The app did not confirm the end of the focus step. The strobe possibly flashes: keep away "
    f'from the emitters. Push "{NO_RESULT_BUTTON}", or push Stop (Esc).'
)
FOCUS_BUSY_TEXT = "The focus step is in work or ends. Wait, or end it on its page."
CALCULATING_TEXT = (
    "The app calculates. It takes no more pictures. When you leave this page, the calculation goes "
    "on, and a good result becomes the active camera calibration."
)
#: The pictures stay until the end: after a pause or a refused result.
KEPT_TEXT = (
    "The app keeps the pictures until the end of the session, also when you leave this page. To "
    "start with no pictures, end this step first."
)
NO_WAY_TEXT = (
    "The step is ended, and R operates as before. Go on with the next step of the setup, or end "
    "the session, correct the reason and start a new one."
)
USER_STOP_TEXT = "You pushed Stop before the first picture: the app takes no pictures."
CAMERA_TEXT = "Camera {name} is not connected: the camera calibration step ended."
FAULT_TEXT = "A fault of the controller stopped the pictures."
#: After a refusal, while the controller did not confirm that the strobe is off.
DOUBT_TEXT = (
    "The strobe is possibly armed: the app waits for the answer of the controller. Keep away from "
    "the emitters."
)
ARMED_NOW_TEXT = "The strobe is armed now."
REFUSED_WORD, REFUSED_ARMED_WORD = "refused", "refused, but armed"
#: In a pause, the core holds the ball gate closed: an arm of the user starts no shot.
PAUSE_R_TEXT = (
    "R arms the strobe, but the app keeps the ball gate closed until you end this step: no shot."
)
PAUSE_GATE_TEXT = "The app keeps the ball gate closed until you end this step."
LEFT_TEXT = "The camera calibration step ended: its page does not show any more."
#: The core holds the ball gate for the pictures that it keeps, thus it can refuse R.
LEFT_KEPT_TEXT = (
    "The app keeps the pictures of the camera calibration until the end of the session. To "
    "continue with them, show its page again. If R does not arm, push "
    f'"{NO_RESULT_BUTTON}" on that page.'
)

#: These phases need the strobe, or wait for a new click.
BUSY_PHASES = CYCLE | {"paused", "calculating"}
#: The core keeps pictures, and it can go on with them.
KEPT_PHASES = frozenset({"paused", "failed"})
#: (ns) The core answers a click on "-" or "+" in this time.
POSE_ANSWER_NS = 1_000_000_000
PX = (16, 26)
LEFT_PART, RIGHT_PART = 34, 66
WIDE_PX = 900
#: While the display shows, it stays beside the card if it has this width or more (px).
DISPLAY_MIN_PX = 480
#: While the display shows, the card and the display fit in the height of the page (``_fit_card``):
#: the card gets more width, in steps of this (px). Then the letters get smaller, in this sequence:
#: (the letters of the card in px, the part of the size of the letters of the display).
CARD_STEP_PX = 24
SMALLER = ((0, 1.0), (1, 1.0), (2, 1.0), (2, 0.9), (2, 0.8), (3, 0.7))


# ---------------------------------------------------------------- the words


@dataclass(frozen=True, slots=True)
class BoardInputs(FocusInputs):
    """What the main window knows, and the state of ``BoardStep`` (``state``)."""

    phase: str = "off"
    can_continue: bool = False
    #: ``BoardCaptureEvent.trigger`` of the pictures that run.
    trigger: str = TIME
    #: The text of the core while the start waits for the light.
    waiting: str = ""
    #: Of the page "Focus of the lenses": "", "busy", or "loose": its end is not confirmed.
    focus: str = ""
    #: The state of the optics and the two marks.
    optics: str = ""
    optics_problem: str = ""


@dataclass(frozen=True, slots=True)
class BoardView:
    word: str
    colour: str
    text: str
    conditions: tuple[tuple[bool, str], ...] = ()
    start: str = ""  # the text of the button that arms, or "": no button
    start_enabled: bool = False
    end: str = ""  # the text of the button that ends the step, or ""
    calculate: bool = False
    keep: str = ""
    problem: bool = False


def conditions(i: BoardInputs) -> tuple[tuple[bool, str], ...]:
    optics = f"Optics: {i.optics}. {i.optics_problem}".rstrip()
    found = [*base_conditions(i, FIELD_TEXT), (not i.optics_problem, optics)]
    if i.focus:
        found.append((False, FOCUS_BUSY_TEXT))
    return tuple(found)


def _refusal(text: str, button: str) -> str:
    """The reason of the core, with the way out of this page."""
    text = page_names(text).replace(CORE_NO_WAY, NO_WAY_TEXT)
    return text.replace(CORE_AGAIN, f'Then push "{button}".')


def _after(text: str) -> str:
    """The text of an end. The doubt of the event is over: else the word is "possibly on"."""
    return page_names(text.replace(STOP_DOUBT, "").strip())


def _r_text(i: BoardInputs) -> str:
    """What R does now. The core holds the ball gate closed in a pause, and in an arm from before
    the result: then R does not arm for a shot."""
    if not i.connected:
        return ""
    paused = i.phase == "paused"
    if i.armed and i.phase != "off":
        parts = (STILL_ARMED_NO_R_TEXT, "" if i.can_arm else NO_R_TEXT, PAUSE_GATE_TEXT)
        return " ".join(text for text in parts[: 3 if paused else 2] if text)
    if i.phase in KEPT_PHASES:
        return NO_R_TEXT if not i.can_arm else PAUSE_R_TEXT if paused else r_text(i)
    return r_text(i)


def _refused_view(i: BoardInputs, start: str) -> tuple[str, str]:
    """The word and the text of a refusal, with the state of the strobe."""
    text = _refusal(i.refused, start)
    if i.unconfirmed:
        return POSSIBLY_ON_WORD, f"{text} {DOUBT_TEXT}"
    if i.armed:
        before = TEE_BEFORE_TEXT if i.tee_arm else BEFORE_TEXT
        return REFUSED_ARMED_WORD, f"{text} {ARMED_NOW_TEXT} {before}"
    return REFUSED_WORD, text


def board_view(i: BoardInputs) -> BoardView:
    lists = conditions(i)
    ready = all(ok for ok, _ in lists)
    light = getattr(i.light, "state", "off")
    waits = i.state == "arming"
    cycle = i.phase in CYCLE
    lit = (waits or cycle) and i.state != "ending"
    end = "" if i.phase == "off" and not waits else NO_RESULT_BUTTON
    if i.phase == "done":
        end = END_BUTTON
    if i.phase == "calculating" or i.state == "ending":
        end = ""
    keep = ""
    if lit and light != "off" and i.seconds is not None and i.seconds < KEEP_S and i.connected:
        keep = KEEP_TEXT.format(seconds=i.seconds)
    start = CONTINUE_BUTTON if i.can_continue else START_BUTTON
    if not i.can_continue and (i.ended or i.refused or i.phase == "done"):
        start = AGAIN_BUTTON
    free = i.state == "idle" and not i.loose and i.focus != "loose"
    enabled = ready and free and not cycle and i.phase != "calculating"
    calculate = i.state == "idle" and (cycle or i.phase in ("paused", "failed"))
    if i.loose or i.focus == "loose" or possibly_on(i, lit):
        text = page_names(getattr(i.light, "text", ""))
        if i.loose or i.focus == "loose":
            text = LOOSE_TEXT if i.loose else FOCUS_LOOSE_TEXT
            end = end or NO_RESULT_BUTTON
        text = text if i.connected else LOST_TEXT
        button = "" if lit or not free or i.phase == "calculating" else start
        return BoardView(
            POSSIBLY_ON_WORD,
            style.WARNING,
            text,
            lists,
            button,
            False,  # no new start before the end of the strobe is confirmed
            end,
            problem=True,
        )
    if i.state == "arming":
        text = page_names(i.light.text) if light == "waiting" and i.light else i.waiting
        text = text or STARTS_TEXT
        note = WAIT_NOTE if "trigger can still" in text else f"{WAIT_TRIGGER} {WAIT_NOTE}"
        return BoardView("wait", AMBER, f"{text} {note}", lists, end=end, keep=keep)
    if i.session != "running":
        return BoardView("no session", GREY, NO_SESSION_TEXT, lists, START_BUTTON)
    word = "not known" if i.unconfirmed else "armed" if i.armed else "off"
    if cycle and i.state != "ending":
        on = light == "on" or (i.armed and not i.unconfirmed)
        word, colour = ("on", GREEN) if on else ("wait", AMBER)
        text = f"{ON_TEXT} {ON_STILL_TEXT}" if i.trigger == STILL else ON_TEXT
        return BoardView(word, colour, text, lists, end=end, calculate=calculate, keep=keep)
    if i.phase == "calculating":
        return BoardView(word, GREY, CALCULATING_TEXT, lists)
    if i.refused:
        word, text = _refused_view(i, start)
        colour = style.WARNING if i.unconfirmed else RED
        enabled = enabled and not i.unconfirmed  # no new start before the state is confirmed
        return BoardView(
            word, colour, text, lists, start, enabled, end, calculate=calculate, problem=True
        )
    if i.state == "ending":
        return BoardView("wait", GREY, ENDS_TEXT, lists, start)
    if i.phase in KEPT_PHASES:
        text = f"{_after(i.ended)} {KEPT_TEXT} {_r_text(i)}".strip()
        return BoardView(word, GREY, text, lists, start, enabled, end, calculate=calculate)
    if i.ended or i.phase == "done":
        text = f"{_after(i.ended)} {_r_text(i)}".strip()
        return BoardView(word, GREY, text, lists, start, enabled, end)
    now = f"{ARMED_NOW_TEXT} " if i.armed else ""
    text = (
        f"{now}{TEE_BEFORE_TEXT if i.tee_arm else BEFORE_TEXT}"
        if ready
        else "Something is missing: see the list below."
    )
    return BoardView(word, GREY, text, lists, start, enabled, end)


# ---------------------------------------------------------------- the step


class BoardStep(QObject):
    """The commands of the page. ``state``: idle, arming (the click: the core arms and waits for the
    light), ending (the end is sent), or late (the core did not confirm the end). While the pictures
    are in work the state is idle: ``phase`` of the core tells it."""

    changed = Signal()

    def __init__(self, proxy: Any, focus: FocusStep, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.proxy = proxy
        self.focus = focus  # of the page "Focus of the lenses": only one of the two operates
        self.state = "idle"
        self.phase = "off"
        self.last: Any | None = None  # the last ``BoardCaptureEvent``
        self.solved: Any | None = None  # the last one with a result, until the next start
        self.light: Any | None = None
        self.refused = ""
        self.ended = ""
        #: The click, or a start of the core that waits, has no answer: the pictures or a refusal.
        self.asked = False
        self._asked_ns = 0  # the time of the click (app clock)
        self._board_waits = False  # the end of the pictures is sent, without an answer
        self._released = False  # the end is sent during the calculation: it goes on
        self._keeps = False  # the end on its way keeps pictures of the core: a way out ends them
        self._arm: Any | None = None  # the last ``ArmState``
        #: A Stop has no confirmed answer: "" (none is on its way), "sent", or "seen" (the arm state
        #: showed that the core has it).
        self._stop_answer = ""
        self.calculate_sent = False
        #: The times of a pose that the clicks asked for, without an answer of the core, and the
        #: time of the last click (app clock).
        self._pose_asked: list[float] = []
        self._pose_asked_ns = 0
        self._timer = QTimer(self)  # it sends nothing: it only makes the state "late"
        self._timer.setSingleShot(True)
        self._timer.setInterval(END_ANSWER_MS)
        self._timer.timeout.connect(self._no_answer)
        events = proxy.events
        events.arm_state.connect(self._on_arm)
        events.watch_light.connect(self._on_light)
        events.board_capture.connect(self._on_board)
        events.camera_status.connect(self._on_camera)

    @property
    def loose(self) -> bool:
        return self.state == "late"

    @property
    def held(self) -> bool:
        """There is something to end."""
        if self.state == "ending":
            return self._keeps
        if self.state != "idle":
            return True
        return self.phase != "off" and not (self.phase == "calculating" and self._released)

    @property
    def waits_for_stop(self) -> bool:
        """A Stop is sent, and the controller did not confirm that the strobe is off."""
        return bool(self._stop_answer)

    @property
    def refused_arm(self) -> bool:
        """The core refused the start, and it did not tell yet that the arm of this start ended:
        that comes directly after the refusal."""
        light = self.light
        waits = light is not None and light.state == "waiting" and STEP in light.users
        by_step = self._arm is not None and self._arm.step == STEP
        return bool(self.refused) and (waits or by_step)

    @property
    def can_continue(self) -> bool:
        """The core has pictures of a pause or of a refused result."""
        event = self.last
        return self.phase in KEPT_PHASES and bool(getattr(event, "can_continue", False))

    @property
    def pose_time(self) -> float | None:
        """The time of a pose (s) while it can change: the pictures run by the time."""
        event = self.last
        if self.state != "idle" or self.phase not in CYCLE or event.trigger != TIME:
            return None
        return self._pose_asked[-1] if self._pose_asked else event.pose_s

    # ------------------------------------------------------------------ the buttons

    def start(self, values: CaptureValues) -> None:
        """SAFETY: the click on the button that arms, and nothing else, calls this."""
        if self.state != "idle" or self.phase in CYCLE | {"calculating"} or self.focus.busy:
            return
        if self.calculate_sent:  # the calculation comes: the core would not start the pictures
            return
        resume = self.can_continue
        self.refused = self.ended = ""
        self.light = None
        if not resume:
            self.solved = None
        if self.proxy.command(cmd.UserActivity()) is False:
            return
        self._asked_ns = self.proxy.now_ns()
        sent = self.proxy.command(
            cmd.ArmAndStartBoardCapture(
                cmd.StartBoardCapture(
                    board=values.board,
                    optics=values.optics,
                    optics_note=values.optics_note,
                    pose_s=values.pose_s,
                    uncertainty=values.uncertainty,
                    resume=resume,
                    trigger=values.trigger,  # type: ignore[arg-type]
                    camera_spacing_m=values.camera_spacing_m,
                    camera_height_m=values.camera_height_m,
                )
            )
        )
        if sent is not False:
            self.state, self.asked = "arming", True
        self.changed.emit()

    def calculate(
        self,
        board: Any,
        camera_spacing_m: float | None = None,
        camera_height_m: float | None = None,
    ) -> None:
        """ "Calculate now": with the sizes of the board, the camera spacing and the height of the
        cameras of now."""
        if self.state != "idle" or self.phase in ("off", "done", "calculating"):
            return
        if self.calculate_sent:
            return
        self.refused = ""
        self.calculate_sent = True
        self.proxy.command(cmd.UserActivity())
        self.proxy.command(cmd.EndBoardCapture(True, board, camera_spacing_m, camera_height_m))
        self.changed.emit()

    def set_pose_time(self, seconds: float) -> None:
        """A click on "less" or "more". It never arms and never starts the pictures. It can change
        the end of the phase "move" of now; the core keeps 3 s or more before the next flashes."""
        if self.pose_time is None:
            return
        if self.proxy.command(cmd.SetBoardPoseTime(seconds)) is not False:
            self._pose_asked.append(seconds)
            self._pose_asked_ns = self.proxy.now_ns()
        self.changed.emit()

    def _not_answered(self, event: Any) -> list[float]:
        """The clicks for the time of a pose that ``event`` does not answer: the core answers them
        one after the other. Its event for another reason comes between them with the value of
        before. Another value is that of the core: it has the last word."""
        asked, last = self._pose_asked, self.last
        if event.pose_s in asked:
            return asked[asked.index(event.pose_s) + 1 :]
        waits = self.proxy.now_ns() - self._pose_asked_ns < POSE_ANSWER_NS
        same = last is not None and last.pose_s == event.pose_s and event.phase in CYCLE
        return asked if waits and same else []

    def end(self) -> None:
        """The end button. Also again, after an end without an answer."""
        if self.focus.loose:
            self.focus.end()
        if self.held:
            if not self.waits_for_stop:  # never an activity before a Stop (``stop_path``)
                self.proxy.command(cmd.UserActivity())
            self.release()

    def user_stop(self) -> None:
        """The main window sent the Stop of the user. It cancels a start that waits for its light:
        this is no refusal. It sends no second Stop."""
        if self.state == "arming":
            self.release(USER_STOP_TEXT, keep=True, stopped=True)

    def fault(self) -> None:
        """The window of a fault opened by itself. The strobe stops, and the pictures stay."""
        if self.state == "idle" and self.phase in CYCLE:
            self.release(FAULT_TEXT, keep=True)
        elif self.state != "ending":  # the window comes to the front one more time
            self.leave(FAULT_TEXT)

    def leave(self, why: str = ENDED_TEXT) -> None:
        """A way out of the page. The pictures of a pause and of a refused result stay in the core,
        and the strobe is off after it. Each other phase ends."""
        keep = self.phase in KEPT_PHASES
        if keep and (self.state == "ending" or (self.state == "idle" and self._is_off(self._arm))):
            return  # the strobe is off, or its Stop is sent
        self.release(why, keep=keep)

    # ------------------------------------------------------------------ the end

    def release(self, why: str = ENDED_TEXT, *, keep: bool = False, stopped: bool = False) -> None:
        """End the step of the core, one time; again only after an end without an answer. Never
        raises: a page that hides must hide. ``keep``: the pictures of a pause or of a refused
        result stay; a Stop ends the arm and a start that waits. ``stopped``: the user sent it."""
        if not self.held:
            return
        before = self.state
        # The core tells their end: it has them, or a start is on its way.
        pictures = self.asked or self.phase != "off" or self._keeps
        board = pictures and not keep
        if self.phase == "calculating" and before == "idle":
            self._released = True  # it goes to its end: there is nothing to confirm
        else:
            self._board_waits = board or (before == "late" and self._board_waits)
            board = self._board_waits
            self._keeps = keep and pictures
            self.state = "ending"
            self._timer.start()
        self.refused, self.ended = "", why
        stop = keep and self.phase in KEPT_PHASES | CYCLE
        if before == "late":
            stop = self.waits_for_stop or (stop and self.asked)
        try:
            if stopped or stop:
                self._wait_for_stop()
            sent = True
            if stop and not stopped:  # SAFETY: first
                sent = send_stop(self.proxy).sent
            if board:
                sent = self.proxy.command(cmd.EndBoardCapture(False)) is not False and sent
            if not sent and self.proxy.state == "none":  # no core: no step
                self.asked = self._board_waits = False
                self._stop_answer = ""
            self._confirm()
        except Exception:
            log.exception("the end of the camera calibration step")
        self.changed.emit()

    def _wait_for_stop(self) -> None:
        """The answer of the controller to a Stop. Only an arm state after it counts: the core
        tells first that the stop is on its way."""
        arm = self._arm
        off = self._is_off(arm) and arm is not None and arm.state == "fault"
        seen = arm is not None and (arm.state == "stopped" or is_unconfirmed(arm))
        self._stop_answer = "" if off else "seen" if seen else "sent"

    @staticmethod
    def _is_off(arm: Any) -> bool:
        known = arm is not None and arm.state in ("idle", "fault")
        return known and not arm.armed and not is_unconfirmed(arm)

    def _confirm(self) -> None:
        """The step is over when the core told each end."""
        waits = self.asked or self._board_waits or self.waits_for_stop or self.phase in CYCLE
        if self.state in ("ending", "late") and not waits:
            self._timer.stop()
            self.state, self._keeps = "idle", False

    def _no_answer(self) -> None:
        """SAFETY: this is not an end. The strobe is possibly armed by the step."""
        if self.state == "ending":
            self.state = "late"
            self.changed.emit()

    def forget_end(self) -> None:
        """The user left the page: there is nothing to tell. The last result stays."""
        self.ended = self.refused = ""
        self.changed.emit()

    def session_gone(self) -> None:
        self._timer.stop()
        self.state, self.phase = "idle", "off"
        self.asked = self._board_waits = False
        self._released = self.calculate_sent = self._keeps = False
        self._stop_answer, self._arm = "", None
        self.last = self.solved = self.light = None
        self._pose_asked = []
        self.refused = self.ended = ""
        self.changed.emit()

    # ------------------------------------------------------------------ the events

    def _on_arm(self, arm: Any) -> None:
        refused_arm, self._arm = self.refused_arm, arm
        if not self._stop_answer:
            if refused_arm and not self.refused_arm:
                self.changed.emit()
            return
        if arm.state == "stopped" or is_unconfirmed(arm):
            self._stop_answer = "seen"
        elif self._is_off(arm) and (self._stop_answer == "seen" or arm.state == "fault"):
            self._stop_answer = ""
            self._confirm()
            self.changed.emit()

    def _on_light(self, event: Any) -> None:
        """Only for the words of the page. SAFETY: no command goes from here (issue #638)."""
        self.light = event
        self.changed.emit()

    def _not_taken(self, event: Any) -> bool:
        """The core got the click during the calculation: it did nothing with it, and it told its
        state one more time. SAFETY: the event of the start of the calculation is not this answer.
        The core possibly gets the click after a short calculation, and then it arms. That event is
        the first one with this phase, and it is possibly older than the click."""
        return self.phase == event.phase == "calculating" and event.t_ns >= self._asked_ns

    def _on_board(self, event: Any) -> None:
        not_taken = self._not_taken(event)
        before = self.phase
        self._pose_asked = self._not_answered(event)
        self.last, self.phase = event, event.phase
        self.calculate_sent = False
        if event.phase != "calculating":
            self._released = False
        if event.result is not None:
            self.solved = event
        if event.phase in CYCLE:
            self.solved = None
        if event.start == "waiting":
            self.asked = True
            if self.state == "idle":
                self.state = "arming"
        elif event.start == "refused" or event.phase in CYCLE or not_taken:  # the answer
            self.asked = False
            if self.state == "arming":
                self.state, self.refused = "idle", event.text if event.start else ""
        if event.phase in ("off", "calculating") and not self.asked:
            if event.phase == "off" and event.start is None:
                by_core = not self._board_waits and before != "off" and not self.refused
                if by_core or (self._board_waits and self.ended == ENDED_TEXT):
                    self.ended = event.text or ENDED_TEXT  # it tells where the pictures are
            self._board_waits = False
        self._confirm()
        self.changed.emit()

    def _on_camera(self, status: Any) -> None:
        """The core only pauses the pictures. A start that waits for its light needs no command: the
        core cancels it and tells the reason (a Stop from here would be the second one)."""
        if not status.connected and self.state == "idle" and self.phase in CYCLE:
            self.release(CAMERA_TEXT.format(name=status.camera.upper()))


# ---------------------------------------------------------------- the page


class CalibrationStepPage(StepPage):
    """The page (module text)."""

    reported = Signal(str)  # a text for the messages of the window

    def __init__(
        self,
        proxy: Any,
        step: BoardStep,
        store: Any,
        calibration_root: Callable[[], Path],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(StepKey.CAMERA_CALIBRATION, INTRO_TEXT, parent)
        self.proxy = proxy
        self.step = step
        self.card = Card(CARD_TITLE)
        self.state_label = text_label(name="calibration_text")
        self.keep_label = text_label(colour=AMBER, name="calibration_keep")
        self.conditions_label = text_label(name="calibration_conditions")
        self.caution_label = text_label(CAUTION_TEXT, style.WARNING, name="calibration_caution")
        self.eyes_label = text_label(EYES_TEXT, style.WARNING)
        self.safety_label = text_label(SAFETY_TEXT, style.WARNING)
        self.mode_label = text_label(name="calibration_mode")
        self.start_button = push_button(START_BUTTON)
        self.start_button.clicked.connect(self._start)
        self.calculate_button = push_button(
            CALCULATE_BUTTON,
            "Calculate with the pictures until now, the sizes of the board and the spacing",
        )
        self.calculate_button.clicked.connect(self._calculate)
        self.end_button = push_button(NO_RESULT_BUTTON)
        self.end_button.clicked.connect(lambda: step.end())
        self.focus_button = push_button(FOCUS_BUTTON, "Show the page Focus of the lenses")
        self.focus_button.clicked.connect(lambda: self.ask_main_window("focus"))
        for widget in (
            self.state_label,
            self.keep_label,
            self.caution_label,
            self.eyes_label,
            self.safety_label,
            self.mode_label,
            self.start_button,
        ):
            self.card.rows.addWidget(widget)
        # The two buttons that never arm have one line: the card must fit in the height of the page.
        self.ends = QHBoxLayout()
        self.ends.setSpacing(6)
        self.ends.addWidget(self.calculate_button, 1)
        self.ends.addWidget(self.end_button, 1)
        self.card.rows.addLayout(self.ends)
        self.pose_row = PoseTimeRow()
        self.pose_row.asked.connect(self._pose_time)
        self.card.rows.addWidget(self.pose_row)
        self.card.rows.addWidget(self.conditions_label)
        self.card.rows.addWidget(self.focus_button)
        self.card.rows.addStretch(1)
        self._ruler = TextRuler(self)
        self.display = PoseDisplay(proxy)
        proxy.events.board_live.connect(self.display.show_live)  # it only shows (issue #665)
        self.result_card = ResultCard()
        self.values = ValuesCard(store)
        self.offer = SpacingOffer(self.values)
        self.result_card.add_offer(self.offer)
        self.stored = StoredCard(proxy, calibration_root)
        self.folder = FolderCard(proxy, store, calibration_root, self.values)
        self.folder.kept.connect(self.stored.refresh)
        self.values.changed.connect(step.changed)
        self.right = right = QWidget()
        lines = QVBoxLayout(right)
        lines.setContentsMargins(0, 0, 0, 0)
        lines.setSpacing(8)
        lines.addWidget(self.display)
        lines.addWidget(self.result_card)
        lines.addWidget(self.values)
        lines.addWidget(self.stored)
        lines.addWidget(self.folder)
        lines.addStretch(1)  # a high card at the left must not pull the display down
        self._wide = True
        self._display_width = 0
        self._waits = False  # ``_arrange_later`` is on its way
        self._card_key: Any = None  # what the last ``_fit_card`` used, and its result
        self._card_width = 0
        self.columns = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.columns.setSpacing(12)
        self.columns.addWidget(self.card, LEFT_PART)
        self.columns.addWidget(right, RIGHT_PART)
        self.columns.setAlignment(self.card, Qt.AlignmentFlag.AlignTop)
        self.body.addLayout(self.columns, 1)
        self.scroll.viewport().installEventFilter(self)  # its height is the room of the display
        # Always there: the texts can need the bar at the full width and not at the width beside it.
        # Then Qt shows and hides it without an end, until the app stops (stack overflow).
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self._told = False  # the message of the way out is there
        self._seen: Any = None  # the last event that the page showed
        #: What the widgets show now (``_reads``), and the texts of the display in the last
        #: ``_arrange``. None: not known.
        self._shown: tuple[Any, ...] | None = None
        self._arranged: tuple[Any, ...] | None = None

    # ------------------------------------------------------------------ the buttons

    def _start(self) -> None:
        """SAFETY: the click, and the only call of the function that arms."""
        values = self.values.take()
        if values is not None:
            self.step.start(values)

    def _calculate(self) -> None:
        """The calculation uses the optics of the start of the pictures, not those of the fields."""
        board = self.values.take_board()
        if board is not None:
            self.step.calculate(board, self.values.spacing_m(), self.values.height_m())

    def _pose_time(self, seconds: float) -> None:
        self.step.set_pose_time(seconds)
        self.values.pose_spin.setValue(seconds)  # "Continue" uses it too

    # ------------------------------------------------------------------ the state

    def unlock_focus(self) -> None:
        """The light of the focus step is on: the mark "Focus locked" goes away. This changes a
        value of the page only: it sends no command."""
        self.values.unlock_focus()

    def inputs(self, state: Mapping[str, Any]) -> BoardInputs:
        """``state``: what the main window knows."""
        step = self.step
        focus = step.focus
        kept = self.values.kept
        kept.look()
        board_text = kept.text
        if kept.board is not None:
            board_text += f" Expected camera spacing: {self.values.spacing_mm():.1f} mm."
        doubt = step.waits_for_stop or step.refused_arm
        state = {**state, "unconfirmed": state["unconfirmed"] or doubt}
        return BoardInputs(
            board_ok=kept.board is not None,
            board_text=board_text,
            state=step.state,
            light=step.light,
            refused=step.refused,
            ended=step.ended,
            loose=step.loose,
            phase=step.phase,
            can_continue=step.can_continue,
            trigger=getattr(step.last, "trigger", TIME),
            waiting=step.last.text if getattr(step.last, "start", None) == "waiting" else "",
            focus="loose" if focus.loose else "busy" if focus.busy else "",
            optics=optics_text(*self.values.optics()),
            optics_problem=self.values.optics_problem(),
            **state,
        )

    def _reads(self, i: BoardInputs, view: BoardView) -> tuple[Any, ...]:
        """All that ``show_state`` uses. Each value that it reads must be here: with the same values
        it does nothing. The time of the arm changes each second, and only ``view`` uses it."""
        step = self.step
        return (
            view,
            replace(i, seconds=None),
            # Each event is a new one: ``==`` compares the events themselves, not their arrays.
            step.last,
            step.solved,
            step.pose_time,
            step.calculate_sent,
            self.values.mode.trigger,
            self.isVisible(),  # the clock of the display runs only on a page that shows
        )

    def show_state(self, i: BoardInputs) -> None:
        """Each event of the tee watcher and each tick of the window comes here, some times each
        second during the pictures. The threads of the cameras wait while this code runs, thus it
        changes the widgets and their places only after a change (issue #675)."""
        view = board_view(i)
        reads = self._reads(i, view)
        if reads != self._shown:
            self._show(i, view)
            self._shown = reads
            self._arrange()
        elif self.display.texts() != self._arranged:  # a live text of the display
            self._arrange()

    def _show(self, i: BoardInputs, view: BoardView) -> None:
        step = self.step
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
        self.conditions_label.setVisible(bool(view.start))
        self.start_button.setText(view.start)
        self.start_button.setVisible(bool(view.start))
        self.start_button.setEnabled(view.start_enabled)
        self.start_button.setToolTip(view.start)
        self.caution_label.setVisible(bool(view.start))
        self.mode_label.setText(CONTINUE_TEXTS[self.values.mode.trigger])
        self.mode_label.setVisible(bool(view.start) and i.phase in KEPT_PHASES)
        self.calculate_button.setVisible(view.calculate)
        self.calculate_button.setEnabled(not step.calculate_sent and i.board_ok)
        self.end_button.setText(view.end)
        self.end_button.setToolTip(
            "End the step. The result stays the active camera calibration."
            if view.end == END_BUTTON
            else "End the step. The files of the pictures stay in the calibration folder."
        )
        self.end_button.setVisible(bool(view.end))
        self.pose_row.show_time(step.pose_time)
        quiet = step.state == "idle" and i.phase in ("off", "done")
        self.focus_button.setVisible(quiet)
        taking = step.state == "arming" or i.phase in CYCLE | {"calculating"}
        self.intro_label.setVisible(quiet)
        dark = i.connected and not i.armed and not i.unconfirmed
        light = "doubt" if view.word == POSSIBLY_ON_WORD else "dark" if dark else ""
        self.display.show_state(step.last, i.phase, step.state, light)
        solved = None if taking else step.solved
        self.result_card.show_event(solved)
        again = CALCULATE_BUTTON if view.calculate else ""
        self.offer.show_result(None if solved is None else solved.result, again)
        self.values.setVisible(not taking)
        self.values.keep_file(i.phase in KEPT_PHASES)
        self.stored.setVisible(quiet)
        self.folder.setVisible(quiet)
        self._show_result()

    def _show_result(self) -> None:
        """A new result goes into the report, and the list of the calibrations is read again."""
        solved = self.step.solved
        if solved is self._seen:
            return
        self._seen = solved
        if solved is not None:
            self.folder.show_report(solved)
            self.stored.refresh()

    # ------------------------------------------------------------------ the end and the size

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 (Qt name)
        """It reads the list of the calibrations. It sends nothing."""
        super().showEvent(event)
        self._shown = None
        if not event.spontaneous():
            self._told = False
            self.stored.refresh()

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802 (Qt name)
        """Each way that hides the page ends the step: another page, the list, a minimised window,
        the end of the app."""
        super().hideEvent(event)
        held, kept = self.step.held, self.step.phase in KEPT_PHASES
        self.step.leave()
        if not event.spontaneous():  # else the user made the window small: the page comes back
            if held and not self._told:  # one way out can hide the page two times
                self._told = True
                self.reported.emit(LEFT_KEPT_TEXT if kept else LEFT_TEXT)
            self.step.forget_end()

    def set_window_width(self, width: int) -> None:
        super().set_window_width(width)
        self._card_key = self._shown = None
        self._display_width = 0  # the line above gave its labels the size of the page text
        self._arrange_later()
        self.result_card.set_window_width(width)
        set_px(self.keep_label, scaled(PX, width), True)
        for button in self.findChildren(ElidedButton):
            if button is not self.back_button:
                set_px(button, scaled(TEXT_PX, width), True)

    def _size_display(self) -> None:
        """The letters of the display. A wide but low window gets the letters of its height."""
        window = self.window()
        width = min(window.width(), round(window.height() * 16 / 9))
        if width != self._display_width:
            self._display_width = width
            self.display.set_window_width(width)

    def complete_width(self) -> int:
        """The width that shows the longest button of the card complete. While the display shows,
        only the buttons that are there count: the display must stay beside the card."""
        margins = self.card.rows.contentsMargins()
        button = self.focus_button.width_for  # the buttons have the same letters
        texts = [START_BUTTON, AGAIN_BUTTON, CONTINUE_BUTTON, NO_RESULT_BUTTON, FOCUS_BUTTON]
        row = 0
        if not self.display.isHidden():
            pair = [b for b in (self.calculate_button, self.end_button) if not b.isHidden()]
            ends = [b.text() for b in pair]
            texts = [
                b.text()
                for b in self.card.findChildren(ElidedButton)
                if not b.isHidden() and b not in pair
            ]
            row = sum(button(t) for t in ends) + self.ends.spacing()
            for index, end in enumerate((self.calculate_button, self.end_button)):
                self.ends.setStretch(index, button(end.text()))
        widest = max(row, *(button(text) for text in texts), 0)
        return widest + margins.left() + margins.right()

    def _card_heights(self, widths: Sequence[int]) -> list[int]:
        """The height of the card with each of these widths, to the end of its buttons."""
        margins, space = self.card.rows.contentsMargins(), self.card.rows.spacing()
        labels = (
            self.state_label,
            self.keep_label,
            self.caution_label,
            self.eyes_label,
            self.safety_label,
            self.mode_label,
        )
        lines = [self.card.head.sizeHint().height()]  # no width changes these
        lines += [0 if i.isEmpty() else i.sizeHint().height() for i in self._button_rows()]
        texts = [label for label in labels if not label.isHidden()]
        heights = []
        for width in widths:
            inner = width - margins.left() - margins.right()
            parts = [*lines, *(self._ruler.height_of(label, inner) for label in texts)]
            shown = [p for p in parts if p > 0]
            heights.append(margins.top() + sum(shown) + space * len(shown))
        return heights

    def _button_rows(self) -> list[Any]:
        rows = self.card.rows
        first = rows.indexOf(self.mode_label) + 1
        return [rows.itemAt(first + n) for n in range(3)]

    def _set_letters(self, smaller: int) -> None:
        """The letters of the card. Not ``font().bold()``: this is also true from a style sheet."""
        for label in self.card.findChildren(QLabel):
            keep = label is self.keep_label  # a time that ends: larger
            if label is not self.card.title_label:
                pixels = scaled(PX if keep else TEXT_PX, self._width) - smaller
                set_px(label, pixels, keep or label is self.card.word_label)

    def _fit_card(self, least: int, whole: int, room: int) -> int:
        """The width of the card that shows its warnings and its buttons without a scroll, for each
        size of the letters of the system. The results at the right keep their place: the card gets
        only the width that they do not need."""
        labels = [w for w in self.card.findChildren(QLabel) if w is not self.card.title_label]
        key = (
            least,
            whole,
            room,
            self._width,
            self._display_width,
            self.display.texts(),
            tuple((w.text(), w.isHidden()) for w in labels),
            tuple(b.isHidden() for b in self.card.findChildren(ElidedButton)),
        )
        if key == self._card_key:
            return self._card_width
        other = max(DISPLAY_MIN_PX, self.right.minimumSizeHint().width())
        best = least
        for smaller, part in SMALLER:
            self._set_letters(smaller)
            self.display.set_letters(self._display_width, part)
            every = range(least, max(least, whole - other) + 1, CARD_STEP_PX)
            needs = self.display.least_heights([whole - w for w in every])
            widths = [w for w, height in zip(every, needs, strict=True) if height <= room]
            heights = dict(zip(widths, self._card_heights(widths), strict=True))
            fits = [w for w in widths if heights[w] <= room]
            if fits:
                best = fits[0]
                break
            best = min(widths, key=heights.__getitem__, default=least)
        self._card_key, self._card_width = key, best
        return best

    def _arrange_later(self) -> None:
        """After the layout pass of Qt, one time. It is only for the places and the sizes."""
        if not self._waits:
            self._waits = True
            QTimer.singleShot(0, self, self._arrange)

    def _arrange(self) -> None:
        """The place of the card and of the display, and the height of the display that shows. Not
        in a layout pass of Qt: ``_arrange_later`` calls it after the pass (see ``PoseDisplay``)."""
        self._waits = False
        self._size_display()
        width, needed = self.width(), self.complete_width()
        left = width * LEFT_PART // (LEFT_PART + RIGHT_PART)
        wide = width >= WIDE_PX and left - 20 >= needed
        margins = self.body.contentsMargins()
        view = self.scroll.viewport()
        room = view.height() - margins.top() - margins.bottom()
        if not self.display.isHidden() and width - needed - 40 >= DISPLAY_MIN_PX:
            wide = width >= WIDE_PX
            width = view.width() - margins.left() - margins.right() - self.columns.spacing()
            left = width * LEFT_PART // (LEFT_PART + RIGHT_PART)
            left = self._fit_card(max(left, needed), width, room) if wide else left
        elif self._card_key is not None:  # the usual letters again
            self._card_key = None
            self._set_letters(0)
        self.columns.setStretch(0, left)
        self.columns.setStretch(1, width - left)
        if wide is not self._wide:
            self._wide = wide
            direction = QBoxLayout.Direction
            self.columns.setDirection(direction.LeftToRight if wide else direction.TopToBottom)
        self.columns.update()  # ``setStretch`` does not ask Qt for a new layout
        content = self.content.layout()
        if content is not None:
            content.activate()
        self.display.set_room(room)
        self._arranged = self.display.texts()

    def event(self, event: QEvent) -> bool:
        if event.type() in LOOK_CHANGES:  # the texts can get another size
            self._card_key = self._shown = None
            self._arrange_later()
        return super().event(event)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt name)
        if event.type() == QEvent.Type.Resize and obj is self.scroll.viewport():
            self._arrange_later()
        return super().eventFilter(obj, event)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        self._arrange_later()
