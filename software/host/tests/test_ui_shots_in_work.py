"""The main window while a shot, or more than one, is in work (issue #576; design 10.1).

A shot can occur during a missed-shot transfer, and their lines come in any order
(docs/controller-link.md, section 7.6). The last record is always the record that the keys change
in the core (core/labelling.py): the highest number, from the moment when the record opens.
Offscreen Qt (ui_rig). The test with the real core: ``test_ui_end_to_end.py``."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtGui import QColor
from test_ui_shot_panel import (
    app_style,  # noqa: F401 (a fixture)
    numbers,
    shot,
    shot_record,
    start_live,
    value,
    written,
)
from ui_rig import UiRig, font_boxes, process_events

from flopshot.core import outputs as out
from flopshot.core.labelling import LabelBook
from flopshot.storage.model import Labels
from flopshot.ui import fake, style
from flopshot.ui.fit import ELLIPSIS
from flopshot.ui.hit_state import RESULT_S, SHOT_WAIT_S
from flopshot.ui.keys import Action

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

LINK = out.LinkStatus(1, True, True, "ready", {"fw": "0.13.0", "proto": 3})


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    """A session with the live analysis and one complete shot, record 1."""
    with UiRig(tmp_path) as r:
        start_live(r)
        r.emit(LINK)
        shot_record(r, 1)
        r.emit(written(1))
        yield r


def dump(number: int) -> out.DumpProgress:
    return out.DumpProgress(1, number, 500, 1067, 0, 12, "receiving data")


def missed(number: int) -> Any:
    return fake.completed(fake.make_missed_record(number))


def title(rig: UiRig) -> str:
    return rig.window.shot_header.title_label.text()


def keys_text(rig: UiRig) -> str:
    """The text about the record that the keys change, or ``""`` when it does not show."""
    label = rig.window.shot_header.older_label
    return label.text() if label.isVisible() else ""


def activity(rig: UiRig) -> str:
    label = rig.window.shot_header.activity_label
    return label.text() if label.isVisible() else ""


def word(rig: UiRig) -> str:
    return rig.window.top_bar.banner.state.word


def all_dim(rig: UiRig) -> set[bool]:
    w = rig.window
    parts = (w.shot_panel, w.capture_checks, w.image_pair, w.radar_plot, w.club_panel)
    return {p.dimmed for p in parts}


def table_numbers(rig: UiRig) -> list[str]:
    return [row[0] for row in rig.window.history.row_texts()]


def test_a_transfer_that_ends_before_the_newer_shot(rig: UiRig) -> None:
    """The missed shot 2 completes while shot 3 is in work: nothing hides shot 3."""
    rig.emit(dump(2), out.ShotStarted(1, 3, 1))
    assert title(rig) == "Previous shot #0001" and all_dim(rig) == {True}
    rig.emit(missed(2))
    assert title(rig) == "Previous missed shot #0002" and all_dim(rig) == {True}
    assert keys_text(rig) == "Shot #0003 comes: F, B, L and N change #0003."
    assert activity(rig) == "Shot #0003: receiving the data"
    assert word(rig) == "SHOT #0003"
    assert not rig.window.shot_header.dump_label.isVisible()
    shot_record(rig, 3)
    assert title(rig) == "Shot #0003" and all_dim(rig) == {False}
    assert (keys_text(rig), activity(rig), word(rig)) == ("", "", "SHOT #0003")
    rig.emit(written(3))
    assert word(rig) == "RESULT #0003"


def test_two_shots_close_together(rig: UiRig) -> None:
    """The result of shot 2 comes while shot 3 is in work: it shows as the previous shot."""
    rig.emit(out.ShotStarted(1, 2, 1), out.ShotStarted(2, 3, 2))
    shot_record(rig, 2)
    rig.emit(written(2, shot(ball_speed_mps=value(60.0))))
    assert title(rig) == "Previous shot #0002" and all_dim(rig) == {True}
    assert numbers(rig.window.shot_panel)["ball_speed_mps"] == "134.2"
    assert activity(rig) == "Shot #0003: receiving the data" and word(rig) == "SHOT #0003"
    shot_record(rig, 3)
    assert title(rig) == "Shot #0003" and all_dim(rig) == {False}


def test_a_transfer_that_ends_after_the_newer_shot(rig: UiRig) -> None:
    """The missed shot 2 completes after shot 3: it goes into the table only."""
    w = rig.window
    rig.emit(dump(2), out.ShotStarted(1, 3, 1), dump(2))
    assert word(rig) == "SHOT #0003"  # also after a new line of the transfer
    shot_record(rig, 3)
    rig.emit(written(3))
    assert title(rig) == "Shot #0003" and all_dim(rig) == {False} and keys_text(rig) == ""
    rig.emit(dump(2))  # the transfer does not hide the result of the newer shot
    assert word(rig) == "RESULT #0003" and w.shot_header.dump_label.isVisible()
    rig.emit(missed(2))
    assert title(rig) == "Shot #0003" and w.shown_number == 3 and keys_text(rig) == ""
    assert numbers(w.shot_panel)["ball_speed_mps"] == "125.3"
    assert word(rig) == "RESULT #0003" and not w.shot_header.dump_label.isVisible()
    # The table has the order of the numbers.
    assert table_numbers(rig) == ["#0003", "#0002", "#0001"]
    w.history.click(1)
    assert title(rig) == "Missed shot #0002"
    assert keys_text(rig) == "Not the last record. F, B, L, N change the last record #0003"


def test_a_transfer_shows_again_after_the_result_of_the_newer_shot(rig: UiRig) -> None:
    rig.emit(dump(2), out.ShotStarted(1, 3, 1))
    shot_record(rig, 3)
    rig.emit(written(3))
    rig.clock.advance(RESULT_S - 0.1)
    rig.emit(dump(2))
    assert word(rig) == "RESULT #0003"
    rig.clock.advance(0.2)
    rig.window.tick()
    assert word(rig) == "SHOT #0002"


def test_a_lost_shot_does_not_hide_the_next_one(rig: UiRig) -> None:
    """A shot without its record for a long time: the hit state goes to the shot that has events."""
    rig.emit(dump(2), out.ShotStarted(1, 3, 1))
    rig.clock.advance(SHOT_WAIT_S + 1)
    rig.emit(dump(2))
    assert word(rig) == "SHOT #0002"


@pytest.mark.parametrize(
    "sequence",
    [
        ("dump 2", "start 3", "missed 2", "shot 3"),
        ("dump 2", "start 3", "shot 3", "missed 2"),
        ("start 2", "start 3", "shot 2", "shot 3"),
        ("start 2", "dump 3", "missed 3", "shot 2"),
        ("dump 2", "missed 2", "start 3", "shot 3"),
    ],
)
def test_the_window_names_the_record_that_the_core_changes(
    rig: UiRig, sequence: tuple[str, ...]
) -> None:
    """After each event: the last record of the window is ``LabelBook.last`` of the core."""
    w = rig.window
    book = LabelBook()
    book.add(1, "shot", Labels())
    for step in sequence:
        kind, number = step.split()[0], int(step.split()[1])
        if kind in ("start", "dump"):  # the core opens the record, then it sends the event
            book.open(number, kind, Labels())
            rig.emit(out.ShotStarted(1, number, 1) if kind == "start" else dump(number))
        else:
            rig.emit(missed(number) if kind == "missed" else fake.completed(shot_of(number)))
        name = f"#{book.last:04d}"
        assert w.last_number == book.last, step
        assert w.labels_bar.apply_button.text() == f"L  Apply to {name}"
        assert w.labels_bar.note_edit.placeholderText() == f"N: note for {name}, then Enter"
        text = keys_text(rig)
        if w.shown_number == book.last:
            assert text == ""
        else:
            assert name in text and "change" in text, step
    assert w.shown_number == book.last == 3


def shot_of(number: int) -> Any:
    return fake.make_shot_record(number)


def test_the_header_tells_the_keys_of_the_shot_in_work(rig: UiRig) -> None:
    w = rig.window
    rig.emit(out.ShotStarted(1, 2, 1))
    assert title(rig) == "Previous shot #0001"
    assert keys_text(rig) == "Shot #0002 comes: F, B, L and N change #0002."
    # Key N opens the note of record 2, not the note of the record that shows.
    rig.emit(out.LabelsChanged(1, 1, Labels(note="old"), False, ""))
    w.on_button(Action.NOTE)
    assert w.labels_bar.note_edit.text() == ""
    # An older record that the user selected: the same text.
    shot_record(rig, 2)
    rig.emit(out.ShotStarted(1, 3, 1))
    w.history.click(1)
    assert title(rig) == "Shot #0001" and all_dim(rig) == {True}
    assert keys_text(rig) == "Shot #0003 comes: F, B, L and N change #0003."
    rig.emit(dump(4))
    assert keys_text(rig) == "Missed shot #0004 comes: F, B, L and N change #0004."


def test_the_first_shot_of_a_session(tmp_path: Path) -> None:
    with UiRig(tmp_path) as rig:
        start_live(rig)
        assert rig.window.labels_bar.apply_button.text() == "L  Apply to the last record"
        rig.emit(out.ShotStarted(1, 1, 1))
        assert title(rig) == "No record yet" and all_dim(rig) == {False}
        assert keys_text(rig) == "Shot #0001 comes: F, B, L and N change #0001."


def test_the_session_ends_while_a_shot_is_in_work(rig: UiRig) -> None:
    rig.emit(out.ShotStarted(1, 2, 1))
    rig.proxy.end_session()
    rig.proxy.wait_worker(5)
    rig.drain()
    assert title(rig) == "Shot #0001" and all_dim(rig) == {False}
    assert keys_text(rig) == "" and activity(rig) == ""


def test_the_texts_about_the_keys_are_complete_at_1366_px(
    app_style: None,  # noqa: F811
    tmp_path: Path,
) -> None:
    if font_boxes()[0]:
        pytest.skip("this platform has no fonts: each character is 1 em wide")
    with UiRig(tmp_path) as rig:
        start_live(rig)
        shot_record(rig, 1)
        rig.emit(written(1))
        rig.window.resize(1366, 768)
        header = rig.window.shot_header
        rig.emit(out.ShotStarted(1, 2, 1))
        process_events()
        assert not header.older_label.is_elided() and not header.activity_label.is_elided()
        rig.emit(dump(3))
        process_events()
        assert not header.older_label.is_elided()


# ---------------------------------------------------------------- the right column


def brightness(widget: Any) -> int:
    """The largest brightness of a point of the widget."""
    image = widget.grab().toImage()
    return max(
        image.pixelColor(x, y).lightness()
        for x in range(0, image.width(), 2)
        for y in range(0, image.height(), 2)
    )


def test_the_right_column_tells_its_record(rig: UiRig) -> None:
    w = rig.window
    assert w.capture_checks.title_text == "CAPTURE CHECKS #0001"
    captions = [c.text() for c in w.image_pair.captions.values()]
    assert [c[:15] for c in captions] == ["#0001  Camera A", "#0001  Camera B"]
    assert w.radar_plot.title.text.startswith("#0001")
    rig.emit(missed(2))
    assert w.capture_checks.title_text == "CAPTURE CHECKS #0002"
    assert [c.text() for c in w.image_pair.captions.values()] == ["#0002", "#0002"]
    assert w.radar_plot.title.text.startswith("#0002")


def test_the_right_column_shows_that_it_is_for_the_previous_shot(rig: UiRig) -> None:
    """A green PASS must not be the verdict of the shot in work."""
    w = rig.window
    box = w.capture_checks
    assert style.PASS in box.verdict_label.styleSheet() and box.previous_label.text() == ""

    def status_colour() -> QColor:
        return w.checks_list.topLevelItem(0).foreground(0).color()

    views = (w.image_pair.views["a"].viewport(), w.radar_plot.viewport())
    process_events()
    before, bright = status_colour(), [brightness(view) for view in views]
    rig.emit(out.ShotStarted(1, 2, 1))
    process_events()
    assert box.verdict_text == "PASS" and style.PASS not in box.verdict_label.styleSheet()
    assert box.title_text == "CAPTURE CHECKS #0001" and box.previous_label.text() == "previous shot"
    assert status_colour().alphaF() < before.alphaF() == 1.0
    assert all("#0001 (previous shot)" in c.text() for c in w.image_pair.captions.values())
    assert "#0001 (previous shot)" in w.radar_plot.title.text
    assert brightness(views[0]) < 0.7 * bright[0]
    assert w.radar_plot.signal_plot.opacity() < 0.7
    shot_record(rig, 2)
    process_events()
    assert style.PASS in box.verdict_label.styleSheet() and box.previous_label.text() == ""
    assert box.title_text == "CAPTURE CHECKS #0002" and status_colour() == before
    assert [brightness(view) for view in views] == bright
    assert not any("previous" in c.text() for c in w.image_pair.captions.values())


def test_the_number_of_the_checks_is_never_cut(rig: UiRig) -> None:
    w, box = rig.window, rig.window.capture_checks
    rig.emit(out.ShotStarted(1, 2, 1))
    for width in (w.minimumSizeHint().width(), 1366):
        w.resize(width, 768)
        process_events()
        label = box.number_label
        assert label.width() >= label.sizeHint().width() and label.text() == "#0001"
        assert not box.verdict_label.text().endswith(ELLIPSIS)
        corner = label.mapTo(box, QPoint(label.width(), 0))
        assert corner.x() <= box.width()


def test_the_title_of_the_radar_plot_does_not_make_the_plots_wider(
    app_style: None,  # noqa: F811
    tmp_path: Path,
) -> None:
    with UiRig(tmp_path) as rig:
        start_live(rig)
        shot_record(rig, 1)
        rig.emit(out.ShotStarted(1, 2, 1))
        w, plot = rig.window, rig.window.radar_plot
        for width in (w.minimumSizeHint().width(), 1366):
            w.resize(width, 768)
            process_events()
            right = plot.viewport().width()
            assert plot.title.itemRect().width() > 0.9 * right  # the title is long
            for item in (plot.signal_plot, plot.det_plot):
                assert item.sceneBoundingRect().right() <= right
            assert plot.title.mapRectToScene(plot.title.itemRect()).left() >= 0  # with its number
