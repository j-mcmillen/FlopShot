"""The orientation of a marked ball in one image crop (marking pattern study, issue #102).

This is a measurement script for the comparison of the patterns, not the orientation code of
the analysis (issue #103). Method: render and compare, with a search of all orientations.

1. **Geometry of the pixels.** The circle of the ball image gives the line of sight to the
   centre of the ball and its distance (``flopshot.analysis.geometry.sphere_from_circles``,
   exact also with the lens distortion; the distance is ``R / sin(alpha)``). The ray of each
   pixel of the crop that is less than ``RHO_MAX`` x r from the circle centre hits this
   sphere at a point with the normal ``n_unit``.
2. **Light model.** Lambert light and the inverse square from the strobe (a point source at
   a known position: the design of the enclosure). The shade of a pixel is
   ``max(0, n . l) / d^2``. Only the pixels with a shade of ``SHADE_MIN`` x the largest shade
   or more are used: the edge away from the strobe is dark and gives no marks.
3. **Observed albedo.** ``a = (grey level - black level) / shade``. The gain is not known and
   is not necessary (the score is a correlation).
4. **Predicted marks.** For an orientation ``R`` (``R_unit_ball``) the direction of a pixel in
   the ball frame is ``n_ball = R^T n_unit``. The mark field ``m(n_ball)`` is the share of a
   small cap around ``n_ball`` that is on a mark: ``BallPattern.marked()`` evaluated at
   jittered directions (Gaussian, standard deviation ``sigma``) and kept in a table of the
   sphere (a cube map, bilinear interpolation). Thus the method uses the pattern only
   through ``BallPattern.marked()``: it works for each kind of pattern (dots, lines, a logo).
5. **Score.** The weighted correlation of the observed albedo and ``1 - m`` (weight: the
   shade, approximately the inverse of the noise variance of the albedo). 1 is a perfect
   match. The score does not use the albedo of the marks: the same method for each ink.
6. **Search.** A coarse level (``sigma`` = 8 degrees, ``COARSE_PIXELS`` pixels) evaluates
   ``N_COARSE`` (16384) orientations that cover SO(3) uniformly (super-Fibonacci spiral,
   Alexa 2022; the nearest grid orientation is 4.8 degrees (median) and 7.3 degrees (largest
   of 300 random orientations) from an orientation; with 4096 orientations small dots were
   missed). Then a funnel: the best ``N_KEEP`` (32) grid orientations that are more than
   12 degrees apart are refined at the coarse level; the best ``N_START`` (8) of them, more
   than 10 degrees apart, at ``sigma`` = 4 and 2 degrees; at the fine level
   (``SIGMA_FINE_DEG``, all pixels) the best 3 (more than 4 degrees apart) and the best one
   more than 20 degrees from the best. The
   refinement is a pattern search: small rotations on a 3 x 3 x 3 grid (the fine level: the
   6 axis directions), the step halves when the centre is the best. In the blurred levels
   only the prediction is blurred (on the sphere); the observed albedo is taken every few
   pixels with a small blur against aliasing (a blur of the image does not agree with a blur
   on the sphere near the edge and moves the optimum).
7. **Ridge scan.** One visible great circle (or one visible dot) leaves a ridge: a rotation
   about its normal changes the score very little, and the true orientation can be a narrow
   peak on the ridge (a small part of a second mark near the edge). For the 2 best
   orientations and the best far one: a quadratic fit of the score on 27 small rotations
   gives the direction of the smallest curvature; a scan of +-30 degrees in steps of 0.5
   degree along it, then a short refinement. Last, for the same orientations, the peak of a
   quadratic fit of the score on 27 rotations of ``POLISH_DEG`` (a Newton step): the pattern
   search alone stops on a lattice of approximately 0.1 degree (that limit was approximately
   one third of the median error of the first version).
8. **Output.** The best orientation and its fine score, and the best of the other refined
   orientations that is more than ``SECOND_MIN_DEG`` (20 degrees) from it, with its score.
   A score of the second near the best shows a symmetry of the pattern or a false match.

The measurement does not get the true orientation (not as a start, not as a limit). It gets
the circle (the runner can add a circle error), the camera model, the strobe position and the
nominal pattern.

Limits of the method (not of a pattern): the light model has no motion blur and no lens blur
(the fine level predicts the marks with ``SIGMA_FINE_DEG`` of blur on the sphere, the same for
all pixels; near the edge the true blur is larger in the radial direction); the coarse grid
can miss the basin of the true orientation for a pattern with few and small visible marks
(then a gross error; the runner finds these cases with ``score_at`` at the true orientation);
the shade model is the light model of the renderer (a point strobe, Lambert), thus the
synthetic images agree with it exactly: on real images the errors are larger. The method is
the same for dots and for bands (no detector of one mark shape).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np

from flopshot.analysis import geometry as analysis_geometry
from flopshot.synth.camera import Cam, StereoRig
from flopshot.synth.constants import BALL_RADIUS_M
from flopshot.synth.objects.marked import BallPattern

#: The pixels used: less than this part of the radius from the circle centre.
RHO_MAX = 0.96
#: The pixels used: a shade of this part of the largest shade or more.
SHADE_MIN = 0.2
#: The orientations of the coarse search (super-Fibonacci spiral on SO(3)).
N_COARSE = 16384
#: The funnel of the search: the best ``N_KEEP`` orientations of the coarse grid (more than
#: ``KEEP_SEPARATION_DEG`` apart) are refined at the coarse level; the best ``N_START`` of
#: them (more than ``START_SEPARATION_DEG`` apart) at the middle levels; ``N_FINE`` at the
#: fine level (``N_FINE - 1`` more than ``FINE_SEPARATION_DEG`` apart and the best one more
#: than ``SECOND_MIN_DEG`` from the best).
N_KEEP = 32
KEEP_SEPARATION_DEG = 12.0
N_START = 8
START_SEPARATION_DEG = 10.0
N_FINE = 4
FINE_SEPARATION_DEG = 4.0
#: The second-best orientation must be more than this from the best (degrees).
SECOND_MIN_DEG = 20.0
#: The blur of the marks on the sphere at each level (degrees). The last is the fine level.
SIGMA_COARSE_DEG = 8.0
SIGMA_LEVELS_DEG = (4.0, 2.0)
SIGMA_FINE_DEG = 0.6
#: The jittered directions for the mark field of one table cell.
_JITTER = 48
_CHUNK = 1 << 18


# ----------------------------------------------------------------- rotations


def rotvec_to_matrix(v: np.ndarray) -> np.ndarray:
    """Rotation matrices (..., 3, 3) from rotation vectors (..., 3) (Rodrigues)."""
    v = np.asarray(v, dtype=np.float64)
    t = np.linalg.norm(v, axis=-1)
    k = v / np.maximum(t, 1e-12)[..., None]
    th = t[..., None, None]
    kx, ky, kz = k[..., 0], k[..., 1], k[..., 2]
    z = np.zeros_like(kx)
    km = np.stack(
        [np.stack([z, -kz, ky], -1), np.stack([kz, z, -kx], -1), np.stack([-ky, kx, z], -1)],
        -2,
    )
    eye = np.broadcast_to(np.eye(3), km.shape)
    return eye + np.sin(th) * km + (1.0 - np.cos(th)) * (km @ km)


def matrix_to_rotvec(r: np.ndarray) -> np.ndarray:
    """The rotation vector (3,) of a rotation matrix (angle 0 to pi), also near pi."""
    r = np.asarray(r, dtype=np.float64)
    c = np.clip((np.trace(r) - 1.0) / 2.0, -1.0, 1.0)
    th = math.acos(c)
    if th < 1e-9:
        return np.zeros(3)
    if th < math.pi - 1e-4:
        w = np.array([r[2, 1] - r[1, 2], r[0, 2] - r[2, 0], r[1, 0] - r[0, 1]])
        return th * w / (2.0 * math.sin(th))
    # Near pi: the axis from the symmetric part.
    b = (r + np.eye(3)) / 2.0
    i = int(np.argmax(np.diag(b)))
    axis = b[:, i] / math.sqrt(max(b[i, i], 1e-12))
    axis /= np.linalg.norm(axis)
    w = np.array([r[2, 1] - r[1, 2], r[0, 2] - r[2, 0], r[1, 0] - r[0, 1]])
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


def random_rotation(rng: np.random.Generator) -> np.ndarray:
    """A rotation that is uniform on SO(3) (a uniform unit quaternion)."""
    return quat_to_matrix(rng.normal(size=4))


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


# ----------------------------------------------------------------- mark field


_OTHER = np.array([[1, 2], [0, 2], [0, 1]])


@dataclass(frozen=True, slots=True, eq=False)
class MarkField:
    """The share of a cap on a mark, in a cube map of the ball frame: ``table[f, i, j]`` with
    the face ``f = 2 a + (0 if the component a is positive else 1)`` of the largest component
    ``a`` of the direction, and ``u``, ``v`` the two other components (in the order x, y, z)
    divided by the largest one, from -1 to 1 in ``n`` cells (bilinear interpolation, the
    values at the edge of a face are held)."""

    table: np.ndarray  # (6, n, n)

    def lookup(self, d: np.ndarray) -> np.ndarray:
        """The field at unit directions ``d`` (..., 3) of the ball frame."""
        n = self.table.shape[1]
        shape = d.shape[:-1]
        d = d.reshape(-1, 3)
        x, y, z = d[:, 0], d[:, 1], d[:, 2]
        ax, ay, az = np.abs(x), np.abs(y), np.abs(z)
        is_x = (ax >= ay) & (ax >= az)
        is_y = ~is_x & (ay >= az)
        a = np.where(is_x, 0, np.where(is_y, 1, 2))
        major = np.where(is_x, x, np.where(is_y, y, z))
        face = 2 * a + (major < 0)
        inv = 1.0 / np.abs(major)
        u = np.where(is_x, y, x) * inv
        v = np.where(a == 2, y, z) * inv
        fu = np.clip((u + 1.0) * (0.5 * n) - 0.5, 0.0, n - 1.000001)
        fv = np.clip((v + 1.0) * (0.5 * n) - 0.5, 0.0, n - 1.000001)
        i0 = fu.astype(np.int64)
        j0 = fv.astype(np.int64)
        du = fu - i0
        dv = fv - j0
        t = self.table.reshape(-1)
        base = face * (n * n) + i0 * n + j0
        out = (t[base] * (1.0 - dv) + t[base + 1] * dv) * (1.0 - du)
        out += (t[base + n] * (1.0 - dv) + t[base + n + 1] * dv) * du
        return out.reshape(shape)


def _cube_directions(n: int) -> np.ndarray:
    """The unit directions (6, n, n, 3) of the cells of the cube map."""
    c = (np.arange(n) + 0.5) / n * 2.0 - 1.0
    uu, vv = np.meshgrid(c, c, indexing="ij")
    out = np.empty((6, n, n, 3))
    for a in range(3):
        for s in (0, 1):
            d = np.empty((n, n, 3))
            d[..., a] = 1.0 if s == 0 else -1.0
            d[..., _OTHER[a, 0]] = uu
            d[..., _OTHER[a, 1]] = vv
            out[2 * a + s] = d / np.linalg.norm(d, axis=-1, keepdims=True)
    return out


def _jitter_offsets(sigma_rad: float, count: int) -> np.ndarray:
    """Fixed 2D offsets (count, 2) in the tangent plane: a Gaussian with ``sigma_rad``."""
    rng = np.random.default_rng(1022)
    return rng.normal(0.0, sigma_rad, size=(count, 2))


@lru_cache(maxsize=64)
def mark_field(
    pattern: BallPattern, sigma_deg: float, radius_m: float = BALL_RADIUS_M
) -> MarkField:
    """The mark field of ``pattern`` with the blur ``sigma_deg`` on the sphere (cached)."""
    sig = math.radians(sigma_deg)
    step = math.radians(max(0.25, sigma_deg / 4.0))
    n = int(math.ceil((math.pi / 2.0) / step))
    g = _cube_directions(n).reshape(-1, 3)
    helper = np.where(np.abs(g[:, 0:1]) < 0.9, [[1.0, 0.0, 0.0]], [[0.0, 1.0, 0.0]])
    e1 = np.cross(g, helper)
    e1 /= np.linalg.norm(e1, axis=1, keepdims=True)
    e2 = np.cross(g, e1)
    offs = _jitter_offsets(sig, _JITTER)
    acc = np.zeros(g.shape[0])
    per = max(1, _CHUNK // _JITTER)
    for c0 in range(0, g.shape[0], per):
        c1 = min(g.shape[0], c0 + per)
        d = (
            g[c0:c1, None, :]
            + offs[None, :, 0:1] * e1[c0:c1, None, :]
            + offs[None, :, 1:2] * e2[c0:c1, None, :]
        )
        d /= np.linalg.norm(d, axis=-1, keepdims=True)
        m = pattern.marked(d.reshape(-1, 3), radius_m).reshape(c1 - c0, _JITTER)
        acc[c0:c1] = m.mean(axis=1)
    return MarkField(acc.reshape(6, n, n))


# ----------------------------------------------------------------- the image


@dataclass(frozen=True, slots=True, eq=False)
class Pixels:
    """The used pixels of one crop: their normals (unit frame), their weight and their observed
    albedo (no blur), and the image values for the blurred levels."""

    n_unit: np.ndarray  # (N, 3)
    weight: np.ndarray  # (N,)
    albedo: np.ndarray  # (N,)
    rows: np.ndarray
    cols: np.ndarray
    r_px: float
    # Full crop maps for the blur of the coarse levels.
    albedo_map: np.ndarray
    weight_map: np.ndarray


def ball_centre_unit(
    rig: StereoRig, cam: Cam, x_px: float, y_px: float, r_px: float, radius_m: float
) -> np.ndarray:
    """The centre of the ball in the unit frame from its circle (vision-design.md 8.3 step 1)."""
    d, alpha = analysis_geometry.sphere_from_circles(rig.model(cam), x_px, y_px, r_px)
    dist = radius_m / math.sin(float(alpha[0]))
    r_uc, t_uc = rig.pose(cam)
    return t_uc + r_uc @ (d[0] * dist)


def image_pixels(
    image: np.ndarray,
    x0: int,
    y0: int,
    circle: tuple[float, float, float],
    rig: StereoRig,
    cam: Cam,
    strobe_unit_m: np.ndarray,
    radius_m: float = BALL_RADIUS_M,
) -> Pixels:
    cx, cy, r = circle
    h, w = image.shape
    rows, cols = np.mgrid[0:h, 0:w]
    xs, ys = cols + x0, rows + y0
    inside = (xs - cx) ** 2 + (ys - cy) ** 2 <= (RHO_MAX * r) ** 2
    rr, cc = rows[inside], cols[inside]
    centre = ball_centre_unit(rig, cam, cx, cy, r, radius_m)
    origin = rig.pose(cam)[1]
    d = rig.rays_unit(cam, (cc + x0).astype(np.float64), (rr + y0).astype(np.float64))
    oc = origin - centre
    b = d @ oc
    disc = b * b - (oc @ oc - radius_m**2)
    hit = disc > 0.0
    s = -b - np.sqrt(np.where(hit, disc, 0.0))
    p = origin + d * s[:, None]
    n = (p - centre) / radius_m
    to_l = np.asarray(strobe_unit_m, dtype=np.float64) - p
    d2 = np.einsum("ij,ij->i", to_l, to_l)
    shade = np.maximum(np.einsum("ij,ij->i", n, to_l), 0.0) / (d2 * np.sqrt(d2))
    shade = np.where(hit, shade, 0.0)
    if not np.any(shade > 0):
        raise ValueError("no lit pixel in the circle")
    ok = shade >= SHADE_MIN * shade.max()
    shade = shade / shade.max()
    val = image[rr, cc].astype(np.float64) - float(rig.sensor(cam).black_level_dn)
    alb = np.zeros_like(shade)
    alb[ok] = val[ok] / shade[ok]
    a_map = np.zeros((h, w))
    w_map = np.zeros((h, w))
    a_map[rr[ok], cc[ok]] = alb[ok]
    w_map[rr[ok], cc[ok]] = shade[ok]
    return Pixels(n[ok], shade[ok], alb[ok], rr[ok], cc[ok], float(r), a_map, w_map)


@dataclass(frozen=True, slots=True, eq=False)
class Level:
    """The pixels of one level: normals, weights (sum 1) and the centred observed albedo."""

    n_unit: np.ndarray
    w: np.ndarray
    oc: np.ndarray  # w x (albedo - weighted mean)
    var_o: float
    field: MarkField


#: The pixels of a blurred level: approximately ``LEVEL_PIXELS_DEG / sigma`` pixels (a regular
#: step); the observed albedo of that level has a Gaussian blur of ``OBS_BLUR_PER_STRIDE x
#: step`` pixels.
LEVEL_PIXELS_DEG = 4000.0
#: The pixels of the coarse level (the grid of SO(3) and its first refinement).
COARSE_PIXELS = 250.0
OBS_BLUR_PER_STRIDE = 0.5


def _level(
    px: Pixels, field: MarkField, sigma_deg: float, fine: bool, target: float | None = None
) -> Level:
    if fine:
        n, wt, a = px.n_unit, px.weight, px.albedo
    else:
        # Only the prediction has the blur ``sigma`` (on the sphere). The observed albedo gets
        # only a small blur against the aliasing of the pixel step: a blur of the image does
        # not agree with a blur on the sphere near the edge and moves the optimum.
        if target is None:
            target = LEVEL_PIXELS_DEG / sigma_deg
        stride = max(1, int(math.sqrt(px.n_unit.shape[0] / target)))
        b_px = OBS_BLUR_PER_STRIDE * stride
        aw = cv2.GaussianBlur(px.albedo_map * px.weight_map, (0, 0), b_px)
        ww = cv2.GaussianBlur(px.weight_map, (0, 0), b_px)
        sel = (px.rows % stride == 0) & (px.cols % stride == 0)
        r, c = px.rows[sel], px.cols[sel]
        n = px.n_unit[sel]
        wt = px.weight[sel]
        a = aw[r, c] / np.maximum(ww[r, c], 1e-12)
    w = wt / wt.sum()
    mean = float(w @ a)
    oc = w * (a - mean)
    var_o = float(w @ (a - mean) ** 2)
    return Level(n, w, oc, var_o, field)


def scores(level: Level, rs: np.ndarray) -> np.ndarray:
    """The score of each orientation ``rs`` (K, 3, 3): the weighted correlation of the observed
    albedo and ``1 - m``."""
    out = np.empty(rs.shape[0])
    per = max(1, _CHUNK // max(1, level.n_unit.shape[0]))
    for k0 in range(0, rs.shape[0], per):
        k1 = min(rs.shape[0], k0 + per)
        nb = np.matmul(level.n_unit[None, :, :], rs[k0:k1])
        m = level.field.lookup(nb)
        cov = m @ level.oc
        mm = m @ level.w
        var_m = (m * m) @ level.w - mm * mm
        out[k0:k1] = -cov / np.sqrt(np.maximum(var_m * level.var_o, 1e-18))
    return out


_AXES7 = np.concatenate([np.zeros((1, 3)), np.eye(3), -np.eye(3)])
FINE_ITER = 20
FINE_GROW = 1.0
_GRID27 = np.stack(np.meshgrid([-1.0, 0.0, 1.0], [-1.0, 0.0, 1.0], [-1.0, 0.0, 1.0]), -1).reshape(
    -1, 3
)
FINE_STENCIL = _AXES7


def refine(
    level: Level,
    starts: np.ndarray,
    step_deg: float,
    end_deg: float,
    max_iter: int = 14,
    stencil: np.ndarray = _GRID27,
    grow: float = 1.0,
) -> tuple[np.ndarray, np.ndarray]:
    """Pattern search for each start orientation (S, 3, 3): small rotations around the
    current orientation (left multiplication, unit frame) on the ``stencil`` (27 points: a
    3 x 3 x 3 grid; 7 points: the centre and the 6 axis directions); the step halves when the
    centre is the best. Returns the orientations and their scores."""
    cur = np.array(starts, dtype=np.float64)
    s = cur.shape[0]
    step = np.full(s, math.radians(step_deg))
    best = scores(level, cur)
    end = math.radians(end_deg)
    for _ in range(max_iter):
        active = step >= end
        if not np.any(active):
            break
        idx = np.nonzero(active)[0]
        rot = rotvec_to_matrix(stencil[None, :, :] * step[idx, None, None])  # (A, P, 3, 3)
        cand = rot @ cur[idx, None, :, :]
        sc = scores(level, cand.reshape(-1, 3, 3)).reshape(idx.size, stencil.shape[0])
        j = np.argmax(sc, axis=1)
        for a, i in enumerate(idx):
            if sc[a, j[a]] > best[i] + 1e-12:
                best[i] = sc[a, j[a]]
                cur[i] = cand[a, j[a]]
                step[i] *= grow
            else:
                step[i] *= 0.5
    # Keep the matrices orthonormal.
    u, _, vt = np.linalg.svd(cur)
    cur = u @ vt
    return cur, scores(level, cur)


#: The ridge scan of the fine level: the half range and the step (degrees), and the step of
#: the fit of the curvature.
RIDGE_HALF_DEG = 30.0
RIDGE_STEP_DEG = 0.5
RIDGE_FIT_DEG = 1.0


def _quad_terms(d: np.ndarray) -> np.ndarray:
    x, y, z = d[:, 0], d[:, 1], d[:, 2]
    one = np.ones_like(x)
    return np.stack([one, x, y, z, x * x, y * y, z * z, x * y, x * z, y * z], axis=1)


def ridge_scan(
    level: Level, rs: np.ndarray, sc: np.ndarray, which: list[int] | None = None
) -> tuple[np.ndarray, np.ndarray]:
    """For each orientation: a scan along the direction of the smallest curvature of the score
    (a ridge: for example a rotation about the normal of the only visible great circle, or
    about one visible dot), then a short refinement. The curvature comes from a quadratic
    fit of the score on the 27 points of a 3 x 3 x 3 grid (``RIDGE_FIT_DEG``). This finds a
    narrow peak on a flat ridge that the pattern search does not find."""
    rs = rs.copy()
    sc = sc.copy()
    h = math.radians(RIDGE_FIT_DEG)
    a = _quad_terms(_GRID27)
    ts = np.radians(np.arange(-RIDGE_HALF_DEG, RIDGE_HALF_DEG + 1e-9, RIDGE_STEP_DEG))
    for i in range(rs.shape[0]) if which is None else which:
        cand = rotvec_to_matrix(_GRID27 * h) @ rs[i]
        f = scores(level, cand)
        coef = np.linalg.lstsq(a, f, rcond=None)[0]
        hess = np.array(
            [
                [2 * coef[4], coef[7], coef[8]],
                [coef[7], 2 * coef[5], coef[9]],
                [coef[8], coef[9], 2 * coef[6]],
            ]
        )
        w, v = np.linalg.eigh(hess)
        e = v[:, int(np.argmax(w))]  # the least negative curvature: along the ridge
        line = rotvec_to_matrix(ts[:, None] * e[None, :]) @ rs[i]
        ls = scores(level, line)
        j = int(np.argmax(ls))
        if ls[j] > sc[i] + 1e-9:
            r2, s2 = refine(level, line[j : j + 1], RIDGE_STEP_DEG, 0.1, stencil=_AXES7)
            if s2[0] > sc[i]:
                rs[i], sc[i] = r2[0], s2[0]
    return rs, sc


#: The step (degrees) of the last quadratic fit (``polish``).
POLISH_DEG = 0.15


def _quad_fit(level: Level, r: np.ndarray, h_rad: float) -> tuple[np.ndarray, np.ndarray]:
    """The gradient and the Hessian of the score at ``r`` (rotation vectors of the unit frame,
    left multiplication) from a quadratic fit on a 3 x 3 x 3 grid with the step ``h_rad``."""
    d = _GRID27 * h_rad
    f = scores(level, rotvec_to_matrix(d) @ r)
    c = np.linalg.lstsq(_quad_terms(d), f, rcond=None)[0]
    grad = c[1:4]
    hess = np.array([[2 * c[4], c[7], c[8]], [c[7], 2 * c[5], c[9]], [c[8], c[9], 2 * c[6]]])
    return grad, hess


def polish(level: Level, rs: np.ndarray, sc: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The peak of a quadratic fit of the score near each orientation (a Newton step; finer
    than the last step of the pattern search). Kept only if the score is higher."""
    rs = rs.copy()
    sc = sc.copy()
    h = math.radians(POLISH_DEG)
    for i in range(rs.shape[0]):
        g, hess = _quad_fit(level, rs[i], h)
        w = np.linalg.eigvalsh(hess)
        if np.max(w) >= 0.0:
            continue
        step = -np.linalg.solve(hess, g)
        if np.linalg.norm(step) > 2.0 * h:
            continue
        r2 = rotvec_to_matrix(step) @ rs[i]
        s2 = float(scores(level, r2[None])[0])
        if s2 > sc[i]:
            rs[i], sc[i] = r2, s2
    return rs, sc


