"""The stored connection and the start without ``--sim``, ``--port`` and ``--tcp`` (issue
#422, ui/connection.py). No test opens a real port or a real camera, or uses the real settings
file of the app."""

from __future__ import annotations

import logging
import sys
import time
import types
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication, QDialog
from test_core_safety import is_arm_command
from ui_rig import process_events, qapp

from flopshot.__main__ import main
from flopshot.cameras.assignment import DeviceFinder, matches
from flopshot.cameras.devices import CameraDevice
from flopshot.cameras.identity import CameraIdentity
from flopshot.core.app import SessionParams
from flopshot.ui import app as ui_app
from flopshot.ui.app import AppOptions
from flopshot.ui.connection import (
    SAME_CAMERA_TEXT,
    Connection,
    PortInfo,
    apply_connection,
    camera_option,
    list_cameras,
    list_ports,
    load_connection,
    port_changed_text,
    same_camera,
    save_connection,
)
from flopshot.ui.main_window import MainWindow
from flopshot.ui.preferences import Preferences

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

PATH = r"PCIROOT(0)#PCI(1400)#USBROOT(0)#USB(2)"
SERIAL = Connection(
    "serial",
    port="COM5",
    port_usb_id="303A:1001",
    camera_a=CameraIdentity("usb-serial", "SN0001"),
    camera_b=CameraIdentity("usb-path", PATH),
    camera_mode="trigger",
)


class DictStore:
    def __init__(self, values: dict[str, Any] | None = None) -> None:
        self.values = dict(values or {})

    def value(self, key: str, defaultValue: Any = None) -> Any:  # noqa: N803 (Qt name)
        return self.values.get(key, defaultValue)

    def setValue(self, key: str, value: Any) -> None:  # noqa: N802 (Qt name)
        self.values[key] = value

    def sync(self) -> None: ...


def ini(path: Path) -> QSettings:
    return QSettings(str(path / "ui.ini"), QSettings.Format.IniFormat)


# --- The store ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "connection",
    [
        SERIAL,
        Connection("sim"),
        Connection("tcp", tcp="127.0.0.1:7878"),
        Connection("sim", port="COM5", port_usb_id="303A:1001", tcp="[::1]:7878"),
        Connection("serial", port="/dev/ttyACM0", camera_b=CameraIdentity("usb-serial", "a, b")),
    ],
)
def test_the_stored_connection_is_read_again(connection: Connection, tmp_path: Path) -> None:
    store = DictStore()
    save_connection(store, connection)
    assert load_connection(store) == connection
    save_connection(ini(tmp_path), connection)
    assert load_connection(ini(tmp_path)) == connection


def test_the_keys_of_the_store() -> None:
    store = DictStore()
    save_connection(store, SERIAL)
    assert store.values == {
        "connection/controller": "serial",
        "connection/port": "COM5",
        "connection/port_usb_id": "303A:1001",
        "connection/tcp": "",
        "connection/camera_a": "SN0001",
        "connection/camera_a_kind": "usb-serial",
        "connection/camera_b": PATH,
        "connection/camera_b_kind": "usb-path",
        "connection/camera_mode": "trigger",
    }
    save_connection(store, Connection("sim"))  # no value of the earlier connection stays
    assert load_connection(store) == Connection("sim")


def test_nothing_stored_gives_none_without_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    assert load_connection(None) is None
    assert load_connection(DictStore()) is None
    assert load_connection(DictStore({"connection/controller": ""})) is None
    save_connection(None, SERIAL)
    assert not caplog.records


