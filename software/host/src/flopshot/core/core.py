"""The core of the capture app: one thread, one input queue (design sections 5, 6, 7, 8, 12).

Inputs (all through ``put``): the items of the link client, the items of the camera
services, the user commands (commands.py), the results of the storage writer
(``WriteResult``) and of the job runners (``JobDone``). A timer tick runs in the same thread.
All state lives in the core thread; there are no locks on it. ``handle`` and ``tick`` are
public so that the tests can drive the core without its thread.

Outputs: core events (outputs.py) to the listeners (and to ``events`` if ``keep_events``);
each completed record to the record consumers (design section 16): first the storage writer,
then the others, then the ``RecordCompleted`` event. A listener runs in the core thread: it
must only put the event in a queue (a console that waits must not stop the core).

The core writes no files (design section 6). events.jsonl lines and session.json changes go
to the storage writer as tasks (``submit_task``), labels.json changes as ``submit_labels``,
in order with the records. The free disk space is read in a job thread. Only
``Session.allocate_record`` runs here: the record number and its ``.partial`` folder exist
from the first line (format 4.1).

The core talks to the controller only through ``SafeLink`` (safety.py), in the link job
thread, so it never waits for an ack. The arm manager (arm.py, milestone 4) is the only part
that arms the strobe: it has its own ``ArmLink`` and its own job runner, which also sends
``stop`` (in order with the arm commands). The rest of the core never arms.
"""

from __future__ import annotations

import dataclasses
import logging
import math
import os
import queue
import re
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from flopshot.calibration.store import calibration_root_for
from flopshot.cameras.interface import CAMERA_IDS, CameraId, CameraMode, Frame
from flopshot.cameras.rotation import rotations_differ_text
from flopshot.cameras.service import CameraEvent, FrameExpired
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.analysis import (
    LIVE_QUEUE_LIMIT,
    LiveAnalysis,
    LiveFailed,
    LiveMessage,
    LiveWrite,
    task_number,
)
from flopshot.core.arm import (
    GATE_OPEN_TIMEOUT_S,
    GATE_TAGS,
    ArmManager,
    ArmPrep,
    check_arm_time,
)
from flopshot.core.arm import TAGS as ARM_TAGS
from flopshot.core.assembly import ShotAssembly
from flopshot.core.calibration import CAL_TAGS, CalibrationManager
from flopshot.core.clock import AppClock
from flopshot.core.config import CoreConfig
from flopshot.core.counts import SessionCounter
from flopshot.core.dumping import DumpManager
from flopshot.core.exposure import (
    CameraExposureCheck,
    FlashSequenceKey,
    assess_camera_exposure,
    exposure_us_from_log2,
    flash_sequence,
    format_us,
    is_log2_s_unit,
)
from flopshot.core.frames import FrameSource
from flopshot.core.jobs import JobDone, JobRunner, Jobs
from flopshot.core.labelling import FAILED, OPEN, WRITING, Change, LabelBook
from flopshot.core.missed import OpenDump
from flopshot.core.safety import Requester, SafeLink
from flopshot.core.shots import CLOSED_SESSION_END, ShotContext
from flopshot.core.tee import TAG_SETTINGS, TEE_SETTINGS, TEE_TAGS, TeeManager, WatcherFactory
from flopshot.link.client import (
    ClockMeasured,
    ControllerRestart,
    LineReceived,
    LinkConnected,
    LinkDisconnected,
    LinkError,
    LinkProblem,
    LinkReady,
    LinkRefused,
    LinkReleased,
    Reply,
)
from flopshot.link.clock import ClockRelation
from flopshot.link.protocol import (
    Ack,
    Dump,
    DumpDet,
    DumpEnd,
    DumpGated,
    DumpRadar,
    Fault,
    Hello,
    Radar,
    Shot,
    ShotDet,
    ShotEnd,
    State,
    Watch,
)
from flopshot.output.integration import (
    OpenGolfSimBridge,
    OpenGolfSimConfig,
    OpenGolfSimSnapshot,
    ShotAnalyzer,
)
from flopshot.storage import labels as lab
from flopshot.storage import names
from flopshot.storage.disk import DiskLevel, DiskStatus, UsageFunction, check_free_space
from flopshot.storage.model import (
    BALL_TYPES,
    AppInfo,
    CameraDevice,
    Labels,
    MissedRecord,
    RadarInfo,
    SessionInfo,
    ShotRecord,
)
from flopshot.storage.session import Session
from flopshot.storage.writer import WriteResult, WriteState

log = logging.getLogger(__name__)

#: The largest number of shot records that wait for the OpenGolfSim output: the records that
#: wait for their live analysis (``LIVE_QUEUE_LIMIT``) and some more.
OGS_PENDING_LIMIT = LIVE_QUEUE_LIMIT + 16

#: The longest wait at the session end for the OpenGolfSim shots of the last live results.
OGS_END_FLUSH_S = 1.0

Record = ShotRecord | MissedRecord
RecordConsumer = Callable[[Record], None]
Listener = Callable[[out.CoreEvent], None]

RESTART_TEXT = (
    "The controller restarted. The strobe is not armed. It uses its default settings until "
    "the app sends the session settings again. Push R again."
)
#: The setup preview changes the camera mode only this time after the last trigger-mode frame:
#: the ``shot`` record of that frame arrives approximately 0.2 s to 0.5 s after the trigger
#: (design 7), and its frame matching uses the mode of the camera service (first value).
PREVIEW_MODE_WAIT_NS = 2_000_000_000

DISCONNECT_TEXT = (
    "The controller is disconnected. The app tries to connect again each 2 s. If the strobe "
    "was armed, it stays armed until the end of its arm time."
)
#: ``ReleaseController`` (design 10.2, issue #195): the texts of the released port.
RELEASED_TEXT = (
    "The controller port is released for the firmware update. The app does not use the port "
    "and does not arm until the update ends."
)
RELEASE_ARMED_TEXT = (
    "The strobe is armed, or an arm command is on its way. Push Stop, then start the firmware "
    "update again."
)
TAKE_BACK_TEXT = "The app connects to the controller again."
#: A settings command while the port is released: nothing goes to the controller.
RELEASED_SETTINGS_TEXT = (
    "Not sent: the controller port is released for the firmware update. Change the settings "
    "after the update."
)
RELEASE_RECORD_TEXT = (
    "A shot record or a missed-shot dump is open. Wait for its end, then start the firmware "
    "update again."
)
#: ``EditRecordAnnotations`` after the session end (issue #339): the storage writer is closed.
ANNOTATIONS_ENDED_TEXT = (
    "The session ended. The image labels were not changed. Do the change again."
)


class RecordSink(Protocol):
    """The storage writer as the core uses it (``StorageWriter`` has these methods)."""

    def submit(self, item: Any) -> None: ...

    def submit_task(self, fn: Callable[[], object], *, name: str) -> None: ...

    def submit_labels(self, number: int, kind: str, labels: Labels) -> None: ...

    def close(self, timeout: float | None = None) -> bool: ...


@dataclass(slots=True)
class Current:
    """The current club, ball type and player of the session (design 8.3)."""

    club: str | None = None
    ball: str | None = None
    player: str | None = None


