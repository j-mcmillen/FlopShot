"""The camera calibration in the app: the pictures of the board with the calibration flashes of the
strobe, with a timed guidance, and the optional focus step before them (issue #528;
software/docs/calibration.md section 5, capture-app-design.md section 10.2).

**The pictures.** ``StartBoardCapture`` starts the cycle: "start" (the user goes to the unit), then
for each pose "still" (hold the board still), "picture" (two flash sequences, ``BURSTS``) and
"move" (the result of the pose, and the time to move the board). No key is necessary for a
pose. A sequence is a short burst (``flash_pictures``): the two cameras see the board at the same
time (issue #541). The second one goes when the pictures of the first one are there, 0.3 s after
it. Each one is ``calframes 1``, and it goes through the same path as the calibration frames of a
session calibration (``CalibrationManager.board_flash``): the same rules, the same measure of the
lit stream frames. The core gives all the lit frames of the window of a burst, and a frame with the
light of a watch flash from the time before the pose (``_watch_frame``); ``flash_pictures`` finds
the frame of the burst. A pose starts ``POSE_MIN_S`` or more after the one before it, thus the cycle
obeys the limit of the firmware (rule R14: 16 sequences in each 60 s, thus 8 poses). The core also
counts the sequences (``core/flash_limit.py``): when a sequence is not permitted now, for example
because of the pictures of before, it does not ask, and the cycle waits ("wait"). The cycle also
waits if the firmware refuses.

The cycle itself never arms and never extends the arm time. The user arms before it, with ``Ready``
or with ``ArmForCalibration`` (issue #614). When the strobe is not armed any more (Stop, a fault,
the end of the arm time), it pauses and keeps the pictures; the user arms and continues
(``StartBoardCapture`` with ``resume``). A pause ends an arm of ``ArmForCalibration``. So does the
end of the focus step in a pause, and a start that is refused (issue #642).

**One command for the arm and the start** (``ArmAndStartBoardCapture``, issue #638;
``arm_and_start``). The manager examines each condition of the start but the arm, then it asks
``WatchLight.arm_for_step`` for the arm with the closed ball gate and waits (``_wait``; the phase
does not change, ``in_use`` is true). ``wait_step`` runs after each input and each tick, after the
rules of the light. It starts the pictures when ``WatchLight.confirmed`` tells that the flashes run
with the closed gate. If the light ended (Stop, a refusal, a lost link, a restart, the session end
and each other end), a camera is lost, or ``LIGHT_WAIT_S`` passed, the start is refused, and
``_not_started`` ends the arm. So do ``EndBoardCapture`` and the end of an active focus step.

**The settings of the burst** (``BURST``). The app sets them when the cycle starts, and sets the
values of the session (``Core.session_settings``) again when the cycle does not run any more: a
pause, a stop, a fault, the calculation, the end. ``_settings_step`` does it in each tick, thus also
after a lost link or a ``set`` that failed. Until the values of the session are back, a session
calibration does not send its calibration frames (``restore_reason``). A restart of the controller
clears the values, and the core sends those of the session. ``restore_at_end`` does it at the
session end. The app does not change the width of the flashes. Each ``calframe`` record tells if the
burst had these settings.

``FlashCapture`` (no threads) examines each pose in the job runner of the calibration. When its
guidance says that the pictures are enough, or after ``EndBoardCapture``, the same runner does the
calculation (``FlashCapture.solve``): the result goes into the calibration store, and the session
uses it (``reload_camera_calibration``).

**The focus step.** ``SetFocusStep``: the light is that of the watch flashes (approximately 10 each
second), which the tee watch gives in an arm with the closed ball gate, or the setup light
(``core/watch_light.py``) without a tee zone. The step sends nothing to the controller
(but see "The arm" below).
``TeeManager`` gives the lit stream frames; ``FocusMeter`` measures them.

**The live view** (issue #558). While the cycle runs, the same lit frames give ``BoardLiveEvent``:
the picture of each camera with the found board (``calibration/board_live.py``). ``_live_step``
takes the newest frame of each camera, at most one time in ``LIVE_PERIOD_NS`` and with one job at a
time, in the same job runner as the poses. No job starts in the phase "picture" (a busy computer
loses the frames of the bursts) and while a pose is examined (the picture would be old at the end of
that job). In the mode "time", the live view changes nothing in the cycle, also not when it fails.
In the mode "still", a job examines the complete picture of a far board (``far_corners``) and takes
longer, thus a pose starts only when no job is in work.

**The automatic picture** (issue #558, ``StartBoardCapture.trigger`` "still"). The bursts, their
examination and the guidance are the same. Only the start of a pose is different: the phase "move"
goes on until the live view shows the board of the target (``calibration/board_target.py``), and the
pose then starts without the phase "still". ``_judge`` decides it after each live result, and
``_auto_goes`` examines at the next tick, in the phase "move" of a running cycle only:

- The camera of the target has the board in the target, and the other one sees 8 of the same corners
  or more. The two results are newer than ``RESULT_AGE_NS``.
- The board was still in the last ``STILL_RESULTS`` results of the two cameras. All these pictures
  are from after the last pose.
- The board left the place of the last pose, or that pose had no complete burst.
- ``AUTO_MIN_S`` or more passed since the start of the last pose.
- A board that is still for ``OTHER_STILL_S`` at another place than the target also counts, if the
  picture adds something to the guidance (``check_picture``). The live tilt can be wrong by some
  degrees, thus the user must not depend on the target only.

``_start_pose`` is the one place that starts a pose, in the two modes, and it examines the limit of
the flash sequences. If no automatic picture came in ``AUTO_WAIT_S``, the clock takes one, after the
phase "still" with a text that tells it: the burst has 5 times the light of a watch flash, thus it
can show a board that the live view does not find, and the cycle never stops without an end. A
target whose pose did not help goes to the end of the list, thus a target that the user cannot
reach does not stay. After a fault of the live view, the pictures go on by the clock (``pose_s``).
A lost camera pauses the mode "still" at once, also after such a fault.

**The ball gate** (``holds_gate``). It stays closed in the focus step, in the cycle and in a pause.
The calculation starts by itself, when the user is still at the unit with the board. Thus the gate
also stays closed in the calculation and after the result, until the user ends the procedure
(``EndBoardCapture``, also from the window that closes), makes a new arm, or starts a session
calibration, which holds the gate itself.

**The arm** (issue #605). While ``holds_gate`` is true, the core refuses ``Ready`` for an arm
without a ball gate, and stops such an arm (``core/watch_light.py``).

**The ball gate.** A person is in front of the unit. The ball gate stays closed during the cycle, a
pause and the focus step (``holds_gate``), and the images do not go to the presence check of the
fixture and to the movement check.
"""

from __future__ import annotations

import dataclasses
import logging
import re
import threading
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

import numpy as np

from flopshot.calibration.board import DEFAULT_BOARD, BoardSpec
from flopshot.calibration.board_live import BoardSight, board_sight, no_picture
from flopshot.calibration.board_target import (
    RESULT_AGE_NS,
    BoardTarget,
    StillBoard,
    change_text,
    changes,
    common_corners,
    is_new,
    live_picture,
    moved,
    next_target,
    targets,
)
from flopshot.calibration.camera_light import BoardLevel, board_level, board_pair, light_warning
from flopshot.calibration.capture import PictureFolder, capture_info
from flopshot.calibration.detect import Detection
from flopshot.calibration.flash_pictures import (
    BURST_COUNT,
    BURST_PERIOD_US,
    BURSTS,
    LOST_FRAME,
    LOST_FRAME_HELP,
    NO_BURST,
    NO_BURST_HELP,
    OTHER_LAYOUT,
    START_AGAIN,
    Burst,
    FlashCapture,
    PoseResult,
)
from flopshot.calibration.folder import FolderSolve
from flopshot.calibration.guidance import DEFAULT_GUIDANCE, with_camera_height
from flopshot.calibration.lens_focus import FocusMeter
from flopshot.calibration.result import Optics
from flopshot.calibration.solve import DEFAULT_BASELINE_M, DEFAULT_SETTINGS
from flopshot.cameras.frame_times import light_from
from flopshot.cameras.interface import CAMERA_IDS, CameraId, Frame
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.calibration import STOPPED_TEXT, BoardFlash, _lower
from flopshot.core.flash_limit import FlashLimit
from flopshot.core.frame_pictures import grey_picture, mean_level
from flopshot.core.jobs import JobDone
from flopshot.core.stream import brightness
from flopshot.core.watch_light import _CLOSE, BLOCKED
from flopshot.link.client import LinkError
from flopshot.link.protocol import Cal, CalFrame

if TYPE_CHECKING:
    from flopshot.core.core import Core
    from flopshot.core.safety import SafeLink

