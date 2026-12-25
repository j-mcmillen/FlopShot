"""The Firmware tab over the real core (issue #195): the main window, the settings window and
the tab over a real ``CaptureApp`` and ``LinkClient`` with the simulated controller.

The update is the real ``update_firmware`` with the fake flasher (``SimFlasher``). The link of
the core uses ``GuardTransport``: it records each open and each write while the update has
the port. The hello record of the simulator loses its "sim" key on the way to the core, so
that the tab treats it as a real controller on the serial port "COM_TEST_FW" (no serial port
opens: the transport is TCP). No test opens a serial port or starts esptool.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from firmware_fakes import SimFlasher
from firmware_images import ImageSpec, merged_image
from PySide6.QtCore import QSettings
from test_core_safety import is_arm_command
from test_link_release import GuardTransport
from ui_rig import process_events, qapp

from flopshot.core.app import CaptureApp, SessionParams
from flopshot.firmware import Outcome, UpdateTiming
from flopshot.link.transport import TcpTransport
from flopshot.sim import SimServer, controller
from flopshot.ui import firmware_panel, settings_window
from flopshot.ui import firmware_view as fv
from flopshot.ui.bridge import AppProxy
from flopshot.ui.keys import Action, KeyAction
from flopshot.ui.main_window import MainWindow
from flopshot.ui.preferences import Preferences

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

FAST = UpdateTiming(
    hello_s=3.0,
    hello_try_s=0.3,
    request_s=1.0,
    console_s=0.3,
    release_s=0.05,
    reconnect_s=5.0,
    reopen_s=0.1,
)


class NoSimGuard(GuardTransport):
    """The guard transport of the core; the hello record of the simulator without "sim"."""

    def _read_some(self, timeout: float) -> bytes:
        data = super()._read_some(timeout)
        return data.replace(b', "sim": true', b"").replace(b',"sim":true', b"")


class Bench:
    """The main window over the real core, the simulator and the guard transport."""

    def __init__(self, tmp_path: Path) -> None:
        qapp()
        self.server = SimServer(port=0, seed=5)
        self.server.start()
        self.guard = NoSimGuard(self.server.port)
        guard = self.guard

        def factory(params: Any, listeners: Any) -> CaptureApp:
            return CaptureApp(
                params, guard, {}, listeners=listeners, link_options={"reconnect_s": 0.05}
            )

        self.proxy = AppProxy(factory, autostart_timer=False)
        store = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
        self.window = MainWindow(self.proxy, Preferences(), store=store, data_root=tmp_path)
        self.window.confirm = lambda text: True  # type: ignore[method-assign]
        self.window.show()
        self.control = self.window.firmware
        self.control.port_lookup = lambda _port: None  # no lookup in the system list
        self.control.transport_factory = lambda: TcpTransport("127.0.0.1", self.server.port)
        self.control.timing = FAST
        self.tmp_path = tmp_path

    def pump(self, done: Callable[[], bool] | None = None, *, seconds: float = 15.0) -> bool:
        """Run the queue of the proxy, the control and Qt: until ``done`` (False after
        ``seconds``), or for ``seconds`` without ``done``."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.proxy.drain()
            self.control.poll()
            process_events(1)
            if done is not None and done():
                return True
            time.sleep(0.01)
        return done is None

    def link_ready(self, fw: str | None = None) -> bool:
        s = self.proxy.link_status
        return s is not None and s.ready and (fw is None or (s.hello or {}).get("fw") == fw)

    def start(self) -> None:
        self.proxy.start_session(SessionParams("fw", self.tmp_path))
        assert self.pump(lambda: self.proxy.state == "running" and self.link_ready())
        arm = lambda: self.proxy.arm_state  # noqa: E731
        assert self.pump(lambda: arm() is not None and arm().state == "idle")
        path = self.tmp_path / "flopshot-0.7.0-merged.bin"
        path.write_bytes(merged_image(ImageSpec(version="0.7.0")))
        self.control.select_file(path)
        assert self.pump(lambda: not self.control.checking)
        assert self.control.image is not None

    def arm_lines(self) -> list[str]:
        return [ln for ln in self.server.controller.lines_received if is_arm_command(ln)]

    def close(self) -> None:
        if self.control.busy:
            self.control.cancel()
            self.control.wait_worker(15.0)
            self.pump(lambda: not self.control.busy)
        window = settings_window.find_settings(self.window)
        if window is not None:
            window.close()
        if self.proxy.state == "running":
            self.proxy.end_session()
            self.pump(lambda: self.proxy.state == "none", seconds=30.0)
        self.window.close_after_end = False
        self.window.close()
        qapp().removeEventFilter(self.window)
        self.window.deleteLater()
        process_events()
        self.server.close()


