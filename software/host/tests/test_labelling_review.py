"""The review queue (flopshot/labelling/review.py and ui/review_panel.py, V9-T4, issue #109)
with the real image label store on copies of the example record."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from browser_fake import FakeData
from browser_rig import BrowserRig
from label_rig import BALLS, StoreEditor, copy_session, make_panel, seed_finder, seed_vlm, summary
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from ui_rig import qapp

from flopshot.labelling import review
from flopshot.labelling.review import Reason
from flopshot.storage import annotations as store
from flopshot.storage.annotations import NewBall
from flopshot.ui import label_panel
from flopshot.ui.review_panel import ReviewPanel

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

K = Qt.Key
LATER = "2030-01-01T00:00:00.000000Z"  # after each completion of a person in the tests


@pytest.fixture
def session(tmp_path: Path) -> Path:
    qapp()
    return copy_session(tmp_path, numbers=(1, 2))


def record(session: Path, number: int = 1) -> Path:
    return session / "records" / f"{number:04d}_shot"


def reasons(session: Path, camera: str = "a", number: int = 1) -> list[Reason]:
    annotations = store.read_annotations(record(session, number)).annotations
    return review.frame_reasons(annotations, camera, 0)[0]


def complete(session: Path, number: int = 1) -> None:
    """A person completes camera A of the record (Enter in the labelling view)."""
    panel = make_panel(session, number)
    QTest.keyClick(panel.canvas, K.Key_Return)


def test_the_limits_are_the_first_values_of_the_format() -> None:
    assert (review.BALL_CENTRE_AGREE_PX, review.BALL_RADIUS_AGREE_PX) == (3.0, 2.0)
    from flopshot.ui import label_model

    assert label_model.BALL_CENTRE_AGREE_PX is review.BALL_CENTRE_AGREE_PX


def test_a_frame_without_a_label_and_a_frame_not_checked(session: Path) -> None:
    assert reasons(session) == [Reason.NO_LABEL]
    seed_finder(record(session), items=BALLS[:2])
    assert reasons(session) == [Reason.NOT_CHECKED]
    assert reasons(session, "b") == [Reason.NO_LABEL]


def test_an_item_with_a_low_confidence(session: Path) -> None:
    seed_finder(record(session), items=BALLS)  # the third has 0.41
    found, detail = review.frame_reasons(
        store.read_annotations(record(session)).annotations, "a", 0
    )
    assert found == [Reason.LOW_CONFIDENCE, Reason.NOT_CHECKED]
    assert "0.41" in detail


@pytest.mark.parametrize(
    ("dx", "dr", "disagree"),
    [(2.9, 0.0, False), (0.0, 1.9, False), (3.1, 0.0, True), (0.0, 2.1, True)],
)
def test_two_sources_agree_within_three_pixels_and_two_of_radius(
    session: Path, dx: float, dr: float, disagree: bool
) -> None:
    seed_finder(record(session), items=BALLS[:2])
    moved = NewBall(BALLS[0].x + dx, BALLS[0].y, BALLS[0].r + dr, confidence=0.9)
    seed_vlm(record(session), (moved, BALLS[1]))
    assert (Reason.SOURCES_DISAGREE in reasons(session)) is disagree


def test_a_source_with_a_missing_ball_does_not_agree(session: Path) -> None:
    seed_finder(record(session), items=BALLS[:2])
    seed_vlm(record(session), BALLS[:1])
    assert Reason.SOURCES_DISAGREE in reasons(session)


def test_only_the_newest_version_of_a_source_is_compared(session: Path) -> None:
    seed_finder(record(session), items=BALLS[:1], version="classic 1.0.0")
    seed_finder(record(session), items=BALLS[:2], version="classic 2.0.0", utc=LATER)
    seed_vlm(record(session), BALLS[:2], utc=LATER)
    assert reasons(session) == [Reason.NOT_CHECKED]


def test_a_completed_frame_is_not_in_the_queue(session: Path) -> None:
    seed_finder(record(session), items=BALLS)
    complete(session)
    assert reasons(session) == []


def test_a_newer_source_that_does_not_agree_with_the_person(session: Path) -> None:
    seed_finder(record(session), items=BALLS[:2])
    complete(session)
    seed_finder(record(session), items=BALLS[:1], version="trained 0.1", utc=LATER)
    assert reasons(session) == [Reason.NEWER_SOURCE_DISAGREES]


def test_a_newer_source_that_agrees_with_the_person(session: Path) -> None:
    seed_finder(record(session), items=BALLS[:2])
    complete(session)
    near = tuple(NewBall(b.x + 1, b.y - 1, b.r + 0.5, confidence=0.9) for b in BALLS[:2])
    seed_finder(record(session), items=near, version="trained 0.1", utc=LATER)
    assert reasons(session) == []


def test_build_queue_orders_by_reason_and_filters(session: Path) -> None:
    seed_finder(record(session, 1), items=BALLS[:2])
    seed_vlm(record(session, 1), BALLS[:1])
    records = [summary(session, 1), summary(session, 2)]
    missed = SimpleNamespace(
        folder=session / "records" / "0003_missed", session_folder=session, number=3, kind="missed"
    )
    queue = review.build_queue([*records, missed])
    assert queue.records == 2
    assert [(e.number, e.camera, e.reason) for e in queue.entries] == [
        (1, "a", Reason.SOURCES_DISAGREE),
        (1, "b", Reason.NO_LABEL),
        (2, "a", Reason.NO_LABEL),
        (2, "b", Reason.NO_LABEL),
    ]
    assert "4 frames to look at in 2 records" in queue.text
    only = review.build_queue(records, reasons=[Reason.SOURCES_DISAGREE])
    assert len(only.entries) == 1


def test_the_panel_lists_the_queue_and_opens_an_entry(session: Path) -> None:
    seed_finder(record(session, 2), items=BALLS)
    panel = ReviewPanel()
    panel.records = lambda: [summary(session, 1), summary(session, 2)]
    opened: list[review.Entry] = []
    panel.open_entry = opened.append
    panel.build()
    assert panel.table.rowCount() == 4
    assert panel.table.item(0, 3).text() == "low confidence; not checked by a person"
    panel.reason_boxes[Reason.NO_LABEL].setChecked(False)
    assert panel.table.rowCount() == 1
    panel.open_row(0)
    assert (opened[0].number, opened[0].camera) == (2, "a")
    assert panel.next_after(opened[0].folder, ("a", 0)) is False


# ---------------------------------------------------------------- in the browser


@pytest.fixture
def rig(session: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[BrowserRig]:
    editor = StoreEditor()
    monkeypatch.setattr(label_panel, "default_editor", lambda _running: editor)
    data = FakeData()
    data.add_session(session, "example", "2026-12-20T14:30:05.000000Z")
    data.add_record(session, 1)
    data.add_record(session, 2)
    browser = BrowserRig(session.parent, data)
    yield browser
    browser.close()


def settle(browser: BrowserRig) -> None:
    for _ in range(3):
        browser.wait()


def test_the_queue_shows_its_frames_in_the_labelling_view_and_n_goes_on(
    rig: BrowserRig, session: Path
) -> None:
    seed_finder(record(session, 1), camera="b", items=BALLS[:2])
    seed_vlm(record(session, 1), BALLS[:1], camera="b")
    seed_finder(record(session, 2), items=BALLS)
    window = rig.window
    window.tabs.setCurrentWidget(window.review_panel)
    window.review_panel.build_button.click()
    settle(rig)
    entries = [(e.number, e.camera) for e in window.review_panel.entries]
    assert entries[:2] == [(1, "b"), (2, "a")]
    window.review_panel.open_row(0)
    settle(rig)
    panel = window.label_panel
    assert window.tabs.currentWidget() is panel
    assert (panel.summary.number, panel.frame().key) == (1, ("b", 0))
    QTest.keyClick(panel.canvas, K.Key_N)
    settle(rig)
    assert (panel.summary.number, panel.frame().key) == (2, ("a", 0))
    QTest.keyClick(panel.canvas, K.Key_N)
    settle(rig)
    assert (panel.summary.number, panel.frame().key) == (1, ("a", 0))


def test_sets_agree_finds_the_one_to_one_matching_that_a_greedy_matching_misses() -> None:
    """Fix of finding 4: A1-B1 is the nearest pair, but then A2 has no partner. The exact
    matching takes A1-B2 and A2-B1."""
    from flopshot.storage.annotations import Item

    def ball(item_id: int, x: float) -> Item:
        return Item(item_id, "ball", "a", 0, "finder", "v", "t", "active", x=x, y=100.0, r=40.0)

    first = [ball(1, 100), ball(2, 102)]
    second = [ball(3, 100.5), ball(4, 98.6)]
    assert review.sets_agree(first, second)
    assert review.sets_agree(second, first)
    assert not review.sets_agree(first, [ball(3, 100.5), ball(4, 110)])
    assert not review.sets_agree(first, second[:1])
