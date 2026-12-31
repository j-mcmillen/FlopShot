"""The setup light: the watch flashes as light for the setup, without a tee zone (issue #557;
capture-app-design.md section 7.3, docs/safety.md section 2.3). Qt-free.

The setup preview (the editor of the tee zones) and the camera calibration (its focus step and the
pictures of the board) need light. Behind the 850 nm filters, only the watch flashes give it.
``SetWatchLight`` asks for them. SAFETY, the rules:

- **A request never arms.** ``SetWatchLight`` sends nothing. The user arms with ``Ready``, or a
  calibration step arms with ``ArmForCalibration`` ("The arm of a step" below). That arm job sends
  the present watch settings with the ball gate on (``TeeManager.arm_prep_fn``). If the controller
  does not have all of them, the arm command does not go. A request in an arm that has watch flashes
  already (the tee watcher operates) only holds the ball gate closed. In each other arm the request
  is refused: the controller changes the watch settings only in IDLE. The text of the refusal tells
  that a trigger can start a shot now.
- **No shot.** While a request exists, the app sends no request to open the ball gate
  (``Core.tee_may_open``) and permits no bench arm (a bench arm has no gate).
- **A request is for one arm.** Each ``stop`` of the app, the end of the arm, a lost link, a restart
  of the controller and the session end also end the request. A new arm has the light only after a
  new request.
- **A request has a user in the core** (``LightUser``): the open setup preview, the camera
  calibration (its focus step, its pictures or their pause), or the session calibration (from its
  state until its calibration frames end; only ``ArmForCalibration`` asks for it). When that one
  ends, its request ends (``_holds``).
- **The light ends with the last request:** the firmware cannot stop the watch flashes in an arm,
  thus the app sends ``stop``. Not in an arm of the tee watcher: that one goes on as before. When
  the setup preview lets the light go and stays open, the app always sends ``stop`` (no arm while
  the preview is open, except the arm for its own light), also if the calibration has a request.
- **Who asked one time, blocks the arm** (``arm_reason``). The person at the unit believes that a
  trigger starts no shot. Thus a user that asked, with success or with a refusal, blocks each arm
  and each extension while it is active and has no request. The block ends when that user asks
  again with success, or when it ends; not when it lets the light go. An arm that shows in this
  time gets a ``stop``. The exception is the arm that ran, with the link ready, when the user got
  its refusal or let the light go (``_arm_told``): the app does not extend it and does not open its
  gate.
- **No arm without a ball gate in a calibration** (issue #605, ``_no_gate_reason``). While the focus
  step or the pictures of the board hold the ball gate (``BoardCaptureManager.holds_gate``: also a
  pause, the calculation and the result, until the user ends it), and while the state "session
  calibration" is active (issue #614), a person is possibly at the unit. The rule does not need a
  request for the light. An arm that would have no gate (no tee zone, the tee watcher off, or the
  controller did not take its settings) is refused. An arm without a gate that is on gets a
  ``stop``, also one from before the step. An arm of the tee watcher and an arm for the light have
  the gate: they operate as before. The rule is not for a bench arm.
- **"On" only with a closed gate:** a request can come while the gate is open or an opening is on
  its way. Until the gate is known to be closed, the state is "waiting". If the ``state`` record of
  an arm for the light shows no closed gate, the controller does not have the settings: ``stop`` at
  once (``_gate_missing``), and after ``DARK_S`` without a record of the gate.
- **Nobody sees the light:** no picture with light of any camera for ``DARK_S`` ends the light with
  a ``stop``. This replaces the health check of the tee watcher, which needs a tee zone. One camera
  without light: the text tells it.
- **An error in ``poll``** ends the requests with one ``stop`` and one message.

**The arm of a step** (issue #614, ``arm_for_step``; decision of the owner of 30 December 2026).
``ArmForCalibration`` asks for the light of a calibration step and arms, in one action. It is the
third way to arm the strobe (``Ready``, the bench arm, and this one). It makes no arm of its own: it
takes the request, then it calls ``ArmManager.ready``. Thus each rule above and each check of
``Ready`` apply, and the arm always has the closed ball gate, or there is no arm. In addition:

- Only for a step that is active in the core now (``_holds``). Nothing keeps the command for later.
- It is refused when ``Ready`` is refused, except for the block of this step without a request. It
  is also refused when the step cannot use the light (camera modes, firmware), and directly after
  the user's Stop (``ArmManager.step_reason``).
- An arm that is on and has no watch flashes gets a ``stop`` first, also a bench arm. It never goes
  on. An arm that has them only gets the closed gate, and the app sends no arm command.
- A second command while the light is there or on its way sends nothing: no extension. Only
  ``Ready`` extends an arm that a step started (``step_arm``), the user activity does not.
- ``ArmAndStartBoardCapture`` (issue #638) uses the same function for the pictures of the board.
  ``BoardCaptureManager`` waits for ``confirmed`` and starts them.
- If the arm job ends without an arm, the request ends too, with the reason (``_not_armed``).
- A pause of the pictures, an error of the focus measurement and a refused start of the pictures or
  of the session calibration end an arm that a step started (``end_step``). A new light needs a new
  command. The end of the step sends ``stop`` also when the setup preview has a request: that one
  then waits for its own ``Ready`` (``_end_step_arm``).
- A refusal for a reason that the user cannot change in the session does not block ``Ready``
  (``_no_way``): only the rule "no arm without a ball gate" stays.

``WatchLight`` lives in the core thread. Other threads read ``requested``, ``has``, ``arm_reason``
and ``latest`` (they only read references).
"""

