# Flash pattern study: option 3, two frames for each shot

Written by the build agent of option 3 (Claude Code), 16 December 2026, for issues #98 and #286 (and #42). The contract is `../contract.md`. The code is `flopshot.synth.study.flashpattern.opt3` (`opt3.py`) with the common code (`common.py`, no change). The tables of this folder come from the command:

    cd software/host
    uv run python -m flopshot.synth.study.flashpattern opt3 --work <folder out of the repository> --workers 2

Analysis 0.7.2, settings 0.8.0, detector classic 1.6.1 (all shots). Unit: profile `measured`, image scale 1.0. All numbers in this report come from this agent. The load of the computer was high (section 6).

## 0. The prototype: how the numbers of two frames are made

The owner decided a study prototype, not product support. The generator, the record writer and the app have one frame for each shot. The hook `render_and_analyse` of `opt3.py` makes a real two-frame record from outside, without a change in `flopshot.synth.session`, `flopshot.sim`, the record format code or `flopshot.analysis`:

1. **Render.** Each frame of a shot is rendered as a one-frame synthetic session: the same shot (`ShotSpec`), the same unit, the flashes of that frame. Frame 0 has the noise seed of the one-frame session of the contract; frame 1 a seed made from it (`frame_seed`). The ball at rest is in a frame only if a flash of that frame comes before the launch (the render does this itself). The rendered frame records are in a cache that the variants share (`render_frames`, key `record_key`): for example frame 0 of the pattern of today in the hybrid is rendered once.
2. **Join.** For each shot, the record of frame 0 gets a second `FrameRecord` (`frame` = 1) in each camera, with the image and `flash_us` of the frame-1 record. The controller record gets `camera_trigger_us` and `frame_flash_us` with two values. This is the form of shot record format section 5.4 and controller link section 7.7 for two camera triggers (`join_frames`).
3. **Analysis.** `flopshot.analysis.analyse_record` with the input of the benchmark (`resolve_analysis("auto")`, the calibration provider of the synthetic sessions).

**The analysis reads two frames without a change.** Step 1 detects each frame of each camera; step 2 (`associate`) associates each frame alone with its own flashes (`record_flashes` gives the flashes of each frame); the moving images of all frames go to the position and fit steps with their absolute flash times (vision-design.md sections 6.3, 8.2, 8.4). Thus all numbers of the two-frame variants are numbers of the real union of the two frames through the analysis of today, not a pixel-wise maximum of the two images. The cheap check with a pixel-wise maximum was not necessary and was not done.

Checks of the prototype:

- Frame 0 alone through the hook gives the values of the reference row to 7 digits (records 49, 57 and 61, chips, 0.5 m, radar start, the pattern of today): the render and the analysis of the hook are the same as those of the common code.
- The hybrid with the exact radar speed gives 69 and 71 strict passes. The selection of each shot from the rows of `opt3-always-p16` and of the reference (same images) gives the same sums (section 1).

Limits of the prototype:

- The generator has no ambient light. The total exposure of two frames (twice the step of today) is not in the images. The exposure of the camera is not rendered at all.
- The second frame comes from a second session with the same shot. The controller records of the two sessions are the same except the trigger and the flashes. The camera timing (readout, frame delay, the minimum time between two triggers) is not modelled.
- The radar speed of the hybrid comes from the radar model of the contract (section 3), not from the radar data.

## 1. The variants, and why

### 1.1 Screening (not the tables of the contract)

Screening on 25 chips (each 4th shot of the set: 5.2 m/s to 32.2 m/s), radar start, 0.5 m and 0.7 m, with the hook. Strict passes of 25. The reference row on the same 25 shots: 9 (0.5 m) and 5 (0.7 m).

| Candidate | Frame 0 (us from the first flash) | Frame 1 | Period (us) | 0.5 m | 0.7 m | Result |
| --- | --- | --- | --- | --- | --- | --- |
| 4 x 4000, period 20 000 | 0 4000 8000 12000 | 4 x 4000 | 20 000 | 14 | 12 | Selected as `opt3-always-p20` |
| 4 x 4000, period 16 000 | 0 4000 8000 12000 | 4 x 4000 | 16 000 | 15 | 17 | Selected as `opt3-always-p16` |
| 3 x 7000 | 0 7000 14000 | 3 x 7000 | 16 000 | 14 | 11 | Fast shots: only 2 moving images, the HLA is `estimated` |
| 5 x 3000 | 0 3000 ... 12000 | 5 x 3000 | 16 000 | 14 | 12 | Slow shots worse (images overlap more) |
| 6 x 2500 | 0 2500 ... 12500 | 6 x 2500 | 16 000 | 14 | 11 | Slow shots worse |
| 4 x 2500 (exposure 2^-7 s) | 0 2500 5000 7500 | 4 x 2500 | 16 000 | 8 | 11 | A frame of 7712 us (half the ambient light), see section 4.5 |
| Today + 4 x 4000 | 8 x 1750 | 4 x 4000 | 20 000 | 10 | 8 | 12 flashes; the dense frame 0 hurts the slow shots |
| Frame 0 alone (control) | 0 4000 8000 12000 | none | - | 8 | 3 | What the second frame adds: +7 and +14 |
| One frame of 8 x 4000 (control) | 0 4000 ... 28000 | none | - | 17 | 18 | The same flashes as `opt3-always-p16` in one exposure |