class Core:
    def __init__(
        self,
        *,
        session: Session,
        clock: AppClock,
        link: Requester | None,
        frames: FrameSource,
        writer: RecordSink,
        config: CoreConfig | None = None,
        camera_modes: dict[CameraId, CameraMode] | None = None,
        current: Current | None = None,
        consumers: Sequence[RecordConsumer] = (),
        listeners: Sequence[Listener] = (),
        link_jobs: Jobs | None = None,
        disk_jobs: Jobs | None = None,
        arm_jobs: Jobs | None = None,
        gate_jobs: Jobs | None = None,
        stop_jobs: Jobs | None = None,
        tee_jobs: Jobs | None = None,
        tee_factory: WatcherFactory | None = None,
        disk_usage: UsageFunction | None = None,
        data_root: Path | None = None,
        app: AppInfo | None = None,
        keep_events: bool = False,
        opengolfsim: OpenGolfSimConfig | None = None,
        shot_analyzer: ShotAnalyzer | None = None,
        opengolfsim_bridge: OpenGolfSimBridge | None = None,
        calibration_root: Path | None = None,
        live_analysis: bool | LiveAnalysis = False,
    ) -> None:
        self.session = session
        self.clock = clock
        self.config = config or CoreConfig()
        self.frames = frames
        self.session_id = session.session_id
        self.app = app or session.info.app
        self.inbox: queue.Queue[object] = queue.Queue()
        self.events: queue.Queue[out.CoreEvent] | None = queue.Queue() if keep_events else None
        self.ended = False  # ``put`` reads it in other threads
        self._ending = False
        self._link = SafeLink(link) if link is not None else None
        # Reconnect (design 12): the LinkClient opens the port at once. Only this method.
        self._reconnect_link: Callable[[], None] | None = getattr(link, "reconnect_now", None)
        # The firmware update (design 10.2, ReleaseController): only these two methods.
        self._release_link: Callable[[], None] | None = getattr(link, "release_port", None)
        self._resume_link: Callable[[], None] | None = getattr(link, "resume_port", None)
        #: The port name of the link (from ``LinkConnected``), or None before the first open.
        self.link_port: str | None = None
        #: ``ReleaseController(True)`` is in force: no use of the port and no arm.
        self.link_released = False
        self._writer = writer
        self._consumers = list(consumers)
        self._listeners = list(listeners)
        self._link_jobs: Jobs = link_jobs or JobRunner(self.put, "core-link-jobs")
        self._disk_jobs: Jobs = disk_jobs or JobRunner(self.put, "core-disk-jobs")
        self._disk_usage = disk_usage
        self._data_root = Path(data_root) if data_root is not None else session.folder

        self.camera_modes: dict[CameraId, CameraMode] = dict(
            camera_modes or {"a": "trigger", "b": "trigger"}
        )
        # The modes of the session: the cameras go back to them when the preview closes.
        self.session_camera_modes: dict[CameraId, CameraMode] = dict(self.camera_modes)
        self.preview_open = False
        self.camera_connected: dict[CameraId, bool] = {"a": False, "b": False}
        self._camera_devices: dict[str, CameraDevice | None] = {}
        self._camera_settings: dict[str, dict[str, Any] | None] = {}
        # Cameras whose settings in session.json wait for the first frame (pixels, format).
        self._settings_after_frame: set[CameraId] = set()
        # SetCameraControls: for each camera, in order, the settings before the change and the
        # wanted controls, until the camera service applies them (one event each).
        self._controls_wanted: dict[CameraId, list[_ControlChange]] = {}
        # Cameras that got controls while not connected: session.json again at the connect.
        self._controls_at_connect: set[CameraId] = set()
        # Exposure auto-tune and warning guards (issue #222): prevent retry loops and spam.
        self._exposure_tune_blocked: dict[CameraId, tuple[FlashSequenceKey, int]] = {}
        self._exposure_unverified_warned: dict[CameraId, tuple[str, object]] = {}
        self._shown_warnings: set[tuple[int | None, str]] = set()
        self.current = current or Current()

        # Controller state
        self.hello: Hello | None = None
        self.boot = 0  # start-up number in the session (0: no hello yet)
        self.boot_id: int | None = None
        self.link_ready = False
        self.session_settings: dict[str, Any] | None = None
        self.controller_settings: dict[str, Any] | None = None
        self._relations: dict[int | None, ClockRelation] = {}
        self._stale_warned = False
        # Design 7.2 step 4 after a failed first try: the settings to send at the next clock
        # measurement or handshake (one more try).
        self._restore_retry: dict[str, Any] | None = None

        # Disk
        self.disk_level: DiskLevel | None = None
        self.no_arm = False  # design 9 and 12: less than 2 GB free

        self.assembly = ShotAssembly(self)
        self.dumps = DumpManager(self)
        self.labels = LabelBook()
        # The labels that the shot browser changed in this run for records outside the label
        # book (record number -> labels given to the writer). The stale check of a second
        # change needs them: the writer can still have the first one in its queue.
        self._browser_labels: dict[int, Labels] = {}
        self.counts = SessionCounter()
        # The arm manager (design 9): the only part that sends the arm commands. A session
        # that the app opens again keeps its arm time (session.json settings.arm_time_s).
        self.arm = ArmManager(
            self,
            link,
            arm_jobs or JobRunner(self.put, "core-arm-jobs"),
            _stored_arm_time(session) or self.config.arm_time_s,
            gate_jobs=gate_jobs or JobRunner(self.put, "core-gate-jobs"),
            # Owner rule: stop always goes at once (its own runner, review N10 and N11).
            stop_jobs=stop_jobs or JobRunner(self.put, "core-stop-jobs"),
        )
        # The tee watcher (issues #53 and #54): its detector runs in its own job thread.
        self.tee = TeeManager(self, factory=tee_factory, jobs=tee_jobs)
        self.tee.load()  # a session that the app opens again keeps its settings
        # The calibration store follows the data root of the session (review F9 of #202): the
        # folder ``calibrations`` in the data root, the folder above the session folder.
        self.calibration = CalibrationManager(
            self,
            calibration_root=calibration_root
            if calibration_root is not None
            else calibration_root_for(session.folder.parent),
        )
        self._shot_analyzer = shot_analyzer
        self._ogs_pending: dict[int, ShotRecord] = {}
        # The live analysis (issue #90, core/analysis.py): True makes it for this session;
        # the tests can give their own. None: off (the outputs read analysis.json at the
        # write of the record, as before).
        self.analysis: LiveAnalysis | None
        if isinstance(live_analysis, LiveAnalysis):
            self.analysis = live_analysis
        elif live_analysis:
            self.analysis = LiveAnalysis(
                session.folder,
                app=self.app,
                session_id=session.session_id,
                submit_write=writer.submit_task,
                put=self.put,
            )
        else:
            self.analysis = None
        # The shot records that went to the writer and have no live result yet (the warning of
        # the session end names them).
        self._live_open: set[int] = set()
        self.opengolfsim: OpenGolfSimBridge | None = (
            opengolfsim_bridge
            if opengolfsim_bridge is not None
            else (self._make_opengolfsim(opengolfsim) if opengolfsim is not None else None)
        )
        # SetPreview(True) while a shot record is open (or its trigger-mode frames wait for
        # the shot record): the stream mode waits for the end of the record.
        self._preview_mode_pending = False
        self._last_trigger_frame_ns: int | None = None

        self._thread: threading.Thread | None = None
        self._next_tick_ns = 0

    # ================================================================== thread

    def put(self, item: object) -> None:
        """Give an input to the core (any thread)."""
        self.inbox.put(item)
        if self.ended and isinstance(item, cmd.EditRecordAnnotations):
            self._refuse_late_annotations()  # the core reads the inbox no more

    def start(self) -> None:
        if _stored_arm_time(self.session) != self.arm.arm_time_s:
            self._write_arm_time()
        self.emit(self.counts.event(self.clock.now_ns()))  # the session row starts at zero
        self.calibration.publish()
        self.calibration.warn_at_start()
        if self.opengolfsim is not None:
            self._emit_ogs_snapshot(self.opengolfsim.snapshot())
        self.check_disk()
        if self.analysis is not None:
            # A marked ball: the warm-up of the spin step before the first shot (issue #306).
            self.analysis.ball_type(self.current.ball)
        self._thread = threading.Thread(target=self.run, name="core", daemon=True)
        self._thread.start()

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def armed(self) -> bool:
        """The controller reported an arm (design 9; the arm manager keeps the state)."""
        return self.arm.armed

    @property
    def ending(self) -> bool:
        return self.ended or self._ending

    def record_in_progress(self) -> bool:
        """A shot record is open (its lines arrive, or it waits for its frames)."""
        return bool(self.assembly.shots)

    def join(self, timeout: float | None = None) -> bool:
        if self._thread is not None:
            self._thread.join(timeout)
            return not self._thread.is_alive()
        return True

    def run(self) -> None:
        tick_ns = round(self.config.tick_s * 1e9)
        self._next_tick_ns = self.clock.now_ns() + tick_ns
        while not self.ended:
            wait = max(0.0, (self._next_tick_ns - self.clock.now_ns()) / 1e9)
            try:
                item = self.inbox.get(timeout=wait)
            except queue.Empty:
                item = None
            if item is not None:
                self.handle(item)
            if self.clock.now_ns() >= self._next_tick_ns:
                self._next_tick_ns = self.clock.now_ns() + tick_ns
                self.tick()

    # ================================================================== dispatch

    def handle(self, item: object) -> None:
        """One input. Errors are reported (event and events.jsonl); the core continues."""
        try:
            self._dispatch(item)
        except Exception as exc:
            log.exception("core: error with %s", type(item).__name__)
            self.error("core", f"error with {type(item).__name__}: {type(exc).__name__}: {exc}")

    def _dispatch(self, item: object) -> None:
        if self.ended:
            if isinstance(item, cmd.EditRecordAnnotations):
                _refuse_after_end(item)
            return
        if isinstance(item, LineReceived):
            self._on_line(item)
        elif isinstance(item, Frame):
            # Only a wake-up: the frame stays in the ring of the camera service, and the
            # matching takes it from there (frames.py). The watch frames of the tee watcher
            # go first: they never go into a shot record.
            self._last_trigger_frame_ns = self.clock.now_ns()
            if self.tee.runs:
                self.tee.collect()
            self.assembly.try_complete()
        elif isinstance(item, FrameExpired):
            self._on_expired(item.frame)
        elif isinstance(item, CameraEvent):
            self._on_camera_event(item)
        elif isinstance(item, WriteResult):
            self._on_written(item)
        elif isinstance(item, JobDone):
            self._on_job(item)
        elif isinstance(item, LinkReady):
            self._on_ready(item)
        elif isinstance(item, ClockMeasured):
            self._set_relation(item.relation)
            self._retry_restore()
        elif isinstance(item, ControllerRestart):
            self._on_restart(item)
        elif isinstance(item, LinkConnected):
            self.link_port = item.port
            self.emit(
                out.LinkStatus(
                    item.t_ns, True, False, f"Port {item.port} is open.", None, item.port
                )
            )
        elif isinstance(item, LinkDisconnected):
            self._on_disconnect(item)
        elif isinstance(item, LinkReleased):
            self._on_released(item)
        elif isinstance(item, LinkRefused):
            self.link_ready = False
            self.error("link", item.message)
            self.arm.on_link()
        elif isinstance(item, LinkProblem):
            self.warn("link", item.text)
        elif isinstance(item, cmd.EndSession):
            self.end_session()
        elif isinstance(item, cmd.Command):
            self._on_command(item)
        elif isinstance(item, _OgsStatus):
            self._emit_ogs_snapshot(item.snapshot)
        elif isinstance(item, _OgsMessage):
            self.message(item.level, "opengolfsim", item.text)
        elif isinstance(item, LiveMessage):
            self.message(item.level, "analysis", item.text)  # type: ignore[arg-type]
        elif isinstance(item, LiveFailed):
            self._live_not_written(item.number, f"no live analysis result: {item.text}")
        else:
            log.warning("core: unknown input %r", type(item).__name__)

    def tick(self) -> None:
        """The timer: the frame matching (stream mode), the time limits of design 7 and 7.2,
        the clock age."""
        if self.ended:
            return
        try:
            now = self.clock.now_ns()
            self.assembly.on_tick(now)
            self.dumps.on_tick(now)
            self.arm.on_tick(now)
            self.tee.on_tick(now)
            self._preview_mode_after_record()
            self._camera_settings_after_first_frame()
            self._check_stale(now)
        except Exception as exc:
            log.exception("core: error in the timer tick")
            self.error("core", f"error in the timer tick: {type(exc).__name__}: {exc}")

    # ================================================================== outputs

    def add_listener(self, listener: Listener) -> None:
        self._listeners.append(listener)

    def emit(self, event: out.CoreEvent) -> None:
        if self.opengolfsim is not None and isinstance(event, out.TeeEvent):
            self.opengolfsim.on_tee_gate(event.gate)
        if self.events is not None:
            self.events.put(event)
        for listener in self._listeners:
            try:
                listener(event)
            except Exception:
                log.exception("core: a listener failed")

    def _make_opengolfsim(self, config: OpenGolfSimConfig) -> OpenGolfSimBridge:
        return OpenGolfSimBridge(
            config,
            analyzer=self._shot_analyzer,
            on_status=lambda snap: self.put(_OgsStatus(snap)),
            on_message=lambda level, text: self.put(_OgsMessage(level, text)),
        )

    def _emit_ogs_snapshot(self, snap: OpenGolfSimSnapshot) -> None:
        self.emit(
            out.OpenGolfSimStatus(
                self.clock.now_ns(),
                snap.enabled,
                snap.connected,
                snap.host,
                snap.port,
                snap.state,
                snap.text,
                snap.last_error,
                snap.last_sent_record,
                snap.last_result,
                snap.notes,
                snap.last_refusal,
                snap.last_sent_shot,
                snap.last_test_shot,
            )
        )

    def write_task(self, name: str, fn: Callable[[], object]) -> None:
        """A file write in the storage writer thread, in order with the records."""
        self._write_task(name, fn)

    def _write_task(self, name: str, fn: Callable[[], object]) -> None:
        """A file write in the storage writer thread, in order with the records."""
        try:
            self._writer.submit_task(fn, name=name)
        except Exception as exc:  # the writer is closed: only a message
            log.error("core: %s not written: %s", name, exc)
            self.emit(out.Message(self.clock.now_ns(), "error", "storage", f"{name}: {exc}"))

    def _jsonl(self, method: str, *args: Any) -> None:
        """An events.jsonl line with the time of now, written by the storage writer."""
        write = getattr(self.session.events, method)
        utc = self.utc_text()
        self._write_task(f"events.jsonl {method}", lambda: write(*args, utc=utc))

    def message(self, level: out.Level, source: str, text: str) -> None:
        self.emit(out.Message(self.clock.now_ns(), level, source, text))

    def info(self, source: str, text: str) -> None:
        self.message("info", source, text)

    def warn(self, source: str, text: str) -> None:
        log.warning("%s: %s", source, text)
        self.message("warning", source, text)

    def error(self, source: str, text: str) -> None:
        """An error for the user and for events.jsonl (design section 12)."""
        log.error("%s: %s", source, text)
        self._jsonl("error", source, text)
        self.message("error", source, text)

    # ================================================================== host functions

    def now_ns(self) -> int:
        return self.clock.now_ns()

    def clock_for_records(self) -> AppClock:
        return self.clock

    def utc_text(self, app_ns: int | None = None) -> str:
        return self.clock.utc_text(self.clock.now_ns() if app_ns is None else app_ns)

    def relation(self, boot_id: int | None) -> ClockRelation | None:
        return self._relations.get(boot_id)

    def camera_mode(self, camera: CameraId) -> CameraMode:
        """The mode that the camera service files its frames with now (design 7, step 4).

        Not the mode of a camera event: a failed mode change keeps the old mode.
        """
        mode = self.frames.mode(camera)
        if mode in ("stream", "trigger"):
            self.camera_modes[camera] = mode
            return mode
        return self.camera_modes[camera]

    def known_settings(self) -> dict[str, Any] | None:
        """The controller settings that the core read with ``get`` (or the session values)."""
        return self.controller_settings or self.session_settings

    def radar_pre_ms(self) -> int:
        for settings in (self.controller_settings, self.session_settings):
            value = (settings or {}).get("radar_pre_ms")
            if isinstance(value, int) and not isinstance(value, bool):
                return value
        return self.config.default_radar_pre_ms

    def new_context(self, kind: str) -> ShotContext | None:
        """A new record number (its ``.partial`` folder exists at once, format 4.1) and the
        labels with the current values of the session."""
        try:
            number = self.session.allocate_record(kind)
        except (OSError, RuntimeError) as exc:
            self.error("storage", f"no record number for a new {kind} record: {exc}")
            return None
        c = self.current
        labels = lab.new_labels(c.club, c.ball, c.player, self.utc_text())
        self.labels.open(number, kind, labels)  # the report keys apply to it from now
        hello = self.hello
        return ShotContext(
            number,
            labels,
            max(self.boot, 1),
            self.boot_id,
            None if hello is None else hello.fw,
            None if hello is None else hello.proto,
        )

    def shot_started(self, number: int, shot_id: int | None) -> None:
        self.emit(out.ShotStarted(self.clock.now_ns(), number, shot_id))
        self.tee.on_shot_started(number, shot_id)

    def shot_finished(self, record: ShotRecord, problems: list[str], reason: str) -> None:
        if problems:
            self.error("core", f"record {record.number}: " + "; ".join(problems) + ".")
        relation = self.relation(record.controller.boot_id)
        if relation is not None:
            self._warn_if_stale(relation)
        self.tee.on_shot_record(record)  # the camera delay for the watch frames
        record.tee = self.tee.record_tee(record.number)
        checks = record.checks or {}
        failed = tuple(
            r.get("name", "")
            for r in checks.get("results", [])
            if isinstance(r, dict) and r.get("pass") is not True and r.get("required")
        )
        self._deliver(record)  # design 16: the writer first
        self.calibration.on_shot_record(record)
        self.emit(
            out.RecordCompleted(
                self.clock.now_ns(),
                record.number,
                record.kind,
                record.verdict,
                failed,
                checks,
                None,
                record,
            )
        )
        self._after_record(record)

    def request_dump(self, seconds: int) -> None:
        self._link_job("dump", f"dump {seconds}")

    def dump_progress(self, d: OpenDump, text: str) -> None:
        self.emit(
            out.DumpProgress(
                self.clock.now_ns(),
                d.number,
                len(d.radar),
                d.radar_expected,
                len(d.det),
                d.det_expected,
                text,
            )
        )

    def dump_finished(self, record: MissedRecord, problems: list[str], reason: str | None) -> None:
        if problems:
            self.error(
                "core",
                f"missed record {record.number} ({record.status}): " + "; ".join(problems) + ".",
            )
        self._deliver(record)  # design 16: the writer first
        self.calibration.on_shot_record(record)
        self.emit(
            out.RecordCompleted(
                self.clock.now_ns(),
                record.number,
                record.kind,
                None,
                (),
                None,
                record.status,
                record,
            )
        )
        self._after_record(record)

    def _after_record(self, record: Record) -> None:
        """The session row (design 10.1) and the arm (design 9) after each record."""
        self.counts.add(record)
        self.emit(self.counts.event(self.clock.now_ns()))
        checks = record.checks if isinstance(record, ShotRecord) else None
        self.arm.on_record(record.kind, checks)

    def _deliver(self, record: Record) -> None:
        """Give a completed record to the record consumers: the writer first (design 16).

        The labels are those of the label book: the user can change them while the record is
        open (design 8.2).
        """
        record.labels = self.labels.add(record.number, record.kind, record.labels)
        self.calibration.mark_record(record)  # calibration_id in the record (issue #76)
        try:
            self._writer.submit(record)
        except Exception as exc:
            self.labels.written(record.number, False)
            self.error("storage", f"record {record.number} not given to the writer: {exc}")
        for consumer in self._consumers:
            try:
                consumer(record)
            except Exception as exc:
                log.exception("core: a record consumer failed")
                self.warn("core", f"a record consumer failed with record {record.number}: {exc}")
        if self.analysis is not None and isinstance(record, ShotRecord):
            self._live_open.add(record.number)
        if self.opengolfsim is not None:
            if isinstance(record, ShotRecord):
                # A copy without the images, the radar data and the link lines: the output reads
                # only the checks, the labels and the trigger (review R5 of pull request #203).
                self._ogs_pending[record.number] = dataclasses.replace(
                    record, cameras={}, link_lines=[], radar=RadarInfo("none")
                )
                # The records that wait for their analysis also wait here (issue #90).
                while len(self._ogs_pending) > OGS_PENDING_LIMIT:
                    oldest = next(iter(self._ogs_pending))
                    self._ogs_pending.pop(oldest, None)
            try:
                self.opengolfsim(record)
            except Exception as exc:
                log.exception("core: OpenGolfSim output failed")
                self.warn(
                    "opengolfsim", f"OpenGolfSim output failed with record {record.number}: {exc}"
                )

    # ================================================================== link

    # ------------------------------------------------------------------ tee watcher host

    def tee_may_open(self) -> str:
        """For the arm manager (any thread): why ``ball present`` must not go now."""
        if self.calibration.session_cal_active:
            return "Session calibration is active: remove the fixture."
        return self.tee.may_open()

    def on_lit_watch_images(self, lit_images: tuple[tuple[CameraId, int, Any], ...]) -> None:
        self.calibration.on_lit_watch_images(lit_images)

    def tee_arm_prep(self) -> ArmPrep | None:
        return self.tee.arm_prep_fn()

    def tee_arm_prepared(self, prep: object) -> None:
        self.tee.on_arm_prep(prep)

    def submit_link_job(self, tag: str, fn: Callable[[SafeLink], object]) -> None:
        """A job with the SafeLink of the core in the link job thread (no arm command)."""
        link = self._link
        if link is None:
            self.put(JobDone(tag, None, LinkError("no link")))
            return
        self._link_jobs.submit(tag, lambda: fn(link))

    def controller_values(self, values: dict[str, Any]) -> None:
        """New values of controller settings that the core set (the tee watcher)."""
        if self.controller_settings is not None:
            self.controller_settings.update(values)

    def jsonl_settings(self, name: str, old: object, new: object) -> None:
        self._jsonl("settings", "controller", name, old, new)

    def tee_label_change(
        self,
        number: int,
        update: Callable[[Labels], Labels],
        what: str,
        reported: Callable[[], bool],
    ) -> None:
        """A label change of the tee watcher for record ``number`` (also an older record):
        the object ``tee`` and the automatic false-trigger report (source "auto").
        ``reported()`` (after ``update``): True if ``update`` added the report (then the
        report event goes into events.jsonl)."""
        change = self.labels.change_record(number, update, what)
        report = "false_trigger" if reported() else None
        if report is not None and change.action in ("open", "write"):
            events, utc = self.session.events, self.utc_text()
            self._write_task(
                "events.jsonl report",
                lambda: events.report(number, report, utc=utc, source=lab.AUTO),
            )
        if change.action == "none":
            return
        self._apply_change(change)

    def drop_queued_trig(self) -> None:
        """Each ``stop`` (arm manager): a ``trig`` that waits must not follow a new arm."""
        dropped = self._link_jobs.drop_queued({"trig"})
        if dropped:
            log.info("stop: %d queued 'trig' not sent", len(dropped))

    def _link_job(self, tag: str, command: str, **data: Any) -> None:
        link = self._link
        if link is None:
            self.put(JobDone(tag, None, LinkError("no link"), {"command": command, **data}))
            return

        def run() -> Reply:
            return link.request(command)

        self._link_jobs.submit(tag, run, command=command, **data)

    def _on_line(self, item: LineReceived) -> None:
        rec = item.item
        if isinstance(rec, Shot):
            self.tee.on_shot_line(item.t_ns, rec)  # the watch frames end before a shot
        if isinstance(rec, Shot | Radar | ShotDet | ShotEnd):
            self.assembly.on_line(self.boot_id, item.t_ns, item.line, rec)
        elif isinstance(rec, Watch):
            self.tee.on_watch(item.t_ns, rec)
            # The watch lines go into link.txt of a calibration record (format section 6.5).
            self.calibration.on_link_line(item.t_ns, item.line, rec)
        elif isinstance(rec, Dump | DumpRadar | DumpDet | DumpEnd | DumpGated):
            self.dumps.on_line(self.boot_id, item.t_ns, item.line, rec)
        elif isinstance(rec, Ack):
            self.dumps.on_ack_line(item.line, rec)
        elif isinstance(rec, State):
            self._jsonl("state", dict(rec.raw))
            self.arm.on_state(item.t_ns, rec.state, rec.mode, rec.seconds, rec.fault, rec.reason)
            self.tee.on_state(item.t_ns, rec)
            self.calibration.on_link_line(item.t_ns, item.line, rec)
        elif isinstance(rec, Fault):
            self._jsonl("fault", dict(rec.raw))
            self.arm.on_fault(item.t_ns, rec.text or "fault (no text)")

    def _set_relation(self, relation: ClockRelation | None) -> None:
        if relation is None:
            return
        self._relations[relation.boot] = relation
        if relation.boot == self.boot_id:
            self._stale_warned = False
        self.assembly.try_complete()

    def _on_ready(self, item: LinkReady) -> None:
        hello = item.hello
        first = self.hello is None
        self.hello = hello
        if self.boot == 0:
            self.boot = 1
        self.boot_id = hello.boot
        self.link_ready = True
        self._set_relation(item.relation)
        self._jsonl("controller", "connect", self.boot, dict(hello.raw))
        self.emit(
            out.LinkStatus(
                item.t_ns,
                True,
                True,
                f"Controller ready: firmware {hello.fw}.",
                dict(hello.raw),
                self.link_port,
            )
        )
        if first:
            raw = dict(hello.raw)
            session = self.session
            self._write_task("session.json controller", lambda: session.set_controller(raw))
        if self.session_settings is None:
            self._link_job("get_initial", "get")
        self._retry_restore()
        self.arm.on_link()
        self.tee.on_link()

    def _on_disconnect(self, item: LinkDisconnected) -> None:
        self.link_ready = False
        self._jsonl("controller", "disconnect", max(self.boot, 1), None)
        if self.link_released:
            # The app closed the port itself for the firmware update: no reconnect text.
            self.emit(
                out.LinkStatus(
                    item.t_ns, False, False, RELEASED_TEXT, None, self.link_port, released=True
                )
            )
        else:
            text = f"{DISCONNECT_TEXT} ({item.reason})"
            self.emit(out.LinkStatus(item.t_ns, False, False, text, None, self.link_port))
            self.warn("link", DISCONNECT_TEXT)
        self.dumps.finish(f"the link was lost: {item.reason}")
        self.arm.on_link()
        self.tee.on_link()

    # ================================================================== firmware update

    def _release_controller(self, release: bool) -> None:
        """``ReleaseController`` (design 10.2, issue #195). Each command gets one
        ``ControllerReleased``."""
        now = self.clock.now_ns()
        port = self.link_port

        def answer(released: bool, ok: bool, text: str) -> None:
            self.emit(out.ControllerReleased(now, released, ok, port, text))

        if not release:
            if not self.link_released:
                answer(False, True, "The port is not released. Nothing changed.")
                return
            self.link_released = False
            if self._resume_link is not None:
                self._resume_link()
            self.info("link", "The firmware update ended. The app takes the controller port back.")
            answer(False, True, TAKE_BACK_TEXT)
            # The status leaves RELEASED now, also if the controller does not come back.
            self.emit(out.LinkStatus(now, False, False, TAKE_BACK_TEXT, None, port))
            self.arm.publish()
            self._reconnect("controller")  # the same path as the menu "Connect ... again"
            return
        if self.link_released:
            answer(True, False, "The port is released already (a firmware update runs).")
            return
        reason = ""
        if self._release_link is None or self._resume_link is None:
            reason = "This link cannot release its port."
        elif self.ending:
            reason = "The session ends."
        elif self.arm.armed or self.arm.arm_jobs_out:
            reason = RELEASE_ARMED_TEXT
        elif self.record_in_progress() or self.dumps.active:
            reason = RELEASE_RECORD_TEXT
        if reason:
            self.warn("link", f"Port not released: {reason}")
            answer(False, False, reason)
            return
        self.link_released = True
        self._release_link()  # type: ignore[misc]  # checked above
        self.info("link", RELEASED_TEXT)
        self.arm.publish()
        # The answer with ok comes with LinkReleased: the port is closed then.

    def _on_released(self, item: LinkReleased) -> None:
        """The link client closed the port (``release_port``)."""
        if not self.link_released:
            return  # a release that the core took back before the port closed
        self.link_port = item.port
        self.emit(
            out.LinkStatus(item.t_ns, False, False, RELEASED_TEXT, None, item.port, released=True)
        )
        self.emit(
            out.ControllerReleased(
                item.t_ns,
                True,
                True,
                item.port,
                f"The port {item.port} is free for the firmware update.",
            )
        )

    def _on_restart(self, item: ControllerRestart) -> None:
        """Design 7.2, steps 1 to 6."""
        old_boot_id = self.boot_id
        # 1. Not armed: the controller is disarmed after a restart.
        self.arm.on_restart()
        self.tee.on_restart()
        self._restore_retry = None
        # 2. Complete the open shots and the dump as incomplete (with the old start-up).
        self.assembly.close_all("restart")
        if self.dumps.active:
            self.dumps.finish("the controller restarted during the dump")
        # 3. The relation of the old start-up stays with its shots; the new start-up has none
        #    until the link measures it. Frames before that become orphan frames.
        self._relations = {k: v for k, v in self._relations.items() if k == old_boot_id}
        # 5. The start-up count and the controller event.
        self.boot = max(self.boot, 1) + 1
        self.boot_id = item.new_boot
        self.hello = item.hello
        self._jsonl("controller", "restart", self.boot, dict(item.hello.raw))
        # 4. The settings again, and the session settings back if they differ.
        if self.session_settings is not None:
            self._submit_restore(dict(self.session_settings), attempt=1)
        else:
            self._link_job("get_initial", "get")
        # 6. Tell the user.
        self.emit(out.ControllerRestarted(item.t_ns, self.boot, item.new_boot, RESTART_TEXT))
        self.warn("controller", RESTART_TEXT)

    # ================================================================== jobs

    def _on_job(self, done: JobDone) -> None:
        tag = done.tag
        if tag in GATE_TAGS:
            self.arm.on_job(done)
            self.tee.on_gate_job(done)
        elif tag in ARM_TAGS:
            self.arm.on_job(done)
            self.tee.sync_arm()  # a stop ack ends the arm also without a state record
        elif tag in TEE_TAGS:
            self.tee.on_job(done)
        elif tag == TAG_SETTINGS:
            self.tee.on_settings_job(done)
        elif tag in CAL_TAGS:
            self.calibration.on_job(done)
        elif tag == "settings_read":
            self._on_settings_read(done)
        elif tag == "settings_change":
            self._on_setting_changed(done)
        elif tag == "dump":
            self.dumps.on_request_done(done.result, done.error)
        elif tag == "get_initial":
            self._on_get(done)
        elif tag == "restore":
            self._on_restore(done)
        elif tag in ("trig", "stop"):
            if done.error is not None:
                self.warn("link", f"'{tag}' was not done: {done.error}")
            elif isinstance(done.result, Reply) and not done.result.ok:
                self.warn("controller", f"'{tag}' refused: {done.result.text}")
            else:
                self.info("controller", f"'{tag}' done")
        elif tag == "disk":
            if done.error is not None:
                self.warn("storage", f"free disk space not known: {done.error}")
            else:
                self._on_disk(done.result)

    def _on_get(self, done: JobDone) -> None:
        reply = done.result
        if done.error is not None or not isinstance(reply, Reply):
            self.warn("link", f"the controller settings are not known: {done.error}")
            return
        settings = reply.ack.settings
        if not reply.ok or settings is None:
            self.warn("controller", f"'get' gave no settings: {reply.text}")
            return
        self.controller_settings = dict(settings)
        if self.session_settings is None:
            self.session_settings = dict(settings)
        self._check_camera_exposures()

    def _submit_restore(self, wanted: dict[str, Any], attempt: int) -> None:
        # The tee watcher settings are not restored: the tee watcher sends them in IDLE and
        # before each arm, in the order of the rate rule (contract section 3).
        wanted = {k: v for k, v in wanted.items() if k not in TEE_SETTINGS}
        link = self._link
        if link is not None:
            self._link_jobs.submit(
                "restore", lambda: restore_settings(link, wanted), wanted=wanted, attempt=attempt
            )

    def _retry_restore(self) -> None:
        """Design 7.2 step 4, second try: at the next clock measurement or handshake."""
        wanted, self._restore_retry = self._restore_retry, None
        if wanted is not None:
            self._submit_restore(wanted, attempt=2)

    def _on_restore(self, done: JobDone) -> None:
        if done.error is not None:
            wanted = done.data.get("wanted")
            if done.data.get("attempt") == 1 and isinstance(wanted, dict):
                self._restore_retry = wanted
                self.warn(
                    "controller",
                    f"the session settings were not sent again: {done.error}. The app tries "
                    "again at the next clock measurement.",
                )
                return
            self.error("controller", f"the session settings were not sent again: {done.error}")
            return
        result: RestoreResult = done.result
        self.controller_settings = result.after
        for name, old, new, ok, text in result.changes:
            if ok:
                self._jsonl("settings", "controller", name, old, new)
                self.info("controller", f"setting {name}: {old} -> {new} (session value)")
            else:
                self.error("controller", f"setting {name} not set again to {new}: {text}")
        self._check_camera_exposures()

    # ================================================================== cameras and frames

    def _on_expired(self, frame: Frame) -> None:
        """A trigger-mode frame that nobody took: an orphan frame (design 7, format 6.4).

        The core takes each frame that it uses from the ring, so such a frame never expires.
        A watch frame of the tee watcher is never an orphan frame: it is dropped.
        """
        if self.tee.is_watch_frame(frame):
            return
        self._submit_orphan(frame)

    def _submit_orphan(self, frame: Frame) -> None:
        from flopshot.storage.model import OrphanFrame

        try:
            self._writer.submit(
                OrphanFrame(
                    frame.camera, self.clock.utc_text(frame.t_ns), frame.encoding, frame.payload
                )
            )
        except Exception as exc:
            self.warn("storage", f"orphan frame of camera {frame.camera} not written: {exc}")

    def _on_camera_event(self, ev: CameraEvent) -> None:
        camera = ev.camera
        # The mode of the service, not the requested mode (a "mode" or "error" event has the
        # requested mode in detail["mode"]).
        mode = self.frames.mode(camera)
        if mode is None:
            mode = ev.detail.get("service_mode")
            if mode is None and ev.kind == "connected":
                mode = ev.detail.get("mode")
        if mode in ("stream", "trigger"):
            self.camera_modes[camera] = mode
        if ev.kind == "connected":
            self.camera_connected[camera] = True
            self._exposure_tune_blocked.pop(camera, None)
            self._exposure_unverified_warned.pop(camera, None)
            self.tee.on_camera_connected(camera)
            self._camera_known(camera, ev.detail)
            # Drain only changes that were queued before a disconnect/stop and applied by
            # CameraService._wait_and_open; leave newly queued post-connect changes intact.
            queued = self._controls_wanted.get(camera)
            while queued:
                idx = next((i for i, item in enumerate(queued) if item.at_connect), None)
                if idx is None:
                    break
                self._controls_applied(camera, index=idx)
            if camera in self._controls_at_connect:
                self._controls_at_connect.discard(camera)
                self._settings_after_frame.add(camera)  # the settings of the camera again
            cam_settings = dict(self.frames.settings(camera) or ev.detail.get("settings") or {})
            self._check_camera_exposure(camera, settings=cam_settings)
        elif ev.kind in ("disconnected", "stopped"):
            self.camera_connected[camera] = False
            self._exposure_tune_blocked.pop(camera, None)
            self._exposure_unverified_warned.pop(camera, None)
            queued = self._controls_wanted.get(camera)
            if queued:
                queued[:] = [dataclasses.replace(item, at_connect=True) for item in queued]
        elif ev.kind == "controls":
            applied = self._controls_applied(camera)
            self._on_controls_applied_exposure(camera, applied)
        elif ev.kind == "error" and ev.detail.get("what") == "controls":
            failed = self._controls_failed(camera)
            self._on_controls_failed_exposure(camera, failed, ev)
        self.emit(
            out.CameraStatus(
                ev.t_ns, camera, self.camera_connected[camera], self.camera_modes[camera], ev.text
            )
        )
        if ev.kind in ("disconnected", "open_failed", "error"):
            self.error(f"camera_{camera}", ev.text)

    def _camera_known(self, camera: CameraId, detail: dict[str, Any]) -> None:
        """session.json ``cameras``: the identity and the settings at the first connect."""
        if camera in self._camera_devices:
            return
        device = detail.get("device")
        self._camera_devices[camera] = (
            CameraDevice(device.get("name"), device.get("path"), device.get("serial"))
            if isinstance(device, dict)
            else None
        )
        settings = detail.get("settings")
        self._camera_settings[camera] = dict(settings) if isinstance(settings, dict) else None
        self._settings_after_frame.add(camera)
        self._write_session_cameras()
        self._check_rotations()

    def _check_rotations(self) -> None:
        """A warning when camera A and camera B turn their frames by different angles
        (review F6): with two cameras in the same enclosure, this is usually a wrong setting."""
        rotations = {
            c: (s or {}).get("rotation") for c, s in self._camera_settings.items() if s is not None
        }
        a, b = rotations.get("a"), rotations.get("b")
        if a is None or b is None or a == b:
            return
        self.warn("cameras", rotations_differ_text(a, b))

    def _write_session_cameras(self) -> None:
        devices, all_settings = dict(self._camera_devices), dict(self._camera_settings)
        session = self.session
        self._write_task("session.json cameras", lambda: session.set_cameras(devices, all_settings))
        self.calibration.on_camera_settings()  # the rotation check of the camera calibration

    def _camera_settings_after_first_frame(self) -> None:
        """session.json ``cameras.<x>.settings`` again after the first frame of the camera:
        the service knows ``pixels``, ``format`` and ``frame_note`` only then."""
        if not self._settings_after_frame:
            return
        for camera in sorted(self._settings_after_frame):
            settings = self.frames.settings(camera)
            if not settings or settings.get("pixels") is None:
                continue
            self._settings_after_frame.discard(camera)
            self._camera_settings[camera] = dict(settings)
            self._write_session_cameras()
            self._check_camera_exposure(camera, settings=settings)

    # ================================================================== storage results

    def _on_written(self, result: WriteResult) -> None:
        """A result of the storage writer. A record can give two results: ``RENAME_PENDING``
        (the data is safe in the ``.partial`` folder; the writer tries the rename again), then
        ``WRITTEN`` or ``FAILED``. The record counts as written only with ``WRITTEN``."""
        self._show_warnings(result)
        if result.kind == "task" and task_number(result.name) is not None:
            self._on_analysis_written(result)
            return
        if result.kind == "task":
            if not result.ok:  # a message only: an events.jsonl line could fail again
                self.message("error", "storage", f"not written: {result.error}")
                if result.number is not None:  # labels.json of a record
                    self._labels_not_written(result.number, result.error or "")
            return
        if result.kind == "orphan":
            return  # the writer wrote the orphan_frame or error event
        if result.kind == names.CALIBRATION_KIND:
            if not result.ok:
                self.message(
                    "error", "storage", f"calibration {result.number} NOT written: {result.error}"
                )
            self.check_disk()
            return
        if result.state is WriteState.RENAME_PENDING:
            if not result.warnings:
                self.warn(
                    "storage",
                    f"record {result.number} is complete in its .partial folder; the rename "
                    "waits (the writer tries again)",
                )
            self.check_disk()
            return
        if result.number is not None:
            lost = self.labels.written(result.number, result.ok)
            if lost is not None:
                self.warn("labels", lost)
        text = (
            f"record {result.number} written ({result.seconds:.2f} s)"
            if result.ok
            else f"record {result.number} NOT written: {result.error}"
        )
        self.emit(
            out.RecordWritten(self.clock.now_ns(), result.number, result.kind, result.ok, text)
        )
        if not result.ok:
            self.message("error", "storage", text)
        if self.analysis is not None and result.kind == names.SHOT and not result.ok:
            self._live_open.discard(result.number or -1)  # no record: no analysis
        if (
            self.analysis is not None
            and result.ok
            and result.kind == names.SHOT
            and result.number is not None
            and result.path is not None
            and self._live_analysis_started(result.number, result.path)
        ):
            # The outputs get the record when its analysis.json is on the disk.
            self.check_disk()
            return
        if self.opengolfsim is not None and result.kind == names.SHOT and result.number is not None:
            rec = self._ogs_pending.pop(result.number, None)
            if result.ok and result.path is not None and rec is not None:
                try:
                    self.opengolfsim.on_analysis_written(rec, result.path)
                except Exception as exc:
                    log.exception("core: OpenGolfSim analysis read failed")
                    self.warn(
                        "opengolfsim",
                        f"OpenGolfSim analysis read failed for record {result.number}: {exc}",
                    )
        self.check_disk()

    # ------------------------------------------------------------------ live analysis

    def _live_analysis_started(self, number: int, record_dir: Path) -> bool:
        """Give a finished shot record to the live analysis (issue #90). False if the analysis
        refused it: then the outputs get the record now (they tell that it has no result)."""
        assert self.analysis is not None
        accepted, text = self.analysis.submit(number, record_dir)
        if text is not None:
            self.warn("analysis", text)
        if not accepted:
            self._live_open.discard(number)
            # The user interface must know that no result comes for this record (issue #91).
            self.emit(
                out.AnalysisWritten(
                    self.clock.now_ns(), number, False, None, None, {}, None, None, text or ""
                )
            )
        return accepted

    def _on_analysis_written(self, result: WriteResult) -> None:
        """The writer task of a live result is done: the user interface, then the outputs."""
        number = task_number(result.name)
        assert number is not None
        value = result.value
        now = self.clock.now_ns()
        if result.ok and isinstance(value, LiveWrite):
            summary = value.summary
            text = f"record {number} analysis ({value.path.name}): {summary.text()}"
            self.emit(
                out.AnalysisWritten(
                    now,
                    number,
                    True,
                    summary.result,
                    value.path.name,
                    dict(summary.shot),
                    summary.calibration_id,
                    summary.duration_ms,
                    text,
                    summary.cameras_used,
                )
            )
            self.message("info", "analysis", text)
            self._live_to_output(number, value.record_dir)
        else:
            self._live_not_written(
                number, f"the live analysis result was not written: {result.error}"
            )

    def _live_not_written(self, number: int, reason: str) -> None:
        """No live result for record ``number``: tell it, then the outputs get the record (they
        read no live result and tell it)."""
        text = f"record {number}: {reason}"
        self.emit(
            out.AnalysisWritten(
                self.clock.now_ns(), number, False, None, None, {}, None, None, text
            )
        )
        self.warn("analysis", text)
        self._live_to_output(number, names.record_path(self.session.folder, number, names.SHOT))

    def _live_to_output(self, number: int, record_dir: Path) -> None:
        self._live_open.discard(number)
        rec = self._ogs_pending.pop(number, None)
        if self.opengolfsim is None or rec is None:
            return
        try:
            self.opengolfsim.on_analysis_written(rec, record_dir)
        except Exception as exc:
            log.exception("core: OpenGolfSim analysis read failed")
            self.warn("opengolfsim", f"OpenGolfSim analysis read failed for record {number}: {exc}")

    def _show_warnings(self, result: WriteResult) -> None:
        """The problems of a record that was written all the same (each one once)."""
        for warning in result.warnings:
            key = (result.number, warning)
            if key in self._shown_warnings:
                continue
            if len(self._shown_warnings) > 1000:
                self._shown_warnings.clear()
            self._shown_warnings.add(key)
            where = "" if result.number is None else f"record {result.number}: "
            self.warn("storage", where + warning)

    def check_disk(self) -> None:
        root, usage = self._data_root, self._disk_usage
        self._disk_jobs.submit("disk", lambda: check_free_space(root, usage))

    def _on_disk(self, status: DiskStatus) -> None:
        """Design 12: less than 10 GB: warning; less than 2 GB: do not arm (and stop)."""
        before = self.disk_level
        self.disk_level = status.level
        self.no_arm = not status.can_arm
        if status.level == before:
            return
        gb = f"{status.free_gb:.1f} GB"
        if status.level is DiskLevel.CRITICAL:
            text = f"Free disk space {gb}: less than 2 GB. The app does not arm the strobe."
            self.error("disk", text)
            # Design 9: stop after the current record if armed (arm.py).
            self.arm.on_disk(True)
        elif status.level is DiskLevel.LOW:
            text = f"Free disk space {gb}: less than 10 GB."
            self.warn("disk", text)
        else:
            text = f"Free disk space {gb}."
        self.emit(
            out.DiskStatusEvent(
                self.clock.now_ns(), status.free_gb, status.level.value, status.can_arm, text
            )
        )
        if status.level is not DiskLevel.CRITICAL:
            self.arm.publish()  # can_arm can change

    # ================================================================== clock

    def _check_stale(self, now_ns: int) -> None:
        relation = self._relations.get(self.boot_id)
        if relation is not None:
            self._warn_if_stale(relation, now_ns)

    def _warn_if_stale(self, relation: ClockRelation, now_ns: int | None = None) -> None:
        now = self.clock.now_ns() if now_ns is None else now_ns
        age = relation.age_s(now)
        stale = age > self.config.clock_stale_s and relation.boot == self.boot_id
        if stale and not self._stale_warned:
            self._stale_warned = True
            self.warn(
                "clock",
                f"The clock relation is {age:.0f} s old. The frame matching continues with it.",
            )

    # ================================================================== commands

    def _on_command(self, c: cmd.Command) -> None:
        utc = self.utc_text()
        if isinstance(c, cmd.MissedShot):
            self.dumps.press(self.clock.now_ns() if c.t_ns is None else c.t_ns)
        elif isinstance(c, cmd.ToggleReport):
            change = self.labels.change(
                lambda labels: lab.toggle_report(labels, c.report, lab.KEY, utc), c.report
            )
            if change.number is not None and change.action != "refused":
                self._jsonl("report", change.number, c.report)
            self._apply_change(change)
        elif isinstance(c, cmd.UndoLabel):
            self._apply_change(self.labels.change(lambda labels: lab.undo(labels, utc), "undo"))
        elif isinstance(c, cmd.ApplyCurrent):
            cur = self.current
            self._apply_change(
                self.labels.change(
                    lambda labels: lab.apply_current(
                        labels, cur.club, cur.ball, cur.player, lab.KEY, utc
                    ),
                    "apply the current values",
                )
            )
        elif isinstance(c, cmd.SetNote):
            self._apply_change(
                self.labels.change(
                    lambda labels: lab.set_field(labels, "note", c.text, lab.KEY, utc), "note"
                )
            )
        elif isinstance(c, cmd.EditRecordLabels):
            self._edit_record_labels(c)
        elif isinstance(c, cmd.EditRecordAnnotations):
            self._edit_record_annotations(c)
        elif isinstance(c, cmd.SetCurrent):
            self._set_current(c.field, c.value)
        elif isinstance(c, cmd.ManualTrigger):
            self._link_job("trig", "trig")
        elif isinstance(c, cmd.Stop | cmd.StopController):
            self.arm.stop("user")
        elif isinstance(c, cmd.Ready):
            self.arm.ready()
        elif isinstance(c, cmd.UserActivity):
            # Owner decision 1: no effect on the arm until firmware issue #50 (an
            # extend-only command). Only Ready extends a normal arm.
            return
        elif isinstance(c, cmd.BenchArm):
            self.arm.bench(c.seconds, c.confirmed)
        elif isinstance(c, cmd.AcknowledgeFault):
            self.arm.acknowledge_fault()
        elif isinstance(c, cmd.SetArmTime):
            if self.arm.set_arm_time(c.seconds):
                self._write_arm_time()
        elif isinstance(c, cmd.SetPreview):
            self._set_preview(bool(c.open))
        elif isinstance(c, cmd.ReadSettings | cmd.ChangeSetting) and self.link_released:
            self.warn("controller", RELEASED_SETTINGS_TEXT)
        elif isinstance(c, cmd.ReadSettings):
            self._link_job("settings_read", "get")
        elif isinstance(c, cmd.ChangeSetting):
            self._change_setting(c.name, c.value)
        elif isinstance(c, cmd.SetCameraControls):
            self._set_camera_controls(c.camera, c.controls)
        elif isinstance(c, cmd.Reconnect):
            self._reconnect(c.target)
        elif isinstance(c, cmd.ReleaseController):
            self._release_controller(bool(c.release))
        elif isinstance(c, cmd.SetTeeWatch):
            self.tee.set_tee_watch(c.enabled, c.config)
        elif isinstance(c, cmd.SetOpenGolfSim):
            if self.opengolfsim is None:
                self.opengolfsim = self._make_opengolfsim(c.config)
                self._emit_ogs_snapshot(self.opengolfsim.snapshot())
            else:
                self.opengolfsim.configure(c.config)
        elif isinstance(c, cmd.TestOpenGolfSim):
            if self.opengolfsim is None or not self.opengolfsim.config.enabled:
                self.warn("opengolfsim", "OpenGolfSim output is off.")
            else:
                self.opengolfsim.send_test_shot(c.shot)
        elif isinstance(c, cmd.SetSessionCalibrationState):
            self.calibration.set_state(c.active)
        elif isinstance(c, cmd.RunSessionCalibration):
            self.calibration.run_session_calibration(c)
        elif isinstance(c, cmd.ReloadCameraCalibration):
            self.calibration.reload_camera_calibration(c.calibration_id)

    def _apply_change(self, change: Change) -> None:
        now = self.clock.now_ns()
        if change.action == "open" and change.labels is not None and change.number is not None:
            # The record is not built yet: the core puts these labels into it (_deliver).
            self.emit(out.LabelsChanged(now, change.number, change.labels, True, change.text))
        elif change.action == "write" and change.labels is not None and change.number is not None:
            labels, number = change.labels, change.number
            # The writer does it after the record (and after a pending rename).
            try:
                self._writer.submit_labels(number, change.kind or names.SHOT, labels)
            except Exception as exc:  # the writer is closed
                self.error("storage", f"labels.json of record {number} not written: {exc}")
            self.emit(out.LabelsChanged(now, number, labels, change.queued, change.text))
        elif change.action == "none":
            self.info("labels", change.text)
        else:
            self.warn("labels", change.text)
        if change.action in ("open", "write") and change.labels is not None:
            if change.number is not None:
                self.counts.labels(change.number, change.labels)
            self.emit(self.counts.event(now))

    def _edit_record_labels(self, c: cmd.EditRecordLabels) -> None:
        """The shot browser changed the labels of a record of this session (milestone 6).

        The browser never writes a record of the running session: the change goes to the
        storage writer here, in order with the label changes of the keys. The history of the
        new labels must continue the history that the core knows (the label book, or the
        labels that the browser gave before for a record outside the book), else the change
        is refused: the browser reads the labels again. Each command gets exactly one
        ``LabelEditResult``.
        """
        ok, text = False, f"shot browser: record {c.number}: the change was not done"
        try:
            ok, text = self._apply_record_labels(c)
        except Exception as exc:
            text = f"shot browser: record {c.number}: error: {type(exc).__name__}: {exc}"
            raise
        finally:
            self.emit(out.LabelEditResult(self.clock.now_ns(), c.number, c.request, ok, text))

    def _edit_record_annotations(self, c: cmd.EditRecordAnnotations) -> None:
        """A tool changed the image labels of a record of this session (format 5.9.9).

        The core never writes annotations.json: the command goes to the storage writer, in
        order with the records and the label changes. The writer gives the result to
        ``c.done``. The core keeps no state for it.
        """
        submit = getattr(self._writer, "submit_annotation_command", None)
        try:
            if c.folder is None or not _same_folder(c.folder, self.session.folder):
                raise ValueError(
                    f"the command is for the session folder {getattr(c.folder, 'name', None)!r}, "
                    "not for the running session"
                )
            if submit is None:
                raise RuntimeError("this storage writer cannot write image labels")
            result = submit(c.number, c.kind, c.command)
        except Exception as exc:  # the writer is closed, or a bad command
            if c.done.set_running_or_notify_cancel():
                c.done.set_exception(exc)
            self.warn("labels", f"image labels of record {c.number} not written: {exc}")
            return
        result.add_done_callback(lambda f: _copy_future(f, c.done))

    def _refuse_labels(self, text: str) -> tuple[bool, str]:
        self.warn("labels", text)
        return False, text

    def _apply_record_labels(self, c: cmd.EditRecordLabels) -> tuple[bool, str]:
        n, kind, labels = c.number, c.kind, c.labels
        what = f"shot browser: record {n}"
        stale = (
            f"{what}: the labels changed after the shot browser read them. The change was not "
            "written. Do it again."
        )
        if kind not in names.RECORD_KINDS or not isinstance(labels, Labels):
            return self._refuse_labels(f"{what}: bad label change (kind {kind!r})")
        entry = self.labels.get(n)
        queued = False
        if entry is not None:
            if entry.kind != kind:
                return self._refuse_labels(f"{what} is a {entry.kind} record, not {kind}")
            if entry.state == FAILED:
                return self._refuse_labels(f"{what} was not written; its labels cannot change")
            if not _continues(labels, entry.labels):
                return self._refuse_labels(stale)
            # The object "tee" belongs to the app (the tee watcher), not to the browser.
            labels = labels.with_tee(entry.labels.tee)
            if labels == entry.labels and dict(labels.extra) == dict(entry.labels.extra):
                self.info("labels", f"{what}: no change")
                return True, f"{what}: no change"
            entry.labels = labels
            if entry.state == OPEN:  # not built yet: the labels go into the record
                text = f"{what} (the change goes into it)"
                self._browser_labels_changed(n, labels, True, text)
                return True, text
            if entry.state == WRITING:
                entry.changed_while_writing = True
                queued = True
        else:
            # A record outside the label book (an older record): the labels that this run
            # accepted for it before, if any. The writer can still have them in its queue.
            known = self._browser_labels.get(n)
            if known is not None:
                if not _continues(labels, known):
                    return self._refuse_labels(stale)
                labels = labels.with_tee(known.tee)
                if labels == known:
                    self.info("labels", f"{what}: no change")
                    return True, f"{what}: no change"
        try:
            self._writer.submit_labels(n, kind, labels)
        except Exception as exc:  # the writer is closed
            text = f"labels.json of record {n} not written: {exc}"
            self.error("storage", text)
            return False, f"{what}: {text}"
        if entry is None:
            self._browser_labels[n] = labels
        text = f"{what} is being written; the change follows it" if queued else what
        self._browser_labels_changed(n, labels, queued, text)
        return True, text

    def _labels_not_written(self, number: int, error: str) -> None:
        """labels.json of a record was not written: the labels of the core are ahead of the
        disk. For a record outside the label book the core forgets them (the browser reads
        the disk again and the next change has no stale check against labels that the disk
        does not have)."""
        forgotten = self._browser_labels.pop(number, None) is not None
        forgotten = forgotten or self.labels.get(number) is None
        self.emit(out.LabelsNotWritten(self.clock.now_ns(), number, forgotten, error))

    def _browser_labels_changed(self, number: int, labels: Labels, queued: bool, text: str) -> None:
        now = self.clock.now_ns()
        self.emit(out.LabelsChanged(now, number, labels, queued, text))
        # The counts are for the records of this run of the app (counts.py).
        if any(e.number == number for e in self.counts.entries):
            self.counts.labels(number, labels)
            self.emit(self.counts.event(now))

    # ------------------------------------------------------------------ milestone 4 commands

    def _write_arm_time(self) -> None:
        """session.json ``settings.arm_time_s`` (format 6.1)."""
        seconds, session = self.arm.arm_time_s, self.session
        self._write_task("session.json arm time", lambda: _set_app_setting(session, seconds))

    def _set_preview(self, open_: bool) -> None:
        """The setup preview (design 10.2): stream mode while it is open, no arm.

        The stop goes at once. The mode change waits for the end of an open shot record (and
        for ``PREVIEW_MODE_WAIT_NS`` after a trigger-mode frame): the frame matching of that
        shot uses the mode of the camera service (design 7, step 4).
        """
        self.preview_open = open_
        self.arm.set_preview(open_)
        if open_ and self._shot_needs_its_mode():
            self._preview_mode_pending = True
            self.info(
                "preview",
                "The setup preview is open. The cameras go to stream mode after the current "
                "record.",
            )
            return
        was_pending, self._preview_mode_pending = self._preview_mode_pending, False
        if open_ or not was_pending:
            self._set_camera_modes("stream" if open_ else None)
        self.info("preview", "The setup preview is open." if open_ else "The preview closed.")

    def _shot_needs_its_mode(self) -> bool:
        """A shot record is open, or a trigger-mode frame arrived a short time ago (its
        ``shot`` record can still come)."""
        if self.record_in_progress():
            return True
        last = self._last_trigger_frame_ns
        return last is not None and self.clock.now_ns() - last < PREVIEW_MODE_WAIT_NS

    def _preview_mode_after_record(self) -> None:
        if self._preview_mode_pending and not self._shot_needs_its_mode():
            self._preview_mode_pending = False
            if self.preview_open:
                self._set_camera_modes("stream")

    def _set_camera_modes(self, mode: CameraMode | None) -> None:
        """All cameras to ``mode``, or back to the modes of the session (None)."""
        for camera, session_mode in self.session_camera_modes.items():
            wanted: CameraMode = mode or session_mode
            try:
                self.frames.set_mode(camera, wanted)
            except Exception as exc:
                self.warn(f"camera_{camera}", f"mode {wanted} not requested: {exc}")

    def _change_setting(self, name: str, value: object) -> None:
        text = setting_text(value)
        if not _SETTING_NAME.fullmatch(name or "") or text is None:
            self.message(
                "error", "controller", f"setting {name!r}: the value {value!r} is not valid"
            )
            return
        old = (self.controller_settings or {}).get(name)
        link = self._link
        if link is None:
            self.message("error", "link", f"setting {name} not changed: no link")
            return
        self._link_jobs.submit(
            "settings_change",
            lambda: change_setting(link, name, text),
            name=name,
            old=old,
            value=value,
        )

    def _on_settings_read(self, done: JobDone) -> None:
        reply = done.result
        if done.error is not None or not isinstance(reply, Reply):
            self.message("error", "link", f"the controller settings were not read: {done.error}")
            return
        if not reply.ok or reply.ack.settings is None:
            self.message("error", "controller", f"'get' gave no settings: {reply.text}")
            return
        self.controller_settings = dict(reply.ack.settings)
        if self.session_settings is None:
            self.session_settings = dict(reply.ack.settings)
        self._emit_settings(reply, "")
        self.arm.publish()
        self._check_camera_exposures()

    def _on_setting_changed(self, done: JobDone) -> None:
        name = str(done.data.get("name"))
        if done.error is not None or not isinstance(done.result, SettingChange):
            self.message("error", "link", f"setting {name} not changed: {done.error}")
            return
        change: SettingChange = done.result
        set_reply, get = change.set_reply, change.get_reply
        if set_reply is None:
            self.message(
                "error",
                "link",
                f"setting {name}: no answer to 'set' ({change.set_error}). The controller "
                "possibly took the value: the app reads the settings again.",
            )
        elif not set_reply.ok:
            text = set_reply.text
            refused = (
                f"setting {name}: {text}"
                if text.lstrip().lower().startswith("refused")
                else f"setting {name}: the controller refused: {text}"
            )
            self.message("error", "controller", refused)
        got = get is not None and get.ok and get.ack.settings is not None
        settings = dict(get.ack.settings or {}) if got and get is not None else None
        if settings is not None:
            self.controller_settings = settings
        if set_reply is not None and set_reply.ok:
            # The controller took it. Without 'get', the sent value is the new value.
            new = settings.get(name) if settings is not None else done.data.get("value")
            self._session_setting(name, new, done.data.get("old"))
            if settings is None and self.controller_settings is not None:
                self.controller_settings[name] = new
        elif set_reply is None and settings is not None:
            # No ack: 'get' tells if the controller took the value.
            new = settings.get(name)
            if new != done.data.get("old"):
                self._session_setting(name, new, done.data.get("old"))
        if get is None or settings is None:
            why = change.get_error or (get.text if get is not None else "no answer")
            self.warn("controller", f"the settings were not read after 'set': {why}")
            self._check_camera_exposures()
            return
        self._emit_settings(get, set_reply.text if set_reply is not None else "")
        self.arm.publish()  # auto_limit_s can change auto_end_ns
        self._check_camera_exposures()

    def _session_setting(self, name: str, new: object, old: object) -> None:
        """A controller setting of the session changed: design 7.2 step 4 restores it."""
        if self.session_settings is None:
            self.session_settings = dict(self.controller_settings or {})
        self.session_settings[name] = new
        self._jsonl("settings", "controller", name, old, new)

    def _emit_settings(self, reply: Reply, text: str) -> None:
        self.emit(
            out.ControllerSettings(
                self.clock.now_ns(),
                dict(reply.ack.settings or {}),
                setting_ranges(reply.ack.ranges),
                text,
            )
        )

    def _effective_camera_settings(self, camera: CameraId) -> dict[str, Any]:
        settings = dict(self.frames.settings(camera) or {})
        if not settings and isinstance(self._camera_settings.get(camera), dict):
            settings = dict(self._camera_settings[camera] or {})
        return settings

    def _check_camera_exposures(self) -> None:
        """Verify exposure on connected cameras against the controller flash sequence."""
        for camera in CAMERA_IDS:
            if self.frames.connected(camera):
                self._check_camera_exposure(camera)

    def _check_camera_exposure(
        self, camera: CameraId, *, settings: dict[str, Any] | None = None
    ) -> None:
        """Raise camera exposure if shorter than required or if auto exposure is active."""
        cam_settings = (
            dict(settings) if settings is not None else self._effective_camera_settings(camera)
        )
        check = assess_camera_exposure(self.controller_settings, cam_settings)
        seq = check.sequence
        if seq is None or check.state == "unknown_flash":
            return
        if check.state == "ok":
            self._exposure_tune_blocked.pop(camera, None)
            self._exposure_unverified_warned.pop(camera, None)
            return
        if check.state in ("unsupported_unit", "unreadable"):
            key: tuple[str, object] = (
                check.state,
                check.exposure_unit if check.state == "unsupported_unit" else None,
            )
            if self._exposure_unverified_warned.get(camera) == key:
                return
            self._exposure_unverified_warned[camera] = key
            min_us_text = format_us(seq.min_exposure_us)
            if check.state == "unsupported_unit":
                unit_text = (
                    repr(check.exposure_unit) if check.exposure_unit is not None else "missing"
                )
                self.warn(
                    f"camera_{camera}",
                    f"Camera {camera.upper()}: cannot check or adjust exposure because its "
                    f"exposure unit ({unit_text}) is not supported (requires log2 s). Minimum "
                    f"for the controller flash sequence: {min_us_text} "
                    f"(exposure >= {seq.min_log2}).",
                )
            else:
                self.warn(
                    f"camera_{camera}",
                    f"Camera {camera.upper()}: could not read current exposure; cannot verify "
                    f"the {min_us_text} minimum (exposure >= {seq.min_log2}) for the "
                    "controller flash sequence.",
                )
            return
        # state == "needs_tune"
        for pending in self._controls_wanted.get(camera, ()):
            if "exposure" in pending.wanted and (
                pending.auto_target == seq.min_log2 or pending.wanted["exposure"] >= seq.min_log2
            ):
                return
        if self._exposure_tune_blocked.get(camera) == (seq.key, seq.min_log2):
            return
        controls = {"exposure": float(seq.min_log2)}
        before = dict(self.frames.settings(camera) or cam_settings)
        queued = self._controls_wanted.setdefault(camera, [])
        for earlier in queued:
            before.update(earlier.wanted)
        min_us_text = format_us(seq.min_exposure_us)
        target_us_text = format_us(exposure_us_from_log2(seq.min_log2))
        try:
            self.frames.set_controls(camera, controls)
        except Exception as exc:
            self._exposure_tune_blocked[camera] = (seq.key, seq.min_log2)
            self.warn(
                f"camera_{camera}",
                f"Camera {camera.upper()}: could not raise exposure to {seq.min_log2} "
                f"({target_us_text}) for the controller flash sequence ({min_us_text}): {exc}",
            )
            return
        queued.append(
            _ControlChange(
                before,
                controls,
                auto_target=seq.min_log2,
                auto_seq_key=seq.key,
            )
        )
        reason = _exposure_tune_reason(check, min_us_text)
        self.info(
            f"camera_{camera}",
            f"Camera {camera.upper()}: set exposure to {seq.min_log2} ({target_us_text}) "
            f"because {reason}; controller flash sequence requires at least {min_us_text} "
            f"(exposure >= {seq.min_log2}).",
        )
        if not self.frames.connected(camera):
            self._controls_applied(camera, index=len(queued) - 1)  # the entry added above

    def _on_controls_applied_exposure(self, camera: CameraId, applied: _ControlChange) -> None:
        """Verify exposure readback after controls apply; warn once without retrying on failure."""
        if not self.frames.connected(camera):
            return
        if any("exposure" in item.wanted for item in self._controls_wanted.get(camera, ())):
            return
        seq = flash_sequence(self.controller_settings)
        if seq is None:
            return
        check = assess_camera_exposure(
            self.controller_settings, self._effective_camera_settings(camera)
        )
        if check.state == "ok":
            self._exposure_tune_blocked.pop(camera, None)
            self._exposure_unverified_warned.pop(camera, None)
            return
        if applied.auto_target is not None and applied.auto_seq_key == seq.key:
            self._exposure_tune_blocked[camera] = (seq.key, seq.min_log2)
            if check.state in ("unreadable", "unsupported_unit"):
                unit = check.exposure_unit if check.state == "unsupported_unit" else None
                self._exposure_unverified_warned[camera] = (check.state, unit)
            reason = _exposure_readback_reason(check, seq.min_log2)
            self.warn(
                f"camera_{camera}",
                f"Camera {camera.upper()}: automatic exposure adjustment to {seq.min_log2} "
                f"({format_us(exposure_us_from_log2(seq.min_log2))}) was not confirmed "
                f"({reason}); controller flash sequence requires "
                f"{format_us(seq.min_exposure_us)}.",
            )
            return
        self._check_camera_exposure(camera)

    def _on_controls_failed_exposure(
        self, camera: CameraId, failed: _ControlChange | None, ev: CameraEvent
    ) -> None:
        if not self.frames.connected(camera):
            return
        if any("exposure" in item.wanted for item in self._controls_wanted.get(camera, ())):
            return
        seq = flash_sequence(self.controller_settings)
        if (
            failed is not None
            and failed.auto_target is not None
            and seq is not None
            and failed.auto_seq_key == seq.key
        ):
            self._exposure_tune_blocked[camera] = (seq.key, seq.min_log2)
            err = ev.detail.get("error") or ev.text
            self.warn(
                f"camera_{camera}",
                f"Camera {camera.upper()}: automatic exposure adjustment to {seq.min_log2} "
                f"({format_us(exposure_us_from_log2(seq.min_log2))}) failed ({err}); "
                f"controller flash sequence requires {format_us(seq.min_exposure_us)}.",
            )
            return
        self._check_camera_exposure(camera)

    def _set_camera_controls(self, camera: str, controls: object) -> None:
        if camera not in ("a", "b"):
            self.message("error", "camera", f"unknown camera {camera!r}")
            return
        clean = camera_controls(controls)
        if clean is None:
            self.message("error", f"camera_{camera}", f"camera controls not valid: {controls!r}")
            return
        cam: CameraId = "a" if camera == "a" else "b"
        seq = flash_sequence(self.controller_settings)
        if "exposure" in clean and seq is not None:
            current = self._effective_camera_settings(cam)
            unit = current.get("exposure_unit")
            check_log2 = is_log2_s_unit(unit) or (not self.frames.connected(cam) and unit is None)
            if check_log2 and clean["exposure"] < seq.min_log2:
                min_us_text = format_us(seq.min_exposure_us)
                target_us_text = format_us(exposure_us_from_log2(seq.min_log2))
                # Atomic refusal: keep camera settings consistent when a request asks for an
                # exposure shorter than the controller flash sequence (for example with gain).
                text = (
                    f"Camera {cam.upper()}: exposure {clean['exposure']:g} is below the "
                    f"{min_us_text} minimum for the controller flash settings (requires "
                    f"exposure >= {seq.min_log2}, at least {target_us_text}). Nothing was set."
                )
                self.message("error", f"camera_{cam}", text)
                mode = self.frames.mode(cam)
                self.emit(
                    out.CameraStatus(
                        self.clock.now_ns(),
                        cam,
                        self.frames.connected(cam),
                        mode if mode in ("stream", "trigger") else self.camera_modes.get(cam),
                        text,
                    )
                )
                return
        before = dict(self.frames.settings(cam) or {})
        queued = self._controls_wanted.setdefault(cam, [])
        for earlier in queued:  # the changes that the service did not apply yet
            before.update(earlier.wanted)
        try:
            self.frames.set_controls(cam, clean)
        except Exception as exc:
            self.message("error", f"camera_{camera}", f"camera controls not set: {exc}")
            return
        queued.append(_ControlChange(before, clean))
        if not self.frames.connected(cam):
            # The service keeps the controls and sets them when the camera connects. Only the
            # entry added above is done: an older entry waits for the connect (issue #338).
            self._controls_applied(cam, index=len(queued) - 1)
            self.emit(
                out.CameraStatus(
                    self.clock.now_ns(),
                    cam,
                    False,
                    self.camera_modes.get(cam),
                    f"Camera {cam.upper()} is not connected. The app sets the controls when "
                    "it connects.",
                )
            )

    def _controls_applied(self, camera: CameraId, *, index: int = 0) -> _ControlChange:
        """events.jsonl ``settings`` events and session.json ``cameras.<x>.settings``.

        A connected camera: the settings that the camera service read back. A camera that is
        not connected: the last settings with the wanted controls (set at the connect).
        """
        queued = self._controls_wanted.get(camera)
        item = queued.pop(index) if queued and 0 <= index < len(queued) else _ControlChange({}, {})
        before, wanted = item.before, item.wanted
        settings = dict(self.frames.settings(camera) or {})
        connected = self.frames.connected(camera)
        if not connected:
            settings.update(wanted)
        for name, value in wanted.items():
            new = value if not connected else settings.get(name, value)
            if before.get(name) != new:
                self._jsonl("settings", f"camera_{camera}", name, before.get(name), new)
        if (
            "exposure" in wanted
            and connected
            and before.get("exposure_auto") is not None
            and settings.get("exposure_auto") is not None
            and before.get("exposure_auto") != settings.get("exposure_auto")
        ):
            self._jsonl(
                "settings",
                f"camera_{camera}",
                "exposure_auto",
                before.get("exposure_auto"),
                settings.get("exposure_auto"),
            )
        self._camera_settings[camera] = settings
        self._write_session_cameras()
        if connected:
            self._settings_after_frame.add(camera)  # again with the next frame (pixels)
        else:
            # The service of a camera that is not connected has old settings: no rewrite
            # from them. The settings are read again after the next connect.
            self._settings_after_frame.discard(camera)
            self._controls_at_connect.add(camera)
        return item

    def _controls_failed(self, camera: CameraId) -> _ControlChange | None:
        """The camera service could not set the oldest change: no settings event for it."""
        queued = self._controls_wanted.get(camera)
        return queued.pop(0) if queued else None

    def _reconnect(self, target: str) -> None:
        """Design 12: connect again now, without a restart of the app."""
        if target == "controller":
            fn = self._reconnect_link
            if fn is None:
                self.warn("link", "This link cannot connect again on request.")
                return
            if self.link_released:
                self.info(
                    "link",
                    "The controller port is released for the firmware update. The app connects "
                    "again when the update ends.",
                )
                return
            if self.link_ready:
                self.info("link", "The controller is connected. The app does not connect again.")
                return
            fn()
            self.info("link", "The app tries to connect to the controller now.")
        elif target in ("a", "b"):
            cam: CameraId = "a" if target == "a" else "b"
            if self.frames.connected(cam):
                self.info(
                    f"camera_{cam}",
                    f"Camera {cam.upper()} is connected. The app does not open it again.",
                )
                return
            try:
                self.frames.reconnect(cam)
            except Exception as exc:
                self.warn(f"camera_{cam}", f"camera {cam.upper()} not opened again: {exc}")
                return
            self.info(f"camera_{cam}", f"The app tries to open camera {cam.upper()} now.")
        else:
            self.warn("app", f"unknown reconnect target {target!r}")

    def _set_current(self, field: str, value: str | None) -> None:
        if field not in ("club", "ball", "player"):
            self.warn("labels", f"unknown current value {field!r}")
            return
        if field == "ball" and value is not None and value not in BALL_TYPES:
            self.warn("labels", f"ball must be one of {', '.join(BALL_TYPES)}")
            return
        setattr(self.current, field, value)
        c = self.current
        self.emit(out.CurrentValues(self.clock.now_ns(), c.club, c.ball, c.player))
        session = self.session
        if field == "ball":
            self._write_task("session.json ball", lambda: _set_session_ball(session, value))
            if self.analysis is not None:
                self.analysis.ball_type(value)  # issue #306: a marked ball, the warm-up
        elif field == "player" and value is not None:
            self._write_task("session.json players", lambda: _add_player(session, value))

    # ================================================================== session end

    def end_session(self) -> None:
        """Stop the capture: the open records, ``stop``, the cameras (in the core thread).

        ``ended`` is True at the end also after an error, so the thread and ``join`` end.
        """
        if self.ended or self._ending:
            return
        self._ending = True
        try:
            self._end_capture()
        finally:
            self.ended = True
            self._refuse_late_annotations()

    def _refuse_late_annotations(self) -> None:
        """After the end (any thread): the changes of the image labels in the inbox fail at once
        (issue #339). The caller of such a command waits for its result.

        The core calls it after it sets ``ended``, and ``put`` calls it after it puts a command
        in the inbox and reads ``ended``. Thus one of the two finds each command.
        """
        for item in self._drain():
            if isinstance(item, cmd.EditRecordAnnotations):
                _refuse_after_end(item)

    def _end_capture(self) -> None:
        # Design 9: the end of a session sends stop. It never arms. stop is the last command:
        # the arm manager closes its ArmLink (it waits for an arm command on its way) and
        # drops its queue; the link jobs that still wait are dropped (before and after the
        # grace time).
        # The ArmLink does not wait for a 'ball present' on its way (its ack can take seconds):
        # then 'stop' goes at once, and again after it.
        gate_busy = self.arm.shutdown()
        self._drop_link_jobs()
        # A shot that the stop ends still sends its records: take them during a short grace
        # time.
        if self._link is not None and self.link_ready:
            self.arm.session_stop_done(self._session_stop())
            self._grace(self.config.end_grace_s)
            if gate_busy:
                done = self.arm.wait_gate(GATE_OPEN_TIMEOUT_S)
                if not done:
                    self.warn("link", "'ball present' did not end at the session end")
                if self.link_ready:
                    self.arm.session_stop_done(self._session_stop())  # stop is the last command
        self._drop_link_jobs()
        # The open shots and the dump: complete them now with the data that arrived.
        self.assembly.close_all(CLOSED_SESSION_END, force=True)
        if self.dumps.active:
            self.dumps.finish("the session ended before the end of the dump")
        # The cameras: the trigger-mode frames that nobody took are orphan frames.
        leftovers = self.frames.stop()
        for item in self._drain():
            if isinstance(item, FrameExpired):
                self._on_expired(item.frame)
            elif isinstance(item, cmd.EditRecordLabels):
                self._edit_record_labels(item)  # the writer is still open
            else:
                self._end_item(item)
        for frame in leftovers:  # the frames that the core took are not in the rings
            if not self.tee.is_watch_frame(frame):
                self._submit_orphan(frame)
        self._link_jobs.close(5.0)
        self.arm.close_jobs(5.0)
        self.tee.close(5.0)
        # The disk job runner (the checks of the free disk space and the calibration jobs)
        # closes last, also when a step fails (issue #293): a write result that the live
        # analysis handles at the end can submit a check of the free disk space. The close
        # waits at most 5 s for the queued jobs, as before; these jobs now run during the two
        # steps. Their JobDone results come to the inbox; _end_item drops them.
        try:
            if self.analysis is not None:
                self._finish_live_analysis(self.config.live_analysis_close_s)
            if self.opengolfsim is not None:
                self._finish_opengolfsim()
        finally:
            self._disk_jobs.close(5.0)
        # The changes of the image labels that came during the last steps (issue #339).
        for item in self._drain():
            if isinstance(item, cmd.EditRecordAnnotations):
                self._edit_record_annotations(item)
        # The caller closes the storage writer and then ends the Session, outside the core
        # thread (finish_session): the counts come from the finished records on the disk.

    def _finish_opengolfsim(self) -> None:
        """The session end of the OpenGolfSim output (issue #243): each shot gets its message
        and its status before the core ends.

        Bounded in time: ``flush`` waits at most ``OGS_END_FLUSH_S`` for the shots of the last
        results, and ``close`` waits at most ``CLOSE_WAIT_S`` (0.5 s) for the worker thread.
        The bridge gives each outcome to the inbox, from the worker thread. The core reads the
        inbox after ``flush`` and one more time after ``close``: ``close`` gives an outcome to
        each shot that has none (a shot in the queue is not sent; a shot on its way gets its
        outcome or, if the worker did not end in time, the text that it has no outcome).
        """
        assert self.opengolfsim is not None
        self._end_ogs_items()
        try:
            # The shots of the last results go before the output closes (bounded).
            self.opengolfsim.flush(OGS_END_FLUSH_S)
        except Exception as exc:
            log.exception("core: OpenGolfSim flush failed")
            self.warn("opengolfsim", f"OpenGolfSim output failed at the session end: {exc}")
        self._end_ogs_items()
        try:
            self.opengolfsim.close()
        except Exception as exc:
            log.exception("core: OpenGolfSim close failed")
            self.warn("opengolfsim", f"OpenGolfSim output did not close: {exc}")
        self._end_ogs_items()

    def _end_ogs_items(self) -> None:
        """Handle the messages and the statuses of the OpenGolfSim output that are in the
        inbox now (no wait), and the changes of the image labels. The other inputs are
        dropped: the core ends."""
        for item in self._drain():
            if isinstance(item, _OgsStatus | _OgsMessage | cmd.EditRecordAnnotations):
                self._end_item(item)

    def _end_item(self, item: object) -> None:
        """An input at the session end. The messages and the statuses of the OpenGolfSim
        output are always handled (issue #243), and the changes of the image labels (issue
        #339: the writer is still open, and the caller waits for the result). With the live
        analysis on: also the results of the writer and of the analysis. The other inputs are
        dropped."""
        if isinstance(item, _OgsStatus):
            self._emit_ogs_snapshot(item.snapshot)
        elif isinstance(item, _OgsMessage):
            self.message(item.level, "opengolfsim", item.text)
        elif isinstance(item, cmd.EditRecordAnnotations):
            self._edit_record_annotations(item)
        elif self.analysis is None:
            return
        elif isinstance(item, WriteResult):
            self._on_written(item)
        elif isinstance(item, LiveMessage):
            self.message(item.level, "analysis", item.text)  # type: ignore[arg-type]
        elif isinstance(item, LiveFailed):
            self._live_not_written(item.number, f"no live analysis result: {item.text}")

    def _finish_live_analysis(self, limit_s: float) -> None:
        """The session end with the live analysis on (review R1 and R2 of pull request #203).

        The writer is still open: it closes after the core. The core handles the results of
        the writer (the last records, also those of ``close_all``) and of the analysis tasks,
        until the writer is idle, no job waits and the inbox is empty, or until ``limit_s``.
        The storage writer gives each result before it decreases ``pending``: thus "idle" with
        an empty inbox means that no result can come. The shot records without a result are
        named in one warning.
        """
        assert self.analysis is not None
        deadline = time.monotonic() + max(0.0, limit_s)
        has_pending = hasattr(self._writer, "pending")
        while True:
            try:
                item = self.inbox.get(timeout=0.02)
            except queue.Empty:
                idle = self.analysis.waiting == 0 and (
                    not has_pending or self._writer.pending == 0  # type: ignore[attr-defined]
                )
                if idle and self.inbox.empty():
                    break
                if time.monotonic() >= deadline:
                    break
                continue
            if isinstance(item, FrameExpired):
                self._on_expired(item.frame)
            elif isinstance(item, cmd.EditRecordLabels):
                self._edit_record_labels(item)
            else:
                self._end_item(item)
            if time.monotonic() >= deadline:
                break
        self.analysis.close(0.0)
        if self._live_open:
            numbers = sorted(self._live_open)
            shown = ", ".join(str(n) for n in numbers[:10]) + (", ..." if len(numbers) > 10 else "")
            self.warn(
                "analysis",
                f"{len(numbers)} shot records have no live analysis result (records {shown}): "
                f"the session end waits at most {limit_s:g} s. Use flopshot-analyse on the "
                "session.",
            )

    def _session_stop(self) -> bool:
        """``stop`` of the session end. True if the controller confirmed it."""
        assert self._link is not None
        try:
            reply = self._link.request("stop")
        except LinkError as exc:
            self.warn("link", f"'stop' at the session end was not done: {exc}")
            return False
        if not reply.ok:
            self.warn("controller", f"'stop' refused: {reply.text}")
        return reply.ok

    def _drop_link_jobs(self) -> None:
        dropped = self._link_jobs.drop_queued()
        if dropped:
            log.info("session end: link jobs not sent: %s", ", ".join(dropped))

    def _grace(self, seconds: float) -> None:
        """Handle the inputs that arrive in the next ``seconds`` (not a second session end)."""
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            try:
                item = self.inbox.get(timeout=left)
            except queue.Empty:
                return
            if not isinstance(item, cmd.EndSession):
                self.handle(item)

    def _drain(self) -> list[object]:
        items: list[object] = []
        while True:
            try:
                items.append(self.inbox.get_nowait())
            except queue.Empty:
                return items


