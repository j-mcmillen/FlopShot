"""The watch frames of a run whose ``watch`` start record was lost (issue #585). Qt-free.

In trigger mode each watch frame is a camera frame. Without the start record the core has no
watch run (``flopshot.core.tee.WatchRun``), thus it does not know the schedule of the frames: no
shot takes them and no run does. They then leave the rings as orphan frames, about 38 each
second. The folder ``orphans`` is for the frames of a shot whose records were lost. This class
tells which frames without a shot are frames of such a run (a "span"), from two facts:

- **A record tells it** (a ``watch`` tick record, or a ``state`` record with ``watch`` true) while
  no run is open. The gate is closed while watch frames run (firmware rules R12 and R13), thus no
  shot can start. A tick record gives the number of frames since the start, thus the time of the
  start (at most one period too early). The span starts at that time plus the known camera delay.
- **The link is lost while no run is open.** No record comes. At most one shot is possible: it
  closes the gate, and only the app opens the gate.

**The time alone does not decide.** The frame of a shot comes one camera delay after its trigger,
and it can come late: then its time can be in a span, also in one that a record proved. But a shot
gives one frame for each camera (the firmware gives one camera trigger for each shot), and it comes
before the watch frames that follow it. Thus the first frames of each camera in each span always
stay orphan frames: ``SHOT_KEEP`` in a proved span, ``DOUBT_KEEP`` in the other one. A request to
open the gate, an end of the arm, a shot and a lost link end a span: the next one keeps its first
frames again.

What this guarantees: this class never drops the first ``SHOT_KEEP`` frames of a camera after the
last known end of the watch frames. What it does not guarantee: if more frames than that come
between that end and the frame of a shot, in one span, it drops the frame of the shot.

The times are app times in ns. Only the core thread uses this class.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from flopshot.cameras.interface import CameraId, Frame

#: The first frames of each camera in a proved span stay orphan frames: one can be the frame of a
#: shot. A shot has one camera trigger (controller-link.md, ``camera_trigger_us``); 2 is a margin.
SHOT_KEEP = 2
#: The same while no record tells what the controller does.
DOUBT_KEEP = 20
#: The frames of a span leave the rings up to 5 s after their time (``cameras/ring.py``). After
#: this time the count of the span is complete.
REPORT_AFTER_NS = 8_000_000_000

LOST_TEXT = (
    "The start record of the watch frames was lost. The app did not write {n} watch frames to the "
    "folder 'orphans'. No action is necessary for them."
)


@dataclass(slots=True)
class LostSpan:
    """A time with watch frames that belong to no run (``proved``), or possibly (else)."""

    first_ns: int  # proved: the time of the first camera trigger, not of its frame
    proved: bool
    last_ns: int | None = None  # None: it continues
    ticks: bool = False  # a tick record came: the start record is lost, not only late
    kept: dict[CameraId, int] = field(default_factory=dict)
    dropped: dict[CameraId, int] = field(default_factory=dict)
    dropped_ns: tuple[int, int] = (0, 0)  # the first and the last dropped frame

    @property
    def count(self) -> int:
        return sum(self.dropped.values())


class LostStarts:
    """``delay_ns``: the first watch frame of a camera comes this much, or more, after its camera
    trigger (the known camera delay minus a margin; 0 if it is not known)."""

    def __init__(self, delay_ns: Callable[[CameraId], int]) -> None:
        self.spans: list[LostSpan] = []  # ``report`` removes them
        self._delay_ns = delay_ns
        self._floor_ns = 0  # the last end of the watch frames, or the trigger of a shot

    def _open(self) -> LostSpan | None:
        span = self.spans[-1] if self.spans else None
        return span if span is not None and span.last_ns is None else None

    def _has(self, span: LostSpan, frame: Frame) -> bool:
        first = span.first_ns + (self._delay_ns(frame.camera) if span.proved else 0)
        return first <= frame.t_ns and (span.last_ns is None or frame.t_ns <= span.last_ns)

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
        span = self._open()
        if span is None:
            self.spans.append(LostSpan(min(t_ns, self._floor_ns or t_ns), False))
        elif span.proved:  # the records proved it only up to now
            span.last_ns = t_ns
            self.spans.append(LostSpan(t_ns, False))

    def started(self) -> None:
        """A ``watch`` start record: a start record that was only late gives no lost span."""
        span = self._open()
        if span is not None and span.proved and not span.ticks and not span.dropped:
            self.spans.pop()

    def ended(self, t_ns: int, more_ns: int) -> None:
        """The end of the watch frames, the arm or a shot, or a request to open the gate.
        ``more_ns``: the last watch frames can come this much later (0 if a shot can follow)."""
        span = self._open()
        if span is not None:
            span.last_ns = t_ns + more_ns
        self._floor_ns = max(self._floor_ns, t_ns)

    def drop(self, frame: Frame) -> bool:
        """A trigger-mode frame that no shot and no run took: True if it is not an orphan frame.
        Call it once for each frame, in the sequence of the frames of a camera: it counts."""
        spans = [s for s in self.spans if self._has(s, frame)]
        span = next((s for s in spans if s.proved), spans[0] if spans else None)
        if span is None:
            return False
        camera, t_ns = frame.camera, frame.t_ns
        kept = span.kept.get(camera, 0)
        if kept < (SHOT_KEEP if span.proved else DOUBT_KEEP):
            span.kept[camera] = kept + 1
            return False
        first, last = span.dropped_ns if span.dropped else (t_ns, t_ns)
        span.dropped_ns = min(first, t_ns), max(last, t_ns)
        span.dropped[camera] = span.dropped.get(camera, 0) + 1
        return True

    def report(self, now_ns: int | None = None) -> list[LostSpan]:
        """The spans with dropped frames that are complete (``now_ns`` None: all). It removes the
        complete spans."""
        done = [
            s
            for s in self.spans
            if now_ns is None or (s.last_ns is not None and now_ns - s.last_ns > REPORT_AFTER_NS)
        ]
        self.spans = [s for s in self.spans if all(s is not d for d in done)]
        return [s for s in done if s.dropped]
