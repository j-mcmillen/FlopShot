# Flash pattern study: option 1 (a flash period from the radar club speed)

Written by the build agent of option 1 (Claude Code), 16 December 2026, for issues #98 and #286. The contract is `../contract.md`. The code is `flopshot.synth.study.flashpattern.opt1` (`opt1.py`), the tests `tests/test_flashpattern_opt1.py`. The tables of this folder come from the command:

    cd software/host
    uv run python -m flopshot.synth.study.flashpattern opt1 --work <folder out of the repository> --workers 2

Analysis 0.7.2, settings 0.8.0, detector classic 1.6.1 (all shots). Unit: profile `measured`, image scale 1.0. The rows of `absent-today` are the reference row (`../reference/`): this option did not run them again. The rows of `absent-fixed-unequal` are measured by the agent of option 2: the tables of this option have no such row. (Remark of the join step: `opt1.py` now uses the pattern `opt2-mix8` as `fixed-unequal`, and `variants.csv` contains it.)

## 0. Summary

- A table of 3 steps on the club speed before the impact (`opt1-t3x4`: below 12 m/s 8 flashes 8500 us apart, below 25 m/s 7 flashes 4400 us apart, else the pattern of today) gives a strict pass to 88 and 87 of 100 chips at 0.5 m and 0.7 m (reference: 38 and 23). The slowest chip that passes is 5.2 m/s at the two distances (reference: 17.5 m/s and 25.6 m/s).
- An error of the radar club speed of ±10 % changes nothing; ±20 % removes 1 chip at each distance.
- The cost: the exposure of the longest pattern (59 712 us, step 2^-4 s, 4 times the ambient light of today) applies to every shot, because the app sets the exposure before the shot. A table with the exposure 2^-5 s (`opt1-t3`, 2 times the ambient light) gives 84 and 75 of 100: the slow chips at 0.7 m then fail by the status of the HLA.
- The control sets (10 full wedges, 10 drivers) pass 10 of 10 at each distance with the exact club speed and with ±20 % (reference: 9 and 10 of 10). 4 of the 10 wedges get the step of 4400 us and turn more than a half turn between two flashes (spin, section 4).
- Without a radar speed, the fallback "slowest" (8500 us for each shot) is good for chips (74 and 71 of 100 with a radar start) and bad for full swings (wedges 3 and 5 of 10, drivers 0 of 10). With a microphone start it gives a strict pass to only 11 and 10 of 100 chips, but 87 and 96 of 100 have the three values inside the targets: the cause is a rule of the analysis (`launch-at-flash`, section 3).
- 24 of the 25 failed chips of `opt1-t3x4` have a VLA of 38 to 45 degrees: the ball leaves the top of the images after 3 to 6 images. No pattern of this study passes 10 of these chips at each distance.
- The firmware has no club speed before the impact today. The radial part of the club speed that the radar sees is only 0.3 to 0.5 of the club speed in the last 10 ms before the impact, and it changes fast; a firmware estimate needs the pass-by fit of vision design section 8.10 in real time. A chip club below approximately 5.5 m/s to 6 m/s gives a Doppler frequency below 300 Hz: no speed.

## 1. The variants, and why

### 1.1 The calculation before the screening

The ball image must be separate from the image before it and from the ball at rest, the camera must see enough images, and the positions must cover enough path for the HLA. From the truth of the generator (the flight of each chip, projected into the two cameras of the profile `measured`, steps of 50 us; scratch calculation, not in the repository):

- The moving image is separate from the image at rest in the two cameras when the ball has moved 1.08 to 1.21 ball diameters.
- The ball is fully inside the two images until it has moved 6.1 to 10.1 ball diameters (0.5 m) or 7.7 to 13.8 ball diameters (0.7 m) from its position at rest. A high VLA gives the short paths: the ball leaves the top of the image. At 5 m/s this is 70 ms to 110 ms after the impact; at 33 m/s 9.5 ms to 17 ms.
- Thus one pattern with equal intervals cannot serve 5 m/s and 33 m/s: a step of 1 ball diameter at 5 m/s needs 8500 us, and at 33 m/s 8500 us is a step of 6.6 ball diameters (one or two images in the view).

The step of the ball between two images (contract section 6) is `ball speed × interval / 42.67 mm`. The ball speed of a chip is 1.00 to 1.15 times the club speed that the firmware knows. A step of the table that covers the club speeds c1 to c2 gives ball speeds c1 to 1.15 c2, and with an error of the radar of ±10 % the club speeds c1 / 1.1 to c2 / 0.9.

### 1.2 The screening

Equal patterns, each for every chip (or for the chips of its speed range), radar start, 0.5 m and 0.7 m (scratch runs with the same records and the same noise seeds as the full set; the rows of the final runs are equal to these rows, value for value: 2388 of 2388 shot rows). Strict passes in each speed band (m/s):

| Pattern | Distance | 5–9 | 9–13 | 13–17 | 17–21 | 21–25 | 25–29 | 29–33 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 8 × 1750 us (today) | 0.5 m | 0/15 | 0/14 | 0/14 | 6/14 | 5/14 | 15/15 | 12/14 |
| 8 × 1750 us (today) | 0.7 m | 0/15 | 0/14 | 0/14 | 0/14 | 0/14 | 11/15 | 12/14 |
| 8 × 2500 us | 0.5 m | 0/15 | 3/14 | 7/14 | 13/14 | 11/14 | 14/15 | 10/14 |
| 8 × 2500 us | 0.7 m | 0/15 | 0/14 | 0/14 | 10/14 | 10/14 | 14/15 | 12/14 |
| 7 × 4400 us | 0.5 m | 0/15 | 9/14 | 14/14 | 14/14 | 10/14 | 15/15 | 10/14 |
| 7 × 4400 us | 0.7 m | 0/15 | 9/14 | 14/14 | 14/14 | 11/14 | 14/15 | 13/14 |
| 5 × 7500 us | 0.5 m | 9/15 | 10/14 | 14/14 | 13/14 | 11/14 | 13/15 | 7/14 |
| 5 × 7500 us | 0.7 m | 1/15 | 10/14 | 14/14 | 13/14 | 9/14 | 9/15 | 8/14 |
| 8 × 8500 us | 0.5 m | 13/15 | 10/14 | 14/14 | 14/14 | 10/14 | 10/15 | 3/14 |
| 8 × 8500 us | 0.7 m | 13/15 | 10/14 | 14/14 | 8/14 | 7/14 | 11/15 | 8/14 |

