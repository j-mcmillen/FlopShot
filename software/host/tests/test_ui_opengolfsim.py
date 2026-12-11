"""The OpenGolfSim tab of the settings window (ui/opengolfsim_panel.py, issue #61).

Qt runs offscreen. Most tests use the main window over the fake app (``ui_rig.UiRig``): the
test emits ``OpenGolfSimStatus`` as the core does. The last test uses the real ``CaptureApp``
with the simulated controller and a fake OpenGolfSim server on a free port: no test sends
anything to port 3111.
"""

from __future__ import annotations

import json
import shutil
import socket
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtCore import QSettings
from ui_rig import (
    UiRig,
    process_events,
    qapp,
    qt_objects_end_in_the_ui_thread,  # noqa: F401 (autouse)
)

from flopshot.core import commands as cmd
from flopshot.core.app import CaptureApp, SessionParams
from flopshot.core.outputs import OpenGolfSimStatus
from flopshot.link.transport import TcpTransport
from flopshot.output.shotvalues import NOTE_HLA_ZERO, NOTE_SPIN_MODEL
from flopshot.runner.simulate import SimSetup
from flopshot.ui import opengolfsim_settings as ogs
from flopshot.ui import settings_window
from flopshot.ui.app import AppOptions, start_opengolfsim
from flopshot.ui.bridge import AppProxy
from flopshot.ui.main_window import MainWindow
from flopshot.ui.opengolfsim_panel import OpenGolfSimTab
from flopshot.ui.preferences import Preferences

EXAMPLE_ANALYSIS = (
    Path(__file__).resolve().parents[2]
    / "docs"
    / "examples"
    / "shot-record"
    / "2026-12-20_143005_example"
    / "records"
    / "0001_shot"
    / "analysis.json"
)


def status(
    state: str,
    *,
    enabled: bool = True,
    connected: bool = False,
    text: str = "",
    host: str = "127.0.0.1",
    port: int = 3111,
    **kwargs: Any,
) -> OpenGolfSimStatus:
    """An ``OpenGolfSimStatus`` as the core sends it."""
    return OpenGolfSimStatus(1, enabled, connected, host, port, state, text, **kwargs)


def ogs_commands(rig: UiRig) -> list[Any]:
    return [
        c for c in rig.fake_app.commands if isinstance(c, cmd.SetOpenGolfSim | cmd.TestOpenGolfSim)
    ]


def open_tab(window: MainWindow) -> OpenGolfSimTab:
    window.open_opengolfsim()
    process_events()
    found = settings_window.find_settings(window)
    assert found is not None and found.opengolfsim_tab is not None
    assert found.tabs.currentWidget() is found.opengolfsim_tab
    return found.opengolfsim_tab


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    with UiRig(tmp_path) as r:
        yield r
        found = settings_window.find_settings(r.window)
        if found is not None:
            found.close()


def connect(tab: OpenGolfSimTab, host: str = "127.0.0.1", port: str = "3111") -> None:
    tab.host.setText(host)
    tab.port.setText(port)
    tab.connect_button.click()
    process_events()


# ---------------------------------------------------------------- start and the controls


def test_the_tab_starts_off_with_the_defaults_and_the_app_connects_by_itself_never(
    rig: UiRig,
) -> None:
    rig.start()
    tab = open_tab(rig.window)
    assert ogs_commands(rig) == []  # no automatic connect without --opengolfsim
    assert tab.host.text() == "127.0.0.1"
    assert tab.port.text() == "3111"
    assert tab.connect_button.text() == "Connect"
    assert not tab.connect_button.isChecked()
    assert tab.badge.text() == "OFF"
    assert tab.estimated.isChecked()  # most shots are estimated today
    assert "estimated" in tab.estimated.toolTip()
    assert tab.spin.currentText() == "Do not send"
    assert not tab.spin_rpm.isEnabled()
    assert not tab.test_button.isEnabled()
    live = tab.findChild(type(tab.badge), "ogs_live_note")
    assert live is not None and live.text() == ogs.LIVE_NOT_SENT_YET_TEXT
    assert "flopshot-opengolfsim-send" in live.text()
    assert "Select a club" in tab.findChild(type(tab.badge), "ogs_spin_hint").text()


