"""The reference row of the flash pattern study: the pattern of today (8 flashes, 1750 us apart,
no radar speed), contract section 8, part 0.

Results: ``software/docs/vision-flash-pattern-study/reference/``.
"""

from __future__ import annotations

from flopshot.synth.study.flashpattern.common import TODAY, RunSpec, fixed

REFERENCE = fixed(
    "reference",
    "reference",
    "The pattern of today: 8 flashes, 1750 us apart (the profile measured). No radar speed.",
    TODAY,
)

VARIANTS = (REFERENCE,)

RUNS = (
    RunSpec(
        VARIANTS,
        timings=("radar", "mic", "mic-late"),
        sets=("chips",),
        distances=(0.5, 0.7),
    ),
    RunSpec(
        VARIANTS,
        timings=("radar",),
        sets=("full-wedges", "full-driver"),
        distances=(0.5, 0.7),
        count=10,
    ),
)
