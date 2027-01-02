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
from enum import IntEnum
from pathlib import Path
from typing import Any, Protocol

from flopshot.analysis.calibration import session_mic_distance_m
from flopshot.calibration.store import calibration_root_for
from flopshot.cameras.frame_times import arrival_ns
from flopshot.cameras.interface import CameraId, CameraMode, Frame
from flopshot.cameras.rotation import rotations_differ_text
from flopshot.cameras.service import CameraEvent, FrameExpired
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.analysis import (
    LIVE_QUEUE_LIMIT,
    LiveAnalysis,
    LiveCalibration,
    LiveCalibrationState,
    LiveFailed,
    LiveMessage,
    LiveWrite,
    task_number,
)
from flopshot.core.arm import (
    GATE_OPEN_TIMEOUT_S,
    GATE_TAGS,
    TAG_CAL_FRAMES,
    USER_STOP,
    ArmManager,
    ArmPrep,
    check_arm_time,
)
from flopshot.core.arm import TAGS as ARM_TAGS
from flopshot.core.assembly import ShotAssembly
from flopshot.core.board_capture import BOARD_TAGS, BoardCaptureManager
from flopshot.core.calibration import (
    CAL_TAGS,
    TAG_CAL_SHOT_MOVE,
    CalibrationManager,
    movement_task_number,
)
from flopshot.core.clock import AppClock, best_relation
from flopshot.core.config import CoreConfig
from flopshot.core.controls import CameraControls
from flopshot.core.controls import camera_controls as camera_controls  # the tests use it here
from flopshot.core.counts import SessionCounter
from flopshot.core.dumping import DumpManager
from flopshot.core.frames import FrameSource
from flopshot.core.health import failed_text, reset_text
from flopshot.core.jobs import JobDone, JobRunner, Jobs
from flopshot.core.labelling import FAILED, OPEN, WRITING, Change, LabelBook
from flopshot.core.missed import OpenDump
from flopshot.core.offset_learning import SETTING as OFFSET_SETTING
from flopshot.core.offset_learning import TAG_OFFSET, OffsetManager
from flopshot.core.ogs_device import DeviceTracker
from flopshot.core.referencing import OUTPUT_OFF_TEXT, ReferenceManager
from flopshot.core.rotation import CameraRotations
from flopshot.core.safety import Requester, SafeLink, SessionEnds, SettingsLock
from flopshot.core.settings_rules import (
    next_setting,
    plan_settings,
    same_value,
    warning_after,
    warning_still_true,
)
from flopshot.core.shots import CLOSED_SESSION_END, ShotContext
from flopshot.core.tee import TAG_SETTINGS, TEE_SETTINGS, TEE_TAGS, TeeManager, WatcherFactory
from flopshot.core.tee_fw import (
    CAMERA_SYNC,
    STREAM_CAMERA_SYNC,
    STREAM_OLD_FIRMWARE,
    STREAM_SYNC_TEXT,
    SYNC_LEFT_TEXT,
    SYNC_STAYS_TEXT,
    TEE_ACK_S,
    TRIGGER_CAMERA_SYNC,
)
from flopshot.core.watch_light import GATE_HELD, WatchLight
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
    Cal,
    CalFrame,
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
    is_eligible_record,
)
from flopshot.output.sendstate import MAX_RECORD_SENDS, SendEvent
from flopshot.storage import labels as lab
from flopshot.storage import names
from flopshot.storage.disk import DiskLevel, DiskStatus, UsageFunction, check_free_space
from flopshot.storage.fileio import error_cause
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
from flopshot.storage.recovery import EarlierRecords
from flopshot.storage.session import Session
from flopshot.storage.writer import WriteResult, WriteState

log = logging.getLogger(__name__)

#: The largest number of shot records that wait for the OpenGolfSim output: the records that
#: wait for their live analysis (``LIVE_QUEUE_LIMIT``) and some more.
OGS_PENDING_LIMIT = LIVE_QUEUE_LIMIT + 16

#: The largest number of finished shot records that ``SendOpenGolfSimAgain`` can name (the
#: newest records). It is more than ``MAX_RECORD_SENDS``: a record without a send state (for
#: example a false trigger) also has a place here, and each record of ``OpenGolfSimStatus.sends``
#: must be here. A record has no image here, thus it is small.
OGS_AGAIN_LIMIT = 4 * MAX_RECORD_SENDS

#: The refusal of a record that waits for its write or its analysis.
OGS_OPEN_TEXT = "its write or its analysis did not end yet"
#: The refusal of a record that the storage writer could not write.
OGS_LOST_TEXT = "it was not written"

#: The longest wait at the session end for the OpenGolfSim shots of the last live results.
OGS_END_FLUSH_S = 1.0

#: The longest time that a written shot record waits for its movement check and for its
#: ``movement.json`` before the live analysis gets it (issue #411). First value: one check of
#: two images 1280 x 800 took 0.25 s to 0.55 s, the write of the file less than 2 ms (a cloud
#: computer with 4 processors), and one check of the watch frames can be before it in the same
#: job runner. A fixture solve before it can take longer: then the record does not wait for it.
LIVE_MOVEMENT_WAIT_S = 2.0

#: The name of the empty writer task before a check of the live calibration (issue #411): the
#: analysis thread reads session.json, thus the check starts after the writes before it.
LIVE_CHECK_TASK = "live calibration check"

Record = ShotRecord | MissedRecord
RecordConsumer = Callable[[Record], None]
Listener = Callable[[out.CoreEvent], None]

