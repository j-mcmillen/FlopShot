"""``python -m flopshot.synth.study``: run the camera geometry study (task V2-T6, #74)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from flopshot.synth.study.run import run_study


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m flopshot.synth.study",
        description="Camera geometry study: writes CSV tables and results.md (fixed seeds).",
    )
    ap.add_argument(
        "--out",
        type=Path,
        default=Path("camera-geometry-study"),
        help="output folder (default: ./camera-geometry-study)",
    )
    ap.add_argument(
        "--quick", action="store_true", help="a small subset (for tests; not the results)"
    )
    args = ap.parse_args(argv)
    result = run_study(args.out, quick=args.quick, log=lambda s: print(s, flush=True))
    print(f"recommended: {result['arrangement'].label}, plan {result['plan'].label}")
    print(f"tables: {args.out / 'results.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
