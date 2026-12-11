"""The first detector: classical image processing (vision-design.md section 7.3, task V4-T1).

Steps (all thresholds are first values):

1. to 3. The region stage, ``regions.find_regions``.
4. Edge points (``edge_points``): from the centre of the region, 64 radial lines. On each line
   the image is sampled (bicubic, 0.25 px steps) from 0.4 to 1.6 times the radius of the
   region. The edge is the maximum of the falling gradient along the line, with a parabola
   through three samples (sub-pixel). The point is kept if the gradient is more than 10 grey
   levels for each pixel. Its weight is its gradient.
5. The circle fit, ``circlefit.fit_circle``.
6. Accept the circle of step 5 if: ``r`` is in the range of the context, 16 or more edge
   points remain, ``arc_deg`` is 120 degrees or more, and the RMS of the residuals is 1.0 px
   or less.
6a. The shading refinement of an accepted circle, ``shading.refine_circle``: the fit of the
   image of a lit sphere removes the bias of the side light (the circle of step 5 is 0.5 px to
   2.5 px wrong on ``flopshot.synth`` frames). If the refinement fails, the circle of step 5
   stays.
7. ``centre_sigma_px`` and ``r_sigma_px`` from the circle fit (``circlefit``), or the
   uncertainty of the refinement if that is larger.
8. ``confidence = (arc_deg / 360) x exp(-RMS / 0.5 px) x min(1, contrast / 80)``. The
   contrast is ``brightness`` minus the background level.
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
from flopshot.analysis.detect.circlefit import CircleFit, fit_circle
from flopshot.analysis.detect.interface import DetectContext
from flopshot.analysis.detect.regions import Region, RegionSearch, find_regions
from flopshot.analysis.types import BallObservation, ClubObservation, FrameDetections

DETECTOR_NAME = "classic"
DETECTOR_VERSION = "1.0.0"

# --- First values (vision-design.md section 7.3) ------------------------------------------------

#: Step 4: the radial lines, their range relative to the radius of the region, the sample step
#: and the smallest gradient (grey levels for each pixel).
EDGE_RAYS = 64
EDGE_INNER_FACTOR = 0.4
EDGE_OUTER_FACTOR = 1.6
EDGE_STEP_PX = 0.25
EDGE_MIN_GRADIENT = 10.0
#: Step 6: the limits of an accepted circle.
ACCEPT_MIN_POINTS = 16
ACCEPT_MIN_ARC_DEG = 120.0
ACCEPT_MAX_RMS_PX = 1.0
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


def _accept(fit: CircleFit, context: DetectContext) -> bool:
    return (
        context.ball_r_min_px <= fit.r <= context.ball_r_max_px
        and fit.n_points >= ACCEPT_MIN_POINTS
        and fit.arc_deg >= ACCEPT_MIN_ARC_DEG
        and fit.rms_px <= ACCEPT_MAX_RMS_PX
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


def ball_in_region(
    image: np.ndarray, region: Region, context: DetectContext, search: RegionSearch
) -> BallObservation | None:
    """Steps 4 to 8 for one region: the ball observation, or ``None``."""
    r0 = min(max(region.radius_px, context.ball_r_min_px), context.ball_r_max_px)
    edges = edge_points(image, region.x, region.y, r0)
    if edges.points.shape[0] < ACCEPT_MIN_POINTS:
        return None
    try:
        fit = fit_circle(edges.points, edges.gradients)
    except ValueError:
        return None
    if not _accept(fit, context):
        return None
    background = search.background_level
    # Step 6a: the shading refinement (module ``shading``).
    cx, cy, cr = fit.x, fit.y, fit.r
    centre_sigma, r_sigma = fit.centre_sigma_px, fit.r_sigma_px
    shaded = shading.refine_circle(
        image,
        cx,
        cy,
        cr,
        use=_fit_mask(search, region, edges, fit),
        background=background,
        camera_model=context.camera_model,
    )
    limit = shading.MAX_SHIFT_FRACTION * cr
    if (
        shaded is not None
        and shaded.converged
        and context.ball_r_min_px <= shaded.r <= context.ball_r_max_px
        and math.hypot(shaded.x - cx, shaded.y - cy) <= limit
        and abs(shaded.r - cr) <= limit
    ):
        cx, cy, cr = shaded.x, shaded.y, shaded.r
        centre_sigma = max(centre_sigma, shaded.centre_sigma_px)
        r_sigma = max(r_sigma, shaded.r_sigma_px)
    brightness, saturated = _disc_stats(image, cx, cy, cr)
    contrast = max(0.0, brightness - background)
    confidence = (
        (fit.arc_deg / 360.0)
        * math.exp(-fit.rms_px / CONFIDENCE_RMS_PX)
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
