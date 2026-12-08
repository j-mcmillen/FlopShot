"""Start point of the FlopShot capture app: ``flopshot`` starts the window (milestone 4)."""

from __future__ import annotations

import argparse
import platform
import sys
import time
from pathlib import Path

from flopshot import __version__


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
        default=15.0,
        help="--sim: a shot each S seconds while the simulated controller is armed (default 15)",
    )
    p.add_argument("--seed", type=int, help="--sim: random seed of the simulator")
    p.add_argument(
        "--data-root", type=Path, help="data root (default %%USERPROFILE%%\\FlopShot\\data)"
    )
    p.add_argument("--camera-a", help="camera A: USB serial number or device path")
    p.add_argument("--camera-b", help="camera B: USB serial number or device path")
    p.add_argument("--no-cameras", action="store_true", help="do not open the cameras")
    return p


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
    if args.tcp and ":" not in args.tcp:
        parser.error("--tcp needs HOST:PORT, for example 127.0.0.1:7878")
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
    )
    return run_app(options)


if __name__ == "__main__":
    sys.exit(main())
