from __future__ import annotations

import json
import socket
import threading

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
            "totalSpin": 2500.0,
            "spinAxis": -3.2,
        },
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

    assert response["status"] == 200
    assert len(received) == 1
    assert received[0]["unit"] == "imperial"
    assert received[0]["shot"] == {
        "ballSpeed": 150.0,
        "verticalLaunchAngle": 12.5,
        "horizontalLaunchAngle": -2.5,
        "spinSpeed": 2500.0,
        "totalSpin": 2500.0,
        "spinAxis": -3.2,
    }


def test_refused_acknowledgement() -> None:
    port = free_port()

    def server() -> None:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("127.0.0.1", port))
            sock.listen(1)
            connection, _ = sock.accept()
            with connection:
                connection.recv(4096)
                connection.sendall(b'{"Code":400,"Message":"Bad shot"}\n')

    thread = threading.Thread(target=server)
    thread.start()
    output = OpenGolfSimOutput("127.0.0.1", port)
    try:
        with pytest.raises(ConnectionError, match="Bad shot"):
            output.send_now(OpenGolfSimShot(150.0, 12.5))
    finally:
        output.close()
        thread.join(2)


def test_invalid_configuration() -> None:
    with pytest.raises(ValueError, match="port"):
        OpenGolfSimOutput("127.0.0.1", 0)
    with pytest.raises(ValueError, match="port"):
        OpenGolfSimOutput("127.0.0.1", True)
    with pytest.raises(ValueError, match="port"):
        OpenGolfSimOutput("127.0.0.1", 3111.0)
    with pytest.raises(ValueError, match="host"):
        OpenGolfSimOutput("", 3111)
    with pytest.raises(ValueError, match="string"):
        OpenGolfSimOutput(None, 3111)
    with pytest.raises(ValueError, match="timeout_s"):
        OpenGolfSimOutput("127.0.0.1", 3111, timeout_s=True)
    with pytest.raises(ValueError, match="timeout_s"):
        OpenGolfSimOutput("127.0.0.1", 3111, timeout_s=float("nan"))


def test_port_and_timeout_edge_cases() -> None:
    output = OpenGolfSimOutput("127.0.0.1", 3111, timeout_s=1)
    assert output.timeout_s == 1.0
    output.close()

    with pytest.raises(ValueError, match="timeout_s"):
        OpenGolfSimOutput("127.0.0.1", 3111, timeout_s=0)


def test_close_timeout_validation() -> None:
    output = OpenGolfSimOutput("127.0.0.1", 3111)
    with pytest.raises(ValueError, match="timeout_s"):
        output.close(timeout_s=True)
    with pytest.raises(ValueError, match="timeout_s"):
        output.close(timeout_s=float("inf"))
    output.close()


def test_submit_is_lazy_and_close_stops_worker() -> None:
    statuses: list[str] = []
    output = OpenGolfSimOutput("127.0.0.1", free_port(), timeout_s=0.1, on_status=statuses.append)

    assert output._thread is None

    output.submit(OpenGolfSimShot(150.0, 12.5))
    assert output._thread is not None
    assert output.close() is True

    assert "not connected" in statuses
    assert statuses[-1] == "closed"


def test_submit_status_success_and_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    statuses: list[str] = []
    output = OpenGolfSimOutput("127.0.0.1", 3111, on_status=statuses.append)

    monkeypatch.setattr(
        output,
        "_send_now",
        lambda shot: {"status": 200, "message": "Shot received"},
    )
    output.submit(OpenGolfSimShot(150.0, 12.5))
    output.close()

    assert "sent: Shot received" in statuses

    failed_statuses: list[str] = []
    failed = OpenGolfSimOutput("127.0.0.1", 3111, on_status=failed_statuses.append)

    def fail_send(shot: OpenGolfSimShot) -> dict[str, object]:
        raise OSError("receiver unavailable")

    monkeypatch.setattr(failed, "_send_now", fail_send)
    failed.submit(OpenGolfSimShot(150.0, 12.5))
    failed.close()

    assert any("send failed: receiver unavailable" in text for text in failed_statuses)


def test_status_callback_exception_does_not_stop_worker() -> None:
    def bad_status(text: str) -> None:
        raise RuntimeError("status UI failed")

    output = OpenGolfSimOutput("127.0.0.1", free_port(), timeout_s=0.1, on_status=bad_status)
    output.submit(OpenGolfSimShot(150.0, 12.5))
    assert output.close() is True


def test_send_now_and_submit_are_refused_after_close() -> None:
    output = OpenGolfSimOutput("127.0.0.1", 3111)
    output.close()

    with pytest.raises(RuntimeError, match="closed"):
        output.send_now(OpenGolfSimShot(150.0, 12.5))
    with pytest.raises(RuntimeError, match="closed"):
        output.submit(OpenGolfSimShot(150.0, 12.5))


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
        assert response["status"] != response["status"]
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
        assert response["status"] is True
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


def test_close_emits_closed_after_queued_shot_and_returns_bool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    statuses: list[str] = []
    output = OpenGolfSimOutput(DEFAULT_HOST, DEFAULT_PORT, on_status=statuses.append)
    started = threading.Event()
    release = threading.Event()

    def slow_send(shot: OpenGolfSimShot) -> dict[str, object]:
        started.set()
        release.wait(2.0)
        return {"status": 200, "message": "Shot received"}

    monkeypatch.setattr(output, "_send_now", slow_send)
    output.submit(OpenGolfSimShot(150.0, 12.5))
    assert started.wait(2.0)

    assert output.close(timeout_s=0.0) is False
    assert "closed" not in statuses

    release.set()
    assert output.close(timeout_s=2.0) is True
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
