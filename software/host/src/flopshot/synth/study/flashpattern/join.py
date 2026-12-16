"""The join step of the flash pattern study (main session): the pattern ``opt2-mix8`` for each
shot of a full swing, against the pattern of today, on more shots than the control run of the
options (contract section 1: 10 shots).

Reason: the control run of option 2 lost 2 of 10 drivers at 0.5 m. 10 shots do not tell if a
fixed pattern with different intervals is acceptable for each shot. This run has the first 50
shots of ``full-driver``, ``full-irons`` and ``full-wedges`` (radar start, 0.5 m and 0.7 m).
It is not the full benchmark of the full swings (issue #289).

After the review (finding A3) the run also has an equal long pattern, 7 flashes 4400 us apart
(``opt1-fix-4400x7`` of option 1). This pattern needs no new setting of the firmware. The run
measures it on the same full swings, and on the chips with a start from the microphone.

Results: ``software/docs/vision-flash-pattern-study/join/``.
"""

from __future__ import annotations

from flopshot.synth.study.flashpattern.common import TODAY, RunSpec, equal, fixed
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

JOIN_4400 = fixed(
    "join-4400x7",
    OPTION,
    "An equal long pattern for each shot (7 flashes, 4400 us apart; no new firmware setting), "
    "on 50 shots of each full-swing set and on the chips with a start from the microphone.",
    equal(7, 4400),
)

VARIANTS = (JOIN_TODAY, JOIN_MIX8, JOIN_4400)

RUNS = (
    RunSpec(VARIANTS, timings=("radar",), sets=SETS, distances=(0.5, 0.7), count=COUNT),
    RunSpec((JOIN_4400,), timings=("mic", "mic-late"), sets=("chips",), distances=(0.5, 0.7)),
)
