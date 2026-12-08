"""Session wiring (issue #30): the parts of the capture app around one session.

``CaptureApp`` starts a session (session folder, link.log, link client, camera services,
storage writer, core), gives commands to the core and ends the session in the correct order:

1. The core completes the open records, sends ``stop`` and stops the cameras (orphan
   frames), in its thread.
2. The app closes the storage writer (the queued records and file tasks), then ends the
   Session (counts from the disk), in the calling thread: never in the core thread.
3. The app stops the link client and closes link.log.

It never arms the strobe. The user interface (milestone 4) and the headless runner use it.
"""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from flopshot.cameras.interface import CameraId, CameraLayer, CameraMode
from flopshot.cameras.service import CameraService, ServiceConfig
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.clock import AppClock
from flopshot.core.config import CoreConfig
from flopshot.core.core import Core, Current, Listener, RecordConsumer, finish_session
from flopshot.core.frames import NoCameras, ServiceFrames
from flopshot.core.startup import set_opencv_environment, warm_up_opencv
from flopshot.link.client import LinkClient
from flopshot.link.linklog import LinkLog
from flopshot.link.transport import Transport
from flopshot.storage.disk import UsageFunction
from flopshot.storage.model import SessionInfo, SessionNotes
from flopshot.storage.session import Session
from flopshot.storage.writer import StorageWriter

log = logging.getLogger(__name__)


@dataclass
class SessionParams:
    """The start-session window (design 10.2): name, players, current values, notes."""

    name: str
    data_root: Path | None = None
    players: Sequence[str] = ()
    notes: SessionNotes = field(default_factory=SessionNotes)
    club: str | None = None
    ball: str | None = None
    player: str | None = None


@dataclass
class CameraSetup:
    """One camera layer and the mode of its service."""

    layer: CameraLayer
    mode: CameraMode = "trigger"
    controls: Mapping[str, float] = field(default_factory=dict)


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
    ) -> None:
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
        self.session: Session | None = None
        self.link_log: LinkLog | None = None
        self.link: LinkClient | None = None
        self.services: dict[CameraId, CameraService] = {}
        self.writer: StorageWriter | None = None
        self.core: Core | None = None
        self.info: SessionInfo | None = None
        self._pump: threading.Thread | None = None
        self._pump_stop = threading.Event()

    # ------------------------------------------------------------------ start

    def start(self) -> Core:
        # Camera probe (issue #26): the variable before the first camera open, and the first
        # OpenCV call (approximately 300 ms) before the first shot.
        set_opencv_environment()
        warm_up_opencv()
        p = self.params
        notes = p.notes
        if p.ball is not None and notes.ball is None:
            notes.ball = p.ball
        players = list(p.players)
        if p.player is not None and p.player not in players:
            players.append(p.player)
        self.session = session = Session.create(
            p.data_root,
            p.name,
            players=players,
            notes=notes,
            now=lambda: self.clock.utc_text(self.clock.now_ns()),
        )
        self.link_log = session.open_link_log(self.clock)
        self.link = LinkClient(
            self.transport,
            clock=self.clock,
            link_log=self.link_log,
            **self._link_options,  # type: ignore[arg-type]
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
        )
        core_box.append(core)
        for warning in session.warnings:  # for example a data root path that is too long
            core.warn("storage", warning)
        self.writer.start()
        core.start()
        for service in self.services.values():
            service.start()
        self._pump = threading.Thread(target=self._pump_link, name="core-link-pump", daemon=True)
        self._pump.start()
        self.link.start()
        return core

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

    # ------------------------------------------------------------------ end

    def end(self, timeout: float = 60.0) -> SessionInfo | None:
        """End the session. Returns session.json as it is at the end.

        The core stops the capture in its thread; then, in this thread, the storage writer
        closes and the Session ends (its counts come from the finished records).
        """
        core, writer, session = self.core, self.writer, self.session
        if core is None or writer is None or session is None:
            return None
        core.put(cmd.EndSession())
        if not core.join(timeout):
            log.error("the core did not end the session in %s s", timeout)
        info, error = finish_session(writer, session, timeout)
        if error is not None:
            log.error("%s", error)
            core.message("error", "storage", error)
        core.emit(out.SessionEnded(self.clock.now_ns(), str(session.folder), info.counts.to_json()))
        self._pump_stop.set()
        if self._pump is not None:
            self._pump.join(2.0)
        if self.link is not None:
            self.link.stop()
        if self.link_log is not None:
            self.link_log.close()
        for service in self.services.values():
            service.stop()
        self.info = info
        return info
