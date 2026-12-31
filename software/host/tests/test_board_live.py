"""The live view of the calibration board during the cycle of the pictures, and the state of the
coverage in ``BoardCaptureEvent`` (issue #558), without threads: the rig of
``test_board_capture.py`` with synthetic pictures."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
from test_board_capture import BoardRig, Images, dim, empty, paused

from flopshot.calibration.board import DEFAULT_BOARD
from flopshot.calibration.board_live import NO_PICTURE, BoardSight, board_sight
from flopshot.calibration.detect import detect_board
from flopshot.calibration.guidance import guidance, rough_pose
from flopshot.calibration.lens_focus import display_gain
from flopshot.calibration.solve import DEFAULT_SETTINGS, Picture, coverage_grid
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.synth.camcal import (
    BoardPose,
    FastBoardRenderer,
    board_poses,
    calibration_rig,
    corner_truth,
)

#: The light of one watch flash on the unit: 6 grey levels of 83 in the picture of a burst.
WEAK = 0.07


@pytest.fixture(scope="module")
def pictures() -> list[Images]:
    poses = board_poses(4, seed=3)
    return [images for _, images in FastBoardRenderer(calibration_rig()).pictures(poses, seed=1)]


@pytest.fixture
def t(tmp_path: Path) -> BoardRig:
    return BoardRig(tmp_path)


def lives(t: BoardRig) -> list[out.BoardLiveEvent]:
    return t.rig.of(out.BoardLiveEvent)


def shine(t: BoardRig, images: Images, seconds: float, cameras: str = "ab") -> None:
    """The watch flashes show ``images`` for this time: a lit picture of each camera each 0.1 s."""
    for _ in range(round(seconds / 0.1)):
        lit: Any = tuple((c, t.core.now_ns(), images[c]) for c in cameras)
        t.core.on_lit_watch_images(lit)
        for _ in range(2):
            t.wait(0.05)
            t.rig.run_jobs()


def later(t: BoardRig, seconds: float) -> None:
    """One tick after this time. The jobs that it starts stay in the queue."""
    t.now += seconds
    t.rig.at(t.now)


def lit(t: BoardRig, images: Images, cameras: str = "ab") -> int:
    """One lit picture of each camera, now. Returns its time."""
    now = t.core.now_ns()
    t.core.on_lit_watch_images(tuple((c, now, images[c]) for c in cameras))  # type: ignore[misc]
    return now


def queued(t: BoardRig) -> list[str]:
    return [tag for tag, _, _ in t.core._calibration_jobs.queued]  # type: ignore[attr-defined]


def sights_of(events: list[out.BoardLiveEvent], camera: str) -> list[BoardSight]:
    return [e.cameras[camera] for e in events if camera in e.cameras]


# ====================================================================== one picture


@pytest.mark.parametrize("light", [1.0, 0.21, WEAK])
def test_the_place_of_the_board(pictures: list[Images], light: float) -> None:
    for camera in "ab":
        image = pictures[0][camera]
        sight = board_sight(dim(image, light), DEFAULT_BOARD, 7)
        true = detect_board(image, DEFAULT_BOARD)
        pose = rough_pose(true, DEFAULT_BOARD)
        assert pose is not None and sight.distance_m is not None and sight.tilt_deg is not None
        assert sight.found and sight.reason is None and sight.text == "" and sight.t_ns == 7
        assert (sight.width_px, sight.height_px) == (1280, 800)
        assert sight.distance_m == pytest.approx(pose.distance_m, rel=0.02)
        assert sight.tilt_deg == pytest.approx(pose.tilt_deg, abs=2.0)
        assert sight.tilt_x_deg == pytest.approx(pose.tilt_x_deg, abs=2.0)
        assert sight.tilt_y_deg == pytest.approx(pose.tilt_y_deg, abs=2.0)
        # The corners are in the coordinates of the complete picture.
        _, i, k = np.intersect1d(sight.ids, true.ids, return_indices=True)
        assert len(i) == len(sight.ids) >= 8
        errors = np.linalg.norm(sight.corners_px[i] - true.corners_px[k], axis=1)
        assert np.median(errors) < 1.0
        # The outline goes round all the corners: the same side for each of its lines.
        assert sight.outline_px is not None and sight.outline_px.shape == (4, 2)
        lines = np.roll(sight.outline_px, -1, axis=0) - sight.outline_px
        for start, line in zip(sight.outline_px, lines, strict=True):
            to = true.corners_px - start
            side = line[0] * to[:, 1] - line[1] * to[:, 0]
            assert (side > 0).all()
        # The picture for the display: bright, and without marks.
        assert sight.view is not None and sight.view.shape == (400, 640, 3)
        assert (sight.view[..., 0] == sight.view[..., 2]).all()
        assert np.percentile(sight.view, 99.5) > 180 * min(1.0, 12 * light)


def test_the_corners_are_at_the_centres_of_the_pixels(pictures: list[Images]) -> None:
    """The small picture has another centre of its first pixel: 0.5 px of the complete picture."""
    errors = []
    for images in pictures:
        for image in images.values():
            sight, true = board_sight(image, DEFAULT_BOARD, 0), detect_board(image, DEFAULT_BOARD)
            _, i, k = np.intersect1d(sight.ids, true.ids, return_indices=True)
            errors.append(sight.corners_px[i] - true.corners_px[k])
    assert np.abs(np.median(np.concatenate(errors), axis=0)).max() < 0.2


@pytest.mark.parametrize("turned", [False, True])
def test_the_order_of_the_outline(turned: bool) -> None:
    """Top left, top right, bottom right, bottom left of the printed board, also when the board is
    upside down in the picture."""
    image = FastBoardRenderer(calibration_rig()).image("a", BoardPose("p", "a", 0.5, 0.5, 0.6))
    if turned:
        image = np.ascontiguousarray(image[::-1, ::-1])
    outline = board_sight(image, DEFAULT_BOARD, 0).outline_px
    assert outline is not None
    corners = detect_board(image, DEFAULT_BOARD).corner_map()
    cols, rows = DEFAULT_BOARD.cols - 1, DEFAULT_BOARD.rows - 1  # the inner corners
    order = [0, cols - 1, rows * cols - 1, (rows - 1) * cols]
    nearest = [int(np.linalg.norm(outline - corners[k], axis=1).argmin()) for k in order]
    assert nearest == [0, 1, 2, 3]
    assert (outline[0] < outline[2]).all() != turned


def bright_square(image: np.ndarray, side: int, level: int) -> np.ndarray:
    """A bright square in the corner of the picture that is the farthest from the board."""
    x, y = np.median(detect_board(image, DEFAULT_BOARD).corners_px, axis=0)
    height, width = image.shape
    left = 10 if x > width / 2 else width - 10 - side
    top = 10 if y > height / 2 else height - 10 - side
    shown = dim(image, WEAK)
    shown[top : top + side, left : left + side] = level
    return shown


def reflection(image: np.ndarray, sigma: float) -> np.ndarray:
    """A reflection of 240 grey levels in the middle of the board."""
    x, y = np.median(detect_board(image, DEFAULT_BOARD).corners_px, axis=0)
    yy, xx = np.mgrid[: image.shape[0], : image.shape[1]]
    light = 240.0 * np.exp(-((xx - x) ** 2 + (yy - y) ** 2) / (2 * sigma**2))
    return np.clip(np.rint(image * WEAK + light), 0, 255).astype(np.uint8)


@pytest.mark.parametrize(
    ("bright", "found"),
    [
        (lambda image: bright_square(image, 100, 160), 8),  # 1 % of the picture
        (lambda image: bright_square(image, 100, 250), 8),
        (lambda image: bright_square(image, 300, 250), 8),  # 9 % of the picture
        # It hides most corners of a board that is only partly in the picture.
        (lambda image: reflection(image, 45.0), 7),
    ],
    ids=["square-160", "square-250", "large-square", "reflection"],
)
def test_a_bright_place_does_not_hide_the_board(
    pictures: list[Images], bright: Any, found: int
) -> None:
    """Finding 1 of the review: the gain of the display stays small because of the bright place.
    ``found``: of the 8 pictures."""
    count = 0
    rig = calibration_rig()
    for pose, images in zip(board_poses(4, seed=3), pictures, strict=True):
        truth = corner_truth(rig, pose, margin_px=0.0)
        for camera, image in images.items():
            shown = bright(image)
            sight = board_sight(shown, DEFAULT_BOARD, 0)
            # The display keeps its own gain.
            view = cv2.convertScaleAbs(shown, alpha=display_gain(shown))
            view = cv2.resize(view, (640, 400), interpolation=cv2.INTER_AREA)
            assert sight.view is not None and np.array_equal(sight.view[..., 0], view)
            if not sight.found:
                continue
            count += 1
            assert sight.reason is None
            ids, places = truth[camera]
            _, i, k = np.intersect1d(sight.ids, ids, return_indices=True)
            assert len(i) == len(sight.ids) >= 8
            errors = np.linalg.norm(sight.corners_px[i] - places[k], axis=1)
            assert np.median(errors) < 1.0
    assert count >= found


def test_a_bright_place_without_a_board() -> None:
    rng = np.random.default_rng(5)
    for level in (3.0, 12.0):
        image = np.clip(np.rint(rng.normal(level, 1.5, (800, 1280))), 0, 255).astype(np.uint8)
        image[10:110, 10:110] = 250
        sight = board_sight(image, DEFAULT_BOARD, 0)
        assert not sight.found and sight.reason == "no_board" and len(sight.ids) == 0


def test_a_picture_without_the_board(pictures: list[Images]) -> None:
    sight = board_sight(empty()["a"], DEFAULT_BOARD, 0)
    assert not sight.found and sight.reason == "no_board" and sight.text
    assert sight.distance_m is None and sight.tilt_deg is None and sight.outline_px is None
    assert sight.view is not None and len(sight.corners_px) == 0
    # A small part of the board: its corners are there, but they do not tell its place.
    det = detect_board(pictures[0]["a"], DEFAULT_BOARD)
    part = pictures[0]["a"].copy()
    part[:, int(np.sort(det.corners_px[:, 0])[5]) + 4 :] = 40
    sight = board_sight(part, DEFAULT_BOARD, 0)
    assert not sight.found and sight.reason in ("few_corners", "one_line", "no_corners")
    assert sight.outline_px is None and sight.distance_m is None


def test_a_far_board(pictures: list[Images]) -> None:
    """The markers are too small in the small picture."""
    small = cv2.resize(pictures[0]["a"], None, fx=0.45, fy=0.45, interpolation=cv2.INTER_AREA)
    image = np.full((800, 1280), 40, dtype=np.uint8)
    image[200 : 200 + small.shape[0], 300 : 300 + small.shape[1]] = small
    image = dim(image, 0.2)
    sight = board_sight(image, DEFAULT_BOARD, 0)
    true = detect_board(image, DEFAULT_BOARD)
    pose = rough_pose(true, DEFAULT_BOARD)
    assert true.accepted and pose is not None and pose.distance_m > 0.85
    assert sight.found and sight.distance_m == pytest.approx(pose.distance_m, rel=0.02)


def test_the_gain_of_the_display_is_not_too_much_light(pictures: list[Images]) -> None:
    """A small very bright place in a dark picture becomes white in the display. It is not a
    fault of the light; a picture that is white itself is."""
    image = dim(pictures[0]["a"], WEAK)
    assert board_sight(image, DEFAULT_BOARD, 0).reason is None
    bright = np.where(pictures[0]["a"] > 100, 255, pictures[0]["a"]).astype(np.uint8)
    sight = board_sight(bright, DEFAULT_BOARD, 0)
    assert sight.reason == "saturated" and sight.found and sight.outline_px is not None


# ====================================================================== the events of the cycle


def test_the_live_view_during_the_cycle(t: BoardRig, pictures: list[Images]) -> None:
    sent = t.sent()
    t.begin(start_delay_s=5.0)
    shine(t, pictures[0], 1.0)
    assert t.sent()[: len(sent)] == sent
    events = lives(t)
    assert events and t.last().phase == "start"
    for c in "ab":
        sight = events[-1].cameras[c]
        assert isinstance(sight, BoardSight) and sight.found
        assert events[-1].t_ns - sight.t_ns < 300_000_000
    # The board goes away from camera A.
    shine(t, {**pictures[0], "a": empty()["a"]}, 0.6)
    last = lives(t)[-1].cameras
    assert not last["a"].found and last["a"].reason == "no_board" and last["b"].found
    t.until("still")
    before = len(lives(t))
    shine(t, pictures[0], 0.6)
    assert t.board.phase == "still" and len(lives(t)) > before


def test_the_rate_has_a_limit(t: BoardRig, pictures: list[Images]) -> None:
    t.begin(start_delay_s=20.0)
    shine(t, pictures[0], 4.0)
    times = [e.t_ns for e in lives(t)]
    assert 15 <= len(times) <= 21  # 40 pictures of each camera
    assert min(np.diff(times)) >= 190_000_000


def test_one_job_at_a_time_with_the_newest_picture(t: BoardRig, pictures: list[Images]) -> None:
    """A computer that is too slow gets no queue of pictures."""
    t.begin(start_delay_s=20.0)
    for _ in range(20):
        lit: Any = (("a", t.core.now_ns(), pictures[0]["a"]),)
        newest = t.core.now_ns()
        t.core.on_lit_watch_images(lit)
        later(t, 0.1)

    def sights() -> list[BoardSight]:
        return [e.cameras["a"] for e in lives(t) if "a" in e.cameras]

    assert sights() == []
    t.rig.run_jobs()
    assert len(sights()) == 1
    t.wait(0.05)
    t.rig.run_jobs()
    assert len(sights()) == 2 and sights()[-1].t_ns == newest


def test_no_live_work_during_the_bursts(t: BoardRig, pictures: list[Images]) -> None:
    """The computer must not lose the frames of a burst because of the live view."""
    t.begin()
    t.until("picture")
    shown = len(lives(t))
    lit: Any = (("a", t.core.now_ns(), pictures[0]["a"]),)
    t.core.on_lit_watch_images(lit)
    t.wait(0.1)
    t.rig.run_jobs()
    assert t.board.phase == "picture" and len(lives(t)) == shown


def test_no_live_work_while_a_pose_is_examined(
    t: BoardRig, pictures: list[Images], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The job of the pose is first: the live picture would be old after it."""
    t.begin()
    t.until("picture")
    t.watch_before(pictures[0])
    t.burst(pictures[0])
    with monkeypatch.context() as slow:
        slow.setattr(t.rig, "run_jobs", lambda: None)
        t.burst(pictures[0])
        assert t.board.phase == "move" and queued(t) == ["board_pose"]
        for _ in range(3):
            lit(t, pictures[1])
            later(t, 0.3)
        assert queued(t) == ["board_pose"]
    t.rig.run_jobs()
    assert t.last().pose_good
    shown = len(lives(t))
    later(t, 0.05)
    t.rig.run_jobs()
    assert len(lives(t)) == shown + 1


