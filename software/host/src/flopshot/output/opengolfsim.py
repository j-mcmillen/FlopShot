"""OpenGolfSim Developer API TCP output.

OpenGolfSim port 3111 accepts newline-terminated JSON. This adapter sends
shots without allowing network work to stop the capture core.

The persistent worker (docs/opengolfsim-output.md, section 5) obeys these rules:

- After each loss of the connection (closed by OpenGolfSim, a read or write error, refused,
  timed out) the next connect waits. The first wait is ``reconnect_s``. Each further failure
  doubles the wait, up to ``reconnect_max_s`` (``RECONNECT_MAX_S``). A connection that lasted
  ``STABLE_CONNECTION_S`` or more resets the wait to ``reconnect_s``.
- The worker reports a change of the connection state only: one ``"connected"``, one
  ``"disconnected: <reason>"``. A failed attempt while the state is already "disconnected"
  gives no status.
- A shot never waits for the back-off. If there is no connection when the shot is next, the
  worker makes one connect attempt at once. If that attempt fails, or the connection is lost
  before the shot line is written, the shot is not sent (``"send failed (not sent): ..."``).
  Thus each shot causes at most one extra attempt, and the loop cannot spin.
- The socket is non-blocking. A connected, idle worker does not poll: it waits for data from
  OpenGolfSim and for its wake socket (at most ``IDLE_WAIT_S``). ``submit``,
  ``set_device_status`` and ``close`` write one byte to the wake socket (``_WakeSocket``), so
  the worker continues at once.
- Each wait during a connect, a write or the wait for an answer is at most ``IO_SLICE_S``, and
  the worker examines ``close()`` after each slice: it ends within about ``IO_SLICE_S`` after
  ``close()`` (a name look-up of a host name can take longer).

Both modes: the worker examines ``close()`` immediately before it writes a shot (after the
spacing wait, after the connect). The examination and the start of the write are under the lock
of ``close()``: after ``close()`` returns, no shot write starts. A shot that is not written for
this reason gets ``"send failed (not sent): output closed"``.

The identity of a shot: ``submit`` gives a token (the caller can give its own). Each shot gets
exactly one ``SendResult``: its kind (``SendKind``) and its text (``"sent..."``,
``"send failed..."``, or ``"send warning: queue full, ..."``). With ``on_shot_status`` the
result goes there with the token; without it, its text goes to ``on_status``, and the drop
warning names the token in its text. A reader uses the kind, never the start of the text.
"""

from __future__ import annotations

import contextlib
import errno
import json
import logging
import math
import numbers
import os
import select
import socket
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

log = logging.getLogger(__name__)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 3111
MAX_RESPONSE_BYTES = 65_536
MAX_ANSWER_CHARS = 200
"""The longest text of OpenGolfSim in a ``SendResult`` (``clean_text``)."""
DEFAULT_MAX_QUEUE = 16
MIN_MESSAGE_GAP_S = 0.05
RECONNECT_INTERVAL_S = 2.0
"""The first wait before a new connect after a loss of the connection (persistent mode)."""
RECONNECT_MAX_S = 15.0
"""The longest wait between two connect attempts: the back-off doubles up to this value."""
STABLE_CONNECTION_S = 5.0
"""A connection that lasted this time or more resets the back-off to ``reconnect_s``."""
IO_SLICE_S = 0.1
"""The longest single wait of a persistent worker that connects, writes or waits for an answer.
``close()`` takes effect within it."""
IDLE_WAIT_S = 1.0
"""The longest wait of a connected, idle worker. Data from OpenGolfSim and the wake socket end
the wait before. The system can drop a datagram: then new work waits for this time at most."""
WAKE_TEST_S = 0.2
"""The longest wait for the first byte of a new wake socket (normally some microseconds)."""

#: The ``connect_ex`` results of a non-blocking connect that is in progress.
_CONNECT_IN_PROGRESS = frozenset(
    {errno.EINPROGRESS, errno.EWOULDBLOCK, errno.EALREADY, 10035}  # 10035: WSAEWOULDBLOCK
)

DeviceState = Literal["ready", "busy"]
DEVICE_READY: DeviceState = "ready"
DEVICE_BUSY: DeviceState = "busy"


def validate_endpoint(host: str, port: int) -> tuple[str, int]:
    """Validate and normalize an OpenGolfSim ``(host, port)`` target."""
    if not isinstance(host, str):
        raise ValueError("host must be a string")
    clean_host = host.strip()
    if not clean_host:
        raise ValueError("host must not be empty")
    if not isinstance(port, int) or isinstance(port, bool):
        raise ValueError("port must be an integer")
    if not 1 <= port <= 65535:
        raise ValueError("port must be from 1 to 65535")
    return clean_host, port


