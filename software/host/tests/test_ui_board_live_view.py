"""The live view, the target box and the mode of the pictures on the page "Camera calibration"
(issue #665): ``ui/board_live_view.py``, ``ui/board_mode.py`` and their places in the display and on
the page, with the fake core and with the real one.

SAFETY: nothing of this part arms, starts or flashes. ``test_calibration_arms_places.py`` examines
the source; the tests here examine what goes to the core."""

# ruff: noqa: F811 (the fixtures of the other test file)

from __future__ import annotations

import itertools
import re
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from board_user import user_pose
from PySide6.QtWidgets import QLabel
from test_ui_calibration_step import (  # noqa: F401
    LONG_POSE,
    arms,
    board_file,
    event,
    good_pose,
    in_phase,
    is_seen,
    light,
    no_health_limits,
    real,
    result,
    rig,
    shown,
    sizes_of,
    spied,
    start_real,
    starts,
    taking,
    with_larger_letters,
    word,
)
from test_ui_live_view import slowest_best_update
from test_ui_top_bar import armed
from ui_rig import UiRig, font_boxes, process_events

from flopshot.calibration import board_target as bt
from flopshot.calibration.board import DEFAULT_BOARD
from flopshot.calibration.board_live import BoardSight, board_sight, no_picture
from flopshot.calibration.flash_pictures import CameraPose
from flopshot.calibration.guidance import CameraState, guidance
from flopshot.calibration.result import Reason
from flopshot.calibration.solve import calibrate
from flopshot.core import board_capture
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.board_capture import WAIT_TEXT
from flopshot.synth.camcal import (
    BoardPose,
    FastBoardRenderer,
    board_poses,
    calibration_rig,
    truth_pictures,
)
from flopshot.ui import board_capture as bc
from flopshot.ui import board_live_view as lv
from flopshot.ui import board_mode as bm
from flopshot.ui import calibration_step as cs

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

VIEW = np.full((400, 640, 3), 90, dtype=np.uint8)
CELLS = tuple(tuple(int(col < 3 and row < 2) * 5 for col in range(8)) for row in range(5))
S = 1_000_000_000


def coverage(cells: Any = CELLS) -> dict[str, CameraState]:
    return {c: CameraState(1, 0.15, False, (), 0, 0.0, 0.0, None, cells=cells) for c in "ab"}


def all_targets() -> list[bt.BoardTarget]:
    """Those of an empty guidance: each region, each tilt, and more."""
    found = bt.targets(guidance([], DEFAULT_BOARD), DEFAULT_BOARD)
    assert {t.kind for t in found} == {"coverage", "tilt", "more"}
    return found


def target(number: int = 1, kind: str = "coverage", camera: str = "a") -> bt.BoardTarget:
    one = next(t for t in all_targets() if t.kind == kind and t.camera == camera)
    return replace(one, number=number)


def sight(x: float = 640, y: float = 400, t_ns: int = 1, **fields: Any) -> BoardSight:
    """A board of 300 x 200 px with its centre at this place of the complete picture."""
    outline = np.array([[-150, -100], [150, -100], [150, 100], [-150, 100]]) + (x, y)
    values: dict[str, Any] = {
        "width_px": 1280,
        "height_px": 800,
        "ids": np.arange(4),
        "corners_px": outline * 1.0,
        "outline_px": outline * 1.0,
        "distance_m": 0.55,
        "tilt_deg": 12.3,
        "view": VIEW,
    }
    return BoardSight(t_ns, True, **{**values, **fields})


def live(
    rig: UiRig,
    waits: str | None = "target",
    text: str = "",
    number: int | None = 1,
    **sights: BoardSight,
) -> out.BoardLiveEvent:
    now = rig.proxy.now_ns()
    found = {c: replace(s, t_ns=now) for c, s in (sights or {"a": sight(), "b": sight()}).items()}
    return out.BoardLiveEvent(now, found, number, waits, text)  # type: ignore[arg-type]


def moving(rig: UiRig, **fields: Any) -> cs.CalibrationStepPage:
    """The mode "still", in the phase "move", with a target of camera A."""
    values = {
        "trigger": "still",
        "target": target(),
        "coverage": coverage(),
        "pairs_wanted": 20,
        "phase_end_ns": rig.proxy.now_ns() + 20 * S if rig.proxy.running else None,
        "pose_s": 8.0,
        **fields,
    }
    return taking(rig, "move", **values)


# ---------------------------------------------------------------- left and right


def words_of(text: str) -> list[str]:
    return re.findall(r"\b(?:left|right)\b", text)


OTHER = {"left": "right", "right": "left"}


def assert_the_side_of_the_user(text: str) -> None:
    """Each "left" and "right" of a text about the place of the board is the other one."""
    mine = lv.user_side(text)
    assert words_of(mine) == [OTHER[w] for w in words_of(text)], text
    assert "to the left of the picture" not in mine and "at the left of the" not in mine


def test_each_text_of_the_core_gets_the_side_of_the_user() -> None:
    texts = [t.text for t in all_targets()] + [bt.change_text([c]) for c in bt.CHANGE_TEXT]
    texts += guidance([], DEFAULT_BOARD).missing
    assert sum(bool(words_of(t)) for t in texts) > 10
    for text in texts:
        assert_the_side_of_the_user(text)
    assert lv.user_side(bt.change_text(["up", "left"])) == "Move the board up and to your right."
    assert "its edge at your right farther away" in lv.user_side(bt.change_text(["tilt_left_away"]))
    area = "show the board in the top left, bottom right, top, left of the image"
    assert lv.user_side(area) == (
        "show the board in the top right, bottom left, top, right of the image"
    )
    assert lv.user_side(area, " (x)").endswith("right of the image (x)")
    assert lv.user_side("show the board in the top of the image", " (x)").endswith("the image")


def test_each_instruction_for_a_movement_gets_the_side_of_the_user() -> None:
    """All the sets of codes: two directions, the distance, and a tilt."""
    tilts = [c for c in bt.CHANGE_TEXT if c.startswith("tilt_")]
    texts = [
        bt.change_text([c for c in codes if c])
        for codes in itertools.product(
            ("", "left", "right"), ("", "up", "down"), ("", "nearer", "farther"), ("", *tilts)
        )
    ]
    assert len(set(texts)) == 3 * 3 * 3 * (len(tilts) + 1) and len(tilts) == 4
    for text in texts:
        assert_the_side_of_the_user(text)


