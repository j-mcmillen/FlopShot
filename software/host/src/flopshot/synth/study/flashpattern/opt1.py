"""Option 1 of the flash pattern study (issue #286): a longer flash period that the firmware
selects from the radar club speed before the impact.

One frame for each shot, equal intervals. The firmware maps the club speed that it knows before
the first flash (contract section 3) to one pattern of a table of 4 steps or fewer. The ball
speed of a chip is 1.00 to 1.15 times the club speed. The step of the ball between two images is
``ball speed x interval`` (``common.step_d``); the analysis needs separate images, enough
images in the view of the two cameras, and enough path for the HLA (see ``report.md``).

The variants:

- ``opt1-t3x4``: three steps (8500 us, 4400 us, today). The exposure of the longest pattern
  is 2^-4 s (ambient factor 4).
- ``opt1-t3``: the same limits, a slow step of 5 flashes 7500 us apart: exposure 2^-5 s
  (ambient factor 2).
- ``opt1-t4``: four steps (8500 us, 4400 us, 2500 us, today): ``opt1-t3x4`` with a step of
  2500 us for the club speeds of a slow full wedge (spin).
- ``opt1-fix-*``: one equal pattern for each shot, without the radar speed: the middle steps
  alone on all chips. They show the range of ball speed in which each pattern works.

Results: ``software/docs/vision-flash-pattern-study/opt1/``.
"""

from __future__ import annotations

import math

from flopshot.synth.study.flashpattern.common import (
    TODAY,
    Frames,
    RunSpec,
    Variant,
    equal,
    fixed,
    step_table,
)

OPTION = "opt1"

#: The patterns of the steps (one frame, equal intervals). All are in the range of
#: docs/safety.md section 2.4 (8 flashes or fewer, 1500 us or more apart).
P1750 = TODAY  # 8 flashes, 1750 us: the pattern of today (12 250 us)
P2500 = equal(8, 2500)  # 17 500 us
P4400 = equal(7, 4400)  # 26 400 us
P7500 = equal(5, 7500)  # 30 000 us
P8500 = equal(8, 8500)  # 59 500 us

#: A placeholder for the fallback ``fixed-unequal`` (contract section 3). The agent of option 2
#: designs the real pattern and measures it; this study does not run the case
#: ``absent-fixed-unequal``. Short intervals at the start, long at the end.
FIXED_UNEQUAL_PLACEHOLDER: Frames = ((0, 1750, 3500, 6000, 9500, 14000, 20000, 28000),)


def _fixed(name: str, frames: Frames, text: str) -> Variant:
    return fixed(f"{OPTION}-fix-{name}", OPTION, text, frames)


#: Two steps measured alone on all chips (radar start). The slow patterns (7500 us, 8500 us)
#: are measured alone by the case ``absent-slowest`` of the tables.
FIX_4400 = _fixed("4400x7", P4400, "One pattern for each shot: 7 flashes, 4400 us apart.")
FIX_2500 = _fixed("2500x8", P2500, "One pattern for each shot: 8 flashes, 2500 us apart.")

FIXED: tuple[Variant, ...] = (FIX_4400, FIX_2500)

#: The club speed limits (m/s) of the tables: the club speed that the firmware knows.
#: Below ``LIMIT_SLOW`` the slow step; below ``LIMIT_TODAY`` the middle step(s); else today.
LIMIT_SLOW = 12.0
LIMIT_MIDDLE = 20.0
LIMIT_TODAY = 25.0

FALLBACKS = {"fixed-unequal": FIXED_UNEQUAL_PLACEHOLDER}

T3 = step_table(
    f"{OPTION}-t3",
    OPTION,
    f"Three steps on the club speed before the impact: below {LIMIT_SLOW:g} m/s 5 flashes "
    f"7500 us apart, below {LIMIT_TODAY:g} m/s 7 flashes 4400 us apart, else the pattern of "
    "today. Exposure 2^-5 s (ambient factor 2).",
    [(LIMIT_SLOW, P7500), (LIMIT_TODAY, P4400), (math.inf, P1750)],
    fallbacks=FALLBACKS,
)

T3X4 = step_table(
    f"{OPTION}-t3x4",
    OPTION,
    f"Three steps on the club speed before the impact: below {LIMIT_SLOW:g} m/s 8 flashes "
    f"8500 us apart, below {LIMIT_TODAY:g} m/s 7 flashes 4400 us apart, else the pattern of "
    "today. Exposure 2^-4 s (ambient factor 4).",
    [(LIMIT_SLOW, P8500), (LIMIT_TODAY, P4400), (math.inf, P1750)],
    fallbacks=FALLBACKS,
)

T4 = step_table(
    f"{OPTION}-t4",
    OPTION,
    f"Four steps on the club speed before the impact: below {LIMIT_SLOW:g} m/s 8 flashes "
    f"8500 us apart, below {LIMIT_MIDDLE:g} m/s 7 flashes 4400 us apart, below "
    f"{LIMIT_TODAY:g} m/s 8 flashes 2500 us apart, else the pattern of today. The step of "
    "2500 us keeps the turn of a full wedge (up to 10 000 rpm) below a half turn. Exposure "
    "2^-4 s (ambient factor 4).",
    [(LIMIT_SLOW, P8500), (LIMIT_MIDDLE, P4400), (LIMIT_TODAY, P2500), (math.inf, P1750)],
    fallbacks=FALLBACKS,
)

TABLES: tuple[Variant, ...] = (T3X4, T3, T4)

VARIANTS: tuple[Variant, ...] = TABLES + FIXED

CONTROL_SETS = ("full-wedges", "full-driver")

#: The runs, the most important first (the computer time is limited; each run writes its rows).
#: T3X4 is the main variant: all radar cases, the fallback "slowest" with the three timings and
#: the control sets. T3 and T4: the exact radar speed, and the control sets; T3 also the
#: fallback "slowest" with the radar start (its slow pattern alone on all chips). The fallback
#: "today" is the reference row (not run again); "fixed-unequal" is measured by the agent of
#: option 2. The last runs (the error cases of T3 and T4, the slow pattern of T3 with a
#: microphone start, the middle steps alone) are optional: see report.md for what was run.
RUNS = (
    RunSpec((T3X4,), timings=("radar",), radar_cases=("exact",)),
    RunSpec((T3X4,), timings=("radar",), radar_cases=("err10", "err20")),
    RunSpec((T3X4,), timings=("radar", "mic", "mic-late"), radar_cases=("absent-slowest",)),
    RunSpec(
        (T3X4,),
        timings=("radar",),
        radar_cases=("exact", "err20", "absent-slowest"),
        sets=CONTROL_SETS,
        count=10,
    ),
    RunSpec((T3, T4), timings=("radar",), radar_cases=("exact",)),
    RunSpec((T3,), timings=("radar",), radar_cases=("absent-slowest",)),
    RunSpec(
        (T3, T4),
        timings=("radar",),
        radar_cases=("exact", "err20", "absent-slowest"),
        sets=CONTROL_SETS,
        count=10,
    ),
    RunSpec((T3, T4), timings=("radar",), radar_cases=("err10", "err20")),
    RunSpec((T3,), timings=("mic", "mic-late"), radar_cases=("absent-slowest",)),
    RunSpec(FIXED, timings=("radar",)),
)
