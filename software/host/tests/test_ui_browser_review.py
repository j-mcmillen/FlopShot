"""Regression tests of the milestone 6 review of the shot browser (browser-verify.md and
dataset-verify.md). Each test failed on the browser of commit 36b56e9. The dataset package is
the fake of browser_fake.py, except where a test says otherwise."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from collections.abc import Iterator
from dataclasses import dataclass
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
from ui_rig import process_events

from flopshot.core import commands as cmd
from flopshot.core.outputs import LabelEditResult, LabelsChanged, LabelsNotWritten, RecordWritten
from flopshot.storage.model import Labels
from flopshot.ui import browser_window as bw

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")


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


# ----- dataset-verify fix 1 (data-write 1 and 2, browser m3 = F7): the browser waits ------------


@dataclass
class CoreProxy(FakeProxy):
    """A proxy whose core answers when the test says so (``answer``)."""

    answered: int = 0

    def edits(self) -> list[Any]:
        return [c for c in self.commands if isinstance(c, cmd.EditRecordLabels)]

    def answer(self, ok: bool = True, text: str = "") -> None:
        for c in self.edits()[self.answered :]:
            if ok:
                self.events.labels_changed.emit(LabelsChanged(0, c.number, c.labels, False, ""))
            self.events.label_edit_result.emit(LabelEditResult(0, c.number, c.request, ok, text))
        self.answered = len(self.edits())


def core_rig(tmp_path: Path) -> BrowserRig:
    proxy = CoreProxy(state="running", session=FakeSession(tmp_path / OLD))
    return BrowserRig(tmp_path, make_data(tmp_path), proxy)


@pytest.fixture
def core(tmp_path: Path) -> Iterator[BrowserRig]:
    r = core_rig(tmp_path)
    yield r
    r.close()


def test_a_second_quick_change_starts_from_the_first(core: BrowserRig) -> None:
    """data-write 2: the second change waits for the answer to the first one and starts from
    its labels (before the fix both were sent at once, and the core refused the second)."""
    proxy = core.proxy
    assert isinstance(proxy, CoreProxy)
    core.select(2)
    core.window.edit_panel.club.textActivated.emit("PW")
    core.wait()
    assert "Wait for the answer" in core.window.message.text()
    core.window.edit_panel.player.textActivated.emit("Ann")
    core.wait()
    assert len(proxy.edits()) == 1 and "waits for the answer" in core.window.message.text()
    proxy.answer()
    core.wait()
    first, second = proxy.edits()
    assert (second.labels.club, second.labels.player) == ("PW", "Ann")
    assert second.labels.history[: len(first.labels.history)] == first.labels.history
    proxy.answer()
    core.wait()
    assert core.window.message.text().endswith("The session took the changes.")
    assert not core.window.edit_busy()


def test_a_refused_change_is_shown_and_its_field_shows_the_record(core: BrowserRig) -> None:
    proxy = core.proxy
    assert isinstance(proxy, CoreProxy)
    core.select(2)
    core.window.edit_panel.club.textActivated.emit("PW")
    core.wait()
    proxy.answer(ok=False, text="shot browser: record 2: the labels changed. Do it again.")
    core.wait()
    text = core.window.message.text()
    assert "refused 1 of 1" in text and "Do it again" in text
    assert "ff5a52" in core.window.message.styleSheet()
    assert core.window.edit_panel.club.currentText() == "DR"  # the stored value


def test_no_answer_of_the_session_is_shown(core: BrowserRig) -> None:
    core.select(2)
    core.window.edit_panel.club.textActivated.emit("PW")
    core.wait()
    assert core.window._answer_timer.isActive()
    core.window._answer_timer.stop()
    core.window.on_no_answer()  # the timeout
    core.wait()
    assert "No answer from the session" in core.window.message.text()
    assert not core.window._pending


def test_answers_to_other_commands_are_ignored(core: BrowserRig) -> None:
    core.select(2)
    core.proxy.events.label_edit_result.emit(LabelEditResult(0, 2, 999_999, False, "other"))
    assert "other" not in core.window.message.text()


def test_labels_not_written_shows_the_disk_again(live: BrowserRig) -> None:
    live.select(2)
    labels = Labels(club="5W", ball="normal", player="Pete")
    live.proxy.events.labels_changed.emit(LabelsChanged(0, 2, labels, False, ""))
    live.window._patch_timer.timeout.emit()
    assert [r.club for r in live.window.selected_records()] == ["5W"]
    live.proxy.events.labels_not_written.emit(LabelsNotWritten(0, 2, True, "disk error"))
    assert "#0002 was not written" in live.window.message.text()
    fire_refresh(live)
    assert [r.club for r in live.window.selected_records()] == ["DR"]  # labels.json


def test_a_change_after_the_session_end_tells_the_user(tmp_path: Path) -> None:
    r = running_rig(tmp_path, result=False)
    try:
        r.select(5)
        r.window.edit_panel.mark_good.click()
        r.wait()
        assert "The session ended. Do the change again." in r.window.message.text()
    finally:
        r.close()


def test_a_refusal_does_not_reset_the_fields_of_another_record(core: BrowserRig) -> None:
    proxy = core.proxy
    assert isinstance(proxy, CoreProxy)
    core.select(2)
    core.window.edit_panel.club.textActivated.emit("PW")
    core.wait()
    core.select(4)  # the user goes on to the next record and types its club
    line = core.window.edit_panel.club.lineEdit()
    line.setText("Hybr")
    line.setModified(True)
    proxy.answer(ok=False, text="refused. Do it again.")
    core.wait()
    assert "refused" in core.window.message.text()
    assert core.window.edit_panel.club.currentText() == "Hybr"