log = logging.getLogger(__name__)

TAG_BOARD_POSE = "board_pose"
TAG_BOARD_SOLVE = "board_solve"
TAG_BOARD_FOCUS = "board_focus"
TAG_BOARD_LIVE = "board_live"
TAG_BOARD_SETTINGS = "board_settings"
BOARD_TAGS = frozenset(
    {TAG_BOARD_POSE, TAG_BOARD_SOLVE, TAG_BOARD_FOCUS, TAG_BOARD_LIVE, TAG_BOARD_SETTINGS}
)

#: The folder of the pictures in the calibration store: one folder for each calibration.
PICTURES_DIR = "board-pictures"

S_NS = 1_000_000_000
#: The controller settings of the burst.
BURST = {"cal_flash_count": BURST_COUNT, "cal_flash_period_us": BURST_PERIOD_US}
#: The starts of the flashes of a burst can have this error (us).
BURST_TOLERANCE_US = 100
#: The next try after the values of the session were not set again.
RESTORE_RETRY_S = 5.0
#: The shortest time of one pose: 16 flash sequences in 60 s are two in 7.5 s.
POSE_MIN_S = 8.0
POSE_MAX_S = 30.0
#: The expected distance between the cameras (m) that the core accepts (issue #658).
SPACING_MIN_M = 0.1
SPACING_MAX_M = 0.6
#: The height of the cameras above the mat (m) that the core accepts (issue #679), or 0: not known.
HEIGHT_MIN_M = 0.04
HEIGHT_MAX_M = 0.5
#: "hold still" starts this time before the flash sequence.
HOLD_S = 1.5
#: The user has this time or more to move the board, also after a slow examination of the pictures.
MOVE_MIN_S = 1.5
#: The mode "still": the shortest time from the start of a pose to the start of the next one. The
#: user sees the result and moves the board in this time. ``FlashLimit``
#: keeps the limit of the firmware (8 poses in 60 s), also with this shorter time.
AUTO_MIN_S = 6.0
#: The clock takes the picture if no automatic one came in this time.
AUTO_WAIT_S = 20.0
#: A board out of the target counts if it is still for this time.
OTHER_STILL_S = 3.0
#: The wait after the firmware refused a sequence because of its limit.
WAIT_S = 4.0
#: The longest wait of ``ArmAndStartBoardCapture`` for the light. The parts of the arm path have
#: their own limits, which are shorter: the ``stop`` of the arm before (2 s), the record of the
#: closed gate and the light (4 s each), and a lost answer to a ``set`` (up to 4.2 s in the tests).
LIGHT_WAIT_S = 20.0
#: This many poses one after the other without the pictures of a burst: pause.
FAILURES_MAX = 5
#: The frames of the watch flashes for ``Burst.watch`` came in this time before the first burst of
#: the pose. The user holds the board still for longer (``HOLD_S``), thus they show the same scene.
WATCH_BEFORE_NS = S_NS // 2
#: ``Burst.lost``: the next frame after a lost frame of the burst has its time in this time after
#: the last flash. The next watch flash comes later.
LOST_AFTER_NS = 50_000_000
#: Such a frame is this much above the dark frames, or more (grey levels). One watch flash gave 6.
WATCH_LIGHT_MIN = 1.0
#: No light from a watch flash for this time: the focus step tells it.
FOCUS_QUIET_NS = 2 * S_NS
#: The live view: the shortest time between two jobs, thus 5 events or less each second. One job
#: takes 20 ms to 40 ms for the two cameras, and up to 0.2 s with a far board (more than 0.8 m). The
#: watch flashes give 9 lit frames each second.
LIVE_PERIOD_NS = S_NS // 5
#: Two frames of the two cameras show the same watch flash if their times differ by less than this.
#: The watch flashes come each 105 ms, and the exposures of the two cameras do not start together.
SAME_FLASH_NS = 40_000_000
#: The comparison of the light of the cameras (issue #680) uses this many watch flashes: 2 s.
LIGHT_PAIRS = 20
#: A camera without a lit frame for this time: the live view tells it one time.
LIVE_QUIET_NS = 2 * S_NS

#: The answer and the flash error of the firmware when the limit of rule R14 is reached.
_LIMIT = re.compile(r"in (?:this|the last) 60 s")
NEEDS_STREAM = (
    "The camera calibration needs the two cameras in the stream mode. Start the app without "
    "'--camera-mode trigger' (the stream mode is the default)."
)
NEEDS_FIRMWARE = (
    "The camera calibration needs the controller firmware 0.8.0 or later. Write the newer firmware "
    "to the controller."
)
EXAMINES = "The app still examines the last pose. Wait some seconds, then start again."
WAIT_LIGHT = (
    "The app arms the strobe for the pictures of the board. The pictures start when the light of "
    "the watch flashes is on. Wait for it before you go to the unit."
)
CAMERAS_CHANGED = (
    "The rotation or a camera changed after the first pictures. Start the camera calibration again."
)
WAIT_TEXT = (
    "The strobe reached its limit of 16 flash sequences in 60 s. The app continues by itself."
)
NO_WATCH_LIGHT = (
    "No light from the watch flashes. Start the focus step again: this arms the strobe for the "
    "light."
)

BURST_NOT_USED = (
    "the controller did not use the settings of the burst for the flashes (another change of "
    "cal_flash_count or cal_flash_period_us, or a lost command)."
)
#: The cycle started or ended during a job of the settings: the next job follows.
CANCELLED = "cancelled"
SETTINGS_STAY = (
    "The controller possibly keeps the calibration flashes of the camera calibration "
    f"(cal_flash_count {BURST_COUNT}, cal_flash_period_us {BURST_PERIOD_US}). A restart of the "
    "controller sets the default values."
)

NOT_RESTORED = (
    "The controller does not have the calibration flashes of the session again: the app sets them "
    "after the camera calibration, and the controller did not confirm it yet. Try again after some "
    "seconds. If this text stays, restart the controller."
)

CLOCK_TEXT = (
    f"No automatic picture in {AUTO_WAIT_S:.0f} s: the clock takes this one. Hold the board still."
)
POSE_TIME = "The time for each pose must be {:.0f} s to {:.0f} s."
NOT_IN_CYCLE = "The time of a pose changes only while the pictures of the board run."
NOT_BY_TIME = (
    "The app takes the pictures when the board is still: the time of a pose has no effect. End the "
    "pictures and start them by the time to use it."
)

#: The user can still be at the unit when the calculation starts and ends.
STOP_TEXT = "Push Stop (Esc)."

#: Why R is blocked after the light of this step ended. It is for a user who pushes R. In the text
#: of a pause, ``PAUSE_TEXT`` is in its place (issue #639).
LIGHT_BLOCKED = BLOCKED.format(name="The camera calibration", close=_CLOSE["calibration"])
#: It tells nothing about the light or the strobe: a ``stop`` is possibly not confirmed.
PAUSE_TEXT = (
    "the pictures stopped. The arm state in the top bar tells if the strobe is armed. Look at it "
    "before you go to the unit."
)
#: The end of the text of a pause. It is also true without a good picture, and it has no count: the
#: result of the last pose can come after this text (issue #639).
PAUSE_KEEPS = (
    "The app keeps each good picture. Continue or end. If there are good pictures, you can also "
    "calculate."
)

_CYCLE = frozenset({"start", "still", "picture", "move", "wait"})
#: After the cycle: the ball gate stays closed until ``_release``.
_AFTER = frozenset({"calculating", "done", "failed"})


@dataclass(slots=True)
class _SetResult:
    """The result of ``_set_values``. ``error``: why not all the values were sent."""

    before: dict[str, Any] = field(default_factory=dict)
    after: dict[str, Any] = field(default_factory=dict)
    error: str = ""


def _watch_frame(frames: Sequence[Frame]) -> Frame | None:
    """The brightest frame with the light of a watch flash (``frames``: from a time without another
    flash, oldest first), or None. The brightest one: a larger light of the watch flash makes the
    rule of the burst more strict."""
    above, lit = brightness(range(len(frames)), [mean_level(f.payload) for f in frames])
    if not lit.any():
        return None
    best = int(np.where(lit, above, 0.0).argmax())
    return frames[best] if above[best] >= WATCH_LIGHT_MIN else None


def _examine_pose(
    capture: FlashCapture, bursts: Sequence[Burst], before: Mapping[CameraId, Sequence[Frame]]
) -> tuple[FlashCapture, PoseResult]:
    """The job of a pose. ``before``: the frames before its first burst."""
    watch: dict[str, Frame] = {}
    for c, frames in before.items():
        frame = _watch_frame(frames)
        if frame is None:
            continue
        # One decode for all the bursts of the pose. A frame without a picture stays as it is: the
        # examination of the burst tells it.
        image = grey_picture(frame.payload)
        if image is not None:
            frame = dataclasses.replace(frame, payload=image, encoding="png-gray8")
        watch[c] = frame
    return capture, capture.offer([dataclasses.replace(b, watch=watch) for b in bursts])