def test_the_real_texts_of_the_guidance_get_the_side_of_the_user() -> None:
    """Sessions of synthetic pictures at different parts of the picture, one picture after the
    other: each text that the core makes from them (``BoardCapture._move_text``, the list, the
    targets), and the reasons of the calculation for the same pictures."""
    texts: set[str] = set()
    places = [(0.5, 0.5), (0.2, 0.5), (0.8, 0.5)]
    places += [(u, v) for u in (0.15, 0.85) for v in (0.2, 0.8)]
    for seed, (u, v) in enumerate(places):
        poses = [
            replace(p, u=u + 0.3 * (p.u - 0.5), v=v + 0.3 * (p.v - 0.5))
            for p in board_poses(24, seed=seed)
        ]
        kept = truth_pictures(calibration_rig(), poses, seed=seed)
        for n in (0, 1, 3, 8, 16, 24):
            guide = guidance(kept[:n], DEFAULT_BOARD)
            texts.update(guide.missing)
            texts.update(f"Move the board. Next: {m}." for m in guide.missing)
            found = bt.targets(guide, DEFAULT_BOARD, None, kept[:n])
            texts.update(f"Move the board. {t.text}" for t in found)
        solved = calibrate(kept, DEFAULT_BOARD, jackknife=False)
        texts.update(r.text for r in solved.reasons if r.code == "coverage")
    with_sides = {t for t in texts if words_of(t)}
    assert len(with_sides) > 30 and any("the corners cover" in t for t in with_sides)
    for side in ("top left", "bottom right", " left of", " right of", "edge at the left"):
        assert any(side in t for t in with_sides), side
    for text in texts:
        assert_the_side_of_the_user(text)


def exchanged_cameras() -> str:
    """The text of the guidance for pictures with A and B exchanged (``calibrate``)."""
    kept = [
        replace(p, detections={"a": p.detections["b"], "b": p.detections["a"]})
        for p in truth_pictures(calibration_rig(), board_poses(24))
        if len(p.detections) == 2
    ]
    guide = guidance(kept, DEFAULT_BOARD)
    assert guide.ready and not guide.enough
    (text,) = [m for m in guide.missing if "camera B is on the left side of camera A" in m]
    return text


def test_a_text_about_the_cameras_keeps_its_side(rig: UiRig) -> None:
    """The exchanged cameras, in each place of the page: only the board has the side of the user."""
    text = exchanged_cameras()
    assert "it must be on the right, toward the target" in text
    assert lv.user_side(text) == text
    area = "camera A: show the board in the top left of the image"
    page = moving(rig, missing=(text, area), text=f"Move the board. Next: {text}.")
    assert text in page.display.instruction.text() and text in page.display.missing.text()
    both = f"{area}; {text}"  # the refusals of one calculation are one text
    assert lv.user_side(both) == f"{area.replace('left', 'right')}; {text}"
    for other in (
        "Turn left.",
        "camera B is to the left of the picture of camera A",
        "An edge at the left of the picture is dark",
        "the lens at the right of the unit",
    ):
        assert lv.user_side(other, lv.MIRROR_NOTE) == other


def pixels_of(pixmap: Any) -> np.ndarray:
    """The pixels that show: shape (rows, columns, 3), RGB."""
    image = pixmap.toImage().convertToFormat(pixmap.toImage().Format.Format_RGB888)
    data = np.frombuffer(image.constBits(), np.uint8)
    data = data.reshape(image.height(), image.bytesPerLine())[:, : image.width() * 3]
    return data.reshape(image.height(), image.width(), 3).astype(int)


def of_colour(pixmap: Any, colour: str) -> np.ndarray:
    """The places (row, column) with this colour."""
    want = [int(colour[k : k + 2], 16) for k in (1, 3, 5)]
    return np.argwhere(np.abs(pixels_of(pixmap) - want).max(axis=2) <= 12)


def bright(pixmap: Any, channel: int) -> np.ndarray:
    """Where this colour channel is much larger than the other ones: (rows, columns)."""
    data = pixels_of(pixmap)
    others = [data[:, :, k] for k in range(3) if k != channel]
    return data[:, :, channel] - np.maximum(*others) > 60


def test_the_picture_and_the_marks_are_the_same_mirror(rig: UiRig) -> None:
    """A blue board at the left of the picture of the core is at the right of the page, and its
    green outline is on it. An error in one of the two mirrors moves one of them."""
    view = np.zeros((400, 640, 3), dtype=np.uint8)
    view[100:200, 75:225] = (255, 0, 0)  # BGR: the board of ``sight(300, 300)``
    pixmap = lv.draw_picture(view, lv.Marks(sight=sight(300, 300)), 640, 400)
    assert pixmap is not None and (pixmap.width(), pixmap.height()) == (640, 400)
    blue, green = np.argwhere(bright(pixmap, 2)), np.argwhere(bright(pixmap, 1))
    for place in (blue, green):
        assert place.min(axis=0) == pytest.approx([100, 415], abs=6)
        assert place.max(axis=0) == pytest.approx([200, 565], abs=6)


def test_the_box_the_arrow_and_the_words_have_one_direction(rig: UiRig) -> None:
    """The instruction "to your right" and a box at the right of the board on the page."""
    page = moving(rig)
    goal = rig.window.board_step.last.target
    x, y = goal.centre_px
    codes = bt.changes(goal, sight(x + 400, y), (8, 5))
    assert "left" in codes
    text = bt.change_text(codes)
    one = sight(x + 400, y, in_target=False, change=codes, change_text=text)
    rig.emit(live(rig, text=text, a=one, b=sight()))
    assert "to your right" in page.display.instruction.text()
    marks = page.display.panels["a"].picture._marks
    assert marks.target is goal and marks.sight.outline_px is one.outline_px
    painter = lv._Marker(None, marks, 640, 400)  # type: ignore[arg-type]
    assert painter.at(goal.centre_px).x() > painter.at((x + 400, y)).x() + 100


# ---------------------------------------------------------------- what is drawn


WHITE = "#ffffff"


def drawn(page: cs.CalibrationStepPage, camera: str) -> tuple[Any, Any]:
    """The picture that shows, and the place on it (x, y) of a point of the picture of the core."""
    picture = page.display.panels[camera].picture
    pixmap = picture.pixmap()
    painter = lv._Marker(None, picture._marks, pixmap.width(), pixmap.height())  # type: ignore[arg-type]
    return pixmap, lambda p: np.array([painter.at(p).x(), painter.at(p).y()])


