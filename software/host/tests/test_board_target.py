"""The target for the next picture of the calibration board (issue #558, step 3,
``calibration/board_target.py``), and the count of the flash sequences (``core/flash_limit.py``)."""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import pytest
from board_user import user_pose

from flopshot.calibration.board import DEFAULT_BOARD
from flopshot.calibration.board_live import BoardSight, board_sight, no_picture
from flopshot.calibration.board_target import (
    CHANGE_TEXT,
    PLACE_PX,
    PLACES,
    STILL_NS,
    BoardTarget,
    StillBoard,
    change_text,
    changes,
    next_target,
    targets,
)
from flopshot.calibration.detect import detect_board
from flopshot.calibration.guidance import (
    DEFAULT_GUIDANCE,
    NOMINAL_FOCAL_PX,
    Guidance,
    check_picture,
    guidance,
    same_pose,
)
from flopshot.calibration.solve import DEFAULT_SETTINGS, Picture, coverage_grid
from flopshot.core.flash_limit import FLASH_MAX, FLASH_WINDOW_NS, FlashLimit
from flopshot.link.protocol import Cal, CalFrame
from flopshot.synth.camcal import FastBoardRenderer, calibration_rig, truth_pictures

GRID = DEFAULT_SETTINGS.grid
MS = 1_000_000
RIG = calibration_rig()


def guide_of(pictures: list[Picture]) -> Guidance:
    return guidance(pictures, DEFAULT_BOARD)


def first(guide: Guidance) -> BoardTarget:
    found = next_target(targets(guide, DEFAULT_BOARD), 1)
    assert found is not None
    return found


# ====================================================================== the next target


@pytest.mark.parametrize("seed", [0, 1, 2])
@pytest.mark.parametrize("error", [0.0, 0.25, 0.5, 1.0])
def test_the_targets_follow_what_is_missing(error: float, seed: int) -> None:
    """A user who follows each target, exact or not: each hit gives the guidance what it was for, no
    target is at the place of a picture that the guidance has, and the pictures are enough after a
    number of poses near that of the pairs."""
    rng = np.random.default_rng(seed)
    pictures: list[Picture] = []
    guide, kinds, n = guide_of(pictures), [], 0
    while not guide.enough:
        n += 1
        assert n <= 22, guide.text()
        target = next_target(targets(guide, DEFAULT_BOARD, None, pictures), n)
        assert target is not None
        kinds.append(target.kind)
        (shown,) = truth_pictures(RIG, [user_pose(target, rng, f"p{n}", error)], seed=n)
        assert check_picture(shown, pictures, DEFAULT_BOARD).useful, target.text
        before = guide.cameras[target.camera]
        pictures.append(shown)
        guide = guide_of(pictures)
        after = guide.cameras[target.camera]
        if target.kind == "coverage":
            assert not before.coverage_done
            assert all(before.cells[r][c] == 0 < after.cells[r][c] for r, c in target.cells)
        elif target.kind == "tilt":
            assert not (before.tilt_x_done and before.tilt_y_done)
            assert after.tilted == before.tilted + 1
        elif target.kind == "distance":
            assert not before.distances_done
        assert guide.pairs == len(pictures)
    assert targets(guide, DEFAULT_BOARD) == []
    # The sequence: the cells, the tilts, the distances, more pairs.
    assert kinds == sorted(kinds, key=["coverage", "tilt", "distance", "more"].index)
    assert set(kinds) == {"coverage", "tilt", "distance", "more"}


