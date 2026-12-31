"""The safety rule of the link: only the arm manager can arm the strobe.

Two paths to the controller:

- ``SafeLink`` (the core, the runner): lets through the commands of ``ALLOWED_COMMANDS`` and
  refuses all others. The arm commands are not in the list. ``stop`` is in it (session end,
  fault, Esc). This list must not get wider. The one of the core takes the ``SettingsLock`` for
  each ``set`` (issue #614).
- ``ArmLink`` (milestone 4): the separate path for the arm commands. The arm manager
  (core/arm.py) creates the only one, for its own use. It lets through only ``ready <s>``,
  ``ready extend <s>`` (protocol 5: extends only), ``ready auto <s>`` and ``ready bench <s>``
  with 1 to 600 s (firmware rule R5), and the gate command of protocol 3 that lets a trigger
  start a shot (issues #53 and #54), and the command of protocol 6 for 1 to 8 calibration
  frames with calibration flashes (issue #132: it never arms), nothing else. ``stop`` never
  goes through it: ``stop`` must not wait for its send lock. ``ball absent`` (close the gate)
  is on the ``SafeLink`` list: anybody may close it.
  After ``close()`` (session end) it refuses all commands. ``close()`` waits for an arm
  command that is in progress, so no arm command can reach the controller after it. It does
  not wait for the gate command (its ack can take seconds): the core sends ``stop`` at once,
  and again after the gate command (``wait_idle``).
- The runtime guard (link/client.py, ``arm_guard``): the ``LinkClient`` of the capture app
  refuses the arm and flash words unless the request carries the private arm key, which only
  the ArmLink holds.

The source-scan test (tests/test_core_safety.py) checks that only core/arm.py has the text of
an arm command. This module recognises the arm commands with comparisons, and it has the text
of the gate command (``GATE_OPEN_COMMAND``) to check it: the scan allows exactly that text
here, because this module is a guard.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Protocol

from flopshot.link.client import LinkError, Reply

log = logging.getLogger(__name__)

#: The first words that the core may send. Everything else is refused before it is sent.
ALLOWED_COMMANDS = frozenset(
    {"ball", "clock", "dump", "get", "info", "set", "status", "stop", "trig"}
)
#: The only ``ball`` lines of the ``SafeLink`` (protocol 3): show the gate, close the gate.
ALLOWED_BALL = frozenset({("ball",), ("ball", "absent")})
#: The gate command of the ``ArmLink`` (protocol 3): these two words, exactly.
GATE_OPEN_COMMAND = "ball present"

#: Firmware rule R5: the arm time of one command is 1 s to 600 s.
FIRMWARE_ARM_MIN_S = 1
FIRMWARE_ARM_MAX_S = 600
#: The most calibration frames of one command (protocol 6, controller link 11.3).
CAL_FRAMES_MAX = 8


class SafetyError(RuntimeError):
    """The core tried to send a command that its path does not allow."""


class SessionEnds(LinkError):
    """The line did not go: the session ends, and ``stop`` is the last command (issue #614)."""

    def __init__(self) -> None:
        super().__init__("The session ends.")


def check_command(command: str) -> str:
    """The command, stripped, if it is allowed. Raises ``SafetyError`` if not."""
    text = command.strip()
    words = text.split()
    first = words[0].lower() if words else ""
    if first.startswith("@"):
        raise SafetyError("the core gives commands without a request number")
    if first not in ALLOWED_COMMANDS:
        raise SafetyError(f"the command {first!r} is not allowed on this path (no arm)")
    if first == "ball" and tuple(w.lower() for w in words) not in ALLOWED_BALL:
        raise SafetyError(f"only 'ball' and 'ball absent' are allowed on this path: {text!r}")
    return text


def is_gate_open_command(command: str) -> bool:
    """True for the gate command of the arm manager (exactly two words, lower case)."""
    return command.split() == GATE_OPEN_COMMAND.split()


def check_arm_command(command: str) -> str:
    """The command, stripped, if it is one of the four arm commands of the arm manager, or
    its command for calibration frames (exactly two words, 1 to ``CAL_FRAMES_MAX`` frames).

    Accepted: the arm word with the seconds; with ``extend``, ``auto`` or ``bench`` and the
    seconds. The seconds are a whole number from 1 to 600. Raises ``SafetyError`` if not.
    """
    text = command.strip()
    words = text.split()
    if words and words[0] == "calframes":
        if len(words) != 2 or words[1] not in {str(n) for n in range(1, CAL_FRAMES_MAX + 1)}:
            raise SafetyError(
                f"the calibration frames must be a number from 1 to {CAL_FRAMES_MAX}: {text!r}"
            )
        return " ".join(words)
    if len(words) not in (2, 3) or words[0] != "ready":
        raise SafetyError(f"not an arm command of the arm manager: {text!r}")
    if len(words) == 3 and words[1] not in ("auto", "bench", "extend"):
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


class SettingsLock:
    """The lock of the controller settings, one for a session (issue #614).

    SAFETY: the settings of an arm (the ball gate, the watch flashes) and its arm command are one
    unit. The arm job holds this lock from before its first ``set`` until the answer to its arm
    command. Each ``set`` of the core needs the lock (``SafeLink``), thus none can go between.
    A ``stop`` never waits for it: no thread that sends a ``stop`` takes this lock, or another lock
    that a job holds while it waits for this one. Thus the core thread never takes it, also not at
    the session end (``Core.end_link``). The thread that has the lock can take it again."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._depth = 0  # only the thread that has the lock changes it

    def __enter__(self) -> SettingsLock:
        self._lock.acquire()
        self._depth += 1
        return self

    def __exit__(self, *exc: object) -> None:
        self._depth -= 1
        self._lock.release()

    def locked(self) -> bool:
        return self._depth > 0


class SafeLink:
    """A ``LinkClient`` (or a test fake) behind the allowed list. ``lock``: held for each ``set``,
    until its answer or its time-out. The line goes on the wire in that time, or never.

    ``ended``: True when the session end began and no arm can go any more. From then on, the link
    with the lock refuses each ``set`` (``SessionEnds``), also one that waited for the lock: it
    would go after the last ``stop``. The ``set`` lines of the session end use ``without_lock``."""

    def __init__(
        self,
        link: Requester,
        lock: SettingsLock | None = None,
        ended: Callable[[], bool] = lambda: False,
    ) -> None:
        self._link = link
        self._lock = lock
        self._ended = ended

    def request(self, command: str, timeout: float | None = None) -> Reply:
        text = check_command(command)
        if self._lock is None or text.split()[0].lower() != "set":
            return self._link.request(text, timeout)
        with self._lock:
            if self._ended():
                log.info("session end: not sent: %s", text)
                raise SessionEnds
            return self._link.request(text, timeout)

    @property
    def ended(self) -> bool:
        """This link refuses each ``set`` now. A job then sends no other line too."""
        return self._ended()

    def without_lock(self) -> SafeLink:
        """The same link and list, without the lock. Only for ``Core.end_link``."""
        return SafeLink(self._link)


class ArmLink:
    """The arm-only path (see the module text). Only the arm manager makes one.

    With a ``LinkClient`` that has the arm guard, the ArmLink takes the only arm key of the
    client and gives it with each request: no other code can send an arm command. One request
    at a time (an arm command waits for a gate command on its way, as on the console).
    """

    def __init__(self, link: Requester) -> None:
        self._link = link
        self._send_lock = threading.Lock()
        self._state = threading.Condition()
        self._closed = False
        self._busy: str | None = None  # "arming" or "gate" while a request is on its way
        claim = getattr(link, "arm_key", None)
        self._key: object | None = claim() if callable(claim) else None

    @property
    def closed(self) -> bool:
        return self._closed

    def request(
        self,
        command: str,
        timeout: float | None = None,
        check: Callable[[], object] | None = None,
    ) -> Reply:
        """Send one command of ``check_arm_command`` or the gate command. ``check`` (the arm
        manager): called with the send lock held, just before the send; it raises if the rules do
        not permit the command now (a command can wait here for the ack of the one before it)."""
        gate = is_gate_open_command(command)
        text = " ".join(command.split()) if gate else check_arm_command(command)
        with self._send_lock:
            if check is not None:
                check()
            # The state covers the check and the mark: close() sees each request that passed
            # the check, and waits for it if it is an arm command.
            with self._state:
                if self._closed:
                    raise SafetyError("the arm link is closed (the session ends)")
                self._busy = "gate" if gate else "arming"
            try:
                if self._key is None:
                    return self._link.request(text, timeout)
                return self._link.request(text, timeout, arm_key=self._key)  # type: ignore[call-arg]
            finally:
                with self._state:
                    self._busy = None
                    self._state.notify_all()

    def close(self) -> bool:
        """Refuse all commands from now. Waits for an arm command that is in progress, not
        for a gate command. True if a gate command is in progress."""
        with self._state:
            self._closed = True
            while self._busy == "arming":
                self._state.wait()
            return self._busy == "gate"

    def wait_idle(self, timeout: float) -> bool:
        """Wait until no request is in progress. True if none is."""
        with self._state:
            return self._state.wait_for(lambda: self._busy is None, timeout)
