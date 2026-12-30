"""Ball images in the light of the club head (vision-design.md section 7.3, step 13; issue #327).

Why: a frame has the light of all the flashes. The club head of one flash and the ball of a
different flash can be at the same place of the frame: the light of the two adds. The region
stage (steps 1 to 3a) then gives one bright region for the ball images and the club heads. The
region is too large for steps 4 to 12, or the circle of a ball image in it fails the gate of step
6a, because the light of the club head is not in the model of a lit sphere.

Facts that this step uses:

- The light adds. The outline of the ball image is still a step of the grey level, with the
  height that it has without the club head, except where the frame is saturated.
- The light of the club head is never negative. The pixels of the ball image without it are the
  pixels of a lit sphere on the background of the frame. A mark is darker, the club head brighter.

Method:

1. Edge pixels (``edge_pixels``) in the area of the lost regions: the maxima of the gradient of
   the smoothed image along its direction, sub-pixel.
2. Circles (``circle_candidates``): each edge pixel votes for the centres on its line toward the
   bright side, one for each radius of the range of the context (a Hough transform with the
   direction of the gradient). The places with the most votes get the circle fit of step 5 with
   the edge pixels near the circle whose gradient points to its centre.
3. The pixels of the lit sphere (``sphere_pixels``): a random sample search (fixed seed) for the
   light of a sphere (Lambert, far light: linear in the normal of the surface) that agrees with the
   most pixels inside the circle, on the background level of the frame. The pixels that do not
   agree (the club head, a mark, a different ball image) are not used by the refinement.
4. The refinement of step 6a (``shading.refine_circle``) with these pixels. Near the outline and
   outside it, only the sectors where the ball image has its own light inside and the background
   outside. Two runs: the second run makes the pixels again from the result of the first one.

The detector (classic.py, step 13) decides if it uses a result, and makes its uncertainty.

No I/O, no state. NumPy and OpenCV only.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import cv2
import numpy as np

from flopshot.analysis.calibration import CameraModel
from flopshot.analysis.detect import shading
from flopshot.analysis.detect.circlefit import circle_only

# --- First values (vision-design.md section 7.3, step 13) ---------------------------------------

#: Part 1: the smoothing of the image (px, standard deviation), the smallest gradient (grey levels
#: for each pixel) and how far outside the lost regions an edge pixel can be (px).
EDGE_SMOOTH_PX = 1.0
EDGE_MIN_GRADIENT = 5.0
EDGE_REACH_PX = 3
#: Part 2: the cell of the votes (px), the step of the radius (px), and the most places that get a
#: circle fit.
VOTE_CELL_PX = 3.0
VOTE_RADIUS_STEP_PX = 2.0
CANDIDATES_MAX = 14
#: Part 2: two places nearer than this part of ``r_min`` are the same place.
SEPARATION_FRACTION = 0.25
#: Part 2: the distance of an edge pixel to the circle for the runs of the circle fit (px), the
#: smallest cosine of the angle between its gradient and the direction to the centre, and the
#: angle bins of the arc.
FIT_TOLERANCES_PX = (5.0, 3.0, 2.0)
DIRECTION_COS_MIN = 0.94
ARC_BINS = 64
POINTS_MIN = 16
#: Part 3: the pixels nearer than this to the outline are not used (px), the most pixels of the
#: search, its trials, its seed, and the limit of the residual of a pixel of the sphere: this many
#: times the pixel noise, not below the smallest value (grey levels).
INNER_BAND_PX = 3.0
SAMPLE_PIXELS = 900
SAMPLE_TRIALS = 300
SAMPLE_SEED = 0
RESIDUAL_NOISES = 3.0
RESIDUAL_MIN_DN = 6.0
SATURATED_LEVEL = 250
#: Part 3: with fewer pixels below ``SATURATED_LEVEL`` than this part of the disc, the light of the
#: sphere is not known: the saturated pixels are the pixels of the sphere (the ball at rest).
FREE_MIN_SHARE = 0.1
#: Part 4: a sector is used if this part of its ring inside the outline is of the sphere, and this
#: part of its ring outside is background. The widths of the rings (px).
SECTOR_INSIDE_MIN = 0.7
SECTOR_OUTSIDE_MIN = 0.9
SECTOR_RING_PX = 8.0
SECTOR_OUTER_PX = 6.0
SECTOR_GAP_PX = 2.5
#: Gates before a refinement: the smallest part of the outline with edge pixels (120 degrees, the
#: arc of step 6), the smallest part of the inner disc of the lit sphere, and the smallest part of
#: the sectors (in the first and in the second run). The largest shift of the centre and the
#: largest change of the radius from the circle of the edge pixels (relative to the radius).
ARC_MIN = 1.0 / 3.0
SHARE_MIN = 0.35
SECTORS_MIN_FIRST = 0.02
SECTORS_MIN = 0.12
SHIFT_FRACTION_MAX = 0.15
#: A circle nearer than this part of the radius to a known ball image is the same image.
KNOWN_FRACTION = 0.5


@dataclass(frozen=True, slots=True, eq=False)
class EdgePixels:
    """The edge pixels of part 1: the place (sub-pixel) and the unit vector of the gradient (it
    points to the bright side)."""

    x: np.ndarray
    y: np.ndarray
    dx: np.ndarray
    dy: np.ndarray


@dataclass(frozen=True, slots=True)
class Candidate:
    """A circle of part 2, and the part of its outline that has edge pixels (0 to 1)."""

    x: float
    y: float
    r: float
    arc: float


@dataclass(frozen=True, slots=True)
class ClubLightBall:
    """A ball image of this step."""

    #: The circle of the edge pixels (part 2).
    start: Candidate
    #: The refined circle of the first and of the second run (part 4).
    first: shading.ShadedCircle
    circle: shading.ShadedCircle
    #: The part of the inner disc whose pixels are of the lit sphere, and the part of the
    #: sectors that the second run used (0 to 1).
    share: float
    sectors: float
    #: The mean grey level of the lit sphere inside the circle: the light of the ball image
    #: without the light of the club head.
    brightness: float


@dataclass(frozen=True, slots=True, eq=False)
class SpherePixels:
    """The pixels of the lit sphere (part 3): the mask (bool) of a window whose first pixel is
    ``(x0, y0)``, their part of the inner disc, and the mean grey level of the sphere."""

    x0: int
    y0: int
    mask: np.ndarray
    share: float
    brightness: float


def edge_pixels(
    image: np.ndarray,
    area: np.ndarray,
    *,
    min_gradient: float = EDGE_MIN_GRADIENT,
    smooth_px: float = EDGE_SMOOTH_PX,
) -> EdgePixels:
    """Part 1. ``area``: the pixels of the lost regions (bool, the shape of the image). The dim ball
    images (``dimball``) have other values of ``min_gradient`` and ``smooth_px``."""
    smooth = cv2.GaussianBlur(image.astype(np.float32), (0, 0), smooth_px)
    gx = cv2.Scharr(smooth, cv2.CV_32F, 1, 0) / 32.0
    gy = cv2.Scharr(smooth, cv2.CV_32F, 0, 1) / 32.0
    # Not cv2.magnitude: its last bits depend on the place of the arrays in the memory, thus the
    # same frame gave different last digits in two runs (issue #323).
    size = np.sqrt(gx * gx + gy * gy)
    side = 2 * EDGE_REACH_PX + 1
    near = cv2.dilate(area.astype(np.uint8), np.ones((side, side), np.uint8)) != 0
    near[0, :] = near[-1, :] = near[:, 0] = near[:, -1] = False
    yy, xx = np.nonzero((size > min_gradient) & near)
    m = size[yy, xx]
    dx, dy = gx[yy, xx] / m, gy[yy, xx] / m
    before = _bilinear(size, xx - dx, yy - dy)
    after = _bilinear(size, xx + dx, yy + dy)
    keep = (m >= before) & (m > after)
    before, m, after = before[keep], m[keep], after[keep]
    den = before - 2.0 * m + after
    off = np.where(den < 0.0, 0.5 * (before - after) / np.where(den < 0.0, den, -1.0), 0.0)
    dx, dy = dx[keep].astype(np.float64), dy[keep].astype(np.float64)
    return EdgePixels(xx[keep] + off * dx, yy[keep] + off * dy, dx, dy)


def _bilinear(image: np.ndarray, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Bilinear samples at points that are 1 px or more inside the image."""
    x0, y0 = np.floor(x).astype(np.intp), np.floor(y).astype(np.intp)
    x0 = np.clip(x0, 0, image.shape[1] - 2)
    y0 = np.clip(y0, 0, image.shape[0] - 2)
    fx, fy = x - x0, y - y0
    top = image[y0, x0] * (1.0 - fx) + image[y0, x0 + 1] * fx
    low = image[y0 + 1, x0] * (1.0 - fx) + image[y0 + 1, x0 + 1] * fx
    return top * (1.0 - fy) + low * fy


