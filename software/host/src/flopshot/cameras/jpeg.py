"""The JPEG picture of a camera frame, and its one decode (issue #603).

In stream mode the app keeps the JPEG bytes as the camera sent them. The cameras are mounted
upside down, and a JPEG picture cannot be turned without a decode. Thus ``JpegImage`` carries the
turn that is not done yet, and ``decode_grey`` does it. Use only ``decode_grey`` for the picture of
a frame: ``cv2.imdecode`` gives a picture that is upside down, with no error.
"""

from __future__ import annotations

from typing import Any, Literal, Self

import numpy as np

Reduce = Literal[1, 2, 4, 8]


class JpegImage(bytes):
    """JPEG bytes without change. ``rotation``: the turn (0 or 180 degrees) that ``decode_grey``
    does. A slice, ``bytes(...)`` or another operation gives plain bytes: the turn is lost."""

    rotation: int

    def __new__(cls, data: bytes | bytearray | memoryview, rotation: int = 0) -> Self:
        if rotation not in (0, 180):
            raise ValueError(f"rotation must be 0 or 180, not {rotation!r}")
        made = super().__new__(cls, data)
        made.rotation = rotation
        return made

    def __reduce__(self) -> tuple[Any, ...]:
        return type(self), (bytes(self), self.rotation)  # to a worker process


def rotation_of(payload: object) -> int:
    """The turn that is not done yet: 0 for an array and for plain bytes."""
    return payload.rotation if isinstance(payload, JpegImage) else 0


def decode_grey(
    payload: np.ndarray | bytes | bytearray | memoryview, reduce: Reduce = 1
) -> np.ndarray | None:
    """The grey picture of a frame, turned: a C-contiguous uint8 array. None if it cannot be
    decoded.

    ``reduce``: 2, 4 or 8 gives a picture of 1/2, 1/4 or 1/8 of the width and the height, with
    less time. An array comes back as it is (``reduce`` 1), or each ``reduce``-th pixel of it.
    """
    if isinstance(payload, np.ndarray):
        return payload if reduce == 1 else np.ascontiguousarray(payload[::reduce, ::reduce])
    import cv2  # not at the top: the entry point sets the environment of OpenCV first

    flags = {
        1: cv2.IMREAD_GRAYSCALE,
        2: cv2.IMREAD_REDUCED_GRAYSCALE_2,
        4: cv2.IMREAD_REDUCED_GRAYSCALE_4,
        8: cv2.IMREAD_REDUCED_GRAYSCALE_8,
    }[reduce]
    try:
        # The turn comes only from ``rotation``, not from an EXIF field of the data.
        grey = cv2.imdecode(
            np.frombuffer(payload, dtype=np.uint8), flags | cv2.IMREAD_IGNORE_ORIENTATION
        )
    except cv2.error:  # an empty buffer
        return None
    if grey is None:
        return None
    return cv2.flip(grey, -1) if rotation_of(payload) == 180 else grey