def _set_values(
    link: SafeLink,
    wanted: Callable[[], dict[str, Any]],
    cancel: Callable[[], bool],
    settings_lock: AbstractContextManager[object],
    lock: threading.Lock,
) -> _SetResult:
    """``get``, then ``set`` for each value that differs. Never raises ``LinkError``. ``cancel``
    is examined before each ``set``, with ``lock``. The count goes before the period: in this order,
    each step obeys the rule of the flash pattern (0.5 s at most) in the two directions.

    The wait for ``settings_lock`` (the lock of the core) comes before ``lock``: the core thread
    takes ``lock`` at the session end, before the last ``stop``. It must not wait there for a job
    that waits for ``settings_lock`` (issue #614)."""
    res = _SetResult()
    try:
        reply = link.request("get")
        if not reply.ok or reply.ack.settings is None:
            res.error = f"'get' gave no settings: {reply.text}"
            return res
        res.before = dict(reply.ack.settings)
        res.after = dict(res.before)
        for name, value in wanted().items():
            if res.before.get(name) == value:
                continue
            with settings_lock, lock:
                if cancel():
                    res.error = CANCELLED
                    return res
                answer = link.request(f"set {name} {value}")
            if not answer.ok:
                res.error = f"the controller refused 'set {name} {value}': {answer.text}"
                return res
            res.after[name] = value
    except LinkError as exc:
        res.error = str(exc)
    return res


