"""The entry point ``flopshot``, the app wiring, the real core with the simulated controller,
and the safety rule of the UI (it never contains an arm command)."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
from test_core_safety import _string_constants, is_arm_command
from ui_rig import process_events, qapp

from flopshot.__main__ import build_parser, main
from flopshot.core import commands as cmd
from flopshot.core.app import CaptureApp, SessionParams
from flopshot.link.transport import TcpTransport
from flopshot.ui import app as ui_app
from flopshot.ui.bridge import AppProxy
from flopshot.ui.main_window import MainWindow
from flopshot.ui.preferences import Preferences

UI = Path(__file__).resolve().parents[1] / "src" / "flopshot" / "ui"


def test_no_arm_command_text_in_the_ui() -> None:
    files = sorted(UI.rglob("*.py"))
    assert len(files) > 10
    found = [
        f"{p.name}:{line}: {text!r}"
        for p in files
        for line, text in _string_constants(p)
        if is_arm_command(text)
    ]
    assert found == []


def test_the_ui_sends_no_link_command_itself() -> None:
    """The UI talks to the core only: no link, no transport request in its code."""
    for path in UI.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert ".request(" not in text, path.name
        assert "LinkClient" not in text, path.name


def test_main_needs_a_controller_option(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main([])
    assert exc.value.code == 2
    assert "--sim, --port PORT or --tcp HOST:PORT" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["--tcp", "localhost"])
    with pytest.raises(SystemExit):
        main(["--sim", "--port", "COM5"])
    assert main(["--env"]) == 0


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

    def factory(options: ui_app.AppOptions) -> Any:
        make, cleanup = real_factory(options)
        return make, lambda: (cleanup(), closed.append(True))

    monkeypatch.setattr(ui_app, "make_factory", factory)
    options = ui_app.AppOptions(sim=True, start_dialog=False, data_root=tmp_path)
    assert ui_app.run_app(options) == 0
    assert closed == [True]
    for widget in QApplication.topLevelWidgets():
        if isinstance(widget, MainWindow):
            QApplication.instance().removeEventFilter(widget)  # type: ignore[union-attr]
            widget.close()
            widget.deleteLater()
    process_events()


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
        params = SessionParams("ui-sim", tmp_path, players=["Justin"], club="7i", player="Justin")
        assert window.start_with(params, Preferences())
        assert proxy.wait_worker(20.0)
        proxy.drain()
        assert proxy.running, window.messages.entries()
        _wait(proxy, lambda: window.status_row.link is not None and window.status_row.link.ready)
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
