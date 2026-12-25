from __future__ import annotations

import contextlib
import itertools
import json
import socket
import struct
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from typing import Any

import numpy as np
import pytest
from ogs_server import Answer, SimOpenGolfSim

from flopshot.output import cli as opengolfsim_cli
from flopshot.output.opengolfsim import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    MAX_RESPONSE_BYTES,
    OpenGolfSimOutput,
    OpenGolfSimShot,
    SendKind,
    SendResult,
    ShotRefused,
)


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


#: The limit of each wait that protects a test against a block. It is not a limit for the speed:
#: a test that passes does not wait for it.
BLOCK_S = 10.0


@pytest.fixture(autouse=True)
def never_the_port_of_opengolfsim(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """No test of this file connects to the default port: a real OpenGolfSim possibly runs there.
    The connect is refused before it starts, and the test fails (also if the connect was in a
    worker thread, which gives the error only as a status)."""
    refused: list[object] = []

    def guarded(name: str) -> Callable[[socket.socket, Any], Any]:
        real = getattr(socket.socket, name)

        def connect(sock: socket.socket, address: Any) -> Any:
            if isinstance(address, tuple) and address[1] == DEFAULT_PORT:
                refused.append(address)
                raise ConnectionRefusedError(f"a test must not connect to port {DEFAULT_PORT}")
            return real(sock, address)

        return connect

    for name in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, guarded(name))
    yield
    assert refused == [], f"the test tried to connect to port {DEFAULT_PORT}"


def _read_line(conn: socket.socket) -> bytes:
    """The first line that the client sends (or all its bytes, if it closes before the end)."""
    data = b""
    while b"\n" not in data:
        part = conn.recv(4096)
        if not part:
            break
        data += part
    return data.split(b"\n", 1)[0]


@contextlib.contextmanager
def _server(*handlers: Callable[[socket.socket], None]) -> Iterator[int]:
    """A server on a free port that gives one connection to each handler, in this sequence.
    Gives the port.

    - The socket listens before the client can connect: no connect is refused.
    - The thread cannot wait for ever and cannot keep the process alive: it is a daemon thread,
      each wait has the limit ``BLOCK_S``, and it stops when the body of the test fails.
    - At the end, the test fails if a handler did not run to its end. If the body of the test
      also fails, the errors of the server are a note on that failure.

    The limits are for the server thread only: a call of the product in the main thread that
    blocks for ever still blocks the test."""
    sock = socket.create_server(("127.0.0.1", 0))
    sock.settimeout(0.05)
    port = int(sock.getsockname()[1])
    assert port != DEFAULT_PORT
    stop = threading.Event()
    errors: list[str] = []

    def accept() -> socket.socket | None:
        deadline = time.monotonic() + BLOCK_S
        while not stop.is_set():
            try:
                return sock.accept()[0]
            except TimeoutError:
                if time.monotonic() >= deadline:
                    raise
        return None

    def serve() -> None:
        for number, handler in enumerate(handlers, start=1):
            try:
                conn = accept()
                if conn is None:
                    return
                with conn:
                    conn.settimeout(BLOCK_S)
                    handler(conn)
            except Exception as exc:
                errors.append(f"connection {number}: {type(exc).__name__}: {exc}")
                return

    thread = threading.Thread(target=serve, name="test-ogs-server", daemon=True)
    thread.start()
    try:
        yield port
    except BaseException as exc:
        stop.set()  # the failure of the body is the result of the test: do not wait
        thread.join(1.0)
        if errors:
            exc.add_note(f"the server of the test also failed: {errors}")
        raise
    else:
        thread.join(BLOCK_S + 1.0)
    finally:
        sock.close()
    assert not thread.is_alive(), "the server thread of the test did not end"
    assert errors == [], f"the server of the test failed: {errors}"


def test_payload_and_units() -> None:
    shot = OpenGolfSimShot(
        ball_speed_mph=150.0,
        vertical_launch_angle_deg=12.5,
        horizontal_launch_angle_deg=-2.5,
        spin_speed_rpm=2500.0,
        spin_axis_deg=-3.2,
    )

    assert shot.to_payload() == {
        "type": "shot",
        "unit": "imperial",
        "shot": {
            "ballSpeed": 150.0,
            "verticalLaunchAngle": 12.5,
            "horizontalLaunchAngle": -2.5,
            "spinSpeed": 2500.0,
            "spinAxis": -3.2,
        },
    }


