"""The persistent OpenGolfSim worker does not poll (issue #359): the wake socket.

The server is a simulated one on a free port of this computer. No test sends data to the port
of a running OpenGolfSim.
"""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Any

import pytest

from flopshot.output import opengolfsim as ogs
from flopshot.output.opengolfsim import DEFAULT_PORT, OpenGolfSimOutput, OpenGolfSimShot

SHOT = OpenGolfSimShot(100.0, 12.0, 1.0, 2500.0)


class _Server:
    """Accepts one connection, keeps the lines with their time, and gives no answer."""

    def __init__(self) -> None:
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = int(self.sock.getsockname()[1])
        assert self.port != DEFAULT_PORT
        self.lines: list[bytes] = []
        self.arrived = threading.Condition()
        self.conn: socket.socket | None = None
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        try:
            self.conn, _ = self.sock.accept()
            with self.conn.makefile("rb") as stream:
                for line in stream:
                    with self.arrived:
                        self.lines.append(line)
                        self.arrived.notify_all()
        except OSError:
            return

    def wait_lines(self, count: int, timeout_s: float) -> bool:
        with self.arrived:
            return self.arrived.wait_for(lambda: len(self.lines) >= count, timeout_s)

    def close(self) -> None:
        if self.conn is not None:
            self.conn.close()
        self.sock.close()


@pytest.fixture
def server() -> Iterator[_Server]:
    srv = _Server()
    yield srv
    srv.close()


