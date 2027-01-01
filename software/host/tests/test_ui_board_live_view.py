"""The live view, the target box and the mode of the pictures on the page "Camera calibration"
(issue #665): ``ui/board_live_view.py``, ``ui/board_mode.py`` and their places in the display and on
the page, with the fake core and with the real one.

SAFETY: nothing of this part arms, starts or flashes. ``test_calibration_arms_places.py`` examines
the source; the tests here examine what goes to the core."""

# ruff: noqa: F811 (the fixtures of the other test file)

from __future__ import annotations

import re
import time
from dataclasses import replace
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
from flopshot.core import board_capture
from flopshot.core import commands as cmd
from flopshot.core import outputs as out
from flopshot.core.board_capture import WAIT_TEXT
from flopshot.synth.camcal import BoardPose, FastBoardRenderer, calibration_rig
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


def test_each_text_of_the_core_gets_the_side_of_the_user() -> None:
    other = {"left": "right", "right": "left"}
    texts = [t.text for t in all_targets()] + [bt.change_text([c]) for c in bt.CHANGE_TEXT]
    texts += guidance([], DEFAULT_BOARD).missing
    assert sum(bool(words_of(t)) for t in texts) > 10
    for text in texts:
        mine = lv.user_side(text)
        assert words_of(mine) == [other[w] for w in words_of(text)], text
        assert "to the left of the picture" not in mine and "at the left of the" not in mine
    assert lv.user_side(bt.change_text(["up", "left"])) == "Move the board up and to your right."
    assert "its edge at your right farther away" in lv.user_side(bt.change_text(["tilt_left_away"]))
    assert lv.user_side("in the top left, bottom right of the image") == (
        "in the top right, bottom left of the image"
    )


def bright(pixmap: Any, channel: int) -> np.ndarray:
    """Where this colour channel is much larger than the other ones: (rows, columns)."""
    image = pixmap.toImage().convertToFormat(pixmap.toImage().Format.Format_RGB888)
    data = np.frombuffer(image.constBits(), np.uint8)
    data = data.reshape(image.height(), image.bytesPerLine())[:, : image.width() * 3]
    data = data.reshape(image.height(), image.width(), 3).astype(int)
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
    result = type("R", (), {})()
    result.reasons = (
        Reason("refuse", "coverage", "show the board in the top left of the image", camera="a"),
        Reason("refuse", "orientation", "camera B is on the left side", camera=None),
    )
    lines = bc.reason_lines(result)
    assert "top right of the image (as in the mirror pictures" in lines[0]
    assert lines[1] == "REFUSED: camera B is on the left side"


# ---------------------------------------------------------------- the words


WORDS = [
    ("board", "SHOW THE BOARD"),
    ("target", "MOVE TO THE BOX"),
    ("still", "HOLD STILL"),
    ("same", "MOVE"),
    ("time", "HOLD STILL"),
    ("now", "HOLD STILL"),
]


def test_the_words_of_the_automatic_picture(rig: UiRig) -> None:
    page = moving(rig, text="Move the board. Camera A: show the board in the top left of the x.")
    view = page.display
    assert view.word.text() == "MOVE"  # 20 s of the clock: no count
    assert "in the top right of the x" in view.instruction.text()
    assert {w for w, _ in WORDS} | {"limit"} == set(out.BoardWaits.__args__)  # type: ignore[attr-defined]
    for waits, large in WORDS:
        rig.emit(live(rig, waits, f"text of {waits}."))
        assert (view.word.text(), view.instruction.text()) == (large, f"text of {waits}.")
    tilt = sight(in_target=False, change=("tilt_top_away",))
    rig.emit(live(rig, "target", "Tilt it more.", a=tilt, b=sight()))
    assert view.word.text() == "TILT THE BOARD"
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
    usual_letters: bool = True,
) -> None:
    """In the two modes, each part that a person at the unit needs shows complete, and the pictures
    do not move while the live texts change."""
    page = shown(rig)
    view = page.display
    for size, least in (((1366, 768), 100), ((1920, 1080), 200)):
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
            if usual_letters:
                assert min(heights) >= least, (size, trigger, heights)
                assert len(heights) == 1, (size, trigger, heights)
    rig.emit(event("off"))


def test_the_live_view_shows_without_a_scroll(rig: UiRig) -> None:
    assert_the_live_view_shows_without_a_scroll(rig)


def test_the_live_view_shows_with_larger_letters(rig: UiRig, monkeypatch: Any) -> None:
    """As on a computer with larger letters: a picture can be lower, but each part shows."""
    with_larger_letters(monkeypatch, 1.1 if font_boxes()[0] else 1.25)
    assert_the_live_view_shows_without_a_scroll(rig, usual_letters=False)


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
