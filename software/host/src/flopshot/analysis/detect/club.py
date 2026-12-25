"""The club head detector of the first detector (vision-design.md section 7.3.2, task V6-T1).

``find_clubs`` gives one ``ClubObservation`` for each image of the club head in one frame. The
club point is the centroid of the head pixels without the shaft and without the hosel (section
7.2), and the box is the box of these pixels (``i_min - 0.5`` to ``i_max + 0.5``).

Steps (all values are first values, section 7.3.2):

1. Background. The mat below the club is lit by all the flashes: its grey level rises to the
   lower edge of the frame, above the threshold of the region stage, and a dark part of a club
   head in front of the dark upper part of the frame is below that threshold. The background
   of each column is the lower convex hull of its grey levels (on the image reduced
   ``CLUB_BACKGROUND_STEP`` times): the grey level of the mat rises to the lower edge with an
   increasing slope (a convex curve), and an object adds a bump above it.
2. Club pixels: ``CLUB_ABOVE`` grey levels or more above that background. A morphological
   close with a disc of ``CLUB_CLOSE_BALL_RADII x r`` (``r`` the middle of the radius range of
   the context) joins small gaps.
3. The pixels within ``r + CLUB_REST_MARGIN_PX`` of each ball observation of the frame are
   removed: the ball at rest and the moving balls are not club.
4. The shaft and the hosel are removed by a morphological opening with a disc of diameter
   ``CLUB_OPEN_BALL_RADII x r``. The shaft (13 mm) and the hosel (13 mm to 15 mm) are thinner
   than this disc (17 mm); the head is not (24 mm deep and 48 mm high for an iron). Each
   connected part of the opened pixels with an area of ``CLUB_MIN_BALL_AREAS`` ball images or
   more is a head part.
5. Shafts: each connected part of the removed pixels (step 4) that is long and thin (length
   ``CLUB_SHAFT_MIN_RADII x r`` or more, length / width ``CLUB_SHAFT_ELONGATION`` or more, from
   the second moments). Its lower end is the mean of its pixels in its lowest
   ``CLUB_SHAFT_END_ROWS`` rows (a shaft goes up from the head to the hands).
6. Heads: a head part belongs to the shaft with the nearest lower end, if that end is within
   ``CLUB_SHAFT_GAP_RADII x r`` of a pixel of the part. The parts of one shaft are one head (a
   dark face can cut an iron head into parts). The observations:

   - A head with one shaft: confidence ``CLUB_CONFIDENCE_SINGLE`` (0.6).
   - A head without a shaft: confidence ``CLUB_CONFIDENCE_NO_SHAFT`` (0.25, below the 0.3 that
     the club step uses: a frame without a club must give no club speed). It is not given if
     its area is less than ``CLUB_NO_SHAFT_MIN_BALL_AREAS`` ball images, or if it is one round
     part of the size of a ball (a ball that the ball stage did not find).
   - A head part that touches the lower ends of two shafts or more (within
     ``CLUB_SHAFT_TOUCH_RADII x r``): two head images or more that touch or overlap (the driver
     heads of the long flash sequence). The detector does not separate them: one observation
     with confidence ``CLUB_CONFIDENCE_MERGED`` (0.1). The club step ignores it.
   - A head that touches the edge of the frame: a part of the head is outside the frame, thus
     its centroid is not the centroid of the head. Confidence ``CLUB_CONFIDENCE_EDGE`` (0.2).
     The club step ignores it. Without a shaft it is not given (the mat, also a mat with a step
     of its grey level that step 1 does not remove, or a piece of a head outside the frame).

Section 7.3.2 gives the measured errors and the limits of this first version.

The club images before and after the impact are all given. The club step (section 8.6) selects
the images before the impact.

No I/O, no state between calls (section 7.1). NumPy and OpenCV only.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import cv2
import numpy as np

from flopshot.analysis.detect.interface import DetectContext
from flopshot.analysis.detect.regions import Region, RegionSearch
from flopshot.analysis.types import BallObservation, ClubObservation

# --- First values (vision-design.md section 7.3.2) ---------------------------------------------

#: Step 1: the background is computed on the image reduced this many times.
CLUB_BACKGROUND_STEP = 4
#: Step 2: a club pixel is this many grey levels above the background of step 1.
CLUB_ABOVE = 15.0
#: Step 2: the diameter of the close, relative to the middle radius ``r``.
CLUB_CLOSE_BALL_RADII = 0.4
#: Step 3: the margin around each ball observation (px).
CLUB_REST_MARGIN_PX = 2.0
#: Step 4: the diameter of the opening that removes the shaft and the hosel, relative to ``r``;
#: the smallest area of a head candidate, in ball images (``pi x r^2``).
CLUB_OPEN_BALL_RADII = 0.8
CLUB_MIN_BALL_AREAS = 0.1
#: Step 5: a shaft is this long (relative to ``r``) and this elongated (length / width, from
#: the second moments); its lower end is the mean of its lowest rows; a head part belongs to a
#: shaft if a pixel of the part is within this distance of its lower end (relative to ``r``;
#: 3.5 r = 75 mm: the hosel of an iron is 68 mm to 72 mm long and can be too dark to be a club
#: pixel, thus the visible end of the shaft can be that far from the head).
CLUB_SHAFT_MIN_RADII = 2.0
CLUB_SHAFT_ELONGATION = 3.0
CLUB_SHAFT_END_ROWS = 4
CLUB_SHAFT_GAP_RADII = 3.5
#: ``long_shaft`` (detector 1.10.0, issue #327): the image of a shaft that opens step 13 is this
#: high (rows, relative to ``r``) and this elongated. Measured on synthetic frames (102 shots of 9
#: sets without a club and 208 shots with a club, 0.5 m to 0.7 m, two cameras): without a club, the
#: highest parts have 4.5 ``r`` (elongation 4.8), and the most elongated ones 6.5 (0.8 ``r`` high)
#: and 6.1 (3.4 ``r`` high): pieces of ball images that overlap, the tee, the edge of the mat. Thus
#: only the elongation separates the highest parts. With a club, 412 of 416 frames have a part of
#: 4.7 ``r`` or more with an elongation of 9.5 or more; the other 4 frames have no such part, and
#: step 13 does not run there. A stick, a leg or a bright stripe can also pass.
CLUB_LONG_SHAFT_RADII = 4.0
CLUB_LONG_SHAFT_ELONGATION = 8.0
#: Step 6: a part that touches the lower ends of two shafts or more (within this distance,
#: relative to ``r``) holds two head images or more.
CLUB_SHAFT_TOUCH_RADII = 0.35
#: Step 6: a head without a shaft has an area of this many ball images or more; else it is not
#: given (on frames without a club, small parts without a shaft are pieces of balls, of tees and
#: of round objects).
CLUB_NO_SHAFT_MIN_BALL_AREAS = 1.0
#: Step 6: a head without a shaft that is round (smaller / larger second moment this or more)
#: and not larger than this many ball images (of ``ball_r_max_px``) is a ball that the ball
#: stage did not find: it is not given. (With a shaft the rule is not used: the lit part of an
#: iron head can be round, and on the club sets the rule lost 4 to 8 of 30 pairs.)
CLUB_BALL_ROUND_RATIO = 0.8
CLUB_BALL_MAX_AREAS = 1.6
#: Step 6: the confidences. A head without a shaft is below 0.3, the smallest confidence that
#: the club step uses (``AnalysisSettings.club_confidence_min``): a frame without a club must
#: not give a club speed.
CLUB_CONFIDENCE_SINGLE = 0.6
CLUB_CONFIDENCE_NO_SHAFT = 0.25
CLUB_CONFIDENCE_EDGE = 0.2
CLUB_CONFIDENCE_MERGED = 0.1


def _disc(diameter_px: float) -> np.ndarray:
    d = max(3, int(round(diameter_px)) | 1)
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (d, d))


def _morph_cropped(mask: np.ndarray, op: int, kern: np.ndarray) -> np.ndarray:
    """Apply ``cv2.morphologyEx`` on the padded non-zero bounding box of ``mask``."""
    ys, xs = np.nonzero(mask)
    if not xs.size:
        return np.zeros(mask.shape, dtype=np.uint8)
    h, w = mask.shape
    d = kern.shape[0]
    x0, x1 = max(0, int(xs.min()) - d), min(w, int(xs.max()) + d + 1)
    y0, y1 = max(0, int(ys.min()) - d), min(h, int(ys.max()) + d + 1)
    if (x1 - x0) * (y1 - y0) * 2 >= h * w:
        return cv2.morphologyEx(mask, op, kern)
    out = np.zeros(mask.shape, dtype=np.uint8)
    out[y0:y1, x0:x1] = cv2.morphologyEx(mask[y0:y1, x0:x1], op, kern)
    return out


def open_mask(mask: np.ndarray, kern: np.ndarray) -> np.ndarray:
    """``cv2.morphologyEx(mask, cv2.MORPH_OPEN, kern)`` of a mask of 0 and 1 for a kernel of
    ``_disc``, faster for a mask with few large parts (issue #323).

    A pixel that stays in the erosion with the disc also stays in the erosion with a square
    inside the disc, and that erosion is fast. Thus the erosion with the disc is made only in the
    box of the pixels of the square, and the dilation only as far as the disc reaches from it."""
    out = np.zeros(mask.shape, dtype=np.uint8)
    half = kern.shape[0] // 2
    s = half
    while s > 0 and not kern[half - s : half + s + 1, half - s : half + s + 1].all():
        s -= 1
    square = cv2.erode(mask, np.ones((2 * s + 1, 2 * s + 1), np.uint8))
    bx, by, bw, bh = cv2.boundingRect(square)
    if bw == 0:
        return out
    h, w = mask.shape
    x0, x1 = max(0, bx - half), min(w, bx + bw + half)
    y0, y1 = max(0, by - half), min(h, by + bh + half)
    eroded = np.zeros((y1 - y0, x1 - x0), dtype=np.uint8)
    # The disc at a pixel of the box does not reach over the window, only over the image.
    inner = (slice(by - y0, by - y0 + bh), slice(bx - x0, bx - x0 + bw))
    eroded[inner] = cv2.erode(mask[y0:y1, x0:x1], kern)[inner]
    out[y0:y1, x0:x1] = cv2.dilate(eroded, kern)
    return out


def club_background(image: np.ndarray, level: float) -> np.ndarray:
    """Step 1: the background of each pixel (float32, the shape of the image), not below
    ``level`` (the background level of the region stage): in each column, the lower convex
    hull of the grey levels (on an image reduced ``CLUB_BACKGROUND_STEP`` times)."""
    h, w = image.shape
    step = CLUB_BACKGROUND_STEP
    sh, sw = max(2, h // step), max(2, w // step)
    small = cv2.resize(image, (sw, sh), interpolation=cv2.INTER_AREA).astype(np.float32)
    xs = np.arange(sh, dtype=np.float32)
    pts = np.empty((sh, 2), dtype=np.float32)
    pts[:, 0] = xs
    hull_t = np.empty((sw, sh), dtype=np.float32)
    for j in range(sw):
        pts[:, 1] = small[:, j]
        idx = cv2.convexHull(pts, clockwise=False, returnPoints=False).ravel()
        p0 = int(np.argmin(idx))
        p1 = int(np.argmax(idx))
        arc = idx[p0 : p1 + 1] if p0 <= p1 else np.concatenate([idx[p0:], idx[: p1 + 1]])
        hull_t[j] = np.interp(xs, arc, small[arc, j])
    full = cv2.resize(hull_t.T, (w, h), interpolation=cv2.INTER_LINEAR)
    return np.maximum(full, np.float32(level))


def club_pixels(
    image: np.ndarray,
    search: RegionSearch,
    context: DetectContext,
    balls: Sequence[BallObservation],
    closed: np.ndarray | None = None,
) -> np.ndarray:
    """Steps 1 to 3: the club pixels (uint8 0 or 1, the shape of the image). ``closed``: the
    result of ``closed_pixels`` for this frame, if the caller has it (it does not change)."""
    out = closed_pixels(image, search, context) if closed is None else closed.copy()
    for b in balls:
        if not (math.isfinite(b.x) and math.isfinite(b.y) and math.isfinite(b.r)):
            continue
        cv2.circle(
            out,
            (int(round(b.x)), int(round(b.y))),
            int(math.ceil(b.r + CLUB_REST_MARGIN_PX)),
            0,
            -1,
        )
    return out


def closed_pixels(image: np.ndarray, search: RegionSearch, context: DetectContext) -> np.ndarray:
    """Steps 1 and 2: the pixels before the balls are removed. They do not depend on the balls,
    thus a frame needs them one time (issue #323)."""
    r = 0.5 * (context.ball_r_min_px + context.ball_r_max_px)
    if not (math.isfinite(r) and r > 0.0):
        return np.zeros(image.shape, dtype=np.uint8)
    level = float(search.background_level)
    background = club_background(image, level)
    mask = (image.astype(np.float32) - background) >= CLUB_ABOVE
    if not mask.any():
        return np.zeros(image.shape, dtype=np.uint8)
    kern = _disc(CLUB_CLOSE_BALL_RADII * r)
    return _morph_cropped(mask.astype(np.uint8), cv2.MORPH_CLOSE, kern)


def _shafts(thin: np.ndarray, r: float) -> list[tuple[float, float, int, float]]:
    """Step 5: the lower end (x, y) of each shaft, its height (rows) and its elongation. The lower
    end is the mean of its pixels in its lowest ``CLUB_SHAFT_END_ROWS`` rows (a shaft goes up from
    its head to the hands)."""
    n, labels, stats, _ = cv2.connectedComponentsWithStats(thin, connectivity=8)
    ends = []
    for k in range(1, n):
        x0, y0 = int(stats[k, cv2.CC_STAT_LEFT]), int(stats[k, cv2.CC_STAT_TOP])
        w, h = int(stats[k, cv2.CC_STAT_WIDTH]), int(stats[k, cv2.CC_STAT_HEIGHT])
        if math.hypot(w, h) < CLUB_SHAFT_MIN_RADII * r:
            continue
        mask = (labels[y0 : y0 + h, x0 : x0 + w] == k).astype(np.uint8)
        m = cv2.moments(mask, True)
        a, b, c = m["mu20"], m["mu11"], m["mu02"]
        mean, spread = 0.5 * (a + c), math.hypot(0.5 * (a - c), b)
        small, large = mean - spread, mean + spread
        # Length / width of the ellipse with the same second moments, and its length.
        elongation = math.sqrt(large / small) if small > 0.0 else math.inf
        if elongation < CLUB_SHAFT_ELONGATION:
            continue
        if 4.0 * math.sqrt(large / m["m00"]) < CLUB_SHAFT_MIN_RADII * r:
            continue
        ys, xs = np.nonzero(mask)
        low = ys >= ys.max() - CLUB_SHAFT_END_ROWS
        ends.append((float(x0 + xs[low].mean()), float(y0 + ys[low].mean()), h, elongation))
    return ends


def long_shaft(
    image: np.ndarray,
    search: RegionSearch,
    context: DetectContext,
    balls: Sequence[BallObservation],
) -> bool:
    """True if the frame has the image of a club shaft of ``CLUB_LONG_SHAFT_RADII`` x ``r`` rows or
    more and an elongation of ``CLUB_LONG_SHAFT_ELONGATION`` or more (steps 1 to 5). A club
    observation is not a proof of a club: ball images that overlap give narrow parts, and a part
    near them gets a confidence of 0.3 or more (issue #244)."""
    r = 0.5 * (context.ball_r_min_px + context.ball_r_max_px)
    if search.threshold >= 255 or not (math.isfinite(r) and r > 0.0):
        return False
    pixels = club_pixels(image, search, context, balls)
    opened = open_mask(pixels, _disc(CLUB_OPEN_BALL_RADII * r))
    thin = (pixels.astype(bool) & ~opened.astype(bool)).astype(np.uint8)
    return _has_long_shaft(_shafts(thin, r), r)


def _has_long_shaft(shafts: Sequence[tuple[float, float, int, float]], r: float) -> bool:
    return any(
        rows >= CLUB_LONG_SHAFT_RADII * r and elongation >= CLUB_LONG_SHAFT_ELONGATION
        for _, _, rows, elongation in shafts
    )


def _round(labels: np.ndarray, stats: np.ndarray, k: int) -> bool:
    """True if the part ``k`` is round: smaller / larger eigenvalue of its second moments of
    ``CLUB_BALL_ROUND_RATIO`` or more (a ball image)."""
    x0, y0 = int(stats[k, cv2.CC_STAT_LEFT]), int(stats[k, cv2.CC_STAT_TOP])
    w, h = int(stats[k, cv2.CC_STAT_WIDTH]), int(stats[k, cv2.CC_STAT_HEIGHT])
    m = cv2.moments((labels[y0 : y0 + h, x0 : x0 + w] == k).astype(np.uint8), True)
    a, b, c = m["mu20"], m["mu11"], m["mu02"]
    mean, spread = 0.5 * (a + c), math.hypot(0.5 * (a - c), b)
    return mean + spread > 0.0 and (mean - spread) / (mean + spread) >= CLUB_BALL_ROUND_RATIO


def find_clubs(
    image: np.ndarray,
    search: RegionSearch,
    context: DetectContext,
    balls: Sequence[BallObservation],
    regions: Sequence[Region],
    closed: np.ndarray | None = None,
) -> tuple[ClubObservation, ...]:
    """The club head images of one frame (section 7.3.2).

    ``image``: the frame (2-D uint8). ``search``: ``find_regions(image, context)``. ``balls``:
    all the ball observations of the frame. ``regions``: the regions of ``search`` that are not
    a piece of step 3a. This version does not use them: the club pixels of step 2 also contain
    the dark parts of a head, and step 3a makes the inner part of a large head background.
    ``closed``: ``closed_pixels`` of this frame, if the caller has it.
    """
    del regions  # Kept in the interface for a later version (see the docstring).
    return clubs_and_shaft(image, search, context, balls, closed)[0]


def clubs_and_shaft(
    image: np.ndarray,
    search: RegionSearch,
    context: DetectContext,
    balls: Sequence[BallObservation],
    closed: np.ndarray | None = None,
) -> tuple[tuple[ClubObservation, ...], bool]:
    """``find_clubs`` and ``long_shaft`` for the same balls: the two need the same shafts, thus
    they are found one time (issue #323). Without a club image the second value is false."""
    if search.threshold >= 255 or image.ndim != 2 or image.size == 0:
        return (), False
    r = 0.5 * (context.ball_r_min_px + context.ball_r_max_px)
    if not (math.isfinite(r) and r > 0.0):
        return (), False
    ball_area = math.pi * r * r
    pixels = club_pixels(image, search, context, balls, closed)
    if not pixels.any():
        return (), False
    opened = open_mask(pixels, _disc(CLUB_OPEN_BALL_RADII * r))
    n, heads, stats, _ = cv2.connectedComponentsWithStats(opened, connectivity=8)
    h, w = image.shape
    big_ball = CLUB_BALL_MAX_AREAS * math.pi * context.ball_r_max_px**2
    keep = [k for k in range(1, n) if stats[k, cv2.CC_STAT_AREA] >= CLUB_MIN_BALL_AREAS * ball_area]
    if not keep:
        return (), False
    thin = (pixels.astype(bool) & ~opened.astype(bool)).astype(np.uint8)
    shafts_found = _shafts(thin, r)
    ends = [(x, y) for x, y, _, _ in shafts_found]
    # The pixels of each part, and the shafts whose lower end is near it.
    part_px: dict[int, tuple[np.ndarray, np.ndarray]] = {}
    for k in keep:
        x0, y0 = int(stats[k, cv2.CC_STAT_LEFT]), int(stats[k, cv2.CC_STAT_TOP])
        bw, bh = int(stats[k, cv2.CC_STAT_WIDTH]), int(stats[k, cv2.CC_STAT_HEIGHT])
        ys, xs = np.nonzero(heads[y0 : y0 + bh, x0 : x0 + bw] == k)
        part_px[k] = (xs + x0, ys + y0)
    reach = CLUB_SHAFT_GAP_RADII * r
    touch = CLUB_SHAFT_TOUCH_RADII * r
    near: dict[int, set[int]] = {k: set() for k in keep}
    touching: dict[int, int] = dict.fromkeys(keep, 0)
    for k, (xs, ys) in part_px.items():
        d = [float(np.min((xs - ex) ** 2 + (ys - ey) ** 2)) for ex, ey in ends]
        touching[k] = sum(1 for v in d if v <= touch * touch)
        if d and min(d) <= reach * reach:
            near[k].add(int(np.argmin(d)))
    # Parts that share a shaft are one head image (an iron head can be cut into parts by a dark
    # face). Union of the parts through their shafts.
    groups: list[tuple[list[int], set[int]]] = []
    for k in keep:
        joined = [g for g in groups if g[1] & near[k]]
        parts = [k] + [p for g in joined for p in g[0]]
        shafts = set(near[k]).union(*(g[1] for g in joined)) if joined else set(near[k])
        groups = [g for g in groups if g not in joined] + [(parts, shafts)]
    out = []
    for parts, shafts in groups:
        xs = np.concatenate([part_px[k][0] for k in parts])
        ys = np.concatenate([part_px[k][1] for k in parts])
        x_min, x_max, y_min, y_max = int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())
        edge = x_min == 0 or y_min == 0 or x_max == w - 1 or y_max == h - 1
        if edge and not shafts:
            continue  # the mat, or a piece of a head that is mostly outside the frame
        if not shafts and xs.size < CLUB_NO_SHAFT_MIN_BALL_AREAS * ball_area:
            continue  # a piece of a ball, a tee or a round object
        if (
            not shafts
            and len(parts) == 1
            and xs.size <= big_ball
            and _round(heads, stats, parts[0])
        ):
            continue  # a ball that the ball stage did not find
        if len(shafts) >= 2 or any(touching[k] >= 2 for k in parts):
            confidence = CLUB_CONFIDENCE_MERGED
        elif edge:
            confidence = CLUB_CONFIDENCE_EDGE
        elif shafts:
            confidence = CLUB_CONFIDENCE_SINGLE
        else:
            confidence = CLUB_CONFIDENCE_NO_SHAFT
        out.append(
            ClubObservation(
                camera=context.camera,
                frame=context.frame,
                x=float(xs.mean()),
                y=float(ys.mean()),
                box_x_min=x_min - 0.5,
                box_y_min=y_min - 0.5,
                box_x_max=x_max + 0.5,
                box_y_max=y_max + 0.5,
                confidence=confidence,
            )
        )
    out.sort(key=lambda o: (o.x, o.y))
    return tuple(out), bool(out) and _has_long_shaft(shafts_found, r)
