"""Statistics of the frame times: frame rate, interval jitter, gaps."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np

# An interval longer than this factor times the median counts as a gap (lost frames).
GAP_FACTOR = 1.5


def _r(value: float, digits: int = 3) -> float:
    return round(float(value), digits)


def interval_stats(times_ns: Sequence[int]) -> dict[str, Any]:
    """Frame rate and interval statistics from the arrival times of the frames (ns).

    jitter_ms is the standard deviation of the intervals. estimated_lost counts the frames
    that are missing in the gaps, with the median interval as the frame period.
    """
    n = len(times_ns)
    result: dict[str, Any] = {"frames": n}
    if n < 2:
        result["fps"] = None
        return result
    t = np.asarray(times_ns, dtype=np.int64)
    d = np.diff(t).astype(np.float64) / 1e6
    duration_s = (t[-1] - t[0]) / 1e9
    median = float(np.median(d))
    gaps = d[d > GAP_FACTOR * median] if median > 0 else d[:0]
    lost = int(sum(max(round(g / median) - 1, 0) for g in gaps)) if median > 0 else 0
    result.update(
        duration_s=_r(duration_s),
        fps=_r((n - 1) / duration_s) if duration_s > 0 else None,
        fps_from_median=_r(1000.0 / median) if median > 0 else None,
        interval_ms_mean=_r(d.mean()),
        interval_ms_median=_r(median),
        interval_ms_min=_r(d.min()),
        interval_ms_max=_r(d.max()),
        interval_ms_p1=_r(np.percentile(d, 1)),
        interval_ms_p99=_r(np.percentile(d, 99)),
        jitter_ms=_r(d.std()),
        gaps=len(gaps),
        estimated_lost=lost,
    )
    return result


def device_time_stats(arrival_ns: Sequence[int], device_ms: Sequence[float | None]) -> dict | None:
    """Statistics of the time stamps that the backend gives (CAP_PROP_POS_MSEC).

    Returns None if the backend gives no usable time stamps (DSHOW gives none).
    `offset_ms` is the arrival time minus the time stamp. If the backend uses the same clock
    as time.perf_counter (QueryPerformanceCounter on Windows), offset_ms is the delay from
    the time stamp to the arrival in Python. That is not sure: see the report.
    """
    pairs = [(a, d) for a, d in zip(arrival_ns, device_ms, strict=True) if d is not None and d > 0]
    if len(pairs) < 2:
        return None
    dev = np.asarray([d for _, d in pairs], dtype=np.float64)
    if not np.all(np.diff(dev) > 0):
        return {"usable": False, "reason": "time stamps do not increase", "count": len(pairs)}
    arrival_ms = np.asarray([a for a, _ in pairs], dtype=np.float64) / 1e6
    offset = arrival_ms - dev
    result = interval_stats([int(round(x * 1e6)) for x in dev])
    result.update(
        usable=True,
        first_ms=_r(dev[0]),
        offset_ms_mean=_r(offset.mean()),
        offset_ms_min=_r(offset.min()),
        offset_ms_max=_r(offset.max()),
        offset_ms_std=_r(offset.std()),
    )
    return result
