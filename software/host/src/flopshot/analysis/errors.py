"""The error model of vision-design.md section 9, as pure functions.

vision-design.md section 12.1 gives this module: "the formulas of section 9, for the tests and
the camera geometry study". The camera geometry study (task V2-T6, issue #74,
``flopshot.synth.study``) uses it. The functions are first order, as section 9 tells. They do
not replace the exact propagation and the Monte Carlo simulation of the study.

Symbols (vision-design.md section 9.1):

- ``f``: focal length in pixels (``FOCAL_NOMINAL_PX``).
- ``R``: radius of the ball in metres (``BALL_RADIUS_M``).
- ``D``: distance from camera A to the ball in metres.
- ``sigma_c``: random error of one ball centre in pixels (one standard deviation).
- ``sigma_r``: random error of one radius in pixels.
- ``dt``: time between the flashes in seconds.
- ``N``: number of moving ball images in the fit.
- ``v``: ball speed in m/s. ``vla``: vertical launch angle.
- ``b``: baseline in metres. ``gamma``: angle between the two lines of sight at the ball.

Units: metres, seconds, pixels, radians, unless the name ends in ``_deg`` or ``_pct``. The
functions accept floats or NumPy arrays (element by element).
"""

from __future__ import annotations

import math

import numpy as np

#: vision-design.md section 6.2 (4 mm lens, 3 micrometre pixels). ``flopshot.synth.constants``
#: has the same value; the analysis owns it when Vision 4 makes the package.
FOCAL_NOMINAL_PX = 1333.3
#: vision-design.md section 6.2 (diameter 42.67 mm).
BALL_RADIUS_M = 0.021335
#: The measured limit of the horizontal launch angle and the first value of the aim
#: uncertainty: vision-design.md sections 9.4 ("error budget") and 10.2.
HLA_MEASURED_LIMIT_DEG = 0.25
AIM_SIGMA_FIRST_DEG = 0.1


def _sqrt(x):
    return np.sqrt(x) if isinstance(x, np.ndarray) else math.sqrt(x)


def _atan(x):
    return np.arctan(x) if isinstance(x, np.ndarray) else math.atan(x)


def _sin(x):
    return np.sin(x) if isinstance(x, np.ndarray) else math.sin(x)


def _cos(x):
    return np.cos(x) if isinstance(x, np.ndarray) else math.cos(x)


# ----------------------------------------------------------------- section 6.2 and 9.2


def pixel_size_m(distance_m, focal_px=FOCAL_NOMINAL_PX):
    """One pixel at the distance ``D``: ``D / f`` (section 9.2)."""
    return distance_m / focal_px


def sigma_lateral_m(distance_m, sigma_c_px, focal_px=FOCAL_NOMINAL_PX):
    """``sigma_l = D * sigma_c / f``: error of a position in the image plane (section 9.2)."""
    return distance_m * sigma_c_px / focal_px


def ball_radius_px(distance_m, focal_px=FOCAL_NOMINAL_PX, radius_m=BALL_RADIUS_M):
    """``f * R / D`` (section 6.2, pinhole radius of the ball image)."""
    return focal_px * radius_m / distance_m


def view_m(distance_m, size_px, focal_px=FOCAL_NOMINAL_PX):
    """The size of the view of one camera at the distance ``D``: ``size * D / f`` (6.2)."""
    return size_px * distance_m / focal_px


def motion_during_flash_px(speed_mps, width_us, distance_m, focal_px=FOCAL_NOMINAL_PX):
    """The movement of the ball during one flash, in pixels (section 5, section 9.6)."""
    return speed_mps * width_us * 1e-6 * focal_px / distance_m


# ----------------------------------------------------------------- section 9.3


def s_n(n):
    """``S_N = N (N^2 - 1) / 12`` for ``N`` points at equal intervals (section 9.3)."""
    return n * (n * n - 1) / 12.0


def s_times(times_s) -> float:
    """``sum (t - mean t)^2`` in s^2: the ``dt^2 * S_N`` of any set of times (unequal
    intervals, section 6.3)."""
    t = np.asarray(times_s, dtype=np.float64)
    return float(np.sum((t - t.mean()) ** 2))


def sigma_slope(sigma_m, dt_s, n):
    """``sigma_v = sigma_l / (dt * sqrt(S_N))``: error of the slope of a straight-line fit
    through ``N`` points at equal intervals ``dt`` (section 9.3)."""
    return sigma_m / (dt_s * _sqrt(s_n(n)))


