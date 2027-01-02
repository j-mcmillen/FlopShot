"""The camera service: one thread for one camera (design sections 5, 6, 7 and 12).

The service opens the camera layer, sets the mode and the controls, reads the frames and
keeps the recent frames in a ring (ring.py) that the core queries by time window. It gives
items to the core through `sink` (for example `core_queue.put`):
- `Frame`: each trigger-mode frame, as it arrives. Stream-mode frames go to the ring only:
  the core gets them with frames_between, first_between, take_first_between, take and
  latest. Set ServiceConfig.stream_frames_to_sink to give them to the sink too.
- `FrameExpired`: a trigger-mode frame that stayed in the ring for its time and that the
  core did not take. The core gives it to the storage writer as an orphan frame.
- `CameraEvent`: connected, disconnected, open_failed, mode, controls, error, stopped.

The time of a frame (`t_ns`) is not the time when it came: the frame clock of the stream mode
gives the end of the exposure, 0 to 25 ms before the arrival, and up to 100 ms more after a loss
(frameclock.py). Thus the checks of this module that ask "do frames come?" use the arrival.

Lost frames: the layer tells the lost frames before each frame (`lost_before`). The service counts
them (`frames_lost` in the settings) and sends one error event, `LOSS_COLLECT_S` after the first
loss, thus one event has all of a burst. The next one comes `LOSS_REPORT_S` later at the earliest.

Wrong sample times: the layer tells it with the state "arrival" of `frame_clock` in its
`frame_state`. The service sends one error event for each open.

The sink contract:
- The camera thread calls the sink. The sink must not block and must not raise. A sink that
  blocks stops the camera thread: then stop() cannot close the camera, and the camera can
  stay in trigger mode. A sink that raises loses the item; the service logs the failure,
  one line each second at most.
- The core must take() each frame that it uses for a shot, also a frame that it got through
  the sink. A trigger-mode frame that it does not take expires later as FrameExpired: the
  storage writer would then write it a second time, as an orphan.
- In stream mode the core takes its frames when the shot record arrives (it has
  camera_trigger_us). The ring keeps stream frames for a short time only (ring.py).
- At the end the core calls stop() (in a `finally` block), then remove_all() for the
  orphans that are still in the ring.

The mode of the service (`mode`, and the mode that the frames are filed with) changes only
when the layer set the mode without an error and did not report it as not confirmed
(verified False). A camera that sends more than `trigger_stream_fps` frames each second in
trigger mode streams: the service sends one error event, and its frames are filed as
stream frames (they do not become orphans). The watch frames of the tee watcher (protocol 3,
issues #53 and #54) trigger the camera up to 20 times each second: the core tells the rate
with `set_trigger_rate`, and the limit is `trigger_stream_fps` plus that rate.

If the camera disconnects, the service tells the core, closes the layer and tries to open
it again each `reconnect_s` (2 s). It keeps running. It never encodes or writes images.
The liveness check of the layer must fail `liveness_failures` (2) times in a row before
the service closes the camera.

The core changes the mode and the controls with `set_mode` and `set_controls`. These put a
command in the queue of the service; the camera thread applies it.
"""

from __future__ import annotations

import copy
import logging
import queue
import threading
import time
from collections import deque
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
from flopshot.cameras.rotation import check_rotation

log = logging.getLogger(__name__)

# Time between two attempts to open the camera (design section 12).
RECONNECT_S = 2.0
# The time for a stop. The open of a camera without frames needs 1.5 s for its first frame, and its
# release then 4.3 s, 5 s at most (capture_lib.CLOSE_LIMIT_S).
STOP_LIMIT_S = 8.0
# Time limit of one read. Short, so that commands and stop() act quickly. The frame time
# does not depend on it: the layer takes the time when the frame arrives.
READ_TIMEOUT_S = 0.1
# Ask the layer this often if the camera is still there: in trigger mode always, in stream
# mode only when no frames arrive.
LIVENESS_S = 2.0
# Liveness checks that must fail in a row before the service closes the camera. One failed
# check can be a short error of the device access.
LIVENESS_FAILURES = 2
# In stream mode, no frame in this time means that the camera stopped: open it again.
STREAM_SILENCE_S = 5.0
# More frames than this in one second of trigger mode: the camera streams. A real trigger
# gives one frame for each shot.
TRIGGER_STREAM_FPS = 5.0
# At most one log line about a failing sink in this time.
SINK_LOG_INTERVAL_S = 1.0

