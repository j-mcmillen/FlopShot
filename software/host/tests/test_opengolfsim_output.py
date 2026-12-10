from __future__ import annotations

import json
import socket
import subprocess
import sys
import threading

import numpy as np
import pytest

from flopshot.output import cli as opengolfsim_cli
from flopshot.output.opengolfsim import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    MAX_RESPONSE_BYTES,
    OpenGolfSimOutput,
    OpenGolfSimShot,
)


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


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
    port = free_port()
    received: list[dict[str, object]] = []

    def server() -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))
            sock.listen(1)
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
    port = free_port()

    def server() -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))
            sock.listen(1)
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
        with pytest.raises(ConnectionError, match="Bad shot"):
            output.send_now(OpenGolfSimShot(150.0, 12.5))
        with pytest.raises(ConnectionError, match="Unable to parse payload"):
            output.send_now(OpenGolfSimShot(150.0, 12.5))
    finally:
        output.close()
        thread.join(2)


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
    port = free_port()

    def server() -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))
            sock.listen(1)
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
    port = free_port()

    def server() -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))
            sock.listen(1)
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
                    b'{"type":"player","name":"Justin"}\n{"type":"shot","shot":{"ballSpeed":150.0}}\n'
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
    port = free_port()

    def server() -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))
            sock.listen(1)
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
    port = free_port()

    def server() -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))
            sock.listen(1)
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
    port = free_port()

    def server() -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))
            sock.listen(1)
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
    assert statuses == ["not connected", "sent: Shot received", "closed"]


def test_oversized_acknowledgement_is_rejected() -> None:
    port = free_port()

    def server() -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))
            sock.listen(1)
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


def test_output_does_not_import_qt() -> None:
    code = (
        "import sys, flopshot.output, flopshot.output.cli; "
        "qt = ('PySide6', 'pyqtgraph', 'shiboken6'); "
        "bad = [m for m in sys.modules if m.split('.')[0] in qt]; "
        "sys.exit(1 if bad else 0)"
    )
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0
