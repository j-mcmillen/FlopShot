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

A pure function: arguments in, ``BallFit`` out. No exception for any position values.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from flopshot.analysis.settings import AnalysisSettings
from flopshot.analysis.types import (
    GRAVITY_MPS2,
    BallFit,
    BallPosition,
    BallPositions,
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


def _frame_window(
    flashes: Sequence[Flash],
    first: BallPosition,
    rest_count: int | None,
    count_is_lower_limit: bool,
    count_range: tuple[int, int] | None = None,
) -> tuple[float | None, float | None, float | None]:
    """(lo, hi, period) of ``FitChecks``: the window of the launch time from the flash timing
    of the frame of the first position, and the interval from the flash before the first
    position to the first position. ``hi`` is at most the time of the first position.

    With ``count_range`` ``(k_lo, k_hi)`` (``Association.flashes_at_rest_range``) the window is
    the union of the windows of the counts ``k_lo`` to ``k_hi``: from the flash ``k_lo`` to the
    flash ``k_hi + 1``. The range already holds the case of a saturated ball at rest (its
    ``k_hi`` is then the largest possible count), thus ``count_is_lower_limit`` applies only
    without a range (one count, as before)."""
    t_first = float(first.t_us)  # type: ignore[arg-type]
    times = sorted(
        float(f.t_us) for f in flashes if f.frame == first.frame and _finite(f.t_us) is not None
    )
    before = [t for t in times if t < t_first]
    period = t_first - before[-1] if before else None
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
    lo = hi = None
    if k_lo is not None and k_hi is not None and times:
        if 1 <= k_lo <= len(times):
            lo = times[k_lo - 1]
        if not no_upper and 0 <= k_hi < len(times):
            hi = times[k_hi]
    hi = t_first if hi is None else min(hi, t_first)
    return lo, hi, period


def _count(value: object) -> int | None:
    """``value`` if it is a count (an ``int`` of 0 or more, not a ``bool``), else ``None``."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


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
    t_first_s = (float(first.t_us) - t_ref) * 1e-6  # type: ignore[arg-type]
    p0, v0, cov0 = _state(sol, t_first_s, g)
    t0_us = float(first.t_us)  # type: ignore[arg-type]
    launch_us = launch_sigma = None
    checks: dict[str, float | int | None] = {}

    rest = positions.at_rest
    rest_ok = (
        rest is not None
        and rest.status != "none"
        and rest.p_unit_m is not None
        and rest.p_unit_cov is not None
    )
    if rest_ok and rest is not None:
        p_rest = np.asarray(rest.p_unit_m, dtype=np.float64).reshape(3)
        c_rest = np.asarray(rest.p_unit_cov, dtype=np.float64).reshape(3, 3)
        if np.all(np.isfinite(p_rest)) and np.all(np.isfinite(c_rest)):
            found = _launch(sol, g, p_rest, 0.5 * (c_rest + c_rest.T), settings)
            if found is not None:
                tau, state, cov7, miss, miss_chi2, _ = found
                launch_us = t_ref + (sol.t_c + tau) * 1e6
                launch_sigma = math.sqrt(max(float(cov7[6, 6]), 0.0)) * 1e6
                if math.isfinite(launch_us) and math.isfinite(launch_sigma):
                    p0, v0, cov0 = state[:3], state[3:], cov7[:6, :6]
                    t0_us = launch_us
                    checks["rest_miss_m"] = miss
                    checks["rest_miss_chi2"] = miss_chi2
                else:
                    launch_us = launch_sigma = None

    speed = float(np.linalg.norm(v0))
    cov_fit = cov0[3:, 3:]

    def along(cov: np.ndarray) -> float | None:
        if not speed > 0.0:
            return None
        return math.sqrt(max(float(v0 @ cov @ v0) / (speed * speed), 0.0))

    speed_fit_sigma = along(cov_fit)
    # The terms along the velocity (section 8.4): the scale of the calibration and the bias of
    # the air drag. A term s (relative) adds s^2 v v^T: the speed changes, the angles do not.
    scale = _finite(scale_sigma_ratio)
    scale = scale if scale is not None and scale >= 0.0 else None
    t_mean_us = t_ref + sol.t_c * 1e6
    drag_k = _finite(settings.drag_k_per_m)
    drag = abs(drag_k) * speed * max(t_mean_us - t0_us, 0.0) * 1e-6 if drag_k is not None else 0.0
    extra = (scale or 0.0) ** 2 + drag**2
    cov_v = cov_fit + extra * np.outer(v0, v0)
    speed_sigma = along(cov_v)

    # Evidence for the quality step (FitChecks).
    t_first_us = float(first.t_us)  # type: ignore[arg-type]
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
            lo, hi, period = _frame_window(
                frame,
                first,
                getattr(rest, "flashes_at_rest", None),
                rest_count_is_lower_limit,
                rest_count_range,
            )
            checks["launch_window_lo_us"] = lo
            checks["launch_window_hi_us"] = hi
            checks["flash_period_us"] = period
            outside = max(
                0.0,
                (lo - launch_us) if lo is not None else 0.0,
                (launch_us - hi) if hi is not None else 0.0,
            )
            if outside == 0.0:
                z = 0.0
            else:
                z = outside / launch_sigma if launch_sigma > 0.0 else math.inf
            checks["launch_window_z"] = z
            checks["launch_outside_window"] = z > settings.launch_window_z_max
        mic = _finite(mic_impact_us)
        if mic is not None:
            diff = launch_us - (mic + settings.contact_half_us)
            checks["mic_launch_difference_us"] = diff
            combined = math.hypot(launch_sigma, settings.impact_sigma_us)
            if combined > 0.0 and math.isfinite(diff):
                mz = diff / combined
                checks["mic_launch_z"] = mz
                checks["mic_contradiction"] = abs(mz) > settings.mic_launch_z_max
    radar_speed = _finite(getattr(radar, "ball_speed_mps", None))
    if radar_speed is not None and radar_speed > 0.0:
        diff = (speed - radar_speed) / radar_speed
        checks["radar_ball_difference"] = diff
        r_sigma = _finite(getattr(radar, "ball_speed_sigma_mps", None))
        if r_sigma is not None and speed_sigma is not None and r_sigma > 0.0:
            rz = (speed - radar_speed) / math.hypot(speed_sigma, r_sigma)
            checks["radar_ball_z"] = rz
            checks["radar_contradiction"] = (
                abs(diff) > settings.radar_difference_min and abs(rz) > settings.radar_sigma_factor
            )

    if reason is None and not (settings.fit_speed_min_mps <= speed <= settings.fit_speed_max_mps):
        reason = "speed"
    if reason is None and abs(_hla_deg(v0, orientation)) > settings.fit_side_max_deg:
        reason = "direction"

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
        t0_us=t0_us,
        p_unit_m=p0,
        v_unit_mps=v0,
        v_unit_cov=0.5 * (cov_v + cov_v.T),
        ball_speed_mps=speed,
        ball_speed_sigma_mps=speed_sigma,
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
        p_unit_cov=0.5 * (cov0[:3, :3] + cov0[:3, :3].T),
        residuals=tuple(residuals),
        checks=FitChecks(**checks),  # type: ignore[arg-type]
        ball_speed_fit_sigma_mps=speed_fit_sigma,
        scale_sigma_ratio=scale,
        drag_sigma_ratio=drag,
    )


__all__ = ["NOMINAL_R_UNIT_FIXTURE", "fit", "nominal_r_unit_fixture"]
