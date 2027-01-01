"""Tests of the calculation of the camera calibration (task V3-T1, issue #75): synthetic sessions
with a known truth (``flopshot.synth.camcal``), the refusal rules, the rotation of 180 degrees
and the result file.

The pictures of these tests are the exact corner positions with a noise of 0.1 px (the error of
the detection on rendered boards, test_calibration_board.py) and only the corners that are in
the image (partial views): fast, at the full image size. The end-to-end test with rendered
pictures is in test_calibration_command.py.
"""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime

import numpy as np
import pytest

from flopshot.calibration.board import DEFAULT_BOARD, BoardSpec
from flopshot.calibration.budget import StereoModel, effects
from flopshot.calibration.detect import Detection, from_points
from flopshot.calibration.result import (
    CalibrationFileError,
    CalibrationMismatch,
    CalibrationResult,
    Optics,
    canonical,
    read_calibration,
    write_calibration,
)
from flopshot.calibration.solve import CalibrationSettings, Picture, calibrate
from flopshot.synth.camcal import (
    LENS_B,
    board_poses,
    calibration_rig,
    truth_pictures,
    turned_lens,
)

WHEN = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
SECOND_BOARD = BoardSpec(
    cols=8, rows=6, square_m=0.025, marker_m=0.018, dictionary="DICT_5X5_100", legacy=True
)

#: The limits of the error against the truth (software/docs/calibration.md section 9). The
#: shot-value limits are half of the bias budget of the tool (0.1 % and 0.1 degrees).
LIMIT_SPEED_PCT = 0.05
LIMIT_ANGLE_DEG = 0.05
LIMIT_FX_PX = 2.0
LIMIT_CXY_PX = 2.5
LIMIT_BASELINE_MM = 0.3
LIMIT_ROTATION_DEG = 0.25


def truth_model(rig) -> StereoModel:
    a, b = rig.camera_a, rig.camera_b
    return StereoModel(
        a.camera_matrix(),
        np.array(a.dist),
        b.camera_matrix(),
        np.array(b.dist),
        rig.R_unit_cam_b,
        rig.t_unit_cam_b,
    )


def rotation_error_deg(r1: np.ndarray, r2: np.ndarray) -> float:
    c = (np.trace(r1.T @ r2) - 1.0) / 2.0
    return float(np.degrees(np.arccos(np.clip(c, -1.0, 1.0))))


@pytest.fixture(scope="module")
def rig():
    return calibration_rig()


@pytest.fixture(scope="module")
def pictures(rig):
    return truth_pictures(rig, board_poses(24))


@pytest.fixture(scope="module")
def main_result(pictures) -> CalibrationResult:
    return calibrate(pictures, DEFAULT_BOARD, created_utc=WHEN)


def assert_near_truth(result: CalibrationResult, rig, *, lens_limits: bool = True) -> None:
    """The errors against the truth are inside the limits of the module. `lens_limits` False:
    the limits of the shot values and of camera B only (a smaller board gives a larger error
    of the principal point, but the fixture removes most of its effect: the budget module)."""
    for cam in ("a", "b"):
        lens, m = result.cameras[cam], rig.model(cam)
        if lens_limits:
            assert abs(lens.fx_px - m.fx_px) < LIMIT_FX_PX, cam
            assert abs(lens.fy_px - m.fy_px) < LIMIT_FX_PX, cam
            assert abs(lens.cx_px - m.cx_px) < LIMIT_CXY_PX, cam
            assert abs(lens.cy_px - m.cy_px) < LIMIT_CXY_PX, cam
        # The error is inside 4 standard deviations of the solver: the sigma is honest.
        for name, truth in (("fx_px", m.fx_px), ("cx_px", m.cx_px), ("cy_px", m.cy_px)):
            value = getattr(lens, name)
            assert abs(value - truth) < 4.0 * lens.sigma[name] + 0.05, (cam, name)
    st = result.stereo
    assert st is not None
    assert abs(st.baseline_m - np.linalg.norm(rig.t_unit_cam_b)) * 1000 < LIMIT_BASELINE_MM
    assert rotation_error_deg(st.R_unit_cam_b, rig.R_unit_cam_b) < LIMIT_ROTATION_DEG
    e = effects(truth_model(rig), result.stereo_model())
    assert abs(e.speed_pct) < LIMIT_SPEED_PCT
    assert abs(e.vla_deg) < LIMIT_ANGLE_DEG
    assert abs(e.hla_deg) < LIMIT_ANGLE_DEG


