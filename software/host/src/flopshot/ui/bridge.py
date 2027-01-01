"""The bridge between the capture core and the Qt windows (contract section 1).

- The core calls its listeners in the core thread. The listener of the UI is
  ``AppProxy.queue.put``: it never blocks and never touches Qt.
- A ``QTimer`` in the UI thread drains the queue and emits one ``UiEvents`` signal for each
  item. Thus every slot runs in the UI thread.
- ``CaptureApp.start()`` and ``CaptureApp.end()`` can take seconds. ``AppProxy`` runs them in
  a worker thread and reports the result through the same queue (``AppStarted``,
  ``AppEnded``).

The other windows (calibration, shot browser) get the ``AppProxy`` ("app_proxy"): they use
``command``, ``latest_frame``, ``camera_settings``, ``camera_status``, ``now_ns``, the
read-only ``params``, ``session``, ``arm_state``, ``link_status``, ``tee_event`` and
``tee_watch``, ``mode``, ``reference_settings``, the
``remembered_tee_watch`` and the signals of ``events``. Keep these names stable. The proxy
gives no access to the ``CaptureApp`` object itself: the UI reaches the core only through
``command`` and the read-only accessors (safety scan in test_core_safety.py).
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

from flopshot.ui.tee_settings import event_tee_watch

log = logging.getLogger(__name__)

Listener = Callable[[object], None]

#: Time between two drains of the queue (contract: 20 ms to 50 ms).
DRAIN_INTERVAL_MS = 30
#: Maximum items for one drain, so that a burst of events cannot freeze the window (a burst
#: of 2000 messages took approximately 260 ms in one tick).
DRAIN_MAX_ITEMS = 300
#: After the end of a session with an arm that the controller did not confirm as stopped,
#: the UI shows "MAYBE ARMED" until the end of the arm time plus this time (design 9.1: the
#: app shows "idle" 2 s after the end of the arm time).
ARM_END_GRACE_S = 2.0
#: The longest arm time of the firmware (rule R5). Used when the arm end is not known.
FIRMWARE_MAX_ARM_S = 600
#: Commands that the proxy still gives to the core while the session ends: the Stop key,
#: the close of the fault window and the end of the pictures of a step page. The other commands
#: (for example Ready) could reach the core before the end command.
COMMANDS_WHILE_ENDING = frozenset({"Stop", "StopController", "AcknowledgeFault"})
#: After a ``SetTeeWatch``, the settings of a ``TeeEvent`` replace it only when they are the
#: same, or after this time (an older event can still be in the queue).
TEE_WATCH_SETTLE_NS = 2_000_000_000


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
    camera_rotation_changed = Signal(object)  # the answer to SetCameraRotation (issue #556)
    record_completed = Signal(object)
    record_written = Signal(object)
    dump_progress = Signal(object)
    labels_changed = Signal(object)
    label_edit_result = Signal(object)
    labels_not_written = Signal(object)
    current_values = Signal(object)
    disk_status = Signal(object)
    message = Signal(object)
    session_counts = Signal(object)
    # A session that the app continues (issue #428): its last records, before its counts.
    session_continued = Signal(object)
    controller_settings = Signal(object)
    settings_applied = Signal(object)
    impact_offset = Signal(object)  # the learned distance from the radar (issue #546)
    fault_raised = Signal(object)
    fault_cleared = Signal(object)
    tee_watch_problem = Signal(object)
    session_ended = Signal(object)
    # Added after the names of the brief: the other output types, and the UI-side items.
    controller_restarted = Signal(object)
    shot_started = Signal(object)
    app_started = Signal(object)
    app_ended = Signal(object)
    # Tee watcher (issues #53 and #54): the TeeEvent of the core, and a UI-side signal: the
    # proxy sent a SetTeeWatch (the windows show it, the main window remembers it).
    tee_event = Signal(object)
    tee_watch_sent = Signal(object)
    # The closed ball gate blocked a trigger (issue #559): the TriggerBlocked of the core.
    trigger_blocked = Signal(object)
    opengolfsim_status = Signal(object)
    # The firmware update (issue #195): the answer of the core to ReleaseController.
    controller_released = Signal(object)
    # The live analysis (issue #90): the result of a shot record, or the reason why it has none
    # (issue #91: the shot data panel of the main window; issue #92: the shot browser).
    analysis_written = Signal(object)
    calibration_status = Signal(object)
    # The camera calibration with the strobe and its focus step (issue #528).
    board_capture = Signal(object)
    board_live = Signal(object)  # the live view of the board during the pictures (issue #558)
    focus_step = Signal(object)
    watch_light = Signal(object)  # the watch flashes as light for the setup (issue #557)
    # The calibration of the live analysis (issue #411): the warning of the main window.
    live_calibration_status = Signal(object)
    # Capture mode, OpenGolfSim mode and the reference data (issue #140).
    mode_changed = Signal(object)
    reference_settings_changed = Signal(object)
    reference_changed = Signal(object)
    reference_loaded = Signal(object)
    reference_count = Signal(object)


#: The class name of each item and its signal. The names of the contract (core/outputs.py);
#: an item of an unknown type is ignored.
SIGNAL_FOR_TYPE: dict[str, str] = {
    "LinkStatus": "link_status",
    "ArmState": "arm_state",
    "CameraStatus": "camera_status",
    "CameraRotationChanged": "camera_rotation_changed",
    "RecordCompleted": "record_completed",
    "RecordWritten": "record_written",
    "DumpProgress": "dump_progress",
    "LabelsChanged": "labels_changed",
    "LabelEditResult": "label_edit_result",
    "LabelsNotWritten": "labels_not_written",
    "CurrentValues": "current_values",
    "DiskStatusEvent": "disk_status",
    "Message": "message",
    "SessionCountsEvent": "session_counts",
    "SessionContinued": "session_continued",
    "ControllerSettings": "controller_settings",
    "SettingsApplied": "settings_applied",
    "ImpactOffsetStatus": "impact_offset",
    "FaultRaised": "fault_raised",
    "FaultCleared": "fault_cleared",
    "TeeWatchProblem": "tee_watch_problem",
    "SessionEnded": "session_ended",
    "ControllerRestarted": "controller_restarted",
    "ShotStarted": "shot_started",
    "AppStarted": "app_started",
    "AppEnded": "app_ended",
    "TeeEvent": "tee_event",
    "TriggerBlocked": "trigger_blocked",
    "OpenGolfSimStatus": "opengolfsim_status",
    "ControllerReleased": "controller_released",
    "AnalysisWritten": "analysis_written",
    "CalibrationStatusEvent": "calibration_status",
    "BoardCaptureEvent": "board_capture",
    "BoardLiveEvent": "board_live",
    "FocusEvent": "focus_step",
    "WatchLightEvent": "watch_light",
    "LiveCalibrationStatus": "live_calibration_status",
    "ModeChanged": "mode_changed",
    "ReferenceSettingsChanged": "reference_settings_changed",
    "ReferenceChanged": "reference_changed",
    "ReferenceLoaded": "reference_loaded",
    "ReferenceCount": "reference_count",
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
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        super().__init__(parent)
        self.events = UiEvents(self)
        self.queue: queue.SimpleQueue[object] = queue.SimpleQueue()
        self._factory = factory
        self._app: CaptureAppLike | None = None
        self._state = "none"
        self._arm_state: Any = None
        self._link_status: Any = None
        self._camera_status: dict[str, Any] = {}
        self._tee_event: Any = None
        self._tee_watch: Any = None
        self._calibration_status: Any = None
        self._mode: str | None = None
        self._reference_settings: Any = None
        #: The last ``SetTeeWatch`` that this proxy sent and the app clock time until which a
        #: ``TeeEvent`` with other settings is taken as older than it.
        self._tee_watch_sent: tuple[Any, int] | None = None
        #: The last ``SetTeeWatch`` of an earlier session (the main window sets it from the
        #: preference store). The windows start an edit from it; the proxy never sends it.
        self.remembered_tee_watch: Any = None
        self._wall_clock = wall_clock
        self._maybe_armed_until_s: float | None = None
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
    def params(self) -> Any:
        """``CaptureApp.params`` (read only), or None without a session."""
        return None if self._app is None else self._app.params

    @property
    def session(self) -> Any:
        """``CaptureApp.session`` (read only), or None without a session."""
        return None if self._app is None else self._app.session

    @property
    def live_analysis(self) -> bool:
        """True if the app of this session analyses each shot record (``CaptureApp.
        live_analysis``; the option ``--no-live-analysis`` gives False). False without a
        session, and for an app that does not tell it."""
        return bool(getattr(self._app, "live_analysis", False))

    @property
    def arm_state(self) -> Any:
        """The last ``ArmState`` of the session, or None. A window that opens later (the
        page Settings) starts from it: the core sends an ``ArmState`` only on a change."""
        return self._arm_state

    @property
    def link_status(self) -> Any:
        """The last ``LinkStatus`` of the session, or None. The firmware section of the page
        Settings starts from it (the hello record and the port)."""
        return self._link_status

    @property
    def tee_event(self) -> Any:
        """The last ``TeeEvent`` of the session, or None. The core sends one only on a
        change."""
        return self._tee_event

    @property
    def calibration_status(self) -> Any:
        """The last ``CalibrationStatusEvent`` of the session, or None."""
        return self._calibration_status

    @property
    def mode(self) -> str | None:
        """The mode of the session, ``"capture"`` or ``"opengolfsim"`` (design 10.3). None
        without a session."""
        if self._app is None:
            return None
        return self._mode or getattr(self.params, "mode", None) or "capture"

    @property
    def reference_settings(self) -> Any:
        """The ``ReferenceSettings`` of the session, or None without a session."""
        if self._app is None:
            return None
        return self._reference_settings or getattr(self.params, "reference", None)

    @property
    def tee_watch(self) -> Any:
        """The tee watcher settings of this session, or None (the core default: the tee
        watcher is off): the last ``SetTeeWatch`` that the proxy sent to the core, or the
        settings that the core reports in ``TeeEvent.saved_config`` (for example for a session
        that the app opened again; review finding m5)."""
        return self._tee_watch

    def camera_status(self, camera: str) -> Any:
        """The last ``CameraStatus`` of the camera in this session, or None. The setup
        preview starts from it: the core sends a ``CameraStatus`` only on a change."""
        return self._camera_status.get(camera)

    @property
    def maybe_armed_until_s(self) -> float | None:
        """Wall clock time (``time.time()``) until which the strobe can still be armed after
        the end of the last session: the last ``ArmState`` of that session said armed and no
        confirmation of the stop came. None when there is no such arm. It stays in the next
        session until the controller confirms the arm state there (the ``stop`` of the session
        start): an ``ArmState`` with a state other than "stopped" that is not
        ``unconfirmed``. The time can be in the past: compare it with ``wall_clock()``."""
        return self._maybe_armed_until_s

    def wall_clock(self) -> float:
        return self._wall_clock()

    def now_ns(self) -> int:
        """The app clock (design 5.1): the clock of the times in ArmState."""
        app = self._app
        clock = None if app is None else getattr(app, "clock", None)
        if clock is not None:
            return int(clock.now_ns())
        return time.perf_counter_ns()

    def utc_s(self, t_ns: int) -> float:
        """A time of the app clock as UTC seconds since 1970 (as the times of the records)."""
        clock = getattr(self._app, "clock", None)
        utc_us = getattr(clock, "utc_us", None)
        if utc_us is not None:
            return float(utc_us(t_ns)) / 1e6
        return self._wall_clock() - (self.now_ns() - t_ns) / 1e9

    # ------------------------------------------------------------------ start and end

    def start_session(self, params: Any) -> bool:
        """Make the app and start it in a worker thread. False if a session exists."""
        if self._state != "none":
            return False
        self._camera_status = {}
        self._link_status = None
        self._tee_event = None
        self._tee_watch = None
        self._tee_watch_sent = None
        self._calibration_status = None
        self._mode = None
        self._reference_settings = None
        self._state = "starting"
        try:
            app = self._factory(params, [self.queue.put])
        except Exception as exc:  # for example a bad port: show it as a failed start
            log.exception("session factory")
            self.queue.put(AppStarted(False, f"The session did not start: {_error_text(exc)}"))
            return True
        self._app = app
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
        """Give a user command to the core. False (and nothing sent) without a session.

        While the session ends, only Stop, AcknowledgeFault and SetPreview(open=False) go
        to the core."""
        app = self._app
        name = type(command).__name__
        if app is None or self._state not in ("running", "ending"):
            log.info("no session: %s not sent", name)
            return False
        if self._state == "ending" and not _allowed_while_ending(command):
            log.info("the session ends: %s not sent", name)
            return False
        try:
            app.command(command)
        except RuntimeError as exc:  # the session is not started (CaptureApp.command)
            log.info("%s not sent: %s", type(command).__name__, exc)
            return False
        if name == "SetTeeWatch":
            self._tee_watch = command
            self._tee_watch_sent = (command, self.now_ns() + TEE_WATCH_SETTLE_NS)
            self.remembered_tee_watch = command
            try:
                self.events.tee_watch_sent.emit(command)
            except Exception:  # a slot error must not look like a command that failed
                log.exception("UI slot error for tee_watch_sent")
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
                self._forget_session()
        elif isinstance(item, AppEnded):
            self._forget_session()
        elif type(item).__name__ == "ArmState":
            self._arm_state = item
            if _arm_state_known(item):
                self._maybe_armed_until_s = None  # the controller confirmed the arm state
        elif type(item).__name__ == "LinkStatus":
            self._link_status = item
        elif type(item).__name__ == "TeeEvent":
            self._tee_event = item
            self._take_tee_watch(item)
        elif type(item).__name__ == "CalibrationStatusEvent":
            self._calibration_status = item
        elif type(item).__name__ == "ModeChanged":
            self._mode = getattr(item, "mode", None)
        elif type(item).__name__ == "ReferenceSettingsChanged":
            self._reference_settings = getattr(item, "settings", None)
        elif type(item).__name__ == "CameraStatus":
            camera = getattr(item, "camera", None)
            if isinstance(camera, str):
                self._camera_status[camera] = item

    def _take_tee_watch(self, event: object) -> None:
        """The settings that the core reports become the settings of the session, except
        while a ``SetTeeWatch`` of this proxy can still be on its way."""
        value = event_tee_watch(event)
        if value is None:
            return
        sent = self._tee_watch_sent
        if sent is not None and value != sent[0] and self.now_ns() < sent[1]:
            return
        self._tee_watch_sent = None
        self._tee_watch = value

    def _forget_session(self) -> None:
        """The session is gone. If its last ``ArmState`` said armed, keep the time until
        which the strobe can still be armed (no stop was confirmed)."""
        arm = self._arm_state
        if arm is not None and _maybe_armed(arm):
            end_ns = getattr(arm, "arm_end_ns", None)
            left_s = float(FIRMWARE_MAX_ARM_S)
            if end_ns is not None:
                left_s = max(0.0, (end_ns - self.now_ns()) / 1e9)
            self._maybe_armed_until_s = self._wall_clock() + left_s
        self._state = "none"
        self._app = None
        self._arm_state = None
        self._link_status = None
        self._camera_status = {}
        self._tee_event = None
        self._tee_watch = None
        self._tee_watch_sent = None
        self._calibration_status = None
        self._mode = None
        self._reference_settings = None

    def dispatch(self, item: object) -> None:
        name = SIGNAL_FOR_TYPE.get(type(item).__name__)
        if name is None:
            log.debug("ignored output %s", type(item).__name__)
            return
        try:
            getattr(self.events, name).emit(item)
        except Exception:  # a slot error must not stop the drain
            log.exception("UI slot error for %s", type(item).__name__)


def _arm_state_known(arm: Any) -> bool:
    """True for an ``ArmState`` that the controller confirmed.

    A new session starts with ``stop`` (design 9.1): until the controller confirms it, the
    state is "stopped" and ``unconfirmed`` is True. The arm of the last session can still be
    on then, so ``maybe_armed_until_s`` stays until a confirmed state or the end of its time.
    """
    return getattr(arm, "state", "") != "stopped" and not getattr(arm, "unconfirmed", False)


def _maybe_armed(arm: Any) -> bool:
    """True for an ``ArmState`` that says (or cannot exclude) that the strobe is armed."""
    return bool(getattr(arm, "armed", False)) or getattr(arm, "state", "") in ("armed", "bench")


def _allowed_while_ending(command: object) -> bool:
    name = type(command).__name__
    if name in COMMANDS_WHILE_ENDING:
        return True
    return name == "SetPreview" and getattr(command, "open", True) is False


def _error_text(exc: BaseException) -> str:
    text = str(exc)
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__
