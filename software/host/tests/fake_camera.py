"""A fake camera for the probe tests: an OpenCV-like capture and DirectShow-like controls.

One FakeDevice holds the state of one camera. Its captures (FakeCapture) and its device
controls (FakeControls) share that state, like a real camera with two ways to its controls.
The camera gives frames only with the stream flag of its model (`stream_flag`): Focus Auto
for the U20CAM-9281M (32E4:9281, the default), Focus Manual for the 0C45:636D cameras
(`FakeDevice.model_0c45`). With the other flag (trigger mode) read() gives no frame; with
`empty_frames` it gives an empty frame (all pixels 0) after the wait, as CAP_DSHOW does at
its read time limit (measured on the 0C45:636D cameras, 11 December 2026).

A capture opened with CAP_MSMF behaves like OpenCV 5.1.0 CAP_MSMF (cap_msmf.cpp), a capture
opened with another backend like CAP_DSHOW. See FakeCapture.
"""

from __future__ import annotations

import threading
import time
from typing import Any

import cv2
import numpy as np
import pytest

from flopshot.cameras.opencv_capture import BACKENDS, fourcc_code
from flopshot.cameras.probe import reader as reader_module
from flopshot.cameras.probe.modes import DATASHEET_MODES
from flopshot.cameras.windows.dshow import FLAG_AUTO, FLAG_MANUAL, ControlState

#: The real limit of an empty DirectShow read (probe/reader.py), before the fixture below.
REAL_EMPTY_READ_MIN_S = reader_module.EMPTY_READ_MIN_S
#: The limit in the tests with these fakes: they give their empty frames after a short wait
#: (`trigger_wait_s`, 0.1 or 0.2 s in the tests), and their real frames come fast (10 ms or
#: less at the default speed-up).
TEST_EMPTY_READ_MIN_S = 0.05


@pytest.fixture(autouse=True)
def fast_empty_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    """Autouse in each test module that imports it. The fakes wait less than the real read
    time limit of DirectShow (1 s). A test of the real limit sets REAL_EMPTY_READ_MIN_S."""
    monkeypatch.setattr(reader_module, "EMPTY_READ_MIN_S", TEST_EMPTY_READ_MIN_S)


# name: value, flags, minimum, maximum, step, default
DEFAULT_CONTROLS: dict[str, list[int]] = {
    "brightness": [0, FLAG_MANUAL, -64, 64, 1, 0],
    "contrast": [32, FLAG_MANUAL, 0, 64, 1, 32],
    "gain": [10, FLAG_MANUAL, 0, 100, 1, 0],
    "exposure": [-6, FLAG_AUTO, -13, -1, 1, -6],
    "focus": [1, FLAG_AUTO, 1, 1, 1, 1],
    "low_light_compensation": [1, FLAG_MANUAL, 0, 1, 1, 1],
}

# The native modes of the camera, in the order of its media type list: (FOURCC, w, h, fps).
# Default: the datasheet, MJPG first.
DATASHEET_NATIVE: list[tuple[str, int, int, float]] = [
    (fmt, w, h, float(fps)) for (fmt, w, h), rates in DATASHEET_MODES.items() for fps in rates
]

# CAP_MSMF output formats (CV_CAP_MODE_*) and the subtype of the output media type.
# RGB24 is MFVideoFormat_RGB24 (Data1 = D3DFMT_R8G8B8 = 20), without hardware transforms.
MSMF_OUTPUTS: dict[int, int] = {
    fourcc_code("BGR3"): 20,
    fourcc_code("RGB3"): 20,
    fourcc_code("GREY"): fourcc_code("YUY2"),
    fourcc_code("YUYV"): fourcc_code("YUY2"),
}

PROP_NAMES = {
    cv2.CAP_PROP_BRIGHTNESS: "brightness",
    cv2.CAP_PROP_CONTRAST: "contrast",
    cv2.CAP_PROP_GAIN: "gain",
    cv2.CAP_PROP_EXPOSURE: "exposure",
    cv2.CAP_PROP_FOCUS: "focus",
}


