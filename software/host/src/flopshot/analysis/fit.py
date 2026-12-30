"""Step 4 of the analysis: the fit of the path of the ball (vision-design.md section 8.4).

Task V4-T4 (issue #86). Input: the ``BallPositions`` of step 3 and the level (column 3 of
``R_unit_fixture`` of the session calibration, or ``None``). Output: ``BallFit``.

- **Model** (step 1): ``p(t) = p_c + v (t - t_c) + g (t - t_c)^2 / 2`` with
  ``g = -GRAVITY_MPS2 x level``. Without a level, ``g`` is 0 (the direction of gravity is not
  known) and ``BallFit.gravity`` is false. Air drag is not in the model (step 7, assumption
  A10): approximately 0.1 % of the speed in 3 ms at 60 m/s. Its bias goes into the
  uncertainty of the speed (``drag_k_per_m``), not into the value.
- **Weights** (step 2): generalised least squares with the full covariance of each position.
  The depth of a stereo position is much less accurate than its other two components; the
  covariance gives each component its weight. The unknowns are ``p_c`` and ``v`` at the mean
  time ``t_c`` of the positions (a well-conditioned fit); the step then moves them to ``t0_us``.
- **Outlier** (step 4): with ``fit_outlier_min_positions`` (4) positions or more and
  ``chi2_per_dof`` above ``fit_chi2_per_dof_max`` (9), the fit removes the position with the
  largest normalised residual and fits again, one time only.
- **Launch time** (step 5): the time when the fitted path is nearest to the centre of the ball
  at rest: ``(p(t) - p_rest) . v(t) = 0`` (Newton iterations from the straight line). The step
  then gives the position and the velocity at ``launch_us``. Their covariance includes the
  covariance of the ball at rest. Without a ball at rest, ``t0_us`` is the time of the first
  position (step 6).
- **Uncertainty**: the covariance of the velocity, ``sigma`` of the speed along the velocity,
  and ``sigma`` of the launch time, all by linear propagation. Two terms along the velocity
  add to the covariance of the velocity (they change the speed, not the angles): the scale
  uncertainty of the calibration (``scale_sigma_ratio``; ``None`` if the calibration does not
  give it) and the bias of the air drag.
- **Cases that fail**: fewer than 2 usable positions or a singular fit (``"none"``); a speed
  outside 3 m/s to 90 m/s, a horizontal angle of more than 60 degrees from the target line, or
  ``chi2_per_dof`` that stays above 9 (``"rejected"``). A position with a value that is not a
  finite number or a covariance that is not positive definite is not used (``removed``).

``FitChecks`` gives the evidence that does not come from the residual (section 8.4, "What the
checks can find"). A wrong flash number changes the time scale of the path, not the path in
space. Thus the distance of the ball at rest from the path (``rest_miss_m``) and the radius
checks of the positions do not find it. The evidence of the time and the speed is: the window
of the launch time from the flash timing (the ball at rest was seen at ``flashes_at_rest``
flashes, or at a count in ``Association.flashes_at_rest_range``), the launch time of the
microphone and the radar ball speed. The first quality step gives a value that one of them
contradicts the best status ``estimated``.

**The other flash spacings of 2 positions** (issue #415). With exactly 2 positions there is no
residual, and the time between them comes only from their flash numbers. The step fits the same
two positions with the times of each other pair of flashes of the frame and counts the pairs
that are physically possible and give another ball speed (``FitChecks.spacing_alternatives``,
``_examine_spacings``). The flash spacing is ambiguous (``FitChecks.spacing_ambiguous``) if there
is such a pair, or if the radar contradicts the ball speed of the selected fit: the radar can
exclude each other pair too, and then no flash spacing agrees with it.

With the flash list of each frame (a stream window, issue #562) a pair must also agree with the
lists (``_FlashLists``): each image has a flash of its own frame, the images of a camera have
increasing flash numbers, and the ball did not move before the first flash of a frame that shows
the ball at rest.

A pure function: arguments in, ``BallFit`` out. No exception for any position values.
"""

from __future__ import annotations

import math
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

import numpy as np

from flopshot.analysis.frames import SAME_PLACE_RADII
from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import (
    BALL_RADIUS_M,
    CAMERAS,
    GRAVITY_MPS2,
    Association,
    BallFit,
    BallPosition,
    BallPositions,
    Camera,
    FitChecks,
    FitReason,
    FitResidual,
    Flash,
    RadarValues,
)

#: The nominal ``R_unit_fixture`` of camera A (vision-frames.md section 12): camera A level and
#: perpendicular to the target line. ``nominal_r_unit_fixture`` uses it without a pose of
#: camera B.
NOMINAL_R_UNIT_FIXTURE = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]])

#: The smallest cosine between the baseline and the X axis of camera A for the designed
#: mounting (the baseline goes to the right in the image of camera A, toward the target).
_BASELINE_COS_MIN = math.sqrt(0.5)