def test_numpy_scalars_are_accepted() -> None:
    shot = OpenGolfSimShot(
        ball_speed_mph=np.float32(150.0),
        vertical_launch_angle_deg=np.float64(12.5),
        horizontal_launch_angle_deg=np.int64(-2),
        spin_speed_rpm=np.int32(0),
        spin_axis_deg=np.float32(0.0),
    )

    payload = shot.to_payload()
    assert payload["shot"] == {
        "ballSpeed": 150.0,
        "verticalLaunchAngle": 12.5,
        "horizontalLaunchAngle": -2.0,
        "spinSpeed": 0.0,
        "spinAxis": 0.0,
    }


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"ball_speed_mph": -1.0}, "must not be negative"),
        ({"spin_speed_rpm": -1.0}, "must not be negative"),
        ({"ball_speed_mph": float("inf")}, "must be finite"),
        ({"ball_speed_mph": True}, "must be a number"),
    ],
)
def test_invalid_values(values: dict[str, object], message: str) -> None:
    args = {
        "ball_speed_mph": 150.0,
        "vertical_launch_angle_deg": 12.5,
        **values,
    }
    with pytest.raises(ValueError, match=message):
        OpenGolfSimShot(**args)


def test_send_to_local_receiver() -> None:
    received: list[dict[str, object]] = []

    def answer(conn: socket.socket) -> None:
        received.append(json.loads(_read_line(conn).decode("utf-8")))
        conn.sendall(b'{"status":200,"message":"Shot received"}\n')

    with _server(answer) as port:
        output = OpenGolfSimOutput("127.0.0.1", port, timeout_s=BLOCK_S)
        try:
            response = output.send_now(OpenGolfSimShot(150.0, 12.5, -2.5, 2500.0, -3.2))
        finally:
            output.close()

    assert response is not None and response["status"] == 200
    assert len(received) == 1
    assert received[0]["unit"] == "imperial"
    assert received[0]["shot"] == {
        "ballSpeed": 150.0,
        "verticalLaunchAngle": 12.5,
        "horizontalLaunchAngle": -2.5,
        "spinSpeed": 2500.0,
        "spinAxis": -3.2,
    }


def _reply(data: bytes) -> Callable[[socket.socket], None]:
    """A handler for ``_server``: read the line of the shot, then send ``data``."""

    def handler(conn: socket.socket) -> None:
        _read_line(conn)
        conn.sendall(data)

    return handler


def test_refused_acknowledgement_and_error_key() -> None:
    with _server(
        _reply(b'{"Code":400,"Message":"Bad shot"}\n'),
        _reply(b'{"status":400,"error":"Unable to parse payload"}\n'),
    ) as port:
        output = OpenGolfSimOutput("127.0.0.1", port, timeout_s=BLOCK_S)
        try:
            with pytest.raises(ShotRefused, match="Bad shot"):
                output.send_now(OpenGolfSimShot(150.0, 12.5))
            with pytest.raises(ShotRefused, match="Unable to parse payload"):
                output.send_now(OpenGolfSimShot(150.0, 12.5))
        finally:
            output.close()


def _reset_at_close(connection: socket.socket) -> None:
    """The close of ``connection`` resets it (``SO_LINGER`` with the time 0). The structure has
    two ``u_short`` on Windows and two ``int`` on the other systems."""
    linger = struct.pack("HH" if sys.platform == "win32" else "ii", 1, 0)
    connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, linger)


def _result_of_one_shot(
    reply: bytes | None, *, persistent: bool, reset: bool = False
) -> SendResult:
    """The one ``SendResult`` of a shot. ``reply``: the answer of the simulated OpenGolfSim to
    the shot line (empty: it closes the connection); None: no server listens on the port.
    ``reset``: after the answer the server resets the connection."""
    results: list[tuple[object, SendResult]] = []
    statuses: list[str] = []

    def answer(conn: socket.socket) -> None:
        assert reply is not None
        with conn.makefile("rb") as lines:
            for line in lines:
                if json.loads(line)["type"] == "shot":
                    conn.sendall(reply)
                    if reset:
                        _reset_at_close(conn)
                    return

    def one_shot(port: int) -> None:
        assert port != DEFAULT_PORT
        output = OpenGolfSimOutput(
            "127.0.0.1",
            port,
            timeout_s=2.0,
            persistent=persistent,
            on_status=statuses.append,
            on_shot_status=lambda token, result: results.append((token, result)),
        )
        try:
            output.submit(OpenGolfSimShot(150.0, 12.5), token="shot")
            assert output.flush(timeout_s=5.0) is True
        finally:
            output.close()

    if reply is None:
        one_shot(free_port())
    else:
        with _server(answer) as port:
            one_shot(port)
    ((token, result),) = results
    assert token == "shot"
    assert result.text not in statuses  # the result goes to one place only
    return result


@pytest.mark.parametrize("persistent", [False, True])
@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        (
            b'{"status":200,"message":"Shot received"}\n',
            SendResult(SendKind.SENT, "sent: Shot received", "Shot received"),
        ),
        (
            b'{"type":"shot","shot":{}}\n',
            SendResult(SendKind.SENT, "sent: shot echoed", "shot echoed"),
        ),
        (b"", SendResult(SendKind.SENT, "sent (no acknowledgement)", "no acknowledgement")),
        (
            b'{"Code":400,"Message":"Bad shot"}\n',
            SendResult(SendKind.REFUSED, "send failed: Bad shot"),
        ),
        (
            b"garbage\n",
            SendResult(SendKind.FAILED, "send failed: OpenGolfSim returned invalid JSON"),
        ),
    ],
)
def test_the_result_of_a_send_tells_what_happened(
    reply: bytes, expected: SendResult, persistent: bool
) -> None:
    assert _result_of_one_shot(reply, persistent=persistent) == expected
    assert expected.sent is (expected.kind is SendKind.SENT)


