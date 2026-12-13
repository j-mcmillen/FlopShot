"""``python -m flopshot.synth.study``: run the camera geometry study (task V2-T6, #74).

``--detector``: measure the first detector of ``flopshot.analysis`` on the images of three
steps of the study (issue #188, ``detector``) in place of the full study."""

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
        default=None,
        help="output folder (default: ./camera-geometry-study, with --detector "
        "./camera-geometry-study-detector)",
    )
    ap.add_argument(
        "--quick", action="store_true", help="a small subset (for tests; not the results)"
    )
    ap.add_argument(
        "--cache",
        type=Path,
        default=None,
        help="keep each stage in this folder; a new run continues from it (same files)",
    )
    ap.add_argument(
        "--detector",
        action="store_true",
        help="the first detector on the images of the study (issue #188): writes the "
        "detector_* tables only (default --out: ./camera-geometry-study-detector)",
    )
    ap.add_argument(
        "--strobe",
        action="append",
        choices=("centre", "enclosure"),
        help="with --detector: measure only this strobe position (repeat for more)",
    )
    args = ap.parse_args(argv)
    if args.detector:
        from flopshot.synth.study.detector import run_detector_study

        out = args.out if args.out is not None else Path("camera-geometry-study-detector")
        run_detector_study(
            out,
            quick=args.quick,
            strobes=tuple(args.strobe) if args.strobe else None,
            log=lambda s: print(s, flush=True),
            cache_dir=args.cache,
        )
        print(f"tables: {out / 'results.md'}")
        return 0
    out = args.out if args.out is not None else Path("camera-geometry-study")
    result = run_study(
        out, quick=args.quick, log=lambda s: print(s, flush=True), cache_dir=args.cache
    )
    print(f"recommended: {result['arrangement'].label}, plan {result['plan'].label}")
    print(f"tables: {out / 'results.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
