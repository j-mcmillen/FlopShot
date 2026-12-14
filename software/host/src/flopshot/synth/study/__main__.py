"""``python -m flopshot.synth.study``: run the camera geometry study (task V2-T6, #74).

``--detector``: measure the first detector of ``flopshot.analysis`` on the images of three
steps of the study (issue #188, ``detector``) in place of the full study.

``--unit measured``: run the steps that apply to one fixed unit for the measured unit of the
owner (issue #218, ``unit``) in place of the full study. The design tables of the full study do
not change."""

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
        help="with --detector: measure only this strobe position (repeat for more); an error "
        "with --unit",
    )
    ap.add_argument(
        "--unit",
        choices=("measured", "design"),
        default=None,
        help="the steps for one fixed unit (issue #218) in place of the full study: "
        "'measured' is the measured lens and camera arrangement of the unit of the owner, "
        "'design' is the decided arrangement with the nominal lens (a check of the steps). "
        "Default --out: ./camera-geometry-study-<unit>",
    )
    ap.add_argument(
        "--jobs",
        type=int,
        default=1,
        help="with --unit: the number of processes (the files are the same for each number)",
    )
    ap.add_argument(
        "--stage",
        action="append",
        help="with --unit: run only this stage (repeat for more); the tables of all the "
        "stages that are complete in --cache are written",
    )
    ap.add_argument(
        "--list-stages", action="store_true", help="with --unit: print the stages and stop"
    )
    args = ap.parse_args(argv)
    if args.unit is not None:
        from flopshot.synth.study.unit import run_unit, stage_names

        if args.detector:
            ap.error("--unit and --detector cannot be used together")
        if args.strobe:
            ap.error("--strobe needs --detector (--unit measures the two strobe positions)")
        if args.jobs < 1:
            ap.error("--jobs must be 1 or more")
        if args.list_stages:
            print("\n".join(stage_names(args.quick)))
            return 0
        out = args.out if args.out is not None else Path(f"camera-geometry-study-{args.unit}")
        try:
            result = run_unit(
                out,
                args.unit,
                quick=args.quick,
                log=lambda s: print(s, flush=True),
                cache_dir=args.cache,
                jobs=args.jobs,
                only=tuple(args.stage) if args.stage else None,
            )
        except ValueError as exc:
            ap.error(str(exc))
        if result["missing"]:
            print(f"not complete: {', '.join(result['missing'])}")
        print(f"tables: {out / 'results.md'}")
        return 0
    if args.jobs != 1 or args.stage or args.list_stages:
        ap.error("--jobs, --stage and --list-stages need --unit")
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