#: The settings that switch a detector on or off (issue #559: the source of a blocked trigger).
DETECTOR_SETTINGS = frozenset({"radar_enable", "mic_enable"})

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
#: The port is open, but the controller gives no answer (design 12, issue #426).
NO_ANSWER_TEXT = (
    "The controller does not answer. The app closes the port and opens it again after 2 s, "
    "until the controller answers (one try takes approximately 10 s). If the strobe was "
    "armed, it stays armed until the end of its arm time."
)
#: ``Reconnect("controller")`` with a ready link (design 12, issue #426).
RECONNECT_TEXT = "The app closes the controller port and opens it again now."
RECONNECT_ARMED_TEXT = (
    "The app does not connect to the controller again: the strobe is armed, or its arm state "
    "is not known. Push Stop, wait until the strobe is not armed, then connect again."
)
RECONNECT_RECORD_TEXT = (
    "The app does not connect to the controller again: a shot record or a missed-shot dump is "
    "open. Wait for its end, then connect again."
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
#: ``ApplySettings`` (issue #427): a group of settings goes only while the strobe is not armed.
APPLY_ARMED_TEXT = (
    "The strobe is armed, or an arm command is on its way. Push Stop, then apply the settings "
    "again."
)
APPLY_UNCONFIRMED_TEXT = (
    "The controller did not confirm its arm state yet. Wait, then apply the settings again."
)
POSSIBLY_TAKEN_TEXT = "The controller possibly took the value."
APPLY_RESTART_TEXT = (
    "The controller restarted while the app sent the settings: it lost the new values. The app "
    "sends the earlier values of the session again. Compare, then apply the settings again."
)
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
        calibration_jobs: Jobs | None = None,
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
        earlier: EarlierRecords | None = None,
        tee_watch: cmd.SetTeeWatch | None = None,
        arm_time_s: int | None = None,
        learn_offset: bool = True,
    ) -> None:
        """``earlier``: the part of a continued session that is on the disk (issue #428).
        ``tee_watch`` and ``arm_time_s``: the kept settings of the unit (issue #555). The values
        in session.json have priority over them. ``learn_offset``: the switch of the learning of
        ``impact_offset_mm`` (issue #546)."""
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
        #: Held for each ``set``, and by an arm job from its settings to its arm command.
        self.settings_lock = SettingsLock()
        self._link = (
            SafeLink(link, self.settings_lock, lambda: self.arm.ended) if link is not None else None
        )
        # Reconnect (design 12): the LinkClient opens the port at once. Only this method.
        self._reconnect_link: Callable[..., None] | None = getattr(link, "reconnect_now", None)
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
        # The jobs of the calibration (core/calibration.py): a fixture solve can take some
        # seconds, and the check of the free disk space must not wait for it (issue #362).
        self._calibration_jobs: Jobs = calibration_jobs or JobRunner(
            self.put, "core-calibration-jobs"
        )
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
        # A continued session: session.json keeps the data of a camera that does not connect
        # again. A new session has none.
        self._stored_cameras = dict(session.info.cameras)
        self._stored_camera_settings = dict(session.info.camera_settings)
        # The camera controls and the automatic exposure (core/controls.py).
        self.controls = CameraControls(self)
        self.rotation = CameraRotations(self)
        # The device status for OpenGolfSim (issue #425): ``emit`` gives it each event, also
        # while there is no output. It only reads the events.
        self._ogs_device = DeviceTracker()
        self._shown_warnings: set[tuple[str, int | None, str]] = set()
        # The records (kind, number) whose folder rename waits in the storage writer.
        self._waiting_renames: set[tuple[str, int | None]] = set()
        self.current = current or Current()

        # Controller state
        self.hello: Hello | None = None
        self.boot = 0  # start-up number in the session (0: no hello yet)
        self.boot_id: int | None = None
        #: The start-ups (``boot`` of ``hello``) whose health the user knows (issue #429).
        self._health_shown: set[int | None] = set()
        self.link_ready = False
        #: The last ``LinkStatus`` tells "no answer" (design 12, issue #426).
        self.link_silent = False
        # The warnings shown since the controller stopped to answer, until the next LinkReady.
        self._silent_shown: set[str] = set()
        # The message of a ``LinkRefused``, until its ``LinkDisconnected``.
        self._refused_text = ""
        # ``Reconnect``: until the port opens or closes, or the link is ready or refused.
        self._reconnect_asked = False
        self.session_settings: dict[str, Any] | None = None
        self.controller_settings: dict[str, Any] | None = None
        self._relations: dict[int | None, ClockRelation] = {}
        self._stale_warned = False
        # Design 7.2 step 4 after a failed first try: send the session settings at the next
        # clock measurement or handshake (one more try).
        self._restore_retry = False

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
        self._earlier = earlier
        if earlier is not None:
            self._take_earlier(earlier)
        # The arm manager (design 9): the only part that sends the arm commands. A session
        # that the app opens again keeps its arm time (session.json settings.arm_time_s).
        self.arm = ArmManager(
            self,
            link,
            arm_jobs or JobRunner(self.put, "core-arm-jobs"),
            _stored_arm_time(session) or _kept_arm_time(arm_time_s) or self.config.arm_time_s,
            gate_jobs=gate_jobs or JobRunner(self.put, "core-gate-jobs"),
            # Owner rule: stop always goes at once (its own runner, review N10 and N11).
            stop_jobs=stop_jobs or JobRunner(self.put, "core-stop-jobs"),
        )
        #: The learning of the distance from the radar to the impact (issue #546).
        self.offset = OffsetManager(self, learn_offset)
        #: The watch flashes as light for the setup (issue #557). Before the tee watcher, which
        #: asks it for ``requested``.
        self.light = WatchLight(self)
        # The tee watcher (issues #53 and #54): its detector runs in its own job thread.
        self.tee = TeeManager(self, factory=tee_factory, jobs=tee_jobs)
        self.tee.load()  # a session that the app opens again keeps its settings
        self._kept_tee_watch = tee_watch
        if arm_time_s is not None and _kept_arm_time(arm_time_s) is None:
            self.warn(
                "strobe",
                f"The kept arm time {arm_time_s!r} is not valid and is not used. The arm time is "
                f"{self.arm.arm_time_s} s.",
            )
        # The calibration store follows the data root of the session (review F9 of #202): the
        # folder ``calibrations`` in the data root, the folder above the session folder.
        #: The camera calibration with the strobe (issue #528). Before the calibration manager,
        #: which asks it for ``holds_gate``.
        self.board = BoardCaptureManager(self)
        self.calibration = CalibrationManager(
            self,
            calibration_root=calibration_root
            if calibration_root is not None
            else calibration_root_for(session.folder.parent),
        )
        self._shot_analyzer = shot_analyzer
        self._ogs_pending: dict[int, ShotRecord] = {}
        # The finished shot records of the session for ``SendOpenGolfSimAgain``: the reduced
        # record with its labels of now, and its folder.
        self._ogs_records: dict[int, tuple[ShotRecord, Path]] = {}
        self._ogs_lost = 0  # the last shot record that was not written
        # The last shot record that the user interface knows (``_ogs_last_record``).
        self._ogs_last_told: tuple[int | None, str] = (None, "")
        self._ogs_sequence = 0  # ``OpenGolfSimSnapshot.sequence`` of the last status
        # The live analysis (issue #90, core/analysis.py): True makes it for this session;
        # the tests can give their own. None: off (the outputs read analysis.json at the
        # write of the record, as before).
        self.analysis: LiveAnalysis | None
        if isinstance(live_analysis, LiveAnalysis):
            self.analysis = live_analysis
        elif live_analysis:
            # The live analysis reads the store of the calibration manager (issue #411).
            self.analysis = LiveAnalysis(
                session.folder,
                app=self.app,
                session_id=session.session_id,
                submit_write=writer.submit_task,
                put=self.put,
                calibration_root=self.calibration.calibration_root,
                worker_processes=self.config.live_analysis_workers,
            )
        else:
            self.analysis = None
        # The shot records that went to the writer and have no live result yet (the warning of
        # the session end names them).
        self._live_open: set[int] = set()
        # The written shot records that wait for their movement check (issue #411), in the
        # sequence of their writes: record number -> folder and time limit (app clock, ns).
        self._live_held: dict[int, _HeldRecord] = {}
        # The last LiveCalibrationStatus (issue #411): an equal one is not given again.
        self._live_calibration: out.LiveCalibrationStatus | None = None
        # The number of the calibration checks until now, and its value when the analysis got
        # each record: a result with a smaller value is older than the last check.
        self._live_checks = 0
        self._live_checks_at: dict[int, int] = {}
        # The mode of the session and the reference data (design 10.3, core/referencing.py).
        self.reference = ReferenceManager(
            self,
            lambda: self._writer,
            earlier=() if earlier is None else [r.number for r in earlier.records],
        )
        #: The shot records that waited for their analysis at a change of the mode.
        self._ogs_mode_before: set[int] = set()
        self._ogs_refused_at_start = opengolfsim is not None and self._ogs_refused(opengolfsim)
        if opengolfsim is not None and self._ogs_refused_at_start:
            opengolfsim = dataclasses.replace(opengolfsim, enabled=False)
        # A given bridge keeps its own listeners (``on_status``, ``on_message``, ``on_send``):
        # the core gets its status, its messages and its send events only if its maker gives
        # them to the core.
        self.opengolfsim: OpenGolfSimBridge | None = opengolfsim_bridge
        if opengolfsim_bridge is not None:
            opengolfsim_bridge.set_played(self._played)
            config_now = opengolfsim_bridge.config
            self._ogs_device.set_output(config_now.enabled, config_now.persistent)
            opengolfsim_bridge.set_device_status(self._ogs_device.decision)
        elif opengolfsim is not None:
            self.opengolfsim = self._make_opengolfsim(opengolfsim)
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
        if self.ended and isinstance(item, _LATE_COMMANDS):
            self._refuse_late_annotations()  # the core reads the inbox no more

    def start(self) -> None:
        if _stored_arm_time(self.session) != self.arm.arm_time_s:
            self._write_arm_time()
        if self._kept_tee_watch is not None:
            self.tee.apply_kept(self._kept_tee_watch)
        if self._earlier is not None:
            self._emit_continued(self._earlier)
        # The session row: zero, or the counts of the earlier part of a continued session.
        self.emit(self.counts.event(self.clock.now_ns()))
        self.calibration.publish()
        self.calibration.warn_at_start()
        self.reference.publish()
        if self._ogs_refused_at_start:
            self.warn("opengolfsim", OUTPUT_OFF_TEXT)
        if self.opengolfsim is not None:
            self._emit_ogs_snapshot(self.opengolfsim.snapshot())
        self.check_disk()
        if self.analysis is not None:
            # A marked ball: the warm-up of the spin step before the first shot (issue #306).
            self.analysis.ball_type(self.current.ball)
            self._emit_live_calibration(LiveCalibration("unknown"), None)
            self._check_live_calibration()
        self._thread = threading.Thread(target=self.run, name="core", daemon=True)
        self._thread.start()

    def _take_earlier(self, earlier: EarlierRecords) -> None:
        """A continued session (issue #428): the counts, the labels of the last records (the
        report keys change the last record) and the start-up number of the controller."""
        for record in earlier.records:
            self.counts.add(record)
            self.labels.add(record.number, record.kind, record.labels)
            self.labels.written(record.number, True)
        self.boot = earlier.boot

    def _emit_continued(self, earlier: EarlierRecords) -> None:
        now, count = self.clock.now_ns(), len(earlier.records)
        text = f"The session continues: it has {count} record{'' if count == 1 else 's'}."
        last = earlier.records[-out.CONTINUED_RECORDS :]
        self.emit(out.SessionContinued(now, str(self.session.folder), count, last, text))
        c = self.current
        self.emit(out.CurrentValues(now, c.club, c.ball, c.player))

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

    def _record_or_dump_open(self) -> bool:
        """A close of the port now loses records: a shot record or a missed-shot dump is open."""
        return self.record_in_progress() or self.dumps.active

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
            elif isinstance(item, _REFERENCE_CHANGES):
                self.reference.refuse_after_end(item)
            elif isinstance(item, cmd.SetCameraRotation):
                self.rotation.refuse_after_end(item)
            return
        try:
            self._input(item)
        finally:
            if not self.ended:
                self.light.poll()
                self.board.wait_step()

    def _input(self, item: object) -> None:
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
            self._reconnect_asked = False
            if not self.link_silent:  # else "no answer" stays until the controller answers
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
            self._reconnect_asked = False  # the client closes the port for the refusal
            if self.link_silent:  # the controller answered: "no answer" is not correct now
                self.emit(
                    out.LinkStatus(item.t_ns, False, False, item.message, None, self.link_port)
                )
            self._end_silent()
            self._refused_text = item.message
            self.error("link", item.message)
            self.arm.on_link()
        elif isinstance(item, LinkProblem):
            if self._silent_shown:
                self._warn_silent(item.text)
            else:
                self.warn("link", item.text)
        elif isinstance(item, cmd.EndSession):
            self.end_session()
        elif isinstance(item, cmd.Command):
            self._on_command(item)
        elif isinstance(item, _OgsStatus):
            self._on_ogs_status(item)
        elif isinstance(item, _OgsMessage):
            self._on_ogs_message(item)
        elif isinstance(item, _OgsSend):
            self._on_ogs_send(item)
        elif isinstance(item, LiveMessage):
            self._on_live_message(item)
        elif isinstance(item, LiveFailed):
            self._on_live_failed(item)
        elif isinstance(item, LiveCalibrationState):
            self._on_live_calibration_state(item)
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
            self.rotation.on_tick(now)
            self.tee.on_tick(now)
            self.calibration.poll()
            self.board.poll()
            self.light.poll()
            self.board.wait_step()
            self._preview_mode_after_record()
            self.controls.on_tick()
            self._check_stale(now)
            self._release_held()
            self.offset.poll()
        except Exception as exc:
            log.exception("core: error in the timer tick")
            self.error("core", f"error in the timer tick: {type(exc).__name__}: {exc}")

    # ================================================================== outputs

    def add_listener(self, listener: Listener) -> None:
        self._listeners.append(listener)

    def emit(self, event: out.CoreEvent) -> None:
        self._ogs_observe(event)
        if self.events is not None:
            self.events.put(event)
        for listener in self._listeners:
            try:
                listener(event)
            except Exception:
                log.exception("core: a listener failed")
        if isinstance(event, out.LabelsChanged):
            self._ogs_tell_last_record()

    def _ogs_observe(self, event: out.CoreEvent) -> None:
        """What the OpenGolfSim output needs of each event (issue #425): the device status, and
        the labels of now for ``SendOpenGolfSimAgain``. An error here does not stop the event."""
        try:
            if isinstance(event, out.LabelsChanged):
                self._ogs_keep_labels(event.number, event.labels)
                if self.opengolfsim is not None:
                    self.opengolfsim.set_labels(event.number, event.labels)
            decision = self._ogs_device.update(event)
            if decision is not None and self.opengolfsim is not None:
                self.opengolfsim.set_device_status(decision)
        except Exception:
            log.exception("core: the OpenGolfSim output did not take an event")

    @property
    def _played(self) -> bool:
        """The session is a played session: it has the synthetic mark (format section 6.1)."""
        return self.session.info.synthetic is not None

    def _make_opengolfsim(self, config: OpenGolfSimConfig) -> OpenGolfSimBridge:
        # The output starts in the constructor: it gets the device status of now and the played
        # state there, thus its first message and its first snapshot are correct.
        self._ogs_device.set_output(config.enabled, config.persistent)
        return OpenGolfSimBridge(
            config,
            analyzer=self._shot_analyzer,
            on_status=lambda snap: self.put(_OgsStatus(snap)),
            on_message=lambda level, text: self.put(_OgsMessage(level, text)),
            on_send=lambda event: self.put(_OgsSend(event)),
            device=self._ogs_device.decision,
            played=self._played,
        )

    def _set_opengolfsim(self, config: OpenGolfSimConfig) -> None:
        """``SetOpenGolfSim``: no wait on the network."""
        bridge = self.opengolfsim
        if bridge is None:
            self.opengolfsim = self._make_opengolfsim(config)
            self._emit_ogs_snapshot(self.opengolfsim.snapshot())
            return
        self._ogs_device.set_output(config.enabled, config.persistent)
        decision = self._ogs_device.decision
        # Before ``configure`` when there is a status: a new output then starts with it. After it
        # when there is none (off, per-shot mode): the old output gets no other message.
        if decision.status is not None:
            bridge.set_device_status(decision)
        bridge.configure(config)
        if decision.status is None:
            bridge.set_device_status(decision)

    def _on_ogs_status(self, item: _OgsStatus) -> None:
        """A status of the bridge. The worker and the core thread put their snapshots into the
        inbox without an order: for one that is older than the last status, the user interface
        gets the state of now."""
        snap, bridge = item.snapshot, self.opengolfsim
        if bridge is not None and snap.sequence < self._ogs_sequence:
            snap = bridge.snapshot()
        self._emit_ogs_snapshot(snap)

    def _on_ogs_message(self, item: _OgsMessage) -> None:
        self.message(item.level, "opengolfsim", item.text)

    def _on_ogs_send(self, item: _OgsSend) -> None:
        """One finished send attempt: the event ``opengolfsim_send`` (format section 6.2)."""
        self._jsonl("opengolfsim_send", item.event.fields())

    def _ogs_last_record(self) -> tuple[int | None, str]:
        """``OpenGolfSimStatus.last_record`` and ``last_record_refusal``."""
        number = max((*self._ogs_pending, *self._ogs_records), default=0)
        if not number and not self._ogs_lost:
            return None, ""
        # Never an older record under the name "the last shot".
        if self._ogs_lost > number:
            return self._ogs_lost, OGS_LOST_TEXT
        if number in self._ogs_pending:
            return number, OGS_OPEN_TEXT
        bridge = self.opengolfsim
        manual = bridge is not None and bridge.config.send_manual
        return number, is_eligible_record(self._ogs_records[number][0], allow_manual=manual)[1]

    def _ogs_tell_last_record(self) -> None:
        """A status when the last shot record or its refusal changed. The bridge does not know
        the records without an attempt, thus it gives no status for them. The status goes
        through the inbox: after those of the bridge that wait there."""
        bridge = self.opengolfsim
        try:
            # Without an output, its first status (``SetOpenGolfSim``) tells it.
            last = self._ogs_last_record()
            if bridge is not None and last != self._ogs_last_told:
                self._ogs_last_told = last
                self.put(_OgsStatus(bridge.snapshot()))
        except Exception:
            log.exception("core: no status of the OpenGolfSim output")

    def _emit_ogs_snapshot(self, snap: OpenGolfSimSnapshot) -> None:
        self._ogs_last_told = self._ogs_last_record()
        self._ogs_sequence = snap.sequence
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
                snap.link,
                snap.sends,
                snap.device_status,
                snap.device_reason,
                snap.played_held,
                *self._ogs_last_told,
                last_result_record=snap.last_result_record,
            )
        )

    def write_task(self, name: str, fn: Callable[[], object]) -> bool:
        """A file write in the storage writer thread, in order with the records. False if the
        writer refused it (closed): then no ``WriteResult`` comes."""
        return self._write_task(name, fn)

    def _write_task(self, name: str, fn: Callable[[], object]) -> bool:
        """A file write in the storage writer thread, in order with the records."""
        try:
            self._writer.submit_task(fn, name=name)
            return True
        except Exception as exc:  # the writer is closed: only a message
            log.error("core: %s not written: %s", name, exc)
            self.emit(out.Message(self.clock.now_ns(), "error", "storage", f"{name}: {exc}"))
            return False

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

    def mic_distance_m(self) -> float | None:
        """The distance from the ball to the microphone of the session calibration that applies to
        the next record, or None (issue #498)."""
        # The camera calibration of a record is that of its session calibration
        # (``RealCalibrationProvider.selection``), thus it is not compared here.
        return session_mic_distance_m(None, self.calibration.session_calibration)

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
            self.error("storage", f"no record number for a new {kind} record: {error_cause(exc)}")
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
        self.offset.on_shot(record, analysis=self.analysis is not None)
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
        self.reference.record_added(record.number)
        checks = record.checks if isinstance(record, ShotRecord) else None
        self.arm.on_record(record.kind, checks)

    def _deliver(self, record: Record) -> None:
        """Give a completed record to the record consumers: the writer first (design 16).

        The labels are those of the label book: the user can change them while the record is
        open (design 8.2).
        """
        record.labels = self.labels.add(record.number, record.kind, record.labels)
        self.calibration.mark_record(record)  # calibration_id in the record (issue #76)
        problem: str | None = None
        try:
            self._writer.submit(record)
        except Exception as exc:
            problem = str(exc)
            self.labels.written(record.number, False)
            self.error("storage", f"record {record.number} not given to the writer: {exc}")
        self.reference.record_given(record.number, problem)  # its reference data follows it
        for consumer in self._consumers:
            try:
                consumer(record)
            except Exception as exc:
                log.exception("core: a record consumer failed")
                self.warn("core", f"a record consumer failed with record {record.number}: {exc}")
        if self.analysis is not None and isinstance(record, ShotRecord):
            self._live_open.add(record.number)
        if isinstance(record, ShotRecord):
            # A copy without the images, the radar data and the link lines: the output reads
            # only the checks, the labels and the trigger (review R5 of pull request #203). Also
            # while there is no output: ``SendOpenGolfSimAgain`` can come later (issue #425).
            self._ogs_pending[record.number] = dataclasses.replace(
                record, cameras={}, link_lines=[], radar=RadarInfo("none")
            )
            # The records that wait for their analysis also wait here (issue #90).
            while len(self._ogs_pending) > OGS_PENDING_LIMIT:
                oldest = next(iter(self._ogs_pending))
                self._ogs_pending.pop(oldest, None)
        if self.opengolfsim is not None:
            try:
                self.opengolfsim(record)
            except Exception as exc:
                log.exception("core: OpenGolfSim output failed")
                self.warn(
                    "opengolfsim", f"OpenGolfSim output failed with record {record.number}: {exc}"
                )
        self._ogs_tell_last_record()

    # ================================================================== link

    # ------------------------------------------------------------------ tee watcher host

    def tee_may_open(self) -> str:
        """For the arm manager (any thread): why ``ball present`` must not go now."""
        if self.calibration.session_cal_active:
            return "Session calibration is active: remove the fixture."
        if self.board.holds_gate:
            return "The camera calibration is active: a person is in front of the unit."
        if self.light.requested:
            return GATE_HELD
        return self.tee.may_open()

    def calibration_frames_reason(self, at_send: bool) -> str:
        """For the arm manager (any thread): why no calibration frames can go now."""
        if self.record_in_progress():
            return "A shot record is in progress."
        if at_send and not self.calibration.frames_wanted:
            return "No session calibration waits for calibration frames."
        return self.tee.calibration_frames_reason(at_send)

    @property
    def light_requested(self) -> bool:
        """For the arm manager (any thread), as the seven below: the setup light (issue #557)."""
        return self.light.requested

    @property
    def light_reason(self) -> str:
        return self.light.arm_reason()

    @property
    def light_reason_bench(self) -> str:
        return self.light.arm_reason(bench=True)

    def light_reason_step(self, step: str) -> str:
        return self.light.arm_reason(step=step)

    @property
    def arm_step(self) -> out.LightUser | None:
        return self.light.step

    @property
    def step_arm(self) -> bool:
        return self.light.step_arm

    @property
    def light_arm(self) -> bool:
        return self.tee.light_arm

    @property
    def preview_light(self) -> bool:
        return self.light.has("preview")

    def tee_arm_refusal(self, prep: object) -> str:
        """For the arm manager (the arm job thread): why an arm from IDLE must not go."""
        return self.tee.arm_refusal(prep)

    def on_lit_watch_images(self, lit_images: tuple[tuple[CameraId, int, Any], ...]) -> None:
        self.light.on_images(lit_images)
        if not self.tee.light_arm:  # no movement check while a person works at the unit
            self.calibration.on_lit_watch_images(lit_images)
        self.board.on_lit_watch_images(lit_images)

    def on_watch_levels(self, levels: tuple[tuple[CameraId, int, float, bool], ...]) -> None:
        """The light of the watch flashes in each camera (``FeedResult.levels``, issue #680)."""
        self.calibration.on_watch_levels(levels)

    def tee_arm_prep(self) -> ArmPrep | None:
        """The settings before an arm from IDLE: those of the tee watcher, then the learned
        distance that waits (issue #546)."""
        tee = self.tee.arm_prep_fn()
        offset = None if tee is None else self.offset.before_arm()
        if tee is None or offset is None:
            return tee
        lock = self.tee.firmware_lock

        def prep(link: SafeLink) -> object:
            result = tee(link)
            with lock:
                offset(link)
            return result

        return prep

    def tee_arm_prepared(self, prep: object) -> None:
        self.tee.on_arm_prep(prep)
        self.offset.on_arm_prepared()

    def tee_forget_gate(self) -> None:
        self.tee.forget_gate()

    def tee_user_arm(self) -> None:
        self.tee.on_user_arm()

    def submit_link_job(self, tag: str, fn: Callable[[SafeLink], object]) -> None:
        """A job with the SafeLink of the core in the link job thread (no arm command)."""
        link = self._link
        if link is None:
            self.put(JobDone(tag, None, LinkError("no link")))
            return
        self._link_jobs.submit(tag, lambda: fn(link))

    def end_link(self) -> SafeLink | None:
        """The link for the ``set`` lines of the session end (core thread). A ``stop`` goes after
        them, thus they must not wait for the settings lock: a job can hold it for seconds (issue
        #614). They do not need it: the lock keeps each ``set`` away from an arm, and after
        ``ArmManager.shutdown`` no arm command can go (the ``ArmLink`` waited for the one on its way
        and refuses each later one). Before that: the usual link, with the lock."""
        link = self._link
        return link.without_lock() if link is not None and self.arm.ended else link

    def controller_values(self, values: dict[str, Any]) -> None:
        """New values of controller settings that the core set (the tee watcher)."""
        if self.controller_settings is not None:
            self.controller_settings.update(values)

    def jsonl_settings(self, name: str, old: object, new: object) -> None:
        self._jsonl("settings", "controller", name, old, new)

    def jsonl_trigger_blocked(self, event: out.TriggerBlocked) -> None:
        fields = {
            "since_utc": self.utc_text(event.since_ns),
            "until_utc": self.utc_text(event.t_ns),
            "count": event.count,
            "source": event.source,
            "reason": event.reason,
            "reasons": list(event.reasons),
            "arm_state": event.arm_state,
        }
        self._jsonl("trigger_blocked", fields)

    def jsonl_watch_frames_dropped(self, count: dict[str, int], times_ns: tuple[int, int]) -> None:
        self._jsonl("watch_frames_dropped", count, *map(self.utc_text, times_ns))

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
            self.tee.on_trig_dropped(len(dropped))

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
        elif isinstance(rec, Cal | CalFrame):
            self.calibration.on_link_line(item.t_ns, item.line, rec)
            self.board.on_cal(rec)
            self.calibration.on_cal(rec)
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
        best = best_relation(self._relations.get(relation.boot), relation, self.now_ns())
        self._relations[relation.boot] = best
        if best is relation and relation.boot == self.boot_id:
            self._stale_warned = False
        self.assembly.try_complete()

    def _on_ready(self, item: LinkReady) -> None:
        hello = item.hello
        first = self.hello is None
        self.hello = hello
        if self.boot == 0:
            self.boot = 1
        elif first and self._earlier is not None and self._earlier.boot_id != hello.boot:
            self.boot += 1  # a restart of the controller while no app had the session open
        self.boot_id = hello.boot
        self.link_ready = True
        # A request that came when the handshake was complete: the client did not close the port.
        self._reconnect_asked = False
        self._end_silent()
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
                failed=hello.failed or (),
            )
        )
        session = self.session
        if first and session.info.controller is None:  # a continued session has it already
            raw = dict(hello.raw)
            self._write_task("session.json controller", lambda: session.set_controller(raw))
        if self.session_settings is None:
            self._link_job("get_initial", "get")
        self._retry_restore()
        self.arm.on_link()
        self.tee.on_link()
        self.calibration.on_controller()
        self._show_health(hello)

    def _show_health(self, hello: Hello) -> None:
        """Design section 12: a start failure or a bad reset reason of the controller (protocol
        7), one time for each start-up. It does not change the arm rules. The error comes last:
        the large message line of the window shows the newest message."""
        if hello.boot in self._health_shown:
            return
        self._health_shown.add(hello.boot)
        reset = reset_text(hello.reset)
        if reset is not None:
            self.warn("controller", reset)
        failed = failed_text(hello.failed)
        if failed is not None:
            self.error("controller", failed)

    def _on_disconnect(self, item: LinkDisconnected) -> None:
        self.link_ready = False
        asked, self._reconnect_asked = self._reconnect_asked, False
        refused, self._refused_text = self._refused_text, ""
        silent = item.no_answer
        self._jsonl("disconnect", max(self.boot, 1), item.reason, item.false_reads)
        level, text = logging.INFO, ""  # the log line: also the cause (issue #545)
        if self.link_released:
            # The app closed the port itself for the firmware update: no reconnect text.
            self.emit(
                out.LinkStatus(
                    item.t_ns, False, False, RELEASED_TEXT, None, self.link_port, released=True
                )
            )
        elif refused and not silent:
            # The app does not try again by itself, thus not DISCONNECT_TEXT. The status keeps
            # the reason (the firmware tab shows it); the error message is shown already.
            self.emit(out.LinkStatus(item.t_ns, False, False, refused, None, self.link_port))
        elif silent or (self.link_silent and asked):
            # The controller does not answer: one status, not one for each new try. The close
            # that the user asked for does not change it.
            if not self.link_silent:
                self.link_silent = True
                status = f"{NO_ANSWER_TEXT} ({item.reason})"
                self.emit(
                    out.LinkStatus(
                        item.t_ns, False, False, status, None, self.link_port, no_answer=True
                    )
                )
            self._warn_silent(NO_ANSWER_TEXT)
        elif asked:
            # The user asked for the close: no warning. The next LinkConnected follows at once.
            self.emit(
                out.LinkStatus(
                    item.t_ns, False, False, RECONNECT_TEXT, None, self.link_port, asked=True
                )
            )
        else:
            self.link_silent = False  # the port itself is gone
            status = f"{DISCONNECT_TEXT} ({item.reason})"
            self.emit(out.LinkStatus(item.t_ns, False, False, status, None, self.link_port))
            self.message("warning", "link", DISCONNECT_TEXT)
            level, text = logging.WARNING, f"{DISCONNECT_TEXT} "
        log.log(level, "link: %s%s", text, _loss_text(item))
        self.dumps.finish(f"the link was lost: {item.reason}")
        self.arm.on_link()
        self.tee.on_link()
        self.calibration.on_controller()

    def _warn_silent(self, text: str) -> None:
        """A warning of the time without an answer: each text one time until ``LinkReady``."""
        if text in self._silent_shown:
            log.info("link: again: %s", text)
            return
        self._silent_shown.add(text)
        self.warn("link", text)

    def _end_silent(self) -> None:
        """The controller answered, or the port is released: the next silence warns again."""
        self.link_silent = False
        self._silent_shown.clear()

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
            self.info("link", "The firmware update ended. The app takes the controller port back.")
            answer(False, True, TAKE_BACK_TEXT)
            # The status leaves RELEASED now, also if the controller does not come back.
            self.emit(out.LinkStatus(now, False, False, TAKE_BACK_TEXT, None, port))
            self.arm.publish()
            # The same path as the menu "Connect ... again" (also after a refused version).
            # Before resume_port(): the request must not close the connection that it opens.
            self._reconnect("controller")
            if self._resume_link is not None:
                self._resume_link()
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
        elif self._record_or_dump_open():
            reason = RELEASE_RECORD_TEXT
        if reason:
            self.warn("link", f"Port not released: {reason}")
            answer(False, False, reason)
            return
        self.link_released = True
        self._end_silent()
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
        self.light.end("the controller restarted.")
        self._restore_retry = False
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
            self._submit_restore(attempt=1)
        else:
            self._link_job("get_initial", "get")
        self.calibration.on_controller()
        # 6. Tell the user.
        self.emit(out.ControllerRestarted(item.t_ns, self.boot, item.new_boot, RESTART_TEXT))
        self.warn("controller", RESTART_TEXT)
        self._show_health(item.hello)
        if self.link_ready:  # the status keeps the record of this start-up (the firmware tab)
            self.emit(
                out.LinkStatus(
                    item.t_ns,
                    True,
                    True,
                    f"Controller ready: firmware {item.hello.fw}.",
                    dict(item.hello.raw),
                    self.link_port,
                    failed=item.hello.failed or (),
                )
            )

    # ================================================================== jobs

    def _on_job(self, done: JobDone) -> None:
        tag = done.tag
        if tag in GATE_TAGS:
            self.arm.on_job(done)
            self.tee.on_gate_job(done)
        elif tag in ARM_TAGS:
            self.arm.on_job(done)
            if tag == TAG_CAL_FRAMES:
                self.calibration.on_command_done(done)
            self.tee.sync_arm()  # a stop ack ends the arm also without a state record
        elif tag in TEE_TAGS:
            self.tee.on_job(done)
        elif tag == TAG_SETTINGS:
            self.tee.on_settings_job(done)
        elif tag in CAL_TAGS:
            self.calibration.on_job(done)
        elif tag in BOARD_TAGS:
            self.board.on_job(done)
        elif tag == "settings_read":
            self._on_settings_read(done)
        elif tag == "settings_change":
            self._on_setting_changed(done)
        elif tag == "settings_apply":
            self._on_settings_applied(done)
        elif tag == TAG_OFFSET:
            self._on_offset_applied(done)
        elif tag == "dump":
            self.dumps.on_request_done(done.result, done.error)
        elif tag == "get_initial":
            self._on_get(done)
        elif tag == "restore":
            self._on_restore(done)
        elif tag in ("trig", "stop"):
            if tag == "trig":
                self.tee.on_trig_done(done)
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
        self.tee.detectors_known(True)
        self.first_settings(settings)
        self.controls.check_exposures()

    def first_settings(self, settings: dict[str, Any]) -> None:
        """The first controller settings of the session: ``session_settings``, the values that the
        app restores after a restart and at the session end. Later calls change nothing.

        The first ``get`` can get no answer. Then they come from the next answer: the settings of
        the tee watcher (with the values from before its ``set`` commands), or a read of the
        user."""
        if self.session_settings is not None:
            return
        self.session_settings = dict(settings)
        if self.tee.sync_sent:  # the value is from the app: the value from before is not known
            self.session_settings.pop(CAMERA_SYNC, None)
        if self.controller_settings is None:
            self.controller_settings = dict(settings)
        self.offset.first_settings(settings)
        self._compare_earlier_settings(settings)
        self._trigger_camera_sync(settings)

    def _trigger_camera_sync(self, settings: dict[str, Any]) -> None:
        """Cameras in trigger mode need ``camera_sync`` ``strobe`` (hardware-interface.md section
        5.2). A session with cameras in stream mode that did not end normally leaves ``delay``: the
        flashes would then ignore the shutter signals. The app sets ``strobe`` one time, at the
        session start. After that, the value of the user or of a profile applies. Without
        cameras, ``delay`` is correct (a test of the strobe), and the app does not change it."""
        link = self._link
        if (
            link is None
            or self.stream_session
            or settings.get(CAMERA_SYNC) != STREAM_CAMERA_SYNC
            or all(self.frames.mode(c) is None for c in self.session_camera_modes)
        ):
            return
        self.warn("controller", SYNC_LEFT_TEXT)
        self._link_jobs.submit(
            "settings_change",
            lambda: change_setting(link, CAMERA_SYNC, TRIGGER_CAMERA_SYNC),
            name=CAMERA_SYNC,
            old=STREAM_CAMERA_SYNC,
            value=TRIGGER_CAMERA_SYNC,
        )

    def _compare_earlier_settings(self, settings: dict[str, Any]) -> None:
        """A continued session: a warning when the controller has other settings than in the
        earlier part of the session (for example after a power failure). The app does not send
        the earlier values. The settings of the tee watcher are its own: not compared. The same for
        ``camera_sync`` when the app sets it (``app_settings``)."""
        earlier = None if self._earlier is None else self._earlier.controller_settings
        changed = [
            f"{name} {old} -> {settings[name]}"
            for name, old in (earlier or {}).items()
            if name in settings
            and name not in TEE_SETTINGS
            and name not in self.app_settings
            and settings[name] != old
        ]
        if changed:
            self.warn(
                "controller",
                "The controller settings are not those of the earlier part of this session: "
                f"{', '.join(changed)}. The app did not change them. Look at them on "
                "the page Settings.",
            )

    def _restore_values(self) -> dict[str, Any]:
        """The session values that a restore sends now (core thread and link job thread).

        The tee watcher settings are not restored: the tee watcher sends them in IDLE and
        before each arm, in the order of the rate rule (contract section 3). The same job sends
        ``camera_sync`` for cameras in stream mode (``app_settings``)."""
        wanted = dict(self.session_settings or {})
        own = {*TEE_SETTINGS, *self.app_settings}
        return {k: v for k, v in wanted.items() if k not in own}

    @property
    def stream_session(self) -> bool:
        """A camera of the session is in stream mode. The mode of the session counts, not that of
        the setup preview."""
        return "stream" in self.session_camera_modes.values()

    @property
    def app_sync(self) -> str | None:
        """``camera_sync`` of the session with a camera in stream mode (issue #527), else None: the
        app does not change it. Also None with firmware that is too old (``stream_problem``)."""
        return STREAM_CAMERA_SYNC if self.stream_session and not self.stream_problem else None

    @property
    def stream_problem(self) -> str:
        """Why the strobe cannot be used with the cameras in stream mode (empty: it can). The app
        sends ``camera_sync`` only to protocol version 3 or later (``tee_fw``)."""
        old = self.hello is not None and (self.hello.proto or 0) < 3
        return STREAM_OLD_FIRMWARE if old and self.stream_session else ""

    @property
    def app_settings(self) -> dict[str, out.AppSetting]:
        """The controller settings that the app sets for the session, with the reason for the
        user. ``session_settings`` keeps the value from before, for the session end."""
        value = self.app_sync
        return {} if value is None else {CAMERA_SYNC: out.AppSetting(value, STREAM_SYNC_TEXT)}

    def _submit_restore(self, attempt: int) -> None:
        link = self._link
        if link is not None:
            # The values of the time when the job runs: a change can be in the queue before it.
            self._link_jobs.submit(
                "restore", lambda: restore_settings(link, self._restore_values()), attempt=attempt
            )

    def _retry_restore(self) -> None:
        """Design 7.2 step 4, second try: at the next clock measurement or handshake."""
        if self._restore_retry:
            self._restore_retry = False
            self._submit_restore(attempt=2)

    def _on_restore(self, done: JobDone) -> None:
        if done.error is not None:
            if isinstance(done.error, SessionEnds):  # no new try
                self.warn("controller", f"the session settings were not sent again: {done.error}")
                return
            if done.data.get("attempt") == 1:
                self._restore_retry = True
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
        self.tee.detectors_known(True)
        for name, old, new, ok, text in result.changes:
            if ok:
                self._jsonl("settings", "controller", name, old, new)
                self.info("controller", f"setting {name}: {old} -> {new} (session value)")
            else:
                self.error("controller", f"setting {name} not set again to {new}: {text}")
        self._emit_settings(result.after, result.ranges, "")
        self.controls.check_exposures()
        if result.wanted != self._restore_values():
            # The job of a change ended just before this job, and the core got its result
            # after this job read the session values: send the new values.
            self._submit_restore(attempt=int(done.data.get("attempt", 1)))

    # ================================================================== cameras and frames

    def _on_expired(self, frame: Frame) -> None:
        """A trigger-mode frame that nobody took: an orphan frame (design 7, format 6.4).

        The core takes each frame that it uses from the ring, so such a frame never expires.
        A watch frame of the tee watcher is never an orphan frame: it is dropped, also when the
        start record of the watch frames was lost (issue #585).
        """
        if self.tee.drop_frame(frame):
            return
        self._submit_orphan(frame)

    def _submit_orphan(self, frame: Frame) -> None:
        from flopshot.storage.model import OrphanFrame

        try:
            self._writer.submit(
                OrphanFrame(
                    frame.camera,
                    self.clock.utc_text(arrival_ns(frame)),
                    frame.encoding,
                    frame.payload,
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
            self.rotation.on_connected(camera, ev.detail)
            self.tee.on_camera_connected(camera)
            self._camera_known(camera, ev.detail)
            self.controls.on_connected(camera, ev.detail.get("settings"))
        elif ev.kind in ("disconnected", "stopped"):
            self.camera_connected[camera] = False
            self.controls.on_disconnected(camera)
            if ev.kind == "stopped":
                self.rotation.on_stopped(camera)
        elif ev.kind == "rotation":
            self.rotation.on_event(camera, ev.detail)
        elif ev.kind == "controls":
            self.controls.on_applied(camera, ev.detail)
        elif ev.kind == "error" and ev.detail.get("what") == "controls":
            self.controls.on_failed(camera, ev.detail, ev.text)
        self.emit(
            out.CameraStatus(
                ev.t_ns, camera, self.camera_connected[camera], self.camera_modes[camera], ev.text
            )
        )
        if ev.kind in ("disconnected", "open_failed", "error"):
            self.error(f"camera_{camera}", ev.text)

    def _camera_known(self, camera: CameraId, detail: dict[str, Any]) -> None:
        """session.json ``cameras``: the identity and the settings at the first connect. The
        check of the camera calibration uses the device of each connect (issue #422)."""
        raw = detail.get("device")
        device = (
            CameraDevice(raw.get("name"), raw.get("path"), raw.get("serial"))
            if isinstance(raw, dict)
            else None
        )
        changed = self.calibration.keep_device(camera, device)
        if camera in self._camera_devices:
            if changed:  # another device than at the connect before
                self.calibration.on_camera_settings()
            return
        self._camera_devices[camera] = device
        self._compare_camera(camera, device)
        self.controls.first_settings(camera, detail.get("settings"))
        self._write_session_cameras()
        self._check_rotations()

    def _compare_camera(self, camera: CameraId, device: CameraDevice | None) -> None:
        """A continued session: a warning when the camera is not the camera of the earlier
        part. Its session calibration is then not valid."""
        old = self._stored_cameras.get(camera)
        if self._earlier is None or old is None or device is None:
            return
        before, now = ((d.serial or d.path or d.name) for d in (old, device))
        if before and now and before != now:
            self.warn(
                "cameras",
                f"Camera {camera.upper()} is not the camera of the earlier part of this session "
                f"({now}, before: {before}), or it is on another USB port. If the camera is "
                "another one, do the camera calibration and the session calibration again.",
            )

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

    @property
    def _camera_settings(self) -> dict[CameraId, dict[str, Any] | None]:
        """The last known settings of each camera (the manager of the controls keeps them)."""
        return self.controls.settings

    def jsonl_camera_setting(self, camera: CameraId, name: str, old: object, new: object) -> None:
        self._jsonl("settings", f"camera_{camera}", name, old, new)

    def jsonl_camera_rotation(self, camera: CameraId, old: object, new: int) -> None:
        """The ``settings`` event of a rotation change, with the first record that can have it
        (format 6.2)."""
        events, utc = self.session.events, self.utc_text()
        number = self.session.last_record_number + 1
        self._write_task(
            "events.jsonl settings",
            lambda: events.settings(
                f"camera_{camera}", "rotation", old, new, utc=utc, from_record=number
            ),
        )

    def write_camera_settings(self) -> None:
        self._write_session_cameras()

    def _write_session_cameras(self) -> None:
        devices = {**self._stored_cameras, **self._camera_devices}
        all_settings = {**self._stored_camera_settings, **self._camera_settings}
        session = self.session
        self._write_task("session.json cameras", lambda: session.set_cameras(devices, all_settings))
        self.calibration.on_camera_settings()  # the rotation check of the camera calibration

    # ================================================================== storage results

    def _on_written(self, result: WriteResult) -> None:
        """A result of the storage writer. A record can give two results: ``RENAME_PENDING``
        (the data is safe in the ``.partial`` folder; the writer tries the rename again), then
        ``WRITTEN`` or ``FAILED``. The record counts as written only with ``WRITTEN``: until
        then it gets no live analysis and no output. The next records do not wait for it."""
        self._show_warnings(result)
        self._note_rename(result)
        if result.kind == "task" and self.reference.on_task(result):
            return
        if result.kind == "task" and task_number(result.name) is not None:
            self._on_analysis_written(result)
            return
        if result.kind == "task":
            if not result.ok:  # a message only: an events.jsonl line could fail again
                self.message("error", "storage", f"not written: {result.error}")
                if result.number is not None:  # labels.json of a record
                    self._labels_not_written(result.number, result.error or "")
            if (moved := movement_task_number(result.name)) is not None:
                self.calibration.on_movement_written(moved)
            elif result.name == LIVE_CHECK_TASK:
                self._check_live_calibration()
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
            self.reference.record_written(result.number, result.ok)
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
            self.offset.on_analysis(result.number or -1, None)
        if (
            self.analysis is not None
            and result.ok
            and result.kind == names.SHOT
            and result.number is not None
            and result.path is not None
        ):
            # The outputs get the record when its analysis.json is on the disk.
            self._live_record_written(result.number, result.path)
            self.check_disk()
            return
        if result.kind == names.SHOT and result.number is not None:
            self._to_output(result.number, result.path if result.ok else None)
        self.check_disk()

    # ------------------------------------------------------------------ live analysis

    def _live_record_written(self, number: int, record_dir: Path) -> None:
        """A shot record is finished on the disk (issue #90). It goes to the live analysis now,
        or it waits until its movement check is settled (issue #411, owner decision): the
        analysis reads ``movement.json`` from the record folder. A record also waits when an
        earlier record waits: the analysis gets the records in their sequence. A record without
        a movement check (no session calibration) does not wait."""
        if self._live_held or self.calibration.movement_pending(number):
            limit_ns = self.clock.now_ns() + round(LIVE_MOVEMENT_WAIT_S * 1e9)
            self._live_held[number] = _HeldRecord(record_dir, limit_ns)
            return
        self._live_submit(number, record_dir)

    def movement_settled(self, number: int) -> None:
        """For the calibration manager (core thread): ``movement.json`` of record ``number`` is
        on the disk, or no file comes."""
        if number in self._live_held:
            self._release_held()

    def _release_held(self) -> None:
        """Give the records that wait to the live analysis, in their sequence, up to the first
        one that must still wait for its movement check. The timer calls it for the limit."""
        while self._live_held:
            number, held = next(iter(self._live_held.items()))
            pending = self.calibration.movement_pending(number)
            if pending and self.clock.now_ns() < held.limit_ns:
                return
            del self._live_held[number]
            if pending:
                self.warn(
                    "analysis",
                    f"record {number}: the movement check of the unit did not end in "
                    f"{LIVE_MOVEMENT_WAIT_S:g} s. The live analysis of this shot does not know "
                    "if the unit moved.",
                )
            self._live_submit(number, held.record_dir)

    def _live_submit(self, number: int, record_dir: Path) -> None:
        """Give a finished shot record to the live analysis. If the analysis refuses it, the
        outputs get the record now (they tell that it has no result)."""
        assert self.analysis is not None
        self._give_camera_state()
        accepted, text = self.analysis.submit(number, record_dir)
        if text is not None:
            self.warn("analysis", text)
        if accepted:
            self._live_checks_at[number] = self._live_checks
            return
        self._live_open.discard(number)
        self.offset.on_analysis(number, None)
        # The user interface must know that no result comes for this record (issue #91).
        self.emit(
            out.AnalysisWritten(
                self.clock.now_ns(), number, False, None, None, {}, None, None, text or ""
            )
        )
        self._to_output(number, record_dir)

    def _on_analysis_written(self, result: WriteResult) -> None:
        """The writer task of a live result is done: the user interface, then the outputs."""
        number = task_number(result.name)
        assert number is not None
        value = result.value
        now = self.clock.now_ns()
        checks = self._live_checks_at.pop(number, self._live_checks)
        if result.ok and isinstance(value, LiveWrite):
            if value.calibration is not None:  # before AnalysisWritten: the state of its data
                self._emit_live_calibration(value.calibration, number)
                if checks < self._live_checks:
                    # The calibration changed after the analysis got this record: its state is
                    # possibly not the state of the next shot. Ask again.
                    self._check_live_calibration()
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
                    summary.flags,
                    summary.path_reason,
                )
            )
            self.message("info", "analysis", text)
            self._live_open.discard(number)
            self.offset.on_analysis(number, summary.launch_us, bounced=summary.bounced)
            self._to_output(number, value.record_dir)
        else:
            self._live_not_written(
                number, f"the live analysis result was not written: {result.error}"
            )

    def live_calibration_changed(self) -> None:
        """For the calibration manager (core thread): the camera calibration or the session
        calibration changed (issue #411). The live analysis tells the calibration of the next
        shot. It reads session.json: the check starts when the storage writer did the writes
        that are in its queue now."""
        if self.analysis is None:
            return
        self._give_camera_state()
        try:
            self._writer.submit_task(lambda: None, name=LIVE_CHECK_TASK)
        except Exception as exc:  # the writer is closed: the session ended
            log.info("core: no check of the live calibration: %s", exc)

    def _check_live_calibration(self) -> None:
        """Ask the analysis thread for the calibration of the next shot record. The answer is a
        ``LiveCalibrationState``."""
        # Some tests give an object without the method in the place of the live analysis.
        check = getattr(self.analysis, "check_calibration", None)
        if check is not None:
            self._live_checks += 1
            self._give_camera_state()
            check()

    def _give_camera_state(self) -> None:
        """Give the live analysis what the core knows about the cameras and the active camera
        calibration, and what the files do not tell."""
        give = getattr(self.analysis, "camera_state", None)
        if give is not None:  # as ``_check_live_calibration``
            give(self.calibration.live_camera_state())

    def _on_live_calibration_state(self, item: LiveCalibrationState) -> None:
        self._emit_live_calibration(item.calibration, None)

    def _emit_live_calibration(self, cal: LiveCalibration, number: int | None) -> None:
        """The event ``LiveCalibrationStatus``, when a field other than the time and the record
        number differs from the last one: 50 equal shots give one event."""
        event = out.LiveCalibrationStatus(
            self.clock.now_ns(),
            cal.mode,
            cal.reason_code,
            cal.text,
            number,
            cal.calibration_id,
            cal.session_calibration_id,
        )
        last = self._live_calibration
        if last is not None and event == dataclasses.replace(
            last, t_ns=event.t_ns, number=event.number
        ):
            return
        self._live_calibration = event
        self.emit(event)

    def _on_live_message(self, item: LiveMessage) -> None:
        self.message(item.level, "analysis", item.text)  # type: ignore[arg-type]

    def _on_live_failed(self, item: LiveFailed) -> None:
        self._live_not_written(item.number, f"no live analysis result: {item.text}")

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
        self._live_open.discard(number)
        self.offset.on_analysis(number, None)
        self._live_checks_at.pop(number, None)
        self._to_output(number, names.record_path(self.session.folder, number, names.SHOT))

    def _to_output(self, number: int, record_dir: Path | None) -> None:
        """Give a written shot record to the OpenGolfSim output (one time). ``record_dir``
        None: the record was not written, and the output does not get it."""
        rec = self._ogs_pending.pop(number, None)
        mode_before = number in self._ogs_mode_before
        self._ogs_mode_before.discard(number)
        if rec is None:
            return
        if record_dir is None:
            self._ogs_lost = max(self._ogs_lost, number)
            self._ogs_tell_last_record()
            return
        self._ogs_keep(rec, record_dir)
        if self.opengolfsim is None:
            return
        if mode_before:  # only "Send the last shot again" can send it (issue #140)
            self._ogs_tell_last_record()
            return
        # The record with its labels of now: a "false trigger" or "bad capture" that came after
        # the record was complete (the key, the tee watcher) stops the send.
        rec = self._ogs_records.get(number, (rec, record_dir))[0]
        try:
            self.opengolfsim.on_analysis_written(rec, record_dir)
        except Exception as exc:
            log.exception("core: OpenGolfSim analysis read failed")
            self.warn("opengolfsim", f"OpenGolfSim analysis read failed for record {number}: {exc}")
        self._ogs_tell_last_record()

    def _ogs_keep(self, record: ShotRecord, record_dir: Path) -> None:
        """Keep a finished shot record (its analysis ended) for ``SendOpenGolfSimAgain``."""
        self._ogs_records[record.number] = (record, record_dir)
        entry = self.labels.get(record.number)
        if entry is not None:  # the labels can change during the analysis
            self._ogs_keep_labels(record.number, entry.labels)
        while len(self._ogs_records) > OGS_AGAIN_LIMIT:
            del self._ogs_records[min(self._ogs_records)]

    def _ogs_keep_labels(self, number: int, labels: Labels) -> None:
        """A kept record has the labels of now: a later "false trigger" stops a second send."""
        kept = self._ogs_records.get(number)
        if kept is not None:
            self._ogs_records[number] = (dataclasses.replace(kept[0], labels=labels), kept[1])

    def _send_opengolfsim_again(self, c: cmd.SendOpenGolfSimAgain) -> None:
        """The user action "Send the last shot again" (docs/opengolfsim-output.md, section
        12.2). The bridge applies its rules and gives the messages; no wait on the network."""
        bridge = self.opengolfsim
        if bridge is None or not bridge.config.enabled:
            self.warn("opengolfsim", "Not sent again: the OpenGolfSim output is off.")
            return
        number = max(self._ogs_records, default=None) if c.record is None else c.record
        if number is None:
            self.warn(
                "opengolfsim", "Not sent again: there is no finished shot record in this session."
            )
            return
        kept = self._ogs_records.get(number)
        if kept is not None:
            bridge.send_again(*kept, confirmed=c.confirmed)
        elif number in self._ogs_pending:
            self.warn(
                "opengolfsim",
                f"Record {number} not sent again: {OGS_OPEN_TEXT}.",
            )
        else:
            self.warn(
                "opengolfsim",
                f"Record {number} not sent again: the app does not know this shot record (it "
                f"knows the last {OGS_AGAIN_LIMIT} shot records since the start of the session).",
            )

    def _note_rename(self, result: WriteResult) -> None:
        """Tell when the refused rename of a record folder is done (issue #433). The warning of
        the refused rename comes from the writer (``_show_warnings``)."""
        if result.kind == "task":  # a change of labels.json that waits for the same rename
            return
        key = (result.kind, result.number)
        if result.state is WriteState.RENAME_PENDING:
            self._waiting_renames.add(key)
        elif key in self._waiting_renames:
            self._waiting_renames.discard(key)
            if result.ok and result.path is not None:
                what = "calibration" if result.kind == names.CALIBRATION_KIND else "record"
                self.info(
                    "storage",
                    f"{what} {result.number}: the rename to {result.path.name} is done, "
                    f"{result.seconds:.1f} s after the start of the write",
                )

    def _show_warnings(self, result: WriteResult) -> None:
        """The problems of a record that was written all the same (each one once)."""
        for warning in result.warnings:
            key = (result.kind, result.number, warning)
            if key in self._shown_warnings:
                continue
            if len(self._shown_warnings) > 1000:
                self._shown_warnings.clear()
            self._shown_warnings.add(key)
            what = "calibration" if result.kind == names.CALIBRATION_KIND else "record"
            where = "" if result.number is None else f"{what} {result.number}: "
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
            self.tee.on_trig_sent()
            self._link_job("trig", "trig")
        elif isinstance(c, cmd.Stop | cmd.StopController):
            self.arm.stop(USER_STOP)
        elif isinstance(c, cmd.Ready):
            self.arm.ready()
        elif isinstance(c, cmd.UserActivity):
            self.arm.user_activity()  # extends only (protocol 5): it never arms
        elif isinstance(c, cmd.BenchArm):
            self.arm.bench(c.seconds, c.confirmed)
        elif isinstance(c, cmd.AcknowledgeFault):
            self.arm.acknowledge_fault()
        elif isinstance(c, cmd.SetArmTime):
            if self.arm.set_arm_time(c.seconds):
                self._write_arm_time()
        elif isinstance(c, cmd.SetOffsetLearning):
            self.offset.set_enabled(bool(c.enabled))
        elif isinstance(c, cmd.SetPreview):
            self._set_preview(bool(c.open))
        elif isinstance(c, cmd.SetWatchLight):
            self.light.request(c.user, bool(c.on))
        elif isinstance(c, cmd.ArmForCalibration):
            self.light.arm_for_step(c.step)
        elif isinstance(c, cmd.ApplySettings):
            self._apply_settings(dict(c.values))
        elif isinstance(c, cmd.ReadSettings | cmd.ChangeSetting) and self.link_released:
            self.warn("controller", RELEASED_SETTINGS_TEXT)
        elif isinstance(c, cmd.ReadSettings):
            self._link_job("settings_read", "get", request=c.request)
        elif isinstance(c, cmd.ChangeSetting):
            self._change_setting(c.name, c.value)
        elif isinstance(c, cmd.SetCameraControls):
            self.controls.request(c.camera, c.controls)
        elif isinstance(c, cmd.SetCameraRotation):
            self.rotation.request(c.camera, c.rotation)
        elif isinstance(c, cmd.Reconnect):
            self._reconnect(c.target)
        elif isinstance(c, cmd.ReleaseController):
            self._release_controller(bool(c.release))
        elif isinstance(c, cmd.SetTeeWatch):
            self.tee.set_tee_watch(c.enabled, c.config, c.zones_examined)
        elif isinstance(c, cmd.SetOpenGolfSim) and self._ogs_refused(c.config):
            self.warn("opengolfsim", OUTPUT_OFF_TEXT)
        elif isinstance(c, cmd.SendOpenGolfSimAgain) and self.reference.capture_mode:
            self.warn("opengolfsim", f"Not sent again. {OUTPUT_OFF_TEXT}")
        elif isinstance(c, cmd.SetOpenGolfSim):
            self._set_opengolfsim(c.config)
        elif isinstance(c, cmd.TestOpenGolfSim):
            if self.opengolfsim is None or not self.opengolfsim.config.enabled:
                self.warn("opengolfsim", "OpenGolfSim output is off.")
            else:
                self.opengolfsim.send_test_shot(c.shot)
        elif isinstance(c, cmd.SendOpenGolfSimAgain):
            self._send_opengolfsim_again(c)
        elif isinstance(c, cmd.SetSessionCalibrationState):
            self.calibration.set_state(c.active)
        elif isinstance(c, cmd.RunSessionCalibration):
            self.calibration.run_session_calibration(c)
        elif isinstance(c, cmd.ReloadCameraCalibration):
            self.calibration.reload_camera_calibration(c.calibration_id)
        elif isinstance(c, cmd.StartBoardCapture):
            self.board.start(c)
        elif isinstance(c, cmd.ArmAndStartBoardCapture):
            self.board.arm_and_start(c.start)
        elif isinstance(c, cmd.SetBoardPoseTime):
            self.board.set_pose_time(c)
        elif isinstance(c, cmd.EndBoardCapture):
            self.board.end(c)
        elif isinstance(c, cmd.SetFocusStep):
            self.board.set_focus(c)
        else:
            self._on_reference_command(c)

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
        # The counts have the records that the core knows (counts.py).
        if any(e.number == number for e in self.counts.entries):
            self.counts.labels(number, labels)
            self.emit(self.counts.event(now))

    # ------------------------------------------------------------------ issue #140 commands
    # Capture mode, OpenGolfSim mode and the reference data (design 10.3, core/referencing.py).

    def _on_reference_command(self, c: cmd.Command) -> None:
        if isinstance(c, cmd.SetMode):
            self._set_mode(c.mode)
        elif isinstance(c, cmd.SetReferenceSettings):
            self.reference.set_settings(c.settings)
        elif isinstance(c, cmd.EnterReference):
            self.reference.enter(c)
        elif isinstance(c, cmd.UndoReference):
            self.reference.undo(c)
        elif isinstance(c, cmd.EditRecordReference):
            self.reference.edit(c)

    def _set_mode(self, mode: str) -> None:
        if not self.reference.set_mode(mode):
            return
        # No shot of the mode before goes to the simulator by itself after the change. The
        # records stay known: the last shot record of the session is still correct (#425).
        self._ogs_mode_before.update(self._ogs_pending)
        if self.reference.capture_mode and self._ogs_off():
            self.info("opengolfsim", "The OpenGolfSim output is off in capture mode.")

    def _ogs_refused(self, config: OpenGolfSimConfig) -> bool:
        return config.enabled and self.reference.capture_mode

    def _ogs_off(self) -> bool:
        """Turn the OpenGolfSim output off (no wait on the network). True: it was on."""
        bridge = self.opengolfsim
        if bridge is None or not bridge.config.enabled:
            return False
        # As Disconnect: the device status tracker knows it, and the permission of a played
        # session goes (issue #425).
        self._set_opengolfsim(dataclasses.replace(bridge.config, enabled=False, send_played=False))
        return True

    def jsonl_mode(self, old: str, new: str) -> None:
        """The ``settings`` event of a change of the mode (format section 6.2)."""
        self._jsonl("settings", "app", "mode", old, new)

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
                "The pictures of the setup started. The cameras go to stream mode after the "
                "current record.",
            )
            return
        was_pending, self._preview_mode_pending = self._preview_mode_pending, False
        if open_ or not was_pending:
            self._set_camera_modes("stream" if open_ else None)
        self.info("preview", f"The pictures of the setup {'started' if open_ else 'ended'}.")

    def preview_modes(self) -> None:
        """The setup preview asked for the setup light, or its light ended (issue #557). With the
        light, the cameras have the mode of the session, as in each other arm: the settings of
        the watch flashes and the matching of the frames are for that mode."""
        if not self.preview_open:
            return
        if self.light.has("preview"):
            self._preview_mode_pending = False
            self._set_camera_modes(None)
        elif self._shot_needs_its_mode():
            self._preview_mode_pending = True
        else:
            self._set_camera_modes("stream")

    def _shot_needs_its_mode(self) -> bool:
        """A shot record is open, or a trigger-mode frame arrived a short time ago (its
        ``shot`` record can still come)."""
        if self.record_in_progress():
            return True
        last = self._last_trigger_frame_ns
        return last is not None and self.clock.now_ns() - last < PREVIEW_MODE_WAIT_NS

    @property
    def shot_in_work(self) -> bool:
        """The frames of a shot are possibly in work. Any thread."""
        return self._shot_needs_its_mode()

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
        if name == CAMERA_SYNC and self.stream_session:
            # Also ``delay``: it would replace the value from before, for the session end.
            why = self.stream_problem or STREAM_SYNC_TEXT
            self.message("error", "controller", f"setting {name} not changed. {why}")
            return
        old = (self.controller_settings or {}).get(name)
        link = self._link
        if link is None:
            self.message("error", "link", f"setting {name} not changed: no link")
            return
        if name in DETECTOR_SETTINGS:
            self.tee.detector_change(True)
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
        self.tee.detectors_known(True)
        self.first_settings(reply.ack.settings)
        self._emit_reply(reply, "", int(done.data.get("request", 0)))
        self.arm.publish()
        self.controls.check_exposures()

    def _on_setting_changed(self, done: JobDone) -> None:
        self._take_setting_change(done)
        if done.data.get("name") in DETECTOR_SETTINGS:
            get = done.result.get_reply if isinstance(done.result, SettingChange) else None
            self.tee.detectors_known(get is not None and get.ack.settings is not None)
            self.tee.detector_change(False)

    def _take_setting_change(self, done: JobDone) -> None:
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
            self.controls.check_exposures()
            return
        self._emit_reply(get, set_reply.text if set_reply is not None else "")
        self.arm.publish()  # auto_limit_s can change auto_end_ns
        self.controls.check_exposures()

    def not_idle_text(self) -> str:
        """Why the strobe is possibly armed (empty: it is not armed, and no arm command waits).
        The same conditions as for the tee watcher settings in IDLE (core/tee.py). Only reads:
        the job of ``ApplySettings`` also calls it, from its thread."""
        arm = self.arm
        if arm.armed or arm.arm_jobs_out:
            return APPLY_ARMED_TEXT
        if arm.start_unknown or arm.stop_pending:
            return APPLY_UNCONFIRMED_TEXT
        return ""

    def _apply_settings(self, values: dict[str, Any]) -> None:
        """``ApplySettings``: only while the strobe is not armed. One ``SettingsApplied``."""
        link = self._link
        reason = ""
        if self.link_released:
            reason = RELEASED_SETTINGS_TEXT
        elif link is None or not self.link_ready:
            reason = "The controller is not connected."
        elif text := self.not_idle_text():
            reason = text
        if reason or link is None:
            self._emit_applied(reason, _not_sent(values, reason))
            return

        boot = self.boot
        held: tuple[out.SettingOutcome, ...] = ()
        if self.app_sync not in (None, values.get(CAMERA_SYNC, self.app_sync)):
            held = _not_sent({CAMERA_SYNC: values[CAMERA_SYNC]}, STREAM_SYNC_TEXT)
            values = {n: v for n, v in values.items() if n != CAMERA_SYNC}

        def cancel() -> str:
            if self.ending:
                return "The session ends."
            return APPLY_RESTART_TEXT if self.boot != boot else self.not_idle_text()

        lock = self.tee.firmware_lock
        self._link_jobs.submit(
            "settings_apply",
            lambda: apply_settings(link, values, cancel, lock),
            values=values,
            boot=boot,
            held=held,
        )

    def _on_settings_applied(self, done: JobDone) -> None:
        held = done.data.get("held") or ()
        if done.error is not None or not isinstance(done.result, ApplyResult):
            reason = f"The settings were not changed: {done.error}"
            self._emit_applied(reason, held + _not_sent(done.data.get("values") or {}, reason))
            return
        result = self._take_applied(done.result, done.data.get("boot"))
        self._emit_applied(result.stopped, held + result.outcomes, result.known)
        if result.warning:  # after the answer: the window shows the last message in its large line
            self.settings_warning(result.warning)
        self.arm.publish()  # auto_limit_s can change auto_end_ns
        self.controls.check_exposures()

    def _take_applied(
        self, result: ApplyResult, boot: object, *, learned: bool = False
    ) -> ApplyResult:
        """The values of the controller after a job of ``apply_settings``. ``learned``: the app
        changed the value, not the user."""
        if boot != self.boot:
            # The link gives the restart before the answers that come after it. Thus the core
            # knows here each restart before the last answer, also one that ``cancel`` missed.
            result = _after_restart(result)
        else:
            self.controller_settings = result.after
            self.tee.detectors_known(result.known)
        for outcome in result.outcomes:
            old, new = result.before.get(outcome.name), result.after.get(outcome.name)
            if outcome.state == "set" and old != new and outcome.name not in self.app_settings:
                self._session_setting(outcome.name, new, old, learned=learned)
            elif outcome.state == "set" and outcome.name == OFFSET_SETTING and not learned:
                self.offset.user_value(new)  # the user wants the value that the app learned
        if result.get_reply is None:
            self.warn("controller", f"the settings were not read after 'set': {result.get_error}")
        else:
            self._emit_reply(result.get_reply, "")
        return result

    def submit_settings(self, tag: str, values: dict[str, Any], cancel: Callable[[], str]) -> bool:
        """For the learned distance: a job of ``apply_settings``. False: no link."""
        link = self._link
        if link is None:
            return False
        lock = self.tee.firmware_lock
        self._link_jobs.submit(
            tag, lambda: apply_settings(link, values, cancel, lock), boot=self.boot
        )
        return True

    def _on_offset_applied(self, done: JobDone) -> None:
        if done.error is not None or not isinstance(done.result, ApplyResult):
            self.offset.on_done(None, str(done.error))
            return
        result = self._take_applied(done.result, done.data.get("boot"), learned=True)
        self.offset.on_done(result.outcomes[0], result.stopped, result.warning)

    def settings_warning(self, warning: str) -> None:
        """The controller took the settings, but they are not good together."""
        self.warn("controller", f"The controller has the new settings. {warning}")

    def setting_learned(self, name: str, new: object, old: object) -> None:
        """The arm job sent a learned value, and the controller took it."""
        self.controller_values({name: new})
        self._session_setting(name, new, old, learned=True)
        self._link_job("settings_read", "get")  # the windows show it

    def _emit_applied(
        self, text: str, outcomes: tuple[out.SettingOutcome, ...], values_known: bool = True
    ) -> None:
        ok = not text and all(o.state == "set" for o in outcomes)
        self.emit(out.SettingsApplied(self.clock.now_ns(), ok, text, outcomes, values_known))

    def _session_setting(
        self, name: str, new: object, old: object, *, learned: bool = False
    ) -> None:
        """A controller setting of the session changed: design 7.2 step 4 restores it."""
        if name == OFFSET_SETTING and not learned:
            self.offset.user_value(new)
        if self.session_settings is None:
            self.session_settings = dict(self.controller_settings or {})
        self.session_settings[name] = new
        self._jsonl("settings", "controller", name, old, new)

    def _emit_reply(self, reply: Reply, text: str, request: int = 0) -> None:
        self._emit_settings(reply.ack.settings or {}, reply.ack.ranges, text, request)

    def _emit_settings(
        self, values: dict[str, Any], ranges: dict[str, Any] | None, text: str, request: int = 0
    ) -> None:
        now = self.clock.now_ns()
        self.emit(
            out.ControllerSettings(
                now, dict(values), setting_ranges(ranges), text, request, self.app_settings
            )
        )

    def _surely_not_armed(self) -> bool:
        """The app does not show an arm or a doubt, and no arm command and no ``stop`` is in the
        queue or on its way. Usually the controller confirmed that the strobe is not armed.
        After an arm without a ``state`` record of its end, the end of the arm time plus 2 s is
        sufficient (firmware rule R5; ``ArmManager.on_tick``)."""
        arm = self.arm
        return not (
            arm.armed
            or arm.unconfirmed
            or arm.stop_pending
            or arm.arm_jobs_out
            or arm._stops_out > 0  # also a stop whose result a state record gave already
        )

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
                if not self._surely_not_armed():
                    self.warn("link", RECONNECT_ARMED_TEXT)
                    return
                if self._record_or_dump_open():
                    self.warn("link", RECONNECT_RECORD_TEXT)
                    return
                self._reconnect_asked = True
                # Not ready from now until the next LinkReady: no arm command goes out while
                # the port closes. The link client also refuses each line from this call on.
                self.link_ready = False
                fn(force=True)
                self.arm.publish()
                self.info("link", RECONNECT_TEXT)
                return
            self._reconnect_asked = True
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
            self._close_live_analysis()
            self.ended = True
            self.rotation.end()
            self._refuse_late_annotations()

    def _close_live_analysis(self) -> None:
        """The end of the live analysis also after a step that failed: without it, its worker
        processes run until the app closes (issue #571). ``_finish_live_analysis`` usually
        closed it before: a second close changes nothing. It does not wait, and it never raises:
        the error of the step that failed goes on."""
        if self.analysis is None:
            return
        try:
            self.analysis.close(0.0)
        except Exception:
            log.exception("core: the live analysis did not close")

    def _refuse_late_annotations(self) -> None:
        """After the end (any thread): the changes of the image labels in the inbox fail at once
        (issue #339). The caller of such a command waits for its result. The other commands of
        ``_LATE_COMMANDS`` also get their answer.

        The core calls it after it sets ``ended``, and ``put`` calls it after it puts a command
        in the inbox and reads ``ended``. Thus one of the two finds each command.
        """
        for item in self._drain():
            if isinstance(item, cmd.EditRecordAnnotations):
                _refuse_after_end(item)
            elif isinstance(item, _REFERENCE_CHANGES):
                self.reference.refuse_after_end(item)
            elif isinstance(item, cmd.SetCameraRotation):
                self.rotation.refuse_after_end(item)

    def _end_capture(self) -> None:
        # Design 9: the end of a session sends stop. It never arms. stop is the last command:
        # the arm manager closes its ArmLink (it waits for an arm command on its way) and
        # drops its queue; the link jobs that still wait are dropped (before and after the
        # grace time).
        # The ArmLink does not wait for a 'ball present' on its way (its ack can take seconds):
        # then 'stop' goes at once, and again after it.
        self.light.end("the session ends.")
        gate_busy = self.arm.shutdown()
        self.calibration.poll()  # calibration frames that run: their session calibration ends
        self.board.poll()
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
        self.board.restore_at_end()
        self._end_camera_sync()
        self._drop_link_jobs()
        self.tee.on_session_end()
        self.light.poll()  # its last event: the strobe is off, if the controller confirmed it
        # The open shots and the dump: complete them now with the data that arrived.
        self.assembly.close_all(CLOSED_SESSION_END, force=True)
        if self.dumps.active:
            self.dumps.finish("the session ended before the end of the dump")
        # The cameras: the trigger-mode frames that nobody took are orphan frames.
        leftovers = self.frames.stop()
        self._end_drain(_EndStep.CAPTURE)
        for frame in leftovers:  # the frames that the core took are not in the rings
            if not self.tee.drop_frame(frame):
                self._submit_orphan(frame)
        self._link_jobs.close(5.0)
        self.arm.close_jobs(5.0)
        self.tee.close(5.0)
        # The disk job runner (the checks of the free disk space) and the job runner of the
        # calibration close last, also when a step fails (issue #293): a write result that the
        # live analysis handles at the end can submit a check of the free disk space. The two
        # closes wait at most 5 s together for the queued jobs; these jobs run during the two
        # steps. Their JobDone results come to the inbox; _end_dispatch drops them.
        try:
            if self.analysis is not None:
                self._finish_live_analysis(self.config.live_analysis_close_s)
            if self.opengolfsim is not None:
                self._finish_opengolfsim()
        finally:
            deadline = time.monotonic() + 5.0
            try:
                self._disk_jobs.close(5.0)
            finally:
                self._calibration_jobs.close(max(0.0, deadline - time.monotonic()))
        # The changes of the image labels that came during the last steps (issue #339).
        self._end_drain(_EndStep.LAST)
        self.reference.end()  # each change that still waits for its record is told
        # The caller closes the storage writer and then ends the Session, outside the core
        # thread (finish_session): the counts come from the finished records on the disk.

    def _end_camera_sync(self) -> None:
        """The app set ``camera_sync`` for the cameras in stream mode: the value from before goes
        back, for the next session (it can have cameras in trigger mode). ``stop`` stays the last
        command. If the value cannot go back, a warning tells it."""
        old = (self.session_settings or {}).get(CAMERA_SYNC)
        link = self.end_link()
        if link is None or self.app_sync is None or old == self.app_sync:
            return
        if old is None or not self.link_ready:
            if self.tee.sync_sent:
                why = (
                    "the controller is not connected"
                    if not self.link_ready
                    else "the app does not know the value from before"
                )
                self.warn("controller", f"{SYNC_STAYS_TEXT} Cause: {why}.")
            return
        command = f"set {CAMERA_SYNC} {old}"
        try:
            reply = link.request(command)
            problem = "" if reply.ok else reply.text
        except LinkError as exc:
            problem = str(exc)
        if problem:
            self.warn(
                "controller",
                f"'{command}' failed at the session end: {problem}. {SYNC_STAYS_TEXT}",
            )
        self.arm.session_stop_done(self._session_stop())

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
        self._end_drain(_EndStep.OUTPUT)
        try:
            # The shots of the last results go before the output closes (bounded).
            self.opengolfsim.flush(OGS_END_FLUSH_S)
        except Exception as exc:
            log.exception("core: OpenGolfSim flush failed")
            self.warn("opengolfsim", f"OpenGolfSim output failed at the session end: {exc}")
        self._end_drain(_EndStep.OUTPUT)
        try:
            self.opengolfsim.close()
        except Exception as exc:
            log.exception("core: OpenGolfSim close failed")
            self.warn("opengolfsim", f"OpenGolfSim output did not close: {exc}")
        self._end_drain(_EndStep.OUTPUT)

    def _end_drain(self, step: _EndStep) -> None:
        """The inputs that are in the inbox now (no wait)."""
        for item in self._drain():
            self._end_dispatch(item, step)

    def _end_dispatch(self, item: object, step: _EndStep) -> None:
        """An input at the session end. ``_END_INPUTS`` tells which inputs are handled in this
        step. The other inputs are dropped: the core ends."""
        rule = _END_INPUTS.get(type(item))
        if rule is None or step > rule.last_step or (rule.live_only and self.analysis is None):
            return
        rule.handle(self, item)

    def _on_end_camera(self, ev: CameraEvent) -> None:
        """The session end: a change of the rotation that the camera did before the end gets its
        answer, and it goes into the session files. The other camera events are dropped."""
        if ev.kind == "rotation":
            self.rotation.on_event(ev.camera, ev.detail)

    def _on_end_job(self, done: JobDone) -> None:
        """The session end: a shot record can still wait for its movement check (issue #411).
        The results of the other jobs are dropped."""
        if done.tag == TAG_CAL_SHOT_MOVE:
            self.calibration.on_job(done)

    def _finish_live_analysis(self, limit_s: float) -> None:
        """The session end with the live analysis on (review R1 and R2 of pull request #203).

        The writer is still open: it closes after the core. The core handles the results of
        the writer (the last records, also those of ``close_all``) and of the analysis tasks,
        until the writer is idle, no job waits and the inbox is empty, or until ``limit_s``.
        The storage writer gives each result before it decreases ``pending``: thus "idle" with
        an empty inbox means that no result can come. A shot record that waits for its movement
        check (issue #411) goes to the analysis here too, when the check is settled or at its
        time limit. The shot records without a result are named in one warning.
        """
        assert self.analysis is not None
        deadline = time.monotonic() + max(0.0, limit_s)
        has_pending = hasattr(self._writer, "pending")
        while True:
            self._release_held()  # the time limit: the timer does not run now
            try:
                item = self.inbox.get(timeout=0.02)
            except queue.Empty:
                idle = (
                    not self._live_held
                    and self.analysis.waiting == 0
                    and (not has_pending or self._writer.pending == 0)  # type: ignore[attr-defined]
                )
                if idle and self.inbox.empty():
                    break
                if time.monotonic() >= deadline:
                    break
                continue
            self._end_dispatch(item, _EndStep.CAPTURE)
            if time.monotonic() >= deadline:
                break
        self.analysis.close(0.0)
        self._live_held.clear()  # the warning names them: they are in _live_open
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
            self.tee.on_trig_dropped(dropped.count("trig"))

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