@pytest.mark.parametrize("persistent", [False, True])
def test_the_result_of_a_failed_connection_is_not_sent(persistent: bool) -> None:
    result = _result_of_one_shot(None, persistent=persistent)
    assert result.kind is SendKind.NOT_SENT and not result.sent
    assert result.text.startswith("send failed (not sent): no answer from 127.0.0.1:")
    assert result.answer == ""


def test_a_reset_after_the_shot_gives_failed_in_per_shot_mode() -> None:
    """The server resets the connection after it has the full shot line: the shot is possibly
    in OpenGolfSim, so the kind is not ``NOT_SENT``."""
    result = _result_of_one_shot(b"", persistent=False, reset=True)
    assert result.kind is SendKind.FAILED
    assert result.text.startswith("send failed: ")  # the reason is a text of the system
    assert result.answer == ""


def test_the_results_of_a_dropped_shot_and_of_a_close(monkeypatch: pytest.MonkeyPatch) -> None:
    results: list[tuple[object, SendResult]] = []
    output = OpenGolfSimOutput(
        "127.0.0.1",
        free_port(),
        max_queue=1,
        on_shot_status=lambda token, result: results.append((token, result)),
    )
    monkeypatch.setattr(output, "_ensure_worker", lambda: None)  # the shots stay in the queue
    output.submit(OpenGolfSimShot(150.0, 12.5), token="first")
    output.submit(OpenGolfSimShot(150.0, 12.5), token="second")
    output.close()
    assert results == [
        (
            "first",
            SendResult(SendKind.DROPPED, "send warning: queue full, dropped oldest queued shot"),
        ),
        ("second", SendResult(SendKind.CLOSED, "send failed (not sent): output closed")),
    ]


def test_a_refusal_is_a_connection_error_for_the_old_callers() -> None:
    assert issubclass(ShotRefused, ConnectionError)
    assert ShotRefused("Bad shot").errno is None


def test_invalid_configuration_and_host_normalization() -> None:
    with pytest.raises(ValueError, match="port"):
        OpenGolfSimOutput("127.0.0.1", 0)
    with pytest.raises(ValueError, match="port"):
        OpenGolfSimOutput("127.0.0.1", True)
    with pytest.raises(ValueError, match="port"):
        OpenGolfSimOutput("127.0.0.1", 3111.0)
    with pytest.raises(ValueError, match="host"):
        OpenGolfSimOutput("", 3111)
    with pytest.raises(ValueError, match="host"):
        OpenGolfSimOutput("   ", 3111)
    with pytest.raises(ValueError, match="string"):
        OpenGolfSimOutput(None, 3111)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="timeout_s"):
        OpenGolfSimOutput("127.0.0.1", 3111, timeout_s=True)
    with pytest.raises(ValueError, match="timeout_s"):
        OpenGolfSimOutput("127.0.0.1", 3111, timeout_s=float("nan"))

    trimmed = OpenGolfSimOutput(" localhost ", free_port())
    assert trimmed.host == "localhost"
    trimmed.close()


def test_port_and_timeout_edge_cases() -> None:
    output = OpenGolfSimOutput("127.0.0.1", free_port(), timeout_s=1)
    assert output.timeout_s == 1.0
    output.close()

    with pytest.raises(ValueError, match="timeout_s"):
        OpenGolfSimOutput("127.0.0.1", free_port(), timeout_s=0)


def test_close_timeout_validation() -> None:
    output = OpenGolfSimOutput("127.0.0.1", free_port())
    with pytest.raises(ValueError, match="timeout_s"):
        output.close(timeout_s=True)
    with pytest.raises(ValueError, match="timeout_s"):
        output.close(timeout_s=float("inf"))
    output.close()


def test_submit_is_lazy_and_unavailable_localhost_reports_not_sent() -> None:
    statuses: list[str] = []
    output = OpenGolfSimOutput("127.0.0.1", free_port(), timeout_s=0.1, on_status=statuses.append)

    assert output._thread is None

    output.submit(OpenGolfSimShot(150.0, 12.5))
    assert output._thread is not None
    assert output.flush(timeout_s=2.0) is True
    assert output.close() is True

    assert "not connected" in statuses
    assert any(text.startswith("send failed (not sent):") for text in statuses)
    assert statuses[-1] == "closed"


