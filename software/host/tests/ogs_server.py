"""A simulated OpenGolfSim server for the tests.

It behaves as the real program (``software/docs/opengolfsim-output.md``, section 2): it takes
newline JSON lines on more than one connection, sends each shot back as
``{"type":"shot","shot":{...}}`` without ``unit``, gives no answer to a ``device`` message, and
answers ``{"status":400,"error":"Unable to parse payload"}`` to a line that it cannot read. It
listens only on ``127.0.0.1``, on a free port, and it refuses the port of the real program (3111).

In a test::

    with SimOpenGolfSim() as ogs:
        output = OpenGolfSimOutput(ogs.host, ogs.port, persistent=True)
        output.submit(shot)
        (message,) = ogs.wait_shots(1)
        assert message.data["shot"]["ballSpeed"] == 150.0

The faults can change while the server runs:

- ``on_shot(answer, count=None)``: the answer to each shot from now on, or to the next ``count``
  shots. ``ECHO`` (the default), ``SILENT`` (no acknowledgement), ``NOT_JSON``,
  ``refusal(...)`` or ``Answer(b"...")``. ``answer.after(seconds)`` is late,
  ``answer.then_close()`` closes the connection after it.
- ``close_on_accept(count=None)``: close each new connection (or the next ``count``) at once.
- ``close_connections()``: close the open connections. The server still listens.
- ``stop()``: the program ends (all connections close, a new one is refused).
  ``start()``: it is there again, on the same port. ``SimOpenGolfSim(listen=False)`` has its port
  from the start, but a connection is refused until ``start()``.
- ``push(event)``, ``push_player()``, ``push_result()``: an event to each open connection.

The waits (``wait_shots`` and the others) end at the moment of the change, and raise an
``AssertionError`` that tells what the server got when the time is over.

This module uses only the standard library. It makes no outgoing connection and sends no
datagram: some tests examine or replace these calls for the whole process.
"""

from __future__ import annotations

import contextlib
import json
import os
import select
import socket
import struct
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

HOST = "127.0.0.1"
#: The port of the real OpenGolfSim. The simulated server never uses it.
REAL_PORT = 3111
#: The answer of the real program to a line that it cannot read.
UNABLE_TO_PARSE = b'{"status":400,"error":"Unable to parse payload"}\n'
#: The default limit of a wait. It is only reached when a test fails.
WAIT_S = 5.0
#: The longest time until the accept thread sees a stop (on Linux it sees it at once).
ACCEPT_SLICE_S = 0.05
#: The longest time until the reader thread of a connection sees ``end`` (on Linux the
#: ``shutdown`` wakes it at once; on Windows it does not).
READ_SLICE_S = 0.05
THREAD_NAME = "sim-opengolfsim"


def _line(data: object) -> bytes:
    return (json.dumps(data, separators=(",", ":")) + "\n").encode("utf-8")


@dataclass(frozen=True, slots=True)
class Answer:
    """The answer to one shot line. ``data``: the bytes (more than one line is possible),
    ``b""`` for no answer, None for the echo of the shot."""

    data: bytes | None = None
    delay_s: float = 0.0
    close: bool = False

    def after(self, delay_s: float) -> Answer:
        """The same answer, ``delay_s`` later. The server takes other lines during the delay."""
        return replace(self, delay_s=delay_s)

    def then_close(self) -> Answer:
        """The same answer, then the server closes the connection."""
        return replace(self, close=True)


ECHO = Answer()
SILENT = Answer(b"")
NOT_JSON = Answer(b"garbage\n")


def refusal(code: float = 400, text: str = "Refused by the test", *, key: str = "status") -> Answer:
    """A refusal: ``{"status":code,"error":text}``, or with ``key="Code"``
    ``{"Code":code,"Message":text}``."""
    return Answer(_line({key: code, "Message" if key == "Code" else "error": text}))


@dataclass(frozen=True, slots=True)
class Message:
    """One line that the server got."""

    t: float
    """The time of the arrival (``time.monotonic``)."""
    connection: int
    """The number of the connection (1, 2, ... in the order of the accepts)."""
    raw: bytes
    """The line with its newline."""
    data: dict[str, Any] | None
    """The JSON object, or None if the server could not read the line."""

    @property
    def type(self) -> str | None:
        return None if self.data is None else self.data.get("type")


def _parse(raw: bytes) -> dict[str, Any] | None:
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    if data.get("type") == "shot" and not isinstance(data.get("shot"), dict):
        return None
    return data


