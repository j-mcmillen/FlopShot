"""OpenGolfSim Developer API TCP output.

OpenGolfSim port 3111 accepts newline-terminated JSON. This adapter sends
shots without allowing network work to stop the capture core.
"""

from __future__ import annotations

import contextlib
import json
import math
import queue
import socket
import threading
from collections.abc import Callable
from dataclasses import dataclass

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 3111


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
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                raise ValueError(f"{name} must be a number")
            if not math.isfinite(float(value)):
                raise ValueError(f"{name} must be finite")
        if self.ball_speed_mph < 0:
            raise ValueError("ball_speed_mph must not be negative")
        if self.spin_speed_rpm < 0:
            raise ValueError("spin_speed_rpm must not be negative")

    def to_payload(self) -> dict[str, object]:
        spin = float(self.spin_speed_rpm)
        return {
            "type": "shot",
            "unit": "imperial",
            "shot": {
                "ballSpeed": float(self.ball_speed_mph),
                "verticalLaunchAngle": float(self.vertical_launch_angle_deg),
                "horizontalLaunchAngle": float(self.horizontal_launch_angle_deg),
                "spinSpeed": spin,
                "totalSpin": spin,
                "spinAxis": float(self.spin_axis_deg),
            },
        }


class OpenGolfSimOutput:
    """Asynchronous line-delimited JSON client for OpenGolfSim port 3111."""

    def __init__(
        self,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        *,
        timeout_s: float = 2.0,
        on_status: Callable[[str], None] | None = None,
    ) -> None:
        if not isinstance(host, str):
            raise ValueError("host must be a string")
        if not host.strip():
            raise ValueError("host must not be empty")
        if not isinstance(port, int) or isinstance(port, bool):
            raise ValueError("port must be an integer")
        if not 1 <= port <= 65535:
            raise ValueError("port must be from 1 to 65535")
        if not isinstance(timeout_s, (int, float)) or isinstance(timeout_s, bool):
            raise ValueError("timeout_s must be a number")
        if not math.isfinite(float(timeout_s)):
            raise ValueError("timeout_s must be finite")
        if timeout_s <= 0:
            raise ValueError("timeout_s must be positive")
        self.host = host
        self.port = port
        self.timeout_s = float(timeout_s)
        self.on_status = on_status
        self._jobs: queue.Queue[OpenGolfSimShot | object] = queue.Queue()
        self._stop = object()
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
        self._ensure_worker()
        self._jobs.put(shot)

    def close(self, timeout_s: float = 2.0) -> None:
        """Stop the writer and wait for the queue thread."""
        if not isinstance(timeout_s, (int, float)) or isinstance(timeout_s, bool):
            raise ValueError("timeout_s must be a number")
        if not math.isfinite(float(timeout_s)):
            raise ValueError("timeout_s must be finite")
        if timeout_s < 0:
            raise ValueError("timeout_s must not be negative")
        if self._closed:
            return
        self._closed = True
        if self._thread is None:
            self._status("closed")
            return
        self._jobs.put(self._stop)
        self._status("closed")
        self._thread.join(float(timeout_s))

    def send_now(self, shot: OpenGolfSimShot) -> dict[str, object]:
        """Send one shot synchronously and parse one JSON acknowledgement."""
        if self._closed:
            raise RuntimeError("OpenGolfSim output is closed")
        if not isinstance(shot, OpenGolfSimShot):
            raise TypeError("shot must be an OpenGolfSimShot")
        return self._send_now(shot)

    def _send_now(self, shot: OpenGolfSimShot) -> dict[str, object]:
        """Internal sender without the public closed-state guard."""
        line = json.dumps(shot.to_payload(), separators=(",", ":")) + "\n"
        with socket.create_connection((self.host, self.port), timeout=self.timeout_s) as sock:
            sock.settimeout(self.timeout_s)
            sock.sendall(line.encode("utf-8"))
            with sock.makefile("rb") as response_file:
                response = response_file.readline()
            if not response:
                raise TimeoutError("OpenGolfSim gave no acknowledgement")
            try:
                result = json.loads(response.decode("utf-8").strip())
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValueError("OpenGolfSim returned invalid JSON") from exc
            if not isinstance(result, dict):
                raise ValueError("OpenGolfSim acknowledgement must be a JSON object")
            for key in ("Code", "status"):
                code = result.get(key)
                if (
                    isinstance(code, (int, float))
                    and not isinstance(code, bool)
                    and math.isfinite(float(code))
                    and code >= 400
                ):
                    message = result.get("Message") or result.get("message")
                    raise ConnectionError(str(message or "OpenGolfSim refused the shot"))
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
                return
            if not isinstance(job, OpenGolfSimShot):
                self._status("invalid queued shot")
                continue
            try:
                response = self._send_now(job)
                message = response.get("Message") or response.get("message") or "shot sent"
                self._status(f"sent: {message}")
            except (OSError, TimeoutError, ValueError, ConnectionError) as exc:
                self._status(f"send failed: {exc}")
