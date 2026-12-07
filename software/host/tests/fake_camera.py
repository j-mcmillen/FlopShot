"""A fake camera for the probe tests: an OpenCV-like capture and DirectShow-like controls.

One FakeDevice holds the state of one camera. Its captures (FakeCapture) and its device
controls (FakeControls) share that state, like a real camera with two ways to its controls.
Trigger mode is the focus flag "manual", as on the U20CAM-9281M: then read() gives no frame.
"""

from __future__ import annotations

import threading
import time
from typing import Any

import cv2
import numpy as np

from flopshot.cameras.opencv_capture import BACKENDS, fourcc_code
from flopshot.cameras.windows.dshow import FLAG_AUTO, FLAG_MANUAL, ControlState

# name: value, flags, minimum, maximum, step, default
DEFAULT_CONTROLS: dict[str, list[int]] = {
    "brightness": [0, FLAG_MANUAL, -64, 64, 1, 0],
    "contrast": [32, FLAG_MANUAL, 0, 64, 1, 32],
    "gain": [10, FLAG_MANUAL, 0, 100, 1, 0],
    "exposure": [-6, FLAG_AUTO, -13, -1, 1, -6],
    "focus": [1, FLAG_AUTO, 1, 1, 1, 1],
    "low_light_compensation": [1, FLAG_MANUAL, 0, 1, 1, 1],
}

PROP_NAMES = {
    cv2.CAP_PROP_BRIGHTNESS: "brightness",
    cv2.CAP_PROP_CONTRAST: "contrast",
    cv2.CAP_PROP_GAIN: "gain",
    cv2.CAP_PROP_EXPOSURE: "exposure",
    cv2.CAP_PROP_FOCUS: "focus",
}


class FakeDevice:
    def __init__(self, name: str, speedup: float = 10.0, yuy2_full_fps: float = 10.0) -> None:
        self.name = name
        self.speedup = speedup
        self.yuy2_full_fps = yuy2_full_fps
        self.controls = {k: list(v) for k, v in DEFAULT_CONTROLS.items()}
        self.exposure_works = True
        self.lock = threading.Lock()

    @property
    def trigger_mode(self) -> bool:
        return not self.controls["focus"][1] & FLAG_AUTO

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
    """Behaves like CAP_DSHOW for the controls; read() waits up to 1 s in trigger mode."""

    def __init__(self, device: FakeDevice | None) -> None:
        self.device = device
        self.opened = device is not None
        self.width, self.height, self.fps = 640, 480, 30.0
        self.fourcc = fourcc_code("MJPG")
        self.last_ns: int | None = None
        self.start_ns = time.perf_counter_ns()
        self.fail_on: dict[int, BaseException] = {}

    def isOpened(self) -> bool:
        return self.opened

    def release(self) -> None:
        self.opened = False

    def effective_fps(self) -> float:
        assert self.device is not None
        fps = self.fps
        if self.fourcc == fourcc_code("YUY2") and self.width * self.height > 640 * 480:
            fps = min(fps, self.device.yuy2_full_fps)
        exposure, flags = self.device.controls["exposure"][:2]
        if not flags & FLAG_AUTO:
            fps = min(fps, 1.0 / 2.0**exposure)
        return fps * self.device.speedup

    def read(self) -> tuple[bool, np.ndarray | None]:
        if not self.opened or self.device is None:
            return False, None
        waited = time.perf_counter()
        while self.device.trigger_mode:
            if time.perf_counter() - waited > 1.0:
                return False, None
            time.sleep(0.005)
        period_ns = int(1e9 / self.effective_fps())
        now = time.perf_counter_ns()
        due = now if self.last_ns is None else self.last_ns + period_ns
        if due > now:
            time.sleep((due - now) / 1e9)
        self.last_ns = max(due, now)
        level = self.device.level()
        frame = np.full((self.height, self.width, 3), int(level), dtype=np.uint8)
        frame[0, 0, :] = (self.last_ns // 1000) % 251  # frames differ
        return True, frame

    def get(self, prop: int) -> float:
        if self.device is None:
            return -1.0
        c = self.device.controls
        stream = {
            cv2.CAP_PROP_FRAME_WIDTH: self.width,
            cv2.CAP_PROP_FRAME_HEIGHT: self.height,
            cv2.CAP_PROP_FPS: self.fps,
            cv2.CAP_PROP_FOURCC: self.fourcc,
            cv2.CAP_PROP_CONVERT_RGB: 1,
        }
        if prop in stream:
            return float(stream[prop])
        if prop == cv2.CAP_PROP_POS_MSEC:
            return -1.0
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
        result = self._set(prop, value)
        if prop in self.fail_on:
            raise self.fail_on[prop]
        return result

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
        elif prop == cv2.CAP_PROP_AUTOFOCUS:
            flags = FLAG_AUTO if value else FLAG_MANUAL
            self.device.set("focus", c["focus"][0], flags)
        elif prop == cv2.CAP_PROP_AUTO_EXPOSURE:
            flags = FLAG_AUTO if value == 1 else FLAG_MANUAL
            self.device.set("exposure", c["exposure"][0], flags)
        elif prop in PROP_NAMES:
            try:
                self.device.set(PROP_NAMES[prop], int(value), FLAG_MANUAL)
            except ValueError:
                return False
        else:
            return False
        return True


class FakeWorld:
    """Maps (backend, index) to devices, like the two Windows enumerations."""

    def __init__(self, mapping: dict[str, dict[int, FakeDevice]]) -> None:
        self.by_api = {BACKENDS[name]: devices for name, devices in mapping.items()}
        self.captures: list[FakeCapture] = []

    def open(self, index: int, api: int) -> Any:
        capture = FakeCapture(self.by_api.get(api, {}).get(index))
        self.captures.append(capture)
        return capture