Why 4 x 4000 in each frame: the step in a frame is 0.49 ball diameters at 5 m/s and 3.1 at 33 m/s; the exposure of each frame (12 212 us) has the step 2^-6 s of today; 8 flashes 4000 us apart are in the range of docs/safety.md section 2.4. Shorter intervals make the images of slow shots overlap more; 3 flashes in a frame leave fast shots with 2 moving images.

### 1.2 The variants of the tables

| Variant | Pattern | Why |
| --- | --- | --- |
| `opt3-always-p16` | Two frames, each 4 flashes 4000 us apart, frame period 16 000 us. No radar speed. | The best `always` variant. Its flash times are 8 flashes 4000 us apart: the gap from the last flash of frame 0 to the first flash of frame 1 is also 4000 us. |
| `opt3-always-p20` | The same, frame period 20 000 us. | The first frame period of the contract. |
| `opt3-hybrid-p16` | Club speed below 24 m/s: `opt3-always-p16`; faster: one frame with the pattern of today. | The hybrid of the owner. The fallback `slowest` is `opt3-always-p16`; the fallback `fixed-unequal` is the pattern `opt2-mix8` in one frame (set in the join step; not run here, option 2 measured it). |
| `opt3-oneframe-8x4000` | One frame, 8 flashes 4000 us apart. | A control, not an option: the flash times of `opt3-always-p16` in one exposure (28 212 us, step 2^-5 s). It shows what the second camera trigger adds. |

The limit of the hybrid (24 m/s club speed) comes from the shots of `opt3-always-p16` and of the reference row: for each limit L, each shot takes the result of `opt3-always-p16` if its club speed is below L, else the result of the reference row. Sum of the strict passes of the two distances: L = 15 m/s: 103; 20: 123; 22: 135; 23: 137; **24: 140**; 25: 139; 28: 136; 40 (all two frames): 132. The limit is selected on the same shots that measure it: the hybrid numbers are possibly a little optimistic.

## 2. The tables of section 6

Chips, radar start (`opt3-hybrid-p16` with the three radar cases):

| variant | timing | radar_case | distance_m | shots | strict_pass | strict_share | loose_share | lowest_speed_95_mps | slowest_pass_mps |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| opt3-always-p16 | radar | none | 0.50 | 100 | 65 | 0.6500 | 0.9100 | 32.88 | 7.661 |
| opt3-always-p16 | radar | none | 0.70 | 100 | 67 | 0.6700 | 0.9500 | - | 9.94 |
| opt3-always-p20 | radar | none | 0.50 | 100 | 64 | 0.6400 | 0.9400 | 32.88 | 7.661 |
| opt3-always-p20 | radar | none | 0.70 | 100 | 54 | 0.5400 | 0.9300 | 32.88 | 9.94 |
| opt3-hybrid-p16 | radar | exact | 0.50 | 100 | 69 | 0.6900 | 0.9100 | 32.88 | 7.661 |
| opt3-hybrid-p16 | radar | exact | 0.70 | 100 | 71 | 0.7100 | 0.9500 | 32.88 | 9.94 |
| opt3-hybrid-p16 | radar | err10 | 0.50 | 100 | 69 | 0.6900 | 0.9100 | 32.88 | 7.661 |
| opt3-hybrid-p16 | radar | err10 | 0.70 | 100 | 70 | 0.7000 | 0.9500 | 32.88 | 9.94 |
| opt3-hybrid-p16 | radar | err20 | 0.50 | 100 | 66 | 0.6600 | 0.9100 | 32.88 | 7.661 |
| opt3-hybrid-p16 | radar | err20 | 0.70 | 100 | 70 | 0.7000 | 0.9500 | 32.88 | 9.94 |
| opt3-oneframe-8x4000 | radar | none | 0.50 | 100 | 70 | 0.7000 | 0.8600 | 32.88 | 11.32 |
| opt3-oneframe-8x4000 | radar | none | 0.70 | 100 | 73 | 0.7300 | 0.7800 | 32.88 | 9.94 |

Strict share in each speed band (14 or 15 shots in each band):