def test_connect_sends_the_config_of_the_fields_and_disconnect_turns_it_off(
    rig: UiRig,
) -> None:
    rig.start()
    tab = open_tab(rig.window)
    tab.estimated.setChecked(False)
    tab.spin.setCurrentIndex(tab.spin.findData("default"))
    assert tab.spin_rpm.isEnabled()
    tab.spin_rpm.setValue(2800)
    connect(tab, " localhost ", "4000")
    (sent,) = [c for c in ogs_commands(rig) if c.config.enabled]
    config = sent.config
    assert (config.host, config.port) == ("localhost", 4000)
    assert config.allow_estimated is False
    assert config.spin_if_none == "default"
    assert config.spin_default_rpm == 2800.0
    assert tab.connect_button.text() == "Disconnect"
    assert tab.connect_button.isChecked()
    assert not tab.host.isEnabled() and not tab.port.isEnabled()  # locked while on
    assert tab.badge.text() == "CONNECTING"

    rig.clear_sent()
    tab.connect_button.click()
    process_events()
    (off,) = ogs_commands(rig)
    assert isinstance(off, cmd.SetOpenGolfSim) and off.config.enabled is False
    assert (off.config.host, off.config.port) == ("localhost", 4000)
    assert tab.connect_button.text() == "Connect"
    assert tab.host.isEnabled()
    assert tab.badge.text() == "OFF"


@pytest.mark.parametrize(
    ("host", "port", "words"),
    [
        ("127.0.0.1", "abc", "port"),
        ("127.0.0.1", "0", "port"),
        ("127.0.0.1", "70000", "port"),
        ("127.0.0.1", "", "port"),
        ("   ", "3111", "host"),
    ],
)
def test_a_bad_host_or_port_sends_nothing_and_shows_the_error(
    rig: UiRig, host: str, port: str, words: str
) -> None:
    rig.start()
    tab = open_tab(rig.window)
    connect(tab, host, port)
    assert ogs_commands(rig) == []
    assert words in tab.field_error.text()
    assert "Nothing is sent" in tab.field_error.text()
    assert not tab.field_error.isHidden()
    assert tab.connect_button.text() == "Connect"
    assert not tab.connect_button.isChecked()
    # A good value then goes, and the error goes away.
    connect(tab)
    assert len(ogs_commands(rig)) == 1
    assert tab.field_error.text() == ""
    assert tab.field_error.isHidden()


def test_a_switch_while_connected_sends_the_new_rule_at_once(rig: UiRig) -> None:
    rig.start()
    tab = open_tab(rig.window)
    connect(tab, "127.0.0.1", "3999")
    rig.clear_sent()
    tab.estimated.setChecked(False)
    tab.spin.setCurrentIndex(tab.spin.findData("zero"))
    process_events()
    first, second = ogs_commands(rig)
    assert first.config.enabled and first.config.allow_estimated is False
    assert second.config.spin_if_none == "zero"
    # The endpoint stays: the output keeps its connection (OpenGolfSimBridge.configure).
    assert {(c.config.host, c.config.port) for c in (first, second)} == {("127.0.0.1", 3999)}
    assert not tab.spin_rpm.isEnabled()


def test_a_switch_while_off_sends_nothing(rig: UiRig) -> None:
    rig.start()
    tab = open_tab(rig.window)
    tab.estimated.setChecked(False)
    tab.spin.setCurrentIndex(tab.spin.findData("default"))
    process_events()
    assert ogs_commands(rig) == []


# ---------------------------------------------------------------- the status area


def test_the_status_area_shows_each_connection_state_and_the_test_button_follows(
    rig: UiRig,
) -> None:
    rig.start()
    tab = open_tab(rig.window)
    connect(tab)
    rig.emit(status("connecting", text="OpenGolfSim 127.0.0.1:3111: connecting..."))
    assert tab.badge.text() == "CONNECTING"
    assert not tab.test_button.isEnabled()

    rig.emit(status("connected", connected=True, text="OpenGolfSim connected (127.0.0.1:3111)."))
    assert tab.badge.text() == "CONNECTED"
    assert "Connected to OpenGolfSim at 127.0.0.1:3111" in tab.detail.text()
    assert tab.test_button.isEnabled()

    text = "OpenGolfSim disconnected: connection refused."
    rig.emit(status("disconnected", text=text, last_error=text))
    assert tab.badge.text() == "DISCONNECTED"
    assert "connection refused" in tab.detail.text()
    assert "tries again" in tab.detail.text()
    assert "15 s" in tab.detail.text()
    assert not tab.test_button.isEnabled()
    assert tab.error.text() == text

    rig.emit(status("connected", connected=True))
    assert tab.test_button.isEnabled()
    # A send failure that loses the connection ("error", not connected) shows it as lost.
    failed = "OpenGolfSim: send failed (not sent): connection reset."
    rig.emit(status("error", text=failed, last_error=failed))
    assert tab.badge.text() == "DISCONNECTED"
    assert not tab.test_button.isEnabled()

    tab.connect_button.click()  # Disconnect
    rig.emit(status("disabled", enabled=False, text="OpenGolfSim output is off."))
    assert tab.badge.text() == "OFF"
    assert not tab.test_button.isEnabled()


