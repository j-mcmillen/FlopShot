"""Find ball images (centre and radius) in a small region of one camera image.

The ball finder of the checks (``flopshot.core.ballfind``) counts the bright round objects of
a whole shot frame and gives centres only. The tee watcher needs the radius too (to change
pixels into millimetres), works on a small region around the tee zone, and must find a ball
that touches the tee. Thus it uses the same first steps as ``ballfind`` (median background,
small box filter, threshold above the background, connected components) and then a different
shape test. The threshold uses ``bright_threshold`` of the first detector of the analysis
(``flopshot.analysis.detect.regions``). The background is the value of its ``background_level``
(the median of each ``TEE_BACKGROUND_STEP``-th pixel of each ``TEE_BACKGROUND_STEP``-th row),
but ``find_spots`` calculates it with ``median_int`` (issue #300, the time of a frame): a change
of ``background_level`` does not change the tee watcher. The two must give the same value
(``tests/test_teewatch_finder.py``). The values of the tee watcher are below:

0. Dark marks on the ball (issue #135): the small holes of each bright region and the narrow
   dents of its outline are filled (``fill_holes``, ``fill_dents``; the constants
   ``TEE_HOLE_*`` and ``TEE_DENT_*``). One dark dot near the centre of the ball image made
   the largest disc of step 1 less than half of the ball radius, and a dot on the dim edge
   made it a little smaller (the ring test of step 3 then failed). A ring with a large hole,
   a ring with a narrow gap (a dent that is too deep), and a square or a bar with dark holes
   (filled, it is a square or a bar) stay refused. Steps 1, 2 and 4 use the filled region;
   the ring test of step 3 uses the region with only its holes filled; steps 6 and 7 use the
   region as it is. After a fill, the spot of step 2 is the disc around the centre of the
   plateau of the distance transform (``_plateau``), not around its maximum: a dent that
   stays makes the plateau long, and its maximum moves with the noise. The dent fill has a
   limit of work for each image (``TEE_DENT_MAX_CALLS``): a region after the limit gets no
   step 0. A dent of the lower half of the ball, between the tangent lines from the bottom
   of the tee to the ball, is not filled (see ``fill_dents``).
1. For each bright region (largest first): the distance transform gives the largest disc
   inside the region. Its centre is the ball centre candidate.
2. The bright pixels in that disc give the centre (centroid, sub-pixel) and the radius
   (sqrt(area / pi)).
3. Ring test: a ring just outside the disc must be mostly dark. A disc passes; a disc with a
   thin tee under it passes (the tee covers a small arc of the ring); a square or a long bar
   fails (its corners or its sides cover a large part of the ring). The gap between the disc
   and the ring is relative to the radius (a fixed gap in pixels lets small squares pass),
   and a small disc needs a larger dark part of the ring. A ball that is lit from one side
   gives a lit part that is narrower than high: its two ends cross the inner ring, not the
   outer ring. A disc also passes when the outer ring is dark, the inner ring is half dark or
   more, and the inner ring has 3 lit arcs or fewer (a square has 4: ``TEE_RING_LONG_*``).
4. The disc is removed from the region (peeled), and the remainder is searched again. Thus two
   balls that touch give two spots, and the thin tee is left over and ignored.
5. The radius of each spot is measured again on the image without smoothing, at half the
   level between the background and the ball (the edge of a blurred disc). The threshold of
   step 1 is low, so its region is a little larger than the ball. The ball level is the
   median of the core pixels that are above the half level of their first median, and the
   small holes of the half-level pixels count: dark marks do not make the radius smaller (a ball
   without marks gets the same value).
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

from flopshot.analysis.detect.regions import bright_threshold

# --- Tuning constants (FIRST VALUES) -----------------------------------------------------------

# Step of the sub-sampling for the background estimate (median of every Nth pixel and row:
# the value of ``regions.background_level`` with this step, see ``find_spots``).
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
# A ball that is lit from one side (issue #300): the side away from the strobe is dark, thus
# the lit part is narrower than high. Its largest disc is half of its width, and its two ends
# (on the outline of the ball) cross the inner ring but not the outer ring. In the synthetic
# scenes, camera B at 0.5 m (the strobe 38 degrees from the camera, seen from the ball): the
# dark part of the inner ring is 0.61 to 0.63, of the outer ring 0.98 to 1.0; both together
# only 0.805 to 0.812. A disc with a radius of ``TEE_RING_SMALL_R_PX`` or more thus also
# passes when the outer ring is ``TEE_RING_LONG_OUTER`` dark or more, the inner ring
# ``TEE_RING_LONG_INNER`` dark or more, and the lit samples of the inner ring are in
# ``TEE_RING_LONG_ARCS`` arcs or fewer (dark gaps of ``TEE_RING_ARC_GAP`` samples or fewer
# do not separate two arcs). The outer ring of a square (also with dark holes), of a bar
# and of fingers below the ball is 0.81 dark or less: the corners and the sides reach it.
# A square with round or cut corners (the outer ring can be dark) has 4 arcs on the inner
# ring, a pentagon 5; a lit part that is narrower than high has 2 (its two ends), and a
# third for a tee that is not at an end.
TEE_RING_LONG_OUTER = 0.92
TEE_RING_LONG_INNER = 0.5
TEE_RING_LONG_ARCS = 3
TEE_RING_ARC_GAP = 2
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

# Dark marks on the ball (issue #135, step 0 of the module docstring).
# - A hole of a region (a dark area that the region encloses) is filled when its area is not
#   more than this fraction of the area of the filled region and of a disc of radius
#   ``r_max``. A dark dot inside the ball image is a small hole (2.5 % of the region at most
#   for the dot pattern a1 in the synthetic images of the marking study); the hole of a ring
#   is large. A disc with a hole of approximately 0.25 R or less (0.3 R for a small ball
#   image: the blur makes the hole smaller in the threshold region) thus is a ball. Other
#   round objects of ball size now pass too: a wheel with spokes, a disc of mesh, a disc with
#   shallow notches (review 2, finding 7).
TEE_HOLE_MAX_FRACTION = 0.05
# - A dent of the outline (a dark dot on the edge of the ball image, often where the edge is
#   dim) is filled when its mouth is not more than ``TEE_DENT_MOUTH`` and its depth not more
#   than ``TEE_DENT_MAX_DEPTH`` times the radius of the largest disc of the region, and its
#   depth is ``TEE_DENT_MIN_DEPTH_PX`` or more (the steps of the pixel outline are not
#   dents). The tee under the ball and a second ball that touches make dents with a long
#   mouth; the dents in their part of the outline are searched again, ``TEE_DENT_LEVELS``
#   times. A ring with a narrow gap makes a dent that is too deep.
TEE_DENT_MOUTH = 0.7
TEE_DENT_MIN_DEPTH_PX = 1.0
TEE_DENT_MAX_DEPTH = 0.5
TEE_DENT_LEVELS = 2
# - The work of the dent fill is limited (finding 2 of review 2): ``find_spots`` makes not more
#   than this many searches of a hull (calls of ``_fill_dents_of``) for one image, the long
#   dents first. The regions get them in their sequence (the largest first, then the parts
#   of step 7). A region that comes after the limit gets no step 0: steps 1 to 6 use it as it
#   is (as before step 0). One region (also a part of step 7) takes not more than
#   ``TEE_DENT_REGION_CALLS`` of them: a hand on the ball took 40 searches in the first
#   region, and the part of step 7 with the ball then got none. A marked ball on a tee takes
#   14 to 28 searches (in the drawn and rendered scenes of the tests, 24 searches gave the
#   same spots as no limit); a ball-size square with many dark dots on its outline took up
#   to 73.
TEE_DENT_MAX_CALLS = 32
TEE_DENT_REGION_CALLS = 24
# - The disc of a spot after step 0 is around the centre of the plateau of the distance
#   transform (``_plateau``): the pixels within this fraction of the largest radius from the
#   maximum, at most this many pixels below the maximum.
TEE_PLATEAU_RADIUS = 0.05
TEE_PLATEAU_DEPTH_PX = 0.5

# The hull test before the dent fill (``_dents_can_give_a_ball``) is not necessary when the
# largest disc of the region passes it with this margin (px). ``cv2.distanceTransform`` gives
# values that differ by up to 1e-6 for the same input: the margin is much larger.
TEE_HULL_SKIP_MARGIN_PX = 0.001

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


def median_int(values: np.ndarray, offset: int = 0) -> float:
    """The same value as ``np.median(values)`` for a non-empty array of integers that are
    ``-offset`` or more, from a count of each value (issue #300, the time of a frame:
    ``np.median`` sorts a part of the array, which takes longer for large arrays).

    Limits of the input (the function does not check them): ``values`` has an integer dtype
    (a float array raises TypeError in ``np.bincount``); it is not empty (an empty array gives
    a wrong value, not NaN as ``np.median``); each value plus ``offset`` is 0 or more (a
    negative value raises ValueError); the largest value plus ``offset`` is small (the count
    array has that many elements: use it for uint8 values or for the difference of two uint8
    images with ``offset`` 255, as the callers do)."""
    flat = values.ravel()
    counts = np.cumsum(np.bincount(flat + offset if offset else flat))
    n = flat.size
    lo = int(np.searchsorted(counts, (n - 1) // 2, side="right"))
    hi = int(np.searchsorted(counts, n // 2, side="right"))
    return (lo + hi) / 2.0 - offset


def _row_runs(body: np.ndarray, y0: int) -> list[list[tuple[int, int]]]:
    """The runs of non-zero pixels, (first, last) column, of each row of ``body`` from row
    ``y0``, all rows at once (issue #300, the time of a frame: one row at a time took
    approximately 1 ms for a tee)."""
    sub = body[y0:] != 0
    rows = sub.shape[0]
    out: list[list[tuple[int, int]]] = [[] for _ in range(rows)]
    if rows == 0:
        return out
    padded = np.zeros((rows, sub.shape[1] + 2), np.int8)
    padded[:, 1:-1] = sub
    step = np.diff(padded, axis=1)
    sy, sx = np.nonzero(step == 1)
    _, ex = np.nonzero(step == -1)  # the same rows, in the same sequence
    for y, a, b in zip(sy.tolist(), sx.tolist(), ex.tolist(), strict=True):
        out[y].append((a, b - 1))
    return out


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
    y0 = max(0, math.floor(spot.y))
    all_runs = _row_runs(body, y0)
    for y in range(y0, h):
        runs = [(a, b) for a, b in all_runs[y - y0] if a <= hi + 1 and b >= lo - 1]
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


def fill_holes(comp: np.ndarray, r_max: float) -> np.ndarray:
    """``comp`` (0/1 uint8, one region with a dark border) with its small holes filled: each
    dark area that the region encloses, with an area of not more than
    ``TEE_HOLE_MAX_FRACTION`` of the area of the filled region and of a disc of radius
    ``r_max`` (dark marks on the ball, not the hole of a ring). Returns a new array."""
    out = comp.copy()
    # The dark pixels: 4-connected (the region is 8-connected). The border is dark, thus the
    # label of the pixel (0, 0) is the outside.
    n, labels, stats, _ = cv2.connectedComponentsWithStats(1 - comp, connectivity=4)
    if n <= 2:
        return out  # no hole
    outside = int(labels[0, 0])
    areas = stats[:, cv2.CC_STAT_AREA]
    hole = np.ones(n, dtype=bool)
    hole[[0, outside]] = False  # label 0: the region itself
    filled = int(np.count_nonzero(comp)) + int(areas[hole].sum())
    limit = TEE_HOLE_MAX_FRACTION * min(filled, math.pi * r_max * r_max)
    small = hole & (areas <= limit)
    if small.any():
        out[small[labels]] = 1  # a table of the labels (issue #300, the time of a frame)
    return out


@dataclass(frozen=True, slots=True, eq=False)
class Ring:
    """The ring of a disc (step 3): the dark parts of the inner and of the outer ring, and the
    samples of the inner ring (True: lit)."""

    inner: float
    outer: float
    inner_lit: np.ndarray

    def arcs(self) -> int:
        """The number of lit arcs of the inner ring (``lit_arcs``)."""
        return lit_arcs(self.inner_lit)


def lit_arcs(lit: np.ndarray) -> int:
    """The number of lit arcs of a ring (``lit``: its samples, in sequence around the circle).
    A dark gap of ``TEE_RING_ARC_GAP`` samples or fewer does not separate two arcs."""
    if lit.all():
        return 1
    if not lit.any():
        return 0
    dark = (~lit).astype(np.int8)
    start = int(np.flatnonzero(lit)[0])
    seq = np.concatenate((dark[start:], dark[:start], [0]))  # starts with a lit sample
    edges = np.flatnonzero(np.diff(seq))
    gaps = edges[1::2] - edges[::2]  # the lengths of the dark runs
    return max(1, int(np.count_nonzero(gaps > TEE_RING_ARC_GAP)))


def ring_dark_parts(comp: np.ndarray, cx: float, cy: float, r: float) -> Ring:
    """The ring around (cx, cy) (``TEE_RING_INNER``, ``TEE_RING_OUTER``; ``r``: the radius of
    the disc) in the region ``comp``: a sample in the region is lit. Samples outside ``comp``
    (the bounding box of the region) are dark by definition."""
    h, w = comp.shape
    # Both rings at once (issue #300, the time of a frame): row 0 inner, row 1 outer.
    rr = np.array([[r + max(add, scale * r)] for add, scale in (TEE_RING_INNER, TEE_RING_OUTER)])
    xs = np.rint(cx + rr * _COS).astype(np.int64)
    ys = np.rint(cy + rr * _SIN).astype(np.int64)
    inside = (xs >= 0) & (xs < w) & (ys >= 0) & (ys < h)
    lit = np.zeros(xs.shape, dtype=bool)
    lit[inside] = comp[ys[inside], xs[inside]] != 0
    size = lit.shape[1]
    inner, outer = (1.0 - n / size for n in np.count_nonzero(lit, axis=1).tolist())
    return Ring(inner, outer, lit[0])


def ring_passes(ring: Ring, r: float) -> bool:
    """The ring test of step 3 for a disc of radius ``r``: both rings together are
    ``ring_min_dark`` dark or more; or, for a lit part that is narrower than high (a ball lit
    from one side), see ``TEE_RING_LONG_OUTER``."""
    if (ring.inner + ring.outer) / 2.0 >= ring_min_dark(r):
        return True
    return (
        r >= TEE_RING_SMALL_R_PX
        and ring.outer >= TEE_RING_LONG_OUTER
        and ring.inner >= TEE_RING_LONG_INNER
        and ring.arcs() <= TEE_RING_LONG_ARCS
    )


def _grid(y0: int, y1: int, x0: int, x1: int) -> tuple[np.ndarray, np.ndarray]:
    """The row and the column numbers of a box, as ``np.ogrid[y0:y1, x0:x1]`` gives them (with
    less time: issue #300, the time of a frame)."""
    return np.arange(y0, y1)[:, None], np.arange(x0, x1)[None, :]


def _mean_at(index: np.ndarray, base: int) -> float:
    """The mean of ``index + base`` (integers; not empty): the same value as ``np.mean``, which
    adds integers without error and divides once (issue #300, the time of a frame)."""
    n = len(index)
    return (int(index.sum()) + base * n) / n


def _disc_fit(source: np.ndarray, dmax: float, px: float, py: float) -> tuple[float, float, float]:
    """Step 2: the bright pixels of ``source`` in the disc of radius dmax + 1 around (px, py)
    give the centre (centroid) and the radius (sqrt(area / pi)). (0, 0, 0): no pixel."""
    h, w = source.shape
    reach = dmax + 1.0
    x0, x1 = max(0, int(px - reach - 1)), min(w, int(px + reach + 2))
    y0, y1 = max(0, int(py - reach - 1)), min(h, int(py + reach + 2))
    yy, xx = _grid(y0, y1, x0, x1)
    inside = (xx - px) ** 2 + (yy - py) ** 2 <= reach * reach
    ys, xs = np.nonzero(inside & (source[y0:y1, x0:x1] != 0))
    n = len(xs)
    if n == 0:
        return 0.0, 0.0, 0.0
    return _mean_at(xs, x0), _mean_at(ys, y0), math.sqrt(n / math.pi)


def _plateau(dist: np.ndarray, dmax: float, px: float, py: float) -> tuple[float, float]:
    """The centre of the plateau of the distance transform ``dist`` around its maximum (px, py):
    the mean position of the pixels within ``TEE_PLATEAU_RADIUS`` x ``dmax`` of (px, py) with a
    distance of ``dmax - TEE_PLATEAU_DEPTH_PX`` or more. A dent that stays makes the plateau
    long: its maximum then moves between frames with the noise, and the disc of step 2
    with it (finding 4 of review 2: 1.5 px). A disc gives (px, py)."""
    reach = TEE_PLATEAU_RADIUS * dmax
    h, w = dist.shape
    x0, x1 = max(0, math.floor(px - reach)), min(w, math.ceil(px + reach) + 1)
    y0, y1 = max(0, math.floor(py - reach)), min(h, math.ceil(py + reach) + 1)
    yy, xx = _grid(y0, y1, x0, x1)
    near = ((xx - px) ** 2 + (yy - py) ** 2 <= reach * reach) & (
        dist[y0:y1, x0:x1] >= dmax - TEE_PLATEAU_DEPTH_PX
    )
    ys, xs = np.nonzero(near)
    return _mean_at(xs, x0), _mean_at(ys, y0)


def fill_dents(
    comp: np.ndarray, dmax: float | None = None, budget: list[int] | None = None
) -> np.ndarray:
    """``comp`` (0/1 uint8, one region with a dark border) with its narrow dents filled. A dent
    is a part of the outline between two points of its convex hull (a convexity defect): it is
    filled when its mouth (the hull edge) is not more than ``TEE_DENT_MOUTH`` and its depth
    not more than ``TEE_DENT_MAX_DEPTH`` x the radius of the largest disc in the region, and
    its depth is at least ``TEE_DENT_MIN_DEPTH_PX``. A dark mark on the edge of the ball image
    is such a dent. The tee under the ball and a second ball that touches make a dent with a
    long mouth: it stays, and the dents inside it are searched again on its part of the
    outline (``TEE_DENT_LEVELS``). This search finds the dents of the upper half of the ball
    in such a part, but not those of the lower half: between the two tangent lines from the
    bottom of the tee to the ball (approximately 20 to 160 degrees, 0 degrees to the right
    and 90 degrees down), the hull of the part is on the side of the ball, and a mark that
    cuts into the outline there is no dent (finding 3 of review 2; capture-app-design.md,
    18.5). ``dmax``: the radius of the largest disc in ``comp``, if the caller has it.
    ``budget``: the searches that are left (a list of one number, ``TEE_DENT_MAX_CALLS``
    when None); each search of a hull takes one. Returns a new array."""
    out = comp.copy()
    contours, _ = cv2.findContours(comp, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours:
        return out
    if dmax is None:
        dmax = float(cv2.distanceTransform(comp, cv2.DIST_L2, cv2.DIST_MASK_PRECISE).max())
    if budget is None:
        budget = [TEE_DENT_MAX_CALLS]
    for contour in contours:
        _fill_dents_of(out, contour[:, 0, :], dmax, 0, budget)
    return out


def _hull_dents(pts: np.ndarray, closed: bool) -> list[tuple[int, int, float]]:
    """The dents of the outline ``pts`` (n, 2): the edges of its convex hull with outline
    points between their two hull points, at least ``TEE_DENT_MIN_DEPTH_PX`` deep. For each:
    the index of the first and of the last hull point (the last can be more than n - 1 for the
    closing edge of a closed outline) and the depth (the largest distance of the points
    between from the edge). ``closed`` False: a part of an outline, its closing edge is no
    dent."""
    n = len(pts)
    hull = cv2.convexHull(pts, returnPoints=False)
    try:
        defects = cv2.convexityDefects(pts, hull)
    except cv2.error:
        defects = None  # hull indices that are not monotonous: an outline that touches itself
    else:
        if defects is None:
            return []
        d = defects.reshape(-1, 4)
        d = d[d[:, 3] >= TEE_DENT_MIN_DEPTH_PX * 256.0]
        out = []
        for a, b, _, depth in d.tolist():
            if b < a:
                if not closed:
                    continue
                b += n
            out.append((a, b, depth / 256.0))
        return out
    # The same for each edge of the hull. Only an edge with outline points between its two
    # hull points can be a dent (the hull points have the distance 0). The pixel positions are
    # integers, thus the cross products are exact integers; only the length of the edge is a
    # float (``np.hypot``). Python integers here, not many small numpy arrays: this path took
    # approximately 110 us for each search (issue #300, the time of a frame).
    order = np.sort(hull.ravel()).tolist()
    edges = list(zip(order[:-1], order[1:], strict=True))
    if closed and order:
        edges.append((order[-1], order[0] + n))
    edges = [(s, e) for s, e in edges if e - s >= 2]
    if not edges:
        return []
    xy = pts.tolist()
    chords = []
    largest = []
    for s, e in edges:
        x0, y0 = xy[s % n]
        x1, y1 = xy[e % n]
        cx, cy = x1 - x0, y1 - y0
        chords.append((cx, cy))
        largest.append(
            max(abs(cx * (xy[j % n][1] - y0) - cy * (xy[j % n][0] - x0)) for j in range(s + 1, e))
        )
    c = np.array(chords, dtype=np.float64)
    length = np.maximum(np.hypot(c[:, 0], c[:, 1]), 1e-9)
    out = []
    for (s, e), m, d in zip(edges, largest, length.tolist(), strict=True):
        depth = m / d
        if depth >= TEE_DENT_MIN_DEPTH_PX:
            out.append((s, e, depth))
    return out


def _part(pts: np.ndarray, a: int, b: int) -> np.ndarray:
    """The points ``a`` to ``b`` (both included) of the closed outline ``pts``: the indices are
    taken modulo its length. A slice when the part does not go over the end (issue #300, the
    time of a frame)."""
    n = len(pts)
    if 0 <= a <= b < n:
        return pts[a : b + 1]
    return pts[np.arange(a, b + 1) % n]


def _fill_dents_of(
    out: np.ndarray, pts: np.ndarray, dmax: float, level: int, budget: list[int]
) -> None:
    """Fill the dents of the outline ``pts`` (n, 2) in ``out`` (see ``fill_dents``). Level 0:
    a closed outline; a higher level: a part of an outline (the closing edge is no dent).
    ``budget``: the searches that are left."""
    n = len(pts)
    if n < 4 or budget[0] <= 0:
        return
    budget[0] -= 1
    large = []
    for a, b, depth in _hull_dents(pts, level == 0):
        (x0, y0), (x1, y1) = pts[a % n], pts[b % n]
        mouth = math.hypot(float(x1 - x0), float(y1 - y0))
        if mouth <= 0.0:
            continue
        if mouth <= TEE_DENT_MOUTH * dmax and depth <= TEE_DENT_MAX_DEPTH * dmax:
            cv2.fillPoly(out, [_part(pts, a, b).reshape(-1, 1, 2)], 1)
        else:
            large.append((mouth, a, b))
    if level >= TEE_DENT_LEVELS:
        return
    # The other dents, the longest first (the tee, a second ball): the part, and the part with
    # the outline on each side of it as long as the longest mouth (a dent next to an end of
    # the part is at an end of the first, not of the second).
    add = math.ceil(TEE_DENT_MOUTH * dmax)
    for _, a, b in sorted(large, key=lambda e: -e[0]):
        _fill_dents_of(out, _part(pts, a, b), dmax, level + 1, budget)
        if b - a + 2 * add < n:
            wider = _part(pts, a - add, b + add)
            _fill_dents_of(out, wider, dmax, level + 1, budget)


def _peel(
    comp: np.ndarray,
    r_min: float,
    r_max: float,
    ring: np.ndarray | None = None,
    dist: np.ndarray | None = None,
    plateau: bool = False,
) -> list[Spot] | None:
    """The disc spots of one region (``comp``: 0/1 uint8, the bounding box with a 1 px border).

    Returns None if the region is not ball-like (too large, or its largest disc fails the ring
    test). Coordinates are those of ``comp``. ``ring``: the region for the ring test (the same
    shape; None: ``comp``). The discs are peeled from both arrays. ``dist``: the distance
    transform of ``comp``, if the caller has it. ``plateau``: the spot is the disc of step 2
    around the centre of the plateau of the distance transform (``_plateau``); the ring test
    and the peel use the disc around its maximum, as without ``plateau``.
    """
    ring = comp if ring is None else ring
    spots: list[Spot] = []
    for _ in range(TEE_MAX_PEEL):
        if dist is None:
            dist = cv2.distanceTransform(comp, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
        _, dmax, _, (px, py) = cv2.minMaxLoc(dist)
        this_dist, dist = dist, None  # the next disc: after the peel
        if dmax < r_min - 0.5:
            break
        if dmax > r_max + 1.0:
            return None  # a bright area larger than a ball
        cx, cy, r = _disc_fit(comp, dmax, px, py)
        if r == 0.0:
            break
        # The ring of the first disc is measured from the radius of the largest disc in the
        # region (not from ``r``, which the corners of a square make larger). The distance
        # transform gives the distance to the centre of the nearest dark pixel: half a pixel
        # more than the edge. After a peel, the rest of a second ball is cut where it touched
        # the first ball; its largest disc is too small, thus ``r`` is used.
        base = min(r, dmax - 0.5) if not spots else r
        if not ring_passes(ring_dark_parts(ring, cx, cy, base), base):
            if not spots:
                return None  # the largest disc is not round: not a ball-like region
            break
        # The spot: the disc around the centre of the plateau (after the ring test: a region
        # that fails it needs no plateau; issue #300, the time of a frame).
        sx, sy, sr = cx, cy, r
        if plateau:
            sx, sy, sr = _disc_fit(comp, dmax, *_plateau(this_dist, dmax, px, py))
            if sr == 0.0:
                sx, sy, sr = cx, cy, r
        if r_min <= sr <= r_max:
            spots.append(Spot(sx, sy, sr))
        peel_r = r + TEE_PEEL_ADD_PX
        cv2.circle(comp, (round(cx), round(cy)), max(1, round(peel_r)), 0, thickness=-1)
        if ring is not comp:
            cv2.circle(ring, (round(cx), round(cy)), max(1, round(peel_r)), 0, thickness=-1)
    return spots


def _half_level_radius(image: np.ndarray, background: float, spot: Spot) -> float:
    """The radius of the ball image at half the level between background and ball."""
    h, w = image.shape
    reach = spot.r + TEE_EDGE_MARGIN_PX
    x0, x1 = max(0, int(spot.x - reach)), min(w, int(spot.x + reach) + 2)
    y0, y1 = max(0, int(spot.y - reach)), min(h, int(spot.y + reach) + 2)
    yy, xx = _grid(y0, y1, x0, x1)
    d2 = (xx - spot.x) ** 2 + (yy - spot.y) ** 2
    window = image[y0:y1, x0:x1]
    core = window[d2 <= (TEE_CORE_FRACTION * spot.r) ** 2]
    if core.size == 0:
        return spot.r
    level = (background + median_int(core)) / 2.0
    # Dark marks in the core: the ball level is the median of the core pixels at or above the
    # first half level (the same value for a ball without marks).
    core = core[core >= level]
    if core.size:
        level = (background + median_int(core)) / 2.0
    if level - background < TEE_ABOVE_BACKGROUND / 2.0:
        return spot.r
    mask = ((d2 <= reach * reach) & (window >= level)).astype(np.uint8)
    # The dark marks inside the ball image count as ball (the holes of the mask).
    mask = fill_holes(np.pad(mask, 1), math.inf)[1:-1, 1:-1]
    n = int(np.count_nonzero(mask))
    return math.sqrt(n / math.pi) if n > 0 else spot.r


def find_spots(image: np.ndarray, r_min: float, r_max: float) -> FindResult:
    """Find the ball images in a 2-D uint8 image (normally a small region around the zone).

    ``r_min`` and ``r_max``: the radius range of a ball image (pixels). Raises ValueError if
    ``image`` is not a non-empty 2-D uint8 array.
    """
    if image.dtype != np.uint8 or image.ndim != 2 or image.size == 0:
        raise ValueError("find_spots needs a non-empty 2-D uint8 image")
    # The value of ``regions.background_level(image, TEE_BACKGROUND_STEP)`` (the median of each
    # step-th pixel), counted (issue #300). The two must give the same value: a change of one
    # needs the same change of the other (``tests/test_teewatch_finder.py``).
    background = median_int(image[::TEE_BACKGROUND_STEP, ::TEE_BACKGROUND_STEP])
    threshold = bright_threshold(background, TEE_ABOVE_BACKGROUND, TEE_MIN_LEVEL)
    if threshold >= 255:
        return FindResult((), background, 255)
    # A dark image (issue #604): the box filter gives a mean of pixels of the image (also at the
    # edges, which it mirrors), thus no value above the maximum, and no pixel can be bright.
    if cv2.minMaxLoc(image)[1] < threshold:
        return FindResult((), background, threshold)
    smooth = cv2.blur(image, (TEE_BLUR_PX, TEE_BLUR_PX))
    # THRESH_BINARY sets pixels > thresh; use threshold - 1 so that ">= threshold" is bright.
    _, mask = cv2.threshold(smooth, threshold - 1, 1, cv2.THRESH_BINARY)
    # No bright pixel (only the noise was above the threshold): the labels need the most time.
    if cv2.countNonZero(mask) == 0:
        return FindResult((), background, threshold)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    area = stats[1:, cv2.CC_STAT_AREA].astype(np.int64)
    bw = stats[1:, cv2.CC_STAT_WIDTH]
    bh = stats[1:, cv2.CC_STAT_HEIGHT]
    side = 2.0 * r_min - 1.0
    keep = (area >= 0.8 * math.pi * r_min * r_min) & (bw >= side) & (bh >= side)
    idx = np.flatnonzero(keep)
    idx = idx[np.argsort(-area[idx], kind="stable")][:TEE_MAX_REGIONS]
    spots: list[Spot] = []
    budget = [TEE_DENT_MAX_CALLS]  # the searches of the dent fill for this image (step 0)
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
        found = _region_spots(comp, r_min, r_max, edges, budget)  # does not change comp
        if not found:
            # Step 7: the brighter part of the region.
            region = smooth[y : y + h, x : x + w][comp[1:-1, 1:-1] != 0]
            if region.size == 0:
                continue  # never for a component (it has pixels); no percentile of nothing
            high = percentile(region, TEE_HIGH_PERCENTILE)
            level = (background + high) / 2.0
            if level > threshold:
                bright = np.zeros_like(comp)
                bright[1:-1, 1:-1] = smooth[y : y + h, x : x + w] >= level
                bright &= comp
                kept = int(np.count_nonzero(bright))
                band = TEE_RETRY_MIN_BAND_PX * 2.0 * math.sqrt(math.pi * kept)  # x perimeter
                if region.size - kept > band:
                    found = _parts_spots(bright, r_min, r_max, (x, y), image.shape, budget)
        for s in found:
            spot = Spot(s.x + x - 1, s.y + y - 1, s.r)
            r = _half_level_radius(image, background, spot)
            spots.append(Spot(spot.x, spot.y, r if r_min <= r <= r_max else spot.r, s.extra))
    return FindResult(tuple(spots), background, threshold)


def percentile(values: np.ndarray, p: float) -> float:
    """The same value as ``np.percentile(values, p)`` (linear interpolation) for a non-empty
    1-D array, with a partial sort: ``np.percentile`` takes more time for the small arrays of
    step 7 (issue #300, the time of a frame).

    Limits of the input (the function does not check them): ``values`` is a 1-D array of
    integers (the caller gives uint8 pixels) and is not empty (an empty array raises
    IndexError, not the NaN of ``np.percentile``); ``p`` is 0 to 100. A 2-D array is not
    flattened as by ``np.percentile`` (the partial sort is along the last axis), and a float32
    array can give a value that differs from ``np.percentile`` in the last bits."""
    n = values.size
    q = np.true_divide(p, 100)
    virtual = q * (n - 1)
    lo = int(np.floor(virtual))
    hi = min(lo + 1, n - 1)
    part = np.partition(values, [lo, hi]) if hi != lo else np.partition(values, lo)
    a, b = float(part[lo]), float(part[hi])
    return _interpolate(a, b, float(virtual - lo))


def percentile_of_counts(cumulative: np.ndarray, p: float, offset: int = 0) -> float:
    """The same value as ``np.percentile`` (linear interpolation) for integers that are
    ``-offset`` or more, from the cumulative count of each value
    (``np.cumsum(np.bincount(values + offset))``; issue #604).

    Limits of the input (the function does not check them): one value or more was counted, and
    ``p`` is 0 to 100."""
    last = int(cumulative[-1]) - 1
    virtual = np.true_divide(p, 100) * last
    lo = int(np.floor(virtual))
    a, b = np.searchsorted(cumulative, (lo, min(lo + 1, last)), side="right").tolist()
    # The offset goes before the interpolation: after it, the last bits can differ.
    return _interpolate(float(a - offset), float(b - offset), float(virtual - lo))


def _interpolate(a: float, b: float, t: float) -> float:
    """The interpolation of numpy (``_lerp``): from the nearer of the two values."""
    return b - (b - a) * (1.0 - t) if t >= 0.5 else a + (b - a) * t


def _edges(x: int, y: int, w: int, h: int, shape: tuple[int, ...]) -> tuple[bool, bool, bool, bool]:
    """Which sides of the box (x, y, w, h) are edges of an image of ``shape``: left, top,
    right, bottom."""
    return x <= 0, y <= 0, x + w >= shape[1], y + h >= shape[0]


def _region_spots(
    comp: np.ndarray,
    r_min: float,
    r_max: float,
    edges: tuple[bool, bool, bool, bool] = (False, False, False, False),
    budget: list[int] | None = None,
) -> list[Spot]:
    """The ball spots of one region (``comp`` with a dark border; steps 0 to 6), with their
    ``extra`` area. Coordinates are those of ``comp``. ``comp`` does not change: the caller
    uses it again for step 7 (final check finding F1: a region that was peeled to nothing
    gave an empty step 7 region and an exception for each frame). ``budget``: the searches of
    the dent fill that are left for the image (``TEE_DENT_MAX_CALLS``; None: a new one)."""
    budget = [TEE_DENT_MAX_CALLS] if budget is None else budget
    if budget[0] <= 0:
        found = _peel(comp.copy(), r_min, r_max)  # no step 0 (_peel changes its array)
    else:
        # Not more than TEE_DENT_REGION_CALLS for one region: a region that is no ball (a
        # hand on the ball) must not take the searches of the part of step 7 with the ball.
        own = [min(TEE_DENT_REGION_CALLS, budget[0])]
        start = own[0]
        found = _filled_spots(comp, r_min, r_max, own)
        budget[0] -= start - own[0]
    if not found:
        return []
    extra = float(extra_area(comp, found, edges))
    return [Spot(s.x, s.y, s.r, extra) for s in found]


def _filled_spots(comp: np.ndarray, r_min: float, r_max: float, budget: list[int]) -> list[Spot]:
    """Steps 0 to 4 of one region: the holes and the dents of the dark marks are filled (new
    arrays; _peel removes the discs from its arrays). The ring test uses the region with only
    its holes filled (a dent is inside the ball; bright specks of the mat that touch the ball
    make dents too, near the ring). A region without holes and dents gives the spots of steps
    1 to 4 on the region as it is."""
    holes = fill_holes(comp, r_max)
    dist = cv2.distanceTransform(holes, cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    filled = holes
    if _dents_can_give_a_ball(holes, dist, r_min, r_max):
        filled = fill_dents(holes, float(dist.max()), budget)
    same = filled is holes or np.array_equal(filled, holes)
    plateau = not (same and np.array_equal(holes, comp))
    return _peel(filled, r_min, r_max, holes, dist if same else None, plateau) or []


def _dents_can_give_a_ball(holes: np.ndarray, dist: np.ndarray, r_min: float, r_max: float) -> bool:
    """False if the dent fill cannot change the region ``holes`` (``dist``: its distance
    transform) into a ball: its largest disc is already larger than a ball (the fill makes it
    only larger), or the largest disc of its convex hull is too small (the filled dents are
    inside the hull)."""
    dmax = float(dist.max())
    if dmax > r_max + 1.0:
        return False
    # The hull contains the region, thus its largest disc is not smaller: the answer of the test
    # below is known (issue #604). This is so for each region with a ball.
    if dmax + 1.0 >= r_min - 0.5 + TEE_HULL_SKIP_MARGIN_PX:
        return True
    contours, _ = cv2.findContours(holes, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if len(contours) != 1:
        return True  # never for a component (one region, 8-connected)
    hull = np.zeros_like(holes)
    cv2.fillConvexPoly(hull, cv2.convexHull(contours[0]), 1)
    hull_max = float(cv2.distanceTransform(hull, cv2.DIST_L2, cv2.DIST_MASK_PRECISE).max())
    return hull_max + 1.0 >= r_min - 0.5  # 1 px for the pixels of the filled polygons


def _parts_spots(
    mask: np.ndarray,
    r_min: float,
    r_max: float,
    origin: tuple[int, int],
    shape: tuple[int, ...],
    budget: list[int] | None = None,
) -> list[Spot]:
    """The ball spots of each part of ``mask`` (step 7). Coordinates are those of ``mask``.
    ``origin``: the image position (x, y) of the pixel (1, 1) of ``mask`` (the first pixel
    inside its dark border); ``shape``: the shape of the image; ``budget``: see
    ``_region_spots``."""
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
        for s in _region_spots(comp, r_min, r_max, edges, budget):
            spots.append(Spot(s.x + x - 1, s.y + y - 1, s.r, s.extra))
    return spots
