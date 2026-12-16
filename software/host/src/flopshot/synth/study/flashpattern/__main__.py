"""``python -m flopshot.synth.study.flashpattern <option> --work <folder>``: make the tables of
one option of the flash pattern study again (contract section 8).

The option module (``flopshot.synth.study.flashpattern.<option>``) gives ``RUNS``. The tables
go into ``software/docs/vision-flash-pattern-study/<option>/`` of this repository (``--out``:
another folder). The rendered sessions go into ``--work`` (not in the repository)."""

from __future__ import annotations

import argparse
import importlib
import sys
import time
from pathlib import Path

from flopshot.synth.study.flashpattern.common import run

OPTIONS = ("reference", "opt1", "opt2", "opt3", "join", "multi")


def default_out(option: str) -> Path:
    """The folder of the option in the documents of this repository."""
    software = Path(__file__).resolve().parents[6]
    return software / "docs" / "vision-flash-pattern-study" / option


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m flopshot.synth.study.flashpattern",
        description="Flash pattern study: render, analyse and write the tables of one option.",
    )
    ap.add_argument("option", choices=OPTIONS)
    ap.add_argument("--work", type=Path, required=True, help="the folder of the rendered sessions")
    ap.add_argument("--out", type=Path, default=None, help="the folder of the tables")
    ap.add_argument("--workers", type=int, default=4, help="processes (4)")
    ap.add_argument(
        "--variant",
        action="append",
        default=None,
        help="run only this variant (repeat for more); the rows of the other variants stay",
    )
    args = ap.parse_args(argv)
    try:
        module = importlib.import_module(f"flopshot.synth.study.flashpattern.{args.option}")
    except ImportError as exc:
        print(f"the option {args.option} has no module: {exc}", file=sys.stderr)
        return 2
    out = args.out or default_out(args.option)
    t0 = time.perf_counter()
    for spec in module.RUNS:
        variants = tuple(v for v in spec.variants if args.variant is None or v.name in args.variant)
        if not variants:
            continue
        run(
            variants,
            option=args.option,
            out_dir=out,
            work_dir=args.work,
            timings=spec.timings,
            radar_cases=spec.radar_cases,
            sets=spec.sets,
            distances=spec.distances,
            count=spec.count,
            workers=args.workers,
        )
    print(f"done in {time.perf_counter() - t0:.0f} s; tables: {out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
