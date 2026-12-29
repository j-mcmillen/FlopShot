"""Read frames with a time limit.

cv2.VideoCapture.read() can block: CAP_MSMF waits up to 10 s for a frame, and a camera in
trigger mode sends no frames. The reader calls read() in its own thread, so the probe can
continue (and restore the stream mode) while a read waits.

If close() returns while a read still waits, the capture must not be released then. The
reader thread releases it itself when that read returns, and stops.

Empty reads of CAP_DSHOW: when no frame comes, CAP_DSHOW waits for its read time limit and
then gives read() True and a frame that is not a camera frame. Measured on the 0C45:636D
cameras (11 December 2026, OpenCV 5.1.0): such a read takes 999.3 to 1001.2 ms. In the
1280x800 modes the frame has all pixels 0. In the modes 640x480 and 640x400 the frame had
old image data (not all 0, almost the last real frame): this rule does not find such a
frame (a limit, written in docs/capture-app-design.md section 5).

A real frame can also have all pixels 0 (a dark scene: the YUV to RGB conversion of
DirectShow gives 0 for Y 0 to 16), but its read is fast: at most one frame period (100 ms
at 10 fps) plus the exposure time (at most 0.5 s). Thus a frame is "empty" only if it has
all pixels 0 AND its read took at least EMPTY_READ_MIN_S (`is_empty_read`). The reader
measures the duration of each read().
"""

from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from flopshot.cameras.opencv_capture import PROP_POS_MSEC, VideoCaptureLike

# The shortest read that can be an empty read (see the module text). Between the longest
# real read (about 0.6 s) and the shortest empty read (0.999 s).
EMPTY_READ_MIN_S = 0.8


@dataclass
class FrameEvent:
    ok: bool
    frame: np.ndarray | None
    t_ns: int  # time.perf_counter_ns() when read() returned
    device_ms: float | None  # CAP_PROP_POS_MSEC after the read, if the backend gives it
    error: str | None = None
    read_ns: int | None = None  # the duration of read() itself (None: not known)


def is_all_zero(frame: np.ndarray | None) -> bool:
    return frame is not None and frame.size > 0 and not frame.any()


def is_empty_read(event: FrameEvent) -> bool:
    """True for an empty read of CAP_DSHOW: all pixels 0 and a long read (module text).

    A fast frame with all pixels 0 is a real dark frame: False.
    """
    return (
        event.ok
        and event.read_ns is not None
        and event.read_ns >= EMPTY_READ_MIN_S * 1e9
        and is_all_zero(event.frame)
    )


class TimedReader:
    """One background thread that does cap.read() on request.

    ``read_ahead(n)``: after a good read the thread reads again without a request, until it has
    ``n`` frames that nobody took. For a camera with a high frame rate: a caller that comes late
    then loses no frame, because the driver keeps only the newest one (issue #532). A failed read
    ends the reading ahead until the next request.
    """

    def __init__(
        self,
        cap: VideoCaptureLike,
        clock: Callable[[], int] = time.perf_counter_ns,
        read_device_time: bool = True,
    ) -> None:
        self._cap = cap
        self._clock = clock
        self._read_device_time = read_device_time
        self._requests: queue.SimpleQueue[bool] = queue.SimpleQueue()
        self._results: queue.SimpleQueue[FrameEvent] = queue.SimpleQueue()
        # Under the lock: ``_reading`` (a read was asked for or is in progress), ``_ahead`` and
        # ``_abandoned``. ``_abandoned`` is set by close() when a read did not end in time: the
        # reader thread releases the capture when that read returns. The lock makes "result
        # given" and "abandoned" exclusive.
        self._state = threading.Condition()
        self._reading = False
        self._ahead = 0
        self._abandoned = False
        self.released_late = False  # the reader thread released the capture
        self._thread = threading.Thread(target=self._run, name="flopshot-reader", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while self._requests.get():
            again = True
            while again:
                event = self._read_once()
                with self._state:
                    if self._abandoned:
                        break
                    self._results.put(event)
                    again = event.ok and self._results.qsize() < self._ahead
                    if not again:
                        self._reading = False
                        self._state.notify_all()
            if self._abandoned:
                self._release_late()
                return

    def _read_once(self) -> FrameEvent:
        started = self._clock()
        try:
            ok, frame = self._cap.read()
            t_ns = self._clock()
            device_ms = None
            if ok and self._read_device_time:
                value = float(self._cap.get(PROP_POS_MSEC))
                device_ms = value if value > 0 else None
            return FrameEvent(
                bool(ok), frame if ok else None, t_ns, device_ms, read_ns=t_ns - started
            )
        except Exception as exc:  # report it to the caller
            t_ns = self._clock()
            error = f"{type(exc).__name__}: {exc}"
            return FrameEvent(False, None, t_ns, None, error, read_ns=t_ns - started)

    def _release_late(self) -> None:
        try:
            self._cap.release()
            self.released_late = True
        except Exception:  # nobody waits for this thread: nothing to report to
            pass

    def read_ahead(self, frames: int) -> None:
        """The number of frames that the thread reads without a request (class text). It starts
        with the next read(). 0: only on request; a read in progress ends normally."""
        with self._state:
            self._ahead = frames

    def wait_idle(self, timeout_s: float) -> bool:
        """Wait until no read is in progress. The results stay for read()."""
        with self._state:
            return self._state.wait_for(lambda: not self._reading, timeout_s)

    @property
    def pending(self) -> bool:
        """True while a read() waits for a frame, or a frame waits for a caller."""
        return self._reading or not self._results.empty()

    def read(self, timeout_s: float) -> FrameEvent | None:
        """The next frame, or None if no read() finished in the time limit.

        After a time-out the read continues in the background. The next call waits for it.
        """
        with self._state:
            waiting = self._results.qsize()
            if not self._reading and waiting < max(1, self._ahead):
                self._reading = True
                self._requests.put(True)
        try:
            return self._results.get(timeout=max(timeout_s, 0.0))
        except queue.Empty:
            return None

    def close(self, timeout_s: float = 2.0) -> bool:
        """Stop the thread. False if a read still waits: then do not release the capture.

        After False, the reader thread releases the capture when the read returns.
        """
        with self._state:
            self._ahead = 0
            if not self._state.wait_for(lambda: not self._reading, timeout_s):
                self._abandoned = True
                return False
        self._requests.put(False)
        self._thread.join(timeout_s)
        return not self._thread.is_alive()

    @property
    def abandoned(self) -> bool:
        """True if close() left a read that still waits (see the module text)."""
        return self._abandoned
