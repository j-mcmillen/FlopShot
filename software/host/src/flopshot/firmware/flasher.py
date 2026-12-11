"""The interface of the program that writes the firmware file (issue #195).

The update sequence (``flopshot.firmware.update``) uses a ``Flasher``. The real one is
``EsptoolFlasher`` (``flopshot.firmware.esptool_flasher``); the tests use a fake one. A flasher:

- connects to the chip in the ROM download mode (the reset into this mode is its work),
- checks that the chip is an ESP32-S3,
- writes the merged file at the address 0x0 and verifies it,
- resets the chip (hard reset), so that the new firmware starts. esptool 5 also does this
  reset after an error of the write or of the verification.

It reports the progress of the write as a fraction from 0 to 1. It cannot be cancelled: a
cancel request of the user is honoured only before the write starts.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol

#: The progress of the write: a fraction from 0.0 to 1.0.
WriteProgress = Callable[[float], None]


class FlashFailure(StrEnum):
    """The kinds of failure of a write, with a plain text each (``FAILURE_TEXT``)."""

    NO_TOOL = "no_tool"
    PORT_BUSY = "port_busy"
    NO_CHIP_ANSWER = "no_chip_answer"
    WRONG_CHIP = "wrong_chip"
    #: The file is larger than the flash of the chip ("will not fit in").
    TOO_LARGE = "too_large"
    VERIFY_FAILED = "verify_failed"
    #: After the write, the written region of the flash is empty (all 0xFF).
    WRITE_EMPTY = "write_empty"
    PORT_LOST = "port_lost"
    OTHER = "other"


#: The recovery steps of the firmware README (section "Load the firmware without ESP-IDF").
BOOT_BUTTON_STEPS = (
    "Hold the BOOT button, push and release the RESET button, then release the BOOT button. "
    "Then try again."
)

FAILURE_TEXT = {
    FlashFailure.NO_TOOL: (
        "The program esptool is not installed. Do the command 'uv sync' in the folder "
        "software/host, then try again."
    ),
    FlashFailure.PORT_BUSY: (
        "The port is busy or it does not exist. Close the FlopShot app, a serial terminal or "
        "the esptool-js page, and examine the port name."
    ),
    FlashFailure.NO_CHIP_ANSWER: "The chip does not answer. " + BOOT_BUTTON_STEPS,
    FlashFailure.WRONG_CHIP: "The chip on the port is not an ESP32-S3. Examine the port name.",
    FlashFailure.TOO_LARGE: (
        "The file does not fit in the flash of the chip. The flash of this controller is "
        "smaller than the file. Use a file that is built for this controller."
    ),
    FlashFailure.VERIFY_FAILED: (
        "The verification after the write failed: the flash does not hold the file. "
        "Try again. If it fails again, use a different USB cable."
    ),
    FlashFailure.WRITE_EMPTY: (
        "The write failed: after the write, the written region of the flash is empty. "
        "Try again. If it fails again, the flash of the controller possibly has a fault."
    ),
    FlashFailure.PORT_LOST: (
        "The port disappeared during the update. Examine the USB cable. Then try again."
    ),
    FlashFailure.OTHER: "The write failed.",
}


@dataclass(frozen=True, slots=True)
class FlashReport:
    """The result of a good write. ``verified``: the tool reported the verification of the
    written data. ``log``: the output lines of the tool."""

    verified: bool
    chip: str | None = None
    log: tuple[str, ...] = ()


def download_mode_likely(
    kind: FlashFailure, *, connected: bool, write_started: bool, reset_seen: bool
) -> bool | None:
    """True if the chip is probably still in the ROM download mode after a failure, False if
    probably not, None if not known.

    esptool 5 resets the chip with ``--after hard-reset`` at the end of the command, also
    after an error in the command (its teardown, ``esptool/__init__.py``). So:

    - The port disappeared while esptool talked with the chip: the reset was not possible
      (esptool prints "Hard resetting ..." before it tries the reset). True.
    - esptool printed its reset ("Hard resetting ..."), or the write started (the teardown
      runs after an error of the write or of the verification): False.
    - esptool talked with the chip but failed before the command (a wrong chip, the stub):
      the teardown does not run. True.
    - The port did not open: esptool did nothing. False.
    - esptool did not get an answer from the chip: not known (None).
    """
    if kind is FlashFailure.PORT_LOST and connected:
        return True
    if reset_seen or write_started:
        return False
    if connected:
        return True
    if kind is FlashFailure.PORT_BUSY:
        return False
    return None


class FlashError(Exception):
    """The write failed.

    ``connected``: the tool talked with the ROM download mode of the chip. ``write_started``:
    the write started, so the flash possibly holds a part of the file only and the old
    firmware is possibly gone. ``reset_seen``: the tool reported its reset of the chip after
    the command (esptool 5 does this also after an error). ``download_mode_likely``: see the
    function of the same name. ``text``: replaces the text of ``FAILURE_TEXT``.
    """

    def __init__(
        self,
        kind: FlashFailure,
        detail: str = "",
        *,
        connected: bool = False,
        write_started: bool = False,
        reset_seen: bool = False,
        log: tuple[str, ...] = (),
        text: str | None = None,
    ) -> None:
        self.kind = kind
        self.detail = detail
        self.connected = connected
        self.write_started = write_started
        self.reset_seen = reset_seen
        self.log = log
        self.text = (text or FAILURE_TEXT[kind]) + (f" ({detail})" if detail else "")
        super().__init__(self.text)

    @property
    def download_mode_likely(self) -> bool | None:
        return download_mode_likely(
            self.kind,
            connected=self.connected,
            write_started=self.write_started,
            reset_seen=self.reset_seen,
        )


class Flasher(Protocol):
    """The program that writes the file (see the module text)."""

    def unavailable(self) -> str | None:
        """None if the flasher can operate, else the reason in words. Does not open a port."""
        ...

    def write(self, port: str, path: Path, progress: WriteProgress) -> FlashReport:
        """Write the merged file ``path`` at 0x0 on the chip at ``port``, verify it, reset the
        chip. Raises ``FlashError``."""
        ...
