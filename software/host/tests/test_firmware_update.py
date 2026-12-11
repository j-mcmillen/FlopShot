"""The firmware update sequence (flopshot.firmware.update, issue #195) with the simulated
controller and fake flashers: no hardware, no esptool. Each test checks what the controller
received: never an arm command."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace

import pytest
from firmware_fakes import SilentTransport, SimFlasher
from firmware_images import ImageSpec, merged_image
from test_core_safety import is_arm_command

from flopshot.firmware.flasher import FlashError, FlashFailure
from flopshot.firmware.image import FirmwareImage, inspect_bytes
from flopshot.firmware.update import (
    UPDATE_COMMANDS,
    ControllerInfo,
    Outcome,
    Progress,
    Stage,
    UpdateTiming,
    UpdateTransport,
    check_update_line,
    parse_state,
    read_controller,
    update_firmware,
)
from flopshot.link.check import UnsafeCommand
from flopshot.link.protocol import dumps_record
from flopshot.link.transport import TcpTransport, Transport
from flopshot.sim import SimServer

FAST = UpdateTiming(
    hello_s=3.0,
    hello_try_s=0.3,
    request_s=1.0,
    console_s=0.3,
    release_s=0.2,
    reconnect_s=5.0,
    reopen_s=0.1,
)


@pytest.fixture
def server() -> Iterator[SimServer]:
    s = SimServer(port=0, seed=7)
    s.start()
    yield s
    s.close()
    assert not [ln for ln in s.controller.lines_received if is_arm_command(ln)]


@pytest.fixture
def image() -> FirmwareImage:
    return inspect_bytes(merged_image(ImageSpec(version="0.7.0")), "fw.bin")


def _tcp(server: SimServer):  # noqa: ANN202
    return lambda: TcpTransport("127.0.0.1", server.port)


def _commands(server: SimServer) -> list[str]:
    """The command words that the controller received (without the request numbers)."""
    return _words(server.controller.lines_received)


def _words(lines: list[str]) -> list[str]:
    out = []
    for line in lines:
        words = line.split()
        out.append(words[1] if words and words[0].startswith("@") else words[0])
    return out


def test_the_update_writes_the_file_and_confirms_the_new_version(
    server: SimServer, image: FirmwareImage
) -> None:
    flasher = SimFlasher(server)
    seen: list[Progress] = []
    result = update_firmware(
        "COM5", image, progress=seen.append, flasher=flasher,
        transport_factory=_tcp(server), timing=FAST,
    )  # fmt: skip
    assert result.outcome is Outcome.UPDATED, result.text
    assert result.stage is Stage.CONFIRM
    assert result.after_fw == "0.7.0" and result.after_proto == 4
    assert result.before is not None and result.before.fw == "0.6.0-sim"
    assert result.before.simulated and result.stop_sent and not result.recovery
    assert result.verified is True
    # The written bytes are the checked bytes, on the given port.
    assert flasher.writes == [("COM5", image.data)]
    # Before the write: the state was read, stop was sent, and the port was free.
    assert "status" in _words(flasher.lines_at_write) and "stop" in _commands(server)
    assert any(ln.startswith("@") and ln.endswith(" stop") for ln in flasher.lines_at_write)
    assert flasher.port_free_at_write is True
    assert set(_commands(server)) <= UPDATE_COMMANDS
    stages = [p.stage for p in seen]
    order = [Stage.PREPARE, Stage.CONTROLLER, Stage.RELEASE, Stage.WRITE, Stage.RECONNECT]
    assert [s for i, s in enumerate(stages) if i == 0 or stages[i - 1] != s][:5] == order
    assert stages[-1] is Stage.CONFIRM
    fractions = [p.fraction for p in seen if p.stage is Stage.WRITE]
    assert fractions[0] == 0.0 and fractions[-1] == 1.0


def test_the_update_is_refused_while_the_strobe_is_armed(
    server: SimServer, image: FirmwareImage
) -> None:
    server.controller.test_ready(300)
    flasher = SimFlasher(server)
    result = update_firmware(
        "COM5", image, flasher=flasher, transport_factory=_tcp(server), timing=FAST
    )
    assert result.outcome is Outcome.REFUSED and result.stage is Stage.CONTROLLER
    assert "armed" in result.text
    assert result.before is not None and result.before.strobe == "armed"
    assert flasher.writes == []
    assert "stop" not in _commands(server)  # the session of the user continues
    assert server.controller.armed


def test_read_controller_reports_the_version_and_the_state(server: SimServer) -> None:
    info = read_controller("COM5", transport_factory=_tcp(server), timing=FAST)
    assert info.answered and info.fw == "0.6.0-sim" and info.proto == 4 and info.simulated
    assert info.strobe == "disarmed" and info.sequencer == "idle"
    assert info.refusal() is None
    assert "stop" not in _commands(server)


def test_a_cancel_before_the_write_writes_nothing(server: SimServer, image: FirmwareImage) -> None:
    flasher = SimFlasher(server)
    stages: list[Stage] = []

    def progress(p: Progress) -> None:
        stages.append(p.stage)

    result = update_firmware(
        "COM5", image, progress=progress, cancel=lambda: Stage.RELEASE in stages,
        flasher=flasher, transport_factory=_tcp(server), timing=FAST,
    )  # fmt: skip
    assert result.outcome is Outcome.CANCELLED and result.stage is Stage.RELEASE
    assert flasher.writes == []
    assert "Nothing was written" in result.text


def test_a_cancel_at_the_start_does_not_open_the_port(image: FirmwareImage) -> None:
    opened: list[int] = []

    def factory() -> Transport:
        opened.append(1)
        return SilentTransport()

    flasher = SimFlasher(None)
    result = update_firmware(
        "COM5", image, cancel=lambda: True, flasher=flasher, transport_factory=factory,
        timing=FAST,
    )  # fmt: skip
    assert result.outcome is Outcome.CANCELLED and result.stage is Stage.PREPARE
    assert opened == [] and flasher.writes == []


def test_a_board_without_an_answer_is_updated_as_recovery(image: FirmwareImage) -> None:
    ports: list[SilentTransport] = []

    def factory() -> Transport:
        ports.append(SilentTransport())
        return ports[-1]

    flasher = SimFlasher(None)
    timing = replace(FAST, hello_s=1.0, reconnect_s=1.0)
    result = update_firmware(
        "COM5", image, flasher=flasher, transport_factory=factory, timing=timing
    )
    assert result.recovery and result.before is not None and not result.before.answered
    assert any("recovery" in n for n in result.notes)
    assert flasher.writes == [("COM5", image.data)]
    # Written and verified, but the silent board gives no hello: not confirmed.
    assert result.outcome is Outcome.NOT_CONFIRMED and result.stage is Stage.RECONNECT
    assert result.verified is True
    assert "stop" in ports[0].written  # the console stop before the release
    assert all(check_update_line(line) for p in ports for line in p.written)


def test_a_port_that_does_not_open_is_refused(image: FirmwareImage) -> None:
    flasher = SimFlasher(None)
    timing = replace(FAST, hello_s=0.5)
    result = update_firmware(
        "COM99", image, flasher=flasher, transport_factory=lambda: SilentTransport(opens=False),
        timing=timing,
    )  # fmt: skip
    assert result.outcome is Outcome.REFUSED and result.stage is Stage.CONTROLLER
    assert "Cannot open the port COM99" in result.text and "Access is denied" in result.text
    assert flasher.writes == []


def test_a_missing_esptool_is_refused_before_the_port_opens(image: FirmwareImage) -> None:
    opened: list[int] = []
    flasher = SimFlasher(None, missing="The program esptool is not installed.")
    result = update_firmware(
        "COM5", image, flasher=flasher,
        transport_factory=lambda: opened.append(1) or SilentTransport(), timing=FAST,
    )  # fmt: skip
    assert result.outcome is Outcome.REFUSED and result.stage is Stage.PREPARE
    assert "esptool" in result.text and opened == [] and flasher.writes == []


def test_a_changed_file_content_is_refused(image: FirmwareImage) -> None:
    bad = replace(image, data=image.data[:-1] + b"\x00")
    result = update_firmware("COM5", bad, flasher=SimFlasher(None), timing=FAST)
    assert result.outcome is Outcome.REFUSED and result.stage is Stage.PREPARE


@pytest.mark.parametrize(
    ("error", "download_mode", "words"),
    [
        (FlashError(FlashFailure.NO_CHIP_ANSWER, "Failed to connect"), None, "BOOT"),
        (FlashError(FlashFailure.PORT_BUSY, "could not open port"), False, "busy"),
        (
            FlashError(FlashFailure.WRONG_CHIP, "This chip is ESP32", connected=True),
            True,
            "ROM download mode",
        ),
        (   # esptool 5 resets the chip after a verification error: not in the download mode
            FlashError(
                FlashFailure.VERIFY_FAILED, connected=True, write_started=True, reset_seen=True
            ),
            False,
            "part of the file",
        ),
        (FlashError(FlashFailure.PORT_LOST, connected=True, write_started=True), True, "USB cable"),
    ],
)  # fmt: skip
def test_a_failed_write_gives_the_stage_the_reason_and_the_download_mode(
    server: SimServer, image: FirmwareImage, error: FlashError, download_mode: bool, words: str
) -> None:
    flasher = SimFlasher(server, fail=error)
    result = update_firmware(
        "COM5", image, flasher=flasher, transport_factory=_tcp(server), timing=FAST
    )
    assert result.outcome is Outcome.FAILED and result.stage is Stage.WRITE
    assert result.download_mode_likely is download_mode
    assert result.write_started is error.write_started
    assert words in result.text
    assert ("ROM download mode" in result.text) is (download_mode is True)
    if error.write_started:
        assert "Do the update again" in result.text
    assert len(flasher.writes) == 1


def test_a_flasher_bug_is_a_failure_not_an_exception(
    server: SimServer, image: FirmwareImage
) -> None:
    class Broken(SimFlasher):
        def write(self, port, path, progress):  # noqa: ANN001, ANN201
            raise RuntimeError("bug")

    result = update_firmware(
        "COM5", image, flasher=Broken(server), transport_factory=_tcp(server), timing=FAST
    )
    assert result.outcome is Outcome.FAILED and "RuntimeError: bug" in result.text


def test_a_different_version_after_the_reset_is_not_confirmed(
    server: SimServer, image: FirmwareImage
) -> None:
    flasher = SimFlasher(server, reported_fw="0.6.0")
    result = update_firmware(
        "COM5", image, flasher=flasher, transport_factory=_tcp(server), timing=FAST
    )
    assert result.outcome is Outcome.NOT_CONFIRMED and result.stage is Stage.CONFIRM
    assert result.after_fw == "0.6.0" and "0.7.0" in result.text


def test_a_protocol_that_the_app_does_not_support_is_reported(
    server: SimServer, image: FirmwareImage
) -> None:
    flasher = SimFlasher(server, reported_proto=5)
    result = update_firmware(
        "COM5", image, flasher=flasher, transport_factory=_tcp(server), timing=FAST
    )
    assert result.outcome is Outcome.PROTOCOL_NOT_SUPPORTED, result.text
    assert result.after_fw == "0.7.0" and result.after_proto == 5


def test_no_hello_after_the_reset_is_not_confirmed(server: SimServer, image: FirmwareImage) -> None:
    flasher = SimFlasher(server, dead=True)
    timing = replace(FAST, reconnect_s=1.0)
    result = update_firmware(
        "COM5", image, flasher=flasher, transport_factory=_tcp(server), timing=timing
    )
    assert result.outcome is Outcome.NOT_CONFIRMED and result.stage is Stage.RECONNECT
    assert "RESET" in result.text


# --- Protocol 1 (console only) --------------------------------------------------------------


class Protocol1Board(Transport):
    """A firmware with protocol 1: no requests. It answers 'info' with a hello record and
    'status' and 'shot' with console text."""

    def __init__(self, strobe: str = "disarmed", sequencer: str = "IDLE") -> None:
        super().__init__()
        self._open = False
        self._out: list[str] = []
        self.strobe, self.sequencer = strobe, sequencer
        self.written: list[str] = []

    @property
    def name(self) -> str:
        return "p1"

    @property
    def is_open(self) -> bool:
        return self._open

    def open(self) -> None:
        self._open = True

    def close(self) -> None:
        self._open = False

    def _read_some(self, timeout: float) -> bytes:
        import time

        if self._out:
            return (self._out.pop(0) + "\r\n").encode()
        time.sleep(min(timeout, 0.01))
        return b""

    def _write_bytes(self, data: bytes) -> None:
        for line in data.decode().split("\n"):
            if not line:
                continue
            self.written.append(line)
            if line == "info":
                self._out.append(dumps_record({"t": "hello", "fw": "0.3.0", "proto": 1}))
            elif line == "status":
                self._out += [f"State          {self.strobe}", "Mode           none"]
            elif line == "shot":
                self._out += [f"Sequencer state      {self.sequencer}", "Ignored triggers     0"]


def test_a_protocol_1_firmware_is_read_on_the_console() -> None:
    board = Protocol1Board()
    info = read_controller("COM5", transport_factory=lambda: board, timing=FAST)
    assert info.answered and info.fw == "0.3.0" and info.proto == 1
    assert info.strobe == "disarmed" and info.sequencer == "idle"
    armed = Protocol1Board(strobe="armed", sequencer="READY")
    info = read_controller("COM5", transport_factory=lambda: armed, timing=FAST)
    assert info.strobe == "armed" and "armed" in (info.refusal() or "")


# --- The parts ------------------------------------------------------------------------------


def test_the_state_of_the_firmware_texts_and_of_the_simulator() -> None:
    status = "State          armed\nMode           normal\nSeconds left   288\n"
    shot = "Sequencer state      READY\nIgnored triggers     0\nNo shot since start-up.\n"
    assert parse_state(status, shot) == ("armed", "ready")
    assert parse_state("State          disarmed\n", "Sequencer state      IDLE\n") == (
        "disarmed",
        "idle",
    )
    assert parse_state("state idle, arm none, 0 s remain, bank 14980 mV, shots 0", None) == (
        "disarmed",
        "idle",
    )
    assert parse_state("state ready, arm bench, 59 s remain", None) == ("armed", "ready")
    assert parse_state(None, None) == (None, None)
    assert parse_state("Unknown command 'status'.", None) == (None, None)


@pytest.mark.parametrize(
    ("info", "allowed"),
    [
        (ControllerInfo("COM5", True, "0.6.0", 4, strobe="disarmed", sequencer="idle"), True),
        (ControllerInfo("COM5", True, "0.6.0", 4, strobe="fault", sequencer="idle"), True),
        (ControllerInfo("COM5", True, "0.6.0", 4, strobe="armed", sequencer="idle"), False),
        (ControllerInfo("COM5", True, "0.6.0", 4, strobe="self test", sequencer="idle"), False),
        (ControllerInfo("COM5", True, "0.6.0", 4, strobe="disarmed", sequencer="lockout"), False),
        (ControllerInfo("COM5", True, "0.6.0", 4, strobe=None, sequencer="idle"), False),
        (ControllerInfo("COM5", True, "0.6.0", 4, strobe="disarmed", sequencer=None), False),
        (ControllerInfo("COM5", True, "0.6.0", None), False),
        (ControllerInfo("COM5", False), True),  # the recovery case
        (ControllerInfo("COM5", False, open_error="busy"), False),
    ],
)
def test_the_update_starts_only_with_a_disarmed_idle_or_silent_controller(
    info: ControllerInfo, allowed: bool
) -> None:
    assert (info.refusal() is None) is allowed


@pytest.mark.parametrize(
    "line",
    ["ready 30", "ready", "arm", "set flash_count 4", "@3 ready 30", "stop now", "", "info\nready",
     "dump 10", "trig", "ball present", "@x stop"],
)  # fmt: skip
def test_the_guard_refuses_every_other_line(line: str) -> None:
    with pytest.raises(UnsafeCommand):
        check_update_line(line)
    port = SilentTransport()
    port.open()
    with pytest.raises(UnsafeCommand):
        UpdateTransport(port).write_line(line)
    if line:  # an empty line sends nothing to check
        with pytest.raises(UnsafeCommand):
            UpdateTransport(port)._write_bytes(line.encode() + b"\n")
    assert port.written == []


def test_the_guard_lets_the_update_commands_through() -> None:
    port = SilentTransport()
    port.open()
    guard = UpdateTransport(port)
    for line in ("info", "status", "shot", "stop", "@12 stop", "@7 clock"):
        guard.write_line(line)
    assert port.written == ["info", "status", "shot", "stop", "@12 stop", "@7 clock"]
    assert not any(is_arm_command(c) for c in UPDATE_COMMANDS)
