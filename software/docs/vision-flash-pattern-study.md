# FlopShot flash pattern study for slow shots

## 1. About this document

This document compares three flash patterns for slow shots (chips from 5 m/s to 33 m/s) and gives a recommendation. It is the task V7-T1 of [the vision plan](vision-plan.md) (issue #98). It also contains the comparison that issue #286 asked for.

**Status: proposal. The owner has not decided.** The selection of the option is a decision of the owner. Section 10 gives the recommendation. Section 13 gives the decisions for the owner.

**ALL NUMBERS IN THIS DOCUMENT ARE CALCULATIONS ON SYNTHETIC IMAGES. THEY ARE NOT MEASUREMENTS.** No board was available. No person measured a real ball, a real radar signal or a real camera for this study.

The text obeys the writing rules of ASD-STE100, Simplified Technical English. An STE checker tool did not examine the text. [The glossary](../../docs/glossary.md) gives the technical names.

Files of the study:

| File | Content |
| --- | --- |
| [vision-flash-pattern-study/contract.md](vision-flash-pattern-study/contract.md) | The contract of the benchmark: the shots, the start models, the radar model, the limits of a pattern, the metrics, the format of the tables |
| [vision-flash-pattern-study/comparison.md](vision-flash-pattern-study/comparison.md) | All the numbers of the options in six tables. A command makes this file from the tables of the options. |
| `vision-flash-pattern-study/reference/`, `opt1/`, `opt2/`, `opt3/` | For each option: `variants.csv`, `shots.csv` (one row for each shot), `summary.csv` and `report.md` (the report of the build agent of the option, with the causes of the failures) |
| `vision-flash-pattern-study/join/` | A run of the main session: the pattern of today, `opt2-mix8` and the equal pattern 7 × 4400 µs (`join-4400x7`) on 50 shots of each of three full-swing sets, and `join-4400x7` on the chips with the starts `mic` and `mic-late` (sections 9.2 and 9.3) |
| `vision-flash-pattern-study/heldout/` | A run of the main session: four patterns on a chips set with another seed (section 9.4) |
| `software/host/src/flopshot/synth/study/flashpattern/` | The code. `python -m flopshot.synth.study.flashpattern <option> --work <folder>` makes the tables of one option again. The module `heldout` makes the tables of `heldout/`. |

Who made the numbers: one build agent made the tables of each option, while the other agents used the same computer. The main session then made all the tables again on the computer without other load (section 12). Two reviewers examined the study; the corrections after the review are in this version. A number of this document without a remark is in `comparison.md`. Each other number has its source next to it.

Related documents:

| Document | What this study uses from it |
| --- | --- |
| [Vision design](vision-design.md) | Section 5 (ball images that touch), 8.2 (associate), 8.4 (fit), 8.10 (radar values), 10.2 and 10.3 (status), 12.5 (the benchmark and the targets of Vision 4) |
| [Controller link](controller-link.md) | Section 7.7: the settings `frames`, `frame_period_us` and `flash_offsets_us` of issue #42 |
| [Shot record format](shot-record-format.md) | Section 5.4 (frames and `flash_us`), 5.7 (more than one frame) |
| [Safety](../../docs/safety.md) | Section 2.4: the range of the flash patterns that has an exposure calculation (8 flashes or fewer, 1500 µs or more apart) |
| [Camera geometry study](camera-geometry-study.md) | Section 7.4 (the pattern of today), the profile of the measured unit |

## 2. Result in short

Strict pass of the 100 chips with a start from the radar (0.5 m / 0.7 m). The pattern of today gives 38 / 23.

| Option | Best variant | Strict pass | Slowest chip that passes | Exposure step (ambient light against today) | Needs from the firmware |
| --- | --- | --- | --- | --- | --- |
| Today | 8 flashes, 1750 µs apart | 38 / 23 | 17.5 / 25.6 m/s | 2^-6 s (1) | Nothing |
| 1. Period from the radar speed | `opt1-t3x4`, radar case `exact`: below 12 m/s 8 × 8500 µs, below 25 m/s 7 × 4400 µs, else today | 88 / 87 | 5.2 / 5.2 m/s | 2^-4 s (4) | A club speed before the first flash (does not exist), a table, a fallback |
| 1, shorter exposure | `opt1-t3`, radar case `exact`: below 12 m/s 5 × 7500 µs | 84 / 75 | 5.2 / 8.4 m/s | 2^-5 s (2) | The same |
| Equal long pattern (a control of option 1) | `opt1-fix-4400x7`: 7 flashes, 4400 µs apart, for each shot | 72 / 75 | 9.3 / 9.9 m/s | 2^-5 s (2) | Nothing: `flash_count` 7 and `flash_period_us` 4400 are settings of today |
| 2. Different intervals | `opt2-mix8`: flashes at 0, 1750, 4300, 6800, 9750, 15 000, 22 600, 30 250 µs | 72 / 75 | 8.0 / 8.4 m/s | 2^-5 s (2) | `flash_offsets_us` (issue #42) |
| 3. Two frames | `opt3-always-p16`: 2 frames of 4 flashes 4000 µs apart, 16 000 µs from frame to frame | 65 / 67 | 7.7 / 9.9 m/s | 2 × 2^-6 s (2; each frame 1) | `frames`, `frame_period_us` (issue #42), a second camera trigger |
| 3, hybrid of the owner | `opt3-hybrid-p16`, radar case `exact`: two frames below 24 m/s club speed, else today | 69 / 71 | 7.7 / 9.9 m/s | 2^-5 s (2), set by its fallback `opt2-mix8` (section 7) | The parts of option 3, the club speed of option 1 and `flash_offsets_us` for the fallback |

- No option gives 95 of 100 chips. The best is 88 / 87. Approximately 10 of the 100 chips fail with each pattern: they are steep chips (VLA 38° to 45°) that leave the top of the view, and status rules of the analysis (section 8).
- Option 1 is the best in the numbers, if the firmware knows the club speed. This speed does not exist in the firmware at this time, and the study did not have a real radar signal of a slow swing. The radar error of the study is uniform in ±10 % or ±20 % about the true value. A radar speed that is systematically low was not tested (section 5).
- With a start from the radar, `opt2-mix8` and the equal pattern 7 × 4400 µs give the same chips: 72 / 75 each, 1.9 times the passes of today at 0.5 m and 3.3 times at 0.7 m. The equal pattern needs no change of the firmware. `opt2-mix8` is better with a start from the microphone (55 / 48 against 27 / 22), for the spin of the full wedges, and for fast balls (correct values). Section 9.3 gives the comparison.
- `opt2-mix8` was selected among 40 candidates on the same 100 chips. On a chips set with another seed it gives 69 / 63 (section 9.4). Its numbers on the chips of the study are optimistic.
- No pattern of the study is good as the only pattern for each shot. At 0.5 m, 32 (`opt2-mix8`) and 36 (7 × 4400 µs) of 50 drivers pass strict, against 50 of 50 with the pattern of today (section 9.2).
- With the strict rule of today, option 3 is not better than one long exposure with the same flash times (70 / 73). The order of option 2 and option 3 depends on the status rule of the HLA (issue #232): with two cameras and the loose rule, two frames give 91 / 95 and `opt2-mix8` gives 92 / 89 (section 7). A difference of a few shots of 100 is noise. The minimum time between two camera triggers is not known (section 7).

**Recommendation (proposal; the owner has not decided): the pattern of today stays the pattern for full swings, and the slow-shot pattern is a second pattern (a setting for chips). First step, with no change of the firmware: 7 flashes 4400 µs apart for chips. Then `flash_offsets_us` with `opt2-mix8` (option 2) for the firmware work of V7-T2. Option 1 later.** Section 10 gives the reasons and the conditions.

## 3. Method

The contract gives the full definition. In short:

- **Shots.** The set `chips`, 100 shots, one in each equal part of 5 m/s to 33 m/s, VLA 15° to 45°, spin 100 rpm to 220 rpm for each m/s. Control: the first 10 shots of `full-wedges` and of `full-driver`. The unit is the profile `measured` (the unit of the owner with its lens distortion), at 0.5 m and at 0.7 m.
- **Analysis.** Analysis 0.7.2 with detector 1.6.1, without a change. A pattern that needs a change of the analysis shows this as failures; the reports give the causes.
- **Strict pass** (owner rule of 12 December 2026): a result from two cameras, the errors of the ball speed (1 %), the VLA (0.5°) and the HLA (0.5°) inside the targets of Vision 4, and the three values with the status `measured`. **Loose pass**: the three errors inside the targets.
- **Start `radar`.** The first flash is 1850 µs to 3400 µs before the impact (as the profile `measured`). Thus the first one or two flashes show the ball at rest.
- **Start `mic`** and **`mic-late`.** The first flash is 3200 µs or 8000 µs after the impact. These two values are assumptions: no document gives the delay from the sound to the first flash. No flash shows the ball at rest.
- **Radar speed.** The firmware knows the club speed before the impact, not the ball speed. The cases: `exact`, `err10` and `err20` (an error uniform in ±10 % or ±20 % about the true value, the same random value for each variant; standard deviation 5.8 % or 11.5 %), and `absent` (no speed: the fallback pattern). The error is symmetric about 0. A speed that is systematically low (section 5) was not tested.
- **The lowest speed.** The owner selected the rule "the lowest speed S for which 95 % of the shots at S or faster pass". No option gives 95 % for all the fast shots. Thus this number is 32.9 m/s (the fastest shot) or no value for almost each row; the only other value is 27.3 m/s (`opt1-fix-4400x7` at 0.7 m). It does not compare the options. Use the bands of ball speed (`comparison.md`, table 2) and the slowest chip that passes.

## 4. The pattern of today

8 flashes, 1750 µs apart. The ball images touch below 24.4 m/s. The overlap fit of the detector separates images down to a step of 0.4 ball diameters.

| Start | Strict pass | Loose pass |
| --- | --- | --- |
| `radar` | 38 / 23 | 76 / 55 |
| `mic` | 44 / 33 | 73 / 72 |
| `mic-late` | 33 / 47 | 63 / 72 |

With the start from the radar, no chip below 17 m/s passes at 0.5 m, and no chip below 25 m/s passes at 0.7 m. The most frequent failure is a result from one camera only (44 and 53 shots): the ball is in the view, but the images overlap. Control sets: wedges 9 / 9 of 10, drivers 10 / 10 of 10.

## 5. Option 1: a longer period that the firmware selects from the radar speed

The firmware has a table of 4 steps or fewer. The club speed before the impact selects one step. Each step is a pattern with equal intervals, 8 flashes or fewer, 1750 µs or more apart.

| Variant | Below 12 m/s | 12 m/s to 25 m/s | 25 m/s or more |
| --- | --- | --- | --- |
| `opt1-t3x4` | 8 × 8500 µs | 7 × 4400 µs | Today |
| `opt1-t3` | 5 × 7500 µs | 7 × 4400 µs | Today |
| `opt1-t4` | 8 × 8500 µs | 7 × 4400 µs below 20 m/s, 8 × 2500 µs from 20 m/s | Today |

| Variant | `exact` | `err10` | `err20` |
| --- | --- | --- | --- |
| `opt1-t3x4` | 88 / 87 | 88 / 87 | 87 / 86 |
| `opt1-t3` | 84 / 75 | 84 / 75 | 83 / 74 |
| `opt1-t4` | 89 / 86 | 89 / 86 | 88 / 83 |

- An error of the radar speed uniform in ±10 % changes nothing. An error uniform in ±20 % removes 1 to 3 chips. The steps are wide, thus the table is not sensitive to a symmetric error.
- **A radar speed that is systematically low was not tested.** The radar sees only a part of the club speed (see below), thus a low value is probable. Reviewer A calculated with the table of `opt1-t3x4` how many of the 100 chips get another step (not in the tables; numbers of the reviewer only): `err10` 8 chips, `err20` 13 chips; a constant error of −10 % 14 chips, −20 % 31 chips, −30 % 39 chips. The pass numbers for a low speed are not known.
- The slowest chip of the set (5.2 m/s) passes with the step of 8500 µs.
- The control sets pass 10 / 10 (wedges and drivers), also with `err20`.
- `opt1-t3` has a shorter exposure. Its slow step has only 5 flashes: at 0.7 m the chips below 9 m/s then fail, because the HLA uncertainty is above the limit for `measured`.

**The fallback when the radar speed is weak or absent.** The three fallbacks of the contract, for all the chips:

| Fallback | `radar` | `mic` | `mic-late` | Full swings |
| --- | --- | --- | --- | --- |
| The pattern of today | 38 / 23 | 44 / 33 | 33 / 47 | No change |
| The slowest step (8 × 8500 µs) | 74 / 71 | 11 / 10 | 40 / 46 | Bad: drivers 0 / 0 of 10, wedges 3 / 5 of 10 |
| The fixed pattern of option 2 (`opt2-mix8`) | 72 / 75 | 55 / 48 | 51 / 57 | Section 9.2 |

The slowest step is not a safe fallback: a full swing without a radar speed then gives almost no result. The fixed pattern of option 2 is the best fallback for the chips.

**What option 1 needs that does not exist.**

- The firmware has no speed. The radar detector of the firmware (version 0) compares the power of 5 ms blocks with a threshold. It has no frequency.
- The speed must be ready 2 ms to 3.5 ms before the impact. The radar sees only a part of the club speed (the angle between the club path and the radar), and this part changes during the swing. Thus the estimate needs a fit, as section 8.10 of the vision design does on the computer after the shot.
- It is not known if the detector triggers on a slow chip. A club below approximately 6 m/s gives a frequency below 300 Hz.
- The radar signal of the synthetic sessions is a simple signal. It cannot show the accuracy of a real estimate. The build agent of option 1 estimates ±20 % as a realistic first value; this is not a measurement.

## 6. Option 2: different times between the flashes

One fixed pattern for each shot. The intervals become longer from the first flash to the last flash (for `opt2-mix8` not at each step: 1750, 2550, 2500, 2950, 5250, 7600 and 7650 µs). A fast ball gives separate images in the short intervals at the start. A slow ball gives separate images in the long intervals at the end. The firmware needs no radar speed.

| Variant | Flashes at (µs) | Strict, `radar` | `mic` | `mic-late` |
| --- | --- | --- | --- | --- |
| `opt2-geo8` | 0, 2000, 4500, 7650, 11 600, 16 550, 22 750, 30 500 | 21 / 56 | - | - |
| `opt2-geo10` | 10 flashes, the last at 60 000 | 27 / 45 | - | - |
| `opt2-mix8` | 0, 1750, 4300, 6800, 9750, 15 000, 22 600, 30 250 | 72 / 75 | 55 / 48 | 51 / 57 |
| `opt2-mix10` | `opt2-mix8` and flashes at 39 000 and 60 000 | 67 / 60 | 46 / 28 | 46 / 43 |

- **A geometric series of intervals is a fault.** With intervals that increase by a constant ratio (`geo8`, `geo10`), a shift of the flash numbers by one fits the images exactly, with a different speed. The analysis then finds a second solution that does not agree, and the values get the status `estimated`. `opt2-mix8` has ratios of consecutive intervals that are all different. This removes the fault (66 shots with this cause become 5: report of option 2, start `radar`, 0.5 m).
- **Controller link 7.7 says that different intervals "show the sequence of the images".** This is true only with 3 or more ball images and with intervals that are not a geometric series.
- 10 flashes are not better than 8 with the analysis of today: the search limits of the associate step stop the search. `opt2-mix10` and `opt2-geo10` are also outside the range of safety 2.4 (10 flashes).
- `opt2-mix8` has the best numbers of all the patterns with the start `mic` (55 / 48). With the start `mic-late`, the equal pattern 7 × 4400 µs gives more (59 / 59 against 51 / 57; section 9.3).
- `opt2-mix8` was the best of 40 candidates that the build agent of option 2 scored on the same chips (report of option 2). Section 9.4 gives its numbers on a chips set with another seed.
- Control sets: wedges 10 / 10. Drivers 8 / 10 at 0.5 m and 10 / 10 at 0.7 m. The 2 drivers have correct values (loose pass 10 / 10) but the status `estimated`: with only 2 images in each camera, different intervals do not confirm the flash numbers. Section 9.2 examines this on more shots.

## 7. Option 3: two frames for each shot, and the hybrid

A second camera trigger gives a second exposure. The study made the two-frame record from two rendered sessions (a prototype). The analysis already reads more than one frame: it detects and associates each frame alone, and the fit uses all the positions with their flash times.

| Variant | Strict, `radar` | Loose | `mic` | `mic-late` |
| --- | --- | --- | --- | --- |
| `opt3-always-p16` (2 × 4 flashes 4000 µs apart, frame period 16 000 µs) | 65 / 67 | 91 / 95 | 18 / 23 | 50 / 54 |
| `opt3-always-p20` (frame period 20 000 µs) | 64 / 54 | 94 / 93 | - | - |
| `opt3-hybrid-p16`, `exact` / `err10` / `err20` | 69 / 71, 69 / 70, 66 / 70 | 91 / 95 | - | - |
| Control: the same 8 flash times in one frame (`opt3-oneframe-8x4000`) | 70 / 73 | 86 / 78 | - | - |

- **With the strict rule of today, the second camera trigger does not help.** One exposure with the same 8 flash times gives 70 / 73. Two frames are better for the chips of 5 m/s to 9 m/s at 0.5 m (27 % against 0 %, of 15 chips), for the chips of 9 m/s to 13 m/s at 0.5 m (64 % against 43 %, of 14 chips) and for the loose pass (91 / 95 against 86 / 78).
- With two frames, a frame with only one ball image makes the values `estimated`, because each frame is associated alone. The analysis needs an association of the frames together to use two frames well.
- **The order of option 2 and option 3 depends on the status rule of the HLA** (issue #232, open item 21 of the vision design). Many shots fail strict only because the HLA uncertainty is above the limit of `measured` (two cameras, loose pass, the ball speed and the VLA `measured`). Count from the files `shots.csv` by reviewer A; the main session confirmed the rows of five variants, and the fix agent of the review counted each row again (the row of `opt3-oneframe-8x4000` at 0.7 m: 75, the review gave 78). Start `radar`, 0.5 m / 0.7 m:

| Variant | Fails strict only because the HLA is `estimated` | Two cameras and loose pass |
| --- | --- | --- |
| `opt2-mix8` | 14 / 13 | 92 / 89 |
| `opt3-always-p16` | 6 / 14 | 91 / 95 |
| `opt3-hybrid-p16`, `exact` | 5 / 10 | 91 / 95 |
| `opt3-oneframe-8x4000` | 1 / 1 | 76 / 75 |
| `opt1-t3x4`, `exact` | 2 / 3 | 95 / 96 |
| `opt1-fix-4400x7` | 6 / 3 | 79 / 79 |

  With two cameras and the loose rule, two frames give 91 / 95 against 76 / 75 for one exposure with the same flash times. Thus "two frames give less than one long exposure" is true for the strict rule only.
- **A difference of a few shots of 100 is noise.** Reviewer A made paired exact sign tests on the chips (both distances; numbers of the reviewer only): `opt2-mix8` against `opt3-hybrid-p16` p = 0.28; `opt2-mix8` against `opt3-oneframe-8x4000` p = 0.54; only `opt2-mix8` against `opt3-always-p16` gives p = 0.024.
- **The time between two camera triggers is not known.** The documents give "approximately 8 ms to 10 ms" for the minimum time between two frames. If the exposure (15.6 ms) and the readout (8.3 ms at 120 frames per second) cannot overlap, the minimum is approximately 24 ms, and the two frame periods of this study are not possible. Nobody measured this.
- The limit of the hybrid (24 m/s) was selected on the same shots that measure it. The hybrid numbers are possibly a little optimistic.
- **Ambient light.** Each frame has the exposure of today (2^-6 s), thus each image has the ambient light of today. The sum of the two frames is 2 times. For the contrast of one image, option 3 is better than option 2 (2^-5 s in one image) on this point. The tables do not show this: the synthetic images have no ambient light.
- **The hybrid with the fallback `opt2-mix8`.** Without a radar speed the hybrid uses `opt2-mix8` in one frame. Thus the app must set the exposure for that pattern (2^-5 s for each shot), and the hybrid loses the short exposure of each frame, which was its purpose. The fallback also needs `flash_offsets_us`.

## 8. Why chips fail with each pattern

The reports of the options give the proof for each class. These classes are not caused by the flash pattern, and they limit each option to approximately 90 of 100:

| Class | Where | Shots (best variant of option 1) |
| --- | --- | --- |
| A ball image that the edge of the frame cuts is not explained by the path (`unused-on-path`). The values are inside the targets in 10 of 11 shots. | Analysis (associate step; the class of issue #100) | 11 |
| The ball is not found in one camera: steep chips with 3 or 4 separate images in each camera | Images at the limit, and the direction limit of 45° of the associate step | 8 |
| Only the HLA is `estimated`: the HLA uncertainty is above 0.25°, with a true error of 0.01° to 0.09° | The status rule (open item 21 of the vision design, issue #232) | 5 |
| The reason `launch-at-flash` makes the values `estimated` (record 85 at 0.7 m, VLA 30.8°) | The status rule of the reason `launch-at-flash` (see below) | 1 |

24 of the 25 chips that fail with `opt1-t3x4` have a VLA of 38° to 45°. Issue #101 (the benchmark result for chips) cannot reach 95 of 100 with a change of the flash pattern only.

With a start from the microphone (no ball at rest in the frame), two more classes apply to each option:

- The reason `launch-at-flash` makes the values `estimated`, also when the other solutions agree. An experiment of the build agent of option 2 (not in the tables): with a rule that accepts solutions that agree, `opt2-mix8` with the start `mic` changes from 55 / 48 to 75 / 71.
- Without a ball at rest, the fit gives the velocity at the first ball image and not at the launch. For a slow chip, gravity changes the direction and the speed in that time (for example −2.4 % of the speed at 6 m/s, 23 ms after the launch). These shots have the status `measured` with an error outside the targets.

## 9. Comparison

### 9.1 The six subjects of the task

| Subject | Today | Option 1 (`opt1-t3x4`, radar case `exact`) | Option 2 (`opt2-mix8`) | Option 3 (`opt3-always-p16`) |
| --- | --- | --- | --- | --- |
| Chips that obey the targets of Vision 4, strict (loose) | 38 / 23 (76 / 55) | 88 / 87 (95 / 96) | 72 / 75 (93 / 89) | 65 / 67 (91 / 95) |
| Slowest chip that passes | 17.5 / 25.6 m/s | 5.2 / 5.2 m/s | 8.0 / 8.4 m/s | 7.7 / 9.9 m/s |
| Strict pass, chips of 5 m/s to 9 m/s (15 chips) | 0 % / 0 % | 87 % / 87 % | 27 % / 13 % (4 / 2 chips) | 27 % / 0 % |
| Strict pass, chips of 9 m/s to 13 m/s (14 chips) | 0 % / 0 % | 71 % / 71 % | 50 % / 64 % | 64 % / 50 % |
| Spin: chips with more than one half turn between two flashes | None (largest turn 68°) | None with the radar speed (largest 134°; 160° with `err20`). With the slowest step as the fallback: 41 % | None in the shortest interval between two separate images, for the 96 shots with 2 or more separate images (largest 145°: calculation of the build agent of option 2, report of option 2). 28 % in one of the long intervals. | None in the intervals of 4000 µs inside one frame (largest 156°). With a frame period of 20 000 µs: 34 % in the interval across the frames (calculation of the build agent of option 3, not in `comparison.md`, see the remark) |
| Spin: full wedges (10 shots) with more than one half turn in the shortest interval | 0 | 4 (with `opt1-t4`: 1; 3 with `err20`) | 0 | 9 (hybrid: 4) |
| The trigger problem of a slow swing | No change | Needs a trigger from the radar and a speed, 2 ms or more before the impact. Without the speed: the fallback. With a start from the microphone the table cannot apply. | No radar speed necessary. The best numbers with the start `mic`: 55 / 48. `mic-late`: 51 / 57 (7 × 4400 µs: 59 / 59) | `mic` 18 / 23, `mic-late` 50 / 54. The second frame helps a late start. |
| Camera exposure for the longest pattern (issue #222) | 12 462 µs: step 2^-6 s | 59 712 µs: step 2^-4 s, for each shot (4 times the ambient light). `opt1-t3`: 30 462 µs (its fallback `opt2-mix8`; its longest step needs 30 212 µs), step 2^-5 s | 30 462 µs: step 2^-5 s (2 times the ambient light) | 12 212 µs for each of two frames: 2 × 2^-6 s (each image the ambient light of today; the sum 2 times). The hybrid: 30 462 µs, step 2^-5 s, set by its fallback `opt2-mix8` |
| Strobe limits of safety 2.4 | In the range | In the range: each step has 8 flashes or fewer, 1750 µs or more apart | In the range: 8 flashes, 1750 µs or more apart. `opt2-mix10` and `opt2-geo10` are not. | In the range, if the rules count the 8 flashes of the two frames together |

Remarks:

- **Spin.** The study calculated the turn of the ball from the truth of the set. It did not measure spin on images. The columns of the half turn in `comparison.md` (table 4) use only the intervals inside one frame. Thus for `opt3-always-p20` they show 0, but the interval from frame 0 to frame 1 (8000 µs) turns more than one half turn for 34 of 100 chips (a separate calculation of the build agent of option 3; reviewer A got the same count). The code of the tables was not changed after the review, because a change would change the tables of option 3; this is a deviation from the contract, which says "two consecutive ball images". A long interval with more than one half turn is not a loss when a shorter interval of the same shot gives the direction of the turn: the build agent of option 2 calculated that a spin estimate of 10 % from the short pair resolves the turns of the long pairs. The spin step of the analysis (Vision 8) must then use the pairs in this sequence.
- **The trigger problem.** The study has numbers for a start from the microphone. The delays of the starts `mic` (3200 µs) and `mic-late` (8000 µs) are assumptions (section 3). It has no number for "no trigger": if the radar and the microphone do not start the shot, no pattern helps. Whether the radar detector of the firmware triggers on a slow swing needs a recorded signal of a real slow swing.
- **Exposure.** The app sets the exposure before the shot, thus the longest pattern that the firmware can select sets the exposure for each shot. The synthetic images have no ambient light. The cost of 2 times or 4 times the ambient light is not in the numbers (open item 12 of the vision design).
- **Strobe.** The flash count and the shortest interval of the main patterns are in the range of safety 2.4 (8 flashes or fewer, 1500 µs or more apart). Safety 2.4 calculated only equal patterns of 10.5 ms to 14 ms (7 × 2000 µs; 8 × 1500, 1750 or 2000 µs). Its rule tells when a new calculation is necessary; it does not tell that each other pattern is covered. Issues #42 and #99, and the CAUTION of controller link 7.7 for more than one frame, ask for the exposure calculation again for a new flash pattern before its first use. Thus the study does not tell to skip it: it is a decision of the owner (section 13). The result is probably the value of 8 × 1750 µs, which safety 2.4 calculated: `opt2-mix8` has the same count and the same shortest interval, and the longer intervals give the same retina value of one flash and of the pulse correction, a train value and a cornea value that are equal or lower, and more time for the capacitor bank to supply the last flash. The script `eye_safety_shot_pattern.py` cannot calculate a pattern with different intervals; it can calculate the equal patterns. Results of the script (`<count> <period_us>`), with the distance and the flash width:
  - `8 4000` (the flashes of `opt3-always-p16`): 1.52 % for the retina, one flash of 12 µs at 100 mm (build agent of option 3).
  - `10 1750` (a bound for `opt2-mix10`): 3.52 % for the retina with the pulse correction and 9.48 % for the cornea with 10 shots each second, at 77 mm with flashes of 12 µs (build agent of option 2). At 100 mm the same values are 2.71 % and 5.62 % (reviewer B).
  - Reviewer B ran the script for 8 × 1500, 1750, 2000, 2500, 4000 and 8500 µs, 7 × 4400 µs, 5 × 7500 µs and 10 × 1750 µs: one flash at 100 mm gives 1.52 % (12 µs) and 2.20 % (52 µs) for each pattern; the train value, the cornea value and the current of the last flash of each longer equal pattern are equal to or better than those of 8 × 1750 µs.

### 9.2 The patterns `opt2-mix8` and 7 × 4400 µs on full swings (runs of the main session)

The agents measured the full swings on 10 shots only. The main session measured the pattern of today, `opt2-mix8` and the equal pattern 7 × 4400 µs (`join-4400x7`) on the first 50 shots of three sets, with a start from the radar (command `join`, tables in `vision-flash-pattern-study/join/`). Strict pass (loose pass) of 50 shots, 0.5 m / 0.7 m:

| Set | Ball speed | Today | `opt2-mix8` | 7 × 4400 µs |
| --- | --- | --- | --- | --- |
| `full-wedges` | 17.6 to 47 m/s | 41 (50) / 40 (48) | 50 (50) / 48 (50) | 50 (50) / 50 (50) |
| `full-irons` | 26 to 65 m/s | 49 (50) / 49 (50) | 46 (50) / 49 (50) | 49 (50) / 50 (50) |
| `full-driver` | 39 to 75 m/s | 50 (50) / 50 (50) | **32 (50)** / 47 (50) | **36 (44)** / 50 (50) |
| Sum of 150 | | 140 (150) / 139 (148) | 128 (150) / 144 (150) | 135 (144) / 150 (150) |

The cost by ball speed: strict pass of the 150 shots at 0.5 m / 0.7 m (count from `join/shots.csv`):

| Ball speed | Shots | Today | `opt2-mix8` | 7 × 4400 µs |
| --- | --- | --- | --- | --- |
| Below 25 m/s | 11 | 3 / 1 | 11 / 10 | 11 / 11 |
| 25 m/s to 62 m/s | 113 | 112 / 112 | 113 / 111 | 113 / 113 |
| 62 m/s or faster | 26 | 25 / 26 | **4** / 23 | **11** / 26 |

- **`opt2-mix8` and 7 × 4400 µs are better for the wedges** (50 and 48, 50 and 50, against 41 and 40). The failures of the pattern of today are the slow wedges (17.6 m/s to 24 m/s at 0.7 m).
- **`opt2-mix8` loses fast balls at 0.5 m.** All 22 failures at 0.5 m (18 drivers and 4 irons) are balls of 62 m/s or faster: of the 26 balls of 62 m/s or faster, 4 pass strict, against 25 with the pattern of today. Such a ball is in the view for only two flashes. With different intervals, two images fit more than one pair of flash numbers (reason `rival`), and the analysis gives the status `estimated`. The values are correct: the largest errors of these 22 shots are 0.03 % of ball speed, 0.006° of VLA and 0.059° of HLA. The pattern of today has the same two images, but its intervals are equal and the analysis accepts the adjacent pair.
- At 0.7 m the view is larger and the loss is small (3 drivers, 71.8 m/s to 75.3 m/s: the HLA has the status `estimated`, with correct values).
- The equal pattern 7 × 4400 µs also loses fast balls at 0.5 m, with values that are not correct (section 9.3).
- No full swing turns more than one half turn in the shortest interval of `opt2-mix8` (largest 154°, count from `join/shots.csv`). In the longest interval (7650 µs) each wedge and 98 % of the irons turn more than one half turn. A spin measurement must use the short intervals at the start of the pattern.

Thus `opt2-mix8` as the only pattern for each shot has a cost: at 0.5 m approximately one third of the drivers (18 of 50) gets the status `estimated` in place of `measured`. Three methods can remove this cost. The study did not measure them:

1. The pattern of today stays the default, and the slow-shot pattern is a setting for chips (the recommendation of section 10).
2. A club speed from the radar selects the pattern of today for a fast swing (the table of option 1 with two steps). A fast swing gives a strong radar signal, thus this step is the easy part of option 1.
3. An analysis change: with two images and a start from the radar, the first flash is before the impact, thus the first image is one of the first flashes. This can remove the rival pair. This is a change of `overlap.py`, which this task did not change.

### 9.3 `opt2-mix8` against the equal long pattern 7 × 4400 µs

The review found that the equal pattern 7 × 4400 µs (`opt1-fix-4400x7`, a control of option 1) gives the same chips as `opt2-mix8` with a start from the radar. It uses only the settings `flash_count` and `flash_period_us`, which exist today. The main session then measured it on the full swings and with the starts from the microphone (`join-4400x7`, tables in `join/`). Strict pass, 0.5 m / 0.7 m:

| Case | Today | `opt2-mix8` | 7 × 4400 µs |
| --- | --- | --- | --- |
| Chips, start `radar` (of 100) | 38 / 23 | 72 / 75 | 72 / 75 |
| Chips, start `mic` | 44 / 33 | 55 / 48 | 27 / 22 (loose 95 / 95) |
| Chips, start `mic-late` | 33 / 47 | 51 / 57 | 59 / 59 |
| `full-wedges` (of 50) | 41 / 40 | 50 / 48 | 50 / 50 |
| `full-irons` (of 50) | 49 / 49 | 46 / 49 | 49 / 50 |
| `full-driver` (of 50) | 50 / 50 | 32 / 47 | 36 / 50 |

The row of the chips with the start `radar` for 7 × 4400 µs is the row of `opt1-fix-4400x7` (`opt1/`); the other rows of 7 × 4400 µs are `join-4400x7`. Reviewer A also measured the start `mic` at 0.5 m and got the same 27.

- **Chips with a start from the radar: no difference.** The two patterns give 72 / 75. Of the 200 shots of the two distances, each pattern passes 11 that the other pattern does not pass (reviewer A; the fix agent of the review counted the same). The advantage of `opt2-mix8` on these chips is not shown.
- **Start `mic`: `opt2-mix8` is better** (55 / 48 against 27 / 22). With 7 × 4400 µs most chips have correct values (loose 95 / 95) with the status `estimated`: 68 and 73 shots with the reason `rival`, 60 and 60 also with `launch-at-flash` (count from `join/shots.csv`). With equal intervals and no ball at rest, the analysis cannot tell the flash numbers.
- **Start `mic-late`: 7 × 4400 µs is better** (59 / 59 against 51 / 57).
- **Fast drivers at 0.5 m: `opt2-mix8` is better.** 7 × 4400 µs has 14 failures: 6 have a ball speed error of −43 % to −55 % with the status `estimated` (two cameras), and 8 have a result from one camera only (count from `join/shots.csv`). The 18 failures of `opt2-mix8` have correct values. At 0.7 m 7 × 4400 µs passes 50 of 50 drivers, `opt2-mix8` 47.
- **Spin: `opt2-mix8` is better.** With 7 × 4400 µs each full wedge and 20 % of the irons turn more than one half turn in each interval (table 3 of `comparison.md`): a spin measurement is not possible for them. `opt2-mix8` has no full swing with more than one half turn in its shortest interval.
- **The firmware: 7 × 4400 µs is better.** It needs no change of the firmware, the safety script can calculate it, and the exposure rule of the app is correct for it (26 612 µs, step 2^-5 s).

### 9.4 A chips set with another seed

The build agent of option 2 selected `opt2-mix8` among 40 candidates on the chips of the study, and the same chips measure it. Thus its numbers on that set are optimistic. The main session made the chips set again with the seed 72102 (the set of the study has the seed 72101; module `heldout`, tables in `vision-flash-pattern-study/heldout/`, table 6 of `comparison.md`) and measured four patterns with a start from the radar. Strict pass (loose pass), 0.5 m / 0.7 m:

| Pattern | Set with the seed 72102 | Set of the study |
| --- | --- | --- |
| Today | 33 / 21 (70 / 55) | 38 / 23 (76 / 55) |
| `opt2-mix8` | 69 / 63 (91 / 89) | 72 / 75 (93 / 89) |
| `opt1-fix-4400x7` (7 × 4400 µs) | 71 / 68 (82 / 79) | 72 / 75 (84 / 80) |
| `opt1-t3x4`, radar case `exact` | 86 / 84 (94 / 93) | 88 / 87 (95 / 96) |

- The order of the patterns stays. Reviewer A measured the pattern of today, `opt2-mix8` and `opt1-fix-4400x7` on a set with the same seed and got the same strict numbers.
- `opt2-mix8` loses 12 chips at 0.7 m. In the band of 5 m/s to 9 m/s (14 chips in this set) it gives 7 % / 0 % (1 / 0 chips), against 27 % / 13 % on the set of the study.
- `opt2-mix8` and 7 × 4400 µs stay approximately equal (69 / 63 against 71 / 68).

## 10. Recommendation (proposal)

**Proposal. The owner has not decided.** The first version of the study recommended option 2 with `opt2-mix8` as the pattern for slow shots. After the review (sections 7, 9.3 and 9.4) the recommendation is:

1. **No pattern of the study is good as the only pattern for each shot.** `opt2-mix8` and 7 × 4400 µs both lose fast drivers at 0.5 m (32 and 36 of 50 pass strict, against 50 of 50; section 9.2). The pattern of today stays the pattern for full swings. The slow-shot pattern is a second pattern: a setting for chips now, and later an automatic selection from the radar speed (option 1).
2. **First step, with no change of the firmware: the equal pattern 7 × 4400 µs for chips**, with the settings `flash_count` 7 and `flash_period_us` 4400 that exist (section 11.6).
   - With a start from the radar it gives the same chips as `opt2-mix8`: 72 / 75 strict passes of 100 against 38 / 23 today.
   - The safety script can calculate it, and the exposure rule of the app is correct for it (26 612 µs, step 2^-5 s).
   - It permits the tests on the board that the study cannot do: the ambient light at 2^-5 s and the trigger of a slow swing.
3. **`flash_offsets_us` with `opt2-mix8` (option 2) stays the recommendation for the firmware work of V7-T2** (issue #99), because it is the better pattern where the equal pattern is weak:
   - a start from the microphone: 55 / 48 against 27 / 22 (start `mic`, section 9.3). A start from the microphone is necessary if the radar does not trigger on a slow swing; this is not known (section 5);
   - the spin of the wedges: one short interval (1750 µs) with less than one half turn for each full swing;
   - fast balls: correct values, with the status `estimated`, where 7 × 4400 µs gives errors of −43 % to −55 %.
   - Its advantage on the chips with a start from the radar is not shown: it is inside the noise (72 / 75 for the two patterns; 69 / 63 against 71 / 68 on the chips with another seed).
   - It needs no radar speed, and from issue #42 it needs only `flash_offsets_us`.
4. **Option 1 later, not option 3.** When the firmware has a club speed before the impact, a table can select a longer equal pattern for the slowest chips (88 / 87, radar case `exact`). Before this work, record the radar signal of real slow swings: the decision needs the trigger rate and the speed error of real signals, also a speed that is systematically low (section 5). Option 3 is not recommended: the time between two camera triggers is not known, and the firmware, the app and the simulated controller need the most changes. With the strict rule of today two frames give less than one long exposure with the same flashes; the order of option 2 and option 3 depends on the status rule of the HLA (section 7).

Conditions and costs of the recommendation:

- The exposure of a shot with the slow-shot pattern becomes 2^-5 s (31.25 ms), 2 times the ambient light of today. The study cannot show the effect. Examine it on real frames with the cap of the lens (open item 12 of the vision design). This is a reason for the first step.
- **The numbers of `opt2-mix8` are optimistic.** It was selected among 40 candidates on the same chips. On the chips with another seed it gives 69 / 63, and 7 % / 0 % in the band of 5 m/s to 9 m/s (section 9.4).
- **A slow-shot pattern for each shot costs fast balls at 0.5 m**: with `opt2-mix8` 32 of 50 drivers pass strict against 50 of 50 (all 50 pass loose); of the 26 balls of 62 m/s or faster, 4 pass strict against 25 (section 9.2). With 7 × 4400 µs, 36 of 50 drivers pass strict, and 6 of the 14 failures have a wrong ball speed. Thus the recommendation keeps the pattern of today for full swings.
- With a setting for chips, the player or the app selects the pattern before the shot. A chip in the mode of the full swings is measured as today (38 / 23).
- The chips below 9 m/s stay weak: 27 % / 13 % of 15 chips with `opt2-mix8`, 0 % / 0 % with 7 × 4400 µs. Only the slow step of option 1 measures them (87 % / 87 %).
- The order of the patterns of options 2 and 3 depends on the status rule of the HLA (issue #232), and a difference of a few shots of 100 is noise (section 7).
- No option gives 95 of 100. The target of issue #101 also needs the analysis changes of section 11.4.

Alternatives for the owner:

- **Option 1 now** (the best numbers). It adds a real-time speed estimate to the firmware before the pattern can be tested, and the exposure is 2^-4 s for each shot.
- **`flash_offsets_us` at once**, without the first step with 7 × 4400 µs. This gives the better pattern for a start from the microphone earlier, but the first test on the board then needs the change of the strobe code (section 11.1).
- **One pattern for each shot** (`opt2-mix8` or 7 × 4400 µs as the default). No selection before the shot, but the fast drivers at 0.5 m lose the status `measured` (section 9.2).

## 11. What the recommended option needs

The recommendation has two steps (section 10). Section 11.6 gives what the first step (7 × 4400 µs for chips) needs: no change of the firmware. Sections 11.1 to 11.5 give what `flash_offsets_us` with `opt2-mix8` needs (option 2, task V7-T2).

### 11.1 Firmware (task V7-T2, issue #99)

- The setting `flash_offsets_us` (section 11.2).
- The strobe code uses the count and the period at this time. These functions need the list of offsets: the check of a sequence, the build of the sequence for the pulse generator, the duration of the sequence, and the blanking of the microphone (controller link, section 9.2: "the planned start of flash k is T + k x `flash_period_us`").
- **This changes the code that applies the strobe rules.** The safety rules of the repository do not permit a change of the strobe safety logic as a part of another task. It must be its own task, with the tests of the strobe rules for a list of offsets.
- The firmware refuses an interval of more than 100 000 µs (`STROBE_PERIOD_MAX_US`). The rules for the list must say if this limit applies to each interval of the list.
- The radar detector ignores the radar data from the first flash to 1.5 ms after the end of the last flash (controller link, sections 8 and 9). With `opt2-mix8` this time becomes approximately 32 ms (today approximately 14 ms).
- The simulated controller needs the same setting, for the tests.
- The default pattern: an owner decision (section 13).

### 11.2 Controller link, section 7.7

`flash_offsets_us` becomes a real setting. Proposed rules (the text is in the controller link, marked as a proposal):

- A list of the time of the start of each flash from the start of the first flash, in microseconds. The first value is 0. The values increase. An empty list means equal intervals of `flash_period_us`.
- When the list is not empty, it must have `flash_count` values. Else the firmware refuses the command.
- The strobe rules apply to the list: 16 flashes or fewer, 400 µs or more from the end of one flash to the start of the next, 500 ms or less from the first flash to the last flash.
- The sentence "Different intervals show the sequence of the images" gets a condition: 3 or more ball images, and intervals that are not a geometric series.
- The `flash` object of the controller `shot` record (`count`, `width_us`, `period_us`, `delay_us`) gives the pattern with equal intervals. With a list, its `period_us` is wrong in the same way as `flash_period_us`. In the firmware, the strobe result (`start_offset_us[i]` = i × `period_us`, from which `flash_us` comes) also needs the list. The proposal names them; the firmware task defines the change.

Not defined by the proposal, for issue #99 (design decisions of the firmware task):

- The line limits. A command line has 127 characters or fewer (controller link 7.1): `@999999 set flash_offsets_us ` and 16 values of 6 digits make approximately 135 characters. The `settings` object is in the `get` ack, in the `shot` record and in the `dump` record, and a line has less than 4000 characters; the worst `dump` line is 3968 characters (controller link 9.5). A list of 8 values adds approximately 60 characters, a list of 16 values approximately 130: a cap of a list in the `dump` record must then become smaller, as in firmware 0.6.0 and 0.6.1.
- The syntax of `set` for a list, and how to send an empty list.
- The JSON type of the value in `settings`.
- The entry in `ranges`. The host reads a list of two numbers, for example `[0,500000]`, as a minimum and a maximum of a number, and the settings window shows a number box.
- The order of `set flash_count` and `set flash_offsets_us`: which command the firmware refuses when the count and the list do not agree, and how the user changes both.

### 11.3 Shot record format

- **No new field and no new format version.** `flash_us` of each frame gives the time of each flash, and the analysis uses these times. The `settings` object of the controller record contains each setting, thus also `flash_offsets_us`.
- A reader must not calculate flash times from `flash_period_us` when `flash_offsets_us` is not empty. The record format gets this sentence (marked as a proposal).
- Section 5.7 says that more frames "cannot show the ball again". This is true for a fast ball only. The proposal corrects the sentence; the recommendation does not use a second frame.

### 11.4 App and analysis

- **The exposure rule of issue #222** (`flopshot.core.exposure`) uses the count and the period. With `opt2-mix8` it would set 12 462 µs, thus the step 2^-6 s (15 625 µs), and the camera would lose the flashes at 22 600 µs and 30 250 µs (the flash at 15 000 µs ends at 15 212 µs, inside the exposure). The rule must be `flash_delay_us` + the last offset + `flash_width_us`. This is necessary before the first use of the pattern. The documents that give the formula for equal intervals also change: controller link 9.5, [hardware interface](hardware-interface.md) and [capture app design](capture-app-design.md).
- The app shows and sends `flash_offsets_us`.
- The analysis reads the pattern without a change. These changes of the analysis give more passes with each pattern (section 8); they are not a part of V7-T2:
  - a ball image that the edge of the frame cuts (the class of issue #100);
  - the direction limit of 45° of the associate step for steep chips;
  - the status rule of the HLA uncertainty (issue #232, open item 21);
  - the reason `launch-at-flash` when the other solutions agree (start from the microphone);
  - the velocity at the launch when no flash shows the ball at rest (start from the microphone);
  - 2 ball images in each camera with different intervals (fast drivers, section 9.2).

### 11.5 The parts of issue #42

| Part of issue #42 | Option 2 (`flash_offsets_us`, task V7-T2) | Option 1 later | Option 3 (not recommended) |
| --- | --- | --- | --- |
| Setting `flash_offsets_us` | **Necessary** | Necessary for the fallback `opt2-mix8` | Not necessary for `opt3-always`; necessary for the hybrid with the fallback `opt2-mix8` |
| Settings `frames` and `frame_period_us` | Not necessary | Not necessary | Necessary |
| Record fields `camera_trigger_us` and `frame_flash_us` | They exist; one value for each shot, no change | No change | Two values for each shot |
| The strobe rules for all the flashes of one shot | Necessary for a list of offsets | The same | Necessary for two frames |
| The exposure calculation of the safety document again | Necessary by issue #42 before the first use; the owner decides (section 13). The result is probably the value of 8 × 1750 µs (section 9.1) | The same for each step and for the fallback | Necessary: the CAUTION of controller link 7.7 for more than one frame |
| The measurement of the minimum time between two camera triggers | Not necessary | Not necessary | Necessary first |
| The first goal of issue #42: the club and the ball in different frames, with the radar 10 ms to 15 ms before the impact | Not a part of this study. It stays open. | The same | The same |

### 11.6 The first step: 7 × 4400 µs for chips, with no change of the firmware

- **Firmware: no change.** The settings `flash_count` 7 and `flash_period_us` 4400 exist. The fix agent of the review verified the allowed ranges in the [controller link](controller-link.md), section 9.5: `flash_count` 1 to 16, `flash_period_us` 401 to 100 000 µs. The pattern also obeys the strobe rules of version 1 (7 flashes of 16 or fewer, 26.4 ms from the first flash to the last flash, 4388 µs from the end of one flash to the start of the next with flashes of 12 µs).
- **App: no change for the exposure.** The exposure rule of the app (`flopshot.core.exposure`) is `flash_delay_us` + (`flash_count` − 1) × `flash_period_us` + `flash_width_us`: correct for equal patterns. It gives 26 612 µs, thus the step 2^-5 s (31 250 µs).
- **A setting for chips.** The player or the app sets the pattern before the shot, and sets the pattern of today again for full swings. How the app shows this (a mode, a profile of settings) is not defined by the study.
- **Safety.** 7 flashes, 4400 µs apart, is an equal pattern in the range of safety 2.4. The script `eye_safety_shot_pattern.py 7 4400` calculates it (reviewer B ran it: the values are equal to or better than those of 8 × 1750 µs). Issue #42 asks for the calculation before the first use of a new pattern; the owner decides (section 13).
- **Radar.** The radar detector ignores the radar data from the first flash to 1.5 ms after the end of the last flash: approximately 28 ms with this pattern (today approximately 14 ms).
- **What the first step measures.** The ambient light at 2^-5 s on real frames, and whether the radar or the microphone triggers on a slow swing. The study cannot show these.

## 12. How the numbers were made, and what is not done

- **The numbers of the agents.** Each build agent made its tables with 2 processes while two other agents used the same computer (4 cores, load average 12 to 27). The pass numbers do not depend on the load. No number of this document is a time.
- **The numbers of the main session.** The main session measured the tables of the three options again on the joined branch, on the computer with no other work: each row of `opt1/`, `opt2/` and `opt3/` (66 runs of 100 chips and 56 control runs of 10 shots). The images of the main variants (`opt2-mix8`, `opt1-t3x4`, `opt3-always-p16`, `opt3-hybrid-p16` and `opt3-oneframe-8x4000`) were made new. The other variants used the images of the agents and only the analysis ran again. Result: the files `summary.csv` and `shots.csv` of the three options are the same as the files of the agents, byte for byte. The reference tables (`reference/`) were not measured again. The files `variants.csv` of option 1 and of option 3 changed in the join step: the fallback `fixed-unequal` is now the pattern `opt2-mix8`, thus the longest pattern of `opt1-t3` and of `opt3-hybrid-p16` is 30 462 µs. The tables of sections 9.2 and 9.3 (`join/`, with `join-4400x7`) and of section 9.4 (`heldout/`) are runs of the main session. Reviewer A measured some of these numbers again with its own scratch runs and got the same result: the start `mic` of 7 × 4400 µs at 0.5 m (27) and the three patterns today, `opt2-mix8` and `opt1-fix-4400x7` on the chips with the seed 72102.
- **The numbers of the reviewers only** (not measured again by the main session): the step counts of a biased radar speed (section 5, reviewer A), the paired sign tests (section 7, reviewer A), the 11 chips that only one of `opt2-mix8` and 7 × 4400 µs passes (section 9.3, reviewer A), and the script runs of reviewer B (section 9.1).
- **The counts of the fix agent of the review** from the files `shots.csv` (no new run): the classes of section 7 (the oneframe row), the cost by ball speed of section 9.2, the reasons with the start `mic` and the driver failures of section 9.3, the band size of section 9.4.
- **Not done:**
  - A real radar signal, a real frame and ambient light. All numbers are from synthetic images.
  - A spin measurement on images. The spin numbers are a calculation of the turn.
  - Option 1 with a start from the microphone and a table (not possible: no speed), and the hybrid with the microphone starts.
  - A search for a pattern with different intervals and more than 8 flashes. `opt2-mix10` was made by hand.
  - The full benchmark of the full swings with the selected pattern: issue #289, at the end of Vision 7.
  - The firmware, the simulated controller, the app and the analysis are not changed.
- **Cases not tested that can change the order of the options** (review finding A14):
  - other distances than 0.5 m and 0.7 m;
  - a radar speed that is systematically low (section 5);
  - other delays of the start from the microphone: with `mic-late`, `opt2-mix8` (51 / 57) and `opt3-always-p16` (50 / 54) are approximately equal, and 7 × 4400 µs gives more (59 / 59);
  - the ambient light (no ambient light in the synthetic images);
  - the fallbacks of option 1 and of the hybrid on full swings with 50 shots, and the other equal long patterns (`opt1-fix-2500x8`, `opt3-oneframe-8x4000`) on full swings and with the starts from the microphone;
  - a selection of the pattern of option 2 on a set that does not measure it (section 9.4 gives one other set for four patterns only).

Faults that the study found outside its scope (no correction here):

| Fault | Where | Found by |
| --- | --- | --- |
| The exposure rule ignores `flash_offsets_us` (section 11.4) | `flopshot.core.exposure` | Build agent of option 2; the main session read the code |
| With two camera triggers 16 ms to 20 ms apart, the window of the first trigger ends at the second trigger, but a frame arrives 38 ms to 42 ms after its trigger. The first frame would go to the second slot. Read in the code, not tested: the simulated controller gives one trigger. | `flopshot.core.shots`, `fill_slots` | Build agent of option 3 |
| In the study sessions with the start `mic`, the record keeps `trigger: radar`. The camera trigger and the flash times move (reviewer A: chips record 1 with the pattern of today, launch at 30 000 000 µs, `trigger_us` 30 001 080, `camera_us` 30 001 111, first flash 30 003 200). A limit of the study code, not of the product. | `flashpattern/common.py` | Build agent of option 1; corrected by reviewer A |
| Record 99 of the chips (VLA 44.6°) fails at 0.7 m with each pattern, with 5 separate images in each camera | Associate step, direction limit | Build agents of options 1 and 2 |

## 13. Decisions for the owner

**Proposal. The owner has not decided.**

1. **The option.** The recommendation is in section 10: the pattern of today for full swings, a second pattern for slow shots, first 7 × 4400 µs and then `flash_offsets_us` with `opt2-mix8` (option 2); option 1 later. The alternatives are in section 10.
2. **The slow-shot pattern as a second pattern** (a setting for chips now, an automatic selection from the radar speed later), **or one pattern for each shot** (`opt2-mix8` or 7 × 4400 µs as the default). Section 9.2 gives the cost for the full swings.
3. **The first step with 7 × 4400 µs and no change of the firmware, or `flash_offsets_us` at once.** The first step permits the tests on the board earlier (ambient light, trigger of a slow swing); `flash_offsets_us` gives the better pattern for a start from the microphone (section 9.3).
4. **The exposure calculation of the safety document for `opt2-mix8`** (and for 7 × 4400 µs before its first use): skip it because the pattern is in the range of safety 2.4, or run it. Issues #42 and #99 ask for it before the first use. The script cannot calculate different intervals; 8 × 1750 µs (already calculated in safety 2.4) is a more severe bound for `opt2-mix8`, with the same count and its shortest interval (section 9.1). For 7 × 4400 µs the script calculates the pattern itself.
5. **The change of the strobe code for `flash_offsets_us`** as its own task (section 11.1), because it changes the code that applies the strobe rules.
6. **The exposure of 2^-5 s for a slow-shot pattern**: accept it for the first test, or first examine the ambient light on real frames.
7. **Option 1 later**: record real slow swings with the radar before the work on a speed estimate in the firmware. This can be a new issue of Vision 7 or later.
8. **The target of issue #101.** 95 of 100 chips needs the analysis changes of section 11.4. The owner can keep the target and add these changes to Vision 7, or change the target for the chips below 9 m/s.
