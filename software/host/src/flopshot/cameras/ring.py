"""The ring of recent frames of one camera service, with a time limit and a memory limit.

Design section 7: frames that the core does not select stay in the camera service for 5 s;
then the core gives them to the storage writer as orphan frames. Thus a frame of the
trigger mode that leaves the ring without a `take` is "expired": the ring gives it back to
the caller, and the service tells the core. A frame of the stream mode that leaves the ring
is dropped without a report.

The stream mode keeps a shorter time, and a memory limit applies to the two modes. With the
JPEG frames of the Media Foundation layer (issue #603, 20 to 50 KB each) only the time counts.
With decoded frames (DirectShow, 1 MB each) the memory limit makes the time shorter: see
RING_MAX_BYTES. In stream mode the core must take its frames when the shot record arrives
(it has camera_trigger_us), not at the end of the shot.

The ring has a lock: the camera thread adds frames, the core thread queries and takes them.
"""

from __future__ import annotations

import threading
from bisect import bisect_left, bisect_right
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import islice, pairwise

from flopshot.cameras.interface import Frame

# Trigger mode: the time that a frame stays in the ring (design section 7, first value).
TRIGGER_KEEP_S = 5.0
# Stream mode: the time that a frame stays in the ring (shorter: see the module text).
STREAM_KEEP_S = 4.0
# Memory limit of the ring of ONE camera (the payloads only). It bounds the memory also
# when the keep time would need more. Effective keep time of the stream mode:
# - 1280x800 JPEG frames, one each 8.3 ms (a session in stream mode): the full 4 s, 480 frames
#   = 10 to 24 MB (20 KB for a dark frame, 50 KB for a light one);
# - 1280x800 8-bit grey (1,024,000 bytes each), one each 8 ms (stream mode with DirectShow,
#   issue #532): 262 frames = 2.1 s only;
# - 1280x800 8-bit grey at 10 fps (the camera calibration): the full 4 s (41 MB).
RING_MAX_BYTES = 256 * 1024 * 1024


@dataclass(frozen=True)
class RingLimits:
    trigger_keep_s: float = TRIGGER_KEEP_S
    stream_keep_s: float = STREAM_KEEP_S
    max_bytes: int = RING_MAX_BYTES

    def __post_init__(self) -> None:
        if self.trigger_keep_s <= 0 or self.stream_keep_s <= 0 or self.max_bytes <= 0:
            raise ValueError("the ring limits must be more than 0")


@dataclass(frozen=True, slots=True)
class _Entry:
    frame: Frame
    until_ns: int  # the frame leaves the ring after this time
    report: bool  # True: tell the core when it leaves without a take (trigger mode)


def _time(entry: _Entry) -> int:
    return entry.frame.t_ns