def test_the_places_of_the_tilts() -> None:
    """Each target of a camera without cells is at another place, and a place with a kept picture
    is not used again. The other camera sees the board at each place."""
    guide = guide_of([])
    limit = DEFAULT_GUIDANCE.duplicate_px
    for camera in "ab":
        made = [t for t in targets(guide, DEFAULT_BOARD) if t.camera == camera]
        tilts = [t for t in made if t.kind == "tilt"]
        shown = truth_pictures(RIG, [user_pose(t) for t in tilts])
        assert len(shown) == 3
        for k, one in enumerate(shown):
            for two in shown[:k]:
                assert not same_pose(one.detections, two.detections, PLACE_PX - 5.0)
        for tilt in [t.tilt for t in tilts]:
            pictures: list[Picture] = []
            for _ in PLACES:
                found = targets(guide, DEFAULT_BOARD, None, pictures)
                target = next(t for t in found if (t.camera, t.tilt) == (camera, tilt))
                (now,) = truth_pictures(RIG, [user_pose(target)])
                ids = [now.detections[c].ids for c in "ab"]
                assert np.intersect1d(*ids).size >= DEFAULT_SETTINGS.min_pair_corners
                assert not any(same_pose(now.detections, p.detections, limit) for p in pictures)
                pictures.append(now)
            # A tilt that did not help is the same target for the core, also at another place.
            assert target.key == next(t.key for t in tilts if t.tilt == tilt)


def test_a_target_at_the_place_of_a_picture_is_not_chosen() -> None:
    """Also one with cells, for example when only the other rules refused its picture."""
    guide = guide_of([])
    corner = first(guide)
    kept = truth_pictures(RIG, [user_pose(corner)])
    found = targets(guide, DEFAULT_BOARD, None, kept)
    assert found and corner.key not in [t.key for t in found]


def test_the_first_target_is_a_corner_of_the_picture() -> None:
    target = first(guide_of([]))
    assert (target.camera, target.other, target.kind) == ("a", "b", "coverage")
    assert (0, 0) in target.cells and target.box_px[:2] == (9.5, 9.5)
    assert target.text == "Camera A: show the board in the top left of the picture."
    assert target.tilt == "any" and target.tilt_min_deg == 0.0


@pytest.mark.parametrize("size", [(1280, 800), (640, 400), (1600, 1300)])
def test_each_box_is_in_the_picture(size: tuple[int, int]) -> None:
    for target in targets(guide_of([]), DEFAULT_BOARD, {"a": size, "b": size}):
        x0, y0, x1, y1 = target.box_px
        assert -0.5 <= x0 < x1 <= size[0] - 0.5 and -0.5 <= y0 < y1 <= size[1] - 0.5
        low, high = target.distance_band_m
        assert low < target.distance_m < high
        # The live distance can be 7 % wrong (issue #558).
        assert high / target.distance_m > 1.07 and low / target.distance_m < 0.93


def test_a_target_that_did_not_help_goes_to_the_end() -> None:
    found = targets(guide_of([]), DEFAULT_BOARD)
    keys = [t.key for t in found]
    assert len(set(keys)) == len(keys)
    one = next_target(found, 1)
    assert one is not None and one.key == keys[0] and one.number == 1
    two = next_target(found, 2, [keys[0]])
    assert two is not None and two.key == keys[1]
    # All of them were tried: the oldest one again.
    again = next_target(found, 3, [keys[2], *keys[:2], *keys[3:]])
    assert again is not None and again.key == keys[2]
    assert next_target([], 4) is None


# ====================================================================== in the target


@pytest.fixture(scope="module")
def renderer() -> FastBoardRenderer:
    return FastBoardRenderer(RIG)


def test_a_live_picture_in_the_target_counts_for_the_guidance(renderer: FastBoardRenderer) -> None:
    """The weak live picture is in the target, and the picture of the burst has what the target is
    for. The live values and those of the guidance agree better than the margins."""
    made = targets(guide_of([]), DEFAULT_BOARD)
    kinds = {(t.kind, t.camera, t.tilt): t for t in made[::-1]}  # one of each kind
    assert len(kinds) >= 8
    for target in kinds.values():
        image = renderer.image(target.camera, user_pose(target))
        sight = board_sight(np.rint(image * 0.07).astype(np.uint8), DEFAULT_BOARD, 1)
        assert changes(target, sight, GRID) == (), target.text
        det = detect_board(image, DEFAULT_BOARD, camera=target.camera)
        assert det.accepted
        cells = coverage_grid([det], (1280, 800), GRID)
        assert all(cells[cell] > 0 for cell in target.cells)
        state = guide_of([Picture("p", {target.camera: det})]).cameras[target.camera]
        assert state.tilted == (target.tilt != "any") or target.tilt == "any"
        assert state.distance_range_m is not None and sight.distance_m is not None
        assert sight.distance_m == pytest.approx(state.distance_range_m[0], rel=0.02)


