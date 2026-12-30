"""The OpenCV camera layer: a small interface around cv2.VideoCapture.

The probe and the tests use the `VideoCaptureLike` interface. The tests give a fake.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from typing import Protocol

import cv2
import numpy as np

BACKENDS: dict[str, int] = {"MSMF": cv2.CAP_MSMF, "DSHOW": cv2.CAP_DSHOW, "ANY": cv2.CAP_ANY}


def default_backend() -> str:
    """The default OpenCV backend: DirectShow on Windows (owner decision, 11 December 2026).

    It is for the trigger mode and the fallback of the stream mode (backend.py). In two probe
    runs CAP_MSMF gave no frames from the cameras of the owner (error -1072873821, that is
    0xC00D3EA3: another program had the camera). It stays available as an explicit choice.
    """
    return "DSHOW" if sys.platform == "win32" else "ANY"


def default_backends() -> list[str]:
    """The backends of the camera probe without --backend: the default backend only."""
    return [default_backend()]


# The camera controls that the probe reads through OpenCV.
CONTROL_PROPERTIES: dict[str, int] = {
    "brightness": cv2.CAP_PROP_BRIGHTNESS,
    "contrast": cv2.CAP_PROP_CONTRAST,
    "saturation": cv2.CAP_PROP_SATURATION,
    "hue": cv2.CAP_PROP_HUE,
    "gain": cv2.CAP_PROP_GAIN,
    "exposure": cv2.CAP_PROP_EXPOSURE,
    "auto_exposure": cv2.CAP_PROP_AUTO_EXPOSURE,
    "focus": cv2.CAP_PROP_FOCUS,
    "autofocus": cv2.CAP_PROP_AUTOFOCUS,
    "sharpness": cv2.CAP_PROP_SHARPNESS,
    "gamma": cv2.CAP_PROP_GAMMA,
    "backlight": cv2.CAP_PROP_BACKLIGHT,
    "white_balance_temperature": cv2.CAP_PROP_WB_TEMPERATURE,
    "auto_white_balance": cv2.CAP_PROP_AUTO_WB,
    "monochrome": cv2.CAP_PROP_MONOCHROME,
    "zoom": cv2.CAP_PROP_ZOOM,
    "pan": cv2.CAP_PROP_PAN,
    "tilt": cv2.CAP_PROP_TILT,
    "roll": cv2.CAP_PROP_ROLL,
    "iris": cv2.CAP_PROP_IRIS,
}

# The stream properties that the probe reads through OpenCV.
STREAM_PROPERTIES: dict[str, int] = {
    "frame_width": cv2.CAP_PROP_FRAME_WIDTH,
    "frame_height": cv2.CAP_PROP_FRAME_HEIGHT,
    "fps": cv2.CAP_PROP_FPS,
    "fourcc": cv2.CAP_PROP_FOURCC,
    "format": cv2.CAP_PROP_FORMAT,
    "convert_rgb": cv2.CAP_PROP_CONVERT_RGB,
    "mode": cv2.CAP_PROP_MODE,
    "buffersize": cv2.CAP_PROP_BUFFERSIZE,
}

PROP_FRAME_WIDTH = cv2.CAP_PROP_FRAME_WIDTH
PROP_FRAME_HEIGHT = cv2.CAP_PROP_FRAME_HEIGHT
PROP_FPS = cv2.CAP_PROP_FPS
PROP_FOURCC = cv2.CAP_PROP_FOURCC
PROP_FORMAT = cv2.CAP_PROP_FORMAT
PROP_CONVERT_RGB = cv2.CAP_PROP_CONVERT_RGB
PROP_POS_MSEC = cv2.CAP_PROP_POS_MSEC
PROP_EXPOSURE = cv2.CAP_PROP_EXPOSURE
PROP_AUTO_EXPOSURE = cv2.CAP_PROP_AUTO_EXPOSURE
PROP_GAIN = cv2.CAP_PROP_GAIN
PROP_BRIGHTNESS = cv2.CAP_PROP_BRIGHTNESS
PROP_FOCUS = cv2.CAP_PROP_FOCUS
PROP_AUTOFOCUS = cv2.CAP_PROP_AUTOFOCUS


class VideoCaptureLike(Protocol):
    """The part of cv2.VideoCapture that the probe uses."""

    def isOpened(self) -> bool: ...

    def read(self) -> tuple[bool, np.ndarray | None]: ...

    def get(self, prop_id: int) -> float: ...

    def set(self, prop_id: int, value: float) -> bool: ...

    def release(self) -> None: ...


Opener = Callable[[int, int], VideoCaptureLike]


def open_capture(index: int, api: int) -> VideoCaptureLike:
    """Open camera `index` with the OpenCV backend `api` (cv2.CAP_MSMF, cv2.CAP_DSHOW)."""
    return cv2.VideoCapture(index, api)


def fourcc_code(text: str) -> int:
    """cv2.VideoWriter.fourcc as an int: "MJPG" gives 0x47504A4D."""
    if len(text) != 4:
        raise ValueError(f"FOURCC must have 4 characters: {text!r}")
    return int.from_bytes(text.encode("ascii"), "little")


def fourcc_text(value: float | int) -> str:
    """Decode a FOURCC value from CAP_PROP_FOURCC. Gives hex for values that are not text."""
    code = int(value) & 0xFFFFFFFF
    raw = code.to_bytes(4, "little")
    if code and all(32 <= b < 127 for b in raw):
        return raw.decode("ascii")
    return f"0x{code:08X}"
