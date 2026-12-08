"""Focus measure for the setup preview (design 10.2, issue #36). No Qt in this module.

The focus value is the variance of the Laplacian of a region in the centre of the image. A
sharper image has stronger edges, thus a larger value. The value depends on the scene and
the light, so it only compares images of the same scene: turn the lens until the value is
at its maximum.
"""

from __future__ import annotations

import cv2
import numpy as np

# The centre region: this part of the width and of the height of the image.
DEFAULT_FRACTION = 0.25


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
    """Variance of the Laplacian of the centre region of ``image``. Larger is sharper.

    Returns 0.0 for an image that is too small (less than 3 x 3 pixels).
    """
    region = centre_region(to_gray(image), fraction)
    if region.shape[0] < 3 or region.shape[1] < 3:
        return 0.0
    lap = cv2.Laplacian(region, cv2.CV_32F, ksize=1)
    _mean, std = cv2.meanStdDev(lap)
    return float(std[0, 0]) ** 2


class BestFocus:
    """The largest focus value since the last reset ("best so far" marker)."""

    def __init__(self) -> None:
        self.best: float | None = None

    def add(self, value: float) -> float:
        """Record ``value``. Returns the best value so far."""
        if self.best is None or value > self.best:
            self.best = value
        return self.best

    def reset(self) -> None:
        self.best = None
