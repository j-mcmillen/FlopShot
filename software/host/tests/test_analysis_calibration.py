"""Tests of the common types, the calibration input and the detect context of the analysis
(task V4-T1, issue #83; vision-design.md sections 6, 7.1, 11.2 and 11.3), and of the provider
of the calibration input for synthetic images (``flopshot.synth.calibration``)."""

from __future__ import annotations

import math
import subprocess
import sys

import numpy as np
import pytest

from flopshot.analysis import errors, geometry, types
from flopshot.analysis.calibration import (
    CameraCalibration,
    CameraModel,
    SessionCalibration,
    ball_radius_range_px,
)
from flopshot.analysis.detect.interface import DetectContext
from flopshot.analysis.types import Circle
from flopshot.synth import constants as synth_constants
from flopshot.synth import place_unit, stereo_rig
from flopshot.synth.calibration import (
    SYNTHETIC_CREATED_UTC,
    synthetic_camera_calibration,
    synthetic_session_calibration,
)
from flopshot.synth.sets import profiles


class SessionAt:
    """A session calibration with only the distance (``ball_radius_range_px`` uses only it)."""

    def __init__(self, distance_m: float) -> None:
        self.distance_m = distance_m


def test_the_constants_of_section_6_2_have_one_owner() -> None:
    assert (types.BALL_RADIUS_M, types.FOCAL_NOMINAL_PX) == (0.021335, 1333.3)
    assert (types.IMAGE_WIDTH_PX, types.IMAGE_HEIGHT_PX) == (1280, 800)
    assert (types.DISTANCE_MIN_M, types.DISTANCE_MAX_M) == (0.5, 0.7)
    assert errors.FOCAL_NOMINAL_PX is types.FOCAL_NOMINAL_PX
    assert synth_constants.BALL_RADIUS_M is types.BALL_RADIUS_M
    assert synth_constants.GRAVITY_MPS2 == types.GRAVITY_MPS2 == 9.81


# ---------------------------------------------------------------- section 11.2 and 11.3


def test_the_radius_range_at_0_6_m_is_36_px_to_62_px() -> None:
    lo, hi = ball_radius_range_px(SessionAt(0.6))  # type: ignore[arg-type]
    assert lo == pytest.approx(0.75 * 1333.3 * 0.021335 / 0.6)
    assert hi == pytest.approx(1.3 * 1333.3 * 0.021335 / 0.6)
    assert (round(lo), round(hi)) == (36, 62)  # the example of section 11.2


def test_the_radius_range_without_a_session_calibration_is_30_px_to_74_px() -> None:
    lo, hi = ball_radius_range_px(None)
    assert (round(lo), round(hi)) == (30, 74)  # section 11.3


def test_the_radius_range_follows_the_distance_of_the_session_calibration() -> None:
    # The issue: approximately 41 px at 0.7 m and 57 px at 0.5 m (section 6.2).
    for distance, radius in ((0.5, 57.0), (0.7, 41.0)):
        lo, hi = ball_radius_range_px(SessionAt(distance))  # type: ignore[arg-type]
        assert lo < radius < hi
        assert errors.ball_radius_px(distance) == pytest.approx(radius, abs=0.5)
    near = ball_radius_range_px(SessionAt(0.5))  # type: ignore[arg-type]
    far = ball_radius_range_px(SessionAt(0.7))  # type: ignore[arg-type]
    assert near[0] / far[0] == pytest.approx(0.7 / 0.5)


def test_the_radius_range_uses_the_focal_length_of_the_camera_calibration() -> None:
    cal = CameraCalibration("c1", {"a": CameraModel(fx_px=1400.0), "b": CameraModel()})
    lo_a, _ = ball_radius_range_px(SessionAt(0.6), cal, "a")  # type: ignore[arg-type]
    lo_b, _ = ball_radius_range_px(SessionAt(0.6), cal, "b")  # type: ignore[arg-type]
    assert lo_a / lo_b == pytest.approx(1400.0 / 1333.3)


def test_the_calibration_types_refuse_bad_values() -> None:
    with pytest.raises(ValueError):
        CameraModel(dist=(0.0, 0.0, 0.0))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        CameraModel(fx_px=0.0)
    with pytest.raises(ValueError):
        SessionCalibration(
            "s",
            "c",
            "f",
            SYNTHETIC_CREATED_UTC,
            "ok",
            np.eye(3),
            np.zeros(3),
            np.zeros(3),
            distance_m=0.0,
            aim_sigma_deg=0.1,
            level_sigma_deg=0.1,
        )


