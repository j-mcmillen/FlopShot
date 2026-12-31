# FlopShot flash pattern study for slow shots

## 1. About this document

This document compares three flash patterns for slow shots (chips from 5 m/s to 33 m/s), and a fourth option that the owner asked for after the review (the option `multi`: the pattern of today in frame 0 and more camera frames after it, for each shot; section 9.5). It gives the options and the reading of the study at its end. It is the task V7-T1 of [the vision plan](vision-plan.md) (issue #98). It also contains the comparison that issue #286 asked for.

**Status: research. No option is selected.** (Firmware 0.13.0 to 0.15.0 used the table of `opt1-t3x4`. Firmware 0.15.1 has a different table, which this study did not examine: [controller link](controller-link.md), section 14.2, issue #643.) [Vision 7 (chips): research and findings](v7-research-and-findings.md) is the summary of this study, of its exploration path and of its data. The owner decided on 16 December 2026 that the milestone is probably not achievable until there is data from the board on the radar signal and speed of slow swings and on the minimum time between two camera triggers; the issues of the milestone have the label `needs-board` (section 13.3). Section 10 gives the reading of the study at its end and the options. Section 13 gives the open decisions for the owner. The specification documents ([vision design](vision-design.md), [controller link](controller-link.md), [shot record format](shot-record-format.md)) are not changed by this study; section 7 of the summary keeps the interface notes for the later firmware task.

**ALL NUMBERS IN THIS DOCUMENT ARE CALCULATIONS ON SYNTHETIC IMAGES. THEY ARE NOT MEASUREMENTS.** No board was available. No person measured a real ball, a real radar signal or a real camera for this study.

**The analysis changed after this report** (issue #627, analysis 0.19.0): one flight fit replaced the steps associate, position and fit. The numbers of this report, and the names of steps, settings, flags and reasons that are not there any more, are the record of the analysis of that time.

The text obeys the writing rules of ASD-STE100, Simplified Technical English. An STE checker tool did not examine the text. [The glossary](../../docs/glossary.md) gives the technical names.

Files of the study:

| File | Content |
| --- | --- |
| [vision-flash-pattern-study/contract.md](vision-flash-pattern-study/contract.md) | The contract of the benchmark: the shots, the start models, the radar model, the limits of a pattern, the metrics, the format of the tables |
| [vision-flash-pattern-study/comparison.md](vision-flash-pattern-study/comparison.md) | All the numbers of the options in six tables. A command makes this file from the tables of the options. |
| `vision-flash-pattern-study/reference/`, `opt1/`, `opt2/`, `opt3/` | For each option: `variants.csv`, `shots.csv` (one row for each shot), `summary.csv` and `report.md` (the report of the build agent of the option, with the causes of the failures) |
| `vision-flash-pattern-study/join/` | A run of the main session: the pattern of today, `opt2-mix8` and the equal pattern 7 × 4400 µs (`join-4400x7`) on 50 shots of each of three full-swing sets, and `join-4400x7` on the chips with the starts `mic` and `mic-late` (sections 9.2 and 9.3) |
| `vision-flash-pattern-study/heldout/` | A run of the main session: four patterns on a chips set with another seed (section 9.4) |
| `vision-flash-pattern-study/multi/` | The option `multi` (section 9.5): `variants.csv`, `shots.csv`, `summary.csv` and `report.md` (the report of its build agent) |
| `software/host/src/flopshot/synth/study/flashpattern/` | The code. `python -m flopshot.synth.study.flashpattern <option> --work <folder>` makes the tables of one option again. The module `heldout` makes the tables of `heldout/`. |

Who made the numbers: one build agent made the tables of each option, while the other agents used the same computer. The main session then made all the tables again on the computer without other load (section 12). Two reviewers examined the study; the corrections after the review are in this version. The option `multi` was added after the review: no new reviewer examined it (section 12). A number of this document without a remark is in `comparison.md`. Each other number has its source next to it.

Related documents:

| Document | What this study uses from it |
| --- | --- |
| [Vision design](vision-design.md) | Section 5 (ball images that touch), 8.2 (associate), 8.4 (fit), 8.10 (radar values), 10.2 and 10.3 (status), 12.5 (the benchmark and the targets of Vision 4) |
| [Controller link](controller-link.md) | Section 7.7: the settings `frames`, `frame_period_us` and `flash_offsets_us` of issue #42 |
| [Shot record format](shot-record-format.md) | Section 5.4 (frames and `flash_us`), 5.7 (more than one frame) |
| [Safety](../../docs/safety.md) | Section 2.4: the range of the flash patterns that has an exposure calculation (8 flashes or fewer, 1500 µs or more apart). The owner said on 16 December 2026 that these requirements will be relaxed (section 13.1); this study does not change the safety document. |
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
| `multi`: today in frame 0 and later frames, for each shot (section 9.5) | `multi-1x4`: frame 0 the pattern of today, 1 later frame of 4 flashes 4000 µs apart, frame period 16 000 µs, 12 flashes | 39 / 34 (loose 87 / 91) | 11.8 / 11.5 m/s | 2 × 2^-6 s (2; each frame 1) | `frames`, `frame_period_us` (issue #42), different flashes in each frame, a second camera trigger, three analysis changes (section 9.5) |
| `multi`, two later frames | `multi-2x4`: 2 later frames of 4 flashes, 16 flashes | 39 / 38 (loose 87 / 91) | 11.8 / 7.7 m/s | 3 × 2^-6 s (3) | The same |

**The option `multi` (section 9.5), asked by the owner after the review.** The pattern of today in frame 0, for each shot, and more camera frames after it, for each shot. No selection, no radar speed, no mode.

- **Drivers do not change** (50 / 50 of 50 at 0.5 m and at 0.7 m, each variant): the ball has left the view before frame 1.
- **The later frames show the slow ball.** With `multi-1x4`, the chips with the three values inside the targets (loose pass) are 87 / 91 of 100, against 76 / 55 today. The results from one camera only fall from 44 / 53 to 5 / 1.
- **With the analysis of today, the strict pass does not get better**: 39 / 34 (`multi-1x4`), 39 / 38 (`multi-2x4`), against 38 / 23 today. The irons and the wedges at 0.7 m get worse in the status only (irons 49 → 39, wedges 40 → 37 of 50; the values are the values of today). The analysis gives the right values the status `estimated`.
- **Three analysis changes are necessary** (section 9.5): associate the frames of a shot together, do not count one or two images at the edge of a later frame as evidence against the flash numbers, and take the launch window from frame 0. The study did not make them and did not measure them. The loose pass 87 / 91 is an upper estimate of what they can give, not a measured strict pass.
- One later frame gives most of the gain. 2 or 3 later frames give 39 / 38 and 39 / 37 strict, 87 / 91 loose. `multi-3x4` (20 flashes) is above the firmware limit of 16 flashes.
- The later frames do not save a start from the microphone (`multi-2x4`: `mic` 42 / 43, `mic-late` 27 / 45; today 44 / 33 and 33 / 47).
- The frame period 16 000 µs is an assumption: the minimum time between two camera triggers is not measured (section 7).

The other options:

- No option gives 95 of 100 chips. The best is 88 / 87. Approximately 10 of the 100 chips fail with each pattern: they are steep chips (VLA 38° to 45°) that leave the top of the view, and status rules of the analysis (section 8).
- Option 1 is the best in the numbers, if the firmware knows the club speed. This speed does not exist in the firmware at this time, and the study did not have a real radar signal of a slow swing. The radar error of the study is uniform in ±10 % or ±20 % about the true value. A radar speed that is systematically low was not tested (section 5).
- With a start from the radar, `opt2-mix8` and the equal pattern 7 × 4400 µs give the same chips: 72 / 75 each, 1.9 times the passes of today at 0.5 m and 3.3 times at 0.7 m. The equal pattern needs no change of the firmware. `opt2-mix8` is better with a start from the microphone (55 / 48 against 27 / 22), for the spin of the full wedges, and for fast balls (correct values). Section 9.3 gives the comparison.
- `opt2-mix8` was selected among 40 candidates on the same 100 chips. On a chips set with another seed it gives 69 / 63 (section 9.4). Its numbers on the chips of the study are optimistic.
- No one-frame pattern of the study is good as the only pattern for each shot. At 0.5 m, 32 (`opt2-mix8`) and 36 (7 × 4400 µs) of 50 drivers pass strict, against 50 of 50 with the pattern of today (section 9.2). The option `multi` keeps the pattern of today in frame 0 and does not have this cost for the drivers.
- With the strict rule of today, option 3 is not better than one long exposure with the same flash times (70 / 73). The order of option 2 and option 3 depends on the status rule of the HLA (issue #232): with two cameras and the loose rule, two frames give 91 / 95 and `opt2-mix8` gives 92 / 89 (section 7). A difference of a few shots of 100 is noise. The minimum time between two camera triggers is not known (section 7).

**The reading of the study at its end (no option is selected): for each shot, the flash sequence of today in frame 0 and one more camera frame after it (the option `multi`, variant `multi-1x4`), together with three analysis changes. No selection, no radar speed, no mode. Without the analysis changes this option is not usable: the strict pass of the chips stays at 39 / 34, and the irons at 0.7 m get worse. Alternative 1: the firmware selects the flash offsets from the radar speed. Alternative 2: `opt2-mix8` for each shot.** Section 10 gives the reasons, the conditions and the alternatives. The owner then decided that the milestone waits for data from the board (section 13.3): the selection needs it. The earlier recommendation, 7 × 4400 µs as a setting for chips, is withdrawn: the owner does not accept a manual mode (section 13.1). Its numbers stay in the study as a comparison.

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

1. The pattern of today stays the default, and the slow-shot pattern is a setting for chips (the earlier recommendation; withdrawn, because the owner does not accept a manual mode, section 13.1).
2. A club speed from the radar selects the pattern of today for a fast swing (the table of option 1 with two steps). A fast swing gives a strong radar signal, thus this step is the easy part of option 1. (Alternative 1, section 10.2.)
3. An analysis change (alternative 2, section 10.3): with two images and a start from the radar, the first flash is before the impact, thus the first image is one of the first flashes. This can remove the rival pair. This is a change of `overlap.py`, which this task did not change.

The option `multi` (section 9.5) does not have this cost: frame 0 has the pattern of today for each shot, and the drivers pass 50 of 50.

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

### 9.5 The option `multi`: the pattern of today in frame 0 and more frames after it, for each shot

The owner asked this after the review (statement 3 of section 13.1): keep the right flash sequence for drivers and irons in each shot, and capture more frames after it for each shot. Do the later frames help the wedges and the chips? A build agent made the option (tables in `vision-flash-pattern-study/multi/`, report `multi/report.md`). The prototype is the prototype of option 3 (section 7): each frame is rendered as a one-frame session, and the frames of a shot are joined into one record. The analysis 0.7.2 reads the record without a change. Frame 0 has the images of the reference row (`reference` for the chips, `join-today` for the full swings). Frame 1 of `multi-1x4` has the same images as frame 1 of `opt3-always-p16`.

More than 8 flashes for each shot were permitted in this option, because the owner said that the eye-safety requirements will be relaxed (statement 2 of section 13.1). The firmware limit of 16 flashes for each sequence still applies.

| Variant | Later frames | Flashes of the shot | Last flash (µs from the first flash) | Exposure of each frame | Ambient factor |
| --- | --- | --- | --- | --- | --- |
| `multi-1x4` | 1 × (4 flashes, 4000 µs apart) | 12 | 28 000 | 12 462 µs and 12 212 µs: 2 × 2^-6 s | 2 |
| `multi-2x4` | 2 × (4 flashes, 4000 µs apart) | 16 (at the firmware limit) | 44 000 | 3 × 2^-6 s | 3 |
| `multi-4x2` | 4 × (2 flashes, 6000 µs apart) | 16 (at the firmware limit) | 70 000 | 2^-6 s and 4 × 2^-7 s | 3 |
| `multi-3x4` | 3 × (4 flashes, 4000 µs apart) | **20: above the firmware limit; the firmware refuses it** | 60 000 | 4 × 2^-6 s | 4 |

Frame 0 is always 8 flashes 1750 µs apart. The frame period (from the first flash of one frame to the first flash of the next frame) is 16 000 µs for each variant. **This is an assumption**: the minimum time between two camera triggers is not measured (section 7). `multi-4x2` needs `frames` 5; the range of controller link 7.7 is 1 to 4.

Chips, start from the radar, 0.5 m / 0.7 m (`multi/summary.csv`):

| Variant | Strict | Loose | Slowest strict pass (m/s) | Strict, 5 m/s to 9 m/s (15 chips) | Strict, 9 m/s to 13 m/s (14 chips) |
| --- | --- | --- | --- | --- | --- |
| Today | 38 / 23 | 76 / 55 | 17.5 / 25.6 | 0 % / 0 % | 0 % / 0 % |
| `multi-1x4` | 39 / 34 | 87 / 91 | 11.8 / 11.5 | 0 % / 0 % | 7 % / 7 % |
| `multi-2x4` | 39 / 38 | 87 / 91 | 11.8 / 7.7 | 0 % / 13 % | 7 % / 21 % |
| `multi-3x4` | 39 / 37 | 87 / 91 | 11.8 / 7.7 | 0 % / 13 % | 7 % / 14 % |
| `multi-4x2` | 40 / 29 | 90 / 91 | 13.6 / 8.0 | 0 % / 7 % | 0 % / 7 % |

Below 13 m/s the values are frequently inside the targets with the status `estimated`: with `multi-1x4`, loose pass 8 of 15 / 14 of 15 chips in the band 5 m/s to 9 m/s and 10 of 14 / 8 of 14 in the band 9 m/s to 13 m/s, against 0 / 0 and 7 / 2 today (count from `multi/shots.csv` and `reference/shots.csv` for this version of the document). The results from one camera only: 5 / 1 with `multi-1x4`, against 44 / 53 today.

Full swings, start from the radar, the first 50 shots of each set, strict pass of 50 (`multi/summary.csv`, `join/summary.csv`):

| Set | Distance | Today (`join-today`) | `multi-1x4`, `multi-2x4`, `multi-3x4` | `multi-4x2` |
| --- | --- | --- | --- | --- |
| `full-driver` | 0.5 m / 0.7 m | 50 / 50 | 50 / 50 | 50 / 50 |
| `full-irons` | 0.5 m / 0.7 m | 49 / 49 | 49 / **39** | 49 / **44** |
| `full-wedges` | 0.5 m / 0.7 m | 41 / 40 | 41 / **37** | 41 / 42 |

The loose pass of each full swing is 50 of 50 with each variant. With `multi-1x4` at 0.7 m, 10 irons (32.3 m/s to 36.7 m/s) and 8 wedges (29.4 m/s to 38.6 m/s) pass today and fail; 5 wedges gain (count from `multi/shots.csv` and `join/shots.csv`). In all 62 lost full swings of the four variants the three values are the values of today; only the status changes (report of the option, section 3).

Starts from the microphone (`multi-2x4` only): `mic` 42 / 43, `mic-late` 27 / 45, against 44 / 33 and 33 / 47 today. Without a ball at rest, frame 0 does not fix the flash numbers. The later frames do not save a start from the microphone.

**Why the strict pass does not get better.** The images are not the problem: the later frames show a slow ball apart from the images of frame 0 and from the ball at rest. Three steps of the analysis lower the status (report of the option, section 5). Of the chips of `multi-1x4`, 46 / 57 have two cameras and the three values inside the targets, and fail the strict rule only because of a status (today 14 / 14):

1. **Each frame is associated alone, and the dense frame 0 of a slow ball is ambiguous alone** (cause `few_ball_images`). The 8 images of frame 0 overlap below 13 m/s, and the frame gets the reasons `rival`, `no-line` or `no-launch`. Then the whole shot is ambiguous. Proof: frame 1 of `multi-1x4` and of `opt3-always-p16` has the same images; only frame 0 is different. 35 / 46 chips pass with `opt3-always-p16` and fail with `multi-1x4` (1 / 3 the other way). The later frames alone are not a solution (strict 17 / 21): without the ball at rest the fit gives the velocity at the first image, and below 13 m/s the VLA error is −0.5° to −1.3°. Frame 0 gives the launch; the later frames give the path.
2. **A later frame with one or two images at the edge of the view** (reasons `rival unused-on-path`). A ball of 30 m/s to 38 m/s is still in the view at 0.7 m at frame 1. This causes each loss against today: chips 6 / 2, irons at 0.7 m 10, wedges at 0.7 m 8 (4-flash later frames).
3. **The launch window of the wrong frame** (`launch_outside_window`). When frame 0 has no stereo position, the fit takes the window of the launch time from the flashes of frame 1. The only cause of 9 / 2 chips of `multi-2x4`.

The necessary analysis changes (not made, not measured; a new task):

1. Associate the frames of a shot together, or do not count the reasons of one frame when the other frames fix the path and the flash numbers.
2. Do not count one or two images at the edge of a later frame as evidence against the flash numbers.
3. Take the launch window from frame 0 (the frame of the ball at rest).

**With these changes, the loose pass (87 / 91 for `multi-1x4`) is an upper estimate, not a measured strict pass.** It is possible only if the uncertainties of the fit then give the status `measured`. This is not tested.

Other facts of the option:

- **Spin.** No chip turns more than 180° in the shortest interval (1750 µs). In the interval of 4000 µs of a later frame, 92 % of the full wedges and 10 % of the irons turn more than 180° (`multi/summary.csv`, `half_turn_share_any`). The short intervals of frame 0 stay for the spin.
- **Strobe.** No variant is in the range of safety 2.4 (8 flashes or fewer). The build agent ran `eye_safety_shot_pattern.py` with all flashes 1750 µs apart as an upper limit (the real patterns have longer intervals after frame 0): at 100 mm with flashes of 12 µs, 1.52 % for the retina for one flash, and 3.04 % (16 flashes) and 3.22 % (20 flashes) with the pulse correction. In the worst case of the capacitor bank the last flash gets 86.9 % (16 flashes) of the current of the first flash with flashes of 12 µs, 55.4 % with flashes of 52 µs. The generator renders each flash with the same brightness: darker last flashes are not in the images.
- **Exposure.** Each frame has the step of today (2^-6 s) for `multi-1x4`: each image has the ambient light of today; the sum of the frames is 2 times.
- **Trigger.** With a start from the radar, frame 0 shows the ball at rest (as today). The later frames are all after the impact.

Not tested: the three analysis changes; the real camera (the minimum time between two triggers, the readout, the frame delay, more than one trigger with both cameras); the ambient light; the darker last flashes; the microphone starts of `multi-1x4`, `multi-3x4` and `multi-4x2`; the chips set with another seed; the eye-safety calculation of the exact patterns.

## 10. The reading of the study at its end, and the options

**No option is selected.** The milestone waits for data from the board (section 13.3). The first version of the study recommended option 2 with `opt2-mix8` as the pattern for slow shots. After the review, the recommendation was a second pattern for slow shots: first 7 flashes 4400 µs apart as a setting for chips, then `flash_offsets_us` with `opt2-mix8`. On 16 December 2026 the owner gave three statements (section 13.1). The owner does not accept a manual mode: the system cannot know the next shot. Thus the setting for chips (7 × 4400 µs) is withdrawn. Its numbers stay in the study as a comparison (sections 9.2 and 9.3). The reading of the study at its end is section 10.1, with two alternatives (sections 10.2 and 10.3). These are options for a later selection, not a proposal for a change of the specification.

### 10.1 The reading at the end of the study: the pattern of today in frame 0 and one later frame, for each shot

**No option is selected.** For each shot: frame 0 with the flash sequence of today (8 flashes, 1750 µs apart), and one more camera frame after it with 4 flashes 4000 µs apart (the option `multi`, variant `multi-1x4`: 12 flashes; frame period 16 000 µs as an assumption). Together with three analysis changes. No selection before the shot, no radar speed, no mode.

Reasons (section 9.5; the numbers are in `multi/summary.csv` and `multi/report.md`; 0.5 m / 0.7 m):

- **Drivers do not change.** 50 / 50 of 50 drivers pass strict at 0.5 m and at 0.7 m, as today. The ball has left the view before frame 1. A one-frame slow-shot pattern for each shot loses drivers at 0.5 m (`opt2-mix8` 32 of 50, section 9.2).
- **The later frame shows the slow ball.** The chips with the three values inside the targets (loose pass) are 87 / 91 of 100, against 76 / 55 today. The results from one camera only fall from 44 / 53 to 5 / 1.
- **The same sequence for each shot.** The player selects nothing (statement 1 of the owner). The firmware needs no club speed, and the option does not need a radar signal of a slow swing.
- **Each frame has the exposure of today** (2^-6 s): each image has the ambient light of today. The sum of the two frames is 2 times.

**This option is NOT usable without the analysis changes.** With the analysis of today the strict pass does not get better: 39 / 34 with `multi-1x4` and 39 / 38 with `multi-2x4`, against 38 / 23 today. The irons and the wedges at 0.7 m get worse in the status only: irons 49 → 39, wedges 40 → 37 of 50. Their values are the same as today, with the status `estimated`.

The three analysis changes (section 9.5):

1. Associate the frames of a shot together. A dense frame 0 of a slow ball is ambiguous alone.
2. Do not count one or two images at the edge of a later frame as evidence against the flash numbers.
3. Take the launch window from frame 0.

They are a new task. This study did not make them and did not measure them. **The number 87 to 91 of 100 (the loose pass) is an upper estimate of what they can give, not a measured strict pass.** The strict pass after the changes is not known.

The number of later frames:

- One later frame gives most of the gain. With 2 or 3 later frames: strict 39 / 38 and 39 / 37, loose 87 / 91 (the same as with one); the full swings are the same as with one later frame. In the bands below 13 m/s two later frames give a little more at 0.7 m (13 % and 21 % strict, against 0 % and 7 %).
- `multi-2x4` has 16 flashes: at the firmware limit. `multi-3x4` has 20 flashes: above the firmware limit of 16; the firmware refuses it.
- `multi-4x2` (4 later frames of 2 flashes, 16 flashes) gives 40 / 29 strict and 90 / 91 loose, and loses fewer full swings at 0.7 m (irons 44, wedges 42 of 50). It needs `frames` 5, above the range 1 to 4 of controller link 7.7.
- `multi-1x4` has the fewest flashes (12), the fewest frames (2) and the shortest time (31 625 µs from the first camera trigger to the end of the exposure of the last frame). If the analysis changes give more with two later frames, `multi-2x4` is the next variant to measure.

Limits and costs:

- **The microphone starts are not saved by later frames.** `multi-2x4`: `mic` 42 / 43, `mic-late` 27 / 45; today 44 / 33 and 33 / 47. `multi-1x4` was not measured with these starts.
- **The chips below 13 m/s** (`multi-1x4`, strict): 0 % / 0 % of 15 chips from 5 m/s to 9 m/s, 7 % / 7 % of 14 chips from 9 m/s to 13 m/s (today 0 % in each). The loose pass in these bands is 8 / 14 of 15 and 10 / 8 of 14 (section 9.5). Only the slow step of option 1 gives a strict pass there now (87 % / 87 % and 71 % / 71 %).
- **The frame period 16 000 µs is an assumption.** The minimum time between two camera triggers is not measured. If the exposure and the readout cannot overlap, it is approximately 24 ms (section 7). If the real time is much longer, a ball of 10 m/s or more can have left the view before the later frame. The study measured no frame period longer than 20 000 µs (`opt3-always-p20`). **Measure this time on the board first.**
- **12 flashes are above the 8 flashes of safety 2.4** and inside the firmware limit of 16. The option needs the eye-safety calculation for the pattern and the change of the safety document (statement 2 of the owner; section 13.2).
- The app has a fault for two camera triggers 16 ms apart (frame matching, section 12).
- The numbers of the option `multi` come from its build agent, and the main session measured them again; no new reviewer examined the option (section 12).
- No option gives 95 of 100 chips (section 8). The target of issue #101 also needs the analysis changes of section 11.4.

### 10.2 Alternative 1: the firmware selects the flash offsets from the radar speed

**No option is selected.** Option 1 with `flash_offsets_us` as the mechanism. Each row of the table of option 1 is a list of offsets. A fast club: the pattern of today. A slow club: a long pattern. No usable speed: `opt2-mix8` as the fallback, never the slowest step (section 5: the slowest step gives drivers 0 / 0 of 10). The selection is automatic: no mode.

- Numbers of the study: 88 / 87 (`opt1-t3x4`, radar case `exact`), 87 / 86 (`err20`), 86 / 84 on the chips with another seed (section 9.4), the full swings 10 / 10 of 10 (wedges and drivers, the control sets), the fallback `opt2-mix8` 72 / 75.
- Unknowns: the firmware has no club speed at this time; a slow swing possibly gives a weak radar signal or none; a speed that is systematically low was not tested (section 5).
- The app sets the exposure before the shot, thus for the longest pattern: 2^-4 s with the step of 8500 µs (4 times the ambient light), 2^-5 s without it (`opt1-t3`: 84 / 75).
- An idea that the study did not measure: each pattern starts with the same first flashes (the pattern of today), and the firmware selects the later offsets while the estimate of the speed gets better.

### 10.3 Alternative 2: `opt2-mix8` for each shot

**No option is selected.** One pattern for each shot, with `flash_offsets_us` only. No selection, no radar speed.

- Chips: 72 / 75 (69 / 63 on the chips with another seed, section 9.4). The best numbers with the start `mic` (55 / 48).
- Drivers at 0.5 m: 32 of 50 keep the status `measured`. The other 18 have correct values with the status `estimated` (section 9.2).
- An analysis rule for two images can possibly recover these drivers: with a start from the radar, the first flash is before the impact, thus the first image is one of the first flashes (section 9.2). Not measured.
- Exposure 2^-5 s for each shot (2 times the ambient light in one image).

### 10.4 Not kept as an option

- **A manual mode** (statement 1 of the owner): no setting for chips that the player selects before the shot. This includes the earlier first step with 7 × 4400 µs as a setting for chips.
- **7 × 4400 µs for each shot**: 36 of 50 drivers pass at 0.5 m, and 6 of the failures have a ball speed error of −43 % to −55 % (section 9.3).
- **Option 3 with no dense frame 0** (`opt3-always-p16`, 65 / 67): each shot, also a fast ball, gets only 4 flashes 4000 µs apart in frame 0. The study measured this pattern on 10 drivers only: 9 / 10 at 0.5 m and 10 / 10 at 0.7 m strict (`opt3/summary.csv`); not on the 50 drivers of section 9.2. The hybrid (`opt3-hybrid-p16`) needs the club speed of alternative 1.

## 11. What the options need

**No option is selected. Nothing of this section is applied to the specification documents.** Section 11.7 gives what the option of section 10.1 (the option `multi`, `multi-1x4`) needs. Sections 11.1 to 11.3 give what `flash_offsets_us` needs: this is the mechanism of alternative 1 (section 10.2) and of alternative 2 (section 10.3), and a possible form for the flashes of each frame of the option `multi`. Section 11.4 gives the changes of the app and of the analysis. Section 11.5 compares the parts of issue #42. Section 11.6 is the earlier first step (7 × 4400 µs as a setting for chips), which is withdrawn (statement 1 of the owner, section 13.1); it stays as a record.

### 11.1 Firmware (task V7-T2, issue #99)

For alternatives 1 and 2 (`flash_offsets_us`). The firmware parts of the option `multi` are in section 11.7.

- The setting `flash_offsets_us` (section 11.2).
- The strobe code uses the count and the period at this time. These functions need the list of offsets: the check of a sequence, the build of the sequence for the pulse generator, the duration of the sequence, and the blanking of the microphone (controller link, section 9.2: "the planned start of flash k is T + k x `flash_period_us`").
- **This changes the code that applies the strobe rules.** The safety rules of the repository do not permit a change of the strobe safety logic as a part of another task. It must be its own task, with the tests of the strobe rules for a list of offsets.
- The firmware refuses an interval of more than 100 000 µs (`STROBE_PERIOD_MAX_US`). The rules for the list must say if this limit applies to each interval of the list.
- The radar detector ignores the radar data from the first flash to 1.5 ms after the end of the last flash (controller link, sections 8 and 9). With `opt2-mix8` this time becomes approximately 32 ms (today approximately 14 ms).
- The simulated controller needs the same setting, for the tests.
- The default pattern: an owner decision (section 13).

### 11.2 Controller link, section 7.7

For alternatives 1 and 2. `flash_offsets_us` would become a real setting. Possible rules (they are not in the controller link; section 7 of the [summary](v7-research-and-findings.md) keeps them as interface notes):

- A list of the time of the start of each flash from the start of the first flash, in microseconds. The first value is 0. The values increase. An empty list means equal intervals of `flash_period_us`.
- When the list is not empty, it must have `flash_count` values. Else the firmware refuses the command.
- The strobe rules apply to the list: 16 flashes or fewer, 400 µs or more from the end of one flash to the start of the next, 500 ms or less from the first flash to the last flash.
- The sentence "Different intervals show the sequence of the images" gets a condition: 3 or more ball images, and intervals that are not a geometric series.
- The `flash` object of the controller `shot` record (`count`, `width_us`, `period_us`, `delay_us`) gives the pattern with equal intervals. With a list, its `period_us` is wrong in the same way as `flash_period_us`. In the firmware, the strobe result (`start_offset_us[i]` = i × `period_us`, from which `flash_us` comes) also needs the list. The study names them; the firmware task defines the change.

Not defined by the study, for issue #99 (design decisions of the firmware task):

- The line limits. A command line has 127 characters or fewer (controller link 7.1): `@999999 set flash_offsets_us ` and 16 values of 6 digits make approximately 135 characters. The `settings` object is in the `get` ack, in the `shot` record and in the `dump` record, and a line has less than 4000 characters; the worst `dump` line is 3968 characters (controller link 9.5). A list of 8 values adds approximately 60 characters, a list of 16 values approximately 130: a cap of a list in the `dump` record must then become smaller, as in firmware 0.6.0 and 0.6.1.
- The syntax of `set` for a list, and how to send an empty list.
- The JSON type of the value in `settings`.
- The entry in `ranges`. The host reads a list of two numbers, for example `[0,500000]`, as a minimum and a maximum of a number, and the settings window shows a number box.
- The order of `set flash_count` and `set flash_offsets_us`: which command the firmware refuses when the count and the list do not agree, and how the user changes both.

### 11.3 Shot record format

For alternatives 1 and 2. The record of the option `multi` is in section 11.7.

- **No new field and no new format version.** `flash_us` of each frame gives the time of each flash, and the analysis uses these times. The `settings` object of the controller record contains each setting, thus also `flash_offsets_us`.
- A reader must not calculate flash times from `flash_period_us` when `flash_offsets_us` is not empty. The record format does not have this sentence; it is an interface note for the firmware task (summary, section 7.3).
- Section 5.7 says that more frames "cannot show the ball again". This is true for a fast ball only. The record format is not changed by this study. The option of section 10.1 uses a second frame for this reason.

### 11.4 App and analysis

- **The exposure rule of issue #222** (`flopshot.core.exposure`) uses the count and the period (alternatives 1 and 2; for the option `multi`, section 11.7). With `opt2-mix8` it would set 12 462 µs, thus the step 2^-6 s (15 625 µs), and the camera would lose the flashes at 22 600 µs and 30 250 µs (the flash at 15 000 µs ends at 15 212 µs, inside the exposure). The rule must be `flash_delay_us` + the last offset + `flash_width_us`. This is necessary before the first use of the pattern. The documents that give the formula for equal intervals also change: controller link 9.5, [hardware interface](hardware-interface.md) and [capture app design](capture-app-design.md).
- The app shows and sends `flash_offsets_us`.
- The analysis reads the pattern without a change. These changes of the analysis give more passes with each pattern (section 8); they are not a part of V7-T2:
  - a ball image that the edge of the frame cuts (the class of issue #100);
  - the direction limit of 45° of the associate step for steep chips;
  - the status rule of the HLA uncertainty (issue #232, open item 21);
  - the reason `launch-at-flash` when the other solutions agree (start from the microphone);
  - the velocity at the launch when no flash shows the ball at rest (start from the microphone);
  - 2 ball images in each camera with different intervals (fast drivers, section 9.2; alternative 2).
- The option of section 10.1 also needs the three analysis changes of section 9.5 (the frames of a shot together, the images at the edge of a later frame, the launch window from frame 0). Without them it is not usable.

### 11.5 The parts of issue #42

| Part of issue #42 | `multi-1x4` (section 10.1) | Alternative 2 (`opt2-mix8` for each shot, `flash_offsets_us`) | Alternative 1 (option 1 with `flash_offsets_us`) | Option 3 (not kept) |
| --- | --- | --- | --- | --- |
| Setting `flash_offsets_us` | A possible form for the different flashes of each frame (section 11.7) | **Necessary** | **Necessary**: each step of the table and the fallback `opt2-mix8` | Not necessary for `opt3-always`; necessary for the hybrid with the fallback `opt2-mix8` |
| Settings `frames` and `frame_period_us` | **Necessary**: `frames` 2, `frame_period_us` 16 000 (an assumption) | Not necessary | Not necessary | Necessary |
| Different flashes in each frame | **Necessary** (frame 0: 8 × 1750 µs; frame 1: 4 × 4000 µs). Not defined in controller link 7.7 | Not necessary | Not necessary | Not necessary (the same flashes in each frame) |
| Record fields `camera_trigger_us` and `frame_flash_us` | Two values for each shot | They exist; one value for each shot, no change | No change | Two values for each shot |
| The strobe rules for all the flashes of one shot | Necessary for two frames (12 flashes) | Necessary for a list of offsets | The same | Necessary for two frames |
| The exposure calculation of the safety document again | Necessary: 12 flashes are above the 8 of safety 2.4; the CAUTION of controller link 7.7 for more than one frame; the change of the safety document (statement 2 of the owner) | Necessary by issue #42 before the first use; the owner decides (section 13). The result is probably the value of 8 × 1750 µs (section 9.1) | The same for each step and for the fallback | Necessary: the CAUTION of controller link 7.7 for more than one frame |
| The measurement of the minimum time between two camera triggers | **Necessary first** | Not necessary | Not necessary | Necessary first |
| A club speed in the firmware before the first flash | Not necessary | Not necessary | **Necessary** | Necessary for the hybrid |
| Analysis changes | **Necessary**: the three changes of section 9.5 | Useful: 2 ball images with different intervals (section 9.2) | Not necessary for the numbers of the study | The association of the frames together (section 7) |
| The first goal of issue #42: the club and the ball in different frames, with the radar 10 ms to 15 ms before the impact | Not a part of this study. It stays open. | The same | The same | The same |

### 11.6 The first step: 7 × 4400 µs for chips, with no change of the firmware (withdrawn)

**Withdrawn.** This was the first step of the recommendation after the review. It needs a setting for chips that the player or the app selects before the shot. The owner does not accept a manual mode (statement 1, section 13.1). The text stays as a record. The same settings can still be used for a test on the board (ambient light at 2^-5 s, the trigger of a slow swing), not as a product mode.

- **Firmware: no change.** The settings `flash_count` 7 and `flash_period_us` 4400 exist. The fix agent of the review verified the allowed ranges in the [controller link](controller-link.md), section 9.5: `flash_count` 1 to 16, `flash_period_us` 401 to 100 000 µs. The pattern also obeys the strobe rules of version 1 (7 flashes of 16 or fewer, 26.4 ms from the first flash to the last flash, 4388 µs from the end of one flash to the start of the next with flashes of 12 µs).
- **App: no change for the exposure.** The exposure rule of the app (`flopshot.core.exposure`) is `flash_delay_us` + (`flash_count` − 1) × `flash_period_us` + `flash_width_us`: correct for equal patterns. It gives 26 612 µs, thus the step 2^-5 s (31 250 µs).
- **A setting for chips.** The player or the app sets the pattern before the shot, and sets the pattern of today again for full swings. How the app shows this (a mode, a profile of settings) is not defined by the study.
- **Safety.** 7 flashes, 4400 µs apart, is an equal pattern in the range of safety 2.4. The script `eye_safety_shot_pattern.py 7 4400` calculates it (reviewer B ran it: the values are equal to or better than those of 8 × 1750 µs). Issue #42 asks for the calculation before the first use of a new pattern; the owner decides (section 13).
- **Radar.** The radar detector ignores the radar data from the first flash to 1.5 ms after the end of the last flash: approximately 28 ms with this pattern (today approximately 14 ms).
- **What the first step measures.** The ambient light at 2^-5 s on real frames, and whether the radar or the microphone triggers on a slow swing. The study cannot show these.

### 11.7 What the option `multi` needs (`multi-1x4`)

**No option is selected.** The parts in the sequence of the work:

1. **Measure the minimum time between two camera triggers on the board first.** The frame period 16 000 µs of the study is an assumption. If the exposure and the readout cannot overlap, the minimum is approximately 24 ms (section 7). If the real time is much longer, a ball of 10 m/s or more can have left the view before frame 1, and the numbers of section 9.5 do not apply. The measurement is necessary before the other work.
2. **The three analysis changes** of section 9.5: associate the frames of a shot together; do not count one or two images at the edge of a later frame as evidence against the flash numbers; take the launch window from frame 0. A new task. Then measure the strict pass again on the sets of the study (also the irons and the wedges at 0.7 m, and the chips with another seed). The loose pass 87 / 91 is the upper estimate.
3. **From issue #42, the settings `frames` and `frame_period_us`** (controller link 7.7): `frames` 2, `frame_period_us` 16 000 or the measured minimum. Both are in the ranges of 7.7 (1 to 4; 5000 µs to 100 000 µs).
4. **Different flashes in each frame.** Controller link 7.7 gives each camera trigger the same `flash_count` and `flash_period_us`. The option needs 8 flashes 1750 µs apart in frame 0 and 4 flashes 4000 µs apart in frame 1. Possible forms: a count and an interval for each frame, or one list `flash_offsets_us` for the whole shot that the firmware divides into the frames by the frame period. Not defined yet, for issue #99.
5. **The strobe rules for all the flashes of a shot together.** 12 flashes are above the 8 flashes of safety 2.4 and inside the firmware limit of 16 flashes for each sequence. The time from the first flash to the last flash is 28 000 µs (limit 500 ms). This changes the code that applies the strobe rules: its own task, with the tests of the strobe rules for more than one frame.
6. **The eye-safety calculation for the pattern, and the change of the safety document** (statement 2 of the owner). The CAUTION of controller link 7.7 asks for the calculation before the first use of more than one frame. The script cannot calculate different intervals; 16 × 1750 µs is an upper limit that the build agent calculated (section 9.5). The change of the safety document and of its limits is its own task (section 13.2).
7. **The app.** The frame matching of more than one camera trigger (`flopshot.core.shots`, `fill_slots`: with two triggers 16 ms apart, the first frame goes to the second slot; section 12). The exposure rule of issue #222 for each frame, and the check that each exposure ends before the next camera trigger. For `multi-1x4` each frame needs 2^-6 s (12 462 µs and 12 212 µs), the step of today.
8. **The simulated controller** (`flopshot.sim`) with more than one camera trigger and different flashes in each frame, for the tests of the app.
9. **Radar and microphone.** The radar detector ignores the radar data from the first flash to 1.5 ms after the end of the last flash: approximately 30 ms with this pattern (today approximately 14 ms). The blanking of the microphone uses the flash times of both frames.

The shot record format already has more than one frame (shot record format, sections 5.4 and 5.7): a list `frames` for each camera with `trigger_us` and `flash_us` of each frame, and the fields `camera_trigger_us` and `frame_flash_us` of the controller `shot` record (controller link 7.7). The option needs no new field and no new format version.

## 12. How the numbers were made, and what is not done

- **The numbers of the agents.** Each build agent made its tables with 2 processes while two other agents used the same computer (4 cores, load average 12 to 27). The pass numbers do not depend on the load. No number of this document is a time.
- **The numbers of the main session.** The main session measured the tables of the three options again on the joined branch, on the computer with no other work: each row of `opt1/`, `opt2/` and `opt3/` (66 runs of 100 chips and 56 control runs of 10 shots). The images of the main variants (`opt2-mix8`, `opt1-t3x4`, `opt3-always-p16`, `opt3-hybrid-p16` and `opt3-oneframe-8x4000`) were made new. The other variants used the images of the agents and only the analysis ran again. Result: the files `summary.csv` and `shots.csv` of the three options are the same as the files of the agents, byte for byte. The reference tables (`reference/`) were not measured again. The files `variants.csv` of option 1 and of option 3 changed in the join step: the fallback `fixed-unequal` is now the pattern `opt2-mix8`, thus the longest pattern of `opt1-t3` and of `opt3-hybrid-p16` is 30 462 µs. The tables of sections 9.2 and 9.3 (`join/`, with `join-4400x7`) and of section 9.4 (`heldout/`) are runs of the main session. Reviewer A measured some of these numbers again with its own scratch runs and got the same result: the start `mic` of 7 × 4400 µs at 0.5 m (27) and the three patterns today, `opt2-mix8` and `opt1-fix-4400x7` on the chips with the seed 72102.
- **The numbers of the reviewers only** (not measured again by the main session): the step counts of a biased radar speed (section 5, reviewer A), the paired sign tests (section 7, reviewer A), the 11 chips that only one of `opt2-mix8` and 7 × 4400 µs passes (section 9.3, reviewer A), and the script runs of reviewer B (section 9.1).
- **The counts of the fix agent of the review** from the files `shots.csv` (no new run): the classes of section 7 (the oneframe row), the cost by ball speed of section 9.2, the reasons with the start `mic` and the driver failures of section 9.3, the band size of section 9.4.
- **The numbers of the option `multi`** (section 9.5). Its build agent made the tables with 3 processes while other processes used the computer (load average 9 to 16; report of the option, section 9). The main session calculated the tables again from `multi/shots.csv`: they agree with `multi/summary.csv`. The main session then measured `multi-2x4` again with new images on the computer with no other work: all 12 rows (chips with the starts `radar`, `mic` and `mic-late`; `full-wedges`, `full-irons` and `full-driver`; 0.5 m and 0.7 m) are identical to the rows of the agent. The other variants of the option were not measured again. **The option `multi` had no review by a new agent**: the one round of review of the study was before the option was made. The counts of section 9.5 that have the remark "for this version of the document" were made from the files `shots.csv` when this version was written (no new run).
- **Not done:**
  - A real radar signal, a real frame and ambient light. All numbers are from synthetic images.
  - A spin measurement on images. The spin numbers are a calculation of the turn.
  - Option 1 with a start from the microphone and a table (not possible: no speed), and the hybrid with the microphone starts.
  - A search for a pattern with different intervals and more than 8 flashes. `opt2-mix10` was made by hand.
  - The full benchmark of the full swings with the selected pattern: issue #289, at the end of Vision 7.
  - The firmware, the simulated controller, the app and the analysis are not changed.
  - The three analysis changes of the option `multi` (section 9.5). The strict pass of the option after these changes is not known.
- **An idea of the owner that the study did not examine:** the cameras in the stream mode at 120 frames each second with a continuous strobe, with no trigger. The facts that the study knows:
  - At 120 frames each second the frames are 8.3 ms apart. With one flash for each frame, a ball moves 42 mm at 5 m/s and 580 mm at 70 m/s from one frame to the next. Thus a fast ball still needs several flashes in one exposure.
  - A continuous strobe with the interval of today (1750 µs) gives approximately 570 flashes each second. This needs a new eye-safety calculation and a change of the strobe rules of the firmware (16 flashes and 500 ms for each sequence).
  - How a stream frame is tied to the flash times of the controller is not known. The analysis needs the time of each flash in each frame (`flash_us`, shot record format, section 5.4).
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

## 13. Statements and decisions of the owner

### 13.1 Statements of the owner during the study

The owner gave these statements on 16 December 2026, after the review of the study. They are statements of the owner, not proposals of the study:

1. **A manual mode is not acceptable.** The system cannot know the next shot, thus the player must not select a pattern for chips. Consequence for the study: the earlier recommendation "7 × 4400 µs as a setting for chips" (sections 10 and 11.6) is withdrawn. Its numbers stay in the study as a comparison.
2. **The eye-safety requirements will be relaxed.** Physical controls will make sure that no eye is nearer than 100 mm to the IR strobe. Consequence for the study: more than 8 flashes for each shot were permitted in the option `multi` (section 9.5). The [safety document](../../docs/safety.md) is not changed by this study: the change of the safety document and of its limits is its own task (section 13.2). The firmware limit of 16 flashes for each sequence still applies.
3. **The right flash sequence for drivers and irons in each shot.** The owner wants it in each shot, and asked if more frames after it, captured for each shot, help the wedges and the chips. The option `multi` measured this (section 9.5).

### 13.2 Open decisions for the owner

**No option is selected.** The milestone waits for data from the board (section 13.3).

1. **The option.** The option of section 10.1 (the pattern of today in frame 0 and one later frame for each shot, `multi-1x4`, with three analysis changes), or alternative 1 (section 10.2: the firmware selects the flash offsets from the radar speed), or alternative 2 (section 10.3: `opt2-mix8` for each shot).
2. **The three analysis changes as a new task before the option `multi` is useful** (section 9.5): the frames of a shot together, the images at the edge of a later frame, the launch window from frame 0. Without them the option gives 39 / 34 strict chips and the irons at 0.7 m get worse (49 → 39). The upper estimate with them is the loose pass 87 / 91; the strict pass is not known.
3. **The measurement of the minimum time between two camera triggers first**, on the board, before the work on the firmware for more than one frame (section 11.7). The frame period 16 000 µs is an assumption.
4. **The change of the safety document as its own task** (statement 2), with the eye-safety calculation for the selected pattern. The option `multi-1x4` has 12 flashes for each shot; the build agent of the option `multi` calculated 16 × 1750 µs as an upper limit (section 9.5). For alternative 2, the earlier question stays: skip the calculation for `opt2-mix8` because it is in the range of safety 2.4 (8 × 1750 µs is a more severe bound, section 9.1), or run it.
5. **The firmware limit of 16 flashes for each sequence.** `multi-1x4` (12 flashes) and `multi-2x4` (16) obey it; `multi-3x4` (20) does not. Keep the limit, or change it in the task of the strobe rules.
6. **The change of the strobe code** (for more than one frame with different flashes, or for `flash_offsets_us`) as its own task (sections 11.1 and 11.7), because it changes the code that applies the strobe rules.
7. **The exposure.** The option `multi` keeps 2^-6 s for each frame (the sum 2 times the ambient light of today). Alternative 2 needs 2^-5 s, alternative 1 2^-4 s (or 2^-5 s without the step of 8500 µs). Accept it, or first examine the ambient light on real frames (open item 12 of the vision design).
8. **For alternative 1**: record real slow swings with the radar before the work on a speed estimate in the firmware. This can be a new issue of Vision 7 or later.
9. **The target of issue #101.** No pattern gives 95 of 100 chips with the analysis of today. 95 of 100 needs the analysis changes of section 11.4, and for the option `multi` also those of section 9.5. The owner can keep the target and add these changes to Vision 7, or change the target for the chips below 9 m/s.

### 13.3 Decision of the owner about the milestone (16 December 2026)

The milestone "Vision 7: chips" is probably not achievable until there is data from the board on:

1. the radar signal and the speed of real slow swings: does the radar trigger, and how large and how biased is the error of the speed (option 1, the hybrid, and the start model of each option; sections 5 and 8);
2. the minimum time between two camera triggers (option 3, the hybrid and the option `multi`; section 7).

The issues of the milestone (#98, #99, #100, #101, #286, #289) have the label `needs-board`. No option is selected. The research stays as this study, its data and its tooling, with [Vision 7 (chips): research and findings](v7-research-and-findings.md) as the summary. The specification documents are not changed.
