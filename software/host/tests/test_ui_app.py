"""The entry point ``flopshot``, the app wiring and the real core with the simulated
controller. The safety scan of the UI source is in test_core_safety.py."""

from __future__ import annotations

import signal
import time
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
from ui_rig import process_events, qapp

from flopshot import applog
from flopshot.__main__ import build_parser, main
from flopshot.core import commands as cmd
from flopshot.core.app import CaptureApp, SessionParams
from flopshot.link.transport import TcpTransport
from flopshot.ui import app as ui_app
from flopshot.ui.bridge import AppProxy
from flopshot.ui.main_window import MainWindow
from flopshot.ui.preferences import Preferences

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")


def test_main_refuses_a_bad_controller_option(capsys: pytest.CaptureFixture[str]) -> None:
    """Without a controller option the connection page asks (test_ui_connection.py)."""
    with pytest.raises(SystemExit) as exc:
        main(["--port", " "])
    assert exc.value.code == 2
    assert "--port needs the name" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["--tcp", "localhost"])
    with pytest.raises(SystemExit):
        main(["--sim", "--port", "COM5"])
    assert main(["--env"]) == 0


@pytest.mark.parametrize("tcp", ["localhost:abc", "127.0.0.1:0", "127.0.0.1:70000", "h:"])
def test_tcp_needs_a_port_from_1_to_65535(tcp: str, capsys: pytest.CaptureFixture[str]) -> None:
    """Review ui-runtime 3: a bad port raised a ValueError in the UI thread, without a text."""
    with pytest.raises(SystemExit) as exc:
        main(["--tcp", tcp])
    assert exc.value.code == 2
    assert "port from 1 to 65535" in capsys.readouterr().err


def test_options_that_the_mode_ignores_give_a_warning(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ui_app, "run_app", lambda options: 0)
    assert main(["--sim", "--no-cameras", "--camera-a", "SN1"]) == 0
    out = capsys.readouterr().out
    assert "--no-cameras, --camera-a is ignored" in out
    assert main(["--port", "COM5", "--every", "5", "--seed", "2"]) == 0
    assert "--every, --seed is ignored without --sim" in capsys.readouterr().out
    assert main(["--sim", "--every", "5"]) == 0
    assert "ignored" not in capsys.readouterr().out


def test_a_factory_error_is_shown_in_the_window(tmp_path: Path) -> None:
    """Review ui-runtime 3 (inverted): make_factory with a bad port gave no message."""
    qapp()
    factory, _cleanup = ui_app.make_factory(ui_app.AppOptions(tcp="127.0.0.1:abc"))
    proxy = AppProxy(factory, autostart_timer=False)
    store = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
    window = MainWindow(proxy, Preferences(), store=store, data_root=tmp_path)
    try:
        assert window.start_with(SessionParams("s", tmp_path), Preferences())
        proxy.drain()
        assert proxy.state == "none"
        assert "ValueError" in window.messages.line.text()
        assert window.start_action.isEnabled()
    finally:
        QApplication.instance().removeEventFilter(window)  # type: ignore[union-attr]
        window.close()
        window.deleteLater()
        process_events()


def test_ctrl_c_in_the_console_ends_and_closes_the_window() -> None:
    """Review ui-runtime 4: Ctrl+C had no effect on the Qt app (the strobe stayed armed).
    The handler puts the end in the event loop; the window stops, ends and closes."""
    qapp()
    calls: list[str] = []

    class Window:
        def end_and_close(self, why: str) -> None:
            calls.append(why)

    old = ui_app.install_console_interrupt(Window())  # type: ignore[arg-type]
    try:
        handler = signal.getsignal(signal.SIGINT)
        assert callable(handler) and handler is not old
        handler(signal.SIGINT, None)  # as Python calls it for Ctrl+C (no real signal)
        assert calls == []  # the handler does no work itself: the event loop does it
        for _ in range(20):
            process_events()
            if calls:
                break
            time.sleep(0.01)
    finally:
        ui_app.restore_console_interrupt(old)
    assert calls == ["Ctrl+C in the console"]
    assert signal.getsignal(signal.SIGINT) is old


def test_parser_options() -> None:
    args = build_parser().parse_args(
        ["--port", "COM5", "--camera-a", "SN1", "--camera-b", "SN2", "--data-root", "D"]
    )
    assert (args.port, args.camera_a, args.camera_b, args.data_root) == (
        "COM5",
        "SN1",
        "SN2",
        Path("D"),
    )
    args = build_parser().parse_args(["--sim", "--every", "5", "--no-cameras"])
    assert args.sim and args.every == 5.0 and args.no_cameras


def test_main_passes_the_options_to_the_app(monkeypatch: pytest.MonkeyPatch) -> None:
    got: list[ui_app.AppOptions] = []
    monkeypatch.setattr(ui_app, "run_app", lambda options: got.append(options) or 0)
    assert main(["--tcp", "127.0.0.1:7878", "--no-cameras", "--data-root", "X"]) == 0
    assert got[0].tcp == "127.0.0.1:7878" and got[0].no_cameras
    assert got[0].data_root == Path("X") and not got[0].sim


