"""The Firmware tab of the settings window (ui/firmware_panel.py, issue #195, part 2).

Qt runs offscreen. The tests use the main window over the fake app (``ui_rig.UiRig``): the
test emits ``LinkStatus``, ``ArmState`` and ``ControllerReleased`` as the core does. The update
itself is the real ``update_firmware`` with the fakes of part 1: the simulated controller on a
free TCP port and ``SimFlasher``. No test opens a serial port or starts esptool. The test
``test_core_firmware_release`` proves the core side (the link client does not touch the port
while the update has it).
"""

from __future__ import annotations

import hashlib
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from firmware_fakes import ESPRESSIF_PORT, UART_BRIDGE_PORT, SimFlasher
from firmware_images import ImageSpec, merged_image
from PySide6.QtWidgets import QLabel, QMessageBox
from test_core_safety import is_arm_command
from ui_rig import UiRig, process_events

from flopshot.core import commands as cmd
from flopshot.core.outputs import ArmState, ControllerReleased, LinkStatus
from flopshot.firmware import (
    FlashError,
    FlashFailure,
    Outcome,
    PortIdentity,
    Stage,
    UpdateResult,
    UpdateTiming,
)
from flopshot.firmware.image import inspect_bytes
from flopshot.link.transport import TcpTransport
from flopshot.sim import SimServer
from flopshot.ui import firmware_panel, settings_window
from flopshot.ui import firmware_view as fv
from flopshot.ui.firmware_panel import FirmwareTab, FirmwareUpdateControl
from flopshot.ui.keys import Action

pytestmark = pytest.mark.usefixtures("qt_garbage_ends_in_the_ui_thread")

PORT = "COM_TEST_FW"  # a port name that does not exist: no test opens a serial port
FAST = UpdateTiming(
    hello_s=3.0,
    hello_try_s=0.3,
    request_s=1.0,
    console_s=0.3,
    release_s=0.05,
    reconnect_s=5.0,
    reopen_s=0.1,
)


@pytest.fixture
def server() -> Iterator[SimServer]:
    s = SimServer(port=0, seed=9)
    s.start()
    yield s
    s.close()
    assert not [ln for ln in s.controller.lines_received if is_arm_command(ln)]


@pytest.fixture
def rig(tmp_path: Path) -> Iterator[UiRig]:
    r = UiRig(tmp_path)
    r.window.firmware.port_lookup = lambda _port: None  # no lookup in the system list
    yield r
    control = r.window.firmware
    if control.busy:  # a test that failed in the middle: end the update first
        control.cancel()
        control.wait_worker(10.0)
        wait_until(control, lambda: not control.busy)
    window = settings_window.find_settings(r.window)
    if window is not None:
        window.close()
    r.close()


def wait_until(control: FirmwareUpdateControl, done: Callable[[], bool], timeout: float = 15.0):
    """Run the timer of the control and the Qt events until ``done``."""
    deadline = time.monotonic() + timeout
    while not done():
        if time.monotonic() > deadline:
            pytest.fail("the expected state of the firmware control did not come")
        control.poll()
        process_events(1)
        time.sleep(0.01)


def write_file(folder: Path, spec: ImageSpec | None = None, *, sha_file: bool = False) -> Path:
    data = merged_image(spec or ImageSpec(version="0.7.0"))
    path = folder / "flopshot-0.7.0-merged.bin"
    path.write_bytes(data)
    if sha_file:
        digest = hashlib.sha256(data).hexdigest()
        (folder / (path.name + ".sha256")).write_text(f"{digest}  {path.name}\n", "utf-8")
    return path


def connect(
    rig: UiRig, *, fw: str = "0.6.0", proto: int = 4, sim: bool = False, port: str = PORT
) -> None:
    """The session runs and the core reports a ready controller, not armed."""
    if not rig.proxy.running:
        rig.start()
    hello: dict[str, Any] = {"t": "hello", "fw": fw, "proto": proto, "boot": 7}
    if sim:
        hello["sim"] = True
    rig.emit(
        LinkStatus(1, True, True, f"Controller ready: firmware {fw}.", hello, port),
        ArmState(2, False, "Not armed.", "idle", can_arm=True, arm_time_s=300),
    )


def open_tab(rig: UiRig) -> FirmwareTab:
    rig.window.open_settings()
    process_events()
    window = settings_window.find_settings(rig.window)
    assert window is not None and window.firmware_tab is not None
    return window.firmware_tab


def select(rig: UiRig, path: Path) -> FirmwareUpdateControl:
    control = rig.window.firmware
    control.select_file(path)
    wait_until(control, lambda: not control.checking)
    return control


def use_fakes(control: FirmwareUpdateControl, server: SimServer, flasher: Any = None) -> Any:
    flasher = flasher if flasher is not None else SimFlasher(server)
    control.flasher = flasher
    control.transport_factory = lambda: TcpTransport("127.0.0.1", server.port)
    control.timing = FAST
    return flasher