class _Connection:
    """One accepted connection. Only its reader thread closes the socket."""

    def __init__(self, server: SimOpenGolfSim, sock: socket.socket, number: int) -> None:
        self.server = server
        self.sock = sock
        self.number = number
        self._write_lock = threading.Lock()
        self._ended = False
        #: ``end`` was called. The reader examines it after each wait: on Windows a
        #: ``shutdown`` from another thread does not wake a ``select`` on the same socket.
        self._end = threading.Event()
        #: The answers that wait for their time: (time, data, close).
        self._due: deque[tuple[float, bytes, bool]] = deque()
        self.thread = threading.Thread(
            target=self._run, name=f"{THREAD_NAME}-{number}", daemon=True
        )

    def end(self) -> None:
        """End the connection from another thread: the reader wakes and closes the socket."""
        self._end.set()
        with self._write_lock:
            if not self._ended:
                with contextlib.suppress(OSError):  # the other side was faster
                    self.sock.shutdown(socket.SHUT_RDWR)

    def send(self, data: bytes) -> bool:
        with self._write_lock:
            if self._ended:
                return False
            try:
                self.sock.sendall(data)
            except OSError:  # the other side is gone
                return False
            return True

    def _run(self) -> None:
        try:
            self._read()
        finally:
            with self._write_lock:
                self._ended = True
                self.sock.close()
            self.server._connection_ended(self)

    def _read(self) -> None:
        buf = b""
        while True:
            while self._due and self._due[0][0] <= time.monotonic():
                _, data, close = self._due.popleft()
                if data:
                    self.send(data)
                if close:
                    return
            if self._end.is_set():
                return
            wait_s = READ_SLICE_S
            if self._due:
                wait_s = min(wait_s, max(0.0, self._due[0][0] - time.monotonic()))
            try:
                if not select.select([self.sock], [], [], wait_s)[0]:
                    continue  # the time of an answer came, or it is time to look at ``end``
                chunk = self.sock.recv(65_536)
            except OSError:
                return
            if not chunk:
                return
            *lines, buf = (buf + chunk).split(b"\n")
            lines = [line + b"\n" for line in lines if line.strip()]
            if self.server.strict_pacing and len(lines) > 1:
                self.server._take(self, lines, readable=False)
                self._answer(Answer(UNABLE_TO_PARSE))
                continue
            for line in lines:
                (message,) = self.server._take(self, [line])
                if message.data is None:
                    self._answer(Answer(UNABLE_TO_PARSE))
                elif message.type == "shot":
                    answer = self.server._next_answer()
                    if answer.data is None:
                        echo = _line({"type": "shot", "shot": message.data["shot"]})
                        answer = replace(answer, data=echo)
                    self._answer(answer)

    def _answer(self, answer: Answer) -> None:
        due = time.monotonic() + answer.delay_s
        if self._due:  # the answers keep their order
            due = max(due, self._due[-1][0])
        self._due.append((due, answer.data or b"", answer.close))