def _loss_text(item: LinkDisconnected) -> str:
    """The cause of the end of a connection for the log (issue #545)."""
    text = f"Cause: {item.reason}."
    if item.false_reads is not None:
        text += (
            f" False read errors: {item.false_reads.in_sequence} in sequence before it, "
            f"{item.false_reads.total} since the start of the app."
        )
    return text


def _continues(new: Labels, known: Labels) -> bool:
    """The history of ``new`` starts with the history of ``known`` (the browser read the
    labels that the core knows, or newer ones)."""
    return new.history[: len(known.history)] == known.history


@dataclass(frozen=True, slots=True)
class RestoreResult:
    before: dict[str, Any]
    after: dict[str, Any]
    changes: list[tuple[str, Any, Any, bool, str]]  # name, old, new, ok, text
    wanted: dict[str, Any]
    ranges: dict[str, Any] | None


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
    return RestoreResult(before, after, changes, wanted, reply.ack.ranges)


@dataclass(frozen=True, slots=True)
class SettingChange:
    """``set_reply`` None: no answer to ``set`` (``set_error``); the controller possibly
    took the value."""

    set_reply: Reply | None
    get_reply: Reply | None
    get_error: str | None = None
    set_error: str | None = None


def _read_again(link: SafeLink) -> Reply:
    """The ``get`` after a ``set``. Not after the session end began: ``stop`` is the last command,
    and nobody uses the answer."""
    if getattr(link, "ended", False):
        raise SessionEnds
    return link.request("get")