def test_submit_status_success_and_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    statuses: list[str] = []
    output = OpenGolfSimOutput("127.0.0.1", free_port(), on_status=statuses.append)

    monkeypatch.setattr(
        output,
        "_send_now",
        lambda shot: {"status": 200, "message": "Shot received"},
    )
    output.submit(OpenGolfSimShot(150.0, 12.5))
    assert output.flush(timeout_s=2.0) is True
    assert output.close() is True

    assert "sent: Shot received" in statuses
    assert statuses[-1] == "closed"

    failed_statuses: list[str] = []
    failed = OpenGolfSimOutput("127.0.0.1", free_port(), on_status=failed_statuses.append)

    def fail_send(shot: OpenGolfSimShot) -> dict[str, object]:
        raise ConnectionError("receiver refused")

    monkeypatch.setattr(failed, "_send_now", fail_send)
    failed.submit(OpenGolfSimShot(150.0, 12.5))
    assert failed.flush(timeout_s=2.0) is True
    assert failed.close() is True

    assert any("send failed: receiver refused" in text for text in failed_statuses)
    assert failed_statuses[-1] == "closed"


def test_silent_server_returns_none_and_reports_sent_no_ack() -> None:
    statuses: list[str] = []
    # The server closes the connection after the shot, without an acknowledgement line.
    with _server(_reply(b"")) as port:
        output = OpenGolfSimOutput("127.0.0.1", port, timeout_s=BLOCK_S, on_status=statuses.append)
        try:
            output.submit(OpenGolfSimShot(150.0, 12.5))
            assert output.flush(timeout_s=BLOCK_S) is True
        finally:
            output.close()

    assert "sent (no acknowledgement)" in statuses
    assert statuses[-1] == "closed"


def test_fragmented_and_concatenated_responses() -> None:
    def fragmented(conn: socket.socket) -> None:
        """Connection 1: a JSON echo in two parts."""
        _read_line(conn)
        conn.sendall(b'{"type":"shot",')
        time.sleep(0.02)
        conn.sendall(b'"shot":{"ballSpeed":150.0}}\n')

    # Connection 2: a player event and the shot echo in one send.
    concatenated = _reply(
        b'{"type":"player","name":"Jordan"}\n{"type":"shot","shot":{"ballSpeed":150.0}}\n'
    )
    statuses: list[str] = []
    with _server(fragmented, concatenated) as port:
        output = OpenGolfSimOutput("127.0.0.1", port, timeout_s=BLOCK_S, on_status=statuses.append)
        try:
            r1 = output.send_now(OpenGolfSimShot(150.0, 12.5))
            assert r1 is not None and r1["type"] == "shot"
            output.submit(OpenGolfSimShot(150.0, 12.5))
            assert output.flush(timeout_s=BLOCK_S) is True
        finally:
            output.close()

    assert "sent: shot echoed" in statuses


def test_status_callback_exception_does_not_stop_worker() -> None:
    def bad_status(text: str) -> None:
        raise RuntimeError("status UI failed")

    output = OpenGolfSimOutput("127.0.0.1", free_port(), timeout_s=0.1, on_status=bad_status)
    output.submit(OpenGolfSimShot(150.0, 12.5))
    assert output.close() is True


def test_send_now_and_submit_are_refused_after_close() -> None:
    output = OpenGolfSimOutput("127.0.0.1", free_port())
    output.close()

    with pytest.raises(RuntimeError, match="closed"):
        output.send_now(OpenGolfSimShot(150.0, 12.5))
    with pytest.raises(RuntimeError, match="closed"):
        output.submit(OpenGolfSimShot(150.0, 12.5))
    with pytest.raises(RuntimeError, match="closed"):
        output.flush()


@pytest.mark.parametrize("key", ["Code", "status"])
@pytest.mark.parametrize("code", [400, 503, 499.0])
def test_status_at_or_above_400_is_refused(key: str, code: float) -> None:
    message = json.dumps({key: code, "message": "Refused by test"})
    with _server(_reply((message + "\n").encode("utf-8"))) as port:
        output = OpenGolfSimOutput("127.0.0.1", port, timeout_s=BLOCK_S)
        try:
            with pytest.raises(ConnectionError, match="Refused by test"):
                output.send_now(OpenGolfSimShot(150.0, 12.5))
        finally:
            output.close()


def test_nonnumeric_status_is_not_refused() -> None:
    with _server(_reply(b'{"status":NaN,"message":"Not numeric"}\n')) as port:
        output = OpenGolfSimOutput("127.0.0.1", port, timeout_s=BLOCK_S)
        try:
            response = output.send_now(OpenGolfSimShot(150.0, 12.5))
            assert response is not None and response["status"] != response["status"]
        finally:
            output.close()


def test_boolean_status_is_not_refused() -> None:
    with _server(_reply(b'{"status":true,"message":"Accepted type"}\n')) as port:
        output = OpenGolfSimOutput("127.0.0.1", port, timeout_s=BLOCK_S)
        try:
            response = output.send_now(OpenGolfSimShot(150.0, 12.5))
            assert response is not None and response["status"] is True
        finally:
            output.close()


