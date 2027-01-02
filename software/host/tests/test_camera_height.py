"""The height of the cameras above the mat (issue #679): the guidance and the targets ask only for
the places that a board on the mat can get, and the core gives the entered value to them. The
warning for a dark camera at the start of the pictures (issue #680)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from board_user import user_pose
from test_board_capture import BoardRig, Images, paused
from test_board_target import sight_at

from flopshot.calibration import guidance as guidance_module
from flopshot.calibration.board import DEFAULT_BOARD
from flopshot.calibration.board_target import COVER_BAND_M, LOW_BAND_M, changes, targets
from flopshot.calibration.guidance import (
    DEFAULT_GUIDANCE,
    NOMINAL_FOCAL_PX,
    Guidance,
    guidance,
    with_camera_height,
)
from flopshot.calibration.reach import corner_cells, required_cells
from flopshot.calibration.solve import DEFAULT_SETTINGS, CalibrationSettings, Picture, calibrate
from flopshot.core import board_capture as core_capture
from flopshot.core import commands as cmd
from flopshot.synth.camcal import FastBoardRenderer, board_poses, calibration_rig, truth_pictures

#: The bench of 1 January 2027.
HEIGHT_M = 0.094
GRID = DEFAULT_SETTINGS.grid
SIZE = (1280, 800)
NEED = replace(DEFAULT_GUIDANCE, camera_height_m=HEIGHT_M)


def guide_of(pictures: list[Picture], height_m: float | None = HEIGHT_M) -> Guidance:
    guide = replace(DEFAULT_GUIDANCE, camera_height_m=height_m)
    return guidance(pictures, DEFAULT_BOARD, guide=guide)


@pytest.fixture(scope="module")
def pictures() -> list[Images]:
    poses = board_poses(2, seed=3)
    return [images for _, images in FastBoardRenderer(calibration_rig()).pictures(poses, seed=1)]


@pytest.fixture
def t(tmp_path: Path) -> BoardRig:
    return BoardRig(tmp_path)


# ====================================================================== the places


def test_the_cells_below_the_mat_are_not_required() -> None:
    lens = {"focal_px": 1362.0, "principal_row": 364.0}  # the solved lens of the bench
    needed = required_cells(SIZE, GRID, camera_height_m=HEIGHT_M, **lens)
    assert needed.shape == (5, 8) and needed[:4].all() and not needed[4].any()
    assert required_cells(SIZE, GRID, camera_height_m=None, **lens).all()
    assert required_cells(SIZE, GRID, camera_height_m=0.25, **lens).all()
    assert corner_cells(needed) == [(0, 0), (0, 7), (3, 0), (3, 7)]


def test_the_guidance_never_asks_for_a_cell_below_the_mat() -> None:
    """Without the height it asks for the bottom corners, as before."""
    for height, regions in ((HEIGHT_M, False), (None, True)):
        guide = guide_of([], height)
        assert ("bottom left" in guide.text()) is regions
        for camera in "ab":
            state = guide.cameras[camera]
            assert all(state.required[4]) is regions and all(state.required[3])
            assert ("bottom right" in state.empty) is regions
        cells = {c for x in targets(guide, DEFAULT_BOARD, camera_height_m=height) for c in x.cells}
        assert any(row == 4 for row, _ in cells) is regions
        assert {(0, 0), (0, 7), (3, 0), (3, 7)} <= cells


def test_the_coverage_is_done_without_the_bottom_cells() -> None:
    made = targets(guide_of([]), DEFAULT_BOARD, camera_height_m=HEIGHT_M)
    poses = [user_pose(x, name=f"p{n}") for n, x in enumerate(made) if x.kind == "coverage"]
    shown = truth_pictures(calibration_rig(), poses)
    with_height, without = guide_of(shown), guide_of(shown, None)
    for camera in "ab":
        state = with_height.cameras[camera]
        assert state.coverage_done and state.corners_covered and not state.empty
        assert state.coverage_fraction == 1.0
        assert not without.cameras[camera].coverage_done


@pytest.fixture(scope="module")
def no_bottom() -> list[Picture]:
    """26 pairs with no corner in the bottom row of cells. The principal point of the lens of camera
    A is 20 px lower than the centre of the image: the scene of the review of pull request 682."""
    rig = calibration_rig()
    rig = replace(rig, camera_a=replace(rig.camera_a, cy_px=420.0))
    shown = []
    for p in truth_pictures(rig, board_poses(26, seed=3)):
        dets = {}
        for c, d in p.detections.items():
            keep = d.corners_px[:, 1] < 639.0
            if np.count_nonzero(keep) >= 20:  # fewer corners can be on one line
                dets[c] = replace(d, ids=d.ids[keep], corners_px=d.corners_px[keep])
        shown.append(Picture(p.name, dets))
    return shown


@pytest.mark.parametrize(
    ("height_m", "done"), [(0.094, True), (0.120, True), (0.125, False), (0.130, False)]
)
def test_the_guidance_and_the_calculation_ask_for_the_same_cells(
    no_bottom: list[Picture], height_m: float, done: bool
) -> None:
    """Else the pictures have no end: the guidance has all its cells, and the calculation refuses
    the pictures because of other ones."""
    guide = guide_of(no_bottom, height_m)
    settings = with_camera_height(DEFAULT_SETTINGS, height_m)
    result = calibrate(no_bottom, DEFAULT_BOARD, settings=settings, jackknife=False)
    refused = any(r.code == "coverage" for r in result.refusals())
    for camera in "ab":
        assert guide.cameras[camera].coverage_done is done
    assert refused is not done and guide.enough is done
    made = targets(guide, DEFAULT_BOARD, camera_height_m=height_m)
    assert any(row == 4 for x in made for row, _ in x.cells) is not done


def test_the_region_depends_on_the_board() -> None:
    """Large squares: the lowest corners are higher above the mat."""
    large = replace(DEFAULT_BOARD, square_m=0.030, marker_m=0.022)
    for board, needed in ((DEFAULT_BOARD, True), (large, False)):
        guide = replace(DEFAULT_GUIDANCE, camera_height_m=0.125)
        state = guidance([], board, guide=guide)
        assert all(state.cameras["a"].required[4]) is needed
        (x, *_) = targets(state, board, camera_height_m=0.125)
        assert x.corner_above_mat_m == pytest.approx(board.square_m + board.margin_m)


def test_the_trial_calculation_has_the_height_of_the_guidance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Else it refuses pictures with the coverage that the guidance asked for, without an end. The
    setting of the calculation can come later than this test (``with_camera_height``)."""
    asked: list[float | None] = []

    def spied(settings: CalibrationSettings, height_m: float | None) -> CalibrationSettings:
        asked.append(height_m)
        return settings

    monkeypatch.setattr(guidance_module, "with_camera_height", spied)
    guide_of([])
    assert asked == [HEIGHT_M]


