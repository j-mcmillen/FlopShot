"""The region stage of the first detector (vision-design.md section 7.3, steps 1 to 3).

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

Steps 1 and 2 are the first steps of the ball finder of the checks
(``flopshot.core.ballfind``) with the same values, and the tee watcher
(``flopshot.teewatch.finder``) uses the same functions with its own values. Thus the three
finders share ``background_level``, ``bright_threshold`` and ``moment_ratio``. The ball finder
of the checks smooths the image with a box filter of 5 px before the threshold; this stage does
not (section 7.3 step 2), because a box filter moves the edge of a shaded ball image.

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
    """The background level: the median of each ``step``-th pixel of each ``step``-th row."""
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


def find_regions(image: np.ndarray, context: DetectContext) -> RegionSearch:
    """Steps 1 to 3 of section 7.3: the bright regions with their area, box and centre.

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
    regions: list[Region] = []
    for i in idx:
        label = int(i) + 1
        st = stats[label]
        ratio = moment_ratio(labels, st, label)
        x0, y0 = int(st[cv2.CC_STAT_LEFT]), int(st[cv2.CC_STAT_TOP])
        w, h = int(st[cv2.CC_STAT_WIDTH]), int(st[cv2.CC_STAT_HEIGHT])
        regions.append(
            Region(
                x=float(centroids[label, 0]),
                y=float(centroids[label, 1]),
                area_px=int(st[cv2.CC_STAT_AREA]),
                box_x_min=x0 - 0.5,
                box_y_min=y0 - 0.5,
                box_x_max=x0 + w - 0.5,
                box_y_max=y0 + h - 0.5,
                moment_ratio=ratio,
                merged=bool(st[cv2.CC_STAT_AREA] > area_merged or ratio < ROUND_MIN_MOMENT_RATIO),
                label=label,
            )
        )
    return RegionSearch(background, threshold, tuple(regions), n - 1, labels)