def test_the_main_session_recovers_the_truth(main_result, rig) -> None:
    r = main_result
    assert r.status == "warning"
    assert [x.code for x in r.reasons] == ["provisional_optics"]
    assert_near_truth(r, rig)
    for cam in ("a", "b"):
        lens = r.cameras[cam]
        # The noise is 0.1 px in x and in y: the RMS of the 2D error is 0.14 px.
        assert 0.12 < lens.rms_px < 0.16
        assert lens.coverage_fraction >= 0.9
        assert lens.views == 24
    assert r.stereo.pairs == 24
    assert r.stereo.epipolar_rms_px < 0.25
    # The uncertainty of the shot values (2 sigma) is inside the budget.
    assert 2 * r.budget_sigma["speed_pct"] < 0.1
    assert 2 * r.budget_sigma["hla_deg"] < 0.1
    assert abs(r.baseline_check["difference_mm"]) < 0.3


def test_the_second_board_recovers_the_truth(rig) -> None:
    pics = truth_pictures(rig, board_poses(24, seed=2), SECOND_BOARD, seed=5)
    r = calibrate(pics, SECOND_BOARD, created_utc=WHEN)
    assert not r.refused, [x.text for x in r.refusals()]
    assert_near_truth(r, rig, lens_limits=False)
    # Partial views: some pictures have only a part of the board.
    assert min(p.corners for p in r.pictures) < SECOND_BOARD.corners_count


def test_the_default_distortion_model_fits_the_wide_lens(main_result, pictures) -> None:
    for cam in ("a", "b"):
        lens = main_result.cameras[cam]
        # No error is left at the edge of the image: the model fits the lens.
        assert lens.rms_outer_px < 1.15 * lens.rms_inner_px
    radial2 = calibrate(
        pictures,
        DEFAULT_BOARD,
        created_utc=WHEN,
        settings=CalibrationSettings(distortion_model="radial2"),
        jackknife=False,
    )
    assert radial2.distortion_model == "radial2"
    assert radial2.cameras["a"].dist[4] == 0.0
    assert {x.code for x in radial2.reasons} == {"provisional_optics", "no_uncertainty"}
    with pytest.raises(ValueError, match="distortion model"):
        CalibrationSettings(distortion_model="fisheye")


def codes(result: CalibrationResult) -> set[str]:
    return {r.code for r in result.refusals()}


def test_too_few_pictures_are_refused(rig) -> None:
    r = calibrate(truth_pictures(rig, board_poses(8)), DEFAULT_BOARD, jackknife=False)
    assert r.refused
    assert "few_pictures" in codes(r)
    assert any("8 usable pictures" in x.text for x in r.refusals())
    with pytest.raises(CalibrationMismatch, match="refused"):
        r.camera_calibration()


def test_three_pictures_give_no_number_that_cannot_be_calculated(rig) -> None:
    """Issue #639: the jackknife has no value for 3 pictures. The text told "by nan%"."""
    r = calibrate(truth_pictures(rig, board_poses(3)), DEFAULT_BOARD)
    assert r.refused and {"few_pictures", "uncertain"} <= codes(r)
    texts = [x.text for x in r.refusals() if x.code == "uncertain"]
    assert not any("nan" in x.text for x in r.reasons), texts
    for text, what in zip(texts, ("speed", "vertical", "horizontal"), strict=True):
        assert what in text and "cannot be calculated from these pictures. Take more" in text


def test_pictures_at_the_centre_only_are_refused(rig) -> None:
    poses = [dataclasses.replace(p, u=0.5, v=0.5) for p in board_poses(24)]
    r = calibrate(truth_pictures(rig, poses), DEFAULT_BOARD, jackknife=False)
    assert codes(r) == {"coverage"}
    text = " ".join(x.text for x in r.refusals())
    assert "top left" in text or "corner" in text