@pytest.mark.parametrize(("spacing_m", "right"), [(0.25, True), (0.35, True), (0.25, False)])
def test_the_middle_uses_the_camera_spacing(spacing_m: float, right: bool) -> None:
    """Issue #658: a board in the box of one camera is in the middle of a unit with this distance
    between its cameras. With the value of the other unit it is not."""
    given = spacing_m if right else 0.35
    middle, axis = (1280 - 1) / 2, math.atan(spacing_m / 2 / 0.60)
    kept = targets(guide_of([]), DEFAULT_BOARD, spacing_m=given)
    found = [t for t in kept if t.kind == "tilt"]
    assert {t.camera for t in found} == {"a", "b"}
    for camera in ("a", "b"):
        target = next(t for t in found if t.camera == camera)
        sign = 1.0 if camera == "a" else -1.0
        # The first place: the point in the middle, in front of the unit.
        true = middle + sign * NOMINAL_FOCAL_PX * math.tan(
            math.atan(spacing_m / 2 / target.distance_m) - axis
        )
        assert (abs(target.centre_px[0] - true) < 1.0) == right


def sight_at(
    x0: float, y0: float, distance_m: float = 0.55, tilt_x: float = 0.0, tilt_y: float = 0.0
) -> BoardSight:
    """A flat board with its top left corner at this place, with the given distance and tilts."""
    px = 1333.3 / distance_m
    w, h = DEFAULT_BOARD.size_m
    ids = np.arange(DEFAULT_BOARD.corners_count)
    points = DEFAULT_BOARD.corner_points_m()[:, :2] * px + (x0, y0)
    inside = (points > -0.5).all(axis=1) & (points < (1279.5, 799.5)).all(axis=1)
    outline = np.array([[0, 0], [w, 0], [w, h], [0, h]]) * px + (x0, y0)
    return BoardSight(
        1,
        True,
        width_px=1280,
        height_px=800,
        ids=ids[inside],
        corners_px=points[inside],
        outline_px=outline,
        distance_m=distance_m,
        tilt_deg=max(abs(tilt_x), abs(tilt_y)),
        tilt_x_deg=tilt_x,
        tilt_y_deg=tilt_y,
    )


def test_what_the_user_must_change() -> None:
    guide = guide_of([])
    corner = first(guide)
    x, y = corner.box_px[:2]
    assert changes(corner, sight_at(x, y), GRID) == ()
    for dx, dy in ((55, 0), (0, 55), (55, 55)):  # the tolerance
        assert changes(corner, sight_at(x + dx, y + dy), GRID) == ()
    assert changes(corner, sight_at(x + 300, y), GRID) == ("left",)
    assert changes(corner, sight_at(x + 300, y + 300), GRID) == ("left", "up")
    assert changes(corner, sight_at(x, y, 0.36), GRID) == ("farther",)
    assert "nearer" in changes(corner, sight_at(x, y, 0.95), GRID)
    right = next(t for t in targets(guide, DEFAULT_BOARD) if (4, 7) in t.cells)
    assert changes(right, sight_at(x, y), GRID) == ("right", "down")
    assert changes(corner, no_picture(1), GRID) == ("show",)
    text = change_text(("left", "up", "nearer"))
    assert text == "Move the board up and to the left of the picture and nearer to the unit."
    assert change_text(()) == "" and all(change_text((c,)) for c in CHANGE_TEXT)


def test_a_small_board_must_come_nearer() -> None:
    """The cells are at the two sides of the board."""
    corner = first(guide_of([]))
    codes = changes(corner, sight_at(170, 170, 0.79), GRID)
    assert "nearer" not in codes and "left" in codes
    wide = replace(corner, cells=((0, 0), (0, 7)))
    assert "nearer" in changes(wide, sight_at(500, 20), GRID)


