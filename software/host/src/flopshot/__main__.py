"""Start point of the FlopShot capture app."""

from __future__ import annotations

import argparse
import platform
import sys
import time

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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="flopshot", description="FlopShot capture app")
    parser.add_argument("--version", action="version", version=f"flopshot {__version__}")
    parser.add_argument(
        "--env", action="store_true", help="show the versions and the clock resolution"
    )
    args = parser.parse_args(argv)
    if args.env:
        print(environment_report())
        return 0
    print(f"FlopShot capture app {__version__}: no functions yet (milestone 1). Use --env.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
