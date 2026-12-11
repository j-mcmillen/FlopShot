"""The first detector: classical image processing (vision-design.md section 7.3, task V4-T1).

Steps (all thresholds are first values):

1. to 3. The region stage, ``regions.find_regions``.
4. Edge points (``edge_points``): from the centre of the region, 64 radial lines. On each line
   the image is sampled (bicubic, 0.25 px steps) from 0.4 to 1.6 times the radius of the
   region. The edge is the maximum of the falling gradient along the line, with a parabola
   through three samples (sub-pixel). The point is kept if the gradient is more than
   ``edge_threshold(contrast)`` grey levels for each pixel: 0.1 x the contrast of the region
   (95th percentile of its pixels minus the background), not below 4 (the noise) and not above
   10 (the value of the first version). Its weight is its gradient.
5. The circle fit, ``circlefit.fit_circle``.
6. Accept the circle of step 5 for the refinement if: ``r`` is in the range of the context, 16
   or more edge points remain, ``arc_deg`` is 120 degrees or more, and the RMS of the
   residuals is 0.15 x ``r`` or less (a loose gate: the edge of a ball lit from the side or of
   a marked ball is not a circle).
6a. The shading refinement, ``shading.refine_circle``: the fit of the image of a lit sphere
   removes the bias of the side light (the circle of step 5 is 0.5 px to 3 px wrong on
   ``flopshot.synth`` frames). The refined circle is used if the fit gives a result (it
   converged, or it reached the limit of the iterations with a smaller cost), its radius is
   in the range of the context, its centre and its radius are within 0.15 x ``r`` of the
   circle of step 5, and the model fits the image: ``fit_ratio`` (robust RMS of the grey
   level residuals / pixel noise of the image) is 3 or less, or not known (a saturated ball).
   Else the circle of step 5 is used only if the RMS of its residuals is 1.0 px or less (the
   strict gate), and ``refined`` is false.
7. Uncertainty (``BallObservation.refined`` tells which case applies):

   - A refined circle: ``sqrt((s x max(1, q))^2 + (m r)^2 + (k f r)^2)``, with ``s`` the
     uncertainty of the refinement from its normal equations, ``q`` the ``fit_ratio``, ``m =
     0.001 x (1 + 12 x max(0, q - 1))`` (the error of the model: the motion blur, the
     background, the light; it grows when the model does not fit to the noise), ``f`` the
     saturated fraction and ``k = 0.003``. Minimum 0.05 px.
   - The circle of step 5: the uncertainty of the circle fit and the bias of the side light,
     ``sqrt(sigma_fit^2 + (0.02 r)^2)`` (the RMS of the error of step 5 for each axis is
     0.020 x ``r`` to 0.023 x ``r`` at 0.5 m and 0.014 x ``r`` to 0.017 x ``r`` at 0.7 m on
     synthetic frames, default and study profiles, a normal and a saturated ball; the largest
     error is 0.05 x ``r`` for the default profile and 0.09 x ``r`` for the study profile).
8. ``confidence = (arc_deg / 360) x exp(-e / 0.5 px) x min(1, contrast / 80)``. ``e``: the
   RMS of the circle fit (step 5 circle), or ``0.5 px x max(0, q - 1)`` (refined circle: the
   edge points of a ball lit from the side are not on a circle, the fit of the refinement
   tells more). The contrast is ``brightness`` minus the background level.
9. Club head: a region that gives no ball and that has an area of 2 ball images or more
   (``pi x r^2`` with ``r`` the middle of the radius range of the context). The first version
   gives the centre of the region and its box, with ``confidence`` 0.5. Task V6-T1 gives the
   club head detector.

A region that is ``merged`` (step 3) can still give one observation, with ``merged`` true
(section 7.3, "Cases that fail").

No I/O, no state between calls (section 7.1). NumPy and OpenCV only.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

from flopshot.analysis.detect import shading
from flopshot.analysis.detect.circlefit import SIGMA_MIN_PX, CircleFit, fit_circle
from flopshot.analysis.detect.interface import DetectContext
from flopshot.analysis.detect.regions import Region, RegionSearch, find_regions
from flopshot.analysis.types import BallObservation, ClubObservation, FrameDetections

DETECTOR_NAME = "classic"
DETECTOR_VERSION = "1.1.0"

# --- First values (vision-design.md section 7.3) ------------------------------------------------

#: Step 4: the radial lines, their range relative to the radius of the region, the sample step
#: and the smallest gradient (grey levels for each pixel).
EDGE_RAYS = 64
EDGE_INNER_FACTOR = 0.4
EDGE_OUTER_FACTOR = 1.6
EDGE_STEP_PX = 0.25
EDGE_MIN_GRADIENT = 10.0
#: Step 4: the smallest gradient relative to the contrast of the region, and its lower limit
#: against the noise (grey levels for each pixel; ``edge_threshold``).
EDGE_GRADIENT_FRACTION = 0.1
EDGE_GRADIENT_FLOOR = 4.0
#: Step 6: the limits of an accepted circle. The RMS limit of the circle of step 5 before the
#: refinement is loose, relative to the radius (the edge of a ball lit from the side is not a
#: circle: RMS 1 px to 2 px on synthetic frames with toed cameras; the marks of a marked ball
#: give edge points inside the ball: RMS 3 px to 7 px). The refinement then decides (its own
#: gates). The strict limit (px) applies to a circle of step 5 that the detector gives without
#: the refinement.
ACCEPT_MIN_POINTS = 16
ACCEPT_MIN_ARC_DEG = 120.0
ACCEPT_MAX_RMS_PX = 1.0
ACCEPT_MAX_RMS_FRACTION_REFINE = 0.15
#: Step 6a: the refinement is not used if the robust RMS of its grey level residuals is more
#: than this many times the pixel noise (the model does not fit the image).
FIT_RATIO_MAX = 3.0
#: Step 7, a refined circle: the part of the model error relative to the radius (it covers
#: the motion blur and the other errors of the model that remain on synthetic frames), its
#: growth with the excess of the fit ratio over 1, and the part of a saturated ball (times the
#: saturated fraction). Step 7, the circle of step 5: the bias of the side light relative to
#: the radius. The values come from the measurements of section 7.3 of vision-design.md.
MODEL_SIGMA_FRACTION = 1.0e-3
FIT_RATIO_GAIN = 12.0
SATURATION_SIGMA_FRACTION = 3.0e-3
EDGE_BIAS_FRACTION = 0.02
#: Step 8: the scales of the confidence.
CONFIDENCE_RMS_PX = 0.5
CONFIDENCE_CONTRAST = 80.0
#: Step 9: a club head has an area of this many ball images or more, and this confidence.
CLUB_MIN_BALL_AREAS = 2.0
CLUB_CONFIDENCE = 0.5


@dataclass(frozen=True, slots=True, eq=False)
class EdgePoints:
    """The edge points of step 4 (image coordinates, px)."""

    #: (n, 2) the kept points.
    points: np.ndarray
    #: (n,) the gradient at each point (grey levels for each pixel): the weight of the fit.
    gradients: np.ndarray
    #: (n,) the direction of the radial line of each point (radians from +x toward +y).
    angles: np.ndarray


def _sample(image: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Bicubic samples of ``image`` at the points ``(x, y)`` (OpenCV ``remap``)."""
    mx = np.asarray(x, dtype=np.float32)
    my = np.asarray(y, dtype=np.float32)
    out = cv2.remap(image, mx, my, cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return out.astype(np.float64)


def edge_points(
    image: np.ndarray,
    x: float,
    y: float,
    r: float,
    *,
    rays: int = EDGE_RAYS,
    min_gradient: float = EDGE_MIN_GRADIENT,
) -> EdgePoints:
    """Step 4: the edge points of a bright disc near ``(x, y)`` with a radius of about ``r``.

    ``image``: 2-D, any number type (a mean of frames is permitted). Public, so that the
    fixture solver can take the points, remove the points of a sector (the seat of a fixture
    ball) and give the rest to ``fit_circle``.
    """
    img = np.asarray(image, dtype=np.float32)
    angles = np.linspace(0.0, 2.0 * math.pi, rays, endpoint=False)
    s = np.arange(EDGE_INNER_FACTOR * r, EDGE_OUTER_FACTOR * r, EDGE_STEP_PX)
    ca, sa = np.cos(angles), np.sin(angles)
    prof = _sample(img, x + np.outer(ca, s), y + np.outer(sa, s))  # (rays, samples)
    grad = -np.gradient(prof, EDGE_STEP_PX, axis=1)
    i = np.argmax(grad[:, 1:-1], axis=1) + 1
    rows = np.arange(rays)
    g0, g1, g2 = grad[rows, i - 1], grad[rows, i], grad[rows, i + 1]
    den = g0 - 2.0 * g1 + g2
    safe = np.where(den < 0.0, den, -1.0)
    off = np.where(den < 0.0, 0.5 * (g0 - g2) / safe, 0.0)
    rr = s[i] + off * EDGE_STEP_PX
    keep = g1 > min_gradient
    pts = np.stack([x + rr * ca, y + rr * sa], axis=1)
    return EdgePoints(pts[keep], g1[keep], angles[keep])


def _disc_stats(image: np.ndarray, x: float, y: float, r: float) -> tuple[float, float]:
    """The mean grey level and the part of the pixels at 255 of the pixels whose centres are
    inside the circle."""
    h, w = image.shape
    x0, x1 = max(0, math.floor(x - r)), min(w, math.ceil(x + r) + 1)
    y0, y1 = max(0, math.floor(y - r)), min(h, math.ceil(y + r) + 1)
    if x0 >= x1 or y0 >= y1:
        return 0.0, 0.0
    yy, xx = np.mgrid[y0:y1, x0:x1]
    inside = (xx - x) ** 2 + (yy - y) ** 2 <= r * r
    values = image[y0:y1, x0:x1][inside]
    if values.size == 0:
        return 0.0, 0.0
    return float(values.mean()), float(np.count_nonzero(values == 255)) / values.size


def _accept(fit: CircleFit, context: DetectContext, max_rms_px: float) -> bool:
    return (
        context.ball_r_min_px <= fit.r <= context.ball_r_max_px
        and fit.n_points >= ACCEPT_MIN_POINTS
        and fit.arc_deg >= ACCEPT_MIN_ARC_DEG
        and fit.rms_px <= max_rms_px
    )


def _fit_mask(
    search: RegionSearch, region: Region, edges: EdgePoints, fit: CircleFit
) -> np.ndarray:
    """The pixels that the shading refinement may use: not in another bright region, and not
    in the outer part of a sector around an edge point that the circle fit removed."""
    labels = search.labels
    assert labels is not None
    use = (labels == 0) | (labels == region.label)
    bad = edges.angles[~fit.inliers]
    if bad.size:
        h, w = labels.shape
        reach = fit.r + shading.WINDOW_OUT_PX + 1.0
        x0, x1 = max(0, math.floor(fit.x - reach)), min(w, math.ceil(fit.x + reach) + 1)
        y0, y1 = max(0, math.floor(fit.y - reach)), min(h, math.ceil(fit.y + reach) + 1)
        yy, xx = np.mgrid[y0:y1, x0:x1]
        ang = np.arctan2(yy - fit.y, xx - fit.x)
        outer = np.hypot(xx - fit.x, yy - fit.y) > shading.SECTOR_INNER * fit.r
        half = math.radians(180.0 / EDGE_RAYS + shading.SECTOR_HALF_DEG)
        near = np.zeros(ang.shape, dtype=bool)
        for a in bad:
            near |= np.abs((ang - a + math.pi) % (2.0 * math.pi) - math.pi) <= half
        use[y0:y1, x0:x1] &= ~(near & outer)
    return use


def region_contrast(image: np.ndarray, region: Region, search: RegionSearch) -> float:
    """The contrast of a region: the 95th percentile of its pixels minus the background
    level (grey levels)."""
    labels = search.labels
    assert labels is not None
    x0, x1 = round(region.box_x_min + 0.5), round(region.box_x_max + 0.5)
    y0, y1 = round(region.box_y_min + 0.5), round(region.box_y_max + 0.5)
    values = image[y0:y1, x0:x1][labels[y0:y1, x0:x1] == region.label]
    if values.size == 0:
        return 0.0
    return max(0.0, float(np.percentile(values, 95)) - search.background_level)


def edge_threshold(contrast: float) -> float:
    """Step 4: the smallest gradient of an edge point of a region with this contrast:
    ``EDGE_GRADIENT_FRACTION x contrast``, not below ``EDGE_GRADIENT_FLOOR`` (the noise) and not
    above ``EDGE_MIN_GRADIENT`` (the value of the first version, thus the same points for a
    ball of 100 grey levels of contrast or more)."""
    return min(EDGE_MIN_GRADIENT, max(EDGE_GRADIENT_FLOOR, EDGE_GRADIENT_FRACTION * contrast))


@dataclass(frozen=True, slots=True)
class _Refined:
    """The circle and the uncertainty of step 6a and 7 for a refined ball (see the module
    text)."""

    x: float
    y: float
    r: float
    centre_sigma_px: float
    r_sigma_px: float
    #: The RMS term of the confidence (px).
    rms_px: float


def _model_sigma(shaded: shading.ShadedCircle, saturated: float) -> tuple[float, float]:
    """Step 7 for a refined circle: the uncertainty of the centre and of the radius (px)."""
    ratio = shaded.fit_ratio
    known = math.isfinite(ratio)
    excess = max(0.0, ratio - 1.0) if known else 0.0
    inflate = max(1.0, ratio) if known else 1.0
    model = MODEL_SIGMA_FRACTION * shaded.r * (1.0 + FIT_RATIO_GAIN * excess)
    sat = SATURATION_SIGMA_FRACTION * saturated * shaded.r
    centre = math.sqrt((shaded.centre_sigma_px * inflate) ** 2 + model**2 + sat**2)
    radius = math.sqrt((shaded.r_sigma_px * inflate) ** 2 + model**2 + sat**2)
    return max(SIGMA_MIN_PX, centre), max(SIGMA_MIN_PX, radius)


def _refine(
    image: np.ndarray,
    region: Region,
    context: DetectContext,
    search: RegionSearch,
    edges: EdgePoints,
    fit: CircleFit,
) -> _Refined | None:
    """Step 6a and its gates: the refined circle, or ``None`` if it is not used."""
    shaded = shading.refine_circle(
        image,
        fit.x,
        fit.y,
        fit.r,
        use=_fit_mask(search, region, edges, fit),
        background=search.background_level,
        camera_model=context.camera_model,
    )
    if shaded is None:
        return None
    limit = shading.MAX_SHIFT_FRACTION * fit.r
    if not (
        math.isfinite(shaded.centre_sigma_px)
        and context.ball_r_min_px <= shaded.r <= context.ball_r_max_px
        and math.hypot(shaded.x - fit.x, shaded.y - fit.y) <= limit
        and abs(shaded.r - fit.r) <= limit
        and not shaded.fit_ratio > FIT_RATIO_MAX
    ):
        return None
    _, saturated = _disc_stats(image, shaded.x, shaded.y, shaded.r)
    c_sig, r_sig = _model_sigma(shaded, saturated)
    ratio = shaded.fit_ratio
    rms = CONFIDENCE_RMS_PX * max(0.0, ratio - 1.0) if math.isfinite(ratio) else 0.0
    return _Refined(shaded.x, shaded.y, shaded.r, c_sig, r_sig, rms)


def ball_in_region(
    image: np.ndarray, region: Region, context: DetectContext, search: RegionSearch
) -> BallObservation | None:
    """Steps 4 to 8 for one region: the ball observation, or ``None``."""
    r0 = min(max(region.radius_px, context.ball_r_min_px), context.ball_r_max_px)
    contrast0 = region_contrast(image, region, search)
    edges = edge_points(image, region.x, region.y, r0, min_gradient=edge_threshold(contrast0))
    if edges.points.shape[0] < ACCEPT_MIN_POINTS:
        return None
    try:
        fit = fit_circle(edges.points, edges.gradients)
    except ValueError:
        return None
    if not _accept(fit, context, ACCEPT_MAX_RMS_FRACTION_REFINE * fit.r):
        return None
    background = search.background_level
    # Step 6a: the shading refinement (module ``shading``) and its gates.
    refined = _refine(image, region, context, search, edges, fit)
    if refined is not None:
        cx, cy, cr = refined.x, refined.y, refined.r
        centre_sigma, r_sigma = refined.centre_sigma_px, refined.r_sigma_px
        rms_term = refined.rms_px
    else:
        # The circle of step 5 only with the strict gate, and with the bias of the side
        # light in its uncertainty (see the module text, step 7).
        if fit.rms_px > ACCEPT_MAX_RMS_PX:
            return None
        cx, cy, cr = fit.x, fit.y, fit.r
        bias = EDGE_BIAS_FRACTION * fit.r
        centre_sigma = math.hypot(fit.centre_sigma_px, bias)
        r_sigma = math.hypot(fit.r_sigma_px, bias)
        rms_term = fit.rms_px
    brightness, saturated = _disc_stats(image, cx, cy, cr)
    contrast = max(0.0, brightness - background)
    confidence = (
        (fit.arc_deg / 360.0)
        * math.exp(-rms_term / CONFIDENCE_RMS_PX)
        * min(1.0, contrast / CONFIDENCE_CONTRAST)
    )
    return BallObservation(
        camera=context.camera,
        frame=context.frame,
        x=cx,
        y=cy,
        r=cr,
        confidence=float(min(1.0, max(0.0, confidence))),
        centre_sigma_px=centre_sigma,
        r_sigma_px=r_sigma,
        brightness=brightness,
        saturated_fraction=saturated,
        arc_deg=fit.arc_deg,
        merged=region.merged,
        refined=refined is not None,
    )


def _club(region: Region, context: DetectContext) -> ClubObservation | None:
    r_mid = 0.5 * (context.ball_r_min_px + context.ball_r_max_px)
    if region.area_px < CLUB_MIN_BALL_AREAS * math.pi * r_mid * r_mid:
        return None
    return ClubObservation(
        camera=context.camera,
        frame=context.frame,
        x=region.x,
        y=region.y,
        box_x_min=region.box_x_min,
        box_y_min=region.box_y_min,
        box_x_max=region.box_x_max,
        box_y_max=region.box_y_max,
        confidence=CLUB_CONFIDENCE,
    )


def _valid_image(image: object) -> bool:
    return (
        isinstance(image, np.ndarray)
        and image.dtype == np.uint8
        and image.ndim == 2
        and image.size > 0
    )


class ClassicDetector:
    """The first detector of section 7.3. It keeps no data between calls."""

    name: str = DETECTOR_NAME
    version: str = DETECTOR_VERSION

    def detect(self, image: np.ndarray, context: DetectContext) -> FrameDetections:
        if not _valid_image(image):
            return self._result(context, "no_image", (), (), 0.0)
        search: RegionSearch = find_regions(image, context)
        if not search.regions:
            return self._result(context, "dark", (), (), search.background_level)
        balls: list[BallObservation] = []
        clubs: list[ClubObservation] = []
        for region in search.regions:
            ball = ball_in_region(image, region, context, search)
            if ball is not None:
                balls.append(ball)
                continue
            club = _club(region, context)
            if club is not None:
                clubs.append(club)
        return self._result(context, "ok", tuple(balls), tuple(clubs), search.background_level)

    def _result(
        self,
        context: DetectContext,
        status: str,
        balls: tuple[BallObservation, ...],
        clubs: tuple[ClubObservation, ...],
        background: float,
    ) -> FrameDetections:
        return FrameDetections(
            camera=context.camera,
            frame=context.frame,
            status=status,  # type: ignore[arg-type]
            balls=balls,
            clubs=clubs,
            background_level=background,
            detector=self.name,
            detector_version=self.version,
        )
