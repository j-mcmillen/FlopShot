"""The shot browser with the real ``flopshot.dataset`` package and the example session.

The dataset package comes from the branch m6-dataset: this test runs after the merge of the
two branches (it is skipped before). It checks that the names of the contract fit together.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from conftest import EXAMPLE
from ui_rig import process_events, qapp

pytest.importorskip("flopshot.dataset")

from flopshot.ui.browser_api import load_api  # noqa: E402
from flopshot.ui.browser_window import BrowserWindow  # noqa: E402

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


@pytest.fixture
def window(tmp_path: Path) -> Iterator[BrowserWindow]:
    qapp()
    root = tmp_path / "data"
    shutil.copytree(EXAMPLE, root / EXAMPLE.name)
    w = BrowserWindow(None, Proxy(), root, load_api())
    w.show()
    wait(w)
    yield w
    w.close()
    process_events()


def wait(window: BrowserWindow) -> None:
    for _ in range(3):
        assert window.runner.wait_idle(20.0)
        process_events()


def test_the_example_session_in_the_browser(window: BrowserWindow, tmp_path: Path) -> None:
    assert [s.name for s in window.sessions] == ["example"]
    assert [r.number for r in window.model.records] == [1]
    window.select_rows([0])
    wait(window)
    assert window.detail.badge.text() in ("PASS", "FAIL")
    assert all(v.has_image for v in window.detail.image_pair.views.values())
    assert window.stats_panel.table.rowCount() > 0
    # An edit of a session that no app records: labels.json changes, source "browser".
    window.edit_panel.club.textActivated.emit("PW")
    wait(window)
    record = window.model.records[0]
    assert record.club == "PW", window.message.text()
    labels = json.loads((Path(record.folder) / "labels.json").read_text(encoding="utf-8"))
    assert labels["club"] == "PW" and labels["history"][-1]["source"] == "browser"
    window.edit_panel.undo_button.click()
    wait(window)
    assert window.model.records[0].club != "PW"
    # The export of the shown record, manifest only.
    dialog = window.open_export()
    assert dialog is not None
    dest = tmp_path / "export"
    dialog.dest.setText(str(dest))
    assert dialog.start()
    wait(window)
    assert dialog.message.text().startswith("Export complete: 1 records"), dialog.message.text()
    assert (dest / "manifest.jsonl").is_file() and (dest / "export.json").is_file()
    dialog.close()


def test_a_running_session_edit_goes_to_the_core(tmp_path: Path) -> None:
    from flopshot.core import commands as cmd

    qapp()
    root = tmp_path / "data"
    shutil.copytree(EXAMPLE, root / EXAMPLE.name)
    proxy = Proxy()
    proxy.state = "running"
    proxy.session = type("S", (), {"folder": root / EXAMPLE.name})()
    proxy.command = lambda c: proxy.commands.append(c) is None  # type: ignore[method-assign]
    w = BrowserWindow(None, proxy, root, load_api())
    try:
        w.show()
        wait(w)
        assert w.selected_sessions == [root / EXAMPLE.name]
        w.select_rows([0])
        wait(w)
        before = (root / EXAMPLE.name / "records" / "0001_shot" / "labels.json").read_bytes()
        w.edit_panel.mark_bad.click()
        wait(w)
        edits = [c for c in proxy.commands if isinstance(c, cmd.EditRecordLabels)]
        assert len(edits) == 1 and edits[0].labels.bad_capture is True, w.message.text()
        after = (root / EXAMPLE.name / "records" / "0001_shot" / "labels.json").read_bytes()
        assert before == after  # the core writes it, not the browser
    finally:
        w.close()
        process_events()
