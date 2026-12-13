"""A synthetic session in the shot browser (task V2-T2, issue #70): it opens as a real session
does, and the browser marks it and keeps it apart in the statistics. Real ``flopshot.dataset``
package, the example session and a session of the session writer."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import dataclasses
import shutil
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from conftest import EXAMPLE
from test_synth_session import small_spec
from ui_rig import process_events, qapp

from flopshot.synth.session import write_session
from flopshot.ui.browser_api import load_api
from flopshot.ui.browser_model import COL_SESSION, SYNTHETIC_MARK, cell_text
from flopshot.ui.browser_window import BrowserWindow

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")


class Proxy:
    state = "none"
    session = None
    events = None

    def __init__(self) -> None:
        self.commands: list[object] = []

    def command(self, command: object) -> bool:
        self.commands.append(command)
        return False


def wait(window: BrowserWindow) -> None:
    for _ in range(3):
        assert window.runner.wait_idle(20.0)
        process_events()


@pytest.fixture
def window(tmp_path: Path) -> Iterator[BrowserWindow]:
    qapp()
    root = tmp_path / "data"
    shutil.copytree(EXAMPLE, root / EXAMPLE.name)
    newer = datetime(2026, 12, 21, 9, 0, 0, tzinfo=UTC)  # newer than the example session
    write_session(dataclasses.replace(small_spec(), start_utc=newer), root)
    w = BrowserWindow(None, Proxy(), root, load_api())
    w.show()
    wait(w)
    yield w
    w.close()
    process_events()


def _row_of(window: BrowserWindow, name: str) -> int:
    for row in range(window.session_list.count()):
        if window.session_list.item(row).text().startswith(name):
            return row
    raise AssertionError(f"no session {name}")


def test_the_synthetic_session_is_listed_and_marked(window: BrowserWindow) -> None:
    names = [s.name for s in window.sessions]
    assert names == ["synth-test", "example"]  # newest first
    texts = [window.session_list.item(r).text() for r in range(window.session_list.count())]
    assert SYNTHETIC_MARK in texts[0] and SYNTHETIC_MARK not in texts[1]
    # The browser selects the newest real session first, not the synthetic session.
    assert window.selected_sessions == [Path(window.sessions[1].folder)]
    assert [r.session_name for r in window.model.records] == ["example"]


def test_the_synthetic_session_opens_as_a_real_session(window: BrowserWindow) -> None:
    window.session_list.clearSelection()
    window.session_list.item(_row_of(window, "synth-test")).setSelected(True)
    wait(window)
    records = window.model.records
    assert sorted(r.number for r in records) == [1, 2, 3]
    assert all(r.synthetic for r in records)
    assert cell_text(records[0], COL_SESSION) == f"synth-test {SYNTHETIC_MARK}"
    for row in range(3):
        window.select_rows([row])
        wait(window)
        assert window.detail.badge.text() == "PASS", window.message.text()
        assert all(v.has_image for v in window.detail.image_pair.views.values())
    assert window.stats_panel.summary.text().startswith("Synthetic:")
    assert window.stats_panel.table.horizontalHeaderItem(0).text() == (
        f"synth-test {SYNTHETIC_MARK}"
    )


def test_the_total_of_real_and_synthetic_sessions_counts_the_real_records(
    window: BrowserWindow,
) -> None:
    window.session_list.selectAll()
    wait(window)
    assert len(window.model.records) == 4
    total = window.stats_total
    assert total.records == 1 and total.synthetic_excluded == 3
    assert "(3 synthetic records not counted)" in window.stats_panel.summary.text()
    headers = [
        window.stats_panel.table.horizontalHeaderItem(c).text()
        for c in range(window.stats_panel.table.columnCount())
    ]
    assert headers[0] == "All selected" and f"synth-test {SYNTHETIC_MARK}" in headers
