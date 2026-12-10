"""OpenGolfSim Developer API TCP output.

OpenGolfSim port 3111 accepts newline-terminated JSON. This adapter sends
shots without allowing network work to stop the capture core.
"""

from __future__ import annotations

import contextlib
import json
import logging
import math
import numbers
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

        Returns True if the worker thread is stopped (or was never started).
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
        try:
            while True:
                with self._lock:
                    if self._closed:
                        self._shots.clear()
                        self._processed_seq = self._submitted_seq
                        self._wake.notify_all()
                        break
                    has_shot = bool(self._shots)
                    has_device = self._device_dirty and self._device_status is not None

                if sock is None:
                    now = time.monotonic()
                    if not has_shot and now < next_connect_t:
                        with self._lock:
                            if not self._closed and not self._shots:
                                self._wake.wait(min(0.2, next_connect_t - now))
                        continue
                    try:
                        sock = socket.create_connection(
                            (self.host, self.port), timeout=self.timeout_s
                        )
                        sock.settimeout(self.timeout_s)
                        recv_buf.clear()
                        last_write_t = 0.0
                        with self._lock:
                            if self._device_status is not None:
                                self._device_dirty = True
                        self._status("connected")
                    except OSError as exc:
                        next_connect_t = time.monotonic() + self.reconnect_s
                        if has_shot:
                            with self._lock:
                                if self._shots:
                                    self._shots.popleft()
                                    self._processed_seq += 1
                                    self._wake.notify_all()
                            self._status(f"send failed (not sent): {exc}")
                        else:
                            self._status(f"disconnected: {exc}")
                        continue

                # Drain any already-arrived server events before writing.
                sock, closed_by_peer = self._drain_readable(sock, recv_buf)
                if closed_by_peer:
                    continue

                if has_device:
                    with self._lock:
                        status_val = self._device_status
                        self._device_dirty = False
                    if status_val is not None:
                        sock, last_write_t = self._send_device(sock, status_val, last_write_t)
                    continue

                with self._lock:
                    if self._closed:
                        continue
                    job = self._shots.popleft() if self._shots else None

                if job is not None:
                    sock, last_write_t = self._send_persistent_shot(
                        sock, recv_buf, job, last_write_t
                    )
                    with self._lock:
                        self._processed_seq += 1
                        self._wake.notify_all()
                    continue

                # Idle: wait up to 50 ms on socket readability or wake immediately on queue change.
                try:
                    readable, _, _ = select.select([sock], [], [], 0.05)
                except (OSError, ValueError):
                    self._close_socket(sock)
                    sock = None
                    self._status("disconnected")
                    continue
                if readable:
                    sock, _ = self._drain_readable(sock, recv_buf, force_recv=True)
        finally:
            self._close_socket(sock)
            self._status("closed")

    def _space_write(self, last_write_t: float) -> None:
        gap = MIN_MESSAGE_GAP_S - (time.monotonic() - last_write_t)
        if gap > 0:
            time.sleep(gap)

    def _send_device(
        self, sock: socket.socket, status: DeviceState, last_write_t: float
    ) -> tuple[socket.socket | None, float]:
        self._space_write(last_write_t)
        line = json.dumps({"type": "device", "status": status}, separators=(",", ":")) + "\n"
        try:
            sock.settimeout(self.timeout_s)
            sock.sendall(line.encode("utf-8"))
            return sock, time.monotonic()
        except OSError as exc:
            self._close_socket(sock)
            self._status(f"disconnected: {exc}")
            return None, last_write_t

    def _send_persistent_shot(
        self,
        sock: socket.socket,
        recv_buf: bytearray,
        shot: OpenGolfSimShot,
        last_write_t: float,
    ) -> tuple[socket.socket | None, float]:
        self._space_write(last_write_t)
        line = json.dumps(shot.to_payload(), separators=(",", ":")) + "\n"
        try:
            sock.settimeout(self.timeout_s)
            sock.sendall(line.encode("utf-8"))
            written_t = time.monotonic()
        except OSError as exc:
            self._close_socket(sock)
            self._status(f"send failed (not sent): {exc}")
            return None, last_write_t

        deadline = written_t + self.timeout_s
        try:
            response, closed_by_peer = self._read_shot_response(sock, recv_buf, deadline)
        except (ValueError, ConnectionError) as exc:
            if isinstance(exc, ValueError):
                self._close_socket(sock)
                sock = None
            self._status(f"send failed: {exc}")
            return sock, written_t
        except OSError:
            self._close_socket(sock)
            self._status("sent (no acknowledgement)")
            return None, written_t

        self._status(_format_sent_status(response))
        if closed_by_peer:
            self._close_socket(sock)
            return None, written_t
        return sock, written_t

    def _read_shot_response(
        self,
        sock: socket.socket,
        recv_buf: bytearray,
        deadline: float,
    ) -> tuple[dict[str, object] | None, bool]:
        while True:
            line, overflow = _pop_line(recv_buf)
            if overflow:
                raise ValueError("OpenGolfSim acknowledgement is too long")
            if line is not None:
                parsed = _parse_server_line(line)
                if parsed is None:
                    continue
                if _is_shot_response(parsed):
                    return parsed, False
                self._emit_event(parsed)
                continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None, False
            sock.settimeout(remaining)
            try:
                chunk = sock.recv(4096)
            except TimeoutError:
                return None, False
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

    def _drain_readable(
        self,
        sock: socket.socket,
        recv_buf: bytearray,
        *,
        force_recv: bool = False,
    ) -> tuple[socket.socket | None, bool]:
        while True:
            if not force_recv:
                try:
                    readable, _, _ = select.select([sock], [], [], 0.0)
                except (OSError, ValueError):
                    self._close_socket(sock)
                    self._status("disconnected")
                    return None, True
                if not readable:
                    return sock, False
            force_recv = False
            try:
                sock.settimeout(0.05)
                chunk = sock.recv(4096)
            except TimeoutError:
                return sock, False
            except OSError as exc:
                self._close_socket(sock)
                self._status(f"disconnected: {exc}")
                return None, True
            if not chunk:
                self._close_socket(sock)
                self._status("disconnected")
                return None, True
            recv_buf.extend(chunk)
            if len(recv_buf) > MAX_RESPONSE_BYTES and b"\n" not in recv_buf:
                recv_buf.clear()
                self._close_socket(sock)
                self._status("disconnected: response line too long")
                return None, True
            while True:
                line, overflow = _pop_line(recv_buf)
                if overflow:
                    self._close_socket(sock)
                    self._status("disconnected: response line too long")
                    return None, True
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


def _pop_line(buf: bytearray) -> tuple[bytes | None, bool]:
    idx = buf.find(b"\n")
    if idx < 0:
        return None, len(buf) > MAX_RESPONSE_BYTES
    line = bytes(buf[: idx + 1])
    del buf[: idx + 1]
    if len(line) > MAX_RESPONSE_BYTES:
        return None, True
    return line, False