class FrameRing:
    """Recent frames of one camera, oldest first."""

    def __init__(self, limits: RingLimits | None = None) -> None:
        self.limits = limits or RingLimits()
        self._entries: deque[_Entry] = deque()
        self._bytes = 0
        # The end times are in sequence (a removed entry does not change that). Not so for a short
        # time after a change from the trigger mode (5 s) to the stream mode (4 s).
        self._in_sequence = True
        # The times of the frames are in sequence too, unless a layer gives a frame with an older
        # time: then a query looks at all the frames, until they are in sequence again.
        self._times_in_sequence = True
        self._lock = threading.Lock()
        self.dropped = 0  # stream-mode frames that left the ring
        self.expired = 0  # trigger-mode frames that left the ring without a take
        self._left_ns: int | None = None

    # ----- camera thread --------------------------------------------------------------------

    def push(self, frame: Frame, trigger_mode: bool) -> list[Frame]:
        """Add a frame. Returns the trigger-mode frames that the memory limit pushed out.

        The keep time starts at ``t_ns``: it can be 0.1 s before the frame comes (frameclock.py),
        which does not matter for a time of 4 s."""
        keep_s = self.limits.trigger_keep_s if trigger_mode else self.limits.stream_keep_s
        entry = _Entry(frame, frame.t_ns + round(keep_s * 1e9), trigger_mode)
        out: list[Frame] = []
        with self._lock:
            if self._entries and entry.until_ns < self._entries[-1].until_ns:
                self._in_sequence = False
            if not self._entries:
                self._times_in_sequence = True
            elif frame.t_ns < self._entries[-1].frame.t_ns:
                self._times_in_sequence = False
            self._entries.append(entry)
            self._bytes += frame.nbytes
            # Keep the newest frame also if it alone is larger than the limit.
            while self._bytes > self.limits.max_bytes and len(self._entries) > 1:
                self._leave(self._entries.popleft(), out)
        return out

    def expire(self, now_ns: int) -> list[Frame]:
        """Remove the frames whose time is over. Returns the trigger-mode frames among them."""
        out: list[Frame] = []
        with self._lock:
            if self._in_sequence:  # only the oldest entries can be over (issue #604)
                while self._entries and self._entries[0].until_ns < now_ns:
                    self._leave(self._entries.popleft(), out)
                return out
            keep: deque[_Entry] = deque()
            for entry in self._entries:
                if entry.until_ns < now_ns:
                    self._leave(entry, out)
                else:
                    keep.append(entry)
            self._entries = keep
            self._in_sequence = all(a.until_ns <= b.until_ns for a, b in pairwise(keep))
        return out

    def stop_reports(self, since_ns: int) -> int:
        """Frames with t_ns >= since_ns leave the ring without a report (as stream frames).

        For a camera that streams in trigger mode: its frames are not orphans. Returns the
        number of frames changed.
        """
        changed = 0
        with self._lock:
            for i, entry in enumerate(self._entries):
                if entry.report and entry.frame.t_ns >= since_ns:
                    self._entries[i] = _Entry(entry.frame, entry.until_ns, False)
                    changed += 1
        return changed

    def remove_all(self) -> list[Frame]:
        """Empty the ring. Returns the trigger-mode frames that no one took."""
        out: list[Frame] = []
        with self._lock:
            while self._entries:
                self._leave(self._entries.popleft(), out)
        return out

    def _leave(self, entry: _Entry, out: list[Frame]) -> None:
        self._bytes -= entry.frame.nbytes
        self._left_ns = max(entry.frame.t_ns, self._left_ns or 0)
        if entry.report:
            self.expired += 1
            out.append(entry.frame)
        else:
            self.dropped += 1

    # ----- core thread ----------------------------------------------------------------------

    def _places(self, t0_ns: int, t1_ns: int) -> Sequence[int]:
        """The places of the frames with t0_ns <= t_ns <= t1_ns, oldest first. With the lock."""
        entries = self._entries
        if self._times_in_sequence:  # no loop over the 480 frames of the ring (issue #675)
            first = bisect_left(entries, t0_ns, key=_time)
            return range(first, bisect_right(entries, t1_ns, lo=first, key=_time))
        times = [e.frame.t_ns for e in entries]
        self._times_in_sequence = all(a <= b for a, b in pairwise(times))
        return [i for i, t in enumerate(times) if t0_ns <= t <= t1_ns]

    def between(self, t0_ns: int, t1_ns: int) -> list[Frame]:
        """The frames with t0_ns <= t_ns <= t1_ns, oldest first. They stay in the ring."""
        with self._lock:
            places = self._places(t0_ns, t1_ns)
            if isinstance(places, range):
                return [e.frame for e in islice(self._entries, places.start, places.stop)]
            return [self._entries[i].frame for i in places]

    def first_between(self, t0_ns: int, t1_ns: int) -> Frame | None:
        with self._lock:
            for i in self._places(t0_ns, t1_ns):
                return self._entries[i].frame
        return None

    def take(self, sequence: int) -> Frame | None:
        """Remove the frame with this sequence number and give it. None if it is not there.

        A frame that was taken does not expire: the core uses it for one shot.
        """
        with self._lock:
            for i, entry in enumerate(self._entries):
                if entry.frame.sequence == sequence:
                    del self._entries[i]
                    self._bytes -= entry.frame.nbytes
                    return entry.frame
        return None

    def take_first_between(self, t0_ns: int, t1_ns: int) -> Frame | None:
        """Find and take the first frame of a time window in one step (design 7, step 4)."""
        with self._lock:
            for i in self._places(t0_ns, t1_ns):
                frame = self._entries[i].frame
                del self._entries[i]
                self._bytes -= frame.nbytes
                return frame
        return None

    def left_ns(self) -> int | None:
        """The time of the newest frame that left the ring without a take. None: no frame did."""
        with self._lock:
            return self._left_ns

    def latest(self) -> Frame | None:
        with self._lock:
            return self._entries[-1].frame if self._entries else None

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    @property
    def nbytes(self) -> int:
        with self._lock:
            return self._bytes
