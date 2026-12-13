"""The fit of ball images that overlap (vision-design.md section 7.3, step 12; issue #100).

Why: a slow ball moves less than one ball diameter between two flashes. Its images and the
ball at rest then make one bright area (a chain). The circle search of step 10 finds the
edges of a ball image inside the chain only in some cases: on the slow wedges of the study
profile (8 flashes, 1750 us) it found 1 or 2 of 6 images in a chain, and the shot had no
two-camera result.

Method: a model of the whole area, with one sphere for each ball image. All the images are
images of one ball, thus:

- The radius of each image comes from one law (``_Law``): the inverse depth of the sphere
  centres is linear along the axis of the chain, ``1 / Z = a + b s``. For a point that moves
  on a straight line, ``1 / Z`` is an affine function of its pinhole image position along the
  image of the line. Thus the "same radius" of the method is the radius of one ball at a depth
  that changes along the chain (the perspective: up to 10 % over a chain at 0.5 m). A law that
  is linear in the image radius gave errors of 0.3 px to 0.7 px at the ends of a chain.
- The light is one point source at one place for all the images (camera frame, in units of the
  ball radius).
- Each image has its own brightness ``A`` (the ball at rest gets the light of more than one
  flash) and its own centre. The centres are free: the line and the equal steps of a ball in
  flight are used only for the start values. Thus each centre is a measurement and the later
  steps can test the line.
- The light of the images that overlap adds (the exposures of one frame add), and the model is
  limited to 255 (saturation).

Stages:

1. Start (``_outline_start``): the axis of the area (second moments), the radius from the width
   of the area across the axis, and the outline (the boundary of the area). For ``n`` = 1 to
   ``n_max`` the centres start at equal steps on the axis; a least-squares fit of the union of
   ``n`` discs (radius law above) to the outline: the residual of an outline point is the
   smallest distance to the edge of a disc, ``min_k(|p - c_k| - r_k)``. The number of images is
   the smallest ``n`` whose area of disagreement (the area pixels outside the discs and the
   disc pixels outside the area) is not more than the best of all ``n`` plus
   ``COUNT_MARGIN_FRACTION`` x pi r^2.
2. Fit (``_shading_fit``): Levenberg-Marquardt with the robust weight of step 6a (Huber,
   ``shading.HUBER_DN``) on the grey levels of the pixels of the area and its border. First
   with 2 x 2 samples in each pixel near an outline (``COARSE_GRID``), with the removal of a
   sphere that the image does not need (a weak brightness, or the same image twice) and a new
   fit without it; then at most ``FINE_ITERATIONS`` iterations with the 4 x 4 samples of step
   6a. The
   parameters: the centre of each sphere (2 n), the radius law (2), the light (3), the
   brightness of each image (n), and the background plane (3). The model of one sphere is the
   model of step 6a (``shading._samples`` and ``shading._shade``).
3. The result for each image: the circle of the outline of its sphere (as step 6a), the
   uncertainty of its centre from the covariance of the fit (the larger eigenvalue of the
   ``x``, ``y`` part: the direction along the chain is the weak one), the part of its disc that
   the other discs cover (``overlap``), and the distance to the nearest other centre in ball
   diameters (``step_d``).

The detector (classic.py, step 12) decides if it uses the result, and adds the terms of the
model error to the uncertainty.

No I/O, no state. NumPy and OpenCV only.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

import cv2
import numpy as np

from flopshot.analysis.calibration import CameraModel
from flopshot.analysis.detect import shading

# --- First values (vision-design.md section 7.3, step 12) ---------------------------------------

#: Stage 1: the most outline points of the start fit, its iterations, the robust weight of an
#: outline point (px) and the margin of the count (relative to the area of one ball image).
OUTLINE_POINTS_MAX = 720
OUTLINE_ITERATIONS = 25
OUTLINE_HUBER_PX = 1.5
COUNT_MARGIN_FRACTION = 0.03
#: Stage 2: the most iterations of the first phase, the step of each centre under which a phase
#: stops (px), and the relative decrease of the cost under which a phase stops.
ITERATIONS = 30
CONVERGED_PX = 2e-3
COST_RTOL = 1e-5
#: The first phase uses a grid of COARSE_GRID x COARSE_GRID samples in a pixel near an
#: outline (faster); the second phase the grid of step 6a, at most FINE_ITERATIONS times.
COARSE_GRID = 2
FINE_ITERATIONS = 4
#: The pixels of the fit: within ``WINDOW_OUT_PX`` of a disc. Farther than ``DEEP_PX`` inside a
#: disc and from each outline, one pixel of each ``DEEP_GRID`` x ``DEEP_GRID``.
WINDOW_OUT_PX = shading.WINDOW_OUT_PX
DEEP_PX = 4.0
DEEP_GRID = 3
#: The noise of the image: the pixels inside a disc and at least this far from each outline.
NOISE_OUTLINE_PX = 3.0
#: The numerical steps of the derivatives of the centre and of the radius (px).
_GEOMETRY_STEP_PX = 0.02
#: The samples of the outline band are made again after a move of more than this (px).
RESAMPLE_PX = 0.5
#: A sphere that the image does not need: its brightness is less than this part of the median
#: brightness, or it is nearer than this many ball diameters to a brighter sphere (the same
#: image twice). Then the fit is done again without it, at most ``PRUNE_PASSES`` times.
PRUNE_AMPLITUDE_FRACTION = 0.35
PRUNE_STEP_D = 0.1
PRUNE_PASSES = 2
#: The shading test (``unshaded``): an image shows the shading of a lit sphere if
#: ``SHADED_FREE_MIN`` or more of its own inner part (``SHADED_BAND_PX`` or more inside its
#: outline, outside the other discs) is below ``SHADED_LEVEL``. The test uses only the image,
#: not the residuals of the fit: a saturated pixel is 255 in the image and in the model, thus
#: its residual tests nothing (review of pull request #236, F2: a saturated bar fitted as a
#: chain of equal steps). Measured: the moving images of rendered chains 0.85 or more, the ball
#: at rest 0.11 or more, saturated bars 0.14 or less.
SHADED_LEVEL = 250.0
SHADED_BAND_PX = 3.0
SHADED_FREE_MIN = 0.5


@dataclass(frozen=True, slots=True)
class OverlapBall:
    """One ball image of the fit (image coordinates, px)."""

    #: The circle of the outline of its sphere.
    x: float
    y: float
    r: float
    #: The standard uncertainty of the centre (the larger axis of its covariance) and of the
    #: radius, from the fit only (normal equations x RMS of the residuals, not inflated).
    centre_sigma_px: float
    r_sigma_px: float
    #: The brightness at full light (grey levels).
    amplitude: float
    #: The part of the area of its disc that the other discs cover (0 to 1).
    overlap: float
    #: The distance to the nearest other centre, in ball diameters (2 r); ``inf`` for one image.
    step_d: float
    #: The robust standard deviation of the grey level residuals in its disc (grey levels).
    robust_dn: float
    #: The angle of its outline that is not inside another disc (degrees).
    free_arc_deg: float


@dataclass(frozen=True, slots=True)
class OverlapFit:
    """The result of ``fit_overlap``."""

    balls: tuple[OverlapBall, ...]
    #: The start circles of stage 1 (x, y, r), in the sequence of ``balls``.
    start: tuple[tuple[float, float, float], ...]
    #: The area of disagreement of stage 1 relative to pi r^2 of the first radius.
    outline_mismatch: float
    rms_dn: float
    robust_dn: float
    #: The pixel noise of the image inside the discs (``shading._noise_dn``).
    noise_dn: float
    iterations: int
    converged: bool
    pixels: int
    #: The sphere parameters of each ball (``xc``, ``yc``, ``rc`` of ``shading``).
    spheres: tuple[tuple[float, float, float], ...] = ()

    @property
    def fit_ratio(self) -> float:
        """``robust_dn / noise_dn`` (as ``shading.ShadedCircle.fit_ratio``); ``nan`` if the
        noise is not known."""
        if not (self.noise_dn > 0.0 and math.isfinite(self.robust_dn)):
            return math.nan
        return self.robust_dn / self.noise_dn


# ---------------------------------------------------------------- stage 1: the start


@dataclass(frozen=True, slots=True)
class _Axis:
    mx: float
    my: float
    ux: float
    uy: float
    #: The unit of ``s`` (px): the start radius.
    scale: float

    def s(self, x: np.ndarray | float, y: np.ndarray | float) -> np.ndarray:
        return ((np.asarray(x) - self.mx) * self.ux + (np.asarray(y) - self.my) * self.uy) / (
            self.scale
        )


def _axis(xs: np.ndarray, ys: np.ndarray) -> tuple[float, float, float, float]:
    mx, my = float(xs.mean()), float(ys.mean())
    cov = np.cov(np.stack([xs - mx, ys - my]))
    w, v = np.linalg.eigh(cov)
    ux, uy = float(v[0, 1]), float(v[1, 1])
    return mx, my, ux, uy


def _start_radius(xs: np.ndarray, ys: np.ndarray, axis: tuple[float, float, float, float]) -> float:
    """Half the width of the area across its axis (the 90th percentile of the widths of the
    1 px slices along the axis)."""
    mx, my, ux, uy = axis
    t = (xs - mx) * ux + (ys - my) * uy
    w = -(xs - mx) * uy + (ys - my) * ux
    bins = np.floor(t - t.min()).astype(int)
    n = int(bins.max()) + 1
    lo = np.full(n, np.inf)
    hi = np.full(n, -np.inf)
    np.minimum.at(lo, bins, w)
    np.maximum.at(hi, bins, w)
    ok = np.isfinite(lo)
    widths = hi[ok] - lo[ok] + 1.0
    return 0.5 * float(np.percentile(widths, 90))


def _union_fit(
    pts: np.ndarray, centres: np.ndarray, a: float, b: float, axis: _Axis
) -> tuple[np.ndarray, float, float, float]:
    """Stage 1: the least-squares fit of the union of discs to the outline points ``pts``. The
    radius of disc ``k`` is ``a + b s_k``. Returns the centres, ``a``, ``b`` and the robust RMS
    of the outline residuals (px)."""
    n = centres.shape[0]
    p = np.concatenate([centres.ravel(), [a, b]])
    lam = 1e-2

    def unpack(q: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        c = q[: 2 * n].reshape(n, 2)
        s = axis.s(c[:, 0], c[:, 1])
        return c, q[2 * n] + q[2 * n + 1] * s, s

    def residuals(q: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        c, r, _ = unpack(q)
        d = np.hypot(pts[:, None, 0] - c[None, :, 0], pts[:, None, 1] - c[None, :, 1])
        e = d - r[None, :]
        k = np.argmin(e, axis=1)
        rows = np.arange(len(pts))
        return e[rows, k], k, d[rows, k]

    def weights(res: np.ndarray) -> np.ndarray:
        a_ = np.abs(res)
        return np.where(a_ <= OUTLINE_HUBER_PX, 1.0, OUTLINE_HUBER_PX / np.maximum(a_, 1e-9))

    res, k, d = residuals(p)
    cost = float(np.sum(weights(res) * res * res))
    for _ in range(OUTLINE_ITERATIONS):
        c, _, _ = unpack(p)
        bb = p[2 * n + 1]
        rows = np.arange(len(pts))
        jac = np.zeros((len(pts), 2 * n + 2))
        dd = np.maximum(d, 1e-9)
        jac[rows, 2 * k] = -(pts[:, 0] - c[k, 0]) / dd - bb * axis.ux / axis.scale
        jac[rows, 2 * k + 1] = -(pts[:, 1] - c[k, 1]) / dd - bb * axis.uy / axis.scale
        jac[:, 2 * n] = -1.0
        jac[:, 2 * n + 1] = -axis.s(c[k, 0], c[k, 1])
        w = weights(res)
        jtw = jac.T * w
        jtj = jtw @ jac
        g = -(jtw @ res)
        accepted = False
        for _ in range(8):
            try:
                step = np.linalg.solve(jtj + lam * np.diag(np.diag(jtj) + 1e-6), g)
            except np.linalg.LinAlgError:
                break
            q = p + step
            r2, k2, d2 = residuals(q)
            c2 = float(np.sum(weights(r2) * r2 * r2))
            if c2 <= cost:
                p, res, k, d, accepted = q, r2, k2, d2, True
                small = cost - c2 <= 1e-6 * cost
                cost = c2
                lam = max(lam / 10.0, 1e-9)
                break
            lam *= 10.0
        if not accepted or small:
            break
    c, _, _ = unpack(p)
    robust = float(1.4826 * np.median(np.abs(res)))
    return c, float(p[2 * n]), float(p[2 * n + 1]), robust


def _disc_union(
    shape: tuple[int, int], x0: int, y0: int, circles: list[tuple[float, float, float]]
) -> np.ndarray:
    h, w = shape
    yy, xx = np.mgrid[y0 : y0 + h, x0 : x0 + w]
    out = np.zeros(shape, dtype=bool)
    for cx, cy, r in circles:
        out |= (xx - cx) ** 2 + (yy - cy) ** 2 <= r * r
    return out


def _outline_start(
    mask: np.ndarray,
    x0: int,
    y0: int,
    r_min: float,
    r_max: float,
    n_max: int,
    shape: tuple[int, int] | None = None,
) -> tuple[list[tuple[float, float, float]], _Axis, float] | None:
    """Stage 1: the start circles, the axis and the area of disagreement (relative to pi r^2).
    ``mask``: the area (bool) in a window whose top left pixel is ``(x0, y0)``. ``shape``: the
    shape of the image; the outline points on its edge are not used (a chain cut by the edge
    of the image: the edge is not the outline of a ball image)."""
    ys, xs = np.nonzero(mask)
    if xs.size < 50:
        return None
    xs = xs.astype(np.float64) + x0
    ys = ys.astype(np.float64) + y0
    ax = _axis(xs, ys)
    r0 = min(max(_start_radius(xs, ys, ax), r_min), r_max)
    axis = _Axis(ax[0], ax[1], ax[2], ax[3], r0)
    contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours:
        return None
    pts = np.concatenate([c.reshape(-1, 2) for c in contours]).astype(np.float64)
    if len(pts) > OUTLINE_POINTS_MAX:
        pts = pts[np.linspace(0, len(pts) - 1, OUTLINE_POINTS_MAX).astype(int)]
    pts[:, 0] += x0
    pts[:, 1] += y0
    if shape is not None:
        h, w = shape
        keep = (pts[:, 0] > 0) & (pts[:, 1] > 0) & (pts[:, 0] < w - 1) & (pts[:, 1] < h - 1)
        if np.count_nonzero(keep) < 50:
            return None
        pts = pts[keep]
    t = (xs - axis.mx) * axis.ux + (ys - axis.my) * axis.uy
    t_lo, t_hi = float(t.min()) + r0, float(t.max()) - r0
    area = math.pi * r0 * r0
    best: list[tuple[float, list[tuple[float, float, float]]]] = []
    for n in range(1, max(1, n_max) + 1):
        if n == 1 or t_hi <= t_lo:
            ts = np.full(n, 0.5 * (t_lo + t_hi))
        else:
            ts = np.linspace(t_lo, t_hi, n)
        centres = np.stack([axis.mx + ts * axis.ux, axis.my + ts * axis.uy], axis=1)
        c, a, b, _ = _union_fit(pts, centres, r0, 0.0, axis)
        radii = a + b * axis.s(c[:, 0], c[:, 1])
        circles = [(float(cx), float(cy), float(r)) for (cx, cy), r in zip(c, radii, strict=True)]
        union = _disc_union(mask.shape, x0, y0, circles)
        mismatch = float(np.count_nonzero(union ^ mask)) / area
        best.append((mismatch, circles))
        # Two more discs in sequence that do not fit better than the best: stop (time).
        least_n = min(range(len(best)), key=lambda i: best[i][0])
        if len(best) - 1 - least_n >= 2:
            break
    least = min(m for m, _ in best)
    for mismatch, circles in best:
        if mismatch <= least + COUNT_MARGIN_FRACTION:
            return circles, axis, mismatch
    return None  # pragma: no cover (the least one passes)


# ---------------------------------------------------------------- stage 2: the shading fit


@dataclass(frozen=True, slots=True, eq=False)
class _Ball:
    """The pixels of one sphere: the indices into the pixels of the fit, and the samples."""

    idx: np.ndarray
    samples: shading._Samples


@dataclass(frozen=True, slots=True, eq=False)
class _Law:
    """The radius law: the inverse depth of the sphere centres is linear along the axis,
    ``1 / Z = a + b s`` (units of the ball radius). For a point on a straight line, ``1 / Z`` is
    an affine function of its pinhole image position along the image of the line. The distance
    of the centre is ``Z |d|`` (``d`` the pinhole ray ``(xn, yn, 1)``) and the angular radius
    in pixels is ``rc = f / sqrt(dist^2 - 1)`` (the parameter of ``shading``)."""

    lens: shading._Lens
    axis: _Axis

    def _dn(self, xc: np.ndarray, yc: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        m = self.lens.model
        xn = (xc - m.cx_px) / m.fx_px
        yn = (yc - m.cy_px) / m.fy_px
        return np.sqrt(xn * xn + yn * yn + 1.0), xn, yn

    def rc(self, a: float, b: float, xc: np.ndarray, yc: np.ndarray) -> np.ndarray:
        dn, _, _ = self._dn(xc, yc)
        wv = np.maximum(a + b * self.axis.s(xc, yc), 1e-9)
        dist = np.maximum(dn / wv, 1.0 + 1e-6)
        return self.lens.f / np.sqrt(dist * dist - 1.0)

    def derivatives(
        self, a: float, b: float, xc: np.ndarray, yc: np.ndarray
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        """d rc / d a, d b, d xc, d yc (each for each sphere)."""
        m = self.lens.model
        dn, xn, yn = self._dn(xc, yc)
        s = self.axis.s(xc, yc)
        wv = np.maximum(a + b * s, 1e-9)
        dist = np.maximum(dn / wv, 1.0 + 1e-6)
        drc = -self.lens.f * dist / (dist * dist - 1.0) ** 1.5
        dd_a = -dn / (wv * wv)
        dd_b = dd_a * s
        dd_x = xn / (m.fx_px * dn) / wv + dd_a * b * self.axis.ux / self.axis.scale
        dd_y = yn / (m.fy_px * dn) / wv + dd_a * b * self.axis.uy / self.axis.scale
        return drc * dd_a, drc * dd_b, drc * dd_x, drc * dd_y

    def start(self, xc: np.ndarray, yc: np.ndarray, rc: np.ndarray) -> tuple[float, float]:
        """``a``, ``b`` of the least-squares line of the inverse depth of start spheres."""
        dn, _, _ = self._dn(xc, yc)
        dist = np.sqrt(1.0 + (self.lens.f / np.maximum(rc, 1e-3)) ** 2)
        wv = dn / dist
        s = self.axis.s(xc, yc)
        if len(s) >= 2 and float(np.ptp(s)) > 1e-6:
            b, a = np.polyfit(s, wv, 1)
            return float(a), float(b)
        return float(np.mean(wv)), 0.0


def unshaded(image: np.ndarray, circles: list[tuple[float, float, float]]) -> list[int]:
    """The indices of the circles ``(x, y, r)`` whose image does not show the shading of a lit
    sphere (``SHADED_FREE_MIN``; also a circle without an own inner part in the image)."""
    img = np.asarray(image)
    h, w = img.shape[:2]
    out = []
    for k, (x, y, r) in enumerate(circles):
        x0, x1 = max(0, math.floor(x - r)), min(w, math.ceil(x + r) + 1)
        y0, y1 = max(0, math.floor(y - r)), min(h, math.ceil(y + r) + 1)
        if x1 <= x0 or y1 <= y0 or not r > SHADED_BAND_PX:
            out.append(k)
            continue
        yy, xx = np.mgrid[y0:y1, x0:x1]
        own = (xx - x) ** 2 + (yy - y) ** 2 <= (r - SHADED_BAND_PX) ** 2
        for j, (ox, oy, orr) in enumerate(circles):
            if j != k:
                own &= (xx - ox) ** 2 + (yy - oy) ** 2 > orr * orr
        n = int(np.count_nonzero(own))
        if n == 0 or np.count_nonzero(img[y0:y1, x0:x1][own] < SHADED_LEVEL) < SHADED_FREE_MIN * n:
            out.append(k)
    return out


def _places(circles: list[tuple[float, float, float]], idx: list[int]) -> int:
    """The number of the places of the circles ``idx``: circles whose centres are nearer than
    the radius are one place (stage 1 can start two circles on one saturated image)."""
    groups: list[list[int]] = []
    for k in idx:
        x, y, r = circles[k]
        near = [
            g
            for g in groups
            if any(math.hypot(x - circles[j][0], y - circles[j][1]) < r for j in g)
        ]
        merged = [k] + [j for g in near for j in g]
        groups = [g for g in groups if g not in near] + [merged]
    return len(groups)


def fit_overlap(
    image: np.ndarray,
    mask: np.ndarray,
    *,
    r_min: float,
    r_max: float,
    n_max: int,
    use: np.ndarray | None = None,
    background: float = 0.0,
    camera_model: CameraModel | None = None,
    start: list[tuple[float, float, float]] | None = None,
    mismatch_max: float = math.inf,
    unshaded_max: int | None = None,
    radius_margin: float | None = None,
    may_fit: Callable[[], bool] | None = None,
) -> OverlapFit | None:
    """Fit ``n`` ball images of one ball to one bright area (see the module text).

    ``image``: 2-D grey levels (255 is saturated). ``mask``: the pixels of the area (bool, the
    shape of the image). ``r_min``, ``r_max``: the range of the radius. ``n_max``: the most
    images (the flashes of the frame). ``use``: the pixels that the fit may use (None: all).
    ``background``: the first value of the background level. ``camera_model``: the lens (None:
    the nominal lens). ``start``: start circles (x, y, r) instead of stage 1 (tests).
    ``mismatch_max``: stop after stage 1 if its area of disagreement (relative to pi r^2) is
    more (the area is not a chain of discs). ``unshaded_max``: stop after stage 1 if more of
    its circles than this do not show the shading of a lit sphere (``unshaded``; None: no
    test; the start can have two circles on one image: circles nearer than a radius count as
    one). ``radius_margin``: stop after stage 1 if a radius of its circles is outside
    ``r_min`` x (1 - margin) to ``r_max`` x (1 + margin) (None: no test). ``may_fit``: called
    before stage 2 (the slow part); stop if it gives False. Gives ``None`` if the area is too
    small, stage 1 stops, or the fit fails.
    """
    img = np.asarray(image)
    if img.ndim != 2 or mask.shape != img.shape:
        raise ValueError("fit_overlap needs a 2-D image and a mask of the same shape")
    h, w = img.shape
    ys, xs = np.nonzero(mask)
    if xs.size < 50:
        return None
    pad = int(math.ceil(WINDOW_OUT_PX + 2.0))
    x0, x1 = max(0, int(xs.min()) - pad), min(w, int(xs.max()) + pad + 1)
    y0, y1 = max(0, int(ys.min()) - pad), min(h, int(ys.max()) + pad + 1)
    if start is None:
        got = _outline_start(mask[y0:y1, x0:x1], x0, y0, r_min, r_max, n_max, (h, w))
        if got is None:
            return None
        circles, axis, mismatch = got
        if mismatch > mismatch_max:
            return None
    else:
        circles = list(start)
        sx = np.array([c[0] for c in circles])
        sy = np.array([c[1] for c in circles])
        ax = _axis(sx, sy) if len(circles) >= 2 else (float(sx[0]), float(sy[0]), 1.0, 0.0)
        axis = _Axis(ax[0], ax[1], ax[2], ax[3], float(np.mean([c[2] for c in circles])))
        mismatch = math.nan
    if radius_margin is not None and not all(
        r_min * (1.0 - radius_margin) <= c[2] <= r_max * (1.0 + radius_margin) for c in circles
    ):
        return None
    if unshaded_max is not None:
        # Stage 1 can start two circles on one image: one of each pair nearer than half a
        # radius (else each hides the other), and circles nearer than a radius are one place.
        single: list[tuple[float, float, float]] = []
        for c in circles:
            if all(math.hypot(c[0] - o[0], c[1] - o[1]) >= 0.5 * c[2] for o in single):
                single.append(c)
        if _places(single, unshaded(img, single)) > unshaded_max:
            return None
    if may_fit is not None and not may_fit():
        return None
    lens = shading._Lens.of(camera_model, img.shape)
    spheres = [shading._start_centre(lens, cx, cy, r) for cx, cy, r in circles]
    coarse = ((COARSE_GRID, ITERATIONS),)
    got2 = None
    for _ in range(PRUNE_PASSES + 1):
        got2 = _shading_fit(img, use, background, lens, spheres, axis, coarse)
        if got2 is None:
            return None
        fitted, keep, _ = got2
        if all(keep) or not any(keep):
            break
        # A sphere that the image does not need (a weak brightness, or the same image as an
        # other sphere): the coarse fit again without it, from the fitted values.
        spheres = [s for s, k in zip(fitted.spheres, keep, strict=True) if k]
        circles = [c for c, k in zip(circles, keep, strict=True) if k]
    assert got2 is not None
    fitted, _, p = got2
    fine = ((shading.SUPERSAMPLE, FINE_ITERATIONS),)
    final = _shading_fit(img, use, background, lens, list(fitted.spheres), axis, fine, p)
    if final is None:
        return None
    return _with_start(final[0], circles, mismatch)


def _with_start(fit: OverlapFit, circles: list[tuple[float, float, float]], mismatch: float):
    return OverlapFit(
        balls=fit.balls,
        start=tuple(circles),
        outline_mismatch=mismatch,
        rms_dn=fit.rms_dn,
        robust_dn=fit.robust_dn,
        noise_dn=fit.noise_dn,
        iterations=fit.iterations,
        converged=fit.converged,
        pixels=fit.pixels,
        spheres=fit.spheres,
    )


def _shading_fit(
    img: np.ndarray,
    use: np.ndarray | None,
    background: float,
    lens: shading._Lens,
    spheres: list[tuple[float, float, float]],
    axis: _Axis,
    phases: tuple[tuple[int, int], ...],
    p_start: np.ndarray | None = None,
) -> tuple[OverlapFit, list[bool], np.ndarray] | None:
    """Stage 2 from the start spheres (xc, yc, rc), or from all the parameters ``p_start`` of an
    earlier fit of the same spheres. ``phases``: for each phase the samples across a pixel near
    an outline and the most iterations. Returns the fit, for each sphere if the image needs it
    (``PRUNE_AMPLITUDE_FRACTION``, ``PRUNE_STEP_D``), and the parameters."""
    n = len(spheres)
    h, w = img.shape
    law = _Law(lens, axis)
    circles = []
    for xc, yc, rc in spheres:
        o = shading._outline(lens, np.array([xc, yc, rc, 0.0, 0.0, 0.0]))
        circles.append(o if o is not None else (xc, yc, rc))
    reach = max(c[2] for c in circles) + WINDOW_OUT_PX
    bx0 = max(0, math.floor(min(c[0] for c in circles) - reach))
    bx1 = min(w, math.ceil(max(c[0] for c in circles) + reach) + 1)
    by0 = max(0, math.floor(min(c[1] for c in circles) - reach))
    by1 = min(h, math.ceil(max(c[1] for c in circles) + reach) + 1)
    if bx1 - bx0 < 5 or by1 - by0 < 5:
        return None
    yy, xx = np.mgrid[by0:by1, bx0:bx1]
    dist = np.stack([np.hypot(xx - cx, yy - cy) - r for cx, cy, r in circles])  # (n, h, w)
    near = np.min(dist, axis=0)
    sel = near <= WINDOW_OUT_PX
    if use is not None:
        sel &= use[by0:by1, bx0:bx1]
    outline = np.min(np.abs(dist), axis=0)
    # Far from each outline, one pixel of each DEEP_GRID x DEEP_GRID (the light changes slowly).
    deep = (near < 0.0) & (outline > DEEP_PX)
    sel &= ~(deep & ((xx % DEEP_GRID != 0) | (yy % DEEP_GRID != 0)))
    px = xx[sel].astype(np.float64)
    py = yy[sel].astype(np.float64)
    obs = img[by0:by1, bx0:bx1][sel].astype(np.float64)
    m = obs.size
    if m < 50 * n:
        return None
    sat = obs >= 255.0
    cxw, cyw = 0.5 * (bx0 + bx1 - 1), 0.5 * (by0 + by1 - 1)
    half = max(1.0, 0.5 * math.hypot(bx1 - bx0, by1 - by0))
    bu, bv = (px - cxw) / half, (py - cyw) / half
    near_px = near[sel]
    own = [dist[k][sel] for k in range(n)]
    outside = near_px > 1.5
    bg0 = float(np.median(obs[outside])) if np.count_nonzero(outside) > 20 else background
    amps = []
    for k in range(n):
        alone = own[k] < -0.2 * circles[k][2]
        for j in range(n):
            if j != k:
                alone &= own[j] > 0.0
        vals = obs[alone] if np.count_nonzero(alone) > 10 else obs[own[k] < 0.0]
        amps.append(max(float(np.percentile(vals, 95)) - bg0, 10.0) if vals.size else 100.0)
    # The parameters: xc_k, yc_k (2 n), a, b (the law), the light (3), A_k (n), B, Bx, By.
    i_ab, i_l, i_a = 2 * n, 2 * n + 2, 2 * n + 5
    i_b = 3 * n + 5
    n_par = 3 * n + 8
    sc = np.array([[s[0], s[1]] for s in spheres], dtype=np.float64)
    a0, b0 = law.start(sc[:, 0], sc[:, 1], np.array([s[2] for s in spheres]))
    p = np.zeros(n_par)
    p[:i_ab] = sc.ravel()
    p[i_ab], p[i_ab + 1] = a0, b0
    p[i_a:i_b] = amps
    p[i_b] = bg0
    if p_start is not None:
        p = np.array(p_start, dtype=np.float64)

    def geometry(q: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        c = q[:i_ab].reshape(n, 2)
        return c, law.rc(q[i_ab], q[i_ab + 1], c[:, 0], c[:, 1])

    def balls_of(q: np.ndarray, grid: tuple[np.ndarray, np.ndarray]) -> list[_Ball]:
        c, rk = geometry(q)
        out = []
        for k in range(n):
            d = np.hypot(px - c[k, 0], py - c[k, 1])
            idx = np.flatnonzero(d <= rk[k] * 1.02 + shading.EDGE_BAND_PX + 3.0)
            pk = np.array([c[k, 0], c[k, 1], rk[k], 0.0, 0.0, 0.0])
            out.append(_Ball(idx, shading._samples(lens, px[idx], py[idx], pk, grid)))
        return out

    def sphere_params(q: np.ndarray, k: int, c: np.ndarray, rk: np.ndarray):
        dk = 1.0 / math.sin(math.atan(max(float(rk[k]), 1e-3) / lens.f))
        lrel = q[i_l : i_l + 3] / dk
        return np.array([c[k, 0], c[k, 1], rk[k], lrel[0], lrel[1], lrel[2]]), dk

    def model(q: np.ndarray, balls: list[_Ball]) -> np.ndarray:
        c, rk = geometry(q)
        val = q[i_b] + q[i_b + 1] * bu + q[i_b + 2] * bv
        for k, ball in enumerate(balls):
            pk, _ = sphere_params(q, k, c, rk)
            val[ball.idx] += q[i_a + k] * shading._shade(lens, ball.samples, pk)[0]
        return val

    def residuals(val: np.ndarray) -> np.ndarray:
        res = obs - np.minimum(val, 255.0)
        res[(val >= 255.0) & sat] = 0.0
        return res

    def cost_of(res: np.ndarray) -> float:
        return float(np.sum(shading._robust(res) * res * res))

    def jacobian(q: np.ndarray, balls: list[_Ball]) -> tuple[np.ndarray, np.ndarray]:
        c, rk = geometry(q)
        d_a, d_b, d_x, d_y = law.derivatives(q[i_ab], q[i_ab + 1], c[:, 0], c[:, 1])
        # The transposed Jacobian (one row for each parameter): the rows of one parameter are
        # contiguous, thus the writes of the pixels of one sphere are fast.
        jac = np.zeros((n_par, m))
        val = q[i_b] + q[i_b + 1] * bu + q[i_b + 2] * bv
        for k, ball in enumerate(balls):
            pk, dk = sphere_params(q, k, c, rk)
            sh, jl = shading._shade(lens, ball.samples, pk, light_jac=True)
            assert jl is not None
            amp = q[i_a + k]
            val[ball.idx] += amp * sh
            derivs = []
            for j in range(3):
                qq = pk.copy()
                qq[j] += _GEOMETRY_STEP_PX
                moved = shading._shade(lens, ball.samples, qq)[0]
                derivs.append(amp * (moved - sh) / _GEOMETRY_STEP_PX)
            dr = derivs[2]
            jac[2 * k, ball.idx] = derivs[0] + dr * d_x[k]
            jac[2 * k + 1, ball.idx] = derivs[1] + dr * d_y[k]
            jac[i_ab, ball.idx] += dr * d_a[k]
            jac[i_ab + 1, ball.idx] += dr * d_b[k]
            jac[i_l : i_l + 3, ball.idx] += (amp / dk) * jl.T
            jac[i_a + k, ball.idx] = sh
        jac[i_b] = 1.0
        jac[i_b + 1] = bu
        jac[i_b + 2] = bv
        jac[:, val >= 255.0] = 0.0
        return jac, val

    lam = 1e-3
    converged = False
    it = 0
    jtj = np.eye(n_par)
    for grid_n, max_it in phases:
        grid = shading.sub_grid(grid_n)
        balls = balls_of(p, grid)
        at = geometry(p)
        converged = False
        for _ in range(max_it):
            it += 1
            jac, val = jacobian(p, balls)
            res = residuals(val)
            wts = shading._robust(res)
            jtw = jac * wts
            jtj = jtw @ jac.T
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
                if not np.all(np.isfinite(q)):
                    lam *= 10.0
                    continue
                cq, rq = geometry(q)
                if np.any(rq <= 1.0) or not np.all(np.isfinite(rq)):
                    lam *= 10.0
                    continue
                new_cost = cost_of(residuals(model(q, balls)))
                if new_cost <= cost:
                    accepted = step
                    p = q
                    lam = max(lam / 10.0, 1e-9)
                    break
                lam *= 10.0
            if accepted is None:
                converged = True
                break
            # The samples of the outline band are made again after a large move.
            cq, rq = geometry(p)
            if max(float(np.max(np.abs(cq - at[0]))), float(np.max(np.abs(rq - at[1])))) > (
                RESAMPLE_PX
            ):
                balls = balls_of(p, grid)
                at = (cq, rq)
            if (
                float(np.max(np.abs(accepted[:i_ab]))) < CONVERGED_PX
                or cost - new_cost <= COST_RTOL * cost
            ):
                converged = True
                break
    # The uncertainty with the samples of the last phase (the grid of step 6a in the fine phase).
    balls = balls_of(p, grid)
    jac, val = jacobian(p, balls)
    res = residuals(val)
    jtw = jac * shading._robust(res)
    jtj = jtw @ jac.T
    res = residuals(val)
    used = ~((val >= 255.0) & sat)
    n_used = int(used.sum())
    if n_used < 50:
        return None
    rms = float(np.sqrt(np.mean(res[used] ** 2)))
    robust_dn = float(1.4826 * np.median(np.abs(res[used])))
    # The pseudo-inverse: a sphere that the image does not need (the same image twice, before
    # the pruning) makes the normal equations singular; its own block is then not finite or
    # large, and the pruning removes it.
    cov = np.linalg.pinv(jtj, hermitian=True) * rms * rms
    c, rk = geometry(p)
    d_a, d_b, d_x, d_y = law.derivatives(p[i_ab], p[i_ab + 1], c[:, 0], c[:, 1])
    outlines = []
    for k in range(n):
        o = shading._outline(lens, np.array([c[k, 0], c[k, 1], rk[k], 0.0, 0.0, 0.0]))
        if o is None:
            return None
        outlines.append(o)
    win = img[by0:by1, bx0:bx1].astype(np.float64)
    dist_f = np.stack([np.hypot(xx - ox, yy - oy) - orr for ox, oy, orr in outlines])
    smooth = (
        (np.min(dist_f, axis=0) < -NOISE_OUTLINE_PX)
        & (np.min(np.abs(dist_f), axis=0) > NOISE_OUTLINE_PX)
        & (img[by0:by1, bx0:bx1] < 255)
    )
    noise = shading._noise_dn(win, smooth)
    out: list[OverlapBall] = []
    for k in range(n):
        ox, oy, orr = outlines[k]
        block = cov[2 * k : 2 * k + 2, 2 * k : 2 * k + 2]
        if not np.all(np.isfinite(block)):
            return None
        c_sig = math.sqrt(max(0.0, float(np.linalg.eigvalsh(block)[-1])))
        grad = np.zeros(n_par)
        grad[i_ab], grad[i_ab + 1] = d_a[k], d_b[k]
        grad[2 * k], grad[2 * k + 1] = d_x[k], d_y[k]
        r_sig = math.sqrt(max(0.0, float(grad @ cov @ grad)))
        others = [outlines[j] for j in range(n) if j != k]
        overlap, free_arc = _cover(ox, oy, orr, others)
        step = min(
            (math.hypot(ox - qx, oy - qy) / (2.0 * orr) for qx, qy, _ in others),
            default=math.inf,
        )
        mine = (np.hypot(px - ox, py - oy) <= orr) & used
        rob = (
            float(1.4826 * np.median(np.abs(res[mine])))
            if np.count_nonzero(mine) > 10
            else math.nan
        )
        out.append(
            OverlapBall(
                x=ox,
                y=oy,
                r=orr,
                centre_sigma_px=c_sig,
                r_sigma_px=r_sig,
                amplitude=float(p[i_a + k]),
                overlap=overlap,
                step_d=step,
                robust_dn=rob,
                free_arc_deg=free_arc,
            )
        )
    keep = _needed(out)
    fit = OverlapFit(
        balls=tuple(out),
        start=(),
        outline_mismatch=math.nan,
        rms_dn=rms,
        robust_dn=robust_dn,
        noise_dn=noise,
        iterations=it,
        converged=converged,
        pixels=n_used,
        spheres=tuple((float(c[k, 0]), float(c[k, 1]), float(rk[k])) for k in range(n)),
    )
    return fit, keep, p


def _needed(balls: list[OverlapBall]) -> list[bool]:
    """For each sphere, if the image needs it: not if its brightness is less than
    ``PRUNE_AMPLITUDE_FRACTION`` x the median brightness, and of two spheres nearer than
    ``PRUNE_STEP_D`` ball diameters only the brighter one."""
    n = len(balls)
    if n < 2:
        return [True] * n
    amps = np.array([b.amplitude for b in balls])
    med = float(np.median(amps))
    keep = [bool(a >= PRUNE_AMPLITUDE_FRACTION * med) for a in amps]
    for i in range(n):
        for j in range(i + 1, n):
            if not (keep[i] and keep[j]):
                continue
            bi, bj = balls[i], balls[j]
            if math.hypot(bi.x - bj.x, bi.y - bj.y) < PRUNE_STEP_D * (bi.r + bj.r):
                if amps[i] >= amps[j]:
                    keep[j] = False
                else:
                    keep[i] = False
    return keep


def _cover(
    x: float, y: float, r: float, others: list[tuple[float, float, float]]
) -> tuple[float, float]:
    """The part of the disc ``(x, y, r)`` that the other discs cover (a grid of 24 x 24 points)
    and the angle of its outline outside the other discs (360 points)."""
    if not others:
        return 0.0, 360.0
    g = (np.arange(24) + 0.5) / 24.0 * 2.0 - 1.0
    gx, gy = np.meshgrid(g, g)
    inside = gx * gx + gy * gy <= 1.0
    qx, qy = x + r * gx[inside], y + r * gy[inside]
    a = np.linspace(0.0, 2.0 * math.pi, 360, endpoint=False)
    ex, ey = x + r * np.cos(a), y + r * np.sin(a)
    covered = np.zeros(qx.shape, dtype=bool)
    hidden = np.zeros(ex.shape, dtype=bool)
    for ox, oy, orr in others:
        covered |= (qx - ox) ** 2 + (qy - oy) ** 2 < orr * orr
        hidden |= (ex - ox) ** 2 + (ey - oy) ** 2 < orr * orr
    return float(covered.mean()), float(360.0 - hidden.sum())
