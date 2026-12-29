"""Line transports for the controller link: a serial port and a TCP socket.

The serial port is the real controller (USB Serial/JTAG of the ESP32-S3). The TCP socket is
for the simulated controller (``flopshot-sim``).

Line rules (controller link, sections 2 and 7.1):

- The app sends lines that end with LF.
- The firmware sends lines that end with CR LF. The reader accepts LF and CR LF.
- The firmware sends an empty line before each record. The reader drops empty lines.
"""

from __future__ import annotations

import contextlib
import re
import select
import socket
import threading
import time
from abc import ABC, abstractmethod
from typing import NamedTuple

import serial

#: A line longer than this without a line end is given as one line (protection only;
#: the firmware lines have less than 5000 characters).
MAX_LINE_BYTES = 65_536

#: Driver buffer sizes that ``SerialTransport`` asks for after the open (Windows only).
#: pyserial gives 4096 bytes by default. At approximately 400 kB/s that is 10 ms of data.
SERIAL_RX_BUFFER = 1 << 20
SERIAL_TX_BUFFER = 1 << 16


class TransportError(Exception):
    """The port is not open, or it disappeared."""


class WriteTimeout(TransportError):
    """The port is open, but the write did not complete in its time-out: the other side does
    not read (a controller that hangs, issue #426)."""


#: An address with ``:`` in brackets or a host without ``:``, then ``:`` and the port.
_HOST_PORT = re.compile(r"(?:\[([^\s\[\]]*:[^\s\[\]]*)\]|([^\s\[\]:]+)):([0-9]{1,5})")


def parse_host_port(text: str) -> tuple[str, int]:
    """Read ``HOST:PORT``. The one rule for each command and option of the app (issue #361).

    - The host is mandatory. An IPv6 address is in brackets, as in a URL: ``[::1]:7878``.
    - The port has the digits 0 to 9 only (1 to 5 digits) and is from 1 to 65535.
    - White space round the text is ignored. White space in the text is refused.

    Returns the host (an IPv6 address without the brackets) and the port. Raises
    ``ValueError`` with a text for the user.
    """
    match = _HOST_PORT.fullmatch(text.strip())
    if match is None or not 1 <= int(match.group(3)) <= 65535:
        raise ValueError(
            "expected HOST:PORT with a port from 1 to 65535, for example 127.0.0.1:7878 or "
            f"[::1]:7878, got {text!r}"
        )
    return match.group(1) or match.group(2), int(match.group(3))


class FalseReads(NamedTuple):
    """The counts of the false read errors of pyserial (``_false_read_error``). An error that is
    the loss of the link is not in the counts."""

    #: The errors in sequence, with no good read after them. An open of the port does not set the
    #: count to 0.
    in_sequence: int
    #: All the errors since the start of the app.
    total: int


