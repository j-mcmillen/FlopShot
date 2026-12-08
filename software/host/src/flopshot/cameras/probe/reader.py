"""Read frames with a time limit.

cv2.VideoCapture.read() can block: CAP_MSMF waits up to 10 s for a frame, and a camera in
trigger mode sends no frames. The reader calls read() in its own thread, so the probe can
continue (and restore the stream mode) while a read waits.
"""

from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from flopshot.cameras.opencv_capture import PROP_POS_MSEC, VideoCaptureLike


@dataclass
class FrameEvent:
    ok: bool
    frame: np.ndarray | None
    t_ns: int  # time.perf_counter_ns() when read() returned
    device_ms: float | None  # CAP_PROP_POS_MSEC after the read, if the backend gives it
    error: str | None = None


class TimedReader:
    """One background thread that does cap.read() on request."""

    def __init__(
        self,
        cap: VideoCaptureLike,
        clock: Callable[[], int] = time.perf_counter_ns,
        read_device_time: bool = True,
    ) -> None:
        self._cap = cap
        self._clock = clock
        self._read_device_time = read_device_time
        self._requests: queue.Queue[bool] = queue.Queue()
        self._results: queue.Queue[FrameEvent] = queue.Queue()
        self._pending = False
        self._thread = threading.Thread(target=self._run, name="flopshot-reader", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while self._requests.get():
            try:
                ok, frame = self._cap.read()
                t_ns = self._clock()
                device_ms = None
                if ok and self._read_device_time:
                    value = float(self._cap.get(PROP_POS_MSEC))
                    device_ms = value if value > 0 else None
                event = FrameEvent(bool(ok), frame if ok else None, t_ns, device_ms)
            except Exception as exc:  # report it to the caller
                event = FrameEvent(False, None, self._clock(), None, f"{type(exc).__name__}: {exc}")
            self._results.put(event)

    @property
    def pending(self) -> bool:
        """True while a read() waits for a frame."""
        return self._pending

    def read(self, timeout_s: float) -> FrameEvent | None:
        """The next frame, or None if no read() finished in the time limit.

        After a time-out the read continues in the background. The next call waits for it.
        """
        if not self._pending:
            self._requests.put(True)
            self._pending = True
        try:
            event = self._results.get(timeout=max(timeout_s, 0.0))
        except queue.Empty:
            return None
        self._pending = False
        return event

    def close(self, timeout_s: float = 2.0) -> bool:
        """Stop the thread. False if a read still waits: then do not release the capture."""
        if self._pending:
            try:
                self._results.get(timeout=timeout_s)
                self._pending = False
            except queue.Empty:
                return False
        self._requests.put(False)
        self._thread.join(timeout_s)
        return not self._thread.is_alive()
