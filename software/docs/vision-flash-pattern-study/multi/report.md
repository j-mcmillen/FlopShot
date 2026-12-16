# Flash pattern study: option multi, the pattern of today and always more frames

Written by the build agent of the option `multi`, 16 December 2026, for issues #98, #286 and #42. The contract is `../contract.md`. The code is `flopshot.synth.study.flashpattern.multi` (`multi.py`), with the hook of option 3 (`opt3.py`, no change). The tables of this folder come from the command:

    cd software/host
    uv run python -m flopshot.synth.study.flashpattern multi --work <folder out of the repository> --workers 3

Analysis 0.7.2, settings 0.8.0, detector classic 1.6.1 (as option 3). Unit: profile `measured`, image scale 1.0. All numbers in this report come from this agent. Sections 1.1 and 5.2 also have numbers of a screening on 25 shots and of analyses of single shots; each table tells it. All other numbers come from the full runs (100 chips, 50 shots of each full-swing set).

## 0. The question and the prototype

The question of the owner: keep the flash sequence of today in frame 0 (8 flashes, 1750 us apart: the right pattern for drivers and irons), and ALWAYS capture more camera frames after it, for each shot, with no selection and no radar speed. Do the later frames help the wedges and the chips? Is a driver as good as today?

The owner relaxes the eye-safety limits of docs/safety.md for this study (physical controls keep the eyes 100 mm or more from the strobe). Thus more than 8 flashes for each shot are permitted here. The firmware limit of 16 flashes for each shot stays (controller link section 7.7).

The prototype is the prototype of option 3 (opt3/report.md section 0): each frame is rendered as a one-frame synthetic session, the frames of a shot are joined into one record (`opt3.join_frames`, any number of later frames), and `flopshot.analysis` (no change) analyses the joined record. The hook of this option (`multi.render_and_analyse`) is the hook of option 3 with one frame cache for all variants of this option: frame 0 (the pattern of today) and a later frame with the same flashes are rendered once. Frame 0 has the noise seed of the one-frame session, thus **frame 0 alone has the images of the reference row** (`reference`, chips, and `join-today`, full swings). Frame 1 of `multi-1x4` has the same flash times and the same noise seed as frame 1 of `opt3-always-p16`: the same images.

Changes outside the new files:

- `common.py`: a variant can set `count_limit` (default `FLASH_COUNT_MAX` = 16), and `pattern_problems` has the argument `count_max`. Without it the common code refuses the 20 flashes of `multi-3x4`. The default behaviour does not change. This is the only change of a file that the brief names.
- `__main__.py`: the option `multi`. `compare.py`: the folder `multi` and its text; `comparison.md` made again.

## 1. The variants

Frame 0 is always `common.TODAY`. The frame period is the time from the first flash of one frame to the first flash of the next frame: 16 000 us for all variants (an assumption, section 7).

| Variant | Later frames | Flashes of the shot | Above the firmware limit (16) | Last flash (us from the first flash) | Exposure of each frame (us; step) | Total time (us) | Ambient factor |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `multi-1x4` | 1 x (4 flashes, 4000 us apart) | 12 | no | 28 000 | 12 462 (2^-6 s); 12 212 (2^-6 s) | 31 625 | 2.0 |
| `multi-2x4` | 2 x (4 flashes, 4000 us apart) | 16 | no (at the limit) | 44 000 | 12 462; 2 x 12 212 (all 2^-6 s) | 47 625 | 3.0 |
| `multi-4x2` | 4 x (2 flashes, 6000 us apart) | 16 | no (at the limit) | 70 000 | 12 462 (2^-6 s); 4 x 6212 (2^-7 s) | 71 813 | 3.0 |
| `multi-3x4` | 3 x (4 flashes, 4000 us apart) | 20 | **yes: 20 flashes; the firmware refuses it** | 60 000 | 12 462; 3 x 12 212 (all 2^-6 s) | 63 625 | 4.0 |
| today (reference) | none | 8 | no | 12 250 | 12 462 (2^-6 s) | 15 625 | 1.0 |

