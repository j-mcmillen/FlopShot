"""The region stage of the first detector (vision-design.md section 7.3, steps 1 to 3a).

``find_regions`` is public: the fixture solver (task V3-T4) uses it for its own fit of the
sphere outline (calibration-fixture-spec.md section 14.2).

1. Background: the median of a sub-sampled image (each 8th pixel and row).
2. Threshold: background + 40 grey levels, not below 30. A pixel at the threshold or above it
   is bright. Close small holes (a morphological close of 3 px), so that a dark mark on a
   marked ball does not cut the region into pieces (vision plan, section 7).
3. Regions: connected components (8-connected). Keep a region if its area is between
   pi x (0.6 x ``ball_r_min_px``)^2 and 4 x pi x ``ball_r_max_px``^2. A region that is larger
   than 1.6 x pi x ``ball_r_max_px``^2, or that is not round, can be a club head or two ball
   images that overlap (``merged``).
3a. A region larger than the area limit (``split_large``, detector version 1.2.0): its local
   background is the grey level opening of the image with a square of 2.5 x
   ``ball_r_max_px``. The pixels of the region that are 40 grey levels or more above it (and
   the close of step 2) give pieces; a piece in the area limits is a region (``piece`` true).
   The other pixels of the region (the smooth part: the mat) are background (label 0, the
   background plane of the refinement models them); a piece out of the area limits keeps the
   label of the large region (its pixels are not used). Thus a ball on a tee in front of
   a bright mat (study profile, 0.5 m: the mat is 50 to 160 grey levels, above the threshold)
   is a region. Regions in the area limits do not change.

Steps 1 and 2 are the first steps of the ball finder of the checks
(``flopshot.core.ballfind``) with the same values. Thus the two finders share
``background_level``, ``bright_threshold`` and ``moment_ratio``. The tee watcher
(``flopshot.teewatch.finder``) uses ``bright_threshold`` with its own values; it calculates the
value of ``background_level`` with its own function (``finder.median_int``, issue #300: the
time of a frame), thus a change of ``background_level`` does not change the tee watcher. The
ball finder of the checks smooths the image with a box filter of 5 px before the threshold;
this stage does not (section 7.3 step 2), because a box filter moves the edge of a shaded ball
image.

All thresholds are first values (section 7.3). No I/O, no state. NumPy and OpenCV only.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import cv2
import numpy as np

from flopshot.analysis.detect.interface import DetectContext

# --- First values (vision-design.md section 7.3) ------------------------------------------------

#: Step 1: the background is the median of each Nth pixel of each Nth row.
BACKGROUND_STEP = 8
#: Step 2: a pixel is bright at this many grey levels above the background, and never below
#: ``THRESHOLD_MIN_LEVEL``.
THRESHOLD_ABOVE_BACKGROUND = 40
THRESHOLD_MIN_LEVEL = 30
#: Step 2: the size of the morphological close (px).
CLOSE_PX = 3
#: Step 3: the area limits of a region, relative to the radius range of the context.
REGION_MIN_RADIUS_FACTOR = 0.6
REGION_MAX_AREA_FACTOR = 4.0
#: Step 3: a region larger than this x pi x ``ball_r_max_px``^2 can contain more than one ball
#: image or a club head.
MERGED_AREA_FACTOR = 1.6
#: Step 3: a region is round if the smallest / largest eigenvalue of its second moments is
#: this or more (the value of ``flopshot.core.ballfind``).
ROUND_MIN_MOMENT_RATIO = 0.6
#: Step 3a: the local background of a region that is larger than the area limit is the grey
#: level opening of the image with a square of this x ``ball_r_max_px`` on each side (a ball
#: image does not contain the square, a bright mat does).
LOCAL_BACKGROUND_SQUARE_FACTOR = 2.5


@dataclass(frozen=True, slots=True)
class Region:
    """One bright region (section 7.3 step 3). Image coordinates (px).

    The box has the convention of section 7.2: it contains the outer edges of its pixels.
    """

    #: The centroid of the region pixels.
    x: float
    y: float
    area_px: int
    box_x_min: float
    box_y_min: float
    box_x_max: float
    box_y_max: float
    #: Smallest / largest eigenvalue of the second moments: 1.0 for a disc, 0.0 for a line.
    moment_ratio: float
    #: True if the region can contain more than one ball image or a club head (step 3).
    merged: bool
    #: The label of the region in ``RegionSearch.labels``.
    label: int
    #: True if the region is a piece of a larger region (step 3a).
    piece: bool = False

    @property
    def radius_px(self) -> float:
        """The radius of a disc with the area of the region: ``sqrt(area / pi)``."""
        return math.sqrt(self.area_px / math.pi)


@dataclass(frozen=True, slots=True, eq=False)
class RegionSearch:
    """The result of ``find_regions``."""

    #: The background level of step 1 (grey level).
    background_level: float
    #: The grey level of a bright pixel (step 2). 255 or more: nothing can be bright.
    threshold: int
    #: The kept regions of step 3, largest first.
    regions: tuple[Region, ...]
    #: The number of bright regions before the area limits of step 3.
    bright_regions: int
    #: The label image of the connected components (int32, 0 is the background), or ``None``
    #: if nothing is bright.
    labels: np.ndarray | None

    def mask(self, region: Region) -> np.ndarray:
        """The pixels of ``region`` (bool, the shape of the image)."""
        if self.labels is None:
            raise ValueError("no label image: nothing is bright")
        return self.labels == region.label


def background_level(image: np.ndarray, step: int = BACKGROUND_STEP) -> float:
    """The background level: the median of each ``step``-th pixel of each ``step``-th row.

    The tee watcher calculates the same value with ``finder.median_int`` (issue #300), with
    its step ``finder.TEE_BACKGROUND_STEP``. The two must give the same value: a change here
    needs the same change in ``flopshot.teewatch.finder.find_spots``
    (``tests/test_teewatch_finder.py`` compares them)."""
    return float(np.median(image[::step, ::step]))


def bright_threshold(
    background: float,
    above: float = THRESHOLD_ABOVE_BACKGROUND,
    minimum: float = THRESHOLD_MIN_LEVEL,
) -> int:
    """The grey level of a bright pixel: ``background + above``, not below ``minimum``."""
    return int(max(minimum, background + above))


def moment_ratio(labels: np.ndarray, stat: np.ndarray, label: int) -> float:
    """Smallest / largest eigenvalue of the second central moments of one labelled region.

    ``stat`` is the row of ``cv2.connectedComponentsWithStats`` of the region. 1.0 for a disc
    (the same spread in all directions), 0.0 for a line.
    """
    x, y = int(stat[cv2.CC_STAT_LEFT]), int(stat[cv2.CC_STAT_TOP])
    w, h = int(stat[cv2.CC_STAT_WIDTH]), int(stat[cv2.CC_STAT_HEIGHT])
    region = (labels[y : y + h, x : x + w] == label).astype(np.uint8)
    m = cv2.moments(region, binaryImage=True)
    a, b, c = m["mu20"], m["mu11"], m["mu02"]
    mean = (a + c) / 2.0
    spread = math.hypot((a - c) / 2.0, b)
    largest = mean + spread
    if largest <= 0.0:
        return 0.0
    return max(0.0, mean - spread) / largest


def _split(
    image: np.ndarray, labels: np.ndarray, stat: np.ndarray, label: int, side_px: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Step 3a: the pieces of one region that is larger than the area limit.

    The local background is the grey level opening of the image with a square of ``side_px``
    (the minimum, then the maximum, over the square). It removes each bright object that does
    not contain the square (a ball image) and keeps a large bright area (a mat), also with a
    slope of its grey level. A pixel of the region is bright in step 3a if it is
    ``THRESHOLD_ABOVE_BACKGROUND`` grey levels or more above the local background; the hole
    close of step 2 follows. Each connected part of these pixels is a piece. The other pixels
    of the region are its smooth part.

    Returns the label image of the pieces (from 1; the box of the region), the row of
    ``cv2.connectedComponentsWithStats`` of each piece (row ``k`` is the piece ``k + 1``) and the
    mask of the smooth part (bool, the box of the region).
    """
    x, y = int(stat[cv2.CC_STAT_LEFT]), int(stat[cv2.CC_STAT_TOP])
    w, h = int(stat[cv2.CC_STAT_WIDTH]), int(stat[cv2.CC_STAT_HEIGHT])
    # The opening needs the image around the box: half the square on each side.
    m = side_px // 2 + 1
    ih, iw = image.shape
    x0, y0 = max(0, x - m), max(0, y - m)
    x1, y1 = min(iw, x + w + m), min(ih, y + h + m)
    square = cv2.getStructuringElement(cv2.MORPH_RECT, (side_px, side_px))
    opened = cv2.morphologyEx(
        image[y0:y1, x0:x1], cv2.MORPH_OPEN, square, borderType=cv2.BORDER_REPLICATE
    )
    local = opened[y - y0 : y - y0 + h, x - x0 : x - x0 + w].astype(np.int16)
    region = labels[y : y + h, x : x + w] == label
    above = image[y : y + h, x : x + w].astype(np.int16) - local
    bright = (region & (above >= THRESHOLD_ABOVE_BACKGROUND)).astype(np.uint8)
    bright = cv2.morphologyEx(bright, cv2.MORPH_CLOSE, np.ones((CLOSE_PX, CLOSE_PX), np.uint8))
    bright &= region.astype(np.uint8)
    _, parts, stats, _ = cv2.connectedComponentsWithStats(bright, connectivity=8)
    return parts, stats[1:], region & (bright == 0)


def _region(
    labels: np.ndarray,
    stat: np.ndarray,
    centroid: np.ndarray,
    label: int,
    area_merged: float,
    piece: bool = False,
) -> Region:
    """The ``Region`` of one label. ``stat``: its row of ``cv2.connectedComponentsWithStats``
    (left, top, width, height, area), ``centroid``: its centre (x, y)."""
    ratio = moment_ratio(labels, stat, label)
    x0, y0 = int(stat[cv2.CC_STAT_LEFT]), int(stat[cv2.CC_STAT_TOP])
    w, h = int(stat[cv2.CC_STAT_WIDTH]), int(stat[cv2.CC_STAT_HEIGHT])
    area = int(stat[cv2.CC_STAT_AREA])
    return Region(
        x=float(centroid[0]),
        y=float(centroid[1]),
        area_px=area,
        box_x_min=x0 - 0.5,
        box_y_min=y0 - 0.5,
        box_x_max=x0 + w - 0.5,
        box_y_max=y0 + h - 0.5,
        moment_ratio=ratio,
        merged=bool(area > area_merged or ratio < ROUND_MIN_MOMENT_RATIO),
        label=label,
        piece=piece,
    )


def _piece_stat(
    piece: np.ndarray, x0: int, y0: int, dx: int = 0, dy: int = 0
) -> tuple[np.ndarray, np.ndarray]:
    """The stat row and the centroid (image coordinates) of a piece mask, as
    ``cv2.connectedComponentsWithStats`` gives them. The first pixel of the mask is ``(dx, dy)``
    of a box at ``(x0, y0)`` (the mean is that of the pixels in the box, then ``x0`` is added: the
    last bits depend on this order)."""
    ys, xs = np.nonzero(piece)
    xs, ys = xs + dx, ys + dy
    left, top = int(xs.min()), int(ys.min())
    stat = np.zeros(5, np.int64)
    stat[cv2.CC_STAT_LEFT] = x0 + left
    stat[cv2.CC_STAT_TOP] = y0 + top
    stat[cv2.CC_STAT_WIDTH] = int(xs.max()) - left + 1
    stat[cv2.CC_STAT_HEIGHT] = int(ys.max()) - top + 1
    stat[cv2.CC_STAT_AREA] = xs.size
    return stat, np.array([x0 + xs.mean(), y0 + ys.mean()])


def find_regions(
    image: np.ndarray, context: DetectContext, *, split_large: bool = True
) -> RegionSearch:
    """Steps 1 to 3a of section 7.3: the bright regions with their area, box and centre.

    ``split_large``: step 3a, cut a region that is larger than the area limit at its narrow
    parts (a ball on a tee in front of a bright mat). False: the steps 1 to 3 only (detector
    version 1.1.0 and before).

    Raises ValueError if ``image`` is not a non-empty 2-D uint8 array (the detector examines
    the image first and gives the status ``"no_image"``).
    """
    if not isinstance(image, np.ndarray) or image.dtype != np.uint8 or image.ndim != 2:
        raise ValueError("find_regions needs a 2-D uint8 image")
    if image.size == 0:
        raise ValueError("find_regions needs a non-empty image")
    background = background_level(image)
    threshold = bright_threshold(background)
    if threshold >= 255:
        return RegionSearch(background, threshold, (), 0, None)
    # THRESH_BINARY sets the pixels > thresh: threshold - 1 makes ">= threshold" bright.
    _, mask = cv2.threshold(image, threshold - 1, 1, cv2.THRESH_BINARY)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((CLOSE_PX, CLOSE_PX), np.uint8))
    n, labels, stats, centroids = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if n <= 1:
        return RegionSearch(background, threshold, (), 0, labels)
    area_min = math.pi * (REGION_MIN_RADIUS_FACTOR * context.ball_r_min_px) ** 2
    area_max = REGION_MAX_AREA_FACTOR * math.pi * context.ball_r_max_px**2
    area_merged = MERGED_AREA_FACTOR * math.pi * context.ball_r_max_px**2
    area = stats[1:, cv2.CC_STAT_AREA].astype(np.int64)
    idx = np.flatnonzero((area >= area_min) & (area <= area_max))
    idx = idx[np.argsort(-area[idx], kind="stable")]
    regions = [
        _region(labels, stats[int(i) + 1], centroids[int(i) + 1], int(i) + 1, area_merged)
        for i in idx
    ]
    if split_large:
        # Step 3a. The smooth part of the large region becomes background (label 0: the
        # background plane of the refinement models it). A piece in the area limits gets a new
        # label. The other pieces keep the label of the large region (not a kept region, thus
        # the refinement does not use their pixels).
        side = 2 * math.ceil(0.5 * LOCAL_BACKGROUND_SQUARE_FACTOR * context.ball_r_max_px) + 1
        next_label = n
        pieces: list[Region] = []
        for i in np.flatnonzero(area > area_max):
            label = int(i) + 1
            st = stats[label]
            x0, y0 = int(st[cv2.CC_STAT_LEFT]), int(st[cv2.CC_STAT_TOP])
            parts, part_stats, smooth = _split(image, labels, st, label, side)
            box = labels[y0 : y0 + smooth.shape[0], x0 : x0 + smooth.shape[1]]
            box[smooth] = 0
            for k, ps in enumerate(part_stats, start=1):
                if not area_min <= int(ps[cv2.CC_STAT_AREA]) <= area_max:
                    continue
                # Only the box of the piece (issue #323: the full box of the mat for each speck
                # was most of the time of this step).
                px0, py0 = int(ps[cv2.CC_STAT_LEFT]), int(ps[cv2.CC_STAT_TOP])
                rows = slice(py0, py0 + int(ps[cv2.CC_STAT_HEIGHT]))
                cols = slice(px0, px0 + int(ps[cv2.CC_STAT_WIDTH]))
                piece = parts[rows, cols] == k
                box[rows, cols][piece] = next_label
                stat, centroid = _piece_stat(piece, x0, y0, px0, py0)
                pieces.append(_region(labels, stat, centroid, next_label, area_merged, True))
                next_label += 1
        if pieces:
            regions = sorted([*regions, *pieces], key=lambda r: -r.area_px)
    return RegionSearch(background, threshold, tuple(regions), n - 1, labels)
