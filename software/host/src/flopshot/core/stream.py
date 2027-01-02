"""The frames of one shot of a camera in stream mode (issue #512, format section 5.7).

A camera in stream mode exposes all the time, and the controller only records the edges of its
shutter signal. The flashes of one shot are in two or more frames, and a flash can fall between
two exposures. This module finds, for one camera and one shot, which frame belongs to which
exposure and which flashes are in it. Pure code: no threads, no clock, no ring.

1. **Shutter times** (``shutter_of``). The record has the first 16 edges of the shot: about
   8 exposures. The time of an edge is good, but its direction is frequently wrong (issue #503).
   Thus the direction is not used as it is. The edges of a camera repeat with the period of the
   camera, in two groups (open and close). ``OpenRule`` tells how the code selects the group of
   the openings. The period then gives the exposures before the first edge and after the last
   one.
2. **The frame of each exposure** (``match_frames``). A frame arrives on the computer some
   time after its shutter opened. The frame times and the period give this delay, but only up to
   a whole number of periods. The light tells the number: the frames that are brighter than the
   slow baseline of the window (``brightness``) are those with a flash. Without light: the delay
   of an earlier shot of the session, else ``STREAM_DELAY_FIRST_MS``.
3. **The flash lists** (``stream_frames``). A flash belongs to the exposure that contains the
   middle of the flash. The result also tells how many frames have a light that does not agree
   with their flash lists (``StreamInfo.lit_without_flash``, ``flash_without_light``).

If the record has no usable shutter edges (``camera_sync`` ``delay``), the frames are selected by
their arrival time only (``Shutter`` None). The flash times of the controller and the levels of the
frames then give the flash lists (``flopshot.analysis.streamflash``, issue #533), but only if
exactly one relation agrees: the app does not guess. The number of the
missing frames is then an estimate (``missing_by_arrival``). It needs the period of the camera,
which the frames of the window alone cannot tell: a reader that is always too slow also gives
regular times. Thus the app keeps the period of the camera during the session (``CameraMemory``).
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np

from flopshot.analysis.clockflash import (
    EXPOSURE_TO_LINE_US,
    TIMES_ERROR_US,
    ClockTimes,
    FrameTime,
    clock_flash_times,
    compare_light,
    grid_of,
)
from flopshot.analysis.clockflash import SOURCE as FRAME_CLOCK
from flopshot.analysis.streamflash import flash_times
from flopshot.cameras.frame_times import clocked as is_clocked
from flopshot.cameras.interface import Frame
from flopshot.core.frame_pictures import mean_level
from flopshot.storage.fields import FLASH_KEY
from flopshot.storage.model import (
    BETWEEN_EXPOSURES,
    NO_SAVED_FRAME,
    FrameFlash,
    OutsideFlash,
    StreamInfo,
)

#: A camera period that is possible (us): 5 to 500 frames each second.
PERIOD_US = (2_000.0, 200_000.0)
#: An edge belongs to a group if it is this near to the period grid (us, part of the period).
EDGE_TOLERANCE_US = 60.0
EDGE_TOLERANCE_RATIO = 0.02
#: This part of the edges must agree with the period grid.
EDGES_GOOD_MIN = 0.75
#: A flash that is less than this before the opening or after the closing of an exposure is in it
#: (us). The least squares fit of the edges has a rounding error below 1 ns: without the tolerance,
#: a flash exactly on a border is frequently not in the exposure (issue #684).
BORDER_TOLERANCE_US = 0.001
#: A frame time can be this much earlier than the smallest delay (the clocks, the reader).
ARRIVAL_TOLERANCE_US = 500.0
#: The error of the relation of the clocks, for "a frame cannot arrive before its exposure ends".
CLOCK_TOLERANCE_US = 1_000.0
#: The exposure setting agrees with a length of the edges if the error is not more than this
#: (us). The real cameras had an error of 19 us (setting -7: 7812 us, edges 7831 us), and the
#: drivers give the exposure in steps of 100 us.
EXPOSURE_TOLERANCE_US = 100.0
#: A frame is lit if its mean level is above the slow baseline of the window by more than the
#: largest of: this number of grey levels, ``LIT_NOISE`` x the noise of the dark frames, and
#: ``LIT_PART`` x the brightest frame. One flash gave 1.8 to 3.6 levels in the first hits with
#: the real cameras, and the brightest frame (5 ball flashes) 27.
LIT_LEVEL = 0.2
LIT_NOISE = 4.0
LIT_PART = 0.04
#: The longest group of lit frames if the exposures of the flashes are not known (frames).
LIT_RUN = 10
#: The first baseline uses groups of this many more frames than the longest group of lit frames: a
#: dark frame stays in each group, also if some frames are lost.
DARK_FRAMES = 4
#: The period of the camera from its arrival times: the median of the times over this many frames,
#: in groups of two times this many (96 frames, 0.8 s at 8 ms). In a simulation with late frames
#: the error was -0.4 % to 0 % without lost frames, and at most 3 % too long with 10 % lost.
PERIOD_SPAN = 48
#: The groups start at each 8th frame.
PERIOD_STEP = 8

NO_FRAMES = "no frame of the stream window is in the camera ring"
#: Why frames of the window are missing (``StreamInfo.missing_reason``, issue #688).
MISSING_TEXT = {
    "reader_late": "the camera thread was late, or the camera gave no more frames",
    "disconnected": "the camera is not connected",
    "session_end": "the session ended before the end of the window",
    "reader_lost": "the camera reader lost them",
    "ring": "they left the memory of the camera service before the app read them",
}
NO_REFERENCE = "the time of the shot is not known (the shot record is lost)"


@dataclass(frozen=True, slots=True)
class Shutter:
    """The exposures of a camera: number ``k`` opens at ``first_open_us + k * period_us``."""

    first_open_us: float
    period_us: float
    exposure_us: float
    rule: str  # how the openings were selected: see ``shutter_of``

    def open_us(self, k: int) -> float:
        return self.first_open_us + k * self.period_us

    def close_us(self, k: int) -> float:
        return self.open_us(k) + self.exposure_us

    def exposure_at(self, t_us: float) -> int | None:
        """The number of the exposure that contains ``t_us``, or None (the shutter is closed)."""
        k = math.floor((t_us - self.first_open_us + BORDER_TOLERANCE_US) / self.period_us)
        return k if t_us <= self.close_us(k) + BORDER_TOLERANCE_US else None


@dataclass(slots=True)
class StreamFrame:
    """One frame of the window with its exposure."""

    frame: Frame
    level: float | None = None
    exposure: int | None = None  # the number of the exposure (``Shutter``)
    open_us: int | None = None
    close_us: int | None = None
    ball: list[FrameFlash] = field(default_factory=list)
    club: list[FrameFlash] = field(default_factory=list)
    #: The image is brighter than the baseline of the window. None: not known, or no frame of the
    #: window is brighter.
    light: bool | None = None


@dataclass(slots=True)
class StreamResult:
    """The frames of one camera for one shot. ``problem``: why the window is not complete."""

    info: StreamInfo
    frames: list[StreamFrame]
    problem: str | None = None

    @property
    def flash_frame_lost(self) -> bool:
        """True if a flash is in an exposure whose frame the app does not have."""
        outside = self.info.ball_outside + self.info.club_outside
        return any(f.reason == NO_SAVED_FRAME for f in outside)

    def tell_missing(self, unfinished: str | None, loss: str | None) -> None:
        """Put the reason of the missing frames into the record. ``unfinished``: why the camera
        gave no frame after the window (None: it did, thus no frame can still come). ``loss``:
        what is known about the frames that did not come."""
        info = self.info
        missing = not self.frames or bool(info.frames_missing)
        if not missing and unfinished is not None and info.shutter_source in ("none", "flashes"):
            # The number is only an estimate here: it does not show a loss of the last frame.
            self.problem = "the last frames of the window can be missing"
            missing = True
        if not missing:
            return
        info.missing_reason = unfinished or loss
        if info.missing_reason not in (None, "disconnected"):  # the record tells that one itself
            self.problem = f"{self.problem}: {MISSING_TEXT[info.missing_reason]}"

    @property
    def light_problem(self) -> str | None:
        """The text for the check of the frames if the relation of the frames and the flashes is
        not confirmed by the light, and the light does not agree with it. Else None."""
        info = self.info
        if info.delay_source == "light" or not info.light_disagrees:
            return None
        return (
            "the light of the frames does not agree with their flash times "
            f"({info.lit_without_flash} bright without a flash, "
            f"{info.flash_without_light} dark with a flash)"
        )

    def frames_to_check(self) -> list[StreamFrame]:
        """The frames for the check "ball seen": those with a ball flash, but not a dark frame if
        the light did not confirm the relation. If the shutter times are not known: the frames
        that are brighter than the others."""
        if self.info.shutter_source == "none":
            return [f for f in self.frames if f.light]
        sure = self.info.delay_source == "light"
        return [f for f in self.frames if f.ball and (sure or f.light is not False)]


# --------------------------------------------------------------------------- the shutter


def _ints(values: object) -> list[int]:
    if not isinstance(values, Sequence) or isinstance(values, str | bytes):
        return []
    return [v for v in values if isinstance(v, int) and not isinstance(v, bool)]


def shutter_of(
    edges: Mapping[str, Any] | None,
    open_level: int | None = None,
    exposure_us: float | None = None,
) -> Shutter | None:
    """The exposures of a camera from ``shutter_a`` or ``shutter_b`` of the ``shot`` record.

    None if the edges do not give a period: fewer than 3 edges, or edges that do not repeat.

    The edges are two groups with a constant distance: the openings and the closings. The rule
    that selects the openings (the recorded direction of one edge is not reliable, issue #503):

    - ``"exposure_setting"``: the exposure of the camera settings (``exposure_us``) agrees with
      one selection (``EXPOSURE_TOLERANCE_US``) and not with the other one. If it agrees with
      none: it is clearly nearer to one (10 % of the period).
    - ``"levels"``: all the recorded levels agree with one selection.
    - ``"longer_interval"``: the longer interval is the exposure. This is correct for the
      stream mode of the U20CAM-9281M at 120 fps (open 7.83 ms, closed 0.46 ms).
    """
    if not isinstance(edges, Mapping):
        return None
    times = _ints(edges.get("edge_us"))
    levels = _ints(edges.get("edge_level"))
    if len(times) < 3 or any(b <= a for a, b in zip(times, times[1:], strict=False)):
        return None
    period = statistics.median(b - a for a, b in zip(times, times[2:], strict=False))
    if not PERIOD_US[0] <= period <= PERIOD_US[1]:
        return None
    tolerance = max(EDGE_TOLERANCE_US, EDGE_TOLERANCE_RATIO * period)

    def group(start: int, members: Sequence[int]) -> list[int]:
        return [i for i in members if abs(_phase(times[i] - times[start], period)) <= tolerance]

    everyone = range(len(times))
    first = max((group(i, everyone) for i in everyone), key=len)
    rest = [i for i in everyone if i not in first]
    if not rest:
        return None
    second = max((group(i, rest) for i in rest), key=len)
    if len(first) + len(second) < EDGES_GOOD_MIN * len(times):
        return None
    if min(second) < min(first):
        first, second = second, first
    a0, b0, period = _grid(times, first, second, period)
    length = (b0 - a0) % period  # from an edge of ``first`` to the next edge of ``second``
    lengths = (length, period - length)  # the exposure if ``first`` / ``second`` opens
    opens, rule = _opening(lengths, period, exposure_us)
    if opens is None:
        opens = _by_level(first, second, levels, open_level)
        rule = "levels"
    if opens is None:
        opens, rule = (0 if lengths[0] >= lengths[1] else 1), "longer_interval"
    return Shutter((a0, b0)[opens], period, lengths[opens], rule)


def _phase(value: float, period: float) -> float:
    """``value`` modulo ``period``, from ``-period / 2`` to ``period / 2``."""
    return (value + period / 2) % period - period / 2


def _grid(
    times: Sequence[int], first: Sequence[int], second: Sequence[int], period: float
) -> tuple[float, float, float]:
    """The first time of each group and the period, from a least squares fit of all the edges."""
    rows, values = [], []
    t0 = times[first[0]]
    for column, members in enumerate((first, second)):
        start = times[members[0]]
        for i in members:
            k = round((times[i] - start) / period)
            rows.append([1.0 - column, float(column), float(k)])
            values.append(float(times[i] - t0))
    if len(rows) >= 3 and any(r[2] for r in rows):
        a, b, p = np.linalg.lstsq(np.array(rows), np.array(values), rcond=None)[0]
        return t0 + float(a), t0 + float(b), float(p)
    return float(t0), float(times[second[0]]), period


def _opening(
    lengths: tuple[float, float], period: float, exposure_us: float | None
) -> tuple[int | None, str]:
    if exposure_us is None:
        return None, ""
    # A setting longer than the period cannot be true in stream mode: the camera limits it.
    want = min(exposure_us, period)
    wrong = [abs(length - want) for length in lengths]
    near = [error <= EXPOSURE_TOLERANCE_US for error in wrong]
    if near[0] != near[1]:
        return (0 if near[0] else 1), "exposure_setting"
    if abs(wrong[0] - wrong[1]) <= 0.1 * period:
        return None, ""
    return (0 if wrong[0] < wrong[1] else 1), "exposure_setting"


def _by_level(
    first: Sequence[int], second: Sequence[int], levels: Sequence[int], open_level: int | None
) -> int | None:
    if open_level not in (0, 1) or len(levels) <= max(*first, *second):
        return None
    a, b = {levels[i] for i in first}, {levels[i] for i in second}
    if a == {open_level} and b == {1 - open_level}:
        return 0
    if b == {open_level} and a == {1 - open_level}:
        return 1
    return None


# --------------------------------------------------------------------------- the frames


def _places(times_us: Sequence[float], p: float) -> tuple[float, list[int]]:
    """The place of each arrival (increasing) in the grid of the period ``p``, and the phase."""
    # The delay modulo the period. The jitter only makes a frame later: the best phase is the
    # one after which all the frames come soonest.
    phase = min(
        (r % p for r in times_us),
        key=lambda c: sum((r - c + ARRIVAL_TOLERANCE_US) % p for r in times_us),
    )
    index = [math.floor((r - phase + ARRIVAL_TOLERANCE_US) / p) for r in times_us]
    # Two frames of one period: the first one came late, so it belongs to an earlier exposure.
    for i in range(len(index) - 2, -1, -1):
        index[i] = min(index[i], index[i + 1] - 1)
    return phase, index


def shortest_period_us(arrivals_us: Sequence[float]) -> float | None:
    """The shortest stable period of a long group of arrival times, or None (too few frames).

    A lost frame only makes the times longer, and a late frame does not change the frames around
    it. Thus the part of the group with the shortest period is the nearest to the camera. The
    period of a part (2 x ``PERIOD_SPAN`` frames) is the median of the times over
    ``PERIOD_SPAN`` frames: some late frames and one lost frame almost do not change it.
    """
    if len(arrivals_us) < 2 * PERIOD_SPAN:
        return None
    times = np.asarray(arrivals_us, dtype=float)
    each = (times[PERIOD_SPAN:] - times[:-PERIOD_SPAN]) / PERIOD_SPAN
    parts = np.lib.stride_tricks.sliding_window_view(each, PERIOD_SPAN)[::PERIOD_STEP]
    period = float(np.median(parts, axis=1).min())
    return period if PERIOD_US[0] <= period <= PERIOD_US[1] else None


#: The camera reader changes these settings while it runs: they tell a state (issue #603).
STATE_SETTINGS = frozenset({"fps", "frame_clock", "frames_lost", "frames_damaged"})


@dataclass(slots=True)
class CameraMemory:
    """What the app learned about a camera in stream mode during the session."""

    #: The frame delay of an earlier shot whose light confirmed it, from the times of arrival.
    delay_us: float | None = None
    #: The period from the shutter edges of an earlier shot.
    edges_us: float | None = None
    #: The shortest stable period of the arrival times (``shortest_period_us``).
    shortest_us: float | None = None
    #: The frames came from the camera reader. Another source gives other delays.
    reader: bool | None = None
    #: The camera settings of the periods. Other settings can change the period of the camera.
    settings: Mapping[str, Any] | None = None
    #: The periods use only the frames after this time (app clock).
    since_ns: int = 0

    def use_settings(self, settings: Mapping[str, Any] | None, now_ns: int) -> None:
        """Forget the periods if the settings of the camera changed."""
        if settings is None:
            return
        settings = {k: v for k, v in settings.items() if k not in STATE_SETTINGS}
        if settings == self.settings:
            return
        if self.settings is not None:
            self.edges_us = self.shortest_us = None
            self.since_ns = now_ns
        self.settings = settings

    def use_source(self, reader: bool) -> None:
        """Forget the delay and the period of the arrivals if the source of the frames changed."""
        if reader != self.reader:
            if self.reader is not None:
                self.delay_us = self.shortest_us = None
            self.reader = reader

    def observe(self, arrivals_us: Sequence[float]) -> None:
        period = shortest_period_us(arrivals_us)
        if period is not None and (self.shortest_us is None or period < self.shortest_us):
            self.shortest_us = period

    def period(self) -> tuple[float, str] | None:
        """The best known period of the camera (us) and its source, or None."""
        if self.edges_us is not None:
            return self.edges_us, "earlier_edges"
        return None if self.shortest_us is None else (self.shortest_us, "session")


def missing_by_arrival(
    arrivals_us: Sequence[float], start_us: float, end_us: float, period_us: float
) -> int | None:
    """An estimate of the frames that are missing from ``start_us`` to ``end_us`` (arrival times),
    without the shutter times. ``period_us``: the period of the camera. None without a frame.

    Each frame gets its distance from a grid of the period: the time minus (number x period). A
    lost frame moves all the later frames one period away from the grid. A late frame moves only
    itself, thus the smallest distance of a frame and all the later ones does not contain it. The
    increase of this distance in the window, in periods, is the number of the lost frames. The
    frames after ``end_us`` help: they show if the last frames of the window were only late.
    """
    if not arrivals_us:
        return None
    times = np.asarray(arrivals_us, dtype=float)
    distance = times - np.arange(len(times)) * period_us
    distance = np.minimum.accumulate(distance[::-1])[::-1]
    steps = np.diff(times)
    inside = np.minimum(times[1:], end_us) - np.maximum(times[:-1], start_us)
    part = np.clip(inside, 0.0, None) / np.maximum(steps, 1.0)  # of each step, in the window
    lost = float((np.diff(distance) / period_us * part).sum())
    # The borders without a frame. Less than one period is not a lost frame.
    lost += max(0.0, (float(times[0]) - start_us) / period_us - 1.0)
    lost += max(0.0, (end_us - float(times[-1])) / period_us - 1.0)
    return max(0, round(lost))


@dataclass(frozen=True, slots=True)
class Match:
    """The exposure number of each frame, and the delay from the opening to the arrival."""

    exposures: tuple[int, ...]
    delay_us: float
    source: str  # "light", "session" or "assumed"


def match_frames(
    arrivals_us: Sequence[float],
    levels: Sequence[float | None],
    shutter: Shutter,
    flashes: Mapping[int, int],
    *,
    known_delay_us: float | None,
    first_delay_us: float,
    delay_max_us: float,
) -> Match | None:
    """The exposure of each frame (``arrivals_us``: controller times, increasing).

    ``flashes``: the number of flashes of each exposure that has one. ``known_delay_us``: the
    delay of an earlier shot, for a shot without light. None without frames, or if no delay from
    the exposure time to ``delay_max_us`` is possible.
    """
    if not arrivals_us:
        return None
    p = shutter.period_us
    rel = [t - shutter.first_open_us for t in arrivals_us]
    phase, index = _places(rel, p)
    low = math.ceil((shutter.exposure_us - CLOCK_TOLERANCE_US - phase) / p)
    high = math.floor((delay_max_us - phase) / p)
    if high < low:
        return None
    wanted = first_delay_us if known_delay_us is None else known_delay_us
    turns = sorted(range(low, high + 1), key=lambda m: abs(phase + m * p - wanted))
    source = "assumed" if known_delay_us is None else "session"
    best = turns[0]
    by_light = _match_light(index, levels, flashes, turns)
    if by_light is not None:
        best, source = by_light, "light"
    return Match(tuple(i - best for i in index), phase + best * p, source)


def brightness(
    places: Sequence[int], levels: Sequence[float | None], run: int = LIT_RUN
) -> tuple[np.ndarray, np.ndarray]:
    """How much each frame is above the slow baseline of the window, and which frames are lit.

    ``places``: the exposure number of each frame (increasing; the start does not matter).
    ``run``: the longest possible group of lit frames, from the first to the last one.

    The light of the room can change slowly during the window, thus one limit for all the frames
    is not possible. The first baseline is a morphological opening: for each frame, the highest
    of the minima of the groups of ``run`` + ``DARK_FRAMES`` frames that contain it. A group of
    lit frames is shorter than that, so it does not lift the baseline. Then a parabola through
    the frames that are not lit replaces it, until the lit frames stay the same.
    """
    known = np.array([v is not None for v in levels], dtype=bool)
    above, lit = np.zeros(len(levels)), np.zeros(len(levels), dtype=bool)
    if not known.any():
        return above, lit
    x = np.array(places, dtype=float)[known]
    y = np.array([v for v in levels if v is not None], dtype=float)
    size = min(run + DARK_FRAMES, x[-1] - x[0] + 1)
    groups = [(x >= s) & (x < s + size) for s in np.arange(x[0], x[-1] - size + 2)]
    base = np.full(len(y), y.min())
    for group in groups:
        if group.any():
            base[group] = np.maximum(base[group], y[group].min())
    found = _lit(y - base, np.ones(len(y), dtype=bool))
    for _ in range(10):
        dark = ~found
        if np.count_nonzero(dark) < 6:  # not sufficient for a parabola
            break
        t = (x - x.mean()) / max(np.ptp(x), 1.0)
        base = np.polyval(np.polyfit(t[dark], y[dark], 2), t)
        again = _lit(y - base, dark)
        if (again == found).all():
            break
        found = again
    above[known], lit[known] = np.maximum(y - base, 0.0), found
    return above, lit


def _lit(rest: np.ndarray, dark: np.ndarray) -> np.ndarray:
    values = rest[dark]
    noise = 1.4826 * float(np.median(np.abs(values - np.median(values))))
    return rest > max(LIT_LEVEL, LIT_NOISE * noise, LIT_PART * float(rest.max()))


def _run(flashes: Mapping[int, int]) -> int:
    """The number of exposures from the first one with a flash to the last one."""
    return max(flashes) - min(flashes) + 1 if flashes else LIT_RUN


def _match_light(
    index: Sequence[int],
    levels: Sequence[float | None],
    flashes: Mapping[int, int],
    turns: Sequence[int],
) -> int | None:
    """The number of periods with which the lit frames are the frames with a flash. None if the
    light does not tell it. ``turns``: the candidates, the most probable first."""
    if not flashes:
        return None
    above, lit = brightness(index, levels, _run(flashes))
    if not lit.any():
        return None

    def score(m: int) -> tuple[int, float]:
        count = np.array([flashes.get(i - m, 0) for i in index], dtype=float)
        wrong = int(np.count_nonzero((count > 0) != lit))
        if count.std() <= 0.0 or above.std() <= 0.0:
            return wrong, 0.0
        # More flashes give more light: this selects between equal numbers of faults.
        return wrong, -round(float(np.corrcoef(count, above)[0, 1]), 1)

    best = min(turns, key=score)  # the first of equal candidates: the most probable delay
    # At most half as many faults as lit frames: else the light is not from the flashes.
    return best if score(best)[0] * 2 <= int(lit.sum()) else None


# --------------------------------------------------------------------------- the result


@dataclass(frozen=True, slots=True)
class ShotTimes:
    """The flashes of one shot (controller us)."""

    ball_us: tuple[int, ...] = ()
    club_us: tuple[int, ...] = ()
    width_us: int = 0

    @classmethod
    def of(cls, record: Mapping[str, Any] | None) -> ShotTimes:
        """From the ``shot`` record: ``flash_us``, ``club_flash_us``, ``flash.width_us``."""
        if record is None:
            return cls()
        head = record.get(FLASH_KEY)
        width = head.get("width_us") if isinstance(head, Mapping) else None
        return cls(
            tuple(_ints(record.get("flash_us"))),
            tuple(_ints(record.get("club_flash_us"))),
            width if isinstance(width, int) and not isinstance(width, bool) else 0,
        )


def _set_light(items: Sequence[StreamFrame], places: Sequence[int], run: int) -> None:
    _, lit = brightness(places, [i.level for i in items], run)
    if lit.any():
        for item, value in zip(items, lit, strict=True):
            item.light = None if item.level is None else bool(value)


def _frames_lit(items: Sequence[StreamFrame]) -> int | None:
    """The number of lit frames. None if no level is known."""
    if all(i.level is None for i in items):
        return None
    return sum(1 for i in items if i.light)


def _flashes_without_edges(
    items: Sequence[StreamFrame],
    arrivals_us: Sequence[float],
    kept: Sequence[StreamFrame],
    info: StreamInfo,
    times: ShotTimes,
    exposure_us: float | None,
) -> None:
    """The flash lists of the frames ``kept`` from the flash times and the levels (issue #533).
    ``info`` gets the exposures, or the reason why they are not known."""
    chosen = {id(i) for i in kept}
    found = flash_times(
        [t for i, t in zip(items, arrivals_us, strict=True) if id(i) in chosen],
        [i.level for i in kept],
        [*times.club_us, *times.ball_us],
        times.width_us,
        info.missing_period_us,
        exposure_us,
    )
    found.fill(info)
    if found.reason is not None:
        return
    ball = found.flashes(times.ball_us, times.width_us)
    club = found.flashes(times.club_us, times.width_us)
    for item, k in zip(kept, found.places, strict=True):
        item.light = found.count(k) > 0
        if k is not None:
            item.exposure = k
            item.open_us, item.close_us = found.window(k)
            item.ball, item.club = ball.get(k, []), club.get(k, [])


def _clock_flashes(
    items: Sequence[StreamFrame],
    times_us: Sequence[float],
    info: StreamInfo,
    times: ShotTimes,
    exposure_us: float | None,
    tolerance_us: float,
    known_period_us: float | None,
) -> StreamResult | None:
    """The window from the times of the frame clock (issue #603). None: the frames have no such
    times, or they are not sufficient."""
    assert info.from_us is not None and info.to_us is not None
    start, end = info.from_us, info.to_us
    line = [FrameTime(t, is_clocked(i.frame)) for i, t in zip(items, times_us, strict=True)]
    if not any(t.clocked for t in line):
        return None
    grid = grid_of(line, known_period_us)
    if grid is None:
        return None
    # The frames whose exposure is in the window, also in a part.
    first_us, period, places = grid
    exposure = period if exposure_us is None else min(exposure_us, period)
    closes = [
        t if k is None else first_us + k * period - EXPOSURE_TO_LINE_US
        for t, k in zip(times_us, places, strict=True)
    ]
    chosen = [n for n, c in enumerate(closes) if c > start and c - exposure < end]
    kept = [items[n] for n in chosen]
    for item in kept:
        if item.level is None:
            item.level = mean_level(item.frame.payload)
    _set_light(kept, _order(places, chosen), LIT_RUN)
    lit = [i.light for i in kept]
    found = clock_flash_times(
        [line[n] for n in chosen],
        [i.level for i in kept],
        lit,
        [*times.club_us, *times.ball_us],
        times.width_us,
        exposure_us,
        tolerance_us,
        period,
    )
    if found is None:
        return None
    found.fill(info)
    info.frames_lit = _frames_lit(kept)
    if found.reason is not None:
        # The exposures of the frames are known, thus also the frames that are missing.
        only = ClockTimes(None, _moved(places, chosen), first_us - EXPOSURE_TO_LINE_US - exposure)
        only = replace(only, period_us=period, exposure_us=exposure)
        info.missing_period_us, info.missing_period_source = round(period, 2), FRAME_CLOCK
        info.frames_missing = only.missing(start, end)
    else:
        ball, info.ball_outside = found.flashes(times.ball_us, times.width_us)
        club, info.club_outside = found.flashes(times.club_us, times.width_us)
        for item, k in zip(kept, found.places, strict=True):
            if k is not None:
                item.exposure = k
                item.open_us, item.close_us = found.window(k)
                item.ball, item.club = ball.get(k, []), club.get(k, [])
        compare_light(info, [bool(i.ball or i.club) for i in kept], lit)
    problem = None
    if not kept:
        problem = NO_FRAMES
    elif info.frames_missing:
        total = len(kept) + info.frames_missing
        problem = f"{info.frames_missing} of {total} frames of the window are missing"
    return StreamResult(info, kept, problem)


def _moved(places: Sequence[int | None], chosen: Sequence[int]) -> tuple[int | None, ...]:
    return tuple(places[n] for n in chosen)


def _order(places: Sequence[int | None], chosen: Sequence[int]) -> list[int]:
    """The places of the frames, increasing also for a frame without a place."""
    out: list[int] = []
    for n in chosen:
        place = places[n]
        least = out[-1] + 1 if out else None
        if place is None:
            out.append(0 if least is None else least)
        else:
            out.append(place if least is None else max(place, least))
    return out


def stream_frames(
    frames: Sequence[Frame],
    arrivals_us: Sequence[float],
    info: StreamInfo,
    shutter: Shutter | None,
    times: ShotTimes,
    *,
    known_delay_us: float | None = None,
    known_period: tuple[float, str] | None = None,
    exposure_us: float | None = None,
    first_delay_us: float,
    delay_max_us: float,
    tolerance_us: float = TIMES_ERROR_US,
) -> StreamResult:
    """The frames of the window of ``info`` (``from_us`` to ``to_us``) with their flashes.

    ``frames``: the candidates, oldest first: the frames that arrived from the start of the
    window to ``delay_max_us`` after its end. ``arrivals_us``: their times in controller us.
    ``known_period``: the period of the camera and its source (``CameraMemory.period``), for a shot
    without shutter times. ``exposure_us``: the exposure setting of the camera, or None (not known).
    ``info`` gets the shutter times, the delay and the flashes that are in no frame.

    Frames with the time of the frame clock (``Frame.time_source``): ``arrivals_us`` has these
    times, and without shutter times they give the exposures (``_clock_flashes``).
    ``tolerance_us``: the error of these times (``clockflash.clock_tolerance_us``).
    """
    assert info.from_us is not None and info.to_us is not None
    start, end = info.from_us, info.to_us
    clocked = bool(frames) and all(is_clocked(f) for f in frames)
    if shutter is None and frames:
        by_clock = _clock_flashes(
            [StreamFrame(f) for f in frames],
            arrivals_us,
            info,
            times,
            exposure_us,
            tolerance_us,
            None if known_period is None else known_period[0],
        )
        if by_clock is not None:
            return by_clock
    if clocked and shutter is not None:
        # The delay to the frame clock is known, thus only one relation is possible.
        first_delay_us, known_delay_us = shutter.exposure_us + EXPOSURE_TO_LINE_US, None
        delay_max_us = first_delay_us + shutter.period_us / 2
    if not clocked:  # also for a mix: all the times are then times of arrival
        arrivals_us = [
            t if f.arrival_ns is None else t + (f.arrival_ns - f.t_ns) / 1000
            for t, f in zip(arrivals_us, frames, strict=True)
        ]
    items = [StreamFrame(f, mean_level(f.payload)) for f in frames]
    half = times.width_us / 2
    match = None
    count: dict[int, int] = {}
    if shutter is not None:
        where = [shutter.exposure_at(t + half) for t in (*times.ball_us, *times.club_us)]
        for k in where:
            if k is not None:
                count[k] = count.get(k, 0) + 1
        match = match_frames(
            arrivals_us,
            [i.level for i in items],
            shutter,
            count,
            known_delay_us=known_delay_us,
            first_delay_us=first_delay_us,
            delay_max_us=delay_max_us,
        )
    delay = first_delay_us if known_delay_us is None else known_delay_us
    source = "assumed" if known_delay_us is None else "session"
    if shutter is not None and not items:
        match = Match((), delay, source)  # no frame, but the times of the flashes are known
    if shutter is None or match is None:
        info.frame_delay_us, info.delay_source = round(delay), source
        _set_light(items, range(len(items)), LIT_RUN)
        kept = [i for i, t in zip(items, arrivals_us, strict=True) if start <= t - delay <= end]
        info.frames_lit = _frames_lit(kept)
        if known_period is not None:
            period, info.missing_period_source = known_period
            info.missing_period_us = round(period, 2)
            info.frames_missing = missing_by_arrival(
                arrivals_us, start + delay, end + delay, period
            )
        problem = None if kept else NO_FRAMES
        if kept and info.frames_missing:
            total = len(kept) + info.frames_missing
            problem = f"{info.frames_missing} of {total} frames of the window are missing"
        _flashes_without_edges(items, arrivals_us, kept, info, times, exposure_us)
        return StreamResult(info, kept, problem)

    info.shutter_source = "edges"
    info.first_open_us = round(shutter.first_open_us)
    info.period_us = info.missing_period_us = round(shutter.period_us, 2)
    info.missing_period_source = "edges"
    info.exposure_us = round(shutter.exposure_us, 2)
    info.open_rule = shutter.rule
    info.frame_delay_us = round(match.delay_us)
    info.delay_source = FRAME_CLOCK if clocked and match.source != "light" else match.source
    _set_light(items, match.exposures, _run(count))
    kept = []
    for item, k in zip(items, match.exposures, strict=True):
        if shutter.close_us(k) <= start or shutter.open_us(k) >= end:
            continue
        item.exposure = k
        item.open_us, item.close_us = round(shutter.open_us(k)), round(shutter.close_us(k))
        kept.append(item)
    by_exposure = {i.exposure: i for i in kept}
    for name, outside, starts in (
        ("ball", info.ball_outside, times.ball_us),
        ("club", info.club_outside, times.club_us),
    ):
        for number, t in enumerate(starts):
            k = shutter.exposure_at(t + half)
            if k is None:
                outside.append(OutsideFlash(number, t, BETWEEN_EXPOSURES))
            elif k not in by_exposure:
                outside.append(OutsideFlash(number, t, NO_SAVED_FRAME))
            else:
                getattr(by_exposure[k], name).append(FrameFlash(number, t))
    info.frames_lit = _frames_lit(kept)
    if info.frames_lit and count:
        info.lit_without_flash = sum(1 for i in kept if i.light and not (i.ball or i.club))
        info.flash_without_light = sum(1 for i in kept if i.light is False and (i.ball or i.club))
    first = math.ceil((start - shutter.exposure_us - shutter.first_open_us) / shutter.period_us)
    last = math.floor((end - shutter.first_open_us) / shutter.period_us)
    due = [k for k in range(first, last + 1) if shutter.close_us(k) > start]
    due = [k for k in due if shutter.open_us(k) < end]
    info.frames_missing = sum(1 for k in due if k not in by_exposure)
    problem = None
    if not kept:
        problem = NO_FRAMES
    elif info.frames_missing:
        problem = f"{info.frames_missing} of {len(due)} frames of the window are missing"
    return StreamResult(info, kept, problem)
