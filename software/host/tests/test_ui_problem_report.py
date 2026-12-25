"""The window of the problem report and the menu Help of the main window (issue #423)."""

from __future__ import annotations

import json
import logging
import shutil
import threading
import zipfile
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from helpers import EXAMPLE
from PySide6.QtCore import QSettings, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtTest import QTest
from ui_rig import UiRig, process_events

from flopshot import applog, problemreport
from flopshot.storage.model import CameraDevice
from flopshot.ui.bridge import AppProxy
from flopshot.ui.fake import FakeFactory
from flopshot.ui.main_window import MainWindow
from flopshot.ui.preferences import Preferences
from flopshot.ui.problem_report import CLOSE_TEXT, ProblemReportDialog, ReportSources

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

LOG_NAME = "flopshot-20261224T100000Z-p50.log"


@pytest.fixture(autouse=True)
def no_program_starts(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The folders that the app wanted to open. No test opens a real program."""
    opened: list[str] = []

    def open_url(url: QUrl) -> bool:
        opened.append(url.toLocalFile())
        return True

    monkeypatch.setattr(QDesktopServices, "openUrl", open_url)
    return opened


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A data root with two sessions: the older one has 7 records, the newer one has 1."""
    root = tmp_path / "data"
    old = root / "2026-12-20_143005_old"
    shutil.copytree(EXAMPLE, old)
    for number in range(2, 8):
        shutil.copytree(old / "records" / "0001_shot", old / "records" / f"{number:04d}_shot")
    shutil.copytree(EXAMPLE, root / "2026-12-21_143005_new")
    return root


@pytest.fixture
def rig(tmp_path: Path, root: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        r.window.data_root = root
        yield r


def settle(dialog: ProblemReportDialog) -> None:
    """Wait until no job runs. A result can start a new job, thus more than one time."""
    for _ in range(6):
        assert dialog.runner.wait_idle()
    process_events()


def open_dialog(rig: UiRig) -> ProblemReportDialog:
    rig.window.problem_report_action.trigger()
    [dialog] = [d for d in rig.window.findChildren(ProblemReportDialog) if not d.closed]
    settle(dialog)
    return dialog


def listed(dialog: ProblemReportDialog) -> list[str]:
    tree = dialog.entry_list
    return [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())]


def select_old(dialog: ProblemReportDialog) -> None:
    dialog.session_combo.setCurrentIndex(1)
    settle(dialog)


def test_the_defaults(rig: UiRig, root: Path) -> None:
    dialog = open_dialog(rig)
    assert dialog.session_dir() == root / "2026-12-21_143005_new"
    assert dialog.images_check.isChecked()
    assert "never uploads" in dialog.findChildren(type(dialog.message))[0].text()
    select_old(dialog)
    assert dialog.records() == [f"{n:04d}_shot" for n in (7, 6, 5, 4, 3)]
    assert "session/records/0007_shot/cam_a_0.png" in listed(dialog)
    assert listed(dialog) == [e.name for e in dialog.entries]
    assert dialog.total_label.text().startswith(f"{len(dialog.entries)} files, ")
    assert dialog.save_button.isEnabled()
    dialog.reject()


def test_a_change_of_the_selection_changes_the_list(rig: UiRig) -> None:
    dialog = open_dialog(rig)
    select_old(dialog)
    dialog.images_check.setChecked(False)
    assert not dialog.save_button.isEnabled()  # until the new list is there
    settle(dialog)
    assert not any(n.endswith((".png", ".npy")) for n in listed(dialog))
    for row in range(5):
        dialog.records_list.item(row).setCheckState(Qt.CheckState.Unchecked)
    dialog.records_list.item(6).setCheckState(Qt.CheckState.Checked)
    settle(dialog)
    records = {n.split("/")[2] for n in listed(dialog) if n.startswith("session/records/")}
    assert records == {"0001_shot"}
    dialog.session_combo.setCurrentIndex(dialog.session_combo.count() - 1)  # (no session)
    settle(dialog)
    assert not any(n.startswith("session/") for n in listed(dialog))
    dialog.reject()


def test_the_view_shows_the_text_without_the_names(rig: UiRig) -> None:
    dialog = open_dialog(rig)
    for name, wanted in (("labels.json", '"player": "player 1"'), ("cam_a_0.png", "not a text")):
        row = next(i for i, n in enumerate(listed(dialog)) if n.endswith(name))
        dialog.entry_list.setCurrentItem(dialog.entry_list.topLevelItem(row))
        settle(dialog)
        assert wanted in dialog.text_view.toPlainText()
        assert "Jordan" not in dialog.text_view.toPlainText()
    dialog.reject()


def test_save_writes_the_zip(rig: UiRig, tmp_path: Path) -> None:
    dialog = open_dialog(rig)
    target = tmp_path / "out.zip"
    places: list[Path] = []

    def ask(default: Path, done: object) -> None:
        places.append(default)
        done(target)  # type: ignore[operator]

    dialog.ask_save_path = ask  # type: ignore[method-assign]
    dialog.save_button.click()
    settle(dialog)
    assert places[0].name.startswith("flopshot-report-") and places[0].suffix == ".zip"
    assert str(target) in dialog.message.text()
    with zipfile.ZipFile(target) as archive:
        assert archive.namelist() == listed(dialog)
    assert not dialog.saving and dialog.save_button.isEnabled()
    dialog.reject()


def test_the_window_stays_open_while_it_saves(
    rig: UiRig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dialog = open_dialog(rig)
    go = threading.Event()
    real = problemreport.write

    def slow(*args: object, **kwargs: object) -> Path:
        assert go.wait(10)
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(problemreport, "write", slow)
    try:
        dialog.save_to(tmp_path / "out.zip")
        process_events()
        assert dialog.saving and not dialog.save_button.isEnabled()
        dialog.reject()
        dialog.close()
        assert dialog.isVisible() and not dialog.closed
    finally:
        go.set()
    settle(dialog)
    assert (tmp_path / "out.zip").is_file()
    dialog.reject()
    assert dialog.closed


def test_the_main_window_does_not_close_while_the_report_is_written(
    rig: UiRig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dialog = open_dialog(rig)
    go = threading.Event()
    real = problemreport.write

    def slow(*args: object, **kwargs: object) -> Path:
        assert go.wait(10)
        return real(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(problemreport, "write", slow)
    try:
        dialog.save_to(tmp_path / "out.zip")
        process_events()
        assert not rig.window.close()
        assert dialog.isVisible()
        assert CLOSE_TEXT in rig.window.messages.line.text()
    finally:
        go.set()
    settle(dialog)
    assert [p.name for p in tmp_path.glob("out.zip*")] == ["out.zip"]
    assert rig.window.close()


def test_the_save_reads_the_list_of_the_logs_again(
    rig: UiRig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The log rotates while the window is open."""
    monkeypatch.setattr(applog, "MAX_BYTES", 1500)
    run = applog.setup(tmp_path / "logs", console=False, hooks=False)
    try:
        rig.window.report_sources = ReportSources(
            log_files=lambda: problemreport.select_log_files(run.log_dir, current=run.path)
        )
        logging.getLogger("q").error("THE FAULT")
        dialog = open_dialog(rig)
        assert f"logs/{run.path.name}.1" not in listed(dialog)
        for _ in range(12):
            logging.getLogger("q").error("later %s", "x" * 50)
        dialog.save_to(tmp_path / "out.zip")
        settle(dialog)
    finally:
        run.close()
    with zipfile.ZipFile(tmp_path / "out.zip") as archive:
        assert archive.namelist() == listed(dialog)
        assert any(b"THE FAULT" in archive.read(n) for n in archive.namelist())
    assert f"logs/{run.path.name}.1" in listed(dialog)
    dialog.reject()


@pytest.mark.parametrize("eol", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_an_empty_list_of_the_logs_at_the_save_keeps_the_logs(
    rig: UiRig, tmp_path: Path, eol: str
) -> None:
    """The app cannot read the log folder at the save. The files of the list are possibly good."""
    log = tmp_path / LOG_NAME
    log.write_bytes(f"THE FAULT{eol}".encode())
    logs = [log]
    rig.window.report_sources = ReportSources(log_files=lambda: list(logs))
    dialog = open_dialog(rig)
    before = listed(dialog)
    assert f"logs/{LOG_NAME}" in before
    logs.clear()
    dialog.save_to(tmp_path / "out.zip")
    settle(dialog)
    with zipfile.ZipFile(tmp_path / "out.zip") as archive:
        assert archive.namelist() == before == listed(dialog)
        assert archive.read(f"logs/{LOG_NAME}") == f"THE FAULT{eol}".encode()
    dialog.reject()


def test_no_zip_in_a_session_folder(rig: UiRig, root: Path) -> None:
    dialog = open_dialog(rig)
    target = root / "2026-12-20_143005_old" / "records" / "out.zip"
    dialog.save_to(target)
    settle(dialog)
    assert "part of a session" in dialog.message.text() and not target.exists()
    dialog.reject()


def test_the_running_session_is_the_default(rig: UiRig, root: Path) -> None:
    rig.start()
    running = root / "2026-12-20_143005_old"
    device = CameraDevice("U20CAM-9281M", "usb-1", "XK7731Q9")
    info = SimpleNamespace(cameras={"a": device, "b": None})
    rig.fake_app.session = SimpleNamespace(folder=running, info=info)
    dialog = open_dialog(rig)
    assert dialog.session_dir() == running
    assert "runs now" in dialog.session_combo.currentText()
    entry = next(e for e in dialog.entries if e.name == "cameras.json")
    camera = json.loads(entry.text or "")["cameras"][0]
    assert (camera["name"], camera["serial"]) == ("U20CAM-9281M", "camera a")
    assert camera["settings"]["width"] == 1280
    # Esc in the window stops the strobe, as in each other window.
    rig.clear_sent()
    dialog.activateWindow()
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    process_events()
    assert rig.sent() == ["Stop"]


def test_one_window_only(rig: UiRig) -> None:
    dialog = open_dialog(rig)
    assert open_dialog(rig) is dialog
    dialog.close()
    assert open_dialog(rig) is not dialog


def test_the_sources_of_the_app(rig: UiRig, tmp_path: Path) -> None:
    log = tmp_path / LOG_NAME
    log.write_text("one line\n", "utf-8")
    rig.store.setValue("players", "Jordan,Kim")
    settings = rig.window.report_sources.settings()
    assert settings["players"] == "Jordan,Kim"
    rig.window.report_sources = ReportSources(log_files=lambda: [log], settings=lambda: settings)
    dialog = open_dialog(rig)
    assert f"logs/{LOG_NAME}" in listed(dialog)
    entry = next(e for e in dialog.entries if e.name == "settings.json")
    assert json.loads(entry.text or "")["players"] == "player 1,player 2"
    dialog.reject()


@pytest.mark.parametrize("eol", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_the_view_of_a_log_has_no_empty_lines(rig: UiRig, tmp_path: Path, eol: str) -> None:
    """The log file has the line end of the system."""
    log = tmp_path / LOG_NAME
    log.write_bytes(f"one line{eol}Jordan{eol}".encode())
    rig.window.report_sources = ReportSources(log_files=lambda: [log])
    dialog = open_dialog(rig)
    row = listed(dialog).index(f"logs/{LOG_NAME}")
    dialog.entry_list.setCurrentItem(dialog.entry_list.topLevelItem(row))
    settle(dialog)
    assert dialog.text_view.toPlainText() == "one line\nplayer 1\n"
    dialog.reject()


# ---------------------------------------------------------------- menu Help


def test_the_log_folder_item_without_a_log_folder(rig: UiRig, no_program_starts: list[str]) -> None:
    assert not rig.window.log_folder_action.isEnabled()
    rig.window.open_log_folder()
    assert no_program_starts == []
    assert rig.window.report_sources.log_files() == []


def test_the_log_folder_item_opens_the_folder(tmp_path: Path, no_program_starts: list[str]) -> None:
    logs = tmp_path / "app" / "logs"
    store = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
    proxy = AppProxy(FakeFactory(), autostart_timer=False)
    window = MainWindow(proxy, Preferences(), store=store, data_root=tmp_path, log_dir=logs)
    try:
        assert window.log_folder_action.isEnabled()
        window.log_folder_action.trigger()
        assert logs.is_dir()
        assert [Path(p) for p in no_program_starts] == [logs]
        (logs / LOG_NAME).write_text("x", "utf-8")
        assert window.report_sources.log_files() == [logs / LOG_NAME]
    finally:
        window.close()
        window.deleteLater()
        process_events()


def test_the_log_folder_item_with_a_relative_folder(
    tmp_path: Path, no_program_starts: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """``--log-dir L``: the item opens the complete path."""
    monkeypatch.chdir(tmp_path)
    run = applog.setup(Path("L"), console=False, hooks=False)
    proxy = AppProxy(FakeFactory(), autostart_timer=False)
    window = MainWindow(proxy, Preferences(), data_root=tmp_path, log_dir=run.log_dir)
    try:
        window.log_folder_action.trigger()
        [opened] = no_program_starts
        assert Path(opened).is_absolute() and Path(opened).samefile(tmp_path / "L")
    finally:
        run.close()
        window.close()
        window.deleteLater()
        process_events()
