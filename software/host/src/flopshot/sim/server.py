"""TCP servers for the simulated controller and for the replay of a link.log file.

One client at a time. A new connection replaces the old one, as a new open of a serial port
would. The controller state continues across connections, as on the real board.
"""

from __future__ import annotations

import contextlib
import select
import socket
import threading
import time
from pathlib import Path

from flopshot.link.linklog import RECEIVED, read_link_log
from flopshot.link.transport import LineSplitter
from flopshot.sim.controller import SimController
from flopshot.sim.output import SimFaults, SimOutput

DEFAULT_PORT = 7878
SEND_TIMEOUT_S = 5.0


class _TcpServer:
    """Accepts connections and gives each one to ``_serve``."""

    def __init__(self, host: str, port: int) -> None:
        self._listen = socket.create_server((host, port))
        self._listen.settimeout(0.2)  # a close does not wake accept() on all systems
        self.host, self.port = self._listen.getsockname()[:2]
        self._stop = threading.Event()
        self._conn: socket.socket | None = None
        self._conn_lock = threading.Lock()
        self.connections = 0
        self._accept_thread = threading.Thread(
            target=self._accept_loop, name="sim-accept", daemon=True
        )

    @property
    def address(self) -> str:
        return f"{self.host}:{self.port}"

    def start(self) -> None:
        self._accept_thread.start()

    def close(self) -> None:
        self._stop.set()
        with contextlib.suppress(OSError):
            self._listen.close()
        self.disconnect()
        if self._accept_thread.is_alive():
            self._accept_thread.join(timeout=2)

    def disconnect(self) -> None:
        """Close the current client connection (as a USB port that disappears)."""
        with self._conn_lock:
            conn, self._conn = self._conn, None
        if conn is not None:
            self._on_disconnect(conn)
            with contextlib.suppress(OSError):
                conn.shutdown(socket.SHUT_RDWR)
            conn.close()

    def _accept_loop(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self._listen.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            conn.settimeout(SEND_TIMEOUT_S)
            self.disconnect()
            with self._conn_lock:
                self._conn = conn
                self.connections += 1
            threading.Thread(target=self._serve, args=(conn,), name="sim-conn", daemon=True).start()

    def _read_lines(self, conn: socket.socket) -> None:
        """Read lines until the connection closes. Calls ``_on_line`` for each line."""
        splitter = LineSplitter()
        try:
            while not self._stop.is_set():
                readable, _, _ = select.select([conn], [], [], 0.5)
                if not readable:
                    continue
                data = conn.recv(4096)
                if not data:
                    break
                for line in splitter.feed(data):
                    self._on_line(line)
        except (OSError, ValueError):
            pass
        with self._conn_lock:
            if self._conn is conn:
                self._conn = None
        self._on_disconnect(conn)

    def _serve(self, conn: socket.socket) -> None:
        raise NotImplementedError

    def _on_line(self, line: str) -> None:
        pass

    def _on_disconnect(self, conn: socket.socket) -> None:
        pass


class SimServer(_TcpServer):
    """The simulated controller on a TCP port. NOT THE FIRMWARE (see sim/controller.py)."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = DEFAULT_PORT,
        *,
        faults: SimFaults | None = None,
        restart_on_connect: bool = False,
        **controller_args: object,
    ) -> None:
        """``restart_on_connect`` simulates a controller that the port open resets (DTR/RTS)."""
        super().__init__(host, port)
        self.faults = faults or SimFaults()
        self.output = SimOutput(self.faults)
        self.controller = SimController(self.output, **controller_args)  # type: ignore[arg-type]
        self.restart_on_connect = restart_on_connect

    def start(self) -> None:
        self.controller.start()
        super().start()

    def close(self) -> None:
        super().close()
        self.controller.close()
        self.output.close()

    def restart(self, disconnect: bool = False) -> None:
        """A restart of the controller. With ``disconnect``, the connection closes first, as
        the USB port of the ESP32-S3 disappears at a reset; the start-up hello is lost."""
        if disconnect:
            self.disconnect()
        self.controller.restart(send_hello=True)

    def _serve(self, conn: socket.socket) -> None:
        if self.restart_on_connect:
            self.controller.restart(send_hello=False)
        self.output.attach(conn)
        if self.restart_on_connect:
            time.sleep(0.05)  # the start-up time of the firmware
            self.controller.send_hello()
        self._read_lines(conn)

    def _on_line(self, line: str) -> None:
        self.controller.handle_line(line)

    def _on_disconnect(self, conn: socket.socket) -> None:
        self.output.detach(conn)


class ReplayServer(_TcpServer):
    """Sends the received lines (``<``) of a link.log file with their original timing.

    Each new connection starts the replay from the beginning. The lines from the client are
    read and ignored. ``speed`` 2.0 replays two times faster.
    """

    def __init__(
        self, path: Path, host: str = "127.0.0.1", port: int = DEFAULT_PORT, speed: float = 1.0
    ) -> None:
        super().__init__(host, port)
        if speed <= 0:
            raise ValueError("speed must be more than 0")
        self.lines = [
            (ll.utc_us, ll.line) for ll in read_link_log(path) if ll.direction == RECEIVED
        ]
        self.speed = speed
        self.done = threading.Event()

    def _serve(self, conn: socket.socket) -> None:
        self.done.clear()
        threading.Thread(target=self._read_lines, args=(conn,), daemon=True).start()
        t0 = time.monotonic()
        first = self.lines[0][0] if self.lines else 0
        try:
            for utc_us, line in self.lines:
                due = t0 + (utc_us - first) / 1e6 / self.speed
                delay = due - time.monotonic()
                if delay > 0 and self._stop.wait(delay):
                    return
                prefix = b"\r\n" if line.startswith("@") else b""
                conn.sendall(prefix + line.encode("utf-8") + b"\r\n")
        except OSError:
            return
        self.done.set()
