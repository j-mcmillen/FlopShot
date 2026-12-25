"""The reference data in the shot browser (issue #144): the column of the records table, the
filters, the comparison with the shot data, and Esc with the new widgets. Qt runs offscreen. The
values are made for the tests. They are not from a device."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from browser_rig import FakeProxy
from core_rig import Rig
from dataset_rig import (
    add_analysis,
    add_missed,
    add_reference,
    add_shot,
    make_session,
    write_json,
)
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from test_ui_browser_reference import BrowserCase, CoreProxy
from test_ui_main_window import NO_FONTS_CONF
from ui_rig import process_events, qapp

from flopshot.core import commands as cmd
from flopshot.dataset.reference_edit import CONFLICT_TEXT
from flopshot.storage import reference as ref
from flopshot.storage.lock import SessionLock
from flopshot.ui import style
from flopshot.ui.browser_model import COL_REFERENCE, cell_text

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")


@pytest.fixture
def session(tmp_path: Path) -> Path:
    """1 values and an analysis result, 2 a missed shot with "no reading", 3 no file, 4 a bad
    file, 5 values of an import."""
    folder = make_session(tmp_path)
    first = add_shot(folder, 1, club="DR")
    add_analysis(first)  # ball speed 52.3 m/s measured, HLA -1.6 deg estimated, no spin axis
    add_reference(first, ball_speed=115, launch_direction=(1.0, "R"), spin_axis=4, carry=150)
    add_reference(add_missed(folder, 2), reading=ref.NO_READING)
    add_shot(folder, 3)
    (add_shot(folder, 4) / "reference.json").write_text("{", "utf-8")
    add_reference(add_shot(folder, 5), source="import", apex=20)
    return folder


@pytest.fixture
def case(session: Path) -> Iterator[BrowserCase]:
    case = BrowserCase(session.parent, FakeProxy())
    yield case
    case.close()


def shown(case: BrowserCase) -> list[int]:
    return sorted(r.number for r in case.window.model.records)


def compare(case: BrowserCase) -> list[list[str]]:
    table = case.panel.compare
    return [
        [table.item(r, c).text() for c in range(table.columnCount())]
        for r in range(table.rowCount())
    ]


def test_the_column_of_the_records_table(case: BrowserCase) -> None:
    model = case.window.model
    texts = {r.number: cell_text(r, COL_REFERENCE) for r in model.records}
    assert texts == {1: "values", 2: "no reading", 3: "", 4: "file error", 5: "values"}
    tips = {
        r.number: model.index(row, COL_REFERENCE).data(Qt.ItemDataRole.ToolTipRole)
        for row, r in enumerate(model.records)
    }
    assert "ball speed 115 mph" in tips[1] and tips[3] is None
    assert "reference.json" in tips[4]


def test_the_comparison_of_the_selected_record(case: BrowserCase) -> None:
    case.select(1)
    assert compare(case) == [
        ["Ball", "115 mph", "meas.", "117.0 mph", "+2.0 mph"],
        ["Dir", "1° R", "meas.", "1.6° L", "-2.6°"],
        ["Axis", "4°", "meas.", "-", "-"],
        ["Carry", "150 yd", "calc.", "", ""],
    ]
    table = case.panel.compare
    assert "FlopShot minus reference: +2.0 mph (+0.9 m/s)" in table.item(0, 0).toolTip()
    assert "more to the left" in table.item(1, 0).toolTip()
    # The HLA is estimated: its difference does not count, thus it is grey.
    assert table.item(1, 4).foreground().color().name() == style.MUTED.lower()
    assert table.item(0, 4).foreground().style() == Qt.BrushStyle.NoBrush
    assert case.panel.origin.text() == "manual, Rapsodo MLM2PRO, ball rpt"
    case.select(2)
    assert compare(case) == [] and case.panel.reading.text() == "no reading"
    case.select(1, 2)
    assert compare(case) == [] and case.panel.origin.text() == ""


def test_a_new_analysis_result_shows_in_the_comparison(case: BrowserCase, session: Path) -> None:
    case.select(5)
    add_reference(session / "records" / "0005_shot", ball_speed=115)
    case.panel.read_again()
    case.wait()
    assert compare(case) == [["Ball", "115 mph", "meas.", "-", "-"]]
    add_analysis(session / "records" / "0005_shot")
    case.window.read_again()
    case.wait()
    assert compare(case)[0][3:] == ["117.0 mph", "+2.0 mph"]


def test_a_refresh_of_the_index_reads_the_shot_data_of_the_report(
    case: BrowserCase, session: Path
) -> None:
    """After a new analysis result of the running session, the window reads only the index."""
    case.select(3)
    record = session / "records" / "0003_shot"
    add_reference(record, ball_speed=115)
    case.panel.read_again()
    case.wait()
    case.type_text("ball_speed", "99")
    add_analysis(record)
    case.window.load_sessions([session])
    case.window.load_records()
    case.wait()
    assert compare(case)[0][3:] == ["117.0 mph", "+2.0 mph"]
    assert case.panel.fields.edits["ball_speed"].text() == "99"  # the typed text stays


def test_a_result_that_the_report_refuses_does_not_count(case: BrowserCase, session: Path) -> None:
    """The check of the index is lighter than the check of the report: the record tab shows the
    shot data, but the comparison gives the answer of the report."""
    path = session / "records" / "0001_shot" / "analysis.json"
    good = json.loads(path.read_text("utf-8"))
    case.select(1)
    assert "The report: counts in the statistics." in case.panel.compare.item(0, 0).toolTip()
    bad = json.loads(path.read_text("utf-8"))
    bad["quality"]["flags"] = [{"name": 5}]
    write_json(path, bad)
    case.window.read_again()
    case.wait()
    assert case.panel.summary.shot_data.value("ball_speed_mps").has_value  # the index
    assert compare(case)[0] == ["Ball", "115 mph", "meas.", "-", "-"]
    tip = case.panel.compare.item(0, 0).toolTip()
    assert "counts in the statistics" not in tip and "does not agree with the format" in tip
    # Also when the record is selected for the first time.
    case.select(3)
    case.select(1)
    assert compare(case)[0][3:] == ["-", "-"]
    write_json(path, good)
    case.window.read_again()
    case.wait()
    assert compare(case)[0][3:] == ["117.0 mph", "+2.0 mph"]


def test_a_record_with_a_report_does_not_count(case: BrowserCase, session: Path) -> None:
    path = session / "records" / "0001_shot" / "labels.json"
    labels = json.loads(path.read_text("utf-8"))
    case.select(1)
    assert case.panel.compare.item(0, 4).foreground().style() == Qt.BrushStyle.NoBrush
    for report in ("false_trigger", "bad_capture"):
        reports = {"false_trigger": False, "bad_capture": False, report: True}
        write_json(path, {**labels, "reports": reports})
        case.window.read_again()
        case.wait()
        item = case.panel.compare.item(0, 4)
        assert item.text() == "+2.0 mph"
        assert item.foreground().color().name() == style.MUTED.lower()
        assert "The report: does not count: the record has a report" in item.toolTip()


# ---------------------------------------------------------------- the end of a write


def table_text(case: BrowserCase, number: int) -> str:
    return next(
        cell_text(r, COL_REFERENCE) for r in case.window.model.records if r.number == number
    )


def test_a_conflict_reads_the_session_again(case: BrowserCase, session: Path) -> None:
    """The write has an error, because a different program changed the file: the table and the
    filters must show the new data."""
    case.select(3)
    case.type_text("ball_speed", "115")
    add_reference(session / "records" / "0003_shot", reading=ref.NO_READING)
    assert table_text(case, 3) == ""
    case.press("ball_speed", Qt.Key.Key_Return)
    assert case.window.message.text() == CONFLICT_TEXT.format(number=3)
    assert table_text(case, 3) == "no reading"


def test_a_refused_write_reads_the_session_again_and_keeps_the_text(
    case: BrowserCase, session: Path
) -> None:
    """Another app has the session open and wrote a different record."""
    case.select(3)
    lock = SessionLock.acquire(session)
    try:
        case.type_text("ball_speed", "115")
        (session / "records" / "0004_shot" / "reference.json").unlink()
        assert table_text(case, 4) == "file error"
        case.press("ball_speed", Qt.Key.Key_Return)
    finally:
        lock.release()
    assert "The reference data was not changed" in case.window.message.text()
    assert table_text(case, 4) == ""
    assert case.panel.fields.edits["ball_speed"].text() == "115"


def test_a_write_that_ends_after_another_record_was_selected(
    case: BrowserCase, session: Path
) -> None:
    """The table shows the change of record 3, and the text of record 5 stays."""
    case.select(3)
    case.type_text("ball_speed", "115")
    wait = threading.Event()
    case.window.runner.submit("detail", lambda: wait.wait(20.0))
    try:
        QTest.keyClick(case.panel.fields.edits["ball_speed"], Qt.Key.Key_Return)
        assert case.panel.busy
        rows = [i for i, r in enumerate(case.window.model.records) if r.number == 5]
        case.window.select_rows(rows)
        process_events()
        assert case.panel.summary.number == 5 and table_text(case, 3) == ""
    finally:
        wait.set()
    case.wait()
    assert table_text(case, 3) == "values" and not case.panel.busy
    assert case.window.message.text().startswith("#0003: saved.")
    # The editor has the data of record 5. A text that the user types stays when the window
    # reads the session again.
    assert case.panel.title.text().endswith("#0005")
    assert case.panel.reading.text() == "apex 20 yd"
    assert case.panel.fields.edits["ball_speed"].text() == ""
    case.type_text("ball_speed", "99")
    case.panel.changed.emit(session, "#0003: saved.", False)
    case.wait()
    assert case.panel.fields.edits["ball_speed"].text() == "99"
    assert not (session / "records" / "0005_shot" / "reference.json").read_text().count("ball_s")


def test_the_filters_alone_and_together(case: BrowserCase) -> None:
    filters = case.window.filters
    filters.has_reference.setCurrentText("Yes")
    assert shown(case) == [1, 2, 5]
    filters.no_reading.setCurrentText("No")
    assert shown(case) == [1, 5]
    filters.reference_sources.set_checked({"import"})
    assert shown(case) == [5]
    description = case.window.filter_description()
    assert "reference data: yes; no reading: no" in description
    assert "reference source: import" in description
    filters.clubs.set_checked({"DR"})
    assert shown(case) == []
    filters.clear_button.click()
    assert shown(case) == [1, 2, 3, 4, 5] and filters.filter_fields() == {}
    filters.has_reference.setCurrentText("No")
    assert shown(case) == [3, 4]
    filters.clear()
    filters.no_reading.setCurrentText("Yes")
    filters.verdict_boxes["missed"].setChecked(True)
    assert shown(case) == [2]
    assert set(filters.reference_sources.values()) == {"manual", "import", "live"}


def test_an_edit_changes_the_table_and_the_filter(case: BrowserCase) -> None:
    case.window.filters.has_reference.setCurrentText("No")
    case.select(3)
    case.panel.no_reading_button.click()
    case.wait()
    assert shown(case) == [4]  # the record has reference data now: it left the table
    assert case.window.message.text() == "#0003: no reading."
    case.window.filters.clear()
    record = next(r for r in case.window.model.records if r.number == 3)
    assert cell_text(record, COL_REFERENCE) == "no reading"


def test_esc_with_the_focus_in_a_new_widget_sends_only_stop(case: BrowserCase) -> None:
    case.select(1)
    filters = case.window.filters
    for widget in (filters.has_reference, filters.no_reading, filters.reference_sources):
        widget.setFocus()
        case.proxy.commands.clear()
        QTest.keyClick(widget, Qt.Key.Key_Escape)
        assert case.proxy.commands == [cmd.Stop()] and case.window.isVisible()
    # A click on the comparison table takes no focus from a field: Esc is Stop and nothing else.
    field = case.panel.fields.edits["ball_speed"]
    field.setFocus()
    case.proxy.commands.clear()
    QTest.mouseClick(case.panel.compare.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(10, 10))
    assert case.panel.compare.focusPolicy() == Qt.FocusPolicy.NoFocus and field.hasFocus()
    for widget in (field, case.panel.compare):
        case.proxy.commands.clear()
        QTest.keyClick(widget, Qt.Key.Key_Escape)
        assert case.proxy.commands == [cmd.Stop()]


@pytest.fixture
def app_style() -> Iterator[None]:
    """The style and the font of the app (it is larger than the default font of a test)."""
    app = qapp()
    old_palette, old_font = app.palette(), app.font()
    style.apply_dark_style(app)
    yield
    app.setPalette(old_palette)
    app.setFont(old_font)


def test_the_new_widgets_do_not_make_the_window_larger(app_style: None, case: BrowserCase) -> None:
    """With the style of the app, the least height of the browser is more than the height of a
    768 pixel screen, because of the tab "Labels" (also before issue #144). Thus the test examines
    the parts of issue #144: the record tab fits, and the table does not change the window."""
    case.select(1)
    window, panel = case.window, case.panel
    height, width = window.minimumSizeHint().height(), window.minimumSizeHint().width()
    window.resize(width, height)
    process_events()
    assert panel.compare.height() >= 72  # it shows at the least size of the window
    around = height - window.tabs.minimumSizeHint().height()  # the records table and the lines
    with_table = window.side_tabs.minimumSizeHint().height()
    assert around + with_table <= 740, (around, with_table)
    for widget in (panel.compare, panel.origin):
        widget.hide()
    process_events()
    assert window.side_tabs.minimumSizeHint().height() < with_table  # the test sees the table
    assert (window.minimumSizeHint().width(), window.minimumSizeHint().height()) == (width, height)
    # The rows of the filters are not wider than the rows that were there.
    filters = window.filters
    wide = filters.minimumSizeHint().width()
    for combo in (filters.has_reference, filters.no_reading, filters.reference_sources):
        filters.form.setRowVisible(combo, False)
    process_events()
    assert filters.minimumSizeHint().width() == wide


def test_the_new_widgets_without_fonts(tmp_path: Path) -> None:
    """The same in a process where each character is a box of 1 em, as on the Windows runner
    (``tests/fit_without_fonts.py`` tells the method)."""
    (tmp_path / "fonts").mkdir()
    conf = tmp_path / "fonts.conf"
    text = NO_FONTS_CONF.format(fonts=tmp_path / "fonts", cache=tmp_path / "cache")
    conf.write_text(text, encoding="utf-8", newline="\n")
    test = test_the_new_widgets_do_not_make_the_window_larger.__name__
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", f"{Path(__file__).resolve()}::{test}"],
        cwd=Path(__file__).resolve().parents[1],
        env={**os.environ, "FONTCONFIG_FILE": str(conf), "QT_QPA_PLATFORM": "offscreen"},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0 and "1 passed" in result.stdout, result.stdout + result.stderr


def test_a_change_of_the_running_session_changes_the_table(tmp_path: Path) -> None:
    rig = Rig(tmp_path)
    rig.ready()
    rig.frame("a", 5.035)
    rig.frame("b", 5.035)
    rig.feed(rig.lines(1, 5.0), at_s=5.2)
    rig.written()
    case = BrowserCase(tmp_path, CoreProxy(rig))
    try:
        assert [cell_text(r, COL_REFERENCE) for r in case.window.model.records] == [""]
        case.proxy.command(cmd.EnterReference(None))  # the reference panel of the main window
        QTest.qWait(600)  # the delay before the index reads the running session
        case.wait()
        assert [cell_text(r, COL_REFERENCE) for r in case.window.model.records] == ["no reading"]
    finally:
        case.close()
        rig.session.close()
