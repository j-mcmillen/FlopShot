"""The real flasher: esptool (Espressif, GPL-2.0-or-later) in a separate Python process.

esptool is a dependency of the app (``pyproject.toml``: ``esptool>=5.0,<6``). This module does
not import it: the app, the tests and ``flopshot --env`` operate without it. ``unavailable()``
finds it with ``importlib.util.find_spec``; a missing esptool gives a plain text
(``FlashFailure.NO_TOOL``).

Why a separate process, not ``esptool.main(<arguments>)`` in the app process: the argument
list is the same stable interface, and the process

- cannot end the app with ``sys.exit``,
- does not take ``sys.stdout`` of the app (a redirect of ``sys.stdout`` is global: it would
  also catch the output of the other threads of the app),
- always releases the serial port when it ends, also after an error,
- can be stopped after a time-out.

The process is ``<python of the app> -I -u -X utf8 -m esptool <arguments>`` (``esptool_command``):

- ``-I`` (isolated mode): Python does not put the current folder or the folder of a script on
  the module path, ignores the ``PYTHON*`` variables and the user site folder. So only the
  esptool of the environment of the app runs, not an ``esptool`` folder in the current folder
  or on ``PYTHONPATH``. The site folder of the virtual environment still loads (checked with
  esptool 5.7.0: ``python -I -m esptool version``).
- ``-u``: no output buffer (``-I`` ignores ``PYTHONUNBUFFERED``). ``-X utf8``: the output is
  UTF-8 (``-I`` ignores ``PYTHONIOENCODING``).
- The working folder is the temporary folder of the file (esptool reads ``esptool.cfg``,
  ``setup.cfg`` and ``tox.ini`` from it). The environment has no ``PYTHON*`` and no
  ``ESPTOOL_*`` variables (``esptool_environment``): esptool takes defaults of its options and
  its configuration file from ``ESPTOOL_*`` variables.
- On Windows the process has no console window and its own process group; on other systems
  its own session. So Ctrl+C in the terminal of the command does not reach esptool.
- A packed app (``sys.frozen``, for example PyInstaller) cannot start ``-m esptool`` with its
  own program file: the flasher then refuses with ``NO_TOOL`` and a plain text.

The arguments (esptool 5.x, commands and options with dashes):

    --chip esp32s3 --port <port> --before default-reset --after hard-reset
    write-flash --flash-mode keep --flash-freq keep --flash-size keep 0x0 <file>

- ``--chip esp32s3``: esptool refuses a different chip ("Wrong chip argument?").
- ``--before default-reset``: esptool resets the chip into the ROM download mode. On the USB
  Serial/JTAG port it uses the reset sequence of that port.
- ``write-flash`` verifies each written region with a hash of the flash content ("Hash of
  data verified."); a difference is an error. esptool 5 has no ``--verify`` option.
- ``keep``: esptool does not change the flash parameters in the bootloader header.
- ``--after hard-reset``: the new firmware starts. The USB port disappears and comes back.
  esptool 5 does this reset at the end of the command also after an error of the write or of
  the verification. Then the chip is not in the ROM download mode after the failure
  (``flasher.download_mode_likely``).

The texts that this module looks for in the output (progress, "Hash of data verified", the
reset, the error texts) are compared with the source of esptool 5.7.0 and of pyserial 3.5.
Some texts of the port errors come from Windows at run time ("Access is denied", "The device
does not recognize the command"). NOT VERIFIED: no run on a chip. If esptool changes a text,
the update still operates, but the progress or the kind of a failure can be less exact (the
failure then has the kind ``OTHER`` and the last lines of the output).
"""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
import threading
from collections.abc import Callable, Mapping, Sequence
from importlib import metadata
from pathlib import Path

from flopshot.firmware.flasher import FlashError, FlashFailure, FlashReport, WriteProgress

