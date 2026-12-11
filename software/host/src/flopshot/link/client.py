"""The link client: reads the controller lines, sends requests, keeps the clock relation.

Threads:

- **Reader** (``link-reader``): opens the port, reads lines, writes them to ``link.log``,
  parses them and puts the items on ``LinkClient.items`` (a thread-safe queue). It matches
  ``ack`` records to the waiting requests and finds restarts of the controller. It never
  waits for another thread: it only sets events and puts items on unbounded queues. If the
  port disappears, it opens it again every ``reconnect_s`` (2 s). After ``release_port()``
  (the firmware update of the capture app, issue #195) it closes the port and does not open
  it until ``resume_port()``.
- **Worker** (``link-worker``): the slow jobs that wait for acks: the handshake after each
  connection (``info``, protocol check, clock relation), the retry of a failed handshake,
  and the clock measurements after a restart, at the interval and on request. It cannot be
  the reader, because the reader must read the acks.

The owner of the client (the core) reads ``items`` and calls ``request()`` from its own
thread. ``request()`` blocks until the ack arrives or the time-out ends.

Specification: controller-link.md section 7 (protocol version 2), capture-app-design.md
sections 5, 6, 7.2 and 12.
"""

from __future__ import annotations

import queue
import threading
import time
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
#: Time between two clock measurements (section 7.2 step 5, design section 5.1).
CLOCK_INTERVAL_S = 10.0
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
    if two == GATE_OPEN_COMMAND:
        return GATE_OPEN_ACK_S + margin_s
    slow = first in SLOW_COMMANDS or two in SLOW_COMMANDS
    return (SLOW_ACK_S if slow else FAST_ACK_S) + margin_s


# --- Errors --------------------------------------------------------------------------------


class LinkError(Exception):
    """A request could not be done."""


class LinkNotConnected(LinkError):
    """The port is not open, or it closed during the request."""


class NotConnectedNotSent(LinkNotConnected):
    """The port was not open before the write: the line did not go to the controller."""


class RequestTimeout(LinkError):
    """No ack arrived in the time-out."""


class ProtocolVersionError(LinkError):
    """The controller has a protocol version that the app does not accept."""


class CommandRefused(LinkError):
    """The client refused the command before it sent it (the arm guard)."""


# --- The arm guard (capture app design 9.1) -----------------------------------------------
#: The first words of the firmware commands that arm the strobe or fire the emitters
#: (controller link 7.4; the firmware console: arm, flash, flashtest, hold, selftest).
ARM_WORDS = frozenset({"ready", "bench", "arm", "flash", "flashtest", "hold", "selftest"})
#: The arm words that the holder of the arm key may send (the ArmLink of the arm manager).
KEY_WORDS = frozenset({"ready"})
#: Protocol 3 (issues #53 and #54): ``ball present`` opens the ball gate, so that a radar or
#: microphone trigger can fire the strobe. Only the holder of the arm key may send it, and only
#: as exactly these two words. The other ``ball`` lines that anybody may send: ``ball`` (show
#: the gate) and ``ball absent`` (close the gate). Any other ``ball`` line is refused.
#: This module is a guard: the source scan (tests/test_core_safety.py) allows exactly the text
#: of the gate command here.
GATE_WORD = "ball"
GATE_OPEN_COMMAND = "ball present"
GATE_OPEN = tuple(GATE_OPEN_COMMAND.split())
GATE_FREE = frozenset({("ball",), ("ball", "absent")})
#: ``ball present`` (protocol 3) waits for the end of the last watch frame and for the records
#: of the sequencer before its ack (approximately 2.4 s on a slow link; the firmware refuses
#: after 3 s): controller link 8.6. Its time-out without a margin.
GATE_OPEN_ACK_S = 4.0
#: With the arm guard, a line may contain only these characters: printable ASCII (0x21 to
#: 0x7E) and the space, but no double quote and no backslash. The firmware can turn a line
#: with other characters into an arm word that the guard does not see:
#: - the line reader (firmware cmdline.c feed()) ignores control bytes and non-ASCII bytes,
#:   deletes a character for each backspace (0x08, 0x7F), forgets the line at Ctrl-C (0x03)
#:   and skips escape sequences (ESC, 0x1B);
#: - the argv split of esp_console removes double quotes and backslashes ("re""ady" and
#:   re\ady give the word ready).
GUARD_CHARS = (frozenset(chr(c) for c in range(0x21, 0x7F)) - {'"', "\\"}) | {" "}


def unsafe_chars(line: str) -> str:
    """The characters of ``line`` that the arm guard does not accept (empty if none)."""
    return "".join(sorted({c for c in line if c not in GUARD_CHARS}))