def test_the_badge_colour_is_the_style_of_the_app(rig: UiRig) -> None:
    from flopshot.ui import style

    rig.start()
    tab = open_tab(rig.window)
    assert style.MUTED in tab.badge.styleSheet()
    connect(tab)
    assert style.WARNING in tab.badge.styleSheet()
    rig.emit(status("connected", connected=True))
    assert style.OK in tab.badge.styleSheet()
    rig.emit(status("disconnected", text="OpenGolfSim disconnected: timed out."))
    assert style.FAIL in tab.badge.styleSheet()


def test_the_test_shot_goes_only_while_connected_and_its_values_are_shown(rig: UiRig) -> None:
    rig.start()
    tab = open_tab(rig.window)
    connect(tab)
    rig.clear_sent()
    assert rig.window.opengolfsim.send_test_shot() is False  # not connected yet
    assert ogs_commands(rig) == []
    assert "not connected" in tab.notice.text()

    rig.emit(status("connected", connected=True))
    assert "real shot" in tab.test_button.toolTip()
    tab.test_button.click()
    process_events()
    (test,) = ogs_commands(rig)
    assert isinstance(test, cmd.TestOpenGolfSim)
    assert test.shot == ogs.TEST_SHOT
    assert "real shot" in tab.notice.text()
    shown = "150.0 mph (67.1 m/s), VLA 12.5°, HLA 0.0°, spin 2500 rpm, spin axis 0.0°"
    assert shown in tab.findChild(type(tab.badge), "ogs_test_text").text()

    rig.emit(status("sent", connected=True, text="OpenGolfSim: sent: shot echoed."))
    assert tab.last_shot.text() == f"Test shot: {shown}. OpenGolfSim: shot echoed."
    result = {"carry": 212.2, "total": 230.6, "lateral": 0.0}
    rig.emit(
        status("sent", connected=True, text="OpenGolfSim: sent: shot echoed.", last_result=result)
    )
    assert tab.result.text() == "carry 212.2, total 230.6, lateral 0"


def test_a_sent_record_shows_its_values_and_the_notes(rig: UiRig, tmp_path: Path) -> None:
    rig.start()
    session = tmp_path / "session"
    folder = session / "records" / "0003_shot"
    folder.mkdir(parents=True)
    shutil.copy(EXAMPLE_ANALYSIS, folder / "analysis.json")
    rig.fake_app.session = SimpleNamespace(folder=session)
    tab = open_tab(rig.window)
    connect(tab)
    notes = (NOTE_HLA_ZERO, NOTE_SPIN_MODEL)
    rig.emit(
        status(
            "sent",
            connected=True,
            text=f"OpenGolfSim record 3: sent: shot echoed; {'; '.join(notes)}.",
            last_sent_record=3,
            notes=notes,
        )
    )
    text = tab.last_shot.text()
    assert text.startswith("Record 3: 117.0 mph (52.3 m/s), VLA 17.8°, HLA -1.6°, spin 7100 rpm")
    assert "direction not measured: sent as 0" in text
    assert "spin model" in text
    assert "OpenGolfSim: shot echoed" in text


def test_a_refused_shot_shows_its_reason(rig: UiRig) -> None:
    rig.start()
    tab = open_tab(rig.window)
    connect(tab)
    assert tab.refusal.text() == "none"
    no_spin = "OpenGolfSim record 4 not sent: the spin rate is none: no spin: select a club."
    rig.emit(status("skipped", connected=True, text=no_spin, last_refusal=no_spin))
    assert tab.refusal.text() == no_spin
    assert tab.badge.text() == "CONNECTED"  # a refusal does not change the connection
    no_file = "OpenGolfSim record 5 not sent: no live analysis result (analysis.json)."
    rig.emit(status("skipped", connected=True, text=no_file, last_refusal=no_file))
    assert tab.refusal.text() == no_file


