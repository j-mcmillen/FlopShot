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
   others are those with a flash. Without light: the delay of an earlier shot of the session,
   else ``STREAM_DELAY_FIRST_MS``.
3. **The flash lists** (``stream_frames``). A flash belongs to the exposure that contains the
   middle of the flash.

If the record has no usable shutter edges, the frames are selected by their arrival time only
and no frame gets a flash list (``Shutter`` None): the app does not guess.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from flopshot.cameras.interface import Frame, Payload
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
#: A frame time can be this much earlier than the smallest delay (the clocks, the reader).
ARRIVAL_TOLERANCE_US = 500.0
#: The error of the relation of the clocks, for "a frame cannot arrive before its exposure ends".
CLOCK_TOLERANCE_US = 1_000.0
#: A frame is lit if its mean level is this much above the level of the dark frames. The bench
#: script of the hits of 27 December 2026 used the same limit.
LIT_LEVEL = 1.0
#: The dark level of a window: this percentile of the levels. Fewer than 3/4 of the frames of a
#: window can have a flash.
DARK_PERCENTILE = 25.0
#: The mean level uses each 8th pixel of each 8th row.
LEVEL_STEP = 8

NO_FRAMES = "no frame of the stream window is in the camera ring"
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
        k = math.floor((t_us - self.first_open_us) / self.period_us)
        return k if t_us <= self.close_us(k) else None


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

    def frames_to_check(self) -> list[StreamFrame]:
        """The frames for the check "ball seen": those with a ball flash. If the shutter times
        are not known: the frames that are brighter than the others."""
        if self.info.shutter_source != "none":
            return [f for f in self.frames if f.ball]
        levels = [f.level for f in self.frames if f.level is not None]
        if not levels:
            return []
        dark = float(np.percentile(levels, DARK_PERCENTILE))
        return [f for f in self.frames if f.level is not None and f.level > dark + LIT_LEVEL]


# --------------------------------------------------------------------------- the shutter


def _ints(values: object) -> list[int]:
    if not isinstance(values, Sequence) or isinstance(values, str | bytes):
        return []
    return [v for v in values if isinstance(v, int) and not isinstance(v, bool)]


def exposure_setting_us(settings: Mapping[str, Any] | None) -> float | None:
    """The exposure of the camera settings (us), or None if it is automatic or not known. The
    drivers give the value ``v`` for ``2^v`` seconds."""
    if not settings or settings.get("exposure_auto") is not False:
        return None
    value, unit = settings.get("exposure"), settings.get("exposure_unit")
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if not str(unit or "").startswith("log2 s") or not -20.0 <= value <= 0.0:
        return None
    return 2.0 ** float(value) * 1e6


def shutter_of(
    edges: Mapping[str, Any] | None,
    open_level: int | None = None,
    exposure_us: float | None = None,
) -> Shutter | None:
    """The exposures of a camera from ``shutter_a`` or ``shutter_b`` of the ``shot`` record.

    None if the edges do not give a period: fewer than 3 edges, or edges that do not repeat.

    The edges are two groups with a constant distance: the openings and the closings. The rule
    that selects the openings (the recorded direction of one edge is not reliable, issue #503):

    - ``"exposure_setting"``: the exposure of the camera settings (``exposure_us``) agrees
      clearly better with one selection.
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


def mean_level(payload: Payload) -> float | None:
    """The mean grey level of a frame (each 8th pixel), or None if it cannot be decoded."""
    if isinstance(payload, np.ndarray):
        return float(payload[::LEVEL_STEP, ::LEVEL_STEP].mean()) if payload.size else None
    import cv2  # not at the top: the runner sets the environment of OpenCV first

    try:  # the reduced decode is much faster than the full one
        small = cv2.imdecode(np.frombuffer(payload, dtype=np.uint8), cv2.IMREAD_REDUCED_GRAYSCALE_8)
    except cv2.error:
        return None
    return None if small is None else float(small.mean())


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
    # The delay modulo the period. The jitter only makes a frame later: the best phase is the
    # one after which all the frames come soonest.
    phase = min(
        (r % p for r in rel),
        key=lambda c: sum((r - c + ARRIVAL_TOLERANCE_US) % p for r in rel),
    )
    index = [math.floor((r - phase + ARRIVAL_TOLERANCE_US) / p) for r in rel]
    # Two frames of one period: the first one came late, so it belongs to an earlier exposure.
    for i in range(len(index) - 2, -1, -1):
        index[i] = min(index[i], index[i + 1] - 1)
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


def _match_light(
    index: Sequence[int],
    levels: Sequence[float | None],
    flashes: Mapping[int, int],
    turns: Sequence[int],
) -> int | None:
    """The number of periods with which the lit frames are the frames with a flash. None if the
    light does not tell it. ``turns``: the candidates, the most probable first."""
    known = [v for v in levels if v is not None]
    if not known or not flashes:
        return None
    dark = float(np.percentile(known, DARK_PERCENTILE))
    above = np.array([0.0 if v is None else max(v - dark, 0.0) for v in levels])
    lit = above > LIT_LEVEL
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


def stream_frames(
    frames: Sequence[Frame],
    arrivals_us: Sequence[float],
    info: StreamInfo,
    shutter: Shutter | None,
    times: ShotTimes,
    *,
    known_delay_us: float | None = None,
    first_delay_us: float,
    delay_max_us: float,
) -> StreamResult:
    """The frames of the window of ``info`` (``from_us`` to ``to_us``) with their flashes.

    ``frames``: the candidates, oldest first: the frames that arrived from the start of the
    window to ``delay_max_us`` after its end. ``arrivals_us``: their times in controller us.
    ``info`` gets the shutter times, the delay and the flashes that are in no frame.
    """
    assert info.from_us is not None and info.to_us is not None
    start, end = info.from_us, info.to_us
    items = [StreamFrame(f, mean_level(f.payload)) for f in frames]
    half = times.width_us / 2
    match = None
    if shutter is not None:
        where = [shutter.exposure_at(t + half) for t in (*times.ball_us, *times.club_us)]
        count: dict[int, int] = {}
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
        kept = [i for i, t in zip(items, arrivals_us, strict=True) if start <= t - delay <= end]
        return StreamResult(info, kept, None if kept else NO_FRAMES)

    info.shutter_source = "edges"
    info.first_open_us = round(shutter.first_open_us)
    info.period_us = round(shutter.period_us, 2)
    info.exposure_us = round(shutter.exposure_us, 2)
    info.open_rule = shutter.rule
    info.frame_delay_us = round(match.delay_us)
    info.delay_source = match.source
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
