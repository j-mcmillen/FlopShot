"""The tab "Labels" of the shot browser (V9-T2): the labelling view gets the record of the
record tab, the writes run in the worker lane, and the view goes from record to record."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from collections.abc import Iterator
from pathlib import Path

import pytest
from browser_fake import FakeData
from browser_rig import BrowserRig
from label_rig import BALLS, StoreEditor, copy_session, current, seed_finder
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from ui_rig import qapp

from flopshot.ui import browser_window, label_panel

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

K = Qt.Key


@pytest.fixture
def rig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[BrowserRig, Path]]:
    qapp()
    root = tmp_path / "data"
    root.mkdir()
    session = copy_session(root, numbers=(1, 2))
    editor = StoreEditor()
    monkeypatch.setattr(label_panel, "default_editor", lambda _running: editor)
    data = FakeData()
    data.add_session(session, "example", "2026-12-20T14:30:05.000000Z")
    data.add_record(session, 1)
    data.add_record(session, 2)
    rig = BrowserRig(root, data)
    yield rig, session
    rig.close()


def settle(rig: BrowserRig) -> None:
    for _ in range(3):
        rig.wait()


def test_the_labels_tab_reads_the_file_only_when_it_is_shown(
    rig: tuple[BrowserRig, Path],
) -> None:
    browser, _session = rig
    window = browser.window
    browser.select(1)
    settle(browser)
    assert window.label_panel.summary is None  # tab not shown: nothing read
    window.tabs.setCurrentWidget(window.label_panel)
    settle(browser)
    assert window.label_panel.loaded and window.label_panel.summary.number == 1


def test_a_person_labels_two_records_with_the_keys_only(rig: tuple[BrowserRig, Path]) -> None:
    browser, session = rig
    window = browser.window
    for number in (1, 2):
        folder = session / "records" / f"{number:04d}_shot"
        seed_finder(folder, items=BALLS)
        seed_finder(folder, camera="b", items=BALLS[:2])
    window.select_rows([0])  # the newest record first: record 2, then record 1
    window.tabs.setCurrentWidget(window.label_panel)
    settle(browser)
    panel = window.label_panel
    first = panel.summary.number
    for _ in range(4):  # two frames in each of two records
        QTest.keyClick(panel.canvas, K.Key_Return)
        settle(browser)
    for number in (1, 2):
        folder = session / "records" / f"{number:04d}_shot"
        examined = current(folder, type="examination", source="human")
        assert len(examined) == 4, number  # ball and club, cameras a and b
        assert not current(folder, source="finder", type="ball")
    assert (first, panel.summary.number) == (2, 1)
    QTest.keyClick(panel.canvas, K.Key_Return)  # the last frame again: no second examination
    settle(browser)
    assert len(current(session / "records" / "0001_shot", type="examination", source="human")) == 4
    assert "No next record" in panel.message.text()
    assert window.close_refusal() is None


def test_esc_in_the_labelling_view_sends_stop(rig: tuple[BrowserRig, Path]) -> None:
    browser, _session = rig
    window = browser.window
    browser.select(1)
    window.tabs.setCurrentWidget(window.label_panel)
    settle(browser)
    QTest.keyClick(window.label_panel.canvas, K.Key_Escape)
    assert browser.proxy.names() == ["Stop"]


def test_a_draft_is_written_before_the_close(rig: tuple[BrowserRig, Path]) -> None:
    """Fix of finding 3: the close writes the draft of the selected item and waits for it."""
    browser, session = rig
    window = browser.window
    folder = session / "records" / "0001_shot"
    seed_finder(folder, items=BALLS)
    browser.select(1)
    window.tabs.setCurrentWidget(window.label_panel)
    settle(browser)
    panel = window.label_panel
    QTest.keyClick(panel.canvas, K.Key_Tab)
    QTest.keyClick(panel.canvas, K.Key_Right)
    assert panel.drafts
    assert window.close_refusal() == browser_window.CLOSE_LABELS_TEXT
    assert not panel.drafts and panel.pending
    settle(browser)
    assert window.close_refusal() is None
    assert len(current(folder, type="ball", source="human")) == 1
