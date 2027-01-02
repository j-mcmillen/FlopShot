"""The common solution of the camera calibration (``flopshot.calibration.bundle``) and the rules
that use it (issue #679; software/docs/calibration.md sections 2, 6.1 and 6.4)."""

from __future__ import annotations

import dataclasses

import cv2
import numpy as np
import pytest

from flopshot.calibration import bundle, solve
from flopshot.calibration.board import DEFAULT_BOARD, BoardSpec
from flopshot.calibration.budget import StereoModel, effects
from flopshot.calibration.reach import (
    BOARD_MARGIN_M,
    MIN_DISTANCE_M,
    board_margin_m,
    corner_cells,
    coverage_cells,
    required_cells,
)
from flopshot.calibration.solve import CalibrationSettings, Picture, calibrate, empty_regions
from flopshot.synth.camcal import (
    board_poses,
    calibration_rig,
    printed_corner_points,
    truth_pictures,
)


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


def assert_correct_cameras(result, rig, limit: float = 0.05) -> None:
    e = effects(truth_model(rig), result.stereo_model())
    assert max(abs(e.speed_pct), abs(e.vla_deg), abs(e.hla_deg)) < limit, e
    for cam in ("a", "b"):
        assert abs(result.cameras[cam].fx_px - rig.model(cam).fx_px) < 2.5


def codes(result, level: str | None = None) -> set[str]:
    return {r.code for r in result.reasons if level is None or r.level == level}


def with_wrong_corners(pictures, count: int, size_px: float, cameras: str = "ab"):
    """``count`` corners of each picture of each camera moved by ``size_px`` in one direction."""
    rng = np.random.default_rng(679)
    out = []
    for p in pictures:
        dets = dict(p.detections)
        for cam in cameras:
            if cam in dets:
                px = dets[cam].corners_px.copy()
                px[rng.choice(len(px), count, replace=False)] += np.array([size_px, -size_px])
                dets[cam] = dataclasses.replace(dets[cam], corners_px=px)
        out.append(Picture(p.name, dets))
    return out


# ---------------------------------------------------------------------------- the equations


def test_the_lens_model_and_its_derivatives_are_those_of_opencv() -> None:
    lens = np.array([1340.0, 1341.6, 646.3, 394.1, -0.30, 0.12, 0.0006, -0.0004, -0.02])
    rng = np.random.default_rng(1)
    p = np.column_stack([rng.uniform(-0.25, 0.25, (30, 2)), rng.uniform(0.5, 0.8, 30)])
    px, d_lens, d_p = bundle.project(lens, p)
    k = np.array([[lens[0], 0, lens[2]], [0, lens[1], lens[3]], [0, 0, 1.0]])
    want, jac = cv2.projectPoints(p, np.zeros(3), np.zeros(3), k, lens[4:])
    assert np.allclose(px, want.reshape(-1, 2), atol=1e-9)
    assert np.allclose(d_p.reshape(-1, 3), jac[:, 3:6], rtol=1e-7, atol=1e-6)
    assert np.allclose(d_lens.reshape(-1, 9), jac[:, 6:15], rtol=1e-7, atol=1e-6)


# ---------------------------------------------------------------------------- wrong corners


def test_single_wrong_corners_do_not_change_the_result(rig) -> None:
    """The pictures of issue #679: a glare or a fault moves one corner or two by some pixels.
    The pictures stay, the corners are counted, and the cameras are correct."""
    clean = truth_pictures(rig, board_poses(20))
    r = calibrate(with_wrong_corners(clean, 1, 4.0), DEFAULT_BOARD)
    assert not r.refused, [x.text for x in r.refusals()]
    assert_correct_cameras(r, rig)
    wrong = r.capture["wrong_corners"]
    assert wrong["count"] == sum(len(p.detections) for p in clean)
    assert wrong["pictures"]["pair_0001"] == {"a": 1, "b": 1}
    assert max(lens.rms_px for lens in r.cameras.values()) < 0.2
    assert r.stereo.epipolar_rms_px < 0.25


def test_many_wrong_corners_give_a_warning_and_then_a_refusal(rig) -> None:
    clean = truth_pictures(rig, board_poses(16))
    count = {n: with_wrong_corners(clean, n, 4.0, "a") for n in (6, 14)}
    r = calibrate(count[6], DEFAULT_BOARD, jackknife=False)
    assert "wrong_corners" in codes(r, "warning") and not r.refused
    r = calibrate(count[14], DEFAULT_BOARD, jackknife=False)
    (reason,) = [x for x in r.refusals() if x.code == "wrong_corners"]
    assert reason.camera == "a" and "reflect" in reason.text