The rows 8 × 2500 us and 7 × 4400 us are the variants `opt1-fix-2500x8` and `opt1-fix-4400x7` (section 2.5); the rows 5 × 7500 us and 8 × 8500 us are the fallback `absent-slowest` of `opt1-t3` and `opt1-t3x4` (section 2.3); the row of today is the reference row.

What the screening shows:

- 7 × 4400 us passes 13 m/s to 33 m/s at the two distances (steps of 1.3 to 3.4 ball diameters). A larger step than expected works, if 3 or more images stay in the view.
- 8 × 2500 us is worse than 7 × 4400 us below 21 m/s at 0.7 m (steps below 1.2 ball diameters).
- Below 9 m/s only the long patterns work, and at 0.7 m only 8 × 8500 us: with 5 × 7500 us the values of 14 of 15 chips of 5 to 9 m/s at 0.7 m are correct, but the HLA has the status `estimated` (its uncertainty is more than 0.25 degrees, section 3). The 8 flashes of 8500 us give 4 to 7 positions over 0.15 m to 0.30 m of path.
- Each pattern fails the same 7 to 10 steep chips (section 3).

### 1.3 The variants

| Variant | Steps (club speed that the firmware knows) | Why |
| --- | --- | --- |
| `opt1-t3x4` | below 12 m/s: 8 × 8500 us; below 25 m/s: 7 × 4400 us; else 8 × 1750 us (today) | The best table of the screening. The limit 12 m/s: the chips of 12 m/s club speed have 12 m/s to 13.8 m/s of ball speed; 8500 us works to 14 m/s and 4400 us from 12 m/s. The limit 25 m/s: 4400 us works to 33 m/s, today from 25 m/s; a full swing gets today's pattern when its club speed is 25 m/s or more. With an error of ±20 % a driver of 31 m/s or more always gets today's pattern. |
| `opt1-t3` | below 12 m/s: 5 × 7500 us; below 25 m/s: 7 × 4400 us; else today | The same limits with the exposure 2^-5 s (the 5 flashes of 7500 us end at 30 212 us; the ambient light is 2 times that of today, not 4 times). |
| `opt1-t4` | below 12 m/s: 8 × 8500 us; below 20 m/s: 7 × 4400 us; below 25 m/s: 8 × 2500 us; else today | `opt1-t3x4` with a step of 2500 us for the club speeds 20 m/s to 25 m/s: there a full wedge (up to 10 000 rpm) turns 145 degrees between two flashes, against 255 degrees with 4400 us (spin, section 4). |
| `opt1-fix-4400x7`, `opt1-fix-2500x8` | one pattern for each shot | The middle steps alone on all chips (the screening of section 1.2). |

All steps have 8 flashes or fewer, 1750 us or more apart: each pattern is in the range of `docs/safety.md` section 2.4 (section 4). No step needs more than 8 flashes: fewer flashes with a long interval are better here, because the ball leaves the view; the exposure of the longest step is the cost.

## 2. The tables of contract section 6

Reference (pattern of today, `../reference/summary.csv`, the row `absent-today` of this option): strict 38 and 23 of 100 chips with the radar start at 0.5 m and 0.7 m; 44 and 33 with `mic`; 33 and 47 with `mic-late`.

### 2.1 Chips: the radar speed exact and with errors (radar start), and the fallback `absent-slowest` (three timings)

| variant | timing | radar_case | distance_m | shots | strict_pass | strict_share | loose_share | lowest_speed_95_mps | slowest_pass_mps |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| opt1-t3x4 | radar | exact | 0.50 | 100 | 88 | 0.8800 | 0.9500 | 32.88 | 5.175 |
| opt1-t3x4 | radar | exact | 0.70 | 100 | 87 | 0.8700 | 0.9600 | 32.88 | 5.175 |
| opt1-t3x4 | radar | err10 | 0.50 | 100 | 88 | 0.8800 | 0.9500 | 32.88 | 5.175 |
| opt1-t3x4 | radar | err10 | 0.70 | 100 | 87 | 0.8700 | 0.9600 | 32.88 | 5.175 |
| opt1-t3x4 | radar | err20 | 0.50 | 100 | 87 | 0.8700 | 0.9500 | 32.88 | 5.175 |
| opt1-t3x4 | radar | err20 | 0.70 | 100 | 86 | 0.8600 | 0.9600 | 32.88 | 5.175 |
| opt1-t3x4 | radar | absent-slowest | 0.50 | 100 | 74 | 0.7400 | 0.8300 | - | 5.175 |
| opt1-t3x4 | radar | absent-slowest | 0.70 | 100 | 71 | 0.7100 | 0.9100 | 32.88 | 5.175 |
| opt1-t3x4 | mic | absent-slowest | 0.50 | 100 | 11 | 0.1100 | 0.8700 | - | 14.9 |
| opt1-t3x4 | mic | absent-slowest | 0.70 | 100 | 10 | 0.1000 | 0.9600 | - | 19.67 |
| opt1-t3x4 | mic-late | absent-slowest | 0.50 | 100 | 40 | 0.4000 | 0.5900 | - | 9.326 |
| opt1-t3x4 | mic-late | absent-slowest | 0.70 | 100 | 46 | 0.4600 | 0.7700 | 32.88 | 9.326 |
| opt1-t3 | radar | exact | 0.50 | 100 | 84 | 0.8400 | 0.9400 | 32.88 | 5.175 |
| opt1-t3 | radar | exact | 0.70 | 100 | 75 | 0.7500 | 0.9700 | 32.88 | 8.43 |
| opt1-t3 | radar | err10 | 0.50 | 100 | 84 | 0.8400 | 0.9400 | 32.88 | 5.175 |
| opt1-t3 | radar | err10 | 0.70 | 100 | 75 | 0.7500 | 0.9700 | 32.88 | 8.43 |
| opt1-t3 | radar | err20 | 0.50 | 100 | 83 | 0.8300 | 0.9400 | 32.88 | 5.175 |
| opt1-t3 | radar | err20 | 0.70 | 100 | 74 | 0.7400 | 0.9700 | 32.88 | 8.43 |
| opt1-t3 | radar | absent-slowest | 0.50 | 100 | 77 | 0.7700 | 0.8700 | 32.88 | 5.175 |
| opt1-t3 | radar | absent-slowest | 0.70 | 100 | 64 | 0.6400 | 0.9600 | 32.88 | 8.43 |
| opt1-t3 | mic | absent-slowest | 0.50 | 100 | 15 | 0.1500 | 0.9200 | - | 5.175 |
| opt1-t3 | mic | absent-slowest | 0.70 | 100 | 6 | 0.0600 | 0.9400 | - | 19.67 |
| opt1-t3 | mic-late | absent-slowest | 0.50 | 100 | 47 | 0.4700 | 0.6400 | - | 9.326 |
| opt1-t3 | mic-late | absent-slowest | 0.70 | 100 | 46 | 0.4600 | 0.7700 | 32.88 | 9.326 |
| opt1-t4 | radar | exact | 0.50 | 100 | 89 | 0.8900 | 0.9500 | 32.88 | 5.175 |
| opt1-t4 | radar | exact | 0.70 | 100 | 86 | 0.8600 | 0.9600 | 32.88 | 5.175 |
| opt1-t4 | radar | err10 | 0.50 | 100 | 89 | 0.8900 | 0.9500 | 32.88 | 5.175 |
| opt1-t4 | radar | err10 | 0.70 | 100 | 86 | 0.8600 | 0.9600 | 32.88 | 5.175 |
| opt1-t4 | radar | err20 | 0.50 | 100 | 88 | 0.8800 | 0.9500 | 32.88 | 5.175 |
| opt1-t4 | radar | err20 | 0.70 | 100 | 83 | 0.8300 | 0.9500 | 32.88 | 5.175 |

