"""The decoded picture and the mean level of a camera frame, with a small cache (issue #603).

A stream frame of the camera reader is a JPEG picture that nobody decoded yet. The tee watcher, the
checks, the pages and the shot record can each need the picture of the same frame: the cache makes
it one decode (2.5 to 6 ms). The key is the payload object, not its data. The cache holds the
payload, thus another object cannot get the same ``id``. Arrays are not in the cache.
"""

from __future__ import annotations

import threading
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

import numpy as np

from flopshot.cameras.jpeg import decode_grey

PICTURES_MAX = 8  # about 1 MB each
LEVELS_MAX = 192  # the frames of 2 shot windows of 2 cameras: a number each, and its JPEG data
LEVEL_STEP = 8  # the mean level needs each 8th pixel only


class _Cache[T]:
    """The last results by payload object. Two threads can calculate one result at the same
    time: that costs time only."""

    def __init__(self, limit: int) -> None:
        self._limit = limit
        self._entries: OrderedDict[int, tuple[object, T]] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, payload: object, make: Callable[[], T]) -> T:
        key = id(payload)
        with self._lock:
            found = self._entries.get(key)
            if found is not None:
                self._entries.move_to_end(key)
                return found[1]
        value = make()
        with self._lock:
            self._entries[key] = (payload, value)
            self._entries.move_to_end(key)
            while len(self._entries) > self._limit:
                self._entries.popitem(last=False)
        return value


_pictures: _Cache[np.ndarray | None] = _Cache(PICTURES_MAX)
_levels: _Cache[float | None] = _Cache(LEVELS_MAX)


def _decode(payload: Any) -> np.ndarray | None:
    image = decode_grey(payload)
    if image is not None:
        image.setflags(write=False)  # more than one user gets the same array
    return image


def grey_picture(payload: Any) -> np.ndarray | None:
    """The grey picture of a frame payload, turned. None if it cannot be decoded. An array comes
    back as it is. The picture of JPEG data is read-only: other users can have it too."""
    if isinstance(payload, np.ndarray):
        return payload
    if not isinstance(payload, bytes):  # its content can change
        return decode_grey(payload)
    return _pictures.get(payload, lambda: _decode(payload))


def mean_level(payload: Any) -> float | None:
    """The mean grey level of a frame payload, or None if it cannot be decoded. An array: of each
    8th pixel. JPEG data: of the decode in 1/8 size, which takes a fifth of the time of the full
    one. Both agree with the mean of all pixels to 0.1 levels."""
    if isinstance(payload, np.ndarray):
        return float(payload[::LEVEL_STEP, ::LEVEL_STEP].mean()) if payload.size else None

    def make() -> float | None:
        small = decode_grey(payload, 8)
        return None if small is None or small.size == 0 else float(small.mean())

    return _levels.get(payload, make) if isinstance(payload, bytes) else make()
