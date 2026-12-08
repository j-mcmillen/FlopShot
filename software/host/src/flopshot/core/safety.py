"""The safety rule of the link: only the arm manager can arm the strobe.

Two paths to the controller:

- ``SafeLink`` (the core, the runner): lets through the commands of ``ALLOWED_COMMANDS`` and
  refuses all others. The arm commands are not in the list. ``stop`` is in it (session end,
  fault, Esc). This list must not get wider.
- ``ArmLink`` (milestone 4): the separate path for the arm commands. The arm manager
  (core/arm.py) creates the only one, for its own use. It lets through only ``ready <s>``,
  ``ready auto <s>`` and ``ready bench <s>`` with 1 to 600 s (firmware rule R5), nothing
  else. After ``close()`` (session end) it refuses all commands. ``close()`` waits for a
  request that is in progress, so no arm command can reach the controller after it.
- The runtime guard (link/client.py, ``arm_guard``): the ``LinkClient`` of the capture app
  refuses the arm and flash words unless the request carries the private arm key, which only
  the ArmLink holds.

The source-scan test (tests/test_core_safety.py) checks that only core/arm.py has the text of
an arm command. This module recognises the arm commands with comparisons only, so it has no
such text.
"""

from __future__ import annotations

import threading
from typing import Protocol

from flopshot.link.client import Reply

#: The first words that the core may send. Everything else is refused before it is sent.
ALLOWED_COMMANDS = frozenset({"clock", "dump", "get", "info", "set", "status", "stop", "trig"})

#: Firmware rule R5: the arm time of one command is 1 s to 600 s.
FIRMWARE_ARM_MIN_S = 1
FIRMWARE_ARM_MAX_S = 600


class SafetyError(RuntimeError):
    """The core tried to send a command that its path does not allow."""


def check_command(command: str) -> str:
    """The command, stripped, if it is allowed. Raises ``SafetyError`` if not."""
    text = command.strip()
    words = text.split()
    first = words[0].lower() if words else ""
    if first.startswith("@"):
        raise SafetyError("the core gives commands without a request number")
    if first not in ALLOWED_COMMANDS:
        raise SafetyError(f"the command {first!r} is not allowed on this path (no arm)")
    return text


def check_arm_command(command: str) -> str:
    """The command, stripped, if it is one of the three arm commands of the arm manager.

    Accepted: the arm word with the seconds; with ``auto`` and the seconds; with ``bench`` and
    the seconds. The seconds are a whole number from 1 to 600. Raises ``SafetyError`` if not.
    """
    text = command.strip()
    words = text.split()
    if len(words) not in (2, 3) or words[0] != "ready":
        raise SafetyError(f"not an arm command of the arm manager: {text!r}")
    if len(words) == 3 and words[1] not in ("auto", "bench"):
        raise SafetyError(f"unknown arm kind in {text!r}")
    seconds = words[-1]
    if not seconds.isascii() or not seconds.isdigit():
        raise SafetyError(f"the arm time must be a whole number of seconds: {text!r}")
    if not FIRMWARE_ARM_MIN_S <= int(seconds) <= FIRMWARE_ARM_MAX_S:
        raise SafetyError(
            f"the arm time must be {FIRMWARE_ARM_MIN_S} s to {FIRMWARE_ARM_MAX_S} s: {text!r}"
        )
    return " ".join(words)


class Requester(Protocol):
    """The part of ``LinkClient`` that the core uses."""

    def request(self, command: str, timeout: float | None = None) -> Reply: ...


class SafeLink:
    """A ``LinkClient`` (or a test fake) behind the allowed list."""

    def __init__(self, link: Requester) -> None:
        self._link = link

    def request(self, command: str, timeout: float | None = None) -> Reply:
        return self._link.request(check_command(command), timeout)


class ArmLink:
    """The arm-only path (see the module text). Only the arm manager makes one.

    With a ``LinkClient`` that has the arm guard, the ArmLink takes the only arm key of the
    client and gives it with each request: no other code can send an arm command.
    """

    def __init__(self, link: Requester) -> None:
        self._link = link
        self._lock = threading.Lock()
        self._closed = False
        claim = getattr(link, "arm_key", None)
        self._key: object | None = claim() if callable(claim) else None

    @property
    def closed(self) -> bool:
        return self._closed

    def request(self, command: str, timeout: float | None = None) -> Reply:
        text = check_arm_command(command)
        # The lock covers the send and the wait for the ack: close() cannot return while an
        # arm command is on its way, so the stop of the session end comes after it.
        with self._lock:
            if self._closed:
                raise SafetyError("the arm link is closed (the session ends)")
            if self._key is None:
                return self._link.request(text, timeout)
            return self._link.request(text, timeout, arm_key=self._key)  # type: ignore[call-arg]

    def close(self) -> None:
        """Refuse all arm commands from now. Waits for a request that is in progress."""
        with self._lock:
            self._closed = True
