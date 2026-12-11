"""The interface of the program that writes the firmware file (issue #195).

The update sequence (``flopshot.firmware.update``) uses a ``Flasher``. The real one is
``EsptoolFlasher`` (``flopshot.firmware.esptool_flasher``); the tests use a fake one. A flasher:

- connects to the chip in the ROM download mode (the reset into this mode is its work),
- checks that the chip is an ESP32-S3,
- writes the merged file at the address 0x0 and verifies it,
- resets the chip (hard reset), so that the new firmware starts.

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
    VERIFY_FAILED = "verify_failed"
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
    FlashFailure.VERIFY_FAILED: (
        "The verification after the write failed: the flash does not hold the file. "
        "Try again. If it fails again, use a different USB cable."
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


class FlashError(Exception):
    """The write failed.

    ``connected``: the tool connected to the chip, so the chip is in the ROM download mode
    (the tool did not reset it). ``write_started``: the write started, so the flash possibly
    holds a part of the file only and the old firmware is possibly gone.
    """

    def __init__(
        self,
        kind: FlashFailure,
        detail: str = "",
        *,
        connected: bool = False,
        write_started: bool = False,
        log: tuple[str, ...] = (),
    ) -> None:
        self.kind = kind
        self.detail = detail
        self.connected = connected
        self.write_started = write_started
        self.log = log
        self.text = FAILURE_TEXT[kind] + (f" ({detail})" if detail else "")
        super().__init__(self.text)


class Flasher(Protocol):
    """The program that writes the file (see the module text)."""

    def unavailable(self) -> str | None:
        """None if the flasher can operate, else the reason in words. Does not open a port."""
        ...

    def write(self, port: str, path: Path, progress: WriteProgress) -> FlashReport:
        """Write the merged file ``path`` at 0x0 on the chip at ``port``, verify it, reset the
        chip. Raises ``FlashError``."""
        ...
