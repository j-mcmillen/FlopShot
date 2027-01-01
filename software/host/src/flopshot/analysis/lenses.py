"""The lens and the pose of each camera, and the designed orientation of the unit (vision-design.md
sections 8.5 and 11.4).

The flight fit, the club step, the spin step and the quality step use them. They were a part of the
position step and of the fit step before the flight fit replaced these steps (issue #627).
"""

from __future__ import annotations

import math
from collections.abc import Mapping

import numpy as np

from flopshot.analysis.calibration import CameraCalibration, CameraModel, SessionCalibration
from flopshot.analysis.default_lens import default_camera_model
from flopshot.analysis.geometry import Pose, pose_of
from flopshot.analysis.types import CAMERAS, IMAGE_HEIGHT_PX, IMAGE_WIDTH_PX, Camera

#: The nominal ``R_unit_fixture`` of camera A (vision-frames.md section 12): camera A level and
#: perpendicular to the target line. ``nominal_r_unit_fixture`` uses it without a pose of
#: camera B.
NOMINAL_R_UNIT_FIXTURE = np.array([[1.0, 0.0, 0.0], [0.0, 0.0, -1.0], [0.0, 1.0, 0.0]])

#: The smallest cosine between the baseline and the X axis of camera A for the designed
#: mounting (the baseline goes to the right in the image of camera A, toward the target).
_BASELINE_COS_MIN = math.sqrt(0.5)


def nominal_r_unit_fixture(
    R_unit_cam_b: np.ndarray | None = None, t_unit_cam_b: np.ndarray | None = None
) -> np.ndarray:
    """The nominal ``R_unit_fixture`` without a session calibration (section 8.5, review of task
    V4-T4): the designed mounting of the unit (assumption A3 of section 15; camera geometry
    study, assumption S2). The baseline is horizontal and along the target line (camera B
    toward the target); the unit is perpendicular to the target line and level: the mean of
    the two optical axes is horizontal and perpendicular to the target line.

    - Fixture +X: the direction of the baseline ``t_unit_cam_b``.
    - Fixture +Y: the mean of the optical axes of the two cameras, without its part along the
      baseline (from the unit toward the player).
    - Fixture +Z: ``X x Y`` (up).

    For parallel cameras this is the orientation of vision-frames.md section 12 (camera A
    perpendicular to the target line). For toed cameras camera A is turned toward the target by
    half the angle between the two axes. Without a valid pose of camera B (values that are not
    finite, a baseline shorter than 1 mm, or a baseline that does not go to the right in the
    image of camera A) the result is ``NOMINAL_R_UNIT_FIXTURE``.
    """
    try:
        r = np.asarray(R_unit_cam_b, dtype=np.float64).reshape(3, 3)
        t = np.asarray(t_unit_cam_b, dtype=np.float64).reshape(3)
    except (TypeError, ValueError):
        return NOMINAL_R_UNIT_FIXTURE
    if not (np.all(np.isfinite(r)) and np.all(np.isfinite(t))):
        return NOMINAL_R_UNIT_FIXTURE
    base = float(np.linalg.norm(t))
    if not base >= 1e-3:
        return NOMINAL_R_UNIT_FIXTURE
    x = t / base
    if x[0] < _BASELINE_COS_MIN:
        return NOMINAL_R_UNIT_FIXTURE
    axis_b = r[:, 2]
    norm_b = float(np.linalg.norm(axis_b))
    if not norm_b > 0.0:
        return NOMINAL_R_UNIT_FIXTURE
    mean = np.array([0.0, 0.0, 1.0]) + axis_b / norm_b
    y = mean - float(mean @ x) * x
    norm_y = float(np.linalg.norm(y))
    if not norm_y > 1e-6 or y[2] <= 0.0:
        return NOMINAL_R_UNIT_FIXTURE
    y /= norm_y
    return np.stack([x, y, np.cross(x, y)], axis=1)


#: The tolerance of the check that ``R_unit_cam_b`` is a rotation (``R^T R = I``, det +1).
_ROTATION_TOL = 1e-6
#: The shortest baseline of a valid pose of camera B (m).
_BASELINE_MIN_M = 1e-3


