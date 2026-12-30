"""The flash times of the stream frames from the frame clock (issue #603; shot record format,
section 5.7, "The flash times with the frame clock").

The camera reader of the app gives each frame the time at which it ended on the USB line. The
exposure ended ``EXPOSURE_TO_LINE_US`` before that. Thus the exposure of each frame is known in
the time of the controller, with the error of the relation of the clocks (0.5 to 1 ms) and of the
frame clock (about 0.1 ms). ``clock_flash_times`` gives each flash its frame. Pure code: no pixels,
no files, no clock.

1. **The grid.** The times of the frames are one grid with the period of the camera. A lost frame is
   an empty place of the grid. A frame without a time of the frame clock gets a place only if the
   frames around it leave exactly the places for it.
2. **The patterns.** The exposures can all be earlier or later by the tolerance. The sweep of this
   shift gives the patterns that are possible: usually one, or two or three if a flash is near to a
   border of an exposure.
3. **The selection.** The light confirms one pattern (``delay_source`` ``"light"``): the levels
   agree with the numbers of flashes of only one pattern, or the frames with a flash are brighter
   than all the others in only one pattern. Without that, one possible pattern is the result
   (``delay_source`` ``"frame_clock"``). If the light agrees with more than one, the pattern of the
   line is the result only if no border is nearer than ``MARGIN_US``, and the record tells that this
   is not certain (``delay_source`` ``"assumed"``). Else there is only a ``reason``.
4. **The light can fall during a shot** (the ball moves away from the strobe), and the camera does
   not show the first part of the light of a frame. With few lit frames, a wrong pattern then agrees
   with the levels too. Thus the pattern of the light is certain only if no other possible pattern
   explains the levels with a light that changes linearly from flash to flash (``_other_explains``).

A flash on the border of two exposures without a time between them gives light to two frames. If
the light of the two frames together agrees with the flashes, the flash belongs to the frame with
the larger part of its light.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from flopshot.analysis.streamflash import (
    BORDER_FLASH,
    COUNT_ERROR_MAX,
    COUNT_ERROR_OTHER,
    DARK_MIN,
    FRAME_TIMES,
    LIT_FRAMES_MIN,
    NO_FLASHES,
    NO_PATTERN,
    count_agrees,
    lit_apart,
)
from flopshot.storage.model import (
    BETWEEN_EXPOSURES,
    NO_SAVED_FRAME,
    FrameFlash,
    OutsideFlash,
    StreamInfo,
)

#: ``StreamInfo.shutter_source`` and ``delay_source`` of this module.
SOURCE = "frame_clock"

#: From the end of the exposure to the end of the frame on the USB line. Measured with the shutter
#: signal of the two cameras: 0.2 ms (issue #603).
EXPOSURE_TO_LINE_US = 200.0
#: The error of the exposure times without the relation of the clocks: the frame clock, the time
#: above and the exposure setting (7812 us; the shutter signal gave 7831 us).
TIMES_ERROR_US = 200.0
#: The clocks of the controller and of the computer can drift apart by this much (parts of 1).
DRIFT = 50e-6
#: The largest tolerance, as a part of the period. A larger one gives no result.
TOLERANCE_MAX = 0.25
#: The time from the shift 0 to the nearest other pattern, if the light cannot select: two times
#: the largest error of the bench. There the line alone was correct in 76 of 80 camera records, and
#: the other 4 had a flash 0.2 ms or less from a border.
MARGIN_US = 400.0
#: ``_other_explains``: the light of the last flash divided by that of the first one, and the light
#: of a frame that the camera does not show (in flashes; at the bench: 0.55).
TREND_RATIOS = np.linspace(0.4, 1.6, 13)
START_OFFSETS = (0.0, 0.25, 0.5)
#: A pattern explains the levels if no frame has a larger error than this (flashes). The second
#: value: with one flash that gives half of its light to each of two frames. From a simulation with
#: 8 flashes 1750 us apart whose light falls to 0.5: with these values, the light selected no wrong
#: pattern (``test_analysis_clockflash.py``).
TREND_ERROR = 0.25
TREND_ERROR_DIVIDED = 0.2
#: The largest distance of a frame from the grid (part of the period).
GRID_ERROR = 0.15


@dataclass(frozen=True, slots=True)
class FrameTime:
    """``t_us``: the time of a frame (controller us). ``clocked``: a time of the frame clock, not
    the time of arrival."""

    t_us: float
    clocked: bool


@dataclass(frozen=True, slots=True)
class ClockTimes:
    """The exposures of the frames of one camera. ``reason`` is not None: no flash lists.

    Exposure ``k`` opens at ``first_open_us + k * period_us``. ``places``: the number of the
    exposure of each frame, or None (a frame without a time of the frame clock)."""

    reason: str | None
    places: tuple[int | None, ...] = ()
    first_open_us: float = 0.0
    period_us: float = 0.0
    exposure_us: float = 0.0
    source: str = SOURCE  # ``delay_source``
    window_us: float = 0.0  # the width of the shifts that give the same lists

    def exposure_at(self, t_us: float) -> int | None:
        k = math.floor((t_us - self.first_open_us) / self.period_us)
        return k if t_us <= self.first_open_us + k * self.period_us + self.exposure_us else None

    def window(self, place: int) -> tuple[int, int]:
        """The opening and the closing of an exposure."""
        opens = self.first_open_us + place * self.period_us
        return round(opens), round(opens + self.exposure_us)

    def flashes(
        self, starts_us: Sequence[int], width_us: float
    ) -> tuple[dict[int, list[FrameFlash]], list[OutsideFlash]]:
        """The flashes of one list of the controller record by the number of the exposure, and
        the flashes that are in no frame."""
        saved = {k for k in self.places if k is not None}
        inside: dict[int, list[FrameFlash]] = {}
        outside: list[OutsideFlash] = []
        for number, start in enumerate(starts_us):
            k = self.exposure_at(start + width_us / 2)
            if k is None:
                outside.append(OutsideFlash(number, start, BETWEEN_EXPOSURES))
            elif k not in saved:
                outside.append(OutsideFlash(number, start, NO_SAVED_FRAME))
            else:
                inside.setdefault(k, []).append(FrameFlash(number, start))
        return inside, outside

    def missing(self, from_us: float, to_us: float) -> int:
        """The exposures in the window without a saved frame."""
        saved = {k for k in self.places if k is not None}
        first = math.floor((from_us - self.exposure_us - self.first_open_us) / self.period_us) + 1
        last = math.ceil((to_us - self.first_open_us) / self.period_us) - 1
        return sum(1 for k in range(first, last + 1) if k not in saved)

    def fill(self, info: StreamInfo) -> None:
        """Put the exposures into the ``stream`` object of a camera (not the flashes)."""
        info.shutter_reason = self.reason
        if self.reason is not None:
            return
        info.shutter_source = SOURCE
        info.first_open_us = round(self.first_open_us)
        info.period_us = round(self.period_us, 2)
        info.exposure_us = round(self.exposure_us, 2)
        info.open_rule = None
        info.phase_window_us = round(self.window_us)
        info.frame_delay_us = round(self.exposure_us + EXPOSURE_TO_LINE_US)
        info.delay_source = self.source
        info.missing_period_us, info.missing_period_source = info.period_us, SOURCE
        if info.from_us is not None and info.to_us is not None:
            info.frames_missing = self.missing(info.from_us, info.to_us)


def clock_tolerance_us(rtt_us: float, age_s: float) -> float:
    """How much earlier or later the exposures can be: from the round trip time of the relation of
    the clocks and its age."""
    return TIMES_ERROR_US + abs(rtt_us) / 2 + abs(age_s) * DRIFT * 1e6


def grid_of(
    times: Sequence[FrameTime], known_period_us: float | None = None
) -> tuple[float, float, tuple[int | None, ...]] | None:
    """The time of place 0, the period and the place of each frame (increasing times). None: the
    times are no grid, or there are fewer than two frames with a time of the frame clock."""
    clocked = [i for i, t in enumerate(times) if t.clocked]
    if len(clocked) < 2:
        return None
    t = np.array([times[i].t_us for i in clocked])
    steps = np.diff(t)
    if not np.isfinite(t).all() or steps.min() <= 0.0:
        return None
    period = float(steps.min())
    if known_period_us is not None and round(period / known_period_us) >= 2:
        period = known_period_us  # each second frame is lost, or more
    k = np.concatenate(([0], np.cumsum(np.round(steps / period)))).astype(int)
    if np.diff(k).min() < 1:
        return None
    slope, start = np.polyfit(k, t, 1)
    if np.abs(t - start - slope * k).max() > GRID_ERROR * slope:
        return None
    places: list[int | None] = [None] * len(times)
    for i, place in zip(clocked, k.tolist(), strict=True):
        places[i] = place
    for a, b in zip(clocked, clocked[1:], strict=False):
        ka, kb = places[a], places[b]
        assert ka is not None and kb is not None
        if kb - ka == b - a:  # exactly one place for each frame between the two
            for i in range(a + 1, b):
                places[i] = ka + i - a
    return float(start), float(slope), tuple(places)


@dataclass(frozen=True, slots=True)
class _Pattern:
    """The exposure of each flash (None: the shutter is closed) for the shifts ``low`` to
    ``high`` of the exposures."""

    where: tuple[int | None, ...]
    low: float
    high: float


def _patterns(
    middles_us: Sequence[float], first_us: float, period: float, exposure: float, tolerance: float
) -> list[_Pattern]:
    borders = {-tolerance, tolerance}
    for m in middles_us:
        for border in (first_us, first_us + exposure):
            # The shift at which a border of an exposure is at the flash.
            shift = (m - border) % period
            borders |= {s for s in (shift, shift - period) if -tolerance < s < tolerance}
    out: list[_Pattern] = []
    ordered = sorted(borders)
    for low, high in zip(ordered, ordered[1:], strict=False):
        times = ClockTimes(None, (), first_us + (low + high) / 2, period, exposure)
        where = tuple(times.exposure_at(m) for m in middles_us)
        if out and out[-1].where == where:
            out[-1] = _Pattern(where, out[-1].low, high)
        else:
            out.append(_Pattern(where, low, high))
    return out


def _counts(pattern: _Pattern, places: Sequence[int | None]) -> np.ndarray:
    return np.array([0 if k is None else pattern.where.count(k) for k in places], dtype=int)


def _by_light(
    found: Sequence[_Pattern],
    places: Sequence[int | None],
    levels: np.ndarray,
    bright: np.ndarray,
) -> tuple[_Pattern | None, bool]:
    """The one pattern that the light confirms, and whether the light agrees with one or more.

    ``bright``: the lit frames. One flash gives much less light than four: for a pattern without
    that flash, the frame can look like a dark frame that is not steady. Thus a pattern that gives
    no flash to a lit frame does not count, if there is a pattern with a flash in each lit frame."""
    counts = [_counts(p, places) for p in found]
    errors = [count_agrees(c, levels) if c.any() else None for c in counts]
    agree = [i for i, e in enumerate(errors) if e is not None and e <= COUNT_ERROR_OTHER]
    complete = [i for i in agree if (counts[i][bright] > 0).all()]
    agree = complete or agree
    if len(agree) == 1 and (errors[agree[0]] or 0.0) <= COUNT_ERROR_MAX:
        return found[agree[0]], True
    apart = [i for i, c in enumerate(counts) if c.any() and lit_apart(c, levels) is not None]
    if not agree and len(apart) == 1:
        return found[apart[0]], True
    return None, bool(agree or apart)


def _inside(pattern: _Pattern, places: Sequence[int | None]) -> np.ndarray:
    """1.0 for each flash (row) in its frame (column)."""
    rows = [[k is not None and k == place for place in places] for k in pattern.where]
    return np.array(rows, dtype=float)


def _trend_error(inside: np.ndarray, light: np.ndarray) -> float:
    """The largest error of a frame (flashes) if the light of the flashes changes linearly from the
    first flash to the last one. ``inside``: the part of each flash (row) in each frame (column).
    ``light``: the levels above the dark frames."""
    steps = np.linspace(0.0, 1.0, len(inside))
    flash = 1.0 + (TREND_RATIOS[:, None] - 1.0) * steps
    flash /= flash.mean(axis=1, keepdims=True)
    total = flash @ inside  # the light of each frame, for each ratio
    best = math.inf
    for offset in START_OFFSETS:
        shown = np.maximum(total - offset, 0.0)
        square = (shown * shown).sum(axis=1)
        for frames, size in zip(shown, square.tolist(), strict=True):
            scale = float(frames @ light) / size if size > 0.0 else 0.0  # the level of one flash
            if scale > 0.0:
                best = min(best, float(np.abs(light - scale * frames).max()) / scale)
    return best


def _other_explains(
    chosen: _Pattern,
    found: Sequence[_Pattern],
    places: Sequence[int | None],
    levels: np.ndarray,
    bright: np.ndarray,
) -> bool:
    """Whether another pattern than ``chosen`` explains the levels with a light that changes during
    the shot: then the light does not select. With ``LIT_FRAMES_MIN`` lit frames or more, the levels
    say more: the other pattern counts only if it explains them better than ``chosen``."""
    if len(found) == 1:
        return False
    dark = ~bright
    if np.count_nonzero(dark) < DARK_MIN:
        return True
    # The light of the room can change slowly, as in ``lit_apart``.
    t = np.linspace(-0.5, 0.5, len(levels))
    degree = 2 if np.count_nonzero(dark) >= 6 else 0
    light = levels - np.polyval(np.polyfit(t[dark], levels[dark], degree), t)
    inside = [None if p is chosen else _inside(p, places) for p in found]
    others = [m for m in inside if m is not None]
    if np.count_nonzero(bright) >= LIT_FRAMES_MIN:
        limit = _trend_error(_inside(chosen, places), light)
        return any(_trend_error(m, light) <= limit for m in others)
    if any(_trend_error(m, light) <= TREND_ERROR for m in others):
        return True
    # A flash on the border between two patterns (``found`` has the sequence of the shifts).
    for one, two, a, b in zip(found, found[1:], inside, inside[1:], strict=False):
        moved = sum(1 for x, y in zip(one.where, two.where, strict=True) if x != y)
        if a is None or b is None or moved != 1:
            continue
        if _trend_error((a + b) / 2, light) <= TREND_ERROR_DIVIDED:
            return True
    return False


def _divided(
    found: Sequence[_Pattern], places: Sequence[int | None], levels: np.ndarray
) -> _Pattern | None:
    """The pattern of a flash that gives light to two frames. None: this does not explain the
    light, or more than one flash can be the one."""
    where = {k: i for i, k in enumerate(places) if k is not None}
    good: list[_Pattern] = []
    for one, two in zip(found, found[1:], strict=False):
        moved = [n for n, (a, b) in enumerate(zip(one.where, two.where, strict=True)) if a != b]
        if len(moved) != 1:
            continue
        a, b = one.where[moved[0]], two.where[moved[0]]
        if a is None or b is None or abs(a - b) != 1 or a not in where or b not in where:
            continue
        i, j = where[a], where[b]
        if abs(i - j) != 1:
            continue
        count = _counts(one, places)
        light = lit_apart(np.maximum(count, _counts(two, places)), levels)
        if light is None:
            continue
        # One frame with the light of the two.
        both = np.delete(light, j)
        total = np.delete(count, j)
        both[i - (j < i)] = light[i] + light[j]
        total[i - (j < i)] = count[i] + count[j]
        error = count_agrees(total, both)
        if error is None or error > COUNT_ERROR_MAX:
            continue
        lit = total > 0
        per_flash = float(both[lit].sum() / total[lit].sum())
        part = light[i] / per_flash - (count[i] - 1)  # of the flash, in the frame of ``one``
        if not 0.0 <= part <= 1.0:
            continue
        good.append(one if part >= 0.5 else two)
    return good[0] if len(good) == 1 else None


def clock_flash_times(
    times: Sequence[FrameTime],
    levels: Sequence[float | None],
    lit: Sequence[bool | None],
    starts_us: Sequence[int],
    width_us: float,
    exposure_us: float | None,
    tolerance_us: float,
    known_period_us: float | None = None,
) -> ClockTimes | None:
    """The exposures of the frames of one camera (controller time, increasing) and the flashes.

    ``lit``: the frames that are brighter than the slow baseline of the window (None: not known, or
    no such frame). ``exposure_us``: the exposure setting, or None. ``tolerance_us``:
    ``clock_tolerance_us``. None: this module cannot tell; the caller can use the light alone
    (``streamflash.flash_times``)."""
    if not starts_us:
        return ClockTimes(NO_FLASHES)
    grid = grid_of(times, known_period_us)
    if grid is None:
        return None
    line_us, period, places = grid
    if tolerance_us > TOLERANCE_MAX * period:
        return None
    # A setting longer than the period cannot be true in stream mode: the camera limits it. An
    # exposure that is not known counts as the complete period.
    exposure = period if exposure_us is None else min(exposure_us, period)
    first_us = line_us - EXPOSURE_TO_LINE_US - exposure
    try:
        middles = sorted(float(t) + width_us / 2 for t in starts_us)
    except OverflowError:  # a time that is too large for a float: a damaged record
        return ClockTimes(NO_PATTERN)
    found = _patterns(middles, first_us, period, exposure, tolerance_us)
    if None in places:  # a flash in a frame whose exposure is not known
        saved = {k for k in places if k is not None}
        if any(k is not None and k not in saved for p in found for k in p.where):
            return ClockTimes(FRAME_TIMES)

    def result(pattern: _Pattern, source: str) -> ClockTimes:
        middle = (pattern.low + pattern.high) / 2
        shift = min(max(0.0, pattern.low), pattern.high)
        if shift in (pattern.low, pattern.high):  # not on the border itself
            shift += math.copysign(min(1.0, (pattern.high - pattern.low) / 4), middle - shift)
        width = pattern.high - pattern.low
        return ClockTimes(None, places, first_us + shift, period, exposure, source, width)

    dark = all(v is not True for v in lit)
    explained = True
    unsure: _Pattern | None = None  # the pattern of the light, but another one is possible
    if not dark and not any(v is None for v in levels):
        # The record has the levels with 2 decimals: the live app must give the same result.
        level = np.array([round(v, 2) for v in levels if v is not None])
        bright = np.array([v is True for v in lit])
        chosen, explained = _by_light(found, places, level, bright)
        if chosen is not None and _other_explains(chosen, found, places, level, bright):
            unsure, chosen = chosen, None
        if chosen is None and not explained:
            chosen = _divided(found, places, level)
        if chosen is not None:
            return result(chosen, "light")
    if len(found) == 1:
        # The line is certain. The caller compares the light with the lists and tells a
        # difference, but light in completely different frames is an error of the times.
        count = _counts(found[0], places)
        known = [
            (n > 0, bool(v)) for n, v in zip(count.tolist(), lit, strict=True) if v is not None
        ]
        wrong = sum(1 for has, bright in known if has != bright)
        if wrong * 2 > max(sum(1 for _, bright in known if bright), 1):
            return ClockTimes(NO_PATTERN)
        return result(found[0], SOURCE)
    if not explained:
        return ClockTimes(NO_PATTERN)
    if dark:  # nothing tells if a flash is in a frame
        return ClockTimes(BORDER_FLASH)
    (nominal,) = [p for p in found if p.low <= 0.0 <= p.high][:1]
    agrees = unsure is None or unsure is nominal
    if agrees and min(-nominal.low, nominal.high) >= min(MARGIN_US, tolerance_us):
        return result(nominal, "assumed")
    return ClockTimes(BORDER_FLASH)


def compare_light(
    info: StreamInfo,
    has_flash: Sequence[bool],
    lit: Sequence[bool | None],
) -> None:
    """The counts of the frames whose light does not agree with their lists."""
    if all(v is None for v in lit):
        return
    info.frames_lit = sum(1 for v in lit if v)
    if info.frames_lit and any(has_flash):
        pairs = list(zip(has_flash, lit, strict=True))
        info.lit_without_flash = sum(1 for has, v in pairs if v and not has)
        info.flash_without_light = sum(1 for has, v in pairs if has and v is False)
