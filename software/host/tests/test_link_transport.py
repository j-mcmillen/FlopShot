"""Transports: line splitting, TCP, and the order of the serial port open (DTR/RTS)."""

from __future__ import annotations

import socket
import threading

import pytest
from helpers import wait_item

from flopshot.link import transport as tr
from flopshot.link.client import LinkClient, LinkDisconnected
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

    def __init__(self, *args: object, **kwargs: object) -> None:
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


class _FakeWindowsSerial(_FakeSerial):
    """As _FakeSerial, with the Windows call set_buffer_size."""

    fail = False

    def set_buffer_size(self, rx_size: int = 4096, tx_size: int | None = None) -> None:
        self.calls.append(("set_buffer_size", (rx_size, tx_size)))
        if self.fail:
            raise OSError("the driver refused")


def test_serial_open_sets_dtr_and_rts_before_open(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tr.serial, "Serial", _FakeSerial)
    link = SerialTransport("COM9", dtr=False, rts=True)
    link.open()
    names = [c[0] for c in _FakeSerial.calls]
    assert names.index("dtr") < names.index("open") and names.index("rts") < names.index("open")
    assert ("dtr", False) in _FakeSerial.calls and ("rts", True) in _FakeSerial.calls
    assert ("port", "COM9") in _FakeSerial.calls
    assert link.is_open and link.name == "COM9"
    assert link.buffer_size_set is None  # no set_buffer_size: not the Windows class
    link.close()
    assert _FakeSerial.calls[-1] == ("close", None)
    assert not link.is_open


def test_serial_open_asks_for_a_larger_driver_buffer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tr.serial, "Serial", _FakeWindowsSerial)
    link = SerialTransport("COM9")
    link.open()
    names = [c[0] for c in _FakeWindowsSerial.calls]
    assert names.index("open") < names.index("set_buffer_size")  # pyserial: after the open
    assert ("set_buffer_size", (1 << 20, 1 << 16)) in _FakeWindowsSerial.calls
    assert link.buffer_size_set is True and link.buffer_size_error is None
    link.close()
    monkeypatch.setattr(_FakeWindowsSerial, "fail", True)
    link.open()  # a failure is not an error: the port opens with the default buffer
    assert link.is_open
    assert link.buffer_size_set is False and "refused" in (link.buffer_size_error or "")
    link.close()


def test_serial_read_path_with_pyserial_loop() -> None:
    """The real pyserial read path (in_waiting, read) with the loop:// port of pyserial."""
    link = SerialTransport("loop://", read_chunk_timeout=0.01)
    link.open()
    assert link.is_open and link.buffer_size_set is None
    assert link.read_line(0.05) is None
    link._write_bytes(b'\r\n@{"t":"hello"}\r\nconsole text\r\n\r\npart')
    assert link.read_line(1.0) == '@{"t":"hello"}'
    assert link.read_line(1.0) == "console text"
    assert link.read_line(0.05) is None  # "part" has no line end yet
    link.write_line(" of a line")
    assert link.read_line(1.0) == "part of a line"
    big = "x" * 3_000  # a long line, as a radar record (the loop:// buffer has 4096 bytes)
    link.write_line(big)
    assert link.read_line(2.0) == big
    assert link.bytes_received > 3_000
    link.close()
    with pytest.raises(TransportError):
        link.read_line(0.05)
    with pytest.raises(TransportError):
        link.write_line("x")


def test_serial_open_error_is_a_transport_error() -> None:
    link = SerialTransport("FLOPSHOT_NO_SUCH_PORT")
    with pytest.raises(TransportError):
        link.open()
    with pytest.raises(TransportError):
        SerialTransport("nosuchprotocol://x").open()
    with pytest.raises(TransportError):
        link.read_line(0.01)


# ---------------------------------------------------------------- issue #538: the false read error


class _ReadSerial:
    """A port whose ``read`` gives the items of ``script``: bytes, or an exception to raise."""

    def __init__(self, script: list) -> None:
        self.script = list(script)
        self.cancelled = 0
        self.in_waiting = 0

    def read(self, size: int) -> bytes:
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    def cancel_read(self) -> None:
        self.cancelled += 1