def test_pictures_without_tilt_are_refused(rig) -> None:
    r = calibrate(truth_pictures(rig, board_poses(24, tilt_deg=0.0)), DEFAULT_BOARD)
    assert "no_tilt" in codes(r)
    assert any("tilt the board" in x.text for x in r.refusals())


def replace_detection(pic: Picture, cam: str, det: Detection) -> Picture:
    return Picture(pic.name, {**pic.detections, cam: det})


def test_one_bad_picture_is_named_and_its_removal_gives_a_result(pictures) -> None:
    rng = np.random.default_rng(3)
    bad = list(pictures)
    d = bad[5].detections["a"]
    noisy = d.corners_px + rng.normal(0.0, 1.0, d.corners_px.shape)
    det = from_points(d.name, "a", (d.width_px, d.height_px), d.ids, noisy, DEFAULT_BOARD)
    bad[5] = replace_detection(bad[5], "a", det)
    r = calibrate(bad, DEFAULT_BOARD, jackknife=False)
    outliers = [x for x in r.refusals() if x.code == "outlier"]
    assert [(x.picture, x.camera) for x in outliers] == [(bad[5].name, "a")]
    assert bad[5].name in outliers[0].text
    again = calibrate(bad, DEFAULT_BOARD, jackknife=False, exclude=[bad[5].name])
    assert not again.refused
    assert any(p.rejected == "excluded" for p in again.pictures)


def test_a_wrong_square_size_is_found_by_the_baseline_only(pictures, main_result) -> None:
    """The scale of the calibration comes only from the board numbers: a board printed 10 %
    smaller than its numbers gives a 10 % longer baseline. The lenses do not change, and the
    errors do not show it. The check against the mechanical baseline finds it. The refusal
    limit is the tolerance of the camera bar (2 %); a smaller error gives a warning above 1 %
    and nothing below (the scale check of the fixture must find it)."""
    wrong = DEFAULT_BOARD.scaled(1.1)
    r = calibrate(pictures, wrong, jackknife=False)
    assert codes(r) == {"baseline"}
    assert r.baseline_check["relative"] == pytest.approx(0.10, abs=0.002)
    assert r.cameras["a"].fx_px == pytest.approx(main_result.cameras["a"].fx_px, abs=1e-3)
    assert r.cameras["a"].rms_px == pytest.approx(main_result.cameras["a"].rms_px, abs=1e-6)
    assert (
        "tolerance of the camera bar" in [x for x in r.refusals() if x.code == "baseline"][0].text
    )
    r = calibrate(pictures, DEFAULT_BOARD.scaled(1.03), jackknife=False)
    assert codes(r) == {"baseline"}
    r = calibrate(pictures, DEFAULT_BOARD.scaled(1.015), jackknife=False)
    assert not r.refused and "baseline" in {x.code for x in r.warnings()}
    r = calibrate(pictures, DEFAULT_BOARD.scaled(0.995), jackknife=False)
    assert not r.refused and "baseline" not in {x.code for x in r.reasons}
    # Without a mechanical value no check.
    r = calibrate(
        pictures,
        wrong,
        jackknife=False,
        settings=CalibrationSettings(mechanical_baseline_m=None),
    )
    assert not r.refused and r.baseline_check is None


@pytest.mark.parametrize(("unit_m", "wrong_m"), [(0.25, 0.35), (0.35, 0.25)])
def test_the_expected_camera_spacing_is_that_of_the_unit(unit_m: float, wrong_m: float) -> None:
    """Issue #658: a unit with 350 mm between the cameras."""
    pics = truth_pictures(calibration_rig(baseline_m=unit_m), board_poses(24))
    good = CalibrationSettings(mechanical_baseline_m=unit_m)
    r = calibrate(pics, DEFAULT_BOARD, jackknife=False, settings=good)
    assert not r.refused and "baseline" not in {x.code for x in r.reasons}
    assert r.stereo.baseline_m == pytest.approx(unit_m, abs=0.0005)
    wrong = CalibrationSettings(mechanical_baseline_m=wrong_m)
    r = calibrate(pics, DEFAULT_BOARD, jackknife=False, settings=wrong)
    assert codes(r) == {"baseline"}
    assert f"expected value is {wrong_m * 1000:.1f} mm" in r.refusals()[0].text
    # A wrong board is still found with the value of the unit.
    r = calibrate(pics, DEFAULT_BOARD.scaled(1.03), jackknife=False, settings=good)
    assert codes(r) == {"baseline"}


