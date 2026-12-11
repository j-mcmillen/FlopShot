"""Find ball images (centre and radius) in a small region of one camera image.

The ball finder of the checks (``flopshot.core.ballfind``) counts the bright round objects of
a whole shot frame and gives centres only. The tee watcher needs the radius too (to change
pixels into millimetres), works on a small region around the tee zone, and must find a ball
that touches the tee. Thus it uses the same first steps as ``ballfind`` (median background,
small box filter, threshold above the background, connected components) and then a different
shape test. The background and the threshold use the functions of the first detector of the
analysis (``flopshot.analysis.detect.regions``), with the values of the tee watcher below:

1. For each bright region (largest first): the distance transform gives the largest disc
   inside the region. Its centre is the ball centre candidate.
2. The bright pixels in that disc give the centre (centroid, sub-pixel) and the radius
   (sqrt(area / pi)).
3. Ring test: a ring just outside the disc must be mostly dark. A disc passes; a disc with a
   thin tee under it passes (the tee covers a small arc of the ring); a square or a long bar
   fails (its corners or its sides cover a large part of the ring). The gap between the disc
   and the ring is relative to the radius (a fixed gap in pixels lets small squares pass),
   and a small disc needs a larger dark part of the ring.
4. The disc is removed from the region (peeled), and the remainder is searched again. Thus two
   balls that touch give two spots, and the thin tee is left over and ignored.
5. The radius of each spot is measured again on the image without smoothing, at half the
   level between the background and the ball (the edge of a blurred disc). The threshold of
   step 1 is low, so its region is a little larger than the ball.
6. The bright area of the region that is not part of a ball (``Spot.extra``): the region
   less its thin vertical parts (a horizontal opening as wide as ``TEE_STEM_FRACTION`` of
   the radius), less the discs of its balls, less the tee stem under each ball. The stem is
   followed down from the ball, row by row, while it is at most ``TEE_STEM_MAX_FRACTION``
   of the radius wide (a wide rubber tee, review finding N3). A stem that is longer than
   ``TEE_STEM_MAX_LENGTH`` times the radius below the ball, or that reaches the edge of the
   searched image, is not a tee (still fingers below the ball, final check finding F4): all
   of its pixels count, also its thin parts. A hand or fingers on the ball give a large
   value; the tee gives almost none.
7. A region that gives no ball (its largest disc is not round, or it is larger than a ball)
   is tried again at half the level between the background and its brightest part (its
   ``TEE_HIGH_PERCENTILE``). Thus dimmer parts that join a ball (bright specks of the mat,
   review finding N3) do not hide it. Each part at that level gets steps 1 to 6. Only when
   the dimmer parts are more than a band of ``TEE_RETRY_MIN_BAND_PX`` around the bright
   part: a uniform object (a square) loses only its blurred edge, and its corners must not
   become round.

All thresholds are FIRST VALUES: tune them with images from the real cameras (850 nm filter,
watch flash of 12 us). No I/O, no threads. numpy and OpenCV only.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

from flopshot.analysis.detect.regions import background_level, bright_threshold

# --- Tuning constants (FIRST VALUES) -----------------------------------------------------------

# Step of the sub-sampling for the background estimate (median of every Nth pixel and row).
TEE_BACKGROUND_STEP = 4
# Smoothing box size (pixels) before the threshold. Smaller than in ballfind (5) so that the
# radius of the ball image is less biased by the blur.
TEE_BLUR_PX = 3
# A pixel is "bright" when it is this many grey levels above the background median.
TEE_ABOVE_BACKGROUND = 30
# A pixel is never "bright" below this grey level, also with a very dark background.
TEE_MIN_LEVEL = 20
# Only the largest bright regions get the shape test (limits the time for an image of noise).
TEE_MAX_REGIONS = 8
# Discs peeled from one bright region at most (two balls that touch, and some spare).
TEE_MAX_PEEL = 4
# The ring test: samples on two circles outside the disc, at radius R + max(a, b * R). The
# gap is relative to R (review finding M2): with a fixed gap of 2 px and 3 px, the ring of a
# small disc is outside the corners of a square of the same size, and the square passes.
TEE_RING_INNER = (1.5, 0.12)
TEE_RING_OUTER = (2.5, 0.24)
TEE_RING_SAMPLES = 64
# The fraction of the ring samples that must be dark. A disc gives 1.0, a disc on a tee
# approximately 0.95, two balls that touch approximately 0.9, a square 0.75 or less.
TEE_RING_MIN_DARK = 0.8
# A disc with a radius less than this (px) needs the stricter dark fraction: its ring is only
# a few pixels from the disc, thus the corners of a small square reach less of the ring.
TEE_RING_SMALL_R_PX = 12.0
TEE_RING_MIN_DARK_SMALL = 0.88
# The thin vertical part of a region (the tee under the ball) is removed with a horizontal
# opening of this width: a fraction of the ball radius plus the growth of the region by the
# blur (a tee is approximately 0.25 R to 0.4 R wide; a finger 0.6 R or more, and more when it
# is not vertical).
TEE_STEM_FRACTION = 0.45
TEE_STEM_ADD_PX = 3
# The widest tee stem (a rubber tee of a mat is approximately 0.7 R to 0.9 R wide), plus
# ``TEE_STEM_ADD_PX``. The stem starts within ``TEE_STEM_CENTRE_FRACTION`` of the radius of
# the ball centre (horizontally).
TEE_STEM_MAX_FRACTION = 1.0
TEE_STEM_CENTRE_FRACTION = 0.35
# A stem longer than this (times the ball radius, below the bottom of the ball), or a stem
# that reaches the edge of the searched image, is not a tee (final check finding F4: one or
# two still fingers below the ball, 0.6 R to 1.0 R wide, were a tee). A tee on a mat shows
# approximately 1 R to 2 R below the ball.
TEE_STEM_MAX_LENGTH = 2.5
# Step 7: the brightest part of a region is this percentile of its smoothed pixels.
TEE_HIGH_PERCENTILE = 95.0
TEE_RETRY_MIN_BAND_PX = 2.0
# Pixels of the region within the ball radius plus max(a, b * R) count as the ball (the
# threshold region is a little larger than the ball because of the blur).
TEE_BALL_EDGE = (2.0, 0.15)
# A peeled disc is this much larger than the ball image, so that its bright edge pixels do not
# stay as a crescent. Small, so that a second ball that touches keeps most of its image.
TEE_PEEL_ADD_PX = 1.5

# Half-level radius: the ball level is the median of the pixels within this fraction of the
# radius; the pixels at the half level are counted within the radius plus this margin (px).
TEE_CORE_FRACTION = 0.5
TEE_EDGE_MARGIN_PX = 3.0

_ANGLES = np.linspace(0.0, 2.0 * math.pi, TEE_RING_SAMPLES, endpoint=False)
_COS = np.cos(_ANGLES)
_SIN = np.sin(_ANGLES)


@dataclass(frozen=True, slots=True)
class Spot:
    """One ball image: centre and radius in the coordinates of the searched image (pixels)."""

    x: float
    y: float
    r: float
    #: Bright pixels of the region of this ball that are not part of a ball and not a thin
    #: vertical part (step 6 of the module docstring).
    extra: float = 0.0


@dataclass(frozen=True, slots=True)
class FindResult:
    spots: tuple[Spot, ...]
    background: float  # median grey level of the searched image
    threshold: int  # grey level of a "bright" pixel


def ring_min_dark(r: float) -> float:
    """The dark fraction of the ring that a disc of radius ``r`` needs."""
    return TEE_RING_MIN_DARK_SMALL if r < TEE_RING_SMALL_R_PX else TEE_RING_MIN_DARK


def _runs(row: np.ndarray) -> list[tuple[int, int]]:
    """The runs of non-zero pixels of a row: (first, last) column."""
    padded = np.concatenate(([0], (row != 0).astype(np.int8), [0]))
    edges = np.flatnonzero(np.diff(padded))
    return [(int(a), int(b) - 1) for a, b in zip(edges[::2], edges[1::2], strict=True)]


def _trace_stem(body: np.ndarray, spot: Spot) -> tuple[np.ndarray, int]:
    """The stem under ``spot`` in ``body`` (0/1: the region less the discs of its balls):
    the pixels of the run nearest the ball centre in each row, followed down from the ball
    while they are not wider than a tee (step 6 of the module docstring). Returns the stem
    pixels (bool) and the last row of the stem (-1: no stem)."""
    h, _ = body.shape
    stem = np.zeros(body.shape, dtype=bool)
    widest = TEE_STEM_MAX_FRACTION * spot.r + TEE_STEM_ADD_PX
    half = TEE_STEM_CENTRE_FRACTION * spot.r
    lo, hi = spot.x - half, spot.x + half  # the columns that the stem must touch
    below = spot.y + spot.r + max(TEE_BALL_EDGE[0], TEE_BALL_EDGE[1] * spot.r)
    last = -1
    for y in range(max(0, math.floor(spot.y)), h):
        runs = [(a, b) for a, b in _runs(body[y]) if a <= hi + 1 and b >= lo - 1]
        if not runs:
            if last >= 0 or y > below:
                break
            continue
        a, b = min(runs, key=lambda run: abs((run[0] + run[1]) / 2.0 - spot.x))
        if b - a + 1 > widest:
            break  # wider than a tee: not a stem (a hand, a club)
        stem[y, a : b + 1] = True
        last = y
        lo, hi = float(a), float(b)
    return stem, last


def _is_tee(stem: np.ndarray, last: int, spot: Spot, edges: tuple[bool, bool, bool, bool]) -> bool:
    """True if the traced stem can be a tee: not longer than ``TEE_STEM_MAX_LENGTH`` times
    the radius below the ball, and not at an edge of the searched image (``edges``: the left,
    top, right and bottom edges of the region box are edges of the image)."""
    if last < 0:
        return True
    if last - (spot.y + spot.r) > TEE_STEM_MAX_LENGTH * spot.r:
        return False
    h, w = stem.shape
    # The region box has one dark pixel around the region: its first and last rows and
    # columns with pixels are 1 and h - 2, w - 2.
    left, top, right, bottom = edges
    return not (
        (left and stem[:, 1].any())
        or (top and stem[1].any())
        or (right and stem[:, w - 2].any())
        or (bottom and stem[h - 2].any())
    )


def extra_area(
    comp: np.ndarray,
    spots: list[Spot],
    edges: tuple[bool, bool, bool, bool] = (False, False, False, False),
) -> int:
    """Pixels of ``comp`` (0/1, one region with a dark border) outside the discs of ``spots``
    after its thin vertical parts and the tee stems are removed (step 6 of the module
    docstring). ``edges``: see ``_is_tee``."""
    r = max(s.r for s in spots)
    width = round(TEE_STEM_FRACTION * r) + TEE_STEM_ADD_PX
    rest = cv2.morphologyEx(comp, cv2.MORPH_OPEN, np.ones((1, width), np.uint8))
    body = comp.copy()
    for s in spots:
        edge = s.r + max(TEE_BALL_EDGE[0], TEE_BALL_EDGE[1] * s.r)
        centre, radius = (round(s.x), round(s.y)), max(1, math.ceil(edge))
        cv2.circle(rest, centre, radius, 0, thickness=-1)
        cv2.circle(body, centre, radius, 0, thickness=-1)
    for s in spots:
        stem, last = _trace_stem(body, s)
        # A tee is removed; a stem that is not a tee counts with all of its pixels.
        rest[stem] = 0 if _is_tee(stem, last, s, edges) else 1
    return int(np.count_nonzero(rest))


def _ring_dark_fraction(comp: np.ndarray, cx: float, cy: float, r: float) -> float:
    """Fraction of the ring samples around (cx, cy) that are not in the region ``comp``.

    Samples outside ``comp`` (the bounding box of the region) are dark by definition.
    """
    h, w = comp.shape
    dark = 0
    total = 0
    for add, scale in (TEE_RING_INNER, TEE_RING_OUTER):
        rr = r + max(add, scale * r)
        xs = np.rint(cx + rr * _COS).astype(np.int64)
        ys = np.rint(cy + rr * _SIN).astype(np.int64)
        inside = (xs >= 0) & (xs < w) & (ys >= 0) & (ys < h)
        lit = np.zeros(xs.shape, dtype=bool)
        lit[inside] = comp[ys[inside], xs[inside]] != 0
        dark += int(np.count_nonzero(~lit))
        total += xs.size
    return dark / total


def _peel(comp: np.ndarray, r_min: float, r_max: float) -> list[Spot] | None:
    """The disc spots of one region (``comp``: 0/1 uint8, the bounding box with a 1 px border).

    Returns None if the region is not ball-like (too large, or its largest disc fails the ring
    test). Coordinates are those of ``comp``.
    """
    spots: list[Spot] = []
    h, w = comp.shape
    for _ in range(TEE_MAX_PEEL):
        dist = cv2.distanceTransform(comp, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
        _, dmax, _, (px, py) = cv2.minMaxLoc(dist)
        if dmax < r_min - 0.5:
            break
        if dmax > r_max + 1.0:
            return None  # a bright area larger than a ball
        # Refine: the bright pixels in the disc of radius dmax + 1 around the maximum.
        reach = dmax + 1.0
        x0, x1 = max(0, int(px - reach - 1)), min(w, int(px + reach + 2))
        y0, y1 = max(0, int(py - reach - 1)), min(h, int(py + reach + 2))
        yy, xx = np.mgrid[y0:y1, x0:x1]
        inside = (xx - px) ** 2 + (yy - py) ** 2 <= reach * reach
        lit = inside & (comp[y0:y1, x0:x1] != 0)
        n = int(np.count_nonzero(lit))
        if n == 0:
            break
        cx = float(xx[lit].mean())
        cy = float(yy[lit].mean())
        r = math.sqrt(n / math.pi)
        # The ring of the first disc is measured from the radius of the largest disc in the
        # region (not from ``r``, which the corners of a square make larger). The distance
        # transform gives the distance to the centre of the nearest dark pixel: half a pixel
        # more than the edge. After a peel, the rest of a second ball is cut where it touched
        # the first ball; its largest disc is too small, thus ``r`` is used.
        base = min(r, dmax - 0.5) if not spots else r
        if _ring_dark_fraction(comp, cx, cy, base) < ring_min_dark(base):
            if not spots:
                return None  # the largest disc is not round: not a ball-like region
            break
        if r_min <= r <= r_max:
            spots.append(Spot(cx, cy, r))
        peel_r = r + TEE_PEEL_ADD_PX
        cv2.circle(comp, (round(cx), round(cy)), max(1, round(peel_r)), 0, thickness=-1)
    return spots


def _half_level_radius(image: np.ndarray, background: float, spot: Spot) -> float:
    """The radius of the ball image at half the level between background and ball."""
    h, w = image.shape
    reach = spot.r + TEE_EDGE_MARGIN_PX
    x0, x1 = max(0, int(spot.x - reach)), min(w, int(spot.x + reach) + 2)
    y0, y1 = max(0, int(spot.y - reach)), min(h, int(spot.y + reach) + 2)
    yy, xx = np.ogrid[y0:y1, x0:x1]
    d2 = (xx - spot.x) ** 2 + (yy - spot.y) ** 2
    window = image[y0:y1, x0:x1]
    core = window[d2 <= (TEE_CORE_FRACTION * spot.r) ** 2]
    if core.size == 0:
        return spot.r
    level = (background + float(np.median(core))) / 2.0
    if level - background < TEE_ABOVE_BACKGROUND / 2.0:
        return spot.r
    n = int(np.count_nonzero((d2 <= reach * reach) & (window >= level)))
    return math.sqrt(n / math.pi) if n > 0 else spot.r


def find_spots(image: np.ndarray, r_min: float, r_max: float) -> FindResult:
    """Find the ball images in a 2-D uint8 image (normally a small region around the zone).

    ``r_min`` and ``r_max``: the radius range of a ball image (pixels). Raises ValueError if
    ``image`` is not a non-empty 2-D uint8 array.
    """
    if image.dtype != np.uint8 or image.ndim != 2 or image.size == 0:
        raise ValueError("find_spots needs a non-empty 2-D uint8 image")
    background = background_level(image, TEE_BACKGROUND_STEP)
    threshold = bright_threshold(background, TEE_ABOVE_BACKGROUND, TEE_MIN_LEVEL)
    if threshold >= 255:
        return FindResult((), background, 255)
    smooth = cv2.blur(image, (TEE_BLUR_PX, TEE_BLUR_PX))
    # THRESH_BINARY sets pixels > thresh; use threshold - 1 so that ">= threshold" is bright.
    _, mask = cv2.threshold(smooth, threshold - 1, 1, cv2.THRESH_BINARY)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if n <= 1:
        return FindResult((), background, threshold)
    area = stats[1:, cv2.CC_STAT_AREA].astype(np.int64)
    bw = stats[1:, cv2.CC_STAT_WIDTH]
    bh = stats[1:, cv2.CC_STAT_HEIGHT]
    side = 2.0 * r_min - 1.0
    keep = (area >= 0.8 * math.pi * r_min * r_min) & (bw >= side) & (bh >= side)
    idx = np.flatnonzero(keep)
    idx = idx[np.argsort(-area[idx], kind="stable")][:TEE_MAX_REGIONS]
    spots: list[Spot] = []
    for i in idx:
        label = int(i) + 1
        x = int(stats[label, cv2.CC_STAT_LEFT])
        y = int(stats[label, cv2.CC_STAT_TOP])
        w = int(stats[label, cv2.CC_STAT_WIDTH])
        h = int(stats[label, cv2.CC_STAT_HEIGHT])
        # One dark pixel around the region, so that the distance transform sees its edge.
        comp = np.zeros((h + 2, w + 2), np.uint8)
        comp[1:-1, 1:-1] = labels[y : y + h, x : x + w] == label
        edges = _edges(x, y, w, h, image.shape)
        found = _region_spots(comp, r_min, r_max, edges)  # does not change comp
        if not found:
            # Step 7: the brighter part of the region.
            region = smooth[y : y + h, x : x + w][comp[1:-1, 1:-1] != 0]
            if region.size == 0:
                continue  # never for a component (it has pixels); no percentile of nothing
            high = float(np.percentile(region, TEE_HIGH_PERCENTILE))
            level = (background + high) / 2.0
            if level > threshold:
                bright = np.zeros_like(comp)
                bright[1:-1, 1:-1] = smooth[y : y + h, x : x + w] >= level
                bright &= comp
                kept = int(np.count_nonzero(bright))
                band = TEE_RETRY_MIN_BAND_PX * 2.0 * math.sqrt(math.pi * kept)  # x perimeter
                if region.size - kept > band:
                    found = _parts_spots(bright, r_min, r_max, (x, y), image.shape)
        for s in found:
            spot = Spot(s.x + x - 1, s.y + y - 1, s.r)
            r = _half_level_radius(image, background, spot)
            spots.append(Spot(spot.x, spot.y, r if r_min <= r <= r_max else spot.r, s.extra))
    return FindResult(tuple(spots), background, threshold)


def _edges(x: int, y: int, w: int, h: int, shape: tuple[int, ...]) -> tuple[bool, bool, bool, bool]:
    """Which sides of the box (x, y, w, h) are edges of an image of ``shape``: left, top,
    right, bottom."""
    return x <= 0, y <= 0, x + w >= shape[1], y + h >= shape[0]


def _region_spots(
    comp: np.ndarray,
    r_min: float,
    r_max: float,
    edges: tuple[bool, bool, bool, bool] = (False, False, False, False),
) -> list[Spot]:
    """The ball spots of one region (``comp`` with a dark border; steps 1 to 6), with their
    ``extra`` area. Coordinates are those of ``comp``. ``comp`` does not change: the caller
    uses it again for step 7 (final check finding F1: a region that was peeled to nothing
    gave an empty step 7 region and an exception for each frame)."""
    found = _peel(comp.copy(), r_min, r_max)  # _peel removes the discs from its array
    if not found:
        return []
    extra = float(extra_area(comp, found, edges))
    return [Spot(s.x, s.y, s.r, extra) for s in found]


def _parts_spots(
    mask: np.ndarray,
    r_min: float,
    r_max: float,
    origin: tuple[int, int],
    shape: tuple[int, ...],
) -> list[Spot]:
    """The ball spots of each part of ``mask`` (step 7). Coordinates are those of ``mask``.
    ``origin``: the image position (x, y) of the pixel (1, 1) of ``mask`` (the first pixel
    inside its dark border); ``shape``: the shape of the image."""
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    spots: list[Spot] = []
    for label in range(1, n):
        x = int(stats[label, cv2.CC_STAT_LEFT])
        y = int(stats[label, cv2.CC_STAT_TOP])
        w = int(stats[label, cv2.CC_STAT_WIDTH])
        h = int(stats[label, cv2.CC_STAT_HEIGHT])
        if stats[label, cv2.CC_STAT_AREA] < 0.8 * math.pi * r_min * r_min:
            continue
        comp = np.zeros((h + 2, w + 2), np.uint8)
        comp[1:-1, 1:-1] = labels[y : y + h, x : x + w] == label
        edges = _edges(origin[0] + x - 1, origin[1] + y - 1, w, h, shape)
        for s in _region_spots(comp, r_min, r_max, edges):
            spots.append(Spot(s.x + x - 1, s.y + y - 1, s.r, s.extra))
    return spots
