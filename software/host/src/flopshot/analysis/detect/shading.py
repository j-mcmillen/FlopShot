"""The shading refinement of a ball circle (vision-design.md section 7.3, step 6a).

Why: the strobe lights the ball from one side. A Lambert sphere has no sharp edge: the
brightness goes to zero at the outline on the side away from the strobe (and at the
terminator inside it), and it is low at the outline on the other side. Thus the maximum of the
gradient (section 7.3 step 4) is inside the true outline, more on the dark side. The circle of
steps 4 and 5 is too small (approximately 0.6 px to 1.5 px) and its centre moves toward the
strobe by 0.5 px to 2.5 px (measured on ``flopshot.synth`` frames; camera-geometry-study.md
section 9.1 and item O3 of its section 17 found the same). That is more than the design value
of 0.25 px.

Method: a least-squares fit of a model image of a lit sphere to the pixels of the ball image,
from the circle of step 5. The model is the image of a sphere through a pinhole camera:

- The camera: the lens of ``DetectContext.camera_model`` (the camera calibration, or the
  default lens that the pipeline gives without a camera calibration, section 11.4), with its
  distortion. Without it, the nominal lens for the size of the image (``FOCAL_NOMINAL_PX`` x
  width / 1280, the principal point at the centre of the image, no distortion). The result
  depends on the lens: on ``flopshot.synth`` frames at 0.5 m, a focal length 5 % wrong moves a
  centre by up to 0.37 px, and a principal point 20 px wrong by up to 0.48 px (a ball near the
  edge of the image).
- The sphere: the direction of its centre (the image point ``xc``, ``yc``) and its angular
  radius (``rc`` = f x tan of it, in pixels). The size of the sphere does not change its image;
  the unit of length is the ball radius.
- The light: a point source at ``L`` (camera frame, in units of the distance of the ball),
  Lambert, with the inverse square of the distance. ``A``: the brightness of a surface that
  faces the light at the distance of the ball.
- The background: a plane (a level and two slopes). The mat below the ball is lit by the
  strobe, thus the background is brighter below the ball; with a constant background the
  centre was 0.02 px to 0.06 px too low (+y) on ``flopshot.synth`` frames (review of PR #173).
- A pixel near the outline is the mean of ``SUPERSAMPLE`` x ``SUPERSAMPLE`` samples (the area
  of the pixel); the other pixels are sampled at their centre. The outline of each sample has a
  smooth step of one sample width, so that the model changes smoothly with the circle.
- Saturation: the model is limited to 255 (there its derivatives are 0).

The model has no motion blur (12 us flash: up to 2 px of movement at 0.5 m). A model with the
blur (two more parameters) removed half of the remaining bias (0.07 px to 0.04 px, study
profile, 0.5 m) but made the fit 2.5 to 3 times slower; the uncertainty of the detector covers
it instead (classic.py, step 7).

The fit is Levenberg-Marquardt with a robust weight (Huber, ``HUBER_DN``) on the grey levels.
It stops at a minimum: no step decreases the cost, the step of the centre is less than
``CONVERGED_PX``, or the cost decreases by less than ``COST_RTOL`` of its value (then
``converged`` is true). ``ITERATIONS`` limits the time only: the result after the last
iteration is also a result (``converged`` false). With a saturated ball the cost has a flat
valley (the light and the brightness of the clipped part); the first version stopped only on
the step of the centre and lost 9 of 10 good results of saturated balls (review finding F1).

The result is the circle of the outline: the centre and the mean radius (square root of the
product of the half axes) of the ellipse of the fitted sphere, as in the truth of
``flopshot.synth`` and the ball circle of ``annotations.json``.

The quality of the fit: ``robust_dn`` (1.4826 x the median absolute grey level residual)
divided by ``noise_dn``, the pixel noise of the image inside the ball (``_noise_dn``, from the
image alone), is ``fit_ratio``. On ``flopshot.synth`` frames it is 0.6 to 1.0 (up to 1.36 for
a marked ball). A light law that the model does not have gives more: 6 to 9 for a Minnaert
law with k = 0.7, 1.4 to 3.5 for k = 1.3.

The pixels of other bright regions and the pixels in the sectors of the edge points that the
circle fit removed (a tee, the seat of a fixture ball, a club) do not go into the fit
(``use``).

The detector (classic.py, step 6a) decides if it uses the refined circle.

The model is a first value. It fits the synthetic renderer (Lambert light from one point
source, a smooth white ball). A real ball (dimples, not exactly Lambert, lens blur) can need a
different model: task V4-T7 and the measurements of real images (Vision 12) decide.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from flopshot.analysis import geometry
from flopshot.analysis.calibration import CameraModel

#: The grid of the samples in a pixel near the outline.
SUPERSAMPLE = 4
#: A pixel is near the outline if its centre is within this distance of the outline (px).
EDGE_BAND_PX = 1.5
#: The window of the fit: the pixels within ``r + WINDOW_OUT_PX`` of the start circle.
WINDOW_OUT_PX = 4.0
#: The robust weight of the grey levels (Huber).
HUBER_DN = 10.0
#: The most iterations (a limit of the time only), the step of the centre (px) under which the
#: fit stops, and the relative decrease of the cost under which the fit stops (the fit is at
#: its minimum).
ITERATIONS = 25
CONVERGED_PX = 2e-3
COST_RTOL = 1e-4
#: The largest distance from the start centre to the refined centre, and the largest change of
#: the radius, relative to the start radius. The circle of step 5 of a ball with a dark side
#: can be wrong by 8 % of the radius (an edge of 190 degrees only).
MAX_SHIFT_FRACTION = 0.15
#: The angle (degrees) added on each side of a sector of a removed edge point.
SECTOR_HALF_DEG = 4.0
#: The inner part of the ball (relative radius) is always used.
SECTOR_INNER = 0.6

_OFFSETS = (np.arange(SUPERSAMPLE) + 0.5) / SUPERSAMPLE - 0.5
_SUB_X, _SUB_Y = (a.ravel() for a in np.meshgrid(_OFFSETS, _OFFSETS))
#: Far inside the circle (more than this from the outline, px) the fit uses each second pixel.
DEEP_PX = 8.0
#: Numerical steps of the derivatives for xc, yc and rc (px).
_GEOMETRY_STEPS_PX = (0.02, 0.02, 0.02)
#: The points of the distorted outline for its circle.
_OUTLINE_POINTS = 64
#: The parameters of the fit: xc, yc, rc, the light (3), A, and the background plane (3).
_N_PARAMS = 10
#: The noise estimate uses the pixels inside this part of the radius (no outline), and needs
#: this many pixels.
SMOOTH_FRACTION = 0.8
NOISE_MIN_PIXELS = 30
#: The median of the absolute value of a standard normal variable.
_MEDIAN_ABS_NORMAL = 0.6745
#: The smallest pixel noise (grey levels): the rounding to whole grey levels, 1 / sqrt(12).
QUANTISATION_DN = 1.0 / math.sqrt(12.0)


@dataclass(frozen=True, slots=True)
class ShadedCircle:
    """The result of ``refine_circle``. Image coordinates (px)."""

    #: The circle of the outline of the fitted sphere.
    x: float
    y: float
    r: float
    #: The light position (camera frame, in units of the distance of the ball).
    light: tuple[float, float, float]
    #: The brightness at full light (grey levels) and the background.
    amplitude: float
    background: float
    #: The RMS of the grey level residuals of the used pixels.
    rms_dn: float
    #: The standard uncertainty of the centre and of the radius from the fit (px).
    centre_sigma_px: float
    r_sigma_px: float
    pixels: int
    iterations: int
    #: True if the fit stopped at a minimum of its cost (not at the limit of the iterations).
    converged: bool
    #: The robust standard deviation of the grey level residuals (1.4826 x their median
    #: absolute value): it ignores the marks of a marked ball.
    robust_dn: float = math.nan
    #: The pixel noise of the ball image from the image alone (``_noise_dn``). The model fits
    #: if ``robust_dn`` is near this value (``fit_ratio``).
    noise_dn: float = math.nan
    #: The slopes of the background plane (grey levels for each pixel, x and y).
    background_slope: tuple[float, float] = (0.0, 0.0)

    @property
    def fit_ratio(self) -> float:
        """``robust_dn / noise_dn``: near 1 if the model explains the image to its noise.
        ``nan`` if the noise is not known (too few pixels inside the ball that are not
        saturated)."""
        if not (self.noise_dn > 0.0 and math.isfinite(self.robust_dn)):
            return math.nan
        return self.robust_dn / self.noise_dn


@dataclass(frozen=True, slots=True, eq=False)
class _Lens:
    """The lens of the frame. ``xc``, ``yc`` of the sphere are pinhole (undistorted) pixel
    coordinates of this lens."""

    model: CameraModel

    @property
    def f(self) -> float:
        return self.model.fx_px

    @staticmethod
    def of(camera_model: CameraModel | None, shape: tuple[int, ...]) -> _Lens:
        h, w = shape[:2]
        if camera_model is None or (camera_model.width_px, camera_model.height_px) != (w, h):
            return _Lens(geometry.nominal_camera_model(w, h))
        return _Lens(camera_model)

    def rays(self, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """The unit rays of the image points (the three components)."""
        return geometry.rays_cam(self.model, x, y)

    def direction(self, xc: float, yc: float) -> np.ndarray:
        """The unit ray of a pinhole pixel point."""
        m = self.model
        d = np.array([(xc - m.cx_px) / m.fx_px, (yc - m.cy_px) / m.fy_px, 1.0])
        return d / np.linalg.norm(d)


@dataclass(frozen=True, slots=True, eq=False)
class _Samples:
    rays: tuple[np.ndarray, np.ndarray, np.ndarray]  # the components of the unit rays
    owner: np.ndarray  # pixel index of each sample
    weight: np.ndarray  # 1 / samples of its pixel
    n_pixels: int
    #: The samples across one pixel near the outline (the width of the smooth step of the
    #: outline is one sample).
    across: float = float(SUPERSAMPLE)


def _sphere(lens: _Lens, p: np.ndarray) -> tuple[np.ndarray, float, float]:
    """The centre ``C`` (camera frame, ball radius = 1), its distance and the angular radius."""
    alpha = math.atan(max(float(p[2]), 1e-3) / lens.f)
    dist = 1.0 / math.sin(alpha)
    return lens.direction(float(p[0]), float(p[1])) * dist, dist, alpha


def sub_grid(n: int) -> tuple[np.ndarray, np.ndarray]:
    """The offsets of an ``n`` x ``n`` grid of samples in a pixel (x and y)."""
    off = (np.arange(n) + 0.5) / n - 0.5
    gx, gy = np.meshgrid(off, off)
    return gx.ravel(), gy.ravel()


def _samples(
    lens: _Lens,
    px: np.ndarray,
    py: np.ndarray,
    p: np.ndarray,
    sub: tuple[np.ndarray, np.ndarray] | None = None,
) -> _Samples:
    """The samples of the pixels ``(px, py)`` for the sphere ``p``: a pixel near the outline is
    ``sub`` (default: the grid of ``SUPERSAMPLE`` x ``SUPERSAMPLE``), the others its centre."""
    sub_x, sub_y = (_SUB_X, _SUB_Y) if sub is None else sub
    c, dist, alpha = _sphere(lens, p)
    dx, dy, dz = lens.rays(px, py)
    cosg = (dx * c[0] + dy * c[1] + dz * c[2]) / dist
    gamma = np.arccos(np.clip(cosg, -1.0, 1.0))
    edge = np.abs(gamma - alpha) * lens.f <= EDGE_BAND_PX
    idx_c = np.flatnonzero(~edge)
    idx_e = np.flatnonzero(edge)
    k = sub_x.size
    sx = np.concatenate([px[idx_c], (px[idx_e, None] + sub_x[None, :]).ravel()])
    sy = np.concatenate([py[idx_c], (py[idx_e, None] + sub_y[None, :]).ravel()])
    owner = np.concatenate([idx_c, np.repeat(idx_e, k)])
    weight = np.concatenate([np.ones(idx_c.size), np.full(idx_e.size * k, 1.0 / k)])
    return _Samples(lens.rays(sx, sy), owner, weight, px.size, math.sqrt(k))


def _shade(
    lens: _Lens, s: _Samples, p: np.ndarray, light_jac: bool = False
) -> tuple[np.ndarray, np.ndarray | None]:
    """The light of each pixel for ``A = 1`` and ``B = 0`` (before the limit of 255), and
    (``light_jac``) its derivatives for the three light parameters (n_pixels, 3)."""
    c, dist, alpha = _sphere(lens, p)
    lx, ly, lz = (float(v) * dist for v in p[3:6])
    dx, dy, dz = s.rays
    b = dx * c[0] + dy * c[1] + dz * c[2]
    t = b - np.sqrt(np.maximum(b * b - (dist * dist - 1.0), 0.0))
    hx, hy, hz = t * dx, t * dy, t * dz
    nx, ny, nz = hx - c[0], hy - c[1], hz - c[2]
    nn = np.maximum(np.sqrt(nx * nx + ny * ny + nz * nz), 1e-12)
    nx, ny, nz = nx / nn, ny / nn, nz / nn
    tx, ty, tz = lx - hx, ly - hy, lz - hz
    d2 = np.maximum(tx * tx + ty * ty + tz * tz, 1e-12)
    inv = 1.0 / np.sqrt(d2)
    ndot = nx * tx + ny * ty + nz * tz
    lit = ndot > 0.0
    gamma = np.arccos(np.clip(b / dist, -1.0, 1.0))
    cover = np.clip(0.5 - (gamma - alpha) * lens.f * s.across, 0.0, 1.0)
    # value = cover * dist^2 * (n . t) / |t|^3 where the surface faces the light.
    scale = np.where(lit, cover * (dist * dist) * s.weight, 0.0)
    inv3 = inv * inv * inv
    val = np.bincount(s.owner, weights=scale * ndot * inv3, minlength=s.n_pixels)
    if not light_jac:
        return val, None
    # d value / d t_k = scale * (n_k / |t|^3 - 3 (n . t) t_k / |t|^5); t = L dist - hit.
    inv5 = inv3 * inv * inv
    cols = [
        np.bincount(
            s.owner,
            weights=scale * dist * (nk * inv3 - 3.0 * ndot * tk * inv5),
            minlength=s.n_pixels,
        )
        for nk, tk in ((nx, tx), (ny, ty), (nz, tz))
    ]
    return val, np.stack(cols, axis=1)


def _kasa(points: np.ndarray) -> tuple[float, float, float]:
    """The algebraic least-squares circle (Kasa) through points (n, 2)."""
    mx, my = float(points[:, 0].mean()), float(points[:, 1].mean())
    u, v = points[:, 0] - mx, points[:, 1] - my
    a = np.stack([u, v, np.ones_like(u)], axis=1)
    sol, *_ = np.linalg.lstsq(a, u * u + v * v, rcond=None)
    cx, cy = sol[0] / 2.0, sol[1] / 2.0
    return mx + cx, my + cy, math.sqrt(sol[2] + cx * cx + cy * cy)


def _outline(lens: _Lens, p: np.ndarray) -> tuple[float, float, float] | None:
    """The circle of the outline of the sphere of ``p``: without distortion the ellipse centre
    and the square root of the product of its half axes; with distortion the least-squares
    circle through 64 points of the distorted outline (the truth of ``flopshot.synth`` uses the
    same definitions). ``None`` if the outline is not an ellipse (degenerate parameters: the
    sphere far from the axis of a wide lens)."""
    c, dist, _ = _sphere(lens, p)
    m_ = lens.model
    q = np.outer(c, c) - (dist * dist - 1.0) * np.eye(3)
    k = np.array([[m_.fx_px, 0.0, m_.cx_px], [0.0, m_.fy_px, m_.cy_px], [0.0, 0.0, 1.0]])
    kinv = np.linalg.inv(k)
    a = kinv.T @ q @ kinv
    m, bvec = a[:2, :2], a[:2, 2]
    try:
        centre = -np.linalg.solve(m, bvec)
    except np.linalg.LinAlgError:
        return None
    f0 = float(a[2, 2] + bvec @ centre)
    w, vec = np.linalg.eigh(m)
    # An ellipse: both eigenvalues negative and f0 positive (else the square root is not real).
    if not (np.all(w < 0.0) and f0 > 0.0 and np.all(np.isfinite(centre))):
        return None
    axes = np.sqrt(f0 / -w)
    if not geometry.has_distortion(m_):
        return float(centre[0]), float(centre[1]), float(math.sqrt(axes[0] * axes[1]))
    s = np.linspace(0.0, 2.0 * math.pi, _OUTLINE_POINTS, endpoint=False)
    pts = (
        centre[None, :]
        + np.outer(axes[0] * np.cos(s), vec[:, 0])
        + np.outer(axes[1] * np.sin(s), vec[:, 1])
    )
    xn = (pts[:, 0] - m_.cx_px) / m_.fx_px
    yn = (pts[:, 1] - m_.cy_px) / m_.fy_px
    return _kasa(geometry.to_pixels(m_, xn, yn))


def _start_centre(lens: _Lens, x: float, y: float, r: float) -> tuple[float, float, float]:
    """The sphere parameters whose outline is the circle ``(x, y, r)`` (three steps of a
    fixed-point iteration from the circle itself; the circle itself if an outline is not an
    ellipse)."""
    xc, yc, rc = x, y, r
    for _ in range(3):
        outline = _outline(lens, np.array([xc, yc, rc, 0.0, 0.0, 0.0]))
        if outline is None:
            return x, y, r
        ox, oy, orr = outline
        xc, yc, rc = xc + (x - ox), yc + (y - oy), rc + (r - orr)
    return xc, yc, rc


def _robust(res: np.ndarray) -> np.ndarray:
    a = np.abs(res)
    return np.where(a <= HUBER_DN, 1.0, HUBER_DN / np.maximum(a, 1e-9))


def refine_circle(
    image: np.ndarray,
    x: float,
    y: float,
    r: float,
    *,
    use: np.ndarray | None = None,
    background: float | None = None,
    camera_model: CameraModel | None = None,
) -> ShadedCircle | None:
    """Fit the model of a lit sphere to the ball image near the circle ``(x, y, r)``.

    ``image``: 2-D grey levels (any number type; 255 is saturated). ``use``: a bool image of the
    pixels that the fit may use (None: all). ``background``: the first value of ``B`` (None:
    the median of the window outside the circle). ``camera_model``: the lens of the camera
    (None, or a lens of a different image size: the nominal lens). Gives ``None`` if the
    window has too few pixels or the normal equations are singular.
    """
    img = np.asarray(image)
    if img.ndim != 2:
        raise ValueError("refine_circle needs a 2-D image")
    h, w = img.shape
    lens = _Lens.of(camera_model, img.shape)
    reach = r + WINDOW_OUT_PX
    x0, x1 = max(0, math.floor(x - reach)), min(w, math.ceil(x + reach) + 1)
    y0, y1 = max(0, math.floor(y - reach)), min(h, math.ceil(y + reach) + 1)
    if x1 - x0 < 5 or y1 - y0 < 5:
        return None
    yy, xx = np.mgrid[y0:y1, x0:x1]
    sel = (xx - x) ** 2 + (yy - y) ** 2 <= reach * reach
    if use is not None:
        sel &= use[y0:y1, x0:x1]
    # Far inside the circle, each second pixel (a chess board) is enough for the light.
    deep = (xx - x) ** 2 + (yy - y) ** 2 < max(0.0, r - DEEP_PX) ** 2
    sel &= ~(deep & ((xx + yy) % 2 == 1))
    px = xx[sel].astype(np.float64)
    py = yy[sel].astype(np.float64)
    obs = img[y0:y1, x0:x1][sel].astype(np.float64)
    if obs.size < 50:
        return None
    sat = obs >= 255.0
    dist_px = np.hypot(px - x, py - y)
    outside = dist_px > r + 1.5
    if background is None:
        background = float(np.median(obs[outside])) if outside.any() else 0.0
    inner = dist_px < 0.8 * r
    amp0 = float(np.percentile(obs[inner], 95)) - background if inner.any() else 100.0
    # The plane of the background: coordinates relative to the start circle, in units of the
    # window radius (the two slopes have the size of the background level).
    bu, bv = (px - x) / reach, (py - y) / reach
    p = np.array(
        [
            *_start_centre(lens, x, y, r),
            0.0,
            0.0,
            0.0,
            max(amp0, 10.0),
            background,
            0.0,
            0.0,
        ]
    )

    def model(q: np.ndarray, shade: np.ndarray) -> np.ndarray:
        return q[7] + q[8] * bu + q[9] * bv + q[6] * shade

    def residuals(val: np.ndarray) -> np.ndarray:
        res = obs - np.minimum(val, 255.0)
        res[(val >= 255.0) & sat] = 0.0
        return res

    def cost_of(q: np.ndarray) -> float:
        rq = residuals(model(q, _shade(lens, _samples(lens, px, py, q), q)[0]))
        return float(np.sum(_robust(rq) * rq * rq))

    lam = 1e-3
    converged = False
    it = 0
    jtj = np.eye(_N_PARAMS)
    cost = math.inf
    for it in range(1, ITERATIONS + 1):  # noqa: B007
        s = _samples(lens, px, py, p)
        shade, jlight = _shade(lens, s, p, light_jac=True)
        assert jlight is not None
        val = model(p, shade)
        res = residuals(val)
        cols = []
        for k, step in enumerate(_GEOMETRY_STEPS_PX):
            q = p.copy()
            q[k] += step
            cols.append(p[6] * (_shade(lens, s, q)[0] - shade) / step)
        cols += [p[6] * jlight[:, 0], p[6] * jlight[:, 1], p[6] * jlight[:, 2]]
        cols += [shade, np.ones_like(shade), bu, bv]
        jac = np.stack(cols, axis=1)
        # The model is limited to 255: there its derivatives are 0.
        jac[val >= 255.0] = 0.0
        wts = _robust(res)
        jtw = jac.T * wts
        jtj = jtw @ jac
        g = jtw @ res
        cost = float(np.sum(wts * res * res))
        accepted = None
        new_cost = cost
        for _ in range(10):
            try:
                step = np.linalg.solve(jtj + lam * np.diag(np.diag(jtj) + 1e-12), g)
            except np.linalg.LinAlgError:
                return None
            q = p + step
            if not np.all(np.isfinite(q)) or q[2] <= 1.0:
                lam *= 10.0
                continue
            new_cost = cost_of(q)
            if new_cost <= cost:
                accepted = step
                p = q
                lam = max(lam / 10.0, 1e-9)
                break
            lam *= 10.0
        if accepted is None:
            converged = True  # no smaller cost near this point: a minimum
            break
        # Stop at the minimum: the centre does not move any more, or the cost does not
        # decrease any more. (With a saturated ball, the light parameters can drift along a
        # flat valley of the cost; the circle does not change, thus the cost rule stops it.)
        if (
            float(np.max(np.abs(accepted[:3]))) < CONVERGED_PX
            or cost - new_cost <= COST_RTOL * cost
        ):
            converged = True
            cost = new_cost
            break
        cost = new_cost
    val = model(p, _shade(lens, _samples(lens, px, py, p), p)[0])
    res = residuals(val)
    used = ~((val >= 255.0) & sat)
    n_used = int(used.sum())
    rms = float(np.sqrt(np.mean(res[used] ** 2))) if n_used else math.inf
    robust_dn = float(1.4826 * np.median(np.abs(res[used]))) if n_used else math.inf
    try:
        cov = np.linalg.inv(jtj) * rms * rms
        c_sig = math.sqrt(max(0.0, 0.5 * (cov[0, 0] + cov[1, 1])))
        r_sig = math.sqrt(max(0.0, cov[2, 2]))
    except np.linalg.LinAlgError:
        c_sig = r_sig = math.inf
    if not (math.isfinite(c_sig) and math.isfinite(r_sig)):
        c_sig = r_sig = math.inf
    noise = _noise_dn(
        img[y0:y1, x0:x1].astype(np.float64),
        (np.hypot(xx - x, yy - y) < SMOOTH_FRACTION * r) & (img[y0:y1, x0:x1] < 255),
    )
    outline = _outline(lens, p)
    if outline is None:
        return None
    ox, oy, orr = outline
    return ShadedCircle(
        x=ox,
        y=oy,
        r=orr,
        light=(float(p[3]), float(p[4]), float(p[5])),
        amplitude=float(p[6]),
        background=float(p[7]),
        rms_dn=rms,
        centre_sigma_px=c_sig,
        r_sigma_px=r_sig,
        pixels=n_used,
        iterations=it,
        converged=converged,
        robust_dn=robust_dn,
        noise_dn=noise,
        background_slope=(float(p[8]) / reach, float(p[9]) / reach),
    )


def _noise_dn(window: np.ndarray, smooth: np.ndarray) -> float:
    """The standard deviation of the pixel noise (grey levels) in the pixels ``smooth`` of
    ``window``, from the image alone (after Immerkaer 1996): the response of the 3 x 3 kernel
    ``[[1, -2, 1], [-2, 4, -2], [1, -2, 1]]`` removes a plane and most of a smooth shading; for
    a noise of ``sigma`` it has the standard deviation ``6 sigma``. The median of its absolute
    value (robust against the marks of a marked ball) gives ``sigma``. ``nan`` if there are
    too few pixels."""
    if window.shape[0] < 3 or window.shape[1] < 3:
        return math.nan
    resp = (
        window[:-2, :-2]
        - 2.0 * window[:-2, 1:-1]
        + window[:-2, 2:]
        - 2.0 * window[1:-1, :-2]
        + 4.0 * window[1:-1, 1:-1]
        - 2.0 * window[1:-1, 2:]
        + window[2:, :-2]
        - 2.0 * window[2:, 1:-1]
        + window[2:, 2:]
    )
    sel = smooth[1:-1, 1:-1]
    # The kernel of a pixel must not touch a saturated or a non-smooth pixel.
    ok = (
        smooth[:-2, :-2]
        & smooth[:-2, 2:]
        & smooth[2:, :-2]
        & smooth[2:, 2:]
        & smooth[:-2, 1:-1]
        & smooth[2:, 1:-1]
        & smooth[1:-1, :-2]
        & smooth[1:-1, 2:]
        & sel
    )
    if int(ok.sum()) < NOISE_MIN_PIXELS:
        return math.nan
    noise = float(np.median(np.abs(resp[ok])) / (6.0 * _MEDIAN_ABS_NORMAL))
    # An image without noise still has the rounding to whole grey levels.
    return max(noise, QUANTISATION_DN)
