"""Option 2 of the flash pattern study: one fixed pattern for each shot, with different
intervals between the flashes (``flash_offsets_us`` of issue #42). No radar speed.

Idea: the intervals increase from the first flash to the last flash (approximately a geometric
series). A fast ball gives separate images in the short intervals at the start, before it
leaves the view. A slow ball gives separate images in the long intervals at the end.

How the patterns were designed (calculation, no render; the report tells the numbers):

- For each shot of the chips set (and the first 10 shots of ``full-wedges`` and
  ``full-driver``), at 0.5 m and 0.7 m: the image of the ball in each camera on a grid of
  50 us after the impact, from the true flight of the generator. A moving image counts if it is
  fully inside the image of the two cameras and does not touch another ball image of the shot
  (the image at rest included: center distance of 2 radii or more).
- The radar start puts the impact 1850 us to 3400 us after the first flash (contract section 2),
  thus the first one or two flashes give light to the ball at rest. The time from the impact
  to the first separate image is approximately 1.5 ball diameters / speed; the ball leaves the
  view approximately 0.26 m to 0.58 m after the tee. Thus for each speed the useful time is a
  window of a fixed ratio (approximately 1 to 6), and a geometric series of intervals gives
  approximately the same number of separate images at each speed.
- First search: 8, 10 and 12 flashes; a first interval of 600 us to 2500 us; equal intervals at
  the start then a geometric series to a last offset of 24 000 us to 60 000 us. Score: the shots
  with 2 or more (and 3 or more) separate images in the two cameras, for the three timings.
  Result: ``GEO8`` and ``GEO10``.
- The render of ``GEO8`` showed a fault of the geometric series: the images of the flashes
  k, k + 1, k + 2 have the same ratio of steps as the images of the flashes k + 1, k + 2, k + 3.
  Thus a shift of the flash numbers fits the images exactly, with a speed that is smaller by
  the ratio of the series. The analysis of that time (before issue #627) then found a rival
  assignment whose values do not agree
  (``few_ball_images``, status ``estimated``). With equal intervals a shift gives the same
  speed, thus the rival agrees and the status stays ``measured``.
- Second search: the ratios of consecutive intervals from 1.0, 1.15, ... 2.0 in each order,
  8 flashes, the last flash at 23 000 us to 30 800 us (the exposure step 2^-5 s). First
  filter: for each 3 consecutive flashes and each shift of 1 to 3 flashes, the RMS residual of a
  straight line (true position against the time of the shifted flash) is 2.5 % of the mean step
  or more. Score: the shots with 2 or more separate images in each camera and, in one camera,
  3 or more separate images whose shifts all give 3 % or more. Result: ``MIX8``; ``MIX10`` adds
  two flashes for the slowest chips.

``FIXED_UNEQUAL`` is the pattern that option 2 recommends as the fallback ``fixed-unequal``
(contract section 3) for all shots when the radar speed is absent.

Results: ``software/docs/vision-flash-pattern-study/opt2/``.
"""

from __future__ import annotations

from flopshot.synth.study.flashpattern.common import Frames, RunSpec, fixed

OPTION = "opt2"

#: 8 flashes, the intervals 2000 us to 7750 us (ratio approximately 1.25). In the range of
#: docs/safety.md section 2.4 (8 flashes, 1500 us or more apart). Exposure 30 712 us: the step
#: 2^-5 s (ambient factor 2).
GEO8: Frames = ((0, 2000, 4500, 7650, 11600, 16550, 22750, 30500),)

#: 10 flashes, the intervals 2000 us to 14 900 us (ratio approximately 1.28). Outside the range
#: of docs/safety.md section 2.4 (more than 8 flashes). Exposure 60 212 us: the step 2^-4 s
#: (ambient factor 4). More separate images of the slowest chips.
GEO10: Frames = ((0, 2000, 4550, 7850, 12100, 17550, 24550, 33550, 45100, 60000),)

#: 8 flashes with intervals that increase, but not as a geometric series: the ratios of
#: consecutive intervals are 1.46, 0.98, 1.18, 1.78, 1.45, 1.01. In the range of
#: docs/safety.md section 2.4 (8 flashes, 1750 us or more apart). Exposure 30 462 us: the step
#: 2^-5 s (ambient factor 2).
MIX8: Frames = ((0, 1750, 4300, 6800, 9750, 15000, 22600, 30250),)

#: MIX8 and 2 more flashes (the ratios 1.14 and 2.40 after it), for more separate images of the
#: slowest chips. Outside the range of section 2.4 (10 flashes). Exposure 60 212 us: the step
#: 2^-4 s (ambient factor 4).
MIX10: Frames = ((0, 1750, 4300, 6800, 9750, 15000, 22600, 30250, 39000, 60000),)

V_GEO8 = fixed(
    "opt2-geo8",
    OPTION,
    "8 flashes, intervals 2000 us to 7750 us (geometric, ratio 1.25), last flash 30500 us. "
    "No radar speed. In the range of docs/safety.md 2.4.",
    GEO8,
)
V_GEO10 = fixed(
    "opt2-geo10",
    OPTION,
    "10 flashes, intervals 2000 us to 14900 us (geometric, ratio 1.28), last flash 60000 us. "
    "No radar speed. Outside docs/safety.md 2.4 (10 flashes).",
    GEO10,
)
V_MIX8 = fixed(
    "opt2-mix8",
    OPTION,
    "8 flashes, intervals 1750 us to 7650 us that become longer from the start to the end, but "
    "not at each step (2550 us, then 2500 us) and not as a geometric series (the ratios of "
    "consecutive intervals are all different), last flash 30250 us. No radar speed. In the "
    "range of docs/safety.md 2.4.",
    MIX8,
)
V_MIX10 = fixed(
    "opt2-mix10",
    OPTION,
    "10 flashes: opt2-mix8 and 2 more flashes at 39000 us and 60000 us. No radar speed. "
    "Outside docs/safety.md 2.4 (10 flashes).",
    MIX10,
)

#: The fallback ``fixed-unequal`` that option 2 recommends (contract section 3): see the report.
FIXED_UNEQUAL: Frames = MIX8

VARIANTS = (V_GEO8, V_GEO10, V_MIX8, V_MIX10)

#: The variants of the full matrix (microphone starts and control sets), after the screening.
KEPT = (V_MIX8, V_MIX10)

RUNS = (
    # Screening: chips, radar start, 0.5 m and 0.7 m.
    RunSpec(VARIANTS, timings=("radar",), sets=("chips",)),
    # The kept variants: the microphone starts.
    RunSpec(KEPT, timings=("mic", "mic-late"), sets=("chips",)),
    # The kept variants: the control sets, radar start.
    RunSpec(KEPT, timings=("radar",), sets=("full-wedges", "full-driver"), count=10),
)