`lowest_speed_95_mps` is 32.88 m/s or empty in each row: the fastest chip fails or passes alone (see the note of the reference report). Read the bands.

Strict share in each speed band:

| variant | timing | radar_case | distance_m | band_5_9 | band_9_13 | band_13_17 | band_17_21 | band_21_25 | band_25_29 | band_29_33 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| opt1-t3x4 | radar | exact | 0.50 | 0.8667 | 0.7143 | 1.0000 | 1.0000 | 0.7143 | 1.0000 | 0.8571 |
| opt1-t3x4 | radar | exact | 0.70 | 0.8667 | 0.7143 | 1.0000 | 1.0000 | 0.7857 | 0.8667 | 0.8571 |
| opt1-t3x4 | radar | err10 | 0.50 | 0.8667 | 0.7143 | 1.0000 | 1.0000 | 0.7143 | 1.0000 | 0.8571 |
| opt1-t3x4 | radar | err10 | 0.70 | 0.8667 | 0.7143 | 1.0000 | 1.0000 | 0.7857 | 0.8667 | 0.8571 |
| opt1-t3x4 | radar | err20 | 0.50 | 0.8667 | 0.7143 | 1.0000 | 1.0000 | 0.7143 | 1.0000 | 0.7857 |
| opt1-t3x4 | radar | err20 | 0.70 | 0.8667 | 0.7143 | 1.0000 | 1.0000 | 0.7143 | 0.8667 | 0.8571 |
| opt1-t3x4 | radar | absent-slowest | 0.50 | 0.8667 | 0.7143 | 1.0000 | 1.0000 | 0.7143 | 0.6667 | 0.2143 |
| opt1-t3x4 | radar | absent-slowest | 0.70 | 0.8667 | 0.7143 | 1.0000 | 0.5714 | 0.5000 | 0.7333 | 0.5714 |
| opt1-t3x4 | mic | absent-slowest | 0.50 | 0.0000 | 0.0000 | 0.0714 | 0.0714 | 0.1429 | 0.2667 | 0.2143 |
| opt1-t3x4 | mic | absent-slowest | 0.70 | 0.0000 | 0.0000 | 0.0000 | 0.0714 | 0.0000 | 0.1333 | 0.5000 |
| opt1-t3x4 | mic-late | absent-slowest | 0.50 | 0.0000 | 0.4286 | 0.7143 | 0.8571 | 0.5000 | 0.3333 | 0.0000 |
| opt1-t3x4 | mic-late | absent-slowest | 0.70 | 0.0000 | 0.5000 | 0.7143 | 0.3571 | 0.4286 | 0.7333 | 0.5000 |
| opt1-t3 | radar | exact | 0.50 | 0.6000 | 0.7143 | 1.0000 | 1.0000 | 0.7143 | 1.0000 | 0.8571 |
| opt1-t3 | radar | exact | 0.70 | 0.0667 | 0.7143 | 1.0000 | 1.0000 | 0.7857 | 0.8667 | 0.8571 |
| opt1-t3 | radar | err10 | 0.50 | 0.6000 | 0.7143 | 1.0000 | 1.0000 | 0.7143 | 1.0000 | 0.8571 |
| opt1-t3 | radar | err10 | 0.70 | 0.0667 | 0.7143 | 1.0000 | 1.0000 | 0.7857 | 0.8667 | 0.8571 |
| opt1-t3 | radar | err20 | 0.50 | 0.6000 | 0.7143 | 1.0000 | 1.0000 | 0.7143 | 1.0000 | 0.7857 |
| opt1-t3 | radar | err20 | 0.70 | 0.0667 | 0.7143 | 1.0000 | 1.0000 | 0.7143 | 0.8667 | 0.8571 |
| opt1-t3 | radar | absent-slowest | 0.50 | 0.6000 | 0.7143 | 1.0000 | 0.9286 | 0.7857 | 0.8667 | 0.5000 |
| opt1-t3 | radar | absent-slowest | 0.70 | 0.0667 | 0.7143 | 1.0000 | 0.9286 | 0.6429 | 0.6000 | 0.5714 |
| opt1-t3 | mic | absent-slowest | 0.50 | 0.0667 | 0.0000 | 0.0000 | 0.0714 | 0.1429 | 0.4000 | 0.3571 |
| opt1-t3 | mic | absent-slowest | 0.70 | 0.0000 | 0.0000 | 0.0000 | 0.0714 | 0.0000 | 0.0667 | 0.2857 |
| opt1-t3 | mic-late | absent-slowest | 0.50 | 0.0000 | 0.4286 | 0.7143 | 0.9286 | 0.6429 | 0.5333 | 0.0714 |
| opt1-t3 | mic-late | absent-slowest | 0.70 | 0.0000 | 0.5000 | 0.7143 | 0.6429 | 0.5000 | 0.4000 | 0.5000 |
| opt1-t4 | radar | exact | 0.50 | 0.8667 | 0.7143 | 1.0000 | 1.0000 | 0.7857 | 1.0000 | 0.8571 |
| opt1-t4 | radar | exact | 0.70 | 0.8667 | 0.7143 | 1.0000 | 1.0000 | 0.7143 | 0.8667 | 0.8571 |
| opt1-t4 | radar | err10 | 0.50 | 0.8667 | 0.7143 | 1.0000 | 1.0000 | 0.7857 | 1.0000 | 0.8571 |
| opt1-t4 | radar | err10 | 0.70 | 0.8667 | 0.7143 | 1.0000 | 0.9286 | 0.7143 | 0.9333 | 0.8571 |
| opt1-t4 | radar | err20 | 0.50 | 0.8667 | 0.7143 | 1.0000 | 1.0000 | 0.7857 | 0.9333 | 0.8571 |
| opt1-t4 | radar | err20 | 0.70 | 0.8667 | 0.7143 | 1.0000 | 0.8571 | 0.6429 | 0.8667 | 0.8571 |

