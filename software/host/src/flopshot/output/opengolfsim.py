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
- The socket is non-blocking. Each wait of the worker is at most ``IO_SLICE_S``, and the worker
  examines ``close()`` after each slice: it ends within about ``IO_SLICE_S`` after ``close()``
  (a name look-up of a host name can take longer).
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
from typing import Literal

log = logging.getLogger(__name__)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 3111
MAX_RESPONSE_BYTES = 65_536
DEFAULT_MAX_QUEUE = 16
MIN_MESSAGE_GAP_S = 0.05
RECONNECT_INTERVAL_S = 2.0
"""The first wait before a new connect after a loss of the connection (persistent mode)."""
RECONNECT_MAX_S = 15.0
"""The longest wait between two connect attempts: the back-off doubles up to this value."""
STABLE_CONNECTION_S = 5.0
"""A connection that lasted this time or more resets the back-off to ``reconnect_s``."""
IO_SLICE_S = 0.1
"""The longest single wait of the persistent worker. ``close()`` takes effect within it."""
IDLE_POLL_S = 0.05
"""The wait of a connected, idle worker for data from OpenGolfSim or for a new shot."""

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
            raise ConnectionError(str(reason or "OpenGolfSim refused the shot"))
    return result


class _Lost(Exception):
    """The persistent connection is lost (the text is the reason)."""


class _Stop(Exception):
    """``close()`` was called: the persistent worker ends."""


def _is_shot_response(result: dict[str, object]) -> bool:
    return result.get("type") == "shot" or "Code" in result or "status" in result


def _format_sent_status(response: dict[str, object] | None) -> str:
    if response is None:
        return "sent (no acknowledgement)"
    if response.get("type") == "shot":
        return "sent: shot echoed"
    message = (
        response.get("Message")
        or response.get("message")
        or response.get("error")
        or response.get("Error")
        or "shot sent"
    )
    return f"sent: {message}"