def _false_error() -> tr.serial.SerialException:
    # The text that pyserial 3.5 gave on the bench (Windows error 0).
    win = OSError(22, "The operation completed successfully.", None, 0)
    return tr.serial.SerialException(f"ReadFile failed ({win!r})")


def _lost_error() -> tr.serial.SerialException:
    # A device that is removed: Windows error 22 ("the device does not recognize the command").
    win = OSError(13, "The device does not recognize the command.", None, 22)
    return tr.serial.SerialException(f"ReadFile failed ({win!r})")


def _serial_with(script: list) -> tuple[tr.SerialTransport, _ReadSerial]:
    transport = tr.SerialTransport("COM9")
    port = _ReadSerial(script)
    transport._ser = port  # type: ignore[assignment]
    return transport, port


def test_a_false_read_error_of_pyserial_is_not_a_loss_of_the_link() -> None:
    transport, port = _serial_with([b'@{"t":', _false_error(), b'"hello"}\n'])
    assert transport.read_line(1.0) == '@{"t":"hello"}'
    assert port.cancelled == 1  # the pending read of pyserial was cancelled
    assert transport.false_read_errors == 1


def test_a_real_read_error_is_a_loss_of_the_link() -> None:
    transport, port = _serial_with([_lost_error()])
    with pytest.raises(tr.TransportError, match="does not recognize"):
        transport.read_line(1.0)
    assert port.cancelled == 0
    for other in (tr.serial.SerialException("ClearCommError failed"), OSError(5, "denied")):
        transport, _ = _serial_with([other])
        with pytest.raises(tr.TransportError):
            transport.read_line(1.0)


def test_many_false_read_errors_in_sequence_are_a_loss_of_the_link() -> None:
    transport, port = _serial_with([_false_error() for _ in range(tr.FALSE_READS_MAX + 1)])
    with pytest.raises(tr.TransportError, match="ReadFile failed"):
        transport.read_line(1.0)
    assert port.cancelled == tr.FALSE_READS_MAX
    # Good bytes between the errors start the count again.
    script: list = []
    for _ in range(tr.FALSE_READS_MAX + 3):
        script += [_false_error(), b"a"]
    transport, _ = _serial_with([*script, b"\n"])
    assert transport.read_line(1.0) == "a" * (tr.FALSE_READS_MAX + 3)


class _OpenSerial(_ReadSerial):
    """The port of the script for ``SerialTransport.open``. At the end of the script: no bytes."""

    is_open = False

    def open(self) -> None:
        self.is_open = True

    def close(self) -> None:
        self.is_open = False

    def read(self, size: int) -> bytes:
        if self.script:
            return super().read(size)
        threading.Event().wait(0.01)
        return b""

    def write(self, data: bytes) -> int:
        return len(data)


@pytest.mark.parametrize("false_errors", [1 + tr.FALSE_READS_MAX, 2])
def test_the_lost_link_tells_the_error_text_and_the_false_read_errors(
    monkeypatch: pytest.MonkeyPatch, false_errors: int
) -> None:
    """Issue #545: the event of the lost link tells if the cause was too many false read errors
    in sequence, or another error after them. The limit does not change."""
    script: list = [_false_error(), b"a"]  # a good read ends the first sequence
    script += [_false_error() for _ in range(false_errors)]
    many = false_errors > tr.FALSE_READS_MAX
    if not many:
        script.append(_lost_error())
    port = _OpenSerial(script)
    monkeypatch.setattr(tr.serial, "serial_for_url", lambda *_a, **_k: port)
    client = LinkClient(SerialTransport("COM_TEST"))
    client.start()
    try:
        lost = wait_item(client.items, lambda i: isinstance(i, LinkDisconnected))
    finally:
        client.stop()
    before = tr.FALSE_READS_MAX if many else false_errors
    assert lost.false_reads == tr.FalseReads(in_sequence=before, total=before + 1)
    text = "The operation completed successfully" if many else "does not recognize the command"
    assert lost.reason.startswith("COM_TEST: ReadFile failed") and text in lost.reason


def test_a_link_without_a_serial_port_has_no_false_read_errors() -> None:
    assert TcpTransport("127.0.0.1", 1).false_read_counts() is None
