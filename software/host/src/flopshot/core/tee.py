"""The tee watcher flow of the core (issues #53 and #54, contract section 3). Qt-free.

The parts:

- **Settings.** ``SetTeeWatch`` gives the session settings (on or off, the zones, the still
  time, the watch flashes). The core saves them in session.json (``settings.tee_watch``) and
  configures the detector. The firmware settings (protocol 3) change only in IDLE: the core
  sends them in IDLE (after the stop of the session start, after a restart, after a change)
  and again in each arm job before the arm command (``arm_prep``), in the order of the
  contract. The firmware can wait up to 2.5 s before the ack of a watch ``set`` (just after a
  ``stop``): the core waits ``TEE_ACK_S``. If a ``set`` fails, a last ``get`` must show the
  complete "on" or the complete "off" settings; else the arm command does not go
  (``ArmNotSent``): the user pushes R again.
- **Watch frames (trigger mode).** The ``watch`` records give the schedule: frame i at
  ``start_us + i x period_us``. The core takes each frame of a camera ring whose time is in a
  watch run, gives it the index and the light (lit: ``i mod flash_div = 0``), and feeds it to
  the detector. The index uses the phase of all frames of the run (``watch_phase``: the median
  of the frame times modulo the period, with the clock relation of now) and the camera delay
  (measured with the shot records, kept in session.json for the next session) for the whole
  periods. Before the health check gives "Watch flash not seen", it tests the other indices:
  if the frames that the core called unlit are the bright ones, it corrects the index. The
  core takes the frames from the rings: a watch frame never goes into a shot record and never
  becomes an orphan frame. This also applies when the start record was lost (``tee_lost``).
- **Watch flashes in stream mode** (issue #527). The cameras ignore the trigger of the watch
  frames, but the watch flashes light the stream frames. The core gives the detector job all the
  frames of one watch flash (a window from the flash to the next one); the job finds the lit
  frame by its light (``tee_light``) and feeds it with ``lit`` True, and the dark frame before it
  with ``lit`` False. A window without a lit frame (the flash was between two exposures) feeds
  only a dark frame. No index and no camera delay are necessary. The gate, the gone check, the
  presence check and the movement check are the same as in trigger mode.
- **Stream mode without watch flashes** ("raw stream": the user switched them off). No watch
  frames from the firmware. The core feeds the newest stream frame of each camera (at most 20
  each second) with ``lit`` None.
- **The gate.** When the status is "placed" (the ball is in the zone and still, a status of
  this arm), the core asks the arm manager for ``ball present`` (only for the app's normal
  arm). In a raw stream it asks for ``ball absent`` when the ball left the tee for 0.5 s
  (``LEFT_STATES``: not "moving"; a status older than 0.5 s is "stale"), or when the status
  is "moving" for more than 3 s (``MOVING_ABSENT_S``: a ball that a hand took away, or a
  round object that moves in the zone, final check finding F2).
  The ``state`` records give the gate and the watch. A ``state`` record with the gate "open"
  shows the gate as open (the triggers are live), but the core does its work of the gate
  opening only after the ok ack (not after a shot record that came first). No ack (time-out,
  lost link): ``ball absent`` and the gate is not known (shown as open) until a ``state``
  record, a ``watch`` record (R13) or the ack of ``ball absent``. A failed ``ball absent``
  goes again after 1 s, and at once at the link ready.
- **Health check** (with watch flashes): after the first 2 s of a run, if the
  lit frames of each camera with a zone show strobe light in less than 20 % of the last 2 s,
  or no watch frames come for 1 s while the firmware counts frames: ``stop`` and a
  ``TeeWatchProblem`` (the user must push R again; no fault window, issue #560). In stream
  mode the share is that of the windows with a lit frame.
- **A lost start record** (issue #594): without it there is no run, thus the health check does not
  operate and the gate cannot open again. When this state goes on for ``START_LOST_STOP_S`` with
  the link up, the same ``stop`` and ``TeeWatchProblem`` (``_check_start_lost``).
- **After a shot.** At the gate opening (the ok ack of ``ball present``) the core resets
  the detector and keeps the status. A shot with the gate open gets the object ``tee`` in
  shot.json (``gone`` null). After the lock-out the first 0.5 s of frames go to the
  detector (only frames after the shot: the shot start resets the detector in trigger
  mode), then ``gone(before)``; the complete object goes into labels.json (the label
  update of the storage writer: shot.json is never written again). A ball that is still
  there gives the automatic false-trigger report (history source "auto"; key F or undo
  removes it), but only if the record had no false-trigger report.
- **The frames at the gate opening.** A shot can start a few ms after the last watch frame.
  The frames of a run that ``ball present`` closed, from a quarter period before the last
  watch frame of the schedule, stay in the rings until the ``shot`` record (the frames near
  a camera trigger of the shot stay for the shot) or until ``radar_post_ms`` +
  ``lockout_ms`` + 0.5 s (then they are watch frames).
- **Blocked triggers** (issue #559): the ``watch`` records count the triggers that the closed
  gate blocked. The core gives a ``TriggerBlocked`` for the new ones (``core/blocked.py``). This
  changes nothing in the gate, the arm or the tee watcher.
- **The setup light** (issue #557, ``core/watch_light.py``): an arm with the same firmware settings,
  only as light for the setup. It needs no tee zone. The tee watcher does not operate in it
  (``active`` False): the detector gets no frames, the gate stays closed. The frames with the light
  of a watch flash go to ``Core.on_lit_watch_images``.
- **No detector while the pictures of a calibration run** (issue #675, owner decision of 1 January
  2027): the cycle of the pictures of the board, the focus step, and the calibration frames in
  work (``_pictures_run``). There is no status then (``_sync_detector``). Only the frames with the
  light of a watch flash are decoded, for ``Core.on_lit_watch_images``. The health check goes on: in
  stream mode it needs only the windows, in trigger mode the detector measures only the light
  (``TeeWatcherLike.light``). The detector still runs for a gate that is open (it can close it), for
  a ``ball present`` on its way (the gate opening keeps the status) and for a gone check that is not
  complete. When the pictures stop, it starts again as at a new arm: a reset, and only a status of a
  frame after that can open the gate. This is before the release of the gate in a pause, in the
  calculation, with the result and in the state "session calibration" without frames: the gate stays
  closed (``Core.tee_may_open``), and at the release it can open at once. The release itself
  changes nothing in a detector that runs.
- **Each arm** starts with a cleared status and a reset detector (the still time too).

The detector runs in its own job thread (``tee_jobs``): the core thread does no image work.
All calls of the detector go through that one thread, in order.

The arm rules of design section 9.1 do not change: the tee watcher never arms, and a doubt
still shows as armed. The core sends ``stop`` for the health check; ``stop`` always goes.
"""

from __future__ import annotations

import dataclasses
import logging
import math
import statistics
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np

from flopshot.cameras.frame_times import CLOCK_PLACE_NS, clocked, light_from
from flopshot.cameras.interface import CAMERA_IDS, CameraId, CameraMode, Frame
from flopshot.cameras.rotation import zone_rotation_text
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.arm import NOT_SENT_ERRORS, TAG_GATE_CLOSE, TAG_GATE_OPEN, ArmNotSent
from flopshot.core.ball_pictures import BallPictures
from flopshot.core.blocked import TRIG_GATE_TEXT, BlockedTriggers, Moment
from flopshot.core.frame_pictures import grey_picture, mean_level
from flopshot.core.jobs import JobDone, JobRunner, Jobs
from flopshot.core.safety import SafeLink, SettingsLock
from flopshot.core.tee_fw import (
    BALL_HOLD_S,
    CAMERA_SYNC,
    OLD_FIRMWARE,
    STREAM_SYNC_TEXT,
    TEE_ACK_S,
    TEE_SETTINGS,
    WATCH_HZ,
    TeePrep,
    TeeWant,
    apply_firmware_settings,
    firmware_plan,
)
from flopshot.core.tee_light import brightest_level, lit_frame
from flopshot.core.tee_lost import LOST_TEXT, LostStarts
from flopshot.core.tee_phase import (
    best_shift,
    camera_delay,
    shift_noise,
    watch_phase,
    zone_mean,
)
from flopshot.core.watch_light import LightFinder
from flopshot.link.client import Reply
from flopshot.link.protocol import Shot, State, Watch
from flopshot.storage import labels as lab
from flopshot.storage.model import Labels, ShotRecord, TeeInfo
from flopshot.storage.tee import (
    DelaySource,
    camera_delay_candidates,
    read_camera_delay_sources,
    read_camera_delays,
    read_tee_settings,
    with_camera_delays,
    with_tee_settings,
)
from flopshot.teewatch.limits import checked_config, checked_rotation, checked_size
from flopshot.teewatch.types import (
    GoneResult,
    TeeState,
    TeeStatus,
    TeeView,
    TeeWatchConfig,
    TeeWatcherLike,
)

if TYPE_CHECKING:
    from flopshot.core.core import Core

log = logging.getLogger(__name__)

S_NS = 1_000_000_000
MS_NS = 1_000_000
#: The settings that the jobs of the firmware settings send.
FW_SETTINGS = frozenset({*TEE_SETTINGS, CAMERA_SYNC})

# --- Time values (first values: the real setup tunes them) -------------------------------
#: The gone check uses the first 0.5 s of frames after the lock-out.
GONE_FRAMES_S = 0.5
#: The gone check runs also with fewer frames when this time after its start has passed.
GONE_MAX_WAIT_S = 2.0
#: Raw stream: the gone check starts at the latest this time after the end of the lock-out
#: (from the shot record) if no ``state`` record told it.
GONE_STREAM_LATE_S = 1.0
#: Health check: no check in the first 2 s of a run; the lit frames of the last 2 s; a problem
#: when less than this share of them shows strobe light on each camera with a zone; 1 s
#: without a watch frame while the firmware counts frames.
HEALTH_GRACE_S = 2.0
HEALTH_DARK_S = 2.0
HEALTH_MIN_SEEN = 0.2
HEALTH_NO_FRAMES_S = 1.0
#: Raw stream: at most 20 frames each second for each camera.
STREAM_FEED_HZ = 20.0
#: Raw stream: ``ball absent`` when the ball left the tee (``LEFT_STATES``) for this time.
ABSENT_AFTER_S = 0.5
#: The states that show that the ball left the tee (review N1 and X8): not "moving" (a club
#: at address or the takeaway can make the ball "moving" for a moment; the ball is there).
#: A status older than ``STATUS_FRESH_S`` is "stale" (review X3).
LEFT_STATES = frozenset({"no_ball", "outside", "several", "dark", "stale", "off"})
#: Raw stream: ``ball absent`` also when the status is "moving" for more than this time
#: (final check finding F2). A club at address or the takeaway keeps a still ball "placed"
#: (the keep rule of the detector); a "moving" status for this long is not a ball on the tee
#: (for example a ball in a hand that waves, or a ball that a child rolls about).
MOVING_ABSENT_S = 3.0
#: A ``ball absent`` that failed goes again after this time (while the gate can be open).
ABSENT_RETRY_S = 1.0
#: The firmware settings in IDLE that failed go again after this time (review N9).
IDLE_RETRY_S = 5.0
#: Feeds dropped (a slow detector) for this time while the health check is due: a problem.
DROPPED_FAULT_S = 2.0
#: While the whole periods of the camera delay are not known, the end of a run waits for
#: frames up to this many periods later (review N6; the real delays are 0.5 to 2.6 periods).
UNKNOWN_DELAY_MAX_PERIODS = 3
#: The index test: the brightness difference of the best index class must be this many
#: times its noise (the standard error), and at least ``INDEX_MIN_LEVELS`` (review N16).
INDEX_NOISE_FACTOR = 4.0
INDEX_MIN_LEVELS = 0.5
#: Watch flashes in stream mode: the frames before a window that are only neighbours of its first
#: frame; an older window is dropped (the app stood still, and the rings keep the frames for 2 s
#: only); the lit frames that tell where the light is in the next window.
WINDOW_BEFORE_NS = 60 * MS_NS
WINDOW_MAX_AGE_NS = 2 * S_NS
WINDOW_PLACES = 9
#: TeeEvent: at most 10 each second.
EVENT_MIN_S = 0.1
#: A status older than this does not count for ``ball present``.
STATUS_FRESH_S = 0.5
#: After a refused ``ball present``: wait this time before the next one.
PRESENT_RETRY_S = 1.0
#: The camera services permit the rate of the watch frames this long after the last one: they
#: count the frames of one second.
RATE_STAYS_S = 2.0
#: The detector thread can fall behind: at most this many feed jobs wait; more frames are
#: dropped (taken from the ring, not fed).
MAX_FEEDS_OUT = 8
#: The frames of a run that ``ball present`` closed wait for the shot record this time after
#: ``radar_post_ms`` + ``lockout_ms`` (then they are watch frames; review N15).
HOLD_AFTER_POST_S = 0.5
#: ``radar_post_ms`` and ``lockout_ms`` if the settings do not give them (firmware defaults).
DEFAULT_RADAR_POST_MS = 100
DEFAULT_LOCKOUT_MS = 500
#: The shot records give the camera delay (frame time minus camera trigger): their median.
DELAY_SAMPLES = 10
#: session.json gets the camera delay again when it changes by this much (ms).
DELAY_WRITE_MS = 0.5
#: The phase of a run: the frame times of the last frames of each camera.
PHASE_FRAMES = 64
#: Watch frames without their ``watch`` start record for this time: the record was lost. The
#: firmware sends the start record directly after the ``state`` record, and a tick record each
#: second after it (controller-link.md, 8.5 and 8.6). Thus after 1.5 tick periods the first tick
#: record was due too: a start record that is only late does not give the text.
START_LOST_S = 1.5
#: The same state for this time, and a tick record came in it: the app sends ``stop`` (issue #594).
#: The records come in their order, thus no start record of this run can come after its tick
#: record. The time is that of the health check for "No watch frames": 2 s and 1 s.
START_LOST_STOP_S = HEALTH_GRACE_S + HEALTH_NO_FRAMES_S
#: The same without a tick record. The link possibly stands still, and the start record is only
#: late. The link client finds a controller that does not answer in 19 s or less (link/client.py,
#: ``CLOCK_TIMEOUT_S``). After this time with the link up, the controller answered after the start
#: record was due: the record was lost.
START_LOST_NO_TICK_S = 20.0
#: Keep the recent runs (the frames that leave the rings late are still found).
KEEP_RUNS = 16

#: The reason of a blocked trigger for each state of the detector.
_STATE_REASONS: dict[TeeState, out.BlockReason] = {
    "placed": "just_placed",
    "no_ball": "no_ball",
    "outside": "outside",
    "moving": "moving",
    "several": "several",
    "dark": "dark",
    "stale": "no_frames",
    "off": "not_watched",
}

NOT_AVAILABLE = "Tee watcher not available"
FLASH_NOT_SEEN = "Watch flash not seen"
NO_WATCH_FRAMES = "No watch frames"
START_LOST = "The start of the watch frames was lost. Push Stop, then R."
#: The problem after the ``stop`` for it. The tee indicator looks for "No watch frames".
START_LOST_PROBLEM = f"{NO_WATCH_FRAMES} (the start of the watch frames was lost)"
SWITCHED_OFF = "The tee watcher was switched off. Push R to arm again."
LIGHT_ONLY = "The watch flashes are only light for the setup. The ball gate stays closed."
MIXED_MODES = (
    "The tee watcher needs the cameras with a zone in one mode (all trigger or all stream)."
)


