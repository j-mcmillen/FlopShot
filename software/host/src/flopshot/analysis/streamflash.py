"""The flash times of the frames in stream mode, without shutter edges (issue #533; shot record
format, section 5.7, "The flash times without shutter edges").

With ``camera_sync`` ``delay`` the cameras run free and the controller does not know their
exposures. The controller record has the time of each flash, and each frame has its arrival time
and its level. ``flash_times`` finds how many flashes are in each frame of one camera. Pure code:
no pixels, no files, no clock.

1. **The patterns** (``patterns``). The borders between the exposures are one grid with the period
   of the camera. Its phase against the clock of the controller is not known. The sweep of the
   phase over one period gives all the patterns (the number of flashes in each exposure) that are
   possible. The period of the session is not exact (``PERIOD_RANGE``), thus the sweep also goes
   over the period. The patterns have no closed time between the exposures: with an exposure
   setting that is shorter than the period, the module gives no result (``EXPOSURE_SHORT``).
2. **The places** (``_placements``). A pattern can start at each frame of the window. Frames that
   follow each other are successive exposures. Between two frames with a long time between them
   (``GAP_MIN``), an exposure can be lost, or not: see below.
3. **The selection** (``count_agrees``). A pattern agrees if
   - each frame with a flash is brighter than each frame without a flash;
   - a frame with more flashes is brighter than a frame with fewer flashes;
   - a straight line that changes the level into a number of flashes gives the number of each
     frame with an error of ``COUNT_ERROR_MAX`` or less, and no other pattern has an error of
     ``COUNT_ERROR_OTHER`` or less. The line has a start (0 to 1 flash): the
     camera shows the first flash less bright than the next ones. No limit in grey levels is
     fixed, because the levels depend on the flash width and on the scene.
4. **The result.** Only if exactly one pattern agrees, the frames get flash times. If only a
   pattern with flashes in a lost frame agrees, or if no pattern or more than one agrees, the
   result has only the ``reason``. The module does not guess. It also gives only a reason if the
   flashes are in fewer than ``LIT_FRAMES_MIN`` frames or if a frame has more than
   ``FRAME_FLASHES_MAX`` flashes: the levels are then not sufficient to see a wrong pattern.

A long time between two frames is not always a lost frame. Of the 26 camera records of 29 December
2026 with club flashes, four had a time of two periods between two frames with flashes, and no
flash was missing. Between the long times the frames arrived each 8.0 ms, but the flashes permit
only a period from 8.14 ms to 8.39 ms, and the mean time with the long times was 8.24 ms. Thus the
delay of the frames becomes smaller, and then one time larger by a period. The module examines
the two cases, and the light selects.

The live app (``flopshot.core.stream``) and the analysis of a stored record
(``with_flash_times``) use the same ``flash_times``.
"""

from __future__ import annotations

import itertools
import math
import statistics
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

import numpy as np

from flopshot.link.clock import parse_utc
from flopshot.storage.fields import FLASH_KEY
from flopshot.storage.model import (
    CameraRecord,
    ClockInfo,
    FrameFlash,
    FrameRecord,
    ShotRecord,
    StreamInfo,
)

#: ``StreamInfo.shutter_source`` if this module found the exposures.
SOURCE = "flashes"

#: The reasons for no result (``StreamInfo.shutter_reason``), with their texts.
NO_FLASHES = "no_flashes"
NO_PERIOD = "no_period"
NO_LIGHT = "no_light"
NO_PATTERN = "no_pattern"
MORE_PATTERNS = "more_patterns"
FRAME_LOST = "frame_lost"
MANY_GAPS = "many_gaps"
EXPOSURE_SHORT = "exposure_short"
FEW_FRAMES = "few_frames"
#: Of ``clockflash``, for frames with the times of the frame clock.
BORDER_FLASH = "border_flash"
FRAME_TIMES = "frame_times"
REASON_TEXTS: dict[str, str] = {
    NO_FLASHES: "The controller record has no flash time.",
    NO_PERIOD: "The period of the camera or the arrival times of its frames are not known.",
    NO_LIGHT: "No frame is brighter than the others.",
    NO_PATTERN: "The levels of the frames do not agree with the flash times of the controller.",
    MORE_PATTERNS: "More than one relation of the flashes and the frames agrees with the levels.",
    FRAME_LOST: "A frame with a flash is lost.",
    MANY_GAPS: "Too many frames are late or lost.",
    EXPOSURE_SHORT: "The exposure setting is shorter than the period of the camera: a flash can be"
    " between two exposures.",
    FEW_FRAMES: "The flashes are in too few frames, or too many flashes are in one frame: wrong"
    " flash times can then agree with the levels too.",
    BORDER_FLASH: "A flash is too near to the start or the end of an exposure, and the light of the"
    " frames does not tell its frame.",
    FRAME_TIMES: "The frame clock gave no time for a frame that can have a flash.",
}

