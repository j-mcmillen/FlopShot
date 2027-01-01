"""The interface between the camera layer and the Media Foundation reader (issue #603).

``capture_lib.py`` implements it with the compiled library, and the tests with a simulated source.
All times are on the clock of ``time.perf_counter_ns`` (QueryPerformanceCounter). A source is used
by one thread, but ``close`` can come from another thread and ends a ``read`` that waits.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

#: The controls of ``CaptureSource``: the names of ``cameras/windows/dshow.py``.
CONTROL_NAMES = ("exposure", "focus", "gain", "brightness")


class CaptureSourceError(Exception):
    """The reader could not do an operation. ``code``: the HRESULT (unsigned), or None."""

    def __init__(self, text: str, code: int | None = None) -> None:
        super().__init__(text)
        self.code = code


class CaptureSourceLost(CaptureSourceError):
    """The stream ended with an error (the camera is gone or another program took it)."""


@dataclass(frozen=True, slots=True)
class Sample:
    """One frame. ``data``: one complete JPEG, without the zero bytes after its end."""

    data: bytes
    arrival_ns: int  # the callback of Media Foundation, taken in the library
    stamp_ns: int  # the sample time: blocks of 16 ms, see frameclock.py
    discontinuity: bool  # Windows lost frames directly before this one (also the first frame)


@dataclass(frozen=True, slots=True)
class SourceStats:
    received: int  # samples with data since the start
    dropped: int  # samples that the queue of the library dropped (the oldest first)
    queued: int


@dataclass(frozen=True, slots=True)
class ControlValue:
    """As ``ControlState`` of dshow.py: ``flags`` 1 is Auto, 2 is Manual."""

    value: int
    flags: int
    minimum: int
    maximum: int


class CaptureSource(Protocol):
    """One camera that streams. The factory opens it; it is open until ``close``."""

    def read(self, timeout_s: float) -> Sample | None:
        """The oldest sample of the queue. None after ``timeout_s`` or after ``close``.
        Raises ``CaptureSourceLost`` when the stream ended with an error and the queue is empty."""
        ...

    def read_all(self, timeout_s: float) -> tuple[list[Sample], int]:
        """All the samples that wait, the oldest first, and ``SourceStats.dropped`` at that moment:
        these samples were all before the first one of the list. Waits for the first one as
        ``read``. An empty list: as None of ``read``, and the number has no meaning."""
        ...

    def stats(self) -> SourceStats: ...

    def get_control(self, name: str) -> ControlValue: ...

    def set_control(self, name: str, value: int, flags: int) -> None: ...

    def close(self) -> None:
        """Stop the stream and release the camera. Never blocks for more than about 5 s. A second
        call does nothing."""
        ...


#: ``(symbolic link, width, height, frames each second)``. ``CameraDevice.msmf_link`` is the link.
#: The source is open when the call returns, but only the first sample shows that no other
#: program has the camera. Raises ``CaptureSourceError``.
SourceFactory = Callable[[str, int, int, float], CaptureSource]
