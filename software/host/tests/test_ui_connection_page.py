"""The connection page (issue #422, ui/connection_page.py). The sources are fake: no test opens
a real port or a real camera, or uses the real settings file of the app."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog
from ui_rig import font_boxes, process_events, qapp

from flopshot.cameras.devices import CameraDevice
from flopshot.cameras.identity import CameraIdentity
from flopshot.cameras.interface import CameraError, CameraMode
from flopshot.cameras.test_layer import SyntheticImages, TestCameraLayer
from flopshot.link import transport
from flopshot.ui import app as ui_app
from flopshot.ui import connection_page as cp
from flopshot.ui.connection import Connection, PortInfo, load_connection, save_connection

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

USB = r"PCIROOT(0)#PCI(1400)#USBROOT(0)#USB({})"
PATH_3, PATH_4 = (CameraIdentity("usb-path", USB.format(n)) for n in (3, 4))
COM5 = PortInfo("COM5", "USB JTAG/serial debug unit (COM5)", "303A:1001")
COM7 = PortInfo("COM7", "USB Serial Port (COM7)", "0403:6001")
STORED = Connection(
    "serial",
    port="COM5",
    port_usb_id="303A:1001",
    tcp="127.0.0.1:5555",
    camera_a=PATH_3,
    camera_b=PATH_4,
    camera_mode="trigger",
)


def camera(number: int, usb: int | None, serial: str | None = None) -> CameraDevice:
    path = None if usb is None else USB.format(usb)
    return CameraDevice(number, "USB Camera", usb_location_path=path, serial=serial)


CAMERAS = [camera(0, 3), camera(1, 4)]


def same(a: CameraIdentity | None, b: CameraIdentity | None) -> bool:
    return a is b if a is None or b is None else a.same_device(b)


PAGE = cp.ConnectionPage  # the fixture ``asked`` replaces the name in the module


class Layer(TestCameraLayer):
    """A test camera that writes its open and its close in the list of the rig."""

    def __init__(self, rig: Rig, name: str) -> None:
        super().__init__(SyntheticImages(64, 40, blobs=[(20, 20)]))
        self.rig, self.name = rig, name
        self.last_mode: CameraMode | None = None

    def open(self) -> None:
        with self.rig.lock:
            assert self.name not in self.rig.open_now, "two layers have the same device open"
            super().open()
            self.rig.open_now.add(self.name)
            self.rig.most_open = max(self.rig.most_open, len(self.rig.open_now))

    def close(self) -> None:
        assert self.rig.may_close.wait(20.0)
        if self.rig.close_error is not None and self.is_open:
            super().close()
            self.rig.open_now.discard(self.name)
            raise self.rig.close_error
        self.last_mode = self.mode
        super().close()
        self.rig.open_now.discard(self.name)


class Rig:
    """The page with fake sources."""

    def __init__(self) -> None:
        self.ports: list[PortInfo] = [COM5, COM7]
        self.devices: list[CameraDevice] | Exception = list(CAMERAS)
        self.may_list = threading.Event()
        self.may_list.set()
        self.list_threads: list[threading.Thread] = []
        self.lock = threading.Lock()
        self.may_close = threading.Event()
        self.may_close.set()
        self.close_error: Exception | None = None
        self.fail_opens = 0
        self.open_now: set[str] = set()
        self.most_open = 0
        self.layers: list[Layer] = []
        self.pages: list[cp.ConnectionPage] = []
        self.errors: list[BaseException] = []  # of ``in_the_page``

    def list_cameras(self) -> list[CameraDevice]:
        self.list_threads.append(threading.current_thread())
        assert self.may_list.wait(20.0)
        if isinstance(self.devices, Exception):
            raise self.devices
        return self.devices

    def make_layers(self, a: Any, b: Any) -> dict[str, Layer]:
        names = {"a": a.value if a else "first", "b": b.value if b else "second"}
        new = {c: Layer(self, name) for c, name in names.items()}
        for layer in new.values():
            layer.fail_opens = self.fail_opens
        self.layers.extend(new.values())
        return new

    def page(self, stored: Connection | None = STORED, *, found: bool = True) -> cp.ConnectionPage:
        page = PAGE(
            stored,
            ports=lambda: self.ports,
            cameras=self.list_cameras,
            layers=self.make_layers,
        )
        self.pages.append(page)
        page.show()
        if found:
            wait(lambda: not page.searching)
        return page

    def live_page(self, stored: Connection | None = STORED) -> cp.ConnectionPage:
        """The page with the two live images."""
        page = self.page(stored)
        page.live_check.click()
        wait(lambda: all(v.has_image for v in page.views.values()))
        assert len(self.open_now) == 2
        return page

    def all_closed(self) -> bool:
        """Each layer that was opened is closed and was always in stream mode."""
        return not self.open_now and all(
            layer.opens == layer.closes and set(layer.modes) <= {"stream"} for layer in self.layers
        )


def wait(condition: Callable[[], bool], timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        process_events()
        if condition():
            return
        time.sleep(0.005)
    pytest.fail("the condition did not become true")


@pytest.fixture
def rig() -> Iterator[Rig]:
    qapp()
    rig = Rig()
    yield rig
    rig.may_list.set()
    rig.may_close.set()
    for page in rig.pages:
        assert page.release_cameras(20.0)
        page.deleteLater()
    process_events()
    assert not rig.errors


def texts(combo: Any) -> list[str]:
    return [combo.itemText(i) for i in range(combo.count())]


# --- The selection -----------------------------------------------------------------------


def test_the_stored_connection_is_selected_and_connect_gives_it(rig: Rig) -> None:
    page = rig.page()
    assert page.serial_radio.isChecked() and page.trigger_radio.isChecked()
    assert page.port_combo.currentText() == "COM5  USB JTAG/serial debug unit  (303A:1001)"
    assert page.camera_combos["a"].currentText().endswith("USB(3))")
    assert page.camera_combos["b"].currentText().endswith("USB(4))")
    assert page.port_warning.isHidden() and page.message.isHidden()
    assert not page.live_check.isChecked() and not rig.layers  # no camera is opened
    page.connect_button.click()
    assert page.result() == QDialog.DialogCode.Accepted and not page.isVisible()
    got = page.connection
    assert got is not None
    assert (got.controller, got.port, got.port_usb_id) == ("serial", "COM5", "303A:1001")
    assert (got.tcp, got.camera_mode) == ("127.0.0.1:5555", "trigger")
    assert same(got.camera_a, PATH_3) and same(got.camera_b, PATH_4)


def test_connect_is_the_default_button_and_escape_closes(rig: Rig) -> None:
    page = rig.page()
    QTest.keyClick(page.tcp_edit, Qt.Key.Key_Return)
    assert page.connection is not None
    page = rig.page()
    QTest.keyClick(page, Qt.Key.Key_Escape)
    assert not page.isVisible() and page.connection is None
    assert page.result() == QDialog.DialogCode.Rejected


def test_the_first_start_selects_no_port_and_automatic_cameras(rig: Rig) -> None:
    page = rig.page(None)
    assert page.port_combo.currentText() == cp.NO_PORT_TEXT
    assert page.stream_radio.isChecked()
    assert page.camera_combos["a"].currentText() == cp.AUTOMATIC_TEXT
    page.connect_button.click()
    assert page.isVisible() and page.connection is None
    assert page.message.text() == "Select the serial port of the controller"
    page.port_combo.setCurrentIndex(2)
    page.connect_button.click()
    assert page.connection == Connection("serial", port="COM7", port_usb_id="0403:6001")


def test_a_stored_port_and_camera_that_are_gone_are_not_replaced(rig: Rig) -> None:
    rig.ports, rig.devices = [COM7], [CAMERAS[1]]
    page = rig.page()
    assert page.port_combo.currentText() == "COM5 (not connected)"
    assert page.camera_combos["a"].currentText() == f"not connected: path {PATH_3.value}"
    assert page.camera_combos["b"].currentText().endswith("USB(4))")
    assert same(page.selected_connection().camera_a, PATH_3)
    assert page.selected_connection().port_usb_id == "303A:1001"
    # The devices come back: Refresh finds them, and the selection is the same.
    rig.ports, rig.devices = [COM5, COM7], list(CAMERAS)
    page.port_refresh.click()
    page.camera_refresh.click()
    wait(lambda: not page.searching)
    assert page.port_combo.currentText().startswith("COM5  USB")
    assert not [t for c in "ab" for t in texts(page.camera_combos[c]) if "not connected" in t]


def test_the_warning_for_other_usb_numbers(rig: Rig) -> None:
    rig.ports = [PortInfo("COM5", "other", "1A86:7523"), COM7]
    page = rig.page()
    assert "it now has the USB numbers 1A86:7523" in page.port_warning.text()
    assert page.port_warning.isVisible()
    page.port_combo.setCurrentIndex(1)
    assert page.port_warning.isHidden()
    page.port_combo.setCurrentIndex(0)
    page.sim_radio.click()
    assert page.port_warning.isHidden()
    page.serial_radio.click()
    assert page.port_warning.isVisible()
    # The user examined the port and connects: the new numbers are stored.
    assert page.selected_connection().port_usb_id == "1A86:7523"


def test_a_bad_tcp_address_and_the_same_camera_give_a_text(rig: Rig) -> None:
    page = rig.page()
    page.tcp_radio.click()
    assert page.tcp_edit.isEnabled() and not page.port_combo.isEnabled()
    for bad in ("", "localhost", "h:70000"):
        page.tcp_edit.setText(bad)
        page.connect_button.click()
        assert page.isVisible() and page.message.isVisible() and page.message.text(), bad
    page.tcp_edit.setText(" localhost:5555 ")
    page.camera_combos["b"].setCurrentIndex(page.camera_combos["a"].currentIndex())
    page.connect_button.click()
    assert page.message.text() == "Camera A and camera B must be different cameras"
    page.camera_combos["b"].setCurrentIndex(0)
    page.connect_button.click()
    assert page.connection is not None
    assert (page.connection.controller, page.connection.tcp) == ("tcp", "localhost:5555")
    assert page.connection.camera_b is None


def test_the_simulator_turns_the_cameras_off_and_keeps_the_selection(rig: Rig) -> None:
    page = rig.live_page()
    page.sim_radio.click()
    assert not page.cameras_box.isEnabled() and not page.mode_box.isEnabled()
    assert not page.live_check.isChecked()
    wait(rig.all_closed)
    page.connect_button.click()
    got = page.connection
    assert got is not None and (got.controller, got.port) == ("sim", "COM5")
    assert same(got.camera_a, PATH_3) and same(got.camera_b, PATH_4)


def test_the_same_camera_twice_does_not_stop_the_simulator(rig: Rig) -> None:
    page = rig.page()
    page.camera_combos["b"].setCurrentIndex(page.camera_combos["a"].currentIndex())
    page.sim_radio.click()
    page.connect_button.click()
    assert page.connection is not None and page.connection.camera_b is None


# --- The list of the cameras -------------------------------------------------------------


def test_the_list_of_the_cameras_is_made_out_of_the_ui_thread(rig: Rig) -> None:
    rig.may_list.clear()
    page = rig.page(found=False)
    process_events()
    assert page.searching and page.camera_status.text() == "Searching for the cameras..."
    assert page.camera_combos["a"].currentText() == f"searching: path {PATH_3.value}"
    assert not page.camera_refresh.isEnabled()
    rig.may_list.set()
    wait(lambda: not page.searching)
    assert page.camera_status.text() == "2 cameras found."
    assert page.camera_refresh.isEnabled()
    assert threading.main_thread() not in rig.list_threads


def test_the_page_closes_during_the_search(rig: Rig) -> None:
    rig.may_list.clear()
    page = rig.page(found=False)
    page.close_button.click()
    assert not page.isVisible()


def test_an_error_of_the_list_is_shown(rig: Rig) -> None:
    rig.devices = RuntimeError("no list")
    page = rig.page()
    assert "no list" in page.camera_status.text()
    assert page.camera_combos["a"].currentText().startswith("not connected")


def test_a_camera_without_an_identity_cannot_be_selected(rig: Rig) -> None:
    rig.devices = [camera(0, None), camera(1, 4)]
    page = rig.page(None)
    combo = page.camera_combos["a"]
    assert "no serial number and no path" in combo.itemText(1)
    assert not combo.model().item(1).isEnabled() and combo.model().item(2).isEnabled()


def test_two_cameras_with_the_same_serial_number_are_selected_by_path(rig: Rig) -> None:
    rig.devices = [camera(0, 3, "SN1"), camera(1, 4, "SN1"), camera(2, 5, "SN2")]
    page = rig.page()
    assert [t.partition("(")[2].split()[0] for t in texts(page.camera_combos["a"])[1:]] == [
        "path",
        "path",
        "serial",
    ]
    assert same(page.selected_connection().camera_a, PATH_3)
    # A stored serial number that two cameras have selects none of them.
    stored = Connection("serial", port="COM5", camera_a=CameraIdentity("usb-serial", "SN1"))
    assert rig.page(stored).camera_combos["a"].currentText() == "not connected: serial number SN1"


def test_the_exchange_changes_a_and_b(rig: Rig) -> None:
    page = rig.page()
    page.exchange_button.click()
    got = page.selected_connection()
    assert same(got.camera_a, PATH_4) and same(got.camera_b, PATH_3)
    # "automatic": the exchange selects the devices that the sequence gives now.
    page = rig.page(None)
    page.exchange_button.click()
    assert page.camera_combos["a"].currentText().endswith("USB(4))")
    assert page.camera_combos["b"].currentText().endswith("USB(3))")
    rig.devices = []
    page = rig.page(None)
    page.exchange_button.click()
    assert "exchange is not possible" in page.message.text()


def test_the_real_layers_find_the_selected_devices(monkeypatch: pytest.MonkeyPatch) -> None:
    """The default sources with a fake list of the system. No layer is opened."""
    finders: list[Any] = []

    def make_finder() -> Any:
        finders.append(lambda: list(CAMERAS))
        return finders[-1]

    monkeypatch.setattr(cp, "DeviceFinder", make_finder)
    real = cp.RealCameras()
    assert real.devices() == CAMERAS
    layers: dict[str, Any] = real.layers(PATH_4, PATH_3)
    assert (layers["a"]._locate(), layers["b"]._locate()) == (CAMERAS[1], CAMERAS[0])
    assert len(finders) == 1  # PowerShell does not start again for the live images
    layers = real.layers(None, PATH_3)  # "automatic" gets the camera that is free
    assert layers["a"]._locate() == CAMERAS[1]
    assert not any(layer.is_open for layer in layers.values())
    assert all(layer.config.restore_stream_on_close for layer in layers.values())


# --- The live images: each camera is closed again ------------------------------------------


@pytest.mark.parametrize("path", ["connect", "close", "window", "escape"])
def test_each_end_of_the_page_closes_the_cameras_first(rig: Rig, path: str) -> None:
    page = rig.live_page()
    opened = list(rig.layers)
    rig.may_close.clear()  # the close of a camera takes some time
    {
        "connect": page.connect_button.click,
        "close": page.close_button.click,
        "window": page.close,
        "escape": lambda: QTest.keyClick(page, Qt.Key.Key_Escape),
    }[path]()
    for _ in range(10):
        process_events()
        time.sleep(0.01)
    assert page.isVisible() and rig.open_now  # the page waits for the cameras
    assert page.message.text() == "The cameras close..."
    assert not page.connect_button.isEnabled() and not page.content.isEnabled()
    rig.may_close.set()
    closed_at_the_end: list[bool] = []
    page.finished.connect(lambda _result: closed_at_the_end.append(rig.all_closed()))
    wait(lambda: not page.isVisible())
    assert closed_at_the_end == [True]
    assert [layer.opens for layer in opened] == [1, 1]
    assert [layer.last_mode for layer in opened] == ["stream", "stream"]
    assert (page.connection is not None) == (path == "connect")


def test_close_during_the_wait_of_connect_gives_no_connection(rig: Rig) -> None:
    page = rig.live_page()
    rig.may_close.clear()
    page.connect_button.click()
    page.close()
    rig.may_close.set()
    wait(lambda: not page.isVisible())
    assert page.connection is None and page.result() == QDialog.DialogCode.Rejected


@pytest.mark.parametrize("change", ["off", "select", "exchange", "refresh"])
def test_a_change_closes_the_cameras_before_it_opens_the_next(rig: Rig, change: str) -> None:
    """The layer of the rig fails if a device is opened while another layer has it open."""
    page = rig.live_page()
    before = list(rig.layers)
    {
        "off": page.live_check.click,
        "select": lambda: page.camera_combos["a"].setCurrentIndex(0),
        "exchange": page.exchange_button.click,
        "refresh": page.camera_refresh.click,
    }[change]()
    wait(lambda: all(layer.closes == 1 for layer in before))
    if change == "off":
        assert rig.all_closed() and not page.views["a"].has_image
    else:
        wait(lambda: len(rig.layers) == 4 and all(v.has_image for v in page.views.values()))
        assert all(c.error is None for c in page.live.current.values())
    assert rig.most_open == 2
    page.close_button.click()
    wait(lambda: not page.isVisible())
    assert rig.all_closed()


def test_many_fast_changes_leave_no_camera_open(rig: Rig) -> None:
    page = rig.live_page()
    for _ in range(6):
        page.exchange_button.click()
    wait(lambda: all(v.has_image for v in page.views.values()))
    assert rig.most_open == 2
    assert all(c.error is None for c in page.live.current.values())
    page.connect_button.click()
    wait(lambda: not page.isVisible())
    assert rig.all_closed() and not page.live.running


def test_a_camera_that_does_not_open_shows_the_reason(rig: Rig) -> None:
    rig.fail_opens = 1
    page = rig.page()
    page.live_check.click()
    wait(lambda: "did not open" in page.views["a"].toolTip())
    assert not page.live.running
    rig.fail_opens = 0
    page.camera_refresh.click()  # Refresh tries again
    wait(lambda: all(v.has_image for v in page.views.values()))


def test_a_camera_that_disconnects_is_closed(rig: Rig) -> None:
    page = rig.live_page()
    rig.layers[0].unplug()
    wait(lambda: "unplugged" in page.views["a"].toolTip())
    wait(lambda: rig.layers[0].closes == 1)
    assert rig.layers[1].is_open


def test_an_error_of_the_close_does_not_keep_the_page_open(rig: Rig) -> None:
    rig.close_error = CameraError("bad close")
    page = rig.live_page()
    page.connect_button.click()
    wait(lambda: not page.isVisible())
    assert page.connection is not None


def test_a_slow_close_tells_the_user_what_to_do(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cp, "SLOW_CLOSE_S", 0.05)
    page = rig.live_page()
    rig.may_close.clear()
    page.connect_button.click()
    wait(lambda: page.message.text() == cp.SLOW_CLOSE_TEXT)
    assert page.isVisible()


# --- ask_connection and the start ----------------------------------------------------------


@pytest.fixture
def asked(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> Rig:
    """``ask_connection`` uses the page of the rig. The page does not run the event loop before
    ``exec``: thus a ``QTimer.singleShot(0, ...)`` of a test runs in ``exec``."""
    monkeypatch.setattr(cp, "ConnectionPage", lambda stored: rig.page(stored, found=False))
    return rig


def in_the_page(rig: Rig, use: Callable[[cp.ConnectionPage], None]) -> None:
    """Call ``use`` in ``exec`` of the page. An error of ``use`` is also an error of the test,
    and the page then closes: the test does not wait for ever."""

    def run() -> None:
        page = rig.pages[-1]
        try:
            use(page)
        except BaseException as exc:
            rig.errors.append(exc)
            page.reject()

    QTimer.singleShot(0, run)


def test_the_end_of_the_event_loop_closes_the_cameras(asked: Rig) -> None:
    """The dialog ends without ``done`` (the program ends): the cameras are closed too."""

    def end(page: cp.ConnectionPage) -> None:
        page.live_check.click()
        wait(lambda: len(asked.open_now) == 2)
        QDialog.done(page, 0)  # not the ``done`` of the page

    in_the_page(asked, end)
    assert cp.ask_connection(STORED) is None
    assert len(asked.layers) == 2 and asked.all_closed()


@pytest.mark.parametrize("controller", ["serial", "sim", "tcp"])
def test_the_page_uses_no_transport(
    asked: Rig, controller: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import serial

    def refuse(*_args: Any, **_kwargs: Any) -> None:
        pytest.fail("the page must not use a transport")

    for owner, name in (
        (transport.SerialTransport, "__init__"),
        (transport.TcpTransport, "__init__"),
        (serial.Serial, "__init__"),
        (serial.Serial, "open"),
    ):
        monkeypatch.setattr(owner, name, refuse)

    def use(page: cp.ConnectionPage) -> None:
        page.port_refresh.click()
        page.live_check.click()
        wait(lambda: len(asked.open_now) == 2)
        {"serial": page.serial_radio, "sim": page.sim_radio, "tcp": page.tcp_radio}[
            controller
        ].click()
        page.connect_button.click()

    in_the_page(asked, use)
    got = cp.ask_connection(STORED)
    assert got is not None and got.controller == controller
    assert asked.all_closed()


def test_run_app_shows_the_page_and_close_gives_status_0(
    asked: Rig, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    store = QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat)
    save_connection(store, STORED)
    monkeypatch.setattr(ui_app, "settings_store", lambda: store)
    monkeypatch.setattr(ui_app, "make_factory", lambda *_a: pytest.fail("nothing must start"))
    in_the_page(asked, lambda page: page.close_button.click())
    assert ui_app.run_app(ui_app.AppOptions()) == 0
    assert len(asked.pages) == 1
    assert load_connection(store) == STORED


# --- The layout ----------------------------------------------------------------------------


def test_the_page_fits_a_small_screen(rig: Rig) -> None:
    if font_boxes()[0]:
        pytest.skip("this computer has no fonts: each character has the width of a box")
    app = QApplication.instance()
    assert isinstance(app, QApplication)
    old_font = app.font()
    font = app.font()
    font.setPointSize(11)  # the font of apply_dark_style
    app.setFont(font)
    try:
        rig.ports = [PortInfo("COM5", "other", "1A86:7523")]  # with the warning line
        page = rig.page()
        page._show_message("An error text. " * 12)
        process_events()
        assert page.width() <= 1366 and page.height() <= 768 - 70  # the title and the task bar
        # No widget covers the next one, with all the texts visible.
        assert page.views["a"].geometry().bottom() < page.live_check.geometry().top()
        assert page.camera_combos["b"].geometry().bottom() < page.views["a"].geometry().top()
        assert page.port_warning.height() >= page.port_warning.heightForWidth(
            page.port_warning.width()
        )
        assert page.message.height() >= page.message.heightForWidth(page.message.width())
    finally:
        app.setFont(old_font)
