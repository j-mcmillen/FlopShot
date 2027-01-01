"""The shot data in the shot browser (issue #92): the record tab, the statistics tab and the
read after ``analysis_written``. Real ``flopshot.dataset`` package.

The first tests use sessions of dataset_rig with result files of the example. The last test
uses real result files: a synthetic ``ci`` session with the results of the replay tool code.
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import dataclasses
import json
import shutil
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
from browser_rig import FakeEvents, FakeProxy, FakeSession
from dataset_rig import (
    ANALYSIS_JSON,
    ONE_CAMERA_RESULT,
    add_analysis,
    add_missed,
    add_shot,
    analysis_json,
    make_session,
    value_object,
)
from PySide6.QtCore import QObject, Signal
from ui_rig import process_events, qapp

from flopshot.analysis import cli as analyse_cli
from flopshot.analysis.quality import FLAG_NAMES
from flopshot.core.outputs import AnalysisWritten
from flopshot.dataset.analysis_index import stat_number
from flopshot.dataset.export import export_manifest, read_manifest
from flopshot.dataset.shotdata import MPS_PER_MPH, SHOT_KEYS, shot_value
from flopshot.storage.lock import SessionLock
from flopshot.storage.results import write_analysis_file
from flopshot.synth.cli import main as synth_main
from flopshot.synth.sets import DEFAULT_PROFILE
from flopshot.ui import browser_shotdata as bs
from flopshot.ui import browser_window
from flopshot.ui.browser_api import load_api
from flopshot.ui.browser_model import COLUMNS
from flopshot.ui.browser_stats import (
    MAX_COLUMN_WIDTH,
    RESULT_ROWS,
    key_count_text,
    key_mean_text,
)
from flopshot.ui.browser_window import BrowserWindow

EXAMPLE_VERSION = ANALYSIS_JSON["analysis_version"]
"""The analysis version of the example result (it changes with the analysis)."""

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")


def settle(window: BrowserWindow) -> None:
    for _ in range(3):
        assert window.runner.wait_idle(30.0)
        process_events()


def refresh_now(window: BrowserWindow) -> None:
    """The read that the refresh timer starts, without the wait."""
    assert window._refresh_timer.isActive()
    window._refresh_timer.stop()
    window.refresh_running()
    settle(window)


def select(window: BrowserWindow, number: int) -> None:
    row = next(k for k, r in enumerate(window.model.records) if r.number == number)
    window.select_rows([row])
    settle(window)
    assert window.detail.summary.number == number


def stats_column(window: BrowserWindow, column: int = 0) -> dict[str, str]:
    table = window.stats_panel.table
    return {
        table.verticalHeaderItem(row).text(): table.item(row, column).text()
        for row in range(table.rowCount())
    }


@dataclass
class Browser:
    window: BrowserWindow
    session: Path
    proxy: FakeProxy


@pytest.fixture
def browser(tmp_path: Path) -> Iterator[Browser]:
    """A browser while this app records the session "live": record 1 with a result from two
    cameras, 2 from one camera, 3 failed, 4 without a result (the only record with its images
    and its radar data), 5 with a damaged result file, 6 a missed-shot record."""
    qapp()
    root = tmp_path / "data"
    root.mkdir()
    session = make_session(root, "live", end_utc=None)
    add_analysis(add_shot(session, 1))
    add_analysis(add_shot(session, 2), **ONE_CAMERA_RESULT)
    add_analysis(add_shot(session, 3), result="failed")
    add_shot(session, 4, payload=True)
    (add_shot(session, 5) / "analysis.json").write_text("{not json", encoding="utf-8")
    add_missed(session, 6)
    lock = SessionLock.acquire(session)
    proxy = FakeProxy(state="running", session=FakeSession(session))
    window = BrowserWindow(None, proxy, root, load_api())
    window.show()
    settle(window)
    yield Browser(window, session, proxy)
    if not window.closed:
        window._refresh_timer.stop()
        window.close()
    lock.release()
    process_events()


# ---------------------------------------------------------------- the record tab


def test_the_record_tab_shows_a_result_from_two_cameras(browser: Browser) -> None:
    window = browser.window
    select(window, 1)
    panel = window.detail.shot_data
    assert panel.isVisible()
    assert panel.headline.text() == "Shot data: ok"
    assert panel.source.text() == f"analysis.json   run 1   live   analysis {EXAMPLE_VERSION}"
    mph = 52.3 / MPS_PER_MPH
    assert panel.texts() == {  # all six keys; a speed in mph first, then in m/s
        "ball_speed_mps": f"{mph:.1f} mph (52.3 m/s) | measured",
        "vla_deg": "17.8° | measured",
        "hla_deg": "1.6° L | estimated",
        "club_speed_mps": f"{38.1 / MPS_PER_MPH:.1f} mph (38.1 m/s) | measured",
        "spin_rate_rpm": "7100 rpm | estimated, low confidence",  # confidence 0.72 < 0.8
        "spin_axis_deg": "- | ",
    }
    assert [c.name.text() for c in panel.cells.values()] == [
        "Ball speed",
        "Vertical launch angle",
        "Horizontal launch angle",
        "Club speed",
        "Spin rate",
        "Spin axis",
    ]
    assert panel.flags.text() == "Flags: movement_not_known, level_not_confirmed"
    tip = panel.flags.toolTip().splitlines()
    assert tip[0].startswith("movement_not_known: The frames show no background.")
    assert tip[1] == "level_not_confirmed: The fixture was on the mat. Nobody confirmed that " + (
        "the mat is level."
    )
    spin_tip = panel.cells["spin_rate_rpm"].toolTip()
    assert "Spin rate: 7100 rpm, estimated, low confidence" in spin_tip
    assert "Method: model" in spin_tip and "Confidence: 0.72" in spin_tip
    assert "0.8" in spin_tip


def test_the_record_tab_shows_one_camera_failed_and_no_shot_data(browser: Browser) -> None:
    window = browser.window
    panel = window.detail.shot_data
    select(window, 2)
    assert panel.headline.text() == "Shot data: partial, one camera (a)"
    texts = panel.texts()
    assert texts["ball_speed_mps"].endswith("mph (51.7 m/s) | estimated, low confidence")
    assert texts["hla_deg"] == "2.9° R | estimated, low confidence"
    assert panel.flags.text() == "Flags: one_camera, club_overlap"
    assert "one_camera: Only camera A gave the ball positions." in panel.flags.toolTip()
    select(window, 3)
    assert panel.headline.text() == "Shot data: failed: No moving ball image."
    assert set(panel.texts().values()) == {"- | "}
    assert panel.source.text().startswith("analysis.json   run 1")
    select(window, 4)  # a shot record without a result file
    assert panel.headline.text() == "No shot data"
    assert set(panel.texts().values()) == {"- | "}
    assert panel.source.text() == "" and panel.flags.text() == ""
    select(window, 5)  # a damaged result file: the record is there, and the reason shows
    assert panel.headline.text() == "No shot data: analysis.json cannot be read (JSONDecodeError)"
    assert panel.source.text() == "1 result file"
    assert window.detail.badge.text() == "PASS"
    select(window, 6)  # a missed-shot record
    assert window.detail.badge.text() == "MISSED"
    assert panel.headline.text() == "No shot data"
    assert set(panel.texts().values()) == {"- | "}
    # No record: the panel is empty.
    window.table.selectionModel().clearSelection()
    settle(window)
    assert panel.headline.text() == "" and panel.shot_data is None


def test_the_records_table_has_no_column_for_the_shot_data(browser: Browser) -> None:
    assert browser.window.model.columnCount() == len(COLUMNS) == 12
    names = " ".join(title for title, _ in COLUMNS).lower()
    for word in ("speed", "spin", "launch", "shot data"):
        assert word not in names


def test_a_summary_without_the_field_has_no_shot_data() -> None:
    """A fake of the dataset package (the other browser tests) has no ``analysis``."""
    qapp()

    class Old:
        number = 1

    panel = bs.ShotDataPanel()
    panel.show_summary(Old())
    assert panel.headline.text() == "No shot data" and set(panel.texts().values()) == {"- | "}
    panel.deleteLater()


def test_a_note_about_a_result_file_shows_before_the_longest_list_of_flags(
    tmp_path: Path,
) -> None:
    """R4: the note tells the user that a newer result exists (shot record format, section
    12.2). The line is cut at its end, thus the note is first. All 17 flags of section 12.6."""
    qapp()
    root = tmp_path / "data"
    session = make_session(root, "notes")
    one = add_shot(session, 1)
    assert len(FLAG_NAMES) == 17
    flags = [{"name": n, "keys": [], "value": None, "text": f"Text of {n}."} for n in FLAG_NAMES]
    add_analysis(one, quality={"examined": list(FLAG_NAMES), "flags": flags})
    add_analysis(one, 2, format_version=99)  # a newer program wrote a newer result
    add_analysis(add_shot(session, 2))
    window = BrowserWindow(None, FakeProxy(), root, load_api())
    window.show()  # the default size of the window
    settle(window)
    panel = window.detail.shot_data
    select(window, 2)
    height = panel.height()
    assert panel.flags.text() == "Flags: movement_not_known, level_not_confirmed"
    select(window, 1)
    note = (
        "later format: analysis_2.json has a later format_version; a newer program wrote it "
        "and this program cannot read it"
    )
    full = panel.flags.text()
    assert full == f"Note: {note}   Flags: {', '.join(FLAG_NAMES)}"
    assert panel.flags.is_elided()  # the line is too long for the panel
    shown = panel.flags.shown_text()
    assert shown.startswith("Note: later format: analysis_2.json")  # the start of the note
    assert full.startswith(shown[:-1]) and shown.endswith("…")  # the end of the line is cut
    tip = panel.flags.tooltip_text()  # the full text
    assert full in tip and note in tip.splitlines()
    assert all(f"{n}: Text of {n}." in tip.splitlines() for n in FLAG_NAMES)
    assert panel.height() == height  # the panel keeps its height
    window.close()
    process_events()


def test_the_number_of_a_value_cell_has_the_priority_over_the_name() -> None:
    """R7: in a narrow cell the name becomes the short name, then it is cut. The number and
    its unit stay complete while the cell is wide enough for them."""
    qapp()
    cell = bs.ValueCell()
    cell.show_value(shot_value("vla_deg", value_object(17.8)))
    cell.show()
    process_events()
    gap = bs.NameNumberRow.SPACING
    number = cell.number.sizeHint().width()
    long, short = cell.name.sizeHint().width(), cell.name.short_width()
    assert short < long
    height = cell.sizeHint().height()
    for width, name in (
        (long + gap + number + 40, "Vertical launch angle"),
        (long + gap + number, "Vertical launch angle"),
        (long + gap + number - 1, "VLA"),
        (short + gap + number, "VLA"),
    ):
        cell.resize(width, height)
        process_events()
        assert cell.name.shown_text() == name
        assert cell.number.shown_text() == "17.8°" and not cell.number.is_elided()
        # The number comes immediately after the name that shows.
        assert cell.number.x() == cell.name.x() + cell.name.width() + gap
    cell.resize(short + gap + number - 4, height)  # the short name does not fit
    process_events()
    assert cell.name.shown_text() not in ("VLA", "Vertical launch angle")
    assert cell.number.shown_text() == "17.8°"
    assert cell.name.text() == "Vertical launch angle"  # the full text, also for the tooltip
    tip = cell.name.tooltip_text()
    assert "Vertical launch angle" in tip.splitlines()[0]
    assert "Vertical launch angle: 17.8°, measured" in tip
    cell.resize(number // 2, height)  # the cell is too narrow for the number
    process_events()
    assert cell.number.is_elided()
    cell.close()
    cell.deleteLater()
    process_events()


def test_the_record_tab_shows_each_complete_number_with_a_large_font(tmp_path: Path) -> None:
    """R7: an app font of 18 pt at the default window width. Before the correction, the long
    names had their full width, and the cells of the two launch angles showed no number."""
    app = qapp()
    root = tmp_path / "data"
    add_analysis(add_shot(make_session(root, "font"), 1))
    old = app.font()
    large = app.font()
    large.setPointSize(18)
    window = None
    try:
        app.setFont(large)  # before the window: the labels take the font when they are made
        window = BrowserWindow(None, FakeProxy(), root, load_api())
        window.show()
        settle(window)
        select(window, 1)
        panel = window.detail.shot_data
        gap = bs.NameNumberRow.SPACING
        assert list(panel.cells) == [k.key for k in SHOT_KEYS]
        for key, cell in panel.cells.items():
            assert cell.name.font().pointSize() == 18
            need = cell.number.sizeHint().width()
            least = cell.name.minimumSizeHint().width()
            # The number has its full width before the name has more than its minimum.
            assert cell.number.width() >= min(need, cell.first.width() - gap - least), key
            if cell.first.width() >= need + gap + least:  # the cell is wide enough
                assert not cell.number.is_elided(), key
                assert cell.number.shown_text() == panel.texts()[key].partition(" | ")[0]
        mph = 52.3 / MPS_PER_MPH
        assert panel.texts()["ball_speed_mps"] == f"{mph:.1f} mph (52.3 m/s) | measured"
        for key in ("vla_deg", "hla_deg"):  # the cells that showed no number
            cell = panel.cells[key]
            assert not cell.number.is_elided(), key
            assert cell.name.text() in cell.name.tooltip_text()
    finally:
        app.setFont(old)
        if window is not None:
            window.close()
        process_events()


# ---------------------------------------------------------------- the statistics tab


def test_the_statistics_tab_shows_the_shot_data(browser: Browser) -> None:
    window = browser.window
    column = stats_column(window)
    assert [column[title] for title, _field, _tip in RESULT_ROWS] == ["1", "1", "1", "2", "1"]
    # The units of the files (m/s), as the CSV file and the report.
    assert column["Ball speed (m/s)"] == "mean 52.30"  # one measured value: no deviation
    assert column["Ball speed: values"] == "1 measured, 1 estimated"
    assert column["Vertical launch angle (deg)"] == "mean 17.80"
    assert column["Horizontal launch angle (deg)"] == "-"
    assert column["Horizontal launch angle: values"] == "0 measured, 2 estimated"
    assert column["Spin rate (rpm)"] == "-"
    assert column["Spin rate: values"] == "0 measured, 2 estimated"
    assert column["Spin axis: values"] == "0 measured, 0 estimated"
    titles = list(column)
    assert titles.index("Shot data: ok") > titles.index("Failed checks")
    assert titles.index("Spin axis: values") < titles.index("First record")
    table = window.stats_panel.table
    row = titles.index("Ball speed (m/s)")
    assert "sample standard deviation, divisor n - 1" in table.verticalHeaderItem(row).toolTip()
    assert "sample standard deviation" in table.item(row, 0).toolTip()


def test_the_statistics_tab_gives_the_deviation_from_two_values(tmp_path: Path) -> None:
    qapp()
    root = tmp_path / "data"
    one = make_session(root, "one")
    for n, speed in ((1, 50.0), (2, 54.0)):
        value = {"value": speed, "status": "measured", "confidence": 1.0}
        add_analysis(add_shot(one, n), shot={"ball_speed_mps": value})
    two = make_session(root, "two", "2026-12-21_100000", start_utc="2026-12-21T09:00:00.0Z")
    add_shot(two, 1)
    window = BrowserWindow(None, FakeProxy(), root, load_api())
    window.show()
    settle(window)
    window.select_sessions([one, two])
    settle(window)
    headers = [
        window.stats_panel.table.horizontalHeaderItem(c).text()
        for c in range(window.stats_panel.table.columnCount())
    ]
    assert headers == ["All selected", "two", "one"]
    total, second, first = (stats_column(window, c) for c in range(3))
    assert first["Ball speed (m/s)"] == "mean 52.00, SD 2.83"
    assert first["Ball speed: values"] == "2 measured, 0 estimated"
    assert total["Ball speed (m/s)"] == first["Ball speed (m/s)"]
    assert second["Ball speed (m/s)"] == "-"
    assert second["Ball speed: values"] == "0 measured, 0 estimated"
    assert (total["Shot data: ok"], total["Shot data: no result"]) == ("2", "1")
    assert (second["Shot data: ok"], second["Shot data: no result"]) == ("0", "1")
    window.close()
    process_events()


def test_a_statistics_column_is_not_wider_than_the_limit_with_wide_characters(
    browser: Browser,
) -> None:
    """The test platform of Windows has no fonts: each character is 1 em wide. A very large
    font gives the same condition here. No column is wider than ``MAX_COLUMN_WIDTH`` (280),
    and each text of the shot data rows is short."""
    window = browser.window
    assert MAX_COLUMN_WIDTH == 280
    table = window.stats_panel.table
    font = table.font()
    font.setPointSize(40)
    table.setFont(font)
    window.stats_panel.show_stats([("live", window.stats_total)], window.stats_total)
    process_events()
    assert max(table.columnWidth(c) for c in range(table.columnCount())) == 280
    stats = window.stats_total.shot_data
    worst = dataclasses.replace(
        stats.key("spin_rate_rpm"), measured=25000, estimated=25000, mean=12345.0, sd=12345.0
    )
    assert len(key_mean_text(worst, stat_number)) <= 21
    assert len(key_count_text(worst)) <= 31


# ---------------------------------------------------------------- a result that arrives later


def event(number: int, ok: bool = True) -> AnalysisWritten:
    return AnalysisWritten(0, number, ok, "ok" if ok else None, "analysis.json", {}, None, 5, "")


def test_on_analysis_written_shows_the_new_shot_data(
    browser: Browser, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The live analysis writes analysis.json after the record. The handler reads the record
    again: the record tab (the record stays selected) and the statistics show the result.

    Record 4 has its images, thus the detail is in its normal state ("shown"). The new shot
    data comes through ``DetailPanel.update_summary``, and the images are not read again."""
    window, session = browser.window, browser.session
    counts = {"read_detail": 0, "images": 0, "update_summary": 0, "loading": 0}

    def counted(owner: Any, name: str, key: str) -> None:
        real = getattr(owner, name)

        def call(*args: Any, **kwargs: Any) -> Any:
            counts[key] += 1
            return real(*args, **kwargs)

        monkeypatch.setattr(owner, name, call)

    counted(browser_window, "read_detail", "read_detail")  # the read of the images
    counted(window.detail.image_pair, "show_record", "images")
    counted(window.detail, "update_summary", "update_summary")
    counted(window.detail, "show_loading", "loading")
    select(window, 4)
    assert window._detail_state == "shown"  # the record was read with its images
    assert (counts["read_detail"], counts["images"], counts["loading"]) == (1, 1, 1)
    updates = counts["update_summary"]
    panel = window.detail.shot_data
    assert panel.headline.text() == "No shot data"
    assert stats_column(window)["Shot data: no result"] == "2"
    write_analysis_file(
        session / "records" / "0004_shot", lambda run: analysis_json(4, run, origin="live")
    )
    window.on_analysis_written(event(4))
    refresh_now(window)
    assert window.detail.summary.number == 4 and window._detail_state == "shown"
    assert panel.headline.text() == "Shot data: ok"
    assert panel.texts()["vla_deg"] == "17.8° | measured"
    assert panel.source.text() == f"analysis.json   run 1   live   analysis {EXAMPLE_VERSION}"
    # The shot data came through ``update_summary``. The images were not read again and the
    # image widgets were not filled again.
    assert counts["update_summary"] > updates
    assert (counts["read_detail"], counts["images"], counts["loading"]) == (1, 1, 1)
    column = stats_column(window)
    assert (column["Shot data: ok"], column["Shot data: no result"]) == ("2", "1")
    assert column["Ball speed (m/s)"] == "mean 52.30, SD 0.00"
    assert column["Ball speed: values"] == "2 measured, 1 estimated"
    assert len(window.selected_records()) == 1  # the selection stays


