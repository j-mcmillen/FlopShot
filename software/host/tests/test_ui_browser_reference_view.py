"""The reference data in the shot browser (issue #144): the column of the records table, the
filters, the comparison with the shot data, and Esc with the new widgets. Qt runs offscreen. The
values are made for the tests. They are not from a device."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from browser_rig import FakeProxy
from core_rig import Rig
from dataset_rig import add_analysis, add_missed, add_reference, add_shot, make_session
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from test_ui_browser_reference import BrowserCase, CoreProxy
from ui_rig import process_events

from flopshot.core import commands as cmd
from flopshot.storage import reference as ref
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


def test_the_window_fits_with_the_table(case: BrowserCase) -> None:
    case.select(1)
    window = case.window
    pages = {
        "window": window,
        "tabs": window.tabs,
        "detail": window.detail,
        "side tabs": window.side_tabs,
        "label editor": window.edit_panel,
        "reference": case.panel,
        "labels": window.label_panel,
        "left": window.filters.footer.parentWidget(),
        "table": window.table,
    }
    least = {name: w.minimumSizeHint().toTuple() for name, w in pages.items()}
    sizes = [window.size().toTuple(), window.minimumSize().toTuple()]
    window.resize(1366, 740)
    sizes.append(window.size().toTuple())
    process_events()
    sizes.append(window.size().toTuple())
    style_name = window.style().name()
    window.setMinimumSize(0, 0)
    case.panel.compare.hide()
    case.panel.origin.hide()
    process_events()
    without = [window.minimumSizeHint().toTuple(), case.panel.minimumSizeHint().toTuple()]
    print(f"{style_name} {sizes} {least} without the table {without}")
    assert sizes[-1][1] <= 740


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