def test_pairs_that_are_not_taken_at_the_same_time_are_refused(rig, pictures) -> None:
    moved = [
        dataclasses.replace(p, distance_m=p.distance_m + 0.004, tilt_y_deg=p.tilt_y_deg + 0.5)
        for p in board_poses(24)
    ]
    later = truth_pictures(rig, moved, seed=8)
    mixed = [
        Picture(a.name, {"a": a.detections["a"], "b": b.detections["b"]})
        for a, b in zip(pictures, later, strict=True)
    ]
    r = calibrate(mixed, DEFAULT_BOARD, jackknife=False)
    assert "epipolar" in codes(r) and codes(r) <= {"epipolar", "outlier", "high_error"}
    assert r.stereo.epipolar_rms_px > 0.5


def test_a_camera_that_never_sees_the_board_with_the_other_gives_no_stereo(pictures) -> None:
    split = [Picture(p.name + "-a", {"a": p.detections["a"]}) for p in pictures]
    split += [Picture(p.name + "-b", {"b": p.detections["b"]}) for p in pictures]
    r = calibrate(split, DEFAULT_BOARD)
    assert "few_pairs" in codes(r)
    assert r.stereo is None
    assert "both cameras" in " ".join(x.text for x in r.refusals())


def turn_detection(det: Detection) -> Detection:
    w, h = det.width_px, det.height_px
    pts = np.column_stack([w - 1 - det.corners_px[:, 0], h - 1 - det.corners_px[:, 1]])
    return dataclasses.replace(det, corners_px=pts)


def test_turned_images_give_the_turned_values_and_are_refused(pictures, main_result):
    """Both images turned by 180 degrees (for example a wrong rotation setting of the camera
    layer): the calculation gives the turned calibration (the principal point at
    (w - 1 - cx, h - 1 - cy), p1 and p2 with the other sign, the position of camera B turned
    about the optical axis), but camera B is then on the -x side of camera A: the analysis
    expects the upright images, thus the result is refused (vision-frames.md section 4.4)."""
    turned = [
        Picture(p.name, {c: turn_detection(d) for c, d in p.detections.items()}) for p in pictures
    ]
    r = calibrate(turned, DEFAULT_BOARD, rotation={"a": 180, "b": 180}, created_utc=WHEN)
    assert r.rotation == {"a": 180, "b": 180}
    assert codes(r) == {"orientation"}
    assert "left side of camera A" in r.refusals()[0].text
    for cam in ("a", "b"):
        t, m = r.cameras[cam], main_result.cameras[cam]
        assert t.cx_px == pytest.approx(m.width_px - 1 - m.cx_px, abs=0.01)
        assert t.cy_px == pytest.approx(m.height_px - 1 - m.cy_px, abs=0.01)
        assert t.fx_px == pytest.approx(m.fx_px, abs=0.01)
        assert t.dist[2] == pytest.approx(-m.dist[2], abs=1e-6)
        assert t.dist[0] == pytest.approx(m.dist[0], abs=1e-5)
    rz = np.diag([-1.0, -1.0, 1.0])
    np.testing.assert_allclose(
        r.stereo.t_unit_cam_b, rz @ main_result.stereo.t_unit_cam_b, atol=1e-6
    )
    np.testing.assert_allclose(
        r.stereo.R_unit_cam_b, rz @ main_result.stereo.R_unit_cam_b @ rz, atol=1e-6
    )


