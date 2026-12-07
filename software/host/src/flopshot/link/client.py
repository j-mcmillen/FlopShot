"""The link client: reads the controller lines, sends requests, keeps the clock relation.

Threads:

- **Reader** (``link-reader``): opens the port, reads lines, writes them to ``link.log``,
  parses them and puts the items on ``LinkClient.items`` (a thread-safe queue). It matches
  ``ack`` records to the waiting requests and finds restarts of the controller. It never
  waits for another thread: it only sets events and puts items on unbounded queues. If the
  port disappears, it opens it again every ``reconnect_s`` (2 s).
- **Worker** (``link-worker``): the slow jobs that wait for acks: the handshake after each
  connection (``info``, protocol check, clock relation) and the clock measurements after a
  restart or at the interval. It cannot be the reader, because the reader must read the acks.

The owner of the client (the core) reads ``items`` and calls ``request()`` from its own
thread. ``request()`` blocks until the ack arrives or the time-out ends.

Specification: controller-link.md section 7 (protocol version 2), capture-app-design.md
sections 5, 6, 7.2 and 12.
"""

from __future__ import annotations

import itertools
import queue
import threading
from dataclasses import dataclass, field

from flopshot.link.clock import AppClock, ClockRelation, ClockSample
from flopshot.link.linklog import RECEIVED, SENT, LinkLog
from flopshot.link.protocol import (
    REQUEST_MAX,
    Ack,
    Hello,
    LineItem,
    format_request,
    parse_line,
)
from flopshot.link.transport import Transport, TransportError

# --- Time-outs (controller link section 7.1) --------------------------------------------
#: Commands with "1 s or less" to the ack. The first word, or the first two words.
SLOW_COMMANDS = frozenset({"flash", "flashtest", "hold", "selftest", "radar restart"})
#: Time to the ack of the slow commands, from the document.
SLOW_ACK_S = 1.0
#: Time to the ack of all other commands (including ``dump``), from the document.
FAST_ACK_S = 0.1
#: Our margin on top of the document values. It covers the USB polling, the Windows
#: scheduler, a record line that the firmware is sending when the command arrives (a
#: firmware line waits a maximum of 200 ms for the link) and the reader thread. First value.
TIMEOUT_MARGIN_S = 0.4

#: Number of ``clock`` requests for one measurement (section 7.2).
CLOCK_TRIES = 8
#: Time between two connection tries (design section 12).
RECONNECT_S = 2.0
#: Wait for the ``hello`` record after ``info``.
HELLO_TIMEOUT_S = 1.0
HELLO_TRIES = 3


def ack_timeout(command: str, margin_s: float = TIMEOUT_MARGIN_S) -> float:
    """The time-out in seconds for the ack of ``command``."""
    words = command.split()
    first = words[0] if words else ""
    two = " ".join(words[:2])
    slow = first in SLOW_COMMANDS or two in SLOW_COMMANDS
    return (SLOW_ACK_S if slow else FAST_ACK_S) + margin_s


# --- Errors --------------------------------------------------------------------------------


class LinkError(Exception):
    """A request could not be done."""


class LinkNotConnected(LinkError):
    """The port is not open, or it closed during the request."""


class RequestTimeout(LinkError):
    """No ack arrived in the time-out."""


class ProtocolVersionError(LinkError):
    """The controller has a protocol version that the app does not accept."""


# --- Items on the output queue -------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class LineReceived:
    """One line from the controller. ``item`` is a record, console text or a parse error."""

    t_ns: int
    line: str
    item: LineItem


@dataclass(frozen=True, slots=True)
class LinkConnected:
    t_ns: int
    port: str


@dataclass(frozen=True, slots=True)
class LinkDisconnected:
    t_ns: int
    port: str
    reason: str


@dataclass(frozen=True, slots=True)
class LinkReady:
    """The handshake is complete: the hello is known, and (protocol 2) the clock relation."""

    t_ns: int
    hello: Hello
    relation: ClockRelation | None


@dataclass(frozen=True, slots=True)
class ControllerRestart:
    """A ``hello`` with a new ``boot`` value (section 7.8). ``restarts`` counts from 0."""

    t_ns: int
    old_boot: int
    new_boot: int
    hello: Hello
    restarts: int


@dataclass(frozen=True, slots=True)
class ClockMeasured:
    t_ns: int
    relation: ClockRelation


@dataclass(frozen=True, slots=True)
class LinkRefused:
    """The protocol version is too old. The client closed the port and does not open it
    again until ``retry()``, so the user can load the firmware with the port free."""

    t_ns: int
    hello: Hello
    message: str