def _size(value: object) -> tuple[int, int] | None:
    """A valid image size ``(width, height)`` (positive, finite), else ``None``."""
    try:
        w, h = (float(v) for v in value)  # type: ignore[attr-defined]
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(w) and math.isfinite(h)) or w < 1.0 or h < 1.0:
        return None
    return int(w), int(h)


def _valid_model(model: CameraModel) -> bool:
    values = (model.fx_px, model.fy_px, model.cx_px, model.cy_px, *model.dist)
    return all(math.isfinite(float(v)) for v in values) and model.fx_px > 0 and model.fy_px > 0


def _valid_pose(r: np.ndarray, t: np.ndarray) -> bool:
    """A rotation with det +1 and a finite baseline of at least ``_BASELINE_MIN_M``."""
    if not (np.all(np.isfinite(r)) and np.all(np.isfinite(t))):
        return False
    if np.max(np.abs(r.T @ r - np.eye(3))) > _ROTATION_TOL or np.linalg.det(r) <= 0.0:
        return False
    return float(np.linalg.norm(t)) >= _BASELINE_MIN_M


class Lenses:
    """The lens and the pose of each camera that a step can use."""

    def __init__(
        self,
        calibration: CameraCalibration | None,
        session_calibration: SessionCalibration | None,
        image_sizes: Mapping[Camera, tuple[int, int]] | None,
    ) -> None:
        given = dict(image_sizes or {})
        self.models: dict[Camera, CameraModel] = {}
        self.poses: dict[Camera, Pose] = {}
        #: The reason of each camera without a position: ``no_lens`` or ``no_pose``.
        self.missing: dict[Camera, str] = {}
        calibrated: dict[Camera, bool] = {}
        for cam in CAMERAS:
            model = None if calibration is None else calibration.cameras.get(cam)
            if model is not None and not _valid_model(model):
                model = None
            size = (model.width_px, model.height_px) if model is not None else None
            if cam in given:
                size = _size(given[cam])
            elif size is None:
                size = (IMAGE_WIDTH_PX, IMAGE_HEIGHT_PX)
            calibrated[cam] = model is not None and size == (model.width_px, model.height_px)
            if calibrated[cam] and model is not None:
                self.models[cam] = model
            elif size is not None:
                self.models[cam] = default_camera_model(cam, *size)
        self.nominal = not all(calibrated.values())
        stereo = False
        if not self.nominal and calibration is not None:
            t_b = calibration.t_unit_cam_b
            if session_calibration is not None and session_calibration.status != "fail":
                t_b = session_calibration.t_unit_cam_b
            pose_b = pose_of(calibration, "b", t_b)
            stereo = _valid_pose(*pose_b)
            if stereo:
                self.poses["b"] = pose_b
        self.stereo = stereo
        if "a" in self.models:
            self.poses["a"] = (np.eye(3), np.zeros(3))
        else:
            self.missing["a"] = "no_lens"
        if not stereo:
            self.missing["b"] = "no_pose" if "b" in self.models else "no_lens"


def camera_lenses(
    calibration: CameraCalibration | None,
    session_calibration: SessionCalibration | None = None,
    image_sizes: Mapping[Camera, tuple[int, int]] | None = None,
) -> dict[Camera, tuple[CameraModel, Pose]]:
    """The lens and the pose of each camera that a step can use, with the rules of
    ``Lenses`` (the default lens for a camera without a calibration of its image size).
    A camera without a pose (camera B without stereo) is not in the result. The quality step
    uses it for the flag ``club_overlap`` (section 10.1, task V4-T5)."""
    lenses = Lenses(calibration, session_calibration, image_sizes)
    return {
        cam: (lenses.models[cam], lenses.poses[cam])
        for cam in CAMERAS
        if cam in lenses.models and cam in lenses.poses
    }


__all__ = ["NOMINAL_R_UNIT_FIXTURE", "Lenses", "camera_lenses", "nominal_r_unit_fixture"]
