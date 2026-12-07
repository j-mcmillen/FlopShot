"""The OpenCV camera layer: a real UVC camera through cv2.VideoCapture (design section 14).

It uses the helpers of the camera probe (issue #26):
- devices.py and assignment.py find the device and its OpenCV index;
- probe/measure.py `apply_mode` requests the mode in the order that each backend needs;
- probe/reader.py `TimedReader` reads in its own thread, with a time limit, and takes the
  time (time.perf_counter_ns) as soon as read() returns;
- probe/trigger.py sets the trigger mode: the UVC control Focus with Auto cleared (camera
  datasheet section 3.1) and sets the stream mode again (Focus Auto);
- windows/dshow.py `DirectShowControls` reads and sets the controls on the device itself.
  CAP_MSMF get() of a control gives its default, not its value (probe/controls.py).

Frames are kept as the camera sends them (shot-record-format.md section 5.4). The layer
asks OpenCV for the raw data (CAP_PROP_CONVERT_RGB 0): JPEG bytes for MJPG, packed bytes
for YUY2 (the layer keeps the Y plane: the camera is monochrome). If OpenCV gives a
converted image instead, the layer makes 8-bit grey from it and says so in the settings
("pixels"). The camera probe tells which case the real cameras give.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from flopshot.cameras.assignment import identity_of
from flopshot.cameras.devices import CameraDevice
from flopshot.cameras.interface import (
    CameraDisconnected,
    CameraError,
    CameraMode,
    DeviceIdentity,
    RawFrame,
)
from flopshot.cameras.opencv_capture import (
    BACKENDS,
    CONTROL_PROPERTIES,
    PROP_AUTO_EXPOSURE,
    PROP_CONVERT_RGB,
    PROP_FORMAT,
    Opener,
    VideoCaptureLike,
    fourcc_code,
    open_capture,
)
from flopshot.cameras.payload import Converted, from_opencv
from flopshot.cameras.probe.controls import DeviceControls, read_opencv_controls
from flopshot.cameras.probe.measure import apply_mode, readback
from flopshot.cameras.probe.modes import Mode
from flopshot.cameras.probe.reader import TimedReader
from flopshot.cameras.probe.trigger import enter_trigger_opencv, restore_stream
from flopshot.cameras.windows.dshow import FLAG_AUTO, FLAG_MANUAL, ControlState

# Set before CAP_MSMF opens a camera: with hardware transforms the open can take seconds.
HW_TRANSFORMS_VARIABLE = "OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS"

# The controls that set_controls accepts: OpenCV name -> DirectShow control name.
SETTABLE_CONTROLS: dict[str, str] = {
    "exposure": "exposure",
    "gain": "gain",
    "brightness": "brightness",
    "contrast": "contrast",
    "saturation": "saturation",
    "hue": "hue",
    "sharpness": "sharpness",
    "gamma": "gamma",
    "backlight": "backlight_compensation",
    "white_balance_temperature": "white_balance",
    "zoom": "zoom",
    "pan": "pan",
    "tilt": "tilt",
    "roll": "roll",
    "iris": "iris",
}

EXPOSURE_UNIT = "log2 s: the value v is 2^v s (DirectShow, Media Foundation)"
NATIVE_FORMATS = ("MJPG", "YUY2", "NV12", "GREY", "Y800")

# Failed reads in a row that mean "disconnected" in stream mode.
STREAM_FAILURES = 5
# In trigger mode a read can fail after a long wait without a trigger: that is normal. A
# failure sooner than this is a "fast" failure.
FAST_FAIL_S = 0.5
# Fast failures in a row that mean "disconnected" in trigger mode, when the device check
# (DirectShow) is not available or says that the camera is gone.
TRIGGER_FAST_FAILURES = 5
# Time to wait for a read that is still in progress when the layer closes.
CLOSE_TIMEOUT_S = 3.0

Output = Literal["raw", "grey", "default"]
Locator = Callable[[], CameraDevice | None]
ControlsFactory = Callable[[CameraDevice], DeviceControls | None]
Clock = Callable[[], int]


@dataclass(frozen=True)
class OpenCvConfig:
    """The mode to request. First values: the camera probe (issue #26) gives the final ones.

    output: "raw" sets CAP_PROP_CONVERT_RGB 0 (the data as the camera sends it); "grey"
    sets CAP_PROP_FORMAT "GREY" (CAP_MSMF only); "default" changes nothing (BGR).
    """

    backend: str = "DSHOW"
    fourcc: str = "YUY2"
    width: int = 1280
    height: int = 800
    fps: float = 10.0
    output: Output = "raw"
    restore_stream_on_close: bool = True

    def __post_init__(self) -> None:
        if self.backend not in BACKENDS:
            raise ValueError(f"unknown backend {self.backend!r}")
        if self.output not in ("raw", "grey", "default"):
            raise ValueError(f"unknown output {self.output!r}")
        fourcc_code(self.fourcc)  # raises for a bad FOURCC

    @property
    def mode(self) -> Mode:
        return Mode(self.fourcc, self.width, self.height, self.fps, "config")


def default_controls_for(device: CameraDevice) -> DeviceControls | None:
    """DirectShow access to the controls of the device, on Windows."""
    from flopshot.cameras.windows import com, dshow

    if not com.is_available() or not device.dshow_path:
        return None
    return dshow.DirectShowControls(device.dshow_path)


class OpenCvCameraLayer:
    """A CameraLayer for one UVC camera. `locate` finds its device at each open()."""

    def __init__(
        self,
        locate: Locator,
        config: OpenCvConfig | None = None,
        *,
        opener: Opener = open_capture,
        controls_for: ControlsFactory = default_controls_for,
        clock: Clock = time.perf_counter_ns,
    ) -> None:
        self.config = config or OpenCvConfig()
        self._locate = locate
        self._opener = opener
        self._controls_for = controls_for
        self._clock = clock
        self._cap: VideoCaptureLike | None = None
        self._reader: TimedReader | None = None
        self._controls: DeviceControls | None = None
        self._identity: DeviceIdentity | None = None
        self._mode: CameraMode = "stream"
        self._trigger_verified: bool | None = None
        self._focus_before: tuple[int, int] | None = None
        self._readback: dict[str, Any] = {}
        self._output_ok: bool | None = None
        self._values: dict[str, Any] = {}
        self._values_source: str | None = None
        self._last: Converted | None = None
        self._issued_ns = 0
        self._failures = 0
        self.abandoned = 0  # captures not released because a read did not end
        self.notes: list[str] = []

    # ----- open and close -------------------------------------------------------------------

    @property
    def is_open(self) -> bool:
        return self._cap is not None

    def open(self) -> None:
        if self._cap is not None:
            return
        backend = self.config.backend
        device = self._locate()
        if device is None:
            raise CameraError("the camera is not connected (no device agrees with the setting)")
        index = device.index_for(backend) if backend != "ANY" else device.dshow_index
        if index is None:
            raise CameraError(f"the camera {device.name!r} has no {backend} index")
        if backend == "MSMF":
            os.environ.setdefault(HW_TRANSFORMS_VARIABLE, "0")
        cap = self._opener(index, BACKENDS[backend])
        try:
            if not cap.isOpened():
                raise CameraError(f"OpenCV {backend} did not open camera index {index}")
            apply_mode(cap, backend, self.config.mode)
            self._output_ok = self._set_output(cap)
            values = readback(cap)
        except Exception:
            cap.release()
            raise
        try:
            controls = self._controls_for(device)
        except Exception as exc:
            controls = None
            self._note(f"no device controls: {type(exc).__name__}: {exc}")
        self._cap, self._controls, self._readback = cap, controls, values
        self._identity = identity_of(device)
        self._reader = TimedReader(cap, self._clock, read_device_time=False)
        self._failures = 0
        self._last = None
        self._mode = "trigger" if self._focus_manual() else "stream"
        self._read_values()

    def _set_output(self, cap: VideoCaptureLike) -> bool | None:
        try:
            if self.config.output == "raw":
                return bool(cap.set(PROP_CONVERT_RGB, 0.0))
            if self.config.output == "grey":
                return bool(cap.set(PROP_FORMAT, float(fourcc_code("GREY"))))
        except Exception as exc:
            self._note(f"output {self.config.output} not set: {exc}")
            return False
        return None

    def close(self) -> None:
        cap = self._cap
        if cap is None:
            return
        try:
            if self.config.restore_stream_on_close and self._mode == "trigger":
                # Never leave a camera in trigger mode (as the probe): then other programs
                # see an image. This also lets a waiting read() end.
                self.set_mode("stream")
        except Exception as exc:
            self._note(f"stream mode not set at close: {exc}")
        finally:
            ended = self._reader.close(CLOSE_TIMEOUT_S) if self._reader is not None else True
            if ended:
                cap.release()
            else:
                # Do not release a capture while read() still runs in the reader thread.
                self.abandoned += 1
                self._note("a read did not end: the capture was not released")
            self._cap = self._reader = self._controls = None
            self._mode = "stream"
            self._trigger_verified = None

    # ----- mode and controls ----------------------------------------------------------------

    def set_mode(self, mode: CameraMode) -> dict[str, Any]:
        if mode not in ("stream", "trigger"):
            raise ValueError(f"unknown mode {mode!r}")
        cap = self._require_open()
        controls = self._controls
        actions: list[dict[str, Any]] = []
        if mode == "trigger":
            focus = self._device_get("focus")
            if focus is not None:
                self._focus_before = focus
            value = focus[0] if focus is not None else None
            try:
                actions.append(enter_trigger_opencv(cap, self.config.backend, value))
            except Exception as exc:
                actions.append({"call": "OpenCV trigger mode", "ok": False, "error": str(exc)})
            if controls is not None and value is not None:
                actions.append(self._device_set("focus", value, FLAG_MANUAL))
            manual = self._focus_manual()
            verified = manual
            self._trigger_verified = manual
        else:
            actions = restore_stream(cap, controls, self._focus_before)
            manual = self._focus_manual()
            verified = None if manual is None else not manual
            self._trigger_verified = None
        self._mode = mode
        self._failures = 0
        self._read_values()
        return {"mode": mode, "actions": actions, "verified": verified}

    def set_controls(self, controls: Mapping[str, float]) -> dict[str, Any]:
        unknown = sorted(set(controls) - set(SETTABLE_CONTROLS))
        if unknown:
            raise ValueError(f"unknown camera controls: {', '.join(unknown)}")
        cap = self._require_open()
        backend = self.config.backend
        results: dict[str, Any] = {}
        for name, value in controls.items():
            result: dict[str, Any] = {"set": value}
            try:
                if name == "exposure" and backend == "DSHOW":
                    # CAP_DSHOW: AUTO_EXPOSURE 0 sets the manual flag (probe/controls.py).
                    result["manual_flag_ok"] = bool(cap.set(PROP_AUTO_EXPOSURE, 0.0))
                result["opencv_ok"] = bool(cap.set(CONTROL_PROPERTIES[name], float(value)))
            except Exception as exc:
                result["opencv_error"] = str(exc)
            result.update(self._verify_control(cap, name, value))
            results[name] = result
        self._read_values()
        return results

    def _verify_control(self, cap: VideoCaptureLike, name: str, value: float) -> dict[str, Any]:
        """Read the control back. Set it on the device if OpenCV did not set it."""
        if self._controls is None:
            if self.config.backend == "MSMF":
                return {"verified": None}  # CAP_MSMF get() gives the default
            try:
                return {"verified": float(cap.get(CONTROL_PROPERTIES[name])) == float(value)}
            except Exception as exc:
                return {"verified": False, "opencv_error": str(exc)}
        device_name = SETTABLE_CONTROLS[name]
        target = round(value)
        out: dict[str, Any] = {}
        state = self._device_get(device_name)
        if state is None or state[0] != target or state[1] & FLAG_AUTO:
            out["device_set"] = self._device_set(device_name, target, FLAG_MANUAL)
            state = self._device_get(device_name)
        if state is None:
            out["verified"] = False
        else:
            out["device"] = {"value": state[0], "auto": bool(state[1] & FLAG_AUTO)}
            out["verified"] = state[0] == target and not state[1] & FLAG_AUTO
        return out

    # ----- frames ---------------------------------------------------------------------------

    def read(self, timeout_s: float) -> RawFrame | None:
        cap = self._require_open()
        reader = self._reader
        assert reader is not None
        start = self._clock()
        if not reader.pending:
            self._issued_ns = start
        event = reader.read(timeout_s)
        if event is None:
            return None
        if event.ok and event.frame is not None:
            self._failures = 0
            width, height = self._size()
            converted = from_opencv(event.frame, width, height, self._native_fourcc())
            self._last = converted
            return RawFrame(
                event.t_ns,
                converted.payload,
                converted.encoding,
                converted.width,
                converted.height,
            )
        self._failed_read(cap, event.t_ns, event.error)
        # A read that fails at once must not make the camera thread loop without a pause.
        remaining = timeout_s - (self._clock() - start) / 1e9
        if remaining > 0:
            time.sleep(remaining)
        return None

    def _failed_read(self, cap: VideoCaptureLike, t_ns: int, error: str | None) -> None:
        if not cap.isOpened():
            raise CameraDisconnected("the OpenCV capture closed")
        fast = (t_ns - self._issued_ns) / 1e9 < FAST_FAIL_S
        if self._mode == "stream":
            self._failures += 1
            if self._failures >= STREAM_FAILURES:
                raise CameraDisconnected(
                    f"{self._failures} reads failed in a row in stream mode"
                    + (f" (last error: {error})" if error else "")
                )
            return
        if not fast:
            self._failures = 0  # a read that waited for a trigger: normal
            return
        self._failures += 1
        if self._failures >= TRIGGER_FAST_FAILURES:
            alive = self.is_alive()
            if alive is True:
                self._failures = 0  # the backend gives failures without a trigger
                return
            raise CameraDisconnected(f"{self._failures} reads failed at once in trigger mode")

    def _size(self) -> tuple[int, int]:
        width, height = self._readback.get("frame_width"), self._readback.get("frame_height")
        if isinstance(width, float) and isinstance(height, float) and width > 0 and height > 0:
            return int(width), int(height)
        return self.config.width, self.config.height

    def _native_fourcc(self) -> str | None:
        value = self._readback.get("fourcc")
        if isinstance(value, str) and value.upper() in NATIVE_FORMATS:
            return value.upper()
        return None

    # ----- settings and identity ------------------------------------------------------------

    def settings(self) -> dict[str, Any]:
        width, height = self._size()
        last = self._last
        settings: dict[str, Any] = {
            "mode": self._mode,
            "width": last.width if last else width,
            "height": last.height if last else height,
            "format": (last.format if last else None) or self._native_fourcc(),
            "encoding": last.encoding if last else None,
            "pixels": last.pixels if last else None,
            "exposure": None,
            "gain": None,
            "exposure_unit": EXPOSURE_UNIT,
            "backend": self.config.backend,
            "requested": self.config.mode.label,
            "fps": self._readback.get("fps"),
            "output": self.config.output,
            "output_ok": self._output_ok,
            "trigger_verified": self._trigger_verified,
            "controls_source": self._values_source,
        }
        if last is not None and last.note:
            settings["frame_note"] = last.note
        for name, value in self._values.items():
            settings[name] = value
        return settings

    def identity(self) -> DeviceIdentity | None:
        return self._identity

    def is_alive(self) -> bool | None:
        """Ask the device for its Focus control (DirectShow). None if there is no access.

        False also when a camera in verified trigger mode is back in stream mode (Focus
        Auto): the camera was reset, for example by a USB reset. The service then opens it
        again and sets the mode again.
        """
        if self._cap is None:
            return False
        if self._controls is None:
            return None if self._cap.isOpened() else False
        try:
            _, flags = self._controls.get("focus")
        except Exception:
            return False
        if self._mode == "trigger" and self._trigger_verified and flags & FLAG_AUTO:
            self._note("the camera left the trigger mode by itself")
            return False
        return True

    # ----- inside ---------------------------------------------------------------------------

    def _require_open(self) -> VideoCaptureLike:
        if self._cap is None:
            raise CameraError("the camera is not open")
        return self._cap

    def _device_get(self, name: str) -> tuple[int, int] | None:
        if self._controls is None:
            return None
        try:
            return self._controls.get(name)
        except Exception as exc:
            self._note(f"device get {name}: {exc}")
            return None

    def _device_set(self, name: str, value: int, flags: int) -> dict[str, Any]:
        action: dict[str, Any] = {"call": f"device Set({name}, {value}, flags {flags})"}
        assert self._controls is not None
        try:
            self._controls.set(name, value, flags)
            action["ok"] = True
        except Exception as exc:
            action["ok"] = False
            action["error"] = str(exc)
        return action

    def _focus_manual(self) -> bool | None:
        focus = self._device_get("focus")
        return None if focus is None else not focus[1] & FLAG_AUTO

    def _read_values(self) -> None:
        """Read the controls for settings(): from the device, else from OpenCV (not MSMF)."""
        values: dict[str, Any] = {}
        source: str | None = None
        if self._controls is not None:
            try:
                states: dict[str, ControlState] = self._controls.read_all()
                source = "device"
                for name, state in states.items():
                    values[name] = state.value
                    if name in ("exposure", "focus"):
                        values[f"{name}_auto"] = state.auto
            except Exception as exc:
                self._note(f"device controls not read: {exc}")
        if source is None and self._cap is not None and self.config.backend != "MSMF":
            source = "opencv"
            values = dict(read_opencv_controls(self._cap))
        self._values, self._values_source = values, source

    def _note(self, text: str) -> None:
        self.notes = [*self.notes[-19:], text]
