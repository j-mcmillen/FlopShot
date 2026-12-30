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
divided by ``noise_dn``, the pixel noise of the image inside the ball (``pixel_noise_dn``, from the
image alone), is ``fit_ratio``. On ``flopshot.synth`` frames it is 0.6 to 1.0 (up to 1.36 for
a marked ball). A light law that the model does not have gives more: 6 to 9 for a Minnaert
law with k = 0.7, 1.4 to 3.5 for k = 1.3.

A noise estimate that is too small (issue #513, ``limit_noise_dn``): the compression of a camera
(MJPG) removes the fine noise that ``pixel_noise_dn`` measures, thus the estimate is at the rounding
(``QUANTISATION_DN``) or one step above it, and ``fit_ratio`` refused each real ball. If the
estimate is ``REPLACED_NOISE_MAX_DN`` or less and below ``GREY_NOISE_FRACTION`` x the median grey
level inside the ball, ``noise_dn`` is that part of the grey level, and ``noise_replaced`` is
true. The ratio then does not show an error of the grey curve of the camera, thus classic.py
(step 7) does not give an uncertainty below ``EDGE_BIAS_FRACTION`` x ``r`` for such a circle.

The pixels of other bright regions and the pixels in the sectors of the edge points that the
circle fit removed (a tee, the seat of a fixture ball, a club) do not go into the fit
(``use``).

The detector (classic.py, step 6a) decides if it uses the refined circle.

**The public interface of the model.** The fit of images that overlap (``overlap.py``, step 12)
uses the same model of a sphere for each ball image. It uses only the public names of this
module (a test makes sure of it):

- ``Lens``: the lens of the frame; ``outline_circle`` and ``start_sphere``: from the parameters of
  a sphere to the circle of its outline, and back.
- ``make_samples`` (``Samples``, ``SubRayCache``, ``sub_grid``): the samples of the pixels.
- ``shade_samples`` and ``shade_samples_chunk`` (``ShadeWork``, ``SHADE_CHUNK``): the light of
  the samples and its derivatives.
- ``huber_weights``: the robust weights; ``pixel_noise_dn``: the pixel noise of the image, and
  ``limit_noise_dn``: the noise for the fit ratio (an estimate that is too small is replaced);
  ``use_pixels`` (``UseWindow``): the pixels that a fit may use.

The model is a first value. It fits the synthetic renderer (Lambert light from one point
source, a smooth white ball). A real ball (dimples, not exactly Lambert, lens blur) can need a
different model: task V4-T7 and the measurements of real images (Vision 12) decide.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from flopshot import native
from flopshot.analysis import geometry
from flopshot.analysis.calibration import CameraModel
from flopshot.analysis.levenberg import Normal, Rules, Step, minimise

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
#: The rules of the loop (``analysis.levenberg``).
_RULES = Rules(
    iterations=ITERATIONS,
    trials=10,
    lam_start=1e-3,
    lam_min=1e-9,
    accept="<=",
    singular="fail",
)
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
#: Smallest denominator for the sphere depth derivative near the limb (ball radii).
_LIMB_SQ_MIN = 1e-12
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
#: The noise for the fit ratio if the estimate is too small, relative to the median grey level
#: inside the ball (``limit_noise_dn``, issue #513). The value comes from 357 real frames of one
#: room and one pair of cameras (MJPG, 27 December 2026; a reading by eye of 284 ball images):
#: without it 78 images are found, with 0.02 178, and no false ball. The margin is thin: 0.025 gave
#: 2 false balls (with the rule also in step 12). Measure again before a change (vision-design.md
#: section 7.3).
GREY_NOISE_FRACTION = 0.02
#: The largest estimate that ``limit_noise_dn`` replaces (grey levels). The estimate moves in steps:
#: the response of the kernel to whole grey levels is a whole number, and its median 0 or 1 gives
#: the floor 0.289, 2 gives 0.494 and 3 gives 0.741. The images of one ball at rest have a median
#: of 1 and of 2, thus the switch is above the step 0.494 and not at the floor.
REPLACED_NOISE_MAX_DN = 0.5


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
    #: The pixel noise of the ball image from the image alone (``pixel_noise_dn``), or its
    #: replacement if ``noise_replaced``. The model fits if ``robust_dn`` is near this value
    #: (``fit_ratio``).
    noise_dn: float = math.nan
    #: True if the noise estimate was too small and ``noise_dn`` is the part
    #: ``GREY_NOISE_FRACTION`` of the grey level of the ball (``limit_noise_dn``). The uncertainty
    #: of the fit is then too small for a camera whose grey curve is not linear.
    noise_replaced: bool = False
    #: The slopes of the background plane (grey levels for each pixel, x and y).
    background_slope: tuple[float, float] = (0.0, 0.0)
    #: The RMS of the residuals of the used pixels outside the start circle (grey levels): large if
    #: the background around the ball is not a plane. ``nan`` without such a pixel.
    outside_rms_dn: float = math.nan

    @property
    def fit_ratio(self) -> float:
        """``robust_dn / noise_dn``: near 1 if the model explains the image to its noise.
        ``nan`` if the noise is not known (too few pixels inside the ball that are not
        saturated)."""
        if not (self.noise_dn > 0.0 and math.isfinite(self.robust_dn)):
            return math.nan
        return self.robust_dn / self.noise_dn


@dataclass(frozen=True, slots=True, eq=False)
class Lens:
    """The lens of the frame (``Lens.of``: the lens of the camera, or the nominal lens for the
    shape of the image). ``xc``, ``yc`` of the sphere are pinhole (undistorted) pixel
    coordinates of this lens."""

    model: CameraModel

    @property
    def f(self) -> float:
        return self.model.fx_px

    @staticmethod
    def of(camera_model: CameraModel | None, shape: tuple[int, ...]) -> Lens:
        h, w = shape[:2]
        if camera_model is None or (camera_model.width_px, camera_model.height_px) != (w, h):
            return Lens(geometry.nominal_camera_model(w, h))
        return Lens(camera_model)

    def rays(self, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """The unit rays of the image points (the three components)."""
        return geometry.rays_cam(self.model, x, y)

    def direction(self, xc: float, yc: float) -> np.ndarray:
        """The unit ray of a pinhole pixel point."""
        m = self.model
        d = np.array([(xc - m.cx_px) / m.fx_px, (yc - m.cy_px) / m.fy_px, 1.0])
        return d / np.linalg.norm(d)


@dataclass(frozen=True, slots=True, eq=False)
class Samples:
    """The samples of a group of pixels (``make_samples``)."""

    rays: tuple[np.ndarray, np.ndarray, np.ndarray]  # the components of the unit rays
    owner: np.ndarray  # pixel index of each sample
    weight: np.ndarray  # 1 / samples of its pixel
    n_pixels: int
    #: The samples across one pixel near the outline (the width of the smooth step of the
    #: outline is one sample).
    across: float = float(SUPERSAMPLE)


def _sphere_state(
    lens: Lens, p: np.ndarray
) -> tuple[
    tuple[float, float, float],
    tuple[float, float, float],
    float,
    float,
    float,
    float,
    float,
    float,
]:
    """The sphere centre ``C``, unit direction ``c0``, distance, ``sin(alpha)``, ``alpha``,
    ``1 / |u|``, ``d alpha / d rc`` and ``d dist / d rc``."""
    rc_raw = float(p[2])
    rc = max(rc_raw, 1e-3)
    f = lens.f
    alpha = math.atan(rc / f)
    sin_a = math.sin(alpha)
    dist = 1.0 / sin_a
    m = lens.model
    ux = (float(p[0]) - m.cx_px) / m.fx_px
    uy = (float(p[1]) - m.cy_px) / m.fy_px
    inv_r0 = 1.0 / math.sqrt(ux * ux + uy * uy + 1.0)
    c0x, c0y, c0z = ux * inv_r0, uy * inv_r0, inv_r0
    c = (dist * c0x, dist * c0y, dist * c0z)
    if rc_raw > 1e-3:
        dalpha_r = f / (f * f + rc * rc)
        ddist_r = -dist * (f / rc) * dalpha_r
    else:
        dalpha_r = 0.0
        ddist_r = 0.0
    return c, (c0x, c0y, c0z), dist, sin_a, alpha, inv_r0, dalpha_r, ddist_r


def _sphere(lens: Lens, p: np.ndarray) -> tuple[np.ndarray, float, float]:
    """The centre ``C`` (camera frame, ball radius = 1), its distance and the angular radius."""
    c, _, dist, _, alpha, _, _, _ = _sphere_state(lens, p)
    return np.array(c, dtype=np.float64), dist, alpha


def sub_grid(n: int) -> tuple[np.ndarray, np.ndarray]:
    """The offsets of an ``n`` x ``n`` grid of samples in a pixel (x and y)."""
    off = (np.arange(n) + 0.5) / n - 0.5
    gx, gy = np.meshgrid(off, off)
    return gx.ravel(), gy.ravel()


class SubRayCache:
    """The unit rays of the samples ``sub`` in the pixels ``(px, py)``, calculated once for each
    pixel. ``get`` takes the indices of the pixels."""

    def __init__(
        self,
        lens: Lens,
        px: np.ndarray,
        py: np.ndarray,
        sub: tuple[np.ndarray, np.ndarray],
    ) -> None:
        self.lens = lens
        self.px = px
        self.py = py
        self.sub_x, self.sub_y = sub
        self.slots = np.full(px.size, -1, dtype=np.intp)
        self._ex: list[np.ndarray] = []
        self._ey: list[np.ndarray] = []
        self._ez: list[np.ndarray] = []
        self._count = 0
        self._packed: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None

    def get(self, idx_e: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        cur = self.slots[idx_e]
        missing = cur < 0
        if missing.any():
            todo = idx_e[missing]
            sx = (self.px[todo, None] + self.sub_x[None, :]).ravel()
            sy = (self.py[todo, None] + self.sub_y[None, :]).ravel()
            ex, ey, ez = self.lens.rays(sx, sy)
            k = self.sub_x.size
            n_new = todo.size
            self.slots[todo] = np.arange(self._count, self._count + n_new, dtype=np.intp)
            self._ex.append(ex.reshape(n_new, k))
            self._ey.append(ey.reshape(n_new, k))
            self._ez.append(ez.reshape(n_new, k))
            self._count += n_new
            self._packed = None
            cur = self.slots[idx_e]
        if self._packed is None:
            self._packed = (
                np.concatenate(self._ex, axis=0),
                np.concatenate(self._ey, axis=0),
                np.concatenate(self._ez, axis=0),
            )
        px_a, py_a, pz_a = self._packed
        return px_a[cur].ravel(), py_a[cur].ravel(), pz_a[cur].ravel()


def make_samples(
    lens: Lens,
    px: np.ndarray,
    py: np.ndarray,
    p: np.ndarray,
    sub: tuple[np.ndarray, np.ndarray] | None = None,
    *,
    center_rays: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None,
    sub_cache: SubRayCache | None = None,
    sub_indices: np.ndarray | None = None,
    edge_cache: list | None = None,
) -> Samples:
    """The samples of the pixels ``(px, py)`` for the sphere ``p``: a pixel near the outline is
    ``sub`` (default: the grid of ``SUPERSAMPLE`` x ``SUPERSAMPLE``), the others its centre."""
    sub_x, sub_y = (_SUB_X, _SUB_Y) if sub is None else sub
    dx, dy, dz = lens.rays(px, py) if center_rays is None else center_rays
    k = sub_x.size
    if k == 1 and float(sub_x[0]) == 0.0 and float(sub_y[0]) == 0.0:
        return Samples(
            (dx, dy, dz),
            np.arange(px.size, dtype=np.intp),
            np.ones(px.size, dtype=np.float64),
            px.size,
            1.0,
        )
    c, _, dist, _, alpha, _, _, _ = _sphere_state(lens, p)
    cosg = (dx * c[0] + dy * c[1] + dz * c[2]) / dist
    band_rad = EDGE_BAND_PX / lens.f
    cos_hi = math.cos(alpha - band_rad) if alpha > band_rad else 2.0
    cos_lo = math.cos(alpha + band_rad) if alpha + band_rad < math.pi else -2.0
    edge = (cosg >= cos_lo) & (cosg <= cos_hi)
    # ``edge_cache`` assumes fixed ``(px, py)``; dynamic slices (``sub_indices``) must not reuse it.
    edge_slot = edge_cache if sub_indices is None else None
    if edge_slot is not None and edge_slot[0] is not None and np.array_equal(edge, edge_slot[0]):
        return edge_slot[1]
    idx_c = np.flatnonzero(~edge)
    idx_e = np.flatnonzero(edge)
    if idx_e.size:
        if sub_cache is not None:
            cache_keys = idx_e if sub_indices is None else sub_indices[idx_e]
            ex, ey, ez = sub_cache.get(cache_keys)
        else:
            sx_e = (px[idx_e, None] + sub_x[None, :]).ravel()
            sy_e = (py[idx_e, None] + sub_y[None, :]).ravel()
            ex, ey, ez = lens.rays(sx_e, sy_e)
        rays = (
            np.concatenate([dx[idx_c], ex]),
            np.concatenate([dy[idx_c], ey]),
            np.concatenate([dz[idx_c], ez]),
        )
    else:
        rays = (dx[idx_c], dy[idx_c], dz[idx_c])
    owner = np.concatenate([idx_c, np.repeat(idx_e, k)]) if idx_e.size else idx_c
    weight = (
        np.concatenate([np.ones(idx_c.size), np.full(idx_e.size * k, 1.0 / k)])
        if idx_e.size
        else np.ones(idx_c.size)
    )
    res = Samples(rays, owner, weight, px.size, math.sqrt(k))
    if edge_slot is not None:
        edge_slot[0] = edge
        edge_slot[1] = res
    return res


#: The most samples of one call of ``shade_samples_chunk`` (they stay in the L2 cache).
SHADE_CHUNK = 32768


#: Three arrays: the derivatives for three parameters.
Triple = tuple[np.ndarray, np.ndarray, np.ndarray]


class ShadeWork:
    """Reusable L2-cache-sized workspace buffers for ``shade_samples_chunk``. ``compiled``: the
    workspace of the compiled kernel (``flopshot.native``), which does not use the others."""

    _ARRAYS = (
        "b",
        "u_c",
        "u_a",
        "b_a",
        "dx_a",
        "dy_a",
        "dz_a",
        "w_a",
        "cover",
        "delta",
        "sq",
        "t",
        "hx",
        "hy",
        "hz",
        "nx",
        "ny",
        "nz",
        "nn",
        "tx",
        "ty",
        "tz",
        "d2",
        "ndot",
    )
    __slots__ = (*_ARRAYS, "compiled")

    def __init__(self, size: int = SHADE_CHUNK) -> None:
        n = max(1, size)
        self.b = np.empty(n, dtype=np.float64)
        self.u_c = np.empty(n, dtype=np.float64)
        self.u_a = np.empty(n, dtype=np.float64)
        self.b_a = np.empty(n, dtype=np.float64)
        self.dx_a = np.empty(n, dtype=np.float64)
        self.dy_a = np.empty(n, dtype=np.float64)
        self.dz_a = np.empty(n, dtype=np.float64)
        self.w_a = np.empty(n, dtype=np.float64)
        self.cover = np.empty(n, dtype=np.float64)
        self.delta = np.empty(n, dtype=np.float64)
        self.sq = np.empty(n, dtype=np.float64)
        self.t = np.empty(n, dtype=np.float64)
        self.hx = np.empty(n, dtype=np.float64)
        self.hy = np.empty(n, dtype=np.float64)
        self.hz = np.empty(n, dtype=np.float64)
        self.nx = np.empty(n, dtype=np.float64)
        self.ny = np.empty(n, dtype=np.float64)
        self.nz = np.empty(n, dtype=np.float64)
        self.nn = np.empty(n, dtype=np.float64)
        self.tx = np.empty(n, dtype=np.float64)
        self.ty = np.empty(n, dtype=np.float64)
        self.tz = np.empty(n, dtype=np.float64)
        self.d2 = np.empty(n, dtype=np.float64)
        self.ndot = np.empty(n, dtype=np.float64)
        self.compiled: native.ShadeBuffers | None = None

    def ensure(self, n: int) -> None:
        if n <= self.b.size:
            return
        for name in self._ARRAYS:
            setattr(self, name, np.empty(n, dtype=np.float64))

    def compiled_buffers(self, n: int) -> native.ShadeBuffers:
        """The workspace of the compiled kernel for ``n`` samples."""
        if self.compiled is None or self.compiled.size < n:
            self.compiled = native.ShadeBuffers(n)
        return self.compiled


def shade_samples_chunk(
    dx: np.ndarray,
    dy: np.ndarray,
    dz: np.ndarray,
    weight: np.ndarray,
    f: float,
    fx: float,
    fy: float,
    across: float,
    cx: float | np.ndarray,
    cy: float | np.ndarray,
    cz: float | np.ndarray,
    c0x: float | np.ndarray,
    c0y: float | np.ndarray,
    c0z: float | np.ndarray,
    dist: float | np.ndarray,
    sin_a: float | np.ndarray,
    alpha: float | np.ndarray,
    inv_r0: float | np.ndarray,
    dalpha_r: float | np.ndarray,
    ddist_r: float | np.ndarray,
    lx: float,
    ly: float,
    lz: float,
    cos_lo: float | np.ndarray,
    cos_hi: float | np.ndarray,
    *,
    need_light: bool,
    need_geom: bool,
    ball_id: np.ndarray | None = None,
    lrel_x: float = 0.0,
    lrel_y: float = 0.0,
    lrel_z: float = 0.0,
    scale_light_with_dist: bool = True,
    work: ShadeWork | None = None,
    later: list[Callable[[bool, bool], tuple[Triple | None, Triple | None]]] | None = None,
) -> tuple[np.ndarray, np.ndarray, Triple | None, Triple | None]:
    """The light of samples for the brightness ``A = 1``, for one call of ``SHADE_CHUNK``
    samples or less. Returns only the lit samples: their indices, their values (x the weight of
    the sample), and the derivatives for the light (``need_light``) and for ``(xc, yc, rc)``
    (``need_geom``).

    ``later``: a list that gets a function which calculates the derivatives (the two last values
    of the result) from the values of this call, without calculating them again. It is correct
    only until the next call with the same ``work`` (issue #323; ``_shade_pixels``).

    One sphere: its values are numbers. More than one sphere: its values are arrays, and
    ``ball_id`` gives the sphere of each sample. ``scale_light_with_dist``: the light position is
    in units of the distance of the ball (step 6a), else in ball radii (step 12)."""
    n = dx.size
    if work is None:
        work = ShadeWork(n)
    else:
        work.ensure(n)

    b = work.b[:n]
    tmp = work.cover[:n]
    u_c = work.u_c[:n]
    lcx_s: float | np.ndarray = lx - cx
    lcy_s: float | np.ndarray = ly - cy
    lcz_s: float | np.ndarray = lz - cz
    c_dot_lc_s: float | np.ndarray = cx * lcx_s + cy * lcy_s + cz * lcz_s
    lc2_s: float | np.ndarray = lcx_s * lcx_s + lcy_s * lcy_s + lcz_s * lcz_s

    if ball_id is not None:
        assert (
            isinstance(cx, np.ndarray) and isinstance(cy, np.ndarray) and isinstance(cz, np.ndarray)
        )
        assert (
            isinstance(dist, np.ndarray)
            and isinstance(sin_a, np.ndarray)
            and isinstance(alpha, np.ndarray)
            and isinstance(cos_lo, np.ndarray)
            and isinstance(cos_hi, np.ndarray)
            and isinstance(lcx_s, np.ndarray)
            and isinstance(lcy_s, np.ndarray)
            and isinstance(lcz_s, np.ndarray)
            and isinstance(c_dot_lc_s, np.ndarray)
            and isinstance(lc2_s, np.ndarray)
        )
        cx_a: float | np.ndarray = cx[ball_id]
        cy_a: float | np.ndarray = cy[ball_id]
        cz_a: float | np.ndarray = cz[ball_id]
        dist_a: float | np.ndarray = dist[ball_id]
        sin_aa: float | np.ndarray = sin_a[ball_id]
        alpha_a: float | np.ndarray = alpha[ball_id]
        clo_a: float | np.ndarray = cos_lo[ball_id]
        chi_a: float | np.ndarray = cos_hi[ball_id]
        lcx_a: float | np.ndarray = lcx_s[ball_id]
        lcy_a: float | np.ndarray = lcy_s[ball_id]
        lcz_a: float | np.ndarray = lcz_s[ball_id]
        cdlc_a: float | np.ndarray = c_dot_lc_s[ball_id]
    else:
        assert not isinstance(cx, np.ndarray)
        assert not isinstance(cy, np.ndarray)
        assert not isinstance(cz, np.ndarray)
        cx_a, cy_a, cz_a = cx, cy, cz
        dist_a, sin_aa, alpha_a = dist, sin_a, alpha
        clo_a, chi_a = cos_lo, cos_hi
        lcx_a, lcy_a, lcz_a = lcx_s, lcy_s, lcz_s
        cdlc_a = c_dot_lc_s

    np.multiply(dx, cx_a, out=b)
    np.multiply(dy, cy_a, out=tmp)
    b += tmp
    np.multiply(dz, cz_a, out=tmp)
    b += tmp
    np.multiply(b, sin_aa, out=u_c)

    delta = work.delta[:n]
    sq = work.sq[:n]
    t = work.t[:n]
    np.multiply(b, b, out=delta)
    if isinstance(dist_a, np.ndarray):
        np.multiply(dist_a, dist_a, out=sq)
        sq -= 1.0
        delta -= sq
    else:
        delta -= dist_a * dist_a - 1.0
    np.maximum(delta, 0.0, out=sq)
    np.sqrt(sq, out=sq)
    np.subtract(b, sq, out=t)

    dlc = work.ndot[:n]
    np.multiply(dx, lcx_a, out=dlc)
    np.multiply(dy, lcy_a, out=tmp)
    dlc += tmp
    np.multiply(dz, lcz_a, out=tmp)
    dlc += tmp

    # |t*d - c|^2 = 1 on the unit sphere when delta >= 0, and 1 - delta when delta < 0.
    uu = work.nn[:n]
    np.minimum(delta, 0.0, out=uu)
    np.subtract(1.0, uu, out=uu)

    ndot_u = work.hx[:n]
    np.multiply(t, dlc, out=ndot_u)
    ndot_u -= cdlc_a
    ndot_u -= uu

    lit_idx = np.flatnonzero((ndot_u > 0.0) & (u_c > clo_a))
    if lit_idx.size == 0:
        z = np.empty(0, dtype=np.float64)
        jl = (z, z, z) if need_light else None
        jg = (z, z, z) if need_geom else None
        return lit_idx, z, jl, jg

    u_l = u_c[lit_idx]
    chi_l = chi_a[lit_idx] if isinstance(chi_a, np.ndarray) else chi_a
    alpha_l = alpha_a[lit_idx] if isinstance(alpha_a, np.ndarray) else alpha_a
    cov_l = np.ones(lit_idx.size, dtype=np.float64)
    in_band = u_l < chi_l
    band = f * across
    if in_band.any():
        ab = alpha_l[in_band] if isinstance(alpha_l, np.ndarray) else alpha_l
        gb = np.arccos(np.clip(u_l[in_band], -1.0, 1.0))
        cov_l[in_band] = np.clip(0.5 - (gb - ab) * band, 0.0, 1.0)
        if np.any(cov_l[in_band] <= 0.0):
            keep = cov_l > 0.0
            lit_idx = lit_idx[keep]
            if lit_idx.size == 0:
                z = np.empty(0, dtype=np.float64)
                jl = (z, z, z) if need_light else None
                jg = (z, z, z) if need_geom else None
                return lit_idx, z, jl, jg
            u_l = u_l[keep]
            cov_l = cov_l[keep]

    uu_l = uu[lit_idx]
    nn_l = np.sqrt(uu_l)
    np.maximum(nn_l, 1e-12, out=nn_l)
    if ball_id is not None:
        assert isinstance(lc2_s, np.ndarray) and isinstance(dist_a, np.ndarray)
        bid_l = ball_id[lit_idx]
        lc2_l: float | np.ndarray = lc2_s[bid_l]
        dist_l: float | np.ndarray = dist_a[lit_idx]
    else:
        bid_l = None
        lc2_l = lc2_s
        dist_l = dist_a
    udl_l = ndot_u[lit_idx] + uu_l
    d2_l = np.maximum(lc2_l - 2.0 * udl_l + uu_l, 1e-12)
    inv = 1.0 / np.sqrt(d2_l)
    inv3 = inv * inv * inv
    ndot_l = ndot_u[lit_idx] / nn_l
    dist2_l = dist_l * dist_l
    w_l = weight[lit_idx]
    scale = cov_l * dist2_l * w_l
    phi = ndot_l * inv3
    val_l = scale * phi

    def derivatives(need_light: bool, need_geom: bool) -> tuple[Triple | None, Triple | None]:
        t_l = t[lit_idx]
        dx_l, dy_l, dz_l = dx[lit_idx], dy[lit_idx], dz[lit_idx]
        if ball_id is not None:
            assert (
                isinstance(cx, np.ndarray)
                and isinstance(cy, np.ndarray)
                and isinstance(cz, np.ndarray)
                and isinstance(lcx_s, np.ndarray)
                and isinstance(lcy_s, np.ndarray)
                and isinstance(lcz_s, np.ndarray)
                and bid_l is not None
            )
            cx_l: float | np.ndarray = cx[bid_l]
            cy_l: float | np.ndarray = cy[bid_l]
            cz_l: float | np.ndarray = cz[bid_l]
            lcx_l: float | np.ndarray = lcx_s[bid_l]
            lcy_l: float | np.ndarray = lcy_s[bid_l]
            lcz_l: float | np.ndarray = lcz_s[bid_l]
        else:
            cx_l, cy_l, cz_l = cx_a, cy_a, cz_a
            lcx_l, lcy_l, lcz_l = lcx_a, lcy_a, lcz_a
        ux_l = t_l * dx_l - cx_l
        uy_l = t_l * dy_l - cy_l
        uz_l = t_l * dz_l - cz_l
        inv_nn = 1.0 / nn_l
        nx_l, ny_l, nz_l = ux_l * inv_nn, uy_l * inv_nn, uz_l * inv_nn
        tx_l, ty_l, tz_l = lcx_l - ux_l, lcy_l - uy_l, lcz_l - uz_l
        inv5 = inv3 * inv * inv
        ndot_inv5_3 = 3.0 * ndot_l * inv5
        gtau_x = nx_l * inv3 - ndot_inv5_3 * tx_l
        gtau_y = ny_l * inv3 - ndot_inv5_3 * ty_l
        gtau_z = nz_l * inv3 - ndot_inv5_3 * tz_l

        jl = None
        if need_light:
            s_dist = scale * dist_l if scale_light_with_dist else scale
            jl = (s_dist * gtau_x, s_dist * gtau_y, s_dist * gtau_z)

        jg = None
        if need_geom:
            inv3_nn = inv3 * inv_nn
            gu_x = inv3_nn * (tx_l - ndot_l * nx_l)
            gu_y = inv3_nn * (ty_l - ndot_l * ny_l)
            gu_z = inv3_nn * (tz_l - ndot_l * nz_l)
            sd = (gu_x - gtau_x) * dx_l + (gu_y - gtau_y) * dy_l + (gu_z - gtau_z) * dz_l

            # The derivatives of the sphere centre for the pinhole (xc, yc) depend only on the
            # parameters of the sphere.
            tmp_s = dist * inv_r0
            tmp_x = tmp_s / fx
            tmp_y = tmp_s / fy
            dcx_x_s = tmp_x * (1.0 - c0x * c0x)
            dcy_x_s = tmp_x * (-c0x * c0y)
            dcz_x_s = tmp_x * (-c0x * c0z)
            dcx_y_s = tmp_y * (-c0y * c0x)
            dcy_y_s = tmp_y * (1.0 - c0y * c0y)
            dcz_y_s = tmp_y * (-c0y * c0z)

            if ball_id is not None:
                assert isinstance(dcx_x_s, np.ndarray) and isinstance(dcy_x_s, np.ndarray)
                assert isinstance(dcz_x_s, np.ndarray) and isinstance(dcx_y_s, np.ndarray)
                assert isinstance(dcy_y_s, np.ndarray) and isinstance(dcz_y_s, np.ndarray)
                assert isinstance(c0x, np.ndarray) and isinstance(c0y, np.ndarray)
                assert isinstance(c0z, np.ndarray) and isinstance(sin_a, np.ndarray)
                assert isinstance(dalpha_r, np.ndarray) and isinstance(ddist_r, np.ndarray)
                assert bid_l is not None
                dcx_x = dcx_x_s[bid_l]
                dcy_x = dcy_x_s[bid_l]
                dcz_x = dcz_x_s[bid_l]
                dcx_y = dcx_y_s[bid_l]
                dcy_y = dcy_y_s[bid_l]
                dcz_y = dcz_y_s[bid_l]
                c0x_l, c0y_l, c0z_l = c0x[bid_l], c0y[bid_l], c0z[bid_l]
                sa_l = sin_a[bid_l]
                da_l = dalpha_r[bid_l]
                dd_l = ddist_r[bid_l]
            else:
                dcx_x, dcy_x, dcz_x = dcx_x_s, dcy_x_s, dcz_x_s
                dcx_y, dcy_y, dcz_y = dcx_y_s, dcy_y_s, dcz_y_s
                c0x_l, c0y_l, c0z_l = c0x, c0y, c0z
                sa_l = sin_a
                da_l = dalpha_r
                dd_l = ddist_r

            bx = dx_l * dcx_x + dy_l * dcy_x + dz_l * dcz_x
            by = dx_l * dcx_y + dy_l * dcy_y + dz_l * dcz_y

            sq_l = sq[lit_idx]
            inside = sq_l > 0.0
            sq_safe = np.maximum(sq_l, _LIMB_SQ_MIN)
            inv_sq = np.where(inside, 1.0 / sq_safe, 0.0)
            a_sd = np.where(inside, -t_l * inv_sq, 1.0) * sd
            tr_d = dd_l * sa_l * np.where(inside, (1.0 + t_l * sq_l) * inv_sq, b[lit_idx])

            dphi_x = a_sd * bx - (gu_x * dcx_x + gu_y * dcy_x + gu_z * dcz_x)
            dphi_y = a_sd * by - (gu_x * dcx_y + gu_y * dcy_y + gu_z * dcz_y)
            dphi_r = tr_d * sd - dd_l * (gu_x * c0x_l + gu_y * c0y_l + gu_z * c0z_l)
            if scale_light_with_dist:
                dphi_r = dphi_r + dd_l * (gtau_x * lrel_x + gtau_y * lrel_y + gtau_z * lrel_z)

            dval_x = scale * dphi_x
            dval_y = scale * dphi_y
            dval_r = scale * (dphi_r + (2.0 * dd_l / dist_l) * phi)

            ic = np.flatnonzero(cov_l < 1.0)
            if ic.size:
                uc_ic = u_l[ic]
                sa_ic = sa_l[ic] if isinstance(sa_l, np.ndarray) else sa_l
                da_ic = da_l[ic] if isinstance(da_l, np.ndarray) else da_l
                fac = band * sa_ic / np.sqrt(np.maximum(1.0 - uc_ic * uc_ic, 1e-18))
                d2_ic = dist2_l[ic] if isinstance(dist2_l, np.ndarray) else dist2_l
                w_d2_phi = d2_ic * w_l[ic] * phi[ic]
                dval_x[ic] += fac * bx[ic] * w_d2_phi
                dval_y[ic] += fac * by[ic] * w_d2_phi
                dval_r[ic] += band * da_ic * w_d2_phi

            jg = (dval_x, dval_y, dval_r)
        return jl, jg

    if later is not None:
        later.append(derivatives)
    if not need_light and not need_geom:
        return lit_idx, val_l, None, None
    jl_out, jg_out = derivatives(need_light, need_geom)
    return lit_idx, val_l, jl_out, jg_out


def shade_samples(
    dx: np.ndarray,
    dy: np.ndarray,
    dz: np.ndarray,
    weight: np.ndarray,
    f: float,
    fx: float,
    fy: float,
    across: float,
    cx: float | np.ndarray,
    cy: float | np.ndarray,
    cz: float | np.ndarray,
    c0x: float | np.ndarray,
    c0y: float | np.ndarray,
    c0z: float | np.ndarray,
    dist: float | np.ndarray,
    sin_a: float | np.ndarray,
    alpha: float | np.ndarray,
    inv_r0: float | np.ndarray,
    dalpha_r: float | np.ndarray,
    ddist_r: float | np.ndarray,
    lx: float,
    ly: float,
    lz: float,
    cos_lo: float | np.ndarray,
    cos_hi: float | np.ndarray,
    *,
    need_light: bool,
    need_geom: bool,
    ball_id: np.ndarray | None = None,
    lrel_x: float = 0.0,
    lrel_y: float = 0.0,
    lrel_z: float = 0.0,
    scale_light_with_dist: bool = True,
    work: ShadeWork | None = None,
    later: list[Callable[[bool, bool], tuple[Triple | None, Triple | None]]] | None = None,
) -> tuple[np.ndarray, np.ndarray, Triple | None, Triple | None]:
    """``shade_samples_chunk`` for any number of samples, in parts of ``SHADE_CHUNK``. ``later``
    stays empty for more than one part."""
    n = dx.size
    if work is None:
        work = ShadeWork(min(n, SHADE_CHUNK))
    if n <= SHADE_CHUNK:
        return shade_samples_chunk(
            dx,
            dy,
            dz,
            weight,
            f,
            fx,
            fy,
            across,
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
            need_light=need_light,
            need_geom=need_geom,
            ball_id=ball_id,
            lrel_x=lrel_x,
            lrel_y=lrel_y,
            lrel_z=lrel_z,
            scale_light_with_dist=scale_light_with_dist,
            work=work,
            later=later,
        )
    idx_l: list[np.ndarray] = []
    val_l: list[np.ndarray] = []
    jl0_l: list[np.ndarray] = []
    jl1_l: list[np.ndarray] = []
    jl2_l: list[np.ndarray] = []
    jg0_l: list[np.ndarray] = []
    jg1_l: list[np.ndarray] = []
    jg2_l: list[np.ndarray] = []
    for s0 in range(0, n, SHADE_CHUNK):
        s1 = min(n, s0 + SHADE_CHUNK)
        li, vv, jl_c, jg_c = shade_samples_chunk(
            dx[s0:s1],
            dy[s0:s1],
            dz[s0:s1],
            weight[s0:s1],
            f,
            fx,
            fy,
            across,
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
            need_light=need_light,
            need_geom=need_geom,
            ball_id=None if ball_id is None else ball_id[s0:s1],
            lrel_x=lrel_x,
            lrel_y=lrel_y,
            lrel_z=lrel_z,
            scale_light_with_dist=scale_light_with_dist,
            work=work,
        )
        if not li.size:
            continue
        idx_l.append(li + s0 if s0 else li)
        val_l.append(vv)
        if jl_c is not None:
            jl0_l.append(jl_c[0])
            jl1_l.append(jl_c[1])
            jl2_l.append(jl_c[2])
        if jg_c is not None:
            jg0_l.append(jg_c[0])
            jg1_l.append(jg_c[1])
            jg2_l.append(jg_c[2])
    if not idx_l:
        z = np.empty(0, dtype=np.float64)
        jl = (z, z, z) if need_light else None
        jg = (z, z, z) if need_geom else None
        return np.empty(0, dtype=np.intp), z, jl, jg
    lit_idx = np.concatenate(idx_l) if len(idx_l) > 1 else idx_l[0]
    vv_all = np.concatenate(val_l) if len(val_l) > 1 else val_l[0]
    jl_out = (
        (
            np.concatenate(jl0_l) if len(jl0_l) > 1 else jl0_l[0],
            np.concatenate(jl1_l) if len(jl1_l) > 1 else jl1_l[0],
            np.concatenate(jl2_l) if len(jl2_l) > 1 else jl2_l[0],
        )
        if need_light
        else None
    )
    jg_out = (
        (
            np.concatenate(jg0_l) if len(jg0_l) > 1 else jg0_l[0],
            np.concatenate(jg1_l) if len(jg1_l) > 1 else jg1_l[0],
            np.concatenate(jg2_l) if len(jg2_l) > 1 else jg2_l[0],
        )
        if need_geom
        else None
    )
    return lit_idx, vv_all, jl_out, jg_out


def _of_kernel(
    light: np.ndarray,
    derivatives: Callable[[], np.ndarray] | None,
    *,
    light_jac: bool,
    geom_jac: bool,
    later: list[Callable[[], tuple[Triple, Triple]]] | None,
) -> tuple[np.ndarray, Triple | None, Triple | None]:
    """The result of ``_shade_pixels`` from the result of ``native.shade_pixels``."""
    if derivatives is None:  # no sample is lit
        zero = np.zeros(light.size, dtype=np.float64)
        none = (zero, zero, zero)
        return light, none if light_jac else None, none if geom_jac else None
    calculate = derivatives

    def pixel_derivatives() -> tuple[Triple, Triple]:
        lx, ly, lz, xc, yc, rc = calculate()
        return (lx, ly, lz), (xc, yc, rc)

    if later is not None:
        later.append(pixel_derivatives)
    if not (light_jac or geom_jac):
        return light, None, None
    jl, jg = pixel_derivatives()
    return light, jl if light_jac else None, jg if geom_jac else None


def _shade_pixels(
    lens: Lens,
    s: Samples,
    p: np.ndarray,
    *,
    light_jac: bool = False,
    geom_jac: bool = False,
    work: ShadeWork | None = None,
    later: list[Callable[[], tuple[Triple, Triple]]] | None = None,
) -> tuple[np.ndarray, Triple | None, Triple | None]:
    """The light of each pixel for ``A = 1`` and ``B = 0`` (before the limit of 255), with
    the exact derivatives for the three light parameters and for ``(xc, yc, rc)``.

    ``later``: a list that gets a function which gives the two derivatives of this call without
    calculating the light again (correct until the next call with the same ``work``). It stays
    empty if no sample is lit or, with NumPy, if the samples need more than one part.

    The compiled kernel (``flopshot.native``) does the work if it is there. It gives the same
    bits as the NumPy code below, which is the reference."""
    parts: list[Callable[[bool, bool], tuple[Triple | None, Triple | None]]] = []
    c, c0, dist, sin_a, alpha, inv_r0, dalpha_r, ddist_r = _sphere_state(lens, p)
    lrel_x, lrel_y, lrel_z = float(p[3]), float(p[4]), float(p[5])
    lx, ly, lz = lrel_x * dist, lrel_y * dist, lrel_z * dist
    dx, dy, dz = s.rays
    f = lens.f
    half_band = 0.5 / (f * s.across)
    cos_lo = math.cos(alpha + half_band) if alpha + half_band < math.pi else -2.0
    cos_hi = math.cos(alpha - half_band) if alpha - half_band > 0.0 else 2.0

    if native.status().library is not None:
        done = native.shade_pixels(
            (
                *c,
                *c0,
                dist,
                sin_a,
                alpha,
                inv_r0,
                dalpha_r,
                ddist_r,
                lx,
                ly,
                lz,
                lrel_x,
                lrel_y,
                lrel_z,
                cos_lo,
                cos_hi,
                f * s.across,
                lens.model.fx_px,
                lens.model.fy_px,
            ),
            s.rays,
            s.weight,
            s.owner,
            s.n_pixels,
            None if work is None else work.compiled_buffers(dx.size),
        )
        if done is not None:
            return _of_kernel(*done, light_jac=light_jac, geom_jac=geom_jac, later=later)

    lit_idx, val_s, jl_s, jg_s = shade_samples(
        dx,
        dy,
        dz,
        s.weight,
        f,
        lens.model.fx_px,
        lens.model.fy_px,
        s.across,
        c[0],
        c[1],
        c[2],
        c0[0],
        c0[1],
        c0[2],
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
        need_light=light_jac,
        need_geom=geom_jac,
        lrel_x=lrel_x,
        lrel_y=lrel_y,
        lrel_z=lrel_z,
        scale_light_with_dist=True,
        work=work,
        later=None if later is None else parts,
    )
    n_px = s.n_pixels
    if not lit_idx.size:
        zero = np.zeros(n_px, dtype=np.float64)
        jl0 = (zero, zero, zero) if light_jac else None
        jg0 = (zero, zero, zero) if geom_jac else None
        return np.zeros(n_px, dtype=np.float64), jl0, jg0
    own_l = s.owner[lit_idx] if lit_idx.size != s.owner.size else s.owner

    def of_pixels(j: Triple) -> Triple:
        return (
            np.bincount(own_l, weights=j[0], minlength=n_px),
            np.bincount(own_l, weights=j[1], minlength=n_px),
            np.bincount(own_l, weights=j[2], minlength=n_px),
        )

    if later is not None and parts:
        derivatives = parts[0]

        def pixel_derivatives() -> tuple[Triple, Triple]:
            jl_l, jg_l = derivatives(True, True)
            assert jl_l is not None and jg_l is not None
            return of_pixels(jl_l), of_pixels(jg_l)

        later.append(pixel_derivatives)
    val = np.bincount(own_l, weights=val_s, minlength=n_px)
    jl = None if jl_s is None else of_pixels(jl_s)
    jg = None if jg_s is None else of_pixels(jg_s)
    return val, jl, jg


def _shade_eval(
    lens: Lens,
    s: Samples,
    p: np.ndarray,
    *,
    light_jac: bool = False,
    geom_jac: bool = False,
) -> tuple[np.ndarray, np.ndarray | None, np.ndarray | None]:
    """``_shade_pixels`` with the derivatives as arrays of (n_pixels, 3)."""
    val, jl, jg = _shade_pixels(lens, s, p, light_jac=light_jac, geom_jac=geom_jac)
    return (
        val,
        None if jl is None else np.stack(jl, axis=1),
        None if jg is None else np.stack(jg, axis=1),
    )


def _shade(
    lens: Lens, s: Samples, p: np.ndarray, light_jac: bool = False
) -> tuple[np.ndarray, np.ndarray | None]:
    """The light of each pixel for ``A = 1`` and ``B = 0`` (before the limit of 255), and
    (``light_jac``) its derivatives for the three light parameters (n_pixels, 3)."""
    val, jl, _ = _shade_eval(lens, s, p, light_jac=light_jac, geom_jac=False)
    return val, jl


def _kasa(points: np.ndarray) -> tuple[float, float, float]:
    """The algebraic least-squares circle (Kasa) through points (n, 2)."""
    mx, my = float(points[:, 0].mean()), float(points[:, 1].mean())
    u, v = points[:, 0] - mx, points[:, 1] - my
    a = np.stack([u, v, np.ones_like(u)], axis=1)
    sol, *_ = np.linalg.lstsq(a, u * u + v * v, rcond=None)
    cx, cy = sol[0] / 2.0, sol[1] / 2.0
    return mx + cx, my + cy, math.sqrt(sol[2] + cx * cx + cy * cy)


def outline_circle(lens: Lens, p: np.ndarray) -> tuple[float, float, float] | None:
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


def start_sphere(lens: Lens, x: float, y: float, r: float) -> tuple[float, float, float]:
    """The sphere parameters whose outline is the circle ``(x, y, r)`` (three steps of a
    fixed-point iteration from the circle itself; the circle itself if an outline is not an
    ellipse)."""
    xc, yc, rc = x, y, r
    for _ in range(3):
        outline = outline_circle(lens, np.array([xc, yc, rc, 0.0, 0.0, 0.0]))
        if outline is None:
            return x, y, r
        ox, oy, orr = outline
        xc, yc, rc = xc + (x - ox), yc + (y - oy), rc + (r - orr)
    return xc, yc, rc


def huber_weights(res: np.ndarray) -> np.ndarray:
    """The robust weights (Huber, ``HUBER_DN``) of the grey level residuals ``res``."""
    a = np.abs(res)
    return np.where(a <= HUBER_DN, 1.0, HUBER_DN / np.maximum(a, 1e-9))


#: The pixels that a fit may use, made only for the window that the fit reads: a function of the
#: window ``(x0, x1, y0, y1)`` (the first pixel and the end of the columns, then of the rows)
#: that gives a bool array of ``(y1 - y0, x1 - x0)``.
UseWindow = Callable[[int, int, int, int], np.ndarray]


def use_pixels(use: np.ndarray | UseWindow, x0: int, x1: int, y0: int, y1: int) -> np.ndarray:
    """The pixels of ``use`` (a bool image, or a ``UseWindow``) in a window."""
    return use(x0, x1, y0, y1) if callable(use) else use[y0:y1, x0:x1]


@dataclass(frozen=True, slots=True, eq=False)
class _State:
    """The state of the fit of ``refine_circle`` at the parameters of a trial."""

    samples: Samples
    val: np.ndarray
    res: np.ndarray
    shade: np.ndarray
    derivatives: Callable[[], tuple[Triple, Triple]] | None


def refine_circle(
    image: np.ndarray,
    x: float,
    y: float,
    r: float,
    *,
    use: np.ndarray | UseWindow | None = None,
    background: float | None = None,
    camera_model: CameraModel | None = None,
    grey_noise: bool = True,
) -> ShadedCircle | None:
    """Fit the model of a lit sphere to the ball image near the circle ``(x, y, r)``.

    ``image``: 2-D grey levels (any number type; 255 is saturated). ``use``: a bool image of the
    pixels that the fit may use, or a function that gives them for the window of the fit
    (``UseWindow``; None: all). ``background``: the first value of ``B`` (None: the median of
    the window outside the circle). ``camera_model``: the lens of the camera
    (None, or a lens of a different image size: the nominal lens). ``grey_noise``: replace a
    noise estimate that is too small (``limit_noise_dn``); a caller that sets it must not state an
    uncertainty from the fit alone if ``noise_replaced`` is true. Gives ``None`` if the
    window has too few pixels or the normal equations are singular.
    """
    img = np.asarray(image)
    if img.ndim != 2:
        raise ValueError("refine_circle needs a 2-D image")
    h, w = img.shape
    lens = Lens.of(camera_model, img.shape)
    reach = r + WINDOW_OUT_PX
    x0, x1 = max(0, math.floor(x - reach)), min(w, math.ceil(x + reach) + 1)
    y0, y1 = max(0, math.floor(y - reach)), min(h, math.ceil(y + reach) + 1)
    if x1 - x0 < 5 or y1 - y0 < 5:
        return None
    xs_w = np.arange(x0, x1, dtype=np.float64)
    ys_w = np.arange(y0, y1, dtype=np.float64)
    r2_map = (ys_w[:, None] - y) ** 2 + (xs_w[None, :] - x) ** 2
    sel = r2_map <= reach * reach
    if use is not None:
        sel &= use_pixels(use, x0, x1, y0, y1)
    # Far inside the circle, each second pixel (a chess board) is enough for the light.
    deep_r = max(0.0, r - DEEP_PX)
    deep = r2_map < deep_r * deep_r
    chess = ((np.arange(y0, y1)[:, None] + np.arange(x0, x1)[None, :]) & 1) == 1
    sel &= ~(deep & chess)
    iy, ix = np.nonzero(sel)
    px = xs_w[ix]
    py = ys_w[iy]
    obs = img[y0:y1, x0:x1][iy, ix].astype(np.float64)
    if obs.size < 50:
        return None
    sat = obs >= 255.0
    dist_px = np.sqrt((px - x) ** 2 + (py - y) ** 2)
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
            *start_sphere(lens, x, y, r),
            0.0,
            0.0,
            0.0,
            max(amp0, 10.0),
            background,
            0.0,
            0.0,
        ]
    )
    center_rays = lens.rays(px, py)
    sub_cache = SubRayCache(lens, px, py, (_SUB_X, _SUB_Y))
    shade_work = ShadeWork()
    edge_cache: list = [None, None]
    jtw_buf = np.empty((_N_PARAMS, obs.size), dtype=np.float64)

    def model(q: np.ndarray, shade: np.ndarray) -> np.ndarray:
        return q[7] + q[8] * bu + q[9] * bv + q[6] * shade

    def residuals(val: np.ndarray) -> np.ndarray:
        res = obs - np.minimum(val, 255.0)
        res[(val >= 255.0) & sat] = 0.0
        return res

    def samples_of(q: np.ndarray) -> Samples:
        return make_samples(
            lens,
            px,
            py,
            q,
            center_rays=center_rays,
            sub_cache=sub_cache,
            edge_cache=edge_cache,
        )

    jtj = np.eye(_N_PARAMS)
    jac = np.empty((_N_PARAMS, obs.size), dtype=np.float64)
    # The model and the residuals at the parameters of the last ``linearise``.
    at_normal: tuple[np.ndarray, np.ndarray] | None = None

    # The state of the fit: the samples, the model, the residuals and the light at the
    # parameters, and the function that gives the derivatives from the same light (or None).
    # ``linearise`` gets the state of the trial directly before it, thus the values in
    # ``shade_work`` are still those of this trial (issue #323).
    def linearise(q: np.ndarray, state: _State | None) -> Normal:
        nonlocal at_normal
        if state is not None and state.derivatives is not None:
            shade, val, res = state.shade, state.val, state.res
            jlight, jgeom = state.derivatives()
        else:
            s_cur = samples_of(q) if state is None else state.samples
            shade, jl, jg = _shade_pixels(
                lens, s_cur, q, light_jac=True, geom_jac=True, work=shade_work
            )
            assert jl is not None and jg is not None
            jlight, jgeom = jl, jg
            val = model(q, shade)
            res = residuals(val)
        amp = q[6]
        for k in range(3):
            np.multiply(amp, jgeom[k], out=jac[k])
            np.multiply(amp, jlight[k], out=jac[3 + k])
        jac[6] = shade
        jac[7] = 1.0
        jac[8] = bu
        jac[9] = bv
        # The model is limited to 255: there its derivatives are 0.
        jac[:, val >= 255.0] = 0.0
        wts = huber_weights(res)
        np.multiply(jac, wts, out=jtw_buf)
        np.matmul(jtw_buf, jac.T, out=jtj)
        at_normal = val, res
        return Normal(jtj, jtw_buf @ res, np.diag(jtj) + 1e-12, float(np.sum(wts * res * res)))

    def trial(q: np.ndarray) -> tuple[float, _State] | None:
        if not np.all(np.isfinite(q)) or q[2] <= 1.0:
            return None
        sq = samples_of(q)
        later: list[Callable[[], tuple[Triple, Triple]]] = []
        shade = _shade_pixels(lens, sq, q, work=shade_work, later=later)[0]
        vq = model(q, shade)
        rq = residuals(vq)
        state = _State(sq, vq, rq, shade, later[0] if later else None)
        return float(np.sum(huber_weights(rq) * rq * rq)), state

    def finished(s: Step) -> str | None:
        # Stop at the minimum: the centre does not move any more, or the cost does not
        # decrease any more. (With a saturated ball, the light parameters can drift along a
        # flat valley of the cost; the circle does not change, thus the cost rule stops it.)
        at_minimum = (
            float(np.max(np.abs(s.step[:3]))) < CONVERGED_PX
            or s.cost_before - s.cost <= COST_RTOL * s.cost_before
        )
        return "converged" if at_minimum else None

    fit = minimise(p, None, linearise, trial, finished, _RULES)
    if fit.reason == "singular":
        return None
    # No smaller cost near this point ("no_decrease") is also a minimum.
    converged = fit.reason != "limit"
    p = fit.p
    if fit.reason == "no_decrease" or fit.state is None:
        assert at_normal is not None
        val, res = at_normal
    else:
        val, res = fit.state.val, fit.state.res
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
    win_img = img[y0:y1, x0:x1]
    noise = pixel_noise_dn(
        win_img.astype(np.float64),
        (r2_map < (SMOOTH_FRACTION * r) ** 2) & (win_img < 255),
    )
    replaced = False
    if grey_noise and inner.any():
        noise, replaced = limit_noise_dn(noise, float(np.median(obs[inner])))
    outline = outline_circle(lens, p)
    if outline is None:
        return None
    ox, oy, orr = outline
    around = used & outside
    outside_rms = float(np.sqrt(np.mean(res[around] ** 2))) if around.any() else math.nan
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
        iterations=fit.iterations,
        converged=converged,
        robust_dn=robust_dn,
        noise_dn=noise,
        noise_replaced=replaced,
        background_slope=(float(p[8]) / reach, float(p[9]) / reach),
        outside_rms_dn=outside_rms,
    )


def limit_noise_dn(noise: float, grey: float) -> tuple[float, bool]:
    """The noise (grey levels) for the fit ratio, and true if it is not the estimate ``noise`` of
    ``pixel_noise_dn``. An estimate of ``REPLACED_NOISE_MAX_DN`` or less tells only that the image
    has no fine noise (the compression of the camera removes it), not that the model must fit to
    the rounding: then the noise is ``GREY_NOISE_FRACTION`` x ``grey`` (the median grey level
    inside the ball), if this is more. A larger estimate, or one that is not known, does not
    change.

    It is not a part of ``pixel_noise_dn``: ``clublight.sphere_pixels`` uses that value for the
    limit of a pixel. The fit of a chain of spheres (``overlap``, step 12) does not use it: with a
    larger noise, a chain of spheres fits a smooth long object (a trouser leg)."""
    replacement = GREY_NOISE_FRACTION * grey
    if noise <= REPLACED_NOISE_MAX_DN and noise < replacement:
        return replacement, True
    return noise, False


def pixel_noise_dn(window: np.ndarray, smooth: np.ndarray) -> float:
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
