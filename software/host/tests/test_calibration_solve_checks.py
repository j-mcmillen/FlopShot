"""Tests of the checks of the camera calibration that the review of pull request #201 asked for
(task V3-T1, issue #75; software/docs/calibration.md sections 2 and 6): the bend of the board
(M1), a lens outside the model (M5), the order of the pictures (M7), copies of a picture (U1),
the edge of the image (M8), corners on one line and errors of OpenCV (M4), a mirrored image
(M3), the detection of a steep board (U12) and the distance range.

The pictures are the exact corner positions with a noise of 0.1 px (``truth_pictures``), at the
full image size; two tests render small pictures (``FastBoardRenderer``).
"""

from __future__ import annotations

import dataclasses
import math
from datetime import UTC, datetime

import cv2
import numpy as np
import pytest
from blas_rig import blas_threads, more_blas_threads

from flopshot.calibration import solve
from flopshot.calibration.board import DEFAULT_BOARD
from flopshot.calibration.budget import StereoModel, effects
from flopshot.calibration.detect import detect_board, from_points
from flopshot.calibration.solve import CalibrationSettings, Picture, calibrate
from flopshot.synth.camcal import (
    EquidistantLens,
    FastBoardRenderer,
    board_poses,
    calibration_rig,
    corner_truth,
    printed_corner_points,
    truth_pictures,
)

WHEN = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
#: The limits of the error against the truth: half of the budget (test_calibration_solve.py).
LIMIT_SPEED_PCT = 0.05
LIMIT_ANGLE_DEG = 0.05


@pytest.fixture(scope="module")
def rig():
    return calibration_rig()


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


def codes(result, level: str | None = None) -> set[str]:
    return {r.code for r in result.reasons if level is None or r.level == level}


def assert_shot_values_near(e) -> None:
    assert abs(e.speed_pct) < LIMIT_SPEED_PCT, e
    assert abs(e.vla_deg) < LIMIT_ANGLE_DEG, e
    assert abs(e.hla_deg) < LIMIT_ANGLE_DEG, e


# ---------------------------------------------------------------------------- M1 the bend


@pytest.mark.parametrize("sag_mm", [0.2, 0.5, 1.0])
def test_a_bent_board_is_corrected_and_reported(rig, sag_mm) -> None:
    """A board bent to a cylinder over its width: the result is inside half of the budget and the
    sag is measured. The common solution (issue #679) is not sensitive to a bend: also with a flat
    board (``board_shape`` "flat") the speed error is less than 0.05 %. Before, each lens came from
    its own pictures, and 0.2 mm gave 0.11 %."""
    pics = truth_pictures(rig, board_poses(24), sag_m=sag_mm / 1000.0)
    flat = calibrate(
        pics, DEFAULT_BOARD, settings=CalibrationSettings(board_shape="flat"), jackknife=False
    )
    assert abs(effects(truth_model(rig), flat.stereo_model()).speed_pct) < 0.05
    r = calibrate(pics, DEFAULT_BOARD, created_utc=WHEN)
    assert not r.refused, [x.text for x in r.refusals()]
    assert_shot_values_near(effects(truth_model(rig), r.stereo_model()))
    for cam in ("a", "b"):
        assert abs(r.cameras[cam].fx_px - rig.model(cam).fx_px) < 2.0
        # The shape explains the bend: only the detection error stays.
        assert r.cameras[cam].rms_px < 0.15
    shape = r.capture["board_shape"]
    assert shape["sag_x_mm"] == pytest.approx(sag_mm, abs=0.04)
    assert abs(shape["sag_y_mm"]) < 0.04
    assert shape["bend_sigma_mm"] < 0.03
    # The effect of the shape is the error of the calculation with a flat board.
    assert shape["effect_speed_pct"] == pytest.approx(
        effects(r.stereo_model(), flat.stereo_model()).speed_pct, abs=1e-6
    )
    bent = [x for x in r.reasons if x.code == "board_print"]
    assert len(bent) == (1 if sag_mm > 0.5 else 0)
    if bent:
        assert bent[0].level == "warning" and "flat, stiff plate" in bent[0].text