def change_setting(link: SafeLink, name: str, value_text: str) -> SettingChange:
    """``set <name> <value>``, then ``get`` (also after a refusal or a failed ``set``: the
    controller can have taken the value). Link job thread. Raises ``SessionEnds`` if the ``set``
    did not go."""
    set_reply: Reply | None = None
    set_error: str | None = None
    try:
        set_reply = link.request(f"set {name} {value_text}")
    except SessionEnds:
        raise
    except LinkError as exc:
        set_error = str(exc)
    try:
        return SettingChange(set_reply, _read_again(link), None, set_error)
    except LinkError as exc:
        return SettingChange(set_reply, None, str(exc), set_error)


@dataclass(frozen=True, slots=True)
class ApplyResult:
    """``stopped``: why the job did not send all the values (else empty). ``get_reply``: the
    last ``get``, or None (``get_error``). ``warning``: the warning that the controller gave with
    an accepted ``set``, if it is still true after the last ``set`` (else empty)."""

    before: dict[str, Any]
    after: dict[str, Any]
    outcomes: tuple[out.SettingOutcome, ...]
    stopped: str = ""
    get_reply: Reply | None = None
    get_error: str = ""
    restarted: bool = False
    warning: str = ""

    @property
    def known(self) -> bool:
        """The app knows the values that the controller has after the job."""
        return self.get_reply is not None and not self.restarted