class FakeDevice:
    def __init__(
        self,
        name: str,
        speedup: float = 10.0,
        yuy2_full_fps: float = 10.0,
        native: list[tuple[str, int, int, float]] | None = None,
        stream_flag: int = FLAG_AUTO,
        empty_frames: bool = False,
        trigger_wait_s: float = 1.0,
        dark: bool = False,
    ) -> None:
        self.name = name
        self.speedup = speedup
        self.yuy2_full_fps = yuy2_full_fps
        self.native = list(DATASHEET_NATIVE if native is None else native)
        self.controls = {k: list(v) for k, v in DEFAULT_CONTROLS.items()}
        self.stream_flag = stream_flag
        self.controls["focus"][1] = stream_flag  # the camera starts in stream mode
        self.empty_frames = empty_frames
        self.trigger_wait_s = trigger_wait_s
        # A dark scene: each real frame has all pixels 0 (and comes at the normal rate).
        self.dark = dark
        # Real frames in trigger mode: each call of trigger() lets one frame come.
        self.triggers = 0
        self.streams_in_trigger = False
        self.exposure_works = True
        self.lock = threading.Lock()

    @classmethod
    def model_0c45(cls, name: str = "USB Camera", **kwargs: Any) -> FakeDevice:
        """A 0C45:636D camera: stream mode = Focus Manual; Focus Auto gives empty frames."""
        kwargs.setdefault("empty_frames", True)
        return cls(name, stream_flag=FLAG_MANUAL, **kwargs)

    @property
    def trigger_mode(self) -> bool:
        """True when the Focus flag is not the stream flag: the camera gives no frames.

        `streams_in_trigger`: the camera keeps the trigger flag but its frames go on, as the
        0C45:636D cameras in MJPG 1280x800 at 120 fps (measured 11 December 2026).
        """
        if self.streams_in_trigger:
            return False
        return not self.controls["focus"][1] & self.stream_flag

    def trigger(self) -> None:
        """A trigger signal: in trigger mode the next read gives one frame."""
        with self.lock:
            self.triggers += 1

    def take_trigger(self) -> bool:
        with self.lock:
            if self.triggers > 0:
                self.triggers -= 1
                return True
            return False

    def set(self, name: str, value: int, flags: int) -> None:
        with self.lock:
            entry = self.controls[name]
            if not entry[2] <= value <= entry[3]:
                raise ValueError(f"{name}={value} out of range")
            entry[0], entry[1] = int(value), int(flags)

    def level(self) -> float:
        exposure = self.controls["exposure"][0] if self.exposure_works else -8
        if self.controls["exposure"][1] & FLAG_AUTO:
            exposure = -7
        gain = self.controls["gain"][0]
        return float(np.clip(2000.0 * 2.0**exposure * (1 + gain / 25), 0, 255))

    def state(self) -> dict[str, tuple[int, int]]:
        return {k: (v[0], v[1]) for k, v in self.controls.items()}


class FakeControls:
    """DeviceControls of a FakeDevice."""

    def __init__(self, device: FakeDevice) -> None:
        self.device = device

    def read_all(self) -> dict[str, ControlState]:
        out = {}
        for name, (value, flags, lo, hi, step, default) in self.device.controls.items():
            out[name] = ControlState(name, "fake", value, flags, lo, hi, step, default, 3)
        return out

    def get(self, name: str) -> tuple[int, int]:
        value, flags = self.device.controls[name][:2]
        return value, flags

    def set(self, name: str, value: int, flags: int) -> None:
        self.device.set(name, value, flags)


