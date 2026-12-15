"""The keys and the geometry of the labelling view (ui/keys.py, ui/label_model.py, V9-T2)."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt

from flopshot.storage.annotations import KEEP, Annotations, Item, NewBall, NewClub
from flopshot.ui import label_model as lm
from flopshot.ui.keys import (
    TAG_KEYS,
    LabelAction,
    action_for_key,
    label_action_for_key,
)

K = Qt.Key
M = Qt.KeyboardModifier
FRAME = lm.FrameRef("a", 0, 1280, 800, 4)


def ball(item_id: int, x: float, y: float, r: float, source: str = "finder", **kw: object) -> Item:
    version = None if source == "human" else kw.pop("version", "classic 0.1.0")
    return Item(
        id=item_id,
        type="ball",
        camera="a",
        frame=0,
        source=source,
        source_version=version,  # type: ignore[arg-type]
        created_utc="2026-12-21T09:00:00.000000Z",
        state="active",
        x=x,
        y=y,
        r=r,
        **kw,  # type: ignore[arg-type]
    )


def club(item_id: int, box: tuple[float, float, float, float], source: str = "finder") -> Item:
    return Item(
        id=item_id,
        type="club",
        camera="a",
        frame=0,
        source=source,
        source_version=None if source == "human" else "classic 0.1.0",
        created_utc="2026-12-21T09:00:00.000000Z",
        state="active",
        box_x_min=box[0],
        box_y_min=box[1],
        box_x_max=box[2],
        box_y_max=box[3],
        x=(box[0] + box[2]) / 2,
        y=(box[1] + box[3]) / 2,
    )


# ---------------------------------------------------------------- keys


@pytest.mark.parametrize(
    ("key", "modifiers", "action"),
    [
        (K.Key_Return, M.NoModifier, LabelAction.COMPLETE),
        (K.Key_Enter, M.NoModifier, LabelAction.COMPLETE),
        (K.Key_Return, M.ShiftModifier, LabelAction.COMPLETE_BALL),
        (K.Key_PageDown, M.NoModifier, LabelAction.NEXT_FRAME),
        (K.Key_Period, M.NoModifier, LabelAction.NEXT_FRAME),
        (K.Key_PageUp, M.NoModifier, LabelAction.PREVIOUS_FRAME),
        (K.Key_Tab, M.NoModifier, LabelAction.NEXT_ITEM),
        (K.Key_Backtab, M.ShiftModifier, LabelAction.PREVIOUS_ITEM),
        (K.Key_Space, M.NoModifier, LabelAction.CONFIRM),
        (K.Key_Delete, M.NoModifier, LabelAction.REMOVE),
        (K.Key_X, M.NoModifier, LabelAction.REMOVE),
        (K.Key_Z, M.ControlModifier, LabelAction.UNDO),
        (K.Key_B, M.NoModifier, LabelAction.ADD_BALL),
        (K.Key_K, M.NoModifier, LabelAction.ADD_CLUB),
        (K.Key_A, M.NoModifier, LabelAction.AT_REST),
        (K.Key_P, M.NoModifier, LabelAction.PARTIAL),
        (K.Key_F, M.NoModifier, LabelAction.FIT),
    ],
)
def test_each_label_key_gives_its_action(key: K, modifiers: M, action: LabelAction) -> None:
    result = label_action_for_key(key, modifiers)
    assert result is not None and result.action is action


def test_esc_is_not_a_label_key_and_stays_stop() -> None:
    assert label_action_for_key(K.Key_Escape) is None
    stop = action_for_key(K.Key_Escape)
    assert stop is not None and stop.action.name == "STOP"


def test_arrows_move_by_one_pixel_and_by_ten_with_shift() -> None:
    small = label_action_for_key(K.Key_Left)
    large = label_action_for_key(K.Key_Down, M.ShiftModifier)
    point = label_action_for_key(K.Key_Up, M.ControlModifier)
    assert small is not None and (small.action, small.dx, small.dy) == (LabelAction.MOVE, -1, 0)
    assert large is not None and (large.dx, large.dy) == (0, 10)
    assert point is not None and point.action is LabelAction.MOVE_POINT


def test_digits_give_the_flash_and_the_back_quote_gives_not_known() -> None:
    three = label_action_for_key(K.Key_3)
    unknown = label_action_for_key(K.Key_QuoteLeft)
    assert three is not None and (three.action, three.value) == (LabelAction.FLASH, 3)
    assert unknown is not None and (unknown.action, unknown.value) == (LabelAction.FLASH, None)


def test_each_standard_tag_has_one_key() -> None:
    from flopshot.storage.annotations import STANDARD_TAGS

    assert sorted(TAG_KEYS.values()) == sorted(STANDARD_TAGS)
    tag = label_action_for_key(K.Key_G)
    assert tag is not None and (tag.action, tag.tag) == (LabelAction.TAG, "glare")


def test_size_keys_change_by_half_a_pixel_and_by_five_with_shift() -> None:
    up = label_action_for_key(K.Key_BracketRight)
    down = label_action_for_key(K.Key_Minus)
    big = label_action_for_key(K.Key_BraceLeft, M.ShiftModifier)
    assert up is not None and up.step == 0.5
    assert down is not None and down.step == -0.5
    assert big is not None and big.step == -5.0


def test_alt_and_unknown_keys_give_nothing() -> None:
    assert label_action_for_key(K.Key_G, M.AltModifier) is None
    assert label_action_for_key(K.Key_Q) is None
    assert label_action_for_key(K.Key_S, M.ControlModifier) is None


# ---------------------------------------------------------------- geometry


def test_a_club_box_from_two_corners_has_its_point_at_the_centre_and_stays_in_the_frame() -> None:
    box = lm.club_box(100, 60, -20, 10, FRAME)
    assert (box.box_x_min, box.box_y_min, box.box_x_max, box.box_y_max) == (-0.5, 10, 100, 60)
    assert (box.x, box.y) == (49.75, 35)


def test_a_move_of_a_club_box_stays_in_the_frame_and_moves_the_point() -> None:
    start = NewClub(1200, 700, 1270, 790, 1230, 750)
    moved = lm.move(start, 50, 50, FRAME)
    assert isinstance(moved, NewClub)
    assert moved.box_x_max == pytest.approx(1279.5) and moved.box_y_max == pytest.approx(799.5)
    assert (moved.x - start.x, moved.y - start.y) == pytest.approx((9.5, 9.5))


def test_the_club_point_stays_in_its_box() -> None:
    start = NewClub(10, 10, 50, 40, 30, 25)
    moved = lm.move_point(start, 100, -100)
    assert isinstance(moved, NewClub) and (moved.x, moved.y) == (50, 10)


def test_resize_keeps_a_minimum_radius_and_box() -> None:
    assert lm.resize(NewBall(10, 10, 3), -5).r == lm.MIN_RADIUS  # type: ignore[union-attr]
    small = lm.resize(NewClub(10, 10, 14, 14, 12, 12), -10, FRAME)
    assert isinstance(small, NewClub)
    assert small.box_x_max - small.box_x_min == pytest.approx(lm.MIN_BOX_SIDE)


def test_with_attributes_keeps_what_is_not_given() -> None:
    start = NewBall(1, 2, 3, flash=1, at_rest=None, partial=True)
    changed = lm.with_attributes(start, flash=None)
    assert changed == NewBall(1, 2, 3, flash=None, at_rest=None, partial=True)
    assert lm.with_attributes(NewClub(0, 0, 4, 4, 2, 2), at_rest=True) == NewClub(0, 0, 4, 4, 2, 2)


# ---------------------------------------------------------------- objects of two sources


def test_two_circles_agree_within_three_pixels_of_centre_and_two_of_radius() -> None:
    a = ball(1, 100, 100, 40)
    assert lm.agree(a, ball(2, 102.9, 100, 41.9, source="vlm"))
    assert not lm.agree(a, ball(3, 103.1, 100, 40, source="vlm"))
    assert not lm.agree(a, ball(4, 100, 100, 42.1, source="vlm"))
    assert not lm.agree(a, club(5, (60, 60, 140, 140)))


def test_an_object_takes_the_nearest_agreeing_item_of_each_other_source() -> None:
    finder = ball(1, 100, 100, 40)
    vlm_far = ball(2, 102, 100, 40, source="vlm", version="m")
    vlm_near = ball(3, 100.5, 100, 40, source="vlm", version="m")
    other_version = ball(4, 100, 100, 40, version="classic 0.2.0")
    same_source = ball(5, 100, 101, 40)
    group = lm.object_of(finder, [finder, vlm_far, vlm_near, other_version, same_source])
    assert [i.id for i in group] == [1, 3, 4]


def test_objects_put_each_item_in_one_object_and_start_with_the_human_items() -> None:
    items = [
        ball(1, 100, 100, 40),
        ball(2, 300, 100, 40),
        ball(3, 101, 100, 40, source="vlm", version="m"),
        ball(4, 100, 100.5, 40, source="human"),
    ]
    groups = [[i.id for i in g] for g in lm.objects(items)]
    assert groups == [[4, 1, 3], [2]]


def test_a_draft_tells_if_the_shape_changed() -> None:
    item = ball(1, 100, 100, 40)
    flash_only = lm.Draft(1, NewBall(100, 100, 40, flash=2))
    moved = lm.Draft(1, NewBall(101, 100, 40))
    assert flash_only.changes_anything(item) and not flash_only.changes_shape(item)
    assert moved.changes_shape(item)


def test_item_text_gives_the_values_the_source_and_the_confidence() -> None:
    text = lm.item_text(ball(7, 300.2, 560.4, 48.1, confidence=0.98, flash=2))
    assert text == "#7 ball (300.2, 560.4) r 48.1, flash 2  [finder classic 0.1.0 0.98]"


def test_a_confirmation_keeps_the_old_values_or_uses_the_values_of_the_draft() -> None:
    """Fix B-2: without a draft the store copies the values (KEEP); a draft can set flash and
    at_rest to "not known" and partial to False."""
    from dataclasses import replace

    finder = ball(1, 100, 100, 40, partial=True)
    vlm = ball(2, 100.5, 100, 40, source="vlm", version="m", flash=2, at_rest=True)
    a = Annotations(items=(finder, vlm))
    command = lm.item_command(a, finder, None, "2026-12-21T10:00:00.000000Z")
    assert command is not None
    (item,) = command.new_items
    assert (item["flash"], item["at_rest"], item["partial"]) == (2, True, True)
    cleared = replace(lm.geometry_of(finder), flash=None, at_rest=None, partial=False)
    command = lm.item_command(a, finder, lm.Draft(1, cleared), "2026-12-21T10:00:00.000000Z")
    assert command is not None
    (item,) = command.new_items
    assert (item["flash"], item["at_rest"], item["partial"]) == (None, None, False)
    moved = replace(cleared, x=110.0)
    command = lm.item_command(a, finder, lm.Draft(1, moved), "2026-12-21T10:00:00.000000Z")
    assert command is not None
    (item,) = command.new_items
    assert (item["x"], item["flash"], item["at_rest"], item["partial"]) == (
        110.0,
        None,
        None,
        False,
    )
    (res,) = lm.complete_resolutions(a, "a", 0, ["ball"], {})
    assert (res.flash, res.at_rest, res.partial) == (KEEP,) * 3
    (res,) = lm.complete_resolutions(a, "a", 0, ["ball"], {1: lm.Draft(1, moved)})
    assert (res.action, res.flash, res.partial) == ("correct", None, False)