#: The real period, as a part of the period of the session (``CameraMemory.period``). In the
#: records of 29 December 2026 the session gave 8.03 ms to 8.19 ms, and the flashes permit only
#: 8.14 ms to 8.39 ms. The shutter edges of the same camera model gave 8.29 ms.
PERIOD_RANGE = (0.99, 1.04)
PERIOD_STEPS = 21
#: The periods of ``phase_window``: steps of approximately 1 us.
WINDOW_STEPS = 401
#: From this time between two frames (in periods), an exposure can be lost between them. In the
#: records: 1.3 or less, and 1.8 to 2.1.
GAP_MIN = 1.4
#: With more of these times in one window, the module gives no result.
GAPS_MAX = 6
#: The largest window (frames). A normal window has 25.
FRAMES_MAX = 200
#: The largest error of the number of flashes that the level of a frame gives (flashes). In the
#: 30 camera records of 29 December 2026: 0.22 or less for the selected pattern.
COUNT_ERROR_MAX = 0.3
#: A second pattern with this error or less makes the result not certain. In the same records:
#: 0.55 or more.
COUNT_ERROR_OTHER = 0.5
#: A result needs this number of frames with flashes or more, and this number of flashes in one
#: frame or less. Else a line through the levels also agrees with wrong patterns when the light of
#: the frames differs (review of pull request #551, finding 1).
LIT_FRAMES_MIN = 4
FRAME_FLASHES_MAX = 3
#: The levels of the frames with ONE flash can differ by this factor: the line cannot examine
#: them if all the frames have one flash. In all the records together: 3.8.
SINGLE_SPREAD_MAX = 4.0
#: A frame is lit if it is this much above the frames without a flash (grey levels). The record
#: has the levels with 2 decimals; a dark frame of the records had 0.00, one flash 0.13 or more.
LIT_MIN = 0.05
#: ... and above this many times the largest difference of a frame without a flash.
LIT_NOISE = 2.0
#: The number of frames without a flash that the comparison needs.
DARK_MIN = 3
#: The smallest delay from the opening of the shutter to the arrival is one period minus this
#: (the relation of the clocks, us), the largest is ``DELAY_MAX_US``.
CLOCK_TOLERANCE_US = 1_000.0
DELAY_MAX_US = 100_000.0


@dataclass(frozen=True, slots=True)
class Pattern:
    """The number of flashes in each exposure, from the first one with a flash (exposure 0) to
    the last one. Exposure 0 opens from ``low_us`` to ``high_us`` (the phase window)."""

    counts: tuple[int, ...]
    period_us: float
    low_us: float
    high_us: float


@dataclass(frozen=True, slots=True)
class FlashTimes:
    """The exposures of the frames of one camera. ``reason`` is not None: they are not known.

    Exposure ``k`` opens at ``first_open_us + k * period_us`` and closes when the next one opens.
    ``places``: the number of the exposure of each frame. None: not known, because a long time
    without a frame is between this frame and the frames with the flashes.
    """

    reason: str | None
    places: tuple[int | None, ...] = ()
    counts: tuple[int, ...] = ()  # the flashes of exposure 0, 1, ...
    first_open_us: float = 0.0
    period_us: float = 0.0
    #: Each border of the exposures 0 to the last one can be half of this earlier or later.
    window_us: float = 0.0
    delay_us: float = 0.0  # the median time from the opening to the arrival, lit frames
    count_error: float = 0.0  # the largest error of the number of flashes from the levels

    def count(self, place: int | None) -> int:
        return self.counts[place] if place is not None and 0 <= place < len(self.counts) else 0

    def flashes(self, starts_us: Sequence[int], width_us: float) -> dict[int, list[FrameFlash]]:
        """The flashes of one list of the controller record, by the number of the exposure."""
        out: dict[int, list[FrameFlash]] = {}
        for number, start in enumerate(starts_us):
            k = math.floor((start + width_us / 2 - self.first_open_us) / self.period_us)
            out.setdefault(k, []).append(FrameFlash(number, start))
        return out

    def window(self, place: int) -> tuple[int, int]:
        """The opening and the closing of an exposure."""
        opens = self.first_open_us + place * self.period_us
        return round(opens), round(opens + self.period_us)

    def fill(self, info: StreamInfo) -> None:
        """Put the result into the ``stream`` object of a camera without shutter edges."""
        info.shutter_reason = self.reason
        if self.reason is not None:
            return
        info.shutter_source = SOURCE
        info.first_open_us = round(self.first_open_us)
        info.period_us = info.exposure_us = round(self.period_us, 2)
        info.open_rule = None
        info.phase_window_us = round(self.window_us)
        info.frame_delay_us, info.delay_source = round(self.delay_us), "light"
        info.frames_lit = sum(1 for k in self.places if self.count(k))
        info.lit_without_flash = info.flash_without_light = 0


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


