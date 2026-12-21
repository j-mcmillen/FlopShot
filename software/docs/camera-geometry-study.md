# FlopShot camera geometry study

## 1. About this document

This document gives the result of the camera geometry study. It gives the position of camera B relative to camera A, the flash pattern, the accuracy of the ball speed and of the two launch angles from 0.5 m to 0.7 m, and the requirements for the enclosure, the mount bar and the calibration fixture.
The enclosure is not designed. This study gives the inputs for its design.

Issue #74 is the record of this study. It is the task V2-T6 of [the vision plan](vision-plan.md). Revision 2 is the follow-up task F1 of Vision 2: the comparison of the flash patterns for the camera arrangement that the owner decided (section 7.4).

The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.
[The glossary](../../docs/glossary.md) gives the technical names.

**ALL NUMBERS IN THIS DOCUMENT ARE CALCULATIONS ON A MODEL AND ON SYNTHETIC IMAGES. THEY ARE NOT MEASUREMENTS.** No person measured a real ball, a real camera or a real lens for this study.
One exception: the lens values and the camera arrangement of "the measured unit" (section 20) come from a first calibration of the cameras of the owner. The numbers that the study calculates from them are calculations on the same model.

Related documents:

| Document | What this study uses from it |
| --- | --- |
| [Vision design](vision-design.md) | Section 9 (the error model, the start of this study), 5.1 (the flashes for each value), 7.3 (the centre error and the benchmark requirement), 8.3 to 8.5 (position, fit, reference), 10.2 and 10.3 (limits and status), 14.1 (the message to this study), 15 (assumptions A2 and A4) |
| [Vision plan](vision-plan.md) | The "Complete when" of Vision 3, 4, 6, 7 and 8, and section 7 (risks) |
| [Calibration fixture specification](calibration-fixture-spec.md) | Sections 5.3, 5.4 (requirement FX-1), 6 (view of the two cameras), 14 and appendix A |
| [Coordinate frames](vision-frames.md) | The frames, the signs, the shot data (section 8) |
| [Hardware interface](hardware-interface.md) and [controller link](controller-link.md) section 7.7 | The strobe rules and the flash settings |
| [Safety](../../docs/safety.md) | The exposure calculation for the infrared radiation (section 2). Section 2.4: the range of the flash patterns (7 or 8 flashes, 1500 µs or more apart) and the light of the last flash |
| [Critical path](../../docs/critical-path.md) | The decisions of the owner of 10 December 2026: the arrangement, the mount bar, a maximum of 8 flashes |
| [Filter cap](../../hardware/filter-cap/README.md) | The lens data: 4 mm, F2.0 (value of the seller) |

The command `python -m flopshot.synth.study` calculates each number of this document (section 16). The result tables are in [camera-geometry-study/results.md](camera-geometry-study/results.md), with one CSV file for each table. This document gives the name of the table for each number, for example (table `recommended`).

## 2. Status

**Status: draft, 14 December 2026.** Revision 2, with the additions of 12 December 2026 and 14 December 2026. Two reviewers must examine this document.