def circle_candidates(
    edges: EdgePixels,
    shape: tuple[int, ...],
    r_min: float,
    r_max: float,
    fit: Callable[[EdgePixels, float, float, float], Candidate | None] | None = None,
) -> list[Candidate]:
    """Part 2: the circles, the one with the most votes for its circumference first. ``fit``: a
    different circle fit in place of ``_fit_near`` (the dim ball images, ``dimball``)."""
    fit = _fit_near if fit is None else fit
    if edges.x.size < POINTS_MIN:
        return []
    h, w = shape[0], shape[1]
    nx, ny = int(w / VOTE_CELL_PX) + 2, int(h / VOTE_CELL_PX) + 2
    radii = np.arange(r_min, r_max + VOTE_RADIUS_STEP_PX, VOTE_RADIUS_STEP_PX)
    votes = np.zeros((len(radii) + 2, ny, nx), dtype=np.float32)
    for k, r in enumerate(radii):
        cx, cy = edges.x + edges.dx * r, edges.y + edges.dy * r
        ok = (cx >= 0.0) & (cy >= 0.0) & (cx <= w - 1) & (cy <= h - 1)
        cell = np.rint(cy[ok] / VOTE_CELL_PX).astype(np.intp) * nx
        cell += np.rint(cx[ok] / VOTE_CELL_PX).astype(np.intp)
        plane = np.bincount(cell, minlength=nx * ny).reshape(ny, nx).astype(np.float32)
        votes[k + 1] = cv2.GaussianBlur(plane, (0, 0), 1.0) / r
    votes = votes[:-2] + votes[1:-1] + votes[2:]
    reach = max(1, round(SEPARATION_FRACTION * r_min / VOTE_CELL_PX))
    out: list[Candidate] = []
    # The best cell of each radius: after a place is removed, only the radii whose best cell was
    # in it are searched again (the result is that of a search of all the cells, issue #323).
    flat = votes.reshape(len(votes), -1)
    best = flat.argmax(axis=1)
    top = flat[np.arange(len(votes)), best]
    for _ in range(CANDIDATES_MAX):
        k = int(np.argmax(top))
        if top[k] <= 0.0:
            break
        j, i = divmod(int(best[k]), nx)
        x, y, r = float(i) * VOTE_CELL_PX, float(j) * VOTE_CELL_PX, float(radii[k])
        votes[:, max(0, j - reach) : j + reach + 1, max(0, i - reach) : i + reach + 1] = 0.0
        bj, bi = np.divmod(best, nx)
        for m in np.flatnonzero((np.abs(bj - j) <= reach) & (np.abs(bi - i) <= reach)):
            best[m] = flat[m].argmax()
            top[m] = flat[m, best[m]]
        got = fit(edges, x, y, r)
        if got is not None and r_min <= got.r <= r_max:
            out.append(got)
    return out


