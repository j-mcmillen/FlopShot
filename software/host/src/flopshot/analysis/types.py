"""The common data types of the analysis (vision-design.md sections 6 to 8).

Task V4-T1 (issue #83) makes this module with the types that the detect step needs: the
constants of section 6.2, ``Circle`` (section 6.4) and the output types of the detector
(section 7.2). Task V4-T2 (issue #84) adds ``Flash`` (section 6.3), ``AnalysisInput`` (section
6.4), ``RadarValues`` (section 8.6, a field of the input) and the output types of the associate
step (section 8.2). Task V4-T3 (issue #85) adds the output types of the position step
(section 8.3): ``BallPosition``, ``BallAtRest``, ``BallPositions`` and ``PositionFailure``. The
later tasks of Vision 4 add the other types of sections 8 here (vision-design.md section 12.1).

Conventions (section 6.1): each type is a frozen data class with slots. The image coordinates
are pixels: ``x`` to the right, ``y`` down, (0, 0) at the centre of the top-left pixel
(vision-frames.md section 4.1). A camera is ``"a"`` or ``"b"``. A frame is the index of the
camera trigger in the shot, from 0.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import numpy as np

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


# --- The output of the position step (section 8.3) ----------------------------------------------

#: The method of a ball position (section 8.3): two cameras, or one camera with the depth from
#: the radius of the ball image. These are also the values of ``method`` in ``analysis.json``.
PositionMethod = Literal["stereo", "radius"]

#: Why the position step gives no position for a ball image or a pair (section 8.3, cases that
#: fail). ``non_finite``: a value of the observation is not a finite number, the radius is not
#: positive, or an uncertainty is negative. ``parallel``: the two lines of sight are almost
#: parallel (the depth is not defined). ``behind_camera``: the lines of sight meet behind a
#: camera, or the position is not in front of a camera. ``reprojection``: the reprojection
#: chi-square of a stereo position is more than ``AnalysisSettings.reprojection_chi2_max``, or
#: its RMS reprojection error is more than ``AnalysisSettings.reprojection_max_px``.
#: ``no_pose``: an image of camera B without a usable position of camera B in the unit frame
#: (no camera calibration for the two cameras, or a pose that is not valid). Added by the
#: review of task V4-T3: ``no_lens``: the camera has no usable lens (an image size that is not
#: positive, and no calibration of the camera). ``outside_image``: the circle cannot be a ball
#: image of the camera (its centre is outside the image by more than its radius, or its radius
#: is more than half the image height). ``large_sigma``: the reported uncertainty is more than
#: the radius of the circle (the image tells nothing about the position). ``out_of_range``:
#: the position is not between ``position_distance_min_m`` and ``position_distance_max_m``
#: from camera A. ``no_flash``: a moving image without a flash number or a time. ``duplicate``:
#: a second image or pair of a flash that already has a position (section 8.3 step 5).
PositionFailureReason = Literal[
    "non_finite",
    "parallel",
    "behind_camera",
    "reprojection",
    "no_pose",
    "no_lens",
    "outside_image",
    "large_sigma",
    "out_of_range",
    "no_flash",
    "duplicate",
]


@dataclass(frozen=True, slots=True, eq=False)
class BallPosition:
    """The centre of the ball at one flash (section 8.3).

    The fields after ``reprojection_px`` are additions of task V4-T3: the residuals that the
    quality step reads, and the images that the position uses.
    """

    #: The flash number (section 6.3).
    flash: int | None
    #: The time of the position (controller us).
    t_us: float | None
    #: The centre of the ball in the unit frame (m).
    p_unit_m: np.ndarray
    #: The covariance of ``p_unit_m`` (m^2).
    p_unit_cov: np.ndarray
    #: ``"stereo"`` or ``"radius"``.
    method: PositionMethod
    #: The RMS reprojection error of a stereo position (px): the root of the mean of the
    #: squared distances between the observed centre and the centre of the circle that the
    #: position gives, over the two cameras. ``None`` for the method ``"radius"`` (the position
    #: agrees with its one circle by construction).
    reprojection_px: float | None
    #: The frame (camera trigger) of the images.
    frame: int = 0
    #: The ball images of the position, for each camera that it uses.
    images: Mapping[Camera, BallImage] = field(default_factory=dict)
    #: The sum of the squared normalised centre residuals (x and y of each camera, divided by
    #: the uncertainty of section 8.3 step 4). A chi-square with 1 degree of freedom for a
    #: stereo position. ``None`` for the method ``"radius"``.
    reprojection_chi2: float | None = None
    #: The radius of each image less the radius that the position gives (px). The stereo
    #: position does not use the radius, thus this is a free check of the consistency of the
    #: radius with the distance. Empty for the method ``"radius"`` (zero by construction).
    radius_residual_px: Mapping[Camera, float] = field(default_factory=dict)
    #: The sum over the cameras of (``radius_residual_px`` / uncertainty of the radius)^2.
    #: ``None`` for the method ``"radius"``.
    radius_chi2: float | None = None
    #: True if ``radius_chi2`` is more than ``AnalysisSettings.radius_chi2_max``: the radii of
    #: the two images contradict the distance of the stereo position (for example a wrong pair
    #: with a small reprojection error, or a saturated ball image). A marker for the quality
    #: step; the step keeps the position. Always false for the method ``"radius"``. Added by the
    #: review of task V4-T3.
    radius_contradiction: bool = False

    @property
    def uncertainty_m(self) -> float:
        """The square root of the largest eigenvalue of ``p_unit_cov`` (m)."""
        return _largest_sigma(self.p_unit_cov)


@dataclass(frozen=True, slots=True)
class PositionFailure:
    """A ball image or a pair without a position (section 8.3, cases that fail)."""

    frame: int
    #: The flash number. ``None`` for the ball at rest.
    flash: int | None
    #: The cameras of the images: ``("a", "b")`` for a pair.
    cameras: tuple[Camera, ...]
    reason: PositionFailureReason


@dataclass(frozen=True, slots=True, eq=False)
class BallAtRest:
    """The ball before the impact (section 8.3). ``analysis.json`` keeps it in the object
    ``ball_at_rest`` (section 8.9).

    With the status ``"none"`` (no camera found the ball at rest, or no position was possible),
    the position, its covariance and the method are ``None``.
    """

    #: The centre of the ball in the unit frame (m): ``p0_unit`` of vision-frames.md section 7.
    p_unit_m: np.ndarray | None
    #: Its covariance (m^2).
    p_unit_cov: np.ndarray | None
    #: The same point in the fixture frame: ``R_unit_fixture^T (p_unit_m - t_unit_fixture)``.
    #: ``None`` without a session calibration.
    p_fixture_m: np.ndarray | None
    #: ``"measured"`` (stereo), ``"estimated"`` (radius) or ``"none"``.
    status: Literal["measured", "estimated", "none"]
    #: ``"stereo"`` or ``"radius"``; ``None`` if the status is ``"none"``.
    method: PositionMethod | None
    #: The ball circle in each camera (px), ``None`` if the camera does not show it.
    circles: Mapping[Camera, Circle | None]
    #: From the associate step. Not in the file.
    flashes_at_rest: int | None
    #: The residuals of the position (as ``BallPosition``; additions of task V4-T3).
    reprojection_px: float | None = None
    radius_residual_px: Mapping[Camera, float] = field(default_factory=dict)
    #: As ``BallPosition.radius_contradiction`` (added by the review of task V4-T3).
    radius_contradiction: bool = False

    @property
    def uncertainty_m(self) -> float | None:
        """``uncertainty_m`` of ``analysis.json``: the square root of the largest eigenvalue of
        ``p_unit_cov`` (m). ``None`` without a position."""
        return None if self.p_unit_cov is None else _largest_sigma(self.p_unit_cov)


@dataclass(frozen=True, slots=True, eq=False)
class BallPositions:
    """The output of the position step (section 8.3)."""

    #: One position for each flash of the moving ball, in the sequence of the times. One
    #: method only (step 5).
    moving: tuple[BallPosition, ...]
    #: The ball before the impact.
    at_rest: BallAtRest | None
    #: ``"stereo"``, ``"radius"`` or ``"none"``: the method of the positions in ``moving``.
    method: Literal["stereo", "radius", "none"]
    #: The camera of the radius method, else ``None``.
    radius_camera: Camera | None
    #: The positions that ``moving`` does not contain (addition of task V4-T3): the radius
    #: positions of the ball images without a stereo position, and with the method
    #: ``"radius"`` the radius positions of the other camera and a single stereo position. The
    #: fit does not use them; the quality step and the debug view can.
    unused: tuple[BallPosition, ...] = ()
    #: The ball images and pairs without a position, with the reason (addition of task V4-T3).
    failures: tuple[PositionFailure, ...] = ()
    #: True if the camera calibration does not apply to the two cameras (no camera
    #: calibration, or a calibration of another image size for one camera, section 11.4).
    #: Then only camera A gives positions: with its calibrated lens if the calibration has the
    #: image size of camera A (as the associate step), else with the nominal lens.
    nominal_lens: bool = False
    #: True if ``moving`` has fewer than 2 positions: the fit cannot give a velocity from it.
    #: The step keeps a single radius position in ``moving`` (method ``"radius"``); it is
    #: also true for the method ``"none"`` (added by the review of task V4-T3).
    too_few_positions: bool = False
    #: ``Association.ambiguous`` and ``Association.reasons`` of the associate step, carried
    #: here so that the later steps cannot lose them (added by the review of task V4-T3).
    ambiguous: bool = False
    ambiguous_reasons: tuple[str, ...] = ()


def _largest_sigma(cov: np.ndarray) -> float:
    c = np.asarray(cov, dtype=np.float64)
    if not np.all(np.isfinite(c)):
        return math.inf
    return math.sqrt(max(float(np.linalg.eigvalsh(0.5 * (c + c.T))[-1]), 0.0))
