"""Simulated sample times of a camera, as Windows gives them (issue #603, frameclock.py).

The frames end on a straight line (period approximately 8.29 ms). The stamp of a frame is the end
of its block of 16 ms; a second frame of the block comes 30 to 70 us later. Some blocks are late.
The arrival is 0.3 ms or more after the stamp.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

BLOCK_NS = 16e6


@dataclass
class Stream:
    """The frames that arrived. ``number``: the true number, with the lost frames."""

    number: np.ndarray
    line: np.ndarray  # ns, the end of the frame
    stamp: np.ndarray
    arrival: np.ndarray
    mark: np.ndarray  # Discontinuity

    @property
    def lost(self) -> np.ndarray:
        """The lost frames directly before each frame."""
        return np.r_[0, np.diff(self.number) - 1]


def lines(count: int, period: float, rng: np.random.Generator, start: float = 1e12) -> np.ndarray:
    """The ends of the frames, with a slow drift of the period (10 ppm)."""
    i = np.arange(count)
    swing = 1e-5 * period * count / (2 * np.pi)
    return start + i * period + swing * np.sin(2 * np.pi * i / count + rng.uniform(0, 6))


def bursts(count: int, every: float, rng: np.random.Generator, longest: int = 30) -> np.ndarray:
    """True for each lost frame: groups of 1 to ``longest``, about ``every`` frames apart. Some
    come directly one after the other."""
    lost = np.zeros(count, bool)
    at = 150 + int(rng.exponential(every))
    while at < count - 200:
        size = int(rng.integers(1, longest + 1 if rng.random() < 0.5 else 5))
        lost[at : at + size] = True
        at += size + 1 + int(rng.exponential(every) if rng.random() < 0.6 else rng.integers(0, 20))
    return lost


def stream(
    line: np.ndarray, lost: np.ndarray, rng: np.random.Generator, late: float = 0.005
) -> Stream:
    """``late``: the part of the blocks that is late (up to 9 ms); 8 times more near a loss."""
    count = len(line)
    phase = rng.uniform(0, BLOCK_NS)
    block = np.ceil((line - line[0] - phase) / BLOCK_NS)
    near = np.convolve(lost, np.ones(121), "same") > 0
    _, group = np.unique(block, return_inverse=True)
    late_block = np.zeros(group.max() + 1, bool)
    hot = np.zeros(group.max() + 1, bool)
    np.logical_or.at(hot, group, near)
    late_block = rng.random(len(hot)) < np.where(hot, 8 * late, late)
    delay = np.where(late_block, np.minimum(rng.exponential(2.5e6, len(hot)), 9e6), 0)
    second = np.r_[False, np.diff(block) == 0]
    stamp = line[0] + phase + block * BLOCK_NS + delay[group] + rng.uniform(0, 2e4, count)
    stamp += np.where(second, rng.uniform(3e4, 7e4, count), 0)
    stamp = np.maximum.accumulate(stamp)
    arrival = stamp + rng.uniform(3e5, 1.2e6, count) + near * rng.exponential(1e7, count)
    kept = np.flatnonzero(~lost)
    return Stream(
        kept,
        line[kept],
        stamp[kept].astype(np.int64),
        np.maximum.accumulate(arrival)[kept].astype(np.int64),
        np.r_[True, np.diff(kept) > 1],
    )
