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
  becomes an orphan frame.
- **Stream mode.** No watch frames from the firmware. The core feeds the newest stream frame
  of each camera (at most 20 each second) with ``lit`` None.
- **The gate.** When the status is "placed" (the ball is in the zone and still, a status of
  this arm), the core asks the arm manager for ``ball present`` (only for the app's normal
  arm). In stream mode it asks for ``ball absent`` when the ball left the tee for 0.5 s
  (``LEFT_STATES``: not "moving"; a status older than 0.5 s is "stale"), or when the status
  is "moving" for more than 3 s (``MOVING_ABSENT_S``: a ball that a hand took away, or a
  round object that moves in the zone, final check finding F2).
  The ``state`` records give the gate and the watch. A ``state`` record with the gate "open"
  shows the gate as open (the triggers are live), but the core does its work of the gate
  opening only after the ok ack (not after a shot record that came first). No ack (time-out,
  lost link): ``ball absent`` and the gate is not known (shown as open) until a ``state``
  record, a ``watch`` record (R13) or the ack of ``ball absent``. A failed ``ball absent``
  goes again after 1 s, and at once at the link ready.
- **Health check** (trigger mode with watch flashes): after the first 2 s of a run, if the
  lit frames of each camera with a zone show strobe light in less than 20 % of the last 2 s,
  or no watch frames come for 1 s while the firmware counts frames: ``stop`` and a fault (the
  user must push R again).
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
- **The calibration frames** (protocol 6, issue #132). Frame 0 can come 9 ms after the last
  watch trigger, and the next watch run can start a short time after the last frame. The
  frames at the end of the run that they stopped wait for the ``cal`` start record
  (``on_cal``). It gives the limit for each camera: the camera trigger of frame 0 minus
  ``CAL_MARGIN_NS``, plus the camera delay (as the split before a shot). The next run starts
  after the last calibration frame in the same way. The tee watcher never takes a calibration
  frame. The images of each command show the camera delay again (``_find_cal_delays``): a value
  of an earlier command or of the shot records can be old, so it counts only if the images of
  the command cannot show it (one image).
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
import threading
from bisect import insort
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np

from flopshot.cameras.interface import CAMERA_IDS, CameraId, CameraMode, Frame
from flopshot.cameras.rotation import zone_rotation_text
from flopshot.core import outputs as out
from flopshot.core.arm import NOT_SENT_ERRORS, TAG_GATE_CLOSE, TAG_GATE_OPEN, ArmNotSent
from flopshot.core.jobs import JobDone, JobRunner, Jobs
from flopshot.core.safety import SafeLink
from flopshot.core.tee_fw import (
    BALL_HOLD_S,
    OLD_FIRMWARE,
    TEE_ACK_S,
    TEE_SETTINGS,
    WATCH_HZ_TRIGGER,
    TeePrep,
    TeeWant,
    apply_firmware_settings,
    firmware_plan,
)
from flopshot.core.tee_phase import (
    best_shift,
    camera_delay,
    shift_noise,
    watch_phase,
    zone_mean,
)
from flopshot.link.client import Reply
from flopshot.link.protocol import Cal, CalFrame, Shot, State, Watch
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
from flopshot.teewatch.limits import checked_rotation
from flopshot.teewatch.types import (
    GoneResult,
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

# --- Time values (first values: the real setup tunes them) -------------------------------
#: The gone check uses the first 0.5 s of frames after the lock-out.
GONE_FRAMES_S = 0.5
#: The gone check runs also with fewer frames when this time after its start has passed.
GONE_MAX_WAIT_S = 2.0
#: Stream mode: the gone check starts at the latest this time after the end of the lock-out
#: (from the shot record) if no ``state`` record told it.
GONE_STREAM_LATE_S = 1.0
#: Health check: no check in the first 2 s of a run; the lit frames of the last 2 s; a fault
#: when less than this share of them shows strobe light on each camera with a zone; 1 s
#: without a watch frame while the firmware counts frames.
HEALTH_GRACE_S = 2.0
HEALTH_DARK_S = 2.0
HEALTH_MIN_SEEN = 0.2
HEALTH_NO_FRAMES_S = 1.0
#: Stream mode: at most 20 frames each second for each camera.
STREAM_FEED_HZ = 20.0
#: Stream mode: ``ball absent`` when the ball left the tee (``LEFT_STATES``) for this time.
ABSENT_AFTER_S = 0.5
#: The states that show that the ball left the tee (review N1 and X8): not "moving" (a club
#: at address or the takeaway can make the ball "moving" for a moment; the ball is there).
#: A status older than ``STATUS_FRESH_S`` is "stale" (review X3).
LEFT_STATES = frozenset({"no_ball", "outside", "several", "dark", "stale", "off"})
#: Stream mode: ``ball absent`` also when the status is "moving" for more than this time
#: (final check finding F2). A club at address or the takeaway keeps a still ball "placed"
#: (the keep rule of the detector); a "moving" status for this long is not a ball on the tee
#: (for example a ball in a hand that waves, or a ball that a child rolls about).
MOVING_ABSENT_S = 3.0
#: A ``ball absent`` that failed goes again after this time (while the gate can be open).
ABSENT_RETRY_S = 1.0
#: The firmware settings in IDLE that failed go again after this time (review N9).
IDLE_RETRY_S = 5.0
#: Feeds dropped (a slow detector) for this time while the health check is due: a fault.
DROPPED_FAULT_S = 2.0
#: While the whole periods of the camera delay are not known, the end of a run waits for
#: frames up to this many periods later (review N6; the real delays are 0.5 to 2.6 periods).
UNKNOWN_DELAY_MAX_PERIODS = 3
#: The index test: the brightness difference of the best index class must be this many
#: times its noise (the standard error), and at least ``INDEX_MIN_LEVELS`` (review N16).
INDEX_NOISE_FACTOR = 4.0
INDEX_MIN_LEVELS = 0.5
#: TeeEvent: at most 10 each second.
EVENT_MIN_S = 0.1
#: A status older than this does not count for ``ball present``.
STATUS_FRESH_S = 0.5
#: After a refused ``ball present``: wait this time before the next one.
PRESENT_RETRY_S = 1.0
#: The detector thread can fall behind: at most this many feed jobs wait; more frames are
#: dropped (taken from the ring, not fed).
MAX_FEEDS_OUT = 8
#: The frames of a run that ``ball present`` closed wait for the shot record this time after
#: ``radar_post_ms`` + ``lockout_ms`` (then they are watch frames; review N15).
HOLD_AFTER_POST_S = 0.5
#: A frame belongs to the watch run before calibration frames if its camera trigger is this
#: time or more before frame 0. The last watch trigger is 9 ms or more before frame 0 (the end
#: of the watch frame, then 5 ms, controller link 11.3): the middle of the shortest time. A
#: longer time before frame 0 does not change it.
CAL_MARGIN_NS = 4_500_000
#: The camera delay is less than this (the window of a calibration frame starts 20 ms before
#: the camera trigger, the frames are 255 ms apart).
CAL_MAX_DELAY_NS = 235_000_000
#: A watch run gives the camera delay for the calibration frames from this many images on (one
#: image can arrive late).
CAL_MIN_IMAGES = 4
#: A calibration frame whose record was lost can be this much (us) later than its planned time:
#: ``CAL_FRAME_LATE_MAX_US`` (62500 us) and ``CAL_FLASH_WAIT_MAX_US`` (5000 us) of the firmware.
CAL_LATE_US = 67_500
#: The first watch trigger comes this time (us) or more after the last calibration frame.
CAL_TO_WATCH_US = 18_000
#: The limits of the calibration frames change when the measured camera delay changes by this.
CAL_DELAY_STEP_NS = 500_000
#: ``radar_post_ms`` and ``lockout_ms`` if the settings do not give them (firmware defaults).
DEFAULT_RADAR_POST_MS = 100
DEFAULT_LOCKOUT_MS = 500
#: The shot records give the camera delay (frame time minus camera trigger): their median.
DELAY_SAMPLES = 10
#: session.json gets the camera delay again when it changes by this much (ms).
DELAY_WRITE_MS = 0.5
#: The phase of a run: the frame times of the last frames of each camera.
PHASE_FRAMES = 64
#: Keep the recent runs (the frames that leave the rings late are still found).
KEEP_RUNS = 16

NOT_AVAILABLE = "Tee watcher not available"
FLASH_NOT_SEEN = "Watch flash not seen"
NO_WATCH_FRAMES = "No watch frames"
SWITCHED_OFF = "The tee watcher was switched off. Push R to arm again."
MIXED_MODES = (
    "The tee watcher needs the cameras with a zone in one mode (all trigger or all stream)."
)


# ========================================================================== pure parts


def frame_image(frame: Frame) -> np.ndarray | None:
    """The frame as an 8-bit grey array (a JPEG frame is decoded). None if it cannot be."""
    payload = frame.payload
    if isinstance(payload, np.ndarray):
        return payload
    import cv2

    image = cv2.imdecode(np.frombuffer(payload, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
    return image if isinstance(image, np.ndarray) else None


def common_delay(triggers: Sequence[int], images: Sequence[int]) -> float | None:
    """The camera delay (ns) that the images themselves show: the time between trigger and
    image that is the same for the largest number of ``triggers``. None if fewer than two
    triggers agree, or if two different delays are equally good.

    Calibration triggers are 255 ms apart, and a watch trigger is 9 ms or more (and not a
    multiple of 255 ms) from each of them. Thus a delay that takes a watch image for one
    trigger finds no image for the other triggers."""
    limit = CAL_MARGIN_NS
    found = sorted(d for t in triggers for x in images if 0 <= (d := x - t) < CAL_MAX_DELAY_NS)

    def count(delay: int) -> int:
        return sum(any(abs(x - t - delay) <= limit for x in images) for t in triggers)

    counts = [(count(d), d) for d in found]
    best = max((n for n, _ in counts), default=0)
    if best < 2:
        return None
    group = [d for n, d in counts if n == best]
    if group[-1] - group[0] > 2 * limit:
        return None
    centre = statistics.median(group)
    return float(statistics.median(d for d in found if abs(d - centre) <= limit))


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
    #: After calibration frames: the frames of a camera before this time are not of this run.
    from_ns: dict[CameraId, int] = field(default_factory=dict)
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
    #: The health check judges the views from this time (s): the grace, or an index fix.
    judge_from_s: float | None = None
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
class CalCommand:
    """The calibration frames of one ``calframes`` command (``TeeManager.on_cal``)."""

    boot_id: int | None
    number: int | None  # the field ``cal``
    start_us: int  # the planned camera trigger of frame 0
    before: WatchRun | None  # the watch run before the frames
    #: The frames of the command (then those of the end record), and the time between them.
    frames: int = 0
    period_us: int = 0
    after: WatchRun | None = None  # the first watch run after them
    #: The camera triggers of the ``calframe`` records that came (controller time).
    triggers_us: list[int] = field(default_factory=list)
    last_frame: int = -1  # the index of the last record that came
    #: The camera delay (ns) of each camera. No entry: not known yet; then nobody takes a
    #: frame that can be a watch frame or a calibration frame.
    delay: dict[CameraId, float] = field(default_factory=dict)
    #: A camera delay that can be old (an earlier command, the shot records): only for a command
    #: whose images do not show the delay.
    stored: dict[CameraId, float] = field(default_factory=dict)
    #: The cameras with the stored delay in ``delay``: the watch runs keep the limits of a delay
    #: that is not known, so that an old value never gives a calibration frame to them.
    not_sure: set[CameraId] = field(default_factory=set)
    ended: bool = False  # the ``cal`` end record came
    #: The times of the images that can show the camera delay, also of those that a part took;
    #: of these, the images that the tee watcher took; the search in the ring continues here.
    images: dict[CameraId, list[int]] = field(default_factory=dict)
    watch: dict[CameraId, set[int]] = field(default_factory=dict)
    search_ns: dict[CameraId, int] = field(default_factory=dict)
    #: The numbers of triggers and images of the last ``common_delay``.
    tried: dict[CameraId, tuple[int, int]] = field(default_factory=dict)
    #: ``split_ns`` of the run before, from an earlier shot or command.
    split_ns: dict[CameraId, int] = field(default_factory=dict)
    #: The first frame time of the calibration frames, and of the watch frames after them.
    from_ns: dict[CameraId, int] = field(default_factory=dict)
    until_ns: dict[CameraId, int] = field(default_factory=dict)


@dataclass(slots=True)
class GoneCheck:
    """The check after one shot (contract section 3)."""

    number: int
    before: TeeStatus | None
    mode: CameraMode
    boot_id: int | None
    #: Stream mode: the estimated end of the lock-out (app time, from the shot record).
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


@dataclass(frozen=True, slots=True)
class _Item:
    camera: CameraId
    frame: Frame
    lit: bool | None


TAG_FEED = "tee_feed"
TAG_RESET = "tee_reset"
TAG_GONE = "tee_gone"
TAG_CONFIG = "tee_config"
TAG_SETTINGS = "tee_settings"
TEE_TAGS = frozenset({TAG_FEED, TAG_RESET, TAG_GONE, TAG_CONFIG})

WatcherFactory = Callable[[], TeeWatcherLike]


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
        #: The settings as the user saved them (session.json). ``config``: the settings in
        #: use, without a zone that was saved with another camera rotation (``_usable``).
        self.saved_config = TeeWatchConfig()
        self.config = TeeWatchConfig()
        self._rotation_warned: set[tuple[CameraId, int, int]] = set()
        self.watcher: TeeWatcherLike | None = None
        self.unavailable = ""  # the reason if the detector is not there
        self._configured: TeeWatchConfig | None = None

        # The arm: the result of the firmware settings of the arm (None: not prepared).
        self.arm_prep: TeePrep | None = None
        self.idle_prep: TeePrep | None = None
        self._idle_key: tuple[Any, ...] | None = None
        self._idle_retry_ns: int | None = None  # a failed IDLE job goes again at this time
        self._settings_out = False
        #: TeeEvent.config only after a SetTeeWatch of this session or the settings of
        #: session.json (review N2): else the windows keep the remembered settings.
        self._config_known = False
        self._started_arm_no: int | None = None  # the arm session that the status is of
        # The settings in IDLE (link job thread) and before an arm (arm job thread) never run
        # at the same time: the order of the contract holds. One lock for the session.
        self._fw_lock = threading.Lock()
        self._arm_no_seen = core.arm.arm_no

        # From the controller (protocol 3 ``state`` and ``watch`` records).
        self.gate: out.TeeGate | None = None  # as shown: "open" also before the ack
        self._gate_ok = False  # the ok ack of ``ball present`` for this opening
        self._gate_unknown = False  # no ack of ``ball present``: not known until a record
        # The link was lost in this arm and no new gate value came. Only for ``TeeEvent``
        # (``gate_known``): the work of the tee watcher does not use it.
        self._gate_old = False
        self.watch = False
        self.runs: deque[WatchRun] = deque(maxlen=KEEP_RUNS)
        self._run_ids: dict[int, WatchRun] = {}
        self._next_run_id = 0
        self._last_shot: Shot | None = None

        # The calibration frames (``on_cal``): the last command; the camera delay that the
        # frames of a command showed, and when; the time of the last shot record with a delay,
        # and the number of samples in ``_delays`` that count (no entry: each one). A watch run
        # counts only if it started after the camera connected and after the last change of its
        # controls (``_delay_from_ns``).
        self._cal: CalCommand | None = None
        self._cal_measured: dict[CameraId, tuple[float, int]] = {}
        self._shot_delay_ns: dict[CameraId, int] = {}
        self._shot_delays: dict[CameraId, int] = {}
        self._delay_from_ns: dict[CameraId, int] = {}

        # The detector results.
        self.status: TeeStatus | None = None
        self.flash_ok: bool | None = None
        self._epoch = 0  # one more at each end of an arm: older results do not count
        self._status_since_s: float | None = None  # a status for ball present from this time
        self._feeds_out = 0
        self._dropped = 0
        self._stream_fed: dict[CameraId, int] = {}

        # The gate and the shot.
        self._present_refused_ns: int | None = None
        self._present_shots = 0  # the shots seen when the last 'ball present' was asked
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

        # TeeEvent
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

    def zone_cameras(self, config: TeeWatchConfig | None = None) -> tuple[CameraId, ...]:
        zones = (config or self.config).zones
        return tuple(c for c in CAMERA_IDS if c in zones)

    def want(self) -> TeeWant:
        """The firmware settings for the next arm (core thread)."""
        mode = self.session_mode()
        reason = self.session_reason()
        on = not reason
        return TeeWant(on, bool(self.config.lit) and on, mode, reason, self.core.boot_id)

    def session_reason(self) -> str:
        """Why the tee watcher cannot operate with the session settings (empty: it can)."""
        if not self.enabled:
            return "The tee watcher is off."
        if self.unavailable:
            return self.unavailable
        if not self.zone_cameras():
            return "No tee zone: set a zone in the setup preview."
        if len(self._zone_modes()) > 1:
            return MIXED_MODES
        if self.core.hello is not None and not self.proto3:
            return OLD_FIRMWARE
        return ""

    @property
    def active(self) -> bool:
        """The tee watcher operates for the arm now (its firmware settings were done)."""
        prep = self.arm_prep
        return prep is not None and prep.on and self.core.arm.controller == "armed"

    def reason(self) -> str:
        reason = self.session_reason()
        armed = self.core.arm.armed
        if reason and not (armed and self.active):
            return reason
        if not self.core.link_ready:
            return "The controller is not connected."
        if self.flash_ok is False:
            return f"{FLASH_NOT_SEEN}. Push R to arm again."
        prep = self.arm_prep if armed else self.idle_prep
        if prep is not None and not prep.on and prep.reason:
            return prep.reason
        if self.core.arm.controller == "bench":
            return "No ball gate in a bench arm."
        return ""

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

    def set_tee_watch(self, enabled: bool, config: TeeWatchConfig) -> None:
        """``SetTeeWatch``: save, configure, send the firmware settings if in IDLE. Off while
        the app's arm uses the tee watcher: ``stop`` (the arm ends; R arms again)."""
        if not isinstance(config, TeeWatchConfig):
            self.core.warn("tee", "SetTeeWatch: the config is not a TeeWatchConfig")
            return
        was_active = self.active
        self._set(bool(enabled), config)
        self._config_known = True
        session = self.core.session
        enabled_now, config_now = self.enabled, self.saved_config

        def write() -> None:
            session.update(extra=with_tee_settings(session.info.extra, enabled_now, config_now))

        self.core.write_task("session.json tee watcher", write)
        self.core.info("tee", "Tee watcher on." if self.enabled else "Tee watcher off.")
        if was_active and self.session_reason():
            self.core.arm.stop("the tee watcher was switched off")
            self.core.warn("tee", SWITCHED_OFF)
        elif self.core.arm.armed:
            self.core.info("tee", "The firmware settings change at the next arm.")
        self._idle_key = None  # send the firmware settings again in IDLE
        self.publish(force=True)

    def _rotation(self, camera: CameraId) -> int | None:
        """The rotation of the frames of an open camera (its settings), or None."""
        try:
            settings = self.core.frames.settings(camera)
        except Exception:
            return None
        if not isinstance(settings, Mapping):
            return None
        return checked_rotation(settings.get("rotation"))

    def _usable(self, config: TeeWatchConfig) -> TeeWatchConfig:
        """The config without the zone of a camera that now turns its frames by another
        rotation than when the user saved the zone: the zone is at the wrong place in the
        image (review F6). A zone without a saved rotation (an older file) or of a camera
        that is not open stays."""
        drop: list[CameraId] = []
        for camera in self.zone_cameras(config):
            saved = config.rotations.get(camera)
            now = self._rotation(camera)
            if saved is None or now is None or saved == now:
                continue
            drop.append(camera)
            key = (camera, saved, now)
            if key not in self._rotation_warned:
                self._rotation_warned.add(key)
                self.core.warn("tee", zone_rotation_text(camera, saved, now))
        if not drop:
            return config

        def without(values: Mapping[CameraId, Any]) -> dict[CameraId, Any]:
            return {c: v for c, v in values.items() if c not in drop}

        return dataclasses.replace(
            config,
            zones=without(config.zones),
            ball_r_ref_px=without(config.ball_r_ref_px),
            image_sizes=without(config.image_sizes),
            rotations=without(config.rotations),
        )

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
        while the tee watcher can operate on protocol 3 (or the controller makes them)."""
        set_rate = getattr(self.core.frames, "set_trigger_rate", None)
        if not callable(set_rate):
            return
        on = self.watch or (
            self.proto3 and not self.session_reason() and self.session_mode() == "trigger"
        )
        hz = float(WATCH_HZ_TRIGGER) if on else 0.0
        if hz == self._trigger_hz:
            return
        self._trigger_hz = hz
        for camera in CAMERA_IDS:
            try:
                set_rate(camera, hz)
            except Exception as exc:
                self.core.warn(f"camera_{camera}", f"trigger rate not set: {exc}")

    def _effective_config(self) -> TeeWatchConfig:
        prep = self.arm_prep if self.core.arm.armed else None
        lit = prep.want.lit if prep is not None and prep.on else self.config.lit
        if self.session_mode() == "stream":
            lit = False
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
    def firmware_lock(self) -> threading.Lock:
        """The lock of the firmware settings before an arm: a job that has it can send a
        ``set``, and no arm from IDLE goes at the same time (protocol 3)."""
        return self._fw_lock

    def arm_prep_fn(self) -> Callable[[SafeLink], object] | None:
        """For the arm job (arm manager): the firmware settings before the arm command. The
        job raises ``ArmNotSent`` if the settings of the controller are not known."""
        if self.core.hello is None or not self.proto3:
            return None
        want = self.want()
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
            return result

        return prep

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
        self.arm_prep = prep
        if prep.unknown:
            self.idle_prep = prep  # the reason shows in IDLE too (the arm did not go)
        # The arm job sent the settings of this want: no second send in IDLE after the arm.
        # A cancelled or unknown result: again in IDLE.
        w = prep.want
        again = prep.unknown or prep.cancelled
        self._idle_key = None if again else (w.boot_id, w.on, w.lit, w.mode)
        self._report_prep(prep, "this arm")
        self.flash_ok = None
        self._configure()
        self.publish(force=True)

    def _report_prep(self, prep: TeePrep, when: str) -> None:
        values: dict[str, Any] = {}
        for name, value, ok, text, old in prep.sent:
            if ok:
                values[name] = value
                if old != value:
                    self.core.jsonl_settings(name, old, value)
            else:
                self.core.warn("controller", f"setting {name} {value} not done: {text}")
        if prep.settings is not None:
            values.update({k: v for k, v in prep.settings.items() if k in TEE_SETTINGS})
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
        key = (core.boot_id, want.on, want.lit, want.mode)
        retry = self._idle_retry_ns
        if key == self._idle_key and (retry is None or core.now_ns() < retry):
            return
        self._idle_key = key
        self._idle_retry_ns = None
        self._settings_out = True
        lock = self._fw_lock

        def job(link: SafeLink) -> TeePrep:
            with lock:
                return apply_firmware_settings(link, want, lambda: core.ending)

        core.submit_link_job(TAG_SETTINGS, job)

    def on_settings_job(self, done: JobDone) -> None:
        self._settings_out = False
        prep = done.result
        retry = self.core.now_ns() + round(IDLE_RETRY_S * S_NS)
        if done.error is not None or not isinstance(prep, TeePrep):
            self.core.warn("tee", f"the tee watcher settings were not sent: {done.error}")
            self._idle_retry_ns = retry  # review N9: again after some seconds, not each tick
            return
        if prep.unknown or prep.cancelled:
            self._idle_retry_ns = retry  # again later (and the arm job checks again)
        self.idle_prep = prep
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
        if self.gate != "open":
            self._absent_sent = False
        if self.session_mode() == "stream" and self._status_since_s is None:
            self._status_since_s = t_ns / 1e9  # stream mode: a status of this arm
        g = self.gone
        if (
            g is not None
            and g.start_ns is None
            and g.mode == "stream"
            and not self.watch
            and g.earliest_ns is not None
            and t_ns >= g.earliest_ns
        ):
            self._start_gone(t_ns, t_ns)  # stream mode: the lock-out ended
        self.publish(force=True)

    def _gate_opened(self) -> None:
        """The core resets the detector and keeps the status of this moment."""
        self._gate_before = self.status
        run = self.runs[-1] if self.runs else None
        trigger = self.session_mode() == "trigger"
        self._gate_lit = bool(trigger and run is not None and run.lit)
        self._not_placed_since = None
        self._moving_since = None
        self._absent_sent = False
        if trigger:
            self._reset_detector()

    def _watch_proves_closed(self) -> None:
        """Firmware R13: watch frames run only with the gate closed. A ``watch`` start or
        tick record ends a doubt about the gate (review N8)."""
        if self._gate_unknown or (self.gate == "open" and not self._gate_ok):
            self._gate_unknown = self._gate_ok = False
            self.gate = "closed" if self.gate is not None else None
            self._absent_retry = None
            self._absent_sent = False
            self.publish(force=True)

    def on_watch(self, t_ns: int, rec: Watch) -> None:
        if rec.ev in ("start", "tick"):
            self._watch_proves_closed()
        if rec.ev == "start":
            if rec.start_us is None or not rec.period_us or rec.period_us <= 0:
                self.core.warn("tee", "a watch start record without start_us or period_us")
                return
            self._arm_started()
            self._close_runs(t_ns)
            run = WatchRun(
                self.core.boot_id, rec.start_us, rec.period_us, max(0, rec.flash_div or 0), t_ns
            )
            self._next_run_id += 1
            self._run_ids[self._next_run_id] = run
            while len(self._run_ids) > KEEP_RUNS:
                self._run_ids.pop(next(iter(self._run_ids)))
            self._after_cal(run)
            self.runs.append(run)
            self.watch = True
            self._gate_ok = False
            start = self._run_start(run)
            if start is not None and self._status_since_s is None:
                self._status_since_s = (start - run.period_ns // 4) / 1e9
            g = self.gone
            if g is not None and g.start_ns is None and g.mode == "trigger" and start is not None:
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
        elif rec.ev == "stop":
            # Before calibration frames: the frames at the end wait for the cal start record.
            self._close_runs(t_ns, hold=rec.why in ("ball present", "calibration"))
            self.watch = False
            self.publish()

    def on_cal(self, t_ns: int, rec: Cal | CalFrame) -> None:
        """The calibration frames (protocol 6): the limits between them and the watch frames.

        A limit needs the camera delay. If no watch run gives it (``_cal_run_delay``), the tee
        watcher takes only the frames before the camera trigger of frame 0, and the frames
        after it wait in the ring until two calibration frames show the delay
        (``_find_cal_delays``)."""
        cal = self._cal
        if isinstance(rec, CalFrame):
            if cal is not None and rec.cal == cal.number and rec.camera_us is not None:
                cal.triggers_us.append(rec.camera_us)
                cal.last_frame = cal.last_frame + 1 if rec.frame is None else rec.frame
            self.collect()
            return
        run = self.runs[-1] if self.runs else None
        if rec.ev == "start" and rec.start_us is not None:
            self._close_runs(t_ns, hold=True)  # no watch frame comes during the frames
            self.watch = False
            self._cal = cal = CalCommand(
                self.core.boot_id,
                rec.cal,
                rec.start_us,
                run,
                frames=rec.frames or 0,
                period_us=rec.period_us or 0,
            )
            if run is not None:
                cal.split_ns = dict(run.split_ns)
            for camera in CAMERA_IDS:
                delay = self._cal_run_delay(camera)
                stored = self._cal_stored_delay(camera)
                if delay is not None:
                    cal.delay[camera] = delay
                elif stored is not None:
                    cal.stored[camera] = stored
                self._cal_limit(cal, camera)
        elif rec.ev == "end" and cal is not None and rec.cal == cal.number:
            cal.ended = True
            if rec.frames is not None:
                cal.frames = rec.frames
        if run is not None and run.hold:
            run.resolved = True  # also an end without a start: the frames are watch frames
        self.collect()

    def _cal_known_delay(self, camera: CameraId) -> float | None:
        """The complete camera delay if this session measured it, else None: the newest watch
        run with images of the camera, else the last calibration frames or the shot records.
        The value of session.json and of the index test do not count: they can be wrong by
        whole periods."""
        delay = self._cal_run_delay(camera)
        return self._cal_stored_delay(camera) if delay is None else delay

    def _cal_newest_run(self, camera: CameraId) -> WatchRun | None:
        """The newest watch run with images of the camera, since it connected and since the last
        change of its controls."""
        since = self._delay_from_ns.get(camera, 0)
        for run in reversed(self.runs):
            first = run.first_ns.get(camera)
            if first is not None and first >= since and self._run_start(run) is not None:
                return run
        return None

    def _cal_run_delay(self, camera: CameraId) -> float | None:
        """The complete camera delay of the newest watch run. A run counts only if its first
        image came less than one period after its frame 0: else the image of frame 0 can be
        lost, or the delay is longer than a period, and the whole periods are not known. A run
        before the calibration frames that showed the delay does not count: they are newer."""
        run = self._cal_newest_run(camera)
        start = None if run is None else self._run_start(run)
        if run is None or start is None:
            return None
        if camera in self._cal_measured and run.last_ns[camera] < self._cal_measured[camera][1]:
            return None
        first = run.first_ns[camera]
        if len(run.times[camera]) >= CAL_MIN_IMAGES and 0 <= first - start < run.period_ns:
            return max(0.0, camera_delay(run.delay[camera], first - start, run.period_ns))
        return None

    def _cal_stored_delay(self, camera: CameraId) -> float | None:
        """The camera delay of the last calibration frames or of the shot records, the newer
        one. It can be old. The newest watch run gives the delay less an unknown number of whole
        periods: a value that does not agree with it is old, and does not count."""
        values: list[tuple[int, float]] = []
        if camera in self._cal_measured:
            delay, t_ns = self._cal_measured[camera]
            values.append((t_ns, delay))
        samples = list(self._delays[camera])
        samples = samples[max(0, len(samples) - self._shot_delays.get(camera, len(samples))) :]
        if samples:
            t_ns = self._shot_delay_ns.get(camera, 0)
            values.append((t_ns, float(statistics.median(samples))))
        run = self._cal_newest_run(camera)
        for t_ns, delay in sorted(values, reverse=True):
            if run is None or run.last_ns[camera] < t_ns:
                return delay
            p = run.period_ns
            if abs((delay - run.delay[camera] + p / 2) % p - p / 2) <= CAL_MARGIN_NS:
                return delay
        return None

    def forget_cal_delay(self, camera: CameraId) -> None:
        """The delay of the calibration frames and of the shot records up to now can be old."""
        self._cal_measured.pop(camera, None)
        self._shot_delays[camera] = 0

    def on_camera_controls(self, camera: CameraId) -> None:
        """The settings of a camera changed (for example the exposure): its delay can be another
        one now. The watch runs that started before do not give it for calibration frames."""
        self.forget_cal_delay(camera)
        self._delay_from_ns[camera] = self.core.now_ns()

    def _cal_limit(self, cal: CalCommand, camera: CameraId) -> None:
        """The limits of the calibration frames of a camera for the watch runs around them."""
        relation = self.core.relation(cal.boot_id)
        if relation is None:
            return
        delay, sure = cal.delay.get(camera), camera not in cal.not_sure
        start = relation.to_app_ns(cal.start_us) - CAL_MARGIN_NS
        limit = start + round(delay or 0.0)
        run = cal.before
        if run is not None:
            split = limit if sure else start
            run.split_ns[camera] = min(split, cal.split_ns.get(camera, split))
            if delay is not None and sure:
                run.delay.setdefault(camera, delay)
        if delay is not None:
            cal.from_ns[camera] = limit
        run = cal.after
        last = None if run is None else self._cal_last_us(cal, run)
        if run is None or last is None:
            return
        if delay is None:  # each of these frames can be the last calibration frame
            run.from_ns[camera] = relation.to_app_ns(last) + CAL_MAX_DELAY_NS
            return
        # The middle between the last calibration frame and frame 0 of the run.
        middle = relation.to_app_ns((last + run.start_us) // 2) + round(delay)
        cal.until_ns[camera] = middle
        latest = relation.to_app_ns(last) + CAL_MAX_DELAY_NS
        run.from_ns[camera] = middle if sure else latest
        run.cursor.pop(camera, None)  # the limit can be earlier than before

    @staticmethod
    def _cal_last_us(cal: CalCommand, run: WatchRun) -> int | None:
        """The camera trigger of the last calibration frame (controller time) for the limit of
        the watch run after the frames, or None (no frame). When the last ``calframe`` records
        are lost: the latest time that the frame can have."""
        came = cal.triggers_us[-1] if cal.triggers_us else None
        lost = cal.frames - 1 - cal.last_frame
        if lost <= 0:
            return came
        latest = cal.start_us + (cal.frames - 1) * cal.period_us
        if came is not None:  # a late frame moves the frames after it
            latest = max(latest, came + lost * cal.period_us)
        latest = min(latest + lost * CAL_LATE_US, run.start_us - CAL_TO_WATCH_US)
        return latest if came is None else max(latest, came)

    def _find_cal_delays(self) -> None:
        """The camera delays from the calibration frames themselves (``common_delay``), for each
        command, also if a delay is known: it can be old. The frames stay in the ring. A stored
        delay counts only when the images did not show the delay up to the end."""
        cal = self._cal
        if cal is None or not cal.triggers_us:
            return
        relation = self.core.relation(cal.boot_id)
        if relation is None:
            return
        now = self.core.now_ns()
        triggers = [relation.to_app_ns(us) for us in cal.triggers_us]
        end = triggers[-1] + CAL_MAX_DELAY_NS
        for camera in CAMERA_IDS:
            t = cal.search_ns.get(camera, triggers[0])
            while (frame := self.core.frames.first_between(camera, t, end)) is not None:
                self._cal_saw(cal, camera, frame.t_ns)
                t = frame.t_ns + 1
            cal.search_ns[camera] = t
            images = cal.images.get(camera, [])
            size = len(triggers), len(images)
            if cal.tried.get(camera) != size:
                cal.tried[camera] = size
                delay = common_delay(triggers, images)
                if delay is not None:
                    self._cal_measured[camera] = delay, now
                    if camera in cal.not_sure:
                        cal.not_sure.discard(camera)
                        del cal.delay[camera]  # the limits of the watch runs change too
                    self._set_cal_delay(cal, camera, delay)
            if camera in cal.delay or camera not in cal.stored:
                continue
            # One image cannot show the delay. With more frames, the last image can still come.
            wait = end + round(self.core.config.frame_delivery_margin_s * S_NS)
            if (cal.ended or cal.after is not None) and (len(triggers) < 2 or now >= wait):
                cal.not_sure.add(camera)
                self._set_cal_delay(cal, camera, cal.stored[camera])

    def _set_cal_delay(self, cal: CalCommand, camera: CameraId, delay: float) -> None:
        old = cal.delay.get(camera)
        if old is None or abs(delay - old) >= CAL_DELAY_STEP_NS:
            cal.delay[camera] = delay
            self._cal_limit(cal, camera)

    @staticmethod
    def _cal_saw(cal: CalCommand, camera: CameraId, t_ns: int) -> None:
        images = cal.images.setdefault(camera, [])
        if t_ns not in images:
            insort(images, t_ns)

    def cal_images(self, camera: CameraId) -> list[int]:
        """The times of the images of a camera after the camera trigger of the first calibration
        frame of the last command, without the watch frames that the tee watcher took."""
        cal = self._cal
        if cal is None:
            return []
        watch = cal.watch.get(camera, set())
        return [t for t in cal.images.get(camera, []) if t not in watch]

    def on_cal_image(self, camera: CameraId, t_ns: int) -> None:
        """The session calibration took this image from the ring: it still shows the delay."""
        if self._cal is not None:
            self._cal_saw(self._cal, camera, t_ns)

    def _after_cal(self, run: WatchRun) -> None:
        """The first watch run after calibration frames: where its frames start."""
        cal = self._cal
        if cal is None or cal.after is not None or cal.boot_id != run.boot_id:
            return
        cal.after = run
        for camera in CAMERA_IDS:
            self._cal_limit(cal, camera)

    def cal_delay(self, camera: CameraId) -> float | None:
        """The camera delay (ns) for the calibration frames of the last command (None: not
        known, or not known yet)."""
        self._find_cal_delays()  # also without a watch run (no ``collect``)
        return None if self._cal is None else self._cal.delay.get(camera)

    def cal_limits(self, camera: CameraId) -> tuple[int | None, int | None]:
        """The frame times of a camera that can be calibration frames of the last command:
        (from, before). None: no limit."""
        cal = self._cal
        return (
            (None, None)
            if cal is None
            else (
                cal.from_ns.get(camera),
                cal.until_ns.get(camera),
            )
        )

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
            self.session_mode(),
            self.core.boot_id,
            earliest_ns=self._lockout_end_ns(this_shot),
            after_ns=self._trigger_ns(this_shot),
        )
        if self.session_mode() == "trigger":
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
                    self._shot_delay_ns[camera] = self.core.now_ns()
                    if camera in self._shot_delays:
                        self._shot_delays[camera] += 1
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
                trigger = self.session_mode() == "trigger"
                lit = bool(trigger and (run.lit if run is not None else self.arm_prep.want.lit))
                before = self.status
            self._ended_open_gate = (before, lit)
        else:
            self._ended_open_gate = None
        self._close_runs(t_ns)
        self.gate, self.watch = None, False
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
        self.sync_arm()
        self._end_arm(self.core.now_ns())
        self._cal = None  # the controller clock starts again
        self._ended_open_gate = None
        self.gone = None
        self._idle_key = None
        self.idle_prep = None

    def on_link(self) -> None:
        # A lost link does not end the watch runs of an arm: the firmware can continue them
        # (the frames still come). The records of the end (watch stop, state) close them.
        core = self.core
        if not core.link_ready and self.gate is not None:
            self._gate_old = True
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
        self.on_camera_controls(camera)
        if camera in self._connected_once:
            self._saved.pop(camera, None)  # review N7: a reconnect forgets the saved delay
        self._connected_once.add(camera)
        self._match_saved(camera)
        # The rotation of the camera is known now: a zone of another rotation is not used.
        usable = self._usable(self.saved_config)
        if usable != self.config:
            self.config = usable
            self._trigger_rate()
            self._configure()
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
        lo = max(start - p // 4, run.from_ns.get(camera, start - p // 4))
        # The command for calibration frames is out: a frame after it can be a calibration
        # frame whose records come later. It waits for the records.
        asked = self.core.calibration.frames_asked_ns()
        wait = 2**62 if asked is None or run is not self.runs[-1] else asked - 1
        if run.stop_ns is None:
            return lo, 2**62, wait
        d, ext = self._last_delay(run, camera, start)
        f_last = start + max(0, (run.stop_ns - start) // p) * p
        if not run.hold:
            hi = self._before_next_run(run, f_last + d + ext + p // 4)
            return lo, hi, hi
        hi = self._before_next_run(run, f_last + d + ext + p // 2)
        if not run.resolved and run.hold_until_ns is not None and now >= run.hold_until_ns:
            run.resolved = True  # no shot record: the waiting frames are watch frames
        if not run.resolved:
            return lo, hi, min(f_last + d - p // 4 - 1, wait)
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

    def collect(self) -> None:
        """Trigger mode: take the watch frames from the camera rings and feed them (one feed
        job for each run)."""
        now = self.core.now_ns()
        self._find_cal_delays()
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
                    if self._cal is not None and taken.t_ns in self._cal.images.get(camera, ()):
                        self._cal.watch.setdefault(camera, set()).add(taken.t_ns)
                    run.last_ns[camera] = taken.t_ns
                    run.first_ns.setdefault(camera, taken.t_ns)
                    run.times.setdefault(camera, deque(maxlen=PHASE_FRAMES)).append(taken.t_ns)
                    self._update_delay(run, camera, start)
                    items.append(_Item(camera, taken, self._lit(run, camera, taken.t_ns, start)))
                run.cursor[camera] = lo
            if items:
                items.sort(key=lambda it: it.frame.t_ns)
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
        """Stream mode: the newest frame of each camera with a zone, at most 20 each second."""
        if self.watcher is None or not self.enabled:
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
            if g.start_ns is None and g.mode == "trigger":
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

    def _check_dropped(self, run_id: int | None) -> None:
        """Feeds dropped for ``DROPPED_FAULT_S`` while the health check is due: the health
        check cannot see the watch flashes, so the fault "No watch frames" (not silence)."""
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
            self._fault(run, f"{NO_WATCH_FRAMES} (the tee watcher is too slow)")

    def _submit_feed(self, watcher: TeeWatcherLike, items: list[_Item], run_id: int | None) -> None:
        self._feeds_out += 1
        epoch = self._epoch
        zones = dict(self.config.zones)

        def job() -> FeedResult:
            views: list[TeeView] = []
            means: list[tuple[CameraId, int, float | None]] = []
            lit_imgs: list[tuple[CameraId, int, Any]] = []
            t_last = 0.0
            for it in items:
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
                t_last = max(t_last, t)
            status = watcher.status(t_last) if views else None
            return FeedResult(tuple(views), status, run_id, epoch, tuple(means), tuple(lit_imgs))

        self._submit(TAG_FEED, job)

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
        if g.mode == "stream":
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
        elif done.tag == TAG_GONE:
            self._on_gone(done)
        elif done.error is not None:
            self.core.warn("tee", f"tee watcher {done.tag}: {done.error}")

    def _on_feed(self, result: FeedResult) -> None:
        if result.epoch != self._epoch:
            return  # frames of an arm that ended: the status does not count
        if result.status is not None:
            self.status = result.status
        run = self._run_ids.get(result.run_id) if result.run_id is not None else None
        if run is not None:
            self._keep_means(run, result.means)
            self._check_flash(run, result.views)
        if result.lit_images and hasattr(self.core, "on_lit_watch_images"):
            self.core.on_lit_watch_images(result.lit_images)
        self._gate_decision()
        self.publish()

    # ================================================================== health check

    def _health_on(self, run: WatchRun) -> bool:
        return (
            run.lit
            and not run.faulted
            and self.active
            and self.session_mode() == "trigger"
            and self._run_start(run) is not None
        )

    def _keep_means(
        self, run: WatchRun, means: tuple[tuple[CameraId, int, float | None], ...]
    ) -> None:
        for camera, t_ns, mean in means:
            if mean is not None:
                run.means.setdefault(camera, deque(maxlen=PHASE_FRAMES)).append((t_ns, mean))

    def _check_flash(self, run: WatchRun, views: tuple[TeeView, ...]) -> None:
        """The lit views after the first 2 s of the run: a fault when each camera with a zone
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
            self._fault(run, FLASH_NOT_SEEN)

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
                continue  # corrected once: a second time is a fault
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
                if self.core.frames.first_between(camera, now_ns - limit, now_ns) is not None:
                    continue  # the frames come: they wait for the calibration records
                self._fault(run, f"{NO_WATCH_FRAMES} (camera {camera.upper()})")
                return

    def _fault(self, run: WatchRun, text: str) -> None:
        run.faulted = True
        self.flash_ok = False
        full = (
            f"{text}. The app stopped the strobe. Check the cameras, the zones and the strobe. "
            "Push R to arm again."
        )
        self.core.arm.app_fault("tee", full)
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
            return FLASH_NOT_SEEN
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
        if not self.active:
            return "The tee watch does not operate for this arm. Switch it on, then push Ready."
        if any(self.core.session_camera_modes.get(c) != "trigger" for c in CAMERA_IDS):
            return "The calibration frames need the two cameras in the trigger mode."
        if self.gate is None:
            return "The ball gate is not known."
        if closed and (self.gate != "closed" or self._gate_unknown):
            return "The ball gate is not closed."
        return ""

    def _gate_decision(self) -> None:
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
        elif self.gate == "open" and self.session_mode() == "stream" and self.active:
            # Contract section 3, stream mode: 'ball absent' when the ball left the tee for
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
                self._gate_unknown = self._gate_old = False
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
            if g.mode == "stream" and g.earliest_ns is not None and now_ns >= g.earliest_ns + late:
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
        self._check_idle_settings()
        if self.runs:
            self.collect()
        self.feed_stream()
        self._check_gone_timeout(now_ns)
        if self.status is not None:
            self._gate_decision()
        self._retry_absent(now_ns)
        self._trigger_rate()
        self.publish()  # also a status that became old (review X3)

    def _fresh_state(self, status: TeeStatus, now_s: float) -> str:
        """The state of a status; "stale" when it is older than ``STATUS_FRESH_S`` and frames
        are due (stream mode, or watch frames in trigger mode; review X3)."""
        frames_due = self.session_mode() == "stream" or self.watch
        if frames_due and now_s - status.t > STATUS_FRESH_S:
            return "stale"
        return status.state

    def _shown_status(self) -> TeeStatus | None:
        status = self.status
        if status is None:
            return None
        state = self._fresh_state(status, self.core.now_ns() / 1e9)
        return status if state == status.state else dataclasses.replace(status, state="stale")

    def _shown_lit(self) -> bool:
        """The open run has watch flashes (firmware truth); stream mode: never."""
        run = self._open_run()
        return bool(self.watch and run is not None and run.lit and self.session_mode() == "trigger")

    def _shown_enabled(self) -> bool:
        """Armed: what the firmware does for this arm; else the session setting and the
        protocol."""
        core = self.core
        if core.arm.armed:
            return self.active or self.gate is not None or self.watch
        return self.enabled and core.hello is not None and self.proto3

    def publish(self, force: bool = False) -> None:
        """A ``TeeEvent`` when a value changed, at most 10 each second."""
        core = self.core
        key = (
            self._shown_enabled(),
            self.reason(),
            self._shown_status(),
            self.gate,
            self.watch,
            self._shown_lit(),
            self.flash_ok,
            self.config if self._config_known else None,  # review N2
            self.enabled,
            not (self._gate_unknown or self._gate_old),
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
        jobs = self._jobs
        if jobs is not None:
            jobs.drop_queued(None)
            jobs.close(timeout)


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
