"""Start point of the FlopShot capture app: ``flopshot`` starts the window (milestone 4)."""

from __future__ import annotations

import argparse
import platform
import sys
import time
from pathlib import Path

from flopshot import __version__

DEFAULT_EVERY_S = 15.0


def environment_report() -> str:
    """Text with the versions and the clock resolution. Use it in bug reports."""
    clock = time.get_clock_info("time")
    return "\n".join(
        [
            f"FlopShot capture app {__version__}",
            f"Python {platform.python_version()} on {platform.platform()}",
            f"time.time(): {clock.implementation}, resolution {clock.resolution:.9f} s",
        ]
    )


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="flopshot", description="FlopShot capture app")
    p.add_argument("--version", action="version", version=f"flopshot {__version__}")
    p.add_argument("--env", action="store_true", help="show the versions and the clock resolution")
    where = p.add_mutually_exclusive_group()
    where.add_argument(
        "--sim", action="store_true", help="simulated controller (not the firmware) and cameras"
    )
    where.add_argument("--port", help="serial port of the controller, e.g. COM5")
    where.add_argument("--tcp", metavar="HOST:PORT", help="a flopshot-sim on a TCP port")
    p.add_argument(
        "--every",
        type=float,
        default=DEFAULT_EVERY_S,
        help="--sim: a shot each S seconds while the simulated controller is armed (default 15)",
    )
    p.add_argument("--seed", type=int, help="--sim: random seed of the simulator")
    p.add_argument(
        "--data-root", type=Path, help="data root (default %%USERPROFILE%%\\FlopShot\\data)"
    )
    p.add_argument("--camera-a", help="camera A: USB serial number or device path")
    p.add_argument("--camera-b", help="camera B: USB serial number or device path")
    p.add_argument("--no-cameras", action="store_true", help="do not open the cameras")
    p.add_argument(
        "--camera-mode",
        choices=("stream", "trigger"),
        default="stream",
        help="mode of the real cameras (default stream). trigger: the controller triggers "
        "the cameras (watch frames and watch flashes of the tee watcher; stream mode has none)",
    )
    return p


def tcp_port(text: str) -> int | None:
    """The port of HOST:PORT (1 to 65535), or None if the text is not valid."""
    _host, sep, port = text.rpartition(":")
    if not sep or not port.isdigit():
        return None
    number = int(port)
    return number if 1 <= number <= 65535 else None


def ignored_options(args: argparse.Namespace) -> list[str]:
    """Warnings for the options that the selected mode does not use."""
    out: list[str] = []
    if args.sim:
        unused = [
            name
            for name, given in (
                ("--no-cameras", args.no_cameras),
                ("--camera-a", args.camera_a is not None),
                ("--camera-b", args.camera_b is not None),
                ("--camera-mode", args.camera_mode != "stream"),
            )
            if given
        ]
        if unused:
            out.append(f"--sim uses the test cameras: {', '.join(unused)} is ignored.")
    else:
        unused = [
            name
            for name, given in (
                ("--every", args.every != DEFAULT_EVERY_S),
                ("--seed", args.seed is not None),
            )
            if given
        ]
        if unused:
            out.append(f"{', '.join(unused)} is ignored without --sim.")
    return out


def main(argv: list[str] | None = None) -> int:
    # First: the OpenCV environment, before anything imports cv2 (camera probe, issue #26).
    from flopshot.cameras import prepare_environment

    environment_ok = prepare_environment()
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.env:
        print(environment_report())
        return 0
    if not (args.sim or args.port or args.tcp):
        parser.error("give --sim, --port PORT or --tcp HOST:PORT")
    if args.tcp and tcp_port(args.tcp) is None:
        parser.error(
            "--tcp needs HOST:PORT with a port from 1 to 65535, for example 127.0.0.1:7878"
        )
    for text in ignored_options(args):
        print(f"WARNING {text}", flush=True)
    if not environment_ok:
        print("WARNING OpenCV was loaded before the app set its environment.", flush=True)

    from flopshot.ui.app import AppOptions, run_app

    options = AppOptions(
        sim=args.sim,
        port=args.port,
        tcp=args.tcp,
        camera_a=args.camera_a,
        camera_b=args.camera_b,
        no_cameras=args.no_cameras,
        data_root=args.data_root,
        every=args.every,
        seed=args.seed,
        camera_mode=args.camera_mode,
    )
    return run_app(options)


if __name__ == "__main__":
    sys.exit(main())