def test_cli_nan_shot_returns_error(capsys: pytest.CaptureFixture[str]) -> None:
    code = opengolfsim_cli.main(
        [
            "--send",
            "--port",
            str(free_port()),  # not the default port, also if the check of the value fails
            "--ball-speed",
            "nan",
        ]
    )

    assert code == 1
    assert "ERROR:" in capsys.readouterr().out


def test_close_emits_closed_after_in_flight_shot_and_drops_pending(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    statuses: list[str] = []
    sent_speeds: list[float] = []
    output = OpenGolfSimOutput(DEFAULT_HOST, free_port(), on_status=statuses.append)
    started = threading.Event()
    release = threading.Event()

    def slow_send(shot: OpenGolfSimShot) -> dict[str, object]:
        sent_speeds.append(shot.ball_speed_mph)
        started.set()
        release.wait(2.0)
        return {"status": 200, "message": "Shot received"}

    monkeypatch.setattr(output, "_send_now", slow_send)
    output.submit(OpenGolfSimShot(150.0, 12.5))
    assert started.wait(2.0)
    output.submit(OpenGolfSimShot(155.0, 12.5))
    output.submit(OpenGolfSimShot(160.0, 12.5))

    assert output.close(timeout_s=0.0) is False
    assert "closed" not in statuses

    release.set()
    assert output.close(timeout_s=2.0) is True
    assert sent_speeds == [150.0]
    # Each shot gets one status: the two queued shots are reported as not sent at close().
    assert statuses == [
        "not connected",
        "send failed (not sent): output closed",
        "send failed (not sent): output closed",
        "sent: Shot received",
        "closed",
    ]


def test_oversized_acknowledgement_is_rejected() -> None:
    def too_long(conn: socket.socket) -> None:
        _read_line(conn)
        with contextlib.suppress(ConnectionError):  # the client closes before it read all bytes
            conn.sendall(b"x" * (MAX_RESPONSE_BYTES + 16))

    with _server(too_long) as port:
        output = OpenGolfSimOutput("127.0.0.1", port, timeout_s=BLOCK_S)
        try:
            with pytest.raises(ValueError, match="too long"):
                output.send_now(OpenGolfSimShot(150.0, 12.5))
        finally:
            output.close()


def test_cli_defaults_and_receiver_validation(capsys: pytest.CaptureFixture[str]) -> None:
    args = opengolfsim_cli.build_parser().parse_args(["--send"])
    assert args.host == DEFAULT_HOST
    assert args.port == DEFAULT_PORT

    assert opengolfsim_cli.main(["--receiver", "--port", "0"]) == 1
    assert "ERROR:" in capsys.readouterr().out


def test_cli_receiver_empty_disconnect_returns_error() -> None:
    port = free_port()
    stop = threading.Event()

    def connect_and_close() -> None:
        """Connect as soon as the receiver listens (the command makes its socket itself)."""
        while not stop.is_set():
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=1.0):
                    return
            except OSError:
                stop.wait(0.01)

    thread = threading.Thread(target=connect_and_close, daemon=True)
    thread.start()
    try:
        with pytest.raises(ValueError, match="without sending"):
            opengolfsim_cli.receive_once("127.0.0.1", port, timeout_s=BLOCK_S)
    finally:
        stop.set()
        thread.join(BLOCK_S)
    assert not thread.is_alive(), "the client thread of the test did not end"


# ---------------------------------------------------------------- reconnect (review of #171)


class _AcceptAndClose:
    """A fake OpenGolfSim that accepts each connection and closes it at once."""

    def __init__(self, port: int = 0) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", port))
        self.sock.listen(50)
        self.sock.settimeout(0.05)
        self.port = int(self.sock.getsockname()[1])
        assert self.port != DEFAULT_PORT
        self.accepts = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            self.accepts += 1
            conn.close()

    def close(self) -> None:
        self._stop.set()
        self._thread.join(BLOCK_S)
        assert not self._thread.is_alive(), "the server thread of the test did not end"
        self.sock.close()


class _Holding:
    """A fake OpenGolfSim that accepts connections, keeps them open and reads the lines."""

    def __init__(self, port: int = 0, *, answer: bool = True) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", port))
        self.sock.listen(5)
        self.sock.settimeout(0.05)
        self.port = int(self.sock.getsockname()[1])
        assert self.port != DEFAULT_PORT
        self.answer = answer
        self.accepts = 0
        self.lines: list[tuple[float, dict[str, object]]] = []
        self._conns: list[socket.socket] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            self.accepts += 1
            self._conns.append(conn)
            threading.Thread(target=self._read, args=(conn,), daemon=True).start()

    def _read(self, conn: socket.socket) -> None:
        conn.settimeout(0.05)
        buf = b""
        while not self._stop.is_set():
            try:
                chunk = conn.recv(4096)
            except TimeoutError:
                continue
            except OSError:
                return
            if not chunk:
                return
            buf += chunk
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                obj = json.loads(raw)
                self.lines.append((time.monotonic(), obj))
                if self.answer and obj.get("type") == "shot":
                    conn.sendall(json.dumps({"type": "shot", "shot": obj["shot"]}).encode() + b"\n")

    def shots(self) -> list[dict[str, object]]:
        return [obj for _, obj in self.lines if obj.get("type") == "shot"]

    def close(self) -> None:
        self._stop.set()
        self._thread.join(BLOCK_S)
        assert not self._thread.is_alive(), "the server thread of the test did not end"
        for conn in self._conns:
            conn.close()
        self.sock.close()


