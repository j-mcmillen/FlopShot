"""The link client: reads the controller lines, sends requests, keeps the clock relation.

Threads:

- **Reader** (``link-reader``): opens the port, reads lines, writes them to ``link.log``,
  parses them and puts the items on ``LinkClient.items`` (a thread-safe queue). It matches
  ``ack`` records to the waiting requests and finds restarts of the controller. It never
  waits for another thread: it only sets events and puts items on unbounded queues. If the
  port disappears, it opens it again every ``reconnect_s`` (2 s). Only the reader opens
  and closes the port during the operation: the worker (the controller does not answer,
  issue #426) and ``reconnect_now()`` only ask for it (``_close_asked``). After ``release_port()``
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
from typing import Literal

from flopshot.link.clock import AppClock, ClockRelation, ClockSample
from flopshot.link.guard import GUARD_CHARS as GUARD_CHARS
from flopshot.link.guard import UnsafeCommand, guard_words
from flopshot.link.guard import unsafe_chars as unsafe_chars
from flopshot.link.linklog import RECEIVED, SENT, LinkLog
from flopshot.link.protocol import (
    KNOWN_PROTOCOLS,
    REQUEST_MAX,
    Ack,
    Hello,
    LineItem,
    format_request,
    parse_line,
)
from flopshot.link.transport import FalseReads, Transport, TransportError, WriteTimeout

# --- Time-outs (controller link section 7.1, "Longest time to the ack record") -----------
#: The longest time of one record of the firmware while the port is busy (a slow dump):
#: ``LINK_LOCK_WAIT_MS`` (600 ms) + ``LINK_WRITE_MS`` (200 ms) of ``firmware/main/link.h``.
RECORD_S = 0.8
#: The longest wait of the console text of a command, before its ack: one dump line holds the
#: console output (``DUMP_STALL_MS``, 500 ms, ``firmware/main/dump.h``).
CONSOLE_TEXT_S = 0.5
#: Commands that work for a maximum of 1 s (``SLOW_WORK_S``) before their text and their ack.
#: The first word, or the first two words.
SLOW_COMMANDS = frozenset({"flash", "flashtest", "hold", "selftest", "radar restart"})
SLOW_WORK_S = 1.0
#: The longest time to the ack of a usual command (including ``dump``).
FAST_ACK_S = CONSOLE_TEXT_S + RECORD_S
#: The longest time to the ack of the slow commands.
SLOW_ACK_S = SLOW_WORK_S + FAST_ACK_S
#: ``set`` of a watch setting: after ``stop`` the firmware waits for IDLE before it does the
#: ``set`` (``SETTINGS_IDLE_WAIT_MS``, 2500 ms, ``firmware/main/settings.c``; section 8.1).
WATCH_SETTINGS = frozenset(
    {"watch_hz", "watch_flash_div", "watch_flash_width_us", "ball_gate", "ball_hold_s"}
)
#: Firmware 0.11.0 (section 12.4): the settings of the radar detector have the same wait.
RADAR_DETECTOR_SETTINGS = frozenset(
    {
        "radar_detector",
        "radar_min_hz",
        "radar_max_hz",
        "radar_dir_ratio",
        "radar_direction",
        "radar_track_hz",
    }
)
#: Firmware 0.12.0 (section 13.1): the club flash settings have the same wait.
#: Firmware 0.13.0 (section 14.1): also ``club_auto`` and ``impact_margin_us``.
#: Firmware 0.14.0: also ``impact_offset_mm`` and ``mic_early_us``.
CLUB_SETTINGS = frozenset(
    {
        "club_flash_count",
        "club_flash_period_us",
        "club_delay_us",
        "ball_predict_us",
        "club_auto",
        "impact_margin_us",
        "impact_offset_mm",
        "mic_early_us",
    }
)
#: The settings that change only in IDLE.
IDLE_SETTINGS = WATCH_SETTINGS | RADAR_DETECTOR_SETTINGS | CLUB_SETTINGS
WATCH_SET_ACK_S = 2.5 + FAST_ACK_S
#: Our margin on top of the document values. It covers the USB polling, the scheduler of the
#: computer and the reader thread. First value.
TIMEOUT_MARGIN_S = 0.4
#: The commands that arm or stop the strobe, and their time-out (decision of the owner, issue
#: #429). It is shorter than the longest time of the firmware on purpose (1.3 s for ``stop``,
#: 2.1 s for ``ready``). The app sends a lost ``stop`` again only after this time, and the
#: session end waits this time for an arm command on its way. While the answer to an arm command
#: is lost, the app shows "Not armed" for this time. The cost: during a slow dump the ack can
#: come later than this ("no ack", but the controller did the command). Then the app sends a
#: second ``stop``, which does no damage, or the user pushes R again.
ARM_STOP_COMMANDS = frozenset({"stop", "disarm", "ready", "arm"})
ARM_STOP_TIMEOUT_S = 0.5
#: The time-out of each ``clock`` request of a clock measurement. It is not the longest time to
#: an ack: a late ack gives a bad measurement, and this time decides when the client finds a
#: controller that does not answer (issue #426: 10 s to 19 s). Do not change it with the others.
CLOCK_TIMEOUT_S = 0.5

#: Number of ``clock`` requests for one measurement (section 7.2).
CLOCK_TRIES = 8
#: Time between two clock measurements (section 7.2 step 5, design section 5.1).
CLOCK_INTERVAL_S = 10.0
#: Time between two connection tries (design section 12).
RECONNECT_S = 2.0
#: Wait for the ``hello`` record after ``info``.
HELLO_TIMEOUT_S = 1.0
HELLO_TRIES = 3
#: Number of failed clock measurements, one after the other, before "does not answer". Also
#: the number of failed handshakes of one connection (issue #426).
SILENT_AFTER = 2
#: Start of the ``reason`` of a ``LinkDisconnected`` with ``no_answer`` True.
NO_ANSWER_REASON = "the controller does not answer"


def ack_timeout(command: str, margin_s: float = TIMEOUT_MARGIN_S) -> float:
    """The time-out in seconds for the ack of ``command``: its longest time in the firmware and
    the margin. ``ARM_STOP_COMMANDS`` have a fixed, shorter time without the margin."""
    words = command.split()
    first = words[0] if words else ""
    two = " ".join(words[:2])
    if first in ARM_STOP_COMMANDS:
        return ARM_STOP_TIMEOUT_S
    if two == GATE_OPEN_COMMAND:
        longest = GATE_OPEN_ACK_S
    elif first == "set" and words[1:2] and words[1] in IDLE_SETTINGS:
        longest = WATCH_SET_ACK_S
    elif first in SLOW_COMMANDS or two in SLOW_COMMANDS:
        longest = SLOW_ACK_S
    else:
        longest = FAST_ACK_S
    return round(longest + margin_s, 3)  # 0.5 + 0.8 + 0.4 is 1.7000000000000002


# --- Errors --------------------------------------------------------------------------------


class LinkError(Exception):
    """A request could not be done."""


class LinkNotConnected(LinkError):
    """The port is not open, or it closed during the request."""


class NotConnectedNotSent(LinkNotConnected):
    """The port was not open before the write: the line did not go to the controller."""


class WriteStalled(LinkNotConnected):
    """The write timed out: the port is open, but the controller does not read. The controller
    possibly received a part of the line."""


class RequestTimeout(LinkError):
    """No ack arrived in the time-out."""


class NoClockAck(LinkError):
    """A clock measurement got no ack at all: the controller does not answer."""


class ProtocolVersionError(LinkError):
    """The controller has a protocol version that the app does not accept."""


class CommandRefused(LinkError):
    """The client refused the command before it sent it (the arm guard)."""


# --- The arm guard (capture app design 9.1) -----------------------------------------------
#: The first words of the firmware commands that arm the strobe or fire the emitters
#: (controller link 7.4; the firmware console: arm, flash, flashtest, hold, selftest; protocol
#: 6: calframes, the calibration frames, controller link 11.3).
ARM_WORDS = frozenset(
    {"ready", "bench", "arm", "flash", "flashtest", "hold", "selftest", "calframes"}
)
#: The arm words that the holder of the arm key may send (the ArmLink of the arm manager).
KEY_WORDS = frozenset({"ready", "calframes"})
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


def _guard_words(line: str) -> tuple[str, ...]:
    """The words of ``line`` in lower case, after the checks of ``guard.guard_words`` (the
    characters and the request number). Raises ``CommandRefused``."""
    try:
        return tuple(w.lower() for w in guard_words(line))
    except UnsafeCommand as exc:
        raise CommandRefused(f"the arm guard {exc}") from None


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
    """True for the guarded lines that the holder of the arm key may send: ``ready ...``,
    ``calframes ...`` and exactly ``ball present``."""
    words = command_words(command)
    return bool(words) and (words[0] in KEY_WORDS or words == GATE_OPEN)


# --- Items on the output queue -------------------------------------------------------------

#: Why the client refused the protocol version (``LinkRefused.reason``).
RefusedReason = Literal["too_old", "too_new"]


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
    #: True: the port was open, but the controller gave no answer, and the client closed the
    #: port itself. False: each other cause (the port disappeared, release, refused, stop,
    #: a reconnect on request).
    no_answer: bool = False
    #: The false read errors of the serial port at this moment (issue #545). None: a link that is
    #: not a serial port.
    false_reads: FalseReads | None = None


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
    """The app does not accept the protocol version. The client closed the port and does not
    open it again until ``retry()`` or ``reconnect_now()``, so the user can load a firmware
    with the port free.

    ``reason``: ``"too_old"`` (also a ``hello`` without a version) or ``"too_new"`` (later than
    the app knows)."""

    t_ns: int
    hello: Hello
    message: str
    reason: RefusedReason = "too_old"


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
        max_proto: int | None = max(KNOWN_PROTOCOLS),
        reconnect_s: float = RECONNECT_S,
        clock_tries: int = CLOCK_TRIES,
        clock_interval_s: float | None = CLOCK_INTERVAL_S,
        hello_timeout_s: float = HELLO_TIMEOUT_S,
        timeout_margin_s: float = TIMEOUT_MARGIN_S,
        clock_timeout_s: float = CLOCK_TIMEOUT_S,
        arm_guard: bool = False,
        silent_after: int | None = SILENT_AFTER,
    ) -> None:
        """
        ``min_proto``: the client refuses a controller with a lower protocol version.
        The app uses 2. The link check tool uses 1 so that it can report an old firmware.

        ``max_proto``: the client refuses a controller with a later protocol version (issue
        #429). The default is the latest version that the app knows. None: no upper limit (the
        link check tool and the firmware update, which read each firmware).

        ``clock_interval_s``: the worker measures the clock relation again at this interval
        (default 10 s, section 7.2 step 5). If None, there is no periodic measurement; the
        owner calls ``measure_clock()`` or ``request_clock_update()`` when it wants. The
        client always measures it after each connection and after each restart of the
        controller.

        ``reconnect_s``: the time between two opens of the port, after a failed open and
        after a lost connection. Also the time before a failed handshake is tried again.

        ``timeout_margin_s``: the margin of ``ack_timeout`` for the requests without a time-out
        (not for ``ARM_STOP_COMMANDS``).
        ``clock_timeout_s``: the time-out of each ``clock`` request of a clock measurement.

        ``arm_guard`` (the capture app sets it): ``request`` refuses the words of
        ``ARM_WORDS`` and the ``ball`` lines other than ``ball`` and ``ball absent`` unless the
        call gives the arm key (``arm_key()``, one holder only), and then only ``ready``,
        ``calframes`` and ``ball present``. ``send_console`` refuses them always.

        ``silent_after``: the client closes the port and opens it again after this number of
        failed clock measurements one after the other (a ready link), or of failed handshakes
        of one connection (``LinkDisconnected.no_answer``). None: the detection is off.
        """
        if silent_after is not None and silent_after < 1:
            raise ValueError("silent_after must be 1 or more, or None")
        self.transport = transport
        self.clock = clock or AppClock()
        self.link_log = link_log
        self.items: queue.Queue[LinkItem] = queue.Queue()
        self._min_proto = min_proto
        self._max_proto = max_proto
        self._reconnect_s = reconnect_s
        self._clock_tries = clock_tries
        self._clock_interval_s = clock_interval_s
        self._hello_timeout_s = hello_timeout_s
        self._margin_s = timeout_margin_s
        self._clock_timeout_s = clock_timeout_s
        self._arm_guard = arm_guard
        self._silent_after = silent_after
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
        # The controller does not answer (issue #426). The two requests to the reader hold the
        # number of the connection to close: a request for an old connection has no effect.
        self._no_answer_count = 0  # failures one after the other on this connection
        self._no_answer_text = ""
        self._no_answer_conn = 0  # the worker asks: close, wait reconnect_s, open
        # reconnect_now() asks: close, open at once. From then on no line goes to this
        # connection, and it does not become ready.
        self._reconnect_conn = 0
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

    def reconnect_now(self, force: bool = False) -> None:
        """Connect again now (design 12: connect again without a restart of the app). Does not
        wait for the new connection: the reader does it.

        - The port is closed: open it now, not after ``reconnect_s``. Also after a
          ``LinkRefused`` (as ``retry``).
        - The port is open and the link is not ready: close the port and open it at once.
        - The port is open and the link is ready: no effect. With ``force``, the same as for a
          link that is not ready. The caller makes sure that the strobe is not armed.
        - The port is released: no effect, also with ``force``.

        If the port closes: from the return of this call, the link is not ready and no line goes
        to the old connection. A write that is on its way ends first (the write lock, as in
        ``release_port``), and each later write raises ``NotConnectedNotSent``. Thus an arm
        command cannot reach the controller just before the port closes."""
        self._refused = False
        with self._write_lock, self._lock:
            connected = self._connected
            if connected and (force or not self._ready.is_set()):
                self._ready.clear()
                self._reconnect_conn = self._conn_id
        if not connected:
            self._wake.set()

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
        words = _guard_words(command)
        if not needs_arm_key(command):
            return
        if key is None or key is not self._arm_key or not key_may_send(command):
            text = " ".join(words[:2])
            raise CommandRefused(f"the arm guard refused '{text}': only the arm manager arms")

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
                raise RequestTimeout(f"no ack for '{command}' (request {number}) in {timeout:g} s")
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
            words = _guard_words(text)
            if needs_arm_key(text):
                raise CommandRefused(
                    f"the arm guard refused '{' '.join(words[:2])}' on the console"
                )
        self._send_line(text)

    def _send_line(self, line: str) -> int:
        with self._write_lock:
            if self._released:
                raise NotConnectedNotSent("the port is released for another program")
            if not self._connected:
                raise NotConnectedNotSent("the link is not connected")
            if self._reconnect_conn == self._conn_id:
                raise NotConnectedNotSent("the app closes the port for a new connection")
            sent_ns = self.clock.now_ns()
            if self.link_log is not None:
                self.link_log.write(sent_ns, SENT, line)
            try:
                self.transport.write_line(line)
            except WriteTimeout as exc:
                raise WriteStalled(str(exc)) from exc
            except TransportError as exc:
                raise LinkNotConnected(str(exc)) from exc
        return sent_ns

    # --- clock relation -------------------------------------------------------------------

    def measure_clock(self, tries: int | None = None) -> ClockRelation:
        """Measure the clock relation (section 7.2) and keep it. Blocks for some 10 ms.

        Raises ``LinkError`` if no ack arrived (``NoClockAck``) or the controller restarted
        meanwhile.
        """
        tries = tries or self._clock_tries
        with self._clock_lock:
            generation, boot = self._generation, self._boot
            samples: list[ClockSample] = []
            answered = False
            note = ""
            done = 0
            for _ in range(tries):
                done += 1
                try:
                    reply = self.request("clock", self._clock_timeout_s)
                except RequestTimeout:
                    continue
                except WriteStalled as exc:
                    note = f" ({exc})"
                    break  # each more try would wait for the time-out of the write
                answered = True
                if reply.ok and reply.ack.now_us is not None:
                    samples.append(ClockSample(reply.sent_ns, reply.received_ns, reply.ack.now_us))
            if answered:
                self._no_answer_count = 0
            if generation != self._generation:
                raise LinkError("the controller restarted during the clock measurement")
            if not samples:
                error = LinkError if answered else NoClockAck  # a refusal is an answer
                count = "1 try" if done == 1 else f"{done} tries"
                raise error(f"no clock ack in {count}{note}")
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
        if self._close_asked():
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

    def _close_asked(self) -> bool:
        """Close the port if the worker (no answer) or ``reconnect_now()`` asked for it. True
        if the port is closed now; the next step of the reader opens it."""
        conn_id = self._conn_id  # only the reader changes it
        if self._no_answer_conn == conn_id:
            # An old _wake must not shorten the wait. A stop, a release or a reconnect_now()
            # just before this line loses its _wake here, thus the check of the flags below.
            self._wake.clear()
            self._on_lost(f"{NO_ANSWER_REASON}: {self._no_answer_text}", no_answer=True)
            at_once = self._reconnect_conn == conn_id
            if not (at_once or self._released or self._stop.is_set()):
                self._wait_reconnect()
            return True
        if self._reconnect_conn == conn_id:  # it stays set: no write until the port is closed
            self._on_lost("a new connection on request")
            return True
        return False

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
            self._no_answer_count = 0
        self._emit(LinkConnected(self.clock.now_ns(), self.transport.name))
        self._tasks.put(("handshake", conn_id))
        return True

    def _on_lost(self, reason: str, emit: bool = True, *, no_answer: bool = False) -> None:
        """Close the port and fail the waiting requests. Reader thread only."""
        # No write lock here: the reader must not wait for a writer. A writer that passes the
        # check at the same moment gets a TransportError from the closed port.
        # _lock: the worker (_set_ready) must not make a closed link ready.
        with self._lock:
            was = self._connected
            self._connected = False
            self._ready.clear()
        self.transport.close()
        self._fail_pending(f"the link closed: {reason}")
        if was and emit:
            name = self.transport.name
            counts = self.transport.false_read_counts()
            self._emit(LinkDisconnected(self.clock.now_ns(), name, reason, no_answer, counts))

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
        with self._lock:
            self._no_answer_count = 0  # a hello is an answer, also after a restart
        if hello.proto is None or hello.proto < self._min_proto:
            self._refuse(hello, t_ns, "too_old")
        elif self._max_proto is not None and hello.proto > self._max_proto:
            self._refuse(hello, t_ns, "too_new")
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

    def _refuse(self, hello: Hello, t_ns: int, reason: RefusedReason) -> None:
        if reason == "too_new":
            rule = (
                f"The latest protocol version that this app knows is {self._max_proto}. "
                "Update the capture app, or load a firmware that this app knows. "
            )
        else:
            rule = (
                f"This app needs protocol version {self._min_proto} or later. "
                "Load the firmware again (firmware 0.4.0 or later). "
            )
        if hello.proto is None:
            found = f"The controller did not tell its protocol version (firmware {hello.fw})."
        else:
            found = f"The controller has protocol version {hello.proto} (firmware {hello.fw})."
        message = f"{found} {rule}The app does not use the port until you tell it to try again."
        self._refused = True
        self._emit(LinkRefused(t_ns, hello, message, reason))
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
            if self._no_answer_conn == conn_id:
                continue  # the reader closes this connection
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
        relation = self._measure_quietly(count=self._ready.is_set())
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
            self._measure_quietly(count=True)

    def _measure_quietly(self, *, count: bool) -> ClockRelation | None:
        """Measure. An error gives a ``LinkProblem``. With ``count``, a measurement without an
        ack is a failure for the detection of a controller that does not answer."""
        conn_id = self._conn_id
        try:
            return self.measure_clock()
        except LinkNotConnected:
            return None
        except LinkError as exc:
            self._emit(LinkProblem(self.clock.now_ns(), f"clock relation: {exc}"))
            if count and isinstance(exc, NoClockAck):
                self._count_no_answer(conn_id, str(exc))
            return None

    def _count_no_answer(self, conn_id: int, text: str) -> None:
        """Count one failure of ``conn_id``: a clock measurement or a handshake without an
        answer. After ``silent_after`` failures one after the other, the link is not ready and
        the reader gets the request to close the port. Worker thread only."""
        if self._silent_after is None:
            return
        with self._lock:
            if conn_id != self._conn_id or not self._connected:
                return
            self._no_answer_count += 1
            if self._no_answer_count < self._silent_after:
                return
            self._no_answer_text = f"{self._no_answer_count} failures in sequence, last: {text}"
            self._ready.clear()
            self._no_answer_conn = conn_id  # last: the reader reads it without the lock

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
            except WriteStalled as exc:
                self._no_hello(conn_id, f"no hello record after 'info' ({exc})")
                return
            except LinkNotConnected:
                return
            if self._hello_event.wait(self._hello_timeout_s):
                break
            if self._stop.is_set() or conn_id != self._conn_id or not self._connected:
                return
        else:
            self._no_hello(conn_id, "no hello record after 'info'")
            return
        hello = self._hello
        if hello is None or self._refused or conn_id != self._conn_id:
            return
        relation = None
        if (hello.proto or 0) >= 2:
            relation = self._measure_quietly(count=True)
            if relation is None:
                self._schedule_handshake_retry(conn_id)
                return
        self._set_ready(conn_id, relation)

    def _no_hello(self, conn_id: int, text: str) -> None:
        self._emit(LinkProblem(self.clock.now_ns(), text))
        self._count_no_answer(conn_id, text)
        self._schedule_handshake_retry(conn_id)

    def _schedule_handshake_retry(self, conn_id: int) -> None:
        if self._no_answer_conn == conn_id:
            return  # the reader closes this connection
        if not self._stop.is_set() and conn_id == self._conn_id and self._connected:
            self._handshake_retry = (time.monotonic() + self._reconnect_s, conn_id)

    def _set_ready(self, conn_id: int, relation: ClockRelation | None) -> None:
        """Complete the handshake of ``conn_id``, once. Worker thread only."""
        # _lock: the reader (_on_lost) must not close the link between the check and the set,
        # and LinkReady must be on the queue before the LinkDisconnected of this connection.
        with self._lock:
            hello = self._hello
            if (
                self._ready.is_set()
                or hello is None
                or self._refused
                or self._hello_conn_id != conn_id
                or conn_id != self._conn_id
                or conn_id == self._no_answer_conn
                or conn_id == self._reconnect_conn
                or not self._connected
            ):
                return
            if (hello.proto or 0) >= 2 and relation is None:
                return
            self._handshake_retry = None
            self._no_answer_count = 0
            self._ready.set()
            self._emit(LinkReady(self.clock.now_ns(), hello, relation))
