"""The shot browser (issue #40 part): the statistics panel, "Save CSV", "Save report", the
export window, the worker threads, and offscreen screenshots of the window."""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import shutil
import threading
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from browser_rig import NEW, OLD, BrowserRig, make_data
from PySide6.QtWidgets import QApplication
from ui_rig import process_events, qapp

from flopshot.ui import style
from flopshot.ui.browser_api import description_keyword
from flopshot.ui.browser_export import COPY_TEXT, MANIFEST_ONLY_TEXT, result_text
from flopshot.ui.browser_jobs import JobRunner
from flopshot.ui.browser_stats import summary_text, value_text
from flopshot.ui.browser_window import default_report_path, edit_result_text

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[BrowserRig]:
    r = BrowserRig(tmp_path, make_data(tmp_path))
    yield r
    r.close()


@pytest.fixture
def both(rig: BrowserRig) -> BrowserRig:
    rig.window.select_sessions([rig.root / OLD, rig.root / NEW])
    rig.wait()
    return rig


# ----- statistics -----------------------------------------------------------------------------


def test_statistics_of_the_selected_sessions(both: BrowserRig) -> None:
    panel = both.window.stats_panel
    table = panel.table
    headers = [table.horizontalHeaderItem(c).text() for c in range(table.columnCount())]
    assert headers == ["All selected", "wedges", "driver-tests"]
    rows = [table.verticalHeaderItem(r).text() for r in range(table.rowCount())]
    assert rows[:4] == ["Records", "Shots", "Missed", "Attempts"]
    assert [table.item(0, c).text() for c in range(3)] == ["9", "3", "6"]
    rate = rows.index("Detection rate")
    assert table.item(rate, 2).text() == "83.3 %"
    sources = rows.index("Trigger sources")
    assert table.item(sources, 2).text() == "radar 3, mic 1, manual 1"
    assert panel.summary.text().startswith("records 9   shots 8   missed 1   attempts 9")
    assert panel.csv_button.isEnabled() and panel.report_button.isEnabled()
    # One session statistics for each session (its records only), and one for all.
    calls = both.data.calls.named("session_stats")
    assert sorted(len(records) for (records,) in calls[-3:]) == [3, 6, 9]


def test_statistics_without_a_session(rig: BrowserRig) -> None:
    rig.window.select_sessions([])
    rig.wait()
    assert rig.window.stats_panel.summary.text() == "Select one or more sessions."
    assert not rig.window.stats_panel.csv_button.isEnabled()
    assert rig.rows() == []