def releases(rig: UiRig) -> list[bool]:
    return [c.release for c in rig.fake_app.commands if isinstance(c, cmd.ReleaseController)]


def answer_release(rig: UiRig, *, ok: bool = True, text: str = "") -> None:
    rig.emit(ControllerReleased(3, ok, ok, PORT, text or f"The port {PORT} is free."))


def arm_commands(rig: UiRig) -> list[str]:
    return [n for n in rig.sent() if n in ("Ready", "BenchArm")]


@pytest.fixture
def confirm(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The confirmation window answers "Update"; the texts of the windows are kept."""
    texts: list[str] = []

    def answer(box: QMessageBox, _update: Any) -> bool:
        texts.append(box.text())
        return True

    monkeypatch.setattr(firmware_panel, "run_confirm_box", answer)
    return texts


# ----- the controller and the file ----------------------------------------------------------------


def test_the_tab_shows_the_controller_from_the_hello_record_without_a_command(
    rig: UiRig,
) -> None:
    tab = open_tab(rig)
    assert tab.state.text() == "NO SESSION" and tab.port.text() == "not known"
    connect(rig, fw="0.5.0", proto=3)
    assert tab.state.text() == "CONNECTED"
    assert tab.version.text() == "0.5.0 (protocol 3)" and tab.port.text() == PORT
    # The tab reads what the core reported: it sends nothing and opens no port for it.
    assert not [n for n in rig.sent() if n == "ReleaseController"]
    rig.emit(LinkStatus(4, False, False, "lost", None, PORT))
    assert tab.state.text() == "NOT CONNECTED" and tab.port.text() == PORT


def test_the_tab_shows_the_health_of_the_controller(rig: UiRig) -> None:
    """Issue #429: the fields of protocol 7. An older controller shows no health."""
    tab = open_tab(rig)
    connect(rig, fw="0.8.0", proto=6)
    assert tab.detail.text() == ""
    hello = {"t": "hello", "fw": "0.9.0", "proto": 7, "boot": 7, "reset": "power_on", "failed": []}
    rig.emit(LinkStatus(3, True, True, "ready", hello, PORT))
    assert tab.detail.text() == "All parts started. Last reset: power on."
    bad = hello | {"reset": "brownout", "failed": ["mic", "radar"]}
    rig.emit(LinkStatus(4, True, True, "ready", bad, PORT))
    assert tab.detail.text() == "START FAILURE: mic, radar. Last reset: brownout."
    assert not tab.detail.isHidden()


def _port_open(rig: UiRig, identity: PortIdentity | None) -> tuple[FirmwareTab, list[str]]:
    """The state PORT OPEN with a port of this USB identity. Returns the tab and the ports
    that the lookup got."""
    looked: list[str] = []

    def lookup(port: str) -> PortIdentity | None:
        looked.append(port)
        return identity

    rig.window.firmware.port_lookup = lookup
    tab = open_tab(rig)
    rig.start()
    for t in (1, 2, 3):  # more status events of the same port: one lookup
        rig.emit(LinkStatus(t, True, False, f"Port {PORT} is open.", None, PORT))
    return tab, looked


def test_a_port_without_a_hello_tells_the_true_rule_and_its_usb_identity(
    rig: UiRig, tmp_path: Path
) -> None:
    tab, looked = _port_open(rig, ESPRESSIF_PORT)
    assert tab.state.text() == "PORT OPEN" and looked == [PORT]
    detail = tab.detail.text()
    assert "only if the port is the USB connector of the controller" in detail
    assert "USB 303A:1001" in detail and "USB JTAG/serial debug unit" in detail
    select(rig, write_file(tmp_path))
    assert tab.reasons.text() == "" and tab.update_button.isEnabled()
    # The port goes away and comes back: the lookup runs again (another device is possible).
    rig.emit(LinkStatus(4, False, False, "lost", None, PORT))
    rig.emit(LinkStatus(5, True, False, f"Port {PORT} is open.", None, PORT))
    assert looked == [PORT, PORT]


def test_a_port_without_a_hello_that_is_not_the_usb_connector_blocks_the_update(
    rig: UiRig, tmp_path: Path
) -> None:
    tab, looked = _port_open(rig, UART_BRIDGE_PORT)
    assert looked == [PORT] and "USB 10C4:EA60" in tab.detail.text()
    select(rig, write_file(tmp_path))
    assert not tab.update_button.isEnabled()
    assert "The port is not the USB connector of the controller" in tab.reasons.text()
    assert rig.window.firmware.start() is False and releases(rig) == []


def test_a_controller_that_does_not_answer_has_the_rule_of_an_open_port(
    rig: UiRig, tmp_path: Path
) -> None:
    """Issue #426: the app closes a silent port and opens it again. The tab shows NO ANSWER,
    keeps the USB identity (no second lookup), and the rule of the update does not change."""
    tab, looked = _port_open(rig, UART_BRIDGE_PORT)
    rig.emit(LinkStatus(4, False, False, "silent", None, PORT, no_answer=True))
    assert tab.state.text() == "NO ANSWER" and tab.port.text() == PORT and looked == [PORT]
    assert "opens it again after 2 s" in tab.detail.text() and "USB 10C4:EA60" in tab.detail.text()
    select(rig, write_file(tmp_path))
    assert not tab.update_button.isEnabled()
    assert "The port is not the USB connector of the controller" in tab.reasons.text()


def test_a_port_without_a_hello_and_without_a_known_identity_does_not_block(
    rig: UiRig, tmp_path: Path
) -> None:
    """The system does not list the port: the tab tells it; the update decides (it refuses
    without a known USB Serial/JTAG port)."""
    tab, _looked = _port_open(rig, None)
    assert "does not give the USB numbers" in tab.detail.text()
    select(rig, write_file(tmp_path))
    assert tab.reasons.text() == ""


def test_the_identity_is_not_looked_up_for_a_connected_controller(rig: UiRig) -> None:
    looked: list[str] = []
    rig.window.firmware.port_lookup = lambda port: looked.append(port)  # type: ignore[func-returns-value]
    open_tab(rig)
    connect(rig)
    rig.emit(LinkStatus(9, True, True, "ready", {"t": "hello", "fw": "0.6.0", "proto": 4}, PORT))
    assert looked == []


def test_a_good_file_shows_its_report_and_the_folder_is_kept(rig: UiRig, tmp_path: Path) -> None:
    tab = open_tab(rig)
    path = write_file(tmp_path, sha_file=True)
    select(rig, path)
    values = {k: v.text() for k, v in tab.report_values.items()}
    assert values["Project"] == "flopshot" and values["Version"] == "0.7.0"
    assert values["Built"] == "Dec 11 2026 10:20:30" and values["ESP-IDF"] == "v5.5"
    assert values["Size"] == f"{path.stat().st_size} bytes"
    assert values["SHA-256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert values["SHA-256 file"] == f"agrees with {path.name}.sha256"
    assert tab.report_host.isVisibleTo(tab) and not tab.file_error.isVisibleTo(tab)
    assert rig.window.firmware.last_folder() == str(tmp_path)


def test_the_file_window_starts_in_the_last_folder(
    rig: UiRig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tab = open_tab(rig)
    path = write_file(tmp_path)
    folders: list[str] = []

    def choose(_parent: object, folder: str) -> str:
        folders.append(folder)
        return str(path)

    monkeypatch.setattr(firmware_panel, "choose_file", choose)
    tab.select_button.click()
    wait_until(rig.window.firmware, lambda: not rig.window.firmware.checking)
    tab.select_button.click()
    assert folders == ["", str(tmp_path)]


@pytest.mark.parametrize(
    ("spec", "words"),
    [
        (ImageSpec(project="other"), "This is not FlopShot firmware"),
        (ImageSpec(version="1a2b3c4-dirty"), "FW_VERSION"),
        (ImageSpec(app_chip=5), "ESP32-C3"),
    ],
)
def test_a_file_that_is_not_flopshot_firmware_is_refused_with_its_reason(
    rig: UiRig, tmp_path: Path, spec: ImageSpec, words: str
) -> None:
    tab = open_tab(rig)
    connect(rig)
    select(rig, write_file(tmp_path, spec))
    assert tab.file_error.isVisibleTo(tab) and words in tab.file_error.text()
    assert tab.file_error.text().startswith("REFUSED: ")
    assert not tab.update_button.isEnabled()
    assert "Select a valid firmware file." in tab.reasons.text()


def test_a_file_of_more_than_16_mb_is_refused_before_it_is_read(rig: UiRig, tmp_path: Path) -> None:
    path = tmp_path / "big.bin"
    with path.open("wb") as f:
        f.truncate(fv.MAX_FILE_BYTES + 1)
    control = rig.window.firmware
    control.select_file(path)
    assert not control.checking and control.image is None
    assert "more than 16 MB" in (control.image_error or "")


def test_a_wrong_sha256_file_refuses_the_file(rig: UiRig, tmp_path: Path) -> None:
    path = write_file(tmp_path)
    (tmp_path / (path.name + ".sha256")).write_text("0" * 64 + "  x.bin\n", "utf-8")
    control = select(rig, path)
    assert control.image is None and "does not agree" in (control.image_error or "")


# ----- the rules of the Update button -------------------------------------------------------------


def test_the_simulated_controller_has_no_firmware_to_load(rig: UiRig, tmp_path: Path) -> None:
    tab = open_tab(rig)
    connect(rig, sim=True, port="tcp:127.0.0.1:7878")
    select(rig, write_file(tmp_path))
    assert "SIMULATED CONTROLLER" in tab.detail.text()
    assert not tab.update_button.isEnabled() and fv.SIM_TEXT in tab.reasons.text()
    assert rig.window.firmware.start() is False
    assert releases(rig) == []


def test_no_update_starts_while_armed_also_through_the_methods_of_the_tab(
    rig: UiRig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tab = open_tab(rig)
    connect(rig)
    select(rig, write_file(tmp_path))
    assert tab.update_button.isEnabled()
    asked: list[object] = []
    monkeypatch.setattr(firmware_panel, "run_confirm_box", lambda *a: asked.append(a) or True)
    for state, armed, words in (
        ("armed", True, "The strobe is armed"),
        ("bench", True, "The strobe is armed"),
        ("stopped", True, "wait for the controller to confirm the stop"),
    ):
        rig.emit(ArmState(5, armed, "Armed.", state, arm_end_ns=10**12, can_arm=True))
        assert not tab.update_button.isEnabled()
        assert words in tab.reasons.text()
        assert tab.ask_update() is False  # the method of the button, not the button
        assert rig.window.firmware.start() is False
        assert "Not started: " in rig.window.firmware.notice
    assert asked == [] and releases(rig) == [] and arm_commands(rig) == []
    # The session start: "stopped" without a known arm does not block (the update reads the
    # strobe state of the firmware again).
    rig.emit(ArmState(6, False, "Not armed.", "stopped", can_arm=True))
    assert tab.update_button.isEnabled()


def test_the_update_does_not_start_when_the_flasher_cannot_operate(
    rig: UiRig, tmp_path: Path
) -> None:
    """A packed app or no esptool: the reason is next to the button, and the app does not
    drop its link for an update that cannot start."""
    tab = open_tab(rig)
    connect(rig)
    select(rig, write_file(tmp_path))
    control = rig.window.firmware
    assert tab.update_button.isEnabled()
    missing = "The program esptool is not installed."
    control.flasher = SimFlasher(None, missing=missing)
    tab.refresh()
    assert not tab.update_button.isEnabled()
    assert f"The update cannot start: {missing}" in tab.reasons.text()
    assert control.start() is False and releases(rig) == []


def test_the_check_of_the_flasher_is_kept(rig: UiRig, tmp_path: Path) -> None:
    calls: list[int] = []

    class Counting(SimFlasher):
        def unavailable(self) -> str | None:
            calls.append(1)
            return None

    tab = open_tab(rig)
    control = rig.window.firmware
    control.flasher = Counting(None)
    for _ in range(5):
        connect(rig)
        tab.refresh()
    assert len(calls) == 1
    control.flasher = Counting(None)  # another flasher: checked again
    tab.refresh()
    assert len(calls) == 2


def test_a_packed_app_blocks_the_update_with_the_default_flasher(
    rig: UiRig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The default flasher (esptool) of a packed app: no process starts for the check."""
    from flopshot.firmware.esptool_flasher import FROZEN_TEXT

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    control = FirmwareUpdateControl(rig.proxy)
    assert control.tool_missing() == FROZEN_TEXT
    assert any(FROZEN_TEXT in r for r in control.block_reasons())
    monkeypatch.delattr(sys, "frozen")
    assert control.tool_missing() == FROZEN_TEXT  # kept: no new check for each refresh
    other = FirmwareUpdateControl(rig.proxy)
    assert other.tool_missing() is None  # esptool is installed in the test environment
    control.deleteLater()
    other.deleteLater()


def test_each_reason_is_shown_next_to_the_button(rig: UiRig, tmp_path: Path) -> None:
    tab = open_tab(rig)
    assert tab.reasons.text() == (
        "Select a valid firmware file. No session: start a session first."
    )
    connect(rig, port="tcp:127.0.0.1:7878")
    assert "is not a serial port" in tab.reasons.text()
    connect(rig)
    select(rig, write_file(tmp_path))
    assert tab.reasons.text() == "" and tab.update_button.isEnabled()


def test_the_confirmation_names_the_change_and_its_default_is_cancel(rig: UiRig) -> None:
    tab = open_tab(rig)
    image = inspect_bytes(merged_image(ImageSpec(version="0.6.0")), "fw.bin")
    now = fv.ControllerNow("CONNECTED", "0.6.0 (protocol 4)", PORT, "", "0.6.0", 4)
    text = fv.confirm_text(now, image, PORT)
    assert text.startswith("Controller: 0.6.0 (protocol 4) -> file: 0.6.0")
    assert "SAME VERSION" in text and f"Port: {PORT}" in text and fv.RESTART_TEXT in text
    older = fv.ControllerNow("CONNECTED", "", PORT, "", "0.7.0", 4)
    assert "DOWNGRADE" in fv.confirm_text(older, image, PORT)
    box, update = firmware_panel.confirm_box(tab, text)
    assert box.defaultButton() is not update and box.defaultButton().text() == "Cancel"
    assert box.escapeButton() is box.defaultButton()
    box.deleteLater()


def test_a_cancel_in_the_confirmation_sends_nothing(
    rig: UiRig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tab = open_tab(rig)
    connect(rig)
    select(rig, write_file(tmp_path))
    monkeypatch.setattr(firmware_panel, "run_confirm_box", lambda *a: False)
    assert tab.ask_update() is False
    assert releases(rig) == [] and tab.notice.text() == fv.CANCELLED_TEXT


# ----- the update ---------------------------------------------------------------------------------


def test_the_update_releases_the_port_runs_and_takes_the_port_back(
    rig: UiRig, tmp_path: Path, server: SimServer, confirm: list[str]
) -> None:
    tab = open_tab(rig)
    connect(rig, fw="0.6.0", proto=4)
    select(rig, write_file(tmp_path))
    control = rig.window.firmware
    seen: list[tuple[list[bool], str]] = []

    class Recording(SimFlasher):
        def write(self, port: str, path: Path, progress: Any) -> Any:
            seen.append((releases(rig), control.state))
            return super().write(port, path, progress)

    flasher = use_fakes(control, server, Recording(server))
    assert tab.ask_update() is True
    assert confirm and confirm[0].startswith("Controller: 0.6.0 (protocol 4) -> file: 0.7.0")
    assert releases(rig) == [True] and control.busy
    time.sleep(0.2)
    control.poll()
    assert flasher.writes == []  # nothing before the core answered: the port was released
    answer_release(rig)
    wait_until(control, lambda: not control.busy)
    # The write came after the release and before the take-back.
    assert seen == [([True], firmware_panel.RUNNING)]
    assert releases(rig) == [True, False]
    result = control.result
    assert result is not None and result.outcome is Outcome.UPDATED, result
    assert tab.outcome.text() == "UPDATED" and "0.7.0" in tab.outcome_text.text()
    assert not tab.recovery.isVisibleTo(tab)
    # The session folder must not mix firmware versions.
    assert tab.app_note.isVisibleTo(tab) and tab.app_note.text() == fv.NEW_SESSION_TEXT
    assert fv.SHUNT_CONFIRM_TEXT in confirm[0]
    assert flasher.writes == [(PORT, write_file(tmp_path).read_bytes())]
    assert arm_commands(rig) == []
    entries = rig.window.messages.entries()
    assert any("INFO" in e and "firmware: Firmware update: UPDATED" in e for e in entries)


def test_the_progress_bar_and_the_stage_follow_the_update(
    rig: UiRig, tmp_path: Path, server: SimServer, confirm: list[str]
) -> None:
    tab = open_tab(rig)
    connect(rig)
    select(rig, write_file(tmp_path))
    control = rig.window.firmware
    go_on = threading.Event()
    in_write = threading.Event()

    class Slow(SimFlasher):
        def write(self, port: str, path: Path, progress: Any) -> Any:
            progress(0.5)
            in_write.set()
            go_on.wait(10.0)
            return super().write(port, path, progress)

    use_fakes(control, server, Slow(server))
    assert tab.ask_update()
    assert tab.cancel_button.isEnabled() and tab.progress.isVisibleTo(tab)
    answer_release(rig)
    assert in_write.wait(10.0)
    wait_until(control, lambda: control.write_started and control.progress is not None)
    wait_until(control, lambda: control.progress.fraction == 0.5)
    assert tab.progress.value() == 50 and "write" in tab.stage.text()
    assert not tab.cancel_button.isEnabled()  # the write cannot be cancelled
    assert control.cancel() is False
    assert tab.busy_label.isVisibleTo(tab)
    go_on.set()
    wait_until(control, lambda: not control.busy)
    assert control.result is not None and control.result.outcome is Outcome.UPDATED


def test_the_app_does_not_close_end_or_arm_during_the_update(
    rig: UiRig, tmp_path: Path, server: SimServer, confirm: list[str]
) -> None:
    tab = open_tab(rig)
    window = settings_window.find_settings(rig.window)
    assert window is not None
    connect(rig)
    select(rig, write_file(tmp_path))
    control = rig.window.firmware
    go_on = threading.Event()

    class Held(SimFlasher):
        def write(self, port: str, path: Path, progress: Any) -> Any:
            go_on.wait(10.0)
            return super().write(port, path, progress)

    use_fakes(control, server, Held(server))
    assert tab.ask_update()
    answer_release(rig)
    wait_until(control, lambda: control.write_started)
    rig.clear_sent()
    # The settings window: Close, Esc-free reject and the end of the session do not close it.
    window.close()
    window.reject()
    process_events()
    assert window.isVisible() and not window.closed
    assert window.message_label.text() == fv.BUSY_CLOSE_TEXT
    # The main window: no close, no end of the session, no Ready, no bench arm.
    rig.window.close()
    process_events()
    assert rig.window.isVisible() and rig.proxy.running
    rig.window.end_session_from_menu()
    assert rig.proxy.running
    rig.window.on_button(Action.READY)
    window.strobe_tab.bench_button.setEnabled(True)
    window.strobe_tab.ask_bench_arm()
    assert rig.sent() == [] and arm_commands(rig) == []
    # Ctrl+C in the console: the app closes after the update.
    rig.window.end_and_close("Ctrl+C in the console")
    assert rig.proxy.running and rig.window.close_after_update == "Ctrl+C in the console"
    rig.window.close_after_update = None  # the test closes the app itself
    go_on.set()
    wait_until(control, lambda: not control.busy)
    window.close()
    process_events()
    assert window.closed


def test_the_tab_cannot_start_two_updates(
    rig: UiRig, tmp_path: Path, server: SimServer, confirm: list[str]
) -> None:
    tab = open_tab(rig)
    connect(rig)
    select(rig, write_file(tmp_path))
    control = rig.window.firmware
    use_fakes(control, server)
    assert tab.ask_update()
    assert not tab.update_button.isEnabled()
    assert tab.ask_update() is False and control.start() is False
    assert "A firmware update runs." in control.notice
    control.select_file(write_file(tmp_path))  # the file does not change during an update
    assert "does not change" in control.notice
    assert releases(rig) == [True]
    answer_release(rig)
    wait_until(control, lambda: not control.busy)
    assert releases(rig) == [True, False]


def test_a_crash_of_the_worker_leaves_the_tab_usable_and_takes_the_port_back(
    rig: UiRig, tmp_path: Path, server: SimServer, confirm: list[str]
) -> None:
    tab = open_tab(rig)
    connect(rig)
    select(rig, write_file(tmp_path))
    control = rig.window.firmware

    class Broken(SimFlasher):
        def unavailable(self) -> str | None:
            raise RuntimeError("the flasher broke")

    use_fakes(control, server, Broken(server))
    assert tab.ask_update()
    answer_release(rig)
    wait_until(control, lambda: not control.busy)
    result = control.result
    assert result is not None and result.outcome is Outcome.FAILED
    assert "RuntimeError: the flasher broke" in result.text
    assert releases(rig) == [True, False]
    assert tab.outcome.text() == "FAILED" and tab.select_button.isEnabled()
    # Before the write: the chip was not touched, so no recovery text.
    assert result.stage is Stage.PREPARE and not tab.recovery.isVisibleTo(tab)
    # The tab operates again: a second update can start.
    use_fakes(control, server)
    assert tab.update_button.isEnabled() and tab.ask_update()
    answer_release(rig)
    wait_until(control, lambda: not control.busy)
    assert control.result is not None and control.result.outcome is Outcome.UPDATED


def _failed_update(
    rig: UiRig, tmp_path: Path, server: SimServer, flasher: Any
) -> tuple[FirmwareTab, UpdateResult]:
    tab = open_tab(rig)
    connect(rig)
    select(rig, write_file(tmp_path))
    control = rig.window.firmware
    use_fakes(control, server, flasher)
    assert tab.ask_update()
    answer_release(rig)
    wait_until(control, lambda: not control.busy)
    result = control.result
    assert result is not None and result.outcome is Outcome.FAILED
    assert tab.outcome.text() == "FAILED"
    assert releases(rig) == [True, False]
    return tab, result


def test_a_failed_verification_shows_no_recovery_text_and_the_details(
    rig: UiRig, tmp_path: Path, server: SimServer, confirm: list[str]
) -> None:
    """esptool resets the chip after a failed verification (download_mode_likely False): the
    outcome text of the module tells what to do; the tab adds no recovery text."""
    fail = FlashError(
        FlashFailure.VERIFY_FAILED,
        connected=True,
        write_started=True,
        log=("Writing at 0x00010000... (50 %)", "A fatal error occurred: verify failed"),
    )
    flasher = SimFlasher(server, fail=fail)
    tab, result = _failed_update(rig, tmp_path, server, flasher)
    assert result.download_mode_likely is False and flasher.writes
    assert not tab.recovery.isVisibleTo(tab)
    assert "Do the update again" in tab.outcome_text.text()
    assert fv.BOOT_STEPS in tab.outcome_text.text()  # the module text has the steps
    assert not tab.details.isVisibleTo(tab)
    tab.details_button.click()
    assert tab.details.isVisibleTo(tab)
    assert "A fatal error occurred: verify failed" in tab.details.toPlainText()


def test_a_port_lost_while_connected_shows_the_download_mode_recovery_text(
    rig: UiRig, tmp_path: Path, server: SimServer, confirm: list[str]
) -> None:
    fail = FlashError(FlashFailure.PORT_LOST, connected=True, write_started=True)
    tab, result = _failed_update(rig, tmp_path, server, SimFlasher(server, fail=fail))
    assert result.download_mode_likely is True
    assert tab.recovery.isVisibleTo(tab)
    text = tab.recovery.text()
    assert text.startswith(fv.RECOVERY_TEXT) and "probably still in the ROM download mode" in text
    # The module text has no BOOT steps here: the tab gives them once.
    assert fv.BOOT_STEPS not in tab.outcome_text.text()
    assert text.lower().count("hold the boot button") == 1 and fv.RECOVERY_BOOT_TEXT in text


def test_a_chip_that_does_not_answer_shows_the_unknown_state_text(
    rig: UiRig, tmp_path: Path, server: SimServer, confirm: list[str]
) -> None:
    """download_mode_likely None: the state is not known. The outcome text has the BOOT steps
    already: the tab refers to them and does not repeat them."""
    fail = FlashError(FlashFailure.NO_CHIP_ANSWER)
    tab, result = _failed_update(rig, tmp_path, server, SimFlasher(server, fail=fail))
    assert result.download_mode_likely is None and result.stage is Stage.WRITE
    text = tab.recovery.text()
    assert tab.recovery.isVisibleTo(tab) and text.startswith("The state of the chip is not known")
    assert "probably still in the ROM download mode" not in text
    assert "SAFE shunt" in text and "BOOT and RESET steps above" in text
    assert fv.BOOT_STEPS not in text and fv.BOOT_STEPS in tab.outcome_text.text()


def test_the_refusal_of_the_core_ends_the_update_without_a_write(
    rig: UiRig, tmp_path: Path, server: SimServer, confirm: list[str]
) -> None:
    tab = open_tab(rig)
    connect(rig)
    select(rig, write_file(tmp_path))
    control = rig.window.firmware
    flasher = use_fakes(control, server)
    assert tab.ask_update()
    rig.emit(ControllerReleased(3, False, False, PORT, "The strobe is armed."))
    process_events()
    assert not control.busy and flasher.writes == []
    assert control.result is not None and control.result.outcome is Outcome.REFUSED
    assert "The strobe is armed." in control.result.text
    assert releases(rig) == [True]  # the core did not release: nothing to take back


def test_a_cancel_before_the_write_writes_nothing(
    rig: UiRig, tmp_path: Path, server: SimServer, confirm: list[str]
) -> None:
    tab = open_tab(rig)
    connect(rig)
    select(rig, write_file(tmp_path))
    control = rig.window.firmware
    # 1. While the app releases the port.
    flasher = use_fakes(control, server)
    assert tab.ask_update()
    tab.cancel_button.click()
    assert not control.busy and control.result is not None
    assert control.result.outcome is Outcome.CANCELLED
    assert releases(rig) == [True, False]
    answer_release(rig)  # a late answer of the core changes nothing
    assert not control.busy
    # 2. In the update, before the write.
    go_on = threading.Event()

    class Waits(SimFlasher):
        def unavailable(self) -> str | None:
            # The tab also asks in the UI thread (tool_missing): only the update waits.
            if threading.current_thread() is not threading.main_thread():
                go_on.wait(10.0)
            return None

    flasher = use_fakes(control, server, Waits(server))
    assert tab.ask_update()
    answer_release(rig)
    assert control.state == firmware_panel.RUNNING and tab.cancel_button.isEnabled()
    tab.cancel_button.click()
    go_on.set()
    wait_until(control, lambda: not control.busy)
    assert control.result is not None and control.result.outcome is Outcome.CANCELLED
    assert flasher.writes == [] and releases(rig) == [True, False, True, False]


def test_no_answer_of_the_core_ends_the_update_after_the_time_limit(
    rig: UiRig, tmp_path: Path, server: SimServer, confirm: list[str]
) -> None:
    tab = open_tab(rig)
    connect(rig)
    select(rig, write_file(tmp_path))
    control = rig.window.firmware
    flasher = use_fakes(control, server)
    control._release_timeout_s = 0.2
    assert tab.ask_update()
    wait_until(control, lambda: not control.busy, timeout=5.0)
    assert control.result is not None and control.result.outcome is Outcome.REFUSED
    assert "did not release the port" in control.result.text and flasher.writes == []
    assert releases(rig) == [True, False]


def test_the_result_goes_to_the_message_area_at_its_level(rig: UiRig) -> None:
    control = rig.window.firmware
    got: list[tuple[str, str]] = []
    control.report.connect(lambda level, text: got.append((level, text)))
    rig.start()
    for outcome, level in (
        (Outcome.UPDATED, "info"),
        (Outcome.NOT_CONFIRMED, "warning"),
        (Outcome.PROTOCOL_NOT_SUPPORTED, "error"),
        (Outcome.FAILED, "error"),
        (Outcome.REFUSED, "warning"),
        (Outcome.CANCELLED, "info"),
    ):
        control._finish(UpdateResult(outcome, Stage.CONFIRM, "text", "0.7.0"))
        assert got[-1][0] == level and got[-1][1].startswith("Firmware update: ")


# ----- the texts without Qt -----------------------------------------------------------------------


def test_the_version_change_names_a_downgrade_and_the_same_version() -> None:
    assert fv.version_change("0.5.0", "0.6.0")[0] == "newer"
    assert fv.version_change("0.6.0", "0.6.0")[0] == "same"
    assert fv.version_change("0.7.0", "0.6.0")[0] == "older"
    assert fv.version_change("0.6.0-sim", "0.6.0")[0] == "other build"
    assert fv.version_change(None, "0.6.0")[0] == "unknown"


def test_the_progress_covers_the_stages_in_order() -> None:
    from flopshot.firmware import Progress

    values = [
        fv.progress_percent(Progress(stage, 1.0 if stage is Stage.WRITE else None, ""))
        for stage in Stage
    ]
    assert values == sorted(values) and fv.progress_percent(None) == 0
    assert fv.progress_percent(Progress(Stage.WRITE, 0.5, "")) == 50


def test_the_recovery_text_goes_only_with_a_failure_in_the_download_mode() -> None:
    def result(**kw: Any) -> UpdateResult:
        kw.setdefault("outcome", Outcome.FAILED)
        kw.setdefault("stage", Stage.WRITE)
        text = kw.pop("text", "t")
        return UpdateResult(kw.pop("outcome"), kw.pop("stage"), text, "0.7.0", **kw)

    likely = fv.recovery_text(result(download_mode_likely=True))
    assert likely.startswith(fv.RECOVERY_TEXT) and "hold the BOOT button" in likely
    # The outcome text has the steps: the tab does not repeat them.
    with_steps = result(download_mode_likely=True, text=f"x {fv.BOOT_STEPS}")
    assert fv.recovery_text(with_steps) == fv.RECOVERY_TEXT
    assert fv.recovery_text(result(download_mode_likely=False)) == ""
    # An error of the flasher in the write: not known. The text "t" has no BOOT steps: the
    # tab gives them.
    unknown = fv.recovery_text(result())
    assert unknown.startswith("The state of the chip is not known")
    assert "hold the BOOT button" in unknown and "then push Update again" in unknown
    assert "ROM download mode" not in unknown
    assert fv.recovery_text(result(stage=Stage.PREPARE)) == ""
    assert fv.recovery_text(result(stage=Stage.RECONNECT)) == ""
    assert fv.recovery_text(result(outcome=Outcome.NOT_CONFIRMED)) == ""


def test_the_notice_tells_to_fit_the_safe_shunt_and_states_no_unmeasured_fact(
    rig: UiRig,
) -> None:
    from flopshot.firmware.update import SAFE_SHUNT_TEXT

    assert SAFE_SHUNT_TEXT in fv.NOTICE_TEXT
    assert "every firmware update" in fv.NOTICE_TEXT and "Park it again" in fv.NOTICE_TEXT
    assert "hold the flash command" not in fv.NOTICE_TEXT  # no statement of a fact
    tab = open_tab(rig)
    notice = tab.findChild(QLabel, "fw_notice")
    assert notice is not None and notice.text() == fv.NOTICE_TEXT


def test_the_app_text_after_a_result_fits_the_app() -> None:
    from flopshot.firmware import ControllerInfo
    from flopshot.firmware.flasher import FAILURE_TEXT

    def result(outcome: Outcome, text: str = "t", **kw: Any) -> UpdateResult:
        return UpdateResult(outcome, Stage.CONTROLLER, text, "0.7.0", **kw)

    assert fv.app_text(result(Outcome.UPDATED)) == fv.NEW_SESSION_TEXT
    busy = result(Outcome.FAILED, FAILURE_TEXT[FlashFailure.PORT_BUSY] + " (COM5)")
    assert fv.app_text(busy) == fv.APP_PORT_BUSY_TEXT
    no_open = ControllerInfo(PORT, False, open_error="Access is denied")
    assert fv.app_text(result(Outcome.REFUSED, before=no_open)) == fv.APP_PORT_BUSY_TEXT
    armed = ControllerInfo(PORT, True, "0.6.0", 4, strobe="armed", sequencer="ready")
    assert fv.app_text(result(Outcome.REFUSED, before=armed)) == fv.APP_STROBE_TEXT
    free = ControllerInfo(PORT, True, "0.6.0", 4, strobe="disarmed", sequencer="idle")
    assert fv.app_text(result(Outcome.REFUSED, before=free)) == ""
    assert fv.app_text(result(Outcome.FAILED)) == ""


def test_the_status_row_shows_a_released_port_as_released() -> None:
    from flopshot.ui import status, style

    released = LinkStatus(1, False, False, "released", None, PORT, released=True)
    assert status.link_text(released) == ("Controller RELEASED (firmware update)", style.WARNING)
    lost = LinkStatus(2, False, False, "lost", None, PORT)
    assert status.link_text(lost)[0] == "Controller DISCONNECTED"


def test_the_take_back_status_shows_not_connected(rig: UiRig) -> None:
    """The core emits a LinkStatus at the take-back (not released, not connected): the tab
    and the status row leave RELEASED also if the controller does not come back."""
    from flopshot.core.core import RELEASED_TEXT, TAKE_BACK_TEXT

    tab = open_tab(rig)
    connect(rig)
    rig.emit(LinkStatus(5, False, False, RELEASED_TEXT, None, PORT, released=True))
    badge = rig.window.status_row.controller_label
    assert tab.state.text() == "RELEASED"
    assert "Controller RELEASED (firmware update)" in badge.text()
    rig.emit(LinkStatus(6, False, False, TAKE_BACK_TEXT, None, PORT))
    assert tab.state.text() == "NOT CONNECTED" and tab.detail.text() == TAKE_BACK_TEXT
    assert "DISCONNECTED" in badge.text()
