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
| [vision-flash-pattern-study/comparison.md](vision-flash-pattern-study/comparison.md) | All the numbers of the options in five tables. A command makes this file from the tables of the options. |
| `vision-flash-pattern-study/reference/`, `opt1/`, `opt2/`, `opt3/` | For each option: `variants.csv`, `shots.csv` (one row for each shot), `summary.csv` and `report.md` (the report of the build agent of the option, with the causes of the failures) |
| `vision-flash-pattern-study/join/` | A run of the main session: one pattern of option 2 on 50 shots of each of three full-swing sets (section 9.2) |
| `software/host/src/flopshot/synth/study/flashpattern/` | The code. `python -m flopshot.synth.study.flashpattern <option> --work <folder>` makes the tables of one option again. |

Who made the numbers: one build agent made the tables of each option, while the other agents used the same computer. The main session then made all the tables again on the computer without other load (section 12). A number of this document without a remark is in `comparison.md`.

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
| 1. Period from the radar speed | `opt1-t3x4`: below 12 m/s 8 × 8500 µs, below 25 m/s 7 × 4400 µs, else today | 88 / 87 | 5.2 / 5.2 m/s | 2^-4 s (4) | A club speed before the first flash (does not exist), a table, a fallback |
| 1, shorter exposure | `opt1-t3`: below 12 m/s 5 × 7500 µs | 84 / 75 | 5.2 / 8.4 m/s | 2^-5 s (2) | The same |
| 2. Different intervals | `opt2-mix8`: flashes at 0, 1750, 4300, 6800, 9750, 15 000, 22 600, 30 250 µs | 72 / 75 | 8.0 / 8.4 m/s | 2^-5 s (2) | `flash_offsets_us` (issue #42) |
| 3. Two frames | `opt3-always-p16`: 2 frames of 4 flashes 4000 µs apart, 16 000 µs from frame to frame | 65 / 67 | 7.7 / 9.9 m/s | 2 × 2^-6 s (2) | `frames`, `frame_period_us` (issue #42), a second camera trigger |
| 3, hybrid of the owner | `opt3-hybrid-p16`: two frames below 24 m/s club speed, else today | 69 / 71 | 7.7 / 9.9 m/s | 2 × 2^-6 s (2 for slow, 1 for fast) | The parts of option 3 and the club speed of option 1 |

- No option gives 95 of 100 chips. The best is 88 / 87. Approximately 10 of the 100 chips fail with each pattern: they are steep chips (VLA 38° to 45°) that leave the top of the view, and status rules of the analysis (section 8).
- Option 1 is the best in the numbers, if the firmware knows the club speed. This speed does not exist in the firmware at this time, and the study did not have a real radar signal of a slow swing.
- Option 2 needs no radar speed. It gives approximately two times to three times the passes of today, with one setting of issue #42.
- Option 2 as the only pattern has a cost for fast balls at 0.5 m: 32 of 50 drivers pass strict against 50 of 50 with the pattern of today (the values are correct, the status is `estimated`). The wedges get better: 50 of 50 against 41 of 50 (section 9.2).
- Option 3 is not better than one long exposure with the same flash times (70 / 73), and it is possibly not possible with the cameras (section 7).

**Recommendation (proposal): option 2 now, with the pattern `opt2-mix8`; option 1 later as an addition, with `opt2-mix8` as its fallback.** Section 10 gives the reasons and the conditions.

## 3. Method

The contract gives the full definition. In short:

- **Shots.** The set `chips`, 100 shots, one in each equal part of 5 m/s to 33 m/s, VLA 15° to 45°, spin 100 rpm to 220 rpm for each m/s. Control: the first 10 shots of `full-wedges` and of `full-driver`. The unit is the profile `measured` (the unit of the owner with its lens distortion), at 0.5 m and at 0.7 m.
- **Analysis.** Analysis 0.7.2 with detector 1.6.1, without a change. A pattern that needs a change of the analysis shows this as failures; the reports give the causes.
- **Strict pass** (owner rule of 12 December 2026): a result from two cameras, the errors of the ball speed (1 %), the VLA (0.5°) and the HLA (0.5°) inside the targets of Vision 4, and the three values with the status `measured`. **Loose pass**: the three errors inside the targets.
- **Start `radar`.** The first flash is 1850 µs to 3400 µs before the impact (as the profile `measured`). Thus the first one or two flashes show the ball at rest.
- **Start `mic`** and **`mic-late`.** The first flash is 3200 µs or 8000 µs after the impact. These two values are assumptions: no document gives the delay from the sound to the first flash. No flash shows the ball at rest.
- **Radar speed.** The firmware knows the club speed before the impact, not the ball speed. The cases: `exact`, `err10` and `err20` (an error with a standard deviation of 10 % or 20 %, the same for each variant), and `absent` (no speed: the fallback pattern).
- **The lowest speed.** The owner selected the rule "the lowest speed S for which 95 % of the shots at S or faster pass". No option gives 95 % for all the fast shots, thus this number is 32.9 m/s (the fastest shot) for each option and does not compare them. Use the bands of ball speed (`comparison.md`, table 2) and the slowest chip that passes.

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

- An error of the radar speed of 10 % changes nothing. An error of 20 % removes 1 to 3 chips. The steps are wide, thus the table is not sensitive to the speed.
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

One fixed pattern for each shot. The intervals increase from the first flash to the last flash. A fast ball gives separate images in the short intervals at the start. A slow ball gives separate images in the long intervals at the end. The firmware needs no radar speed.

| Variant | Flashes at (µs) | Strict, `radar` | `mic` | `mic-late` |
| --- | --- | --- | --- | --- |
| `opt2-geo8` | 0, 2000, 4500, 7650, 11 600, 16 550, 22 750, 30 500 | 21 / 56 | - | - |
| `opt2-geo10` | 10 flashes, the last at 60 000 | 27 / 45 | - | - |
| `opt2-mix8` | 0, 1750, 4300, 6800, 9750, 15 000, 22 600, 30 250 | 72 / 75 | 55 / 48 | 51 / 57 |
| `opt2-mix10` | `opt2-mix8` and flashes at 39 000 and 60 000 | 67 / 60 | 46 / 28 | 46 / 43 |

- **A geometric series of intervals is a fault.** With intervals that increase by a constant ratio (`geo8`, `geo10`), a shift of the flash numbers by one fits the images exactly, with a different speed. The analysis then finds a second solution that does not agree, and the values get the status `estimated`. `opt2-mix8` has ratios of consecutive intervals that are all different. This removes the fault (66 shots with this cause become 5).
- **Controller link 7.7 says that different intervals "show the sequence of the images".** This is true only with 3 or more ball images and with intervals that are not a geometric series.
- 10 flashes are not better than 8 with the analysis of today: the search limits of the associate step stop the search. `opt2-mix10` is also outside the range of safety 2.4.
- `opt2-mix8` has the best numbers of all the patterns with a start from the microphone.
- Control sets: wedges 10 / 10. Drivers 8 / 10 at 0.5 m and 10 / 10 at 0.7 m. The 2 drivers have correct values (loose pass 10 / 10) but the status `estimated`: with only 2 images in each camera, different intervals do not confirm the flash numbers. Section 9.2 examines this on more shots.

## 7. Option 3: two frames for each shot, and the hybrid

A second camera trigger gives a second exposure. The study made the two-frame record from two rendered sessions (a prototype). The analysis already reads more than one frame: it detects and associates each frame alone, and the fit uses all the positions with their flash times.

| Variant | Strict, `radar` | Loose | `mic` | `mic-late` |
| --- | --- | --- | --- | --- |
| `opt3-always-p16` (2 × 4 flashes 4000 µs apart, frame period 16 000 µs) | 65 / 67 | 91 / 95 | 18 / 23 | 50 / 54 |
| `opt3-always-p20` (frame period 20 000 µs) | 64 / 54 | 94 / 93 | - | - |
| `opt3-hybrid-p16`, `exact` / `err10` / `err20` | 69 / 71, 69 / 70, 66 / 70 | 91 / 95 | - | - |
| Control: the same 8 flash times in one frame (`opt3-oneframe-8x4000`) | 70 / 73 | 86 / 78 | - | - |

- **The second camera trigger does not help.** One exposure with the same 8 flash times gives 70 / 73. Two frames are better only for the chips of 5 m/s to 9 m/s at 0.5 m (27 % against 0 %) and for the loose pass.
- With two frames, a frame with only one ball image makes the values `estimated`, because each frame is associated alone. The analysis needs an association of the frames together to use two frames well.
- **The time between two camera triggers is not known.** The documents give "approximately 8 ms to 10 ms" for the minimum time between two frames. If the exposure (15.6 ms) and the readout (8.3 ms at 120 frames per second) cannot overlap, the minimum is approximately 24 ms, and the two frame periods of this study are not possible. Nobody measured this.
- The limit of the hybrid (24 m/s) was selected on the same shots that measure it. The hybrid numbers are possibly a little optimistic.
- The total exposure is two times the exposure of today, the same as one exposure of 2^-5 s.

## 8. Why chips fail with each pattern

The reports of the options give the proof for each class. These classes are not caused by the flash pattern, and they limit each option to approximately 90 of 100:

| Class | Where | Shots (best variant of option 1) |
| --- | --- | --- |
| A ball image that the edge of the frame cuts is not explained by the path (`unused-on-path`). The values are inside the targets in 10 of 11 shots. | Analysis (associate step; the class of issue #100) | 11 |
| The ball is not found in one camera: steep chips with 3 or 4 separate images in each camera | Images at the limit, and the direction limit of 45° of the associate step | 8 |
| Only the HLA is `estimated`: the HLA uncertainty is above 0.25°, with a true error of 0.01° to 0.09° | The status rule (open item 21 of the vision design, issue #232) | 5 |

24 of the 25 chips that fail with `opt1-t3x4` have a VLA of 38° to 45°. Issue #101 (the benchmark result for chips) cannot reach 95 of 100 with a change of the flash pattern only.

With a start from the microphone (no ball at rest in the frame), two more classes apply to each option:

- The reason `launch-at-flash` makes the values `estimated`, also when the other solutions agree. An experiment of the build agent of option 2 (not in the tables): with a rule that accepts solutions that agree, `opt2-mix8` with the start `mic` changes from 55 / 48 to 75 / 71.
- Without a ball at rest, the fit gives the velocity at the first ball image and not at the launch. For a slow chip, gravity changes the direction and the speed in that time (for example −2.4 % of the speed at 6 m/s, 23 ms after the launch). These shots have the status `measured` with an error outside the targets.

## 9. Comparison

### 9.1 The six subjects of the task

| Subject | Today | Option 1 (`opt1-t3x4`) | Option 2 (`opt2-mix8`) | Option 3 (`opt3-always-p16`) |
| --- | --- | --- | --- | --- |
| Chips that obey the targets of Vision 4, strict (loose) | 38 / 23 (76 / 55) | 88 / 87 (95 / 96) | 72 / 75 (93 / 89) | 65 / 67 (91 / 95) |
| Slowest chip that passes | 17.5 / 25.6 m/s | 5.2 / 5.2 m/s | 8.0 / 8.4 m/s | 7.7 / 9.9 m/s |
| Strict pass, chips of 5 m/s to 9 m/s | 0 % / 0 % | 87 % / 87 % | 27 % / 13 % | 27 % / 0 % |
| Strict pass, chips of 9 m/s to 13 m/s | 0 % / 0 % | 71 % / 71 % | 50 % / 64 % | 64 % / 50 % |
| Spin: chips with more than one half turn between two flashes | None (largest turn 68°) | None with the radar speed (largest 134°; 160° with `err20`). With the slowest step as the fallback: 41 % | None in the shortest usable interval (largest 145°). 28 % in one of the long intervals. | None with 4000 µs (largest 156°). With a frame period of 20 000 µs: 34 % across the frames |
| Spin: full wedges (10 shots) with more than one half turn in the shortest interval | 0 | 4 (with `opt1-t4`: 1; 3 with `err20`) | 0 | 9 (hybrid: 4) |
| The trigger problem of a slow swing | No change | Needs a trigger from the radar and a speed, 2 ms or more before the impact. Without the speed: the fallback. With a start from the microphone the table cannot apply. | No radar speed necessary. The best numbers with a start from the microphone: 55 / 48 and 51 / 57 | `mic` 18 / 23, `mic-late` 50 / 54. The second frame helps a late start. |
| Camera exposure for the longest pattern (issue #222) | 12 462 µs: step 2^-6 s | 59 712 µs: step 2^-4 s, for each shot (4 times the ambient light). `opt1-t3`: 30 212 µs, step 2^-5 s | 30 462 µs: step 2^-5 s (2 times the ambient light) | 12 212 µs for each of two frames: 2 × 2^-6 s (2 times the ambient light) |
| Strobe limits of safety 2.4 | In the range | In the range: each step has 8 flashes or fewer, 1750 µs or more apart | In the range: 8 flashes, 1750 µs or more apart. `opt2-mix10` is not. | In the range, if the rules count the 8 flashes of the two frames together |

Remarks:

- **Spin.** The study calculated the turn of the ball from the truth of the set. It did not measure spin on images. A long interval with more than one half turn is not a loss when a shorter interval of the same shot gives the direction of the turn: the build agent of option 2 calculated that a spin estimate of 10 % from the short pair resolves the turns of the long pairs. The spin step of the analysis (Vision 8) must then use the pairs in this sequence.
- **The trigger problem.** The study has numbers for a start from the microphone. It has no number for "no trigger": if the radar and the microphone do not start the shot, no pattern helps. Whether the radar detector of the firmware triggers on a slow swing needs a recorded signal of a real slow swing.
- **Exposure.** The app sets the exposure before the shot, thus the longest pattern that the firmware can select sets the exposure for each shot. The synthetic images have no ambient light. The cost of 2 times or 4 times the ambient light is not in the numbers (open item 12 of the vision design).
- **Strobe.** All the recommended patterns are in the range of safety 2.4 (8 flashes or fewer, 1500 µs or more apart), thus no new exposure calculation is necessary. The patterns are longer than the patterns of the calculation (30 ms and 60 ms against 12 ms): the same flashes in a longer time give less radiation in each time interval and more time for the capacitor bank. The build agents ran the script `eye_safety_shot_pattern.py` for information: `8 4000` gives 1.52 % (retina, one flash of 12 µs at 100 mm); the bound `10 1750` for `opt2-mix10` gives 3.52 % with the pulse correction and 9.48 % for the cornea with 10 shots each second. The script cannot calculate a pattern with different intervals.

### 9.2 The pattern `opt2-mix8` on full swings (run of the main session)

The agents measured the full swings on 10 shots only. The main session measured the pattern of today and `opt2-mix8` on the first 50 shots of three sets, with a start from the radar (command `join`, tables in `vision-flash-pattern-study/join/`). Strict pass (loose pass) of 50 shots:

| Set | Ball speed | Today, 0.5 m | `opt2-mix8`, 0.5 m | Today, 0.7 m | `opt2-mix8`, 0.7 m |
| --- | --- | --- | --- | --- | --- |
| `full-wedges` | 17.6 to 47 m/s | 41 (50) | 50 (50) | 40 (48) | 48 (50) |
| `full-irons` | 26 to 65 m/s | 49 (50) | 46 (50) | 49 (50) | 49 (50) |
| `full-driver` | 39 to 75 m/s | 50 (50) | **32 (50)** | 50 (50) | 47 (50) |
| Sum of 150 | | 140 (150) | 128 (150) | 139 (148) | 144 (150) |

- **`opt2-mix8` is better for the wedges** (50 and 48 against 41 and 40). The failures of the pattern of today are the slow wedges (17.6 m/s to 24 m/s at 0.7 m).
- **`opt2-mix8` loses fast balls at 0.5 m.** All 22 failures at 0.5 m (18 drivers and 4 irons) are balls of 62 m/s or faster. Such a ball is in the view for only two flashes. With different intervals, two images fit more than one pair of flash numbers (reason `rival`), and the analysis gives the status `estimated`. The values are correct: the largest errors of these 22 shots are 0.03 % of ball speed, 0.006° of VLA and 0.059° of HLA. The pattern of today has the same two images, but its intervals are equal and the analysis accepts the adjacent pair.
- At 0.7 m the view is larger and the loss is small (3 drivers, 71.8 m/s to 75.3 m/s: the HLA has the status `estimated`, with correct values).
- No full swing turns more than one half turn in the shortest interval. In the longest interval (7650 µs) each wedge and 98 % of the irons turn more than one half turn. A spin measurement must use the short intervals at the start of the pattern.

Thus `opt2-mix8` as the only pattern for each shot has a cost: at 0.5 m approximately one third of the drivers gets the status `estimated` in place of `measured`. Three methods can remove this cost. The study did not measure them:

1. The pattern of today stays the default, and `opt2-mix8` is a setting for chips (the alternative of section 10).
2. A club speed from the radar selects the pattern of today for a fast swing (the table of option 1 with two steps). A fast swing gives a strong radar signal, thus this step is the easy part of option 1.
3. An analysis change: with two images and a start from the radar, the first flash is before the impact, thus the first image is one of the first flashes. This can remove the rival pair. This is a change of `overlap.py`, which this task did not change.

## 10. Recommendation (proposal)

**Proposal. The owner has not decided.**

1. **Select option 2 with the pattern `opt2-mix8` as the flash pattern for slow shots** (task V7-T2, issue #99).
   - It gives 72 / 75 strict passes of 100 chips against 38 / 23, and 93 / 89 loose passes against 76 / 55.
   - It does not need a radar speed. Thus it does not depend on the part of option 1 that does not exist and that the study cannot verify.
   - It is the best pattern with a start from the microphone, which is the probable start of a slow swing.
   - It stays in the range of safety 2.4 and needs one step more of exposure, not two.
   - From issue #42 it needs only `flash_offsets_us`.
2. **Keep option 1 as a later addition, not as a part of V7-T2.** When the firmware has a club speed before the impact, a table can select a longer equal pattern for the slowest chips (88 / 87). The fallback of that table is `opt2-mix8`, not the slowest step. Before this work, record the radar signal of real slow swings: the decision needs the trigger rate and the speed error of real signals.
3. **Do not select option 3 and its hybrid.** Two frames give less than one long exposure with the same flashes, the time between two camera triggers is not known, and the firmware, the app and the simulated controller need the most changes.

Conditions and costs of the recommendation:

- The exposure of each shot becomes 2^-5 s (31.25 ms), 2 times the ambient light of today. The study cannot show the effect. Examine it on real frames with the cap of the lens (open item 12 of the vision design).
- **`opt2-mix8` for each shot costs fast balls at 0.5 m**: 32 of 50 drivers pass strict against 50 of 50 (all 50 pass loose), section 9.2. At 0.7 m the numbers are 47 against 50. The wedges get better (50 against 41). The owner decides if `opt2-mix8` is the default pattern or a setting for chips (decision 2 of section 13).
- The chips below 9 m/s stay weak (27 % / 13 %). Only the slow step of option 1 measures them (87 %).
- No option gives 95 of 100. The target of issue #101 also needs the analysis changes of section 11.4.

Alternatives for the owner:

- **Option 1 now** (the best numbers). It adds a real-time speed estimate to the firmware before the pattern can be tested, and the exposure is 2^-4 s for each shot.
- **`opt2-mix8` only as a mode for chips**, with the pattern of today as the default. The player or the app then selects the pattern before the shot. This keeps the full swings as today, but a chip in the default mode is not measured.

## 11. What the recommended option needs

### 11.1 Firmware (task V7-T2, issue #99)

- The setting `flash_offsets_us` (section 11.2).
- The strobe code uses the count and the period at this time. These functions need the list of offsets: the check of a sequence, the build of the sequence for the pulse generator, the duration of the sequence, and the blanking of the microphone (controller link, section 9.2: "the planned start of flash k is T + k x `flash_period_us`").
- **This changes the code that applies the strobe rules.** The safety rules of the repository do not permit a change of the strobe safety logic as a part of another task. It must be its own task, with the tests of the strobe rules for a list of offsets.
- The simulated controller needs the same setting, for the tests.
- The default pattern: an owner decision (section 13).

### 11.2 Controller link, section 7.7

`flash_offsets_us` becomes a real setting. Proposed rules (the text is in the controller link, marked as a proposal):

- A list of the start of each flash after the first flash, in microseconds. The first value is 0. The values increase. An empty list means equal intervals of `flash_period_us`.
- When the list is not empty, it must have `flash_count` values. Else the firmware refuses the command.
- The strobe rules apply to the list: 16 flashes or fewer, 400 µs or more from the end of one flash to the start of the next, 500 ms or less from the first flash to the last flash.
- The sentence "Different intervals show the sequence of the images" gets a condition: 3 or more ball images, and intervals that are not a geometric series.

### 11.3 Shot record format

- **No new field and no new format version.** `flash_us` of each frame gives the time of each flash, and the analysis uses these times. The `settings` object of the controller record contains each setting, thus also `flash_offsets_us`.
- A reader must not calculate flash times from `flash_period_us` when `flash_offsets_us` is not empty. The record format gets this sentence (marked as a proposal).
- Section 5.7 says that more frames "cannot show the ball again". This is true for a fast ball only. The proposal corrects the sentence; the recommendation does not use a second frame.

### 11.4 App and analysis

- **The exposure rule of issue #222** (`flopshot.core.exposure`) uses the count and the period. With `opt2-mix8` it would set 12 462 µs and the camera would lose the flashes at 15 000 µs, 22 600 µs and 30 250 µs. The rule must be `flash_delay_us` + the last offset + `flash_width_us`. This is necessary before the first use of the pattern.
- The app shows and sends `flash_offsets_us`.
- The analysis reads the pattern without a change. These changes of the analysis give more passes with each pattern (section 8); they are not a part of V7-T2:
  - a ball image that the edge of the frame cuts (the class of issue #100);
  - the direction limit of 45° of the associate step for steep chips;
  - the status rule of the HLA uncertainty (issue #232, open item 21);
  - the reason `launch-at-flash` when the other solutions agree (start from the microphone);
  - the velocity at the launch when no flash shows the ball at rest (start from the microphone);
  - 2 ball images in each camera with different intervals (fast drivers, section 9.2).

### 11.5 The parts of issue #42

| Part of issue #42 | Recommendation (option 2) | Option 1 later | Option 3 (not recommended) |
| --- | --- | --- | --- |
| Setting `flash_offsets_us` | **Necessary** | Necessary for the fallback | Not necessary |
| Settings `frames` and `frame_period_us` | Not necessary | Not necessary | Necessary |
| Record fields `camera_trigger_us` and `frame_flash_us` | They exist; one value for each shot, no change | No change | Two values for each shot |
| The strobe rules for all the flashes of one shot | Necessary for a list of offsets | The same | Necessary for two frames |
| The exposure calculation of the safety document again | Not necessary (in the range of 2.4) | Not necessary | Not necessary |
| The measurement of the minimum time between two camera triggers | Not necessary | Not necessary | Necessary first |

## 12. How the numbers were made, and what is not done

- **The numbers of the agents.** Each build agent made its tables with 2 processes while two other agents used the same computer (4 cores, load average 12 to 27). The pass numbers do not depend on the load. No number of this document is a time.
- **The numbers of the main session.** The main session measured the tables of the three options again on the joined branch, on the computer with no other work: each row of `opt1/`, `opt2/` and `opt3/` (66 runs of 100 chips and 56 control runs of 10 shots). The images of the main variants (`opt2-mix8`, `opt1-t3x4`, `opt3-always-p16`, `opt3-hybrid-p16` and `opt3-oneframe-8x4000`) were made new. The other variants used the images of the agents and only the analysis ran again. Result: the files `summary.csv` and `shots.csv` of the three options are the same as the files of the agents, byte for byte. The reference tables (`reference/`) were not measured again. The files `variants.csv` of option 1 and of option 3 changed in the join step: the fallback `fixed-unequal` is now the pattern `opt2-mix8`, thus the longest pattern of `opt1-t3` and of `opt3-hybrid-p16` is 30 462 µs. The tables of section 9.2 (`join/`) are a run of the main session only.
- **Not done:**
  - A real radar signal, a real frame and ambient light. All numbers are from synthetic images.
  - A spin measurement on images. The spin numbers are a calculation of the turn.
  - Option 1 with a start from the microphone and a table (not possible: no speed), and the hybrid with the microphone starts.
  - A search for a pattern with different intervals and more than 8 flashes. `opt2-mix10` was made by hand.
  - The full benchmark of the full swings with the selected pattern: issue #289, at the end of Vision 7.
  - The firmware, the simulated controller, the app and the analysis are not changed.

Faults that the study found outside its scope (no correction here):

| Fault | Where | Found by |
| --- | --- | --- |
| The exposure rule ignores `flash_offsets_us` (section 11.4) | `flopshot.core.exposure` | Build agent of option 2; the main session read the code |
| With two camera triggers 16 ms to 20 ms apart, the window of the first trigger ends at the second trigger, but a frame arrives 38 ms to 42 ms after its trigger. The first frame would go to the second slot. Read in the code, not tested: the simulated controller gives one trigger. | `flopshot.core.shots`, `fill_slots` | Build agent of option 3 |
| In the study sessions with the start `mic`, the record keeps `trigger: radar` and a camera trigger before the impact. Only the flash times move. A limit of the study code, not of the product. | `flashpattern/common.py` | Build agent of option 1 |
| Record 99 of the chips (VLA 44.6°) fails at 0.7 m with each pattern, with 5 separate images in each camera | Associate step, direction limit | Build agents of options 1 and 2 |

## 13. Decisions for the owner

1. **The option.** The recommendation is option 2 with `opt2-mix8` (section 10). The alternatives are in section 10.
2. **The default pattern of the firmware**, if option 2 is selected: `opt2-mix8` for each shot, or the pattern of today as the default with `opt2-mix8` as a setting for chips (section 9.2 gives the numbers for the full swings).
3. **The change of the strobe code for `flash_offsets_us`** as its own task (section 11.1), because it changes the code that applies the strobe rules.
4. **The exposure of 2^-5 s for each shot**: accept it for the first test, or first examine the ambient light on real frames.
5. **Option 1 later**: record real slow swings with the radar before the work on a speed estimate in the firmware. This can be a new issue of Vision 7 or later.
6. **The target of issue #101.** 95 of 100 chips needs the analysis changes of section 11.4. The owner can keep the target and add these changes to Vision 7, or change the target for the chips below 9 m/s.