def test_the_tilt_is_a_class_with_a_lower_limit() -> None:
    made = [t for t in targets(guide_of([]), DEFAULT_BOARD) if t.kind == "tilt"]
    assert {t.tilt for t in made if t.camera == "a"} == {"top_away", "bottom_away", "right_away"}
    assert {t.tilt for t in made if t.camera == "b"} == {"top_away", "bottom_away", "left_away"}
    for target in made:
        side = target.tilt in ("left_away", "right_away")
        sign = 1 if target.tilt in ("top_away", "left_away") else -1
        x, y = target.box_px[:2]
        for value, good in ((0, False), (21, False), (-30, False), (23, True), (45, True)):
            tilt = {"tilt_y" if side else "tilt_x": float(value * sign)}
            codes = changes(target, sight_at(x, y, target.distance_m, **tilt), GRID)
            assert codes == (() if good else (f"tilt_{target.tilt}",))
        good_tilt = {"tilt_y" if side else "tilt_x": 28.0 * sign}
        assert changes(target, sight_at(x + 230, y - 150, **good_tilt), GRID) == ()
        assert changes(target, sight_at(x + 250, y, **good_tilt), GRID) == ("left",)


# ====================================================================== still


def test_a_still_board_needs_some_results_in_sequence() -> None:
    board = StillBoard()

    def add(ms: int, x: float) -> bool:
        board.add("a", replace(sight_at(x, 100), t_ns=ms * MS))
        return board.still_ns("a") > 0

    assert not add(0, 100) and not add(200, 104) and add(400, 98) and add(600, 108)
    assert board.still_ns("a") == 600 * MS and board.still_ns("b") == 0
    assert not add(800, 130) and not add(1000, 131) and add(1200, 131)
    board.add("a", no_picture(1300 * MS))
    assert board.still_ns("a") == 0
    assert not add(1400, 131) and not add(1600, 131)
    assert not add(2700, 131)  # a long time without a result
    # Three results in a shorter time are not sufficient.
    board.clear()
    assert not add(5000, 100) and not add(5100, 100) and not add(5200, 100)
    assert not add(5340, 100) and add(5350, 100)
    # A slow movement: near the result before it, but not near the first one.
    board.clear()
    assert not any(add(6000 + 200 * k, 100 + 8 * k) for k in range(20))
    # The same picture two times is one result, and the time has a lower limit.
    board.clear()
    assert not add(9000, 100) and not add(9000, 100) and not add(9000, 100)
    assert STILL_NS == 350 * MS


# ====================================================================== the flash sequences


def frame() -> CalFrame:
    return CalFrame({}, flash_us=[1])


def test_the_limit_of_the_flash_sequences() -> None:
    limit, second = FlashLimit(), 1_000 * MS
    for k in range(FLASH_MAX):
        now = k * second
        assert limit.free_ns(1, now) == now
        limit.asked(now)
        if k % 2:
            limit.on_record(frame(), now)
        limit.ended(now)  # without its record it counts too
    now = FLASH_MAX * second
    assert limit.free_ns(1, now) == FLASH_WINDOW_NS
    assert limit.free_ns(2, now) == second + FLASH_WINDOW_NS
    assert limit.free_ns(1, FLASH_WINDOW_NS - 1) == FLASH_WINDOW_NS
    assert limit.free_ns(1, FLASH_WINDOW_NS) == FLASH_WINDOW_NS
    assert limit.free_ns(2, FLASH_WINDOW_NS) == second + FLASH_WINDOW_NS


def test_other_sequences_count_too() -> None:
    """Those of a session calibration, and those that only the firmware knows."""
    limit = FlashLimit()
    for _ in range(8):
        limit.on_record(frame(), 0)
    assert limit.free_ns(8, 0) == 0 and limit.free_ns(9, 0) > 0
    limit.asked(1)
    assert limit.free_ns(7, 1) == 1 and limit.free_ns(8, 1) > 1
    limit.ended(2, refused=True)  # no flash
    assert limit.free_ns(8, 2) == 2
    limit.on_record(Cal({}, ev="start", used=15), 3)
    assert limit.free_ns(1, 3) == 3 and limit.free_ns(2, 3) == FLASH_WINDOW_NS
    limit.on_record(Cal({}, ev="start", used=2), 4)
    assert limit.free_ns(1, 4) == 4 and limit.free_ns(2, 4) > 4