### 2.2 Step, turn, exposure, flashes (chips)

| variant | timing | radar_case | distance_m | step_d_min | step_d_max | half_turn_share_min | half_turn_share_any | exposure_us | exposure_log2 | ambient_factor | flash_count_max | gap_min_us | span_us | in_safety_2_4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| opt1-t3x4 | radar | exact | 0.50 | 1.031 | 2.827 | 0.0000 | 0.0000 | 59712 | -4 | 4.0000 | 8 | 1750 | 59500 | yes |
| opt1-t3x4 | radar | exact | 0.70 | 1.031 | 2.827 | 0.0000 | 0.0000 | 59712 | -4 | 4.0000 | 8 | 1750 | 59500 | yes |
| opt1-t3x4 | radar | err10 | 0.50 | 1.031 | 3.127 | 0.0000 | 0.0000 | 59712 | -4 | 4.0000 | 8 | 1750 | 59500 | yes |
| opt1-t3x4 | radar | err10 | 0.70 | 1.031 | 3.127 | 0.0000 | 0.0000 | 59712 | -4 | 4.0000 | 8 | 1750 | 59500 | yes |
| opt1-t3x4 | radar | err20 | 0.50 | 1.007 | 3.188 | 0.0000 | 0.0000 | 59712 | -4 | 4.0000 | 8 | 1750 | 59500 | yes |
| opt1-t3x4 | radar | err20 | 0.70 | 1.007 | 3.188 | 0.0000 | 0.0000 | 59712 | -4 | 4.0000 | 8 | 1750 | 59500 | yes |
| opt1-t3x4 | radar | absent-slowest | 0.50 | 1.031 | 6.549 | 0.4100 | 0.4100 | 59712 | -4 | 4.0000 | 8 | 8500 | 59500 | yes |
| opt1-t3x4 | radar | absent-slowest | 0.70 | 1.031 | 6.549 | 0.4100 | 0.4100 | 59712 | -4 | 4.0000 | 8 | 8500 | 59500 | yes |
| opt1-t3x4 | mic | absent-slowest | 0.50 | 1.031 | 6.549 | 0.4100 | 0.4100 | 59712 | -4 | 4.0000 | 8 | 8500 | 59500 | yes |
| opt1-t3x4 | mic | absent-slowest | 0.70 | 1.031 | 6.549 | 0.4100 | 0.4100 | 59712 | -4 | 4.0000 | 8 | 8500 | 59500 | yes |
| opt1-t3x4 | mic-late | absent-slowest | 0.50 | 1.031 | 6.549 | 0.4100 | 0.4100 | 59712 | -4 | 4.0000 | 8 | 8500 | 59500 | yes |
| opt1-t3x4 | mic-late | absent-slowest | 0.70 | 1.031 | 6.549 | 0.4100 | 0.4100 | 59712 | -4 | 4.0000 | 8 | 8500 | 59500 | yes |
| opt1-t3 | radar | exact | 0.50 | 0.9097 | 2.827 | 0.0000 | 0.0000 | 30212 | -5 | 2.0000 | 8 | 1750 | 30000 | yes |
| opt1-t3 | radar | exact | 0.70 | 0.9097 | 2.827 | 0.0000 | 0.0000 | 30212 | -5 | 2.0000 | 8 | 1750 | 30000 | yes |
| opt1-t3 | radar | err10 | 0.50 | 0.9097 | 3.127 | 0.0000 | 0.0000 | 30212 | -5 | 2.0000 | 8 | 1750 | 30000 | yes |
| opt1-t3 | radar | err10 | 0.70 | 0.9097 | 3.127 | 0.0000 | 0.0000 | 30212 | -5 | 2.0000 | 8 | 1750 | 30000 | yes |
| opt1-t3 | radar | err20 | 0.50 | 0.9097 | 3.188 | 0.0000 | 0.0000 | 30212 | -5 | 2.0000 | 8 | 1750 | 30000 | yes |
| opt1-t3 | radar | err20 | 0.70 | 0.9097 | 3.188 | 0.0000 | 0.0000 | 30212 | -5 | 2.0000 | 8 | 1750 | 30000 | yes |
| opt1-t3 | radar | absent-slowest | 0.50 | 0.9097 | 5.779 | 0.2700 | 0.2700 | 30212 | -5 | 2.0000 | 5 | 7500 | 30000 | yes |
| opt1-t3 | radar | absent-slowest | 0.70 | 0.9097 | 5.779 | 0.2700 | 0.2700 | 30212 | -5 | 2.0000 | 5 | 7500 | 30000 | yes |
| opt1-t3 | mic | absent-slowest | 0.50 | 0.9097 | 5.779 | 0.2700 | 0.2700 | 30212 | -5 | 2.0000 | 5 | 7500 | 30000 | yes |
| opt1-t3 | mic | absent-slowest | 0.70 | 0.9097 | 5.779 | 0.2700 | 0.2700 | 30212 | -5 | 2.0000 | 5 | 7500 | 30000 | yes |
| opt1-t3 | mic-late | absent-slowest | 0.50 | 0.9097 | 5.779 | 0.2700 | 0.2700 | 30212 | -5 | 2.0000 | 5 | 7500 | 30000 | yes |
| opt1-t3 | mic-late | absent-slowest | 0.70 | 0.9097 | 5.779 | 0.2700 | 0.2700 | 30212 | -5 | 2.0000 | 5 | 7500 | 30000 | yes |
| opt1-t4 | radar | exact | 0.50 | 1.031 | 2.56 | 0.0000 | 0.0000 | 59712 | -4 | 4.0000 | 8 | 1750 | 59500 | yes |
| opt1-t4 | radar | exact | 0.70 | 1.031 | 2.56 | 0.0000 | 0.0000 | 59712 | -4 | 4.0000 | 8 | 1750 | 59500 | yes |
| opt1-t4 | radar | err10 | 0.50 | 1.031 | 2.557 | 0.0000 | 0.0000 | 59712 | -4 | 4.0000 | 8 | 1750 | 59500 | yes |
| opt1-t4 | radar | err10 | 0.70 | 1.031 | 2.557 | 0.0000 | 0.0000 | 59712 | -4 | 4.0000 | 8 | 1750 | 59500 | yes |
| opt1-t4 | radar | err20 | 0.50 | 1.007 | 2.604 | 0.0000 | 0.0000 | 59712 | -4 | 4.0000 | 8 | 1750 | 59500 | yes |
| opt1-t4 | radar | err20 | 0.70 | 1.007 | 2.604 | 0.0000 | 0.0000 | 59712 | -4 | 4.0000 | 8 | 1750 | 59500 | yes |

