"""The join step of the flash pattern study (main session): the pattern ``opt2-mix8`` for each
shot of a full swing, against the pattern of today, on more shots than the control run of the
options (contract section 1: 10 shots).

Reason: the control run of option 2 lost 2 of 10 drivers at 0.5 m. 10 shots do not tell if a
fixed pattern with different intervals is acceptable for each shot. This run has the first 50
shots of ``full-driver``, ``full-irons`` and ``full-wedges`` (radar start, 0.5 m and 0.7 m).
It is not the full benchmark of the full swings (issue #289).

Results: ``software/docs/vision-flash-pattern-study/join/``.
"""

from __future__ import annotations

from flopshot.synth.study.flashpattern.common import TODAY, RunSpec, fixed
from flopshot.synth.study.flashpattern.opt2 import MIX8

OPTION = "join"

SETS = ("full-driver", "full-irons", "full-wedges")
COUNT = 50

JOIN_TODAY = fixed(
    "join-today",
    OPTION,
    "The pattern of today (8 flashes, 1750 us apart) on 50 shots of each full-swing set.",
    TODAY,
)
JOIN_MIX8 = fixed(
    "join-mix8",
    OPTION,
    "The pattern opt2-mix8 for each shot, on 50 shots of each full-swing set.",
    MIX8,
)

VARIANTS = (JOIN_TODAY, JOIN_MIX8)

RUNS = (RunSpec(VARIANTS, timings=("radar",), sets=SETS, distances=(0.5, 0.7), count=COUNT),)
