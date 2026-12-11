"""The calibration values that the analysis uses (vision-design.md sections 6.5, 6.6 and 11).

The analysis gets the camera calibration and the session calibration as INPUT VALUES of these
types. It never reads ``truth.json`` (section 4.3). Vision 3 (tasks V3-T2, V3-T4, V3-T5)
gives the real values. Until then, ``flopshot.synth.calibration`` makes them from what a
synthetic session knows.

Task V4-T1 (issue #83) makes this module with the types of sections 6.5 and 6.6 and the range
of the ball radius of sections 11.2 and 11.3 (the detector needs it). Task V4-T2 (issue #84)
adds ``MovementStatus`` (section 6.7, a field of the analysis input of section 6.4). The later
tasks add the selection of section 11.1.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

import numpy as np

from flopshot.analysis.types import (
    BALL_RADIUS_M,
    DISTANCE_MAX_M,
    DISTANCE_MIN_M,
    FOCAL_NOMINAL_PX,
    IMAGE_HEIGHT_PX,
    IMAGE_WIDTH_PX,
    Camera,
)

#: The range of the ball radius for the detector, relative to the radius at the distance of
#: the session calibration (section 11.2, first values). The ball moves toward or away from
#: the unit during the shot, and the ball at rest can be larger (blooming).
BALL_R_MIN_FACTOR = 0.75
BALL_R_MAX_FACTOR = 1.3

SessionCalibrationStatus = Literal["ok", "warning", "fail"]


def _vec3(value: object) -> np.ndarray:
    out = np.asarray(value, dtype=np.float64).reshape(3)
    return out.copy()


def _mat3(value: object) -> np.ndarray:
    out = np.asarray(value, dtype=np.float64).reshape(3, 3)
    return out.copy()


@dataclass(frozen=True, slots=True)
class CameraModel:
    """The lens data of one camera (section 6.5)."""

    fx_px: float = FOCAL_NOMINAL_PX
    fy_px: float = FOCAL_NOMINAL_PX
    cx_px: float = (IMAGE_WIDTH_PX - 1) / 2
    cy_px: float = (IMAGE_HEIGHT_PX - 1) / 2
    #: Lens distortion in the order of OpenCV: k1, k2, p1, p2, k3.
    dist: tuple[float, float, float, float, float] = (0.0, 0.0, 0.0, 0.0, 0.0)
    #: The image size of the calibration. The analysis does not use the calibration for a
    #: frame of a different size.
    width_px: int = IMAGE_WIDTH_PX
    height_px: int = IMAGE_HEIGHT_PX

    def __post_init__(self) -> None:
        if len(self.dist) != 5:
            raise ValueError("dist must have 5 values: k1, k2, p1, p2, k3")
        if self.fx_px <= 0 or self.fy_px <= 0 or self.width_px <= 0 or self.height_px <= 0:
            raise ValueError("the focal lengths and the image size must be positive")


@dataclass(frozen=True, slots=True, eq=False)
class CameraCalibration:
    """The values of the camera calibration that the analysis uses (section 6.5).

    The unit frame is camera frame A: ``p_unit = R_unit_cam_b @ p_cam_b + t_unit_cam_b``.
    """

    calibration_id: str
    cameras: dict[Camera, CameraModel]
    R_unit_cam_b: np.ndarray = field(default_factory=lambda: np.eye(3))
    #: The optical centre of camera B in the unit frame (m). Its length is the baseline.
    t_unit_cam_b: np.ndarray = field(default_factory=lambda: np.zeros(3))
    #: The reprojection error of the camera calibration (px).
    rms_px: dict[Camera, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "R_unit_cam_b", _mat3(self.R_unit_cam_b))
        object.__setattr__(self, "t_unit_cam_b", _vec3(self.t_unit_cam_b))


@dataclass(frozen=True, slots=True, eq=False)
class SessionCalibration:
    """The values of the session calibration that the analysis uses (section 6.6).

    The fixture solver (task V3-T4) calculates them; the names are those of the result table of
    calibration-fixture-spec.md.
    """

    session_calibration_id: str
    calibration_id: str
    fixture_id: str
    created_utc: datetime
    status: SessionCalibrationStatus
    #: The rotation of the fixture frame in the unit frame. Column 1 is the aim, column 3 is
    #: the level.
    R_unit_fixture: np.ndarray
    #: The reference point of the fixture in the unit frame (m).
    t_unit_fixture: np.ndarray
    #: The position of camera B in the unit frame that the analysis must use with this
    #: session calibration (m).
    t_unit_cam_b: np.ndarray
    #: ``|t_unit_fixture|`` (m). Permitted: 0.5 m to 0.7 m.
    distance_m: float
    aim_sigma_deg: float
    level_sigma_deg: float
    pointing_sigma_deg: float = 0.4
    #: ``"mat"``, ``"spirit_level_adjusted"`` or ``None`` if not known.
    level_reference: str | None = None
    scale_error_ratio: float = 0.0
    reasons: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "R_unit_fixture", _mat3(self.R_unit_fixture))
        object.__setattr__(self, "t_unit_fixture", _vec3(self.t_unit_fixture))
        object.__setattr__(self, "t_unit_cam_b", _vec3(self.t_unit_cam_b))
        object.__setattr__(self, "reasons", tuple(self.reasons))
        if not math.isfinite(self.distance_m) or self.distance_m <= 0.0:
            raise ValueError("distance_m must be a positive number")


MovementValue = Literal["not_moved", "moved", "not_known", "not_run"]
MOVEMENT_VALUES: tuple[MovementValue, ...] = ("not_moved", "moved", "not_known", "not_run")


@dataclass(frozen=True, slots=True)
class MovementStatus:
    """The movement status of one record (section 6.7; tasks V3-T6 and V3-T7 give it).

    ``"not_moved"``: the check found no turn and no tilt after the session calibration.
    ``"moved"``: the check found a turn or a tilt. ``"not_known"``: the frames did not show a
    background. ``"not_run"``: no check was done for this record.
    """

    movement: MovementValue
    #: The session calibration that the check used as its reference.
    session_calibration_id: str | None = None

    def __post_init__(self) -> None:
        if self.movement not in MOVEMENT_VALUES:
            raise ValueError(f"movement must be one of {', '.join(MOVEMENT_VALUES)}")


def ball_radius_px(distance_m: float, focal_px: float = FOCAL_NOMINAL_PX) -> float:
    """The radius of the ball image at ``distance_m``: ``f * R / D`` (section 6.2)."""
    return focal_px * BALL_RADIUS_M / distance_m


def ball_radius_range_px(
    session_calibration: SessionCalibration | None,
    camera_calibration: CameraCalibration | None = None,
    camera: Camera = "a",
) -> tuple[float, float]:
    """``(ball_r_min_px, ball_r_max_px)`` of a ``DetectContext`` (section 7.1).

    With a session calibration (section 11.2): ``0.75 f R / distance_m`` to
    ``1.3 f R / distance_m``. Without a session calibration (section 11.3): the same factors
    over the full permitted distance, 0.5 m to 0.7 m. ``f`` is ``fx_px`` of the camera in the
    camera calibration, else the nominal focal length (section 11.4).
    """
    focal = FOCAL_NOMINAL_PX
    if camera_calibration is not None and camera in camera_calibration.cameras:
        focal = camera_calibration.cameras[camera].fx_px
    if session_calibration is None:
        near, far = DISTANCE_MIN_M, DISTANCE_MAX_M
    else:
        near = far = session_calibration.distance_m
    return (
        BALL_R_MIN_FACTOR * ball_radius_px(far, focal),
        BALL_R_MAX_FACTOR * ball_radius_px(near, focal),
    )