def test_on_analysis_written_without_a_file_or_a_session_reads_nothing(browser: Browser) -> None:
    window = browser.window
    window.on_analysis_written(event(4, ok=False))  # no file was written
    assert not window._refresh_timer.isActive()
    window.on_analysis_written(object())  # no number
    assert not window._refresh_timer.isActive()
    window.own_folder = None  # no session of this app
    window.on_analysis_written(event(4))
    assert not window._refresh_timer.isActive()


def test_the_signal_analysis_written_is_connected_only_if_it_exists(tmp_path: Path) -> None:
    """``UiEvents`` gets the signal with issue #91. The browser opens with and without it."""
    qapp()
    root = tmp_path / "data"
    session = make_session(root, "live", end_utc=None)
    add_shot(session, 1)

    class NewEvents(FakeEvents):
        analysis_written = Signal(object)

    assert not hasattr(FakeEvents, "analysis_written")
    for events in (FakeEvents(), NewEvents()):
        proxy = FakeProxy(events=events, state="running", session=FakeSession(session))
        window = BrowserWindow(None, proxy, root, load_api())
        window.show()
        settle(window)
        assert not window._refresh_timer.isActive()
        connected = [s for s, slot in window._connections if slot == window.on_analysis_written]
        if isinstance(events, NewEvents):
            assert len(connected) == 1
            events.analysis_written.emit(event(1))
            assert window._refresh_timer.isActive()
        else:
            assert connected == []
        window._refresh_timer.stop()
        window.close()
        process_events()
    assert isinstance(events, QObject)