@pytest.mark.parametrize(
    ("host", "remote"),
    [
        ("127.0.0.1", False),
        ("localhost", False),
        ("::1", False),
        ("127.0.0.5", False),
        ("192.168.1.20", True),
        ("golf-pc", True),
    ],
)
def test_a_host_that_is_not_this_computer_gives_a_warning_but_is_not_blocked(
    rig: UiRig, host: str, remote: bool
) -> None:
    rig.start()
    tab = open_tab(rig.window)
    tab.host.setText(host)
    process_events()
    assert tab.remote.isHidden() is not remote
    assert "another computer" in tab.remote.text()
    connect(tab, host, "3111")
    (sent,) = ogs_commands(rig)
    assert sent.config.host == host


# ---------------------------------------------------------------- sessions, store and option


def test_connect_without_a_session_waits_for_the_session(rig: UiRig) -> None:
    tab = open_tab(rig.window)
    connect(tab)
    assert tab.badge.text() == "NO SESSION"
    assert "connects when a session starts" in tab.detail.text()
    rig.start()
    (sent,) = ogs_commands(rig)
    assert sent.config.enabled
    assert tab.badge.text() == "CONNECTING"


def test_the_output_stays_on_for_the_next_session_of_the_run(rig: UiRig) -> None:
    rig.start()
    tab = open_tab(rig.window)
    connect(tab)
    rig.emit(status("connected", connected=True))
    rig.proxy.end_session()
    rig.proxy.wait_worker(5.0)
    rig.drain()
    assert tab.badge.text() == "NO SESSION"
    rig.start("second")
    (sent,) = ogs_commands(rig)
    assert sent.config.enabled


def test_the_settings_are_stored_but_never_the_on_state(tmp_path: Path) -> None:
    with UiRig(tmp_path) as first:
        first.start()
        tab = open_tab(first.window)
        tab.estimated.setChecked(False)
        tab.spin.setCurrentIndex(tab.spin.findData("default"))
        tab.spin_rpm.setValue(3500)
        connect(tab, "192.168.1.20", "4100")
        assert first.window.opengolfsim.wanted
        settings_window.find_settings(first.window).close()
    stored = json.loads(
        str(QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat).value(ogs.STORE_KEY))
    )
    assert "enabled" not in stored and "wanted" not in stored
    with UiRig(tmp_path) as second:  # the same store: the next start of the app
        second.start()
        assert ogs_commands(second) == []
        tab = open_tab(second.window)
        assert (tab.host.text(), tab.port.text()) == ("192.168.1.20", "4100")
        assert not tab.estimated.isChecked()
        assert tab.spin.currentData() == "default"
        assert tab.spin_rpm.value() == 3500
        assert tab.connect_button.text() == "Connect"
        assert tab.badge.text() == "OFF"
        settings_window.find_settings(second.window).close()


def test_damaged_stored_settings_give_the_defaults() -> None:
    assert ogs.settings_from_text("{not json") == ogs.OgsSettings()
    bad = json.dumps({"host": "", "port": 0, "spin_if_none": "x", "spin_default_rpm": 99999})
    assert ogs.settings_from_text(bad) == ogs.OgsSettings()


def test_the_option_opengolfsim_shows_the_output_on_and_connects_at_the_session_start(
    rig: UiRig,
) -> None:
    start_opengolfsim(rig.window, AppOptions(sim=True, opengolfsim=True, opengolfsim_port=4002))
    tab = open_tab(rig.window)
    assert tab.connect_button.text() == "Disconnect"
    assert tab.port.text() == "4002"
    assert tab.badge.text() == "NO SESSION"
    assert any("--opengolfsim" in str(e) for e in rig.window.messages.entries())
    rig.start()
    (sent,) = ogs_commands(rig)
    assert sent.config.enabled and (sent.config.host, sent.config.port) == ("127.0.0.1", 4002)
    rig.emit(status("connected", connected=True, port=4002))
    assert tab.badge.text() == "CONNECTED"
    assert tab.test_button.isEnabled()


def test_without_the_option_nothing_is_sent_at_the_session_start(rig: UiRig) -> None:
    start_opengolfsim(rig.window, AppOptions(sim=True))
    rig.start()
    assert ogs_commands(rig) == []
    assert not rig.window.opengolfsim.wanted