| variant | timing | radar_case | distance_m | band_5_9 | band_9_13 | band_13_17 | band_17_21 | band_21_25 | band_25_29 | band_29_33 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| opt3-always-p16 | radar | none | 0.50 | 0.2667 | 0.6429 | 1.0000 | 0.5714 | 0.5000 | 0.7333 | 0.8571 |
| opt3-always-p16 | radar | none | 0.70 | 0.0000 | 0.5000 | 1.0000 | 1.0000 | 0.7857 | 0.8667 | 0.5714 |
| opt3-always-p20 | radar | none | 0.50 | 0.4000 | 0.6429 | 1.0000 | 0.1429 | 0.5000 | 0.9333 | 0.8571 |
| opt3-always-p20 | radar | none | 0.70 | 0.0000 | 0.5714 | 1.0000 | 0.9286 | 0.5714 | 0.2667 | 0.5000 |
| opt3-hybrid-p16 | radar | exact | 0.50 | 0.2667 | 0.6429 | 1.0000 | 0.5714 | 0.5000 | 1.0000 | 0.8571 |
| opt3-hybrid-p16 | radar | exact | 0.70 | 0.0000 | 0.5000 | 1.0000 | 1.0000 | 0.7857 | 0.8667 | 0.8571 |
| opt3-hybrid-p16 | radar | err10 | 0.50 | 0.2667 | 0.6429 | 1.0000 | 0.5714 | 0.5000 | 1.0000 | 0.8571 |
| opt3-hybrid-p16 | radar | err10 | 0.70 | 0.0000 | 0.5000 | 1.0000 | 1.0000 | 0.7143 | 0.8667 | 0.8571 |
| opt3-hybrid-p16 | radar | err20 | 0.50 | 0.2667 | 0.6429 | 1.0000 | 0.5714 | 0.5000 | 0.8000 | 0.8571 |
| opt3-hybrid-p16 | radar | err20 | 0.70 | 0.0000 | 0.5000 | 1.0000 | 1.0000 | 0.7143 | 0.8667 | 0.8571 |
| opt3-oneframe-8x4000 | radar | none | 0.50 | 0.0000 | 0.4286 | 1.0000 | 1.0000 | 0.7857 | 0.8667 | 0.8571 |
| opt3-oneframe-8x4000 | radar | none | 0.70 | 0.0000 | 0.5000 | 1.0000 | 1.0000 | 0.7857 | 1.0000 | 0.8571 |

Reference row (radar start, from `../reference/summary.csv`): strict share 0.38 (0.5 m) and 0.23 (0.7 m); bands 0.5 m: 0, 0, 0, 0.43, 0.36, 1.0, 0.86; 0.7 m: 0, 0, 0, 0, 0, 0.73, 0.86.

Fallbacks of the hybrid (the cases without a radar speed):

| Case | Pattern | Numbers |
| --- | --- | --- |
| `absent-today` | The pattern of today for each shot | The reference row: 0.38 (0.5 m), 0.23 (0.7 m). Not run again. |
| `absent-slowest` | Two frames for each shot | The rows of `opt3-always-p16`: 0.65 and 0.67 (radar start), and the microphone starts below. Not run again. |
| `absent-fixed-unequal` | The pattern of option 2 | Not run. The main session joins the numbers of option 2. |

Microphone starts, `opt3-always-p16` (all flashes after the impact):

| variant | timing | radar_case | distance_m | shots | strict_pass | strict_share | loose_share | lowest_speed_95_mps | slowest_pass_mps |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| opt3-always-p16 | mic | none | 0.50 | 100 | 18 | 0.1800 | 0.9200 | - | 6.137 |
| opt3-always-p16 | mic | none | 0.70 | 100 | 23 | 0.2300 | 0.9300 | - | 8.257 |
| opt3-always-p16 | mic-late | none | 0.50 | 100 | 50 | 0.5000 | 0.7700 | 32.88 | 7.376 |
| opt3-always-p16 | mic-late | none | 0.70 | 100 | 54 | 0.5400 | 0.8300 | 32.88 | 8.742 |

| variant | timing | radar_case | distance_m | band_5_9 | band_9_13 | band_13_17 | band_17_21 | band_21_25 | band_25_29 | band_29_33 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| opt3-always-p16 | mic | none | 0.50 | 0.2000 | 0.0714 | 0.0000 | 0.0714 | 0.1429 | 0.3333 | 0.4286 |
| opt3-always-p16 | mic | none | 0.70 | 0.2667 | 0.1429 | 0.0000 | 0.0714 | 0.1429 | 0.3333 | 0.6429 |
| opt3-always-p16 | mic-late | none | 0.50 | 0.2000 | 0.3571 | 0.4286 | 0.9286 | 0.5714 | 0.5333 | 0.5000 |
| opt3-always-p16 | mic-late | none | 0.70 | 0.1333 | 0.5714 | 0.7143 | 0.7143 | 0.4286 | 0.7333 | 0.5000 |

Reference row: `mic` 0.44 and 0.33, `mic-late` 0.33 and 0.47.

Step, spin, exposure and flashes (the same for both distances):

| variant | timing | radar_case | distance_m | step_d_min | step_d_max | half_turn_share_min | half_turn_share_any | exposure_us | exposure_log2 | ambient_factor | flash_count_max | gap_min_us | span_us | in_safety_2_4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| opt3-always-p16 | radar | none | 0.50 | 0.4852 | 3.082 | 0.0000 | 0.0000 | 12212\|12212 | -6\|-6 | 2.0000 | 8 | 4000 | 28000 | yes |
| opt3-always-p16 | mic | none | 0.50 | 0.4852 | 3.082 | 0.0000 | 0.0000 | 12212\|12212 | -6\|-6 | 2.0000 | 8 | 4000 | 28000 | yes |
| opt3-always-p16 | mic-late | none | 0.50 | 0.4852 | 3.082 | 0.0000 | 0.0000 | 12212\|12212 | -6\|-6 | 2.0000 | 8 | 4000 | 28000 | yes |
| opt3-always-p20 | radar | none | 0.50 | 0.4852 | 3.082 | 0.0000 | 0.0000 | 12212\|12212 | -6\|-6 | 2.0000 | 8 | 4000 | 32000 | yes |
| opt3-hybrid-p16 | radar | exact | 0.50 | 0.4852 | 2.57 | 0.0000 | 0.0000 | 12212\|12212 | -6\|-6 | 2.0000 | 8 | 1750 | 28000 | yes |
| opt3-hybrid-p16 | radar | err10 | 0.50 | 0.4852 | 2.399 | 0.0000 | 0.0000 | 12212\|12212 | -6\|-6 | 2.0000 | 8 | 1750 | 28000 | yes |
| opt3-hybrid-p16 | radar | err20 | 0.50 | 0.4852 | 2.843 | 0.0000 | 0.0000 | 12212\|12212 | -6\|-6 | 2.0000 | 8 | 1750 | 28000 | yes |
| opt3-oneframe-8x4000 | radar | none | 0.50 | 0.4852 | 3.082 | 0.0000 | 0.0000 | 28212 | -5 | 2.0000 | 8 | 4000 | 28000 | yes |