# ====================================================================== helpers


def _continues(new: Labels, known: Labels) -> bool:
    """The history of ``new`` starts with the history of ``known`` (the browser read the
    labels that the core knows, or newer ones)."""
    return new.history[: len(known.history)] == known.history


@dataclass(frozen=True, slots=True)
class RestoreResult:
    before: dict[str, Any]
    after: dict[str, Any]
    changes: list[tuple[str, Any, Any, bool, str]]  # name, old, new, ok, text


def restore_settings(link: SafeLink, wanted: dict[str, Any]) -> RestoreResult:
    """Design 7.2 step 4: read the settings with ``get``; send the session values that differ.

    Runs in the link job thread.
    """
    reply = link.request("get")
    if not reply.ok or reply.ack.settings is None:
        raise LinkError(f"'get' gave no settings: {reply.text}")
    before = dict(reply.ack.settings)
    after = dict(before)
    changes: list[tuple[str, Any, Any, bool, str]] = []
    for name, value in wanted.items():
        if before.get(name) == value:
            continue
        set_reply = link.request(f"set {name} {value}")
        changes.append((name, before.get(name), value, set_reply.ok, set_reply.text))
        if set_reply.ok:
            after[name] = value
    return RestoreResult(before, after, changes)


@dataclass(frozen=True, slots=True)
class SettingChange:
    """``set_reply`` None: no answer to ``set`` (``set_error``); the controller possibly
    took the value."""

    set_reply: Reply | None
    get_reply: Reply | None
    get_error: str | None = None
    set_error: str | None = None