def test_the_box_is_only_on_the_picture_of_its_camera(rig: UiRig) -> None:
    for camera, other in (("a", "b"), ("b", "a")):
        page = moving(rig, target=target(camera=camera))
        rig.emit(live(rig, a=no_picture(1), b=no_picture(1)))
        pixmap, at = drawn(page, camera)
        box = of_colour(pixmap, lv.BOX)
        corners = np.array([at(p) for p in lv.box_points(rig.window.board_step.last.target)])
        assert box.min(axis=0)[::-1] == pytest.approx(corners.min(axis=0), abs=5)
        assert box.max(axis=0)[::-1] == pytest.approx(corners.max(axis=0), abs=5)
        assert len(of_colour(drawn(page, other)[0], lv.BOX)) == 0
        rig.emit(event("off"))


@pytest.mark.parametrize("way", [(400, 0), (-400, 0), (0, 300), (0, -300)])
def test_the_arrow_goes_from_the_board_to_the_box(rig: UiRig, way: tuple[int, int]) -> None:
    """The white pixels: from the board to the box, and the wide head is at the box."""
    goal = target(kind="tilt")
    page = moving(rig, target=goal)
    board = np.array(goal.centre_px) + way
    rig.emit(live(rig, a=sight(*board, in_target=False), b=sight()))
    pixmap, at = drawn(page, "a")
    white = of_colour(pixmap, WHITE)[:, ::-1]  # (x, y)
    start, end = at(board), at(goal.centre_px)
    length = np.linalg.norm(end - start)
    along = (white - start) @ (end - start) / length
    across = np.abs((white - start) @ np.array([[0, -1], [1, 0]]) @ (end - start)) / length
    assert along.min() == pytest.approx(0, abs=4) and along.max() == pytest.approx(length, abs=4)
    near_box = along > length / 2
    assert across[near_box].max() > 1.5 * across[~near_box].max()
    assert len(of_colour(drawn(page, "b")[0], WHITE)) == 0
    rig.emit(live(rig, a=sight(*board, in_target=True), b=sight()))
    assert len(of_colour(drawn(page, "a")[0], WHITE)) == 0  # in the box: no arrow


def test_the_box_is_green_when_the_board_is_in_it(rig: UiRig) -> None:
    goal = target()
    page = moving(rig, target=goal)
    there = sight(*goal.centre_px)
    edge = lv.box_points(goal)[:2].mean(axis=0)  # of the box, not of the board
    for inside, colour, other in ((False, lv.BOX, lv.FOUND), (True, lv.FOUND, lv.BOX)):
        rig.emit(live(rig, a=replace(there, in_target=inside), b=sight()))
        pixmap, at = drawn(page, "a")
        near = {
            c: (np.linalg.norm(of_colour(pixmap, c)[:, ::-1] - at(edge), axis=1) < 12).any()
            for c in (colour, other)
        }
        assert near == {colour: True, other: False}


def test_the_box_of_a_new_target_is_not_green_before_its_first_result(rig: UiRig) -> None:
    """The last live result is that of the target before, also when no new one comes."""
    goal = target()
    page = moving(rig, target=goal)
    inside = sight(*goal.centre_px, in_target=True)
    rig.emit(live(rig, a=inside, b=sight()))
    assert len(of_colour(drawn(page, "a")[0], lv.BOX)) == 0
    new = replace(target(2), box_px=(700.0, 400.0, 1200.0, 700.0))
    rig.emit(event("move", trigger="still", target=new, pairs_wanted=20, coverage=coverage()))
    pixmap, at = drawn(page, "a")
    assert len(of_colour(pixmap, lv.BOX)) > 100  # the new box
    rig.emit(live(rig, number=1, a=inside, b=sight()))  # late, of the target before
    assert len(of_colour(drawn(page, "a")[0], lv.BOX)) > 100
    rig.emit(live(rig, number=2, a=inside, b=sight()))
    assert len(of_colour(drawn(page, "a")[0], lv.BOX)) == 0


def test_the_found_corners_are_drawn(rig: UiRig) -> None:
    """At their mirrored places, which are inside the outline."""
    page = moving(rig)
    corners = np.array([[560.0, 340.0], [600.0, 420.0], [720.0, 380.0]])
    rig.emit(live(rig, a=sight(), b=sight(corners_px=corners, ids=np.arange(3))))
    pixmap, at = drawn(page, "b")
    found = of_colour(pixmap, lv.FOUND)[:, ::-1]
    low, high = at((490 + 300, 300)), at((490, 500))
    inner = found[((found > low + 4) & (found < high - 4)).all(axis=1)]
    for corner in corners:
        assert np.linalg.norm(inner - at(corner), axis=1).min() < 1.5, corner
    away = [np.linalg.norm(inner - at(c), axis=1) for c in corners]
    assert np.min(away, axis=0).max() < 5  # and nothing else


def test_the_areas_with_corners_are_at_the_side_of_the_user(rig: UiRig) -> None:
    pixmap = lv.draw_picture(None, lv.Marks(CELLS), 640, 400)
    assert pixmap is not None
    done = np.argwhere(bright(pixmap, 1))  # the marks in the areas
    assert done[:, 1].min() >= 640 * 5 / 8 and done[:, 0].max() <= 400 * 2 / 5
    columns, rows = done[:, 1] * 8 // 640, done[:, 0] * 5 // 400
    assert set(zip(rows.tolist(), columns.tolist(), strict=True)) == {
        (r, c) for r in range(2) for c in range(5, 8)
    }
    assert lv.areas_text(coverage()) == "Areas with corners: camera A 6 of 40, camera B 6 of 40."
    assert lv.areas_text({}) == ""
    assert lv.draw_picture(None, lv.Marks(), 640, 400) is None


def test_the_areas_below_the_mat_are_not_asked_for(rig: UiRig) -> None:
    """Issue #679: they get no lines, and they are not in the number of the areas."""
    needed = ((True,) * 8,) * 4 + ((False,) * 8,)
    state = replace(coverage(((1,) * 8,) * 2 + ((0,) * 8,) * 3)["a"], required=needed)
    assert "16 of 32" in lv.areas_text({"a": state})
    assert "16 of 40" in lv.areas_text({"a": replace(state, required=())})
    page = moving(rig, coverage={"a": state, "b": state})
    assert page.display.panels["a"].picture._marks.needed == needed
    view, empty = np.zeros((400, 640, 3), dtype=np.uint8), ((0,) * 8,) * 5
    before, after = (
        pixels_of(lv.draw_picture(view, lv.Marks(empty, needed=n), 640, 400)) for n in ((), needed)
    )
    assert np.array_equal(before[:318], after[:318])
    assert before[325:].any() and not after[325:].any()


