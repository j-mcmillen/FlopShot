"""Command-line tools for OpenGolfSim output tests."""

from __future__ import annotations

import argparse
import json
import socket

from .opengolfsim import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    MAX_RESPONSE_BYTES,
    OpenGolfSimOutput,
    OpenGolfSimShot,
    validate_endpoint,
)


def receive_once(host: str, port: int, *, timeout_s: float | None = None) -> None:
    """Receive one newline JSON shot and print its payload."""
    clean_host, clean_port = validate_endpoint(host, port)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((clean_host, clean_port))
        server.listen(1)
        server.settimeout(0.5 if timeout_s is None else timeout_s)
        print(f"Listening on {clean_host}:{clean_port}", flush=True)
        while True:
            try:
                connection, address = server.accept()
                break
            except TimeoutError:
                if timeout_s is not None:
                    raise
        with connection:
            connection.settimeout(5.0 if timeout_s is None else timeout_s)
            print(f"Connected from {address}", flush=True)
            data = b""
            while b"\n" not in data:
                part = connection.recv(4096)
                if not part:
                    break
                data += part
                if len(data) > MAX_RESPONSE_BYTES:
                    raise ValueError("incoming shot line exceeds maximum size")
            line = data.split(b"\n", 1)[0]
            if not line.strip():
                raise ValueError("client closed without sending a shot")
            payload = json.loads(line.decode("utf-8"))
            print(json.dumps(payload, indent=2), flush=True)
            connection.sendall(json.dumps(payload, separators=(",", ":")).encode("utf-8") + b"\n")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="flopshot-opengolfsim-test")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--receiver", action="store_true", help="receive one test shot")
    mode.add_argument("--send", action="store_true", help="send one test shot")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--ball-speed", type=float, default=150.0)
    parser.add_argument("--vla", type=float, default=12.5)
    parser.add_argument("--hla", type=float, default=0.0)
    parser.add_argument("--spin", type=float, default=0.0)
    parser.add_argument("--spin-axis", type=float, default=0.0)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    output: OpenGolfSimOutput | None = None
    try:
        if args.receiver:
            receive_once(args.host, args.port)
            return 0

        shot = OpenGolfSimShot(
            ball_speed_mph=args.ball_speed,
            vertical_launch_angle_deg=args.vla,
            horizontal_launch_angle_deg=args.hla,
            spin_speed_rpm=args.spin,
            spin_axis_deg=args.spin_axis,
        )
        output = OpenGolfSimOutput(args.host, args.port)
        response = output.send_now(shot)
        if response is None:
            print("Sent (no acknowledgement)", flush=True)
        else:
            print(json.dumps(response, indent=2), flush=True)
        return 0
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", flush=True)
        return 1
    finally:
        if output is not None:
            output.close()


if __name__ == "__main__":
    raise SystemExit(main())