class BoardCaptureManager:
    """The state of the camera calibration in the core (module text). Core thread only, except
    ``holds_gate``."""

    def __init__(self, core: Core) -> None:
        self.core = core
        self.phase: out.BoardPhase = "off"
        self.focus = False
        self._text = ""
        self._deadline_ns: int | None = None
        self._capture: FlashCapture | None = None
        self._command: cmd.StartBoardCapture | None = None
        #: The rotation and the identity of each camera at the first picture.
        self._cameras: tuple[Any, Any] | None = None
        self._poses = 0
        self._failures = 0
        self._flash_ns = 0
        #: The bursts of the pose until now, if the next one must go, and the last record.
        self._bursts: list[Burst] = []
        self._before: dict[CameraId, list[Frame]] = {}
        self._next_burst = False
        self._calframe: CalFrame | None = None
        #: The controller has the settings of the burst / possibly has them (they must go back).
        self._burst_on = False
        self._burst_left = False
        self._burst_boot: int | None = None
        self._settings_busy = False
        #: Of the job on its way: the values of the burst, and the first change since the restore.
        self._settings_for = (False, False)
        self._settings_retry_ns = 0
        self._settings_told = False
        self._settings_lock = threading.Lock()
        #: ``ArmAndStartBoardCapture``: this start waits for the light, until this time.
        self._wait: cmd.StartBoardCapture | None = None
        self._wait_end_ns = 0
        self._checking = False
        self._last: PoseResult | None = None
        self._solved: FolderSolve | None = None
        #: The phases of ``_AFTER`` do not hold the ball gate any more (``_release``).
        self._released = False
        #: The arm session at the start of the calculation, and if the strobe was armed.
        self._arm_seen: tuple[int, bool] = (0, False)
        self._meters: dict[CameraId, FocusMeter] = {}
        self._focus_images: dict[CameraId, np.ndarray] = {}
        self._focus_busy = False
        self._focus_no = 0
        self._focus_seen_ns = 0
        self._focus_text: str | None = None
        #: The live view: the newest lit frame of each camera that no job examined yet, the time of
        #: its last lit frame (time of the frame, or None) and when it came, and the cameras
        #: without lit frames that an event named.
        self._live_images: dict[CameraId, tuple[int, np.ndarray]] = {}
        self._live_last: dict[CameraId, tuple[int | None, int]] = {}
        self._live_quiet: set[CameraId] = set()
        self._live_busy = False
        self._live_job_ns = 0
        #: The mean level of the newest lit frame of each camera with its time, the levels of the
        #: two cameras for the same watch flashes, and the warning ("": none; None: not yet known).
        self._level: dict[CameraId, tuple[int, BoardLevel]] = {}
        self._level_pairs: list[tuple[float, float]] = []
        self._light_warning: str | None = None
        #: The number of the cycle, and the last one with a fault of the live view.
        self._live_no = self._live_fault_no = 0
        self._limit = FlashLimit()
        #: The mode "still": the target, its number, and the targets whose pose did not help.
        self._target: BoardTarget | None = None
        self._target_no = 0
        self._tried: list[tuple[object, ...]] = []
        #: The newest result of each camera after the last pose, and if the board is still.
        self._sights: dict[str, BoardSight] = {}
        #: A result with another size of the picture than the usual one.
        self._sizes: dict[str, BoardSight] = {}
        self._still = StillBoard()
        self._sights_from_ns = 0
        #: What the automatic picture waits for (``_judge``), without the time and the limit.
        self._waits: tuple[out.BoardWaits, str] = ("board", "")
        self._pose_by: Literal["clock", "target", "still"] | None = None
        #: The start of the last pose, and the place of the board at that time.
        self._pose_ns: int | None = None
        self._place: dict[str, Detection] = {}

    # ------------------------------------------------------------------ state

    @property
    def holds_gate(self) -> bool:
        """The ball gate stays closed: a person is possibly in front of the unit (module text).
        Any thread."""
        return self.in_use or (self.phase in _AFTER and not self._released)

    @property
    def in_use(self) -> bool:
        """The focus step, the cycle or a pause, or a start that waits for the light."""
        busy = self.phase in _CYCLE or self.phase == "paused"
        return self.focus or busy or self._wait is not None

    @property
    def pictures_run(self) -> bool:
        """The focus step or the cycle runs, or a start waits for the light. Not a pause, the
        calculation or the result: there the detector of the ball operates again (issue #675), but
        ``holds_gate`` keeps the gate closed."""
        return self.focus or self.phase in _CYCLE or self._wait is not None

    @property
    def restore_reason(self) -> str:
        """Why the calibration frames of a session calibration must not go now (empty: they can):
        the controller possibly has the settings of the burst."""
        left = self._burst_left and self.core.boot_id == self._burst_boot
        return NOT_RESTORED if left or self._settings_busy else ""

    def _arm_state(self) -> tuple[int, bool]:
        arm = self.core.arm
        return arm.arm_no, arm.controller == "armed"

    def _release(self) -> None:
        """The phases of ``_AFTER`` do not hold the ball gate any more."""
        held = self.holds_gate
        self._released = True
        self._gate(held)

    def session_calibration_starts(self) -> None:
        """The user starts a session calibration after the result: its state holds the gate."""
        if self.phase in _AFTER:
            self._release()

    def _set(self, phase: out.BoardPhase, text: str, seconds: float | None = None) -> None:
        held = self.holds_gate
        self.phase, self._text = phase, text
        self._wait = None  # after the phase: other threads read ``holds_gate``
        if phase not in _CYCLE:
            self._live_images.clear()  # the live view ended: the next cycle does not show them
        now = self.core.clock.now_ns()
        self._deadline_ns = None if seconds is None else now + round(seconds * S_NS)
        self._gate(held)
        self._emit()

    def _gate(self, held: bool) -> None:
        if self.holds_gate == held:
            return
        if self.holds_gate:
            if self.core.tee.gate == "open" or self.core.arm.gate_open_out:
                self.core.arm.ball_absent("camera calibration")
        else:
            self.core.calibration.forget_watch_images()
            self.core.tee._gate_decision()

    def _emit(self, refused: bool = False) -> None:
        """``refused``: the event of a start that did not go."""
        capture, last, solved = self._capture, self._last, self._solved
        guide = None if capture is None else capture.guidance
        missing = () if guide is None else guide.missing
        if capture is not None and capture.start_again:
            missing = (START_AGAIN,)
        result = None if solved is None else solved.result
        command = self._wait or self._command
        self.core.emit(
            out.BoardCaptureEvent(
                t_ns=self.core.clock.now_ns(),
                phase=self.phase,
                text=self._text,
                phase_end_ns=self._deadline_ns,
                poses=self._poses,
                pictures=0 if capture is None else len(capture.pictures),
                pairs=0 if guide is None else guide.pairs,
                pairs_wanted=0 if capture is None else capture.guide.recommended_pairs,
                unchecked=0 if capture is None else capture.unchecked,
                missing=missing,
                pose_good=None if last is None else last.taken,
                pose_text="" if last is None else last.text,
                cameras={} if last is None else dict(last.cameras),
                can_continue=capture is not None and self.phase in ("paused", "failed"),
                folder=None if capture is None else str(capture.folder.path),
                calibration_id=None if result is None else result.calibration_id,
                status=None if result is None else result.status,
                result=result,
                start="refused" if refused else None if self._wait is None else "waiting",
                coverage={} if guide is None else dict(guide.cameras),
                trigger="time" if command is None else command.trigger,
                pose_s=None if command is None else command.pose_s,
                target=self._shown_target,
                pose_by=self._pose_by,
                light_warning=self._light_warning or "",
            )
        )

    def _refuse(self, text: str) -> None:
        self.core.warn("calibration", text)
        self._text = text
        self._emit()

    def _blocked(self) -> str:
        """Why no flash sequence can go now (empty: it can, after the ball gate is closed)."""
        return self._needs() or self.core.arm.calibration_reason()

    def _camera_state(self) -> tuple[Any, Any]:
        cal = self.core.calibration
        return dict(cal.frame_rotations()), dict(cal.frame_devices())

    # ------------------------------------------------------------------ commands

    def start(self, command: cmd.StartBoardCapture) -> None:
        if self._in_progress():
            return
        try:
            self._begin(command)
        except Exception as exc:
            self._start_failed(exc)

    def _in_progress(self) -> bool:
        """The pictures or the calculation run, or a start waits for the light: a new start does
        nothing."""
        if self.phase not in _CYCLE and self.phase != "calculating" and self._wait is None:
            return False
        # The display keeps its instruction: the user is possibly at the unit.
        self.core.warn("calibration", "The camera calibration is in progress already.")
        self._emit()
        return True

    def _start_reason(self, command: cmd.StartBoardCapture) -> str:
        """Why this start cannot go, without the conditions of the arm (empty: it can)."""
        if self.core.calibration.frames_in_work:
            return "A session calibration is in progress."
        if command.resume:
            if self._capture is None or self.phase not in ("paused", "failed"):
                return "There are no pictures to continue with."
            if self._cameras != self._camera_state():
                return CAMERAS_CHANGED
        if not POSE_MIN_S <= command.pose_s <= POSE_MAX_S:
            return POSE_TIME.format(POSE_MIN_S, POSE_MAX_S)
        if command.trigger not in ("time", "still"):
            return f"There is no mode {command.trigger!r} for the pictures."
        return _spacing_reason(command.camera_spacing_m) or _height_reason(command.camera_height_m)

    def set_pose_time(self, command: cmd.SetBoardPoseTime) -> None:
        """``SetBoardPoseTime``. The bursts of a pose and its "hold still" do not change."""
        reason = ""
        if self.phase not in _CYCLE or self._command is None:
            reason = NOT_IN_CYCLE
        elif self._by_still:
            reason = NOT_BY_TIME
        elif not POSE_MIN_S <= command.pose_s <= POSE_MAX_S:
            reason = POSE_TIME.format(POSE_MIN_S, POSE_MAX_S)
        if reason:
            self.core.warn("calibration", reason)
            self._emit()  # the display keeps its instruction
            return
        assert self._command is not None
        self._command = dataclasses.replace(self._command, pose_s=command.pose_s)
        if self.phase == "move":
            now = self.core.clock.now_ns()
            self._deadline_ns = now + round(self._move_s(now) * S_NS)
        self._emit()

    # ------------------------------------------------------------------ the start with the arm

    def arm_and_start(self, command: cmd.StartBoardCapture) -> None:
        """``ArmAndStartBoardCapture`` (module text). What refuses the start refuses it now: no arm
        for pictures that cannot start."""
        if self._in_progress():
            return
        reason = EXAMINES if self._checking else self._needs() or self._camera_lost()
        if not reason and self.core.record_in_progress():
            reason = "A shot record is in progress."
        reason = reason or self._start_reason(command)
        board, capture = command.board, self._capture
        if not reason and command.resume and board is not None:
            assert capture is not None
            if not capture.board.same_layout(board):
                reason = OTHER_LAYOUT
        if reason:
            self._not_started(reason)
            return
        held = self.holds_gate
        self._wait, self._text = command, WAIT_LIGHT
        self._wait_end_ns = self.core.clock.now_ns() + round(LIGHT_WAIT_S * S_NS)
        self._gate(held)
        self._emit()
        if refusal := self.core.light.arm_for_step("calibration"):
            self._not_started(refusal, told=True)

    def wait_step(self) -> None:
        """After ``WatchLight.poll``: the start that waits goes, or it ends."""
        command, core = self._wait, self.core
        if command is None:
            return
        try:
            if core.ending:
                self._not_started("the session ends.")
            elif not core.light.has("calibration"):
                why = core.light.let_go_text("calibration")
                self._not_started(why or core.light.text, told=not why)
            elif reason := self._camera_lost():
                self._not_started(reason)
            elif core.light.confirmed("calibration"):
                self._begin(command)
            elif core.clock.now_ns() >= self._wait_end_ns:
                self._not_started(f"no light of the watch flashes in {LIGHT_WAIT_S:.0f} s.")
        except Exception as exc:
            self._start_failed(exc)

    def _start_failed(self, exc: Exception) -> None:
        """An error in the start: refused, thus the arm for the pictures ends."""
        log.exception("calibration: the start of the pictures", exc_info=exc)
        self._not_started(f"an error in the app ({type(exc).__name__}: {exc}).")

    def _camera_lost(self) -> str:
        lost = [c.upper() for c in CAMERA_IDS if not self.core.camera_connected[c]]
        return f"Camera {lost[0]} is not connected." if lost else ""

    def _needs(self) -> str:
        """The firmware and the camera modes of the pictures (empty: they are there)."""
        core = self.core
        if core.hello is None:
            return ""  # the arm tells it
        if not core.arm.has_calibration_frames:
            return NEEDS_FIRMWARE
        modes = core.session_camera_modes
        return NEEDS_STREAM if any(modes.get(c) != "stream" for c in CAMERA_IDS) else ""

    def _begin(self, command: cmd.StartBoardCapture) -> None:
        """The strobe must be armed. A start that waited ends here, also when it does not go."""
        reason = EXAMINES if self._checking else self._blocked() or self._start_reason(command)
        new_sizes = ""
        if not reason and command.resume and command.board is not None:
            assert self._capture is not None
            try:
                if self._capture.use_board(command.board):
                    new_sizes = f"{_sizes_text(command.board)} "
            except (OSError, ValueError) as exc:
                reason = str(exc)
        spacing = command.camera_spacing_m
        if not reason and command.resume and spacing is not None:
            assert self._capture is not None
            if self._capture.use_spacing(spacing):
                new_sizes += f"{_spacing_text(spacing)} "
        height = command.camera_height_m
        if not reason and command.resume and height is not None:
            assert self._capture is not None
            if self._capture.use_camera_height(height or None):
                new_sizes += f"{_height_text(height)} "
        if reason:
            self._not_started(reason)
            return
        if not command.resume:
            try:
                self._capture = self._new_capture(command)
            except (OSError, ValueError) as exc:
                self._not_started(str(exc))
                return
            self._cameras = self._camera_state()
            self._poses = 0
            # Nothing of the capture before: the first target is frequently at the same place.
            self._pose_by = self._pose_ns = None
            self._place = {}
            self._sizes.clear()
        self._set_focus(cmd.SetFocusStep(False))  # its light stays for the pictures
        self._command, self._failures = command, 0
        self._last = self._solved = None
        self._live_begin()
        self._tried.clear()
        self._aim_or_clock()
        self._set(
            "start",
            f"{new_sizes}Take the board and go to the unit. The first flash sequence comes soon.",
            max(0.0, command.start_delay_s),
        )

    def _not_started(self, reason: str, told: bool = False) -> None:
        """A refused start, or the end of one that waits for the light. The arm that
        ``ArmForCalibration`` or ``ArmAndStartBoardCapture`` started for the pictures ends: no
        person needs its light now (issue #614). ``told``: a message told the reason already."""
        held = self.holds_gate
        self._wait = None
        self._text = f"Camera calibration not started: {reason}"
        if not told:
            self.core.warn("calibration", self._text)
        self._emit(refused=True)
        self._gate(held)
        self.core.light.end_step("calibration", "the pictures of the board did not start.")

    def _new_capture(self, command: cmd.StartBoardCapture) -> FlashCapture:
        core = self.core
        rotations, devices = self._camera_state()
        if set(rotations) != set(CAMERA_IDS):
            raise ValueError("the two cameras must be connected.")
        board = command.board if command.board is not None else DEFAULT_BOARD
        info = capture_info(
            board,
            rotations,
            Optics(command.optics, command.optics_note),
            {c: dict(s or {}) for c, s in core._camera_settings.items()},
            note="pictures with the calibration flashes of the strobe",
            devices=devices,
        )
        info["burst"] = {
            "count": BURST_COUNT,
            "period_us": BURST_PERIOD_US,
            "width_us": (core.controller_settings or {}).get("cal_flash_width_us"),
            "for_each_pose": BURSTS,
        }
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
        base = core.calibration.calibration_root / PICTURES_DIR
        path, n = base / stamp, 1
        while path.exists():
            n += 1
            path = base / f"{stamp}-{n}"
        spacing = command.camera_spacing_m
        settings = dataclasses.replace(
            DEFAULT_SETTINGS,
            mechanical_baseline_m=DEFAULT_BASELINE_M if spacing is None else spacing,
        )
        height = command.camera_height_m or None
        return FlashCapture(
            board,
            PictureFolder(path, info),
            settings=with_camera_height(settings, height),
            guide=dataclasses.replace(DEFAULT_GUIDANCE, camera_height_m=height),
        )

    def end(self, command: cmd.EndBoardCapture) -> None:
        """Calculate with the pictures, or end without a calculation (the pictures stay in the
        folder). A calculation that runs goes to its end; the end releases only the ball gate."""
        if self._wait is not None:
            self._not_started("the pictures were ended before the light was on.")
        if self.phase == "calculating":
            if not command.calculate:
                self._release()
            return
        board = command.board if command.calculate else None
        first = None if self._capture is None else self._capture.board
        if board is not None and first is not None and not first.same_layout(board):
            self._refuse(OTHER_LAYOUT)
            return
        spacing = command.camera_spacing_m if command.calculate else None
        height = command.camera_height_m if command.calculate else None
        if reason := _spacing_reason(spacing) or _height_reason(height):
            self._refuse(reason)
            return
        self.core.calibration.drop_board_flash()
        if command.calculate:
            if self._capture is None or not (self._capture.pictures or self._checking):
                self._refuse("There are no good pictures of the board to calculate with.")
                if self.phase in _CYCLE:
                    self._pause("no good pictures of the board until now.")
                return
            self._calculate(board, spacing, height)
        elif self.phase != "off":
            capture = self._capture
            text = "Camera calibration ended without a calculation."
            if self.phase == "done":
                text = "Camera calibration ended. Its result stays the active camera calibration."
            elif self.phase == "failed":
                text = "Camera calibration ended without a new camera calibration."
            if capture is not None and capture.pictures:
                text += f" The pictures are in {capture.folder.path}."
            self._capture = self._last = self._solved = None
            self._set("off", text)

    def _calculate(
        self,
        board: BoardSpec | None = None,
        spacing_m: float | None = None,
        height_m: float | None = None,
    ) -> None:
        """``board``: its new sizes for the pictures. ``spacing_m``: the new expected distance
        between the cameras. ``height_m``: their new height above the mat (0: not known)."""
        capture, command = self._capture, self._command
        assert capture is not None and command is not None
        root = self.core.calibration.calibration_root
        optics = Optics(command.optics, command.optics_note)

        if board is not None and board != capture.board:
            self.core.info("calibration", _sizes_text(board))
        if spacing_m is not None and spacing_m != capture.settings.mechanical_baseline_m:
            self.core.info("calibration", _spacing_text(spacing_m))
        if height_m is not None and (height_m or None) != capture.guide.camera_height_m:
            self.core.info("calibration", _height_text(height_m))

        def job() -> FolderSolve:
            # After the pose that is possibly still in work: the same thread.
            if board is not None:
                capture.use_board(board)
            if spacing_m is not None:
                capture.use_spacing(spacing_m)
            if height_m is not None:
                capture.use_camera_height(height_m or None)
            return capture.solve(
                optics=optics, jackknife=command.uncertainty, calibration_root=root
            )

        self._released, self._arm_seen = False, self._arm_state()
        self._set("calculating", f"The app calculates the camera calibration. {STOP_TEXT}")
        self.core._calibration_jobs.submit(TAG_BOARD_SOLVE, job)

    def _pause(self, reason: str) -> None:
        # The reason of a flash sequence can start with a small letter.
        for old in (LIGHT_BLOCKED, _lower(LIGHT_BLOCKED), STOPPED_TEXT):
            reason = reason.replace(old, PAUSE_TEXT)
        text = f"Camera calibration paused: {reason}"
        if self._capture is not None:
            text += f" {PAUSE_KEEPS}"
        if self.phase == "picture":
            self._place = {}  # this pose has no picture: the board can stay where it is
        self.core.warn("calibration", text)
        self._set("paused", text)
        self.core.light.end_step("calibration", "the pictures of the board pause.")

    # ------------------------------------------------------------------ the settings of the burst

    def _session_values(self) -> dict[str, Any]:
        """The values that go back (core thread and link job thread)."""
        settings = self.core.session_settings or {}
        return {n: settings[n] for n in BURST if n in settings}

    def _settings_step(self, now: int) -> None:
        """The settings of the burst while the cycle runs, else those of the session."""
        core = self.core
        if self._settings_busy:
            return
        if core.boot_id != self._burst_boot:
            self._burst_on = self._burst_left = False  # a restart cleared the values
        cycle = self.phase in _CYCLE
        if not cycle:
            self._burst_on = False
        if cycle == self._burst_on and (cycle or not self._burst_left):
            return
        if (
            core._link is None
            or not core.link_ready
            or (not cycle and now < self._settings_retry_ns)
        ):
            return
        first = not self._burst_left
        self._settings_busy = self._burst_left = True
        self._burst_boot = core.boot_id
        locks = core.settings_lock, self._settings_lock

        def job(link: SafeLink) -> _SetResult:
            if cycle:
                return _set_values(link, lambda: dict(BURST), self._not_in_cycle, *locks)
            return _set_values(link, self._session_values, self._in_cycle, *locks)

        self._settings_for = (cycle, first)
        core.submit_link_job(TAG_BOARD_SETTINGS, job)

    def _in_cycle(self) -> bool:
        return self.core.ending or self.phase in _CYCLE

    def _not_in_cycle(self) -> bool:
        return self.core.ending or self.phase not in _CYCLE

    def _on_settings(self, done: JobDone) -> None:
        self._settings_busy = False
        burst, first = self._settings_for
        core = self.core
        self._burst_boot = core.boot_id  # also after a restart during the job: they go back
        res = done.result if isinstance(done.result, _SetResult) else _SetResult()
        error = res.error or ("" if done.error is None else str(done.error))
        if first and res.before:
            core.first_settings(res.before)
        for name in BURST:
            old, new = res.before.get(name), res.after.get(name)
            if old != new:
                core.jsonl_settings(name, old, new)
                core.controller_values({name: new})
        if burst:
            self._burst_on = not error
            if error and error != CANCELLED and self.phase in _CYCLE:
                self._pause(f"the settings of the flashes were not set: {error}.")
        elif not error:
            self._burst_left = self._settings_told = False
        elif not self._in_cycle():
            self._settings_retry_ns = core.clock.now_ns() + round(RESTORE_RETRY_S * S_NS)
            if not self._settings_told:
                self._settings_told = True
                core.warn("controller", f"{SETTINGS_STAY} The app tries again. Cause: {error}.")
        if not core.ending:
            self._settings_step(core.clock.now_ns())

    def restore_at_end(self) -> None:
        """The session end, after ``stop``: the values of the session go back. ``stop`` stays the
        last command (as for ``camera_sync``, ``Core._end_camera_sync``)."""
        core = self.core
        if not self._burst_left or core.boot_id != self._burst_boot:
            return
        link = core.end_link()
        if link is None or not core.link_ready:
            core.warn("controller", f"{SETTINGS_STAY} Cause: the controller is not connected.")
            return
        # A job on its way sends no ``set`` after this one: it examines ``core.ending``.
        # It has this lock only during its own ``set``, not while it waits for the settings lock.
        with self._settings_lock:
            res = _set_values(
                link, self._session_values, lambda: False, nullcontext(), threading.Lock()
            )
        if res.error:
            core.warn("controller", f"{SETTINGS_STAY} Cause: {res.error}.")
        else:
            self._burst_left = False
        core.arm.session_stop_done(core._session_stop())

    # ------------------------------------------------------------------ the cycle

    def poll(self) -> None:
        """The next step (each tick)."""
        now = self.core.clock.now_ns()
        if self.core.ending:
            if self._wait is not None:
                self._not_started("the session ends.")
            self.phase, self.focus = "off", False
            self._live_images.clear()
            return
        self._cycle_step(now)
        self._live_step(now)
        self._settings_step(now)

    def _cycle_step(self, now: int) -> None:
        if self.focus:
            self._poll_focus(now)
        if self.phase in _AFTER and not self._released and self._wait is None:
            arm_no, armed = self._arm_state()
            # An arm without a gate gets a ``stop`` (issue #605): it does not end the procedure.
            armed = armed and self.core.tee.arm_has_gate and not self.core.arm.stop_pending
            if armed and (arm_no != self._arm_seen[0] or not self._arm_seen[1]):
                self._release()  # a new arm of the user
        if self.phase not in _CYCLE or (self.phase == "picture" and not self._next_burst):
            return  # the end of a flash sequence comes with ``_flashed``
        reason = self._blocked()
        # Also after a fault of the live view, when the clock takes the pictures.
        if not reason and self._command is not None and self._command.trigger == "still":
            reason = self._camera_lost()
        if not reason and self._cameras != self._camera_state():
            reason, self._capture = CAMERAS_CHANGED, None
        if reason:
            self._pause(reason)
            return
        if self.phase == "picture":
            self._flash()
            return
        if self._auto_goes(now):
            self._start_pose(now, "target" if self._in_target else "still")
            return
        if self._deadline_ns is None or now < self._deadline_ns or self._checking:
            return
        if self.phase == "still":
            if not self._burst_on:
                return  # the settings are on their way
            if self._by_still and self._live_busy:
                return  # its result comes before the next job of the live view starts
            self._start_pose(now, "clock")
            return
        if self._by_still and self.phase != "move":  # after "start" and "wait"
            self._set("move", self._move_text(), AUTO_WAIT_S)
            return
        self._set("still", CLOCK_TEXT if self._by_still else "Hold the board still.", HOLD_S)

    def _start_pose(self, now: int, by: Literal["clock", "target", "still"]) -> None:
        """The first burst, if the limit of the flash sequences has room for all of them."""
        if self._waits_for_limit(now, BURSTS):
            return
        self._flash_ns = self._pose_ns = now
        self._bursts, self._before = [], {}
        self._pose_by = by
        self._place = {}
        if self._by_still:
            seen = {c: s for c, s in self._sights.items() if self._fresh(s, now)}
            assert self._capture is not None
            self._place = dict(live_picture(seen, self._capture.board).detections)
        self._set("picture", "Hold the board still.")
        self._flash()

    def _waits_for_limit(self, now: int, count: int) -> bool:
        """The limit of the firmware does not permit ``count`` more sequences: the cycle waits."""
        free_ns = self._limit.free_ns(count, now)
        if free_ns <= now:
            return False
        self._place = {}  # no pose: the board can stay where it is
        self._set("wait", WAIT_TEXT, (free_ns - now) / S_NS)
        return True

    def _flash(self) -> None:
        """The next burst of the pose."""
        self._next_burst, self._calframe = False, None
        now = self.core.clock.now_ns()
        if self._waits_for_limit(now, 1):
            return
        self._limit.asked(now)
        if not self.core.calibration.board_flash(self._flashed):
            self._limit.ended(now, refused=True)
            self._pause("a session calibration is in progress.")

    def on_cal(self, rec: Cal | CalFrame) -> None:
        """A ``cal`` or ``calframe`` record, before the calibration manager gets it."""
        self._limit.on_record(rec, self.core.clock.now_ns())
        if self.phase == "picture" and isinstance(rec, CalFrame):
            self._calframe = rec

    def _burst_of(self, flash: BoardFlash) -> Burst | None:
        """The burst with the times of its flashes. None: the flashes are not those of ``BURST``."""
        rec, relation = self._calframe, self.core.relation(self.core.boot_id)
        times = None
        if rec is not None and rec.flash_us:
            span = rec.flash_us[-1] - rec.flash_us[0]
            wrong = abs(span - (BURST_COUNT - 1) * BURST_PERIOD_US) > BURST_TOLERANCE_US
            if len(rec.flash_us) != BURST_COUNT or wrong:
                return None
            if relation is not None:
                times = relation.to_app_ns(rec.flash_us[0]), relation.to_app_ns(rec.flash_us[-1])
        lost: dict[str, int] = {}
        if times is not None:
            for c in CAMERA_IDS:
                found = self.core.frames.between(c, times[0], times[1] + LOST_AFTER_NS)
                lost[c] = sum(f.lost_before for f in found)
        return Burst(dict(flash.lit), times, dict(flash.problems), lost=lost)

    def _flashed(self, flash: BoardFlash) -> None:
        """The end of a flash sequence (``CalibrationManager.board_flash``)."""
        refused = any(_LIMIT.search(t) for t in (flash.reason, *flash.problems.values()))
        self._limit.ended(self.core.clock.now_ns(), refused)
        if self.phase != "picture":
            return
        if refused:
            self._place = {}
            self._set("wait", WAIT_TEXT, WAIT_S)
            return
        if self._blocked():
            self._pause(flash.reason or self._blocked())
            return
        burst = self._burst_of(flash)
        if burst is None:
            self._burst_on = False
            self._pause(BURST_NOT_USED)
            return
        if not self._bursts and burst.flash_ns is not None:
            first = burst.flash_ns[0]
            for c in CAMERA_IDS:
                found = self.core.frames.between(c, first - WATCH_BEFORE_NS, first)
                self._before[c] = [f for f in found if not light_from(f, first)]
        self._bursts.append(burst)
        if len(self._bursts) < BURSTS:
            self._next_burst = True  # with the next tick
            return
        self._poses += 1
        assert self._command is not None and self._capture is not None
        bursts, before = tuple(self._bursts), self._before
        if not any(b.frames for b in bursts):
            why = flash.reason or "; ".join(
                f"camera {c.upper()}: {t}" for c, t in flash.problems.items() if t
            )
            if self._failed(why):
                return
            self._last = PoseResult(False, f"NOT USED: {why}", {})
            self._place = {}  # the same place again: the fault was not of the user
        else:
            self._checking = True
            capture = self._capture
            self.core._calibration_jobs.submit(
                TAG_BOARD_POSE,
                lambda: _examine_pose(capture, bursts, before),
                capture=capture,
            )
        now = self.core.clock.now_ns()
        self._forget_sights(now)
        self._set("move", self._move_text(), self._move_s(now))

    def _move_s(self, now: int) -> float:
        """The time (s) from now to the end of the phase "move"."""
        if self._by_still:
            return AUTO_WAIT_S
        assert self._command is not None
        left = (self._flash_ns - now) / S_NS + self._command.pose_s - HOLD_S
        return max(MOVE_MIN_S, left)

    def _failed(self, why: str) -> bool:
        """One more pose without the pictures of a burst. True: too many, the cycle pauses."""
        self._failures += 1
        if self._failures < FAILURES_MAX:
            return False
        if LOST_FRAME in why:
            why += f". {LOST_FRAME_HELP}"
        elif NO_BURST in why:
            why += f". {NO_BURST_HELP}"
        self._pause(f"no picture from {FAILURES_MAX} poses with the strobe: {why}")
        return True

    def _move_text(self) -> str:
        capture = self._capture
        if capture is not None and capture.start_again:
            return START_AGAIN
        if self._shown_target is not None:
            return f"Move the board. {self._shown_target.text}"
        missing = () if capture is None else capture.guidance.missing
        return f"Move the board. Next: {missing[0]}." if missing else "Move the board."

    def on_job(self, done: JobDone) -> None:
        if done.tag == TAG_BOARD_SETTINGS:
            self._on_settings(done)
        elif done.tag == TAG_BOARD_FOCUS:
            self._on_focus(done)
        elif done.tag == TAG_BOARD_LIVE:
            self._on_live(done)
        elif done.tag == TAG_BOARD_SOLVE:
            self._on_solved(done)
        elif done.tag == TAG_BOARD_POSE:
            self._checking = False
            if done.data.get("capture") is not self._capture or self._capture is None:
                return
            if done.error is not None:
                log.error("calibration: a pose failed: %s", done.error)
                if self.phase in _CYCLE:
                    self._pause(f"the pictures could not be examined or kept: {done.error}.")
                return
            pose = self._last = done.result[1]
            if not pose.complete:
                self._place = {}
            if pose.complete:
                self._failures = 0
            elif self.phase in _CYCLE:
                why = "; ".join(
                    f"camera {c.upper()}: {p.text}" for c, p in pose.cameras.items() if not p.ok
                )
                if self._failed(why):
                    return
            guide = self._capture.guidance
            # ``only_spacing``: more pictures do not help. The calculation gives the refusal with
            # the measured camera spacing, and the light of the step ends (issue #658).
            if self.phase in _CYCLE and (
                guide.enough
                or guide.only_spacing
                or len(self._capture.pictures) >= (self._command or _DEFAULT).max_pictures
            ):
                self.core.calibration.drop_board_flash()
                self._calculate()
                return
            if self._by_still and self.phase in _CYCLE:
                # After a lost frame, the same target again.
                self._aim_or_clock(tried=self._pose_by != "still" and pose.complete)
            if self.phase == "move":
                self._text = self._move_text()
                now = self.core.clock.now_ns()  # the user must see the result, then move
                soonest = now + round((AUTO_WAIT_S if self._by_still else MOVE_MIN_S) * S_NS)
                self._deadline_ns = max(self._deadline_ns or 0, soonest)
            self._emit()

    def _on_solved(self, done: JobDone) -> None:
        if done.error is not None:
            text = f"The calculation of the camera calibration stopped: {done.error}. {STOP_TEXT}"
            self.core.error("calibration", text)
            self._set("failed", text)
            return
        solved: FolderSolve = done.result
        self._solved = solved
        result = solved.result
        if solved.stored is None:
            text = "The camera calibration is REFUSED and not used: " + "; ".join(
                r.text for r in result.refusals()
            )
            self.core.warn("calibration", text)
            after = f"{STOP_TEXT} Or continue with more pictures, or start again."
            if self._capture is not None and self._capture.start_again:
                after = f"{STOP_TEXT} {START_AGAIN}"
            self._set("failed", f"{text}. {self._unchecked_text()}{after}")
            return
        self.core.calibration.reload_camera_calibration(result.calibration_id)
        bad = [] if self._capture is None else self._capture.dropped
        not_used = f" Not used because of a large error: {', '.join(bad)}." if bad else ""
        text = (
            f"Camera calibration {result.calibration_id}: {result.status.upper()}. It is the "
            f"active camera calibration.{not_used} {self._unchecked_text()}{STOP_TEXT} Then do the "
            "session calibration."
        )
        self.core.info("calibration", text)
        self._set("done", text)

    def _unchecked_text(self) -> str:
        capture = self._capture
        if capture is None or not capture.unchecked:
            return ""
        return (
            f"{capture.unchecked} of {len(capture.pictures)} pictures do not tell the movement of "
            "the board between the two bursts. "
        )

    # ------------------------------------------------------------------ the focus step

    def set_focus(self, command: cmd.SetFocusStep) -> None:
        if command.active and (self.phase in _CYCLE or self.phase == "calculating"):
            self._refuse("End the pictures of the board before you set the focus.")
            return
        if command.active and self._wait is not None and not self.focus:
            self._in_progress()
            return
        if command.active == self.focus:
            return
        self._set_focus(command)
        if self._wait is not None:
            self._not_started("the focus step ended.")
        elif not command.active and self.in_use:
            # A pause: nothing uses the light of the step now (issue #642). Without a pause,
            # ``WatchLight.poll`` ends it.
            self.core.light.end_step("calibration", "the focus step ended.")

    def _set_focus(self, command: cmd.SetFocusStep) -> None:
        if command.active == self.focus:
            return
        held = self.holds_gate
        self.focus = command.active
        self._focus_no += 1
        self._focus_images.clear()
        self._focus_seen_ns = self.core.clock.now_ns()
        self._focus_text = None
        if command.active:
            board: BoardSpec = command.board if command.board is not None else DEFAULT_BOARD
            self._meters = {c: FocusMeter(board) for c in CAMERA_IDS}
        self._gate(held)
        self._emit_focus({}, "" if command.active else "The focus step ended.")

    def _emit_focus(self, readings: dict[CameraId, Any], text: str) -> None:
        self._focus_text = text
        self.core.emit(out.FocusEvent(self.core.clock.now_ns(), self.focus, dict(readings), text))

    def _poll_focus(self, now: int) -> None:
        if now - self._focus_seen_ns < FOCUS_QUIET_NS:
            return
        modes = self.core.session_camera_modes
        text = NO_WATCH_LIGHT
        if self.core.light.has("calibration"):
            text = self.core.light.text  # the light operates in the trigger mode too
        elif any(modes.get(c) != "stream" for c in CAMERA_IDS):
            text = NEEDS_STREAM
        if text != self._focus_text:
            self._emit_focus({}, text)

    def on_lit_watch_images(self, images: tuple[tuple[CameraId, int, Any], ...]) -> None:
        """The stream frames with the light of a watch flash (``Core.on_lit_watch_images``)."""
        if not self.focus and self.phase not in _CYCLE:
            return
        now = self.core.clock.now_ns()
        for camera, t_ns, image in images:
            if camera in CAMERA_IDS and isinstance(image, np.ndarray) and image.ndim == 2:
                if self.focus:
                    self._focus_images[camera] = image
                    self._focus_seen_ns = now
                else:
                    self._live_images[camera] = (t_ns, image)
                    self._compare_light(camera, t_ns, image)
                    self._live_last[camera] = (t_ns, now)
                    self._live_quiet.discard(camera)
        if self.focus:
            self._measure_focus()

    def _compare_light(self, camera: CameraId, t_ns: int, image: np.ndarray) -> None:
        """One time at the start of the pictures: a warning if one camera has much less light than
        the other one for the same watch flashes. The pictures go on. A person holds the board
        already, and each camera has another part of it: ``board_pair``."""
        if self._light_warning is not None:
            return
        self._level[camera] = (t_ns, board_level(image))
        if len(self._level) < 2:
            return
        (t_a, level_a), (t_b, level_b) = self._level["a"], self._level["b"]
        if abs(t_a - t_b) >= SAME_FLASH_NS:
            return
        self._level.clear()  # one pair for each flash
        pair = board_pair(level_a, level_b)
        if pair is None:
            return
        self._level_pairs.append(pair)
        if len(self._level_pairs) < LIGHT_PAIRS:
            return
        levels = [list(x) for x in zip(*self._level_pairs, strict=True)]
        self._light_warning = (
            light_warning(levels[0], levels[1], settings=self.core._camera_settings, board=True)
            or ""
        )
        if self._light_warning:
            self.core.warn("calibration", self._light_warning)
            self._emit()

    # ------------------------------------------------------------------ the automatic picture

    @property
    def _by_still(self) -> bool:
        """The mode "still". Not after a fault of the live view: the clock goes on."""
        command = self._command
        fault = self._live_fault_no == self._live_no
        return command is not None and command.trigger == "still" and not fault

    @property
    def _shown_target(self) -> BoardTarget | None:
        """The target of ``BoardCaptureEvent``."""
        now = self._by_still and self.phase in _CYCLE and self.phase != "picture"
        return self._target if now and not self._checking else None

    @property
    def _in_target(self) -> bool:
        return self._target is not None and self._sights[self._target.camera].in_target is True

    def _aim(self, tried: bool = False) -> None:
        """The next target. ``tried``: a pose was for the target of now. If the guidance still wants
        this target, it goes to the end."""
        capture, old = self._capture, self._target
        self._target = None
        if capture is None or not self._by_still or capture.start_again:
            return
        sizes = {c: (s.width_px, s.height_px) for c, s in self._sizes.items()}
        found = targets(
            capture.guidance,
            capture.board,
            sizes,
            tuple(capture.pictures),
            capture.settings.mechanical_baseline_m or DEFAULT_BASELINE_M,
            capture.guide.camera_height_m,
        )
        if tried and old is not None:
            self._tried = [k for k in self._tried if k != old.key] + [old.key]
        new = next_target(found, self._target_no + 1, self._tried)
        if (
            new is not None
            and old is not None
            and dataclasses.replace(new, number=old.number) == old
        ):
            new = old
        if new is not None and new is not old:
            self._target_no += 1
        self._target = new

    def _aim_or_clock(self, tried: bool = False) -> None:
        """``_aim``. After an error the clock takes the pictures. The caller sends the event."""
        try:
            self._aim(tried)
        except Exception as exc:
            log.exception("calibration: the next target of the board")
            self._live_fault(f"{type(exc).__name__}: {exc}")

    def _fresh(self, sight: BoardSight, now: int) -> bool:
        return sight.found and sight.t_ns is not None and now - sight.t_ns <= RESULT_AGE_NS

    def _forget_sights(self, now: int) -> None:
        """The pictures until now do not count for the next automatic picture."""
        self._sights_from_ns = now
        self._sights.clear()
        self._still.clear()
        self._waits = ("board", "")

    def _live_results(self, sights: dict[str, BoardSight]) -> dict[str, BoardSight]:
        """New results of the live view, in the mode "still": the same ones with the fields of the
        target."""
        for camera, sight in sights.items():
            if sight.found and (sight.t_ns or 0) <= self._sights_from_ns:
                continue  # from before the end of the last pose
            self._still.add(camera, sight)
            self._sights[camera] = self._with_target(camera, sight)
        self._waits = self._judge()
        return {c: self._sights.get(c, s) for c, s in sights.items()}

    def _with_target(self, camera: str, sight: BoardSight) -> BoardSight:
        target = self._target
        if target is None:
            codes: tuple[str, ...] = ()
        elif camera == target.camera:
            if sight.found and (sight.width_px, sight.height_px) != (
                target.width_px,
                target.height_px,
            ):
                self._sizes[camera] = sight
                self._aim()
                self._emit()
                return self._with_target(camera, sight)
            codes = changes(target, sight, DEFAULT_SETTINGS.grid)
        else:
            codes = () if sight.found else ("show",)
        is_target = target is not None and camera == target.camera
        return dataclasses.replace(
            sight,
            in_target=not codes if is_target else None,
            still=self._still.still_ns(camera) > 0,
            change=codes,
            change_text=change_text(codes),
        )

    def _judge(self) -> tuple[out.BoardWaits, str]:
        """What the automatic picture waits for, without the time and the limit."""
        capture = self._capture
        for c in CAMERA_IDS:
            sight = self._sights.get(c)
            if sight is None or not sight.found or sight.reason is not None:
                why = "no picture of the board yet" if sight is None else sight.text
                return "board", f"Camera {c.upper()}: {why}."
        if capture is None or common_corners(self._sights) < DEFAULT_SETTINGS.min_pair_corners:
            return "board", "The two cameras do not show the same part of the board."
        still_ns = min(self._still.still_ns(c) for c in CAMERA_IDS)
        target = self._target
        if target is None or not self._in_target:
            wanted: tuple[out.BoardWaits, str] = (
                "target",
                "" if target is None else self._sights[target.camera].change_text,
            )
            if still_ns < OTHER_STILL_S * S_NS:
                return wanted
        elif not still_ns:
            return "still", "Hold the board still."
        else:
            wanted = "same", "An earlier picture was at this place. Move the board."
        live = live_picture(self._sights, capture.board)
        limit_px = capture.guide.duplicate_px
        if self._place and not moved(self._place, live, limit_px):
            return wanted
        if not is_new(live, tuple(capture.pictures), capture.board):
            return wanted
        return "now", "Hold the board still."

    def _auto_goes(self, now: int) -> bool:
        """The automatic picture starts now (module text). The caller examined the arm, the cameras
        and the phase of the cycle."""
        return (
            self.phase == "move"
            and self._by_still
            and not self._checking
            and not self._live_busy
            and self._burst_on
            and self._waits[0] == "now"
            and self._time_passed(now)
            and all(self._fresh(self._sights[c], now) for c in CAMERA_IDS)
        )

    def _time_passed(self, now: int) -> bool:
        return self._pose_ns is None or now - self._pose_ns >= AUTO_MIN_S * S_NS

    def _emit_live(self, now: int, sights: dict[str, BoardSight]) -> None:
        if not self._by_still:
            self.core.emit(out.BoardLiveEvent(now, sights))
            return
        try:
            sights = self._live_results(sights)
        except Exception as exc:
            log.exception("calibration: the target of the board")
            self._live_stopped(f"{type(exc).__name__}: {exc}")
            return
        waits, text = self._waits
        if self.phase == "wait":
            waits, text = "limit", WAIT_TEXT
        elif waits == "now" and (self.phase == "start" or not self._time_passed(now)):
            waits, text = "time", "The app takes the picture soon. Hold the board still."
        number = None if self._target is None else self._target.number
        self.core.emit(out.BoardLiveEvent(now, sights, number, waits, text))

    # ------------------------------------------------------------------ the live view

    def _live_begin(self) -> None:
        """A cycle starts or continues. A job of before is not for it."""
        self._live_no += 1
        self._live_quiet.clear()
        now = self.core.clock.now_ns()
        self._level.clear()
        self._level_pairs.clear()
        self._light_warning = None
        self._live_last = {c: (None, now) for c in CAMERA_IDS}
        self._target = None
        self._forget_sights(now)

    def _live_step(self, now: int) -> None:
        """The next job of the live view, and the cameras without light (module text)."""
        if self.phase not in _CYCLE or self._live_fault_no == self._live_no:
            return
        dark: dict[str, BoardSight] = {}
        for camera, (t_ns, came_ns) in self._live_last.items():
            if camera not in self._live_quiet and now - came_ns >= LIVE_QUIET_NS:
                self._live_quiet.add(camera)
                self._live_images.pop(camera, None)  # too old for a live view
                dark[camera] = no_picture(t_ns)
        if dark:
            self._emit_live(now, dark)
        if (
            self._live_busy
            or self._checking
            or self.phase == "picture"
            or not self._live_images
            or now - self._live_job_ns < LIVE_PERIOD_NS
            or self._capture is None
        ):
            return
        images, self._live_images = self._live_images, {}
        board, far = self._capture.board, self._by_still
        self._live_busy, self._live_job_ns = True, now
        self.core._calibration_jobs.submit(
            TAG_BOARD_LIVE,
            lambda: {
                c: board_sight(image, board, t_ns, far_corners=far)
                for c, (t_ns, image) in images.items()
            },
            number=self._live_no,
        )

    def _on_live(self, done: JobDone) -> None:
        self._live_busy = False
        if self.core.ending or self.phase not in _CYCLE:
            return
        if done.data.get("number") != self._live_no:
            return
        if done.error is not None:
            log.error("calibration: the live view failed: %s", done.error)
            self._live_stopped(str(done.error))
            return
        # An event told already that a camera of ``_live_quiet`` gives no light: no older picture.
        found: dict[str, BoardSight] = done.result
        sights = {c: s for c, s in found.items() if c not in self._live_quiet}
        if sights:
            self._emit_live(self.core.clock.now_ns(), sights)

    def _live_stopped(self, error: str) -> None:
        """No live view until the next start. The clock takes the pictures, also in the mode
        "still"."""
        by_still = self._by_still
        self._live_fault(error)
        if by_still:
            self._emit()

    def _live_fault(self, error: str) -> None:
        """``_live_stopped`` without its event."""
        by_still = self._by_still
        self._live_fault_no = self._live_no
        self._target = None
        goes_on = "The pictures go on" + (" by the clock." if by_still else ".")
        text = f"The live view of the board stopped ({error}). {goes_on}"
        self.core.warn("calibration", text)
        if by_still and self.phase == "move":
            now = self.core.clock.now_ns()
            self._text = self._move_text()
            self._deadline_ns = now + round(self._move_s(now) * S_NS)

    def _measure_focus(self) -> None:
        """One job at a time, with the newest image of each camera."""
        if self._focus_busy or not self._focus_images:
            return
        images, self._focus_images = self._focus_images, {}
        meters, number = self._meters, self._focus_no
        self._focus_busy = True
        self.core._calibration_jobs.submit(
            TAG_BOARD_FOCUS,
            lambda: {c: meters[c].add(image) for c, image in images.items()},
            number=number,
        )

    def _on_focus(self, done: JobDone) -> None:
        self._focus_busy = False
        if not self.focus:
            return
        if done.data.get("number") == self._focus_no:
            if done.error is not None:
                log.error("calibration: the focus measurement failed: %s", done.error)
                why = f"the focus measurement stopped ({done.error})."
                self.core.light.end_step("calibration", why)
            else:
                self._emit_focus(done.result, "")
        self._measure_focus()


