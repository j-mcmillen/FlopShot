"""The OpenCV camera layer: a real UVC camera through cv2.VideoCapture (design section 14).

The app uses it for the trigger mode. In stream mode the Media Foundation reader is the default
(mf_layer.py, issue #603), and this layer is the fallback and a selection of the user (backend.py).

It uses the helpers of the camera probe (issue #26):
- devices.py and assignment.py find the device and its OpenCV index;
- models.py gives the meaning of the Focus flag for the camera model (USB VID:PID): which
  flag (Auto or Manual) is the stream mode and which is the trigger mode. A camera of an
  unknown model does not open, unless the setting `stream_focus` gives the meaning;
- probe/measure.py `apply_mode` requests the mode in the order that each backend needs;
- probe/reader.py `TimedReader` reads in its own thread, with a time limit, and takes the
  time (time.perf_counter_ns) as soon as read() returns;
- probe/trigger.py sets the trigger flag and the stream flag of the model;
- windows/dshow.py `DirectShowControls` reads and sets the controls on the device itself.
  CAP_MSMF get() of a control gives its default, not its value (probe/controls.py).

The OpenCV backend is CAP_DSHOW on Windows. On 11 December 2026 CAP_MSMF gave no frames from the
cameras of the owner (0C45:636D): its error 0xC00D3EA3 means that another program had the camera.
It is not a fault of Media Foundation (30 December 2026). CAP_MSMF stays available with an
explicit config (backend "MSMF").

What each backend gives (OpenCV 5.1.0, also 4.x):
- CAP_DSHOW does not give the data as the camera sends it. Its sample grabber asks
  DirectShow for RGB24 for each format except Y800, Y8, GREY, Y16 and NV12 (cap_dshow.cpp);
  NV12 OpenCV converts itself. Thus an MJPG frame is decoded and a YUY2 frame is converted
  to BGR before the layer gets it. CAP_PROP_CONVERT_RGB 0 acts on Y16 only, but set()
  returns True. The conversion of a YUY2 frame changes the pixels (BT.601: Y 0 to 16 gives 0,
  235 to 255 gives 255). An MJPG frame has the losses of its JPEG compression, but DirectShow
  does not expand 16..235 for it: its levels are those of cv2.imdecode minus about 1
  (30 December 2026). The
  layer makes 8-bit grey from the BGR image (the green channel if the three channels are
  equal, else BGR to grey) and records the change in the settings ("pixels"). Use CAP_DSHOW
  with output "default".
- CAP_DSHOW does not wait for ever when no frame comes: after its read time limit (1 s,
  measured on the 0C45:636D cameras in trigger mode) read() gives True and an empty frame
  (all pixels 0). The layer does not give such a frame: it counts as a failed read. A
  frame is empty only if it has all pixels 0 AND its read took at least 0.8 s
  (probe/reader.py `is_empty_read`). A fast frame with all pixels 0 is a real dark frame
  (a dark scene: DirectShow gives 0 for Y 0 to 16): the layer gives it like each frame.
- CAP_MSMF with CAP_PROP_CONVERT_RGB 0 (backend "MSMF", output "raw") gives the native data
  as one row of bytes: the JPEG bytes for MJPG, the packed bytes for YUY2 (the layer keeps
  the Y plane: the camera is monochrome). CAP_MSMF cannot select the native FOURCC: it takes
  the native media type nearest in size, then nearest in frame rate, and the first type of
  the camera on a tie (cap_msmf.cpp). The layer finds the format from the data and records
  it in the settings ("format").
- The layer checks the first frame after each open. If output "raw" was requested and the
  pixels were changed, the settings have "output_ok" False, and the camera service sends
  one error event.

Rotation: the setting `rotation` (0 or 180 degrees) turns each frame directly after the
layer made it (rotation.py). Thus the preview, the records, the tee watcher and the
analysis get the same frame. A turn by 180 degrees of a grey frame is lossless. The
settings record the rotation ("rotation").

Stream mode with a high frame rate (`OpenCvConfig.for_mode("stream")`, issue #532): the reader
thread reads all the time and keeps up to `read_ahead` frames for the camera thread. DirectShow
keeps only the newest frame, thus a read that starts late loses the frames before it. A change of
the mode or of the controls stops this reading first.

Trigger mode (`set_mode("trigger")`): the layer sets the trigger flag of the model with the
device call (DirectShowControls) when it has device access, else through OpenCV. Then it
reads Focus back AND checks that the frames stop: it reads for `trigger_check_s` and counts
the frames after a short settle time. More than TRIGGER_STREAM_FPS plus
`trigger_rate_hz` (the watch frames, set by the camera service) frames each second means
that the camera did not take the trigger mode: then the layer sets the stream flag again
and reports "verified" False. Measured on the 0C45:636D cameras (11 December 2026): in
MJPG 1280x800 at 120 fps the frames often went on with Focus Auto (through OpenCV they
stopped in 1 of 13 tries, with the device call alone in 6 of 7); in YUY2 1280x800 10 fps
(the default mode) they stopped in each try (probe/trigger.py). The frames that the check
reads are not lost: read() gives them later, with their own times (a real trigger can come
during the check). The check makes set_mode("trigger") take about 1.4 s.

Close: the layer sets the stream mode again whenever Focus does not have the confirmed
stream flag of the model (also after a failed change to the stream mode). If the program
ends without close(), an atexit hook sets the stream flag on each open camera through
DirectShowControls.

Two cameras on one USB controller: when another layer of this program is open and this
camera does not open, or opens but does not take its mode (frame size -1), the error names
the probable cause (the USB bandwidth) and what to do (`USB_BANDWIDTH_TEXT`).
"""

