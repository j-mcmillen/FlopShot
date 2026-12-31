"""Command line of the simulated controller: ``flopshot-sim``.

THE SIMULATOR IS NOT THE FIRMWARE. It follows controller-link.md section 7 as written.
"""

from __future__ import annotations

import argparse
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from flopshot.link.protocol import CONTROLLER_PARTS, RESET_REASONS
from flopshot.sim.controller import PROTO, PROTOS
from flopshot.sim.output import SimFaults
from flopshot.sim.server import DEFAULT_PORT, ReplayServer, SimServer


def _type_nth(text: str) -> tuple[str, set[int]]:
    kind, sep, numbers = text.partition(":")
    try:
        values = {int(n) for n in numbers.split(",")} if sep else set()
    except ValueError:
        values = set()
    if not kind or not values or min(values) < 1:
        raise argparse.ArgumentTypeError(f"expected TYPE:N[,N...], got {text!r}")
    return kind, values


def _cmd_ms(text: str) -> tuple[str, float]:
    cmd, sep, ms = text.partition(":")
    try:
        value = float(ms)
    except ValueError:
        value = -1.0
    if not sep or not cmd or value < 0:
        raise argparse.ArgumentTypeError(f"expected COMMAND:MS, got {text!r}")
    return cmd, value / 1000


def _positive_s(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        value = 0.0
    if not 0 < value <= threading.TIMEOUT_MAX:
        raise argparse.ArgumentTypeError(f"expected seconds, more than 0, got {text!r}")
    return value


def _parts(text: str) -> tuple[str, ...]:
    names = {n.strip() for n in text.split(",")}
    if not names <= set(CONTROLLER_PARTS):
        raise argparse.ArgumentTypeError(
            f"expected names of {', '.join(CONTROLLER_PARTS)}, with commas, got {text!r}"
        )
    return tuple(p for p in CONTROLLER_PARTS if p in names)  # the sequence of the firmware


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="flopshot-sim",
        description="Simulated FlopShot controller on a TCP port. "
        "NOT THE FIRMWARE: it follows controller-link.md (protocol version 11, firmware "
        "0.15.0; --proto 10 for firmware 0.14.0, "
        "--proto 9 for firmware 0.13.0, --proto 8 for firmware 0.12.0, --proto 7 for "
        "firmware 0.11.0, --proto 6 for firmware 0.8.0, --proto 5 for firmware 0.7.0, --proto 4 "
        "for firmware 0.6.1, --proto 3 for firmware 0.5.0, --proto 2 for firmware 0.4.0).",
    )
    p.add_argument("--host", default="127.0.0.1", help="address to listen on (default 127.0.0.1)")
    p.add_argument(
        "--port", type=int, default=DEFAULT_PORT, help=f"TCP port (default {DEFAULT_PORT})"
    )
    p.add_argument(
        "--replay", type=Path, metavar="LINK_LOG", help="send the received lines of a link.log file"
    )
    p.add_argument("--speed", type=float, default=1.0, help="replay speed factor (default 1.0)")
    p.add_argument("--seed", type=int, help="random seed (boot values, noise)")
    p.add_argument("--bank-mv", type=int, default=14_980, help="simulated bank voltage in mV")
    p.add_argument("--no-cameras", action="store_true", help="no shutter signals")
    p.add_argument("--shot-every", type=float, metavar="S", help="a radar shot every S s in READY")
    p.add_argument(
        "--proto",
        type=int,
        choices=PROTOS,
        default=PROTO,
        help="protocol version: 11 (firmware 0.15.0, default), 10 (firmware 0.14.0), "
        "9 (firmware 0.13.0), 8 "
        "(firmware 0.12.0), 7 (firmware 0.11.0), 6 (firmware 0.8.0), 5 (firmware 0.7.0), 4 "
        "(firmware 0.6.1), 3 (firmware 0.5.0) or 2 (firmware 0.4.0)",
    )
    p.add_argument(
        "--reset-on-connect",
        action="store_true",
        help="restart at each connection (as a DTR reset)",
    )
    g = p.add_argument_group("fault injection")
    g.add_argument(
        "--drop",
        type=_type_nth,
        action="append",
        default=[],
        metavar="TYPE:N[,N]",
        help="drop the N-th line of a record type (text: console text); repeat it",
    )
    g.add_argument(
        "--corrupt",
        type=_type_nth,
        action="append",
        default=[],
        metavar="TYPE:N[,N]",
        help="cut the N-th line of a record type in the middle",
    )
    g.add_argument(
        "--drop-probability",
        type=float,
        default=0.0,
        metavar="P",
        help="drop each line with probability P",
    )
    g.add_argument(
        "--line-delay-ms", type=float, default=0.0, help="wait after each line (slow link)"
    )
    g.add_argument(
        "--rate", type=float, default=0.0, metavar="BYTES_PER_S", help="limit the link speed"
    )
    g.add_argument(
        "--busy-wait-ms",
        type=float,
        default=0.0,
        metavar="MS",
        help="busy port: during a dump, each ack and each state record waits this time behind "
        "the dump lines (more than 600: the record is then dropped, as in the firmware); use it "
        "with --rate",
    )
    g.add_argument(
        "--ack-delay",
        type=_cmd_ms,
        action="append",
        default=[],
        metavar="CMD:MS",
        help="extra time before the ack of a command; repeat it",
    )
    g.add_argument(
        "--restart-every", type=float, metavar="S", help="restart the controller every S s"
    )
    g.add_argument(
        "--restart-disconnect", action="store_true", help="close the connection at each restart"
    )
    g.add_argument(
        "--fault-after", type=float, metavar="S", help="send a fault S s after the start"
    )
    g.add_argument(
        "--health-fail",
        type=_parts,
        default=(),
        metavar="PART[,PART]",
        help="the hello record reports a start failure of these parts, for example radar,mic "
        "(protocol 7 or later; the parts still operate)",
    )
    g.add_argument(
        "--reset-reason",
        choices=RESET_REASONS,
        default="power_on",
        help="the reset reason in the hello record (protocol 7 or later, default power_on)",
    )
    silent = g.add_mutually_exclusive_group()
    silent.add_argument(
        "--silent",
        action="store_true",
        help="give no answer from the start; the connection stays open, and the commands are "
        "still executed",
    )
    silent.add_argument(
        "--silent-after",
        type=_positive_s,
        metavar="S",
        help="give no answer from S s after the start",
    )
    g.add_argument(
        "--silent-for",
        type=_positive_s,
        metavar="S",
        help="with --silent or --silent-after: answer again after S s",
    )
    return p


