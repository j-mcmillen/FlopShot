"""The shot data row of the main window (issue #91; design 10.1): the values of the live
analysis with their marks, the states without values, the history, the session end, the size of
the window, and a played synthetic session through the real path. Offscreen Qt (ui_rig)."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QPoint, QSettings
from PySide6.QtWidgets import QApplication, QLabel
from test_core_safety import is_arm_command
from test_ui_main_window import SCREEN_HEIGHT, SCREEN_WIDTH, assert_fits_the_screen
from ui_rig import UiRig, font_boxes, process_events, qapp

from flopshot.core import outputs as out
from flopshot.core.analysis import LiveSummary
from flopshot.core.app import SessionParams
from flopshot.dataset.shotdata import (
    MAIN_WINDOW_KEYS,
    MPS_PER_MPH,
    no_shot_data,
    shot_data_from_result,
    shot_data_from_shot,
)
from flopshot.storage.reader import read_session
from flopshot.synth.cli import main as synth_main
from flopshot.ui import app as ui_app
from flopshot.ui import fake, style
from flopshot.ui.bridge import AppProxy
from flopshot.ui.fit import ELLIPSIS
from flopshot.ui.history import HISTORY_LENGTH
from flopshot.ui.main_window import MainWindow
from flopshot.ui.preferences import Preferences
from flopshot.ui.shot_data_row import (
    ANALYSIS_RUNS_TEXT,
    LIVE_OFF_TEXT,
    MISSED_TEXT,
    NO_RECORD_TEXT,
    NOT_WRITTEN_TEXT,
    PENDING,
    SESSION_ENDED_TEXT,
    ShotDataEntry,
    ShotDataRow,
    entry_of_event,
    event_reason,
    no_data_entry,
    row_widths,
)

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

NO_VALUES = dict.fromkeys(MAIN_WINDOW_KEYS, ("-", "", "", ""))


def value(
    number: float | None,
    status: str = "measured",
    confidence: float | None = 1.0,
    method: str | None = "stereo",
) -> dict[str, Any]:
    if status == "none":
        return {
            "value": None,
            "uncertainty": None,
            "status": "none",
            "confidence": None,
            "method": None,
        }
    return {
        "value": number,
        "uncertainty": 0.2,
        "status": status,
        "confidence": confidence,
        "method": method,
    }


def shot(**changes: dict[str, Any]) -> dict[str, Any]:
    """A ``shot`` object: two measured speeds, a measured VLA, an estimated HLA, an estimated
    spin rate with a low confidence, and no spin axis."""
    obj = {
        "ball_speed_mps": value(56.0),
        "vla_deg": value(17.8, confidence=0.9),
        "hla_deg": value(-1.6, "estimated", 0.87),
        "club_speed_mps": value(38.1),
        "spin_rate_rpm": value(7100, "estimated", 0.72, "model"),
        "spin_axis_deg": value(None, "none"),
    }
    obj.update(changes)
    return obj


def written(
    number: int,
    shot_obj: dict[str, Any] | None = None,
    result: str = "ok",
    *,
    cameras: tuple[str, ...] | None = ("a", "b"),
    calibration: str | None = None,
    text: str | None = None,
) -> out.AnalysisWritten:
    """The event of a result that is on the disk, as ``Core._on_analysis_written`` makes it."""
    obj = shot() if shot_obj is None else shot_obj
    line = text or f"record {number} analysis (analysis.json): {result}: values"
    return out.AnalysisWritten(
        0, number, True, result, "analysis.json", obj, calibration, 61, line, cameras
    )


def not_written(number: int, reason: str) -> out.AnalysisWritten:
    """The event of a record without a result, as ``Core._live_not_written`` makes it."""
    text = f"record {number}: {reason}"
    return out.AnalysisWritten(0, number, False, None, None, {}, None, None, text)


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r


def start_live(rig: UiRig, name: str = "test") -> None:
    """Start a session whose app tells that the live analysis is on."""
    rig.start(name)
    rig.fake_app.live_analysis = True  # type: ignore[attr-defined]


def shot_record(rig: UiRig, number: int, **kw: Any) -> None:
    rig.emit(fake.completed(fake.make_shot_record(number, **kw)))


# ---------------------------------------------------------------- the widget alone


def test_the_row_shows_each_value_with_its_unit_and_its_marks() -> None:
    qapp()
    row = ShotDataRow()
    assert list(row.tiles) == list(MAIN_WINDOW_KEYS)
    assert row.headline == NO_RECORD_TEXT and row.number is None and row.texts() == NO_VALUES
    data = shot_data_from_shot(shot(), "ok", cameras_used=["a", "b"])
    row.show_entry(42, ShotDataEntry(data, "nominal calibration, 61 ms"))
    assert row.number == 42 and not row.pending
    assert row.headline == row.headline_label.text() == "Shot data: ok"
    assert row.detail_label.text() == "#0042, nominal calibration, 61 ms"
    # A speed: miles per hour (large), then m/s (small). The files keep m/s.
    assert row.texts() == {
        "ball_speed_mps": (f"{56.0 / MPS_PER_MPH:.1f}", "mph", "56.0 m/s", "measured"),
        "vla_deg": ("17.8", "°", "", "measured"),
        "hla_deg": ("1.6 L", "°", "", "estimated"),
        "club_speed_mps": (f"{38.1 / MPS_PER_MPH:.1f}", "mph", "38.1 m/s", "measured"),
        "spin_rate_rpm": ("7100", "rpm", "", "estimated, low confidence"),
    }
    assert row.texts()["ball_speed_mps"][0] == "125.3"
    names = [tile.name_label.text() for tile in row.tiles.values()]
    assert names == ["BALL", "VLA", "HLA", "CLUB", "SPIN"]
    # The texts are the texts of the contract module (the shot browser shows the same).
    for key, tile in row.tiles.items():
        v = data.value(key)
        assert tile.texts() == (v.text, v.unit, v.second_text, ", ".join(v.marks))
        assert tile.toolTip().startswith(f"{v.info.label}: {v.line}")
    assert "method: model" in row.tiles["spin_rate_rpm"].toolTip()


def test_an_estimated_value_is_different_from_a_measured_value_in_text_and_style() -> None:
    """Owner decision 4: a text mark and a style difference, not a colour alone."""
    qapp()
    row = ShotDataRow()
    row.show_entry(1, ShotDataEntry(shot_data_from_shot(shot(), "ok")))
    measured, estimated = row.tiles["vla_deg"], row.tiles["hla_deg"]
    assert (measured.status, estimated.status) == ("measured", "estimated")
    assert measured.marks_label.text() == "measured"
    assert estimated.marks_label.text() == "estimated"
    # The style: the colour and italic letters.
    assert not measured.number_label.font().italic()
    assert estimated.number_label.font().italic()
    assert measured.number_label.font().bold() and estimated.number_label.font().bold()
    assert style.TEXT in measured.number_label.styleSheet()
    assert style.WARNING in estimated.number_label.styleSheet()
    assert measured.number_label.styleSheet() != estimated.number_label.styleSheet()
    assert measured.marks_label.styleSheet() != estimated.marks_label.styleSheet()
    # The numbers are large (readable from the mat).
    assert measured.number_label.font().pointSize() >= 20
    assert measured.number_label.font().pointSize() > 1.5 * measured.unit_label.font().pointSize()


def test_low_confidence_is_below_0_8_and_has_a_mark_and_a_border() -> None:
    """Owner decision 3."""
    qapp()
    row = ShotDataRow()
    obj = shot(
        ball_speed_mps=value(56.0, "measured", 0.79),
        vla_deg=value(17.8, "measured", 0.8),
        hla_deg=value(-1.6, "estimated", 0.5),
        club_speed_mps=value(38.1, "estimated", None),
    )
    row.show_entry(1, ShotDataEntry(shot_data_from_shot(obj, "partial")))
    marks = {key: tile.marks_label.text() for key, tile in row.tiles.items()}
    assert marks == {
        "ball_speed_mps": "measured, low confidence",
        "vla_deg": "measured",
        "hla_deg": "estimated, low confidence",
        "club_speed_mps": "estimated",  # no confidence: no mark
        "spin_rate_rpm": "estimated, low confidence",
    }
    low = {key for key, tile in row.tiles.items() if tile.low_confidence}
    assert low == {"ball_speed_mps", "hla_deg", "spin_rate_rpm"}
    for key, tile in row.tiles.items():
        assert ("dashed" in tile.styleSheet()) == (key in low)


def test_a_value_with_the_status_none_shows_a_dash() -> None:
    """Owner decision 4."""
    qapp()
    row = ShotDataRow()
    obj = shot(club_speed_mps=value(None, "none"), spin_rate_rpm={"status": "great", "value": 1})
    row.show_entry(1, ShotDataEntry(shot_data_from_shot(obj, "partial")))
    for key in ("club_speed_mps", "spin_rate_rpm"):
        tile = row.tiles[key]
        assert tile.texts() == ("-", "", "", "") and tile.status == "none"
        assert not tile.second_label.isVisibleTo(tile)
        assert not tile.number_label.font().italic() and not tile.low_confidence
    assert row.tiles["ball_speed_mps"].texts()[0] == "125.3"
    assert row.tiles_shown  # the result has other values: the tiles stay
    row.clear()
    assert row.texts() == NO_VALUES and row.headline == NO_RECORD_TEXT and row.number is None
    assert row.tiles_shown  # no record: the tiles show "-"


def test_a_result_from_one_camera_says_one_camera() -> None:
    """Owner decision 5: the statuses of the analysis are shown as they are, and the row tells
    "one camera"."""
    qapp()
    row = ShotDataRow()
    obj = shot(
        ball_speed_mps=value(56.0, "estimated", 0.5, "radius"),
        vla_deg=value(11.2, "estimated", 0.5, "radius"),
        hla_deg=value(0.6, "estimated", 0.4, "radius"),
    )
    row.show_entry(7, entry_of_event(written(7, obj, "partial", cameras=("b",))))
    assert row.headline == row.headline_label.text() == "Shot data: partial, one camera (b)"
    for key in ("ball_speed_mps", "vla_deg", "hla_deg"):
        assert row.tiles[key].marks_label.text() == "estimated, low confidence"
        assert row.tiles[key].status == "estimated"
    row.show_entry(8, entry_of_event(written(8)))
    assert row.headline == "Shot data: ok"


def test_the_entry_of_an_event() -> None:
    entry = entry_of_event(written(3, calibration="synthetic"))
    assert entry.data == shot_data_from_shot(
        shot(), "ok", cameras_used=("a", "b"), file="analysis.json"
    )
    assert entry.detail == "synthetic calibration, 61 ms" and not entry.pending
    assert entry_of_event(written(3)).detail == "nominal calibration, 61 ms"
    # An event of an older core (no field cameras_used) gives no "one camera".
    old = entry_of_event(written(3, cameras=None))
    assert old.data is not None and old.data.cameras_used is None and not old.data.one_camera
    assert PENDING.pending and PENDING.data is None


def test_the_reason_of_an_event_without_values_is_the_text_of_the_core() -> None:
    """The texts are the texts of ``Core._on_analysis_written`` and ``_live_not_written``."""
    summary = LiveSummary("failed", {}, "Camera A: no ball image. Camera B: no frame", 8, None)
    text = f"record 12 analysis (analysis.json): {summary.text()}"
    failed = written(12, {}, "failed", text=text)
    assert event_reason(failed) == "Camera A: no ball image. Camera B: no frame"
    entry = entry_of_event(failed)
    assert entry.data is not None and entry.data.result == "failed"
    assert entry.data.headline == "Shot data: failed: Camera A: no ball image. Camera B: no frame"
    none = not_written(12, "the live analysis result was not written: disk full")
    assert event_reason(none) == "the live analysis result was not written: disk full"
    assert entry_of_event(none).data == no_shot_data(
        "the live analysis result was not written: disk full"
    )
    odd = out.AnalysisWritten(0, 12, False, None, None, {}, None, None, "no number in the text")
    assert event_reason(odd) == "no number in the text"
    # A result word that the format does not have gives no values.
    bad = out.AnalysisWritten(
        0, 12, True, "great", "analysis.json", shot(), None, 1, "record 12: ?"
    )
    assert entry_of_event(bad).data == no_shot_data("?")


# ---------------------------------------------------------------- the main window


def test_the_row_is_below_the_verdict_bar(rig: UiRig) -> None:
    w = rig.window
    layout = w.centralWidget().layout()
    index = layout.indexOf(w.shot_data_row)
    assert index == layout.indexOf(w.verdict_bar) + 1 == layout.indexOf(w.labels_bar) - 1
    assert w.shot_data_row.isVisible() and w.shot_data_row.headline == NO_RECORD_TEXT


def test_a_completed_record_shows_that_its_analysis_runs_then_its_values(rig: UiRig) -> None:
    """(a) and (b): the row never shows the values of the shot before for the new record."""
    start_live(rig)
    w, row = rig.window, rig.window.shot_data_row
    shot_record(rig, 1)
    assert row.number == 1 and row.pending
    assert row.headline == ANALYSIS_RUNS_TEXT == "Shot data: analysis..."
    assert row.detail_label.text() == "#0001" and row.texts() == NO_VALUES
    assert row.tiles_shown  # the tiles show "-" while the analysis runs
    rig.emit(written(1))
    assert not row.pending and row.headline == "Shot data: ok"
    assert row.detail_label.text() == "#0001, nominal calibration, 61 ms"
    first = row.texts()
    assert first["ball_speed_mps"] == ("125.3", "mph", "56.0 m/s", "measured")
    # The next record: its analysis runs, the values of record 1 are not on the screen.
    shot_record(rig, 2)
    assert w.shown_number == 2 and row.number == 2 and row.pending
    assert row.texts() == NO_VALUES and row.headline == ANALYSIS_RUNS_TEXT
    assert row.tiles_shown
    rig.emit(written(2, shot(ball_speed_mps=value(60.0)), calibration="synthetic"))
    assert row.texts()["ball_speed_mps"] == ("134.2", "mph", "60.0 m/s", "measured")
    assert row.detail_label.text() == "#0002, synthetic calibration, 61 ms"


def test_a_failed_result_and_a_result_that_was_not_written_show_the_reason(rig: UiRig) -> None:
    """(c)."""
    start_live(rig)
    row = rig.window.shot_data_row
    shot_record(rig, 1)
    text = "record 1 analysis (analysis.json): failed: Camera A: No ball image in the frame."
    rig.emit(written(1, {}, "failed", text=text))
    assert row.texts() == NO_VALUES and not row.tiles_shown
    assert row.headline == "Shot data: failed: Camera A: No ball image in the frame."
    assert row.headline_label.text() == "Shot data: failed"
    assert row.detail_label.text() == "#0001: Camera A: No ball image in the frame."
    assert row.headline_label.toolTip() == row.detail_label.toolTip() == row.headline
    assert style.LEVEL_COLOURS["error"] in row.headline_label.styleSheet()
    shot_record(rig, 2)
    rig.emit(not_written(2, "the live analysis result was not written: disk full"))
    assert row.texts() == NO_VALUES and not row.pending and not row.tiles_shown
    assert row.headline == "No shot data: the live analysis result was not written: disk full"
    assert row.headline_label.text() == "No shot data"
    assert row.detail_label.text() == "#0002: the live analysis result was not written: disk full"
    # The refusal of the live analysis (a full queue): the text of ``LiveAnalysis.submit``.
    shot_record(rig, 3)
    refused = "record 3: no live analysis: 50 shot records wait for the analysis (limit 50)."
    rig.emit(out.AnalysisWritten(0, 3, False, None, None, {}, None, None, refused))
    assert row.headline.startswith("No shot data: no live analysis: 50 shot records wait")


def test_a_shot_record_that_was_not_written_gets_no_analysis(rig: UiRig) -> None:
    start_live(rig)
    row = rig.window.shot_data_row
    shot_record(rig, 1)
    rig.emit(out.RecordWritten(0, 1, "shot", True, "record 1 written"))
    assert row.pending  # the analysis starts after the write
    shot_record(rig, 2)
    rig.emit(out.RecordWritten(0, 2, "shot", False, "record 2 NOT written: disk full"))
    assert not row.pending and row.texts() == NO_VALUES and not row.tiles_shown
    assert row.headline == f"No shot data: {NOT_WRITTEN_TEXT}"
    rig.emit(out.RecordWritten(0, None, "shot", False, "a record was NOT written"))  # no number
    assert rig.window.shot_data[1].pending


def test_a_missed_shot_record_has_no_shot_data(rig: UiRig) -> None:
    """(d)."""
    start_live(rig)
    row = rig.window.shot_data_row
    shot_record(rig, 1)
    rig.emit(written(1))
    rig.emit(fake.completed(fake.make_missed_record(2)))
    assert rig.window.shown_number == 2 and row.number == 2 and not row.pending
    assert row.texts() == NO_VALUES and not row.tiles_shown
    assert row.headline == f"No shot data: {MISSED_TEXT}"
    assert row.headline_label.text() == "No shot data"
    assert row.detail_label.text() == f"#0002: {MISSED_TEXT}"


def test_without_the_live_analysis_the_row_does_not_wait(rig: UiRig) -> None:
    """(e): ``--no-live-analysis``. The app of the session tells if results come."""
    rig.start()
    assert not rig.proxy.live_analysis
    row = rig.window.shot_data_row
    shot_record(rig, 1)
    assert not row.pending and row.texts() == NO_VALUES and not row.tiles_shown
    assert row.headline == f"No shot data: {LIVE_OFF_TEXT}"
    # An event that comes all the same is shown.
    rig.emit(written(1))
    assert row.headline == "Shot data: ok" and row.texts()["vla_deg"][0] == "17.8"
    assert row.tiles_shown


def test_the_capture_app_tells_if_the_live_analysis_is_on() -> None:
    from flopshot.core.app import CaptureApp

    params = SessionParams("t", None)
    assert CaptureApp(params, object(), live_analysis=True).live_analysis is True  # type: ignore[arg-type]
    assert CaptureApp(params, object()).live_analysis is False  # type: ignore[arg-type]


def test_a_click_on_the_history_shows_the_shot_data_of_that_record(rig: UiRig) -> None:
    """(f) and (g)."""
    start_live(rig)
    w, row = rig.window, rig.window.shot_data_row
    shot_record(rig, 1)
    rig.emit(written(1, shot(ball_speed_mps=value(50.0))))
    shot_record(rig, 2)
    shot_record(rig, 3)
    # The event of record 2 comes late, after record 3: it is kept and does not replace the
    # row of record 3.
    rig.emit(written(2, shot(ball_speed_mps=value(60.0)), "partial", cameras=("a",)))
    assert w.shown_number == 3 and row.number == 3 and row.pending and row.texts() == NO_VALUES
    w.history.click(1)  # record 2
    process_events()
    assert w.shown_number == 2 and row.number == 2
    assert row.headline == "Shot data: partial, one camera (a)"
    assert row.texts()["ball_speed_mps"][:3] == ("134.2", "mph", "60.0 m/s")
    w.history.click(2)  # record 1
    process_events()
    assert row.number == 1 and row.texts()["ball_speed_mps"][0] == "111.8"
    # The event of record 3 comes while the window shows record 1.
    rig.emit(written(3, shot(ball_speed_mps=value(70.0))))
    assert row.number == 1 and row.texts()["ball_speed_mps"][0] == "111.8"
    w.history.click(0)
    process_events()
    assert row.number == 3 and row.texts()["ball_speed_mps"][0] == "156.6"
    # A second result of a record replaces the first one.
    rig.emit(written(3, shot(ball_speed_mps=value(71.0))))
    assert row.texts()["ball_speed_mps"][0] == "158.8"


def test_the_shot_data_stays_for_the_records_of_the_history_only(rig: UiRig) -> None:
    """The window keeps the shot data of the 10 records of the history, also for the records
    whose images left the memory."""
    start_live(rig)
    w, row = rig.window, rig.window.shot_data_row
    for n in range(1, HISTORY_LENGTH + 3):
        shot_record(rig, n)
        rig.emit(written(n, shot(spin_rate_rpm=value(1000 + n, "measured"))))
    numbers = list(range(3, HISTORY_LENGTH + 3))
    assert sorted(w.shot_data) == numbers
    w.history.click(HISTORY_LENGTH - 1)  # the oldest record: only its summary is in memory
    process_events()
    assert w.shown_number == 3 and 3 not in w.records
    assert row.number == 3 and row.texts()["spin_rate_rpm"] == ("1003", "rpm", "", "measured")
    # An event of a record that left the history is not kept.
    rig.emit(written(1))
    assert sorted(w.shot_data) == numbers and row.number == 3


def test_a_new_session_starts_with_an_empty_row(rig: UiRig) -> None:
    """(h)."""
    start_live(rig, "first")
    w, row = rig.window, rig.window.shot_data_row
    shot_record(rig, 1)
    rig.emit(written(1))
    assert row.texts() != NO_VALUES
    rig.proxy.end_session()
    rig.proxy.wait_worker(5)
    rig.drain()
    assert row.number == 1 and row.texts() != NO_VALUES  # the last record stays after the end
    start_live(rig, "second")
    assert w.shot_data == {} and row.number is None
    assert row.headline == NO_RECORD_TEXT and row.texts() == NO_VALUES and row.tiles_shown
    shot_record(rig, 1)  # the numbers start again at 1: not the values of the first session
    assert row.pending and row.texts() == NO_VALUES


def test_a_late_result_during_the_session_end_is_shown(rig: UiRig) -> None:
    """(i): the core gives the last results while the session ends. A record that gets no event
    before the end of the app does not show "analysis..." for ever."""
    start_live(rig)
    w, row = rig.window, rig.window.shot_data_row
    shot_record(rig, 1)
    shot_record(rig, 2)
    assert row.number == 2 and row.pending
    app = rig.fake_app
    real_end = app.end

    def end(timeout: float = 60.0) -> Any:
        # The core gives the result of the last record in its end, before the end returns.
        app.emit(written(2, shot(ball_speed_mps=value(60.0))))
        return real_end(timeout)

    app.end = end  # type: ignore[method-assign]
    assert rig.proxy.end_session()
    rig.proxy.wait_worker(5)
    assert rig.proxy.state == "ending" and row.pending  # not drained yet
    rig.drain()
    assert rig.proxy.state == "none"
    assert row.number == 2 and row.texts()["ball_speed_mps"][0] == "134.2"
    assert row.headline == "Shot data: ok"
    # Record 1 got no event: it has no shot data.
    w.history.click(1)
    process_events()
    assert row.number == 1 and not row.pending and row.texts() == NO_VALUES
    assert row.headline == f"No shot data: {SESSION_ENDED_TEXT}" and not row.tiles_shown


# ---------------------------------------------------------------- window size (design 10.1)

#: The widest values: each number has its most characters, each value has the two marks.
WIDE_SHOT = {
    "ball_speed_mps": value(89.4, "estimated", 0.5, "radius"),  # 200.0 mph
    "vla_deg": value(45.5, "estimated", 0.5, "radius"),
    "hla_deg": value(-12.5, "estimated", 0.5, "radius"),
    "club_speed_mps": value(58.1, "estimated", 0.5),  # 130.0 mph
    "spin_rate_rpm": value(12345, "estimated", 0.5, "model"),
    "spin_axis_deg": value(None, "none"),
}


@pytest.fixture
def app_style() -> Iterator[None]:
    """The style of the app (``apply_dark_style``): the Fusion style and a base font of 11
    points at least. The other tests use the default font of the test platform, which is
    smaller: the rows of the window are lower there."""
    app = qapp()
    font, palette, name = app.font(), app.palette(), app.style().objectName()
    style.apply_dark_style(app)
    try:
        yield
    finally:
        app.setStyle(name)
        app.setPalette(palette)
        app.setFont(font)


def show_wide_values(rig: UiRig) -> None:
    start_live(rig, "driver-tests")
    shot_record(rig, 1)
    rig.emit(written(1, WIDE_SHOT, "partial", cameras=("b",), calibration="synthetic"))
    assert rig.window.shot_data_row.texts()["ball_speed_mps"][0] == "200.0"


def assert_the_row_is_in_the_window(window: MainWindow) -> None:
    row = window.shot_data_row
    assert row.isVisible() and row.height() >= row.minimumSizeHint().height()
    for tile in row.tiles.values():
        corner = tile.mapTo(window, QPoint(tile.width(), tile.height()))
        assert tile.isVisible() and window.rect().contains(corner - QPoint(1, 1))
    assert row.geometry().top() >= window.verdict_bar.geometry().bottom()
    assert row.geometry().bottom() <= window.labels_bar.geometry().top()


def test_the_window_with_the_shot_data_fits_a_1366_x_768_screen(rig: UiRig) -> None:
    show_wide_values(rig)
    assert_fits_the_screen(rig.window)
    assert_the_row_is_in_the_window(rig.window)
    row = rig.window.shot_data_row
    assert 40 <= row.height() <= 80, row.height()  # "about 70 px" of the images


def test_the_window_with_the_shot_data_fits_with_the_style_of_the_app(
    app_style: None, tmp_path: Path
) -> None:
    """The app sets a larger base font than the test platform. At 1366 x 698 pixels each row
    has its minimum height at least: the images and the radar plot are not made lower than
    their minimum (the message area took 140 pixels before)."""
    with UiRig(tmp_path) as rig:
        show_wide_values(rig)
        hint = assert_fits_the_screen(rig.window)
        w = rig.window
        assert (w.width(), w.height()) == (SCREEN_WIDTH, SCREEN_HEIGHT), hint
        assert_the_row_is_in_the_window(w)
        for view in w.image_pair.views.values():
            assert view.height() >= view.minimumHeight() >= 80
        assert w.image_pair.height() >= w.image_pair.minimumSizeHint().height()
        assert w.radar_plot.height() >= w.radar_plot.minimumHeight() >= 80
        assert w.messages.height() >= w.messages.minimumSizeHint().height()
        captions = w.image_pair.captions["a"]
        view = w.image_pair.views["a"]
        assert captions.geometry().top() >= view.geometry().bottom()  # no overlap


def test_at_1366_pixels_the_row_shows_each_text_in_full(rig: UiRig) -> None:
    """With a normal font, the widest values, their marks and the result text are complete at a
    window width of 1366 pixels (no ellipsis)."""
    if font_boxes()[0]:
        pytest.skip("this platform has no fonts: each character is 1 em wide")
    show_wide_values(rig)
    w, row = rig.window, rig.window.shot_data_row
    w.resize(SCREEN_WIDTH, SCREEN_HEIGHT)
    process_events()
    assert w.width() == SCREEN_WIDTH
    assert row.headline == "Shot data: partial, one camera (b)"
    assert not row.headline_label.is_elided() and not row.detail_label.is_elided()
    for key, tile in row.tiles.items():
        labels = (
            tile.name_label,
            tile.number_label,
            tile.unit_label,
            tile.second_label,
            tile.marks_label,
        )
        for label in labels:
            assert not label.is_elided(), (key, label.text(), label.shown_text())
        assert tile.marks_label.text() == "estimated, low confidence"
    # A reason that is longer than the row shows its start; the tooltip gives all of it.
    shot_record(rig, 2)
    reason = "Camera A: No ball image in the frame. Camera B: No ball image in the frame. " * 6
    rig.emit(written(2, {}, "failed", text=f"record 2 analysis (analysis.json): failed: {reason}"))
    process_events()
    assert row.detail_label.is_elided() and not row.headline_label.is_elided()
    assert row.detail_label.shown_text().endswith(ELLIPSIS)
    assert row.detail_label.tooltip_text().startswith(row.detail_label.text())
    assert reason in row.headline


#: The worst values for the width (review R5): each number has its most characters, each value
#: has the two marks.
WORST_SHOT = {
    "ball_speed_mps": value(199.9 * MPS_PER_MPH, "estimated", 0.5, "radius"),
    "vla_deg": value(45.5, "estimated", 0.5, "radius"),
    "hla_deg": value(-12.3, "estimated", 0.5, "radius"),
    "club_speed_mps": value(199.9 * MPS_PER_MPH, "estimated", 0.5),
    "spin_rate_rpm": value(15000, "estimated", 0.5, "model"),
    "spin_axis_deg": value(None, "none"),
}
WORST_NUMBERS = {
    "ball_speed_mps": ("BALL", "199.9"),
    "vla_deg": ("VLA", "45.5"),
    "hla_deg": ("HLA", "12.3 L"),
    "club_speed_mps": ("CLUB", "199.9"),
    "spin_rate_rpm": ("SPIN", "15000"),
}

#: A reason of the analysis that is longer than one line at 1366 pixels (reviews R1 and R6).
LONG_REASON = (
    "The analysis gave no value. Camera A: No ball image in the frame. Fewer than 2 usable "
    "positions: no fit. Camera B: No ball image in the frame. Fewer than 2 usable positions: "
    "no fit."
)
LONG_RESULT_TEXT = f"record 2 analysis (analysis.json): failed: {LONG_REASON}"


def test_at_1100_pixels_each_tile_shows_its_name_and_its_number(
    app_style: None, tmp_path: Path
) -> None:
    """Review R5: in a narrow window the unit, the m/s text and the marks give way first, then
    the result text at the left. The short name and the number of each tile are complete down
    to a window width of 1100 pixels (the style of the app, a normal font). The tooltip of the
    tile gives the complete line."""
    if font_boxes()[0]:
        pytest.skip("this platform has no fonts: each character is 1 em wide")
    with UiRig(tmp_path) as rig:
        start_live(rig, "driver-tests")
        shot_record(rig, 1)
        rig.emit(written(1, WORST_SHOT, "partial", cameras=("b",), calibration="synthetic"))
        w, row = rig.window, rig.window.shot_data_row
        assert w.minimumSizeHint().width() <= 1100
        for width in (SCREEN_WIDTH, 1200, 1100):
            w.resize(width, SCREEN_HEIGHT)
            process_events()
            assert w.width() == width
            for key, tile in row.tiles.items():
                name, number = WORST_NUMBERS[key]
                shown = (tile.name_label.shown_text(), tile.number_label.shown_text())
                assert shown == (name, number), (width, key, shown)
                assert tile.width() >= tile.core_width(), (width, key)
                line = row.entry.data.value(key).line  # type: ignore[union-attr]
                assert "estimated, low confidence" in line and line in tile.toolTip()
                corner = tile.mapTo(w, QPoint(tile.width(), tile.height()))
                assert tile.isVisible() and w.rect().contains(corner - QPoint(1, 1))
        assert (
            row.tiles["ball_speed_mps"]
            .toolTip()
            .startswith("Ball speed: 199.9 mph (89.4 m/s), estimated, low confidence")
        )
        # At 1100 pixels the texts that give way first show less, and the tooltip has them.
        ball = row.tiles["ball_speed_mps"]
        assert ball.second_label.is_elided() and ball.marks_label.is_elided()
        assert "89.4 m/s" in ball.toolTip()
        assert row.headline_label.is_elided()
        assert row.headline_label.tooltip_text() == "Shot data: partial, one camera (b)"
        # At 1366 pixels the result text keeps its part of the width (330 of 1316).
        w.resize(SCREEN_WIDTH, SCREEN_HEIGHT)
        process_events()
        assert not row.headline_label.is_elided()
        assert not any(tile.marks_label.is_elided() for tile in row.tiles.values())


def test_the_widths_of_the_row_give_way_in_an_order() -> None:
    """Review R5: ``row_widths`` (the result text, then two tiles)."""
    stretch, minimum, core = [300, 200, 100], [40, 20, 20], [0, 150, 90]
    # Sufficient width: each widget gets the part of its stretch.
    assert row_widths(1200, stretch, minimum, core) == [600, 400, 200]
    # Less width: a tile whose part is less than its core width gets its core width.
    assert row_widths(600, stretch, minimum, core) == [300, 200, 100]
    assert row_widths(500, stretch, minimum, core) == [250, 160, 90]
    assert row_widths(480, stretch, minimum, core) == [240, 150, 90]
    # Then the result text gives way: the tiles keep their core width.
    assert row_widths(400, stretch, minimum, core) == [160, 150, 90]
    assert row_widths(280, stretch, minimum, core) == [40, 150, 90]
    # Then (very wide fonts only) the tiles are narrower than their core width.
    assert row_widths(200, stretch, minimum, core) == [40, 80, 80]
    assert row_widths(80, stretch, minimum, core) == [40, 20, 20]
    # Without tiles, the result text gets all the width.
    assert row_widths(700, [300], [40], [0]) == [700]
    for free in range(80, 1300, 7):
        assert sum(row_widths(free, stretch, minimum, core)) == free


@pytest.mark.parametrize("styled", [False, True])
def test_a_record_without_values_gives_the_width_of_the_row_to_the_reason(
    styled: bool, tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    """Review R6: for a record without values the tiles are hidden and the reason uses the
    width of the row. The height of the row and the position of the rows below it do not
    change between a record with values, the state "analysis..." and a record without values."""
    if styled:
        request.getfixturevalue("app_style")
    with UiRig(tmp_path) as rig:
        start_live(rig, "driver-tests")
        w, row = rig.window, rig.window.shot_data_row
        w.resize(SCREEN_WIDTH, SCREEN_HEIGHT)
        process_events()
        empty = row.height()
        assert row.tiles_shown  # no record yet
        shot_record(rig, 1)
        rig.emit(written(1, WORST_SHOT, "partial", cameras=("b",), calibration="synthetic"))
        process_events()
        with_values = (row.geometry(), w.labels_bar.geometry(), w.image_pair.geometry())
        assert row.height() == empty
        head = row.headline_label.parentWidget()
        assert all(tile.isVisible() for tile in row.tiles.values())
        assert head.width() < row.width() // 3
        shot_record(rig, 2)
        process_events()
        assert row.pending and all(tile.isVisible() for tile in row.tiles.values())
        assert (row.geometry(), w.labels_bar.geometry(), w.image_pair.geometry()) == with_values
        no_values = {
            "failed": written(2, {}, "failed", text=LONG_RESULT_TEXT),
            "not written": not_written(2, "the live analysis result was not written: disk full"),
        }
        for name, event in no_values.items():
            rig.emit(event)
            process_events()
            assert not row.tiles_shown, name
            assert not any(tile.isVisible() for tile in row.tiles.values()), name
            assert head.width() >= row.width() - 12, (name, head.width(), row.width())
            assert row.detail_label.width() >= row.width() - 16, name
            now = (row.geometry(), w.labels_bar.geometry(), w.image_pair.geometry())
            assert now == with_values, name
        # The reason of the failed result: much more than the 35 characters of before.
        rig.emit(no_values["failed"])
        process_events()
        assert row.detail_label.text() == f"#0002: {LONG_REASON}"
        if not font_boxes()[0]:
            assert len(row.detail_label.shown_text()) >= 100
        # A reason that is longer than the row ends with "...", and the tooltip gives all.
        w.resize(w.minimumSizeHint().width(), SCREEN_HEIGHT)
        process_events()
        if row.detail_label.is_elided():
            assert row.detail_label.shown_text().endswith(ELLIPSIS)
            assert LONG_REASON in row.detail_label.tooltip_text()
        assert row.height() == with_values[0].height()
        # The other states without values (the widget shows the entry of the main window).
        for reason in (MISSED_TEXT, LIVE_OFF_TEXT, NOT_WRITTEN_TEXT, SESSION_ENDED_TEXT, ""):
            row.show_entry(2, no_data_entry(reason))
            process_events()
            assert not row.tiles_shown and row.height() == with_values[0].height(), reason
        # The values come back with the tiles.
        w.history.click(1)
        process_events()
        assert row.number == 1 and all(tile.isVisible() for tile in row.tiles.values())
        assert row.height() == with_values[0].height()


def test_a_value_with_the_status_none_keeps_its_tile() -> None:
    """Review R6: only a record without any value hides the tiles. A failed result that has a
    value (not usual) and a partial result with one value show the tiles, with "-" for the
    values with the status "none"."""
    qapp()
    row = ShotDataRow()
    none = value(None, "none")
    one = {key: none for key in MAIN_WINDOW_KEYS} | {"vla_deg": value(12.0)}
    for result in ("partial", "failed"):
        data = shot_data_from_shot(one, result, error="a reason" if result == "failed" else None)
        row.show_entry(1, ShotDataEntry(data))
        assert row.tiles_shown, result
        assert row.tiles["vla_deg"].texts()[0] == "12.0"
        assert row.tiles["ball_speed_mps"].texts() == ("-", "", "", "")
    # A result that is not failed and has no value has no reason: the tiles show "-".
    nothing = dict.fromkeys(MAIN_WINDOW_KEYS, none)
    row.show_entry(1, ShotDataEntry(shot_data_from_shot(nothing, "partial")))
    assert row.tiles_shown and row.texts() == NO_VALUES
    row.show_entry(1, ShotDataEntry(shot_data_from_shot({}, "failed", error="a reason")))
    assert not row.tiles_shown and row.detail_label.text() == "#0001: a reason"
    row.show_entry(2, PENDING)
    assert row.tiles_shown
    row.show_entry(1, ShotDataEntry(shot_data_from_shot({}, "failed", error="a reason")))
    row.clear()
    assert row.tiles_shown


def test_the_large_message_line_is_one_line_and_is_never_cut(
    app_style: None, tmp_path: Path
) -> None:
    """Review R1: at 1366 x 698 pixels with the style of the app, a message of two lines got
    the height of about one line and a half: its letters were cut. The large line is one line:
    a long text ends with "..." and the tooltip gives all of it."""
    with UiRig(tmp_path) as rig:
        start_live(rig, "driver-tests")
        w = rig.window
        line = w.messages.line
        w.resize(SCREEN_WIDTH, SCREEN_HEIGHT)
        process_events()
        assert (w.width(), w.height()) == (SCREEN_WIDTH, SCREEN_HEIGHT)
        one_line = line.fontMetrics().height()
        without_text = (line.height(), w.messages.geometry())
        rig.emit(out.Message(1, "info", "", "The session started."))
        process_events()
        assert line.shown_text() == line.text() == "The session started."
        assert not line.is_elided() and line.height() >= one_line
        rig.emit(out.Message(2, "error", "analysis", LONG_RESULT_TEXT))
        process_events()
        full = f"analysis: {LONG_RESULT_TEXT}"
        assert line.text() == full and w.messages.entries()[0].endswith(full)
        assert style.LEVEL_COLOURS["error"] in line.styleSheet()
        shown = line.shown_text()
        assert line.is_elided() and shown.endswith(ELLIPSIS) and "\n" not in shown
        assert full.startswith(shown[: -len(ELLIPSIS)])
        assert not line.wordWrap()
        assert line.fontMetrics().horizontalAdvance(shown) <= line.width()
        assert line.height() >= one_line  # not cut
        assert line.height() >= QLabel.sizeHint(line).height()  # what Qt needs for the text
        assert line.toolTip() == full and line.tooltip_text() == full
        # The message area does not change its size with the length of the message.
        assert (line.height(), w.messages.geometry()) == without_text
        # A narrower window: the text is made again for the new width. A lower window: the
        # line keeps the height of one line.
        hint = w.minimumSizeHint()
        w.resize(hint.width(), hint.height())
        process_events()
        narrow = line.shown_text()
        assert len(narrow) < len(shown) and narrow.endswith(ELLIPSIS)
        assert line.height() >= one_line and line.toolTip() == full
        corner = line.mapTo(w, QPoint(line.width(), line.height()))
        assert w.rect().contains(corner - QPoint(1, 1))
        # A message with a line break is one line too.
        rig.emit(out.Message(3, "warning", "core", "first line\nsecond line"))
        process_events()
        assert line.shown_text() == "core: first line second line"
        assert line.toolTip() == "core: first line\nsecond line"
        assert line.height() >= one_line


# ---------------------------------------------------------------- a played session


@pytest.fixture(scope="module")
def source(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The ``ci`` session of the set full-driver at 0.6 m (two shots)."""
    out_dir = tmp_path_factory.mktemp("sets")
    args = ["sets", str(out_dir), "--size", "ci", "--set", "full-driver", "--distance", "0.6"]
    assert synth_main(args) == 0
    (folder,) = (out_dir / "study" / "full-driver" / "0.60m").iterdir()
    return folder


