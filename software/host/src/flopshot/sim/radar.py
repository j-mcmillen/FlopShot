"""Synthetic radar data for the simulated controller.

The data is like ``software/docs/examples/shot-record/make_example.py``: Gaussian noise
(sigma 900) on the two channels, with Doppler tones for a swing: the club approaches
(near 6 kHz) before the impact, and the ball leaves (near 11 kHz) after it.

The samples are a function of the sample index only. The noise of each segment comes from
a generator seeded with (seed, segment), so a dump and a shot that cover the same samples
give the same values. Sample index 0 is the first sample after the start of the radar.
"""

from __future__ import annotations

import threading

import numpy as np

from flopshot.link.protocol import S24_MAX, S24_MIN

FS = 48_000
BLOCK = 240  # samples in one 5 ms detector block
NOISE_SIGMA = 900.0
SEGMENT = 4800  # samples in one noise segment (100 ms)
RADAR_START_US = 100_000  # controller time of radar sample 0 (simulated)

# The swing, relative to the impact sample (seconds), as in make_example.py
CLUB_START_S = -0.015
CLUB_END_S = 0.0015
BALL_START_S = 0.0065
BALL_DECAY_S = 0.040
SWING_END_S = 0.300
CLUB_AMP = 60_000.0
BALL_AMP = 90_000.0
CLUB_HZ = 6000.0
BALL_HZ = 11_000.0


def sample_index(us: int) -> int:
    """The radar sample index at a controller time (the nearest sample).

    ``sample_index(sample_us(i)) == i`` for all i.
    """
    return ((us - RADAR_START_US) * FS + 500_000) // 1_000_000


def sample_us(index: int) -> int:
    """The controller time of a radar sample (rounded to 1 us)."""
    return RADAR_START_US + (index * 1_000_000 + FS // 2) // FS


class SyntheticRadar:
    """Samples of the two channels (Q, I) for any range of sample indexes."""

    def __init__(self, seed: int) -> None:
        self._seed = seed
        self._cache: dict[int, np.ndarray] = {}
        self._swings: list[int] = []  # impact sample indexes
        self._lock = threading.Lock()

    def add_swing(self, impact_index: int) -> None:
        with self._lock:
            self._swings.append(impact_index)

    def forget_before(self, index: int) -> None:
        """Drop cached noise and swings older than ``index`` (the end of the ring buffer)."""
        with self._lock:
            first_seg = index // SEGMENT
            for seg in [s for s in self._cache if s < first_seg - 1]:
                del self._cache[seg]
            margin = int(SWING_END_S * FS)
            self._swings = [s for s in self._swings if s + margin >= index]

    def _noise(self, seg: int) -> np.ndarray:
        block = self._cache.get(seg)
        if block is None:
            rng = np.random.default_rng([self._seed, seg])
            block = rng.normal(0.0, NOISE_SIGMA, size=(SEGMENT, 2))
            self._cache[seg] = block
        return block

    def samples(self, first: int, n: int) -> np.ndarray:
        """An (n, 2) int32 array: column 0 is Q, column 1 is I."""
        if n <= 0:
            return np.zeros((0, 2), dtype=np.int32)
        with self._lock:
            out = np.empty((n, 2), dtype=np.float64)
            pos = first
            while pos < first + n:
                seg, off = divmod(pos, SEGMENT)
                take = min(SEGMENT - off, first + n - pos)
                out[pos - first : pos - first + take] = self._noise(seg)[off : off + take]
                pos += take
            swings = list(self._swings)
        idx = np.arange(first, first + n)
        for impact in swings:
            lo = impact + int(CLUB_START_S * FS)
            hi = impact + int(SWING_END_S * FS)
            if hi <= first or lo >= first + n:
                continue
            t_rel = (idx - impact) / FS
            t_abs = idx / FS
            club = ((t_rel > CLUB_START_S) & (t_rel < CLUB_END_S)).astype(np.float64)
            ball = np.where(
                (t_rel > BALL_START_S) & (t_rel < SWING_END_S),
                np.exp(-(t_rel - BALL_START_S) / BALL_DECAY_S),
                0.0,
            )
            pc, pb = 2 * np.pi * CLUB_HZ * t_abs, 2 * np.pi * BALL_HZ * t_abs
            out[:, 0] += CLUB_AMP * club * np.cos(pc) + BALL_AMP * ball * np.cos(pb)
            out[:, 1] += CLUB_AMP * club * np.sin(pc) + BALL_AMP * ball * np.sin(pb)
        return np.clip(np.rint(out), S24_MIN, S24_MAX).astype(np.int32)

    def detector(self, first_block: int, n_blocks: int) -> list[float]:
        """Detector values of 5 ms blocks: block power divided by the noise floor.

        Rounded to 0.01, maximum 9999.99 (controller link, section 7.7).
        """
        if n_blocks <= 0:
            return []
        s = self.samples(first_block * BLOCK, n_blocks * BLOCK).astype(np.float64)
        power = (s**2).sum(axis=1).reshape(n_blocks, BLOCK).mean(axis=1)
        values = power / (2 * NOISE_SIGMA**2)
        return [min(round(float(v), 2), 9999.99) for v in values]
