"""The detector interface (vision-design.md section 7.1).

One frame goes in, a list of ball observations and club observations comes out (vision plan,
section 4.6). The first detector (``classic``, section 7.3) and the later detectors (a trained
detector of Vision 11, the image label detector of section 7.4) obey the same interface.

Rules for each detector (section 7.1):

- ``image`` is a NumPy array of shape (height, width), type ``uint8``, grey levels 0 to 255, as
  the camera sent it. A JPEG frame is decoded first. The detector does not change the array.
- The detector uses only the image and the context. It does not read files, it does not know
  the flash of an image, and it keeps no data from one call to the next call. Exception: a
  trained detector loads its model one time.
- The detector does not raise an exception for a bad image. It gives an empty list and a
  status.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

import numpy as np

from flopshot.analysis.calibration import CameraModel
from flopshot.analysis.types import Camera, Circle, FrameDetections


@dataclass(frozen=True, slots=True)
class DetectContext:
    """What a detector knows about one frame, in addition to the image (section 7.1)."""

    camera: Camera
    frame: int
    #: The number of flashes in the exposure of this frame.
    flash_count: int
    #: The range of the radius of a ball image (px), from the session calibration
    #: (section 11.2; ``flopshot.analysis.calibration.ball_radius_range_px``).
    ball_r_min_px: float
    ball_r_max_px: float
    #: The tee zone of this camera, if known. A hint only.
    tee_zone: Circle | None = None
    #: The lens of this camera from the camera calibration (section 6.5), if known. The first
    #: detector uses it for the image of the ball (section 7.3 step 6a). Without a camera
    #: calibration the pipeline gives the default lens (``default_lens``, section 11.4).
    #: ``None`` (a caller that is not the pipeline): the nominal lens. An addition of task
    #: V4-T1 to the table of section 7.1.
    camera_model: CameraModel | None = None
    #: Only for a frame of a stream window (free-running cameras, one short flash for each image of
    #: a moving ball): the number of all its flashes (ball flashes and club flashes), 1 or more. The
    #: first detector then also looks for dim ball images (section 7.3 step 14, issue #562). 0: a
    #: different frame, without this step.
    stream_flashes: int = 0

    def __post_init__(self) -> None:
        lo, hi = self.ball_r_min_px, self.ball_r_max_px
        if not (math.isfinite(lo) and math.isfinite(hi) and 0.0 < lo <= hi):
            raise ValueError("the ball radius range must be 0 < ball_r_min_px <= ball_r_max_px")
        if self.flash_count < 0 or self.stream_flashes < 0:
            raise ValueError("flash_count and stream_flashes must be 0 or more")


@runtime_checkable
class Detector(Protocol):
    """A detector of ball images and club head images (section 7.1)."""

    #: For example ``"classic"``. The analysis result records the name and the version.
    name: str
    #: For example ``"1.0.0"``.
    version: str

    def detect(self, image: np.ndarray, context: DetectContext) -> FrameDetections: ...