def _wait(proxy: AppProxy, condition: Any, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        proxy.drain()
        process_events()
        if condition():
            return
        time.sleep(0.02)
    pytest.fail("the condition did not become true")


def test_a_played_session_ends_with_the_shot_data_in_the_main_window(
    source: Path, tmp_path: Path
) -> None:
    """The real path: the simulated controller plays a synthetic session, the core writes the
    records, the live analysis writes ``analysis.json``, the core gives ``AnalysisWritten``,
    and the row of the main window shows the values of the file."""
    qapp()
    options = ui_app.AppOptions(sim=True, play=source, play_every=0.5, data_root=tmp_path)
    assert options.live_analysis
    factory, cleanup = ui_app.make_factory(options)
    sim = factory.sim  # type: ignore[attr-defined]
    sim.server.controller.settings["lockout_ms"] = 100
    proxy = AppProxy(factory, autostart_timer=False)
    store = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
    window = MainWindow(proxy, Preferences(), store=store, data_root=tmp_path)
    window.confirm = lambda text: True  # type: ignore[method-assign]
    row = window.shot_data_row
    seen: list[tuple[int | None, bool, str]] = []
    try:
        params = SessionParams("ui-shot-data", tmp_path, players=["Synth"], club="DR")
        assert window.start_with(params, Preferences())
        assert proxy.wait_worker(20.0)
        proxy.drain()
        assert proxy.running, window.messages.entries()
        assert proxy.live_analysis and row.headline == NO_RECORD_TEXT
        proxy.events.record_completed.connect(
            lambda e: seen.append((row.number, row.pending, row.headline))
        )
        _wait(proxy, lambda: proxy.arm_state is not None and proxy.arm_state.state == "idle")
        sim.server.controller.test_ready()  # simulator only: no arm command
        _wait(proxy, lambda: window.shown_number == 2)
        _wait(proxy, lambda: all(n in window.shot_data for n in (1, 2)))
        _wait(proxy, lambda: not any(e.pending for e in window.shot_data.values()), 60.0)
        # Each record showed "analysis..." when it was complete (the window connected first).
        assert seen == [(1, True, ANALYSIS_RUNS_TEXT), (2, True, ANALYSIS_RUNS_TEXT)]
        shown = {}
        for index, number in ((0, 2), (1, 1)):
            window.history.click(index)
            process_events()
            assert row.number == number and not row.pending
            shown[number] = (row.headline, row.detail_label.text(), row.texts())
        assert window.end_session()
        assert proxy.wait_worker(30.0)
        proxy.drain()
        assert proxy.state == "none"
        assert row.number == 1 and shown[1][2] == row.texts()  # the row stays after the end
    finally:
        if proxy.state == "running":
            proxy.end_session()
            proxy.wait_worker(30.0)
        QApplication.instance().removeEventFilter(window)  # type: ignore[union-attr]
        window.close()
        window.deleteLater()
        process_events()
        cleanup()
    assert not [ln for ln in sim.server.controller.lines_received if is_arm_command(ln)]
    (folder,) = [p for p in tmp_path.iterdir() if p.is_dir()]
    records = [ref for ref in read_session(folder).records if ref.kind == "shot"]
    assert [ref.number for ref in records] == [1, 2]
    for ref in records:
        obj = json.loads((ref.path / "analysis.json").read_text(encoding="utf-8"))
        assert obj["origin"] == "live" and obj["result"] in ("ok", "partial")
        data = shot_data_from_result(obj, "analysis.json")
        headline, detail, texts = shown[ref.number]
        assert headline == data.headline
        assert detail.startswith(f"#{ref.number:04d}, synthetic calibration, ")
        for key in MAIN_WINDOW_KEYS:
            v = data.value(key)
            assert texts[key] == (v.text, v.unit, v.second_text, ", ".join(v.marks)), key
        # The played driver shot has a ball speed, a VLA and an HLA.
        assert all(data.value(k).has_value for k in ("ball_speed_mps", "vla_deg", "hla_deg"))
        assert texts["ball_speed_mps"][1] == "mph" and texts["ball_speed_mps"][2].endswith(" m/s")
