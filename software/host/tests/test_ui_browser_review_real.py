"""Regression tests of the milestone 6 review of the shot browser, with the real
``flopshot.dataset`` package and sessions made with dataset_rig. The proofs of the reviewers
(review-m6/browser-verify/proofs) with the assertions inverted: each test failed on the
browser of commit 36b56e9."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from browser_rig import FakeProxy, FakeSession
from dataset_rig import add_shot, make_session
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from ui_rig import UiRig, process_events, qapp, qt_objects_end_in_the_ui_thread  # noqa: F401

from flopshot.core.outputs import LabelsChanged
from flopshot.storage import labels as lab
from flopshot.storage.lock import SessionLock
from flopshot.storage.model import Labels
from flopshot.storage.reader import read_labels
from flopshot.ui import browser_window as bw
from flopshot.ui.browser_api import load_api
from flopshot.ui.browser_window import REFRESH_DELAY_MS, BrowserWindow


@dataclass
class Ev:
    number: int | None
    kind: str = "shot"
    labels: Any = None


def pump(window: BrowserWindow, seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        process_events(1)
        window.runner.drain()
        time.sleep(0.005)


def flush_patches(window: BrowserWindow) -> None:
    """The table shows the announced labels now (the delay of the patch timer)."""
    timer = getattr(window, "_patch_timer", None)
    if timer is not None:
        timer.stop()
        timer.timeout.emit()


def settle(window: BrowserWindow) -> None:
    for _ in range(3):
        assert window.runner.wait_idle(30.0)
        process_events()


@dataclass
class Live:
    window: BrowserWindow
    proxy: FakeProxy
    session: Path
    lock: SessionLock


@pytest.fixture
def live(tmp_path: Path) -> Iterator[Live]:
    """A browser while this app records the session "live" (3 records); the app holds the
    session lock."""
    qapp()
    root = tmp_path / "data"
    root.mkdir()
    session = make_session(root, "live", end_utc=None)
    for n in range(1, 4):
        add_shot(session, n)
    lock = SessionLock.acquire(session)
    proxy = FakeProxy(state="running", session=FakeSession(session))
    window = BrowserWindow(None, proxy, root, load_api())
    window.edit_panel.ask = lambda _text, answer: answer(True)
    window.show()
    settle(window)
    yield Live(window, proxy, session, lock)
    if not window.closed:
        window._refresh_timer.stop()
        window.close()
    lock.release()
    process_events()


# ----- B2 (M1): a bulk change of the running session --------------------------------------------


def test_300_label_changes_do_not_block_the_ui_thread(tmp_path: Path) -> None:
    root = tmp_path / "data"
    session = make_session(root, "alpha")
    for n in range(1, 301):
        add_shot(session, n)
    with UiRig(tmp_path) as rig:
        rig.start()
        rig.window.data_root = root
        rig.window.open_browser()
        window = bw.find_browser(rig.window)
        assert window is not None
        settle(window)
        window.select_sessions([session])
        settle(window)
        window.own_folder = session  # this session records (the fake app has another folder)
        window.table.setFocus()
        window.table.selectAll()  # Ctrl+A, as the user before a bulk change
        process_events()
        assert len(window.selected_records()) == 300
        for n in range(1, 301):
            rig.fake_app.emit(LabelsChanged(0, n, Labels(club="PW"), False, ""))
        start = time.perf_counter()
        rig.proxy.drain()  # one tick of the AppProxy timer: 300 events
        flush_patches(window)  # then one update of the table
        seconds = time.perf_counter() - start
        print(f"\n300 LabelsChanged with 300 rows selected: {seconds * 1000:.0f} ms")
        assert seconds < 1.0  # 6.65 s before the fix
        assert {r.club for r in window.selected_records()} == {"PW"}
        assert len(window.selected_records()) == 300
        window._refresh_timer.stop()
        window.close()


def test_a_flow_of_records_does_not_hold_back_the_refresh(live: Live) -> None:
    window, session = live.window, live.session
    refreshes = {"n": 0}
    real = window.refresh_running

    def counted() -> None:
        refreshes["n"] += 1
        real()

    window._refresh_timer.timeout.disconnect()
    window._refresh_timer.timeout.connect(counted)
    number, start = 3, time.monotonic()
    while time.monotonic() - start < 3.0:  # a record each 300 ms
        number += 1
        add_shot(session, number)
        live.proxy.events.record_written.emit(Ev(number))
        pump(window, 0.3)
    print("\nrefreshes in 3 s:", refreshes["n"])
    assert refreshes["n"] >= 1  # 0 before the fix


def test_labels_changed_stays_until_labels_json_has_it(live: Live) -> None:
    """F5: the refresh reads labels.json before the writer wrote it: the row keeps the new
    labels."""
    window = live.window
    record = live.session / "records" / "0001_shot"
    new = lab.set_field(read_labels(record), "club", "PW", lab.KEY, "2026-12-20T19:40:00.000000Z")
    live.proxy.events.labels_changed.emit(Ev(1, labels=new))
    pump(window, 0.15)
    club_now = next(r.club for r in window.model.records if r.number == 1)
    pump(window, REFRESH_DELAY_MS / 1000 + 0.3)  # the writer is slower: labels.json is old
    settle(window)
    club_later = next(r.club for r in window.model.records if r.number == 1)
    assert club_now == "PW" and club_later == "PW"


def test_contiguous_rows_are_one_selection_range() -> None:
    assert bw.row_ranges([5, 1, 2, 3, 7, 8]) == [(1, 3), (5, 5), (7, 8)]
    assert bw.row_ranges([]) == []


# ----- B3 (M2 = F2): a refresh never erases what the user types --------------------------------


def test_a_record_of_the_running_session_keeps_the_typed_note(live: Live) -> None:
    window = live.window
    window.select_rows([0])
    settle(window)
    window.edit_panel.note.setFocus()
    QTest.keyClicks(window.edit_panel.note, "ball hit the net fr")
    add_shot(live.session, 4)  # the core writes the next record
    live.proxy.events.record_written.emit(Ev(4))
    pump(window, REFRESH_DELAY_MS / 1000 + 0.3)
    settle(window)
    assert len(window.model.records) == 4  # the refresh happened
    assert window.edit_panel.note.text() == "ball hit the net fr"


def test_a_record_of_the_running_session_keeps_the_typed_club(live: Live) -> None:
    window = live.window
    window.select_rows([0])
    settle(window)
    line = window.edit_panel.club.lineEdit()
    line.setFocus()
    line.selectAll()
    QTest.keyClicks(line, "Hybr")
    add_shot(live.session, 4)
    live.proxy.events.record_written.emit(Ev(4))
    pump(window, REFRESH_DELAY_MS / 1000 + 0.3)
    settle(window)
    assert len(window.model.records) == 4
    assert window.edit_panel.club.currentText() == "Hybr"


def test_the_typed_note_stays_after_a_report_click(live: Live) -> None:
    """browser-ui M2: type a note, then click "Bad capture": the edit and its new read of
    the records keep the typed note."""
    window = live.window
    window.select_rows([0])
    settle(window)
    QTest.keyClicks(window.edit_panel.note, "toe strike")
    window.edit_panel.bad_capture.click()
    settle(window)
    assert window.edit_panel.note.text() == "toe strike"


# ----- B4 (m4 = F3): closing the browser never drops a label change -----------------------------


def test_close_during_a_bulk_change_of_the_running_session_sends_all(live: Live) -> None:
    window = live.window
    for n in range(4, 201):
        add_shot(live.session, n)
    window.refresh_running()
    settle(window)
    assert len(window.model.records) == 200
    window.select_rows(range(200))
    settle(window)
    window.edit_panel.mark_bad.click()
    window.close()  # at once: the edit job waits or runs
    assert not window.closed and "not complete" in window.message.text()
    settle(window)
    window._refresh_timer.stop()
    window.close()
    assert window.closed
    edits = [c for c in live.proxy.commands if type(c).__name__ == "EditRecordLabels"]
    assert len(edits) == 200  # 0 of 200 before the fix


def test_close_with_a_queued_edit_of_an_old_session_writes_it(tmp_path: Path) -> None:
    qapp()
    root = tmp_path / "data"
    root.mkdir()
    session = make_session(root, "old")
    add_shot(session, 1)
    window = BrowserWindow(None, FakeProxy(), root, load_api())
    window.show()
    settle(window)
    window.select_rows([0])
    settle(window)
    window.runner.submit("index", lambda: time.sleep(0.5))  # a long job (a first read)
    window.edit_panel.club.textActivated.emit("PW")
    pump(window, 0.1)
    window.close()
    assert not window.closed  # refused: the edit waits in the index lane
    settle(window)
    window.close()
    assert window.closed
    assert read_labels(session / "records" / "0001_shot").club == "PW"


def test_close_right_after_a_running_session_edit_sends_it(tmp_path: Path) -> None:
    """browser-ui m4: the edit job runs when the user closes the window."""
    import dataclasses
    import threading

    qapp()
    root = tmp_path / "data"
    root.mkdir()
    session = make_session(root, "live", end_utc=None)
    add_shot(session, 1)
    lock = SessionLock.acquire(session)
    proxy = FakeProxy(state="running", session=FakeSession(session))
    api = load_api()
    started = threading.Event()

    class SlowEditor(api.Editor):  # type: ignore[misc,name-defined]
        def mark_bad(self, records: Any, bad: bool) -> Any:
            result = super().mark_bad(records, bad)
            started.set()
            time.sleep(0.3)
            return result

    window = BrowserWindow(None, proxy, root, dataclasses.replace(api, Editor=SlowEditor))
    try:
        window.show()
        settle(window)
        window.select_rows([0])
        settle(window)
        window.edit_panel.mark_bad.click()
        assert started.wait(5)
        window.close()  # the user closes the browser while the job runs
        process_events()
        time.sleep(0.5)
        if not window.closed:  # refused while the job ran: close now
            settle(window)
            window._refresh_timer.stop()
            window.close()
        edits = [c for c in proxy.commands if type(c).__name__ == "EditRecordLabels"]
        assert len(edits) == 1  # 0 before the fix
    finally:
        if not window.closed:
            window.close()
        lock.release()
        process_events()


def test_a_send_posted_after_the_close_still_goes_to_the_core(live: Live) -> None:
    window = live.window
    proxy = window._running()
    assert proxy is not None
    window.select_rows([0])
    settle(window)
    labels = read_labels(live.session / "records" / "0001_shot")
    proxy.submit_labels(1, "shot", labels)  # a worker posted it; the window closes now
    window._refresh_timer.stop()
    window.close()
    edits = [c for c in live.proxy.commands if type(c).__name__ == "EditRecordLabels"]
    assert len(edits) == 1


# ----- m1: the questions and file dialogs of the browser are not modal -------------------------


def open_from_main(rig: UiRig, root: Path) -> BrowserWindow:
    rig.window.data_root = root
    rig.window.open_browser()
    window = bw.find_browser(rig.window)
    assert window is not None
    settle(window)
    window.select_sessions([Path(s.folder) for s in window.sessions])
    settle(window)
    return window


def close_modal_dialogs_later() -> None:
    """A modal dialog (the browser before the fix) would block the test: close it in 2 s."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    def close() -> None:
        modal = QApplication.activeModalWidget()
        if modal is not None:
            modal.done(0)

    QTimer.singleShot(2000, close)


