"""The real flasher: esptool (Espressif, GPL-2.0-or-later) in a separate Python process.

esptool is a dependency of the app (``pyproject.toml``). This module does not import it: the
app, the tests and ``flopshot --env`` operate without it. ``unavailable()`` finds it with
``importlib.util.find_spec``; a missing esptool gives a plain text (``FlashFailure.NO_TOOL``).

Why a separate process (``python -m esptool <arguments>``), not ``esptool.main(<arguments>)``
in the app process: the argument list is the same stable interface, and the process

- cannot end the app with ``sys.exit``,
- does not take ``sys.stdout`` of the app (a redirect of ``sys.stdout`` is global: it would
  also catch the output of the other threads of the app),
- always releases the serial port when it ends, also after an error,
- can be stopped after a time-out.

The arguments (esptool 5.x, commands and options with dashes):

    --chip esp32s3 --port <port> --before default-reset --after hard-reset
    write-flash --flash-mode keep --flash-freq keep --flash-size keep 0x0 <file>

- ``--chip esp32s3``: esptool refuses a different chip ("Wrong --chip argument?").
- ``--before default-reset``: esptool resets the chip into the ROM download mode. On the USB
  Serial/JTAG port it uses the reset sequence of that port.
- ``write-flash`` verifies each written region with a hash of the flash content ("Hash of
  data verified."); a difference is an error. esptool 5 has no ``--verify`` option.
- ``keep``: esptool does not change the flash parameters in the bootloader header.
- ``--after hard-reset``: the new firmware starts. The USB port disappears and comes back.

NOT VERIFIED: esptool is not installed on the development computer of this module and no
board was connected. The texts that this module looks for in the output of esptool (progress,
"Hash of data verified", the error texts) come from esptool 4.x and 5.x as the author knows
them. If esptool changes a text, the update still operates, but the progress or the kind of a
failure can be less exact (the failure then has the kind ``OTHER`` and the last lines of the
output).
"""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
import threading
from collections.abc import Callable, Sequence
from importlib import metadata
from pathlib import Path

from flopshot.firmware.flasher import FlashError, FlashFailure, FlashReport, WriteProgress

#: The lowest esptool version of ``pyproject.toml``. The arguments need esptool 5.
ESPTOOL_MIN_VERSION = "5.0"
#: The time limit of one esptool run. A write of 2 MB takes some 30 s on the USB port.
ESPTOOL_TIMEOUT_S = 300.0
#: The address of the merged file.
WRITE_ADDRESS = "0x0"

#: A run of esptool: the arguments, a function for each output line; gives the exit code.
Runner = Callable[[Sequence[str], Callable[[str], None]], int]


def esptool_arguments(port: str, path: Path) -> list[str]:
    """The esptool arguments for one update (see the module text)."""
    return [
        "--chip",
        "esp32s3",
        "--port",
        port,
        "--before",
        "default-reset",
        "--after",
        "hard-reset",
        "write-flash",
        "--flash-mode",
        "keep",
        "--flash-freq",
        "keep",
        "--flash-size",
        "keep",
        WRITE_ADDRESS,
        str(path),
    ]


# --- Output of esptool ----------------------------------------------------------------------

#: The progress of the write: "Writing at 0x00010000... (12 %)" (esptool 4) and
#: "Writing at 0x00010000 [====>    ] 12.3% 4096/32768 bytes..." (esptool 5).
_PROGRESS = re.compile(r"Writing at 0x[0-9a-fA-F]+.*?(\d+(?:\.\d+)?)\s*%")
#: The chip: "Chip is ESP32-S3 (QFN56) ..." (esptool 4), "Chip type: ESP32-S3 ..." (esptool 5).
_CHIP = re.compile(r"(?:Chip is|Chip type:)\s+(ESP32[-\w]*)")
#: Texts that show that esptool talks with the ROM download mode of the chip.
_CONNECTED = ("Chip is ", "Chip type:", "Uploading stub", "Stub flasher running", "Running stub")
_CONNECTED += ("This chip is", "Configuring flash size", "Changing baud rate")
#: Texts that show that the write (or the erase before it) started.
_WRITE_STARTED = ("Writing at", "Compressed ", "Erasing flash", "Flash will be erased")
_VERIFIED = ("Hash of data verified",)