def change_setting(link: SafeLink, name: str, value_text: str) -> SettingChange:
    """``set <name> <value>``, then ``get`` (also after a refusal or a failed ``set``: the
    controller can have taken the value). Link job thread."""
    set_reply: Reply | None = None
    set_error: str | None = None
    try:
        set_reply = link.request(f"set {name} {value_text}")
    except LinkError as exc:
        set_error = str(exc)
    try:
        return SettingChange(set_reply, link.request("get"), None, set_error)
    except LinkError as exc:
        return SettingChange(set_reply, None, str(exc), set_error)


_SETTING_NAME = re.compile(r"[a-z][a-z0-9_]{0,31}")
_SETTING_TEXT = re.compile(r"[A-Za-z0-9_.,+-]{1,40}")


def setting_text(value: object) -> str | None:
    """The text of a setting value for ``set`` (one word), or None if it is not valid."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        text = str(value)
    elif isinstance(value, float):
        return _float_text(value)
    elif isinstance(value, str):
        text = value.strip()
    else:
        return None
    return text if _SETTING_TEXT.fullmatch(text) else None


#: The firmware parse_float (settings_logic.c): digits and one '.', at most 12 characters.
FLOAT_TEXT_MAX = 12
_FLOAT_TEXT = re.compile(r"[0-9]+(\.[0-9]+)?")


def _float_text(value: float) -> str | None:
    """A float with fixed decimals (at most 6) that the firmware accepts, or None."""
    if not math.isfinite(value) or value < 0:
        return None
    if value.is_integer():
        text = str(int(value))
        return text if len(text) <= FLOAT_TEXT_MAX else None
    for decimals in range(6, 0, -1):
        text = f"{value:.{decimals}f}".rstrip("0").rstrip(".")
        if len(text) <= FLOAT_TEXT_MAX and _FLOAT_TEXT.fullmatch(text):
            if float(text) == 0.0:
                return None  # too small for the decimals: not the value that the user gave
            return text
    return None


def setting_ranges(ranges: dict[str, Any] | None) -> dict[str, dict]:
    """The ranges of ``get`` (controller link 7.3) as ``{"min", "max"}`` or ``{"values"}``."""
    result: dict[str, dict] = {}
    for name, value in (ranges or {}).items():
        if isinstance(value, dict):
            result[name] = dict(value)
        elif (
            isinstance(value, list)
            and len(value) == 2
            and all(isinstance(v, int | float) and not isinstance(v, bool) for v in value)
        ):
            result[name] = {"min": value[0], "max": value[1]}
        elif isinstance(value, list):
            result[name] = {"values": list(value)}
        else:
            result[name] = {"values": [value]}
    return result


def camera_controls(controls: object) -> dict[str, float] | None:
    """The camera controls as names and finite numbers, or None if they are not valid."""
    if not isinstance(controls, dict) or not controls:
        return None
    clean: dict[str, float] = {}
    for name, value in controls.items():
        if not isinstance(name, str) or not name:
            return None
        if isinstance(value, bool) or not isinstance(value, int | float):
            return None
        if not math.isfinite(value):
            return None
        clean[name] = float(value)
    return clean


def _stored_arm_time(session: Session) -> int | None:
    """``settings.arm_time_s`` of session.json if it is valid (a session opened again)."""
    settings = session.info.extra.get("settings")
    value = settings.get("arm_time_s") if isinstance(settings, dict) else None
    try:
        return check_arm_time(value)  # type: ignore[arg-type]
    except ValueError:
        return None


def _set_app_setting(session: Session, arm_time_s: int) -> None:
    """session.json ``settings`` (format 6.1): the app settings of the session."""
    extra = dict(session.info.extra)
    settings = dict(extra.get("settings") or {})
    settings["arm_time_s"] = arm_time_s
    extra["settings"] = settings
    session.update(extra=extra)


def _set_session_ball(session: Session, ball: str | None) -> None:
    notes = session.info.notes
    notes.ball = ball
    session.set_notes(notes)


def _add_player(session: Session, player: str) -> None:
    players = session.info.players
    if player not in players:
        session.set_players([*players, player])


def finish_session(
    writer: RecordSink, session: Session, timeout: float = 60.0
) -> tuple[SessionInfo, str | None]:
    """After the core has ended: close the storage writer (its queued records and tasks are
    written), then end the Session (``end_utc``, the counts from the disk, ``session_end``).
    Not in the core thread. Returns session.json and an error text (or None)."""
    error = None
    if not writer.close(timeout):
        error = f"the storage writer did not stop in {timeout:g} s"
    try:
        return session.end(), error
    except Exception as exc:
        text = f"the session end was not written: {type(exc).__name__}: {exc}"
        try:
            session.close()  # release the lock; end_utc stays null
        except Exception as close_exc:
            text += f"; the session close failed too: {close_exc}"
        return session.info, text if error is None else f"{error}; {text}"


@dataclass(frozen=True, slots=True)
class _ControlChange:
    before: dict[str, Any]
    wanted: dict[str, float]
    auto_target: int | None = None
    auto_seq_key: FlashSequenceKey | None = None
    at_connect: bool = False


def _exposure_tune_reason(check: CameraExposureCheck, min_us_text: str) -> str:
    parts: list[str] = []
    if check.exposure_auto is True:
        parts.append("auto exposure was on")
    if (
        check.exposure is not None
        and check.sequence is not None
        and check.exposure < check.sequence.min_log2
    ):
        parts.append(
            f"exposure {check.exposure:g} ({format_us(exposure_us_from_log2(check.exposure))}) "
            f"was below {min_us_text}"
        )
    return " and ".join(parts) if parts else f"exposure was below {min_us_text}"


def _exposure_readback_reason(check: CameraExposureCheck, target_log2: int) -> str:
    if check.state == "unsupported_unit":
        return f"unsupported exposure unit {check.exposure_unit!r}"
    if check.state == "unreadable" or check.exposure is None:
        return "exposure readback is not available"
    if check.exposure_auto is True:
        return f"exposure_auto stayed True (exposure {check.exposure:g})"
    return f"readback is {check.exposure:g} (requires >= {target_log2})"


@dataclass(frozen=True, slots=True)
class _OgsStatus:
    snapshot: OpenGolfSimSnapshot


@dataclass(frozen=True, slots=True)
class _OgsMessage:
    level: out.Level
    text: str


def _same_folder(a: Path, b: Path) -> bool:
    """True for two paths of the same folder (Windows: no case)."""
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _refuse_after_end(c: cmd.EditRecordAnnotations) -> None:
    """The result of a change of the image labels that came after the session end."""
    log.warning("core: image labels of record %s not written: the session ended", c.number)
    if c.done.set_running_or_notify_cancel():
        c.done.set_exception(RuntimeError(ANNOTATIONS_ENDED_TEXT))


def _copy_future(source: Future[Any], target: Future[Any]) -> None:
    """Give the outcome of ``source`` to ``target`` (the writer thread calls it)."""
    if not target.set_running_or_notify_cancel():
        return
    exc = source.exception()
    if exc is not None:
        target.set_exception(exc)
    else:
        target.set_result(source.result())
