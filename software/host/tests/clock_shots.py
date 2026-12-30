"""Shots with the frame times of the camera reader (issue #603): the exposures, the flashes, the
light of each frame and the errors of the clocks are simulated."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from flopshot.analysis.clockflash import (
    BETWEEN_EXPOSURES,
    ClockTimes,
    FrameTime,
    clock_flash_times,
)

PERIOD = 8290.0
WIDTH = 30


@dataclass
class ClockShot:
    times: list[FrameTime]
    levels: list[float]
    lit: list[bool | None]
    starts: list[int]
    #: For each flash: the numbers of the frames that have a part of its light, the most first.
    truth: list[list[int]]
    setting_us: float
    tolerance_us: float
    #: A flash that gives light to two frames, or that is in no exposure.
    divided: bool = False
    #: The flashes with at most half of their light in an exposure.
    partly: set[int] = field(default_factory=set)
    kept: list[int] = field(default_factory=list)  # the exposure of each frame

    def solve(self) -> ClockTimes:
        found = clock_flash_times(
            self.times,
            self.levels,
            self.lit,
            self.starts,
            WIDTH,
            self.setting_us,
            self.tolerance_us,
            PERIOD,
        )
        assert found is not None
        return found

    def faults(self, found: ClockTimes) -> int:
        """The flashes that the result gives to a frame without their light."""
        inside, outside = found.flashes(self.starts, WIDTH)
        first = next(k for k in found.places if k is not None)
        offset = self.kept[0] - first
        given = {f.flash: k + offset for k, flashes in inside.items() for f in flashes}
        wrong = 0
        for n, frames in enumerate(self.truth):
            if n in given:
                wrong += given[n] not in frames
            else:
                (reason,) = [o.reason for o in outside if o.flash == n]
                saved = [k for k in frames if k in self.kept]
                wrong += bool(saved) if reason != BETWEEN_EXPOSURES else n not in self.partly
        return wrong


def make(
    rng: np.random.Generator,
    starts: list[int],
    *,
    gap: bool,
    clock_us: float = 600.0,
    lose: float = 0.0,
    spread: float = 0.12,
    light: float = 2.5,
    noise: float = 0.01,
    fall: float = 1.0,
    start_offset: float = 0.0,
) -> ClockShot:
    """``gap``: the exposure 7831 us (setting -7). Else no time between two exposures.
    ``clock_us``: the largest error of the relation of the clocks. ``fall``: the light of the last
    flash divided by that of the first one. ``start_offset``: the part of the light of each frame
    that the camera does not show (grey levels). At the bench: 0.55 of the light of one flash."""
    exposure = 7831.0 if gap else PERIOD
    phase = float(rng.uniform(0, PERIOD))
    opens = phase + PERIOD * np.arange(-8, 18)
    level = 1.3 + rng.normal(0.0, noise, len(opens)) + 0.05 * np.linspace(0, 1, len(opens))
    light_of = np.zeros(len(opens))
    truth: list[list[int]] = []
    divided = False
    partly = set()
    for n, start in enumerate(starts):
        value = light * float(1 + rng.uniform(-spread, spread))
        value *= 1 + (fall - 1) * n / max(len(starts) - 1, 1)
        parts: list[tuple[float, int]] = []
        for k, a in enumerate(opens):
            part = min(start + WIDTH, a + exposure) - max(start, a)
            if part > 0:
                parts.append((part / WIDTH, k))
                light_of[k] += value * part / WIDTH
        parts.sort(reverse=True)
        divided |= len(parts) != 1
        if not parts or parts[0][0] <= 0.5:
            partly.add(n)
        truth.append([k for _, k in parts])
    level += np.maximum(light_of - start_offset, 0.0)
    error = float(rng.uniform(-clock_us, clock_us))
    line = opens + exposure + 200.0 + error + rng.normal(0.0, 30.0, len(opens))
    kept = [k for k in range(len(opens)) if rng.random() >= lose]
    levels = [round(float(level[k]), 2) for k in kept]
    base = np.median(sorted(levels)[: max(len(levels) // 2, 1)])
    lit = [bool(v - base > 0.3) for v in levels]
    return ClockShot(
        [FrameTime(float(line[k]), True) for k in kept],
        levels,
        [v if any(lit) else None for v in lit],
        starts,
        truth,
        7812.5 if gap else 15625.0,
        200.0 + clock_us,
        divided,
        partly,
        kept,
    )
