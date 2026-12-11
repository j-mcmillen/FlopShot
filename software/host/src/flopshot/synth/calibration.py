"""The calibration input of the analysis for synthetic images (owner decision of Vision 4).

Vision 3 (camera calibration V3-T2, fixture solver V3-T4) does not exist yet. The analysis
takes the camera calibration and the session calibration as INPUT VALUES with the types of
vision-design.md sections 6.5 and 6.6 (``flopshot.analysis.calibration``); it never reads
``truth.json`` (section 4.3). This module is the provider for the benchmark and the tests: it
makes those values from what the synthetic model knows (the rig and the session geometry). It
gives the exact values of the model: a synthetic calibration has no error.

Vision 3 later gives real values to the same types. Nothing in ``flopshot.analysis`` imports
this module.
"""

from __future__ import annotations

from datetime import UTC, datetime

from flopshot.analysis import errors
from flopshot.analysis.calibration import CameraCalibration, CameraModel, SessionCalibration
from flopshot.synth.camera import CAMERAS, StereoRig
from flopshot.synth.camera import CameraModel as SynthCameraModel
from flopshot.synth.geometry import SessionGeometry

#: The identifiers of a synthetic calibration.
SYNTHETIC_CALIBRATION_ID = "synthetic"
SYNTHETIC_SESSION_CALIBRATION_ID = "synthetic"
SYNTHETIC_FIXTURE_ID = "synthetic"
#: A fixed time (no clock time: the same input gives the same result, section 4.3).
SYNTHETIC_CREATED_UTC = datetime(2026, 1, 1, tzinfo=UTC)


def _lens(model: SynthCameraModel) -> CameraModel:
    return CameraModel(
        fx_px=model.fx_px,
        fy_px=model.fy_px,
        cx_px=model.cx_px,
        cy_px=model.cy_px,
        dist=tuple(float(v) for v in model.dist),  # type: ignore[arg-type]
        width_px=model.width_px,
        height_px=model.height_px,
    )


def synthetic_camera_calibration(
    rig: StereoRig, calibration_id: str = SYNTHETIC_CALIBRATION_ID
) -> CameraCalibration:
    """The camera calibration of section 6.5 from the rig of the synthetic model (exact)."""
    return CameraCalibration(
        calibration_id=calibration_id,
        cameras={c: _lens(rig.model(c)) for c in CAMERAS},
        R_unit_cam_b=rig.R_unit_cam_b,
        t_unit_cam_b=rig.t_unit_cam_b,
        rms_px={c: 0.0 for c in CAMERAS},
    )


def synthetic_session_calibration(
    geometry: SessionGeometry,
    rig: StereoRig,
    *,
    calibration_id: str = SYNTHETIC_CALIBRATION_ID,
    session_calibration_id: str = SYNTHETIC_SESSION_CALIBRATION_ID,
    fixture_id: str = SYNTHETIC_FIXTURE_ID,
    created_utc: datetime = SYNTHETIC_CREATED_UTC,
    aim_sigma_deg: float = errors.AIM_SIGMA_FIRST_DEG,
    level_sigma_deg: float = errors.AIM_SIGMA_FIRST_DEG,
) -> SessionCalibration:
    """The session calibration of section 6.6 from the session geometry of the synthetic model.

    The aim, the level, the reference point, the distance and the position of camera B are
    exact. The uncertainties are the first values of the vision design (0.1 degree, section
    10.2), as a fixture solver would report them; the status is ``"ok"`` and the level
    reference is ``"mat"`` (the synthetic mat is level).
    """
    return SessionCalibration(
        session_calibration_id=session_calibration_id,
        calibration_id=calibration_id,
        fixture_id=fixture_id,
        created_utc=created_utc,
        status="ok",
        R_unit_fixture=geometry.R_unit_fixture,
        t_unit_fixture=geometry.t_unit_fixture,
        t_unit_cam_b=rig.t_unit_cam_b,
        distance_m=geometry.distance_m,
        aim_sigma_deg=aim_sigma_deg,
        level_sigma_deg=level_sigma_deg,
        level_reference="mat",
        scale_error_ratio=0.0,
    )