from __future__ import annotations

import logging
from collections import deque
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

import numpy as np

from flopshot.cameras.interface import CAMERA_IDS, CameraId, Frame
from flopshot.core import outputs as out
from flopshot.core.frame_pictures import mean_level
from flopshot.core.tee_fw import OLD_FIRMWARE as NO_GATE_FIRMWARE
from flopshot.core.tee_light import WATCH_LIGHT_MIN

if TYPE_CHECKING:
    from flopshot.core.core import Core

log = logging.getLogger(__name__)

S_NS = 1_000_000_000
#: No picture of a camera with light for this time ends the light: the 2 s after the start and the
#: 2 s of the health check of the tee watcher (``HEALTH_GRACE_S``, ``HEALTH_DARK_S``).
DARK_S = 4.0
#: No picture with light of one camera for this time: the text of the event names the camera.
CAMERA_DARK_S = 2.0
#: ``latest`` gives no picture that is older than this.
PICTURE_MAX_AGE_S = 1.0
#: Trigger mode: two frames of a camera are neighbours if they are at most this far apart.
NEIGHBOUR_NS = 80_000_000

USERS: tuple[out.LightUser, ...] = ("preview", "calibration", "session_calibration")
#: Those that ``ArmForCalibration`` can have. ``SetWatchLight`` is for the first two of ``USERS``.
STEPS: tuple[out.LightUser, ...] = ("calibration", "session_calibration")
_NAMES: dict[out.LightUser, str] = {
    "preview": "the setup preview",
    "calibration": "the camera calibration",
    "session_calibration": "the session calibration",
}

_NOT_THERE: dict[out.LightUser, str] = {
    "preview": "The setup preview is not open.",
    "calibration": "The focus step and the pictures of the board are not active.",
    "session_calibration": "The session calibration did not start, or it has its pictures.",
}