def _after_restart(result: ApplyResult) -> ApplyResult:
    """The controller restarted during the job. Only a value that the app never sent because of
    its own problem keeps its result; the app does not know the others."""
    outcomes = tuple(
        o
        if o.state == "not_sent" and o.text != result.stopped
        else out.SettingOutcome(o.name, o.value, "not_known", APPLY_RESTART_TEXT)
        for o in result.outcomes
    )
    return dataclasses.replace(
        result, outcomes=outcomes, stopped=APPLY_RESTART_TEXT, restarted=True, warning=""
    )


def _not_sent(values: dict[str, Any], reason: str) -> tuple[out.SettingOutcome, ...]:
    return tuple(out.SettingOutcome(n, v, "not_sent", reason) for n, v in values.items())


def apply_settings(
    link: SafeLink,
    wanted: dict[str, Any],
    cancel: Callable[[], str],
    lock: SettingsLock | threading.Lock,
) -> ApplyResult:
    """``get``, the ``set`` commands of the values that differ and are permitted, then ``get``
    (``ApplySettings``, issue #427). Link job thread. Only ``get`` and ``set`` go.

    ``cancel`` gives the reason to stop, or an empty text. It is examined before each ``set``,
    with ``lock``. What the lock covers: ``Ready`` from IDLE with protocol 3 or later. That arm
    job holds the same lock from its tee watcher settings to its arm command, thus no ``set`` of
    this job goes between them or after that arm command. The lock does not cover a bench arm or an
    arm with protocol 2: these jobs do not take it. For them there is only the check before
    each ``set``, and at most one ``set`` can go after the arm command.
    """
    reply = link.request("get")
    if not reply.ok or reply.ack.settings is None:
        raise LinkError(f"'get' gave no settings: {reply.text}")
    before = dict(reply.ack.settings)
    after = dict(before)
    plan = plan_settings(before, setting_ranges(reply.ack.ranges), wanted)
    results: dict[str, tuple[out.SettingState, str]] = {
        name: ("not_sent", problem) for name, problem in plan.problems.items()
    }
    left = dict(plan.send)
    stopped = warning = ""
    unknown: str | None = None  # the setting without an answer to its ``set``
    while left:
        name = next_setting(after, left)
        value = left.pop(name)
        text = setting_text(value)
        if not stopped:
            with lock:
                stopped = cancel()
                if not stopped and text is not None:
                    try:
                        answer = link.request(f"set {name} {text}", TEE_ACK_S)
                    except SessionEnds as exc:
                        stopped = str(exc)
                    except LinkError as exc:
                        stopped = f"No answer to 'set {name} {text}': {exc}"
                        unknown = name
                        continue
        if stopped or text is None:
            results[name] = ("not_sent", stopped or f"the value {value!r} is not valid")
        elif answer.ok:
            after[name] = value
            results[name] = ("set", "")
            warning = warning_after(warning, name, answer.text)
        else:
            results[name] = ("refused", answer.text)
    get_reply: Reply | None = None
    get_error = ""
    try:
        get_reply = _read_again(link)
        if get_reply.ok and get_reply.ack.settings is not None:
            after = dict(get_reply.ack.settings)
        else:
            get_reply, get_error = None, get_reply.text
    except LinkError as exc:
        get_error = str(exc)
    if unknown is not None:
        if get_reply is None:
            results[unknown] = ("not_known", f"{stopped}. {POSSIBLY_TAKEN_TEXT}")
        elif same_value(after.get(unknown), wanted[unknown]):
            results[unknown] = ("set", "")
        else:
            results[unknown] = ("refused", stopped)
    for name, (state, _text) in list(results.items()):
        if state == "set" and not same_value(after.get(name), wanted[name]):
            results[name] = ("refused", f"the controller has {after.get(name)} after 'set'")
    outcomes = tuple(
        out.SettingOutcome(n, v, *results.get(n, ("set", "")))  # no result: it had the value
        for n, v in wanted.items()
    )
    if all(o.state == "set" for o in outcomes):
        stopped = ""  # the last 'set' had no answer, but the controller has its value
    warning = warning_still_true(warning, after)
    return ApplyResult(before, after, outcomes, stopped, get_reply, get_error, warning=warning)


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