def nominal_r_unit_fixture(
    R_unit_cam_b: np.ndarray | None = None, t_unit_cam_b: np.ndarray | None = None
) -> np.ndarray:
    """The nominal ``R_unit_fixture`` without a session calibration (section 8.5, review of task
    V4-T4): the designed mounting of the unit (assumption A3 of section 15; camera geometry
    study, assumption S2). The baseline is horizontal and along the target line (camera B
    toward the target); the unit is perpendicular to the target line and level: the mean of
    the two optical axes is horizontal and perpendicular to the target line.

    - Fixture +X: the direction of the baseline ``t_unit_cam_b``.
    - Fixture +Y: the mean of the optical axes of the two cameras, without its part along the
      baseline (from the unit toward the player).
    - Fixture +Z: ``X x Y`` (up).

    For parallel cameras this is the orientation of vision-frames.md section 12 (camera A
    perpendicular to the target line). For toed cameras camera A is turned toward the target by
    half the angle between the two axes. Without a valid pose of camera B (values that are not
    finite, a baseline shorter than 1 mm, or a baseline that does not go to the right in the
    image of camera A) the result is ``NOMINAL_R_UNIT_FIXTURE``.
    """
    try:
        r = np.asarray(R_unit_cam_b, dtype=np.float64).reshape(3, 3)
        t = np.asarray(t_unit_cam_b, dtype=np.float64).reshape(3)
    except (TypeError, ValueError):
        return NOMINAL_R_UNIT_FIXTURE
    if not (np.all(np.isfinite(r)) and np.all(np.isfinite(t))):
        return NOMINAL_R_UNIT_FIXTURE
    base = float(np.linalg.norm(t))
    if not base >= 1e-3:
        return NOMINAL_R_UNIT_FIXTURE
    x = t / base
    if x[0] < _BASELINE_COS_MIN:
        return NOMINAL_R_UNIT_FIXTURE
    axis_b = r[:, 2]
    norm_b = float(np.linalg.norm(axis_b))
    if not norm_b > 0.0:
        return NOMINAL_R_UNIT_FIXTURE
    mean = np.array([0.0, 0.0, 1.0]) + axis_b / norm_b
    y = mean - float(mean @ x) * x
    norm_y = float(np.linalg.norm(y))
    if not norm_y > 1e-6 or y[2] <= 0.0:
        return NOMINAL_R_UNIT_FIXTURE
    y /= norm_y
    return np.stack([x, y, np.cross(x, y)], axis=1)


#: The largest condition number of a covariance of a position that the fit uses.
_COV_CONDITION_MAX = 1e14
#: The largest condition number of the (scaled) normal matrix of the fit.
_NORMAL_CONDITION_MAX = 1e12


@dataclass(frozen=True, slots=True, eq=False)
class _Solution:
    """A solution of the fit at the time ``t_c`` (s from the first time)."""

    t_c: float
    theta: np.ndarray  # p_c (3), v (3)
    cov: np.ndarray  # 6 x 6
    chi2: np.ndarray  # one value for each position


def _finite(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float | np.floating | np.integer):
        return None
    v = float(value)
    return v if math.isfinite(v) else None


def _usable(p: BallPosition) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """(position, covariance, weight) of a position, or ``None`` if it cannot be used."""
    try:
        pos = np.asarray(p.p_unit_m, dtype=np.float64).reshape(3)
        cov = np.asarray(p.p_unit_cov, dtype=np.float64).reshape(3, 3)
    except (TypeError, ValueError):
        return None
    if _finite(p.t_us) is None or not (np.all(np.isfinite(pos)) and np.all(np.isfinite(cov))):
        return None
    cov = 0.5 * (cov + cov.T)
    eig = np.linalg.eigvalsh(cov)
    if not eig[0] > 0.0 or eig[-1] / eig[0] > _COV_CONDITION_MAX:
        return None
    return pos, cov, np.linalg.inv(cov)


def _solve(
    times_s: np.ndarray, pos: np.ndarray, weights: np.ndarray, g: np.ndarray
) -> _Solution | None:
    """Generalised least squares of ``p(t) = p_c + v tau + g tau^2 / 2``, ``tau = t - t_c``.

    The velocity is scaled by the time span so that the normal matrix is well conditioned.
    """
    t_c = float(np.mean(times_s))
    tau = times_s - t_c
    span = float(np.max(np.abs(tau)))
    if not span > 0.0:
        return None
    n = np.zeros((6, 6))
    b = np.zeros(6)
    eye = np.eye(3)
    for k in range(len(times_s)):
        a = np.hstack([eye, (tau[k] / span) * eye])
        y = pos[k] - 0.5 * g * tau[k] ** 2
        n += a.T @ weights[k] @ a
        b += a.T @ weights[k] @ y
    # The condition number after a diagonal scaling (the units of p and v differ).
    d = np.sqrt(np.diag(n))
    if not np.all(d > 0.0) or not np.all(np.isfinite(n)):
        return None
    ns = n / np.outer(d, d)
    if np.linalg.cond(ns) > _NORMAL_CONDITION_MAX:
        return None
    cov_s = np.linalg.inv(ns) / np.outer(d, d)
    theta_s = cov_s @ b
    scale = np.concatenate([np.ones(3), np.full(3, 1.0 / span)])
    theta = theta_s * scale
    cov = cov_s * np.outer(scale, scale)
    chi2 = np.empty(len(times_s))
    for k in range(len(times_s)):
        r = pos[k] - (theta[:3] + theta[3:] * tau[k] + 0.5 * g * tau[k] ** 2)
        chi2[k] = float(r @ weights[k] @ r)
    return _Solution(t_c, theta, 0.5 * (cov + cov.T), chi2)