@pytest.mark.parametrize(
    "damage",
    [
        {"controller": "usb"},
        {"controller": 7},
        {"port": ""},
        {"port": ["COM5", "COM6"]},
        {"controller": "tcp", "tcp": ""},
        {"camera_a_kind": "name"},
        {"camera_a_kind": ""},
        {"camera_b": ""},
        {"camera_b": "sn0001", "camera_b_kind": "usb-serial"},
        {"camera_mode": "fast"},
    ],
)
def test_a_damaged_value_gives_none_and_a_warning(
    damage: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    store = DictStore()
    save_connection(store, SERIAL)
    store.values.update({f"connection/{k}": v for k, v in damage.items()})
    with caplog.at_level(logging.WARNING):
        assert load_connection(store) is None
    assert "damaged" in caplog.text


@pytest.mark.parametrize("tcp", ["localhost", "h:70000", "h:"])
def test_a_damaged_tcp_address_gives_none(tcp: str, caplog: pytest.LogCaptureFixture) -> None:
    store = DictStore()
    save_connection(store, Connection("tcp", tcp=tcp))
    assert "port from 1 to 65535" in (ui_app.tcp_error(tcp) or "")
    assert ui_app.stored_connection(store) is None
    assert "damaged" in caplog.text
    good = Connection("tcp", tcp="127.0.0.1:7878")
    save_connection(store, good)
    assert ui_app.stored_connection(store) == good


def test_a_damaged_file_gives_none(tmp_path: Path) -> None:
    (tmp_path / "ui.ini").write_text("[connection]\ncontroller=serial\nport=COM5, COM6\n")
    assert load_connection(ini(tmp_path)) is None
    (tmp_path / "ui.ini").write_bytes(b"[connection\x00\xff\ncontroller==\n=\n")
    assert load_connection(ini(tmp_path)) is None


# --- The lists ---------------------------------------------------------------------------


def port(
    device: str, vid: int | None = None, pid: int | None = None, text: str | None = "x"
) -> Any:
    return SimpleNamespace(device=device, vid=vid, pid=pid, description=text)


def test_the_list_of_the_ports() -> None:
    listed = [port("COM10", 0x1A86, 0x7523), port("COM5", 0x303A, 0x1001), port("COM1", text=None)]
    assert list_ports(lambda: listed) == [
        PortInfo("COM1", "", None),
        PortInfo("COM5", "x", "303A:1001"),
        PortInfo("COM10", "x", "1A86:7523"),
    ]


def test_an_error_of_the_port_list_gives_an_empty_list(caplog: pytest.LogCaptureFixture) -> None:
    def broken() -> list[Any]:
        raise OSError("no list")

    assert list_ports(broken) == []
    assert "no list" in caplog.text


def test_the_port_list_uses_pyserial(monkeypatch: pytest.MonkeyPatch) -> None:
    import serial.tools.list_ports as pyserial

    monkeypatch.setattr(pyserial, "comports", lambda: [port("COM7")])
    assert [p.device for p in list_ports()] == ["COM7"]


def test_the_warning_for_a_port_with_other_usb_numbers() -> None:
    same = [PortInfo("COM5", "", "303a:1001")]
    other = [PortInfo("COM4", "", "303A:1001"), PortInfo("COM5", "", "1A86:7523")]
    assert port_changed_text(SERIAL, same) is None
    text = port_changed_text(SERIAL, other)
    assert text is not None and "1A86:7523" in text and "303A:1001" in text
    assert "no USB numbers" in (port_changed_text(SERIAL, [PortInfo("COM5", "", None)]) or "")
    assert port_changed_text(SERIAL, []) is None  # the page shows that the port is not there
    assert port_changed_text(Connection("serial", port="COM5"), other) is None
    assert port_changed_text(Connection("sim", port="COM5", port_usb_id="1:2"), other) is None


def test_the_list_of_the_cameras_and_their_selection_texts() -> None:
    def link(number: int) -> str:
        return rf"\\?\usb#vid_32e4&pid_9281&mi_00#7&{number}&0&0000#{{e5323777}}\global"

    def row(number: int, parent: str, paths: list[str]) -> dict[str, Any]:
        return {
            "instance_id": rf"USB\VID_32E4&PID_9281&MI_00\7&{number}&0&0000",
            "parent": rf"USB\VID_32E4&PID_9281\{parent}",
            "parent_location_paths": paths,
        }

    finder = DeviceFinder(
        list_dshow=lambda: [],
        list_msmf=lambda: [
            SimpleNamespace(index=i, name="USB Camera", symbolic_link=link(i)) for i in range(3)
        ],
        list_pnp=lambda: [row(0, "SN0001", [PATH]), row(1, "5&2C&0&3", [PATH + "#USB(3)"])],
        windows=True,
    )
    found = list_cameras(finder)
    assert found.errors == () and found.identities_known and not found.failed
    devices = found.devices
    options = [camera_option(d) for d in devices]
    assert [o.identity and (o.identity.kind, o.identity.value) for o in options] == [
        ("usb-serial", "SN0001"),
        ("usb-path", PATH + "#USB(3)"),
        ("usb-path", r"USB\VID_32E4&PID_9281&MI_00\7&2&0&0000"),  # not in the PnP list
    ]
    for device, option in zip(devices, options, strict=True):
        assert option.selection is not None and option.selection in option.label
        assert [d for d in devices if matches(d, option.selection)] == [device]


def test_a_camera_without_an_identity_cannot_be_selected() -> None:
    option = camera_option(CameraDevice(number=0, name="OpenCV index 0"))
    assert option.identity is None and option.selection is None


def test_an_error_of_the_camera_list_goes_to_the_log(caplog: pytest.LogCaptureFixture) -> None:
    def broken() -> list[Any]:
        raise OSError("no COM")

    finder = DeviceFinder(broken, broken, broken, windows=True)
    got = list_cameras(finder)
    assert "no COM" in caplog.text
    # The page gets the errors too: the log is not visible with flopshot-app.
    assert got.devices == [] and got.failed and not got.identities_known
    assert got.errors == ("DirectShow: OSError: no COM", "Media Foundation: OSError: no COM")
    got = list_cameras(DeviceFinder(broken, lambda: [], lambda: [], windows=True))
    assert not got.failed and got.identities_known and len(got.errors) == 1
    got = list_cameras(DeviceFinder(lambda: [], lambda: [], broken, windows=True))
    assert not got.failed and not got.identities_known


# --- The options -------------------------------------------------------------------------


def test_the_connection_goes_into_the_options() -> None:
    before = AppOptions(data_root=Path("D"), no_cameras=True)
    got = apply_connection(before, SERIAL)
    assert (got.sim, got.port, got.tcp) == (False, "COM5", None)
    assert (got.camera_a, got.camera_b, got.camera_mode) == ("SN0001", PATH, "trigger")
    assert got.data_root == Path("D") and got.no_cameras
    assert before == AppOptions(data_root=Path("D"), no_cameras=True)  # not changed
    # The address of a controller that is not selected is not used.
    got = apply_connection(before, Connection("sim", port="COM5", tcp="h:1"))
    assert (got.sim, got.port, got.tcp) == (True, None, None)
    got = apply_connection(before, Connection("tcp", port="COM5", tcp="h:1"))
    assert (got.sim, got.port, got.tcp, got.camera_a) == (False, None, "h:1", None)


def test_a_camera_option_has_priority_over_the_connection() -> None:
    options = AppOptions(camera_a="SN9", camera_mode="stream", camera_mode_given=True)
    got = apply_connection(options, SERIAL)
    assert (got.camera_a, got.camera_b, got.camera_mode) == ("SN9", PATH, "stream")


def test_main_without_a_controller_option_starts_the_app(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    got: list[AppOptions] = []
    monkeypatch.setattr(ui_app, "run_app", lambda options: got.append(options) or 0)
    assert main([]) == 0
    assert (got[-1].sim, got[-1].port, got[-1].tcp) == (False, None, None)
    assert not got[-1].camera_mode_given
    assert "ignored" not in capsys.readouterr().out
    assert main(["--camera-mode", "stream", "--seed", "1", "--speed", "2"]) == 0
    assert got[-1].camera_mode_given
    out = capsys.readouterr().out
    assert "--seed is used only if you select the simulated controller" in out
    assert "--camera-mode is ignored if you select the simulated controller" in out
    assert "--speed is ignored without --play" in out


# --- The start ---------------------------------------------------------------------------


class Start:
    """``run_app`` with a store of the test and without the wait of the event loop."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        self.store = ini(tmp_path)
        self.options: list[AppOptions] = []
        self.sims: list[Any] = []
        self.in_the_loop: Callable[[], None] = lambda: None
        real_factory = ui_app.make_factory

        def make_factory(options: AppOptions, store: Any = None) -> Any:
            self.options.append(options)
            factory, cleanup = real_factory(options, store)
            self.sims.append(getattr(factory, "sim", None))
            return factory, cleanup

        def loop(_app: Any) -> int:
            self.in_the_loop()
            return 0

        monkeypatch.setattr(ui_app, "settings_store", lambda: self.store)
        monkeypatch.setattr(ui_app, "make_factory", make_factory)
        monkeypatch.setattr(QApplication, "exec", loop)

    def stored(self) -> dict[str, Any]:
        return {k: self.store.value(k) for k in self.store.allKeys() if k.startswith("connection")}


def windows() -> list[MainWindow]:
    return [w for w in QApplication.topLevelWidgets() if isinstance(w, MainWindow)]


@pytest.fixture
def start(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Start]:
    qapp()
    yield Start(monkeypatch, tmp_path)
    for window in windows():
        QApplication.instance().removeEventFilter(window)  # type: ignore[union-attr]
        window.close()
        window.deleteLater()
    process_events()


@pytest.mark.parametrize(
    "options",
    [
        AppOptions(sim=True, start_dialog=False),
        AppOptions(port="COM5", start_dialog=False),
        AppOptions(tcp="127.0.0.1:7878", start_dialog=False),
    ],
)
def test_a_controller_option_shows_no_page_and_keeps_the_store(
    start: Start, options: AppOptions
) -> None:
    save_connection(start.store, SERIAL)
    before = start.stored()

    def ask(_stored: Connection | None, _options: AppOptions) -> Connection | None:
        pytest.fail("the page must not open")

    assert ui_app.run_app(options, ask=ask) == 0
    assert start.options == [options]
    assert start.stored() == before


def test_the_page_gets_the_stored_connection_and_none_ends_the_app(start: Start) -> None:
    save_connection(start.store, SERIAL)
    before = start.stored()
    asked: list[tuple[Connection | None, AppOptions]] = []
    options = AppOptions(camera_a="SN9", camera_stream_focus="manual")
    assert ui_app.run_app(options, ask=lambda *given: asked.append(given)) == 0
    assert asked == [(SERIAL, options)]
    assert start.options == [] and windows() == []  # no controller, no window, no session
    assert start.stored() == before


def test_the_selected_connection_is_stored_and_used(start: Start) -> None:
    asked: list[Connection | None] = []

    def ask(stored: Connection | None, _options: AppOptions) -> Connection:
        asked.append(stored)
        return SERIAL

    options = AppOptions(start_dialog=False, camera_a="SN9")
    assert ui_app.run_app(options, ask=ask) == 0  # no session starts: no port is opened
    assert (start.options[0].port, start.options[0].camera_a) == ("COM5", "SN9")
    assert load_connection(start.store) == SERIAL  # the option is for this run only
    assert ui_app.run_app(options, ask=ask) == 0
    assert asked == [None, SERIAL]


def test_a_connection_with_a_fault_after_the_options_starts_nothing(
    start: Start, capsys: pytest.CaptureFixture[str]
) -> None:
    """--camera-a selects the device that the page gave to camera B."""
    options = AppOptions(start_dialog=False, camera_a=PATH.lower())
    assert ui_app.run_app(options, ask=lambda _stored, _options: SERIAL) == 1
    assert "camera A and camera B must be different cameras" in capsys.readouterr().out
    assert start.options == [] and windows() == [] and start.stored() == {}


def test_the_faults_of_the_options_with_the_connection() -> None:
    same = AppOptions(port="COM5", camera_a="SN1", camera_b=" sn1 ")
    assert ui_app.connection_fault(same) == SAME_CAMERA_TEXT
    assert ui_app.connection_fault(replace(same, camera_b="SN2")) is None
    assert ui_app.connection_fault(replace(same, camera_a="", camera_b="")) is None  # automatic
    assert ui_app.connection_fault(replace(same, no_cameras=True)) is None
    assert ui_app.connection_fault(replace(same, port=None, sim=True)) is None
    assert "HOST:PORT" in (ui_app.connection_fault(AppOptions(tcp="h")) or "")
    assert "not 'x'" in (ui_app.connection_fault(AppOptions(port="COM5", camera_mode="x")) or "")
    assert ui_app.connection_fault(AppOptions()) is not None


def test_two_texts_of_the_same_device() -> None:
    one = CameraDevice(0, "A", serial="SN1", usb_location_path=PATH)
    two = CameraDevice(1, "B", serial="SN1", usb_location_path=PATH + "#USB(3)")
    assert not same_camera("SN1", PATH)
    assert same_camera("SN1", PATH.lower(), [one])
    assert not same_camera("SN1", PATH, [one, two])  # the serial number selects no device
    assert not same_camera("SN8", "SN9", [one])


def wait(window: MainWindow, condition: Callable[[], bool], timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        window.proxy.drain()
        process_events()
        if condition():
            return
        time.sleep(0.02)
    pytest.fail(f"the condition did not become true: {window.messages.entries()}")


def test_the_start_with_the_simulator_never_arms(start: Start, tmp_path: Path) -> None:
    """The app starts with the simulated controller and the test cameras from the page. After
    the start of a session the controller got no arm command and it is not armed."""
    save_connection(start.store, Connection("sim"))
    seen: list[str] = []

    def session() -> None:
        (window,) = windows()
        controller = start.sims[0].server.controller
        assert not controller.lines_received  # the page and the window send nothing
        assert window.start_with(SessionParams("s", tmp_path), Preferences())
        proxy = window.proxy
        wait(window, lambda: proxy.running)
        row = window.status_row
        wait(window, lambda: row.link_status is not None and row.link_status.ready)
        wait(window, lambda: proxy.arm_state is not None and proxy.arm_state.state == "idle")
        until = time.monotonic() + 0.5  # an arm that comes a short time after the start
        wait(window, lambda: time.monotonic() > until)
        assert set(start.sims[0].cameras) == {"a", "b"}
        assert not controller.armed
        seen.extend(controller.lines_received)

    start.in_the_loop = session
    assert ui_app.run_app(AppOptions(start_dialog=False), ask=lambda stored, _options: stored) == 0
    assert start.options[0].sim
    assert seen  # the session start sent commands (stop, settings, ...)
    sent = start.sims[0].server.controller.lines_received  # also those of the session end
    assert not [line for line in sent if is_arm_command(line)]
    assert not start.sims[0].server.controller.armed


def test_the_app_stays_open_after_the_page_closed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The page is the last open window when it closes: this must not end the event loop of
    the app that starts after it."""
    app = qapp()
    real_exec = QApplication.exec
    start = Start(monkeypatch, tmp_path)
    monkeypatch.setattr(QApplication, "exec", real_exec)

    def ask(_stored: Connection | None, _options: AppOptions) -> Connection:
        page = QDialog()
        QTimer.singleShot(0, page.accept)
        page.exec()
        page.deleteLater()
        return Connection("sim")

    def end() -> None:
        app.exit(7)

    QTimer.singleShot(500, end)
    try:
        assert ui_app.run_app(AppOptions(start_dialog=False), ask=ask) == 7
        assert start.options[0].sim
    finally:
        for window in windows():
            app.removeEventFilter(window)
            window.close()
            window.deleteLater()
        process_events()


# --- The seam of the page ----------------------------------------------------------------


def test_the_default_ask_loads_the_page(monkeypatch: pytest.MonkeyPatch) -> None:
    page = types.ModuleType("flopshot.ui.connection_page")
    page.ask_connection = lambda *given: given  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "flopshot.ui.connection_page", page)
    options = AppOptions(camera_a="SN9")
    assert ui_app.ask_on_page(SERIAL, options) == (SERIAL, options)