def _stored_arm_time(session: Session) -> int | None:
    """``settings.arm_time_s`` of session.json if it is valid (a session opened again)."""
    settings = session.info.extra.get("settings")
    value = settings.get("arm_time_s") if isinstance(settings, dict) else None
    try:
        return check_arm_time(value)  # type: ignore[arg-type]
    except ValueError:
        return None


def _kept_arm_time(seconds: int | None) -> int | None:
    """The kept arm time of the unit if it is valid (issue #555), else None."""
    try:
        return check_arm_time(seconds)  # type: ignore[arg-type]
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
class _OgsStatus:
    snapshot: OpenGolfSimSnapshot


@dataclass(frozen=True, slots=True)
class _OgsMessage:
    level: out.Level
    text: str


@dataclass(frozen=True, slots=True)
class _OgsSend:
    event: SendEvent


@dataclass(frozen=True, slots=True)
class _HeldRecord:
    """A written shot record that waits for its movement check (issue #411)."""

    record_dir: Path
    limit_ns: int  # app clock: the live analysis gets the record then without the check


def _same_folder(a: Path, b: Path) -> bool:
    """True for two paths of the same folder (Windows: no case)."""
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


class _EndStep(IntEnum):
    """The steps of the session end that read the inbox, in their order."""

    CAPTURE = 1  # after the stop of the cameras, and the wait for the live analysis
    OUTPUT = 2  # the end of the OpenGolfSim output
    LAST = 3  # after the close of the job runners