# ---------------------------------------------------------------------------- the board


def test_a_bent_shrunk_board_with_a_fault_gives_the_correct_cameras(rig) -> None:
    """The print shrinks by 0.2 % more along the rows than along the columns, it is bent by
    0.2 mm, and one corner is 1 mm from its place: the cameras are correct, and the numbers of the
    shape tell it. The mean scale comes from the board numbers (see the next test). The board has
    more corners along the rows, thus its mean scale is 0.02 % small: a limit of 0.08 %."""
    pts = printed_corner_points(scale=(0.999, 1.001), sag_m=0.0002, faults={0: (0.0006, 0.0008)})
    # Turned by 90 degrees in each second picture: a board that is always upright does not show
    # the difference between its shrinkage along the rows and the ratio of fx and fy.
    poses = [
        dataclasses.replace(p, roll_deg=p.roll_deg + 90.0 * (k // 2 % 2))
        for k, p in enumerate(board_poses(24))
    ]
    r = calibrate(truth_pictures(rig, poses, points_m=pts), DEFAULT_BOARD)
    assert not r.refused, [x.text for x in r.refusals()]
    assert_correct_cameras(r, rig, limit=0.08)
    shape = r.capture["board_shape"]
    assert (shape["print_max_row"], shape["print_max_col"]) == (1, 1)
    assert shape["print_max_mm"] == pytest.approx(1.0, abs=0.15)
    assert shape["sag_x_mm"] == pytest.approx(0.2, abs=0.04)
    offsets = np.array(shape["corner_offsets_mm"])
    assert offsets.shape == (DEFAULT_BOARD.corners_count, 3)
    # The corners at the left and the right edge show the shrinkage along the rows.
    grid = offsets[:, 0].reshape(DEFAULT_BOARD.rows - 1, DEFAULT_BOARD.cols - 1)
    width = (DEFAULT_BOARD.cols - 2) * DEFAULT_BOARD.square_m * 1000.0
    assert (grid[1:, -1] - grid[1:, 0]).mean() == pytest.approx(-0.0008 * width, abs=0.03)
    (reason,) = [x for x in r.reasons if x.code == "board_print"]
    assert reason.level == "warning" and "row 1, column 1" in reason.text


def test_an_equal_shrinkage_changes_only_the_scale(rig) -> None:
    """A board that is 0.4 % smaller than its numbers in the two directions: no picture shows it.
    The lenses and the angles are correct, the baseline is 0.4 % too long. With the measured
    square size the baseline is correct."""
    pts = printed_corner_points(scale=(0.996, 0.996))
    pics = truth_pictures(rig, board_poses(20), points_m=pts)
    r = calibrate(pics, DEFAULT_BOARD, jackknife=False)
    e = effects(truth_model(rig), r.stereo_model())
    assert e.speed_pct == pytest.approx(0.4, abs=0.05)
    assert abs(e.vla_deg) < 0.05 and abs(e.hla_deg) < 0.05
    assert_correct_cameras(calibrate(pics, DEFAULT_BOARD.scaled(0.996), jackknife=False), rig)


def test_a_flat_exact_board_gives_the_same_result_with_each_shape(rig) -> None:
    pics = truth_pictures(rig, board_poses(24))
    r = calibrate(pics, DEFAULT_BOARD, jackknife=False)
    flat = calibrate(
        pics, DEFAULT_BOARD, settings=CalibrationSettings(board_shape="flat"), jackknife=False
    )
    e = effects(flat.stereo_model(), r.stereo_model())
    assert max(abs(e.speed_pct), abs(e.vla_deg), abs(e.hla_deg)) < 0.03, e
    assert not {"board_print", "bend"} & codes(r)
    assert r.capture["board_shape"]["print_max_mm"] < 0.1


# ---------------------------------------------------------------------------- the texts


def test_the_epipolar_text_names_the_movement_only_when_the_numbers_show_it(rig) -> None:
    """Pairs of two times: each camera alone agrees with the board. Pictures with a large
    detection error in one pair: each camera alone has the error too."""
    still = truth_pictures(rig, board_poses(20))
    moved = [dataclasses.replace(p, distance_m=p.distance_m + 0.004) for p in board_poses(20)]
    later = truth_pictures(rig, moved, seed=8)
    mixed = [
        Picture(a.name, {"a": a.detections["a"], "b": b.detections["b"]})
        for a, b in zip(still, later, strict=True)
    ]
    r = calibrate(mixed, DEFAULT_BOARD, jackknife=False)
    (reason,) = [x for x in r.reasons if x.code == "epipolar"]
    assert "the board moved between the two pictures" in reason.text
    noisy = truth_pictures(rig, board_poses(20), noise_px=0.6)
    r = calibrate(noisy, DEFAULT_BOARD, jackknife=False)
    (reason,) = [x for x in r.refusals() if x.code == "epipolar"]
    assert "does not come from a movement" in reason.text


# ---------------------------------------------------------------------------- the coverage


def test_the_bench_unit_does_not_need_the_bottom_row() -> None:
    """The unit of 1 January 2027: the cameras 94 mm above the mat."""
    bench = {"focal_px": 1362.0, "principal_row": 364.0}
    need = required_cells((1280, 800), (8, 5), camera_height_m=0.094, **bench)
    assert MIN_DISTANCE_M == 0.4
    assert need.shape == (5, 8) and need[:4].all() and not need[4].any()
    assert required_cells((1280, 800), (8, 5), camera_height_m=None, **bench).all()
    assert required_cells((1280, 800), (8, 5), camera_height_m=0.5, **bench).all()
    cover = np.ones((5, 8), dtype=int)
    cover[4] = 0
    assert empty_regions(cover, need) == []
    assert "bottom left" in empty_regions(cover)


@pytest.mark.parametrize(("lowest_row", "refused"), [(478.0, True), (600.0, False)])
def test_the_lower_corners_of_the_reachable_part_are_necessary(rig, lowest_row, refused) -> None:
    """Finding 2 of the review of pull request 682: with a camera height, no lower corner was
    examined, and pictures without a corner in two of the five rows were accepted."""
    pics = []
    for p in truth_pictures(rig, board_poses(40)):
        dets = {}
        for cam, d in p.detections.items():
            keep = d.corners_px[:, 1] < lowest_row
            if np.count_nonzero(keep) >= 20:
                dets[cam] = dataclasses.replace(d, ids=d.ids[keep], corners_px=d.corners_px[keep])
        pics.append(Picture(p.name, dets))
    low = CalibrationSettings(camera_height_m=0.094)
    r = calibrate(pics, DEFAULT_BOARD, jackknife=False, settings=low)
    assert all(lens.coverage_fraction > 0.7 for lens in r.cameras.values())
    reasons = [x for x in r.refusals() if x.code == "coverage"]
    assert len(reasons) == (2 if refused else 0)
    for reason in reasons:
        assert "each corner of this part" in reason.text and "left" in reason.text
        assert "bottom" not in reason.text


def test_the_region_of_the_coverage_comes_from_the_nominal_lens(rig) -> None:
    """The guidance knows the region before the pictures, and the calculation uses the same one.
    With the solved lens of camera B, the calculation asked for the bottom row, and the guidance
    did not."""
    need, must = coverage_cells((1280, 800), (8, 5), 0.094)
    assert need[:4].all() and not need[4].any()
    assert must == [(0, 0), (0, 7), (3, 0), (3, 7)]
    need, must = coverage_cells((1280, 800), (8, 5), None)
    assert need.all() and must == [(0, 0), (0, 7), (4, 0), (4, 7)]
    # The default board at 120 mm: nominal limit row 638, solved camera B 643; the row starts at 640.
    need, _ = coverage_cells((1280, 800), (8, 5), 0.120, DEFAULT_BOARD)
    assert not need[4].any()
    solved = {"focal_px": rig.camera_b.fy_px, "principal_row": rig.camera_b.cy_px}
    margin = board_margin_m(DEFAULT_BOARD)
    other = required_cells(
        (1280, 800), (8, 5), camera_height_m=0.120, board_margin_m=margin, **solved
    )
    assert other[4].all()


def test_the_margin_of_the_reach_comes_from_the_board(rig) -> None:
    """Finding 4 of the review of pull request 682: the default board has smaller squares than the
    board of the bench, thus it reaches the bottom row at a height of 105 mm."""
    assert board_margin_m(DEFAULT_BOARD) == pytest.approx(0.023)
    assert board_margin_m(BoardSpec(square_m=0.024, margin_m=0.007)) == pytest.approx(
        BOARD_MARGIN_M
    )
    lens = {"focal_px": 1362.0, "principal_row": 364.0, "camera_height_m": 0.133}
    assert not required_cells((1280, 800), (8, 5), **lens)[4].any()
    margin = board_margin_m(DEFAULT_BOARD)
    assert required_cells((1280, 800), (8, 5), board_margin_m=margin, **lens)[4].all()
    # The calculation uses the margin of its board: no corner is in the bottom row.
    poses = [p for p in board_poses(40) if p.v < 0.6]
    pics = []
    for p in truth_pictures(rig, poses):
        dets = {}
        for cam, d in p.detections.items():
            keep = d.corners_px[:, 1] < 638.0
            if np.count_nonzero(keep) >= 20:
                dets[cam] = dataclasses.replace(d, ids=d.ids[keep], corners_px=d.corners_px[keep])
        pics.append(Picture(p.name, dets))
    high = CalibrationSettings(camera_height_m=0.125)
    r = calibrate(pics, DEFAULT_BOARD, jackknife=False, settings=high)
    assert "coverage" in codes(r, "refuse")


def test_the_corner_cells_are_those_of_the_required_part() -> None:
    need = np.ones((5, 8), dtype=bool)
    assert corner_cells(need) == [(0, 0), (0, 7), (4, 0), (4, 7)]
    need[4] = False
    assert corner_cells(need) == [(0, 0), (0, 7), (3, 0), (3, 7)]
    assert corner_cells(np.zeros((5, 8), dtype=bool)) == []


def test_the_coverage_rule_counts_only_the_cells_that_a_board_can_reach(rig) -> None:
    poses = [p for p in board_poses(40) if p.v < 0.6]
    pics = []
    for p in truth_pictures(rig, poses):
        dets = {}
        for cam, d in p.detections.items():
            keep = d.corners_px[:, 1] < 600.0
            if np.count_nonzero(keep) >= 20:
                dets[cam] = dataclasses.replace(d, ids=d.ids[keep], corners_px=d.corners_px[keep])
        pics.append(Picture(p.name, dets))
    r = calibrate(pics, DEFAULT_BOARD, jackknife=False)
    assert "coverage" in codes(r, "refuse")
    low = CalibrationSettings(camera_height_m=0.094)
    r = calibrate(pics, DEFAULT_BOARD, jackknife=False, settings=low)
    assert "coverage" not in codes(r)
    assert r.settings["camera_height_m"] == 0.094
    top = [p for p in pics if all(d.corners_px[:, 1].min() > 200 for d in p.detections.values())]
    r = calibrate(top, DEFAULT_BOARD, jackknife=False, settings=low)
    (reason,) = [x for x in r.refusals() if x.code == "coverage" and x.camera == "a"]
    assert "top left" in reason.text and "bottom" not in reason.text


@pytest.mark.parametrize("height", [0.0, -0.1, float("nan"), 0.0094, 0.0399, 0.501, 94.0])
def test_a_camera_height_outside_the_range_is_an_error(height) -> None:
    with pytest.raises(ValueError, match="camera_height_m"):
        CalibrationSettings(camera_height_m=height)


@pytest.mark.parametrize("height", [0.04, 0.5])
def test_the_ends_of_the_range_of_the_camera_height_are_permitted(height) -> None:
    assert CalibrationSettings(camera_height_m=height).camera_height_m == height


def test_the_option_of_the_command_sets_the_camera_height() -> None:
    from flopshot.calibration import cli

    args = cli.build_parser().parse_args(["solve", "x", "--camera-height-mm", "94"])
    assert cli.settings_from_args(args).camera_height_m == pytest.approx(0.094)
    # 94 mm typed as centimetres (finding 3 of the review of pull request 682).
    args = cli.build_parser().parse_args(["solve", "x", "--camera-height-mm", "9.4"])
    with pytest.raises(ValueError, match="40 mm to 500 mm, not 9.4 mm"):
        cli.settings_from_args(args)
    args = cli.build_parser().parse_args(["solve", "x"])
    assert cli.settings_from_args(args).camera_height_m is None


def test_the_usual_error_sets_the_limit_of_the_wrong_corners() -> None:
    s = CalibrationSettings()
    small = [np.full((20, 2), 0.1), np.array([[0.1, 0.0], [3.0, 0.0]])]
    assert [int(w.sum()) for w in solve._wrong_corners(small, s)] == [0, 1]
    large = [np.full((20, 2), 1.0), np.array([[0.1, 0.0], [3.0, 0.0]])]
    assert [int(w.sum()) for w in solve._wrong_corners(large, s)] == [0, 0]
