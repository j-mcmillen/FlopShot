from __future__ import annotations

import json
import socket
import struct
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from typing import Any

import numpy as np
import pytest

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


def listener() -> tuple[socket.socket, int]:
    """A socket that listens on a free port, and its port. The test makes it before the thread
    of the server starts: a client that connects before the first ``accept`` is not refused."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    sock.listen(1)
    return sock, int(sock.getsockname()[1])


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
    sock, port = listener()
    received: list[dict[str, object]] = []

    def server() -> None:
        with sock:
            connection, _ = sock.accept()
            with connection:
                data = b""
                while b"\n" not in data:
                    part = connection.recv(4096)
                    if not part:
                        break
                    data += part
                received.append(json.loads(data.split(b"\n", 1)[0].decode("utf-8")))
                connection.sendall(b'{"status":200,"message":"Shot received"}\n')

    thread = threading.Thread(target=server)
    thread.start()

    output = OpenGolfSimOutput("127.0.0.1", port)
    try:
        response = output.send_now(OpenGolfSimShot(150.0, 12.5, -2.5, 2500.0, -3.2))
    finally:
        output.close()
        thread.join(2)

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


def test_refused_acknowledgement_and_error_key() -> None:
    sock, port = listener()

    def server() -> None:
        with sock:
            for reply in (
                b'{"Code":400,"Message":"Bad shot"}\n',
                b'{"status":400,"error":"Unable to parse payload"}\n',
            ):
                connection, _ = sock.accept()
                with connection:
                    connection.recv(4096)
                    connection.sendall(reply)

    thread = threading.Thread(target=server)
    thread.start()
    output = OpenGolfSimOutput("127.0.0.1", port)
    try:
        with pytest.raises(ShotRefused, match="Bad shot"):
            output.send_now(OpenGolfSimShot(150.0, 12.5))
        with pytest.raises(ShotRefused, match="Unable to parse payload"):
            output.send_now(OpenGolfSimShot(150.0, 12.5))
    finally:
        output.close()
        thread.join(2)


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
    sock, port = listener()
    assert port != DEFAULT_PORT
    thread: threading.Thread | None = None
    if reply is None:
        sock.close()
    else:

        def server() -> None:
            with sock:
                connection, _ = sock.accept()
                with connection, connection.makefile("rb") as lines:
                    for line in lines:
                        if json.loads(line)["type"] == "shot":
                            connection.sendall(reply)
                            if reset:
                                _reset_at_close(connection)
                            return

        thread = threading.Thread(target=server, daemon=True)
        thread.start()
    results: list[tuple[object, SendResult]] = []
    statuses: list[str] = []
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
        if thread is not None:
            thread.join(2)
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
    sock, port = listener()

    def server() -> None:
        with sock:
            connection, _ = sock.accept()
            with connection:
                connection.recv(4096)
                # Close without sending an acknowledgement line.

    thread = threading.Thread(target=server)
    thread.start()
    statuses: list[str] = []
    output = OpenGolfSimOutput("127.0.0.1", port, timeout_s=0.2, on_status=statuses.append)
    try:
        output.submit(OpenGolfSimShot(150.0, 12.5))
        assert output.flush(timeout_s=2.0) is True
    finally:
        output.close()
        thread.join(2)

    assert "sent (no acknowledgement)" in statuses
    assert statuses[-1] == "closed"


def test_fragmented_and_concatenated_responses() -> None:
    sock, port = listener()

    def server() -> None:
        with sock:
            # Connection 1: fragmented JSON echo across two chunks.
            conn1, _ = sock.accept()
            with conn1:
                conn1.recv(4096)
                conn1.sendall(b'{"type":"shot",')
                threading.Event().wait(0.02)
                conn1.sendall(b'"shot":{"ballSpeed":150.0}}\n')
            # Connection 2: concatenated player event + shot echo in one send.
            conn2, _ = sock.accept()
            with conn2:
                conn2.recv(4096)
                conn2.sendall(
                    b'{"type":"player","name":"Jordan"}\n{"type":"shot","shot":{"ballSpeed":150.0}}\n'
                )

    thread = threading.Thread(target=server)
    thread.start()
    statuses: list[str] = []
    output = OpenGolfSimOutput("127.0.0.1", port, timeout_s=1.0, on_status=statuses.append)
    try:
        r1 = output.send_now(OpenGolfSimShot(150.0, 12.5))
        assert r1 is not None and r1["type"] == "shot"
        output.submit(OpenGolfSimShot(150.0, 12.5))
        assert output.flush(timeout_s=2.0) is True
    finally:
        output.close()
        thread.join(2)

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
    sock, port = listener()

    def server() -> None:
        with sock:
            connection, _ = sock.accept()
            with connection:
                connection.recv(4096)
                message = json.dumps({key: code, "message": "Refused by test"})
                connection.sendall((message + "\n").encode("utf-8"))

    thread = threading.Thread(target=server)
    thread.start()
    output = OpenGolfSimOutput("127.0.0.1", port)
    try:
        with pytest.raises(ConnectionError, match="Refused by test"):
            output.send_now(OpenGolfSimShot(150.0, 12.5))
    finally:
        output.close()
        thread.join(2)


def test_nonnumeric_status_is_not_refused() -> None:
    sock, port = listener()

    def server() -> None:
        with sock:
            connection, _ = sock.accept()
            with connection:
                connection.recv(4096)
                connection.sendall(b'{"status":NaN,"message":"Not numeric"}\n')

    thread = threading.Thread(target=server)
    thread.start()
    output = OpenGolfSimOutput("127.0.0.1", port)
    try:
        response = output.send_now(OpenGolfSimShot(150.0, 12.5))
        assert response is not None and response["status"] != response["status"]
    finally:
        output.close()
        thread.join(2)


def test_boolean_status_is_not_refused() -> None:
    sock, port = listener()

    def server() -> None:
        with sock:
            connection, _ = sock.accept()
            with connection:
                connection.recv(4096)
                connection.sendall(b'{"status":true,"message":"Accepted type"}\n')

    thread = threading.Thread(target=server)
    thread.start()
    output = OpenGolfSimOutput("127.0.0.1", port)
    try:
        response = output.send_now(OpenGolfSimShot(150.0, 12.5))
        assert response is not None and response["status"] is True
    finally:
        output.close()
        thread.join(2)


def test_cli_nan_shot_returns_error(capsys: pytest.CaptureFixture[str]) -> None:
    code = opengolfsim_cli.main(
        [
            "--send",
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
    sock, port = listener()

    def server() -> None:
        with sock:
            connection, _ = sock.accept()
            with connection:
                connection.recv(4096)
                connection.sendall(b"x" * (MAX_RESPONSE_BYTES + 16))

    thread = threading.Thread(target=server)
    thread.start()
    output = OpenGolfSimOutput("127.0.0.1", port)
    try:
        with pytest.raises(ValueError, match="too long"):
            output.send_now(OpenGolfSimShot(150.0, 12.5))
    finally:
        output.close()
        thread.join(2)


def test_cli_defaults_and_receiver_validation(capsys: pytest.CaptureFixture[str]) -> None:
    args = opengolfsim_cli.build_parser().parse_args(["--send"])
    assert args.host == DEFAULT_HOST
    assert args.port == DEFAULT_PORT

    assert opengolfsim_cli.main(["--receiver", "--port", "0"]) == 1
    assert "ERROR:" in capsys.readouterr().out


def test_cli_receiver_empty_disconnect_returns_error() -> None:
    port = free_port()

    def connect_and_close() -> None:
        for _ in range(50):
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=1.0):
                    return
            except OSError:
                threading.Event().wait(0.01)

    thread = threading.Thread(target=connect_and_close, daemon=True)
    thread.start()
    try:
        with pytest.raises(ValueError, match="without sending"):
            opengolfsim_cli.receive_once("127.0.0.1", port, timeout_s=2.0)
    finally:
        thread.join(2)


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
        self._thread.join(2.0)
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
        self._thread.join(2.0)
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