def _validate_wait(timeout_s: float) -> float:
    if not isinstance(timeout_s, numbers.Real) or isinstance(timeout_s, bool):
        raise ValueError("timeout_s must be a number")
    wait_s = float(timeout_s)
    if not math.isfinite(wait_s):
        raise ValueError("timeout_s must be finite")
    if wait_s < 0:
        raise ValueError("timeout_s must not be negative")
    return wait_s


@dataclass(frozen=True, slots=True)
class OpenGolfSimShot:
    """Shot values in the units used by the OpenGolfSim FUSE API."""

    ball_speed_mph: float
    vertical_launch_angle_deg: float
    horizontal_launch_angle_deg: float = 0.0
    spin_speed_rpm: float = 0.0
    spin_axis_deg: float = 0.0

    def __post_init__(self) -> None:
        names = (
            "ball_speed_mph",
            "vertical_launch_angle_deg",
            "horizontal_launch_angle_deg",
            "spin_speed_rpm",
            "spin_axis_deg",
        )
        for name in names:
            value = getattr(self, name)
            if not isinstance(value, numbers.Real) or isinstance(value, bool):
                raise ValueError(f"{name} must be a number")
            if not math.isfinite(float(value)):
                raise ValueError(f"{name} must be finite")
        if self.ball_speed_mph < 0:
            raise ValueError("ball_speed_mph must not be negative")
        if self.spin_speed_rpm < 0:
            raise ValueError("spin_speed_rpm must not be negative")

    def to_payload(self) -> dict[str, object]:
        return {
            "type": "shot",
            "unit": "imperial",
            "shot": {
                "ballSpeed": float(self.ball_speed_mph),
                "verticalLaunchAngle": float(self.vertical_launch_angle_deg),
                "horizontalLaunchAngle": float(self.horizontal_launch_angle_deg),
                "spinSpeed": float(self.spin_speed_rpm),
                "spinAxis": float(self.spin_axis_deg),
            },
        }


class ShotRefused(ConnectionError):
    """OpenGolfSim answered and refused the shot (``Code`` or ``status`` 400 or more). The
    text is the reason that OpenGolfSim gave.

    It is a ``ConnectionError`` (and an ``OSError``) for the callers that catch these. The
    connection itself did not fail."""


class SendKind(StrEnum):
    """What happened to one shot (``SendResult``)."""

    SENT = "sent"
    """The shot line went out, and OpenGolfSim did not refuse it."""
    REFUSED = "refused"
    """OpenGolfSim refused the shot (``ShotRefused``)."""
    FAILED = "failed"
    """The shot is possibly in OpenGolfSim. Both modes: an answer that is not understood.
    Per-shot mode also: a connection that is reset or aborted, during the write too (in
    persistent mode this is ``NOT_SENT`` during the write and ``SENT`` after it). The bridge
    also: no outcome before the output closed."""
    NOT_SENT = "not_sent"
    """The shot line did not go out completely, for example because there is no connection. A
    fault during the write is included: each fault in persistent mode, and in per-shot mode
    each fault that is not a reset or an abort (for example a time-out). A part of the line is
    then possibly written."""
    CLOSED = "closed"
    """The shot was not sent because the output closed."""
    DROPPED = "dropped"
    """The shot was not sent because the queue was full."""


@dataclass(frozen=True, slots=True)
class SendResult:
    """The result of one send. ``text`` is the text for the user, for example
    ``"sent: shot echoed"``. ``answer`` is the answer of OpenGolfSim to a sent shot, for
    example ``"shot echoed"``; it is empty for the other kinds."""

    kind: SendKind
    text: str
    answer: str = ""

    @property
    def sent(self) -> bool:
        return self.kind is SendKind.SENT


def clean_text(value: object) -> str:
    """A text that comes from OpenGolfSim, as FlopShot keeps it: at most ``MAX_ANSWER_CHARS``
    characters (a longer text ends with "..."), and "?" for each character that UTF-8 cannot
    write (half of a surrogate pair)."""
    text = str(value).encode("utf-8", "replace").decode("utf-8")
    return text if len(text) <= MAX_ANSWER_CHARS else text[: MAX_ANSWER_CHARS - 3] + "..."


def _parse_server_line(raw: bytes) -> dict[str, object] | None:
    if len(raw) > MAX_RESPONSE_BYTES and not raw.endswith(b"\n"):
        raise ValueError("OpenGolfSim acknowledgement is too long")
    text = raw.decode("utf-8", errors="strict").strip()
    if not text:
        return None
    try:
        result = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError("OpenGolfSim returned invalid JSON") from exc
    if not isinstance(result, dict):
        raise ValueError("OpenGolfSim acknowledgement must be a JSON object")
    for key in ("Code", "status"):
        code = result.get(key)
        if (
            isinstance(code, numbers.Real)
            and not isinstance(code, bool)
            and math.isfinite(float(code))
            and code >= 400
        ):
            reason = (
                result.get("error")
                or result.get("Error")
                or result.get("Message")
                or result.get("message")
            )
            raise ShotRefused(clean_text(reason or "OpenGolfSim refused the shot"))
    return result


