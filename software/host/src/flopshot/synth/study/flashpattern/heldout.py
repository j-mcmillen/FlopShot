"""A check of the main session after the review (finding A2): the chips set with another seed.

The agent of option 2 selected the pattern ``opt2-mix8`` on the 100 chips that also measure it.
This module makes the chips set again with the seed 72102 (the set of the study has 72101) and
measures four patterns on it: the pattern of today, ``opt2-mix8``, ``opt1-fix-4400x7`` and
``opt1-t3x4`` (radar case ``exact``). Start from the radar, 0.5 m and 0.7 m.

Use: ``python -m flopshot.synth.study.flashpattern.heldout --work <folder> --out <folder>``.
The tables in ``software/docs/vision-flash-pattern-study/heldout/`` are the rows of the four
runs in one file.
"""

from __future__ import annotations

import argparse
import dataclasses
from pathlib import Path

from flopshot.synth.sets import plan as plans
from flopshot.synth.study.flashpattern import opt1, opt2, reference
from flopshot.synth.study.flashpattern.common import run

SEED = 72102

JOBS = (
    ("reference", reference.REFERENCE, "reference", ("none",)),
    ("opt2-mix8", opt2.V_MIX8, "opt2", ("none",)),
    ("opt1-fix-4400x7", opt1.FIX_4400, "opt1", ("none",)),
    ("opt1-t3x4", opt1.T3X4, "opt1", ("exact",)),
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True, help="folder for the images")
    parser.add_argument("--out", type=Path, required=True, help="folder for the tables")
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args(argv)
    plans.SETS["chips"] = dataclasses.replace(plans.SETS["chips"], seed=SEED)
    for name, variant, option, cases in JOBS:
        run(
            (variant,),
            option=option,
            out_dir=args.out / name,
            work_dir=args.work / name,
            timings=("radar",),
            radar_cases=cases,
            sets=("chips",),
            distances=(0.5, 0.7),
            workers=args.workers,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