Control sets (10 shots each, radar start):

| variant | timing | radar_case | set | distance_m | shots | strict_pass | strict_share | loose_share |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| opt3-always-p16 | radar | none | full-wedges | 0.50 | 10 | 9 | 0.9000 | 1.0000 |
| opt3-always-p16 | radar | none | full-wedges | 0.70 | 10 | 9 | 0.9000 | 1.0000 |
| opt3-always-p16 | radar | none | full-driver | 0.50 | 10 | 9 | 0.9000 | 1.0000 |
| opt3-always-p16 | radar | none | full-driver | 0.70 | 10 | 10 | 1.0000 | 1.0000 |
| opt3-hybrid-p16 | radar | exact | full-wedges | 0.50 | 10 | 9 | 0.9000 | 1.0000 |
| opt3-hybrid-p16 | radar | exact | full-wedges | 0.70 | 10 | 10 | 1.0000 | 1.0000 |
| opt3-hybrid-p16 | radar | exact | full-driver | 0.50 | 10 | 10 | 1.0000 | 1.0000 |
| opt3-hybrid-p16 | radar | exact | full-driver | 0.70 | 10 | 10 | 1.0000 | 1.0000 |
| opt3-hybrid-p16 | radar | err20 | full-wedges | 0.50 | 10 | 9 | 0.9000 | 1.0000 |
| opt3-hybrid-p16 | radar | err20 | full-wedges | 0.70 | 10 | 10 | 1.0000 | 1.0000 |
| opt3-hybrid-p16 | radar | err20 | full-driver | 0.50 | 10 | 10 | 1.0000 | 1.0000 |
| opt3-hybrid-p16 | radar | err20 | full-driver | 0.70 | 10 | 10 | 1.0000 | 1.0000 |

Reference row on the control sets: `full-wedges` 0.9 and 0.9, `full-driver` 1.0 and 1.0. The failure of `opt3-always-p16` on `full-driver` at 0.5 m is a ball of 60 m/s: in 4000 us it moves 0.24 m, the frame has few images and the HLA uncertainty is more than the limit of `measured` (0.25°). The hybrid gives the pattern of today to all full swings of the driver.

`variants.csv`:

| variant | frames | flash_count_max | gap_min_us | span_us | in_safety_2_4 | exposure_us | exposure_log2 | ambient_factor | extra_delay_us | pattern |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| opt3-always-p16 | 2 | 8 | 4000 | 28000 | yes | 12212\|12212 | -6\|-6 | 2.0000 | 0 | 0 4000 8000 12000\|16000 20000 24000 28000 |
| opt3-always-p20 | 2 | 8 | 4000 | 32000 | yes | 12212\|12212 | -6\|-6 | 2.0000 | 0 | 0 4000 8000 12000\|20000 24000 28000 32000 |
| opt3-hybrid-p16 | 2 | 8 | 1750 | 28000 | yes | 12212\|12212 | -6\|-6 | 2.0000 | 0 | 24.0:0 4000 8000 12000\|16000 20000 24000 28000;inf:0 1750 3500 5250 7000 8750 10500 12250 |
| opt3-oneframe-8x4000 | 1 | 8 | 4000 | 28000 | yes | 28212 | -5 | 2.0000 | 0 | 0 4000 8000 12000 16000 20000 24000 28000 |

## 3. Failure classes: images or analysis

Failed chips by class, radar start and microphone starts (strict rule; `shots.csv`):

| Variant | Timing | Case | Distance | Pass | Two cameras, inside, only the HLA `estimated` | Two cameras, inside, all `estimated` (flash numbers not certain) | A `measured` value outside its target | Two cameras, outside or no value | One camera | No result |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| opt3-always-p16 | radar | none | 0.5 m | 65 | 6 | 20 | 3 | 0 | 1 | 5 |
| opt3-always-p16 | radar | none | 0.7 m | 67 | 14 | 14 | 1 | 1 | 0 | 3 |
| opt3-always-p20 | radar | none | 0.5 m | 64 | 15 | 15 | 1 | 0 | 0 | 5 |
| opt3-always-p20 | radar | none | 0.7 m | 54 | 23 | 15 | 2 | 1 | 1 | 4 |
| opt3-hybrid-p16 | radar | exact | 0.5 m | 69 | 5 | 17 | 3 | 0 | 1 | 5 |
| opt3-hybrid-p16 | radar | exact | 0.7 m | 71 | 10 | 14 | 1 | 1 | 0 | 3 |
| opt3-always-p16 | mic | none | 0.5 m | 18 | 7 | 67 | 1 | 2 | 0 | 5 |
| opt3-always-p16 | mic | none | 0.7 m | 23 | 5 | 65 | 0 | 4 | 0 | 3 |
| opt3-always-p16 | mic-late | none | 0.5 m | 50 | 11 | 13 | 8 | 4 | 4 | 10 |
| opt3-always-p16 | mic-late | none | 0.7 m | 54 | 16 | 13 | 10 | 4 | 1 | 2 |
| opt3-oneframe-8x4000 | radar | none | 0.5 m | 70 | 1 | 5 | 0 | 2 | 13 | 9 |
| opt3-oneframe-8x4000 | radar | none | 0.7 m | 73 | 1 | 1 | 0 | 1 | 15 | 9 |

