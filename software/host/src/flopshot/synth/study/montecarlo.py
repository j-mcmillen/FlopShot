"""Monte Carlo simulation of the ball speed and the launch angles with the real projection.

For one placement (arrangement and distance), one flash plan, one shot class and one centre
error, each trial:

1. draws a shot of the class (launch angles) and the phase of the flashes (the time of the
   first moving image after the launch, uniform in one interval),
2. calculates the true ball centres at the image times of the flashes after the launch
   (``ShotSpec`` flight with gravity, vision-design.md section 8.4) and their images in the two
   cameras (the pinhole of the nominal lens; the image of the centre of the sphere),
3. keeps a flash only if the full ball is in the two images (the common view), and removes
   the first moving image if the club head covers it (``covered``),
4. adds a Gaussian error ``sigma_c`` to ``x`` and ``y`` of each centre (vision-design.md
   section 9.1, assumption A1: independent for each image and each camera),
5. triangulates, fits with the covariance of each position and calculates the shot values
   (``stereo``),
6. compares them with the truth.

It also gives the linear (first-order) uncertainty of each trial from the same geometry: the
"exact model" of vision-design.md section 9.1. The calibration terms of section 8.5 (the aim
and the level of the session calibration, ``aim_sigma_deg`` and ``level_sigma_deg``) are added
as random offsets for the "with calibration" values.

All random values come from ``numpy.random.default_rng`` with a seed from the configuration
(the same configuration gives the same numbers).
"""

from __future__ import annotations

import math
import zlib
from dataclasses import dataclass

import numpy as np

from flopshot.synth.constants import (
    BALL_RADIUS_M,
    FLASH_WIDTH_DEFAULT_US,
    GRAVITY_MPS2,
    IMAGE_HEIGHT_PX,
    IMAGE_WIDTH_PX,
)
from flopshot.synth.flight import launch_velocity_target
from flopshot.synth.study import stereo
from flopshot.synth.study.arrangement import BALL_HEIGHT_M, Placement


@dataclass(frozen=True, slots=True)
class FlashPlan:
    """Flashes of one camera trigger: ``before`` flashes before the launch and ``after``
    flashes after it, at equal intervals ``period_us`` (controller-link.md section 7.7)."""

    before: int
    after: int
    period_us: int
    width_us: int = FLASH_WIDTH_DEFAULT_US

    @property
    def total(self) -> int:
        return self.before + self.after

    @property
    def dt_s(self) -> float:
        return self.period_us * 1e-6

    @property
    def spin_limit_rpm(self) -> float:
        """30 / dt (vision-design.md section 8.7.1)."""
        return 30.0 / self.dt_s

    @property
    def label(self) -> str:
        return f"{self.before}+{self.after}@{self.period_us}"


@dataclass(frozen=True, slots=True)
class ShotClass:
    """A class of full swings for the Monte Carlo (first values; assumption A5 of the vision
    design gives 60 m/s and 35 m/s)."""

    name: str
    speed_mps: float
    vla_deg: tuple[float, float]
    hla_deg: tuple[float, float]
    club_speed_mps: float


DRIVER = ShotClass("driver", 60.0, (9.0, 15.0), (-4.0, 4.0), 43.0)
SHORT_IRON = ShotClass("short_iron", 35.0, (16.0, 24.0), (-4.0, 4.0), 29.0)
SHOT_CLASSES = (DRIVER, SHORT_IRON)


@dataclass(frozen=True, slots=True)
class MCResult:
    """The statistics of one configuration. Errors: estimate minus truth. Speed in percent
    of the true speed, angles in degrees. ``p95``: the 95th percentile of the absolute error.
    ``*_cal``: with the random offsets of the aim and the level (vision-design.md 8.5)."""

    trials: int
    valid: int
    mean_used: float
    frac_lost: float
    speed_mean_pct: float
    speed_std_pct: float
    speed_p95_pct: float
    vla_mean_deg: float
    vla_std_deg: float
    vla_p95_deg: float
    hla_mean_deg: float
    hla_std_deg: float
    hla_p95_deg: float
    vla_cal_p95_deg: float
    hla_cal_p95_deg: float
    speed_lin_pct: float
    vla_lin_deg: float
    hla_lin_deg: float
    speed_norm_std: float
    hla_norm_std: float


def config_seed(*parts: object) -> int:
    """A stable seed from the text of a configuration (CRC-32, the same on each platform)."""
    return zlib.crc32("|".join(str(p) for p in parts).encode("utf-8"))


