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
