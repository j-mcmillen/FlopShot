"""The hit state of the main window: one large word that tells if a hit is recorded now (issue
#554, proposal of issue #542, section 8.1).

``hit_state`` is a pure function: it gets the last events that the window has (``HitInputs``)
and gives the word, the next action, the colour and the symbol (``HitState``). It has no widget,
reads no clock and sends nothing. The first row that is true gives the state:

1. ``fault``: a fault is open (``FaultRaised`` until the user closed the window or the core
   cleared the fault), or ``ArmState.state`` is "fault".
2. ``not_connected``: no session that runs, no ``LinkStatus`` with ``connected`` and ``ready``,
   or a ``CameraStatus`` with ``connected`` False. A camera without a status does not count: a
   session with no cameras has none.
3. ``shot``: ``ShotStarted`` came and the record or its analysis is not complete, or the data of
   a missed shot come (``DumpProgress``). After ``SHOT_WAIT_S`` without an event, the state goes:
   a lost analysis must not hide the next states.
4. ``result``: the last shot has its shot data, or it gets none. For ``RESULT_S``, or until a
   ball comes to the tee (``follow_tee``). A problem of the tee watcher comes before it.
5. ``not_ready`` with "Hit heard, but no shot recorded: ...": the closed ball gate blocked a trigger
   (``TriggerBlocked``, owner decision D12) in the last ``BLOCKED_S`` (``_blocked``). The section
   below has its rules.
6. ``not_calibrated``: the strobe cannot be armed now (``status.can_be_armed`` is False) and a
   calibration is missing (``missing_calibration``). Three conditions of ``not_ready`` come before
   it (``_steps_first``): the instruction of a closed fault, a start failure that stops the
   shots, and a problem of the tee watcher.
7. ``not_ready``: the first missing condition (``_not_ready``). One of them is the problem of the
   tee watcher (``TeeWatchProblem``, owner decision D13): the text of the core, with "Push R to arm
   again.", until the next arm. It is not a fault. It also comes before the result (row 4): the
   text of a failed result would hide it.
   An arm that a calibration step started (``ArmState.step``, issue #614) is always ``not_ready``.
   While the setup light (issue #613) is asked for or on, an arm is only for the pictures: the
   states 8 and 9 never come, and the text tells the light.
8. ``armed_not_watched``: a confirmed normal arm, but the tee watcher is off or has no tee zone,
   or its status is "stale" while the ball gate is open: a trigger starts a shot, but the app
   does not see the tee.
9. ``ready``: a confirmed normal arm, its time is not at its end, and the tee indicator shows the
   open ball gate (``tee_status.tee_indicator``: the gate is "open" and the status is not
   "stale"). The core must know the gate (``TeeEvent.gate_known``).

The blocked trigger (row 5). It is not certain that there was a hit: the radar also counts a
practice swing or a person who moves. Thus no text tells "shot" as a fact. The words are "Hit
heard" (owner), and "Swing or hit heard" when only the radar can give the trigger. The event comes
up to 1 s after the trigger, or later on a slow link.

- It ends after ``BLOCKED_S``, at the next state 8 or 9 (the gate is open: a hit is recorded now)
  and at the next shot or missed-shot transfer (``MainWindow`` removes it then).
- The result of the last shot (row 4) keeps its ``RESULT_S``: a player who moves after a good shot
  must not make its result go away. ``BLOCKED_S`` is longer, thus the blocked trigger shows after
  it.
- The button "M  Record it as a missed shot" shows for ``RADAR_DATA_S`` after the time of the event.
  Then the second line tells that key M does not get the radar data of this hit any more. The time
  counts from the event, also when the result of the shot before showed first.
- The steps that come first stay first (``_before_blocked``): a doubt about the arm state, a closed
  fault, a start failure, the fixture, a bench arm and a problem of the tee watcher.
- ``BLOCK_REASONS`` has the words and the next action for each reason. ``shows_blocked`` tells which
  events show: not "manual" (the user pushed the button of the manual trigger), not "calibration"
  (the flashes of the calibration, or a person at the unit), also not while the setup light is
  asked for or on (the same reason; ``MainWindow`` writes a line in the message list) and not
  "after_shot" (normally a sound
  or a movement of the shot that was recorded: a line in the message list tells it).

The start failures (``LinkStatus.failed``, core/health.py) that stop the shots
(``shot_stop_text``). A hit gives no shot, or no good record, when one of these parts did not
start:

- "sequencer": the controller makes no shot.
- "strobe" and "adc": the firmware refuses to arm, thus no trigger starts a shot.
- "camera": no camera triggers, or no shutter signals. The default ``camera_sync`` gives a flash
  only after the shutter signals: no image shows the ball.
- "radar" (owner decision of 29 December 2026): the microphone still starts a shot, but each such
  shot fails the required check ``radar_data``. Thus no hit gives a good record.

"mic" alone does not stop the shots: the radar starts them. With "radar" and "mic" together, no
sensor starts a shot: the text tells the two.

"dump" stops only the data of a missed shot, and "link" cannot come in a record. The mark of the
controller is red for each failure.

Safety: no text tells that the strobe is not armed. Only the safety block tells the arm state
(``status.arm_view``). In a state of doubt (``ArmState.unconfirmed``, or a stop that is not
confirmed) the state is ``not_ready``. The words of the states 8 and 9 are the texts of the tee
indicator: a text of the app never starts with the word of the arm command (the source scan of
tests/test_core_safety.py).
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field, replace
from enum import Enum, auto
from typing import Any, Literal

from flopshot.core.analysis import (
    MODE_FULL,
    MODE_NO_SESSION,
    MODE_NOMINAL,
    MODE_SYNTHETIC,
    REASON_SESSION_CALIBRATION_OLD_CAMERA,
)
from flopshot.core.health import FAILED_ACTION, PART_TEXTS
from flopshot.dataset.shotdata import MEASURED, ShotData, ShotValue
from flopshot.ui import style
from flopshot.ui.fault_window import POWER_OFF_TEXT
from flopshot.ui.page_names import page_names
from flopshot.ui.session_results import SOLVES
from flopshot.ui.shot_entry import LIVE_OFF_TEXT, MISSED_TEXT
from flopshot.ui.status import calibration_text, can_be_armed, is_unconfirmed, seconds_left
from flopshot.ui.tee_status import (
    DARK_TEXT,
    FAULT_HINT,
    FLASH_FAULT_TEXT,
    FRAMES_FAULT_TEXT,
    GATE_OPEN_TEXT,
    NO_IMAGE_TEXT,
    NO_ZONE_TEXT,
    OFF_TEXT,
    PLACED_TEXT,
    SEVERAL_TEXT,
    STILL_TEXT,
    tee_indicator,
)


class HitKind(Enum):
    """The states, in their sequence. The values are no texts: the word of the arm command is
    not a text of the user interface."""

    FAULT = auto()
    NOT_CONNECTED = auto()
    SHOT = auto()
    RESULT = auto()
    NOT_CALIBRATED = auto()
    NOT_READY = auto()
    ARMED_NOT_WATCHED = auto()
    READY = auto()


#: The functions of the button of the banner. None of them arms, stops or triggers. "missed" is the
#: function of key M.
HitAction = Literal["start_session", "calibration", "tee_zones", "missed"]
Symbol = Literal[
    "alert", "plug", "dots", "flag", "cross", "question", "target", "pause", "eye_off", "check"
]

#: A result shows for this time, if no ball comes to the tee before.
RESULT_S = 8.0
#: The longest time of ``shot`` without an event of the shot.
SHOT_WAIT_S = 30.0
#: A blocked trigger shows for this time: long enough to read it from the mat and to go to the
#: computer.
BLOCKED_S = 15.0
#: Key M gets the radar data of a blocked trigger only for this time after ``TriggerBlocked.t_ns``.
#: The dump of the controller has the last 10 s before the push. The trigger can be 1 s older than
#: the event, and 1 s is for the way of the command.
RADAR_DATA_S = 8.0
S_NS = 1_000_000_000

FAULT_WORD = "FAULT"
NOT_CONNECTED_WORD = "NOT CONNECTED"
NOT_CALIBRATED_WORD = "NOT CALIBRATED"
NOT_READY_WORD = "NOT READY"
MISSED_WORD = "MISSED"

HIT_TEXT = "Hit the ball."
ARM_TEXT = "Push R to arm the strobe."
#: The state "session calibration" (``_fixture``). The core tells that the state is active, not that
#: the fixture is there.
FIXTURE_TEXT = "Remove the fixture: it is possibly still on the mat."
FIXTURE_ARMED_TEXT = "Push Stop (Esc) first. Then remove the fixture from the mat."
FIXTURE_DETAIL = "The session calibration state is active: the ball gate is locked."
SESSION_SOLVES_TEXT = "The app calculates the result. Leave the fixture on the mat."
SESSION_LIGHT_TEXT = "The session calibration uses the strobe. Do not go to the unit."
SESSION_LIGHT_DETAIL = "Push Stop (Esc) to end it. The ball gate is locked: no shot."
#: Before the core tells that the light is on, an arm of before can still be there.
SESSION_WAITS_DETAIL = "Push Stop (Esc) to end it."
NOT_WATCHED_TEXT = "A trigger starts a shot. The app does not know if a ball is on the tee."
CALIBRATION_ARM_TEXT = (
    "The strobe is armed by the calibration. The ball gate stays closed: a trigger starts no shot."
)
STALE_OPEN_TEXT = "The ball gate is open: a trigger starts a shot."
GATE_UNKNOWN_TEXT = "The app does not know the state of the ball gate. Wait."
NO_CALIBRATION_ACTION = "Push R to hit without it."
#: Without a camera calibration (issue #627).
NO_BALL_VALUES_ACTION = "Push R to hit without it: the shot gives no ball values."
KEEP_AWAY_TEXT = "Keep away from the emitters until the end of the arm time."
TRIES_AGAIN_TEXT = "The app tries to connect again."
CONNECT_TEXT = "Push Connect to try again."
#: The starts of the ``LinkStatus.text`` of a lost link that the app opens again by itself
#: (``DISCONNECT_TEXT``, ``NO_ANSWER_TEXT``, ``RECONNECT_TEXT`` and ``TAKE_BACK_TEXT`` of
#: core/core.py). Each other text is a problem that stays, for example a refused protocol version.
USUAL_LOST_TEXTS = (
    "The controller is disconnected.",
    "The controller does not answer.",
    "The app closes the controller port and opens it again now.",
    "The app connects to the controller again.",
)
#: The setup light (issue #613): the watch flashes are only for the pictures of the setup.
#: Short texts: the smallest window shows all of them.
LIGHT_ON_TEXT = "Light for the pictures: no shot."
LIGHT_WAITS_TEXT = "Push R for the light of the pictures. No shot."
#: A calibration step (issue #630): the app arms, the user does not push R.
STEP_WAITS_TEXT = "The app arms the strobe for the calibration. Wait."
LIGHT_ON_DETAIL = "Push Stop (Esc) to end it. To hit, leave this page, then push R."
#: Armed, but the light is not "on": the gate can still be open (core/watch_light.py), thus this
#: text does not tell "no shot".
LIGHT_COMES_TEXT = "The light is not on yet. Wait."
LIGHT_COMES_DETAIL = "Do not go to the unit before it is on."
PREVIEW_REASON = "The setup preview is open."
DOUBT_TEXT = "The controller did not confirm the arm state. Keep away from the emitters."
DOUBT_DETAIL = "Push Stop (Esc) to send stop again."
STOP_SENT_TEXT = "The app sent stop. Wait until the controller confirms it."
BENCH_TEXT = "A bench test runs. Push Stop (Esc), then push R."
TIME_END_TEXT = "The arm time is at its end. Push R."
NO_ARM_STATE_TEXT = "Wait for the arm state of the controller."
AFTER_FAULT_TEXT = "Do the steps of the fault text. Then push R."
AFTER_POWER_OFF_TEXT = (
    "Disconnect the power supply first. Do the steps of the fault text. Restart the controller."
)
MARK_NO_HLA = "not calibrated: no horizontal launch angle"
MARK_NOMINAL = "not calibrated: no ball speed and no launch angles"
MARK_MOVED = "not calibrated: the unit moved after the session calibration"

#: The next action for each reason of ``ArmManager.block_reason`` (core/arm.py) that does not tell
#: it itself. The key is the start of the reason. (The reason for a bench arm is not here: the
#: core gives it only with ``ArmState.state`` "bench", and ``_not_ready`` reads that state.)
CANNOT_ARM_ACTIONS: tuple[tuple[str, str], ...] = (
    ("No session: the session ends.", "Wait. Then start a session."),
    ("No controller link in this session.", "End the session. Start it with a controller."),
    ("The controller port is released", "Wait until the firmware update is complete."),
    ("The controller is not connected.", "Examine the USB cable and the power supply."),
    ("The controller has protocol version 1.", "Use the page Settings, section Firmware."),
    # A step page has the pictures (``LightPage``) or gave them back a moment ago.
    ("The setup preview is open.", "Leave that page."),
    ("The free disk space is less than 2 GB.", "Make free space on the disk."),
)
#: The parts of the controller without which a hit gives no shot or no good record (the module text
#: tells why), the most important first. One of them is sufficient.
SHOT_PARTS = ("sequencer", "strobe", "adc", "camera", "radar")
#: The sensors that start a shot: when the two failed, the text tells the two.
TRIGGER_PARTS = ("mic", "radar")
#: What to do after a required check that failed (core/checks.py).
CHECK_ACTIONS: dict[str, str] = {
    "frame_a": "Examine camera A and its cable. Hit again.",
    "frame_b": "Examine camera B and its cable. Hit again.",
    "flash_count": "Examine the strobe board and its power supply. Hit again.",
    "flashes_in_exposure": "Examine the exposure of the cameras. Hit again.",
    "radar_data": "Examine the USB cable of the controller. Hit again.",
}
NO_RESULT_ACTION = "Look at the images and the checks. Hit again."
#: After a shot without a camera calibration: the reason already tells to calibrate the cameras.
CALIBRATE_ACTION = "Do the step Camera calibration on the page Setup. Then hit again."
NO_RADAR_DATA_TEXT = "Key M does not get the radar data of this hit any more."
LIVE_OFF_ACTION = "This session only records the shots."

HEARD_TEXT = "Hit heard"
RADAR_HEARD_TEXT = "Swing or hit heard"
PUT_BALL_ACTION = "Put a ball on the tee and wait for TEE READY."
WAIT_ACTION = "Wait for TEE READY before each hit."
#: ``TriggerBlocked.reason``: (the reason in plain words, the next action). An action "": the next
#: action of the state of now (``_not_ready``) tells more. The ball is usually not on the tee after
#: a hit, thus the reasons of a ball that was there also tell to put a ball there.
BLOCK_REASONS: dict[str, tuple[str, str]] = {
    "no_ball": ("there was no ball on the tee", PUT_BALL_ACTION),
    "outside": (
        "the ball was not in the tee zone",
        "Put the ball into the tee zone and wait for TEE READY.",
    ),
    "several": (
        "there was more than one ball",
        "Leave one ball on the tee and wait for TEE READY.",
    ),
    "moving": ("the ball was not still for long enough", PUT_BALL_ACTION),
    "just_placed": (
        "the ball was just placed: the gate was not open yet",
        PUT_BALL_ACTION,
    ),
    "dark": (
        "the images of the tee were too dark",
        "Examine the light and the tee zone. Wait for TEE READY.",
    ),
    "no_frames": (
        "the cameras gave no new images",
        "Examine the cameras. Wait for TEE READY.",
    ),
    "no_status": ("the tee watcher had no result yet", WAIT_ACTION),
    "gate_not_known": ("the app did not know the state of the ball gate", WAIT_ACTION),
    "not_watched": ("the tee watcher did not operate", ""),
    "watch_fault": ("the tee watcher had a problem", ""),
    # These two do not show in the banner (``shows_blocked``).
    "after_shot": ("the app still did the check after the last shot", WAIT_ACTION),
    "calibration": ("a calibration is active", ""),
}

#: The tee states that show a ball: a new ball on the tee ends a result.
BALL_TEXTS = frozenset({SEVERAL_TEXT, STILL_TEXT, PLACED_TEXT, GATE_OPEN_TEXT})


@dataclass(frozen=True, slots=True)
class HitState:
    kind: HitKind
    word: str  # the large word
    action: str  # the next action: one or two short sentences
    colour: str
    symbol: Symbol
    detail: str = ""  # a second, smaller line
    button: HitAction | None = None
    mark: str = ""  # "not calibrated: ..." while the user hits without a calibration

    @property
    def text(self) -> str:
        """All the texts (the tooltip)."""
        return "\n".join(t for t in (self.word, self.action, self.detail, self.mark) if t)


@dataclass(frozen=True, slots=True)
class ShotInWork:
    """A shot whose record or analysis is not complete. ``t_ns``: its last event."""

    number: int
    t_ns: int
    phase: Literal["receiving", "analysis", "missed"] = "receiving"


@dataclass(frozen=True, slots=True)
class LastResult:
    """The end of the last shot. ``data`` None: a missed-shot record. ``failed_check``: the name
    and the text of the first required check that failed. ``tee_text``: the tee state now."""

    number: int
    t_ns: int
    data: ShotData | None
    failed_check: tuple[str, str] | None = None
    tee_text: str = ""


@dataclass(frozen=True, slots=True)
class BlockedHit:
    """The last trigger that the closed ball gate blocked (``TriggerBlocked``). ``t_ns``: the time
    of the event (``TriggerBlocked.t_ns``). ``text``: the reason in the words of the core."""

    t_ns: int
    reason: str
    source: str | None = None
    text: str = ""

    @property
    def why(self) -> str:
        """The reason in plain words, for the middle of a sentence."""
        known = BLOCK_REASONS.get(self.reason)
        if known is not None:
            return known[0]
        text = " ".join(self.text.split()).rstrip(".") or "the ball gate was closed"
        return text[0].lower() + text[1:]

    @property
    def heard(self) -> str:
        return RADAR_HEARD_TEXT if self.source == "radar" else HEARD_TEXT


@dataclass(frozen=True, slots=True)
class HitInputs:
    """The last events and states that the main window has. None: no such event yet."""

    now_ns: int
    session: str = "none"  # ``AppProxy.state``
    link_status: Any | None = None
    cameras: Mapping[str, Any | None] = field(default_factory=dict)
    arm: Any | None = None
    tee: Any | None = None
    calibration: Any | None = None
    live_calibration: Any | None = None
    #: The text of the open fault, or None. ``fault_power_off``: as ``FaultRaised.power_off``.
    fault: str | None = None
    fault_power_off: bool = False
    #: What to do after a fault that the user closed, until the next arm or restart, or "".
    after_fault: str = ""
    #: The core message of an arm request that did not arm (``status.is_arm_not_sent``), or "".
    not_sent: str = ""
    shot: ShotInWork | None = None
    result: LastResult | None = None
    blocked: BlockedHit | None = None
    #: The text of ``TeeWatchProblem`` until the next arm, or "".
    tee_problem: str = ""
    #: The last ``WatchLightEvent``: with the state "on", this arm is only light for the setup.
    light: Any | None = None
    #: The step page that has the setup preview of the core open (issues #613 and #623).
    light_page: LightPage | None = None


@dataclass(frozen=True, slots=True)
class LightPage:
    """The step page that has the setup preview of the core open. ``looking``: for other light, it
    did not ask for the flashes (``SetupLight.looking``)."""

    title: str
    looking: bool = False

    @property
    def way_out(self) -> str:
        first = "End the pictures" if self.looking else "Ask for the light again"
        return f"{first}, or leave {self.title}."

    @property
    def reason(self) -> str:
        return f"The page {self.title} is open. {self.way_out}"


def shows_blocked(event: Any) -> bool:
    """The banner and the history show this ``TriggerBlocked`` (the module text has the reasons)."""
    return event.source != "manual" and event.reason not in ("calibration", "after_shot")


def sentence(text: str) -> str:
    """``text`` in one line, with a capital letter at the start and a full stop. A text of the core
    gets the name of the page (``page_names``)."""
    text = " ".join(page_names(text).split())
    if not text:
        return ""
    text = text[0].upper() + text[1:]
    return text if text[-1] in ".!?" else f"{text}."


def first_failed_check(checks: Mapping[str, Any] | None) -> tuple[str, str] | None:
    """The name and the text of the first required check that failed."""
    for row in (checks or {}).get("results", ()):
        if row.get("required") and row.get("pass") is not True:
            return str(row.get("name", "")), str(row.get("text", "") or row.get("name", ""))
    return None


def follow_tee(result: LastResult | None, tee_text: str) -> LastResult | None:
    """The result after a new tee state. A change to a state with a ball ends it: the player put
    the next ball on the tee. Other changes keep it: directly after a shot the state goes from
    "TEE READY" to "NO TEE IMAGE" and "NO BALL", and the player did not read the values yet."""
    if result is None or tee_text == result.tee_text:
        return result
    return None if tee_text in BALL_TEXTS else replace(result, tee_text=tee_text)


def shot_stop_text(failed: Collection[str]) -> str:
    """What does not operate (core/health.py) when a start failure of the controller stops the
    shots, or "" (the module text gives the list of the parts and the reasons)."""
    for part in SHOT_PARTS:
        if part in failed:
            if part in TRIGGER_PARTS and all(p in failed for p in TRIGGER_PARTS):
                return " ".join(PART_TEXTS[p] for p in TRIGGER_PARTS)
            return PART_TEXTS[part]
    return ""


def waits_for_camera(calibration: Any | None) -> bool:
    """The app uses the camera calibration only when the second camera connected (the rule of
    ``status.calibration_text``)."""
    return bool(
        getattr(calibration, "camera_waiting", False)
        and getattr(calibration, "camera_calibration_id", None)
        and not getattr(calibration, "camera_problem", "")
        and not getattr(calibration, "session_calibration_id", None)
    )


def missing_calibration(calibration: Any | None, live: Any | None) -> tuple[str, str]:
    """(what is missing, the mark), or two empty texts. The state of the live analysis comes
    first: it is what the next shot gets. Without the two events, nothing is known: no text.

    A mark without a missing calibration: the shots have all their values, but the user must do
    the session calibration again (the text of ``LiveCalibrationStatus``)."""
    mode = getattr(live, "mode", "")
    if mode == MODE_SYNTHETIC:
        return "", ""
    if getattr(calibration, "movement", "") == "moved":
        return "The unit moved after the session calibration.", MARK_MOVED
    if mode == MODE_FULL:
        old = getattr(live, "reason_code", "") == REASON_SESSION_CALIBRATION_OLD_CAMERA
        return "", sentence(getattr(live, "text", "")) if old else ""
    if waits_for_camera(calibration):
        # The first line: the next one is about the optics of the calibration.
        text = calibration_text(replace(calibration, session_cal_active=False))[2]  # type: ignore[type-var]
        # Until then the app does not use the calibration: no ball values.
        return text.partition("\n")[0], MARK_NO_HLA if mode == MODE_NO_SESSION else MARK_NOMINAL
    if mode == MODE_NOMINAL:
        problem = getattr(calibration, "camera_problem", "")
        what = (
            "The camera calibration cannot be used."
            if problem or getattr(calibration, "camera_calibration_id", None)
            else "There is no camera calibration."
        )
        return what, MARK_NOMINAL
    if mode == MODE_NO_SESSION:
        return _no_session_calibration(calibration), MARK_NO_HLA
    if calibration is None:
        return "", ""
    if getattr(calibration, "camera_problem", ""):
        return "The camera calibration cannot be used.", MARK_NOMINAL
    if not getattr(calibration, "camera_calibration_id", None):
        return "There is no camera calibration.", MARK_NOMINAL
    if not calibration.session_calibration_id or calibration.status == "fail":
        return _no_session_calibration(calibration), MARK_NO_HLA
    return "", ""


def _no_session_calibration(calibration: Any | None) -> str:
    if getattr(calibration, "status", None) == "fail":
        return "The session calibration failed."
    return "There is no session calibration."


def cannot_arm_action(reason: str) -> str:
    """The reason of the core why it cannot arm, then the next action."""
    if not reason:
        return "The app cannot arm now. Wait."
    for start, action in CANNOT_ARM_ACTIONS:
        if reason.startswith(start):
            return f"{sentence(reason)} {action}"
    return sentence(reason)


# ---------------------------------------------------------------- the rows of the table


def _not_connected(i: HitInputs) -> HitState | None:
    def state(action: str, detail: str = "", button: HitAction | None = None) -> HitState:
        return HitState(
            HitKind.NOT_CONNECTED, NOT_CONNECTED_WORD, action, style.NEUTRAL, "plug", detail, button
        )

    if i.session == "none":
        return state("There is no session. Start a session.", button="start_session")
    if i.session == "starting":
        return state("The session starts. Wait.")
    if i.session == "ending":
        return state("The session ends. Wait.")
    link = i.link_status
    if link is None or (link.connected and not link.ready):
        return state("The app connects to the controller. Wait.")
    if not link.connected:
        if getattr(link, "released", False):
            return state("A firmware update uses the controller. Wait until it is complete.")
        # Nobody goes to the unit while the strobe can be armed.
        away = f"{KEEP_AWAY_TEXT} " if can_be_armed(i.arm) else ""
        no_answer = getattr(link, "no_answer", False)
        text = sentence(link.text)
        if text and not no_answer and not text.startswith(USUAL_LOST_TEXTS):
            return state(f"{away}{text}", CONNECT_TEXT)
        what = "does not answer" if no_answer else "is disconnected"
        return state(
            f"{away}The controller {what}. Examine the USB cable and the power supply.",
            TRIES_AGAIN_TEXT,
        )
    lost = [c.upper() for c, s in sorted(i.cameras.items()) if s is not None and not s.connected]
    if lost:
        what = "Camera A and camera B are" if len(lost) > 1 else f"Camera {lost[0]} is"
        cable = "their USB cables" if len(lost) > 1 else "its USB cable"
        return state(f"{what} disconnected. Examine {cable}. Then push Connect.")
    return None


def _shot(i: HitInputs) -> HitState | None:
    shot = i.shot
    if shot is None or i.now_ns - shot.t_ns > SHOT_WAIT_S * S_NS:
        return None
    action = {
        "receiving": "Receiving the data...",
        "analysis": "Calculating the shot data...",
        "missed": "Missed shot: receiving the data...",
    }[shot.phase]
    return HitState(HitKind.SHOT, f"SHOT #{shot.number:04d}", action, style.SHOT, "dots")


def _mark_words(value: ShotValue) -> str:
    """ "estimated", "low confidence", the two, or "": a measured value needs no word."""
    return ", ".join(mark for mark in value.marks if mark != MEASURED)


def values_text(data: ShotData) -> str:
    """``Ball speed 125.3 mph   Launch 17.8 deg (estimated)   1.6 deg L (low confidence)``: the
    values that the result has, with their marks. When all of them have the same marks, these
    come one time, at the start: ``Estimated: ball speed 125.3 mph   launch 17.8 deg``."""
    found: list[tuple[str, str]] = []
    for key, name in (("ball_speed_mps", "Ball speed "), ("vla_deg", "Launch "), ("hla_deg", "")):
        value = data.value(key)
        if value.has_value:
            number, _, side = value.text.partition(" ")
            unit = "deg" if value.unit == "\N{DEGREE SIGN}" else value.unit
            found.append((f"{name}{number} {unit} {side}".rstrip(), _mark_words(value)))
    if len(found) == 1 and data.value("hla_deg").has_value:
        found = [(f"Direction {found[0][0]}", found[0][1])]
    if not found:
        # Only the club speed or the spin: the name and the line of the shot browser.
        found = [
            (f"{v.info.label} {v.text} {v.unit}", _mark_words(v))
            for v in data.values
            if v.has_value
        ]
    marks = {mark for _, mark in found}
    if len(found) > 1 and len(marks) == 1 and "" not in marks:
        texts = "   ".join(text[:1].lower() + text[1:] for text, _ in found)
        return f"{sentence(marks.pop())[:-1]}: {texts}"
    return "   ".join(f"{text} ({mark})" if mark else text for text, mark in found)


def _result(i: HitInputs, after: HitState) -> HitState | None:
    """``after``: the state without the result. Its action is the second line."""
    result = i.result
    if result is None or i.now_ns - result.t_ns >= RESULT_S * S_NS:
        return None
    then = "" if after.kind is HitKind.READY else after.action
    name = f"#{result.number:04d}"
    if result.data is None:
        action = f"{name}: {MISSED_TEXT}."
        return HitState(HitKind.RESULT, MISSED_WORD, action, style.MISSED, "question", then)
    word = f"RESULT {name}"
    values = values_text(result.data)
    if values:
        # Issue #627: after a bounce, ball pictures that do not fit, or why there is no ball speed.
        values += "".join(f"   ({remark})" for remark in result.data.remarks)
        return HitState(HitKind.RESULT, word, values, style.RESULT, "flag", then)
    reason = result.data.error or "no value"
    what, colour, symbol = NO_RESULT_ACTION, style.FAIL, "cross"
    if result.failed_check is not None:
        check, reason = result.failed_check
        what = CHECK_ACTIONS.get(check, NO_RESULT_ACTION)
    elif result.data.path_reason == "no_calibration":
        what = CALIBRATE_ACTION
    elif reason == LIVE_OFF_TEXT:  # a good capture: no alarm
        what, colour, symbol = LIVE_OFF_ACTION, style.NEUTRAL, "flag"
    text = " ".join(reason.split()).rstrip(".")
    return HitState(HitKind.RESULT, word, f"NO RESULT: {text}.", colour, symbol, what)  # type: ignore[arg-type]


def _light_waits_text(i: HitInputs) -> str:
    """Who arms for the light: the user for the setup preview, the app for a calibration step."""
    users = getattr(i.light, "users", ())
    return LIGHT_WAITS_TEXT if not users or "preview" in users else STEP_WAITS_TEXT


def _light_waits(i: HitInputs) -> bool:
    """The next arm is only light for the setup: R gives no shot."""
    return _light_state(i) == "waiting"


def page_words(text: str, page: LightPage | None, short: bool = False) -> str:
    """A text of the core about the arm. The core names the setup preview: for a step page, which
    uses the same command, the text names the page and the way out. ``short``: only the way out."""
    if page is None:
        return text
    return text.replace(PREVIEW_REASON, page.way_out if short else page.reason)


def _reason(i: HitInputs) -> str:
    """``ArmState.reason``, short: the banner has little space."""
    return page_words(getattr(i.arm, "reason", ""), i.light_page, short=True)


def _light_state(i: HitInputs) -> str:
    """ "waiting" or "on": this arm is, or gets, only light for the setup. Else "off"."""
    return getattr(i.light, "state", "off")


def _before_blocked(i: HitInputs) -> bool:
    """``_not_ready`` has a step that is more important than a blocked trigger."""
    arm = i.arm
    return (
        arm is None
        or is_unconfirmed(arm)
        or (arm.state == "stopped" and arm.armed)
        or arm.state == "bench"
        or getattr(i.calibration, "session_cal_active", False)
        or _steps_first(i)
    )


def _blocked(i: HitInputs, after: HitState) -> HitState | None:
    """``after``: the state without the blocked trigger."""
    blocked = i.blocked
    if blocked is None or i.now_ns - blocked.t_ns >= BLOCKED_S * S_NS:
        return None
    if after.kind in (HitKind.READY, HitKind.ARMED_NOT_WATCHED) or _before_blocked(i):
        return None
    action = BLOCK_REASONS.get(blocked.reason, ("", ""))[1]
    if not action or not can_be_armed(i.arm):
        action = after.action  # without the arm, no ball opens the gate
    has_data = i.now_ns - blocked.t_ns < RADAR_DATA_S * S_NS
    if not has_data:
        action = f"{NO_RADAR_DATA_TEXT} {action}".rstrip()
    return HitState(
        HitKind.NOT_READY,
        NOT_READY_WORD,
        f"{blocked.heard}, but no shot recorded: {blocked.why}.",
        style.MISSED,
        "pause",
        action,
        "missed" if has_data else None,
        after.mark,
    )


def _fixture(i: HitInputs) -> tuple[str, str]:
    """The next action and the detail while the state "session calibration" is active. Nobody goes
    to the fixture while the strobe is armed, or while the app arms it for the pictures."""
    light = i.light
    waits = _light_state(i) != "off" and "session_calibration" in getattr(light, "users", ())
    if getattr(i.calibration, "frames_running", False) or (
        getattr(i.arm, "step", None) == "session_calibration" and can_be_armed(i.arm)
    ):
        return SESSION_LIGHT_TEXT, SESSION_LIGHT_DETAIL
    if waits:
        return SESSION_LIGHT_TEXT, SESSION_WAITS_DETAIL
    if getattr(i.calibration, "text", "").startswith(SOLVES):
        return SESSION_SOLVES_TEXT, FIXTURE_DETAIL
    return FIXTURE_ARMED_TEXT if can_be_armed(i.arm) else FIXTURE_TEXT, FIXTURE_DETAIL


def _not_calibrated(i: HitInputs) -> HitState | None:
    if can_be_armed(i.arm):
        return None
    missing, mark = missing_calibration(i.calibration, i.live_calibration)
    if not missing:
        return None
    if getattr(i.calibration, "session_cal_active", False):
        detail = _fixture(i)[0]
    elif i.not_sent or i.arm is None or not i.arm.can_arm:
        detail = _not_ready(i).action  # R does not arm now, or not before other steps
    elif _light_waits(i):
        detail = _light_waits_text(i)
    else:
        detail = NO_BALL_VALUES_ACTION if mark == MARK_NOMINAL else NO_CALIBRATION_ACTION
    waits = waits_for_camera(i.calibration)
    return HitState(
        HitKind.NOT_CALIBRATED,
        NOT_CALIBRATED_WORD,
        f"{missing} Connect the second camera." if waits else f"{missing} Calibrate first.",
        style.WARNING,
        "target",
        detail,
        None if waits else "calibration",
    )


def _not_ready(i: HitInputs) -> HitState:
    """The first missing condition: the arm state in doubt, the closed fault, a start failure
    that stops the shots, the calibration state, the reason why the app cannot arm, the arm, then
    the tee."""

    def state(action: str, detail: str = "", button: HitAction | None = None) -> HitState:
        missing, mark = missing_calibration(i.calibration, i.live_calibration)
        return HitState(
            HitKind.NOT_READY,
            NOT_READY_WORD,
            action,
            style.MISSED,
            "pause",
            detail,
            button,
            mark if can_be_armed(i.arm) or not missing else "",
        )

    arm = i.arm
    if arm is not None and arm.state == "stopped" and (arm.armed or is_unconfirmed(arm)):
        return state(STOP_SENT_TEXT, "Keep away from the emitters.")
    if arm is not None and is_unconfirmed(arm):
        return state(DOUBT_TEXT, DOUBT_DETAIL)
    if i.after_fault and not can_be_armed(arm):
        blocked = arm is not None and not arm.can_arm
        return state(
            i.after_fault, cannot_arm_action(_reason(i)) if blocked else sentence(i.not_sent)
        )
    stops = shot_stop_text(getattr(i.link_status, "failed", ()))
    if stops:
        # The strobe first: nobody goes to the unit while it is armed.
        stop = "Push Stop (Esc) first. " if can_be_armed(arm) else ""
        step, _, more = FAILED_ACTION.partition(". ")
        return state(f"{stop}{stops} {step}.", more)
    if arm is None:
        return state(NO_ARM_STATE_TEXT)
    if getattr(i.calibration, "session_cal_active", False):
        return state(*_fixture(i), "calibration")
    if arm.state == "bench":
        return state(BENCH_TEXT)
    if i.tee_problem:
        again = "" if f"{FAULT_HINT}." in i.tee_problem else f" {FAULT_HINT}."
        blocked = not can_be_armed(arm) and not arm.can_arm
        return state(
            f"{sentence(i.tee_problem)}{again}",
            cannot_arm_action(_reason(i)) if blocked else sentence(i.not_sent),
        )
    tee = tee_indicator(i.tee, can_be_armed(arm))
    if not can_be_armed(arm):
        if not arm.can_arm:
            return state(cannot_arm_action(_reason(i)))
        if tee.text in (FLASH_FAULT_TEXT, FRAMES_FAULT_TEXT):
            return state(_tee_fault_text(i.tee, tee.hint))
        if i.not_sent:
            return state(sentence(i.not_sent), "Push R to try again.")
        return state(_light_waits_text(i) if _light_waits(i) else ARM_TEXT)
    if seconds_left(arm.arm_end_ns, i.now_ns) == 0:
        return state(TIME_END_TEXT)
    if tee.text in (FLASH_FAULT_TEXT, FRAMES_FAULT_TEXT):
        return state(_tee_fault_text(i.tee, tee.hint))
    if _light_state(i) == "on":
        # Without the mark of the calibration: nobody hits now, and the space is small.
        return replace(state(LIGHT_ON_TEXT, LIGHT_ON_DETAIL), mark="")
    if _light_waits(i):
        return replace(state(LIGHT_COMES_TEXT, LIGHT_COMES_DETAIL), mark="")
    if _gate_unknown(i.tee):
        return state(GATE_UNKNOWN_TEXT)
    if tee.text == SEVERAL_TEXT:
        return state(f"{sentence(tee.hint)} Leave one ball.")
    if tee.text == DARK_TEXT:
        return state(sentence(tee.hint), "Look at the tee zone on the page Tee zones.", "tee_zones")
    if tee.text == PLACED_TEXT:
        return state("The ball is on the tee. Wait until the ball gate is open.")
    if tee.text == STILL_TEXT:
        return state(sentence(tee.hint) or "Keep the ball still.")
    return state(sentence(tee.hint) or "Put a ball on the tee.")


def _tee_fault_text(event: Any, hint: str) -> str:
    """The reason of the core ("Watch flash not seen. Push R to arm again.") and the action."""
    reason = sentence(getattr(event, "reason", "") or "")
    return reason if hint in reason else f"{reason} {hint}.".strip()


def _gate_unknown(tee: Any | None) -> bool:
    """The gate of the last event is possibly not the gate of the controller."""
    return tee is not None and tee.enabled and not getattr(tee, "gate_known", True)


def _steps_first(i: HitInputs) -> bool:
    """``_not_ready`` has steps that come before the calibration, the arm and the tee: the
    instruction of a closed fault, a start failure that stops the shots, or a problem of the tee
    watcher."""
    if i.tee_problem or (i.after_fault and not can_be_armed(i.arm)):
        return True
    return bool(shot_stop_text(getattr(i.link_status, "failed", ())))


def _armed_states(i: HitInputs) -> HitState | None:
    """The states 8 and 9: only with a confirmed normal arm that has time, and with a ball gate
    that the core knows."""
    arm = i.arm
    if (
        arm is None
        or not arm.armed
        or arm.state != "armed"
        or is_unconfirmed(arm)
        or seconds_left(arm.arm_end_ns, i.now_ns) == 0
        or getattr(i.calibration, "session_cal_active", False)
        or _gate_unknown(i.tee)
        or _light_state(i) != "off"  # the app closes the gate: no text about a shot is true
    ):
        return None
    _, mark = missing_calibration(i.calibration, i.live_calibration)
    if getattr(arm, "step", None) is not None:  # issue #614: never "a trigger starts a shot"
        text = CALIBRATION_ARM_TEXT
        return HitState(HitKind.NOT_READY, NOT_READY_WORD, text, style.MISSED, "pause", mark=mark)
    tee = tee_indicator(i.tee, True)
    if tee.text in (OFF_TEXT, NO_ZONE_TEXT):
        return HitState(
            HitKind.ARMED_NOT_WATCHED,
            OFF_TEXT,
            NOT_WATCHED_TEXT,
            style.NOT_WATCHED,
            "eye_off",
            button="tee_zones",
            mark=mark,
        )
    if tee.text == NO_IMAGE_TEXT and i.tee is not None and i.tee.gate == "open":
        # The gate is open, but the status is "stale" (issue #567): a hit is recorded, but the
        # app does not see the tee. Never "TEE READY" from an old status.
        return HitState(
            HitKind.ARMED_NOT_WATCHED,
            NO_IMAGE_TEXT,
            STALE_OPEN_TEXT,
            style.NOT_WATCHED,
            "eye_off",
            mark=mark,
        )
    if tee.text == GATE_OPEN_TEXT:
        return HitState(HitKind.READY, GATE_OPEN_TEXT, HIT_TEXT, style.PASS, "check", mark=mark)
    return None


def hit_state(i: HitInputs) -> HitState:
    """The hit state for the last events (the table at the top of the module)."""
    arm = i.arm
    if i.fault is not None or (arm is not None and arm.state == "fault"):
        text = sentence(i.fault or getattr(arm, "text", ""))
        if i.fault_power_off:
            return HitState(HitKind.FAULT, FAULT_WORD, POWER_OFF_TEXT, style.FAIL, "alert", text)
        return HitState(HitKind.FAULT, FAULT_WORD, text, style.FAIL, "alert")
    state = _not_connected(i) or _shot(i)
    if state is not None:
        return state
    after = None if _steps_first(i) else _armed_states(i) or _not_calibrated(i)
    after = after or _not_ready(i)
    if i.tee_problem:  # not hidden by the result of the shot before: the strobe is stopped
        return after
    return _result(i, after) or _blocked(i, after) or after