#: The lowest esptool version of ``pyproject.toml``. The arguments need esptool 5.
ESPTOOL_MIN_VERSION = "5.0"
#: The time limit of one esptool run. A write of 2 MB takes some 30 s on the USB port.
ESPTOOL_TIMEOUT_S = 300.0
#: The address of the merged file.
WRITE_ADDRESS = "0x0"
#: The prefixes of the environment variables that the esptool process does not get.
REMOVED_ENV_PREFIXES = ("PYTHON", "ESPTOOL_")
#: The text of the refusal in a packed app.
FROZEN_TEXT = (
    "This program is a packed app: it cannot start esptool. Load the firmware with the "
    "command flopshot-firmware-update of a Python installation of FlopShot, or with the "
    'esptool-js page (firmware README, section "Load the firmware without ESP-IDF").'
)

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


def esptool_command() -> list[str]:
    """The program and the Python options before the esptool arguments (see the module
    text)."""
    return [sys.executable, "-I", "-u", "-X", "utf8", "-m", "esptool"]


def esptool_environment(base: Mapping[str, str] | None = None) -> dict[str, str]:
    """The environment of the esptool process: ``base`` (default ``os.environ``) without the
    variables that start with ``PYTHON`` or ``ESPTOOL_`` (any case: Windows names do not
    have a case)."""
    base = os.environ if base is None else base
    return {k: v for k, v in base.items() if not k.upper().startswith(REMOVED_ENV_PREFIXES)}


# --- Output of esptool ----------------------------------------------------------------------

#: The progress of the write (esptool 5.7 without a terminal):
#: "Writing at 0x00010000 ======>      23.0% 97.66kB/425.22kB [0s]".
_PROGRESS = re.compile(r"Writing at 0x[0-9a-fA-F]+.*?(\d+(?:\.\d+)?)\s*%")
#: The chip: "Chip type:          ESP32-S3 (QFN56) (revision v0.2)".
_CHIP = re.compile(r"Chip type:\s+(ESP32[-\w]*)")
#: Texts that show that esptool talks with the ROM download mode of the chip.
_CONNECTED = ("Connected to ", "Chip type:", "Uploading stub", "Stub flasher running")
_CONNECTED += ("Running stub", "This chip is", "Configuring flash size", "Changing baud rate")
#: Texts that show that the write (or the erase before it) started.
_WRITE_STARTED = ("Writing at", "Compressed ", "Erasing flash", "Flash will be erased")
_VERIFIED = ("Hash of data verified",)
#: Texts of the reset after the command (``reset_chip``, ``hard_reset``, the watchdog reset
#: of the ESP32-S3 and the custom sequence of a configuration file).
_RESET = ("Hard resetting", "Custom reset sequence executed")

