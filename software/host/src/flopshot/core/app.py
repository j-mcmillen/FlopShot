"""Session wiring (issue #30): the parts of the capture app around one session.

``CaptureApp`` starts a session (session folder, link.log, link client, camera services,
storage writer, core), gives commands to the core and ends the session in the correct order:

1. The core completes the open records, sends ``stop`` and stops the cameras (orphan
   frames), in its thread.
2. The app closes the storage writer (the queued records and file tasks), then ends the
   Session (counts from the disk), in the calling thread: never in the core thread.
3. The app stops the link client, closes link.log and stops the camera services (also when
   a step before failed).

If the start fails, the app stops the parts that exist in the reverse order, closes the
Session without an end (its lock is released) and raises the error again.

The user interface (milestone 4) and the headless runner use it. Only the arm manager of the
core (core/arm.py) arms the strobe, on the commands ``Ready`` and ``BenchArm``; the runner
never sends them.

The UI reads the camera rings only through the read-only accessors ``latest_frame`` and
``camera_settings`` (thread-safe: the ring and the service have locks).
"""

from __future__ import annotations

import dataclasses
import logging
import queue
import sys
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any

from flopshot.cameras.interface import CameraId, CameraLayer, CameraMode, Frame
from flopshot.cameras.service import CameraService, ServiceConfig
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core import power
from flopshot.core.clock import AppClock
from flopshot.core.config import CoreConfig
from flopshot.core.core import Core, Current, Listener, RecordConsumer, finish_session
from flopshot.core.frames import NoCameras, ServiceFrames
from flopshot.core.startup import warm_up_opencv
from flopshot.core.tee import WatcherFactory
from flopshot.link.client import LinkClient
from flopshot.link.linklog import LinkLog
from flopshot.link.transport import Transport
from flopshot.output.integration import OpenGolfSimConfig, ShotAnalyzer
from flopshot.storage.disk import UsageFunction
from flopshot.storage.model import AppInfo, SessionInfo, SessionNotes
from flopshot.storage.reader import read_session_info
from flopshot.storage.recovery import EarlierRecords, read_earlier_records
from flopshot.storage.reference import (
    DEFAULT_MODE,
    ReferenceSettings,
    read_reference_settings,
    session_mode,
    with_reference_settings,
    with_session_mode,
)
from flopshot.storage.session import Session
from flopshot.storage.writer import StorageWriter

log = logging.getLogger(__name__)

#: The switch interval of Python (s, ``sys.setswitchinterval``) during a session with a camera in
#: stream mode (issue #532). The value of Python is 5 ms. A frame comes each 8 ms and needs some
#: changes of the thread: with 5 ms, one other thread that computes in Python made the camera
#: threads lose 9 of 10 frames.
#: Do not change the value to 1 ms: that does not help (94 % to 95 % lost). Python on Windows waits
#: in full milliseconds, thus a value below 1 ms is a wait of 0. A thread that waits for the
#: interpreter then does not sleep: it asks again and again, and gets the interpreter almost
#: immediately. The cost is approximately one processor thread more while a thread computes.
#: The Media Foundation reader (issue #603) has a queue of 0.5 s: it does not need this value. The
#: value stays for both backends until a measurement with the real cameras shows that it is safe.
STREAM_SWITCH_S = 0.0005