### 2.3 The fallbacks (no radar speed)

Chips, the three fallbacks (strict / loose of 100):

| Timing | Distance | `absent-today` (reference row) | `absent-slowest` of `opt1-t3x4` (8 × 8500 us) | `absent-slowest` of `opt1-t3` (5 × 7500 us) | `absent-fixed-unequal` |
| --- | --- | --- | --- | --- | --- |
| radar | 0.5 m | 38 / 76 | 74 / 83 | 77 / 87 | option 2 |
| radar | 0.7 m | 23 / 55 | 71 / 91 | 64 / 96 | option 2 |
| mic | 0.5 m | 44 / 73 | 11 / 87 | 15 / 92 | option 2 |
| mic | 0.7 m | 33 / 72 | 10 / 96 | 6 / 94 | option 2 |
| mic-late | 0.5 m | 33 / 63 | 40 / 59 | 47 / 64 | option 2 |
| mic-late | 0.7 m | 47 / 72 | 46 / 77 | 46 / 77 | option 2 |

`opt1-t4` has the same slowest pattern as `opt1-t3x4` (not run again). The rows of the fallbacks are in the tables of section 2.1 and 2.2 (`absent-slowest`).

Control sets with the radar start (strict of 10):

| Set | Distance | `absent-today` (reference) | `absent-slowest`, `opt1-t3x4` and `opt1-t4` | `absent-slowest`, `opt1-t3` |
| --- | --- | --- | --- | --- |
| full-wedges | 0.5 m | 9 | 3 | 4 |
| full-wedges | 0.7 m | 9 | 5 | 8 |
| full-driver | 0.5 m | 10 | 0 | 0 |
| full-driver | 0.7 m | 10 | 0 | 2 |

A full swing that gets the slow pattern fails: the ball leaves the view after 1 or 2 images (steps up to 9.3 ball diameters for the wedges and 14.8 for the drivers), and each wedge turns more than a half turn between two flashes.

### 2.4 Control sets with the radar speed

| variant | radar_case | set | distance_m | shots | strict_pass | strict_share | loose_share | step_d_max | half_turn_share_any |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| opt1-t3x4 | exact | full-wedges | 0.50 | 10 | 10 | 1.0000 | 1.0000 | 3.007 | 0.4000 |
| opt1-t3x4 | exact | full-wedges | 0.70 | 10 | 10 | 1.0000 | 1.0000 | 3.007 | 0.4000 |
| opt1-t3x4 | exact | full-driver | 0.50 | 10 | 10 | 1.0000 | 1.0000 | 3.056 | 0.0000 |
| opt1-t3x4 | exact | full-driver | 0.70 | 10 | 10 | 1.0000 | 1.0000 | 3.056 | 0.0000 |
| opt1-t3x4 | err20 | full-wedges | 0.50 | 10 | 10 | 1.0000 | 1.0000 | 3.007 | 0.4000 |
| opt1-t3x4 | err20 | full-wedges | 0.70 | 10 | 10 | 1.0000 | 1.0000 | 3.007 | 0.4000 |
| opt1-t3x4 | err20 | full-driver | 0.50 | 10 | 10 | 1.0000 | 1.0000 | 3.056 | 0.0000 |
| opt1-t3x4 | err20 | full-driver | 0.70 | 10 | 10 | 1.0000 | 1.0000 | 3.056 | 0.0000 |
| opt1-t3 | exact | full-wedges | 0.50 | 10 | 10 | 1.0000 | 1.0000 | 3.007 | 0.4000 |
| opt1-t3 | exact | full-wedges | 0.70 | 10 | 10 | 1.0000 | 1.0000 | 3.007 | 0.4000 |
| opt1-t3 | exact | full-driver | 0.50 | 10 | 10 | 1.0000 | 1.0000 | 3.056 | 0.0000 |
| opt1-t3 | exact | full-driver | 0.70 | 10 | 10 | 1.0000 | 1.0000 | 3.056 | 0.0000 |
| opt1-t3 | err20 | full-wedges | 0.50 | 10 | 10 | 1.0000 | 1.0000 | 3.007 | 0.4000 |
| opt1-t3 | err20 | full-wedges | 0.70 | 10 | 10 | 1.0000 | 1.0000 | 3.007 | 0.4000 |
| opt1-t3 | err20 | full-driver | 0.50 | 10 | 10 | 1.0000 | 1.0000 | 3.056 | 0.0000 |
| opt1-t3 | err20 | full-driver | 0.70 | 10 | 10 | 1.0000 | 1.0000 | 3.056 | 0.0000 |
| opt1-t4 | exact | full-wedges | 0.50 | 10 | 10 | 1.0000 | 1.0000 | 1.963 | 0.1000 |
| opt1-t4 | exact | full-wedges | 0.70 | 10 | 10 | 1.0000 | 1.0000 | 1.963 | 0.1000 |
| opt1-t4 | exact | full-driver | 0.50 | 10 | 10 | 1.0000 | 1.0000 | 3.056 | 0.0000 |
| opt1-t4 | exact | full-driver | 0.70 | 10 | 10 | 1.0000 | 1.0000 | 3.056 | 0.0000 |
| opt1-t4 | err20 | full-wedges | 0.50 | 10 | 10 | 1.0000 | 1.0000 | 3.007 | 0.3000 |
| opt1-t4 | err20 | full-wedges | 0.70 | 10 | 10 | 1.0000 | 1.0000 | 3.007 | 0.3000 |
| opt1-t4 | err20 | full-driver | 0.50 | 10 | 10 | 1.0000 | 1.0000 | 3.056 | 0.0000 |
| opt1-t4 | err20 | full-driver | 0.70 | 10 | 10 | 1.0000 | 1.0000 | 3.056 | 0.0000 |