# ========================================================================== pure parts


def frame_image(frame: Frame) -> np.ndarray | None:
    """The frame as an 8-bit grey array (a JPEG frame is decoded). None if it cannot be."""
    return grey_picture(frame.payload)


def make_tee_watcher() -> TeeWatcherLike:
    """The detector of ``flopshot.teewatch`` (the detector agent). Imported here, not at the
    top, so that the core works before the detector exists. Raises if it is not there."""
    from flopshot import teewatch

    cls = getattr(teewatch, "TeeWatcher", None)
    if cls is None:
        raise ImportError("flopshot.teewatch has no TeeWatcher")
    return cls()  # type: ignore[no-any-return]


# ========================================================================== state parts


@dataclass(slots=True)
class WatchRun:
    """The watch frames between one ``watch`` start and its end."""

    boot_id: int | None
    start_us: int
    period_us: int
    flash_div: int
    created_ns: int
    stop_ns: int | None = None  # app time of the first sign of the end
    #: ``ball present`` ended the run: the frames at the end wait for the shot record.
    hold: bool = False
    hold_until_ns: int | None = None
    resolved: bool = False
    #: After the shot record: from this time on, the frames of a camera are for the shot.
    split_ns: dict[CameraId, int] = field(default_factory=dict)
    cursor: dict[CameraId, int] = field(default_factory=dict)
    last_ns: dict[CameraId, int] = field(default_factory=dict)
    #: The first frame time of each camera in this run (review N6).
    first_ns: dict[CameraId, int] = field(default_factory=dict)
    #: The recent frame times of each camera (the phase).
    times: dict[CameraId, deque[int]] = field(default_factory=dict)
    #: The last camera delay of each camera in this run (ns).
    delay: dict[CameraId, float] = field(default_factory=dict)
    #: The index correction of the index test (a shift of whole frames).
    shift: dict[CameraId, int] = field(default_factory=dict)
    #: The recent frames of each camera for the index test: (time ns, zone mean).
    means: dict[CameraId, deque[tuple[int, float]]] = field(default_factory=dict)
    #: The recent lit views of each camera for the health check: (time s, strobe light seen).
    seen: dict[CameraId, deque[tuple[float, bool]]] = field(default_factory=dict)
    #: The health check judges the views from this time (s): the grace, an index fix, or an arm
    #: after a problem of this run (``_judge_again``).
    judge_from_s: float | None = None
    #: Stream mode: the next window (one for each watch flash).
    window: int = 0
    fw_frames: int = 0
    faulted: bool = False
    done: bool = False  # closed, and its last frames are in

    @property
    def period_ns(self) -> int:
        return self.period_us * 1000

    @property
    def lit(self) -> bool:
        return self.flash_div > 0


@dataclass(slots=True)
class GoneCheck:
    """The check after one shot (contract section 3)."""

    number: int
    before: TeeStatus | None
    raw: bool  # a stream without watch flashes (else the check uses the watch frames)
    boot_id: int | None
    #: Raw stream: the estimated end of the lock-out (app time, from the shot record).
    earliest_ns: int | None = None
    start_ns: int | None = None  # the first frame time that counts
    started_at_ns: int | None = None  # app time when the check started
    submitted: bool = False
    #: Frames before this time (the shot trigger) never count (review X4).
    after_ns: int = 0


@dataclass(frozen=True, slots=True)
class FeedResult:
    views: tuple[TeeView, ...]
    status: TeeStatus | None
    run_id: int | None
    epoch: int = 0
    #: (camera, frame time ns, zone mean) of each frame (the index test).
    means: tuple[tuple[CameraId, int, float | None], ...] = ()
    #: Latest decoded image per camera when watch illumination was active.
    lit_images: tuple[tuple[CameraId, int, Any], ...] = ()
    #: Stream mode: (camera, start of the window ns, a lit frame was in it).
    windows: tuple[tuple[CameraId, int, bool], ...] = ()
    #: (camera, time of the watch flash ns, mean level of its lit frame, True), or the level of the
    #: brightest frame and False when no frame has its light (issue #680).
    levels: tuple[tuple[CameraId, int, float, bool], ...] = ()


@dataclass(frozen=True, slots=True)
class _Item:
    camera: CameraId
    frame: Frame
    lit: bool | None
    #: Stream mode with watch flashes: all the frames of one watch flash and some before them
    #: (``frame``: the last one), and the start of the window.
    window: tuple[Frame, ...] = ()
    start_ns: int = 0


TAG_FEED = "tee_feed"
TAG_RESET = "tee_reset"
TAG_GONE = "tee_gone"
TAG_CONFIG = "tee_config"
TAG_SETTINGS = "tee_settings"
TAG_LIGHT = "tee_light"
TEE_TAGS = frozenset({TAG_FEED, TAG_RESET, TAG_GONE, TAG_CONFIG, TAG_LIGHT})

WatcherFactory = Callable[[], TeeWatcherLike]


#: The messages of the kept tee zones at the start of a session (issue #555).
KEPT_ZONES_TEXT = (
    "The app kept the tee zones of the last session. Check the circle in the pictures of the "
    "page Tee zones."
)
KEPT_ZONE_WAITS_TEXT = (
    "The kept tee zone of camera {camera} is not used for this arm: the camera is not connected. "
    "The app examines the zone when the camera connects."
)
KEPT_ZONE_NEXT_ARM_TEXT = "The kept tee zone of camera {camera} is used from the next arm."
KEPT_CAMERA_UNKNOWN_TEXT = (
    "Camera {camera} does not tell its rotation or its image size. Its kept tee zone is not used. "
    "Examine the zone on the page Tee zones, then push Save tee zones."
)
KEPT_ZONE_SIZE_TEXT = (
    "The kept tee zone of camera {camera} is for {saved} images, but the camera now gives {now} "
    "images. The zone is not used. Set the zone again on the page Tee zones, then push Save tee "
    "zones."
)
KEPT_ZONE_UNKNOWN_TEXT = (
    "The kept tee zone of camera {camera} has no saved rotation or no saved image size. The zone "
    "is not used. Examine the zone on the page Tee zones, then push Save tee zones."
)