def _state(sol: _Solution, t_s: float, g: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Position, velocity (6 values) and their covariance (6 x 6) at ``t_s``."""
    tau = t_s - sol.t_c
    p = sol.theta[:3] + sol.theta[3:] * tau + 0.5 * g * tau * tau
    v = sol.theta[3:] + g * tau
    jac = np.eye(6)
    jac[:3, 3:] = tau * np.eye(3)
    return p, v, jac @ sol.cov @ jac.T


def _launch(
    sol: _Solution,
    g: np.ndarray,
    p_rest: np.ndarray,
    cov_rest: np.ndarray,
    settings: AnalysisSettings,
) -> tuple[float, np.ndarray, np.ndarray, float, float, float] | None:
    """Section 8.4 step 5: the time ``tau`` (from ``t_c``) when the path is nearest to the ball
    at rest. Returns (tau, state at tau (6), covariance of (state, tau) (7 x 7), the distance of
    the ball at rest from the path, its chi-square (2 degrees of freedom), and ``None`` if the
    time is not defined (a velocity of 0, or no convergence)."""
    p_c, v = sol.theta[:3], sol.theta[3:]
    vv = float(v @ v)
    if not vv > 0.0:
        return None
    tau = -float((p_c - p_rest) @ v) / vv
    for _ in range(max(1, settings.launch_iterations)):
        u = v + g * tau
        d = p_c + v * tau + 0.5 * g * tau * tau - p_rest
        f = float(d @ u)
        df = float(u @ u + d @ g)
        if not (df > 0.0 and math.isfinite(f)):
            return None
        step = f / df
        tau -= step
        if abs(step) < settings.launch_tolerance_s:
            break
    else:
        return None
    if not math.isfinite(tau):
        return None
    u = v + g * tau
    d = p_c + v * tau + 0.5 * g * tau * tau - p_rest
    df = float(u @ u + d @ g)
    if not df > 0.0:
        return None
    # d tau / d (p_c, v, p_rest)
    dtau = -np.concatenate([u, tau * u + d, -u]) / df
    eye = np.eye(3)
    jac = np.zeros((7, 9))
    jac[:3, :3] = eye + np.outer(u, dtau[:3])
    jac[:3, 3:6] = tau * eye + np.outer(u, dtau[3:6])
    jac[:3, 6:] = np.outer(u, dtau[6:])
    jac[3:6, :3] = np.outer(g, dtau[:3])
    jac[3:6, 3:6] = eye + np.outer(g, dtau[3:6])
    jac[3:6, 6:] = np.outer(g, dtau[6:])
    jac[6] = dtau
    cov_x = np.zeros((9, 9))
    cov_x[:6, :6] = sol.cov
    cov_x[6:, 6:] = cov_rest
    cov = jac @ cov_x @ jac.T
    state = np.concatenate([p_c + v * tau + 0.5 * g * tau * tau, u])
    # The miss vector (perpendicular to the path by construction) and its chi-square in the
    # plane perpendicular to the path.
    miss = state[:3] - p_rest
    jm = jac[:3].copy()
    jm[:, 6:] -= eye
    cov_m = jm @ cov_x @ jm.T
    w = u / math.sqrt(float(u @ u))
    helper = eye[int(np.argmin(np.abs(w)))]
    e1 = np.cross(w, helper)
    e1 /= np.linalg.norm(e1)
    basis = np.vstack([e1, np.cross(w, e1)])
    m2 = basis @ miss
    c2 = basis @ cov_m @ basis.T
    try:
        chi2 = float(m2 @ np.linalg.solve(c2, m2))
    except np.linalg.LinAlgError:
        chi2 = math.inf
    return tau, state, 0.5 * (cov + cov.T), float(np.linalg.norm(miss)), chi2, df


def _hla_deg(v_unit: np.ndarray, r_unit_fixture: np.ndarray) -> float:
    vt = r_unit_fixture.T @ v_unit
    return math.degrees(math.atan2(-float(vt[1]), float(vt[0])))


def _none(reason: FitReason, removed: tuple[int | None, ...], gravity: bool, positions) -> BallFit:
    return BallFit(
        t0_us=None,
        p_unit_m=None,
        v_unit_mps=None,
        v_unit_cov=None,
        ball_speed_mps=None,
        ball_speed_sigma_mps=None,
        launch_us=None,
        launch_sigma_us=None,
        n_positions=0,
        removed=removed,
        chi2_per_dof=None,
        gravity=gravity,
        status="none",
        reason=reason,
        method=positions.method if positions.moving else "none",
        radius_camera=positions.radius_camera,
    )


def _count_limits(
    rest_count: int | None,
    count_is_lower_limit: bool,
    count_range: tuple[int, int] | None,
) -> tuple[int | None, int | None, bool]:
    """(k_lo, k_hi, no_upper): the smallest and the largest count of the flashes at rest
    (``None``: no count), and True if the largest count gives no limit.

    A valid ``count_range`` (``Association.flashes_at_rest_range``) already holds the case of a
    saturated ball at rest (its ``k_hi`` is then the largest possible count), thus
    ``count_is_lower_limit`` applies only without a range (one count)."""
    k_lo = k_hi = None
    if _count(rest_count) is not None:
        k_lo = k_hi = rest_count
    no_upper = count_is_lower_limit
    if count_range is not None:
        try:
            r_lo, r_hi = (_count(v) for v in count_range)
        except (TypeError, ValueError):
            r_lo = r_hi = None
        if r_lo is not None and r_hi is not None and r_lo <= r_hi:
            k_lo, k_hi, no_upper = r_lo, r_hi, False
    return k_lo, k_hi, no_upper


def _frame_times(flashes: Sequence[Flash], frame: int) -> list[float]:
    """The times of the flashes of a frame (controller us), in the sequence of the time."""
    return sorted(
        float(f.t_us) for f in flashes if f.frame == frame and _finite(f.t_us) is not None
    )


def _count_window(
    times: Sequence[float], limits: tuple[int | None, int | None, bool]
) -> tuple[float | None, float | None]:
    """(lo, hi) of the launch time from the count of the flashes at rest only: from the flash
    ``k_lo`` to the flash ``k_hi + 1`` (``limits``: ``_count_limits``). ``None``: no limit."""
    k_lo, k_hi, no_upper = limits
    lo = hi = None
    if k_lo is not None and k_hi is not None and times:
        if 1 <= k_lo <= len(times):
            lo = times[k_lo - 1]
        if not no_upper and 0 <= k_hi < len(times):
            hi = times[k_hi]
    return lo, hi


#: ``_count_window`` without a count.
_NO_WINDOW: tuple[float | None, float | None] = (None, None)


def _launch_window(
    count_window: tuple[float | None, float | None], t_first: float
) -> tuple[float | None, float]:
    """(lo, hi) of ``FitChecks``: the window of the count, and ``hi`` is at most the time of the
    first position ``t_first``."""
    lo, hi = count_window
    return lo, t_first if hi is None else min(hi, t_first)


def _window_z(launch_us: float, sigma_us: float, lo: float | None, hi: float | None) -> float:
    """``FitChecks.launch_window_z``: the distance outside the window / the uncertainty."""
    outside = max(
        0.0,
        (lo - launch_us) if lo is not None else 0.0,
        (launch_us - hi) if hi is not None else 0.0,
    )
    if outside == 0.0:
        return 0.0
    return outside / sigma_us if sigma_us > 0.0 else math.inf


def _mic_check(
    launch_us: float, sigma_us: float, mic_us: float, settings: AnalysisSettings
) -> tuple[float, float | None]:
    """(``mic_launch_difference_us``, ``mic_launch_z``) of ``FitChecks``."""
    diff = launch_us - (mic_us + settings.contact_half_us)
    combined = math.hypot(sigma_us, settings.impact_sigma_us)
    return diff, diff / combined if combined > 0.0 and math.isfinite(diff) else None


def _radar_check(
    speed: float, speed_sigma: float | None, radar: RadarValues | None, settings: AnalysisSettings
) -> tuple[float | None, float | None, bool | None]:
    """(``radar_ball_difference``, ``radar_ball_z``, ``radar_contradiction``) of ``FitChecks``."""
    radar_speed = _finite(getattr(radar, "ball_speed_mps", None))
    if radar_speed is None or not radar_speed > 0.0:
        return None, None, None
    diff = (speed - radar_speed) / radar_speed
    r_sigma = _finite(getattr(radar, "ball_speed_sigma_mps", None))
    if r_sigma is None or speed_sigma is None or not r_sigma > 0.0:
        return diff, None, None
    rz = (speed - radar_speed) / math.hypot(speed_sigma, r_sigma)
    return (
        diff,
        rz,
        abs(diff) > settings.radar_difference_min and abs(rz) > settings.radar_sigma_factor,
    )


def _count(value: object) -> int | None:
    """``value`` if it is a count (an ``int`` of 0 or more, not a ``bool``), else ``None``."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


@dataclass(frozen=True, slots=True, eq=False)
class _Start:
    """The state at ``t0_us``: the launch time, or the first position without a launch time."""

    t0_us: float
    p: np.ndarray
    v: np.ndarray
    cov: np.ndarray  # 6 x 6
    launch_us: float | None = None
    launch_sigma_us: float | None = None
    miss_m: float | None = None
    miss_chi2: float | None = None


def _rest_ball(positions: BallPositions) -> tuple[np.ndarray, np.ndarray] | None:
    """(position, covariance) of the ball at rest, or ``None`` if it cannot be used."""
    rest = positions.at_rest
    if rest is None or rest.status == "none" or rest.p_unit_m is None or rest.p_unit_cov is None:
        return None
    p_rest = np.asarray(rest.p_unit_m, dtype=np.float64).reshape(3)
    c_rest = np.asarray(rest.p_unit_cov, dtype=np.float64).reshape(3, 3)
    if not (np.all(np.isfinite(p_rest)) and np.all(np.isfinite(c_rest))):
        return None
    return p_rest, 0.5 * (c_rest + c_rest.T)


def _start(
    sol: _Solution,
    g: np.ndarray,
    t_ref_us: float,
    t_first_us: float,
    rest: tuple[np.ndarray, np.ndarray] | None,
    settings: AnalysisSettings,
) -> _Start:
    """Steps 5 and 6: the state at the launch time from the ball at rest, or at the first
    position. ``t_ref_us``: the time 0 of ``sol``."""
    if rest is not None:
        found = _launch(sol, g, rest[0], rest[1], settings)
        if found is not None:
            tau, state, cov7, miss, miss_chi2, _ = found
            launch_us = t_ref_us + (sol.t_c + tau) * 1e6
            launch_sigma = math.sqrt(max(float(cov7[6, 6]), 0.0)) * 1e6
            if math.isfinite(launch_us) and math.isfinite(launch_sigma):
                return _Start(
                    launch_us,
                    state[:3],
                    state[3:],
                    cov7[:6, :6],
                    launch_us,
                    launch_sigma,
                    miss,
                    miss_chi2,
                )
    p, v, cov = _state(sol, (t_first_us - t_ref_us) * 1e-6, g)
    return _Start(t_first_us, p, v, cov)


@dataclass(frozen=True, slots=True, eq=False)
class _Speed:
    """The ball speed at ``t0_us`` and its uncertainty."""

    speed: float
    fit_sigma: float | None  # from the fit only
    drag: float  # the relative bias of the air drag
    cov_v: np.ndarray  # 3 x 3, with the terms along the velocity
    sigma: float | None  # with the terms along the velocity


def _speed(
    start: _Start, t_mean_us: float, scale: float | None, settings: AnalysisSettings
) -> _Speed:
    """The speed and its uncertainty. ``t_mean_us``: the mean time of the positions."""
    v0 = start.v
    speed = float(np.linalg.norm(v0))
    cov_fit = start.cov[3:, 3:]

    def along(cov: np.ndarray) -> float | None:
        if not speed > 0.0:
            return None
        return math.sqrt(max(float(v0 @ cov @ v0) / (speed * speed), 0.0))

    # The terms along the velocity (section 8.4): the scale of the calibration and the bias of
    # the air drag. A term s (relative) adds s^2 v v^T: the speed changes, the angles do not.
    drag_k = _finite(settings.drag_k_per_m)
    lag_us = max(t_mean_us - start.t0_us, 0.0)
    drag = abs(drag_k) * speed * lag_us * 1e-6 if drag_k is not None else 0.0
    extra = (scale or 0.0) ** 2 + drag**2
    cov_v = cov_fit + extra * np.outer(v0, v0)
    return _Speed(speed, along(cov_fit), drag, cov_v, along(cov_v))


@dataclass(frozen=True, slots=True)
class _FlashLists:
    """What the flash lists of the frames of a stream window tell about the flash numbers of 2
    positions (issue #562). It does not use the flash numbers of the selected fit, only the
    sequence of the images and the frame of each image."""

    #: For each camera with lists: for each moving image, in their sequence, the flash numbers of
    #: its frame, and the position (0 or 1) that uses it, or ``None``.
    images: tuple[tuple[tuple[tuple[int, ...], int | None], ...], ...]
    #: The first flash of the last frame that shows the ball at rest, in the two cameras. The first
    #: lit frame of a camera does not count: possibly only the club flashes lit the ball there. In
    #: the counted frame the light of the first flash is not measured: that this flash is at rest is
    #: a conclusion from the sequence of the frames, not a fact. The ball can also have moved less
    #: than ``SAME_PLACE_RADII`` before this flash (``rest_moved_m`` of ``_examine_spacings``).
    #: ``None``: no such frame.
    rest_flash: int | None

    def permit(self, first: int, second: int) -> bool:
        """True if the two positions can have the flash numbers ``first`` and ``second``."""
        for images in self.images:
            last = -1 if self.rest_flash is None else self.rest_flash
            for numbers, position in images:
                want = None if position is None else (first, second)[position]
                # The smallest possible number leaves the most numbers for the next images.
                free = [n for n in numbers if n > last and (want is None or n == want)]
                if not free:
                    return False
                last = min(free)
        return True


def _flash_lists(
    association: Association | None,
    flash_frames: Mapping[Camera, Mapping[int, Collection[int]]] | None,
    pair: Sequence[BallPosition],
) -> _FlashLists | None:
    """The ``_FlashLists`` of the two positions ``pair`` (the earlier one first), or ``None`` if
    no camera of the two positions has flash lists (trigger mode, or a relation of the frames and
    the flashes that the light did not confirm)."""
    if association is None or not flash_frames:
        return None
    if not any(cam in flash_frames for p in pair for cam in p.images):
        return None
    cameras = []
    rest_flash: int | None = None
    for cam in CAMERAS:
        own = flash_frames.get(cam)
        if own is None:
            continue
        images = []
        moving = sorted(association.moving.get(cam, ()), key=lambda i: i.t_us or 0.0)
        for im in moving:
            used = [
                k for k, p in enumerate(pair) if cam in p.images and p.images[cam].obs is im.obs
            ]
            numbers = tuple(sorted(own.get(im.obs.real_frame, ())))
            images.append((numbers, used[0] if used else None))
        cameras.append(tuple(images))
        rest = association.at_rest.get(cam)
        lit = sorted((min(numbers), saved) for saved, numbers in own.items() if numbers)
        if rest is None or not lit or not moving:
            continue
        start = {saved: number for number, saved in lit}
        seen = [start[o.real_frame] for o in (rest.obs, *rest.obs.other_frames)
                if o.real_frame in start]  # fmt: skip
        first_moving = moving[0].flash
        if first_moving is None or any(n >= first_moving for n in seen):
            # The object is there after the launch too: possibly it is not the ball.
            continue
        # The club flashes come before the first ball flash. Thus only the first lit frame can
        # have their light too, and it does not tell that a ball flash lit the ball at rest.
        clean = [n for n in seen if n != lit[0][0]]
        if clean:
            rest_flash = max(clean) if rest_flash is None else max(rest_flash, *clean)
    return _FlashLists(tuple(cameras), rest_flash)


def _examine_spacings(
    data: Sequence[tuple[np.ndarray, np.ndarray, np.ndarray]],
    g: np.ndarray,
    times: Sequence[float],
    *,
    speed: float,
    rest: tuple[np.ndarray, np.ndarray] | None,
    count_window: tuple[float | None, float | None],
    rest_seen_from_us: float | None,
    mic_us: float | None,
    radar: RadarValues | None,
    scale: float | None,
    settings: AnalysisSettings,
    permitted: Collection[tuple[int, int]] | None = None,
    rest_moved_m: float = 0.0,
) -> list[float]:
    """The ball speeds of the other pairs of flashes that ``FitChecks.spacing_alternatives``
    counts (issue #415; its comment gives the rules), one value for each pair.

    - ``data``: the two positions (position, covariance, weight), the earlier one first.
    - ``times``: the times of the flashes of the frame, in the sequence of the time.
    - ``speed``: the ball speed of the selected fit. A pair with a speed inside
      ``spacing_speed_tolerance`` does not count: thus also the selected pair does not.
    - ``rest``: the ball at rest, or ``None`` if the selected fit has no launch time (then the
      rules 2, 2b and 3 do not apply).
    - ``count_window``: the window of the launch time from an independent count
      (``_count_window``), or ``(None, None)``. The launch is never after the flash ``a``.
    - ``rest_seen_from_us``: rule 2b, the first flash of the frame. The camera saw the ball at
      rest in the light of a flash of the frame, thus the launch is not before this flash.
      ``None``: not known, no such limit.
    - ``permitted``: the pairs (indices into ``times``) that the flash lists of the frames permit
      (issue #562), or ``None`` without lists: all pairs.
    - ``rest_moved_m``: the distance that the ball can have moved in the image that tells
      ``rest_seen_from_us``. The launch can be earlier by the time of this distance at the speed
      of the pair.

    The fit of a pair depends only on the time between its two flashes. Thus the function makes
    one fit for each different interval (with the time 0 at the flash ``a``), not one for each
    pair: 7 fits for 8 flashes with equal intervals.
    """
    pos = np.array([d[0] for d in data])
    wts = np.array([d[2] for d in data])
    # For each interval: None (it cannot count), or (speed, launch time after a, its sigma).
    fits: dict[float, tuple[float, float | None, float | None] | None] = {}

    def fit_interval(dt_us: float) -> tuple[float, float | None, float | None] | None:
        sol = _solve(np.array([0.0, dt_us * 1e-6]), pos, wts, g)
        if sol is None:
            return None
        start = _start(sol, g, 0.0, 0.0, rest, settings)
        s = _speed(start, sol.t_c * 1e6, scale, settings)
        # Rule 1, and a speed that is different from the speed of the fit.
        if not settings.fit_speed_min_mps <= s.speed <= settings.fit_speed_max_mps:
            return None
        if not abs(s.speed - speed) > settings.spacing_speed_tolerance * speed:
            return None
        # Rule 4.
        if _radar_check(s.speed, s.sigma, radar, settings)[2]:
            return None
        return s.speed, start.launch_us, start.launch_sigma_us

    speeds = []
    for i, t_a in enumerate(times):
        for j in range(i + 1, len(times)):
            if permitted is not None and (i, j) not in permitted:
                continue
            dt_us = times[j] - t_a
            if dt_us not in fits:
                fits[dt_us] = fit_interval(dt_us)
            found = fits[dt_us]
            if found is None:
                continue
            s_pair, lead, sigma = found
            if lead is not None and sigma is not None:
                launch_us = t_a + lead
                # Rules 2 and 2b.
                lo, hi = _launch_window(count_window, t_a)
                if rest_seen_from_us is not None:
                    seen = rest_seen_from_us - rest_moved_m / s_pair * 1e6
                    lo = seen if lo is None else max(lo, seen)
                if _window_z(launch_us, sigma, lo, hi) > settings.launch_window_z_max:
                    continue
                # Rule 3.
                if mic_us is not None:
                    _, mz = _mic_check(launch_us, sigma, mic_us, settings)
                    if mz is not None and abs(mz) > settings.mic_launch_z_max:
                        continue
            speeds.append(s_pair)
    return speeds


def fit(
    positions: BallPositions,
    level: np.ndarray | None = None,
    *,
    R_unit_fixture: np.ndarray | None = None,
    flashes: Sequence[Flash] = (),
    mic_impact_us: float | None = None,
    radar: RadarValues | None = None,
    settings: AnalysisSettings | None = None,
    scale_sigma_ratio: float | None = None,
    rest_count_is_lower_limit: bool = False,
    rest_count_range: tuple[int, int] | None = None,
    rest_count_independent: bool = True,
    association: Association | None = None,
    flash_frames: Mapping[Camera, Mapping[int, Collection[int]]] | None = None,
    stream: bool = False,
) -> BallFit:
    """Step 4 (vision-design.md section 8.4): the velocity of the ball and the launch time.

    - ``positions``: the output of step 3. The fit uses ``moving`` (one method) and the ball at
      rest (``at_rest``) for the launch time.
    - ``level``: column 3 of ``R_unit_fixture`` of the session calibration that applies (the up
      direction in the unit frame). ``None``: no gravity in the model.
    - ``R_unit_fixture``: the orientation for the direction check (the session calibration, or
      the nominal orientation of section 8.5; ``None``: ``NOMINAL_R_UNIT_FIXTURE``).
    - ``flashes``: the flashes of the record (``Association.flashes``) for ``FitChecks``.
    - ``mic_impact_us``: the impact time from the microphone, or ``None`` (``FitChecks``).
    - ``radar``: the radar values, or ``None`` (``FitChecks``).
    - ``scale_sigma_ratio``: the relative scale uncertainty of the positions from the
      calibration (``SessionCalibration.scale_error_ratio_sigma`` for stereo positions).
      ``None``: not known; ``BallFit.scale_sigma_ratio`` is then ``None`` and the quality step
      does not give the speed ``measured``.
    - ``rest_count_is_lower_limit``: ``BallAtRest.flashes_at_rest`` is a lower limit only (a
      saturated ball at rest, section 8.2 step 6): the launch window then has no upper limit
      from the next flash.
    - ``rest_count_range``: ``Association.flashes_at_rest_range``, or ``None``. If given, the
      launch window is the union of the windows of the counts in the range, and
      ``rest_count_is_lower_limit`` does not apply (the range includes it). ``None``: the window
      of the one count ``BallAtRest.flashes_at_rest``.
    - ``rest_count_independent``: ``Association.flashes_at_rest_independent``. False: the count
      of the flashes at rest comes from the flash numbers of the moving images, thus it is not
      evidence against another flash spacing (``FitChecks.spacing_alternatives``, issue #415).
      ``launch_outside_window`` does not change.
    - ``association``, ``flash_frames``: the output of step 2 and its flash lists of a stream
      window (issue #562), for ``FitChecks.spacing_alternatives``: a pair of flashes that does not
      agree with the frames of the images is not possible. Without lists: each pair is possible.
    - ``stream``: True for a record with a stream window: ``FitChecks.path_misses_rest``.
    """
    settings = settings or AnalysisSettings()
    g = np.zeros(3)
    gravity = False
    if level is not None:
        up = np.asarray(level, dtype=np.float64).reshape(3)
        norm = float(np.linalg.norm(up))
        if math.isfinite(norm) and norm > 0.0:
            g = -GRAVITY_MPS2 * up / norm
            gravity = True
    orientation = NOMINAL_R_UNIT_FIXTURE
    if R_unit_fixture is not None:
        r = np.asarray(R_unit_fixture, dtype=np.float64).reshape(3, 3)
        if np.all(np.isfinite(r)):
            orientation = r

    used: list[BallPosition] = []
    data: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = []
    removed: list[int | None] = []
    for p in positions.moving:
        u = _usable(p)
        if u is None:
            removed.append(p.flash)
        else:
            used.append(p)
            data.append(u)
    if len(used) < 2:
        return _none("few_positions", tuple(removed), gravity, positions)
    t_ref = float(min(p.t_us for p in used))  # type: ignore[type-var]

    def solve(keep: list[int]) -> _Solution | None:
        times = np.array([(used[k].t_us - t_ref) * 1e-6 for k in keep])  # type: ignore[operator]
        pos = np.array([data[k][0] for k in keep])
        wts = np.array([data[k][2] for k in keep])
        return _solve(times, pos, wts, g)

    keep = list(range(len(used)))
    sol = solve(keep)
    if sol is None:
        return _none("singular", tuple(removed), gravity, positions)

    def chi2_per_dof(s: _Solution, n: int) -> float | None:
        dof = 3 * n - 6
        return float(np.sum(s.chi2)) / dof if dof > 0 else None

    reason: FitReason | None = None
    c2 = chi2_per_dof(sol, len(keep))
    if c2 is not None and c2 > settings.fit_chi2_per_dof_max:
        if len(keep) >= settings.fit_outlier_min_positions:
            worst = keep[int(np.argmax(sol.chi2))]
            trial = [k for k in keep if k != worst]
            again = solve(trial)
            if again is not None:
                removed.append(used[worst].flash)
                keep, sol = trial, again
                c2 = chi2_per_dof(sol, len(keep))
        if c2 is not None and c2 > settings.fit_chi2_per_dof_max:
            reason = "chi2"

    first = used[keep[0]]
    t_first_us = float(first.t_us)  # type: ignore[arg-type]
    rest = positions.at_rest
    rest_ball = _rest_ball(positions)
    start = _start(sol, g, t_ref, t_first_us, rest_ball, settings)
    launch_us, launch_sigma = start.launch_us, start.launch_sigma_us
    checks: dict[str, object] = {}
    if launch_us is not None:
        checks["rest_miss_m"] = start.miss_m
        checks["rest_miss_chi2"] = start.miss_chi2
        if stream and start.miss_m is not None and start.miss_chi2 is not None:
            checks["path_misses_rest"] = (
                start.miss_m > settings.rest_miss_max_m
                and start.miss_chi2 > settings.rest_miss_chi2_max
            )

    scale = _finite(scale_sigma_ratio)
    scale = scale if scale is not None and scale >= 0.0 else None
    found_speed = _speed(start, t_ref + sol.t_c * 1e6, scale, settings)
    speed = found_speed.speed

    # Evidence for the quality step (FitChecks).
    mic = _finite(mic_impact_us)
    frame_times = _frame_times(flashes, first.frame)
    count_window = _count_window(
        frame_times,
        _count_limits(
            getattr(rest, "flashes_at_rest", None), rest_count_is_lower_limit, rest_count_range
        ),
    )
    used_positions = [used[k] for k in keep]
    checks["radius_contradictions"] = sum(
        1 for p in used_positions if getattr(p, "radius_contradiction", False) is True
    )
    rest_used = launch_us is not None and rest is not None
    checks["rest_radius_contradiction"] = bool(
        rest_used and getattr(rest, "radius_contradiction", False) is True
    )
    if launch_us is not None and launch_sigma is not None:
        frame = [f for f in flashes if f.frame == first.frame]
        lead = t_first_us - launch_us
        checks["launch_lead_us"] = lead
        if launch_sigma > 0.0:
            checks["launch_lead_z"] = lead / launch_sigma
        if frame:
            checks["flashes_before_launch"] = sum(1 for f in frame if f.t_us < launch_us)
            checks["flashes_skipped"] = sum(1 for f in frame if launch_us < f.t_us < t_first_us)
            lo, hi = _launch_window(count_window, t_first_us)
            before = [t for t in frame_times if t < t_first_us]
            checks["launch_window_lo_us"] = lo
            checks["launch_window_hi_us"] = hi
            checks["flash_period_us"] = t_first_us - before[-1] if before else None
            z = _window_z(launch_us, launch_sigma, lo, hi)
            checks["launch_window_z"] = z
            checks["launch_outside_window"] = z > settings.launch_window_z_max
        if mic is not None:
            diff, mz = _mic_check(launch_us, launch_sigma, mic, settings)
            checks["mic_launch_difference_us"] = diff
            if mz is not None:
                checks["mic_launch_z"] = mz
                checks["mic_contradiction"] = abs(mz) > settings.mic_launch_z_max
    (
        checks["radar_ball_difference"],
        checks["radar_ball_z"],
        checks["radar_contradiction"],
    ) = _radar_check(speed, found_speed.sigma, radar, settings)

    if reason is None and not (settings.fit_speed_min_mps <= speed <= settings.fit_speed_max_mps):
        reason = "speed"
    if reason is None and abs(_hla_deg(start.v, orientation)) > settings.fit_side_max_deg:
        reason = "direction"

    # Issue #415: the other flash spacings of 2 positions of one frame. A rejected fit gives no
    # value (section 8.8), thus there is no value that another spacing can make wrong.
    if (
        reason is None
        and len(keep) == 2
        and used[keep[0]].frame == used[keep[1]].frame
        and len(frame_times) >= 2
    ):
        ordered = sorted(keep, key=lambda k: float(used[k].t_us))  # type: ignore[arg-type]
        lists = _flash_lists(association, flash_frames, [used[k] for k in ordered])
        # Rule 2b. The ball at rest is from the first frame that shows it: with flashes of an
        # earlier frame, it is not known that a flash of this frame lit it.
        rest_seen_from = None
        if launch_us is not None and not any(f.frame < first.frame for f in flashes):
            rest_seen_from = frame_times[0]
        permitted = None
        if lists is not None:
            usable = [f for f in flashes if f.frame == first.frame and _finite(f.t_us) is not None]
            usable.sort(key=lambda f: f.t_us)  # the sequence of ``frame_times``
            permitted = {
                (i, j)
                for i in range(len(usable))
                for j in range(i + 1, len(usable))
                if lists.permit(usable[i].flash, usable[j].flash)
            }
            # The first frame of the shot can have only the light of club flashes on the ball at
            # rest: then the launch can be before the first ball flash.
            if launch_us is not None:
                rest_seen_from = next(
                    (float(f.t_us) for f in usable if f.flash == lists.rest_flash), None
                )
        # An independent count is evidence only if it limits the launch time. A count of 0 (no
        # flash before the launch) contradicts rule 2b: the count is then not used. The two
        # together would exclude each pair, and an ambiguous spacing would look certain.
        count_known = (
            rest_count_independent
            and lists is None  # the light of a frame can include club flashes
            and launch_us is not None
            and count_window != _NO_WINDOW
            and (rest_seen_from is None or count_window[1] != rest_seen_from)
        )
        evidence = {
            "flash_lists": lists is not None,
            "rest_count": count_known,
            "microphone": checks.get("mic_launch_z") is not None,
            "radar": checks["radar_ball_z"] is not None,
        }
        others = _examine_spacings(
            [data[k] for k in ordered],
            g,
            frame_times,
            speed=speed,
            rest=rest_ball if launch_us is not None else None,
            count_window=count_window if count_known else _NO_WINDOW,
            rest_seen_from_us=rest_seen_from,
            mic_us=mic,
            radar=radar,
            scale=scale,
            settings=settings,
            permitted=permitted,
            # An image nearer than this to the ball at rest is the same object in the two frames
            # (``frames.join_ball_frames``): in the last frame it can be a moving image.
            rest_moved_m=0.0 if lists is None else SAME_PLACE_RADII * BALL_RADIUS_M,
        )
        checks["spacing_alternatives"] = len(others)
        checks["spacing_speed_min_mps"] = min([speed, *others])
        checks["spacing_speed_max_mps"] = max([speed, *others])
        checks["spacing_evidence"] = tuple(name for name, known in evidence.items() if known)
        # The selected pair does not get more trust than the others: rule 4 applies to it too. Not
        # the microphone and not the launch window: most speeds that they contradict are correct.
        checks["spacing_ambiguous"] = len(others) > 0 or checks["radar_contradiction"] is True

    residuals = []
    tau_all = [(float(used[k].t_us) - t_ref) * 1e-6 - sol.t_c for k in keep]  # type: ignore[arg-type]
    for k, tau, chi2 in zip(keep, tau_all, sol.chi2, strict=True):
        model = sol.theta[:3] + sol.theta[3:] * tau + 0.5 * g * tau * tau
        residuals.append(
            FitResidual(
                frame=used[k].frame,
                flash=used[k].flash,
                t_us=float(used[k].t_us),  # type: ignore[arg-type]
                residual_m=data[k][0] - model,
                chi2=float(chi2),
            )
        )

    return BallFit(
        t0_us=start.t0_us,
        p_unit_m=start.p,
        v_unit_mps=start.v,
        v_unit_cov=0.5 * (found_speed.cov_v + found_speed.cov_v.T),
        ball_speed_mps=speed,
        ball_speed_sigma_mps=found_speed.sigma,
        launch_us=launch_us,
        launch_sigma_us=launch_sigma,
        n_positions=len(keep),
        removed=tuple(removed),
        chi2_per_dof=c2,
        gravity=gravity,
        status="ok" if reason is None else "rejected",
        reason=reason,
        method=positions.method,
        radius_camera=positions.radius_camera,
        p_unit_cov=0.5 * (start.cov[:3, :3] + start.cov[:3, :3].T),
        residuals=tuple(residuals),
        checks=FitChecks(**checks),  # type: ignore[arg-type]
        ball_speed_fit_sigma_mps=found_speed.fit_sigma,
        scale_sigma_ratio=scale,
        drag_sigma_ratio=found_speed.drag,
    )


__all__ = ["NOMINAL_R_UNIT_FIXTURE", "fit", "nominal_r_unit_fixture"]