def run_silence(
    faults: SimFaults, stop: threading.Event, after_s: float | None, for_s: float | None
) -> None:
    """Set the fault ``silent`` after ``after_s`` (None: now) and clear it ``for_s`` later
    (None: never). Returns early when ``stop`` is set."""
    if after_s is not None and stop.wait(after_s):
        return
    faults.silent = True
    print("silent: the controller does not answer")
    if for_s is not None and not stop.wait(for_s):
        faults.silent = False
        print("silent off: the controller answers again")


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.silent_for is not None and not args.silent and args.silent_after is None:
        parser.error("--silent-for needs --silent or --silent-after")
    if args.proto < 7 and (args.health_fail or args.reset_reason != "power_on"):
        parser.error("--health-fail and --reset-reason need --proto 7 or later")
    if args.replay is not None:
        replay = ReplayServer(args.replay, args.host, args.port, speed=args.speed)
        replay.start()
        print(
            f"flopshot-sim: replay of {args.replay} ({len(replay.lines)} lines) on {replay.address}"
        )
        print("Stop with Ctrl+C.")
        return _wait(replay.close)

    faults = SimFaults(
        drop_nth=dict(args.drop),
        corrupt_nth=dict(args.corrupt),
        drop_probability=args.drop_probability,
        line_delay_s=args.line_delay_ms / 1000,
        rate_bytes_per_s=args.rate,
        busy_wait_s=args.busy_wait_ms / 1000,
        ack_delay_s=dict(args.ack_delay),
        silent=args.silent,
        seed=args.seed or 1,
    )
    server = SimServer(
        args.host,
        args.port,
        faults=faults,
        restart_on_connect=args.reset_on_connect,
        seed=args.seed,
        bank_mv=args.bank_mv,
        cameras=not args.no_cameras,
        shot_every_s=args.shot_every,
        proto=args.proto,
        reset_reason=args.reset_reason,
        health_failed=args.health_fail,
    )
    server.start()
    print(f"flopshot-sim: SIMULATED controller (not the firmware) on {server.address}")
    print(
        f"boot {server.controller.boot}. Connect with: flopshot-link-check --tcp {server.address}"
    )
    print("Stop with Ctrl+C.")
    stop = threading.Event()
    if args.restart_every:

        def restarts() -> None:
            while not stop.wait(args.restart_every):
                server.restart(disconnect=args.restart_disconnect)
                print(f"restart: boot {server.controller.boot}")

        threading.Thread(target=restarts, daemon=True).start()
    if args.fault_after is not None:

        def fault() -> None:
            if not stop.wait(args.fault_after):
                server.controller.inject_fault()
                print("fault sent")

        threading.Thread(target=fault, daemon=True).start()
    if args.silent or args.silent_after is not None:
        threading.Thread(
            target=run_silence,
            args=(faults, stop, args.silent_after, args.silent_for),
            daemon=True,
        ).start()

    def close() -> None:
        stop.set()
        server.close()

    return _wait(close)


def _wait(close: Callable[[], None]) -> int:
    try:
        while True:
            time.sleep(0.5)  # a sleep, not a wait on a lock: Ctrl+C operates also on Windows
    except KeyboardInterrupt:
        pass
    finally:
        close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
