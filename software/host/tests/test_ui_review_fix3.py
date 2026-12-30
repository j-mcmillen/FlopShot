"""UI: regression tests of the third app review (final check finding F3): the free disk space
is a badge in the status row, and the session row gives its width to the counts first."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QSize
from PySide6.QtWidgets import QLabel, QWidget
from test_ui_main_window import arm, assert_fits_the_screen, fill_with_long_texts
from ui_rig import UiRig, font_boxes, process_events

from flopshot.core import outputs as out
from flopshot.ui import fake, status, style
from flopshot.ui.fit import ELLIPSIS, ElidedLabel, PriorityRow
from flopshot.ui.main_window import MainWindow
from flopshot.ui.page_frame import Page

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

S = 1_000_000_000
#: "Complete at 1366 px" is a property of real fonts. The offscreen platform of the Windows
#: runner of CI has no fonts (each character is a box of 1 em): there the texts elide more,
#: and only the minimum width and the whole numbers of the disk badge are checked (in this
#: process and in the child process of tests/fit_without_fonts.py, also on Linux).
NO_FONTS = "no fonts (each character is a 1 em box): complete texts at 1366 px need real fonts"


def real_fonts() -> bool:
    return not font_boxes()[0]


SHORT_NAME = "garage-2026-12-08"
LONG_NAME = "driver-tests-of-the-twentieth-of-december-with-the-new-mat-and-the-long-name"


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path / "ui") as r:
        yield r


def _inside(window: MainWindow, widget: QWidget) -> bool:
    corner = widget.mapTo(window, QPoint(widget.width(), widget.height()))
    return widget.isVisible() and window.rect().contains(corner - QPoint(1, 1))


def _counts_labels(window: MainWindow) -> list[ElidedLabel]:
    row = window.session_box
    return [
        row.row_label,
        row.first_trigger_label,
        row.false_label,
        row.attempts_label,
    ]


def _reviewer_scene(rig: UiRig, name: str, armed: bool) -> None:
    """The scene of the reviewer (review-tw/final exp/ui_fit2.py)."""
    rig.start(name)
    now = rig.clock.value
    if armed:
        state = arm(now, "armed", arm_end_ns=now + 299 * S, auto_end_ns=now + 3600 * S)
    else:
        reason = "The free disk space is less than 2 GB."
        state = arm(now, "idle", can_arm=False, reason=reason)
    rig.emit(
        state,
        out.DiskStatusEvent(1, 1.4, "critical", True, "1 GB free"),
        fake.SessionCountsEvent(1, 12, 10, 2, 40, 30, 5),
    )
    rig.window.resize(1366, 768)
    process_events()


@pytest.mark.parametrize("armed", [True, False], ids=["armed", "cannot arm"])
@pytest.mark.parametrize("name", [SHORT_NAME, LONG_NAME], ids=["short name", "long name"])
def test_the_counts_are_complete_at_1366_px(rig: UiRig, name: str, armed: bool) -> None:
    """F3: with the disk badge in the session row, the session name and the four counts
    were cut at 1366 px. The counts and the time for automatic extensions now get the width
    first; the session name next; the reason why the app cannot arm last. (Real fonts only:
    without fonts, ``assert_disk_badge_shows_whole_numbers`` and the fit tests check.)"""
    if not real_fonts():
        pytest.skip(NO_FONTS)
    _reviewer_scene(rig, name, armed)
    window = rig.window
    window.show_page(Page.SETUP)  # the counts are in the box "Session" (owner decision D4)
    process_events()
    for label in _counts_labels(window):
        assert not label.is_elided(), label.text()
        assert _inside(window, label), label.text()
    row = window.session_box
    if armed and name == SHORT_NAME:
        assert row.name_label.shown_text() == f"Session: {SHORT_NAME}"
    else:
        assert row.name_label.shown_text().startswith("Session: ")
    if not armed:
        assert row.reason_label.shown_text().startswith("Cannot arm")
        assert _inside(window, row.reason_label)
    disk = window.top_bar.disk_label
    assert disk.shown_text() == "1 GB free" and _inside(window, disk)
    assert style.FAIL in disk.styleSheet()


@pytest.mark.parametrize("name", [SHORT_NAME, LONG_NAME])
@pytest.mark.parametrize("size", [(1366, 768), (1366, 698)])
@pytest.mark.parametrize("armed", [True, False])
def test_the_count_of_the_reference_data_is_complete_at_1366_px(
    rig: UiRig, name: str, size: tuple[int, int], armed: bool
) -> None:
    """Also with fonts that are 1 em wide."""
    _reviewer_scene(rig, name, armed)
    window = rig.window
    window.show_page(Page.SETUP)
    window.resize(*size)
    rig.emit(out.ModeChanged(1, "capture"), out.ReferenceCount(1, 112, 141))
    process_events()
    label = window.session_box.reference_label
    assert label.shown_text() == "reference 112 of 141" and _inside(window, label)


DISK_CASES = [
    (1863.4, "1.8 TB free", "1.8"),
    (12000.0, "11.7 TB free", "11.7"),
    (999.0, "999 GB free", "999"),
    (102297.0, "99.9 TB free", "99.9"),
    (150000.0, "146 TB free", "146"),
]


def assert_disk_badge_shows_whole_numbers(rig: UiRig) -> QSize:
    """For each value of ``DISK_CASES`` (after ``fill_with_long_texts``): the window fits the
    screen, and at its minimum width and at 1366 px the disk badge shows its full text or its
    number (never a part of it) and the ellipsis, inside the window; the tooltip gives the
    full text. Valid with and without fonts (tests/fit_without_fonts.py calls it too).
    Returns the largest minimum size of the window."""
    window = rig.window
    disk = window.top_bar.disk_label
    largest = QSize(0, 0)
    for free_gb, text, number in DISK_CASES:
        rig.emit(out.DiskStatusEvent(2, free_gb, "ok", True, f"{text} (core)"))
        hint = assert_fits_the_screen(window)
        largest = largest.expandedTo(hint)
        assert disk.text() == text and disk.min_text == number and len(number) <= 4
        for width in (hint.width(), 1366):
            window.resize(width, max(hint.height(), 768))
            process_events()
            shown = disk.shown_text()
            whole = shown == text or (shown.startswith(number) and shown.endswith(ELLIPSIS))
            assert whole, (free_gb, width, shown)
            assert _inside(window, disk), (free_gb, width)
            assert disk.tooltip_text().startswith(text)
    return largest


@pytest.mark.parametrize(("free_gb", "text", "number"), DISK_CASES)
def test_the_disk_badge_elides_to_its_number(
    rig: UiRig, free_gb: float, text: str, number: str
) -> None:
    """The disk badge is in the free column of the status row. At the minimum width of the
    window it shows the number of GB or TB (never a part of it) and the ellipsis; the tooltip
    gives the full text. Above 999 GB it shows TB with one decimal: the number has at most
    four characters (the no-font runner: tests/fit_without_fonts.py)."""
    fill_with_long_texts(rig)
    rig.emit(out.DiskStatusEvent(2, free_gb, "ok", True, f"{text} (core)"))
    window = rig.window
    hint = assert_fits_the_screen(window)
    disk = window.top_bar.disk_label
    assert disk.text() == text and disk.min_text == number and len(number) <= 4
    for width in (hint.width(), 1366):
        # The connections are cut too: this scene has the widest texts of each badge.
        window.resize(width, max(hint.height(), 768))
        process_events()
        shown = disk.shown_text()
        assert shown == text or (shown.startswith(number) and shown.endswith(ELLIPSIS))
        assert _inside(window, disk)
        assert disk.tooltip_text().startswith(text)
        if width == 1366 and real_fonts():
            # The session row counts are complete at 1366 px, also with the long texts.
            assert not any(label.is_elided() for label in _counts_labels(window))
    if real_fonts():
        window.resize(1700, 768)
        process_events()
        assert disk.shown_text() == text


def test_the_disk_badge_shows_whole_numbers_for_all_values(rig: UiRig) -> None:
    fill_with_long_texts(rig)
    assert_disk_badge_shows_whole_numbers(rig)


def test_disk_amounts() -> None:
    assert [status.disk_amount(gb) for gb in (0.4, 12.0, 999.4, 999.5, 1024.0, 12000.0)] == [
        "0 GB",
        "12 GB",
        "999 GB",
        "1.0 TB",
        "1.0 TB",
        "11.7 TB",
    ]
    assert status.disk_amount(102_400.0) == "100 TB"


def test_no_session_clears_the_disk_badge(rig: UiRig) -> None:
    rig.start()
    rig.emit(out.DiskStatusEvent(1, 412.0, "ok", False, "412 GB free"))
    disk = rig.window.top_bar.disk_label
    assert disk.text() == "412 GB free" and style.OK in disk.styleSheet()
    rig.window.top_bar.clear()
    assert disk.text() == "Disk -" and disk.min_text == "Disk"


def test_a_priority_row_elides_the_last_priority_first(rig: UiRig) -> None:
    """``PriorityRow``: the minimum width first, then each priority up to its size hint, then
    the stretch. (A ``QHBoxLayout`` takes an equal part from each text.)"""
    row = QWidget()
    layout = PriorityRow(row)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(4)
    first = ElidedLabel("the first text of the row")
    second = ElidedLabel("the second text of the row")
    last = ElidedLabel("the last text, which elides first", min_text="the")
    layout.add(second, priority=1)
    layout.add(first, priority=0)
    layout.add(last, priority=2, stretch=1)
    hidden = QLabel("hidden")
    layout.add(hidden)
    hidden.hide()
    row.show()
    full = layout.sizeHint().width()
    assert full == sum(w.sizeHint().width() for w in (first, second, last)) + 2 * 4
    assert (
        layout.minimumSize().width()
        == sum(w.minimumSizeHint().width() for w in (first, second, last)) + 2 * 4
    )
    row.resize(full - 30, 20)
    process_events()
    assert not first.is_elided() and not second.is_elided() and last.is_elided()
    assert last.shown_text().startswith("the") and last.width() < last.sizeHint().width()
    short = full - (last.sizeHint().width() - last.minimumSizeHint().width()) - 30
    row.resize(short, 20)
    process_events()
    assert not first.is_elided() and second.is_elided()
    assert last.width() == last.minimumSizeHint().width()
    row.resize(full + 100, 20)
    process_events()
    assert last.width() == last.sizeHint().width() + 100  # the stretch takes the rest
    assert second.x() == 0 and first.x() == second.width() + 4  # the order of the row
    row.deleteLater()
