"""The sharpness of one camera for the focus step (issue #528; software/docs/calibration.md
section 5.6). No thread, no camera and no window.

``FocusMeter.add`` measures one picture. With the calibration board in the picture the value is
the sharpness of its corners (``Detection.sharpness`` x 1000): the slope of the edges divided by
their contrast, thus the light does not change it. Without the board it is the focus value of the
centre of the picture (``flopshot.cameras.focus``), which changes with the light and the scene. The
two values are not comparable. In weak light the board is found in some pictures only, and the
source then changes from picture to picture. Thus each source has its own last values, its own best
value and its own trend, and a value is compared only with values of the same source.

The value is the median of the last ``SMOOTH`` pictures. ``trend`` compares it with the last value
that was clearly different (``STEP``, a part of the value): a slow turn of the lens thus also
gives "better" or "worse". It becomes "same" after ``SAME_AFTER`` pictures without a change.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from statistics import median
from typing import Literal

import cv2
import numpy as np

from flopshot.calibration.board import BoardSpec
from flopshot.calibration.detect import detect_board
from flopshot.calibration.flash_pictures import board_view
from flopshot.cameras.focus import focus_value

Source = Literal["board", "centre"]
Trend = Literal["better", "worse", "same"]

SMOOTH = 3
STEP = 0.02
SAME_AFTER = 12
#: The board gives the value if this many of its corners are found.
MIN_CORNERS = 6
#: The brightness of the picture for the display: its bright parts get this level.
VIEW_LEVEL = 220.0
VIEW_GAIN_MAX = 12.0


@dataclass(frozen=True, slots=True, eq=False)
class FocusReading:
    source: Source
    value: float
    best: float
    trend: Trend
    view: np.ndarray

    @property
    def part_of_best(self) -> float:
        return self.value / self.best if self.best > 0 else 0.0


@dataclass(slots=True)
class _Scale:
    recent: deque[float]
    best: float = 0.0
    reference: float | None = None
    trend: Trend = "same"
    unchanged: int = 0

    def add(self, value: float) -> float:
        self.recent.append(value)
        level = float(median(self.recent))
        self.best = max(self.best, level)
        if self.reference is None:
            self.reference = level
        elif abs(level - self.reference) > STEP * max(abs(self.reference), 1e-9):
            self.trend = "better" if level > self.reference else "worse"
            self.reference, self.unchanged = level, 0
        else:
            self.unchanged += 1
            if self.unchanged >= SAME_AFTER:
                self.trend = "same"
        return level


def display_gain(image: np.ndarray) -> float:
    """The gain that gives the bright parts of the picture ``VIEW_LEVEL``."""
    top = float(np.percentile(image[::4, ::4], 99.5))
    return min(VIEW_GAIN_MAX, max(1.0, VIEW_LEVEL / max(top, 1.0)))


class FocusMeter:
    """The focus of one camera (module text)."""

    def __init__(self, board: BoardSpec) -> None:
        self.board = board
        self._scales: dict[str, _Scale] = {}
        self._source: Source | None = None

    def add(self, image: np.ndarray) -> FocusReading:
        det = detect_board(image, self.board)
        source: Source = "centre"
        if det.count >= MIN_CORNERS and math.isfinite(det.sharpness):
            source, raw = "board", det.sharpness * 1000.0
        else:
            raw = focus_value(image)
        scale = self._scales.setdefault(source, _Scale(deque(maxlen=SMOOTH)))
        if source != self._source:  # an old word would look like a comparison with the other source
            self._source = source
            scale.trend, scale.unchanged = "same", 0
        value = scale.add(raw)
        bright = cv2.convertScaleAbs(image, alpha=display_gain(image))
        view = board_view(bright, det if det.count else None)
        return FocusReading(source, value, scale.best, scale.trend, view)


__all__ = ["FocusMeter", "FocusReading", "display_gain"]