def _check_guard_chars(line: str) -> None:
    bad = unsafe_chars(line)
    if bad:
        raise CommandRefused(
            f"the arm guard refused a line with the characters {bad!r}: only printable ASCII "
            "and the space, without '\"' and '\\', can go to the controller"
        )


def command_words(command: str) -> tuple[str, ...]:
    """The words of a line, in lower case, without a request number ``@<n>``."""
    words = command.split()
    if words and words[0].startswith("@"):
        words = words[1:]
    return tuple(w.lower() for w in words)


def first_word(command: str) -> str:
    """The command word of a line, in lower case, without a request number ``@<n>``."""
    words = command_words(command)
    return words[0] if words else ""


def needs_arm_key(command: str) -> bool:
    """True for a line that only the holder of the arm key may send: the arm and flash words
    and each ``ball`` line except ``ball`` and ``ball absent`` (protocol 3)."""
    words = command_words(command)
    if not words:
        return False
    if words[0] == GATE_WORD:
        return words not in GATE_FREE
    return words[0] in ARM_WORDS


def key_may_send(command: str) -> bool:
    """True for the guarded lines that the holder of the arm key may send: ``ready ...`` and
    exactly ``ball present``."""
    words = command_words(command)
    return bool(words) and (words[0] in KEY_WORDS or words == GATE_OPEN)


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
    """A ``hello`` with a new ``boot`` value (section 7.8).

    ``restarts`` is the number of restarts found since ``start()``, this one included: the
    first event has ``restarts == 1``.
    """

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
class LinkReleased:
    """``release_port()``: the port is closed. The client does not open it and sends no line
    until ``resume_port()``, so that another program (esptool) can use the port."""

    t_ns: int
    port: str


