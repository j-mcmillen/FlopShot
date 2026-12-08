"""Focus measure for the setup preview (design 10.2, issue #36). No Qt in this module.

The focus value is the Tenengrad value of a region in the centre of the image: the mean of
the squared gradient (5 x 5 Sobel), in (grey levels per pixel) squared. A sharper image has
stronger edges, thus a larger value. The 5 x 5 Sobel smooths the camera noise: a variance
of the Laplacian (3 x 3) is mostly noise unless the image is nearly in focus (review of
milestone 4, scripts focus_study.py and focus_alt.py: the step from 2 px to 3 px of blur is
72 times the frame-to-frame spread with Tenengrad, 0.6 times with the Laplacian).

The value depends on the scene and the light, so it only compares images of the same scene:
turn the lens until the value is at its maximum. The "best" value is the largest median of 5
frames in a row, so that one noisy frame does not set it.
"""

from __future__ import annotations

from collections import deque
from statistics import median

import cv2
import numpy as np

# The centre region: this part of the width and of the height of the image.
DEFAULT_FRACTION = 0.25
# The 5 x 5 Sobel kernel gives 128 for a ramp of 1 grey level per pixel.
SOBEL5_GAIN = 128.0
# The "best" value is the largest median of this number of frames in a row.
BEST_MEDIAN_FRAMES = 5


def centre_region(image: np.ndarray, fraction: float = DEFAULT_FRACTION) -> np.ndarray:
    """The centre part of ``image`` (a view, no copy). At least 3 x 3 pixels if possible."""
    if not 0.0 < fraction <= 1.0:
        raise ValueError(f"fraction must be more than 0 and 1 or less, not {fraction}")
    height, width = image.shape[:2]
    h = min(height, max(3, round(height * fraction)))
    w = min(width, max(3, round(width * fraction)))
    top = (height - h) // 2
    left = (width - w) // 2
    return image[top : top + h, left : left + w]


def to_gray(image: np.ndarray) -> np.ndarray:
    """A 2-D uint8 image. Colour images (BGR or BGRA, as OpenCV gives them) become grey."""
    if image.ndim == 2:
        gray = image
    elif image.ndim == 3 and image.shape[2] == 3:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    elif image.ndim == 3 and image.shape[2] == 4:
        gray = cv2.cvtColor(image, cv2.COLOR_BGRA2GRAY)
    elif image.ndim == 3 and image.shape[2] == 1:
        gray = image[:, :, 0]
    else:
        raise ValueError(f"not an image: shape {image.shape}")
    if gray.dtype != np.uint8:
        raise ValueError(f"the image must be uint8, not {gray.dtype}")
    return gray


def focus_value(image: np.ndarray, fraction: float = DEFAULT_FRACTION) -> float:
    """Tenengrad value (5 x 5 Sobel) of the centre region of ``image``. Larger is sharper.

    Returns 0.0 for an image that is too small (less than 5 x 5 pixels).
    """
    region = centre_region(to_gray(image), fraction)
    if region.shape[0] < 5 or region.shape[1] < 5:
        return 0.0
    data = region.astype(np.float32)
    gx = cv2.Sobel(data, cv2.CV_32F, 1, 0, ksize=5)
    gy = cv2.Sobel(data, cv2.CV_32F, 0, 1, ksize=5)
    return float(np.mean(gx * gx + gy * gy)) / (SOBEL5_GAIN * SOBEL5_GAIN)


class BestFocus:
    """The best focus value since the last reset ("best so far" marker): the largest median
    of ``frames`` values in a row (fewer at the start)."""

    def __init__(self, frames: int = BEST_MEDIAN_FRAMES) -> None:
        self.best: float | None = None
        self._recent: deque[float] = deque(maxlen=max(1, frames))

    def add(self, value: float) -> float:
        """Record ``value``. Returns the best value so far."""
        self._recent.append(value)
        level = float(median(self._recent))
        if self.best is None or level > self.best:
            self.best = level
        return self.best

    def reset(self) -> None:
        self.best = None
        self._recent.clear()