def _p95(x: np.ndarray) -> float:
    return float(np.percentile(np.abs(x), 95.0)) if x.size else math.nan


def simulate(
    placement: Placement,
    plan: FlashPlan,
    shot_class: ShotClass,
    sigma_c_px: float,
    *,
    covered: bool = False,
    trials: int = 2000,
    seed: int | None = None,
    aim_sigma_deg: float = 0.1,
    level_sigma_deg: float = 0.1,
    fixed: bool = False,
    hla_fixed_deg: float = 0.0,
    vla_fixed_deg: float = 12.0,
) -> MCResult:
    """The Monte Carlo of one configuration (see the module text).

    ``fixed=True``: every trial has the launch angles ``vla_fixed_deg`` and
    ``hla_fixed_deg`` (for the comparison with the printed numbers of section 9)."""
    rig, geom = placement.rig, placement.geometry
    if seed is None:
        seed = config_seed(
            placement.arrangement.label,
            f"{placement.distance_m:.3f}",
            plan.label,
            shot_class.name,
            f"{sigma_c_px:.4f}",
            covered,
            fixed,
        )
    rng = np.random.default_rng(seed)
    t_n = int(trials)
    if fixed:
        vla = np.full(t_n, vla_fixed_deg)
        hla = np.full(t_n, hla_fixed_deg)
    else:
        vla = rng.uniform(*shot_class.vla_deg, size=t_n)
        hla = rng.uniform(*shot_class.hla_deg, size=t_n)
    phase = rng.uniform(0.0, 1.0, size=t_n) * plan.dt_s
    k = np.arange(plan.after)
    times = phase[:, None] + k[None, :] * plan.dt_s  # (T, K) seconds after the launch
    v_t = np.stack(
        [launch_velocity_target(shot_class.speed_mps, a, h) for a, h in zip(vla, hla, strict=True)]
    )
    v_u = geom.dir_to_unit(v_t)
    g_u = geom.dir_to_unit(np.array([0.0, 0.0, -GRAVITY_MPS2]))
    p0_u = geom.fixture_to_unit(np.array([0.0, 0.0, BALL_HEIGHT_M]))
    pos = p0_u + v_u[:, None, :] * times[..., None] + 0.5 * g_u * (times * times)[..., None]
    flat = pos.reshape(-1, 3)
    images = {}
    visible = np.ones(flat.shape[0], dtype=bool)
    for cam in ("a", "b"):
        pc = rig.to_cam(cam, flat)
        uv = rig.model(cam).project_cam(pc)
        r_px = rig.model(cam).fx_px * BALL_RADIUS_M / pc[:, 2]
        visible &= (
            (pc[:, 2] > 0.05)
            & (uv[:, 0] >= r_px - 0.5)
            & (uv[:, 0] <= IMAGE_WIDTH_PX - 0.5 - r_px)
            & (uv[:, 1] >= r_px - 0.5)
            & (uv[:, 1] <= IMAGE_HEIGHT_PX - 0.5 - r_px)
        )
        images[cam] = uv
    used = visible.reshape(t_n, plan.after)
    if covered:
        used[:, 0] = False
    planned = plan.after - (1 if covered else 0)
    noise = rng.standard_normal((2, flat.shape[0], 2))
    xa = images["a"] + sigma_c_px * noise[0]
    xb = images["b"] + sigma_c_px * noise[1]
    p_est = stereo.triangulate(rig, xa, xb)
    covs = stereo.position_cov(rig, p_est, sigma_c_px)
    _, v_est, cov_v = stereo.fit_velocity(
        times, p_est.reshape(t_n, plan.after, 3), covs.reshape(t_n, plan.after, 3, 3), used, g_u
    )
    r = geom.R_unit_fixture
    v_est_t = v_est @ r
    cov_t = np.einsum("ji,tjk,kl->til", r, cov_v, r)
    s_e, a_e, h_e = stereo.shot_values(v_est_t)
    s_0, a_0, h_0 = stereo.shot_values(v_t)
    ok = np.isfinite(s_e)
    d_speed = 100.0 * (s_e - s_0)[ok] / s_0[ok]
    d_vla = (a_e - a_0)[ok]
    d_hla = (h_e - h_0)[ok]
    aim = rng.normal(0.0, aim_sigma_deg, size=t_n)[ok]
    n_used = used.sum(axis=1)
    if int(ok.sum()) < 2:
        nan = math.nan
        return MCResult(t_n, int(ok.sum()), nan, float(np.mean(n_used < planned)), *([nan] * 16))
    lev = rng.normal(0.0, level_sigma_deg, size=t_n)[ok]
    tan_v = np.tan(np.radians(a_0[ok]))
    sig_s, sig_v, sig_h = stereo.shot_value_sigmas(v_est_t[ok], cov_t[ok])
    return MCResult(
        trials=t_n,
        valid=int(ok.sum()),
        mean_used=float(n_used[ok].mean()) if ok.any() else math.nan,
        frac_lost=float(np.mean(n_used < planned)),
        speed_mean_pct=float(d_speed.mean()) if ok.any() else math.nan,
        speed_std_pct=float(d_speed.std(ddof=1)) if ok.sum() > 1 else math.nan,
        speed_p95_pct=_p95(d_speed),
        vla_mean_deg=float(d_vla.mean()) if ok.any() else math.nan,
        vla_std_deg=float(d_vla.std(ddof=1)) if ok.sum() > 1 else math.nan,
        vla_p95_deg=_p95(d_vla),
        hla_mean_deg=float(d_hla.mean()) if ok.any() else math.nan,
        hla_std_deg=float(d_hla.std(ddof=1)) if ok.sum() > 1 else math.nan,
        hla_p95_deg=_p95(d_hla),
        vla_cal_p95_deg=_p95(d_vla + lev),
        hla_cal_p95_deg=_p95(d_hla + aim + lev * tan_v),
        speed_lin_pct=float(np.sqrt(np.mean((100.0 * sig_s / s_0[ok]) ** 2))),
        vla_lin_deg=float(np.sqrt(np.mean(sig_v**2))),
        hla_lin_deg=float(np.sqrt(np.mean(sig_h**2))),
        speed_norm_std=float(np.std(d_speed / (100.0 * sig_s / s_0[ok]), ddof=1)),
        hla_norm_std=float(np.std(d_hla / sig_h, ddof=1)),
    )


