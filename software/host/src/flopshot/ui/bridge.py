"""The bridge between the capture core and the Qt windows (contract section 1).

- The core calls its listeners in the core thread. The listener of the UI is
  ``AppProxy.queue.put``: it never blocks and never touches Qt.
- A ``QTimer`` in the UI thread drains the queue and emits one ``UiEvents`` signal for each
  item. Thus every slot runs in the UI thread.
- ``CaptureApp.start()`` and ``CaptureApp.end()`` can take seconds. ``AppProxy`` runs them in
  a worker thread and reports the result through the same queue (``AppStarted``,
  ``AppEnded``).

The other windows (settings, setup preview) get the ``AppProxy`` ("app_proxy"): they use
``command``, ``latest_frame``, ``camera_settings``, ``now_ns``, the read-only ``params``,
``session`` and ``arm_state``, and the signals of ``events``. Keep these names stable.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from PySide6.QtCore import QObject, QTimer, Signal

log = logging.getLogger(__name__)

Listener = Callable[[object], None]

#: Time between two drains of the queue (contract: 20 ms to 50 ms).
DRAIN_INTERVAL_MS = 30
#: Maximum items for one drain, so that a burst of events cannot freeze the window.
DRAIN_MAX_ITEMS = 2000


class CaptureAppLike(Protocol):
    """The part of ``flopshot.core.app.CaptureApp`` that the UI uses."""

    params: Any
    session: Any
    clock: Any
    end_errors: list[str]

    def start(self) -> object: ...

    def end(self, timeout: float = 60.0) -> object: ...

    def command(self, command: Any) -> None: ...

    def latest_frame(self, camera: str) -> Any: ...

    def camera_settings(self, camera: str) -> dict[str, Any]: ...


#: Makes the app of one session: ``factory(params, listeners)``. The UI passes one listener,
#: ``AppProxy.queue.put``.
AppFactory = Callable[[Any, Sequence[Listener]], CaptureAppLike]


@dataclass(frozen=True, slots=True)
class AppStarted:
    """UI-side item: the start of the session (in the worker thread) is complete."""

    ok: bool
    text: str
    folder: str | None = None


@dataclass(frozen=True, slots=True)
class AppEnded:
    """UI-side item: the end of the session (in the worker thread) is complete."""

    ok: bool
    text: str
    counts: dict[str, int] | None = None
    errors: tuple[str, ...] = ()


class UiEvents(QObject):
    """One signal for each output type of the core. Each signal carries the output object.

    The signals are emitted in the UI thread only (``AppProxy.drain``).
    """

    link_status = Signal(object)
    arm_state = Signal(object)
    camera_status = Signal(object)
    record_completed = Signal(object)
    record_written = Signal(object)
    dump_progress = Signal(object)
    labels_changed = Signal(object)
    current_values = Signal(object)
    disk_status = Signal(object)
    message = Signal(object)
    session_counts = Signal(object)
    controller_settings = Signal(object)
    fault_raised = Signal(object)
    fault_cleared = Signal(object)
    session_ended = Signal(object)
    # Added after the names of the brief: the other output types, and the UI-side items.
    controller_restarted = Signal(object)
    shot_started = Signal(object)
    app_started = Signal(object)
    app_ended = Signal(object)


#: The class name of each item and its signal. The names of the contract (core/outputs.py);
#: an item of an unknown type is ignored.
SIGNAL_FOR_TYPE: dict[str, str] = {
    "LinkStatus": "link_status",
    "ArmState": "arm_state",
    "CameraStatus": "camera_status",
    "RecordCompleted": "record_completed",
    "RecordWritten": "record_written",
    "DumpProgress": "dump_progress",
    "LabelsChanged": "labels_changed",
    "CurrentValues": "current_values",
    "DiskStatusEvent": "disk_status",
    "Message": "message",
    "SessionCountsEvent": "session_counts",
    "ControllerSettings": "controller_settings",
    "FaultRaised": "fault_raised",
    "FaultCleared": "fault_cleared",
    "SessionEnded": "session_ended",
    "ControllerRestarted": "controller_restarted",
    "ShotStarted": "shot_started",
    "AppStarted": "app_started",
    "AppEnded": "app_ended",
}


class AppProxy(QObject):
    """The UI side of one ``CaptureApp`` at a time ("app_proxy" for the other windows).

    States: ``"none"`` (no session), ``"starting"``, ``"running"``, ``"ending"``.
    """

    def __init__(
        self,
        factory: AppFactory,
        parent: QObject | None = None,
        *,
        drain_interval_ms: int = DRAIN_INTERVAL_MS,
        autostart_timer: bool = True,
    ) -> None:
        super().__init__(parent)
        self.events = UiEvents(self)
        self.queue: queue.SimpleQueue[object] = queue.SimpleQueue()
        self._factory = factory
        self._app: CaptureAppLike | None = None
        self._state = "none"
        self._arm_state: Any = None
        self._worker: threading.Thread | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(drain_interval_ms)
        self._timer.timeout.connect(self.drain)
        if autostart_timer:
            self._timer.start()

    # ------------------------------------------------------------------ state

    @property
    def state(self) -> str:
        return self._state

    @property
    def running(self) -> bool:
        return self._state == "running"

    @property
    def app(self) -> CaptureAppLike | None:
        return self._app

    @property
    def params(self) -> Any:
        """``CaptureApp.params`` (read only), or None without a session."""
        return None if self._app is None else self._app.params

    @property
    def session(self) -> Any:
        """``CaptureApp.session`` (read only), or None without a session."""
        return None if self._app is None else self._app.session

    @property
    def arm_state(self) -> Any:
        """The last ``ArmState`` of the session, or None. A window that opens later (the
        settings window) starts from it: the core sends an ``ArmState`` only on a change."""
        return self._arm_state

    def now_ns(self) -> int:
        """The app clock (design 5.1): the clock of the times in ArmState."""
        app = self._app
        clock = None if app is None else getattr(app, "clock", None)
        if clock is not None:
            return int(clock.now_ns())
        return time.perf_counter_ns()

    # ------------------------------------------------------------------ start and end

    def start_session(self, params: Any) -> bool:
        """Make the app and start it in a worker thread. False if a session exists."""
        if self._state != "none":
            return False
        app = self._factory(params, [self.queue.put])
        self._app = app
        self._state = "starting"
        self._worker = threading.Thread(
            target=self._start_worker, args=(app,), name="ui-app-start", daemon=True
        )
        self._worker.start()
        return True

    def _start_worker(self, app: CaptureAppLike) -> None:
        try:
            app.start()
        except Exception as exc:
            log.exception("session start")
            self.queue.put(AppStarted(False, f"The session did not start: {_error_text(exc)}"))
            return
        session = getattr(app, "session", None)
        folder = None if session is None else str(getattr(session, "folder", "") or "") or None
        self.queue.put(AppStarted(True, "The session started.", folder))

    def end_session(self) -> bool:
        """End the session in a worker thread. False if no session is running."""
        if self._state != "running" or self._app is None:
            return False
        app = self._app
        self._state = "ending"
        self._worker = threading.Thread(
            target=self._end_worker, args=(app,), name="ui-app-end", daemon=True
        )
        self._worker.start()
        return True

    def _end_worker(self, app: CaptureAppLike) -> None:
        try:
            info = app.end()
        except Exception as exc:  # end() reports its problems itself; this is a last guard
            log.exception("session end")
            self.queue.put(AppEnded(False, f"The session end failed: {_error_text(exc)}"))
            return
        errors = tuple(getattr(app, "end_errors", ()) or ())
        counts = None
        if info is not None:
            raw = getattr(getattr(info, "counts", None), "to_json", None)
            counts = raw() if callable(raw) else None
        ok = info is not None and not errors
        text = "The session ended." if ok else "The session ended with errors."
        self.queue.put(AppEnded(ok, text, counts, errors))

    def wait_worker(self, timeout: float | None = None) -> bool:
        """For tests and for the app end: wait for the start or end thread."""
        worker = self._worker
        if worker is None:
            return True
        worker.join(timeout)
        return not worker.is_alive()

    # ------------------------------------------------------------------ use

    def command(self, command: Any) -> bool:
        """Give a user command to the core. False (and nothing sent) without a session."""
        app = self._app
        if app is None or self._state not in ("running", "ending"):
            log.info("no session: %s not sent", type(command).__name__)
            return False
        try:
            app.command(command)
        except RuntimeError as exc:  # the session is not started (CaptureApp.command)
            log.info("%s not sent: %s", type(command).__name__, exc)
            return False
        return True

    def latest_frame(self, camera: str) -> Any:
        """The newest frame of the camera ring, or None (contract section 4)."""
        app = self._app
        if app is None or self._state != "running":
            return None
        return app.latest_frame(camera)

    def camera_settings(self, camera: str) -> dict[str, Any]:
        app = self._app
        if app is None or self._state != "running":
            return {}
        return dict(app.camera_settings(camera))

    # ------------------------------------------------------------------ queue

    def drain(self, max_items: int = DRAIN_MAX_ITEMS) -> int:
        """Emit the queued items as signals, in the UI thread. Returns the number of items."""
        count = 0
        while count < max_items:
            try:
                item = self.queue.get_nowait()
            except queue.Empty:
                break
            count += 1
            self._before_emit(item)
            self.dispatch(item)
        return count

    def _before_emit(self, item: object) -> None:
        if isinstance(item, AppStarted):
            if item.ok:
                self._state = "running"
            else:
                self._state = "none"
                self._app = None
                self._arm_state = None
        elif isinstance(item, AppEnded):
            self._state = "none"
            self._app = None
            self._arm_state = None
        elif type(item).__name__ == "ArmState":
            self._arm_state = item

    def dispatch(self, item: object) -> None:
        name = SIGNAL_FOR_TYPE.get(type(item).__name__)
        if name is None:
            log.debug("ignored output %s", type(item).__name__)
            return
        try:
            getattr(self.events, name).emit(item)
        except Exception:  # a slot error must not stop the drain
            log.exception("UI slot error for %s", type(item).__name__)


def _error_text(exc: BaseException) -> str:
    text = str(exc)
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__
