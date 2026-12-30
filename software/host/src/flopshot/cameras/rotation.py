"""The rotation of the camera frames, and its setting for each camera.

The cameras of the owner are mounted upside down in the enclosure (the position of the
trigger connectors makes it necessary). The setting `rotation` of each camera is 0 or 180
degrees (default 0). The OpenCV camera layer turns each frame directly after it made the
frame (opencv_layer.py). The Media Foundation layer (mf_layer.py) does not decode: its
`JpegImage` carries the turn, and `jpeg.decode_grey` does it. Thus all parts of the app get
the same picture: the preview, the shot records, the tee watcher, the calibration and the analysis.

A turn by 180 degrees is the same as a flip of both axes. For a grey frame it is lossless:
each pixel keeps its value. A JPEG frame of the OpenCV layer (CAP_MSMF raw MJPG only) cannot be
turned without a decode: that layer then decodes it to 8-bit grey and records that in "pixels".

For a grey frame the layer gives the rotation to from_opencv (payload.py): the turn and the
copy that makes the frame are one operation (one copy for each frame, issue #368). The result
is the same as rotate_converted of the frame without rotation. The layer uses rotate_converted
only for a JPEG frame.

The capture app keeps the setting of each camera in its preference store (QSettings, key
`cameras/<camera>/rotation`). It applies when the cameras open, at the start of a session. The
command `SetCameraRotation` of the core changes the rotation during a session
(core/rotation.py); it does not change the preference store.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Any, Protocol

import cv2
import numpy as np

from flopshot.cameras.interface import CameraError
from flopshot.cameras.payload import PIXELS_UNCHANGED, Converted

log = logging.getLogger(__name__)

ROTATIONS: tuple[int, ...] = (0, 180)
DEFAULT_ROTATION = 0
STORE_KEY = "cameras/{camera}/rotation"


def check_rotation(value: object) -> int:
    """The rotation as an int (0 or 180). Raises ValueError for another value."""
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError(f"rotation must be 0 or 180, not {value!r}") from None
    if number not in ROTATIONS:
        raise ValueError(f"rotation must be 0 or 180, not {value!r}")
    return number


def rotations_differ_text(a: object, b: object) -> str:
    """The warning when camera A and camera B have different rotations (review F6)."""
    return (
        f"Camera A turns its frames by {a} degrees and camera B by {b} degrees. Both cameras "
        "of the enclosure are usually mounted the same way: check the rotation of each camera "
        "(settings window, Cameras tab). A change applies at the start of the next session."
    )


def zone_rotation_text(camera: str, saved: int, now: int) -> str:
    """The message for a tee zone that was saved with another camera rotation (review F6)."""
    return (
        f"The tee zone of camera {camera.upper()} was saved with the rotation {saved} degrees, "
        f"but the camera now turns its frames by {now} degrees. The zone is not used. Set the "
        "zone again in the setup preview, then push Save tee zones."
    )


def turn_grey(image: np.ndarray, rotation: int) -> np.ndarray:
    """A new C-contiguous copy of a 2-D grey image, turned by `rotation` degrees."""
    if rotation == 0:
        return image
    if rotation == 180:
        return np.ascontiguousarray(image[::-1, ::-1])
    raise ValueError(f"rotation must be 0 or 180, not {rotation!r}")


def rotate_converted(converted: Converted, rotation: int) -> Converted:
    """The frame turned by `rotation` degrees. Rotation 0 gives the same object."""
    if rotation == 0:
        return converted
    if converted.encoding == "png-gray8":
        assert isinstance(converted.payload, np.ndarray)
        return replace(converted, payload=turn_grey(converted.payload, rotation))
    data = np.frombuffer(bytes(converted.payload), dtype=np.uint8)
    grey = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
    if grey is None:
        raise CameraError("a JPEG frame could not be decoded for the rotation")
    how = "JPEG decoded to grey by OpenCV for the rotation"
    pixels = how if converted.pixels == PIXELS_UNCHANGED else f"{converted.pixels}; {how}"
    height, width = grey.shape
    return replace(
        converted,
        payload=turn_grey(grey, rotation),
        encoding="png-gray8",
        width=width,
        height=height,
        pixels=pixels,
    )


class Store(Protocol):
    """The part of ``QSettings`` that this module uses."""

    def value(self, key: str, defaultValue: Any = None) -> Any: ...  # noqa: N803 (Qt name)

    def setValue(self, key: str, value: Any) -> None: ...  # noqa: N802 (Qt name)

    def sync(self) -> None: ...


def load_rotation(store: Store | None, camera: str) -> int:
    """The stored rotation of one camera. 0 if there is none or if it is damaged."""
    if store is None:
        return DEFAULT_ROTATION
    raw = store.value(STORE_KEY.format(camera=camera))
    if raw is None or raw == "":
        return DEFAULT_ROTATION
    try:
        return check_rotation(raw)
    except ValueError:
        log.warning("the stored rotation of camera %s is damaged (%r): 0 is used", camera, raw)
        return DEFAULT_ROTATION


def load_rotations(store: Store | None) -> dict[str, int]:
    return {camera: load_rotation(store, camera) for camera in ("a", "b")}


def save_rotation(store: Store | None, camera: str, rotation: int) -> None:
    if store is None:
        return
    store.setValue(STORE_KEY.format(camera=camera), check_rotation(rotation))
    store.sync()