@dataclass(frozen=True, slots=True)
class LinkProblem:
    """A problem that does not stop the link by itself, for example no hello after ``info``.

    An unexpected error in the reader also gives a ``LinkProblem``; the client then closes
    the connection and opens it again after ``reconnect_s``.
    """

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
    | LinkReleased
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
        clock_interval_s: float | None = CLOCK_INTERVAL_S,
        hello_timeout_s: float = HELLO_TIMEOUT_S,
        timeout_margin_s: float = TIMEOUT_MARGIN_S,
        arm_guard: bool = False,
    ) -> None:
        """
        ``min_proto``: the client refuses a controller with a lower protocol version.
        The app uses 2. The link check tool uses 1 so that it can report an old firmware.

        ``clock_interval_s``: the worker measures the clock relation again at this interval
        (default 10 s, section 7.2 step 5). If None, there is no periodic measurement; the
        owner calls ``measure_clock()`` or ``request_clock_update()`` when it wants. The
        client always measures it after each connection and after each restart of the
        controller.

        ``reconnect_s``: the time between two opens of the port, after a failed open and
        after a lost connection. Also the time before a failed handshake is tried again.

        ``arm_guard`` (the capture app sets it): ``request`` refuses the words of
        ``ARM_WORDS`` and the ``ball`` lines other than ``ball`` and ``ball absent`` unless the
        call gives the arm key (``arm_key()``, one holder only), and then only ``ready`` and
        ``ball present``. ``send_console`` refuses them always.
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
        self._arm_guard = arm_guard
        self._arm_key: object | None = None

        self._lock = threading.Lock()  # short sections only: the pending table, the counters
        self._write_lock = threading.Lock()
        self._clock_lock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._ready = threading.Event()
        self._hello_event = threading.Event()
        self._tasks: queue.Queue[tuple[str, int]] = queue.Queue()
        self._pending: dict[int, _Pending] = {}
        self._last_number = 0  # request numbers 1 to REQUEST_MAX, then from 1 again
        self._handshake_retry: tuple[float, int] | None = None  # (monotonic time, conn_id)
        self._log_error_reported = False

        self._connected = False
        self._conn_id = 0
        self._refused = False
        # release_port(): the port stays closed and no line goes out until resume_port().
        self._released = False
        self._release_reported = False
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
    def released(self) -> bool:
        """``release_port()`` was called and ``resume_port()`` was not."""
        return self._released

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

    def reconnect_now(self) -> None:
        """Try to open the port now, not after ``reconnect_s`` (design 12: connect again
        without a restart of the app). Also after a ``LinkRefused`` (as ``retry``). No
        effect while the port is open, and no effect while the port is released."""
        self.retry()

    def release_port(self) -> None:
        """Give the port free for another program, for example esptool for the firmware
        update (capture app design 10.2, issue #195). Does not wait.

        The sequence:

        1. From the return of this call, no line goes to the port: a write that is on its way
           ends first (the write lock), and each later write raises ``NotConnectedNotSent``.
        2. An open of the port that the reader does at this time completes (the reader is in
           it; a good open gives ``LinkConnected``). The handshake after it writes nothing
           (step 1).
        3. In its next step the reader closes the port (0.1 s or less after a read; after an
           open that is in progress, when the open ends). A connection that was open gives
           ``LinkDisconnected`` first.
        4. Then the reader puts ``LinkReleased`` on ``items``: the port is closed.

        Until ``resume_port()`` the reader does not open the port, also not for
        ``reconnect_now()`` or ``retry()``."""
        with self._write_lock:
            self._released = True
            self._release_reported = False
        self._wake.set()

    def resume_port(self) -> None:
        """End ``release_port()``: the reader opens the port at once and does the handshake
        again (a new connection)."""
        self._released = False
        self._wake.set()

    # --- requests -------------------------------------------------------------------------

    def arm_key(self) -> object:
        """The private key for the arm commands. Only the first caller gets it: the
        ``ArmLink`` of the arm manager (core/safety.py). Raises ``CommandRefused`` after."""
        with self._lock:
            if self._arm_key is not None:
                raise CommandRefused("the arm key was given already")
            self._arm_key = key = object()
        return key

    def _check_arm_guard(self, command: str, key: object | None) -> None:
        if not self._arm_guard:
            return
        _check_guard_chars(command)
        if not needs_arm_key(command):
            return
        if key is None or key is not self._arm_key or not key_may_send(command):
            word = " ".join(command_words(command)[:2])
            raise CommandRefused(f"the arm guard refused '{word}': only the arm manager arms")

    def request(
        self, command: str, timeout: float | None = None, *, arm_key: object | None = None
    ) -> Reply:
        """Send ``@<n> <command>`` and wait for its ack.

        Returns the reply also if ``ok`` is false (the firmware refused the command).
        Raises ``RequestTimeout``, ``LinkNotConnected``, ``ProtocolVersionError`` or
        ``CommandRefused`` (the arm guard; nothing was sent).
        """
        self._check_arm_guard(command, arm_key)
        if self._refused:
            raise ProtocolVersionError("the controller protocol version is not accepted")
        hello = self._hello
        if hello is not None and (hello.proto or 0) < 2:
            raise ProtocolVersionError("requests need protocol version 2")
        if timeout is None:
            timeout = ack_timeout(command, self._margin_s)
        pending = _Pending(command)
        with self._lock:
            number = self._next_number()
            while number in self._pending:
                number = self._next_number()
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

    def _next_number(self) -> int:
        """The next request number. Call with ``_lock`` held."""
        self._last_number = self._last_number % REQUEST_MAX + 1
        return self._last_number

    def send_console(self, text: str) -> None:
        """Send a console command without a request number. The firmware sends no ack.
        With the arm guard, the arm words are refused (``CommandRefused``)."""
        if any(c in text for c in "\r\n"):
            raise ValueError("a command must be one line")
        if self._arm_guard:
            _check_guard_chars(text)
            if needs_arm_key(text):
                word = " ".join(command_words(text)[:2])
                raise CommandRefused(f"the arm guard refused '{word}' on the console")
        self._send_line(text)

    def _send_line(self, line: str) -> int:
        with self._write_lock:
            if self._released:
                raise NotConnectedNotSent("the port is released for another program")
            if not self._connected:
                raise NotConnectedNotSent("the link is not connected")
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
        """Ask the worker to measure the clock relation now. Does not wait.

        The worker always measures, also if the relation is new. The result comes as a
        ``ClockMeasured`` item (or a ``LinkProblem``).
        """
        self._tasks.put(("measure_force", self._conn_id))

    # --- reader thread --------------------------------------------------------------------

    def _emit(self, item: LinkItem) -> None:
        self.items.put(item)

    def _read_loop(self) -> None:
        while not self._stop.is_set():
            try:
                self._read_step()
            except Exception as exc:  # a bug or an unexpected error: keep the reader alive
                text = f"link reader: unexpected error: {type(exc).__name__}: {exc}"
                self._emit(LinkProblem(self.clock.now_ns(), text))
                self._on_lost(text)
                self._stop.wait(self._reconnect_s)
        self._on_lost("the client stopped", emit=self._connected)

    def _read_step(self) -> None:
        """One step of the reader: open the port, or read one line."""
        self._check_link_log()
        if self._released:
            self._hold_released()
            return
        if self._refused:
            self._wake.wait(0.2)
            self._wake.clear()
            return
        if not self._connected:
            if not self._try_open():
                self._wait_reconnect()
            return
        try:
            line = self.transport.read_line(0.1)
        except TransportError as exc:
            self._on_lost(str(exc))
            # Design section 12: try again each reconnect_s, also after a lost connection.
            # Without this wait, a peer that accepts and closes at once gives a tight loop.
            self._wait_reconnect()
            return
        if line is None:
            return
        t_ns = self.clock.now_ns()
        if self.link_log is not None:
            self.link_log.write(t_ns, RECEIVED, line)
        item = parse_line(line)
        self._emit(LineReceived(t_ns, line, item))
        if isinstance(item, Ack):
            self._on_ack(item, t_ns)
        elif isinstance(item, Hello):
            self._on_hello(item, t_ns)

    def _hold_released(self) -> None:
        """``release_port()``: close the port (once), report it, then wait. Never opens."""
        if self._connected:
            self._on_lost("the port is released for another program")
        if not self._release_reported:
            self._release_reported = True
            self.transport.close()  # also a port that was not open: closed is closed
            self._emit(LinkReleased(self.clock.now_ns(), self.transport.name))
        self._wake.wait(0.2)
        self._wake.clear()

    def _wait_reconnect(self) -> None:
        """Wait ``reconnect_s`` before the next open. ``stop()`` and ``reconnect_now()`` end
        the wait (both set ``_wake``)."""
        self._wake.wait(self._reconnect_s)
        self._wake.clear()

    def _check_link_log(self) -> None:
        """Report a write error of link.log one time. The link continues without the file."""
        log = self.link_log
        if log is None or self._log_error_reported or log.error is None:
            return
        self._log_error_reported = True
        text = f"link.log: cannot write {log.path}: {log.error}. The link continues."
        self._emit(LinkProblem(self.clock.now_ns(), text))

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
            self._retry_handshake()
            wait: float | None = None
            if self._clock_interval_s is not None:
                wait = min(self._clock_interval_s, 1.0)
            retry = self._handshake_retry
            if retry is not None:
                until_retry = max(0.0, retry[0] - time.monotonic())
                wait = until_retry if wait is None else min(wait, until_retry)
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
            elif task == "measure":  # after a restart: only if the relation is old
                rel = self._relation
                if rel is None or rel.generation != self._generation:
                    self._measure_and_maybe_ready(conn_id)
            elif task == "measure_force":  # request_clock_update(): always
                self._measure_and_maybe_ready(conn_id)

    def _retry_handshake(self) -> None:
        retry = self._handshake_retry
        if retry is None or time.monotonic() < retry[0]:
            return
        self._handshake_retry = None
        conn_id = retry[1]
        if conn_id == self._conn_id and self._connected and not self._ready.is_set():
            self._handshake(conn_id)

    def _measure_and_maybe_ready(self, conn_id: int) -> None:
        """Measure. If the handshake of this connection failed only in its clock measurement,
        a good measurement now completes it."""
        relation = self._measure_quietly()
        if relation is not None:
            self._set_ready(conn_id, relation)

    def _periodic_clock(self) -> None:
        if self._clock_interval_s is None or not self._ready.is_set():
            return
        hello = self._hello
        if hello is None or (hello.proto or 0) < 2:
            return  # protocol 1 has no clock request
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
        check the protocol version, measure the clock relation.

        If the handshake fails while the connection stays open, the worker tries it again
        after ``reconnect_s``."""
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
            self._schedule_handshake_retry(conn_id)
            return
        hello = self._hello
        if hello is None or self._refused or conn_id != self._conn_id:
            return
        relation = None
        if (hello.proto or 0) >= 2:
            relation = self._measure_quietly()
            if relation is None:
                self._schedule_handshake_retry(conn_id)
                return
        self._set_ready(conn_id, relation)

    def _schedule_handshake_retry(self, conn_id: int) -> None:
        if not self._stop.is_set() and conn_id == self._conn_id and self._connected:
            self._handshake_retry = (time.monotonic() + self._reconnect_s, conn_id)

    def _set_ready(self, conn_id: int, relation: ClockRelation | None) -> None:
        """Complete the handshake of ``conn_id``, once. Worker thread only."""
        hello = self._hello
        if (
            self._ready.is_set()
            or hello is None
            or self._refused
            or self._hello_conn_id != conn_id
            or conn_id != self._conn_id
            or not self._connected
        ):
            return
        if (hello.proto or 0) >= 2 and relation is None:
            return
        self._handshake_retry = None
        self._ready.set()
        self._emit(LinkReady(self.clock.now_ns(), hello, relation))