class _Lost(Exception):
    """The persistent connection is lost (the text is the reason)."""


class _Stop(Exception):
    """``close()`` was called: the persistent worker ends."""


class _ClosedBeforeWrite(RuntimeError):
    """``close()`` was called before the write of the shot started (per-shot mode)."""

    def __init__(self) -> None:
        super().__init__("OpenGolfSim output is closed")


#: The status reason of a shot that is not written because of ``close()``.
CLOSED_REASON = "output closed"

#: The errno values of a connect that has no answer (refused or timed out); Windows values too.
_NO_ANSWER_CODES = frozenset({errno.ECONNREFUSED, errno.ETIMEDOUT, 10060, 10061})


def _is_no_answer(exc: BaseException) -> bool:
    return isinstance(exc, (ConnectionRefusedError, TimeoutError)) or (
        isinstance(exc, OSError) and exc.errno in _NO_ANSWER_CODES
    )


def _is_shot_response(result: dict[str, object]) -> bool:
    return result.get("type") == "shot" or "Code" in result or "status" in result


#: The result of a sent shot that OpenGolfSim did not answer.
NO_ACKNOWLEDGEMENT = SendResult(SendKind.SENT, "sent (no acknowledgement)", "no acknowledgement")
_CLOSED = SendResult(SendKind.CLOSED, f"send failed (not sent): {CLOSED_REASON}")
_DROPPED = SendResult(SendKind.DROPPED, "send warning: queue full, dropped oldest queued shot")


def _not_sent(reason: object) -> SendResult:
    return SendResult(SendKind.NOT_SENT, f"send failed (not sent): {reason}")


def _refused(exc: ShotRefused) -> SendResult:
    return SendResult(SendKind.REFUSED, f"send failed: {exc}")


def _failed(exc: Exception) -> SendResult:
    return SendResult(SendKind.FAILED, f"send failed: {exc}")


def _sent_result(response: dict[str, object] | None) -> SendResult:
    if response is None:
        return NO_ACKNOWLEDGEMENT
    if response.get("type") == "shot":
        return SendResult(SendKind.SENT, "sent: shot echoed", "shot echoed")
    message = clean_text(
        response.get("Message")
        or response.get("message")
        or response.get("error")
        or response.get("Error")
        or "shot sent"
    )
    return SendResult(SendKind.SENT, f"sent: {message}", message)


class _WakeSocket:
    """A UDP socket on this computer that ends the ``select`` of the worker.

    ``select`` on Windows accepts only sockets, so a pipe is not possible. The socket is not
    connected, and it sends the byte to its own address: no ``connect`` call on any system
    (``socket.socketpair()`` makes a TCP connection on Windows). ``wake`` never waits: if the
    buffer is full, bytes that end the next ``select`` are there already. A byte from another
    program on this computer only gives one more turn of the loop.

    A new socket sends one byte to itself and waits ``WAKE_TEST_S`` at most for it. If the byte
    does not arrive (for example, security software blocks UDP), this is an ``OSError``: the
    worker then looks for new work each ``IO_SLICE_S``.
    """

    def __init__(self) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self._sock.bind(("127.0.0.1", 0))
            self._address = self._sock.getsockname()
            self._sock.settimeout(WAKE_TEST_S)
            self._sock.sendto(b"w", self._address)
            self._sock.recv(64)  # TimeoutError (an OSError): the byte did not arrive
            self._sock.setblocking(False)
        except OSError:
            self._sock.close()
            raise

    def fileno(self) -> int:
        """For ``select``."""
        return self._sock.fileno()

    def wake(self) -> None:
        with contextlib.suppress(OSError):  # for example BlockingIOError: the buffer is full
            self._sock.sendto(b"w", self._address)

    def clear(self) -> None:
        """Read the bytes that wait. Call it before the examination of the work: a change after
        this writes a new byte. The number of reads has a limit, so that another program cannot
        keep the worker here; bytes that stay end the next ``select``."""
        with contextlib.suppress(OSError):  # BlockingIOError: no more bytes
            for _ in range(1000):
                self._sock.recv(64)

    def close(self) -> None:
        self._sock.close()