Reference (section 2.3): wedges 9 of 10 and drivers 10 of 10 at each distance. With the radar speed each table passes each control shot. With `err20` the 10 drivers of the set keep today's pattern (their club speed with the error is 30.6 m/s or more); a driver of 29 m/s with an error of −14 % or more would get 4400 us: not in the set, not measured.

### 2.5 The middle steps alone

| variant | timing | radar_case | distance_m | shots | strict_pass | strict_share | loose_share | lowest_speed_95_mps | slowest_pass_mps |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| opt1-fix-4400x7 | radar | none | 0.50 | 100 | 72 | 0.7200 | 0.8400 | 32.88 | 9.326 |
| opt1-fix-4400x7 | radar | none | 0.70 | 100 | 75 | 0.7500 | 0.8000 | 27.34 | 9.94 |
| opt1-fix-2500x8 | radar | none | 0.50 | 100 | 58 | 0.5800 | 0.8200 | 32.88 | 10.4 |
| opt1-fix-2500x8 | radar | none | 0.70 | 100 | 46 | 0.4600 | 0.7800 | 32.88 | 17.51 |

| variant | timing | radar_case | distance_m | band_5_9 | band_9_13 | band_13_17 | band_17_21 | band_21_25 | band_25_29 | band_29_33 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| opt1-fix-4400x7 | radar | none | 0.50 | 0.0000 | 0.6429 | 1.0000 | 1.0000 | 0.7143 | 1.0000 | 0.7143 |
| opt1-fix-4400x7 | radar | none | 0.70 | 0.0000 | 0.6429 | 1.0000 | 1.0000 | 0.7857 | 0.9333 | 0.9286 |
| opt1-fix-2500x8 | radar | none | 0.50 | 0.0000 | 0.2143 | 0.5000 | 0.9286 | 0.7857 | 0.9333 | 0.7143 |
| opt1-fix-2500x8 | radar | none | 0.70 | 0.0000 | 0.0000 | 0.0000 | 0.7143 | 0.7143 | 0.9333 | 0.8571 |

| variant | timing | radar_case | distance_m | step_d_min | step_d_max | half_turn_share_min | half_turn_share_any | exposure_us | exposure_log2 | ambient_factor |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| opt1-fix-4400x7 | radar | none | 0.50 | 0.5337 | 3.39 | 0.0000 | 0.0000 | 26612 | -5 | 2.0000 |
| opt1-fix-4400x7 | radar | none | 0.70 | 0.5337 | 3.39 | 0.0000 | 0.0000 | 26612 | -5 | 2.0000 |
| opt1-fix-2500x8 | radar | none | 0.50 | 0.3032 | 1.926 | 0.0000 | 0.0000 | 17712 | -5 | 2.0000 |
| opt1-fix-2500x8 | radar | none | 0.70 | 0.3032 | 1.926 | 0.0000 | 0.0000 | 17712 | -5 | 2.0000 |

## 3. Failure classes: images or analysis

The 25 failed chips of `opt1-t3x4` with the exact radar speed (12 at 0.5 m, 13 at 0.7 m), from `shots.csv` and the truth of each record (the images of the ball in each camera that are fully inside the image, and of these the images separate from the image before them and from the ball at rest):

