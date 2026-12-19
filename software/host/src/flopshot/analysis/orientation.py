"""The orientation of a marked ball in one ball image (vision-design.md section 8.7.1 step 2;
Vision 8, task V8-T2, issue #103).

The method is the method of the marking pattern study (``flopshot.synth.study.marking.orient``,
ball-marking-pattern.md section 4.3): render the known pattern and compare it with the image.
The differences: the analysis does not know the position of the strobe (the light comes from
the image, step 2) and the search is faster (step 5). The checks of an image and the
uncertainty of an orientation are in ``flopshot.analysis.spin`` (step 6).

1. **Geometry of the pixels.** The circle of the detector on the full frame (``BallObservation``
   ``x``, ``y``, ``r``) gives the line of sight to the centre of the ball and its distance
   (``geometry.sphere_from_circles``; the distance is ``R / sin(alpha)``). The ray of each
   pixel less than ``rho_max`` x r from the circle centre hits this sphere at a point with the
   normal ``n``. ``n_unit = R_unit_cam n_cam``.
2. **Light.** The shade of a pixel is a smooth function of its normal: a least-squares fit of
   the 9 spherical harmonics of degree 2 or less to the grey levels (approximately a Lambert
   light from one direction with its fall of the inverse square). The fit is robust: the pixels
   darker than ``mark_ratio`` x the fit (the marks) and the saturated pixels are removed, and
   the fit is done again (``LIGHT_ITERATIONS``). Only the pixels with a shade of ``shade_min``
   x the largest shade or more are used. The observed albedo is the grey level divided by the
   shade.
3. **Prediction.** For an orientation ``R = R_unit_ball`` the direction of a pixel in the ball
   frame is ``R^T n_unit``. The mark field of the pattern (``pattern.mark_field``, blurred on the
   sphere) gives the predicted share of a mark.
4. **Score.** The weighted correlation of the observed albedo and ``1 - m`` (weight: the
   shade). 1 is a perfect match.
5. **Search.** Two kinds:
   - ``search_global``: a grid of ``grid_size`` orientations that covers all orientations
     (super-Fibonacci spiral), at the coarse level (``SIGMA_COARSE_DEG``, ``COARSE_PIXELS``
     pixels); the best ``keep`` grid orientations (more than 12 degrees apart) are refined at
     the coarse level, the best ``starts`` of them at the middle levels (``SIGMA_LEVELS_DEG``)
     and the best 2 at the fine level. The second-best orientation (more than
     ``SECOND_MIN_DEG`` from the best) gives the margin of the result.
   - ``search_local``: the same refinement from one start orientation (for example the
     orientation of the other camera at the same flash, or the orientation of a flash before,
     turned by the spin). The start must be within approximately 10 degrees.
   The refinement is a pattern search on small rotations (the step halves when the centre is
   the best), then at the fine level a scan along the direction of the smallest curvature (a
   ridge: one visible mark) and a Newton step on a quadratic fit (``polish``).
6. **Checks and uncertainty.** This module makes only two checks: ``image_pixels`` raises
   ``NoPixels`` with the reason ``saturated`` (the saturated share is more than
   ``saturated_max``) or ``no_light`` (the circle, the light fit or the lit pixels are not
   usable). ``marks_in_view`` counts the marks in view at a result. The other checks of an
   image (``club``, ``edge``, ``touches`` before the search; ``few_marks`` and ``low_score``
   after it) and the uncertainty of an orientation are in ``flopshot.analysis.spin``
   (``ImageOrientation.reason`` and ``ImageOrientation.sigma_deg``). The uncertainty comes
   from the scatter of the orientations of the shot about the fit of the spin, not from this
   module: ``SearchResult.hessian`` (the curvature of the score) is not used for it.

The circle of the detector: the orientation needs a centre error of approximately 0.25 px or
less (ball-marking-pattern.md section 5.4). The sigma of the detector is not used: for a marked
ball it is too small in approximately 10 % of the flight images (comment on issue #103).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

from flopshot.analysis.calibration import CameraModel
from flopshot.analysis.geometry import rays_cam, sphere_from_circles
from flopshot.analysis.pattern import MarkField, MarkPattern, mark_field
from flopshot.analysis.types import BALL_RADIUS_M

#: The blur of the marks on the sphere at each level (degrees). The last is the fine level.
SIGMA_COARSE_DEG = 8.0
SIGMA_LEVELS_DEG = (4.0, 2.0)
SIGMA_FINE_DEG = 0.6
#: All the levels, from the coarse level to the fine level (the mark fields of ``warm_up`` of
#: ``flopshot.analysis.spin``).
SIGMAS_DEG = (SIGMA_COARSE_DEG, *SIGMA_LEVELS_DEG, SIGMA_FINE_DEG)
#: The number of the grid orientations of ``search_global`` (``so3_grid``).
GRID_SIZE = 8192
#: The pixels of a level: the coarse level ``COARSE_PIXELS``, the middle levels
#: ``LEVEL_PIXELS_DEG / sigma``, the fine level ``FINE_PIXELS`` (a regular step of the pixels).
COARSE_PIXELS = 250.0
LEVEL_PIXELS_DEG = 3000.0
FINE_PIXELS = 2500.0
#: The second-best orientation of a global search is more than this from the best (degrees).
SECOND_MIN_DEG = 20.0
#: The light fit: the iterations, and the ratio to the fit below which a pixel is a mark.
LIGHT_ITERATIONS = 3
#: A grey level of this or more is saturated (it is not used, and it counts for the share).
GREY_SATURATED = 250
#: The 95th percentile of the grey levels in the circle must be this or more.
LIGHT_MIN_GREY = 20.0

#: The number of values (rotations x pixels) of one chunk of ``scores``. The matrix products
#: use the chunks of this size: a different size can change the last bit of a score.
_CHUNK = 1 << 18
#: The number of values of one block of the field lookup in ``scores`` (issue #306). The lookup
#: is done for each value alone, thus the size of the block does not change a result. A block
#: that stays in the cache of the processor makes the lookup approximately 1.5 times faster.
_LOOKUP_BLOCK = 1 << 16


# ---------------------------------------------------------------- rotations


def rotvec_to_matrix(v: np.ndarray) -> np.ndarray:
    """Rotation matrices (..., 3, 3) from rotation vectors (..., 3) (Rodrigues:
    ``cos t I + sin t [k]x + (1 - cos t) k k^T``)."""
    v = np.asarray(v, dtype=np.float64)
    t = np.sqrt(np.sum(v * v, axis=-1))
    k = v / np.maximum(t, 1e-12)[..., None]
    c = np.cos(t)
    s = np.sin(t)
    c1 = 1.0 - c
    x, y, z = k[..., 0], k[..., 1], k[..., 2]
    out = np.empty((*v.shape[:-1], 3, 3))
    out[..., 0, 0] = c + c1 * x * x
    out[..., 0, 1] = c1 * x * y - s * z
    out[..., 0, 2] = c1 * x * z + s * y
    out[..., 1, 0] = c1 * x * y + s * z
    out[..., 1, 1] = c + c1 * y * y
    out[..., 1, 2] = c1 * y * z - s * x
    out[..., 2, 0] = c1 * x * z - s * y
    out[..., 2, 1] = c1 * y * z + s * x
    out[..., 2, 2] = c + c1 * z * z
    return out


def matrix_to_rotvec(r: np.ndarray) -> np.ndarray:
    """The rotation vector (3,) of a rotation matrix (angle 0 to pi), also near pi."""
    r = np.asarray(r, dtype=np.float64)
    c = np.clip((np.trace(r) - 1.0) / 2.0, -1.0, 1.0)
    th = math.acos(c)
    if th < 1e-9:
        return np.zeros(3)
    w = np.array([r[2, 1] - r[1, 2], r[0, 2] - r[2, 0], r[1, 0] - r[0, 1]])
    if th < math.pi - 1e-4:
        return th * w / (2.0 * math.sin(th))
    b = (r + np.eye(3)) / 2.0
    i = int(np.argmax(np.diag(b)))
    axis = b[:, i] / math.sqrt(max(b[i, i], 1e-12))
    axis /= np.linalg.norm(axis)
    if w @ axis < 0:
        axis = -axis
    return th * axis


def angle_deg(r1: np.ndarray, r2: np.ndarray) -> float:
    """The angle of the rotation ``r1 r2^T`` (degrees)."""
    c = (np.trace(np.asarray(r1) @ np.asarray(r2).T) - 1.0) / 2.0
    return math.degrees(math.acos(float(np.clip(c, -1.0, 1.0))))


def _angles_deg(rs: np.ndarray, r: np.ndarray) -> np.ndarray:
    c = (np.einsum("kij,ij->k", rs, r) - 1.0) / 2.0
    return np.degrees(np.arccos(np.clip(c, -1.0, 1.0)))


def quat_to_matrix(q: np.ndarray) -> np.ndarray:
    q = np.asarray(q, dtype=np.float64)
    q = q / np.linalg.norm(q, axis=-1, keepdims=True)
    w, x, y, z = q[..., 0], q[..., 1], q[..., 2], q[..., 3]
    return np.stack(
        [
            np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)], -1),
            np.stack([2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)], -1),
            np.stack([2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)], -1),
        ],
        -2,
    )


def matrix_to_quat(r: np.ndarray) -> tuple[float, float, float, float]:
    """The unit quaternion (w, x, y, z) of a rotation matrix, with w >= 0."""
    v = matrix_to_rotvec(r)
    t = float(np.linalg.norm(v))
    if t < 1e-12:
        return (1.0, 0.0, 0.0, 0.0)
    a = v / t
    s = math.sin(t / 2.0)
    q = (math.cos(t / 2.0), float(a[0] * s), float(a[1] * s), float(a[2] * s))
    return q if q[0] >= 0.0 else tuple(-c for c in q)  # type: ignore[return-value]


@lru_cache(maxsize=4)
def so3_grid(n: int) -> np.ndarray:
    """``n`` rotations (n, 3, 3) that cover SO(3) uniformly: the super-Fibonacci spiral
    (M. Alexa, "Super-Fibonacci spirals", CVPR 2022)."""
    phi = math.sqrt(2.0)
    psi = 1.533751168755204288118041
    s = np.arange(n) + 0.5
    t = s / n
    r, rr = np.sqrt(t), np.sqrt(1.0 - t)
    a, b = 2.0 * np.pi * s / phi, 2.0 * np.pi * s / psi
    q = np.stack([r * np.sin(a), r * np.cos(a), rr * np.sin(b), rr * np.cos(b)], axis=1)
    return quat_to_matrix(q)


# ---------------------------------------------------------------- the pixels


@dataclass(frozen=True, slots=True, eq=False)
class Pixels:
    """The used pixels of one ball image: their normals (unit frame), their weight (the
    shade), their observed albedo, and their row and column in the crop."""

    n_unit: np.ndarray  # (N, 3)
    weight: np.ndarray  # (N,)
    albedo: np.ndarray  # (N,)
    rows: np.ndarray
    cols: np.ndarray
    r_px: float
    #: The share of the pixels inside ``rho_max`` x r that are saturated.
    saturated_share: float
    #: The RMS of the relative residual of the light fit on the pixels that are not marks.
    light_rms: float
    #: The step of the pixel grid (1: each pixel; 2: each second row and column).
    stride: int = 1


class NoPixels(ValueError):
    """The image gives no usable pixels; ``reason`` is the reason of ``ImageOrientation``."""

    def __init__(self, reason: str, text: str) -> None:
        super().__init__(text)
        self.reason = reason


def _sh2(n: np.ndarray) -> np.ndarray:
    """The 9 real spherical harmonics of degree 0 to 2 (without the constant factors)."""
    x, y, z = n[:, 0], n[:, 1], n[:, 2]
    return np.stack(
        [np.ones_like(x), x, y, z, x * y, x * z, y * z, x * x - y * y, 3.0 * z * z - 1.0], axis=1
    )


def image_pixels(
    image: np.ndarray,
    circle: tuple[float, float, float],
    model: CameraModel,
    r_unit_cam: np.ndarray,
    *,
    rho_max: float = 0.96,
    max_pixels: int = 3000,
    sphere: tuple[np.ndarray, float] | None = None,
    shade_min: float = 0.2,
    mark_ratio: float = 0.75,
    saturated_max: float = 0.05,
    radius_m: float = BALL_RADIUS_M,
) -> Pixels:
    """The pixels of a ball image (steps 1 and 2 of the module text). ``image``: the full frame
    (8 bits). ``sphere``: the line of sight and the cone half-angle of the circle
    (``geometry.sphere_from_circles``), if the caller has them. ``NoPixels`` if the image
    cannot give an orientation."""
    cx, cy, r = (float(v) for v in circle)
    if not (math.isfinite(cx) and math.isfinite(cy) and math.isfinite(r)) or r < 4.0:
        raise NoPixels("no_light", "The circle is not usable.")
    h, w = image.shape
    x0, x1 = max(0, int(math.floor(cx - r))), min(w, int(math.ceil(cx + r)) + 1)
    y0, y1 = max(0, int(math.floor(cy - r))), min(h, int(math.ceil(cy + r)) + 1)
    # A regular grid of approximately ``max_pixels`` pixels or fewer in the circle: the fine
    # level does not use more (``FINE_PIXELS``).
    area = math.pi * (rho_max * r) ** 2
    stride = max(1, int(math.ceil(math.sqrt(area / max_pixels))))
    rows, cols = np.mgrid[y0:y1:stride, x0:x1:stride]
    inside = (cols - cx) ** 2 + (rows - cy) ** 2 <= (rho_max * r) ** 2
    rr, cc = rows[inside], cols[inside]
    if rr.size < 30:
        raise NoPixels("no_light", "Too few pixels in the circle.")
    grey = image[rr, cc].astype(np.float64)
    sat = grey >= GREY_SATURATED
    saturated_share = float(np.mean(sat))
    if saturated_share > saturated_max:
        raise NoPixels("saturated", "The ball image is saturated.")
    if sphere is None:
        d, alpha = sphere_from_circles(model, np.array([cx]), np.array([cy]), np.array([r]))
        sphere = (d[0], float(alpha[0]))
    a = float(sphere[1])
    if not (math.isfinite(a) and a > 0.0) or not np.all(np.isfinite(sphere[0])):
        raise NoPixels("no_light", "The circle gives no sphere.")
    centre = np.asarray(sphere[0], dtype=np.float64) * (radius_m / math.sin(a))
    rx, ry, rz = rays_cam(model, cc.astype(np.float64), rr.astype(np.float64))
    ray = np.stack([rx, ry, rz], axis=1)
    b = ray @ centre
    disc = b * b - (centre @ centre - radius_m**2)
    hit = disc > 0.0
    s = b - np.sqrt(np.where(hit, disc, 0.0))
    p = ray * s[:, None]
    n_cam = (p - centre) / radius_m
    # The light (step 2): a robust fit of the spherical harmonics of degree 2.
    basis = _sh2(n_cam)
    ok = hit & ~sat
    bright = np.percentile(grey[ok], 95) if np.any(ok) else 0.0
    if bright < LIGHT_MIN_GREY:
        raise NoPixels("no_light", "The ball image is too dark.")
    use = ok & (grey > 0.15 * bright)
    coef = None
    for _ in range(LIGHT_ITERATIONS + 1):
        if int(np.sum(use)) < 30:
            raise NoPixels("no_light", "Too few lit pixels for the light fit.")
        coef = np.linalg.lstsq(basis[use], grey[use], rcond=None)[0]
        fit = basis @ coef
        use = ok & (fit > 0.15 * bright) & (grey > mark_ratio * fit)
    assert coef is not None
    shade = basis @ coef
    top = float(np.max(shade[ok])) if np.any(ok) else 0.0
    if not top > 0.0:
        raise NoPixels("no_light", "The light fit gives no lit pixel.")
    keep = ok & (shade >= shade_min * top)
    if int(np.sum(keep)) < 30:
        raise NoPixels("no_light", "Too few lit pixels.")
    rel = (grey[use] - shade[use]) / np.maximum(shade[use], 1e-9)
    light_rms = float(np.sqrt(np.mean(rel * rel))) if rel.size else float("nan")
    n_unit = n_cam[keep] @ np.asarray(r_unit_cam, dtype=np.float64).T
    weight = shade[keep] / top
    albedo = grey[keep] / shade[keep]
    return Pixels(
        n_unit,
        weight,
        albedo,
        rr[keep] - y0,
        cc[keep] - x0,
        r,
        saturated_share,
        light_rms,
        stride,
    )


# ---------------------------------------------------------------- the score


@dataclass(frozen=True, slots=True, eq=False)
class Level:
    """The pixels of one level: normals (float32), weights (sum 1), the centred observed
    albedo, its variance, and the mark field."""

    n_unit: np.ndarray
    w: np.ndarray
    oc: np.ndarray
    var_o: float
    field: MarkField


def _level(px: Pixels, field: MarkField, target: float) -> Level:
    """A level with approximately ``target`` pixels (a regular step of rows and columns). The
    observed albedo is not blurred: only the prediction is blurred (on the sphere)."""
    stride = max(1, int(math.sqrt(px.n_unit.shape[0] / max(target, 1.0))))
    sel = (px.rows % stride == 0) & (px.cols % stride == 0)
    if stride > 1 and int(np.sum(sel)) < 30:
        sel = np.ones_like(sel)
    n = px.n_unit[sel]
    wt = px.weight[sel]
    a = px.albedo[sel]
    w = wt / wt.sum()
    mean = float(w @ a)
    oc = w * (a - mean)
    var_o = float(w @ (a - mean) ** 2)
    return Level(n.astype(np.float32), w.astype(np.float32), oc.astype(np.float32), var_o, field)


def scores(level: Level, rs: np.ndarray) -> np.ndarray:
    """The score of each orientation ``rs`` (K, 3, 3): the weighted correlation of the observed
    albedo and ``1 - m``."""
    out = np.empty(rs.shape[0])
    npx = max(1, level.n_unit.shape[0])
    per = max(1, min(_CHUNK // npx, 32000))
    sub = max(1, _LOOKUP_BLOCK // npx)
    r32 = rs.astype(np.float32)
    nt = np.ascontiguousarray(level.n_unit.T)
    for k0 in range(0, rs.shape[0], per):
        k1 = min(rs.shape[0], k0 + per)
        # The direction in the ball frame: R^T n; component c is (R[:, :, c]) . n.
        r = r32[k0:k1]
        x = r[:, :, 0] @ nt
        y = r[:, :, 1] @ nt
        z = r[:, :, 2] @ nt
        m = np.empty_like(x)
        for j in range(0, k1 - k0, sub):
            b = slice(j, j + sub)
            m[b] = level.field.lookup_xyz(x[b], y[b], z[b])
        cov = m @ level.oc
        mm = m @ level.w
        var_m = (m * m) @ level.w - mm * mm
        out[k0:k1] = -cov / np.sqrt(np.maximum(var_m * level.var_o, 1e-18))
    return out


_AXES7 = np.concatenate([np.zeros((1, 3)), np.eye(3), -np.eye(3)])
_GRID27 = np.stack(np.meshgrid([-1.0, 0.0, 1.0], [-1.0, 0.0, 1.0], [-1.0, 0.0, 1.0]), -1).reshape(
    -1, 3
)


def refine(
    level: Level,
    starts: np.ndarray,
    step_deg: float,
    end_deg: float,
    max_iter: int = 14,
    stencil: np.ndarray = _GRID27,
) -> tuple[np.ndarray, np.ndarray]:
    """Pattern search for each start orientation (S, 3, 3): small rotations around the current
    orientation (left multiplication, unit frame) on the ``stencil``; the step halves when the
    centre is the best. Returns the orientations and their scores."""
    cur = np.array(starts, dtype=np.float64)
    step = np.full(cur.shape[0], math.radians(step_deg))
    best = scores(level, cur)
    end = math.radians(end_deg)
    for _ in range(max_iter):
        active = step >= end
        if not np.any(active):
            break
        idx = np.nonzero(active)[0]
        rot = rotvec_to_matrix(stencil[None, :, :] * step[idx, None, None])
        cand = rot @ cur[idx, None, :, :]
        sc = scores(level, cand.reshape(-1, 3, 3)).reshape(idx.size, stencil.shape[0])
        j = np.argmax(sc, axis=1)
        for a, i in enumerate(idx):
            if sc[a, j[a]] > best[i] + 1e-12:
                best[i] = sc[a, j[a]]
                cur[i] = cand[a, j[a]]
            else:
                step[i] *= 0.5
    u, _, vt = np.linalg.svd(cur)
    cur = u @ vt
    return cur, scores(level, cur)


def _quad_terms(d: np.ndarray) -> np.ndarray:
    x, y, z = d[:, 0], d[:, 1], d[:, 2]
    one = np.ones_like(x)
    return np.stack([one, x, y, z, x * x, y * y, z * z, x * y, x * z, y * z], axis=1)


def quad_fit(level: Level, r: np.ndarray, h_rad: float) -> tuple[float, np.ndarray, np.ndarray]:
    """The value, the gradient and the Hessian of the score at ``r`` (rotation vectors of the
    unit frame, left multiplication) from a quadratic fit on a 3 x 3 x 3 grid with the step
    ``h_rad``."""
    d = _GRID27 * h_rad
    f = scores(level, rotvec_to_matrix(d) @ r)
    c = np.linalg.lstsq(_quad_terms(d), f, rcond=None)[0]
    hess = np.array([[2 * c[4], c[7], c[8]], [c[7], 2 * c[5], c[9]], [c[8], c[9], 2 * c[6]]])
    return float(c[0]), c[1:4], hess


#: The ridge scan of the fine level: the half range and the step (degrees), and the step of
#: the fit of the curvature.
RIDGE_HALF_DEG = 20.0
RIDGE_STEP_DEG = 1.0
RIDGE_FIT_DEG = 1.0
#: The step (degrees) of the last quadratic fit (``polish``) and of the curvature for the
#: uncertainty.
POLISH_DEG = 0.3


def ridge_scan(level: Level, r: np.ndarray, sc: float) -> tuple[np.ndarray, float]:
    """A scan along the direction of the smallest curvature of the score (a ridge: one visible
    mark), then a short refinement. Kept only if the score is higher."""
    _, _, hess = quad_fit(level, r, math.radians(RIDGE_FIT_DEG))
    w, v = np.linalg.eigh(hess)
    e = v[:, int(np.argmax(w))]
    ts = np.radians(np.arange(-RIDGE_HALF_DEG, RIDGE_HALF_DEG + 1e-9, RIDGE_STEP_DEG))
    line = rotvec_to_matrix(ts[:, None] * e[None, :]) @ r
    ls = scores(level, line)
    j = int(np.argmax(ls))
    if ls[j] > sc + 1e-9:
        r2, s2 = refine(level, line[j : j + 1], RIDGE_STEP_DEG, 0.1, max_iter=20, stencil=_AXES7)
        if s2[0] > sc:
            return r2[0], float(s2[0])
    return r, sc


def polish(level: Level, r: np.ndarray, sc: float) -> tuple[np.ndarray, float, np.ndarray]:
    """The peak of a quadratic fit of the score near ``r`` (a Newton step). Returns the
    orientation, its score and the Hessian of the score (per radian squared)."""
    h = math.radians(POLISH_DEG)
    _, g, hess = quad_fit(level, r, h)
    w = np.linalg.eigvalsh(hess)
    if np.max(w) < 0.0:
        step = -np.linalg.solve(hess, g)
        if np.linalg.norm(step) <= 2.0 * h:
            r2 = rotvec_to_matrix(step) @ r
            s2 = float(scores(level, r2[None])[0])
            if s2 > sc:
                return r2, s2, hess
    return r, sc, hess


# ---------------------------------------------------------------- the searches


@dataclass(frozen=True, slots=True, eq=False)
class SearchResult:
    """The best orientation ``R_unit_ball``, its fine score and the Hessian of the score; the
    best other orientation more than ``SECOND_MIN_DEG`` away (a global search only)."""

    R_unit_ball: np.ndarray
    score: float
    hessian: np.ndarray
    second_score: float = float("nan")
    second_angle_deg: float = float("nan")


class Levels:
    """The levels of one ball image (made when they are first used)."""

    def __init__(self, px: Pixels, pattern: MarkPattern) -> None:
        self.px = px
        self.pattern = pattern
        self._cache: dict[float, Level] = {}

    def get(self, sigma: float) -> Level:
        lv = self._cache.get(sigma)
        if lv is None:
            if sigma == SIGMA_COARSE_DEG:
                target = COARSE_PIXELS
            elif sigma == SIGMA_FINE_DEG:
                target = FINE_PIXELS
            else:
                target = LEVEL_PIXELS_DEG / sigma
            lv = _level(self.px, mark_field(self.pattern, sigma), target)
            self._cache[sigma] = lv
        return lv


def _separated(rs: np.ndarray, sc: np.ndarray, count: int, sep_deg: float) -> list[int]:
    order = np.argsort(-sc)
    chosen: list[int] = []
    for i in order:
        if all(_angles_deg(rs[[i]], rs[j])[0] > sep_deg for j in chosen):
            chosen.append(int(i))
            if len(chosen) == count:
                break
    return chosen


def _finish(lv: Levels, cur: np.ndarray, step: float) -> tuple[np.ndarray, np.ndarray]:
    """The fine level for the orientations ``cur``: a pattern search from ``step`` degrees."""
    fine = lv.get(SIGMA_FINE_DEG)
    return refine(fine, cur, step, 0.1, max_iter=20, stencil=_AXES7)


def _last(
    lv: Levels, r: np.ndarray, sc: float, ridge: bool = True
) -> tuple[np.ndarray, float, np.ndarray]:
    fine = lv.get(SIGMA_FINE_DEG)
    if ridge:
        r, sc = ridge_scan(fine, r, sc)
    return polish(fine, r, sc)


def search_global(
    lv: Levels,
    *,
    grid_size: int = GRID_SIZE,
    keep: int = 12,
    starts: int = 4,
    around: np.ndarray | None = None,
    within_deg: float = 45.0,
) -> SearchResult:
    """The search of all orientations (step 5 of the module text). With ``around``: only the
    orientations of the grid less than ``within_deg`` from ``around`` (a search of a region,
    for example near the prediction of the spin model; ``second_score`` is then the best
    orientation of the region far from the result)."""
    coarse = lv.get(SIGMA_COARSE_DEG)
    grid = so3_grid(grid_size)
    if around is not None:
        grid = grid[_angles_deg(grid, np.asarray(around, dtype=np.float64)) <= within_deg]
        if grid.shape[0] == 0:
            grid = np.asarray(around, dtype=np.float64)[None]
    sc = scores(coarse, grid)
    cur0 = grid[_separated(grid, sc, keep, 12.0)]
    cur0, sc1 = refine(coarse, cur0, 0.6 * SIGMA_COARSE_DEG, SIGMA_COARSE_DEG / 4.0, max_iter=10)
    first = _separated(cur0, sc1, starts, 10.0)
    cur = cur0[first]
    step = SIGMA_COARSE_DEG / 2.0
    sc2 = sc1[first]
    for sig in SIGMA_LEVELS_DEG:
        cur, sc2 = refine(lv.get(sig), cur, step, sig / 4.0, max_iter=10)
        step = sig / 2.0
    order = [int(i) for i in np.argsort(-sc2)]
    top = cur[order[0]]
    far = [i for i in order if _angles_deg(top[None], cur[i])[0] > SECOND_MIN_DEG]
    near = [i for i in order[1:] if i not in far][:1]
    picked = cur[[order[0], *near, *far[:1]]]
    if not far:
        # All the starts are near the best: the best far orientation of the coarse level, at
        # the middle levels.
        away = [i for i in np.argsort(-sc1) if _angles_deg(top[None], cur0[i])[0] > SECOND_MIN_DEG]
        if away:
            extra = cur0[[int(away[0])]]
            st = SIGMA_COARSE_DEG / 2.0
            for sig in SIGMA_LEVELS_DEG:
                extra, _ = refine(lv.get(sig), extra, st, sig / 4.0, max_iter=10)
                st = sig / 2.0
            picked = np.concatenate([picked, extra])
    fr, fsc = _finish(lv, picked, step)
    b = int(np.argmax(fsc))
    best, bsc, hess = _last(lv, fr[b], float(fsc[b]))
    ang = _angles_deg(fr, best)
    others = [i for i in range(fr.shape[0]) if ang[i] > SECOND_MIN_DEG]
    second, second_ang = float("nan"), float("nan")
    if others:
        k = max(others, key=lambda i: fsc[i])
        second, second_ang = float(fsc[k]), float(ang[k])
    return SearchResult(best, bsc, hess, second, second_ang)


def search_local(lv: Levels, start: np.ndarray, *, from_sigma: float = 4.0) -> SearchResult:
    """The refinement of one start orientation (step 5 of the module text): the middle levels
    from ``from_sigma``, then the fine level."""
    cur = np.asarray(start, dtype=np.float64)[None]
    step = from_sigma / 2.0
    if from_sigma >= SIGMA_COARSE_DEG:
        cur, _ = refine(lv.get(SIGMA_COARSE_DEG), cur, 0.6 * SIGMA_COARSE_DEG, 2.0, max_iter=10)
        step = SIGMA_COARSE_DEG / 2.0
    for sig in SIGMA_LEVELS_DEG:
        if sig > from_sigma:
            continue
        cur, _ = refine(lv.get(sig), cur, step, sig / 4.0, max_iter=10)
        step = sig / 2.0
    fr, fsc = _finish(lv, cur, step)
    # No ridge scan: the start of a local search comes from images with more marks in view.
    best, bsc, hess = _last(lv, fr[0], float(fsc[0]), ridge=False)
    return SearchResult(best, bsc, hess)


# ---------------------------------------------------------------- the marks in view


def marks_in_view(px: Pixels, pattern: MarkPattern, r_unit_ball: np.ndarray, min_px: int) -> int:
    """The number of marks of the pattern that cover ``min_px`` image pixels or more of the
    used pixels at the orientation ``r_unit_ball`` (a used pixel of the grid with the step
    ``stride`` counts as ``stride^2`` image pixels)."""
    n_ball = px.n_unit @ np.asarray(r_unit_ball, dtype=np.float64)
    min_px = max(1, int(math.ceil(min_px / (px.stride * px.stride))))
    count = 0
    if pattern.dot_directions:
        d = np.asarray(pattern.dot_directions, dtype=np.float64)
        cos_max = np.cos(np.asarray(pattern.dot_radii_m) / BALL_RADIUS_M)
        on = n_ball @ d.T >= cos_max
        count += int(np.sum(np.sum(on, axis=0) >= min_px))
    if pattern.band_normals:
        nb = np.asarray(pattern.band_normals, dtype=np.float64)
        sin_max = np.sin(np.asarray(pattern.band_half_widths_m) / BALL_RADIUS_M)
        on = np.abs(n_ball @ nb.T) <= sin_max
        count += int(np.sum(np.sum(on, axis=0) >= min_px))
    return count


__all__ = [
    "Levels",
    "NoPixels",
    "Pixels",
    "SearchResult",
    "angle_deg",
    "image_pixels",
    "marks_in_view",
    "matrix_to_quat",
    "matrix_to_rotvec",
    "quat_to_matrix",
    "rotvec_to_matrix",
    "scores",
    "search_global",
    "search_local",
    "so3_grid",
]