def _wait_for(predicate: Callable[[], bool], timeout_s: float) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def test_the_back_off_doubles_up_to_its_maximum() -> None:
    output = OpenGolfSimOutput("127.0.0.1", free_port(), reconnect_s=2.0, reconnect_max_s=15.0)
    assert [output._backoff(n) for n in range(1, 7)] == [2.0, 4.0, 8.0, 15.0, 15.0, 15.0]
    with pytest.raises(ValueError, match="reconnect_max_s"):
        OpenGolfSimOutput("127.0.0.1", free_port(), reconnect_s=2.0, reconnect_max_s=1.0)
    output.close()


def test_a_server_that_accepts_and_closes_gets_few_connects_and_few_statuses() -> None:
    server = _AcceptAndClose()
    statuses: list[str] = []
    output = OpenGolfSimOutput(
        "127.0.0.1",
        server.port,
        timeout_s=0.5,
        persistent=True,
        reconnect_s=0.2,
        reconnect_max_s=1.0,
        on_status=statuses.append,
    )
    try:
        output.start()
        time.sleep(2.0)
    finally:
        assert output.close(2.0) is True
        server.close()
    # The waits are 0.2, 0.4, 0.8, 1.0 s: connects at about 0, 0.2, 0.6, 1.4 s. Before the
    # correction: about 3500 connects and 7000 statuses in 2 s.
    assert 2 <= server.accepts <= 6, server.accepts
    assert len(statuses) <= 2 * server.accepts + 2
    connected = statuses.count("connected")
    disconnected = sum(1 for s in statuses if s.startswith("disconnected"))
    assert connected == server.accepts and abs(connected - disconnected) <= 1
    assert statuses[0] == "not connected" and statuses[-1] == "closed"


def test_a_refused_port_gives_few_attempts_and_one_disconnected_status() -> None:
    attempts: list[float] = []
    statuses: list[str] = []
    output = OpenGolfSimOutput(
        "127.0.0.1",
        free_port(),
        timeout_s=0.3,
        persistent=True,
        reconnect_s=0.2,
        reconnect_max_s=1.0,
        on_status=statuses.append,
    )
    real_connect = output._connect

    def counted() -> socket.socket:
        attempts.append(time.monotonic())
        return real_connect()

    output._connect = counted  # type: ignore[method-assign]
    try:
        output.start()
        time.sleep(2.0)
    finally:
        assert output.close(2.0) is True
    assert 2 <= len(attempts) <= 6, len(attempts)
    gaps = [b - a for a, b in zip(attempts, attempts[1:], strict=False)]
    assert all(gap >= 0.2 for gap in gaps), gaps
    assert statuses[0] == "not connected" and statuses[-1] == "closed"
    middle = statuses[1:-1]
    assert len(middle) == 1 and middle[0].startswith("disconnected: "), statuses


def test_the_connection_returns_within_the_back_off_maximum_after_the_server_comes_back() -> None:
    port = free_port()
    statuses: list[str] = []
    output = OpenGolfSimOutput(
        "127.0.0.1",
        port,
        timeout_s=0.3,
        persistent=True,
        reconnect_s=0.2,
        reconnect_max_s=0.8,
        on_status=statuses.append,
    )
    server: _Holding | None = None
    try:
        output.start()
        time.sleep(2.0)  # the back-off is at its maximum now
        assert "connected" not in statuses
        server = _Holding(port)
        started = time.monotonic()
        assert _wait_for(lambda: "connected" in statuses, 3.0)
        # The longest wait is the maximum of 0.8 s plus one connect time-out of 0.3 s.
        assert time.monotonic() - started <= 0.8 + 0.3 + 0.5
        assert _wait_for(lambda: server is not None and server.accepts == 1, 1.0)
    finally:
        assert output.close(2.0) is True
        if server is not None:
            server.close()