def test_one_turned_image_is_refused(pictures) -> None:
    """Only the image of camera B turned by 180 degrees: camera B has a roll of about 180
    degrees relative to camera A."""
    turned = [
        Picture(p.name, {c: turn_detection(d) if c == "b" else d for c, d in p.detections.items()})
        for p in pictures
    ]
    r = calibrate(turned, DEFAULT_BOARD, jackknife=False)
    assert "orientation" in codes(r)
    assert abs(r.stereo.angles_deg["roll_deg"]) > 170
    assert any("upside down" in x.text for x in r.refusals() if x.code == "orientation")


def test_a_camera_mounted_upside_down_with_the_rotation_180(rig) -> None:
    """Camera B is mounted upside down and the camera layer turns its frames (rotation 180):
    the frames are upright, the lens values are those of the turned image (turned_lens). The
    result is accepted and belongs to the rotation 180 of camera B only."""
    upside = calibration_rig(lens_b=turned_lens(LENS_B))
    r = calibrate(
        truth_pictures(upside, board_poses(24)),
        DEFAULT_BOARD,
        rotation={"a": 0, "b": 180},
        created_utc=WHEN,
    )
    assert r.rotation == {"a": 0, "b": 180}
    assert not r.refused, [x.text for x in r.refusals()]
    assert_near_truth(r, upside)
    cal = r.camera_calibration(rotations={"a": 0, "b": 180}, sizes={"a": (1280, 800)})
    assert cal.calibration_id == r.calibration_id
    with pytest.raises(CalibrationMismatch, match="rotation 180"):
        r.camera_calibration(rotations={"a": 0, "b": 0})
    with pytest.raises(CalibrationMismatch, match="1280 x 800"):
        r.check_frames(sizes={"b": (640, 400)})
    with pytest.raises(CalibrationMismatch, match="rotation 0"):
        r.check_frames(rotations={"a": 180})


def test_the_analysis_model_has_the_values_of_the_result(main_result) -> None:
    cal = main_result.camera_calibration(rotations={"a": 0, "b": 0})
    a = main_result.cameras["a"]
    assert cal.cameras["a"].fx_px == a.fx_px
    assert cal.cameras["a"].dist == a.dist
    np.testing.assert_array_equal(cal.t_unit_cam_b, main_result.stereo.t_unit_cam_b)
    assert cal.rms_px["b"] == main_result.cameras["b"].rms_px


def test_the_result_file_round_trip_and_the_identifier(main_result, tmp_path) -> None:
    path = write_calibration(main_result, tmp_path)
    assert path.name == "camera_calibration.json"
    back = read_calibration(tmp_path)
    assert back.calibration_id == main_result.calibration_id
    assert back.calibration_id.startswith("cam-") and len(back.calibration_id) == 20
    assert canonical(back.json()) == canonical(json.loads(path.read_text(encoding="utf-8")))
    assert back.with_identifier().calibration_id == main_result.calibration_id
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["format"] == "flopshot-camera-calibration"
    assert data["format_version"] == 1
    assert data["optics"]["state"] == "provisional"
    assert data["rotation"] == {"a": 0, "b": 0}
    # A changed value is refused; verify=False reads it.
    data["cameras"]["a"]["fx_px"] += 1.0
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(CalibrationFileError, match="changed"):
        read_calibration(path)
    assert read_calibration(path, verify=False).cameras["a"].fx_px == data["cameras"]["a"]["fx_px"]
    data["format_version"] = 2
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(CalibrationFileError, match="format_version"):
        read_calibration(path)


def test_the_same_pictures_give_the_same_identifier(pictures, main_result) -> None:
    again = calibrate(pictures, DEFAULT_BOARD, created_utc=WHEN)
    assert again.calibration_id == main_result.calibration_id
    later = dataclasses.replace(main_result, created_utc="2026-12-12T00:00:00.000000Z")
    assert later.with_identifier().calibration_id != main_result.calibration_id
    final = dataclasses.replace(main_result, optics=Optics("final", "filters installed"))
    assert final.with_identifier().calibration_id != main_result.calibration_id


def test_two_pictures_with_one_name_are_an_error(pictures) -> None:
    with pytest.raises(ValueError, match="name"):
        calibrate([pictures[0], pictures[0]], DEFAULT_BOARD)
