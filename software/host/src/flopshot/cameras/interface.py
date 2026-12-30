"""The camera interface: the frame, the device identity and the camera layer protocol.

Design: capture-app-design.md sections 5, 6 and 14. The camera service (service.py) uses a
camera layer to talk to one camera. The OpenCV layer (opencv_layer.py) talks to a real
camera. The test layer (test_layer.py) needs no hardware.

A layer is used by one thread at a time: the thread of its camera service. Only the test
layer's `trigger()` may be called from another thread.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal, Protocol, runtime_checkable

import numpy as np

CameraId = Literal["a", "b"]
CameraMode = Literal["stream", "trigger"]
Encoding = Literal["png-gray8", "jpeg"]
TimeSource = Literal["arrival", "frame_clock"]

CAMERA_IDS: tuple[CameraId, ...] = ("a", "b")
MODES: tuple[CameraMode, ...] = ("stream", "trigger")
ENCODINGS: tuple[Encoding, ...] = ("png-gray8", "jpeg")

Payload = np.ndarray | bytes


class CameraError(Exception):
    """The camera layer could not do an operation (for example, the camera did not open)."""


class CameraDisconnected(CameraError):
    """The camera is gone. The service closes the layer and opens it again later."""


def check_payload(payload: Payload, encoding: str, width: int, height: int) -> None:
    """Raise ValueError if the payload does not agree with the encoding and the size."""
    if encoding == "png-gray8":
        if not isinstance(payload, np.ndarray):
            raise ValueError("a png-gray8 payload must be a numpy array")
        if payload.dtype != np.uint8 or payload.ndim != 2:
            raise ValueError(f"a png-gray8 payload must be 2-D uint8, not {payload.dtype}")
        if payload.shape != (height, width):
            raise ValueError(f"payload shape {payload.shape} is not ({height}, {width})")
    elif encoding == "jpeg":
        if not isinstance(payload, bytes):
            raise ValueError("a jpeg payload must be bytes")
        if not payload.startswith(b"\xff\xd8"):
            raise ValueError("a jpeg payload must start with the JPEG SOI marker")
    else:
        raise ValueError(f"unknown encoding {encoding!r}")
    if width <= 0 or height <= 0:
        raise ValueError(f"bad frame size {width}x{height}")


def payload_bytes(payload: Payload) -> int:
    return int(payload.nbytes) if isinstance(payload, np.ndarray) else len(payload)


@dataclass(frozen=True, slots=True, eq=False)
class RawFrame:
    """A frame as a camera layer gives it, before the service numbers it.

    `t_ns` is the time of the frame (time.perf_counter_ns()): when the frame was read from the
    camera, or the time of the frame clock (`time_source` "frame_clock", frameclock.py): the
    exposure ended approximately 0.2 ms before it, and the frame arrived later.
    `payload` is the image as the camera sent it: a 2-D uint8 array for "png-gray8" or the
    JPEG bytes without change for "jpeg" (shot-record-format.md section 5.4). JPEG bytes that
    must be turned are a `JpegImage`: decode them only with `jpeg.decode_grey`.
    `arrival_ns` is when the app received the frame (None: the same as `t_ns`).
    `lost_before` is the number of frames that were lost directly before this one.
    """

    t_ns: int
    payload: Payload
    encoding: Encoding
    width: int
    height: int
    arrival_ns: int | None = None
    time_source: TimeSource = "arrival"
    lost_before: int = 0

    def __post_init__(self) -> None:
        check_payload(self.payload, self.encoding, self.width, self.height)


@dataclass(frozen=True, slots=True, eq=False)
class Frame:
    """One frame of one camera, with its app time. The core and the storage writer use it.

    `sequence` counts the frames of one camera service from 0. It does not restart when the
    camera connects again. The payload must not be changed: other threads share it. Thus a
    numpy payload is made read-only when the frame is made (the flag of the array itself).
    """

    camera: CameraId
    sequence: int
    t_ns: int
    payload: Payload
    encoding: Encoding
    width: int
    height: int
    arrival_ns: int | None = None
    time_source: TimeSource = "arrival"
    lost_before: int = 0

    def __post_init__(self) -> None:
        if self.camera not in CAMERA_IDS:
            raise ValueError(f"camera must be 'a' or 'b', not {self.camera!r}")
        check_payload(self.payload, self.encoding, self.width, self.height)
        if isinstance(self.payload, np.ndarray):
            self.payload.flags.writeable = False

    @property
    def nbytes(self) -> int:
        """Memory of the payload."""
        return payload_bytes(self.payload)

    @classmethod
    def from_raw(cls, camera: CameraId, sequence: int, raw: RawFrame) -> Frame:
        return cls(
            camera,
            sequence,
            raw.t_ns,
            raw.payload,
            raw.encoding,
            raw.width,
            raw.height,
            raw.arrival_ns,
            raw.time_source,
            raw.lost_before,
        )


@dataclass(frozen=True, slots=True)
class DeviceIdentity:
    """`cameras.<x>.device` of shot.json: name, path (USB path) and serial (or None)."""

    name: str
    path: str | None
    serial: str | None

    def to_dict(self) -> dict[str, str | None]:
        return {"name": self.name, "path": self.path, "serial": self.serial}


@runtime_checkable
class CameraLayer(Protocol):
    """One camera. The camera service calls these methods from its own thread only.

    open() raises CameraError if the camera is not there or does not open. read() returns
    None when no frame arrived in the time limit (normal in trigger mode) and raises
    CameraDisconnected when the camera is gone.
    """

    @property
    def is_open(self) -> bool: ...

    def open(self) -> None: ...

    def set_mode(self, mode: CameraMode) -> dict[str, Any]:
        """Set "stream" or "trigger". Returns what the layer did and if it could verify it."""
        ...

    def set_controls(self, controls: Mapping[str, float]) -> dict[str, Any]:
        """Set manual values of exposure, gain and other controls. Returns what it did."""
        ...

    def set_rotation(self, rotation: int) -> None:
        """Turn the frames by 0 or 180 degrees from the next `read` on (rotation.py). Also for
        a camera that is not open: the value stays for the next open."""
        ...

    def read(self, timeout_s: float) -> RawFrame | None: ...

    def settings(self) -> dict[str, Any]:
        """The settings for `settings.cameras.<x>` of shot.json.

        At least: mode, width, height, format, pixels, frame_note, exposure, gain (None if
        not known), and the other controls that the layer can read, in the units of the
        camera driver. The keys `pixels`, `format` and `frame_note` are always there (None
        until the first frame): the core copies them into settings.cameras.<x>. `pixels` is
        "unchanged" when the frames are the data as the camera sent it.

        Optional: `ranges`, `[minimum, maximum]` of each control with a known range, for the
        settings window. The key is the name that `set_controls` accepts. The camera service
        removes it before the records.
        """
        ...

    def identity(self) -> DeviceIdentity | None:
        """The device that is open, or the last one that was open. None if none was."""
        ...

    def is_alive(self) -> bool | None:
        """A cheap check that the camera is still there.

        False only when the layer knows that the camera is gone (or must be opened again).
        None if the layer cannot tell, also after an error of the check itself.
        """
        ...

    def close(self) -> None: ...
