"""The tee watcher flow of the core (issues #53 and #54, contract section 3). Qt-free.

The parts:

- **Settings.** ``SetTeeWatch`` gives the session settings (on or off, the zones, the still
  time, the watch flashes). The core saves them in session.json (``settings.tee_watch``) and
  configures the detector. The firmware settings (protocol 3) change only in IDLE: the core
  sends them in IDLE (after the stop of the session start, after a restart, after a change)
  and again in each arm job before the arm command (``arm_prep``), in the order of the
  contract.
  If a ``set`` is refused, the tee watcher is off for that arm and ``reason`` tells why.
- **Watch frames (trigger mode).** The ``watch`` records give the schedule: frame i at
  ``start_us + i x period_us``. The core takes each frame of a camera ring whose time is in a
  watch run (with the clock relation and the camera delay), gives it the index and the light
  (lit: ``i mod flash_div = 0``), and feeds it to the detector. The core takes it from the
  ring: a watch frame never goes into a shot record and never becomes an orphan frame.
- **Stream mode.** No watch frames from the firmware. The core feeds the newest stream frame
  of each camera (at most 20 each second) with ``lit`` None.
- **The gate.** When the status is "placed" (the ball is in the zone and still), the core
  asks the arm manager for ``ball present`` (only for the app's normal arm). In stream mode it
  asks for ``ball absent`` when the status leaves "placed" for 0.5 s.
  The ``state`` records give the gate and the watch.
- **Health check** (trigger mode with watch flashes): no strobe light in the lit frames of
  every camera with a zone for 2 s, or no watch frames for 1 s while the firmware counts
  frames, after the first 2 s of a run: ``stop`` and a fault (the user must push Ready again).
- **After a shot.** At the gate opening (the ok ack of ``ball present``) the core resets
  the detector and keeps the status. A shot with the gate open gets the object ``tee`` in
  shot.json (``gone`` null). After the lock-out the first 0.5 s of frames go to the
  detector, then ``gone(before)``; the complete object goes into labels.json (the label
  update of the storage writer: shot.json is never written again). A ball that is still
  there gives the automatic false-trigger report (history source "auto"; key F or undo
  removes it).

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
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np

from flopshot.cameras.interface import CAMERA_IDS, CameraId, CameraMode, Frame
from flopshot.core import outputs as out
from flopshot.core.arm import TAG_GATE_OPEN
from flopshot.core.jobs import JobDone, JobRunner, Jobs
from flopshot.core.safety import SafeLink
from flopshot.link.client import LinkError
from flopshot.link.protocol import Shot, State, Watch
from flopshot.storage import labels as lab
from flopshot.storage.model import Labels, ShotRecord, TeeInfo
from flopshot.storage.tee import read_tee_settings, with_tee_settings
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

# --- Firmware settings (contract sections 2.1 and 3) --------------------------------------
#: The five settings of protocol 3 that the core sets. The design 7.2 restore skips them.
TEE_SETTINGS = ("watch_hz", "watch_flash_div", "watch_flash_width_us", "ball_gate", "ball_hold_s")
#: Contract section 7: 19 Hz and every 2nd frame lit (105.3 ms between the watch flashes,
#: 9.5 each second). The firmware refuses exactly 10 each second (div x period >= 101000 us).
WATCH_HZ_TRIGGER = 19
WATCH_FLASH_DIV_LIT = 2
WATCH_FLASH_WIDTH_US = 12
BALL_HOLD_S = 120

# --- Time values (first values: the real setup tunes them) -------------------------------
#: The gone check uses the first 0.5 s of frames after the lock-out.
GONE_FRAMES_S = 0.5
#: The gone check runs also with fewer frames when this time after its start has passed.
GONE_MAX_WAIT_S = 2.0
#: Health check: no check in the first 2 s of a run; 2 s of lit frames without strobe light;
#: 1 s without a watch frame while the firmware counts frames.
HEALTH_GRACE_S = 2.0
HEALTH_DARK_S = 2.0
HEALTH_NO_FRAMES_S = 1.0
#: Stream mode: at most 20 frames each second for each camera.
STREAM_FEED_HZ = 20.0
#: Stream mode: ``ball absent`` when the status is not "placed" for this time.
ABSENT_AFTER_S = 0.5
#: TeeEvent: at most 10 each second.
EVENT_MIN_S = 0.1
#: A status older than this does not count for ``ball present``.
READY_FRESH_S = 0.5
#: After a refused ``ball present``: wait this time before the next one.
PRESENT_RETRY_S = 1.0
#: The detector thread can fall behind: at most this many feed jobs wait; more frames are
#: dropped (taken from the ring, not fed).
MAX_FEEDS_OUT = 8
#: A closed run: frames to this time after the last scheduled frame (plus the camera delay)
#: are watch frames. Small, so that a frame of a shot right after the gate opened is not one.
TAKE_MARGIN_NS = 15_000_000
#: The shot records give the camera delay (frame time minus camera trigger): their median.
DELAY_SAMPLES = 10
#: Keep the recent runs (the frames that leave the rings late are still found).
KEEP_RUNS = 16

OLD_FIRMWARE = "The controller firmware is older than 0.5.0"
NOT_AVAILABLE = "Tee watcher not available"
FLASH_NOT_SEEN = "Watch flash not seen"
NO_WATCH_FRAMES = "No watch frames"


# ========================================================================== pure parts


def firmware_plan(
    on: bool, lit: bool, mode: CameraMode, current: dict[str, Any] | None
) -> list[tuple[str, int]]:
    """The ``set`` commands of the contract (section 3), in their order.

    On: ``watch_hz 0`` (only if a change), ``watch_flash_div`` (2 if lit, else 0),
    ``watch_hz`` (19 in trigger mode, 0 in stream mode), ``watch_flash_width_us 12``,
    ``ball_gate 1``, ``ball_hold_s 120``. Stream mode has no watch flashes. Off: ``ball_gate
    0``, ``watch_hz 0``, ``watch_flash_div 0``, each only if a change (the defaults of the
    firmware are off: a session without the tee watcher sends nothing more than ``get``).
    """
    if not on:
        off = [("ball_gate", 0), ("watch_hz", 0), ("watch_flash_div", 0)]
        return [(n, v) for n, v in off if current is None or current.get(n) != v]
    plan: list[tuple[str, int]] = []
    if current is None or current.get("watch_hz") != 0:
        plan.append(("watch_hz", 0))
    hz = WATCH_HZ_TRIGGER if mode == "trigger" else 0
    plan += [
        ("watch_flash_div", WATCH_FLASH_DIV_LIT if lit and hz else 0),
        ("watch_hz", hz),
        ("watch_flash_width_us", WATCH_FLASH_WIDTH_US),
        ("ball_gate", 1),
        ("ball_hold_s", BALL_HOLD_S),
    ]
    return plan


@dataclass(frozen=True, slots=True)
class TeeWant:
    """What the core wants from the firmware for the next arm (made in the core thread)."""

    on: bool
    lit: bool
    mode: CameraMode
    reason: str  # why off ("" when on)
    boot_id: int | None


@dataclass(frozen=True, slots=True)
class TeePrep:
    """The result of the firmware settings: ``on`` is True only if each ``set`` was done."""

    want: TeeWant
    on: bool
    reason: str
    #: (name, value, ok, text, old value) for each ``set``.
    sent: tuple[tuple[str, int, bool, str, Any], ...] = ()
    settings: dict[str, Any] | None = None


def apply_firmware_settings(
    link: SafeLink, want: TeeWant, cancel: Callable[[], bool] = lambda: False
) -> TeePrep:
    """``get``, then the ``set`` commands of ``firmware_plan`` (job thread). Never raises.
    ``cancel``: checked before each ``set`` (the session end: ``stop`` is the last command).

    A refused ``set`` with the tee watcher on: the core sends the settings for "off" (the
    gate must not block the shots of an arm without the tee watcher), and the result is off.
    """
    sent: list[tuple[str, int, bool, str, Any]] = []
    try:
        reply = link.request("get")
        current = dict(reply.ack.settings or {}) if reply.ok else None
        if current is not None and "ball_gate" not in current:
            return TeePrep(want, False, OLD_FIRMWARE, (), current)
        for name, value in firmware_plan(want.on, want.lit, want.mode, current):
            if cancel():
                return TeePrep(want, False, "The session ends.", tuple(sent), current)
            old = None if current is None else current.get(name)
            r = link.request(f"set {name} {value}")
            sent.append((name, value, r.ok, r.text, old))
            if r.ok:
                if current is not None:
                    current[name] = value
                continue
            reason = f"The controller refused 'set {name} {value}': {r.text}"
            if want.on:
                for off_name, off_value in firmware_plan(False, False, want.mode, current):
                    if cancel():
                        break
                    old2 = None if current is None else current.get(off_name)
                    r2 = link.request(f"set {off_name} {off_value}")
                    sent.append((off_name, off_value, r2.ok, r2.text, old2))
                    if r2.ok and current is not None:
                        current[off_name] = off_value
            return TeePrep(want, False, reason, tuple(sent), current)
        return TeePrep(want, want.on, want.reason, tuple(sent), current)
    except (LinkError, OSError) as exc:
        return TeePrep(want, False, f"The tee watcher settings were not sent: {exc}", tuple(sent))
    except Exception as exc:  # a job must not raise: the arm command still goes
        log.exception("tee watcher settings")
        return TeePrep(want, False, f"The tee watcher settings failed: {exc}", tuple(sent))


def frame_image(frame: Frame) -> np.ndarray | None:
    """The frame as an 8-bit grey array (a JPEG frame is decoded). None if it cannot be."""
    payload = frame.payload
    if isinstance(payload, np.ndarray):
        return payload
    import cv2

    image = cv2.imdecode(np.frombuffer(payload, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
    return image if isinstance(image, np.ndarray) else None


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
    """The watch frames between one ``watch`` start and its stop."""

    boot_id: int | None
    start_us: int
    period_us: int
    flash_div: int
    created_ns: int
    start_ns: int | None = None  # app time of frame 0 (the clock relation)
    stop_ns: int | None = None  # app time when the run was known to be stopped
    cursor: dict[CameraId, int] = field(default_factory=dict)
    first_ns: dict[CameraId, int] = field(default_factory=dict)
    last_ns: dict[CameraId, int] = field(default_factory=dict)
    dark_since: dict[CameraId, float | None] = field(default_factory=dict)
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
    mode: CameraMode
    boot_id: int | None
    start_ns: int | None = None  # the first frame time that counts
    started_at_ns: int | None = None  # app time when the check started
    submitted: bool = False


@dataclass(frozen=True, slots=True)
class FeedResult:
    views: tuple[TeeView, ...]
    status: TeeStatus | None
    run_id: int | None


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
        self._jobs_given = jobs
        self._jobs: Jobs | None = jobs
        self.enabled = False  # the session setting
        self.config = TeeWatchConfig()
        self.watcher: TeeWatcherLike | None = None
        self.unavailable = ""  # the reason if the detector is not there
        self._configured: TeeWatchConfig | None = None

        # The arm: the result of the firmware settings of the arm (None: not prepared).
        self.arm_prep: TeePrep | None = None
        self.idle_prep: TeePrep | None = None
        self._idle_key: tuple[Any, ...] | None = None
        self._settings_out = False
        # The settings in IDLE (link job thread) and before an arm (arm job thread) never run
        # at the same time: the order of the contract holds.
        self._fw_lock = threading.Lock()

        # From the controller (protocol 3 ``state`` and ``watch`` records).
        self.gate: out.TeeGate | None = None
        self.watch = False
        self.runs: deque[WatchRun] = deque(maxlen=KEEP_RUNS)
        self._run_ids: dict[int, WatchRun] = {}
        self._next_run_id = 0
        self._last_shot: Shot | None = None

        # The detector results.
        self.status: TeeStatus | None = None
        self.flash_ok: bool | None = None
        self._feeds_out = 0
        self._dropped = 0
        self._stream_fed: dict[CameraId, int] = {}

        # The gate and the shot.
        self._present_refused_ns: int | None = None
        self._not_placed_since: float | None = None
        self._absent_sent = False
        self._gate_before: TeeStatus | None = None
        self._gate_lit: bool | None = None
        self.gone: GoneCheck | None = None
        self._infos: dict[int, TeeInfo] = {}  # record number -> the object tee

        # The camera delay (frame time minus camera trigger) from the shot records.
        self._delays: dict[CameraId, deque[int]] = {
            "a": deque(maxlen=DELAY_SAMPLES),
            "b": deque(maxlen=DELAY_SAMPLES),
        }

        # TeeEvent
        self._event_key: tuple[Any, ...] | None = None
        self._event_ns: int | None = None
        self._event_dirty = False

    # ================================================================== state

    @property
    def proto3(self) -> bool:
        hello = self.core.hello
        return hello is not None and (hello.proto or 0) >= 3

    def session_mode(self) -> CameraMode:
        modes = set(self.core.session_camera_modes.values())
        return "stream" if modes == {"stream"} else "trigger"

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
        if reason:
            return reason
        if not self.core.link_ready:
            return "The controller is not connected."
        if self.flash_ok is False:
            return f"{FLASH_NOT_SEEN}: push Ready to arm again."
        prep = self.arm_prep if self.core.arm.armed else self.idle_prep
        if prep is not None and not prep.on and prep.reason:
            return prep.reason
        if self.core.arm.controller == "bench":
            return "No ball gate in a bench arm."
        return ""

    # ================================================================== settings

    def load(self) -> None:
        """At the start: the settings of a session that the app opens again."""
        stored = read_tee_settings(self.core.session.info)
        if stored is None:
            return
        enabled, config, problems = stored
        for text in problems:
            self.core.warn("tee", f"session.json: {text}")
        self._set(enabled, config)

    def set_tee_watch(self, enabled: bool, config: TeeWatchConfig) -> None:
        """``SetTeeWatch``: save, configure, send the firmware settings if in IDLE."""
        if not isinstance(config, TeeWatchConfig):
            self.core.warn("tee", "SetTeeWatch: the config is not a TeeWatchConfig")
            return
        self._set(bool(enabled), config)
        session = self.core.session
        enabled_now, config_now = self.enabled, self.config

        def write() -> None:
            session.update(extra=with_tee_settings(session.info.extra, enabled_now, config_now))

        self.core.write_task("session.json tee watcher", write)
        self.core.info(
            "tee",
            "Tee watcher on." if self.enabled else "Tee watcher off.",
        )
        if self.core.arm.armed:
            self.core.info("tee", "The firmware settings change at the next arm.")
        self._idle_key = None  # send the firmware settings again in IDLE
        self.publish(force=True)

    def _set(self, enabled: bool, config: TeeWatchConfig) -> None:
        self.enabled, self.config = enabled, config
        if enabled and self.watcher is None and not self.unavailable:
            try:
                self.watcher = self._factory()
            except Exception as exc:
                self.unavailable = f"{NOT_AVAILABLE}: {exc}"
                self.core.warn("tee", self.unavailable)
        self._trigger_rate()
        self._configure()

    def _trigger_rate(self) -> None:
        """The camera services permit the watch frames (20 each second) in trigger mode."""
        set_rate = getattr(self.core.frames, "set_trigger_rate", None)
        if not callable(set_rate):
            return
        hz = WATCH_HZ_TRIGGER if self.enabled and self.session_mode() == "trigger" else 0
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

    def arm_prep_fn(self) -> Callable[[SafeLink], object] | None:
        """For the arm job (arm manager): the firmware settings before the arm command."""
        if self.core.hello is None or not self.proto3:
            return None
        want = self.want()
        self._configure()
        core, lock = self.core, self._fw_lock

        def prep(link: SafeLink) -> TeePrep:
            with lock:
                return apply_firmware_settings(link, want, lambda: core.ending)

        return prep

    def on_arm_prep(self, prep: object) -> None:
        if not isinstance(prep, TeePrep):
            return
        self.arm_prep = prep
        # The arm job sent the settings of this want: no second send in IDLE after the arm.
        w = prep.want
        self._idle_key = (w.boot_id, w.on, w.lit, w.mode)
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
                self.core.warn("controller", f"setting {name} {value} refused: {text}")
        self.core.controller_values(values)
        if prep.want.on and not prep.on:
            self.core.warn("tee", f"The tee watcher is off for {when}: {prep.reason}")

    def _check_idle_settings(self) -> None:
        """In IDLE (after the stop of the session start, after a restart, after a change):
        the firmware settings of the session, once for each state."""
        core, arm = self.core, self.core.arm
        if (
            self._settings_out
            or not core.link_ready
            or core.hello is None
            or not self.proto3
            or arm.armed
            or arm.start_unknown
            or arm.stop_pending
            or core.ending
        ):
            return
        want = self.want()
        key = (core.boot_id, want.on, want.lit, want.mode)
        if key == self._idle_key:
            return
        self._idle_key = key
        self._settings_out = True
        lock = self._fw_lock

        def job(link: SafeLink) -> TeePrep:
            with lock:
                return apply_firmware_settings(link, want, lambda: core.ending)

        core.submit_link_job(TAG_SETTINGS, job)

    def on_settings_job(self, done: JobDone) -> None:
        self._settings_out = False
        # The settings in IDLE (link job thread) and before an arm (arm job thread) never run
        # at the same time: the order of the contract holds.
        self._fw_lock = threading.Lock()
        prep = done.result
        if done.error is not None or not isinstance(prep, TeePrep):
            self.core.warn("tee", f"the tee watcher settings were not sent: {done.error}")
            return
        self.idle_prep = prep
        self._report_prep(prep, "the session")
        self.publish(force=True)

    # ================================================================== controller records

    def on_state(self, t_ns: int, rec: State) -> None:
        # Only an armed state record (protocol 3) has the fields gate and watch.
        if rec.state == "idle":
            self._end_arm(t_ns)
            return
        if not rec.has_gate:
            self.gate, self.watch = None, False
            self.publish()
            return
        # Contract section 6: the state record with the gate "open" can come a little before
        # the gate opens (a trigger then is still gated). The core treats the gate as open
        # only after the ok ack of ``ball present`` (on_gate_job).
        if rec.gate == "open":
            self.gate = "open" if self.gate == "open" else "closed"
        else:
            self.gate = "closed" if rec.gate == "closed" else None
        self.watch = bool(rec.watch)
        if not self.watch:
            self._close_runs(t_ns)
        if self.gate != "open":
            self._absent_sent = False
        g = self.gone
        if g is not None and g.start_ns is None:
            if g.mode == "stream" and not self.watch:
                self._start_gone(t_ns, t_ns)  # stream mode: the lock-out ended
            elif g.mode == "trigger" and self.watch:
                run = self._open_run()
                if run is not None:
                    self._start_ns(run)
                start = run.start_ns if run is not None and run.start_ns is not None else t_ns
                self._start_gone(start, t_ns)  # the watch frames started again
        self.publish(force=True)

    def _gate_opened(self) -> None:
        """The core resets the detector and keeps the status of this moment."""
        self._gate_before = self.status
        prep = self.arm_prep
        self._gate_lit = prep.want.lit if prep is not None else None
        self._not_placed_since = None
        self._absent_sent = False
        if self.session_mode() == "trigger":
            self._reset_detector()

    def on_watch(self, t_ns: int, rec: Watch) -> None:
        if rec.ev == "start":
            if rec.start_us is None or not rec.period_us or rec.period_us <= 0:
                self.core.warn("tee", "a watch start record without start_us or period_us")
                return
            self._close_runs(t_ns)
            run = WatchRun(
                self.core.boot_id, rec.start_us, rec.period_us, max(0, rec.flash_div or 0), t_ns
            )
            self._next_run_id += 1
            self._run_ids[self._next_run_id] = run
            while len(self._run_ids) > KEEP_RUNS:
                self._run_ids.pop(next(iter(self._run_ids)))
            self.runs.append(run)
            self._start_ns(run)
            self.watch = True
            g = self.gone
            if g is not None and g.start_ns is None and run.start_ns is not None:
                self._start_gone(run.start_ns, t_ns)
            self.collect()
            self.publish()
        elif rec.ev == "tick":
            run = self._open_run()
            if run is not None and rec.frames is not None:
                if rec.frames > run.fw_frames:
                    self._check_no_frames(run, t_ns)
                run.fw_frames = rec.frames
        elif rec.ev == "stop":
            self._close_runs(t_ns)
            self.watch = False
            self.publish()

    def on_shot_line(self, t_ns: int, rec: Shot) -> None:
        """A ``shot`` record (before the shot assembly): the watch frames ended before it."""
        self._last_shot = rec
        relation = self.core.relation(self.core.boot_id)
        end = t_ns
        if relation is not None and rec.trigger_us is not None:
            end = min(end, relation.to_app_ns(rec.trigger_us))
        self._close_runs(end)

    def on_shot_started(self, number: int, shot_id: int | None) -> None:
        """A new shot record. With the gate open, it gets the object ``tee``."""
        shot = self._last_shot
        gate = self.gate
        if shot is not None and shot.id == shot_id and "gate" in shot.raw:
            gate = "open" if shot.gate == "open" else None
        self.gate = "closed" if self.gate is not None else None  # R12: closes at the shot
        self.watch = False
        if gate != "open" or not self.active:
            self.publish()
            return
        before = self._gate_before
        if self.gone is not None and self.gone.started_at_ns is None:
            self.core.warn("tee", f"record {self.gone.number}: the gone check did not run")
        self.gone = GoneCheck(number, before, self.session_mode(), self.core.boot_id)
        self._infos[number] = TeeInfo(
            gate="open",
            lit=self._gate_lit,
            ready_dx_mm=_rounded(None if before is None else before.dx_mm),
            ready_dy_mm=_rounded(None if before is None else before.dy_mm),
            still_s=_rounded(None if before is None else before.still_for_s, 2),
        )
        while len(self._infos) > KEEP_RUNS:
            self._infos.pop(next(iter(self._infos)))
        self.publish(force=True)

    def record_tee(self, number: int) -> TeeInfo | None:
        """The object ``tee`` for shot.json when the core builds the record (the gone result
        is in it only if the check was done before; else it follows in labels.json)."""
        return self._infos.get(number)

    def on_shot_record(self, record: ShotRecord) -> None:
        """The camera delay of each camera, from the frames of a shot record."""
        for camera in CAMERA_IDS:
            cam = record.cameras.get(camera)
            if cam is None:
                continue
            for fr in cam.frames:
                delay = fr.frame_delay_ms
                if fr.status == "ok" and isinstance(delay, int | float) and 0 <= delay < 1000:
                    self._delays[camera].append(round(delay * 1e6))

    def _end_arm(self, t_ns: int) -> None:
        """IDLE: no gate, no watch frames; a gone check that did not start does not run."""
        self._close_runs(t_ns)
        self.gate, self.watch = None, False
        self.arm_prep = None
        if self.gone is not None and self.gone.started_at_ns is None:
            self.gone = None
        self._configure()
        self.publish(force=True)

    def on_restart(self) -> None:
        self._end_arm(self.core.now_ns())
        self.gone = None
        self._idle_key = None
        self.idle_prep = None

    def on_link(self) -> None:
        if not self.core.link_ready:
            self._close_runs(self.core.now_ns())
        self.publish(force=True)

    # ================================================================== watch runs

    def _start_ns(self, run: WatchRun) -> None:
        if run.start_ns is not None:
            return
        relation = self.core.relation(run.boot_id)
        if relation is not None:
            run.start_ns = relation.to_app_ns(run.start_us)

    def _open_run(self) -> WatchRun | None:
        run = self.runs[-1] if self.runs else None
        return run if run is not None and run.stop_ns is None else None

    def _close_runs(self, t_ns: int) -> None:
        for run in self.runs:
            if run.stop_ns is None:
                run.stop_ns = t_ns

    def _delay_ns(self, run: WatchRun, camera: CameraId) -> int:
        """The camera delay: measured with the shot records if known, else the first frame of
        this run (frame 0 arrives first), else 0."""
        samples = self._delays[camera]
        if samples:
            return int(statistics.median(samples))
        first = run.first_ns.get(camera)
        if first is not None and run.start_ns is not None:
            return max(0, first - run.start_ns)
        return 0

    def _window(self, run: WatchRun, camera: CameraId, margin_ns: int) -> tuple[int, int] | None:
        start = run.start_ns
        if start is None:
            return None
        if run.stop_ns is None:
            return start, 2**62
        last = max(0, (run.stop_ns - start) // run.period_ns)
        return start, start + last * run.period_ns + self._delay_ns(run, camera) + margin_ns

    def is_watch_frame(self, frame: Frame) -> bool:
        """A frame in a watch run (wide margin): it never becomes an orphan frame."""
        for run in self.runs:
            self._start_ns(run)
            window = self._window(run, frame.camera, run.period_ns)
            if window is not None and window[0] <= frame.t_ns <= window[1]:
                return True
        return False

    def collect(self) -> None:
        """Trigger mode: take the watch frames from the camera rings and feed them."""
        now = self.core.now_ns()
        items: list[_Item] = []
        for run in self.runs:
            self._start_ns(run)
            if run.start_ns is None or run.done:
                continue
            if run.stop_ns is not None and now - run.stop_ns > 2 * S_NS:
                run.done = True  # its last frames arrived long ago (they expire as watch frames)
            for camera in CAMERA_IDS:
                window = self._window(run, camera, min(run.period_ns // 2, TAKE_MARGIN_NS))
                if window is None:
                    continue
                lo = max(window[0], run.cursor.get(camera, window[0]))
                hi = min(window[1], now + S_NS)
                while lo <= hi:
                    frame = self.core.frames.first_between(camera, lo, hi)
                    if frame is None:
                        break
                    taken = self.core.frames.take_first_between(camera, frame.t_ns, frame.t_ns)
                    lo = frame.t_ns + 1
                    if taken is None:
                        continue
                    run.first_ns.setdefault(camera, taken.t_ns)
                    run.last_ns[camera] = taken.t_ns
                    items.append(_Item(camera, taken, self._lit(run, camera, taken.t_ns)))
                run.cursor[camera] = lo
        if items:
            items.sort(key=lambda it: it.frame.t_ns)
            run_id = self._run_id(self.runs[-1]) if self.runs else None
            self._feed(items, run_id)

    def _lit(self, run: WatchRun, camera: CameraId, t_ns: int) -> bool:
        assert run.start_ns is not None
        i = round((t_ns - self._delay_ns(run, camera) - run.start_ns) / run.period_ns)
        return run.flash_div > 0 and max(0, i) % run.flash_div == 0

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
            return
        # The gone check: the first GONE_FRAMES_S of frames, then gone(before).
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

    def _submit_feed(self, watcher: TeeWatcherLike, items: list[_Item], run_id: int | None) -> None:
        self._feeds_out += 1

        def job() -> FeedResult:
            views: list[TeeView] = []
            t_last = 0.0
            for it in items:
                image = frame_image(it.frame)
                if image is None:
                    continue
                t = it.frame.t_ns / 1e9
                views.append(watcher.feed(it.camera, t, image, it.lit))
                t_last = max(t_last, t)
            status = watcher.status(t_last) if views else None
            return FeedResult(tuple(views), status, run_id)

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
        if result.status is not None:
            self.status = result.status
        run = self._run_ids.get(result.run_id) if result.run_id is not None else None
        if run is not None:
            self._check_flash(run, result.views)
        self._gate_decision()
        self.publish()

    # ================================================================== health check

    def _health_on(self, run: WatchRun) -> bool:
        return (
            run.lit
            and not run.faulted
            and self.active
            and run.start_ns is not None
            and self.session_mode() == "trigger"
        )

    def _check_flash(self, run: WatchRun, views: tuple[TeeView, ...]) -> None:
        if not self._health_on(run):
            return
        assert run.start_ns is not None
        grace = run.start_ns / 1e9 + HEALTH_GRACE_S
        latest = 0.0
        for view in views:
            if view.flash_seen is None or view.t < grace:
                continue
            latest = max(latest, view.t)
            if view.flash_seen:
                run.dark_since[view.camera] = None
                if self.flash_ok is not True:
                    self.flash_ok = True
            elif run.dark_since.get(view.camera) is None:
                run.dark_since[view.camera] = view.t
        cameras = self.zone_cameras(self._configured)
        if not cameras or latest == 0.0:
            return
        if all(
            (since := run.dark_since.get(c)) is not None and latest - since >= HEALTH_DARK_S
            for c in cameras
        ):
            self._fault(run, FLASH_NOT_SEEN)

    def _check_no_frames(self, run: WatchRun, now_ns: int) -> None:
        """A firmware tick with new frames: each camera with a zone needs a frame in 1 s."""
        if not self._health_on(run):
            return
        assert run.start_ns is not None
        if now_ns - run.start_ns < round(HEALTH_GRACE_S * S_NS):
            return
        self.collect()
        limit = round(HEALTH_NO_FRAMES_S * S_NS)
        for camera in self.zone_cameras(self._configured):
            last = run.last_ns.get(camera, run.start_ns)
            if now_ns - last > limit:
                self._fault(run, f"{NO_WATCH_FRAMES} (camera {camera.upper()})")
                return

    def _fault(self, run: WatchRun, text: str) -> None:
        run.faulted = True
        self.flash_ok = False
        full = (
            f"{text}. The app stopped the strobe. Check the cameras, the zones and the strobe, "
            "then push Ready again."
        )
        self.core.arm.app_fault("tee", full)
        self.publish(force=True)

    # ================================================================== the gate

    def may_open(self) -> str:
        """Why ``ball present`` must not go now (empty: it may). Any thread: reads only."""
        if not self.active:
            return "The tee watcher does not operate for this arm."
        if self.gate != "closed":
            return "The ball gate is not closed."
        if self.flash_ok is False:
            return FLASH_NOT_SEEN
        g = self.gone
        if g is not None:
            return "The check after the last shot is not complete."
        status = self.status
        if status is None or status.state != "placed":
            return "The ball is not in the zone and still."
        if self.core.now_ns() / 1e9 - status.t > READY_FRESH_S:
            return "The tee watcher status is old."
        return ""

    def _gate_decision(self) -> None:
        arm = self.core.arm
        now = self.core.now_ns()
        if self.gate == "closed" and not arm.gate_open_out and not self.may_open():
            refused = self._present_refused_ns
            if refused is None or now - refused >= round(PRESENT_RETRY_S * S_NS):
                arm.ball_present()
        elif self.gate == "open" and self.session_mode() == "stream" and self.active:
            status = self.status
            if status is not None and status.state == "placed":
                self._not_placed_since = None
            elif status is not None:
                if self._not_placed_since is None:
                    self._not_placed_since = status.t
                elif status.t - self._not_placed_since >= ABSENT_AFTER_S and not self._absent_sent:
                    self._absent_sent = arm.ball_absent("the ball left the tee")

    def on_gate_job(self, done: JobDone) -> None:
        now = self.core.now_ns()
        if done.tag == TAG_GATE_OPEN:
            reply = done.result
            if done.error is not None:
                self._present_refused_ns = now
                self.core.info("tee", f"'ball present' not done: {done.error}")
            elif reply is not None and not reply.ok:
                self._present_refused_ns = now
                self.core.warn("controller", f"'ball present' refused: {reply.text}")
            else:
                self._present_refused_ns = None
                same_arm = done.data.get("arm_no") == self.core.arm.arm_no
                # Not after a disarm (its state record can come before this result).
                if self.gate == "closed" and same_arm and self.core.arm.controller == "armed":
                    self.gate = "open"  # the ack comes after the gate opened
                    self._close_runs(now)
                    self.watch = False
                    self._gate_opened()
                self.core.info("tee", reply.text if reply is not None else "Ball gate open.")
        elif done.error is not None:
            self.core.warn("link", f"'ball absent' was not done: {done.error}")
        self.publish(force=True)

    # ================================================================== the gone check

    def _check_gone_timeout(self, now_ns: int) -> None:
        g = self.gone
        if g is None or g.submitted or g.started_at_ns is None:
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

        def update(labels: Labels) -> Labels:
            labels = labels.with_tee(tee)
            if still and not labels.false_trigger:
                labels = lab.set_field(labels, "reports.false_trigger", True, lab.AUTO, utc)
            return labels

        report = "false_trigger" if still else None
        self.core.tee_label_change(number, update, "tee watcher", report)
        if still:
            self.core.warn(
                "tee",
                f"Record {number}: the ball is still on the tee. The app marked it as a false "
                "trigger (Ctrl+Z removes the mark).",
            )
        else:
            self.core.info("tee", f"Record {number}: ball {result.state} ({result.reason}).")

    # ================================================================== tick and events

    def on_tick(self, now_ns: int) -> None:
        self._check_idle_settings()
        if self.runs:
            self.collect()
        self.feed_stream()
        self._check_gone_timeout(now_ns)
        if self.status is not None:
            self._gate_decision()
        if self._event_dirty:
            self.publish()

    def publish(self, force: bool = False) -> None:
        """A ``TeeEvent`` when a value changed, at most 10 each second."""
        core = self.core
        enabled = self.enabled and core.hello is not None and self.proto3
        prep = self.arm_prep if core.arm.armed else None
        lit = prep.want.lit if prep is not None and prep.on else False
        key = (enabled, self.reason(), self.status, self.gate, self.watch, lit, self.flash_ok)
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
    "TEE_SETTINGS",
    "TEE_TAGS",
    "TeeManager",
    "TeePrep",
    "TeeWant",
    "apply_firmware_settings",
    "firmware_plan",
    "make_tee_watcher",
]