@dataclass
class SessionParams:
    """The start-session window (design 10.2): name, players, current values, notes.

    ``continue_folder``: the folder of a session that the app continues (issue #428). Then the
    session keeps its name, its data root, its players and its notes. A current value that is
    None is the value of the last record of the session."""

    name: str
    data_root: Path | None = None
    players: Sequence[str] = ()
    notes: SessionNotes = field(default_factory=SessionNotes)
    club: str | None = None
    ball: str | None = None
    player: str | None = None
    #: More fields of session.json at the start of the session (``Session.create``), for
    #: example the synthetic mark of a played session (shot record format section 6.1).
    extra: Mapping[str, Any] = field(default_factory=dict)
    continue_folder: Path | None = None
    #: The mode of the session (design 10.3): "capture" or "opengolfsim". None: capture mode.
    mode: str | None = None
    #: The settings of the reference data. None: the defaults (they are not written).
    #: A continued session has the mode and the settings of its session.json, not these.
    reference: ReferenceSettings | None = None
    #: The kept tee watcher settings and the kept arm time (s) of the unit (issue #555). The core
    #: applies them at the start with the checks of ``SetTeeWatch`` and ``SetArmTime``; they do
    #: not arm. None: the defaults (tee watcher off, ``CoreConfig.arm_time_s``). A continued
    #: session has the values of its session.json, not these.
    tee_watch: cmd.SetTeeWatch | None = None
    arm_time_s: int | None = None
    #: Learn the distance from the radar to the impact (issue #546), the switch of the user.
    learn_offset: bool = True

    def session_extra(self) -> dict[str, Any]:
        """``extra`` with ``settings.mode`` and ``settings.reference`` (format section 6.1)."""
        extra = with_session_mode(self.extra, self.mode or DEFAULT_MODE)
        if self.reference is not None:
            extra = with_reference_settings(extra, self.reference)
        return extra


@dataclass
class CameraSetup:
    """One camera layer and the mode of its service."""

    layer: CameraLayer
    mode: CameraMode = "trigger"
    controls: Mapping[str, float] = field(default_factory=dict)
    #: A message for the user about the selection of the layer (cameras/backend.py). The same
    #: text of two cameras is shown one time.
    note: str = ""