@pytest.fixture
def bench(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Bench]:
    monkeypatch.setattr(firmware_panel, "run_confirm_box", lambda box, update: True)
    b = Bench(tmp_path)
    try:
        yield b
    finally:
        b.close()
    assert b.arm_lines() == []


def test_an_update_from_the_tab_over_the_real_core(bench: Bench) -> None:
    """During the write: Ready (key and button), the bench arm, Stop, the end of the session
    and the close are refused or do nothing; no line reaches the port; no arm line reaches the
    simulator. After it: UPDATED, the core connects again to firmware 0.7.0."""
    bench.start()
    control, window = bench.control, bench.window
    go_on = threading.Event()

    class Held(SimFlasher):
        def write(self, port: str, path: Path, progress: Any) -> Any:
            go_on.wait(30.0)
            return super().write(port, path, progress)

    control.flasher = Held(bench.server)
    window.open_settings()
    process_events()
    settings = settings_window.find_settings(window)
    assert settings is not None and settings.firmware_tab is not None
    tab = settings.firmware_tab
    assert tab.state.text() == "CONNECTED" and tab.update_button.isEnabled(), tab.reasons.text()
    try:
        assert tab.ask_update() is True
        assert bench.pump(lambda: control.write_started)
        assert tab.state.text() == "RELEASED"
        bench.guard.forbidden.set()  # from here the port belongs to the update
        lines_before = len(bench.server.controller.lines_received)
        window.do_action(KeyAction(Action.READY))
        window.on_button(Action.READY)
        settings.strobe_tab.bench_button.setEnabled(True)
        settings.strobe_tab.ask_bench_arm()
        window.reconnect("controller")
        window.send_stop()
        window.end_session_from_menu()
        window.end_session()
        window.close()
        settings.close()
        settings.reject()
        bench.pump(seconds=0.5)
        assert bench.proxy.state == "running" and window.isVisible()
        assert settings.isVisible() and not settings.closed
        assert control.busy and bench.guard.violations == []
        assert len(bench.server.controller.lines_received) == lines_before
        arm = bench.proxy.arm_state
        assert arm is not None and not arm.can_arm and "firmware update" in arm.reason
    finally:
        bench.guard.forbidden.clear()
        go_on.set()
    assert bench.pump(lambda: not control.busy, seconds=30.0)
    assert control.result is not None and control.result.outcome is Outcome.UPDATED
    assert tab.outcome.text() == "UPDATED" and tab.app_note.text() == fv.NEW_SESSION_TEXT
    assert bench.pump(lambda: bench.link_ready("0.7.0"))
    assert bench.pump(lambda: tab.state.text() == "CONNECTED")
    assert tab.version.text() == f"0.7.0 (protocol {controller.PROTO})"
    assert bench.guard.violations == [] and bench.arm_lines() == []


def test_a_controller_that_does_not_come_back_does_not_stay_released(bench: Bench) -> None:
    """The take-back ends RELEASED in the tab and in the status row at once, also when the
    controller does not come back (the simulator closes at the write)."""
    bench.start()
    control = bench.control
    control.flasher = SimFlasher(bench.server, dead=True)
    control.timing = UpdateTiming(
        hello_s=3.0,
        hello_try_s=0.3,
        request_s=1.0,
        console_s=0.3,
        release_s=0.05,
        reconnect_s=0.5,
        reopen_s=0.1,
    )
    bench.window.open_settings()
    process_events()
    settings = settings_window.find_settings(bench.window)
    assert settings is not None and settings.firmware_tab is not None
    tab = settings.firmware_tab
    assert tab.ask_update() is True
    assert bench.pump(lambda: not control.busy, seconds=30.0)
    assert control.result is not None and control.result.outcome is Outcome.NOT_CONFIRMED
    bench.pump(seconds=0.3)
    status = bench.proxy.link_status
    assert status is not None and not status.released and not status.connected
    assert tab.state.text() == "NOT CONNECTED"
    assert "RELEASED" not in bench.window.status_row.controller_label.text()