def sigma_slope_times(sigma_m, times_s) -> float:
    """The slope error for any set of times: ``sigma / sqrt(sum (t - mean t)^2)``."""
    return sigma_m / math.sqrt(s_times(times_s))


def sigma_vla_rad(sigma_v_mps, speed_mps):
    """``sigma_vla = sigma_v / v`` (section 9.3). It does not depend on ``b``."""
    return sigma_v_mps / speed_mps


def sigma_speed_with_depth(sigma_v_mps, sigma_vz_mps, theta_e_rad):
    """``sqrt(sigma_v^2 + (sin(theta_e) * sigma_vZ)^2)`` (section 9.3)."""
    return _sqrt(sigma_v_mps**2 + (_sin(theta_e_rad) * sigma_vz_mps) ** 2)


# ----------------------------------------------------------------- section 9.4


def gamma_rad(baseline_m, distance_m):
    """``gamma = 2 * atan(b / (2 D))``: the angle between the two lines of sight (9.1)."""
    return 2.0 * _atan(baseline_m / (2.0 * distance_m))


def sigma_depth_m(sigma_l_m, gamma):
    """``sigma_Z = sigma_l / (sqrt(2) * sin(gamma / 2))`` (section 9.4)."""
    return sigma_l_m / (math.sqrt(2.0) * _sin(gamma / 2.0))


def sigma_depth_parallel_m(distance_m, sigma_c_px, baseline_m, focal_px=FOCAL_NOMINAL_PX):
    """``sigma_Z = sqrt(2) * D^2 * sigma_c / (f * b)`` (section 9.4, parallel cameras)."""
    return math.sqrt(2.0) * distance_m**2 * sigma_c_px / (focal_px * baseline_m)


def sigma_hla_rad(sigma_vz_mps, speed_mps, vla_rad=0.0):
    """``sigma_hla = sigma_vZ / (v * cos(vla))`` (section 9.4)."""
    return sigma_vz_mps / (speed_mps * _cos(vla_rad))


def sigma_hla_fit_deg(
    distance_m,
    baseline_m,
    sigma_c_px,
    dt_s,
    n,
    speed_mps,
    vla_deg=0.0,
    focal_px=FOCAL_NOMINAL_PX,
    exact_gamma=False,
):
    """The fit part of the HLA error, in degrees (section 9.4).

    ``exact_gamma=False``: the parallel-camera formula ``sqrt(2) D^2 sigma_c / (f b dt
    sqrt(S_N) v cos(vla))``; for ``N`` = 3 this is ``D^2 sigma_c / (f b dt v cos(vla))``.
    ``exact_gamma=True``: ``sigma_Z = sigma_l / (sqrt(2) sin(gamma / 2))`` with
    ``gamma = 2 atan(b / (2 D))``. The printed tables of sections 9.4 and 9.9 agree with this
    form (it is up to 4 % larger for ``b / D`` = 0.6)."""
    if exact_gamma:
        sz = sigma_depth_m(
            sigma_lateral_m(distance_m, sigma_c_px, focal_px), gamma_rad(baseline_m, distance_m)
        )
    else:
        sz = sigma_depth_parallel_m(distance_m, sigma_c_px, baseline_m, focal_px)
    svz = sigma_slope(sz, dt_s, n)
    vla = vla_deg * math.pi / 180.0
    return sigma_hla_rad(svz, speed_mps, vla) * 180.0 / math.pi


def hla_fit_budget_deg(
    measured_limit_deg=HLA_MEASURED_LIMIT_DEG, aim_sigma_deg=AIM_SIGMA_FIRST_DEG
) -> float:
    """``sigma_b = sqrt(0.25^2 - 0.1^2)`` (section 9.4, "error budget")."""
    return math.sqrt(measured_limit_deg**2 - aim_sigma_deg**2)


def d_max_m(
    budget_deg,
    baseline_m,
    sigma_c_px,
    dt_s,
    speed_mps,
    vla_deg=0.0,
    n=3,
    focal_px=FOCAL_NOMINAL_PX,
):
    """The largest distance at which the HLA fit error is in the budget (section 9.4):
    ``D_max = sqrt(sigma_b f b dt sqrt(S_N) v cos(vla) / (sqrt(2) sigma_c))``. For ``N`` = 3
    this is the printed rule ``sqrt(sigma_b f b dt v cos(vla) / sigma_c)``."""
    sb = budget_deg * math.pi / 180.0
    c = _cos(vla_deg * math.pi / 180.0)
    return _sqrt(
        sb
        * focal_px
        * baseline_m
        * dt_s
        * _sqrt(s_n(n))
        * speed_mps
        * c
        / (math.sqrt(2.0) * sigma_c_px)
    )