from __future__ import annotations

import atexit
import logging
import os
import time
import weakref
from collections import deque
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from typing import Any, Literal, Protocol

from flopshot.cameras import HW_TRANSFORMS_VARIABLE
from flopshot.cameras.assignment import identity_of
from flopshot.cameras.devices import CameraDevice
from flopshot.cameras.interface import (
    CameraDisconnected,
    CameraError,
    CameraMode,
    DeviceIdentity,
    RawFrame,
)
from flopshot.cameras.models import (
    FocusMeaning,
    flag_name,
    focus_meaning_for,
    meaning_from_stream_focus,
    unknown_model_text,
    usb_id_text,
)
from flopshot.cameras.opencv_capture import (
    BACKENDS,
    CONTROL_PROPERTIES,
    PROP_AUTO_EXPOSURE,
    PROP_CONVERT_RGB,
    Opener,
    VideoCaptureLike,
    default_backend,
    fourcc_code,
    open_capture,
)
from flopshot.cameras.payload import PIXELS_UNCHANGED, Converted, from_opencv
from flopshot.cameras.probe.controls import DeviceControls, read_opencv_controls
from flopshot.cameras.probe.measure import apply_mode, readback
from flopshot.cameras.probe.modes import Mode
from flopshot.cameras.probe.reader import FrameEvent, TimedReader, is_empty_read
from flopshot.cameras.probe.trigger import enter_trigger_opencv, restore_stream
from flopshot.cameras.rotation import check_rotation, rotate_converted
from flopshot.cameras.windows.dshow import FLAG_AUTO, FLAG_MANUAL, ControlState

log = logging.getLogger(__name__)

EMPTY_FRAME_TEXT = (
    "an empty frame (all pixels 0 after a read of 0.8 s or more): the read time limit of DirectShow"
)

# The trigger-mode check (module text): read for this time after the change of the flag.
TRIGGER_CHECK_S = 1.2
# Frames that come in this first part of the check can be on their way already: not counted.
TRIGGER_SETTLE_S = 0.2
# More frames than this each second (plus the trigger rate of the watch frames) in the check:
# the camera did not take the trigger mode. As the guard of the camera service.
TRIGGER_STREAM_FPS = 5.0

USB_BANDWIDTH_TEXT = (
    "Probable cause: the USB bandwidth. Another camera of this program is open, and two "
    "cameras on one USB host controller do not have the bandwidth for the larger modes "
    "(measured with two 0C45:636D cameras on one controller: only MJPG 640x400 at 120 fps "
    "and smaller modes work for both; 1280x800 does not). Connect the cameras to separate "
    "USB host controllers (not only separate ports of one hub or controller), or use a "
    "smaller mode. Run flopshot-camera-probe to see which modes work for both cameras."
)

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
# The same map in the other direction: DirectShow control name -> OpenCV name.
CONTROL_OF_DEVICE = {device: name for name, device in SETTABLE_CONTROLS.items()}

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
# Time to wait for a read ahead that is still in progress before a change of the controls.
PAUSE_TIMEOUT_S = 0.5

