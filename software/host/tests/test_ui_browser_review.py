"""Regression tests of the milestone 6 review of the shot browser (browser-verify.md and
dataset-verify.md). Each test failed on the browser of commit 36b56e9. The dataset package is
the fake of browser_fake.py, except where a test says otherwise."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from browser_rig import (
    NEW,
    OLD,
    BrowserRig,
    FakeEditRecordLabels,
    FakeProxy,
    FakeSession,
    make_data,
)
from ui_rig import process_events, qt_objects_end_in_the_ui_thread  # noqa: F401 (autouse)

from flopshot.core import commands as cmd
from flopshot.core.outputs import RecordWritten
from flopshot.ui import browser_window as bw


@pytest.fixture(autouse=True)
def edit_command(monkeypatch: pytest.MonkeyPatch) -> None:
    if not hasattr(cmd, "EditRecordLabels"):
        monkeypatch.setattr(cmd, "EditRecordLabels", FakeEditRecordLabels, raising=False)


def running_rig(tmp_path: Path, **proxy: Any) -> BrowserRig:
    """A browser while this app records the session OLD."""
    fake_proxy = FakeProxy(state="running", session=FakeSession(tmp_path / OLD), **proxy)
    return BrowserRig(tmp_path, make_data(tmp_path), fake_proxy)


@pytest.fixture
def live(tmp_path: Path) -> Iterator[BrowserRig]:
    r = running_rig(tmp_path)
    yield r
    r.close()


def fire_refresh(r: BrowserRig) -> None:
    """The refresh timer of the running session runs out."""
    r.window._refresh_timer.stop()
    r.window.refresh_running()
    r.wait()


# ----- B1 (F1): statistics ---------------------------------------------------------------------


def test_a_record_of_the_running_session_calculates_only_that_session_again(
    live: BrowserRig,
) -> None:
    window = live.window
    window.select_sessions([live.root / OLD, live.root / NEW])
    live.wait()
    live.data.calls.clear()
    live.data.add_record(live.root / OLD, 7, club="9i")
    live.proxy.events.record_written.emit(RecordWritten(1, 7, "shot", True, "written"))
    fire_refresh(live)
    calls = [len(records) for (records,) in live.data.calls.named("session_stats")]
    # The running session (7 records) and the total (10): not the other session again.
    assert sorted(calls) == [7, 10]
    headers = [
        window.stats_panel.table.horizontalHeaderItem(c).text()
        for c in range(window.stats_panel.table.columnCount())
    ]
    assert headers == ["All selected", "wedges", "driver-tests"]


def test_statistics_group_the_records_in_one_pass() -> None:
    class Folder:
        def __init__(self, name: str) -> None:
            self.folder = Path(name)

    class Rec:
        def __init__(self, folder: str) -> None:
            self.session_folder = Path(folder)

    sessions = [Folder(f"s{n}") for n in range(3)]
    records = [Rec(f"s{n % 3}") for n in range(30)]
    seen: list[int] = []

    def stats_of(group: Any) -> int:
        seen.append(len(group))
        return len(group)

    cache: dict[str, Any] = {}
    per_session, total = bw.stats_job(sessions, records, stats_of, cache)
    assert [st for _s, st in per_session] == [10, 10, 10] and total == 30
    seen.clear()
    per_session, total = bw.stats_job(sessions, records, stats_of, cache)
    assert seen == [] and total == 30  # nothing changed: all from the cache
    process_events()