def click_stop_button(rig: UiRig) -> None:
    """A mouse click on the Stop button of the main window, as the user."""
    from PySide6.QtCore import Qt as QtNs

    from flopshot.ui.keys import Action

    button = rig.window.buttons[Action.STOP]
    handle = rig.window.windowHandle()
    pos = button.mapTo(rig.window, button.rect().center())
    QTest.mouseClick(handle, QtNs.MouseButton.LeftButton, QtNs.KeyboardModifier(0), pos)
    process_events()


def test_the_stop_button_operates_while_a_question_of_the_browser_is_open(
    tmp_path: Path,
) -> None:
    root = tmp_path / "data"
    session = make_session(root, "alpha")
    add_shot(session, 1)
    add_shot(session, 2)
    with UiRig(tmp_path) as rig:
        app = rig.start()
        window = open_from_main(rig, root)
        window.select_rows([0, 1])
        settle(window)
        close_modal_dialogs_later()
        window.edit_panel.mark_bad.click()  # "Mark 2 records as bad?"
        box = window._question
        assert box is not None and box.isVisible()
        stops = app.command_names().count("Stop")
        click_stop_button(rig)
        assert app.command_names().count("Stop") == stops + 1  # 0 before the fix
        QTest.keyClick(box, Qt.Key.Key_Escape)  # Esc: Stop, and the answer No
        process_events()
        assert app.command_names().count("Stop") == stops + 2
        assert window._question is None
        settle(window)
        assert all(not r.bad_capture for r in window.all_records)  # no change
        window.close()


def test_the_stop_button_operates_while_the_save_dialog_is_open(tmp_path: Path) -> None:
    from PySide6.QtWidgets import QFileDialog

    root = tmp_path / "data"
    session = make_session(root, "alpha")
    add_shot(session, 1)
    with UiRig(tmp_path) as rig:
        app = rig.start()
        window = open_from_main(rig, root)
        window.tabs.setCurrentIndex(1)
        close_modal_dialogs_later()
        window.stats_panel.csv_button.click()
        (dialog,) = [d for d in window.findChildren(QFileDialog) if d.isVisible()]
        stops = app.command_names().count("Stop")
        click_stop_button(rig)
        assert app.command_names().count("Stop") == stops + 1
        dialog.reject()
        process_events()
        window.close()