# The format and the frame rate for each camera mode (issue #532), for ``OpenCvConfig.for_mode``.
# Trigger mode: YUY2 at 10 fps is the only 1280x800 mode in which the frames always stopped with
# the trigger flag (module text), and its frames have no JPEG losses. Stream mode: each flash must
# be in a frame, thus the camera must expose almost all the time. The 0C45:636D cameras do this
# only in MJPG: with 60 fps asked they give a frame each 8 ms (28 December 2026; YUY2 at 10 fps
# gave a frame each 106 ms, and the watch flashes of 40 us were almost never in an exposure).
MODE_FORMATS: dict[CameraMode, tuple[str, float]] = {
    "trigger": ("YUY2", 10.0),
    "stream": ("MJPG", 60.0),
}
# Stream mode: the reader thread reads this many frames before the camera thread takes them.
# DirectShow keeps only the newest frame. Without this reserve, each delay of the camera thread
# that is longer than one frame period (8 ms) loses a frame. 8 frames are 64 ms and 25 MB.
STREAM_READ_AHEAD = 8

Output = Literal["raw", "default"]
Locator = Callable[[], CameraDevice | None]
ControlsFactory = Callable[[CameraDevice], DeviceControls | None]
Clock = Callable[[], int]


@dataclass(frozen=True)
class OpenCvConfig:
    """The mode to request. The camera probe (issue #26) gives the final values.

    backend: default "DSHOW" on Windows ("ANY" on other systems). "DSHOW" converts YUY2 and
    MJPG frames to BGR (see the module text): use it with output "default". "MSMF" gives
    the data as the camera sends it, with output "raw"; give it only explicitly.

    fourcc: the native format to request. CAP_DSHOW selects it. CAP_MSMF cannot: it takes
    the native media type nearest in size, then in frame rate (on a tie the first type of
    the camera). The settings record the format that the camera sent.

    output: "raw" sets CAP_PROP_CONVERT_RGB 0 (the data as the camera sends it, CAP_MSMF
    only); "default" changes nothing (BGR, the layer makes grey from it and records the
    change). None: "raw" for MSMF, else "default".

    stream_focus: "auto" or "manual", the flag of the UVC control Focus that gives the
    stream mode, for a camera of an unknown model only. None: the table of the camera
    models (models.py). For a known model a value that differs from the table is refused
    (CameraError at open); an equal value is accepted.

    rotation: 0 or 180. The layer turns each frame by this angle (rotation.py).

    trigger_check_s: the time of the frame check after the change to the trigger mode
    (module text). 0: no frame check (the Focus read-back only).

    read_ahead: in stream mode, the reader thread keeps up to this many frames for the camera
    thread (`STREAM_READ_AHEAD`). 0: it reads only on request. Never used in trigger mode.

    The default format is that of the trigger mode. For the cameras of a session, use
    ``for_mode``.
    """

    backend: str = field(default_factory=default_backend)
    fourcc: str = "YUY2"
    width: int = 1280
    height: int = 800
    fps: float = 10.0
    output: Output | None = None
    restore_stream_on_close: bool = True
    stream_focus: str | None = None
    rotation: int = 0
    trigger_check_s: float = TRIGGER_CHECK_S
    read_ahead: int = 0

    @classmethod
    def for_mode(
        cls, mode: CameraMode, *, stream_focus: str | None = None, rotation: int = 0
    ) -> OpenCvConfig:
        """The config of a session camera: the format and the frame rate that ``mode`` needs
        (``MODE_FORMATS``)."""
        fourcc, fps = MODE_FORMATS[mode]
        return cls(
            fourcc=fourcc,
            fps=fps,
            stream_focus=stream_focus,
            rotation=rotation,
            read_ahead=STREAM_READ_AHEAD if mode == "stream" else 0,
        )

    def __post_init__(self) -> None:
        if self.backend not in BACKENDS:
            raise ValueError(f"unknown backend {self.backend!r}")
        if self.output is None:
            object.__setattr__(self, "output", "raw" if self.backend == "MSMF" else "default")
        if self.output not in ("raw", "default"):
            raise ValueError(f"unknown output {self.output!r}")
        fourcc_code(self.fourcc)  # raises for a bad FOURCC
        if self.stream_focus is not None:
            meaning_from_stream_focus(self.stream_focus)  # raises for a bad value
        object.__setattr__(self, "rotation", check_rotation(self.rotation))
        if not self.trigger_check_s >= 0:
            raise ValueError(f"trigger_check_s must be 0 or more, not {self.trigger_check_s!r}")
        if self.read_ahead < 0:
            raise ValueError(f"read_ahead must be 0 or more, not {self.read_ahead!r}")

    @property
    def mode(self) -> Mode:
        return Mode(self.fourcc, self.width, self.height, self.fps, "config")


