"""The two times of a camera frame for its users (issue #603). Pure code, Qt-free.

``Frame.t_ns`` is the time of arrival (DirectShow, trigger mode), or the time of the frame clock
(the camera reader, ``time_source`` ``frame_clock``): approximately 0.2 ms after the end of the
exposure, and up to 25 ms before the arrival. A frame of the reader with ``time_source``
``arrival`` has only an estimate of that time. The age of a picture and the frame of a flash come
from ``t_ns``: it is the better time of the light, and never later than the arrival. The records
keep the time of arrival in ``frame_utc``.
"""

from __future__ import annotations

from flopshot.cameras.interface import Frame

#: A frame cannot arrive before its light. But with the frame clock, the errors of the two clock
#: relations (the camera and the controller, each less than 1 ms) can put ``t_ns`` before a flash
#: that is at the end of the exposure. Thus a search for the light of a flash starts this much
#: earlier. It is much shorter than the time between two groups of flashes.
CLOCK_EARLY_NS = 2_000_000
#: The usual time from a watch flash to ``t_ns`` of its frame with the frame clock: from 0.2 ms to
#: 8.5 ms (one period), thus the middle.
CLOCK_PLACE_NS = 4_400_000


def clocked(frame: Frame) -> bool:
    return frame.time_source == "frame_clock"


def arrival_ns(frame: Frame) -> int:
    """When the app received the frame."""
    return frame.t_ns if frame.arrival_ns is None else frame.arrival_ns


def light_from(frame: Frame, start_ns: int) -> bool:
    """True if the light of a flash at ``start_ns`` or later can be in the frame."""
    return frame.t_ns >= start_ns - (0 if frame.arrival_ns is None else CLOCK_EARLY_NS)