def test_save_csv(both: BrowserRig, monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[tuple[str, Path]] = []
    target = both.root / "reports" / "out.csv"

    def ask(title: str, default: Path, pattern: str, done: Any) -> None:
        asked.append((title, default))
        done(target)

    monkeypatch.setattr(both.window, "ask_save_path", ask)
    both.window.stats_panel.csv_button.click()
    both.wait()
    today = datetime.now().strftime("%Y-%m-%d")
    assert asked == [("Save the CSV file", both.root / "reports" / f"{today}_2-sessions.csv")]
    ((stats, path),) = both.data.calls.named("write_csv")
    assert path == target and [s.records for s in stats] == [3, 6]
    assert target.is_file()
    assert both.window.stats_panel.result.text() == f"The CSV file is saved: {target}"


def test_save_report_next_to_the_data(rig: BrowserRig, monkeypatch: pytest.MonkeyPatch) -> None:
    rig.window.select_sessions([rig.root / OLD])
    rig.wait()
    defaults: list[Path] = []

    def ask(title: str, default: Path, pattern: str, done: Any) -> None:
        defaults.append(default)
        done(default)

    monkeypatch.setattr(rig.window, "ask_save_path", ask)
    rig.window.stats_panel.report_button.click()
    rig.wait()
    expected = rig.root / "reports" / "2026-12-20_driver-tests.html"
    assert defaults == [expected]
    ((stats, records, path),) = rig.data.calls.named("write_report")
    assert path == expected and len(stats) == 1 and len(records) == 6
    assert expected.is_file()
    assert "is saved" in rig.window.stats_panel.result.text()


def test_save_cancelled_and_save_error(both: BrowserRig, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(both.window, "ask_save_path", lambda *a: None)  # cancelled
    both.window.save_csv()
    both.wait()
    assert both.data.calls.named("write_csv") == []
    blocker = both.root / "file"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setattr(both.window, "ask_save_path", lambda *a: a[-1](blocker / "sub" / "r.html"))
    both.window.save_report()
    both.wait()
    assert "was not saved" in both.window.stats_panel.result.text()


def test_stats_texts() -> None:
    assert value_text("detection_rate", 0.5) == "50.0 %"
    assert value_text("first_utc", "2026-12-20T19:30:05Z") != "2026-12-20T19:30:05Z"
    assert value_text("x", None) == "-" and value_text("x", {}) == "-"
    assert value_text("failed_checks", {"frame_b": 2}) == "frame_b 2"
    assert summary_text(object()) == ""


# ----- export ---------------------------------------------------------------------------------


def test_export_dialog_flow(both: BrowserRig) -> None:
    window = both.window
    window.filters.verdict_boxes["fail"].setChecked(True)
    dialog = window.open_export()
    assert dialog is not None and dialog.isVisible() and not dialog.isModal()
    assert dialog.count_label.text() == "3 records"
    assert dialog.filter_label.text() == (
        "Filter: Sessions (2): wedges, driver-tests; verdict: fail"
    )
    assert dialog.manifest_only.isChecked()
    assert dialog.manifest_only.text() == MANIFEST_ONLY_TEXT
    assert dialog.copy_files.text() == COPY_TEXT
    default = Path(dialog.dest.text())
    assert default.parent == both.root / "exports" and default.name.endswith("_export")
    dialog.copy_files.setChecked(True)
    dest = both.root / "out" / "set1"
    dialog.dest.setText(str(dest))
    assert dialog.start()
    both.wait()
    ((records, path, copy, description),) = both.data.calls.named("export_manifest")
    assert path == dest and copy is True
    assert sorted(r.number for r in records) == [2, 2, 5]
    assert description.endswith("verdict: fail")
    assert dialog.progress.value() == dialog.progress.maximum() == 3
    assert dialog.message.text() == f"Export complete: 3 records in {dest}."
    assert dialog.close_button.isEnabled()
    threads = {t for n, _a, t in both.data.calls.items if n == "export_manifest"}
    assert threads == {"browser-files_0"}
    dialog.close()


def test_export_to_an_existing_folder_is_refused(both: BrowserRig) -> None:
    dialog = both.window.open_export()
    assert dialog is not None
    dialog.dest.setText(str(both.root))
    assert not dialog.start()
    assert "exists" in dialog.message.text()
    dialog.dest.setText("  ")
    assert not dialog.start()
    assert both.data.calls.named("export_manifest") == []
    dialog.close()


def test_export_choose_a_folder(both: BrowserRig, tmp_path: Path) -> None:
    dialog = both.window.open_export()
    assert dialog is not None
    name = Path(dialog.dest.text()).name
    dialog.ask_folder = lambda start, done: done(str(tmp_path / "usb"))  # type: ignore[method-assign]
    dialog.choose_folder()
    assert Path(dialog.dest.text()) == tmp_path / "usb" / name
    dialog.close()


def test_the_windows_stay_open_while_the_export_runs(both: BrowserRig) -> None:
    gate = threading.Event()
    both.data.export_gate = gate
    dialog = both.window.open_export()
    assert dialog is not None
    dialog.dest.setText(str(both.root / "slow"))
    assert dialog.start()
    process_events()
    assert not dialog.close_button.isEnabled() and not dialog.export_button.isEnabled()
    dialog.reject()  # Esc and the close button of the title bar
    assert dialog.isVisible() and "runs" in dialog.message.text()
    both.window.close()
    assert both.window.isVisible() and "export runs" in both.window.message.text()
    assert both.window.open_export() is dialog
    gate.set()
    both.wait()
    assert "Export complete" in dialog.message.text()
    dialog.close()
    both.window.close()
    assert both.window.closed


def test_export_error_is_shown(both: BrowserRig) -> None:
    dialog = both.window.open_export()
    assert dialog is not None
    blocker = both.root / "file"
    blocker.write_text("x", encoding="utf-8")
    dialog.dest.setText(str(blocker / "sub"))
    assert dialog.start()
    both.wait()
    assert dialog.message.text().startswith("The export failed:")
    assert dialog.export_button.isEnabled()
    dialog.close()


def test_result_and_description_helpers(tmp_path: Path) -> None:
    class Result:
        count = 4
        dest = tmp_path
        problems = ["a"]

    assert (
        result_text(Result(), 9, Path("x"))
        == f"Export complete: 4 records in {tmp_path}. Problems: 1."
    )
    assert result_text(object(), 2, Path("x")) == "Export complete: 2 records in x."

    def with_description(records: Any, dest: Any, copy_files: Any, description: str = "") -> None:
        return None

    assert description_keyword(with_description) == "description"
    assert description_keyword(lambda records, dest, copy_files: None) is None


def test_edit_result_texts() -> None:
    class Partial:
        ok = False
        changed = 2
        errors = ["#0003: the session is in use"]

    assert edit_result_text(Partial(), "Mark bad") == (
        "Mark bad: 2 records changed. #0003: the session is in use",
        True,
    )
    assert edit_result_text(object(), "Undo") == ("Undo: done", False)


def test_default_report_path(tmp_path: Path) -> None:
    class Session:
        folder = tmp_path / "2026-12-20_143005_driver tests"
        name = "driver tests/1"

    assert default_report_path(tmp_path, [Session()], ".html") == (
        tmp_path / "reports" / "2026-12-20_driver-tests-1.html"
    )


# ----- threads --------------------------------------------------------------------------------


def test_job_runner_gives_the_results_in_the_ui_thread() -> None:
    qapp()
    runner = JobRunner()
    seen: list[tuple[str, Any]] = []
    main = threading.current_thread()

    def job() -> str:
        return threading.current_thread().name

    def done(result: str) -> None:
        assert threading.current_thread() is main
        seen.append(("done", result))

    def failed(exc: BaseException) -> None:
        assert threading.current_thread() is main
        seen.append(("error", str(exc)))

    def bad() -> None:
        raise ValueError("broken")

    assert runner.submit("index", job, done)
    assert runner.submit("files", bad, None, failed)
    assert runner.wait_idle(5.0)
    assert ("done", "browser-index_0") in seen and ("error", "broken") in seen
    runner.close()
    assert not runner.submit("index", job, done)
    runner.deleteLater()


def test_no_qt_object_is_used_in_a_worker_thread(both: BrowserRig) -> None:
    """The fake dataset records the thread of each call; the jobs get no Qt object."""
    both.select(1, 2)
    both.window.edit_panel.mark_bad.click()
    both.wait()
    for name, args, thread in both.data.calls.items:
        assert thread.startswith("browser-"), (name, thread)
        for arg in args:
            items = arg if isinstance(arg, tuple) else (arg,)
            assert not any(type(a).__module__.startswith("PySide6") for a in items), name


# ----- screenshots ----------------------------------------------------------------------------


def test_screenshots(rig: BrowserRig, tmp_path: Path) -> None:
    """Offscreen pictures of the window for the review. FLOPSHOT_SCREENS: a folder for a copy."""
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    old_palette, old_font = app.palette(), app.font()
    style.apply_dark_style(app)
    try:
        window = rig.window
        window.resize(1366, 768)
        window.select_sessions([rig.root / OLD, rig.root / NEW])
        rig.wait()
        rig.select(1, session="driver-tests")
        shots = {"browser_record.png": window.grab()}
        rig.select(2, 4, session="driver-tests")
        window.filters.clubs.set_checked({"DR", "7i"})
        rig.wait()
        shots["browser_bulk_filter.png"] = window.grab()
        window.tabs.setCurrentIndex(1)
        process_events()
        shots["browser_statistics.png"] = window.grab()
        dialog = window.open_export()
        assert dialog is not None
        process_events()
        shots["browser_export.png"] = dialog.grab()
        dialog.close()
        out = tmp_path / "screens"
        out.mkdir()
        for name, pixmap in shots.items():
            assert not pixmap.isNull()
            assert pixmap.save(str(out / name))
        copy = os.environ.get("FLOPSHOT_SCREENS")
        if copy:
            Path(copy).mkdir(parents=True, exist_ok=True)
            for name in shots:
                shutil.copy(out / name, Path(copy) / name)
    finally:
        app.setPalette(old_palette)
        app.setFont(old_font)