def test_a_waiting_shot_goes_at_once_when_the_server_is_there_and_does_not_spin() -> None:
    port = free_port()
    statuses: list[str] = []
    output = OpenGolfSimOutput(
        "127.0.0.1",
        port,
        timeout_s=0.5,
        persistent=True,
        reconnect_s=10.0,  # a long back-off: the shot must not wait for it
        reconnect_max_s=10.0,
        on_status=statuses.append,
    )
    server: _Holding | None = None
    try:
        output.start()
        assert _wait_for(lambda: any(s.startswith("disconnected") for s in statuses), 3.0)
        server = _Holding(port)
        sent_t = time.monotonic()
        output.submit(OpenGolfSimShot(150.0, 12.5))
        assert _wait_for(lambda: server is not None and len(server.shots()) == 1, 2.0)
        assert time.monotonic() - sent_t < 1.0
        assert output.flush(2.0) is True
        assert "sent: shot echoed" in statuses
    finally:
        assert output.close(2.0) is True
        if server is not None:
            server.close()


def test_a_shot_against_a_server_that_closes_gives_one_status_and_few_connects() -> None:
    server = _AcceptAndClose()
    statuses: list[str] = []
    output = OpenGolfSimOutput(
        "127.0.0.1",
        server.port,
        timeout_s=0.5,
        persistent=True,
        reconnect_s=0.5,
        reconnect_max_s=1.0,
        on_status=statuses.append,
    )
    try:
        output.start()
        time.sleep(0.2)
        output.submit(OpenGolfSimShot(150.0, 12.5))
        assert output.flush(3.0) is True
        time.sleep(0.5)
    finally:
        assert output.close(2.0) is True
        server.close()
    shot_statuses = [s for s in statuses if s.startswith(("sent", "send failed"))]
    assert len(shot_statuses) == 1, statuses
    assert server.accepts <= 5


def test_close_ends_the_persistent_worker_at_once_while_it_waits_for_an_answer() -> None:
    server = _Holding(answer=False)
    output = OpenGolfSimOutput("127.0.0.1", server.port, timeout_s=5.0, persistent=True)
    try:
        output.start()
        output.submit(OpenGolfSimShot(150.0, 12.5))
        assert _wait_for(lambda: len(server.shots()) == 1, 2.0)
        time.sleep(0.1)  # the worker waits up to 5 s for the answer
        started = time.monotonic()
        output.close(0.0)  # no wait in close
        assert time.monotonic() - started < 0.05
        thread = output._thread
        assert thread is not None
        thread.join(1.0)
        assert not thread.is_alive()
    finally:
        output.close(1.0)
        server.close()


def test_no_shot_is_written_after_close_returns_in_persistent_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review of #180 (F4): the worker took the shot, waited for the spacing, and wrote it after
    close(). Here close() comes during the spacing wait of the shot."""
    server = _Holding(answer=False)
    statuses: list[str] = []
    output = OpenGolfSimOutput(
        "127.0.0.1", server.port, timeout_s=1.0, persistent=True, on_status=statuses.append
    )
    shot_phase = threading.Event()
    in_wait = threading.Event()
    release = threading.Event()
    real_send_shot = output._send_persistent_shot
    real_space = output._space_write

    def send_shot(*args: object) -> float:
        shot_phase.set()
        return real_send_shot(*args)  # type: ignore[arg-type]

    def held_space(last_write_t: float) -> None:
        if shot_phase.is_set():  # the spacing wait of the shot (not of the device status)
            in_wait.set()
            release.wait(5.0)
        real_space(last_write_t)

    monkeypatch.setattr(output, "_send_persistent_shot", send_shot)
    monkeypatch.setattr(output, "_space_write", held_space)
    try:
        output.start()
        assert _wait_for(lambda: "connected" in statuses, 3.0)
        output.submit(OpenGolfSimShot(150.0, 12.5))
        assert in_wait.wait(3.0)
        output.close(0.0)  # returns at once; the worker is in the spacing wait
        release.set()
        thread = output._thread
        assert thread is not None
        thread.join(3.0)
        assert not thread.is_alive()
        time.sleep(0.3)  # the time for bytes to arrive at the server
        assert server.shots() == []
        assert "send failed (not sent): output closed" in statuses
        assert statuses[-1] == "closed"
    finally:
        release.set()
        output.close(1.0)
        server.close()


def test_no_shot_is_written_after_close_returns_in_per_shot_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review of #180 (F4): the shot in flight went after its blocking connect. Here close()
    comes during the connect."""
    import flopshot.output.opengolfsim as ogs

    server = _Holding(answer=False)
    statuses: list[str] = []
    output = OpenGolfSimOutput("127.0.0.1", server.port, timeout_s=1.0, on_status=statuses.append)
    in_connect = threading.Event()
    release = threading.Event()
    real_connect = socket.create_connection

    def held_connect(*args: Any, **kwargs: Any) -> socket.socket:
        sock = real_connect(*args, **kwargs)
        in_connect.set()
        release.wait(5.0)
        return sock

    monkeypatch.setattr(ogs.socket, "create_connection", held_connect)
    try:
        output.submit(OpenGolfSimShot(150.0, 12.5))
        assert in_connect.wait(3.0)
        output.close(0.0)
        release.set()
        thread = output._thread
        assert thread is not None
        thread.join(3.0)
        assert not thread.is_alive()
        time.sleep(0.3)
        assert server.accepts == 1  # the connect was made, the shot was not written
        assert server.shots() == []
        assert statuses == ["not connected", "send failed (not sent): output closed", "closed"]
    finally:
        release.set()
        output.close(1.0)
        server.close()