def test_a_job_of_the_old_cycle_gives_no_event(t: BoardRig, pictures: list[Images]) -> None:
    t.begin(start_delay_s=20.0)
    later(t, 0.3)
    lit(t, pictures[0])
    later(t, 0.05)
    assert "board_live" in queued(t)
    t.core.handle(cmd.EndBoardCapture(False))
    t.begin(start_delay_s=20.0)
    t.rig.run_jobs()
    assert t.board.phase == "start" and lives(t) == []
    shine(t, pictures[1], 0.5)
    assert lives(t)  # the new cycle has its own live view


def test_the_pictures_do_not_stay_after_the_end(t: BoardRig, pictures: list[Images]) -> None:
    """Finding 8 of the review. A new cycle also does not show a picture of the old one."""
    t.begin(start_delay_s=20.0)
    lit(t, pictures[0])
    assert set(t.board._live_images) == {"a", "b"}
    t.core.handle(cmd.EndBoardCapture(False))
    assert t.board._live_images == {}
    t.begin(start_delay_s=20.0)
    later(t, 0.3)
    t.rig.run_jobs()
    assert lives(t) == []
    lit(t, pictures[0])
    t.disarm()
    later(t, 0.05)
    assert t.board.phase == "paused" and t.board._live_images == {}
    t.arm()
    t.begin(resume=True, start_delay_s=20.0)
    lit(t, pictures[0])
    assert t.board.phase == "start" and t.board._live_images
    t.core.handle(cmd.EndSession())
    assert t.board._live_images == {}