class CaptureApp:
    def __init__(
        self,
        params: SessionParams,
        transport: Transport,
        cameras: Mapping[CameraId, CameraSetup] | None = None,
        *,
        clock: AppClock | None = None,
        config: CoreConfig | None = None,
        consumers: Sequence[RecordConsumer] = (),
        listeners: Sequence[Listener] = (),
        disk_usage: UsageFunction | None = None,
        link_options: Mapping[str, object] | None = None,
        service_config: Callable[[CameraSetup], ServiceConfig] | None = None,
        tee_factory: WatcherFactory | None = None,
        opengolfsim: OpenGolfSimConfig | None = None,
        shot_analyzer: ShotAnalyzer | None = None,
        live_analysis: bool = False,
        sleep_block: power.SleepBlock | None = None,
    ) -> None:
        """``tee_factory``: makes the detector of the tee watcher (tests: a fake). Default:
        ``flopshot.teewatch.TeeWatcher``, imported when the tee watcher is switched on.

        ``live_analysis``: each shot record that is written gets its analysis in a thread of
        the core and an ``analysis.json`` with the origin ``"live"`` (issue #90,
        ``flopshot.core.analysis``). The programs ``flopshot`` and ``flopshot-record`` switch
        it on (option ``--no-live-analysis``: off).

        ``sleep_block``: the request that the computer does not go to sleep (issue #428,
        design section 5.2). The app holds it from the start of the session to its end. None:
        the request of this platform (``power.session_sleep_block``)."""
        self.params = params
        self.transport = transport
        self.camera_setups = dict(cameras or {})
        self.clock = clock or AppClock()
        self.config = config or CoreConfig()
        self._consumers = list(consumers)
        self._listeners = list(listeners)
        self._disk_usage = disk_usage
        self._link_options = dict(link_options or {})
        self._service_config = service_config
        self._tee_factory = tee_factory
        self._opengolfsim = opengolfsim
        self._shot_analyzer = shot_analyzer
        self._live_analysis = live_analysis
        self.sleep_block = sleep_block if sleep_block is not None else power.session_sleep_block()
        self.wake_watch = power.WakeWatch(self._on_wake)
        self.session: Session | None = None
        self.link_log: LinkLog | None = None
        self.link: LinkClient | None = None
        self.services: dict[CameraId, CameraService] = {}
        self.writer: StorageWriter | None = None
        self.core: Core | None = None
        self.info: SessionInfo | None = None
        self._pump: threading.Thread | None = None
        self._switch_before: float | None = None  # the switch interval before the session
        self._pump_stop = threading.Event()
        self.end_errors: list[str] = []  # the problems of the end (the runner exits with 1)

    @property
    def live_analysis(self) -> bool:
        """True if each shot record of this session gets a live analysis. The user interface
        reads it: without the live analysis, no ``AnalysisWritten`` event comes."""
        return bool(self._live_analysis)

    # ------------------------------------------------------------------ start

    def start(self) -> Core:
        """Start the session. If a step fails, stop what was started and raise the error."""
        try:
            return self._start()
        except BaseException:
            self._abort_start()
            raise

    def _start(self) -> Core:
        # Camera probe (issue #26): the first OpenCV call (approximately 300 ms) before the
        # first shot. The entry point calls flopshot.cameras.prepare_environment() before
        # anything imports cv2.
        warm_up_opencv()
        earlier: EarlierRecords | None = None
        if self.params.continue_folder is None:
            session = self._create_session()
        else:
            session, earlier = self._continue_session(self.params.continue_folder)
        p = self.params
        self.link_log = session.open_link_log(self.clock)
        # The arm guard is always on in the app: only the ArmLink of the arm manager can
        # send an arm command (it takes the only arm key of the client).
        options = {**self._link_options, "arm_guard": True}
        self.link = LinkClient(
            self.transport,
            clock=self.clock,
            link_log=self.link_log,
            **options,  # type: ignore[arg-type]
        )
        core_box: list[Core] = []

        def sink(item: object) -> None:
            core_box[0].put(item)

        for camera, setup in self.camera_setups.items():
            config = (
                self._service_config(setup)
                if self._service_config is not None
                else ServiceConfig(mode=setup.mode, controls=dict(setup.controls))
            )
            self.services[camera] = CameraService(camera, setup.layer, sink, config)
        self.writer = StorageWriter(session.folder, session.events, on_result=sink)
        frames = ServiceFrames(self.services) if self.services else NoCameras()
        modes: dict[CameraId, CameraMode] = {"a": "trigger", "b": "trigger"}
        for camera, setup in self.camera_setups.items():
            modes[camera] = setup.mode
        self.core = core = Core(
            session=session,
            clock=self.clock,
            link=self.link,
            frames=frames,
            writer=self.writer,
            config=self.config,
            camera_modes=modes,
            current=Current(p.club, p.ball, p.player),
            consumers=self._consumers,
            listeners=self._listeners,
            disk_usage=self._disk_usage,
            data_root=p.data_root,
            tee_factory=self._tee_factory,
            opengolfsim=self._opengolfsim,
            shot_analyzer=self._shot_analyzer,
            live_analysis=self._live_analysis,
            # The records after a continue name the version of the app that makes them;
            # session.json keeps the version of the session start.
            app=None if earlier is None else AppInfo.current(),
            earlier=earlier,
            tee_watch=p.tee_watch,
            arm_time_s=p.arm_time_s,
            learn_offset=p.learn_offset,
        )
        core_box.append(core)
        for warning in session.warnings:  # for example a data root path that is too long
            core.warn("storage", warning)
        for note in dict.fromkeys(s.note for s in self.camera_setups.values() if s.note):
            core.warn("camera", note)
        self.writer.start()
        core.start()
        if any(s.mode == "stream" for s in self.camera_setups.values()):
            self._switch_before = sys.getswitchinterval()
            sys.setswitchinterval(min(self._switch_before, STREAM_SWITCH_S))
        for service in self.services.values():
            service.start()
        self._pump = threading.Thread(target=self._pump_link, name="core-link-pump", daemon=True)
        self._pump.start()
        self.link.start()
        self._hold_sleep_block(core)
        return core

    # ------------------------------------------------------------------ sleep of the computer

    def _hold_sleep_block(self, core: Core) -> None:
        """The last step of the start: the computer must not go to sleep during the session.
        If the request is not possible, the session continues and a message tells the reason:
        an information on a platform with no request (Linux, macOS: it comes at each session
        start and is not a fault), a warning if the system refused the request."""
        if not self.sleep_block.hold():
            if self.sleep_block.supported:
                core.warn("app", self.sleep_block.text)
            else:
                core.info("app", self.sleep_block.text)
        self.wake_watch.start()

    def _release_sleep_block(self) -> None:
        """Each exit path of the session calls it. The calls never raise, and a second
        call changes nothing."""
        if self._switch_before is not None:
            sys.setswitchinterval(self._switch_before)
            self._switch_before = None
        try:
            self.wake_watch.stop()
        finally:
            self.sleep_block.release()

    def _on_wake(self, gap_s: float) -> None:
        """The computer was stopped for ``gap_s`` (a sleep, probably). Runs in the thread of the
        wake watch. The clock relation of the controller is old now: ask the link worker for a
        new measurement (it does not wait; the result comes to the core as ``ClockMeasured``).
        With a closed port the request does nothing: the connect measures the relation. After
        the end of the session (or of a failed start) the call does nothing."""
        link, core = self.link, self.core
        if link is None or core is None or self._pump_stop.is_set():
            return
        link.request_clock_update()
        core.warn(
            "app",
            f"the computer was stopped for approximately {gap_s:.0f} s (sleep); the app "
            "asked for a new measurement of the clock relation of the controller (with a closed "
            "port, the next connect measures it)",
        )

    def _utc_now(self) -> str:
        return self.clock.utc_text(self.clock.now_ns())

    def _create_session(self) -> Session:
        p = self.params
        notes = p.notes
        if p.ball is not None and notes.ball is None:
            notes.ball = p.ball
        players = list(p.players)
        if p.player is not None and p.player not in players:
            players.append(p.player)
        self.session = Session.create(
            p.data_root,
            p.name,
            players=players,
            notes=notes,
            now=self._utc_now,
            extra=p.session_extra(),
        )
        return self.session

    def _continue_session(self, folder: Path) -> tuple[Session, EarlierRecords]:
        """Open a session that has no end again (``Session.open``) and read its earlier part.
        ``params`` then has the values of that session. A session that has an end is refused
        before ``Session.open``, which removes the end: nothing in the folder is changed."""
        # An absolute path: the data root is the parent folder, also for the path ".".
        p, folder = self.params, Path(folder).resolve()
        stored = read_session_info(folder)
        if stored.end_utc is not None:
            raise ValueError(
                f"The session {folder.name} cannot continue: it has an end "
                f"({stored.end_utc}). Start a new session."
            )
        if p.extra or stored.synthetic is not None:
            raise ValueError(
                f"The session {folder.name} cannot continue: a synthetic session does not "
                "continue, and the player of a synthetic session needs a new session."
            )
        self.session = session = Session.open(folder, now=self._utc_now)
        earlier = read_earlier_records(folder)
        info = session.info
        if p.player is not None and p.player not in info.players:
            info = session.set_players([*info.players, p.player])
        self.params = dataclasses.replace(
            p,
            name=info.name,
            data_root=folder.parent,
            players=list(info.players),
            notes=info.notes,
            club=earlier.club if p.club is None else p.club,
            ball=earlier.ball if p.ball is None else p.ball,
            player=earlier.player if p.player is None else p.player,
            # The file wins (design 10.3): the mode and the settings of the reference data.
            mode=session_mode(info.extra.get("settings"))[0],
            reference=read_reference_settings(info)[0],
            # The core reads the tee watcher settings and the arm time of session.json.
            tee_watch=None,
            arm_time_s=None,
        )
        return session, earlier

    def _abort_start(self) -> None:
        """The start failed: stop the parts that exist, in the reverse order. The Session is
        closed without an end (its lock is released; ``end_utc`` stays null)."""

        def attempt(what: str, fn: Callable[[], object]) -> None:
            try:
                fn()
            except Exception:
                log.exception("start failed: %s also failed", what)

        try:
            for service in self.services.values():
                service.request_stop()
            self.wake_watch.stop()
            if self.link is not None:
                attempt("the link stop", self.link.stop)
            self._pump_stop.set()
            pump = self._pump
            if pump is not None:
                attempt("the link pump stop", lambda: pump.join(2.0))
            core = self.core
            if core is not None:
                if core.running:
                    core.put(cmd.EndSession())
                    attempt("the core end", lambda: core.join(15.0))  # cameras: 8 s
                else:  # the core thread never ran: end its job threads here
                    attempt("the core end", core.end_session)
            for service in self.services.values():
                attempt(f"the stop of camera {service.camera}", service.stop)
            writer = self.writer
            if writer is not None:
                attempt("the storage writer close", lambda: writer.close(10.0))
            if self.link_log is not None:
                attempt("the link.log close", self.link_log.close)
            if self.session is not None:
                attempt("the session close", self.session.close)
            self.core = None  # end() does nothing more
            self.writer = None
        finally:  # also after a KeyboardInterrupt in a step
            self._release_sleep_block()

    def _pump_link(self) -> None:
        """The link client has its own item queue: move its items into the core queue."""
        link, core = self.link, self.core
        assert link is not None and core is not None
        while not self._pump_stop.is_set():
            try:
                item = link.items.get(timeout=0.1)
            except queue.Empty:
                continue
            core.put(item)

    # ------------------------------------------------------------------ use

    def command(self, command: cmd.Command) -> None:
        if self.core is None:
            raise RuntimeError("the session is not started")
        self.core.put(command)

    # ------------------------------------------------------------------ read-only accessors

    def latest_frame(self, camera: CameraId) -> Frame | None:
        """The newest frame in the ring of the camera (the setup preview), or None. The frame
        stays in the ring. While the setup light is on (issue #557): the newest frame with the
        light of a watch flash. If that one is older than 1 s: the newest frame in the ring, as
        without the light (in trigger mode mostly None: the core takes the watch frames from the
        ring). Thread-safe."""
        core = self.core
        lit = None if core is None else core.light.latest(camera)
        if lit is not None:
            return lit
        service = self.services.get(camera)
        return None if service is None else service.latest()

    def camera_settings(self, camera: CameraId) -> dict[str, Any]:
        """The camera service settings: exposure, gain, ranges if known, pixels, format.
        A copy; empty if the camera has no service. Thread-safe."""
        service = self.services.get(camera)
        return {} if service is None else service.settings_with_ranges()

    # ------------------------------------------------------------------ end

    def end(self, timeout: float = 60.0) -> SessionInfo | None:
        """End the session. Returns session.json as it is at the end (None if the session did
        not start). The problems of the end are in ``end_errors``.

        The core stops the capture in its thread; then, in this thread, the storage writer
        closes and the Session ends (its counts come from the finished records). The link,
        link.log and the cameras stop in all cases.
        """
        core, writer, session = self.core, self.writer, self.session
        if core is None or writer is None or session is None:
            return None
        info: SessionInfo | None = None
        try:
            core.put(cmd.EndSession())
            if not core.join(timeout):
                self._end_error(f"the core did not end the session in {timeout:g} s")
            info, error = finish_session(writer, session, timeout)
            if error is not None:
                self._end_error(error)
            for text in core.reference.unwritten():  # issue #140: the user typed this data
                self._end_error(text)
            core.emit(
                out.SessionEnded(self.clock.now_ns(), str(session.folder), info.counts.to_json())
            )
        except Exception as exc:
            log.exception("session end")
            self._end_error(f"the session end failed: {type(exc).__name__}: {exc}")
        finally:
            self._stop_rest()
        self.info = info
        return info

    def _end_error(self, text: str) -> None:
        log.error("%s", text)
        self.end_errors.append(text)
        if self.core is not None:
            self.core.message("error", "app", text)

    def _stop_camera(self, service: CameraService) -> None:
        if not service.stop():
            self._end_error(
                f"camera {service.camera.upper()} did not stop in time: it is possibly not "
                "released. If the next session cannot open it, start the app again."
            )

    def _stop_rest(self) -> None:
        """The link, link.log and the camera services: stop each one, also after an error.
        Then release the request against the sleep of the computer: it is held during the last
        writes of the session."""
        try:
            self.wake_watch.stop()
            self._pump_stop.set()
            steps: list[tuple[str, Callable[[], object]]] = []
            if self._pump is not None:
                pump = self._pump
                steps.append(("the link pump", lambda: pump.join(2.0)))
            if self.link is not None:
                steps.append(("the link", self.link.stop))
            if self.link_log is not None:
                steps.append(("link.log", self.link_log.close))
            for service in self.services.values():
                steps.append((f"camera {service.camera}", partial(self._stop_camera, service)))
            for what, fn in steps:
                try:
                    fn()
                except Exception as exc:
                    log.exception("stop of %s", what)
                    self._end_error(f"the stop of {what} failed: {type(exc).__name__}: {exc}")
        finally:  # also after a KeyboardInterrupt in a step
            self._release_sleep_block()