The one-camera results of the reference (44 and 53) are nearly gone with two frames: the frame 1 images of a slow ball are apart from the images of frame 0.

The proofs use the truth of the rendered frames (comparison code: it reads `truth.json`; the analysis does not) and analyses of the same images with frame 0 alone and with both frames.

### 3.1 Only the HLA is `estimated` (images: the path is too short)

All three errors are inside the targets, and the ball speed and the VLA are `measured`. The HLA uncertainty of the analysis is more than 0.25° (the limit of `measured`, vision-design.md section 10.2). The HLA is the direction along the depth of the cameras. Its uncertainty decreases with the length of the path in the frames (speed x time).

Analyses of 0.7 m, `opt3-always-p16`, radar start (HLA uncertainty; HLA error):

| Ball speed (m/s) | Frame 0 alone | Both frames |
| --- | --- | --- |
| 5.4 | no HLA | 1.16°; error 0.50° |
| 6.1 | no HLA | 0.64°; error 0.32° |
| 7.7 | 2.70° (`estimated`); 0.06° | 0.37°; 0.03° |
| 8.4 | 2.27°; 0.04° | 0.31°; 0.006° |
| 9.3 | 2.35°; 0.05° | 0.32°; 0.004° |
| 10.4 | 1.86°; 0.05° | 0.25°; 0.03° |
| 12.4 | 0.94°; 0.04° | 0.20° (`measured`, pass) |
| 16.2 | 0.63°; 0.02° | 0.15° (`measured`, pass) |

- The second frame makes the HLA uncertainty 4 to 7 times smaller. Below approximately 10 m/s at 0.7 m (approximately 7.5 m/s at 0.5 m) it stays more than 0.25°: in 28 ms the ball moves less than 0.3 m. This is a limit of the images (the time of the pattern), not a fault of the analysis.
- On these synthetic images (a perfect calibration) the true HLA errors from 7.7 m/s are 8 to 70 times less than the uncertainty (at 5.4 m/s and 6.1 m/s, 2 times less). With a different uncertainty model the status changes; this study does not propose that change.
- At 0.5 m and 18 m/s to 27 m/s the same class occurs when frame 1 has no ball image: frame 0 has 3 moving images (today: 6), HLA uncertainty 0.28° to 0.36°. The hybrid gives these shots (club speed 24 m/s or more) the pattern of today.

### 3.2 All three `estimated`: the flash numbers are not certain

The cause `few_ball_images` with the reasons of the associate step `rival`, `unused-on-path`, `launch-at-flash`. Three different cases:

1. **Slow shots (5 m/s to 10.7 m/s), images overlap in each frame.** The truth: in each frame, no moving image is apart from the other images (step 0.49 to 0.98 ball diameters); the two frames are apart. The overlap fit of the detector (#100) finds the images often enough for a loose pass (the errors are inside), but the flash numbers stay ambiguous in some shots. Cause: the images (the overlap) and the analysis (each frame is associated alone, so frame 1 cannot use the path of frame 0).
2. **0.5 m, 18 m/s to 27 m/s: frame 1 has one ball image at the edge of the view.** Proof: 10 such shots (records 49, 51, 52, 56, 62, 63, 71, 75, 77, 78) analysed with frame 0 alone: the same values, status `measured` for the speed and the VLA, and 4 strict passes (records 71, 75, 77, 78). With both frames: 0 passes, all values `estimated`, reasons `rival unused-on-path`. One image in a frame has no line (2 images are necessary), so the associate step cannot give it a flash number in its frame alone; it is an image on the path that is not used, and the step lowers the status. **Cause: the analysis.** Necessary change (not made): associate the frames of a shot together (the path of frame 0 gives the place and the flash number of the image of frame 1), or do not count a single image of a later frame on the path as evidence against the flash numbers (vision-design.md section 8.2, step 5). With this change the class goes to `measured` or to the HLA class 3.1.
3. **Microphone start (`mic`, first flash 3200 us after the impact).** 67 and 65 shots, reasons `rival launch-at-flash`. Frame 0 alone gives the same reasons (records 31, 34, 37, 40 at 0.5 m, 13.6 m/s to 16.2 m/s, checked). Without a ball at rest, the first image of 4 images 4000 us apart can be the ball at rest lit by one flash, and a second assignment of the flash numbers fits. The values are right (loose share 0.92 and 0.93). Cause: the analysis has no launch time: the impact time of the microphone needs the sound delay, which is not known yet (V5-T1, `sound_delay_us` is `None`); the pattern of today has more images in frame 0 and has this class less often (reference `mic` 0.44 and 0.33).

### 3.3 A `measured` value outside its target (analysis: gravity before the first image)

`mic-late` (first flash 8000 us after the impact): 8 shots (0.5 m) and 10 shots (0.7 m) from 5.2 m/s to 12 m/s have a VLA error of −0.50° to −0.82° with the status `measured`. Cause, in `flopshot.analysis.fit`: without a ball at rest the fit gives the velocity at the time of the first image, not at the launch (`t0_us` is the time of the first position). Gravity turns the path down by g·Δt/v in that time, and the uncertainty does not include it. Check: record 10 (7.66 m/s): g·8 ms/v = −0.59°, the error is −0.51°; record 4 (6.03 m/s): −0.75°, error −0.66°; record 13 (8.43 m/s): −0.53°, error −0.50°. The `mic` rows have the same effect at 13 m/s to 16 m/s (−0.10° to −0.13°, inside the target). This is not special to two frames; two frames give more slow shots with two cameras, so it is seen more. Necessary change (not made; issue #286 names section 8.4): give the velocity at the launch when the launch time is known from another source (the microphone with a known sound delay), or add the gravity turn to the uncertainty and the status. The 3 and 1 radar-start shots of this class (records 7, 12, 14 at 0.5 m, 17 at 0.7 m; 7 m/s to 9.7 m/s) have a ball at rest; their cause was not examined.

### 3.4 One camera, no result

1 to 5 shots per row (for example records 21, 22, 58, 61, 99 at 0.5 m: reasons `no-line no-launch`, or the ball near the edge). Not examined in detail.

### 3.5 What the second frame adds (the control `opt3-oneframe-8x4000`)

The same 8 flash times in one exposure give 70 and 73 strict passes, `opt3-always-p16` 65 and 67, the hybrid 69 and 71. Thus in this benchmark the second camera trigger does not give more strict passes than one long exposure with the same flashes. The differences:

- Two frames are better for the slowest shots: band 5–9 m/s at 0.5 m 0.27 (one frame 0.0), band 9–13 m/s 0.64 (0.43), and the loose share 0.91 and 0.95 (one frame 0.86 and 0.78; one frame has 13 and 15 one-camera results). In one frame the 8 images of a slow ball overlap in one region.
- One frame is better at 17–21 m/s at 0.5 m (1.0 against 0.57): with two frames these shots lose by class 3.2 case 2 (one image in frame 1) and class 3.1. The change of the analysis of class 3.2 case 2 would recover some of them.
- The ambient light is the same: two exposures of 2^-6 s or one of 2^-5 s give the factor 2.0 (section 4.4). The generator has no ambient light, so neither number includes it.

## 4. Spin, trigger, exposure, strobe limits

### 4.1 Step

The step of the ball between two images of a frame is 0.49 (5 m/s) to 3.08 (33 m/s) ball diameters. Frame 1 of `opt3-always-p16` begins 12.6 ms to 14.2 ms after the impact: a slow ball (5 m/s) has moved 63 mm to 71 mm (1.5 to 1.7 diameters): its images are apart from the images of frame 0 and from the ball at rest. The truth of the rendered frames: frame 1 has 3 or 4 ball images (fully in the image, in both cameras) up to 17 m/s at both distances; from 17 m/s to 33 m/s it has 0 to 2 images at 0.5 m and 0 to 4 images at 0.7 m (the view is larger).

### 4.2 Spin across the frame gap (calculation)

The spin rate of the chips set is 615 rpm to 6516 rpm (the brief gives up to 7260 rpm for the set of the pattern decision; at 7260 rpm a turn of 4000 us is 174°).

| Interval | Largest turn (6516 rpm) | Share of the chips with more than 180° |
| --- | --- | --- |
| Two flashes of one frame (4000 us) | 156° | 0 |
| Last flash of frame 0 to first flash of frame 1, period 16 000 us (4000 us) | 156° | 0 |
| The same, period 20 000 us (8000 us) | 313° | 0.34 |
| First flash of frame 0 to first flash of frame 1 (16 000 us) | 626° | 0.73 |
| The same (20 000 us) | 782° | 0.82 |

- Each pair of consecutive flashes of `opt3-always-p16` is 4000 us apart, also across the frames: for the spin of Vision 8 the pattern is 8 equal intervals. Each pair is usable (less than a half turn for all chips); at the largest rates of the brief (7260 rpm, 174°) the margin to a half turn is small.
- With the period 20 000 us the pair across the frames turns more than a half turn for a third of the chips: only the pairs inside one frame are usable.
- A pair that is many turns apart cannot be used alone; it can help only when the spin is already known approximately from a pair inside one frame.

### 4.3 Trigger

- Radar start: the first flash of frame 0 is 1.85 ms to 3.4 ms before the impact (1 flash before the impact, the ball at rest is in frame 0); frame 1 is all after the impact.
- `mic` and `mic-late`: all flashes after the impact. Is the second frame what saves a late start? Partly. With `mic-late` the strict share is 0.50 and 0.54 (reference 0.33 and 0.47): frame 1 gives slow shots images far from the start. With `mic` it is 0.18 and 0.23 (reference 0.44 and 0.33): class 3.2 case 3. Both are much less than the radar start (0.65 and 0.67), and `mic-late` has the `measured` VLA errors of class 3.3.

### 4.4 Exposure and ambient light

- Each frame: 200 + 12 000 + 12 = 12 212 us, step 2^-6 s (15 625 us), the step of today. Two frames: the ambient factor is 2.0 (two exposures of 15 625 us).
- The hybrid: 2.0 for the shots with a club speed below 24 m/s, 1.0 for faster shots. The two patterns of the hybrid have the same step (pattern of today 12 462 us, a frame of 4 x 4000 12 212 us): one camera exposure setting is correct for all shots.
- The exposure of frame 0 ends 375 us before the trigger of frame 1 (period 16 000 us) or 4375 us before it (20 000 us). The common code checks this (`pattern_problems`).
- One frame of 8 x 4000 (the control): 28 212 us, step 2^-5 s, ambient factor also 2.0. A two-frame pattern has less ambient light than one frame only if each frame is in a shorter step: for example 4 x 2500 in each frame (7712 us, step 2^-7 s, factor 1.0). That pattern gave 8 and 11 of 25 in the screening (fast shots lose the HLA with images 2500 us apart).

### 4.5 The minimum frame time of the cameras (not measured)

What is known:

- Shot record format section 5.7 and issue #42: approximately 8 ms to 10 ms between two frames; not measured.
- The cameras are U20CAM-9281M (USB 0C45:636D). Stream modes: MJPG 1280 x 800 up to 120 fps (8.3 ms for each frame), YUY2 1280 x 800 at 10 fps (the default mode). Two cameras on one USB host controller gave frames from both cameras only in MJPG 640 x 400 at 120 fps (capture-app-design.md section 7, measured 11 December 2026). Nothing is known about two triggers 16 ms apart in trigger mode.
- If the camera cannot start an exposure while it reads out the frame before, the minimum time between two triggers is the exposure (15.6 ms for the step 2^-6 s) plus the readout (8.3 ms at 120 fps, or more in a mode of fewer frames each second): approximately 24 ms or more. Then the periods 16 000 us and 20 000 us are not possible with the exposure of these patterns, and a frame of the step 2^-7 s is necessary (section 4.4: worse results).
- Issue #42 must measure the minimum time between two camera triggers that gives two frames, in trigger mode, with the video mode and the exposure step of the app, with both cameras on the computer. This option cannot be decided before that measurement.

### 4.6 Strobe limits

- `opt3-always-p16`: 8 flashes, 4000 us apart (the flash times are equal intervals also across the frames), span 28 000 us. In the range of docs/safety.md section 2.4 (8 flashes or fewer, 1500 us or more apart). The firmware rules of controller link section 7.7 for all flashes of the shot together: 8 of 16, gap 3988 us (400 us or more), span 28 ms (500 ms or less).
- `opt3-always-p20`: 8 flashes, the shortest interval 4000 us, span 32 000 us: in the range of section 2.4.
- `opt3-hybrid-p16`: each step is in the range (the pattern of today; 8 x 4000).
- No pattern of this option is outside the range of section 2.4, so the calculation is not necessary. The script was run for the exact pattern of `opt3-always-p16` (`python3 eye_safety_shot_pattern.py 8 4000`; the period 20 000 us has the same count with longer gaps, so this is the more severe calculation for it too):

      Pattern: 8 flashes, 4000 us start to start.
      width 12 us, 100 mm: retina single flash 1.52%, train of 28.0 ms 0.04%, single flash with count^-0.25 2.56%; cornea 0.004%
      width 52 us,  77 mm: retina single flash 2.85%, train of 28.1 ms 0.20%, single flash with count^-0.25 4.80%; cornea 0.031%
      width 52 us, 2 shots each second, 100 mm: retina worst window 2.20% (52 us); cornea >1000 s 4.47 W/m2 of 100 (4.5%)
      width 52 us, 2 shots each second,  77 mm: retina worst window 2.85% (52 us); cornea >1000 s 7.54 W/m2 of 100 (7.5%)
      Bank, width 12 us, worst (1600 uF, 2.9 A): current of flash 8: 93.8% of flash 1; below 12.0 V for 0 ms after the shot
      Bank, width 52 us, lowest arm voltage 13.0 V: current of flash 8: 76.0% of flash 1; below 12.0 V for 37 ms after the shot

  For comparison, the pattern of today (`8 1750`): bank, width 12 us, worst: 92.8 %; width 52 us, worst: 72.2 %, below 12.0 V for 15 ms. The longer pattern gives the bank more time between the flashes.

## 5. What the option needs

### 5.1 Firmware

- The settings `frames` (2) and `frame_period_us` (16 000) of controller link section 7.7. Each camera trigger gets `flash_count` (4) flashes `flash_period_us` (4000) apart: `opt3-always-p16` fits the plan of section 7.7 exactly; it does not need `flash_offsets_us`.
- A second camera trigger at `frame_period_us` after the first, the flashes of each frame from its own trigger (the same latency), the shutter monitor and the flag `flashes_in_exposure` for each frame.
- The strobe rules for all flashes of the shot together (16 flashes, 400 us, 500 ms; controller link section 7.7). This changes the safety logic of the strobe: a separate task with the owner (CLAUDE.md: not as a part of another task).
- The records: `camera_trigger_us` with two values and `frame_flash_us` with two lists (the firmware writes these fields today with one value, `link_fmt.c`); the meaning of `flash_us` of the shot record for two frames (all flashes, or frame 0) must be written down. The prototype gave all flashes.
- For the hybrid also: a club speed from the radar before the first flash (1.85 ms to 3.4 ms before the impact; the firmware has no speed measurement today, contract section 3), a mapping table in the settings (limit 24 m/s: two frames below it, the pattern of today above it), the selection at the trigger, the fallback without a radar speed, and the step that it used in `settings` of the `shot` record.
- The simulated controller (`flopshot.sim`) must give two triggers for the tests of the app.

### 5.2 Controller link (section 7.7)

- `frames`, `frame_period_us`, `camera_trigger_us` and `frame_flash_us` are already specified. The range of `frame_period_us` (5000 us to 100 000 us) must have a lower limit from the measured minimum frame time (section 4.5) and the exposure step.
- New for the hybrid: the mapping table (limits and the pattern of each step) and the field in the `shot` record that tells the step.

### 5.3 Shot record format

- No new field and no new format version: section 5.4 already has one object in `frames` for each camera trigger, with its own `flash_us` and `trigger_us`.
- Section 5.7 says that more frames "cannot show the ball again". For chips this is not true: the ball of a slow shot is in frame 1 (section 4.1). Section 5.7 must be changed if this option is selected.

### 5.4 App

- **Frame matching (a fault for this option).** `core/shots.py` (`fill_slots`) takes for each trigger the first frame that arrives between the trigger − 20 ms and the next trigger of the shot. The frame time is the arrival time at the computer: 38.4 ms and 41.9 ms after the trigger in the synthetic sessions and the example session. With a frame period of 16 ms or 20 ms, frame 0 arrives after the trigger of frame 1: slot 0 gets no frame, slot 1 gets frame 0, and frame 1 is lost. The match must use the order of the frames, or the frame time minus the camera delay (as the watch frames do, capture-app-design.md section 7.3). Found in the code; not tested (the simulated controller gives one trigger).
- The exposure rule of #222 (`core/exposure.py`) uses `flash_count` and `flash_period_us` of one frame. It must use the longest frame of all patterns that the firmware can give (here 12 462 us of the pattern of today, the step 2^-6 s) and check that the exposure (and the readout) ends before the next trigger.
- The ring of each camera service (5 s in trigger mode) holds two frames for each shot without a change. The check `frame_<x>` already compares the number of frames with the number of triggers.

### 5.5 Analysis

- Two frames go through `flopshot.analysis` without a change (section 0).
- Necessary changes for the best numbers (not made, owner decision 12): associate the frames of a shot together (class 3.2, case 2: 4 of 10 checked shots pass with frame 0 alone and fail with both frames); give the velocity at the launch without a ball at rest, or include the gravity turn in the uncertainty (class 3.3, section 8.4); use the impact time of the microphone when the sound delay is known (class 3.2, case 3).

### 5.6 The parts of issue #42 that this option needs

| Part of #42 | Needed |
| --- | --- |
| Setting `frames` | Yes (2) |
| Setting `frame_period_us` | Yes (16 000) |
| Setting `flash_offsets_us` | No for `opt3-always-p16` (equal intervals in each frame); yes for other splits |
| Record fields `camera_trigger_us`, `frame_flash_us` | Yes, with two values (the fields exist with one value) |
| The strobe rules for all flashes of the shot | Yes |
| The safety calculation again | Not for 8 flashes 4000 us apart (in the range of docs/safety.md section 2.4); yes for more flashes |
| Measure the minimum time between two camera triggers | Yes, first: the option is not possible if it is more than approximately 16 ms with an exposure of 2^-6 s |

Not in #42 and also needed: the frame matching of the app (5.4), the exposure rule for two frames (5.4), the simulated controller with two triggers, and for the hybrid the radar club speed and the mapping table.

## 6. Load of the computer

The measurements ran while two other agents rendered and analysed on the same computer (4 cores). The load average was 12 to 22 during all runs. Times of the command (render and analysis, 2 processes): run of `opt3-always-p16`, `opt3-always-p20` (chips, radar), `opt3-always-p16` (microphone starts, control sets): 2841 s; `opt3-hybrid-p16`: 898 s (the frames were mostly in the cache); `opt3-oneframe-8x4000`: 721 s. No number of this report is a time measurement: the load does not change the tables (the same inputs give the same files).

## 7. What is not done

- The cases `absent-today`, `absent-slowest` and `absent-fixed-unequal` of the hybrid were not run (section 2). The hybrid was not run with the microphone starts (it would use its fallback).
- `opt3-always-p20` was run with the radar start only (it is worse than `opt3-always-p16` at 0.7 m).
- The limit of the hybrid is selected on the same shots that measure it.
- The pixel-wise maximum check was not done (the real join works).
- No ambient light, no camera timing (readout, minimum frame time, frame delay) and no exposure in the images.
- The causes of the classes 3.4 and of the 4 radar-start shots of class 3.3 were not examined.
- No change of `common.py`. One remark for the main session: `markdown_table` does not escape the character `|` of the two-frame columns (`exposure_us`, `pattern`); this report escapes it by hand.