def test_no_picture_from_before_the_dark_time(t: BoardRig, pictures: list[Images]) -> None:
    """An event told that camera B gives no light. A picture from before that does not come after
    it: not from a job on its way, and not from a picture that waited for the next job."""
    t.begin(start_delay_s=30.0)
    later(t, 0.3)
    lit(t, pictures[0])
    later(t, 0.05)
    assert queued(t).count("board_live") == 1  # a slow job, with a picture of each camera
    lit(t, pictures[0], "b")  # waits for the next job
    for _ in range(11):
        later(t, 0.2)
        lit(t, pictures[0], "a")
    assert [s.reason for s in sights_of(lives(t), "b")] == [NO_PICTURE]
    t.rig.run_jobs()
    assert len(sights_of(lives(t), "a")) == 1 and len(sights_of(lives(t), "b")) == 1
    later(t, 0.05)
    assert queued(t).count("board_live") == 1
    back = lit(t, pictures[0], "b")
    t.rig.run_jobs()
    assert len(sights_of(lives(t), "a")) == 2 and len(sights_of(lives(t), "b")) == 1
    later(t, 0.3)
    t.rig.run_jobs()
    assert [s.t_ns for s in sights_of(lives(t), "b")[1:]] == [back]


def test_a_camera_without_pictures(t: BoardRig, pictures: list[Images]) -> None:
    t.begin(start_delay_s=20.0)
    shine(t, pictures[0], 1.0)
    shine(t, pictures[0], 4.0, cameras="a")
    told = [e.cameras["b"] for e in lives(t) if "b" in e.cameras and not e.cameras["b"].found]
    assert len(told) == 1  # one time, not at the rate of the pictures
    assert told[0].reason == NO_PICTURE and told[0].text and told[0].view is None
    assert "b" not in lives(t)[-1].cameras and lives(t)[-1].cameras["a"].found
    shine(t, pictures[0], 0.5)
    assert lives(t)[-1].cameras["b"].found