@pytest.mark.parametrize("persistent", [True, False])
def test_a_connect_without_an_answer_gives_a_plain_text(persistent: bool) -> None:
    """Review of #180 (F6): "OpenGolfSim is not running" showed as "disconnected: timed out"
    (on Windows a refused local port can time out)."""
    port = free_port()
    statuses: list[str] = []
    output = OpenGolfSimOutput(
        "127.0.0.1",
        port,
        timeout_s=0.3,
        persistent=persistent,
        reconnect_s=5.0,
        reconnect_max_s=5.0,
        on_status=statuses.append,
    )
    try:
        output.submit(OpenGolfSimShot(150.0, 12.5))
        assert output.flush(5.0) is True
    finally:
        assert output.close(2.0) is True
    plain = f"no answer from 127.0.0.1:{port} (is OpenGolfSim running?) ["
    failed = [s for s in statuses if s.startswith("send failed")]
    assert len(failed) == 1 and failed[0].startswith(f"send failed (not sent): {plain}"), statuses
    # The technical reason follows the text in brackets.
    assert failed[0].endswith(("[timed out]", "[connection refused]")), failed
    if persistent:
        down = [s for s in statuses if s.startswith("disconnected")]
        assert down == [f"disconnected: {failed[0].removeprefix('send failed (not sent): ')}"]


def test_import_flopshot_output_and_the_test_command_stay_light() -> None:
    """Review of #171: ``import flopshot.output`` pulled cv2, numpy and the link client."""
    code = (
        "import sys, flopshot.output, flopshot.output.cli, flopshot.output.opengolfsim; "
        "heavy = ('cv2', 'numpy', 'PySide6'); "
        "bad = sorted(m for m in sys.modules if m.split('.')[0] in heavy "
        "or m.startswith(('flopshot.core', 'flopshot.link', 'flopshot.analysis', "
        "'flopshot.output.integration'))); "
        "print(bad); sys.exit(1 if bad else 0)"
    )
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert run.returncode == 0, run.stdout + run.stderr
    # The names still come from the package (lazily).
    code = (
        "import flopshot.output as o; "
        "assert o.OpenGolfSimConfig().allow_estimated is True; "
        "assert o.ShotResult(60.0, 12.0).to_opengolfsim().ball_speed_mph > 0; "
        "assert 'OpenGolfSimBridge' in dir(o)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0


# The two tests below use the shared simulated server (tests/ogs_server.py, issue #425).


@pytest.mark.parametrize("persistent", [False, True])
@pytest.mark.parametrize("code", [200, 400])
def test_the_texts_of_opengolfsim_are_clean_and_not_long(persistent: bool, code: int) -> None:
    """Half of a surrogate pair is correct JSON, but UTF-8 cannot write it."""
    results: list[SendResult] = []
    with SimOpenGolfSim() as server:
        for text in ("bad \ud800", "x" * 5000):
            line = json.dumps({"Code": code, "Message": text}).encode() + b"\n"
            server.on_shot(Answer(line), count=1)
        out = OpenGolfSimOutput(
            server.host,
            server.port,
            persistent=persistent,
            on_shot_status=lambda _token, result: results.append(result),
        )
        try:
            for _ in range(2):
                out.submit(OpenGolfSimShot(100, 10))
            assert out.flush(10.0)
        finally:
            out.close()
    first, second = results
    if code == 200:
        assert (first.answer, first.text) == ("bad ?", "sent: bad ?")
        assert second.answer == "x" * 197 + "..."
    else:
        assert first.text == "send failed: bad ?"
        assert second.text == "send failed: " + "x" * 197 + "..."


def test_a_device_status_goes_only_when_it_is_not_the_last_one_on_the_connection() -> None:
    with SimOpenGolfSim() as server:
        out = OpenGolfSimOutput(
            server.host,
            server.port,
            persistent=True,
            reconnect_s=0.05,
            initial_device_status="busy",
        )
        out.start()
        try:
            server.wait_device("busy")
            for _ in range(200):  # the worker is slower: it sees "busy" again
                out.set_device_status("ready")
                out.set_device_status("busy")
            out.submit(OpenGolfSimShot(100, 10))
            assert out.flush(10.0)
            statuses = server.device_statuses()
            assert all(a != b for a, b in itertools.pairwise(statuses)), statuses
            # After a new connect the status goes again, also when it did not change.
            count = len(statuses)
            server.close_connections()
            server.wait_for(lambda: len(server.device_statuses()) > count, "status")
            assert server.device_statuses()[-1] == "busy"
        finally:
            out.close()