def linear_sigmas(
    placement: Placement,
    times_s: np.ndarray,
    v_target_mps: np.ndarray,
    sigma_c_px: float,
    p0_fixture_m: np.ndarray | None = None,
    *,
    weighted: bool = True,
) -> tuple[float, float, float]:
    """The exact linear (first-order) model of one shot without noise: the standard
    uncertainty of the speed (percent), the VLA and the HLA (degrees, fit part only) for the
    images at ``times_s`` (seconds after the launch) in the two cameras of ``placement``.
    vision-design.md section 9.1 calls this "an exact model ... linear propagation of the pixel
    errors through the triangulation and the fit".

    ``weighted=True``: the fit with the covariance of each position (section 8.4 step 2).
    ``weighted=False``: a straight-line fit of each coordinate without weights (no gravity);
    this form gives the printed "exact model" values of section 9.3 and 9.8."""
    geom, rig = placement.geometry, placement.rig
    p0 = geom.fixture_to_unit(
        np.array([0.0, 0.0, BALL_HEIGHT_M]) if p0_fixture_m is None else p0_fixture_m
    )
    t = np.asarray(times_s, dtype=np.float64)
    v_u = geom.dir_to_unit(np.asarray(v_target_mps, dtype=np.float64))
    g_u = geom.dir_to_unit(np.array([0.0, 0.0, -GRAVITY_MPS2]))
    pos = p0 + v_u * t[:, None] + 0.5 * g_u * (t * t)[:, None]
    covs = stereo.position_cov(rig, pos, sigma_c_px)
    if weighted:
        _, _, cov_v = stereo.fit_velocity(
            t[None], pos[None], covs[None], np.ones((1, t.size), dtype=bool), g_u
        )
    else:
        tc = t - t.mean()
        w = tc / float(np.sum(tc * tc))
        cov_v = np.einsum("k,kij,k->ij", w, covs, w)[None]
    r = geom.R_unit_fixture
    cov_t = np.einsum("ji,tjk,kl->til", r, cov_v, r)
    vt = np.asarray(v_target_mps, dtype=np.float64)[None]
    s, a, h = stereo.shot_value_sigmas(vt, cov_t)
    speed = float(np.linalg.norm(vt))
    return 100.0 * float(s[0]) / speed, float(a[0]), float(h[0])