def patterns(middles_us: Sequence[float], period_us: float) -> list[Pattern]:
    """All the patterns of the flashes (their middles, increasing) for one period."""
    first, p = middles_us[0], period_us
    # The phase is the time from the opening of exposure 0 to the first flash. The pattern
    # changes only at the phases at which a flash is on a border.
    borders = sorted({0.0, p, *((first - m) % p for m in middles_us)})
    out: dict[tuple[int, ...], Pattern] = {}
    for a, b in itertools.pairwise(borders):
        phase = (a + b) / 2
        where = [math.floor((m - first + phase) / p) for m in middles_us]
        counts = tuple(where.count(k) for k in range(where[-1] + 1))
        low, high = first - b, first - a
        if (old := out.get(counts)) is not None:
            low, high = min(low, old.low_us), max(high, old.high_us)
        out[counts] = Pattern(counts, p, low, high)
    return list(out.values())


def all_patterns(middles_us: Sequence[float], known_period_us: float) -> list[Pattern]:
    """The patterns for all the periods of ``PERIOD_RANGE``, each one time: with the middle of the
    periods at which it is possible."""
    found: dict[tuple[int, ...], list[Pattern]] = {}
    for part in np.linspace(*PERIOD_RANGE, PERIOD_STEPS):
        for pattern in patterns(middles_us, known_period_us * float(part)):
            found.setdefault(pattern.counts, []).append(pattern)
    return [group[len(group) // 2] for group in found.values()]


def phase_window(middles_us: Sequence[float], pattern: Pattern, known_period_us: float) -> float:
    """The width of the range in which each border of the exposures 0 to the last one can be, for
    all the periods of ``PERIOD_RANGE`` that permit the pattern. The range is symmetrical about
    the borders that ``pattern`` gives (the middle of its phases, its period)."""
    middles = np.asarray(middles_us, dtype=float)
    k = np.repeat(np.arange(len(pattern.counts)), pattern.counts)
    low, high = PERIOD_RANGE
    periods = np.append(
        np.linspace(low * known_period_us, high * known_period_us, WINDOW_STEPS),
        pattern.period_us,
    )
    # Exposure 0 opens from ``first`` to ``last`` for one period: each flash is in its exposure.
    zero = middles - k * periods[:, None]
    first, last = zero.max(axis=1) - periods, zero.min(axis=1)
    possible = first < last
    possible[-1] = True  # the period of the pattern
    borders = np.arange(len(pattern.counts) + 1)
    move = borders * (periods[possible, None] - pattern.period_us)
    middle = (pattern.low_us + pattern.high_us) / 2
    early = middle - (first[possible, None] + move)
    late = last[possible, None] + move - middle
    return 2.0 * float(max(early.max(), late.max()))


def _placements(
    counts: Sequence[int], lost_max: Sequence[int]
) -> Iterator[tuple[tuple[int, int], ...]]:
    """The ways to put the exposures of a pattern on the frames: pairs of the frame and the
    exposure. ``lost_max``: the exposures that can be lost before each frame."""

    def walk(frame: int, k: int) -> Iterator[tuple[tuple[int, int], ...]]:
        if k >= len(counts) or frame >= len(lost_max):
            yield ()
            return
        more = lost_max[frame + 1] if frame + 1 < len(lost_max) else 0
        for lost in range(more + 1):
            for rest in walk(frame + 1, k + 1 + lost):
                yield ((frame, k), *rest)

    for start in range(len(lost_max)):
        for k in range(min(lost_max[start], len(counts) - 1) + 1):
            yield from walk(start, k)


def count_error(counts: np.ndarray, light: np.ndarray) -> float:
    """The largest error (flashes) of the best line ``count = start + slope x light``, with a
    start from 0 to 1 flash. ``light``: the levels above the frames without a flash."""
    x, y = light, counts.astype(float)
    dx = x - x.mean()
    slope = float(dx @ (y - y.mean()) / (dx @ dx)) if dx.any() else 0.0
    start = min(1.0, max(0.0, float(y.mean() - slope * x.mean())))
    slope = float(x @ (y - start) / (x @ x))
    return float(np.abs(start + slope * x - y).max())


def lit_apart(count: np.ndarray, levels: np.ndarray) -> np.ndarray | None:
    """The levels above the frames without a flash, or None: a frame with a flash is not brighter
    than the frames without one. ``count``: the number of flashes of each frame."""
    lit = count > 0
    dark = ~lit
    if np.count_nonzero(dark) < DARK_MIN:
        return None
    # The light of the room can change slowly: a parabola through the frames without a flash.
    t = np.linspace(-0.5, 0.5, len(levels))
    degree = 2 if np.count_nonzero(dark) >= 6 else 0
    light = levels - np.polyval(np.polyfit(t[dark], levels[dark], degree), t)
    if light[lit].min() <= max(LIT_MIN, LIT_NOISE * float(np.abs(light[dark]).max())):
        return None
    return light


def count_agrees(count: np.ndarray, levels: np.ndarray) -> float | None:
    """The error of the numbers of flashes ``count`` of the frames, or None: they do not agree
    with the levels."""
    lit = count > 0
    light = lit_apart(count, levels)
    if light is None:
        return None
    for less, more in itertools.pairwise(np.unique(count[lit])):
        if light[count == less].max() >= light[count == more].min():
            return None
    single = light[count == 1]
    if single.size and single.max() > SINGLE_SPREAD_MAX * single.min():
        return None
    error = count_error(count[lit], light[lit])
    return error if error <= COUNT_ERROR_OTHER else None


def flash_times(
    arrivals_us: Sequence[float],
    levels: Sequence[float | None],
    starts_us: Sequence[int],
    width_us: float,
    period_us: float | None,
    exposure_us: float | None = None,
) -> FlashTimes:
    """The exposures of the frames of one camera from the flash times and the levels.

    ``arrivals_us``: the arrival times of the frames of the window (controller time, increasing).
    ``starts_us``: the start of each flash, club and ball. ``period_us``: the period of the camera
    from the session (``CameraMemory.period``). ``exposure_us``: the exposure setting of the camera
    (``exposure_setting_us``), or None: not known."""
    if not starts_us:
        return FlashTimes(NO_FLASHES)
    if period_us is None or not period_us > 0.0 or len(arrivals_us) != len(levels):
        return FlashTimes(NO_PERIOD)
    if exposure_us is not None and exposure_us < period_us:
        return FlashTimes(EXPOSURE_SHORT)  # the patterns have no closed time
    if len(levels) == 0 or any(v is None for v in levels):
        return FlashTimes(NO_LIGHT)
    # The record has the levels with 2 decimals: the live app must give the same result.
    level = np.array([round(v, 2) for v in levels if v is not None])
    if np.ptp(level) <= LIT_MIN:
        return FlashTimes(NO_LIGHT)
    times = np.asarray(arrivals_us, dtype=float)
    steps = np.diff(times) / period_us
    if (steps <= 0.0).any():
        return FlashTimes(NO_PERIOD)
    lost_max = [0, *(max(1, round(s) - 1) if s >= GAP_MIN else 0 for s in steps.tolist())]
    if sum(1 for n in lost_max if n) > GAPS_MAX or len(times) > FRAMES_MAX:
        return FlashTimes(MANY_GAPS)
    try:
        middles = sorted(float(t) + width_us / 2 for t in starts_us)
    except OverflowError:  # a time that is too large for a float: a damaged record
        return FlashTimes(NO_PATTERN)
    if middles[-1] - middles[0] > times[-1] - times[0]:
        return FlashTimes(NO_PATTERN)

    seen: dict[tuple[int, ...], float | None] = {}
    good: list[tuple[float, Pattern, tuple[tuple[int, int], ...], float]] = []
    lost = False
    for pattern in all_patterns(middles, period_us):
        first = (pattern.low_us + pattern.high_us) / 2
        for placement in _placements(pattern.counts, lost_max):
            delay = statistics.median(
                arrivals_us[i] - first - k * pattern.period_us for i, k in placement
            )
            if not pattern.period_us - CLOCK_TOLERANCE_US <= delay <= DELAY_MAX_US:
                continue
            count = np.zeros(len(level), dtype=int)
            for i, k in placement:
                count[i] = pattern.counts[k]
            key = tuple(count.tolist())
            if key not in seen:
                seen[key] = count_agrees(count, level) if count.any() else None
            error = seen[key]
            if error is None:
                continue
            if count.sum() < len(middles):
                lost = True
            else:
                good.append((error, pattern, placement, delay))
    if not good:
        return FlashTimes(FRAME_LOST if lost else NO_PATTERN)
    if len(good) > 1 or lost:
        return FlashTimes(MORE_PATTERNS)
    error, pattern, placement, delay = good[0]
    if error > COUNT_ERROR_MAX:
        return FlashTimes(NO_PATTERN)
    if np.count_nonzero(pattern.counts) < LIT_FRAMES_MIN or max(pattern.counts) > FRAME_FLASHES_MAX:
        return FlashTimes(FEW_FRAMES)
    return FlashTimes(
        None,
        _places(placement, lost_max),
        pattern.counts,
        (pattern.low_us + pattern.high_us) / 2,
        pattern.period_us,
        phase_window(middles, pattern, period_us),
        delay,
        error,
    )


def _places(
    placement: Sequence[tuple[int, int]], lost_max: Sequence[int]
) -> tuple[int | None, ...]:
    """The exposure of each frame: also of the dark frames before and after the flashes, up to
    the first place at which an exposure is possibly lost."""
    places: list[int | None] = [None] * len(lost_max)
    for i, k in placement:
        places[i] = k
    first, last = placement[0], placement[-1]
    for i in range(first[0] - 1, -1, -1):
        if lost_max[i + 1]:
            break
        places[i] = first[1] - (first[0] - i)
    for i in range(last[0] + 1, len(places)):
        if lost_max[i]:
            break
        places[i] = last[1] + (i - last[0])
    return tuple(places)


# ---------------------------------------------------------------- a stored record


def _ints(values: Any) -> list[int]:
    if not isinstance(values, list | tuple):
        return []
    return [v for v in values if isinstance(v, int) and not isinstance(v, bool)]


def _number(value: Any) -> float | None:
    if not isinstance(value, int | float) or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except OverflowError:  # an integer that is too large
        return None
    return number if math.isfinite(number) else None


def with_flash_times(record: ShotRecord) -> ShotRecord:
    """The record with the flash times of its stream frames, for a camera whose shutter times are
    not known: a record from before issue #533, or a record whose times were not certain (a newer
    rule can find them). Other cameras stay as they are. The record itself does not change."""
    controller, clock = record.controller_record, record.clock
    if not isinstance(controller, Mapping) or clock is None:
        return record
    offset = _number(clock.offset_us)
    tolerance = _tolerance_us(record, clock)
    head = controller.get(FLASH_KEY)
    width = _number(head.get("width_us")) if isinstance(head, Mapping) else None
    if offset is None:
        return record
    ball, club = _ints(controller.get("flash_us")), _ints(controller.get("club_flash_us"))
    cameras = dict(record.cameras)
    changed = False
    for name, cam in cameras.items():
        if not isinstance(cam, CameraRecord) or cam.stream is None:
            continue
        if cam.stream.shutter_source != "none" or not cam.frames:
            continue
        settings = record.camera_settings.get(name)
        exposure = exposure_setting_us(settings if isinstance(settings, Mapping) else None)
        cameras[name] = _camera_with_times(
            cam, cam.stream, ball, club, width or 0.0, offset, exposure, tolerance
        )
        changed = True
    return replace(record, cameras=cameras) if changed else record


def _tolerance_us(record: ShotRecord, clock: ClockInfo) -> float:
    from flopshot.analysis.clockflash import clock_tolerance_us

    try:
        age_s = (parse_utc(record.created_utc) - parse_utc(clock.measured_utc or "")) / 1e6
    except (TypeError, ValueError):
        age_s = 0.0
    return clock_tolerance_us(_number(clock.rtt_us) or 0.0, age_s)


def _with_clock_times(
    cam: CameraRecord,
    info: StreamInfo,
    ball: Sequence[int],
    club: Sequence[int],
    width_us: float,
    offset_us: float,
    exposure_us: float | None,
    tolerance_us: float,
) -> CameraRecord | None:
    """The flash times from the frame clock (``clockflash``), as the live app makes them. None: the
    frames have no such times, or they are not sufficient."""
    from flopshot.analysis import clockflash as cf

    try:
        times = [
            cf.FrameTime(
                parse_utc(f.frame_time_utc or f.frame_utc or "") - offset_us,
                f.frame_time_source == cf.SOURCE and f.frame_time_utc is not None,
            )
            for f in cam.frames
        ]
    except (TypeError, ValueError):
        return None
    if not any(t.clocked for t in times):
        return None
    lit = [f.light for f in cam.frames]
    levels = [_number(f.level) for f in cam.frames]
    found = cf.clock_flash_times(
        times,
        levels,
        lit,
        [*club, *ball],
        width_us,
        exposure_us,
        tolerance_us,
        _number(info.missing_period_us),
    )
    if found is None:
        return None
    found.fill(info)
    if found.reason is not None:
        return replace(cam, stream=info)
    balls, info.ball_outside = found.flashes(ball, width_us)
    clubs, info.club_outside = found.flashes(club, width_us)
    frames: list[FrameRecord] = []
    for frame, k in zip(cam.frames, found.places, strict=True):
        if k is None:
            frames.append(frame)
            continue
        opens, closes = found.window(k)
        mine = balls.get(k, [])
        frames.append(
            replace(
                frame,
                open_us=opens,
                close_us=closes,
                ball_flashes=mine,
                club_flashes=clubs.get(k, []),
                flash_us=[b.start_us for b in mine],
            )
        )
    cf.compare_light(info, [bool(f.ball_flashes or f.club_flashes) for f in frames], lit)
    return replace(cam, stream=info, frames=frames)


def _camera_with_times(
    cam: CameraRecord,
    stream: StreamInfo,
    ball: Sequence[int],
    club: Sequence[int],
    width_us: float,
    offset_us: float,
    exposure_us: float | None,
    tolerance_us: float,
) -> CameraRecord:
    info = replace(stream)
    args = (cam, info, ball, club, width_us, offset_us, exposure_us, tolerance_us)
    if (by_clock := _with_clock_times(*args)) is not None:
        return by_clock
    clocked = all(f.frame_time_utc is not None for f in cam.frames)
    try:
        times = [
            parse_utc((f.frame_time_utc if clocked else f.frame_utc) or "") - offset_us
            for f in cam.frames
        ]
    except (TypeError, ValueError):  # a frame without a usable time
        FlashTimes(NO_PERIOD).fill(info)
        return replace(cam, stream=info)
    found = flash_times(
        times,
        [_number(f.level) for f in cam.frames],
        [*club, *ball],
        width_us,
        _number(info.missing_period_us),
        exposure_us,
    )
    found.fill(info)
    if found.reason is not None:
        return replace(cam, stream=info)
    balls, clubs = found.flashes(ball, width_us), found.flashes(club, width_us)
    frames: list[FrameRecord] = []
    for frame, k in zip(cam.frames, found.places, strict=True):
        if k is None:
            frames.append(replace(frame, light=False))
            continue
        opens, closes = found.window(k)
        mine = balls.get(k, [])
        frames.append(
            replace(
                frame,
                open_us=opens,
                close_us=closes,
                ball_flashes=mine,
                club_flashes=clubs.get(k, []),
                flash_us=[b.start_us for b in mine],
                light=found.count(k) > 0,
            )
        )
    return replace(cam, stream=info, frames=frames)


__all__ = [
    "EXPOSURE_SHORT",
    "FEW_FRAMES",
    "FRAME_LOST",
    "MANY_GAPS",
    "MORE_PATTERNS",
    "NO_FLASHES",
    "NO_LIGHT",
    "NO_PATTERN",
    "NO_PERIOD",
    "REASON_TEXTS",
    "SOURCE",
    "FlashTimes",
    "Pattern",
    "all_patterns",
    "count_error",
    "exposure_setting_us",
    "flash_times",
    "patterns",
    "with_flash_times",
]