def _no_size(values: Mapping[str, Any]) -> bool:
    """True if the read-back frame size is not a size (the stream did not start)."""
    sizes = (values.get("frame_width"), values.get("frame_height"))
    return any(isinstance(v, float) and v <= 0 for v in sizes)


def default_controls_for(device: CameraDevice) -> DeviceControls | None:
    """DirectShow access to the controls of the device, on Windows."""
    from flopshot.cameras.windows import com, dshow

    if not com.is_available() or not device.dshow_path:
        return None
    return dshow.DirectShowControls(device.dshow_path)


class _OpenLayer(Protocol):
    def restore_stream_flag(self) -> bool: ...


# The layers that are open now, for the atexit hook: also those of mf_layer.py.
_open_layers: weakref.WeakSet[_OpenLayer] = weakref.WeakSet()


def layer_opened(layer: _OpenLayer) -> None:
    _open_layers.add(layer)


def layer_closed(layer: _OpenLayer) -> None:
    _open_layers.discard(layer)


def other_layers_open(layer: _OpenLayer) -> bool:
    return any(other is not layer for other in _open_layers)


def restore_open_layers() -> int:
    """Set the stream flag of the model (stream mode) on each camera that is still open.

    Returns the count. For the end of the program without close() (atexit). It uses the
    device controls (DirectShowControls) only, not OpenCV. It does not close the captures.
    """
    count = 0
    for layer in list(_open_layers):
        if layer.restore_stream_flag():
            count += 1
    return count


atexit.register(restore_open_layers)


def usable_range(state: ControlState) -> tuple[int, int] | None:
    """The range of a device control for the settings window, or None.

    A range that does not contain the value of the control is not used: the window would show
    a wrong value and block an edit. If the value is not known, the range stays.
    """
    lo, hi, value = state.minimum, state.maximum, state.value
    if lo is None or hi is None:
        return None
    if lo > hi or (value is not None and not lo <= value <= hi):
        log.debug("%s: the range %s to %s is not used, the value is %s", state.name, lo, hi, value)
        return None
    return lo, hi


