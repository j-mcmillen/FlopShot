"""The history table of the play screen (issue #576; design 10.1): each kind of row, the reports and
the send state, the record that the window shows, the click, and the focus. Offscreen Qt."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QHeaderView, QScrollBar, QWidget
from test_ui_main_window import SCREEN_HEIGHT, SCREEN_WIDTH
from test_ui_shot_panel import (
    app_style,  # noqa: F401 (a fixture)
    not_written,
    shot,
    shot_record,
    start_live,
    value,
    written,
)
from ui_rig import UiRig, process_events

from flopshot.core import outputs as out
from flopshot.output.sendstate import RecordSend, RecordSendState
from flopshot.storage.model import Labels
from flopshot.ui import fake
from flopshot.ui.history import HISTORY_LENGTH
from flopshot.ui.keys import Action
from flopshot.ui.shot_history import (
    COLUMNS,
    FAIL_ROW,
    FIRST_VALUE,
    MISSED_ROW,
    RESULT,
    SHOWN_ROW,
    HistoryTable,
)
from flopshot.ui.shot_panel import ESTIMATED_COLOUR

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        start_live(r)
        yield r


def failed(number: int, reason: str) -> out.AnalysisWritten:
    text = f"record {number} analysis (analysis.json): failed: {reason}"
    return written(number, {}, "failed", text=text)


def background(table: HistoryTable, row: int) -> str:
    return table.item(row, 0).background().color().name()


def sends(*items: RecordSend) -> out.OpenGolfSimStatus:
    return out.OpenGolfSimStatus(1, True, True, "127.0.0.1", 1, "connected", "", sends=items)


def test_an_empty_table_tells_that_there_is_no_record(rig: UiRig) -> None:
    table = rig.window.history
    assert table.row_texts() == [] and table.item(0, 0).text() == "No records yet"
    table.cellClicked.emit(0, 0)  # a click on this row does nothing
    assert rig.window.shown_number is None
    names = [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]
    assert tuple(names) == COLUMNS


def test_a_row_with_values(rig: UiRig) -> None:
    table = rig.window.history
    shot_record(rig, 42)
    row = table.row_texts()[0]
    assert (row[0], row[2], row[-1]) == ("#0042", "7i", "analysis...") and len(row) == 4
    rig.emit(written(42))
    row = table.row_texts()[0]
    assert row[3:] == ("125.3 mph", "17.8", "1.6 L", "7100 rpm", "ok")
    assert row[1].count(":") == 2
    # An estimated value: another colour and italic letters. The tooltip has the words.
    launch, direction = table.item(0, 4), table.item(0, 5)
    assert not launch.font().italic() and direction.font().italic()
    assert direction.foreground().color().name() == ESTIMATED_COLOUR
    assert "Horizontal launch angle: 1.6° L, estimated" in direction.toolTip()
    rig.emit(written(42, shot(spin_rate_rpm=value(None, "none")), "partial"))
    assert table.row_texts()[0][-2:] == ("-", "partial")


def test_the_rows_without_values_use_the_columns_of_the_values(rig: UiRig) -> None:
    table = rig.window.history
    events: list[tuple[int, dict[str, Any], Any]] = [
        (1, {}, failed(1, "no ball image")),
        (2, {"verdict": "fail"}, failed(2, "no picture of camera B")),
        (3, {}, not_written(3, "disk full")),
        (4, {"verdict": "fail"}, written(4)),  # a failed check, but with values
    ]
    for number, options, event in events:
        shot_record(rig, number, **options)
        rig.emit(event)
    rig.emit(fake.completed(fake.make_missed_record(5)))
    rig.emit(fake.completed(fake.make_missed_record(6, status="incomplete")))
    assert table.results() == [
        "MISSED (incomplete)",
        "MISSED",
        "FAIL: no frame B",
        "NO RESULT: disk full",
        "FAIL: no frame B, NO RESULT: no picture of camera B",
        "NO RESULT: no ball image",
    ]
    for row in range(6):
        across = row != 2
        assert table.columnSpan(row, FIRST_VALUE) == (len(COLUMNS) - FIRST_VALUE if across else 1)
    assert table.item(2, 3).text() == "125.3 mph"
    # The words tell the kind of the row, and its background too.
    assert background(table, 0) == SHOWN_ROW
    assert background(table, 1) == MISSED_ROW
    assert [background(table, row) for row in (2, 3, 4, 5)] == [FAIL_ROW] * 4
    # The complete reason is in the tooltip.
    assert "no picture of camera B" in table.item(4, FIRST_VALUE).toolTip()
    assert "Failed: frame_b" in table.item(4, FIRST_VALUE).toolTip()


def test_the_live_analysis_is_off(tmp_path: Path) -> None:
    with UiRig(tmp_path) as rig:
        rig.start()
        shot_record(rig, 1)
        assert rig.window.history.results() == ["PASS, the live analysis is off"]
        assert background(rig.window.history, 0) == SHOWN_ROW


def test_the_reports_and_the_send_state(rig: UiRig) -> None:
    table = rig.window.history
    for number in (1, 2, 3):
        shot_record(rig, number)
        rig.emit(written(number))
    rig.emit(
        sends(
            RecordSend(1, RecordSendState.SENT, answer="ok"),
            RecordSend(2, RecordSendState.NOT_SENT, reason="no spin"),
            RecordSend(3, RecordSendState.PENDING),
        )
    )
    assert table.results() == ["ok", "ok, no OGS", "ok, sent to OpenGolfSim"]
    assert "OpenGolfSim: not sent: no spin" in table.item(1, RESULT).toolTip()
    labels = Labels(club="PW", ball="normal", bad_capture=True, false_trigger=True, note="thin")
    rig.emit(out.LabelsChanged(1, 2, labels, True, ""))
    assert table.row_texts()[1][2] == "PW" and table.results()[1] == "ok, FT, BAD, no OGS, *"
    assert "Note: thin" in table.item(1, RESULT).toolTip()


def test_a_click_shows_the_record(rig: UiRig) -> None:
    table = rig.window.history
    for number in range(1, 4):
        shot_record(rig, number)
    assert background(table, 0) == SHOWN_ROW and table.item(0, 0).font().bold()
    got: list[int] = []
    table.selected.connect(got.append)
    place = table.visualItemRect(table.item(1, 2)).center()
    rig.clear_sent()
    QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=place)
    assert got == [2] and rig.window.shown_number == 2
    assert background(table, 1) == SHOWN_ROW and background(table, 0) != SHOWN_ROW
    assert table.item(1, 0).font().bold() and not table.item(0, 0).font().bold()
    # A click sends nothing, and the keys change the last record, not the shown one.
    assert rig.sent() == []
    rig.emit(out.LabelsChanged(1, 2, Labels(note="old"), False, ""))
    rig.emit(out.LabelsChanged(1, 3, Labels(note="last"), False, ""))
    rig.window.on_button(Action.NOTE)
    assert rig.window.labels_bar.note_edit.text() == "last"


def test_the_table_does_not_take_the_focus(rig: UiRig) -> None:
    window, table = rig.window, rig.window.history
    for number in range(1, HISTORY_LENGTH + 1):
        shot_record(rig, number)
    for widget in (table, *table.findChildren(QWidget)):
        if isinstance(widget, QScrollBar | QHeaderView) or widget is table.viewport():
            continue
        assert widget.focusPolicy() is Qt.FocusPolicy.NoFocus, widget
    window.centralWidget().setFocus()
    place = table.visualItemRect(table.item(1, 0)).center()
    QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=place)
    QTest.mouseClick(table.verticalScrollBar(), Qt.MouseButton.LeftButton)
    assert QApplication.focusWidget() is window.centralWidget()
    rig.clear_sent()
    QTest.keyClick(window.centralWidget(), Qt.Key.Key_F)
    QTest.keyClick(window.centralWidget(), Qt.Key.Key_Escape)
    assert rig.sent() == ["UserActivity", "ToggleReport", "Stop"]


def test_the_rows_that_show(app_style: None, tmp_path: Path) -> None:  # noqa: F811
    """8 rows at 1080 px, 4 rows at 768 px, 3 rows without the height of a task bar. The others:
    with the scroll bar. A new record moves the table to its first row."""
    with UiRig(tmp_path) as rig:
        start_live(rig)
        table = rig.window.history
        for number in range(1, HISTORY_LENGTH + 1):
            shot_record(rig, number)
            rig.emit(written(number))
        for size, rows in (((1920, 1080), 8), ((1366, 768), 4), ((SCREEN_WIDTH, SCREEN_HEIGHT), 3)):
            rig.window.resize(*size)
            process_events()
            assert (rig.window.width(), rig.window.height()) == size
            assert table.rows_visible() >= rows, (size, table.rows_visible())
            assert table.verticalScrollBar().isVisible() == (table.rows_visible() < HISTORY_LENGTH)
            # No empty part and no part of a row at the bottom.
            assert table.viewport().height() % table._row_height() == 0
            columns = sum(table.columnWidth(c) for c in range(table.columnCount()))
            assert columns == table.viewport().width()
        table.scrollToBottom()
        assert table.verticalScrollBar().value() > 0
        shot_record(rig, HISTORY_LENGTH + 1)
        assert table.verticalScrollBar().value() == 0
        assert table.row_texts()[0][0] == f"#{HISTORY_LENGTH + 1:04d}"
