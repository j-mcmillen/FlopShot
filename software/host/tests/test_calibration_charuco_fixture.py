"""The fixture solver with a camera calibration that the ChArUco tool calculated (review of pull
request #202, finding F11; calibration-fixture-spec.md section 15: the synthetic tests of task
V3-T8 include the errors of the camera calibration).

The rig of ``synth.camcal`` (a wide lens with distortion, camera B with a small pitch and roll),
20 board pictures of the fast board renderer, the ChArUco calculation, then the fixture images
rendered with the true lens and solved with the calculated calibration. The errors are
compared with the limits of issue #82 (aim and level 0.2 degrees, distance 5 mm) and the
directions and positions with the truth. About 1 minute: not in the light tier.
"""

from __future__ import annotations

import numpy as np
import pytest

from flopshot.analysis.calibration import CameraCalibration
from flopshot.calibration import benchmark as cal_bench
from flopshot.synth.calibration import synthetic_camera_calibration
from flopshot.synth.camcal import calibration_rig
from flopshot.synth.objects.fixture import DEFAULT_FIXTURE_DEFINITION, FixtureDefinition


@pytest.fixture(scope="module")
def charuco() -> CameraCalibration:
    return cal_bench.charuco_camera_calibration(calibration_rig())


@pytest.fixture(scope="module")
def rows(charuco: CameraCalibration) -> list[cal_bench.CalibrationBenchmarkRow]:
    fdef = FixtureDefinition.from_json(DEFAULT_FIXTURE_DEFINITION)
    return cal_bench.charuco_rows((0.5, 0.7), fdef, camera_calibration=charuco)


def test_the_charuco_calibration_is_not_the_exact_calibration(charuco: CameraCalibration) -> None:
    """The rows use a calculated calibration with real (small) errors, not the truth."""
    cc = charuco
    ex = synthetic_camera_calibration(calibration_rig())
    for cam in ("a", "b"):
        assert cc.cameras[cam].fx_px != ex.cameras[cam].fx_px
        assert abs(cc.cameras[cam].fx_px / ex.cameras[cam].fx_px - 1.0) < 0.005
    assert not np.allclose(cc.t_unit_cam_b, ex.t_unit_cam_b, atol=1e-6)


def test_the_fixture_with_the_charuco_calibration_meets_the_limits(
    rows: list[cal_bench.CalibrationBenchmarkRow],
) -> None:
    assert [r.case for r in rows] == ["fixture_charuco_d0.5", "fixture_charuco_d0.7"]
    for r in rows:
        assert r.camera_calibration == "charuco"
        assert r.detail.startswith("status=ok"), r
        assert r.aim_err_deg is not None and r.aim_err_deg < cal_bench.AIM_LIMIT_DEG
        assert r.level_err_deg is not None and r.level_err_deg < cal_bench.LEVEL_LIMIT_DEG
        assert r.y_axis_err_deg is not None and r.y_axis_err_deg < cal_bench.AIM_LIMIT_DEG
        assert r.distance_err_mm is not None and r.distance_err_mm < cal_bench.DISTANCE_LIMIT_MM
        assert r.position_err_mm is not None and r.position_err_mm < cal_bench.POSITION_LIMIT_MM
        assert r.ball_position_err_max_mm is not None
        assert r.ball_position_err_max_mm < cal_bench.POSITION_LIMIT_MM
        assert r.scale_err_pct is not None and r.scale_err_pct <= cal_bench.SCALE_FREE_LIMIT_PCT
        assert r.passed


def test_the_reported_sigma_covers_the_errors(
    rows: list[cal_bench.CalibrationBenchmarkRow],
) -> None:
    """The error of the aim and of the level is within 3 times the reported uncertainty."""
    for r in rows:
        assert r.aim_sigma_deg is not None and r.aim_sigma_deg > 0
        assert r.level_sigma_deg is not None and r.level_sigma_deg > 0
        assert r.aim_err_deg is not None and r.level_err_deg is not None
        assert r.aim_err_deg <= 3.0 * r.aim_sigma_deg, r
        assert r.level_err_deg <= 3.0 * r.level_sigma_deg, r
