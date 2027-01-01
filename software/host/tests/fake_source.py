"""A simulated camera behind the interface of capture_source.py (issue #603).

It has its own clock (``SimClock``): a ``read`` that waits moves the clock and does not sleep.
Thus a test of 10 s of frames takes a moment. The sample times are as in ``stamp_sim``: the end of
a block of 16 ms.
"""

from __future__ import annotations

import functools
import math
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import replace

import cv2
import numpy as np
from fake_camera import FakeControls, FakeDevice

from flopshot.cameras.capture_source import (
    CONTROL_NAMES,
    CaptureSourceError,
    CaptureSourceLost,
    ControlValue,
    Sample,
    SourceStats,
)
from flopshot.cameras.windows.dshow import FLAG_AUTO

BLOCK_NS = 16_000_000
PERIOD_NS = 8_290_000


@functools.cache
def picture(width: int = 1280, height: int = 800) -> bytes:
    """A JPEG with a light spot at the top left."""
    image = np.zeros((height, width), np.uint8)
    image[: height // 8, : width // 8] = 200
    ok, data = cv2.imencode(".jpg", image)
    assert ok
    return data.tobytes()


class SimClock:
    def __init__(self, start_ns: int = 10**12) -> None:
        self.now = start_ns
        self._lock = threading.Lock()

    def __call__(self) -> int:
        return self.now

    def advance(self, ns: float) -> None:
        with self._lock:
            self.now += max(round(ns), 0)


class SimCamera:
    """The camera: ``factory`` opens it as many times as the test needs."""

    def __init__(self, device: FakeDevice, clock: SimClock, queue: int = 64) -> None:
        self.device = device
        self.clock = clock
        self.queue = queue
        self.data = picture()
        self.period = float(PERIOD_NS)
        self.first_frame_ns = 250_000_000
        self.in_use = False
        self.gone = False
        self.silent = False
        self.start_sets_auto = False  # the start of the stream puts the exposure on Auto
        self.first_set_only_flag = False  # the camera that needs two sets after Auto
        self.lose: set[int] = set()  # the numbers of the frames that Windows loses
        self.damage: set[int] = set()
        #: The sample time that Windows gives, from the correct one.
        self.stamp_of: Callable[[int], int] = lambda stamp: stamp
        self.pause_s = 0.0  # a real pause of each read (for a service in its thread)
        self.opened: list[tuple[str, int, int, float]] = []
        self.flag_at_release: list[int] = []
        self.sources: list[SimSource] = []

    def factory(self, link: str, width: int, height: int, fps: float) -> SimSource:
        if self.gone:
            raise CaptureSourceError("the camera is not there", 0x80070490)
        self.opened.append((link, width, height, fps))
        if self.start_sets_auto:
            self.device.controls["exposure"][1] = FLAG_AUTO
        self.sources.append(SimSource(self))
        return self.sources[-1]

    def controls(self) -> SimControls:
        return SimControls(self)


class SimControls(FakeControls):
    """DirectShowControls of the camera."""

    def __init__(self, camera: SimCamera) -> None:
        super().__init__(camera.device)
        self.camera = camera
        self.sets: list[tuple[str, int, int]] = []

    def get(self, name: str) -> tuple[int, int]:
        if self.camera.gone:
            raise LookupError("no DirectShow device")
        return super().get(name)

    def set(self, name: str, value: int, flags: int) -> None:
        self.sets.append((name, value, flags))
        entry = self.device.controls[name]
        if self.camera.first_set_only_flag and name == "exposure" and entry[1] & FLAG_AUTO:
            entry[1] = flags
            return
        super().set(name, value, flags)


class SimSource:
    def __init__(self, camera: SimCamera) -> None:
        self.camera = camera
        self.closed = False
        self._start = camera.clock.now + camera.first_frame_ns
        self._line = float(self._start)  # the end of the next frame
        self._block = float(self._start)
        self.number = 0
        self._mark = True
        self._queue: deque[Sample] = deque()
        self._received = self._dropped = 0
        self.lines: dict[int, float] = {}  # the true time of each frame, by its arrival

    def _next(self) -> tuple[int, int]:
        """(stamp, arrival) of the next frame."""
        blocks = math.ceil((self._line - self._start) / BLOCK_NS)
        second = math.ceil((self._line - self.camera.period - self._start) / BLOCK_NS) == blocks
        stamp = self._start + blocks * BLOCK_NS + second * 40_000  # the second frame of a block
        return stamp, stamp + 500_000

    def _streams(self) -> bool:
        camera = self.camera
        return not (camera.silent or camera.in_use or camera.gone or camera.device.trigger_mode)

    def _produce(self) -> None:
        camera = self.camera
        while self._next()[1] <= camera.clock.now:
            stamp, arrival = self._next()
            if not self._streams() or self.number in camera.lose:
                self._mark = True
            else:
                data = camera.data[:-2] if self.number in camera.damage else camera.data
                self._queue.append(Sample(data, arrival, camera.stamp_of(stamp), self._mark))
                self.lines[arrival] = self._line
                self._mark = False
                self._received += 1
                if len(self._queue) > camera.queue:
                    self._queue.popleft()
                    self._dropped += 1
                    self._queue[0] = replace(self._queue[0], discontinuity=True)  # as queue.rs
            self.number += 1
            self._line += camera.period

    def read(self, timeout_s: float) -> Sample | None:
        clock, end = self.camera.clock, self.camera.clock.now + round(timeout_s * 1e9)
        if self.camera.pause_s:
            time.sleep(self.camera.pause_s)
        while True:
            self._produce()
            if self._queue:
                return self._queue.popleft()
            if self.camera.in_use:
                raise CaptureSourceLost("a different program uses the camera", 0xC00D3704)
            if self.camera.gone:
                raise CaptureSourceLost("the camera is gone", 0xC00D3EA2)
            if self.closed or clock.now >= end:
                return None
            clock.advance(min(self._next()[1], end) - clock.now)

    def read_all(self, timeout_s: float) -> tuple[list[Sample], int]:
        first = self.read(timeout_s)
        samples = [] if first is None else [first, *self._queue]
        self._queue.clear()
        return samples, self._dropped

    def stats(self) -> SourceStats:
        return SourceStats(self._received, self._dropped, len(self._queue))

    def get_control(self, name: str) -> ControlValue:
        CONTROL_NAMES.index(name)  # the source knows four controls
        value, flags, low, high = self.camera.device.controls[name][:4]
        return ControlValue(value, flags, low, high)

    def set_control(self, name: str, value: int, flags: int) -> None:
        CONTROL_NAMES.index(name)
        self.camera.controls().set(name, value, flags)

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self.camera.flag_at_release.append(self.camera.device.controls["focus"][1])
