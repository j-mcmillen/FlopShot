"""Find ball images (centre and radius) in a small region of one camera image.

The ball finder of the checks (``flopshot.core.ballfind``) counts the bright round objects of
a whole shot frame and gives centres only. The tee watcher needs the radius too (to change
pixels into millimetres), works on a small region around the tee zone, and must find a ball
that touches the tee. Thus it uses the same first steps as ``ballfind`` (median background,
small box filter, threshold above the background, connected components) and then a different
shape test:

1. For each bright region (largest first): the distance transform gives the largest disc
   inside the region. Its centre is the ball centre candidate.
2. The bright pixels in that disc give the centre (centroid, sub-pixel) and the radius
   (sqrt(area / pi)).
3. Ring test: a ring just outside the disc must be mostly dark. A disc passes; a disc with a
   thin tee under it passes (the tee covers a small arc of the ring); a square or a long bar
   fails (its corners or its sides cover a large part of the ring).
4. The disc is removed from the region (peeled), and the remainder is searched again. Thus two
   balls that touch give two spots, and the thin tee is left over and ignored.
5. The radius of each spot is measured again on the image without smoothing, at half the
   level between the background and the ball (the edge of a blurred disc). The threshold of
   step 1 is low, so its region is a little larger than the ball.

All thresholds are FIRST VALUES: tune them with images from the real cameras (850 nm filter,
watch flash of 12 us). No I/O, no threads. numpy and OpenCV only.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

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
# The ring test: samples on two circles outside the disc, at radius R + max(a, b * R).
TEE_RING_INNER = (2.0, 0.10)
TEE_RING_OUTER = (3.0, 0.20)
TEE_RING_SAMPLES = 64
# The fraction of the ring samples that must be dark. A disc gives 1.0, a disc on a tee
# approximately 0.95, two balls that touch approximately 0.9, a square 0.7 or less.
TEE_RING_MIN_DARK = 0.8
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


@dataclass(frozen=True, slots=True)
class FindResult:
    spots: tuple[Spot, ...]
    background: float  # median grey level of the searched image
    threshold: int  # grey level of a "bright" pixel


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
        if _ring_dark_fraction(comp, cx, cy, r) < TEE_RING_MIN_DARK:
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
    background = float(np.median(image[::TEE_BACKGROUND_STEP, ::TEE_BACKGROUND_STEP]))
    threshold = int(max(TEE_MIN_LEVEL, background + TEE_ABOVE_BACKGROUND))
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
        found = _peel(comp, r_min, r_max)
        for s in found or ():
            spot = Spot(s.x + x - 1, s.y + y - 1, s.r)
            r = _half_level_radius(image, background, spot)
            spots.append(Spot(spot.x, spot.y, r if r_min <= r <= r_max else spot.r))
    return FindResult(tuple(spots), background, threshold)