@dataclass(frozen=True, slots=True)
class LinkProblem:
    """A problem that does not stop the link, for example no hello after ``info``."""

    t_ns: int
    text: str


LinkItem = (
    LineReceived
    | LinkConnected
    | LinkDisconnected
    | LinkReady
    | ControllerRestart
    | ClockMeasured
    | LinkRefused
    | LinkProblem
)


@dataclass(frozen=True, slots=True)
class Reply:
    """The ack of a request with the app times of the send and of the reception."""

    ack: Ack
    sent_ns: int
    received_ns: int

    @property
    def ok(self) -> bool:
        return self.ack.ok

    @property
    def text(self) -> str:
        return self.ack.text

    @property
    def rtt_ns(self) -> int:
        return self.received_ns - self.sent_ns


@dataclass(slots=True)
class _Pending:
    command: str
    event: threading.Event = field(default_factory=threading.Event)
    ack: Ack | None = None
    received_ns: int = 0
    error: str | None = None


# --- The client ----------------------------------------------------------------------------


class LinkClient:
    """The link to one controller. Call ``start()``, read ``items``, call ``stop()``."""

    def __init__(
        self,
        transport: Transport,
        *,
        clock: AppClock | None = None,
        link_log: LinkLog | None = None,
        min_proto: int = 2,
        reconnect_s: float = RECONNECT_S,
        clock_tries: int = CLOCK_TRIES,
        clock_interval_s: float | None = None,
        hello_timeout_s: float = HELLO_TIMEOUT_S,
        timeout_margin_s: float = TIMEOUT_MARGIN_S,
    ) -> None:
        """
        ``min_proto``: the client refuses a controller with a lower protocol version.
        The app uses 2. The link check tool uses 1 so that it can report an old firmware.

        ``clock_interval_s``: if given, the worker measures the clock relation again at this
        interval. If None, the owner calls ``measure_clock()`` or ``request_clock_update()``
        when it wants (the design: every 10 s). The client always measures it after each
        connection and after each restart of the controller.
        """
        self.transport = transport
        self.clock = clock or AppClock()
        self.link_log = link_log
        self.items: queue.Queue[LinkItem] = queue.Queue()
        self._min_proto = min_proto
        self._reconnect_s = reconnect_s
        self._clock_tries = clock_tries
        self._clock_interval_s = clock_interval_s
        self._hello_timeout_s = hello_timeout_s
        self._margin_s = timeout_margin_s

        self._lock = threading.Lock()  # short sections only: the pending table, the counters
        self._write_lock = threading.Lock()
        self._clock_lock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._ready = threading.Event()
        self._hello_event = threading.Event()
        self._tasks: queue.Queue[tuple[str, int]] = queue.Queue()
        self._pending: dict[int, _Pending] = {}
        self._numbers = itertools.cycle(range(1, REQUEST_MAX + 1))

        self._connected = False
        self._conn_id = 0
        self._refused = False
        self._hello: Hello | None = None
        self._hello_conn_id = 0  # the connection of the last hello
        self._boot: int | None = None
        self._restarts = 0
        self._generation = 0
        self._relation: ClockRelation | None = None
        self.last_open_error: str | None = None

        self._reader = threading.Thread(target=self._read_loop, name="link-reader", daemon=True)
        self._worker = threading.Thread(target=self._work_loop, name="link-worker", daemon=True)

    # --- public state ---------------------------------------------------------------------

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def refused(self) -> bool:
        return self._refused

    @property
    def hello(self) -> Hello | None:
        return self._hello

    @property
    def boot(self) -> int | None:
        """The ``boot`` value of the controller (section 7.8), or None."""
        return self._boot

    @property
    def restarts(self) -> int:
        """The restarts that the client found since ``start()``."""
        return self._restarts

    @property
    def relation(self) -> ClockRelation | None:
        """The newest clock relation, or None (not measured, or forgotten after a restart)."""
        return self._relation

    def wait_ready(self, timeout: float) -> bool:
        """Wait until the handshake is complete. True if it is."""
        return self._ready.wait(timeout)

    # --- start and stop -------------------------------------------------------------------

    def start(self) -> None:
        self._reader.start()
        self._worker.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self._tasks.put(("stop", 0))
        self.transport.close()
        for t in (self._reader, self._worker):
            if t.is_alive() and t is not threading.current_thread():
                t.join(timeout=5)
        self._fail_pending("the client stopped")

    def retry(self) -> None:
        """Open the port again after a ``LinkRefused``."""
        self._refused = False
        self._wake.set()

    # --- requests -------------------------------------------------------------------------

    def request(self, command: str, timeout: float | None = None) -> Reply:
        """Send ``@<n> <command>`` and wait for its ack.

        Returns the reply also if ``ok`` is false (the firmware refused the command).
        Raises ``RequestTimeout``, ``LinkNotConnected`` or ``ProtocolVersionError``.
        """
        if self._refused:
            raise ProtocolVersionError("the controller protocol version is not accepted")
        hello = self._hello
        if hello is not None and (hello.proto or 0) < 2:
            raise ProtocolVersionError("requests need protocol version 2")
        if timeout is None:
            timeout = ack_timeout(command, self._margin_s)
        pending = _Pending(command)
        with self._lock:
            number = next(self._numbers)
            while number in self._pending:
                number = next(self._numbers)
            self._pending[number] = pending
        try:
            line = format_request(number, command)
            sent_ns = self._send_line(line)
        except BaseException:
            with self._lock:
                self._pending.pop(number, None)
            raise
        if not pending.event.wait(timeout):
            with self._lock:
                self._pending.pop(number, None)
            if pending.ack is None:
                raise RequestTimeout(f"no ack for '{command}' (request {number}) in {timeout} s")
        if pending.error is not None:
            raise LinkNotConnected(pending.error)
        assert pending.ack is not None
        return Reply(pending.ack, sent_ns, pending.received_ns)

    def send_console(self, text: str) -> None:
        """Send a console command without a request number. The firmware sends no ack."""
        if any(c in text for c in "\r\n"):
            raise ValueError("a command must be one line")
        self._send_line(text)

    def _send_line(self, line: str) -> int:
        with self._write_lock:
            if not self._connected:
                raise LinkNotConnected("the link is not connected")
            sent_ns = self.clock.now_ns()
            if self.link_log is not None:
                self.link_log.write(sent_ns, SENT, line)
            try:
                self.transport.write_line(line)
            except TransportError as exc:
                raise LinkNotConnected(str(exc)) from exc
        return sent_ns

    # --- clock relation -------------------------------------------------------------------

    def measure_clock(self, tries: int | None = None) -> ClockRelation:
        """Measure the clock relation (section 7.2) and keep it. Blocks for some 10 ms.

        Raises ``LinkError`` if no ack arrived or the controller restarted meanwhile.
        """
        tries = tries or self._clock_tries
        with self._clock_lock:
            generation, boot = self._generation, self._boot
            samples: list[ClockSample] = []
            for _ in range(tries):
                try:
                    reply = self.request("clock")
                except RequestTimeout:
                    continue
                if reply.ok and reply.ack.now_us is not None:
                    samples.append(ClockSample(reply.sent_ns, reply.received_ns, reply.ack.now_us))
            if not samples:
                raise LinkError(f"no clock ack in {tries} tries")
            if generation != self._generation:
                raise LinkError("the controller restarted during the clock measurement")
            relation = ClockRelation.from_samples(samples, tries, boot, generation)
            self._relation = relation
        self._emit(ClockMeasured(self.clock.now_ns(), relation))
        return relation

    def request_clock_update(self) -> None:
        """Ask the worker to measure the clock relation. Does not wait."""
        self._tasks.put(("measure", self._conn_id))

    # --- reader thread --------------------------------------------------------------------

    def _emit(self, item: LinkItem) -> None:
        self.items.put(item)

    def _read_loop(self) -> None:
        while not self._stop.is_set():
            if self._refused:
                self._wake.wait(0.2)
                self._wake.clear()
                continue
            if not self._connected:
                if not self._try_open():
                    self._stop.wait(self._reconnect_s)
                continue
            try:
                line = self.transport.read_line(0.1)
            except TransportError as exc:
                self._on_lost(str(exc))
                continue
            if line is None:
                continue
            t_ns = self.clock.now_ns()
            if self.link_log is not None:
                self.link_log.write(t_ns, RECEIVED, line)
            item = parse_line(line)
            self._emit(LineReceived(t_ns, line, item))
            if isinstance(item, Ack):
                self._on_ack(item, t_ns)
            elif isinstance(item, Hello):
                self._on_hello(item, t_ns)
        self._on_lost("the client stopped", emit=self._connected)

    def _try_open(self) -> bool:
        try:
            self.transport.open()
        except TransportError as exc:
            self.last_open_error = str(exc)
            return False
        with self._lock:
            self._conn_id += 1
            conn_id = self._conn_id
            self._connected = True
        self._emit(LinkConnected(self.clock.now_ns(), self.transport.name))
        self._tasks.put(("handshake", conn_id))
        return True

    def _on_lost(self, reason: str, emit: bool = True) -> None:
        was = self._connected
        # No write lock here: the reader must not wait for a writer. A writer that passes the
        # check at the same moment gets a TransportError from the closed port.
        self._connected = False
        self._ready.clear()
        self.transport.close()
        self._fail_pending(f"the link closed: {reason}")
        if was and emit:
            self._emit(LinkDisconnected(self.clock.now_ns(), self.transport.name, reason))

    def _fail_pending(self, reason: str) -> None:
        with self._lock:
            pending, self._pending = self._pending, {}
        for p in pending.values():
            p.error = reason
            p.event.set()

    def _on_ack(self, ack: Ack, t_ns: int) -> None:
        with self._lock:
            pending = self._pending.pop(ack.req, None)
        if pending is not None:
            pending.received_ns = t_ns  # before ack: request() reads ack first
            pending.ack = ack
            pending.event.set()

    def _on_hello(self, hello: Hello, t_ns: int) -> None:
        self._hello = hello
        self._hello_conn_id = self._conn_id
        if hello.proto is None or hello.proto < self._min_proto:
            self._refuse(hello, t_ns)
        elif hello.boot is not None:
            if self._boot is None:
                self._boot = hello.boot
            elif hello.boot != self._boot:
                old = self._boot
                with self._lock:
                    self._boot = hello.boot
                    self._restarts += 1
                    self._generation += 1
                    self._relation = None  # design 7.2: forget the relation after a restart
                self._emit(ControllerRestart(t_ns, old, hello.boot, hello, self._restarts))
                self._tasks.put(("measure", self._conn_id))
        self._hello_event.set()

    def _refuse(self, hello: Hello, t_ns: int) -> None:
        message = (
            f"The controller has protocol version {hello.proto} (firmware {hello.fw}). "
            f"This app needs protocol version {self._min_proto} or later. "
            "Load the firmware again (firmware 0.4.0 or later). "
            "The app does not use the port until you tell it to try again."
        )
        self._refused = True
        self._emit(LinkRefused(t_ns, hello, message))
        self._on_lost("protocol version refused")

    # --- worker thread --------------------------------------------------------------------

    def _work_loop(self) -> None:
        while not self._stop.is_set():
            wait = None
            if self._clock_interval_s is not None:
                wait = min(self._clock_interval_s, 1.0)
            try:
                task, conn_id = self._tasks.get(timeout=wait)
            except queue.Empty:
                self._periodic_clock()
                continue
            if task == "stop":
                break
            if conn_id != self._conn_id or not self._connected:
                continue  # for a connection that is gone
            if task == "handshake":
                self._handshake(conn_id)
            elif task == "measure":
                rel = self._relation
                if rel is None or rel.generation != self._generation:
                    self._measure_quietly()

    def _periodic_clock(self) -> None:
        if self._clock_interval_s is None or not self._ready.is_set():
            return
        rel = self._relation
        if rel is None or rel.age_s(self.clock.now_ns()) >= self._clock_interval_s:
            self._measure_quietly()

    def _measure_quietly(self) -> ClockRelation | None:
        try:
            return self.measure_clock()
        except LinkNotConnected:
            return None
        except LinkError as exc:
            self._emit(LinkProblem(self.clock.now_ns(), f"clock relation: {exc}"))
            return None

    def _handshake(self, conn_id: int) -> None:
        """Get the hello with ``info`` (a console command: it operates also in protocol 1),
        check the protocol version, measure the clock relation."""
        for _ in range(HELLO_TRIES):
            if self._hello_conn_id == conn_id:
                break  # a hello arrived on this connection already (a start-up hello)
            self._hello_event.clear()
            try:
                self.send_console("info")
            except LinkNotConnected:
                return
            if self._hello_event.wait(self._hello_timeout_s):
                break
            if self._stop.is_set() or conn_id != self._conn_id:
                return
        else:
            self._emit(LinkProblem(self.clock.now_ns(), "no hello record after 'info'"))
            return
        hello = self._hello
        if hello is None or self._refused or conn_id != self._conn_id:
            return
        relation = None
        if (hello.proto or 0) >= 2:
            relation = self._measure_quietly()
            if relation is None:
                return
        self._ready.set()
        self._emit(LinkReady(self.clock.now_ns(), hello, relation))
