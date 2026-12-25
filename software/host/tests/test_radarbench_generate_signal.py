"""The signal model of the generator of the radar bench (issue #413)."""

from __future__ import annotations

import numpy as np
import pytest

from flopshot.radarbench.gen_signal import (
    BEAM_FLOOR,
    WAVELENGTH_M,
    Channel,
    Radar,
    Reflector,
    _fft_size,
    render,
)

FS = 48_000
RADAR = Radar((0.0, 0.0, 0.0))
QUIET = Channel(noise_sigma=0.0)


def _line(speed: float, start: float = 2.0, from_s: float = 0.1):
    """A point on the axis of the beam that comes nearer with ``speed`` from ``from_s`` on."""

    def motion(t: np.ndarray) -> np.ndarray:
        y = start - speed * np.maximum(t - from_s, 0.0)
        return np.stack([np.zeros_like(t), y, np.zeros_like(t)])

    return motion


def _peak_hz(samples: np.ndarray) -> float:
    z = samples[:, 0] + 1j * samples[:, 1]
    spec = np.abs(np.fft.fft(z * np.hanning(z.size), 1 << 17))
    return float(np.fft.fftfreq(spec.size, 1 / FS)[int(spec.argmax())])


@pytest.mark.parametrize("speed", [-20.0, -2.0, 1.0, 5.0, 40.0])
def test_a_reflector_that_comes_nearer_gives_the_positive_doppler_frequency(speed: float) -> None:
    s = render([Reflector("p", _line(speed), 60_000.0)], RADAR, QUIET, 6240, motion_from_s=0.1)
    assert _peak_hz(s[4800:]) == pytest.approx(2.0 * speed / WAVELENGTH_M, abs=8.0)


def test_the_amplitude_obeys_the_range_and_the_beam() -> None:
    def at(position) -> float:
        def motion(t: np.ndarray) -> np.ndarray:
            p = np.repeat(np.asarray(position, float)[:, None], t.size, axis=1)
            p[1] -= 2.0 * np.maximum(t - 0.1, 0.0)  # 322 Hz: in the pass band
            return p

        s = render([Reflector("p", motion, 80_000.0)], RADAR, QUIET, 5280, motion_from_s=0.1)
        return float(np.hypot(s[5000:, 0], s[5000:, 1]).mean())

    near = at((0.0, 0.5, 0.0))
    assert near == pytest.approx(80_000.0, rel=0.1)
    assert at((0.0, 1.0, 0.0)) / near == pytest.approx(0.25, rel=0.1)
    # 40 degrees to the side at the same distance: half the one-way power gain.
    c, d = np.cos(np.radians(40.0)), np.sin(np.radians(40.0))
    assert at((0.5 * d, 0.5 * c, 0.0)) / near == pytest.approx(0.5, rel=0.1)
    assert RADAR.gain(np.array([[0.0], [-1.0], [0.0]]), np.ones(1))[0] == BEAM_FLOOR


def test_a_reflector_at_rest_gives_no_signal() -> None:
    p = Reflector("p", _line(3.0, from_s=0.2), 200_000.0)
    s = render([p], RADAR, QUIET, 14_400, motion_from_s=0.05, fade_db=3.0, seed=4)
    assert np.abs(s[: int(0.199 * FS)]).max() <= 1
    assert np.abs(s[int(0.21 * FS) :]).max() > 1000


def test_the_errors_of_the_channels_give_an_image_and_the_clip_acts() -> None:
    p = [Reflector("p", _line(20.0, start=3.0), 500_000.0)]

    def image_db(channel: Channel) -> float:
        s = render(p, RADAR, channel, 6240, motion_from_s=0.1)[4800:]
        spec = np.abs(np.fft.fft((s[:, 0] + 1j * s[:, 1]) * np.hanning(s.shape[0]), 1 << 15))
        f = np.fft.fftfreq(spec.size, 1 / FS)
        return 20.0 * np.log10(spec[f < -1000].max() / spec[f > 1000].max())

    assert image_db(QUIET) < -50.0
    assert -30.0 < image_db(Channel(0.0, iq_gain_db=1.0, iq_phase_deg=6.0)) < -20.0
    loud = render([], RADAR, Channel(dc_q=2e7, dc_i=-2e7), 100, motion_from_s=None)
    assert (loud[:, 0] == 2**23 - 1).all() and (loud[:, 1] == -(2**23)).all()


def test_the_transform_size_is_fast_and_large_enough() -> None:
    for n in (1, 7, 4801, 262_145, 300_007):
        size = _fft_size(n)
        assert n <= size < 1.2 * n + 2
        for p in (2, 3, 5):
            while size % p == 0:
                size //= p
        assert size == 1