class SimOpenGolfSim:
    """A simulated OpenGolfSim (the text of the module tells how to use it).

    ``port``: 0 for a free port. ``ValueError`` for the port of the real program.

    ``strict_pacing``: as the real program, two lines in one read buffer give one error answer,
    and neither line counts. It is off by default: on a busy computer the thread of the server
    can be late, and two lines that a client wrote with a correct pause are then in one buffer.
    """

    def __init__(self, port: int = 0, *, listen: bool = True, strict_pacing: bool = False) -> None:
        if port == REAL_PORT:
            raise ValueError(f"port {REAL_PORT} is the port of a real OpenGolfSim")
        self.host = HOST
        self.strict_pacing = strict_pacing
        self._changed = threading.Condition()
        self._messages: list[Message] = []
        self._accepted = 0
        self._open: list[_Connection] = []
        self._threads: list[threading.Thread] = []
        self._answer = ECHO
        self._next: deque[Answer] = deque()
        self._close_all = False
        self._close_next = 0
        self._closed = False
        self._listener: socket.socket | None = None
        self._accept_thread: threading.Thread | None = None
        self._stopping = threading.Event()
        #: Holds the port while the server does not listen: a connection is refused, and no
        #: other program gets the port.
        self._holder: socket.socket | None = self._bind(port)
        self.port = int(self._holder.getsockname()[1])
        if self.port == REAL_PORT:
            self._holder.close()
            raise RuntimeError(f"the system gave the port {REAL_PORT} of a real OpenGolfSim")
        if listen:
            self.start()

    @staticmethod
    def _bind(port: int) -> socket.socket:
        # As socket.create_server: SO_REUSEADDR lets a server come back on its port at once.
        # On Windows it is not necessary, and it has a different, unsafe effect.
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if os.name == "posix":
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind((HOST, port))
        except OSError:
            sock.close()
            raise
        return sock

    def __enter__(self) -> SimOpenGolfSim:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------------ start and stop

    @property
    def address(self) -> tuple[str, int]:
        return self.host, self.port

    @property
    def listening(self) -> bool:
        return self._listener is not None

    def start(self) -> None:
        """Listen (again) on the port of this server. No effect if it listens."""
        if self._closed:
            raise RuntimeError("the simulated OpenGolfSim is closed")
        if self._listener is not None:
            return
        assert self._holder is not None
        listener, self._holder = self._holder, None
        listener.settimeout(ACCEPT_SLICE_S)
        listener.listen(64)
        self._listener = listener
        self._stopping = threading.Event()
        self._accept_thread = threading.Thread(
            target=self._accept, args=(listener, self._stopping), name=THREAD_NAME, daemon=True
        )
        self._accept_thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        """The program ends: all connections close and a new connection is refused. The messages
        stay. ``start()`` makes the server listen again."""
        self._stop_listening(timeout)
        self._end_connections(timeout)
        if self._holder is None and not self._closed:
            self._holder = self._bind(self.port)

    def close(self, timeout: float = 2.0) -> None:
        """End the server and its threads. ``RuntimeError`` if a thread does not end. A second
        call has no effect. The messages can still be read."""
        self._closed = True
        self._stop_listening(timeout)
        if self._holder is not None:
            self._holder.close()
            self._holder = None
        self._end_connections(timeout)

    def _end_connections(self, timeout: float) -> None:
        self.close_connections()
        deadline = time.monotonic() + timeout
        with self._changed:
            threads = list(self._threads)
        for thread in threads:
            thread.join(max(0.0, deadline - time.monotonic()))
        alive = [thread.name for thread in threads if thread.is_alive()]
        if alive:
            raise RuntimeError(f"threads of the simulated OpenGolfSim did not end: {alive}")

    def _stop_listening(self, timeout: float) -> None:
        listener, thread = self._listener, self._accept_thread
        if listener is None or thread is None:
            return
        self._stopping.set()
        with contextlib.suppress(OSError):  # Linux: ends the accept at once; Windows: an error
            listener.shutdown(socket.SHUT_RDWR)
        thread.join(timeout)
        listener.close()
        self._listener = self._accept_thread = None
        if thread.is_alive():
            raise RuntimeError("the accept thread of the simulated OpenGolfSim did not end")

    def _accept(self, listener: socket.socket, stopping: threading.Event) -> None:
        while not stopping.is_set():
            try:
                sock, _ = listener.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            sock.setblocking(True)
            with self._changed:
                close = self._close_all or self._close_next > 0
                if self._close_next > 0:
                    self._close_next -= 1
                self._accepted += 1
                if close:
                    sock.close()
                else:
                    connection = _Connection(self, sock, self._accepted)
                    self._open.append(connection)
                    self._threads = [t for t in self._threads if t.is_alive()]
                    self._threads.append(connection.thread)
                    connection.thread.start()
                self._changed.notify_all()

    # ------------------------------------------------------------------ the calls of a reader

    def _connection_ended(self, connection: _Connection) -> None:
        with self._changed:
            self._open.remove(connection)
            self._changed.notify_all()

    def _take(
        self, connection: _Connection, lines: list[bytes], *, readable: bool = True
    ) -> list[Message]:
        now = time.monotonic()
        new = [
            Message(now, connection.number, raw, _parse(raw) if readable else None) for raw in lines
        ]
        with self._changed:
            self._messages += new
            self._changed.notify_all()
        return new

    def _next_answer(self) -> Answer:
        with self._changed:
            return self._next.popleft() if self._next else self._answer

    # ------------------------------------------------------------------ the behaviour

    def on_shot(self, answer: Answer, *, count: int | None = None) -> None:
        """The answer to each shot from now on (this also forgets the answers for the next
        shots), or with ``count`` to the next ``count`` shots. More than one call with
        ``count`` makes a sequence."""
        with self._changed:
            if count is None:
                self._next.clear()
                self._answer = answer
            else:
                self._next.extend([answer] * count)

    def close_on_accept(self, count: int | None = None) -> None:
        """Close each new connection at once, or with ``count`` the next ``count`` connections
        (0: a new connection stays open again)."""
        with self._changed:
            self._close_all = count is None
            self._close_next = count or 0

    def close_connections(self) -> None:
        """Close the open connections. The server still listens."""
        with self._changed:
            connections = list(self._open)
        for connection in connections:
            connection.end()

    def push(self, event: dict[str, Any] | bytes) -> int:
        """Send an event (or bytes as they are) to each open connection. Gives the number of
        the connections that took it."""
        data = event if isinstance(event, bytes) else _line(event)
        with self._changed:
            connections = list(self._open)
        return sum(connection.send(data) for connection in connections)

    def push_player(self, name: str = "Jordan") -> int:
        return self.push({"type": "player", "name": name})

    def push_result(self, shot: Message | dict[str, Any] | None = None, **values: float) -> int:
        """The ``result`` event of a shot, for example ``push_result(carry=212.2)``.

        ``shot``: a shot line that the server got, or five values. The event then has them in
        ``data.shot`` as 32-bit floats, with ``club`` and ``sessionId``, as the help pages show
        it. Without it the event has only ``data.result``: no value tells the shot."""
        result = {"carry": 212.2, "total": 230.6, "roll": 18.4, "apex": 24.2, "lateral": 0.0}
        data: dict[str, Any] = {"result": {**result, **values}}
        if isinstance(shot, Message):
            assert shot.data is not None
            shot = shot.data["shot"]
        if shot is not None:
            data["club"] = {"name": "5W", "id": "5W", "distance": 205}
            data["shot"] = {
                key: struct.unpack("<f", struct.pack("<f", value))[0] for key, value in shot.items()
            }
            data["sessionId"] = 22
        return self.push({"type": "result", "data": data})

    # ------------------------------------------------------------------ what the server got

    @property
    def messages(self) -> list[Message]:
        """Each line that arrived, in the order of the arrival (a copy)."""
        with self._changed:
            return list(self._messages)

    @property
    def lines(self) -> list[bytes]:
        """The bytes of each line, with the newline."""
        return [m.raw for m in self.messages]

    @property
    def shots(self) -> list[Message]:
        """The shot lines that arrived, also the refused ones and those without an answer."""
        return [m for m in self.messages if m.type == "shot"]

    @property
    def devices(self) -> list[Message]:
        """The ``device`` messages."""
        return [m for m in self.messages if m.type == "device"]

    def device_statuses(self) -> list[Any]:
        """The sequence of the device statuses, for example ``["busy", "ready"]``. An output
        sends its status again on each new connection."""
        return [m.data.get("status") for m in self.devices if m.data is not None]

    @property
    def connections(self) -> int:
        """The number of the accepted connections, also those that are closed."""
        with self._changed:
            return self._accepted

    @property
    def open_connections(self) -> int:
        with self._changed:
            return len(self._open)

    def clear(self) -> None:
        """Forget the messages. The count of the connections stays."""
        with self._changed:
            self._messages.clear()

    # ------------------------------------------------------------------ the waits

    def wait_for(self, condition: Callable[[], object], what: str, timeout: float = WAIT_S) -> None:
        """Wait until ``condition`` is true. It is examined after each change of the server
        (a message, a new connection, the end of a connection), thus it must read only the
        state of the server."""
        with self._changed:
            if not self._changed.wait_for(condition, timeout):
                raise AssertionError(
                    f"no {what} in {timeout} s. The simulated OpenGolfSim accepted "
                    f"{self._accepted} connection(s) and got {self.lines}"
                )

    def wait_messages(self, count: int, timeout: float = WAIT_S) -> list[Message]:
        """Wait for ``count`` lines of each type or more. Gives all lines."""
        self.wait_for(lambda: len(self.messages) >= count, f"{count} line(s)", timeout)
        return self.messages

    def wait_shots(self, count: int, timeout: float = WAIT_S) -> list[Message]:
        """Wait for ``count`` shots or more. Gives all shots."""
        self.wait_for(lambda: len(self.shots) >= count, f"{count} shot(s)", timeout)
        return self.shots

    def wait_device(self, status: str, timeout: float = WAIT_S) -> None:
        """Wait until ``status`` is the newest device status. A status from before the call
        counts too."""
        self.wait_for(
            lambda: self.device_statuses()[-1:] == [status], f"device status {status!r}", timeout
        )

    def wait_connections(self, count: int, timeout: float = WAIT_S) -> None:
        """Wait for ``count`` accepted connections or more, from the start of the server."""
        self.wait_for(lambda: self._accepted >= count, f"{count} connection(s)", timeout)

    def wait_open(self, count: int, timeout: float = WAIT_S) -> None:
        """Wait until exactly ``count`` connections are open (0: each one is closed)."""
        self.wait_for(lambda: len(self._open) == count, f"{count} open connection(s)", timeout)