class LineSplitter:
    """Splits received bytes into lines. Drops CR at the line end and empty lines."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self.bytes_received = 0

    def feed(self, data: bytes) -> list[str]:
        self.bytes_received += len(data)
        self._buf += data
        lines: list[str] = []
        while True:
            pos = self._buf.find(b"\n")
            if pos < 0:
                if len(self._buf) > MAX_LINE_BYTES:
                    lines.append(self._take(len(self._buf), 0))
                break
            lines.append(self._take(pos, 1))
        return [ln for ln in lines if ln]

    def _take(self, end: int, skip: int) -> str:
        raw = bytes(self._buf[:end])
        del self._buf[: end + skip]
        return raw.rstrip(b"\r").decode("utf-8", errors="replace")

    def clear(self) -> None:
        self._buf.clear()


class Transport(ABC):
    """A line link. ``read_line`` is called by one reader thread only.

    ``write_line`` can be called from other threads; the client serializes the writes.
    """

    def __init__(self) -> None:
        self._splitter = LineSplitter()
        self._lines: list[str] = []

    @property
    @abstractmethod
    def name(self) -> str:
        """A short name for messages, e.g. ``COM5`` or ``tcp:127.0.0.1:7878``."""

    @property
    @abstractmethod
    def is_open(self) -> bool: ...

    @abstractmethod
    def open(self) -> None:
        """Open the link. Raises TransportError."""

    @abstractmethod
    def close(self) -> None:
        """Close the link. Safe to call more than one time, and from another thread."""

    @abstractmethod
    def _read_some(self, timeout: float) -> bytes:
        """Bytes that arrived, or b"" after ``timeout``. Raises TransportError on loss."""

    @abstractmethod
    def _write_bytes(self, data: bytes) -> None: ...

    @property
    def bytes_received(self) -> int:
        return self._splitter.bytes_received

    def false_read_counts(self) -> FalseReads | None:
        """The false read errors up to now (issues #538 and #545). None: this kind of link has no
        such errors."""
        return None

    def read_line(self, timeout: float) -> str | None:
        """The next non-empty line without its line end, or None after ``timeout`` seconds."""
        deadline = time.monotonic() + timeout
        while not self._lines:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            data = self._read_some(remaining)
            if data:
                self._lines.extend(self._splitter.feed(data))
        return self._lines.pop(0)

    def write_line(self, line: str) -> None:
        """Send one line. Adds LF."""
        self._write_bytes(line.encode("utf-8") + b"\n")

    def _reset_buffers(self) -> None:
        self._splitter.clear()
        self._lines.clear()


#: The largest number of false read errors in sequence that is not a loss of the link (issue #538).
FALSE_READS_MAX = 5


def _false_read_error(exc: BaseException) -> bool:
    """True for the read error of pyserial on Windows that is not a failure (issue #538).

    pyserial raises "ReadFile failed" when ``ReadFile`` returns false and the last Windows error
    is not "success" or "pending". It reads the last error two times. Other calls in the same
    thread can change that value, and the text then shows the Windows error 0 ("The operation
    completed successfully"). An error 0 is not a failed read: the answer was "pending", which is
    the normal answer of a read that waits. A lost device gives another error number.
    """
    text = str(exc)
    return text.startswith("ReadFile failed") and text.rstrip(")").endswith(", None, 0")


class SerialTransport(Transport):
    """The serial port of the controller (pyserial).

    The port is opened so that the controller is possibly not reset: the ``Serial`` object
    is made without a port, ``dtr`` and ``rts`` are set, and then the port is opened. Thus
    the lines have the given state from the first moment. On the ESP32-S3 USB Serial/JTAG,
    the DTR and RTS lines are connected to the reset logic of the chip.

    Measured on 12 December 2026 (issue #24, Windows 10 with ``usbser.sys``, firmware 0.6.0):
    with DTR 0 and RTS 0 the open does not reset the controller. Other systems are not
    measured. The tool ``flopshot-link-check`` measures it. The states of DTR and RTS are
    parameters so the owner can try the combinations. On Windows, ``usbser.sys`` sends a
    change of RTS to the chip only together with a write of DTR.

    After the open, on Windows, the transport asks the driver for a larger receive buffer
    (``set_buffer_size``). ``buffer_size_set`` tells the result: None if the port class has
    no such call (not Windows), True if the call gave no error, False if it raised an error
    (the port then has the default buffer; ``buffer_size_error`` gives the reason). Note:
    pyserial 3.5 does not check the result of ``SetupComm``, and a driver can ignore the
    request, so True means "requested", not "confirmed".

    ``port`` can also be a pyserial URL, for example ``loop://`` for tests.
    """

    def __init__(
        self,
        port: str,
        *,
        dtr: bool = False,
        rts: bool = False,
        baudrate: int = 115_200,
        read_chunk_timeout: float = 0.02,
    ) -> None:
        super().__init__()
        self._port = port
        self._dtr = dtr
        self._rts = rts
        self._baudrate = baudrate  # no effect on USB Serial/JTAG (section 2)
        self._chunk_timeout = read_chunk_timeout
        self._ser: serial.Serial | None = None
        self._lock = threading.Lock()
        self.buffer_size_set: bool | None = None
        self.buffer_size_error: str | None = None
        #: False read errors in sequence (issue #538), and their count since the start.
        self._false_reads = 0
        self.false_read_errors = 0

    @property
    def name(self) -> str:
        return self._port

    def false_read_counts(self) -> FalseReads:
        return FalseReads(self._false_reads, self.false_read_errors)

    @property
    def is_open(self) -> bool:
        ser = self._ser
        return ser is not None and ser.is_open

    def open(self) -> None:
        try:
            # do_not_open: the port is only stored here. For a plain port name this is
            # serial.Serial(); a URL such as loop:// gives its own class.
            ser = serial.serial_for_url(self._port, do_not_open=True)
            ser.baudrate = self._baudrate
            ser.timeout = self._chunk_timeout
            ser.write_timeout = 2.0
            ser.dtr = self._dtr  # pyserial applies these states when it opens the port
            ser.rts = self._rts
            ser.open()
        except (serial.SerialException, OSError, ValueError) as exc:
            raise TransportError(f"cannot open {self._port}: {exc}") from exc
        self._set_buffer_size(ser)
        self._reset_buffers()
        with self._lock:
            self._ser = ser

    def _set_buffer_size(self, ser: serial.Serial) -> None:
        """Windows: ask the driver for larger buffers. A failure is not an error."""
        self.buffer_size_set, self.buffer_size_error = None, None
        set_buffer_size = getattr(ser, "set_buffer_size", None)
        if set_buffer_size is None:
            return  # not the Windows port class
        try:
            set_buffer_size(rx_size=SERIAL_RX_BUFFER, tx_size=SERIAL_TX_BUFFER)
        except (serial.SerialException, OSError, ValueError, TypeError) as exc:
            self.buffer_size_set, self.buffer_size_error = False, str(exc)
        else:
            self.buffer_size_set = True

    def close(self) -> None:
        with self._lock:
            ser, self._ser = self._ser, None
        if ser is not None:
            with contextlib.suppress(serial.SerialException, OSError):
                ser.close()

    def _read_some(self, timeout: float) -> bytes:
        ser = self._ser
        if ser is None:
            raise TransportError("the port is not open")
        try:
            # The read timeout stays fixed: a change makes pyserial configure the port again.
            waiting = ser.in_waiting
            data = ser.read(waiting if waiting > 0 else 1)
        except serial.SerialException as exc:
            if not _false_read_error(exc) or self._false_reads >= FALSE_READS_MAX:
                raise TransportError(f"{self._port}: {exc}") from exc
            # The read did not fail (see _false_read_error). pyserial left its read pending:
            # cancel it, give no bytes, and let the caller read again.
            self._false_reads += 1
            self.false_read_errors += 1
            with contextlib.suppress(serial.SerialException, OSError, TypeError, AttributeError):
                ser.cancel_read()
            return b""
        except (OSError, TypeError, AttributeError) as exc:
            # TypeError/AttributeError: pyserial can give these when another thread closes it.
            raise TransportError(f"{self._port}: {exc}") from exc
        self._false_reads = 0
        return data

    def _write_bytes(self, data: bytes) -> None:
        ser = self._ser
        if ser is None:
            raise TransportError("the port is not open")
        try:
            ser.write(data)
        except serial.SerialTimeoutException as exc:
            raise WriteTimeout(f"{self._port}: {exc}") from exc
        except (serial.SerialException, OSError, TypeError, AttributeError) as exc:
            raise TransportError(f"{self._port}: {exc}") from exc


class TcpTransport(Transport):
    """A TCP connection to the simulated controller."""

    def __init__(self, host: str, port: int, *, connect_timeout: float = 2.0) -> None:
        super().__init__()
        self._host = host
        self._port = port
        self._connect_timeout = connect_timeout
        self._sock: socket.socket | None = None
        self._lock = threading.Lock()

    @classmethod
    def from_spec(cls, spec: str) -> TcpTransport:
        """Make it from ``HOST:PORT`` (``parse_host_port``). Raises ``ValueError``."""
        return cls(*parse_host_port(spec))

    @property
    def name(self) -> str:
        return f"tcp:{self._host}:{self._port}"

    @property
    def is_open(self) -> bool:
        return self._sock is not None

    def open(self) -> None:
        try:
            sock = socket.create_connection((self._host, self._port), self._connect_timeout)
        except (OSError, ValueError) as exc:  # ValueError: UnicodeError of a bad host name
            raise TransportError(f"cannot connect to {self._host}:{self._port}: {exc}") from exc
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.settimeout(5.0)  # for sendall; reads use select() and never wait in recv()
        self._reset_buffers()
        with self._lock:
            self._sock = sock

    def close(self) -> None:
        with self._lock:
            sock, self._sock = self._sock, None
        if sock is not None:
            with contextlib.suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)
            sock.close()

    def _read_some(self, timeout: float) -> bytes:
        sock = self._sock
        if sock is None:
            raise TransportError("the connection is not open")
        try:
            readable, _, _ = select.select([sock], [], [], timeout)
            if not readable:
                return b""
            data = sock.recv(65_536)
        except TimeoutError:
            return b""
        except (OSError, ValueError) as exc:
            raise TransportError(f"{self.name}: {exc}") from exc
        if not data:
            raise TransportError(f"{self.name}: the connection closed")
        return data

    def _write_bytes(self, data: bytes) -> None:
        sock = self._sock
        if sock is None:
            raise TransportError("the connection is not open")
        try:
            sock.sendall(data)
        except TimeoutError as exc:
            raise WriteTimeout(f"{self.name}: {exc}") from exc
        except OSError as exc:
            raise TransportError(f"{self.name}: {exc}") from exc
