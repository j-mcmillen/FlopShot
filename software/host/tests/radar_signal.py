"""A physical radar signal for the tests of ``flopshot.analysis.radar`` (test only).

vision-design.md section 8.10 gives the assumptions. The generator is independent of the
estimator: it does not use the pass-by formula. For each moving point it calculates the distance
to the radar on a fine time grid, the radial speed ``v_r = (p - p_radar) . v / |p - p_radar|``
from the velocity of the point, and the phase ``-4 pi / lambda x integral(v_r dt)`` (an
approaching point gives a positive frequency). Q = amplitude x cos(phase), I = amplitude x
sin(phase), as ``flopshot.sim.radar``.

The amplitude of a point is its amplitude at ``range_ref_m`` on the axis of the beam, times the
two-way range loss ``(range_ref_m / r)^2`` and the one-way power gain of the beam (the received
voltage of a two-way path is in proportion to the one-way power gain). The beam is a Gaussian
with half-power half-widths of 40 degrees (horizontal) and 17 degrees (vertical): the 80 x 34
degree beam of the K-LC2 (hardware specifications, section 3.6), with a floor for the side
lobes.

Each flash gives an artefact: ``artefact_counts`` on the two channels for ``artefact_us`` from
the start of the flash (a step), or, with ``artefact_hz``, a tone of that frequency and amplitude
(a ringing in the band of the Doppler signal). Then Gaussian noise, rounding and the 24-bit clip.

``club_arc``, ``ball_line`` and ``radar_placement`` give the paths and the radar position of the
acceptance cases. Frame: the fixture frame of vision-frames.md (x along the target line, y to
the left, z up, the origin on the mat below the ball).
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np

S24_MAX = 2**23 - 1
WAVELENGTH_M = 299_792_458.0 / 24.125e9
BALL_RADIUS_M = 0.021335
BALL_MASS_KG = 0.04593
GRAVITY_MPS2 = 9.81

PositionFn = Callable[[np.ndarray], np.ndarray]


@dataclass(frozen=True, slots=True)
class Path:
    """A moving point between two times (controller us). ``position(t_us)`` gives (m, 3) metres.
    ``amplitude``: the amplitude (counts) at ``range_ref_m`` on the axis of the beam."""

    t_from_us: float
    t_to_us: float
    position: PositionFn
    amplitude: float


@dataclass(frozen=True, slots=True)
class Beam:
    """The beam of the radar: axis, up direction, half-power half-widths (degrees), floor."""

    axis: tuple[float, float, float] = (0.0, 1.0, 0.0)
    up: tuple[float, float, float] = (0.0, 0.0, 1.0)
    half_h_deg: float = 40.0
    half_v_deg: float = 17.0
    floor: float = 0.03

    def gain(self, d: np.ndarray) -> np.ndarray:
        """The one-way power gain (1 on the axis) for the directions ``d`` (m, 3)."""
        ax = np.asarray(self.axis, float)
        ax /= np.linalg.norm(ax)
        up = np.asarray(self.up, float)
        up = up - (up @ ax) * ax
        up /= np.linalg.norm(up)
        side = np.cross(up, ax)
        u = d / np.linalg.norm(d, axis=1, keepdims=True)
        az = np.degrees(np.arctan2(u @ side, u @ ax))
        el = np.degrees(np.arcsin(np.clip(u @ up, -1.0, 1.0)))
        g = np.exp(-math.log(2.0) * ((az / self.half_h_deg) ** 2 + (el / self.half_v_deg) ** 2))
        return np.maximum(g, self.floor)


def radar_signal(
    *,
    fs: float = 48000.0,
    first_us: float,
    n: int,
    paths: Sequence[Path],
    radar_pos: Sequence[float],
    noise_sigma: float = 900.0,
    flash_starts_us: Sequence[float] = (),
    artefact_counts: float = 2e6,
    artefact_us: float = 1000.0,
    artefact_hz: float = 0.0,
    seed: int = 0,
    wavelength_m: float = WAVELENGTH_M,
    beam: Beam | None = None,
    range_ref_m: float = 0.5,
    oversample: int = 8,
) -> np.ndarray:
    """The (n, 2) int32 samples: column 0 = Q, column 1 = I (shot record format, section 5.5)."""
    beam = beam or Beam()
    rp = np.asarray(radar_pos, float)
    t_us = first_us + np.arange(n) * 1e6 / fs
    out = np.zeros((n, 2))
    for path in paths:
        sel = (t_us >= path.t_from_us) & (t_us <= path.t_to_us)
        if not sel.any():
            continue
        i0, i1 = int(np.argmax(sel)), int(n - 1 - np.argmax(sel[::-1]))
        # The fine grid: ``oversample`` points per sample, from sample i0 to sample i1.
        tf = t_us[i0] + np.arange((i1 - i0) * oversample + 1) * (1e6 / fs / oversample)
        dt_s = 1.0 / (fs * oversample)
        p = path.position(tf)
        v = np.gradient(p, dt_s, axis=0)
        rel = p - rp
        r = np.linalg.norm(rel, axis=1)
        v_r = np.einsum("ij,ij->i", rel, v) / r
        # Trapezoid integral of the radial speed.
        dist = np.concatenate([[0.0], np.cumsum(0.5 * (v_r[1:] + v_r[:-1]) * dt_s)])
        phase = -4.0 * math.pi / wavelength_m * dist
        amp = path.amplitude * beam.gain(rel) * (range_ref_m / r) ** 2
        # A 0.5 ms raised-cosine start and end: no step at the ends of a path.
        ramp = 0.5e3
        edge = np.minimum(tf - tf[0], tf[-1] - tf)
        amp = amp * np.where(edge < ramp, 0.5 - 0.5 * np.cos(np.pi * edge / ramp), 1.0)
        take = slice(0, None, oversample)
        out[i0 : i1 + 1, 0] += (amp * np.cos(phase))[take]
        out[i0 : i1 + 1, 1] += (amp * np.sin(phase))[take]
    for start in flash_starts_us:
        hit = (t_us >= start) & (t_us < start + artefact_us)
        if artefact_hz:
            ph = 2.0 * math.pi * artefact_hz * (t_us[hit] - start) * 1e-6
            out[hit, 0] += artefact_counts * np.cos(ph)
            out[hit, 1] += artefact_counts * np.sin(ph)
        else:
            out[hit] += artefact_counts
    rng = np.random.default_rng(seed)
    out += rng.normal(0.0, noise_sigma, size=out.shape)
    return np.clip(np.rint(out), -S24_MAX, S24_MAX).astype(np.int32)


# ---------------------------------------------------------------- the paths of the acceptance cases


def club_arc(
    *,
    impact_us: float,
    ball_m: np.ndarray,
    speed_mps: float,
    speed_after_mps: float,
    radius_m: float,
    plane_deg: float,
    attack_deg: float = 0.0,
    path_deg: float = 0.0,
) -> PositionFn:
    """The club head point on a circle that ends at the back of the ball at the impact.

    The velocity at the impact has the direction of the target line, turned up by ``attack_deg``
    and to the left by ``path_deg``. The centre of the circle is ``radius_m`` from the impact
    point, in the swing plane, toward the player (+y) and up, ``plane_deg`` from the mat. The
    speed is ``speed_mps`` before the impact and ``speed_after_mps`` after it (the momentum that
    the ball takes).
    """
    a, b = math.radians(attack_deg), math.radians(path_deg)
    e1 = np.array([math.cos(a) * math.cos(b), math.cos(a) * math.sin(b), math.sin(a)])
    ph = math.radians(plane_deg)
    e2 = np.array([0.0, math.cos(ph), math.sin(ph)])
    e2 = e2 - (e2 @ e1) * e1
    e2 /= np.linalg.norm(e2)
    contact = np.asarray(ball_m, float) - BALL_RADIUS_M * e1
    centre = contact + radius_m * e2

    def position(t_us: np.ndarray) -> np.ndarray:
        t = (np.asarray(t_us, float) - impact_us) * 1e-6
        theta = np.where(t < 0.0, speed_mps * t, speed_after_mps * t) / radius_m
        return (
            centre[None, :]
            - radius_m * np.cos(theta)[:, None] * e2[None, :]
            + radius_m * np.sin(theta)[:, None] * e1[None, :]
        )

    return position


def drag_k_per_m() -> float:
    """The drag constant of the flight model of the repo (0.005623 per metre)."""
    from flopshot.synth.flight import DragModel

    return float(DragModel().k_per_m)


def ball_line(
    *,
    launch_us: float,
    ball_m: np.ndarray,
    speed_mps: float,
    vla_deg: float,
    hla_deg: float,
    duration_s: float = 0.08,
) -> PositionFn:
    """The ball from the launch: gravity and the quadratic drag of the flight model of the repo
    (``flopshot.synth.flight.DragModel``, ``a = -k |v| v``; no lift), integrated on a 50 us
    grid (RK4) and interpolated. The ball is at rest before the launch."""
    va, ha = math.radians(vla_deg), math.radians(hla_deg)
    v0 = speed_mps * np.array(
        [math.cos(va) * math.cos(ha), math.cos(va) * math.sin(ha), math.sin(va)]
    )
    k = drag_k_per_m()
    g = np.array([0.0, 0.0, -GRAVITY_MPS2])

    def acc(v: np.ndarray) -> np.ndarray:
        return g - k * np.linalg.norm(v) * v

    h = 50e-6
    steps = int(duration_s / h) + 1
    pos = np.empty((steps + 1, 3))
    p, v = np.asarray(ball_m, float).copy(), v0.copy()
    pos[0] = p
    for i in range(steps):
        k1v, k1p = acc(v), v
        k2v, k2p = acc(v + 0.5 * h * k1v), v + 0.5 * h * k1v
        k3v, k3p = acc(v + 0.5 * h * k2v), v + 0.5 * h * k2v
        k4v, k4p = acc(v + h * k3v), v + h * k3v
        p = p + h / 6.0 * (k1p + 2 * k2p + 2 * k3p + k4p)
        v = v + h / 6.0 * (k1v + 2 * k2v + 2 * k3v + k4v)
        pos[i + 1] = p
    grid = np.arange(steps + 1) * h

    def position(t_us: np.ndarray) -> np.ndarray:
        t = np.clip((np.asarray(t_us, float) - launch_us) * 1e-6, 0.0, grid[-1])
        return np.stack([np.interp(t, grid, pos[:, j]) for j in range(3)], axis=1)

    return position


def radar_placement(distance_m: float) -> np.ndarray:
    """The radar position (fixture frame) for the study placement at ``distance_m``.

    The unit placement is ``flopshot.synth.study.arrangement.place`` (baseline 0.25 m, cameras
    0.10 m above the mat). The radar antenna is assumed 0.036 m from the centre of the baseline
    toward the target (the radar pins in hardware/enclosure/make_enclosure.py are 30.7 mm to
    40.8 mm left of the centre, seen from the front; camera B, the camera toward the target, is
    on the left), in the plane of the camera centres, 0.06 m above the mat (the pins are 80 mm
    above the ground of the enclosure, the cameras 130 mm; the cameras are 0.10 m above the mat).
    """
    from flopshot.synth.study.arrangement import Arrangement, place

    arr = Arrangement(0.25, "toed", height_m=0.10)
    p = place(arr, distance_m)
    x_c = p.view_centre_x_m
    x_a = x_c - 0.125
    y = -math.sqrt(distance_m**2 - x_a**2 - 0.10**2)
    return np.array([x_c + 0.036, y, 0.06])


@dataclass(frozen=True, slots=True)
class Case:
    """One acceptance case: the radar data of a record and the truth."""

    samples: np.ndarray
    fs: float
    first_us: float
    flashes: tuple[tuple[float, float], ...]
    hint_us: float
    impact_us: float
    club_speed_mps: float
    ball_speed_mps: float
    radius_m: float


#: The ball centre at rest (fixture frame): on a tee, as ``flopshot.synth`` (0.030 m).
BALL_AT_REST_M = np.array([0.0, 0.0, 0.030])


def acceptance_case(
    profile: str,
    distance_m: float,
    seed: int,
    *,
    artefacts: bool = True,
    artefact_hz: float = 0.0,
    club_speed_mps: float | None = None,
    smash: float | None = None,
    ball: bool = True,
    after_fraction: float | None = None,
) -> Case:
    """One seeded case of the acceptance of section 8.10.

    Club: speed 25 to 50 m/s on a circle of radius 1.5 to 1.9 m (swing plane 45 to 62 degrees,
    attack -5 to +5 degrees, path -4 to +4 degrees). Ball: smash factor 1.2 to 1.5 (thus 30 to
    75 m/s), VLA 8 to 25 degrees, HLA -6 to +6 degrees, launch 400 to 500 us after the impact.
    The club speed after the impact is the speed minus the ball momentum over a head of 0.19 to
    0.21 kg. The flashes are the flash pattern of the synth profile (``study`` or ``study-7``)
    with the first image after the impact 100 us to (period - 100) us after it, as the synthetic
    sets. The hint is the impact +/- 300 us. The radar window is 150 ms at 48 kHz.

    Overrides (the random draws stay the same): ``club_speed_mps``, ``smash`` (the ball speed is
    smash x club speed), ``ball`` False (a practice swing: no ball), ``after_fraction`` (the club
    speed after the impact is this x the club speed).
    """
    from flopshot.synth.sets.profiles import PROFILES, pattern

    rng = np.random.default_rng([seed, int(round(distance_m * 1000)), len(profile)])
    prof = PROFILES[profile]
    impact = 1_000_000.0
    v = float(rng.uniform(25.0, 50.0))
    smash_drawn = float(rng.uniform(1.2, 1.5))
    v = v if club_speed_mps is None else float(club_speed_mps)
    bs = v * (smash_drawn if smash is None else float(smash))
    head_kg = float(rng.uniform(0.19, 0.21))
    v_after = v - bs * BALL_MASS_KG / head_kg if ball else v
    if after_fraction is not None:
        v_after = float(after_fraction) * v
    radius = float(rng.uniform(1.5, 1.9))
    club = club_arc(
        impact_us=impact,
        ball_m=BALL_AT_REST_M,
        speed_mps=v,
        speed_after_mps=v_after,
        radius_m=radius,
        plane_deg=float(rng.uniform(45.0, 62.0)),
        attack_deg=float(rng.uniform(-5.0, 5.0)),
        path_deg=float(rng.uniform(-4.0, 4.0)),
    )
    launch = impact + float(rng.uniform(400.0, 500.0))
    ball_path = ball_line(
        launch_us=launch,
        ball_m=BALL_AT_REST_M,
        speed_mps=bs,
        vla_deg=float(rng.uniform(8.0, 25.0)),
        hla_deg=float(rng.uniform(-6.0, 6.0)),
    )
    first_after = float(rng.uniform(100.0, prof.period_us - 100.0))
    pat = pattern(prof, impact, first_after)
    starts = [float(f.start_us) for f in pat.flashes()]
    flashes = tuple((t, float(pat.width_us)) for t in starts)
    fs = 48000.0
    first_us = impact - 60_000.0
    samples = radar_signal(
        fs=fs,
        first_us=first_us,
        n=7200,
        paths=[
            Path(impact - 45_000.0, impact + 30_000.0, club, 60_000.0),
            *([Path(launch, launch + 75_000.0, ball_path, 90_000.0)] if ball else []),
        ],
        radar_pos=radar_placement(distance_m),
        flash_starts_us=starts if artefacts else (),
        artefact_hz=artefact_hz,
        seed=int(rng.integers(0, 2**31)),
    )
    hint = impact + float(rng.uniform(-300.0, 300.0))
    return Case(samples, fs, first_us, flashes, hint, impact, v, bs if ball else 0.0, radius)
