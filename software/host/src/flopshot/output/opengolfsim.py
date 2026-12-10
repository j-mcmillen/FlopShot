"""OpenGolfSim Developer API TCP output.

OpenGolfSim port 3111 accepts newline-terminated JSON. This adapter sends
shots without allowing network work to stop the capture core.
"""

from __future__ import annotations

import contextlib
import json
import math
import numbers
import queue
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 3111
MAX_RESPONSE_BYTES = 65_536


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


class OpenGolfSimOutput:
    """Asynchronous line-delimited JSON client for OpenGolfSim port 3111.

    ``on_status`` may be invoked from the background worker thread or from the
    thread calling ``close()``; callers must keep the callback thread-safe.
    """

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        *,
        timeout_s: float = 2.0,
        on_status: Callable[[str], None] | None = None,
    ) -> None:
        clean_host, clean_port = validate_endpoint(host, port)
        if not isinstance(timeout_s, numbers.Real) or isinstance(timeout_s, bool):
            raise ValueError("timeout_s must be a number")
        if not math.isfinite(float(timeout_s)):
            raise ValueError("timeout_s must be finite")
        if timeout_s <= 0:
            raise ValueError("timeout_s must be positive")
        self.host = clean_host
        self.port = clean_port
        self.timeout_s = float(timeout_s)
        self.on_status = on_status
        self._jobs: queue.Queue[OpenGolfSimShot | threading.Event | object] = queue.Queue()
        self._stop = object()
        self._lock = threading.Lock()
        self._closed = False
        self._thread: threading.Thread | None = None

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

    def submit(self, shot: OpenGolfSimShot) -> None:
        """Queue a shot. This method does not wait for network work."""
        if not isinstance(shot, OpenGolfSimShot):
            raise TypeError("shot must be an OpenGolfSimShot")
        with self._lock:
            self._ensure_worker()
            self._jobs.put(shot)

    def flush(self, timeout_s: float = 2.0) -> bool:
        """Wait until all previously submitted shots finish sending."""
        wait_s = _validate_wait(timeout_s)
        with self._lock:
            if self._closed:
                raise RuntimeError("OpenGolfSim output is closed")
            if self._thread is None:
                return True
            done = threading.Event()
            self._jobs.put(done)
        return done.wait(wait_s)

    def close(self, timeout_s: float | None = None) -> bool:
        """Drop unstarted queued shots, stop the worker, and wait for exit.

        Returns True if the worker thread is stopped (or was never started).
        """
        raw_wait = max(2.0, self.timeout_s * 2.0 + 0.5) if timeout_s is None else timeout_s
        wait_s = _validate_wait(raw_wait)
        with self._lock:
            already_closed = self._closed
            self._closed = True
            thread = self._thread
            if not already_closed and thread is not None:
                while True:
                    try:
                        pending = self._jobs.get_nowait()
                    except queue.Empty:
                        break
                    if isinstance(pending, threading.Event):
                        pending.set()
                self._jobs.put(self._stop)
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
        """Internal sender without the public closed-state guard."""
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
                        response = response_file.readline(MAX_RESPONSE_BYTES + 1)
                    except TimeoutError:
                        return None
                    if not response:
                        return None
                    if len(response) > MAX_RESPONSE_BYTES and not response.endswith(b"\n"):
                        raise ValueError("OpenGolfSim acknowledgement is too long")
                    text = response.decode("utf-8", errors="strict").strip()
                    if not text:
                        continue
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
                    if result.get("type") == "shot" or "Code" in result or "status" in result:
                        return result

    def _status(self, text: str) -> None:
        if self.on_status is not None:
            with contextlib.suppress(Exception):
                self.on_status(text)

    def _run(self) -> None:
        self._status("not connected")
        while True:
            job = self._jobs.get()
            if job is self._stop:
                self._status("closed")
                return
            if isinstance(job, threading.Event):
                job.set()
                continue
            if not isinstance(job, OpenGolfSimShot):
                self._status("invalid queued shot")
                continue
            try:
                response = self._send_now(job)
                if response is None:
                    self._status("sent (no acknowledgement)")
                elif response.get("type") == "shot":
                    self._status("sent: shot echoed")
                else:
                    message = (
                        response.get("Message")
                        or response.get("message")
                        or response.get("error")
                        or response.get("Error")
                        or "shot sent"
                    )
                    self._status(f"sent: {message}")
            except (ValueError, ConnectionError) as exc:
                self._status(f"send failed: {exc}")
            except OSError as exc:
                self._status(f"send failed (not sent): {exc}")