@pytest.mark.parametrize("height_m", [HEIGHT_M, 0.15])
def test_no_box_is_below_the_mat(height_m: float) -> None:
    for target in targets(guide_of([], height_m), DEFAULT_BOARD, camera_height_m=height_m):
        mat = 399.5 + NOMINAL_FOCAL_PX * height_m / target.distance_m
        x0, y0, x1, y1 = target.box_px
        assert y1 <= mat + 0.1 and -0.5 <= x0 < x1 <= 1279.5
        # The top can only be outside when the board is higher than the place above the mat.
        assert y0 >= -0.5


def test_a_low_place_never_tells_to_move_away_or_below_the_mat() -> None:
    made = targets(guide_of([]), DEFAULT_BOARD, camera_height_m=HEIGHT_M)
    low = next(x for x in made if (3, 0) in x.cells and x.camera == "a")
    assert low.distance_band_m == LOW_BAND_M
    assert low.text.endswith("on the mat, 0.55 m from the unit or nearer.")
    assert "show the board in the left of the picture" in low.text  # the page turns the side

    def on_the_mat(distance_m: float) -> tuple[str, ...]:
        px = NOMINAL_FOCAL_PX / distance_m
        bottom = 399.5 + px * (HEIGHT_M - 0.007)
        y0 = bottom - DEFAULT_BOARD.size_m[1] * px
        return changes(low, sight_at(20, y0, distance_m), GRID)

    assert on_the_mat(0.55) == on_the_mat(0.36) == on_the_mat(0.31) == ()
    codes = on_the_mat(0.95)  # before: "down", into the mat
    assert "nearer" in codes and "down" not in codes
    # A board that is held above the mat can go down.
    assert changes(low, sight_at(20, 20, 0.60), GRID) == ("down",)
    # A high place keeps its band, and without the height a low place has the larger one too.
    high = next(x for x in made if (0, 0) in x.cells)
    assert high.distance_band_m == COVER_BAND_M
    before = next(x for x in targets(guide_of([], None), DEFAULT_BOARD) if (4, 0) in x.cells)
    assert before.distance_band_m == LOW_BAND_M
    assert "farther" not in changes(before, sight_at(9.5, 250, 0.36), GRID)


# ====================================================================== the core