#: The end of a request.
ENDED = "The light of the watch flashes ended: {why}"
WAIT_TEXT = "The strobe is not armed. Push Ready (R) for the light of the watch flashes."
STEP_TEXT = "The app arms the strobe for the calibration. Wait for the light of the watch flashes."
STEP_OLD_ARM = (
    "The app stops the arm of before, then it arms the strobe for the calibration. A trigger can "
    "still start a shot: wait for the light of the watch flashes."
)
ARMED_TEXT = "The strobe is armed. The app waits for the watch flashes."
ON_TEXT = "The watch flashes give light for the setup. The ball gate stays closed: no shot."
GATE_TEXT = (
    "The ball gate is possibly open: a trigger can still start a shot. The app closes the gate."
)
GATE_WAIT = (
    "The strobe is armed. The app waits until the controller tells that the ball gate is closed. "
    "Until then, a trigger can still start a shot."
)
#: The controller armed without the closed ball gate, although the arm job set it.
NO_GATE_RECORD = "The controller armed the strobe without the closed ball gate."
NO_GATE_WORD = "The controller did not tell that the ball gate is closed."
TRIGGER_UNTIL_STOP = "A trigger can start a shot until the controller confirms the stop."
GATE_WAIT_OFF = "Wait until the strobe is off."
GATE_ACTION = "Then ask for the light again."
STOP_WAITS = (
    "The controller did not confirm the last stop: the strobe possibly still flashes. Wait for it, "
    "then push Ready (R) for the light of the watch flashes."
)
OTHER_ARM = (
    "This arm has no watch flashes, and a trigger can start a shot now. Push Stop, ask for the "
    "light again, then push Ready (R)."
)
ARM_ON_ITS_WAY = "An arm command is on its way. Ask again."
#: After the reason of each other refusal while the strobe is armed.
TRIGGER_NOW = "The strobe is possibly armed, and a trigger can start a shot now. Push Stop."
CAMERA_DARK = "No light in the pictures of camera {cameras}: examine the exposure and the lens."
#: After the reason of the end, while the strobe is possibly armed.
POSSIBLY_ON = (
    "The strobe possibly still flashes until the controller confirms the stop or the arm time ends."
)
ARM_GOES_ON = (
    "The arm of the tee watcher goes on: the watch flashes continue, and after the setup the ball "
    "gate can open again for a ball on the tee."
)
OLD_FIRMWARE = "The watch flashes need the controller firmware 0.5.0 or later."
MIXED_MODES = "The watch flashes need the two cameras in one mode (all trigger or all stream)."
NO_LIGHT = (
    "The pictures show no light from the watch flashes. Check the cameras, their exposure and the "
    "strobe"
)
BLOCKED = (
    "{name} asked for the light of the watch flashes and does not have it now. Without it, a "
    "trigger can start a shot while a person is at the unit. Ask for the light there again, or "
    "{close}. Then push Ready (R)."
)
_CLOSE: dict[out.LightUser, str] = {
    "preview": "close the setup preview",
    "calibration": "end the focus step and the pictures of the board",
    "session_calibration": "leave the session calibration state",
}
#: ``ArmForCalibration``: the start and the end of the text of each refusal.
STEP_REFUSED = "The app does not arm the strobe for {name}: {reason} {again}"
AGAIN = "Then push the button of the calibration step again."
#: In place of it for a reason that the user cannot change in this session. R then operates as
#: before the command: nothing waits for this light (``_asked``).
NO_WAY = "This button cannot operate in this session. To go on without it, {close}."
OLD_STOP_LOST = (
    "The controller did not confirm the stop of the arm of before: a trigger can possibly start a "
    "shot. Push Stop. Wait until the strobe is off."
)
#: An arm command for no step (for example R) is on its way: that arm possibly stays on.
OTHER_ARM_COMES = "Another arm command is on its way. Push Stop. Wait until the strobe is off."
#: The arm on its way has its ``stop`` already.
OLD_ARM_COMES = "An arm command is on its way, and its stop too. Wait until the strobe is off."
STEP_BENCH = "A bench arm has no ball gate. The app stops it. Wait until the strobe is off."
STEP_STREAM = (
    "This step needs the two cameras in the stream mode. Start the app without "
    "'--camera-mode trigger' (the stream mode is the default)."
)
#: What to do for each reason that does not tell it itself. The key is the start of the reason.
STEP_ACTIONS: tuple[tuple[str, str], ...] = (
    ("No session", "Start a session."),
    ("The session ends.", "Start a session."),
    ("No controller link", "End the session. Start it with a controller."),
    ("The controller port is released", "Wait for the end of the firmware update."),
    ("The controller is not connected", "Examine the USB cable and the power supply."),
    ("The setup preview is open", "Close the setup preview."),
    ("The free disk space", "Make free space on the disk."),
    ("The watch flashes need the controller", "Write the newer firmware to the controller."),
    ("The watch flashes need the two", "Start a session with the two cameras in one mode."),
    ("The focus step and the pictures", "Start the step."),
    ("The session calibration did not", "Start the session calibration."),
)
#: Issue #605. ``why``: why the arm has no ball gate. The action comes first and is short: the
#: banner of a small window shows only the start of the text.
NO_GATE = (
    "End the camera calibration or set a tee zone. Then push R. The tee watcher must be on. ({why} "
    "Without the ball gate, a trigger could start a shot while a person is at the unit)."
)
#: The same for firmware that has no ball gate: a tee zone does not help.
NO_GATE_OLD = (
    "End the camera calibration. Then push R. ({why} Without the ball gate, a trigger could start "
    "a shot while a person is at the unit)."
)
#: The arm of now, which the app did not start: it possibly has the gate.
NO_GATE_UNKNOWN = (
    "The app does not know if this arm has the ball gate. The app stops it. Then push R."
)
NO_GATE_SETTINGS = "The controller does not have the settings of the ball gate."
NO_GATE_STOP = (
    "The app stops the strobe: the camera calibration is active, and this arm has no ball gate."
)
NO_GATE_STOP_UNKNOWN = (
    "The app stops the strobe: the camera calibration is active, and the app does not know if this "
    "arm has the ball gate."
)
#: The words of the texts above for the state "session calibration" (issue #614).
_SESSION_WORDS = (
    ("End the camera calibration", "Leave the session calibration state"),
    ("the camera calibration is active", "the session calibration state is active"),
    ("in the camera calibration", "in the session calibration state"),
)
NOT_KNOWN = (
    "The app cannot examine who uses the light of the watch flashes. End the session and start a "
    "new one."
)
GATE_HELD = "The setup uses the light of the watch flashes: a person is possibly at the unit."


class LightFinder:
    """Trigger mode: which frames have the light of a watch flash. Only the detector thread.

    Every second watch frame has a flash. Thus the light is only a frame in the pattern dark,
    light, dark, light, dark of five frames that follow each other, with ``WATCH_LIGHT_MIN`` or more
    at each step. One change of the brightness, or one bright frame, is not light. The ripple of a
    lamp at 100 Hz or 120 Hz gives its maximum each 3 or 4 frames at 19 frames each second, not each
    2. The index of the frame in the watch run is not used: without a shot record the core does not
    know the camera delay in whole periods, thus it does not know which index has the flash."""

    def __init__(self) -> None:
        self._last: dict[CameraId, deque[tuple[Frame, float]]] = {}

    def add(self, frame: Frame) -> Frame | None:
        """The next frame of a camera. The frame with light that it shows (the one before it), or
        None."""
        level = mean_level(frame.payload)
        if level is None:
            return None
        last = self._last.setdefault(frame.camera, deque(maxlen=5))
        if last and frame.t_ns - last[-1][0].t_ns > NEIGHBOUR_NS:
            last.clear()
        last.append((frame, level))
        if len(last) < 5:
            return None
        levels = [v for _, v in last]
        steps = levels[1] - max(levels[0], levels[2]), levels[3] - max(levels[2], levels[4])
        return last[3][0] if min(steps) >= WATCH_LIGHT_MIN else None


