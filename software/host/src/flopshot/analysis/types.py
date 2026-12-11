"""The common data types of the analysis (vision-design.md sections 6 to 8).

Task V4-T1 (issue #83) makes this module with the types that the detect step needs: the
constants of section 6.2, ``Circle`` (section 6.4) and the output types of the detector
(section 7.2). Task V4-T2 (issue #84) adds ``Flash`` (section 6.3), ``AnalysisInput`` (section
6.4), ``RadarValues`` (section 8.6, a field of the input) and the output types of the associate
step (section 8.2). The later tasks of Vision 4 add the other types of sections 8 here
(vision-design.md section 12.1).

Conventions (section 6.1): each type is a frozen data class with slots. The image coordinates
are pixels: ``x`` to the right, ``y`` down, (0, 0) at the centre of the top-left pixel
(vision-frames.md section 4.1). A camera is ``"a"`` or ``"b"``. A frame is the index of the
camera trigger in the shot, from 0.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from flopshot.analysis.calibration import (
        CameraCalibration,
        MovementStatus,
        SessionCalibration,
    )
    from flopshot.analysis.settings import AnalysisSettings
    from flopshot.storage.model import Labels, ShotRecord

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


# --- The flashes and the analysis input (sections 6.3 and 6.4) ----------------------------------


@dataclass(frozen=True, slots=True)
class Flash:
    """One flash of a frame (section 6.3). One camera trigger gives the same flashes to the two
    cameras. ``flopshot.analysis.associate.record_flashes`` makes them from a shot record."""

    #: The frame (camera trigger) of the flash.
    frame: int
    #: The flash number: the index of the flash in ``flash_us`` of the frame, from 0.
    #: ``annotations.json`` uses the same number (shot record format, section 5.9).
    flash: int
    #: The start of the flash (controller us), from ``flash_us``.
    start_us: int
    #: The time of the images of this flash: ``start_us + width_us / 2`` (controller us).
    t_us: float
    #: The flash width (us).
    width_us: int


@dataclass(frozen=True, slots=True)
class RadarValues:
    """The club speed and the ball speed from the side radar (section 8.6; task V6-T3 gives the
    method). The associate step uses the ball speed as a hint (section 8.2 step 5)."""

    club_speed_mps: float | None = None
    club_speed_sigma_mps: float | None = None
    ball_speed_mps: float | None = None
    ball_speed_sigma_mps: float | None = None


@dataclass(frozen=True, slots=True, eq=False)
class AnalysisInput:
    """The input of the analysis of one record (section 6.4). The three places of section 4.2
    give the same input type."""

    #: The record (``flopshot.storage.model``), with the images loaded.
    record: ShotRecord
    #: The record folder. ``None`` for a live record that the storage writer did not complete
    #: yet: the analysis does not read from it then.
    record_dir: Path | None
    #: The labels of the record (``labels.json``): ``ball`` (for the spin) and ``club``.
    labels: Labels
    camera_calibration: CameraCalibration | None = None
    session_calibration: SessionCalibration | None = None
    #: The movement status of the record (section 6.7). Default: ``"not_run"``.
    movement: MovementStatus = field(default_factory=lambda: _movement_not_run())
    #: The club speed and the ball speed from the side radar (task V6-T3), section 8.6.
    radar: RadarValues | None = None
    #: The sound delay from the ball to the microphone (us).
    sound_delay_us: float | None = None
    #: The tee zones of the tee watcher (camera to ``Circle``), if the session has them. A hint.
    tee_zones: Mapping[Camera, Circle] = field(default_factory=dict)
    #: The thresholds of the analysis and their version. Default: the first values.
    settings: AnalysisSettings = field(default_factory=lambda: _first_settings())


def _movement_not_run() -> MovementStatus:
    from flopshot.analysis.calibration import MovementStatus

    return MovementStatus("not_run")


def _first_settings() -> AnalysisSettings:
    from flopshot.analysis.settings import AnalysisSettings

    return AnalysisSettings()


# --- The output of the associate step (section 8.2) ---------------------------------------------


@dataclass(frozen=True, slots=True)
class BallImage:
    """One ball observation with its place in the shot (section 8.2)."""

    obs: BallObservation
    #: True for the ball before the impact. It does not move and gets the light of each flash
    #: before the impact. It has no flash number. ``annotations.json`` uses the same name.
    at_rest: bool
    #: The flash number (section 6.3). ``None`` if ``at_rest`` is true.
    flash: int | None
    #: The time of the image (``Flash.t_us``, controller us). ``None`` if ``at_rest`` is true.
    t_us: float | None


@dataclass(frozen=True, slots=True)
class StereoPair:
    """The images of one flash in the two cameras (section 8.2)."""

    frame: int
    flash: int
    #: The time of the images (controller us).
    t_us: float
    a: BallImage
    b: BallImage
    #: The distance of the centre in camera B from the epipolar line of the centre in camera A
    #: (px of camera B; undistorted, with the sphere correction).
    epipolar_px: float


@dataclass(frozen=True, slots=True)
class ClubImage:
    """One club observation with its flash (section 8.2)."""

    obs: ClubObservation
    #: The flash number, or ``None`` if the step cannot tell it.
    flash: int | None
    #: The time of the image (controller us), or ``None``.
    t_us: float | None


@dataclass(frozen=True, slots=True, eq=False)
class Association:
    """The output of the associate step (section 8.2).

    The benchmark reads ``at_rest`` and ``moving`` (``flopshot.benchmark.interface``).
    """

    #: All the flashes of the record.
    flashes: tuple[Flash, ...]
    #: The ball before the impact in each camera (``None``: not found).
    at_rest: Mapping[Camera, BallImage | None]
    #: The approximate number of flashes before the impact (``k`` in section 5). ``None`` if
    #: not known.
    flashes_at_rest: int | None
    #: The images of the ball that moves, in the sequence of the flashes, for each camera.
    moving: Mapping[Camera, tuple[BallImage, ...]]
    #: The flashes with an image in the two cameras that pass the epipolar check.
    pairs: tuple[StereoPair, ...]
    #: The club head images of each camera.
    club: Mapping[Camera, tuple[ClubImage, ...]]
    #: The ball observations that the step did not use (the review queue can show them).
    rejected: tuple[BallObservation, ...]
    #: True if two assignments of the flash numbers were almost equally good (step 5), or if
    #: the evidence does not fix the flash numbers (``reasons``).
    ambiguous: bool
    #: Why ``ambiguous`` is set: short codes (``rival``, ``no-line``, ``no-launch``,
    #: ``launch-at-flash``, ``unused-on-path``, ``search-limit``, ``hint-conflict``). Empty if
    #: not ambiguous.
    reasons: tuple[str, ...] = ()
    #: The range ``(lo, hi)`` of the number of flashes before the impact that the evidence
    #: permits (``lo <= flashes_at_rest <= hi``). ``lo == hi`` if the count is exact; a wider
    #: range if the brightness ratio is not near an integer, if the ball at rest is saturated
    #: (no upper limit: ``hi`` is the largest possible count), or if the two cameras do not
    #: agree. ``None`` if ``flashes_at_rest`` is ``None``.
    flashes_at_rest_range: tuple[int, int] | None = None