class FakeCapture:
    """An OpenCV-like capture. read() waits up to 1 s in trigger mode, then fails.

    CAP_DSHOW (msmf=False): get() of a control gives the current value; set(AUTOFOCUS, v)
    and set(AUTO_EXPOSURE, v) change only the flag; FOURCC, size and frame rate are taken
    as they are requested. set(CONVERT_RGB, 0) returns True but the frames stay BGR, as in
    OpenCV 5.1.0: the sample grabber converts YUY2 and MJPG to RGB24 (cap_dshow.cpp).

    CAP_MSMF (msmf=True), like OpenCV 5.1.0 cap_msmf.cpp:
    - get() of a control or of an auto flag gives the default value of the control
      (readComplexProperty returns the GetRange default);
    - set(AUTOFOCUS, v) and set(AUTO_EXPOSURE, v) write the value v, with the auto flag if
      v is not 0; set() of another control writes the value with the manual flag;
    - each change of width, height or frame rate selects the native mode with the nearest
      size, then the nearest frame rate; a tie goes to the first mode of the list;
    - FOURCC and FORMAT select the output format: BGR3, RGB3, GREY or YUYV. Other values
      give False (a native FOURCC such as MJPG or YUY2 too). With CONVERT_RGB 0 each value
      gives True and read() gives the native data as one row of bytes;
    - get(FOURCC) gives the subtype of the output media type: RGB24 (0x14) for BGR3.
    """

    def __init__(self, device: FakeDevice | None, msmf: bool = False) -> None:
        self.device = device
        self.msmf = msmf
        self.opened = device is not None
        self.width, self.height, self.fps = 640, 480, 30.0
        self.fourcc = fourcc_code("MJPG")
        self.output = fourcc_code("BGR3")
        self.convert = True
        self.last_ns: int | None = None
        self.start_ns = time.perf_counter_ns()
        self.fail_on: dict[int, BaseException] = {}
        if msmf and device is not None:
            self._select(640, 480, 30.0)

    def isOpened(self) -> bool:
        return self.opened

    def release(self) -> None:
        self.opened = False

    # ----- CAP_MSMF format selection ---------------------------------------------------------

    def _select(self, width: int, height: int, fps: float) -> None:
        """findBestVideoFormat and VideoIsBetterThan of cap_msmf.cpp."""
        assert self.device is not None
        best: tuple[str, int, int, float] | None = None
        for mode in self.device.native:
            if best is None or self._better(mode, best, width, height, fps):
                best = mode
        assert best is not None, "the fake camera has no native mode"
        fmt, self.width, self.height, self.fps = best
        self.fourcc = fourcc_code(fmt)

    @staticmethod
    def _better(
        this: tuple[str, int, int, float],
        other: tuple[str, int, int, float],
        width: int,
        height: int,
        fps: float,
    ) -> bool:
        this_diff = abs(this[1] - width) + abs(this[2] - height)
        other_diff = abs(other[1] - width) + abs(other[2] - height)
        if this_diff != other_diff:
            return this_diff < other_diff
        if this[1] != other[1]:
            return this[1] > other[1]
        if this[2] != other[2]:
            return this[2] > other[2]
        return abs(this[3] - fps) < abs(other[3] - fps)

    # ----- frames -------------------------------------------------------------------------------

    def effective_fps(self) -> float:
        assert self.device is not None
        fps = self.fps
        if (
            not self.msmf
            and self.fourcc == fourcc_code("YUY2")
            and self.width * self.height > 640 * 480
        ):
            fps = min(fps, self.device.yuy2_full_fps)
        exposure, flags = self.device.controls["exposure"][:2]
        if not flags & FLAG_AUTO:
            fps = min(fps, 1.0 / 2.0**exposure)
        return fps * self.device.speedup

    def read(self) -> tuple[bool, np.ndarray | None]:
        if not self.opened or self.device is None:
            return False, None
        waited = time.perf_counter()
        triggered = False
        while self.device.trigger_mode and not triggered:
            triggered = self.device.take_trigger()
            if triggered:
                break
            if time.perf_counter() - waited > self.device.trigger_wait_s:
                if self.device.empty_frames and not self.msmf:
                    return True, np.zeros((self.height, self.width, 3), dtype=np.uint8)
                return False, None
            time.sleep(0.005)
        period_ns = int(1e9 / self.effective_fps())
        now = time.perf_counter_ns()
        due = now if self.last_ns is None or triggered else self.last_ns + period_ns
        if due > now:
            time.sleep((due - now) / 1e9)
        self.last_ns = max(due, now)
        level = 0 if self.device.dark else int(self.device.level())
        # Frames differ; never all pixels 0, except in a dark scene (`dark`).
        marker = 0 if self.device.dark else 1 + (self.last_ns // 1000) % 251
        if self.msmf:
            return True, self._msmf_frame(level, marker)
        frame = np.full((self.height, self.width, 3), level, dtype=np.uint8)
        frame[0, 0, :] = marker
        return True, frame

    def _msmf_frame(self, level: int, marker: int) -> np.ndarray:
        grey = np.full((self.height, self.width), level, dtype=np.uint8)
        grey[0, 0] = marker
        if not self.convert:
            if self.fourcc == fourcc_code("MJPG"):
                ok, data = cv2.imencode(".jpg", grey)
                assert ok
                return data.reshape(1, -1)
            packed = np.dstack([grey, np.full_like(grey, 128)])  # YUY2 of a grey camera
            return packed.reshape(1, -1)
        if self.output == fourcc_code("GREY"):
            return grey
        if self.output == fourcc_code("YUYV"):
            return np.dstack([grey, np.full_like(grey, 128)])
        return np.dstack([grey] * 3)

    # ----- properties ---------------------------------------------------------------------------

    def get(self, prop: int) -> float:
        if self.device is None:
            return -1.0
        c = self.device.controls
        fourcc = self.fourcc
        if self.msmf and self.convert:
            fourcc = MSMF_OUTPUTS.get(self.output, 0)
        stream = {
            cv2.CAP_PROP_FRAME_WIDTH: self.width,
            cv2.CAP_PROP_FRAME_HEIGHT: self.height,
            cv2.CAP_PROP_FPS: self.fps,
            cv2.CAP_PROP_FOURCC: fourcc,
            cv2.CAP_PROP_CONVERT_RGB: int(self.convert),
        }
        if prop in stream:
            return float(stream[prop])
        if prop == cv2.CAP_PROP_POS_MSEC:
            return -1.0
        if self.msmf:
            name = {
                **PROP_NAMES,
                cv2.CAP_PROP_AUTOFOCUS: "focus",
                cv2.CAP_PROP_AUTO_EXPOSURE: "exposure",
            }.get(prop)
            return -1.0 if name is None else float(c[name][5])
        if prop in PROP_NAMES:
            return float(c[PROP_NAMES[prop]][0])
        if prop == cv2.CAP_PROP_AUTOFOCUS:
            return float(c["focus"][1])
        if prop == cv2.CAP_PROP_AUTO_EXPOSURE:
            return float(c["exposure"][1])
        return -1.0

    def set(self, prop: int, value: float) -> bool:
        if self.device is None:
            return False
        result = self._set_msmf(prop, value) if self.msmf else self._set(prop, value)
        if prop in self.fail_on:
            raise self.fail_on[prop]
        return result

    def _write(self, name: str, value: float, flags: int) -> bool:
        assert self.device is not None
        try:
            self.device.set(name, int(value), flags)
        except ValueError:
            return False
        return True

    def _set_msmf(self, prop: int, value: float) -> bool:
        if prop == cv2.CAP_PROP_FRAME_WIDTH:
            self._select(int(value), self.height, self.fps)
        elif prop == cv2.CAP_PROP_FRAME_HEIGHT:
            self._select(self.width, int(value), self.fps)
        elif prop == cv2.CAP_PROP_FPS:
            self._select(self.width, self.height, float(value))
        elif prop in (cv2.CAP_PROP_FOURCC, cv2.CAP_PROP_FORMAT):
            code = int(value) & 0xFFFFFFFF
            if self.convert and code not in MSMF_OUTPUTS:
                return False
            self.output = code
        elif prop == cv2.CAP_PROP_CONVERT_RGB:
            self.convert = value != 0
            return not self.convert or self.output in MSMF_OUTPUTS
        elif prop in (cv2.CAP_PROP_AUTOFOCUS, cv2.CAP_PROP_AUTO_EXPOSURE):
            name = "focus" if prop == cv2.CAP_PROP_AUTOFOCUS else "exposure"
            return self._write(name, value, FLAG_AUTO if value != 0 else FLAG_MANUAL)
        elif prop in PROP_NAMES:
            return self._write(PROP_NAMES[prop], value, FLAG_MANUAL)
        else:
            return False
        return True

    def _set(self, prop: int, value: float) -> bool:
        assert self.device is not None
        c = self.device.controls
        if prop == cv2.CAP_PROP_FRAME_WIDTH:
            self.width = int(value)
        elif prop == cv2.CAP_PROP_FRAME_HEIGHT:
            self.height = int(value)
        elif prop == cv2.CAP_PROP_FPS:
            self.fps = float(value)
        elif prop == cv2.CAP_PROP_FOURCC:
            self.fourcc = int(value)
        elif prop == cv2.CAP_PROP_CONVERT_RGB:
            self.convert = value != 0  # read() ignores it: the frames stay BGR
        elif prop == cv2.CAP_PROP_AUTOFOCUS:
            flags = FLAG_AUTO if value else FLAG_MANUAL
            self.device.set("focus", c["focus"][0], flags)
        elif prop == cv2.CAP_PROP_AUTO_EXPOSURE:
            flags = FLAG_AUTO if value == 1 else FLAG_MANUAL
            self.device.set("exposure", c["exposure"][0], flags)
        elif prop in PROP_NAMES:
            return self._write(PROP_NAMES[prop], value, FLAG_MANUAL)
        else:
            return False
        return True


class FakeWorld:
    """Maps (backend, index) to devices, like the two Windows enumerations."""

    def __init__(self, mapping: dict[str, dict[int, FakeDevice]]) -> None:
        self.by_api = {BACKENDS[name]: devices for name, devices in mapping.items()}
        self.captures: list[FakeCapture] = []

    def open(self, index: int, api: int) -> Any:
        capture = FakeCapture(self.by_api.get(api, {}).get(index), msmf=api == BACKENDS["MSMF"])
        self.captures.append(capture)
        return capture