def _near_circle(edges: EdgePixels, x: float, y: float, r: float, tolerance: float) -> np.ndarray:
    """The edge pixels near the circle whose gradient points to its centre (bool)."""
    vx, vy = x - edges.x, y - edges.y
    d = np.hypot(vx, vy)
    along = vx * edges.dx + vy * edges.dy
    return (np.abs(d - r) < tolerance) & (along > DIRECTION_COS_MIN * d)


def _fit_near(edges: EdgePixels, x: float, y: float, r: float) -> Candidate | None:
    for tolerance in FIT_TOLERANCES_PX:
        near = _near_circle(edges, x, y, r, tolerance)
        n = int(np.count_nonzero(near))
        if n < POINTS_MIN:
            return None
        try:
            x, y, r = circle_only(np.stack([edges.x[near], edges.y[near]], axis=1), np.ones(n))
        except ValueError:
            return None
        if not (math.isfinite(x + y + r) and r > 0.0):
            return None
    near = _near_circle(edges, x, y, r, FIT_TOLERANCES_PX[-1])
    turn = np.arctan2(edges.y[near] - y, edges.x[near] - x) / (2.0 * math.pi) + 0.5
    bins = np.floor(turn * ARC_BINS).astype(int) % ARC_BINS
    return Candidate(x, y, r, np.unique(bins).size / ARC_BINS)