def test_the_bend_correction_does_not_make_a_flat_board_worse(rig) -> None:
    """A flat board, two noise seeds: the measured bend is near zero, there is no reason
    ``bend``, and the corrected result is as near the truth as the result without the shape
    model (within 0.01 % and 0.01 degrees)."""
    for seed in (7, 8):
        pics = truth_pictures(rig, board_poses(24), seed=seed)
        r = calibrate(pics, DEFAULT_BOARD, jackknife=False)
        flat = calibrate(
            pics, DEFAULT_BOARD, settings=CalibrationSettings(board_shape="flat"), jackknife=False
        )
        assert "bend" not in codes(r)
        assert r.capture["board_shape"]["bend_mm"] < 0.03
        e = effects(truth_model(rig), r.stereo_model())
        e_flat = effects(truth_model(rig), flat.stereo_model())
        assert_shot_values_near(e)
        assert abs(e.speed_pct) < abs(e_flat.speed_pct) + 0.01
        assert abs(e.vla_deg) < abs(e_flat.vla_deg) + 0.01
        assert abs(e.hla_deg) < abs(e_flat.hla_deg) + 0.01
        assert "board_shape" not in flat.capture


def test_a_shape_with_a_large_effect_on_the_shots_is_refused() -> None:
    """The rule on the effect of the bend: a warning above 0.5 times the budget, a refusal above
    5 times; the text names the bend and the flat plate."""
    shape = {"bend_mm": 2.0, "sag_x_mm": 2.0, "sag_y_mm": 0.0}
    shape |= {"effect_vla_deg": 0.0, "effect_hla_deg": 0.0}
    for effect, level in ((0.04, None), (0.06, "warning"), (0.49, "warning"), (0.51, "refuse")):
        reasons = solve._bend_reasons({**shape, "effect_speed_pct": effect}, CalibrationSettings())
        assert [x.level for x in reasons] == ([] if level is None else [level])
    assert "mm out of a plane" in reasons[0].text and "flat, stiff plate" in reasons[0].text