def test_run_app_with_the_simulator(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    qapp()
    store = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(ui_app, "settings_store", lambda: store)
    monkeypatch.setattr(QApplication, "exec", lambda self: 0)
    closed: list[bool] = []
    real_factory = ui_app.make_factory

    def factory(options: ui_app.AppOptions, given_store: Any = None) -> Any:
        assert given_store is store  # run_app gives its preference store (camera rotations)
        make, cleanup = real_factory(options, given_store)
        return make, lambda: (cleanup(), closed.append(True))

    monkeypatch.setattr(ui_app, "make_factory", factory)
    store.setValue("vlm", '{"backend": "x", "api_key": "S1"}')
    options = ui_app.AppOptions(
        sim=True, start_dialog=False, data_root=tmp_path, log_dir=tmp_path / "logs"
    )
    assert ui_app.run_app(options) == 0
    assert closed == [True]
    # The log file of the run (issue #423): the header has the options and the settings.
    ((path,),) = applog.run_files(tmp_path / "logs")
    text = path.read_text(encoding="utf-8")
    assert "options: sim = True" in text and f"options: data_root = {tmp_path}" in text
    assert """settings: vlm = '{"backend": "x", "api_key": "<set>"}'""" in text
    assert text.endswith("End of the log.\n")
    assert applog.current() is None
    seen: list[MainWindow] = []
    for widget in QApplication.topLevelWidgets():
        if isinstance(widget, MainWindow):
            # The join of the log and the problem report: the window has the log folder, and
            # the report gets the log file of this run.
            assert widget.log_dir == tmp_path / "logs"
            assert path in widget.report_sources.log_files()
            QApplication.instance().removeEventFilter(widget)  # type: ignore[union-attr]
            widget.close()
            widget.deleteLater()
            seen.append(widget)
    assert len(seen) == 1
    process_events()


def test_an_error_at_the_start_is_in_the_log(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The log is closed when the error leaves ``run_app``, thus the hook does not see it."""
    store = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(ui_app, "settings_store", lambda: store)
    qapp()

    def factory(*_args: Any) -> Any:
        raise RuntimeError("no factory")

    monkeypatch.setattr(ui_app, "make_factory", factory)
    with pytest.raises(RuntimeError, match="no factory"):
        ui_app.run_app(ui_app.AppOptions(sim=True, log_dir=tmp_path / "logs"))
    ((path,),) = applog.run_files(tmp_path / "logs")
    text = path.read_text(encoding="utf-8")
    assert "CRITICAL MainThread flopshot.unexpected: The app stops" in text
    assert "RuntimeError: no factory" in text and "Traceback" in text


def test_a_full_disk_does_not_change_the_exit_code(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    store = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
    monkeypatch.setattr(ui_app, "settings_store", lambda: store)

    def fail(_handler: Any) -> None:
        raise OSError(28, "No space left on device")

    def window(*_args: Any) -> int:
        monkeypatch.setattr(applog._RunFileHandler, "close", fail)
        monkeypatch.setattr(applog._RunFileHandler, "flush", fail)
        return 0

    monkeypatch.setattr(ui_app, "_run_window", window)
    assert ui_app.run_app(ui_app.AppOptions(sim=True, log_dir=tmp_path / "logs")) == 0
    assert applog.current() is None
    assert "Traceback" not in capsys.readouterr().err


def test_main_passes_the_log_options(monkeypatch: pytest.MonkeyPatch) -> None:
    got: list[ui_app.AppOptions] = []
    monkeypatch.setattr(ui_app, "run_app", lambda options: got.append(options) or 0)
    assert main(["--sim"]) == 0
    assert (got[0].log_level, got[0].log_dir) == ("info", None)
    assert main(["--sim", "--log-level", "debug", "--log-dir", "L"]) == 0
    assert (got[1].log_level, got[1].log_dir) == ("debug", Path("L"))


def test_real_core_with_the_simulator(sim_setup: Any, tmp_path: Path) -> None:
    """The real CaptureApp, the simulated controller and the test cameras: a manual trigger
    gives a record that the main window shows. The sim_setup fixture fails the test if the
    controller received an arm command."""
    qapp()

    def factory(params: Any, listeners: Any) -> CaptureApp:
        transport = TcpTransport("127.0.0.1", sim_setup.server.port)
        return CaptureApp(params, transport, sim_setup.cameras, listeners=listeners)

    proxy = AppProxy(factory, autostart_timer=False)
    store = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
    window = MainWindow(proxy, Preferences(), store=store, data_root=tmp_path)
    window.confirm = lambda text: True  # type: ignore[method-assign]
    try:
        params = SessionParams("ui-sim", tmp_path, players=["Jordan"], club="7i", player="Jordan")
        assert window.start_with(params, Preferences())
        assert proxy.wait_worker(20.0)
        proxy.drain()
        assert proxy.running, window.messages.entries()
        _wait(
            proxy,
            lambda: (
                window.status_row.link_status is not None and window.status_row.link_status.ready
            ),
        )
        # The stop of the session start is confirmed (design 9.1): it cannot disarm the
        # simulator after test_ready().
        _wait(proxy, lambda: proxy.arm_state is not None and proxy.arm_state.state == "idle")
        sim_setup.server.controller.test_ready()  # simulator only: no arm command
        proxy.command(cmd.ManualTrigger())
        _wait(proxy, lambda: window.shown_number is not None, 15.0)
        assert window.verdict_bar.verdict_text in ("PASS", "FAIL")
        assert window.image_pair.views["a"].has_image
        assert window.radar_plot.series is not None and window.radar_plot.series.has_radar
        assert window.status_row.controller_label.text().startswith("Controller OK")
        assert window.end_session()
        assert proxy.wait_worker(30.0)
        proxy.drain()
        assert proxy.state == "none"
    finally:
        if proxy.state == "running":
            proxy.end_session()
            proxy.wait_worker(30.0)
        QApplication.instance().removeEventFilter(window)  # type: ignore[union-attr]
        window.close()
        window.deleteLater()
        process_events()


def _wait(proxy: AppProxy, condition: Any, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        proxy.drain()
        process_events()
        if condition():
            return
        time.sleep(0.02)
    pytest.fail("the condition did not become true")
