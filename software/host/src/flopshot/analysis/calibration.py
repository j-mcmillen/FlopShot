"""The calibration values that the analysis uses (vision-design.md sections 6.5, 6.6 and 11).

The analysis gets the camera calibration and the session calibration as INPUT VALUES of these
types. It never reads ``truth.json`` (section 4.3). Vision 3 (tasks V3-T2, V3-T4, V3-T5)
gives the real values. Until then, ``flopshot.synth.calibration`` makes them from what a
synthetic session knows.

Task V4-T1 (issue #83) makes this module with the types of sections 6.5 and 6.6 and the range
of the ball radius of sections 11.2 and 11.3 (the detector needs it). Task V4-T2 (issue #84)
adds ``MovementStatus`` (section 6.7, a field of the analysis input of section 6.4). Task V4-T4
(issue #86) adds the provider interface (``CalibrationProvider``, ``RecordCalibration``) and the
two rules of section 11.1 that apply to one given session calibration
(``applicable_session_calibration``). Vision 3 adds the selection of the newest session
calibration before the record.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Protocol, runtime_checkable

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

if TYPE_CHECKING:
    from flopshot.storage.model import ShotRecord
    from flopshot.storage.reader import SessionData

log = logging.getLogger(__name__)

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
    #: The position of the lamp of the strobe (unit frame, m). ``None``: that of the unit
    #: (``AnalysisSettings.flight_lamp_m``). Only a synthetic calibration gives it: the rendered
    #: shots have their lamp at another place.
    strobe_unit_m: np.ndarray | None = None

    def __post_init__(self) -> None:
        if self.strobe_unit_m is not None:
            object.__setattr__(self, "strobe_unit_m", _vec3(self.strobe_unit_m))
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
    #: ``|t_unit_fixture|`` (m). Permitted: 0.50 m to 0.78 m (issue #693).
    distance_m: float
    aim_sigma_deg: float
    level_sigma_deg: float
    pointing_sigma_deg: float = 0.4
    #: ``"mat"``, ``"spirit_level_adjusted"`` or ``None`` if not known.
    level_reference: str | None = None
    scale_error_ratio: float = 0.0
    reasons: tuple[str, ...] = ()
    #: The standard uncertainty of ``scale_error_ratio`` (calibration-fixture-spec.md section
    #: 14.5): the relative uncertainty of the scale of the stereo positions, thus of the ball
    #: speed (section 8.4). ``None``: not known (the analysis then does not use 0; the ball
    #: speed gets ``estimated`` at best). Added by the review of task V4-T4.
    scale_error_ratio_sigma: float | None = None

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


# --- The calibration input of one record (task V4-T4) -------------------------------------------


@dataclass(frozen=True, slots=True, eq=False)
class RecordCalibration:
    """The calibration values of one record: the input fields ``camera_calibration``,
    ``session_calibration`` and ``movement`` of ``AnalysisInput`` (section 6.4)."""

    camera_calibration: CameraCalibration | None = None
    session_calibration: SessionCalibration | None = None
    movement: MovementStatus = field(default_factory=lambda: MovementStatus("not_run"))


@runtime_checkable
class CalibrationProvider(Protocol):
    """The source of the calibration values of a record (task V4-T4; owner decision of
    Vision 4).

    ``flopshot.analysis.record_input`` asks a provider for the values of each record. Two
    providers give the same types: ``flopshot.synth.calibration.SyntheticCalibrationProvider``
    (from what a synthetic session knows) and later the calibration records of Vision 3 (tasks
    V3-T2, V3-T5, V3-T7: the selection of section 11.1 and the movement status). The analysis
    itself never reads ``truth.json`` (section 4.3).
    """

    def calibration(
        self, session: SessionData, record_dir: Path, record: ShotRecord
    ) -> RecordCalibration: ...


def applicable_session_calibration(
    camera_calibration: CameraCalibration | None,
    session_calibration: SessionCalibration | None,
    *,
    warn: bool = True,
) -> SessionCalibration | None:
    """The session calibration that applies (section 11.1), of the one that the provider gave:
    none with the status ``"fail"``, and none that used a different camera calibration (a
    warning in the log, not with ``warn`` False)."""
    if session_calibration is None or session_calibration.status == "fail":
        return None
    if (
        camera_calibration is not None
        and session_calibration.calibration_id != camera_calibration.calibration_id
    ):
        if warn:
            log.warning(
                "the session calibration %s used the camera calibration %s, not %s: it does not "
                "apply",
                session_calibration.session_calibration_id,
                session_calibration.calibration_id,
                camera_calibration.calibration_id,
            )
        return None
    return session_calibration


def session_mic_distance_m(
    camera_calibration: CameraCalibration | None,
    session_calibration: SessionCalibration | None,
) -> float | None:
    """The distance from the ball to the microphone (m): ``distance_m`` of the session calibration
    that applies (``applicable_session_calibration``), else ``None``. The one rule for the sound
    delay of the analysis (``pipeline.sound_delay_us``, which tells how good the approximation
    is), of the capture check ``detection_before_impact``, and of the commands
    ``flopshot-compare`` and ``flopshot-triage`` (issue #498)."""
    # No warning here: ``analyse_record`` gives it, one time for each record.
    applies = applicable_session_calibration(camera_calibration, session_calibration, warn=False)
    return None if applies is None else applies.distance_m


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
    over the distance 0.5 m to 0.7 m (the factor 0.75 also covers the permitted 0.78 m). ``f`` is
    ``fx_px`` of the camera in the camera calibration, else the nominal focal length. Without a
    camera calibration that applies, the pipeline (``detect_frames``) multiplies the range by
    ``fx_px`` of the default lens over the nominal focal length (section 11.4).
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
