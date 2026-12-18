# FlopShot vision software: design of the analysis

## 1. About this document

This document gives the design of the analysis. The analysis is the part of the vision software that calculates the shot data of one record.
It gives the steps of the analysis, the input, the output and the data types of each step, the detector interface, the error model, the quality flags and the structure of the package `flopshot.analysis`.
A different person can write and test each step from this document.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.
[The glossary](../../docs/glossary.md) gives the technical names.

Issue #63 is the record of this design. It is the task V1-T1 of [the vision plan](vision-plan.md).

Related documents:

| Document | Contents |
| --- | --- |
| [Vision plan](vision-plan.md) | The decisions (section 3), the design outline (section 4), the milestones and the risks |
| [Coordinate frames and signs](vision-frames.md) | All the frames, the axes, the angles, the signs and the image coordinates. This document does not define them again. |
| [Shot record format](shot-record-format.md) | The files of a record. Section 12 gives the analysis result (`analysis.json`). Section 5.9 gives the image labels (`annotations.json`). |
| [Calibration fixture specification](calibration-fixture-spec.md) | The calibration fixture, the fixture balls `B1`, `B2`, `B3`, ..., the fixture definition data, the result of the fixture solver and the limits of the session calibration |
| [Capture app design](capture-app-design.md) | The record consumers (section 16) and the checks of the capture (section 13) |

Values that show "(first value)" or "(first target)" are not measured. Change them when the synthetic sessions, the camera geometry study (task V2-T6) and the first real shots give data.
Each assumption has a number (A1, A2, ...). Section 15 lists them.

## 2. Status

**Status: draft, revision 3, 11 December 2026.** The code of the tasks V4-T1 to V4-T4, V4-T6, V4-T8 and V6-T1 to V6-T3 is in the package `flopshot.analysis` (section 12.1). Revision 3 is the design revision of issue #168: it puts the decisions of the owner of 10 December 2026 and the results of the camera geometry study, of the club head model and of the simulator into this document.

| Revision | Date | Change |
| --- | --- | --- |
| 1 | 8 December 2026 | First version (task V1-T1, issue #63) |
| 2 | 8 December 2026 | The results of an independent review and the decisions of the owner of 8 December 2026. The most important decision: the unit is 0.5 m to 0.7 m from the ball (was 0.5 m to 1.0 m). Section 9.9 gives the reason. |
| - | 10 to 11 December 2026 | Changes without a new revision number: the tasks of Vision 4 added the detector (section 7.3), the associate step (section 8.2), the position step (section 8.3), the fit and the reference (sections 8.4 and 8.5), the spin model (section 8.7.2), the first quality step (section 8.8), `analyse_record` and `record_input` (sections 12.2 and 12.5), the command (section 12.4) and the measured errors (section 9.10). They did not change the revision number. |
| 3 | 11 December 2026 | Design revision (issue #168). The camera arrangement and the flash pattern of the owner decisions of 10 December 2026 (sections 2, 5, 5.1, 9.11). The open choice of 7 or 8 flashes, with the evidence (section 5.1). The club head covers a part of a ball image, never all of it; the contact phase; the impact time (sections 5, 8.4, 8.6, 10.1). A bias term in the error model (section 9.12). The acceptance conditions of the detector and of the fixture solver (section 9.13). The numbers of section 9 that the camera geometry study did not agree with (sections 5, 8.3, 9.1 to 9.8). Section 14.1 is answered. The status of the assumptions (section 15). |
| - | 12 December 2026 | Task V6-T2 (issue #95), without a new revision number: the club step (section 8.6) with the method, the cases that fail and the time from the impact to the launch (195 µs ± 15 µs; `contact_half_us` 225 µs → 195 µs), the causes of the club speed (section 10.1), the modules of Vision 6 (section 12.1), the rule of the benchmark for the club speed (section 12.5), open items 14 to 18 (section 14) and the results for A8 and A9 (section 15). The review of task V6-T2 changed the selection of the club images (the leading edge, the check with the impact time, certain flash numbers), the surface of `"ball_depth"` (the plane of the target line), the epipolar gate and the causes. |
| - | 12 December 2026 | The integration of Vision 6 (tasks V6-T1, V6-T2 and V6-T3 in one branch), without a new revision number: the club head detector (section 7.3.2) is step 9 of section 7.3; the radar values (section 8.10) come from `record_input`; the associate step gets only the club observations that the club step uses (section 8.2 step 5); detector 1.4.0 finds a saturated ball at rest in a region with club pixels (section 7.3, step 11); the benchmark of the club speed with the real detector (section 14, items 18 to 20). |
| - | 13 December 2026 | Issue #100 (part, Vision 4), without a new revision number: detector 1.5.0 fits the ball images of one region together (section 7.3, step 12); the smallest step 0.4 ball diameters; analysis version 0.6.0. |
| - | 13 December 2026 | Issue #231, without a new revision number and without a change of the analysis: how the benchmark of Vision 4 counts "the flash count is a cause" (only `rival` as the reason; sections 8.8 and 12.5.2), the column `ambiguous_reasons` of `shots.csv`, the table of the report and rule 3 of the check of the part `full`. |
| - | 13 December 2026 | Issue #241 (and a part of issue #100), without a new revision number: detector 1.6.0 (section 7.3). Step 6a: a ball image that the edge of the frame cuts gets its centre up to a cut part of 70 %, and no observation above it; step 7: a part of the uncertainty for the cut; step 10: two circles of one ball image give one observation (by the arc of edge points; for a pair that the frame cuts, the circle whose refinement with the pixels of the two holds: review of pull request #266). Analysis version 0.7.0. Rule 4 of the check of the benchmark (section 12.5.2). |
| - | 14 December 2026 | Issue #230, without a new revision number: without a camera calibration the analysis uses the default lens, the measured lens of one unit (sections 6.5, 7.1, 8.2, 8.3, 8.8, 10.1, 11.3, 11.4, 12.1 and 12.4); analysis version 0.7.1. |
| - | 14 December 2026 | Issue #247, without a new revision number: stricter rule for `"absent"` in `fixture_solver.fixture_presence`, non-tee fixture ball check (`B2`, `B3`, `B4`), calibration-mode to tee-watcher handoff, and new-session policy (sections 6.6, 11.4 and 12.1; [calibration fixture specification](calibration-fixture-spec.md), section 14.6). |
| - | 15 December 2026 | Issue #253, without a new revision number: faster shading refinement, overlap fit, club and associate steps (analytic geometry derivatives, edge-band shading skip, sparse outline fit, `COARSE_GRID` 1 with 30 coarse iterations and coarse tolerances, early overlap route in step 10), and parallel frame detection (up to 4 threads for `ClassicDetector` in `analyse_record`); detector 1.6.1 and analysis version 0.7.2 (sections 7.3 and 12.2). |
| - | 17 December 2026 | Issue #295, without a new revision number: detector 1.7.0 accepts a ball with dark marks (section 7.3, steps 4, 5a, 6 and 6a, and the measurement "A ball with dark marks"); analysis version 0.8.0. |
| - | 17 December 2026 | Issue #302, without a new revision number: detector 1.8.0, the saturated ball (section 7.3, steps 6a, 7 and 10, the limit of a given circle in step 7, and the measurement "The saturated marked ball at rest"); analysis version 0.9.1. |

Two reviewers examine this document.

The owner decided the camera arrangement on 10 December 2026 ([critical path](../../docs/critical-path.md), section 12): the baseline `b` is 0.25 m, and each camera is turned toward the other camera. The [camera geometry study](camera-geometry-study.md) recommends a turn of 11.8 degrees for each camera (the two optical axes cross 0.60 m in front of the centre of the baseline, study section 6.3). Sections 9.1 to 9.9 keep the symbol `b` and the values 0.1 m, 0.2 m and 0.3 m of assumption A2 for the general model. Section 9.11 gives the values for the decided arrangement.

## 3. Scope

This document gives:

- The eight steps of the analysis: detect, associate, position, fit, reference, club, spin and quality (section 8).
- The data types of each step, with their fields and units (sections 6 to 8).
- The detector interface (section 7). A trained detector can replace the first detector through this interface.
- The error model (section 9).
- The rule of each quality flag, and how the status and the confidence of each value come from the checks (section 10).
- How the analysis uses the camera calibration and the session calibration (section 11).
- The structure of the package `flopshot.analysis` (section 12).

This document does not give:

- The frames, the axes, the angles and the signs. [The coordinate frames document](vision-frames.md) gives them. This document uses the frame names `cam_a`, `cam_b`, `unit`, `fixture` and `target` of that document.
- The fields of `analysis.json`. Section 12 of [the shot record format](shot-record-format.md) gives them. This document gives the values that the analysis supplies to that file.
- The fields of `annotations.json`. Section 5.9 of [the shot record format](shot-record-format.md) gives them.
- The calibration fixture, the fixture solver and the limits of the session calibration (aim, level, distance). [The calibration fixture specification](calibration-fixture-spec.md) gives them.
- The file of the camera calibration (task V3-T2) and the record of the session calibration (tasks V3-T5 and V3-T10). Section 11 gives only the values that the analysis needs from them.
- The OpenGolfSim output (issue #59). The analysis gives the status of each value (section 10.3). Thus an output can decide what it sends for each status. This document gives no rule for what an output sends.
- Left-handed players. Section 13 tells what changes.

## 4. Overview

### 4.1 Data flow

```mermaid
flowchart LR
    REC[Record:<br/>frames, flash times,<br/>labels] --> DET[1. Detect]
    DET --> ASSOC[2. Associate]
    ASSOC --> POS[3. Position]
    CCAL[(Camera<br/>calibration)] --> POS
    POS --> FIT[4. Fit]
    FIT --> REF[5. Reference]
    SCAL[(Session<br/>calibration)] --> REF
    ASSOC --> CLUB[6. Club]
    FIT --> CLUB
    RADAR[Radar and<br/>microphone] --> CLUB
    ASSOC --> SPIN[7. Spin]
    POS --> SPIN
    REF --> SPIN
    FIT --> QUAL[8. Quality]
    REF --> QUAL
    CLUB --> QUAL
    SPIN --> QUAL
    MOVE[Movement<br/>status] --> QUAL
    QUAL --> OUT[Analysis result<br/>analysis.json]
```

| Step | Input | Output | Section |
| --- | --- | --- | --- |
| 1. Detect | One frame of one camera | `FrameDetections`: the ball observations and the club observations of the frame | 7, 8.1 |
| 2. Associate | The detections of all frames, the flash times | `Association`: the flash of each ball image, the ball before the impact, the pairs of the two cameras | 8.2 |
| 3. Position | The association, the camera calibration | `BallPositions`: one position in the unit frame for each flash, with a covariance | 8.3 |
| 4. Fit | The positions, the flash times, the level | `BallFit`: the velocity and the speed, with a covariance, and the launch time | 8.4 |
| 5. Reference | The velocity, the session calibration | `LaunchAngles`: the vertical launch angle and the horizontal launch angle | 8.5 |
| 6. Club | The club observations, the fit, the radar values, the microphone time | `ClubResult`: the club speed, the impact time and the comparisons | 8.6 |
| 7. Spin | The ball images, the positions, the reference | `SpinResult`: the spin rate and the spin axis | 8.7 |
| 8. Quality | All the results, the calibration status, the movement status | `Quality`: the flags, and the status, the uncertainty and the confidence of each value | 8.8, 10 |

Only the reference step (step 5) and the spin axis use the aim and the level. The ball speed, the club speed and the spin rate do not use them (vision plan, section 4.3).

### 4.2 Three places, one code

The same code operates in three places (vision plan, section 4.1):

| Place | How it gets a record | What it does with the result | Task |
| --- | --- | --- | --- |
| The capture app, for each live shot | A record consumer (capture app design, section 16) | The storage writer writes `analysis.json` (section 12.3). Then the core gives the result to the outputs and to the user interface. | V5-T1 |
| The command `flopshot-analyse`, for recorded sessions | Reads the records from the disk | Writes `analysis.json` | V4-T6 |
| The benchmark, for synthetic sessions | Reads the records from the disk | Compares the result with `truth.json` (task V2-T2). Writes the result with the origin `benchmark`. | V2-T5 |

The three places call one function, `analyse_record` (section 12.2). They give the same input in the same form. Thus the same record gives the same result in the three places.

### 4.3 Rules

- **No Qt.** The package `flopshot.analysis` does not import Qt (`PySide6`, `shiboken6`, `pyqtgraph`), directly or through a different package. A test examines this (`tests/test_no_qt.py`, which examines each module out of `flopshot.ui`).
- **The raw data does not change.** The analysis opens the files of a record for reading only. It adds only its result files (`analysis.json`, `analysis_<n>.json`), as section 12 of the shot record format tells. It does not change `shot.json`, `labels.json`, `annotations.json`, the images, `radar.npy`, `detector.npy` or `link.txt`. No program writes a result into a `.partial` folder.
- **No truth in the analysis.** The analysis does not read `truth.json`. Only the benchmark reads it.
- **Same input, same result.** The analysis uses no random numbers and no clock time in its calculations. If a method needs random samples, it uses a fixed seed. The result contains the analysis version, the settings version, the detector name and the detector version (section 12 of the shot record format gives the fields). Thus the debug view and the benchmark can calculate the outputs of the steps again. The result file does not keep them.
- **SI units.** The data types use metres, seconds, metres per second, degrees and revolutions per minute (RPM), with the unit in the field name. Exception: the image coordinates are pixels, and the times of the controller are microseconds (`_us`), as in the shot record format. Only the OpenGolfSim output converts to miles per hour.
- **One value, one uncertainty.** Each value of the shot data has a standard uncertainty: one standard deviation (coverage factor k = 1), in the unit of the value. If section 12 of the shot record format stores a different coverage, the writer of the result converts it.
- **A failure is a result.** A step that cannot give a value gives the status `none` and a flag. It does not stop the analysis. Only an error in the code (an exception) stops the analysis of the record. `analyse_record` does not catch it. The caller catches it, writes it in the log and writes a result with `result` `"failed"` and the reason in `error` (shot record format, section 12).

## 5. Facts that make one frame difficult

Each camera gives one frame for each shot (shot record format, section 5.4). The frame contains one image of each object for each flash. These facts make the frame difficult. The synthetic sessions include them (vision plan, section 4.8).

1. **An object that does not move gets the light of each flash.** Each flash in the exposure lights the ball before the impact, the tee and the mat. Thus they are brighter than one image of a ball that moves. The ball before the impact gets the light of each flash before the impact only. If `k` flashes occur before the impact, the image of the ball before the impact is approximately `k` times as bright as one image of the ball that moves. It is frequently saturated. The associate step uses this fact (section 8.2).
2. **The club head can cover a part of a ball image after the impact. It does not cover the full image.** The club head follows the ball. In the flashes immediately after the impact, the club face can be on the line of sight to a part of the ball. The club head model of issue #166 (pull request #170, `flopshot.synth.objects.club`) gives these facts:
   - A full cover does not occur. It needs a toe of approximately 100 mm from the impact point, two times the toe of a real driver. The largest cover is approximately two thirds of the ball image: a driver at 0.5 m, in the middle of the contact, with camera A 0.20 m behind the ball (50 % to 67 % during the contact in the module text of `flopshot.synth.objects.club`; the largest value of one shot in the set `club-cover` is 71 %, below).
   - Only a camera behind the face plane sees a cover: more than approximately 40 mm behind the ball along the target line for a driver, 80 mm for a wedge (camera 0.07 m above the ball). With the placement of the camera geometry study (both cameras in front of the ball, study section 6.2) the cover is 5 % or less. In the set `club-cover` (camera A 0.20 m behind the ball) camera A sees a cover of up to 71 % at 0.5 m and camera B 6 % or less ([vision plan](vision-plan.md), section 4.8.1).
   - The cover depends on the time. It is largest during the contact (approximately 450 µs: the ball is on the face). It decreases to 0 approximately 0.5 ms to 1 ms after the separation.
   - A flash in the contact phase (from the impact to the separation) gives a ball image that is not on the line of the free flight: the ball moves 13.5 mm to 16 mm on the face during the contact (section 8.4).

   Thus a ball image after the impact can have a part of its outline hidden (`arc_deg` less than 360, section 7.2). It is not missing because of the club head, unless the detector refuses the partial arc (section 7.3, "Cases that fail"). The associate step and the quality flag `club_overlap` (section 10.1) use this fact.
3. **A result from one camera has no measured horizontal launch angle.** One camera measures the movement in its image plane well. It measures the depth only from the radius of the ball image, and this depth is not accurate (section 9.5). The horizontal launch angle depends on the depth (section 9.4). Thus a result from one camera gives the horizontal launch angle the status `estimated` or `none`, never `measured`.

Other facts:

- The legs and the shoes of the player can be in the frame. They are lit by each flash and they move slowly.
- The strobe is at one side. Thus the brightness changes across the ball. The edge of the ball on the side away from the strobe is dark. The circle fit uses edge points with a weight (section 7.3).
- A ball at 0.7 m gets approximately one half of the light of a ball at 0.5 m.
- Each flash has a width of 12 microseconds (firmware default). A ball at 60 m/s moves 0.72 mm during one flash: 1.9 pixels at 0.5 m and 1.4 pixels at 0.7 m. The ball image is a little longer in the direction of the movement. The centre of the image is the position at the centre of the flash. Thus the time of each image is the start of the flash plus half the flash width (section 8.2).
- A frame without a flash is dark. The cameras see only the light of the strobe (vision plan, section 4.1).
- A slow ball gives ball images that overlap. Two consecutive ball images touch below the speed 2 `R` / Δt: 28.4 m/s with 1500 µs between the flashes, 24.4 m/s with 1750 µs and 21.3 m/s with 2000 µs (camera geometry study, table `flash_plans` and section 7.4.4). The value of approximately 33 m/s of the capture app design (section 13) is for the ball finder of the capture checks on synthetic images, not for this formula. The study did not examine it (study section 15, D10). Vision 7 gives the method for chips. The first version gives the flag `few_ball_images` or `ball_not_found` for these shots, or uses the merged circles of detector 1.2.0 (section 7.3, step 10). Detector 1.5.0 fits the images of a chain together (section 7.3, step 12, issue #100) down to a step of 0.4 ball diameters.

### 5.1 Flashes necessary for each value

The firmware gives 1 to 16 flashes for each camera trigger (`flash_count`, default 3). The intervals can be equal (`flash_period_us`) or different (`flash_offsets_us`) ([controller link](controller-link.md), section 7.7). Each value needs flashes at a different time:

| Value | Flashes that it needs |
| --- | --- |
| Ball at rest and launch time (`launch_us`, section 8.4) | 1 flash or more before the impact |
| Club speed from the images (section 8.6) | 2 club images or more before the impact |
| Ball speed and the two launch angles (sections 8.4, 8.5) | 3 moving ball images after the impact (2 minimum), and 1 more that the club head can cover |
| Spin (section 8.7) | 2 moving ball images or more that the club head does not cover (3 preferred) |

This table gives the smallest count for each value: 5 or 6 flashes, 2 before the impact and 3 or 4 after the impact. With the default of 3 flashes, one shot gives either a club speed from the images or a fit of 3 ball images, not the two.

The count of the table does not give the accuracy of the horizontal launch angle at 0.7 m. The camera geometry study (task V2-T6, study sections 7.1 and 7.4) found that the targets of Vision 4 at 0.5 m to 0.7 m, with the decided arrangement (0.25 m, cameras turned toward each other) and `σ_c` = 0.25 px, need 7 or 8 flashes: 2 before the impact and 5 or 6 after it. The fast ball leaves the common view of the two cameras after 3 or 4 images at 0.5 m, and a short iron with a covered image keeps too few images with 4 flashes after the impact (study, table `tradeoff`).

**Flash budget (revision 3): 7 or 8 flashes for each shot, a maximum of 8.** The owner permits a maximum of 8 flashes, 1500 µs or more apart (decision of 10 December 2026, [critical path](../../docs/critical-path.md), section 12). [The safety document](../../docs/safety.md), section 2.4, gives the exposure calculation for the shot patterns of 7 or 8 flashes, 1500 µs or more apart. A pattern with more than 8 flashes, or with less than 1500 µs between two flashes, is not permitted in a recommendation, a default or a profile. The firmware default (firmware 0.6.1: 8 flashes, 1750 µs apart; before it: 3 flashes, 1500 µs apart) and the profile `default` (3 flashes, 1500 µs apart) obey this rule.

**Decision for the owner (open): 8 flashes or 7 flashes.** The study selects one pattern and gives one alternative (study section 7.4.6). The owner has not chosen. The profiles of the synthetic sets have the two patterns: `study` (8 flashes) and `study-7` (7 flashes) ([vision plan](vision-plan.md), section 4.8). The evidence:

| Item | 8 flashes: 2 + 6, 1750 µs (selected by the study) | 7 flashes: 2 + 5, 2000 µs (alternative) | Source |
| --- | --- | --- | --- |
| Smallest margin of the three targets, `σ_c` = 0.25 px, at 0.50, 0.55, 0.60, 0.65 and 0.70 m | 24 % (at 0.5 m) | 11 % (at 0.6 m) | Study 7.4.2, table `pattern_worst`, column `margin_pct` |
| Largest centre error at which all targets pass, at all five distances (the worst distance decides; a grid of 0.05 px, 1000 trials) | 0.35 px | 0.25 px | Table `pattern_candidates`, column `sigma_c_max_px` |
| Largest centre error at which all targets pass, at 0.5 m and 0.7 m only (the same grid) | 0.35 px | 0.30 px | Table `required_sigma_c`, column `sigma_c_max_px` |
| Centre spread of the reference estimator on rendered images at 0.5 m, against the limit of the row "all five distances" | 0.321 px (limit 0.35 px) | 0.256 px (limit 0.25 px; limit at 0.5 m and 0.7 m only: 0.30 px) | Study 9.4, table `pattern_rendered_centres`, column `spread_px` |
| Fewest images of a driver at 60 m/s in the common view, at 0.5 / 0.6 / 0.7 m | 3 / 4 / 4 of 6 | 2 / 3 / 3 of 5 | Table `pattern_worst`, column `images_in_view_fastest` |
| Spin limit (30 / Δt) | 17 143 RPM | 15 000 RPM | Study 7.4.4, table `pattern_candidates` |
| First flash before the impact (the lead of the trigger) | 3500 µs | 4000 µs | Study 7.4.3, table `pattern_candidates`, column `lead_us` |
| Sequence (first flash start to last flash end) and shortest camera exposure | 12 262 µs and 12 462 µs | 12 012 µs and 12 212 µs | Table `pattern_candidates`, columns `sequence_us`, `exposure_us` |
| Two consecutive images touch below | 24.4 m/s | 21.3 m/s | Table `pattern_candidates`, column `separate_above_mps` |
| Flashes for each shot (radiation; safety section 2.4 covers the two) | 8 | 7 | Safety section 2.4 |
| Light of the last flash (12 µs flashes) | 94 % of the first flash (worst case 93 %) | 95 % (worst case 94 %) | Study 7.3, table `pattern_candidates`, columns `last_flash_light`, `last_flash_light_worst` |
| Microphone with `mic_blank` 1 and `mic_blank_after_us` 1500 µs (the behaviour and the default of firmware 0.6.0) and `flash_width_us` 12; with the defaults of firmware 0.6.1 (`mic_blank` 0, `mic_blank_after_us` 0) the firmware does not ignore the microphone (controller link, section 9.5): the time after the planned start of each flash in which the firmware accepts an edge (all the flashes except the last) | 1713 µs to 1729 µs: 17 µs in each interval | 1713 µs to 1979 µs: 267 µs in each interval | [Controller link](controller-link.md), section 9.2 (the formula of the intervals and the example for 2000 µs) |
| The impact sound after the first flash (0.5 m to 0.7 m) | 3208 µs to 5541 µs | 3458 µs to 6041 µs | Study 7.4.3, table `pattern_candidates`, columns `sound_min_us`, `sound_max_us` |
| The analysis of Vision 4 (the milestone records, settings 0.5.2; the table "Evidence of the analysis" below) | Two-camera results 97 / 97 of 100 (0.5 m / 0.7 m): 3 slow wedges (17.6 m/s to 19.7 m/s) at each distance give no two-camera result. Reading (b) 33 / 93. The associate step: median 0.63 s / 0.88 s (CPU at load). Wrong pairs that the position step does not remove or mark: 0.09 % | Two-camera results 99 / 99: 1 slow wedge at each distance gives no two-camera result. Reading (b) 47 / 90. The associate step: median 0.41 s / 0.53 s (CPU at load). Wrong pairs that the position step does not remove or mark: 0.20 % | Issue #190, section 9.10 |

With `mic_blank` 1 and `mic_blank_after_us` 1500 µs (firmware 0.6.0 with its default), the microphone row is evidence against 8 flashes: the impact sound comes during the flashes (the row below it), and the firmware accepts its first edge only in an interval of 17 µs after each flash (267 µs with 7 flashes). Else `mic_us` is a later edge and possibly late (section 8.6). The setting `mic_blank_after_us` (0 µs to 20 000 µs; default 1500 µs in firmware 0.6.0 and 0 µs in firmware 0.6.1, first values) changes the intervals: a smaller value makes each open interval longer by the same time (controller link, section 9.2: with 7 flashes 2000 µs apart and 300 µs, the firmware accepts an edge from 513 µs to 1979 µs). With `mic_blank` 1 and `mic_blank_after_us` 0, the firmware ignores 232 µs of each 1750 µs with 8 flashes. The defaults of firmware 0.6.1 (`mic_blank` 0) do not ignore the microphone: the firmware accepts the first edge of the impact sound with each pattern, but if a flash disturbs the microphone, a false edge from a flash before the impact can become `mic_us` of a shot from the radar, and its hold-off of 20 ms then hides the edge of the impact (controller link, section 9.5). The controller link (sections 9.1, 9.2 and 9.5) tells to set `mic_blank` and `mic_blank_after_us` after a measurement of the false signals that a flash causes in the microphone trigger on the first board. That measurement does not exist.

**Evidence of the analysis for the choice of 7 or 8 flashes** (issue #190; the details and the method are in section 9.10, "The two flash patterns on the same records"). Rendered frames: 100 full swings for each cell (20 of each full-swing set), detector 1.2.0, settings 0.5.2. Times: CPU time of one process on the development PC while other processes kept it at 100 % load; without load the times are approximately 2.4 times smaller (the slowest input: 1.03 s to 1.11 s without load in pull request #187). The evidence of the detector on the images of the study is in section 9.13.

| Item | 8 flashes (`study`) | 7 flashes (`study-7`) |
| --- | --- | --- |
| Two-camera results of 100 shots, 0.5 m / 0.7 m | 97 / 97 | 99 / 99 |
| Slow wedges (below 20 m/s, 3 shots) with a two-camera result, at each distance | 0 of 3 | 2 of 3 |
| Reading (a): two-camera result, all three values inside the limits, 0.5 m / 0.7 m | 97 / 97 | 98 / 99 |
| Reading (b): (a) and all three values `measured`, 0.5 m / 0.7 m (milestone 95) | 33 / 93 | 47 / 90 |
| A `measured` value outside its limit | 0 of 200 | 0 of 200 |
| Associate step, CPU time at load: median / largest, 0.5 m and 0.7 m | 0.63 s / 1.72 s and 0.88 s / 1.63 s | 0.41 s / 1.06 s and 0.53 s / 0.98 s |
| Associate step, the slowest input (9 candidates on the path, section 8.2 step 3), CPU time at load | 2.45 s to 2.89 s | 2.14 s to 2.72 s |
| Shots with `search-limit` with the limits of settings 0.5.1 (400 nodes, 300 lines), 0.5 m / 0.7 m | 27 / 45 | 0 / 0 |
| Ball images that the edge cuts (all shots, 0.5 m and 0.7 m): positions; marked `radius_contradiction`; largest error of a position not marked | 34; 6 (cut 68 % to 78 %); 0.16 mm | 37; 3 (cut 59 % to 68 %); 0.21 mm |
| The same since detector 1.6.0 (issue #241, section 7.3 step 6b): a centre up to a cut of 70 %, no observation above it | no marked position (section 9.10) | no marked position |
| Wrong pairs that the position step does not remove or mark (1000 shots, truth circles with 0.25 px of noise, 0.5 m to 0.7 m) | 7 of 7842 (0.09 %) | 13 of 6564 (0.20 %) |

The analysis does not decide the choice. At 0.5 m reading (b) is far from the milestone with each pattern. The direct cause is the flag `rival` of the associate step (the count of the flashes at rest is a range, section 8.2), and its count depends on the pattern: 61 shots with `rival` only with 8 flashes, 48 with 7 flashes (section 9.10). The wrong pairs are measured in the position step alone: a pair that escapes is 0.3 mm to 7.9 mm off and not marked; no measurement follows such a pair through the fit and the quality step.

The decision sets the firmware settings (`flash_count`, `flash_period_us`), the lead of the trigger (Vision 6, task V6-T2) and the profile that the benchmark uses for the milestone of Vision 4. The owner must also accept the exposure calculation of safety section 2.4 for the pattern. On 12 December 2026 the owner decided to test the pattern of 8 flashes, 1750 µs apart, first: it is the default of firmware 0.6.1 (controller link, section 9.5). The choice of 8 or 7 flashes stays open.

The first flash must come 2 × Δt or more before the impact: 3500 µs with 8 flashes 1750 µs apart, 4000 µs with 7 flashes 2000 µs apart. Thus the club detection of the radar must come before the impact by the camera delay, plus `flash_delay_us`, plus 2 × Δt. The number of flashes before the impact is not a firmware setting: it comes from the time of the trigger (study section 7.4.6).

This is a requirement for Vision 6 (task V6-T2) and for Vision 7 (task V7-T1, issue #42).

**CAUTION: MORE FLASHES FOR EACH SHOT GIVE MORE INFRARED RADIATION. [THE SAFETY DOCUMENT](../../docs/safety.md), SECTION 2.4, GIVES THE EXPOSURE CALCULATION FOR 7 OR 8 FLASHES, 1500 µs OR MORE APART. A PATTERN WITH MORE THAN 8 FLASHES, OR WITH LESS THAN 1500 µs BETWEEN TWO FLASHES, NEEDS THE CALCULATION AGAIN ([CONTROLLER LINK](controller-link.md), SECTION 7.7).**

## 6. Common data types

### 6.1 Conventions

- Each data type is a Python data class with `frozen=True` and `slots=True`, as in `flopshot.storage.model`.
- `Vec3` is a NumPy array of shape (3,), type `float64`. `Mat3` is a NumPy array of shape (3, 3), type `float64`.
- A covariance has the square of the unit of its vector, for example m² for a position. The name ends in `_cov`.
- A camera is `"a"` or `"b"`. A frame is the index of the camera trigger in the shot, from 0, as in the file name `cam_a_0.png` (shot record format, section 5.4).
- The image coordinates are pixels: `x` to the right, `y` down, (0, 0) at the centre of the top-left pixel. [The coordinate frames document](vision-frames.md) gives them.
- A position or a vector has the frame in its field name, for example `p_unit_m` (a position in the unit frame, in metres) or `v_target_mps` (a velocity in the target frame, in metres per second).
- A time of the controller is a number of microseconds of the controller clock, with the suffix `_us`, as in the shot record format. The analysis uses decimal values (`float`) for these times, because the time of an image is the centre of a flash. In a calculation, the analysis changes a time difference to seconds.

### 6.2 Constants

| Name | Value | Source |
| --- | --- | --- |
| `BALL_RADIUS_M` | 0.021335 m (diameter 42.67 mm) | Rules of golf, interface note |
| `FOCAL_NOMINAL_PX` | 1333.3 pixels (4 mm lens, 3 micrometre pixels) | Interface note. The camera calibration gives the real value. First measurement of the two cameras of the owner (12 December 2026, with the 850 nm filters and the focus set, issue #75 and issue #219): 1372.5 and 1371.6 pixels, the image centre 50 to 64 pixels from the centre of the sensor in x, and a distortion of 73 to 138 pixels at the corners of the image. In room light without the filters, before the focus was set: 1369 and 1375 pixels. |
| `IMAGE_WIDTH_PX`, `IMAGE_HEIGHT_PX` | 1280, 800 | Interface note |
| `GRAVITY_MPS2` | 9.81 m/s² | - |
| `BALL_RADIUS_PX` at 0.5 m, 0.6 m and 0.7 m | Approximately 57, 47 and 41 pixels | `FOCAL_NOMINAL_PX` × `BALL_RADIUS_M` / distance |
| Range of the distance | 0.5 m to 0.7 m (owner decision, 8 December 2026) | Section 9.9 |
| View of one camera at 0.5 m and at 0.7 m | Approximately 0.48 m × 0.30 m and 0.67 m × 0.42 m | Image size × distance / `FOCAL_NOMINAL_PX` |

### 6.3 Flash

The analysis gets the flash times from the record. One camera trigger gives the same flashes to the two cameras.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `frame` | int | - | The frame (camera trigger) of the flash |
| `flash` | int | - | The flash number: the index of the flash in `flash_us` of the frame in the shot record, from 0. `annotations.json` uses the same number (shot record format, section 5.9). |
| `start_us` | int | µs | The start of the flash, from `flash_us` (shot record format, section 5.4) |
| `t_us` | float | µs | The time of the images of this flash: `start_us` + `width_us` / 2 |
| `width_us` | int | µs | The flash width, from `controller_record.flash.width_us`. If the record has no controller record, from `settings.controller` (`flash_width_us`). |

Rules:

- The analysis uses `flash_us` of the frame of camera A. If the frame of camera A is missing, it uses camera B. If the two lists are not equal, the analysis uses the list of the controller record (`frame_flash_us`, or `flash_us` for one frame), and writes a warning in the log.
- The first value of `flash_us` comes from an interrupt and can be late by some microseconds. The intervals are exact to 0.1 µs (controller link). Thus this error moves all the times of a shot by the same value. It does not change a speed.
- If `flash_us` is empty, the frame has no flash. The analysis gives the flag `ball_not_found`.
- The intervals between the flashes can be different (`flash_offsets_us`, section 5.1). The analysis uses the times of `flash_us`. It does not assume equal intervals.

### 6.4 Analysis input

The three places of section 4.2 give the same input type.

| Field | Type | Meaning |
| --- | --- | --- |
| `record` | `ShotRecord` | The record (`flopshot.storage.model`), with the images loaded |
| `record_dir` | `Path` or `None` | The record folder. `None` for a live record that the storage writer did not complete yet. The analysis does not read from it then. |
| `labels` | `Labels` | The labels of the record (`labels.json`). The analysis uses `ball` (the ball type, for the spin) and `club`. |
| `camera_calibration` | `CameraCalibration` or `None` | Section 6.5 |
| `session_calibration` | `SessionCalibration` or `None` | Section 6.6 |
| `movement` | `MovementStatus` | Section 6.7 |
| `radar` | `RadarValues` or `None` | The club speed and the ball speed from the side radar (task V6-T3), section 8.6 |
| `sound_delay_us` | float or `None` | The sound delay from the ball to the microphone (capture app design, section 13) |
| `tee_zones` | dict of camera to `Circle`, or empty | The tee zones of the tee watcher (`settings.tee_watch.zones` of the session), if the session has them. Only a hint. |
| `settings` | `AnalysisSettings` | The thresholds of the analysis (first values). The settings have a version. The analysis result records it. |

`Circle` has the fields `x`, `y` and `r`, in pixels.

### 6.5 Camera calibration (values that the analysis uses)

Task V3-T2 gives the file and its identifier. The analysis needs these values:

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `calibration_id` | text | - | The identifier of the camera calibration |
| `cameras` | dict of camera to `CameraModel` | - | The lens data of camera A and camera B |
| `R_unit_cam_b` | `Mat3` | - | The rotation of camera B in the unit frame: `p_unit = R_unit_cam_b @ p_cam_b + t_unit_cam_b` ([coordinate frames](vision-frames.md), section 5.2) |
| `t_unit_cam_b` | `Vec3` | m | The optical centre of camera B in the unit frame. Its length is the baseline `b`. |
| `rms_px` | dict of camera to float | px | The reprojection error of the camera calibration |

`CameraModel`:

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `fx_px`, `fy_px` | float | px | Focal length. Nominal 1333.3 px. |
| `cx_px`, `cy_px` | float | px | Principal point. Nominal 639.5 px, 399.5 px (the centre of the image). |
| `dist` | tuple of 5 floats | - | Lens distortion, in the order of OpenCV: k1, k2, p1, p2, k3 |
| `width_px`, `height_px` | int | px | The image size of the calibration. The analysis does not use the calibration for a frame of a different size. |

The unit frame is camera frame A. Thus the analysis gives all positions in camera frame A.

The nominal values are the values of the design. The analysis does not use them for a shot without a camera calibration: it then uses the default lens of section 11.4 (the measured lens of one unit).

### 6.6 Session calibration (values that the analysis uses)

Tasks V3-T5 and V3-T10 give the record of the session calibration. Task V3-T4 (the fixture solver) calculates these values. [The calibration fixture specification](calibration-fixture-spec.md) gives the full table of the result of the fixture solver, with the same names. The definitions of the aim, the level and the distance are in [the coordinate frames document](vision-frames.md).

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `session_calibration_id` | text | - | The identifier |
| `calibration_id` | text | - | The camera calibration that the fixture solver used |
| `fixture_id` | text | - | The fixture definition ([calibration fixture specification](calibration-fixture-spec.md)) |
| `created_utc` | time | - | When the app made the session calibration |
| `status` | text | - | `"ok"`, `"warning"` or `"fail"` |
| `reasons` | list of text | - | The reasons of a warning or a fail ([calibration fixture specification](calibration-fixture-spec.md)), for example `scale_corrected` |
| `R_unit_fixture` | `Mat3` | - | The rotation of the fixture frame in the unit frame ([coordinate frames](vision-frames.md), section 6.2). Column 1 is the aim. Column 3 is the level. In the file it is a list of 3 rows. |
| `t_unit_fixture` | `Vec3` | m | The reference point of the fixture in the unit frame |
| `t_unit_cam_b` | `Vec3` | m | The position of camera B in the unit frame that the analysis must use with this session calibration. It includes a scale correction of the fixture solver, if the solver made one. |
| `distance_m` | float | m | `‖t_unit_fixture‖`: the distance from the origin of the unit frame to the reference point. Permitted: 0.5 m to 0.7 m. |
| `aim_sigma_deg`, `level_sigma_deg` | float | deg | The standard uncertainty of the aim and of the level, from the fit of the fixture solver |
| `pointing_sigma_deg` | float | deg | The estimated error of the user who points the fixture (first value 0.4 degrees). It is an offset that is the same for all the shots of the session. |
| `level_reference` | text or `None` | - | `"mat"` (the default: the level is the plane of the mat), `"spirit_level_adjusted"` (the user made the mat level with the spirit level of the fixture), or `None` if not known |
| `scale_error_ratio` | float | - | (Distances from the two cameras) / (measured distances) − 1. For example 0.004 is 0.4 %. |
| `scale_error_ratio_sigma` | float or `None` | - | The standard uncertainty of `scale_error_ratio` ([calibration fixture specification](calibration-fixture-spec.md), section 14.5). The fit adds it to the uncertainty of the ball speed of stereo positions (section 8.4). `None`: not known. The analysis does not use 0 for it: the ball speed then gets the best status `estimated`. Added by the review of task V4-T4. The synthetic calibration provider gives 0 (its scale is exact). |

Rules:

- The fixture frame +X axis is the sight line of the fixture. The tool that makes the fixture definition applies `aim_offset_deg` one time. No later step turns the aim: not the fixture solver, not the analysis. Thus the aim is relative to the sight line of the fixture.
- [The calibration fixture specification](calibration-fixture-spec.md) gives the limits of the aim, the level and the distance, and the rule for `"warning"` and `"fail"`. The analysis uses a session calibration with the status `"ok"` or `"warning"`. It never uses a session calibration with the status `"fail"`.
- **State "session calibration", presence check and ball gate** (owner decision of 14 December 2026, issue #247; [calibration fixture specification](calibration-fixture-spec.md), section 14.6). A new session starts idle and does not lock the ball gate by default. No ball-count guard runs outside this state. When the user starts this state (by session calibration or `"Lock ball gate (fixture on mat)"`) while the fixture is on the mat, the ball gate stays closed until `fixture_solver.fixture_presence` gives `"absent"` (or the user confirms `"Leave calibration state"`). The check uses the last 10 lit watch frames of both cameras within 2 seconds, ordered by time, from frames captured while the state is active. It searches the full image (with `find_regions`, circle search in `merged` regions, and sphere validation). It gives `"absent"` only if every frame has one or fewer ball-like objects anywhere in the image and, with a valid non-failed session calibration result of this state, no ball-like object is within `2 * r` of a non-tee fixture ball (`B2`, `B3`, `B4`; the tee ball is excluded). When `fixture_presence` gives `"absent"`, the state ends and the tee watcher evaluates its gate decision on the current tee status (opening on that check or on the next watch frames or ticks when a golf ball is still on the tee).

### 6.7 Movement status

Tasks V3-T6 and V3-T7 give the movement check and the flag in each record. The analysis needs one value for each record:

| Field | Type | Meaning |
| --- | --- | --- |
| `movement` | text | `"not_moved"`: the check found no turn and no tilt after the session calibration. `"moved"`: the check found a turn or a tilt. `"not_known"`: the frames did not show a background. `"not_run"`: no check was done for this record. |
| `session_calibration_id` | text or `None` | The session calibration that the check used as its reference |

### 6.8 Movement check method

Task V3-T6 (issue #80), `flopshot.calibration.movement`. The check compares the background of a frame with light (a watch frame or the first frame of a shot) with the reference frames of the session calibration.

**Orientation of the images.** The camera layer turns each frame of a camera with `rotation` 180 directly after the capture ([shot record format](shot-record-format.md), section 5.4). Thus the stored frames, the reference frames and the calibrations use the turned image. For a camera that is mounted upside down and has the correct `rotation`, the scene is upright in these images. The fixture solver refuses a camera that is not upright (`not_upright`, [coordinate frames](vision-frames.md), section 12).

**The reference.** With the reference frames, the session calibration keeps for each camera its `rotation` and the image size (`reference_geometry`: `rotation`, `width_px`, `height_px`). The check compares them with the current frames:

| Difference | Result | Reason |
| --- | --- | --- |
| The rotation of a camera is different (a missing rotation is 0; a value other than 0 or 180 is a difference) | `"not_known"`, never `"moved"` | `rotation_mismatch_<camera>` |
| The size of the reference image, its recorded size or the size of the current image are different | `"not_known"` | `size_mismatch_<camera>` |
| The camera calibration has another image size than the frames (no geometric region) | that camera is not compared | `calibration_size_mismatch_<camera>` |

**The region of the background.** The mat and the floor near the unit are not background: they can move without a movement of the unit ([vision plan](vision-plan.md), section 4.5).

- With the camera calibration and the session calibration: a pixel is background if its line of sight does not meet the floor (the plane of the mat, fixture Z = 0) at a horizontal distance of 1.5 m or less (`FLOOR_EXCLUDE_RADIUS_M`, first value, not measured in a real room) from the reference point of the fixture. The region is calculated on a grid of 4 px. This region follows the orientation of the image: it is correct for an upright image, a turned image or a tilted camera.
- Without these calibrations (a caller that does not give them): the upper 0.59 of the image height (`FALLBACK_BACKGROUND_FRACTION`). This is correct only for an image with the scene upright, which the paragraph "Orientation of the images" gives for a correct `rotation`. In the synthetic arrangement (cameras 0.10 m above the mat, 0.6 m from the tee) the far edge of a mat of 1 m starts at 0.61 of the image height. The app gives the calibrations; the fixed part is a fallback only.

**The shift of the patches.** In each camera: patches of 64 px of the high-pass image in the region, not near a bright (foreground) object, with texture. Each patch is matched in the current frame (search ± 80 px, correlation 0.45 or more). A patch gives a shift along an axis only if the peak of the correlation is unique along that axis: each value 4 px or more from the peak, on the same line, is lower by 0.05 or more. (A patch with one straight edge, for example the top of a wall, matches equally well along the edge; without this rule the noise gave shifts of up to 4 px with no movement.)

**The decision of one camera** (`_camera_decision`; the reason is in `MovementCheckResult.reasons`):

| Condition | Camera result | Reason |
| --- | --- | --- |
| No complete patch in the region (all foreground or floor) | not known | `no_background_region_<camera>` |
| Fewer than 4 textured patches | not known | `no_texture_<camera>` |
| Fewer than 3 matched patches | not known | `few_matched_patches_<camera>` |
| The median shift (of the axes with 2 or more unique values) is 4 px or more, and of the patches that can tell this shift from no shift, 60 % or more agree with it (± 2 px) and 20 % or less show no shift | moved | - |
| The median shift is 4 px or more, but the patches do not agree as above | not known | `inconsistent_shift_<camera>` |
| The median shift is less than 4 px, and an axis has fewer than 2 patches with a unique shift | not known (it cannot confirm no movement along that axis) | `no_unique_shift_<axes>_<camera>` |
| Else | not moved | - |

A movement of the unit shifts all the background of a camera by approximately the same amount (a turn or a tilt of 0.5 degrees: 12 px in each patch). An object that covers a part of the background (a leg of the player that is darker than the foreground threshold) can give a group of patches with one wrong shift: the rule of agreement makes this "not known", never "moved".

**The result.** "moved" if a camera is moved and no camera clearly shows no shift; a camera with "not moved" and a shift of less than 2 px (half of the threshold) contradicts a moved camera: then the result is "not known" (reason `cameras_disagree`), because a movement of the unit moves both cameras. A camera that is "not known" does not block a movement of the other camera. Else "not moved" if a camera is not moved, else "not known".

**The second review of pull request #202 (R2-N1).** At 0.5 m with the legs of a player 0.55 m to 1.2 m from the target line and -0.5 m to +0.4 m along it (the probes of the reviewer, 363 checks: 147 + 108 at 0.5 m and 108 at 0.7 m; upright with the geometric and the fixed region, turned with the geometric region): before the rules of agreement 24 false "moved" (shifts 4 px to 80 px), after them 0: "not moved" 355, "not known" 8. The rule of agreement in one camera removes 16 of the 24; the other 8 are "not known" with `cameras_disagree` (one camera sees a wrong shift, the other camera sees no shift). The real movements of the same probes (90 checks at 0.5 m and 90 at 0.7 m) gave the same results before and after: 69 and 68 "moved".

**Sensitivity** (synthetic, measured after the correction; 0.5 m and 0.7 m, upright and turned): a turn is found from 0.15 degrees (0.1 degrees: 2 px to 3 px, not found), a tilt from 0.20 degrees (0.15 degrees: 3 px, not found), a shift of the unit across the line of sight from 10 mm, along the line of sight (depth) from 20 mm, vertical from 10 mm. 5 mm of shift is not found.

**Margin against noise.** The synthetic background is dark (a wall of albedo 0.35 at 2.5 m in strobe light: grey values of approximately 15). Gaussian noise of 0.5 grey value added to the reference and to the current frames changes no result; 0.75 or 1 grey value makes each case "not known" (moved and not moved; the correlation of the patches falls below 0.45). The same is true before the correction. Thus the check works only with a background that is much brighter or has more contrast than this synthetic room, or with less sensor noise. The values for a real room (the brightness of the background, the noise, `FLOOR_EXCLUDE_RADIUS_M`, the thresholds) are open: task V12-T5 measures them with real images (vision plan, section 7).

**Synthetic results** (`tests/test_calibration_movement.py`, 0.6 m, upright and turned by 180 degrees, geometric and fixed region): no movement with 5 noise seeds, a player at 0.55 m and at 0.40 m, the mat edge moved 5 cm: `"not_moved"`, shift 0 px. Turn 0.2, 0.3, 0.5 degrees: shift 5, 7, 12 px; tilt 0.3, 0.5 degrees: 7, 12 px: `"moved"`. All-zero frames, a missing camera, another size: `"not_known"`, no exception.

## 7. Detector interface

### 7.1 Interface

The detector has one interface: one frame goes in, a list of ball observations and club observations comes out (vision plan, section 4.6).

```python
class Detector(Protocol):
    name: str      # for example "classic"
    version: str   # for example "1.0.0"; the analysis result records name and version

    def detect(self, image: np.ndarray, context: DetectContext) -> FrameDetections: ...
```

- `image` is a NumPy array of shape (height, width), type `uint8`, grey levels 0 to 255, as the camera sent it. A JPEG frame is decoded first. The detector does not change the array.
- The detector uses only the image and the context. It does not read files, it does not know the flash of an image, and it keeps no data from one call to the next call. Exception: a trained detector loads its model one time.
- The detector does not raise an exception for a bad image. It gives an empty list and a status.

`DetectContext`:

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `camera` | text | - | `"a"` or `"b"` |
| `frame` | int | - | The frame index |
| `flash_count` | int | - | The number of flashes in the exposure of this frame |
| `ball_r_min_px`, `ball_r_max_px` | float | px | The range of the radius of a ball image (section 11.2) |
| `tee_zone` | `Circle` or `None` | px | The tee zone of this camera, if known. A hint only. |
| `camera_model` | `CameraModel` or `None` | - | The lens of this camera from the camera calibration (section 6.5), if known. Without a camera calibration that applies, the pipeline gives the default lens of section 11.4 (the radius range `ball_r_min_px` to `ball_r_max_px` then uses the focal length of the default lens). `None` (a caller that is not the pipeline): the nominal lens of section 6.5. The first detector uses it for the image of the ball (section 7.3, step 6a). |

### 7.2 Output types

`BallObservation`: one image of a ball in one frame. The ball circle of `annotations.json` uses the same geometry: `x`, `y`, `r` and `confidence` (shot record format, section 5.9).

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `camera` | text | - | `"a"` or `"b"` |
| `frame` | int | - | The frame index |
| `x`, `y` | float | px | The centre of the circle, in image coordinates |
| `r` | float | px | The radius of the circle |
| `confidence` | float | 0 to 1 | The confidence of the detector that this is one image of a ball |
| `centre_sigma_px` | float | px | The standard uncertainty of `x` and of `y` (section 7.3, step 7: from the fit, and the model error or the bias of the edge) |
| `r_sigma_px` | float | px | The standard uncertainty of `r` |
| `brightness` | float | grey level | The mean grey level inside the circle |
| `saturated_fraction` | float | 0 to 1 | The part of the pixels inside the circle with the level 255 |
| `arc_deg` | float | deg | The angle of the edge that the circle fit used. 360 for a full edge. Less for a ball that the club covers or that is at the edge of the image. |
| `merged` | bool | - | `true` if the region is larger than one ball image and can contain two ball images that overlap |
| `refined` | bool | - | `true` if the circle comes from the shading refinement (section 7.3, step 6a). `false`: the circle of the edge fit only; its uncertainty then contains the bias of the side light (section 7.3, step 7). Default `false` (a detector without a refinement). Added by the review of task V4-T1. |

The benchmark (`flopshot.benchmark.interface`) has its own minimal `BallObservation` with the fields that it reads (`camera`, `frame`, `x`, `y`, `r`, `centre_sigma_px`, `r_sigma_px`, `confidence`). It reads the observations of the analysis by these names only, thus it needs no `refined` field.

`ClubObservation`: one image of the club head in one frame.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `camera`, `frame` | text, int | - | As above |
| `x`, `y` | float | px | The club point: the centre of the region of the club head, without the shaft |
| `box_x_min`, `box_y_min`, `box_x_max`, `box_y_max` | float | px | The box that contains the club head |
| `confidence` | float | 0 to 1 | The confidence of the detector |

Box convention: the box contains the outer edges of its pixels. A box from the pixel indices `i_min` to `i_max` (columns) has `box_x_min` = `i_min` − 0.5 and `box_x_max` = `i_max` + 0.5. The rows give `box_y_min` and `box_y_max` in the same way. An export to a format with the origin at the corner of the top-left pixel adds 0.5 to each coordinate. `annotations.json` uses the same field names and the same convention.

`FrameDetections`: the result of one call.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `camera`, `frame` | text, int | - | As above |
| `status` | text | - | `"ok"`, `"no_image"` (the frame is missing or has an error) or `"dark"` (no region above the threshold) |
| `balls` | tuple of `BallObservation` | - | All the ball images that the detector found, in no specified sequence |
| `clubs` | tuple of `ClubObservation` | - | All the club head images |
| `background_level` | float | grey level | The background level that the detector used |
| `detector`, `detector_version` | text | - | The name and the version of the detector |

### 7.3 First detector (task V4-T1)

The first detector uses classical image processing. It uses the method of the ball finder of the capture checks (`flopshot.core.ballfind`) as its first stage. It adds a sub-pixel circle fit and a shading refinement. All thresholds are first values.

Three stages are public functions, because the fixture solver uses them for its own fit of the sphere outline ([calibration fixture specification](calibration-fixture-spec.md)):

- `find_regions(image, context)`: steps 1 to 3a. It gives the regions with their area, box and centre. `split_large=False` gives steps 1 to 3 only (detector version 1.1.0).
- `fit_circle(points, weights)`: step 5. It takes the edge points and their weights from the caller and gives the circle, the residuals and the uncertainty. The detector gives it the points of step 4 (`edge_points`). The fixture solver gives it its own points.
- `refine_circle(image, x, y, r, use=..., background=..., camera_model=...)`: step 6a.

The ball finder of the capture checks (`flopshot.core.ballfind`) and the tee watcher (`flopshot.teewatch.finder`) use the background and threshold functions of step 1 and 2 (`flopshot.analysis.detect.regions`: `background_level`, `bright_threshold`, `moment_ratio`), with their own values. The ball finder keeps its 5 px box blur before the threshold; the detector does not blur, because a blur moves the edge of a ball that is lit from one side.

1. Background: the median of a sub-sampled image (each 8th pixel and row).
2. Threshold: background + 40 grey levels, not below 30 (as `ballfind`). Close small holes (a morphological close of 3 px). A dark mark on a marked ball must not cut the region into pieces (vision plan, section 7).
3. Regions: connected components. Keep a region if its area is between π × (0.6 × `ball_r_min_px`)² and 4 × π × `ball_r_max_px`². A region that is larger than 1.6 × π × `ball_r_max_px`², or that is not round (second moments: smaller / larger axis less than 0.6), can be a club head or two ball images that overlap (`merged`).

   3a. A region that is larger than the area limit (added by version 1.2.0). With the study profile at 0.5 m, the mat near the tee is 50 to 160 grey levels, above the threshold of step 2. Thus the ball at rest, the tee and the mat were one region of approximately 200 000 px (the limit is approximately 69 000 px), and version 1.1.0 did not find the ball at rest in either camera. Step 3a: the local background of the region is the grey level opening of the image with a square of 2.5 × `ball_r_max_px` on each side (the minimum over the square, then the maximum). The opening removes each bright object that does not contain the square (a ball image) and keeps a large bright area, also with a slope of its grey level (the mat). The pixels of the region that are 40 grey levels or more above the local background, closed as in step 2, give pieces. A piece in the area limits is a region (`piece` true). The other pixels of the region (the mat) become background: the background plane of step 6a models them. A piece out of the area limits keeps the label of the large region, thus step 6a does not use its pixels. A piece is never a club head (step 9). Regions in the area limits do not change. A geometric cut at the narrow parts of the region (the tee) was tried first; it does not work, because the mat touches the lower edge of the ball, not only the tee.
4. Edge points: from the centre of the region, 64 radial lines. On each line, the image is sampled (bicubic, 0.25 px steps) from 0.4 to 1.6 times the radius of the region. Find the maximum of the falling gradient with a parabola through three samples (sub-pixel). Keep the point if the gradient is more than 0.1 × the contrast of the region (its 95th percentile less the background), not below 4 and not above 10 grey levels for each pixel. (The first version used 10 for all regions; a dim ball, peak approximately 50 grey levels, then had too few points on its dark side.)
   **Version 1.7.0 (issue #295): a dark mark.** On a line that crosses a dark mark (a dot of the marking pattern), the near edge of the mark can be the maximum of the falling gradient. Such a maximum is not used. A candidate is a local maximum of the falling gradient above the threshold. Its drop: the highest grey level in 0.25 × `r` before it, minus the lowest grey level in 0.5 × `r` after it. Its rise: the highest grey level after that lowest one, in the same 0.5 × `r`, minus the lowest one. The candidate is the near edge of a mark if its rise is more than 0.5 × its drop (the grey level comes back on the far side of the mark) and its lowest sample is a pixel of the region or of a hole in the region (`filled_region`: the pixels of other labels that are not connected to the edge of the square around the region; a gap to another bright object is not a mark). If the maximum of a line is the near edge of a mark, the edge of the line is the outermost candidate that is not; if there is none, the maximum stays (step 5a or the outlier step of step 5 then removes it). A limit: for a mark less than 0.5 × `r` from the outline the window reaches the background outside the ball, which is usually darker than the mark; then the mark is not found here, and step 5a removes its point. A line whose maximum is not a mark keeps the point of version 1.6.1. `edge_points(..., inside=None)` (the default, which the fixture solver uses) gives the points of version 1.6.1 bit for bit; the detector gives `inside`, the region with its holes.
5. Circle fit: an algebraic fit (Taubin) gives the first circle. Then a geometric least-squares fit (Gauss-Newton, 10 iterations maximum) with a robust weight (Huber, 1 px) and a weight from the gradient of each edge point. Thus the dark side of the ball away from the strobe gets less weight, but it stays in the fit. Then the points with a residual of more than max(2 px, 4 × 1.4826 × the median absolute residual) are removed (the edge of a tee, of the seat of a fixture ball or of a club) and the fit is done again one time.
   5a. Points inside the circle (version 1.7.0, issue #295). While the RMS of the residuals is more than 0.06 × `r` and more than 2 px, the fit is done again without the points that are more than max(2 px, 0.04 × `r`) inside the circle, at most 3 times, and only if 16 or more points remain. These points are the edges of marks that step 4 kept (a mark on the dark side of the ball, where the outline is below the threshold of the gradient). A point outside the circle (a tee, a club) stays for the outlier step of step 5. If this fit raises an error, the circle of step 5 stays. The RMS of a plain ball lit from the side is usually 0.02 × `r` to 0.04 × `r` (1 px to 2 px), below the limit. But step 5a also changes some plain regions: on the plain frames of the core set, 19 of 282 circles, all in the club scenes; and the saturated ball at rest of camera B of the profile `study-7` at 0.5 m with the bright mat below it (record 2 of the benchmark session `full-irons`, `study-7`, 0.5 m: RMS 3.4 px, step 5a 51 → 36 points, RMS 0.56 px; review of pull request #297, finding F1). Thus step 6 refines the circle of step 5 when the refinement of the circle of step 5a is refused, and step 6a never gives a circle of step 5a without a refinement. The limit of 2 px is for a small ball image (the frames of the size `ci` of section 12.5.2): without it, step 5a moved the plain balls of the sets with glare and round objects and the test of the confidence of section 8.8 (`test_analysis_quality_difficult.py`) failed.
6. Accept a circle for step 6a if: `r` is in the range of the context, 16 or more edge points remain, `arc_deg` is 120 degrees or more, and the RMS of the residuals is 0.15 × `r` or less. `arc_deg`: 360 degrees less the gaps between the angles of the remaining edge points, each gap less the median gap. The RMS limit is loose because the edge points are not on a circle for a ball lit from the side (RMS 1 px to 2 px with toed cameras) or for a marked ball (detector 1.6.1 and before: the marks gave edge points inside the ball, RMS 3 px to 11 px, and the gate refused most circles of a black dot pattern; version 1.7.0 removes most of these points in steps 4 and 5a); step 6a then decides. Version 1.7.0: the circle of step 5a is the first circle for step 6a, and the circle of step 5 (if it passes the gate) is the other circle: step 6a refines it if the refinement of the first circle is not used. If the circle of step 5a does not pass, the circle of step 5 alone (a cut ball image can lose the arc in step 5a). The strict limit, an RMS of 1.0 px or less, applies to the RMS of the circle of step 5 (before step 5a), for the circle that the detector gives without step 6a. Step 5a runs only above an RMS of 2 px, thus a circle that step 5a changed is never given without a refinement. **The fault of the first version of 1.7.0** (review of pull request #297, finding F1): it gave the circle of step 5a without a refinement if the RMS of that circle was 1.0 px or less. Step 5a had removed the points that gave the large RMS, thus a circle that failed the strict limit in 1.6.1 passed it, and the detector did not search the region again in step 10. The saturated ball at rest above: the refinements from the circles of step 5a and of step 5 were refused (fit ratio 4.72 and 3.78), and the detector gave the circle of step 5a, 1.63 px wrong with an uncertainty of 1.13 px; detector 1.6.1 and the corrected 1.7.0 find the ball in step 10, refined, 0.12 px (test `test_the_saturated_plain_ball_at_rest_keeps_its_refined_circle`). Two other corrections were measured: the strict limit on the RMS of step 5 without the refinement of the circle of step 5 lost 13 saturated balls at rest of a marked ball that 1.6.1 found (the saturated frames of the list of measurements below; the selected correction loses 2); the refinement of the circle of step 5 first and of step 5a second made the black `a1` ball worse (0.5 m, the 8 random orientations: median centre error 0.066 px → 0.080 px, largest radius error 0.100 px → 0.235 px). The selected order (step 5a, then step 5) gives the same circles as the first version on all the frames of the fragment run.

   6a. Shading refinement (added by task V4-T1). The strobe lights the ball from one side. The maximum of the gradient is then inside the true outline, more on the dark side: on synthetic frames the circle of step 5 is 0.6 px to 1.5 px too small and its centre is 0.5 px to 2.5 px toward the strobe (the same as the [camera geometry study](camera-geometry-study.md), section 9.1). That is more than the design value. Thus a least-squares fit (Levenberg-Marquardt, Huber 10 grey levels, with analytic derivatives of the light and of the sphere geometry since detector 1.6.1, issue #253) of a model image to the pixels of the ball follows: a sphere through the lens of the camera (`context.camera_model`, with its distortion), Lambert light from a point source (3 parameters), a brightness, a background plane (a level and two slopes: the mat below the ball is lit by the strobe; with a constant background the centre was 0.02 px to 0.06 px too low), the pixels near the outline as the mean of 4 × 4 samples, the model limited to 255. The pixels of other regions and the outer part of the sectors of the removed edge points are not used. Version 1.7.0 (issue #295): the dark pixels of marks are not used (`mark_pixels`). A pixel inside `r` − 1 px is dark if it is below the grey level close of the image (an ellipse of 0.45 × `r`, which fills a mark) by more than 0.5 × (close − background), where the close is more than 10 grey levels above the background; the dark pixels are grown by 1 px (the blur of the edge of a mark). They are removed only if they are 0.03 × π`r`² or more (a black `a1` ball 0.08 or more, a mark albedo of 0.5 usually less than 0.03: then the robust weight alone reduces the marks; a plain ball lit by the strobe alone 0.009 or less). A plain region can also pass the limit (review of pull request #297, finding F2): on the plain frames of the core set the mask is used in 4 of 269 calls, the ball at rest of `glare-d05` camera B (0.092 after the growth) and a moving ball of `club-d05-7i` camera B (0.095), next to a bright mat or a club head, where the close fills the darker lower part of the ball as if it were a mark, and 2 club head regions (the shares are numbers of the reviewer). The effect on these circles is small: 0.011 px → 0.008 px and 0.691 px → 0.669 px from the truth. A real mat can make this more frequent (not measured). The fit stops at a minimum: no step decreases the cost, the step of the centre is less than 0.002 px, or the cost decreases by less than 10⁻⁴ of its value. It stops after 25 iterations at the most (a limit of the time only; the result is then also used). The result is the circle of the outline of the fitted sphere: the centre of its ellipse and the square root of the product of its half axes (with distortion: the least-squares circle through the distorted outline), the same definition as the truth of `flopshot.synth`. The quality of the fit is the fit ratio: the robust RMS of the grey level residuals (1.4826 × their median absolute value) divided by the pixel noise inside the ball, which the image itself gives (the median absolute response of the 3 × 3 kernel [[1, −2, 1], [−2, 4, −2], [1, −2, 1]] divided by 6 × 0.6745, at least 1/√12 grey levels). On synthetic frames the fit ratio is 0.6 to 1.0 (up to 1.36 for a marked ball); it is not known for a ball that is saturated inside. The detector uses the refined circle (`refined` true) if the fit gives a result, its radius is in the range of the context, its centre and its radius are within 0.15 × `r` of the circle of step 5, and the fit ratio is 3 or less (or not known). If the refinement of the first circle of step 6 is not used, the refinement of the other circle with the same gates (version 1.7.0). Else it gives the circle of step 5 if its RMS passes the strict limit of step 6 (`refined` false), or no observation. **The saturated ball (version 1.8.0, issue #302):** if 0.7 (`SATURATED_FIT_FRACTION`) or more of the pixels of the refined disc are at 255, the limit of the fit ratio is 6 (`FIT_RATIO_MAX_SATURATED`). The noise of the fit ratio then comes from the few pixels below 255 inside the ball (the marks, the dark side), and most residuals are probably at the edge of the saturated part (not measured). On the stress set of the measurement "The saturated marked ball at rest" (synthetic frames), 45 refinements that pass the other gates have a fit ratio of 3.0 to 6.2, a saturated fraction of 0.76 to 0.91, and all are 0.26 px or less from the truth; below a saturated fraction of 0.7 the fit ratio of the same set is 2.81 or less. The order: the two circles of step 6 with the limit 3 first, then the two circles with the limit 6 (`_observe_step5`); thus a refinement that 1.7.0 used does not change. A circle that passed only with the limit 6 comes after step 12: step 12 runs as for a region without an observation, and its result is used if it gives one (the result of 1.7.0). Without this order, the plain saturated ball at rest of the CI part of the Vision 4 benchmark (`full-irons`, `study-7`, 0.5 m, record 2, camera B, saturated fraction 0.70) got the refinement of the other circle (fit ratio 3.85), 0.34 px from the truth, in place of the circle of step 12 (0.10 px), and the shot got `few_ball_images` and the ambiguous reason `rival`. With the limit 6 (the second try, and step 10), a refined disc with 0.7 or more of its pixels at 255, that the gate of the shift refuses and whose radius is larger than that of step 5, gets the second run of step 6b, as a cut circle (the circle of step 5 of a saturated ball is too small): the saturated ball at rest of the test `driver-60` (`study`, 0.5 m, scale 0.25, camera B, r 13.7 px) moved 1.9 px (the gate: 1.86 px), and 1.7.0 gave its circle of step 5, 1.79 px wrong; 1.8.0 gives the refined circle, 0.05 px. The circle of step 5 of a saturated ball (0.7 or more of its disc at 255) is never given without a refinement: on the stress set it was 1.4 px to 2.1 px wrong (9 balls at rest, detectors 1.6.1 and 1.7.0), more than the limit of step 7. The model has no motion blur (a 12 µs flash moves the ball image by up to 2 px at 0.5 m): a model with the blur (two more parameters) halved the remaining bias (0.07 px to 0.04 px, study profile, 0.5 m) but made the fit 2.5 to 3 times slower, thus step 7 covers it instead. The model fits the synthetic renderer; a real ball can need a different model (open item 6 of section 14). Time of the detector (one processor core, for each ball image): approximately 0.11 s at 0.5 m and 0.08 s at 0.7 m, 0.4 s for a saturated ball at 0.5 m (the first version: 0.14 s, 0.08 s and 0.34 s).
   6b. A ball image that the edge of the frame cuts (added by version 1.6.0, issue #241; owner decision of 13 December 2026). The cut part of a circle (`classic.cut_part`) is the part of its area outside the frame (the frame has the pixel centres 0 to width − 1; its edges are at −0.5 and width − 0.5). **The fault before 1.6.0:** the circle of step 5 of a cut image is too small and its centre is inside the frame (in the benchmark sessions of section 12.5.2: 6 px to 11 px wrong for a cut of 54 % to 77 %, 15 px to 21 px above 80 %; camera B is near the limit also without a cut, with a shift of 0.11 × `r`). The refinement of step 6a from this circle was correct (152 refinements that the gate refused: median error 0.12 px, largest 0.63 px), but it moved more than 0.15 × `r` from the circle of step 5, the gate of step 6a refused it, and the detector gave the circle of step 5 with an uncertainty of 0.8 px to 1.4 px. The position of that flash was 7 mm to 12.5 mm wrong; the marker `radius_contradiction` (section 8.3) found each one (48 failed shots of the 2400 of the benchmark; in 2 of them the fit had 3 positions and was rejected). **The rule:**
   - The gate of the shift does not change for a circle that the frame does not cut (version 1.8.0: except a saturated disc with the limit 6 of step 6a, if the refined radius is larger; a refinement that makes the circle smaller is a circle of step 5 on two ball images, as in the V4 record above, camera A: 70.8 px to 61.1 px).
   - If the refined circle is cut by the frame, and the refinement moved more than 0.15 × `r` but `CUT_SHIFT_FRACTION_MAX` (0.30) × `r` or less: the refinement runs a second time, from its own result (the window of the pixels is then around the right place). It is used if the second result agrees with the first: the centre and the radius within `CUT_AGREE_PX` (0.5 px). The other gates (the radius range, the fit ratio) do not change. The result is the circle of the second run.
   - A circle with a cut part of more than `CUT_PART_MAX` (0.70) gives no observation. The cut part is that of the refined circle of the detector, not of a truth (on the own renders the two differ by 0.006 at the most).
   - A cut circle without a refinement that can be used gives no observation: the circle of step 5 of a cut image is not given (its error is far more than its uncertainty). Thus an observation whose circle the frame cuts is always a refined circle.
   - The uncertainty of the centre and of the radius gets the part `CUT_SIGMA_FRACTION` (0.004) × cut part × `r` (step 7).

   An image without an observation is a missing image for the associate step; a predicted image at the edge of the frame is an explained missing image (section 8.2 step 5). Step 12 does not change: it refuses a chain with a cut disc.

   Measured on own renders (`flopshot.synth`, not the benchmark sessions: 1680 shots with seeds 241000 and 243000, the profiles `study` and `study-7`, 0.5 m and 0.7 m, the two cameras; fast balls that leave the frame at the right edge, steep balls at the top edge and at the corner, slower balls with the tee 0.06 m to 0.10 m toward the right edge; 792 cut images that are alone, 485 at the right edge, 269 at the top edge, 38 at the corner; the reference is the truth circle of the outline; the limit of the cut part was open for this measurement):

   | Cut part | Images | With an observation | By the second run | Centre error: median / 95 % / largest (px) | RMS of error / uncertainty without the cut part | With the cut part | Largest error / max(uncertainty, 0.25 px) |
   | --- | --- | --- | --- | --- | --- | --- | --- |
   | not cut | 10776 | 10776 | 0 | 0.03 / 0.15 / 0.37 | 1.06 | 1.06 | 1.49 |
   | 0 % to 10 % | 128 | 128 | 0 | 0.03 / 0.14 / 0.21 | 1.10 | 1.08 | 0.82 |
   | 10 % to 30 % | 148 | 138 | 4 | 0.04 / 0.21 / 0.41 | 1.65 | 1.28 | 1.65 |
   | 30 % to 50 % | 132 | 103 | 1 | 0.04 / 0.25 / 0.36 | 1.56 | 0.90 | 1.43 |
   | 50 % to 60 % | 64 | 52 | 4 | 0.04 / 0.23 / 0.32 | 1.61 | 0.71 | 1.27 |
   | 60 % to 70 % | 56 | 39 | 16 | 0.05 / 0.43 / 0.46 | 2.09 | 0.93 | 1.85 |
   | 70 % to 80 % (no observation with the limit) | 64 | 27 | 22 | 0.19 / 0.65 / 0.66 | 3.78 | 1.39 | 2.64 |
   | 80 % to 90 % (no observation with the limit) | 79 | 11 | 11 | 0.41 / 0.81 / 0.81 | 5.25 | 2.11 | 2.58 |
   | 90 % to 100 % | 121 | 0 | - | - | - | - | - |

   Up to a cut of 70 %, by case (images; with an observation; largest centre error; RMS of error / uncertainty with the cut part): the right edge 317, 314, 0.46 px, 1.06; the top edge 199, 140, 0.41 px, 1.05; the corner 12, 6, 0.20 px, 0.94; camera A 257, 249, 0.20 px, 0.36; camera B 271, 211, 0.46 px, 1.51 (camera B without a cut: 1.3 to 1.5); 0.5 m 334, 291, 0.46 px; 0.7 m 194, 169, 0.25 px. The error is a bias to the outside of the frame (the mean of the error across the right edge: +0.04 px at a cut of 0 % to 10 %, +0.10 px at 50 % to 60 %, +0.12 px at 60 % to 70 %, +0.27 px at 70 % to 80 %, +0.41 px at 80 % to 90 %). The second run: the first refinement moved 0.15 × `r` to 0.23 × `r` for a cut of 75 % or less (up to 0.31 above it), and the two runs agreed within 0.40 px. **The values:** the limit 0.70 is the owner decision ("about 70 %"); these renders support it (up to 70 % the largest error is 0.46 px and 1.85 × the uncertainty with the floor of 0.25 px of section 8.3; above it the error grows and reaches 2.6 × the uncertainty; in the benchmark sessions the same path gave 0.58 px up to 70 % and 1.9 px above it). `CUT_SIGMA_FRACTION` was chosen from these renders so that the RMS of error / uncertainty of the cut images is that of the images that are not cut. `CUT_SHIFT_FRACTION_MAX` and `CUT_AGREE_PX` are the measured largest values with a margin. No value was changed after the benchmark run.

   **Checked by the reviewer of pull request #266** (numbers measured by the reviewer, not by the build agent: other renders, seeds 960000 and up, the moving image cut at each edge and at the corners; 1011 observations of plain cut images up to a cut of 70 %): the RMS of error / uncertainty without the floor of 0.25 px, with the part of the cut → without it, and the number of images above 3: cut 0 % to 30 %: 1.23 → 1.41, 12 → 17; 30 % to 50 %: 0.88 → 1.44, 2 → 11; 50 % to 70 %: 0.59 → 1.29, 0 → 11. With the floor of 0.25 px of section 8.3: 0 images above 3, the largest 2.51. Thus the part of the cut helps, but without the floor it is too wide at a cut of 50 % to 70 % and not enough at 0 % to 30 %; the floor hides this. `CUT_SIGMA_FRACTION` is not changed: with the floor no image is above 3, and the floor waits for real frames (issue #251). This is a decision for the owner.

   Not corrected (as before 1.6.0): a ball image that an edge other than the right edge cuts often gives no observation. The reviewer of pull request #266 counted the images with an observation (plain renders, seeds 960000 and up, a cut of 50 % to 70 %; numbers of the reviewer): the right edge 255 of 260, the top edge 54 of 201, the bottom edge 37 of 88, the left edge 39 of 82, each corner 9 to 26 of about 95. On the own renders above, camera B at the top edge: a cut of 10 % or more often gives no observation (57 of the 68 cut images without an observation up to 70 %). There the lit part of the ball is toward the strobe, and with the top part cut the edge points of step 4 cover less than 120 degrees: step 5 gives no circle. The cause at the other edges was not examined. The image is then a missing image, not a wrong one (detector 1.5.0 gave a circle there that was wrong by far more than its uncertainty).

   Objects that are not ball images at the edge of the frame (drawn on rendered frames so that the edge cuts them: bars, large discs with and without a shading, strips along the edge, half ellipses, discs of the size of a ball; 100 frames of each kind, the two cameras, 0.5 m and 0.7 m): the observations at the object, detector 1.5.0 → 1.6.0: bars 10 → 10, large discs 0 → 0, shaded discs 2 → 2, strips 6 → 6, half ellipses 10 → 8, discs of the size of a ball 88 → 42 (a round bright object of the size of a ball is a ball image for this detector, also away from the edge; the 51 circles of step 5 that the frame cut are not given any more). The new path gave an observation only for the discs of the size of a ball (5 more refined circles). Time of the detector for these 600 frames (one core, with other work on the computer): median 0.48 s → 0.49 s, largest 1.91 s → 1.93 s: the second run costs one more refinement for a cut image only.

7. The uncertainty of the circle fit comes from the covariance of the weighted fit: C = (Jᵀ W J)⁻¹ × Σ(W × residual²) / (n − 3). J: the derivatives of the residuals for `x`, `y`, `r`; W: the weight of each point (the weight of the caller times the robust weight); n: the number of edge points. The weights are relative inverse variances. `centre_sigma_px` = √ of the larger eigenvalue of the `x`, `y` part of C (the axis toward the gap of a partial arc), minimum 0.05 px; `r_sigma_px` = √C(r, r), minimum 0.05 px. For equal weights on a full circle this is RMS × √(2 / (n − 3)) and RMS × √(1 / (n − 3)). For a partial arc it is larger: a Monte Carlo (0.5 px noise, 40 points) gives approximately 1.4 times the full-circle value at 240 degrees, 2.3 times at 180 degrees and 4 to 5 times at 130 degrees, and the formula agrees with the real spread within 20 % for these arcs, with and without weights (`tests/test_analysis_detect.py`). The uncertainty of the observation:
   - A refined circle (`refined` true): `centre_sigma_px` = √((s × max(1, q))² + (m × `r`)² + (0.003 × f × `r`)²), minimum 0.05 px. s: the uncertainty of the refinement from its normal equations and the RMS of its grey level residuals (0.005 px to 0.015 px: the noise part only); q: the fit ratio; m = 0.001 × (1 + 12 × max(0, q − 1)): the model error (the motion blur and the other errors of the model that remain on synthetic frames; it grows when the model does not fit to the noise); f: the saturated fraction. `r_sigma_px` in the same way with the radius part of s. The values of m: the RMS error of a refined centre for each axis is 0.0005 × `r` (profile `default`, 0.5 m) to 0.0013 × `r` (study profile, 0.5 m), thus 0.001 × `r` (0.057 px at 0.5 m, 0.041 px at 0.7 m) covers the larger case. The saturated part: the error of a saturated ball at 0.5 m is 0.1 px to 0.3 px. A circle that the frame cuts (version 1.6.0, step 6b) gets one more part, root sum of squares: `CUT_SIGMA_FRACTION` (0.004) × cut part × `r`, for the centre and for the radius (0.17 px for a cut of 70 % at 0.5 m).
   - The circle of step 5 (`refined` false): √(fit part² + (0.02 × `r`)²). The second term is the bias of the side light: the RMS of the error of step 5 for each axis is 0.020 × `r` to 0.023 × `r` at 0.5 m (1.1 px to 1.3 px) and 0.014 × `r` to 0.017 × `r` at 0.7 m (0.6 px to 0.7 px), the profile `default` and the study profile, normal and saturated balls (6 shots each); the largest error is 0.05 × `r` (profile `default`) and 0.09 × `r` (study profile). The detector keeps these observations and does not drop them: the associate step needs each ball image to count the flashes, and the uncertainty gives them a small weight in the fit.

   - The saturated ball (version 1.8.0, issue #302): for a refined disc with 0.7 or more of its pixels at 255, q is limited to 3 in m, in max(1, q) and in the confidence of step 8. On the stress set the error of such a circle does not grow with the fit ratio above 3 (0.26 px or less), thus the uncertainty of a circle with a fit ratio of 3 to 6 is that of a fit ratio of 3 (approximately 0.025 × `r`, 1.3 px at 0.5 m; the merged part of step 10 can add to it).

   **The limit of a given circle (owner decision of 17 December 2026, issue #302).** A circle that the detector gives must be 1 px or less from the truth, and its uncertainty must cover its error. The limit comes from the users of the ball at rest, the case of the issue:

   - `associate.py`: the epipolar distance of the pair of balls at rest of the two cameras must be `epipolar_max_px` (2.0 px) or less for the bonus of the joint hypothesis (`pair_bonus`; else `pair_fail_penalty`). This gate is in pixels, not in units of the uncertainty: the errors of the two cameras together must stay within 2 px, thus approximately 1 px for each camera. This is the tightest user. The other gates of the ball at rest are in radii (`rest_line_radii` 3.0, `rest_radius_ratio_min` / `max` 0.75 / 1.5, `rest_zone_margin_radii` 0.5) or on the brightness (`rest_brightness_ratio`, `rest_saturated_fraction`, `rest_saturated_limit`), far wider than 1 px.
   - `position.py`: the position at rest (`_at_rest`) from the two cameras (the reprojection gates `reprojection_chi2_max` and `reprojection_max_px` 5.0 px; chi-square gates need an honest uncertainty) or from the radius (`radius_sigma_px`: for a saturated ball at rest at least `rest_saturated_r_sigma_ratio` 0.02 × `r`; the contradiction of the radius, `radius_chi2_max`, gives `rest_radius_contradiction` in `fit.py` and a lower status of the ball values in `quality.py`).
   - `fit.py`: the ball at rest gives the launch time (the time when the path is nearest to the position at rest, with its covariance) and the checks `rest_miss_m` and `rest_miss_chi2`. 1 px at 0.5 m is approximately 0.5 mm, 8 µs at 60 m/s: small against the period of the flashes.
   - `result.py` (`_ball_at_rest`) only reports the circles and the position. `club.py` uses the ball at rest with tolerances in radii (`club_before_margin_radii`, the direction from the ball at rest to the first moving image, the point of the plane).
   - `orientation.py` and `spin.py` do not use the ball at rest: `spin.measure_spin` gets `association.moving` only (the pipeline passes the association, the images, the detections, `R_unit_fixture` and the direction of the ball fit; section 8.7.1, step 3).

   Measured on the stress set (synthetic frames, "The saturated marked ball at rest"): the largest error of a given circle of the ball at rest is 0.18 px with 1.8.0 (5.54 px with 1.6.1 and 1.7.0), the largest error / uncertainty 1.49. The largest error of a given moving image of a marked ball is 0.34 px (error / uncertainty 3.84; the uncertainty of some moving images is too small, not corrected here). The limit is not checked on real frames. Not covered by 1.8.0: the circle of step 5 without a refinement of a ball that is not saturated (fewer than 0.7 of its pixels at 255) is still given; its largest error was 0.05 × `r` to 0.09 × `r` (3 px to 5 px at 0.5 m) on the earlier synthetic frames of the list above, with an uncertainty of approximately 0.02 × `r`. No such circle is in the stress set; how often the detector gives one on the benchmark sessions is not measured (a decision of the owner).

   This uncertainty is for one image. The position step adds a minimum from the settings (section 8.3).
8. `confidence` = (`arc_deg` / 360) × exp(−e / 0.5 px) × min(1, contrast / 80 grey levels). e: the RMS of the circle fit for a circle of step 5; 0.5 px × max(0, q − 1) for a refined circle (the edge points of a ball lit from the side are not on a circle; the fit ratio tells more). The contrast is `brightness` less the background.
9. Club head: the club head detector of section 7.3.2 (version 1.3.0, task V6-T1), after the balls of all the regions of the frame are known. (Version 1.2.0 and before gave the centre and the box of each region that was not a ball and had an area of 2 ball images or more, with `confidence` 0.5.)
10. A region with more than one ball image (added by version 1.2.0, `balls_in_region`). Version 1.1.0 gave one circle for a region with two ball images that overlap. When the first moving image was 16 px to 27 px from the ball at rest (a launch near a flash), that circle was 0.2 px to 1.5 px wrong with `merged` false and an uncertainty of 0.17 px, or there was no observation. The region can have more than one image if it is `merged` (step 3), if steps 4 to 6 give no circle, or if the region pixels more than 2 px outside the circle of step 5 are more than 0.08 × the area of the circle (a tee: 0.02 to 0.03; a second image 16 px to 27 px away: 0.13 or more; on 279 regions with one image, 0.05 or less). Then:
   - Edge candidates: 128 radial lines from the centre of the region; on each line, the 3 largest maxima of the falling gradient above the threshold of step 4. They include the edge of one image inside another (the grey level falls from the sum of two images to one).
   - Circles: a random sample search with a fixed seed (the same result each time). A circle through 3 candidates gets a score: the number of lines with a candidate within 0.04 × `r` (not below 1.5 px). In the order of the score (40 trials at the most), the fit of step 5 with the candidates near the circle, and the gate of step 6. The arc is the number of occupied angle bins (64 bins): the arc of step 5 is too small for candidates that are not at equal angle steps. A rejected circle does not take its candidates (it can go through the edges of two images). At the most 4 circles; a circle less than 0.2 × `ball_r_min_px` from a circle found before is the same image (the edge of the light inside a saturated ball). Up to 3 passes: a next pass starts from the centre of the region pixels outside the circles found (an image at the end of a chain of three).
   - With 2 circles or more (or one circle with more than 0.08 of its area outside it): step 6a for each circle, without the pixels inside the other circles (each 2 px larger). Only a refined circle gives an observation: a circle through the edges of two images does not fit the model of one lit sphere. Each observation has `merged` true. Its uncertainty gets a merged part of 0.02 × `r` (the bias term of step 7 for a circle of step 5). The circle of steps 4 to 8 is also given (`merged` true) if it is not near a refined circle (a ball image beside a round object whose refinement failed). Version 1.8.0 (issue #302; `classic._replace_same_image`): if the circle of steps 4 to 8 is refined, it replaces a refined circle of step 10 that is the same ball image. The circle of step 10 must overlap it (a distance less than its radius) and be more than the merged part of the uncertainty (0.02 × `r`) from it. The test: a refinement that starts at the circle of step 10 (the pixels of its own mask, without the other circles of the search: `classic._hold_circle`) does not stay there: it gives no result, or it moves more than 0.5 (`SAME_IMAGE_MOVE_FRACTION`) × the distance of the two circles (at least 0.02 × `r`). If the first run moves less, a second run starts from its result (`SAME_IMAGE_RUNS` = 2: one run can stop at the limit of the iterations of step 6a). The circles of step 10 are tried from the nearest one. A circle of another ball image stays where it is, thus it is not replaced. Why: the refinement of step 10 does not use the pixels inside the other circles of the search, and a circle of the search that is not a ball image (the tee) can cover a large part of the ball image; then the refinement passes its gates at a wrong place, with a fit ratio of 0.6 to 7.5 (the range of the correct refinements). Measured on the stress set (synthetic frames, unperturbed and 3 trials with a change of ±1 grey level on 5 % of the pixels of a box of 2.5 × `r` around the ball at rest): 19 tests, all on a circle of step 10 1.5 px to 20 px from the ball at rest (camera B, 0.5 m); the refined circle of steps 4 to 8 is 0.01 px to 0.12 px from it. The move of the first run is 0.12 to 3.8 × the distance, after the second run 0.77 to 3.8 (the limit 0.5). The test does not compare two values that are near each other. The first rule of 1.8.0 (commit 2ec4d8d) compared distances with the separation of step 10 (8.8 px at 0.5 m): the circle of step 5 at 8.51 px from the circle of step 10 and the refined circle at 10.56 px, for example. A GitHub runner did not replace the 5.5 px circle of a test that passes on the computer of the build, and with the change of the frame 5 of 760 balls at rest (0.5 m) got a circle 5.7 px to 10.5 px wrong; with this rule 0 of 1520 (0.5 m and 0.7 m) and 0 of 1520 with other random changes (the first rule: 3 of 1520). The circle of steps 4 to 8 is also given if it is not near a circle of step 10 and no circle is replaced (the rule of 1.7.0).
   - Else: the circle of steps 4 to 8, with `merged` true and the merged part if more than 0.08 of its area is outside it.
   - One observation for one ball image (added by version 1.6.0, issue #241, a part of issue #100; `classic.own_part`, `MERGED_OWN_PART_MIN`). Two circles of the region are the same ball image if less than 0.10 of the area of one of them is outside the other one. For two equal circles this is a distance of the centres of 0.157 × `r`: it is the rule above (the same image if the centres are nearer than 0.2 × `ball_r_min_px`) for circles of different radii. **Which circle stays:**
     - If the frame cuts none of the two circles: the circle with the larger arc of edge points stays (`arc_deg`; then the higher confidence), not the larger circle.
     - If the frame cuts one of the two circles or both (`cut_part` more than 0; added by the review of pull request #266, finding F1): each of the two circles gets the refinement of step 6a again, from its own circle, with the pixels of the two circles (the pixels inside the other circles of the region stay out, as above). The circle whose refinement moves less (the shift of the centre) stays, if it moves 0.15 × `r` or less (the gate of the shift of step 6a, `shading.MAX_SHIFT_FRACTION`); else none of the two stays: the image is then missing, not wrong (`classic._hold_shift`). These pairs are examined first, in the order of the observations.

     The rule runs after the refinement, on the observations of the region. The two more refinements run only for a pair that the frame cuts (no such pair in the 6000 frames of the benchmark sessions).

     **Why the refinement for a cut pair** (the review of pull request #266, finding F1). The reviewer found a ball image that the top edge cuts by half (seed 960396, profile `study`, 0.5 m, camera B, the grey levels × 1.7) with a false circle inside it: detector 1.5.0 gave the true circle (0.08 px from the truth, arc 138°) and a false one (16.8 px from the truth, a radius 13.8 px too small, arc 152°). The frame removes a part of the outline of a cut circle, thus the arc of the true circle was the smaller one, and the rule by the arc kept the false circle (an error of 13.7 × max(uncertainty, 0.25 px)). The arc relative to the part of the outline inside the frame does not help (0.77 for the true circle, 0.85 for the false one: the false circle is cut as much). With the pixels of the two circles, the refinement from the false circle runs to the ball image (14.9 px), and the refinement from the true circle stays (0.44 px).

     **Measured** (the shift of the refinement relative to `r`; a circle is true if its centre and its radius are within 0.1 × `r` of a truth circle; numbers of the fix agent of the review): the pairs of the benchmark sessions of section 12.5.2 (6000 frames, detector 1.6.0 with the rule by the arc, the pairs before the rule): 51 pairs, none cut by the frame; 46 pairs of a true and a false circle (the circle inside the ball at rest of the diagnosis, and the larger circle around the ball at rest of `full-wedges` `study-7` 0.5 m records 55 and 74); 2 pairs of two false circles (the circle of the ball at rest itself is wrong by 8 px and 15 px: `full-hybrids` and `full-irons` `study-7` 0.5 m records 45 and 81); 1 pair of the ball at rest and a first image 0.07 radii from it (both true); 2 pairs of a ball image and a round object of `difficult-round` (a sphere of the scene almost inside the ball image). The renders of the reviewer, the same seeds: 17 pairs of a true and a false circle in 4471 cut images with extra noise or gain (seeds 960000 and up; in each, the frame cuts the true circle); 9 pairs in the 648 frames of the ball at rest and the first image (seeds 970000 and up; none cut). In each of the 72 pairs of a true and a false circle, the true circle moved less: true 0.067 × `r` or less, false 0.076 × `r` to 0.50 × `r`. The arc chose right in 71 of the 72: the wrong one is the case of the reviewer, the only one of the 72 in which the arc of the true circle is the smaller one. The 2 pairs of two false circles moved 0.17 × `r` to 0.29 × `r`. The 2 pairs with a sphere: the sphere holds (0.015 × `r` and 0.037 × `r`) and the refinement of the ball image moves to the sphere; the arc kept the ball image in one of them (`difficult-round` `study-7` 0.5 m record 12, camera B) and the sphere in the other (`study` 0.7 m record 35, camera A, as the refinement).

     **Why the arc stays for the other pairs.** The choice by the refinement for all pairs was tried first, on the full benchmark (3000 shots): one shot changed, `difficult-round` `study-7` 0.5 m record 12. There the sphere stayed and the ball image of the last flash in camera B was lost: HLA from `measured` (error 0.035°, uncertainty 0.19°) to `estimated` (0.67°), thus worse than the base in reading (b). To drop both circles when the two choices do not agree gave the same result for this shot. No other shot changed (also not the shots of the 2 pairs of two false circles, where the refinement removes both and the arc keeps one). The refinement chooses the circle that holds, and a sphere that is brighter than the ball image holds: it is not a false circle of the ball, but it is not a ball image either. Thus the refinement decides only where the arc cannot (a pair that the frame cuts). Risk: a sphere almost inside a ball image that the frame cuts can stay instead of the ball image (not seen in the renders).

     **The fault before 1.6.0** (the benchmark sessions of section 12.5.2, 2400 shots, detector 1.5.0): the circle search gave a second circle for the ball at rest in the region of the ball at rest and the first moving image, almost always in camera B: a smaller circle inside the ball at rest through a part of its outline (the same top point, the centre 6 px to 10 px higher, the radius 0.78 to 0.85 of the true one), or, for a slow ball, a larger circle around the ball at rest and the first image. The refinement of step 6a accepted it: it runs without the pixels inside the other circles, and a circle inside another one keeps almost no pixel of its own (its stated uncertainty was 0.7 px to 0.9 px, or 100 px and more). The associate step took the false circle as the ball at rest; the true ball at rest was then an image on the path that no flash explains (`unused-on-path`, section 8.2), and the values were `estimated` (28 of the 30 shots with this reason). In these sessions the part of the false circle outside the true one was 0.000 to 0.076 (33 pairs) and that of two true images of one region 0.130 or more (2015 pairs); in each of the 34 pairs below 0.11 the false circle had the smaller arc (124 to 276 degrees against 259 to 360), also when it was the larger circle (2 pairs). The limit 0.10 and the choice by the arc (for the circles that the frame does not cut) come from these benchmark sessions.

     **Checked on own renders** (not the benchmark sessions: 600 shots with seeds 242000 and up, the profiles `study` and `study-7`, 0.5 m and 0.7 m, 1200 frames of the two cameras; the first moving image 0 to 1.8 ball radii from the ball at rest; the rule off and on): the rule removes 12 false circles (11 in camera B) and 1 true image (a first image 0.17 radii from the ball at rest, the same image by the rule: it is then a missing image). The ball at rest is found in the same 1154 frames with and without the rule, the first image in 865 and 864. By the distance of the first image (frames; ball at rest found; first image found): 0 to 0.2 radii 137, 120, 1; 0.2 to 0.4: 154, 144, 46; 0.4 to 0.6: 170, 160, 115; 0.6 to 0.8: 117, 115, 84; 0.8 to 1.0: 130, 127, 128; 1.0 to 1.4: 299, 296, 298; 1.4 to 2.2: 193, 192, 192. Thus below about 1 radius step 10 does not find the first image in each frame; the rule does not change this. 9 false circles stay (in 1200 frames). With the final rule (after the review of pull request #266; the fix agent, on the 648 frames of the reviewer, seeds 970000 and up, the first image 0 to 2.2 radii from the ball at rest): the rule removes 8 of the 9 false circles and no true image (the ball at rest is found in 618 frames, the first image in 443, with and without the rule); no pair of these frames is cut by the frame, and each observation is the same as with the rule by the arc.

     **Not corrected:** a circle of the ball at rest that is itself wrong, with no correct circle in the region (3 px to 17 px, mostly with a stated uncertainty of 2.5 px or more; 6 of the 9 above; `tee-offset`, `study-7`, 0.5 m, record 13 of the benchmark), and a third circle between the ball at rest and the first image that is not inside one of them (`full-driver`, `study-7`, 0.5 m, record 9). A rule for these needs the model of the whole region (step 12).

     The circle search is a random sample search with a fixed seed (`MERGED_SEED`): the same image gives the same circles on each computer. Its samples are edge candidates of the image, thus a small difference of the pixels (the renders of two platforms differ) can change which circles it finds: 18 of the 2400 shots of the benchmark had another result on Linux than on Windows with detector 1.5.0, and the 6 shots that failed only on Linux each had a false circle of this kind. The rule removes the effect of the most frequent false circle; the search itself does not change.

   Measured (ci shots driver-60 and wedge-28 of the sets, the profile `default` and the study profile, 0.5 m and 0.7 m, full size): the error of a refined merged ball image is 0.01 px to 0.2 px (error / uncertainty 0.2 or less); in one case (study, 0.5 m, camera B, a saturated ball at rest with a moving image 22 px away) it is 3.1 px with an uncertainty of 3.2 px, and the moving image is not found. The merged part is large for most cases, but it covers this case and a 1.4 px error of an earlier version of step 10. Time: step 10 adds 0.1 s to 0.3 s for each merged region (most in step 6a).

11. The saturated core of a lost region (added by version 1.4.0, the integration of Vision 6; review of pull request #213, finding A9, and of pull request #207, finding B5). With a club in the frame, the saturated ball at rest and the head exposures on it are one region. Either it is a piece of step 3a out of the area limits (the piece keeps the label of the large region, thus no ball is searched in it), or it is a `merged` region in which step 10 finds no circle. Then the ball at rest is lost, and the club step has no ball at rest (section 8.6, `no_ball_at_rest`). **The limit:** step 11 runs only in a frame that has a club observation with a confidence of 0.3 or more (`club_confidence_min` of the club step; constant `SATURATED_CORE_CLUB_CONFIDENCE`), thus after step 9. With a new ball, step 9 runs again (the club pixels must not contain the ball). Step 11 runs only for the lost regions: the region pixels at 250 grey levels or more (the saturated core); each connected part of the core with an area of 0.25 to 1.6 × π × `ball_r_max_px`² and round (second moments: 0.6 or more) is a candidate region. Steps 4 to 8 run on it with their gates (the edge of a saturated ball is a falling edge also where a head is behind it: 255 to the grey level of the head). The circle must contain the centre of its core and must not be inside a ball found before. The observation has `merged` true, and its uncertainty of the centre and of the radius gets the part 0.07 × `r` (`SATURATED_CORE_SIGMA_FRACTION`; the head on the edge pulls the circle). The observations of steps 1 to 10 do not change: they come first, in the same order.

   Measured (the integration step and its review; every field of every ball observation and every ball value and status of `analysis.json`, against the base of the milestone, detector 1.2.0, commit e996a87): on frames without a club **0 differences**: the `ci` sets (14 sets × 3 profiles × 3 distances, 198 records; and `moved-plain` and `moved-background` with 3 sessions of 3 records, 108 records), full size `full-driver`, `difficult-glare`, `chips`, `difficult-round` (study, 0.5 m and 0.7 m, 2 records each), 4 sessions of `flopshot-synth session --player` (with and without `--background --glare`, 0.5 m to 0.7 m, 26 records) and one drawn variant (a saturated disc of 0.9 `r` drawn on the mat of each frame of a player session, 5 records). On the 480 full-size frames with a club (`club-cover` and `two-images`, study and study-7, 0.5 m and 0.7 m, 30 records each; found: a ball observation within 0.5 × `r` of the truth centre of the ball at rest): 192 frames before step 11, 356 with step 11 in every frame, **264 with the limit** (`club-cover` 61, 152, 104 of 240; `two-images` 131, 204, 160 of 240); 0 frames lost and 0 earlier observations changed against 1.3.0. The centre error of the 72 new balls at rest: median 0.66 px, largest 4.25 px; the median uncertainty is 4.3 px; 0 of 72 have an error of more than 3 × the uncertainty (with the merged part 0.02 × `r` before the review: 14 of 164). In 3 frames a head part around the new ball at rest had its club point inside the circle; the club step does not select such a part (its leading edge is not behind the ball; test). Section 14, item 19 gives the effect on the shot values.

   Risk (review of the integration, J1 and J2): without the limit, step 11 gave false static balls with a confidence of 1.0 and a centre uncertainty of about 1 px on full-size frames without a club with drawn conditions (a saturated round object of 0.9 × `r` that touches a glare patch of 230 grey levels, a bright stripe of the mat of 200, or a bright shoe-like blob of 235: 22 false observations on 64 frames, numbers of the reviewer), and a real ball at rest found as `merged` made an association ambiguous (`moved-plain`, study, 0.5 m, session 03-turn, record 2: ball speed and VLA from `measured` to `estimated`). The limit removes both (tests with the drawn conditions and with that record). In a frame with a club the risk stays: a saturated round object in a lost region becomes a ball that does not move, and the associate step can take it as the ball at rest.

12. The fit of ball images that overlap (added by version 1.5.0, issue #100; module `flopshot.analysis.detect.overlap`, `balls_in_chain`). A slow ball moves less than one ball diameter between two flashes: below approximately 24 m/s with 1750 µs (section 5). Its images and the ball at rest are then one region (a chain), and step 10 finds 1 or 2 of the 6 moving images in it (the slow wedges of `full-wedges`, study profile: 7 of 7 ball images in one region for each camera, record 12 at 0.5 m). **When:** after step 10, for a region of 1.3 × π × `ball_r_min_px`² or more if steps 4 to 10 give no observation or observations that do not explain the region (the rule of step 10: more than 0.08 × π r² of its pixels outside the circles). Since detector 1.6.1 (issue #253), when the candidates of step 10 cannot cover the region even under their largest permitted shift and growth (`_definitely_needs_overlap`), step 12 runs first and step 10 refinements run only if step 12 gives no result. Thus a region that steps 4 to 10 explain does not change: one ball image with its tee or a club head, and also two images whose circles step 10 finds (shot driver-60 of the tests: the first moving image 22 px, 0.2 ball diameters, from the ball at rest; step 10 measures it from its free edge, below the smallest step of step 12). If step 12 runs and its result is used, it replaces the observations of step 10 for the region. **Method:** a model of the whole region with one lit sphere for each ball image (the model of step 6a: the lens, Lambert light, 4 × 4 samples near an outline). All the images are of one ball: one light (a point source, 3 parameters), one radius law (the inverse depth of the centres is linear along the axis of the chain, 2 parameters: for a point on a straight line `1 / Z` is an affine function of the image position along the image of the line; a law that is linear in the image radius gave errors of 0.3 px to 0.7 px at the ends of a chain), one background plane (3), and for each image a free centre (2) and a brightness (1; the ball at rest has the light of more flashes). The light of the images is added and the model is limited to 255. The centres are free: the line and the equal steps of a flight are only the start, thus each centre stays a measurement for the later steps. Start: the axis of the region (second moments), the radius from the width across the axis, and for `n` = 1 to the flash count of the frame a least-squares fit of a union of `n` discs to the outline of the region (outline points on the edge of the image are not used); the count is the smallest `n` whose area of disagreement is within 0.03 × π r² of the best one. The fit: Levenberg-Marquardt with the robust weight of step 6a and analytic geometry derivatives (detector 1.6.1, issue #253), first with 1 sample per pixel (30 iterations at most, coarse tolerances and early prune; detector 1.5.0 used 2 × 2 samples and 30 iterations); a sphere with less than 0.35 × the median brightness or within 0.1 ball diameters of a brighter one is removed and the fit is done again (2 times at the most); then at most 4 iterations with the 4 × 4 samples. **Tests before the joint fit** (the joint fit is the time of step 12; these tests refuse a region before it, else the observations of step 10 stay): each start radius is in the radius range of the context with a margin of 0.2 (`OVERLAP_START_RADIUS_MARGIN`; measured in the 40 frames of the timing of the reviewer of pull request #236: pieces of the mat 9 to 200 × `ball_r_min_px`, a tee 0.5 to 0.8 ×, chains 1.0 × `ball_r_min_px` to 0.79 × `ball_r_max_px`); the shading test of the gates below, on the start circles (two start circles nearer than 0.5 r are one circle, and a circle nearer than r to the first circle of a place is in that place: stage 1 can put two start circles on one saturated ball at rest, and the circles along a saturated bar are many places). At most `OVERLAP_FITS_MAX` = 3 regions of a frame get the joint fit, in the order of the regions (`OverlapBudget`); the other regions keep the observations of step 10. In the benchmark (section 12.5.2, 6000 frames) 740 frames have a joint fit, at most 2 regions of one frame ask for it, and no frame reaches the limit: the limit protects the time of a frame with many regions that are not chains (a frame with 12 saturated bars), it changes no result of the benchmark. **Gates** (else the observations of step 10 stay): 2 images or more; an area of disagreement of the start of 0.7 × π r² or less (a club head is not a chain of discs); each radius in the range of the context; the fit ratio of the region known and 3.5 or less (a ratio that is not known, no pixel of the discs below saturation, is a refusal); at most one image does not show the shading of a lit sphere, and it is the brightest one (`overlap.unshaded`: less than half of its own inner part, 3 px or more inside its outline and outside the other discs, is below 250; only the ball at rest has the light of more than one flash and can be saturated inside; the test uses only the image, because a saturated pixel is 255 in the image and in the model and its residual tests nothing: a saturated bar of 255 was fitted as a chain of equal steps, review of pull request #236; measured: the moving images of 280 rendered frames 0.85 or more, the ball at rest 0.11 or more, saturated bars 0.14 or less); the circles explain the region (the rule of step 10); no disc is cut by the edge of the frame (a cut image disturbs the common radius law: in a rendered chain its neighbour was 3.2 px wrong with an uncertainty of 0.6 px). The two limits come from own renders (118 slow shots, seeds 3000 to 3119, other seeds than the table below; 243 fits without the gates of the region; images that step 12 keeps): fit ratio 3 or less, 154 regions, 735 images, RMS 0.23 px, 4 images more than 3 × their uncertainty; fit ratio 3 to 3.5, 26 regions, 67 images, RMS 0.34 px, 1 image more than 3 × its uncertainty; fit ratio 3.5 to 4, RMS 0.48 px; above 4, RMS 0.7 px to 1.4 px. An area of disagreement of 0.6 to 0.8: 6 regions, 42 images, RMS 0.15 px. The first limits (3 and 0.6) were set before this study; in the benchmark they refused the second camera of the 6 failing slow wedges at 0.5 m (fit ratio 3.04 to 3.3, or area 0.63 to 0.66). The new limits were chosen after these failures were seen, but from the own renders only. An image whose own fit ratio (the residuals in its disc) is more than 6 gives no observation (the ball at rest with its tee and saturation: up to approximately 4). **The smallest step:** an image nearer than 0.4 ball diameters (`OVERLAP_STEP_MIN_D`) to another image gives no observation, except the brighter one of the pair if it is 1.5 times or more brighter (the ball at rest); if the two have nearly the same brightness, neither gives an observation. Thus below the smallest step an image is missing (the associate step and the flags of section 10 see a missing image), it is not one centre for two images. At the smallest step a centre is less exact than far apart: at 0.4 to 0.5 ball diameters the RMS error is 0.13 px at 0.5 m and 0.26 px at 0.7 m (largest 1.6 px) in the own renders of the table below, and 0.27 px in the renders of the reviewer of pull request #236 (140 slow shots); from 0.5 ball diameters up 0.11 px to 0.13 px. The overlap part of the uncertainty covers this (error / uncertainty, RMS 0.42 and 0.72). **The number of images:** at most the flash count of the frame (8 for the study profile); the tests and the measurements have 3 to 8 images in one region. **Uncertainty:** √((s × max(1, q))² + (0.001 × `r`)² + (0.003 × f × `r`)² + ((0.002 + 0.004 × o) × `r`)²): s from the covariance of the joint fit (the larger axis of the `x`, `y` part; the direction along the chain is the weak one); q: the fit ratio of the disc of the image; the model part of step 7 without its gain (the fit ratio of an image that others overlap is 2 to 3 also when its centre is right: the sum of the light of two images is not exact in the overlap); f: the saturated fraction; o: the part of its disc that the other discs cover. Each observation has `merged` true and `refined` true; `arc_deg` is the arc of its outline that is not inside another disc.

   Measured (own renders of `flopshot.synth`, not the benchmark sessions: 80 slow shots, study profile, 0.5 m and 0.7 m, 3.8 m/s to 24.8 m/s (0.15 to 1.0 ball diameters between two moving images), a random launch phase, VLA and HLA; 160 frames; the reference is the truth circle of the outline; images wholly inside the frame):

   | Step to the nearest image | 0.5 m: found, RMS of `x` and `y`, largest | 0.7 m: found, RMS, largest | Error / uncertainty (RMS) |
   | --- | --- | --- | --- |
   | 0.4 to 0.5 ball diameters | 49 of 65, 0.13 px, 0.53 px | 74 of 74, 0.26 px (0.22 px without one image of 1.6 px), 1.6 px | 0.42 and 0.72 |
   | 0.5 to 0.7 | 140 of 140, 0.13 px, 0.98 px | 134 of 134, 0.13 px, 0.71 px | 0.54 and 0.62 |
   | 0.7 to 1.1 | 119 of 119, 0.11 px, 0.47 px | 63 of 63, 0.12 px, 0.73 px | 0.74 and 0.72 |
   | 0.35 to 0.4 (below the smallest step, the measurement of the choice) | RMS 0.14 px (5 images) | RMS 0.55 px, largest 2.7 px (12 images; an earlier run 0.29 px) | |
   | Below 0.3 | no centre in the limit: the fit cannot separate the images | | |

   2 of 579 found images have an error of more than 3 × their uncertainty. The images that are not found at 0.5 m are mostly in regions that the gates refuse (then step 10 stays). The first moving image after the ball at rest is often below the smallest step (the launch phase): it gives no observation. Time of the detector for a frame of these shots (one processor core): median 4.2 s, largest 12.9 s (160 frames; 8.2 s and 23.6 s with other jobs on the computer). Most of the time is the shading model of each sphere in each iteration. This is far more than the live budget of a frame; the live analysis gets these shots late or not at all (an open item, not solved here). The tests before the joint fit do not make the fit of a real chain faster; they remove the fits of regions that are not chains. One core, the 40 frames of the timing of the reviewer of pull request #236 (20 with a chain, 20 without), 3 runs of each version on a computer with other work, the range of the medians and of the largest values: frames with a chain 1.7 s to 1.9 s, largest 3.0 s to 3.4 s (1.5.0 without the tests 1.6 s to 2.4 s, largest 2.5 s to 4.0 s; 1.4.0 0.6 s to 0.9 s, largest 0.9 s to 1.4 s); frames without a chain 1.0 s to 1.3 s, largest 1.7 s to 2.4 s (without the tests 1.0 s to 1.2 s, largest 2.7 s to 3.3 s; 1.4.0 0.9 s to 1.3 s, largest 1.2 s to 2.0 s); a frame with 12 saturated bars 2.2 s to 2.4 s (without the tests 11.2 s; 1.4.0 0.8 s). In the frames without a chain, stage 1 still runs on each region that steps 4 to 10 do not explain.

   With detector 1.6.1 and analysis 0.7.2 (issue #253; live-time runner `flopshot.runner.livetime`, `study` profile, 0.5 m and 0.7 m, full size, parallel frame detection up to 4 threads, `--every 7`; before numbers of the build agent, after numbers measured by the fix agent of pull request #281 on Windows 10, AMD Ryzen 5 3400G, computer load 20 % to 23 %): `full-wedges` total median 2.52 s → 1.45 s, largest 3.72 s → 1.82 s (`PASS`; an earlier run had one spike of 2.11 s on record 5, 1.19 s alone), slow wedge shots median 4.12 s → 1.76 s, largest 5.77 s → 2.64 s; `chips` total median 3.05 s → 1.49 s, largest 4.24 s → 1.85 s (`PASS`), slow wedge shots median 3.65 s → 1.72 s, largest 6.02 s → 2.25 s. The Vision 4 CI benchmark (`--part ci --jobs 4`) passes all 48 of 48 shots in reading (a) and reading (b).

   Benchmark (section 12.5.2, part `full`, the 36 sessions of the first run without a new render, analysis 0.6.0, detector 1.5.0 with the corrections of the review of pull request #236, [report](vision-benchmark-vision-4.md)): reading (a) of `full-wedges` 99, 98, 100 and 100 of 100 (study 0.5 m, study 0.7 m, study-7 0.5 m, study-7 0.7 m; detector 1.4.0: 81, 80, 94, 94), reading (b) 89, 78, 95 and 61 (65, 74, 85, 61); `tee-offset` (a) 98, 99, 100, 100 (96, 96, 99, 99). Reading (a) obeys "95 of 100" in 24 of 24 rows (detector 1.4.0: 20). No row of the 24 has fewer shots in reading (a) or (b), and no `measured` value is outside its limit (3000 shots). One shot is worse: `tee-offset` study 0.7 m record 97 in reading (b) (camera A now finds the ball at rest; the count of the flashes at rest becomes a range, section 8.2, thus `few_ball_images` and `estimated`). The 3 failures of reading (a) in `full-wedges` (study 0.5 m record 74, study 0.7 m records 27 and 74) use camera B only. With the first gates of step 12 (fit ratio 3, area 0.6) reading (a) was 94, 97, 98 and 100: 5 of the 6 failures at study 0.5 m were regions of camera B that these gates refused. The corrections of the review (the shading test, the tests before the joint fit, the limit of 3 fits) change no shot of reading (a) or (b): the same counts in all 40 rows as the run before the corrections. One shot has another status: `full-wedges` study 0.5 m record 74 (camera B only) gets `few_ball_images` and VLA `estimated`. This is the number of threads of the linear algebra, not the code: this run has 1 thread for each process, and the code before the corrections with 1 thread gives the same shot (4 sessions run again, 400 shots: identical). The `measured` ball speeds of the two cameras: error / uncertainty RMS 0.09, 0 of 2105 above 3 (the largest RMS of a row 0.21, `full-wedges` study 0.7 m). Detector time for a frame in this run (3 processes, 1 thread each, 6000 frames): median 1.7 s, 95 % 5.2 s, largest 13.6 s.

**A ball with dark marks (version 1.7.0, issue #295).** Detector 1.6.1 found only 25 % / 29 % (0.5 m / 0.7 m) of the flight images of a ball with the dot pattern `a1` in black ink ([ball marking pattern](ball-marking-pattern.md), section 9): the edges of the dots were the maxima of step 4, and the gate of step 6 refused the circle (no circle, not a wrong circle). Version 1.7.0 changes steps 4, 5a, 6 and 6a (above). Measured with the frames of the fragment run of the marking study (`python -m flopshot.synth.study.marking.fragment --patterns a1 --mark-albedo 0.08,0.3,0.5`: the profile `measured`, an iron shot of 60 m/s, the 8 random orientations of seed 102 and the 3 worst orientations, cameras A and B; 56 flight images at 0.5 m and 80 at 0.7 m for each albedo; found: within 0.25 × `r` of the truth). Centre and radius errors against the truth circle of the outline:

| Mark albedo | Found, 0.5 m / 0.7 m: 1.6.1 → 1.7.0 | Centre error median (largest), 0.5 m | Centre error median (largest), 0.7 m | Radius error, largest absolute, 0.5 m / 0.7 m |
| --- | --- | --- | --- | --- |
| 0.08 (black) | 25 % / 29 % → 100 % / 100 % | 0.066 px (0.237 px) | 0.049 px (0.179 px) | 0.100 px / 0.155 px |
| 0.3 | 62 % / 56 % → 100 % / 100 % | 0.073 px (0.340 px) | 0.050 px (0.187 px) | 0.143 px / 0.129 px |
| 0.5 | 96 % / 92 % → 100 % / 100 % | 0.082 px (0.272 px) | 0.053 px (0.161 px) | 0.204 px / 0.169 px |
| Plain ball (the same shot, 7 and 10 images) | 100 % / 100 % (no change) | 0.070 px (0.128 px) | 0.016 px (0.059 px) | 0.091 px / 0.052 px |

- The 3 worst orientations (each in one flight image, both cameras: 6 images for each albedo and distance): 1.6.1 found 1 of 6 (black ink); 1.7.0 finds 6 of 6 at each albedo and distance, largest centre error 0.21 px. The ball at rest (16 images and 6 worst images for each albedo and distance): 1.6.1 found 81 % / 69 % (black ink, 0.5 m / 0.7 m; the same cause); 1.7.0 finds 100 %, centre error median 0.04 px to 0.21 px (the plain ball at rest: 0.15 px / 0.02 px, 2 images), largest 0.32 px.
- Step 6a with and without the mark pixels (black ink, the 8 random orientations): centre error median 0.091 px → 0.066 px (0.5 m) and 0.068 px → 0.049 px (0.7 m), largest 0.327 px → 0.237 px and 0.235 px → 0.179 px, radius error largest 0.162 px → 0.100 px and 0.198 px → 0.155 px; found 100 % in both. With a mark albedo of 0.5 the dark pixels are usually less than 0.03 × π`r`² and the mask is not used.
- A plain ball: on the plain frames of this run (23 ball images) the circles are the same as with 1.6.1, bit for bit. On the core set of frames (60 frames, 223 ball images) 4 ball images change: the saturated ball at rest of the study profile at 0.5 m, camera B (scenes `study-d05-0`, `study-d05-1`, `study7-d05-0`, `study7-d05-1`), by 0.001 px to 0.14 px (error against the truth 0.039 → 0.038, 0.007 → 0.040, 0.125 → 0.007 and 0.146 → 0.008 px; all refined; the cause is step 4: with step 4 turned off the 4 circles are those of 1.6.1), and 2 images with glare or a club head by 0.003 px and 0.02 px (the mark mask, finding F2).
- The saturated ball at rest (review of pull request #297, finding F1; numbers of the fix agent). The CI part of the Vision 4 benchmark (section 12.5.2, `--part ci`, the same rendered sessions for the two versions): each of the 48 shots has the flags, the statuses and the values of 1.6.1 (the values differ by 1 × 10⁻⁵ or less); the first version of 1.7.0 changed one shot (`full-irons`, `study-7`, 0.5 m, record 2: `few_ball_images` and the ambiguous reason `rival`). Frames of the fragment unit with the strobe 2.5 times (seeds 7 and 8, 6 orientations each, 0.5 m and 0.7 m, both cameras), against 1.6.1: the plain ball (6 seeds) loses no image, one ball at rest is 0.06 px worse (0.028 → 0.088 px, refined; the cause is step 4); the `a1` ball at 3 albedos finds 287 and 396 moving images against 226 and 307, and 128 balls at rest against 126, but 2 balls at rest that 1.6.1 found are lost and 2 are 1.6 px to 1.8 px wrong without a refinement (1.6.1: 0.03 px and 0.04 px, refined). In these 4 images the cause is step 4: the edge points change a little, and the fit ratio of the refinement goes above the limit of 3 (3.08 to 3.46; with the points of 1.6.1, 2.77 to 2.92). The first version of 1.7.0 lost 6 and gave 9 balls at rest more than 0.3 px worse; most were circles of step 5a without a refinement. Not corrected: the threshold of the fit ratio is a limit of step 6a, not of the marks. Corrected by detector 1.8.0 (issue #302, the next item).
- **The saturated marked ball at rest** (issue #302, detector 1.8.0; all numbers from synthetic frames, measured by the build agent of issue #302). The stress set is now a command: `python -m flopshot.synth.study.marking.stress run --out <file>` (and `--detector-file <classic.py>` for another version of the detector, `compare <old> <new>`). The frames of the fragment unit with the strobe 2.5 times (the electrons times 2.5 before the exposure, the noise keys of the fragment run), seeds 7 and 8, 6 random orientations each, the pattern `a1` at the mark albedos 0.08, 0.3 and 0.5 and the plain ball, 0.5 m and 0.7 m, both cameras: 152 frames, 72 marked balls at rest and 4 plain balls at rest for each distance. The review of pull request #297 did not keep its scripts, thus this set is not the same set: with it, detector 1.7.0 against 1.6.1 at rest at 0.5 m loses no ball (1.7.0 finds 59 of 72 marked balls against 56, and 4 of 4 plain balls against 2) and makes no ball more than 0.3 px worse; the numbers of the review (2 balls lost, 2 balls 1.6 px to 1.8 px wrong, fit ratio 3.08 to 3.46 against 2.77 to 2.92) are not repeated. The faults of the issue are in the set, for the two versions: 9 balls at rest (camera A, black ink) are the circle of step 5 without a refinement, 1.44 px to 2.05 px wrong with an uncertainty of 1.17 px (1.6.1: 1.47 px to 2.05 px), because the refinement has a fit ratio of 3.03 to 4.18 (0.03 px to 0.14 px from the truth); 2 balls at rest of camera B (the ball and its tee are one `merged` region) are circles of step 10, 3.25 px and 5.54 px wrong; 13 balls at rest of camera B are not found by 1.7.0 (each refinement has a fit ratio above 3; 0.02 px to 0.12 px from the truth).

  | Scene (marked ball) | 1.6.1 | 1.7.0 | 1.8.0 |
  | --- | --- | --- | --- |
  | At rest, 0.5 m: found / not refined / largest error / largest error ÷ uncertainty | 56 of 72 / 9 / 5.54 px / 3.22 | 59 of 72 / 9 / 5.54 px / 3.22 | 72 of 72 / 0 / 0.14 px / 0.72 |
  | At rest, 0.7 m | 71 of 72 / 0 / 0.22 px / 1.49 | 72 of 72 / 0 / 0.18 px / 1.49 | 72 of 72 / 0 / 0.18 px / 1.49 |
  | Moving, 0.5 m | 220 of 252 / 2 / 7.31 px / 5.71 | 251 of 252 / 2 / 1.41 px / 3.84 | 252 of 252 / 0 / 0.34 px / 3.84 |
  | Moving, 0.7 m | 299 of 360 / 0 / 0.90 px / 2.85 | 360 of 360 / 0 / 0.21 px / 2.94 | 360 of 360 / 0 / 0.21 px / 2.94 |

  1.8.0 against 1.6.1: no ball lost (also at rest), no image more than 0.3 px worse; against 1.7.0: no ball lost, 13 balls at rest and 1 moving image more, no image more than 0.3 px worse. The plain ball (4 balls at rest and 14 / 20 moving images for each distance) does not change from 1.7.0. The moving images with an error of more than 2 × their uncertainty (the item of the review of pull request #297 of approximately 10 %): 1.6.1 1.4 % / 2.0 % (0.5 m / 0.7 m), 1.7.0 and 1.8.0 0.8 % / 3.6 %; not corrected (the moving images are outside issue #302). The CI part of the Vision 4 benchmark (48 shots, the same rendered sessions for 1.7.0 and 1.8.0): the same flags, statuses and ambiguous reasons for each shot; the values differ by 1 × 10⁻⁵ or less. Time of the stress set (detection of 798 ball images, 152 frames from the disk, 1 process): 166 s for 1.8.0 (another agent ran tests on the computer at the same time). The margin of the decisions (the change of ±1 grey level on 5 % of the pixels of a box of 2.5 × `r` around the ball at rest, 10 trials for each of the 152 frames, two sets of random changes): no circle of a ball at rest more than 1 px wrong (see step 10). One ball at rest of 1520 was not found in one set (camera B, 0.5 m): the refinement of the circle of step 5 was 0.09 px from the truth but its fit ratio was 6.48, above the limit 6 of a saturated disc, and the refinements of the circles of step 10 failed. The same with the first rule of step 10. The fit ratio does not separate the correct refinements from the wrong ones (the wrong refinements of step 10 have 0.6 to 7.5), thus a higher limit is not a safe correction; a decision of the owner (a lost ball at rest against a circle that can be wrong).
- Time of the detector for one frame (one process, Linux, 4 processor cores with the work of other processes: load average 1 to 2.4): the 60 frames of the core set, 6 runs of each, 1.6.1 → 1.7.0: median 0.133 s → 0.141 s, mean 0.196 s → 0.217 s, largest 1.20 s → 1.40 s. A profile of one run gives 0.35 s of 12.8 s for the new parts (`filled_region`, `mark_edge_index`, `mark_pixels`, step 5a), approximately 6 ms for each frame; the rest of the difference is in the range of the load. The 168 frames of a marked ball (`a1`, the fragment run): median 0.270 s → 0.201 s (1.6.1 searched the circles of step 10 after step 6 refused the circle). After the correction of finding F1 (numbers of the fix agent: the 76 frames of the core set with the frames with lens blur, 3 rounds of the three versions one after the other, 2 runs in each, the minimum of the 6 runs; load average 2.0 to 6.7 with the work of other processes), 1.6.1 / the first version of 1.7.0 / the corrected 1.7.0: median 0.108 s / 0.123 s / 0.113 s, mean 0.157 s / 0.168 s / 0.164 s, largest 1.17 s / 1.12 s / 1.13 s; the ratio for each frame against the first version: median 0.98, largest 1.08 (`club-d05-7i` camera B). The correction adds the refinement of the circle of step 5 where the refinement of the circle of step 5a is refused: 293 refinements for the 76 frames (the first version 291, 1.6.1 288), one more in each camera of `club-d05-7i`.
- The ball images that overlap (steps 10 to 12; measured only, not corrected: milestone Vision 7). A slow shot of the same unit (15 m/s, 30 degrees, 6000 rpm; the step to the nearest image 0.53 to 0.59 ball diameters), the 8 random orientations, 12 moving images for each orientation at each distance (the two cameras): `a1` found 88 % (black), 94 % (0.3) and 94 % (0.5) at 0.5 m against 100 % of the plain ball, and 56 %, 53 % and 55 % at 0.7 m against 58 % of the plain ball; centre error median 0.12 px to 0.13 px at 0.5 m (plain 0.12 px) and 0.10 px to 0.11 px at 0.7 m (plain 0.06 px); largest 1.8 px to 2.1 px at 0.5 m (plain 1.9 px) and 0.23 px to 0.69 px at 0.7 m (plain 0.18 px). Detector 1.6.1 gave almost the same numbers: the found images of this shot come from steps 10 to 12, and the parts of 1.7.0 act there only through steps 4 to 6a, which steps 10 and 11 also use (the circle of the region, the mark mask in the refinements of step 10 and in `_hold_shift`). The first version of 1.7.0 found 2 more images at 0.7 m (mark albedo 0.5, camera A, 0.91 px and 0.94 px wrong); after the correction of finding F1 they are missing images, as with 1.6.1 (numbers of the fix agent of the review).
- These are synthetic frames: the ball has no dimples and no gloss, the pattern is provisional, and the contrast of the real marker at 850 nm is not known (#134).

The circle fit is a separate function (`flopshot.analysis.detect.circlefit`). A trained detector uses it as its last step (vision plan, task V11-T3).

Measured centre error of the first detector on `flopshot.synth` frames (task V4-T1; full size, profile `default`, the reference is the truth circle of the outline; RMS of the errors of `x` and `y`; test `tests/test_analysis_detect_synth.py`):

| Ball image | 0.5 m | 0.7 m |
| --- | --- | --- |
| Moving, sharp (16 images each) | 0.032 px (`r`: 0.036 px) | 0.013 px (`r`: 0.016 px) |
| Moving, lens blur 0.5 px (16 images each) | 0.046 px (`r`: 0.057 px) | 0.022 px (`r`: 0.042 px) |
| Moving, 0.6 m, a lens with distortion and an offset principal point (8 images) | 0.014 px | |
| Moving, saturated (strobe 2.5 times, 8 images each) | 0.105 px | 0.034 px |
| Moving, study profile (2 shots) | 0.073 px, 14 images | 0.030 px, 17 images |
| Moving, marked ball with dots (8 images each; the pattern `dots` of the core set; detector 1.6.1: 0.026 px and 0.016 px) | 0.018 px | 0.017 px |
| Moving, dim (strobe 0.43 times, peak approximately 50 grey levels) | | 0.022 px, 6 of 8 found (2 below the threshold of the regions) |
| Ball at rest (8 images) | 0.032 px | 0.025 px |
| Ball at rest, study profile (2 shots, 4 images; version 1.1.0: 0 of 4 found at 0.5 m) | 0.127 px (camera A 0.17 px: a saturated ball) | 0.019 px |
| Ball at rest and the first moving image in one region (shot driver-60, merged, 2 cameras) | default 0.03 px and 0.04 px; study 0.02 px and 3.1 px (uncertainty 3.2 px) | 0.01 px to 0.03 px |
| All ball images wholly inside the frame (default: 4 shots and 2 ci shots; study: 2 shots and 2 ci shots) | default 36 of 36, study 39 of 40 | default 36 of 36, study 44 of 44 |
| Fixture ball (8 images; the default rig, `b` = 0.10 m, parallel cameras) | 0.075 px | 0.102 px (FX-1 for this rig: 0.19 px. FX-1 for the decided arrangement: 0.239 px, section 9.13) |
| Without step 6a, moving (6 shots, 24 images) | 1.18 px | 0.59 px |

Version 1.2.0 (steps 3a and 10): time for one full-size frame, the 40 frames of these tests with the ball at rest: mean 0.38 s, largest 0.79 s (version 1.1.0: 0.29 s and 0.49 s). The increase is the refinement of the saturated ball at rest of the study profile at 0.5 m and step 10. On 48 frames with a club head, round objects or glare (2 shots, both profiles, both distances): mean 0.97 s (version 1.1.0: 0.46 s), largest 3.3 s. The club head is a merged region: step 10 searches circles in it and the refinement of each circle fails. Not solved: a gate before the refinement of step 10 (for example the grey level inside the circle) can remove most of this time. The earlier tests counted only the moving images that are alone, thus they did not see that version 1.1.0 missed the ball at rest. The test of all ball images inside the frame (`test_each_ball_image_wholly_inside_the_frame_is_found`) counts each image, at rest or moving, alone or merged, and lists the misses with the reason.

With 6 shots of each case (24 to 50 images, `flopshot.synth`, the probe of the review of task V4-T1): all moving ball images are found except the cases of open item 5 of section 14; the centre error is 0.027 px (default), 0.114 px (saturated), 0.073 px (study) at 0.5 m and 0.014 px to 0.035 px at 0.7 m. The first version: 0.043 px (default), 1.08 px (saturated, 21 of 24 found), 0.118 px (study, 33 of 40 found) at 0.5 m.

These are errors on frames of the same light model as the model of step 6a. The errors on real frames can be larger (section 7.3.1 and open item 6 of section 14).

#### 7.3.1 Sensitivity to the light model

The model of step 6a is the light model of the synthetic renderer. The table shows the error when the frames have a light that the model does not have (6 shots, 24 moving ball images for each distance, profile `default`, sharp; review of task V4-T1). Centre RMS: the RMS of the errors of `x` and `y`. Covered: the part of the centre errors with |error / `centre_sigma_px`| of 3 or less. The model of the detector was not changed to fit this table.

| Frames | Centre RMS 0.5 m | Covered 0.5 m | Centre RMS 0.7 m | Covered 0.7 m |
| --- | --- | --- | --- | --- |
| The light model of the detector (reference) | 0.027 px | 100 % | 0.014 px | 100 % |
| Without motion blur (a flash of 0 µs) | 0.015 px | 100 % | 0.013 px | 100 % |
| No step 6a (the circle of step 5 only) | 1.18 px | 100 % | 0.59 px | 100 % |
| Area light (a ring of 30 mm diameter, 13 points, not one point) | 0.027 px | 100 % | 0.015 px | 100 % |
| Strobe moved to (0, −0.15, 0) m (default (−0.10, −0.08, 0) m) | 0.028 px | 100 % | 0.023 px | 100 % |
| Strobe moved to (0.25, −0.05, 0) m (the other side of the cameras) | 0.016 px | 100 % | 0.014 px | 100 % |
| Specular part 0.5 (Blinn, exponent 40) | 0.107 px | 100 % | 0.091 px | 100 % (mean error / sigma +2.1) |
| Ambient light 5 % of the strobe light at 0.6 m | 0.094 px | 98 % | 0.138 px | 73 % |
| Ambient light 15 % of the strobe light at 0.6 m | 0.265 px | 62 % | 0.480 px | 92 % |
| Minnaert k = 0.7 | 1.18 px, 22 of 24 found, none refined (fit ratio 6 to 9) | 100 % | 0.58 px, none refined | 100 % |
| Minnaert k = 0.9 | 0.112 px | 100 % | 0.120 px | 100 % |
| Minnaert k = 1.1 | 0.149 px | 77 % | 0.093 px | 92 % |
| Minnaert k = 1.3 | 0.98 px, 18 of 24 found | 92 % | 0.35 px | 98 % |
| Lens blur 1.0 px | 0.085 px | 100 % | 0.052 px | 100 % |

A light that is different from the model by a small amount (ambient light, k = 1.1) gives an error of 0.1 px to 0.5 px with a fit ratio near 1, thus the detector cannot see it and the reported uncertainty is too small; only a large difference (k = 0.7) is seen by the fit ratio. The refinement therefore needs a check on real frames before its uncertainty is trusted (open item 6 of section 14).

Error of a ball centre (one rule for all the Vision 1 documents):

| Ball image | Design value (one standard deviation) | Where it is used |
| --- | --- | --- |
| A moving ball image (one flash) | 0.25 px for `x`, `y` and `r` (first target) | The error model (section 9) and the setting `centre_sigma_floor_px` (section 8.3). Section 9 also shows 0.1 px and 0.5 px. |
| A ball of the calibration fixture (it does not move and gets many flashes) | Requirement FX-1 ([calibration fixture specification](calibration-fixture-spec.md), section 5.4) | The fixture solver |
| The bias of a centre toward the strobe (the same direction for all the images of one camera) | Not in the design value. Section 9.12 gives the bias term, section 9.13 the acceptance condition. | The error model (section 9.12) |

The mean of many frames decreases only the sensor noise, not the other errors.

Benchmark requirement (tasks V4-T1 and V4-T7): on each synthetic set, divide the error of each centre by its reported uncertainty (section 8.3). For `x`, `y` and `r`, these values must have a standard deviation of 0.8 to 1.25 and a mean of −0.2 to +0.2. If not, the benchmark report tells the new value of `centre_sigma_floor_px`.

Cases that fail:

- **Ball images that overlap.** A slow ball (section 5: the images touch below 2 `R` / Δt), or a launch near a flash, gives one region with two or more ball images. Step 10 gives one observation for each image that it finds, with `merged` `true` and a larger uncertainty, or one observation for the region, or no observation. It fails when a saturated ball at rest overlaps a moving image: the overlap is 255, thus the edges inside are lost (study profile, 0.5 m: the moving image is not found, the ball at rest has an error of 3.1 px with an uncertainty of 3.2 px). Step 12 (version 1.5.0) fits the images of such a region together. Its limits: an image nearer than 0.4 ball diameters to another one gives no observation (except the brighter ball at rest), thus a chain with steps below 0.4 ball diameters (approximately 9.8 m/s with 1750 µs) gives no moving image; when the gates of step 12 refuse a region, the observations of step 10 stay with their faults (a rendered chain with steps of 0.3 ball diameters, 0.7 m: a step 10 centre 4.2 px wrong with an uncertainty of 1.05 px; a chain cut by the edge of the frame is always refused); the time (step 12).
- **A ball that the club head covers.** The edge is partly hidden. If `arc_deg` is less than 120 degrees, the detector gives no observation. If the ball region touches the club region, the two can become one region: step 11 finds a saturated ball in it (version 1.4.0), not a ball that is not saturated (124 of the 480 frames of the gate of step 11 still have no ball at rest).
- **A ball at the edge of the image.** As a covered ball.
- **A saturated ball before the impact.** The light of many flashes can make the image larger than the ball (blooming). The radius is then too large. The centre stays correct if the blooming is the same in all directions.
- **JPEG frames.** The compression changes the edges. The centre is less accurate. The shot record format tells the encoding of each frame.
- **Bright objects that do not move.** A second ball on the mat, the tee or a shoe can give a ball observation. The associate step rejects them.
- **A frame that is more than half bright.** The threshold is then above the ball images (capture app design, section 13).

#### 7.3.2 Club head (task V6-T1)

Detector version 1.3.0. This section is step 9 of section 7.3 (it replaces the centre of a region that is not a ball). The module `flopshot.analysis.detect.club` (`find_clubs`) runs after the balls of all the regions of the frame are known (in version 1.4.0 also the balls of step 11). The ball observations are the same as with version 1.2.0 (test `tests/test_analysis_detect_club.py`; version 1.4.0 adds the balls of step 11 after them). The club point is the centroid of the pixels of the head without the shaft and without the hosel (section 7.2). The box is the box of these pixels.

Steps (first values):

1. Background. The mat is lit by all the flashes: its grey level rises to the lower edge of the frame (study profile: 100 to 200 grey levels), above the threshold of the region stage. A dark part of a head (an iron face that is not lit, the hosel) is below that threshold. The background of each column of the frame is the lower convex hull of its grey levels (on the frame reduced 4 times): the grey level of the mat rises to the lower edge with an increasing slope, and an object adds a bump above it.
2. Club pixels: 15 grey levels or more above the background. A close with a disc of 0.4 × `r` (`r` the middle of the radius range of the context) joins small gaps.
3. The pixels within `r` + 2 px of each ball observation of the frame are not club pixels.
4. An opening with a disc of 0.8 × `r` (17 mm) removes the shaft (13 mm) and the hosel (13 mm to 15 mm). Each connected part of the opened pixels of 0.1 ball image (π `r`²) or more is a head part.
5. Shafts: each connected part of the pixels that the opening removed, with a length of 2 `r` or more and a length / width of 3 or more (second moments). Its lower end is the mean of its pixels in its lowest 4 rows.
6. A head part belongs to the shaft with the nearest lower end, if that end is within 3.5 `r` (75 mm: the hosel of an iron is 68 mm to 72 mm long and can be too dark for step 2). The parts of one shaft are one head image. Confidence: 0.6 with one shaft; 0.25 without a shaft (below 0.3: a frame without a club must give no club speed), and a head without a shaft is not given if its area is less than 1 ball image or if it is one round part (smaller / larger second moment 0.8 or more) of the size of a ball (a ball that the ball stage did not find); 0.1 for a part that touches the lower ends of two shafts or more within 0.35 `r` (head images that overlap: the detector does not separate them); 0.2 for a head that touches the edge of the frame (a part of the head is outside the frame). A part at the edge without a shaft is not given (the mat). The club step uses the observations with a confidence of 0.3 or more (setting `club_confidence_min`).

Frames without a club (sets `chips` and `difficult-round`, study profile, 0.6 m, full size, 8 frames; 4 sets without a club at the `ci` size, 32 frames): no observation of confidence 0.3 or more. The first version of 1.3.0 gave 17 observations of confidence 0.5 on 8 of 8 full-size frames and 35 on 22 of 32 `ci` frames (review of pull request #213, finding A1).

The split of two heads that overlap (the double exposure level of the plan) is not done: it was not attempted. The double level is visible on the rendered frames: the pixels of 2 overlapping head silhouettes are not saturated (0.2 % to 1.7 % at 255) and their median grey level is 140 against 97 for 1 head (club-cover, 0.5 m, camera A), 60 against 36 at 0.7 m; only 3 heads on top of each other near the ball saturate (review of pull request #213, finding A3).

Measured (`flopshot.synth`, full size, 30 shots of each set, profile and distance; the metric of `tests/test_analysis_detect_club.py`). A case is a record and a camera where the reference point of the club (the point of the face that touches the ball, `truth.json` `objects.club`) of the last 2 flashes before the impact is in the frame. Found: 2 observations with a confidence of 0.3 or more behind the ball at rest; the nearest is the last flash before the impact. e = (det_k − det_k−1) − (truth_k − truth_k−1); σ_p = RMS(|e|) / √2. Along: the part of e along the motion. σ_p compares image displacements with the image displacement of the reference point: it is not a measure of the error of the club speed. A rigid point of the head at another depth has another image displacement also when its 3D speed is correct (the review of pull request #213: the leading edge in the placement of the study gives σ_p 13.2 px and 5.6 px but a stereo speed error of −0.7 % to +0.2 %). The stereo speed of the detected pairs is the measure of the speed error.

| Set, profile, distance | Camera A: found, σ_p, along mean | Camera B: found, σ_p, along mean |
| --- | --- | --- |
| club-cover, study, 0.5 m | 14 of 30, 28.8 px, −6.3 px | 11 of 30, 9.4 px, +12.8 px |
| club-cover, study, 0.7 m | 10 of 30, 8.4 px, +11.1 px | 9 of 30, 15.7 px, +13.0 px |
| club-cover, study-7, 0.5 m | 14 of 30, 37.0 px, −13.8 px | 12 of 30, 64.3 px, +41.6 px |
| club-cover, study-7, 0.7 m | 12 of 30, 10.2 px, +13.4 px | 10 of 30, 39.9 px, +27.0 px |
| two-images, study, 0.5 m | 1 of 19, 7.7 px | 0 of 21 |
| two-images, study, 0.7 m | 1 of 19, 5.3 px | 0 of 30 |
| two-images, study-7, 0.5 m | 0 of 11 | 0 of 14 |
| two-images, study-7, 0.7 m | 0 of 10 | 0 of 30 |

The targets of the task (95 % found; σ_p 2.4 px or less, goal 1.7 px) are not met. The causes:

1. **The club point of a region is not the image of one point of the head, and its error depends on the placement of the cameras.** The face of the head is approximately along the line of sight of the cameras (the toe points to the cameras): the parts of a driver head are 0.42 m to 0.50 m from camera A at 0.5 m. An image displacement is proportional to 1 / depth, thus it changes by ±10 % over the head. With the exact silhouettes of the club model (ray cast, no render, the head wholly in the frame, 16 shots), the centroid of the head gives σ_p 10.3 px (camera A) and 5.3 px (camera B) at 0.5 m, 5.1 px and 3.6 px at 0.7 m (club-cover, study; study-7 the same within 1 px). The stereo speed from the exact centroids (the measurement of the review of pull request #213, finding A2):

   | Set (placement) | Driver | Iron | Wedge |
   | --- | --- | --- | --- |
   | club-cover (camera A 0.20 m behind the ball) | +7.1 % to +8.2 % | approximately +0.7 % | approximately 0 % |
   | two-images (the placement of the study) | −0.4 % to +1.7 % | +0.5 % to +2.0 % | +0.4 % to +2.8 % |

   In club-cover, camera A is behind the face plane and camera B in front of it: the two cameras see different sides of the head, thus their centroids are images of different points and the stereo speed of a driver is 7 % to 8 % too high. With both cameras in front of the face plane (two-images) the error is small. These numbers are for the solids of the simulator (a box face, an ellipsoid body), not for real club heads.
2. **Driver heads overlap.** The heads move 44 mm to 92 mm between two flashes; a driver head is 110 mm long along the motion. The detector gives one merged observation (confidence 0.1), thus no driver case is found. The split of overlapping heads was not attempted (see above).
3. **The head before the last one is outside the frame (set two-images).** With 6 or 5 flashes before the impact, the head of flash k − 1 is 60 mm to 90 mm behind the head of flash k and is cut by the left edge of the frame in most cases (with exact silhouettes: all cases of camera A at 0.5 m). The detector gives confidence 0.2 to a head at the edge.
4. **Dark parts of the head in front of the mat.** A face that the strobe does not light (camera B, irons) is darker than the mat behind it: it is not a club pixel. The centroid is then the centroid of the lit parts. The found irons and wedges have an along error of +10 px to +15 px (+7 % to +10 %).
5. **The order of the contract does not separate a head in the contact phase.** In the set club-cover the first flash after the impact is 20 µs to 700 µs after it: that head is also behind the centre of the ball at rest and is nearer than the head of flash k. Pairs by the truth flash give σ_p 7 px to 19 px where the order gives up to 64 px.

The stereo speed from the found pairs of the irons and wedges of club-cover, with the pairs of the truth flash: median |error| 1.0 % (study, 0.5 m, 6 of 7 within 3 %), 0.5 % (study-7, 0.5 m, 8 of 8), 4.3 % and 6.1 % at 0.7 m (2 of 9 each). With the order of the contract: 4 of 9, 2 of 9, 6 of 10 and 0 of 10 within 3 %.

What a club point for 3 % needs (open item, decision of the owner): a point that is the image of the same point of the head in the two cameras and in the two flashes, for example the centre of the face (the intersection of the diagonals of the outline of the face is the exact image of its centre), or the fit of a model of the head to the image (also for heads that overlap); and a selection of the flashes before the impact that does not use the distance from the ball alone (the contact phase, item 5).

Time of one full frame (48 frames of these sets, the same computer, the best of 2 runs): version 1.2.0 mean 1.10 s, version 1.3.0 mean 1.30 s (+18.6 %); the median of the ratio for each frame is +24.6 %, the largest +107 % (a frame with few regions, where the club step is most of the time).

### 7.4 Other detectors

- **Trained detector (Vision 11).** It obeys the same interface and gives the same types. The circle fit stays as its last step. A setting selects the detector by its name. The benchmark decides which detector is the default (task V11-T4).
- **Image label detector.** It reads the image labels of `annotations.json` for the frame and gives them as observations, with `confidence` 1 for a label with the source `human`. The benchmark uses it to measure the steps after the detect step without the errors of the detector. The analysis in the app does not use it.
- **Image labels from the detector.** The labelling tool (task V9-T3) writes the observations of the first detector as image labels with the source `finder`. The geometry is the same, thus no conversion is necessary. An observation with `merged` `true` does not become a ball circle. It becomes the image tag `balls_overlap` (shot record format, section 5.9).

## 8. Steps of the analysis

Each step is a function without state. It gets its input as arguments and gives its output as a return value. Thus a test can give a step a known input without images. Section 12.1 gives the module of each step.

### 8.1 Step 1: detect

| Item | Value |
| --- | --- |
| Input | For each camera and each frame of the record: the image and a `DetectContext` (section 7.1) |
| Output | One `FrameDetections` for each camera and frame (section 7.2) |
| Method | The detector of the settings (section 7.3, 7.4). A frame with `status` `"missing"` or `"error"` in the record gives `FrameDetections` with `status` `"no_image"`, without a call to the detector. |
| Cases that fail | Section 7.3 |

### 8.2 Step 2: associate

| Item | Value |
| --- | --- |
| Input | All the `FrameDetections` of the record, the flashes (section 6.3), the camera calibration (or `None`), the tee zones (a hint), the radar ball speed and its uncertainty (a hint, or `None`), the impact time from the microphone (a hint, or `None`: `mic_us` of the controller record minus `sound_delay_us`), the session calibration (a hint, or `None`), the image size of each camera, `AnalysisSettings` |
| Output | `Association` |
| Code | `flopshot.analysis.associate`: `associate(...)`; `record_flashes(record)` makes the flashes of section 6.3; `impact_from_microphone(record, sound_delay_us)` makes the impact time |

`BallImage`: one ball observation with its place in the shot.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `obs` | `BallObservation` | - | The observation |
| `at_rest` | bool | - | `true` for the ball before the impact. It does not move and gets the light of each flash before the impact. It has no flash number. `annotations.json` uses the same name (shot record format, section 5.9). |
| `flash` | int or `None` | - | The flash number (section 6.3). `None` if `at_rest` is `true`. |
| `t_us` | float or `None` | µs | The time of the image (`Flash.t_us`). `None` if `at_rest` is `true`. |

`StereoPair`: the images of one flash in the two cameras.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `frame`, `flash` | int, int | - | The flash |
| `t_us` | float | µs | The time of the images |
| `a`, `b` | `BallImage` | - | The image in camera A and in camera B |
| `epipolar_px` | float | px | The distance of the centre in camera B from the epipolar line of the centre in camera A |

`ClubImage`: one club observation with its flash.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `obs` | `ClubObservation` | - | The observation |
| `flash` | int or `None` | - | The flash number, or `None` if the step cannot tell it |
| `t_us` | float or `None` | µs | The time of the image |

`Association`:

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `flashes` | tuple of `Flash` | - | All the flashes of the record |
| `at_rest` | dict of camera to `BallImage` or `None` | - | The ball before the impact in each camera |
| `flashes_at_rest` | int or `None` | - | The approximate number of flashes before the impact (`k` in section 5). `None` if not known. |
| `flashes_at_rest_range` | (int, int) or `None` | - | The range of `flashes_at_rest` that the evidence permits (method, step 6). The two values are equal if the count is exact. Use the range, not the count, if they differ (saturated ball at rest, a ratio between two integers, the cameras do not agree). |
| `moving` | dict of camera to tuple of `BallImage` | - | The images of the ball that moves, in the sequence of the flashes |
| `pairs` | tuple of `StereoPair` | - | The flashes with an image in the two cameras that pass the epipolar check |
| `club` | dict of camera to tuple of `ClubImage` | - | The club head images |
| `rejected` | tuple of `BallObservation` | - | The ball observations that the step did not use. The review queue (task V9-T4) can show them. |
| `ambiguous` | bool | - | `true` if the flash numbers can be wrong: two assignments were almost equally good, or the evidence does not fix the numbers (method, step 5) |
| `reasons` | tuple of str | - | Why `ambiguous` is `true` (empty if not): `rival`, `no-line`, `no-launch`, `launch-at-flash`, `unused-on-path`, `search-limit`, `hint-conflict` (method, step 5) |
| `rivals` | tuple of `Association` | - | Issue #231: the rival assignments of the reason `rival` (method, step 5). Each is the association with the flash numbers of one rival (the other frames as selected), without `flashes_at_rest` and without rivals. The quality step fits them (section 8.8). Empty without a rival, or with more than `rival_check_max` (6) rivals. |
| `rivals_complete` | bool | - | `false` if step 5 found more than `rival_check_max` rivals: `rivals` is then empty and not complete |

Method (task V4-T2, with the fixes of the review of pull request #174). All thresholds are in `AnalysisSettings` (`flopshot.analysis.settings`, version 0.2.1: the use of the merged observations of detector 1.2.0). Each frame (camera trigger) is associated alone, with its own flashes.

1. **Ball at rest.** In each camera, a ball observation is a candidate for the ball at rest if one or more of these conditions are true:
   - Its `brightness` is 1.5 times or more the median `brightness` of the other ball observations of the frame.
   - Its `saturated_fraction` is more than 0.3.
   - Its centre is in the tee zone.

   - It is `merged` (a ball image of a region with more than one ball image, section 7.3 step 10).

   An observation with the brightness condition gets the light of more than one flash: it is never a moving image. A `merged` observation can be the ball at rest or a moving image: detector 1.2.0 gives one circle for each ball image of a region (the ball at rest and the first image after the impact, two images that touch, a ball image and a round object), each with a larger uncertainty (the merged part 0.02 × `r`). The brightness of a merged observation includes the light of the overlap with the other images: if another observation overlaps it, the brightness condition does not make it a ball at rest only. For each line of step 3, the ball at rest is an observation that is not in the line, near the start of the line (the line of sight passes within 3 ball radii of the fitted movement), at a time before the first image, with a radius of 0.75 to 1.5 times the radius of the first image. The candidates come first, then the one nearest to the start of the line. An observation that is not a candidate is not the ball at rest if the fitted movement passes it at the time of a flash (it is a moving image). If the hints tell the place of the ball at rest, they limit it: with a tee zone, the centre of the ball at rest is in the zone or less than 0.5 of its radius outside it; with the session calibration, its height above the mat is 18 mm to 70 mm (within 3 sigma of its position). A moving image some radii along the path, or a static round object away from the tee, is then not the ball at rest. The time at which the fitted movement passes the ball at rest is the launch time. The other ball observations go to `rejected`.
2. **Line of the moving ball.** The images of the moving ball are on a line. For a right-handed player the ball image goes to the right ([the coordinate frames document](vision-frames.md), section 12). If the cameras are turned toward each other (study profile), the spaces between the images are not in proportion to the time differences. Thus the step tests a line in 3D. Each image gives a line of sight and a distance from its radius. The inversion of the circle is exact, also with lens distortion (`geometry.sphere_from_circles` is the inverse of `geometry.sphere_circles` to below 0.001 px). The step fits a straight movement with the nominal gravity. The weight is precise across the line of sight (`centre_sigma_px`, floor 0.25 px) and weak along it (`r_sigma_px`, floor 0.25 px). The fit uses the flash times (the intervals can be different).
3. **Search.** The candidates are the ball observations (merged ones too), maximum 16 (the highest `confidence`), sorted by `x`. A merged observation has its larger uncertainty in the fit. A depth-first search adds one image at a time, with increasing `x` and increasing flash numbers. The fit is updated at each step (recursive least squares). A branch stops if the chi-square of the new image against the line (with the uncertainty of the line) is more than 25, if the flash numbers jump by more than 3, or if it skips an image that fits a skipped flash. Other conditions: the radii of consecutive images agree within a factor of 1.3; the speed is 3 m/s to 90 m/s; the direction is within 45 degrees of the expected direction; the residual sqrt(chi-square / (3N − 6)) is 3 or less. A line that another image extends is not a result. The score of a line is (residual) − 2 × (number of images). The search stops at 900 nodes, and step 5 evaluates 500 lines at most (settings 0.5.2; 400 and 300 before). If a limit stops the work, the result is `ambiguous` (`search-limit`). Perfect detections (the fuzz of `tests/associate_rig.py`, 2640 searches for each profile) need up to 355 nodes and 232 lines with 7 flashes, and up to 539 nodes and 316 lines with the 8 flashes of the study profile (140 lines with one circle for each region; the larger uncertainty of the merged circles lets more lines fit). With the old limits 2.4 % of the searches of the 8-flash pattern stopped (`search-limit`). 16 equal images on one image line (8 or 16 flashes) take 0.35 s to 0.40 s (development PC): the search stops at its limit early. This is not the worst case. The review of pull request #187 searched for the slowest input with a probe: 5 to 12 equal images between the ball at rest and the last image of a study shot at 0.5 m, on the image line of the path or scattered 2 radii across it, with each hint. With 8 to 10 candidates on the image line or in a cloud near the path, the search completes under 900 nodes and step 5 then evaluates up to 500 lines. 9 images on the line with the session calibration take 1.03 s to 1.11 s, 8 to 9 images in a cloud 0.65 s to 1.02 s (development PC; 0.2 s with the limits 400 and 300). Thus the larger limits raised the time of the step on such input from about 0.2 s to about 1 s. All these results are `ambiguous`. The live target of the whole analysis is 2 s (section 12.3), and `analyse_record` already takes up to 2.56 s at 0.5 m on rendered records (section 9.10): a frame like this uses half of the target in the associate step alone, and the shot goes above the target. Smaller limits or a time limit of the step are a decision for the owner. `tests/test_analysis_associate.py` checks the two inputs (9 images on the line, 9 images in a cloud) against 4 s (a margin for a loaded test machine) and checks the flag. The larger limits also change results on harder input (the fuzz of the review: 1020 shots for each profile with missed images, 2 to 3 false detections and club boxes). On the study profile 92 shots go from flagged to correct and 1 shot goes from flagged (`search-limit`) to a wrong result without the flag: all flash numbers shifted by one (one missed image in each camera, 3 false detections, the last image missed in the two cameras). The fit finds that shot (`launch_outside_window`): the speed and the launch time are `estimated`; the VLA and the HLA are `measured` and correct (a shift does not change the path). On `study-7` 20 shots go from flagged to correct, on the profile `default` nothing changes.
4. **Two images.** Two images give no residual. The conditions of step 3 apply. A ball at rest counts as one more image (score − 2).
5. **Evaluation and decision.** For each camera the step evaluates the best lines, each with its ball at rest, and keeps the 30 best. It also keeps up to 6 hypotheses with one moving image and a ball at rest, and "no line". The parts of the score of one camera:
   - A flash after the first image without an image adds 3, unless a fact explains it: the predicted circle is outside the image or within 2 radii of its edge, it overlaps another ball observation or a merged region, or it is in the box of a region that can hide a ball image (`FrameDetections.occluders`: the first detector gives the box of each region without a ball of 2 ball images or more, the rule of the club head of detector 1.2.0; the pipeline gives these boxes to the associate step, not the club observations of section 7.3.2). Thus the ball values do not depend on the club head detector. With the club observations of detector 1.3.0 as boxes, 7 ball values of the `ci` sets with a club became wrong `estimated` values; with only the club observations of 0.3 or more, a ball image that a leg of the player hides counted as missing and ball values changed on frames without a club (integration of Vision 6 and its review, J4). The club images of the association (step 8) are the club observations of `club_confidence_min` or more. An unused image that fits the predicted position is not an explanation (it is an image that the line does not use).
   - Each unused image on the path adds 3 (more than the weight 2 of one image of the line): an image whose position fits the path (chi-square 25 or less) after the launch, in this camera or in the other camera, or before the launch (the ball was at rest there: it can be the true ball at rest). Without a ball at rest, an image on the path before the first image counts too (it can be the ball at rest that the hypothesis leaves).
   - The brightness of the ball at rest gives the number of flashes at rest: (brightness of the ball at rest) / (brightness of the first moving image) ± 0.5 (a lower limit only if saturated). The number from the launch time is a range. The launch time has an uncertainty (a quarter radius of movement), and a moving image less than one radius from the ball at rest (merged or not), or in a merged region (2.2 radii), adds its flash. If the two ranges do not overlap, each flash of difference adds 3. This is equal to the penalty of a missed image: the two causes are equally probable. Merged circles (detector 1.2.0): if moving images of the line overlap the ball at rest, the detector found them as separate circles. Then the ratio is reduced by their light in the circle of the ball at rest (the part of its area that each covers), and only a flash near the launch, or in the region without an image of the line, can add to the range. The reference brightness is the first moving image that is not merged (an overlap adds light to a merged one). A saturated ball at rest gives a lower limit; if the first moving image is not saturated and the saturated part of the ball at rest minus the overlap is more than 0.05, the lower limit is 2 flashes (one flash does not saturate a moving image).

   The step then decides the two cameras together (all combinations of the hypotheses of the two cameras):
   - The launch window: the launch time of a ball at rest. Without a ball at rest, a window from the hints: the tee zone (the path passes the zone), the session calibration (the height of the path above the mat is 18 mm to 70 mm), the impact time of the microphone (launch = impact + 225 µs, ± 600 µs). With a ball at rest, a launch outside the window of the microphone adds 3.
   - The launch times of the two cameras differ by more than half the shortest interval: + 3. A first image at or before the launch: + 3. A flash after the launch and before the first image without an image and without an explanation adds 3; the first such flash adds 0.5 (once for the two cameras: the club head or the region of the ball at rest can hide it).
   - Each pair of step 7 that passes gives −1, each pair that fails gives +3 (the balls at rest are a pair too). The movements of the two cameras must agree (chi-square 100 or less of the difference of the two lines, or of a line and one image in the unit frame), else + 6.

   The step selects the combination with the lowest score. **Ambiguous.** The step sets `ambiguous` and gives the reasons (`Association.reasons`) in these cases:
   - `rival`: another combination that gives other flash numbers to the same images is 1 or less worse. If a flash is at the limit of the ball at rest (at the launch, or at the edge of its region), the margin is 1 + 3: one more missed image is then almost as probable. Then the radar speed (with its uncertainty: ≥ radar − 3 sigma; the side radar measures a part of the speed) removes slower combinations; of the rest the lowest score (equal within 0.001), then consecutive flash numbers, then with a ball at rest the fewest flashes at rest (the lowest first flash number: a saturated ball at rest gives a lower limit only), without a ball at rest the later flash numbers. The radar never clears `ambiguous`. The step gives the other combinations of this group that give other flash numbers to the same images (also the ones that the radar removed) in `Association.rivals` (issue #231); the quality step fits them (section 8.8).
   - `no-line`: one moving image in each camera (no speed).
   - `no-launch`: no ball at rest and no hint for the launch window. Then nothing fixes the first flash number.
   - `launch-at-flash`: the launch is within 0.1 interval of a flash that has a moving image, unless in a camera the image of that flash is a separate circle a quarter radius or more from the ball at rest (the ball moved before that flash). Also without a ball at rest: a labelled flash is in the launch window of the hints (the image can be the ball at rest lit by that flash; with one flash at rest it has the brightness of a moving image).
   - `hint-conflict`: the launch time of the ball at rest is outside the window of the microphone (the ball at rest or the impact time is not right).
   - `unused-on-path`: the selected combination leaves an image on the path.
   - `search-limit`: step 3 or step 5 stopped at its limit.
6. **Flashes at rest.** `flashes_at_rest` = round(brightness of the ball at rest / brightness of the first moving image), limited to 0 to (number of flashes − number of moving images), from camera A, else from camera B. The first moving image is the nearest to the ball at rest: the light of the strobe falls along the path (on rendered study frames at 0.7 m from 80 to 50 over four images), so the median of the moving images gave a ratio of 2.5 for 2 flashes and the count 3. The first image that is not merged is used (an overlap adds light). `flashes_at_rest_range` gives the counts that the evidence permits: one value if the ratio is within 0.3 of an integer (`rest_count_tolerance`); the two integers around the ratio if not; from round down (1 or more; 2 or more if the first moving image is not saturated, as in step 5) to the largest count if the ball at rest is saturated (a lower limit only; `flashes_at_rest` is then the ratio rounded up after less 0.3, and at least the lower limit: on rendered study frames at 0.5 m the saturated ball at rest of 2 flashes gives ratios of 1.4 to 1.9); the union of the two cameras. For a merged region: the number of flashes before the launch time. Without a ball at rest: the number of flashes before the launch window, if no flash is in the window; else `None`. A count from the launch time or from the flash numbers (merged region, launch window) has the range ± 1 if the result is `ambiguous` (the flash numbers can be wrong).
7. **Pairs.** For each flash with an image in the two cameras, the step calculates `epipolar_px` from the lines of sight of step 2 (`geometry.epipolar_distance_px`). The pair passes if `epipolar_px` is 2 px or less. Without a camera calibration, or with a calibration of another image size, the step uses the default lens (section 11.4) and makes no pairs.
8. **Club images.** The club observations of each camera are sorted along the movement. The last club image gets the last flash number, the one before it the flash number before, and so on. Club images that overlap get `flash` `None`.

The microphone, the tee zone and the session calibration as hints of the launch time are additions of task V4-T2 (decisions for the owner).

**Results with perfect detections** (`tests/associate_rig.py`: the circles of the synthetic truth, 0.25 px noise). The table below is the measurement of settings 0.2.0 with the rig of detector 1.1.0 (a moving image that overlaps the ball at rest is in one merged circle with it); the table after it gives the conditions measured again with settings 0.2.1. The shots cover the range of the design: speed 20 m/s to 80 m/s, VLA 0 to 40 degrees, HLA −8 to 8 degrees, 0.5 m to 0.7 m, 1 to 3 flashes at rest, the launch at any time (one shot in five at the time of a flash). 1000 shots for each condition (seed 101). Correct: all labels right, no flag. Flagged: `ambiguous` (the labels can be right). None: no label. Silent: a wrong label without the flag.

| Missed images (or hint without the ball at rest) | Study: correct / flagged / none / silent | Default: correct / flagged / none / silent |
| --- | --- | --- |
| none | 888 / 112 / 0 / 0 | 324 / 635 / 41 / 0 |
| one in camera A | 820 / 180 / 0 / 0 | 288 / 668 / 44 / 0 |
| one in camera B | 840 / 160 / 0 / 0 | 302 / 659 / 39 / 0 |
| one in each camera | 764 / 234 / 0 / 2 | 0 / 802 / 198 / 0 |
| two in camera B | 756 / 244 / 0 / 0 | 171 / 788 / 41 / 0 |
| two in each camera | 410 / 572 / 5 / 13 | 0 / 0 / 1000 / 0 |
| the first image after the impact in both cameras | 588 / 412 / 0 / 0 | 0 / 961 / 39 / 0 |
| no ball at rest, no hint | 0 / 1000 / 0 / 0 | 0 / 372 / 628 / 0 |
| no ball at rest, impact time (launch − 225 µs ± 300 µs) | 395 / 605 / 0 / 0 | 130 / 254 / 616 / 0 |
| no ball at rest, tee zone | 357 / 643 / 0 / 0 | 338 / 56 / 606 / 0 |
| no ball at rest, session calibration | 334 / 666 / 0 / 0 | 12 / 360 / 628 / 0 |

Settings 0.2.1, the same shots (seed 101, study profile). Rig 1.2.0: a moving image that overlaps the ball at rest by less than 0.55 of the diameter is a separate merged circle (sigma + 0.02 × `r`, the brightness with the light of the overlap); a larger overlap gives one merged circle. Rig 1.1.0: the model of the table above.

| Missed images | Rig 1.2.0: correct / flagged / none / silent | Rig 1.1.0: correct / flagged / none / silent |
| --- | --- | --- |
| none | 886 / 114 / 0 / 0 | 888 / 112 / 0 / 0 |
| one in each camera | 770 / 228 / 0 / 2 | 765 / 233 / 0 / 2 |
| two in each camera | 507 / 467 / 15 / 11 | 426 / 557 / 4 / 13 |

Silent wrong results remain only when images are missed in both cameras: 2 in 1000 with one missed image in each camera and 11 in 1000 (rig 1.2.0) with two missed images in each camera. The 2 silent shots with one missed image in each camera have the launch near a flash (a shift of the flash numbers by one). Before the fixes the reviewer found silent wrong results also with perfect detections.

The silent cases with two missed images in each camera are aliases. For example images of the flashes 3 and 5 are left in each camera: flashes 2 and 3 at two times the speed explain them with fewer missed images. The data cannot tell the two cases apart; a larger margin for lines of two images flags most shots of the profile `default`.

**Results on rendered frames** (detector 1.2.0, settings 0.2.1, the shots of the `ci` size of `full-driver` and `full-wedges`, `tests/test_analysis_associate_synth.py`). A cell is "correct labels / ball images", and the flag with its reasons. No case gives a wrong label without the flag. With the impact time of the microphone (225 µs before the launch) the cases that are flagged without it:

| Profile | Distance | Shot | Scale 0.25 | Full size | With the impact time: scale 0.25 / full size |
| --- | --- | --- | --- | --- | --- |
| default | 0.5 m | driver-56 | 6/6 | 6/6 | - |
| default | 0.5 m | driver-60 | 5/5 | 6/6 | - |
| default | 0.5 m | wedge-40 | 6/6 | 6/6 | - |
| default | 0.5 m | wedge-28 | 3/3, flagged (`unused-on-path`) | 6/6 | 3/3, flagged (`unused-on-path`) / - |
| default | 0.7 m | driver-56 | 6/6 | 6/6 | - |
| default | 0.7 m | driver-60 | 5/5 (detector 1.5.0 and before: 6/6, flagged (`unused-on-path`), with a third circle in the region of the ball at rest; section 7.3 step 10) | 6/6 | - |
| default | 0.7 m | wedge-40 | 6/6 | 6/6 | - |
| default | 0.7 m | wedge-28 | 2/2, flagged (`rival`, `no-line`, `no-launch`) | 6/6 | 2/2, flagged (`rival`, `no-line`) / - |
| study | 0.5 m | driver-56 | 8/8, flagged (`rival`) | 8/8, flagged (`rival`) | 8/8 / 8/8 |
| study | 0.5 m | driver-60 | 9/9, flagged (`rival`) | 9/9, flagged (`rival`) | 9/9 / 9/9 |
| study | 0.5 m | wedge-40 | 12/12 | 12/12 | - |
| study | 0.5 m | wedge-28 | 11/11 | 12/12 | - |
| study | 0.7 m | driver-56 | 11/11 | 11/11 | - |
| study | 0.7 m | driver-60 | 11/11 | 12/12 | - |
| study | 0.7 m | wedge-40 | 12/12 | 12/12 | - |
| study | 0.7 m | wedge-28 | 12/12 | 12/12 | - |

The render and the detector take 0.3 s to 0.7 s for each shot at the scale 0.25 and 1.4 s to 3.6 s at the full size.

`flashes_at_rest` on the rendered study records of the five full-swing sessions (detector 1.2.0, full size, 2 flashes at rest each, 100 records at each distance). At 0.7 m: 98 give 2 (range 2 to 2); wedges 12 gives 1 with the flag and the range 0 to 2; wedges 8 and 19 give `None` (no ball at rest found, flagged). The median of the moving images gave 3 without a flag on driver 6 and 19 and woods 8. At 0.5 m: the ball at rest is saturated; 95 give 2 (the range has no upper limit, or a merged region with the flag gives 1 to 3); irons 3 and 19 and wedges 12 give 1 with the flag and the range 0 to 2; wedges 8 and 19 give `None`. The range holds the true count in all 200 records.

The study profile at 0.5 m works on rendered frames. Detector 1.2.0 finds the ball at rest in front of the bright mat in the two cameras for the four shots, at the scale 0.25 and at the full size. The wedges get all the labels right without a flag. The drivers get all the labels right with the flag `rival`: their ball at rest is saturated, thus its brightness gives a lower limit of the flashes at rest only, and the last images are outside the image. Then the flash numbers shifted by one are equally good. The impact time of the microphone removes the shift: all four shots correct without a flag.

The profile `default` with a slow ball or a launch just after the first flash (driver-60, wedge-28): detector 1.2.0 gives a merged circle for the ball at rest and for the first image after the impact. The step uses the merged image as a moving image. At the full size all 8 shots are correct without a flag. At the scale 0.25 three shots keep a flag: an extra circle in the region of the ball at rest (default 0.7 m driver-60), or images that the detector does not find at that scale (wedge-28).

On the sets `difficult-round`, `club-cover` and `two-images` (16 shots of the `ci` size, both profiles, 0.5 m and 0.7 m, full size) the step gives no wrong label without the flag. No club observation and no static object gets a flash number without the flag (two objects are used, both with the flag). Detection of the two cameras: 0.2 s to 3.0 s for each shot; association: 1 ms to 31 ms, and up to 0.4 s with the spheres of `difficult-round` (study profile).

Cases that fail (and how the step reports them):

- Ball images that overlap (a slow ball): detector 1.2.0 gives a merged circle for each, with a larger uncertainty; the step uses them. If the detector does not separate them (centres less than about 0.45 radius apart), too few separate images: no label, or `no-line`. Quality flag `few_ball_images` or `ball_not_found`.
- A saturated ball at rest and the last images outside the image (study profile, drivers at 0.5 m): the flash numbers shifted by one are equally good. `rival`; the impact time of the microphone removes the shift.
- The club head covers ball images: missing images; an alias with other flash numbers can then be better. Flag `rival` if it is almost as good; else a silent wrong result is possible (see the table: two missed images in each camera). Quality flag `club_overlap`.
- A bright object on the path of the ball by chance: an unused image on the path sets `unused-on-path`; an object used in the line gives a larger fit residual (section 8.4) if there are 4 or more positions.
- No ball at rest (all the flashes after the launch, or the detector does not find it): the hints give the launch window; without a hint `no-launch`. The analysis has no `p0_unit` from the image (section 8.4).
- The launch at the time of a flash: the brightness cannot tell if that flash lit the ball at rest. The margin of step 5 grows (`rival`), or `launch-at-flash`.
- A camera without a frame: no pairs. Quality flag `one_camera`.

### 8.3 Step 3: position

| Item | Value |
| --- | --- |
| Input | The `Association`, the camera calibration (or `None`), the session calibration (or `None`: for `t_unit_cam_b` and `p_fixture_m`), the image size of each camera, `AnalysisSettings` |
| Output | `BallPositions` |
| Code | `flopshot.analysis.position`: `position(association, calibration, session_calibration, image_sizes=..., settings=...)`. The geometry is in `flopshot.analysis.geometry`: `triangulate_circles`, `radius_points`, `ball_circles`. |

`BallPosition`:

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `flash` | int or `None` | - | The flash number. `None` for the ball at rest. |
| `t_us` | float or `None` | µs | The time of the position. `None` for the ball at rest. |
| `p_unit_m` | `Vec3` | m | The centre of the ball in the unit frame |
| `p_unit_cov` | `Mat3` | m² | The covariance of `p_unit_m` |
| `method` | text | - | `"stereo"` (two cameras) or `"radius"` (one camera, the depth from the radius of the ball image). These names are also the values of `method` in `analysis.json`. |
| `reprojection_px` | float or `None` | px | The RMS reprojection error of a stereo position: the root of the mean over the two cameras of the squared distance between the observed centre and the centre of the circle that the position gives. `None` for the method `"radius"`. |
| `frame` | int | - | The frame of the images (added by task V4-T3) |
| `images` | dict of camera to `BallImage` | - | The ball images that the position uses (added by task V4-T3). The quality step uses them (for example `saturated`). |
| `reprojection_chi2` | float or `None` | - | The sum of the squared normalised centre residuals (`x` and `y` of the two cameras, each divided by its `σ` of step 4). A chi-square with 1 degree of freedom. `None` for the method `"radius"`. Added by task V4-T3. |
| `radius_residual_px` | dict of camera to float | px | The observed radius less the radius that the stereo position gives. The stereo position does not use the radius, thus this is a free check of the radius against the distance. Empty for the method `"radius"`. Added by task V4-T3. |
| `radius_chi2` | float or `None` | - | The sum over the two cameras of (`radius_residual_px` / `σ` of `r`)². `None` for the method `"radius"`. Added by task V4-T3. |
| `radius_contradiction` | bool | - | `true` if `radius_chi2` is more than `radius_chi2_max` (13.82: a chi-square of 2 degrees of freedom with the probability 0.001 above it). The radii contradict the distance of the stereo position: for example a wrong pair with a small reprojection error, or a saturated ball image. A marker for the quality step; the step keeps the position. Always `false` for the method `"radius"`. Added by the review of task V4-T3. Until detector 1.5.0 its most frequent cause was a ball image that the edge of the frame cuts (the circle of step 5, 6 px to 11 px wrong); detector 1.6.0 corrects this in the detector (section 7.3 step 6b), and the marker did not occur on a moving position in the 2400 shots of the benchmark of analysis 0.7.0. The radius of a cut image has the part of the cut in its uncertainty (step 7). |

`BallPositions`:

| Field | Type | Meaning |
| --- | --- | --- |
| `moving` | tuple of `BallPosition` | One position for each flash of the moving ball, in the sequence of the flashes |
| `at_rest` | `BallAtRest` or `None` | The ball before the impact (below). The first version always gives a `BallAtRest`; its status is `none` if no camera found the ball at rest. |
| `method` | text | `"stereo"`, `"radius"` or `"none"`: the method of the positions in `moving` |
| `radius_camera` | text or `None` | The camera of the radius method |
| `unused` | tuple of `BallPosition` | The positions that `moving` does not contain: the radius positions of the ball images without a stereo position, and with the method `"radius"` the positions of the other camera and a single stereo position. The fit does not use them. Added by task V4-T3. |
| `failures` | tuple of `PositionFailure` | The ball images and pairs that gave no position (cases that fail, below). Added by task V4-T3. |
| `nominal_lens` | bool | `true` if the camera calibration does not apply to the two cameras (no camera calibration, or a calibration of another image size for one camera, section 11.4). Then only camera A gives positions, and a camera without a calibration has the default lens of section 11.4 (the name of the field is from the time of the nominal lens). Added by task V4-T3. |
| `too_few_positions` | bool | `true` if `moving` has fewer than 2 positions: the fit cannot give a velocity. The step keeps a single radius position in `moving` (method `"radius"`). Added by the review of task V4-T3. |
| `ambiguous`, `ambiguous_reasons` | bool, tuple of text | `ambiguous` and `reasons` of the `Association`, carried so that the later steps cannot lose them. Added by the review of task V4-T3. |

`PositionFailure` (added by task V4-T3): `frame`, `flash` (`None` for the ball at rest), `cameras` (`("a", "b")` for a pair) and `reason`: `non_finite`, `parallel`, `behind_camera`, `reprojection`, `no_pose`, and (added by the review of task V4-T3) `no_lens`, `outside_image`, `large_sigma`, `out_of_range`, `no_flash` or `duplicate` (cases that fail, below).

`BallAtRest`: the ball before the impact. `analysis.json` keeps it in the object `ball_at_rest` (section 8.9).

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `p_unit_m` | `Vec3` or `None` | m | The centre of the ball in the unit frame. It is `p0_unit` of [the coordinate frames document](vision-frames.md), section 7. `None` if the status is `none`. |
| `p_unit_cov` | `Mat3` or `None` | m² | Its covariance. The file keeps one value: `uncertainty_m` = the square root of the largest eigenvalue of `p_unit_cov` (the property `uncertainty_m` of the type). `None` if the status is `none`. |
| `p_fixture_m` | `Vec3` or `None` | m | The same point in the fixture frame: `R_unit_fixtureᵀ · (p_unit_m − t_unit_fixture)`. `None` without a session calibration. |
| `status` | text | - | `measured` for the method `"stereo"`, `estimated` for the method `"radius"`, `none` if no camera found the ball at rest or no position was possible |
| `method` | text or `None` | - | `"stereo"` or `"radius"`. `None` if the status is `none`. |
| `circles` | dict of camera to `Circle` or `None` | px | The ball circle (`x`, `y`, `r`) in each camera |
| `flashes_at_rest` | int or `None` | - | From the associate step. Not in the file. |
| `reprojection_px`, `radius_residual_px`, `radius_contradiction` | as `BallPosition` | px | The residuals of the position and the marker (added by task V4-T3 and its review). Not in the file. |

Method (first version, task V4-T3):

1. **Line of sight to the centre of the ball.** The image of a sphere is an ellipse. Its centre is not the image of the centre of the sphere. At the edge of the image, at 0.5 m, the difference is approximately 1.2 px (section 9.6). The step corrects it as follows. Undistort the points of the circle (OpenCV `undistortPoints`) to normalised coordinates. Let `ρ` be the distance of the circle centre from the principal point and `r` the radius, both normalised (divided by the focal length). The two edge points on the radial line are at `ρ − r` and `ρ + r`. Then:

        θ₁ = atan(ρ − r),  θ₂ = atan(ρ + r)
        θ  = (θ₁ + θ₂) / 2          angle of the centre of the sphere from the optical axis
        α  = (θ₂ − θ₁) / 2          half-angle of the cone that touches the sphere

   The line of sight to the centre of the sphere is in the radial direction of the circle centre, at the angle `θ` from the optical axis. For a circle at the principal point, `θ` is 0.

   These formulas are a first approximation. The code uses `geometry.sphere_from_circles`: the exact inverse of the definition of the circle of a ball image (section 8.2 step 2), also with lens distortion. The approximation with the radius `r` of the circle (the square root of the product of the half axes of the ellipse) leaves an error at the edge of the image: 0.115 px at 640 px from the image centre and 0.016 px at 320 px at 0.5 m, 0.059 px and 0.008 px at 0.7 m. With the radial half axis of the ellipse in place of `r` the formulas are exact (camera geometry study, table `sphere_correction`, item D7). The code does not use the approximation, thus this error is not in the results.
2. **Stereo.** If the flash has a `StereoPair`, intersect the two lines of sight. Use the mid-point of the shortest segment between the lines as the first value, then Gauss-Newton iterations that make the reprojection error in the two images a minimum. Use `t_unit_cam_b` of the session calibration if it has one, else the value of the camera calibration. Details of the first version (task V4-T3):
   - The reprojection error is the difference between the observed circle centre and the centre of the circle of a ball at the position (`geometry.ball_circles`, the same circle definition as the truth, with the distortion), divided by `σ` of step 4. The derivatives are numerical (central differences of 1 µm).
   - The iterations stop when the step is less than 10⁻¹⁰ m, after 5 iterations at the most. For perfect circles the mid-point is already exact (the line of sight is exact); 2 iterations converge for real circles.
   - The radius does not go into the stereo position. Its depth is 3 to 9 times less accurate than the stereo depth (section 9.5 and the results below), and a saturated ball or blooming makes it too large (section 7.3). The step gives the difference between the observed radius and the radius of the position (`radius_residual_px`, `radius_chi2`) as a check for the quality step.
3. **Radius.** Without a pair, the distance from the optical centre to the centre of the ball is `BALL_RADIUS_M / sin(α)`. The position is this distance along the line of sight.
4. **Covariance.** Propagate the uncertainty of the image values through the Jacobian of the calculation: `p_unit_cov = J · diag(σ²) · Jᵀ`. For `x` and `y`, `σ` = max(`centre_sigma_px`, `centre_sigma_floor_px`). For `r`, `σ` = max(`r_sigma_px`, `centre_sigma_floor_px`). `centre_sigma_floor_px` is a setting (first value 0.25 px, the design value of section 7.3). The detector gives only the fit part of the error. The minimum includes the other parts (noise, blur, the lens model). The benchmark measures it (section 7.3). Thus the live status and the error model of section 9 use the same value. For a stereo position the covariance is `(Jᵀ J)⁻¹` of the normalised residuals of step 2: this is `J · diag(σ²) · Jᵀ` for that estimate. For a radius position, `J` is the numerical derivative of the position for `x`, `y` and `r` (central differences of 0.01 px). A value that is not a finite number is not hidden by the minimum: it gives the failure `non_finite`. A reported uncertainty of 0 gets the minimum: it is the limit of a small reported uncertainty, and the minimum exists for that case (an image label can give 0). A negative reported uncertainty gives the failure `non_finite`: it breaks the contract of the detector (a sign error or a fault), and the step does not guess which other values of that observation are also wrong. A ball image of a merged region (detector 1.2.0, section 7.3 step 10) has the larger uncertainty `hypot(σ, 0.02 · r)` of the detector; the associate step passes it on, and this step uses it as it is (the minimum does not remove it, the flag `merged` does not add to it a second time). The covariance has no term for the error of the camera calibration (results, below), and the step does not use `rms_px` of the camera calibration yet (section 9.6, open item 7 of section 14).
5. **Selection.** If 2 or more flashes have a stereo position, `moving` contains only the stereo positions. Else it contains the radius positions of the camera with more moving images (camera A if they are equal). The step does not mix the two methods in one fit. The first version counts the images that give a radius position. One flash gives one position at the most: of two pairs of one flash, the pair with the smaller reprojection chi-square stays; of two images of one flash in one camera, the first in the `Association` stays. The other gets the failure `duplicate`. A moving image without a flash number or a time (an image of the ball at rest in `moving`, a fault of the associate step) gives the failure `no_flash` and does not go into `moving`. With fewer than 2 positions in `moving`, `too_few_positions` is `true`. The other positions go to `unused`: for example the radius position of a flash with a ball image in one camera only (the edge of the frame, the club head, a missed image). The fit does not use them. Thus a result from one camera is always marked: `BallPositions.method` `"radius"`, `radius_camera`, and `method` `"radius"` in each position. The quality step then sets `one_camera` (section 10.1), and the targets of Vision 4 count only results from the two cameras (section 12.5).
6. **Ball at rest.** Stereo if the two cameras have it, else radius. A saturated ball at rest can have a radius that is too large (section 7.3). Thus its radius depth is less accurate. The first version: if the stereo position fails (cases that fail, below), the step uses the radius of one camera. Of two radius positions it uses the one with the smaller `uncertainty_m`. A ball at rest with `saturated_fraction` more than `rest_saturated_limit` (0.05) gets the radius uncertainty max(`σ` of `r`, `rest_saturated_r_sigma_ratio` × `r`) (first value 0.02, the bias of an edge fit of section 7.3 step 7): approximately 10 mm of depth at 0.5 m.

Cases that fail (each gives a `PositionFailure` with its reason, never an exception; the other flashes are not changed):

- No camera calibration, or a camera calibration of another image size for one camera (section 11.4): the lens of each camera is the lens of the associate step (`associate._models`): the calibrated lens if the calibration has the image size of the camera, else the default lens of the camera for the image size (section 11.4, `default_lens.default_camera_model`). Only camera A gives positions, with the radius method: the unit frame is camera frame A, and without the calibration of the two cameras the position of camera B in the unit frame is not used (`no_pose` for each image of camera B). `nominal_lens` is `true`. The quality flags are `no_camera_calibration` and `one_camera`. A camera without a size in `image_sizes` takes the size of its calibration (the associate step takes 1280 × 800); keys other than `"a"` and `"b"` are ignored.
- An image size that is not positive or not finite, and no calibration of the camera with a valid size: `no_lens` for each image of that camera.
- A pose of camera B that is not valid: `R_unit_cam_b` that is not a rotation (a value that is not finite, `RᵀR ≠ I`, or a mirror), or `t_unit_cam_b` (of the camera calibration or of the session calibration) that is not finite or shorter than 1 mm: no stereo positions, `no_pose` for each image of camera B, and the radius method of camera A. A lens model with a value that is not finite is not used (the default lens of the camera for the image size, section 11.4, `nominal_lens` `true`).
- A pair with a reprojection chi-square of more than `reprojection_chi2_max` (10.83, 1 degree of freedom: 1 correct pair in 1000 with honest uncertainties) or an RMS reprojection error of more than `reprojection_max_px` (5 px, a ceiling for large reported uncertainties): the step removes the pair (`reprojection`). Its two images then give radius positions in `unused`. The first version had a gate of 2 px RMS only. It removed 16 % of the correct pairs when one camera had an honest uncertainty of 2 px, and it kept wrong pairs with a chi-square of up to 88 when the uncertainty was 0.25 px (results, below). A pair that passes the chi-square gate has an RMS error of at most `sqrt(10.83 / 2)` = 2.33 times the larger uncertainty, thus the ceiling of 5 px removes no such pair for uncertainties up to 2.15 px.
- A value of an observation that is not a finite number, a radius of 0 or less, or an uncertainty that is negative or not finite: `non_finite`. A line of sight that is not finite (for example a lens model whose undistortion does not converge): `non_finite`.
- A circle that cannot be a ball image of the camera: the centre outside the image by more than the radius, or a radius of more than half the image height: `outside_image`. (A centre 10⁶ px outside the image gave a ball at rest 11 km away in the first version.)
- A reported uncertainty of `x`, `y` (and, for the radius method, `r`) of more than the radius of the circle: `large_sigma`. (A huge uncertainty gave the reason `parallel` in the first version.)
- A position nearer to camera A than `position_distance_min_m` (0.2 m) or farther than `position_distance_max_m` (1.5 m): `out_of_range`. A limit of sanity, not of accuracy. A radius position from a tiny radius is the typical case.
- Lines of sight with an angle of less than `stereo_angle_min_deg` (first value 1 degree; the smallest real angle is approximately 8 degrees, baseline 0.10 m at 0.7 m), or a normal matrix with a condition number of more than 10¹²: `parallel`.
- Lines of sight that meet behind a camera, or a position that is not more than one ball radius in front of each camera: `behind_camera`.
- A session calibration with the status `"fail"` (section 6.6): the step does not use it (no `t_unit_cam_b`, no `p_fixture_m`). A `p_fixture_m` with a value that is not finite (a session calibration with such values) is `None`.
- A ball near the edge of the image: the distortion model is less accurate there.

The settings of the step are `reprojection_chi2_max`, `reprojection_max_px`, `radius_chi2_max`, `position_distance_min_m`, `position_distance_max_m`, `stereo_angle_min_deg` and `rest_saturated_r_sigma_ratio` (settings version 0.3.1; 0.3.0 had only the gate of 2 px).

**Results** (task V4-T3, `tests/test_analysis_position.py`). Perfect circles of the synthetic truth give the positions of the truth to 10⁻⁹ m: the profile `default` (parallel cameras) and the study profile (toed cameras), 0.5 m and 0.7 m, without and with a strong lens distortion (k1 = −0.25), stereo and radius, and the worked example of [the coordinate frames document](vision-frames.md), section 11.1. The time of the step is approximately 10 ms for each shot without distortion and 0.1 s to 0.15 s with distortion (most of it in the undistortion of `sphere_from_circles`).

Monte Carlo with perfect circles and 0.25 px of normal noise on `x`, `y` and `r` (the design value; typical shots: 35 m/s to 70 m/s, VLA 8 to 30 degrees, HLA −5 to 5 degrees, seed 85). RMS error of each axis of the unit frame (X across, Y down, Z the depth of camera A), the reported uncertainty, and the normalised error (error / reported σ):

| Profile | Distance | Positions | RMS error X / Y / Z | Reported σ X / Y / Z | Normalised error: mean, sd (X / Y / Z) | Mean chi-square / 3 |
| --- | --- | --- | --- | --- | --- | --- |
| default | 0.5 m | 600 | 0.134 / 0.078 / 0.654 mm | 0.131 / 0.077 / 0.650 mm | 0.05 / 0.00 / −0.04, 1.02 / 1.02 / 1.01 | 1.03 |
| default | 0.7 m | 600 | 0.190 / 0.115 / 1.288 mm | 0.187 / 0.108 / 1.288 mm | −0.02 / 0.01 / 0.01, 1.04 / 1.06 / 1.00 | 1.06 |
| study | 0.5 m | 462 | 0.084 / 0.071 / 0.263 mm | 0.090 / 0.071 / 0.272 mm | 0.04 / −0.05 / 0.00, 0.94 / 1.00 / 0.97 | 0.95 |
| study | 0.7 m | 543 | 0.159 / 0.104 / 0.503 mm | 0.153 / 0.101 / 0.515 mm | −0.01 / 0.02 / 0.01, 1.03 / 1.02 / 0.98 | 1.00 |
| study, k1 = −0.25 | 0.5 m | 80 | | | | 1.12 |

The normalised errors of each axis do not see a wrong correlation of the axes (the review of task V4-T3 removed the correlations from the covariance, and these tests passed). Thus the test also whitens the errors (`L⁻¹ e` with `L Lᵀ` = the reported covariance): their sample covariance must be the identity, ±0.2 on the diagonal and ±0.15 off the diagonal (3 standard errors for 460 positions), and 2.5 % to 7.5 % of the chi-squares must be above the 95 % point of 3 degrees of freedom. Measured: diagonal 0.88 to 1.09, off the diagonal 0.08 or less, 5.2 % to 6.5 % above the 95 % point. A covariance without its correlations gives 0.25 to 0.74 off the diagonal; a covariance 1.5 times too large, or a Z variance 1.69 times too large, gives a diagonal value of 0.67 or 0.59. Each of these three changes of the covariance fails the test for each profile and distance.

The chi-square gate (10.83) removed 4 of the 2209 correct positions of this Monte Carlo (0.18 %, all study 0.7 m; 0.1 % is expected).

The reprojection gate (the probes `p7_wrong_pair.py` and `p8_large_sigma.py` of the review of task V4-T3, and the tests of the gate). Correct pairs at one point with an honest uncertainty, 4000 draws each: with 2 px in one camera and 0.3 px in the other the gate of 2 px RMS kept 84 % to 85 %, the chi-square gate keeps 99.88 % to 99.95 %; with 2 px in both cameras 84 % to 86 % against 99.88 %; with 0.25 px in both cameras 100 % against 99.90 % to 100 %. Wrong pairs of perfect circles (the images of A and B swapped, or the image of the next flash in camera B; 60 shots of each profile, 0.5 m to 0.7 m): the profile `default` gives no wrong pair that passes either gate; of 480 wrong pairs of the study profile, 69 passed the gate of 2 px (the worst with a chi-square of 88) and 38 pass the chi-square gate. 37 of these 38 have `radius_contradiction` (a position error of up to 292 mm). Of 388 correct pairs with 0.25 px of noise, 1 has `radius_contradiction`. Thus a wrong pair of the study profile with a small reprojection error is a real risk; the associate step (its epipolar check and the movement of the two cameras) must not give it, and the quality step must read `radius_contradiction` (task V4-T5).

The effect on the shot values (a simple generalised least-squares fit with gravity in the test, the noisy positions against the exact positions; task V4-T4 writes the real fit). 95th percentile of the absolute error, and the standard deviation against the uncertainty that the fit propagates:

| Profile | Distance | Shots | Ball speed | VLA | HLA | sd / propagated σ (speed %, VLA, HLA) |
| --- | --- | --- | --- | --- | --- | --- |
| default (2 moving images) | 0.5 m | 300 | 0.40 % | 0.22° | 1.46° | 0.18 / 0.18, 0.11 / 0.10, 0.74 / 0.75 |
| default | 0.7 m | 300 | 0.54 % | 0.28° | 2.77° | 0.27 / 0.27, 0.15 / 0.14, 1.51 / 1.50 |
| study (up to 5 moving images) | 0.5 m | 120 | 0.07 % | 0.04° | 0.14° | 0.04 / 0.04, 0.02 / 0.02, 0.07 / 0.07 |
| study | 0.7 m | 120 | 0.09 % | 0.04° | 0.19° | 0.05 / 0.05, 0.02 / 0.02, 0.10 / 0.10 |

The standard deviation of the HLA error against the prediction of section 9.4 (first order, with the number of positions and the interval of each shot, RMS over the shots): default 0.74° against 0.79° at 0.5 m and 1.51° against 1.54° at 0.7 m (ratio 0.94 and 0.98); study 0.065° against 0.085° and 0.098° against 0.122° (ratio 0.77 and 0.81: the first-order model is pessimistic for the toed cameras, section 9.1). The test requires a ratio of 0.7 to 1.05.

Thus with the design value 0.25 px and an exact camera calibration the milestone limits (1 % and 0.5 degrees for 95 of 100 shots) are reachable for the ball speed and the VLA with both profiles. The HLA is reachable with the study profile only. The profile `default` (baseline 0.10 m, 2 moving images) gives 1.5 to 2.8 degrees, as section 9.4 predicts. These numbers do not include the error of the aim and the level.

**All these numbers assume an exact camera calibration.** The analysis gets the calibration of the synthetic rig. A small error of the calibration gives a bias of each shot, not a random error: the fit cannot average it away, and the reported covariance has no term for it. Perfect circles, the analysis with a wrong calibration, a simple fit with gravity, the mean bias of 12 shots (`p3_calibration.py` of the review of task V4-T3, rerun on 11 December 2026; the test `test_a_calibration_error_gives_the_shot_value_bias_of_the_design` holds the same values with 4 shots):

| Calibration error | Default 0.5 m | Default 0.7 m | Study 0.5 m | Study 0.7 m | Effect |
| --- | --- | --- | --- | --- | --- |
| `cx` of camera A or B +1 px | ball speed ±0.37 % | ±0.53 % | ±0.13 to 0.15 % | ±0.19 to 0.21 % | A disparity error of 1 px: `D / (f · b)` of the depth, thus of the speed (section 9.4) |
| Baseline +0.5 mm | ball speed +0.50 % | +0.50 % | +0.20 % | +0.20 % | A scale error `ε = 0.5 mm / b` (section 9.6) |
| Toe of camera B 0.05° | ball speed +0.45 % | +0.62 % | +0.17 % | +0.25 % | A disparity error of `f · 0.05°` = 1.16 px |
| Focal length of camera A +0.1 % | HLA −0.28° | −0.40° | −0.12° | −0.16° | The depth changes across the image |
| Pitch of camera B 0.05°, `cy` of camera B +1 px | less than 0.03° and 0.02 % | | | | Along the epipolar line: no depth error |

The depth error of the positions is 1.9 mm to 4.5 mm on the profile `default` (cx +1 px, baseline +0.5 mm, toe 0.05°) against a reported depth σ of 0.65 mm at 0.5 m and 1.29 mm at 0.7 m; on the study profile 0.8 mm to 2 mm against 0.27 mm and 0.52 mm. The VLA does not depend on the depth: less than 0.04° in all cases. Thus a calibration that is good to 1 px of the principal point, 0.5 mm of the baseline and 0.05° of the toe uses the full error budget of the ball speed of the profile `default` (0.5 % measured limit, section 10.2), and a focal length error of 0.1 % uses most of the HLA budget. The step does not use `rms_px` of the camera calibration (section 9.6 says that it adds to `σ_c` for the positions far from the centre; the design does not say how it changes across the image, and it is a systematic error, not an independent error of each image). The accuracy that the Vision 3 calibration must give is open item 7 of section 14.

Rendered frames (detector 1.2.0, settings 0.3.2, `tests/test_analysis_position.py`): at the scale 0.25 study 0.5 m driver-56, wedge-40 and wedge-28, study 0.7 m driver-56 and wedge-40, default 0.5 m and 0.7 m driver-56 and wedge-40; at the full size study 0.5 m wedge-40, study 0.7 m driver-56 and default 0.5 m wedge-40. All pairs give a position; the reprojection error is 0.023 px or less. The largest error of a position (moving or the ball at rest) is 0.091 mm (X), 0.084 mm (Y) and 0.32 mm (Z). Against the error model of the design (`σ_c` = 0.25 px at the full image size): the error across the line of sight is 1.18 or less of `σ_l` of section 9.2 (0.094 mm at 0.5 m, 0.13 mm at 0.7 m; the largest values are at the scale 0.25 at 0.5 m), the depth error along the line of sight from the centre of the baseline is 0.52 or less of `σ_Z` of section 9.4 (with the real angle between the two lines of sight). The test requires less than 3 for each moving position and the ball at rest. No position has `radius_contradiction` (the largest `radius_chi2` is 0.19). The normalised error is 0.36 or less: the reported covariance is conservative on these frames, because the minimum 0.25 px is much more than the error of the detector on synthetic frames (section 7.3: 0.01 px to 0.1 px). The minimum stays until the benchmark measures the error on real frames (section 7.3.1 and open item 6 of section 14). The study profile at 0.5 m works since detector 1.2.0 (detector 1.1.0 found no ball at rest there). Its driver shots keep the flag `rival` of the associate step (section 8.2: a saturated ball at rest); the positions carry the flag (`BallPositions.ambiguous_reasons`), and the positions of the pairs still agree with the truth. On driver-60 at 0.5 m (scale 0.25) the saturated ball at rest gives a stereo position 5.4 mm wrong in depth with `radius_contradiction` set; it is not in the test list.

### 8.4 Step 4: fit

| Item | Value |
| --- | --- |
| Input | The `BallPositions`, the level (column 3 of `R_unit_fixture`, or `None`) |
| Output | `BallFit` |

`BallFit`:

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `t0_us` | float | µs | The reference time of the fit: `launch_us` if known, else the time of the first position |
| `p_unit_m` | `Vec3` | m | The position of the ball at `t0_us` |
| `v_unit_mps` | `Vec3` | m/s | The velocity of the ball at `t0_us` |
| `v_unit_cov` | `Mat3` | m²/s² | The covariance of `v_unit_mps` |
| `ball_speed_mps` | float | m/s | `‖v_unit_mps‖` |
| `ball_speed_sigma_mps` | float | m/s | Its standard uncertainty |
| `launch_us` | float or `None` | µs | The time when the fitted path passes the centre of the ball at rest. `None` without a ball at rest. |
| `launch_sigma_us` | float or `None` | µs | Its standard uncertainty |
| `n_positions` | int | - | The number of positions that the fit used |
| `removed` | tuple of int | - | The flash numbers of the positions that the fit removed |
| `chi2_per_dof` | float or `None` | - | The sum of the squares of the normalised residuals, divided by the degrees of freedom. `None` for 2 positions. |
| `gravity` | bool | - | `true` if the fit included gravity |

Task V4-T4 added these fields. The quality step (task V4-T5) and the debug view use them. The result file does not keep them (section 8.9).

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `status` | text | - | `"ok"`: a velocity that passed the checks. `"rejected"`: a velocity that a check of "Cases that fail" rejected. The values stay in the type, but the quality step gives no value. `"none"`: no velocity. |
| `reason` | text or `None` | - | Why the status is not `"ok"`: `few_positions` (fewer than 2 usable positions), `singular` (the fit is not defined, for example all the positions at one time), `speed`, `direction`, `chi2` |
| `method`, `radius_camera` | text | - | `BallPositions.method` and `BallPositions.radius_camera` of the positions that the fit used |
| `p_unit_cov` | `Mat3` or `None` | m² | The covariance of `p_unit_m` |
| `residuals` | tuple | m | For each position that the fit used: the flash, the time, the residual vector and its chi-square |
| `checks` | `FitChecks` | - | The evidence that does not come from the residual (see below) |
| `ball_speed_fit_sigma_mps` | float or `None` | m/s | The part of `ball_speed_sigma_mps` from the fit only, without the scale of the calibration and the air drag (review of task V4-T4) |
| `scale_sigma_ratio` | float or `None` | - | The relative scale uncertainty of the calibration that `ball_speed_sigma_mps` includes: `scale_error_ratio_sigma` of the session calibration for stereo positions. `None`: not known (no session calibration, or the method `radius`) (review of task V4-T4) |
| `drag_sigma_ratio` | float | - | The relative bias of the speed from the air drag (step 7) that `ball_speed_sigma_mps` includes (review of task V4-T4) |

`FitChecks` (all values `None` if not known):

| Field | Unit | Meaning |
| --- | --- | --- |
| `rest_miss_m`, `rest_miss_chi2` | m, - | The distance from the centre of the ball at rest to the fitted path, and its chi-square (2 degrees of freedom, across the path). A large value tells that the path in space does not go through the ball at rest: a wrong position, or a wrong ball at rest. It does not find a wrong flash number: see "What the checks can find" below. |
| `flashes_before_launch` | - | The number of flashes of the frame before `launch_us`. Compare it with `flashes_at_rest` of the associate step. |
| `flashes_skipped` | - | The number of flashes between `launch_us` and the first position. Not 0: the first moving image is missing (for example it merged with the ball at rest). |
| `launch_lead_us`, `launch_lead_z` | µs, - | The time from `launch_us` to the first position, and the same time divided by `launch_sigma_us` |
| `flash_period_us` | µs | The interval from the flash before the first position to the first position |
| `launch_window_lo_us`, `launch_window_hi_us` | µs | The window of the launch time from the flash timing (review of task V4-T4). The ball at rest was seen at `flashes_at_rest` flashes: the launch is after the last of them (`lo`), and before the next flash and before the first position (`hi`). With `Association.flashes_at_rest_range` `(k_lo, k_hi)` (section 8.2 step 6) the window is the union of the windows of the counts in the range: from the flash `k_lo` to the flash `k_hi + 1` (and before the first position). The associate step gives a range when the count is not certain: a saturated ball at rest (`k_hi` is then the largest possible count), a brightness ratio between two integers, a flagged result. Without a range (a caller that gives only the count): the window of the one count, and with a saturated ball at rest (`flashes_at_rest` is a lower limit) `hi` is the first position only. |
| `launch_window_z`, `launch_outside_window` | -, bool | The distance of `launch_us` outside the window, divided by `launch_sigma_us` (0 inside), and `true` if it is more than `launch_window_z_max` (3) |
| `mic_launch_difference_us` | µs | `launch_us` − (the impact time of the microphone + half the contact time) |
| `mic_launch_z`, `mic_contradiction` | -, bool | The same difference divided by the combined standard uncertainty (`launch_sigma_us` and `impact_sigma_us`, 300 µs), and `true` if its size is more than `mic_launch_z_max` (3) |
| `radar_ball_difference`, `radar_ball_z` | -, - | (fit speed − radar ball speed) / radar ball speed, and the same difference divided by the combined standard uncertainty. The radar ball speed of section 8.10 is the full speed: the pass-by fit corrects for the direction of the radar. The associate step uses it as a lower limit only (section 8.2 step 5). |
| `radar_contradiction` | bool | The rule of the flag `radar_disagrees` (section 10.1): the difference is more than 5 % and more than 3 combined standard uncertainties |
| `radius_contradictions`, `rest_radius_contradiction` | int, bool | The number of positions of the fit with `radius_contradiction` (section 8.3), and the marker of the ball at rest. The fit keeps these positions. |

**What the checks can find** (review of task V4-T4; measured with the probe of the review: the truth circles with 0.25 px of noise through the position step and the fit, `tests/test_analysis_fit.py`). A wrong flash number changes the time of a position, not its place. The path in space stays the same; only its time scale or its time offset changes.

- **The geometry is independent of the time.** `rest_miss_m`, the residual of the fit, the radius checks of section 8.3 (`radius_contradiction`: the apparent size of the ball against the stereo depth) and the depth along the path do not change when the times change. Thus they cannot find a wrong flash number. Example: images of the flashes 3, 4 and 5 numbered 3, 5 and 7 (a spacing error) give a speed 50 % low with `rest_miss_m` 1.6 mm, as the correct numbers.
- **A shift of all flash numbers by one** (the speed is correct, `launch_us` is wrong by one period): the launch window finds it (`launch_window_z` 190 to 350 on the study profile, 240 on the profile `default`), and the microphone finds it (`mic_launch_z` 5.0 to 6.7 in size). The status: the speed and the launch time `estimated` (cause `launch_outside_window` or `mic_disagrees`). The margin of the microphone: z = period / hypot(`launch_sigma_us`, `impact_sigma_us`), approximately period / 300 µs: 6.7 at 2000 µs, 5.8 at 1750 µs, 5.0 at the safety minimum of 1500 µs, against the limit 3. This margin rests on the assumed `impact_sigma_us` = 300 µs (task V5-T1 measures it): above about 500 µs the microphone alone does not find a shift of one flash at 1500 µs.
- **A spacing error** (the speed is wrong by a factor): the launch stays inside its window (the lead becomes 1.4 ms, less than the period of 1.75 ms of the study profile; 2 ms for `study-7`), and the microphone gives only 2.3 sigma (0.7 ms against 0.3 ms). Only the radar finds it (`radar_ball_z` −28 to −56). Without the radar this error is not detectable.
- **A moving image taken as the ball at rest**: its brightness is that of one flash, thus `flashes_at_rest` is 1 and the launch is one period after the window: found. If the count is still the true count (for example a second error in the brightness), the launch is at the end of the window: not found.
- **A first moving image that merged with the ball at rest** (its centre halfway): with 3 positions or more the residual rejects the fit (`chi2`). With 2 positions (the profile `default`) the speed is 23 % high with no residual, and the launch is inside its window: only the radar finds it. With enough positions after it (the 8 flashes of the study profile) the outlier step can remove the merged position instead. If the first image is near the ball at rest, the merge moves it little and the fit keeps it: then the speed is `measured` with an error up to about 0.7 % (section 9.10).
- **A count that is not certain** (`flashes_at_rest_range` wider than one count; a saturated ball at rest gives a range up to the largest possible count): the window is the union over the range. A shift inside the range is not found by the window (only by the microphone); a shift outside the range is found. A shift does not change the speed and the angles when the flash intervals are equal: the quality step then does not limit them for this cause (section 8.8, "The rival assignments", issue #231); the launch time stays `estimated`. Before the range, the fit used the one count: with detector 1.1.0, 5 correct shots of the study profile at 0.7 m had `launch_outside_window` because the count was wrong (section 9.10).

Thus the microphone impact time and the radar ball speed are the only independent evidence of the time and the speed. `record_input` gives the radar values of `radar.radar_input` (section 8.10; the toy radar signal of the simulated controller gives no value, thus the synthetic sets have none), and no sound delay (`sound_delay_us` is `None` until task V5-T1); the tests inject values. Without them, a spacing error where both cameras miss the images of the same flashes is not detectable: the values then have the status of a correct shot. The associate step must make such an assignment improbable (section 8.2: the penalty of an unused image on the path, `ambiguous` for near-equal assignments).

Method (first version, task V4-T4):

1. Model, with `t` in seconds from `t0`:

        p(t) = p₀ + v · t + ½ · g · t²
        g    = −GRAVITY_MPS2 × (column 3 of R_unit_fixture)

   The unknowns are `p₀` and `v` (6 values). Without a session calibration, the direction of gravity is not known. Then `g` = 0 and `gravity` is `false`. Over 3 ms, gravity moves the ball by 0.044 mm. Thus the error is very small for the first flash pattern. For the longer patterns of Vision 7 (for example 100 ms), gravity moves the ball by 49 mm and the session calibration is necessary.
2. Weighted least squares with the full covariance of each position (generalised least squares). The depth of a stereo position is much less accurate than its other two components. The covariance gives each component its correct weight.
3. Two positions or more are necessary. With two positions, the fit has no residual.
4. Outliers: with 4 positions or more, if `chi2_per_dof` is more than 9, remove the position with the largest normalised residual and fit again. Do this one time only.
5. Launch time: find `t` where `(p(t) − p_rest) · v = 0`, with `p_rest` the position of the ball at rest. Then move the reference time to `launch_us` and give `p_unit_m` and `v_unit_mps` at that time. The ball touches the club face from the impact to the separation, during the contact time `T` (approximately 450 µs to 480 µs, assumption A9). With `e` the restitution along the face normal, `launch_us` is the impact plus `T · e / (1 + e)`: 206 µs for a driver and 181 µs to 185 µs for an iron and a wedge in the club head model (`flopshot.synth.objects.club`, issue #166). Half the contact time (225 µs) is correct only for `e` = 1. The separation is the impact plus `T`, thus `T / (1 + e)` after `launch_us`.

   **The contact phase.** A flash between the impact and the separation gives a ball image in the contact phase. The ball is then on the face: it moves `v · T / (1 + e)` during the contact (16 mm for a driver, 15 mm for a 7-iron, 13.5 mm for a pitching wedge), not on the line of the free flight. Thus such a position is not a position of the free flight, and the model of step 1 does not fit it. The truth of a synthetic record marks these images (`in_contact` of each flash, [shot record format](shot-record-format.md), section 13.2), and the benchmark reports them apart (column `in_contact` of `centres.csv`). The set `club-cover` puts the first flash after the impact 20 µs to 700 µs after the impact: in the contact phase or soon after it ([vision plan](vision-plan.md), section 4.8.1). The first version of the fit uses all positions after the ball at rest and does not find these images. Open item 9 of section 14 gives the two options (remove the position, or a model of the contact phase). The decision is for the tasks V4-T5 and V4-T7, after the benchmark measures the error of these shots.
6. Without a ball at rest, `p0_unit` is the position of the fit at the first flash after the impact, moved back along `v` to the tee zone if one is known. The launch angles do not use `p0_unit` (coordinate frames, section 7).
7. Air drag is not in the model. At 60 m/s it reduces the speed by approximately 0.07 m/s (0.1 %) in 3 ms (assumption A10). The first version does not correct it. The review of task V4-T4 adds its bias to the uncertainty of the speed: `k × speed × (t_c − t0)` (relative), with `t_c` the mean time of the positions, `t0` the launch time (else the first position) and `k = ρ Cd A / (2 m)` = 0.005623 /m (`drag_k_per_m`: ρ = 1.204 kg/m³, Cd = 0.30, the drag model of the synthetic flight). At 80 m/s this is 0.065 % (default pattern) and 0.211 % (study pattern, 5 positions over 8 ms): the bias of a flight integrated with this drag is the same (−0.065 % and −0.211 %). A correction of the value (and its coefficient, which depends on the ball and the spin) is a decision for the owner.
8. The uncertainty of the speed. Two terms along the velocity add to the covariance of the fit: `(s² + d²) · v vᵀ`, with `s` the scale uncertainty of the calibration (`scale_error_ratio_sigma` of the session calibration for stereo positions) and `d` the drag term of step 7. They change the speed, not the angles. The fit does not know the scale uncertainty without a session calibration, and for the method `radius` (its scale is the focal length; no field of the calibration gives its uncertainty): `scale_sigma_ratio` is then `None`, and the ball speed gets the best status `estimated` (cause `calibration_scale_not_known`). The limit: the uncertainty can only include what the calibration says about itself. The synthetic calibration says 0. Thus with a focal length 1 % too large in both cameras, the speed is 1.06 % low and still `measured` (`tests/test_analysis_pipeline.py`). The fit does not use `rms_px` of the camera calibration (section 8.3).

Implementation (task V4-T4, module `fit.py`):

- The unknowns are the position and the velocity at the mean time `t_c` of the positions. The velocity is scaled by the time span. Thus the normal matrix is well conditioned. If its condition number (after a diagonal scaling) is more than 10¹², the fit is `singular`. The step then moves the result to `t0_us`.
- A position with a value that is not a finite number, or with a covariance that is not positive definite, is not used. Its flash goes into `removed`.
- The launch time (step 5) uses Newton iterations of `f(τ) = (p(τ) − p_rest) · v(τ) = 0`, from the straight-line value (`launch_iterations` = 8, `launch_tolerance_s` = 1 ns). The uncertainty of `launch_us`, `p_unit_m` and `v_unit_mps` is a linear propagation of the covariance of the fit and of the covariance of the ball at rest. Thus a ball at rest from one camera (a depth uncertainty of approximately 13 mm) gives a larger `launch_sigma_us` (30 µs to 80 µs on the full-size study frames) than a stereo ball at rest (3 µs to 6 µs).
- Without a ball at rest (step 6), `t0_us` is the time of the first position and `launch_us` is `None`. The first version does not move `p0_unit` back to the tee zone.
- The direction check: the horizontal angle from the target line (with the session calibration, else with the nominal orientation of section 8.5) more than `fit_side_max_deg` (60 degrees) to either side. This includes a ball that moves back (an angle of more than 90 degrees).
- The thresholds are in `AnalysisSettings` (version 0.5.2): `fit_outlier_min_positions`, `fit_chi2_per_dof_max`, `fit_speed_min_mps`, `fit_speed_max_mps`, `fit_side_max_deg`, `launch_iterations`, `launch_tolerance_s`, and from the review: `launch_window_z_max`, `mic_launch_z_max`, `radar_difference_min`, `drag_k_per_m`.
- The positions with `radius_contradiction` (section 8.3) stay in the fit: the stereo position does not use the radius, and a saturated image can have a wrong radius but a correct centre. The values of such a fit get the best status `estimated` (section 8.8). The position step keeps at most one position for each flash and never a position without a flash; with a single radius position (`too_few_positions`) the fit gives `few_positions`.

Measured (task V4-T4, `tests/test_analysis_fit.py`):

- The exact positions of the synthetic truth give the exact values for 32 shots of the range (5 m/s to 80 m/s, VLA 0 to 45 degrees, HLA −15 to 15 degrees, both profiles, 0.5 m and 0.7 m): speed error less than 10⁻⁷ %, angle errors less than 10⁻⁶ degrees, `launch_us` error less than 0.001 µs.
- Gravity: a chip at 5 m/s and 45 degrees with the study pattern (9 ms) gives a VLA error of 0.38 degrees without gravity in the model, and 10⁻¹⁴ degrees with it.
- Air drag of assumption A10 at 80 m/s: the speed is −0.07 % (default pattern) and −0.21 % (study pattern, a longer time) low. The angles do not change (less than 0.001 degrees). The drag term of step 7 predicts the bias within 1 %, and the reported uncertainty contains it (0.135 % and 0.212 %). The synthetic sets have no drag; thus the milestone measurement does not show this bias.

Cases that fail:

- A wrong assignment of the flash numbers: see "What the checks can find" above. With 2 positions there is also no residual. The associate step sets `ambiguous` when it sees two near-equal assignments (section 8.2).
- A speed of less than 3 m/s or more than 90 m/s (first values). A full swing or a chip cannot give it. The quality flag is `fit_rejected`.
- A velocity that goes more than 60 degrees toward the side of the unit (first value). The quality flag is `fit_rejected`.
- `chi2_per_dof` stays more than 9 after the removal of an outlier: the quality flag is `fit_rejected`.

### 8.5 Step 5: reference

| Item | Value |
| --- | --- |
| Input | The `BallFit`, the session calibration (or `None`) |
| Output | `LaunchAngles` |

`LaunchAngles`:

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `v_target_mps` | `Vec3` | m/s | The velocity in the target frame |
| `v_target_cov` | `Mat3` | m²/s² | Its covariance |
| `vla_deg`, `vla_sigma_deg` | float, float or `None` | deg | The vertical launch angle and its standard uncertainty. The uncertainty is `None` if the level is not known (step 4). |
| `hla_deg`, `hla_sigma_deg` | float, float or `None` | deg | The horizontal launch angle and its standard uncertainty. The uncertainty is `None` if the aim is not known (step 4): the HLA then has the status `none`. |
| `orientation_source` | text | - | `"session_calibration"` or `"nominal"` |
| `session_calibration_id` | text or `None` | - | The session calibration that the step used |
| `vla_fit_sigma_deg`, `hla_fit_sigma_deg` | float | deg | `σ_fit` of step 4 below, without the aim and the level (addition of task V4-T4). The benchmark does not use them: it compares the error with `ShotValue.uncertainty` (with the aim and the level of the session calibration, 0.1 degree for the synthetic provider). The tests and the measurements of section 9.10 compare the error of a synthetic shot with these values, because the synthetic geometry has no aim error. |

The HLA and its uncertainty are `None` for a velocity without a horizontal part. The step gives no `LaunchAngles` (`None`) if the fit has no velocity. A session calibration with the status `"fail"` does not apply (section 11.1): the step uses the nominal orientation.

Method (first version, task V4-T4):

1. `R = R_unit_fixture` of the session calibration (section 11.1). Without a session calibration, `R` is the nominal orientation: the designed mounting of the unit (assumption A3 of section 15; camera geometry study, assumption S2: the baseline is horizontal and along the target line, the unit is perpendicular to the target line and level). The step makes it from the pose of camera B of the camera calibration (`fit.nominal_r_unit_fixture`): fixture +X along `t_unit_cam_b`, fixture +Y the mean of the two optical axes without its part along the baseline, +Z = X × Y. For parallel cameras this is the nominal `R_unit_fixture` of [the coordinate frames document](vision-frames.md), section 12; for toed cameras camera A is turned toward the target by half the angle between the axes (review of task V4-T4). Without a valid pose of camera B: the orientation of vision-frames.md section 12. `orientation_source` is then `"nominal"`.
2. `v_target = Rᵀ · v_unit`, `v_target_cov = Rᵀ · v_unit_cov · R` ([coordinate frames](vision-frames.md), section 7).
3. The angles: the formulas of [the coordinate frames document](vision-frames.md), section 8.2. This document does not repeat them.
4. The uncertainty: propagate `v_target_cov` through the Jacobian of the formulas (`σ_fit`). Then add the uncertainty of the reference:

        vla_sigma² = σ_fit,vla² + level_sigma²
        hla_sigma² = σ_fit,hla² + aim_sigma² + (level_sigma × tan(vla))²

   The last term is a tilt of the level about the target line. It turns a part of the vertical velocity into a horizontal velocity. With the nominal orientation, `aim_sigma_deg` and `level_sigma_deg` are the settings `nominal_aim_sigma_deg` and `nominal_level_sigma_deg`. A value `None` is not known: the angle that needs it gets no uncertainty and the status `none`. A value of the session calibration that is not a finite number of 0 or more is also not known.

   The settings (review of task V4-T4, a decision for the owner): the aim `None`, the level 3 degrees. The design does not give the spread of the turn of a unit that the user places by eye: the only limit is the aim check of 45 degrees ([coordinate frames](vision-frames.md), section 6.5). The synthetic rigs show the size: the study rig is placed as designed (error 0), but the default rig of the synthetic model looks at a point 0.10 m past the ball, 8 to 11 degrees turned and 6 to 8 degrees down. With the designed mounting its HLA error is up to 10.8 degrees and its VLA error up to 2.6 degrees (both profiles, 0.5 m to 0.7 m). The first version reported this HLA as `estimated` with σ 3.2 degrees. Now the HLA has the status `none` without a session calibration, and the VLA is `estimated` with σ ≥ 3 degrees (its error is at most 1.2 σ, `tests/test_analysis_fit.py`). When the enclosure fixes the mounting with a known spread, the owner can set `nominal_aim_sigma_deg`.

   The uncertainty does not include two errors that are the same for all the shots of a session:
   - The pointing error of the user (`pointing_sigma_deg`, first value 0.4 degrees). The aim is relative to the sight line of the fixture. The analysis result keeps a copy of `pointing_sigma_deg`.
   - The slope of the mat, if the user did not make the mat level. A mat slope of 1 degree gives 1.00 degree in the vertical launch angle. The analysis result keeps a copy of `level_reference`. The flag `level_not_confirmed` (section 10.1) tells it.

Only this step and the spin axis use the aim and the level (vision plan, section 4.2).

Cases that fail:

- No session calibration: the VLA comes from the nominal orientation, the HLA has the status `none` (step 4). The quality flag is `no_session_calibration`.
- The unit moved after the session calibration: an offset of the angles. The quality flag is `unit_moved`, if the movement check found it.
- The user pointed the fixture incorrectly: the error goes into each horizontal launch angle of the session, at a ratio of 1 to 1. Nothing in the analysis finds it (vision plan, section 7). `pointing_sigma_deg` gives its size.
- The mat is not level: an offset of the vertical launch angle (vision plan, section 7). The quality flag is `level_not_confirmed` if the user did not confirm the level.

### 8.6 Step 6: club

| Item | Value |
| --- | --- |
| Input | The club images of the `Association`, the `BallFit`, the ball at rest, the camera calibration, the radar values (or `None`), the microphone time `mic_us` of the controller record (or `None`), the sound delay |
| Output | `ClubResult` |

`RadarValues` (section 8.10 gives the method):

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `club_speed_mps`, `club_speed_sigma_mps` | float or `None` | m/s | The club speed from the radar, corrected for the direction of the radar |
| `ball_speed_mps`, `ball_speed_sigma_mps` | float or `None` | m/s | The ball speed from the radar, corrected in the same way |

`ClubResult`:

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `club_speed_mps` | float or `None` | m/s | The speed of the club head immediately before the impact, from the images |
| `club_speed_sigma_mps` | float or `None` | m/s | Its standard uncertainty |
| `method` | text | - | `"stereo"` (two cameras), `"ball_depth"` (one camera, the club point at the depth of the ball at rest) or `"none"` |
| `impact_us` | float or `None` | µs | The time of the impact, from the images |
| `mic_impact_us` | float or `None` | µs | `mic_us` minus the sound delay |
| `mic_difference_us` | float or `None` | µs | `impact_us` − `mic_impact_us` |
| `radar_club_difference` | float or `None` | - | (`club_speed_mps` − radar club speed) / radar club speed |
| `radar_ball_difference` | float or `None` | - | (`ball_speed_mps` of the fit − radar ball speed) / radar ball speed |

Additions of task V6-T2 (in the memory only, not in `analysis.json`): `impact_sigma_us` (the standard uncertainty of `impact_us`), `camera` (the camera of `"ball_depth"`), `v_unit_mps` (the velocity of the club point, unit frame), `positions` (one `ClubPosition` for each club point of the method: the flash, the time, the image point of each camera, `p_unit_m`, `p_unit_cov` and the method), `images_before` (the club images before the impact of step 3 in each camera with a ball at rest), `reason` (why there is no club speed, see "Cases that fail"), `text`, and `club_images` (the club images of the association in each camera: the club observations with a confidence of `club_confidence_min` or more; added by the review of task V6-T2).

Method (tasks V6-T1 and V6-T2; `flopshot.analysis.club`, the values are in `AnalysisSettings`):

1. Conditions. The step needs the association and a position of the ball at rest: the ball at rest gives the frame, the direction "before the impact" in each image and the depth of the method `"ball_depth"`. Without it: no club speed (`no_ball_at_rest`).
2. The flashes before the impact. `impact_us` = `launch_us` − `impact_before_launch_us` (step 7), with `launch_us` of a fit with the status `ok`. The flashes of the frame of the ball at rest with `t_us` < `impact_us` are before the impact. Without `launch_us`: the first `flashes_at_rest` flashes of the frame (section 8.2 step 6), and `impact_us` is `None`. Without both: no club speed (`no_launch`).
3. The club images before the impact and their flash numbers, in each camera with a ball at rest. The direction `u` of the movement in the image: from the centre of the ball at rest to the first moving ball image of the camera (else the direction of the other camera, else +x). Along `u`, `s` = (point − centre of the ball at rest) · `u`.
   - The candidates are the club observations of the frame with a confidence of `club_confidence_min` (0.3) or more whose box has its leading edge (the largest `s` of its four corners, the face side) more than `club_before_margin_radii` (1.0) × the radius of the ball at rest behind the centre of the ball. Before the impact the face is behind the back of the ball; after the impact it is ahead of it. The centroid of a long head is not a good test: after the impact the centroid of a driver head is 1.85 to 2.57 radii behind the centre of the ball (review of task V6-T2, finding B1).
   - The candidates are put in the sequence of `s` of their centre (the nearest to the ball first). The nearest gets the last flash before the impact, the next the flash before it, and so on, only if the numbers are certain.
   - The check with the impact time (when `impact_us` is known and 2 or more flashes are before the impact): if the nearest image is the image of the last flash `k`, its face moves on at the speed of the last interval, thus the leading edge of its box is `spacing` × (`impact_us` − `t_k`) / (`t_k` − `t_(k-1)`) behind the back of the ball, or less (the box of a head is ahead of its face point: the sole of a lofted face, the toe). `spacing` is the distance along `u` between the centres of the two nearest images. If the leading edge is farther by more than `club_spacing_tolerance` (0.35) × `spacing`, the image of the last flash is missing: the nearest image does not get the last number, and the next pair is checked.
   - The count: the numbers are certain if each flash before the impact has one image, or if the images that are missing are outside the image (the position of the earlier flash, from the last spacing, is outside the image). A box that touches the edge of the image (a head that the edge cuts: its centroid is not the centroid of the head) counts for the numbers but gives no point. Else only the nearest image has a certain number (when the impact time checked it), or no image.
   - The step does not use `ClubImage.flash` of the associate step (section 8.2 step 8): that rule is not correct when the frame also has club images after the impact (the long flash sequence of section 5.1 has 5 or 6 of them).
4. Position of the club point for each flash. `"stereo"`: the mid-point of the two lines of sight, only for the flashes whose number is certain in the two cameras (consecutive, from the latest one back; 2 or more), with the epipolar check, the angle check `stereo_angle_min_deg` and the check that the point is in front of the two cameras. The epipolar limit is the larger of `club_epipolar_max_px` (10 px) and 4√2 × `club_point_sigma_px` (17.0 px for 3 px): the epipolar distance has the uncertainty of the two points; with a fixed 10 px, 49 of 2000 Monte Carlo trials with 3 px and 241 of 2000 with 4 px changed the method; with the scaled limit 0 and 0. Else `"ball_depth"` of camera A if it has 2 points with certain numbers or more, else of camera B (camera B needs a valid pose): the point of the line of sight on the vertical plane through the ball at rest along the target line (assumption A8). The plane comes from the session calibration (its normal is column 2 of `R_unit_fixture`), else from the nominal orientation of section 8.5 (`fit.nominal_r_unit_fixture`; without a camera calibration this is the plane of constant depth of camera A). The club head model (issue #166) puts the reference point of the club at the impact point of the face, on this plane at the impact; before the impact the club arc leaves the plane (section 15, A8). The step does not mix the two methods: a stereo point and a `"ball_depth"` point of the next flash have different depth errors, and their difference goes into the speed.
5. Speed: the distance between the positions of the last two club points before the impact, divided by their time difference. With 3 points or more, and the speeds of the last two intervals within `club_spacing_tolerance` (35 %) of the larger one: the straight-line fit of the last 3. The long flash sequence has 2 flashes before the impact, thus 2 points. The value is the mean speed of the last interval, not the speed immediately before the impact (review finding B7, numbers of the reviewer): on an arc the chord gives −0.006 % to −0.012 %; an acceleration of the head of ±200 m/s² gives approximately ∓0.7 % to 1.4 %, ±1000 m/s² approximately ∓3.4 % to 6.8 %. The uncertainty does not contain it (the synthetic club has a constant speed).
6. Uncertainty: the numeric Jacobian of the velocity against each image coordinate of the points, with the standard uncertainty `club_point_sigma_px` (3 px, first value: the centre of a region is less accurate than a circle fit). The integration of Vision 6 kept 3 px: σ_p of section 7.3.2 is not a measure of the speed error (review of pull request #213, finding A5), and the stereo pairs of the real detector in the benchmark (section 14, item 19; 3 before the review of the integration, 2 after it) have errors of +2.4 % to +6.4 % with a reported uncertainty of 2.4 % to 3.1 %: a bias of the club point, not a random point error that a smaller or larger value describes. Never a value below the measured point error. For `"ball_depth"`, also two depth parameters of all the points: the offset of the points from the plane (`club_depth_sigma_m`, 20 mm, assumption A8) and the change of the offset for each metre of distance from the ball (`club_depth_slope_sigma`, 0.10; without a session calibration the aim of the nominal orientation adds `tan(club_nominal_aim_sigma_deg)` = tan 5° in quadrature). For `"stereo"`, the relative scale uncertainty of the session calibration (`scale_error_ratio_sigma`) adds to the speed, as for the ball speed (section 8.4). The speed is the length of a velocity with noise: the noise gives a bias up (review finding B8, numbers of the reviewer): +0.24 % at 0.5 m and +0.96 % at 0.7 m with 3 px, less than 0.25 % with approximately 1.5 px. The value is not corrected.

   The point error that a `measured` club speed needs (1.5 %, section 10.2; review finding B9 and the oracle of task V6-T2, stereo, drivers of `club-cover`; the uncertainty is proportional to the point error):

   | Profile | 0.5 m | 0.6 m | 0.7 m |
   | --- | --- | --- | --- |
   | study (8 flashes) | 2.1 px to 2.3 px | 1.7 px to 1.9 px | 1.46 px to 1.59 px |
   | study-7 (7 flashes) | 2.4 px to 2.6 px | 1.9 px to 2.1 px | 1.6 px to 1.7 px |

   A slower swing needs less: approximately 0.7 px for 25 m/s at 0.7 m. With 3 px the club speed is never `measured`.
7. `impact_us` = `launch_us` − `T · e / (1 + e)` (section 8.4 step 5, assumption A9). `T` depends on the speed of the face along its normal (the Hertz law: 449 µs for a driver at 45 m/s, 480 µs for a pitching wedge at 37 m/s), and `e` on the club. Half the contact time (225 µs) is correct only for `e` = 1. Task V6-T2 selected a constant: `impact_before_launch_us` = 195 µs with the standard uncertainty `impact_before_launch_sigma_us` = 17 µs. The club head model (`flopshot.synth.objects.club`) gives 164 µs to 231 µs, mean 195.0 µs, standard deviation 14.4 µs over the 100 planned shots of the set `club-cover`, and 161 µs to 239 µs, mean 199.1 µs, standard deviation 16.9 µs over the set `two-images`. A model of each shot is not selected: the speed of the face along its normal and `e` are not known before the club speed. `impact_sigma_us` = hypot(`launch_sigma_us`, 17 µs). The associate step (section 8.2 step 5: the launch window of the microphone) and the fit (section 8.4, `mic_launch_difference_us`) use the same value: `contact_half_us` changed from 225 µs to 195 µs with this step (settings 0.6.0). The change did not change a ball value of the 150 records of the `ci` sets (section 14, item 14).
8. The microphone: `mic_impact_us` is `mic_us` minus the sound delay (`associate.impact_from_microphone`), `mic_difference_us` = `impact_us` − `mic_impact_us`. The radar: `radar_club_difference` and `radar_ball_difference` as in the table, each only when the two speeds exist. After the quality step, `club_differences` applies the null rules of `analysis.json` ([shot record format](shot-record-format.md), section 12.7): `radar_club_difference` is `None` if the club speed has the status `none`, `radar_ball_difference` if the ball speed has the status `none`; `impact_us` and `mic_difference_us` are `None` if the launch time has the status `none`. The comparison report (task V6-T4) uses them.
9. Status (`quality.with_club`, section 10.1): `estimated` at best for `"ball_depth"` (`one_camera`), without a camera calibration (`no_camera_calibration`), without the scale uncertainty of the calibration (`calibration_scale_not_known`) and when the radar club speed disagrees (`radar_disagrees`). Then the limits of section 10.2 (1.5 % and 6 %). The radar club speed is in `radar.club_speed_mps` of `analysis.json` only; it never gives `shot.club_speed_mps`.

The microphone time and firmware 0.6.0 (controller protocol version 4, issue #162). During the flashes of a shot, the firmware ignores the microphone only near each flash: from 20 µs before the planned start of each flash to the planned start plus 200 µs plus the flash width plus `mic_blank_after_us` ([controller link](controller-link.md), sections 9.1 and 9.2). A sound edge in these intervals is not `mic_us`. The firmware records the first such edge in `mic_blank_us` of the controller record (section 9.3 of the controller link). If `mic_blank_us` is not `null` and `mic_us` is later, the impact sound possibly started in a blanked interval: the impact time from the microphone is then possibly late. If `mic_blank_us` is not `null` and the shot has no `mic_us`, the sound possibly came only during the flashes. The check `impact_time` of the capture app tells it ([shot record format](shot-record-format.md), section 11). Task V4-T5 adds the rule of open item 8 of section 14 (`pipeline.mic_possibly_late`): if `mic_blank_us` and `mic_us` are numbers and `mic_us` is later, the associate step gets no impact time as a hint, and the fit gets no microphone time (thus no `mic_contradiction` and no flag `mic_disagrees` from it). The club step keeps the microphone time for `mic_difference_us`: that value is a comparison, not evidence of a value. Until task V5-T1 gives `sound_delay_us`, `record_input` gives no microphone time, thus the rule has no effect now.

Cases that fail (`ClubResult.reason`; `club_speed_mps` is `None` and the method is `"none"`):

- `no_ball_at_rest`: no association or no position of the ball at rest.
- `no_launch`: no launch time and no count of the flashes at rest.
- `few_club_images`: fewer than 2 club images before the impact in each camera. For example all the flashes after the impact (no club image before the impact), the club head outside the frame or only the shaft in the frame, or club images that overlap and that the detector cannot separate (confidence below `club_confidence_min`).
- `ambiguous` (added by the review of task V6-T2): a camera has 2 club images or more before the impact, but no camera has 2 with a certain flash number (step 3): an image of the last flash is missing, an image between two others is missing, or the frame has more images than flashes before the impact.
- `no_lens`, `no_pose`, `parallel`, `behind_camera`, `epipolar`, `non_finite`: no club point is possible in a camera that has 2 certain points or more (as section 8.3), or the stereo points fail the epipolar check and no camera can give `"ball_depth"`.

When the frame has a club observation with a confidence of `club_confidence_min` or more (the club images of the association are only these: `pipeline._with_club_images`, integration of Vision 6), a failure gives a cause of the quality step (best status `none`, section 10.1) with the text of `ClubResult.text`, and a note in `cameras.<x>.text` (after the other text of the camera, with "; "): for `few_club_images` the note "club: N club head image(s) before the impact (2 needed)" in each camera with fewer than 2; for `ambiguous` the note "club: N club head image(s) before the impact, flash numbers not certain" in each camera with 2 or more; for the other reasons "club: " and the text, in each camera. A shot without a club observation gets no cause and no note. With 2 or more certain points in one camera only: `"ball_depth"`, `estimated` (owner decision 3 of Vision 6: the estimate that this section describes).

Not a failure, an error of the speed: the detector gives the centroid of the head region, not the face point of the truth. The silhouette of a head that is long along the line of sight changes with the direction of view, thus its centroid moves on the head from one flash to the next. With the head solids of the club model (no render; 60 planned records of `club-cover`, study and study-7, 0.5 m to 0.7 m) the stereo club speed from head centroids is −0.1 % to +9.6 % (the mean of each group +3.9 % to +5.2 %) against the truth, more than the reported uncertainty in some records (|z| up to 3.9). A point nearer to the face (for example from the leading edge of the head) is a question for the detector (task V6-T1, section 7.3.2). With the points of the real detector 1.4.0 (section 14, item 19) the 10 club speeds of the benchmark are +2.4 % to +12.9 % too large.

### 8.7 Step 7: spin

| Item | Value |
| --- | --- |
| Input | The moving ball images and their pixels, the `BallPositions`, the `BallFit`, the orientation (`R`), the ball type and the club of the labels, the definition of the marking pattern (task V8-T1) |
| Output | `SpinResult` |

Definition (owner decision, 8 December 2026): FlopShot gives the spin as OpenGolfSim takes it, a spin speed and a spin axis. `spin_rate_rpm` is the part of the spin vector `ω` that is perpendicular to the direction of the ball `u = v / ‖v‖`: back spin and side spin, without the spin about the direction of travel:

    spin_rate_rpm = √(‖ω‖² − (ω · u)²) × 60 / (2π)

`spin_axis_deg` is the direction of that part ([coordinate frames](vision-frames.md), section 8.3; positive is a hook, as OpenGolfSim). The pair goes to OpenGolfSim with no conversion. The synthetic truth (task V2-T2) and the comparison with reference data use the same definition. For a usual shot, the difference from the full length `‖ω‖` is less than 0.5 %.

`SpinResult`:

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `spin_rate_rpm`, `spin_rate_sigma_rpm` | float or `None` | RPM | The spin rate (the definition above) and its standard uncertainty |
| `spin_axis_deg`, `spin_axis_sigma_deg` | float or `None` | deg | The spin axis and its standard uncertainty |
| `omega_target_radps` | `Vec3` or `None` | rad/s | The full spin vector in the target frame ([coordinate frames](vision-frames.md), section 8.1). Not in the file. |
| `method` | text | - | `"pattern"` (measured from a marked ball), `"model"` (section 8.7.2) or `"none"` |
| `orientations` | tuple of (`flash`, quaternion, `sigma_deg`) | - | The orientation of the ball for each flash, in the unit frame, and its uncertainty for each axis (degrees; section 8.7.1 step 9). Not in the file. |
| `model_club` | text or `None` | - | The row of the club table that the spin model used (section 8.7.2). Not in the file. Added by task V4-T8. |

#### 8.7.1 Spin from a marked ball (Vision 8, tasks V8-T2 and V8-T3)

Modules: `flopshot/analysis/pattern.py` (the pattern as data), `flopshot/analysis/orientation.py` (the orientation of one ball image, task V8-T2, issue #103) and `flopshot/analysis/spin.py` (the spin, task V8-T3, issue #104). The module texts give the details and the settings (`SpinSettings`). Version of the spin step: `spin.SPIN_VERSION` 1.0.0 (analysis 0.9.0).

1. **Which ball.** Only a ball of the type `marked` or `radar-marked` (`labels.ball`, [shot record format](shot-record-format.md), section 5.2), and only when the fit of the trajectory is `"ok"` (`pipeline.measured_spin`). For a different ball the analysis does not call the spin step: the result is the result of the analysis without Vision 8 (section 8.7.2). When the spin step gives no spin, the model of section 8.7.2 gives the spin rate as before (`select_spin`).
2. **The pattern is data.** The analysis uses the NOMINAL pattern (owner decision of 17 December 2026): the directions and the diameters of the dots of the file `patterns/dot-pattern-<name>.json` of the analysis package (a copy of the file of the jig, `hardware/ball-marking-jig`; a test makes sure that the two are equal). It does not measure the dots of each ball. The pattern is `a1` (provisional, see below). A different pattern is a different file: the method does not change. A pattern can also have bands (great circles with a width).
3. **The orientation of each image** (`orientation.py`). The circle of the detector on the full frame (not a crop) gives the line of sight and the distance of the ball; each pixel inside 0.96 `r` gives a normal on the sphere. The light comes from the image: a robust least-squares fit of the spherical harmonics of degree 2 or less to the grey levels, without the dark pixels of the marks and the saturated pixels (the analysis does not know where the strobe is). The observed albedo (the grey level divided by the fitted light) is compared with the pattern blurred on the sphere (a weighted correlation, the score). A search over all orientations (8192 grid orientations, then refinement with less blur: 8, 4, 2 and 0.6 degrees) is done only for the anchor images; the other images are refined from a prediction (step 5). The detector uncertainty of the circle is not used: on a marked ball it is too small (the detector fit ratio is up to 1.36, section 7.3 step 6a). The orientation uncertainty of an image comes from the scatter of the images about the fit of step 6 (see step 9), not from the score of the image.
4. **Images that give no orientation**, each with a reason (`ImageOrientation.reason`, `spin.IMAGE_REASONS`): `saturated` (more than 5 % of the pixels inside the circle at 250 or more), `club` (a club observation covers a part of the circle), `edge` (the circle is not fully in the frame), `touches` (a merged image, or another ball image of the same frame nearer than the sum of the radii plus 2 px), `no_light` (the light fit fails, for example a dark image), `few_marks` (fewer than 2 marks with 15 used pixels or more are in view), `low_score`, `no_match` (more than 10 degrees from the prediction), `outlier` (step 6) and `not_searched` (the image passed the checks before the search but the step did not search it, for example because no anchor was accepted). The checks `club`, `edge` and `touches` are made before the search (`spin.image_check`), `saturated` and `no_light` in the pixel step (`orientation.image_pixels`), `few_marks` and `low_score` after the search.
5. **Anchors and tracking.** The anchor: the search of all orientations in the largest image of one flash, refined in the image of the other camera at the same flash (the orientation in the unit frame is the same in the two cameras). It is accepted when the two cameras agree within 6 degrees (one camera only: when the margin of the score to the second-best orientation is 0.15 or more). A second anchor at the next flash: first a search near the prediction of the spin model (back spin at the model rate), then the search of all orientations. The other images are refined from the prediction of the spin of the accepted images, flash by flash.
6. **Fit** (`fit_spin`). One orientation `R0` and one spin vector `ω` (unit frame) for ALL accepted images of the two cameras and of all flashes, with the REAL time of each flash (`association.flashes`, the times of the strobe; the times between the flashes need not be equal): `R(t) = Exp(ω (t − t_ref)) R0`. Gauss-Newton on the rotation vectors of `R_i R(t_i)ᵀ` (1 degree for each axis). Outliers: the image with the largest residual angle is removed while that angle is more than 4 degrees and more than 4 times the robust scale of the residuals, then the fit is done again. One gross error thus does not spoil the spin. At least 3 images of 2 flashes or more must stay, else no spin (`SpinMeasurement.reason` `fit_failed`).

   The reasons of a shot without a measured spin (`SpinMeasurement.reason`, `spin.SPIN_REASONS`): `no_images` (fewer than 2 flashes with a usable image), `no_anchor` (no anchor accepted in the first 3 flashes that were tried), `few_orientations` (no second anchor), `fit_failed` (the fit of this step gives no result: too few images after the outliers, or a singular fit), `rate_too_high` and `turns_unknown` (step 7), and `error` (the spin step raised an exception: `pipeline.measured_spin` logs it, puts the text of the exception in `SpinMeasurement.detail` and the shot gets the spin of the model; the shot does not fail). In each case the model of section 8.7.2 gives the spin rate.
7. **Number of turns** (owner decision 3 of 17 December 2026). The rotation between the first two flashes of the fit gives an angle `φ` and an axis `n`; the candidates `(φ + 360° k) · n / Δt` (a negative `k` is the opposite sense) up to 16 000 RPM give the same images at these two flashes. Each candidate is fitted (step 6). The candidates whose `chi2` is less than the best `chi2` + 25 fit the images (with equal times between the flashes all candidates fit equally; unequal times can exclude some). Of these, the candidate nearest to the spin of the spin model of section 8.7.2 is the result: the model spin is a back spin at the model rate, and the distance is the length of the difference of the two spin vectors without the spin about the direction of the ball. Thus the model also refuses the opposite sense (a top spin with a similar rate). The images give the value; the model only selects the number of turns. Without a model rate (no club label): when only one candidate fits the images it is the result; when more than one fits, nothing can select, thus no measured spin (`turns_unknown`). When no candidate is 16 000 RPM or less (the rotation between the two anchors needs a higher rate: a real spin of more than 16 000 RPM, or a wrong anchor orientation; at 1750 µs a rotation of 168 to 180 degrees), no measured spin (`rate_too_high`). `SpinMeasurement.turns_disagree` tells when the candidate with the smallest `chi2` is not the selected one. With 1750 µs between the flashes, the rotation between two flashes is less than 180 degrees up to 17 000 RPM: there is only one candidate up to 16 000 RPM and the model does not select. It selects with longer times between the flashes (issues #98 and #286; see the results).
8. **Values.** `omega_target_radps = R_unit_fixtureᵀ · ω` (the aim and the level of the session calibration, as the velocity, section 8.5), then `spin_rate_rpm` and `spin_axis_deg` with the definition above. The spin axis is not defined if `spin_rate_rpm` is less than 100 RPM: its status is then `none`.
9. **Uncertainty.** The covariance of `ω` from the fit, multiplied by `max(1, chi2 / dof)`, through the numeric Jacobian of the spin rate and of the spin axis. The uncertainty of the spin axis contains the uncertainty of the level of the session calibration (`hypot`). Thus the flags of the session calibration (section 10.1) apply to the spin axis. The uncertainty of the orientation of each image of the fit (`ImageOrientation.sigma_deg`, each axis, degrees) is `1 degree × sqrt(max(1, chi2 / dof))` of the fit (`spin.image_sigma_deg`): the scatter of the images about the fit, with 1 degree (`orientation_sigma_deg`) as the lowest value. Each image of one shot has the same value. The orientation of a flash in `SpinResult.orientations` (the mean of the cameras) has the same value, not divided by the square root of the number of cameras: the errors of the two cameras at one flash are not independent (the same dots are in view). The value does NOT contain an error that is common to all images of the shot: a turn of the ball frame, as in the near-symmetry below, or the part of the placement error of the dots that all images see. On rendered shots with the dots moved by 1.5 degrees (5 shots, 47 images, `tests/test_analysis_spin_records.py`) the angle error divided by this uncertainty has a median of 1.28 and a largest value of 2.1 (a 3-D Gaussian error of this uncertainty gives a median of 1.54).
10. **Status** (`quality.with_spin`, section 10). The best status is `measured`. The flags of section 10.1 apply as to the other values (for example `saturated` gives `estimated`). A top spin result (a spin axis of more than 90 degrees from back spin) is not possible for a full swing or a chip: the two spin values then get `estimated` as their best status.

The marking pattern (task V8-T1): [the ball marking pattern study](ball-marking-pattern.md) recommends a pattern from synthetic images. The recommendation is provisional: the owner selects the pattern, and the infrared examination (#134) must confirm it.

Uncertainty of the first design: with an orientation error `σ_o` (degrees) for each image, `σ_rate ≈ √2 · σ_o / (360 · Δt) × 60` RPM for 2 images. For `σ_o` = 2 degrees and Δt = 1.5 ms, this is 314 RPM. This formula is an UPPER VALUE: the marking pattern study found it high by a factor of approximately 1.6 to 5 ([ball marking pattern](ball-marking-pattern.md), section 5.3). The method uses the uncertainty of the fit of all images (step 9), not this formula.

Cases that fail (no spin, the model of section 8.7.2 gives the spin rate):

- Marks that do not show: saturated images, an ink that does not show in infrared light (vision plan, section 7), too few marks in view.
- Images that touch: a slow shot (for example `LW`) at 1750 µs between the flashes gives overlapping ball images (issue #100). On the synthetic sets below, all `no_images` failures are of this kind or saturated.
- Fewer than 3 usable images of 2 flashes.
- A spin of more than 16 000 RPM (`rate_too_high`, or a wrong number of turns), or a spin for which the spin model selects the wrong number of turns (only with longer times between the flashes).
- No model rate (no club label) and more than one number of turns that fits the images (`turns_unknown`; only with longer times between the flashes).

Results (synthetic, the build agent of pull request #303, development PC, 17 December 2026). Full swings, 8 flashes at 1750 µs, profile `measured`, the sessions of `flopshot.synth` (`full-driver`, `full-woods`, `full-hybrids`, `full-irons`, `full-wedges`), 0.5 m and 0.7 m, the pattern `a1` with a random orientation of each ball. Two sets of balls: the nominal dots (40 shots), and each dot of the rendered ball moved by a random error of 1.5 degrees (an assumption, section 8.1 of the pattern study; 72 shots, and 16 low driver shots of 1800 RPM to 2600 RPM). The analysis uses the nominal pattern in both sets.

| Set | Shots | Measured spin | Spin rate error (median / largest) | Spin axis error (median / largest) | Orientation error of an image (median / 95 % / largest) |
| --- | --- | --- | --- | --- | --- |
| Nominal dots | 40 | 38 | 0.02 % / 0.18 % | 0.02° / 0.13° | 0.07° to 0.11° / 0.15° to 0.26° / 0.37° |
| Dots with an error of 1.5° | 72 | 66 | 0.32 % / 2.0 % | 0.12° / 0.72° | 1.35° to 1.46° / 2.6° to 3.8° / 4.8° |
| Low driver, dots with an error of 1.5° | 16 | 16 | 0.56 % / 1.5 % | 0.28° / 0.69° | 1.32° to 1.54° / 2.4° to 3.3° / 3.9° |

The orientation errors are for each camera and each distance (the range over the 4 groups). The limit of the orientation error of an image is thus: with the nominal dots 0.5 degrees; with dots of 1.5 degrees error a median of 2 degrees, 95 % within 4 degrees and none above 5 degrees for each camera and distance. A wrong orientation of a full shot (found by the benchmark of Vision 8, pull request #304): in 1 of the 104 shots of the set `spin-nominal` (a driver at 2195 RPM, 0.5 m) all the images of the two cameras have the same error of 23 degrees with a score of 0.996: the visible part of the pattern is almost the same after that turn of the ball (a near-symmetry of the visible dots), and a low spin shows almost the same part of the ball in all flashes. The error is the same in each image (a turn in the ball frame), thus the rotations between the flashes and the spin are correct (spin rate error 0.05 %, spin axis error less than 0.15 degrees). The orientation of an image is therefore not always within the limit above; the spin is. A second case (found by the review of pull request #303; numbers of the reviewer): `full-irons`, shot index 6, 0.5 m, 6500 RPM, the dots moved by 1.5 degrees (pattern seed 33), with the club head in the scene: the 4 used images (flashes 4 and 5, both cameras) have orientation errors of 67.3 to 69.1 degrees with scores of 0.88 to 0.93. Again the error is the same turn in the ball frame in each image, thus the spin is correct (spin rate +1.7 %, spin axis +0.52 degrees). In 35 marked shots of the reviewer (16 of them low driver shots) no wrong spin from a near-symmetry was found; a wrong spin from this cause is possible but was not shown. The uncertainty of an image (step 9) does not show such an error: it is common to all images. Not corrected: the spin is the result of the analysis (the orientation of an image is not in `analysis.json`); a change of the method is a decision of the owner. The images use the time of each flash; with unequal times between the flashes (`tests/test_analysis_spin_records.py`) the errors are the same. The failed shots (6 of 72, 2 of 40) are `LW` shots with the ball images touching or saturated (reason `no_images`). The ratio of the real error to the uncertainty (dots with 1.5° error, 66 shots): RMS 1.07 for the spin rate (largest 3.7) and 0.58 for the spin axis (largest 2.0). With the nominal dots the uncertainty is much too large (RMS 0.06): the fit assumes 1 degree for each image, and the scatter of the nominal images is approximately 0.1 degree. The status of the measured shots: `measured` (47 of 66), or `estimated` with the flag `saturated` of section 10.1 (19 of 66: a moving ball image of the trajectory fit has a saturated share of more than 0.1).

Time of the analysis of one shot (the development PC, 8 processor threads, no other work; the smallest of 2 runs of each shot; the dots with 1.5° error, 72 shots): a marked ball median 1.57 s at 0.5 m (20 shots, largest 1.78 s) and 1.47 s for the other 52 shots (0.7 m and the extra driver and wedge sessions, largest 2.09 s: 1 shot of 72 is above the 2 s of the live budget); the same records with the label of a plain ball 1.27 s and 1.06 s (median). The spin step: median 0.30 s and 0.45 s, largest 0.70 s. The spin step uses 4 threads (`SpinSettings.workers`). The blurred mark fields of the pattern are made once in each process (approximately 0.7 s, not in these times).

Longer times between the flashes (only 0.5 m, 8 shots each): 3000 µs, 7 of 8 shots measured, the errors within 0.8 % and 0.5°; 3500 µs, 8 of 8 measured, 2 candidates of the turns in each shot, the data prefer the wrong candidate in 3 shots and the spin model selects the right one in all 8 (errors within 0.8 % and 1.2°). With the selection by the rate only (an earlier version), the opposite sense was selected in 4 of these 8 shots (a top spin with an axis error of 180 degrees). The strobe 2.5 times brighter (`full-irons`, 0.5 m, 4 shots): the fit of the trajectory is `"ok"` in the 4 shots, but all moving ball images are saturated (`saturated`), thus no measured spin; the model gives the spin rate. Chips (8 shots): 2 measured (errors within 0.5 % and 0.3°); the others have saturated or touching images, or no fit of the trajectory.

#### 8.7.2 Spin from a model (task V4-T8)

For a ball that is not marked, and for a marked ball when the measurement of section 8.7.1 gives no spin, the analysis gives a spin rate from a model (owner decision). Thus the output does no physics. Module `flopshot/analysis/spinmodel.py`.

- Inputs: the club of the labels (`labels.club`), the ball speed and the vertical launch angle of this record.
- Output: `spin_rate_rpm` and its uncertainty, with `method` `"model"`. Its best status is `estimated`. It is never `measured`.
- `spin_axis_deg` gets the status `none`.
- The task V4-T8 makes the model, its values and its uncertainty. It also tells what the model gives without a club label.
- The model does not run if the ball speed or the vertical launch angle has the status `none`. It runs with an `estimated` ball speed or vertical launch angle.

The model, first version (task V4-T8):

1. A table gives for each club a reference shot: the usual spin rate `S_ref` at a reference ball speed `v_ref` and a reference vertical launch angle `vla_ref`. It has a row for each club of [shot record format](shot-record-format.md), section 7, except `PT`. The case of the club label does not matter (`"Dr"` is `DR`). The label `"Driver"` (any case) is an alias of `DR`.
2. `spin_rate_rpm = S_ref × (v / v_ref)^a × (vla / vla_ref)^b`. Each row of the table has its exponents `a` and `b`. The ratio `v / v_ref` is limited to 0.3 to 1.3, the ratio `vla / vla_ref` to 0.5 to 2.0, and the spin rate to 500 RPM to 12 000 RPM.
   - The irons, the hybrids and the wedges: `a` = 0.5 and `b` = 0.5. For `a`, 1 is the same spin loft with a faster swing, and 0 is the observation that good and weak players have similar averages for one club. From the ground, a higher launch with the same club usually comes from more dynamic loft, thus more spin.
   - The driver and the fairway woods (`DR`, `3W`, `5W`, `7W`): `b` = 0. The vertical launch angle does not change the spin. A driver from a tee gets a higher launch from a hit up and a hit high on the face, and these go with less spin, not more. The model does not know the angle of attack or the point of impact, thus it does not use the angle for these clubs. The fairway woods get the same rule (a tee or a sweep).
   - The driver: `a` = 0 (issue #194). The ball speed does not change the spin. The amateur data of the driver give 2831 RPM to 3287 RPM from 111 mph to 161 mph ball speed, with no rise with the speed (see "Source of the table values"). Over the groups the spin falls a little as the speed rises (a least-squares exponent of −0.28 for the nine groups), because a better player has less spin loft. A negative exponent is not used: there are no data below 111 mph, and the spin would rise with no limit at low speeds.
   - The exponents of the other rows are first values. No data in the repo supports them. Change them when real data is available (issue #138).
3. The uncertainty is 30 % of the spin rate (k = 1). With the limits of section 10.2, the confidence `c_u` is 0.72.
4. No club label, a club label that is not in the table (a name that the user added, for example `"7 iron"`) and the putter (`PT`, not a full swing) give no value: the spin rate has the status `none`. The reason: without the club, the ball speed and the vertical launch angle do not tell the spin well enough. A driver and a long iron or a hybrid launch at about the same angle, but the driver has about 0.6 times the spin. A straight line of the reference spin over the reference angle of all rows (least squares) gives 1.61 times the spin of the driver row. That error is more than the estimated limit of 50 % (section 10.2). An output must decide what it sends when a record has no spin value.
5. A measured spin (section 8.7.1) takes precedence: the model is the result only if no measured spin rate is available (`select_spin`; the seam is `pipeline.measured_spin`).
6. Limit: the model does not know chips, pitches or topped shots. For these it gives the spin of a full swing with the status `estimated`. For example, `SW` at 15 m/s and 35° gives about 6700 RPM, and a topped `7i` at 45 m/s and 8° gives about 4600 RPM.

Source of the table values (issue #194; owner decision of 12 December 2026: amateur numbers, not tour numbers). A row uses amateur data where a usable public source exists. The other rows keep the tour value, scaled with the ball speed. The field `source` of each row tells its kind, and `spinmodel.SOURCES` gives the citation and the date. The source report (each source that was examined, with its date, its player group and the judgement of its quality) is in [spin model sources](spin-model-sources.md).

- A usable amateur source is a public table of a launch monitor maker or of a research body that gives, for one club and one described group of amateur players (handicap or speed), the mean ball speed, the mean launch angle and the mean spin rate measured on the shots of these players. A target value, an optimizer value or a value of a fitting guide is not usable. A value that is not traced to such a table is not in the table.
- `amateur_average`: only `DR`. The TrackMan Combine averages, male amateur, the group "average golfer" (handicap 14.5): 133 mph, 12.6°, 3275 RPM (TrackMan articles of 23 September 2024). This group is the reference shot because TrackMan gives it as the average male amateur, and the user of this product is an amateur. With `a` = 0 the model is −0.4 % to +15.7 % from the means of all nine amateur groups of that source (male and female, scratch to handicap 15). The data cover ball speeds of 111 mph to 161 mph only; the model gives 3275 RPM also outside that range. Near tour speeds it is high: 22 % above the old PGA Tour average (167 mph, 2686 RPM) and 28.7 % above the PGA Tour average of 2023 (171 mph, 2545 RPM).
- `tour_average`: `3W`, `5W`, `3H` (the "hybrid" row of the source), `3i` to `9i` and `PW`. The TrackMan PGA Tour averages of the table before the update of 2 May 2024 (TrackMan support attachments; the driver row of that table is also in R&A report R07 of November 2019). No usable amateur source was found for these clubs. The table of 2 May 2024 (data of 2023) has spin rates that differ by 5.2 % or less and ball speeds 2 mph to 4 mph higher, but its launch angles of the irons and the woods were not available as text. The older table stays because it has all three values of each club.
- `derived`: `7W`, `2H`, `4H` to `6H`, `2i`, `GW`, `SW`, `LW`. Interpolated or extrapolated from the tour rows by task V4-T8. No public source.
- Limit: for slow players the `3W` gives less spin than the driver. The tour rows of the fairway woods are scaled with the ball speed (`a` = 0.5), the driver is not. With the ball speed of each wood at the tour ratio to the driver ball speed (spin in RPM):

  | Driver ball speed | `DR` | `3W` | `5W` | `7W` |
  | --- | --- | --- | --- | --- |
  | 111 mph | 3275 | 2980 (−9 %) | 3546 | 3832 |
  | 125 mph | 3275 | 3162 (−3 %) | 3763 | 4066 |
  | 133 mph | 3275 | 3262 (−0.4 %) | 3882 | 4194 |
  | 161 mph | 3275 | 3589 | 4271 | 4615 |

  With the same player a 3-wood usually has more spin than a driver. Before issue #194 the `3W` was above the driver at all these speeds. No amateur data of the woods were found; a change of the woods is a decision of the owner.

The values are in `spinmodel.CLUB_SPIN`. Replace them when real data is available (issue #138).

Comparison with the synthetic truth (the 500 full swings of the sets `full-driver`, `full-woods`, `full-hybrids`, `full-irons` and `full-wedges` at the size `full`, the method of task V4-T8; measured again for issue #194): the mean ratio model / truth for each club is 0.84 (`3W`) to 1.12 (`DR`); the worst ratio of one shot is 0.53 (`3W`) to 1.80 (`DR`). The relative error has an RMS of 22 % (before issue #194: 20 %). 86 % of the shots are within 30 % of the truth (`|model − truth| ≤ 0.3 × truth`, the method of task V4-T8; before: 83 %); 83 % are within the stated uncertainty (`|model − truth| ≤ 0.3 × model`). For each set (mean ratio, RMS of the relative error, part within 30 % of the truth): driver 1.12, 33 %, 73 % (before: 0.85, 28 %, 59 %; 72 % within the stated uncertainty); woods 0.87, 21 %, 80 %; hybrids 1.00, 17 %, 91 %; irons 0.98, 15 %, 95 %; wedges 0.98, 18 %, 89 %. The synthetic truth spin is random in a range for each club and does not depend on the ball speed or the angle. The truths of the driver set are 1820 RPM to 4470 RPM. The RMS of the driver set is above 30 % because the amateur value (3275 RPM) is high in that range, not because the model is a constant: the best constant (2725 RPM) gives an RMS of 26.1 %, 3095 RPM (the mean of the male amateur groups) 29.2 %, 3275 RPM 32.6 %. The ranges come partly from the same tour averages. Thus this comparison is not an independent check of the model: it only shows that 30 % covers most of the spread of the synthetic data. The uncertainty stays 30 %: the model is within 16 % of the cited amateur driver groups, and no other data contradict it.

### 8.8 Step 8: quality

| Item | Value |
| --- | --- |
| Input | The results of the steps 1 to 7, the camera calibration and the session calibration that the analysis used, the movement status |
| Output | `Quality` |

`ShotValue`: one value of the shot data.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `key` | text | - | One of `ball_speed_mps`, `vla_deg`, `hla_deg`, `club_speed_mps`, `spin_rate_rpm`, `spin_axis_deg` |
| `value` | float or `None` | the unit of the key | The value. `None` if the status is `none`. |
| `uncertainty` | float or `None` | the unit of the key | The standard uncertainty (k = 1). `None` if the status is `none`. |
| `status` | text | - | `measured`, `estimated` or `none` (section 10.3) |
| `confidence` | float or `None` | 0 to 1 | Section 10.4. `None` if the status is `none`. |
| `method` | text or `None` | - | `"stereo"`, `"radius"`, `"ball_depth"`, `"pattern"` or `"model"`. `None` if the status is `none`. |

`QualityFlag`: one quality flag. A flag is for the full result. The notes for one camera go to `cameras.<x>.text` of `analysis.json`.

| Field | Type | Meaning |
| --- | --- | --- |
| `name` | text | The name of the flag (section 10.1) |
| `keys` | tuple of text | The shot data keys that the flag affects (section 10.1). Empty: all the result. |
| `value` | float, int, text or `None` | A value that tells more (section 10.1) |
| `text` | text | The flag in words, for the user |

`Quality`:

| Field | Type | Meaning |
| --- | --- | --- |
| `flags` | tuple of `QualityFlag` | The flags that apply, in the sequence of the table of section 10.1 |
| `examined` | tuple of text | The names of all the flags that this version of the analysis examined |
| `values` | dict of key to `ShotValue` | The six values of the shot data |
| `result` | text | `"ok"`: `ball_speed_mps` and `vla_deg` are `measured`. `"partial"`: one value or more is not `none`, but not the two values of `"ok"`. `"failed"`: no value. |
| `causes` | tuple of `StatusCause` | The rules of the first quality step that limited a best status: `name`, `keys` (shot data keys, and `launch_us` for the launch time), `best` (`estimated` or `none`), `text`. Task V4-T5 gives each a flag (section 10.1). In the memory only. Added by the review of task V4-T4. |
| `launch_status` | text | The status of `BallFit.launch_us`: `none` without a launch time, `estimated` if a cause limits it, else `measured`. In the memory only. Added by the review of task V4-T4. |

Section 10 gives the rules.

Task V4-T5 adds the flags of section 10.1 (`quality.flags_of`, `quality.with_flags`): `flags` has the flags that apply, `examined` the names of all the flags of section 10.1, and the confidence of each value is `c_u` times the factors of the flags (section 10.4). The causes below stay; each has a flag (section 10.1).

First version (task V4-T4, module `quality.py`). It gives the six values, their status (section 10.3), their uncertainty, `c_u` of section 10.4 and `result`. It sets no flag: `flags` and `examined` are empty (shot record format, section 12.6: no flag was examined). The rules of this version that limit the best status follow from the steps, not from a flag. Each is a `StatusCause` with the name of the flag of section 10.1 that it becomes, or a new name for the owner to accept (marked "new"):

- `one_camera`: the method `radius`: BS, VLA, HLA `estimated` (owner decision of 12 December 2026, section 10.3; until the second correction of pull request #227 only the HLA).
- `no_camera_calibration`: the default lens (`BallPositions.nominal_lens`, section 11.4): BS, VLA, HLA `estimated`.
- `no_session_calibration`: the nominal orientation (`LaunchAngles.orientation_source` `"nominal"`): VLA `estimated`; HLA `estimated`, or `none` if the aim is not known (section 8.5).
- `few_ball_images`: an ambiguous association (`Association.ambiguous` or `BallPositions.ambiguous`): BS, VLA, HLA and the launch time `estimated`. This is the best status of `few_ball_images` with `ambiguous` (section 10.1). Issue #231: when the values do not depend on the flash numbers (see "The rival assignments" below), the launch time only.
- Added by the review of task V4-T4, the contradictions of section 8.4 ("What the checks can find"): `launch_outside_window` (new) and `mic_disagrees` (new): BS and the launch time `estimated`; `radar_disagrees`: BS and the launch time `estimated`; `radius_contradiction` (new; a position of the fit or the ball at rest with `radius_contradiction`): BS, VLA, HLA and the launch time `estimated`; `calibration_scale_not_known` (new; `BallFit.scale_sigma_ratio` is `None`): BS `estimated`.

**The rival assignments** (issue #231, analysis 0.5.0, settings 0.8.0; `quality.rival_check`, `quality.count_independent`). The flag `rival` of the associate step (section 8.2 step 5) tells that another assignment of the flash numbers is almost as good. The values can still be certain: the most frequent rival is a shift of all flash numbers by one (one more flash at rest). Its cause: the ball at rest is saturated (its brightness gives a lower limit of the flashes at rest only) and the last images are outside the image (a missing image at the end is explained). A shift changes the time of each position by one period, not its place: with equal intervals of the flashes the path in space and its time scale stay, thus the speed and the direction at the launch point are the same; only the launch time moves by one period. The images do not tell the count in this case: the saturated ball at rest has the same image for 2 and for 3 flashes, and the geometry does not depend on the time. Thus the rule does not decide the count; it examines if the values depend on it:

1. The pipeline fits each rival of `Association.rivals` with the steps 3 to 5 (position, fit, reference), as the selected assignment, and gives the fits to `rival_check`. Each rival fit uses the ball at rest of the selected positions (`pipeline.rival_positions`, if that one is usable): thus the values of a rival are at the point of its path nearest to the same ball at rest as the selected values. Without this, a rival without a ball at rest (for example, it gives the image at rest a flash number) gave its values at its first position, and a rival with another image at rest gave them at another point of the path. The difference was then the turn by gravity between the two points (in the VLA and the speed, not in the HLA), not a dependence on the flash numbers (review of pull request #235, F2). Without a usable selected ball at rest, a rival keeps its own positions; the selected values and the rival values are then each at their first position.
2. A rival whose fit has the status `"rejected"` (the positions do not fit one path, or the speed or the direction is not possible, section 8.4) is not a possible assignment (`RivalCheck.rejected`). A rival without a velocity (the status `"none"`: fewer than 2 positions, for example one image in each camera) gives no values: the values do not agree. Example: `full-wedges`, `study`, 0.5 m, record 39 (two images in each camera) has 36 rivals, each with one image in each camera.
3. For each other rival, the difference of BS, VLA and HLA to the selected values. The values agree (`RivalCheck.agree`) if each difference is `rival_agreement_part` (0.2) of the measured limit `σ_m` of section 10.2 or less: 0.1 % of the value for BS, 0.05 degrees for VLA and HLA, and each rival gives each value that the selected fit gives. If all rivals are rejected, only the selected assignment is possible: the values agree.
4. `count_independent` is true if the values agree, `rival` is the only reason of `ambiguous` (in the association and in the positions), and step 5 gave all its rivals (`rivals_complete`: 6 rivals at most, `rival_check_max`). Then `few_ball_images` limits the launch time only (the cause has the key `launch_us`); BS, VLA and HLA follow the rules of section 10.3 without it. The flag `few_ball_images` stays (the flash numbers are not certain), with its factor 0.9 and its text "The values do not depend on them".
5. Then the uncertainty of BS, VLA and HLA includes the largest difference to a rival (root sum of squares). For a shift with equal intervals the difference is 0 (with the noise of the positions, as measured; see the measured results below).

Other reasons (`unused-on-path`, `launch-at-flash`, `no-line`, `no-launch`, `search-limit`, `hint-conflict`) keep the limit: the rule applies to the reason `rival` alone. A rival with a spacing error (the flash numbers 2, 4, 6 for 2, 3, 4) gives another speed and does not agree; a rival with one image more or less on the same path gives differences of the noise of one position (`tests/test_analysis_rivals.py`: HLA 0.094 degrees on a perfect study shot at 0.5 m with 0.25 px of noise) and does not agree. The rule does not assume equal intervals: it compares real fits. With flash intervals that are not equal, a shift moves the images to other intervals and the values differ; a small difference agrees and goes into the uncertainty (step 5), a large one does not agree (`tests/test_analysis_rivals.py`, a perfect study shot at 0.5 m, one interval longer: HLA difference 0.0118 degrees for each microsecond, thus 4.0 µs agrees and 4.5 µs does not; the review of pull request #235 measured a driver: 1 µs agrees, 5 µs does not).

The rule does not look at the number of cameras. For a result of one camera (the method `radius`) the flag `one_camera` keeps BS, VLA and HLA `estimated` (section 10.3, the owner decision of 12 December 2026; the second correction of task V4-T5). Thus a one-camera result whose only reason is `rival` and whose rivals agree has no `measured` ball value: the rule removes the limit of `few_ball_images` only, and `one_camera` stays (`tests/test_analysis_rivals.py`). The rival list has limits: step 5 gives the other assignments of one frame only (a rival changes the flash numbers of one frame; combinations over two frames are never fitted), and the hypotheses of each camera are limited before step 5 (the 30 best line hypotheses and the 6 best hypotheses with one moving image of each camera: `_HYPOTHESES_PER_CAMERA` and `_SINGLE_HYPOTHESES_PER_CAMERA` of `associate.py`, constants, not settings). A hypothesis outside these limits is never a rival, and no reason tells it. The time: one fit of the steps 3 to 5 for each rival (about 13 ms each, section 9.10).

Measured results (the benchmark of section 12.5.2, the run of analysis 0.5.0, 3000 shots, the sessions of the first run):

- Before the rule (analysis 0.4.0), at 0.5 m, sets of full swings, the shots outside reading (b) with the cause `few_ball_images`, `study` / `study-7`: `full-driver` 92 / 78, `full-woods` 78 / 64, `full-hybrids` 66 / 57, `full-irons` 61 / 42, `full-wedges` 19 / 11, `tee-offset` 56 / 41. Their association had the reason `rival` (alone in 90 of 100 shots of `full-driver`, `study`). The true count was 2 in each shot, inside the range. The most frequent rivals were shifts by one or two flash numbers.
- After the rule: `full-driver` 2 / 5, `full-woods` 3 / 0, `full-hybrids` 2 / 2, `full-irons` 3 / 2, `full-wedges` 13 / 7, `tee-offset` 2 / 3. At 0.7 m: `full-driver` 5 → 2 / 3 → 2, `full-woods` 1 → 1 / 2 → 2, `full-irons` 3 → 2 / 2 → 2, `full-wedges` 5 → 5 / 4 → 4, `tee-offset` 10 → 2 / 9 → 3.
- The shots that keep the cause, with their reasons. A shot with only one camera (`full-wedges`, `tee-offset`, 18 shots of the two distances) fails by `one_camera` in all cases. Two cameras: (1) `unused-on-path` (alone or with `rival`): a detection on the path that no flash explains. Frequently the image of flash 2 touches the ball at rest, and the detector gives circles of the merged region that are not on the ball (for example `full-woods`, `study`, 0.5 m, record 85). The rule does not apply. (2) `launch-at-flash` (alone or with `rival`): a camera gives flash 1 to an image near the ball at rest, so it is not certain whether flash 1 lit the ball at rest or the ball that moves. This is another question than the count of the flashes at rest. The rival check agreed in each of these shots, but the rule does not apply to this reason. (3) `rival` with more than 6 rivals (`rivals_complete` false): slow wedges with 2 images in each camera (`study` 0.5 m record 39; `study-7` 0.5 m 5 shots and 0.7 m 3 shots, all with `launch-at-flash` too). (4) `rival` with a rival that does not agree: `tee-offset`, `study-7`, 0.5 m, record 26 (HLA difference 0.23 degrees).
- The differences to the rivals that agreed (the 3000 shots; a difference is visible in `shots.csv` if it changes the uncertainty, rounded to 4 digits: about 0.003 m/s or 0.003 degrees and more). With the comparison at the same point (step 1): 2 shots, `study`, 0.5 m, `full-irons`, record 7 (BS 0.00024 m/s, VLA 0.00016 degrees, HLA 0.00065 degrees) and `study`, 0.7 m, `full-driver`, record 71 (BS 0.00060 m/s, VLA 0.00066 degrees, HLA 0.0034 degrees). In both, the selected ball at rest is in camera A only, and some rivals have the image at rest in the other camera or none: their moving positions are not the same. The differences are of the size of the noise of the positions. All other shots: 0 within the resolution of the table. Before the comparison at the same point (commit `273e0aa`): 25 shots with a visible difference (41 uncertainties), the largest `study-7`, 0.5 m, `full-driver`, record 64 (BS 0.0059 m/s, VLA 0.025 degrees, HLA 0; analysis again of the record). The cause: a rival without a ball at rest (record 64), or a rival that takes the first moving image of camera A as the ball at rest (`study`, 0.5 m, `full-driver`, record 23); its values were at another point of the path, and the difference was the turn by gravity (in VLA and BS, not in HLA).
- A result of one camera: in the benchmark run (commit 50dc811, before the merge of the second correction of task V4-T5) 2 VLA values became `measured` (`difficult-round`, 0.5 m, `study` record 18: error 0.011 degrees, `study-7` record 20: −0.032 degrees). With the rule of section 10.3 that is now in the base, `one_camera` keeps them `estimated`; the committed tables are from before that merge and show them, and 9 other one-camera VLA values, as `measured`.
- The "Complete when" of issue #231 (the count of the flashes at rest is not a cause of a failed shot in more than 2 of 100 shots of each cell at 0.5 m) can be counted in two ways. The choice is a decision for the owner:
  1. The count of the flashes as a cause: the shots of the two cameras that fail with only the reasons `rival` and `launch-at-flash`. At 0.5 m, `study` / `study-7`: `full-driver` 0 / 0, `full-woods` 1 / 0, `full-hybrids` 1 / 1, `full-irons` 1 / 0, `full-wedges` 3 / 5, `tee-offset` 0 / 2: 2 of 12 cells above 2 (`full-wedges`, both profiles).
  2. Each failed shot of the two cameras with the cause `few_ball_images` (also with `unused-on-path`, a question of the detector): `study` 2 / 3 / 2 / 3 / 5 / 1, `study-7` 5 / 0 / 2 / 2 / 6 / 3 (the same order of sets): 6 of 12 cells above 2.
- **The decision and the count in the benchmark** (owner decision of 13 December 2026, issue #231). A shot counts as "the flash count is a cause" only when rival flash numberings are the reason: a shot of the two cameras that is not inside by reading (b) of section 12.5.2, with the cause `few_ball_images` for BS, VLA or HLA, and with `rival` as the only reason of the associate step. A shot with `unused-on-path` (alone or with `rival`) is a cause of the detector (issue #100). A shot with `launch-at-flash` (alone or with `rival`) stays `estimated`: the rule of the rival assignments does not apply to it. The flag `few_ball_images` stays, with its factor 0.9, when the values do not depend on the count. The benchmark of Vision 4 counts this for each cell from the column `ambiguous_reasons` of `shots.csv`, and its check has the rule "2 of 100 or fewer in each cell at 0.5 m" (section 12.5.2, rule 3 of the part `full`). The analysis has no new rule for this.
- **Measured with this count** (13 December 2026; the Linux run of `main` at commit `6d25cfc`: analysis 0.6.0, settings 0.8.0, detector 1.5.0; the 24 sessions of the sets of full swings rendered on Linux from the seeds of the benchmark, 2400 shots; the run of the branch of issue #231 on the same sessions gives the same shots). The flash count is a cause in **0 of 100 shots in each of the 12 cells at 0.5 m**, and in 0 of 100 in each of the 12 cells at 0.7 m: the "Complete when" of issue #231 is met. The failed shots of the two cameras with the cause `few_ball_images`, in the order `full-driver`, `full-woods`, `full-hybrids`, `full-irons`, `full-wedges`, `tee-offset`, as `unused-on-path` + `launch-at-flash` for each cell (no shot has another class):
  - `study`, 0.5 m: 2 + 0, 2 + 1, 1 + 0, 2 + 1, 0 + 2, 0 + 0.
  - `study-7`, 0.5 m: 3 + 0, 0 + 0, 1 + 1, 1 + 0, 0 + 0, 1 + 0.
  - `study`, 0.7 m: 2 + 0, 2 + 0, 0 + 0, 2 + 0, 0 + 0, 0 + 0.
  - `study-7`, 0.7 m: 2 + 0, 1 + 1, 1 + 0, 2 + 0, 1 + 0, 3 + 1.

  The numbers 3 and 5 of the earlier count (count 1 above, `full-wedges`) included the shots with `launch-at-flash`: that count was "only the reasons `rival` and `launch-at-flash`". The count of the decision does not include them (owner decision of 13 December 2026, review of pull request #264: the count is `rival` only). For a comparison, the count 1 of before (`rival` only together with `launch-at-flash`, alone or with `rival`) on the present Linux run at 0.5 m, in the same order of sets: `study` 0 / 1 / 0 / 1 / 2 / 0, `study-7` 0 / 0 / 1 / 0 / 0 / 0. The largest value is 2 (`study`, `full-wedges`, records 57 and 61): no cell is above 2 with that count either, but the margin is 0 in place of 2.

  At 0.5 m, 619 of the 1200 shots have `rival` as the only reason (the count is not decided, the values do not depend on it); 605 of them are inside by reading (b), and the other 14 fail by another cause (12 with `radius_contradiction`, 2 with a rejected fit: a ball image that the edge of the frame cuts, issue #241). No failed shot has more than 6 rivals or a rival that does not agree. At 0.7 m, 16 shots have `rival` as the only reason; all are inside. These counts are not the counts of the committed tables of the development PC (Windows, commit `ac31bb4`): the tables of before have no column `ambiguous_reasons`, and 18 of the 2400 shots have another result or another cause on Linux than on Windows (the same seeds; reading (b): 2228 on Linux, 2226 on Windows). The cause of this difference is not examined; a probable cause is the random sample search of section 7.3 step 10, which finds a false circle or not with small differences of the pixels.

- **With detector 1.6.0** (analysis 0.7.0, issue #241; the same Linux sessions, 14 December 2026; section 12.5.2). The failed shots of the two cameras with the cause `few_ball_images` in the 24 cells: 7 (before: 36). `rival` only: 0 in each cell. `unused-on-path`: 1 (`full-driver`, `study-7`, 0.5 m, record 9: a third circle between the ball at rest and the first image, section 7.3 step 10, "Not corrected"; before: 29). `launch-at-flash`: 6 (`study` 0.5 m: `full-woods` 75, `full-irons` 83, `full-wedges` 57 and 61; `study-7` 0.5 m `full-hybrids` 53; `study-7` 0.7 m `tee-offset` 35; before: 7, one of them from a false circle). The cause `radius_contradiction`: 1 shot (`tee-offset`, `study-7`, 0.5 m, record 13, the ball at rest; before: 53 shots, 6 of them with `few_ball_images` too). The largest count of a cell of the two causes together: 2 at 0.5 m and 1 at 0.7 m (before: 8 and 8).

A fit that is not `"ok"` gives the status `none` for BS, VLA and HLA. CS has the status `none` until the club step (task V6-T1) exists. After the status of BS and VLA, `quality.with_spin` adds SR and SA: a measured spin of a marked ball (section 8.7.1, method `"pattern"`) with the best status `measured` (`estimated` for a top spin), else SR from the spin model (section 8.7.2, task V4-T8) with the best status `estimated` and SA `none`. The spin step runs only when the fit is `"ok"`.

### 8.9 From the data types to `analysis.json`

The vision design owns the rules (the status, the flags, the confidence). Section 12 of the shot record format owns the encoding and the file mechanics. The result file does not keep the outputs of the steps (detections, association, positions, details of the fit). The analysis gives the same result for the same input (section 4.3). Thus the debug view and the benchmark calculate them again.

| `analysis.json` field (shot record format, section 12) | From |
| --- | --- |
| `analysis_version`, `settings_version`, `detector`, `detector_version` | `AnalysisResult` (section 12.2) |
| `calibration_id`, `session_calibration_id` | The calibrations that the analysis used (section 11.1) |
| `level_reference`, `pointing_sigma_deg` | Copies from the session calibration that applies (section 6.6). `null` without one. |
| `result` | `Quality.result` |
| `shot.<key>` (`value`, `uncertainty`, `status`, `confidence`, `method`) | `Quality.values[key]` (`ShotValue`) |
| `radar.<key>` | `RadarValues` (section 8.6; section 8.10 gives the method). Status `measured` (a value) or `none` (no value), confidence `null`. |
| `comparison.radar_ball_difference`, `comparison.radar_club_difference` | `ClubResult` |
| `times.flash_us` | The `Flash.start_us` values that the positions used |
| `times.impact_us`, `times.launch_us`, `times.mic_difference_us` | `ClubResult.impact_us`, `BallFit.launch_us`, `ClubResult.mic_difference_us` |
| `times.impact_utc`, `times.duration_ms` | The caller (the clock relation of the record, and the time of the calculation) |
| `cameras_used` | The cameras of the positions of the fit (`BallPositions`) |
| `cameras.<x>.frames`, `ball_images`, `club_images`, `text` | `FrameDetections` and `Association` of camera x. `text`: the notes for that camera, for example "No ball image in the frame." |
| `ball_at_rest` (`position_unit_m`, `position_fixture_m`, `uncertainty_m`, `status`, `method`, the circle `x`, `y`, `r` of each camera) | `BallAtRest` (section 8.3) |
| `quality.flags` (`name`, `keys`, `value`, `text`), `quality.examined` | `Quality.flags`, `Quality.examined` |
| `run`, `origin`, `created_utc`, `app`, `record`, `session_id` | The caller and the writer (section 12) |

### 8.10 Radar values (task V6-T3)

Module `flopshot/analysis/radar.py` (issue #96). `radar_input(record)` gives `AnalysisInput.radar` (section 6.4), a `RadarValues` (section 8.6) or `None`; `pipeline.record_input` calls it (section 12.5). With a physical radar signal of the test generator, the radar ball speed changed no ball value of 150 `ci` records (study and study-7, the radar ball speed exact and ±3 %; integration of Vision 6): the hint of the associate step and the cause `radar_disagrees` did not change a correct result (one cause `radar_disagrees` was added to a record whose ball speed has the status `none`). `radar_speeds(samples, fs, first_us, flashes, impact_hint_us, settings)` does the calculation and also gives the details of each track (`RadarTrack`: the speed, `t0_us`, `distance_m`, the points, the change, the residual, the reason of a rejection, `time_us` (the mean time of the data) and `measured_speed_mps` (the speed at `time_us`)). `RADAR_VERSION` is 1.0.0. `analysis.json` has no field for it. The settings (`RadarSettings`) are not in `settings_version`: `RADAR_VERSION` changes with them.

Facts from the documents:

| Item | Value | Source |
| --- | --- | --- |
| Module | RFbeam K-LC2, 24 GHz, outputs I and Q, beam 80° (horizontal) × 34° | Hardware specifications, section 3.6 |
| Wavelength | c / 24.125 GHz = 12.427 mm, the middle of the band 24.000 GHz to 24.250 GHz. The VCO pin has no tuning voltage, so the real value is known to ±0.5 % only. This error goes into each radar speed. | Assumption (the documents give "24 GHz") |
| Samples | 48 kHz, 24 bits, `radar.npy` column 0 = Q, column 1 = I, the filter delay of the converter already subtracted | Controller link, section 4.4; shot record format, section 5.5 |
| Amplifier | 16 Hz to 16 kHz. 16 kHz is 99 m/s: all speeds of a shot are in the band. | Hardware specifications, section 3.6 |
| Radar window | `radar_pre_ms` (50 ms) before the trigger to `radar_post_ms` (100 ms) after it | Firmware settings |
| Flashes | Ignore the data from the start of each flash to approximately 1.5 ms after the flash | Hardware interface, section 6 |
| Position | The module is in the top left corner of the board. The radar pins are 30.7 mm to 40.8 mm left of the centre of the enclosure (seen from the front), 80 mm above its base. The antenna points away from the board, toward the ball. | Hardware specifications, section 3.1; `hardware/enclosure/make_enclosure.py` |

Method:

1. `z = (Q + jI) / 2^23`, minus one DC value for the record: the mean of the usable samples (step 2). The method uses `|f|`: the sign convention of the module is not documented. (The first version subtracted the mean of each 2 ms window. That also removed part of a slow Doppler tone and moved the track points below about 1.2 kHz: +238 Hz at 350 Hz, −56 Hz at 700 Hz. Review of pull request #212, finding C2.)
2. The samples from `blank_before_flash_us` (20 µs) before the start of each flash to `blank_after_flash_us` (1500 µs) after its end are not used. The flashes are the flashes of the record (section 6.3) and also each time of `flash_us` and `frame_flash_us` of the controller record (a missing frame must not remove a blank; the width is then that of the other flashes, or 50 µs). Samples that are 0 in the two channels (missing data) are not used.
3. A short-time spectrum: a Hann window of `window_samples` (96, 2 ms), every `hop_samples` (12), zero-padded to `fft_size` (1024). A window with one sample that is not used is dropped.
4. In each window: the local maxima of the power that are `peak_snr_min_db` (12 dB) or more above the median of the window (the noise floor), at `|f|` of `frequency_min_hz` (300 Hz) or more (the static reflectors and the DC offset are near 0 Hz). Of these peaks, the peaks that are at most `rival_level_db` (25 dB) below the strongest peak of the window are candidates (the side lobes of the Hann window are at −31 dB). The track point is the candidate with the largest `|f|`, refined by a parabola on the log power: the fastest strong reflector. After the impact, the ball is faster than the club (smash factor more than 1). Before the impact, the club head is faster than the hands and the arms.
5. The hint is the impact time: `mic_us` − `sound_delay_hint_us` (2915 µs: 1.0 m / 343 m/s, the microphone distance of the synthetic sets, `core.config.MIC_DISTANCE_M`). The microphone of the board is approximately 0.5 m to 0.7 m from the ball (1.5 ms to 2.0 ms): with real records the hint is then up to 1.4 ms early. This is small against `t0_window_us` (12 ms), the ball track starts in the blanked flashes, and the club track counts back from the start of the blanked flashes (below). A later task can give the real sound delay (`AnalysisInput.sound_delay_us`, section 6.4). The club track has the windows with their centre from T − `club_track_us` (20 ms) to the hint. T is the start of the blanked interval of the impact (the flashes and the 1.5 ms after each of them, joined when no window fits between them) if the hint is in one, else the hint. Thus the club track has the same data with and without a hint (step 6). The ball track has the windows from the hint to hint + `ball_track_us` (40 ms). Of each track, the fit uses the longest run of points in which `|f|` changes by `track_jump_hz` (1000 Hz) or less from one point to the next. One isolated point that jumps away and back is removed first. A jump is a change of the reflector: for example the ball leaves the beam and the club after the impact becomes the fastest strong peak. (The pass-by model changes by less than 450 Hz in one hop at 75 m/s and 0.5 m.)
6. Without a hint, the split of the two tracks is the middle of the longest interval inside the data in which no window is usable: the flash sequence is around the impact. The club track then has the windows from the start of that interval − `club_track_us` to the split. Without such an interval, the split is the time of the smallest `|f|` near the strongest window. `radar_input` uses the split also when `mic_blank_us` is before `mic_us`: firmware 0.6.0 ignored an edge near a flash, so `mic_us` is possibly late (section 8.6). With the long sequence of the study profiles, the impact sound comes 2.9 ms after the impact, during the flashes: this case is usual. Without a hint, the split must be after `radar_us` (the radar detection is before the impact), else `radar_input` gives no values.
7. The pass-by model. A point that moves on a straight line with the speed `V` passes the radar at the smallest distance `d` at the time `t0`:

       |f(t)| = (2 / λ) · V² · |t − t0| / √(d² + V² (t − t0)²)

   A grid (V from 1.0 to 2.0 times the largest `λ |f| / 2`, `t0` within `t0_window_us` of the hint, `d` from 0.3 m to 1.3 m) gives the start. A Levenberg-Marquardt fit gives `V`, `t0` and `d`. One round removes the points with a residual of more than `outlier_mad_factor` (4) × 1.4826 × the median absolute residual, and fits again. `V` is the full speed, without the position of the radar: this is the correction for the direction of the radar of issue #96.

   The ball: then a second Levenberg-Marquardt fit with the drag of the flight model of the repo from the hint on (`dv/dt = −k v²`, `k` = `drag_k_per_m` = `AnalysisSettings.drag_k_per_m` = 0.005623 /m): the path length is `ln(1 + k V t) / k` and the speed `V / (1 + k V t)`, with `t` from the hint. Thus the ball `V` is the speed at the hint (approximately the launch: the launch is about 0.45 ms later, which changes the value by less than 0.02 %), and not the mean speed over the track. `RadarTrack.time_us` is the mean time of the track points (approximately 11 ms to 30 ms after the impact) and `measured_speed_mps` the speed of the drag model at that time. Gravity and lift are not in the model (less than 0.2 % of the speed over the track). With `drag_k_per_m` = 0 the value is the mean speed over the track, 1.4 % less than the launch speed in the generator (review finding C4). The club has no drag correction: `measured_speed_mps` = `speed_mps`.
8. A track gives no speed (`None`) with a reason: `no_data` (no point), `few_points` (fewer than `track_points_min`, 8), `no_change` (the change of `|f|` from the 10th to the 90th percentile, relative to the 90th percentile, is less than `track_change_min`, 0.10: a constant tone), `non_finite`, `distance` (`d` outside 0.25 m to 1.5 m), `t0` (more than `t0_window_us` from the hint), `residual` (RMS more than `residual_max_hz`, 250 Hz). The club after the impact is not a ball: a ball speed (at the launch) less than `ball_club_ratio_min` (1.1) × the radar club speed gives the reason `slower_than_club`, and a ball track on the pass-by line of the club (`t0` within `club_line_t0_us`, 1 ms, `d` within `club_line_distance_m`, 0.05 m, and the speed of the data within `club_line_speed_fraction`, 15 %, of the club) gives the reason `club_line`. The trigger is the radar, thus a practice swing without a ball makes a record: the first version (ratio 1.0) gave its follow-through as a ball speed in 11 of 12 cases (review finding C3). A real ball with a smash factor of less than about 1.12 gives no ball value.
9. The uncertainty: the covariance of the fit × the variance of the residuals × `window_samples` / `hop_samples` (the windows overlap: the residuals are correlated), combined in quadrature with `speed_floor_fraction` (1 %) × `V`, and for the club with `club_model_fraction` (5 %) × `V`. The 1 % floor is for errors that the generator does not have: the wavelength (±0.5 %) and the drag coefficient. The club term is for the swing (below).

**The radar club speed is a sanity check, not a measurement of 3 %** (decision of the main session on review finding C5; the owner can change it). The reasons:

- The radar has no club data in the last 2 ms to 3.5 ms before the impact (the blanked flashes), and the fit uses approximately 20 ms of data on one side of `t0`, with three free parameters.
- The club head moves on an arc, not on a straight line. The radar alone cannot give the arc: for a point on a circle, `r(t)² = A + B cos(ωt + ψ)` gives ω, but `V = ωR` needs the radius and the position of the swing plane relative to the radar.
- Thus the bias depends on the swing. The reviewer measured, with its own generator: a constant speed on the circle (as the generator of this task) +1.26 %; a head that gains 2 % of its speed in the last 20 ms −2.0 % (RMS 2.7 %); a head that gains 5 % −6.8 % (1 of 130 inside 3 %); a radius of 2.2 m to 2.8 m +2.45 %.

`club_model_fraction` = 5 % is therefore a value from these swing models, not from real swings. The test of the club z (`test_the_club_uncertainty_with_the_model_term_from_the_generator_covers_the_errors`) is not an independent check of the club uncertainty. The 3 % gate of the build contract for the club is not met and stays not met.

`radar_input` gives `None` if the radar status of the record is not `"ok"` (`"incomplete"` included: the lost rows are 0 and the times are possibly wrong), if `missing` is not 0, or if the samples, `fs` or `first_us` are missing. Else it gives a `RadarValues`, in which a rejected value is `None`. It never raises an exception on bad data.

Changes of the first values of the build contract:

- `wavelength_m`: 0.012427 m (c / 24.125 GHz) instead of 0.01243 m. The difference is 0.03 %.
- `t0_window_us`: 12 000 µs instead of 3000 µs. In the documented placement the radar is 0.18 m to 0.23 m ahead of the ball along the target line (the assumptions below). A ball at 30 m/s passes the radar 6 ms to 8 ms after the impact. With the generator, `t0` − hint is −0.3 ms to 8.8 ms for the club (1st to 99th percentile 1.0 ms to 8.1 ms) and 2.6 ms to 10.1 ms for the ball. With 3000 µs, the gate rejects almost all tracks. A consequence: a slow ball passes the radar later than 12 ms after the impact, or has too little change of `|f|` after the blanked flashes. With the generator (8 cases each, smash factor 1.25), a ball of 14 m/s, 17 m/s, 19 m/s, 21 m/s, 24 m/s and 28 m/s is found in 1, 3, 7, 8, 8 and 8 of 8 cases at 0.5 m and in 0, 1, 1, 4, 3 and 8 of 8 at 0.7 m (the reasons `t0`, `distance` and `club_line`). Thus chips and other slow shots (less than about 20 m/s at 0.5 m, 28 m/s at 0.7 m) usually give no ball value. This is a safe failure.
- `ball_club_ratio_min`: 1.1 (the build version had 1.0; review finding C3).
- `club_model_fraction`: 5 % (the build version had 2 %; review finding C5).
- New settings: `frequency_min_hz`, `rival_level_db`, `outlier_mad_factor`, `track_jump_hz`, `club_model_fraction`, `ball_club_ratio_min`, `club_line_t0_us`, `club_line_distance_m`, `club_line_speed_fraction`, `drag_k_per_m`; the reasons `slower_than_club` and `club_line`; the fields `time_us` and `measured_speed_mps` of `RadarTrack`.

The synthetic sets. The radar data of `flopshot.sim.radar` is a toy signal: constant tones (6 kHz for the club, 11 kHz for the ball). The method gives no club speed and no ball speed for it, with the reason `no_change`. Thus the synthetic `analysis.json` files do not change, and the benchmark has no radar values for the synthetic sets. A test-only generator (`tests/radar_signal.py`) gives a physical signal for the tests.

The test generator. It is independent of the method: for each moving point it calculates the radial speed `v_r = (p − p_radar) · v / |p − p_radar|` on a grid of 8 points for each sample, and the phase `−4π / λ × ∫ v_r dt` (trapezoids). It does not use the pass-by formula. The geometry values:

| Value | Documented or assumption |
| --- | --- |
| The beam is 80° (horizontal) × 34° | Documented (hardware specifications, section 3.6) |
| The radar pins are 30.7 mm to 40.8 mm from the centre of the enclosure, toward the target, 80 mm above its base; the cameras 130 mm | Documented (`hardware/enclosure/make_enclosure.py`); the reviewer found the same position |
| The antenna centre is at the x of the pins, in the plane of the camera centres, 0.06 m above the mat | Assumption (the offset from the pins to the antenna centre is not documented) |
| The axis of the beam is horizontal and perpendicular to the front of the enclosure | Assumption |
| The beam is a Gaussian with the documented half widths and a side-lobe floor of 0.03 | Assumption (the shape of the pattern) |
| The unit placement of the study (`flopshot.synth.study.arrangement.place`, cameras 0.10 m above the mat) | The placement of the synthetic sets |

The found rates depend on these assumptions. The reviewer measured: the found rate of the ball at 0.5 m changes from 71 to 79 of 80 with ±10° of yaw of the beam axis, and the found rate of the club changes with 5 cm of radar position. Measure the position and the direction of the beam on the first board.

Assumptions of the paths and the signal:

- With the placement of the study, the radar is 0.18 m (0.5 m), 0.21 m (0.6 m) and 0.23 m (0.7 m) ahead of the ball, and 0.49 m to 0.68 m to the side of the target line.
- The amplitude is in proportion to the one-way power gain of the beam and to (0.5 m / r)². 60 000 counts (club) and 90 000 counts (ball) are the amplitudes at 0.5 m on the axis. Noise σ = 900 counts on each channel.
- The club: a point on a circle of radius 1.5 m to 1.9 m that ends at the back of the ball at the impact. The swing plane is 45° to 62° from the mat, toward the player (+Y, right-handed player). Attack angle −5° to +5°, path −4° to +4°. The speed `V` (25 m/s to 50 m/s) is constant before the impact; after it, `V` − BS × 0.0459 kg / (0.19 kg to 0.21 kg) (the momentum of the ball). The truth is `V`.
- The ball: smash factor 1.2 to 1.5 (thus 30 m/s to 75 m/s), VLA 8° to 25°, HLA −6° to +6°, from 400 µs to 500 µs after the impact. Gravity and the quadratic drag of the flight model of the repo (`flopshot.synth.flight.DragModel`, `k` = 0.005623 /m; no lift). The truth is the launch speed. (The build version used a drag coefficient of 0.25.)
- The flashes: the pattern of the synth profile (`flopshot.synth.sets.profiles.pattern`, `study`: 8 flashes 1750 µs apart, `study-7`: 7 flashes 2000 µs apart, 2 before the impact), the first image after the impact 100 µs to (period − 100) µs after it, as the synthetic sets. Each flash start gives an artefact of 2·10⁶ counts on the two channels for 1 ms. The hint is the impact ± 300 µs (uniform).

Results (task V6-T3, after the corrections of the review of pull request #212, 12 December 2026). 100 seeded cases for each profile and distance, with the hint. "Inside" counts the cases with |error| less than 3 % (club) or 2 % (ball) of 100. The ball error is against the launch speed. The bias and the RMS of z are of the found values. The z of the club includes the model term of 5 % (step 9); "z without model" omits it.

| Value | Profile | Distance | Found | Inside | Bias | RMS z | RMS z without model | 95th percentile of \|error\| | Rejections |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Club | study | 0.5 m | 99 | 91 | +0.44 % | 0.34 | 1.57 | 3.10 % | 1 `no_change` |
| Club | study | 0.6 m | 100 | 71 | +1.48 % | 0.47 | 2.18 | 4.49 % | - |
| Club | study | 0.7 m | 99 | 74 | +1.58 % | 0.49 | 2.10 | 4.96 % | 1 `no_change` |
| Club | study-7 | 0.5 m | 98 | 89 | +0.45 % | 0.35 | 1.63 | 3.65 % | 2 `distance` |
| Club | study-7 | 0.6 m | 100 | 86 | +0.76 % | 0.38 | 1.72 | 3.46 % | - |
| Club | study-7 | 0.7 m | 100 | 67 | +1.27 % | 0.54 | 2.35 | 5.09 % | - |
| Ball | study | 0.5 m | 95 | 94 | −0.23 % | 0.35 | - | 0.82 % | 3 `slower_than_club`, 1 `no_change`, 1 `distance` |
| Ball | study | 0.6 m | 100 | 100 | −0.21 % | 0.33 | - | 0.64 % | - |
| Ball | study | 0.7 m | 99 | 99 | −0.27 % | 0.37 | - | 0.94 % | 1 `slower_than_club` |
| Ball | study-7 | 0.5 m | 93 | 93 | −0.21 % | 0.33 | - | 0.80 % | 6 `slower_than_club`, 1 `no_change` |
| Ball | study-7 | 0.6 m | 97 | 97 | −0.19 % | 0.26 | - | 0.54 % | 3 `slower_than_club` |
| Ball | study-7 | 0.7 m | 100 | 100 | −0.18 % | 0.28 | - | 0.67 % | - |

Before the corrections (the build version, with the drag of the flight model in the generator), the ball bias was −1.28 % to −1.54 % and the ball was inside 2 % in 92, 99, 92, 93, 95 and 97 cases (the rows of the table in the same sequence); the RMS z of the ball was 1.21 to 1.43 (every value about one sigma low). The club numbers did not change (the club track stays above 1.5 kHz in this geometry); only its z changed with the model term (2 % to 5 %).

- The ball: each found value except 1 of 584 is inside 2 % (RMS error 0.40 %, bias −0.21 %). The acceptance (95 of 100 inside 2 %) is met at 0.6 m and 0.7 m, and not met at 0.5 m (94 and 93): the ball is not found in 5 and 7 cases. The cause is risk R5 of the build contract: the flashes blank the data until 10 ms to 12 ms after the impact; at 0.5 m a fast ball with a high launch has then left the beam, and the club after the impact is the only strong reflector (`slower_than_club`). The RMS z of the ball (0.26 to 0.37) is less than the 0.7 of the contract: the 1 % floor (step 9) is for errors that the generator does not have. The floor is kept: the uncertainty is conservative.
- The club: the acceptance (95 of 100 inside 3 %) is not met: 67 to 91 of 100. The club is a sanity check (step 9). The straight-line model is exact for a straight path: with a radius of 1000 m (26 m/s to 49 m/s), and with straight lines at 22 m/s, 25 m/s and 30 m/s at 0.5 m, 0.6 m and 0.7 m with `t0` from −2 ms to +8 ms of the impact, the error is less than 1 % (the tests `test_a_club_on_a_straight_line_gives_the_speed_inside_1_percent` and `test_slow_straight_lines_give_the_speed_inside_1_percent`). Measured on these 12 straight lines for each speed: before the correction of step 1, 22 m/s bias +1.71 %, worst +30.4 %; 25 m/s −0.02 %, worst −1.08 %; 30 m/s −0.08 %, worst −1.04 %. After it: 22 m/s −0.02 %, worst −0.30 %; 25 m/s +0.09 %, worst +0.31 %; 30 m/s +0.05 %, worst +0.59 %. On the arc, the fit gives a speed that is too high by +1.0 % on average (RMS error 2.28 %, 596 cases). The arc-curvature bias depends on the speed more than on the radius: +2.66 % (25 m/s to 33 m/s), +1.10 % (33 m/s to 42 m/s), −0.76 % (42 m/s to 50 m/s); +0.49 % (radius 1.50 m to 1.63 m), +1.07 % (1.63 m to 1.77 m), +1.45 % (1.77 m to 1.90 m). The length of the club track changes the bias but not the spread. With a first version in which the club track ended at the hint (thus 2 ms to 4 ms less data than step 5), the bias was +1.84 % (RMS 2.64 %); with that version and 10 ms, 14 ms or 30 ms the bias was +4.7 %, +3.6 % and −0.9 % (30 cases for each profile at 0.5 m and 0.7 m), and at 30 ms the fast swings had −3.1 %. This bias belongs to the swing model of the generator (a constant speed on a circle); the swing models of the review give −6.8 % to +2.5 % (step 9).
- A swing without a ball (12 cases at 0.6 m, study): with the club speed after the impact equal to 1.0 and 0.97 times the speed before it, the build version gave a ball value in 11 and 1 of 12 cases; the corrected version gives none (`slower_than_club`). A real ball with a smash factor of 1.05 gives no ball value (0 of 12), 1.15 a value in 10 of 12 (2 `slower_than_club`: the radar club speed is about 1 % high), 1.3 in 12 of 12.
- Without a hint (the split of step 6), 100 cases for each profile and distance: the club numbers are the same as in the table (the same data, step 5). The ball is found in 95, 100, 100, 92, 97 and 100 cases and is inside 2 % in 94, 100, 100, 92, 97 and 100 (bias −0.35 %; the hint is then the middle of the blanked flashes, not the impact, thus the drag model starts a little late).
- The blanking acts. Without the flash times, the same cases give other numbers (6 of 6 in the test). The method is robust to the step artefact of the generator (`|f|` < 300 Hz is not used, and the longest run of the track removes the points near the flashes). An artefact that rings at 9 kHz gives track points near 9 kHz without the blanking and none with it; with the blanking the speeds are exactly the speeds without the artefact.
- Run time of a record of 150 ms with the hint: 27.2 ms mean, 26.8 ms median, 37.2 ms at the 95th percentile, 108 ms maximum (600 records; the development PC with the work of other agents running at the same time). Without a hint and without flashes, the method makes the spectrum of the whole record at once: a record of 0.15 s, 1 s and 3 s takes 211 ms, 290 ms and 559 ms, with a peak memory of 36 MB, 237 MB and 552 MB (tracemalloc). The firmware window is 150 ms (maximum 1.5 s, `RADAR_WINDOW_MAX_MS`), thus this is acceptable now; a longer window needs the spectrum in parts.

Open items: the wavelength of the module (measure the frequency, or tune the VCO pin); the position of the radar on the board and the direction of its beam; the flash artefact of the real board (hardware interface, section 6); a shorter blank time after a flash gives more ball data (R5; a longer radar history before the first flash helps only the club); a model of the swing arc (or the club position from the images) for the club speed of the radar; the real sound delay for the hint; the spectrum in parts for long records without a hint; the "Complete when" of issue #96 ("the analysis gives the radar speeds for a record of the simulated controller") needs a physical radar signal in the simulator (build contract D6) and the call of `radar_input` in `record_input` (task V6-T2).

## 9. Error model

This section tells how an error of a ball centre in pixels changes the ball speed and the two launch angles, from 0.5 m to 0.7 m from the unit (owner decision, 8 December 2026). Section 9.9 gives the numbers for 1.0 m, the reason for that decision. The numbers are calculations, not measurements. A script calculated each number. The camera geometry study (task V2-T6) and the benchmark (task V2-T5) examine them with synthetic images.

### 9.1 Assumptions of the error model

| Symbol | Meaning | Value in the tables |
| --- | --- | --- |
| `f` | Focal length | 1333.3 px (interface note) |
| `R` | Radius of the ball | 21.335 mm |
| `D` | Distance from camera A to the ball | 0.5 m, 0.6 m and 0.7 m |
| `σ_c` | Random error of one ball centre, one standard deviation, the same in `x` and `y`, independent for each image and each camera | 0.25 px, the design value of a moving ball image (section 7.3, assumption A1). The tables also show 0.1 px and 0.5 px. The results are in proportion to `σ_c`. |
| `σ_r` | Random error of one radius | 0.25 px (assumption A1) |
| `Δt` | Time between the flashes | 1500 µs (interface note, assumption A4). Section 9.11: 1750 µs or 2000 µs. |
| `N` | Number of moving ball images in the fit | 3 and 2 (one image covered or before the impact). Section 9.11: up to 6 or 5, fewer when the ball leaves the common view. |
| `v` | Ball speed | 60 m/s (a driver of an amateur player) and 35 m/s (a short iron, above 28.4 m/s: two images touch below 2 `R` / Δt at 1500 µs, section 5) |
| `vla` | Vertical launch angle | 0 degrees in the formulas, 12 degrees in sections 9.7 and 9.8 |
| `b` | Baseline: the distance between the optical centres of the two cameras | 0.1 m, 0.2 m and 0.3 m in sections 9.2 to 9.9: assumptions for the tables only (assumption A2). The decided value is 0.25 m, cameras turned toward each other (section 9.11). |
| `γ` | Angle between the two lines of sight at the ball | `γ ≈ 2 · atan(b / (2D))` (assumption A2) |

Assumption A3: camera A looks approximately perpendicular to the target line and approximately horizontal (the nominal orientation of [the coordinate frames document](vision-frames.md), section 12). Thus the image plane is approximately the X-Z plane of the target frame, and the depth is approximately the Y axis of the target frame.

The calculations are first order. A check with an exact model of two parallel cameras (linear propagation of the pixel errors through the triangulation and the fit) agrees for the horizontal launch angle within 2 % for a fit without weights. The fit of section 8.4 step 2 uses the covariance of each position (weights). With the weights, the exact model gives 0.69 (`b` = 0.1 m), 0.89 (`b` = 0.2 m) and 0.94 (`b` = 0.3 m) times the first-order value of the horizontal launch angle, at 0.6 m and 60 m/s (camera geometry study, table `printed_check`, item D2). For the vertical launch angle the exact model gives approximately 30 % less (0.71 times), because it uses the two cameras. Thus the tables are pessimistic, most for a small baseline. The printed values of the exact model in sections 9.3 and 9.8 are for a fit without weights.

### 9.2 Error of a position in the image plane

One pixel at the distance `D` is `D / f` metres:

    σ_l = D · σ_c / f

| `D` | One pixel | `σ_l` for `σ_c` = 0.1 px | 0.25 px | 0.5 px |
| --- | --- | --- | --- | --- |
| 0.5 m | 0.375 mm | 0.038 mm | 0.094 mm | 0.19 mm |
| 0.6 m | 0.45 mm | 0.045 mm | 0.11 mm | 0.23 mm |
| 0.7 m | 0.525 mm | 0.053 mm | 0.13 mm | 0.26 mm |

### 9.3 Ball speed and vertical launch angle

The fit is a straight line in time (section 8.4). The error of the slope of a straight-line fit through `N` points at equal intervals `Δt` is:

    σ_v = σ_l / (Δt · √S_N),   S_N = N · (N² − 1) / 12

`S_2` = 0.5, `S_3` = 2, `S_4` = 5, `S_6` = 17.5.

- **Vertical launch angle:** the vertical and the forward velocities are both in the image plane. `σ_vla ≈ σ_v / v` (radians). It does not depend on `b`.
- **Ball speed:** the forward velocity is in the image plane, but the depth error also goes into the speed. The depth error of a stereo position is along the line of sight from the centre of the baseline. For the images away from that line, a part of the depth error is along the movement:

        σ_speed² ≈ σ_v² + (sin θ_e · σ_vZ)²

  `θ_e` is the angle of the first and the last moving image from the line of sight from the centre of the baseline. `σ_vZ` is the error of the depth velocity (section 9.4). Thus the ball speed depends a little on `b` and on the position of the ball in the image.

First-order values without the depth term, `σ_c` = 0.25 px (for 0.1 px multiply by 0.4, for 0.5 px multiply by 2):

| `D` | `N` | `σ_v` (m/s) | Ball speed at 60 m/s | Ball speed at 35 m/s | `σ_vla` at 60 m/s | `σ_vla` at 35 m/s |
| --- | --- | --- | --- | --- | --- | --- |
| 0.5 m | 3 | 0.044 | 0.07 % | 0.13 % | 0.04° | 0.07° |
| 0.5 m | 2 | 0.088 | 0.15 % | 0.25 % | 0.08° | 0.14° |
| 0.7 m | 3 | 0.062 | 0.10 % | 0.18 % | 0.06° | 0.10° |
| 0.7 m | 2 | 0.124 | 0.21 % | 0.35 % | 0.12° | 0.20° |

The ball speed with the depth term, from the exact model of two parallel cameras (`σ_c` = 0.25 px, `N` = 3, `vla` = 12°). The first value is for images that are centred between the two cameras. The second value is for images 0.1 m to the side of that centre:

| `D` | `b` = 0.1 m, 60 / 35 m/s | `b` = 0.2 m | `b` = 0.3 m |
| --- | --- | --- | --- |
| 0.5 m | 0.11–0.15 % / 0.13–0.22 % | 0.07–0.09 % / 0.10–0.13 % | 0.06–0.07 % / 0.09–0.11 % |
| 0.7 m | 0.15–0.21 % / 0.18–0.30 % | 0.10–0.12 % / 0.14–0.19 % | 0.09–0.10 % / 0.13–0.16 % |

Result: with `σ_c` = 0.25 px, the ball speed and the vertical launch angle are below their measured limits (section 10.2: 0.5 % and 0.25 degrees) over the full range, also with 2 images. With `σ_c` = 0.5 px and 2 images at 0.7 m and 35 m/s, they are not: 0.71 % and 0.41 degrees.

### 9.4 Horizontal launch angle (depends on the depth)

The horizontal launch angle comes from the velocity along the depth (toward or away from the unit). Two cameras measure the depth by triangulation. Each line of sight has the error `σ_l` perpendicular to it. Two lines with the angle `γ` between them give a depth error:

    σ_Z = σ_l / (√2 · sin(γ / 2))

The angle `γ` comes only from the baseline and the distance: `γ ≈ 2 · atan(b / (2D))`. A turn of the cameras toward each other keeps the common view of the two cameras. It does not make `γ` larger. For two parallel cameras, `sin(γ/2) ≈ b / (2D)`, thus:

    σ_Z ≈ √2 · D² · σ_c / (f · b)

The depth velocity and the angle:

    σ_vZ  = σ_Z / (Δt · √S_N)
    σ_hla ≈ σ_vZ / (v · cos(vla))        (radians)

For `N` = 3 and parallel cameras, this becomes `σ_hla ≈ D² · σ_c / (f · b · Δt · v · cos(vla))`.

`σ_hla` from the fit, `N` = 3, `vla` = 0, in degrees, at 60 m/s / 35 m/s (for `N` = 2, multiply by 2):

The values of this table use `σ_Z = σ_l / (√2 · sin(γ / 2))` with `γ = 2 · atan(b / (2D))` (`flopshot.analysis.errors.sigma_hla_fit_deg` with `exact_gamma=True`). The parallel approximation above gives values that are different by up to 0.02 degrees (camera geometry study, item D6).

| `σ_c` | `D` | `b` = 0.1 m | `b` = 0.2 m | `b` = 0.3 m |
| --- | --- | --- | --- | --- |
| 0.1 px | 0.5 m | 0.12 / 0.21 | 0.06 / 0.10 | 0.04 / 0.07 |
| 0.1 px | 0.7 m | 0.23 / 0.40 | 0.12 / 0.20 | 0.08 / 0.14 |
| 0.25 px | 0.5 m | 0.30 / 0.51 | 0.15 / 0.26 | 0.10 / 0.18 |
| 0.25 px | 0.7 m | 0.59 / 1.01 | 0.30 / 0.51 | 0.20 / 0.34 |
| 0.5 px | 0.5 m | 0.60 / 1.03 | 0.30 / 0.52 | 0.21 / 0.36 |
| 0.5 px | 0.7 m | 1.17 / 2.01 | 0.59 / 1.01 | 0.40 / 0.68 |

**Error budget.** The first target of Vision 4 is 0.5 degrees for 95 of 100 shots: approximately 0.25 degrees for one standard deviation. The aim uncertainty of the session calibration (first value 0.1 degrees) also goes into it (section 8.5). Thus the fit can use `σ_b` = √(0.25² − 0.1²) = 0.23 degrees (0.0040 rad).

**Rule for the largest distance.** For `N` = 3, the horizontal launch angle is in the budget up to:

    D_max = √(σ_b · f · b · Δt · v · cos(vla) / σ_c)

`D_max` in metres, at 60 m/s / 35 m/s:

| `σ_c` | `b` = 0.1 m | `b` = 0.2 m | `b` = 0.3 m |
| --- | --- | --- | --- |
| 0.1 px | 0.69 / 0.53 | 0.98 / 0.75 | 1.20 / 0.92 |
| 0.25 px | 0.44 / 0.33 | 0.62 / 0.47 | 0.76 / 0.58 |
| 0.5 px | 0.31 / 0.24 | 0.44 / 0.33 | 0.54 / 0.41 |

In the other direction: at 0.7 m the centre error must be `0.98 · b` px or less at 60 m/s and `0.57 · b` px or less at 35 m/s (`b` in metres). At 0.5 m: `1.92 · b` px and `1.12 · b` px.

**Result: the horizontal launch angle is the value that depends most on the camera arrangement.** Its error is in proportion to `D²` and to approximately `1 / b`. With the design value 0.25 px, a measured horizontal launch angle at 0.7 m for all shots from 35 m/s needs a baseline of more than 0.3 m, or a smaller centre error.

These items decrease `σ_hla`. The camera geometry study (task V2-T6) selects them. This document does not:

- A larger baseline `b`.
- More moving images: `N` = 6 gives `√S_6 / √S_3` = 2.96 times less error than `N` = 3. The images must stay in the common view of the two cameras. At 60 m/s and 1500 µs, 6 images cover 0.45 m. The view of one camera is 0.48 m wide at 0.5 m and 0.67 m wide at 0.7 m.
- A longer time between the flashes: the error decreases with `Δt`. The same limit of the view applies, and the spin limit 30 / Δt RPM (section 8.7.1).
- A smaller `σ_c`: a better circle fit.

A flash pattern that changes with the session distance is not a requirement for the range 0.5 m to 0.7 m. It is an option if a later decision makes the range larger (section 9.9). The flash budget of section 5.1 stays a requirement.

### 9.5 One camera

With one camera, the depth comes from the radius of the ball image: `Z ≈ f · R / r`. Thus:

    σ_Z = Z · σ_r / r = D² · σ_r / (f · R)

`σ_r` = 0.25 px (for 0.5 px, multiply by 2):

| `D` | `r` | `σ_Z` | Scale error of the ball speed (mean of 3 radii: `σ_r / (r · √3)`) | `σ_hla` at 60 m/s, `N` = 3 | `σ_hla` at 35 m/s, `N` = 3 |
| --- | --- | --- | --- | --- | --- |
| 0.5 m | 57 px | 2.2 mm | 0.25 % | 0.99° | 1.70° |
| 0.6 m | 47 px | 3.2 mm | 0.30 % | 1.42° | 2.44° |
| 0.7 m | 41 px | 4.3 mm | 0.36 % | 1.94° | 3.32° |

Thus a result from one camera has no measured horizontal launch angle (section 5). The ball speed of one camera has an added scale error. The vertical launch angle of one camera is approximately as good as with two cameras.

### 9.6 Systematic errors

| Source | Effect | Size |
| --- | --- | --- |
| Error of the aim `δ` (the fit of the fixture solver) | Offset of each horizontal launch angle | 1 to 1. The limits are in [the calibration fixture specification](calibration-fixture-spec.md). |
| Pointing error of the user | Offset of each horizontal launch angle of the session | 1 to 1. `pointing_sigma_deg`, first value 0.4 degrees. Not in the uncertainty (section 8.5). |
| Error of the level: tilt along the target line `δ` | Offset of each vertical launch angle | 1 to 1. A mat slope of 1 degree gives 1.00 degree, if the user did not make the mat level (flag `level_not_confirmed`). |
| Error of the level: tilt about the target line `δ` | Error of the horizontal launch angle | `δ · tan(vla)`: 0.02 degrees for `δ` = 0.1 degrees and `vla` = 12 degrees |
| Scale error `ε` (baseline length, or fixture dimensions) | All positions change by the factor (1 + ε). Ball speed and club speed change by `ε`. The angles do not change. | The fixture solver finds it and corrects it ([calibration fixture specification](calibration-fixture-spec.md)) |
| Error of the direction of the baseline | Depth error that changes across the image. It goes mostly into the horizontal launch angle. | The camera calibration and the epipolar check of the fixture solver |
| Error of the flash intervals | Speed error | 0.1 µs in 1500 µs: 0.007 %. Not important. |
| Latency of the first flash time | All times move by the same value | No effect on a speed. A few microseconds on `impact_us`. |
| Image of a sphere off the axis | The centre of the ellipse is not the image of the centre of the sphere | 0.58 px at 320 px from the image centre and 1.17 px at 640 px, at 0.5 m. 0.30 px and 0.60 px at 0.7 m. The position step corrects it (section 8.3). |
| Bias of the centre toward the strobe (section 9.12) | The same direction for all the images of one camera. Opposite directions in the two cameras change the disparity: a scale error of the depth and a bias of the ball speed | Reference estimator of the study: 0.64 px to 1.39 px, a speed bias of −0.32 % to −0.47 %. Detector 1.2.0 with step 6a: much less on synthetic frames (section 7.3). Acceptance condition AC2 (section 9.13). |
| Movement during a flash (12 µs) | The image is longer along the movement: 1.9 px at 0.5 m and 1.4 px at 0.7 m at 60 m/s | No error of the centre if the time of the image is the centre of the flash (section 6.3) |
| Gravity | 0.044 mm in 3 ms | The fit includes it (section 8.4) |
| Air drag | Approximately 0.1 % of the speed in 3 ms at 60 m/s (assumption A10) | Not corrected in the first version |
| Residual error of the lens model | Errors that change across the image | The reprojection error of the camera calibration (`rms_px`). It adds to `σ_c` for the positions far from the centre. |

### 9.7 Summary and the expected status

| Value | Depends on `D` | Depends on `b` | Depends on the session calibration |
| --- | --- | --- | --- |
| Ball speed | In proportion to `D` | A little, through the depth term (section 9.3) and the scale of the baseline | No |
| Vertical launch angle | In proportion to `D` | No (first order) | Level |
| Horizontal launch angle | In proportion to `D²` | **Yes, approximately `1 / b`** | Aim, and the level through `tan(vla)` |
| Club speed | In proportion to `D` | Only for the method `stereo` | No |
| Spin rate | Through the size of the ball image | No | No |
| Spin axis | Through the size of the ball image | No | Aim and level |

Expected status of each value from the uncertainty (section 10.2), without flags. `σ_c` = 0.25 px, `N` = 3, `vla` = 12°, `aim_sigma_deg` = `level_sigma_deg` = 0.1. M = `measured`, E = `estimated`. The number is the standard uncertainty with the session calibration (ball speed in %, angles in degrees):

| `D` | `b` | Ball speed 60 / 35 m/s | VLA 60 / 35 m/s | HLA 60 / 35 m/s |
| --- | --- | --- | --- | --- |
| 0.5 m | 0.1 m | M 0.11 / M 0.13 | M 0.10 / M 0.11 | E 0.32 / E 0.53 |
| 0.5 m | 0.2 m | M 0.07 / M 0.10 | M 0.10 / M 0.11 | M 0.18 / E 0.28 |
| 0.5 m | 0.3 m | M 0.06 / M 0.09 | M 0.10 / M 0.11 | M 0.14 / M 0.20 |
| 0.7 m | 0.1 m | M 0.15 / M 0.18 | M 0.11 / M 0.12 | E 0.61 / E 1.03 |
| 0.7 m | 0.2 m | M 0.10 / M 0.14 | M 0.11 / M 0.12 | E 0.32 / E 0.52 |
| 0.7 m | 0.3 m | M 0.09 / M 0.13 | M 0.11 / M 0.12 | M 0.22 / E 0.36 |

The ball speed in this table comes from the exact model with images centred between the cameras (a fit without weights). The HLA comes from the first-order formulas. The VLA values agree with the exact model of two cameras, not with the first-order formulas: these give 0.109 / 0.123 degrees at 0.5 m and 0.116 / 0.142 degrees at 0.7 m (camera geometry study, table `printed_disagree`, item D3). The status does not change.

### 9.8 Worked example

A shot at `D` = 0.6 m, `b` = 0.2 m (assumption), parallel cameras, `N` = 3, `σ_c` = 0.25 px, `v` = 60 m/s, `vla` = 12°, `hla` = 0°. The session calibration has `aim_sigma_deg` = 0.1 and `level_sigma_deg` = 0.1, and `level_reference` `"mat"`. The movement status is `"not_known"`.

1. `σ_l` = 0.6 × 0.25 / 1333.3 = 0.1125 mm. `σ_v` = 0.0001125 / (0.0015 × √2) = 0.053 m/s.
2. `γ` = 2 × atan(0.2 / 1.2) = 18.9°. `σ_Z` = 0.1125 / (√2 × sin 9.46°) = 0.484 mm. `σ_vZ` = 0.000484 / (0.0015 × √2) = 0.228 m/s.
3. Ball speed: the 3 images cover 0.176 m. The first and the last image are 0.088 m from the centre line: `θ_e` = atan(0.088 / 0.6) = 8.3°, sin `θ_e` = 0.145. `σ_speed` = √(0.053² + (0.145 × 0.228)²) = 0.063 m/s = 0.10 %. (The exact model gives 0.050 m/s with a fit without weights, and 0.047 m/s with the weighted fit of section 8.4: camera geometry study, table `printed_check`.)
4. Vertical launch angle: `σ_fit` = 0.053 / 60 = 0.00088 rad = 0.051°. With the level: √(0.051² + 0.1²) = 0.11°.
5. Horizontal launch angle: `σ_fit` = 0.228 / (60 × cos 12°) = 0.0039 rad = 0.22°. With the aim and the tilt: √(0.22² + 0.1² + (0.1 × tan 12°)²) = 0.25°.
6. Status (section 10.3): the ball speed (0.10 % ≤ 0.5 %), the vertical launch angle (0.11° ≤ 0.25°) and the horizontal launch angle (0.245° ≤ 0.25°) are `measured`. With `b` = 0.1 m, the same shot gives approximately 0.45° for the horizontal launch angle: `estimated`.
7. Flags: `movement_not_known` (factor 0.95) and `level_not_confirmed` (factor 0.95) on VLA, HLA and SA. Confidence of the HLA (section 10.4): `c_u` = 1 (0.245 ≤ 0.25), thus 1 × 0.95 × 0.95 = 0.90. The status stays `measured`.

### 9.9 Reason for the range 0.5 m to 0.7 m

The owner made the range smaller on 8 December 2026 (it was 0.5 m to 1.0 m), because the horizontal launch angle does not meet its first target at 1.0 m. The numbers at 1.0 m (ball image radius 28 px, `N` = 3, 1500 µs):

| Item | Value at 1.0 m |
| --- | --- |
| `σ_hla` from the fit, `σ_c` = 0.25 px, at 60 / 35 m/s | 1.20 / 2.05° (`b` = 0.1 m), 0.60 / 1.03° (`b` = 0.2 m), 0.40 / 0.69° (`b` = 0.3 m) |
| Centre error necessary for the budget of 0.23° | `0.48 · b` px or less at 60 m/s, `0.28 · b` px or less at 35 m/s |
| One camera, `σ_r` = 0.25 px | `σ_Z` = 8.8 mm, `σ_hla` = 4.0 / 6.8° |
| A longer flash pattern | 6 flashes at 2000 µs give approximately 0.30° at 60 m/s (`b` = 0.2 m, `σ_c` = 0.5 px). The images then cover 0.60 m. The spin limit becomes 15 000 RPM. |

If a later decision makes the range larger, a flash pattern that changes with the session distance is the most effective change.

### 9.10 Measured with the fit (task V4-T4)

These are measurements with the code of tasks V4-T1 to V4-T4: the detector, the associate step, the position step, the fit and the reference step, on synthetic shots. The profile `study` of this section is the profile before pull request #170: 7 flashes, 2000 µs apart (now the profile `study-7`, section 5.1). The exception is the last milestone table of this section ("The milestone after the club head model"): it uses the profile `study` after pull request #170 (8 flashes, 1750 µs apart) and settings 0.5.2. The last part ("The two flash patterns on the same records", issue #190) names the two profiles. The first measurements used detector 1.1.0; the other milestone tables use the whole chain with detector 1.2.0 and settings 0.5.1. The synthetic calibration is perfect. Thus the errors have no part from the aim, the level or the lens.

**Perfect observations with 0.25 px of noise** (the truth circles, `tests/associate_rig.py`, through the position step and the fit, `tests/test_analysis_fit.py`; 160 shots of the range of `draw_shot` for each case, 20 m/s to 80 m/s, VLA 0 to 40 degrees). The 95th percentile of the absolute error, and the standard deviation of the normalised error (error / reported `σ_fit`):

| Profile | `D` | Speed | VLA | HLA | Launch time | Normalised error sd (speed, VLA, HLA, launch) |
| --- | --- | --- | --- | --- | --- | --- |
| default | 0.5 m | 0.36 % | 0.26° | 1.87° | 7.6 µs | 0.87, 1.01, 0.90, 0.90 |
| default | 0.7 m | 0.94 % | 0.35° | 3.57° | 20.7 µs | 1.04, 0.92, 0.96, 1.03 |
| study (7 flashes, 2000 µs) | 0.5 m | 0.12 % | 0.05° | 0.24° | 6.6 µs | 1.04, 1.00, 1.16, 1.00 |
| study (7 flashes, 2000 µs) | 0.7 m | 0.11 % | 0.04° | 0.25° | 10.5 µs | 0.98, 0.93, 1.00, 1.00 |
| study (8 flashes, 1750 µs) | 0.5 m | 0.10 % | 0.04° | 0.17° | 5.1 µs | 1.05, 0.98, 0.98, 0.96 |
| study (8 flashes, 1750 µs) | 0.7 m | 0.09 % | 0.04° | 0.24° | 9.5 µs | 0.93, 0.88, 0.99, 1.06 |

Pull request #170 (11 December 2026) changed the flash pattern of the profile `study` from 7 flashes 2000 µs apart to 8 flashes 1750 µs apart (2 before the impact). The 7-flash pattern is now the profile `study-7`. The rows "8 flashes" are the same test on the new profile (with 3 flashes at rest, `draw_shot` gives 5 flashes after the launch: 8 flashes at most, docs/safety.md section 2.4).

The reported uncertainty tells the real error (a standard deviation of the normalised error of 0.87 to 1.16). The speed uses `ball_speed_fit_sigma_mps` (the synthetic flight has no drag; the drag term of section 8.4 step 7 makes the total larger on the study profile). The test requires the 95th percentile below 1.35 × the prediction 1.96 × RMS(`σ_fit`) of each cell (the largest ratio over three seeds is 1.25), not the milestone number: the profile `default` at 0.7 m is predicted at 0.76 % for the speed, near the milestone 1 %. The numbers of section 8.3 (the simple fit of the test of task V4-T3, typical shots) are smaller, because this range has more slow and high shots. With the design value 0.25 px, the HLA of the profile `default` is far above the limit of 0.5 degrees (section 9.4).

The same observations through the associate step as well (100 shots for each case): the study profile gives a two-camera result for 100 of 100 shots, and 100 (0.5 m) and 99 (0.7 m) of them have all three values inside the limits. The profile `default` gives a two-camera result for only 34 (0.5 m) and 28 (0.7 m) of 100 shots: in 57 of 100 shots each camera has only one moving image that is apart from the ball at rest (1 flash before and 2 after the impact; the first moving image often merges with the ball at rest). In 12 of the 34 shots at 0.5 m the associate step gave the merged image a flash number without `ambiguous`. Its centre is between the two balls: the speed is then 0.2 % to 0.3 % low (normalised error mean −2). This is inside the limit of 1 %, but the quality step (task V4-T5) or the associate step must find it. The review of task V4-T4 found that no check of the fit finds a merged first image with 2 positions without the radar (section 8.4, "What the checks can find").

**Rendered frames, the milestone of Vision 4 by hand, with detector 1.1.0** (100 full swings for each case, 20 of each set `full-driver`, `full-woods`, `full-hybrids`, `full-irons`, `full-wedges`, full size, through `analyse_record`; 400 shots, 563 s on 4 processes). "Inside": speed error 1 % or less, VLA and HLA errors 0.5 degrees or less, for the two-camera results.

| Profile | `D` | Two-camera results | Inside: speed / VLA / HLA / all three | Inside and `measured`: speed / VLA / HLA |
| --- | --- | --- | --- | --- |
| default | 0.5 m | 40 | 40 / 40 / 40 / 40 | 40 / 40 / 0 |
| default | 0.7 m | 40 | 40 / 40 / 40 / 40 | 40 / 40 / 0 |
| study | 0.5 m | 97 | 97 / 97 / 97 / 97 | 9 / 9 / 9 |
| study | 0.7 m | 97 | 97 / 97 / 97 / 97 | 85 / 90 / 85 (90 / 90 / 85 before the review of task V4-T4) |

The review of task V4-T4 ran the same 400 shots again (the records on disk, settings 0.5.0, 163 s on 4 processes). The values and the errors are the same; only the status changed. The new causes on the two-camera results: `launch_outside_window` for 2 shots of the study profile at 0.5 m (both correct: `launch_us` 3.0 ms and 3.1 ms early, with a moving image taken as the ball at rest; these were already `estimated`) and for 5 shots at 0.7 m (all false: `launch_us` correct within 46 µs, and within 1.5 σ). In these 5 shots `flashes_at_rest` of the associate step is 3, but the ball was at rest at 2 flashes: the third flash comes 0.25 ms to 1.8 ms after the launch (in the 3 driver and wood shots the image of the ball at rest in camera A is brighter, 164 against 155 for a count of 2; the 2 iron shots have a saturated ball at rest. The cause is not confirmed, probably the club at the place of the ball). Thus the speed of 5 correct shots is now `estimated`. This is a defect of the count of the associate step (section 8.2 step 6), not of the window; the window uses the count as it is. No other cause was set (`radius_contradiction`, `calibration_scale_not_known`: 0). No two-camera `measured` speed is outside 1 %.

- The largest errors of the two-camera results: speed 0.07 %, VLA 0.07 degrees, HLA 0.15 degrees. No two-camera result is outside the limits.
- The profile `default`: 60 of 100 shots give no fit (fewer than 2 positions; most irons and wedges). The same limit shows with perfect observations (above): it is the flash pattern of the profile, not the detector. The HLA has the status `estimated` for all its results (its uncertainty is more than 0.25 degrees).
- The study profile at 0.5 m: the detector 1.1.0 does not find the ball at rest (section 8.2). Thus the associate step sets `ambiguous` (`rival`) for 88 of 100 shots, and the values are `estimated` (section 8.8). This case waits for the fix of the detector. In 10 shots the associate step took a moving ball image (40 mm to 85 mm along the path) as the ball at rest. `launch_us` is then wrong by 0.3 ms to 3 ms, but each of these shots has `ambiguous`. Since analysis 0.5.0 (issue #231, section 8.8) such a shot can have BS, VLA and HLA `measured` if `rival` is its only reason and its rivals agree: the launch point is then the point of the path nearest to the moving image, thus the VLA can be wrong by the turn by gravity between that image and the real launch point (an estimate of the review of pull request #235: at most about 0.15 degrees for a wedge). The review saw no such case with detector 1.4.0.
- The study profile at 0.7 m: 3 wedge shots give no fit, 7 shots are `ambiguous` (`rival`), and 5 shots have an HLA uncertainty above 0.25 degrees.
- The normalised error (error / reported `σ_fit`) on rendered frames has a standard deviation of 0.04 to 0.5: the reported uncertainty is 2 to 25 times too large, because the minimum of 0.25 px is much more than the error of the detector on synthetic frames (section 8.3).
- Without a ball at rest the fit gives the velocity at the first position (section 8.4, step 6). Gravity has then changed the VLA: the VLA is 0.03 degrees low on average (at most 0.065 degrees) in these sets. The uncertainty does not include this bias.
- With a stereo ball at rest, `launch_us` is correct within 0.7 µs (default) and 14 µs (study 0.7 m).

**Time** (one CPU thread of the development PC, full-size frames, median of 12 shots): `analyse_record` 1.18 s. Of this, the detect step 1.01 s, the associate step 0.05 s (0.07 s to 0.24 s for the study profile), the position step 0.012 s, the fit 0.001 s, the reference and the quality step less than 0.001 s. The largest time was 1.84 s (and 4.2 s with 4 analyses in parallel). After the review of task V4-T4 (12 shots again): `analyse_record` median 1.0 s, the fit 0.001 s, the reference and the quality step less than 0.001 s. The live target is 2 s (section 12.3). The detector is the risk (open item 6 of section 14).

**The milestone again with the whole chain at its latest state** (detector 1.2.0, the associate step with `flashes_at_rest_range`, settings 0.5.1: the merge of the branches `v4-t2-association` and `v4-t3-position` into `v4-t4-fit`; the same 400 records on disk; one process). All counts are against the 100 shots of a cell. "Inside": speed error 1 % or less, VLA and HLA errors 0.5 degrees or less; a value without a number is not inside. Reading (a): two-camera result and inside all three limits. Reading (b): the same, and the three values `measured`. The milestone is 95 of 100.

| Profile | `D` | Two-camera results | Inside: speed / VLA / HLA / all three (a) | Inside and `measured`: speed / VLA / HLA / all three (b) | (a) reached | (b) reached |
| --- | --- | --- | --- | --- | --- | --- |
| default | 0.5 m | 100 (40 before) | 100 / 99 / 92 / 92 | 54 / 40 / 0 / 0 | no | no |
| default | 0.7 m | 100 (40 before) | 99 / 100 / 81 / 81 | 52 / 40 / 0 / 0 | no | no |
| study | 0.5 m | 99 (97 before) | 98 / 98 / 98 / 98 | 44 / 44 / 44 / 44 (9 / 9 / 9 before) | yes | no |
| study | 0.7 m | 99 (97 before) | 99 / 99 / 99 / 99 | 96 / 96 / 93 / 93 (85 / 90 / 85 before) | yes | no |

- No value with the status `measured` is outside its limit (0 of 400 shots). The largest errors of a value with a number: default 0.5 m speed 0.46 %, VLA 1.98 degrees, HLA 0.17 degrees (the VLA in one iron shot with 2 positions, `estimated` with σ 1.07 degrees); default 0.7 m speed 0.05 %, VLA 0.33 degrees, HLA 19.1 degrees (one iron shot with the flag `unused-on-path`, `estimated` with σ 3.75 degrees); study 0.5 m speed 0.05 %, VLA 0.05 degrees, HLA 0.24 degrees; study 0.7 m speed 0.35 %, VLA 0.01 degrees, HLA 0.41 degrees (two flagged wedge shots).
- The profile `default`: detector 1.2.0 gives a separate merged circle for the first image after the impact, thus all 100 shots of each distance give 2 stereo positions and a two-camera result (40 before). The HLA has no `measured` status in any shot: its uncertainty is 0.52 degrees or more at 0.5 m and 1.0 degree or more at 0.7 m (section 9.4), more than the limit 0.25 degrees; above 5 degrees the HLA has no value (section 10.2) (8 shots at 0.5 m, 18 at 0.7 m, most of them wedges). Thus reading (a) is not reached (92 and 81) and reading (b) is 0. This is the flash pattern and the baseline of the profile, not a defect of a step. The associate step flags 3 shots (0.5 m) and 5 shots (0.7 m) (`unused-on-path`, `rival`).
- The study profile at 0.5 m: reading (a) is reached (98). Reading (b) misses 56 shots. 55 of them have the flag of the associate step (the quality step gives the cause `few_ball_images`, the values `estimated`): 48 `rival` only (drivers, woods, hybrids, irons: the ball at rest is saturated, thus the count is a range such as 2 to 4, and the last images are outside the image; the flash numbers shifted by one are equally good, section 8.2), 2 `rival` and `unused-on-path` (irons 3 and 19: a moving image taken as the ball at rest, `launch_us` 1.6 ms and 1.9 ms early; irons 3 also has `radius_contradiction`), 2 `rival` and `launch-at-flash` (wedges 8 and 19: no ball at rest found), 2 `unused-on-path` (wedges 11 and 15), 1 `rival`, `no-line`, `no-launch` (wedges 12: one camera only, no fit). The values of the flagged shots are inside the limits, except wedges 12 and driver 19 (no values: the fit is rejected, `chi2`; the last image is a circle at the right edge of the image in the two cameras, 6 mm off the path with `radius_contradiction`, and with 3 positions the fit cannot remove it). The one shot without a flag: irons 20 (`radius_contradiction` of the saturated, merged ball at rest; values correct). The impact time of the microphone removes the shift of the drivers on rendered frames (section 8.2); `record_input` does not give it yet (task V5-T1).
- The study profile at 0.7 m: reading (b) misses 7 shots: 3 wedges with an HLA uncertainty above 0.25 degrees (`estimated`), 2 wedges without a ball at rest (`rival`, `launch-at-flash`), wedges 12 (one camera, no fit), and driver 18 (`radius_contradiction`: the last image in camera B is a circle at the right edge of the image, 9 mm off the path; its chi-square in the fit is 56, but the fit keeps it because `chi2_per_dof` 6.6 is less than 9; the values are inside the limits). The 5 shots with a false `launch_outside_window` of the review of task V4-T4 are gone: the count of the associate step is right in 97 shots, and no shot has `launch_outside_window`.
- The count of the flashes at rest: the range holds the true count in 98 of 100 shots at each study distance (the other 2: no ball at rest found). At 0.5 m 57 shots have a range wider than one count. The profile `default`: the count is right in all 200 shots.
- The launch time: with the status `measured` its error is 45.8 µs or less (default 0.5 m), 1.9 µs (default 0.7 m), 23.1 µs (study 0.5 m) and 2.9 µs (study 0.7 m). The errors above 100 µs (one default shot, 3 study shots at 0.5 m, 0.28 ms to 1.9 ms) are all `estimated` with a flag of the associate step.
- Time (one process on the development PC, 8 threads, the processor 14 % to 25 % loaded during the run, full-size frames). `analyse_record` median / largest: default 0.5 m 0.67 s / 0.97 s, default 0.7 m 0.46 s / 0.63 s, study 0.5 m 1.61 s / 2.65 s, study 0.7 m 1.01 s / 1.24 s. The detect step is most of it (median 0.43 s to 1.38 s, largest 2.36 s); the associate step median 16 ms (default) and 0.18 s to 0.22 s (study), largest 0.66 s; the position step 11 ms to 12 ms (largest 20 ms); the fit 1 ms (largest 3 ms); the reference and the quality step less than 1 ms. The study profile at 0.5 m goes above the live target of 2 s (section 12.3) in some shots.

**The milestone after the club head model** (11 December 2026). Pull request #170 (issue #166, the club head model with loft and contact time) changed the synthetic data: the profile `study` now has 8 flashes 1750 µs apart (2 before the impact), not 7 flashes 2000 µs apart (that pattern is now the profile `study-7`), and a shot with the club head has a contact phase (the flashes are placed from the impact, `truth.json` has `impact_us` and `in_contact`). The full-swing sets of the milestone have no club head: for them only the flash pattern of the study profile changed; the shots of the plan are the same, and the profile `default` gives the same records and the same results as before. New records (rendered again with the code of `main` after #170, full size, 100 full swings for each cell, 20 of each set `full-driver`, `full-woods`, `full-hybrids`, `full-irons`, `full-wedges`), detector 1.2.0, settings 0.5.2 (the search limits of section 8.2 step 3 for 8 flashes); in brackets the result with the limits of settings 0.5.1, and the table above (7 flashes):

| Profile | `D` | Two-camera results | Inside: all three (a) | Inside and `measured`: all three (b) | (a) reached | (b) reached |
| --- | --- | --- | --- | --- | --- | --- |
| default | 0.5 m | 100 (100) | 92 (92; 92 before #170) | 0 (0; 0) | no | no |
| default | 0.7 m | 100 (100) | 81 (81; 81) | 0 (0; 0) | no | no |
| study | 0.5 m | 97 (97; 99) | 97 (97; 98) | 33 (10; 44) | yes | no |
| study | 0.7 m | 97 (97; 99) | 97 (97; 99) | 93 (49; 93) | yes | no |

- No value with the status `measured` is outside its limit (0 of 400 shots, also with the limits of settings 0.5.1). The largest errors of a two-camera result of the study profile: speed 0.05 % (0.5 m) and 0.09 % (0.7 m), VLA 0.007 degrees, HLA 0.046 degrees.
- The search limits of settings 0.5.1 were too small for 8 flashes: the associate step set `search-limit` for 27 shots at 0.5 m and 45 shots at 0.7 m (the values `estimated`). Settings 0.5.2 (900 nodes, 500 lines) remove all of them.
- 3 wedges for each study distance give no two-camera result (wedges 8, 12, 19; ball speed 17.6 m/s to 19.7 m/s): with 1750 µs between the flashes the ball images of a slow ball overlap in one region, and the detector gives one merged circle for each camera. With 2000 µs only wedges 12 failed. This is a limit of the detector for slow balls with the 8-flash pattern (section 7.3, step 10), not fixed here.
- The study profile at 0.5 m: reading (b) is 33 (44 with 7 flashes). 64 shots have the flag of the associate step: 61 `rival` only (the count of the flashes at rest is a range, 63 shots with a range wider than one count; the last images are outside the image), 2 `unused-on-path`, 1 `rival`, `no-line`, `no-launch`. The impact time of the microphone removes the shift (section 8.2); `record_input` does not give it yet (task V5-T1). The study profile at 0.7 m: reading (b) misses 7 shots: the 3 wedges without a two-camera result, 2 woods with `radius_contradiction`, 1 driver with `rival`, 1 wedge with an HLA uncertainty above 0.25 degrees.
- With 8 flashes the last image is more often at the edge of the image. A ball image that the edge cuts by more than about half can give a circle biased by 3 mm to 12 mm; these were marked with `radius_contradiction`, and the quality step gives no `measured` value from them. A less cut image was accurate. The review of pull request #187 (these records, full size): of 27 positions cut by the edge, 7 were marked (all cut by more than 50 %, errors 3 mm to 12.5 mm) and 20 were not marked (cut 4 % to 59 %, errors 0.15 mm or less, values correct); about 150 positions moved to be cut 10 %, 30 % or 50 % at the four edges: none marked, all accurate. The cause `radius_contradiction` is on 3 shots at 0.5 m and 2 shots at 0.7 m (1 and 1 before #170); in 3 of these 5 shots the marked position is the last image, cut by the right edge of the image (the other 2: the ball at rest, and the first image after the impact). Since detector 1.6.0 (issue #241) this is corrected in the detector: section 7.3 step 6b, and the note at the end of this section.
- Time (one quiet process, 20 shots of each study cell, full size): the associate step median 0.26 s (0.5 m) and 0.37 s (0.7 m), largest 0.60 s (0.18 s and 0.25 s with the limits of settings 0.5.1); `analyse_record` median 1.89 s (0.5 m) and 1.40 s (0.7 m), largest 2.56 s and 1.90 s.

Known limits after pull request #170 (the review of pull request #187):

- A merged first image that the fit keeps gives a `measured` speed with an error up to about 0.7 %: inside the limit of 1 %, but not by design. The test of the fit (the truth circles with the first image moved halfway to the ball at rest, 300 shots at each study distance): the fit is rejected (`chi2`), or the outlier step removes the merged position, or, if the first image is near the ball at rest, the fit keeps it: 34 shots at 0.5 m and 43 at 0.7 m, of them 33 and 42 with a `measured` speed, the largest speed error 0.26 % and 0.70 % (section 8.4, "What the checks can find").
- The time of the associate step on a frame with 8 to 10 ball candidates on the path is about 1 s (settings 0.5.2; about 0.2 s before): section 8.2 step 3.
- The set `club-cover` (the club head covers ball images) gives no two-camera result in either profile (8 records of the `ci` size for each profile), also before pull request #170. Not done.

**The two flash patterns on the same records** (issue #190, 12 December 2026). The profile `study` (8 flashes, 1750 µs apart, 2 before the impact) and the profile `study-7` (7 flashes, 2000 µs apart, 2 before the impact), with the code of `main` after pull request #220: detector 1.2.0, settings 0.5.2 (900 nodes, 500 lines). New records, full size, 100 full swings for each cell (20 of each set `full-driver`, `full-woods`, `full-hybrids`, `full-irons`, `full-wedges`), through `analyse_record`, one process. During all the measurements other processes kept the development PC at 100 % load (sampled 164 times). Thus the times are CPU times of the process, and they are approximately 2.4 times the times without load (the slowest input of section 8.2 step 3: 1.03 s to 1.11 s without load in pull request #187, 2.45 s to 2.70 s here). The table of section 5.1 ("Evidence of the analysis") is the summary.

| Profile | `D` | Two-camera results | (a) | (b) | Flag of the associate step | No two-camera result |
| --- | --- | --- | --- | --- | --- | --- |
| study | 0.5 m | 97 | 97 | 33 | 64 (61 `rival` only) | wedges 8, 12, 19 |
| study | 0.7 m | 97 | 97 | 93 | 1 | wedges 8, 12, 19 |
| study-7 | 0.5 m | 99 | 98 | 47 | 53 (48 `rival` only) | wedges 12 |
| study-7 | 0.7 m | 99 | 99 | 90 | 6 | wedges 12 |

- No value with the status `measured` is outside its limit (0 of 400 shots). The study profile gives the same counts as the milestone table above ("after the club head model"). The study-7 driver 19 at 0.5 m is a two-camera result without values (the fit is rejected; flag `rival`), as in the milestone table with 7 flashes.
- The 7-flash counts are different from the milestone table above (reading (b) 47 / 90 here, 44 / 93 there). What is known: (1) the records are different. The shots of the plan are the same, but the noise seed of a session comes from the index of the profile (`session_seed` in `synth/sets/build.py`): the older records were rendered with the profile `study` (index 1, then 7 flashes), these with `study-7` (index 2). (2) The search limits are not the cause: on these records the limits of settings 0.5.1 (400 nodes, 300 lines) give the same association in all 200 shots of `study-7`. (3) The same shot can give a different result with other noise (the cut image of driver 18 below). (4) The code of the renderer at the two times is not compared. The shots that changed are not identified; thus the exact reason is not known.
- Slow wedges: the 3 full wedges below 20 m/s (8: 19.0 m/s, 12: 17.6 m/s, 19: 19.7 m/s) give no two-camera result with 8 flashes at the two distances: the ball images of the slow ball overlap, and the detector gives merged circles. With 7 flashes wedges 8 and 19 give a two-camera result (`estimated`: flags `rival` and `launch-at-flash`), and wedges 12 does not. The test `test_known_fact_the_slow_wedges_without_a_two_camera_result` (`tests/test_analysis_flash_patterns.py`) keeps this fact for the two profiles at 0.5 m; it fails when the fact changes. **Since detector 1.5.0** (step 12 of section 7.3, the fit of ball images that overlap, issue #100; analysis 0.6.0) the three wedges give a two-camera result with the two patterns at 0.5 m, with 4 to 6 moving images in each camera and no reason of the associate step. The numbers above are those of 12 December 2026, before that detector. The test now keeps the new fact: no record of the three is without a two-camera result.
- Reading (b) at 0.5 m: 33 with 8 flashes, 47 with 7 flashes. Most of the difference is the flag `rival`: the count of the flashes at rest is a range, and the flash numbers shifted by one are equally good (section 8.2). This waits for the impact time of the microphone (task V5-T1). At 0.7 m the 7-flash pattern has 3 shots fewer: it keeps the slow wedges, but 6 shots have a flag of the associate step (`unused-on-path`, `launch-at-flash`, `rival`; 1 with 8 flashes).
- The time of the associate step (CPU time at load; median / 90th percentile / largest): study 0.5 m 0.63 s / 1.36 s / 1.72 s, study 0.7 m 0.88 s / 1.35 s / 1.63 s, study-7 0.5 m 0.41 s / 0.75 s / 1.06 s, study-7 0.7 m 0.53 s / 0.83 s / 0.98 s. A second run on the same records gave medians within 10 %. `analyse_record` (CPU time at load, median / largest): study 5.07 s / 7.63 s (0.5 m) and 3.27 s / 4.45 s (0.7 m), study-7 4.01 s / 5.58 s and 2.59 s / 3.27 s. The detect step is most of it; the associate step is 11 % to 39 % of the detect step (median of each cell).
- The slowest input of the associate step (9 equal candidates on the image line or in a cloud near the path, section 8.2 step 3; 5 runs, CPU time at load): study 2.45 s to 2.89 s, study-7 2.14 s to 2.72 s. With 10 candidates on the line, study-7 takes 2.59 s to 3.42 s. Thus the slowest input is about the same for the two patterns; only the time of the usual shot is different.
- Other search limits on the same detections (the associate step again with the same input): with 600 nodes and 400 lines no shot of the 400 has `search-limit`, and the association is the same in all shots; with 400 nodes and 300 lines (settings 0.5.1) the study profile has `search-limit` in 27 shots (0.5 m) and 45 shots (0.7 m), the profile `study-7` in none. The slowest input with 600 nodes and 400 lines: 9 candidates take 0.6 s to 0.8 s at load (with `search-limit`), but 8 candidates on the line still take 2.0 s to 2.4 s (the search completes inside the limits).
- Ball images that the edge of the image cuts (a cut is the part of the true disc outside the image): 71 positions in all. 9 are marked `radius_contradiction` (cut 59 % to 78 %, errors 3.1 mm to 12.5 mm). The 62 positions not marked have an error of 0.21 mm or less (cut up to 66 %). From 59 % to 68 % a cut image is either accurate or marked: the same shot (study-7 driver 18 at 0.5 m, cut 59 %) gave 6.9 mm and marked in the milestone records, and 0.11 mm in a session of one shot (other noise). No cut position gives a wrong value without a mark. The test `test_a_ball_image_that_the_edge_cuts_is_marked_or_accurate` keeps this for the two profiles at 0.5 m (four drivers, cuts of 38 % to 68 %; accurate: 0.5 mm or less). The measurements give no reason for a new rule of the quality step. **Since detector 1.6.0** (issue #241; the cause was a gate of step 6a, section 7.3 step 6b) the rule changed in the detector: a ball image gets its centre up to a cut of 70 % and gives no observation above it. Measured on the 2400 shots of the sets of full swings of the benchmark (section 12.5.2, analysis 0.7.0, the Linux sessions, 14 December 2026): 1068 cut images of the moving ball; 734 with a cut of 70 % or less, of which 718 with an observation (all refined circles), centre error median 0.03 px to 0.10 px, largest 0.58 px (2.06 × the uncertainty with the floor of 0.25 px); 590 are in a position, the largest position error is 0.35 mm, and no moving position has the marker `radius_contradiction` (detector 1.5.0: 70 shots with a marked moving position, of which 48 failed reading (b), 2 of them with a rejected fit of 3 positions). The 334 images with a larger cut give no observation; 19 shots have one position fewer than with detector 1.5.0, each one a position that was marked. The marker and the rule of the quality step do not change: a wrong image (for example a wrong pair) is still marked, and one shot keeps the marker on the ball at rest (`tee-offset`, `study-7`, 0.5 m, record 13: the circle of the ball at rest is 4.3 px wrong, section 7.3 step 10, "Not corrected"). The test `test_a_ball_image_that_the_edge_cuts_is_marked_or_accurate` now also requires that these four positions are accurate and not marked.
- Not about the edge, found in the same records: in study irons 4 at 0.5 m the first image after the impact (flash 2) merges with the ball at rest, and in camera B its circle is 39 px from the true centre. The position is 31.49 mm off and not marked (its reported σ is 9.60 mm), and the fit keeps it (`chi2_per_dof` 0.91). The three values are `measured` and correct (errors: speed 0.01 %, VLA 0.0002 degrees, HLA 0.009 degrees). In study woods 14 at 0.5 m the same case is marked (37.52 mm), and the values are `estimated`. This is the known limit "a merged first image that the fit keeps" (above, after the milestone table): no check limits this case now. With fewer positions the weight of such a position is larger, thus it is a risk for a `measured` value. Not corrected here.
- Wrong pairs (the loop of the test of the position step with more shots: 1000 shots for each profile, 0.5 m to 0.7 m, truth circles with 0.25 px of noise, five seeds of 200 shots): study 7 of 7842 wrong pairs are not removed and not marked (0.09 %; 0 to 3 for each seed), study-7 13 of 6564 (0.20 %; 1 to 5 for each seed, at most 0.38 %). All of them are swapped pairs (the image of camera A in camera B and the reverse), none is a pair of two adjacent flashes; their position errors are 1.7 mm to 7.9 mm (study) and 0.3 mm to 7.1 mm (study-7). The correct pairs: the position step removes 10 of 4921 (study) and 7 of 4282 (study-7), and marks 7 and 7. The test allows 1 %. This is the position step alone: no measurement follows a pair that escapes through the fit and the quality step.

### 9.11 The decided arrangement and the two flash patterns (revision 3)

The owner decided on 10 December 2026: a baseline of 0.25 m, each camera turned toward the other camera, and a maximum of 8 flashes (section 5.1). The turn does not change `γ` (section 9.4). It keeps the common view of the two cameras on the target line ([camera geometry study](camera-geometry-study.md), sections 6.1 and 6.2: with parallel cameras and `b` = 0.25 m the common view at 0.5 m is only 0.16 m).

| Item | 0.5 m | 0.6 m | 0.7 m | Source |
| --- | --- | --- | --- | --- |
| Common view along the target line (full ball in the two images) | 0.45 m | 0.50 m | 0.55 m | Study 6.2, table `views` |
| Driver at 60 m/s: images after the impact in the common view, worst shot, 8 flashes (2 + 6, 1750 µs) | 3 of 6 | 4 of 6 | 4 of 6 | Study 7.4.4, table `pattern_worst`, column `images_in_view_fastest` |
| The same, 7 flashes (2 + 5, 2000 µs) | 2 of 5 | 3 of 5 | 3 of 5 | The same |
| Short iron at 35 m/s: images in the common view, worst shot, 8 flashes | 5 of 6 | 6 of 6 | 6 of 6 | Table `pattern_worst`, column `images_in_view_35` |
| The same, 7 flashes | 5 of 5 | 5 of 5 | 5 of 5 | The same |

A covered first image (section 5, fact 2) removes one more image in the Monte Carlo of the study.

First-order `σ_hla` of the fit (section 9.4, `b` = 0.25 m, `σ_c` = 0.25 px, `vla` = 0, in degrees; `flopshot.analysis.errors.sigma_hla_fit_deg` with `exact_gamma=True`). `N` is the number of images in the common view of the table above, for each pattern and distance (without a covered image):

| Pattern | Shot | 0.5 m | 0.6 m | 0.7 m |
| --- | --- | --- | --- | --- |
| 8 flashes, 1750 µs | Driver 60 m/s | 0.105 (`N` = 3) | 0.095 (`N` = 4) | 0.129 (`N` = 4) |
| 7 flashes, 2000 µs | Driver 60 m/s | 0.185 (`N` = 2) | 0.132 (`N` = 3) | 0.178 (`N` = 3) |
| 8 flashes, 1750 µs | Short iron 35 m/s | 0.081 (`N` = 5) | 0.087 (`N` = 6) | 0.118 (`N` = 6) |
| 7 flashes, 2000 µs | Short iron 35 m/s | 0.071 (`N` = 5) | 0.101 (`N` = 5) | 0.137 (`N` = 5) |

For the same `N` the longer interval gives the smaller error (the short iron at 0.5 m). But the longer interval puts fewer images of a fast ball into the common view. The first-order model does not include the common view. Thus the Monte Carlo of the study decides (study section 7.4, 10 000 trials, the worst of the two shot classes, with and without a covered first image, with the aim and the level of the session calibration, 0.1 degrees each, `σ_c` = 0.25 px, table `pattern_worst`). The 95th percentile of the absolute error:

| Pattern | Distance | Ball speed (target 1 %) | VLA (target 0.5 degrees) | HLA (target 0.5 degrees) |
| --- | --- | --- | --- | --- |
| 8 flashes (2 + 6), 1750 µs | 0.5 m | 0.17 % | 0.21 degrees | 0.38 degrees |
| 8 flashes (2 + 6), 1750 µs | 0.6 m | 0.14 % | 0.21 degrees | 0.34 degrees |
| 8 flashes (2 + 6), 1750 µs | 0.7 m | 0.14 % | 0.21 degrees | 0.36 degrees |
| 7 flashes (2 + 5), 2000 µs | 0.5 m | 0.19 % | 0.21 degrees | 0.41 degrees |
| 7 flashes (2 + 5), 2000 µs | 0.6 m | 0.19 % | 0.21 degrees | 0.44 degrees |
| 7 flashes (2 + 5), 2000 µs | 0.7 m | 0.15 % | 0.21 degrees | 0.42 degrees |

The two patterns pass all three targets at all distances from 0.5 m to 0.7 m. Section 5.1 gives the margins and the open choice. These values have no bias term (section 9.12) and assume an exact camera calibration (section 8.3, results).

### 9.12 Bias term

The design value `σ_c` (section 7.3, assumption A1) is a random error: independent for each image and each camera. The fit decreases it with more images. A part of the centre error is not random: the strobe lights the ball from one side, and an edge fit puts the circle inside the true outline on the dark side. Then the centre moves toward the strobe. This bias has the same direction for all the images of one camera in one shot.

The error of the centre of image `i` in camera `c`:

    e_ci = β_c + ε_ci

`ε_ci` is the random part (standard deviation `σ_c`). `β_c` is the bias term of camera `c`: toward the strobe, thus +x in camera A and −x in camera B for a strobe between the two cameras, with a small part in `y`. The radius has a bias `β_r` too (the circle is too small).

Effects:

- The fit does not decrease `β_c`: more images or a longer interval do not change it.
- Two biases in opposite directions in the two cameras change the disparity. Thus they change the depth by a factor, as a scale error (section 9.6). The ball speed then has a bias. A bias of 1 px in one camera has the effect of an error of 1 px of the principal point `cx` of that camera: 0.13 % to 0.15 % of the ball speed at 0.5 m and 0.19 % to 0.21 % at 0.7 m for the study arrangement (section 8.3, results, the calibration table).
- The VLA and the HLA change much less (study section 9.1, table `rendered_e2e`).
- The reported uncertainty (`σ_fit`, section 8.4) does not include the bias term. The benchmark requirement of section 7.3 (the mean of the normalised error from −0.2 to +0.2) finds a bias of the detector on synthetic sets.

Measured values:

| Centre estimator | Images | Bias of the centre toward the strobe | Effect on the ball speed | Source |
| --- | --- | --- | --- | --- |
| Reference estimator of the study (an edge fit, no shading model) | Study images, 0.5 m to 0.7 m | 0.64 px to 1.39 px in `x`; the radius 0.73 px to 1.23 px too small | Mean −0.32 % to −0.44 % | Study 9.1, tables `rendered_summary` and `rendered_e2e` |
| The same, the selected pattern and the alternative | Study images, 0.5 m to 0.7 m | 0.76 px to 1.38 px | Mean −0.325 % to −0.466 % | Study 9.4, table `pattern_rendered_centres` |
| Detector 1.2.0 without step 6a (the circle of step 5) | `flopshot.synth` frames, 6 shots | RMS 1.18 px (0.5 m), 0.59 px (0.7 m), bias and spread together | Not measured | Section 7.3.1 |
| Detector 1.2.0 with the shading refinement (step 6a) | `flopshot.synth` frames | RMS 0.073 px (0.5 m) and 0.030 px (0.7 m) for the study profile of that time (7 flashes), bias and spread together. Step 6a has no motion blur in its model: approximately 0.07 px of bias remain at 0.5 m (section 7.3 step 6a). | Not measured with these frames. On the study images (issue #188): the largest mean centre error of one camera 0.024 px, the mean speed error +0.001 % to +0.010 % (section 9.13) | Section 7.3, `tests/test_analysis_detect_synth.py` |

**The direction of the bias depends on the strobe position.** The study has the strobe between the cameras, 0.05 m above the centre of the baseline (study assumption S9, requirement E6). The camera bar of pull request #183 (camera bar revision 2 with the board on tower revision 1) put the strobe approximately 100 mm below the baseline. Camera bar revision 3 (issue #282) puts the centre of the emitters level with the baseline, 8.2 mm behind the optical centres; the camera geometry study did not calculate this position. With the strobe below the baseline (camera bar revision 2), the light comes from below the cameras, and the direction of the bias of an edge fit changes (toward the strobe, thus more in `y`). With the strobe 0.10 m below the centre of the baseline, the reference estimator has a bias of +0.15 px to +0.84 px in `y` (down in the image) and still 0.49 px to 1.49 px in `x`; the first detector has a bias of 0.016 px or less (study section 19, table `detector_centres`, issue #188). With the strobe 0.10 m beside camera A the study found a smaller speed bias but an HLA bias of −0.138 to −0.206 degrees for the short iron (study section 9.1, table `rendered_e2e`, strobe `side`). The tables of study section 19 have the strobe below the baseline (the cameras of the study, not the measured lenses). Open item 13 of section 14.

Thus the shading refinement removes most of the bias on synthetic frames. Its model is the light model of the renderer. A light that is different by a small amount gives 0.1 px to 0.5 px of error that the fit ratio does not show (section 7.3.1, open item 6 of section 14). The bias on real frames is not known. Section 9.13 gives the acceptance condition. A correction of a known bias (a value for each camera and distance) is an option if the condition is not met; it is not designed.

### 9.13 Acceptance conditions for the detector and the fixture solver

The camera geometry study found the largest risks of the analysis with a reference estimator: the bias of section 9.12, a fixture ball error that does not meet requirement FX-1, and a ball at rest at 0.5 m that it does not find (study sections 9.1, 9.3 and 9.5). The first detector (task V4-T1, issue #83, `flopshot.analysis.detect`) exists. The fixture solver (task V3-T4, issue #78) does not exist. These conditions apply to the two, on the same synthetic images.

**The images.** The rendered images of the camera geometry study: the command `python -m flopshot.synth.study` with its fixed seeds (study section 18), the decided arrangement (`b250-toed`), the strobe between the cameras, the lens blur and the noise. The steps `step_pattern_rendered` (moving ball images, 16 shots for each distance and shot class, the selected pattern and the alternative), `step_fixture` (the rendered fixture balls, 3 placements at each distance, 1 and 8 frames) and `step_rest` (the ball at rest with the tee and the mat, 4 frames for each case). The study measures them with its reference estimator (`flopshot.synth.study.estimator`). For the conditions, the detector (and the outline fit of the fixture solver) replaces the reference estimator, with the same images and the same comparison. The option `--detector` of the study command does this (issue #188, [camera geometry study](camera-geometry-study.md), section 19), for two strobe positions: the strobe of the study and the strobe of the enclosure (0.10 m below the centre of the baseline). Also: the benchmark check of section 7.3 on the sets of the profiles `study` and `study-7` ([vision plan](vision-plan.md), section 4.8).

| No. | Condition (first values) | Images | Limit | Measured now | For |
| --- | --- | --- | --- | --- | --- |
| AC1 | Spread of the centre of a moving ball image: the standard deviation about the mean, `x` and `y`, at each distance | `step_pattern_rendered` (table `pattern_rendered_centres`) | The largest `σ_c` at which the pattern passes all targets at all five distances, 0.50 m to 0.70 m (the worst distance decides; a grid of 0.05 px): 0.35 px with 8 flashes, 0.25 px with 7 flashes (table `pattern_candidates`, column `sigma_c_max_px`). The same limit applies at each distance. For comparison, at 0.5 m and 0.7 m only: 0.35 px and 0.30 px (table `required_sigma_c`) | Reference estimator (column `spread_px`) at 0.5 / 0.6 / 0.7 m: 0.321 / 0.211 / 0.252 px (8 flashes: pass), 0.256 / 0.212 / 0.214 px (7 flashes: fail at 0.5 m against 0.25 px). **Detector 1.2.0 on the study images (issue #188): 0.013 / 0.010 / 0.009 px (both patterns, strobe of the study), 0.008 to 0.009 / 0.007 / 0.007 px (strobe of the enclosure): pass** for the two patterns at the three distances; 1832 of 1832 images found (tables `detector_centres`, `detector_conditions`). | Detector (#83) |
| AC2 | Bias of the centre toward the strobe (section 9.12): the mean error of `x` in each camera, at each distance. And the mean error of the ball speed, end to end. | `step_pattern_rendered` (tables `pattern_rendered_centres`, `pattern_rendered_e2e`) | 0.1 px or less in each camera; the mean speed error 0.1 % or less (one tenth of the target of Vision 4). First values. | Reference estimator: 0.76 px to 1.38 px (columns `bias_x_a_px`, `bias_x_b_px`), −0.325 % to −0.466 % (column `speed_mean_pct`): fail. **Detector 1.2.0 on the study images (issue #188): the largest mean error of `x` or `y` of one camera 0.024 px (strobe of the study) and 0.016 px (strobe of the enclosure); the mean speed error +0.001 % to +0.010 %: pass** for the two patterns at the three distances (tables `detector_centres`, `detector_e2e`). | Detector (#83) |
| AC3 | Requirement FX-1: the total error of the centre of a fixture ball (bias and spread, after the correction of the sphere image, without the sector of the seat) | `step_fixture` (table `fixture_rendered`, the column `rms_total_px`) | 0.239 px at 0.7 m ([calibration fixture specification](calibration-fixture-spec.md), section 5.4); at 0.5 m the same method gives 0.321 px | Reference estimator: 0.546 px at 0.7 m (fail). **Detector 1.2.0 on the study images (issue #188), 8 frames, 0.5 / 0.6 / 0.7 m: 0.072 / 0.095 / 0.117 px (strobe of the study), 0.189 / 0.208 / 0.216 px (strobe of the enclosure): pass**. The table `detector_fixture` compares each distance with FX-1 of that distance (the method of the fixture specification): 0.321 px at 0.5 m, 0.273 px at 0.6 m, 0.239 px at 0.7 m. The column `fx1_px` of the study table `fixture_rendered` gives 0.239 px at each distance. Against 0.239 px at each distance the result is also a pass (largest value 0.216 px). Which limit applies at 0.5 m and 0.6 m is a decision for the owner. The fixture frames do not depend on the flash pattern. The detector has no rule for the seat; the outline fit of the fixture solver is not measured (table `detector_fixture`) | Detector (#83) and the outline fit of the fixture solver (#78) |
| AC4 | The errors of the aim, of the level and of the scale that the centre errors of AC3 give through the linear fit of the fixture solver (errors, not uncertainties) | `step_fixture` (table `fixture_rendered`) | Column `aim_err_deg`: 0.1 degrees or less. Column `level_err_deg`: 0.1 degrees or less. Column `scale_err_pct`: 0.3 % or less in size. These are the limits of the calibration fixture specification, section 14.3 (there for the uncertainty of the aim and of the level, and for 3 × the uncertainty of the scale), used here as limits of the error: first values. Also the first targets of Vision 3 (issue #78): aim and level errors less than 0.2 degrees, a distance error less than 5 mm, a scale error of 0.5 % found | Reference estimator, all rows (1 and 8 frames, 0.5 m to 0.7 m): aim 0.184 to 0.307 degrees, level 0.189 to 0.308 degrees, scale −0.325 % to −0.412 %: fail for each column | Fixture solver (#78) |
| AC5 | The ball at rest is found in the two cameras, and its centre error | `step_rest` (table `rest_centre`): 0.5 m, 0.6 m and 0.7 m, 2 flashes before the impact (and 1 flash, `1 + 7`), 4 frames for each case | Found in 4 of 4 frames in each camera at each distance; the RMS centre error 0.239 px or less. First values of this revision (the value of FX-1 for the decided arrangement). The test of task V4-T1 uses 0.19 px for the ball at rest (`FX1_LIMIT_PX`, `tests/test_analysis_detect_synth.py`, line 69). | Reference estimator: no circle at 0.5 m (column `found` 0); at 0.6 m and 0.7 m found, but the centre errors (columns `dx_px`, `dy_px`) are up to 1.28 px with 2 flashes before the impact and up to 8.77 px with 1 flash (with and without the sector of the tee): fail at the three distances. **Detector 1.2.0 on the study images (issue #188), 2 flashes before the impact, both patterns: found in 4 of 4 frames in each camera at 0.5 m, 0.6 m and 0.7 m; the largest RMS centre error of one camera 0.118 px (0.5 m, saturated ball), 0.026 px or less at 0.6 m and 0.7 m (strobe of the study), 0.048 px or less (strobe of the enclosure): pass** (table `detector_rest`). The case `1 + 7` is not measured with the detector. | Detector (#83) |
| AC6 | The uncertainty that the detector reports: the error divided by `centre_sigma_px` (for `x` and `y`) and by `r_sigma_px` (for `r`), without the floor `centre_sigma_floor_px` | The sets of the profiles `study` and `study-7`, the benchmark (section 12.5) | A standard deviation of 0.8 to 1.25 and a mean of −0.2 to +0.2 (the numbers of the benchmark requirement of section 7.3). With the floor of 0.25 px this condition cannot pass on synthetic frames: the floor is larger than the error of the detector (section 8.3, results). The benchmark check of section 7.3 with the floor stays for real frames. | Not met: on moving images of the profile `default` at 0.5 m and 0.7 m the mean of `x` and `r` is +0.2 to +0.5 and the standard deviations are 0.3 to 0.5; each error is within 3 uncertainties (`tests/test_analysis_detect_synth.py`, `test_the_reported_uncertainty_of_a_refined_circle_agrees_with_the_error`, a decision for the owner of section 7.3) | Detector (#83), benchmark |

- The limits of AC1 and AC3 come from committed calculations (the tables of the study). The limits of AC2 (0.1 px, 0.1 %), of AC4 (the limits of section 14.3 used for the error) and of AC5 (4 of 4 frames, 0.239 px) are first values: a decision for the owner.
- The conditions use synthetic images. They do not show the error on real frames (section 7.3.1). Vision 12 measures the real error.
- AC1 depends on the open choice of section 5.1.
- A condition that fails does not stop the work. It goes to the benchmark report with its numbers, and the owner decides.
- **Measured on 12 December 2026 (issue #188).** Detector 1.2.0 passes AC1, AC2, AC3 and AC5 for the two patterns at 0.5 m, 0.6 m and 0.7 m, with the strobe of the study and with the strobe of the enclosure ([camera geometry study](camera-geometry-study.md), section 19). The margin is large except AC3 with the strobe of the enclosure: 0.216 px against 0.239 px at 0.7 m (a bias of −0.23 px in `y`). These images have the light model of step 6a; the result on real frames is not known (section 7.3.1). The cameras are those of the study (no lens distortion), not the measured lenses. The detector gets the exact lens from the synthetic provider: the margins do not include an error of the lens calibration (section 7.3 step 6a uses the lens). The frames of the moving ball have only the flashes after the launch (no ball at rest, no tee, no club, as the study step), and the fixture result of AC3 uses the mean of 8 frames (1 frame gives nearly the same values).

## 10. Quality flags and confidence

The vision design owns these rules. Section 12 of the shot record format gives their encoding in `analysis.json`.

### 10.1 Flags

The nine flags of the start list of the interface note, four flags that this document adds (`no_camera_calibration`, `fit_rejected`, `radar_disagrees` and `level_not_confirmed`), and five flags that task V4-T5 adds from the causes of tasks V4-T4 and V6-T2 (`radius_contradiction`, `launch_outside_window`, `mic_disagrees`, `calibration_scale_not_known` and `club_not_found`; the last five rows of the table). A flag is for the full result. All thresholds and factors are first values.

"Best status" is the best status that the value can get when the flag is set. "Factor" is the factor of the confidence (section 10.4). BS = `ball_speed_mps`, VLA = `vla_deg`, HLA = `hla_deg`, CS = `club_speed_mps`, SR = `spin_rate_rpm`, SA = `spin_axis_deg`. The `keys` of a flag in the file are the keys of these two columns that apply to the result (task V4-T5): for example `one_camera` has only CS when only the club points come from one camera, and `radar_disagrees` has only the key that disagrees.

Implementation (task V4-T5): `quality.flags_of` gives the flags that apply (`FlagResult`: the flag of the file, and the best status and the factor of each key), in the sequence of this table. `quality.with_flags` applies them after `with_spin` and `with_club` (section 10.3 rules 1 and 3: a status can only go down; section 10.4: the confidence is `c_u` times the factors) and sets `Quality.examined` to the names of this table (`quality.FLAG_NAMES`). The thresholds are in `AnalysisSettings` (version 0.7.0): `flag_positions_min` (3), `club_overlap_margin_px` (2), `club_overlap_fraction` (0.2), `saturated_fraction_max` (0.1).

| Flag | Rule: the flag is set when | Best status | Factor | `value` in the file |
| --- | --- | --- | --- | --- |
| `ball_not_found` | No camera has 2 or more moving ball images after the associate step (section 8.2). This includes a frame without a flash and a shot with images that overlap. | BS, VLA, HLA, SR, SA: `none`. CS: `estimated`. | - | The largest number of moving ball images in one camera |
| `one_camera` | The positions of the fit use the radius method (section 8.3): fewer than 2 flashes have a stereo pair. Also (task V4-T5) the club points use one camera (the method `"ball_depth"`, section 8.6). | BS, VLA, HLA: `estimated` (the radius method; owner decision of 12 December 2026, section 10.3). CS: `estimated` (the method `"ball_depth"`; a stereo club speed is not limited by the ball positions). | BS, VLA: 0.8 (the radius method) | The camera of the positions (`"a"` or `"b"`), else the camera of the club points |
| `no_camera_calibration` | The analysis has no camera calibration, or its image size is not the size of the frames. The analysis uses the default lens of section 11.4 (the measured lens of one unit, not the lens of this unit). `one_camera` is also set. | BS, VLA, HLA, CS: `estimated` | BS, VLA, HLA, CS: 0.5 | `null` |
| `few_ball_images` | The fit uses fewer than 3 positions, or the associate step set `ambiguous`. | No limit: the uncertainty decides. If `ambiguous`: BS, VLA, HLA: `estimated`, except when the values do not depend on the flash numbers (`count_independent`, section 8.8, issue #231): then no limit of BS, VLA and HLA (the launch time stays `estimated`). | BS, VLA, HLA, SR, SA: 0.9 | The number of positions |
| `club_overlap` | For a flash after `launch_us`, the club covers a part of the ball image in one camera or more: the box of a club observation (made larger by 2 px) covers more than 20 % (first value) of the area of the projected circle of the fitted ball position. The club head never covers the full ball image (section 5, fact 2). The benchmark compares the flag with `ball_covered` of the object `club` of `truth.json` ([shot record format](shot-record-format.md), section 13.4). Task V4-T5: the club observations of `club_confidence_min` or more of the frame of the flash count (as in the club step); the ball position at the flash time is the straight path of the fit; without `launch_us` the flashes at `t0_us` or later count; only a camera with a lens and a pose (`position.camera_lenses`; without stereo only camera A). The area is the share of a grid of 24 × 24 points in the circle. Only with a fit that is `"ok"`. | No limit | BS, VLA, HLA, SR, SA, CS: 0.9 | The number of flashes with a cover |
| `saturated` | A moving ball image that the fit uses has a `saturated_fraction` of more than 0.1. The ball at rest does not count. | SR, SA: `estimated` | BS, VLA, HLA: 0.9 | The largest `saturated_fraction` |
| `fit_rejected` | The fit gives a speed or a direction that is not possible, or `chi2_per_dof` stays more than 9 (section 8.4). | BS, VLA, HLA, SR, SA: `none` | - | `chi2_per_dof`, or `null` |
| `no_session_calibration` | No session calibration applies to the record (section 11.1). The reference step uses the nominal orientation. | VLA, SA: `estimated`. HLA: `estimated`, or `none` while the aim of the nominal orientation is not known (section 8.5) | VLA, HLA, SA: 0.5 | `null` |
| `unit_moved` | The movement status of the record is `"moved"` (section 6.7). | VLA, HLA, SA: `estimated` | VLA, HLA, SA: 0.5 | `null` |
| `movement_not_known` | A session calibration applies, and the movement status of the record is `"not_known"` or `"not_run"` (or the input has no movement status: then the `value` is `null`). The owner accepts this risk (vision plan, section 7). | No limit | VLA, HLA, SA: 0.95 | The movement status |
| `calibration_scale_warning` | The `reasons` of the session calibration that applies contain `scale_corrected`, `scale_check_weak` or `fixture_not_measured` (section 6.6). | BS, CS: `estimated` | BS, CS: 0.7 | The first of these reasons |
| `radar_disagrees` | The radar has a value, and `radar_ball_difference` or `radar_club_difference` (section 8.6) is more than 5 % and more than 3 times the combined uncertainty. | The value that disagrees (BS or CS): `estimated` | That value: 0.7 | The larger difference (a ratio, with its sign) |
| `level_not_confirmed` | A session calibration applies, and its `level_reference` is not `"spirit_level_adjusted"` (it is `"mat"` or `null`). A warning only (owner decision). | No limit: the value stays `measured` | VLA, HLA, SA: 0.95 | `level_reference` |
| `radius_contradiction` | New (task V4-T5; the check of the ball radius against the distance). A position of the fit, or the ball at rest, has `radius_contradiction` (section 8.3: the radius of the image contradicts the stereo depth; `FitChecks.radius_contradictions`, `rest_radius_contradiction`). A wrong stereo pair can pass the reprojection gate (section 8.3, the probes of the review of task V4-T3). Only with a fit that is `"ok"`. | BS, VLA, HLA: `estimated` | BS, VLA, HLA: 0.5 | The number of positions with the contradiction, plus 1 for the ball at rest |
| `launch_outside_window` | New (task V4-T5). `FitChecks.launch_outside_window` (section 8.4): a flash number is possibly wrong. Only with a fit that is `"ok"`. | BS: `estimated` | BS: 0.5 | `launch_window_z` |
| `mic_disagrees` | New (task V4-T5). `FitChecks.mic_contradiction` (section 8.4): the launch time disagrees with the microphone. Only with a fit that is `"ok"`. | BS: `estimated` | BS: 0.5 | `mic_launch_z` |
| `calibration_scale_not_known` | New (task V4-T5). The fit has no scale uncertainty of the calibration (`BallFit.scale_sigma_ratio` is `None`: no session calibration, or the radius method; section 8.4 step 8), or the club speed has none (the club points are not stereo, or no session calibration applies). | BS (a fit that is `"ok"`), CS (a club value): `estimated` | The same keys: 0.8 | `null` |
| `club_not_found` | New (task V4-T5; it replaces the names `few_club_images` and `club_<reason>` of task V6-T2 in the file). The frame has a club observation, and the club step gives no club speed (section 8.6, cases that fail). | CS: `none` | - | `ClubResult.reason`, for example `"few_club_images"` |

A flag is set only when its rule applies. A record can have many flags. A spin from the model (section 8.7.2) has the method `model` and no flag: the method tells it. A measured spin (section 8.7.1, method `pattern`) gets the flags of this table as each other value (for example `saturated`, `no_session_calibration` and `unit_moved` for SA); a measured spin with no flag that limits it is `measured`.

The checks of issue #87 and their flags (task V4-T5): the number of ball images: `ball_not_found` and `few_ball_images`; the error of the fit: `fit_rejected` (`chi2_per_dof`) and the uncertainty of each value (section 10.3, `c_u` of section 10.4); the agreement of the two cameras: the reprojection gate of the position step (section 8.3, a stereo position that fails it is not used; with fewer than 2 stereo positions `one_camera`) and the epipolar check and the movement check of the associate step (section 8.2, else `ambiguous`: `few_ball_images`); the ball radius against the distance: `radius_contradiction`.

The causes of tasks V4-T4 and V6-T2 (`Quality.causes`, section 8.8) stay in the memory. Each cause has a flag of the same name, except the causes of a failed club step (`few_club_images`, `club_<reason>`), whose flag is `club_not_found`. The flags give the same best status as the causes, thus the file tells each limit of a status.

The club speed (task V6-T2; before the flags of task V4-T5). `quality.with_club` gives these `StatusCause` entries with the key CS (section 8.8). They use the names of the flags above, with a rule for the club step: `one_camera` (the method `"ball_depth"`, CS `estimated`), `no_camera_calibration` (the nominal lens, CS `estimated`), `calibration_scale_not_known` (the calibration does not give `scale_error_ratio_sigma`, CS `estimated`; as for BS), `radar_disagrees` (the rule of the table with `radar_club_difference` and the radar club uncertainty, CS `estimated`). A failure of the club step gives CS `none` with a cause only if the frame has a club observation (section 8.6, cases that fail): `few_club_images` (fewer than 2 club images before the impact in each camera), else `club_<reason>` with the reason of `ClubResult` (`club_ambiguous`, `club_epipolar`, `club_no_lens`, `club_non_finite` and the others). **These names are new names for the owner to accept: no flag of the table has them.** (Task V4-T5 gives them the flag `club_not_found`.) The row `ball_not_found` gives CS `estimated`: the club step does not use that rule, because it needs the ball at rest, not the moving ball images (section 8.6, step 1); the flag applies it. The limits of section 10.2 do not change.

### 10.2 Limits of the uncertainty

Each value has two limits of the standard uncertainty (first values). The targets of Vision 4, 6 and 8 are for 95 of 100 shots, thus approximately 2 standard deviations. The "measured" limit is half the target.

| Key | Measured limit `σ_m` | Estimated limit `σ_e` |
| --- | --- | --- |
| `ball_speed_mps` | 0.5 % of the value | 3 % |
| `vla_deg` | 0.25° | 5° |
| `hla_deg` | 0.25° | 5° |
| `club_speed_mps` | 1.5 % | 6 % |
| `spin_rate_rpm` | 5 % | 50 % (a spin from the model has a large uncertainty) |
| `spin_axis_deg` | 1.5° | 10° |

The estimated limits of the angles (5 degrees) let a shot without a session calibration give an `estimated` VLA from the nominal orientation (3 degrees, section 8.5). Its HLA has the status `none`: the aim of the nominal orientation is not known (section 8.5, review of task V4-T4).

### 10.3 Status of each value

For each key, in this sequence:

1. If the step gave no value, or a flag gives the best status `none`: `none`.
2. If the uncertainty is more than `σ_e`: `none`. A value with a very large uncertainty is not given, because an output can send an `estimated` value as it is.
3. If a flag gives the best status `estimated`, or the method is not a measurement (`radius` for the HLA, `model`, the nominal orientation), or the uncertainty is more than `σ_m`: `estimated`.
4. Else: `measured`.

The confidence does not change the status. The analysis gives the status of each value. Thus an output can decide what it sends for each status.

**A result from one camera only (owner decision, 12 December 2026, issue #87).** When the flag `one_camera` applies to the ball (the method `radius`), an output sends the shot with the ball speed, the VLA and the HLA, with the status `estimated`. With the flag `one_camera` for the ball (the method `radius`), the ball speed, the VLA and the HLA are never above `estimated` (the best status of `one_camera`, section 10.1; the quality step applies it, also when the uncertainty is below the measured limit). The weak HLA is sent: the output does not replace it with 0, and it does not drop the shot. A value with the status `none` is not sent (for example the HLA without a session calibration, section 11.3). What the output code does today (12 December 2026): the live output sends a one-camera result with the ball speed, the VLA and the HLA with the status `estimated` when its setting `allow_estimated` is on, and this is the default (`output/integration.py`, `ui/opengolfsim_settings.py`, `output/shotvalues.py`). With `allow_estimated` off, the live output refuses the shot. The command `flopshot-opengolfsim-send` refuses it by default (it sends it only with `--allow-estimated`). The follow-up of the OpenGolfSim output ([OpenGolfSim shot output](opengolfsim-output.md)) is the difference between this and the owner decision: a one-camera result is sent also when estimated values are otherwise not sent (the owner decides if this applies with `allow_estimated` off and in `flopshot-opengolfsim-send`). This document gives no other rule for what an output sends.

### 10.4 Confidence of each value

The confidence is a number from 0 to 1. It lets the user interface and the review queue sort the shots. It does not change the status.

    confidence = c_u × (product of the factors of the flags that are set)

    c_u = 1                                        if σ ≤ σ_m
    c_u = 1 − 0.5 × (σ − σ_m) / (σ_e − σ_m)          if σ_m < σ ≤ σ_e

A value with the status `none` has no confidence: `null` in the file.

**Good confidence** (task V4-T5, first value): a confidence of 0.8 or more (`quality.GOOD_CONFIDENCE`). The condition of issue #87: on the sets of difficult images (`difficult-glare`, `difficult-round`, `difficult-out`, `club-cover`, `two-images`), no value with a good confidence has an error of more than 3 times its target (`flopshot.benchmark.targets`). The test `tests/test_analysis_quality_difficult.py` compares with the truth (the analysis does not read it); by default it runs on the size `ci`, profile `study`, 0.5 m and 0.7 m, and the environment gives a larger size. **The condition is shown only for `difficult-glare`, `difficult-round` and `difficult-out`**: the test asserts a smallest number of good values for each of these three sets. It is **not shown for `club-cover` and `two-images`**, on `ci` and on `full`: the detector of the base (pull request #207) finds few or no fits on these sets (open item 18), thus they give almost no values and almost no good values (the counts are below). A spin rate from the model never has a good confidence: its uncertainty (approximately 30 %, section 8.7.2) gives `c_u` ≤ 0.72. Measured results: see the end of this section.

Example (section 9.8): the HLA has `σ` = 0.245°, thus `c_u` = 1. The flags `movement_not_known` and `level_not_confirmed` give 1 × 0.95 × 0.95 = 0.90. Second example: an HLA with `σ` = 0.62° gives `c_u` = 1 − 0.5 × (0.62 − 0.25) / (5 − 0.25) = 0.96. Status `estimated`.

Measured (task V4-T5, 12 December 2026, detector of the base of pull request #207, synthetic calibration; an error is counted in targets: the error divided by the target of `flopshot.benchmark.targets`):

| Size | Sets, profile, distances, shots | Records | Values (not `none`, with a truth) | Good confidence | Values with a good confidence and more than 3 targets |
| --- | --- | --- | --- | --- | --- |
| `ci` | the 5 sets, `study` and `study-7`, 0.5 m, 0.6 m, 0.7 m, the count of `ci` (1 shot, 2 for `club-cover`) | 36 | 75 | 41 | 0 (without the flags: 1, an HLA of −5.4 targets with `c_u` 0.91: `ci`, `study`, `difficult-glare`, 0.6 m, record 1) |
| `full` | `difficult-glare`, `difficult-round`, `difficult-out`, `study`, 0.5 m, 0.6 m, 0.7 m, 3 shots | 27 | 108 | 73 | 0; the largest error of a good value: BS 0.10, VLA 0.02, HLA 0.14 targets |
| `full` | `club-cover`, `two-images`, `study`, 0.5 m and 0.7 m, 3 shots | 12 | 0 | 0 | 0 (no fit: open item 18) |
| `full` | `club-cover`, `two-images`, `study-7`, 0.7 m, 5 shots | 10 | 17 | 5 | 0; the largest error of a good value: BS 1.74 targets (estimated, confidence 0.86) |

The values and the good values of `club-cover` and `two-images` (the condition is not shown for these two sets):

| Run | `club-cover`: values / good | `two-images`: values / good |
| --- | --- | --- |
| `ci`, `study`, 0.5 m and 0.7 m (the case of the test suite; the three other sets: 8 / 6 each) | 0 / 0 | 1 / 0 |
| `ci`, `study` and `study-7`, 0.5 m, 0.6 m, 0.7 m | 1 / 0 | 2 / 0 |
| `ci`, the same with 4 records for each case (measured by the reviewer of task V4-T5) | 17 / 0 | 17 / 4 |
| `full`, `study`, 0.5 m and 0.7 m, 3 shots | 0 / 0 | 0 / 0 |
| `full`, `study-7`, 0.7 m, 5 shots | 12 / 3 | 5 / 2 |

The shot of the `ci` row "without the flags" (`study`, `difficult-glare`, 0.6 m, record 1: HLA −5.43 targets, `c_u` 0.911, already `estimated`) gets the confidence 0.37 from the flags together: 0.911 × 0.9 (`few_ball_images`) × 0.95 (`movement_not_known`) × 0.95 (`level_not_confirmed`) × 0.5 (`radius_contradiction`). Without `radius_contradiction` it is 0.74, also below 0.8. With 4 records for each case the reviewer found a second such shot (`difficult-round`, `study`, 0.6 m, record 2: HLA +3.16 targets, `c_u` 0.946, confidence 0.38 with the flags).

A spin rate from the model has more than 3 targets (30 %) in 27 of 48 values of these runs; its confidence is 0.72 or less. The full size was limited to these cases by the time of the render (about 4 minutes for each session of 3 shots of `club-cover` on the development PC with other work running).

## 11. Use of the calibration

### 11.1 Which calibration applies

- **Camera calibration.** The calibration with the `calibration_id` that the session and the record give (task V3-T2). The analysis uses the lens data of each camera (section 8.3) and the position of camera B (`R_unit_cam_b`, `t_unit_cam_b`). With a session calibration, the analysis uses `t_unit_cam_b` of the session calibration (section 6.6).
- **Session calibration.** The newest session calibration of the session with `created_utc` before the record. A session calibration after the record does not apply to it in the first version (owner decision).
  - If that session calibration has the status `"fail"`, no session calibration applies to the record. The analysis does not use an older one, because the unit can have moved.
  - If it used a different `calibration_id` than the record, no session calibration applies. The analysis writes a warning in the log.
- **Movement status.** The value of the record (section 6.7), relative to the session calibration that applies.

The analysis result records `calibration_id`, `session_calibration_id`, `level_reference` and `pointing_sigma_deg` (section 8.9).

### 11.2 What the analysis uses from the session calibration

| Value | Use |
| --- | --- |
| Aim and level (`R_unit_fixture`) | The reference step (section 8.5) and the spin axis (section 8.7) |
| Level (column 3) | The direction of gravity in the fit (section 8.4) |
| `t_unit_fixture` | The ball at rest in the fixture frame (section 8.3) |
| `t_unit_cam_b` | The position of camera B for the stereo positions (section 8.3) |
| Distance (`distance_m`) | The range of the ball radius for the detector: `ball_r_min_px` = 0.75 × `f` × `R` / `distance_m` and `ball_r_max_px` = 1.3 × `f` × `R` / `distance_m` (first values). The ball moves toward or away from the unit during the shot, and the ball at rest can be larger (blooming). Example at 0.6 m: 36 px to 62 px. |
| `aim_sigma_deg`, `level_sigma_deg` | The uncertainty of the angles (section 8.5) |
| `pointing_sigma_deg`, `level_reference` | Copies in the analysis result. `level_reference` gives the flag `level_not_confirmed`. |
| `status`, `reasons` | The selection (section 11.1) and the flag `calibration_scale_warning` |

The ball speed, the club speed and the spin rate do not use the aim and the level.

### 11.3 Session without a session calibration

A session can have no session calibration, for example an early test session. The aim cannot be calculated later (vision plan, section 7). The analysis then:

- Uses the nominal orientation of section 8.5 (the designed mounting of the unit from the pose of camera B; without a camera calibration the `R_unit_fixture` of [the coordinate frames document](vision-frames.md), section 12), with an uncertainty of 3 degrees for the level. The aim is not known (review of task V4-T4): the HLA has the status `none`.
- Fits without gravity (section 8.4).
- Uses the radius range of the full permitted distance (0.5 m to 0.7 m): `ball_r_min_px` = 0.75 × `f` × `R` / 0.7 m, `ball_r_max_px` = 1.3 × `f` × `R` / 0.5 m. `f` is `fx_px` of the camera calibration, else of the default lens of section 11.4 for the frame size. With 1333.3 px (the nominal lens): 0.75 × 41 px = 30 px to 1.3 × 57 px = 74 px. Without a camera calibration, 1280 × 800 (the default lens, 1372.5 px for camera A and 1371.6 px for camera B): 0.75 × 42 px = 31 px to 1.3 × 59 px = 76 px.
- Sets the flag `no_session_calibration`. VLA and SA get the best status `estimated`, the HLA `none`.
- Calculates the ball speed, the club speed and the spin rate as usual. Without the scale uncertainty of the session calibration the ball speed gets the best status `estimated` (section 8.4, step 8).

### 11.4 Session without a camera calibration

The analysis uses the default lens of each camera, and the radius method of one camera (camera A). It sets `no_camera_calibration` and `one_camera`. All ball values get the best status `estimated`, and `calibration_id` is `null`. Without a session calibration the horizontal launch angle has no value (section 11.3). With a session calibration the horizontal launch angle has a value with the status `estimated` (one camera, the default lens). The same applies to a camera calibration whose image size is not the size of the frames, and to the input problem `camera_calibration_not_valid` (section 12.2).

**The default lens** (issue #230, decision of the owner of 13 December 2026). `flopshot.analysis.default_lens.default_camera_model` is the one place that gives it. The associate step, the position step (thus also the club step) and the detect step of the pipeline take it from there.

- The values are the MEASURED lens of ONE unit, the unit of the owner: the stereo calibration of 12 December 2026 with the 850 nm filters (issue #219, comment "The full values of the stereo calibration with the 850 nm filters, 12 December 2026"). They are first values of a rough tool (`software/tools/bench/lens_calibrate.py`), from one set of 20 image pairs. Camera A: `fx_px` 1372.53, `fy_px` 1372.70, `cx_px` 703.03, `cy_px` 351.22, `k1` -0.3750, `k2` 0.1764. Camera B: 1371.58, 1372.59, 689.42, 372.88, -0.3764, 0.1841. The module has all the digits. `flopshot.synth.measured` has the same values for the synthetic images of the measured unit, and a test makes sure that the two copies are equal.
- Analysis version 0.7.1 has this change. A result of an older version without a camera calibration used the nominal lens. Thus `flopshot-analyse` gives such a record a new result without `--force` (section 12.4, the rule for a newer analysis).
- Lens only. Each camera has its own values. The measured position of camera B is not used: the result is a one-camera result, as before.
- Camera A is the camera with the USB serial SN0001 in the measurement. The values are for the upright image (the frames turned 180 degrees in the capture layer), 1280 × 800. The analysis does not examine which device made the frames of camera A, and not their rotation.
- A frame of another size gets the same view: the image coordinates scale about the outer edge of the image (`x' = k (x + 0.5) - 0.5`, `k` = width / 1280 for x and height / 800 for y), the focal lengths scale with `k`, and the distortion coefficients do not change (the rule of `flopshot.synth.camera.scaled_lens`).
- Why not the nominal lens of section 6.5: the real lenses have a large distortion (73 to 138 pixels at the corners of the image) and a focal length of approximately 1372 pixels. With the nominal lens, the ball speed of synthetic shots of the measured unit without a camera calibration was 12 % to 19 % too high, or had no value. With the default lens the error of the same shots is less than 0.1 % (0.5 m to 0.7 m, 8 flashes).
- The limits. Another unit has another lens sample and another focus. The same unit has other values after a change of the focus: the image centre moved 7 to 10 pixels with a new focus. The error of the default lens on such a unit is not known. The reported uncertainty of a value does not contain the error of the default lens. Thus the values are still `estimated`, never `measured`: only a camera calibration of the unit gives a measured result.
- Images of the nominal lens (a synthetic session with `--unit nominal` or `--unit study`, the shot set profiles `default`, `study` and `study-7`) get wrong values without a camera calibration, because the default lens is not their lens. The ball speed is then wrong by some percent, and in one examined case (a nominal lens in the arrangement of the measured unit) by a factor of 2. The status is still `estimated`. Give them their calibration (`flopshot-analyse --calibration synthetic` or `auto`).
- The nominal lens stays in: the formulas of section 9 (`errors.py`), the synthetic generator and the camera geometry study, the guidance of the camera calibration, the fixture presence check when no camera calibration matches the frame sizes (`fixture_solver.fixture_presence`; with a matching camera calibration `fixture_presence` uses it for the ball radius range and the non-tee ball projections, and else uses `matched_balls` when available), and a detector call without `camera_model` (section 7.1).

## 12. Package `flopshot.analysis`

### 12.1 Modules

    software/host/src/flopshot/analysis/
        __init__.py        analyse_record, AnalysisInput, AnalysisResult, ANALYSIS_VERSION
        types.py           the data types of sections 6 to 8
        settings.py        AnalysisSettings: the thresholds (first values) and their version
        calibration.py     CameraCalibration, SessionCalibration, MovementStatus; the selection of section 11.1;
                           CalibrationProvider and RecordCalibration (section 12.5)
        detect/
            interface.py   Detector, DetectContext
            regions.py     find_regions: the region stage (section 7.3, steps 1 to 3a), public
            circlefit.py   fit_circle: the sub-pixel circle fit with edge points from the caller, public
            shading.py     refine_circle: the shading refinement (section 7.3, step 6a), public
            classic.py     the first detector (section 7.3), edge_points (step 4), the saturated core (step 11)
            club.py        find_clubs: the club head images (section 7.3.2, step 9 of section 7.3, task V6-T1)
            labels.py      the image label detector (section 7.4)
        associate.py       step 2
        geometry.py        lens model, undistortion, the sphere correction, triangulation, epipolar distance
        default_lens.py    the default lens without a camera calibration (section 11.4)
        position.py        step 3
        fit.py             step 4
        reference.py       step 5
        club.py            step 6: club, club_differences (section 8.6, task V6-T2)
        radar.py           radar_input, radar_speeds: the club speed and the ball speed from the radar samples (section 8.10, task V6-T3)
        spin.py            step 7 (section 8.7.1)
        spinmodel.py       the spin from a model (section 8.7.2, task V4-T8)
        quality.py         step 8 and section 10
        errors.py          the formulas of section 9, for the tests and the camera geometry study
        pipeline.py        the sequence of the steps: analyse_record, record_input
        result.py          AnalysisResult to the JSON object of analysis.json (section 8.9)
        consumer.py        the record consumer of the app (section 12.3)
        cli.py             the command flopshot-analyse (section 12.4)

| Module | Responsibility | Must not |
| --- | --- | --- |
| `types`, `settings`, `calibration` | Data types and the selection of the calibration | Read files of a record |
| `detect` | One frame in, observations out. `find_regions`, `fit_circle`, `shading.refine_circle` and the edge and circle-search helpers of `classic` are used by the fixture solver. | Know the flash, read files, keep state between calls |
| `associate`, `geometry`, `position`, `fit`, `reference`, `club`, `radar`, `spin`, `spinmodel`, `quality` | One step each. Pure functions: arguments in, return value out. `radar.radar_input` uses the radar samples of the record in the memory; `pipeline.record_input` calls it (the integration of Vision 6), thus `flopshot-analyse`, the benchmark and the live analysis get the radar values. | Do input or output, use a clock |
| `pipeline` | Calls the steps in sequence. Catches nothing: an exception goes to the caller. | Write files |
| `result` | Makes the JSON object of the analysis result (`to_json(result, run, origin, ...)`), and a failed result after an exception (`failed_json(error, run, origin, ...)`). The other arguments are keyword arguments of the caller: the record number, the `session_id`, `created_utc`, `app`, the clock relation, the radar values and `duration_ms` (section 8.9). Section 12 of the shot record format gives the file name, the temporary file and the rename. | Write or change any other file of the record |
| `consumer` | Live analysis in the app (section 12.3) | Do work in the core thread |
| `cli` | The command for recorded sessions | - |

The package uses NumPy and OpenCV. These are dependencies of `software/host` already. It imports `flopshot.storage` to read the records. Task V4-T1 moved the shared functions of the first stage into `flopshot.analysis.detect.regions`; `flopshot.core.ballfind` and `flopshot.teewatch.finder` import them from there. The constants of section 6.2 are in `types.py`; `errors.py` and `flopshot.synth.constants` import them. The calibration input for synthetic sessions (values of the types of sections 6.5 and 6.6, from the rig and the geometry of the synthetic session, never from `truth.json`) comes from `flopshot.synth.calibration`. It does not import Qt (`PySide6`, `shiboken6`, `pyqtgraph`), and it does not import `flopshot.ui`.

### 12.2 Main function

```python
def analyse_record(inp: AnalysisInput, detector: Detector | None = None) -> AnalysisResult: ...
```

`AnalysisResult`:

| Field | Type | Meaning |
| --- | --- | --- |
| `analysis_version` | text | `ANALYSIS_VERSION` of the package. It changes when a step changes its result. |
| `settings_version` | text | The version of `AnalysisSettings` |
| `detector`, `detector_version` | text | The detector that the analysis used, for example `"classic"` |
| `calibration_id`, `session_calibration_id` | text or `None` | The calibrations that the analysis used |
| `level_reference`, `pointing_sigma_deg` | text or `None`, float or `None` | Copies from the session calibration that applies |
| `quality` | `Quality` | The flags, the six values and `result` (section 8.8) |
| `ball_at_rest` | `BallAtRest` or `None` | Section 8.3 |
| `detections`, `association`, `positions`, `fit`, `angles`, `club`, `spin` | The output of each step | In the memory only, for the debug view and the benchmark. The result file does not keep them (section 8.9). |
| `cameras_used` | tuple of text | `("a", "b")` for the method `stereo`, the one camera for the method `radius`, empty without positions (addition of task V4-T4; section 8.9) |
| `camera_text` | dict of camera to text | `cameras.<x>.text` of `analysis.json`: why a camera gave no position, and why the fit failed. Empty text if the camera gave positions. |
| `ambiguous`, `ambiguous_reasons` | bool, tuple of text | Copies of `Association.ambiguous` and `Association.reasons` (section 8.2). The quality step gives the flag `few_ball_images` (task V4-T5). |
| `rival_check` | `RivalCheck` or `None` | The check of the rival assignments (section 8.8, issue #231): `rivals` (the number fitted), `rejected`, `differences` (BS, VLA, HLA) and `agree`. `None` without a rival or without a fit that is `"ok"`. In the memory only. |
| `input_problems` | tuple of text | Problems of the input that the analysis found and worked around (review of task V4-T4): `no_record` (the record is not a `ShotRecord`), `no_cameras` (`cameras` is not a mapping), `no_frames_<x>` (`frames` of camera x is not a list), `camera_calibration_not_valid` (a lens value or a pose value that is not a finite number, or a focal length or an image size that is not positive: the analysis uses no camera calibration, section 11.4). |

`analyse_record` does not write files. The caller gives the result to the writer. If a frame has no image in the memory, `analyse_record` reads it from `record_dir` (read only). With `ClassicDetector` and two or more usable frames, `analyse_record` detects frames in parallel (up to 4 threads, deterministic frame order; issue #253); custom or subclassed detectors run sequentially. A frame that is missing, that cannot be read, that is not a 2-D 8-bit image or that is smaller than 16 × 16 pixels gives `FrameDetections` with the status `"no_image"` and the camera note "No usable frame.".

`analyse_record` does not catch exceptions (section 12.1). Thus it must not raise one for any content of a record. The tests (task V4-T4) give it damaged and hostile records (no cameras, no frames, images that are not decoded, images of a wrong type or size, black, white and noise images, flash lists that are empty, not numbers, not in sequence or very long, frames that repeat, a bad controller record, bad input fields, and from the review: no record, `cameras` or `frames` of the wrong type, a camera calibration with a lens value that is NaN, infinite or negative). Each gives a defined result.

The time of the steps for one full-size shot (task V4-T4, one CPU thread of the development PC): section 9.10.

### 12.3 Live analysis in the app (task V5-T1)

1. `AnalysisConsumer` is a record consumer (capture app design, section 16). The core calls it in the core thread (`Core._deliver`). It puts the record in its own queue and returns at once.
2. One worker thread takes the records from the queue and calls `analyse_record`. It uses the images in the memory. It uses the labels of the record as the core delivered them (the ball type and the club). A later change of the labels does not change this result. A replay gives a new result file.
3. The worker gives the result to the core with `Core.put`. The core is the only part that gives work to the storage writer. This needs a change of the core in task V5-T1.
4. The core gives the write to the storage writer as a task (`StorageWriter.submit_task`). The storage writer does the task in its queue, after the files of the record and after the rename of the folder. No program writes into a `.partial` folder. If the rename waits, the result waits in the queue. If the app stops first, the record has no result file, and the replay tool does the analysis again.
5. The file is `analysis.json` with `origin` `"live"` and `run` 1 (shot record format, section 12). After an exception, the worker gives a failed result (`result` `"failed"`, the reason in `error`).
6. The output (OpenGolfSim) and the user interface get the result only after `analysis.json` is on the disk (owner decision). The core gives them an event. The user interface changes it to a Qt signal in `flopshot.ui`, not in `flopshot.analysis`.
7. Time target: the shot data less than 2 seconds after the impact (task V5-T4).

### 12.4 Command for recorded sessions (task V4-T6)

    flopshot-analyse <session folder> [--records 3-10] [--detector classic]

The command reads the session and the records with `flopshot.storage.reader`, selects the calibrations (section 11.1) and calls `analyse_record` for each record. It ignores the `.partial` folders. It takes the session lock while it writes. It writes `analysis.json` if the record has no result, else `analysis_<n>.json`, with `origin` `"replay"` (shot record format, section 12). It writes a summary line for each record: the record number, the status of each value and the flags.

Implementation (task V4-T6, issue #88): `flopshot.analysis.cli`, the command `flopshot-analyse` (`software/host/README.md` gives the options). Additions to the text above:

- **The lock.** The command takes the session lock before it reads the session, and keeps it to the end of the run. A session that an app has open is refused (exit status 3). The command does not wait.
- **The rule for a newer analysis** (`flopshot.storage.results.decide`). A record that has a result gets a new file only if the analysis is newer than each result that the command can read: `analysis_version`, then `settings_version`, then `detector_version`, compared as version numbers. The same versions: no new file. A result of a newer analysis: no file (shot record format, section 12.2: an older analysis writes outside the record folder). The origin of a result does not count. A file with a later `format_version`, or a version that is not a version number, cannot be compared: no file. `--force` adds a file over a result of the same versions, or over a version that is not a version number. It adds no file over a result of a newer analysis or over a file with a later `format_version` (a newer program wrote it; this program can be an older analysis).
- **The calibration.** `--calibration auto` uses `flopshot.synth.calibration.SyntheticCalibrationProvider` for a session with the synthetic mark (shot record format, section 6.1), also when its `session.json` names a camera calibration (the app writes `calibration_id` into each session when a camera calibration is stored; the real lens is not the lens of the synthetic images). For another session it uses the real calibration (`RealCalibrationProvider`) when the session names a camera calibration or has session calibrations, else no calibration (section 11.4: the default lens and one camera). The result tells the source: `calibration_id` and `session_calibration_id` are `"synthetic"`, or `null` without a calibration.
- **Errors.** An exception of the analysis, or a record that cannot be read, gives a result with `result` `"failed"` and the reason in `error` (`result.failed_json`). The next record follows. The exit status is then 1.
- **The check of the file.** `flopshot.storage.results.check_analysis_object` examines each field of shot record format sections 12.3 to 12.8 before the write. A result that does not agree is not written.
- The records are analysed one after the other, in one thread.

### 12.5 Benchmark (task V2-T5)

The benchmark calls `analyse_record` with the same input as the command. It reads `truth.json` itself and compares. A result that it writes has `origin` `"benchmark"`. It can use the image label detector (section 7.4) to measure the steps after the detect step alone. It also does the check of the reported uncertainty (section 7.3).

Implementation (task V2-T5): the package `flopshot.benchmark` and the command `flopshot-benchmark` (`software/host/README.md` gives the options and the report columns).

- **The analysis is found at run time.** The benchmark imports `flopshot.analysis` and uses `analyse_record` if it exists. Else it uses the empty analysis: each value has the status `none`, and the report tells it. To give the same input as the command of section 12.4, Vision 4 adds `record_input(session, record_dir, record, calibration=None) -> AnalysisInput` to `flopshot.analysis` (`session` is the `SessionData` of `flopshot.storage.reader`, `record` the `ShotRecord` with the images). The command `flopshot-analyse` uses the same function. Until it exists, the benchmark makes an input with the field names of section 6.4 and without calibrations.
- **The calibration input (task V4-T4).** `calibration` is a `CalibrationProvider` (module `calibration.py`): `calibration(session, record_dir, record) -> RecordCalibration` gives the camera calibration, the session calibration and the movement status of the record. The analysis then applies the two rules of section 11.1 that apply to one given session calibration (status `"fail"`, a different `calibration_id`). For synthetic sessions, `flopshot.synth.calibration.SyntheticCalibrationProvider` gives the values of a perfect calibration from the objects `rig` and `geometry` of `truth.json` only. It never gives the shot data, the times or the positions of the truth. The session calibration comes from the geometry of the first shot record of the session (a calibration before the first shot). Thus a unit that moved later in a session is not hidden. The movement status is `"not_run"`. Vision 3 adds the provider for real sessions (the selection of section 11.1). The benchmark uses `record_input` with the synthetic provider. `record_input` reads the tee zones from `settings.tee_watch.zones` of the session (shot record format, section 6.1). The synthetic sessions have none. `record_input` gives the radar values of `radar.radar_input` (section 8.10; `None` without usable radar data; the synthetic sets give `RadarValues` with every value `None`, because the simulator has a toy radar signal). The sound delay is `None` until task V5-T1.
- **The benchmark reads the result by the names of this document.** `quality.values` (`ShotValue`), `quality.flags`, `cameras_used` (or `positions.method` and `positions.radius_camera`), and `association.at_rest` and `association.moving` (`BallImage` with `obs`, for the ball centres). The version fields of section 12.2. Thus `AnalysisResult` needs no change for the benchmark.
- **The targets** are in one table, `flopshot.benchmark.targets.TARGETS`, from the "Complete when" of Vision 4, 6 and 8 in the vision plan. Only a `measured` value from the two cameras counts (shot record format, sections 12.4 and 12.8). A shot that does not count stays in the number of shots.
- **The number of shots M of the club speed (task V6-T2).** A shot is in M for the club speed only if its `truth.json` has the object `club` (`objects.club`, shot record format section 13.4). `shot.club_speed_mps` of a shot without a club in the images is the speed of the planned shot, not a value that the images can give. Before task V6-T2 the row "all" of the club speed counted these shots; now the sets without a club give "no shots" for the club speed (`benchmark.compare._truth_value`).
- **The check of section 7.3** uses the truth circle (`x`, `y`, `r`) of the ball image as the reference, because the detector gives that circle (section 7.2). The reported uncertainty is `max(centre_sigma_px, centre_sigma_floor_px)` for `x` and `y`, and `max(r_sigma_px, centre_sigma_floor_px)` for `r` (section 8.3). If the check fails, the report gives the RMS of the errors of `x`, `y` and `r` as the new value of `centre_sigma_floor_px`.
- **The calibration cases (task V3-T8, issue #82).** With `--calibration-cases` the report also has `calibration.csv` and its table (`flopshot.calibration.benchmark`): the fixture solver at 0.5 m, 0.6 m and 0.7 m with the exact camera calibration and with a camera calibration that the ChArUco tool calculated from rendered board pictures (calibration-fixture-spec.md section 15: the synthetic tests include the errors of the camera calibration), a baseline 0.5 % too long, and the movement check. Each fixture row compares the directions (aim, level, +Y axis) and the positions (the reference point and each ball) with the truth, and gives the uncertainties that the solver reported. The limits are those of issue #82: 0.2 degrees and 5 mm. The cases do not use the sessions of the command.
- **Known limits of the fixture solve (second review of pull request #202).**
  - *`distance_sigma_m` is smaller than the distance error.* In the synthetic cases the distance error is 0.06 mm to 0.45 mm and `distance_sigma_m` is 0.08 mm to 0.14 mm: with the ChArUco camera calibration the error is 2 to 4.6 times the sigma. The sigma comes only from the noise of the ball centres in the fixture images; it does not include the error of the camera calibration (here a focal length error of 0.04 % to 0.08 %, which gives 0.25 mm to 0.45 mm at 0.5 m to 0.7 m). This is a known limit, not corrected: the errors are 10 times below the limit of 5 mm; a floor on the sigma needs the uncertainty of the camera calibration in the solve (the jackknife values of the calibration file), which the solver does not read yet; and the analysis uses the aim, level and scale uncertainties, not `distance_sigma_m`. A later task that uses `distance_sigma_m` must add the camera calibration part first.
  - *A fixture file with all distances wrong by the same factor.* The scale check compares the distances between the balls with the measured positions of the fixture file. If all measured distances are wrong by the same factor (for example a wrong unit or a wrong scale of the measurement tool), this cannot be told from a scale error of the cameras: the solver corrects the position of camera B by that factor and gives the warning `scale_corrected`. The reviewer measured: a fixture file 2 % too large passes as `scale_corrected` with a distance error of 11.8 mm. Only the measurement of the fixture (calibration fixture specification, section 12) prevents this.
- **Result files.** The benchmark writes them with the shared writer `flopshot.storage.results` (shot record format, section 12.2). By default it writes them for a real analysis, not for the empty analysis.

#### 12.5.1 Reference data from a second launch monitor

The milestone "Reference data: Rapsodo MLM2PRO comparison" (issues #138 and #140 to #145) adds reference data for real shots. Issue #145 adds to this section the rule for the test sessions that the training does not use, and the comparison of the benchmark with the reference data.

#### 12.5.2 Benchmark of Vision 4 (task V4-T7)

The benchmark of the ball speed and the two launch angles: the module `flopshot.benchmark.vision4` (the tables, the check, the report) and the command `flopshot-benchmark-v4` (`software/host/README.md`). It uses the runner and the comparison of section 12.5 without a change. The committed report is [the Vision 4 benchmark](vision-benchmark-vision-4.md), with its data tables in `vision-benchmark-vision-4/`.

- **Sets.** The sets of full swings of the "Complete when" (vision plan, section 5, Vision 4): `full-driver`, `full-woods`, `full-hybrids`, `full-irons`, `full-wedges` and `tee-offset` (full swings with the ball away from the reference point). The difficult sets that name V4-T7 (`difficult-glare`, `difficult-round`, `difficult-out`) are in the report, not in the "Complete when". The sets `club-cover` and `two-images` also name V4-T7. They are not in the run: this is open for the owner (no decision yet).
- **Profiles and distances.** `study` and `study-7` (the choice of 7 or 8 flashes stays open, issue #190), at 0.5 m and 0.7 m, full size (1280 × 800). The command can run each profile of the shot sets with `--profile`, for example the profiles `measured` and `measured-7` (the measured unit of the owner: the real lenses with their distortion, issue #219; vision plan, section 4.8.1). Such a run is not the benchmark of the targets: the check of the targets, the two parts and the committed report are for `study` and `study-7` only, and rule 0 of the check fails for other profiles.
- **Two readings.** Reading (a): the result comes from the two cameras and the three errors are less than the limits, whatever the status. Reading (b): reading (a), and the three values have the status `measured`. Reading (b) is the rule of the targets of section 12.5 (only a `measured` value from the two cameras counts) and of the "Complete when". The report gives both, because reading (a) is the number of the earlier measurements (section 9.10).
- **A result from one camera.** `benchmark.interface.two_cameras`: `cameras_used` has the two cameras and the flag `one_camera` (section 10.1) is not set. A shot that is not from the two cameras is "no result" if the analysis gives an error, `cameras_used` is empty, the result is `failed` or the three values have no number; else it is "one camera".
- **The report** (made from the data tables; `flopshot-benchmark-v4 report` makes it again): the versions of the analysis, the settings and the detector, the commit, the profiles, the seeds of each set and session, the times; for each set, profile and distance the counts of two-camera results, one-camera results, no result, reading (a), reading (b) and the result against "95 of 100"; the status counts and the errors of each value; the errors in bins of the true ball speed and of the tee position (set `tee-offset`); the causes of the shots that are not inside by reading (b) (the causes of the quality step for the ball speed, the VLA and the HLA, not those of the club speed; the flags only if there is no cause; `sigma_<value>`: the uncertainty is more than the "measured" limit of section 10.2); the count of `few_ball_images` in three ways; the table "the flash count is a cause" (below); the list of the shots that are not inside by reading (a).
- **The reasons of the associate step and the flash count as a cause** (issue #231, owner decision of 13 December 2026). `shots.csv` has the column `ambiguous_reasons`: `AnalysisResult.ambiguous_reasons` of the shot (section 8.2 step 5), the names with a space between them, empty if there is no reason. The benchmark reads it through `benchmark.interface.ambiguous_reasons`; the analysis does not change. It is the last column, thus the columns of a file of before keep their places. A file of before has no such column: `read_shots_csv` reads it, the reasons of its shots are "not known", and `shots_csv` writes such shots again without the column. If the header has the column, each row must have the field: `read_shots_csv` refuses a row that is shorter than the header (`ValueError`; the command tells "cannot read the data tables"), thus "not known" comes only from a file without the column. `benchmark.interface.ambiguous_reasons` gives names only for a tuple, a list, a set or a frozenset of texts (the names of a set are sorted); each other value gives no name, and the function does not raise. A name has no white space in the file: white space in a name is replaced by `_`, and an empty name is dropped, thus one name cannot become two names. A shot with an analysis error has no result; its field is empty ("no reason"), and the shot is in no class. `Shot.reason_class` gives the class of a shot of the two cameras that is not inside by reading (b) and has the cause `few_ball_images` (for the ball speed, the VLA or the HLA). The first class that applies:
  1. `unused-on-path`: the reasons contain `unused-on-path`, alone or with other reasons (a detection on the path that no flash explains: a cause of the detector, issue #100).
  2. `launch-at-flash`: the reasons contain `launch-at-flash`, alone or with `rival` (the rule of the rival assignments does not apply; the shot stays `estimated`).
  3. `rival`: `rival` is the only reason. Only this class is "the flash count is a cause" (`Shot.count_cause`).
  4. Other: each other set of reasons (for example `no-line`, `search-limit`).

  A shot that fails with `rival` as its reason but without the cause `few_ball_images` (the rival assignments agree, and another cause limits the status, for example `radius_contradiction`) is not in the count: the flash count is not its cause. The report has one row for each set of full swings, profile and distance (`count_cause_rows`): the shots, the failed shots with the cause, the count of each class, the shots with reasons that are not known, and the result of rule 3 for the rows at 0.5 m. The table and rule 3 of the check use one number for "2 of 100": `CountCauseRow.allowed`, from the shots that the cell has (100 shots permit 2; a cell with 40 shots permits 0), and the text of the check gives that number of shots. Rule 0 checks that a cell has all its shots. The "Result" line of the report gives the number of rows at 0.5 m that obey the rule.

  What the rule does not see:
  - A shot with a rejected fit has no values and no causes, thus it is in no class, also with the reason `rival`. In the Linux run of section 8.8 there are two such shots at 0.5 m: `study-7`, `full-driver`, records 19 and 98 (`fit_rejected`, the reason `rival`). The reviewer of pull request #264 fitted the rivals of the two shots: each of the 3 numberings is rejected, thus the flash count is not their cause.
  - The tables do not hold the agreement of the rivals (`rivals_complete` and the differences of section 8.8). A shot with `rival unused-on-path` goes to the class `unused-on-path`, also if its rivals do not agree. In the Linux run, 13 failed shots have `rival unused-on-path` and 4 have `rival launch-at-flash`; the reviewer of pull request #264 analysed them again: the rivals agree in each of the 17, with a complete list.
- **Two parts** (owner decision of 12 December 2026). Part `ci`: the first 2 shots of each set of full swings, for the two profiles and the two distances (48 shots), in the workflow of each pull request (`.github/workflows/host.yml`). Part `full`: all the shots (100 of each set of full swings, 50 of each difficult set; 3000 shots), in the workflow `.github/workflows/vision-benchmark.yml`, started by hand only. Its report goes to a new branch; a person merges it into this document folder. The command writes the data tables after each session, thus a stopped run keeps the data of its sessions. The workflow has no schedule (review of pull request #229): the check of the part `full` fails until the "Complete when" is met, and the time of the full run on a GitHub runner is not known (on the development PC: render 23 891 s and analysis 13 871 s, sums of the processes; about 2 hours of render and 1 hour of analysis with 4 processes). The owner can put a schedule back.

**The first full run** (12 December 2026, analysis 0.4.0, settings 0.7.0, detector 1.4.0; the report): the "Complete when" (reading (b)) is not met. Reading (b) obeys "95 of 100" in 5 of 24 rows (sets × profiles × distances); reading (a) in 20 of 24 (all the `full-wedges` rows fail). No `measured` value is outside its limit (3000 shots). The main causes: at 0.5 m the flag `few_ball_images` (the count of the flashes at rest is a range, section 8.2) makes most values `estimated` (of the 600 shots of the sets of full swings at 0.5 m, `study` / `study-7`: 350 / 281 with this cause as the only cause of the ball values, 344 / 281 if the club cause `few_club_images` counts as a second cause; 372 / 293 with this cause and an `estimated` value; 378 / 299 with the flag); slow wedges (24.3 m/s or less) give no result or one camera only (`study`: 19 shots at 0.5 m, of which 8 with `ball_not_found` and 11 with `one_camera`; 20 at 0.7 m, of which 13 with `ball_not_found` and 7 with `one_camera`). The owner decided on 12 December 2026 (issue #89): reading (b) is the pass rule, both profiles must pass, and `tee-offset` counts (24 cells).

**The run of analysis 0.5.0** (13 December 2026, settings 0.8.0, detector 1.4.0, commit `50dc811` with the correction of the review of pull request #235 (F2); on the sessions of the first run without a new render; the report): the rule of the rival assignments (section 8.8, issue #231). Reading (b) obeys "95 of 100" in 9 of 24 rows (before: 5); reading (a) in 20 of 24 (no change). No `measured` value is outside its limit (3000 shots). No shot went out of reading (b), and no value number changed: the rule changes only the status, the confidence and the uncertainty. Against analysis 0.4.0, 2 uncertainties changed (the differences to the rivals, section 8.8). The correction F2 alone (commit `273e0aa` → `50dc811`) changed 41 uncertainties back to the values of analysis 0.4.0 (BS 17, VLA 24), no value, no status and no cell. 2316 values became `measured`; their largest errors: BS 0.15 %, VLA 0.039 degrees, HLA 0.11 degrees. Reading (b) at 0.5 m, sets of full swings, before → after (`study` / `study-7`): `full-driver` 8 → 94 / 16 → 87, `full-woods` 18 → 91 / 34 → 98, `full-hybrids` 30 → 93 / 42 → 97, `full-irons` 38 → 94 / 56 → 96, `full-wedges` 65 → 70 / 85 → 89, `tee-offset` 39 → 93 / 55 → 92. At 0.7 m no row is worse (`tee-offset` 85 → 93 / 80 → 86, the other rows change by 0 to 3). The remaining causes: section 8.8, "The rival assignments", measured results.

**The run of analysis 0.6.0** (13 December 2026, settings 0.8.0, detector 1.5.0, commit `ac31bb4`: the branch of issue #100 after the merge of `main`; on the sessions of the first run without a new render; 3 processes with one thread each; measured by the main session; the report): the rule of the rival assignments (issue #231), the rule of one camera (section 10.3) and the fit of ball images that overlap (section 7.3, step 12) together for the first time. Reading (a) obeys "95 of 100" in 24 of 24 rows (before: 20). Reading (b) obeys it in 14 of 24 rows (before: 9): 2226 of the 2400 shots of these rows (before: 2176). No `measured` value is outside its limit, and no result of one camera has a `measured` ball value (3000 shots). The `measured` ball speeds: 2869, RMS of error / uncertainty 0.10, the largest 1.66, none above 3. The 10 rows that do not obey reading (b): the wedges at 0.7 m (78 and 61) and `tee-offset` at 0.7 m (93 and 86), mostly a correct HLA with an uncertainty above 0.25 degrees (the floor of the centre uncertainty, issue #251); the woods, the hybrids and the irons of `study` at 0.5 m (93 to 94) and the driver at the two distances and the irons at 0.7 m of `study-7` (89 to 94), mostly `radius_contradiction` and `few_ball_images`.

**The run of analysis 0.7.0** (14 December 2026, settings 0.8.0, detector 1.6.0, issue #241; 3 processes with one thread each; the report). **These tables come from sessions rendered on Linux** (a cloud computer, the same seeds, `run.json` and the row "Note" of the report tell it); the committed tables of before came from the development PC (Windows). The render is not the same on the two platforms in each pixel (the manifest of the shot sets has the hashes of each platform), and with analysis 0.6.0 18 of the 2400 shots of the sets of full swings had another result or another cause on Linux than on Windows (reading (b): 2228 on Linux, 2226 on Windows; section 8.8). Thus the numbers "before" of this paragraph are the Linux run of `main` at commit `6d25cfc` (analysis 0.6.0) on the same sessions, not the committed tables of before. Reading (b) obeys "95 of 100" in 20 of 24 rows (before: 14): 2305 of the 2400 shots (before: 2228). Reading (a): 24 of 24 rows, 2394 shots (before: 2392). No shot of the 3000 went out of reading (a) or of reading (b). No `measured` value is outside its limit (3000 shots); the `measured` ball speeds: 2967, RMS of error / uncertainty 0.10, the largest 1.66, none above 3; the largest errors of the `measured` values: BS 0.19 %, VLA 0.14 degrees, HLA 0.24 degrees. The 4 rows that do not obey reading (b) are the rows of issue #251: `full-wedges` at 0.7 m (78 and 61) and `tee-offset` at 0.7 m (93 and 88), a correct HLA with an uncertainty above 0.25 degrees. The 95 shots of the 24 rows that are not inside by reading (b): 81 with the uncertainty as the only cause, 6 with one camera or no two-camera result, 6 `launch-at-flash`, 1 `unused-on-path` and 1 `radius_contradiction` (the records: section 8.8). Rule 3 (issue #231): 0 of 100 in each of the 12 rows at 0.5 m. Rule 4 (issue #241): 1 of 100 at the most in the 12 rows at 0.7 m (before: up to 8), and 2 of 100 at the most at 0.5 m (before: up to 8). The difficult sets, reading (b) of 50, before → after (`study` 0.5 m, `study` 0.7 m, `study-7` 0.5 m, `study-7` 0.7 m): `difficult-glare` 45 → 46, 38 → 38, 46 → 47, 36 → 36; `difficult-round` 38 → 38, 38 → 38, 36 → 39, 35 → 36; `difficult-out` (images cut by the edge on purpose) 47 → 49, 48 → 50, 45 → 48, 46 → 50; reading (a) changes in one row (`difficult-round`, `study-7`, 0.5 m: 47 → 48).

The check of the targets (`vision4.check`):

| Rule | Part `ci` (48 shots) | Part `full` |
| --- | --- | --- |
| 0 | The shots are the part: each set, profile and distance of the part with its number of shots (2), and no other shot: 48. | The same (100 for each set of full swings, 50 for each difficult set): 3000. |
| 1 | No `measured` value from the two cameras outside its limit. | The same. |
| 2 | Reading (a) of all the shots: "95 of 100" of 48 (the count of the part, not of the shots that exist), thus 46 or more. | Reading (b) of each set of full swings, each profile and each distance: 95 of 100 or more (the "Complete when"); a missing cell fails. |
| 3 | Reading (b) of all the shots: `CI_MEASURED_MIN` or more: 44: the present count (48 of 48, analysis 0.5.0, issue #231; with analysis 0.4.0 on the branch of task V4-T7: 30 of 48) less a margin of 4. The margin is a choice: the shots are fixed, and no difference between platforms was measured. | The flash count is a cause (`Shot.count_cause`) in 2 of 100 shots or fewer (`COUNT_CAUSE_MAX_PER_100`; of the shots that the cell has, `CountCauseRow.allowed`), in each set of full swings and each profile at 0.5 m (`COUNT_CAUSE_DISTANCES_M`): the "Complete when" of issue #231, 12 lines. A cell with a failed shot whose reasons are not known (a file without the column `ambiguous_reasons`) fails: the rule cannot be checked. A missing cell fails. |

Rule 3 of the part `full` is for 0.5 m only, as issue #231. The table of the report has the rows of 0.7 m too. Issue #241 has its own condition for 0.7 m (`radius_contradiction` and `few_ball_images` together in 2 of 100 shots or fewer): rule 4.

| Rule | Part `full` only |
| --- | --- |
| 4 | The causes `radius_contradiction` and `few_ball_images` together (`Shot.image_cause`) are a cause of a failed shot in 2 of 100 shots or fewer (`IMAGE_CAUSE_MAX_PER_100`; of the shots that the cell has, `ImageCauseRow.allowed`), in each set of full swings and each profile at 0.7 m (`IMAGE_CAUSE_DISTANCES_M`): the "Complete when" of issue #241, 12 lines. A missing cell fails. |

How rule 4 counts (`Shot.image_causes`): a shot of the two cameras that is not inside by reading (b) and has one of the two causes for the ball speed, the VLA or the HLA (the column `causes` of `shots.csv`). A shot with the two causes counts once. A shot of one camera is not in the count: it fails by `one_camera` in each case (as in rule 3; the owner comment of 13 December 2026 on issue #231 counts the shots of the two cameras). A shot of the two cameras with no values (a fit that is rejected) has no cause of the three values and is not in the count: rule 2 counts it. The rule does not use the reasons of the associate step, thus it also works for a file without the column `ambiguous_reasons`. The report has the table for each of the 24 cells (the rows at 0.5 m are not in the rule) and a sentence in its "Result" line. The part `ci` has no such rule, for the reason of rule 3 (2 shots for each cell).

What a small part can show, and what it cannot show:

- The shots are fixed (fixed seeds, the same images on each run). Thus the check is a test for a change of the analysis on these 48 shots, not a measurement of the rate. 48 shots cannot show the difference between 95 of 100 and 97 of 100: a result with 5 % of the shots outside the limits passes rule 2 with a chance of approximately 57 % (binomial, 2 or fewer of 48 outside).
- The part finds a clear change. If 15 % of the shots go outside the limits, rule 2 fails with a chance of approximately 98 %. A step that fails (no fit, no association, the wrong pair) fails rule 2 on all the shots.
- Rule 1 needs only one shot: a `measured` value outside its limit shows a wrong uncertainty or a wrong rule of the status. Earlier measurements had no such value in 400 shots (section 9.10).
- Rule 3 of the part `ci` finds a change of the status (all values `estimated` passes rules 1 and 2). Its limit is a number of this branch: increase it when the analysis gives more `measured` values.
- Only the full run shows "95 of 100" for each set.
- The part `ci` has no rule for the flash count as a cause. A cell of the part has 2 shots: "2 of 100" of 2 shots is 0 shots, thus one shot decides, and one shot is not a rate. Such a shot has an `estimated` value, thus rule 3 of the part `ci` (reading (b), another rule than rule 3 of the part `full`) counts it. The report of the part has the table, and `shots.csv` of the part has the column: the part shows that the reasons are in the data.
- The 48 shots of part `ci` are the first 2 shots of each set of part `full` (the same seeds): on the branch of task V4-T7 the values of the 48 shots were the same in the two parts.
- Time of part `ci` on the development PC (8 threads, with much other work at the same time), the sets included, 4 processes: 91 s in the first measurement; 267 s, 301 s and 314 s in three runs after the review of pull request #229 (the computer was more loaded). The time on the GitHub runner was not measured.

### 12.6 Tests

- A unit test for each step with a known input and no images. Example: project known 3D positions to the two cameras with the nominal lens, then examine the associate, position and fit steps against the known velocity.
- A test that imports `flopshot.analysis` in a new Python process and fails if a Qt module is loaded. `tests/test_no_qt.py` does this for each module out of `flopshot.ui` (issue #250).
- A test that runs `analyse_record` and the writer on a copy of the example session. It examines that the files of the record have the same content and time as before (except the new result file), and that no file goes into a `.partial` folder.
- A test of the error formulas of `errors.py` against a Monte Carlo simulation with fixed seeds (section 9).

### 12.7 Comparison report (task V6-T4)

The comparison report shows how well the images and the radar agree (issue #97). It is the command `flopshot-compare` (module `flopshot.dataset.comparison`; `software/host/README.md` gives the options and the columns).

    flopshot-compare SESSION [SESSION ...] [--out DIR] [--mic-distance-m M] [--utc TEXT]

Rules:

- **Files only.** The report reads `session.json`, `shot.json` of each shot record and the best analysis result of each shot record (shot record format, section 12.2, `flopshot.storage.results.best_result`). It calls no analysis step and does not read `truth.json`. The module does not import the analysis package itself; the process loads it all the same, through `flopshot.dataset` and `core.checks` (`core.ballfind` imports `analysis.detect`). It examines the result with `check_analysis_object`; a result that does not agree with the format is not used. A file of a later `format_version` is not read; the note of the record tells it. The note of a file that cannot be read has the file name and the type of the error only: the text of the error can contain the path of a user folder.
- **No write into a session.** The report takes no session lock and writes nothing into a session folder: the hashes of the synthetic shot sets depend on the files of the sessions. The default report folder is `./comparison`. A report folder in a session folder is refused.
- **The values.** The speeds come from `shot` and `radar` of the result, the differences from `comparison` (shot record format, section 12.7). The report does not calculate a difference of the speeds again: a difference that the analysis did not give (a status `"none"`) stays empty.
- **The times.** `mic_us` and `radar_us` come from the controller record of `shot.json`. The report calculates only these values:
  - `sound_delay_us` = `--mic-distance-m` / 343 m/s (default 1.0 m, the app constant `MIC_DISTANCE_M`);
  - `mic_impact_us` = `mic_us` - `sound_delay_us`;
  - `mic_difference_us` = `times.mic_difference_us` of the result, or, if it is null, `impact_us` - `mic_impact_us`. When the value of the result is used, the note tells it: the analysis used its own sound delay, thus the value can differ from `impact_us` - `mic_impact_us` of the same row;
  - `radar_lead_us` = `impact_us` - `radar_us` (positive: the radar detection is before the impact). `radar_us` is the end of the last radar block of the detection, in steps of about 5 ms (controller link, section 4.3). Thus `radar_lead_us` is the lead of the trigger before the impact, not a comparison of two impact times. A radar impact time has no field in `analysis.json` (a decision for the owner);
  - `first_flash_us` = the smallest flash start of the frames of `shot.json`.
- **The summary.** For each session and for all sessions: the number of values, the mean, the sample standard deviation, the median, the 95th percentile of the absolute values, the minimum and the maximum of `radar_club_difference`, `radar_ball_difference`, `mic_difference_us` and `radar_lead_us`. The statistics of the two speed differences use only the rows whose value from the images has the status `"measured"` (as the benchmark); `n_estimated` gives the rows with an `"estimated"` image value that are left out. The columns: `session`, `shots`, `with_result`, `quantity`, `n`, `n_estimated`, `mean`, `sd`, `median`, `p95_abs`, `min`, `max`. The SD of equal values is exactly 0.
- **The files.** `comparison_shots.csv` (one row for each shot record), `comparison_summary.csv`, and `comparison.html`: one page with inline CSS and SVG, no script, light and dark colours. It has a chart of the image speed against the radar speed (club and ball, with the line of equal values) and a chart of `mic_difference_us`. A quantity without a value shows the text "no value". The CSV files are UTF-8 with a byte order mark (as the statistics CSV). A number in a CSV file has 6 significant digits. A controller time has its full value: 6 significant digits give only 100 us at 3·10^7 us. `--utc` gives a fixed time, so that two runs give the same bytes.
- **Exit status** (the same values as `flopshot-analyse`): 0 when each shot record has a result that can be read; 1 when the files are written, but a shot record has no result that can be read; 2 for a bad argument; 3 when a session folder cannot be read.

Limits:

- The synthetic sessions give no radar values: the signal of the simulated radar is a constant tone, and the radar step gives no speed for it. Thus the radar part of a report of a synthetic session is empty until the simulator has a physical radar signal.
- `times.mic_difference_us` is null while the analysis has no sound delay. Then the report calculates the value from `shot.json` with `--mic-distance-m`.
- The report is a command only. A view in the capture app is a later decision of the owner.

## 13. Left-handed players

This design is for right-handed players only. For a left-handed player, the unit is on the other side of the ball and the ball moves in the other direction in the image ([coordinate frames](vision-frames.md), section 13). The associate step, the search for the ball at rest, the club step and the nominal orientation must then take the direction from the hand of the player of the session, not from a fixed value. The other steps do not change.

## 14. Open items and messages

| No. | Item | For |
| --- | --- | --- |
| 1 | Closed (revision 3): the position of camera B and the flash pattern (section 14.1). The camera geometry study answered; the owner decided the arrangement. The choice of 7 or 8 flashes stays open (item 10). | Task V2-T6 (#74) |
| 2 | The design value of the centre error (0.25 px) is a first target. The benchmark measures it (section 7.3). | Tasks V4-T1, V4-T7 |
| 3 | The status rule of the radar values. Section 8.10 gives the method and the uncertainty of the radar values. The status of a radar value is `measured` (a value) or `none` (no value); the gates of section 8.10 reject a value that is not good. | Task V6-T3 |
| 4 | The rule for what an output sends for each status. Closed for a result from one camera by the owner decision of 12 December 2026 (section 10.3). The output code must still follow it (a follow-up of issue #87). | OpenGolfSim output |
| 5 | The first version of the detector missed ball images that it can see: the review of task V4-T1 found that the cause was not a dim ball or a merge with the mat, but the gate of step 6 (an RMS of 1 px on the edge points of a ball lit from the side or of a marked ball) and the stop rule of step 6a (saturated balls). Both are fixed. The detector still misses on synthetic frames (6 shots of each case): dim balls (strobe at 0.43 times) whose image is below the threshold of the regions, 4 of 24 at 0.7 m; one marked ball at 0.5 m whose circle of step 5 is 13 px wrong (1 of 24); balls with a Minnaert light law (k = 0.7: 2 of 24, k = 1.3: 6 of 24, at 0.5 m). | Tasks V4-T7, V3-T4 |
| 6 | The model of the shading refinement (section 7.3, step 6a) is the light model of the synthetic renderer. Section 7.3.1 shows how the error changes when the light is different. Measure the centre error on real frames (dimples, lens blur, a light that is not a point, ambient light) and change or remove the model. Its time (approximately 0.1 s for each ball image, 0.4 s for a saturated ball at 0.5 m) is also a risk for the time target of section 12.3. | Tasks V4-T7, V5-T4, Vision 12 |
| 7 | The accuracy that the camera calibration of Vision 3 must give. The results of section 8.3 assume an exact calibration. An error of 1 px of the principal point, 0.5 mm of the baseline or 0.05° of the toe of camera B gives a bias of the ball speed of 0.37 % to 0.62 % with the profile `default` and 0.13 % to 0.25 % with the study profile, and an error of 0.1 % of the focal length of camera A an HLA bias of 0.28° / 0.40° (default, 0.5 m / 0.7 m) and 0.12° / 0.16° (study) (section 8.3, results). These biases are not in the reported covariance. Give the required accuracy of each value of the calibration (from the error budget of section 9), the check of the calibration that shows it, and the rule for `rms_px`: section 9.6 says that it adds to `σ_c`, but the position step does not use it yet (how it changes across the image is not defined, and it is a systematic error). The camera calibration tool (task V3-T1, issue #75) proposes first values: an effect of the calibration on the shots of 0.1 % and 0.1° or less (2 standard deviations, relative to the fixture), and the checks of the [camera calibration](calibration.md), sections 6 and 7. They are decisions for the owner. The rule for `rms_px` stays open. | Tasks V3-T1, V3-T2, V3-T4, V4-T5 |
| 8 | The microphone time with firmware 0.6.0 (section 8.6). Rule: if `mic_blank_us` of the controller record is not `null` and `mic_us` is later, the impact time from the microphone is possibly late; the associate step does not use it as a hint, and the fit does not set `mic_contradiction` from it (the check `impact_time` of the app already tells the user). Implemented by task V4-T5 in the pipeline (`pipeline.mic_possibly_late`, section 8.6). Until task V5-T1 gives `sound_delay_us`, `record_input` gives no microphone time, thus this has no effect now. Task V5-T1 measures if the rule removes too many microphone times on real shots. | Task V5-T1 |
| 9 | Ball images in the contact phase (sections 5 and 8.4). Options: (a) the fit does not use a position with a time before the separation (`launch_us` + `T / (1 + e)`, section 8.4 step 5); (b) a model of the contact phase in the fit. Measure first: the benchmark reports these images apart (`in_contact`); the set `club-cover` has them. Task V4-T5 measured (full size, `club-cover`, `study` at 0.5 m and 0.7 m and `study-7` at 0.7 m, 11 records): the detector of the base gives a fit in 3 records only (open item 18). One fit used an image in the contact phase (the first position 197 µs after `launch_us`, the separation 301 µs after it): ball speed −1.8 %, already `estimated` with the confidence 0.41 (flags `few_ball_images`, `saturated`, `radius_contradiction`). This is too little data for a rule. Proposal for the owner (not implemented): a flag `contact_phase` when the first position of the fit is less than `T / (1 + e)` (first value 300 µs) after `launch_us`: BS, VLA, HLA `estimated`, factor 0.7; or option (a). Measure again when the detector finds the ball images of `club-cover` (open item 18). | Owner, tasks V4-T7, V6-T1 |
| 10 | **Decision for the owner: 8 flashes or 7 flashes** (section 5.1). The analysis of Vision 4 (issue #190; section 5.1, table "Evidence of the analysis", and section 9.10), 8 flashes against 7 flashes: two-camera results 97 / 97 against 99 / 99 of 100 (0.5 m / 0.7 m); slow wedges (below 20 m/s) without a two-camera result 3 against 1 at each distance; reading (b) 33 / 93 against 47 / 90; the associate step median 0.63 s / 0.88 s against 0.41 s / 0.53 s (CPU at load); wrong pairs that the position step does not remove or mark 0.09 % against 0.20 % (the position step alone; not followed through the fit and the quality step). With settings 0.5.2 no shot has `search-limit`, and a cut ball image is marked or accurate with each pattern. The tests of the analysis use the two profiles `study` and `study-7`. Open for the owner: the search limits or a time limit of the associate step (a frame with 9 candidates: 1.03 s to 1.11 s without load with 8 flashes, measured in pull request #187; about 0.9 s to 1.1 s with 7 flashes, calculated from the time at load, not measured). The choice waits for the measurements on the board (issue #221). With `mic_blank` 1 and `mic_blank_after_us` 1500 µs (firmware 0.6.0 with its default), 8 flashes leave 17 µs of each interval open for the microphone (7 flashes: 267 µs, section 5.1). The defaults of firmware 0.6.1 do not ignore the microphone (controller link, section 9.5). | Owner; issues #190 and #221; tasks V4-T2, V4-T3, V4-T7 |
| 11 | **Decision for the owner: the ball at rest at 0.5 m** (camera geometry study, O17). The mat near the tee is above the threshold of the detector at 0.5 m, thus the region of the ball at rest joins the tee and the mat. The reference estimator of the study finds no ball at rest there. Detector 1.2.0 cuts the region with a local background (section 7.3, step 3a): this is the option "a detector rule" of the study, and it finds the ball at rest on the frames of `flopshot.synth` (section 7.3, table). On the study images it finds the ball at rest in 4 of 4 frames at 0.5 m, with the strobe of the study and of the enclosure (section 9.13, AC5, issue #188). It is not measured on a real mat. With the strobe of the enclosure the reference estimator also finds it at 0.5 m. The other options of the study: a darker surface under the unit and the tee, a lower camera gain (less contrast of the moving images), a strobe position or angle with less light on the mat near the unit, a shorter flash (one `flash_width_us` for all flashes). 1 flash before the impact does not correct it in the model and removes the club speed from the images. The owner decides if the detector rule is sufficient, or if a hardware or setup option is also necessary (issue #189). | Owner; issues #189 and #188 (AC5); task V4-T1, enclosure design |
| 12 | The light that is not from the strobe (camera geometry study, O16, assumption A7). The camera exposure for 7 or 8 flashes is 12 212 µs (7 flashes) or 12 462 µs (8 flashes) or more: 3.80 or 3.88 times the exposure of the firmware default, 3212 µs (study, table `pattern_candidates`). Sunlight and lamp light at 850 nm increase with the exposure. Section 7.3.1 shows that ambient light of 5 % of the strobe light at 0.6 m gives a centre error of 0.094 px to 0.138 px. Measure on the first real frames. | Task V3-T11, camera probe |
| 13 | The strobe position and the direction of the bias (section 9.12). The study used the strobe 0.05 m above the centre of the baseline. The camera bar of pull request #183 put it approximately 100 mm below the baseline; camera bar revision 3 (issue #282) puts it level with the baseline, and the study did not calculate that position. Done for the first detector (issue #188, section 9.13): with the strobe 0.10 m below the centre of the baseline, AC1, AC2 and AC5 pass, and AC3 passes with a smaller margin (0.216 px against 0.239 px at 0.7 m). The bias of the reference estimator then moves down in the image (`y` +0.15 px to +0.84 px) and stays in `x` (camera geometry study, section 19). Open: the same with the measured lenses (distortion) and the real strobe position, and on real frames. | Issue #188, enclosure design |
| 14 | `contact_half_us` 225 µs → 195 µs (task V6-T2). Measured on 150 records of the `ci` sets (all 14 sets, profiles `default` and `study`, 0.5 m, 0.6 m and 0.7 m), without and with the microphone hint (`sound_delay_us` = 1.0 m / 343 m/s): no value, status, cause, launch time or camera of the ball changed. Only `mic_launch_difference_us` changes by +30 µs (median −225 µs → −195 µs on the sets without a club: their synthetic impact is at `launch_us`). | Task V6-T4 |
| 15 | The club point uncertainty. With the first value 3 px, the club speed of the long sequence is `estimated`, never `measured`: 1.74 % to 3.09 % (one standard deviation) for the truth club points of `club-cover` (drivers, study and study-7, 0.5 m to 0.7 m), against the limit 1.5 % of section 10.2. Section 8.6 step 6 gives the point error that `measured` needs. The integration of Vision 6 kept 3 px (section 8.6 step 6: σ_p of section 7.3.2 is not a speed error; the stereo pairs of the real detector show a bias of the club point, not a point error). Never a value below the measured one. | Owner |
| 16 | The epipolar gate of the stereo club points: the larger of 10 px and 4√2 × `club_point_sigma_px` (review of task V6-T2). With the fixed 10 px, 49 of 2000 Monte Carlo trials at 3 px and 241 of 2000 at 4 px changed the method to `"ball_depth"`; with the scaled gate 0 and 0. | Integration of Vision 6 |
| 17 | The point of the club head image. The selection of section 8.6 step 3 (the leading edge of the box, the check with the impact time, the count) was measured with the head solids of the club model on 120 planned records (`club-cover` and `two-images`, study and study-7, 0.5 m, 0.6 m and 0.7 m, 10 records each; no render): an image after the impact was selected in 87 of 120 records with the old rule (the centroid) and in 0 with the new rule; the image of the last flash before the impact was not used in 2 of the 60 records of `club-cover` (the old rule: 5 of 60). In `two-images` the heads of the flashes before the impact touch the edge of the image in each record: no club speed (the old rule gave values with errors of −74 % to +18 %). With head centroids the stereo club speed is +3.9 % to +5.2 % too large (the mean of each group) because the centroid of the silhouette moves on the head (section 8.6, cases that fail). The detector of task V6-T1 decides the point; measure again with its points. | Task V6-T1, integration of Vision 6 |
| 18 | Detector 1.2.0 finds almost no ball image in the full-size frames of `club-cover` (study, 0.6 m: 0 and 1 ball observations in cameras A and B in one record, 0 and 0 in the other): the club head and the shaft join the regions of the balls (review finding B5). Then the real pipeline gives no ball at rest and no club speed. The oracle test of task V6-T2 gives the truth ball circles also. The correction is in `detect/classic.py` (part A of Vision 6 or the integration step), with the rule that the ball results of the sets without a club do not change. Without a launch time (2 records of study-7 at 0.5 m in the oracle), the count of the flashes at rest can include an image of the contact phase in the region of the ball at rest. The integration of Vision 6 added step 11 of section 7.3 (detector 1.4.0, only in a frame with a club observation of 0.3 or more): the ball at rest is found in 264 of the 480 full-size frames with a club (192 before; 356 without the limit, which gave false balls on frames without a club). It does not correct the moving ball images: in `club-cover` at 0.5 m the detector finds 60 of 183 visible moving ball images (study), and the fit gives a ball speed in 0 of 30 records (item 19). | Tasks V6-T1, V4-T7, owner |
| 19 | The benchmark of the club speed with the real detector (integration of Vision 6, after its review; `club-cover` and `two-images`, study and study-7, 0.5 m and 0.7 m, 30 full-size records each, synthetic calibration; 0.6 m is not rendered). The target (3 % for 95 of 100) is not met: 0 of 30 in each of the 8 groups. 230 of 240 records give no club speed: `few_club_images` 131 (drivers: every pair of heads overlaps, confidence 0.1; `two-images`: the heads before the impact are cut by the frame edge, confidence 0.2), `no_ball_at_rest` 77 (no ball fit: the moving ball images are lost in the club pixels), `ambiguous` 22. 10 records give a value, all `estimated` (club-cover, 0.7 m, irons and one wedge; 2 stereo, 8 `ball_depth` of camera A): errors +2.4 % to +12.9 %, mean +9.6 %, RMS of error / uncertainty 2.2. The bias is the club point of the detector (section 7.3.2, causes 1 and 4: the centroid of the lit parts of the head; camera A is behind the face plane in `club-cover`). The ball values of these records are also poor: a ball speed in 54 of 240 records (the same number as before the integration), RMS error 0.25 % to 12.9 % per group with errors up to −49.8 % and +101 % (`estimated`; no wrong value with the status `measured`); without a club, full size, 8 of 8 records of `full-driver` and `difficult-glare` within 0.03 %. The numbers are in the description of pull request #207. | Owner (club point, camera and strobe placement), tasks V6-T1, V4-T7 |
| 20 | The boxes that can hide a ball image (section 8.2 step 5). Detector 1.3.0 gives club observations below `club_confidence_min` (no shaft 0.25, frame edge 0.2, overlapping heads 0.1), also on frames without a club (the legs of the player). With these boxes the associate step gave 7 wrong `estimated` ball values on the `ci` sets with a club; with only the club observations of 0.3 or more, ball values changed on drawn frames with the legs of the player and no club (review of the integration, J4: 3 of 32 records). Since the review the first detector gives the boxes of the regions without a ball by the rule of detector 1.2.0 (`FrameDetections.occluders`) and the pipeline gives these to the associate step: the ball values of frames without a club are the values of the base of the milestone (0 differences, section 7.3 step 11). A design question remains: whether the club observations (the head without the shaft) are a better explanation of a missing ball image. | Task V4-T7, owner |
| 21 | **Decision for the owner: the HLA uncertainty above 0.25 degrees at 0.7 m** (issue #232, [HLA uncertainty study](vision-hla-uncertainty-study.md)). In the benchmark of Vision 4 the HLA uncertainty alone makes 9 (`study`) and 43 (`study-7`) shots at 0.7 m `estimated`: slow wedges and short irons (30.5 m/s or less), not drivers. On the synthetic images the stated uncertainty is approximately 10 times the error, because the floor of the centre uncertainty (0.25 px, section 8.3) is 7 times the synthetic centre error (0.035 px). This factor is a property of the synthetic images with a perfect calibration: by the design the floor also covers the noise, blur and lens model that the detector does not report (section 8.3), the calibration error (no term in the covariance; item 7), the strobe bias (AC2, item 13) and the real centre error (item 6), and the synthetic images contain none of these, nor an error of the aim, of the level or of the flash timing. Options, with the shots recovered of the 52 (calculated on synthetic data): (a) a smaller floor (section 8.3): 48 with 0.15 px, 50 with 0.10 px, 51 with 0.05 px; on real frames it removes the margin for the errors above; (b) a larger "measured" limit of the HLA (section 10.2): 26 with 0.30 degrees, 48 with 0.35 degrees; (c) the flash pattern (8 flashes: 9 shots instead of 43; issues #98 and #99) or the geometry. With (a) or (b) `study-7` `full-irons` passes (96); no option makes `full-driver`, `tee-offset` or `full-wedges` pass at 0.7 m (issue #241, #100). | Owner |

Closed by the owner decisions of 8 December 2026: the estimated spin (section 8.7.2), a session calibration after a record (section 11.1), the distance range (section 14.2).

### 14.1 Message for the camera geometry study (#74)

> Input from the vision design (section 9). The range of the distance is 0.5 m to 0.7 m (owner decision, 8 December 2026). The error of the horizontal launch angle from the fit is `σ_hla ≈ D² · σ_c / (f · b · Δt · v · cos(vla))` for 3 flashes. It decreases with `1 / (Δt · √S_N)` for `N` flashes. The angle between the two lines of sight comes only from the baseline and the distance (`γ ≈ 2 · atan(b / (2D))`). A turn of the cameras toward each other keeps the common view, but does not make `γ` larger.
> For the first target (0.25 degrees for one standard deviation), the fit can use 0.23 degrees, because the aim uncertainty is 0.1 degrees. With the first flash pattern (3 flashes, 1500 µs), this needs at 0.7 m a centre error of `0.98 · b` px or less at 60 m/s and `0.57 · b` px or less at 35 m/s (`b` in metres). With the design value 0.25 px, the largest distance is 0.62 m at 60 m/s and 0.47 m at 35 m/s with `b` = 0.2 m, and 0.76 m and 0.58 m with `b` = 0.3 m.
> Please give:
> 1. The baseline and the orientation of the cameras that the enclosure permits, and the common view of the two cameras at 0.5 m and at 0.7 m.
> 2. The flash pattern (the number of flashes and the interval). It must give the flash budget of the vision design, section 5.1 (5 or 6 flashes for all the values). It must stay in the common view and below the spin limit 30 / Δt RPM, and it needs the exposure calculation of the safety document.
> 3. The centre error that you measure on synthetic images for a moving ball image (design value 0.25 px).
> 4. For each target of Vision 4, the largest session distance at which it passes.
> The model is first order. The review of the vision design reports that a best-possible fit is approximately 30 % better. All these numbers are calculations, not measurements.

**Answered (revision 3).** The camera geometry study answers each point in its section 16 ([camera geometry study](camera-geometry-study.md), revision 2):

1. The baseline 0.25 m, each camera turned 11.8 degrees toward the other, level, 0.10 m above the mat. The common view along the target line: 0.45 m at 0.5 m, 0.55 m at 0.7 m (section 9.11). The owner decided the arrangement on 10 December 2026.
2. The flash pattern: 8 flashes, 1750 µs apart (2 before the impact, 6 after it), selected; 7 flashes, 2000 µs apart (2 + 5), the alternative. Both have more flashes than the "5 or 6" of the message. Section 5.1 now gives 7 or 8, a maximum of 8, and the open choice. [The safety document](../../docs/safety.md), section 2.4, gives the exposure calculation for this range.
3. The centre error of the reference estimator of the study: a spread of 0.248 px and a bias of 0.64 px to 1.39 px toward the strobe. The error model had no bias term: section 9.12 adds it. The first detector gives a smaller error on `flopshot.synth` frames (section 7.3). Section 9.13 gives the conditions to measure it on the study images.
4. With `σ_c` = 0.25 px and the pattern of revision 1 of the study: the ball speed and the VLA pass to 1.00 m or more, the HLA to 0.75 m (study section 8.2).

The study confirms that the best fit is better than the first-order model: 0.71 times for the VLA, and 0.69 to 0.94 times for the HLA with weights (section 9.1).

### 14.2 Record of the owner decision on the range

The owner decided on 8 December 2026 that the unit is 0.5 m to 0.7 m from the ball (it was 0.5 m to 1.0 m). Reason: the horizontal launch angle does not meet its first target at 1.0 m with the first flash pattern and a baseline that fits in an enclosure (section 9.9). In the new range, the ball speed and the vertical launch angle meet their measured limits (section 9.3). The horizontal launch angle meets its limit in a part of the range only. The limit depends on the baseline and on the centre error (section 9.4). A flash pattern that changes with the session distance is an option if a later decision makes the range larger.

## 15. Assumptions

| No. | Assumption | Where | Who examines it |
| --- | --- | --- | --- |
| A1 | The random error of a moving ball centre and of its radius is 0.25 px (one standard deviation, the design value), independent for each image and each camera | Sections 7.3, 8.3, 9 | Tasks V4-T1, V4-T7 |
| A2 | The baseline `b` is 0.1 m, 0.2 m or 0.3 m, with parallel cameras. Only for the numbers of section 9. | Section 9 | Task V2-T6 |
| A3 | Camera A looks approximately horizontally and perpendicular to the target line | Section 9 | Session calibration (Vision 3) |
| A4 | 3 flashes for each shot, 12 µs wide, 1500 µs apart (the firmware default until version 0.6.0; the default of firmware 0.6.1 is 8 flashes, 1750 µs apart) | Sections 5, 9 | Task V2-T6, Vision 7 |
| A5 | The ball speeds 60 m/s and 35 m/s represent a driver and a short iron | Section 9 | - |
| A6 | One camera trigger for each shot (one frame from each camera) | Sections 6.3, 8.2 | Issue #42 |
| A7 | The cameras see only the light of the strobe | Section 5 | Task V3-T11 |
| A8 | Without a stereo club image, the club point is at the depth of the ball at rest, with an uncertainty of 20 mm | Section 8.6 | Task V6-T2 |
| A9 | The contact time of the club and the ball is approximately 0.45 ms | Sections 8.4, 8.6 | Task V6-T4 (microphone comparison) |
| A10 | Air drag reduces the speed by approximately 0.1 % in 3 ms at 60 m/s | Sections 8.4, 9.6 | Benchmark with a drag model (task V2-T1) |

Status of the assumptions after the camera geometry study, the club head model (issue #166) and the code of Vision 4 (revision 3):

| No. | Status |
| --- | --- |
| A1 | Examined on synthetic images, not on real images. The reference estimator of the study gives a spread of 0.248 px (study section 9.1); detector 1.2.0 gives less on `flopshot.synth` frames (section 7.3). The assumption has no bias term: section 9.12 adds it. Section 9.13 gives the acceptance conditions. |
| A2 | Replaced. The owner decided a baseline of 0.25 m with the cameras turned toward each other (10 December 2026). Parallel cameras with `b` = 0.2 m or more lose the common view at 0.5 m (study section 6.1). Sections 9.2 to 9.9 keep A2 for the general model; section 9.11 gives the decided arrangement. |
| A3 | No change. With toed cameras, the nominal orientation turns camera A by half the angle between the axes (section 8.5, step 1). |
| A4 | Replaced for the analysis: 7 or 8 flashes, 12 µs, 1750 µs or 2000 µs apart (section 5.1; the choice is open). With 3 flashes the HLA fails at 0.5 m and 0.7 m with each arrangement of the study (study section 16.1). Since 12 December 2026 the default of the firmware is 8 flashes, 1750 µs apart: the owner tests this pattern first (the choice of 7 or 8 flashes stays open). The flash width of 12 µs stays. |
| A7 | Open (study O16, open item 12 of section 14). The exposure for 7 or 8 flashes is approximately 3.8 to 3.9 times the default exposure (study, table `pattern_candidates`). |
| A8 | Examined by task V6-T2 and its review with the club truth (120 planned records of `club-cover` and `two-images`, study and study-7, 0.5 m to 0.7 m; 240 club points). The depth of the ball at rest in the camera frame is not a good surface: the face point of the last flash before the impact is 5.5 mm to 20.4 mm nearer to camera A than the ball at rest, and of the flash before it 12.5 mm to 35.1 mm; for the turned camera B the error changes from point to point. The old model (one shared depth in the frame of each camera) gave errors outside its uncertainty: camera B −5.9 % to −10.6 % mean on `club-cover` and −13 % to −14 % on `two-images` (\|z\| up to 5.4), camera A +1.9 % to +2.9 % and +8 %. The model since the review: the vertical plane through the ball at rest along the target line (section 8.6 step 4). The face points are −1.6 mm to +6.7 mm from that plane, the offset divided by the distance from the ball has a standard deviation of 0.063 (largest 0.28). With the truth face points of one camera and the session calibration: camera A −0.8 % to +0.6 % (\|z\| ≤ 0.14), camera B −3.7 % to −0.2 % (\|z\| ≤ 0.40), against an uncertainty of 20 mm (offset) and 0.10 (slope). The uncertainty contains the error; it is larger than the error, because 20 mm stays (the value of A8). A smaller value is a decision for the owner when real data exists. |
| A9 | Corrected. The contact time is approximately 449 µs (driver at 45 m/s) to 480 µs (pitching wedge at 37 m/s) in the model. The impact is `T · e / (1 + e)` before `launch_us`, not `T / 2` (225 µs) (sections 8.4 step 5 and 8.6 step 5). Task V6-T2 measured the model over the planned shots of `club-cover` and `two-images` (200 shots): 161 µs to 239 µs, mean 195.0 µs and 199.1 µs, standard deviation 14.4 µs and 16.9 µs. It uses 195 µs ± 15 µs (section 8.6 step 7). Task V6-T4 compares it with the microphone. |
| A10 | Examined by task V4-T4: the fit adds the bias of the drag to the uncertainty of the speed (section 8.4, step 7). The study Monte Carlo and the synthetic sets have no drag (study assumption S11). A correction of the value is a decision for the owner (section 8.4, step 7). |