class OpenGolfSimOutput:
    """Asynchronous line-delimited JSON client for OpenGolfSim port 3111.

    ``on_status``, ``on_shot_status`` and ``on_event`` may be invoked from the background
    worker thread or from the thread calling ``submit()`` or ``close()``; callers must keep
    callbacks thread-safe and non-blocking.

    ``on_shot_status(token, result)``: the one ``SendResult`` of each shot, with the token of
    ``submit``. Without it, the text of the result goes to ``on_status``.
    """

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        *,
        timeout_s: float = 2.0,
        persistent: bool = False,
        max_queue: int | None = DEFAULT_MAX_QUEUE,
        reconnect_s: float = RECONNECT_INTERVAL_S,
        reconnect_max_s: float = RECONNECT_MAX_S,
        initial_device_status: DeviceState | None = None,
        on_status: Callable[[str], None] | None = None,
        on_event: Callable[[dict[str, object]], None] | None = None,
        on_shot_status: Callable[[object, SendResult], None] | None = None,
    ) -> None:
        clean_host, clean_port = validate_endpoint(host, port)
        if not isinstance(timeout_s, numbers.Real) or isinstance(timeout_s, bool):
            raise ValueError("timeout_s must be a number")
        if not math.isfinite(float(timeout_s)) or timeout_s <= 0:
            raise ValueError("timeout_s must be finite and positive")
        if max_queue is not None and (
            not isinstance(max_queue, int) or isinstance(max_queue, bool) or max_queue < 1
        ):
            raise ValueError("max_queue must be a positive integer or None")
        if not isinstance(reconnect_s, numbers.Real) or isinstance(reconnect_s, bool):
            raise ValueError("reconnect_s must be a number")
        if not math.isfinite(float(reconnect_s)) or reconnect_s <= 0:
            raise ValueError("reconnect_s must be finite and positive")
        if not isinstance(reconnect_max_s, numbers.Real) or isinstance(reconnect_max_s, bool):
            raise ValueError("reconnect_max_s must be a number")
        if not math.isfinite(float(reconnect_max_s)) or reconnect_max_s < reconnect_s:
            raise ValueError("reconnect_max_s must be finite and not less than reconnect_s")
        if initial_device_status is not None and initial_device_status not in (
            DEVICE_READY,
            DEVICE_BUSY,
        ):
            raise ValueError("initial_device_status must be 'ready', 'busy', or None")

        self.host = clean_host
        self.port = clean_port
        self.timeout_s = float(timeout_s)
        self.persistent = persistent
        self.max_queue = max_queue
        self.reconnect_s = float(reconnect_s)
        self.reconnect_max_s = float(reconnect_max_s)
        self.on_status = on_status
        self.on_event = on_event
        self.on_shot_status = on_shot_status

        self._lock = threading.Lock()
        self._wake = threading.Condition(self._lock)
        #: The wake socket of the persistent worker, from its start to its end. Use it only
        #: with the lock held (the worker itself: also without it).
        self._wake_socket: _WakeSocket | None = None
        #: The queued shots, each with its token.
        self._shots: deque[tuple[object, OpenGolfSimShot]] = deque()
        self._submitted_seq = 0
        self._processed_seq = 0
        self._closed = False
        self._thread: threading.Thread | None = None
        self._device_status: DeviceState | None = (
            initial_device_status
            if initial_device_status is not None
            else (DEVICE_READY if persistent else None)
        )
        self._device_dirty = self._device_status is not None

    def start(self) -> None:
        """Start the background worker explicitly (useful for persistent mode)."""
        with self._lock:
            self._ensure_worker()

    def _ensure_worker(self) -> None:
        if self._closed:
            raise RuntimeError("OpenGolfSim output is closed")
        if self._thread is None:
            self._thread = threading.Thread(
                target=self._run,
                name="flopshot-opengolfsim",
                daemon=True,
            )
            self._thread.start()

    def _wake_worker_locked(self) -> None:
        """Tell the worker that there is new work or that the output is closed (the caller holds
        the lock). The worker waits on the condition or, with a connection, in ``select``."""
        self._wake.notify_all()
        if self._wake_socket is not None:
            self._wake_socket.wake()

    def set_device_status(self, status: DeviceState) -> None:
        """Queue a ``{"type":"device","status":...}`` update (persistent mode)."""
        if status not in (DEVICE_READY, DEVICE_BUSY):
            raise ValueError("device status must be 'ready' or 'busy'")
        with self._lock:
            if self._closed:
                return
            if self._device_status != status:
                self._device_status = status
                self._device_dirty = True
                if self.persistent:
                    self._ensure_worker()
                self._wake_worker_locked()

    def submit(self, shot: OpenGolfSimShot, *, token: object = None) -> object:
        """Queue a shot and return its token. This method does not wait for network work.

        ``token``: the identity of the shot in its status (``on_shot_status``). Without it,
        the token is the sequence number of the shot (1, 2, ...). A caller that gives tokens
        gives one to each shot, and each token is different."""
        if not isinstance(shot, OpenGolfSimShot):
            raise TypeError("shot must be an OpenGolfSimShot")
        dropped: object = None
        has_dropped = False
        with self._lock:
            self._ensure_worker()
            if self.max_queue is not None and len(self._shots) >= self.max_queue:
                dropped, _ = self._shots.popleft()
                has_dropped = True
                self._processed_seq += 1
            self._submitted_seq += 1
            if token is None:
                token = self._submitted_seq
            self._shots.append((token, shot))
            self._wake_worker_locked()
        if has_dropped:
            self._shot_status(dropped, _DROPPED)
        return token

    def flush(self, timeout_s: float = 2.0) -> bool:
        """Wait until all previously submitted shots finish sending."""
        wait_s = _validate_wait(timeout_s)
        deadline = time.monotonic() + wait_s
        with self._lock:
            if self._closed:
                raise RuntimeError("OpenGolfSim output is closed")
            if self._thread is None:
                return True
            target = self._submitted_seq
            while self._processed_seq < target and not self._closed:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._wake.wait(remaining)
            return self._processed_seq >= target

    def close(self, timeout_s: float | None = None) -> bool:
        """Drop unstarted queued shots, stop the worker, and wait for exit.

        ``timeout_s`` is the longest wait for the worker (``0``: no wait; the worker is a
        daemon thread and ends by itself: in persistent mode within about ``IO_SLICE_S``, in
        per-shot mode after the send that runs, at most about two times ``timeout_s`` of the
        output). Returns True if the worker thread is stopped (or was never started).
        """
        raw_wait = max(2.0, self.timeout_s * 2.0 + 0.5) if timeout_s is None else timeout_s
        wait_s = _validate_wait(raw_wait)
        with self._lock:
            already_closed = self._closed
            self._closed = True
            dropped = self._take_all_locked()
            thread = self._thread
            self._wake_worker_locked()
        self._report_closed(dropped)
        if thread is None:
            if not already_closed:
                self._status("closed")
            return True
        thread.join(wait_s)
        return not thread.is_alive()

    def send_now(self, shot: OpenGolfSimShot) -> dict[str, object] | None:
        """Send one shot synchronously and read an optional JSON response.

        ``ShotRefused`` if OpenGolfSim refuses the shot, ``ValueError`` if its answer is not
        understood (the shot line went out), another ``OSError`` if the connection failed."""
        with self._lock:
            if self._closed:
                raise RuntimeError("OpenGolfSim output is closed")
        if not isinstance(shot, OpenGolfSimShot):
            raise TypeError("shot must be an OpenGolfSimShot")
        return self._send_now(shot)

    def _send_now(self, shot: OpenGolfSimShot) -> dict[str, object] | None:
        """Internal single-shot sender. After the connect, the write starts only if
        ``close()`` was not called (``_ClosedBeforeWrite``)."""
        data = (json.dumps(shot.to_payload(), separators=(",", ":")) + "\n").encode("utf-8")
        with socket.create_connection((self.host, self.port), timeout=self.timeout_s) as sock:
            sock.settimeout(self.timeout_s)
            with self._lock:
                # The examination of close() and the start of the write: one step under the
                # lock (a short line on a new connection goes in one send, without a wait).
                if self._closed:
                    raise _ClosedBeforeWrite
                sent = sock.send(data)
            if sent < len(data):
                sock.sendall(data[sent:])
            deadline = time.monotonic() + self.timeout_s
            with sock.makefile("rb") as response_file:
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return None
                    sock.settimeout(remaining)
                    try:
                        raw = response_file.readline(MAX_RESPONSE_BYTES + 1)
                    except TimeoutError:
                        return None
                    if not raw:
                        return None
                    result = _parse_server_line(raw)
                    if result is None:
                        continue
                    if _is_shot_response(result):
                        return result
                    self._emit_event(result)

    def _status(self, text: str) -> None:
        if self.on_status is not None:
            with contextlib.suppress(Exception):
                self.on_status(text)

    def _shot_status(self, token: object, result: SendResult) -> None:
        """The one result of the shot ``token``."""
        if self.on_shot_status is not None:
            with contextlib.suppress(Exception):
                self.on_shot_status(token, result)
        elif result.kind is SendKind.DROPPED:
            self._status(f"{result.text} {token} (not sent)")
        else:
            self._status(result.text)

    def _take_all_locked(self) -> list[object]:
        """Empty the queue (the caller holds the lock): the tokens of the shots taken."""
        tokens = [token for token, _ in self._shots]
        self._shots.clear()
        self._processed_seq = self._submitted_seq
        self._wake.notify_all()
        return tokens

    def _report_closed(self, tokens: list[object]) -> None:
        for token in tokens:
            self._shot_status(token, _CLOSED)

    def _no_answer_text(self, exc: BaseException) -> str:
        """The user text of a connect that fails. A connect without an answer (refused, timed
        out) says what to examine; the technical reason follows in brackets."""
        reason = _reason(exc)
        log.debug("opengolfsim: connect to %s:%s failed: %r", self.host, self.port, exc)
        if _is_no_answer(exc):
            return f"no answer from {self.host}:{self.port} (is OpenGolfSim running?) [{reason}]"
        return reason

    def _emit_event(self, event: dict[str, object]) -> None:
        if self.on_event is not None:
            with contextlib.suppress(Exception):
                self.on_event(event)

    def _run(self) -> None:
        if self.persistent:
            self._run_persistent()
        else:
            self._run_per_shot()

    def _run_per_shot(self) -> None:
        self._status("not connected")
        while True:
            with self._lock:
                while not self._shots and not self._closed:
                    self._wake.wait()
                if self._closed:
                    dropped = self._take_all_locked()
                    break
                token, job = self._shots.popleft()
            try:
                response = self._send_now(job)
                self._shot_status(token, _sent_result(response))
            except _ClosedBeforeWrite:
                self._shot_status(token, _CLOSED)
            except ShotRefused as exc:
                self._shot_status(token, _refused(exc))
            except OSError as exc:
                if isinstance(exc, ConnectionRefusedError) or (
                    not isinstance(exc, ConnectionError) and _is_no_answer(exc)
                ):
                    self._shot_status(token, _not_sent(self._no_answer_text(exc)))
                elif isinstance(exc, ConnectionError):
                    # Reset or aborted, possibly after the write.
                    self._shot_status(token, _failed(exc))
                else:
                    self._shot_status(token, _not_sent(exc))
            except ValueError as exc:
                self._shot_status(token, _failed(exc))
            finally:
                with self._lock:
                    self._processed_seq += 1
                    self._wake.notify_all()
        self._report_closed(dropped)
        self._status("closed")

    def _run_persistent(self) -> None:
        self._status("not connected")
        sock: socket.socket | None = None
        recv_buf = bytearray()
        last_write_t = 0.0
        next_connect_t = 0.0
        failures = 0  # connect failures and losses since the last stable connection
        connected_t = 0.0
        reported_down = False  # "disconnected" was reported since the last "connected"
        head_attempt = False  # the next shot used its one connect attempt
        device_sent: DeviceState | None = None  # the last device status on this connection
        try:
            wake = _WakeSocket()
        except OSError as exc:  # the worker continues, and looks for new work each IO_SLICE_S
            log.warning("opengolfsim: no wake socket: %s", exc)
            wake = None
        with self._lock:  # work that came before this is seen in the first turn of the loop
            self._wake_socket = wake
        try:
            while True:
                with self._lock:
                    if self._closed:
                        break
                    has_shot = bool(self._shots)
                    has_device = self._device_dirty and self._device_status is not None

                if sock is None:
                    now = time.monotonic()
                    if now < next_connect_t:
                        if not has_shot:
                            with self._lock:
                                if not self._closed and not self._shots:
                                    self._wake.wait(next_connect_t - now)
                            continue
                        if head_attempt:
                            # The shot had its attempt and the connection did not hold.
                            head_attempt = False
                            self._drop_head_shot("no connection to OpenGolfSim")
                            continue
                    head_attempt = has_shot
                    try:
                        sock = self._connect()
                    except OSError as exc:
                        failures += 1
                        next_connect_t = time.monotonic() + self._backoff(failures)
                        reason = self._no_answer_text(exc)
                        if has_shot:
                            head_attempt = False
                            self._drop_head_shot(reason)
                        if not reported_down:
                            reported_down = True
                            self._status(f"disconnected: {reason}")
                        continue
                    connected_t = time.monotonic()
                    recv_buf.clear()
                    last_write_t = 0.0
                    reported_down = False
                    device_sent = None
                    with self._lock:
                        if self._device_status is not None:
                            self._device_dirty = True
                    self._status("connected")
                    continue

                try:
                    # Take the server events that arrived before a write.
                    self._drain_readable(sock, recv_buf)
                    if has_device:
                        with self._lock:
                            status_val = self._device_status
                            self._device_dirty = False
                        if status_val is not None and status_val != device_sent:
                            device_sent = status_val
                            last_write_t = self._send_device(sock, status_val, last_write_t)
                        continue

                    with self._lock:
                        if self._closed:
                            continue
                        job = self._shots.popleft() if self._shots else None
                    if job is not None:
                        head_attempt = False
                        token, shot = job
                        try:
                            last_write_t = self._send_persistent_shot(
                                sock, recv_buf, token, shot, last_write_t
                            )
                        finally:
                            with self._lock:
                                self._processed_seq += 1
                                self._wake.notify_all()
                        continue

                    # Idle: wait for data from OpenGolfSim or for new work (the wake socket).
                    waits = [sock] if wake is None else [sock, wake]
                    longest = IO_SLICE_S if wake is None else IDLE_WAIT_S
                    try:
                        readable, _, _ = select.select(waits, [], [], longest)
                    except (OSError, ValueError) as exc:
                        raise _Lost(_reason(exc)) from exc
                    if wake is not None and wake in readable:
                        wake.clear()  # before the loop examines the work
                    if sock in readable:
                        self._drain_readable(sock, recv_buf)
                except _Lost as lost:
                    self._close_socket(sock)
                    sock = None
                    if time.monotonic() - connected_t >= STABLE_CONNECTION_S:
                        failures = 0
                    failures += 1
                    next_connect_t = time.monotonic() + self._backoff(failures)
                    if not reported_down:
                        reported_down = True
                        self._status(f"disconnected: {lost}")
        except _Stop:
            pass
        finally:
            self._close_socket(sock)
            with self._lock:
                self._wake_socket = None  # no caller uses it after this
                dropped = self._take_all_locked()
            if wake is not None:
                wake.close()
            self._report_closed(dropped)
            self._status("closed")

    def _backoff(self, failures: int) -> float:
        """The wait before the next connect after ``failures`` failures in a row."""
        return min(self.reconnect_s * 2.0 ** max(0, min(failures - 1, 30)), self.reconnect_max_s)

    def _drop_head_shot(self, reason: str) -> None:
        """The next shot is not sent: there is no connection."""
        with self._lock:
            if not self._shots:
                return
            token, _ = self._shots.popleft()
            self._processed_seq += 1
            self._wake.notify_all()
        self._shot_status(token, _not_sent(reason))

    def _check_stop(self) -> None:
        with self._lock:
            if self._closed:
                raise _Stop

    def _connect(self) -> socket.socket:
        """A non-blocking connect with waits of at most ``IO_SLICE_S``. ``OSError`` if it
        fails, ``_Stop`` after ``close()``."""
        infos = socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM)
        last: OSError = OSError("no address")
        for family, kind, proto, _name, address in infos:
            self._check_stop()
            sock = socket.socket(family, kind, proto)
            try:
                sock.setblocking(False)
                code = sock.connect_ex(address)
                deadline = time.monotonic() + self.timeout_s
                while code in _CONNECT_IN_PROGRESS:
                    self._check_stop()
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("timed out")
                    _, writable, failed = select.select(
                        [], [sock], [sock], min(IO_SLICE_S, remaining)
                    )
                    if writable or failed:
                        code = sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                if code != 0:
                    raise OSError(code, _error_text(code))
                return sock
            except (OSError, _Stop) as exc:
                self._close_socket(sock)
                if isinstance(exc, _Stop):
                    raise
                last = exc
        raise last

    def _wait_io(self, sock: socket.socket, *, write: bool, deadline: float) -> bool:
        """Wait until ``sock`` is readable (or writable) or ``deadline``: False at the
        deadline. ``_Stop`` after ``close()``; ``_Lost`` for a socket error."""
        while True:
            self._check_stop()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            try:
                if write:
                    _, ready, _ = select.select([], [sock], [], min(IO_SLICE_S, remaining))
                else:
                    ready, _, _ = select.select([sock], [], [], min(IO_SLICE_S, remaining))
            except (OSError, ValueError) as exc:
                raise _Lost(_reason(exc)) from exc
            if ready:
                return True

    def _write_line(self, sock: socket.socket, data: bytes) -> None:
        """Write all of ``data`` within ``timeout_s``. ``_Lost`` if it fails. ``_Stop`` if
        ``close()`` was called before the write started: the examination and the first
        (non-blocking) send are one step under the lock."""
        view = memoryview(data)
        deadline = time.monotonic() + self.timeout_s
        first = True
        while view:
            try:
                if first:
                    first = False
                    with self._lock:
                        if self._closed:
                            raise _Stop
                        sent = sock.send(view)
                else:
                    sent = sock.send(view)
            except BlockingIOError:
                sent = 0
            except OSError as exc:
                raise _Lost(_reason(exc)) from exc
            view = view[sent:]
            if view and not self._wait_io(sock, write=True, deadline=deadline):
                raise _Lost("write timed out")

    def _recv(self, sock: socket.socket) -> bytes | None:
        """One non-blocking read: the data (``b""``: closed by OpenGolfSim), or None if no
        data waits. ``_Lost`` for a socket error."""
        try:
            return sock.recv(4096)
        except BlockingIOError:
            return None
        except OSError as exc:
            raise _Lost(_reason(exc)) from exc

    def _space_write(self, last_write_t: float) -> None:
        gap = MIN_MESSAGE_GAP_S - (time.monotonic() - last_write_t)
        if gap > 0:
            time.sleep(gap)

    def _send_device(self, sock: socket.socket, status: DeviceState, last_write_t: float) -> float:
        self._space_write(last_write_t)
        line = json.dumps({"type": "device", "status": status}, separators=(",", ":")) + "\n"
        self._write_line(sock, line.encode("utf-8"))
        return time.monotonic()

    def _send_persistent_shot(
        self,
        sock: socket.socket,
        recv_buf: bytearray,
        token: object,
        shot: OpenGolfSimShot,
        last_write_t: float,
    ) -> float:
        """Send one shot and read its answer. Gives exactly one ``SendResult`` of the
        shot. ``_Lost`` if the connection is lost, ``_Stop`` after ``close()``
        (both after the result)."""
        self._space_write(last_write_t)
        line = json.dumps(shot.to_payload(), separators=(",", ":")) + "\n"
        try:
            # _write_line examines close() after the spacing wait, immediately before the write.
            self._write_line(sock, line.encode("utf-8"))
        except _Lost as lost:
            self._shot_status(token, _not_sent(lost))
            raise
        except _Stop:
            self._shot_status(token, _CLOSED)
            raise
        written_t = time.monotonic()
        try:
            response, closed_by_peer = self._read_shot_response(
                sock, recv_buf, written_t + self.timeout_s
            )
        except ValueError as exc:
            self._shot_status(token, _failed(exc))
            raise _Lost(f"answer not understood ({exc})") from exc
        except ShotRefused as exc:  # the connection stays
            self._shot_status(token, _refused(exc))
            return written_t
        except (_Lost, _Stop):
            self._shot_status(token, NO_ACKNOWLEDGEMENT)
            raise
        self._shot_status(token, _sent_result(response))
        if closed_by_peer:
            raise _Lost("closed by OpenGolfSim")
        return written_t

    def _read_shot_response(
        self,
        sock: socket.socket,
        recv_buf: bytearray,
        deadline: float,
    ) -> tuple[dict[str, object] | None, bool]:
        while True:
            line, overflow = _pop_line(recv_buf)
            if overflow:
                recv_buf.clear()
                raise ValueError("OpenGolfSim acknowledgement is too long")
            if line is not None:
                parsed = _parse_server_line(line)
                if parsed is None:
                    continue
                if _is_shot_response(parsed):
                    return parsed, False
                self._emit_event(parsed)
                continue
            if not self._wait_io(sock, write=False, deadline=deadline):
                return None, False
            chunk = self._recv(sock)
            if chunk is None:
                continue
            if not chunk:
                if recv_buf:
                    parsed = _parse_server_line(bytes(recv_buf))
                    recv_buf.clear()
                    if parsed is not None:
                        if _is_shot_response(parsed):
                            return parsed, True
                        self._emit_event(parsed)
                return None, True
            recv_buf.extend(chunk)
            if len(recv_buf) > MAX_RESPONSE_BYTES and b"\n" not in recv_buf:
                recv_buf.clear()
                raise ValueError("OpenGolfSim acknowledgement is too long")

    def _drain_readable(self, sock: socket.socket, recv_buf: bytearray) -> None:
        """Give the events of the lines in the buffer (``_read_shot_response`` can leave lines
        after the answer of a shot, issue #601), then read the data that waits now (no wait) and
        give its events. ``_Lost`` if the connection is closed or a line is too long."""
        self._take_events(recv_buf)
        while True:
            chunk = self._recv(sock)
            if chunk is None:
                return
            if not chunk:
                # A last message without a line end. A part of a message is ignored.
                with contextlib.suppress(ValueError, ConnectionError):
                    parsed = _parse_server_line(bytes(recv_buf))
                    if parsed is not None:
                        self._emit_event(parsed)
                recv_buf.clear()
                raise _Lost("closed by OpenGolfSim")
            recv_buf.extend(chunk)
            self._take_events(recv_buf)

    def _take_events(self, recv_buf: bytearray) -> None:
        """Give the event of each complete line of the buffer and remove the line. ``_Lost`` if
        a line is too long."""
        while True:
            line, overflow = _pop_line(recv_buf)
            if overflow:
                recv_buf.clear()
                raise _Lost("response line too long")
            if line is None:
                return
            try:
                parsed = _parse_server_line(line)
            except (ValueError, ConnectionError) as exc:
                self._status(f"event error: {exc}")
                continue
            if parsed is not None:
                self._emit_event(parsed)

    @staticmethod
    def _close_socket(sock: socket.socket | None) -> None:
        if sock is not None:
            with contextlib.suppress(OSError):
                sock.close()


#: Texts of Winsock error numbers that ``os.strerror`` does not know.
_WINSOCK_TEXT = {
    10051: "network unreachable",
    10060: "timed out",
    10061: "connection refused",
    10065: "no route to host",
}


def _error_text(code: int) -> str:
    if code == errno.ECONNREFUSED:
        return "connection refused"
    return _WINSOCK_TEXT.get(code) or os.strerror(code)


def _reason(exc: BaseException) -> str:
    """A short text of a socket error for a status."""
    if isinstance(exc, TimeoutError):
        return "timed out"
    if isinstance(exc, ConnectionRefusedError):
        return "connection refused"
    if isinstance(exc, OSError) and exc.strerror:
        return str(exc.strerror)
    return str(exc) or type(exc).__name__


def _pop_line(buf: bytearray) -> tuple[bytes | None, bool]:
    idx = buf.find(b"\n")
    if idx < 0:
        return None, len(buf) > MAX_RESPONSE_BYTES
    line = bytes(buf[: idx + 1])
    del buf[: idx + 1]
    if len(line) > MAX_RESPONSE_BYTES:
        return None, True
    return line, False