def shrunk(rig, scale, *, turned=False, pairs=24, seed=1, noise_px=0.15, **kwargs):
    """A flat board with another scale along its rows and along its columns. ``turned``: turned by
    90 degrees in one half of the pictures."""
    poses = board_poses(pairs, seed=seed)
    if turned:
        poses = [
            dataclasses.replace(p, roll_deg=p.roll_deg + 90.0 * (k // 2 % 2))
            for k, p in enumerate(poses)
        ]
    points = printed_corner_points(scale=scale)
    pics = truth_pictures(rig, poses, noise_px=noise_px, seed=seed + 50, points_m=points)
    return calibrate(pics, kwargs.pop("board", DEFAULT_BOARD), jackknife=False, **kwargs)


@pytest.mark.parametrize(
    ("scale", "turned", "level"),
    [
        ((0.997, 1.0), False, "warning"),
        ((0.997, 1.0), True, "warning"),
        ((0.995, 1.0), False, "refuse"),
        ((0.99, 1.0), False, "refuse"),
        ((0.99, 1.0), True, "refuse"),
        ((1.0, 0.99), False, "refuse"),
    ],
)
def test_a_board_that_is_small_in_one_direction(rig, scale, turned, level) -> None:
    """Finding 1 of the review of pull request 682: the speed error was 0.24 % to 0.82 %, and the
    result was accepted with the text that the board is bent and that the result is corrected."""
    r = shrunk(rig, scale, turned=turned)
    (reason,) = [x for x in r.reasons if x.code == "board_scale_direction"]
    assert reason.level == level
    assert r.status == ("refused" if level == "refuse" else "warning")
    direction = r.capture["board_shape"]["direction_pct"]
    # The fx / fy of the truth lenses are 0.9988 and 0.9993, not 1.
    assert direction == pytest.approx(100 * (scale[0] / scale[1] - 1), abs=0.12)
    assert ("shorter along the rows" in reason.text) is (direction < 0)
    assert "the ball speed can be wrong" in reason.text
    assert "along the rows and along the columns" in reason.text
    # No other reason gives a false cause or tells that the result is correct.
    assert "bend" not in codes(r)
    for x in r.reasons:
        assert "is corrected for" not in x.text and "flatter" not in x.text


def test_the_mean_square_size_and_turned_pictures_correct_the_speed(rig) -> None:
    """The remedy that the warning tells."""
    before = shrunk(rig, (0.997, 1.0))
    after = shrunk(rig, (0.997, 1.0), turned=True, board=DEFAULT_BOARD.scaled(0.9985))
    assert abs(effects(truth_model(rig), before.stereo_model()).speed_pct) > 0.2
    assert_shot_values_near(effects(truth_model(rig), after.stereo_model()))


@pytest.mark.parametrize("pairs", [12, 20, 34])
def test_a_correct_board_has_no_reason_about_its_directions(rig, pairs) -> None:
    for seed in range(1, 11):
        r = shrunk(rig, (1.0, 1.0), pairs=pairs, seed=seed, noise_px=0.2)
        assert not {"board_scale_direction", "board_places", "bend"} & codes(r), seed
        assert abs(r.capture["board_shape"]["direction_pct"]) < 0.12


def test_the_limits_of_the_difference_between_the_directions() -> None:
    s = CalibrationSettings()
    for value, level in (
        (math.nan, None),
        (0.149, None),
        (-0.151, "warning"),
        (0.399, "warning"),
        (-0.401, "refuse"),
    ):
        reasons = solve._direction_reasons(value, s)
        assert [x.level for x in reasons] == ([] if level is None else [level])


def test_the_reason_of_the_shape_tells_its_cause() -> None:
    """The effect of the shape comes from the bend or from the places of the corners."""
    shape = {"bend_mm": 0.02, "sag_x_mm": 0.0, "sag_y_mm": 0.0, "print_rms_mm": 0.2}
    shape |= {"effect_speed_pct": 0.2, "effect_vla_deg": 0.0, "effect_hla_deg": 0.0}
    s = CalibrationSettings()
    (bend,) = solve._bend_reasons(shape, s, 0.2)
    (places,) = solve._bend_reasons(shape, s, 0.9)
    assert bend.code == "bend" and "corrected for the bend" in bend.text
    assert places.code == "board_places" and "the board is bent" not in places.text
    assert "flatter" not in places.text and "measure the square size" in places.text
    (open_error,) = solve._bend_reasons(shape, s, 0.9, corrected=False)
    assert "corrected" not in open_error.text


def test_an_uncertain_result_with_high_errors_does_not_blame_the_movement() -> None:
    """The refused pictures of issue #679: the cause was single wrong corners, and the text named
    a bent or moving board."""
    s = CalibrationSettings()
    sigma = {"speed_pct": 0.2, "vla_deg": 0.01, "hla_deg": 0.01}
    (plain,) = solve._budget_reasons(sigma, s, errors_high=False)
    (high,) = solve._budget_reasons(sigma, s, errors_high=True)
    assert plain.code == high.code == "uncertain"
    assert "Take more pictures" in plain.text
    assert "do not help" in high.text
    assert "moved" not in high.text and "bent" not in high.text


@pytest.mark.parametrize(
    ("two_sigma", "level"),
    [
        (0.099, None),
        (0.101, "warning"),
        (0.299, "warning"),
        (0.301, "refuse"),
        (math.nan, "refuse"),
    ],
)
def test_the_target_and_the_limit_of_the_uncertainty(two_sigma, level) -> None:
    """Owner decision of issue #679: 0.1 is the target, above it a warning; above 0.3 refused."""
    for key in ("speed_pct", "vla_deg", "hla_deg"):
        sigma = {"speed_pct": 0.0, "vla_deg": 0.0, "hla_deg": 0.0, key: two_sigma / 2.0}
        reasons = solve._budget_reasons(sigma, CalibrationSettings())
        assert [r.level for r in reasons] == ([] if level is None else [level])


# ---------------------------------------------------------------------------- M5 the lens


class EquidistantReference:
    """The truth of a rig with equidistant lenses for ``budget.effects`` (it needs
    ``project`` and the position of camera B)."""

    def __init__(self, rig, lenses) -> None:
        self.rig, self.lenses = rig, lenses
        self.R_unit_cam_b, self.t_unit_cam_b = rig.R_unit_cam_b, rig.t_unit_cam_b

    def project(self, cam: str, p_unit: np.ndarray) -> np.ndarray:
        return self.lenses[cam].project_cam(self.rig.to_cam(cam, np.asarray(p_unit)))


def test_a_lens_outside_the_model_gives_the_shot_values(rig) -> None:
    """The truth lens is an equidistant fisheye (r = f theta) at the real field of view (55
    degrees), not the 5-coefficient model of the solver. The model absorbs it: the error at the
    edge is the error at the centre, and the shot values are inside half of the budget."""
    lenses = {
        c: EquidistantLens(
            rig.model(c).fx_px, rig.model(c).fy_px, rig.model(c).cx_px, rig.model(c).cy_px
        )
        for c in ("a", "b")
    }
    assert 50 < lenses["a"].field_of_view_deg() < 60
    r = calibrate(truth_pictures(rig, board_poses(24), lenses=lenses), DEFAULT_BOARD)
    assert not r.refused, [x.text for x in r.refusals()]
    assert "edge_error" not in codes(r)
    for cam in ("a", "b"):
        lens = r.cameras[cam]
        assert lens.rms_px < 0.16
        assert lens.rms_outer_px < 1.15 * lens.rms_inner_px
    assert_shot_values_near(effects(EquidistantReference(rig, lenses), r.stereo_model()))


# ---------------------------------------------------------------------------- M7, U1


def test_the_order_of_the_pictures_does_not_change_the_result(rig) -> None:
    pics = truth_pictures(rig, board_poses(16))
    r = calibrate(pics, DEFAULT_BOARD, created_utc=WHEN, jackknife=False)
    back = calibrate(list(reversed(pics)), DEFAULT_BOARD, created_utc=WHEN, jackknife=False)
    assert back.calibration_id == r.calibration_id
    assert back.cameras["a"].fx_px == r.cameras["a"].fx_px


def test_copies_of_the_pictures_do_not_make_the_uncertainty_smaller(rig) -> None:
    """The case of the review: 12 different pairs, each 3 times. The copies are named and
    not used: the uncertainty is that of the 12 pairs once."""
    pics = truth_pictures(rig, board_poses(12))
    once = calibrate(pics, DEFAULT_BOARD, created_utc=WHEN)
    copies = [Picture(p.name + "_copy1", p.detections) for p in pics]
    copies += [Picture(p.name + "_copy2", p.detections) for p in pics]
    three = calibrate(pics + copies, DEFAULT_BOARD, created_utc=WHEN)
    assert three.budget_sigma == once.budget_sigma
    assert three.cameras["a"].views == once.cameras["a"].views == 12
    assert codes(three) == codes(once) | {"copies"}
    text = [x for x in three.reasons if x.code == "copies"][0].text
    assert text.startswith("24 pictures") and "pair_0001_copy1 (= pair_0001)" in text
    rejected = {p.name: p.rejected for p in three.pictures if p.camera == "a"}
    assert rejected["pair_0001_copy2"] == "copy" and rejected["pair_0001"] is None


def test_copies_with_fewer_corners_do_not_count(rig) -> None:
    """Finding 2 of the review of pull request 537: the board did not move, but camera A found
    only a part of the corners, or not the board."""
    pics = truth_pictures(rig, board_poses(13))
    copies = []
    for k, p in enumerate(pics[:11]):
        dets = dict(p.detections)
        if len(dets) == 2 and k % 3 == 0:
            del dets["a"]
        elif "a" in dets:
            d, n = dets["a"], max(12, dets["a"].count // 2)
            dets["a"] = dataclasses.replace(d, ids=d.ids[:n], corners_px=d.corners_px[:n])
        copies.append(Picture(f"zcopy_{k:02d}", dets))
    once = calibrate(pics, DEFAULT_BOARD, created_utc=WHEN)
    more = calibrate(pics + copies, DEFAULT_BOARD, created_utc=WHEN)
    assert more.budget_sigma == once.budget_sigma
    assert codes(more) == codes(once) | {"copies"}
    assert more.stereo.pairs == once.stereo.pairs


def test_twenty_copies_of_one_picture_are_refused_without_a_baseline_reason(rig) -> None:
    pic = truth_pictures(rig, board_poses(1))[0]
    r = calibrate([Picture(f"p{i:02d}", pic.detections) for i in range(20)], DEFAULT_BOARD)
    assert codes(r, "refuse") == {"few_pictures", "few_pairs"}
    assert "baseline" not in codes(r)
    assert any("19 copies are not counted" in x.text for x in r.refusals())


# ---------------------------------------------------------------------------- M8, distance


def test_the_edge_of_the_image_is_sixty_percent_of_the_half_diagonal() -> None:
    size = (1280, 800)
    pts = np.array([[639.5, 0.0], [0.0, 399.5], [0.0, 0.0], [1279.0, 799.0], [639.5, 399.5]])
    # The centre of the top edge is 53 % of the half diagonal from the centre: not the edge.
    # The centre of the left edge is 85 %: the edge.
    assert solve._edge_mask(pts, size).tolist() == [False, True, True, True, False]


def test_all_the_boards_at_one_distance_give_a_warning(rig) -> None:
    poses = [dataclasses.replace(p, distance_m=0.6) for p in board_poses(24)]
    r = calibrate(truth_pictures(rig, poses), DEFAULT_BOARD, jackknife=False)
    assert "one_distance" in codes(r, "warning")
    normal = calibrate(truth_pictures(rig, board_poses(24)), DEFAULT_BOARD, jackknife=False)
    assert "one_distance" not in codes(normal)


# ---------------------------------------------------------------------------- M4, M3


def test_corners_on_a_diagonal_are_one_line(rig) -> None:
    ids = np.array([0, 11, 22, 33, 44, 55, 66, 77])  # (i, i) of the 10 x 8 corners
    pts = np.column_stack([100.0 + 30.0 * np.arange(8), 100.0 + 30.0 * np.arange(8)])
    det = from_points("diag", "a", (1280, 800), ids, pts, DEFAULT_BOARD)
    assert det.reason == "one_line"
    two_rows = np.array([0, 1, 2, 3, 10, 11, 12, 13])
    det = from_points("rows", "a", (1280, 800), two_rows, pts, DEFAULT_BOARD)
    assert det.reason is None
    # The diagonal picture in a calculation: not used, no exception.
    pics = truth_pictures(rig, board_poses(24))
    d = pics[0].detections["a"]
    bad = from_points(d.name, "a", (1280, 800), ids, pts, DEFAULT_BOARD)
    pics[0] = Picture(pics[0].name, {**pics[0].detections, "a": bad})
    r = calibrate(pics, DEFAULT_BOARD, jackknife=False)
    assert [p.rejected for p in r.pictures if p.name == d.name and p.camera == "a"] == ["one_line"]


def test_an_error_of_opencv_is_a_refusal_that_names_the_step(rig, monkeypatch) -> None:
    pics = truth_pictures(rig, board_poses(16))

    real = solve.solve_bundle

    def broken(*args, joined, **kwargs):
        if joined:
            raise np.linalg.LinAlgError("Singular matrix")
        return real(*args, joined=joined, **kwargs)

    monkeypatch.setattr(solve, "solve_bundle", broken)
    r = calibrate(pics, DEFAULT_BOARD, jackknife=False)
    failed = [x for x in r.refusals() if x.code == "failed"]
    assert len(failed) == 1 and "the position of camera B" in failed[0].text
    assert r.stereo is None
    assert set(r.cameras) == {"a", "b"}  # the lenses are there without the position of camera B

    def broken_lens(*_args, **_kwargs):
        raise cv2.error("OpenCV(5.1.0) (-215:Assertion failed) test in function 'x'")

    monkeypatch.setattr(solve, "_calibrate_lens", broken_lens)
    r = calibrate(pics, DEFAULT_BOARD, jackknife=False)
    texts = [x.text for x in r.refusals() if x.code == "failed"]
    assert len(texts) == 2 and "the lens of camera A" in texts[0] and not r.cameras


def test_a_mirrored_image_names_the_mirror() -> None:
    """A mirrored picture: some mirrored markers are read as other markers, but no corner is
    found. The reason tells a mirrored image or wrong board numbers."""
    small = calibration_rig(0.5)
    pose = board_poses(2)[1]
    image = FastBoardRenderer(small).image(pose.camera, pose)
    assert detect_board(image, DEFAULT_BOARD).accepted
    det = detect_board(np.ascontiguousarray(image[:, ::-1]), DEFAULT_BOARD)
    assert det.reason == "no_corners" and det.markers >= 2
    assert "mirrored" in det.reason_text and "board numbers" in det.reason_text
    wrong = dataclasses.replace(DEFAULT_BOARD, cols=9, rows=7)
    assert detect_board(image, wrong).reason == "no_corners"


# ---------------------------------------------------------------------------- U12


@pytest.mark.parametrize(
    ("name", "cam"), [("pair_0004", "a"), ("pair_0013", "b"), ("pair_0026", "a")]
)
def test_a_steep_board_is_detected_at_the_truth(rig, name, cam) -> None:
    """Three pictures of the plan ``board_poses(60, seed=5)`` with a tilt of 32 to 48 degrees
    at 0.6 m to 0.9 m (full size). The corner window of ``cornerSubPix`` reached the markers
    there: an error of 0.37 px to 0.53 px RMS, and the pictures were outliers. Now each corner
    is near the truth."""
    poses = board_poses(60, seed=5)
    k = [p.name for p in poses].index(name)
    image = FastBoardRenderer(rig).image(cam, poses[k], seed=2 * k + "ab".index(cam))
    det = detect_board(image, DEFAULT_BOARD, name=name, camera=cam)
    assert det.accepted
    ids, xy = corner_truth(rig, poses[k])[cam]
    truth = dict(zip(ids.tolist(), xy, strict=True))
    err = np.array(
        [np.linalg.norm(p - truth[i]) for i, p in zip(det.ids, det.corners_px, strict=True)]
    )
    assert np.sqrt(np.mean(err**2)) < 0.25
    assert err.max() < 1.0


def test_the_calibration_uses_one_blas_thread(rig, monkeypatch) -> None:
    """Each caller of ``calibrate`` gets the limit, and the limit ends with it (issue #374)."""
    seen: list[list[int]] = []
    real = solve.solve_bundle

    def spy(*args, **kwargs):
        seen.append(blas_threads())
        return real(*args, **kwargs)

    monkeypatch.setattr(solve, "solve_bundle", spy)
    with more_blas_threads() as before:
        calibrate(truth_pictures(rig, board_poses(8)), DEFAULT_BOARD, jackknife=False)
        assert blas_threads() == before
    assert seen
    assert all(n == 1 for threads in seen for n in threads)
