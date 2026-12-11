"""Fakes for the tests of the firmware update (issue #195): a flasher that "loads" the file into
the simulated controller, a transport that opens but never answers (an empty board), a console
without a hello record (an old firmware), and port identities."""

from __future__ import annotations

import threading
import time
from pathlib import Path

from flopshot.firmware.flasher import FlashError, FlashReport, WriteProgress
from flopshot.firmware.image import inspect_image
from flopshot.firmware.update import PortIdentity
from flopshot.link.transport import Transport, TransportError
from flopshot.sim import SimServer


class SimFlasher:
    """Writes into the simulated controller: after the write, the controller restarts (the
    connection closes, as the USB port at a reset) with the version of the file.

    ``fail``: raise this error in place of the write. ``reported_fw``/``reported_proto``: the
    controller reports these after the restart (a different build). ``dead``: the controller
    does not come back (the server closes)."""

    def __init__(
        self,
        server: SimServer | None,
        *,
        fail: FlashError | None = None,
        reported_fw: str | None = None,
        reported_proto: int | None = None,
        dead: bool = False,
        missing: str | None = None,
    ) -> None:
        self.server = server
        self.fail = fail
        self.reported_fw = reported_fw
        self.reported_proto = reported_proto
        self.dead = dead
        self.missing = missing
        self.writes: list[tuple[str, bytes]] = []
        self.progress: list[float] = []
        self.lines_at_write: list[str] = []
        self.port_free_at_write: bool | None = None

    def unavailable(self) -> str | None:
        return self.missing

    def write(self, port: str, path: Path, progress: WriteProgress) -> FlashReport:
        data = path.read_bytes()
        self.writes.append((port, data))
        if self.server is not None:
            self.lines_at_write = list(self.server.controller.lines_received)
            self.port_free_at_write = self.server._conn is None  # the tool released the port
        if self.fail is not None:
            raise self.fail
        image = inspect_image(path)  # the written content is a good file
        for f in (0.0, 0.25, 0.5, 0.75, 1.0):
            progress(f)
            self.progress.append(f)
        if self.server is not None:
            controller = self.server.controller
            if self.reported_proto is not None:
                controller.proto = self.reported_proto
            controller.fw = self.reported_fw or image.version
            if self.dead:
                self.server.close()
            else:
                self.server.restart(disconnect=True)
        return FlashReport(verified=True, chip="ESP32-S3", log=("Hash of data verified.",))


#: The identity of the USB Serial/JTAG port of the controller, and of a USB to UART bridge.
ESPRESSIF_PORT = PortIdentity(0x303A, 0x1001, "USB JTAG/serial debug unit (COM5)")
UART_BRIDGE_PORT = PortIdentity(0x10C4, 0xEA60, "Silicon Labs CP210x USB to UART Bridge (COM7)")


def identity_of(identity: PortIdentity | None):  # noqa: ANN201
    """A port lookup that gives ``identity`` for each port name."""
    return lambda port: identity


class ConsoleTransport(Transport):
    """A port with a console and no hello record. ``answers`` maps a command line to its
    answer text; the console echoes each line ("> info"). ``noise``: bytes that the port sends
    at the open (without a line end). ``written`` keeps the lines that the tool sent."""

    def __init__(self, answers: dict[str, str] | None = None, noise: bytes = b"") -> None:
        super().__init__()
        self._open = False
        self._answers = answers or {}
        self._noise = noise
        self._out = b""
        self._lock = threading.Lock()
        self.written: list[str] = []

    @property
    def name(self) -> str:
        return "console"

    @property
    def is_open(self) -> bool:
        return self._open

    def open(self) -> None:
        self._open = True
        with self._lock:
            self._out = self._noise

    def close(self) -> None:
        self._open = False

    def _read_some(self, timeout: float) -> bytes:
        if not self._open:
            raise TransportError("the port is not open")
        with self._lock:
            data, self._out = self._out, b""
        if not data:
            time.sleep(min(timeout, 0.02))
        return data

    def _write_bytes(self, data: bytes) -> None:
        if not self._open:
            raise TransportError("the port is not open")
        for line in data.decode().split("\n"):
            if not line:
                continue
            self.written.append(line)
            if not self._answers:
                continue
            answer = self._answers.get(
                line, f"Refused: The command '{line}' is not known. Type 'help'.\n"
            )
            with self._lock:
                self._out += f"> {line}\r\n{answer}".encode()


def firmware_020_armed() -> ConsoleTransport:
    """Firmware 0.2.0 on the bench, armed: a console with 'arm', no hello record, no 'stop'
    (the probe fw020.py of the review of #197)."""
    return ConsoleTransport(
        {
            "info": "FlopShot controller 0.2.0\r\nStrobe         armed. Type 'status'.\r\n",
            "status": "State          armed\r\nMode           bench\r\n",
        }
    )


class SilentTransport(Transport):
    """A port that opens and never sends a line: a board without firmware, or in the ROM
    download mode. ``written`` keeps the lines that the tool sent."""

    def __init__(self, *, opens: bool = True) -> None:
        super().__init__()
        self._open = False
        self._opens = opens
        self.written: list[str] = []

    @property
    def name(self) -> str:
        return "silent"

    @property
    def is_open(self) -> bool:
        return self._open

    def open(self) -> None:
        if not self._opens:
            raise TransportError("cannot open COM99: PermissionError(13, 'Access is denied.')")
        self._open = True

    def close(self) -> None:
        self._open = False

    def _read_some(self, timeout: float) -> bytes:
        if not self._open:
            raise TransportError("the port is not open")
        time.sleep(min(timeout, 0.02))
        return b""

    def _write_bytes(self, data: bytes) -> None:
        if not self._open:
            raise TransportError("the port is not open")
        self.written += [ln for ln in data.decode().split("\n") if ln]
