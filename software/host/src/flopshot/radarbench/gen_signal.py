"""The radar signal of moving reflectors, for the generator of the radar bench (issue #413).

THE DATA IS A MODEL. IT IS NOT A MEASUREMENT. No radar module and no board gave a value of this
module.

The physics is the physics of the test generator ``tests/radar_signal.py`` (which is a different
program: a package cannot import a test):

- A reflector is a point with a position for each time. ``r`` is its distance to the radar. Its
  phase is ``-4 pi r / lambda`` plus a constant. That is the integral of its radial speed. The
  signal is ``z = Q + jI = A exp(j phase)``: a reflector that comes nearer gives a positive
  frequency ``2 v / lambda``.
- The amplitude ``A`` is the amplitude at 0.5 m on the axis of the beam, times ``(0.5 m / r)^2``
  and the one-way power gain of the beam. The beam is a Gaussian with the half widths of 40
  degrees (horizontal) and 17 degrees (vertical) and a floor of 0.03 for the side lobes.

Differences from the test generator, each an assumption:

- **Fading.** The amplitude of a real reflector changes when it turns. Here the amplitude changes
  at random with the distance that the reflector moved (a new value each 0.15 m, linear in dB
  between them). Thus a reflector at rest has a constant amplitude.
- **Amplifier.** Two high-pass stages of 16 Hz and one low-pass stage of 16 kHz (the pass band in
  the README of the K-LC2 daughterboard). Thus a reflector at rest gives no signal. All
  reflectors are at rest for a long time before the first movement.
- **Errors of I and Q.** The two channels do not have the same gain, and their phase difference
  is not exactly 90 degrees. Thus each reflector also gives a weak image at the negative
  frequency.
- Below 0.1 m the range loss stays the loss at 0.1 m.
- White Gaussian noise, a DC value for each channel, and mains hum (the mains frequency and its
  harmonics 2 and 3). They do not go through the amplifier model. Then rounding and the 24-bit
  clip.

Not in the model: reflections by way of the floor or the wall, the shadow of one reflector on a
different one, the vibration of the enclosure, the flashes, the phase noise of the module, the
saturation of the module and of the amplifier before the converter, and the delay of the filter
of the converter (363 us).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np

from flopshot.analysis.radar import RadarSettings
from flopshot.radarbench.format import FS_HZ, S24_MAX, S24_MIN

WAVELENGTH_M = RadarSettings().wavelength_m
RANGE_REF_M = 0.5
RANGE_MIN_M = 0.1
BEAM_HALF_H_DEG = 40.0
BEAM_HALF_V_DEG = 17.0
BEAM_FLOOR = 0.03
HIGH_PASS_HZ = (16.0, 16.0)
LOW_PASS_HZ = 16_000.0
FADE_STEP_M = 0.15
_PAD_S = 0.3  # the high-pass filter is at rest again after this time (30 time constants)

#: The position (3, m) in metres for the times (s, from the start of the case). It is constant
#: before the first movement of the case.
Motion = Callable[[np.ndarray], np.ndarray]


@dataclass(frozen=True, slots=True)
class Reflector:
    """A moving point. ``amplitude``: counts at 0.5 m on the axis of the beam. ``until_s``: the
    reflector is gone after this time (a ball in the net); its amplitude goes to 0 in 5 ms."""

    name: str
    motion: Motion
    amplitude: float
    until_s: float | None = None


@dataclass(frozen=True, slots=True)
class Radar:
    """The position of the antenna (fixture frame, m) and the direction of its beam. With the
    two angles 0 the axis is +y (across the target line, to the player)."""

    position: tuple[float, float, float]
    yaw_deg: float = 0.0
    pitch_deg: float = 0.0

    def gain(self, rel: np.ndarray, r: np.ndarray) -> np.ndarray:
        """The one-way power gain (1 on the axis) for the vectors ``rel`` (3, m)."""
        a, b = math.radians(self.yaw_deg), math.radians(self.pitch_deg)
        axis = (math.sin(a) * math.cos(b), math.cos(a) * math.cos(b), math.sin(b))
        side = (math.cos(a), -math.sin(a), 0.0)
        up = (-math.sin(a) * math.sin(b), -math.cos(a) * math.sin(b), math.cos(b))
        x, y, z = rel
        az = np.degrees(
            np.arctan2(x * side[0] + y * side[1], x * axis[0] + y * axis[1] + z * axis[2])
        )
        el = np.degrees(
            np.arcsin(np.clip((x * up[0] + y * up[1] + z * up[2]) / np.maximum(r, 1e-9), -1, 1))
        )
        g = np.exp(-math.log(2.0) * ((az / BEAM_HALF_H_DEG) ** 2 + (el / BEAM_HALF_V_DEG) ** 2))
        return np.maximum(g, BEAM_FLOOR)


@dataclass(frozen=True, slots=True)
class Channel:
    """The noise and the errors of the two channels (counts, dB, degrees)."""

    noise_sigma: float = 900.0
    dc_q: float = 0.0
    dc_i: float = 0.0
    hum_hz: float = 50.0
    hum_counts: float = 0.0
    iq_gain_db: float = 0.0
    iq_phase_deg: float = 0.0


def range_and_amplitude(
    reflector: Reflector, radar: Radar, t_s: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """The distance (m) and the amplitude (counts, with no fading) of a reflector."""
    rel = reflector.motion(t_s) - np.asarray(radar.position, float)[:, None]
    return _range_and_amplitude(reflector, radar, rel, t_s)


def _range_and_amplitude(reflector: Reflector, radar: Radar, rel: np.ndarray, t_s: np.ndarray):
    r = np.sqrt(rel[0] ** 2 + rel[1] ** 2 + rel[2] ** 2)
    amp = reflector.amplitude * radar.gain(rel, r) * (RANGE_REF_M / np.maximum(r, RANGE_MIN_M)) ** 2
    if reflector.until_s is not None:
        amp = amp * np.clip((reflector.until_s - t_s) / 0.005, 0.0, 1.0)
    return r, amp


def _fading(rel: np.ndarray, fade_db: float, rng: np.random.Generator) -> np.ndarray:
    d = np.diff(rel, axis=1)
    moved = np.concatenate([[0.0], np.cumsum(np.sqrt(d[0] ** 2 + d[1] ** 2 + d[2] ** 2))])
    knots = np.arange(int(moved[-1] / FADE_STEP_M) + 2)
    db = fade_db * np.clip(rng.normal(size=knots.size), -2.0, 2.0)
    return 10.0 ** (np.interp(moved / FADE_STEP_M, knots, db) / 20.0)


def _fft_size(n: int) -> int:
    """The smallest size of n or more with only the factors 2, 3 and 5 (a fast transform)."""
    best = 1 << max(0, n - 1).bit_length()
    p5 = 1
    while p5 < best:
        p35 = p5
        while p35 < best:
            size = p35
            while size < n:
                size *= 2
            best = min(best, size)
            p35 *= 3
        p5 *= 5
    return best


def _amplifier(z: np.ndarray) -> np.ndarray:
    """The pass band of the amplifier. ``z`` starts at rest at 0."""
    n = z.size
    size = _fft_size(n + int(_PAD_S * FS_HZ))
    jf = 1j * np.fft.fftfreq(size, 1.0 / FS_HZ)
    h = 1.0 / (1.0 + jf / LOW_PASS_HZ)
    for corner in HIGH_PASS_HZ:
        h = h * (jf / (jf + corner))
    return np.fft.ifft(np.fft.fft(z, size) * h)[:n]


def render(
    reflectors: Sequence[Reflector],
    radar: Radar,
    channel: Channel,
    n: int,
    *,
    motion_from_s: float | None,
    fade_db: float = 0.0,
    seed: int = 0,
) -> np.ndarray:
    """The (n, 2) int32 samples: column 0 = Q, column 1 = I. Row k is at the time k / 48000 s.
    Before ``motion_from_s`` there is no signal of a reflector."""
    out = np.random.default_rng([seed, 1]).normal(0.0, channel.noise_sigma, size=(n, 2))
    t = np.arange(n) / FS_HZ
    out[:, 0] += channel.dc_q
    out[:, 1] += channel.dc_i
    if channel.hum_counts:
        for k, part in ((1, 1.0), (2, 0.4), (3, 0.2)):
            w = 2.0 * math.pi * k * channel.hum_hz * t
            out[:, 0] += part * channel.hum_counts * np.sin(w)
            out[:, 1] += part * channel.hum_counts * np.sin(w + 0.5 * k)
    if reflectors and motion_from_s is not None:
        first = min(n, max(0, math.floor(motion_from_s * FS_HZ)))
        tm = t[first:]
        z = np.zeros(tm.size, complex)
        pos = np.asarray(radar.position, float)[:, None]
        for j, reflector in enumerate(reflectors if tm.size else ()):
            rng = np.random.default_rng([seed, 2, j])
            rel = reflector.motion(tm) - pos
            r, amp = _range_and_amplitude(reflector, radar, rel, tm)
            if fade_db:
                amp = amp * _fading(rel, fade_db, rng)
            phase = rng.uniform(0.0, 2.0 * math.pi) - 4.0 * math.pi / WAVELENGTH_M * r
            part = amp * np.cos(phase) + 1j * (amp * np.sin(phase))
            z += part - part[0]  # the amplifier is at rest: no signal of a reflector at rest
        if tm.size:
            z = _amplifier(z)
            gain = 10.0 ** (channel.iq_gain_db / 20.0)
            eps = math.radians(channel.iq_phase_deg)
            out[first:, 0] += z.real
            out[first:, 1] += gain * (z.imag * math.cos(eps) + z.real * math.sin(eps))
    return np.clip(np.rint(out), S24_MIN, S24_MAX).astype(np.int32)