class TeeManager:
    """The tee watcher flow. Runs in the core thread (no locks); see the module text."""

    def __init__(
        self,
        core: Core,
        *,
        factory: WatcherFactory | None = None,
        jobs: Jobs | None = None,
    ) -> None:
        self.core = core
        self._factory = factory or make_tee_watcher
        self._jobs: Jobs | None = jobs
        self.enabled = False  # the session setting
        #: The settings as the user saved them. ``config``: the settings in use, without the
        #: zones that the core does not use (``_usable``).
        #: ``kept``: the settings came from an earlier session at the start (``apply_kept``) and
        #: no ``SetTeeWatch`` of this session replaced them (issue #555).
        self.kept = False
        #: The kept zones that nobody examined in this session, and the result of their check:
        #: None (the zone waits: its camera did not connect in this session), "" (good) or the
        #: problem in words. The core uses only a zone with the result "" (``_usable``).
        self._kept_zones: dict[CameraId, str | None] = {}
        #: The good kept zones that wait for the end of the arm (``on_camera_connected``).
        self._late_zones: set[CameraId] = set()
        self._settings_written = False  # session.json has settings of ``_write_settings``
        self.saved_config = TeeWatchConfig()
        self.config = TeeWatchConfig()
        self._zone_warned: set[str] = set()
        self.watcher: TeeWatcherLike | None = None
        self.unavailable = ""  # the reason if the detector is not there
        self._configured: TeeWatchConfig | None = None

        # The arm: the result of the firmware settings of the arm (None: not prepared).
        self.arm_prep: TeePrep | None = None
        self.idle_prep: TeePrep | None = None
        self._light_job = False  # the last arm job from IDLE was for the setup light
        self._light_settings = False  # the controller possibly has the settings of that job
        self._light_finder = LightFinder()  # only the detector thread
        #: The app sent ``camera_sync`` in this session (the controller possibly has it).
        self.sync_sent = False
        self._idle_key: tuple[Any, ...] | None = None
        self._idle_retry_ns: int | None = None  # a failed IDLE job goes again at this time
        #: Since the start of the last job for IDLE, an arm job sent all the settings that it needs.
        self._arm_sent_all = False
        self._settings_out = False
        #: TeeEvent.config only after a SetTeeWatch of this session or the settings of
        #: session.json (review N2): else the windows keep the remembered settings.
        self._config_known = False
        self._started_arm_no: int | None = None  # the arm session that the status is of
        # The settings in IDLE (link job thread) and before an arm (arm job thread) never run
        # at the same time: the order of the contract holds. One lock for the session. The arm job
        # holds it until its arm command went (``SettingsLock``, issue #614).
        self._fw_lock = core.settings_lock
        self._arm_no_seen = core.arm.arm_no

        # From the controller (protocol 3 ``state`` and ``watch`` records).
        self.gate: out.TeeGate | None = None  # as shown: "open" also before the ack
        #: The last armed ``state`` record of this arm shows no ball gate (a normal arm): the
        #: controller does not have ``ball_gate`` 1, also if the arm job set it (a restart).
        self.gate_missing = False
        self._gate_ok = False  # the ok ack of ``ball present`` for this opening
        self._gate_ok_ns = 0  # the time when the link client received that ack
        #: The end of the last arm, or the result of the settings of this arm: a tick record of
        #: before it is possibly of the arm before (``_tick_proves_watch``).
        self._arm_from_ns = 0
        self._gate_unknown = False  # no ack of ``ball present``: not known until a record
        # The link was lost in this arm and no new gate value came. For ``TeeEvent``
        # (``gate_known``) and ``_watch_proves_closed``: it does not stop the work of the tee
        # watcher.
        self._gate_old = False
        self._link_losses = 0  # the link losses seen
        self.watch = False
        #: The controller makes watch frames without a known start record since (``_no_start``).
        self._no_start_ns: int | None = None
        #: ``_check_start_lost`` counts its time from here, or from ``_no_start_ns`` if it is later.
        self._no_start_from_ns = 0
        self._no_start_tick = False  # a tick record came in this state: the start does not come
        self.runs: deque[WatchRun] = deque(maxlen=KEEP_RUNS)
        self._run_ids: dict[int, WatchRun] = {}
        #: The watch frames without a run (the start record was lost, issue #585).
        self._lost = LostStarts(self._lost_delay_ns)
        self._next_run_id = 0
        self._last_shot: Shot | None = None

        # The detector results.
        self.status: TeeStatus | None = None
        self.flash_ok: bool | None = None
        self._problem_text = FLASH_NOT_SEEN  # the problem while flash_ok is False
        self._epoch = 0  # one more at each end of an arm: older results do not count
        self._status_since_s: float | None = None  # a status for ball present from this time
        self._detector_off = False  # the pictures of a calibration run (``_sync_detector``)
        self._feeds_out = 0
        self._dropped = 0
        self._stream_fed: dict[CameraId, int] = {}
        #: The time from the start of the window to the lit frame (only the detector thread), for
        #: frames with only the time of arrival.
        self._places: dict[CameraId, deque[int]] = {
            "a": deque(maxlen=WINDOW_PLACES),
            "b": deque(maxlen=WINDOW_PLACES),
        }

        # The gate and the shot.
        self._present_refused_ns: int | None = None
        self._present_shots = 0  # the shots seen when the last 'ball present' was asked
        self._present_losses = 0  # the link losses seen at that time
        self._shots = 0  # the shot records seen (review X5)
        self._not_placed_since: float | None = None
        self._moving_since: float | None = None
        self._absent_sent = False
        self._absent_retry: tuple[int, str] | None = None  # (time, why) of a failed one
        self._drop_since_ns: int | None = None  # feeds dropped since (a slow detector)
        self._gate_before: TeeStatus | None = None
        self._gate_lit: bool | None = None
        self._ended_open_gate: tuple[TeeStatus | None, bool] | None = None
        self.gone: GoneCheck | None = None
        self._infos: dict[int, TeeInfo] = {}  # record number -> the object tee

        # The camera delay (frame time minus camera trigger): the shot records of this
        # session; the index test; session.json (also of an earlier session).
        self._delays: dict[CameraId, deque[int]] = {
            "a": deque(maxlen=DELAY_SAMPLES),
            "b": deque(maxlen=DELAY_SAMPLES),
        }
        self._learned: dict[CameraId, float] = {}
        self._stored: dict[CameraId, float] = {}  # ns; only the delays of a matching source
        #: The saved delays (ns) and their sources, the newest first, before the match with
        #: the camera (review N7).
        self._saved: dict[CameraId, list[tuple[float, DelaySource | None]]] = {}
        self._connected_once: set[CameraId] = set()
        self._written_ms: dict[CameraId, float] = {}
        self._sources: dict[CameraId, DelaySource] = {}
        self._trigger_hz: float | None = None

        # The triggers that the closed gate blocked (issue #559).
        self._blocked = BlockedTriggers()
        self._detectors_known = False  # the settings radar_enable and mic_enable of now
        self._detector_changes = 0  # changes of these settings on their way
        self._block_run: WatchRun | None = None  # the newest watch run of the ``start`` records

        # TeeEvent
        self._ball_pictures = BallPictures(core)
        self._event_key: tuple[Any, ...] | None = None
        self._event_ns: int | None = None
        self._event_dirty = False

    # ================================================================== state

    @property
    def proto3(self) -> bool:
        hello = self.core.hello
        return hello is not None and (hello.proto or 0) >= 3

    def _zone_modes(self) -> set[CameraMode]:
        cameras = self.zone_cameras() or CAMERA_IDS
        modes = self.core.session_camera_modes
        return {modes[c] for c in cameras if c in modes}

    def session_mode(self) -> CameraMode:
        return "stream" if self._zone_modes() == {"stream"} else "trigger"

    @property
    def raw_stream(self) -> bool:
        """The cameras are in stream mode and the strobe gives no watch flashes for this arm: the
        detector gets the frames as they are, and no watch frames exist."""
        if self.session_mode() != "stream":
            return False
        prep = self.arm_prep
        return not (prep.want.lit if prep is not None and prep.on else self.config.lit)

    def zone_cameras(self, config: TeeWatchConfig | None = None) -> tuple[CameraId, ...]:
        zones = (config or self.config).zones
        return tuple(c for c in CAMERA_IDS if c in zones)

    def want(self) -> TeeWant:
        """The firmware settings for the next arm (core thread)."""
        mode = self.session_mode()
        reason = self.session_reason()
        on = not reason
        return TeeWant(
            on, bool(self.config.lit) and on, mode, reason, self.core.boot_id, self.core.app_sync
        )

    def session_reason(self) -> str:
        """Why the tee watcher cannot operate with the session settings (empty: it can)."""
        if not self.enabled:
            return "The tee watcher is off."
        if self.unavailable:
            return self.unavailable
        if not self.zone_cameras():
            return self._no_zone_reason()
        if len(self._zone_modes()) > 1:
            return MIXED_MODES
        if self.core.hello is not None and not self.proto3:
            return OLD_FIRMWARE
        return ""

    def _no_zone_reason(self) -> str:
        """Why the core has no zone to use: also a kept zone that waits (issue #555)."""
        waits = [c.upper() for c, result in self._kept_zones.items() if result is None]
        if self._late_zones:
            return "The kept tee zone is used from the next arm."
        if waits:
            return (
                f"The kept tee zone of camera {' and '.join(waits)} is not used: the camera is "
                "not connected."
            )
        return "No tee zone: set a zone on the page Tee zones."

    @property
    def active(self) -> bool:
        """The tee watcher operates for the arm now (its firmware settings were done)."""
        prep = self.arm_prep
        return self._prepared and prep is not None and not prep.want.light

    @property
    def _prepared(self) -> bool:
        prep = self.arm_prep
        return prep is not None and prep.on and self.core.arm.controller == "armed"

    @property
    def arm_has_gate(self) -> bool:
        """The arm of now has the ball gate (its settings were confirmed), or the next ``Ready``
        gives an arm with it. A ``state`` record without the gate counts more than the settings.
        Any thread, reads only. ``arm_refusal`` examines the settings too."""
        arm = self.core.arm
        if arm.armed and not arm.stop_pending:
            if self._prepared:
                return not self.gate_missing
            if not arm.arm_jobs_out:
                return False  # else: the result of the arm job is not here yet
        return self.core.light.requested or not self.session_reason()

    @property
    def light_arm(self) -> bool:
        """This arm is only for the setup light (issue #557)."""
        prep = self.arm_prep
        return self._prepared and prep is not None and prep.want.light

    @property
    def light_arm_or_job(self) -> bool:
        """The same, also while the arm job for it is in the queue or on its way."""
        return self.light_arm or (self._light_job and self.core.arm.arm_jobs_out)

    @property
    def light_left(self) -> bool:
        """The controller is armed with the settings of the setup light (``WatchLight.poll``)."""
        arm = self.core.arm
        return self._light_settings and arm.armed and not arm.arm_jobs_out and not arm.stop_pending

    @property
    def has_watch_flashes(self) -> bool:
        """The settings of this arm give watch flashes."""
        prep = self.arm_prep
        return self._prepared and prep is not None and prep.want.lit

    @property
    def flashes_run(self) -> bool:
        """The controller makes watch flashes now, thus the gate is closed (R13)."""
        return self.gate == "closed" and self._shown_lit()

    @property
    def gate_known_closed(self) -> bool:
        """The records of the controller tell that the gate is closed, with no doubt."""
        return self.gate == "closed" and not (self._gate_unknown or self._gate_old)

    def close_gate(self, why: str) -> None:
        """``ball absent``, also while an opening is on its way (the queue of the gate commands
        keeps the sequence)."""
        self._absent_sent = self._send_absent(why)

    def reason(self) -> str:
        reason = self.session_reason()
        armed = self.core.arm.armed
        if self.light_arm:
            return LIGHT_ONLY
        if reason and not (armed and self.active):
            return reason
        if not self.core.link_ready:
            return "The controller is not connected."
        if self.flash_ok is False:
            return f"{self._problem_text}. Push R to arm again."
        prep = self.arm_prep if armed else self.idle_prep
        if prep is not None and not prep.on and prep.reason:
            return prep.reason
        if self.core.arm.controller == "bench":
            return "No ball gate in a bench arm."
        if self._start_lost():
            return START_LOST
        return ""

    def _no_start(self) -> bool:
        """The gate is closed and the controller makes watch frames, but the core has no open
        run: it does not know the times of the frames, thus it cannot use them."""
        return (
            self.core.link_ready
            and self.gate == "closed"
            and self.watch
            and not (self._gate_unknown or self._gate_old)
            and self._open_run() is None
        )

    def _start_lost(self) -> bool:
        """The ``watch`` start record was lost, it is not only late. Only for ``TeeEvent``."""
        since = self._no_start_ns
        if since is None or not self._no_start():
            return False
        return self.core.now_ns() - since >= round(START_LOST_S * S_NS)

    def _check_start_lost(self, now_ns: int) -> None:
        """The controller makes watch flashes that nobody can use and that no health check sees
        (issue #594): one ``stop``, as for "No watch frames". The next ``Ready`` ends the problem
        (``_judge_again``). Not in an arm for the setup light: ``WatchLight`` has its own check."""
        arm, since = self.core.arm, self._no_start_ns
        if since is None or not self._no_start() or not arm.armed or self.light_arm:
            return
        if arm.tee_stopped or arm.stop_pending or self.flash_ok is False:
            # The ``stop`` went already; the arm manager sends it again if necessary. After a new
            # ``Ready``: not before the controller confirmed it.
            return
        if arm.ready_or_stop_out:
            # The answer changes the state: a ``stop`` now would drop the new Ready of the user.
            self._no_start_from_ns = now_ns
            return
        limit = START_LOST_STOP_S if self._no_start_tick else START_LOST_NO_TICK_S
        if now_ns - max(since, self._no_start_from_ns) < round(limit * S_NS):
            return
        text = f"{START_LOST_PROBLEM}. The app stopped the strobe. Push R to arm again."
        self._tell_problem("start_lost", START_LOST_PROBLEM, text)

    # ================================================================== settings

    def load(self) -> None:
        """At the start: the settings of a session that the app opens again, and the camera
        delays of this session or of the newest earlier session (review N7: only a delay of
        the same camera mode and the same camera is used)."""
        info = self.core.session.info
        own = read_camera_delays(info)
        sources = read_camera_delay_sources(info)
        folder = self.core.session.folder
        earlier = camera_delay_candidates(folder.parent, exclude=folder)
        for camera in CAMERA_IDS:
            items = [(own[camera], sources.get(camera))] if camera in own else []
            items += earlier.get(camera, [])
            self._saved[camera] = [(ms * MS_NS, src) for ms, src in items]
            self._match_saved(camera)
        self._written_ms = dict(own)
        self._sources = {c: v for c, v in sources.items() if c in own}
        stored = read_tee_settings(info)
        if stored is None:
            return
        enabled, config, problems = stored
        for text in problems:
            self.core.warn("tee", f"session.json: {text}")
        self._set(enabled, config)
        self._config_known = True

    def _identity(self, camera: CameraId) -> str | None:
        """The camera identity for the delay source: serial, USB path or name."""
        try:
            ident = self.core.frames.identity(camera)
        except Exception:
            return None
        if ident is None:
            return None
        return ident.serial or ident.path or ident.name or None

    def _source(self, camera: CameraId) -> DelaySource:
        mode = self.core.session_camera_modes.get(camera, "trigger")
        return DelaySource(mode, self._identity(camera))

    def _source_ok(self, camera: CameraId, source: DelaySource | None) -> bool:
        """A saved delay is for this camera: the same mode (trigger) and the same camera."""
        if source is None or source.mode != "trigger":
            return False
        if self.core.session_camera_modes.get(camera) != "trigger":
            return False
        ident = self._identity(camera)
        return ident is not None and source.camera == ident

    def _match_saved(self, camera: CameraId) -> None:
        """The newest saved delay of the same mode and the same camera, if any."""
        for value, source in self._saved.get(camera, []):
            if self._source_ok(camera, source):
                self._stored[camera] = value
                return
        self._stored.pop(camera, None)

    def _sim_session(self) -> bool:
        hello = self.core.hello
        return hello is not None and hello.raw.get("sim") is True

    def _may_save_delays(self) -> bool:
        """Review N7: only a trigger-mode session with the tee watcher on, not the simulator."""
        return self.enabled and self.session_mode() == "trigger" and not self._sim_session()

    def set_tee_watch(
        self, enabled: bool, config: TeeWatchConfig, zones_examined: bool = True
    ) -> None:
        """``SetTeeWatch``: save, configure, send the firmware settings if in IDLE. Off while
        the app's arm uses the tee watcher: ``stop`` (the arm ends; R arms again)."""
        if not isinstance(config, TeeWatchConfig):
            self.core.warn("tee", "SetTeeWatch: the config is not a TeeWatchConfig")
            return
        was_active = self.active
        self.kept = False
        config = self._with_known_rotations(self._still_kept(config, zones_examined))
        self._set(bool(enabled), config)
        self._config_known = True
        self._write_settings()
        self.core.info("tee", "Tee watcher on." if self.enabled else "Tee watcher off.")
        if was_active and self.session_reason():
            self.core.arm.stop("the tee watcher was switched off")
            self.core.warn("tee", SWITCHED_OFF)
        elif self.core.arm.armed:
            self.core.info("tee", "The firmware settings change at the next arm.")
        self._idle_key = None  # send the firmware settings again in IDLE
        self.publish(force=True)

    def _still_kept(self, config: TeeWatchConfig, examined: bool) -> TeeWatchConfig:
        """A kept zone that comes back in a ``SetTeeWatch`` without a check by the user keeps the
        result of its check (issue #555): the command is an edit of another value
        (``zones_examined`` False), or the setup preview had no picture of the camera (no image
        size). The config keeps the rotation and the image size of such a zone."""
        old = self.saved_config
        sizes, rotations = dict(config.image_sizes), dict(config.rotations)
        for camera in tuple(self._kept_zones):
            same = config.zones.get(camera) == old.zones.get(camera)
            if not same or (examined and camera in config.image_sizes):
                del self._kept_zones[camera]
                self._late_zones.discard(camera)
                continue
            if camera in old.image_sizes:
                sizes[camera] = old.image_sizes[camera]
            if camera in old.rotations:
                rotations[camera] = old.rotations[camera]
        return dataclasses.replace(config, image_sizes=sizes, rotations=rotations)

    def apply_kept(self, command: cmd.SetTeeWatch) -> None:
        """The tee watcher settings of an earlier session at the start of a new session (issue
        #555), before the core thread runs. Settings of session.json have priority. This only
        keeps the settings: it sends nothing to the controller. Each zone waits until its camera
        connects and the check is good (``on_camera_connected``). Then the settings go in IDLE
        and in the arm job, as after a ``SetTeeWatch``; only the user arms."""
        if self._config_known:
            return
        if not isinstance(command, cmd.SetTeeWatch) or not isinstance(
            command.config, TeeWatchConfig
        ):
            self.core.warn("tee", "The kept tee watcher settings are not valid: not used.")
            return
        config, problems = checked_config(command.config)
        for text in problems:
            self.core.warn("tee", f"The kept tee watcher settings: {text}")
        self.kept = True
        self._kept_zones = {camera: None for camera in self.zone_cameras(config)}
        self._set(bool(command.enabled) and bool(config.zones), config)
        self._config_known = True
        if not self._kept_zones:
            self._write_settings()  # else after the first good check
        self.publish(force=True)

    def _write_settings(self) -> None:
        """session.json ``settings.tee_watch`` (format 6.1). A kept zone goes in the file only
        after its check was good: a continued session does not check the zones of its file."""
        session, enabled = self.core.session, self.enabled
        config = _without(self.saved_config, {c for c, v in self._kept_zones.items() if v != ""})
        self._settings_written = True

        def write() -> None:
            session.update(extra=with_tee_settings(session.info.extra, enabled, config))

        self.core.write_task("session.json tee watcher", write)

    def _with_known_rotations(self, config: TeeWatchConfig) -> TeeWatchConfig:
        """The same zone again, now without a rotation (the settings of an older file): it keeps
        the rotation that the core knows (``on_camera_rotation``)."""
        saved = self.saved_config
        known = {
            c: r
            for c, r in saved.rotations.items()
            if c in config.zones
            and c not in config.rotations
            and config.zones[c] == saved.zones.get(c)
        }
        if not known:
            return config
        return dataclasses.replace(config, rotations={**config.rotations, **known})

    def _camera_settings(self, camera: CameraId) -> Mapping[str, Any]:
        """The settings of an open camera, or an empty mapping."""
        try:
            settings = self.core.frames.settings(camera)
        except Exception:
            return {}
        return settings if isinstance(settings, Mapping) else {}

    def _zone_problem(self, camera: CameraId, config: TeeWatchConfig) -> str:
        """Why the zone that the user saved is not used (empty: it is used): it was saved with
        another rotation, thus it is at the wrong place in the image (review F6). A zone without
        a saved rotation (an older file) or of a camera that is not open is used."""
        rotation = config.rotations.get(camera)
        now = checked_rotation(self._camera_settings(camera).get("rotation"))
        if rotation is None or now is None or rotation == now:
            return ""
        return zone_rotation_text(camera, rotation, now)

    def _kept_problem(self, camera: CameraId) -> str:
        """The check of a kept zone when its camera connects (issue #555; empty: good). Nobody
        examined the zone in this session, thus the rotation and the image size must be known and
        must agree."""
        name, config, settings = camera.upper(), self.saved_config, self._camera_settings(camera)
        rotation, size = config.rotations.get(camera), config.image_sizes.get(camera)
        if rotation is None or size is None:
            return KEPT_ZONE_UNKNOWN_TEXT.format(camera=name)
        rotation_now = checked_rotation(settings.get("rotation"))
        size_now = checked_size((settings.get("width"), settings.get("height")))
        if rotation_now is None or size_now is None:
            return KEPT_CAMERA_UNKNOWN_TEXT.format(camera=name)
        if rotation != rotation_now:
            return zone_rotation_text(camera, rotation, rotation_now)
        if size != size_now:
            return KEPT_ZONE_SIZE_TEXT.format(
                camera=name,
                saved=f"{size[0]} x {size[1]}",
                now=f"{size_now[0]} x {size_now[1]}",
            )
        return ""

    def _warn_zone(self, text: str) -> None:
        """A warning about a tee zone, once in the session."""
        if text not in self._zone_warned:
            self._zone_warned.add(text)
            self.core.warn("tee", text)

    def _usable(self, config: TeeWatchConfig) -> TeeWatchConfig:
        """The config without the zones that the core does not use: a kept zone without a good
        check or that waits for the end of the arm, and a zone of the user that was saved with
        another rotation (``_zone_problem``)."""
        drop: set[CameraId] = set()
        for camera in self.zone_cameras(config):
            if camera in self._kept_zones:
                if self._kept_zones[camera] != "" or camera in self._late_zones:
                    drop.add(camera)
            elif problem := self._zone_problem(camera, config):
                drop.add(camera)
                self._warn_zone(problem)
        return _without(config, drop)

    def _check_kept(self, camera: CameraId) -> None:
        """The camera connected: the check of its kept zone. A zone that becomes good while the
        strobe is armed (or an arm command is on its way) does not disturb that arm: no other
        settings and no health check of the late camera. It is used from the next arm."""
        if camera not in self._kept_zones:
            return
        arm = self.core.arm
        problem = self._kept_problem(camera)
        self._kept_zones[camera] = problem
        self._late_zones.discard(camera)
        if problem:
            self._warn_zone(problem)
        else:
            if self.enabled and KEPT_ZONES_TEXT not in self._zone_warned:
                self._zone_warned.add(KEPT_ZONES_TEXT)
                self.core.info("tee", KEPT_ZONES_TEXT)
            if (arm.armed or arm.arm_jobs_out) and camera not in self.config.zones:
                self._late_zones.add(camera)
                if self.enabled:
                    self.core.info("tee", KEPT_ZONE_NEXT_ARM_TEXT.format(camera=camera.upper()))
        if self._settings_written or "" in self._kept_zones.values():
            self._write_settings()

    def _take_late_zones(self) -> None:
        """No arm: the kept zones whose camera connected during the last arm are used now."""
        arm = self.core.arm
        if self._late_zones and not arm.armed and not arm.arm_jobs_out:
            self._late_zones.clear()
            self._use_zones()

    def _use_zones(self) -> None:
        """Examine which of the saved zones the core uses now."""
        usable = self._usable(self.saved_config)
        if usable != self.config:
            self.config = usable
            self._trigger_rate()
            self._configure()
        self.publish(force=True)

    def _set(self, enabled: bool, config: TeeWatchConfig) -> None:
        self.enabled, self.saved_config = enabled, config
        self.config = self._usable(config)
        if enabled and self.watcher is None and not self.unavailable:
            try:
                self.watcher = self._factory()
            except Exception as exc:
                self.unavailable = f"{NOT_AVAILABLE}: {exc}"
                self.core.warn("tee", self.unavailable)
        self._trigger_rate()
        self._configure()

    def _trigger_rate(self) -> None:
        """The camera services permit the watch frames (19 each second) in trigger mode, only
        while the tee watcher can operate on protocol 3 (or the controller makes them), and
        ``RATE_STAYS_S`` after the last watch frame: the services count the frames of the last
        second. ``on_tick`` ends it."""
        set_rate = getattr(self.core.frames, "set_trigger_rate", None)
        if not callable(set_rate):
            return
        on = self.session_mode() == "trigger" and (
            self.watch or (self.proto3 and (not self.session_reason() or self.core.light.requested))
        )
        on = on or self._rate_stays()
        hz = float(WATCH_HZ) if on else 0.0
        if hz == self._trigger_hz:
            return
        self._trigger_hz = hz
        for camera in CAMERA_IDS:
            try:
                set_rate(camera, hz)
            except Exception as exc:
                self.core.warn(f"camera_{camera}", f"trigger rate not set: {exc}")

    def _rate_stays(self) -> bool:
        """The last frame of a watch run came a short time ago (trigger mode)."""
        if self.session_mode() != "trigger":
            return False
        last = max((t for run in self.runs for t in run.last_ns.values()), default=None)
        return last is not None and self.core.now_ns() - last < round(RATE_STAYS_S * S_NS)

    def _effective_config(self) -> TeeWatchConfig:
        prep = self.arm_prep if self.core.arm.armed else None
        use = prep is not None and prep.on and not prep.want.light
        lit = prep.want.lit if use and prep is not None else self.config.lit
        return dataclasses.replace(self.config, lit=lit)

    def _configure(self) -> None:
        watcher = self.watcher
        if watcher is None or not self.enabled:
            return
        config = self._effective_config()
        if config == self._configured:
            return
        self._configured = config
        self._submit(TAG_CONFIG, lambda: watcher.configure(config))

    # ------------------------------------------------------------------ firmware settings

    @property
    def firmware_lock(self) -> SettingsLock:
        """The lock of the firmware settings before an arm: a job that has it can send a
        ``set``, and no arm from IDLE goes at the same time (protocol 3)."""
        return self._fw_lock

    def arm_prep_fn(self) -> Callable[[SafeLink], object] | None:
        """For the arm job (arm manager): the firmware settings before the arm command. The
        job raises ``ArmNotSent`` if the settings of the controller are not known."""
        if self.core.hello is None or not self.proto3:
            return None
        self._take_late_zones()
        light = self._light_job = self.core.light.requested
        if self.enabled and not light:
            for camera, result in self._kept_zones.items():
                if result is None:
                    self._warn_zone(KEPT_ZONE_WAITS_TEXT.format(camera=camera.upper()))
        want = self.want()
        if light:
            want = dataclasses.replace(want, on=True, lit=True, reason="", light=True)
        self._configure()
        core, lock, arm = self.core, self._fw_lock, self.core.arm

        def cancel() -> bool:
            # Review N10: a stop does not wait for the settings of an arm.
            return core.ending or arm.stop_pending

        def prep(link: SafeLink) -> TeePrep:
            with lock:
                if cancel():
                    return TeePrep(want, False, "Cancelled: a stop came.", cancelled=True)
                result = apply_firmware_settings(link, want, cancel)
            if result.unknown or result.cancelled:
                raise ArmNotSent(result.reason, result)
            if light and not result.on:
                # The settings for "off" have no ball gate: never an arm with them.
                raise ArmNotSent(result.reason, dataclasses.replace(result, unknown=True))
            return result

        return prep

    def arm_refusal(self, prep: object) -> str:
        """Just before an arm from IDLE (the arm job thread): why it must not go (empty: it can).
        The settings that the job sent must agree with the requests for the setup light."""
        if isinstance(prep, TeePrep) and prep.want.boot_id != self.core.boot_id:
            return "The controller restarted. Push R again."  # it has its default settings
        light = isinstance(prep, TeePrep) and prep.on and prep.want.light
        if light != self.core.light.requested:
            return "The request for the light of the watch flashes changed. Push R again."
        if self.core.light.needs_gate and not (isinstance(prep, TeePrep) and prep.on):
            # Issues #605 and #614: the controller did not take the settings of the ball gate.
            return self.core.light.no_gate_text(getattr(prep, "reason", ""))
        return ""

    def _arm_started(self) -> None:
        """The first sign of an arm session (review X1): a status of an earlier arm does not
        count, and the detector forgets its frames (its still time too)."""
        arm_no = self.core.arm.arm_no
        if self._started_arm_no == arm_no:
            return
        self._started_arm_no = arm_no
        self._ended_open_gate = None
        self._clear_status()
        run = self._open_run()
        start = self._run_start(run) if run is not None else None
        if start is not None and run is not None:
            self._status_since_s = (start - run.period_ns // 4) / 1e9  # the run of this arm

    def on_arm_prep(self, prep: object) -> None:
        if not isinstance(prep, TeePrep):
            return
        self.sync_arm()
        self._ended_open_gate = None
        self._keep_light_settings(prep)
        self.arm_prep = prep
        self._arm_from_ns = self.core.now_ns()
        if prep.unknown:
            self.idle_prep = prep  # the reason shows in IDLE too (the arm did not go)
        w = prep.want
        if prep.unknown or prep.cancelled:
            self._idle_key = None  # again in IDLE, at once: a new try has no effect on this
        else:
            # The arm job sent the settings of this want: no second send in IDLE after the arm.
            self._idle_key = w.key
            if prep.on == w.on:
                # Also not for a job for IDLE that stopped because of this arm job: its settings
                # are in the controller now, and nothing has to go after the next ``stop`` (issue
                # #614). The text of an arm that failed before ends too. After a failed ``set`` the
                # controller has the settings for "off", and IDLE needs "on": the new try stays.
                self._arm_sent_all, self._idle_retry_ns = True, None
                if self.idle_prep is not None and not self.idle_prep.on:
                    self.idle_prep = None
        self._report_prep(prep, "this arm")
        if not self.core.arm.tee_stopped:  # else: the problem came after the Ready of this job
            self._judge_again()
        self._configure()
        self.publish(force=True)

    def forget_gate(self) -> None:
        """No record of the arm of now told the ball gate (``ArmManager._new_arm_sent``)."""
        self.gate, self.gate_missing = None, False

    def _keep_light_settings(self, prep: TeePrep) -> None:
        if prep.want.light:
            self._light_settings = True
        elif not (prep.unknown or prep.cancelled):
            self._light_settings = False

    def on_user_arm(self) -> None:
        """The controller confirmed an arm or an extension of the Ready key. An extension has no
        tee watcher settings, thus no ``on_arm_prep``. After a problem whose ``stop`` did not
        reach the controller, the watch flashes need their health check again. The time of a lost
        start record starts again (``_check_start_lost``)."""
        self._no_start_from_ns = self.core.now_ns()
        if self.flash_ok is False and not self.core.arm.tee_stopped:
            self._judge_again()
            self.publish(force=True)

    def _judge_again(self) -> None:
        """The user pushed Ready after a problem: the problem ends. If the same watch run goes
        on (the ``stop`` did not reach the controller), the health check judges it again. The
        check of the light has 2 s of new frames before it can give a problem."""
        self.flash_ok = None
        self._no_start_ns = None  # ``publish``: the time of a lost start record starts again
        run = self._open_run()
        if run is not None and run.faulted:
            run.faulted = False
            run.judge_from_s = self.core.now_ns() / 1e9

    def _report_prep(self, prep: TeePrep, when: str) -> None:
        if prep.settings is not None:  # the first ``get`` of the session possibly had no answer
            before = {name: old for name, _, _, _, old in reversed(prep.sent) if old is not None}
            self.core.first_settings({**prep.settings, **before})
        values: dict[str, Any] = {}
        for name, value, ok, text, old in prep.sent:
            self.sync_sent |= name == CAMERA_SYNC
            if ok:
                values[name] = value
                if old != value:
                    self.core.jsonl_settings(name, old, value)
                    if name == CAMERA_SYNC:
                        self.core.info(
                            "controller", f"camera_sync {old} -> {value}. {STREAM_SYNC_TEXT}"
                        )
            else:
                self.core.warn("controller", f"setting {name} {value} not done: {text}")
        if prep.settings is not None:
            values.update({k: v for k, v in prep.settings.items() if k in FW_SETTINGS})
        self.core.controller_values(values)
        if prep.unknown:
            self.core.warn("tee", prep.reason)
        elif prep.cancelled:
            self.core.info("tee", f"The tee watcher settings for {when}: {prep.reason}")
        elif prep.want.on and not prep.on:
            self.core.warn("tee", f"The tee watcher is off for {when}: {prep.reason}")

    def _check_idle_settings(self) -> None:
        """In IDLE (after the stop of the session start, after a restart, after a change):
        the firmware settings of the session, once for each state. Not while an arm job
        waits or runs (it sends the settings itself)."""
        core, arm = self.core, self.core.arm
        if (
            self._settings_out
            or not core.link_ready
            or core.hello is None
            or not self.proto3
            or arm.armed
            or arm.start_unknown
            or arm.stop_pending
            or arm.arm_jobs_out
            or core.ending
        ):
            return
        want = self.want()
        key = want.key
        retry = self._idle_retry_ns
        if key == self._idle_key and (retry is None or core.now_ns() < retry):
            return
        self._idle_key = key
        self._idle_retry_ns = None
        self._arm_sent_all = False
        self._settings_out = True
        lock = self._fw_lock

        def cancel() -> bool:
            # An arm job sends the settings itself, also one that came after this job. When its
            # result is here, the arm is on: the controller refuses the settings (issue #632).
            return core.ending or arm.arm_jobs_out or arm.armed

        def job(link: SafeLink) -> TeePrep:
            with lock:
                if cancel():  # also no ``get``, for example after the last ``stop``
                    why = "Cancelled: an arm came, or the session ends."
                    return TeePrep(want, False, why, cancelled=True)
                return apply_firmware_settings(link, want, cancel)

        core.submit_link_job(TAG_SETTINGS, job)

    def on_settings_job(self, done: JobDone) -> None:
        self._settings_out = False
        prep = done.result
        retry = self.core.now_ns() + round(IDLE_RETRY_S * S_NS)
        if done.error is not None or not isinstance(prep, TeePrep):
            self.core.warn("tee", f"the tee watcher settings were not sent: {done.error}")
            self._idle_retry_ns = retry  # review N9: again after some seconds, not each tick
            return
        # An arm job sent the settings in place of this job (``on_arm_prep``). Not if this job sent
        # a part: it possibly ran after that arm job, and another arm job stopped it.
        by_arm = prep.cancelled and not prep.sent and self._arm_sent_all
        if (prep.unknown or prep.cancelled) and not by_arm:
            self._idle_retry_ns = retry  # again later (and the arm job checks again)
        if not prep.cancelled:
            self.idle_prep = prep
        self._keep_light_settings(prep)
        self._report_prep(prep, "the session")
        self.publish(force=True)

    # ================================================================== controller records

    def sync_arm(self) -> None:
        """A new arm session of the arm manager (a disarm, a stop ack, a restart, the end of
        the arm time): the end of the arm for the tee watcher."""
        arm_no = self.core.arm.arm_no
        if arm_no != self._arm_no_seen:
            self._arm_no_seen = arm_no
            self._end_arm(self.core.now_ns())

    def on_state(self, t_ns: int, rec: State) -> None:
        # Only an armed state record (protocol 3) has the fields gate and watch.
        if rec.state == "idle":
            self.sync_arm()
            self._close_runs(t_ns)
            self.publish(force=True)
            return
        if rec.state != "ready":
            return
        self._arm_started()
        self._gate_unknown = self._gate_old = False  # the record tells the gate
        self.gate_missing = (
            self.proto3 and rec.mode != "bench" and rec.gate not in ("closed", "open")
        )
        if not rec.has_gate:
            self.gate, self.watch, self._gate_ok = None, False, False
            self.publish()
            return
        if rec.gate == "open":
            # Contract section 6: the record can come a little before the gate opens. It is
            # shown as open (the triggers are live); the work of the opening waits for the
            # ok ack of ``ball present`` (on_gate_job).
            self.gate = "open"
        else:
            self.gate = "closed" if rec.gate == "closed" else None
            self._gate_ok = False
        self.watch = bool(rec.watch)
        if not self.watch:
            self._close_runs(t_ns, hold=rec.gate == "open")
        elif self._lost_start():
            self._lost.watch_runs(t_ns)
        if self.gate != "open":
            self._absent_sent = False
        if self.raw_stream and self._status_since_s is None:
            self._status_since_s = t_ns / 1e9  # no watch run: a status of this arm
        g = self.gone
        if (
            g is not None
            and g.start_ns is None
            and g.raw
            and not self.watch
            and g.earliest_ns is not None
            and t_ns >= g.earliest_ns
        ):
            self._start_gone(t_ns, t_ns)  # raw stream: the lock-out ended
        self.publish(force=True)

    def _gate_opened(self) -> None:
        """The core resets the detector and keeps the status of this moment."""
        self._gate_before = self.status
        run = self.runs[-1] if self.runs else None
        raw = self.raw_stream
        self._gate_lit = bool(not raw and run is not None and run.lit)
        self._not_placed_since = None
        self._moving_since = None
        self._absent_sent = False
        if not raw:
            self._reset_detector()

    def _watch_proves_closed(self, t_ns: int) -> None:
        """Firmware R13: watch frames run only with the gate closed. A ``watch`` start or
        tick record ends a doubt about the gate (review N8), also the doubt after a link loss
        with the ok ack (issue #580: the ``state`` record of the closing was lost). After a link
        loss it is not an old record: the link client gives the records of before the loss first.

        Without a doubt, a record that the link client received after the ok ack also shows that
        the gate closed (issue #586: the records of the closing were lost with the link up): the
        firmware sends the ack after the last record of the watch frames of before the opening.
        The core can get such an old record after the ack (two threads, no limit of the time).
        Thus the receive times count: the one reader thread of the link client sets the two."""
        doubt = self._gate_unknown or self._gate_old
        after_ack = not self._gate_ok or t_ns > self._gate_ok_ns
        if doubt or (self.gate == "open" and after_ack):
            self._gate_unknown = self._gate_ok = self._gate_old = False
            self.gate = "closed" if self.gate is not None else None
            self.watch = True  # as the lost ``state`` record: an old status is "stale"
            self._absent_retry = None
            self._absent_sent = False
            self.publish(force=True)

    def _tick_proves_watch(self, t_ns: int) -> None:
        """A tick record while the strobe is armed and no watch run is open: the watch frames run,
        thus the gate is closed (R13). The ``state`` and the start record were lost together, and
        the gate is not known (first arm) or ``watch`` is false (after a shot or calibration
        frames). ``_check_start_lost`` then counts its time. This never opens the gate.

        A tick record of a run that ended does not come here. The records come in their order, and
        the firmware sends no tick record after the ``watch`` stop, ``state`` or ``shot`` record
        that ended the run. Only two answers can come to the core before an older tick record (they
        have another thread): the ok ack of ``ball present``, and the ack of ``stop`` with the next
        arm after it. Thus only a tick record that the link client received after them counts."""
        if self.gate == "closed" and self.watch:
            return
        # In an arm for the light, only the ``state`` record can be lost: the gate never opens.
        no_state = self.light_arm and self.gate is None and not self.gate_missing
        if self.core.arm.controller != "armed" or not (self._lost_start() or no_state):
            return
        if t_ns <= max(self._gate_ok_ns, self._arm_from_ns):
            return
        self.gate, self.watch = "closed", True
        self.publish(force=True)

    # ------------------------------------------------------------------ the detector stops

    @property
    def _pictures_run(self) -> bool:
        """The pictures of the board, the focus step or calibration frames run. Not the same as the
        rules that hold the gate closed (``Core.tee_may_open``): these go on after the pictures."""
        return self.core.board.pictures_run or self.core.calibration.frames_in_work

    def _sync_detector(self) -> None:
        """Stop the detector while the pictures of a calibration run, and start it again when they
        stop (module text). Call it before each use of the status or of the detector."""
        gone = self.gone
        off = (
            self._pictures_run
            and self.gate != "open"  # the detector can find that the ball left, and close it
            and not self.core.arm.gate_open_out  # the gate opening keeps the status of now
            and (gone is None or gone.submitted)
        )
        if off == self._detector_off:
            return
        self._detector_off = off
        self.status = None
        self._epoch += 1  # the results of the frames from before do not count
        self._not_placed_since = self._moving_since = None
        if not off:
            if self._status_since_s is not None:
                self._status_since_s = max(self._status_since_s, self.core.now_ns() / 1e9)
            self._reset_detector()

    # ------------------------------------------------------------------ blocked triggers

    def _block_reason(self) -> out.BlockReason:
        """Why the gate is closed now (issue #559), in the sequence of ``may_open``."""
        if self.core.calibration.session_cal_active or self.core.board.holds_gate:
            return "calibration"
        if not self.active:
            return "no_status" if self._arm_result_due() else "not_watched"
        if self._gate_unknown or self._gate_old:
            return "gate_not_known"
        if self.flash_ok is False:
            return "watch_fault"
        if self.gone is not None:
            return "after_shot"
        status = self._status_of_run()
        return "no_status" if status is None else _STATE_REASONS[status.state]

    def _arm_result_due(self) -> bool:
        """The ``watch`` records of an arm can come before the result of its arm command: it is
        not known yet if the tee watcher operates."""
        arm, prep = self.core.arm, self.arm_prep
        if prep is None:
            return arm.arm_jobs_out
        return prep.on and arm.controller == "idle"

    def _status_of_run(self) -> TeeStatus | None:
        """The status, if it is a result of the watch frames of now. At their start, the detector
        has the status of earlier watch frames, and then "stale" until each camera with a zone
        gave a frame: no result yet."""
        status, since = self._shown_status(), self._status_since_s
        if status is None or since is None:
            return None
        run = self._block_run
        start = None if run is None else self._run_start(run)
        if run is not None and start is not None:
            since = max(since, (start - run.period_ns // 4) / 1e9)
        if status.t < since:
            return None
        if status.state == "stale":
            for camera in self.zone_cameras(self._configured):
                view = status.views.get(camera)
                if view is None or view.t < since:
                    return None
        return status

    def _sample(self) -> None:
        settings = self.core.controller_settings
        sources: frozenset[out.TriggerSource] | None = None
        if settings is not None and self._detectors_known and not self._detector_changes:
            names: tuple[out.TriggerSource, ...] = ("radar", "mic")
            sources = frozenset(n for n in names if settings.get(f"{n}_enable") != 0)
        self._blocked.sample(
            Moment(self._block_reason(), self._status_of_run(), self.core.arm.state, sources)
        )

    def detector_change(self, sent: bool) -> None:
        """A ``set`` of ``radar_enable`` or ``mic_enable`` goes to the controller (``sent``), or
        its result is here: between the two, the detectors are not known."""
        self._detector_changes = max(0, self._detector_changes + (1 if sent else -1))
        self._sample()

    def detectors_known(self, known: bool) -> None:
        """The controller told its settings (True), or it possibly has other ones (False)."""
        self._detectors_known = known
        self._sample()

    def on_trig_sent(self) -> None:
        self._blocked.manual_sent()

    def on_trig_dropped(self, number: int) -> None:
        self._tell_blocked(self._blocked.manual_done(None, number))

    def on_trig_done(self, done: JobDone) -> None:
        """The answer to the manual trigger. No answer: the gate possibly blocked it."""
        blocked_ns: int | None = None
        reply = done.result
        if isinstance(reply, Reply):
            if not reply.ok and TRIG_GATE_TEXT in reply.text.lower():
                blocked_ns = reply.received_ns
        elif not isinstance(done.error, NOT_SENT_ERRORS):
            blocked_ns = self.core.now_ns()
        self._tell_blocked(self._blocked.manual_done(blocked_ns))

    def on_session_end(self) -> None:
        """No answer to a manual trigger comes any more: the events do not wait for it."""
        self._tell_blocked(self._blocked.ended(self.core.now_ns()))

    def _tell_blocked(self, events: list[out.TriggerBlocked]) -> None:
        for event in events:
            log.info(
                "ball gate closed: %d trigger(s) blocked, source %s, %s",
                event.count,
                event.source or "radar or microphone",
                event.reason,
            )
            self.core.jsonl_trigger_blocked(event)
            self.core.emit(event)

    # ------------------------------------------------------------------ watch records

    def on_watch(self, t_ns: int, rec: Watch) -> None:
        if rec.ev in ("tick", "stop"):  # first: the state of before this record
            self._sample()
            self._tell_blocked(self._blocked.counted(t_ns, rec.ev, rec.frames, rec.gated, rec.why))
        if rec.ev in ("start", "tick"):
            self._watch_proves_closed(t_ns)
        if rec.ev == "tick":
            self._tick_proves_watch(t_ns)
        if rec.ev == "start":
            if rec.start_us is None or not rec.period_us or rec.period_us <= 0:
                self.core.warn("tee", "a watch start record without start_us or period_us")
                return
            self._arm_started()
            self._blocked.started(t_ns, rec.start_us)
            self._lost.started()
            self._close_runs(t_ns)
            run = WatchRun(
                self.core.boot_id, rec.start_us, rec.period_us, max(0, rec.flash_div or 0), t_ns
            )
            self._next_run_id += 1
            self._run_ids[self._next_run_id] = run
            while len(self._run_ids) > KEEP_RUNS:
                self._run_ids.pop(next(iter(self._run_ids)))
            self.runs.append(run)
            self._block_run = run
            self.watch = True  # ``_watch_proves_closed`` removed the ok ack, if this is not old
            start = self._run_start(run)
            if start is not None and self._status_since_s is None:
                self._status_since_s = (start - run.period_ns // 4) / 1e9
            g = self.gone
            if g is not None and g.start_ns is None and not g.raw and start is not None:
                self._start_gone(start, t_ns)  # the watch frames after the lock-out
            self._trigger_rate()
            self.collect()
            self.publish()
        elif rec.ev == "tick":
            run = self._open_run()
            if run is not None and rec.frames is not None:
                if rec.frames > run.fw_frames:
                    self._check_no_frames(run, t_ns)
                run.fw_frames = rec.frames
            elif self._lost_start():
                self._no_start_tick = True
                hz = self._setting_ms(None, "watch_hz", WATCH_HZ) or WATCH_HZ
                self._lost.watch_runs(t_ns, rec.frames or 0, S_NS // hz)
        elif rec.ev == "stop":
            self._close_runs(t_ns, hold=rec.why == "ball present")
            self.watch = False
            self.publish()

    def on_shot_line(self, t_ns: int, rec: Shot) -> None:
        """A ``shot`` record (before the shot assembly): the watch frames ended before it. The
        frames that wait at the end of a run go to the shot or are watch frames."""
        self._last_shot = rec
        self._shots += 1  # review X5: an ack of 'ball present' after this is old
        relation = self.core.relation(self.core.boot_id)
        end = t_ns
        if relation is not None and rec.trigger_us is not None:
            end = min(end, relation.to_app_ns(rec.trigger_us))
        self._close_runs(end, hold=True)
        triggers = list(rec.camera_trigger_us) or (
            [rec.camera_us] if rec.camera_us is not None else []
        )
        if relation is not None and triggers:
            first = relation.to_app_ns(min(triggers))
            for run in self.runs:
                if run.hold and not run.resolved:
                    self._split(run, first)
        self.collect()

    def _split(self, run: WatchRun, trigger_ns: int) -> None:
        """The frames of each camera from the middle between the last watch frame and the
        first camera trigger of the shot (both plus the camera delay) are for the shot."""
        start = self._run_start(run)
        run.resolved = True
        if start is None or run.stop_ns is None:
            return
        p = run.period_ns
        last = min((run.stop_ns - start) // p, (trigger_ns - start - 1) // p)
        f_last = start + max(0, last) * p
        for camera in CAMERA_IDS:
            d = round(self._delay_ns(run, camera))
            run.split_ns[camera] = d + (f_last + max(trigger_ns, f_last)) // 2

    def _keep_info(self, number: int, before: TeeStatus | None, lit: bool | None) -> None:
        self._infos[number] = TeeInfo(
            gate="open",
            lit=lit,
            ready_dx_mm=_rounded(None if before is None else before.dx_mm),
            ready_dy_mm=_rounded(None if before is None else before.dy_mm),
            still_s=_rounded(None if before is None else before.still_for_s, 2),
        )
        while len(self._infos) > KEEP_RUNS:
            self._infos.pop(next(iter(self._infos)))

    def on_shot_started(self, number: int, shot_id: int | None) -> None:
        """A new shot record. With the gate open, it gets the object ``tee``."""
        shot = self._last_shot
        gate = self.gate
        if shot is not None and shot.id == shot_id and "gate" in shot.raw:
            gate = "open" if shot.gate == "open" else None
        confirmed = self._gate_ok
        self.gate = "closed" if self.gate is not None else None  # R12: closes at the shot
        self._gate_ok = self._gate_unknown = self._gate_old = False
        self.watch = False
        ended_open = self._ended_open_gate
        self._ended_open_gate = None
        if not self.active:
            if gate == "open" and ended_open is not None:
                # A ``stop`` ack can end the arm before the interrupted ``shot`` line arrives.
                before, lit = ended_open
                self._keep_info(number, before, lit)
                self.publish(force=True)
                return
            self.publish()
            return
        if gate != "open":
            self.publish()
            return
        if not confirmed:
            self._gate_opened()  # the ack did not come: the status of this moment
        before = self._gate_before
        if self.gone is not None and self.gone.started_at_ns is None:
            self.core.warn("tee", f"record {self.gone.number}: the gone check did not run")
        this_shot = shot if shot is not None and shot.id == shot_id else None
        self.gone = GoneCheck(
            number,
            before,
            self.raw_stream,
            self.core.boot_id,
            earliest_ns=self._lockout_end_ns(this_shot),
            after_ns=self._trigger_ns(this_shot),
        )
        if not self.raw_stream:
            self._reset_detector()  # review X4: no watch frame of before the shot counts
        self._keep_info(number, before, self._gate_lit)
        self.publish(force=True)

    def _setting_ms(self, shot: Shot | None, name: str, default: int) -> int:
        for settings in (shot.settings if shot is not None else None, self.core.known_settings()):
            value = (settings or {}).get(name)
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                return value
        return default

    def _trigger_ns(self, shot: Shot | None) -> int:
        """The app time of the trigger of the shot (now if not known)."""
        relation = self.core.relation(self.core.boot_id)
        if shot is not None and shot.trigger_us is not None and relation is not None:
            return relation.to_app_ns(shot.trigger_us)
        return self.core.now_ns()

    def _lockout_end_ns(self, shot: Shot | None) -> int:
        """The end of the lock-out of the shot (app time): its trigger, ``radar_post_ms`` and
        ``lockout_ms`` (the settings of the shot record)."""
        trigger = self._trigger_ns(shot)
        post = self._setting_ms(shot, "radar_post_ms", DEFAULT_RADAR_POST_MS)
        lockout = self._setting_ms(shot, "lockout_ms", DEFAULT_LOCKOUT_MS)
        return trigger + (post + lockout) * MS_NS

    def record_tee(self, number: int) -> TeeInfo | None:
        """The object ``tee`` for shot.json when the core builds the record (the gone result
        is in it only if the check was done before; else it follows in labels.json)."""
        return self._infos.get(number)

    def on_shot_record(self, record: ShotRecord) -> None:
        """The camera delay of each camera, from the frames of a shot record. session.json
        keeps it for the next session."""
        for camera in CAMERA_IDS:
            cam = record.cameras.get(camera)
            if cam is None:
                continue
            for fr in cam.frames:
                delay = fr.frame_delay_ms
                if fr.status == "ok" and isinstance(delay, int | float) and 0 <= delay < 1000:
                    self._delays[camera].append(round(delay * 1e6))
        self._write_delays()

    def _write_delays(self) -> None:
        if not self._may_save_delays():
            return
        delays = {c: statistics.median(d) / MS_NS for c, d in self._delays.items() if d}
        if all(abs(v - self._written_ms.get(c, -1e9)) < DELAY_WRITE_MS for c, v in delays.items()):
            return
        self._written_ms.update(delays)
        for camera in delays:
            self._sources[camera] = self._source(camera)
        values, session = dict(self._written_ms), self.core.session
        sources = {c: v for c, v in self._sources.items() if c in values}

        def write() -> None:
            session.update(extra=with_camera_delays(session.info.extra, values, sources))

        self.core.write_task("session.json camera delay", write)

    def _end_arm(self, t_ns: int) -> None:
        """The end of the arm: no gate, no watch frames, a status of a new arm is needed for
        ``ball present``; a gone check that did not start does not run."""
        if (
            self.arm_prep is not None
            and self.arm_prep.on
            and (
                self.gate == "open"
                or self._gate_ok
                or self._gate_unknown
                or self.core.arm.gate_open_out
            )
        ):
            # Keep the open-gate status for one shot if a ``stop`` ack arrives before its
            # ``shot`` line.
            if self._gate_ok:
                before, lit = self._gate_before, bool(self._gate_lit)
            else:
                run = self.runs[-1] if self.runs else None
                lit = bool(run.lit if run is not None else self.arm_prep.want.lit)
                lit = lit and not self.raw_stream
                before = self.status
            self._ended_open_gate = (before, lit)
        else:
            self._ended_open_gate = None
        self._blocked.arm_ended()
        self._close_runs(t_ns)
        self.gate, self.watch, self.gate_missing = None, False, False
        self._arm_from_ns = self.core.now_ns()
        self._gate_ok = self._gate_unknown = self._gate_old = False
        self._gate_before = self._gate_lit = None
        self.arm_prep = None
        g = self.gone
        if g is not None and g.started_at_ns is None:
            self.gone = None
        elif g is not None and not g.submitted:
            self._submit_gone()  # with the frames that it has, before the reset
        self._clear_status()
        self._configure()
        self._trigger_rate()
        self.publish(force=True)

    def _clear_status(self) -> None:
        self.status = None
        self._status_since_s = None
        self._epoch += 1
        self._not_placed_since = None
        self._moving_since = None
        self._absent_sent = False
        self._present_refused_ns = None
        self._reset_detector()

    def on_restart(self) -> None:
        self._blocked.restarted(self.core.now_ns())
        self.detectors_known(False)
        self.sync_arm()
        self._end_arm(self.core.now_ns())
        self._ended_open_gate = None
        self.gone = None
        self._idle_key = None
        self.idle_prep = None
        self._light_settings = False

    def on_link(self) -> None:
        # A lost link does not end the watch runs of an arm: the firmware can continue them
        # (the frames still come). The records of the end (watch stop, state) close them.
        core = self.core
        if not core.link_ready:
            self._link_losses += 1
        if not core.link_ready and self.gate is not None:
            self._gate_old = True
        if (
            not core.link_ready
            and self._open_run() is None
            and (self.active or self.gate is not None)
        ):
            self._lost.link_lost(core.now_ns())
        if not core.link_ready and not core.arm.armed:
            # Review X7: no arm (the firmware cannot have a gate open): no gate, no run.
            self._close_runs(core.now_ns())
            self.gate, self.watch = None, False
            self._gate_ok = self._gate_unknown = self._gate_old = False
        elif (
            core.link_ready
            and core.arm.armed
            and (self._gate_unknown or (self.gate == "open" and not self._gate_ok))
        ):
            # Review N8: the gate can be open without a confirmed opening: close it.
            why = self._absent_retry[1] if self._absent_retry else "the link is ready again"
            self._absent_retry = (core.now_ns(), why)
            self._retry_absent(core.now_ns(), at_once=True)
        self._trigger_rate()
        self.publish(force=True)

    def on_camera_connected(self, camera: CameraId) -> None:
        """A camera (re)connected: it can be another device; measure its delay again. A
        saved delay counts only at the first connect, and only for the same camera."""
        self._delays[camera].clear()
        self._learned.pop(camera, None)
        if camera in self._connected_once:
            self._saved.pop(camera, None)  # review N7: a reconnect forgets the saved delay
        self._connected_once.add(camera)
        self._match_saved(camera)
        self._examine_zones(camera)

    def _examine_zones(self, camera: CameraId) -> None:
        """The rotation of ``camera`` is known now, or it changed: which zones the core uses. The
        only place for this check, for a connect and for a change of the rotation."""
        self._check_kept(camera)
        self._use_zones()

    def on_camera_rotation(self, camera: CameraId, old: int | None) -> None:
        """The camera turns its frames by another angle from now on (issue #556). Nothing from the
        frames of before counts, and the zones are examined again. ``old``: the rotation from
        before, or None. The camera delay stays: it is the same camera.

        No arm is possible at the change itself, but the core can handle a ``Ready`` between the
        change and this event. Then this event comes in that arm, which was prepared with the zones
        of the old rotation. If no zone stays, the tee watcher reports no ball and the app does not
        open the ball gate. A warning tells the user to push Stop and R (``core/rotation.py``)."""
        self._close_runs(self.core.now_ns())
        self._ended_open_gate = None
        self._stream_fed.pop(camera, None)
        saved = self.saved_config
        if camera in self.config.zones and camera not in saved.rotations and old is not None:
            # A zone without a saved rotation (an older file) was correct until now: it is a
            # zone of the old rotation.
            self.saved_config = dataclasses.replace(
                saved, rotations={**saved.rotations, camera: old}
            )
            self._write_settings()  # the analysis and a continued session need it too
        self._clear_status()
        self._examine_zones(camera)
        self.publish(force=True)

    # ================================================================== watch runs

    def _run_start(self, run: WatchRun) -> int | None:
        """The app time of frame 0, with the clock relation of now (the clocks drift)."""
        relation = self.core.relation(run.boot_id)
        return None if relation is None else relation.to_app_ns(run.start_us)

    def _open_run(self) -> WatchRun | None:
        run = self.runs[-1] if self.runs else None
        return run if run is not None and run.stop_ns is None else None

    def _close_runs(self, t_ns: int, hold: bool = False) -> None:
        # The frames at the end wait for the shot record until radar_post_ms + lockout_ms +
        # 0.5 s (review N15); the shot record resolves them earlier.
        post = self._setting_ms(None, "radar_post_ms", DEFAULT_RADAR_POST_MS)
        post += self._setting_ms(None, "lockout_ms", DEFAULT_LOCKOUT_MS)
        wait = post * MS_NS + round(HOLD_AFTER_POST_S * S_NS)
        self._lost.ended(t_ns, 0 if hold else self._lost_tail_ns())
        for run in self.runs:
            if run.stop_ns is None:
                run.stop_ns = t_ns
                if hold:
                    run.hold = True
                    run.hold_until_ns = t_ns + wait
            elif hold and not run.hold and not run.resolved and run is self.runs[-1]:
                # A record of the gate after a first end (for example the state record).
                run.hold = True
                run.hold_until_ns = run.stop_ns + wait

    def _known_delay(self, camera: CameraId) -> float | None:
        samples = self._delays[camera]
        if samples:
            return float(statistics.median(samples))
        if camera in self._learned:
            return self._learned[camera]
        return self._stored.get(camera)

    def _delay_ns(self, run: WatchRun, camera: CameraId) -> float:
        """The camera delay of the run: the last value of the run, else the known delay."""
        if camera in run.delay:
            return run.delay[camera]
        return camera_delay(None, self._known_delay(camera), run.period_ns)

    def _update_delay(self, run: WatchRun, camera: CameraId, start: int) -> float:
        """After a new frame: the phase of the recent frames, near the last value of the run
        (a drift of the clocks moves it slowly), else near the known delay."""
        times = run.times.get(camera)
        phase = watch_phase(times, start, run.period_ns) if times else None
        ref = run.delay.get(camera, self._known_delay(camera))
        d = camera_delay(phase, ref, run.period_ns)
        run.delay[camera] = d
        return d

    def _raw_index(self, run: WatchRun, camera: CameraId, t_ns: int, start: int) -> int:
        return round((t_ns - start - self._delay_ns(run, camera)) / run.period_ns)

    def _unknown_periods_ns(self, run: WatchRun, camera: CameraId, start: int) -> int:
        """Review N6: while the whole periods of the camera delay are not known (no shot
        record, no index fix, no saved delay), the last frames of a run can come up to
        (first frame of the run - start) later than the phase tells: the whole periods of
        that time (at most ``UNKNOWN_DELAY_MAX_PERIODS``)."""
        if self._known_delay(camera) is not None or run.shift.get(camera):
            return 0
        first = run.first_ns.get(camera)
        if first is None:
            return 0
        p = run.period_ns
        d = self._delay_ns(run, camera)
        whole = max(0, round((first - start - d) / p))
        return min(whole, UNKNOWN_DELAY_MAX_PERIODS) * p

    def _last_delay(self, run: WatchRun, camera: CameraId, start: int) -> tuple[int, int]:
        """The camera delay for the last frames of a run, and the whole periods that are not
        known."""
        d = round(self._delay_ns(run, camera))
        learned = self._learned.get(camera)
        if run.shift.get(camera) and learned is not None:
            d = max(d, round(learned))  # the index fix of this run tells the whole periods
        return d, self._unknown_periods_ns(run, camera, start)

    def _bounds(self, run: WatchRun, camera: CameraId, now: int) -> tuple[int, int, int] | None:
        """(first, last, take up to) frame times of the run for a camera, or None."""
        start = self._run_start(run)
        if start is None:
            return None
        p = run.period_ns
        lo = start - p // 4
        if run.stop_ns is None:
            return lo, 2**62, 2**62
        d, ext = self._last_delay(run, camera, start)
        f_last = start + max(0, (run.stop_ns - start) // p) * p
        if not run.hold:
            hi = self._before_next_run(run, f_last + d + ext + p // 4)
            return lo, hi, hi
        hi = self._before_next_run(run, f_last + d + ext + p // 2)
        if not run.resolved and run.hold_until_ns is not None and now >= run.hold_until_ns:
            run.resolved = True  # no shot record: the waiting frames are watch frames
        if not run.resolved:
            return lo, hi, f_last + d - p // 4 - 1
        split = run.split_ns.get(camera)
        if split is not None:
            hi = min(hi, split - 1)
        return lo, hi, hi

    def _before_next_run(self, run: WatchRun, hi: int) -> int:
        """The end of a run is before the first frame time of the next run."""
        runs = list(self.runs)
        i = next((k for k, r in enumerate(runs) if r is run), None)
        if i is not None and i + 1 < len(runs):
            nxt = runs[i + 1]
            start = self._run_start(nxt)
            if start is not None:
                return min(hi, start - nxt.period_ns // 4 - 1)
        return hi

    def is_watch_frame(self, frame: Frame) -> bool:
        """A frame in a watch run: it never becomes an orphan frame."""
        now = self.core.now_ns()
        for run in self.runs:
            bounds = self._bounds(run, frame.camera, now)
            if bounds is not None and bounds[0] <= frame.t_ns <= bounds[1]:
                return True
        return False

    def _lost_start(self) -> bool:
        """A record tells that watch frames run: True if their start record is lost or late. Not
        while the gate is open or an opening is on its way: the record is of before it."""
        opening = self.gate == "open" or self.core.arm.gate_open_out
        return not opening and self._open_run() is None

    def _lost_delay_ns(self, camera: CameraId) -> int:
        """The first watch frame of a run without a start record comes this much, or more, after
        its camera trigger: the known camera delay minus a quarter period (0: not known)."""
        d = self._known_delay(camera)
        return 0 if d is None else max(0, round(d) - S_NS // WATCH_HZ // 4)

    def _lost_tail_ns(self) -> int:
        """The last watch frames of a run without a start record come this much after its end: the
        camera delay (the largest one, if it is not known) and a quarter period."""
        p = S_NS // WATCH_HZ
        known = [self._known_delay(c) for c in CAMERA_IDS]
        delays = [UNKNOWN_DELAY_MAX_PERIODS * p if d is None else round(d) for d in known]
        return max(delays) + p // 4

    def drop_frame(self, frame: Frame) -> bool:
        """A trigger-mode frame that nobody took: True if it is a watch frame, also one of a run
        whose start record was lost (``tee_lost``). Call it once for each frame."""
        return self.is_watch_frame(frame) or self._lost.drop(frame)

    def _tell_lost(self, now_ns: int | None) -> None:
        """One message for the times with a lost start record, when their last frames are gone, and
        one line of events.jsonl for each of them."""
        spans = self._lost.report(now_ns)
        for span in spans:
            count = {str(c): span.dropped.get(c, 0) for c in CAMERA_IDS}
            self.core.jsonl_watch_frames_dropped(count, span.dropped_ns)
        if spans:
            self.core.warn("tee", LOST_TEXT.format(n=sum(s.count for s in spans)))

    def collect(self) -> None:
        """Trigger mode: take the watch frames from the camera rings and feed them (one feed
        job for each run). Stream mode: ``_collect_windows``."""
        now = self.core.now_ns()
        stream = self.session_mode() == "stream"
        for run in list(self.runs):
            if run.done:
                continue
            start = self._run_start(run)
            if start is None:
                continue
            if (
                run.stop_ns is not None
                and now - run.stop_ns > 2 * S_NS
                and (not run.hold or run.resolved)
            ):
                run.done = True  # its last frames arrived long ago (they expire as watch frames)
            if stream:
                self._collect_windows(run, start, now)
                continue
            items: list[_Item] = []
            for camera in CAMERA_IDS:
                bounds = self._bounds(run, camera, now)
                if bounds is None:
                    continue
                lo = max(bounds[0], run.cursor.get(camera, bounds[0]))
                hi = min(bounds[2], now + S_NS)
                while lo <= hi:
                    frame = self.core.frames.first_between(camera, lo, hi)
                    if frame is None:
                        break
                    taken = self.core.frames.take_first_between(camera, frame.t_ns, frame.t_ns)
                    lo = frame.t_ns + 1
                    if taken is None:
                        continue
                    run.last_ns[camera] = taken.t_ns
                    run.first_ns.setdefault(camera, taken.t_ns)
                    run.times.setdefault(camera, deque(maxlen=PHASE_FRAMES)).append(taken.t_ns)
                    self._update_delay(run, camera, start)
                    items.append(_Item(camera, taken, self._lit(run, camera, taken.t_ns, start)))
                run.cursor[camera] = lo
            if items:
                items.sort(key=lambda it: it.frame.t_ns)
                self._feed(items, self._run_id(run))

    def _collect_windows(self, run: WatchRun, start: int, now: int) -> None:
        """Stream mode: the frames of each watch flash whose window is complete (one feed job).
        The frames stay in the rings. A window that the end of the run cuts is not used: its
        frames can have the light of a shot or of a calibration frame."""
        if not run.lit:
            return
        step = run.flash_div * run.period_ns
        margin = round(self.core.config.frame_delivery_margin_s * S_NS)
        items: list[_Item] = []
        while True:
            lo = start + run.window * step
            hi = lo + step
            if now < hi + margin or (run.stop_ns is not None and hi > run.stop_ns):
                break
            run.window += 1
            if now - hi > WINDOW_MAX_AGE_NS:
                continue
            for camera in CAMERA_IDS:
                frames = self.core.frames.between(camera, lo - WINDOW_BEFORE_NS, hi - 1)
                # The light of the next watch flash is not in this window.
                frames = [f for f in frames if not light_from(f, hi)]
                if frames and light_from(frames[-1], lo):
                    run.last_ns[camera] = frames[-1].t_ns
                    items.append(_Item(camera, frames[-1], None, tuple(frames), lo))
        if items:
            self._feed(items, self._run_id(run))

    def _lit(self, run: WatchRun, camera: CameraId, t_ns: int, start: int) -> bool:
        i = self._raw_index(run, camera, t_ns, start) + run.shift.get(camera, 0)
        return run.flash_div > 0 and i % run.flash_div == 0

    def _run_id(self, run: WatchRun) -> int | None:
        for k, v in self._run_ids.items():
            if v is run:
                return k
        return None

    # ================================================================== stream mode

    def feed_stream(self) -> None:
        """The newest stream frame of each camera with a zone, at most 20 each second. Not in an arm
        with watch flashes: there the detector gets the frames of the watch flashes."""
        self._sync_detector()
        if self._detector_off or self.light_arm_or_job:
            return
        if self.watcher is None or not self.enabled or (self.active and not self.raw_stream):
            return
        items: list[_Item] = []
        min_ns = round(S_NS / STREAM_FEED_HZ)
        for camera in self.zone_cameras():
            if self.core.camera_mode(camera) != "stream":
                continue
            frame = self.core.frames.latest(camera)
            if frame is None:
                continue
            last = self._stream_fed.get(camera)
            if last is not None and frame.t_ns - last < min_ns:
                continue
            self._stream_fed[camera] = frame.t_ns
            items.append(_Item(camera, frame, None))
        if items:
            self._feed(items, None)

    # ================================================================== the detector thread

    def _runner(self) -> Jobs:
        if self._jobs is None:
            self._jobs = JobRunner(self.core.put, "core-tee-jobs")
        return self._jobs

    def _submit(self, tag: str, fn: Callable[[], object], **data: Any) -> None:
        try:
            self._runner().submit(tag, fn, **data)
        except RuntimeError as exc:  # closed at the session end
            log.info("tee job %s not run: %s", tag, exc)

    def _feed(self, items: list[_Item], run_id: int | None) -> None:
        if self.light_arm_or_job:
            self._feed_light(items)
            return
        self._sync_detector()
        g = self.gone
        watcher = self.watcher
        if watcher is None or not self.enabled:
            return  # watch frames without the detector: taken from the rings and dropped
        if self._feeds_out >= MAX_FEEDS_OUT:
            self._dropped += len(items)
            if self._dropped == len(items):
                self.core.warn("tee", "The tee watcher is too slow: frames are dropped.")
            self._check_dropped(run_id)
            return
        self._drop_since_ns = None
        # The gone check: only frames after the shot (review X4), the first GONE_FRAMES_S of
        # frames from its start, then gone(before).
        if g is not None and not g.submitted:
            if g.start_ns is None and not g.raw:
                return  # late watch frames of before the shot (the check starts later)
            floor = g.start_ns if g.start_ns is not None else g.after_ns
            items = [it for it in items if it.frame.t_ns >= floor]
            if not items:
                return
        if g is not None and g.start_ns is not None and not g.submitted:
            end = g.start_ns + round(GONE_FRAMES_S * S_NS)
            first = [it for it in items if it.frame.t_ns <= end]
            rest = [it for it in items if it.frame.t_ns > end]
            if first:
                self._submit_feed(watcher, first, run_id)
            if rest:
                self._submit_gone()
                self._submit_feed(watcher, rest, run_id)
            return
        self._submit_feed(watcher, items, run_id)

    def _feed_light(self, items: list[_Item]) -> None:
        """The setup light: only find the frames with the light of a watch flash. No detector, thus
        no status of the tee."""
        if self._feeds_out >= MAX_FEEDS_OUT:
            return
        self._feeds_out += 1
        finder = self._light_finder

        def job() -> tuple[tuple[CameraId, int, Any], ...]:
            images: list[tuple[CameraId, int, Any]] = []
            for it in items:
                if it.window:
                    k = self._lit_index(it)
                    frame = None if k is None else it.window[k]
                else:
                    frame = finder.add(it.frame)
                image = None if frame is None else frame_image(frame)
                if frame is not None and image is not None:
                    images.append((it.camera, frame.t_ns, image))
            return tuple(images)

        self._submit(TAG_LIGHT, job)

    def _check_dropped(self, run_id: int | None) -> None:
        """Feeds dropped for ``DROPPED_FAULT_S`` while the health check is due: the health
        check cannot see the watch flashes, so the problem "No watch frames" (not silence)."""
        now = self.core.now_ns()
        if self._drop_since_ns is None:
            self._drop_since_ns = now
            return
        run = self._run_ids.get(run_id) if run_id is not None else None
        if run is None or not self._health_on(run) or run.stop_ns is not None:
            return
        start = self._run_start(run)
        if start is None or now - start < round(HEALTH_GRACE_S * S_NS):
            return
        if now - self._drop_since_ns >= round(DROPPED_FAULT_S * S_NS):
            self._problem(run, "too_slow", f"{NO_WATCH_FRAMES} (the tee watcher is too slow)")

    def _submit_feed(self, watcher: TeeWatcherLike, items: list[_Item], run_id: int | None) -> None:
        if self._detector_off:
            self._submit_light(watcher, items, run_id)
            return
        self._feeds_out += 1
        epoch = self._epoch
        zones = dict(self.config.zones)

        def job() -> FeedResult:
            views: list[TeeView] = []
            means: list[tuple[CameraId, int, float | None]] = []
            lit_imgs: list[tuple[CameraId, int, Any]] = []
            windows: list[tuple[CameraId, int, bool]] = []
            levels: list[tuple[CameraId, int, float, bool]] = []
            t_last = 0.0
            for it in items:
                if it.window:
                    views += self._feed_window(watcher, it, windows, lit_imgs, levels)
                    t_last = max(t_last, it.frame.t_ns / 1e9)
                    continue
                image = frame_image(it.frame)
                if image is None:
                    continue
                t = it.frame.t_ns / 1e9
                view = watcher.feed(it.camera, t, image, it.lit)
                views.append(view)
                if it.lit is not None:
                    means.append((it.camera, it.frame.t_ns, zone_mean(image, zones.get(it.camera))))
                if it.lit is True or view.flash_seen is True:
                    lit_imgs.append((it.camera, it.frame.t_ns, image))
                if it.lit is True and (level := mean_level(image)) is not None:
                    levels.append((it.camera, it.frame.t_ns, level, True))
                t_last = max(t_last, t)
            status = watcher.status(t_last) if views else None
            return FeedResult(
                tuple(views),
                status,
                run_id,
                epoch,
                tuple(means),
                tuple(lit_imgs),
                tuple(windows),
                tuple(levels),
            )

        self._submit(TAG_FEED, job)

    def _submit_light(
        self, watcher: TeeWatcherLike, items: list[_Item], run_id: int | None
    ) -> None:
        """``_submit_feed`` while the detector is off: the frames with the light of a watch
        flash and the values of the health check. No ball, no status."""
        run = self._run_ids.get(run_id) if run_id is not None else None
        if run is None or not run.lit:
            return  # no light to find
        self._feeds_out += 1
        epoch = self._epoch
        zones = dict(self.config.zones)

        def job() -> FeedResult:
            views: list[TeeView] = []
            means: list[tuple[CameraId, int, float | None]] = []
            lit_imgs: list[tuple[CameraId, int, Any]] = []
            windows: list[tuple[CameraId, int, bool]] = []
            for it in items:
                frame, lit = it.frame, it.lit
                if it.window:
                    k = self._lit_index(it)
                    windows.append((it.camera, it.start_ns, k is not None))
                    if k is None:
                        continue
                    frame, lit = it.window[k], True
                image = frame_image(frame)
                if image is None:
                    continue
                if not it.window:
                    # Trigger mode: the light needs the dark frames too (the index test and the
                    # difference). The view is only for the health check.
                    t = frame.t_ns / 1e9
                    seen = watcher.light(it.camera, t, image, lit)
                    views.append(TeeView(it.camera, t, "dark", None, 0.0, seen))
                    means.append((it.camera, frame.t_ns, zone_mean(image, zones.get(it.camera))))
                if lit:
                    lit_imgs.append((it.camera, frame.t_ns, image))
            return FeedResult(
                tuple(views), None, run_id, epoch, tuple(means), tuple(lit_imgs), tuple(windows)
            )

        self._submit(TAG_FEED, job)

    def _feed_window(
        self,
        watcher: TeeWatcherLike,
        it: _Item,
        windows: list[tuple[CameraId, int, bool]],
        lit_images: list[tuple[CameraId, int, Any]],
        levels: list[tuple[CameraId, int, float, bool]],
    ) -> list[TeeView]:
        """The frames of one watch flash in stream mode (the detector thread): the dark frame before
        the lit frame, then the lit frame. Without a lit frame: the last dark frame."""
        k = self._lit_index(it)
        windows.append((it.camera, it.start_ns, k is not None))
        # The search measured these frames already: the levels come from the cache.
        level = (
            brightest_level(it.window, it.start_ns)
            if k is None
            else mean_level(it.window[k].payload)
        )
        if level is not None:
            levels.append((it.camera, it.start_ns, level, k is not None))
        if k is None:
            feeds = [(it.frame, False)]
        else:
            feeds = [(f, False) for f in it.window[max(0, k - 1) : k]] + [(it.window[k], True)]
        views: list[TeeView] = []
        for frame, lit in feeds:
            image = frame_image(frame)
            if image is None:
                continue
            views.append(watcher.feed(it.camera, frame.t_ns / 1e9, image, lit))
            if lit:
                lit_images.append((it.camera, frame.t_ns, image))
        return views

    def _lit_index(self, it: _Item) -> int | None:
        """The frame of the window with the light (the detector thread), or None."""
        places = self._places[it.camera]
        first = next(k for k, f in enumerate(it.window) if light_from(f, it.start_ns))
        if clocked(it.window[-1]):
            # The frame clock tells the place. A place from times of arrival is not correct here.
            places.clear()
            return lit_frame(it.window, first, it.start_ns + CLOCK_PLACE_NS)
        expected = it.start_ns + round(statistics.median(places)) if places else None
        k = lit_frame(it.window, first, expected)
        if k is not None and not clocked(it.window[k]):
            places.append(it.window[k].t_ns - it.start_ns)
        return k

    def _reset_detector(self) -> None:
        watcher = self.watcher
        if watcher is not None:
            self._submit(TAG_RESET, watcher.reset)

    def _start_gone(self, start_ns: int, now_ns: int) -> None:
        g = self.gone
        if g is None:
            return
        g.start_ns = start_ns
        g.started_at_ns = now_ns
        if g.raw:
            self._reset_detector()  # stream frames arrived while the gate was open

    def _submit_gone(self) -> None:
        g, watcher = self.gone, self.watcher
        if g is None or g.submitted or watcher is None:
            return
        g.submitted = True
        before = g.before
        self._submit(TAG_GONE, lambda: watcher.gone(before), number=g.number)

    def on_job(self, done: JobDone) -> None:
        if done.tag == TAG_FEED:
            self._feeds_out = max(0, self._feeds_out - 1)
            if done.error is not None:
                self.core.warn(
                    "tee", f"tee watcher error: {type(done.error).__name__}: {done.error}"
                )
                return
            if isinstance(done.result, FeedResult):
                self._on_feed(done.result)
        elif done.tag == TAG_LIGHT:
            self._feeds_out = max(0, self._feeds_out - 1)
            if done.error is not None:
                self.core.warn("light", f"the pictures were not examined: {done.error}")
            elif self.light_arm:
                self.core.on_lit_watch_images(done.result)
        elif done.tag == TAG_GONE:
            self._on_gone(done)
        elif done.error is not None:
            self.core.warn("tee", f"tee watcher {done.tag}: {done.error}")

    def _on_feed(self, result: FeedResult) -> None:
        self._sync_detector()
        if result.epoch != self._epoch:
            return  # frames of an arm that ended: the status does not count
        if result.status is not None and not self._status_kept():
            self.status = result.status
        run = self._run_ids.get(result.run_id) if result.run_id is not None else None
        if run is not None:
            self._keep_means(run, result.means)
            if self.session_mode() == "stream":
                self._check_windows(run, result.windows)
            else:
                self._check_flash(run, result.views)
        if result.lit_images and hasattr(self.core, "on_lit_watch_images"):
            self.core.on_lit_watch_images(result.lit_images)
        if result.levels and hasattr(self.core, "on_watch_levels"):
            self.core.on_watch_levels(result.levels)
        self._gate_decision()
        self.publish()

    def _status_kept(self) -> bool:
        """While the gate is open with the ok ack of ``ball present``, no detector result replaces
        the status of the opening (issue #567). ``ball present`` ended the watch frames, but the
        last ones can come to the detector after its reset (``_bounds``: they wait for a ``shot``
        record). The rule also drops the results of frames from before the reset that were still
        in the detector thread, for example of a ball that left during the wait for the ack. The
        status operates again when the gate closes. Not in a raw stream: its frames go on and
        can close the gate."""
        return self._gate_ok and not self.raw_stream

    # ================================================================== health check

    def _health_on(self, run: WatchRun) -> bool:
        return run.lit and not run.faulted and self.active and self._run_start(run) is not None

    def _keep_means(
        self, run: WatchRun, means: tuple[tuple[CameraId, int, float | None], ...]
    ) -> None:
        for camera, t_ns, mean in means:
            if mean is not None:
                run.means.setdefault(camera, deque(maxlen=PHASE_FRAMES)).append((t_ns, mean))

    def _check_flash(self, run: WatchRun, views: tuple[TeeView, ...]) -> None:
        """The lit views after the first 2 s of the run: a problem when each camera with a zone
        shows strobe light in less than 20 % of its lit views of the last 2 s (a view
        without a judgement counts as not seen)."""
        if not self._health_on(run):
            return
        start = self._run_start(run)
        assert start is not None
        grace = start / 1e9 + HEALTH_GRACE_S
        latest = 0.0
        cameras = self.zone_cameras(self._configured)
        for view in views:
            latest = max(latest, view.t)
            if view.t < grace or view.camera not in cameras:
                continue  # review N14: only the cameras with a zone are kept
            seen = run.seen.setdefault(view.camera, deque())
            if self._is_lit_view(run, view):
                seen.append((view.t, view.flash_seen is True))
                while seen and seen[0][0] < view.t - HEALTH_DARK_S:
                    seen.popleft()
                if view.flash_seen is True and self.flash_ok is not True:
                    self.flash_ok = True
        judge_from = max(grace, run.judge_from_s or grace)
        if not cameras or latest - judge_from < HEALTH_DARK_S:
            return
        shares: list[float] = []
        for camera in cameras:
            seen = run.seen.setdefault(camera, deque())
            while seen and seen[0][0] < latest - HEALTH_DARK_S:
                seen.popleft()
            shares.append(sum(ok for _, ok in seen) / len(seen) if seen else 0.0)
        if all(share < HEALTH_MIN_SEEN for share in shares):
            if self._fix_index(run, cameras):
                run.judge_from_s = latest  # 2 s more with the new index
                return
            self._problem(run, "flash_not_seen", FLASH_NOT_SEEN)

    def _check_windows(
        self, run: WatchRun, windows: tuple[tuple[CameraId, int, bool], ...]
    ) -> None:
        """The health check in stream mode, with the same times and the same limit: the share of
        the windows of the last 2 s that have a lit frame. Not each window has one: with the real
        cameras approximately 3 of 4."""
        if not self._health_on(run) or not windows:
            return
        start = self._run_start(run)
        assert start is not None
        latest = max(t for _, t, _ in windows) / 1e9
        judge_from = max(start / 1e9 + HEALTH_GRACE_S, run.judge_from_s or 0.0)
        cameras = self.zone_cameras(self._configured)
        for camera, t_ns, found in windows:
            if camera not in cameras:
                continue
            if found and self.flash_ok is None:
                self.flash_ok = True
            if t_ns / 1e9 >= judge_from:
                run.seen.setdefault(camera, deque()).append((t_ns / 1e9, found))
        if not cameras or latest - judge_from < HEALTH_DARK_S:
            return
        shares: list[float] = []
        for camera in cameras:
            seen = run.seen.setdefault(camera, deque())
            while seen and seen[0][0] < latest - HEALTH_DARK_S:
                seen.popleft()
            shares.append(sum(ok for _, ok in seen) / len(seen) if seen else 0.0)
        if all(share < HEALTH_MIN_SEEN for share in shares):
            self._problem(run, "flash_not_seen", FLASH_NOT_SEEN)

    def _is_lit_view(self, run: WatchRun, view: TeeView) -> bool:
        start = self._run_start(run)
        if start is None:
            return False
        return self._lit(run, view.camera, round(view.t * 1e9), start)

    def _fix_index(self, run: WatchRun, cameras: tuple[CameraId, ...]) -> bool:
        """The index test: if other frames of a camera are the bright ones, correct the index
        of that camera (once for each run and camera), log it, and do not fault now."""
        start = self._run_start(run)
        if start is None or run.flash_div < 2:
            return False
        fixed = False
        for camera in cameras:
            if camera in run.shift:
                continue  # corrected once: a second time is a problem
            samples = [
                (self._raw_index(run, camera, t, start), m) for t, m in run.means.get(camera, ())
            ]
            ranked = best_shift(samples, run.flash_div)
            if not ranked or ranked[0][0] == 0:
                continue
            # Review N16: the difference must stand out of the noise of the zone means (the
            # zone mean of a dark mat can change by less than flash_min_delta).
            noise = shift_noise(samples, run.flash_div, ranked[0][0])
            if ranked[0][1] < max(INDEX_MIN_LEVELS, INDEX_NOISE_FACTOR * noise):
                continue
            shift = ranked[0][0]
            run.shift[camera] = shift
            run.seen.pop(camera, None)
            # Index i + shift: the delay is shift periods shorter, or (div - shift) periods
            # longer (the same index modulo div); a delay is not negative. The next runs use it.
            d = self._delay_ns(run, camera)
            p = run.period_ns
            shorter = d - shift * p
            self._learned[camera] = (
                shorter if shorter >= -p / 4 else d + (run.flash_div - shift) * p
            )
            fixed = True
            self.core.info(
                "tee",
                f"Watch frames of camera {camera.upper()}: the lit frames were not the "
                f"frames of the calculated index. The app corrected the index by {shift} "
                "frame(s).",
            )
        return fixed

    def _check_no_frames(self, run: WatchRun, now_ns: int) -> None:
        """A firmware tick with new frames: each camera with a zone needs a frame in 1 s."""
        if not self._health_on(run):
            return
        start = self._run_start(run)
        assert start is not None
        if now_ns - start < round(HEALTH_GRACE_S * S_NS):
            return
        self.collect()
        limit = round(HEALTH_NO_FRAMES_S * S_NS)
        for camera in self.zone_cameras(self._configured):
            last = run.last_ns.get(camera, start)
            if now_ns - last > limit:
                text = f"{NO_WATCH_FRAMES} (camera {camera.upper()})"
                self._problem(run, "no_frames", text, camera)
                return

    def _problem(
        self,
        run: WatchRun,
        kind: out.TeeProblemKind,
        text: str,
        camera: CameraId | None = None,
    ) -> None:
        run.faulted = True
        full = (
            f"{text}. The app stopped the strobe. Check the cameras, the zones and the strobe. "
            "Push R to arm again."
        )
        self._tell_problem(kind, text, full, camera)

    def _tell_problem(
        self, kind: out.TeeProblemKind, text: str, full: str, camera: CameraId | None = None
    ) -> None:
        self.flash_ok = False
        self._problem_text = text
        self.core.arm.tee_problem(kind, full, camera)
        self.publish(force=True)

    # ================================================================== the gate

    def may_open(self) -> str:
        """Why ``ball present`` must not go now (empty: it may). Any thread: reads only."""
        if not self.active:
            return "The tee watcher does not operate for this arm."
        if self._gate_unknown:
            return "The ball gate is not known: no ack of the last request."
        if self.gate != "closed":
            return "The ball gate is not closed."
        if self.flash_ok is False:
            return self._problem_text
        if self.gone is not None:
            return "The check after the last shot is not complete."
        status, since = self.status, self._status_since_s
        if status is None or status.state != "placed":
            return "The ball is not in the zone and still."
        if since is None or status.t < since:
            return "No tee watcher status of this arm yet."
        if self.core.now_ns() / 1e9 - status.t > STATUS_FRESH_S:
            return "The tee watcher status is old."
        return ""

    def calibration_frames_reason(self, closed: bool) -> str:
        """Why no calibration frames can go now (empty: they can). ``closed``: also the ball
        gate must be closed. Any thread: reads only."""
        if self.light_arm:
            light, board = self.core.light, self.core.board
            of_board = light.has("calibration") and board.in_use
            of_session = light.has("session_calibration") and not board.in_use
            if not (of_board or of_session):
                return (
                    "The strobe is armed only for the setup light. Push Stop, then start the "
                    "calibration step again."
                )
        elif not self.active:
            return (
                "The tee watch does not operate for this arm. Push Stop, then start the "
                "calibration step again."
            )
        if self.gate is None:
            return "The ball gate is not known."
        if closed and (self.gate != "closed" or self._gate_unknown):
            return "The ball gate is not closed."
        return ""

    def _gate_decision(self) -> None:
        self._sync_detector()  # a release of the gate can be the end of the pictures too
        arm = self.core.arm
        now = self.core.now_ns()
        # The rule of the core, not only ``may_open``: while the state "session calibration" holds
        # the gate, a request would be refused at its send, and in the queue it would refuse the
        # command for the calibration frames.
        if self.gate == "closed" and not arm.gate_open_out and not self.core.tee_may_open():
            refused = self._present_refused_ns
            retry_ok = refused is None or now - refused >= round(PRESENT_RETRY_S * S_NS)
            if retry_ok and arm.ball_present():
                self._present_shots = self._shots
                self._present_losses = self._link_losses
                self._lost.ended(now, 0)  # from now on, a shot is possible (issue #585)
        elif self.gate == "open" and self.raw_stream and self.active:
            # Contract section 3, raw stream: 'ball absent' when the ball left the tee for
            # 0.5 s (review N1: not for "moving"; review X3: an old status is "stale").
            status = self.status
            if status is None:
                return
            now_s = now / 1e9
            state = self._fresh_state(status, now_s)
            if state == "moving":
                # F2: "moving" for more than MOVING_ABSENT_S is not a ball on the tee.
                self._not_placed_since = None
                if self._moving_since is None:
                    self._moving_since = status.t
                moving = now_s - self._moving_since
                if moving > MOVING_ABSENT_S and not self._absent_sent:
                    why = f"the ball moved for more than {MOVING_ABSENT_S:.0f} s"
                    self._absent_sent = self._send_absent(why)
                return
            self._moving_since = None
            if state not in LEFT_STATES:
                self._not_placed_since = None
                return
            since = status.t if state == status.state else status.t + STATUS_FRESH_S
            if self._not_placed_since is None:
                self._not_placed_since = since
            if now_s - self._not_placed_since >= ABSENT_AFTER_S and not self._absent_sent:
                self._absent_sent = self._send_absent(f"the ball left the tee ({state})")

    def _send_absent(self, why: str) -> bool:
        """``ball absent``; a failed one goes again (``_retry_absent``)."""
        self._absent_retry = None
        arm = self.core.arm
        sent = arm.ball_absent(why)
        if not sent and not arm.ended and not arm.gate_close_out:
            self._absent_retry = (self.core.now_ns() + round(ABSENT_RETRY_S * S_NS), why)
        return sent

    def _absent_needed(self) -> bool:
        """The gate can be open with no confirmed opening of this app, or the app wants it
        closed: ``ball absent`` again after a failure."""
        return self.core.arm.armed and (self._gate_unknown or self.gate == "open")

    def _retry_absent(self, now_ns: int, at_once: bool = False) -> None:
        retry = self._absent_retry
        if retry is None or not self.core.link_ready:
            return
        if not self._absent_needed():
            self._absent_retry = None
            return
        if at_once or now_ns >= retry[0]:
            self.core.info("tee", f"'ball absent' again ({retry[1]}).")
            self._absent_sent = self._send_absent(retry[1])

    def on_gate_job(self, done: JobDone) -> None:
        now = self.core.now_ns()
        if done.tag == TAG_GATE_OPEN:
            self._on_present_done(done, now)
        elif done.tag == TAG_GATE_CLOSE:
            reply = done.result
            if done.error is not None:
                self.core.warn("link", f"'ball absent' was not done: {done.error}")
                why = str(done.data.get("why", "again"))
                self._absent_sent = False
                self._absent_retry = (now + round(ABSENT_RETRY_S * S_NS), why)
            elif isinstance(reply, Reply) and reply.ok:
                self._absent_retry = None
                if self._gate_unknown:
                    # The console did it after the 'ball present' without an ack: closed now.
                    self._gate_unknown = self._gate_ok = False
                    if self.gate is not None:
                        self.gate = "closed"
        self.publish(force=True)

    def _on_present_done(self, done: JobDone, now: int) -> None:
        reply = done.result
        arm = self.core.arm
        if isinstance(done.error, NOT_SENT_ERRORS):
            self._present_refused_ns = now
            self.core.info("tee", f"'ball present' not sent: {done.error}")
        elif done.error is not None:
            # No ack (a time-out, the link lost during the wait): the firmware possibly opened
            # the gate. Close it; the gate is not known until a record tells it.
            self._present_refused_ns = now
            if arm.controller == "armed" and self.gate is not None:
                self._gate_unknown = True
                self.gate = "open"  # a doubt shows as open: a trigger is possibly live
            self._send_absent("no ack for 'ball present'")
            self.core.warn(
                "tee",
                f"'ball present': no answer ({done.error}). The app closes the ball gate "
                "('ball absent').",
            )
        elif isinstance(reply, Reply) and not reply.ok:
            self._present_refused_ns = now
            self.core.warn("controller", f"'ball present' refused: {reply.text}")
        else:
            self._present_refused_ns = None
            link_lost = self._link_losses != self._present_losses
            same_arm = done.data.get("arm_no") == arm.arm_no
            if self._shots != self._present_shots:
                # Review X5: a shot started after the request (R12 closed the gate at the
                # shot): this ack is old.
                self.core.info("tee", "'ball present' done, but a shot started meanwhile.")
                return
            # Not after a disarm (its state record can come before this result).
            if (
                self.gate is not None
                and not self._gate_ok
                and same_arm
                and arm.controller == "armed"
            ):
                self.gate = "open"  # the ack comes after the gate opened
                self._gate_ok = True
                self._gate_ok_ns = reply.received_ns if isinstance(reply, Reply) else now
                self._gate_unknown = False
                # A link loss after the request: the gate possibly closed since this ack.
                self._gate_old = link_lost
                self._close_runs(now, hold=True)
                self.watch = False
                self._gate_opened()
            self.core.info("tee", reply.text if isinstance(reply, Reply) else "Ball gate open.")

    # ================================================================== the gone check

    def _check_gone_timeout(self, now_ns: int) -> None:
        g = self.gone
        if g is None or g.submitted:
            return
        if g.started_at_ns is None:
            late = round(GONE_STREAM_LATE_S * S_NS)
            if g.raw and g.earliest_ns is not None and now_ns >= g.earliest_ns + late:
                self._start_gone(now_ns, now_ns)  # no state record told the end of the lock-out
            return
        if now_ns - g.started_at_ns >= round(GONE_MAX_WAIT_S * S_NS):
            self._submit_gone()

    def _on_gone(self, done: JobDone) -> None:
        g = self.gone
        number = done.data.get("number")
        if g is not None and g.number == number:
            self.gone = None
        result = done.result
        if done.error is not None or not isinstance(result, GoneResult):
            self.core.warn("tee", f"record {number}: the gone check failed: {done.error}")
            return
        if not isinstance(number, int):
            return
        still = result.state == "still_there"
        utc = self.core.utc_text()

        base = self._infos.get(number) or TeeInfo()
        tee = dataclasses.replace(
            base, gone=result.state, gone_reason=result.reason, gone_frames=result.frames
        )
        self._infos[number] = tee
        added: list[bool] = []

        def update(labels: Labels) -> Labels:
            labels = labels.with_tee(tee)
            if still and not labels.false_trigger:
                labels = lab.set_field(labels, "reports.false_trigger", True, lab.AUTO, utc)
                added.append(True)
            return labels

        # The update runs at once (the label book); ``added`` tells if the report is new.
        self.core.tee_label_change(number, update, "tee watcher", lambda: bool(added))
        if added:
            self.core.warn(
                "tee",
                f"Record {number}: the ball is still on the tee. The app marked it as a false "
                "trigger (Ctrl+Z removes the mark).",
            )
        elif still:
            self.core.info(
                "tee", f"Record {number}: the ball is still on the tee (already reported)."
            )
        else:
            self.core.info("tee", f"Record {number}: ball {result.state} ({result.reason}).")

    # ================================================================== tick and events

    def on_tick(self, now_ns: int) -> None:
        self.sync_arm()
        self._sync_detector()
        self._take_late_zones()
        self._check_idle_settings()
        if self.runs:
            self.collect()
        self.feed_stream()
        self._check_gone_timeout(now_ns)
        if self.status is not None:
            self._gate_decision()
        self._retry_absent(now_ns)
        self._trigger_rate()
        self._tell_lost(now_ns)
        self.publish()  # also a status that became old (review X3)
        self._check_start_lost(now_ns)

    def _fresh_state(self, status: TeeStatus, now_s: float) -> str:
        """The state of a status; "stale" when it is older than ``STATUS_FRESH_S`` and frames
        are due (a raw stream, or watch frames; review X3)."""
        frames_due = self.raw_stream or self.watch
        if frames_due and now_s - status.t > STATUS_FRESH_S:
            return "stale"
        return status.state

    def _shown_status(self) -> TeeStatus | None:
        status = self.status
        if status is None:
            return None
        state = self._fresh_state(status, self.core.now_ns() / 1e9)
        return status if state == status.state else dataclasses.replace(status, state="stale")

    def _event_status(self) -> TeeStatus | None:
        """The status for ``TeeEvent``. After a lost start record, its hint is the reason: the tee
        indicator and the hit state show the hint, and the reason only in the tooltip."""
        status = self._shown_status()
        if self.reason() != START_LOST:
            return status
        if status is None:  # no result in this arm yet
            t = (self._no_start_ns or 0) / 1e9
            return TeeStatus(t, "stale", {}, None, None, 0.0, START_LOST)
        return dataclasses.replace(status, state="stale", hint=START_LOST)

    def _shown_lit(self) -> bool:
        """The open run has watch flashes (firmware truth)."""
        run = self._open_run()
        return bool(self.watch and run is not None and run.lit)

    def _shown_enabled(self) -> bool:
        """Armed: what the firmware does for this arm; else the session setting and the
        protocol."""
        core = self.core
        if core.arm.armed:
            return self.active or self.gate is not None or self.watch
        return self.enabled and core.hello is not None and self.proto3

    def publish(self, force: bool = False) -> None:
        """A ``TeeEvent`` when a value changed, at most 10 each second."""
        self._sample()
        core = self.core
        if not self._no_start():
            self._no_start_ns, self._no_start_tick = None, False
        elif self._no_start_ns is None:
            self._no_start_ns = core.now_ns()
        key = (
            self._shown_enabled(),
            self.reason(),
            self._event_status(),
            self.gate,
            self.watch,
            self._shown_lit(),
            self.flash_ok,
            self.config if self._config_known else None,  # review N2
            self.enabled,
            not (self._gate_unknown or self._gate_old),
            self.kept,
            self.saved_config if self._config_known else None,
            self._ball_pictures.texts(self._status_of_run(), self.config.image_sizes),
        )
        if key == self._event_key:
            self._event_dirty = False
            return
        now = core.now_ns()
        last = self._event_ns
        if not force and last is not None and now - last < round(EVENT_MIN_S * S_NS):
            self._event_dirty = True
            return
        self._event_key, self._event_ns, self._event_dirty = key, now, False
        core.emit(out.TeeEvent(now, *key))

    def close(self, timeout: float) -> None:
        self._tell_lost(None)
        jobs = self._jobs
        if jobs is not None:
            jobs.drop_queued(None)
            jobs.close(timeout)


def _without(config: TeeWatchConfig, drop: set[CameraId]) -> TeeWatchConfig:
    """The config without the zones of the cameras ``drop``."""
    if not drop:
        return config

    def rest(values: Mapping[CameraId, Any]) -> dict[CameraId, Any]:
        return {c: v for c, v in values.items() if c not in drop}

    return dataclasses.replace(
        config,
        zones=rest(config.zones),
        ball_r_ref_px=rest(config.ball_r_ref_px),
        image_sizes=rest(config.image_sizes),
        rotations=rest(config.rotations),
    )


def _rounded(value: float | None, digits: int = 1) -> float | None:
    if value is None or not math.isfinite(value):
        return None
    return round(float(value), digits)


__all__ = [
    "BALL_HOLD_S",
    "FLASH_NOT_SEEN",
    "NO_WATCH_FRAMES",
    "OLD_FIRMWARE",
    "TEE_ACK_S",
    "TEE_SETTINGS",
    "TEE_TAGS",
    "TeeManager",
    "TeePrep",
    "TeeWant",
    "apply_firmware_settings",
    "best_shift",
    "camera_delay",
    "firmware_plan",
    "make_tee_watcher",
    "watch_phase",
]