@dataclass(frozen=True, slots=True)
class _EndInput:
    handle: Callable[[Core, Any], None]
    last_step: _EndStep  # the input is handled in this step and in the steps before it
    live_only: bool = False  # only with the live analysis on


#: The inputs that the session end handles (``Core._end_dispatch``). An input that is not here
#: is dropped. The storage writer is open during all the steps.
_END_INPUTS: dict[type, _EndInput] = {
    # The orphan frames.
    FrameExpired: _EndInput(lambda core, i: core._on_expired(i.frame), _EndStep.CAPTURE),
    # The caller of a label change waits for the result (issues #406 and #339).
    cmd.EditRecordLabels: _EndInput(Core._edit_record_labels, _EndStep.LAST),
    cmd.EditRecordAnnotations: _EndInput(Core._edit_record_annotations, _EndStep.LAST),
    # The mode and the reference data (issue #140): an entry of the user is not lost.
    cmd.SetMode: _EndInput(Core._on_reference_command, _EndStep.LAST),
    cmd.SetReferenceSettings: _EndInput(Core._on_reference_command, _EndStep.LAST),
    cmd.EnterReference: _EndInput(Core._on_reference_command, _EndStep.LAST),
    cmd.UndoReference: _EndInput(Core._on_reference_command, _EndStep.LAST),
    cmd.EditRecordReference: _EndInput(Core._on_reference_command, _EndStep.LAST),
    # Each command gets one answer (issue #556).
    CameraEvent: _EndInput(Core._on_end_camera, _EndStep.CAPTURE),
    cmd.SetCameraRotation: _EndInput(
        lambda core, c: core.rotation.request(c.camera, c.rotation), _EndStep.LAST
    ),
    # Each shot gets its message, its status and its send event (issues #243 and #425).
    _OgsStatus: _EndInput(Core._on_ogs_status, _EndStep.OUTPUT),
    _OgsMessage: _EndInput(Core._on_ogs_message, _EndStep.OUTPUT),
    _OgsSend: _EndInput(Core._on_ogs_send, _EndStep.OUTPUT),
    # The results of the last records and of their analysis (issue #90).
    WriteResult: _EndInput(Core._on_written, _EndStep.CAPTURE, live_only=True),
    LiveMessage: _EndInput(Core._on_live_message, _EndStep.CAPTURE, live_only=True),
    LiveFailed: _EndInput(Core._on_live_failed, _EndStep.CAPTURE, live_only=True),
    LiveCalibrationState: _EndInput(
        Core._on_live_calibration_state, _EndStep.CAPTURE, live_only=True
    ),
    # Only the movement check of a shot record (issue #411).
    JobDone: _EndInput(Core._on_end_job, _EndStep.CAPTURE, live_only=True),
}

#: The changes of the reference data (issue #140), and all the commands that get an answer also
#: after the session end.
_REFERENCE_CHANGES = (cmd.EnterReference, cmd.UndoReference, cmd.EditRecordReference)
_LATE_COMMANDS = (cmd.EditRecordAnnotations, cmd.SetCameraRotation, *_REFERENCE_CHANGES)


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