def _sizes_text(board: BoardSpec) -> str:
    return (
        f"All the pictures use the new sizes of the board: square {board.square_m * 1000:.3f} mm, "
        f"marker {board.marker_m * 1000:.3f} mm."
    )


def _spacing_text(spacing_m: float) -> str:
    return f"All the pictures use the new expected camera spacing: {spacing_m * 1000:.1f} mm."


def _spacing_reason(spacing_m: float | None) -> str:
    """Why the core does not accept this expected distance between the cameras (empty: it does)."""
    if spacing_m is None or SPACING_MIN_M <= spacing_m <= SPACING_MAX_M:
        return ""
    low, high = SPACING_MIN_M * 1000, SPACING_MAX_M * 1000
    return f"The camera spacing must be {low:.0f} mm to {high:.0f} mm."


def _height_text(height_m: float) -> str:
    value = f"{height_m * 1000:.0f} mm" if height_m else "not known"
    return f"All the pictures use the new height of the cameras above the mat: {value}."


def _height_reason(height_m: float | None) -> str:
    """Why the core does not accept this height of the cameras above the mat (empty: it does)."""
    if height_m is None or height_m == 0 or HEIGHT_MIN_M <= height_m <= HEIGHT_MAX_M:
        return ""
    low, high = HEIGHT_MIN_M * 1000, HEIGHT_MAX_M * 1000
    return (
        f"The height of the cameras above the mat must be {low:.0f} mm to {high:.0f} mm, or empty "
        "(not known)."
    )


_DEFAULT = cmd.StartBoardCapture()