# ---------------------------------------------------------------- the provider for synth


def test_the_synthetic_provider_gives_the_exact_geometry_of_the_model() -> None:
    for name in ("default", "study"):
        rig, geometry = profiles.unit(profiles.PROFILES[name], 0.55)
        cam = synthetic_camera_calibration(rig)
        ses = synthetic_session_calibration(geometry, rig)
        assert ses.distance_m == pytest.approx(0.55)
        assert ses.distance_m == pytest.approx(float(np.linalg.norm(ses.t_unit_fixture)))
        np.testing.assert_allclose(ses.R_unit_fixture, geometry.R_unit_fixture)
        np.testing.assert_allclose(ses.t_unit_cam_b, rig.t_unit_cam_b)
        np.testing.assert_allclose(cam.R_unit_cam_b, rig.R_unit_cam_b)
        assert ses.status == "ok" and ses.calibration_id == cam.calibration_id
        assert ses.created_utc == SYNTHETIC_CREATED_UTC  # no clock time
        for c in ("a", "b"):
            assert cam.cameras[c].fx_px == rig.model(c).fx_px
            assert cam.cameras[c].width_px == rig.model(c).width_px
    # The baseline is the length of t_unit_cam_b: 0.10 m (default) and 0.25 m (study).
    rig, _ = profiles.unit(profiles.PROFILES["study"], 0.6)
    baseline = float(np.linalg.norm(synthetic_camera_calibration(rig).t_unit_cam_b))
    assert baseline == pytest.approx(0.25)
    rig = stereo_rig(0.10)
    ses = synthetic_session_calibration(place_unit(0.7), rig)
    lo, hi = ball_radius_range_px(ses, synthetic_camera_calibration(rig), "a")
    assert lo < 1333.3 * 0.021335 / 0.7 < hi


# ---------------------------------------------------------------- section 7.1


def test_the_context_refuses_a_wrong_radius_range() -> None:
    with pytest.raises(ValueError):
        DetectContext("a", 0, 3, 50.0, 40.0)
    with pytest.raises(ValueError):
        DetectContext("a", 0, 3, 0.0, 40.0)
    with pytest.raises(ValueError):
        DetectContext("a", 0, 3, 30.0, math.nan)
    with pytest.raises(ValueError):
        DetectContext("a", 0, -1, 30.0, 40.0)
    assert DetectContext("b", 2, 7, 30.0, 74.0, Circle(1.0, 2.0, 3.0)).tee_zone == Circle(1, 2, 3)


def test_the_analysis_does_not_import_qt() -> None:
    code = (
        "import sys, flopshot.analysis, flopshot.analysis.types, flopshot.analysis.calibration, "
        "flopshot.analysis.detect, flopshot.analysis.errors, flopshot.analysis.geometry; "
        "qt = ('PySide6', 'pyqtgraph', 'shiboken6'); "
        "sys.exit(1 if [m for m in sys.modules if m.split('.')[0] in qt] else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0


def test_the_lens_model_matches_opencv_and_its_inverse_returns_the_point() -> None:
    import cv2

    model = CameraModel(
        fx_px=1373.3,
        fy_px=1370.0,
        cx_px=657.5,
        cy_px=387.5,
        dist=(-0.08, 0.02, 0.001, -0.0005, 0.003),
    )
    rng = np.random.default_rng(3)
    xn, yn = rng.uniform(-0.45, 0.45, 200), rng.uniform(-0.3, 0.3, 200)
    pts = geometry.to_pixels(model, xn, yn)
    k = np.array([[1373.3, 0.0, 657.5], [0.0, 1370.0, 387.5], [0.0, 0.0, 1.0]])
    ref, _ = cv2.projectPoints(
        np.stack([xn, yn, np.ones_like(xn)], axis=1),
        np.zeros(3),
        np.zeros(3),
        k,
        np.array(model.dist),
    )
    assert np.max(np.abs(pts - ref.reshape(-1, 2))) < 1e-9
    dx, dy, dz = geometry.rays_cam(model, pts[:, 0], pts[:, 1])
    assert np.max(np.abs(dx / dz - xn)) < 1e-12
    assert np.max(np.abs(dy / dz - yn)) < 1e-12
    nominal = geometry.nominal_camera_model(640, 400)
    assert (nominal.fx_px, nominal.cx_px, nominal.cy_px) == (666.65, 319.5, 199.5)
    assert not geometry.has_distortion(nominal)