@dataclass(frozen=True, slots=True)
class OrientResult:
    """``R_unit_ball`` and its score; the best other orientation (more than
    ``SECOND_MIN_DEG`` from the best) and its score and its angle from the best."""

    R_unit_ball: np.ndarray
    score: float
    second_R: np.ndarray | None
    second_score: float
    second_angle_deg: float
    n_pixels: int


def _starts(rs: np.ndarray, sc: np.ndarray, count: int, sep_deg: float) -> list[int]:
    order = np.argsort(-sc)
    chosen: list[int] = []
    for i in order:
        if all(_angles_deg(rs[[i]], rs[j])[0] > sep_deg for j in chosen):
            chosen.append(int(i))
            if len(chosen) == count:
                break
    return chosen


def orient(
    image: np.ndarray,
    x0: int,
    y0: int,
    circle: tuple[float, float, float],
    rig: StereoRig,
    cam: Cam,
    strobe_unit_m: np.ndarray,
    pattern: BallPattern,
    *,
    radius_m: float = BALL_RADIUS_M,
    n_coarse: int = N_COARSE,
    n_keep: int = N_KEEP,
    n_start: int = N_START,
    n_fine: int = N_FINE,
) -> OrientResult:
    """Measure ``R_unit_ball`` of one ball image (see the module text).

    ``image``: the 8-bit crop; its pixel ``(row, col)`` is the image pixel ``(y0 + row, x0 +
    col)``. ``circle``: ``(x, y, r)`` of the ball image in image pixels (the detector circle).
    ``strobe_unit_m``: the position of the strobe (unit frame). ``pattern``: the nominal
    pattern (only ``pattern.marked()`` is used)."""
    px = image_pixels(image, x0, y0, circle, rig, cam, strobe_unit_m, radius_m)

    def level(sig: float) -> Level:
        return _level(px, mark_field(pattern, sig, radius_m=radius_m), sig, False)

    def keep(rs: np.ndarray, sc: np.ndarray, count: int, sep: float) -> np.ndarray:
        return rs[_starts(rs, sc, count, sep)]

    coarse = _level(
        px,
        mark_field(pattern, SIGMA_COARSE_DEG, radius_m=radius_m),
        SIGMA_COARSE_DEG,
        False,
        COARSE_PIXELS,
    )
    grid = so3_grid(n_coarse)
    sc = scores(coarse, grid)
    cur = keep(grid, sc, n_keep, KEEP_SEPARATION_DEG)
    cur, sc1 = refine(coarse, cur, 0.6 * SIGMA_COARSE_DEG, SIGMA_COARSE_DEG / 4.0)
    cur = keep(cur, sc1, n_start, START_SEPARATION_DEG)
    step = SIGMA_COARSE_DEG / 2.0
    for sig in SIGMA_LEVELS_DEG:
        cur, sc2 = refine(level(sig), cur, step, sig / 4.0)
        step = sig / 2.0
    # The fine level: the best ``n_fine - 1`` (more than ``FINE_SEPARATION_DEG`` apart: two
    # near basins can change their order at the fine level) and the best orientation that is
    # more than ``SECOND_MIN_DEG`` from the best (for the second-best result).
    near = _starts(cur, sc2, n_fine - 1, FINE_SEPARATION_DEG)
    top = cur[near[0]]
    far_idx = [
        int(i) for i in np.argsort(-sc2) if _angles_deg(top[None], cur[i])[0] > SECOND_MIN_DEG
    ]
    cur = cur[near + far_idx[:1]]
    fine = _level(px, mark_field(pattern, SIGMA_FINE_DEG, radius_m=radius_m), SIGMA_FINE_DEG, True)
    cur, fsc = refine(
        fine, cur, step, 0.1, max_iter=FINE_ITER, stencil=FINE_STENCIL, grow=FINE_GROW
    )
    # The ridge scan for the 2 best orientations and the best one far from the best.
    order = [int(i) for i in np.argsort(-fsc)]
    far0 = [i for i in order if _angles_deg(cur[order[0]][None], cur[i])[0] > SECOND_MIN_DEG]
    which = sorted(set(order[:2] + far0[:1]))
    cur, fsc = ridge_scan(fine, cur, fsc, which)
    pc, ps = polish(fine, cur[which], fsc[which])
    cur[which], fsc[which] = pc, ps
    b = int(np.argmax(fsc))
    best_r = cur[b]
    ang = _angles_deg(cur, best_r)
    far = np.nonzero(ang > SECOND_MIN_DEG)[0]
    if far.size == 0:
        # All the starts went to the same orientation: refine the best coarse orientation that
        # is far from it.
        far_grid = np.nonzero(_angles_deg(grid, best_r) > SECOND_MIN_DEG + 5.0)[0]
        j = far_grid[int(np.argmax(sc[far_grid]))]
        r2 = grid[[j]]
        r2, _ = refine(coarse, r2, 0.6 * SIGMA_COARSE_DEG, SIGMA_COARSE_DEG / 4.0)
        st = SIGMA_COARSE_DEG / 2.0
        for sig in SIGMA_LEVELS_DEG:
            r2, _ = refine(level(sig), r2, st, sig / 4.0)
            st = sig / 2.0
        r2, s2 = refine(fine, r2, st, 0.1, max_iter=FINE_ITER, stencil=FINE_STENCIL, grow=FINE_GROW)
        cur = np.concatenate([cur, r2])
        fsc = np.concatenate([fsc, s2])
        ang = _angles_deg(cur, best_r)
        far = np.nonzero(ang > SECOND_MIN_DEG)[0]
    if far.size:
        k = far[int(np.argmax(fsc[far]))]
        second, s_score, s_ang = cur[k], float(fsc[k]), float(ang[k])
    else:
        second, s_score, s_ang = None, float("nan"), float("nan")
    return OrientResult(best_r, float(fsc[b]), second, s_score, s_ang, int(px.n_unit.shape[0]))


def score_at(
    image: np.ndarray,
    x0: int,
    y0: int,
    circle: tuple[float, float, float],
    rig: StereoRig,
    cam: Cam,
    strobe_unit_m: np.ndarray,
    pattern: BallPattern,
    r_unit_ball: np.ndarray,
    *,
    radius_m: float = BALL_RADIUS_M,
) -> float:
    """The fine score of one given orientation (a diagnostic of the study: the runner gives the
    score of the TRUE orientation, after the measurement, to separate a symmetry of the pattern
    from a fault of the search; the measurement does not use it)."""
    px = image_pixels(image, x0, y0, circle, rig, cam, strobe_unit_m, radius_m)
    fine = _level(px, mark_field(pattern, SIGMA_FINE_DEG, radius_m=radius_m), SIGMA_FINE_DEG, True)
    return float(scores(fine, np.asarray(r_unit_ball, dtype=np.float64)[None])[0])
