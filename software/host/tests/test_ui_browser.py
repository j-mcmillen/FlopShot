"""The shot browser window (ui/browser_window.py, issue #39): sessions, filters, table, detail,
edits, refresh of the running session and Esc. Qt runs offscreen; the dataset package is the
fake of browser_fake.py (the contract names)."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import threading
from collections.abc import Iterator
from datetime import date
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
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from test_storage_factory import missed_record, shot_record
from ui_rig import process_events

from flopshot.core import commands as cmd
from flopshot.core.outputs import LabelsChanged, RecordWritten
from flopshot.storage.model import Labels
from flopshot.storage.reader import read_record
from flopshot.storage.session import Session
from flopshot.storage.writer import StorageWriter
from flopshot.ui import browser_window as bw
from flopshot.ui import fake
from flopshot.ui.browser_detail import Detail
from flopshot.ui.browser_model import COL_NUMBER, COL_REPORTS, COL_VERDICT
from flopshot.ui.radar_plot import radar_series

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

K = Qt.Key


@pytest.fixture(autouse=True)
def edit_command(monkeypatch: pytest.MonkeyPatch) -> None:
    """``EditRecordLabels`` comes with the m6-dataset branch: a stand-in until the merge."""
    if not hasattr(cmd, "EditRecordLabels"):
        monkeypatch.setattr(cmd, "EditRecordLabels", FakeEditRecordLabels, raising=False)


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[BrowserRig]:
    r = BrowserRig(tmp_path, make_data(tmp_path))
    yield r
    r.close()


def running_rig(tmp_path: Path, **proxy: Any) -> BrowserRig:
    """A browser while this app records the session OLD."""
    fake_proxy = FakeProxy(state="running", session=FakeSession(tmp_path / OLD), **proxy)
    return BrowserRig(tmp_path, make_data(tmp_path), fake_proxy)


# ----- sessions and records -------------------------------------------------------------------


def test_opens_with_the_newest_session(rig: BrowserRig) -> None:
    window = rig.window
    texts = [window.session_list.item(i).text() for i in range(window.session_list.count())]
    assert len(texts) == 2
    assert texts[0].startswith("wedges") and "3 records" in texts[0]
    assert window.selected_sessions == [rig.root / NEW]
    assert sorted(n for _s, n in rig.rows()) == [1, 2, 3]
    assert window.filters.count_label.text() == "3 of 3 records"
    assert window.detail.info.text() == "No record selected"


def test_the_index_works_only_in_worker_threads(rig: BrowserRig) -> None:
    rig.select(1)
    threads = rig.data.calls.threads()
    assert threads and all(t.startswith("browser-index") for t in threads)
    assert threading.main_thread().name not in threads


def test_several_sessions_at_once(rig: BrowserRig) -> None:
    rig.window.select_sessions([rig.root / OLD, rig.root / NEW])
    rig.wait()
    assert len(rig.rows()) == 9
    assert rig.data.calls.named("records")[-1] == ((rig.root / NEW, rig.root / OLD),) or set(
        rig.data.calls.named("records")[-1][0]
    ) == {rig.root / NEW, rig.root / OLD}
    assert rig.window.filters.count_label.text() == "9 of 9 records"


def test_find_a_session_by_name(rig: BrowserRig) -> None:
    rig.window.session_find.setText("driver")
    hidden = [rig.window.session_list.item(i).isHidden() for i in range(2)]
    assert hidden == [True, False]


def test_running_session_is_selected_and_marked(tmp_path: Path) -> None:
    data = make_data(tmp_path)
    other = data.add_session(tmp_path / "2026-12-19_080000_other", "other", "2026-12-19T13:00Z")
    data.sessions[other] = data.sessions[other].__class__(
        **{**data.sessions[other].__dict__, "is_running": True}
    )
    proxy = FakeProxy(state="running", session=FakeSession(tmp_path / OLD))
    r = BrowserRig(tmp_path, data, proxy)
    try:
        texts = [r.window.session_list.item(i).text() for i in range(3)]
        assert r.window.selected_sessions == [tmp_path / OLD]
        assert "[recording]" in texts[1] and "[in use]" in texts[2] and "[" not in texts[0]
        assert len(r.rows()) == 6
    finally:
        r.close()


def test_damaged_records_are_reported(tmp_path: Path) -> None:
    data = make_data(tmp_path)
    data.problems = ["0007_shot: bad JSON", "0008_shot: bad JSON"]
    r = BrowserRig(tmp_path, data)
    try:
        assert "2 damaged records" in r.window.message.text()
    finally:
        r.close()


# ----- filters --------------------------------------------------------------------------------


@pytest.fixture
def old(rig: BrowserRig) -> BrowserRig:
    rig.window.select_sessions([rig.root / OLD])
    rig.wait()
    return rig


def shown(rig: BrowserRig) -> list[int]:
    return sorted(n for _s, n in rig.rows())


def test_filter_values_come_from_the_records(old: BrowserRig) -> None:
    f = old.window.filters
    assert f.clubs.values() == ["7i", "DR", "PW"]
    assert f.balls.values() == ["normal", "radar"]
    assert f.players.values() == ["Jordan", "Pete"]
    assert f.failed.values() == ["flash_count", "frame_b", "radar_data"]


def test_verdict_filter(old: BrowserRig) -> None:
    f = old.window.filters
    f.verdict_boxes["fail"].setChecked(True)
    assert shown(old) == [2, 5]
    f.verdict_boxes["missed"].setChecked(True)  # OR inside a field
    assert shown(old) == [2, 3, 5]
    assert f.count_label.text() == "3 of 6 records"


def test_label_filters_are_and_between_fields(old: BrowserRig) -> None:
    f = old.window.filters
    f.clubs.set_checked({"DR", "7i"})
    assert shown(old) == [1, 2, 3, 4, 5]
    f.players.set_checked({"Pete"})
    assert shown(old) == [2]
    f.clear()
    f.balls.set_checked({"radar"})
    assert shown(old) == [5]


def test_report_and_check_filters(old: BrowserRig) -> None:
    f = old.window.filters
    f.false_trigger.setCurrentIndex(1)  # Yes
    assert shown(old) == [4]
    f.false_trigger.setCurrentIndex(2)  # No
    assert shown(old) == [1, 2, 3, 5, 6]
    f.false_trigger.setCurrentIndex(0)
    f.bad_capture.setCurrentIndex(1)
    assert shown(old) == [5]
    f.bad_capture.setCurrentIndex(0)
    f.failed.set_checked({"frame_b", "flash_count"})
    assert shown(old) == [2, 5]


def test_note_text_and_date_filters(rig: BrowserRig) -> None:
    rig.window.select_sessions([rig.root / OLD, rig.root / NEW])
    rig.wait()
    f = rig.window.filters
    f.text.setText("SWING")
    assert shown(rig) == [4]
    f.text.clear()
    day = date(2026, 12, 22)
    f.date_from.setDate(day)
    f.from_box.setChecked(True)
    assert [r.number for r in rig.window.model.records] == [3]
    fields = f.filter_fields()
    assert fields == {"date_from": day}
    flt = rig.window.current_filter()
    assert flt.sessions == {rig.root / OLD, rig.root / NEW} and flt.date_from == day


def test_clear_button_shows_all_records(old: BrowserRig) -> None:
    f = old.window.filters
    f.verdict_boxes["pass"].setChecked(True)
    f.text.setText("x")
    assert shown(old) == []
    assert not old.window.export_button.isEnabled()
    f.clear_button.click()
    assert shown(old) == [1, 2, 3, 4, 5, 6]
    assert f.filter_fields() == {}
    assert old.window.export_button.isEnabled()


def test_filter_description(old: BrowserRig) -> None:
    f = old.window.filters
    f.verdict_boxes["fail"].setChecked(True)
    f.clubs.set_checked({"DR"})
    f.bad_capture.setCurrentIndex(2)
    text = old.window.filter_description()
    assert text == "Sessions (1): driver-tests; verdict: fail; club: DR; bad capture: no"


# ----- table ----------------------------------------------------------------------------------


def test_table_texts_and_verdict_colours(old: BrowserRig) -> None:
    model = old.window.model
    model.sort(COL_NUMBER, Qt.SortOrder.AscendingOrder)
    row = [model.index(1, c).data() for c in range(model.columnCount())]
    assert row[:4] == ["driver-tests", "0002", row[2], "FAIL"]
    assert row[5:11] == ["DR", "normal", "Pete", "", "", "no frame B"]
    colours = [model.index(r, COL_VERDICT).data(Qt.ItemDataRole.BackgroundRole) for r in (0, 1, 2)]
    assert [c.color().name() for c in colours] == ["#1e9e48", "#d0312d", "#e67e22"]
    assert model.index(2, COL_VERDICT).data() == "MISSED"
    assert model.index(3, COL_REPORTS).data() == "false trigger"
    assert model.index(4, COL_REPORTS).data() == "bad capture"


def test_sorting_keeps_the_selection(old: BrowserRig) -> None:
    window = old.window
    header = window.table.horizontalHeader()
    window.table.sortByColumn(COL_NUMBER, Qt.SortOrder.AscendingOrder)
    assert [r.number for r in window.model.records] == [1, 2, 3, 4, 5, 6]
    old.select(2, 5)
    window.table.sortByColumn(COL_NUMBER, Qt.SortOrder.DescendingOrder)
    assert [r.number for r in window.model.records] == [6, 5, 4, 3, 2, 1]
    assert sorted(r.number for r in window.selected_records()) == [2, 5]
    window.table.sortByColumn(COL_VERDICT, Qt.SortOrder.AscendingOrder)
    assert [r.number for r in window.model.records][:2] == [2, 5]  # FAIL < MISSED < PASS
    assert header.sortIndicatorSection() == COL_VERDICT


def test_filter_keeps_the_selection(old: BrowserRig) -> None:
    old.select(2, 4)
    old.window.filters.verdict_boxes["fail"].setChecked(True)
    assert [r.number for r in old.window.selected_records()] == [2]


# ----- detail ---------------------------------------------------------------------------------


def test_one_record_shows_images_checks_and_radar_from_the_disk(old: BrowserRig) -> None:
    old.select(1)
    detail = old.window.detail
    assert detail.badge.text() == "PASS"
    assert "#0001" in detail.info.text() and "driver-tests" in detail.info.text()
    assert "Club DR" in detail.labels.text() and "flushed it" in detail.labels.text()
    assert all(view.has_image for view in detail.image_pair.views.values())
    names = [name for _s, name, _b in detail.checks_list.rows()]
    assert "frame_a" in names and "radar_data" in names
    assert detail.radar_plot.series is not None and detail.radar_plot.series.has_radar


def test_a_missed_record_shows_its_radar_and_status(
    old: BrowserRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    folders: list[Path] = []

    def read(folder: Path) -> Detail:
        folders.append(folder)
        assert threading.current_thread() is not threading.main_thread()
        return Detail(fake.make_missed_record(3, status="incomplete"))

    monkeypatch.setattr(bw, "read_detail", read)
    old.select(3)
    detail = old.window.detail
    assert detail.badge.text() == "MISSED"
    assert folders == [old.root / OLD / "records" / "0003_missed"]
    assert not any(view.has_image for view in detail.image_pair.views.values())
    assert detail.checks_list.rows()[0][1] == "Missed-shot record: status incomplete"
    assert detail.radar_plot.series is not None


def written(tmp_path: Path, kind: str, **radar: Any) -> Path:
    """The folder of one record that the storage wrote. ``radar``: changed fields of its radar."""
    session = Session.create(tmp_path, "plot", computer="PC")
    number = session.allocate_record(kind)
    record = missed_record(number) if kind == "missed" else shot_record(number)
    for name, value in radar.items():
        setattr(record.radar, name, value)
    result = StorageWriter(session.folder, session.events).write_now(record)
    session.close()
    assert result.path is not None
    return result.path


@pytest.mark.parametrize("kind", ["shot", "missed"])
def test_the_radar_plot_tells_that_radar_npy_is_missing(tmp_path: Path, kind: str) -> None:
    # Issue #244: the text was "No radar data (status ok).".
    folder = written(tmp_path, kind)
    whole = radar_series(read_record(folder))
    assert whole.has_radar and whole.text == ""
    (folder / "radar.npy").unlink()
    series = radar_series(read_record(folder))
    assert not series.has_radar
    assert series.text == "radar.npy is missing."


def test_the_radar_plot_tells_that_detector_npy_is_missing(tmp_path: Path) -> None:
    # Issue #244: there was no text.
    folder = written(tmp_path, "missed")
    assert radar_series(read_record(folder)).det is not None
    (folder / "detector.npy").unlink()
    series = radar_series(read_record(folder))
    assert series.has_radar and series.det is None
    assert series.text == "detector.npy is missing."
    (folder / "radar.npy").unlink()
    series = radar_series(read_record(folder))
    assert series.text == "radar.npy is missing. detector.npy is missing."


@pytest.mark.parametrize("kind", ["shot", "missed"])
def test_a_record_with_no_radar_by_design_keeps_the_text_of_the_radar_plot(
    tmp_path: Path, kind: str
) -> None:
    folder = written(tmp_path, kind, status="none", samples=None)
    record = read_record(folder)
    assert record.radar.file is None and not (folder / "radar.npy").exists()
    assert radar_series(record).text == "No radar data (status none)."


def test_a_record_that_cannot_be_read_shows_the_error(old: BrowserRig) -> None:
    old.select(6)  # the fake folder is not on the disk
    detail = old.window.detail
    assert detail.badge.text() == "PASS"
    assert "cannot be read" in detail.radar_plot.title.text
    assert old.window.isVisible()


def test_several_records_selected(old: BrowserRig) -> None:
    old.select(2, 4)
    assert old.window.edit_panel.title.text().startswith("2 records selected")
    assert not old.window.edit_panel.note.isEnabled()
    assert not old.window.edit_panel.undo_button.isEnabled()
    assert old.window.edit_panel.mark_bad.isEnabled()


def test_only_the_newest_detail_request_is_shown(
    old: BrowserRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = threading.Event()

    def read(folder: Path) -> Detail:
        if folder.name.startswith("0002"):
            gate.wait(5.0)  # the first request is slow
        return Detail(fake.make_shot_record(int(folder.name[:4])))

    monkeypatch.setattr(bw, "read_detail", read)
    old.window.select_rows([old.window.model.row_of((str(old.root / OLD), 2, "shot"))])
    process_events()
    old.window.select_rows([old.window.model.row_of((str(old.root / OLD), 4, "shot"))])
    gate.set()
    old.wait()
    assert "#0004" in old.window.detail.info.text()
    assert old.window.detail.badge.text() == "PASS"


# ----- edits ----------------------------------------------------------------------------------


def labels_of(rig: BrowserRig, number: int, kind: str = "shot") -> Labels:
    return rig.data.labels[(rig.root / OLD, number, kind)]


def test_club_choice_edits_one_record(old: BrowserRig) -> None:
    old.select(2)
    panel = old.window.edit_panel
    panel.club.textActivated.emit("PW")
    old.wait()
    ((records, edit),) = old.data.calls.named("apply")
    assert [r.number for r in records] == [2]
    assert (edit.field, edit.value) == ("club", "PW")
    assert labels_of(old, 2).club == "PW"
    assert old.questions == []  # one record: no question
    assert [r.club for r in old.window.selected_records()] == ["PW"]  # read again
    assert "club = PW" in old.window.message.text()
    refreshed = old.data.calls.named("refresh")
    assert (old.root / OLD,) in refreshed


def test_text_fields_reports_and_undo(old: BrowserRig) -> None:
    old.select(4)
    panel = old.window.edit_panel
    assert panel.false_trigger.isChecked() and panel.note.text() == "practice swing"
    panel.player.lineEdit().setText("Sam")
    QTest.keyClick(panel.player.lineEdit(), K.Key_Return)
    old.wait()
    panel.note.setText("thin")
    panel.save_note.click()
    old.wait()
    panel.false_trigger.click()
    old.wait()
    panel.ball.textActivated.emit("-")
    old.wait()
    edits = [(e.field, e.value) for _r, e in old.data.calls.named("apply")]
    assert edits == [
        ("player", "Sam"),
        ("note", "thin"),
        ("reports.false_trigger", False),
        ("ball", None),
    ]
    assert labels_of(old, 4).ball is None
    panel.undo_button.click()
    old.wait()
    ((record,),) = old.data.calls.named("undo")
    assert record.number == 4
    assert labels_of(old, 4).ball == "normal"


def test_the_same_value_is_not_written_again(old: BrowserRig) -> None:
    old.select(2)
    panel = old.window.edit_panel
    panel.club.textActivated.emit("DR")  # the record has DR
    panel.club.lineEdit().setText("DR")
    QTest.keyClick(panel.club.lineEdit(), K.Key_Return)
    old.wait()
    assert old.data.calls.named("apply") == []


def test_bulk_edit_and_mark_bad(old: BrowserRig) -> None:
    selected = old.select(1, 2, 6)
    panel = old.window.edit_panel
    assert panel.club.currentText() == ""  # the records have different clubs
    panel.club.textActivated.emit("3W")
    old.wait()
    assert old.questions == ["Set club = 3W for 3 records?"]
    ((records, edit),) = old.data.calls.named("apply")
    assert set(records) == set(selected) and edit.field == "club"
    assert {labels_of(old, n).club for n in (1, 2, 6)} == {"3W"}
    panel.mark_bad.click()
    old.wait()
    ((records, bad),) = old.data.calls.named("mark_bad")
    assert bad is True and {r.number for r in records} == {1, 2, 6}
    assert all(labels_of(old, n).bad_capture for n in (1, 2, 6))
    assert "Mark bad (3 records)" in old.window.message.text()


def test_bulk_edit_needs_yes(old: BrowserRig) -> None:
    old.select(1, 2)
    old.answer = False
    old.window.edit_panel.player.textActivated.emit("Pete")
    old.window.edit_panel.mark_good.click()
    old.wait()
    assert len(old.questions) == 2
    assert old.data.calls.named("apply") == [] and old.data.calls.named("mark_bad") == []


def test_a_session_in_use_by_another_app_gives_an_error(old: BrowserRig) -> None:
    old.data.locked.add(old.root / OLD)
    old.select(2)
    old.window.edit_panel.club.textActivated.emit("PW")
    old.wait()
    text = old.window.message.text()
    assert "not done" in text and "in use" in text and "Close that app" in text
    assert "ff5a52" in old.window.message.styleSheet()
    assert labels_of(old, 2).club == "DR"


def test_running_session_edits_go_through_the_core(tmp_path: Path) -> None:
    r = running_rig(tmp_path)
    try:
        r.select(2)
        r.window.edit_panel.club.textActivated.emit("PW")
        r.wait()
        (running,) = r.data.calls.named("Editor")[0]
        assert running.folder == tmp_path / OLD
        sent = [c for c in r.proxy.commands if isinstance(c, cmd.EditRecordLabels)]
        assert len(sent) == 1
        assert (sent[0].number, sent[0].kind, sent[0].labels.club) == (2, "shot", "PW")
        assert labels_of(r, 2).club == "DR"  # the browser did not write the record itself
        # Another session: written by the editor under the session lock (fake).
        r.window.select_sessions([tmp_path / NEW])
        r.wait()
        r.select(1)
        r.window.edit_panel.club.textActivated.emit("GW")
        r.wait()
        assert len([c for c in r.proxy.commands if isinstance(c, cmd.EditRecordLabels)]) == 1
        assert r.data.labels[(tmp_path / NEW, 1, "shot")].club == "GW"
    finally:
        r.close()


def test_a_running_edit_that_the_core_does_not_get_is_an_error(tmp_path: Path) -> None:
    r = running_rig(tmp_path, result=False)
    try:
        r.select(5)
        r.window.edit_panel.mark_good.click()
        r.wait()
        assert "#0005 was not sent" in r.window.message.text()
    finally:
        r.close()


# ----- the running session --------------------------------------------------------------------


def test_record_written_reads_the_running_session_again(tmp_path: Path) -> None:
    r = running_rig(tmp_path)
    try:
        r.data.calls.clear()
        r.data.add_record(tmp_path / OLD, 7, club="9i")
        r.proxy.events.record_written.emit(RecordWritten(1, 7, "shot", True, "written"))
        r.proxy.events.record_written.emit(RecordWritten(1, 7, "shot", True, "written"))
        r.window._refresh_timer.timeout.emit()  # the delay of the timer
        r.window._refresh_timer.stop()
        r.wait()
        assert r.data.calls.named("refresh") == [(tmp_path / OLD,)]
        assert 7 in [n for _s, n in r.rows()]
        assert "7 records" in r.window.session_list.item(1).text()
    finally:
        r.close()


def test_labels_changed_shows_the_new_labels_at_once(tmp_path: Path) -> None:
    r = running_rig(tmp_path)
    try:
        r.select(2)
        labels = Labels(club="5W", ball="radar", player="Pete", bad_capture=True, note="new")
        r.proxy.events.labels_changed.emit(LabelsChanged(1, 2, labels, False, ""))
        assert r.window._patch_timer.isActive()  # one update of the table for a burst
        r.window._patch_timer.timeout.emit()
        r.window._patch_timer.stop()
        process_events()
        (record,) = r.window.selected_records()
        assert (record.club, record.ball, record.bad_capture, record.note) == (
            "5W",
            "radar",
            True,
            "new",
        )
        assert r.window.edit_panel.club.currentText() == "5W"
        assert r.window._refresh_timer.isActive()
        # A change of another session of the same number does not change that row. The
        # new read of labels.json (still old) does not hide the announced labels.
        r.window.select_sessions([tmp_path / OLD, tmp_path / NEW])
        r.wait()
        assert [x.club for x in r.window.all_records if x.number == 2] == ["5W", "SW"]
    finally:
        r.close()


def test_the_start_and_the_end_of_a_session(rig: BrowserRig) -> None:
    rig.proxy.state, rig.proxy.session = "running", FakeSession(rig.root / OLD)
    rig.proxy.events.app_started.emit(object())
    rig.wait()
    assert "[recording]" in rig.window.session_list.item(1).text()
    assert rig.window.own_folder == rig.root / OLD
    rig.proxy.state, rig.proxy.session = "none", None
    rig.data.calls.clear()
    rig.proxy.events.app_ended.emit(object())
    rig.wait()
    assert rig.window.own_folder is None
    assert "[recording]" not in rig.window.session_list.item(1).text()
    assert (rig.root / OLD,) in rig.data.calls.named("refresh")


# ----- keys -----------------------------------------------------------------------------------


def test_esc_sends_stop_and_the_window_stays_open(rig: BrowserRig) -> None:
    rig.select(1)
    QTest.keyClick(rig.window.table, K.Key_Escape)
    QTest.keyClick(rig.window.edit_panel.note, K.Key_Escape)
    QTest.keyClick(rig.window, K.Key_Escape)
    assert rig.proxy.commands == [cmd.Stop(), cmd.Stop(), cmd.Stop()]
    assert rig.window.isVisible()
    assert rig.window.message.text() == "Stop sent."


def test_main_window_keys_do_nothing_in_the_browser(rig: BrowserRig) -> None:
    rig.select(1)
    for key in (K.Key_R, K.Key_M, K.Key_F, K.Key_B, K.Key_L, K.Key_N, K.Key_1):
        QTest.keyClick(rig.window.table, key)
    QTest.keyClick(rig.window.table, K.Key_Z, Qt.KeyboardModifier.ControlModifier)
    QTest.keyClick(rig.window.table, K.Key_T, Qt.KeyboardModifier.ControlModifier)
    assert rig.proxy.commands == []


def test_esc_without_a_session(rig: BrowserRig) -> None:
    rig.proxy.result = False
    QTest.keyClick(rig.window.table, K.Key_Escape)
    assert rig.window.message.text() == "No session: the app cannot send stop."


def test_close_disconnects_the_events(rig: BrowserRig) -> None:
    window = rig.window
    window.close()
    process_events()
    assert window.closed
    rig.proxy.events.record_written.emit(RecordWritten(1, 1, "shot", True, ""))  # no error
