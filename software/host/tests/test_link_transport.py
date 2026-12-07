"""Transports: line splitting, TCP, and the order of the serial port open (DTR/RTS)."""

from __future__ import annotations

import socket
import threading

import pytest

from flopshot.link import transport as tr
from flopshot.link.transport import LineSplitter, SerialTransport, TcpTransport, TransportError


def test_line_splitter_crlf_lf_and_empty_lines() -> None:
    s = LineSplitter()
    assert s.feed(b'\r\n@{"t":"a"}\r\nconsole') == ['@{"t":"a"}']
    assert s.feed(b" text\n\n\r\nlast\n") == ["console text", "last"]
    assert s.feed(b"\xff\xfe broken utf-8\n") == ["�� broken utf-8"]
    sent = b'\r\n@{"t":"a"}\r\nconsole' + b" text\n\n\r\nlast\n" + b"\xff\xfe broken utf-8\n"
    assert s.bytes_received == len(sent)


def test_line_splitter_limits_a_line_without_end() -> None:
    s = LineSplitter()
    out = s.feed(b"x" * (tr.MAX_LINE_BYTES + 10))
    assert len(out) == 1 and len(out[0]) == tr.MAX_LINE_BYTES + 10


def _server() -> tuple[socket.socket, int]:
    srv = socket.create_server(("127.0.0.1", 0))
    return srv, srv.getsockname()[1]


def test_tcp_transport_lines_both_ways() -> None:
    srv, port = _server()
    got: list[bytes] = []

    def peer() -> None:
        conn, _ = srv.accept()
        conn.sendall(b"\r\nhello\r\n\r\n@{}\n")
        got.append(conn.recv(100))
        conn.close()

    t = threading.Thread(target=peer)
    t.start()
    link = TcpTransport.from_spec(f"127.0.0.1:{port}")
    assert link.name == f"tcp:127.0.0.1:{port}"
    link.open()
    assert link.read_line(2.0) == "hello"
    assert link.read_line(2.0) == "@{}"
    link.write_line("@1 clock")
    t.join()
    assert got == [b"@1 clock\n"]
    with pytest.raises(TransportError):
        while True:  # the peer closed: the reader must see it
            link.read_line(1.0)
    link.close()
    link.close()  # a second close does nothing
    srv.close()


def test_tcp_transport_timeout_and_errors() -> None:
    srv, port = _server()
    link = TcpTransport("127.0.0.1", port)
    link.open()
    assert link.read_line(0.05) is None
    link.close()
    with pytest.raises(TransportError):
        link.write_line("x")
    srv.close()
    with pytest.raises(TransportError):
        TcpTransport("127.0.0.1", port, connect_timeout=0.5).open()
    with pytest.raises(ValueError):
        TcpTransport.from_spec("localhost")


class _FakeSerial:
    """Records the order of the calls, as pyserial would receive them."""

    calls: list[tuple[str, object]] = []

    def __init__(self) -> None:
        self.calls.clear()
        self.is_open = False
        self._dtr = self._rts = None

    def __setattr__(self, name: str, value: object) -> None:
        if name in ("port", "dtr", "rts", "baudrate", "timeout", "write_timeout"):
            self.calls.append((name, value))
        object.__setattr__(self, name, value)

    def open(self) -> None:
        self.calls.append(("open", None))
        object.__setattr__(self, "is_open", True)

    def close(self) -> None:
        self.calls.append(("close", None))


def test_serial_open_sets_dtr_and_rts_before_open(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tr.serial, "Serial", _FakeSerial)
    link = SerialTransport("COM9", dtr=False, rts=True)
    link.open()
    names = [c[0] for c in _FakeSerial.calls]
    assert names.index("dtr") < names.index("open") and names.index("rts") < names.index("open")
    assert ("dtr", False) in _FakeSerial.calls and ("rts", True) in _FakeSerial.calls
    assert ("port", "COM9") in _FakeSerial.calls
    assert link.is_open and link.name == "COM9"
    link.close()
    assert _FakeSerial.calls[-1] == ("close", None)
    assert not link.is_open


def test_serial_open_error_is_a_transport_error() -> None:
    link = SerialTransport("FLOPSHOT_NO_SUCH_PORT")
    with pytest.raises(TransportError):
        link.open()
    with pytest.raises(TransportError):
        link.read_line(0.01)
