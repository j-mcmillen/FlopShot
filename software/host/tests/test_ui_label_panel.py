"""The labelling view (ui/label_panel.py, V9-T2, issue #107) on a copy of the example record,
with the real image label store. The jobs run at once (no worker thread)."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path
from typing import Any

import pytest
from label_rig import (
    BALLS,
    CLUB,
    TAG,
    StoreEditor,
    copy_session,
    current,
    make_panel,
    seed_finder,
    seed_vlm,
)
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from ui_rig import process_events, qapp

from flopshot.storage import annotations as store
from flopshot.storage.annotations import FrameState, NewBall
from flopshot.ui.keys import LabelAction, LabelKey

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

K = Qt.Key
M = Qt.KeyboardModifier


@pytest.fixture
def session(tmp_path: Path) -> Path:
    qapp()
    return copy_session(tmp_path)


def record(session: Path) -> Path:
    return session / "records" / "0001_shot"


def press(panel: Any, key: K, modifiers: M = M.NoModifier) -> None:
    QTest.keyClick(panel.canvas, key, modifiers)


def state(session: Path, camera: str = "a", kind: str = "ball") -> FrameState:
    annotations = store.read_annotations(record(session)).annotations
    return store.frame_state(annotations, camera, 0, kind)  # type: ignore[arg-type]


def test_the_view_shows_the_frames_of_camera_a_then_b_with_the_finder_items(session: Path) -> None:
    seed_finder(record(session), items=(*BALLS, CLUB))
    panel = make_panel(session)
    assert [f.key for f in panel.frames] == [("a", 0), ("b", 0)]
    assert panel.canvas.has_image
    assert panel.item_list.count() == 4
    assert "balls_overlap" not in panel.tags_label.text()
    assert "examined by a source" in panel.state_label.text()
    # left to right: the club box (x 150) first, then the balls
    assert [i.type for i in panel.items()] == ["club", "ball", "ball", "ball"]


def test_enter_confirms_each_finder_item_completes_the_frame_and_shows_the_next(
    session: Path,
) -> None:
    seed_finder(record(session), items=(*BALLS, CLUB))
    panel = make_panel(session)
    press(panel, K.Key_Return)
    assert state(session) is FrameState.HUMAN_WITH_LABELS
    assert state(session, kind="club") is FrameState.HUMAN_WITH_LABELS
    human = current(record(session), camera="a", source="human")
    assert sorted(i.type for i in human if i.type != "examination") == ["ball"] * 3 + ["club"]
    assert all(i.confirmed_from in i.replaces for i in human if i.type in ("ball", "club"))
    assert panel.frame().key == ("b", 0)
    assert "Read the file" not in panel.message.text()


def test_shift_enter_completes_ball_only(session: Path) -> None:
    seed_finder(record(session), items=(*BALLS, CLUB))
    panel = make_panel(session)
    press(panel, K.Key_Return, M.ShiftModifier)
    assert state(session) is FrameState.HUMAN_WITH_LABELS
    assert state(session, kind="club") is FrameState.SOURCE_ONLY
    assert current(record(session), camera="a", type="club")[0].source == "finder"


def test_a_frame_without_items_completed_is_a_frame_without_a_ball(session: Path) -> None:
    panel = make_panel(session)
    press(panel, K.Key_Return)
    assert state(session) is FrameState.HUMAN_NO_OBJECT


def test_tab_selects_from_left_to_right_and_delete_removes_the_object_of_two_sources(
    session: Path,
) -> None:
    seed_finder(record(session), items=BALLS)
    seed_vlm(record(session), (NewBall(301.0, 561.0, 48.5, confidence=0.9),))
    panel = make_panel(session)
    press(panel, K.Key_Tab)
    first = panel.annotations.item(panel.selected)
    assert first is not None and first.x == pytest.approx(300.2)
    press(panel, K.Key_Delete)
    removed = [
        i for i in store.read_annotations(record(session)).annotations.items if i.state == "removed"
    ]
    assert sorted(i.source for i in removed) == ["finder", "vlm"]
    selected = panel.annotations.item(panel.selected)
    assert selected is not None and selected.x == pytest.approx(533.1)  # the next item


def test_arrows_and_size_keys_make_a_draft_and_space_writes_a_correction(session: Path) -> None:
    seed_finder(record(session), items=BALLS)
    panel = make_panel(session)
    press(panel, K.Key_Tab)
    old = panel.selected
    press(panel, K.Key_Right, M.ShiftModifier)
    press(panel, K.Key_Up)
    press(panel, K.Key_BracketRight)
    assert panel.drafts and not current(record(session), source="human")
    assert "not written" in panel.item_list.item(0).text()
    press(panel, K.Key_Space)
    (human,) = current(record(session), type="ball", source="human")
    assert (human.x, human.y, human.r) == pytest.approx((310.2, 559.4, 48.6))
    assert human.replaces == (old,) and human.confirmed_from is None
    assert not panel.drafts


def test_a_flash_and_at_rest_with_space_give_a_confirmation(session: Path) -> None:
    seed_finder(record(session), items=BALLS)
    panel = make_panel(session)
    press(panel, K.Key_Tab)
    old = panel.selected
    press(panel, K.Key_2)
    press(panel, K.Key_A)
    press(panel, K.Key_Space)
    (human,) = current(record(session), type="ball", source="human")
    assert (human.flash, human.at_rest, human.confirmed_from) == (2, True, old)
    assert (human.x, human.y, human.r) == pytest.approx((300.2, 560.4, 48.1))


def test_a_flash_out_of_the_frame_flashes_is_refused(session: Path) -> None:
    seed_finder(record(session), items=BALLS)
    panel = make_panel(session)
    press(panel, K.Key_Tab)
    press(panel, K.Key_7)
    assert "3 flashes" in panel.message.text() and not panel.drafts


def test_a_draft_is_written_when_the_person_selects_another_item(session: Path) -> None:
    seed_finder(record(session), items=BALLS)
    panel = make_panel(session)
    press(panel, K.Key_Tab)
    press(panel, K.Key_Down)
    press(panel, K.Key_Tab)
    (human,) = current(record(session), type="ball", source="human")
    assert human.y == pytest.approx(561.4)


def test_complete_with_a_draft_corrects_that_item(session: Path) -> None:
    seed_finder(record(session), items=BALLS)
    panel = make_panel(session)
    press(panel, K.Key_Tab)
    press(panel, K.Key_Left)
    panel.do(LabelKey(LabelAction.COMPLETE))
    balls = current(record(session), type="ball", camera="a")
    assert len(balls) == 3 and all(b.source == "human" for b in balls)
    moved = [b for b in balls if b.confirmed_from is None]
    assert len(moved) == 1 and moved[0].x == pytest.approx(299.2)


def test_an_agreeing_human_item_is_replaced_not_copied_at_completion(session: Path) -> None:
    panel = make_panel(session)
    panel.add(NewBall(300.0, 560.0, 48.0))  # the person first
    seed_finder(record(session), items=BALLS)  # then the finder (a different program)
    panel.read_again()
    press(panel, K.Key_Return)
    balls = current(record(session), type="ball", camera="a")
    assert len(balls) == 3 and all(b.source == "human" for b in balls)


def test_the_mouse_adds_a_ball_and_a_club_box(session: Path) -> None:
    panel = make_panel(session)
    panel.show()
    process_events()
    canvas = panel.canvas
    to_view = canvas.mapFromScene

    def drag(start: tuple[float, float], end: tuple[float, float]) -> None:
        a, b = to_view(*start), to_view(*end)
        QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, M.NoModifier, a)
        QTest.mouseMove(canvas.viewport(), QPoint((a.x() + b.x()) // 2, (a.y() + b.y()) // 2))
        QTest.mouseMove(canvas.viewport(), b)
        QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, M.NoModifier, b)

    drag((400, 400), (440, 400))
    press(panel, K.Key_K)
    drag((100, 100), (180, 160))
    (ball,) = current(record(session), type="ball")
    (club,) = current(record(session), type="club")
    scale = 1.0 / canvas.transform().m11()
    assert ball.source == "human" and ball.r == pytest.approx(40, abs=2 * scale)
    assert club.box_x_max - club.box_x_min == pytest.approx(80, abs=2 * scale)
    assert (club.x, club.y) == pytest.approx(
        ((club.box_x_min + club.box_x_max) / 2, (club.box_y_min + club.box_y_max) / 2)
    )
    panel.close()


def test_a_drag_of_the_selected_circle_moves_it(session: Path) -> None:
    seed_finder(record(session), items=BALLS)
    panel = make_panel(session)
    panel.show()
    process_events()
    canvas = panel.canvas
    a, b = canvas.mapFromScene(533.1, 519.1), canvas.mapFromScene(553.1, 519.1)
    QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, M.NoModifier, a)
    QTest.mouseMove(canvas.viewport(), b)
    QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, M.NoModifier, b)
    (draft,) = panel.drafts.values()
    assert draft.geometry.x == pytest.approx(553.1, abs=2 / canvas.transform().m11())
    panel.close()


def test_tag_keys_add_remove_and_confirm(session: Path) -> None:
    seed_finder(record(session), items=(*BALLS, TAG))
    panel = make_panel(session)
    press(panel, K.Key_G)
    assert [t.tag for t in current(record(session), type="tag", source="human")] == ["glare"]
    press(panel, K.Key_G)
    assert not current(record(session), type="tag", source="human")
    press(panel, K.Key_V)  # the finder gave balls_overlap: the key confirms it
    (tag,) = current(record(session), type="tag")
    assert (tag.source, tag.tag, tag.confirmed_from is not None) == ("human", "balls_overlap", True)


def test_undo_and_redo_of_a_completion(session: Path) -> None:
    seed_finder(record(session), items=BALLS)
    panel = make_panel(session)
    press(panel, K.Key_Return)
    assert state(session) is FrameState.HUMAN_WITH_LABELS
    press(panel, K.Key_PageUp)
    press(panel, K.Key_Z, M.ControlModifier)
    assert state(session) is FrameState.SOURCE_ONLY
    assert len(current(record(session), type="ball", source="finder")) == 3
    press(panel, K.Key_Z, M.ControlModifier)
    assert state(session) is FrameState.HUMAN_WITH_LABELS


def test_undo_without_a_change_of_a_person_tells_it(session: Path) -> None:
    panel = make_panel(session)
    press(panel, K.Key_Z, M.ControlModifier)
    assert "No change of a person" in panel.message.text()


def test_a_completion_after_a_different_program_added_an_item_is_refused_and_shows_it(
    session: Path,
) -> None:
    seed_finder(record(session), items=BALLS)
    panel = make_panel(session)
    seed_vlm(record(session), (NewBall(900.0, 430.0, 41.0, confidence=0.8),))  # after the read
    press(panel, K.Key_Return)
    assert state(session) is FrameState.SOURCE_ONLY  # nothing written
    assert "different program" in panel.message.text()
    assert panel.frame().key == ("a", 0)
    assert any(i.source == "vlm" for i in panel.items())  # the new item shows
    press(panel, K.Key_Return)
    assert state(session) is FrameState.HUMAN_WITH_LABELS


def test_a_store_refusal_in_the_copy_reads_the_file_again(session: Path) -> None:
    seed_finder(record(session), items=BALLS)
    panel = make_panel(session)
    seed_finder(record(session), items=BALLS[:1])  # outdates the items that the view shows
    press(panel, K.Key_Tab)
    press(panel, K.Key_Delete)
    assert "different program" in panel.message.text()
    assert len(panel.items()) == 1


def test_next_frame_at_the_last_frame_asks_for_the_next_record(session: Path) -> None:
    panel = make_panel(session)
    steps: list[int] = []
    panel.step_record = lambda step: steps.append(step) or False
    press(panel, K.Key_PageDown)
    assert panel.frame().key == ("b", 0)
    press(panel, K.Key_Period)
    assert steps == [1] and "No next record" in panel.message.text()
    press(panel, K.Key_Comma)
    press(panel, K.Key_PageUp)
    assert steps == [1, -1]


def test_esc_is_not_taken_by_the_view(session: Path) -> None:
    panel = make_panel(session)
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QKeyEvent

    event = QKeyEvent(QEvent.Type.KeyPress, K.Key_Escape, M.NoModifier)
    assert panel.on_key(event) is False


def test_the_help_lists_each_key_and_h_hides_it(session: Path) -> None:
    panel = make_panel(session)
    panel.show()
    for name in ("Enter", "Space", "Ctrl+Z", "Tab"):
        assert name in panel.help.text()
    press(panel, K.Key_H)
    assert not panel.help.isVisible()
    panel.close()


def test_a_missed_or_empty_record_shows_a_text(session: Path) -> None:
    from types import SimpleNamespace

    from flopshot.ui.label_panel import LabelPanel

    panel = LabelPanel(editor_factory=lambda _r: StoreEditor())
    missed = SimpleNamespace(
        folder=session, session_folder=session, session_name="x", number=2, kind="missed"
    )
    panel.show_record(missed, None)
    assert panel.frames == [] and not panel.canvas.has_image
    press(panel, K.Key_Return)
    assert "no frame" in panel.message.text()


# ---------------------------------------------------------------- the 100-in-20-minutes target


def test_key_presses_of_typical_frames(session: Path) -> None:
    """The keys for typical frames of the first target (100 frames in 20 minutes): the finder
    gave the items, the person checks them. Prints the counts (pytest -s)."""
    cases: dict[str, int] = {}

    def run(name: str, items: tuple[Any, ...], keys: list[tuple[K, M]], check: Any) -> None:
        folder = record(session)
        (folder / store.FILE_NAME).unlink(missing_ok=True)
        seed_finder(folder, items=items)
        panel = make_panel(session)
        for key, modifiers in keys:
            press(panel, key, modifiers)
        assert check(), name
        cases[name] = len(keys)

    plain = M.NoModifier
    # 1. All finder items are correct: Enter.
    run(
        "all correct",
        (*BALLS, CLUB),
        [(K.Key_Return, plain)],
        lambda: state(session) is FrameState.HUMAN_WITH_LABELS,
    )
    # 2. One false ball (the third): Tab x4 (club first), Delete, Enter.
    run(
        "one false item",
        (*BALLS, CLUB),
        [(K.Key_Tab, plain)] * 4 + [(K.Key_Delete, plain), (K.Key_Return, plain)],
        lambda: len(current(record(session), type="ball", source="human")) == 2,
    )
    # 3. One circle 3 px off and 1 px too small: Tab, 3 arrows, 2 size keys, Enter.
    run(
        "one small correction",
        BALLS,
        [(K.Key_Tab, plain)]
        + [(K.Key_Right, plain)] * 3
        + [(K.Key_BracketRight, plain)] * 2
        + [(K.Key_Return, plain)],
        lambda: any(b.confirmed_from is None for b in current(record(session), type="ball")),
    )
    # 4. The flash of each of 3 balls: (Tab, digit) x3, Enter.
    run(
        "flash of 3 balls",
        BALLS,
        [
            (K.Key_Tab, plain),
            (K.Key_0, plain),
            (K.Key_Tab, plain),
            (K.Key_1, plain),
            (K.Key_Tab, plain),
            (K.Key_2, plain),
            (K.Key_Return, plain),
        ],
        lambda: sorted(b.flash for b in current(record(session), type="ball")) == [0, 1, 2],
    )
    # 5. Glare and overlap: two tag keys, Enter.
    run(
        "two tags",
        BALLS,
        [(K.Key_G, plain), (K.Key_V, plain), (K.Key_Return, plain)],
        lambda: len(current(record(session), type="tag")) == 2,
    )
    print("\nkeys for one frame:", cases)
    assert cases["all correct"] == 1
    assert max(cases.values()) <= 7


def test_the_real_editor_writes_under_the_session_lock_and_tells_a_conflict(
    session: Path,
) -> None:
    from label_rig import summary

    from flopshot.dataset.annotation_edit import AnnotationEditor
    from flopshot.storage.reader import read_shot
    from flopshot.ui.label_panel import LabelPanel

    seed_finder(record(session), items=BALLS)
    panel = LabelPanel()  # the default editor: AnnotationEditor of task V9-T1
    panel.show_record(summary(session), read_shot(record(session), load_images=True))
    assert isinstance(panel.editor(), AnnotationEditor)
    press(panel, K.Key_Tab)
    press(panel, K.Key_Space)
    assert len(current(record(session), type="ball", source="human")) == 1
    seed_finder(record(session), items=BALLS[:1])  # a different program outdates the items
    # The view still shows the old items; Space selected the second ball, which is outdated
    # in the file now.
    selected = panel.annotations.item(panel.selected)
    assert selected is not None and selected.source == "finder"
    press(panel, K.Key_Delete)
    assert "different program" in panel.message.text()


def test_the_centre_of_a_pixel_is_its_image_coordinate(session: Path) -> None:
    """Fix of finding 2 (section 5.9.3): no shift of half a pixel between image and labels."""
    from PySide6.QtCore import QPointF, QRectF

    panel = make_panel(session)
    panel.show()
    process_events()
    canvas = panel.canvas
    pixmap = canvas._pixmap
    size = pixmap.pixmap().size()
    assert canvas.scene().sceneRect() == QRectF(-0.5, -0.5, size.width(), size.height())
    canvas.fit_mode = False
    canvas.resetTransform()
    canvas.scale(8, 8)
    canvas.centerOn(15, 15)
    process_events()
    scale = 1 / canvas.transform().m11()
    assert scale == pytest.approx(1 / 8)

    def pixel_point(x: float, y: float) -> QPoint:
        """The viewport point of a point of the pixmap in pixmap pixels (0 = left edge)."""
        return canvas.mapFromScene(pixmap.mapToScene(pixmap.offset() + QPointF(x, y)))

    centre = canvas.mapToScene(pixel_point(10.5, 20.5))
    assert (centre.x(), centre.y()) == pytest.approx((10, 20), abs=scale)
    press(panel, K.Key_K)
    a, b = pixel_point(10, 10), pixel_point(21, 21)  # the outer corners of pixels 10 to 20
    QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, M.NoModifier, a)
    QTest.mouseMove(canvas.viewport(), QPoint((a.x() + b.x()) // 2, (a.y() + b.y()) // 2))
    QTest.mouseMove(canvas.viewport(), b)
    QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, M.NoModifier, b)
    (club,) = current(record(session), type="club")
    edges = (club.box_x_min, club.box_y_min, club.box_x_max, club.box_y_max)
    assert edges == pytest.approx((9.5, 9.5, 20.5, 20.5), abs=scale)
    panel.close()