# Lost frames: the event waits for the rest of the burst, and there is at most one in this time.
LOSS_COLLECT_S = 1.0
LOSS_REPORT_S = 60.0
# The layer gives its state that changes with the frames (`frame_state`) this often.
FRAME_STATE_S = 1.0

EventKind = Literal[
    "connected",
    "disconnected",
    "open_failed",
    "mode",
    "controls",
    "rotation",
    "error",
    "stopped",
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
    liveness_failures: int = LIVENESS_FAILURES
    stream_silence_s: float = STREAM_SILENCE_S
    trigger_stream_fps: float = TRIGGER_STREAM_FPS
    # False: stream-mode frames go to the ring only (see the module text).
    stream_frames_to_sink: bool = False


@dataclass(frozen=True)
class _SetMode:
    mode: CameraMode


@dataclass(frozen=True)
class _SetControls:
    controls: dict[str, float]


@dataclass(frozen=True)
class _SetRotation:
    rotation: int
    request: int
    refusal: Callable[[], str]


@dataclass(frozen=True)
class _Reconnect:
    """Open the camera at the next loop, not after the reconnect time (milestone 4)."""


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
        if self.config.liveness_failures < 1 or self.config.trigger_stream_fps <= 0:
            raise ValueError("liveness_failures must be 1 or more, trigger_stream_fps > 0")
        self.ring = FrameRing(self.config.ring)
        self._sink = sink
        self._clock = clock
        self._commands: queue.Queue[_SetMode | _SetControls | _SetRotation | _Reconnect] = (
            queue.Queue()
        )
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._run, name=f"flopshot-camera-{camera}", daemon=True
        )
        self._lock = threading.Lock()
        # State of the camera thread. The core reads copies through the properties.
        self._wanted: CameraMode = self.config.mode  # the mode that the core asked for
        self._mode: CameraMode = self.config.mode  # the mode that the frames are filed with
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
        self._alive_failures = 0
        self._output_reported: str | None = None
        # Lost frames (stream mode): all, those that no event told, and the times of the events.
        self._frames_lost = 0
        self._loss_new = 0
        self._loss_since_ns = 0
        self._loss_reported_ns: int | None = None
        self._late_told = 0  # the frames read too late that the log told, since the open
        self._clock_reported = False  # wrong sample times, since the last open
        self._state_ns = 0  # the last time of `_refresh_frame_state`
        # Trigger-mode guard: the times of the recent trigger-mode frames.
        self._trigger_times: deque[int] = deque()
        self._watch_fps = 0.0  # the watch frames of the controller (set_trigger_rate)
        self._streams_in_trigger = False
        self._stream_warned = False
        # Log limit of a failing sink.
        self._sink_failures = 0
        self._sink_log_at: float | None = None

    # ----- control (any thread) -------------------------------------------------------------

    def start(self) -> None:
        self._thread.start()

    def request_stop(self) -> None:
        """Ask for the stop and do not wait: the cameras can then stop at the same time."""
        self._stop.set()

    def stop(self, timeout_s: float = STOP_LIMIT_S) -> bool:
        """Stop the thread and close the camera. False if the thread did not stop in time: the
        camera is then possibly not released, and the log has an error."""
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout_s)
        if self._thread.is_alive():
            log.error("camera %s: the service did not stop in %.1f s", self.camera, timeout_s)
            return False
        return True

    @property
    def running(self) -> bool:
        return self._thread.is_alive()

    def set_mode(self, mode: CameraMode) -> None:
        if mode not in ("stream", "trigger"):
            raise ValueError(f"unknown mode {mode!r}")
        self._commands.put(_SetMode(mode))

    def set_controls(self, controls: Mapping[str, float]) -> None:
        self._commands.put(_SetControls(dict(controls)))

    def set_rotation(
        self, rotation: int, request: int = 0, refusal: Callable[[], str] = lambda: ""
    ) -> None:
        """Turn the frames by ``rotation`` degrees (0 or 180) from the next frame on. The camera
        does not close. A camera that is not open keeps the value for its next open. Does not
        wait: one ``rotation`` event follows, with ``rotation``, ``request`` and ``reason``
        (empty: done). ``refusal``: asked in the camera thread directly before the change; a text
        is the reason why the rotation must not change."""
        self._commands.put(_SetRotation(check_rotation(rotation), request, refusal))

    def set_trigger_rate(self, hz: float) -> None:
        """The controller triggers the camera up to ``hz`` times each second without a shot
        (the watch frames). The trigger-mode guard permits this rate more. 0: none."""
        if not hz >= 0:
            raise ValueError(f"bad trigger rate {hz!r}")
        self._watch_fps = float(hz)
        if hasattr(self.layer, "trigger_rate_hz"):
            # The frame check of the trigger mode in the OpenCV layer permits this rate too.
            self.layer.trigger_rate_hz = float(hz)

    def reconnect_now(self) -> None:
        """Try to open the camera now (design 12: connect again without a restart of the
        app). No effect while the camera is open."""
        self._commands.put(_Reconnect())

    # ----- queries (any thread) -------------------------------------------------------------

    @property
    def connected(self) -> bool:
        with self._lock:
            return self._connected

    @property
    def mode(self) -> CameraMode:
        """The mode that the camera is in, as far as the service knows."""
        with self._lock:
            return self._mode

    @property
    def wanted_mode(self) -> CameraMode:
        """The mode that the core asked for last (also if the camera did not take it)."""
        with self._lock:
            return self._wanted

    def settings(self) -> dict[str, Any]:
        """The last camera settings, for settings.cameras.<x> of shot.json (a copy, without
        the ranges of the controls)."""
        with self._lock:
            return stored_settings(self._settings)

    def settings_with_ranges(self) -> dict[str, Any]:
        """The last camera settings with `ranges`, if the layer gives it (a copy). For the
        settings window, not for a record."""
        with self._lock:
            return copy.deepcopy(self._settings)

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

    def left_ns(self) -> int | None:
        return self.ring.left_ns()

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
        wanted = self.wanted_mode
        try:
            self.layer.open()
            self._late_told = 0  # the layer counts from its open
            mode_result = self.layer.set_mode(wanted)
            controls_result = self._open_controls()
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
        self._clock_reported = False
        self._alive_failures = 0
        self._since_ns = self._last_check_ns = self._clock()
        self._need_settings = True
        self._reset_guard()
        mode = wanted
        if _not_confirmed(mode_result):
            other: CameraMode = "stream" if wanted == "trigger" else "trigger"
            mode = _reported_mode(settings) or other
        with self._lock:
            self._mode = mode
            self._settings = self._with_loss(settings)
            self._identity = identity
            self._connected = True
        text = f"Camera {self.camera.upper()} is connected ({mode} mode)."
        source = settings.get("device_source") if isinstance(settings, dict) else None
        if source == "order":
            text += (
                " The app took it by the order of the USB cameras: set its serial number or"
                " path in the settings, so that A and B cannot change places."
            )
        self._emit(
            "connected",
            text,
            mode=mode,
            settings=stored_settings(settings),
            device=None if identity is None else identity.to_dict(),
            device_source=source,
            mode_result=mode_result,
            controls_result=controls_result,
        )
        self._check_mode(mode_result)

    def _read_once(self) -> None:
        # A layer with ``read_all`` gives all the frames that wait in one call (issue #675).
        read_all = getattr(self.layer, "read_all", None)
        raws: list[RawFrame]
        try:
            if read_all is not None:
                raws = read_all(self.config.read_timeout_s)
            else:
                raw = self.layer.read(self.config.read_timeout_s)
                raws = [] if raw is None else [raw]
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
        for raw in raws:
            self._deliver(raw)
        self._report_loss()
        self._refresh_frame_state()
        self._check_alive()

    def _report_loss(self) -> None:
        """One error event for the frames that were lost since the last one (module text)."""
        if not self._loss_new:
            return
        now = self._clock()
        last = self._loss_reported_ns
        if now - self._loss_since_ns < LOSS_COLLECT_S * 1e9 or (
            last is not None and now - last < LOSS_REPORT_S * 1e9
        ):
            return
        new, self._loss_new, self._loss_reported_ns = self._loss_new, 0, now
        late = getattr(self.layer, "late", None)
        if late is not None:  # to find the cause: this process, or Windows and the USB
            # The layer counts a late frame some frames before its loss comes here: the next
            # report then tells the rest.
            new_late = min(new, max(0, late - self._late_told))
            self._late_told += new_late
            log.warning(
                "camera %s: %d frames lost, %d of them because the app read the frames too late; "
                "since its open: %d frames lost, %d read too late",
                *(self.camera, new, new_late, self.layer.lost, late),  # type: ignore[attr-defined]
            )
        frames = "1 frame was" if new == 1 else f"{new} frames were"
        self._emit(
            "error",
            f"Camera {self.camera.upper()}: {frames} lost ({self._frames_lost} in this session). "
            "A shot in this time can have a gap. Usual cause: other programs use the processor.",
            what="frames",
            frames_lost=new,
            frames_lost_total=self._frames_lost,
        )

    def _refresh_frame_state(self) -> None:
        """The settings of a record have the measured frame rate and the lost frames of now, not
        of the open."""
        frame_state = getattr(self.layer, "frame_state", None)
        now = self._clock()
        if frame_state is None or now - self._state_ns < FRAME_STATE_S * 1e9:
            return
        self._state_ns = now
        state = frame_state()
        with self._lock:
            self._settings = self._with_loss({**self._settings, **state})
        if state.get("frame_clock") == "arrival" and not self._clock_reported:
            self._clock_reported = True
            self._emit(
                "error",
                f"Camera {self.camera.upper()}: Windows gives wrong times for its frames. The app "
                "uses the time of arrival. A shot possibly has no flash times. If this stays, "
                "use the option --camera-backend dshow.",
                what="frame_clock",
            )

    def _with_loss(self, settings: dict[str, Any]) -> dict[str, Any]:
        """The layer counts from its open, the service from the start of the session."""
        if "frames_lost" in settings:
            settings["frames_lost"] = self._frames_lost
        return settings

    def _deliver(self, raw: RawFrame) -> None:
        frame = Frame.from_raw(self.camera, self._sequence, raw)
        self._sequence += 1
        self._last_frame_ns = frame.t_ns if frame.arrival_ns is None else frame.arrival_ns
        if frame.lost_before:
            if not self._loss_new:
                self._loss_since_ns = self._last_frame_ns
            self._loss_new += frame.lost_before
            self._frames_lost += frame.lost_before
        self._read_error = None
        trigger = self._mode == "trigger" and not self._streams(frame.t_ns)
        pushed_out = self.ring.push(frame, trigger_mode=trigger)
        if trigger or self.config.stream_frames_to_sink:
            self._send(frame)
        for old in pushed_out:
            self._send(FrameExpired(old))
        if self._need_settings:
            # The format of the frames is known after the first frame.
            self._need_settings = False
            self._refresh_settings()
            self._check_output()

    def _streams(self, t_ns: int) -> bool:
        """The trigger-mode guard: True while the camera streams in trigger mode."""
        times = self._trigger_times
        times.append(t_ns)
        while times[0] <= t_ns - 1_000_000_000:
            times.popleft()
        streams = len(times) > self.config.trigger_stream_fps + self._watch_fps
        if streams and not self._streams_in_trigger:
            # The frames of the last second are not orphans either.
            self.ring.stop_reports(times[0])
            if not self._stream_warned:
                self._stream_warned = True
                self._emit(
                    "error",
                    f"Camera {self.camera.upper()} streams in trigger mode: {len(times)} "
                    "frames in one second. The camera did not take the trigger mode. The "
                    "service files its frames as stream frames (no orphan frames).",
                    frames_in_one_second=len(times),
                )
        self._streams_in_trigger = streams
        return streams

    def _reset_guard(self) -> None:
        self._trigger_times.clear()
        self._streams_in_trigger = False
        self._stream_warned = False

    def _check_output(self) -> None:
        """One error event if the layer says that it did not get the requested output."""
        settings = self.settings()
        if settings.get("output_ok") is not False:
            return
        output, pixels = settings.get("output"), settings.get("pixels")
        key = f"{output}: {pixels}"
        if key == self._output_reported:  # report a new reason only, not each connection
            return
        self._output_reported = key
        self._emit(
            "error",
            f"Camera {self.camera.upper()}: the output {output!r} was requested, but the "
            f"pixels were changed ({pixels}). The frames are not the data as the camera "
            "sent it.",
            output=output,
            pixels=pixels,
            format=settings.get("format"),
        )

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
        except Exception as exc:  # the check itself failed: that does not tell
            alive = None
            log.warning("camera %s: liveness check failed: %s", self.camera, exc)
        if alive is not False:
            self._alive_failures = 0
            return
        self._alive_failures += 1
        if self._alive_failures >= self.config.liveness_failures:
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
                self._change_mode(command.mode)
            elif isinstance(command, _SetRotation):
                self._change_rotation(command)
            elif isinstance(command, _Reconnect):
                self._next_open_ns = 0
                self._open_failure = None  # report the result of this try again
            elif not self.layer.is_open:
                self._controls.update(command.controls)  # the next open sets them
            elif self._apply(
                "controls",
                lambda c=command: self.layer.set_controls(c.controls),
                controls=command.controls,
            ):
                # Keep only controls that the layer took (an unknown name must not stop
                # the next open). A lost camera keeps them: the next open sets them.
                self._controls.update(command.controls)

    def _change_rotation(self, command: _SetRotation) -> None:
        """Between two frames: the frames of the old rotation leave the ring, and the settings
        have the new rotation before the next frame goes out."""
        name = f"Camera {self.camera.upper()}"
        try:
            reason = command.refusal()
            if not reason:
                self.layer.set_rotation(command.rotation)
        except Exception as exc:
            log.warning("camera %s: rotation not set: %s", self.camera, exc)
            reason = f"{type(exc).__name__}: {exc}"
        if not reason:
            for frame in self.ring.remove_all():
                self._send(FrameExpired(frame))
            if self.layer.is_open:
                self._refresh_settings()
                self._need_settings = True  # the turn of a JPEG frame changes its encoding
            with self._lock:
                if self._settings:  # also a camera that is not open now
                    self._settings = {**self._settings, "rotation": command.rotation}
        self._emit(
            "rotation",
            f"{name}: rotation {command.rotation} set."
            if not reason
            else f"{name}: rotation {command.rotation} not set. {reason}",
            rotation=command.rotation,
            request=command.request,
            reason=reason,
        )

    def _change_mode(self, mode: CameraMode) -> None:
        if mode not in getattr(self.layer, "supported_modes", (mode,)):
            # Do not keep this request: the next open would fail.
            text = f"this camera layer has no {mode} mode"
            self._emit(
                "error",
                f"Camera {self.camera.upper()}: mode {mode} not set: {text}. The service "
                f"stays in {self.mode} mode.",
                error=text,
                mode=mode,
            )
            return
        with self._lock:
            self._wanted = mode
            if not self.layer.is_open:
                self._mode = mode  # the next open sets it
                return
        self._since_ns = self._clock()  # a new stream needs time for its first frame
        try:
            result = self.layer.set_mode(mode)
        except CameraDisconnected as exc:
            self._lost(str(exc))
            return
        except Exception as exc:
            # The mode did not change. The layer can know the mode that the camera is in.
            self._refresh_settings()
            self._set_mode_from_layer()
            text = f"{type(exc).__name__}: {exc}"
            self._emit(
                "error",
                f"Camera {self.camera.upper()}: mode {mode} not set: {text}. The service "
                f"stays in {self.mode} mode.",
                error=text,
                mode=mode,
            )
            return
        self._refresh_settings()
        if _not_confirmed(result):
            self._set_mode_from_layer()
        else:
            with self._lock:
                self._mode = mode
            self._reset_guard()
        self._emit(
            "mode",
            f"Camera {self.camera.upper()}: mode {mode} set.",
            result=result,
            mode=mode,
            service_mode=self.mode,
        )
        self._check_mode(result)

    def _set_mode_from_layer(self) -> None:
        """After a failed mode change: the mode that the layer reports, else no change."""
        reported = _reported_mode(self.settings())
        if reported is not None:
            with self._lock:
                self._mode = reported

    def _open_controls(self) -> dict[str, Any] | None:
        """Set the kept controls at the open. Controls that the layer refuses (ValueError:
        for example an unknown name) are forgotten: they must not stop each open."""
        if not self._controls:
            return None
        try:
            return self.layer.set_controls(self._controls)
        except ValueError as exc:
            text = f"{type(exc).__name__}: {exc}"
            self._controls = {}
            self._emit(
                "error",
                f"Camera {self.camera.upper()}: controls not set: {text}. The service forgets "
                "them.",
                error=text,
                what="controls",
            )
            return None

    def _apply(self, kind: EventKind, action: Callable[[], dict[str, Any]], **detail: Any) -> bool:
        """Do ``action``; an event of ``kind`` or an ``error`` event (``what``: kind).
        Returns True if it was done. A lost camera also counts as done: the next open does
        it again."""
        try:
            result = action()
        except CameraDisconnected as exc:
            self._lost(str(exc))
            return True
        except Exception as exc:
            text = f"{type(exc).__name__}: {exc}"
            self._emit(
                "error",
                f"Camera {self.camera.upper()}: {kind} not set: {text}",
                error=text,
                what=kind,
                **detail,
            )
            return False
        self._refresh_settings()
        self._emit(kind, f"Camera {self.camera.upper()}: {kind} set.", result=result, **detail)
        return True

    def _check_mode(self, result: Any) -> None:
        """An error event if the layer read the mode back and it is not the requested one."""
        if _not_confirmed(result):
            self._emit(
                "error",
                f"Camera {self.camera.upper()}: the {result.get('mode')} mode is not confirmed "
                f"by the camera. The service stays in {self.mode} mode.",
                result=result,
            )

    def _refresh_settings(self) -> None:
        try:
            settings = self.layer.settings()
        except Exception as exc:
            log.warning("camera %s: settings not read: %s", self.camera, exc)
            return
        with self._lock:
            self._settings = self._with_loss(settings)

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
            self._sink_failures += 1
            now = time.monotonic()
            if self._sink_log_at is None or now - self._sink_log_at >= SINK_LOG_INTERVAL_S:
                log.exception(
                    "camera %s: the sink failed (%d failure(s) since the last log line)",
                    self.camera,
                    self._sink_failures,
                )
                self._sink_log_at = now
                self._sink_failures = 0


def stored_settings(settings: Mapping[str, Any]) -> dict[str, Any]:
    """The camera settings for a record: a copy without `ranges` (the ranges of the controls
    are for the settings window only, issue #35)."""
    return {name: value for name, value in settings.items() if name != "ranges"}


def _not_confirmed(result: Any) -> bool:
    return isinstance(result, dict) and result.get("verified") is False


def _reported_mode(settings: Mapping[str, Any]) -> CameraMode | None:
    mode = settings.get("mode")
    if mode == "stream":
        return "stream"
    if mode == "trigger":
        return "trigger"
    return None