def test_read_again_finds_a_result_of_another_program(tmp_path: Path) -> None:
    """The replay tool adds analysis_2.json to a session that no app records. "Read again"
    reads the selected session again."""
    qapp()
    root = tmp_path / "data"
    session = make_session(root, "done")
    record = add_shot(session, 1)
    add_analysis(record, 1, analysis_version="0.5.0")
    window = BrowserWindow(None, FakeProxy(), root, load_api())
    window.show()
    settle(window)
    select(window, 1)
    panel = window.detail.shot_data
    assert panel.source.text() == "analysis.json   run 1   live   analysis 0.5.0"
    add_analysis(record, 2, analysis_version="0.6.0", origin="replay", result="partial")
    window.reload_button.click()
    settle(window)
    assert panel.headline.text() == "Shot data: partial"
    assert panel.source.text() == (
        "analysis_2.json   run 2   replay   analysis 0.6.0   2 result files"
    )
    assert stats_column(window)["Shot data: partial"] == "1"
    window.close()
    process_events()


# ---------------------------------------------------------------- real result files


@pytest.fixture(scope="module")
def synthetic_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A data root with one synthetic session of the full size (set full-driver at 0.6 m, two shots)
    and the real results of the replay tool code (``flopshot-analyse``). In record 2 the image
    of camera B is black, thus its result is from camera A only. A copy of record 1 is record
    3, without a result file."""
    out_dir = tmp_path_factory.mktemp("sets")
    args = ["sets", str(out_dir), "--size", "full", "--count", "2"]
    args += ["--set", "full-driver", "--distance", "0.6"]
    assert synth_main(args) == 0
    (source,) = (out_dir / DEFAULT_PROFILE / "full-driver" / "0.60m").iterdir()
    root = tmp_path_factory.mktemp("data")
    session = root / source.name
    shutil.copytree(source, session)
    image = session / "records" / "0002_shot" / "cam_b_0.png"
    pixels = cv2.imread(str(image), cv2.IMREAD_UNCHANGED)
    assert cv2.imwrite(str(image), np.zeros_like(pixels))
    summary = analyse_cli.run_replay(session)
    assert summary.errors == 0 and [line.outcome for line in summary.lines] == ["written"] * 2
    third = session / "records" / "0003_shot"
    shutil.copytree(session / "records" / "0001_shot", third)
    (third / "analysis.json").unlink()
    shot = json.loads((third / "shot.json").read_text("utf-8"))
    shot["record"] = 3
    (third / "shot.json").write_text(json.dumps(shot), encoding="utf-8")
    return root


def test_real_results_of_a_synthetic_session_in_the_browser_and_in_the_export(
    synthetic_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Complete when (issue #92): the browser shows the shot data of the results that the
    analysis wrote, and the export manifest contains the shot data of each record."""
    qapp()
    (session,) = synthetic_root.iterdir()
    files = {
        n: json.loads((session / "records" / f"{n:04d}_shot" / "analysis.json").read_text("utf-8"))
        for n in (1, 2)
    }
    assert files[1]["cameras_used"] == ["a", "b"] and files[2]["cameras_used"] == ["a"]
    assert all(f["origin"] == "replay" for f in files.values())
    # The dataset code does not read truth.json for the shot data.
    opened: list[str] = []
    real_text, real_bytes = Path.read_text, Path.read_bytes
    monkeypatch.setattr(
        Path, "read_text", lambda p, *a, **k: opened.append(p.name) or real_text(p, *a, **k)
    )
    monkeypatch.setattr(Path, "read_bytes", lambda p: opened.append(p.name) or real_bytes(p))
    window = BrowserWindow(None, FakeProxy(), synthetic_root, load_api())
    window.show()
    settle(window)
    window.select_sessions([session])  # a synthetic session: the user selects it
    settle(window)
    assert sorted(r.number for r in window.model.records) == [1, 2, 3]
    panel = window.detail.shot_data

    def shown(key: str, obj: dict[str, Any]) -> str:
        value = obj["shot"][key]["value"]
        if key.endswith("_mps"):
            return f"{value / MPS_PER_MPH:.1f} mph ({value:.1f} m/s)"
        return f"{abs(value):.1f}°"

    for number in (1, 2):
        select(window, number)
        obj = files[number]
        one_camera = ", one camera (a)" if number == 2 else ""
        assert panel.headline.text() == f"Shot data: {obj['result']}{one_camera}"
        texts = panel.texts()
        # One camera alone is not accurate enough for a ball speed (issue #627).
        assert (obj["shot"]["ball_speed_mps"]["value"] is None) == (number == 2)
        for key in ("ball_speed_mps", "vla_deg", "hla_deg"):
            if obj["shot"][key]["value"] is None:
                assert texts[key] == "- | "
                continue
            number_text, _, marks = texts[key].partition(" | ")
            assert number_text.startswith(shown(key, obj))
            status = obj["shot"][key]["status"]
            low = obj["shot"][key]["confidence"] < 0.8
            assert marks == (f"{status}, low confidence" if low else status)
        spin = obj["shot"]["spin_rate_rpm"]["value"]  # the spin model needs the ball speed
        assert (spin is None) == (number == 2)
        assert texts["spin_rate_rpm"].startswith("- | " if spin is None else f"{spin:.0f} rpm")
        assert texts["club_speed_mps"] == "- | " and texts["spin_axis_deg"] == "- | "
        names = [f["name"] for f in obj["quality"]["flags"]]
        assert panel.flags.text() == "Flags: " + ", ".join(names)
        assert f"analysis {obj['analysis_version']}" in panel.source.text()
        assert "replay" in panel.source.text()
    assert "one_camera" in panel.flags.text()
    select(window, 3)
    assert panel.headline.text() == "No shot data"
    column = stats_column(window)
    results = [column[title] for title, _field, _tip in RESULT_ROWS]
    assert sum(int(v) for v in results[:4]) == 3 and results[3:] == ["1", "1"]
    # The export of the session contains the shot data of each record, in both modes.
    records = sorted(window.model.records, key=lambda r: r.number)
    window.close()
    process_events()
    for copy in (False, True):
        dest = tmp_path / f"export-{copy}"
        result = export_manifest(records, dest, copy)
        lines = read_manifest(result.manifest)
        assert [x["record"] for x in lines] == [1, 2, 3] and result.with_analysis == 2
        for line in lines[:2]:
            obj = files[line["record"]]
            a = line["analysis"]
            assert (a["file"], a["result"], a["run"], a["origin"]) == (
                "analysis.json",
                obj["result"],
                1,
                "replay",
            )
            assert a["analysis_version"] == obj["analysis_version"]
            assert a["cameras_used"] == obj["cameras_used"]
            assert a["flags"] == [f["name"] for f in obj["quality"]["flags"]]
            for key, value in obj["shot"].items():
                assert a["shot"][key] == {
                    "value": value["value"],
                    "status": value["status"],
                    "confidence": value["confidence"],
                }
            assert line["session"]["synthetic"] is True
            path = Path(line["files"]["analysis_json"])
            path = dest / path if copy else path
            assert json.loads(real_text(path, "utf-8")) == obj
        assert lines[2]["analysis"] is None and lines[2]["files"]["analysis_files"] == []
    assert "truth.json" not in opened and "analysis.json" in opened