@pytest.fixture
def selects(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """The calls of ``select`` in the module of the output, with their time-out. A call is in
    the list from its start."""
    calls: list[Any] = []
    real = ogs.select.select

    def counted(*args: Any) -> Any:
        calls.append(args)
        return real(*args)

    monkeypatch.setattr(ogs, "select", SimpleNamespace(select=counted))
    monkeypatch.setattr(ogs, "IDLE_WAIT_S", 30.0)  # a wake-up in a test comes from the socket
    return calls


def _wait_for(predicate: Callable[[], bool], timeout_s: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout_s
    while not predicate():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.005)
    return True


def _idle(output: OpenGolfSimOutput, server: _Server, selects: list[Any]) -> None:
    """Start the output and wait until its worker is in the ``select`` of an idle worker."""
    output.start()
    assert server.wait_lines(1, 5.0)  # the device status after the connect
    assert _wait_for(lambda: bool(selects) and selects[-1][3] == ogs.IDLE_WAIT_S)


def _output(server: _Server, **kwargs: Any) -> OpenGolfSimOutput:
    return OpenGolfSimOutput("127.0.0.1", server.port, persistent=True, timeout_s=0.2, **kwargs)


def test_an_idle_worker_does_not_poll(server: _Server, selects: list[Any]) -> None:
    output = _output(server)
    try:
        _idle(output, server, selects)
        before = len(selects)
        time.sleep(0.5)
        assert len(selects) == before  # with the poll of 50 ms: 10 calls
    finally:
        assert output.close()


def test_a_worker_that_did_work_does_not_poll(server: _Server, selects: list[Any]) -> None:
    """The byte of the wake-up is read: a byte that stays ends each next ``select`` at once."""
    output = _output(server)
    try:
        _idle(output, server, selects)
        output.submit(SHOT)
        assert server.wait_lines(2, 3.0)
        assert output.flush(3.0)
        _idle(output, server, selects)
        before = len(selects)
        time.sleep(0.5)
        assert len(selects) - before <= 2  # without the read: thousands of calls
    finally:
        assert output.close(5.0) is True


def test_the_wake_socket_is_only_on_this_computer() -> None:
    wake = ogs._WakeSocket()
    try:
        assert wake._sock.getsockname()[0] == "127.0.0.1"
        assert wake._address == wake._sock.getsockname()
        # The byte of the self test is read: no extra wake-up.
        assert ogs.select.select([wake], [], [], 0.05)[0] == []
    finally:
        wake.close()


def test_a_wake_socket_without_an_arrival_is_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    made: list[socket.socket] = []

    def nothing(self: socket.socket, data: bytes, address: Any) -> int:
        made.append(self)
        return len(data)

    monkeypatch.setattr(socket.socket, "sendto", nothing)
    start = time.monotonic()
    with pytest.raises(OSError):
        ogs._WakeSocket()
    assert time.monotonic() - start < 2.0
    assert made and made[0].fileno() == -1  # closed


def test_a_system_that_drops_the_wake_bytes_gives_the_short_poll(
    server: _Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    """For example security software that blocks UDP on this computer. Without the self test of
    the wake socket, a shot waits for ``IDLE_WAIT_S`` (1 s) at most, 0.5 s in the middle."""
    monkeypatch.setattr(socket.socket, "sendto", lambda self, data, address: len(data))
    output = _output(server)
    delays = []
    try:
        output.start()
        assert server.wait_lines(1, 5.0)
        assert output._wake_socket is None
        for k in range(7):
            time.sleep(0.12 + 0.013 * k)  # the worker is idle, at a different place of its wait
            start = time.monotonic()
            output.submit(SHOT)
            assert server.wait_lines(2 + k, 5.0)
            delays.append(time.monotonic() - start)
            assert output.flush(3.0)
    finally:
        assert output.close(5.0) is True
    # The median: one late thread of a busy computer does not make the test fail.
    assert sorted(delays)[3] < 0.15, delays


def test_each_change_wakes_the_idle_worker(server: _Server, selects: list[Any]) -> None:
    """The idle wait is 30 s here. Each change arrives long before its end."""
    output = _output(server)
    try:
        _idle(output, server, selects)
        output.submit(SHOT)
        assert server.wait_lines(2, 3.0)
        assert b'"type":"shot"' in server.lines[1]
        assert output.flush(3.0)
        _idle(output, server, selects)
        output.set_device_status("busy")
        assert server.wait_lines(3, 3.0)
        assert server.lines[2] == b'{"type":"device","status":"busy"}\n'
        _idle(output, server, selects)
    finally:
        start = time.monotonic()
        assert output.close(5.0) is True
        assert time.monotonic() - start < 3.0


def test_the_wake_socket_is_closed_with_the_worker(server: _Server, selects: list[Any]) -> None:
    output = _output(server)
    _idle(output, server, selects)
    wake = output._wake_socket
    assert wake is not None
    output.submit(SHOT)
    assert output.close(5.0) is True
    assert output._wake_socket is None
    assert wake.fileno() == -1
    output.set_device_status("busy")  # after the end: nothing happens
    with pytest.raises(RuntimeError, match="closed"):
        output.submit(SHOT)


def test_the_wake_socket_is_closed_after_an_unexpected_error(
    server: _Server, selects: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(threading, "excepthook", lambda args: None)
    output = _output(server)
    _idle(output, server, selects)
    wake = output._wake_socket
    assert wake is not None

    def fails(*args: Any) -> None:
        raise RuntimeError("test")

    monkeypatch.setattr(output, "_drain_readable", fails)
    output.set_device_status("busy")
    assert output._thread is not None
    output._thread.join(3.0)
    assert not output._thread.is_alive()
    assert output._wake_socket is None and wake.fileno() == -1
    output.close()


def test_a_full_wake_socket_does_not_block() -> None:
    wake = ogs._WakeSocket()
    try:
        wake._sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048)
        start = time.monotonic()
        for _ in range(20_000):  # nobody reads the bytes: more than the buffer holds
            wake.wake()
        assert time.monotonic() - start < 10.0
        assert ogs.select.select([wake], [], [], 0)[0] == [wake]
        for _ in range(100):
            wake.clear()
        assert ogs.select.select([wake], [], [], 0)[0] == []
        wake.wake()
        assert ogs.select.select([wake], [], [], 1.0)[0] == [wake]
    finally:
        wake.close()
    wake.wake()  # closed: no error


def test_the_worker_connects_only_to_the_server(
    server: _Server, selects: list[Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The wake socket makes no connection on any system. ``socket.socketpair()`` calls
    ``connect`` on Windows (found by CI): the output does not use it."""
    ports: list[Any] = []
    real_connect, real_connect_ex = socket.socket.connect, socket.socket.connect_ex

    def connect(self: socket.socket, address: Any) -> None:
        ports.append(address)
        real_connect(self, address)

    def connect_ex(self: socket.socket, address: Any) -> int:
        ports.append(address)
        return real_connect_ex(self, address)

    def windows_pair(*args: Any) -> tuple[socket.socket, socket.socket]:
        """``socketpair`` as the standard library makes it on Windows."""
        with socket.create_server(("127.0.0.1", 0)) as listener:
            client = socket.create_connection(listener.getsockname())
            return listener.accept()[0], client

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket, "socketpair", windows_pair)
    output = _output(server)
    _idle(output, server, selects)
    output.submit(SHOT)
    assert server.wait_lines(2, 3.0)
    assert output._wake_socket is not None  # not the slower form without it
    assert output.close(5.0) is True
    assert ports == [("127.0.0.1", server.port)]


def test_a_byte_of_another_program_has_no_effect(server: _Server, selects: list[Any]) -> None:
    output = _output(server)
    try:
        _idle(output, server, selects)
        wake = output._wake_socket
        assert wake is not None
        before = len(selects)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as other:
            for data in (b"", b"x", b"x" * 5000):
                other.sendto(data, wake._address)
        assert _wait_for(lambda: len(selects) > before)
        output.submit(SHOT)
        assert server.wait_lines(2, 3.0)
        assert [b'"device"' in line for line in server.lines] == [True, False]
    finally:
        assert output.close(5.0) is True


def test_without_a_wake_socket_the_worker_looks_for_new_work(
    server: _Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fails() -> None:
        raise OSError("no sockets")

    monkeypatch.setattr(ogs, "_WakeSocket", fails)
    output = _output(server)
    try:
        output.start()
        assert server.wait_lines(1, 5.0)
        output.submit(SHOT)
        assert server.wait_lines(2, 5.0)
    finally:
        assert output.close(5.0) is True