| Class | 0.5 m | 0.7 m | What the truth shows | Cause |
| --- | --- | --- | --- | --- |
| `few_ball_images` with the reason `unused-on-path` | 5 (records 7, 9, 17, 26, 90) | 6 (7, 17, 21, 26, 58, 90) | 2 to 5 separate images fully inside each camera, and 1 or 2 images that the top edge of the image cuts. VLA 41 to 44 degrees. | Analysis. The image that the frame cuts is an image on the path that no selected flash explains; the associate step sets `unused-on-path` and the values are `estimated` (vision design section 8.8: this reason is a cause of the detector, #100). The values are inside the targets in 10 of these 11 shots (loose pass). Needed change: an image that touches the frame edge, on the line of the other images and at the time of the next flash, is explained (or is not a detection). |
| No line, one camera or no camera | 5 (21, 22, 58, 61, 99) | 3 (22, 61, 99) | 3 or 4 separate images fully inside each camera; record 99 at 0.7 m has 5 in each camera. VLA 43 to 45 degrees. | Images at the limit, and analysis. The ball leaves the view after 3 or 4 images; the associate step gives `no-line` / `ball_not_found` in one camera. With 3 or more separate images in each camera the line exists in the images; record 99 at 0.7 m (5 images in each camera, today's pattern, also a failure of the reference row) is a fault of the analysis. Not proved further (no fit of the true positions). |
| HLA `estimated` only | 2 (60, 65) | 3 (2, 60, 79) | 2 to 5 separate images. | Images (the path): BS and VLA are `measured`; the uncertainty of the HLA is more than the limit of 0.25 degrees (`flopshot.analysis.quality.LIMITS`). Example, the same shots with 5 × 7500 us at 0.7 m: 4 positions over 0.13 m of path give σ(HLA) 0.41 to 0.49 degrees, and the error of the HLA is 0.01 to 0.05 degrees. A longer path (8 × 8500 us) fixes it for the slow chips. The uncertainty model is possibly too conservative (z of the HLA below 0.2 in these shots): a check of it is a question for the analysis, not for the pattern. |
| `launch-at-flash` | 0 | 1 (85) | 5 separate images in each camera | Analysis rule (section 8.8 of the vision design): an image near the ball at rest keeps the status `estimated`. |

24 of the 25 have a VLA of 38 degrees or more (one, record 85, 30.8 degrees). The same steep chips fail with each pattern of the screening: the ceiling of a table with these patterns is approximately 90 of 100 at each distance (10 chips at each distance fail with each screened pattern).

The fallback `absent-slowest` with a microphone start (`mic`): 67 (0.5 m) and 72 (0.7 m) of the 100 chips fail with `few_ball_images` and the reasons `rival launch-at-flash`, with the values inside the targets (loose 87 and 96 of 100). All flashes are after the impact, the first one 3200 us after it, and the first image of a slow ball is near the position at rest: the analysis cannot tell whether flash 1 lit the ball at rest, and the rule keeps the status `estimated`. Cause: analysis. The record has `mic_us`; the impact is before the first flash. Needed change: when the impact time of the microphone (or the trigger source `mic`) is before the first flash, flash 1 lit a moving ball, and the reason `launch-at-flash` does not apply. Note: in the study sessions of the timing `mic` the record still has the trigger `radar` and a camera trigger before the impact (the common code changes only the flash times); a real microphone start has other values.

Gravity over a long pattern (issue #286, vision design section 8.4): the fit of the analysis has gravity (`BallFit.gravity` true). The chips that pass with 8 × 8500 us (59.5 ms) have the errors of the other chips; no failure class comes from gravity.

## 4. Spin, trigger, exposure, strobe limits

### 4.1 Spin (calculation)

The turn of the ball between two flashes is `spin × interval`. For the chips of the set the spin is 102 to 219 rpm for each m/s of ball speed, thus the turn in one interval is 6 × (rpm per m/s) × ball diameter × step = 26 to 56 degrees for each ball diameter of step. A half turn needs a step of 3.2 ball diameters or more.

- `opt1-t3x4`, `opt1-t3`, `opt1-t4` with the radar speed: no chip turns more than a half turn (`half_turn_share_any` 0). The largest turn is 134 degrees (exact) and 160 degrees (`err20`), with 4400 us at 27 to 28 m/s.
- The fallback `absent-slowest`: 41 of 100 chips (8500 us) and 27 of 100 (7500 us) turn more than a half turn: the fast chips.
- Full wedges (up to 9918 rpm): with 4400 us, 4 of the 10 control wedges (club speed 16.8 m/s to 23.8 m/s) turn 226 to 262 degrees (`opt1-t3x4`, `opt1-t3`). `opt1-t4` gives 2500 us to the club speeds 20 m/s to 25 m/s: 1 of 10 (the wedge of 16.8 m/s club speed, 262 degrees) with the exact speed, 3 of 10 with `err20`. Today: 105 degrees at most. A marked-ball spin (Vision 8) of these wedges is then not certain. A table that keeps each full wedge below a half turn needs an interval of 3000 us or less (180 degrees at 10 000 rpm) for each club speed of a full wedge (approximately 15 m/s and more), thus also for the fast chips: a fourth step for the chips of 12 to 15 m/s club speed with 4400 us and 2500 us above it would do it; this was not measured.
- Drivers: no change (today's pattern).

### 4.2 Trigger

With the radar start the first flash is 1850 us to 3400 us before the impact (contract section 2). With the steps of 4400 us and 8500 us only the first flash is before the impact (the image of the ball at rest); the first image of the moving ball is 1000 us to 6650 us after the impact. With the microphone starts all flashes are after the impact (section 3: `launch-at-flash`).

### 4.3 Exposure (#222)

The app sets the exposure before the shot from the flash settings (`flopshot.core.exposure.min_exposure_us`: `flash_delay_us + (flash_count − 1) × flash_period_us + flash_width_us`, then the smallest integer `log2 s` step that contains it). The firmware selects the step after the trigger, thus the exposure must contain the longest pattern of the table and of the fallbacks, for every shot:

| Variant | Longest pattern | Exposure | Step | Ambient light against today |
| --- | --- | --- | --- | --- |
| today | 8 × 1750 us | 12 462 us | 2^-6 s (15 625 us) | 1 |
| `opt1-t3` | 5 × 7500 us | 30 212 us | 2^-5 s (31 250 us) | 2 |
| `opt1-t3x4`, `opt1-t4` | 8 × 8500 us | 59 712 us | 2^-4 s (62 500 us) | 4 |

A full swing gets 2 or 4 times the ambient light of today in its images. The synthetic sets have no ambient light that depends on the exposure: the effect is not measured. The fallback `today` does not change the exposure; `slowest` does not either (it is a step of the table).

### 4.4 Strobe limits

Each pattern of each variant has 8 flashes or fewer, 1750 us or more apart, and 59.5 ms or less from the first to the last flash: in the range of `docs/safety.md` section 2.4, and in the firmware limits (16 flashes, 400 us, 500 ms; `flash_period_us` up to 100 000 us). No new calculation is necessary. For information, `hardware/timing-strobe-board/generator/eye_safety_shot_pattern.py` (not changed) with the steps:

| Pattern | Retina, one flash of 52 us at 100 mm | Retina, the train at 100 mm (52 us) | Current of the last flash, 12 us, worst case | Bank 0.1 V from full after the shot (12 us, worst case) |
| --- | --- | --- | --- | --- |
| 8 × 8500 us | 2.20 % | 0.09 % (59.6 ms) | 95.4 % | 91 ms |
| 5 × 7500 us | 2.20 % | 0.09 % (30.1 ms) | 96.6 % | 79 ms |
| 7 × 4400 us | 2.20 % | 0.14 % (26.5 ms) | 94.6 % | 101 ms |
| 8 × 2500 us | 2.20 % | 0.22 % (17.6 ms) | 93.2 % | 114 ms |
| 8 × 1750 us (today) | 2.20 % | 0.29 % (12.3 ms) | 92.8 % | 117 ms |

One flash stays the largest result for the retina; the long intervals give the bank more time between the flashes.

## 5. What option 1 needs

### 5.1 Firmware (#99)

The firmware has no speed measurement today. `software/firmware/main/radar_dsp.h` has detection v0: the signal power of 5 ms blocks against the noise floor ("more signal power than usual, not a club"). It gives no frequency and no speed. Option 1 needs:

1. **A club speed before the first flash.** The trigger comes from the radar detection, and the first flash is 1850 us to 3400 us before the impact; the speed must be known before it. The method of the host (vision design section 8.10) uses about 20 ms of club data before the impact (2 ms Hann windows every 0.25 ms, the fastest strong peak, then a fit of the pass-by model with V, t0 and d). The firmware would need the same in real time on the samples before the trigger: approximately 15 ms to 20 ms of data, which end 2 ms to 3.5 ms before the impact, and the calculation must end before the first flash.
2. **Why a fit and not one frequency.** The radar sees only the radial part of the club speed. With the placement of the study (the radar 0.18 m to 0.23 m ahead of the ball and 0.49 m to 0.68 m to the side), at the impact it is 0.32 to 0.35 of the speed (55 Hz for each m/s at 0.5 m, 51 Hz at 0.7 m); 10 ms before the impact of a club of 12 m/s it is approximately 0.52. A conversion of one frequency with a fixed factor gives errors of 20 % to 50 %. The host fit, with the full data, has the club inside 3 % in 67 to 91 of 100 synthetic swings of 25 m/s to 50 m/s, and a bias of −6.8 % to +2.5 % from the swing model (the club is a "sanity check" in section 8.10). For a real-time version ±10 % is a target that needs a measurement; ±20 % is a realistic first value. The tables of this option change 1 chip of 100 with ±20 %.
3. **"Weak or absent"**, a proposal: no track of 8 points or more at 12 dB above the noise in the club window, a frequency below 300 Hz (the lower limit of the host method: static reflectors and the DC offset), a fit with a residual of more than 250 Hz or a distance outside 0.25 m to 1.5 m, or a trigger from the microphone. A chip club below approximately 5.5 m/s (0.5 m) to 6 m/s (0.7 m) gives a frequency below 300 Hz and no speed: the slowest chips (5 m/s to 6 m/s club speed) are exactly the shots that get the fallback. The synthetic radar of the sets is a toy signal (constant tones); a real radar signal of slow swings does not exist yet. Whether the radar detection v0 triggers for a slow chip at all is not known.
4. **A table setting** instead of `flash_count` and `flash_period_us`: up to 4 steps of (upper club speed limit, count, period), and the fallback pattern(s). The safety checks of the firmware (16 flashes, 400 us, 500 ms) apply to each step and each fallback.
5. **The fallback.** The data of section 2.3 give a rule with two cases: with a radar trigger and no speed, the slowest step (a real full swing gives a strong fast club signal, thus a radar trigger without a speed is most probably a slow swing; chips 74 and 71 of 100 against 38 and 23 with today's pattern); with a microphone trigger, today's pattern (or the fixed-unequal pattern of option 2): the slow pattern with a microphone start gives 11 and 10 of 100 strict (analysis rule, section 3), and with a radar start it fails full swings (section 2.3; full swings with a microphone start were not measured). This rule is a proposal: it uses the rows of two fallbacks; the case "radar trigger, no speed, full swing" (0 of 10 drivers) is the risk.
6. The safety logic of the strobe does not change.

### 5.2 Controller link (`software/docs/controller-link.md`)

- Section 7.7 (settings): a table of steps (for example `flash_steps` = `12:8:8500,25:7:4400,inf:8:1750`) and the fallbacks (`flash_fallback_radar`, `flash_fallback_mic`), with their ranges. `flash_count` and `flash_period_us` stay for the case without a table.
- The `shot` record: the club speed that the firmware used (`radar_club_mps`, or null), the selected step (`flash_step`, or the name of the fallback) and the reason of a fallback. The flash times are already in the record (`flash_us`).

### 5.3 Shot record format (`software/docs/shot-record-format.md`)

- No change for the flash times: `cameras.<x>.frames[].flash_us` of section 5.4 has the times of each shot, and the analysis reads them (the runs of this option used 4400 us, 7500 us and 8500 us without a change of the analysis).
- New fields from 5.2 in `controller_record` (the selected step, the club speed, the fallback reason), for the benchmark and the diagnosis.

### 5.4 App (#222)

- The exposure rule must use the longest pattern of the table and of the fallbacks (section 4.3), not `flash_count` and `flash_period_us`. The step is 2^-4 s (`opt1-t3x4`) or 2^-5 s (`opt1-t3`) for every shot.
- The settings page: the table, with the check of the exposure for the longest step.

### 5.5 Analysis (no change made)

- Used as it is. The study shows three limits (section 3): an image cut by the frame edge gives `unused-on-path` (11 chips); the rule `launch-at-flash` with a microphone start (67 to 72 chips of the fallback with `mic`); the uncertainty of the HLA with few positions (5 chips; possibly too conservative).

### 5.6 Issue #42

Option 1 needs none of the parts of #42: one frame (`frames` = 1, no `frame_period_us`), equal intervals (no `flash_offsets_us`), one camera trigger (no `camera_trigger_us` list, no `frame_flash_us`). If the fallback is the fixed-unequal pattern of option 2, that fallback needs `flash_offsets_us`.

## 6. Load of the computer

The agents of option 2 and option 3 used the computer at the same time. The load average (4 cores) was 13 to 27 during the screening and the runs, and 4 to 7 at the end. The pass numbers do not depend on the load: the render and the analysis are deterministic, and the rows of the final runs are equal to the rows of the screening (2388 of 2388 shot rows, also the screening slices with other neighbour records). The times are possibly wrong because of the load and are not reported as results: one session of 100 shots took approximately 4 to 10 minutes of render.

## 7. What is not done

- The fallback `absent-fixed-unequal`: measured by the agent of option 2 (this option did not run it). `absent-today` is the reference row (not run again).
- `opt1-t4`: the fallback `absent-slowest` with the microphone starts (it has the pattern of `opt1-t3x4`).
- The proof "the true image positions through the fit" for the class "no line" (section 3): only the truth count of the images was done.
- A table that keeps each full wedge below a half turn (section 4.1).
- A full benchmark of the full swings (10 shots of each control set only). No driver of the set got a slower step with `err20`.
- The effect of the ambient light of a longer exposure (not in the synthetic sets).
- A real radar signal of a slow swing: the realism of a club speed before the impact is a judgement from the documents (section 5.1), not a measurement.
