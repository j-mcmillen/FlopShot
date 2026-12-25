"""The send side of the simulated controller, with fault injection.

One sender thread owns the socket. Two queues feed it:

- the main queue: acks, state, shot records, faults, console text. No limit.
- the dump queue: the lines of the dump task. Maximum ``DUMP_QUEUE`` lines, so the dump
  task waits for the link, as the firmware dump task does.

The sender takes a main line first if there is one. Thus an ack waits for one dump line at
most, and the lines of a shot and of a dump come in a mixed order (section 7.6).

The firmware sends an empty line before each record and ends each line with CR LF
(section 2). The simulator does the same, so the client must handle them.
"""

from __future__ import annotations

import random
import socket
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

DUMP_QUEUE = 4


@dataclass
class SimFaults:
    """Fault injection. All values can be changed while the simulator runs."""

    #: Drop the n-th line (1-based, counted since the simulator started) of a record type.
    #: Example: ``{"radar": {3}}`` drops the third ``radar`` line. Type ``"text"`` is
    #: console text.
    drop_nth: dict[str, set[int]] = field(default_factory=dict)
    #: Cut the n-th line of a record type in the middle (lost characters: broken JSON).
    corrupt_nth: dict[str, set[int]] = field(default_factory=dict)
    #: Drop each line with this probability.
    drop_probability: float = 0.0
    #: Drop a line when this function returns True (for tests). Argument: type and line.
    drop_filter: Callable[[str, str], bool] | None = None
    #: Wait this time after each line (a slow link).
    line_delay_s: float = 0.0
    #: Limit the link to this number of bytes per second. 0: no limit.
    rate_bytes_per_s: float = 0.0
    #: Extra time before the ack of a command (first word), e.g. ``{"get": 0.3}``.
    ack_delay_s: dict[str, float] = field(default_factory=dict)
    #: The controller does not answer: no line goes to the client, and the socket stays open.
    #: The lines are lost, not kept. The controller still executes the commands that it
    #: receives: only the answers are lost. A restart of the controller does not change it.
    silent: bool = False
    seed: int = 1


class SimOutput:
    """Sends lines to the connected client, if there is one."""

    def __init__(self, faults: SimFaults) -> None:
        self.faults = faults
        self._rng = random.Random(faults.seed)
        self._cond = threading.Condition()
        # Line, kind, and True if the line is lost because it was made while silent.
        self._main: deque[tuple[str, str, bool]] = deque()
        self._dump: deque[tuple[str, str, bool]] = deque()
        self._sock: socket.socket | None = None
        self._counts: dict[str, int] = {}
        self._stop = False
        self.bytes_sent = 0
        self.lines_dropped = 0
        self._thread = threading.Thread(target=self._run, name="sim-output", daemon=True)
        self._thread.start()

    # --- connection ---

    def attach(self, sock: socket.socket) -> None:
        with self._cond:
            self._sock = sock
            self._cond.notify_all()

    def detach(self, sock: socket.socket | None = None) -> None:
        with self._cond:
            if sock is None or sock is self._sock:
                self._sock = None
            self._cond.notify_all()

    @property
    def attached(self) -> bool:
        return self._sock is not None

    # --- producers ---

    def send(self, line: str, kind: str) -> None:
        """Queue a line. ``kind`` is the record type or ``"text"``."""
        with self._cond:
            self._main.append((line, kind, self.faults.silent))
            self._cond.notify_all()

    def send_dump(self, line: str, kind: str, cancel: Callable[[], bool]) -> bool:
        """Queue a dump line. Waits while the dump queue is full. False if cancelled."""
        with self._cond:
            while len(self._dump) >= DUMP_QUEUE:
                if cancel() or self._stop:
                    return False
                self._cond.wait(0.05)
            if cancel():
                return False
            self._dump.append((line, kind, self.faults.silent))
            self._cond.notify_all()
            return True

    def clear(self) -> None:
        """Forget all queued lines (a restart of the controller)."""
        with self._cond:
            self._main.clear()
            self._dump.clear()
            self._cond.notify_all()

    def idle(self) -> bool:
        with self._cond:
            return not self._main and not self._dump

    def close(self) -> None:
        with self._cond:
            self._stop = True
            self._cond.notify_all()
        self._thread.join(timeout=2)

    # --- sender thread ---

    def _run(self) -> None:
        while True:
            with self._cond:
                while not self._stop and not self._main and not self._dump:
                    self._cond.wait()
                if self._stop:
                    return
                line, kind, lost = self._main.popleft() if self._main else self._dump.popleft()
                self._cond.notify_all()
                sock = self._sock
            self._send_one(sock, line, kind, lost)

    def _send_one(self, sock: socket.socket | None, line: str, kind: str, lost: bool) -> None:
        f = self.faults
        n = self._counts[kind] = self._counts.get(kind, 0) + 1
        if (
            lost  # made while silent: it does not go out, also if silent is False now
            or f.silent
            or n in f.drop_nth.get(kind, ())
            or (f.drop_probability > 0 and self._rng.random() < f.drop_probability)
            or (f.drop_filter is not None and f.drop_filter(kind, line))
        ):
            self.lines_dropped += 1
            return
        if n in f.corrupt_nth.get(kind, ()):
            line = line[: max(1, len(line) // 2)]
        data = (b"\r\n" if kind != "text" else b"") + line.encode("utf-8") + b"\r\n"
        if sock is not None:
            try:
                sock.sendall(data)
                self.bytes_sent += len(data)
            except OSError:
                self.detach(sock)
        if f.rate_bytes_per_s > 0:
            time.sleep(len(data) / f.rate_bytes_per_s)
        if f.line_delay_s > 0:
            time.sleep(f.line_delay_s)
