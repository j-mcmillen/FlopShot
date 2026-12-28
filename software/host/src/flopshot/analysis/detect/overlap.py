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
   ``COUNT_MARGIN_FRACTION`` x pi r^2. Stage 1 stops early, without a result, for an area that
   is too narrow for a ball image, and at a candidate of ``RUNAWAY_FROM`` discs or more with a
   very large disc if no candidate before it passes the gates of the start (detector 1.9.0,
   issue #370; only with ``radius_margin``).
2. Fit (``_shading_fit``): Levenberg-Marquardt with the robust weight of step 6a (Huber,
   ``shading.HUBER_DN``) on the grey levels of the pixels of the area and its border. First
   with 2 x 2 samples in each pixel near an outline (``COARSE_GRID``), with the removal of a
   sphere that the image does not need (a weak brightness, or the same image twice) and a new
   fit without it; then at most ``FINE_ITERATIONS`` iterations with the 4 x 4 samples of step
   6a. The
   parameters: the centre of each sphere (2 n), the radius law (2), the light (3), the
   brightness of each image (n), and the background plane (3). The model of one sphere is the
   model of step 6a (``shading.make_samples`` and ``shading.shade_samples``).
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
from flopshot.analysis.levenberg import Normal, Rules, Step, minimise

# --- First values (vision-design.md section 7.3, step 12) ---------------------------------------

#: Stage 1: the most outline points of the start fit, its iterations, the robust weight of an
#: outline point (px) and the margin of the count (relative to the area of one ball image).
OUTLINE_POINTS_MAX = 720
OUTLINE_ITERATIONS = 25
OUTLINE_HUBER_PX = 1.5
COUNT_MARGIN_FRACTION = 0.03
#: Stage 1, the early stop (detector 1.9.0, issue #370; only with ``radius_margin``): stop at a
#: candidate of ``RUNAWAY_FROM`` discs or more with a disc larger than ``RUNAWAY_RADIUS_FACTOR``
#: x ``r_max``, if no candidate before it passes the gates of the start (``_start_passes``). The
#: straight side of a bar, a tee or a club pulls the discs to very large radii. One to three
#: discs on a long chain can do the same, thus the test starts at four. A very large disc alone
#: does not show that the area is not a chain: on 2 or 3 ball images with a tee, a candidate of
#: 4 discs or more has a spare disc, and this disc can get a very large radius. There a candidate
#: before it passes the gates, and stage 1 continues (vision-design.md section 7.3, step 12).
RUNAWAY_FROM = 4
RUNAWAY_RADIUS_FACTOR = 5.0
#: The rules of the loop of the start fit (``analysis.levenberg``).
_OUTLINE_RULES = Rules(
    iterations=OUTLINE_ITERATIONS,
    trials=8,
    lam_start=1e-2,
    lam_min=1e-9,
    accept="<=",
    singular="stop",
)
#: Stage 2: the most iterations of the first phase, the step of each centre under which a phase
#: stops (px), and the relative decrease of the cost under which a phase stops.
ITERATIONS = 30
CONVERGED_PX = 2e-3
COST_RTOL = 1e-5
#: The first phase uses a grid of COARSE_GRID x COARSE_GRID samples in a pixel near an
#: outline (faster); the second phase the grid of step 6a, at most FINE_ITERATIONS times.
COARSE_GRID = 1
FINE_ITERATIONS = 4
#: The first damping of each fit of stage 2 (``_shading_rules``).
_SHADING_LAM_START = 1e-3
#: Stopping tolerances for the coarse first phase when followed by the fine phase.
_COARSE_COST_RTOL = 1e-3
_COARSE_CONVERGED_PX = 0.03
#: The pixels of the fit: within ``WINDOW_OUT_PX`` of a disc. Farther than ``DEEP_PX`` inside a
#: disc and from each outline, one pixel of each ``DEEP_GRID`` x ``DEEP_GRID``.
WINDOW_OUT_PX = shading.WINDOW_OUT_PX
DEEP_PX = 4.0
DEEP_GRID = 3
#: The noise of the image: the pixels inside a disc and at least this far from each outline.
NOISE_OUTLINE_PX = 3.0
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
    #: The pixel noise of the image inside the discs (``shading.pixel_noise_dn``), or its
    #: replacement if ``noise_replaced``.
    noise_dn: float
    iterations: int
    converged: bool
    pixels: int
    #: The sphere parameters of each ball (``xc``, ``yc``, ``rc`` of ``shading``).
    spheres: tuple[tuple[float, float, float], ...] = ()
    #: True if the noise estimate was at its floor (``shading.limit_noise_dn``).
    noise_replaced: bool = False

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
    n_pts = len(pts)
    n_par = 2 * n + 2
    p = np.concatenate([centres.ravel(), [a, b]])
    px_pts = np.ascontiguousarray(pts[:, 0])
    py_pts = np.ascontiguousarray(pts[:, 1])
    px_col = px_pts[:, None]
    py_col = py_pts[:, None]
    rows = np.arange(n_pts)
    dx_buf = np.empty((n_pts, n), dtype=np.float64)
    dy_buf = np.empty((n_pts, n), dtype=np.float64)
    d_buf = np.empty((n_pts, n), dtype=np.float64)
    jtj_buf = np.empty((n_par, n_par), dtype=np.float64)
    g_buf = np.empty(n_par, dtype=np.float64)
    mx, my, ux, uy, inv_scale = axis.mx, axis.my, axis.ux, axis.uy, 1.0 / axis.scale
    ux_s = ux * inv_scale
    uy_s = uy * inv_scale
    ar = np.arange(n)

    def residuals(q: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        c = q[: 2 * n].reshape(n, 2)
        s = ((c[:, 0] - mx) * ux + (c[:, 1] - my) * uy) * inv_scale
        r = q[2 * n] + q[2 * n + 1] * s
        np.subtract(px_col, c[None, :, 0], out=dx_buf)
        np.subtract(py_col, c[None, :, 1], out=dy_buf)
        np.multiply(dx_buf, dx_buf, out=d_buf)
        np.multiply(dy_buf, dy_buf, out=dx_buf)
        np.add(d_buf, dx_buf, out=d_buf)
        np.sqrt(d_buf, out=d_buf)
        np.subtract(d_buf, r[None, :], out=d_buf)
        k = np.argmin(d_buf, axis=1)
        ek = d_buf[rows, k]
        return ek, k, ek + r[k], s

    def weights(res: np.ndarray) -> np.ndarray:
        a_ = np.abs(res)
        return np.where(a_ <= OUTLINE_HUBER_PX, 1.0, OUTLINE_HUBER_PX / np.maximum(a_, 1e-9))

    # The state of the fit: the residuals, the disc of each point, its distance from the centre
    # of the disc, ``s`` of each disc, the weights and the cost.
    def state_at(q: np.ndarray) -> tuple:
        res, k, d, s = residuals(q)
        w = weights(res)
        return res, k, d, s, w, float(np.sum(w * res * res))

    def linearise(p: np.ndarray, state: tuple) -> Normal:
        res, k, d, s, w, cost = state
        c = p[: 2 * n].reshape(n, 2)
        bb = float(p[2 * n + 1])
        dd = np.maximum(d, 1e-9)
        jx = -(px_pts - c[k, 0]) / dd - bb * ux_s
        jy = -(py_pts - c[k, 1]) / dd - bb * uy_s
        jb = -s[k]
        wjx = w * jx
        wjy = w * jy
        wr = w * res
        jtj_buf.fill(0.0)
        jtj_buf[2 * ar, 2 * ar] = np.bincount(k, weights=wjx * jx, minlength=n)
        jtj_buf[2 * ar + 1, 2 * ar + 1] = np.bincount(k, weights=wjy * jy, minlength=n)
        xy_v = np.bincount(k, weights=wjx * jy, minlength=n)
        jtj_buf[2 * ar, 2 * ar + 1] = xy_v
        jtj_buf[2 * ar + 1, 2 * ar] = xy_v
        ja_x = -np.bincount(k, weights=wjx, minlength=n)
        ja_y = -np.bincount(k, weights=wjy, minlength=n)
        jb_x = np.bincount(k, weights=wjx * jb, minlength=n)
        jb_y = np.bincount(k, weights=wjy * jb, minlength=n)
        jtj_buf[2 * ar, 2 * n] = ja_x
        jtj_buf[2 * n, 2 * ar] = ja_x
        jtj_buf[2 * ar + 1, 2 * n] = ja_y
        jtj_buf[2 * n, 2 * ar + 1] = ja_y
        jtj_buf[2 * ar, 2 * n + 1] = jb_x
        jtj_buf[2 * n + 1, 2 * ar] = jb_x
        jtj_buf[2 * ar + 1, 2 * n + 1] = jb_y
        jtj_buf[2 * n + 1, 2 * ar + 1] = jb_y
        w_sum = float(np.sum(w))
        w_jb = float(np.sum(w * jb))
        jtj_buf[2 * n, 2 * n] = w_sum
        jtj_buf[2 * n, 2 * n + 1] = -w_jb
        jtj_buf[2 * n + 1, 2 * n] = -w_jb
        jtj_buf[2 * n + 1, 2 * n + 1] = float(np.sum(w * jb * jb))
        g_buf[0 : 2 * n : 2] = -np.bincount(k, weights=wjx * res, minlength=n)
        g_buf[1 : 2 * n : 2] = -np.bincount(k, weights=wjy * res, minlength=n)
        g_buf[2 * n] = float(np.sum(wr))
        g_buf[2 * n + 1] = -float(np.sum(wr * jb))
        return Normal(jtj_buf, g_buf, np.diag(jtj_buf) + 1e-6, cost)

    def trial(q: np.ndarray) -> tuple[float, tuple]:
        state = state_at(q)
        return state[-1], state

    def finished(s: Step) -> str | None:
        return "converged" if s.cost_before - s.cost <= 1e-6 * s.cost_before else None

    fit = minimise(p, state_at(p), linearise, trial, finished, _OUTLINE_RULES)
    p, res = fit.p, fit.state[0]
    c = p[: 2 * n].reshape(n, 2)
    robust = float(1.4826 * np.median(np.abs(res)))
    return c, float(p[2 * n]), float(p[2 * n + 1]), robust


def _disc_union(
    shape: tuple[int, int], x0: int, y0: int, circles: list[tuple[float, float, float]]
) -> np.ndarray:
    h, w = shape
    out = np.zeros(shape, dtype=bool)
    xs = np.arange(x0, x0 + w, dtype=np.float64)
    ys = np.arange(y0, y0 + h, dtype=np.float64)
    for cx, cy, r in circles:
        if not math.isfinite(cx + cy + r):
            continue
        ar = abs(r)
        bx0 = max(0, math.floor(cx - ar) - x0)
        bx1 = min(w, math.ceil(cx + ar) + 1 - x0)
        by0 = max(0, math.floor(cy - ar) - y0)
        by1 = min(h, math.ceil(cy + ar) + 1 - y0)
        if bx0 >= bx1 or by0 >= by1:
            continue
        dx2 = (xs[bx0:bx1] - cx) ** 2
        dy2 = (ys[by0:by1] - cy) ** 2
        out[by0:by1, bx0:bx1] |= (dy2[:, None] + dx2[None, :]) <= r * r
    return out


def _start_passes(
    circles: list[tuple[float, float, float]],
    mismatch: float,
    r_min: float,
    r_max: float,
    mismatch_max: float,
    radius_margin: float | None,
) -> bool:
    """The gates of the start circles (``fit_overlap``; also the early stop of
    ``_outline_start``): the area of disagreement is not more than ``mismatch_max`` (not tested
    if it is not known, ``nan``), and each radius is in ``r_min`` x (1 - margin) to ``r_max`` x
    (1 + margin) (``radius_margin`` None: no test of the radii)."""
    if mismatch > mismatch_max:
        return False
    return radius_margin is None or all(
        r_min * (1.0 - radius_margin) <= c[2] <= r_max * (1.0 + radius_margin) for c in circles
    )


def _outline_start(
    mask: np.ndarray,
    x0: int,
    y0: int,
    r_min: float,
    r_max: float,
    n_max: int,
    shape: tuple[int, int] | None = None,
    radius_margin: float | None = None,
    mismatch_max: float = math.inf,
) -> tuple[list[tuple[float, float, float]], _Axis, float] | None:
    """Stage 1: the start circles, the axis and the area of disagreement (relative to pi r^2).
    ``mask``: the area (bool) in a window whose top left pixel is ``(x0, y0)``. ``shape``: the
    shape of the image; the outline points on its edge are not used (a chain cut by the edge
    of the image: the edge is not the outline of a ball image). ``radius_margin`` and
    ``mismatch_max``: the gates of the caller for the result (``_start_passes``). With a
    ``radius_margin``, stage 1 stops early (the result is None) in two cases (None: no early
    stop):

    - Before the first fit, if half the width of the area across its axis is less than ``r_min``
      x (1 - margin): a chain that the edge of the image does not cut along its length is not
      narrower than one of its ball images. A chain that the edge cuts along its length can be
      narrower, and it stops here too. This does not change the output of the detector: step 12
      refuses a fit with a disc that the edge cuts (``classic._cut_by_the_edge``).
    - After the fit of a candidate of ``RUNAWAY_FROM`` discs or more, if the radius of a disc is
      more than ``RUNAWAY_RADIUS_FACTOR`` x ``r_max`` and no candidate before it passes the gates.
      If one passes, the area can be a chain: the loop continues, and the result is the result
      without the early stop."""
    ys, xs = np.nonzero(mask)
    if xs.size < 50:
        return None
    xs = xs.astype(np.float64) + x0
    ys = ys.astype(np.float64) + y0
    ax = _axis(xs, ys)
    half_width = _start_radius(xs, ys, ax)
    if radius_margin is not None and half_width < r_min * (1.0 - radius_margin):
        return None
    r0 = min(max(half_width, r_min), r_max)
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
    passed = False  # a candidate passes the gates of the caller
    for n in range(1, max(1, n_max) + 1):
        if n == 1 or t_hi <= t_lo:
            ts = np.full(n, 0.5 * (t_lo + t_hi))
        else:
            ts = np.linspace(t_lo, t_hi, n)
        centres = np.stack([axis.mx + ts * axis.ux, axis.my + ts * axis.uy], axis=1)
        c, a, b, _ = _union_fit(pts, centres, r0, 0.0, axis)
        radii = a + b * axis.s(c[:, 0], c[:, 1])
        if (
            radius_margin is not None
            and not passed
            and n >= RUNAWAY_FROM
            and not float(np.max(np.abs(radii))) <= RUNAWAY_RADIUS_FACTOR * r_max
        ):
            return None
        circles = [(float(cx), float(cy), float(r)) for (cx, cy), r in zip(c, radii, strict=True)]
        union = _disc_union(mask.shape, x0, y0, circles)
        mismatch = float(np.count_nonzero(union ^ mask)) / area
        best.append((mismatch, circles))
        passed = passed or _start_passes(
            circles, mismatch, r_min, r_max, mismatch_max, radius_margin
        )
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
class _PackedSamples:
    """Flattened samples when total count fits inside one shading chunk."""

    dx: np.ndarray
    dy: np.ndarray
    dz: np.ndarray
    weight: np.ndarray
    sample_ball_id: np.ndarray
    sample_slot: np.ndarray
    sample_pix: np.ndarray
    slices: tuple[tuple[int, int, np.ndarray], ...]
    n_slots: int


@dataclass(frozen=True, slots=True, eq=False)
class _BallSamples:
    """Per-sphere samples for a joint shading fit."""

    samples: tuple[shading.Samples, ...]
    pix_indices: tuple[np.ndarray, ...]
    across: float
    packed: _PackedSamples | None = None


def _window_frame(
    lens: shading.Lens, spheres: list[tuple[float, float, float]], shape: tuple[int, int]
) -> tuple[list[tuple[float, float, float]], int, int, int, int, float, float, float] | None:
    """Window bounds and background-plane coordinates for ``spheres``."""
    h, w = shape
    circles = []
    for xc, yc, rc in spheres:
        o = shading.outline_circle(lens, np.array([xc, yc, rc, 0.0, 0.0, 0.0]))
        circles.append(o if o is not None else (xc, yc, rc))
    reach = max(c[2] for c in circles) + WINDOW_OUT_PX
    bx0 = max(0, math.floor(min(c[0] for c in circles) - reach))
    bx1 = min(w, math.ceil(max(c[0] for c in circles) + reach) + 1)
    by0 = max(0, math.floor(min(c[1] for c in circles) - reach))
    by1 = min(h, math.ceil(max(c[1] for c in circles) + reach) + 1)
    if bx1 - bx0 < 5 or by1 - by0 < 5:
        return None
    cxw, cyw = 0.5 * (bx0 + bx1 - 1), 0.5 * (by0 + by1 - 1)
    half = max(1.0, 0.5 * math.hypot(bx1 - bx0, by1 - by0))
    return circles, bx0, bx1, by0, by1, cxw, cyw, half


def _prune_params(
    p: np.ndarray,
    keep: list[bool],
    old_frame: tuple[float, float, float],
    new_frame: tuple[float, float, float],
) -> np.ndarray:
    """Slice joint-fit parameters to ``keep`` spheres and remap background plane."""
    n = len(keep)
    keep_arr = np.asarray(keep, dtype=bool)
    c = p[: 2 * n].reshape(n, 2)[keep_arr].ravel()
    ab_l = p[2 * n : 2 * n + 5]
    amps = p[2 * n + 5 : 3 * n + 5][keep_arr]
    b0, bx0, by0 = float(p[3 * n + 5]), float(p[3 * n + 6]), float(p[3 * n + 7])
    cx_old, cy_old, half_old = old_frame
    cx_new, cy_new, half_new = new_frame
    b_new = b0 + bx0 * (cx_new - cx_old) / half_old + by0 * (cy_new - cy_old) / half_old
    bx_new = bx0 * (half_new / half_old)
    by_new = by0 * (half_new / half_old)
    return np.concatenate([c, ab_l, amps, [b_new, bx_new, by_new]])


@dataclass(frozen=True, slots=True, eq=False)
class _Law:
    """The radius law: the inverse depth of the sphere centres is linear along the axis,
    ``1 / Z = a + b s`` (units of the ball radius). For a point on a straight line, ``1 / Z`` is
    an affine function of its pinhole image position along the image of the line. The distance
    of the centre is ``Z |d|`` (``d`` the pinhole ray ``(xn, yn, 1)``) and the angular radius
    in pixels is ``rc = f / sqrt(dist^2 - 1)`` (the parameter of ``shading``)."""

    lens: shading.Lens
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
        xs = np.arange(x0, x1, dtype=np.float64)[None, :]
        ys = np.arange(y0, y1, dtype=np.float64)[:, None]
        own = (xs - x) ** 2 + (ys - y) ** 2 <= (r - SHADED_BAND_PX) ** 2
        for j, (ox, oy, orr) in enumerate(circles):
            if j != k:
                own &= (xs - ox) ** 2 + (ys - oy) ** 2 > orr * orr
        n = int(np.count_nonzero(own))
        if n == 0 or np.count_nonzero(img[y0:y1, x0:x1][own] < SHADED_LEVEL) < SHADED_FREE_MIN * n:
            out.append(k)
    return out


def _places(circles: list[tuple[float, float, float]], idx: list[int]) -> int:
    """The number of the places of the circles ``idx``: a circle whose centre is nearer than
    its radius to the first circle of a place is in that place (stage 1 can start two circles
    on one saturated image). Not a chain of places: the circles along a bar are many places."""
    anchors: list[int] = []
    for k in idx:
        x, y, r = circles[k]
        if not any(math.hypot(x - circles[j][0], y - circles[j][1]) < r for j in anchors):
            anchors.append(k)
    return len(anchors)


def fit_overlap(
    image: np.ndarray,
    mask: np.ndarray,
    *,
    r_min: float,
    r_max: float,
    n_max: int,
    box: tuple[int, int, int, int] | None = None,
    use: np.ndarray | shading.UseWindow | None = None,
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
    images (the flashes of the frame). ``box``: the box ``(x0, x1, y0, y1)`` of the area (the
    first pixel and the end of the columns, then of the rows) if the caller knows it; then
    ``mask`` has only the pixels of the box, and the area must touch each side of the box (a
    larger box can change the result). ``use``: the pixels that the fit may use (a bool image,
    or a function that gives them for a window, ``shading.UseWindow``; None: all).
    ``background``: the first value of the background level. ``camera_model``: the lens (None:
    the nominal lens). ``start``: start circles (x, y, r) instead of stage 1 (tests).
    ``mismatch_max``: stop after stage 1 if its area of disagreement (relative to pi r^2) is
    more (the area is not a chain of discs). ``unshaded_max``: stop after stage 1 if more of
    its circles than this do not show the shading of a lit sphere (``unshaded``; None: no
    test; the start can have two circles on one image: circles nearer than a radius count as
    one). ``radius_margin``: stop after stage 1 if a radius of its circles is outside
    ``r_min`` x (1 - margin) to ``r_max`` x (1 + margin), and stop stage 1 early for an area
    whose start will not pass these gates (``_outline_start``; None: no test). ``may_fit``: called
    before stage 2 (the slow part); stop if it gives False. Gives ``None`` if the area is too
    small, stage 1 stops, or the fit fails.
    """
    img = np.asarray(image)
    if img.ndim != 2:
        raise ValueError("fit_overlap needs a 2-D image")
    h, w = img.shape
    if box is None:
        if mask.shape != img.shape:
            raise ValueError("fit_overlap needs a mask of the shape of the image")
        ys, xs = np.nonzero(mask)
        if xs.size < 50:
            return None
        box = (int(xs.min()), int(xs.max()) + 1, int(ys.min()), int(ys.max()) + 1)
        mask = mask[box[2] : box[3], box[0] : box[1]]
    elif mask.shape != (box[3] - box[2], box[1] - box[0]):
        raise ValueError("fit_overlap needs a mask of the shape of the box")
    elif np.count_nonzero(mask) < 50:
        return None
    if start is None:
        pad = int(math.ceil(WINDOW_OUT_PX + 2.0))
        x0, x1 = max(0, box[0] - pad), min(w, box[1] + pad)
        y0, y1 = max(0, box[2] - pad), min(h, box[3] + pad)
        area = np.zeros((y1 - y0, x1 - x0), dtype=bool)
        area[box[2] - y0 : box[3] - y0, box[0] - x0 : box[1] - x0] = mask
        got = _outline_start(area, x0, y0, r_min, r_max, n_max, (h, w), radius_margin, mismatch_max)
        if got is None:
            return None
        circles, axis, mismatch = got
    else:
        circles = list(start)
        sx = np.array([c[0] for c in circles])
        sy = np.array([c[1] for c in circles])
        ax = _axis(sx, sy) if len(circles) >= 2 else (float(sx[0]), float(sy[0]), 1.0, 0.0)
        axis = _Axis(ax[0], ax[1], ax[2], ax[3], float(np.mean([c[2] for c in circles])))
        mismatch = math.nan
    if not _start_passes(circles, mismatch, r_min, r_max, mismatch_max, radius_margin):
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
    lens = shading.Lens.of(camera_model, img.shape)
    spheres = [shading.start_sphere(lens, cx, cy, r) for cx, cy, r in circles]
    coarse = ((COARSE_GRID, ITERATIONS),)
    got2 = None
    p_init: np.ndarray | None = None
    for prune_pass in range(PRUNE_PASSES + 1):
        got2 = _shading_fit(
            img,
            use,
            background,
            lens,
            spheres,
            axis,
            coarse,
            p_init,
            early_prune=prune_pass < PRUNE_PASSES,
            final=False,
        )
        if got2 is None:
            return None
        fitted, keep, p_out = got2
        if all(keep) or not any(keep) or prune_pass == PRUNE_PASSES:
            break
        # A sphere that the image does not need (a weak brightness, or the same image as an
        # other sphere): the coarse fit again without it, from the fitted values.
        old_win = _window_frame(lens, list(fitted.spheres), img.shape)
        kept_spheres = [s for s, k in zip(fitted.spheres, keep, strict=True) if k]
        new_win = _window_frame(lens, kept_spheres, img.shape)
        if old_win is not None and new_win is not None:
            p_init = _prune_params(p_out, keep, old_win[5:], new_win[5:])
        else:
            p_init = None
        spheres = kept_spheres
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
        noise_replaced=fit.noise_replaced,
    )


def _shading_rules(iterations: int, lam_start: float) -> Rules:
    """The rules of one phase of ``_shading_fit``."""
    return Rules(
        iterations=iterations,
        trials=10,
        lam_start=lam_start,
        lam_min=1e-9,
        accept="<=",
        singular="fail",
    )


def _shading_fit(
    img: np.ndarray,
    use: np.ndarray | shading.UseWindow | None,
    background: float,
    lens: shading.Lens,
    spheres: list[tuple[float, float, float]],
    axis: _Axis,
    phases: tuple[tuple[int, int], ...],
    p_start: np.ndarray | None = None,
    *,
    early_prune: bool = False,
    final: bool = True,
) -> tuple[OverlapFit, list[bool], np.ndarray] | None:
    """Stage 2 from the start spheres (xc, yc, rc), or from all the parameters ``p_start`` of an
    earlier fit of the same spheres. ``phases``: for each phase the samples across a pixel near
    an outline and the most iterations. Returns the fit, for each sphere if the image needs it
    (``PRUNE_AMPLITUDE_FRACTION``, ``PRUNE_STEP_D``), and the parameters."""
    n = len(spheres)
    h, w = img.shape
    law = _Law(lens, axis)
    win_frame = _window_frame(lens, spheres, (h, w))
    if win_frame is None:
        return None
    circles, bx0, bx1, by0, by1, cxw, cyw, half = win_frame
    bh, bw = by1 - by0, bx1 - bx0
    xs_w = np.arange(bx0, bx1, dtype=np.float64)
    ys_w = np.arange(by0, by1, dtype=np.float64)
    near = np.full((bh, bw), WINDOW_OUT_PX + 1.0, dtype=np.float64)
    outline = np.full((bh, bw), DEEP_PX + 1.0, dtype=np.float64)
    pad_dist = max(WINDOW_OUT_PX, DEEP_PX) + 1.0
    for cx, cy, r in circles:
        rk_box = r + pad_dist
        lx0 = max(0, math.floor(cx - rk_box) - bx0)
        lx1 = min(bw, math.ceil(cx + rk_box) + 1 - bx0)
        ly0 = max(0, math.floor(cy - rk_box) - by0)
        ly1 = min(bh, math.ceil(cy + rk_box) + 1 - by0)
        if lx0 >= lx1 or ly0 >= ly1:
            continue
        dk = np.sqrt((ys_w[ly0:ly1, None] - cy) ** 2 + (xs_w[None, lx0:lx1] - cx) ** 2) - r
        np.minimum(near[ly0:ly1, lx0:lx1], dk, out=near[ly0:ly1, lx0:lx1])
        np.minimum(outline[ly0:ly1, lx0:lx1], np.abs(dk), out=outline[ly0:ly1, lx0:lx1])
    sel = near <= WINDOW_OUT_PX
    if use is not None:
        sel &= shading.use_pixels(use, bx0, bx1, by0, by1)
    # Far from each outline, one pixel of each DEEP_GRID x DEEP_GRID (the light changes slowly).
    deep = (near < 0.0) & (outline > DEEP_PX)
    gx_skip = (np.arange(bx0, bx1) % DEEP_GRID != 0)[None, :]
    gy_skip = (np.arange(by0, by1) % DEEP_GRID != 0)[:, None]
    sel &= ~(deep & (gx_skip | gy_skip))
    iy, ix = np.nonzero(sel)
    px = xs_w[ix]
    py = ys_w[iy]
    obs = img[by0:by1, bx0:bx1][iy, ix].astype(np.float64)
    m = obs.size
    if m < 50 * n:
        return None
    sat = obs >= 255.0
    bu, bv = (px - cxw) / half, (py - cyw) / half
    # The parameters: xc_k, yc_k (2 n), a, b (the law), the light (3), A_k (n), B, Bx, By.
    i_ab, i_l, i_a = 2 * n, 2 * n + 2, 2 * n + 5
    i_b = 3 * n + 5
    n_par = 3 * n + 8
    if p_start is not None:
        p = np.array(p_start, dtype=np.float64)
    else:
        near_px = near[iy, ix]
        own = [np.sqrt((px - cx) ** 2 + (py - cy) ** 2) - r for cx, cy, r in circles]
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
        sc = np.array([[s[0], s[1]] for s in spheres], dtype=np.float64)
        a0, b0 = law.start(sc[:, 0], sc[:, 1], np.array([s[2] for s in spheres]))
        p = np.zeros(n_par)
        p[:i_ab] = sc.ravel()
        p[i_ab], p[i_ab + 1] = a0, b0
        p[i_a:i_b] = amps
        p[i_b] = bg0
    px_rays = lens.rays(px, py)
    f = lens.f
    fx_px = lens.model.fx_px
    fy_px = lens.model.fy_px
    cx_px = lens.model.cx_px
    cy_px = lens.model.cy_px

    def geometry(q: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        c = q[:i_ab].reshape(n, 2)
        return c, law.rc(q[i_ab], q[i_ab + 1], c[:, 0], c[:, 1])

    def balls_of(
        q: np.ndarray,
        grid: tuple[np.ndarray, np.ndarray],
        sub_cache: shading.SubRayCache | None = None,
    ) -> _BallSamples:
        c, rk = geometry(q)
        smps: list[shading.Samples] = []
        pix_idxs: list[np.ndarray] = []
        total_samp = 0
        for k in range(n):
            lim = rk[k] * 1.02 + shading.EDGE_BAND_PX + 3.0
            idx = np.flatnonzero((px - c[k, 0]) ** 2 + (py - c[k, 1]) ** 2 <= lim * lim)
            pk = np.array([c[k, 0], c[k, 1], rk[k], 0.0, 0.0, 0.0])
            c_rays = (px_rays[0][idx], px_rays[1][idx], px_rays[2][idx])
            s = shading.make_samples(
                lens,
                px[idx],
                py[idx],
                pk,
                grid,
                center_rays=c_rays,
                sub_cache=sub_cache,
                sub_indices=idx,
                edge_cache=None,
            )
            smps.append(s)
            pix_idxs.append(idx)
            total_samp += s.owner.size
        packed: _PackedSamples | None = None
        if 0 < total_samp <= shading.SHADE_CHUNK:
            dx_l = [s.rays[0] for s in smps]
            dy_l = [s.rays[1] for s in smps]
            dz_l = [s.rays[2] for s in smps]
            w_l = [s.weight for s in smps]
            sball_l: list[np.ndarray] = []
            sslot_l: list[np.ndarray] = []
            slices: list[tuple[int, int, np.ndarray]] = []
            slot_off = 0
            for k, (s, idx) in enumerate(zip(smps, pix_idxs, strict=True)):
                sball_l.append(np.full(s.owner.size, k, dtype=np.intp))
                sslot_l.append(s.owner + slot_off)
                n_px = s.n_pixels
                slices.append((slot_off, slot_off + n_px, idx))
                slot_off += n_px
            pix_flat_all = np.concatenate(pix_idxs)
            sample_slot_all = np.concatenate(sslot_l)
            packed = _PackedSamples(
                dx=np.concatenate(dx_l),
                dy=np.concatenate(dy_l),
                dz=np.concatenate(dz_l),
                weight=np.concatenate(w_l),
                sample_ball_id=np.concatenate(sball_l),
                sample_slot=sample_slot_all,
                sample_pix=pix_flat_all[sample_slot_all],
                slices=tuple(slices),
                n_slots=slot_off,
            )
        return _BallSamples(
            samples=tuple(smps),
            pix_indices=tuple(pix_idxs),
            across=math.sqrt(grid[0].size),
            packed=packed,
        )

    def _sphere_arrays(c: np.ndarray, rk: np.ndarray, across: float) -> tuple[np.ndarray, ...]:
        rc = np.maximum(rk, 1e-3)
        alpha = np.arctan(rc / f)
        sin_a = np.sin(alpha)
        dist = 1.0 / sin_a
        ux = (c[:, 0] - cx_px) / fx_px
        uy = (c[:, 1] - cy_px) / fy_px
        inv_r0 = 1.0 / np.sqrt(ux * ux + uy * uy + 1.0)
        c0x, c0y, c0z = ux * inv_r0, uy * inv_r0, inv_r0
        cx, cy, cz = dist * c0x, dist * c0y, dist * c0z
        active = rk > 1e-3
        dalpha_r = np.where(active, f / (f * f + rc * rc), 0.0)
        ddist_r = np.where(active, -dist * (f / rc) * dalpha_r, 0.0)
        half_band = 0.5 / (f * across)
        a_lo = alpha + half_band
        a_hi = alpha - half_band
        cos_lo = np.where(a_lo < math.pi, np.cos(a_lo), -2.0)
        cos_hi = np.where(a_hi > 0.0, np.cos(a_hi), 2.0)
        return (
            cx,
            cy,
            cz,
            c0x,
            c0y,
            c0z,
            dist,
            sin_a,
            alpha,
            inv_r0,
            dalpha_r,
            ddist_r,
            cos_lo,
            cos_hi,
        )

    jac_buf = np.empty((n_par, m), dtype=np.float64)
    shade_work = shading.ShadeWork()
    # The light of the last call of ``_eval_batch`` without derivatives. An accepted trial is
    # linearised at the same parameters directly after it: the derivatives then use this light
    # (issue #323; the same bits as a new calculation).
    last_light: tuple | None = None

    def _eval_batch(
        q: np.ndarray, balls: _BallSamples, *, need_jac: bool
    ) -> tuple[np.ndarray, np.ndarray | None]:
        nonlocal last_light
        known, last_light = last_light, None
        if known is not None and not (need_jac and known[0] is q and known[1] is balls):
            known = None
        c, rk = geometry(q)
        (
            cx,
            cy,
            cz,
            c0x,
            c0y,
            c0z,
            dist,
            sin_a,
            alpha,
            inv_r0,
            dalpha_r,
            ddist_r,
            cos_lo,
            cos_hi,
        ) = _sphere_arrays(c, rk, balls.across)
        amps = q[i_a:i_b]
        lx, ly, lz = float(q[i_l]), float(q[i_l + 1]), float(q[i_l + 2])
        jac: np.ndarray | None = None
        if need_jac:
            d_a, d_b, d_x, d_y = law.derivatives(q[i_ab], q[i_ab + 1], c[:, 0], c[:, 1])
            jac = jac_buf
            jac[:i_b] = 0.0
            jac[i_b] = 1.0
            jac[i_b + 1] = bu
            jac[i_b + 2] = bv
            ab_0 = jac[i_ab]
            ab_1 = jac[i_ab + 1]
            l_0 = jac[i_l]
            l_1 = jac[i_l + 1]
            l_2 = jac[i_l + 2]
        single_sample = balls.across == 1.0
        pkd = balls.packed
        val = q[i_b] + q[i_b + 1] * bu + q[i_b + 2] * bv if known is None else known[2]
        if pkd is not None and known is not None:
            lit_idx, val_l, derivatives = known[3:]
            jl_l, jg_l = derivatives(True, True)
        elif pkd is not None:
            later: list = []
            lit_idx, val_l, jl_l, jg_l = shading.shade_samples_chunk(
                pkd.dx,
                pkd.dy,
                pkd.dz,
                pkd.weight,
                f,
                fx_px,
                fy_px,
                balls.across,
                cx,
                cy,
                cz,
                c0x,
                c0y,
                c0z,
                dist,
                sin_a,
                alpha,
                inv_r0,
                dalpha_r,
                ddist_r,
                lx,
                ly,
                lz,
                cos_lo,
                cos_hi,
                need_light=need_jac,
                need_geom=need_jac,
                ball_id=pkd.sample_ball_id,
                scale_light_with_dist=False,
                work=shade_work,
                later=None if need_jac else later,
            )
            if later:
                last_light = (q, balls, val, lit_idx, val_l, later[0])
        if pkd is not None:
            if lit_idx.size:
                pix_l = pkd.sample_pix[lit_idx]
                bid_l = pkd.sample_ball_id[lit_idx]
                amp_l = amps[bid_l]
                if known is None:
                    val += np.bincount(pix_l, weights=amp_l * val_l, minlength=m)
                if need_jac:
                    assert jac is not None and jl_l is not None and jg_l is not None
                    slot_l = lit_idx if single_sample else pkd.sample_slot[lit_idx]
                    if single_sample:
                        sh_all = np.zeros(pkd.n_slots, dtype=np.float64)
                        sh_all[slot_l] = val_l
                        jg0 = np.zeros(pkd.n_slots, dtype=np.float64)
                        jg0[slot_l] = jg_l[0]
                        jg1 = np.zeros(pkd.n_slots, dtype=np.float64)
                        jg1[slot_l] = jg_l[1]
                        jg2 = np.zeros(pkd.n_slots, dtype=np.float64)
                        jg2[slot_l] = jg_l[2]
                    else:
                        sh_all = np.bincount(slot_l, weights=val_l, minlength=pkd.n_slots)
                        jg0 = np.bincount(slot_l, weights=jg_l[0], minlength=pkd.n_slots)
                        jg1 = np.bincount(slot_l, weights=jg_l[1], minlength=pkd.n_slots)
                        jg2 = np.bincount(slot_l, weights=jg_l[2], minlength=pkd.n_slots)
                    for k, (s0, s1, b_idx) in enumerate(pkd.slices):
                        amp_k = float(amps[k])
                        dr_k = amp_k * jg2[s0:s1]
                        jac[2 * k, b_idx] = amp_k * jg0[s0:s1] + dr_k * float(d_x[k])
                        jac[2 * k + 1, b_idx] = amp_k * jg1[s0:s1] + dr_k * float(d_y[k])
                        jac[i_a + k, b_idx] = sh_all[s0:s1]
                    dr_l = amp_l * jg_l[2]
                    jac[i_ab] = np.bincount(pix_l, weights=dr_l * d_a[bid_l], minlength=m)
                    jac[i_ab + 1] = np.bincount(pix_l, weights=dr_l * d_b[bid_l], minlength=m)
                    jac[i_l] = np.bincount(pix_l, weights=amp_l * jl_l[0], minlength=m)
                    jac[i_l + 1] = np.bincount(pix_l, weights=amp_l * jl_l[1], minlength=m)
                    jac[i_l + 2] = np.bincount(pix_l, weights=amp_l * jl_l[2], minlength=m)
            if need_jac:
                assert jac is not None
                jac[:, val >= 255.0] = 0.0
                return val, jac
            return val, None
        for k in range(n):
            sk = balls.samples[k]
            if not sk.n_pixels:
                continue
            lit_idx, val_s, jl_s, jg_s = shading.shade_samples(
                sk.rays[0],
                sk.rays[1],
                sk.rays[2],
                sk.weight,
                f,
                fx_px,
                fy_px,
                sk.across,
                float(cx[k]),
                float(cy[k]),
                float(cz[k]),
                float(c0x[k]),
                float(c0y[k]),
                float(c0z[k]),
                float(dist[k]),
                float(sin_a[k]),
                float(alpha[k]),
                float(inv_r0[k]),
                float(dalpha_r[k]),
                float(ddist_r[k]),
                lx,
                ly,
                lz,
                float(cos_lo[k]),
                float(cos_hi[k]),
                need_light=need_jac,
                need_geom=need_jac,
                scale_light_with_dist=False,
                work=shade_work,
            )
            if not lit_idx.size:
                continue
            idx_k = balls.pix_indices[k]
            amp_k = float(amps[k])
            if single_sample:
                pix_l = idx_k[lit_idx]
                val[pix_l] += amp_k * val_s
                if need_jac:
                    assert jac is not None and jl_s is not None and jg_s is not None
                    dr_k = amp_k * jg_s[2]
                    jac[2 * k, pix_l] = amp_k * jg_s[0] + dr_k * float(d_x[k])
                    jac[2 * k + 1, pix_l] = amp_k * jg_s[1] + dr_k * float(d_y[k])
                    jac[i_a + k, pix_l] = val_s
                    ab_0[pix_l] += dr_k * float(d_a[k])
                    ab_1[pix_l] += dr_k * float(d_b[k])
                    l_0[pix_l] += amp_k * jl_s[0]
                    l_1[pix_l] += amp_k * jl_s[1]
                    l_2[pix_l] += amp_k * jl_s[2]
            else:
                own_l = sk.owner[lit_idx] if lit_idx.size != sk.owner.size else sk.owner
                m_k = sk.n_pixels
                sh_k = np.bincount(own_l, weights=val_s, minlength=m_k)
                val[idx_k] += amp_k * sh_k
                if need_jac:
                    assert jac is not None and jl_s is not None and jg_s is not None
                    jg0 = np.bincount(own_l, weights=jg_s[0], minlength=m_k)
                    jg1 = np.bincount(own_l, weights=jg_s[1], minlength=m_k)
                    jg2 = np.bincount(own_l, weights=jg_s[2], minlength=m_k)
                    dr_k = amp_k * jg2
                    jac[2 * k, idx_k] = amp_k * jg0 + dr_k * float(d_x[k])
                    jac[2 * k + 1, idx_k] = amp_k * jg1 + dr_k * float(d_y[k])
                    jac[i_a + k, idx_k] = sh_k
                    ab_0[idx_k] += dr_k * float(d_a[k])
                    ab_1[idx_k] += dr_k * float(d_b[k])
                    l_0[idx_k] += amp_k * np.bincount(own_l, weights=jl_s[0], minlength=m_k)
                    l_1[idx_k] += amp_k * np.bincount(own_l, weights=jl_s[1], minlength=m_k)
                    l_2[idx_k] += amp_k * np.bincount(own_l, weights=jl_s[2], minlength=m_k)
        if need_jac:
            assert jac is not None
            jac[:, val >= 255.0] = 0.0
            return val, jac
        return val, None

    def model(q: np.ndarray, balls: _BallSamples) -> np.ndarray:
        val, _ = _eval_batch(q, balls, need_jac=False)
        return val

    def residuals(val: np.ndarray) -> np.ndarray:
        res = obs - np.minimum(val, 255.0)
        res[(val >= 255.0) & sat] = 0.0
        return res

    def jacobian(q: np.ndarray, balls: _BallSamples) -> tuple[np.ndarray, np.ndarray]:
        val, jac = _eval_batch(q, balls, need_jac=True)
        assert jac is not None
        return jac, val

    lam = _SHADING_LAM_START
    converged = False
    it = 0
    jtj = np.eye(n_par)
    jtw_buf = np.empty((n_par, m), dtype=np.float64)
    balls: _BallSamples
    grid = shading.sub_grid(phases[0][0])
    # The model at the parameters of the last ``linearise``, and at the end of the last phase.
    normal_val: np.ndarray | None = None
    last_val: np.ndarray | None = None
    dirty = True
    sub_cache: shading.SubRayCache | None = (
        None if phases[0][0] == 1 else shading.SubRayCache(lens, px, py, grid)
    )
    at = geometry(p)
    phase_conv_px = CONVERGED_PX if final else _COARSE_CONVERGED_PX
    phase_cost_rtol = COST_RTOL if final else _COARSE_COST_RTOL

    # The state of the fit: the model at the parameters.
    def linearise(q: np.ndarray, _state: np.ndarray | None) -> Normal:
        nonlocal normal_val
        jac, val = jacobian(q, balls)
        res = residuals(val)
        wts = shading.huber_weights(res)
        np.multiply(jac, wts, out=jtw_buf)
        np.matmul(jtw_buf, jac.T, out=jtj)
        normal_val = val
        return Normal(jtj, jtw_buf @ res, np.diag(jtj) + 1e-12, float(np.sum(wts * res * res)))

    def trial(q: np.ndarray) -> tuple[float, np.ndarray] | None:
        if not np.all(np.isfinite(q)):
            return None
        _, rq = geometry(q)
        if np.any(rq <= 1.0) or not np.all(np.isfinite(rq)):
            return None
        vq = model(q, balls)
        res = residuals(vq)
        return float(np.sum(shading.huber_weights(res) * res * res)), vq

    def finished(s: Step) -> str | None:
        nonlocal balls, at
        # Stop early in prune passes when a sphere has clearly collapsed below the prune
        # threshold instead of burning all remaining iterations on its ill-conditioned block.
        if early_prune and it + s.iteration >= 6 and n >= 2:
            amps_cur = s.p[i_a:i_b]
            if float(np.min(amps_cur)) < 0.30 * float(np.median(amps_cur)):
                return "prune"
            c_cur, r_cur = geometry(s.p)
            if _early_collapsed(lens, c_cur, r_cur):
                return "prune"
        # The samples of the outline band are made again after a large move.
        cq, rq = geometry(s.p)
        if max(float(np.max(np.abs(cq - at[0]))), float(np.max(np.abs(rq - at[1])))) > (
            RESAMPLE_PX
        ):
            balls = balls_of(s.p, grid, sub_cache)
            at = (cq, rq)
        at_minimum = (
            float(np.max(np.abs(s.step[:i_ab]))) < phase_conv_px
            or s.cost_before - s.cost <= phase_cost_rtol * s.cost_before
        )
        return "converged" if at_minimum else None

    for grid_n, max_it in phases:
        grid = shading.sub_grid(grid_n)
        if grid_n != phases[0][0]:
            sub_cache = None if grid_n == 1 else shading.SubRayCache(lens, px, py, grid)
        balls = balls_of(p, grid, sub_cache)
        at = geometry(p)
        # The damping continues from phase to phase.
        fit = minimise(p, last_val, linearise, trial, finished, _shading_rules(max_it, lam))
        if fit.reason == "singular":
            return None
        p, lam = fit.p, fit.lam
        it += fit.iterations
        converged = fit.reason in ("converged", "no_decrease")
        dirty = fit.reason != "no_decrease"
        last_val = fit.state if dirty else normal_val
    # The uncertainty with the samples of the last phase (the grid of step 6a in the fine phase).
    if dirty or last_val is None:
        cq, rq = geometry(p)
        if max(float(np.max(np.abs(cq - at[0]))), float(np.max(np.abs(rq - at[1])))) > RESAMPLE_PX:
            balls = balls_of(p, grid, sub_cache)
        jac, val = jacobian(p, balls)
        res = residuals(val)
        np.multiply(jac, shading.huber_weights(res), out=jtw_buf)
        np.matmul(jtw_buf, jac.T, out=jtj)
    else:
        val = last_val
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
        o = shading.outline_circle(lens, np.array([c[k, 0], c[k, 1], rk[k], 0.0, 0.0, 0.0]))
        if o is None:
            return None
        outlines.append(o)
    noise, replaced = math.nan, False
    if final:
        win = img[by0:by1, bx0:bx1].astype(np.float64)
        inside_any = np.zeros((bh, bw), dtype=bool)
        near_outline = np.zeros((bh, bw), dtype=bool)
        for ox, oy, orr in outlines:
            r_box = orr + NOISE_OUTLINE_PX + 1.0
            lx0 = max(0, math.floor(ox - r_box) - bx0)
            lx1 = min(bw, math.ceil(ox + r_box) + 1 - bx0)
            ly0 = max(0, math.floor(oy - r_box) - by0)
            ly1 = min(bh, math.ceil(oy + r_box) + 1 - by0)
            if lx0 >= lx1 or ly0 >= ly1:
                continue
            d2 = (ys_w[ly0:ly1, None] - oy) ** 2 + (xs_w[None, lx0:lx1] - ox) ** 2
            if orr > NOISE_OUTLINE_PX:
                inside_any[ly0:ly1, lx0:lx1] |= d2 < (orr - NOISE_OUTLINE_PX) ** 2
            lo_r = max(0.0, orr - NOISE_OUTLINE_PX)
            hi_r = orr + NOISE_OUTLINE_PX
            near_outline[ly0:ly1, lx0:lx1] |= (d2 >= lo_r * lo_r) & (d2 <= hi_r * hi_r)
        smooth = inside_any & (~near_outline) & (img[by0:by1, bx0:bx1] < 255)
        noise = shading.pixel_noise_dn(win, smooth)
        if smooth.any():
            noise, replaced = shading.limit_noise_dn(noise, float(np.median(win[smooth])))
    out: list[OverlapBall] = []
    for k in range(n):
        ox, oy, orr = outlines[k]
        block = cov[2 * k : 2 * k + 2, 2 * k : 2 * k + 2]
        if not np.all(np.isfinite(block)):
            return None
        if final:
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
            mine = ((px - ox) ** 2 + (py - oy) ** 2 <= orr * orr) & used
            rob = (
                float(1.4826 * np.median(np.abs(res[mine])))
                if np.count_nonzero(mine) > 10
                else math.nan
            )
        else:
            c_sig = r_sig = 0.0
            overlap, free_arc, step, rob = 0.0, 360.0, math.inf, math.nan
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
        noise_replaced=replaced,
    )
    return fit, keep, p


def _early_collapsed(lens: shading.Lens, c_cur: np.ndarray, r_cur: np.ndarray) -> bool:
    """True when two spheres are close enough in distorted outline space to trigger pruning."""
    diff = c_cur[:, None, :] - c_cur[None, :, :]
    dist2 = np.sum(diff * diff, axis=2)
    np.fill_diagonal(dist2, math.inf)
    rsum = (r_cur[:, None] + r_cur[None, :]) * 0.15
    if not bool(np.any(dist2 < rsum * rsum)):
        return False
    n = c_cur.shape[0]
    outlines = [
        shading.outline_circle(
            lens,
            np.array([float(c_cur[k, 0]), float(c_cur[k, 1]), float(r_cur[k]), 0.0, 0.0, 0.0]),
        )
        for k in range(n)
    ]
    for i in range(n):
        oi = outlines[i]
        if oi is None:
            continue
        for j in range(i + 1, n):
            oj = outlines[j]
            if oj is None:
                continue
            if math.hypot(oi[0] - oj[0], oi[1] - oj[1]) < 0.95 * PRUNE_STEP_D * (oi[2] + oj[2]):
                return True
    return False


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


_COVER_UNIT = (np.arange(24) + 0.5) / 24.0 * 2.0 - 1.0
_COVER_GX, _COVER_GY = np.meshgrid(_COVER_UNIT, _COVER_UNIT)
_COVER_INSIDE = _COVER_GX * _COVER_GX + _COVER_GY * _COVER_GY <= 1.0
_COVER_GX_IN = _COVER_GX[_COVER_INSIDE]
_COVER_GY_IN = _COVER_GY[_COVER_INSIDE]
_COVER_ANGLES = np.linspace(0.0, 2.0 * math.pi, 360, endpoint=False)
_COVER_COS = np.cos(_COVER_ANGLES)
_COVER_SIN = np.sin(_COVER_ANGLES)


def _cover(
    x: float, y: float, r: float, others: list[tuple[float, float, float]]
) -> tuple[float, float]:
    """The part of the disc ``(x, y, r)`` that the other discs cover (a grid of 24 x 24 points)
    and the angle of its outline outside the other discs (360 points)."""
    if not others:
        return 0.0, 360.0
    qx, qy = x + r * _COVER_GX_IN, y + r * _COVER_GY_IN
    ex, ey = x + r * _COVER_COS, y + r * _COVER_SIN
    covered = np.zeros(qx.shape, dtype=bool)
    hidden = np.zeros(ex.shape, dtype=bool)
    for ox, oy, orr in others:
        covered |= (qx - ox) ** 2 + (qy - oy) ** 2 < orr * orr
        hidden |= (ex - ox) ** 2 + (ey - oy) ** 2 < orr * orr
    return float(covered.mean()), float(360.0 - hidden.sum())