@pytest.mark.parametrize("end", ["end", "stop", "session"])
def test_no_live_event_after_the_end(t: BoardRig, pictures: list[Images], end: str) -> None:
    t.begin(start_delay_s=20.0)
    shine(t, pictures[0], 1.0)
    # A job is on its way at the end.
    lit: Any = tuple((c, t.core.now_ns(), pictures[0][c]) for c in "ab")
    later(t, 0.2)
    t.core.on_lit_watch_images(lit)
    later(t, 0.05)
    assert "board_live" in [tag for tag, _, _ in t.core._calibration_jobs.queued]  # type: ignore[attr-defined]
    if end == "end":
        t.core.handle(cmd.EndBoardCapture(False))
    elif end == "stop":
        t.disarm()
        later(t, 0.05)
        assert t.board.phase == "paused"
    else:
        t.core.handle(cmd.EndSession())
    count = len(lives(t))
    t.rig.run_jobs()
    if end != "session":
        shine(t, pictures[0], 3.0)
    assert len(lives(t)) == count


def test_a_fault_of_the_live_view_does_not_stop_the_cycle(
    t: BoardRig, pictures: list[Images], monkeypatch: pytest.MonkeyPatch
) -> None:
    def fault(*_: Any) -> Any:
        raise RuntimeError("a fault")

    monkeypatch.setattr("flopshot.core.board_capture.board_sight", fault)
    t.begin()
    shine(t, pictures[0], 0.9)
    warnings = [m for m in t.rig.of(out.Message) if "live view" in m.text]
    assert len(warnings) == 1 and lives(t) == []
    assert t.pose(pictures[0]).pose_good
    # "Continue" starts the live view again.
    monkeypatch.undo()
    shine(t, pictures[0], 0.5)
    assert lives(t) == []
    t.disarm()
    later(t, 0.05)
    assert t.board.phase == "paused"
    t.arm()
    t.begin(resume=True, start_delay_s=20.0)
    shine(t, pictures[0], 0.5)
    assert lives(t) and lives(t)[-1].cameras["a"].found


