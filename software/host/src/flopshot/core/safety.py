"""The milestone 3 safety rule: the core and the headless runner never arm the strobe.

Nothing in milestone 3 arms. Thus the core talks to the controller only through ``SafeLink``,
which lets through the commands of ``ALLOWED_COMMANDS`` and refuses all others. The arm
commands are not in the list. ``stop`` is in it (session end, fault, Esc).

The arm manager of milestone 4 must make its own, reviewed path to the arm commands. It must
not widen this list.
"""

from __future__ import annotations

from typing import Protocol

from flopshot.link.client import Reply

#: The first words that the core may send. Everything else is refused before it is sent.
ALLOWED_COMMANDS = frozenset({"clock", "dump", "get", "info", "set", "status", "stop", "trig"})


class SafetyError(RuntimeError):
    """The core tried to send a command that milestone 3 does not allow."""


def check_command(command: str) -> str:
    """The command, stripped, if it is allowed. Raises ``SafetyError`` if not."""
    text = command.strip()
    words = text.split()
    first = words[0].lower() if words else ""
    if first.startswith("@"):
        raise SafetyError("the core gives commands without a request number")
    if first not in ALLOWED_COMMANDS:
        raise SafetyError(f"the command {first!r} is not allowed in milestone 3 (no arm)")
    return text


class Requester(Protocol):
    """The part of ``LinkClient`` that the core uses."""

    def request(self, command: str, timeout: float | None = None) -> Reply: ...


class SafeLink:
    """A ``LinkClient`` (or a test fake) behind the allowed list."""

    def __init__(self, link: Requester) -> None:
        self._link = link

    def request(self, command: str, timeout: float | None = None) -> Reply:
        return self._link.request(check_command(command), timeout)
