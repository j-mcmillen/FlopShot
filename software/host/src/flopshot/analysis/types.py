"""The common data types of the analysis (vision-design.md sections 6 to 8).

The parts: the constants of section 6.2, ``Circle``, ``AnalysisInput`` and ``RadarValues``
(section 6.4), the output of the detector (section 7.2), ``Flash`` (section 6.3), the output of the
flight fit (sections 8.2 to 8.4: ``Association``, ``BallPositions``, ``BallFit``), of the reference
step (``LaunchAngles``, section 8.5), of the club step (``ClubResult``, section 8.6), of the spin
step (``SpinResult``, section 8.7) and of the quality step (``Quality``, section 8.8), and
``AnalysisResult`` (section 12.2).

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
    from flopshot.analysis.clubdelivery import ClubDelivery
    from flopshot.analysis.clubfusion import ClubFusion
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
    #: The boxes that can hide a ball image. No step uses them since the flight fit (issue
    #: #627). The first detector gives the boxes of the regions without a ball by the rule of
    #: detector 1.2.0 (``classic.occluder``), independent of its club observations. ``None``: the
    #: detector gives none.
    occluders: tuple[ClubObservation, ...] | None = None


# --- The flashes and the analysis input (sections 6.3 and 6.4) ----------------------------------


@dataclass(frozen=True, slots=True)
class Flash:
    """One flash of a frame (section 6.3). One camera trigger gives the same flashes to the two
    cameras. ``flopshot.analysis.flashes.record_flashes`` makes them from a shot record."""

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
    """The club speed and the ball speed from the side radar (section 8.6; section 8.10 gives the
    method). The radar step gives no ball speed (owner decision, issue #627): the ball values are
    ``None``, and the check of the fit with them (section 8.4) then does not apply."""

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
    #: The speeds from the side radar, section 8.6. ``None`` (the usual case): ``analyse_record``
    #: calculates them from the record (section 8.10). Another value replaces that step.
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


# --- The images of the ball and of the club (section 8.2) ------------------------------------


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
    """The ball images and the club images of a shot with their flashes (section 8.2). The flight
    fit gives the images of the ball.

    The benchmark reads ``at_rest`` and ``moving`` (``flopshot.benchmark.interface``).
    """

    #: All the flashes of the record.
    flashes: tuple[Flash, ...]
    #: The ball before the impact in each camera (``None``: not found).
    at_rest: Mapping[Camera, BallImage | None]
    #: The number of flashes before the impact (``k`` in section 5). ``None`` if not known.
    flashes_at_rest: int | None
    #: The images of the ball that moves, in the sequence of the flashes, for each camera.
    moving: Mapping[Camera, tuple[BallImage, ...]]
    #: The flashes with an image in the two cameras.
    pairs: tuple[StereoPair, ...]
    #: The club head images of each camera.
    club: Mapping[Camera, tuple[ClubImage, ...]]
    #: Issue #515. For each camera of a stream window whose flash lists the analysis uses
    #: (``frames.image_flashes``): the numbers of the ball flashes of the shot that are in no
    #: saved frame of the camera (``frames.flashes_without_frame``), or in a frame that is missing
    #: or dark. An empty tuple: each flash is in a usable frame. A frame with light is usable, also
    #: if no ball is in it (issue #683).
    #: A camera that is not in it: no flash lists, not known.
    #: ``analyse_record`` sets it.
    not_exposed: Mapping[Camera, tuple[int, ...]] = field(default_factory=dict)
    #: Issue #683. For each camera: the numbers of the ball flashes at which the path of the ball
    #: is outside the picture, or so far over its edge that the fit did not use the ball image
    #: (``BallFit.outside``), without the flashes of ``not_exposed``. ``analyse_record`` sets it.
    left_picture: Mapping[Camera, tuple[int, ...]] = field(default_factory=dict)


# --- The positions of the ball (section 8.3) ----------------------------------------------

#: The method of a ball position (section 8.3): two cameras, or one camera with the depth from
#: the radius of the ball image. These are also the values of ``method`` in ``analysis.json``.
PositionMethod = Literal["stereo", "radius"]


@dataclass(frozen=True, slots=True, eq=False)
class BallPosition:
    """The centre of the ball at one flash (section 8.3)."""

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

    @property
    def uncertainty_m(self) -> float:
        """The square root of the largest eigenvalue of ``p_unit_cov`` (m)."""
        return _largest_sigma(self.p_unit_cov)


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
    #: ``Association.flashes_at_rest``. Not in the file.
    flashes_at_rest: int | None
    #: The RMS reprojection error of a stereo position (px), as ``BallPosition``.
    reprojection_px: float | None = None

    @property
    def uncertainty_m(self) -> float | None:
        """``uncertainty_m`` of ``analysis.json``: the square root of the largest eigenvalue of
        ``p_unit_cov`` (m). ``None`` without a position."""
        return None if self.p_unit_cov is None else _largest_sigma(self.p_unit_cov)


@dataclass(frozen=True, slots=True, eq=False)
class BallPositions:
    """The positions of the ball (section 8.3), from the flight fit."""

    #: One position for each flash of the moving ball, in the sequence of the times. One
    #: method only.
    moving: tuple[BallPosition, ...]
    #: The ball before the impact.
    at_rest: BallAtRest | None
    #: ``"stereo"``, ``"radius"`` or ``"none"``: the method of the positions in ``moving``.
    method: Literal["stereo", "radius", "none"]
    #: The camera of the radius method, else ``None``.
    radius_camera: Camera | None
    #: True if the camera calibration does not apply to the two cameras (no camera
    #: calibration, or a calibration of another image size for one camera, section 11.4). The club
    #: step then uses the default lens (``default_lens``).
    nominal_lens: bool = False


# --- The output of the fit (section 8.4) --------------------------------------------------------

#: The state of a fit (an addition of task V4-T4). ``"ok"``: a velocity that passed the checks
#: of section 8.4. ``"rejected"``: a velocity that the checks of section 8.4 (cases that fail)
#: reject; the values stay in the type for the debug view, the quality step gives no value.
#: ``"none"``: no velocity (``no_calibration`` or ``no_path``).
FitStatus = Literal["ok", "rejected", "none"]

#: Why there are no ball values (section 8.4). ``speed``: the speed is outside
#: ``fit_speed_min_mps`` to ``fit_speed_max_mps``. ``direction``: the horizontal angle from the
#: target line is more than ``fit_side_max_deg``. ``no_calibration``: the fit needs a camera
#: calibration. ``no_path``: no path of a ball agrees with the pictures. ``few_images``: a path was
#: found, but there are too few clear ball images to select it or to measure its speed.
#: ``left_view``: the ball left the view of the cameras before it gave sufficient images.
#: ``image_mismatch``: too many ball images do not agree with the path.
FitReason = Literal[
    "speed",
    "direction",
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
    """Evidence that does not come from the residuals of the images. ``None``: not known. The
    flight fit gives the first fields; ``flopshot.analysis.checks`` gives those of the microphone
    and of the radar. The quality step uses ``mic_contradiction`` and ``radar_contradiction``."""

    #: The distance from the centre of the ball at rest to the start of a straight path (m).
    #: ``None`` after a bounce or without a ball at rest.
    rest_miss_m: float | None = None
    #: The number of the flashes before ``launch_us``.
    flashes_before_launch: int | None = None
    #: The number of flashes between ``launch_us`` and the first position of the fit.
    flashes_skipped: int | None = None
    #: The time from ``launch_us`` to the first position of the fit (us).
    launch_lead_us: float | None = None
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


@dataclass(frozen=True, slots=True, eq=False)
class BallFit:
    """The path of the ball from the flight fit (sections 8.2 and 8.4).

    With the status ``"none"`` the values of the velocity are ``None``.
    """

    #: The reference time of the path (controller us): the start of a straight path, or
    #: ``bounce_us``. ``None`` without a path.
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
    #: its standard uncertainty. ``None`` without a ball at rest, or if launch times that are one
    #: flash period apart are possible.
    launch_us: float | None
    launch_sigma_us: float | None
    #: The number of positions that the fit used.
    n_positions: int
    #: The flash numbers of the positions that the fit removed (outlier or not usable).
    removed: tuple[int | None, ...]
    #: The sum of the squared normalised residuals divided by the degrees of freedom.
    chi2_per_dof: float | None
    #: True: the path includes gravity (a path with status ``"none"``: False).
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
    #: For each camera with pictures: the numbers of the ball flashes of the flight at which the
    #: ball is not fully in the picture and the fit has no image of it (issue #683). Empty: not
    #: known. This is also a straight path whose launch time is not certain (``launch_us``): the
    #: numbers of its flashes are then not certain.
    outside: Mapping[Camera, tuple[int, ...]] = field(default_factory=dict)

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
    #: Issue #689, for ``flopshot.analysis.clubdelivery``: the covariance (3n x 3n, m^2) of all the
    #: ``positions`` together (the positions of one camera have the same error of the depth, thus
    #: they are not independent), and the ``"part_changed"`` and ``"flash_shift"`` of all the
    #: ``positions``. ``warnings`` has them only for the positions that gave the speed.
    positions_cov: np.ndarray | None = None
    positions_warnings: tuple[str, ...] = ()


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
    #: ``"stereo"``, ``"radius"``, ``"ball_depth"``, ``"pattern"``, ``"model"``, ``"radar"`` or
    #: ``"fusion"``; ``None`` if the status is ``"none"``.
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
    #: Problems of the input that the analysis found and worked around (added by the review of
    #: task V4-T4), for example ``camera_calibration_not_valid`` (a lens value that is not a
    #: finite positive number: the analysis uses no camera calibration) or ``no_record``.
    input_problems: tuple[str, ...] = ()
    #: The measured spin of a marked ball (section 8.7.1, ``flopshot.analysis.spin``): the
    #: orientation of each image, the reasons and the selection of the turns. ``None`` for a
    #: ball that is not marked. In the memory only. An addition of Vision 8.
    spin_measurement: SpinMeasurement | None = None
    #: The radar values that the analysis used (section 8.10). ``None``: no usable radar data.
    radar: RadarValues | None = None
    #: The two sources of the club speed of the shot and the rule that joined them (section 8.6.2).
    club_fusion: ClubFusion | None = None
    #: The attack angle, the height at the impact and the contact class (section 8.6.3, issue #689).
    club_delivery: ClubDelivery | None = None


def _largest_sigma(cov: np.ndarray) -> float:
    c = np.asarray(cov, dtype=np.float64)
    if not np.all(np.isfinite(c)):
        return math.inf
    return math.sqrt(max(float(np.linalg.eigvalsh(0.5 * (c + c.T))[-1]), 0.0))
