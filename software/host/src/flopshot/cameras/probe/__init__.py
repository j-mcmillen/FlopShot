"""Camera probe (issue #26): what the cameras can do with OpenCV on the capture computer.

Run it with `uv run flopshot-camera-probe`. The README of software/host tells how.
This module imports no OpenCV code at import time: main() sets an OpenCV variable first.
"""

from __future__ import annotations


def main(argv: list[str] | None = None) -> int:
    from flopshot.cameras.probe.cli import main as cli_main

    return cli_main(argv)


__all__ = ["main"]