#: Texts of the failures, in the order of the search. esptool 4 and 5, pyserial on Windows.
_FAILURES: tuple[tuple[FlashFailure, tuple[str, ...]], ...] = (
    (
        FlashFailure.WRONG_CHIP,
        ("Wrong --chip", "This chip is ", "Unexpected chip", "is not an ESP32-S3"),
    ),
    (
        FlashFailure.VERIFY_FAILED,
        (
            "does not match data in flash",
            "MD5 of file does not match",
            "Hash of data does not match",
            "Verification failed",
            "verification failed",
        ),
    ),
    (
        FlashFailure.PORT_BUSY,
        (
            "could not open port",
            "Could not open",
            "port is busy",
            "Access is denied",
            "PermissionError",
            "being used by another process",
        ),
    ),
    (
        FlashFailure.NO_CHIP_ANSWER,
        (
            "Failed to connect",
            "No serial data received",
            "Wrong boot mode",
            "Timed out waiting for packet",
            "Invalid head of packet",
        ),
    ),
    (
        FlashFailure.PORT_LOST,
        (
            "ClearCommError",
            "device disconnected",
            "does not recognize the command",
            "returned no data",
            "GetOverlappedResult",
            "WriteFile failed",
            "Write timeout",
            "Lost connection",
            "SerialException",
        ),
    ),
)


def classify_failure(lines: Sequence[str], *, connected: bool = False) -> FlashFailure:
    """The kind of a failure from the output lines of esptool. ``connected``: esptool talked
    with the chip before, so the port was not busy: an access error of the port then means
    that the port disappeared (pyserial on Windows gives "PermissionError" for both)."""
    text = "\n".join(lines)
    for kind, needles in _FAILURES:
        if any(n in text for n in needles):
            if kind is FlashFailure.PORT_BUSY and connected:
                return FlashFailure.PORT_LOST
            return kind
    return FlashFailure.OTHER


class OutputWatch:
    """Reads the output lines of one esptool run: the progress, the stage, the chip."""

    def __init__(self, progress: WriteProgress) -> None:
        self._progress = progress
        self.lines: list[str] = []
        self.connected = False
        self.write_started = False
        self.verified = False
        self.chip: str | None = None

    def line(self, line: str) -> None:
        line = line.strip()
        if not line:
            return
        self.lines.append(line)
        if any(t in line for t in _CONNECTED):
            self.connected = True
        chip = _CHIP.search(line)
        if chip:
            self.chip = chip.group(1)
        if any(t in line for t in _WRITE_STARTED):
            self.connected = self.write_started = True
        if any(t in line for t in _VERIFIED):
            self.verified = True
        match = _PROGRESS.search(line)
        if match:
            self._progress(min(1.0, max(0.0, float(match.group(1)) / 100.0)))

    def error_line(self) -> str | None:
        """The last line with an error text ("A fatal error occurred: ..."), else the last
        line, else None."""
        for line in reversed(self.lines):
            if "error" in line.lower():
                return line
        return self.lines[-1] if self.lines else None


# --- The process ----------------------------------------------------------------------------


def run_esptool_process(
    args: Sequence[str], on_line: Callable[[str], None], timeout_s: float = ESPTOOL_TIMEOUT_S
) -> int:
    """Run ``python -m esptool <args>``. Each output line (stdout and stderr) goes to
    ``on_line``; a carriage return also ends a line. Returns the exit code. After
    ``timeout_s`` the process is stopped and the code is -1."""
    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # no console window from the app
    proc = subprocess.Popen(
        [sys.executable, "-m", "esptool", *args],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,  # universal newlines: a CR also ends a line
        encoding="utf-8",
        errors="replace",
        env=env,
        creationflags=flags,
    )
    timed_out = threading.Event()

    def stop() -> None:
        timed_out.set()
        proc.kill()

    timer = threading.Timer(timeout_s, stop)
    timer.daemon = True
    timer.start()
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            on_line(line)
        code = proc.wait()
    finally:
        timer.cancel()
    if timed_out.is_set():
        on_line(f"esptool did not end in {timeout_s:.0f} s and was stopped")
        return -1
    return code


class EsptoolFlasher:
    """The ``Flasher`` of the app (see the module text). ``runner`` is for the tests."""

    def __init__(self, runner: Runner | None = None) -> None:
        self._runner = runner or run_esptool_process

    @staticmethod
    def version() -> str | None:
        try:
            return metadata.version("esptool")
        except metadata.PackageNotFoundError:
            return None

    def unavailable(self) -> str | None:
        if self._runner is run_esptool_process and importlib.util.find_spec("esptool") is None:
            return FlashError(FlashFailure.NO_TOOL).text
        return None

    def write(self, port: str, path: Path, progress: WriteProgress) -> FlashReport:
        reason = self.unavailable()
        if reason is not None:
            raise FlashError(FlashFailure.NO_TOOL)
        watch = OutputWatch(progress)
        try:
            code = self._runner(esptool_arguments(port, path), watch.line)
        except OSError as exc:  # the process did not start
            raise FlashError(FlashFailure.OTHER, f"cannot start esptool: {exc}") from exc
        if code != 0:
            kind = classify_failure(watch.lines, connected=watch.connected)
            detail = watch.error_line() or f"exit code {code}"
            raise FlashError(
                kind,
                detail,
                connected=watch.connected,
                write_started=watch.write_started,
                log=tuple(watch.lines),
            )
        progress(1.0)
        return FlashReport(verified=watch.verified, chip=watch.chip, log=tuple(watch.lines))