def centre_error_max_px(
    budget_deg,
    distance_m,
    baseline_m,
    dt_s,
    speed_mps,
    vla_deg=0.0,
    n=3,
    focal_px=FOCAL_NOMINAL_PX,
):
    """The largest centre error that keeps the HLA fit error in the budget at ``D`` (the
    inverse of ``d_max_m``, section 9.4: "0.98 * b px at 0.7 m and 60 m/s")."""
    sb = budget_deg * math.pi / 180.0
    c = _cos(vla_deg * math.pi / 180.0)
    return (
        sb
        * focal_px
        * baseline_m
        * dt_s
        * _sqrt(s_n(n))
        * speed_mps
        * c
        / (math.sqrt(2.0) * distance_m**2)
    )


# ----------------------------------------------------------------- section 9.5


def sigma_depth_radius_m(distance_m, sigma_r_px, focal_px=FOCAL_NOMINAL_PX, radius_m=BALL_RADIUS_M):
    """One camera: ``sigma_Z = D^2 * sigma_r / (f * R)`` (section 9.5)."""
    return distance_m**2 * sigma_r_px / (focal_px * radius_m)


def speed_scale_error_radius(
    distance_m, sigma_r_px, n=3, focal_px=FOCAL_NOMINAL_PX, radius_m=BALL_RADIUS_M
):
    """One camera: the scale error of the speed, ``sigma_r / (r * sqrt(N))`` (section 9.5)."""
    return sigma_r_px / (ball_radius_px(distance_m, focal_px, radius_m) * _sqrt(n))


# ----------------------------------------------------------------- sections 8.5 and 9.6


def vla_sigma_total_deg(fit_deg, level_sigma_deg):
    """``sqrt(fit^2 + level^2)`` (section 8.5)."""
    return _sqrt(fit_deg**2 + level_sigma_deg**2)


def hla_sigma_total_deg(fit_deg, aim_sigma_deg, level_sigma_deg, vla_deg):
    """``sqrt(fit^2 + aim^2 + (level * tan(vla))^2)`` (section 8.5)."""
    t = (
        np.tan(np.radians(vla_deg))
        if isinstance(vla_deg, np.ndarray)
        else math.tan(math.radians(vla_deg))
    )
    return _sqrt(fit_deg**2 + aim_sigma_deg**2 + (level_sigma_deg * t) ** 2)


def sphere_offset_px(
    offset_px, depth_m, focal_px=FOCAL_NOMINAL_PX, radius_m=BALL_RADIUS_M
) -> float:
    """The distance from the centre of the image of a sphere (ellipse) to the image of the
    centre of the sphere, in pixels (section 9.6, calibration-fixture-spec.md section 14.2
    step 4): ``f (tan(theta + alpha) + tan(theta - alpha)) / 2 - f tan(theta)``.

    ``offset_px`` is the distance of the image of the centre from the principal point, and
    ``depth_m`` the depth of the centre along the optical axis.
    """
    theta = math.atan(offset_px / focal_px)
    rng = depth_m / math.cos(theta)
    alpha = math.asin(radius_m / rng)
    return focal_px * ((math.tan(theta + alpha) + math.tan(theta - alpha)) / 2.0 - math.tan(theta))


# ----------------------------------------------------------------- section 8.7.1


def spin_limit_rpm(dt_s):
    """The largest spin that two flashes give without aliasing: ``30 / dt`` RPM (8.7.1)."""
    return 30.0 / dt_s


def sigma_spin_rate_rpm(sigma_orientation_deg, dt_s, n=2):
    """``sqrt(2) * sigma_o / (360 * dt) * 60`` RPM for 2 images (section 8.7.1). For ``N``
    images this uses the slope error of a straight-line fit of the angle in time:
    ``sigma_o / (dt * sqrt(S_N))``. ``sqrt(S_2)`` = 1 / sqrt(2) gives the printed formula, and
    ``sqrt(S_3)`` = sqrt(2) gives one half of it ("approximately 157 RPM", section 8.7.1)."""
    return sigma_orientation_deg / (360.0 * dt_s * _sqrt(s_n(n))) * 60.0
