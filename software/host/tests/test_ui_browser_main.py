"""The shot browser with the main window and the real ``AppProxy`` (fake capture app): the menu
item, one window only, Esc (design 11) and the edits of the running session through the core.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from collections.abc import Iterator
from pathlib import Path

import pytest
import shiboken6
from browser_fake import FakeData
from browser_rig import OLD, FakeEditRecordLabels, make_data
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from ui_rig import UiRig, process_events

from flopshot.core import commands as cmd
from flopshot.core.outputs import LabelsChanged
from flopshot.storage.model import Labels
from flopshot.ui import browser_window as bw

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

K = Qt.Key
RUNNING = Path("fake") / "test"  # the session folder of the fake capture app


@pytest.fixture(autouse=True)
def edit_command(monkeypatch: pytest.MonkeyPatch) -> None:
    if not hasattr(cmd, "EditRecordLabels"):
        monkeypatch.setattr(cmd, "EditRecordLabels", FakeEditRecordLabels, raising=False)


@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeData:
    d = make_data(tmp_path)
    d.add_session(RUNNING, "test", "2026-12-23T10:00:00.000000Z")
    d.add_record(RUNNING, 1, club="7i")
    d.add_record(RUNNING, 2, club="7i")
    monkeypatch.setattr(bw, "load_api", d.api)
    return d


@pytest.fixture
def rig(tmp_path: Path, data: FakeData) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        r.window.data_root = tmp_path
        yield r


def browser_of(rig: UiRig) -> bw.BrowserWindow:
    window = bw.find_browser(rig.window)
    assert window is not None
    assert window.runner.wait_idle(10.0)
    process_events()
    assert window.runner.wait_idle(10.0)
    return window


def test_menu_item_opens_one_browser_without_a_session(rig: UiRig) -> None:
    action = rig.window.browser_action
    assert action.text() == "Shot browser..."
    assert action.isEnabled()
    action.trigger()
    first = browser_of(rig)
    assert first.isVisible() and first.parentWidget() is rig.window
    assert first.data_root == rig.window.data_root
    action.trigger()
    assert browser_of(rig) is first
    assert len(rig.window.findChildren(bw.BrowserWindow)) == 1
    first.close()
    process_events()


def test_menu_item_stays_enabled_while_a_session_records(rig: UiRig) -> None:
    rig.start()
    assert rig.window.browser_action.isEnabled()
    rig.window.browser_action.trigger()
    browser = browser_of(rig)
    assert browser.own_folder == RUNNING
    assert browser.selected_sessions == [RUNNING]
    browser.close()


def test_a_browser_that_cannot_open_gives_a_message(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> None:
        raise ImportError("no module named flopshot.dataset")

    monkeypatch.setattr(bw, "load_api", broken)
    rig.window.open_browser()
    assert "The shot browser did not open" in rig.window.messages.line.text()


def test_esc_in_the_browser_sends_one_stop(rig: UiRig) -> None:
    app = rig.start()
    rig.window.open_browser()
    browser = browser_of(rig)
    browser.activateWindow()
    QTest.keyClick(browser.table, K.Key_Escape)
    QTest.keyClick(browser.filters.text, K.Key_Escape)
    QTest.keyClick(browser, K.Key_Escape)
    assert app.commands == [cmd.Stop(), cmd.Stop(), cmd.Stop()]
    assert browser.isVisible()
    for key in (K.Key_R, K.Key_M, K.Key_F, K.Key_B, K.Key_L):
        QTest.keyClick(browser.table, key)
    assert app.commands == [cmd.Stop(), cmd.Stop(), cmd.Stop()]
    browser.close()


def test_esc_in_a_dialog_of_the_browser_stops_and_closes_it(rig: UiRig) -> None:
    app = rig.start()
    rig.window.open_browser()
    browser = browser_of(rig)
    dialog = browser.open_export()
    assert dialog is not None
    process_events()
    QTest.keyClick(dialog, K.Key_Escape)
    process_events()
    assert app.commands == [cmd.Stop()]  # the main window rule, one time
    assert not shiboken6.isValid(dialog) or not dialog.isVisible()
    assert browser.export_dialog is None
    browser.close()


def test_esc_in_the_main_window_still_stops(rig: UiRig) -> None:
    app = rig.start()
    rig.window.open_browser()
    browser = browser_of(rig)
    QTest.keyClick(rig.window.centralWidget(), K.Key_Escape)
    assert app.commands == [cmd.Stop()]
    browser.close()


def test_running_session_edit_reaches_the_core_as_edit_record_labels(
    rig: UiRig, data: FakeData
) -> None:
    app = rig.start()
    rig.window.open_browser()
    browser = browser_of(rig)
    row = browser.model.row_of((str(RUNNING), 2, "shot"))
    assert row is not None
    browser.select_rows([row])
    browser.edit_panel.club.textActivated.emit("9i")
    assert browser.runner.wait_idle(10.0)
    edits = [c for c in app.commands if isinstance(c, cmd.EditRecordLabels)]
    assert len(edits) == 1 and (edits[0].number, edits[0].labels.club) == (2, "9i")
    assert data.labels[(RUNNING, 2, "shot")].club == "7i"  # not written by the browser
    # The core answers with LabelsChanged: the browser shows the change.
    rig.emit(LabelsChanged(1, 2, Labels(club="9i", ball="normal", player="Jordan"), False, ""))
    browser._patch_timer.timeout.emit()  # the table shows a burst of changes once
    assert [r.club for r in browser.selected_records()] == ["9i"]
    browser.close()


def test_a_running_edit_after_the_end_is_not_sent(rig: UiRig, data: FakeData) -> None:
    rig.start()
    rig.window.open_browser()
    browser = browser_of(rig)
    browser.select_rows([browser.model.row_of((str(RUNNING), 1, "shot"))])
    process_events()
    rig.proxy.end_session()  # the state is "ending": the proxy refuses EditRecordLabels
    browser.edit_panel.mark_bad.click()
    assert browser.runner.wait_idle(10.0)
    assert "was not sent" in browser.message.text()
    rig.proxy.wait_worker(5.0)
    rig.drain()
    browser.close()


def test_other_sessions_are_not_sent_to_the_core(
    rig: UiRig, data: FakeData, tmp_path: Path
) -> None:
    app = rig.start()
    rig.window.open_browser()
    browser = browser_of(rig)
    browser.select_sessions([tmp_path / OLD])
    assert browser.runner.wait_idle(10.0)
    browser.select_rows([0])
    browser.edit_panel.mark_bad.click()
    assert browser.runner.wait_idle(10.0)
    assert not [c for c in app.commands if isinstance(c, cmd.EditRecordLabels)]
    browser.close()


def test_the_app_does_not_close_while_the_browser_exports(
    rig: UiRig, data: FakeData, tmp_path: Path
) -> None:
    """browser-runtime F4: the main window asks the browser first. Before the fix the main
    window closed (hidden) while the browser refused, and the app kept running without a
    visible window."""
    import threading

    rig.window.open_browser()
    browser = browser_of(rig)
    data.export_gate = threading.Event()
    dialog = browser.open_export()
    assert dialog is not None
    dialog.dest.setText(str(tmp_path / "export"))
    assert dialog.start()
    rig.window.close()
    process_events()
    assert rig.window.isVisible() and browser.isVisible()
    assert "export runs" in rig.window.messages.line.text()
    data.export_gate.set()
    assert browser.runner.wait_idle(10.0)
    process_events()
    rig.window.close()
    process_events()
    assert not rig.window.isVisible() and browser.closed
