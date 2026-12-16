# Flash pattern study: the reference row

Written by the build agent of part 0 (Claude Code), 16 December 2026, for issues #98 and #286. The contract is `../contract.md`. The code is `flopshot.synth.study.flashpattern` (`common.py`, `reference.py`). The tables of this folder come from the command:

    cd software/host
    uv run python -m flopshot.synth.study.flashpattern reference --work <folder out of the repository> --workers 4

Analysis 0.7.2, settings 0.8.0, detector classic 1.6.1 (all 608 shots). Unit: profile `measured`, image scale 1.0.

## 1. The variant

| Variant | Pattern | Why |
| --- | --- | --- |
| `reference` | 8 flashes, 1750 us apart, no radar speed | The pattern of today (profiles `study` and `measured`). Each option is compared with this row. |

Runs: chips (100 shots) at 0.5 m and 0.7 m with the timings `radar`, `mic` and `mic-late`; `full-wedges` and `full-driver` (the first 10 shots of each, image scale 1.0; the main session changed the control sets from 2 shots to 10 shots after this report and made these rows again) at 0.5 m and 0.7 m with the timing `radar`.

## 2. The table of section 6

Chips. `lowest_speed_95_mps` is empty when no speed S obeys the rule.

| timing | distance_m | shots | strict_pass | strict_share | loose_share | lowest_speed_95_mps | slowest_pass_mps |
| --- | --- | --- | --- | --- | --- | --- | --- |
| radar | 0.50 | 100 | 38 | 0.3800 | 0.7600 | 32.88 | 17.51 |
| radar | 0.70 | 100 | 23 | 0.2300 | 0.5500 | 32.88 | 25.59 |
| mic | 0.50 | 100 | 44 | 0.4400 | 0.7300 | - | 11.53 |
| mic | 0.70 | 100 | 33 | 0.3300 | 0.7200 | - | 14.9 |
| mic-late | 0.50 | 100 | 33 | 0.3300 | 0.6300 | 32.88 | 11.32 |
| mic-late | 0.70 | 100 | 47 | 0.4700 | 0.7200 | 32.88 | 12.84 |

Strict share in each speed band (14 or 15 shots in each band):

| timing | distance_m | band_5_9 | band_9_13 | band_13_17 | band_17_21 | band_21_25 | band_25_29 | band_29_33 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| radar | 0.50 | 0.0000 | 0.0000 | 0.0000 | 0.4286 | 0.3571 | 1.0000 | 0.8571 |
| radar | 0.70 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 0.7333 | 0.8571 |
| mic | 0.50 | 0.0000 | 0.3571 | 1.0000 | 0.5714 | 0.1429 | 0.4000 | 0.6429 |
| mic | 0.70 | 0.0000 | 0.0000 | 0.5000 | 0.7143 | 0.0714 | 0.4000 | 0.6429 |
| mic-late | 0.50 | 0.0000 | 0.4286 | 1.0000 | 0.0714 | 0.0000 | 0.3333 | 0.5000 |
| mic-late | 0.70 | 0.0000 | 0.0714 | 0.8571 | 0.7143 | 0.5000 | 0.6667 | 0.5000 |

Note on `lowest_speed_95_mps`: with the definition of the contract, the fastest shot alone is a group of 1 shot. If it passes, S is its speed (32.88 m/s) and the value tells nothing about the slow shots. Read it together with the bands.

Control sets (timing `radar`), 10 shots at each distance, run of the main session: `full-wedges` strict 9 of 10 and loose 10 of 10 at 0.5 m and at 0.7 m; `full-driver` strict 10 of 10 at 0.5 m and at 0.7 m. (The first run of the build agent had 2 shots for each distance, all with a strict pass.)

## 3. Failure classes

The failed chips, by the class of the result (`shots.csv`: `cameras`, the errors and the status):

| timing | distance | one camera | no result | two cameras, inside, not `measured` | two cameras, outside or no value |
| --- | --- | --- | --- | --- | --- |
| radar | 0.5 m | 44 | 4 | 14 | 0 |
| radar | 0.7 m | 53 | 8 | 14 | 2 |
| mic | 0.5 m | 24 | 15 | 16 | 1 |
| mic | 0.7 m | 23 | 7 | 30 | 7 |
| mic-late | 0.5 m | 17 | 20 | 28 | 2 |
| mic-late | 0.7 m | 12 | 8 | 19 | 14 |

The most frequent causes of the analysis are `few_ball_images`, `one_camera` and `calibration_scale_not_known`.

Images or analysis: in the truth of each failed shot, except 4 shots of `mic-late` at 0.5 m, each camera has 2 or more ball images after the impact that are fully inside the image. Thus the ball is in the view of the two cameras in nearly all failures; the images overlap (the step of the ball between two flashes is 0.21 to 1.35 ball diameters, see section 4). This is not a proof that the analysis is the cause: an overlap of the ball images is also a fault of the images. The reference row only gives the start point; the agents of the options do the proof for their variants.

## 4. Spin, trigger, exposure, strobe limits

| step_d_min | step_d_max | half_turn_share_min | half_turn_share_any | exposure_us | exposure_log2 | ambient_factor | flash_count_max | gap_min_us | span_us | in_safety_2_4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.2123 | 1.348 | 0.0000 | 0.0000 | 12462 | -6 | 1.0000 | 8 | 1750 | 12250 | yes |

- Step: the ball moves 0.21 (5 m/s) to 1.35 (33 m/s) ball diameters in 1750 us.
- Spin: the largest turn in one interval is 68.4 degrees (6516 rpm). No shot turns more than a half turn between two flashes.
- Trigger: with the radar start, the first flash starts 1887 us to 3403 us before the impact (2 flashes before it). With `mic` and `mic-late` all 8 flashes are after the impact.
- Exposure: 12 462 us, step 2^-6 s (15 625 us), ambient factor 1.0 (the step of today).
- Strobe limits: 8 flashes, 1750 us apart: in the range of docs/safety.md section 2.4. No calculation with the eye safety script is necessary.

## 5. What the option needs

Nothing: this is the pattern of today (firmware, controller link, shot record format, app and analysis without change).

## 6. Load of the computer

The run was alone on the computer (4 cores; no other agent at the same time). Time of one run of the command (render and analysis, 4 processes): 995 s in all. Chips, 6 sessions of 100 shots: render 579 s, analysis 401 s. Control sets, 4 sessions of 2 shots (the first run): render 10 s, analysis 3 s. A second run with the rendered sessions in the work folder (analysis only) gave the same three CSV files, byte for byte.

## 7. What is not done

- The proof of the cause (images or analysis) of each failure class (section 3).
- The control sets have 10 shots for each distance. This is a small control, not the benchmark of the full swings (issue #289).
