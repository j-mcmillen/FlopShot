"""The common data types of the analysis (vision-design.md sections 6 and 7.2).

Task V4-T1 (issue #83) makes this module with the types that the detect step needs: the
constants of section 6.2, ``Circle`` (section 6.4) and the output types of the detector
(section 7.2). The later tasks of Vision 4 add the other types of sections 6 to 8 here
(vision-design.md section 12.1).

Conventions (section 6.1): each type is a frozen data class with slots. The image coordinates
are pixels: ``x`` to the right, ``y`` down, (0, 0) at the centre of the top-left pixel
(vision-frames.md section 4.1). A camera is ``"a"`` or ``"b"``. A frame is the index of the
camera trigger in the shot, from 0.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

# --- Constants (vision-design.md section 6.2) ---------------------------------------------------

#: The radius of a golf ball (diameter 42.67 mm).
BALL_RADIUS_M = 0.021335
#: The nominal focal length: 4 mm lens, 3 micrometre pixels. The camera calibration gives the
#: real value.
FOCAL_NOMINAL_PX = 1333.3
#: The nominal image size.
IMAGE_WIDTH_PX = 1280
IMAGE_HEIGHT_PX = 800
#: The acceleration of gravity.
GRAVITY_MPS2 = 9.81
#: The permitted distance from the unit to the reference point (owner decision, 8 December
#: 2026; section 9.9).
DISTANCE_MIN_M = 0.5
DISTANCE_MAX_M = 0.7

Camera = Literal["a", "b"]
CAMERAS: tuple[Camera, Camera] = ("a", "b")

#: The status of one call of a detector (section 7.2).
DetectStatus = Literal["ok", "no_image", "dark"]


@dataclass(frozen=True, slots=True)
class Circle:
    """A circle in image coordinates, in pixels (section 6.4). For example a tee zone."""

    x: float
    y: float
    r: float


@dataclass(frozen=True, slots=True)
class BallObservation:
    """One image of a ball in one frame (section 7.2).

    ``x``, ``y``, ``r`` and ``confidence`` have the geometry of the ball circle of
    ``annotations.json`` (shot record format, section 5.9).
    """

    camera: Camera
    frame: int
    #: The centre of the circle, in image coordinates (px).
    x: float
    y: float
    #: The radius of the circle (px).
    r: float
    #: The confidence of the detector that this is one image of a ball (0 to 1).
    confidence: float
    #: The standard uncertainty of ``x`` and of ``y``, from the residuals of the circle fit (px).
    centre_sigma_px: float
    #: The standard uncertainty of ``r`` (px).
    r_sigma_px: float
    #: The mean grey level inside the circle.
    brightness: float
    #: The part of the pixels inside the circle with the level 255 (0 to 1).
    saturated_fraction: float
    #: The angle of the edge that the circle fit used (degrees). 360 for a full edge.
    arc_deg: float
    #: True if the region is larger than one ball image and can contain two ball images
    #: that overlap.
    merged: bool
    #: True if the circle comes from the shading refinement (section 7.3, step 6a). False: the
    #: circle of the edge fit only; its uncertainty then contains the bias of the side light.
    #: A detector without a refinement gives False.
    refined: bool = False


@dataclass(frozen=True, slots=True)
class ClubObservation:
    """One image of the club head in one frame (section 7.2).

    Box convention: the box contains the outer edges of its pixels. Pixel columns ``i_min`` to
    ``i_max`` give ``box_x_min = i_min - 0.5`` and ``box_x_max = i_max + 0.5``; the rows give
    ``box_y_min`` and ``box_y_max`` in the same way.
    """

    camera: Camera
    frame: int
    #: The club point: the centre of the region of the club head (px).
    x: float
    y: float
    box_x_min: float
    box_y_min: float
    box_x_max: float
    box_y_max: float
    confidence: float


@dataclass(frozen=True, slots=True)
class FrameDetections:
    """The result of one call of a detector (section 7.2)."""

    camera: Camera
    frame: int
    #: ``"ok"``, ``"no_image"`` (the frame is missing or has an error) or ``"dark"`` (no
    #: region above the threshold).
    status: DetectStatus
    #: All the ball images that the detector found, in no specified sequence.
    balls: tuple[BallObservation, ...]
    #: All the club head images.
    clubs: tuple[ClubObservation, ...]
    #: The background level that the detector used (grey level).
    background_level: float
    detector: str
    detector_version: str
