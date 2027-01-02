"""The step "Session calibration" as a page (design 10.1, issue #655; docs/safety.md, sections 2.3
and 2.5).

It replaced the calibration window. At the left: the state of the strobe, the warnings, the buttons
and what is necessary. At the right: the four steps of the user with their state, the end of the
calibration state by hand, the result with the meaning of each code (``ui/session_results.py``), and
the fixture file with the level reference.

SAFETY. This page can arm the strobe while a person was at the fixture a moment ago. The rules:

- **Only a click on ``start_button`` arms** (``SessionStep.start``). Its text tells it, and the
  complete warning shows above it. No event, no timer, no key and no page that shows calls it.
- The click sends ``UserActivity``, ``SetSessionCalibrationState(True)`` (the lock of the ball gate)
  and ``ArmForCalibration``. The core accepts ``RunSessionCalibration`` only when the strobe is
  armed, and it has no command for the complete sequence. Thus the start of the calibration frames
  follows the click later: one time, when the core tells that the light of this click is on (design
  9.1). It arms nothing. Each way out, each refusal, the end of the light before it and the Stop of
  the user (``user_stop``) cancel it.
- **A way out before the end of the pictures sends Stop, one time** (``SessionStep.release``): the
  button, a page that hides, another window of the app, a small window, a fault, a lost camera, the
  end of the session and of the app. It never sends ``SetSessionCalibrationState(False)``: the
  fixture is on the mat, and the core would open the ball gate for its ball (issue #647).
- After the pictures the core stops the strobe itself, except an arm of the tee watcher from before
  the click: that one goes on. The page waits for this stop (state "ending") and sends nothing.
- **An end counts only when the controller confirms it**: ``ArmState`` shows that the strobe is off,
  and the core told that the light of the click ended. Without the answer the state is "late": the
  word is "possibly on", no start is possible, and the button and each way out send Stop again. The
  same applies to an arm of this step that the page does not have (``SessionStep.loose``).
- **The calibration state of the core stays** after the pictures, and after each way out: the ball
  gate is locked while the fixture is on the mat. It ends when the app sees that the fixture is
  gone, or by hand. The end by hand has its own card, away from the other buttons, and a question
  that tells what happens when the fixture is still there.

``session_view`` is a pure function: the words of the page.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QHideEvent, QResizeEvent, QShowEvent
from PySide6.QtWidgets import (
    QBoxLayout,
    QComboBox,
    QFileDialog,
    QInputDialog,
    QLabel,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from flopshot.calibration.store import (
    default_fixture_file,
    load_fixture_definition,
    save_fixture_definition,
    save_print_scale,
)
from flopshot.core import commands as cmd
from flopshot.core.calibration import NOT_SEEN_TEXT
from flopshot.core.watch_light import POSSIBLY_ON as STOP_DOUBT
from flopshot.synth.objects.fixture import PRINT_SCALE_MAX, PRINT_SCALE_MIN
from flopshot.ui import style
from flopshot.ui.board_capture import CYCLE
from flopshot.ui.calibration_step import (
    ARMED_NOW_TEXT,
    CAUTION_TEXT,
    DOUBT_TEXT,
    REFUSED_ARMED_WORD,
    REFUSED_WORD,
    BoardStep,
)
from flopshot.ui.fit import LOOK_CHANGES, ElidedButton
from flopshot.ui.focus_step import (
    AMBER,
    ARMED_LOCKED_TEXT,
    CORE_AGAIN,
    END_ANSWER_MS,
    GREEN,
    GREY,
    LOST_TEXT,
    NO_SESSION_TEXT,
    RED,
    WAIT_NOTE,
    WAIT_TRIGGER,
    FocusInputs,
    FocusStep,
    base_conditions,
    possibly_on,
    r_text,
)
from flopshot.ui.page_names import page_names
from flopshot.ui.session_results import (
    DISTANCE_TEXT,
    SOLVES,
    code_text,
    level_text,
    metrics_text,
    movement_text,
    result_problem,
    status_words,
)
from flopshot.ui.setting_editors import prepare_editor, set_css, text_label
from flopshot.ui.setup_light import POSSIBLY_ON_WORD
from flopshot.ui.setup_steps import StepKey
from flopshot.ui.status import can_be_armed, is_unconfirmed
from flopshot.ui.step_page import TEXT_PX, Card, StepPage, push_button, set_px
from flopshot.ui.stop_path import send_stop
from flopshot.ui.top_bar import scaled

log = logging.getLogger(__name__)

STEP = "session_calibration"  # ``ArmForCalibration``

INTRO_TEXT = (
    "Do this at the start of each session and after each movement of the unit: the app measures "
    "the target line, the level and the distance with the 4-ball calibration fixture."
)
CARD_TITLE = "Light and strobe"
START_BUTTON = "Start the calibration: this arms the strobe"
AGAIN_BUTTON = "Do it again: this arms the strobe"
END_BUTTON = "End the pictures"
LEAVE_BUTTON = "Leave calibration state..."
LOCK_BUTTON = "Lock ball gate (fixture on mat)"
FILE_BUTTON = "Select fixture file..."
SCALE_BUTTON = "Size of the print..."
SCALE_QUESTION = (
    "Measure the printed fixture with a caliper. Divide the measured length by the length of the\n"
    "design, for example 129.55 mm / 130.00 mm = 0.9965. Enter 1 for no correction.\n"
    "Do not use the scale check of a session calibration for this value: it also contains the\n"
    "error of the camera calibration."
)

#: The sentences of docs/safety.md, section 2.5, word for word (do not change them only here). The
#: other sentences of that section are in ``CAUTION_TEXT`` and in the text of step 1. The second one
#: is of the app.
SAFETY_TEXT = (
    "Keep children and animals away from the unit during the session calibration. Keep hands and "
    "eyes clear of the strobe emitters. Do not put your head between the unit and the fixture. The "
    "calibration flashes do not change the distances: 100 mm or more between the emitters and the "
    "eyes of persons and animals, and 77 mm for the failure condition (section 2.1). During the "
    "calibration frames, the lamp IR ON (D8) blinks approximately 4 times per second. A continuous "
    "light still shows a fault (section 2.1). Disconnect the USB-C power supply immediately."
)
BEFORE_TEXT = (
    "Do step 1 first. The button stops an arm that is on, also a shot that is in work. Then the "
    "strobe flashes only for this step, for some seconds, and the ball gate stays closed: no shot. "
    "You do not push R. After the pictures, or when you leave this page, the app stops the strobe."
)
#: In place of it for an arm of the tee watcher with watch flashes: the core does not stop that one.
TEE_BEFORE_TEXT = (
    "Do step 1 first. This is an arm of the tee watcher, and the button does not stop it. The app "
    "closes the ball gate: no shot when the light is on. You do not push R. The strobe stays armed "
    "after the pictures. When you leave this page during the pictures, the app stops the strobe."
)
STARTS_TEXT = "The app starts the step. Wait."
FRAMES_START_TEXT = "The light is on. The app starts the pictures. Wait."
FRAMES_TEXT = (
    "The strobe gives 8 calibration frames with calibration flashes (approximately 2 s). The ball "
    "gate stays closed: no shot. Stay away from the fixture. Stop (Esc) ends the pictures."
)
ENDS_TEXT = "The step ends. Wait."
STROBE_ENDS_TEXT = "The pictures are taken. The app stops the strobe. Wait."
SOLVING_TEXT = (
    "The pictures are complete, and the app calculates the result. Wait. When you leave this page, "
    "the calculation goes on."
)
#: The strobe is off, but the core did not tell the end of the pictures: after the last flash it
#: waits for the last pictures, and a Stop in this time does not cancel the calculation.
LAST_PICTURES_TEXT = (
    "The strobe gives no more flashes for the pictures. The app examines if the pictures are "
    "complete. Wait."
)
RESULT_TEXT = "The result is there: see it at the right."
MOVED_RESULT_TEXT = (
    "The unit moved after the session calibration: its result does not apply any more. Do the "
    "session calibration again."
)
CAMERA_RESULT_TEXT = (
    "The camera calibration is missing or has a problem: do not trust the result at the right. See "
    "the list below."
)
OLD_RESULT_TEXT = "The result at the right is from before."
ENDED_TEXT = "The session calibration ended before its pictures were complete: no new result."
USER_STOP_TEXT = "You pushed Stop before the pictures were complete: the app gives no new result."
CAMERA_TEXT = "Camera {name} is not connected: the session calibration ended, with no new result."
FAULT_TEXT = "A fault of the controller ended the session calibration: no new result."
NO_ANSWER_TEXT = "The core did not confirm the start of the pictures: the app ended the step."
#: At this time the page does not know if the pictures were complete: the core tells it later.
LEFT_TEXT = (
    "The pictures of the session calibration ended: its page does not show any more. A new result "
    "comes only if the pictures were complete. The ball gate stays locked for the fixture."
)
LOOSE_TEXT = (
    "The controller did not confirm the end of the session calibration. The strobe possibly "
    f'flashes: keep away from the emitters. Push "{END_BUTTON}" again, or push Stop (Esc).'
)
OTHER_BUSY_TEXT = "Another calibration step is in work or ends. Wait, or end it on its page."
BOARD_BUSY_TEXT = (
    "The app has pictures of the camera calibration that are not complete. End them on the page "
    'Camera calibration (the button "End without a result").'
)
TRIGGER_TEXT = (
    "The cameras are in the trigger mode. Start the app without '--camera-mode trigger': this step "
    "needs the stream mode (the default)."
)
#: The protocol version of firmware 0.8.0. The UI does not import the arm manager of the core
#: (``core/arm.py``, ``CAL_FRAMES_PROTO``): a test compares the two.
FRAMES_PROTO = 6
FIRMWARE_OK_TEXT = "Controller firmware {fw}."
OLD_FIRMWARE_TEXT = (
    "Controller firmware {fw}: this step needs 0.8.0 or later. Write the newer firmware to the "
    "controller."
)
NO_CAMERA_CALIBRATION_TEXT = "Do the camera calibration first (step 4)."
CAMERA_WAITS_TEXT = "The app waits for the second camera before it uses {name}."
NO_FIXTURE_TEXT = (
    "NO FIXTURE FILE: the result will be failed. Select the file of your fixture first (measured, "
    "or the design file hardware/calibration-fixture/fixture-definition-design.json)."
)

NO_FIXTURE_LINE = 'No fixture file: the result will be failed. See "Fixture and mat".'

#: The four steps of the user: the title, and what to do while the step is the present one.
FIXTURE_TITLE, PICTURES_TITLE = "Put the fixture on the mat", "Take the pictures"
RESULT_TITLE, REMOVE_TITLE = "Read the result", "Remove the fixture"
FIXTURE_STEP_TEXT = (
    "The strobe must not be armed while you put, point or move the fixture. If the strobe is "
    "armed, push Stop (Esc) first. Put the 4-ball calibration fixture on the mat, at the "
    f"place of the ball. {DISTANCE_TEXT} "
    "Point the fixture along the target line. Look at its spirit level. "
    "Point the fixture before you arm the strobe. Then go to the computer. Push the start button."
)
#: The step 1 while the camera calibration has a problem: the start button does not operate.
CAMERA_STEP_TEXT = (
    "Do not use the fixture now. Correct the problem of the camera calibration first: see the list "
    "at the left. Then do the session calibration again."
)
CORRECT_TITLE = "Correct the problem, or remove the fixture"
LATE_STEP_TEXT = "Keep away from the unit until the app confirms that the strobe is off."
PICTURES_STEP_TEXT = "The app does this step. Stay at the computer until the strobe is off."
SOLVE_STEP_TEXT = "The app calculates the result. Leave the fixture on the mat until you see it."
#: After a result. The app sees the fixture only in the watch flashes of a usual arm: after the
#: pictures of this page the strobe is off, thus the state does not end by itself (core).
STATE_ENDS_TEXT = (
    "The state ends by itself only if the app saw the fixture in the watch flashes of an arm with "
    "R before you removed it."
)
REMOVE_STEP_TEXT = (
    "Push Stop (Esc) if the strobe is armed. Move, point or remove the fixture only when the "
    'strobe is not armed. Remove the fixture. Then push "Leave calibration state...". '
    f"{STATE_ENDS_TEXT}"
)
FAILED_STEP_TEXT = (
    "Correct the problem that the result tells. Push Stop (Esc) before you go to the fixture. "
    "Then start again. To go on without this step, remove the fixture and leave the calibration "
    "state."
)
FREE_STEP_TEXT = "The calibration state is not active: the tee watcher has the ball gate again."

HAND_TITLE = "Calibration state"
HAND_TEXT = (
    "The ball gate is locked. REMOVE THE FIXTURE BEFORE you leave this state. Else the tee watcher "
    "takes a ball of the fixture for a golf ball: with an armed strobe, it opens the gate, and a "
    "trigger starts a shot."
)
LEAVE_QUESTION = (
    "Is the calibration fixture off the mat?\n\n"
    "If it is still there, push No and remove it first, with the strobe not armed. When you leave "
    "the calibration state, the ball gate opens again with the rules of the tee watcher. The tee "
    "watcher takes a ball of the fixture for a golf ball on the tee: with an armed strobe, the "
    "gate opens, and a trigger starts a shot."
)
LEAVE_ARMED_TEXT = (
    "\n\nTHE STROBE IS ARMED OR POSSIBLY ARMED NOW: the gate can open immediately. Push No, then "
    "Stop (Esc)."
)

NOT_STARTED = "Session calibration not started"
SOLVE_ERROR = ("Session calibration error", "Session calibration failed")
#: Texts of the core that the page tells in its own words, or that tell nothing new.
KNOWN_TEXTS = (
    "Session calibration active: ball gate locked.",
    "Session calibration idle.",
    "Session calibration ok",
    "Session calibration warning",
    "Session calibration fail (",
    "8 calibration frames with calibration flashes requested.",
    SOLVES,
    "Fixture absent: ball gate active.",
)

PX = (16, 26)
LEFT_PART, RIGHT_PART = 40, 60
WIDE_PX = 900
RIGHT_MIN_PX = 420
#: The start button, the warnings and the result show without a scroll (``_fit``): the card at the
#: left gets more width, in steps of this (px), then the letters get smaller by these (px).
CARD_STEP_PX = 24
SMALLER = (0, 1, 2, 3, 4)


# ---------------------------------------------------------------- the words


@dataclass(frozen=True, slots=True)
class SessionInputs(FocusInputs):
    """What the main window knows, and the state of ``SessionStep`` (``state``)."""

    status: Any | None = None  # the last ``CalibrationStatusEvent``
    pictures: bool = False  # the core did not tell yet that the pictures ended
    solving: bool = False
    failed: str = ""  # the core ended the pictures or the calculation without a result
    has_new: bool = False  # the click that was last gave the result of ``status``
    trigger: bool = False  # a camera is in the trigger mode
    others: str = ""  # "", "busy" or "board": another calibration step
    fixture_problem: str = ""
    no_fixture: bool = False
    hello: Mapping[str, Any] | None = None  # the ``hello`` record of the last ``LinkStatus``

    @property
    def problem(self) -> str:
        """Why the result is not a good one (``session_results.result_problem``)."""
        return result_problem(self.status) if self.has_result else ""

    @property
    def active(self) -> bool:
        return bool(getattr(self.status, "session_cal_active", False))

    @property
    def has_result(self) -> bool:
        return getattr(self.status, "status", None) is not None


@dataclass(frozen=True, slots=True)
class StepLine:
    """One of the four steps of the user. ``state``: "now", "done" or "later"."""

    title: str
    state: str
    text: str = ""


@dataclass(frozen=True, slots=True)
class SessionView:
    word: str
    colour: str
    text: str
    conditions: tuple[tuple[bool, str], ...] = ()
    steps: tuple[StepLine, ...] = ()
    start: str = ""  # the text of the button that arms, or "": no button
    start_enabled: bool = False
    end: bool = False  # the button that ends the pictures
    problem: bool = False
    by_hand: bool = False  # the end of the calibration state by hand is possible


def firmware_condition(hello: Mapping[str, Any] | None) -> tuple[bool, str]:
    """The rule of the core (``ArmManager.has_calibration_frames``): a version that is not known is
    too old. The core decides again after the click."""
    proto = (hello or {}).get("proto")
    good = isinstance(proto, int) and proto >= FRAMES_PROTO
    fw = (hello or {}).get("fw") or "not known"
    return good, (FIRMWARE_OK_TEXT if good else OLD_FIRMWARE_TEXT).format(fw=fw)


def conditions(i: SessionInputs) -> tuple[tuple[bool, str], ...]:
    running = i.session == "running"
    status = i.status
    name = getattr(status, "camera_calibration_id", None)
    problem = getattr(status, "camera_problem", "")
    optics = getattr(status, "camera_optics", None)
    if problem:
        camera = False, page_names(problem)
    elif not name:
        camera = False, NO_CAMERA_CALIBRATION_TEXT
    elif getattr(status, "camera_waiting", False):
        camera = False, CAMERA_WAITS_TEXT.format(name=name)
    elif optics == "provisional":
        camera = (
            True,
            f"Camera calibration {name}, optics provisional: calibrate again with the IR filters "
            "and locked focus.",
        )
    else:
        camera = True, f"Camera calibration {name}, optics {optics or '-'}."
    found = [*base_conditions(i)[:3]]
    if found[1][0]:  # the controller is connected: its ``hello`` record is there
        found.append(firmware_condition(i.hello))
    if running:
        found.append(camera)
    if i.trigger:
        found.append((False, TRIGGER_TEXT))
    if i.fixture_problem:
        found.append((False, i.fixture_problem))
    if i.others:
        found.append((False, BOARD_BUSY_TEXT if i.others == "board" else OTHER_BUSY_TEXT))
    return tuple(found)


def user_steps(i: SessionInputs) -> tuple[StepLine, ...]:
    """The four steps. The app does not know if the fixture is on the mat: it knows only that the
    calibration state is active, the pictures, the calculation and the result."""
    titles = (FIXTURE_TITLE, PICTURES_TITLE, RESULT_TITLE, REMOVE_TITLE)
    texts = ("", "", "", "")
    now: int | None = 0
    again = bool(i.refused or i.failed or i.ended) and not i.has_new
    if i.loose or i.state in ("arming", "starting", "running", "ending", "late"):
        late = i.loose or i.state == "late"
        now, texts = 1, ("", LATE_STEP_TEXT if late else PICTURES_STEP_TEXT, "", "")
        if i.solving:
            now, texts = 2, ("", "", SOLVE_STEP_TEXT, "")
    elif i.solving:
        now, texts = 2, ("", "", SOLVE_STEP_TEXT, "")
    elif i.pictures:
        now, texts = 1, ("", PICTURES_STEP_TEXT, "", "")
    elif i.has_result and i.problem in ("moved", "camera"):
        # Nothing of the old result counts as done: the user starts from the first step.
        texts = (CAMERA_STEP_TEXT if i.problem == "camera" else FIXTURE_STEP_TEXT, "", "", "")
    elif i.has_result and i.active and not again:
        fail = bool(i.problem)
        now, texts = 3, ("", "", "", FAILED_STEP_TEXT if fail else REMOVE_STEP_TEXT)
        if getattr(i.status, "text", "") == NOT_SEEN_TEXT:  # the note tells it
            texts = (*texts[:3], texts[3].replace(STATE_ENDS_TEXT, "").strip())
        titles = (*titles[:3], CORRECT_TITLE if fail else REMOVE_TITLE)
    elif i.has_result and not again and not i.problem and i.session == "running":
        now, texts = None, ("", "", "", FREE_STEP_TEXT)
    else:
        texts = (FIXTURE_STEP_TEXT, "", "", "")
    lines = []
    for k, (title, text) in enumerate(zip(titles, texts, strict=True)):
        state = "done" if now is None or k < now else "now" if k == now else "later"
        lines.append(StepLine(title, state, text))
    return tuple(lines)


def _after(text: str) -> str:
    """The text of an end. The doubt of the event is over: else the word is "possibly on"."""
    return page_names(text.replace(STOP_DOUBT, "").strip())


def _join(*texts: str) -> str:
    return " ".join(text for text in texts if text)


def session_view(i: SessionInputs) -> SessionView:
    lists, steps = conditions(i), user_steps(i)
    ready = all(ok for ok, _ in lists)
    light = getattr(i.light, "state", "off")
    waits = i.state in ("arming", "starting", "running")
    again = i.has_result or i.refused or i.failed or i.ended
    start = AGAIN_BUTTON if again else START_BUTTON
    free = i.state == "idle" and not i.loose and not i.solving and not i.pictures
    # No new start before the controller confirmed the state of the strobe.
    enabled = ready and free and not i.unconfirmed
    by_hand = i.active and free and i.session == "running"
    ends = i.state == "ending" and i.connected  # it waits for the answer to the stop
    if i.loose or (possibly_on(i, waits) and not ends):
        text = LOOSE_TEXT if i.loose else page_names(getattr(i.light, "text", ""))
        return SessionView(
            POSSIBLY_ON_WORD,
            style.WARNING,
            text if i.connected else LOST_TEXT,
            lists,
            steps,
            end=waits or i.loose,
            problem=True,
            by_hand=by_hand,
        )
    if i.state == "arming":
        text = page_names(i.light.text) if light == "waiting" and i.light else STARTS_TEXT
        note = WAIT_NOTE if "trigger can still" in text else f"{WAIT_TRIGGER} {WAIT_NOTE}"
        return SessionView("wait", AMBER, f"{text} {note}", lists, steps, end=True)
    if i.state in ("starting", "running"):
        text = FRAMES_START_TEXT if i.state == "starting" else FRAMES_TEXT
        return SessionView("on", GREEN, text, lists, steps, end=True)
    if i.session != "running":
        return SessionView("no session", GREY, NO_SESSION_TEXT, lists, steps, START_BUTTON)
    word = "not known" if i.unconfirmed else "armed" if i.armed else "off"
    if i.state == "ending":
        text = i.failed or i.refused or (STROBE_ENDS_TEXT if i.solving else ENDS_TEXT)
        return SessionView(
            "wait", GREY, _after(text), lists, steps, problem=bool(i.failed or i.refused)
        )
    if i.solving or i.pictures:
        # The strobe can still be armed here: by the tee watcher, or by the user with R.
        text = SOLVING_TEXT if i.solving else LAST_PICTURES_TEXT
        text = _join(text, ARMED_LOCKED_TEXT if i.armed else "")
        return SessionView(word, GREY, text, lists, steps)
    old = OLD_RESULT_TEXT if i.has_result and not i.has_new else ""
    if i.refused or i.failed:
        text = _after(i.refused or i.failed).replace(CORE_AGAIN, f'Then push "{start}".')
        if i.unconfirmed:
            text, colour = _join(text, DOUBT_TEXT), style.WARNING
            word = POSSIBLY_ON_WORD
        else:
            colour = RED
            if i.refused:
                word = REFUSED_ARMED_WORD if i.armed else REFUSED_WORD
            text = _join(text, old, r_text(i))
        return SessionView(
            word, colour, text, lists, steps, start, enabled, problem=True, by_hand=by_hand
        )
    if i.ended:
        text = _join(_after(i.ended), old, r_text(i))
    elif i.has_result:
        now = "" if i.active or not i.armed else ARMED_NOW_TEXT
        missing = "" if ready else "To do it again, see what is missing below."
        told = {"moved": MOVED_RESULT_TEXT, "camera": CAMERA_RESULT_TEXT}
        text = _join(told.get(i.problem, RESULT_TEXT), now, r_text(i), missing)
    elif not ready:
        text = "Something is missing: see the list below."
        text = _join(ARMED_NOW_TEXT, text) if i.armed else text
    else:
        now = ARMED_NOW_TEXT if i.armed else ""
        text = _join(now, TEE_BEFORE_TEXT if i.tee_arm else BEFORE_TEXT)
    bad = i.has_result and not i.ended and i.problem in ("moved", "camera")
    return SessionView(word, GREY, text, lists, steps, start, enabled, problem=bad, by_hand=by_hand)


# ---------------------------------------------------------------- the step


class SessionStep(QObject):
    """The commands of the page. ``state``: idle, arming (the click), starting (the start of the
    calibration frames is sent), running (the core has them in work), ending (the strobe goes off),
    or late (the controller did not confirm it)."""

    changed = Signal()

    def __init__(
        self, proxy: Any, focus: FocusStep, board: BoardStep, parent: QObject | None = None
    ) -> None:
        super().__init__(parent)
        self.proxy = proxy
        self._focus_page, self._board_page = focus, board  # only one of the three operates
        self.state = "idle"
        self.status: Any | None = None  # the last ``CalibrationStatusEvent``
        self.light: Any | None = None
        self.refused = ""
        self.ended = ""
        self.failed = ""
        #: The core has pictures in work (``frames_running`` of its last event), also after a
        #: confirmed Stop: it can still give a result.
        self.pictures = False
        self.solving = False
        self.has_new = False
        self.level = "mat"
        self._id_before: str | None = None  # the result of before the calculation
        self._active_seen = False  # the core told after the click that the state is active
        self._lit = False  # the core accepted the light: its state was not "off"
        #: The core did not tell yet that the light of the click ended, or that it refused it.
        self._light_out = False
        self._arm: Any | None = None  # the last ``ArmState``
        #: The end of the arm has no confirmed answer: "" (nothing waits), "sent", or "seen" (the
        #: next arm state that is off is the answer).
        self._stop_answer = ""
        # SAFETY: it never starts anything. It makes the state "late", or it ends a start of the
        # pictures that has no answer.
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(END_ANSWER_MS)
        self._timer.timeout.connect(self._no_answer)
        events = proxy.events
        events.calibration_status.connect(self._on_status)
        events.arm_state.connect(self._on_arm)
        events.watch_light.connect(self._on_light)
        events.camera_status.connect(self._on_camera)

    @property
    def loose(self) -> bool:
        """The end is not confirmed, or the core has an arm of this step that the page does not
        hold."""
        if self.state != "idle":
            return self.state == "late"
        arm = self._arm
        return arm is not None and arm.step == STEP and can_be_armed(arm)

    @property
    def held(self) -> bool:
        """There is something to end."""
        return self.state in ("arming", "starting", "running") or self.loose

    @property
    def busy(self) -> bool:
        """The other pages with a button that arms must wait."""
        return self.state != "idle" or self.loose

    @property
    def waits_for_stop(self) -> bool:
        return bool(self._stop_answer)

    @property
    def active(self) -> bool:
        return bool(getattr(self.status, "session_cal_active", False))

    @property
    def others(self) -> str:
        """The other calibration steps: "", "busy", or "board" (the core has pictures)."""
        if self._focus_page.busy or self._board_page.state != "idle":
            return "busy"
        kept = CYCLE | {"paused", "failed", "calculating"}
        return "board" if self._board_page.phase in kept else ""

    # ------------------------------------------------------------------ the buttons

    def start(self, level: str) -> None:
        """SAFETY: the click on the button that arms, and nothing else, calls this."""
        if self.busy or self.pictures or self.solving or self.others:
            return
        self.level = level
        self.refused = self.ended = self.failed = ""
        self.light, self.has_new = None, False
        self._lit = self._active_seen = False
        if self.proxy.command(cmd.UserActivity()) is False:
            return
        if self.proxy.command(cmd.SetSessionCalibrationState(True)) is False:
            return
        self.state, self._light_out = "arming", True
        if self.proxy.command(cmd.ArmForCalibration(STEP)) is False:
            self.release()
        self.changed.emit()

    def _run_frames(self) -> None:
        """The light of the click is on: the pictures that the click asked for. It arms nothing."""
        self.state = "starting"
        self._timer.start()
        if self.proxy.command(cmd.RunSessionCalibration(level_reference=self.level)) is False:
            self.release()

    def end(self) -> None:
        """The button "End the pictures". Also again, after an end without an answer. It sends no
        user activity: never one before a Stop (``stop_path``)."""
        self.release()

    def user_stop(self) -> None:
        """The main window sent the Stop of the user: this step sends no second one."""
        self.release(USER_STOP_TEXT, stopped=True)

    def leave(self, why: str = ENDED_TEXT) -> None:
        """A way out of the page."""
        self.release(why)

    def fault(self) -> None:
        """The window of a fault opened by itself."""
        self.release(FAULT_TEXT)

    def lock_gate(self) -> None:
        """Before the fixture goes on the mat. It locks the ball gate, and it arms nothing."""
        if not self.busy and not self.active:
            self.proxy.command(cmd.SetSessionCalibrationState(True))

    @property
    def can_leave_state(self) -> bool:
        """Only without pictures in work: those end with Stop."""
        return self.active and not (self.busy or self.pictures or self.solving)

    def leave_state(self) -> None:
        """The user confirmed that the fixture is off the mat (the question of the page)."""
        if self.can_leave_state:
            self.proxy.command(cmd.SetSessionCalibrationState(False))

    # ------------------------------------------------------------------ the end

    def release(
        self,
        why: str = ENDED_TEXT,
        *,
        refused: str = "",
        stopped: bool = False,
        by_core: bool = False,
    ) -> None:
        """End the pictures with a Stop, one time; again only after an end without an answer. Never
        raises: a page that hides must hide. ``stopped``: the user sent the Stop. ``by_core``: an
        event of the core tells that the step ended: no Stop if the strobe is known to be off. The
        calibration state stays: the fixture is on the mat."""
        if not self.held:
            return
        self._timer.stop()
        self.refused, self.ended = refused, "" if refused else why
        self.failed = ""
        if by_core and BoardStep._is_off(self._arm):
            self._over()
            self.changed.emit()
            return
        self.state = "ending"
        self._timer.start()
        arm = self._arm
        seen = arm is not None and (arm.state == "stopped" or is_unconfirmed(arm))
        self._stop_answer = "seen" if seen else "sent"
        try:
            sent = stopped or send_stop(self.proxy).sent
            if not sent and self.proxy.state == "none":  # no core: no step
                self._over()
        except Exception:
            log.exception("the end of the session calibration")
        self.changed.emit()

    def _core_ends(self) -> None:
        """The pictures ended. The core stops the arm of this step itself: wait for it. An arm of
        the tee watcher goes on."""
        self._timer.stop()
        arm = self._arm
        goes_on = arm is not None and arm.step != STEP and not is_unconfirmed(arm)
        if BoardStep._is_off(arm) or (goes_on and arm is not None and arm.state != "stopped"):
            self._over()
            return
        self.state, self._stop_answer = "ending", "seen"
        self._light_out = False
        self._timer.start()

    def _over(self) -> None:
        self._timer.stop()
        self.state, self._stop_answer, self._light_out = "idle", "", False

    def _confirm(self) -> None:
        if self.state in ("ending", "late") and not (self._stop_answer or self._light_out):
            self._over()

    def _no_answer(self) -> None:
        """SAFETY: this is not an end. The strobe is possibly armed by the step."""
        if self.state == "ending":
            self.state = "late"
            self.changed.emit()
        elif self.state == "starting":
            self.release(refused=NO_ANSWER_TEXT)

    def forget_end(self) -> None:
        """The user left the page: there is nothing to tell. The result stays."""
        self.ended = self.refused = self.failed = ""
        self.changed.emit()

    def session_gone(self) -> None:
        """The end or the start of a session. The events of a new one can be there already."""
        self._over()
        self.light = None
        self.status, self._arm = self.proxy.calibration_status, self.proxy.arm_state
        self.refused = self.ended = self.failed = ""
        self.solving = self.has_new = self._lit = self._active_seen = False
        self.pictures = bool(getattr(self.status, "frames_running", False))
        self._id_before = None
        self.changed.emit()

    # ------------------------------------------------------------------ the events

    def _on_status(self, event: Any) -> None:
        self.status = event
        if event is None:
            return
        text = event.text
        if self.state == "arming" and event.session_cal_active:
            self._active_seen = True
        had, self.pictures = self.pictures, event.frames_running
        if event.frames_running:
            # idle: another part of the app started them. Not after a confirmed end of this page:
            # the core only repeats its state while it waits for the last pictures.
            if self.state == "starting" or (self.state == "idle" and not had):
                self._timer.stop()
                self.state = "running"
                self.ended = self.refused = self.failed = ""
                self.has_new = False
        elif had and text.startswith(SOLVES):
            # The pictures were complete. A Stop after the last one does not cancel the calculation,
            # and its confirmation can come before this event: the state is then "idle".
            if self.state == "running":
                self._core_ends()
            self.solving, self._id_before = True, event.session_calibration_id
            self.ended = self.refused = self.failed = ""
            self.has_new = False
        elif self.state == "running":
            self.failed = text or ENDED_TEXT
            self._core_ends()
        elif self.state == "starting" and self._refusal(event):
            self.release(refused=text, by_core=True)
            return
        elif self.solving:
            if event.session_calibration_id != self._id_before:
                self.solving, self.has_new = False, True
            elif text.startswith(SOLVE_ERROR):
                self.solving, self.failed = False, text
        self.changed.emit()

    @staticmethod
    def _refusal(event: Any) -> bool:
        """The core refused ``RunSessionCalibration``. Its first event after it is not a refusal:
        that one only tells that the ball gate is locked. A refusal with another text ends the step
        too: the light goes off, or the time of the answer ends."""
        problem = event.camera_problem
        return event.text.startswith((NOT_STARTED, "No camera calibration exists.")) or (
            bool(problem) and event.text == problem
        )

    def _on_arm(self, arm: Any) -> None:
        before, self._arm = self.loose, arm
        if self._stop_answer:
            if arm.state == "stopped" or is_unconfirmed(arm):
                self._stop_answer = "seen"
            elif BoardStep._is_off(arm) and (self._stop_answer == "seen" or arm.state == "fault"):
                self._stop_answer = ""
                self._confirm()
                self.changed.emit()
        if self.loose is not before:
            self.changed.emit()

    def _on_light(self, event: Any) -> None:
        self.light = event
        mine = STEP in event.users and event.state != "off"
        if event.refused == STEP:
            self._light_out = False
            if self.state == "arming":
                self.release(refused=event.text, by_core=True)
                return
        elif mine:
            self._lit = True
        elif self._lit:
            self._light_out = False
            if self.state in ("arming", "starting"):
                self.release(event.text or ENDED_TEXT, by_core=True)
                return
        self._confirm()
        if self.state == "arming" and mine and event.state == "on" and self._active_seen:
            self._run_frames()
        self.changed.emit()

    def _on_camera(self, status: Any) -> None:
        if not status.connected and self.state in ("arming", "starting", "running"):
            self.release(CAMERA_TEXT.format(name=status.camera.upper()))


# ---------------------------------------------------------------- the page

MARKS = {
    "done": "\N{CHECK MARK}",
    "now": "\N{BLACK RIGHT-POINTING TRIANGLE}",
    "later": "\N{WHITE CIRCLE}",
}
WORDS = {"done": "done", "now": "now", "later": "later"}


class StepsCard(Card):
    """The four steps of the user. Only the present one has its text."""

    def __init__(self) -> None:
        super().__init__("What you do")
        self.titles: list[QLabel] = []
        self.texts: list[QLabel] = []
        for _ in range(4):
            title, text = text_label(), text_label()
            self.titles.append(title)
            self.texts.append(text)
            self.rows.addWidget(title)
            self.rows.addWidget(text)
        self.note_label = text_label(colour=AMBER, name="session_note")
        self.rows.addWidget(self.note_label)

    def show_steps(self, steps: tuple[StepLine, ...], note: str) -> None:
        for number, (line, title, text) in enumerate(
            zip(steps, self.titles, self.texts, strict=True), 1
        ):
            title.setText(f"{MARKS[line.state]} {number}. {line.title}: {WORDS[line.state]}")
            colour = {"done": GREEN, "now": "#ffffff"}.get(line.state, GREY)
            set_css(title, f"color: {colour}; font-weight: bold;")
            text.setText(line.text)
            text.setVisible(bool(line.text))
        self.note_label.setText(note)
        self.note_label.setVisible(bool(note))


class ResultCard(Card):
    """The result of the core, with what each code means."""

    def __init__(self) -> None:
        super().__init__("Result")
        self.meaning_label = text_label(name="session_meaning")
        self.codes_label = text_label(name="session_codes")
        self.values_label = text_label(name="session_values")
        self.movement_label = text_label(name="session_movement")
        for label in (
            self.meaning_label,
            self.codes_label,
            self.values_label,
            self.movement_label,
        ):
            self.rows.addWidget(label)

    def show_result(self, event: Any | None, old: bool) -> None:
        there = event is not None and event.status is not None
        self.setVisible(there)
        if not there:
            return
        assert event is not None
        word, meaning, colour = status_words(event)
        moved = event.movement == "moved"
        self.show_word(f"{word} (from before)" if old else word, colour)
        self.meaning_label.setText(meaning)
        codes = [code_text(str(code), event.distance_m) for code in event.reasons]
        self.codes_label.setText("\n".join(codes))
        self.codes_label.setVisible(bool(codes))
        set_css(self.codes_label, f"color: {colour}; font-weight: bold;")
        self.values_label.setText(
            f"{metrics_text(event)}\n{event.session_calibration_id or '-'}: "
            f"{level_text(event.level_reference)}"
        )
        self.movement_label.setText(f"Movement of the unit: {movement_text(str(event.movement))}")
        set_css(self.movement_label, f"color: {RED}; font-weight: bold;" if moved else "")


class SessionStepPage(StepPage):
    """The page (module text)."""

    reported = Signal(str)  # a text for the messages of the window

    def __init__(
        self,
        proxy: Any,
        step: SessionStep,
        calibration_root: Callable[[], Path],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(StepKey.SESSION_CALIBRATION, INTRO_TEXT, parent)
        self.proxy = proxy
        self.step = step
        self.calibration_root = calibration_root
        self.fixture_problem = ""
        self.no_fixture = False
        self.card = Card(CARD_TITLE)
        self.state_label = text_label(name="session_text")
        self.caution_label = text_label(CAUTION_TEXT, style.WARNING, name="session_caution")
        self.safety_label = text_label(SAFETY_TEXT, style.WARNING, name="session_safety")
        self.start_button = push_button(START_BUTTON)
        self.start_button.clicked.connect(self._start)
        self.end_button = push_button(
            END_BUTTON, "The app stops the strobe. The ball gate stays locked."
        )
        self.end_button.clicked.connect(lambda: step.end())
        self.conditions_label = text_label(name="session_conditions")
        for widget in (
            self.state_label,
            self.caution_label,
            self.safety_label,
            self.start_button,
            self.end_button,
            self.conditions_label,
        ):
            self.card.rows.addWidget(widget)
        self.card.rows.addStretch(1)
        self.steps_card = StepsCard()
        self.result_card = ResultCard()
        self._build_hand_card()
        self._build_values_card()
        self.right = right = QWidget()
        lines = QVBoxLayout(right)
        lines.setContentsMargins(0, 0, 0, 0)
        lines.setSpacing(8)
        for card in (self.steps_card, self.hand_card, self.result_card, self.values_card):
            lines.addWidget(card)
        lines.addStretch(1)
        self._wide = True
        self._waits = False  # ``_arrange_later`` is on its way
        self._fit_key: Any = None  # what the last ``_fit`` used, and its result
        self._card_width = 0
        self.columns = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.columns.setSpacing(12)
        self.columns.addWidget(self.card, LEFT_PART)
        self.columns.addWidget(right, RIGHT_PART)
        self.columns.setAlignment(self.card, Qt.AlignmentFlag.AlignTop)
        self.body.addLayout(self.columns, 1)
        self.scroll.viewport().installEventFilter(self)
        # Always there: see ``CalibrationStepPage``.
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self._told = False  # the message of the way out is there
        #: What the widgets show now: the view and the inputs. None: not known.
        self._shown: tuple[Any, ...] | None = None
        self.refresh_fixture()

    def _build_hand_card(self) -> None:
        self.hand_card = Card(HAND_TITLE)
        self.hand_label = text_label(HAND_TEXT, style.WARNING, name="session_hand")
        # Always the complete text: in a narrow card the title gets smaller, not this button.
        tip = "It asks first if the fixture is off the mat"
        self.leave_button = push_button(LEAVE_BUTTON, tip, min_text=LEAVE_BUTTON)
        self.leave_button.clicked.connect(self._leave_state)
        # In the line of the title: the steps tell the user to push it, and it must show without a
        # scroll also with the longest texts.
        self.hand_card.head.add(self.leave_button)
        self.hand_card.rows.addWidget(self.hand_label)

    def _build_values_card(self) -> None:
        self.values_card = Card("Fixture and mat")
        self.fixture_label = text_label(name="session_fixture")
        self.file_button = push_button(FILE_BUTTON, "The app keeps a copy of the file")
        self.file_button.clicked.connect(lambda: self.select_fixture_file())
        self.scale_button = push_button(
            SCALE_BUTTON, "For a printed fixture without measured positions"
        )
        self.scale_button.clicked.connect(lambda: self.enter_print_scale())
        self.level_combo = QComboBox()
        self.level_combo.addItem("Mat not adjusted", "mat")
        self.level_combo.addItem("Mat levelled with the spirit level", "spirit_level_adjusted")
        prepare_editor(self.level_combo)
        self.level_combo.setMinimumContentsLength(12)
        self.lock_label = text_label(
            "Before you put the fixture on the mat, you can lock the ball gate: the tee watcher "
            "takes a ball of the fixture for a golf ball. The start button also does it. This "
            "arms nothing."
        )
        self.lock_button = push_button(LOCK_BUTTON, "The tee watcher cannot open the ball gate")
        self.lock_button.clicked.connect(self.step.lock_gate)
        rows = self.values_card.rows
        rows.addWidget(self.fixture_label)
        rows.addWidget(self.file_button)
        rows.addWidget(self.scale_button)
        rows.addWidget(text_label("Level reference:"))
        rows.addWidget(self.level_combo)
        rows.addWidget(self.lock_label)
        rows.addWidget(self.lock_button)

    # ------------------------------------------------------------------ the buttons

    def _start(self) -> None:
        """SAFETY: the click, and the only call of the function that arms."""
        self.refresh_fixture()
        if self.fixture_problem:
            self.step.changed.emit()
            return
        level = str(self.level_combo.currentData())
        self.step.start(level)

    def confirm(self, text: str) -> bool:
        """Ask the user (Yes/No, default No). The tests replace this method."""
        answer = QMessageBox.question(
            self,
            "Leave the calibration state",
            text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def _leave_state(self) -> None:
        """The end of the calibration state by hand, after the question."""
        if not self.step.can_leave_state:
            return
        armed = can_be_armed(self.proxy.arm_state)
        if self.confirm(LEAVE_QUESTION + (LEAVE_ARMED_TEXT if armed else "")):
            self.step.leave_state()  # it looks again: the state can change during the question

    def refresh_fixture(self) -> None:
        """The fixture definition of the store, or why the app cannot use it."""
        path = default_fixture_file(self.calibration_root())
        self.fixture_problem, self.no_fixture = "", False
        self.print_scale: float | None = None  # None: the fixture file does not use it
        colour = GREEN
        try:
            definition = load_fixture_definition(path)
        except Exception as exc:
            text = self.fixture_problem = f"The fixture file is not valid: {exc}"
            colour = RED
        else:
            if definition is None:
                self.no_fixture = True
                text, colour = NO_FIXTURE_TEXT, RED
            elif definition.measured_positions_m is None:
                self.print_scale = definition.print_scale
                size = (
                    ""
                    if self.print_scale == 1.0
                    else f" with the size factor {self.print_scale:g} of the print"
                )
                text = (
                    f"Fixture {definition.fixture_id}: only the design positions{size}. The result "
                    "gets the warning fixture_not_measured."
                )
                colour = AMBER
            else:
                text = f"Fixture {definition.fixture_id}: measured positions."
        self._show_fixture(text, colour)
        self.fixture_label.setToolTip(str(path))
        self.scale_button.setVisible(self.print_scale is not None)

    def _show_fixture(self, text: str, colour: str) -> None:
        self.fixture_label.setText(text)
        set_css(self.fixture_label, f"color: {colour};")

    def select_fixture_file(self, source: Path | None = None) -> bool:
        """Copy a fixture definition file into the store (``fixture.json``). ``source`` None: the
        user selects the file. True: the app kept it."""
        if source is None:
            picked, _ = QFileDialog.getOpenFileName(
                self, "Select the fixture definition", "", "Fixture definition (*.json)"
            )
            if not picked:
                return False
            source = Path(picked)
        try:
            save_fixture_definition(source, self.calibration_root())
        except (OSError, ValueError) as exc:
            return self._fixture_written(f"The app did not keep {source.name}: {exc}")
        return self._fixture_written("")

    def enter_print_scale(self, factor: float | None = None) -> bool:
        """Write the size factor of the printed fixture into the fixture file of the store (issue
        #681). ``factor`` None: the user enters it. True: the app kept it."""
        self.refresh_fixture()
        if factor is None:
            if self.print_scale is None:
                return False
            factor, entered = QInputDialog.getDouble(
                self,
                "Size of the print",
                SCALE_QUESTION,
                self.print_scale,
                PRINT_SCALE_MIN,
                PRINT_SCALE_MAX,
                4,
            )
            if not entered:
                return False
        try:
            save_print_scale(factor, self.calibration_root())
        except (OSError, ValueError) as exc:
            return self._fixture_written(f"The app did not keep the size of the print: {exc}")
        return self._fixture_written("")

    def _fixture_written(self, problem: str) -> bool:
        """After a change of the fixture file: show it, and ``problem`` if there is one."""
        self.refresh_fixture()
        if problem:
            self._show_fixture(f"{problem}\n{self.fixture_label.text()}", RED)
        self.step.changed.emit()
        return not problem

    # ------------------------------------------------------------------ the state

    def inputs(self, state: Mapping[str, Any], trigger: bool = False) -> SessionInputs:
        """``state``: what the main window knows."""
        step = self.step
        state = {**state, "unconfirmed": state["unconfirmed"] or step.waits_for_stop}
        return SessionInputs(
            state=step.state,
            light=step.light,
            refused=step.refused,
            ended=step.ended,
            failed=step.failed,
            loose=step.loose,
            status=step.status,
            pictures=step.pictures and step.state == "idle",
            solving=step.solving,
            has_new=step.has_new,
            trigger=trigger,
            others=step.others,
            fixture_problem=self.fixture_problem,
            no_fixture=self.no_fixture,
            hello=getattr(self.proxy.link_status, "hello", None),
            **state,
        )

    def _note(self, i: SessionInputs, by_hand: bool) -> str:
        """The last text of the core, if the page does not tell it in another place."""
        text = getattr(i.status, "text", "")
        told = (i.refused, i.failed, i.ended, getattr(i.status, "camera_problem", ""))
        if text == NOT_SEEN_TEXT and not by_hand:
            return ""  # it tells to push a button that does not show now
        if not text or text in told or text.startswith((*KNOWN_TEXTS, "Session calibration #")):
            return ""
        return page_names(text)

    def show_state(self, i: SessionInputs) -> None:
        """It changes the widgets and their places only after a change, as
        ``CalibrationStepPage.show_state`` (issue #675)."""
        view = session_view(i)
        # The time of the arm changes each second, and only ``view`` uses it.
        reads = (view, replace(i, seconds=None))
        if reads == self._shown:
            return
        self._show(i, view)
        self._shown = reads
        self._arrange()
        self._arrange_later()  # Qt tells a new size of the letters to one layout in each round

    def _show(self, i: SessionInputs, view: SessionView) -> None:
        self.card.show_word(view.word, view.colour)
        self.state_label.setText(view.text)
        set_css(self.state_label, "color: #ffb0ab; font-weight: bold;" if view.problem else "")
        lines = [
            f"{'\N{CHECK MARK}' if ok else '\N{MULTIPLICATION X} MISSING:'} {text}"
            for ok, text in view.conditions
        ]
        if i.no_fixture:
            lines.append(f"\N{MULTIPLICATION X} {NO_FIXTURE_LINE}")
        self.conditions_label.setText("\n".join(lines))
        self.conditions_label.setVisible(bool(view.start))
        self.start_button.setText(view.start)
        self.start_button.setVisible(bool(view.start))
        self.start_button.setEnabled(view.start_enabled)
        self.start_button.setToolTip(view.start)
        self.caution_label.setVisible(bool(view.start))
        self.end_button.setVisible(view.end)
        # ``SessionStep.busy``, from the inputs: all that this reads is in ``reads``.
        taking = i.state != "idle" or i.loose or i.pictures or i.solving
        self.intro_label.setVisible(not taking and not i.has_result)
        self.steps_card.show_steps(view.steps, self._note(i, view.by_hand))
        self.result_card.show_result(None if taking else i.status, not i.has_new)
        self.hand_card.setVisible(view.by_hand)
        self.values_card.setVisible(not taking)
        self.lock_button.setEnabled(i.session == "running" and not i.active)

    # ------------------------------------------------------------------ the end and the size

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 (Qt name)
        """It reads the fixture file. It sends nothing."""
        super().showEvent(event)
        self._shown = None
        if not event.spontaneous():
            self._told = False
            self.refresh_fixture()

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802 (Qt name)
        """Each way that hides the page ends the pictures: another page, the list, a minimised
        window, the end of the app."""
        super().hideEvent(event)
        held = self.step.held
        self.step.leave()
        if not event.spontaneous():  # else the user made the window small: the page comes back
            if held and not self._told:  # one way out can hide the page two times
                self._told = True
                self.reported.emit(LEFT_TEXT)
            self.step.forget_end()

    def set_window_width(self, width: int) -> None:
        super().set_window_width(width)
        self._fit_key = self._shown = None
        for button in self.findChildren(ElidedButton):
            if button is not self.back_button:
                set_px(button, scaled(TEXT_PX, width), True)
        self._arrange_later()

    def _set_letters(self, smaller: int) -> None:
        for card in (self.card, self.steps_card, self.hand_card, self.result_card):
            for label in card.findChildren(QLabel):
                if label is not card.title_label:
                    pixels = scaled(TEXT_PX, self._width) - smaller
                    set_px(label, pixels, label is card.word_label)

    def _card_height(self, width: int) -> int:
        """The height of the card at the left with this width, to the end of its buttons."""
        rows = self.card.rows
        margins, space = rows.contentsMargins(), rows.spacing()
        inner = width - margins.left() - margins.right()
        labels = (self.state_label, self.caution_label, self.safety_label)
        parts = [self.card.head.sizeHint().height()]
        parts += [w.heightForWidth(inner) for w in labels if not w.isHidden()]
        buttons = self.card.findChildren(ElidedButton)
        parts += [max(b.sizeHint().height(), 30) for b in buttons if not b.isHidden()]
        return margins.top() + sum(parts) + space * len(parts)

    def _right_height(self, width: int) -> int:
        """The height of the steps, the end of the state by hand and the result with this width."""
        height = 0
        for card in (self.steps_card, self.hand_card, self.result_card):
            if card.isHidden():
                continue
            margins, space = card.rows.contentsMargins(), card.rows.spacing()
            inner = width - margins.left() - margins.right()
            labels = [
                w
                for w in card.findChildren(QLabel)
                if w not in (card.title_label, card.word_label) and not w.isHidden()
            ]
            parts = [card.head.sizeHint().height(), *(w.heightForWidth(inner) for w in labels)]
            height += margins.top() + sum(parts) + space * len(parts) + margins.bottom() + 8
        return height

    def _fit(self, least: int, whole: int, room: int) -> int:
        """The width of the card at the left with which the warnings, the buttons, the steps, the
        end of the state by hand and the result show without a scroll, for each size of the letters
        of the system."""
        cards = (self.card, self.steps_card, self.hand_card, self.result_card)
        labels = [w for card in cards for w in card.findChildren(QLabel)]
        key = (
            (least, whole, room, self._width),
            tuple((w.text(), w.isHidden()) for w in labels),
            self.hand_card.isHidden(),
            tuple(b.isHidden() for b in self.card.findChildren(ElidedButton)),
        )
        if key == self._fit_key:
            return self._card_width
        best = least
        for smaller in SMALLER:
            self._set_letters(smaller)
            widths = range(least, max(least, whole - RIGHT_MIN_PX) + 1, CARD_STEP_PX)

            def highest(width: int) -> int:
                return max(self._card_height(width), self._right_height(whole - width))

            best = next((w for w in widths if highest(w) <= room), 0)
            if best:
                break
            best = min(widths, key=highest)
        self._fit_key, self._card_width = key, best
        return best

    def complete_width(self) -> int:
        """The width that shows the longest button of the card complete."""
        margins = self.card.rows.contentsMargins()
        texts = (START_BUTTON, AGAIN_BUTTON, END_BUTTON)
        widest = max(self.start_button.width_for(text) for text in texts)
        return widest + margins.left() + margins.right()

    def _arrange_later(self) -> None:
        """After the layout pass of Qt, one time. It is only for the places and the sizes."""
        if not self._waits:
            self._waits = True
            QTimer.singleShot(0, self, self._arrange)

    def _arrange(self) -> None:
        """The place and the width of the two columns. Not in a layout pass of Qt."""
        self._waits = False
        margins, view = self.body.contentsMargins(), self.scroll.viewport()
        room = view.height() - margins.top() - margins.bottom()
        if not self.intro_label.isHidden():
            whole = view.width() - margins.left() - margins.right()
            room -= self.intro_label.heightForWidth(whole) + self.body.spacing()
        width = view.width() - margins.left() - margins.right() - self.columns.spacing()
        needed = self.complete_width()
        wide = view.width() >= WIDE_PX and width - needed >= RIGHT_MIN_PX
        left = max(width * LEFT_PART // (LEFT_PART + RIGHT_PART), needed)
        if wide:
            left = self._fit(left, width, room)
        elif self._fit_key is not None:  # the usual letters again
            self._fit_key = None
            self._set_letters(0)
        self.columns.setStretch(0, left)
        self.columns.setStretch(1, max(width - left, 1))
        if wide is not self._wide:
            self._wide = wide
            direction = QBoxLayout.Direction
            self.columns.setDirection(direction.LeftToRight if wide else direction.TopToBottom)
        # From the inside to the outside. Qt tells a new size of the letters to one layout in each
        # round of the events, and until then the layouts above it cut the texts.
        for widget in (self.card, self.steps_card, self.hand_card, self.result_card, self.right):
            lines = widget.layout()
            if lines is not None:
                lines.invalidate()
            widget.updateGeometry()
        self.columns.update()  # ``setStretch`` does not ask Qt for a new layout
        content = self.content.layout()
        if content is not None:
            content.activate()

    def event(self, event: QEvent) -> bool:
        if event.type() in LOOK_CHANGES:  # the texts can get another size
            self._fit_key = self._shown = None
            self._arrange_later()
        return super().event(event)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt name)
        if event.type() == QEvent.Type.Resize and obj is self.scroll.viewport():
            self._arrange_later()
        return super().eventFilter(obj, event)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 (Qt name)
        super().resizeEvent(event)
        self._arrange_later()