# ====================================================================== the coverage


def test_the_coverage_of_each_camera(t: BoardRig, pictures: list[Images]) -> None:
    t.begin()
    start = t.last().coverage
    assert set(start) == {"a", "b"} and start["a"].views == 0
    cols, rows = DEFAULT_SETTINGS.grid
    assert start["a"].cells == ((0,) * cols,) * rows
    event = t.pose(pictures[0])
    assert event.pose_good
    for c in "ab":
        state = event.coverage[c]
        det = detect_board(pictures[0][c], DEFAULT_BOARD)
        assert state.views == 1 and state.distance_range_m is not None
        cover = coverage_grid([det], (1280, 800), DEFAULT_SETTINGS.grid)
        assert np.array_equal(np.array(state.cells) > 0, cover > 0)
        assert not (state.views_done or state.coverage_done or state.distances_done)
    t.core.handle(cmd.EndBoardCapture(False))
    assert t.last().coverage == {}


def test_the_coverage_has_only_the_pictures_that_are_used(t: BoardRig) -> None:
    """Finding 2 of the review: the calculation takes a bad picture out."""
    poses = board_poses(14, seed=3)
    t.begin(uncertainty=False)
    for k, (_, images) in enumerate(FastBoardRenderer(calibration_rig()).pictures(poses, seed=1)):
        if k == 4:  # a part of the picture is moved, thus the corners are not on one plane
            image = images["a"].copy()
            row = round(float(np.median(detect_board(image, DEFAULT_BOARD).corners_px[:, 1])))
            image[row:] = np.roll(image[row:], 3, axis=1)
            images = {**images, "a": image}
        event = t.pose(images)
    assert (event.pictures, event.pairs, event.coverage["a"].views) == (14, 14, 14)
    t.core.handle(cmd.EndBoardCapture(True))
    t.rig.run_jobs()
    event = t.last()
    capture = t.board._capture
    assert event.phase == "done" and capture.dropped == ["pair_0005"]
    assert (event.pictures, event.pairs) == (13, 13)
    assert event.coverage == guidance(capture.pictures, DEFAULT_BOARD).cameras
    assert {c: s.views for c, s in event.coverage.items()} == {"a": 13, "b": 13}


