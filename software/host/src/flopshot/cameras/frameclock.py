"""The frame clock: the time and the number of each frame of a camera that streams (issue #603).

The arrival of a frame does not tell its time. Windows gives the frames in blocks of 16.00 ms: the
sample time (``stamp``) of a frame is the end of the block in which the frame ended, thus one or
two frames share a block. But the period of the camera is constant. Thus the frames end on a
straight line, and each stamp is 0 to 16 ms above that line. The clock finds the LOWER line that
touches the stamps from below (a mean line is 8 ms later). Measured on the cameras of the owner
(30 December 2026): the exposure of a frame ends approximately 0.2 ms before the line.

- **Start** (state ``search``): the clock looks for the lines that agree with the stamps. The state
  is ``locked`` after 1 s without a loss (sooner if the period is known from before). Before that,
  the times are not sure: they are up to 16 ms late at the first frame, and 7 ms after 0.1 s.
- **Locked**: the period comes from the last 20 s, the position of the line from the last 3 s.
- **Loss**: Windows marks the first frame after a loss, but does not tell how many frames are gone.
  The line tells it, but one stamp can agree with two numbers. The next frames decide: each wrong
  number puts one of them out of its block. Until then the clock holds the frames, ``HOLD_NS`` at
  most. Then it gives them with the most probable number and ``sure`` False. ``sure`` stays False
  until the stamps of the next frames permit no other number.
- **The limits of ``sure``** (simulation, 30 x 30 s): with groups of losses each 3 s or each 0.5 s,
  no sure frame was more than 2 ms wrong. If 5 % of the blocks are late, 0.2 % were wrong by one
  period, for 1.4 s at most. If Windows does not mark a loss, up to 12 frames after it were wrong.
- **A long pause**: the position of the line is not used again, only the period. A new period (a new
  exposure setting) or a new stream needs ``restart``. If the caller does not tell it, the stamps do
  not agree with the line any more, and the clock starts again by itself.

A stamp can be late (the computer had other work), but never early. Thus a stamp below the line is
strong evidence, a stamp above the block is weak evidence.

``StampCheck`` tells if the stamps are on the clock of the arrivals: the frame clock cannot find it.

Pure code: no thread and no clock of its own. The caller gives each time.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np

#: The time blocks of the stamps.
BLOCK_NS = 16_000_000
#: The longest time that a frame waits for the frames after it.
HOLD_NS = 100_000_000
#: The period is known from before: the clock is ``locked`` when the error is less than this.
GOOD_ERROR_NS = 1_000_000
#: No frame for this time: find the position of the line again.
LONG_PAUSE_NS = 1_500_000_000
#: The stamps for the position of the line, and for the period.
PHASE_NS = 3_000_000_000
PERIOD_NS = 20_000_000_000
#: A stamp this much below the line, or above its block, is still normal.
EARLY_NS = 350_000
LATE_NS = 1_500_000
#: One number is sure when the next best number is worse by this.
MARGIN_NS = 4_500_000
NO_MARK_NS = 8_000_000
#: Two stamps nearer than this are in one block.
SAME_BLOCK_NS = 1_000_000
#: The most that one late stamp counts against a number, and one early stamp.
LATE_CAP_NS = 4_000_000
EARLY_CAP_NS = 12_000_000
#: The period of a camera changes very little (temperature): the range after a long pause.
PERIOD_DRIFT = 3e-5
#: The period is calculated again after this number of frames.
FIT_EVERY = 30
#: One stamp (the lowest) stands for this number of old frames.
SEGMENT = 64
SEARCH_LINES = 65
#: The real period is usually nearer to the nominal one than this (8.290 and 8.333 ms).
NOMINAL_ERROR = 0.01
#: The search needs the frames of this time, or fewer if the period is known from before.
SEARCH_NS = 1_000_000_000
SEARCH_LEAST = 30  # with a period of 8.29 ms, one of them is less than 0.6 ms above the line
#: This number of late or early groups: the line is wrong, search again.
BAD_HOLDS = 4
#: After a number that was not sure: this many blocks must be too late for the number before it.
DOUBT_BLOCKS = 2
#: This number of losses in ``PERIOD_NS`` that Windows did not mark: the period is wrong. A wrong
#: period looks like a loss at regular times.
NO_MARK_LOSSES = 3
#: This number of normal frames in a row: the line is good.
NORMAL_FRAMES = 20
#: A search that found no line after this number of frames forgets the older half of them.
SEARCH_FRAMES = 240

#: ``StampCheck``: the last frames that count (2 s), the largest time from the arrival to a stamp
#: after it, and the largest time from the stamp to the arrival. In 463 143 frames of the bench,
#: the arrival was 0.28 ms to 110 ms after the stamp, and in each group of 240 frames the shortest
#: time was 0.7 ms or less.
CHECK_FRAMES = 240
CHECK_EARLY_NS = 1_000_000
CHECK_LATE_NS = 25_000_000
#: This part of the frames with a stamp after the arrival: the stamps are wrong.
CHECK_EARLY_PART = 0.25

State = Literal["search", "locked"]


@dataclass(frozen=True, slots=True)
class TimedFrame:
    """One frame with its time. ``item``: what the caller gave to ``add``."""

    item: Any
    number: int  # counts the frames of the camera, also the lost ones
    line_ns: int  # strictly increasing; never later than the stamp, if the stamps increase
    lost_before: int
    sure: bool  # the number of the lost frames is sure, and the time is better than 1 ms


@dataclass(slots=True)
class _Waiting:
    item: Any
    stamp: float


@dataclass(slots=True)
class _Doubt:
    """After a number that was not sure: what the stamps say about the two numbers near it."""

    not_higher: bool = False  # a stamp is before the line of the next number
    late_blocks: int = 0  # they are after the block of the number before (one can be only late)
    last_late: float = -np.inf


class StampCheck:
    """Whether the stamps are on the clock of the arrivals. One late frame does not count: the
    stamps are wrong only if many stamps are after their arrival, or if all of them are old."""

    def __init__(self) -> None:
        self._delays: deque[int] = deque()
        # Counted at each frame: a loop over all of them for each frame is slow (issue #675).
        self._early = 0  # with a stamp after the arrival
        self._in_time = 0  # with a stamp that is not old (also the early ones)

    def add(self, stamp_ns: int, arrival_ns: int) -> None:
        delay = arrival_ns - stamp_ns
        self._delays.append(delay)
        self._early += delay < -CHECK_EARLY_NS
        self._in_time += delay <= CHECK_LATE_NS
        if len(self._delays) > CHECK_FRAMES:
            old = self._delays.popleft()
            self._early -= old < -CHECK_EARLY_NS
            self._in_time -= old <= CHECK_LATE_NS

    @property
    def good(self) -> bool:
        """The frames up to now show that the stamps are correct."""
        return self._in_time > 0 and self._early < CHECK_EARLY_PART * len(self._delays)

    @property
    def wrong(self) -> bool:
        """The stamps were not good for ``CHECK_FRAMES`` frames."""
        return len(self._delays) == CHECK_FRAMES and not self.good


class FrameClock:
    """``add`` each frame in its sequence; it gives the frames that are complete."""

    def __init__(self, nominal_period_ns: float) -> None:
        if not nominal_period_ns > 0:
            raise ValueError(f"bad period {nominal_period_ns!r}")
        self._nominal = float(nominal_period_ns)
        self._origin: int | None = None  # the stamps are kept as a distance from the first one
        self._last_line_ns: int | None = None
        self._number = -1  # of the last frame that went out
        self._last_stamp = 0.0
        self._last_sure = True
        self._doubt: _Doubt | None = None
        self.lost = 0  # all the lost frames since the start
        self.not_sure = 0  # frames that went out with ``sure`` False while the clock was locked
        self.locks = 0
        #: The frames that wait: (least number of lost frames, gap possible, frames in sequence).
        self._runs: list[tuple[int, bool, list[_Waiting]]] = []
        self._held_since: int | None = None
        self._period: float | None = None
        self._period_error: float | None = None  # not None: the period is known from before
        self._locked = False
        self._forget(False)

    # ----- state ----------------------------------------------------------------------------

    @property
    def state(self) -> State:
        return "locked" if self._locked else "search"

    @property
    def period_ns(self) -> float | None:
        """The measured period, or None if it is not known yet."""
        return self._period

    @property
    def error_ns(self) -> float | None:
        """``search``: the largest possible error of the line at this time, if known."""
        return self._error

    @property
    def hold_until_ns(self) -> int | None:
        """Frames wait: call ``expire`` at this time. None: no frame waits."""
        return None if self._held_since is None else self._held_since + HOLD_NS

    def restart(self) -> None:
        """The period can be another one from now on (a new exposure setting). The numbers go on.
        First call ``flush``."""
        self._forget(False)

    def _forget(self, keep_period: bool) -> None:
        """Start the search. ``keep_period``: search only near the period of now."""
        if not keep_period:
            self._period, self._period_error = None, None
        elif self._locked:
            points = self._low or self._recent
            assert self._period is not None
            frames = max(self._number - points[0][0], 1)
            self._period_error = GOOD_ERROR_NS / frames + PERIOD_DRIFT * self._period
        elif self._period_error is None:
            self._period = None  # only the first guess of a search
        self._locked = False
        self._doubt = None
        self._phase = 0.0  # the line of frame 0
        self._error: float | None = None
        self._recent: deque[tuple[int, float]] = deque()
        self._low: deque[tuple[int, float]] = deque()  # the lowest stamp of each old segment
        self._segment: list[tuple[int, float]] = []
        self._fit_in = FIT_EVERY
        self._bad_holds = self._normal = 0
        self._no_mark: deque[float] = deque()  # the losses without a mark or a hint

    # ----- frames ---------------------------------------------------------------------------

    def add(
        self,
        stamp_ns: int,
        arrival_ns: int,
        discontinuity: bool,
        item: Any = None,
        *,
        gap_possible: bool = False,
    ) -> list[TimedFrame]:
        """``discontinuity``: one frame or more is lost directly before this one.
        ``gap_possible``: perhaps (the caller knows of a loss near this frame)."""
        first = self._origin is None
        if self._origin is None:
            self._origin = stamp_ns
        new = _Waiting(item, float(stamp_ns - self._origin))
        pause = new.stamp - self._last_stamp
        self._last_stamp = new.stamp
        if first:
            return [self._search(new, 0)]
        if pause > LONG_PAUSE_NS:
            out = self.flush()
            self._forget(True)
            out.append(self._search(new, self._lost_by_time(pause, 1)))
            return out
        least = 1 if discontinuity else 0
        if not self._locked:
            if least or gap_possible or pause > HOLD_NS:
                lost = self._lost_by_time(pause, least)
                if lost:
                    self._forget(True)
                return [self._search(new, lost)]
            return [self._search(new, 0)]
        if not self._runs and not least and not gap_possible:
            above = new.stamp - self._line(self._number + 1)
            if -EARLY_NS <= above <= BLOCK_NS + LATE_NS:
                self._normal += 1
                if self._normal >= NORMAL_FRAMES:
                    self._bad_holds = 0
                return [self._release(new, self._number + 1, True)]
        self._normal = 0
        # The number is not clear: wait for the next frames.
        if self._runs and not least and not gap_possible:
            self._runs[-1][2].append(new)
        else:
            self._runs.append((least, gap_possible, [new]))
        if self._held_since is None:
            self._held_since = arrival_ns
        out = self._decide(False)
        out.extend(self.expire(arrival_ns))
        return out

    def expire(self, now_ns: int) -> list[TimedFrame]:
        """The frames that waited for ``HOLD_NS``. Call it also when no frame arrives."""
        if self._held_since is None or now_ns - self._held_since < HOLD_NS:
            return []
        return self.flush()

    def flush(self) -> list[TimedFrame]:
        """All the frames that wait, with their most probable numbers."""
        return self._decide(True)

    # ----- the number after a loss ----------------------------------------------------------

    def _decide(self, now: bool) -> list[TimedFrame]:
        out: list[TimedFrame] = []
        while self._runs and self._locked:
            least, hint, run = self._runs[0]
            number, sure, cost = self._number_of(run, least)
            if not sure and not now:
                return out
            if sure and not least and not hint and number > self._number + 1:
                self._no_mark.append(run[0].stamp)
            for i, waiting in enumerate(run):
                out.append(self._release(waiting, number + i, sure))
            self._runs.pop(0)
            while self._no_mark and self._no_mark[0] < run[0].stamp - PERIOD_NS:
                self._no_mark.popleft()
            self._bad_holds = self._bad_holds + 1 if cost > LATE_NS * len(run) else 0
            if len(self._no_mark) >= NO_MARK_LOSSES:
                self._forget(False)
            elif self._bad_holds >= BAD_HOLDS:  # the stamps do not agree with the line
                self._forget(True)
        for least, _, run in self._runs:  # the clock started again above
            for i, waiting in enumerate(run):
                out.append(self._search(waiting, 0 if i else least))
        self._runs.clear()
        self._held_since = None
        return out

    def _in_doubt(self, stamp: float, above: float) -> bool:
        """Whether the stamps after a number that was not sure still permit another number."""
        doubt = self._doubt
        if doubt is None:
            return False
        assert self._period is not None
        if above - self._period < -EARLY_NS:
            doubt.not_higher = True
        late = above + self._period > BLOCK_NS + LATE_NS
        if late and stamp - doubt.last_late > SAME_BLOCK_NS:
            doubt.late_blocks += 1
            doubt.last_late = stamp
        if doubt.not_higher and doubt.late_blocks >= DOUBT_BLOCKS:
            self._doubt = None
        return self._doubt is not None

    def _number_of(self, run: Sequence[_Waiting], least: int) -> tuple[int, bool, float]:
        """The number of the first frame of ``run``, whether it is sure, and its cost (ns)."""
        assert self._period is not None
        # After a number that was not sure, this one can be nearer than ``least`` tells.
        lowest = self._number + 1 + (least if self._last_sure else 0)
        first = run[0].stamp - self._phase
        low = int(np.floor((first - BLOCK_NS - LATE_NS) / self._period))
        high = int(np.floor((first + EARLY_NS) / self._period))
        # ``low - 1``: a late stamp. Without a mark, no loss at all is also possible.
        numbers = {n for n in range(low - 1, high + 1) if n >= lowest}
        if not least or not numbers:
            numbers.add(lowest)
        # Windows marks a loss: a loss without a mark needs more evidence than a late stamp.
        costs = sorted(
            (self._cost(run, n) + (0 if least or n == lowest else NO_MARK_NS), n) for n in numbers
        )
        best, number = costs[0]
        sure = len(costs) == 1 or costs[1][0] - best >= MARGIN_NS
        return number, sure, best

    def _cost(self, run: Sequence[_Waiting], number: int) -> float:
        cost, block = 0.0, -np.inf
        for i, waiting in enumerate(run):
            above = waiting.stamp - self._line(number + i)
            if above < -EARLY_NS:
                cost += min(3 * -above, EARLY_CAP_NS)
            elif above > BLOCK_NS and waiting.stamp - block > SAME_BLOCK_NS:
                cost += min(above - BLOCK_NS, LATE_CAP_NS)  # one time for each late block
            block = waiting.stamp
        return cost

    # ----- the line -------------------------------------------------------------------------

    def _guess(self) -> float:
        return self._period or self._nominal

    def _lost_by_time(self, pause: float, least: int) -> int:
        return max(least, round(pause / self._guess()) - 1)

    def _line(self, number: int) -> float:
        assert self._period is not None
        return self._phase + number * self._period

    def _release(self, waiting: _Waiting, number: int, sure: bool) -> TimedFrame:
        """Locked: the frame gets its number, and the line gets the stamp."""
        assert self._period is not None
        above = waiting.stamp - self._line(number)
        if not sure:
            self._doubt = _Doubt()
        if self._in_doubt(waiting.stamp, above):
            sure = False
        if above < 0 and sure:
            self._phase += above  # a stamp is never early
        frame = self._give(waiting, number, self._line(number), sure)
        if not sure:
            self.not_sure += 1
            return frame  # the line does not learn from it
        self._recent.append((number, waiting.stamp))
        while self._recent[0][1] < waiting.stamp - PHASE_NS:
            self._segment.append(self._recent.popleft())
            if len(self._segment) >= SEGMENT:
                period = self._period
                self._low.append(min(self._segment, key=lambda p: p[1] - p[0] * period))
                self._segment.clear()
        while self._low and self._low[0][1] < waiting.stamp - PERIOD_NS:
            self._low.popleft()
        self._fit_in -= 1
        if self._fit_in <= 0:
            self._fit()
        return frame

    def _fit(self) -> None:
        self._fit_in = FIT_EVERY
        points = np.array([*self._low, *self._recent])
        self._period = _lower_slope(points, self._guess())
        recent = points[len(self._low) :]
        self._phase = float((recent[:, 1] - recent[:, 0] * self._period).min())

    def _search(self, waiting: _Waiting, lost: int) -> TimedFrame:
        """The state ``search``: look for the lines that agree with the stamps."""
        number = self._number + 1 + lost
        self._recent.append((number, waiting.stamp))
        count = len(self._recent)
        if count > SEARCH_FRAMES:
            for _ in range(count // 2):
                self._recent.popleft()
        if count >= SEARCH_LEAST and count % 4 == 0:
            self._search_lines()
        points = self._recent
        period = self._period if self._period is not None else self._guess()
        line = min(s + (number - n) * period for n, s in points)
        return self._give(waiting, number, line, self._locked and lost == 0)

    def _search_lines(self) -> None:
        points = np.array(self._recent)
        x, stamps = points[:, 0] - points[-1, 0], points[:, 1]
        span = -x[0]
        if self._period is not None and self._period_error is not None:
            half, middle = self._period_error, self._period
        else:
            half = 1.05 * BLOCK_NS / span
            middle = (stamps[-1] - stamps[0]) / span
        periods = middle + half * np.linspace(-1, 1, SEARCH_LINES)
        above = stamps - periods[:, None] * x
        low = above.min(axis=1)
        high = above.max(axis=1)
        agree = high - low <= BLOCK_NS + EARLY_NS
        if not agree.any():  # perhaps a late block: without the highest stamps
            out = 2 + len(stamps) // 50
            high = np.partition(above, -1 - out, axis=1)[:, -1 - out]
            agree = high - low <= BLOCK_NS + EARLY_NS
        if not agree.any():
            self._error = None
            if self._period_error is not None and len(stamps) >= SEARCH_FRAMES // 2:
                self._period = self._period_error = None  # the period changed
            return
        # Few frames agree with very different periods: the nominal one is a better guess.
        near = agree & (np.abs(periods - self._nominal) < NOMINAL_ERROR * self._nominal)
        if self._period_error is None and near.any():
            agree = near
        # Of the lines that agree: the one that is highest in the middle of the points.
        best = int(np.argmax(np.where(agree, low + periods * x.mean(), -np.inf)))
        self._error = float(
            max(low[agree].max() - low[best], low[best] - (high[agree] - BLOCK_NS).min())
        )
        period = float(periods[best])
        if self._period_error is None:
            self._period = period
        # The largest possible error is much larger than the usual one: with a new period, the time
        # decides (99.9 % of the simulated starts had less than 1 ms after ``SEARCH_NS``).
        good = self._error < GOOD_ERROR_NS and self._period_error is not None
        if good or stamps[-1] - stamps[0] >= SEARCH_NS:
            self._locked, self._period = True, period
            self.locks += 1
            self._phase = float(low[best] - points[-1, 0] * self._period)

    def _give(self, waiting: _Waiting, number: int, line: float, sure: bool) -> TimedFrame:
        assert self._origin is not None
        line_ns = self._origin + round(line)
        if self._last_line_ns is not None and line_ns <= self._last_line_ns:
            line_ns = self._last_line_ns + 1000
        lost = number - self._number - 1
        self._last_line_ns, self._number, self._last_sure = line_ns, number, sure
        self.lost += lost
        return TimedFrame(waiting.item, number, line_ns, lost, sure)


def _lower_slope(points: np.ndarray, slope: float) -> float:
    """The slope of the line below all the points that touches them on the two sides of the
    middle (an edge of the lower convex hull). ``slope``: approximately the result."""
    x = points[:, 0] - points[0, 0]
    y = points[:, 1] - points[0, 1] - slope * x
    near = y <= y.min() + BLOCK_NS / 2  # only low points can be on the edge
    hull: list[tuple[float, float]] = []
    for px, py in zip(x[near].tolist(), y[near].tolist(), strict=True):
        while len(hull) > 1:
            (ax, ay), (bx, by) = hull[-2], hull[-1]
            if (by - ay) * (px - ax) < (py - ay) * (bx - ax):
                break
            hull.pop()
        hull.append((px, py))
    middle = x[-1] / 2
    for (ax, ay), (bx, by) in zip(hull, hull[1:], strict=False):
        if ax <= middle <= bx:
            return slope + (by - ay) / (bx - ax)
    return slope
