"""Fakes for the tests of the firmware update (issue #195): a flasher that "loads" the file into
the simulated controller, and a transport that opens but never answers (an empty board)."""

from __future__ import annotations

import time
from pathlib import Path

from flopshot.firmware.flasher import FlashError, FlashReport, WriteProgress
from flopshot.firmware.image import inspect_image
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