class OpenGolfSimOutput:
    """Asynchronous line-delimited JSON client for OpenGolfSim port 3111.

    ``on_status`` and ``on_event`` may be invoked from the background worker
    thread or from the thread calling ``close()``; callers must keep callbacks
    thread-safe and non-blocking.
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

        self._lock = threading.Lock()
        self._wake = threading.Condition(self._lock)
        self._shots: deque[OpenGolfSimShot] = deque()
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
                self._wake.notify_all()

    def submit(self, shot: OpenGolfSimShot) -> None:
        """Queue a shot. This method does not wait for network work."""
        if not isinstance(shot, OpenGolfSimShot):
            raise TypeError("shot must be an OpenGolfSimShot")
        dropped = False
        with self._lock:
            self._ensure_worker()
            if self.max_queue is not None and len(self._shots) >= self.max_queue:
                self._shots.popleft()
                self._processed_seq += 1
                dropped = True
            self._shots.append(shot)
            self._submitted_seq += 1
            self._wake.notify_all()
        if dropped:
            self._status("send warning: queue full, dropped oldest queued shot")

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
            self._shots.clear()
            self._processed_seq = self._submitted_seq
            thread = self._thread
            self._wake.notify_all()
        if thread is None:
            if not already_closed:
                self._status("closed")
            return True
        thread.join(wait_s)
        return not thread.is_alive()

    def send_now(self, shot: OpenGolfSimShot) -> dict[str, object] | None:
        """Send one shot synchronously and read an optional JSON response."""
        with self._lock:
            if self._closed:
                raise RuntimeError("OpenGolfSim output is closed")
        if not isinstance(shot, OpenGolfSimShot):
            raise TypeError("shot must be an OpenGolfSimShot")
        return self._send_now(shot)

    def _send_now(self, shot: OpenGolfSimShot) -> dict[str, object] | None:
        """Internal single-shot sender without the public closed-state guard."""
        line = json.dumps(shot.to_payload(), separators=(",", ":")) + "\n"
        with socket.create_connection((self.host, self.port), timeout=self.timeout_s) as sock:
            sock.settimeout(self.timeout_s)
            sock.sendall(line.encode("utf-8"))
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
                    self._shots.clear()
                    self._processed_seq = self._submitted_seq
                    self._wake.notify_all()
                    break
                job = self._shots.popleft()
            try:
                response = self._send_now(job)
                self._status(_format_sent_status(response))
            except (ValueError, ConnectionError) as exc:
                self._status(f"send failed: {exc}")
            except OSError as exc:
                self._status(f"send failed (not sent): {exc}")
            finally:
                with self._lock:
                    self._processed_seq += 1
                    self._wake.notify_all()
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
                        reason = _reason(exc)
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
                        if status_val is not None:
                            last_write_t = self._send_device(sock, status_val, last_write_t)
                        continue

                    with self._lock:
                        if self._closed:
                            continue
                        job = self._shots.popleft() if self._shots else None
                    if job is not None:
                        head_attempt = False
                        try:
                            last_write_t = self._send_persistent_shot(
                                sock, recv_buf, job, last_write_t
                            )
                        finally:
                            with self._lock:
                                self._processed_seq += 1
                                self._wake.notify_all()
                        continue

                    # Idle: wait a short time for data from OpenGolfSim; a new shot is taken
                    # within IDLE_POLL_S.
                    try:
                        readable, _, _ = select.select([sock], [], [], IDLE_POLL_S)
                    except (OSError, ValueError) as exc:
                        raise _Lost(_reason(exc)) from exc
                    if readable:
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
                self._shots.clear()
                self._processed_seq = self._submitted_seq
                self._wake.notify_all()
            self._status("closed")

    def _backoff(self, failures: int) -> float:
        """The wait before the next connect after ``failures`` failures in a row."""
        return min(self.reconnect_s * 2.0 ** max(0, min(failures - 1, 30)), self.reconnect_max_s)

    def _drop_head_shot(self, reason: str) -> None:
        """The next shot is not sent: there is no connection."""
        with self._lock:
            if not self._shots:
                return
            self._shots.popleft()
            self._processed_seq += 1
            self._wake.notify_all()
        self._status(f"send failed (not sent): {reason}")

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
        """Write all of ``data`` within ``timeout_s``. ``_Lost`` if it fails."""
        view = memoryview(data)
        deadline = time.monotonic() + self.timeout_s
        while view:
            try:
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
        shot: OpenGolfSimShot,
        last_write_t: float,
    ) -> float:
        """Send one shot and read its answer. Gives exactly one status of the shot ("sent..."
        or "send failed..."). ``_Lost`` if the connection is lost (after the status)."""
        self._space_write(last_write_t)
        line = json.dumps(shot.to_payload(), separators=(",", ":")) + "\n"
        try:
            self._write_line(sock, line.encode("utf-8"))
        except _Lost as lost:
            self._status(f"send failed (not sent): {lost}")
            raise
        written_t = time.monotonic()
        try:
            response, closed_by_peer = self._read_shot_response(
                sock, recv_buf, written_t + self.timeout_s
            )
        except ValueError as exc:
            self._status(f"send failed: {exc}")
            raise _Lost(f"answer not understood ({exc})") from exc
        except ConnectionError as exc:
            # A refusal of the shot (status 400 or more): the connection stays.
            self._status(f"send failed: {exc}")
            return written_t
        except _Lost:
            self._status("sent (no acknowledgement)")
            raise
        self._status(_format_sent_status(response))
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
        """Read the data that waits now (no wait) and give its events. ``_Lost`` if the
        connection is closed or a line is too long."""
        while True:
            chunk = self._recv(sock)
            if chunk is None:
                return
            if not chunk:
                raise _Lost("closed by OpenGolfSim")
            recv_buf.extend(chunk)
            if len(recv_buf) > MAX_RESPONSE_BYTES and b"\n" not in recv_buf:
                recv_buf.clear()
                raise _Lost("response line too long")
            while True:
                line, overflow = _pop_line(recv_buf)
                if overflow:
                    recv_buf.clear()
                    raise _Lost("response line too long")
                if line is None:
                    break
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
