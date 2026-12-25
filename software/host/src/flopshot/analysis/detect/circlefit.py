"""The sub-pixel circle fit (vision-design.md section 7.3, steps 5 and 7).

``fit_circle(points, weights)`` is public. It takes the edge points and their weights from the
caller. The first detector gives it the edge points of step 4. The fixture solver (task V3-T4)
gives it its own points (calibration-fixture-spec.md section 14.2). A trained detector uses it
as its last step (vision plan, task V11-T3).

Method:

1. An algebraic fit (Taubin 1991) gives the first circle.
2. A geometric least-squares fit (Gauss-Newton, 10 iterations maximum). The weight of each
   point is the weight of the caller (for the detector: the gradient at the edge point, thus
   the dark side of a ball away from the strobe gets less weight, but it stays in the fit)
   times a robust weight (Huber, 1 px).
3. Outliers: a point with a residual of more than ``max(REJECT_MIN_PX, REJECT_MADS x 1.4826 x
   MAD)`` is removed, and step 2 is done again one time. MAD is the median of the absolute
   residuals. Thus an edge point on a tee, on the seat of a fixture ball or on a club does not
   move the circle. (This step is an addition to section 7.3: the Huber weight alone keeps a
   constant pull of each far point.)
4. ``rms_px``: the RMS of the residuals of the kept points. The uncertainty comes from the
   covariance of the weighted fit: ``C = (J^T W J)^-1 x sum(W r^2) / (n - 3)`` (``J``: the
   derivatives of the residuals for ``x``, ``y``, ``r``; ``W``: the weight of the caller times
   the robust weight; the weights are relative inverse variances). ``centre_sigma_px``: the
   square root of the larger eigenvalue of the centre part of ``C``; ``r_sigma_px``: the square
   root of ``C[r, r]``. Minimum 0.05 px (section 7.3 step 7). For equal weights on a full
   circle this is ``rms_px x sqrt(2 / n)`` and ``rms_px x sqrt(1 / n)`` (with ``n - 3``); for a
   partial arc it is larger (approximately 1.4 times at 240 degrees, 2.3 times at 180 degrees
   and 4 to 5 times at 130 degrees, the Monte Carlo of the tests). This is the fit part of the
   error only (task V4-T1, review finding F5).
5. ``arc_deg``: the angle of the edge that the kept points cover, seen from the centre: the sum
   of the angle steps between neighbouring points, each step limited to the median step. 360
   for points all around the circle.

No I/O, no state. NumPy only.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

#: Step 2: the width of the Huber weight (px) and the most iterations.
HUBER_PX = 1.0
ITERATIONS = 10
#: Step 3: the smallest residual (px) that makes a point an outlier, and the number of robust
#: standard deviations.
REJECT_MIN_PX = 2.0
REJECT_MADS = 4.0
#: Step 4: the smallest reported uncertainty (px).
SIGMA_MIN_PX = 0.05
#: The fewest points of a circle.
MIN_POINTS = 3


@dataclass(frozen=True, slots=True, eq=False)
class CircleFit:
    """The result of ``fit_circle``. Image coordinates (px)."""

    x: float
    y: float
    r: float
    #: The distance of each point from the circle minus ``r`` (all the points of the caller).
    residuals: np.ndarray
    #: The points that the last fit used (bool, one for each point of the caller).
    inliers: np.ndarray
    #: The RMS of the residuals of the kept points.
    rms_px: float
    #: The number of kept points.
    n_points: int
    #: The angle of the edge that the kept points cover (degrees).
    arc_deg: float
    centre_sigma_px: float
    r_sigma_px: float


def taubin_circle(points: np.ndarray) -> tuple[float, float, float]:
    """The algebraic circle fit of Taubin (1991): ``(x, y, r)``."""
    mx, my = float(points[:, 0].mean()), float(points[:, 1].mean())
    u = points[:, 0] - mx
    v = points[:, 1] - my
    z = u * u + v * v
    zm = float(z.mean())
    if zm <= 0.0:
        raise ValueError("the points are all at one position")
    z0 = (z - zm) / (2.0 * math.sqrt(zm))
    _, _, vt = np.linalg.svd(np.stack([z0, u, v], axis=1), full_matrices=False)
    a = vt[2]
    a0 = a[0] / (2.0 * math.sqrt(zm))
    if abs(a0) < 1e-12:
        raise ValueError("the points are on a line")
    a3 = -zm * a0
    cx = -a[1] / (2.0 * a0)
    cy = -a[2] / (2.0 * a0)
    r = math.sqrt(a[1] ** 2 + a[2] ** 2 - 4.0 * a0 * a3) / (2.0 * abs(a0))
    return mx + cx, my + cy, r


_Circle = tuple[float, float, float]


def _gauss_newton(
    points: np.ndarray, weights: np.ndarray, start: tuple[float, float, float]
) -> tuple[float, float, float]:
    cx, cy, r = start
    x, y = points[:, 0], points[:, 1]
    # The derivatives (n, 3) for x, y and r; the last column does not change.
    j = np.empty((points.shape[0], 3), dtype=np.float64)
    j[:, 2] = -1.0
    for _ in range(ITERATIONS):
        dx = x - cx
        dy = y - cy
        d = np.maximum(np.hypot(dx, dy), 1e-9)
        res = d - r
        a = np.abs(res)
        w = weights * np.where(a <= HUBER_PX, 1.0, HUBER_PX / np.maximum(a, 1e-12))
        np.divide(-dx, d, out=j[:, 0])
        np.divide(-dy, d, out=j[:, 1])
        jtw = j.T * w
        try:
            step = np.linalg.solve(jtw @ j, -(jtw @ res))
        except np.linalg.LinAlgError:
            break
        cx, cy, r = cx + float(step[0]), cy + float(step[1]), r + float(step[2])
        if float(np.abs(step).max()) < 1e-7:
            break
    return cx, cy, r


def _residuals(points: np.ndarray, cx: float, cy: float, r: float) -> np.ndarray:
    return np.hypot(points[:, 0] - cx, points[:, 1] - cy) - r


def arc_coverage_deg(points: np.ndarray, cx: float, cy: float) -> float:
    """The angle that ``points`` cover around ``(cx, cy)`` (step 5 of the module text)."""
    if points.shape[0] < 2:
        return 0.0
    ang = np.sort(np.degrees(np.arctan2(points[:, 1] - cy, points[:, 0] - cx)) % 360.0)
    gaps = np.diff(np.concatenate([ang, ang[:1] + 360.0]))
    typical = float(np.median(gaps))
    return float(min(360.0, np.minimum(gaps, typical).sum()))


def circle_only(points: np.ndarray, weights: np.ndarray | None = None) -> _Circle:
    """``x``, ``y``, ``r`` of ``fit_circle`` (the same bits, the same errors), without the arc and
    the uncertainty: for a caller that only needs the circle (issue #323)."""
    return _robust_circle(points, weights)[2]


def _robust_circle(
    points: np.ndarray, weights: np.ndarray | None
) -> tuple[np.ndarray, np.ndarray, _Circle, np.ndarray, np.ndarray]:
    """Steps 1 to 3 of ``fit_circle``: the points, the weights (largest 1), the circle, the points
    that stay and the residuals of all the points."""
    p = np.asarray(points, dtype=np.float64)
    if p.ndim != 2 or p.shape[1] != 2:
        raise ValueError("points must have the shape (n, 2)")
    n = p.shape[0]
    if n < MIN_POINTS:
        raise ValueError(f"a circle needs {MIN_POINTS} points or more")
    if not np.all(np.isfinite(p)):
        raise ValueError("the points must be finite")
    if weights is None:
        w = np.ones(n)
    else:
        w = np.asarray(weights, dtype=np.float64).reshape(-1)
        if w.shape[0] != n or not np.all(np.isfinite(w)) or np.any(w < 0.0):
            raise ValueError("weights must be n finite values of 0 or more")
        top = float(w.max())
        if top <= 0.0:
            raise ValueError("at least one weight must be more than 0")
        w = w / top
    circle = _gauss_newton(p, w, taubin_circle(p))
    res = _residuals(p, *circle)
    mad = float(np.median(np.abs(res)))
    keep = np.abs(res) <= max(REJECT_MIN_PX, REJECT_MADS * 1.4826 * mad)
    if not keep.all() and int(keep.sum()) >= MIN_POINTS:
        circle = _gauss_newton(p[keep], w[keep], circle)
        res = _residuals(p, *circle)
    else:
        keep = np.ones(n, dtype=bool)
    return p, w, circle, keep, res


def fit_circle(points: np.ndarray, weights: np.ndarray | None = None) -> CircleFit:
    """The circle through the edge points of the caller (see the module text).

    ``points``: (n, 2) image coordinates. ``weights``: (n,) values of 0 or more (None: all 1).
    Raises ValueError for fewer than 3 points, for points on one line or at one position, and
    for weights that do not agree with the points.
    """
    p, w, circle, keep, res = _robust_circle(points, weights)
    cx, cy, r = circle
    used = int(keep.sum())
    rms = float(np.sqrt(np.mean(res[keep] ** 2)))
    c_sig, r_sig = _uncertainty(p[keep], w[keep], circle)
    return CircleFit(
        x=cx,
        y=cy,
        r=r,
        residuals=res,
        inliers=keep,
        rms_px=rms,
        n_points=used,
        arc_deg=arc_coverage_deg(p[keep], cx, cy),
        centre_sigma_px=max(SIGMA_MIN_PX, c_sig),
        r_sigma_px=max(SIGMA_MIN_PX, r_sig),
    )


def _uncertainty(
    points: np.ndarray, weights: np.ndarray, circle: tuple[float, float, float]
) -> tuple[float, float]:
    """Step 4 of the module text: the standard uncertainty of the centre and of the radius from
    the covariance of the weighted fit, ``(J^T W J)^-1 x s^2`` with ``s^2 = sum(W r^2) / (n -
    3)``. ``J``: the derivatives of the residuals for ``(x, y, r)``; ``W``: the weight of the
    caller times the robust weight of the last fit; ``r``: the residuals. The weights are read
    as relative inverse variances (a point of weight 4 has half the noise of a point of weight
    1); with equal weights it is the ordinary least-squares covariance. The centre value is the
    square root of the larger eigenvalue of the 2 x 2 covariance of ``x`` and ``y`` (the axis
    toward the gap of a partial arc). ``inf`` if the covariance cannot be computed."""
    cx, cy, r = circle
    dx = points[:, 0] - cx
    dy = points[:, 1] - cy
    d = np.maximum(np.hypot(dx, dy), 1e-9)
    res = d - r
    a = np.abs(res)
    wts = weights * np.where(a <= HUBER_PX, 1.0, HUBER_PX / np.maximum(a, 1e-12))
    n = points.shape[0]
    if n <= 3 or float(wts.sum()) <= 0.0:
        return math.inf, math.inf
    j = np.stack([-dx / d, -dy / d, -np.ones_like(d)], axis=1)
    s2 = float(np.sum(wts * res * res)) / (n - 3)
    try:
        cov = np.linalg.inv((j.T * wts) @ j) * s2
    except np.linalg.LinAlgError:
        return math.inf, math.inf
    if not np.all(np.isfinite(cov)):
        return math.inf, math.inf
    centre = float(np.linalg.eigvalsh(cov[:2, :2])[-1])
    return math.sqrt(max(0.0, centre)), math.sqrt(max(0.0, float(cov[2, 2])))