class WatchLight:
    """The requests for the setup light (module text)."""

    def __init__(self, core: Core) -> None:
        self.core = core
        self._users: frozenset[out.LightUser] = frozenset()
        #: These asked for the light, with success or not, and did not end since (``arm_reason``).
        self._asked: frozenset[out.LightUser] = frozenset()
        #: The arm session that goes on although a user of ``_asked`` has no request.
        self._arm_told: int | None = None
        self._stop_no = 0  # ``ArmManager.stop_no`` at the request
        self._arm_no: int | None = None  # the arm session that has the light
        self._on = False
        #: For each camera: the last picture with light, or the start of the light.
        self._seen_ns: dict[CameraId, int] = {}
        self._frames: dict[CameraId, Frame] = {}
        self._sequence = 0
        self._event: tuple[Any, ...] = ("off", (), "", False)
        #: The arm session at the end of the light, while the strobe is possibly still armed, and
        #: the text of the event for after it.
        self._left: int | None = None
        self._end_text = ""
        self._error_told = False
        #: The step whose ``ArmForCalibration`` started this arm (or its arm job).
        self._step: out.LightUser | None = None
        #: For each user that let the light go while another one kept it: the reason.
        self._let_go_texts: dict[out.LightUser, str] = {}
        self._shown_step: out.LightUser | None = None  # ``step`` in the last ``ArmState``
        self._armed_ns = 0  # the arm with the light began, for the core
        self._no_gate = ""  # the last result of ``_no_gate_reason``

    # ------------------------------------------------------------------ state (any thread)

    @property
    def requested(self) -> bool:
        return bool(self._users)

    def has(self, user: out.LightUser) -> bool:
        return user in self._users

    @property
    def step(self) -> out.LightUser | None:
        """The calibration step that started the arm of now (issue #614), for ``ArmState``: the
        texts for it tell that a trigger starts no shot. Thus None before the core knows that this
        arm has the settings of the light, and before a record of the controller showed the closed
        ball gate."""
        known = self._arm_no is not None and self.core.tee.gate_known_closed
        return self._step if known else None

    @property
    def step_arm(self) -> bool:
        """A calibration step started the arm of now. Not while the arm of before is still on."""
        arm = self.core.arm
        return self._step is not None and (not arm.armed or arm.arm_no != arm.arm_before)

    def confirmed(self, user: out.LightUser) -> bool:
        """This user has the light now: the flashes run, and the ball gate is known to be closed."""
        return self.has(user) and self._on and self._gate_closed()

    def latest(self, camera: CameraId) -> Frame | None:
        """The newest picture with light while the light is on, or None: also if it is older than
        ``PICTURE_MAX_AGE_S``."""
        frame = self._frames.get(camera)
        if frame is None or self.core.now_ns() - frame.t_ns > round(PICTURE_MAX_AGE_S * S_NS):
            return None
        return frame

    def arm_reason(self, bench: bool = False, step: str = "") -> str:
        """Why nothing must arm or extend now (empty: no reason from here): a user of the light
        asked for it, is still there and has no request (an arm without the light can have no ball
        gate), or ``_no_gate_reason``. ``bench``: for a bench arm, without the second one.
        ``step``: before the request of this step, which ends its own block and gives the gate."""
        if step:
            return self._asked_reason(step)
        return self._asked_reason() or ("" if bench else self._no_gate_reason())

    def _asked_reason(self, but: str = "") -> str:
        for user in USERS:
            if user in self._asked and user not in self._users and user != but:
                try:
                    held = self._holds(user)
                except Exception:
                    return NOT_KNOWN  # a doubt: no arm
                if held:
                    name = _NAMES[user]
                    return BLOCKED.format(name=name[0].upper() + name[1:], close=_CLOSE[user])
        return ""

    @property
    def needs_gate(self) -> bool:
        """A calibration holds the ball gate: the camera calibration (issue #605), or the state
        "session calibration" (issue #614, also from before a restart of the app). A person is
        possibly at the unit."""
        return self.core.board.holds_gate or self.core.calibration.session_cal_active

    def _of_session(self, text: str) -> str:
        """The text for the session calibration, if only that one holds the gate."""
        if self.core.board.holds_gate:
            return text
        for camera, session in _SESSION_WORDS:
            text = text.replace(camera, session)
        return text

    def _no_gate_reason(self) -> str:
        """A calibration holds the ball gate, and the arm of now, or the next one, has no gate."""
        try:
            if not self.needs_gate or self.core.tee.arm_has_gate:
                return ""
            why = self.core.tee.session_reason()
            return NO_GATE_UNKNOWN if not why and self._unknown_arm() else self.no_gate_text(why)
        except Exception:
            return NOT_KNOWN  # a doubt: no arm

    def _unknown_arm(self) -> bool:
        """The arm of now is not from an arm job of the app: its settings are not known."""
        arm = self.core.arm
        return arm.armed and not arm.stop_pending and self.core.tee.arm_prep is None

    def no_gate_text(self, why: str) -> str:
        text, why = NO_GATE, why or NO_GATE_SETTINGS
        if self.core.hello is not None and not self.core.tee.proto3:
            text, why = NO_GATE_OLD, NO_GATE_FIRMWARE
        return self._of_session(text.format(why=why if why.endswith(".") else f"{why}."))

    def _holds(self, user: out.LightUser) -> bool:
        """This user of the light is still there, with a person possibly at the unit."""
        if user == "preview":
            return self.core.preview_open
        if user == "session_calibration":
            return self.core.calibration.light_step
        return self.core.board.in_use

    # ------------------------------------------------------------------ commands

    def request(self, user: out.LightUser, on: bool) -> None:
        """``SetWatchLight``."""
        if user not in USERS or user == "session_calibration":
            self.core.warn("light", f"SetWatchLight: {user!r} is not known")
            return
        arm = self.core.arm
        if not on:
            if user in self._users:
                self._tell_arm()
                self._let_go(user, f"{_NAMES[user]} does not need it.")
            else:
                self._tell(force=True)
            arm.publish()
            return
        if user in self._users:
            self._tell(force=True)
            return
        reason = self._refusal(user)
        if reason:
            if self._holds(user):
                self._asked |= {user}
                self._tell_arm()
            if reason != OTHER_ARM and arm.armed and not self._gate_closed():
                reason = f"{reason} {TRIGGER_NOW}"
            self.core.warn("light", f"No light for {_NAMES[user]}: {reason}")
            self._tell(reason, refused=user)
            arm.publish()
            return
        self._take(user)
        arm.publish()
        self.poll()
        self._tell(force=True)

    def _take(self, user: out.LightUser) -> None:
        """The request of this user exists from now on: no opening of the ball gate."""
        arm = self.core.arm
        if not self._users:
            self._stop_no = arm.stop_no
            self._arm_no = arm.arm_no if arm.armed and not arm.stop_pending else None
            self._seen_ns = dict.fromkeys(CAMERA_IDS, self.core.now_ns())
            self._error_told = False
        self._users |= {user}
        self._asked |= {user}
        self._let_go_texts.pop(user, None)
        tee = self.core.tee
        if tee.gate == "open" or arm.gate_open_out:
            tee.close_gate("light for the setup")
        if user == "preview":
            self.core.preview_modes()

    # ------------------------------------------------------------------ the arm of a step

    def arm_for_step(self, step: out.LightUser) -> str:
        """``ArmForCalibration``: the light for this step and the arm for it (module text). Returns
        the text of the refusal (empty: the light is there or on its way)."""
        core, arm, tee = self.core, self.core.arm, self.core.tee
        if step not in STEPS:
            text = f"ArmForCalibration: {step!r} is not known"
            core.warn("light", text)
            return text
        if not self._holds(step):
            return self._refuse_step(step, _NOT_THERE[step])
        here = (arm.armed or arm.arm_jobs_out) and not arm.stop_pending
        if here and step in self._users:
            self._tell(force=True)  # the light is there or on its way: no second arm command
            return ""
        bench = arm.controller == "bench"
        lit = arm.armed and not arm.stop_pending and tee.has_watch_flashes
        if arm.armed and not arm.stop_pending and not lit:
            arm.stop("the arm of before has no light for the calibration")
        reason = self._step_refusal(step, bench, lit)
        if reason:
            return self._refuse_step(step, reason)
        self._take(step)
        if lit:
            if self._step is not None:
                self._step = step
            self._tell(ARMED_TEXT if self._gate_closed() else GATE_TEXT)
        else:
            core.info("light", f"The user starts {_NAMES[step]}: the app arms the strobe for it.")
            self._step = step
            arm.ready()
        arm.publish()
        self.poll()
        self._tell(force=True)
        return ""

    def _step_refusal(self, step: out.LightUser, bench: bool, lit: bool) -> str:
        """Why this step cannot have its arm (empty: it can). ``bench``: a bench arm is on.
        ``lit``: an arm with watch flashes is on."""
        core, arm = self.core, self.core.arm
        if bench:
            return STEP_BENCH
        reason = arm.block_reason(step=step) or arm.step_reason() or self._refusal(step)
        if reason == ARM_ON_ITS_WAY:
            # With an arm that has the light, it is only an extension (a key of the user).
            # The arm of a step that ended has its ``stop`` already. Another one possibly stays on.
            reason = "" if lit else OLD_ARM_COMES if arm.stop_pending else OTHER_ARM_COMES
        if reason:
            return reason
        # The focus step operates in the trigger mode too: it uses the pictures of the watch frames.
        focus = step == "calibration" and core.board.focus
        modes = core.session_camera_modes
        if not focus and any(modes.get(c) != "stream" for c in CAMERA_IDS):
            return STEP_STREAM
        if step == "session_calibration" and not arm.has_calibration_frames:
            return arm.calibration_reason()
        return ""

    def _no_way(self, step: out.LightUser, reason: str) -> bool:
        """The user cannot change this reason in the session: a new push does not help."""
        if step == "session_calibration" and not self.core.arm.has_calibration_frames:
            return reason == self.core.arm.calibration_reason()
        return reason in (STEP_STREAM, MIXED_MODES, OLD_FIRMWARE)

    def _refuse_step(self, step: out.LightUser, reason: str) -> str:
        arm = self.core.arm
        no_way = self._no_way(step, reason)
        if self._holds(step) and step not in self._users and not no_way:
            self._asked |= {step}
            self._tell_arm()
            if not self.core.tee.has_watch_flashes:
                self._arm_told = None  # possibly without a ball gate: it does not go on
        text = self._step_text(step, reason, no_way)
        self.core.warn("light", text)
        self._tell(text, refused=step)
        arm.publish()
        return text

    def _step_text(self, step: out.LightUser, reason: str, no_way: bool = False) -> str:
        for start, action in STEP_ACTIONS:
            if reason.startswith(start):
                reason = f"{reason} {action}"
                break
        again = NO_WAY.format(close=_CLOSE[step]) if no_way else AGAIN
        return STEP_REFUSED.format(name=_NAMES[step], reason=reason, again=again)

    def _not_armed(self, step: out.LightUser) -> None:
        """The arm job of the step ended without an arm: the request ends, thus nothing arms for it
        later."""
        reason = self.core.arm.not_armed or "The controller did not arm."
        self.end(reason, self._step_text(step, reason))

    def _old_arm_stays(self, step: out.LightUser) -> None:
        """The arm job of the step ended without an arm, and the arm of before is still on: the
        controller did not confirm its ``stop``."""
        self.end(OLD_STOP_LOST, self._step_text(step, OLD_STOP_LOST))

    def end_step(self, step: out.LightUser, why: str) -> None:
        """The step cannot use its light now: the end of the arm that ``ArmForCalibration`` started
        for it. Each other arm goes on as before."""
        if self._step == step and step in self._users:
            self._let_go(step, why)
            self.core.arm.publish()

    def _tell_arm(self) -> None:
        """The arm that runs now goes on without a request, and the user knows it. With a lost link
        the arm of now is not known: it gets a ``stop``."""
        arm = self.core.arm
        known = self.core.link_ready and arm.armed and not arm.stop_pending
        self._arm_told = arm.arm_no if known else None

    def _gate_closed(self) -> bool:
        """The ball gate is known to be closed, and no opening is on its way."""
        arm, tee = self.core.arm, self.core.tee
        return tee.gate_known_closed and not (arm.gate_open_out or arm.gate_close_out)

    def _refusal(self, user: out.LightUser) -> str:
        core, arm, tee = self.core, self.core.arm, self.core.tee
        if not self._holds(user):
            return _NOT_THERE[user]
        if core.ending:
            return "The session ends."
        if not core.link_ready or core.hello is None:
            return "The controller is not connected."
        if not tee.proto3:
            return OLD_FIRMWARE
        if len({core.session_camera_modes.get(c) for c in CAMERA_IDS}) > 1:
            return MIXED_MODES
        if self._users:
            return ""  # the same light
        if arm.arm_jobs_out:
            return ARM_ON_ITS_WAY
        if arm.armed and not arm.stop_pending and not tee.has_watch_flashes:
            return OTHER_ARM
        return ""

    def _let_go(self, user: out.LightUser, why: str) -> None:
        if self._users == {user}:
            self.end(why)
            return
        self._users -= {user}
        self._let_go_texts[user] = ENDED.format(why=why)
        if self._step == user:
            self._step = next((u for u in STEPS if u in self._users), None)
            if self._step is None:
                self._end_step_arm()
        if user == "preview":
            arm = self.core.arm
            if self.core.preview_open and (arm.armed or arm.arm_jobs_out) and not arm.stop_pending:
                # No arm while the preview is open, except the arm for its own light. The other
                # request ends with this stop (``poll``).
                arm.stop("setup preview")
            self.core.preview_modes()
        self._tell(force=True)

    def _end_step_arm(self) -> None:
        """The step that started this arm ended, and the setup preview has a request. The user did
        not arm for the preview: ``stop``. The request of the preview waits for its own R."""
        arm = self.core.arm
        if (arm.armed or arm.arm_jobs_out) and not arm.stop_pending:
            arm.stop("the calibration step ended")
        self._stop_no = arm.stop_no
        self._on, self._arm_no, self._frames = False, None, {}

    def end(self, why: str, text: str = "") -> None:
        """All requests end. ``stop`` if this arm is only for the light, or on its way. The users
        that are still active block the arm from now on (``arm_reason``). ``text``: of the event, in
        place of the usual one."""
        if not self._users:
            return
        users = self._forget()
        core, arm = self.core, self.core.arm
        if not core.ending:
            # ``light_left``: the tee watcher forgets the arm when the link is lost.
            only_light = (
                core.tee.light_arm_or_job
                or core.tee.light_left
                or (core.preview_open and arm.armed)
            )
            if only_light and not arm.stop_pending:
                arm.stop("the light for the setup ended")
            self._stop_unasked()
            if "preview" in users:
                core.preview_modes()
            arm.publish()
        text = text or ENDED.format(why=why)
        core.info("light", text)
        self._tell_end(text)

    def _forget(self) -> frozenset[out.LightUser]:
        users, self._users = self._users, frozenset()
        self._on, self._arm_no, self._frames, self._step = False, None, {}, None
        return users

    def _tell_end(self, text: str) -> None:
        """The event of the end. While the strobe is possibly armed, the text and ``possibly_on``
        tell it; ``_check_left`` gives the event after that."""
        arm = self.core.arm
        self._end_text = text
        self._left = None
        if arm.armed or arm.arm_jobs_out or arm.stop_pending:
            self._left = arm.arm_no
            goes_on = arm.armed and not arm.stop_pending and self.core.link_ready
            text = f"{text} {ARM_GOES_ON if goes_on and self.core.tee.active else POSSIBLY_ON}"
        self._tell(text)

    def _check_left(self) -> None:
        """After the end of the light: its arm ended."""
        arm = self.core.arm
        if self._left is None or arm.stop_pending:
            return
        if arm.arm_no != self._left or not (arm.armed or arm.arm_jobs_out):
            self._left = None
            if not self._users:
                self._tell(self._end_text)

    # ------------------------------------------------------------------ the core thread

    def poll(self) -> None:
        """After each input of the core and at each tick. Never raises."""
        had = bool(self._users)
        try:
            self._poll()
            if self.step != self._shown_step:
                self._shown_step = self.step
                self.core.arm.publish()  # ``ArmState.step``
        except Exception as exc:
            self._failed(exc, had)

    def _failed(self, exc: Exception, had: bool) -> None:
        """An error in ``_poll``: the rules of this module do not operate, thus no light and no arm
        without a gate. One ``stop`` and one message, not one for each input."""
        self._forget()
        arm = self.core.arm
        try:
            asked = self._asked or self.arm_reason(arm.controller == "bench")
            if not arm.stop_pending and (had or (asked and arm.armed)):
                arm.stop("an error in the setup light")
            if not self._error_told:
                self._error_told = True
                log.error("the setup light", exc_info=exc)
                text = f"an error in the app ({type(exc).__name__}: {exc})."
                self.core.error("light", ENDED.format(why=text))
                self._tell_end(ENDED.format(why=text))
                self.core.preview_modes()
        except Exception:
            log.exception("the end of the setup light after an error")

    def _stop_unasked(self) -> None:
        """An arm that nobody asked for after the end of the light: with the settings of the light,
        or possibly without a ball gate while a user of the light is active without a request. Also
        an arm without a ball gate in a calibration (``_no_gate_reason``)."""
        arm = self.core.arm
        if self.core.ending or not arm.armed or arm.arm_jobs_out or arm.stop_pending:
            return
        if self.core.tee.light_left or (arm.arm_no != self._arm_told and self._asked_reason()):
            arm.stop("no request for the light of the watch flashes")
        elif arm.controller != "bench" and (reason := self._no_gate_reason()):
            if reason == NO_GATE_UNKNOWN:
                text = f"{NO_GATE_STOP_UNKNOWN} Then push R."
            else:
                stop = NO_GATE_STOP_UNKNOWN if self._unknown_arm() else NO_GATE_STOP
                text = f"{stop} {reason}"
            self.core.warn("light", self._of_session(text))
            arm.stop(self._of_session("no ball gate in the camera calibration"))

    def _poll(self) -> None:
        core, arm, tee = self.core, self.core.arm, self.core.tee
        for user in USERS:
            if user in self._users and not self._holds(user):
                self._let_go(user, f"{_NAMES[user]} ended.")
        asked = frozenset(u for u in self._asked if self._holds(u))
        ended, self._asked = asked != self._asked, asked
        self._check_left()
        reason = self._no_gate_reason()
        if ended or reason != self._no_gate:
            # Ready is possible now, or not any more, or for another reason (``arm_reason``).
            self._no_gate = reason
            arm.publish()
        if not self._users:
            self._stop_unasked()
            return
        if core.ending:
            self.end("the session ends.")
        elif not core.link_ready:
            # The ``stop`` goes when the link is ready again: until then, or until the end of the
            # arm time, the watch flashes go on.
            self.end("the link to the controller is lost.")
        elif arm.stop_no != self._stop_no:
            self.end(f"the app sent 'stop' ({arm.stop_why}).")
        elif self._arm_no is not None and arm.arm_no != self._arm_no:
            self.end("the arm ended.")
        elif arm.armed and not (arm.arm_jobs_out or arm.stop_pending) and not tee.has_watch_flashes:
            if self._step is not None and self._arm_no is None and arm.arm_no == arm.arm_before:
                self._old_arm_stays(self._step)
            else:
                self.end("another arm is on.")
        elif self._gate_missing():
            self._no_gate_in_arm(NO_GATE_RECORD)
        else:
            self._watch()

    def _gate_missing(self) -> bool:
        """The controller armed, and its ``state`` record shows no closed ball gate, although this
        arm must have it. Also before the answer to the arm command. Not for a record of the arm of
        before, whose ``stop`` waits."""
        arm, tee = self.core.arm, self.core.tee
        if arm.controller != "armed" or arm.stop_pending or arm.arm_no == arm.arm_before:
            return False
        return tee.gate_missing or (tee.light_arm_or_job and tee.gate == "open")

    def _no_gate_in_arm(self, why: str) -> None:
        """SAFETY: one ``stop`` at once. A trigger can start a shot in this arm."""
        self.core.error("light", f"{why} The app stops the strobe. {TRIGGER_UNTIL_STOP}")
        self.core.arm.stop("no closed ball gate in the arm for the light")
        self.end(why, f"{why} {GATE_WAIT_OFF} {GATE_ACTION if self._step is None else AGAIN}")

    def _watch(self) -> None:
        core, arm = self.core, self.core.arm
        now = core.now_ns()
        step = self._step
        if not arm.armed or arm.arm_jobs_out or arm.stop_pending:
            if step is not None and self._arm_no is None:
                old = arm.armed and arm.arm_no == arm.arm_before
                if old and not arm.arm_jobs_out:
                    self._old_arm_stays(step)
                elif arm.armed or arm.arm_jobs_out:
                    self._tell(STEP_OLD_ARM if old else STEP_TEXT)
                else:
                    self._not_armed(step)
            elif self._arm_no is None:
                self._tell(STOP_WAITS if arm.armed and arm.stop_pending else WAIT_TEXT)
            return
        if self._arm_no is None:
            self._arm_no, self._seen_ns = arm.arm_no, dict.fromkeys(CAMERA_IDS, now)
            self._armed_ns = now
        dark = [c for c in CAMERA_IDS if now - self._seen_ns[c] > round(CAMERA_DARK_S * S_NS)]
        if core.tee.light_arm and now - max(self._seen_ns.values()) > round(DARK_S * S_NS):
            core.error("light", f"{NO_LIGHT}. The app stops the strobe.")
            self.end(f"{NO_LIGHT}.")
            return
        if not self._gate_closed():
            self._on = False
            if not core.tee.light_arm:
                self._tell(GATE_TEXT)
            elif now - self._armed_ns > round(DARK_S * S_NS):
                self._no_gate_in_arm(NO_GATE_WORD)
            else:
                self._tell(GATE_WAIT)
            return
        if core.tee.flashes_run:
            self._on = True
        text = ON_TEXT if self._on else ARMED_TEXT
        if self._on and dark:
            names = " and ".join(c.upper() for c in dark)
            text = f"{text} {CAMERA_DARK.format(cameras=names)}"
        self._tell(text)

    def on_images(self, images: Sequence[tuple[CameraId, int, Any]]) -> None:
        """The pictures with the light of a watch flash (``Core.on_lit_watch_images``)."""
        if not self._users:
            return
        frames = dict(self._frames)
        for camera, t_ns, image in images:
            if not isinstance(image, np.ndarray) or image.ndim != 2:
                continue
            old = frames.get(camera)
            if old is not None and old.t_ns >= t_ns:
                continue
            self._sequence += 1
            height, width = image.shape
            frames[camera] = Frame(camera, self._sequence, t_ns, image, "png-gray8", width, height)
            self._seen_ns[camera] = max(self._seen_ns.get(camera, 0), t_ns)
        self._frames = frames

    # ------------------------------------------------------------------ the event

    def _tell(
        self, text: str | None = None, refused: out.LightUser | None = None, force: bool = False
    ) -> None:
        state: out.LightState = "off"
        if self._users:
            state = "on" if self._on else "waiting"
        users = tuple(u for u in USERS if u in self._users)
        if text is None:
            text = self._event[2]
        left = self._left is not None
        key = (state, users, text, left)
        if key == self._event and not force and refused is None:
            return
        if refused is None:
            self._event = key
        self.core.emit(out.WatchLightEvent(self.core.now_ns(), state, users, text, refused, left))

    def let_go_text(self, user: out.LightUser) -> str:
        """Why the last request of this user ended while another user kept the light: ``text`` is
        then about the light of the other one. Empty: it ended with all the requests, or it is
        there."""
        return self._let_go_texts.get(user, "")

    @property
    def text(self) -> str:
        """The text of the last event about the state."""
        return str(self._event[2])