def height(t: BoardRig) -> float | None:
    capture = t.board._capture
    assert capture is not None
    assert with_camera_height(capture.settings, capture.guide.camera_height_m) == capture.settings
    return capture.guide.camera_height_m


def test_the_start_gives_the_height_to_the_guidance_and_the_targets(t: BoardRig) -> None:
    t.begin()
    assert height(t) is None
    t.core.handle(cmd.EndBoardCapture())
    t.begin(camera_height_m=HEIGHT_M, trigger="still")
    assert height(t) == HEIGHT_M
    event = t.last()
    assert not any(event.coverage["a"].required[4])
    assert event.target is not None and event.target.camera_height_m == HEIGHT_M


def test_continue_and_calculate_use_the_new_height(t: BoardRig, pictures: list[Images]) -> None:
    paused(t, pictures)
    t.core.handle(cmd.EndBoardCapture(True, camera_height_m=HEIGHT_M))
    t.rig.run_jobs()
    assert height(t) == HEIGHT_M
    assert "height of the cameras above the mat: 94 mm" in t.rig.messages("info")[-1]
    t.core.handle(cmd.EndBoardCapture(True))  # no value: no change
    t.rig.run_jobs()
    assert height(t) == HEIGHT_M
    t.begin(resume=True, camera_height_m=0.0)
    assert height(t) is None and "above the mat: not known" in t.last().text


@pytest.mark.parametrize("value", [-0.1, 0.03, 0.51, 94.0, float("nan")])
def test_a_height_out_of_the_range_is_refused(t: BoardRig, value: float) -> None:
    t.begin(camera_height_m=value)
    assert t.board.phase == "off" and "must be 40 mm to 500 mm" in t.last().text


# ====================================================================== the light of the cameras


def light(t: BoardRig, flashes: int, a: int, b: int) -> None:
    images = {c: np.full((800, 1280), level, dtype=np.uint8) for c, level in (("a", a), ("b", b))}
    flash(t, flashes, images)


def flash(t: BoardRig, flashes: int, images: dict[str, np.ndarray]) -> None:
    for _ in range(flashes):
        t.wait(0.105)
        now = t.core.now_ns()
        # Camera B has its frame 4 ms later, in its own event.
        for c, late in (("a", 0), ("b", 4_000_000)):
            t.core.on_lit_watch_images(((c, now + late, images[c]),))  # type: ignore[arg-type]


def test_a_dark_camera_gives_one_warning_at_the_start(
    t: BoardRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[tuple[list[float], list[float]]] = []

    def rule(a: list[float], b: list[float], **_: object) -> str | None:
        asked.append((a, b))
        return "Camera B is dark." if sum(b) < 0.5 * sum(a) else None

    monkeypatch.setattr(core_capture, "light_warning", rule)
    t.begin(start_delay_s=10.0)
    light(t, core_capture.LIGHT_PAIRS - 1, 20, 8)
    assert not asked and t.last().light_warning == ""
    light(t, 10, 20, 8)
    assert asked == [([20.0] * core_capture.LIGHT_PAIRS, [8.0] * core_capture.LIGHT_PAIRS)]
    assert t.last().light_warning == "Camera B is dark." and t.last().phase == "start"
    assert t.rig.messages("warning").count("Camera B is dark.") == 1
    # The next start examines the light again.
    t.core.handle(cmd.EndBoardCapture())
    t.begin(start_delay_s=10.0)
    light(t, core_capture.LIGHT_PAIRS, 20, 18)
    assert len(asked) == 2 and t.last().light_warning == ""


def board_picture(part: float, light: float = 1.0) -> np.ndarray:
    """A bright area in this part of the picture, and 3 grey levels behind it."""
    image = np.full((800, 1280), 3.0)
    image[:, : round(1280 * part)] = 100.0
    return np.round(image * light).astype(np.uint8)


def test_the_part_of_the_board_in_the_pictures_gives_no_warning(t: BoardRig) -> None:
    """The scene of the review of pull request 682: two good cameras."""
    t.begin(start_delay_s=10.0)
    flash(t, 22, {"a": board_picture(0.44), "b": board_picture(0.25)})
    assert t.last().light_warning == ""
    t.core.handle(cmd.EndBoardCapture())
    t.begin(start_delay_s=10.0)
    # Only one camera sees the board: these flashes do not count. Then the two see it.
    flash(t, 22, {"a": board_picture(0.44), "b": board_picture(0.0, 0.6)})
    assert t.last().light_warning == ""
    flash(t, 22, {"a": board_picture(0.44), "b": board_picture(0.25, 0.6)})
    assert t.last().light_warning.startswith("Camera B is possibly darker than camera A")
