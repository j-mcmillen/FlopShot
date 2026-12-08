"""Find the images of the ball in one camera frame (first, simple method).

capture-app-design.md section 13: "at least 2 bright round objects at different positions".
The strobe shows the ball once for each flash, so a moving ball gives one bright round object
for each flash. A ball that does not move gives one position only.

Method:
1. Estimate the background level (median of a sub-sampled image).
2. Smooth the image with a small box filter (removes single-pixel noise).
3. Threshold at background + BALL_THRESHOLD_ABOVE_BACKGROUND (and not below BALL_MIN_LEVEL).
4. Connected components (8-connected) with their area and bounding box.
5. Keep the blobs with a ball-like area and a round shape (bounding-box aspect and fill).
6. For the kept blobs only (largest first): the second moments of the blob must be almost
   equal in all directions (eigenvalue ratio). This also finds an ellipse at 45 degrees, which
   has a square bounding box.
7. Merge blob centres that are closer than BALL_MIN_SEPARATION_PX: they are one position.

Known limit (owner decision, capture-app-design.md section 13): the method counts bright round
objects. It cannot tell the images of a moving ball from objects that do not move (a second
ball, a lamp). Slow balls (overlapping images) and a frame that is more than half bright give
no positions.

All thresholds are FIRST VALUES. Milestone 5 tunes them with real images of real shots.
No I/O, no threads. Pure numpy and OpenCV.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

import cv2
import numpy as np

# --- Tuning constants (FIRST VALUES: milestone 5 tunes them with real shot images) -------------

# Smoothing box size in pixels, before the threshold. Removes single-pixel sensor noise.
BALL_BLUR_PX = 5
# Step of the sub-sampling for the background estimate (median of every Nth pixel and row).
BALL_BACKGROUND_STEP = 8
# A pixel is "bright" when it is this many grey levels above the background median.
BALL_THRESHOLD_ABOVE_BACKGROUND = 40
# A pixel is never "bright" below this grey level, also with a very dark background.
BALL_MIN_LEVEL = 30
# Area of one ball image in pixels (after the threshold). The ball (43 mm) is approximately
# 30 px to 40 px wide in the example images; the range is wide until real images exist.
BALL_MIN_AREA_PX = 30
BALL_MAX_AREA_PX = 20_000
# Roundness: short side / long side of the bounding box. A disc gives 1.0, a club face
# seen from the side gives much less.
BALL_MIN_ASPECT = 0.7
# Roundness: blob area / bounding-box area. A disc gives pi/4 = 0.785, a filled square 1.0,
# a ring or a diagonal line much less.
BALL_MIN_FILL = 0.6
BALL_MAX_FILL = 0.9
# Roundness: smallest / largest eigenvalue of the second moments of the blob region. A disc
# gives 1.0, a 2:1 ellipse 0.25 at all angles. Applied to the blobs that pass the limits above.
BALL_MIN_MOMENT_RATIO = 0.6
# Two separate blobs with centres closer than this are one position. This merges only small
# pieces near the same centre (for example a bright dot in a bright ring). It does not merge the
# pieces of one ball image that a dark mark cuts: those centres are more than 10 px apart.
# The images of a ball that does not move overlap: they are one blob, thus one position, without
# this rule.
BALL_MIN_SEPARATION_PX = 10.0
# More positions than this is not a ball: the firmware gives a maximum of 16 flashes for each
# shot (strobe rules), so more round objects come from the scene (lamps, reflections, noise).
BALL_MAX_POSITIONS = 16


@dataclass(frozen=True, slots=True)
class BallFindResult:
    """Result for one image."""

    # Distinct centres (x, y) of the round blobs, largest blob first. A maximum of
    # BALL_MAX_POSITIONS + 1 entries: the search stops there.
    positions: tuple[tuple[float, float], ...]
    bright_blobs: int  # all bright connected regions, round or not (diagnostics)
    # The regions that pass the area and bounding-box limits (diagnostics). The moment test is
    # applied after this count, and only until the search stops.
    round_blobs: int
    threshold: int  # grey level used

    @property
    def count(self) -> int:
        return len(self.positions)


def decode_image(data: np.ndarray | bytes | bytearray | memoryview) -> np.ndarray | None:
    """A 2-D uint8 image from an array or from JPEG (or PNG) bytes. ``None`` if not possible.

    A 3-channel array (BGR) is changed to grey. Other dtypes or shapes give ``None``.
    """
    if isinstance(data, (bytes, bytearray, memoryview)):
        buf = np.frombuffer(data, dtype=np.uint8)
        if buf.size == 0:
            return None
        img = cv2.imdecode(buf, cv2.IMREAD_GRAYSCALE)
        if img is None:
            return None
        return img
    if not isinstance(data, np.ndarray) or data.dtype != np.uint8 or data.size == 0:
        return None
    if data.ndim == 2:
        return data
    if data.ndim == 3 and data.shape[2] == 3:
        return cv2.cvtColor(data, cv2.COLOR_BGR2GRAY)
    if data.ndim == 3 and data.shape[2] == 1:
        return data[:, :, 0]
    return None


def _distinct(points: Iterable[tuple[float, float]]) -> list[tuple[float, float]]:
    """Greedy merge: keep a point only if it is far enough from all kept points.

    Stops after BALL_MAX_POSITIONS + 1 points: more is "too many" in all cases, and the stop
    keeps the time short for an image of noise. ``points`` can be lazy: the points after the
    stop are not made.
    """
    kept: list[tuple[float, float]] = []
    for p in points:
        if all(math.dist(p, k) >= BALL_MIN_SEPARATION_PX for k in kept):
            kept.append(p)
            if len(kept) > BALL_MAX_POSITIONS:
                break
    return kept


def find_balls(image: np.ndarray) -> BallFindResult:
    """Find the bright round objects in a 2-D uint8 image.

    Raises ValueError if ``image`` is not a non-empty 2-D uint8 array.
    """
    if image.dtype != np.uint8 or image.ndim != 2 or image.size == 0:
        raise ValueError("find_balls needs a non-empty 2-D uint8 image")
    background = float(np.median(image[::BALL_BACKGROUND_STEP, ::BALL_BACKGROUND_STEP]))
    threshold = int(max(BALL_MIN_LEVEL, background + BALL_THRESHOLD_ABOVE_BACKGROUND))
    if threshold >= 255:
        # Nothing can be brighter than the threshold (a white image).
        return BallFindResult((), 0, 0, 255)
    smooth = cv2.blur(image, (BALL_BLUR_PX, BALL_BLUR_PX))
    # THRESH_BINARY sets pixels > thresh; use threshold - 1 so that ">= threshold" is bright.
    _, mask = cv2.threshold(smooth, threshold - 1, 255, cv2.THRESH_BINARY)
    n, labels, stats, centroids = cv2.connectedComponentsWithStats(mask, connectivity=8)
    # Vectorised filter: an image of noise can give very many regions. Row 0 is the background.
    area = stats[1:, cv2.CC_STAT_AREA].astype(np.int64)
    w = stats[1:, cv2.CC_STAT_WIDTH].astype(np.float64)
    h = stats[1:, cv2.CC_STAT_HEIGHT].astype(np.float64)
    aspect = np.minimum(w, h) / np.maximum(w, h)
    fill = area / (w * h)
    keep = (
        (area >= BALL_MIN_AREA_PX)
        & (area <= BALL_MAX_AREA_PX)
        & (aspect >= BALL_MIN_ASPECT)
        & (fill >= BALL_MIN_FILL)
        & (fill <= BALL_MAX_FILL)
    )
    idx = np.flatnonzero(keep)
    # Largest first, so the merge keeps the main blob of a position.
    idx = idx[np.argsort(-area[idx], kind="stable")]

    def round_points() -> Iterator[tuple[float, float]]:
        for i in idx:
            if _moment_ratio(labels, stats[i + 1], i + 1) >= BALL_MIN_MOMENT_RATIO:
                yield (float(centroids[i + 1, 0]), float(centroids[i + 1, 1]))

    return BallFindResult(tuple(_distinct(round_points())), n - 1, len(idx), threshold)


def _moment_ratio(labels: np.ndarray, stat: np.ndarray, label: int) -> float:
    """Smallest / largest eigenvalue of the second central moments of one labelled region.

    1.0 for a disc (the same spread in all directions), 0.0 for a line.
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