def test_the_entry_point_checks_the_opengolfsim_options(capsys: pytest.CaptureFixture[str]) -> None:
    from flopshot.__main__ import build_parser, ignored_options, main

    with pytest.raises(SystemExit) as exit_info:
        main(["--sim", "--opengolfsim", "--opengolfsim-port", "0"])
    assert exit_info.value.code == 2
    assert "--opengolfsim-host/--opengolfsim-port" in capsys.readouterr().err
    args = build_parser().parse_args(["--sim", "--opengolfsim-host", "10.0.0.2"])
    assert any("ignored without --opengolfsim" in t for t in ignored_options(args))


# ---------------------------------------------------------------- the full round


class FakeOpenGolfSim:
    """A TCP server on a free port that answers as OpenGolfSim: the echo of each shot."""

    def __init__(self) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(4)
        self.sock.settimeout(0.05)
        self.port = int(self.sock.getsockname()[1])
        self.messages: list[dict[str, Any]] = []
        self.opened = 0
        self.closed = 0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            with self._lock:
                self.opened += 1
            threading.Thread(target=self._read, args=(conn,), daemon=True).start()

    def _read(self, conn: socket.socket) -> None:
        buf = b""
        with conn:
            conn.settimeout(0.05)
            while not self._stop.is_set():
                try:
                    chunk = conn.recv(4096)
                except TimeoutError:
                    continue
                except OSError:
                    break
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    message = json.loads(line)
                    with self._lock:
                        self.messages.append(message)
                    if message.get("type") == "shot":
                        echo = {"type": "shot", "shot": message["shot"]}
                        conn.sendall(json.dumps(echo).encode() + b"\n")
        with self._lock:
            self.closed += 1

    def shots(self) -> list[dict[str, Any]]:
        with self._lock:
            return [m for m in self.messages if m.get("type") == "shot"]

    def close(self) -> None:
        self._stop.set()
        self.sock.close()
        self._thread.join(2.0)


def wait_for(
    proxy: AppProxy, condition: Callable[[], bool], what: str, timeout: float = 15.0
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        proxy.drain()
        process_events()
        if condition():
            return
        time.sleep(0.02)
    pytest.fail(f"not true after {timeout} s: {what}")


def test_connect_test_shot_and_disconnect_with_the_real_core_and_a_fake_server(
    tmp_path: Path, sim_setup: SimSetup
) -> None:
    qapp()
    server = FakeOpenGolfSim()

    def factory(params: Any, listeners: Any) -> CaptureApp:
        transport = TcpTransport("127.0.0.1", sim_setup.server.port)
        return CaptureApp(
            params,
            transport,
            sim_setup.cameras,
            listeners=listeners,
            link_options={"reconnect_s": 0.2},
        )

    proxy = AppProxy(factory, autostart_timer=False)
    store = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
    window = MainWindow(proxy, Preferences(), store=store, data_root=tmp_path)
    window.confirm = lambda text: True  # type: ignore[method-assign]
    window.show()
    try:
        params = SessionParams("ogs", tmp_path, players=("Justin",), club="7i", player="Justin")
        assert window.start_with(params, Preferences(players=["Justin"]))
        wait_for(proxy, lambda: proxy.running, "session running", 60.0)
        tab = open_tab(window)
        assert server.opened == 0  # nothing connects before Connect

        connect(tab, "127.0.0.1", str(server.port))
        wait_for(proxy, lambda: tab.badge.text() == "CONNECTED", "CONNECTED in the tab")
        assert server.opened == 1
        assert tab.test_button.isEnabled()

        tab.test_button.click()
        wait_for(proxy, lambda: len(server.shots()) == 1, "the test shot at the server")
        shot = server.shots()[0]["shot"]
        assert shot["ballSpeed"] == 150.0 and shot["verticalLaunchAngle"] == 12.5
        assert shot["spinSpeed"] == 2500.0
        wait_for(proxy, lambda: tab.last_shot.text().startswith("Test shot: 150.0 mph"), "shown")

        tab.connect_button.click()  # Disconnect
        wait_for(proxy, lambda: server.closed == 1, "the connection closed at the server")
        wait_for(proxy, lambda: tab.badge.text() == "OFF", "OFF in the tab")
        assert not tab.test_button.isEnabled()
        assert server.opened == 1
    finally:
        found = settings_window.find_settings(window)
        if found is not None:
            found.close()
        if proxy.state == "running":
            window.send_stop()
            proxy.end_session()
        proxy.wait_worker(60.0)
        proxy.drain()
        window.close_after_end = False
        window.close()
        qapp().removeEventFilter(window)
        window.deleteLater()
        process_events()
        server.close()