| Revision | Date | Change |
| --- | --- | --- |
| 1 | 9 December 2026 | The study: arrangement, flash pattern, accuracy, enclosure, fixture |
| 2 | 10 December 2026 | The owner decided the arrangement (0.25 m, cameras turned toward each other) and a maximum of 8 flashes. New: the comparison of 7 and 8 flashes for this arrangement and the selected pattern (section 7.4), the turn angle (section 6.3), the mount bar (section 13.1), the rendered check of the selected pattern (section 9.4), the ball at rest with the tee and the mat (section 9.5). The tables of revision 1 do not change. |
| 2 (addition) | 12 December 2026 | Section 19: the first detector on the images of the study (issue #188). New tables in `camera-geometry-study/detector/`. The tables of revisions 1 and 2 do not change. |
| 2 (addition) | 14 December 2026 | The measured unit of the owner (issue #218): section 20, and the values of the measured unit next to the design values in sections 6.2, 8.4, 9.6, 13, 13.1, 14.1 and 14.2. New tables in `camera-geometry-study/measured/` and `camera-geometry-study/design-unit/`. The tables of revisions 1 and 2 do not change: they are the record of the design decision. |

This study uses the synthetic model of Vision 2 (tasks V2-T1 and V2-T3). At the time of revisions 1 and 2 the first detector (task V4-T1) did not exist. Thus the study uses a reference estimator for the centres of the rendered ball images (section 4.3). Section 19 (12 December 2026, issue #188) gives the result of the first detector on the same images. Task V4-T7 measures it on the sets of the benchmark.

This document does not change the Vision 1 documents. Section 15 lists the numbers and statements of the Vision 1 documents that this study does not agree with.

**Measured state (14 December 2026).** A first camera calibration of the cameras of the owner, in the printed camera bar of revision 2, with the 850 nm filters and the focus set, gave: a focal length of 1372.5 and 1371.6 pixels, an image centre that is 50 to 64 pixels from the centre of the sensor in x, a lens distortion of 73 to 138 pixels at the corners of the image, a baseline of 245.4 mm, and a turn of 11.7 and 10.7 degrees (issue #75; issue #219 has the values with all digits; [enclosure README](../../hardware/enclosure/README.md), section "Measured arrangement"). The study calculated the tables that depend on one unit again with these values (issue #218). Section 20 gives what was calculated, what was not, and the items for the owner.

- **Tables with values of the measured unit, next to the design values:** the common view and the view of each lens (section 6.2), the accuracy of the two flash patterns (section 8.4), the centre errors on rendered images, the rendered fixture and the ball at rest (section 9.6), the field of view for the enclosure (section 13), requirement FX-1 (section 14.1) and the fixture in the view (section 14.2). Section 13.1 gives a calculation of the depth of the optical centre.
- **Tables that did not change:** all the tables of revisions 1 and 2 (the folder `camera-geometry-study/`, 34 CSV files and `results.md`) and the tables of section 19. The sweep of the baselines, the selection of the arrangement and of the flash pattern, the tradeoff, the pattern candidates, the turn angle and the mount bar use the nominal lens. They are the record of the design decision. Section 20.2 gives the list.
- **Limit of the values.** The measured values are first values of a rough tool (`software/tools/bench`): one set of 20 pairs of frames, no uncertainty for the lens values. They are not the camera calibration of the app. When the camera calibration of the app gives new values, make the tables of the measured unit again (section 18). The Monte Carlo and the rendered images use the true lens of each camera: an error of the camera calibration is not in the numbers.
- **The tables:** [camera-geometry-study/measured/results.md](camera-geometry-study/measured/results.md) (the measured unit) and [camera-geometry-study/design-unit/results.md](camera-geometry-study/design-unit/results.md) (the same steps for the decided arrangement with the nominal lens). Section 18 gives the command.

## 3. Summary

This summary gives the design values (the nominal lens). Section 20 gives the results for the measured unit of the owner: no first target that the design passes fails with the measured lens and arrangement (section 8.4), and section 20.4 lists the items for the owner.

### 3.1 Arrangement and flash pattern

| Item | Decision or recommendation | Section |
| --- | --- | --- |
| Baseline (distance between the optical centres of camera A and camera B) | **0.25 m. Decision of the owner, 10 December 2026.** | 6 |
| Direction of the baseline | Horizontal, along the X axis of camera A (along the target line). Camera B is toward the target. | 6 |
| Orientation | **Turned toward each other** ("toed"). Decision of the owner, 10 December 2026. Recommendation of the study: each camera 11.8 degrees toward the other camera. The two optical axes cross 0.60 m in front of the centre of the baseline. Parallel cameras are not permitted for this baseline. | 6, 6.3 |
| Camera height | Level cameras, 0.10 m above the mat (first value) | 6, 14 |
| Common view along the target line (full ball in the two images) | 0.45 m at 0.5 m (from 0.080 m behind the tee to 0.370 m in front of it); 0.55 m at 0.7 m (0.080 m behind to 0.470 m in front) | 6.2 |
| Mount bar | It prints in one piece on the diagonal of the bed of the Bambu Lab P1S for camera boards to 45 mm wide (with a bar 30 mm wide) or to 38 mm wide (with a bar 40 mm wide). The size of the camera board is open. | 13.1 |
| Flash pattern (selected, revision 2) | **8 flashes, 1750 µs apart: 2 before the impact and 6 after it.** Firmware settings: `flash_count` 8, `flash_period_us` 1750, `flash_width_us` 12. | 7.4 |
| Alternative pattern | 7 flashes, 2000 µs apart: 2 before the impact and 5 after it (the pattern of revision 1). `flash_count` 7, `flash_period_us` 2000, `flash_width_us` 12. | 7.1, 7.4 |
| Spin limit | 17 143 RPM (30 / Δt) with the selected pattern, 15 000 RPM with the alternative | 7.4 |
| Exposure calculation | [The safety document](../../docs/safety.md), section 2.4, covers the two patterns (7 or 8 flashes, 1500 µs or more apart, a flash width to 52 µs). The owner must accept it. The calibration flashes stay open (task V3-T9). | 7.3 |
| Strobe position | Between the two cameras, near the centre of the baseline (0.05 m above it in the study) | 9, 13 |
| Focus | One focus setting at 0.58 m. With F2.0 the geometric blur is 0.77 px at 0.5 m and at 0.7 m | 11 |

**The choice for the owner: 8 flashes (selected) or 7 flashes (alternative).**

| Pattern | Smallest margin, 0.5 m to 0.7 m | Largest centre error that passes | Flashes for each shot | Sequence |
| --- | --- | --- | --- | --- |
| Selected: 8 flashes (2 + 6), 1750 µs | 24 % | 0.35 px | 8 | 12 262 µs |
| Alternative: 7 flashes (2 + 5), 2000 µs | 11 % | 0.25 px | 7 | 12 012 µs |

**The rule of the selection changed in revision 2.** Revision 1 selected the fewest flashes first: that gave 7 flashes. Revision 2 selects first the pattern that passes with the largest centre error, because the centre error of the real detector is the largest unknown of the study (section 9.1: a spread of approximately 0.25 px and a bias of approximately 1 px with the reference estimator; section 9.4: a spread of 0.321 px at 0.5 m with the selected pattern). Safety section 2.4 covers the two patterns. If the owner prefers the fewest flashes, the alternative passes all targets with a margin of 11 % (section 7.4).

### 3.2 First targets of Vision 4 at 0.5 m and 0.7 m

The targets of Vision 4 (first targets): for 95 of 100 full swings, the error of the ball speed is less than 1 %, and the error of each launch angle is less than 0.5 degree. A target passes when the 95th percentile of the absolute error is less than the target for the two shot classes (60 m/s and 35 m/s), with and without a first image that the club head covers (section 4.2).

Arrangement of the owner, centre error 0.25 px, with the aim and level uncertainty of the session calibration (0.1 degree each), 10 000 trials (table `pattern_worst`). The margin is 100 × (1 − the largest part of a target that a value uses):

| Pattern | Distance | Speed (1 %) | VLA (0.5 degree) | HLA (0.5 degree) | Margin | Largest centre error that passes (table `pattern_candidates`) |
| --- | --- | --- | --- | --- | --- | --- |
| **Selected: 8 flashes (2 + 6), 1750 µs** | 0.5 m | Pass (0.17 %) | Pass (0.21 degree) | Pass (0.38 degree) | 24 % | **0.35 px** |
| **Selected: 8 flashes (2 + 6), 1750 µs** | 0.7 m | Pass (0.14 %) | Pass (0.21 degree) | Pass (0.36 degree) | 28 % | |
| Alternative: 7 flashes (2 + 5), 2000 µs | 0.5 m | Pass (0.19 %) | Pass (0.21 degree) | Pass (0.41 degree) | 19 % | 0.25 px |
| Alternative: 7 flashes (2 + 5), 2000 µs | 0.7 m | Pass (0.15 %) | Pass (0.21 degree) | Pass (0.42 degree) | 15 % | |

The smallest margin at the distances 0.50, 0.55, 0.60, 0.65 and 0.70 m is 24 % for the selected pattern (at 0.5 m). It is 11 % for the alternative (at 0.6 m) (table `pattern_worst`). The largest centre error is for all these distances.

The rest of this section and sections 8 and 9 give the results of revision 1 for the alternative pattern (7 flashes, 2000 µs). They stay correct for that pattern.

Arrangement and flash pattern of revision 1 (7 flashes, 2000 µs), centre error 0.25 px (the design value of vision-design section 7.3), with the aim and level uncertainty of the session calibration (0.1 degree each) (table `recommended`):

| Target | 0.5 m: worst 95th percentile | 0.5 m | 0.7 m: worst 95th percentile | 0.7 m | Largest distance (table `dmax`) |
| --- | --- | --- | --- | --- | --- |
| Ball speed, 1 % | 0.19 % | **Pass** | 0.15 % | **Pass** | 1.00 m or more |
| Vertical launch angle (VLA), 0.5 degree | 0.21 degree | **Pass** | 0.21 degree | **Pass** | 1.00 m or more |
| Horizontal launch angle (HLA), 0.5 degree | 0.41 degree | **Pass** | 0.42 degree | **Pass** | 0.75 m |

What changes the result:

- With a centre error of 0.5 px, the HLA fails at 0.5 m and at 0.7 m (0.73 degree and 0.74 degree). The speed and the VLA pass. The pattern of revision 1 passes all the targets at 0.5 m and 0.7 m up to a centre error of 0.30 px (table `required_sigma_c`). At all the distances from 0.5 m to 0.7 m, it passes up to 0.25 px (table `pattern_candidates`). The selected pattern passes up to 0.35 px.
- With the firmware default of 3 flashes, 1500 µs apart (assumption A4), the HLA fails at 0.5 m and at 0.7 m with each arrangement of the study (table `tradeoff`: 0.90 degree and 1.67 degree for the recommended baseline).
- With 6 flashes (2 before, 4 after), the HLA passes at 0.7 m only with a baseline of 0.30 m and 2500 µs between the flashes, without a margin (0.48 degree, table `smallest_baseline`).
- On rendered images with the reference estimator (section 9.2), the shot values have a 95th percentile of 0.56 % or less (speed), 0.021 degree or less (VLA) and 0.28 degree or less (HLA), without the calibration terms. The speed has a bias of −0.32 % to −0.44 % from the side light (section 9.2).

### 3.3 Other results

| Item | Result | Section |
| --- | --- | --- |
| What the selected pattern needs from the trigger | The first flash 3500 µs before the impact (2 × 1750 µs), the sequence 12 262 µs, a camera exposure of 12 262 µs + `flash_delay_us`. The impact sound comes in the blank window of the firmware (issue #162). | 7.4.3 |
| Objects that do not move, 8 flashes against 7 | The tee is saturated with 7 and with 8 flashes. At 0.5 m the mat at the foot of the tee is above the threshold of the detector with 7 and with 8 flashes (48 and 55 grey levels). The ball at rest gets only the 2 flashes before the impact: the same for 7 and 8 flashes. No moving ball image is saturated. 8 flashes do not change a result of this check. | 7.4.5 |
| Ball at rest | At 0.5 m the reference estimator finds no circle for the ball at rest (with 2 and with 1 flash before the impact): its region joins the tee and the mat. At 0.6 m and 0.7 m the position error is 1.7 mm or less (9 µs of launch time at 60 m/s). | 9.5 |
| Rendered check of the selected pattern | Spread 0.211 px to 0.321 px, the same bias as before; the end-to-end values pass | 9.4 |
| Camera exposure | 12 462 µs or more for the selected pattern: 3.88 times the exposure of the pattern of 3 flashes, 1500 µs apart (the firmware default until version 0.6.0). The light that is not from the strobe increases in the same ratio. Not examined. | 7.4.3, O16 |
| Ball image diameter | 113.8 px at 0.5 m, 94.8 px at 0.6 m, 81.3 px at 0.7 m | 10 |
| Ball image size for measured spin | Sufficient in the first-order estimate. Task V8-T1 must confirm it with the real marking pattern | 10 |
| Light on the ball at 0.7 m | 0.508 of the light at 0.5 m (mean grey level of the rendered images; the inverse square gives 0.510) | 12 |
| Centre error of a moving ball image (reference estimator) | Random part (spread) 0.248 px. Bias toward the strobe: 0.64 px to 1.39 px in x, and the radius is 0.73 px to 1.23 px too small | 9.1 |
| Centre error of a fixture ball (reference estimator) | 0.54 px at 0.7 m and 0.94 px to 0.96 px at 0.5 m. Requirement FX-1 for the recommended arrangement: 0.239 px. **Fail.** | 9.3, 14 |
| Calibration fixture | The positions of the balls do not change. FX-1 and the camera assumptions of the fixture specification (section 6.1) must change | 14 |

## 4. Method

The study has three levels. This document keeps their results apart.

### 4.1 Level 1: the error model (first order)

The module `flopshot.analysis.errors` contains the formulas of vision-design section 9 (vision-design section 12.1). The study calculates the printed numbers of vision-design sections 8.7.1, 9 and 14.1 and of calibration-fixture-spec sections 5.3 and 5.4 again (table `printed_check`, 316 values). Section 15 gives the values that do not agree.

### 4.2 Level 2: Monte Carlo with the real projection

The Monte Carlo does not use the formulas of section 9. For each configuration it does these steps (module `flopshot.synth.study.montecarlo`):

1. Put the unit at the session distance with the arrangement (section 6). The session distance is the distance from camera A to the reference point (vision-frames section 6.3).
2. Make a shot of a shot class with random launch angles, and a random time of the first flash after the launch (uniform in one interval).
3. Calculate the true ball centres at the image times of the flashes after the launch (the flight of `flopshot.synth`, with gravity) and their images in the two cameras (the pinhole of the nominal lens).
4. Keep a flash only if the full ball is in the two images (the common view). If the case is "covered", remove the first image after the launch (the club head covers it, vision-design section 5, fact 2).
5. Add a random error of `σc` to `x` and to `y` of each centre (independent for each image and each camera, assumption A1).
6. Triangulate each flash (vision-design 8.3 step 2), fit the positions with the covariance of each position and with gravity (8.4 steps 1 and 2), and calculate the speed, the VLA and the HLA (vision-frames section 8.2).
7. Compare with the truth. Add a random error of the aim (0.1 degree) and of the level (0.1 degree) of the session calibration (vision-design section 8.5).

The shot classes (first values):

| Class | Speed | VLA | HLA |
| --- | --- | --- | --- |
| Driver | 60 m/s | 9 to 15 degrees | −4 to +4 degrees |
| Short iron | 35 m/s | 16 to 24 degrees | −4 to +4 degrees |

The sweep (table `sweep`, 15 120 configurations of 1000 trials each):

| Parameter | Values |
| --- | --- |
| Baseline | 0.06, 0.10, 0.15, 0.20, 0.25, 0.30 m |
| Orientation | Parallel, toed |
| Session distance | 0.50, 0.55, 0.60, 0.65, 0.70 m |
| Flash pattern | 3 flashes 1500 µs apart (assumption A4); 2 before and 3, 4, 5 or 6 after the impact, 1500, 1750, 2000, 2250 or 2500 µs apart |
| Centre error `σc` | 0.1, 0.25, 0.5 px |
| Shot class | Driver, short iron |
| First image covered | No, yes |

The final table of the recommendation (table `recommended`) uses 10 000 trials for each configuration. The Monte Carlo also gives the linear uncertainty of each trial. In the sweep (`σc` = 0.25 px, the configurations with 90 % or more valid trials), the HLA error divided by this uncertainty has a standard deviation of 0.928 to 1.083 (table `summary`). Thus the linear model and the Monte Carlo agree.

### 4.3 Level 3: rendered images and a reference estimator

The renderer of `flopshot.synth` makes the frames: motion blur over the flash width, Lambert light from one strobe, shot noise and read noise, 8 bits. The study adds the blur of the lens (section 11). Then a reference estimator measures each ball image (module `flopshot.synth.study.estimator`).

**The reference estimator is for this study only. It is not the first detector.** It follows the steps of vision-design section 7.3 in a short form: a threshold, radial lines from the centroid of the region, the maximum of the gradient on each line with a sub-pixel parabola, an algebraic circle fit, and a geometric fit with a Huber weight and a weight from the gradient. On a flat disc without noise its centre error is less than 0.02 px (test `test_reference_estimator_on_a_sharp_disc`).

The study then uses the centres of the estimator in the triangulation and the fit, and compares the shot values with the truth (end to end, table `rendered_e2e`).

## 5. Assumptions

| No. | Assumption | Effect |
| --- | --- | --- |
| S1 | The nominal lens without distortion: f = 1333.3 px, 1280 × 800 px, centre of the image at (639.5, 399.5) | The real lens has distortion. The camera calibration corrects it. The residual adds to `σc` near the edges (vision-design 9.6). |
| S2 | The cameras are level. The baseline is horizontal and along the target line. The unit is perpendicular to the target line (assumption A3). | A turned unit changes the common view on the target line. |
| S3 | The user puts the unit so that the tee is 0.08 m from the left edge of the common view (on the side where the club comes from). The study moves the unit along the target line for each distance to get this. | This is a setup requirement (section 13). The app must show the place of the tee in the preview. |
| S4 | Two shot classes (section 4.2), right-handed player only | Other launch angles change the vertical extent of the images. VLA above 24 degrees is not examined. |
| S5 | The trigger puts 2 flashes before the launch. The time of the first flash after the launch is uniform in one interval. | A different trigger time changes the number of moving images. |
| S6 | The club head covers zero or one image (the first image after the launch) | Vision-plan section 7 |
| S7 | The aim and the level of the session calibration each have an uncertainty of 0.1 degree (vision-design 8.5, first value) | A larger value adds to the VLA and the HLA. |
| S8 | The random centre error is the same in `x` and `y` and independent for each image and each camera (assumption A1). The bias of the centre (section 9) is not in the Monte Carlo. The end-to-end calculation on rendered images includes it. | Section 9 |
| S9 | The strobe is one point source between the two cameras, 0.05 m above the centre of the baseline. Its energy is the same at all distances: the brightest pixel of a moving ball image is 220 grey levels at 0.5 m without noise. | Section 12 |
| S10 | F2.0 (value of the seller, not measured), 850 nm | Section 11 |
| S11 | Air drag is not in the Monte Carlo (assumption A10) | A constant speed bias of approximately 0.1 % |

## 6. Camera arrangement

### 6.1 Baseline and orientation

The error of the HLA depends on the baseline (vision-design 9.4). A larger baseline decreases it. But with parallel cameras, a larger baseline makes the common view smaller by the baseline. At 0.5 m the view of one camera is 0.47 m wide. With parallel cameras and a baseline of 0.25 m, the common view on the target line is only 0.16 m at 0.5 m (table `views`). Then a fast ball leaves the common view after 2 images.

Cameras that are turned toward each other keep the common view. The turn does not make the angle between the two lines of sight larger (vision-design 9.4). It moves the view of each camera onto the same part of the target line.

Smallest baseline that passes all three targets at all distances from 0.5 m to 0.7 m, with a margin of 10 % (95th percentile less than 0.9 × the target), `σc` = 0.25 px (table `smallest_baseline`, selected rows):

| Flashes | Pattern | Toed cameras | Parallel cameras |
| --- | --- | --- | --- |
| 3 | 3 after the impact, 1500 µs (A4) | No baseline passes | No baseline passes |
| 5 | 2 + 3, all intervals | No baseline passes | No baseline passes |
| 6 | 2 + 4, 2500 µs | 0.30 m without the margin (HLA 0.48 degree) | No baseline passes |
| 7 | 2 + 5, 1750 µs | 0.30 m | No baseline passes |
| 7 | **2 + 5, 2000 µs** | **0.25 m** | No baseline passes |
| 8 | 2 + 6, 1500 µs or 1750 µs | 0.20 m | No baseline passes |

The rule of the recommendation (function `step_select`): the fewest flashes, then the smallest baseline, then the shortest interval. Thus the recommendation is 0.25 m, toed, 7 flashes at 2000 µs.

Options for the owner:

- 8 flashes (2 + 6 at 1500 µs or 1750 µs) permit a baseline of 0.20 m (a narrower enclosure, more radiation for each shot).
- A baseline of 0.30 m gives more margin to the HLA with the recommended pattern (table `tradeoff`).

The owner decided on 10 December 2026: 0.25 m, cameras turned toward each other, and a maximum of 8 flashes. Section 7.4 selects the pattern for this arrangement.

### 6.2 Common view

Recommended arrangement (table `views`). The interval is along the target line, 30 mm above the mat, for a full ball in the two images. The vertical interval is at the centre of the view.

| Distance | Common view along the target line | Width | Vertical common view | Camera A along the target line |
| --- | --- | --- | --- | --- |
| 0.5 m | −0.080 m to 0.370 m | 0.45 m | −0.030 m to 0.230 m | 0.020 m |
| 0.6 m | −0.080 m to 0.421 m | 0.50 m | −0.060 m to 0.260 m | 0.046 m |
| 0.7 m | −0.080 m to 0.470 m | 0.55 m | −0.089 m to 0.289 m | 0.070 m |

At 0.5 m, a driver at 60 m/s does not keep all 5 images after the launch in the common view: the Monte Carlo uses 3.13 images for each shot on average (2.13 with a covered first image, table `recommended`). The result passes with these images.

**Measured unit (issue #218, section 20).** The design values are those of the table above (table `views`, the same values in `design-unit/views.csv`). The measured values are from `measured/views.csv`. The placement is the same rule for the two units: the tee 0.08 m from the left edge of the common view of the placement rule (the image of the ball centre with a margin of the pinhole radius f R / Z). With a lens with distortion the ball image is smaller near the edges of the image. Thus the table also gives the interval in which the true outline of the ball is in the two images (columns `common_*` of `measured/views.csv`). Section 20.3 gives the two rules.

| Distance | Design: common view, width | Measured unit, rule of the placement: common view, width | Measured unit, true outline: common view, width | Vertical common view, design / measured | Camera A along the target line, design / measured |
| --- | --- | --- | --- | --- | --- |
| 0.5 m | −0.080 m to 0.370 m, 0.450 m | −0.080 m to 0.377 m, 0.457 m | −0.085 m to 0.380 m, 0.465 m | −0.030 m to 0.230 m / −0.039 m to 0.209 m | 0.020 m / 0.052 m |
| 0.55 m | −0.080 m to 0.397 m, 0.477 m | −0.080 m to 0.4275 m, 0.508 m | −0.084 m to 0.430 m, 0.514 m | −0.045 m to 0.2445 m / −0.054 m to 0.2215 m | 0.034 m / 0.071 m |
| 0.6 m | −0.080 m to 0.421 m, 0.501 m | −0.080 m to 0.456 m, 0.536 m | −0.0835 m to 0.458 m, 0.5415 m | −0.060 m to 0.2595 m / −0.070 m to 0.2345 m | 0.0455 m / 0.087 m |
| 0.65 m | −0.080 m to 0.446 m, 0.526 m | −0.080 m to 0.484 m, 0.564 m | −0.084 m to 0.486 m, 0.570 m | −0.074 m to 0.274 m / −0.085 m to 0.247 m | 0.058 m / 0.102 m |
| 0.7 m | −0.080 m to 0.470 m, 0.550 m | −0.080 m to 0.5115 m, 0.5915 m | −0.0835 m to 0.514 m, 0.598 m | −0.089 m to 0.2885 m / −0.101 m to 0.2595 m | 0.070 m / 0.118 m |

The grid of these intervals has steps of 0.0005 m. A value that is exactly between two steps of 0.001 m, and that `results.md` of its folder and this document rounded in different directions, has 4 digits here (the value of the CSV file). The first table of this section is not changed: it gives 0.260 m, 0.289 m and 0.046 m for the design values 0.2595 m, 0.2885 m and 0.0455 m.

- The common view of the measured unit is wider: 0.465 m against 0.450 m at 0.5 m (3 %), 0.5415 m against 0.501 m at 0.6 m (8 %) and 0.598 m against 0.550 m at 0.7 m (9 %), with the true outline. The focal length that is 3 % longer makes the view of a pinhole smaller. The distortion makes the view larger at the edges, and the result is a wider view.
- The vertical common view is smaller, and its top is lower: 0.209 m against 0.230 m at 0.5 m, 0.2595 m against 0.2885 m at 0.7 m. The image centres of the two cameras are 48 pixels and 27 pixels above the centre of the sensor (`measured/unit.csv`). Thus each camera sees more below its optical axis and less above it (table `lens_view` below).
- With the same rule for the tee, the unit is 0.032 m (at 0.5 m) to 0.048 m (at 0.7 m) farther toward the target than the design.
- With the true outline, the left edge of the common view is 0.0835 m to 0.0845 m behind the tee (0.080 m with the placement rule).

The view of each camera alone (the interval of the target line of which each point is in the image; `views.csv`, columns `camera_a_*` and `camera_b_*`):

| Distance | View of camera A alone, design / measured | View of camera B alone, design / measured |
| --- | --- | --- |
| 0.5 m | −0.101 m to 0.394 m / −0.109 m to 0.407 m | −0.104 m to 0.391 m / −0.113 m to 0.4215 m |
| 0.6 m | −0.100 m to 0.4965 m / −0.106 m to 0.512 m | −0.1555 m to 0.441 m / −0.160 m to 0.480 m |
| 0.7 m | −0.100 m to 0.597 m / −0.106 m to 0.614 m | −0.207 m to 0.490 m / −0.210 m to 0.536 m |

The field of view of each lens, in degrees from the optical axis to each edge of the image and to the corners (table `lens_view`; the point of the left edge and of the right edge is on the row of the image centre `cy`, the point of the top edge and of the bottom edge is on the column of the image centre `cx`; for the design this is the middle of each edge, and the note of the table in `results.md` uses the words "the middle of each edge" for the two units; the design values are those of table `lens_view` of revision 1):

| Camera | Left | Right | Horizontal | Up | Down | Vertical | Corners |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Design (each camera) | 25.6 | 25.6 | 51.3 | 16.7 | 16.7 | 33.4 | 29.5 |
| Measured, camera A | 29.7 | 24.3 | 54.0 | 14.7 | 18.8 | 33.5 | 28.6 to 35.3 |
| Measured, camera B | 29.2 | 24.9 | 54.1 | 15.6 | 17.9 | 33.5 | 29.5 to 34.4 |

The lenses of the measured unit see 54.0 and 54.1 degrees horizontally (design 51.3 degrees). The view is not symmetric, because the image centre is not the centre of the sensor: 29.7 degrees to the left and 24.3 degrees to the right for camera A. Section 13 gives the effect on requirement E5.

The size of the ball image (table `ball_size`; the radius is that of the true circle of the ball image, a ball on the target line, 30 mm above the mat):

| Distance | Camera | Radius on the axis, design / measured | Radius at the tee | Radius at the far end of the common view | Size of 1 px on the axis | Movement in 12 µs at 60 m/s |
| --- | --- | --- | --- | --- | --- | --- |
| 0.5 m | A | 56.9 / 58.6 px | 61.2 / 59.2 px | 54.2 / 49.3 px | 0.375 / 0.364 mm | 1.92 / 1.98 px |
| 0.5 m | B | 56.9 / 58.5 px | 54.7 / 50.8 px | 65.1 / 58.6 px | 0.375 / 0.365 mm | 1.92 / 1.98 px |
| 0.6 m | A | 47.4 / 48.8 px | 51.3 / 49.1 px | 45.1 / 41.9 px | 0.450 / 0.437 mm | 1.60 / 1.65 px |
| 0.6 m | B | 47.4 / 48.8 px | 45.5 / 43.2 px | 54.1 / 48.5 px | 0.450 / 0.437 mm | 1.60 / 1.65 px |
| 0.7 m | A | 40.6 / 41.8 px | 44.2 / 42.0 px | 38.7 / 36.9 px | 0.525 / 0.510 mm | 1.37 / 1.41 px |
| 0.7 m | B | 40.6 / 41.8 px | 39.0 / 37.6 px | 46.3 / 41.6 px | 0.525 / 0.510 mm | 1.37 / 1.41 px |

On the optical axis the ball image of the measured unit is 3 % larger (the focal length). At the far end of the common view it is smaller than the design, because the distortion makes the image smaller near the edges: 49.3 px against 54.2 px (camera A, 0.5 m).

### 6.3 Turn angle for the baseline of 0.25 m

The owner decided that the cameras turn toward each other. The study examined the turn angle again for the baseline of 0.25 m and the selected and alternative patterns (table `pattern_toe`, 10 000 trials, `σc` = 0.25 px). The turn angle is atan(b / 2 / c). `c` is the distance from the centre of the baseline at which the two optical axes cross.

| Axes cross at | Turn of each camera | Common view at 0.5 m / 0.6 m / 0.7 m | Worst part of a target, selected pattern (8 flashes, 1750 µs) | Worst part of a target, alternative (7 flashes, 2000 µs) |
| --- | --- | --- | --- | --- |
| 0.45 m | 15.5 degrees | 0.385 / 0.422 / 0.458 m | 1.29 (**fail**) | 1.39 (**fail**) |
| 0.50 m | 14.0 degrees | 0.411 / 0.453 / 0.494 m | 0.98 (no margin) | 1.20 (**fail**) |
| **0.60 m** | **11.8 degrees** | **0.450 / 0.501 / 0.550 m** | **0.76** | **0.89** |
| 0.70 m | 10.1 degrees | 0.408 / 0.536 / 0.591 m | 0.89 | 0.85 |
| 0.80 m | 8.9 degrees | 0.376 / 0.514 / 0.622 m | 0.94 (no margin) | 0.86 |
| 1.00 m | 7.1 degrees | 0.332 / 0.465 / 0.588 m | 0.93 (no margin) | 1.04 (**fail**) |

The worst part is the largest value of the three distances. "No margin" is 0.9 or more.

Result: **keep 11.8 degrees** (the axes cross at 0.60 m, the centre of the range). It gives the widest common view at 0.5 m and the largest margin for the selected pattern. A larger turn makes the common view smaller at 0.6 m and 0.7 m. A smaller turn makes it smaller at 0.5 m. With 10.1 to 11.8 degrees the two patterns pass with the margin. The camera calibration measures the real turn. The mount must hold the turn of 11.8 degrees. The study did not calculate a tolerance between the grid values.

## 7. Flash pattern

### 7.1 Number and interval

**Recommendation of revision 1: 7 flashes, 2000 µs apart. 2 flashes before the impact and 5 flashes after it.** Flash width 12 µs (firmware default). The rule of revision 1 (section 6.1) selects the fewest flashes. In revision 2 this pattern is the alternative. Section 7.4 selects the pattern for the arrangement of the owner.

| Requirement | Pattern of revision 1 | Source |
| --- | --- | --- |
| 1 flash or more before the impact (ball at rest, launch time) | 2 | Vision-design 5.1 |
| 2 club images or more before the impact | 2 | Vision-design 5.1 |
| 3 moving images and 1 more that the club head can cover | 5 after the impact | Vision-design 5.1 |
| Images in the common view | 3.13 to 5 images in the fit (table `recommended`) | Section 6.2 |
| Below the spin limit 30 / Δt | 15 000 RPM | Vision-design 8.7.1 |
| Strobe rules: 16 flashes or less, 400 µs or more between flashes, 500 ms or less | 7 flashes, 1988 µs between flashes, 12 012 µs | Controller link 7.7 |
| First flash before the impact | 4000 µs (2 × Δt) | Vision-design 5.1 |
| Ball images that do not touch | Above 21.3 m/s (2 R / Δt) | Table `flash_plans` |

Why more than 6 flashes: the budget of vision-design 5.1 (5 or 6 flashes) gives each value. It does not give the accuracy of the HLA at 0.7 m. A short iron at 35 m/s with a covered first image keeps 3 images from 4 flashes after the impact. With `σc` = 0.25 px, this fails the HLA at 0.7 m for each baseline up to 0.25 m (table `tradeoff`: 0.63 degree with 2 + 4 at 2000 µs and a baseline of 0.25 m). One more flash after the impact makes the fit 4 images or more.

Why 2000 µs: a longer interval decreases the HLA error (vision-design 9.4), but a fast ball then leaves the common view at 0.5 m. 2250 µs and 2500 µs give fewer images for a covered driver at 0.5 m and fail (table `smallest_baseline`). The spin limit at 2000 µs is 15 000 RPM. At 2500 µs it is 12 000 RPM.

The pattern needs a firmware setting only: `flash_count` 7, `flash_period_us` 2000 (controller link 7.7). The trigger must come 4000 µs plus the camera delay plus `flash_delay_us` before the impact (vision-design 5.1). The exposure of each camera must contain 12 012 µs of flashes plus `flash_delay_us`. Section 17 lists these as open items.

### 7.2 Comparison with the plans of the sweep

Largest centre error at which all three targets pass at 0.5 m and 0.7 m, recommended arrangement (table `required_sigma_c`):

| Pattern | Flashes | Spin limit | Largest `σc` |
| --- | --- | --- | --- |
| 3 after, 1500 µs (A4) | 3 | 20 000 RPM | 0.05 px |
| 2 + 3, 2500 µs | 5 | 12 000 RPM | 0.10 px |
| 2 + 4, 2000 µs | 6 | 15 000 RPM | 0.15 px |
| 2 + 4, 2500 µs | 6 | 12 000 RPM | 0.20 px |
| 2 + 5, 1750 µs | 7 | 17 143 RPM | 0.25 px |
| **2 + 5, 2000 µs** | **7** | **15 000 RPM** | **0.30 px** |
| 2 + 6, 1750 µs | 8 | 17 143 RPM | 0.35 px |

### 7.3 Safety calculation

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. THE PRODUCT IS USED IN HOMES WITH CHILDREN AND ANIMALS.**

**CAUTION: THE EXPOSURE CALCULATION OF THE SAFETY DOCUMENT IS FOR 7 FLASHES, 2000 µs APART, AND FOR 8 FLASHES, 1500 µs OR MORE APART. DO THE CALCULATION AGAIN BEFORE YOU USE A PATTERN WITH MORE FLASHES OR WITH A SHORTER TIME BETWEEN THE FLASHES (VISION-DESIGN 5.1, CONTROLLER LINK 7.7). DO NOT USE CALIBRATION FLASHES BEFORE TASK V3-T9 GIVES THEIR CALCULATION.**

This study does not state that a pattern is safe. [The safety document](../../docs/safety.md), section 2.4, gives the exposure calculation and the bank calculation for 7 or 8 flashes that are 1500 µs or more apart, with each flash width to the hardware limit of 52 µs (10 December 2026). It includes the watch flashes between the shots. It does not include the calibration flashes. The owner must accept the calculation before the firmware uses a new pattern.

Only the patterns in this range are candidates in section 7.4. The selected pattern and the alternative are in this range:

| Pattern | Flashes | Time between the flashes (start to start) | First flash start to last flash end | Light of the last flash with flashes of 12 µs (safety section 2.4) |
| --- | --- | --- | --- | --- |
| Selected | 8 | 1750 µs | 12 262 µs | 94 % of the first flash (worst case 93 %) |
| Alternative | 7 | 2000 µs | 12 012 µs | 95 % of the first flash (worst case 94 %) |

If the option of section 12.2 (a wider flash at 0.7 m, 24 µs) is used, the flash width stays in the range of section 2.4 (52 µs or less). Section 2.4 gives the light of the last flash for wider flashes for 7 flashes only.

### 7.4 Pattern for the arrangement of the owner (revision 2)

#### 7.4.1 Candidates and rule

The owner decided on 10 December 2026 ([critical path](../../docs/critical-path.md)): 0.25 m between the cameras, each camera turned toward the other, and a maximum of 8 flashes. [Safety section 2.4](../../docs/safety.md) covers 7 or 8 flashes that are 1500 µs or more apart. The study compares these candidates at this arrangement (function `step_pattern`, module `flopshot.synth.study.pattern`):

| Parameter | Values |
| --- | --- |
| Flashes | 7, 8 |
| Flashes before the impact | 1, 2 (the other flashes come after the impact) |
| Time between the flashes | 1500, 1750, 2000 µs |
| Flash width | 12 µs (firmware default) |
| Session distance | 0.50, 0.55, 0.60, 0.65, 0.70 m |
| Monte Carlo | As section 4.2: two shot classes, with and without a covered first image, `σc` = 0.25 px, the calibration terms, 10 000 trials for each configuration |

The name of a candidate is `B + A, Δt`: `B` flashes before the impact, `A` after it.

The rule of the selection (function `select_pattern`):

1. The candidate is in the range of safety section 2.4.
2. It meets vision-design 5.1: 2 flashes or more before the impact (2 club images for the club speed from the images) and 4 or more after it.
3. It passes the three targets with the margin of 10 % (95th percentile less than 0.9 × the target) at each distance from 0.50 m to 0.70 m.
4. Order: the largest centre error `σc` at which it passes all targets at all distances (grid of 0.05 px, 1000 trials), then the smallest part of the targets that it uses, then the fewest flashes, then the shortest sequence.
5. The alternative: the first candidate of this order with the other number of flashes.

Why the centre error is first in the order: the real detector did not exist at the time of revision 2 (section 19 gives its result now). Its centre error is the largest unknown of the study (section 9.1: the reference estimator has a spread of 0.248 px and a bias of approximately 1 px). Safety section 2.4 covers 7 and 8 flashes. Thus the study selects the pattern that permits the largest centre error. Revision 1 selected the fewest flashes first (section 6.1). That rule gave 7 flashes.

#### 7.4.2 Accuracy

The speed and the VLA pass with a large margin for all candidates at all distances: the 95th percentile is 0.20 % or less for the speed and 0.22 degree or less for the VLA (table `pattern_worst`). The HLA sets the result:

| Candidate | Flashes | Meets 5.1 | HLA, 95th percentile at 0.5 / 0.6 / 0.7 m | Smallest margin, 0.50 m to 0.70 m | Largest `σc` | Passes with the margin |
| --- | --- | --- | --- | --- | --- | --- |
| 1 + 6, 1500 µs | 7 | No | 0.30 / 0.33 / 0.40 degree | 19 % | 0.35 px | Yes |
| 1 + 6, 1750 µs | 7 | No | 0.38 / 0.33 / 0.35 degree | 23 % | 0.30 px | Yes |
| 1 + 6, 2000 µs | 7 | No | 0.41 / 0.46 / 0.37 degree | 8 % | 0.25 px | No |
| 2 + 5, 1500 µs | 7 | Yes | 0.33 / 0.43 / 0.55 degree | −10 % (**fail** at 0.7 m) | 0.20 px | No |
| 2 + 5, 1750 µs | 7 | Yes | 0.38 / 0.38 / 0.46 degree | 7 % | 0.25 px | No |
| **2 + 5, 2000 µs (alternative)** | **7** | **Yes** | **0.41 / 0.44 / 0.42 degree** | **11 %** | **0.25 px** | **Yes** |
| 1 + 7, 1500 µs | 8 | No | 0.30 / 0.31 / 0.33 degree | 34 % | 0.45 px | Yes |
| 1 + 7, 1750 µs | 8 | No | 0.37 / 0.33 / 0.36 degree | 26 % | 0.35 px | Yes |
| 1 + 7, 2000 µs | 8 | No | 0.41 / 0.46 / 0.37 degree | 9 % | 0.25 px | No |
| 2 + 6, 1500 µs | 8 | Yes | 0.29 / 0.32 / 0.40 degree | 19 % | 0.30 px | Yes |
| **2 + 6, 1750 µs (selected)** | **8** | **Yes** | **0.38 / 0.34 / 0.36 degree** | **24 %** | **0.35 px** | **Yes** |
| 2 + 6, 2000 µs | 8 | Yes | 0.40 / 0.45 / 0.38 degree | 9 % | 0.25 px | No |

Each value is the worst of the two shot classes, with and without a covered first image, with the calibration terms. The tables `pattern_worst` (all five distances) and `pattern_accuracy` (each class and case) give all the values.

Section 8.4 gives the values of the selected pattern and of the alternative for the measured unit (issue #218). The candidates and the selection of this section were not calculated again: they are the record of the design decision.

What the table shows:

- The flashes before the impact do not change the fit. Thus `1 + A` and `2 + A` give almost the same values (different random numbers only).
- At 0.5 m the common view limits the result. A longer interval puts fewer images of a fast ball in the common view. 2000 µs is worst at 0.5 m and 0.6 m.
- At 0.7 m the common view is wider. A short interval with few images after the impact is then worst: 2 + 5 at 1500 µs fails the HLA at 0.7 m.
- With 6 images after the impact at 1750 µs, the worst driver shot keeps 3 images in the common view at 0.5 m and 4 at 0.6 m and 0.7 m (section 7.4.4).

#### 7.4.3 What each candidate needs from the trigger and the cameras

Table `pattern_candidates`. Lead: the first flash before the impact (`B` × Δt, vision-design 5.1). The trigger must come this time plus the camera delay plus `flash_delay_us` before the impact. Exposure: the shortest camera exposure, `flash_delay_us` (first value 200 µs) + the sequence. Blank window: the firmware ignores the microphone and the radar from the first flash to the end of the last flash + 1500 µs (issue #162). Impact sound: the time at which the sound of the impact comes to the unit, after the first flash (0.5 m to 0.7 m, 343 m/s).

| Candidate | Lead of the first flash | Sequence (first flash start to last flash end) | Shortest camera exposure | End of the blank window after the first flash | Impact sound after the first flash |
| --- | --- | --- | --- | --- | --- |
| 1 + 6, 1500 µs | 1500 µs | 9012 µs | 9212 µs | 10 512 µs | 1458 to 3541 µs |
| 1 + 6, 1750 µs | 1750 µs | 10 512 µs | 10 712 µs | 12 012 µs | 1458 to 3791 µs |
| 1 + 6, 2000 µs | 2000 µs | 12 012 µs | 12 212 µs | 13 512 µs | 1458 to 4041 µs |
| 2 + 5, 1500 µs | 3000 µs | 9012 µs | 9212 µs | 10 512 µs | 2958 to 5041 µs |
| 2 + 5, 1750 µs | 3500 µs | 10 512 µs | 10 712 µs | 12 012 µs | 3208 to 5541 µs |
| **2 + 5, 2000 µs (alternative)** | **4000 µs** | **12 012 µs** | **12 212 µs** | **13 512 µs** | **3458 to 6041 µs** |
| 1 + 7, 1500 µs | 1500 µs | 10 512 µs | 10 712 µs | 12 012 µs | 1458 to 3541 µs |
| 1 + 7, 1750 µs | 1750 µs | 12 262 µs | 12 462 µs | 13 762 µs | 1458 to 3791 µs |
| 1 + 7, 2000 µs | 2000 µs | 14 012 µs | 14 212 µs | 15 512 µs | 1458 to 4041 µs |
| 2 + 6, 1500 µs | 3000 µs | 10 512 µs | 10 712 µs | 12 012 µs | 2958 to 5041 µs |
| **2 + 6, 1750 µs (selected)** | **3500 µs** | **12 262 µs** | **12 462 µs** | **13 762 µs** | **3208 to 5541 µs** |
| 2 + 6, 2000 µs | 4000 µs | 14 012 µs | 14 212 µs | 15 512 µs | 3458 to 6041 µs |

- The study assumes that the image time of the first flash after the impact is 0 to Δt after the impact (assumption S5). Thus the first flash comes (`B` − 1) × Δt to `B` × Δt before the impact (1750 µs to 3500 µs for the selected pattern). The trigger must come `B` × Δt plus the camera delay plus `flash_delay_us` before the impact (vision-design 5.1). If it comes later, the frame can have fewer flashes before the impact.
- **The camera exposure is long.** The selected pattern needs 12 462 µs or more: 3.88 times the 3212 µs of the pattern of 3 flashes, 1500 µs apart, which was the firmware default until version 0.6.0 (column `exposure_ratio_default`). The 850 nm filter passes the part of sunlight and of lamp light at 850 nm. That light increases in proportion to the exposure; the light of the strobe does not. The renderer has no light that is not from the strobe (assumption A7). O16 lists this.
- **For all candidates, the impact sound comes in the blank window.** A shorter pattern does not correct this. Issue #162 gives the possible changes of the firmware.
- The selected pattern needs a lead of 3500 µs: 500 µs less than the alternative. The radar detector evaluates blocks of 5 ms (issue #162).

#### 7.4.4 Common view, fast balls and slow balls

Table `pattern_worst`. The images after the impact in the common view for the worst shot of the class (the corners of the launch angles, the last image `A` × Δt after the impact):

| Candidate | Driver 60 m/s: images in the common view at 0.5 / 0.6 / 0.7 m | All images in the common view up to (driver launch angles) at 0.5 / 0.6 / 0.7 m | Short iron 35 m/s at 0.5 m | Images touch below (2 R / Δt) | Spin limit (30 / Δt) |
| --- | --- | --- | --- | --- | --- |
| **2 + 6, 1750 µs (selected)** | 3 / 4 / 4 of 6 | 33.9 / 40.0 / 44.7 m/s | 5 of 6 | 24.4 m/s | 17 143 RPM |
| 2 + 5, 2000 µs (alternative) | 2 / 3 / 3 of 5 | 35.7 / 42.0 / 46.9 m/s | 5 of 5 | 21.3 m/s | 15 000 RPM |
| 2 + 6, 1500 µs | 3 / 4 / 5 of 6 | 39.6 / 46.7 / 52.1 m/s | 6 of 6 | 28.4 m/s | 20 000 RPM |

- **A fast ball does not keep all its images in the common view.** At 60 m/s the images after the third (0.5 m) or the fourth (0.6 m and 0.7 m) leave the common view with the selected pattern. The Monte Carlo includes this: the fit of a covered driver at 0.5 m has 2.59 images on average (2.14 with the alternative). The targets pass with these images.
- **A slow chip gives images that overlap.** Below 24.4 m/s two consecutive images of the selected pattern touch (21.3 m/s with the alternative). A chip of 15 m/s moves 26 mm in 1750 µs: the images overlap by approximately 40 % of the diameter. The targets of Vision 4 are for full swings. Vision 7 needs its own method for slow balls (task V7-T1).

#### 7.4.5 Objects that do not move

An object that does not move gets the light of each flash (vision-design 5, fact 1). The study rendered one shot of each class for each candidate at 0.5 m, 0.6 m and 0.7 m with the renderer of `flopshot.synth` (the ball, the tee and the mat; mat albedo 0.12, tee 0.80, ball 0.90; no noise; the strobe between the cameras with the energy of section 12). The threshold of the first detector is the median of the frame + 40 grey levels (vision-design 7.3 step 2). In these frames it is 40 grey levels. Table `pattern_light_summary`, 2 flashes before the impact:

| Item | 7 flashes (2 + 5): 0.5 / 0.6 / 0.7 m | 8 flashes (2 + 6): 0.5 / 0.6 / 0.7 m |
| --- | --- | --- |
| Ball at rest: part of the pixels at 255 | 0.65 / 0.21 / 0.00 | 0.66 / 0.22 / 0.00 |
| Tee: part of the pixels at 255 | 0.66 / 0.62 / 0.54 | 0.70 / 0.63 / 0.61 |
| Mat beside the foot of the tee | 48 / 29 / 19 grey levels | 55 / 33 / 21 grey levels |
| Part of the frame (no ball, no tee) above the threshold | 19.9 / 19.6 / 19.3 % | 21.8 / 21.3 / 21.0 % |
| Moving ball images: largest part at 255 | 0.05 or less | 0.05 or less |
| Moving ball images: smallest contrast to the mat around them | 156 / 103 / 71 grey levels | 156 / 103 / 71 grey levels |
| Last moving image with the light of the last flash (worst case of safety 2.4) | 147 / 97 / 67 grey levels or more | 145 / 96 / 66 grey levels or more |

(Each value is the worst of the three intervals, the two cameras and the two shot classes.)

- **The ball at rest gets only the flashes before the impact.** Its saturation is the same for 7 and 8 flashes. With 2 flashes before the impact it is saturated at 0.5 m and 0.6 m. The vision design accepts this (vision-design 7.3, 8.2 step 1). Section 9.5 gives the centre error of the ball at rest: at 0.5 m the reference estimator finds no circle, because its region joins the tee and the mat. With 1 flash before the impact, less than 1 % of its pixels are at 255 (table `pattern_light`).
- **The tee is saturated with 7 and with 8 flashes** (more than half of its pixels at all distances).
- **The mat near the unit is above the threshold of the detector in approximately one fifth of the frame** with 7 and with 8 flashes. This is the mat between the unit and the ball (the bottom of the frame). At 0.5 m the mat at the foot of the tee is above the threshold with 7 and with 8 flashes. Then the region of the ball at rest joins the tee and the mat. The moving ball images are above this part of the mat: the mat around them is 12 grey levels or less.
- **8 flashes do not change a result of this check.** They give 1/7 more light to the tee and the mat. No moving ball image is saturated (the flag `saturated` of vision-design 10.1 needs more than 0.1). The smallest contrast of a moving image (66 grey levels with the light of the last flash) is more than the step of the threshold (40 grey levels).
- The mat of the renderer is a flat surface with one albedo. A real mat or carpet in infrared light can be brighter. The real values must be measured (section 17).

#### 7.4.6 Selected pattern and firmware settings

**Selected: 8 flashes, 1750 µs apart. 2 flashes before the impact and 6 after it.**

Reasons:

- It is in the range of safety section 2.4 and it meets vision-design 5.1.
- It passes all three targets at all distances from 0.5 m to 0.7 m with a margin of 24 % or more (`σc` = 0.25 px).
- It passes up to a centre error of 0.35 px. This is the largest value of the candidates that meet 5.1 (the alternative: 0.25 px).
- Its spin limit is 17 143 RPM (15 000 RPM for the alternative).
- It needs a lead of 3500 µs (4000 µs for the alternative).
- The 8th flash does not change the result of the brightness check (section 7.4.5).

Costs against the alternative: one more flash for each shot (safety 2.4 covers it), a sequence of 12 262 µs (250 µs longer), slow images touch below 24.4 m/s (21.3 m/s), and the last flash has 94 % of the light of the first (95 %).

**Alternative: 7 flashes, 2000 µs apart, 2 before the impact and 5 after it** (the pattern of revision 1). It passes all targets with a margin of 11 % or more and up to a centre error of 0.25 px. Use it if the owner prefers fewer flashes for each shot.

Firmware settings (firmware README, settings; controller link 7.7, strobe rules):

| Setting | Selected | Alternative | Limit |
| --- | --- | --- | --- |
| `flash_count` | 8 | 7 | 1 to 16; safety section 2.4: 8 or less |
| `flash_period_us` | 1750 | 2000 | The width + 400 µs or more; safety section 2.4: 1500 or more |
| `flash_width_us` | 12 (default) | 12 (default) | 1 to 40 (firmware); safety section 2.4 calculated to 52 |
| (count − 1) × period + width | 12 262 µs | 12 012 µs | 500 000 µs or less |

The number of flashes before the impact is not a firmware setting. It comes from the time of the trigger: the lead of section 7.4.3. On 12 December 2026 the owner decided to test the selected pattern first: firmware 0.6.1 has the default of 8 flashes, 1750 µs apart (before it: 3 flashes, 1500 µs). The choice between 8 and 7 flashes, and the acceptance of the exposure calculation of safety section 2.4 for the pattern, stay open ([critical path](../../docs/critical-path.md)).

#### 7.4.7 What is calculated and what must be measured

| Item | Status |
| --- | --- |
| The 95th percentiles, the margins and the largest centre error | Calculated (Monte Carlo of the nominal lens with a random centre error). The real detector (tasks V4-T1, V4-T7) must give its centre error on synthetic images, then on real images. The selection is correct only if the real spread is near 0.25 px and the bias of section 9.1 is corrected (O3). |
| The images in the common view | Calculated for the nominal lens and the placement of the study (S3). The real common view depends on the lens, the turn of the real mount and the place of the unit. |
| The lead, the sequence and the exposure | Calculated from the pattern. The camera delay and `flash_delay_us` must be measured on the first board (camera probe). The trigger lead of the radar is not measured (issue #162). |
| The impact sound in the blank window | Calculated. The time after a flash that the microphone must ignore must be measured on the first board (issue #162). |
| The brightness of the objects that do not move | Calculated with the renderer and its first values (albedo, strobe energy, no noise), one shot of each class. The real mat, tee and ball in infrared light, the real gain and the real exposure must be measured. |
| The centre of the ball at rest | Calculated with the reference estimator, 4 frames for each case (section 9.5). The real detector must examine the ball at rest with the tee and the mat. |
| The light that is not from the strobe | Not calculated (O16). |
| The light of the last flash | From safety section 2.4 (a model of the current). No person measured it. |

## 8. Accuracy against the distance

This section gives the results of revision 1 for the pattern of 7 flashes, 2000 µs apart (now the alternative). Section 7.4.2 gives the selected pattern.

### 8.1 Pass or fail at 0.5 m and 0.7 m

Recommended arrangement and pattern of revision 1, worst of the two shot classes, with and without a covered first image, with the calibration terms (table `recommended`, 10 000 trials):

| `σc` | Distance | Speed (1 %) | VLA (0.5 degree) | HLA (0.5 degree) |
| --- | --- | --- | --- | --- |
| 0.1 px | 0.5 m | Pass | Pass | Pass |
| 0.1 px | 0.7 m | Pass | Pass | Pass |
| 0.25 px (design value) | 0.5 m | Pass (0.19 %) | Pass (0.21 degree) | Pass (0.41 degree) |
| 0.25 px (design value) | 0.7 m | Pass (0.15 %) | Pass (0.21 degree) | Pass (0.42 degree) |
| 0.248 px (spread of the reference estimator) | 0.5 m | Pass (0.19 %) | Pass (0.21 degree) | Pass (0.40 degree) |
| 0.248 px (spread of the reference estimator) | 0.7 m | Pass (0.15 %) | Pass (0.21 degree) | Pass (0.42 degree) |
| 0.5 px | 0.5 m | Pass (0.38 %) | Pass (0.26 degree) | **Fail** (0.73 degree) |
| 0.5 px | 0.7 m | Pass (0.30 %) | Pass (0.24 degree) | **Fail** (0.74 degree) |

The VLA and the HLA contain the calibration terms. With `σc` = 0.1 px, the VLA is 0.19 to 0.20 degree. This is almost only the level of the session calibration (0.1 degree).

### 8.2 Largest distance for each target

The largest session distance at which the target passes at that distance and at all smaller distances (table `dmax`; grid 0.50 m to 1.00 m in steps of 0.05 m; the product range stays 0.5 m to 0.7 m):

| Arrangement and pattern | `σc` | Speed | VLA | HLA |
| --- | --- | --- | --- | --- |
| Recommended (0.25 m toed, 2 + 5 at 2000 µs) | 0.1 px | 1.00 m or more | 1.00 m or more | 1.00 m or more |
| Recommended | 0.25 px | 1.00 m or more | 1.00 m or more | **0.75 m** |
| Recommended | 0.5 px | 1.00 m or more | 1.00 m or more | Fails at 0.5 m |
| 0.25 m toed, 3 flashes at 1500 µs (A4) | 0.1 px | 1.00 m or more | 1.00 m or more | 0.55 m |
| 0.25 m toed, 3 flashes at 1500 µs (A4) | 0.25 px | 0.90 m | 1.00 m or more | Fails at 0.5 m |
| 0.25 m toed, 3 flashes at 1500 µs (A4) | 0.5 px | 0.55 m | 0.55 m | Fails at 0.5 m |

### 8.3 What the model shows and what the Monte Carlo shows

- **Model (level 1).** The HLA error increases with D² and decreases with 1 / b (vision-design 9.4). The Monte Carlo agrees with this shape. With the fit without weights, the exact model gives the first-order HLA within 1 % (test `test_monte_carlo_against_the_first_order_hla`).
- **Monte Carlo (level 2).** The fit with the covariance of each position (vision-design 8.4 step 2) gives a smaller HLA error than the first-order formula: 0.69 times the formula for b = 0.1 m and 0.94 times for b = 0.3 m (at 0.6 m and 60 m/s, table `printed_check`, section 9.1 rows). The VLA error is 0.71 times the first-order formula (the two cameras each measure it).
- **The common view (level 2 only).** The first-order model does not include it. It is the reason that parallel cameras fail with a large baseline, and the reason for the limit of the interval (section 7.1).
- **Real detector (not available).** Section 9 gives what the reference estimator shows. The real detector can be better or worse.

### 8.4 The measured unit (issue #218)

The Monte Carlo of section 4.2 for the measured unit (section 20), for the two flash patterns of the owner: 8 flashes 1750 µs apart (the selected pattern, `2+6@1750`) and 7 flashes 2000 µs apart (the alternative, `2+5@2000`). The projection of each camera has its lens with the distortion. The centre error `σc` is in the raw image. The triangulation uses the true lens of each camera: an error of the camera calibration is not in the numbers. 10 000 trials, the worst of the two shot classes, with and without a covered first image, with the calibration terms, the 95th percentile (tables `accuracy_worst` and `accuracy` of the folders `measured` and `design-unit`). The design values for 7 flashes are those of section 8.1 (table `recommended`), and for 8 flashes with `σc` = 0.25 px those of section 7.4.2 (table `pattern_worst`). The other design values are only in `design-unit`.

8 flashes, 1750 µs (`2+6@1750`):

| `σc` | Distance | Design: speed / VLA / HLA | Measured unit: speed / VLA / HLA | Largest part of a target, design / measured |
| --- | --- | --- | --- | --- |
| 0.1 px | 0.5 m | 0.07 % / 0.20 / 0.24 degree | 0.06 % / 0.20 / 0.23 degree | 0.48 / 0.46 |
| 0.1 px | 0.6 m | 0.05 % / 0.20 / 0.23 degree | 0.05 % / 0.20 / 0.23 degree | 0.46 / 0.45 |
| 0.1 px | 0.7 m | 0.05 % / 0.20 / 0.23 degree | 0.05 % / 0.20 / 0.23 degree | 0.47 / 0.47 |
| 0.25 px | 0.5 m | 0.17 % / 0.21 / 0.38 degree | 0.15 % / 0.21 / 0.36 degree | 0.76 / 0.71 |
| 0.25 px | 0.6 m | 0.14 % / 0.21 / 0.34 degree | 0.12 % / 0.20 / 0.31 degree | 0.67 / 0.62 |
| 0.25 px | 0.7 m | 0.14 % / 0.21 / 0.36 degree | 0.11 % / 0.20 / 0.35 degree | 0.72 / 0.70 |
| 0.5 px | 0.5 m | 0.35 % / 0.26 / **0.70 (fail)** degree | 0.31 % / 0.25 / **0.63 (fail)** degree | 1.40 / 1.26 |
| 0.5 px | 0.6 m | 0.28 % / 0.23 / **0.58 (fail)** degree | 0.24 % / 0.22 / **0.52 (fail)** degree | 1.17 / 1.05 |
| 0.5 px | 0.7 m | 0.26 % / 0.22 / **0.62 (fail)** degree | 0.23 % / 0.22 / **0.60 (fail)** degree | 1.24 / 1.21 |

7 flashes, 2000 µs (`2+5@2000`):

| `σc` | Distance | Design: speed / VLA / HLA | Measured unit: speed / VLA / HLA | Largest part of a target, design / measured |
| --- | --- | --- | --- | --- |
| 0.1 px | 0.5 m | 0.08 % / 0.20 / 0.24 degree | 0.07 % / 0.20 / 0.24 degree | 0.49 / 0.48 |
| 0.1 px | 0.6 m | 0.08 % / 0.20 / 0.25 degree | 0.06 % / 0.20 / 0.24 degree | 0.50 / 0.47 |
| 0.1 px | 0.7 m | 0.06 % / 0.20 / 0.25 degree | 0.06 % / 0.20 / 0.26 degree | 0.51 / 0.51 |
| 0.25 px | 0.5 m | 0.19 % / 0.21 / 0.41 degree | 0.18 % / 0.21 / 0.40 degree | 0.81 / 0.80 |
| 0.25 px | 0.6 m | 0.19 % / 0.21 / 0.44 degree | 0.14 % / 0.21 / 0.34 degree | 0.89 / 0.68 |
| 0.25 px | 0.7 m | 0.15 % / 0.21 / 0.42 degree | 0.14 % / 0.21 / 0.42 degree | 0.85 / 0.84 |
| 0.5 px | 0.5 m | 0.38 % / 0.26 / **0.73 (fail)** degree | 0.36 % / 0.26 / **0.73 (fail)** degree | 1.46 / 1.45 |
| 0.5 px | 0.6 m | 0.38 % / 0.26 / **0.86 (fail)** degree | 0.28 % / 0.23 / **0.59 (fail)** degree | 1.73 / 1.18 |
| 0.5 px | 0.7 m | 0.30 % / 0.24 / **0.74 (fail)** degree | 0.29 % / 0.24 / **0.75 (fail)** degree | 1.49 / 1.50 |

With the design centre error of 0.25 px, at all five distances (0.50 m to 0.70 m):

| Pattern | HLA at 0.50 / 0.55 / 0.60 / 0.65 / 0.70 m, design | HLA, measured unit | Smallest margin, design / measured | Images in the fit (smallest mean), 0.5 m and 0.7 m, design / measured | All images in the view up to, 0.5 m and 0.7 m, design / measured |
| --- | --- | --- | --- | --- | --- |
| 8 flashes, 1750 µs | 0.38 / 0.35 / 0.34 / 0.35 / 0.36 degree | 0.36 / 0.31 / 0.31 / 0.32 / 0.35 degree | 24 % / 29 % | 2.59 and 3.58 / 2.70 and 4.02 | 33.9 and 44.7 m/s / 34.9 and 48.8 m/s |
| 7 flashes, 2000 µs | 0.41 / 0.43 / 0.44 / 0.43 / 0.42 degree | 0.40 / 0.38 / 0.34 / 0.38 / 0.42 degree | 11 % / 16 % | 2.14 and 3.01 / 2.25 and 3.39 | 35.7 and 46.9 m/s / 36.6 and 51.2 m/s |

The largest centre error at which all targets pass (table `sigma_c_max`, a grid of 0.05 px, 1000 trials), and the largest distance for the HLA (table `dmax`, a grid of 0.05 m, 1000 trials; the speed and the VLA pass to 1.00 m or more in each row):

| Pattern | Largest `σc`, all five distances, design / measured | Largest `σc`, 0.5 m and 0.7 m only, design / measured | Largest distance for the HLA with `σc` = 0.1 / 0.25 / 0.5 px, design | The same, measured unit |
| --- | --- | --- | --- | --- |
| 8 flashes, 1750 µs | 0.35 / 0.35 px | 0.35 / 0.35 px | 1.00 / 0.85 / <0.50 m | 1.00 / 0.90 / <0.50 m |
| 7 flashes, 2000 µs | 0.25 / 0.30 px | 0.30 / 0.30 px | 1.00 / 0.75 / <0.50 m | 1.00 / 0.75 / <0.50 m |

- **No first target that the design passes fails with the measured unit.** With `σc` = 0.25 px and less, the two patterns pass the three targets at all five distances, with the margin of 10 %. The largest part of a target is 0.71 for 8 flashes (design 0.76) and 0.84 for 7 flashes (design 0.89).
- With `σc` = 0.5 px the HLA fails for the two units and the two patterns, at 0.5 m, 0.6 m and 0.7 m. (For 8 flashes at 0.55 m the measured unit gives 0.496 degree, a pass without a margin: table `accuracy_worst`.)
- The values of the measured unit are equal to or a little better than the design values. In the first-order model the HLA error is in proportion to 1 / (f × b) (vision-design 9.4): the shorter baseline (245.4 mm) and the longer focal length (1372 px) together change this by 1 %. The wider common view keeps more images of a fast ball: the smallest mean number of images in the fit is 2.70 against 2.59 (8 flashes, 0.5 m) and 4.02 against 3.58 (0.7 m). This is the probable cause of the better values.
- The largest `σc` of the pattern of 7 flashes at all five distances is 0.30 px for the measured unit and 0.25 px for the design. The cause is the result at 0.6 m (0.34 degree against 0.44 degree). The grid has steps of 0.05 px and 1000 trials for each case: the difference is one step of the grid.

The Monte Carlo with the spread of the centre that the rendered images of section 9.6 gave (table `accuracy_spread`; the bias of the centre is not in the Monte Carlo):

| Pattern | Strobe | Spread, design / measured | HLA at 0.5 / 0.6 / 0.7 m, design | HLA, measured unit | Largest part of a target, design / measured |
| --- | --- | --- | --- | --- | --- |
| 8 flashes, 1750 µs | centre | 0.264 / 0.142 px | 0.40 / 0.34 / 0.37 degree | 0.26 / 0.24 / 0.26 degree | 0.79 / 0.52 |
| 8 flashes, 1750 µs | enclosure | 0.330 / 0.167 px | 0.48 / 0.41 / 0.44 degree | 0.28 / 0.25 / 0.29 degree | 0.95 / 0.57 |
| 7 flashes, 2000 µs | centre | 0.227 / 0.141 px | 0.37 / 0.42 / 0.39 degree | 0.28 / 0.26 / 0.29 degree | 0.84 / 0.59 |
| 7 flashes, 2000 µs | enclosure | 0.278 / 0.166 px | 0.44 / 0.49 / 0.46 degree | 0.30 / 0.28 / 0.32 degree | 0.98 / 0.64 |

All the cases pass. The spread of the measured unit in this table is approximately half the spread of the design. **This is not a property of the unit.** The two spreads are numbers of the reference estimator: its edge points and its fit weights give a smaller bias and a smaller spread on the outline shape of the measured lens. A circle fit with no weights on an independent edge measure gives almost the same bias for the two lenses, and a spread that is approximately 10 % smaller with the measured lens, not half (section 9.6.1, "The cause of the smaller bias and spread"). Thus the row of the measured unit (for example a spread of 0.142 px and a largest part of a target of 0.52) does not show that the measured unit is more accurate than the design. The spread of the first detector on images of the measured lens is not measured (item O22). For the design with the strobe of the enclosure, the largest part of a target is 0.95 (8 flashes) and 0.98 (7 flashes): a pass without the margin of 10 %. This is a result for the design that revision 2 did not have (the strobe of the enclosure was not in revision 2).

## 9. Centre errors on rendered images

### 9.1 Moving ball image

Recommended arrangement, 16 shots for each distance and shot class, strobe between the cameras (table `rendered_summary`). Bias: the mean error of the estimated circle centre against the true ellipse centre. Spread: the standard deviation about the bias.

| Distance | Camera | Bias x (driver / short iron) | Bias y | Radius bias | Spread x | Spread y |
| --- | --- | --- | --- | --- | --- | --- |
| 0.5 m | A | +1.39 / +1.35 px | −0.42 / −0.49 px | −1.18 / −1.13 px | 0.31 / 0.25 px | 0.24 / 0.16 px |
| 0.5 m | B | −1.39 / −1.30 px | −0.33 / −0.21 px | −1.23 / −1.13 px | 0.52 / 0.32 px | 0.22 / 0.26 px |
| 0.6 m | A | +1.03 / +0.94 px | −0.34 / −0.39 px | −0.95 / −0.89 px | 0.21 / 0.15 px | 0.16 / 0.08 px |
| 0.6 m | B | −1.12 / −0.86 px | −0.24 / −0.22 px | −1.03 / −0.87 px | 0.52 / 0.09 px | 0.15 / 0.12 px |
| 0.7 m | A | +0.83 / +0.76 px | −0.29 / −0.30 px | −0.82 / −0.77 px | 0.27 / 0.20 px | 0.10 / 0.08 px |
| 0.7 m | B | −0.96 / −0.64 px | −0.20 / −0.20 px | −0.92 / −0.73 px | 0.60 / 0.06 px | 0.09 / 0.07 px |

- **Spread (random part).** The pooled spread is **0.248 px** (one value for `x` and `y`, summary table). This is approximately the design value of 0.25 px. The Monte Carlo with 0.248 px passes all targets (section 8.1).
- **Bias.** The light comes from one side of each line of sight. The edge on the side away from the strobe is dark (vision-design section 5). The gradient maximum is then inside the true outline. Thus the circle is too small (radius −0.73 px to −1.23 px) and its centre moves toward the strobe: +x in camera A and −x in camera B. The design value of 0.25 px does not include this bias. The error model of section 9 does not include it.
- **Effect of the bias.** The bias of the two cameras is in opposite directions. It changes the disparity, thus the depth scale. The end-to-end shot values (table `rendered_e2e`, strobe between the cameras):

| Distance | Class | Speed mean / 95th percentile | VLA 95th percentile | HLA mean / 95th percentile |
| --- | --- | --- | --- | --- |
| 0.5 m | Driver | −0.442 % / 0.559 % | 0.016 degree | +0.142 / 0.279 degree |
| 0.5 m | Short iron | −0.402 % / 0.436 % | 0.021 degree | +0.110 / 0.206 degree |
| 0.7 m | Driver | −0.441 % / 0.557 % | 0.007 degree | +0.071 / 0.164 degree |
| 0.7 m | Short iron | −0.324 % / 0.360 % | 0.009 degree | −0.043 / 0.089 degree |

These values do not contain the calibration terms. The speed bias uses 0.3 to 0.4 of the target of 1 %. A real detector must find the true outline on the dark side, or correct the bias (section 17).

- **Strobe at the side.** With the strobe 0.10 m beside camera A, away from camera B (the default of `flopshot.synth.scene.Strobe`), the speed bias is smaller (−0.035 % to −0.304 %), but the HLA has a bias of −0.138 to −0.206 degree for the short iron, and the spread in camera B increases to 1.45 px (driver at 0.5 m). With this strobe position, the brightest pixel at 0.5 m is 255 (saturated) (tables `rendered_summary`, `rendered_e2e`).
- **Motion blur.** The rendered images include the movement during the flash (1.92 px at 0.5 m and 60 m/s, table `ball_size`). The spread of the driver in camera B is larger than the spread of the short iron.

Benchmark requirement of vision-design 7.3: the error divided by its uncertainty must have a mean of −0.2 to +0.2. With a bias of approximately 1 px and a spread of 0.25 px, the reference estimator does not obey this requirement in `x`.

Section 9.6 gives the centre errors for the measured unit (issue #218).

### 9.2 Moving ball images: a wider flash at 0.7 m

With a flash width of 24 µs at 0.7 m (the same light as 12 µs at 0.5 m, section 12), the spread in camera B decreases from 0.60 px to 0.18 px (driver), and the HLA 95th percentile from 0.164 degree to 0.050 degree (driver). The speed bias stays (−0.350 %) (tables `rendered_summary` and `rendered_e2e`, strobe `centre-wide`).

### 9.3 Fixture ball

The calibration fixture of the example definition (calibration-fixture-spec section 13.3) on the mat, rendered with the recommended arrangement and the same strobe. One flash of 12 µs for each calibration frame. Three placements for each distance. The estimator does not use the edge points in a sector of 120 degrees around the down direction (the seat, calibration-fixture-spec 14.2 step 3). The error is after the correction of the sphere image (table `fixture_rendered`):

| Distance | Frames | Total error (RMS) | Largest error | Radius bias | Aim error | Level error | Scale error |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 0.5 m | 1 | 0.961 px | 2.369 px | −0.864 px | 0.307 degree | 0.305 degree | −0.412 % |
| 0.5 m | 8 | 0.939 px | 2.394 px | −0.829 px | 0.307 degree | 0.308 degree | −0.402 % |
| 0.6 m | 8 | 0.652 px | 1.616 px | −0.677 px | 0.246 degree | 0.232 degree | −0.340 % |
| 0.7 m | 8 | 0.546 px | 1.515 px | −0.541 px | 0.184 degree | 0.189 degree | −0.360 % |

Requirement FX-1 for the recommended arrangement is 0.239 px at 0.7 m (section 14). **The reference estimator does not obey FX-1** (0.546 px). The mean of 8 frames does not decrease the error, because the error is systematic (calibration-fixture-spec 5.4). The aim, level and scale errors are the result of these centre errors through the linear fit of the fixture solver. They are more than the limits of calibration-fixture-spec 14.3 (0.1 degree, 0.3 %) at all three distances. At 0.5 m and 0.6 m they are also more than the target of Vision 3 (0.2 degree).

This is the largest risk that the study found. The fixture solver (task V3-T4) must have a fit of the sphere outline that is much better than this estimator. Section 17 lists it.

### 9.4 Moving ball images: the selected pattern and the alternative

Revision 2 rendered the moving ball images again with the flashes after the impact of the selected pattern (6 images, 1750 µs) and of the alternative (5 images, 2000 µs): 16 shots for each distance and shot class, the strobe between the cameras, the same strobe energy, the lens blur and the noise (tables `pattern_rendered_centres` and `pattern_rendered_e2e`, function `step_pattern_rendered`).

Centre error of the reference estimator (both classes):

| Distance | Selected: images, spread, bias x of camera A / B | Alternative: images, spread, bias x of camera A / B |
| --- | --- | --- |
| 0.5 m | 309, **0.321 px**, +1.38 / −1.37 px | 258, 0.256 px, +1.33 / −1.29 px |
| 0.6 m | 328, 0.211 px, +0.96 / −0.99 px | 279, 0.212 px, +0.97 / −0.98 px |
| 0.7 m | 356, 0.252 px, +0.81 / −0.81 px | 302, 0.214 px, +0.81 / −0.76 px |

End-to-end shot values, worst of the two shot classes, without the calibration terms:

| Distance | Selected: speed / VLA / HLA, 95th percentile | Alternative: speed / VLA / HLA, 95th percentile |
| --- | --- | --- |
| 0.5 m | 0.544 % / 0.029 degree / 0.200 degree | 0.545 % / 0.018 degree / 0.272 degree |
| 0.6 m | 0.515 % / 0.013 degree / 0.197 degree | 0.507 % / 0.011 degree / 0.119 degree |
| 0.7 m | 0.506 % / 0.007 degree / 0.091 degree | 0.491 % / 0.007 degree / 0.131 degree |

- The speed bias does not change with the pattern: −0.327 % to −0.466 % (selected) and −0.325 % to −0.446 % (alternative). It comes from the side light (section 9.1, O3).
- The bias of the centre does not change with the pattern (approximately 0.8 px to 1.4 px toward the strobe).
- The spread at 0.5 m is larger for the selected pattern (0.321 px). The selected pattern keeps more images of the fast driver at 0.5 m (3.6 against 3.1 for each shot), and the driver images have a larger spread (section 9.1). The Monte Carlo of the selected pattern passes up to `σc` = 0.35 px (section 7.4.2). Thus this spread is in its range. The spread of the alternative at 0.5 m (0.256 px) is just above 0.25 px, the largest value of the grid at which the alternative passes at all distances.
- The HLA passes at all three distances with the two patterns. Each value comes from 16 shots only. The Monte Carlo (section 7.4.2) gives the 95th percentiles of the selection.

### 9.5 Ball at rest with the tee and the mat

The ball at rest gets the flashes before the impact. With 2 flashes it is saturated at 0.5 m (section 7.4.5). The study rendered the full frame (the ball, the tee and the mat, the lens blur, the noise) for the selected pattern (2 flashes before the impact) and, for comparison, for 8 flashes with 1 flash before the impact (`1 + 7`, 1750 µs). One driver shot, 4 frames with different noise for each row. The reference estimator measured the ball at rest with all the radial lines, and without the lines in a sector of 120 degrees around the down direction (the tee, as the seat of a fixture ball) (tables `rest_centre` and `rest_position`, function `step_rest`).

All radial lines:

| Distance | Flashes before the impact | Circle found | Pixels at 255 | Region / ball area | Centre error, camera A (x, y) | Centre error, camera B (x, y) | Position error X / Y / Z | Launch time error at 60 m/s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.5 m | 2 | **0 of 4** | 0.61 | 18.6 (A), 23.1 (B) | - | - | - | - |
| 0.5 m | 1 | **0 of 4** | 0.00 | 18.6 (A), 23.1 (B) | - | - | - | - |
| 0.6 m | 2 | 4 of 4 | 0.22 (A), 0.21 (B) | 1.0 | +1.08, −0.13 px | −0.36, +0.76 px | 0.54 / −1.46 / 0.03 mm | 9 µs |
| 0.6 m | 1 | 4 of 4 | 0.00 | 1.0 | +0.97, +0.93 px | +0.64, +2.57 px | 0.40 / −0.11 / −0.75 mm | 4 µs |
| 0.7 m | 2 | 4 of 4 | 0.00 | 1.0 | +0.87, +0.23 px | −0.35, +0.63 px | 0.57 / −1.69 / −0.06 mm | 9 µs |
| 0.7 m | 1 | 4 of 4 | 0.00 | 0.9 | **−3.38, +8.77 px** | **+2.01, +5.32 px** | **−2.35 / 7.69 / −4.50 mm** | **−54 µs** |

Without the sector of the tee: at 0.5 m no circle (as above). At 0.6 m and 0.7 m the centre error is 1.44 px or less, the position error 2.29 mm or less and the launch time error 13 µs or less, with 1 and with 2 flashes before the impact.

- **At 0.5 m the estimator finds no circle for the ball at rest, with 2 and with 1 flash before the impact.** The cause is not the saturation: the region above the threshold joins the tee and the mat (19 to 23 times the area of the ball). The mat near the unit is above the threshold (section 7.4.5).
- At 0.6 m and 0.7 m with 2 flashes before the impact, the centre has the same bias toward the strobe as a moving image (approximately 1 px). The position error is 1.7 mm or less, mostly in depth (Y). It changes the launch time by approximately 9 µs at 60 m/s.
- With 1 flash before the impact the ball at rest is darker than the saturated tee. At 0.7 m the radial lines toward the tee then find the edge of the tee: 8.77 px of error and 54 µs of launch time error. Without the sector of the tee the result is the same as with 2 flashes. Thus 1 flash before the impact does not correct the problem in this model.

What uses the centre of the ball at rest (vision design):

| Use | Section of the vision design | Without a ball at rest |
| --- | --- | --- |
| The launch time `launch_us` (the fitted path passes the ball at rest) | 8.4 step 5 | `launch_us` is `None` |
| The position of the ball at rest `p0_unit` (stereo or radius depth) | 8.3, 8.4 | The position of the fit at the first image after the impact, moved back to the tee zone (8.4 step 6). The launch angles do not use it. |
| The association of the moving images: the line passes within 3 radii of the ball at rest, the distance of the first moving image, the flashes at rest | 8.2 steps 1, 4, 5, 6 | The association has less information to resolve a covered first image |
| The depth of the club point without a stereo club image | 8.6 step 2, assumption A8 | No depth of the ball at rest for the club point |

The tee watcher (shot record format 5.8) and the movement check (vision-design 6.7) do not use the centre of the ball at rest of the shot frame: they use the watch frames and the background.

Section 17 (O17) lists the options.

### 9.6 The measured unit (issue #218)

The steps of sections 9.2 to 9.5 for the measured unit (section 20) and, with the same code and the same seeds, for the decided arrangement with the nominal lens (`design-unit`). The same shots, the same noise seeds and the same reference estimator for the two units. The rendered images of the measured unit have the distortion of each lens. The truth of a ball image of the measured unit is the circle of the distorted outline in the raw image. The correction of the sphere image and the triangulation use the true lens of each camera.

Two strobe positions: `centre` (between the cameras, 0.05 m above the centre of the baseline: the strobe of revisions 1 and 2, assumption S9) and `enclosure` (0.10 m below the centre of the baseline: the strobe board of enclosure version 1 with camera bar revision 2, as section 19; camera bar revision 3 puts the strobe level with the baseline, and this study did not calculate that position). For each unit and each strobe position, the brightest pixel of a moving ball image is 220 grey levels at 0.5 m without noise (the rule of assumption S9). The strobe energy that this rule gives is 1 % less for the measured unit: 663.6 against 670.0 (`centre`) and 626.3 against 632.8 (`enclosure`) (tables `summary`, the value `e_per_us_at_ref`).

The design values with the strobe `centre` are those of sections 9.3, 9.4 and 9.5: the tables of `design-unit` agree with the committed tables `pattern_rendered_centres`, `pattern_rendered_e2e`, `fixture_rendered`, `rest_centre` and `rest_position` in each value. The table of section 9.1 (revision 1) has other seeds; `rendered_summary.csv` of the two folders gives the same columns for each camera and shot class.

#### 9.6.1 Moving ball images

Centre error of the reference estimator, both shot classes, 16 shots for each distance and class (table `rendered_centres`). Strobe `centre`:

| Pattern | Distance | Images, design / measured | Spread, design / measured | Bias x of camera A / B, design | Bias x of camera A / B, measured | Bias y of camera A / B, design | Bias y of camera A / B, measured | Radius bias, design / measured |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 8 flashes, 1750 µs | 0.5 m | 309 / 314 | 0.321 / 0.185 px | +1.38 / −1.37 px | +0.86 / −0.96 px | −0.47 / −0.22 px | −0.43 / −0.61 px | −1.16 / −1.01 px |
| 8 flashes, 1750 µs | 0.6 m | 328 / 333 | 0.211 / 0.112 px | +0.96 / −0.99 px | +0.69 / −0.74 px | −0.35 / −0.23 px | −0.33 / −0.42 px | −0.92 / −0.84 px |
| 8 flashes, 1750 µs | 0.7 m | 356 / 365 | 0.252 / 0.123 px | +0.81 / −0.81 px | +0.46 / −0.54 px | −0.29 / −0.20 px | −0.24 / −0.31 px | −0.82 / −0.70 px |
| 7 flashes, 2000 µs | 0.5 m | 258 / 265 | 0.256 / 0.177 px | +1.33 / −1.29 px | +0.89 / −0.96 px | −0.48 / −0.26 px | −0.43 / −0.62 px | −1.14 / −1.02 px |
| 7 flashes, 2000 µs | 0.6 m | 279 / 289 | 0.212 / 0.121 px | +0.97 / −0.98 px | +0.69 / −0.73 px | −0.35 / −0.25 px | −0.33 / −0.42 px | −0.92 / −0.84 px |
| 7 flashes, 2000 µs | 0.7 m | 302 / 312 | 0.214 / 0.123 px | +0.81 / −0.76 px | +0.46 / −0.53 px | −0.29 / −0.20 px | −0.23 / −0.31 px | −0.81 / −0.69 px |

Strobe `enclosure`:

| Pattern | Distance | Images, design / measured | Spread, design / measured | Bias x of camera A / B, design | Bias x of camera A / B, measured | Bias y of camera A / B, design | Bias y of camera A / B, measured | Radius bias, design / measured |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 8 flashes, 1750 µs | 0.5 m | 309 / 314 | 0.403 / 0.222 px | +1.17 / −1.49 px | +1.03 / −0.69 px | +0.47 / +0.84 px | +1.06 / +0.83 px | −1.23 / −1.14 px |
| 8 flashes, 1750 µs | 0.6 m | 328 / 333 | 0.269 / 0.143 px | +0.78 / −1.01 px | +0.72 / −0.55 px | +0.38 / +0.59 px | +0.74 / +0.60 px | −0.93 / −0.88 px |
| 8 flashes, 1750 µs | 0.7 m | 356 / 365 | 0.310 / 0.128 px | +0.49 / −0.77 px | +0.45 / −0.32 px | +0.15 / +0.43 px | +0.53 / +0.39 px | −0.72 / −0.68 px |
| 7 flashes, 2000 µs | 0.5 m | 258 / 265 | 0.323 / 0.218 px | +1.14 / −1.41 px | +1.06 / −0.70 px | +0.54 / +0.84 px | +1.06 / +0.85 px | −1.22 / −1.15 px |
| 7 flashes, 2000 µs | 0.6 m | 279 / 289 | 0.260 / 0.140 px | +0.79 / −0.98 px | +0.71 / −0.54 px | +0.39 / +0.59 px | +0.74 / +0.61 px | −0.93 / −0.88 px |
| 7 flashes, 2000 µs | 0.7 m | 302 / 312 | 0.251 / 0.133 px | +0.50 / −0.71 px | +0.46 / −0.32 px | +0.17 / +0.41 px | +0.53 / +0.39 px | −0.71 / −0.68 px |

End-to-end shot values without the calibration terms (table `rendered_e2e`; the 95th percentile is the worst of the two shot classes). Strobe `centre`:

| Pattern | Distance | Speed mean (driver, short iron), design | Speed mean, measured | Speed / VLA / HLA, 95th percentile, design | Speed / VLA / HLA, 95th percentile, measured |
| --- | --- | --- | --- | --- | --- |
| 8 flashes, 1750 µs | 0.5 m | −0.466, −0.413 % | −0.285, −0.295 % | 0.544 % / 0.029 / 0.200 degree | 0.333 % / 0.009 / 0.090 degree |
| 8 flashes, 1750 µs | 0.6 m | −0.436, −0.341 % | −0.251, −0.258 % | 0.515 % / 0.013 / 0.197 degree | 0.275 % / 0.008 / 0.064 degree |
| 8 flashes, 1750 µs | 0.7 m | −0.447, −0.327 % | −0.173, −0.187 % | 0.506 % / 0.007 / 0.091 degree | 0.205 % / 0.014 / 0.087 degree |
| 7 flashes, 2000 µs | 0.5 m | −0.446, −0.385 % | −0.285, −0.290 % | 0.545 % / 0.018 / 0.272 degree | 0.312 % / 0.010 / 0.109 degree |
| 7 flashes, 2000 µs | 0.6 m | −0.422, −0.339 % | −0.238, −0.251 % | 0.507 % / 0.011 / 0.119 degree | 0.272 % / 0.010 / 0.086 degree |
| 7 flashes, 2000 µs | 0.7 m | −0.424, −0.325 % | −0.165, −0.191 % | 0.491 % / 0.007 / 0.131 degree | 0.212 % / 0.012 / 0.085 degree |

Strobe `enclosure`:

| Pattern | Distance | Speed mean (driver, short iron), design | Speed mean, measured | Speed / VLA / HLA, 95th percentile, design | Speed / VLA / HLA, 95th percentile, measured |
| --- | --- | --- | --- | --- | --- |
| 8 flashes, 1750 µs | 0.5 m | −0.349, −0.362 % | −0.303, −0.273 % | 0.455 % / 0.070 / 0.170 degree | 0.338 % / 0.018 / 0.069 degree |
| 8 flashes, 1750 µs | 0.6 m | −0.350, −0.291 % | −0.195, −0.222 % | 0.452 % / 0.059 / 0.141 degree | 0.235 % / 0.018 / 0.060 degree |
| 8 flashes, 1750 µs | 0.7 m | −0.330, −0.223 % | −0.119, −0.155 % | 0.421 % / 0.041 / 0.060 degree | 0.179 % / 0.023 / 0.080 degree |
| 7 flashes, 2000 µs | 0.5 m | −0.326, −0.316 % | −0.315, −0.292 % | 0.450 % / 0.098 / 0.236 degree | 0.359 % / 0.022 / 0.097 degree |
| 7 flashes, 2000 µs | 0.6 m | −0.310, −0.273 % | −0.194, −0.225 % | 0.393 % / 0.041 / 0.133 degree | 0.243 % / 0.024 / 0.088 degree |
| 7 flashes, 2000 µs | 0.7 m | −0.280, −0.222 % | −0.124, −0.158 % | 0.379 % / 0.050 / 0.112 degree | 0.181 % / 0.025 / 0.096 degree |

- **The spread of the reference estimator is smaller with the measured lens:** 0.112 px to 0.185 px against 0.211 px to 0.321 px (strobe `centre`), and 0.128 px to 0.222 px against 0.251 px to 0.403 px (strobe `enclosure`). The pooled spread of all distances is 0.142 px and 0.141 px (8 and 7 flashes, `centre`) and 0.167 px and 0.166 px (`enclosure`); the design gives 0.264 px, 0.227 px, 0.330 px and 0.278 px (tables `summary`).
- **The bias of the reference estimator toward the strobe is smaller with the measured lens, but it stays.** Strobe `centre`: 0.46 px to 0.96 px in `x` against 0.76 px to 1.38 px. The bias in `y` and the radius bias change little.
- **The speed bias that the reference estimator gives is smaller:** −0.165 % to −0.295 % against −0.325 % to −0.466 % (`centre`), and −0.119 % to −0.315 % against −0.222 % to −0.362 % (`enclosure`). The 95th percentile of the HLA is 0.109 degree or less (design 0.272 degree or less, `centre`).
- **The smaller bias and spread are a property of the reference estimator on the outline of the measured lens. They are not a property of the unit.** The cause is the reference estimator (`flopshot/synth/study/estimator.py`) on a ball outline that is not a circle: mainly the weights of its circle fit (the gradient weight and the Huber weight of 1 px), and on images with noise also its edge points. A circle fit with no weights on an independent edge measure gives almost the same bias toward the strobe for the two lenses. The paragraph "The cause of the smaller bias and spread" after this list gives the experiments. The first detector was not measured on these images (section 20.5): it can give other values.
- The limits of the acceptance condition AC2 of vision-design 9.13 (a bias of 0.1 px or less, a mean speed error of 0.1 % or less) are not met by the reference estimator with the measured lens, as with the nominal lens.

**The cause of the smaller bias and spread.** The shots, the noise seeds, the strobe rule and the estimator are the same for the two units. Three experiments on rendered images were made for the review of pull request #265. Their scripts are not in the repository, and their numbers are not in a table of the study. "No weights" is a circle fit in which each edge point has the same weight.

Experiment 1, which difference between the units is the cause. Moving ball images at 0.5 m, 8 flashes 1750 µs apart, strobe `centre`, the seeds of the study, 1 shot to 3 shots for each class (three runs by different sessions):

| Rig | Bias `x` of camera A / B |
| --- | --- |
| Design | +1.37 px to +1.41 px / −1.30 px to −1.64 px |
| Measured unit | +0.85 px to +0.88 px / −0.91 px to −0.98 px |
| Measured unit with the distortion set to 0 | +1.25 px to +1.43 px / −1.28 px to −1.57 px |
| Design with the distortion of the measured lenses added | +0.83 px to +0.87 px / −0.89 px to −1.03 px |

The distortion alone makes the difference. The baseline, the focal length, the image centre and the strobe energy do not.

Experiment 2, the same clean images with four fits. One ball at 0.5 m, Lambert shading, strobe `centre`, no noise, no lens blur, no motion, no mat and no tee, at 6 positions along the target line from 0.03 m inside one end of the common view to 0.03 m inside the other end, in the two cameras: 12 ball images. Once for the measured unit and once for the same unit with the distortion set to 0. The table gives the size of the bias in `x` (in each image it is toward the strobe): the smallest and the largest value of the 12 images, and the mean.

| Fit | Measured lens | Same unit, distortion set to 0 |
| --- | --- | --- |
| Reference estimator | 0.32 px to 1.13 px (mean 0.78 px) | 0.79 px to 1.65 px (mean 1.14 px) |
| The edge points of the reference estimator, without the Huber weight | 0.61 px to 1.16 px (mean 0.88 px) | 0.87 px to 1.60 px (mean 1.15 px) |
| The edge points of the reference estimator, no weights | 0.89 px to 1.33 px (mean 1.17 px) | 1.05 px to 1.35 px (mean 1.22 px) |
| An independent edge measure (the grey level 8 on 180 radial lines from the true centre), no weights | 1.04 px to 1.45 px (mean 1.28 px) | 1.14 px to 1.49 px (mean 1.36 px) |

- With no weights, the two lenses give almost the same bias toward the strobe (a mean of 1.17 px against 1.22 px, and 1.28 px against 1.36 px). This agrees with the geometry of the light: the angle between the camera, the ball and the strobe is the same for the two lenses. With the weights of the reference estimator the means are 0.78 px and 1.14 px.
- The weights make the difference near the ends of the common view. For the 4 images at the ends, the reference estimator gives 0.32 px to 0.62 px with the measured lens and 1.25 px to 1.65 px without the distortion. For the 4 images in the middle it gives 1.04 px to 1.13 px and 0.79 px to 1.02 px.
- The shape of the outline: at these end positions, without the distortion, the outline is 5 % to 9 % longer along the radius of the image than across it (the ellipse of a pinhole image). With the measured lens it is 3 % to 5 % shorter along the radius. Thus the distortion does not make the outline a circle: it changes the direction of the difference from a circle. Section 9.6.3 gives the same shape for the fixture ball.
- The truth is not the cause. With flat shading (no bias from the light), the independent edge measure at the 50 % level agrees with the true circle of the study to 0.02 px in the centre and to 0.03 px in the radius, with and without the distortion.

Experiment 3, the images of the study with four fits. The moving ball images of experiment 1 (with the noise, the lens blur, the motion and the mat), 3 shots for each class, 57 to 60 ball images for each rig. Each cell gives the bias `x` of camera A / B and the pooled spread:

| Fit | Measured unit | Measured unit, distortion set to 0 | Design | Design with the measured distortion |
| --- | --- | --- | --- | --- |
| Reference estimator | +0.87 / −0.95 px, 0.188 px | +1.36 / −1.34 px, 0.287 px | +1.38 / −1.37 px, 0.330 px | +0.84 / −0.95 px, 0.208 px |
| The edge points of the reference estimator, without the Huber weight | +1.28 / −1.20 px, 0.306 px | +1.72 / −1.49 px, 0.444 px | +1.62 / −1.65 px, 0.434 px | +1.07 / −1.16 px, 0.247 px |
| The edge points of the reference estimator, no weights | +1.73 / −1.54 px, 0.396 px | +1.87 / −1.67 px, 0.524 px | +1.72 / −1.87 px, 0.501 px | +1.43 / −1.50 px, 0.280 px |
| An independent edge measure (the threshold of the reference estimator on 180 radial lines from the true centre), no weights | +2.51 / −2.54 px, 0.324 px | +2.54 / −2.67 px, 0.355 px | +2.46 / −2.65 px, 0.330 px | +2.41 / −2.53 px, 0.288 px |

- The independent edge measure gives almost the same bias with and without the distortion: a difference of 0.1 px or less (4 % or less), where the reference estimator has a difference of 0.4 px to 0.5 px (approximately 35 %). Its spread is 0.29 px to 0.36 px for the four rigs: approximately 10 % smaller with the distortion, not half.
- On these images the weights are not the full cause. Without the weights, the fit to the edge points of the reference estimator keeps a part of the difference: 0.13 px of 0.44 px for the measured unit, and 0.33 px of 0.48 px for the design rig. The spread also stays smaller with the distortion (0.396 px against 0.524 px, 0.280 px against 0.501 px). Thus the edge points of the reference estimator (the largest gradient on 64 radial lines from the centroid of the region) also depend on the shape of the outline when the image has noise, blur and motion.
- With the reference estimator, the bias of the measured unit is smaller away from the middle of the image (a mean of 0.73 px for the ball images with the centre outside the columns 400 to 880, 1.08 px for the others). Without the distortion it is larger there (1.53 px and 1.17 px).

**Conclusion.** The smaller spread, the smaller bias toward the strobe and the smaller speed bias of the tables of this section are numbers of the reference estimator (its edge points and its fit weights) on a ball outline that is not a circle. The outline of the measured lens has another shape than the outline of a pinhole image, and this estimator has a smaller error on it. The numbers are not a property of the unit: a fit with no weights on an independent edge measure gives almost the same bias for the two lenses. The first detector, or an estimator that fits the sphere model with the lens of the camera, can give other values. The independent edge measure is not a better estimator (its bias toward the strobe is larger): it only shows the cause.

A wider flash at 0.7 m (as section 9.2, strobe `centre-wide`: 24 µs):

| Pattern | Spread, design / measured | Bias x of camera A / B, design | Bias x, measured | Speed mean (driver, short iron), design | Speed mean, measured |
| --- | --- | --- | --- | --- | --- |
| 8 flashes, 1750 µs | 0.119 / 0.089 px | +0.77 / −0.75 px | +0.58 / −0.62 px | −0.360, −0.312 % | −0.248, −0.241 % |
| 7 flashes, 2000 µs | 0.107 / 0.087 px | +0.76 / −0.75 px | +0.57 / −0.61 px | −0.353, −0.314 % | −0.246, −0.237 % |

#### 9.6.2 Fixture ball

The rendered calibration fixture as section 9.3 (three placements for each distance, the sector of 120 degrees around the down direction without edge points, after the correction of the sphere image; table `fixture_rendered`). FX-1 is the value of section 14.1 for each unit and each distance (the committed table `fixture_rendered` of revision 1 gives the value at 0.7 m in each row).

| Strobe | Distance | Frames | Total error (RMS), design / measured | FX-1, design / measured | Largest error, design / measured | Bias y, design / measured | Radius bias, design / measured | Aim error, design / measured | Level error, design / measured | Scale error, design / measured |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| centre | 0.5 m | 1 | 0.961 / 1.031 px | 0.321 / 0.321 px | 2.369 / 2.260 px | −0.27 / −1.09 px | −0.86 / −1.31 px | 0.307 / 0.162 degree | 0.305 / 0.167 degree | −0.412 / −0.243 % |
| centre | 0.5 m | 8 | 0.939 / 1.013 px | 0.321 / 0.321 px | 2.394 / 2.184 px | −0.23 / −1.07 px | −0.83 / −1.29 px | 0.307 / 0.149 degree | 0.308 / 0.152 degree | −0.402 / −0.235 % |
| centre | 0.6 m | 8 | 0.652 / 0.810 px | 0.273 / 0.275 px | 1.616 / 1.591 px | −0.13 / −0.91 px | −0.68 / −1.10 px | 0.246 / 0.194 degree | 0.232 / 0.175 degree | −0.340 / −0.236 % |
| centre | 0.7 m | 8 | 0.546 / 0.646 px | 0.239 / 0.241 px | 1.515 / 1.236 px | +0.02 / −0.75 px | −0.54 / −0.95 px | 0.184 / 0.160 degree | 0.189 / 0.144 degree | −0.360 / −0.181 % |
| enclosure | 0.5 m | 1 | 1.306 / 0.967 px | 0.321 / 0.321 px | 3.445 / 1.765 px | +0.67 / +0.14 px | −1.26 / −1.54 px | 0.139 / 0.128 degree | 0.070 / 0.124 degree | −0.584 / −0.400 % |
| enclosure | 0.5 m | 8 | 1.173 / 0.914 px | 0.321 / 0.321 px | 2.597 / 1.668 px | +0.67 / +0.11 px | −1.14 / −1.47 px | 0.116 / 0.139 degree | 0.125 / 0.126 degree | −0.450 / −0.371 % |
| enclosure | 0.6 m | 8 | 0.770 / 0.570 px | 0.273 / 0.275 px | 1.614 / 1.039 px | +0.57 / +0.05 px | −0.72 / −1.09 px | 0.147 / 0.152 degree | 0.143 / 0.120 degree | −0.271 / −0.281 % |
| enclosure | 0.7 m | 8 | 0.590 / 0.346 px | 0.239 / 0.241 px | 1.206 / 0.681 px | +0.50 / −0.01 px | −0.55 / −0.85 px | 0.171 / 0.149 degree | 0.127 / 0.105 degree | −0.213 / −0.219 % |

- **The reference estimator does not obey FX-1 for the measured unit**, as for the design: 0.646 px against 0.241 px at 0.7 m with the strobe `centre`, and 0.346 px with the strobe `enclosure`. The mean of 8 frames does not help (a systematic error).
- With the strobe `centre` the total error of the measured unit is larger than that of the design (0.646 px against 0.546 px at 0.7 m, 0.810 px against 0.652 px at 0.6 m, 1.013 px against 0.939 px at 0.5 m). With the strobe `enclosure` it is smaller (0.346 px against 0.590 px at 0.7 m).
- The errors of the aim and of the level that these centre errors give are more than the limit of 0.1 degree in each row of the measured unit (0.101 to 0.194 degree). They are smaller than those of the design with the strobe `centre` (0.184 to 0.308 degree).
- The scale error of the measured unit is −0.181 % to −0.245 % with the strobe `centre` (design −0.325 % to −0.412 %) and −0.219 % to −0.400 % with the strobe `enclosure`. The limit of the fixture specification is 0.3 %.

#### 9.6.3 A circle fit without a sector, and the shape of the outline

A part of the error of section 9.6.2 and of the rows "without the sector of the tee" of section 9.6.4 is geometry, not light. The outline of a ball image is not a circle. A circle fit that does not use the sector of 120 degrees around the down direction then has a centre error against the true circle of the full outline, also on a perfect outline without an image. For the fixture ball `B1` at 0.5 m in camera B, the fit to the true outline without the sector is 1.5 px too low with the nominal lens (the ellipse of the pinhole is longer along the radius of the image) and 1.1 px too high with the measured lens (the distortion makes the outline shorter along the radius). The fit to the full outline has no such error (test `test_a_circle_fit_without_a_sector_has_a_bias_from_the_shape_of_the_outline`). This is the cause of the bias in `y` of the fixture balls of the measured unit (−0.75 px to −1.09 px with the strobe `centre`, table of section 9.6.2). The fixture solver and a detector that ignores a sector must use the shape of the outline (for example a fit of the sphere model with the lens of the camera), not a circle in the raw image.

#### 9.6.4 Ball at rest with the tee and the mat

As section 9.5 (one driver shot, 4 frames with different noise; tables `rest_centre` and `rest_position`), for the two patterns with 2 flashes before the impact. The comparison with 1 flash before the impact was not made again. The table gives the pattern of 8 flashes. The values of the pattern of 7 flashes are almost the same (the same tables).

| Strobe | Distance | Radial lines | Circle found, design / measured | Region / ball area (A, B), design / measured | Centre error of camera A (x, y), design / measured | Centre error of camera B (x, y), design / measured | Position error X / Y / Z, design | Position error X / Y / Z, measured | Launch time error at 60 m/s, design / measured |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| centre | 0.5 m | All | 0 of 4 / 0 of 4 | 18.6, 23.1 / 25.2, 31.0 | - / - | - / - | - | - | - / - |
| centre | 0.5 m | Without the sector of the tee | 0 of 4 / 0 of 4 | 18.6, 23.1 / 25.2, 31.0 | - / - | - / - | - | - | - / - |
| centre | 0.6 m | All | 4 of 4 / 4 of 4 | 1.0, 1.0 / 1.0, 1.0 | +1.08, −0.13 px / −0.21, +0.47 px | −0.36, +0.76 px / −0.35, −0.23 px | 0.54 / −1.46 / 0.03 mm | −0.06 / −0.27 / −0.04 mm | 9 µs / −1 µs |
| centre | 0.6 m | Without the sector of the tee | 4 of 4 / 4 of 4 | 1.0, 1.0 / 1.0, 1.0 | +1.28, −0.05 px / +0.38, −1.23 px | −0.33, +0.74 px / −0.77, −1.47 px | 0.64 / −1.62 / 0.03 mm | 0.41 / −1.47 / 0.78 mm | 11 µs / 9 µs |
| centre | 0.7 m | All | 4 of 4 / 4 of 4 | 1.0, 1.0 / 1.0, 1.0 | +0.87, +0.23 px / −0.25, +0.55 px | −0.35, +0.63 px / −0.31, +0.02 px | 0.57 / −1.69 / −0.06 mm | −0.10 / −0.20 / −0.14 mm | 9 µs / −2 µs |
| centre | 0.7 m | Without the sector of the tee | 4 of 4 / 4 of 4 | 1.0, 1.0 / 1.0, 1.0 | +1.02, +0.28 px / +0.29, −1.27 px | −0.39, +0.39 px / −0.57, −0.96 px | 0.67 / −1.96 / 0.01 mm | 0.43 / −1.46 / 0.74 mm | 11 µs / 10 µs |
| enclosure | 0.5 m | All | 4 of 4 / 4 of 4 | 1.0, 1.0 / 1.0, 1.0 | +0.26, −0.32 px / +1.00, +1.65 px | −1.61, +1.16 px / +0.08, +0.94 px | 0.15 / −1.57 / 0.07 mm | 0.42 / −0.67 / −0.41 mm | 3 µs / 5 µs |
| enclosure | 0.5 m | Without the sector of the tee | 4 of 4 / 4 of 4 | 1.0, 1.0 / 1.0, 1.0 | +2.45, −0.57 px / +1.33, +0.36 px | −1.15, +2.14 px / −1.34, −0.79 px | 0.94 / −2.60 / 0.08 mm | 0.74 / −2.31 / 0.38 mm | 16 µs / 13 µs |
| enclosure | 0.6 m | All | 4 of 4 / 4 of 4 | 1.0, 1.0 / 1.0, 1.0 | +0.45, +0.00 px / +0.61, +1.39 px | −0.92, +1.02 px / −0.14, +0.87 px | 0.29 / −1.55 / −0.04 mm | 0.37 / −0.84 / −0.42 mm | 5 µs / 5 µs |
| enclosure | 0.6 m | Without the sector of the tee | 4 of 4 / 4 of 4 | 1.0, 1.0 / 1.0, 1.0 | +1.48, +0.26 px / +0.80, +0.03 px | −0.77, +1.49 px / −0.94, −0.50 px | 0.77 / −2.34 / −0.12 mm | 0.68 / −2.14 / 0.35 mm | 12 µs / 12 µs |
| enclosure | 0.7 m | All | 4 of 4 / 4 of 4 | 1.0, 1.0 / 1.0, 1.0 | +0.58, +0.54 px / +0.37, +1.24 px | −0.63, +0.94 px / −0.21, +0.84 px | 0.44 / −1.76 / −0.21 mm | 0.33 / −0.91 / −0.46 mm | 6 µs / 4 µs |
| enclosure | 0.7 m | Without the sector of the tee | 4 of 4 / 4 of 4 | 1.0, 1.0 / 1.0, 1.0 | +1.02, +0.90 px / +0.53, −0.22 px | −0.61, +1.04 px / −0.61, −0.06 px | 0.71 / −2.32 / −0.28 mm | 0.60 / −1.86 / 0.26 mm | 11 µs / 11 µs |

- **At 0.5 m with the strobe `centre` the estimator finds no circle, for the measured unit as for the design.** The region above the threshold joins the tee and the mat (25 and 31 times the area of the ball; design 19 and 23).
- With the strobe `enclosure` the estimator finds the ball at rest at 0.5 m in 4 of 4 frames, for the two units.
- At 0.6 m and 0.7 m with all the radial lines and the strobe `centre`, the position error of the measured unit is 0.3 mm or less in each direction (design 1.5 mm to 1.7 mm in depth), and the launch time error is 2 µs or less in size (design 9 µs).
- Without the sector of the tee, the centre of the measured unit is approximately 1 px to 1.5 px too high (section 9.6.3). The position error is then 1.5 mm to 2.3 mm and the launch time error 9 µs to 13 µs, as for the design.

## 10. Ball image size and measured spin

Table `ball_size`:

| Distance | Radius | Diameter | One pixel | Movement in one flash at 60 m/s |
| --- | --- | --- | --- | --- |
| 0.5 m | 56.9 px | 113.8 px | 0.375 mm | 1.92 px |
| 0.6 m | 47.4 px | 94.8 px | 0.450 mm | 1.60 px |
| 0.7 m | 40.6 px | 81.3 px | 0.525 mm | 1.37 px |

Is the size sufficient for the measured spin (Vision 8: spin rate within 10 %, spin axis within 3 degrees)? First-order estimate (table `spin_club`):

- With 3 images 2000 µs apart, a spin rate error of 10 % for 95 of 100 shots needs an orientation error of each image of 2.55 degrees or less at 3000 RPM, and 6.79 degrees or less at 8000 RPM (vision-design 8.7.1).
- The study assumes 4 marks with a position error of 0.25 px each. This gives an orientation error of 0.13 degree at 0.5 m and 0.18 degree at 0.7 m (an angle of σ / r). This is an assumption of the study, not a method.

Thus, in the first-order estimate, a diameter of 81 px at 0.7 m is sufficient for the spin rate, with a margin of more than 10. The real limits are the marks: they must show through the filter (task V3-T11), they must not be saturated, and the pattern must give the orientation (task V8-T1). The study does not calculate the spin axis. The recommended pattern gives a spin limit of 15 000 RPM.

## 11. Focus

The lens is focused one time and locked (vision plan 4.3). The best single focus for 0.5 m to 0.7 m gives the same blur at the two ends: 0.583 m (table `focus`). Blur diameters (geometric) with this focus:

| F-number | 0.45 m | 0.5 m | 0.7 m | 0.8 m (far row of the fixture) | Airy pattern at 850 nm | Range with 1 px of blur or less |
| --- | --- | --- | --- | --- | --- | --- |
| 1.4 | 1.95 px | 1.10 px | 1.10 px | 1.78 px | 0.97 px | 0.506 m to 0.688 m |
| **2.0 (seller)** | 1.36 px | **0.77 px** | **0.77 px** | 1.25 px | 1.38 px | **0.479 m to 0.745 m** |
| 2.8 | 0.97 px | 0.55 px | 0.55 px | 0.89 px | 1.94 px | 0.447 m to 0.838 m |
| 4.0 | 0.68 px | 0.38 px | 0.38 px | 0.62 px | 2.77 px | 0.407 m to 1.032 m |

Result: **with F2.0, one focus setting at 0.58 m is sharp from 0.5 m to 0.7 m** (geometric blur 0.77 px or less). With F1.4 the blur at the ends is 1.10 px. The Gaussian approximation of the blur (defocus and diffraction) is 0.31 px (one standard deviation) at 0.5 m and 0.7 m with F2.0. The rendered images of section 9 include this blur.

The F-number is the value of the seller. Nobody measured it. If the real lens has a smaller F-number than F2.0, examine the focus again (section 17). The focus must be set with the filter cap installed and with the light of the strobe ([filter cap](../../hardware/filter-cap/README.md)).

## 12. Light, exposure and gain

### 12.1 Light against the distance

The strobe is near the cameras. The light on the ball decreases with the square of the distance. The rendered images with one fixed strobe setting (strobe between the cameras):

| Distance | Brightest pixel of a moving ball image | Mean grey level inside 0.8 × the radius | Ratio to 0.5 m | (0.5 / D)² |
| --- | --- | --- | --- | --- |
| 0.5 m | 248 | 171.4 | 1.000 | 1.000 |
| 0.6 m | 169 | 120.7 | 0.704 | 0.694 |
| 0.7 m | 124 | 87.1 | 0.508 | 0.510 |

(table `light`). The light at 0.7 m is 0.508 of the light at 0.5 m. This agrees with vision-design section 5 ("approximately one half").

### 12.2 What this means for exposure and gain

- One fixed setting is possible. The study sets the strobe energy so that a moving ball image at 0.5 m is not saturated (brightest pixel 220 grey levels without noise). At 0.7 m the brightest pixel is then approximately 123. This is far above the threshold of the detector (background + 40 grey levels, vision-design 7.3). All targets pass with this setting (section 8 and 9).
- The ball at rest gets the light of 2 flashes. It is saturated at 0.5 m. The vision design accepts this (vision-design 7.3, "a saturated ball before the impact").
- A setting that changes with the session distance decreases the spread at 0.7 m (section 9.2). The session calibration gives the distance (vision-design 6.6). Two methods:
  - A wider flash: 12 µs × (D / 0.5)², thus 24 µs at 0.7 m. The study examined it (section 9.2). The motion blur increases (2.74 px at 0.7 m and 60 m/s, table `ball_size`). The radiation of each flash increases: the safety calculation must use this width (section 7.3).
  - A larger camera gain: no increase of the radiation, but the noise of the image increases. The study did not examine a gain change (the renderer adds the noise before the gain). Section 17 lists it.
- The exposure time of each camera must contain all the flashes of the pattern (12 262 µs for the selected pattern, 12 012 µs for the alternative) plus `flash_delay_us`. The study assumes that the cameras see only the light of the strobe (assumption A7). The 850 nm filter does not stop sunlight and lamp light at 850 nm. That light increases with the exposure time (O16).

## 13. Requirements for the enclosure

These are requirements of the study (first values). The enclosure design must obey them or tell the owner where it cannot.

| No. | Requirement | Source |
| --- | --- | --- |
| E1 | The optical centres of camera A and camera B are 0.25 m apart (decision of the owner, 10 December 2026). The camera calibration measures the real value. | Section 6.1 |
| E2 | The baseline is horizontal. Camera B is on the X axis of camera A, toward the target (right-handed player). | Section 6, vision-frames 14 |
| E3 | Each camera is turned toward the other camera by 11.8 degrees (the axes cross 0.60 m in front of the centre of the baseline). The two cameras are level and at the same height. | Sections 6, 6.3 |
| E4 | The optical centres are 0.10 m above the mat when the unit is on the floor or on its stand (first value; with level cameras the fixture is not fully in the view at 0.5 m and 0.6 m for a height of 0.20 m or more, table `fixture_view`). | Sections 6, 14 |
| E5 | The window of each camera does not cut the field of view: 25.6 degrees on each side horizontally and 16.7 degrees vertically from the optical axis (table `lens_view`). With toed cameras, the windows are turned with the cameras. | Table `lens_view` |
| E6 | The strobe (the emitter block of the timing and strobe board) is between the two cameras, near the centre of the baseline. The light must reach the full common view. | Section 9.1 |
| E7 | The cameras, the filter caps and the lock rings of the focus do not move in the enclosure after the camera calibration (vision plan 4.3). | Vision plan 4.3 |
| E8 | The front of the enclosure keeps the eyes of persons and animals 100 mm or more from the emitters (77 mm for the failure condition). This is a requirement of the safety document. This study does not change it. | Safety section 2 |
| E9 | The inner width of the enclosure is the baseline plus the width of one camera board (each camera board extends half its width on each side of its optical centre), plus the walls. The size of the camera board is not in the documents. | Sections 13.1, 17 |
| E10 | The mount bar that holds the two cameras prints in one piece on the Bambu Lab P1S (decision of the owner, 10 December 2026). | Section 13.1 |

**Measured unit (issue #218).** The measured lenses see more than the nominal lens, and their view is not symmetric (section 6.2, table `lens_view` of the folder `measured`): 29.7 degrees to the left and 24.3 degrees to the right (camera A), 29.2 and 24.9 degrees (camera B), 14.7 to 15.6 degrees up, 17.9 to 18.8 degrees down, and 35.3 degrees at one corner. Requirement E5 gives 25.6 degrees on each side and 16.7 degrees vertically. The study did not examine the windows of the enclosure against the measured angles. This is an item for the owner (section 20.4). The measured baseline (245.4 mm) and the measured turns (11.7 and 10.7 degrees) are not the values of E1 and E3; the accuracy with the measured values passes the first targets (section 8.4).

### 13.1 Mount bar on the bed of the printer

The bed of the Bambu Lab P1S is 256 × 256 mm. Its diagonal is 362 mm. A bar of length `L` and width `W` on the diagonal fits if (`L` + `W`) / √2 is less than the side of the bed less the margin at the two edges. The study uses a margin of 5 mm at each edge: `L` = √2 × (256 − 10) − `W` (function `bed_diagonal_max_mm`).

The length of the bar for the baseline `b` (function `bar_length_mm`): each camera board is centred on its optical centre and turned by the toe angle. Its outer rear corner is `w` / 2 × cos(toe) + 10 mm × sin(toe) from its optical centre along the bar (the rear face of the board 10 mm behind the optical centre). An end wall of 5 mm follows. Thus `L` = `b` + `w` cos(toe) + 20 mm × sin(toe) + 10 mm. The board, the depth and the walls are first values: the camera board and the bar are not designed.

Table `mount_bar` (baseline 0.25 m, toe 11.8 degrees):

| Camera board width | Bar length | Bed limit, bar 30 mm wide | Fits | Bed limit, bar 40 mm wide | Fits | Largest baseline, bar 30 mm wide | Largest baseline, bar 40 mm wide |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 30 mm | 293.4 mm | 317.9 mm | Yes (24.4 mm spare) | 307.9 mm | Yes (14.4 mm spare) | 0.274 m | 0.264 m |
| 38 mm | 301.3 mm | 317.9 mm | Yes (16.6 mm spare) | 307.9 mm | Yes (6.6 mm spare) | 0.266 m | 0.257 m |
| 45 mm | 308.1 mm | 317.9 mm | Yes (9.8 mm spare) | 307.9 mm | **No** (0.2 mm too long) | 0.260 m | 0.250 m |

The largest baseline keeps the axes crossing at 0.60 m (the toe increases with the baseline).

- With a board of 45 mm and a bar 40 mm wide, the bar for 0.25 m does not fit. A narrower bar, a smaller end wall or a smaller edge margin can correct this.
- The baseline of 0.25 m leaves little room for a larger baseline. The largest baseline that prints in one piece is 0.250 m to 0.274 m for these values.
- **The size of the camera board is an open item (O8).** Measure the camera board, the depth of its optical centre and the bar width before the design of the bar.

**The depth of the optical centre: a calculation with the measured baseline (issue #218).** The enclosure uses 10 mm for the distance of the optical centre in front of the rear face of the camera board (`OPTICAL_CENTRE_DEPTH` of `hardware/enclosure/make_enclosure.py`, first value). The measured baseline is 245.43 mm, 4.57 mm less than 250 mm. With cameras that are turned toward each other, an optical centre that is farther to the front gives a shorter baseline. **This is a calculation, not a measurement. No person measured the position of the optical centre. This study does not change the value of the enclosure.**

The model (function `bar_model`, table `optical_centre` of the folder `measured`): the camera bar holds the centre of the rear face of each camera board at its design position. The optical centre is at the depth in front of that point, along the optical axis. The model is in the plane of the bar and has one free value (the depth). t_x and t_z are the position of camera B in camera frame A, along x and along the optical axis.

| Model | Turn of camera A / B | Depth | More than 10 mm | Baseline | t_x | t_z |
| --- | --- | --- | --- | --- | --- | --- |
| Design | 11.77 / 11.77 degrees | 10.0 mm | 0 | 250.00 mm | 244.7 mm | 51.0 mm |
| The depth that gives the measured baseline, design turns | 11.77 / 11.77 degrees | 21.2 mm | 11.2 mm | 245.43 mm | 240.3 mm | 50.1 mm |
| The depth that gives the measured baseline, measured turns | 11.66 / 10.73 degrees | 22.3 mm | 12.3 mm | 245.43 mm | 240.4 mm | 49.7 mm |
| The design depth, measured turns | 11.66 / 10.73 degrees | 10.0 mm | 0 | 250.20 mm | 245.0 mm | 50.6 mm |
| Measured (the calibration with the 850 nm filters) | 11.66 / 10.73 degrees | - | - | 245.43 mm | 240.4 mm | 49.6 mm |

- The measured baseline agrees with an optical centre 11.2 mm to 12.3 mm farther to the front (a depth of 21.2 mm to 22.3 mm). With the design turn, each millimetre of depth makes the baseline 2 × sin(11.77 degrees) = 0.408 mm shorter.
- With the measured turns, this depth also gives the measured position of camera B along the optical axis to 0.1 mm (49.7 mm against 49.6 mm). The model has one free value, thus this is a weak check.
- The measured turns alone do not give the short baseline: with the design depth they give 250.20 mm.
- Other causes give the same baseline: the print of the bar, the seat of the boards, the lens in its holder. The measured values are first values of a rough tool (one set of 20 pairs).
- Issue #218 gave 10.8 mm for 4.4 mm (the calibration in room light, 245.6 mm), and the enclosure README gives 11.3 mm for 4.6 mm. With the baseline of the calibration with the 850 nm filters (245.43 mm, 4.57 mm short) the same calculation gives 11.2 mm.

## 14. Calibration fixture

### 14.1 Requirement FX-1 for the recommended arrangement

Calculated with the method of calibration-fixture-spec appendix A.2 (module `flopshot.synth.study.fixture`). The same method gives the printed values of the specification for its own placement (0.192 px at 0.7 m for b = 100 mm, 0.136 px for 60 mm and 0.227 px for 150 mm: table `printed_check`). For the placement of this study (table `fixture_fx1`):

| Arrangement | Distance | Aim (0.1 px) | Level (0.1 px) | Scale (0.1 px) | FX-1 | Limited by |
| --- | --- | --- | --- | --- | --- | --- |
| 0.10 m parallel | 0.7 m | 0.042 degree | 0.039 degree | 0.051 % | 0.197 px | Scale |
| **0.25 m toed** | 0.5 m | 0.031 degree | 0.029 degree | 0.026 % | 0.321 px | Aim |
| **0.25 m toed** | **0.7 m** | **0.042 degree** | **0.039 degree** | **0.037 %** | **0.239 px** | **Aim** |
| 0.30 m toed | 0.7 m | 0.042 degree | 0.040 degree | 0.036 % | 0.240 px | Aim |

With the recommended baseline, FX-1 is **0.239 px at 0.7 m** (it was 0.19 px for the assumption b = 100 mm). The scale check is no longer the limit: the aim is the limit.

**Measured unit (issue #218).** The same method with the lens of each camera (with its distortion) and the measured arrangement, at the placement of the study (table `fixture_fx1` of the folders `measured` and `design-unit`; the design values at 0.5 m and 0.7 m are those of the table above), for `σc` = 0.1 px:

| Distance | Aim, design / measured | Level, design / measured | Scale, design / measured | Distance error, design / measured | FX-1, design / measured | The check that limits FX-1 |
| --- | --- | --- | --- | --- | --- | --- |
| 0.5 m | 0.031 / 0.031 degree | 0.029 / 0.029 degree | 0.026 / 0.028 % | 0.14 / 0.15 mm | 0.321 / 0.321 px | Aim (the two units) |
| 0.6 m | 0.037 / 0.036 degree | 0.034 / 0.034 degree | 0.032 / 0.033 % | 0.20 / 0.20 mm | 0.273 / 0.275 px | Aim (the two units) |
| 0.7 m | 0.042 / 0.042 degree | 0.039 / 0.039 degree | 0.037 / 0.039 % | 0.27 / 0.27 mm | 0.239 / 0.241 px | Aim (the two units) |

FX-1 of the measured unit is 0.241 px at 0.7 m (design 0.239 px), 0.275 px at 0.6 m (0.273 px) and 0.321 px at 0.5 m (0.321 px). The aim is the limit. The change is less than 1 %. The requirement of the fixture specification (0.239 px at 0.7 m) is a little more strict than the value of the measured unit.

### 14.2 The fixture in the view

With the recommended arrangement, camera height 0.10 m, the four balls are fully in the two images at 0.5 m, 0.6 m and 0.7 m. The smallest gap between two ball outlines is 0.77 to 1.01 times the radius (requirement: 0.20, calibration-fixture-spec 6.3) (table `fixture_view`).

The view fails in these cases (table `fixture_view`):

- The camera height is 0.20 m or more (at 0.5 m and 0.6 m), or 0.30 m (at 0.7 m), with level cameras: `B1` and `B2` are below the bottom of the image.
- The unit is 0.10 m toward the target from its nominal place: the fixture is at the left edge of the common view.

**Measured unit (issue #218).** The same grid for the measured unit, with the true outline of each ball in the raw image (table `fixture_view` of the folders `measured` and `design-unit`; the design values are those of the committed table `fixture_view`). The number is the smallest distance of a ball outline from the edge of an image (negative: a ball is not fully in an image):

| Camera height | Unit along the target line | 0.5 m, design / measured | 0.6 m, design / measured | 0.7 m, design / measured |
| --- | --- | --- | --- | --- |
| 0.05 m | 0.10 m away from the target | In view (199 px) / In view (151 px) | In view (231 px) / In view (179 px) | In view (253 px) / In view (201 px) |
| 0.05 m | Nominal place | In view (183 px) / In view (147 px) | In view (202 px) / In view (177 px) | In view (174 px) / In view (153 px) |
| 0.05 m | 0.10 m toward the target | **Not in view** (−74 px) / **Not in view** (−51 px) | **Not in view** (−66 px) / **Not in view** (−50 px) | **Not in view** (−57 px) / **Not in view** (−44 px) |
| 0.10 m | 0.10 m away from the target | In view (151 px) / In view (179 px) | In view (197 px) / In view (222 px) | In view (225 px) / In view (252 px) |
| 0.10 m | Nominal place | In view (146 px) / In view (152 px) | In view (188 px) / In view (180 px) | In view (172 px) / In view (154 px) |
| 0.10 m | 0.10 m toward the target | **Not in view** (−83 px) / **Not in view** (−55 px) | **Not in view** (−71 px) / **Not in view** (−51 px) | **Not in view** (−61 px) / **Not in view** (−44 px) |
| 0.20 m | 0.10 m away from the target | **Not in view** (−167 px) / **Not in view** (−110 px) | **Not in view** (−52 px) / **Not in view** (−12 px) | In view (16 px) / In view (54 px) |
| 0.20 m | Nominal place | **Not in view** (−176 px) / **Not in view** (−100 px) | **Not in view** (−70 px) / **Not in view** (−6 px) | In view (1 px) / In view (60 px) |
| 0.20 m | 0.10 m toward the target | **Not in view** (−233 px) / **Not in view** (−125 px) | **Not in view** (−110 px) / **Not in view** (−53 px) | **Not in view** (−79 px) / **Not in view** (−44 px) |
| 0.30 m | 0.10 m away from the target | **Not in view** (−603 px) / **Not in view** (−430 px) | **Not in view** (−355 px) / **Not in view** (−259 px) | **Not in view** (−223 px) / **Not in view** (−151 px) |
| 0.30 m | Nominal place | **Not in view** (−618 px) / **Not in view** (−434 px) | **Not in view** (−387 px) / **Not in view** (−264 px) | **Not in view** (−249 px) / **Not in view** (−155 px) |
| 0.30 m | 0.10 m toward the target | **Not in view** (−740 px) / **Not in view** (−556 px) | **Not in view** (−460 px) / **Not in view** (−303 px) | **Not in view** (−299 px) / **Not in view** (−180 px) |

Each case of the grid has the same result (in view or not in view) for the two units. At the nominal place and a camera height of 0.10 m, the smallest gap between two ball outlines is 0.86 to 0.87 times the radius for the measured unit (design 0.91 to 0.93; requirement 0.20). At 0.7 m with a camera height of 0.20 m the design has 1 px to the edge of the image; the measured unit has 60 px.

The limits on a grid of 0.01 m (table `fixture_limits`; revisions 1 and 2 do not have this table, the design values are from `design-unit`). The camera height is at the nominal place of the unit. The place of the unit along the target line is at the camera height of 0.10 m; toward the target is positive. A value of 0.00 m or −0.30 m is the end of the grid.

| Distance | Camera height, design | Camera height, measured unit | Unit along the target line, design | Unit along the target line, measured unit | Smallest gap ratio in these intervals, design / measured |
| --- | --- | --- | --- | --- | --- |
| 0.5 m | 0.00 m to 0.14 m | 0.00 m to 0.16 m | −0.20 m to +0.07 m | −0.22 m to +0.07 m | 0.82 / 0.73 |
| 0.6 m | 0.00 m to 0.17 m | 0.00 m to 0.19 m | −0.27 m to +0.07 m | −0.30 m to +0.07 m | 0.84 / 0.75 |
| 0.7 m | 0.00 m to 0.20 m | 0.00 m to 0.22 m | −0.30 m to +0.07 m | −0.30 m to +0.07 m | 0.86 / 0.78 |

- The largest camera height is 0.02 m more for the measured unit: 0.16 m at 0.5 m, 0.19 m at 0.6 m and 0.22 m at 0.7 m.
- The unit can be 0.07 m toward the target from its nominal place, for the two units and the three distances. Away from the target the limit is 0.22 m at 0.5 m (design 0.20 m) and 0.30 m or more at 0.6 m and 0.7 m.
- The smallest gap between two ball outlines in these intervals is 0.73 times the radius (design 0.82).

### 14.3 Comparison with the fixture specification

| Item of the specification | This study | Change necessary? |
| --- | --- | --- |
| Ball positions (section 5.1) and the size of the fixture | All four balls are in the common view with a large gap (section 14.2) | **No** |
| Requirement FX-1 = 0.19 px at 0.7 m for b = 100 mm (section 5.4) | 0.239 px for 0.25 m toed, limited by the aim | **Yes**: the value and the limiting check |
| Camera assumptions (section 6.1): b = 100 mm, parallel axes pointed at the fixture, camera height 0 m to 0.30 m, camera A within 0.20 m along the target line | 0.25 m, toed, level cameras at 0.10 m, the view centred on the shot (the tee 0.08 m from the left edge of the common view) | **Yes**: section 6.1, the placement window of 6.2, and the height range |
| Section 6.3 and 6.4 (no ball hides a ball, the sights and posts) | Section 6.3 examined for the gap between the balls only. The sights and the posts (6.4) are not examined for the toed cameras | Examine 6.4 again |
| Floor `σfloor` = 0.10 px (section 14.2 step 10) | The reference estimator gives 0.54 px to 0.96 px, systematic | The fixture solver must be better (section 9.3) |

This study does not change the fixture specification. The owner of the specification (task V1-T5) or a later task must make these changes.

## 15. Disagreements with the Vision 1 documents

The study calculated 316 printed values again (table `printed_check`). These do not agree (table `printed_disagree`) or need a note:

| No. | Document, section | Printed | Study | Note |
| --- | --- | --- | --- | --- |
| D1 | Vision design 5.1: "all the values together need 5 or 6 flashes" | 5 or 6 flashes | 7 flashes (2 + 5) for the HLA target at 0.7 m with a baseline of 0.25 m and `σc` = 0.25 px. Revision 2 selects 8 flashes (2 + 6, 1750 µs) for more margin. | Sections 7.1 and 7.4. 6 flashes need b = 0.30 m and pass without a margin. |
| D2 | Vision design 9.1: "agrees for the horizontal launch angle within 2 %" | Within 2 % | Agrees for a fit without weights. With the weighted fit of 8.4 step 2, the exact model is 0.69 (b = 0.1 m) to 0.94 (b = 0.3 m) of the first-order HLA at 0.6 m and 60 m/s | The printed "exact model" values of 9.3 and 9.8 are also for a fit without weights (9.8: 0.050 m/s; the weighted fit gives 0.0465 m/s). The tables of section 9 are pessimistic for a small baseline. |
| D3 | Vision design 9.7: "The angles come from the first-order formulas" | VLA 0.10 / 0.11 degree at 0.5 m, 0.11 / 0.12 degree at 0.7 m | First-order formulas: 0.109 / 0.123 degree and 0.116 / 0.142 degree. The printed values agree with the exact model of two cameras | The status M does not change. |
| D4 | Vision design 9.3, exact-model table, 0.5 m, b = 0.3 m, 35 m/s, centred | 0.10 % | 0.0946 % (fit without weights) | Small. |
| D5 | Vision design 9.2 and calibration-fixture-spec 5.3: σ_l at 0.7 m for 0.1 px | 0.052 mm | 0.0525 mm (rounds to 0.053 mm) | Rounding only. |
| D6 | Vision design 9.4, table of `σ_hla` | Values of the parallel-camera formula | The printed values agree with the form `σ_Z = σ_l / (√2 sin(γ/2))`, not with the approximation `√2 D² σc / (f b)` of the same section (up to 0.02 degree larger) | A note only. |
| D7 | Vision design 8.3 step 1: the correction of the sphere image with the radius `r` of the circle | Exact | With the radius of a circle fit (√(a b)), a residual remains: 0.115 px at 640 px from the image centre at 0.5 m, 0.016 px at 320 px (table `sphere_correction`). With the radial semi-axis of the ellipse the residual is zero. | For task V4-T3. |
| D8 | Vision design 7.3 and 9.1: the design value 0.25 px for a moving ball | Random only | The reference estimator gives a spread of 0.248 px and a bias of approximately 1 px toward the strobe (section 9.1). The bias gives a speed bias of −0.3 % to −0.4 %. | The error model has no bias term. For tasks V4-T1 and V4-T7. |
| D9 | Calibration fixture specification 5.4 and 6.1 | FX-1 0.19 px, b = 100 mm, parallel | 0.239 px, 0.25 m toed (section 14) | Section 14.3 |
| D10 | Vision design 5: "the images are separate only above approximately 33 m/s" (1500 µs) | 33 m/s | Two ball images touch below 2 R / Δt = 28.4 m/s at 1500 µs (table `flash_plans`) | The printed value probably includes a gap. The study does not examine it. |

## 16. Answers to the message of vision-design section 14.1

1. **The baseline and the orientation, and the common view.** Baseline 0.25 m, cameras turned toward each other by 11.8 degrees each (section 6). The common view along the target line is 0.45 m at 0.5 m and 0.55 m at 0.7 m (section 6.2). The enclosure must permit this (section 13).
2. **The flash pattern.** Revision 2 selects 8 flashes, 1750 µs apart: 2 before the impact and 6 after it (section 7.4). The alternative is 7 flashes, 2000 µs apart: 2 before and 5 after (revision 1). The two patterns give the flash budget of vision-design 5.1 and pass the targets with the images that stay in the common view. The spin limit is 17 143 RPM (15 000 RPM for the alternative). [The safety document](../../docs/safety.md), section 2.4, gives the exposure calculation and the bank calculation for these patterns (section 7.3). These patterns have more flashes than the "5 or 6" of vision-design 5.1 (D1).
3. **The centre error of a moving ball image on synthetic images.** With the reference estimator: a spread of 0.248 px and a bias of approximately 0.6 px to 1.4 px toward the strobe (section 9.1). The real detector must be measured again.
4. **The largest session distance for each target of Vision 4.** With `σc` = 0.25 px: the ball speed and the VLA 1.00 m or more, the HLA 0.75 m (section 8.2).

The message tells that the model is first order and that a best fit is approximately 30 % better. The study confirms this for the VLA (0.71 times) and for the HLA with a small baseline (0.69 times for b = 0.1 m). For the recommended baseline, the gain is smaller (section 8.3).

### 16.1 Assumptions A2 and A4

- **A2 (b = 0.1 m, 0.2 m or 0.3 m, parallel cameras).** The study replaces it: b = 0.25 m with toed cameras. Parallel cameras with b = 0.2 m or more lose the common view at 0.5 m (section 6.1). No parallel arrangement of the sweep passes all targets.
- **A4 (3 flashes, 12 µs, 1500 µs).** With 3 flashes, the HLA fails at 0.5 m and 0.7 m with each arrangement of the sweep (section 3.2), and the flash budget of vision-design 5.1 is not given. The study replaces it with 8 flashes, 1750 µs apart (revision 2; 7 flashes, 2000 µs apart, in revision 1). The flash width of 12 µs stays.

### 16.2 Other milestones

| Milestone | Target (first target) | What this study shows |
| --- | --- | --- |
| Vision 3 | Aim and level error less than 0.2 degree, a scale error of 0.5 % found | FX-1 is 0.239 px at 0.7 m (section 14.1). With the reference estimator and 8 frames, the aim error is 0.184 degree (0.7 m) to 0.307 degree (0.5 m) and the level error 0.189 to 0.308 degree: **fail** at 0.5 m and 0.6 m, and more than the limit of 0.1 degree of the fixture specification at 0.7 m (section 9.3). The fixture solver needs a better outline fit. |
| Vision 6 | Club speed error less than 3 % | First order, 2 club images 2000 µs apart, a club point error of 3 px, 43 m/s: 1.85 % at 0.5 m and 2.59 % at 0.7 m (1 sigma) with two cameras; 4.41 % and 3.86 % with one camera (`ball_depth`). The target for 95 of 100 shots needs a club point error of 2.43 px or less at 0.5 m and 1.74 px or less at 0.7 m (table `spin_club`). |
| Vision 7 | The targets of Vision 4 down to 5 m/s | At 1750 µs (selected pattern), the images touch below 24.4 m/s (21.3 m/s at 2000 µs, 28.4 m/s at 1500 µs). Vision 7 needs its own method (task V7-T1). |
| Vision 8 | Spin rate within 10 %, spin axis within 3 degrees | Section 10. Ball image size sufficient (first order). Spin limit 17 143 RPM (selected pattern). |

## 17. Items that are open

| No. | Item | Who |
| --- | --- | --- |
| O1 | Done on 10 December 2026: the exposure calculation of the safety document for 7 or 8 flashes, 1500 µs or more apart, flash width to 52 µs ([safety document](../../docs/safety.md), section 2.4). It covers the selected pattern and the alternative. Open: the acceptance by the owner, and the calculation for the calibration flashes (task V3-T9). | Owner, owner of the safety document |
| O2 | The centre error of the real detector (spread and bias) on the same synthetic images, and then on real images | Tasks V4-T1, V4-T7, V12-T3 |
| O3 | The bias from the side light (section 9.1): a fit that finds the true outline on the dark side, or a correction | Task V4-T1 |
| O4 | The outline fit of the fixture balls: the reference estimator does not obey FX-1 (section 9.3) | Tasks V3-T4, V4-T1 |
| O5 | The correction of the sphere image with the radial semi-axis, not the circle radius (D7) | Task V4-T3 |
| O6 | The changes of the fixture specification: FX-1, section 6.1, the placement window, the height range, section 6.4 for toed cameras (section 14.3) | Task V1-T5 owner, V3-T3 |
| O7 | The real F-number and the real lens distortion. Examine the focus again for a lens faster than F2.0 | Task V3-T1 |
| O8 | The size of the camera board (width, depth of the optical centre), for the width of the enclosure (E9) and the length of the mount bar (section 13.1) | Enclosure design, owner |
| O9 | The trigger time: for the selected pattern the first flash 3500 µs before the impact (4000 µs for the alternative), thus the radar club detection early enough; the camera exposure of 12 262 µs (12 012 µs) plus `flash_delay_us` (section 7.4.3) | Tasks V6-T2, V7-T1, firmware, camera probe |
| O10 | A camera gain that changes with the session distance (the study examined only a wider flash) | Task V3-T5 or V5 |
| O11 | Shots with a VLA above 24 degrees and a ball that is not on the target line (tee positions) in the common view | Task V2-T4 (shot sets) |
| O12 | A strobe position that gives a smaller bias (for example the emitters closer to each line of sight) | Enclosure design |
| O13 | The impact sound comes in the blank window of the firmware for all the patterns of section 7.4 (issue #162) | Firmware |
| O14 | The brightness of the real mat, tee and ball in infrared light with 8 flashes, and the light of the last flash, on the first board (section 7.4.5, 7.4.7) | Stage 1 and 2 tests, task V3-T11 |
| O15 | The acceptance of the selected pattern by the owner. Then the firmware settings of section 7.4.6 | Owner, firmware |
| O16 | The light that is not from the strobe. The exposure of the selected pattern (12 462 µs or more) is 3.88 times the exposure of the pattern of 3 flashes, 1500 µs apart (3212 µs), which was the firmware default until version 0.6.0. The 850 nm filter passes sunlight and the light of lamps at 850 nm. This light increases with the exposure; the strobe light does not. The study does not model it (assumption A7). On the first real images: a frame with the same exposure and no flash in the room of the owner (window, lamps), and its grey level against the threshold of the detector (background + 40) | Stage 3 tests, task V3-T11, camera probe |
| O17 | The ball at rest (section 9.5): at 0.5 m the reference estimator finds no circle (the region joins the tee and the mat). Options: a detector that limits the region of the ball at rest to the tee zone, or that ignores the edge points toward the tee; a darker surface under the unit and the tee; a lower camera gain (it also decreases the contrast of the moving images: 66 grey levels or more at 0.7 m, section 7.4.5); a different strobe position or angle that gives less light to the mat near the unit; a shorter flash (the firmware has one `flash_width_us` for all the flashes: it also decreases the light of the moving images). 1 flash before the impact does not correct it in this model, and it removes the club speed from the images. | Task V4-T1, V4-T2, enclosure design, owner |
| O18 | The brightness check of section 7.4.5 uses one shot of each class and no noise. Examine more shots, the noise and the real detector | Task V4-T1 |
| O19 | The profile `study` of the shot sets (`flopshot/synth/sets/profiles.py`) and its line in the vision plan (profiles table) use 7 flashes, 2000 µs ("the recommendation of the study", "the safety calculation is open"). They must use the selected pattern after the owner accepts it, with a link to safety section 2.4 | Design revision after this study |
| O20 | Done in revision 2: the rendered moving images and the end-to-end values for 6 images after the impact (the selected pattern) and for the alternative (section 9.4) | - |
| O21 | The tables of the measured unit (section 20) use first values of a rough tool. Make them again with the camera calibration of the app. An error of the camera calibration is not in the numbers | Tasks V3-T1, V12 |
| O22 | The first detector on rendered images of the measured lens (as section 19), and the acceptance conditions AC1 to AC5 of vision-design 9.13 on these images. Not done (section 20.5) | A new issue, owner |
| O23 | The windows of the enclosure against the field of view of the measured lenses (section 13, requirement E5) | Enclosure design, owner |
| O24 | The value `OPTICAL_CENTRE_DEPTH` of the enclosure: the calculation of section 13.1 gives 21.2 mm to 22.3 mm, not 10 mm. A measurement of the camera, and a decision | Owner |
| O25 | Done (review of pull request #265): the cause of the smaller bias and spread of the centre with the measured lens is the reference estimator on an outline that is not a circle: mainly its fit weights (the gradient weight and the Huber weight), and on images with noise also its edge points. It is not a property of the unit: a circle fit with no weights on an independent edge measure gives almost the same bias for the two lenses (section 9.6.1). The first detector on images of the measured lens stays open (item O22) | - |

## 18. How to make the numbers again

From `software/host`:

    uv run python -m flopshot.synth.study --out ../docs/camera-geometry-study

The command uses fixed seeds. The same command gives the same files. It takes approximately 20 minutes (2 processor cores). With the option `--cache <folder>`, the command keeps each stage in the folder. A new run with the same folder continues from the last stage that is complete. Thus the command can run in parts of a few minutes. The files are the same with and without the cache. Delete the folder after a change of the code. It writes `results.md` and one CSV file for each table in `software/docs/camera-geometry-study/`.

**The tables of the measured unit (issue #218).** From `software/host`:

    uv run python -m flopshot.synth.study --unit measured --out ../docs/camera-geometry-study/measured --cache <folder> --jobs <processes>
    uv run python -m flopshot.synth.study --unit design --out ../docs/camera-geometry-study/design-unit --cache <other folder> --jobs <processes>

These commands do not make the design tables again and do not change them. They run the steps that apply to one fixed unit (the views, the fixture in the view, requirement FX-1, the Monte Carlo of the two flash patterns, the rendered images, the rendered fixture, the ball at rest and, for the measured unit, the calculation of the depth of the optical centre). `--unit measured` uses the lens and the camera arrangement of `flopshot.synth.measured`. `--unit design` uses the decided arrangement with the nominal lens: with the same seeds it gives the numbers of the design tables where a design table has the value (1125 values of 14 design tables are equal in the committed folder `design-unit`: test `test_the_committed_design_unit_tables_agree_with_the_design_tables`), and it gives the design values for the tables that revisions 1 and 2 do not have. Each command writes `results.md` and one CSV file for each table. The seeds are fixed. Each stage is independent: with `--cache <folder>` a stage that is complete is kept and the tables are written after each stage, and `--jobs` runs the stages in more than one process (the files are the same for each number of processes). `--stage <name>` runs one stage; `--list-stages` gives the names. The option `--strobe` is an option of `--detector` only (section 19): with `--unit` it is an error, because `--unit` measures the two strobe positions. The two runs took 36 minutes (measured unit) and 27 minutes (design unit) on a computer with other work. Use a different cache folder for each unit, and delete the folder after a change of the code or of the measured values.

| Module | Contents |
| --- | --- |
| `flopshot/analysis/errors.py` | The formulas of vision-design section 9 |
| `flopshot/synth/arrangement.py` | The arrangements, the placement at a distance, the common view, the position of the strobe |
| `flopshot/synth/lens_blur.py` | The blur of the lens (the values of the lens, the Gaussian approximation) and its use on a rendered frame |
| `flopshot/synth/study/stereo.py` | Triangulation, the correction of the sphere image, the fit, the shot values (study only) |
| `flopshot/synth/study/montecarlo.py` | The Monte Carlo and the linear model |
| `flopshot/synth/study/estimator.py` | The reference estimator (study only, not the first detector) |
| `flopshot/synth/study/rendered.py` | The rendered moving balls and fixture balls |
| `flopshot/synth/study/fixture.py` | FX-1 (appendix A of the fixture specification), the fixture view |
| `flopshot/synth/study/optics.py` | The best focus, the depth of field, light, first-order spin and club speed |
| `flopshot/synth/study/printed.py` | The printed numbers of the Vision 1 documents |
| `flopshot/synth/study/pattern.py` | The pattern comparison of revision 2: candidates, timing, images in the common view, brightness of the objects that do not move, the ball at rest, mount bar |
| `flopshot/synth/study/run.py` | All the steps and the tables; `step_select` is the rule of revision 1, `step_pattern` and `select_pattern` are the comparison and the rule of revision 2 (section 7.4), `step_pattern_rendered` and `step_rest` give sections 9.4 and 9.5 |
| `flopshot/synth/study/unit.py` | The steps for one fixed unit (option `--unit`, issue #218): the measured unit of `flopshot/synth/measured.py`, or the decided arrangement with the nominal lens |
| `flopshot/synth/study/detector.py` | The first detector on the images of three steps (option `--detector`, section 19) |

The tests are in `software/host/tests/test_synth_study.py` and `software/host/tests/test_synth_study_unit.py` (the steps for one fixed unit). They compare the formulas with a Monte Carlo with fixed seeds (vision-design 12.6), examine the printed numbers, and run a quick subset of the study.

## 19. The first detector on the images of the study (issue #188)

The first detector exists now (`flopshot.analysis.detect.ClassicDetector`, vision-design section 7.3). The option `--detector` renders the images of the steps `step_pattern_rendered` (section 9.4), `step_fixture` (section 9.3) and `step_rest` (section 9.5) again, with the same seeds and the same arrangement (`b250-toed`), and gives each image to the detector in place of the reference estimator. The comparison is the same. The detector gets the full frame and the calibration of the synthetic provider; it finds the ball images itself. A ball image is "found" if the detector gives an observation less than half a radius from the true centre. The result tables are in [camera-geometry-study/detector/results.md](camera-geometry-study/detector/results.md). The tables of sections 1 to 18 do not change.

Two strobe positions, each with the strobe energy of 220 DN at 0.5 m:

- `centre`: the strobe of the study (0.05 m above the centre of the baseline, assumption S9).
- `enclosure`: the strobe of the camera bar of pull request #183 (camera bar revision 2 with the board on tower revision 1), 0.10 m below the centre of the baseline, in the plane of the optical centres. Camera bar revision 3 (issue #282, [enclosure README](../../hardware/enclosure/README.md)) puts the centre of the emitters level with the baseline, 8.2 mm behind the optical centres. This study did not calculate that position. The cameras stay those of `b250-toed` (no lens distortion, 0.25 m): the stereo code of the study has no lens distortion, thus the measured lenses of `flopshot.synth.measured` are not used here.

For a check, the detector option also runs the reference estimator on each image: with the strobe `centre` it gives the values of tables `pattern_rendered_centres` and `rest_centre` again (the same images).

Results (tables `detector_centres`, `detector_e2e`, `detector_fixture`, `detector_rest`, `detector_conditions`):

| Value | Strobe `centre` | Strobe `enclosure` | Reference estimator, strobe `centre` |
| --- | --- | --- | --- |
| Moving images found | 1832 of 1832 | 1832 of 1832 | 1832 of 1832 |
| Spread of a moving centre, 0.5 / 0.6 / 0.7 m (both patterns) | 0.013 / 0.010 / 0.009 px | 0.008 to 0.009 / 0.007 / 0.007 px | 0.256 to 0.321 / 0.211 to 0.212 / 0.214 to 0.252 px |
| Largest mean error of `x` or `y` of one camera | 0.024 px (0.5 m) | 0.016 px (0.5 m) | 1.38 px |
| Mean speed error, worst class | +0.010 % (0.5 m) | +0.009 % (0.5 m) | −0.466 % |
| Fixture ball, 8 frames, total error 0.5 / 0.6 / 0.7 m | 0.072 / 0.095 / 0.117 px | 0.189 / 0.208 / 0.216 px | 0.939 / 0.652 / 0.546 px |
| Ball at rest found (2 flashes before the impact) | 4 of 4 in each camera, 0.5 m to 0.7 m | 4 of 4 | 0 of 4 at 0.5 m |
| Ball at rest, largest RMS centre error of one camera | 0.118 px (0.5 m, saturated); 0.026 px or less at 0.6 m and 0.7 m | 0.048 px (0.5 m) | 0.78 px (0.6 m) |

- The detector removes the bias of section 9.1 on these images: the mean errors are less than 0.03 px, and the speed bias is +0.001 % to +0.010 % (the reference estimator: −0.32 % to −0.47 %). These are images of the light model of the detector (vision-design 7.3.1).
- With the strobe below the cameras, the bias of the reference estimator changes direction: it moves down in the image (`y` +0.15 px to +0.84 px) and stays in `x`. The detector has no bias with either strobe.
- The fixture balls with the strobe `enclosure` have a larger error (`y` −0.14 px to −0.24 px, all toward the top of the image). The total error 0.216 px at 0.7 m is 0.90 of FX-1 (0.239 px). The detector has no rule for the seat of a fixture ball. The fixture solver (task V3-T4) must measure this with its own outline fit.
- With the strobe `enclosure` the reference estimator finds the ball at rest at 0.5 m (4 of 4): the light on the mat near the tee is different. Section 9.5 and O17 are for the strobe `centre`.
- What the detector gets: the exact lens of the synthetic provider (`flopshot.synth.calibration`, no calibration error). Thus the margins do not include an error of the lens calibration. The light parameters are fitted by the detector; it gets no strobe position or energy.
- What the frames contain: the frames of the moving ball have only the flashes after the launch (no ball at rest, no tee, no club), as in section 9.4. The frames of the ball at rest have the ball, the tee, the mat and the moving images. The fixture result for AC3 is the mean of 8 frames (the result of 1 frame is nearly the same, table `detector_fixture`).
- The limit of AC3 in table `detector_fixture` (column `fx1_px`) is FX-1 of each distance: 0.321 px at 0.5 m, 0.273 px at 0.6 m, 0.239 px at 0.7 m. The column `fx1_px` of table `fixture_rendered` gives 0.239 px at each distance. Against 0.239 px at each distance the detector also passes (largest value 0.216 px). The limit at 0.5 m and 0.6 m is a decision for the owner (vision-design 9.13).
- Time: the detector took 1.7 s to 1.9 s for each full frame (384 frames of the moving images for each strobe, a computer with other processes; vision-design 7.3 gives a mean of 0.38 s on its test frames). The full run took approximately 43 minutes (two processes, one for each strobe).

From `software/host`:

    uv run python -m flopshot.synth.study --detector --out ../docs/camera-geometry-study/detector

The option `--strobe centre` or `--strobe enclosure` measures one strobe position; with the same `--cache` folder, two processes can measure the two positions, and a last run without `--strobe` writes the tables from the cache. `--quick` runs a small case (the test `tests/test_synth_study_detector.py`).

## 20. The measured unit (issue #218)

### 20.1 What was done

Issue #218: run the study again with the measured lens and the measured camera arrangement of the unit of the owner. The owner decided (13 December 2026):

- The design tables of the study (the sweep of the baselines, the selection of the arrangement and of the flash pattern, all with the nominal lens) stay as the record of the design decision.
- The tables that depend on one unit get the values of the measured unit next to the design values.
- The two flash patterns stay (8 flashes 1750 µs apart, 7 flashes 2000 µs apart). Where a table depends on the pattern, it gives the two.
- The analysis, the floor of the centre uncertainty (0.25 px), the HLA limit and the targets do not change. A target that the measured unit fails is reported, not corrected.

The measured unit is that of `flopshot.synth.measured` (the calibration of 12 December 2026 with the 850 nm filters; table `unit` of the folder `measured`):

| Value | Camera A | Camera B | Design |
| --- | --- | --- | --- |
| Focal length (fx) | 1372.5 px | 1371.6 px | 1333.3 px |
| Image centre | (703.0, 351.2) px | (689.4, 372.9) px | (639.5, 399.5) px |
| k1, k2 | −0.3750, 0.1764 | −0.3764, 0.1841 | 0, 0 |
| Distortion at the corners of the image | 73 px to 138 px | 79 px to 127 px | 0 |
| Turn toward the other camera | 11.66 degrees | 10.73 degrees | 11.77 degrees |
| Baseline | 245.43 mm | | 250 mm |
| The optical axes cross in front of the baseline | 0.620 m | | 0.60 m |

**Limit of these values.** They are first values of a rough tool (`software/tools/bench`): one set of 20 pairs of frames, no uncertainty for the lens values. They are not the camera calibration of the app. The Monte Carlo and the rendered images use the true lens of each camera. Thus the numbers do not contain an error of the camera calibration.

### 20.2 Tables that changed and tables that did not change

| Section | Tables | State |
| --- | --- | --- |
| 6.2 Common view, lens view, ball image size | `views`, `lens_view`, `ball_size` | Measured values next to the design values |
| 8.4 Accuracy of the two patterns | `accuracy`, `accuracy_worst`, `sigma_c_max`, `dmax`, `accuracy_spread` | Measured values next to the design values |
| 9.6 Centre errors on rendered images, fixture ball, ball at rest | `rendered_centres`, `rendered_summary`, `rendered_e2e`, `rendered_images`, `fixture_rendered`, `rest_centre`, `rest_position` | Measured values next to the design values, for the strobe of the study and the strobe of the enclosure |
| 13 Field of view for the enclosure (E5) | `lens_view` | Measured values given; the requirement is not changed |
| 13.1 Mount bar on the bed of the printer: the paragraph "The depth of the optical centre" | `optical_centre` | A calculation; the value of the enclosure is not changed |
| 14.1 Requirement FX-1 | `fixture_fx1` | Measured values next to the design values, at 0.5 m, 0.6 m and 0.7 m |
| 14.2 Fixture in the view | `fixture_view`, `fixture_limits` | Measured values next to the design values; `fixture_limits` is new |

Not changed and not calculated again:

| Tables or text | Why |
| --- | --- |
| `sweep`, `smallest_baseline`, `tradeoff`, `recommended`, `dmax`, `required_sigma_c` of revision 1 (sections 6.1, 7.1, 7.2, 8.1 to 8.3) | The record of the design decision (nominal lens). Section 8.4 gives the measured unit for the two patterns. |
| `pattern_candidates`, `pattern_worst`, `pattern_accuracy`, `pattern_toe`, `mount_bar` (sections 6.3, 7.4, 13.1) | The record of the selection of the pattern, of the turn angle and of the bar. |
| `printed_check`, `printed_disagree`, `flash_plans` (sections 4.1, 7, 15) | They do not depend on the unit (the formulas of the Vision 1 documents, the timing). |
| `pattern_light`, `pattern_light_summary` (section 7.4.5) | The brightness of the objects that do not move. Not in the list of issue #218. Not calculated again. |
| `focus`, `spin_club`, `sphere_correction`, `light` (sections 10, 11, 12) | Not in the list of issue #218. The focus table uses f = 4 mm; the measured lens has 4.12 mm (fx × 3 µm). Not calculated again. |
| `rendered_summary`, `rendered_e2e`, `rendered_images` of revision 1 (sections 9.1, 9.2), the strobe at the side | Section 9.6 gives the measured unit with the steps of revision 2 (the two patterns). The strobe at the side is not a strobe position of the unit. |
| The ball at rest with 1 flash before the impact (section 9.5) | The two patterns of the owner have 2 flashes before the impact. |
| Section 19, the folder `detector` | The first detector on images of the measured lens is not done (section 20.5). |
| The first-order formulas of `flopshot.analysis.errors` (sections 4.1, 8.3) | They use the nominal lens. The Monte Carlo of the measured unit does not use them. |

### 20.3 What is different in the calculation for the measured unit

- **The lens.** Each camera has its own lens with the distortion (the model of OpenCV: k1, k2, p1, p2). The projection, its derivative (for the triangulation and the covariance of a position), the correction of the sphere image and the truth of a ball image use this lens. For the nominal lens the code gives the same numbers as before: the command of revision 2 gives the 34 CSV files and `results.md` of the folder `camera-geometry-study/` with each byte the same.
- **The placement.** The unit is level, the baseline is along the target line, the centre of the baseline is 0.10 m above the mat, and the tee is 0.08 m from the left edge of the common view (`place_rig`; the placement of the shot set profiles `measured` and `measured-7`). The two cameras are not symmetric: the level frame is the mean of the two optical axes.
- **Two rules for the common view.** The placement uses the rule of revisions 1 and 2: the image of the ball centre with a margin of the pinhole radius f R / Z. For a lens with distortion this margin is too large near the edges. The Monte Carlo, the images in the view and the columns `common_*` of table `views` use the true outline of the ball. The placement keeps the old rule, because the shot set profiles of the measured unit use it and a change moves their images. For the nominal lens the two rules are the same. This is an item for the owner (section 20.4).
- **The strobe energy.** The rule "220 grey levels at 0.5 m" applies to each unit and each strobe position (section 9.6).
- **The lens blur.** The same F-number and focus distance as the design (assumption S10), with the focal length of the measured unit.

### 20.4 Items for the owner

The most important first. The study did not change a requirement, a target or a design value.

1. **The first targets of Vision 4.** No target that the design passes fails with the measured unit (section 8.4). With `σc` = 0.25 px the largest part of a target is 0.71 for 8 flashes (design 0.76) and 0.84 for 7 flashes (design 0.89), at 0.50 m to 0.70 m. With `σc` = 0.5 px the HLA fails at 0.5 m, 0.6 m and 0.7 m, as for the design (0.52 to 0.75 degree against 0.5 degree; at 0.55 m with 8 flashes the measured unit gives 0.496 degree, a pass without a margin). No decision is necessary for the arrangement or for the patterns.
2. **The largest centre error of the pattern of 7 flashes** is 0.30 px for the measured unit and 0.25 px for the design (all five distances; 8 flashes: 0.35 px for the two units). The limit of the acceptance condition AC1 of vision-design 9.13 for 7 flashes is 0.25 px. Decision: keep the limits of the design until the camera calibration of the app gives the lens values (recommended), or use the values of the measured unit.
3. **Requirement FX-1.** 0.241 px at 0.7 m for the measured unit against 0.239 px (section 14.1). Decision: keep 0.239 px (recommended: the difference is less than 1 % and the measured values are first values), or change the requirement.
4. **Requirement E5 (the windows of the enclosure).** The measured lenses see up to 29.7 degrees to one side (E5: 25.6 degrees), 18.8 degrees down (16.7 degrees) and 35.3 degrees at a corner (section 13). The study did not examine the windows of the enclosure. Decision: examine the enclosure, and change E5 to the measured angles with a margin.
5. **The depth of the optical centre and requirement E1.** The measured baseline is 245.4 mm, not 0.25 m. The calculation of section 13.1 gives an optical centre 21.2 mm to 22.3 mm in front of the rear face of the board, not 10 mm. Decision: measure the camera, and then keep or change `OPTICAL_CENTRE_DEPTH` and the camera bar. The accuracy does not need a change (item 1).
6. **The rule of the common view for a lens with distortion** (section 20.3). Decision: keep the two rules (the placement with the pinhole margin, the accuracy with the true outline), or use the true outline for the placement also. The second option moves the unit by approximately 4 mm and changes the images and the hashes of the shot set profiles `measured` and `measured-7`.
7. **The view and the setup.** With the same rule for the tee, the measured unit is 0.032 m to 0.048 m farther toward the target than the design, the common view is 3 % to 9 % wider, and its top is 0.021 m to 0.029 m lower (section 6.2). The preview of the app that shows the place of the tee must use the calibrated lens. Shots with a VLA above 24 degrees are not examined (item O11); the lower top of the view makes this item more important.
8. **The fixture in the view** (section 14.2). The limits of the measured unit are a little wider than those of the design: a camera height to 0.16 m (0.5 m), 0.19 m (0.6 m) and 0.22 m (0.7 m); the unit to 0.07 m toward the target. Requirement E4 (0.10 m) does not change. The limit of 0.07 m toward the target applies to the design and to the measured unit; the fixture specification still has the first value of 0.20 m (its section 6.1).
9. **The bias of the centre toward the strobe and the speed bias** (section 9.6.1) are smaller with the measured lens (0.46 px to 0.96 px against 0.76 px to 1.38 px; −0.17 % to −0.30 % against −0.33 % to −0.47 %), but more than the limits of AC2. These are numbers of the reference estimator, not a property of the unit: the cause of the difference is the reference estimator (mainly its fit weights, and also its edge points) on a ball outline that is not a circle (with the measured lens the outline near the ends of the common view is shorter along the radius of the image, with a pinhole it is longer). A circle fit with no weights on an independent edge measure gives almost the same bias toward the strobe for the two lenses (section 9.6.1). The same applies to the smaller spread (section 8.4, table `accuracy_spread`). Decision: measure the first detector on images of the measured lens (item O22).
10. **The fixture ball** (sections 9.6.2 and 9.6.3). The reference estimator does not obey FX-1 with the measured lens (0.346 px to 1.031 px). A part of the error is the shape of the outline with a sector that is not used. This is information for the fixture solver (task V3-T4): fit the outline with the lens of the camera, not a circle in the raw image.
11. **The strobe energy.** The rule of 220 grey levels gives 1 % less energy for the measured unit (section 9.6). No decision is necessary.
12. **The design with the strobe of the enclosure.** For the nominal lens, the spread of the reference estimator with the strobe of the enclosure (0.330 px and 0.278 px) gives a pass without the margin of 10 % (section 8.4). This is not a result of the measured unit; revision 2 did not have this strobe position.

### 20.5 Not done

- The first detector (section 19) on rendered images of the measured lens, and the acceptance conditions AC1 to AC5 of vision-design 9.13 on these images. A possible new issue (item O22).
- An error of the camera calibration in the Monte Carlo (the true lens is used).
- The steps of section 20.2 that were not calculated again.
- The fixture specification, sections 6.2 (the placement window in pixels), 6.3 and 6.4 (the gaps of the sights and of the posts): the script of revision 2 of the specification is not in the repository. Only the gap between the balls is calculated (section 14.2).
- A second set of calibration pairs, to examine how the measured values repeat.