def test_the_box_has_the_tilt_of_the_core() -> None:
    """The same corners as the model of the core, which looks for a free place with it."""
    board = DEFAULT_BOARD
    tilts = {t.tilt: t for t in all_targets()}
    assert set(tilts) == {"any", "top_away", "bottom_away", "left_away", "right_away"}
    for tilt, one in tilts.items():
        size = one.width_px, one.height_px
        if one.kind == "coverage":
            one = next(t for t in all_targets() if t.tilt == "any" and t.kind == "more")
        want = bt._expected(one.camera, size, board, one.centre_px, one.distance_m, tilt)
        points = board.corner_points_m()[want.ids, :2] / board.size_m
        shape = lv.box_points(one)
        h = np.linalg.solve(*homography(shape))
        x, y = points.T
        w = h[6] * x + h[7] * y + 1
        got = np.stack([(h[0] * x + h[1] * y + h[2]) / w, (h[3] * x + h[4] * y + h[5]) / w], 1)
        assert np.abs(got - want.corners_px).max() < 1.0, tilt


def homography(shape: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    rows, values = [], []
    for (u, v), (x, y) in zip([(0, 0), (1, 0), (1, 1), (0, 1)], shape, strict=True):
        rows += [[u, v, 1, 0, 0, 0, -u * x, -v * x], [0, 0, 0, u, v, 1, -u * y, -v * y]]
        values += [x, y]
    return np.array(rows, dtype=float), np.array(values)


def test_a_refused_coverage_tells_the_side_of_the_user() -> None:
    solved = type("R", (), {})()
    solved.reasons = (
        Reason("refuse", "coverage", "show the board in the top left of the image", camera="a"),
        Reason("refuse", "orientation", "camera B is on the left side", camera=None),
    )
    lines = bc.reason_lines(solved)
    assert lines[0].endswith("show the board in the top right of the image" + lv.MIRROR_NOTE)
    assert lines[1] == "REFUSED: camera B is on the left side"


def test_the_message_and_the_card_tell_the_same_side(rig: UiRig) -> None:
    """The message of ``BoardCapture._on_solved`` shows at the same time as the card. The real
    reasons of pictures that leave the left half of the picture empty."""
    poses = [replace(p, u=0.75 + 0.3 * (p.u - 0.5)) for p in board_poses(24)]
    kept = truth_pictures(calibration_rig(), poses)
    solved = calibrate(kept, DEFAULT_BOARD, jackknife=False)
    reasons = [r for r in solved.refusals() if r.code == "coverage"]
    assert reasons and all("left" in r.text for r in reasons)
    page = taking(rig, "calculating")
    text = "; ".join(r.text for r in solved.refusals())
    rig.emit(
        out.Message(1, "warning", "calibration", f"The camera calibration is REFUSED: {text}"),
        event("failed", result=solved, status="refused", can_continue=True),
    )
    message = rig.window.messages.entries()[0]
    card = page.result_card.reasons.text()
    for reason in reasons:
        mine = lv.user_side(reason.text, lv.MIRROR_NOTE)
        assert words_of(mine) == [OTHER[w] for w in words_of(reason.text)] and mine != reason.text
        assert mine in message and mine in card
        assert reason.text not in message and reason.text not in card
    rig.emit(out.Message(1, "warning", "arm", reasons[0].text))  # not of the camera calibration
    assert rig.window.messages.entries()[0].endswith(reasons[0].text)


# ---------------------------------------------------------------- the words


WORDS = [
    ("board", "SHOW THE BOARD"),
    ("target", "MOVE TO THE BOX"),
    ("still", "HOLD STILL"),
    ("same", "MOVE"),
    ("time", "HOLD STILL"),
    ("now", "HOLD STILL"),
]


TOP_LEFT = "Camera A: show the board in the top left of the picture."


def test_the_words_of_the_automatic_picture(rig: UiRig) -> None:
    page = moving(rig, text=f"Move the board. {TOP_LEFT}")
    view = page.display
    assert view.word.text() == "MOVE"  # 20 s of the clock: no count
    assert "in the top right of the picture" in view.instruction.text()
    assert {w for w, _ in WORDS} | {"limit"} == set(out.BoardWaits.__args__)  # type: ignore[attr-defined]
    for waits, large in WORDS:
        rig.emit(live(rig, waits, f"text of {waits}."))
        assert (view.word.text(), view.instruction.text()) == (large, f"text of {waits}.")
    tilt = sight(in_target=False, change=("tilt_top_away",))
    rig.emit(live(rig, "target", "Tilt it more.", a=tilt, b=sight()))
    assert view.word.text() == "TILT THE BOARD"
    rig.emit(live(rig, "target", "Tilt it more.", b=sight()))  # nothing new of camera A
    assert view.word.text() == "TILT THE BOARD"
    rig.emit(live(rig, "target", "Move it.", a=sight(change=("up", "tilt_top_away"))))
    assert view.word.text() == "MOVE TO THE BOX"
    rig.emit(live(rig, "target", "Tilt it more.", a=tilt))
    rig.emit(live(rig, "still", "Hold it.", number=2))  # for another target
    assert view.word.text() == "MOVE" and "top right" in view.instruction.text()
    rig.emit(event("wait", text=WAIT_TEXT, trigger="still", target=target(), pairs_wanted=20))
    rig.emit(live(rig, "limit", WAIT_TEXT))
    assert view.word.text() == "WAIT" and view.instruction.text() == WAIT_TEXT


def test_the_list_of_what_is_missing_has_the_side_of_the_user(rig: UiRig) -> None:
    page = moving(rig, missing=("camera A: show the board in the top left of the image",))
    assert page.display.missing.text() == (
        "Still missing:\n- camera A: show the board in the top right of the image"
    )


def test_the_clock_and_the_other_phases_keep_their_words(rig: UiRig) -> None:
    page = moving(rig)
    view = page.display
    end = rig.proxy.now_ns() + 3 * S
    for phase, large in (("start", "GO TO THE UNIT  3"), ("still", "HOLD STILL  3")):
        rig.emit(event(phase, phase_end_ns=end, trigger="still", target=target(), pairs_wanted=20))
        rig.emit(live(rig, "board", "a text"))
        assert view.word.text() == large and "a text" not in view.instruction.text()
        assert (lv.MIRROR_TEXT in view.instruction.text()) is (phase == "start")
    rig.emit(event("move", phase_end_ns=end, trigger="still", target=None))  # the clock goes on
    assert view.word.text() == "MOVE  3"
    rig.emit(event("move", phase_end_ns=end, trigger="time"), live(rig, None, "", None))
    assert view.word.text() == "MOVE  3"


def test_the_start_tells_when_the_first_flashes_come(rig: UiRig) -> None:
    """In the mode "still", a board that is still at the end of the count starts them at once."""
    text = START
    page = moving(rig)  # the clock of the app operates
    rig.emit(event("off"))
    end = rig.proxy.now_ns() + 3 * S
    fields = {"text": text, "phase_end_ns": end, "pairs_wanted": 20}
    rig.emit(event("start", trigger="still", target=target(), **fields))
    view = page.display
    assert view.word.text() == "GO TO THE UNIT  3"
    assert view.instruction.text() == (
        f"Take the board and go to the unit. {bc.FIRST_STILL_TEXT} {lv.MIRROR_TEXT}"
    )
    soon = "The app takes the picture soon. Hold the board still."
    rig.emit(live(rig, "time", soon))
    assert view.word.text() == "HOLD STILL  3"
    assert view.instruction.text() == f"{soon} {bc.FIRST_STILL_TEXT}"
    rig.emit(live(rig, "target", "Move the board up."))  # it moved again
    assert view.word.text() == "GO TO THE UNIT  3" and lv.MIRROR_TEXT in view.instruction.text()
    rig.emit(event("off"))
    taking(rig, "start", trigger="time", **fields)
    rig.emit(live(rig, None, "", None))
    assert view.instruction.text() == f"{text} {lv.MIRROR_TEXT}"


def test_the_sentence_of_the_core_is_there() -> None:
    """The page puts a better one in its place."""
    source = Path(board_capture.__file__).read_text(encoding="utf-8")
    assert source.count(bc.FIRST_SOON) == 1


def test_an_old_live_result_tells_nothing(rig: UiRig) -> None:
    """After a fault of the live view, or while the core examines a pose, no event comes."""
    page = moving(rig)
    view = page.display
    rig.emit(live(rig, "still", "Hold the board still."))
    assert view.word.text() == "HOLD STILL"
    assert view.panels["a"].title.text() == "Camera A: 0.55 m, tilt 12\N{DEGREE SIGN}"
    assert view._timer.isActive()
    rig.clock.advance(3.5)
    view._timer.timeout.emit()
    assert view.word.text() == "MOVE" and view.instruction.text() == "text of move"
    assert view.panels["a"].title.text() == "Camera A: picture of 3 s ago"


def test_a_doubt_about_the_strobe_comes_first(rig: UiRig) -> None:
    page = moving(rig)
    rig.emit(out.LinkStatus(1, False, False, "lost"), armed(rig.proxy.now_ns(), unconfirmed=True))
    assert word(page) == cs.POSSIBLY_ON_WORD
    rig.emit(live(rig, "target", "Move the board nearer to the unit."))
    assert page.display.instruction.text() == bc.DOUBT_TEXT
    assert page.display.word.text() == "MOVE"


@pytest.mark.parametrize(
    ("one", "text"),
    [
        (None, "Camera A"),
        (no_picture(1), "Camera A: no light"),
        (BoardSight(1, False, "no_board", "x", 1280, 800, view=VIEW), "Camera A: no board found"),
        (sight(reason="saturated"), "Camera A: 0.55 m, tilt 12\N{DEGREE SIGN}, too bright"),
    ],
)
def test_the_line_above_a_picture(one: Any, text: str) -> None:
    assert lv.sight_title("a", one, 1)[0] == text


def test_the_pictures_are_live_until_the_pause(rig: UiRig) -> None:
    """In the two modes. Then the last pose shows, and a late live result does not come back."""
    pose = {c: CameraPose(True, 60, "board found", VIEW) for c in "ab"}
    for trigger in ("still", "time"):
        page = moving(rig, trigger=trigger, cameras=pose, pose_good=True)
        panels = page.display.panels
        assert panels["a"].title.text() == "Camera A: last pose"
        rig.emit(live(rig, number=None, a=sight()))
        assert panels["a"]._sight is not None and panels["b"]._sight is None
        assert "0.55 m" in panels["a"].title.text() and panels["a"].text.text() == "board found"
        assert not panels["a"].picture.pixmap().isNull()
        rig.emit(event("paused", can_continue=True, cameras=pose, trigger=trigger))
        rig.emit(live(rig, a=sight()))
        assert panels["a"]._sight is None and panels["a"].title.text() == "Camera A: last pose"
        assert page.display.word.text() == "PAUSED"
        rig.emit(event("off"))


def test_a_camera_without_light_shows_no_old_picture(rig: UiRig) -> None:
    page = moving(rig)
    rig.emit(live(rig, a=sight(), b=sight()))
    rig.emit(live(rig, "board", "Camera A: no light.", a=no_picture(1)))
    panel = page.display.panels["a"]
    assert panel.picture._view is None and panel.title.text() == "Camera A: no light"
    assert page.display.panels["b"].picture._view is VIEW


def test_one_beep_for_hold_still_of_each_target(rig: UiRig, monkeypatch: Any) -> None:
    moving(rig)
    beeps: list[int] = []

    def later(ms: int, _owner: Any, call: Any) -> None:
        if call == bc.QApplication.beep:
            beeps.append(ms)

    monkeypatch.setattr(bc.QTimer, "singleShot", later)
    for waits in ("target", "still", "target", "still", "now"):
        rig.emit(live(rig, waits, "text"))
    assert beeps == [0]


def test_no_live_event_sends_a_command(rig: UiRig) -> None:
    page = moving(rig)
    rig.clear_sent()
    for waits, _ in WORDS:
        rig.emit(live(rig, waits, "text"), light("on"))
        page.display._timer.timeout.emit()
    for phase in ("still", "picture", "move", "paused", "failed", "off"):
        rig.emit(event(phase, trigger="still", can_continue=True), live(rig))
    assert rig.fake_app.commands == []


# ---------------------------------------------------------------- the mode and the time


def test_the_mode_goes_with_the_click(rig: UiRig) -> None:
    """The board is the default. To select a mode sends nothing."""
    page = shown(rig)
    mode = page.values.mode
    rig.clear_sent()
    assert mode.trigger == "still" and "WITHOUT A COUNTDOWN" in mode.text.text()
    assert "without a countdown" in page.caution_label.text()
    mode.combo.setCurrentIndex(1)
    assert mode.trigger == "time" and mode.text.text() == bm.MODE_TEXTS["time"]
    assert rig.fake_app.commands == []
    page.start_button.click()
    assert rig.fake_app.commands[-1].start.trigger == "time"
    rig.emit(event("start"), event("paused", can_continue=True))
    assert mode.isVisible()
    mode.combo.setCurrentIndex(0)
    page.start_button.click()
    again = rig.fake_app.commands[-1].start
    assert (again.trigger, again.resume) == ("still", True)


def test_the_card_tells_that_no_countdown_comes(rig: UiRig) -> None:
    page = moving(rig)
    assert cs.ON_STILL_TEXT in page.state_label.text()
    rig.emit(event("move", trigger="time"))
    assert cs.ON_STILL_TEXT not in page.state_label.text() and cs.ON_TEXT in page.state_label.text()


def test_the_page_tells_that_a_still_board_outside_the_box_starts_the_flashes() -> None:
    """3 s: the rule of the core. Before the click and during the pictures."""
    assert board_capture.OTHER_STILL_S == 3.0
    assert "outside the box, when the board is still for 3 s" in bm.MODE_TEXTS["still"]
    assert "or for 3 s at another place" in cs.ON_STILL_TEXT
    assert "or for 3 s outside it" in bm.CONTINUE_TEXTS["still"]


@pytest.mark.parametrize("phase", ["paused", "failed"])
def test_the_mode_of_continue_is_beside_the_button(rig: UiRig, phase: str) -> None:
    page = in_phase(rig, phase, can_continue=True)
    rig.clear_sent()
    for index, trigger in enumerate(("still", "time")):
        page.values.mode.combo.setCurrentIndex(index)
        assert page.mode_label.isVisible()
        assert page.mode_label.text() == bm.CONTINUE_TEXTS[trigger]
    assert rig.fake_app.commands == []
    assert "WITHOUT A COUNTDOWN" in bm.CONTINUE_TEXTS["still"]
    assert "1.5 s of HOLD STILL before the flashes" in bm.CONTINUE_TEXTS["time"]
    page.start_button.click()
    assert rig.fake_app.commands[-1].start.trigger == "time"
    assert not page.mode_label.isVisible()
    rig.emit(event("start"), event("off"))
    assert not page.mode_label.isVisible()  # the values are at the right, without a scroll


def test_the_time_of_a_pose_changes_during_the_pictures(rig: UiRig) -> None:
    page = taking(rig, "move", trigger="time", pose_s=8.0)
    row = page.pose_row
    assert row.isVisible() and row.label.text() == "Time for each pose: 8 s"
    assert not row.less_button.isEnabled()
    row.more_button.click()
    row.more_button.click()  # before the answer of the core
    assert rig.fake_app.commands == [cmd.SetBoardPoseTime(9.0), cmd.SetBoardPoseTime(10.0)]
    assert row.label.text() == "Time for each pose: 10 s"
    rig.emit(event("move", trigger="time", pose_s=9.5))  # the core has the last word
    assert row.label.text() == "Time for each pose: 9.5 s"
    row.less_button.click()
    row.less_button.click()
    assert rig.fake_app.commands[-1] == cmd.SetBoardPoseTime(8.0) and len(rig.sent()) == 4
    rig.emit(event("move", trigger="time", pose_s=30.0))
    assert not row.more_button.isEnabled() and row.less_button.isEnabled()
    row.less_button.click()
    rig.emit(event("paused", trigger="time", pose_s=29.0, can_continue=True))
    assert not row.isVisible()
    page.start_button.click()
    assert rig.fake_app.commands[-1].start.pose_s == 29.0  # "Continue" keeps it


def test_fast_clicks_on_the_time_of_a_pose(rig: UiRig) -> None:
    """The first answer comes after the second click: the third click adds to the second one."""
    page = taking(rig, "move", trigger="time", pose_s=8.0)
    row = page.pose_row

    def answer(seconds: float) -> None:
        rig.emit(event("move", trigger="time", pose_s=seconds))

    row.more_button.click()
    row.more_button.click()
    answer(8.0)  # an event for another reason
    assert row.label.text() == "Time for each pose: 10 s"
    answer(9.0)
    assert row.label.text() == "Time for each pose: 10 s"
    row.more_button.click()
    assert rig.fake_app.commands[-1] == cmd.SetBoardPoseTime(11.0)
    answer(10.0)
    answer(11.0)
    assert row.label.text() == "Time for each pose: 11 s"
    row.more_button.click()
    rig.clock.advance(1.5)
    answer(11.0)  # no answer in this time: the core refused it
    assert row.label.text() == "Time for each pose: 11 s"


@pytest.mark.parametrize(
    ("now", "button", "sent"),
    [(29.0, "more", 30.0), (29.5, "more", 30.0), (8.5, "less", 8.0), (9.0, "less", 8.0)],
)
def test_the_limits_of_the_time_of_a_pose(rig: UiRig, now: float, button: str, sent: float) -> None:
    page = taking(rig, "move", trigger="time", pose_s=now)
    one = getattr(page.pose_row, f"{button}_button")
    one.click()
    one.click()
    assert rig.fake_app.commands == [cmd.SetBoardPoseTime(sent)]
    assert not one.isEnabled()


@pytest.mark.parametrize("phase", ["off", "paused", "calculating", "done", "failed"])
def test_no_time_of_a_pose_without_the_pictures(rig: UiRig, phase: str) -> None:
    page = in_phase(rig, phase, trigger="time", pose_s=8.0, can_continue=True)
    assert not page.pose_row.isVisible()
    page._pose_time(9.0)
    assert rig.fake_app.commands == []


def test_no_time_of_a_pose_in_the_mode_still_and_during_the_start(rig: UiRig) -> None:
    page = moving(rig)
    assert not page.pose_row.isVisible()
    page.step.set_pose_time(9.0)
    page.end_button.click()  # the end is on its way
    rig.clear_sent()
    rig.emit(event("move", trigger="time", pose_s=8.0))
    assert not page.pose_row.isVisible()
    page.step.set_pose_time(9.0)
    assert not [c for c in rig.fake_app.commands if isinstance(c, cmd.SetBoardPoseTime)]


# ---------------------------------------------------------------- the layout and the time


#: The longest instruction of the core for a target.
LONG_CHANGE = bt.change_text(["down", "right", "farther", "tilt_right_away"])


def assert_the_live_view_shows_without_a_scroll(
    rig: UiRig,
    least: int = 205,
) -> None:
    """In the two modes, each part that a person at the unit needs shows complete, the pictures have
    a useful height, and they do not move while the live texts change. The rule does not depend on
    the letters of the computer: the Windows runner of CI has letters 1 em wide."""
    page = shown(rig)
    view = page.display
    for size in ((1366, 768), (1600, 900), (1920, 1080)):
        rig.window.resize(*size)
        process_events(6)
        for trigger in ("still", "time"):
            fields = {
                **LONG_POSE,
                "trigger": trigger,
                "pose_s": 8.0,
                "coverage": coverage(),
                "target": target(kind="tilt") if trigger == "still" else None,
                "text": f"Move the board. {target(kind='tilt').text}",
            }
            rig.emit(event("start", trigger=trigger), event("move", **fields))
            process_events(6)
            heights = set()
            for text in ("Hold the board still.", LONG_CHANGE, "Hold the board still."):
                rig.emit(live(rig, "target", text) if trigger == "still" else live(rig, None))
                process_events(6)
                heights.add(view.panels["a"].picture.height())
                seen: list[Any] = [view.word, view.instruction, view.pose, view.count, view.missing]
                seen += [p.text for p in view.panels.values()]
                seen += [p.title for p in view.panels.values()]
                seen += [page.end_button, page.calculate_button]
                if trigger == "time":
                    seen += [page.pose_row.label, page.pose_row.less_button]
                    seen += [page.pose_row.more_button]
                for widget in seen:
                    where = (size, trigger, widget.text(), sizes_of(page))
                    assert widget.isVisible() and is_seen(page, widget), where
                    if isinstance(widget, QLabel) and widget.wordWrap():
                        assert widget.height() >= widget.heightForWidth(widget.width()), where
                for panel in view.panels.values():
                    places = panel.picture.geometry(), panel.text.geometry()
                    assert panel.picture.isVisible() and places[0].bottom() < places[1].top()
            assert min(heights) >= least, (size, trigger, heights)
            assert len(heights) == 1, (size, trigger, heights)
            for waits in ("board", "time"):  # the phase "start", with its longest text
                sizes = "square 18.000 mm, marker 13.000 mm."
                text = f"All the pictures use the new sizes of the board: {sizes} {START}"
                rig.emit(event("start", **{**fields, "text": text}), live(rig, waits, "Hold it."))
                process_events(6)
                for widget in (view.word, view.instruction, view.missing, page.end_button):
                    assert is_seen(page, widget), (size, trigger, waits, sizes_of(page))
                assert view.panels["a"].picture.height() >= least, (size, trigger, waits)
    rig.emit(event("off"))


START = f"Take the board and go to the unit. {bc.FIRST_SOON}"


def assert_the_mode_shows_beside_continue(rig: UiRig) -> None:
    """In a pause and after a refused result, without a scroll: the values are below the edge."""
    page = shown(rig)
    pause = (
        "Camera calibration paused: the light of the strobe ended. The app keeps the good pictures."
        " Continue, or calculate with them."
    )
    for size in ((1366, 768), (1600, 900), (1920, 1080)):
        rig.window.resize(*size)
        process_events(6)
        for phase in ("paused", "failed"):
            more = {"result": result(), "status": "refused"} if phase == "failed" else {}
            fields = {**LONG_POSE, "text": pause, "can_continue": True, **more}
            rig.emit(event("move"), event(phase, **fields))
            for index, trigger in enumerate(("still", "time")):
                page.values.mode.combo.setCurrentIndex(index)
                process_events(6)
                assert page.mode_label.text() == bm.CONTINUE_TEXTS[trigger]
                for widget in (page.mode_label, page.caution_label, page.start_button):
                    where = (size, phase, trigger, widget.text(), sizes_of(page))
                    assert widget.isVisible() and is_seen(page, widget), where
                label = page.mode_label
                assert label.height() >= label.heightForWidth(label.width())
    page.values.mode.combo.setCurrentIndex(0)
    rig.emit(event("off"))


@pytest.mark.parametrize("letters", [1.0, 1.1, 1.25])
def test_the_mode_shows_beside_continue(rig: UiRig, letters: float, monkeypatch: Any) -> None:
    with_larger_letters(monkeypatch, min(letters, 1.1) if font_boxes()[0] else letters)
    assert_the_mode_shows_beside_continue(rig)


def test_the_live_view_shows_without_a_scroll(rig: UiRig) -> None:
    assert_the_live_view_shows_without_a_scroll(rig)


def test_the_live_view_shows_with_larger_letters(rig: UiRig, monkeypatch: Any) -> None:
    """As on a computer with larger letters."""
    with_larger_letters(monkeypatch, 1.1 if font_boxes()[0] else 1.25)
    assert_the_live_view_shows_without_a_scroll(rig)


def test_one_line_has_the_height_of_two(rig: UiRig) -> None:
    """Else the pictures move by 1 or 2 pixels with the first long text."""
    display = moving(rig).display
    for size in range(14, 42):
        display.instruction.setStyleSheet(f"font-size: {size}px; font-weight: 700;")
        heights = []
        for text in ("one", "one\ntwo"):
            display._lines = 0
            display.instruction.setText(text)
            heights.append(display._instruction_height(600))
        assert heights[0] == heights[1], (size, heights)


@pytest.mark.parametrize("letters", [1.0, 1.1])
def test_the_mode_shows_before_the_start(rig: UiRig, letters: float, monkeypatch: Any) -> None:
    """Not with letters 1 em wide: then the page has one column, and the values are below the
    warnings and the button."""
    if font_boxes()[0]:
        pytest.skip("no fonts: the page has one column")
    with_larger_letters(monkeypatch, letters)
    page = shown(rig)
    for size in ((1366, 768), (1920, 1080)):
        rig.window.resize(*size)
        process_events(6)
        page.scroll.verticalScrollBar().setValue(0)
        for widget in (page.values.mode.combo, page.values.mode.text, page.start_button):
            assert widget.isVisible() and is_seen(page, widget), (size, widget)


def test_an_update_of_the_two_pictures_takes_less_than_15_ms(rig: UiRig) -> None:
    """The limit of ``test_ui_live_view.py`` for a pair of 1280 x 800. The core gives pictures of
    640 pixels from it. Sixty corners, the box, the arrow and all the areas."""
    rig.window.resize(1920, 1080)
    page = moving(rig)
    process_events(6)
    rng = np.random.default_rng(1)
    views = [rng.integers(0, 255, (400, 640, 3), dtype=np.uint8) for _ in range(2)]
    corners = rng.uniform((500, 320), (780, 480), (60, 2))
    times = []
    for k in range(40):  # the best of 20 for each picture: other programs use the computer
        one = sight(view=views[k % 2], corners_px=corners, ids=np.arange(60), in_target=False)
        now = live(rig, "target", "Move the board up.", a=one, b=one)
        start = time.perf_counter()
        page.display.show_live(now)
        for panel in page.display.panels.values():
            panel.picture.repaint()
        times.append(time.perf_counter() - start)
    slowest = slowest_best_update(times, 2)
    print(f"\none update: {slowest * 1000:.1f} ms")
    assert slowest < 0.015, f"best update of the slowest picture {slowest * 1000:.1f} ms"


# ---------------------------------------------------------------- synthetic pictures


@pytest.fixture(scope="module")
def renderer() -> FastBoardRenderer:
    return FastBoardRenderer(calibration_rig())


def pictures(renderer: FastBoardRenderer, pose: BoardPose) -> dict[str, np.ndarray]:
    return next(images for _, images in renderer.pictures([pose], seed=1))


def test_a_board_that_the_user_moves_to_the_box_goes_into_it(
    rig: UiRig,
    renderer: FastBoardRenderer,
) -> None:
    """A synthetic board where the box is: its outline is on the box that the page draws, for each
    tilt. The box of a user who obeys the page is thus that of the core."""
    seen = set()
    for one in all_targets():
        if one.tilt in seen:
            continue
        seen.add(one.tilt)
        images = pictures(renderer, user_pose(one))
        found = board_sight(images[one.camera], DEFAULT_BOARD, 1, far_corners=True)
        assert found.found and bt.changes(one, found, (8, 5)) == (), one.text
        away = np.linalg.norm(np.asarray(found.outline_px) - lv.box_points(one), axis=1)
        assert away.max() < 45, (one.text, away)  # another lens, and a box that is 60 px free
    assert len(seen) == 5


# ---------------------------------------------------------------- the real core


def show_board(rig: Any, images: dict[str, np.ndarray]) -> None:
    for camera, scene in rig.sim.stream_scenes.items():
        scene.watch = (images[camera] * 0.3).astype(np.uint8)
        scene.calibration = images[camera]


def test_the_real_pictures_when_the_board_is_in_the_box(
    real: Any,
    renderer: FastBoardRenderer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One click. The user follows the box two times, and the page sends nothing more.

    The usual 6 s between two poses are 400 periods of the test cameras: a burst that the closed
    shutter cuts (``CUT`` in ``test_ui_calibration_step.py``) is then cut each time. 1 s is not a
    multiple of the period. The tests of the core do the same."""
    monkeypatch.setattr(board_capture, "AUTO_MIN_S", 1.0)
    rig = real
    commands = spied(rig, monkeypatch)
    rig.window.calibration_page.values.mode.combo.setCurrentIndex(0)
    page = start_real(rig)
    assert page.step.last.trigger == "still"
    view = page.display
    rig.wait(lambda: view.panels["a"]._sight is not None, what="the live view")
    assert view.panels["a"].title.text().startswith("Camera A: 0.")
    for _ in range(2):
        rig.wait(lambda: page.step.last.target is not None, 40.0, "a target")
        goal, pairs = page.step.last.target, page.step.last.pairs
        show_board(rig, pictures(renderer, user_pose(goal)))
        rig.wait(lambda n=pairs: page.step.last.pairs > n, 40.0, "the good picture")
        rig.wait(lambda g=goal: page.step.last.target not in (None, g), 40.0, "the next target")
    assert page.step.last.pose_by == "target" and arms(commands) == 1 and starts(commands) == []
    assert any(n for row in page.step.last.coverage["a"].cells for n in row)
    sent = [type(c).__name__ for c in commands if not isinstance(c, cmd.ReadSettings)]
    assert sent == ["UserActivity", "ArmAndStartBoardCapture"]


def test_the_real_first_picture_has_its_warning_before_it(
    real: Any,
    renderer: FastBoardRenderer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The board is still from the start: the page tells it in the phase "start", and the first
    flashes come at the end of the count."""
    rig = real
    rig.window.calibration_page.values.mode.combo.setCurrentIndex(0)
    changes: list[tuple[str, int]] = []
    texts: list[tuple[str, str]] = []
    page = rig.window.calibration_page
    view = page.display

    def see(event: Any) -> None:
        if not changes or changes[-1][0] != event.phase:
            changes.append((event.phase, event.t_ns))

    def tell(_event: Any) -> None:
        texts.append((view.word.text(), view.instruction.text()))

    start_real(rig)
    see(page.step.last)
    rig.proxy.events.board_capture.connect(see)
    rig.proxy.events.board_live.connect(tell)
    rig.wait(lambda: page.step.last.target is not None, what="a target")
    show_board(rig, pictures(renderer, user_pose(page.step.last.target)))
    rig.wait(lambda: page.step.last.phase == "picture", 40.0, "the first picture")
    assert [p for p, _ in changes] == ["start", "move", "picture"]
    wait_ms = (changes[2][1] - changes[1][1]) / 1e6
    print(f"\nfrom the end of the count to the phase picture: {wait_ms:.0f} ms")
    told = [(w, t) for w, t in texts if w.startswith("HOLD STILL  ")]  # with the count
    assert told and all(bc.FIRST_STILL_TEXT in t for _, t in told)
    assert page.step.last.pose_by == "target"


def test_the_real_time_of_a_pose(real: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    rig = real
    commands = spied(rig, monkeypatch)
    page = start_real(rig)
    rig.wait(page.pose_row.isVisible, what="the row")
    arms_before = len(rig.arm_lines())
    page.pose_row.more_button.click()
    page.pose_row.more_button.click()  # 9 s is a multiple of the period of the test cameras
    rig.wait(lambda: page.step.last.pose_s == 10.0, what="the answer of the core")
    assert page.step.last.trigger == "time" and page.pose_row.label.text().endswith("10 s")
    assert len(rig.arm_lines()) == arms_before and arms(commands) == 1
    good_pose(rig, page)
    assert view_is_live(page)


def view_is_live(page: cs.CalibrationStepPage) -> bool:
    panels = page.display.panels.values()
    return all(p._sight is not None and p.picture._view is not None for p in panels)
