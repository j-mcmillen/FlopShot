"""The calculations of step 14 that also exist as compiled kernels (vision-design.md section 7.3,
step 14; issue #587): the fit of the lit spheres of dim ball images, and the circle through edge
pixels.

``dimball.py`` uses this module and tells the method. **This file is the reference:** the library
``flopshot.native`` calculates ``minimise`` and ``edge_circle`` with the same bits, and the app uses
the NumPy code when the library is not there. Thus these rules apply here:

- Only ``+ - * /``, the square root, comparisons and integer operations: their results are exact to
  the last bit on each processor. No function of the C library (``pow``, ``hypot``, ``arctan2``), no
  ``**`` of an array, no BLAS and no LAPACK.
- The sequence of the operations is the one that the lines and the brackets give, and a sum over
  pixels is ``_lane_sum``: NumPy selects the sequence of a usual ``sum`` itself.
- The constants of this file go to the library as arguments. The Rust code has no copy of them.
- The bits are the same for pixels that are finite and not larger than 1e150: each pixel of an image
  is. The library does not calculate a block of pixels that adds only zeros, and there a value that
  is not finite has no effect. In NumPy it makes the sum NaN.

The power of the cosine (``LIGHT_POWER``) is ``power_of``: a table and a short series.

No I/O, no state. NumPy only.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

import numpy as np

from flopshot import native
from flopshot.analysis.detect import circlefit, clublight

#: The black level of the camera (grey levels) and the power of the cosine (facts 1 and 2 of
#: ``dimball.py``).
BLACK_DN = 7.0
LIGHT_POWER = 1.4
#: The largest sine of the angle between the light and the camera, seen from the ball. The strobe is
#: between the cameras (measured: 0.05 to 0.4). A larger value lets the model fit a bright strip.
LIGHT_TILT_MAX = 0.5
#: The robust weight (Huber, grey levels), the iterations of a run, the trials of one iteration and
#: the smallest relative decrease of the cost.
HUBER_DN = 2.0
ITERATIONS = 25
TRIALS = 6
COST_RTOL = 1e-3
#: The step of the numeric derivatives of the centre and of the radius (px).
STEP_PX = 0.3
#: The parameters of one ball image: the centre and the radius (px, pinhole), the light across the
#: axis (2), and the light at the point with the most light.
PARAMETERS = 6
#: A result with this radius (px) or less, or with a parameter of this size or more, is no trial.
RADIUS_MIN_PX = 5.0
PARAMETER_MAX = 1e9

#: The lanes of ``_lane_sum``.
LANES = 64

#: The smallest cosine of the light: a smaller one has this value (the derivatives need one).
COSINE_MIN = 1e-6
#: ``power_of``: the parts of the table for one power of two (2 ** 5), the smallest power of two
#: (2 ** -20, below ``COSINE_MIN``), and the terms of the series after the first one.
_PARTS_BITS = 5
_COSINE_BITS = 20
_SERIES_TERMS = 4
#: A number of the format of IEEE 754 has 52 bits after the binary point. ``bits >> _SHIFT`` is
#: the number of its part.
_SHIFT = 52 - _PARTS_BITS
_FIRST_PART = (1023 - _COSINE_BITS) << _PARTS_BITS


def _power_table(power: float) -> np.ndarray:
    """For the centre ``c`` of each part: ``c ** power`` and ``1 / c`` (two rows). ``Decimal``: the
    same bits on each system."""
    parts = 1 << _PARTS_BITS
    exponent = Decimal(repr(power))
    values, inverse = [], []
    for k in range(_COSINE_BITS * parts + 1):
        centre = 2.0 ** (k // parts - _COSINE_BITS) * (1.0 + (k % parts + 0.5) / parts)
        values.append(float(Decimal(centre) ** exponent))
        inverse.append(1.0 / centre)
    return np.array([values, inverse])


def _power_series(power: float) -> np.ndarray:
    """The series of ``(1 + d) ** power``, the last term first."""
    terms = [1.0]
    for k in range(_SERIES_TERMS):
        terms.append(terms[-1] * (power - k) / (k + 1))
    return np.array(terms[::-1])


_POWER_TABLE = _power_table(LIGHT_POWER)
_POWER_SERIES = _power_series(LIGHT_POWER)


def power_of(cosine: np.ndarray) -> np.ndarray:
    """``cosine ** LIGHT_POWER`` for values from ``COSINE_MIN`` to 1, with a relative error below
    2e-11.

    Each power of two has 32 parts. With the centre ``c`` of the part, ``x ** p`` is
    ``c ** p * (1 + d) ** p`` with ``d = x / c - 1``: less than 1/64."""
    x = np.minimum(np.maximum(cosine, COSINE_MIN), 1.0)
    part = (x.view(np.int64) >> _SHIFT) - _FIRST_PART
    x *= _POWER_TABLE[1].take(part, mode="clip")
    x -= 1.0
    series = _POWER_SERIES[0] * x + _POWER_SERIES[1]
    for term in _POWER_SERIES[2:]:
        series *= x
        series += term
    series *= _POWER_TABLE[0].take(part, mode="clip")
    return series


def _lanes(values: np.ndarray) -> np.ndarray:
    """The first part of ``_lane_sum``: the sum of each lane."""
    n = values.shape[-1]
    full = n - n % LANES
    rows = values[..., :full].reshape(*values.shape[:-1], full // LANES, LANES)
    lanes = np.add.reduce(rows, axis=-2, initial=0.0)
    lanes[..., : n - full] += values[..., full:]
    return lanes


def _total(lanes: np.ndarray) -> np.ndarray:
    """The second part of ``_lane_sum``: the sum of the lanes."""
    half = LANES // 2
    while half > 0:
        lanes = lanes[..., :half] + lanes[..., half:]
        half //= 2
    return lanes[..., 0]


def _lane_sum(values: np.ndarray) -> np.ndarray:
    """The sum along the last axis in a fixed sequence: the value ``k`` goes to the lane ``k %
    LANES``, and each lane adds its values one after the other. Then the second half of the lanes is
    added to the first half until one lane stays. (``numpy.add.reduce`` adds one after the other
    along an axis that is not the last one.)"""
    return _total(_lanes(values))


def _solve(matrix: list[list[float]], right: list[float]) -> list[float] | None:
    """The solution for a symmetric positive matrix (``L D L^T`` without a change of the sequence of
    the rows); only the lower half is read. None: the matrix is not positive."""
    n = len(right)
    low = [[0.0] * n for _ in range(n)]
    low_d = [[0.0] * n for _ in range(n)]
    diagonal = [0.0] * n
    for j in range(n):
        for i in range(j, n):
            v = matrix[i][j]
            for k in range(j):
                v -= low[i][k] * low_d[j][k]
            if i == j:
                if not v > 0.0:
                    return None
                diagonal[j] = v
            else:
                low_d[i][j] = v
                low[i][j] = v / diagonal[j]
    x = list(right)
    for i in range(n):
        for k in range(i):
            x[i] -= low[i][k] * x[k]
    for i in range(n):
        x[i] /= diagonal[i]
    for i in range(n - 1, -1, -1):
        for k in range(i + 1, n):
            x[i] -= low[k][i] * x[k]
    return x


@dataclass(frozen=True, slots=True, eq=False)
class FitPixels:
    """The pixels of one fit. All the arrays have the same length."""

    #: The unit rays.
    right: np.ndarray
    down: np.ndarray
    forward: np.ndarray
    grey: np.ndarray
    #: The light of the background, and the part of it that a ball hides in its own flash.
    background: np.ndarray
    hidden: np.ndarray
    #: The lens: fx, fy, cx, cy (px).
    lens: tuple[float, float, float, float]


class _Ball:
    """The numbers of one ball image: a sphere at the distance 1 in the direction ``axis`` with the
    radius ``sin_r``, and its light."""

    __slots__ = ("axis", "sin_r", "inverse", "e1", "e2", "lx", "ly", "toward", "light", "level")

    def __init__(self, lens: tuple[float, float, float, float], p: Sequence[float]) -> None:
        fx, fy, cx, cy = lens
        x, y = (p[0] - cx) / fx, (p[1] - cy) / fy
        n = math.sqrt(x * x + y * y + 1.0)
        ax, ay, az = x / n, y / n, 1.0 / n
        v = max(p[2], 1.0) / fx
        self.axis = (ax, ay, az)
        self.sin_r = v / math.sqrt(1.0 + v * v)
        self.inverse = 1.0 / self.sin_r
        # The directions across the axis: right and down.
        n = math.sqrt(ax * ax + az * az)
        ex, ez = az / n, -ax / n
        self.e1 = (ex, 0.0, ez)
        self.e2 = (ay * ez, az * ex - ax * ez, -(ay * ex))
        self.lx, self.ly = p[3], p[4]
        self.toward = math.sqrt(max(1.0 - self.lx * self.lx - self.ly * self.ly, 0.01))
        self.light = tuple(
            self.lx * a + self.ly * b - self.toward * c
            for a, b, c in zip(self.e1, self.e2, self.axis, strict=True)
        )
        self.level = p[5]


@dataclass(frozen=True, slots=True, eq=False)
class SpherePart:
    """One ball image at the pixels of a fit."""

    #: The part of each pixel inside the outline.
    cover: np.ndarray
    #: The light of the ball image minus the background that it hides.
    part: np.ndarray
    along: np.ndarray
    distance: np.ndarray
    cosine: np.ndarray
    shade: np.ndarray


def _dot(px: FitPixels, v: Sequence[float]) -> np.ndarray:
    out = px.right * v[0]
    out += px.down * v[1]
    out += px.forward * v[2]
    return out


def sphere_part(px: FitPixels, p: Sequence[float]) -> SpherePart:
    """The light of the ball image with the parameters ``p``."""
    return _part(px, _Ball(px.lens, p))


def _part(px: FitPixels, b: _Ball) -> SpherePart:
    along = _dot(px, b.axis)
    sin_sq = np.maximum(1.0 - along * along, 0.0)
    cover = b.sin_r - np.sqrt(sin_sq)
    cover *= px.lens[0]
    cover += 0.5
    np.minimum(np.maximum(cover, 0.0, out=cover), 1.0, out=cover)
    # The point of the sphere on each ray. Its normal is (distance x ray - axis) / sin_r.
    distance = np.maximum(b.sin_r * b.sin_r - sin_sq, 0.0)
    distance = along - np.sqrt(distance, out=distance)
    cosine = _dot(px, b.light)
    cosine *= distance
    cosine += b.toward
    cosine *= b.inverse
    np.maximum(cosine, COSINE_MIN, out=cosine)
    shade = power_of(cosine)
    shade *= cover
    return SpherePart(cover, b.level * shade - cover * px.hidden, along, distance, cosine, shade)


def _residuals(px: FitPixels, parts: Sequence[SpherePart]) -> np.ndarray:
    light = px.background
    for s in parts:
        light = light + s.part
    light = np.maximum(light, 0.0)
    return np.minimum(np.maximum(light - BLACK_DN, 0.0), 255.0) - px.grey


def _cost(res: np.ndarray, use: np.ndarray) -> float:
    a = np.abs(res)
    value = np.where(a < HUBER_DN, 0.5 * a * a, HUBER_DN * (a - 0.5 * HUBER_DN))
    return float(_lane_sum(np.where(use, value, 0.0)))


def _derivatives(px: FitPixels, p: list[float], s: SpherePart, move: bool) -> list[np.ndarray]:
    """The derivatives of the light of one ball image for its parameters."""
    b = _Ball(px.lens, p)
    out = []
    for k in range(3):
        if move:
            q = list(p)
            q[k] += STEP_PX
            out.append((_part(px, _Ball(px.lens, q)).part - s.part) / STEP_PX)
        else:
            out.append(np.zeros(px.grey.size))
    slope = b.level * LIGHT_POWER * s.shade / s.cosine
    near = (1.0 - s.distance * s.along) * b.inverse
    for e, tilt in ((b.e1, b.lx), (b.e2, b.ly)):
        out.append(slope * (s.distance * _dot(px, e) * b.inverse - tilt / b.toward * near))
    out.append(s.shade)
    return out


def minimise(
    px: FitPixels, p: np.ndarray, use: np.ndarray, *, move: bool = True
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """One robust run (Levenberg-Marquardt) with the pixels ``use`` for the ball images ``p`` (one
    or more, one row of ``PARAMETERS`` for each): the parameters, the residuals of all the pixels
    and the normal matrix of the last iteration. ``move`` false: the circles stay, only the light
    changes.
    ``ValueError``: a parameter is not a number, or it is ``PARAMETER_MAX`` or more."""
    if not np.all(np.abs(p) < PARAMETER_MAX):
        raise ValueError("the parameters of a ball image must be finite")
    done = _by_kernel(px, p, use, move)
    if done is not None:
        return done
    balls = [[float(v) for v in row] for row in p]
    size = len(balls) * PARAMETERS
    parts = [sphere_part(px, q) for q in balls]
    res = _residuals(px, parts)
    now, lam = _cost(res, use), 1e-3
    normal = np.zeros((size, size))
    for i in range(size):
        normal[i, i] = 1.0
    for _ in range(ITERATIONS):
        rows = [d for q, s in zip(balls, parts, strict=True) for d in _derivatives(px, q, s, move)]
        table = np.stack([*rows, res])
        value = res + px.grey
        weight = np.where(
            use & (value > 0.0) & (value < 255.0),
            np.minimum(HUBER_DN / np.maximum(np.abs(res), 1e-9), 1.0),
            0.0,
        )
        sums = _total(np.concatenate([_lanes(table[i] * weight * table[i:]) for i in range(size)]))
        gradient = [0.0] * size
        start = 0
        for i in range(size):
            stop = start + size - i
            normal[i, i:] = normal[i:, i] = sums[start:stop]
            gradient[i] = float(sums[stop])
            start = stop + 1
        matrix = normal.tolist()
        scale = [matrix[i][i] + 1e-6 for i in range(size)]
        better = None
        for _ in range(TRIALS):
            trial = [list(row) for row in matrix]
            for i in range(size):
                trial[i][i] += lam * scale[i]
            step = _solve(trial, gradient)
            if step is None:
                lam *= 10.0
                continue
            gain = 0.0
            for a, b in zip(step, gradient, strict=True):
                gain += a * b
            if 0.5 * gain < COST_RTOL * now:
                break  # the step cannot decrease the cost by more than the limit
            q = [
                [v - step[i * PARAMETERS + k] for k, v in enumerate(row)]
                for i, row in enumerate(balls)
            ]
            if all(abs(v) < PARAMETER_MAX for row in q for v in row) and all(
                row[2] > RADIUS_MIN_PX for row in q
            ):
                for row in q:
                    tilt = math.sqrt(row[3] * row[3] + row[4] * row[4])
                    limit = max(tilt / LIGHT_TILT_MAX, 1.0)
                    row[3] /= limit
                    row[4] /= limit
                shapes = [sphere_part(px, b) for b in q]
                got = _residuals(px, shapes)
                c = _cost(got, use)
                if c < now:
                    better = (q, shapes, got, c)
                    break
            lam *= 10.0
        if better is None:
            break
        balls, parts, res, c = better
        lam = max(0.1 * lam, 1e-7)
        small = now - c < COST_RTOL * now
        now = c
        if small:
            break
    return np.array(balls), res, normal


#: The tangents of the angles of the bins of the arc in one eighth of a turn, without 0.
_TANGENTS = np.array(
    [math.tan(2.0 * math.pi * k / clublight.ARC_BINS) for k in range(1, clublight.ARC_BINS // 8)]
)
#: ``_start_circle``: the most Newton steps. ``_circle_run``: the step of the end (px).
_NEWTON_STEPS = 20
_STEP_END_PX = 1e-7

_Circle = tuple[float, float, float]


def edge_circle(
    edges: clublight.EdgePixels, x: float, y: float, r: float
) -> tuple[float, ...] | None:
    """The circle through the edge pixels near the circle ``(x, y, r)`` whose gradient points to its
    centre, and the part of its outline that has edge pixels (0 to 1). None: no circle.

    The method is that of ``clublight._fit_near`` with ``circlefit.circle_only``, and the constants
    are the same. The last digits are not: those functions use LAPACK."""
    done = _circle_by_kernel(edges, x, y, r)
    if done is not None:
        return done or None
    circle = (x, y, r)
    for tolerance in clublight.FIT_TOLERANCES_PX:
        near = _near(edges, circle, tolerance)
        if near.size < clublight.POINTS_MIN:
            return None
        circle = _robust_circle(edges.x[near], edges.y[near])
        if not (math.isfinite(circle[0] + circle[1] + circle[2]) and circle[2] > 0.0):
            return None
    near = _near(edges, circle, clublight.FIT_TOLERANCES_PX[-1])
    return (*circle, _arc(edges.x[near] - circle[0], edges.y[near] - circle[1]))


def _near(edges: clublight.EdgePixels, circle: _Circle, tolerance: float) -> np.ndarray:
    vx, vy = circle[0] - edges.x, circle[1] - edges.y
    d = np.sqrt(vx * vx + vy * vy)
    along = vx * edges.dx + vy * edges.dy
    near = (np.abs(d - circle[2]) < tolerance) & (along > clublight.DIRECTION_COS_MIN * d)
    return np.flatnonzero(near)


def _robust_circle(x: np.ndarray, y: np.ndarray) -> _Circle:
    """Steps 1 to 3 of ``circlefit``. A circle that is not possible has a radius of NaN."""
    everything = np.ones(x.size)
    circle = _circle_run(x, y, everything, _start_circle(x, y))
    res = np.abs(_distance(x, y, circle) - circle[2])
    limit = circlefit.REJECT_MADS * 1.4826 * float(np.median(res))
    keep = res <= max(limit, circlefit.REJECT_MIN_PX)
    if not keep.all() and np.count_nonzero(keep) >= circlefit.MIN_POINTS:
        circle = _circle_run(x, y, np.where(keep, 1.0, 0.0), circle)
    return circle


def _distance(x: np.ndarray, y: np.ndarray, circle: _Circle) -> np.ndarray:
    dx, dy = x - circle[0], y - circle[1]
    return np.sqrt(dx * dx + dy * dy)


def _start_circle(x: np.ndarray, y: np.ndarray) -> _Circle:
    """The algebraic fit of Taubin (1991): the smallest root of its cubic equation with the steps of
    Newton from 0 (N. Chernov, Circular and linear regression, 2010, section 5.10)."""
    n = float(x.size)
    mean_x, mean_y = (float(v) / n for v in _lane_sum(np.stack([x, y])))
    u, v = x - mean_x, y - mean_y
    z = u * u + v * v
    products = np.stack([u * u, v * v, u * v, u * z, v * z, z * z])
    uu, vv, uv, uz, vz, zz = (float(v) / n for v in _lane_sum(products))
    mz = uu + vv
    cov, var = uu * vv - uv * uv, zz - mz * mz
    a3, a2 = 4.0 * mz, -3.0 * mz * mz - zz
    a1 = var * mz + 4.0 * cov * mz - uz * uz - vz * vz
    a0 = uz * (uz * vv - vz * uv) + vz * (vz * uu - uz * uv) - var * cov
    root, value = 0.0, a0
    for _ in range(_NEWTON_STEPS):
        slope = a1 + root * (2.0 * a2 + 3.0 * a3 * root)
        if slope == 0.0:
            break
        new = root - value / slope
        got = a0 + new * (a1 + new * (a2 + new * a3))
        if not abs(got) < abs(value):
            break
        root, value = new, got
    det = 2.0 * (root * root - root * mz + cov)
    if det == 0.0:
        return math.nan, math.nan, math.nan
    cx = (uz * (vv - root) - vz * uv) / det
    cy = (vz * (uu - root) - uz * uv) / det
    return cx + mean_x, cy + mean_y, math.sqrt(cx * cx + cy * cy + mz)


def _circle_run(x: np.ndarray, y: np.ndarray, weights: np.ndarray, circle: _Circle) -> _Circle:
    """The geometric least-squares circle (Gauss-Newton) with the robust weight of ``circlefit``."""
    h = circlefit.HUBER_PX
    products = np.empty((9, x.size))
    for _ in range(circlefit.ITERATIONS):
        cx, cy, r = circle
        dx, dy = x - cx, y - cy
        d = np.maximum(np.sqrt(dx * dx + dy * dy), 1e-9)
        res = d - r
        a = np.abs(res)
        w = weights * np.where(a <= h, 1.0, h / np.maximum(a, 1e-12))
        jx, jy = dx / d, dy / d
        wx, wy = w * jx, w * jy
        # The normal matrix (its lower half) and the gradient, for the derivatives jx, jy and 1.
        products[0] = wx * jx
        products[1] = wx * jy
        products[2] = wx
        products[3] = wy * jy
        products[4] = wy
        products[5] = w
        products[6] = wx * res
        products[7] = wy * res
        products[8] = w * res
        xx, xy, x1, yy, y1, one, gx, gy, g1 = _lane_sum(products).tolist()
        step = _solve([[xx, xy, x1], [xy, yy, y1], [x1, y1, one]], [gx, gy, g1])
        if step is None:
            break
        circle = (cx + step[0], cy + step[1], r + step[2])
        if max(abs(step[0]), abs(step[1]), abs(step[2])) < _STEP_END_PX:
            break
    return circle


def _arc(dx: np.ndarray, dy: np.ndarray) -> float:
    """The part of the ``ARC_BINS`` angle bins that have a point."""
    a, b = np.abs(dx), np.abs(dy)
    tangent = np.minimum(a, b) / np.maximum(np.maximum(a, b), 1e-9)
    bins = np.searchsorted(_TANGENTS, tangent, side="right")
    bins += (_TANGENTS.size + 1) * ((b > a) + 2 * (dx < 0.0) + 4 * (dy < 0.0))
    found = np.bincount(bins, minlength=clublight.ARC_BINS)
    return float(np.count_nonzero(found)) / clublight.ARC_BINS


def _settings(lens: tuple[float, float, float, float]) -> np.ndarray:
    """The lens and the constants for the library, in the sequence of ``Settings`` of
    ``native/src/dimfit.rs``."""
    return np.array(
        [
            *lens,
            BLACK_DN,
            LIGHT_POWER,
            LIGHT_TILT_MAX,
            HUBER_DN,
            COST_RTOL,
            STEP_PX,
            RADIUS_MIN_PX,
            PARAMETER_MAX,
            COSINE_MIN,
            *_POWER_SERIES,
        ]
    )


def _by_kernel(
    px: FitPixels, p: np.ndarray, use: np.ndarray, move: bool
) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    return native.dim_minimise(
        _settings(px.lens),
        _POWER_TABLE,
        ITERATIONS,
        TRIALS,
        move,
        (px.right, px.down, px.forward, px.grey, px.background, px.hidden),
        use,
        p,
    )


def _circle_settings() -> np.ndarray:
    """The constants for the library, in the sequence of ``CircleSettings`` of
    ``native/src/dimcircle.rs``."""
    return np.array(
        [
            circlefit.HUBER_PX,
            circlefit.REJECT_MIN_PX,
            circlefit.REJECT_MADS,
            clublight.DIRECTION_COS_MIN,
            _STEP_END_PX,
            clublight.POINTS_MIN,
            circlefit.MIN_POINTS,
            circlefit.ITERATIONS,
            *clublight.FIT_TOLERANCES_PX,
            *_TANGENTS,
        ]
    )


def _circle_shape() -> tuple[int, int]:
    """The two constants that give the number of the values of ``_circle_settings``. The library has
    arrays of these sizes: it examines them, and they are in the hash of ``native_sources``."""
    return len(clublight.FIT_TOLERANCES_PX), clublight.ARC_BINS


def _circle_by_kernel(
    edges: clublight.EdgePixels, x: float, y: float, r: float
) -> tuple[float, ...] | None:
    return native.dim_circle(
        _circle_settings(),
        _circle_shape(),
        _NEWTON_STEPS,
        (edges.x, edges.y, edges.dx, edges.dy),
        (x, y, r),
    )