def test_the_coverage_uses_the_new_sizes_of_the_board(t: BoardRig, pictures: list[Images]) -> None:
    """Finding 3 of the review: at once after "Continue", as the live view."""
    paused(t, pictures)
    before = t.last().coverage["a"]
    t.begin(resume=True, board=DEFAULT_BOARD.scaled(1.2), start_delay_s=20.0)
    event = t.last()
    after = event.coverage["a"]
    assert event.phase == "start" and after.cells == before.cells
    assert after.distance_range_m == pytest.approx([1.2 * d for d in before.distance_range_m])
    assert event.missing  # what the pictures still need
    shine(t, pictures[0], 0.5)
    live = lives(t)[-1].cameras["a"]
    assert live.distance_m == pytest.approx(after.distance_range_m[0], rel=0.02)


def test_the_done_marks_agree_with_the_missing_texts() -> None:
    """``guidance`` gives a text for each condition of a camera that is not done."""
    poses = board_poses(22, seed=3)
    names = FastBoardRenderer(calibration_rig()).pictures(poses, seed=1)
    all_ = [
        Picture(f"p{i}", {c: detect_board(images[c], DEFAULT_BOARD, camera=c) for c in "ab"})
        for i, (_, images) in enumerate(names)
    ]
    seen = set()
    for n in range(len(all_) + 1):
        g = guidance(all_[:n], DEFAULT_BOARD)
        for c, s in g.cameras.items():
            texts = [m for m in g.missing if m.startswith(f"camera {c.upper()}: ")]
            assert s.coverage_done == (not any("show the board" in m for m in texts))
            assert s.tilt_x_done == (not any("up or down" in m for m in texts))
            assert (s.tilt_x_done and not s.tilt_y_done) == any("to the side" in m for m in texts)
            assert s.views_done == (not any("more picture" in m for m in texts))
            far = any(a.startswith(f"camera {c.upper()}") for a in g.advice)
            assert s.distances_done == (s.distance_range_m is not None and not far)
            seen.add(
                (s.coverage_done, s.tilt_x_done, s.tilt_y_done, s.views_done, s.distances_done)
            )
        if g.enough:
            break
    assert (False,) * 5 in seen and (True,) * 5 in seen
