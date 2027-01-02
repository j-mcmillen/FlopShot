"""The calibrations accept the nominal unit of enclosure version 2 (issue #693;
software/docs/unit-geometry-study.md section 2): the camera calibration with a board that stands on
the mat, and the session calibration with the fixture at the places of the ball."""

from __future__ import annotations

import dataclasses
import math

import numpy as np
import pytest
import test_calibration_marked_ball as marked
from board_user import user_pose
from unit_v2_rig import HEIGHT_M, SPACING_M, v2_placement, v2_rig

from flopshot.calibration import fixture_solver as solver
from flopshot.calibration import reach
from flopshot.calibration.board import DEFAULT_BOARD
from flopshot.calibration.board_target import next_target, targets
from flopshot.calibration.guidance import DEFAULT_GUIDANCE, Guidance, check_picture, guidance
from flopshot.calibration.result import CalibrationResult
from flopshot.calibration.solve import DEFAULT_SETTINGS, Picture, calibrate
from flopshot.synth.camcal import BoardPose, pose_matrix, truth_pictures
from flopshot.synth.camera import CameraModel
from flopshot.ui import session_results

#: The board of the bench and the lenses of 1 January 2027 (version 1 of the enclosure).
BOARD = dataclasses.replace(
    DEFAULT_BOARD, cols=9, rows=7, square_m=0.0239, marker_m=0.01793, margin_m=0.007
)
LENS_A = CameraModel(1374.4, 1374.0, 686.9, 373.4, (-0.3887, 0.268, -0.0001, 0.0002, -0.183))
LENS_B = CameraModel(1371.5, 1370.9, 699.3, 352.0, (-0.3773, 0.2025, 0.0002, -0.0006, -0.0726))
RIG = v2_rig(LENS_A, LENS_B)
UP = v2_placement().up_unit_m


def on_the_mat(pose: BoardPose, height_m: float) -> BoardPose:
    """The board cannot go below the mat: the user lifts it until it stands on the mat."""
    (w, h), m = BOARD.size_m, BOARD.margin_m
    edge = np.array([[x, y, 0.0] for x in (-m, w + m) for y in (-m, h + m)])
    while True:
        r, t = pose_matrix(RIG, pose, BOARD)
        if float(((edge @ r.T + t) @ UP).min()) >= -height_m - 1e-4:
            return pose
        pose = dataclasses.replace(pose, v=pose.v - 0.005)


def calibrated(height_m: float, error: float, most: int) -> tuple[Guidance, CalibrationResult]:
    """A user who follows the targets of the app, with the errors of a person."""
    settings = dataclasses.replace(
        DEFAULT_SETTINGS, mechanical_baseline_m=SPACING_M, camera_height_m=height_m
    )
    guide = dataclasses.replace(DEFAULT_GUIDANCE, camera_height_m=height_m)
    rng = np.random.default_rng(0)
    pictures: list[Picture] = []
    state = guidance(pictures, BOARD, settings=settings, guide=guide)
    for n in range(1, most + 1):
        if state.enough:
            break
        found = targets(state, BOARD, None, pictures, spacing_m=SPACING_M, camera_height_m=height_m)
        target = next_target(found, n)
        assert target is not None
        pose = on_the_mat(user_pose(target, rng, f"p{n}", error), height_m)
        (shown,) = truth_pictures(RIG, [pose], BOARD, seed=n)
        if check_picture(shown, pictures, BOARD).useful:
            pictures.append(shown)
            state = guidance(pictures, BOARD, settings=settings, guide=guide)
    return state, calibrate(pictures, BOARD, settings=settings, jackknife=False)


@pytest.mark.parametrize("error", [0.0, 1.0])
@pytest.mark.parametrize("height_m", [HEIGHT_M, 0.135, 0.146])
def test_the_camera_calibration_passes(height_m: float, error: float) -> None:
    """0.146 m: the board and the unit on the same floor."""
    state, result = calibrated(height_m, error, 24)
    assert state.enough, state.text()
    assert not result.refused, [r.text for r in result.refusals()]
    assert result.stereo is not None
    assert result.stereo.baseline_m == pytest.approx(SPACING_M, abs=0.0005)


def test_without_the_margin_of_the_lens_it_never_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    """The fault: the rule asked for the lowest cells, and the board on the mat did not get them."""
    monkeypatch.setattr(reach, "REACH_MARGIN_PX", 0.0)
    state, result = calibrated(HEIGHT_M, 0.0, 26)
    assert not state.enough
    assert "coverage" in {r.code for r in result.refusals()}


@pytest.mark.parametrize(
    ("ball_m", "against_flight_m"), [(0.67, 0.0), (0.67, 0.10), (0.58, 0.10), (0.73, 0.0)]
)
def test_the_session_calibration_passes(
    monkeypatch: pytest.MonkeyPatch, ball_m: float, against_flight_m: float
) -> None:
    """(0.67, 0): the design place of the ball, 0.703 m from camera A: the old limit was 0.702 m."""
    placement = v2_placement(ball_m, against_flight_m)
    monkeypatch.setattr(marked, "place", lambda *args: placement)
    fixture = marked._Fixture(0.0)
    # The light of the real unit: camera B had the grey level 181 at 0.617 m and 140 at 0.772 m.
    gain = 0.47 * (0.617 / math.hypot(ball_m, against_flight_m, HEIGHT_M)) ** 2.9
    result = fixture.solve(gain=gain)
    marked._assert_good(fixture, result)
    assert result.calibration.distance_m == pytest.approx(placement.distance_m, abs=0.001)


def test_the_text_of_a_fixture_at_a_wrong_distance() -> None:
    assert session_results.FIXTURE_DISTANCE_MIN_M == solver.FIXTURE_DISTANCE_MIN_M
    assert session_results.FIXTURE_DISTANCE_MAX_M == solver.FIXTURE_DISTANCE_MAX_M
    far = session_results.code_text("distance_out_of_range", 0.812)
    assert "0.812 m from camera A: too far" in far and "0.50 m to 0.78 m" in far
    assert "nearer to the unit by 5 cm" in far
    near = session_results.code_text("distance_out_of_range", 0.47)
    assert "too near" in near and "away from the unit by 4 cm" in near
    assert "0.50 m to 0.78 m" in session_results.code_text("distance_out_of_range")