- The exposure of a frame: 200 us (flash delay) + the last flash of the frame from its first flash + 12 us (flash width); the step is the smallest step `2^n s` that contains it (#222). The exposure of each frame ends before the next camera trigger (`pattern_problems`).
- Total time: from the first camera trigger (200 us before the first flash) to the end of the exposure step of the last frame. The ambient factor: the sum of the exposure steps of all frames against one step of 2^-6 s (today: 1.0). The generator has no ambient light: the larger ambient factor is not in the images.
- No variant is in the range of docs/safety.md section 2.4 (8 flashes or fewer). The owner relaxed it for this study (section 6.2).
- The gap from the last flash of frame 0 (12 250 us) to the first flash of frame 1 (16 000 us) is 3750 us in all variants.

### 1.1 Screening on 25 shots (not the tables of the contract)

Each 4th shot of the chips set (records 1, 5, ..., 97: 5.2 m/s to 32.2 m/s), radar start, 0.5 m and 0.7 m, with the hook. The same method as opt3/report.md section 1.1. The rendered frames are in the cache of the full run (the same images).

| Candidate | Later frames | Flashes | 0.5 m strict / loose | 0.7 m strict / loose |
| --- | --- | --- | --- | --- |
| today (frame 0 alone) | none | 8 | 9 / 18 | 5 / 14 |
| `multi-1x4` | 1 x 4 x 4000, period 16 000 | 12 | 10 / 24 | 9 / 23 |
| `multi-2x4` | 2 x 4 x 4000, period 16 000 | 16 | 10 / 24 | 10 / 23 |
| `multi-4x2` | 4 x 2 x 6000, period 16 000 | 16 | 9 / 25 | 5 / 23 |
| `multi-3x4` | 3 x 4 x 4000, period 16 000 | 20 | 10 / 24 | 10 / 23 |
| 1 x 8 x 4000 (exposure 2^-5 s) | 1 frame of 8 flashes 4000 us apart | 16 | 11 / 23 | 9 / 22 |
| 2 x 4 x 4000, period 20 000 | as `multi-2x4` | 16 | 10 / 24 | 8 / 22 |
| 2 x 3 x 5000, period 16 000 | 2 frames of 3 flashes 5000 us apart | 14 | 9 / 25 | 7 / 23 |

The 9 / 5 of frame 0 alone are the numbers of the reference row on the same 25 shots (opt3/report.md: 9 / 5). The row "Today + 4 x 4000, period 20 000" of opt3/report.md gave 10 / 8.

**No arrangement of the later frames is clearly better**: all candidates give 9 to 11 strict passes at 0.5 m and 5 to 10 at 0.7 m, and 22 to 25 loose passes. The cause is the same for all (section 5): the analysis lowers the status, not the images. Thus no extra variant was added.

## 2. Chips, radar start

Strict and loose pass of 100, and the strict pass in each band of ball speed (percent; bands of 15, 14, 14, 14, 14, 15 and 14 shots). "Status only": the shots with values from two cameras, the three errors inside the targets, that fail the strict rule only because a status is `estimated` (not `measured`).

| Variant | Distance (m) | Strict | Loose | Status only | Slowest strict pass (m/s) | Lowest speed, 95 % rule (m/s) | 5-9 | 9-13 | 13-17 | 17-21 | 21-25 | 25-29 | 29-33 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| reference (today) | 0.50 | 38 | 76 | 14 | 17.51 | 32.88 | 0 | 0 | 0 | 43 | 36 | 100 | 86 |
| reference (today) | 0.70 | 23 | 55 | 14 | 25.59 | 32.88 | 0 | 0 | 0 | 0 | 0 | 73 | 86 |
| `multi-1x4` | 0.50 | 39 | 87 | 46 | 11.83 | 32.88 | 0 | 7 | 36 | 29 | 36 | 80 | 86 |
| `multi-1x4` | 0.70 | 34 | 91 | 57 | 11.53 | - | 0 | 7 | 0 | 29 | 43 | 87 | 71 |
| `multi-2x4` | 0.50 | 39 | 87 | 46 | 11.83 | 32.88 | 0 | 7 | 36 | 29 | 36 | 80 | 86 |
| `multi-2x4` | 0.70 | 38 | 91 | 53 | 7.661 | - | 13 | 21 | 0 | 29 | 43 | 87 | 71 |
| `multi-4x2` | 0.50 | 40 | 90 | 43 | 13.6 | 32.88 | 0 | 0 | 29 | 29 | 36 | 100 | 86 |
| `multi-4x2` | 0.70 | 29 | 91 | 62 | 7.95 | - | 7 | 7 | 0 | 29 | 36 | 73 | 50 |
| `multi-3x4` | 0.50 | 39 | 87 | 46 | 11.83 | 32.88 | 0 | 7 | 36 | 29 | 36 | 80 | 86 |
| `multi-3x4` | 0.70 | 37 | 91 | 54 | 7.661 | - | 13 | 14 | 0 | 29 | 43 | 87 | 71 |

For comparison (`../comparison.md`, the same chips): `opt3-always-p16` 65 / 67 strict, 91 / 95 loose; `opt2-mix8` 72 / 75 and 93 / 89; `opt1-fix-4400x7` (`join-4400x7`) 72 / 75 and 84 / 80.

The best variant is `multi-2x4` (77 strict passes for the two distances; `multi-3x4` 76, `multi-1x4` 73, `multi-4x2` 69), inside the firmware limit. It is the variant of the microphone starts (section 4).

Result: **the later frames give the values** (loose pass from 76 / 55 to 87-90 / 91; one-camera results from 44 / 53 to 5 / 1 for `multi-2x4`), **but not the status `measured`**: the strict pass changes from 38 / 23 to 39 / 38 at best. Below 13 m/s the strict pass stays at 0 % to 21 %. 43 to 62 shots of each row fail the strict rule only because of a status.

## 3. Full swings, radar start (first 50 shots of each set)

Strict / loose pass of 50, against the rows `join-today` of `../join/summary.csv` (the same shots, the same frame 0 images):

| Set | Distance (m) | `join-today` | `multi-1x4` | `multi-2x4` | `multi-4x2` | `multi-3x4` |
| --- | --- | --- | --- | --- | --- | --- |
| full-wedges | 0.50 | 41 / 50 | 41 / 50 | 41 / 50 | 41 / 50 | 41 / 50 |
| full-wedges | 0.70 | 40 / 48 | 37 / 50 | 37 / 50 | 42 / 50 | 37 / 50 |
| full-irons | 0.50 | 49 / 50 | 49 / 50 | 49 / 50 | 49 / 50 | 49 / 50 |
| full-irons | 0.70 | 49 / 50 | 39 / 50 | 39 / 50 | 44 / 50 | 39 / 50 |
| full-driver | 0.50 | 50 / 50 | 50 / 50 | 50 / 50 | 50 / 50 | 50 / 50 |
| full-driver | 0.70 | 50 / 50 | 50 / 50 | 50 / 50 | 50 / 50 | 50 / 50 |

- **Driver: no change** (50 / 50 at both distances, each variant). A driver ball (39 m/s to 75 m/s in these 50 shots) has left the view before frame 1.
- **Irons at 0.7 m: worse.** 10 shots (32 m/s to 37 m/s) pass today and fail with the 4-flash later frames; 5 shots (31.0 m/s to 34.6 m/s) with `multi-4x2`. No iron gains.
- **Wedges at 0.7 m:** 5 gained, 8 lost (29 m/s to 39 m/s) with the 4-flash later frames: 37 against 40. `multi-4x2`: 5 gained, 3 lost: 42 against 40. At 0.5 m no change.
- The loose pass of all full swings is 50 / 50 (wedges today at 0.7 m: 48).
- Each lost full swing has the cause of section 5.3 (a later frame with one or two ball images at the edge of the view, reasons `rival unused-on-path` or `unused-on-path`). In all 62 lost full swings of the four variants the three values are the values of `join-today` (frame 0 alone) to 6 digits: only the status changes.

## 4. Microphone starts (`multi-2x4`, chips)

All flashes after the impact: frame 0 starts 3200 us (`mic`) or 8000 us (`mic-late`) after the impact; there is no ball at rest.

| Variant | Start | Strict | Loose | Slowest strict pass (m/s) | 5-9 | 9-13 | 13-17 | 17-21 | 21-25 | 25-29 | 29-33 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| reference | mic | 44 / 33 | 73 / 72 | 11.53 / 14.9 | 0 / 0 | 36 / 0 | 100 / 50 | 57 / 71 | 14 / 7 | 40 / 40 | 64 / 64 |
| `multi-2x4` | mic | 42 / 43 | 75 / 75 | 9.94 / 11.32 | 0 / 0 | 36 / 43 | 93 / 79 | 50 / 71 | 14 / 7 | 40 / 40 | 64 / 64 |
| reference | mic-late | 33 / 47 | 63 / 72 | 11.32 / 12.84 | 0 / 0 | 43 / 7 | 100 / 86 | 7 / 71 | 0 / 50 | 33 / 67 | 50 / 50 |
| `multi-2x4` | mic-late | 27 / 45 | 63 / 71 | 10.4 / 11.32 | 0 / 0 | 36 / 29 | 64 / 93 | 7 / 50 | 0 / 29 | 33 / 67 | 50 / 50 |

(Each pair: 0.5 m / 0.7 m.) The later frames do not help a microphone start: `mic` +10 at 0.7 m and −2 at 0.5 m, `mic-late` −6 and −2. Without a ball at rest, frame 0 does not fix the flash numbers; the classes (`../multi/shots.csv`): `few_ball_images` 22 / 21 (`mic`), one camera 13 / 6, a `measured` value outside its target 8 / 5 (the gravity turn before the first image, opt3/report.md section 3.3); `mic-late` also 14 / 4 shots without a result and 16 / 10 shots with only the HLA `estimated`. The losses against the reference (3 / 2 and 7 / 7 shots, 11 m/s to 24 m/s) have the reasons `rival unused-on-path` (section 5.3).

## 5. The failure classes, and why the later frames help or do not help

### 5.1 Classes (chips, radar start; full runs)

Strict rule, from `shots.csv` (the columns `cameras`, the status and the error of each value, `causes`, `reasons`):

| Variant | Distance | Pass | Two cameras, inside, `few_ball_images` (flash numbers not certain) | Two cameras, inside, only `launch_outside_window` | Two cameras, inside, only the HLA `estimated` | A `measured` value outside | Two cameras, outside or no value | One camera | No result |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| reference | 0.5 m | 38 | 8 | 0 | 6 | 0 | 0 | 44 | 4 |
| reference | 0.7 m | 23 | 5 | 0 | 8 | 0 | 2 | 53 | 8 |
| `multi-1x4` | 0.5 m | 39 | 33 | 10 | 3 | 2 | 7 | 5 | 1 |
| `multi-1x4` | 0.7 m | 34 | 49 | 2 | 6 | 4 | 2 | 1 | 2 |
| `multi-2x4` | 0.5 m | 39 | 34 | 9 | 3 | 2 | 7 | 5 | 1 |
| `multi-2x4` | 0.7 m | 38 | 49 | 2 | 2 | 4 | 3 | 1 | 1 |
| `multi-4x2` | 0.5 m | 40 | 32 | 8 | 3 | 2 | 5 | 9 | 1 |
| `multi-4x2` | 0.7 m | 29 | 58 | 0 | 4 | 3 | 0 | 1 | 5 |
| `multi-3x4` | 0.5 m | 39 | 34 | 9 | 3 | 2 | 7 | 5 | 1 |
| `multi-3x4` | 0.7 m | 37 | 50 | 2 | 2 | 1 | 6 | 1 | 1 |

(Reference 0.7 m: 1 more shot with all three values `estimated` inside the targets without `few_ball_images`. `multi-4x2` 0.7 m: the same, 1 shot, counted here in the column `few_ball_images`.) The sum of the first three failure columns is the column "Status only" of section 2.

**What the later frames help.** They give a slow ball images apart from the images of frame 0 and from the ball at rest. The one-camera results of today (44 / 53: in frame 0 the 8 images of a slow ball overlap, the detector finds no line in one camera) become two-camera results with the right values: loose 87 / 91 against 76 / 55. Strict gains against today (`multi-2x4`): 7 shots at 0.5 m, 17 at 0.7 m.

**What stops them.** Three analysis steps lower the status. None of them is a fault of the images.

### 5.2 Frame 0 alone is ambiguous, and each frame is associated alone (`few_ball_images`)

The associate step (vision-design.md section 8.2, `associate.py`) associates each frame alone with its own flashes, and sets `ambiguous` for the shot if one frame has a reason (`rival`, `no-line`, `no-launch`, `launch-at-flash`, `unused-on-path`). The quality step then gives the cause `few_ball_images` and the status `estimated` to the ball speed, the VLA and the HLA. The rival check (section 8.8) can keep `measured` only if the only reason is `rival` (`quality.count_independent`).

For a slow ball, frame 0 of today is ambiguous alone: 8 images 1750 us apart overlap (0.21 to 0.53 ball diameters from image to image below 13 m/s), and the frame gives one image or none in a camera (`no-line`, `no-launch`) or two near flash assignments (`rival`). The later frames do not remove this reason: they are associated alone too.

Proof 1, the same frame 1 with another frame 0. Frame 1 of `multi-1x4` has the same images as frame 1 of `opt3-always-p16` (frame 0: 4 flashes 4000 us apart). Only frame 0 is different. Strict: `multi-1x4` 39 / 34, `opt3-always-p16` 65 / 67. 35 shots (0.5 m) and 46 shots (0.7 m), 5.2 m/s to 28.5 m/s, pass with `opt3-always-p16` and fail with `multi-1x4`; 1 and 3 shots the reverse. Of the 35 and 46: 21 and 40 have the cause `few_ball_images` (reasons mostly `rival`, `rival launch-at-flash`, `rival no-line no-launch`, `rival unused-on-path`), 14 and 27 have `launch_outside_window` (section 5.4; some have both). Thus **the remark of the screening of option 3 is true on the full set: the dense frame 0 of today hurts the slow shots.** It does not hurt the images of the later frames; it hurts the status of the whole shot.

Proof 2, the frames of `multi-2x4` separately (analyses of the same rendered frames; the frame 0 alone rows are the reference rows, and "later frames alone" is frame 1 with frame 2, without frame 0). The `few_ball_images` shots of `multi-2x4` (34 at 0.5 m, 49 at 0.7 m), by the frame that is ambiguous alone:

| Frame 0 alone | Later frames alone | 0.5 m | 0.7 m | Ball speed (m/s) |
| --- | --- | --- | --- | --- |
| ambiguous | no reason | 9 | 18 | 6.1-15.9 / 7.0-23.6 |
| ambiguous | ambiguous | 16 | 27 | 5.2-22.4 / 5.2-28.5 |
| ambiguous | no result | 3 | 1 | 19.7-30.0 / 30.0 |
| no reason | ambiguous | 6 | 3 | 19.1-26.7 / 5.7-32.9 |

- The first row (27 shots): only frame 0 makes the shot ambiguous. An association of the frames together, or a rule that does not count the reasons of frame 0 when the later frames fix the path and the rivals agree, would give these shots the status `measured` (not tested: it is a change of the analysis).
- The later frames alone are not a solution: strict 17 / 21, loose 43 / 61. Without frame 0 there is no ball at rest and no launch time: the fit gives the velocity at the first image, and below 13 m/s the VLA error is −0.52° to −1.31° and the speed error more than 1 % (21 and 18 shots, all `measured`; the gravity turn of opt3/report.md section 3.3). Frame 0 gives the launch; the later frames give the path. Both are necessary.
- Example (record 9 at 0.5 m, 7.4 m/s): frame 0 alone has one moving image in camera A and none in camera B (`rival no-line no-launch`); with the later frames the values are right (errors −0.002 m/s, −0.016°, −0.005°), all `estimated`, rival check `agree` with 5 rivals; the later frames alone give `measured` values with the VLA error −0.73°.

### 5.3 A later frame alone is ambiguous: one or two images at the edge of the view (`rival unused-on-path`)

A later frame has no ball at rest and no hint of the launch. When a fast ball is still in the view at frame 1 with one or two images in one camera (at the edge), the frame has no line or two possible assignments, and the image is "on the path, not used" (`unused-on-path`). This is case 2 of class 3.2 of opt3/report.md. The values do not change (example: `full-irons` record 8 at 0.7 m, 36.7 m/s: frame 0 alone gives the same three values to 10 digits, `measured`; with frame 1, two images in camera A only, all `estimated`).

This class makes all the losses against today:

| Set | Distance | Lost against today (4-flash later frames) | `multi-4x2` | Ball speed of the lost shots |
| --- | --- | --- | --- | --- |
| chips | 0.5 m | 6 | 2 | 19.1-26.7 m/s (`multi-4x2`: 17.5, 18.1) |
| chips | 0.7 m | 2 | 6 | 32.4, 32.9 m/s (`multi-4x2`: 27.4-32.9) |
| full-wedges | 0.7 m | 8 | 3 | 29.4-38.6 m/s (`multi-4x2`: 27.7-32.8) |
| full-irons | 0.7 m | 10 | 5 | 32.3-36.7 m/s (`multi-4x2`: 31.0-34.6) |

At 0.7 m the view is larger, thus a ball of 30 m/s to 38 m/s is still in it 16 ms after the first flash. `multi-4x2` loses fewer full swings: its later frames have 2 flashes 6000 us apart, and a fast ball has fewer images at the edge. A driver is out of the view: no loss.

### 5.4 The launch window of the wrong frame (`launch_outside_window`)

When frame 0 has no stereo position (a slow ball: its images overlap in one camera), the first position of the fit is in frame 1. The fit step (`fit.py`, `_frame_window`) makes the window of the launch time from the flashes of the frame of the first position and the flash count of the ball at rest (a count of frame 0). For a later frame this window is in frame 1, but the launch is before frame 0 ends: the check gives a contradiction of 25 standard deviations (record 33 at 0.7 m, 14.1 m/s) and the ball speed gets the status `estimated`. Shots of this class with no other cause: 9 / 2 (`multi-2x4`); with `few_ball_images` too, more (section 5.2, proof 1). Necessary change (not made): the window must use the flashes of frame 0 (the frame of the ball at rest), or no window when the first position is in a later frame.

### 5.5 The other classes

- Only the HLA `estimated` (2 to 6 shots of each row): the path is too short for an HLA uncertainty of 0.25° or less (opt3/report.md section 3.1).
- A `measured` value outside its target (1 to 4 shots, slow shots): not examined in detail; opt3/report.md section 3.3 has the same class.
- One camera, no result (1 to 9 shots): not examined.

### 5.6 Summary of the reasons

| Effect | Shots (`multi-2x4`, 0.5 m / 0.7 m) | Cause |
| --- | --- | --- |
| Later frames give right values | loose 87 / 91 (today 76 / 55) | images: a slow ball is apart in the later frames |
| Strict gain against today | 7 / 17 | images and analysis |
| Strict loss against today | 6 / 2 (chips); 0 / 18 (full swings, all variants with 4-flash frames) | analysis: section 5.3 |
| Inside the targets, status `estimated` | 46 / 53 | analysis: sections 5.2, 5.3, 5.4 |

## 6. Spin, trigger, strobe

### 6.1 Step and turn

From `summary.csv` (chips, 0.5 m): the step of the ball between two images of one frame is 0.21 to 3.1 ball diameters (`multi-4x2`: 0.21 to 4.6). No chip turns more than 180° in the shortest interval (1750 us). In the 6000 us interval of `multi-4x2`, 10 % of the chips, 100 % of the wedges and 60 % of the irons turn more than 180° (`half_turn_share_any`); in the 4000 us interval, 0 %, 92 % and 10 %. This matters for the spin of Vision 8, not for the values of this study.

### 6.2 Strobe

- Flash counts: 12, 16, 16 and 20 for each shot. `multi-3x4` is above the firmware limit of 16 flashes for each shot (controller link section 7.7); the firmware refuses it. The study uses `count_limit` to measure it.
- No variant is in the range of docs/safety.md section 2.4 (8 flashes or fewer); the owner relaxed this limit for the study (the eyes 100 mm or more from the strobe). docs/safety.md is not changed.
- The script `eye_safety_shot_pattern.py` calculates only equal intervals. As an upper limit, all flashes 1750 us apart (`<count> 1750`; the real patterns have longer intervals after frame 0, thus less load):

      8 1750:  width 12 us, 100 mm: retina single flash 1.52 %, single flash with count^-0.25 2.56 %; bank, worst (1600 uF, 2.9 A): current of flash 8: 92.8 % of flash 1
      16 1750: width 12 us, 100 mm: retina single flash 1.52 %, single flash with count^-0.25 3.04 %; bank, worst: current of flash 16: 86.9 % of flash 1
      20 1750: width 12 us, 100 mm: retina single flash 1.52 %, single flash with count^-0.25 3.22 %; bank, worst: current of flash 20: 84.6 % of flash 1

  With the width 52 us, the worst bank case gives 55.4 % (16 flashes) and 50.5 % (20 flashes) of the first current at the last flash: the last flashes are darker. The generator renders all flashes with the same brightness; this effect is not in the images.

### 6.3 Trigger

- Radar start: frame 0 is the pattern of today (the ball at rest is in frame 0; 2 flashes before the impact). The later frames are all after the impact.
- Microphone starts: section 4.

## 7. What the product would need

### 7.1 Firmware and controller link (issue #42, section 7.7)

- `frames`: 2 (`multi-1x4`), 3 (`multi-2x4`), 4 (`multi-3x4`), 5 (`multi-4x2`). The range of section 7.7 is 1 to 4: `multi-4x2` needs 5.
- `frame_period_us`: 16 000 (in the range 5000 to 100 000). **16 000 us is an assumption.** The minimum time between two camera triggers is not measured (opt3/report.md section 4.5): if the camera cannot expose while it reads out the frame before, the minimum is approximately the exposure (15 625 us for the step 2^-6 s) plus the readout (8.3 ms at 120 fps), approximately 24 ms. Then the period 16 000 us is not possible, frame 1 of a slow ball is later, and the result changes.
- The flashes of each frame: section 7.7 gives each camera trigger the same `flash_count` and `flash_period_us`. Frame 0 (8 x 1750 us) and the later frames (4 x 4000 us or 2 x 6000 us) are different. This needs a new setting: a count and an interval for each frame, or one `flash_offsets_us` list for the whole shot (16 values) that the firmware divides into the frames by the frame period. Not in #42 today.
- The strobe rules for all flashes of the shot together (16 flashes, 400 us, 500 ms). `multi-2x4` and `multi-4x2` are at the limit of 16; `multi-3x4` is above it. This is the safety logic of the strobe: a separate task with the owner.
- The records: `camera_trigger_us` and `frame_flash_us` with one value for each frame.
- The simulated controller (`flopshot.sim`) must give more than one trigger for the tests of the app.

### 7.2 App

- The frame matching of `core/shots.py` (opt3/report.md section 5.4): with a frame period of 16 ms, frame 0 arrives after the trigger of frame 1. This fault also applies here, with 2 to 5 frames.
- The exposure rule of #222 for each frame (the step of frame 0 and the step of the later frames can be different: `multi-4x2`), and the check that each exposure ends before the next trigger.
- The ambient light: the sum of the exposure steps is 2 to 4 times today (section 1).

### 7.3 Analysis (necessary for a gain; not made, the study does not change the analysis)

1. Associate the frames of a shot together, or do not count the reasons of one frame when the other frames fix the path and the flash numbers (section 5.2; 27 shots of `multi-2x4` are ambiguous only because of frame 0).
2. Do not count one or two images of a later frame at the edge of the view as evidence against the flash numbers (section 5.3: all losses against today, also the irons and the wedges at 0.7 m).
3. The launch window from frame 0, not from the frame of the first position (section 5.4).

Without these changes this option is not better than today for the strict rule (39 / 38 against 38 / 23 for the chips) and it is worse for the irons at 0.7 m (39 against 49). With them, the upper limit is the loose pass (87 / 91), if the uncertainties of the fit then give `measured`; this is not tested.

### 7.4 Documents

- Shot record format section 5.7 says that more frames "cannot show the ball again": for chips this is not true (opt3/report.md section 5.3).
- The main session writes vision-flash-pattern-study.md and the other documents.

## 8. What was not tested

- The analysis changes of section 7.3 (the cause of nearly all failures of this option).
- The real camera: the minimum time between two triggers, the readout, the frame delay, more than one trigger in trigger mode with both cameras; the ambient light and the exposure in the images.
- The lower brightness of the last flashes of a long sequence (section 6.2): the generator renders each flash with the same brightness.
- The radar cases: the option does not use a radar speed. The full swings with the microphone starts. The chips with another seed (`heldout`).
- `multi-1x4`, `multi-4x2` and `multi-3x4` with the microphone starts (only `multi-2x4`, the best variant).
- The classes "a `measured` value outside", "one camera" and "no result" were not examined shot by shot.
- The eye-safety calculation of the exact patterns (the script calculates only equal intervals; section 6.2 gives an upper limit).

## 9. Load of the computer

The computer has 4 cores. The runs used 3 processes (`--workers 3`). Other processes (agents of the main session) used the computer at the same time: the load average was 9 to 16 during the full run and 6 to 13 during the screening. Times: screening of the 7 candidates on 25 shots, approximately 15 minutes; the full run (the chips with the radar start, the microphone starts and the full swings; the frames of the screening were in the cache) 4914 s; the analyses of section 5.2 (the later frames alone, 200 shots) approximately 10 minutes. No number of this report is a time measurement: the load does not change the tables (the same inputs give the same files).
