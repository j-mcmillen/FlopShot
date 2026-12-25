"""Detector v1 of the radar bench: the C code against an independent calculation (issue #413).

The calculation uses the method text of ``radar_det_v1.h`` and the FFT of numpy. The unit tests of
the C code are in ``software/firmware/test/test_host.c``. The tests compile
``software/firmware/test/radar_replay.c`` with the detectors of ``software/firmware/main``. With no
C compiler they are skipped.
The data is a model. It is not a measurement of a real swing.
"""

from __future__ import annotations

import numpy as np
import pytest

from flopshot.radarbench.generate import make_case
from flopshot.radarbench.replay import NoCompilerError, Replayer, Run, RunResult

BLOCK, SIZE, BIN_HZ, WARMUP = 240, 256, 187.5, 20


@pytest.fixture(scope="module")
def replayer(tmp_path_factory: pytest.TempPathFactory) -> Replayer:
    try:
        return Replayer(cache=tmp_path_factory.mktemp("radar-v1"))
    except NoCompilerError as exc:
        pytest.skip(f"the C code of the detectors needs a C compiler: {exc}")


def run(replayer: Replayer, samples: np.ndarray, **extra: float) -> RunResult:
    v1 = replayer.detector("v1")
    return replayer.run(samples, [Run(v1, v1.params(None, None, extra), 0)], per_block=True)[0]


def independent_v1(samples: np.ndarray, threshold: float, blocks: int, lo: int, hi: int):
    """The value, the frequency and the detections of v1 with direction 1, dir_ratio 2 and no
    track rule, in double precision."""
    x = samples[: len(samples) // BLOCK * BLOCK].reshape(-1, BLOCK, 2) / 2.0**23
    x = x - x.mean(axis=1, keepdims=True)
    window = np.sin(np.pi * (np.arange(BLOCK) + 0.5) / BLOCK) ** 2
    spectrum = np.fft.fft((x[..., 0] + 1j * x[..., 1]) * window, SIZE, axis=1)
    powers = np.abs(spectrum) ** 2 / (SIZE * np.sum(window**2))
    near, far = np.arange(lo, hi + 1), SIZE - np.arange(lo, hi + 1)
    floor, in_floor, in_sequence = np.zeros(SIZE), 0, 0
    values, freqs, found = [], [], []
    for k, p in enumerate(powers):
        value = freq = 0.0
        over = loud = False
        if in_floor >= WARMUP:
            value = p[near].sum() / floor[near].sum()
            loud = max(value, p[far].sum() / floor[far].sum()) > threshold
            over = value > threshold and p[near].sum() > 2.0 * p[far].sum()
            freq = near[np.argmax(p[near] - floor[near])] * BIN_HZ
        in_floor = in_floor if loud else min(in_floor + 1, 200)
        floor = floor + (p - floor) / (2000 if loud else in_floor)
        in_sequence = in_sequence + 1 if over else 0
        if in_sequence == blocks:
            found.append(k)
            in_sequence = 0
        values.append(value)
        freqs.append(freq)
    return np.array(values), np.array(freqs), found


@pytest.mark.parametrize(("kind", "seed"), [("swing", 3), ("waggle", 4)])
def test_the_c_code_does_the_method_of_its_text(replayer: Replayer, kind: str, seed: int) -> None:
    given = {"club_speed_mps": 40.0} if kind == "swing" else {}
    _, samples = make_case(kind, seed, **given)
    c = run(replayer, samples)
    value, freq, found = independent_v1(samples, 6.0, 3, 8, 53)  # 1500 Hz to 9937.5 Hz
    np.testing.assert_allclose(c.value, value, rtol=2e-3)
    assert np.mean(c.freq_hz == freq) > 0.99  # two bins can have almost the same power
    assert list(c.detection_blocks) == found
    assert bool(found) == (kind == "swing")


def test_a_swing_gives_its_first_detection_in_the_downswing(replayer: Replayer) -> None:
    case, samples = make_case("swing", 3, club_speed_mps=40.0)
    first = run(replayer, samples).first_us
    assert first is not None
    assert case.swing_from_us < first < case.impact_us


@pytest.mark.parametrize("kind", ["noise", "waggle", "walk", "ball_place", "other"])
def test_a_movement_that_is_not_a_swing_gives_no_detection(replayer: Replayer, kind: str) -> None:
    for seed in (1, 2):
        _, samples = make_case(kind, seed)
        assert len(run(replayer, samples).detection_blocks) == 0