class OpenCvCameraLayer:
    """A CameraLayer for one UVC camera. `locate` finds its device at each open().

    If `locate` has an attribute `source` after the call (CameraLocator has), the settings
    record it as "device_source": "setting" or "order" (the order fallback).
    """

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
        # The meaning of the Focus flag of the open camera (models.py). Kept after close().
        self._meaning: FocusMeaning | None = None
        self._usb_id: str | None = None
        self.empty_frames = 0  # empty frames of the DirectShow read time limit (module text)
        self._readback: dict[str, Any] = {}
        self._output_set: bool | None = None
        self._output_ok: bool | None = None
        self._device_source: str | None = None
        self._values: dict[str, Any] = {}
        self._values_source: str | None = None
        self._ranges: dict[str, tuple[int, int]] = {}  # by OpenCV name
        self._last: Converted | None = None
        self._failures = 0
        self.abandoned = 0  # captures left to the reader thread because a read did not end
        self.notes: list[str] = []
        # The trigger rate of the watch frames (the camera service sets it): the frame check
        # of the trigger mode permits it (module text).
        self.trigger_rate_hz = 0.0
        # Frames that the trigger-mode check read: read() gives them first.
        self._held: deque[FrameEvent] = deque()

    # ----- open and close -------------------------------------------------------------------

    @property
    def is_open(self) -> bool:
        return self._cap is not None

    def open(self) -> None:
        if self._cap is not None:
            return
        backend = self.config.backend
        device = self._locate()
        source = getattr(self._locate, "source", None)
        if device is None:
            raise CameraError("the camera is not connected (no device agrees with the setting)")
        try:
            meaning = focus_meaning_for(device.vid_pid, self.config.stream_focus)
        except ValueError as exc:  # a setting that differs from the table of the model
            raise CameraError(str(exc)) from exc
        if meaning is None:
            # Do not guess the meaning of the Focus flag: a wrong guess sets the trigger
            # mode, and the camera gives no frames (models.py).
            raise CameraError(unknown_model_text(device.vid_pid, device.name))
        index = device.index_for(backend) if backend != "ANY" else device.dshow_index
        if index is None:
            raise CameraError(f"the camera {device.name!r} has no {backend} index")
        if backend == "MSMF":
            # This has an effect only if the variable was set before cv2 loaded:
            # opencv-python links the C runtime statically and copies the environment when
            # it loads, and this module imports cv2. The entry point of the program must call
            # flopshot.cameras.prepare_environment() before any import of cv2.
            if HW_TRANSFORMS_VARIABLE not in os.environ:
                self._note(
                    f"{HW_TRANSFORMS_VARIABLE} was not set before OpenCV loaded: the MSMF "
                    "open can take seconds (call flopshot.cameras.prepare_environment())"
                )
            os.environ.setdefault(HW_TRANSFORMS_VARIABLE, "0")
        others = other_layers_open(self)
        cap = self._opener(index, BACKENDS[backend])
        try:
            if not cap.isOpened():
                text = f"OpenCV {backend} did not open camera index {index}"
                raise CameraError(f"{text}. {USB_BANDWIDTH_TEXT}" if others else text)
            apply_mode(cap, backend, self.config.mode)
            self._output_set = self._set_output(cap)
            values = readback(cap)
            if others and _no_size(values):
                # Measured: the second camera opens in a small mode, but stops when it
                # changes to a larger mode (its frame size reads -1).
                raise CameraError(
                    f"camera index {index} did not take the mode {self.config.mode.label} "
                    f"(frame size {values.get('frame_width')} x {values.get('frame_height')}). "
                    f"{USB_BANDWIDTH_TEXT}"
                )
        except Exception:
            cap.release()
            raise
        self._output_ok = None  # known after the first frame
        self._device_source = source if isinstance(source, str) else None
        try:
            controls = self._controls_for(device)
        except Exception as exc:
            controls = None
            self._note(f"no device controls: {type(exc).__name__}: {exc}")
        self._cap, self._controls, self._readback = cap, controls, values
        self._meaning, self._usb_id = meaning, usb_id_text(device.vid_pid)
        self._identity = identity_of(device)
        self._reader = TimedReader(cap, self._clock, read_device_time=False)
        self._held.clear()
        self._failures = 0
        self._last = None
        self._mode = "trigger" if self._focus_in_trigger() else "stream"
        self._read_values()
        self._set_read_ahead()
        layer_opened(self)
        note = f"; {meaning.note}" if meaning.note else ""
        self._note(f"camera model {self._usb_id}: {meaning.text()}{note}")

    def _set_output(self, cap: VideoCaptureLike) -> bool | None:
        """The answer of the backend to the output request. Not a proof: see the module text."""
        if self.config.output != "raw":
            return None
        try:
            return bool(cap.set(PROP_CONVERT_RGB, 0.0))
        except Exception as exc:
            self._note(f"output raw not set: {exc}")
            return False

    def close(self) -> None:
        cap = self._cap
        if cap is None:
            return
        layer_closed(self)
        try:
            if self.config.restore_stream_on_close and (
                self._mode == "trigger" or self._focus_in_trigger() is not False
            ):
                # Never leave a camera in trigger mode (as the probe): then other programs
                # see an image. This also lets a waiting read() end. Done whenever Focus does
                # not have the confirmed stream flag, also after a failed change to the
                # stream mode.
                result = self.set_mode("stream")
                if result["verified"] is not True:
                    why = (
                        "no device access"
                        if result["verified"] is None
                        else "Focus does not have the stream flag"
                    )
                    self._note(f"the stream mode at close is not confirmed ({why})")
        except Exception as exc:
            self._note(f"stream mode not set at close: {exc}")
        finally:
            ended = self._reader.close(CLOSE_TIMEOUT_S) if self._reader is not None else True
            if ended:
                cap.release()
            else:
                # Do not release a capture while read() still runs: the reader thread
                # releases it when that read returns.
                self.abandoned += 1
                self._note("a read did not end: the reader thread releases the capture later")
            self._cap = self._reader = self._controls = None
            self._held.clear()
            self._mode = "stream"
            self._trigger_verified = None

    def restore_stream_flag(self) -> bool:
        """Set the stream flag of the model through the device controls only, if Focus does
        not have it.

        For the atexit hook. True if it set the stream flag.
        """
        controls = self._controls
        meaning = self._meaning
        if controls is None or meaning is None or not self.config.restore_stream_on_close:
            return False
        try:
            value, flags = controls.get("focus")
            if meaning.is_stream(flags):
                return False
            if self._focus_before is not None:
                value = self._focus_before[0]
            controls.set("focus", value, meaning.stream_flag)
        except Exception as exc:
            flag = flag_name(meaning.stream_flag)
            self._note(f"Focus {flag} (stream mode) not set at exit: {type(exc).__name__}: {exc}")
            return False
        return True

    # ----- mode and controls ----------------------------------------------------------------

    def _set_read_ahead(self) -> None:
        if self._reader is not None:
            self._reader.read_ahead(self.config.read_ahead if self._mode == "stream" else 0)

    @contextmanager
    def _reader_paused(self) -> Iterator[None]:
        """No read of the reader thread that nobody asked for while the controls change: OpenCV
        does not tell that ``set`` during ``read`` is safe. The frames that it has stay."""
        reader = self._reader
        if reader is not None and self.config.read_ahead:
            reader.read_ahead(0)
            reader.wait_idle(PAUSE_TIMEOUT_S)
        try:
            yield
        finally:
            self._set_read_ahead()

    def set_mode(self, mode: CameraMode) -> dict[str, Any]:
        with self._reader_paused():
            return self._change_mode(mode)

    def _change_mode(self, mode: CameraMode) -> dict[str, Any]:
        if mode not in ("stream", "trigger"):
            raise ValueError(f"unknown mode {mode!r}")
        cap = self._require_open()
        controls = self._controls
        meaning = self._meaning
        assert meaning is not None  # open() sets it
        backend = self.config.backend
        actions: list[dict[str, Any]] = []
        check: dict[str, Any] | None = None
        if mode == "trigger":
            focus = self._device_get("focus")
            if focus is not None:
                self._focus_before = focus
            value = focus[0] if focus is not None else None
            # The device call first: through OpenCV the frames often did not stop (module
            # text). OpenCV only without device access, or if the device call failed.
            device_ok = False
            if controls is not None and value is not None:
                action = self._device_set("focus", value, meaning.trigger_flag)
                actions.append(action)
                device_ok = bool(action["ok"])
            if not device_ok:
                try:
                    actions.append(enter_trigger_opencv(cap, backend, value, meaning))
                except Exception as exc:
                    actions.append({"call": "OpenCV trigger mode", "ok": False, "error": str(exc)})
            in_trigger = self._focus_in_trigger()
            verified = in_trigger
            if in_trigger is not False:
                check = self._frames_stop_check()
                if check["streams"]:
                    verified = False
                    self._note(check["text"])
                    # Not in trigger mode: set the stream flag again (stream mode).
                    actions.extend(
                        restore_stream(cap, controls, self._focus_before, meaning, backend)
                    )
            self._trigger_verified = verified
        else:
            actions = restore_stream(cap, controls, self._focus_before, meaning, backend)
            in_trigger = self._focus_in_trigger()
            verified = None if in_trigger is None else not in_trigger
            if verified is not False:
                self._trigger_verified = None
        if verified is not False:
            # Not confirmed (False): the camera stays in the mode that it was in.
            self._mode = mode
        self._failures = 0
        self._read_values()
        result = {"mode": mode, "actions": actions, "verified": verified, "layer_mode": self._mode}
        if check is not None:
            result["frame_check"] = {k: v for k, v in check.items() if k != "text"}
        return result

    def _frames_stop_check(self) -> dict[str, Any]:
        """After the change to the trigger mode: do the frames stop? (module text)

        Reads for `trigger_check_s`. The frames that it reads stay in `_held`: read() gives
        them later. "streams" True: more frames each second after the settle time than
        TRIGGER_STREAM_FPS plus `trigger_rate_hz`.
        """
        check_s = self.config.trigger_check_s
        out: dict[str, Any] = {"checked": check_s > 0, "streams": False}
        reader = self._reader
        if check_s <= 0 or reader is None:
            return out
        settle_s = min(TRIGGER_SETTLE_S, check_s / 4)
        start = self._clock()
        counted = empty = 0
        while True:
            remaining = check_s - (self._clock() - start) / 1e9
            if remaining <= 0:
                break
            event = reader.read(min(0.25, remaining))
            if event is None:
                continue
            if is_empty_read(event):
                empty += 1
            elif event.ok and event.frame is not None:
                self._held.append(event)
                if (event.t_ns - start) / 1e9 >= settle_s:
                    counted += 1
        window_s = check_s - settle_s
        limit = (TRIGGER_STREAM_FPS + max(self.trigger_rate_hz, 0.0)) * window_s
        streams = counted > limit
        out.update(
            {
                "seconds": check_s,
                "frames_after_settle": counted,
                "limit": round(limit, 2),
                "empty_frames": empty,
                "streams": streams,
                "stopped": counted == 0,
            }
        )
        if streams:
            out["text"] = (
                f"Focus has the trigger flag, but the frames did not stop ({counted} frames in "
                f"{window_s:.1f} s): the camera did not take the trigger mode in the mode "
                f"{self.config.mode.label}; it stays in stream mode. Measured on the 0C45:636D "
                "cameras: in MJPG 1280x800 at 60 and 120 fps the frames often go on."
            )
        return out

    def set_rotation(self, rotation: int) -> None:
        """From the next ``read`` on (module text, "Rotation"). The frames that the reader has in
        its queue are not turned yet: they also get the new rotation."""
        self.config = replace(self.config, rotation=rotation)

    def set_controls(self, controls: Mapping[str, float]) -> dict[str, Any]:
        unknown = sorted(set(controls) - set(SETTABLE_CONTROLS))
        if unknown:
            raise ValueError(f"unknown camera controls: {', '.join(unknown)}")
        with self._reader_paused():
            return self._change_controls(controls)

    def _change_controls(self, controls: Mapping[str, float]) -> dict[str, Any]:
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
        if self._held:
            # Frames that the trigger-mode check read (set_mode).
            self._failures = 0
            return self._frame_of(self._held.popleft())
        start = self._clock()
        event = reader.read(timeout_s)
        if event is None:
            return None
        error = event.error
        if self.config.backend == "DSHOW" and is_empty_read(event):
            # Not a frame of the camera: the read time limit of DirectShow (module text).
            # A fast frame with all pixels 0 is a dark frame: it goes on below.
            self.empty_frames += 1
            error = EMPTY_FRAME_TEXT
        elif event.ok and event.frame is not None:
            self._failures = 0
            return self._frame_of(event)
        fast = event.read_ns is None or event.read_ns / 1e9 < FAST_FAIL_S
        self._failed_read(cap, fast, error)
        if fast:
            # A read that fails at once must not make the camera thread loop without a
            # pause. After a slow failure the time limit is used up already.
            remaining = timeout_s - (self._clock() - start) / 1e9
            if remaining > 0:
                time.sleep(remaining)
        return None

    def _frame_of(self, event: FrameEvent) -> RawFrame:
        assert event.frame is not None
        width, height = self._size()
        converter = "DirectShow" if self.config.backend == "DSHOW" else "OpenCV"
        # The one place of the rotation: directly after the frame is made. from_opencv turns a
        # grey frame in the copy that makes it (one copy for each frame, issue #368); a JPEG
        # frame (raw MJPG) is turned by rotate_converted, which decodes it first.
        rotation = self.config.rotation
        converted = from_opencv(
            event.frame, width, height, self._native_fourcc(), converter, rotation
        )
        if self._last is None:
            self._check_output(converted)
        if converted.encoding != "png-gray8":
            converted = rotate_converted(converted, rotation)
        self._last = converted
        return RawFrame(
            event.t_ns,
            converted.payload,
            converted.encoding,
            converted.width,
            converted.height,
        )

    def _check_output(self, first: Converted) -> None:
        """The first frame after the open shows if the raw output works (module text)."""
        if self.config.output != "raw":
            return
        self._output_ok = first.pixels == PIXELS_UNCHANGED
        if not self._output_ok:
            self._note(f"output raw was requested, but the pixels were changed: {first.pixels}")

    def _failed_read(self, cap: VideoCaptureLike, fast: bool, error: str | None) -> None:
        if not cap.isOpened():
            raise CameraDisconnected("the OpenCV capture closed")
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
            "frame_note": last.note if last else None,
            "exposure": None,
            "gain": None,
            "exposure_unit": EXPOSURE_UNIT,
            "backend": self.config.backend,
            "requested": self.config.mode.label,
            # What the app asked for (issue #532). ``format``: what the camera sent; ``fps``: what
            # the driver tells, which is not the measured frame rate.
            "requested_format": self.config.fourcc,
            "requested_fps": self.config.fps,
            "fps": self._readback.get("fps"),
            "output": self.config.output,
            "output_set": self._output_set,
            "output_ok": self._output_ok,
            "trigger_verified": self._trigger_verified,
            "controls_source": self._values_source,
            "device_source": self._device_source,
            # The frames of the records are turned by this angle (shot-record-format 5.4).
            "rotation": self.config.rotation,
            "usb_id": self._usb_id,
            "stream_focus": None if self._meaning is None else self._meaning.stream_focus,
            "focus_meaning_source": None if self._meaning is None else self._meaning.source,
        }
        for name, value in self._values.items():
            settings[name] = value
        # For the settings window only: the camera service does not give it to the records.
        settings["ranges"] = {name: list(limits) for name, limits in self._ranges.items()}
        return settings

    def identity(self) -> DeviceIdentity | None:
        return self._identity

    def is_alive(self) -> bool | None:
        """Ask the device for its Focus control (DirectShow). None if there is no access.

        False when the device is not found (DirectShowControls raises LookupError), and
        when a camera in verified trigger mode is back in stream mode (the stream flag): the
        camera was reset, for example by a USB reset. The service then opens it again and
        sets the mode again. Another error of the check (for example "device in use") gives
        None and a note: it does not show that the camera is gone.
        """
        if self._cap is None:
            return False
        if self._controls is None:
            return None if self._cap.isOpened() else False
        try:
            _, flags = self._controls.get("focus")
        except KeyError as exc:  # a LookupError too, but not "device not found"
            self._note(f"liveness check: no Focus control: {exc}")
            return None
        except LookupError:
            return False
        except Exception as exc:
            self._note(f"liveness check: {type(exc).__name__}: {exc}")
            return None
        meaning = self._meaning
        if (
            self._mode == "trigger"
            and self._trigger_verified
            and meaning is not None
            and meaning.is_stream(flags)
        ):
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

    def _focus_in_trigger(self) -> bool | None:
        """True if Focus does not have the stream flag of the model. None if not known."""
        focus = self._device_get("focus")
        if focus is None or self._meaning is None:
            return None
        return not self._meaning.is_stream(focus[1])

    def _read_values(self) -> None:
        """Read the controls for settings(): from the device, else from OpenCV (not MSMF)."""
        values: dict[str, Any] = {}
        ranges: dict[str, tuple[int, int]] = {}
        source: str | None = None
        if self._controls is not None:
            try:
                states: dict[str, ControlState] = self._controls.read_all()
                source = "device"
                for name, state in states.items():
                    values[name] = state.value
                    limits = usable_range(state)
                    if limits is not None:
                        ranges[CONTROL_OF_DEVICE.get(name, name)] = limits
                    if name == "exposure":
                        values["exposure_auto"] = state.auto
                    elif name == "focus":
                        # Not "focus_auto": the meaning of the flag depends on the model.
                        # "focus_flag" is the raw flag, "focus_stream" its meaning.
                        values["focus_flag"] = flag_name(state.flags)
                        meaning = self._meaning
                        values["focus_stream"] = (
                            None if meaning is None else meaning.is_stream(state.flags)
                        )
            except Exception as exc:
                self._note(f"device controls not read: {exc}")
        if source is None and self._cap is not None and self.config.backend != "MSMF":
            source = "opencv"
            values = dict(read_opencv_controls(self._cap))
        self._values, self._values_source, self._ranges = values, source, ranges

    def _note(self, text: str) -> None:
        self.notes = [*self.notes[-19:], text]