def sphere_pixels(
    image: np.ndarray, x: float, y: float, r: float, background: float
) -> SpherePixels | None:
    """Part 3: the pixels inside the circle that agree with the light of one sphere on the level
    ``background``; ``None`` if the circle has too few pixels."""
    h, w = image.shape
    q = r - INNER_BAND_PX
    x0, x1 = max(0, math.floor(x - q)), min(w, math.ceil(x + q) + 1)
    y0, y1 = max(0, math.floor(y - q)), min(h, math.ceil(y + q) + 1)
    if q <= INNER_BAND_PX or x1 - x0 < 5 or y1 - y0 < 5:
        return None
    window = image[y0:y1, x0:x1]
    u = np.broadcast_to((np.arange(x0, x1) - x)[None, :] / r, window.shape)
    v = np.broadcast_to((np.arange(y0, y1) - y)[:, None] / r, window.shape)
    rr = u * u + v * v
    inside = rr < (q / r) ** 2
    grey = window[inside].astype(np.float64)
    if grey.size < 100:
        return None
    mask = np.zeros(window.shape, dtype=bool)
    free = grey < SATURATED_LEVEL
    if np.count_nonzero(free) < FREE_MIN_SHARE * grey.size:
        mask[inside] = ~free
        share = float(np.count_nonzero(~free)) / grey.size
        return SpherePixels(x0, y0, mask, share, float(grey.mean()))
    normal = np.stack([u[inside], v[inside], np.sqrt(1.0 - rr[inside])], axis=1)
    noise = shading.pixel_noise_dn(window.astype(np.float64), inside & (window < 255))
    limit = RESIDUAL_MIN_DN
    if math.isfinite(noise):
        limit = max(limit, RESIDUAL_NOISES * noise)
    rng = np.random.default_rng(SAMPLE_SEED)
    sub = np.arange(0, grey.size, max(1, grey.size // SAMPLE_PIXELS))
    sub_free = np.flatnonzero(free)
    tri = sub_free[rng.integers(0, sub_free.size, size=(SAMPLE_TRIALS, 3))]
    a, b = normal[tri], grey[tri] - background
    ok = np.abs(np.linalg.det(a)) > 1e-3
    if not ok.any():
        return None
    lights = np.linalg.solve(a[ok], b[ok][..., None])[..., 0]
    model = np.minimum(background + lights @ normal[sub].T, 255.0)
    count = np.count_nonzero(np.abs(grey[sub][None, :] - model) < limit, axis=1)
    light = np.append(lights[int(np.argmax(count))], background)
    # The light again from all its pixels, with a free level: the strobe is not far away, thus
    # the light is not exactly linear in the normal.
    rows = np.column_stack([normal, np.ones(grey.size)])
    used: np.ndarray | None = None
    for _ in range(4):
        use = (np.abs(grey - np.minimum(rows @ light, 255.0)) < limit) & free
        # The same pixels give the same light: the end of the steps (issue #323).
        if np.count_nonzero(use) < POINTS_MIN or (used is not None and np.array_equal(use, used)):
            break
        light = np.linalg.lstsq(rows[use], grey[use], rcond=None)[0]
        used = use
    model = np.clip(rows @ light, 0.0, 255.0)
    good = np.abs(grey - model) < limit
    mask[inside] = good
    share = float(np.count_nonzero(good)) / grey.size
    return SpherePixels(x0, y0, mask, share, float(model.mean()))


class _Use:
    """Part 4: the pixels of the refinement (``shading.UseWindow``)."""

    def __init__(
        self, labels: np.ndarray, sphere: SpherePixels, x: float, y: float, r: float
    ) -> None:
        self._labels = labels
        self._sphere = sphere
        self._circle = (x, y, r)
        h, w = labels.shape
        reach = r + SECTOR_OUTER_PX + 1.0
        x0, x1 = max(0, math.floor(x - reach)), min(w, math.ceil(x + reach) + 1)
        y0, y1 = max(0, math.floor(y - reach)), min(h, math.ceil(y + reach) + 1)
        d, bins = self._polar(x0, x1, y0, y1)
        own = self._own(x0, x1, y0, y1)
        clean = labels[y0:y1, x0:x1] == 0

        def part(ring: np.ndarray, good: np.ndarray) -> np.ndarray:
            n = np.bincount(bins[ring], minlength=ARC_BINS)
            k = np.bincount(bins[ring & good], minlength=ARC_BINS)
            return k / np.maximum(n, 1)

        inner = (d < r - INNER_BAND_PX) & (d > r - SECTOR_RING_PX)
        outer = (d > r + SECTOR_GAP_PX) & (d < r + SECTOR_OUTER_PX)
        self._sector = (part(inner, own) >= SECTOR_INSIDE_MIN) & (
            part(outer, clean) >= SECTOR_OUTSIDE_MIN
        )
        #: The part of the sectors that are used.
        self.sectors = float(np.count_nonzero(self._sector)) / ARC_BINS

    def _polar(self, x0: int, x1: int, y0: int, y1: int) -> tuple[np.ndarray, np.ndarray]:
        """The distance of the pixels of a window to the centre, and their angle bins."""
        dx = np.arange(x0, x1)[None, :] - self._circle[0]
        dy = np.arange(y0, y1)[:, None] - self._circle[1]
        turn = np.arctan2(dy, dx) / (2.0 * math.pi) + 0.5
        return np.sqrt(dx * dx + dy * dy), np.floor(turn * ARC_BINS).astype(np.intp) % ARC_BINS

    def _own(self, x0: int, x1: int, y0: int, y1: int) -> np.ndarray:
        """The pixels of the lit sphere in a window."""
        s = self._sphere
        out = np.zeros((y1 - y0, x1 - x0), dtype=bool)
        cx0, cx1 = max(x0, s.x0), min(x1, s.x0 + s.mask.shape[1])
        cy0, cy1 = max(y0, s.y0), min(y1, s.y0 + s.mask.shape[0])
        if cx0 < cx1 and cy0 < cy1:
            out[cy0 - y0 : cy1 - y0, cx0 - x0 : cx1 - x0] = s.mask[
                cy0 - s.y0 : cy1 - s.y0, cx0 - s.x0 : cx1 - s.x0
            ]
        return out

    def __call__(self, x0: int, x1: int, y0: int, y1: int) -> np.ndarray:
        d, bins = self._polar(x0, x1, y0, y1)
        rim = d >= self._circle[2] - INNER_BAND_PX
        return self._own(x0, x1, y0, y1) | (rim & self._sector[bins])


def refine(
    image: np.ndarray,
    labels: np.ndarray,
    start: Candidate,
    background: float,
    camera_model: CameraModel | None,
) -> ClubLightBall | None:
    """Parts 3 and 4 for one circle; ``None`` if a run gives no result, or if too few pixels or
    sectors are of the ball image (``SHARE_MIN``, ``SECTORS_MIN``)."""
    x, y, r = start.x, start.y, start.r
    runs: list[shading.ShadedCircle] = []
    for k in range(2):
        sphere = sphere_pixels(image, x, y, r, background)
        if sphere is None or sphere.share < SHARE_MIN:
            return None
        use = _Use(labels, sphere, x, y, r)
        # The first circle is 1 px to 2 px too small (the light from one side): some sectors
        # fail there and pass in the second run.
        if use.sectors < (SECTORS_MIN if k > 0 else SECTORS_MIN_FIRST):
            return None
        got = shading.refine_circle(
            image, x, y, r, use=use, background=background, camera_model=camera_model
        )
        if got is None or not math.isfinite(got.centre_sigma_px + got.r_sigma_px):
            return None
        limit = SHIFT_FRACTION_MAX * start.r
        if math.hypot(got.x - start.x, got.y - start.y) > limit or abs(got.r - start.r) > limit:
            return None
        runs.append(got)
        x, y, r = got.x, got.y, got.r
    return ClubLightBall(start, runs[0], runs[1], sphere.share, use.sectors, sphere.brightness)


def balls_in_club_light(
    image: np.ndarray,
    area: np.ndarray,
    labels: np.ndarray,
    background: float,
    r_min: float,
    r_max: float,
    camera_model: CameraModel | None,
    accept: Callable[[ClubLightBall], bool],
    known: Sequence[tuple[float, float, float]] = (),
) -> list[ClubLightBall]:
    """The ball images in ``area`` (the pixels of the lost regions). ``labels``: the label image
    of the region stage (0 is the background). ``known``: circles that the detector has. A circle
    whose centre is less than ``KNOWN_FRACTION`` x the radius from the centre of one of them, or
    of a ball image that this function found before it, is not examined. ``accept``: the gates of
    the caller."""
    taken = list(known)
    out = []

    def is_known(x: float, y: float) -> bool:
        return any(math.hypot(x - tx, y - ty) < KNOWN_FRACTION * tr for tx, ty, tr in taken)

    for c in circle_candidates(edge_pixels(image, area), image.shape, r_min, r_max):
        if c.arc < ARC_MIN or is_known(c.x, c.y):
            continue
        ball = refine(image, labels, c, background, camera_model)
        if ball is None or is_known(ball.circle.x, ball.circle.y) or not accept(ball):
            continue
        out.append(ball)
        taken.append((ball.circle.x, ball.circle.y, ball.circle.r))
    return out
