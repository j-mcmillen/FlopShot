"""The common data types of the analysis (vision-design.md sections 6 to 8).

Task V4-T1 (issue #83) makes this module with the types that the detect step needs: the
constants of section 6.2, ``Circle`` (section 6.4) and the output types of the detector
(section 7.2). Task V4-T2 (issue #84) adds ``Flash`` (section 6.3), ``AnalysisInput`` (section
6.4), ``RadarValues`` (section 8.6, a field of the input) and the output types of the associate
step (section 8.2). Task V4-T3 (issue #85) adds the output types of the position step
(section 8.3): ``BallPosition``, ``BallAtRest``, ``BallPositions`` and ``PositionFailure``.
Task V4-T4 (issue #86) adds the output of the fit (``BallFit``, ``FitResidual``, ``FitChecks``,
section 8.4), of the reference step (``LaunchAngles``, section 8.5), the value types of the
quality step (``ShotValue``, ``QualityFlag``, ``Quality``, section 8.8) and ``AnalysisResult``
(section 12.2). Task V4-T8 (issue #150) adds ``SpinResult`` (section 8.7). Task V6-T2 (issue
#95) adds the output of the club step (``ClubMethod``, ``ClubReason``, ``ClubPosition``,
``ClubResult``, section 8.6).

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
    from flopshot.analysis.spin import SpinMeasurement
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
    #: The frame of the camera that has this image, if ``frame`` is not that number: the steps
    #: after the detection see all the flashes of a stream window as one frame
    #: (``flopshot.analysis.frames``, issue #512). ``None``: it is ``frame``.
    image_frame: int | None = None
    #: The same object (it does not move) in other saved frames of a stream window: the ball at
    #: rest has the light of other flashes in each frame (issue #515). Empty for one frame.
    other_frames: tuple[BallObservation, ...] = ()

    @property
    def real_frame(self) -> int:
        """The number of the saved frame that has this image."""
        return self.frame if self.image_frame is None else self.image_frame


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
    #: The frame of the camera that has this image, if ``frame`` is not that number: the steps
    #: after the detection see all the flashes of a stream window as one frame
    #: (``flopshot.analysis.frames``, issue #512). ``None``: it is ``frame``.
    image_frame: int | None = None

    @property
    def real_frame(self) -> int:
        """The number of the saved frame that has this image."""
        return self.frame if self.image_frame is None else self.image_frame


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
    #: The boxes that can hide a ball image, for the associate step (section 8.2 step 5). The
    #: first detector gives the boxes of the regions without a ball by the rule of detector
    #: 1.2.0 (``classic.occluder``), independent of its club observations. ``None``: the
    #: detector gives none, and the associate step uses ``clubs``.
    occluders: tuple[ClubObservation, ...] | None = None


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


#: Issue #415: the ambiguity reason of a result whose fit has an ambiguous flash spacing
#: (``FitChecks.spacing_ambiguous``). It is a reason of ``AnalysisResult.ambiguous_reasons``,
#: not of ``Association.reasons``: the fit finds it, not the associate step.
#: The text does not start with the word "flash": the scan of the arm command texts
#: (``tests/test_core_safety.py``) reads a text that starts with that word as a console command.
FLASH_SPACING_REASON = "spacing"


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
    #: The rival assignments of the reason ``rival`` (step 5, issue #231): for each, the
    #: association with the flash numbers of the rival (the other frames as selected). Their
    #: ``flashes_at_rest`` is ``None`` and they have no rivals. The quality step fits them
    #: (section 8.8). Empty if there is no rival, or if there are more than
    #: ``rival_check_max`` (then ``rivals_complete`` is ``False``).
    rivals: tuple[Association, ...] = ()
    #: ``False`` if step 5 found more rivals than ``rival_check_max``: ``rivals`` is then not
    #: complete (it is empty).
    rivals_complete: bool = True
    #: Issue #415. True if ``flashes_at_rest`` and ``flashes_at_rest_range`` come from evidence
    #: that does not use the flash numbers of the moving images: the brightness of a ball at
    #: rest that is not merged with a moving image (section 8.2 step 6). False if the count
    #: comes from the flash numbers of the moving images, from the launch time of the selected
    #: assignment or from a hint window, or if there is no count. The fit uses a count that is
    #: not independent for the launch window as before, but not as evidence against another
    #: flash spacing (``FitChecks.spacing_alternatives``). The default is for an association
    #: that a test makes by hand; ``associate`` always sets the field.
    flashes_at_rest_independent: bool = True
    #: Issue #515. For each camera of a stream window whose flash lists the analysis uses
    #: (``frames.image_flashes``): the numbers of the ball flashes of the shot that are in no
    #: saved frame of the camera (``frames.flashes_without_frame``), or in a frame that is missing
    #: or not usable. An empty tuple: each flash is in a usable frame.
    #: A camera that is not in it: no flash lists, not known.
    #: ``analyse_record`` sets it.
    not_exposed: Mapping[Camera, tuple[int, ...]] = field(default_factory=dict)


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
    #: image size of camera A (as the associate step), else with the default lens
    #: (``default_lens``; the name of the field is from the time of the nominal lens).
    nominal_lens: bool = False
    #: True if ``moving`` has fewer than 2 positions: the fit cannot give a velocity from it.
    #: The step keeps a single radius position in ``moving`` (method ``"radius"``); it is
    #: also true for the method ``"none"`` (added by the review of task V4-T3).
    too_few_positions: bool = False
    #: ``Association.ambiguous`` and ``Association.reasons`` of the associate step, carried
    #: here so that the later steps cannot lose them (added by the review of task V4-T3).
    ambiguous: bool = False
    ambiguous_reasons: tuple[str, ...] = ()


# --- The output of the fit (section 8.4) --------------------------------------------------------

#: The state of a fit (an addition of task V4-T4). ``"ok"``: a velocity that passed the checks
#: of section 8.4. ``"rejected"``: a velocity that the checks of section 8.4 (cases that fail)
#: reject; the values stay in the type for the debug view, the quality step gives no value.
#: ``"none"``: no velocity (fewer than 2 usable positions, or a singular fit).
FitStatus = Literal["ok", "rejected", "none"]

#: Why a fit is ``"rejected"`` or ``"none"``. ``few_positions``: fewer than 2 usable positions.
#: ``singular``: the normal matrix of the fit cannot be inverted (for example two positions at
#: the same time). ``speed``: the speed is outside ``fit_speed_min_mps`` to
#: ``fit_speed_max_mps``. ``direction``: the horizontal angle from the target line is more than
#: ``fit_side_max_deg``. ``chi2``: ``chi2_per_dof`` stays more than ``fit_chi2_per_dof_max``
#: after the removal of one outlier.
#: The flight fit (issue #627) adds: ``no_calibration``: the fit needs a camera calibration of the
#: two cameras. ``no_path``: no path of a ball agrees with the pictures. ``few_images``: a path was
#: found, but fewer than 2 free ball images can be measured. ``left_view``: the ball left the view
#: of the cameras before it gave sufficient images. ``image_mismatch``: too many ball images do not
#: agree with the path.
FitReason = Literal[
    "few_positions",
    "singular",
    "speed",
    "direction",
    "chi2",
    "no_calibration",
    "no_path",
    "few_images",
    "left_view",
    "image_mismatch",
]

#: The path of the flight fit (issue #627). ``"straight"``: from the ball at rest, with gravity.
#: ``"bounce"``: the ball touched the mat after the impact. The values are then those of the
#: flight AFTER the bounce, and the quality step gives them the status ``estimated``.
FlightModel = Literal["straight", "bounce"]

#: The comparison of a predicted ball image with the picture (issue #627). ``"agrees"``: the
#: measured centre is near the path. ``"off"``: it is not. ``"not_measured"``: the image must be
#: fully in the picture, but its centre cannot be measured (for example the club hides it).
ImageCheckState = Literal["agrees", "off", "not_measured"]


@dataclass(frozen=True, slots=True)
class ImageCheck:
    """One predicted ball image of the flight fit that is fully in the picture (issue #627)."""

    camera: Camera
    frame: int
    #: The flash number, as ``BallPosition.flash``.
    flash: int | None
    t_us: float
    #: The centre and the radius that the path predicts (px, original image).
    x: float
    y: float
    r: float
    state: ImageCheckState
    #: The distance from the measured centre to the predicted centre (px). ``None`` if not measured.
    distance_px: float | None = None
    #: True if the fit used the image.
    used: bool = False


@dataclass(frozen=True, slots=True)
class FitResidual:
    """The residual of one position of the fit (an addition of task V4-T4)."""

    frame: int
    flash: int | None
    t_us: float
    #: The position less the fitted path at ``t_us`` (m, unit frame).
    residual_m: np.ndarray
    #: ``residual^T  p_unit_cov^-1  residual``: a chi-square with 3 degrees of freedom less the
    #: share of the 6 unknowns.
    chi2: float


@dataclass(frozen=True, slots=True)
class FitChecks:
    """Evidence of the fit that does not come from the residual (an addition of task V4-T4).
    The first quality step uses the contradictions (``launch_outside_window``,
    ``mic_contradiction``, ``radar_contradiction``, ``radius_contradictions``,
    ``rest_radius_contradiction``) for the best status; task V4-T5 makes flags of them.
    ``None``: not known.

    What each check can find (section 8.4, "What the checks can find"): the geometry checks
    (``rest_miss_m``, the radius checks) do not depend on the time. Thus they cannot find a
    wrong flash number. Only the flash timing (``launch_window_z``), the microphone and the radar
    are evidence of the time and the speed.
    """

    #: The distance from the centre of the ball at rest to the fitted path at ``launch_us`` (m).
    #: The path of a correct fit passes the ball at rest. A wrong flash number does not change
    #: the path in space, only its time scale: thus this distance does not find it.
    rest_miss_m: float | None = None
    #: The same distance normalised with its covariance (the fit and the ball at rest), in the
    #: plane perpendicular to the path: a chi-square with 2 degrees of freedom.
    rest_miss_chi2: float | None = None
    #: Issue #562, only for a record with a stream window: True if the ball at rest is not on the
    #: fitted path (``rest_miss_max_m`` and ``rest_miss_chi2_max`` of the settings). The path is
    #: then not the launch, for example after the ball touched the mat, or the ball at rest is a
    #: different object. ``None``: not examined (trigger mode, or no launch time).
    path_misses_rest: bool | None = None
    #: The number of flashes of the frame before ``launch_us``. The associate step gives the
    #: number of flashes at rest from the brightness (``BallAtRest.flashes_at_rest``): they must
    #: agree.
    flashes_before_launch: int | None = None
    #: The number of flashes between ``launch_us`` and the first position of the fit. More than
    #: 0: a ball image of the shot is missing, or a flash number is wrong.
    flashes_skipped: int | None = None
    #: The time from ``launch_us`` to the first position of the fit (us). It must be more than
    #: 0 and, if ``flashes_skipped`` is 0, less than the interval between two flashes.
    launch_lead_us: float | None = None
    #: ``launch_lead_us`` / ``launch_sigma_us`` (added by the review of task V4-T4).
    launch_lead_z: float | None = None
    #: The interval from the flash before the first position to the first position (us), in
    #: the frame of the first position (added by the review of task V4-T4).
    flash_period_us: float | None = None
    #: The window of the launch time from the flash timing (controller us; added by the review
    #: of task V4-T4). The ball at rest was seen at ``flashes_at_rest`` flashes: the launch is
    #: after the last of them (``lo``) and before the next flash and before the first position
    #: (``hi``). With ``Association.flashes_at_rest_range`` ``(k_lo, k_hi)`` the window is the
    #: union over the counts of the range: from the flash ``k_lo`` to the flash ``k_hi + 1``.
    #: Without a range and with a saturated ball at rest (``flashes_at_rest`` is a lower limit),
    #: ``hi`` is the first position only. ``None``: no limit on that side.
    launch_window_lo_us: float | None = None
    launch_window_hi_us: float | None = None
    #: The distance of ``launch_us`` outside the window divided by ``launch_sigma_us`` (0 inside
    #: the window).
    launch_window_z: float | None = None
    #: True if ``launch_window_z`` is more than ``AnalysisSettings.launch_window_z_max``.
    launch_outside_window: bool | None = None
    #: ``launch_us`` less the launch time from the microphone (the impact time plus
    #: ``contact_half_us``), in us.
    mic_launch_difference_us: float | None = None
    #: ``mic_launch_difference_us`` / the combined standard uncertainty (``launch_sigma_us`` and
    #: ``AnalysisSettings.impact_sigma_us``), and True if its size is more than
    #: ``AnalysisSettings.mic_launch_z_max`` (added by the review of task V4-T4).
    mic_launch_z: float | None = None
    mic_contradiction: bool | None = None
    #: (ball speed - radar ball speed) / radar ball speed. The side radar measures a part of the
    #: speed: the ball speed must not be much less than the radar speed (section 8.2 step 5).
    radar_ball_difference: float | None = None
    #: (ball speed - radar ball speed) / the combined standard uncertainty. ``None`` without the
    #: uncertainty of the radar speed.
    radar_ball_z: float | None = None
    #: True if the rule of the flag ``radar_disagrees`` (section 10.1) applies to the ball speed:
    #: ``radar_ball_difference`` more than ``radar_difference_min`` and ``radar_ball_z`` more
    #: than ``radar_sigma_factor`` in size (added by the review of task V4-T4).
    radar_contradiction: bool | None = None
    #: The number of positions of the fit with ``radius_contradiction``, and the marker of the
    #: ball at rest (added by the review of task V4-T4). The fit keeps these positions; the
    #: quality step limits the values to ``estimated``.
    radius_contradictions: int = 0
    rest_radius_contradiction: bool = False
    #: Issue #415, the other flash spacings of a fit of 2 positions (section 8.4). Two positions
    #: give the path, but the time between them comes only from their flash numbers. The fit
    #: examines each other pair of flashes ``(a, b)``, ``a < b``, of the frame of the two
    #: positions: it fits the same two positions with the times of the flashes ``a`` and ``b``.
    #: A pair is physically possible if all of these are true:
    #:
    #: 1. Its ball speed is in ``fit_speed_min_mps`` to ``fit_speed_max_mps``.
    #: 2. With a ball at rest: its launch time is not after the flash ``a``. If the count of
    #:    the flashes at rest is independent of the flash numbers (the argument
    #:    ``rest_count_independent`` of ``fit``, from
    #:    ``Association.flashes_at_rest_independent``), its launch time is also in the launch
    #:    window of the count (the rule of ``launch_outside_window``).
    #: 2b. With a ball at rest, and no flashes of an earlier frame: its launch time is not before
    #:    the first flash of the frame (the camera saw the ball at rest in the light of a flash
    #:    of the frame), with the tolerance of ``launch_outside_window``. This applies also if
    #:    the count is not independent. It is not an entry of ``spacing_evidence``. An
    #:    independent count of 0 contradicts this rule: it is then not used.
    #: 3. With an impact time from the microphone and a ball at rest: its launch time does not
    #:    contradict the microphone (the rule of ``mic_contradiction``).
    #: 4. With a radar ball speed and its uncertainty: its ball speed does not contradict the
    #:    radar (the rule of ``radar_contradiction``).
    #:
    #: ``spacing_alternatives``: the number of the other pairs that are physically possible and
    #: whose ball speed is different from the ball speed of the fit by more than
    #: ``AnalysisSettings.spacing_speed_tolerance`` (a relative value). A pair with the same
    #: time between its flashes gives the same ball speed: it does not count. ``None``: not
    #: examined (the fit is rejected, it does not have exactly 2 positions, the 2 positions are
    #: not in one frame, or fewer than 2 flashes of the frame are known).
    spacing_alternatives: int | None = None
    #: The smallest and the largest ball speed (m/s) of the fit and of the pairs that
    #: ``spacing_alternatives`` counts. ``None`` if not examined.
    spacing_speed_min_mps: float | None = None
    spacing_speed_max_mps: float | None = None
    #: The independent evidence of the time scale that the examination had, in this sequence:
    #: ``"flash_lists"`` (stream mode, issue #562: a pair agrees with the flash list of the frame
    #: of each image; rule 2 then does not use the count), ``"rest_count"`` (rule 2, an
    #: independent count), ``"microphone"`` (rule 3) and ``"radar"`` (rule 4). Empty: no evidence,
    #: or not examined.
    spacing_evidence: tuple[str, ...] = ()
    #: True if ``spacing_alternatives`` is more than 0, or if ``radar_contradiction`` of the
    #: selected fit is True (also with ``spacing_alternatives`` 0: the radar and the other rules
    #: then exclude each other pair too). The flash spacing of the 2 positions is ambiguous, and the
    #: ball speed and the launch time can be wrong by a whole factor. A contradiction of the
    #: microphone (``mic_contradiction``) or of the launch window (``launch_outside_window``) alone
    #: does not make it True. False if examined and none of the two applies. ``None`` if not
    #: examined. The quality step gives the ball speed the status ``none`` and the result gets the
    #: ambiguity reason ``FLASH_SPACING_REASON`` (section 10.1, the flag ``few_ball_images``).
    spacing_ambiguous: bool | None = None


@dataclass(frozen=True, slots=True, eq=False)
class BallFit:
    """The output of the fit (section 8.4).

    The fields after ``gravity`` are additions of task V4-T4. With the status ``"none"`` the
    values of the velocity are ``None``.
    """

    #: The reference time of the fit: ``launch_us`` if known, else the time of the first
    #: position (controller us). ``None`` without a fit.
    t0_us: float | None
    #: The position of the ball at ``t0_us`` (m, unit frame).
    p_unit_m: np.ndarray | None
    #: The velocity of the ball at ``t0_us`` (m/s, unit frame).
    v_unit_mps: np.ndarray | None
    #: The covariance of ``v_unit_mps`` (m^2/s^2).
    v_unit_cov: np.ndarray | None
    #: ``|v_unit_mps|`` and its standard uncertainty (m/s).
    ball_speed_mps: float | None
    ball_speed_sigma_mps: float | None
    #: The time when the fitted path passes the centre of the ball at rest (controller us), and
    #: its standard uncertainty. ``None`` without a ball at rest.
    launch_us: float | None
    launch_sigma_us: float | None
    #: The number of positions that the fit used.
    n_positions: int
    #: The flash numbers of the positions that the fit removed (outlier or not usable).
    removed: tuple[int | None, ...]
    #: The sum of the squared normalised residuals divided by the degrees of freedom
    #: (3 n - 6). ``None`` for 2 positions.
    chi2_per_dof: float | None
    #: True if the fit included gravity (only with a session calibration).
    gravity: bool
    status: FitStatus = "none"
    reason: FitReason | None = None
    #: The method of the positions: ``"stereo"``, ``"radius"`` or ``"none"``.
    method: Literal["stereo", "radius", "none"] = "none"
    #: The camera of the radius method, else ``None``.
    radius_camera: Camera | None = None
    #: The covariance of ``p_unit_m`` (m^2).
    p_unit_cov: np.ndarray | None = None
    #: The residual of each position that the fit used.
    residuals: tuple[FitResidual, ...] = ()
    #: The evidence that does not come from the residual (for the quality step).
    checks: FitChecks = field(default_factory=FitChecks)
    #: The part of ``ball_speed_sigma_mps`` from the fit only (m/s), without the calibration
    #: scale and the air drag (added by the review of task V4-T4).
    ball_speed_fit_sigma_mps: float | None = None
    #: The relative standard uncertainty of the scale of the positions from the calibration
    #: (for example 0.002 is 0.2 %) that ``ball_speed_sigma_mps`` includes. ``None``: the
    #: calibration does not give it (not known; not 0).
    scale_sigma_ratio: float | None = None
    #: The relative bias of the speed from the air drag (section 8.4 step 7) that
    #: ``ball_speed_sigma_mps`` includes as an uncertainty.
    drag_sigma_ratio: float | None = None
    #: The path of the flight fit (issue #627). ``None`` without a path.
    model: FlightModel | None = None
    #: The time of the contact with the mat (controller us), only for the model ``"bounce"``.
    #: ``t0_us``, ``p_unit_m`` and ``v_unit_mps`` are then the values at this time, after the
    #: bounce. ``launch_us`` stays the time of the impact of the club.
    bounce_us: float | None = None
    #: Each predicted ball image of the flight that is fully in the picture, in the sequence of
    #: the times. The images before the bounce are not in it.
    image_checks: tuple[ImageCheck, ...] = ()

    @property
    def ok(self) -> bool:
        return self.status == "ok"


# --- The output of the reference step (section 8.5) ---------------------------------------------


@dataclass(frozen=True, slots=True, eq=False)
class LaunchAngles:
    """The output of the reference step (section 8.5)."""

    #: The velocity in the target frame (m/s) and its covariance (m^2/s^2).
    v_target_mps: np.ndarray
    v_target_cov: np.ndarray
    #: The vertical launch angle and its standard uncertainty (degrees): the fit and the level.
    #: The uncertainty is ``None`` if the level is not known (the nominal orientation without a
    #: value of ``nominal_level_sigma_deg``).
    vla_deg: float
    vla_sigma_deg: float | None
    #: The horizontal launch angle and its standard uncertainty (degrees): the fit, the aim and
    #: the level. ``None`` for a vertical velocity (vision-frames.md section 8.2). The
    #: uncertainty is ``None`` if the aim is not known (the nominal orientation without a value
    #: of ``nominal_aim_sigma_deg``): the HLA then has the status ``none``.
    hla_deg: float | None
    hla_sigma_deg: float | None
    #: ``"session_calibration"`` or ``"nominal"``.
    orientation_source: Literal["session_calibration", "nominal"]
    #: The session calibration that the step used.
    session_calibration_id: str | None
    #: The part of the uncertainty from the fit only (degrees). Additions of task V4-T4.
    vla_fit_sigma_deg: float = 0.0
    hla_fit_sigma_deg: float | None = None


# --- The output of the spin step (section 8.7) --------------------------------------------------


@dataclass(frozen=True, slots=True)
class SpinResult:
    """The output of step 7 (section 8.7): the spin rate and the spin axis.

    For a marked ball, ``flopshot.analysis.spin`` measures the spin from the pattern (section
    8.7.1, ``method`` ``"pattern"``). Else, and when that measurement gives no spin, the spin
    model (section 8.7.2, task V4-T8, ``flopshot.analysis.spinmodel``) gives the spin rate with
    ``method`` ``"model"`` and no spin axis.
    """

    #: The spin rate (RPM, the definition of section 8.7) and its standard uncertainty.
    spin_rate_rpm: float | None = None
    spin_rate_sigma_rpm: float | None = None
    #: The spin axis (degrees) and its standard uncertainty. ``None`` for the model.
    spin_axis_deg: float | None = None
    spin_axis_sigma_deg: float | None = None
    #: The full spin vector in the target frame (rad/s). Not in the file. ``None`` for the model.
    omega_target_radps: np.ndarray | None = None
    #: ``"pattern"`` (measured from a marked ball), ``"model"`` (section 8.7.2) or ``"none"``.
    method: Literal["pattern", "model", "none"] = "none"
    #: The orientation of the ball for each flash: (flash, quaternion, sigma_deg). Not in the
    #: file. Empty for the model.
    orientations: tuple[tuple[int, tuple[float, float, float, float], float], ...] = ()
    #: The row of the club table that the model used (``spinmodel.CLUB_SPIN``), or ``None``
    #: (no model value, or a measured spin). In the memory only. An addition of task V4-T8.
    model_club: str | None = None
    #: The number of different flashes of the images that the fit of the measured spin used
    #: (section 8.7.1 step 6), or ``None`` (no measured spin). The quality step uses it (flag
    #: ``spin_few_flashes``, section 10.1). Not in the file. An addition of issue #307.
    flashes_used: int | None = None


# --- The output of the club step (section 8.6) --------------------------------------------------

#: The method of the club speed (section 8.6; task V6-T2). ``"stereo"``: the club points from
#: the two cameras. ``"ball_depth"``: the club points from one camera, at the depth of the ball
#: at rest (assumption A8). ``"none"``: no club speed. ``"stereo"`` and ``"ball_depth"`` are also
#: the values of ``method`` in ``analysis.json``.
ClubMethod = Literal["stereo", "ball_depth", "none"]

#: Why the club step gives no club speed (section 8.6, cases that fail). ``no_ball_at_rest``: no
#: association or no ball at rest. ``no_launch``: no launch time and no count of the flashes
#: at rest (the flashes before the impact are not known). ``few_club_images``: fewer than 2
#: club images before the impact in each camera. ``ambiguous`` (added by the review of task
#: V6-T2): a camera has 2 club images or more before the impact, but their flash numbers are
#: not certain (section 8.6 step 3). ``no_lens``, ``no_pose``, ``parallel``,
#: ``behind_camera``: as ``PositionFailureReason``. ``epipolar``: a stereo club point fails the
#: epipolar check and no camera can give ``"ball_depth"``. ``non_finite``: a value is not a
#: finite number.
ClubReason = Literal[
    "no_ball_at_rest",
    "no_launch",
    "few_club_images",
    "ambiguous",
    "no_lens",
    "no_pose",
    "parallel",
    "behind_camera",
    "epipolar",
    "non_finite",
]


@dataclass(frozen=True, slots=True, eq=False)
class ClubPosition:
    """One club point in the unit frame (section 8.6 step 2)."""

    flash: int
    t_us: float
    #: The club point (x, y) in px in each camera that gave it.
    image_points: Mapping[Camera, tuple[float, float]]
    p_unit_m: np.ndarray
    p_unit_cov: np.ndarray | None
    method: Literal["stereo", "ball_depth"]


@dataclass(frozen=True, slots=True, eq=False)
class ClubResult:
    """The output of step 6 (section 8.6)."""

    club_speed_mps: float | None = None
    club_speed_sigma_mps: float | None = None
    method: ClubMethod = "none"
    impact_us: float | None = None
    mic_impact_us: float | None = None
    mic_difference_us: float | None = None
    radar_club_difference: float | None = None
    radar_ball_difference: float | None = None
    # Additions (not in analysis.json):
    impact_sigma_us: float | None = None
    #: The camera of ``"ball_depth"``.
    camera: Camera | None = None
    v_unit_mps: np.ndarray | None = None
    positions: tuple[ClubPosition, ...] = ()
    #: The club images before the impact in each camera with a ball at rest (the leading-edge
    #: rule of section 8.6 step 3), with a certain flash number or not.
    images_before: Mapping[Camera, int] = field(default_factory=dict)
    reason: ClubReason | None = None
    text: str = ""
    #: The club observations of the frame in each camera, of any confidence (added by the
    #: review of task V6-T2). The quality step and the camera note tell a failure of the club
    #: step only if the frame has a club observation.
    club_images: Mapping[Camera, int] = field(default_factory=dict)
    #: Issue #514, only for the heads of a stream window: the part of the club whose points gave
    #: the speed, and the signs that the speed or its time is less certain. ``"part_changed"``:
    #: a club image near the impact shows only the other part. ``"parts_disagree"``: the two parts
    #: give different speeds. ``"flash_shift"``: the images can also belong to the flashes one
    #: earlier or one later. The camera note has the texts.
    part: Literal["face", "heel"] | None = None
    warnings: tuple[str, ...] = ()


# --- The output of the quality step (section 8.8) -----------------------------------------------

#: The shot data keys, in the sequence of shot record format section 12.5.
SHOT_KEYS: tuple[str, ...] = (
    "ball_speed_mps",
    "vla_deg",
    "hla_deg",
    "club_speed_mps",
    "spin_rate_rpm",
    "spin_axis_deg",
)

ValueStatus = Literal["measured", "estimated", "none"]


@dataclass(frozen=True, slots=True)
class ShotValue:
    """One value of the shot data (section 8.8; shot record format section 12.4)."""

    key: str
    #: The value, ``None`` if the status is ``"none"``.
    value: float | None = None
    #: The standard uncertainty (k = 1), ``None`` if the status is ``"none"``.
    uncertainty: float | None = None
    status: ValueStatus = "none"
    #: 0 to 1 (section 10.4), ``None`` if the status is ``"none"``.
    confidence: float | None = None
    #: ``"stereo"``, ``"radius"``, ``"ball_depth"``, ``"pattern"`` or ``"model"``; ``None`` if
    #: the status is ``"none"``.
    method: str | None = None


@dataclass(frozen=True, slots=True)
class QualityFlag:
    """One quality flag (section 8.8). A flag is for the full result."""

    name: str
    keys: tuple[str, ...] = ()
    value: float | int | str | None = None
    text: str = ""


@dataclass(frozen=True, slots=True)
class StatusCause:
    """A rule of the first quality step that limits the best status of values (an addition of
    the review of task V4-T4). Task V4-T5 turns each cause into a quality flag of section 10.1:
    ``name`` is the name of that flag where section 10.1 has one, else a new name for the
    owner to accept."""

    name: str
    #: The keys of the values that the cause limits; ``"launch_us"`` for the launch time.
    keys: tuple[str, ...]
    #: The best status that the cause permits: ``"estimated"`` or ``"none"``.
    best: ValueStatus
    text: str = ""


@dataclass(frozen=True, slots=True, eq=False)
class Quality:
    """The output of the quality step (section 8.8)."""

    #: The flags that apply, in the sequence of the table of section 10.1.
    flags: tuple[QualityFlag, ...]
    #: The names of all the flags that this version of the analysis examined.
    examined: tuple[str, ...]
    #: The six values of the shot data.
    values: Mapping[str, ShotValue]
    #: ``"ok"``, ``"partial"`` or ``"failed"``.
    result: Literal["ok", "partial", "failed"]
    #: The rules that limited the best status of a value (added by the review of task V4-T4).
    causes: tuple[StatusCause, ...] = ()
    #: The status of ``BallFit.launch_us`` (not a value of the shot data; added by the review of
    #: task V4-T4): ``none`` without a launch time, ``estimated`` if a cause limits it, else
    #: ``measured``.
    launch_status: ValueStatus = "none"


@dataclass(frozen=True, slots=True)
class RivalCheck:
    """The check of the rival assignments of the flash numbers (section 8.8, issue #231): the
    values of each rival against the selected values. In the memory only."""

    #: The number of rival assignments that the step fitted.
    rivals: int
    #: The number of rivals whose fit has the status ``"rejected"`` (the positions do not fit
    #: one path, or the speed or the direction is not possible): not a possible assignment. A
    #: rival without a velocity (status ``"none"``) is not rejected: it makes ``agree`` false.
    rejected: int
    #: For BS, VLA and HLA: the largest difference (the unit of the key) between the selected
    #: value and the value of a rival that is not rejected. 0 if all rivals are rejected.
    differences: Mapping[str, float]
    #: True if each difference is ``rival_agreement_part`` of the measured limit or less: the
    #: values do not depend on the flash numbers. False also if a rival gives no value of a key
    #: that the selected fit gives.
    agree: bool


# --- The result of the analysis (section 12.2) --------------------------------------------------


@dataclass(frozen=True, slots=True, eq=False)
class AnalysisResult:
    """The result of ``analyse_record`` (section 12.2).

    The benchmark reads it by the names of the design (``flopshot.benchmark.interface``). The
    fields after ``spin`` are additions of task V4-T4.
    """

    analysis_version: str
    settings_version: str
    detector: str
    detector_version: str
    calibration_id: str | None
    session_calibration_id: str | None
    level_reference: str | None
    pointing_sigma_deg: float | None
    quality: Quality
    ball_at_rest: BallAtRest | None
    #: The output of each step. In the memory only (section 8.9).
    detections: tuple[FrameDetections, ...]
    association: Association | None
    positions: BallPositions | None
    fit: BallFit | None
    angles: LaunchAngles | None
    #: Step 6 (section 8.6, task V6-T2): the club speed and the impact time. ``None`` if no
    #: club step ran.
    club: ClubResult | None = None
    #: Step 7 (section 8.7): the spin model (task V4-T8) until Vision 8 measures the spin.
    #: ``None`` if no spin step ran (no ball speed or no VLA).
    spin: SpinResult | None = None
    #: The cameras of the positions of the fit: ``("a", "b")``, one camera, or empty
    #: (``cameras_used`` of ``analysis.json``, section 8.9).
    cameras_used: tuple[Camera, ...] = ()
    #: A note for each camera (``cameras.<x>.text`` of ``analysis.json``).
    camera_text: Mapping[Camera, str] = field(default_factory=dict)
    #: ``Association.ambiguous`` and its reasons, carried to the result: the flash numbers of the
    #: positions are not certain (section 8.2). The quality step (task V4-T5) sets the flag.
    ambiguous: bool = False
    ambiguous_reasons: tuple[str, ...] = ()
    #: The check of the rival assignments (section 8.8, issue #231), or ``None`` if the
    #: association has no rival. In the memory only.
    rival_check: RivalCheck | None = None
    #: Problems of the input that the analysis found and worked around (added by the review of
    #: task V4-T4), for example ``camera_calibration_not_valid`` (a lens value that is not a
    #: finite positive number: the analysis uses no camera calibration) or ``no_record``.
    input_problems: tuple[str, ...] = ()
    #: The measured spin of a marked ball (section 8.7.1, ``flopshot.analysis.spin``): the
    #: orientation of each image, the reasons and the selection of the turns. ``None`` for a
    #: ball that is not marked. In the memory only. An addition of Vision 8.
    spin_measurement: SpinMeasurement | None = None


def _largest_sigma(cov: np.ndarray) -> float:
    c = np.asarray(cov, dtype=np.float64)
    if not np.all(np.isfinite(c)):
        return math.inf
    return math.sqrt(max(float(np.linalg.eigvalsh(0.5 * (c + c.T))[-1]), 0.0))