#: Texts of the failures, in the order of the search: esptool 5.7, pyserial 3.5 and the
#: Windows texts in its messages.
_FAILURES: tuple[tuple[FlashFailure, tuple[str, ...]], ...] = (
    (
        FlashFailure.WRONG_CHIP,
        ("Wrong chip argument", "This chip is ", "Unexpected chip"),
    ),
    (FlashFailure.TOO_LARGE, ("will not fit in",)),
    (FlashFailure.WRITE_EMPTY, ("the written flash region is empty",)),
    (
        FlashFailure.VERIFY_FAILED,
        ("does not match data in flash", "MD5 of file does not match", "Verification failed"),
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
    """Reads the output lines of one esptool run: the progress, the stage, the chip.

    An exception of the progress function does not go out of ``line``: the write must not
    stop because of a fault of the display. The first one is kept in ``progress_error``."""

    def __init__(self, progress: WriteProgress) -> None:
        self._progress = progress
        self.lines: list[str] = []
        self.connected = False
        self.write_started = False
        self.verified = False
        self.reset_seen = False
        self.chip: str | None = None
        self.progress_error: Exception | None = None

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
        if any(t in line for t in _RESET):
            self.reset_seen = True
        match = _PROGRESS.search(line)
        if match:
            self.report(min(1.0, max(0.0, float(match.group(1)) / 100.0)))

    def report(self, fraction: float) -> None:
        """Give ``fraction`` to the progress function; keep its exception."""
        try:
            self._progress(fraction)
        except Exception as exc:
            if self.progress_error is None:
                self.progress_error = exc

    def error_line(self) -> str | None:
        """The last line with an error text ("A fatal error occurred: ..."), else the last
        line, else None."""
        for line in reversed(self.lines):
            if "error" in line.lower():
                return line
        return self.lines[-1] if self.lines else None


# --- The process ----------------------------------------------------------------------------


def run_esptool_process(
    args: Sequence[str],
    on_line: Callable[[str], None],
    timeout_s: float = ESPTOOL_TIMEOUT_S,
    *,
    cwd: Path | str | None = None,
    command: Sequence[str] | None = None,
) -> int:
    """Run ``esptool_command() + args`` (``command`` replaces the first part; for the tests).
    Each output line (stdout and stderr) goes to ``on_line``; a carriage return also ends a
    line. Returns the exit code. After ``timeout_s`` the process is stopped and the code is -1.

    The process is never left alone: if ``on_line`` raises, or a ``KeyboardInterrupt``
    arrives while this function reads, it reads on (without ``on_line``) until the process
    ends or the time limit stops it, and then raises that exception. A closed pipe would stop
    esptool in the middle of the write."""
    popen_kw: dict[str, object] = {}
    if os.name == "nt":
        # No console window; an own process group does not get the Ctrl+C of the console.
        popen_kw["creationflags"] = (
            subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        )
    else:
        popen_kw["start_new_session"] = True  # the SIGINT of the terminal does not reach it
    proc = subprocess.Popen(
        [*(command or esptool_command()), *args],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,  # universal newlines: a CR also ends a line
        encoding="utf-8",
        errors="replace",
        env=esptool_environment(),
        cwd=cwd,
        **popen_kw,  # type: ignore[arg-type]
    )
    timed_out = threading.Event()

    def stop() -> None:
        timed_out.set()
        proc.kill()

    timer = threading.Timer(timeout_s, stop)
    timer.daemon = True
    timer.start()
    pending: BaseException | None = None
    try:
        assert proc.stdout is not None
        while True:
            try:
                for line in proc.stdout:
                    if pending is None:
                        try:
                            on_line(line)
                        except BaseException as exc:
                            pending = exc
                break
            except BaseException as exc:  # an interrupt during the read: read on
                pending = pending or exc
        while True:
            try:
                code = proc.wait()
                break
            except BaseException as exc:
                pending = pending or exc
    finally:
        timer.cancel()
    if pending is not None:
        raise pending
    if timed_out.is_set():
        on_line(f"esptool did not end in {timeout_s:.0f} s and was stopped")
        return -1
    return code


class EsptoolFlasher:
    """The ``Flasher`` of the app (see the module text). ``runner`` is for the tests."""

    def __init__(self, runner: Runner | None = None) -> None:
        self._runner = runner

    @staticmethod
    def version() -> str | None:
        try:
            return metadata.version("esptool")
        except metadata.PackageNotFoundError:
            return None

    def _error_if_unavailable(self) -> FlashError | None:
        if self._runner is not None:
            return None
        if getattr(sys, "frozen", False):
            return FlashError(FlashFailure.NO_TOOL, text=FROZEN_TEXT)
        if importlib.util.find_spec("esptool") is None:
            return FlashError(FlashFailure.NO_TOOL)
        return None

    def unavailable(self) -> str | None:
        error = self._error_if_unavailable()
        return None if error is None else error.text

    def write(self, port: str, path: Path, progress: WriteProgress) -> FlashReport:
        error = self._error_if_unavailable()
        if error is not None:
            raise error
        watch = OutputWatch(progress)
        args = esptool_arguments(port, path)
        try:
            if self._runner is None:
                code = run_esptool_process(args, watch.line, cwd=path.parent)
            else:
                code = self._runner(args, watch.line)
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
                reset_seen=watch.reset_seen,
                log=tuple(watch.lines),
            )
        watch.report(1.0)
        return FlashReport(verified=watch.verified, chip=watch.chip, log=tuple(watch.lines))
