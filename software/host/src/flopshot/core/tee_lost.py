"""The watch frames of a run whose ``watch`` start record was lost (issue #585). Qt-free.

In trigger mode each watch frame is a camera frame. Without the start record the core has no
watch run (``flopshot.core.tee.WatchRun``), thus it does not know the schedule of the frames: no
shot takes them and no run does. They then leave the rings as orphan frames, about 38 each
second. The folder ``orphans`` is for the frames of a shot whose records were lost. This class
tells which frames without a shot are frames of such a run, from two facts:

- **A record tells it** (a ``watch`` tick record, or a ``state`` record with ``watch`` true) while
  no run is open. The gate is closed while watch frames run (firmware rules R12 and R13), thus no
  shot can start. A tick record gives the number of frames since the start: the start was not
  earlier than that number of periods before it. Each frame from that time on is a watch frame.
  Each error of this time (a late record, frames that the firmware skipped) makes it later: then
  a watch frame stays as an orphan frame, but no frame of a shot is dropped.
- **The link is lost while the gate can be open.** No record comes. At most one shot is possible: it
  closes the gate, and only the app opens the gate. The frames of that shot come before the watch
  frames that follow it. Thus the first ``DOUBT_KEEP`` frames of each camera stay orphan frames, and
  the later ones are dropped.

The times are app times in ns. Only the core thread uses this class.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

from flopshot.cameras.interface import CameraId, Frame

#: The orphan frames of each camera that stay while no record tells what the controller does. A
#: shot has one camera trigger (controller-link.md, ``camera_trigger_us``).
DOUBT_KEEP = 20
#: The frames of a span leave the rings up to 5 s after their time (``cameras/ring.py``). After
#: this time the count of the span is complete.
REPORT_AFTER_NS = 8_000_000_000
#: Keep the recent spans.
KEEP_SPANS = 16

LOST_TEXT = (
    "The start record of the watch frames was lost. The app did not write {n} watch frames of this "
    "time to the folder 'orphans'."
)


@dataclass(slots=True)
class LostSpan:
    """A time with watch frames that belong to no run (``proved``), or possibly (else)."""

    first_ns: int
    proved: bool
    last_ns: int | None = None  # None: it continues
    ticks: bool = False  # a tick record came: the start record is lost, not only late
    kept: dict[CameraId, int] = field(default_factory=dict)
    dropped: int = 0

    def has(self, t_ns: int) -> bool:
        return self.first_ns <= t_ns and (self.last_ns is None or t_ns <= self.last_ns)


class LostStarts:
    def __init__(self) -> None:
        self.spans: deque[LostSpan] = deque(maxlen=KEEP_SPANS)
        self._floor_ns = 0  # the last end of the watch frames, or the trigger of a shot

    def _open(self) -> LostSpan | None:
        span = self.spans[-1] if self.spans else None
        return span if span is not None and span.last_ns is None else None

    def watch_runs(self, t_ns: int, frames: int | None = None, period_ns: int = 0) -> None:
        """A record of ``t_ns`` tells that watch frames run, and no run is open. ``frames``: of a
        tick record."""
        first = max(t_ns - (frames or 0) * period_ns, self._floor_ns)
        span = self._open()
        if span is None or not span.proved:
            if span is not None:
                span.last_ns = t_ns
            span = LostSpan(first, True)
            self.spans.append(span)
        span.first_ns = min(span.first_ns, first)
        span.ticks = span.ticks or frames is not None

    def link_lost(self, t_ns: int) -> None:
        """The link is lost, no run is open, and the controller can make watch frames before the
        link is back. The gate possibly closed some time before the loss was seen."""
        if self._open() is None:
            self.spans.append(LostSpan(min(t_ns, self._floor_ns or t_ns), False))

    def started(self) -> None:
        """A ``watch`` start record: a start record that was only late gives no lost span."""
        span = self._open()
        if span is not None and span.proved and not span.ticks and not span.dropped:
            self.spans.pop()

    def ended(self, t_ns: int, more_ns: int) -> None:
        """The end of the watch frames, the arm or a shot. ``more_ns``: the last watch frames can
        come this much later (0 if a shot can follow)."""
        span = self._open()
        if span is not None:
            span.last_ns = t_ns + more_ns
        self._floor_ns = max(self._floor_ns, t_ns)

    def drop(self, frame: Frame) -> bool:
        """A trigger-mode frame that no shot and no run took: True if it is not an orphan frame.
        Call it once for each frame: it counts."""
        spans = [s for s in self.spans if s.has(frame.t_ns)]
        span = next((s for s in spans if s.proved), spans[0] if spans else None)
        if span is None:
            return False
        if not span.proved:
            kept = span.kept.get(frame.camera, 0)
            if kept < DOUBT_KEEP:
                span.kept[frame.camera] = kept + 1
                return False
        span.dropped += 1
        return True

    def report(self, now_ns: int | None = None) -> int:
        """The dropped frames of the spans that are complete (``now_ns`` None: of all). It
        removes these spans."""
        n = 0
        for span in list(self.spans):
            last = span.last_ns
            if now_ns is None or (last is not None and now_ns - last > REPORT_AFTER_NS):
                self.spans.remove(span)
                n += span.dropped
        return n
