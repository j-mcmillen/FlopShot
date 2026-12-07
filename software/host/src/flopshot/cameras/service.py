"""The camera service: one thread for one camera (design sections 5, 6, 7 and 12).

The service opens the camera layer, sets the mode and the controls, reads the frames and
gives each frame to the core through `sink` (for example `core_queue.put`). It also keeps
the recent frames in a ring (ring.py) that the core can query by time window.

Items that the service gives to the sink:
- `Frame`: each frame, as it arrives.
- `FrameExpired`: a trigger-mode frame that stayed in the ring for its time and that the
  core did not take. The core gives it to the storage writer as an orphan frame.
- `CameraEvent`: connected, disconnected, open_failed, mode, controls, error, stopped.

If the camera disconnects, the service tells the core, closes the layer and tries to open
it again each `reconnect_s` (2 s). It keeps running. It never encodes or writes images.

The core changes the mode and the controls with `set_mode` and `set_controls`. These put a
command in the queue of the service; the camera thread applies it.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

from flopshot.cameras.interface import (
    CameraDisconnected,
    CameraError,
    CameraId,
    CameraLayer,
    CameraMode,
    DeviceIdentity,
    Frame,
    RawFrame,
)
from flopshot.cameras.ring import FrameRing, RingLimits

log = logging.getLogger(__name__)

# Time between two attempts to open the camera (design section 12).
RECONNECT_S = 2.0
# Time limit of one read. Short, so that commands and stop() act quickly. The frame time
# does not depend on it: the layer takes the time when the frame arrives.
READ_TIMEOUT_S = 0.1
# Ask the layer this often if the camera is still there: in trigger mode always, in stream
# mode only when no frames arrive.
LIVENESS_S = 2.0
# In stream mode, no frame in this time means that the camera stopped: open it again.
STREAM_SILENCE_S = 5.0

EventKind = Literal[
    "connected", "disconnected", "open_failed", "mode", "controls", "error", "stopped"
]


@dataclass(frozen=True)
class CameraEvent:
    camera: CameraId
    kind: EventKind
    t_ns: int
    text: str
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class FrameExpired:
    """A trigger-mode frame that left the ring without a take: an orphan frame."""

    frame: Frame


ServiceItem = Frame | FrameExpired | CameraEvent
Sink = Callable[[ServiceItem], None]
Clock = Callable[[], int]


@dataclass(frozen=True)
class ServiceConfig:
    mode: CameraMode = "trigger"
    controls: Mapping[str, float] = field(default_factory=dict)
    ring: RingLimits = field(default_factory=RingLimits)
    reconnect_s: float = RECONNECT_S
    read_timeout_s: float = READ_TIMEOUT_S
    liveness_s: float = LIVENESS_S
    stream_silence_s: float = STREAM_SILENCE_S


@dataclass(frozen=True)
class _SetMode:
    mode: CameraMode


@dataclass(frozen=True)
class _SetControls:
    controls: dict[str, float]


class CameraService:
    """One camera in its own thread. start() once, stop() once."""

    def __init__(
        self,
        camera: CameraId,
        layer: CameraLayer,
        sink: Sink,
        config: ServiceConfig | None = None,
        clock: Clock = time.perf_counter_ns,
    ) -> None:
        self.camera = camera
        self.layer = layer
        self.config = config or ServiceConfig()
        if self.config.mode not in ("stream", "trigger"):
            raise ValueError(f"unknown mode {self.config.mode!r}")
        self.ring = FrameRing(self.config.ring)
        self._sink = sink
        self._clock = clock
        self._commands: queue.Queue[_SetMode | _SetControls] = queue.Queue()
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._run, name=f"flopshot-camera-{camera}", daemon=True
        )
        self._lock = threading.Lock()
        # State of the camera thread. The core reads copies through the properties.
        self._mode: CameraMode = self.config.mode
        self._controls: dict[str, float] = dict(self.config.controls)
        self._settings: dict[str, Any] = {}
        self._identity: DeviceIdentity | None = None
        self._connected = False
        self._sequence = 0
        self._last_frame_ns: int | None = None
        self._since_ns = 0  # the camera opened or changed its mode at this time
        self._last_check_ns = 0
        self._next_open_ns = 0
        self._open_failure: str | None = None
        self._read_error: str | None = None
        self._need_settings = False

    # ----- control (any thread) -------------------------------------------------------------

    def start(self) -> None:
        self._thread.start()

    def stop(self, timeout_s: float = 5.0) -> bool:
        """Stop the thread and close the camera. False if the thread did not stop in time."""
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout_s)
        return not self._thread.is_alive()

    @property
    def running(self) -> bool:
        return self._thread.is_alive()

    def set_mode(self, mode: CameraMode) -> None:
        if mode not in ("stream", "trigger"):
            raise ValueError(f"unknown mode {mode!r}")
        self._commands.put(_SetMode(mode))

    def set_controls(self, controls: Mapping[str, float]) -> None:
        self._commands.put(_SetControls(dict(controls)))

    # ----- queries (any thread) -------------------------------------------------------------

    @property
    def connected(self) -> bool:
        with self._lock:
            return self._connected

    @property
    def mode(self) -> CameraMode:
        with self._lock:
            return self._mode

    def settings(self) -> dict[str, Any]:
        """The last camera settings, for settings.cameras.<x> of shot.json (a copy)."""
        with self._lock:
            return dict(self._settings)

    def identity(self) -> DeviceIdentity | None:
        with self._lock:
            return self._identity

    def frames_between(self, t0_ns: int, t1_ns: int) -> list[Frame]:
        return self.ring.between(t0_ns, t1_ns)

    def first_between(self, t0_ns: int, t1_ns: int) -> Frame | None:
        return self.ring.first_between(t0_ns, t1_ns)

    def take(self, sequence: int) -> Frame | None:
        return self.ring.take(sequence)

    def take_first_between(self, t0_ns: int, t1_ns: int) -> Frame | None:
        return self.ring.take_first_between(t0_ns, t1_ns)

    def latest(self) -> Frame | None:
        return self.ring.latest()

    def remove_all(self) -> list[Frame]:
        """Empty the ring. Returns the trigger-mode frames that no one took (orphans).

        For the end of a session or of the app, after stop().
        """
        return self.ring.remove_all()

    # ----- camera thread --------------------------------------------------------------------

    def _run(self) -> None:
        try:
            while not self._stop.is_set():
                self._do_commands()
                if not self.layer.is_open:
                    self._wait_and_open()
                else:
                    self._read_once()
                self._expire()
        except Exception as exc:  # a bug: tell the core, do not die without a word
            log.exception("camera %s: the service stopped after an error", self.camera)
            self._emit("error", f"The camera service stopped after an error: {exc!r}")
        finally:
            self._close_layer()
            self._set_connected(False)
            self._emit("stopped", f"Camera {self.camera.upper()}: the service stopped.")

    def _wait_and_open(self) -> None:
        now = self._clock()
        if now < self._next_open_ns:
            self._stop.wait(min((self._next_open_ns - now) / 1e9, self.config.read_timeout_s))
            return
        self._next_open_ns = now + round(self.config.reconnect_s * 1e9)
        try:
            self.layer.open()
            mode_result = self.layer.set_mode(self._mode)
            controls_result = self.layer.set_controls(self._controls) if self._controls else None
            settings = self.layer.settings()
            identity = self.layer.identity()
        except Exception as exc:
            self._close_layer()
            text = f"{type(exc).__name__}: {exc}"
            if text != self._open_failure:  # report a new reason only, not each attempt
                self._open_failure = text
                self._emit(
                    "open_failed", f"Camera {self.camera.upper()} did not open: {exc}", error=text
                )
            return
        self._open_failure = None
        self._read_error = None
        self._since_ns = self._last_check_ns = self._clock()
        self._need_settings = True
        with self._lock:
            self._settings = settings
            self._identity = identity
            self._connected = True
        self._emit(
            "connected",
            f"Camera {self.camera.upper()} is connected ({self._mode} mode).",
            mode=self._mode,
            settings=settings,
            device=None if identity is None else identity.to_dict(),
            mode_result=mode_result,
            controls_result=controls_result,
        )
        self._check_mode(mode_result)

    def _read_once(self) -> None:
        try:
            raw = self.layer.read(self.config.read_timeout_s)
        except CameraDisconnected as exc:
            self._lost(str(exc))
            return
        except CameraError as exc:
            text = str(exc)
            if text != self._read_error:
                self._read_error = text
                self._emit("error", f"Camera {self.camera.upper()}: {text}", error=text)
            return
        except Exception as exc:
            self._lost(f"read failed: {type(exc).__name__}: {exc}")
            return
        if raw is not None:
            self._deliver(raw)
        self._check_alive()

    def _deliver(self, raw: RawFrame) -> None:
        frame = Frame.from_raw(self.camera, self._sequence, raw)
        self._sequence += 1
        self._last_frame_ns = frame.t_ns
        self._read_error = None
        pushed_out = self.ring.push(frame, trigger_mode=self._mode == "trigger")
        self._send(frame)
        for old in pushed_out:
            self._send(FrameExpired(old))
        if self._need_settings:
            # The format of the frames is known after the first frame.
            self._need_settings = False
            self._refresh_settings()

    def _check_alive(self) -> None:
        """Stream mode: frames show that the camera is there. Trigger mode: ask the layer
        each `liveness_s`, also when frames arrive (a camera that was reset streams)."""
        now = self._clock()
        last = max(self._last_frame_ns or 0, self._since_ns)
        liveness_ns = self.config.liveness_s * 1e9
        if self._mode == "stream":
            if now - last > self.config.stream_silence_s * 1e9:
                self._lost(f"no frame for {self.config.stream_silence_s:g} s in stream mode")
                return
            if now - last < liveness_ns:
                return
        if now - self._last_check_ns < liveness_ns:
            return
        self._last_check_ns = now
        try:
            alive = self.layer.is_alive()
        except Exception as exc:
            alive = False
            log.warning("camera %s: liveness check failed: %s", self.camera, exc)
        if alive is False:
            self._lost("the camera does not answer")

    def _lost(self, reason: str) -> None:
        self._close_layer()
        self._set_connected(False)
        self._next_open_ns = self._clock() + round(self.config.reconnect_s * 1e9)
        self._emit(
            "disconnected",
            f"Camera {self.camera.upper()} is disconnected: {reason}. "
            f"The service tries to connect again each {self.config.reconnect_s:g} s.",
            reason=reason,
        )

    def _do_commands(self) -> None:
        while True:
            try:
                command = self._commands.get_nowait()
            except queue.Empty:
                return
            if isinstance(command, _SetMode):
                with self._lock:
                    self._mode = command.mode
                self._since_ns = self._clock()  # a new stream needs time for its first frame
                if self.layer.is_open:
                    self._apply(
                        "mode", lambda c=command: self.layer.set_mode(c.mode), mode=command.mode
                    )
            else:
                self._controls.update(command.controls)
                if self.layer.is_open:
                    self._apply(
                        "controls",
                        lambda c=command: self.layer.set_controls(c.controls),
                        controls=command.controls,
                    )

    def _apply(self, kind: EventKind, action: Callable[[], dict[str, Any]], **detail: Any) -> None:
        try:
            result = action()
        except CameraDisconnected as exc:
            self._lost(str(exc))
            return
        except Exception as exc:
            text = f"{type(exc).__name__}: {exc}"
            self._emit("error", f"Camera {self.camera.upper()}: {kind} not set: {text}", error=text)
            return
        self._refresh_settings()
        self._emit(kind, f"Camera {self.camera.upper()}: {kind} set.", result=result, **detail)
        if kind == "mode":
            self._check_mode(result)

    def _check_mode(self, result: Any) -> None:
        """An error event if the layer read the mode back and it is not the requested one."""
        if isinstance(result, dict) and result.get("verified") is False:
            self._emit(
                "error",
                f"Camera {self.camera.upper()}: the {result.get('mode')} mode is not confirmed "
                "by the camera.",
                result=result,
            )

    def _refresh_settings(self) -> None:
        try:
            settings = self.layer.settings()
        except Exception as exc:
            log.warning("camera %s: settings not read: %s", self.camera, exc)
            return
        with self._lock:
            self._settings = settings

    def _expire(self) -> None:
        for frame in self.ring.expire(self._clock()):
            self._send(FrameExpired(frame))

    def _close_layer(self) -> None:
        try:
            self.layer.close()
        except Exception as exc:
            log.warning("camera %s: close failed: %s", self.camera, exc)

    def _set_connected(self, value: bool) -> None:
        with self._lock:
            self._connected = value

    def _emit(self, kind: EventKind, text: str, **detail: Any) -> None:
        self._send(CameraEvent(self.camera, kind, self._clock(), text, detail))

    def _send(self, item: ServiceItem) -> None:
        try:
            self._sink(item)
        except Exception:  # the core must not stop the camera thread
            log.exception("camera %s: the sink failed", self.camera)
