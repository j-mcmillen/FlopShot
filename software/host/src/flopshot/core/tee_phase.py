"""The index of the watch frames (contract section 2.3; review finding A4). Pure functions.

The phase of a run is the median of (frame time - start) modulo the period: it does not need
frame 0, and it follows a drift of the clocks. The whole periods of the camera delay come from
a known delay. The index test compares the zone brightness of the frames of each index class.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Iterable

import numpy as np

from flopshot.teewatch.types import TeeZone

#: The index test before "Watch flash not seen": at least this many frames of each kind.
PARITY_MIN_FRAMES = 4


def zone_mean(image: np.ndarray, zone: TeeZone | None) -> float | None:
    """The mean grey level of the square around the zone (the index test of the watch
    frames). None without a zone or pixels."""
    if zone is None or image.ndim < 2:
        return None
    h, w = image.shape[:2]
    x0, x1 = max(0, int(zone.cx - zone.r)), min(w, int(math.ceil(zone.cx + zone.r)) + 1)
    y0, y1 = max(0, int(zone.cy - zone.r)), min(h, int(math.ceil(zone.cy + zone.r)) + 1)
    if x1 <= x0 or y1 <= y0:
        return None
    return float(np.mean(image[y0:y1, x0:x1]))


def watch_phase(times_ns: Iterable[int], start_ns: int, period_ns: int) -> float | None:
    """The phase of the frames of a watch run: the median of (time - start) modulo the
    period (circular: the values near 0 and near the period are neighbours). In
    [-period / 4, 3 x period / 4). None without frames."""
    residuals = [(t - start_ns) % period_ns for t in times_ns]
    if not residuals:
        return None
    angles = [2 * math.pi * r / period_ns for r in residuals]
    centre = math.atan2(sum(map(math.sin, angles)), sum(map(math.cos, angles)))
    c = centre * period_ns / (2 * math.pi)
    unwrapped = [r + period_ns * round((c - r) / period_ns) for r in residuals]
    m = statistics.median(unwrapped)
    return ((m + period_ns / 4) % period_ns) - period_ns / 4


def camera_delay(phase: float | None, known: float | None, period_ns: int) -> float:
    """The camera delay (ns) of a run: the phase, plus the whole periods that bring it nearest
    to ``known`` (the last value of the run, so that a drift does not jump by a period; else
    the delay of the shot records or of the session before). Without a phase: ``known``, or
    0."""
    if phase is None:
        return known if known is not None else 0.0
    if known is None:
        return phase
    return phase + period_ns * round((known - phase) / period_ns)


def best_shift(samples: list[tuple[int, float]], div: int) -> list[tuple[int, float]]:
    """The index test: for each shift s (0 to div - 1), the mean of the frames with
    ``(i + s) mod div == 0`` minus the mean of the others. ``samples``: (index, zone mean).
    Sorted, the best first. Empty if a kind has fewer than ``PARITY_MIN_FRAMES`` frames."""
    result: list[tuple[int, float]] = []
    for s in range(max(1, div)):
        lit = [m for i, m in samples if (i + s) % div == 0]
        dark = [m for i, m in samples if (i + s) % div != 0]
        if len(lit) < PARITY_MIN_FRAMES or len(dark) < PARITY_MIN_FRAMES:
            return []
        result.append((s, statistics.fmean(lit) - statistics.fmean(dark)))
    return sorted(result, key=lambda x: -x[1])


def shift_noise(samples: list[tuple[int, float]], div: int, shift: int) -> float:
    """The noise of the difference of ``best_shift`` for ``shift``: the standard error of
    (mean of the lit class - mean of the others), from the spread in each class. inf if a
    class has fewer than 2 frames."""
    lit = [m for i, m in samples if (i + shift) % div == 0]
    dark = [m for i, m in samples if (i + shift) % div != 0]
    if len(lit) < 2 or len(dark) < 2:
        return math.inf
    var = statistics.variance(lit) / len(lit) + statistics.variance(dark) / len(dark)
    return math.sqrt(var)
