# Flash pattern study, option 2: different intervals between the flashes

Written by the build agent of option 2 (Claude Code), 16 December 2026, for issues #98 and #286. The contract is `../contract.md`. The code is `flopshot.synth.study.flashpattern.opt2` (`opt2.py`) and its tests `tests/test_flashpattern_opt2.py`. The tables of this folder come from the command:

    cd software/host
    uv run python -m flopshot.synth.study.flashpattern opt2 --work <folder out of the repository> --workers 2

Analysis 0.7.2, settings 0.8.0, detector classic 1.6.1 (all shots). Unit: profile `measured`, image scale 1.0. `common.py` is not changed.

Option 2: one frame for each shot, one fixed pattern for every shot, no radar speed (`uses_radar` False, radar case `none`), different intervals between the flashes (`flash_offsets_us` of issue #42).

**Recommended fallback `fixed-unequal` (contract section 3): `FIXED_UNEQUAL` = `opt2-mix8` = `0 1750 4300 6800 9750 15000 22600 30250`.** Its rows for `radar`, `mic` and `mic-late` are the numbers of the case `absent-fixed-unequal`.

## 1. The variants and why

| Variant | Pattern (us from the first flash) | Intervals (us) | Why |
| --- | --- | --- | --- |
| `opt2-geo8` | 0 2000 4500 7650 11600 16550 22750 30500 | 2000 2500 3150 3950 4950 6200 7750 (ratio 1.25) | First design: a geometric series, 8 flashes, in docs/safety.md 2.4, exposure step 2^-5 s. |
| `opt2-geo10` | 0 2000 4550 7850 12100 17550 24550 33550 45100 60000 | ratio 1.28 | The same with 10 flashes and a last flash at 60 ms, for the slowest chips. |
| `opt2-mix8` | 0 1750 4300 6800 9750 15000 22600 30250 | 1750 2550 2500 2950 5250 7600 7650 | Second design after the fault of the geometric series (section 3.1): the ratios of consecutive intervals are all different (1.46, 0.98, 1.18, 1.78, 1.45, 1.01). 8 flashes, in docs/safety.md 2.4, exposure step 2^-5 s. |
| `opt2-mix10` | 0 1750 4300 6800 9750 15000 22600 30250 39000 60000 | `opt2-mix8` + 8750 21000 | `opt2-mix8` with 2 more flashes for the slowest chips. 10 flashes, exposure step 2^-4 s. |

How the patterns were designed (calculation before the render, scripts in the work folder of the agent, not committed):

- For each shot of the chips set and of the first 10 shots of `full-wedges` and `full-driver`, at 0.5 m and 0.7 m: the ball image of each camera on a grid of 50 us after the impact, from the true flight of the generator (`flopshot.synth.shot`, the projection of the rig). A moving image counts as "separate" if it is fully inside the image and does not touch another ball image of the shot (also the image at rest).
- The view: the ball leaves the image of a camera 260 mm to 430 mm after the tee at 0.5 m (330 mm to 580 mm at 0.7 m). It is separate from the image at rest approximately 1.5 ball diameters / speed after the impact (9.9 ms at 5.2 m/s, 1.6 ms at 32 m/s, 0.7 ms at 74.5 m/s). Thus for each speed the useful time after the impact is a window of a ratio of approximately 1 to 6, from approximately 0.06 m / v to 0.3 m / v. Intervals that increase by a constant ratio give approximately the same number of separate images at each speed.
- The first flash comes 1850 us to 3400 us before the impact with the radar start (contract section 2). Thus the first two flashes (0 and 1750 us; or 0 and 2000 us) always give light to the ball at rest (2 flashes at rest for each shot, as today), and the third flash (4300 us) is always after the impact (900 us to 2450 us after it). `extra_delay_us` is 0: a delay helps the radar start but makes the microphone starts later.
- Calculated counts (shots with 2 or more separate images in each camera, chips, radar start, 0.5 m / 0.7 m): reference 28 / 28; `opt2-geo8` 92 / 92; `opt2-mix8` 96 / 96; `opt2-mix10` 99 / 99. Driver at 0.5 m: 10 of 10 with 2 or more for each pattern, but only 6 of 10 with 3 or more for `opt2-mix8` (the reference: 9 of 10).
- The second search (for `opt2-mix8`): the ratios of consecutive intervals from 1.0, 1.15, 1.3, 1.45, 1.6, 1.8, 2.0 in all orders, a first interval of 1500 us to 2500 us, the last flash at 23 000 us to 30 800 us. Filter: for each 3 consecutive flashes and each shift of 1 to 3 flash numbers, the RMS residual of a straight line (true position against the time of the shifted flash) is 2.5 % of the mean step or more. Score: the shots with 2 or more separate images in each camera and, in one camera, 3 or more separate images whose shifts all give 3 % or more, over the three timings and the control sets. `opt2-mix8` was the best of the 40 candidates that were scored (smallest shift residual 3.7 %).

## 2. The tables (section 6)

### 2.1 Chips, radar start, then the microphone starts

| variant | timing | distance_m | shots | strict_pass | strict_share | loose_share | lowest_speed_95_mps | slowest_pass_mps |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| opt2-geo8 | radar | 0.50 | 100 | 21 | 0.2100 | 0.9100 | - | 5.715 |
| opt2-geo8 | radar | 0.70 | 100 | 56 | 0.5600 | 0.9000 | - | 10.29 |
| opt2-geo10 | radar | 0.50 | 100 | 27 | 0.2700 | 0.9100 | - | 5.175 |
| opt2-geo10 | radar | 0.70 | 100 | 45 | 0.4500 | 0.9000 | - | 5.175 |
| **opt2-mix8** | radar | 0.50 | 100 | **72** | 0.7200 | 0.9300 | 32.88 | 7.95 |
| **opt2-mix8** | radar | 0.70 | 100 | **75** | 0.7500 | 0.8900 | 32.88 | 8.43 |
| opt2-mix8 | mic | 0.50 | 100 | 55 | 0.5500 | 0.8500 | - | 7.376 |
| opt2-mix8 | mic | 0.70 | 100 | 48 | 0.4800 | 0.8600 | - | 8.257 |
| opt2-mix8 | mic-late | 0.50 | 100 | 51 | 0.5100 | 0.7700 | 32.88 | 9.94 |
| opt2-mix8 | mic-late | 0.70 | 100 | 57 | 0.5700 | 0.7700 | 32.88 | 9.94 |
| opt2-mix10 | radar | 0.50 | 100 | 67 | 0.6700 | 0.9000 | 32.88 | 5.715 |
| opt2-mix10 | radar | 0.70 | 100 | 60 | 0.6000 | 0.8900 | 32.88 | 5.715 |
| opt2-mix10 | mic | 0.50 | 100 | 46 | 0.4600 | 0.8600 | - | 7.376 |
| opt2-mix10 | mic | 0.70 | 100 | 28 | 0.2800 | 0.8400 | - | 9.326 |
| opt2-mix10 | mic-late | 0.50 | 100 | 46 | 0.4600 | 0.7700 | 32.88 | 11.83 |
| opt2-mix10 | mic-late | 0.70 | 100 | 43 | 0.4300 | 0.7700 | 32.88 | 11.83 |

The reference (pattern of today, `../reference/`): radar 38 / 23, mic 44 / 33, mic-late 33 / 47 (0.5 m / 0.7 m). `lowest_speed_95_mps` 32.88 is only the fastest shot (see the reference report): read the bands.

Strict share in each speed band (14 or 15 shots in each band):

| variant | timing | distance_m | band_5_9 | band_9_13 | band_13_17 | band_17_21 | band_21_25 | band_25_29 | band_29_33 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| opt2-geo8 | radar | 0.50 | 0.4667 | 0.4286 | 0.5000 | 0.0714 | 0.0000 | 0.0000 | 0.0000 |
| opt2-geo8 | radar | 0.70 | 0.0000 | 0.5000 | 0.9286 | 0.6429 | 0.5714 | 0.9333 | 0.3571 |
| opt2-geo10 | radar | 0.50 | 0.1333 | 0.1429 | 0.6429 | 0.1429 | 0.2143 | 0.5333 | 0.0714 |
| opt2-geo10 | radar | 0.70 | 0.1333 | 0.1429 | 0.5714 | 0.4286 | 0.5714 | 0.8000 | 0.5000 |
| opt2-mix8 | radar | 0.50 | 0.2667 | 0.5000 | 1.0000 | 0.8571 | 0.7857 | 0.9333 | 0.7143 |
| opt2-mix8 | radar | 0.70 | 0.1333 | 0.6429 | 1.0000 | 0.9286 | 0.7143 | 1.0000 | 0.8571 |
| opt2-mix8 | mic | 0.50 | 0.4000 | 0.6429 | 1.0000 | 0.4286 | 0.3571 | 0.4000 | 0.6429 |
| opt2-mix8 | mic | 0.70 | 0.2000 | 0.6429 | 0.8571 | 0.3571 | 0.3571 | 0.4000 | 0.5714 |
| opt2-mix8 | mic-late | 0.50 | 0.0000 | 0.6429 | 0.8571 | 0.2857 | 0.5714 | 0.7333 | 0.5000 |
| opt2-mix8 | mic-late | 0.70 | 0.0000 | 0.6429 | 0.9286 | 0.5714 | 0.5714 | 0.8000 | 0.5000 |
| opt2-mix10 | radar | 0.50 | 0.4000 | 0.0000 | 1.0000 | 0.8571 | 0.7857 | 0.9333 | 0.7143 |
| opt2-mix10 | radar | 0.70 | 0.2667 | 0.0714 | 0.4286 | 0.8571 | 0.7143 | 1.0000 | 0.8571 |
| opt2-mix10 | mic | 0.50 | 0.4000 | 0.2143 | 0.7857 | 0.3571 | 0.4286 | 0.4000 | 0.6429 |
| opt2-mix10 | mic | 0.70 | 0.0000 | 0.0714 | 0.1429 | 0.4286 | 0.3571 | 0.4000 | 0.5714 |
| opt2-mix10 | mic-late | 0.50 | 0.0000 | 0.2857 | 0.8571 | 0.2857 | 0.5714 | 0.7333 | 0.5000 |
| opt2-mix10 | mic-late | 0.70 | 0.0000 | 0.1429 | 0.5000 | 0.5000 | 0.5714 | 0.8000 | 0.5000 |

No radar error cases: option 2 does not use the radar speed.

### 2.2 Control sets (radar start, 10 shots each)

| variant | set | distance_m | shots | strict_pass | strict_share | loose_share |
| --- | --- | --- | --- | --- | --- | --- |
| opt2-mix8 | full-wedges | 0.50 | 10 | 10 | 1.0000 | 1.0000 |
| opt2-mix8 | full-wedges | 0.70 | 10 | 10 | 1.0000 | 1.0000 |
| opt2-mix8 | full-driver | 0.50 | 10 | 8 | 0.8000 | 1.0000 |
| opt2-mix8 | full-driver | 0.70 | 10 | 10 | 1.0000 | 1.0000 |
| opt2-mix10 | full-wedges | 0.50 | 10 | 10 | 1.0000 | 1.0000 |
| opt2-mix10 | full-wedges | 0.70 | 10 | 10 | 1.0000 | 1.0000 |
| opt2-mix10 | full-driver | 0.50 | 10 | 8 | 0.8000 | 1.0000 |
| opt2-mix10 | full-driver | 0.70 | 10 | 10 | 1.0000 | 1.0000 |

The reference (`../reference/summary.csv`, 10 shots): full-wedges 9 / 9, full-driver 10 / 10. Thus `opt2-mix8` loses 2 driver shots at 0.5 m (section 3.5) and gains 1 wedge shot at each distance.

### 2.3 The pattern columns

| variant | flash_count_max | gap_min_us | span_us | in_safety_2_4 | exposure_us | exposure_log2 | ambient_factor | step_d_min | step_d_max | half_turn_share_min | half_turn_share_any |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| opt2-geo8 | 8 | 2000 | 30500 | yes | 30712 | -5 | 2.0000 | 0.3821 | 5.971 | 0.0000 | 0.2900 |
| opt2-geo10 | 10 | 2000 | 60000 | no | 60212 | -4 | 4.0000 | 0.4003 | 11.48 | 0.0000 | 0.7100 |
| opt2-mix8 | 8 | 1750 | 30250 | yes | 30462 | -5 | 2.0000 | 0.3032 | 5.894 | 0.0000 | 0.2800 |
| opt2-mix10 | 10 | 1750 | 60000 | no | 60212 | -4 | 4.0000 | 0.3032 | 16.18 | 0.0000 | 0.8400 |

(Step and half turn: the radar start; the microphone starts give `step_d_min` 0.2123 because their first interval after the impact is 1750 us.)

## 3. Failure classes: images or analysis, with the proof

Classes of the failed chips (`shots.csv`; "flash numbers" = cause `few_ball_images`; "direction" = no two-camera result for a chip with VLA 43° or more):

| variant | timing | distance | pass | flash numbers: rival / other | flash numbers: search limit | HLA sigma only | direction | one camera | no result | two cameras, outside |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| opt2-geo8 | radar | 0.5 | 21 | 66 | 0 | 1 | 5 | 3 | 0 | 4 |
| opt2-geo8 | radar | 0.7 | 56 | 20 | 0 | 13 | 6 | 1 | 0 | 3 (+1) |
| opt2-geo10 | radar | 0.5 | 27 | 52 | 12 | 0 | 5 | 0 | 0 | 4 |
| opt2-geo10 | radar | 0.7 | 45 | 20 | 20 | 5 | 5 | 0 | 0 | 5 |
| opt2-mix8 | radar | 0.5 | 72 | 5 | 0 | 14 | 6 | 2 | 0 | 0 (+1) |
| opt2-mix8 | radar | 0.7 | 75 | 1 | 0 | 13 | 6 | 4 | 0 | 1 |
| opt2-mix8 | mic | 0.5 | 55 | 25 | 0 | 5 | 5 | 1 | 1 | 8 |
| opt2-mix8 | mic | 0.7 | 48 | 26 | 0 | 12 | 6 | 2 | 1 | 5 |
| opt2-mix8 | mic-late | 0.5 | 51 | 8 | 0 | 18 | 4 | 1 | 1 | 17 |
| opt2-mix8 | mic-late | 0.7 | 57 | 1 | 0 | 19 | 5 | 2 | 0 | 16 |
| opt2-mix10 | radar | 0.5 | 67 | 3 | 11 | 8 | 6 | 0 | 0 | 5 |
| opt2-mix10 | radar | 0.7 | 60 | 1 | 22 | 5 | 6 | 2 | 0 | 4 |
| opt2-mix10 | mic | 0.5 | 46 | 25 | 7 | 8 | 5 | 0 | 0 | 9 |
| opt2-mix10 | mic | 0.7 | 28 | 18 | 27 | 11 | 4 | 1 | 0 | 11 |
| opt2-mix10 | mic-late | 0.5 | 46 | 8 | 5 | 18 | 4 | 1 | 0 | 18 |
| opt2-mix10 | mic-late | 0.7 | 43 | 0 | 15 | 19 | 3 | 1 | 0 | 19 |

### 3.1 A geometric series cannot tell a shift of the flash numbers (pattern fault; `opt2-geo8`, `opt2-geo10`)

With a constant ratio `r`, the images of the flashes k, k + 1, k + 2 have the same ratio of steps as the images of the flashes k + 1, k + 2, k + 3. Thus a shift of all flash numbers by `s` fits the images exactly, with the speed divided by `r^s`. With equal intervals a shift gives the same speed (the rival "agrees", `flopshot.analysis.quality.count_independent`), so the status stays `measured`. With a geometric series the rival does not agree, and the status of BS, VLA and HLA is `estimated` (cause `few_ball_images`, reason `rival`).

Proof (`opt2-geo8`, radar, 0.5 m; the analysis of each record again, with the rivals of `Association.rivals` and their fits): of the 76 records with the reason `rival`, 61 have only rivals that shift all flash numbers by the same value. The rival speed / the selected speed is 0.798 to 0.799 for a shift of 1 (1 / 1.25 = 0.800), 0.637 to 0.638 for a shift of 2 and 0.51 for a shift of 3. Example record 81 (27.4 m/s): selected flashes 2 3 4 5 in each camera (the true ones, speed error 0.0 %), rival 3 4 5 6 with 21.9 m/s and chi2/dof 0.18. The values of the selected assignment are correct: loose share 0.91 against strict share 0.21.

The images are good; the pattern gives the analysis no means to find the flash numbers. The fix is in the pattern: `opt2-mix8` and `opt2-mix10`. The test `test_a_geometric_series_cannot_tell_a_shift_of_the_flash_numbers` checks the calculation (residual of a shift below 1 % for the geometric patterns, 3 % or more for the mix patterns). Result: 66 → 5 records of this class (radar, 0.5 m).

### 3.2 Search limit of the associate step (analysis; `opt2-mix10`)

With 10 flashes, the depth-first search of the lines (`associate._search`) finds more lines than `lines_evaluated_max` (500) and stops at `search_budget` (900 nodes); the reason `search-limit` makes the association ambiguous. These limits were set for 8 flashes (settings 0.5.2, pull request #170).

Proof (an experiment of the agent, no code change and no table: `dataclasses.replace` of the settings in the call of `associate`): with `search_budget` 20 000 and `lines_evaluated_max` 3000 the strict passes of `opt2-mix10` are radar 77 / 81 (tables: 67 / 60), mic 53 / 52 (46 / 28), mic-late 51 / 58 (46 / 43), at 0.5 m / 0.7 m. A control run with the default limits gave 67 at 0.5 m again. The same experiment on `opt2-mix8` (radar) gives 72 / 75: no change. `lines_evaluated_max` is the main limit (5 records of 0.7 m: 4 pass with 900 / 2000, none with 20 000 / 300). The time of the analysis with the larger limits was 93 s (0.5 m) and 64 s (0.7 m) for 100 records with 2 processes; the control run with the default limits took 120 s (0.5 m). These times were measured under load: they do not show the cost of the larger limits.

### 3.3 HLA uncertainty above the measured limit (analysis status rule; all patterns, also the reference)

BS and VLA are `measured`, HLA is `estimated` without a cause: the HLA uncertainty of the fit is more than 0.25° (`quality.LIMITS`). Examples (`opt2-mix8`, radar, 0.5 m): records 4, 6, 25, 27, 44, 83: `hla_sigma_deg` 0.27 to 0.35 with 3 or 4 stereo positions; the true HLA errors of this class are 0.0004° to 0.09°. The images are good and the values are good; the uncertainty is larger than the limit with few stereo positions. The reference has the same class (radar 6 / 8). It is in the scope of the HLA uncertainty study, not of the flash pattern.

### 3.4 Direction limit of the associate step (analysis; all patterns, also the reference)

6 chips have a VLA of 43.3° to 44.6° (records 21, 22, 26, 58, 61, 99). In the image the ball moves more than 45° from the horizontal, and `_direction_ok` (`direction_max_deg` 45) refuses each line. Proof: record 99 (32.5 m/s, `opt2-mix8`, radar, 0.5 m): the detector found all 4 images of each camera within 0.2 px of the truth (camera A: rest 283.6/551.1, moving 394.8/435.7, 554.0/274.1, 735.9/95.3), but no line was made (movement angle 46° in camera A, 49° in camera B) and the result is `ball_not_found`. The reference fails on the same shots. Needed: a larger `direction_max_deg` (for example 60°) for chips, with a check of the false lines that it permits.

### 3.5 Two images in each camera: the flash numbers are not fixed (pattern and analysis; fast driver at 0.5 m)

`full-driver` records 6 (67.7 m/s) and 7 (74.5 m/s) at 0.5 m: 2 moving images in each camera (flashes 2 and 3, true). The rivals 3 4, 4 5, 5 6 and 6 7 give 57.4, 32.3 and 22.3 m/s (record 6). The ball at rest is saturated, thus the count of flashes at rest is 2 to 6 and does not fix the numbers. With 2 images, different intervals give no information about the flash numbers; with equal intervals the rival with the neighbour flashes has the same speed. The values are correct (loose pass). Needed in the analysis: other evidence of the flash numbers (the radar trigger time, the microphone time, the trigger-to-impact lead of the radar start, or a count of the flashes at rest from a ball at rest that is not saturated). A pattern with equal intervals at 2300 us to 7000 us after the first flash would possibly help these shots, at a cost for the chips (not measured).

### 3.6 Launch-at-flash with the microphone starts (analysis; all patterns)

With `mic` and `mic-late` no flash comes before the impact, thus there is no ball at rest. The associate step adds the reason `launch-at-flash` (a labelled image can be the ball at rest lit by one flash). `count_independent` accepts only the reason `rival` alone, thus the status is `estimated` also when each rival gives the same values. Proof (`opt2-mix8`, mic, 0.5 m, the 28 records of the class): 22 have rivals whose values agree with the selected values (rival speed / selected speed 1.0, `RivalCheck.agree` True). Experiment (no code change): `count_independent` that accepts `rival` and `launch-at-flash` together when the rivals agree: `opt2-mix8` mic 75 / 71 (tables 55 / 48).

### 3.7 Gravity at the time of the first position (analysis; microphone starts, slow chips)

Without a ball at rest the fit gives the velocity at the time of the first position (`fit.py`, step 6). With the late images of a slow ball (first used image up to 23 ms after the launch) gravity changes the speed and the angle before that time. Proof: `opt2-mix8`, mic-late, 0.5 m, record 5 (6.14 m/s, VLA 41.4°): the images are the true flashes 4 to 7 (camera A) and 5 to 7 (camera B); the fit with gravity gives 5.99 m/s at `t0_us` = launch + 23 006 us; g sin(VLA) × 23 ms = 0.149 m/s, equal to the error (−2.4 %); VLA error −1.6°. 31 of the 33 "two cameras, outside" shots of `opt2-mix8` mic-late, and 12 of 13 of mic, have this form (BS −0.4 % to −2.5 %, VLA −0.5° to −2.0°, 5.7 m/s to 14 m/s). Needed: the fit gives the values at the launch time from another source (the microphone time, the tee zone of the session calibration) and moves them back with the gravity model (contract: "gravity matters more over a long pattern", section 8.4). The images are good.

### 3.8 Images (pattern)

- The slowest chips: with `opt2-mix8` and the radar start, 11 of the 15 chips of 5 m/s to 9 m/s have 2 or more separate images in each camera (calculation); the chip of 5.2 m/s has none (the last flash 27 ms after the impact, the ball moved 140 mm, the images still touch the chain at the tee). `opt2-mix10` adds the flashes at 39 ms and 60 ms: 14 of 15. The band 5–9 m/s goes from 4 to 6 passes at 0.5 m only: most of the other slow chips with good images fail by the HLA uncertainty (3.3).
- Driver at 0.5 m: 6 of 10 with 3 or more separate images (reference 9 of 10), see 3.5.

## 4. Spin, trigger, exposure, strobe limits

**Spin** (calculation on the chips set; spin rate of the set 500 rpm to 9918 rpm). For `opt2-mix8` and the radar start, 96 shots have 2 or more separate images with the same flash numbers in the two cameras. In each of them the shortest interval between two consecutive separate images gives less than 180° of turn (largest: 145°). At 0.7 m 10 shots also have a pair of separate images with more than 180°; with the spin rate from the shortest pair known to 10 %, the turn of each long pair is known to better than 180° (all 96 shots). Thus the shortest interval resolves the number of turns of the long intervals. `half_turn_share_min` 0, `half_turn_share_any` 0.28 (`opt2-mix10`: 0.84; 13 shots with a separate pair above 180° at 0.7 m, all resolved the same way). This needs a spin step that uses the pairs in the order of their intervals; the analysis has no measured spin today.

**Sequence of the images** (controller-link.md section 7.7: "different intervals show the sequence of the images"): true only with 3 or more images in a camera and with ratios of consecutive intervals that are all different. A geometric series does not show it (section 3.1), and 2 images never show it (section 3.5). Calculated for `opt2-mix8`: the smallest residual of a shift by 1 to 3 flashes over each 3 consecutive flashes is 3.7 % of the step; with a centre uncertainty of approximately 0.2 px and steps of 120 px or more (ball radius approximately 59 px at 0.5 m) this is a clear signal. Proposed text for section 7.7: "Different intervals show the sequence of the images if a camera has 3 or more images and the ratios of consecutive intervals are different (not a geometric series)."

**Trigger**: radar start: flashes 0 and 1 (0 us, 1750 us) before the impact for each shot (2 flashes at rest, as today), flash 2 900 us to 2450 us after it. `mic`: all flashes after the impact (3200 us + offsets); `mic-late`: 8000 us + offsets. No `extra_delay_us`.

**Exposure**: `opt2-mix8` 30 462 us (200 + 30 250 + 12), step 2^-5 s = 31 250 us, ambient factor 2 (today 1). `opt2-mix10` 60 212 us, step 2^-4 s, ambient factor 4. The exposure rule of #222 (`flopshot.core.exposure.min_exposure_us`, used by `flopshot.core.core` and `flopshot.ui.settings_window`) is `flash_delay_us + (flash_count - 1) × flash_period_us + flash_width_us`: it does not read `flash_offsets_us`. For `opt2-mix8` with `flash_count` 8 and `flash_period_us` 1750 it gives 12 462 us and the step 2^-6 s: the camera would close 15.6 ms after the trigger and the images of the flashes at 22 600 us and 30 250 us would be lost. Needed: with `flash_offsets_us`, `flash_delay_us + last offset + flash_width_us`.

**Strobe limits**: `opt2-mix8` is in the range of docs/safety.md section 2.4 (8 flashes, 1750 us or more apart): no new calculation. `opt2-mix10` is outside (10 flashes). The script cannot calculate different intervals; the nearest calculation that is more severe is the same count at the shortest interval, `eye_safety_shot_pattern.py 10 1750` (output lines for width 12 us, 77 mm):

| Pattern | One shot: retina single flash / with count^-0.25 | 10 shots each second: retina worst window / cornea worst window (1000 s) | Bank, worst (1600 uF, 2.9 A): last flash / first flash |
| --- | --- | --- | --- |
| 8 × 1750 us (today, for comparison) | 1.98 % / 3.32 % | 2.85 % / 8.16 % | 92.8 % (2.69 A) |
| 10 × 1750 us (bound of `opt2-mix10`) | 1.98 % / 3.52 % | 2.85 % / 9.48 % | 91.1 % (2.64 A) |

The real `opt2-mix10` has longer intervals, thus a smaller mean power and more time for the bank to recover. The owner decides if 10 flashes are acceptable (docs/safety.md must cover them).

## 5. What option 2 needs

- **Firmware**: a setting `flash_offsets_us` (a list of up to 16 start offsets, first value 0), used in place of `flash_period_us` by `strobe_flash`. `strobe_check_sequence`, `strobe_build_sequence`, `strobe_sequence_duration_us` (`main/strobe.c`, `main/strobe_logic`) and the microphone blank plan `blank_seq_start` use `count` and `period_us` today: each needs the offset list. The rules R2 to R4 (16 flashes, 400 us gap, 500 ms) apply to the list. The record of the strobe already has `start_offset_us[i]` for each flash. This changes the strobe sequence code, thus it is an owner decision and a separate firmware task (#99); this agent did not change the firmware. `opt2-mix8` stays in the safety range 2.4 (8 flashes, 1750 us or more apart).
- **Controller link** (section 7.7): `flash_offsets_us` exists in the plan of #42; it must become a real setting (range: 1 to 16 values, increasing, first value 0, the rules above), and the text "Different intervals show the sequence of the images" needs the condition of section 4.
- **Shot record format**: no change. `flash_us` of each frame (section 5.4) already has each flash time, and the analysis uses these times (`associate.record_flashes`). `controller_record.settings` will contain `flash_offsets_us` without change. Note: the synthetic records of the generator write `flash_period_us` 1500 next to `flash_offsets_us` (a default value that the analysis does not use).
- **App**: the exposure rule of #222 must use the last offset (section 4). The settings window must show and send `flash_offsets_us`.
- **Analysis** (not changed, `flopshot.analysis` 0.7.2): for `opt2-mix8`, the changes of sections 3.4 (direction limit), 3.6 (launch-at-flash with agreeing rivals), 3.7 (values at the launch time with gravity) and 3.5 (more evidence of the flash numbers with 2 images); for `opt2-mix10` also 3.2 (search limits). The analysis does not assume equal intervals in the steps that this study used: the flash times come from `flash_us`; `_min_interval` is only a tolerance; the overlap fit (`detect/overlap.py`) uses equal steps only for its start values. No proof was found that a step loses a shot because the intervals are different, except the count independence of the rivals (3.1, a property of the pattern).
- **Issue #42**: only `flash_offsets_us` (setting). Not needed: `frames`, `frame_period_us`, and the record fields `camera_trigger_us` and `frame_flash_us` (one frame; `flash_us` of the frame is sufficient).

## 6. Load of the computer

4 cores, three build agents at the same time. Load average 13 to 23 during the renders (`uptime`), approximately 7 to 14 at the end. All runs with `--workers 2` (the script of the agent calls `common.run` with the `RunSpec` of `opt2.py`; the same calls as the command). Times (render + analysis): `opt2-geo8` radar 479 s + 157 s; `opt2-geo10` 493 s + 156 s; `opt2-mix8` 474 s + 198 s; `opt2-mix10` 515 s + 260 s; `opt2-mix8` mic and mic-late 941 s + 441 s; control sets of both variants 185 s + 46 s; `opt2-mix10` mic and mic-late approximately 1320 s in all. The times are possibly 3 times the times without load. The pass counts do not depend on the load (the render and the analysis are deterministic); the main session can run them again with the command above. The numbers of the experiments of sections 3.2 and 3.6 come from scripts of the agent (not in the repository) and are not in the tables.

## 7. What is not done

- The radar error cases and the fallbacks: not applicable (no radar speed).
- The changes of the analysis of section 3 and of section 5 (not permitted in this study). The pass shares with those changes are estimates from experiments (3.2, 3.6) or not measured (3.4, 3.5, 3.7).
- A pattern search with more than 8 flashes and different ratios was not done; `opt2-mix10` is `opt2-mix8` with 2 flashes added by hand (smallest shift residual 3.0 %).
- The spin is a calculation; no synthetic set has a marked ball.
- The control sets for `opt2-geo8` and `opt2-geo10`, and their microphone starts (the screening removed them).
- The eye safety calculation of the exact pattern of `opt2-mix10` (the script takes equal intervals only).
