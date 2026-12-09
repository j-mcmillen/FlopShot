from __future__ import annotations

import json
import socket
import threading

import pytest

from flopshot.output.opengolfsim import OpenGolfSimOutput, OpenGolfSimShot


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
        response = output.send_now(
            OpenGolfSimShot(150.0, 12.5, -2.5, 2500.0, -3.2)
        )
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
    with pytest.raises(ValueError, match="host"):
        OpenGolfSimOutput("", 3111)
