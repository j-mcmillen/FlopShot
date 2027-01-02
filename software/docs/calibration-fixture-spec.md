# FlopShot calibration fixture specification

## 1. About this document

This document specifies the calibration fixture.
The calibration fixture is a 3D-printed part that holds four golf balls at known positions.
The user puts it on the mat at the tee position at the start of a session. The user points it along the target line.
The fixture solver uses the calibration frames. It finds the aim, the level and the distance. It also examines the camera calibration.

A person can make the 3D model (task V3-T3, issue #77) from this document.
A developer can write the fixture solver (task V3-T4, issue #78) from this document.

The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.
[The glossary](../../docs/glossary.md) gives the technical names.
[The vision plan](vision-plan.md) (sections 4.3, 4.4 and 7) gives the scope.
[The coordinate frames document](vision-frames.md) defines the frames, the aim, the level and the distance.
[The vision design](vision-design.md) defines the analysis and the quality flags.
Issue #67 is the record of this specification (task V1-T5).

Values that show "(first value)" or "(first target)" are not measured.
Change them when the camera geometry study (task V2-T6, issue #74), the infrared examination (task V3-T11, issue #134) and the first printed fixture give data.

In this document, "level" has one meaning only: the direction of the fixture +Z axis relative to the unit (glossary). "Horizontal" is the plane perpendicular to gravity. A "spirit level" is the bought part of section 10.

## 2. Status

**Status: draft, revision 3 (11 December 2026) with the addition of 14 December 2026.** The 3D model of the fixture is in [hardware/calibration-fixture](../../hardware/calibration-fixture/README.md) (task V3-T3, issue #77). The fixture is printed, and the bench trials of 28 December 2026 used it (issues #527, #530 and #535). No person measured the printed part. The fixture solver is in the package `flopshot.calibration.fixture_solver` (task V3-T4, issue #78).

| Revision | Date | Change |
| --- | --- | --- |
| 1 | 8 December 2026 | First version (task V1-T5, issue #67) |
| 2 | 8 December 2026 | The results of an independent review and the decisions of the owner of 8 December 2026 |
| 3 | 11 December 2026 | Design revision (issue #168) for the camera arrangement that the owner decided on 10 December 2026: σlat at 0.7 m rounds to 0.053 mm (section 5.3, camera geometry study item D5), requirement FX-1 (section 5.4), the camera assumptions and the placement (section 6.1), the measured state (section 5.4) and the acceptance conditions ([vision design](vision-design.md), section 9.13). The ball positions, the parts and the fixture solver do not change. |
| 3 (addition) | 14 December 2026 | The measured unit of the owner (issue #218): the values of the measured lens and camera arrangement next to the design values for requirement FX-1 (section 5.4) and for the fixture in the view (section 6.1). The requirement, the ball positions, the parts and the fixture solver do not change. Sections 5.3, 6.2, 6.3 and 6.4 were not calculated again. |
| - | 14 December 2026 | Stricter rule for `"absent"` in `fixture_presence` (issue #247, section 14.6): complete-image multi-ball check across the last 10 lit frames of each camera, merged-region multi-circle check, non-tee fixture ball check (`B2`, `B3`, `B4`), pre-lock frame isolation, and new-session policy. |
| - | 28 December 2026 | The ball finder of the fixture solver finds the real balls (issue #530, section 14.2, steps 2, 3 and 9): the split of the regions and the outline step, with the known limits. |
| - | 28 December 2026 | A fit for balls with marks and for the grey curve of the real cameras (issue #535, section 14.2, steps 3, 6, 9 and 10), with its uncertainty and the known limits. |

A short script (not in the repository) calculated the geometry numbers of revision 2. Appendix A gives the method and the results. The numbers of revision 3 come from the camera geometry study (`python -m flopshot.synth.study`, module `flopshot.synth.study.fixture`, the method of Appendix A.2; [camera geometry study](camera-geometry-study.md), section 14).

The owner made the range of the distance smaller: 0.5 m to 0.7 m (was 0.5 m to 1.0 m), because the horizontal launch angle does not meet its first target at 1.0 m. The calculations of this document use 0.5 m to 0.7 m. Since issue #693 the session calibration permits 0.50 m to 0.78 m from camera A (section 14.3).

The owner decided the camera arrangement on 10 December 2026 ([critical path](../../docs/critical-path.md), section 12): camera B is 0.25 m from camera A, and each camera is turned toward the other camera (11.8 degrees in the camera geometry study, the axes cross 0.60 m in front of the centre of the baseline). The camera bar of the merged enclosure version 1 (pull request #181) has a baseline of 200 mm; the camera bar for 0.25 m is revision 2 and later ([enclosure README](../../hardware/enclosure/README.md)). Section 6.1 gives the assumptions of revision 2 (b = 100 mm, parallel cameras) and the decided arrangement. The tables of sections 5.3, 5.4 and 6 that show b = 100 mm are the calculations of revision 2. They stay for comparison.

**Measured state (14 December 2026).** A first camera calibration of the cameras of the owner, in the printed camera bar of revision 2, with the 850 nm filters and the focus set, gave: a focal length of 1372.5 and 1371.6 pixels, an image centre that is 50 to 64 pixels from the centre of the sensor in x, a lens distortion of 73 to 138 pixels at the corners of the image, a baseline of 245.4 mm, and a turn of 11.7 and 10.7 degrees (issue #75; issue #219 has the values with all digits; [enclosure README](../../hardware/enclosure/README.md), section "Measured arrangement"). The camera geometry study calculated the numbers of this document that depend on the decided arrangement again with these values (issue #218; [camera geometry study](camera-geometry-study.md), sections 14 and 20; the tables are in `camera-geometry-study/measured/`).

- **Calculated again, the measured unit next to the design values:** the accuracy of the full fit and requirement FX-1 at 0.5 m, 0.6 m and 0.7 m (section 5.4), the fixture in the view of the two cameras, and the limits of the camera height and of the place of the unit (section 6.1). The centre error of the reference estimator on the rendered fixture is in section 5.4 ("How the tasks examine FX-1").
- **Not calculated again:** section 5.3 and the tables of section 5.4 for b = 100 mm, 60 mm and 150 mm (the assumptions of revision 2; a focal length of 1333.3 pixels), the placement window in pixels and the image sizes of section 6.2, section 6.3 (the camera positions of revision 2) and section 6.4 (the sights and the posts). The script of revision 2 is not in the repository (Appendix A), and these sections use parallel cameras with b = 100 mm. For the measured unit only the gap between two ball outlines is calculated (section 6.1).
- **Requirement FX-1 does not change** (0.239 pixel at 0.7 m). The measured unit gives 0.241 pixel. The decision is for the owner (study section 20.4).
- **Limit of the values.** The measured values are first values of a rough tool (`software/tools/bench`): one set of 20 pairs of frames, no uncertainty for the lens values. They are not the camera calibration of the app. The calculation uses the true lens of each camera: an error of the camera calibration is not in the numbers.

## 3. Summary

| Item | Value | Section |
| --- | --- | --- |
| Balls | Four golf balls, `B1` to `B4`, at three heights, not in one plane | 5 |
| Reference point | On the bottom plane of the base, directly below the centre of `B1` | 4 |
| Pointing feature | Sight line along the target line: a rear notch and a front blade, 202 mm apart. Also a long straight edge. | 9 |
| Spirit level | A pocket for a bought circular spirit level (owner decision) | 10 |
| Ball seat | Hole of 18.0 mm diameter with a chamfer. The ball touches the chamfer edge at a radius of 9.3 mm. The ball is bonded with adhesive. | 8 |
| Body | Matte black PLA or PETG with carbon-black pigment (first value) | 7 |
| Base | 210 mm x 140 mm x 8 mm. Height of the print 95.8 mm. One piece. | 11 |
| Printer bed | 220 mm x 220 mm or larger | 11 |
| Measurement | A 200 mm caliper and a height gauge (owner decision) | 12 |
| Fixture definition | JSON data with `fixture_id`, `spirit_level`, design positions and measured positions, in metres | 13 |
| Requirement FX-1 | The total error of the centre of a fixture ball is 0.239 pixel or less (1 sigma) at 0.7 m, with the decided arrangement (b = 0.25 m, cameras turned toward each other). The aim limits it. Revision 2: 0.19 pixel with b = 100 mm. | 5.4 |
| Accuracy of the fixture solver, decided arrangement (calculated, 1 sigma, 0.1 pixel centre error) | Aim 0.031 degrees at 0.5 m and 0.042 degrees at 0.7 m. Level 0.029 degrees and 0.039 degrees. Scale 0.026 % and 0.037 %. | 5.4 |
| Accuracy of the fixture solver, revision 2 (calculated, 1 sigma, 0.1 pixel centre error, baseline 100 mm) | Aim 0.034 degrees at 0.5 m and 0.045 degrees at 0.7 m. Level 0.030 degrees and 0.041 degrees. Scale 0.037 % and 0.052 %. | 5.4 |
| Pointing error of a person (estimate) | Approximately 0.4 degrees (1 sigma, first value), `pointing_sigma_deg`. The fixture solver cannot find this error. | 9.3 |

## 4. Fixture frame and reference point

[The coordinate frames document](vision-frames.md) (section 6) defines the fixture frame (`fixture`):

- The origin is the reference point.
- +X is along the sight line of the fixture (section 9.1), to the target. The user points the sight line at the target. Thus +X is the target line.
- +Z is up, perpendicular to the bottom plane of the base. The bottom plane of the base is the plane of the mat.
- +Y is to the left of the target line (right-handed axes). The unit is on the -Y side and looks to +Y.
- The data uses metres. The tables of this document use millimetres.

**Reference point.** The reference point is the point on the bottom plane of the base (Z = 0) directly below the centre of ball `B1`.
Thus `B1` takes the place of the ball of a shot.

How the user finds the reference point on the part:

- `B1` is directly above it. The user puts `B1` at the tee position.
- Two V-notches, one on the near edge and one on the far edge of the base, are at X = 0. The line between them goes through the reference point.
- The sight line (section 9) is in the plane Y = 0. It goes over `B1`.

Remove the tee before you put the fixture on the mat.
If you cannot remove the tee, put `B1` on the target line, 60 mm in front of the tee (to +X). Then the rear edge of the base is in front of the tee, and the base is flat on the mat.
Put the fixture on a flat part of the mat. Push the base down lightly, so that it is on the surface of the mat and not on the tips of the turf.

**Accuracy of the placement** (first values):

| Direction | Tolerance | Reason |
| --- | --- | --- |
| Across the target line (Y) | ±5 mm | The user points the sight line at the target from the position of `B1`. 5 mm across the line is an aim error of 0.07 degrees for a target at 4 m. |
| Along the target line (X) | ±100 mm | Each shot measures the position of its own ball (vision plan, section 4.3). The target frame of each shot has its origin at that ball. A position along the target line does not change the launch angles. |

The distance from the unit to the reference point is used for the range check (0.50 m to 0.78 m, section 14.3) and to show the tee position in the images.

**Measured frame.** The printed part is not exactly the model. For the measurement (section 12), the frame is defined from the balls:

- Z = 0 is the plane of the surface plate on which the base stands during the measurement.
- The origin is directly below the measured centre of `B1`.
- +X is the horizontal direction from the centre of `B1` to the centre of `B2`. Thus the measured `B2` has Y = 0.

The sight line can be at a small angle to the line from `B1` to `B2`: `aim_offset_deg`, positive when the sight line turns to +Y.
The tool that makes the fixture definition turns the measured positions by `aim_offset_deg` one time (section 12.2). It stores the positions in the fixture frame.
Thus `aim_offset_deg` in the fixture definition is information only. No later step turns the aim: not the fixture solver, not the analysis. Column 1 of `R_unit_fixture` is the sight line.
The aim of a session calibration is relative to the sight line of the fixture.
The analysis result gives the position of the ball before the impact also in the fixture frame (`ball_at_rest.position_fixture_m`, coordinate frames document, section 7).

## 5. Ball positions

### 5.1 Positions

Design positions of the ball centres in the fixture frame (first values):

| Ball | X (mm) | Y (mm) | Z (mm) | Row |
| --- | --- | --- | --- | --- |
| `B1` | 0.0 | 0.0 | 32.0 | Near row, on the target line, above the reference point |
| `B2` | 130.0 | 0.0 | 32.0 | Near row, on the target line |
| `B3` | 35.0 | 80.0 | 90.0 | Far row |
| `B4` | 95.0 | 80.0 | 115.0 | Far row |

- The balls are at three heights: 32 mm, 90 mm and 115 mm.
- No three balls are on one line. `B4` is 20.2 mm from the plane through `B1`, `B2` and `B3`. Thus the four balls are not in one plane.
- The near row is on the side of the unit (Y = 0). The far row is 80 mm farther from the unit (Y = 80 mm), and higher.
- The far row is higher than the near row. Thus the near row does not hide it (section 6.3).
- No ball is on the side of the unit (all the balls have Y ≥ 0). Thus no ball is much nearer to the unit than the reference point.

The owner made the range smaller (0.5 m to 0.7 m). The size of the fixture is set by the view at 0.5 m, and this does not change. The smaller range makes the ball images at the far end larger and the errors smaller (section 5.4). No number shows a problem with the four positions. Thus the positions do not change.

### 5.2 What each ball gives

| Ball or pair | What it gives |
| --- | --- |
| `B1` | The reference point (origin). The position of the ball of the shots. |
| `B1` and `B2` | The direction of the line from `B1` to `B2` in the image (130 mm along X). Its tilt up or down gives the level along the target line. The pair gives the scale along the image. |
| `B3` and `B4` (far row) | The far row is 80 mm deeper than the near row. When the fixture turns about Z, the far row moves to the left or to the right in the image, relative to the near row. Thus the far row gives the aim with the accuracy of the image position, not with the accuracy of the depth. The far row also gives the level across the target line: it moves up or down in the image when the fixture tilts about X. |
| Depth difference (near row to far row) | The disparity between camera A and camera B changes from the near row to the far row. This examines the scale of the depth, thus the position of camera B relative to camera A. |
| `B4` | `B4` is not in the plane of `B1`, `B2` and `B3`. Thus a mirror image of the fixture does not fit (section 5.5). The three heights examine the vertical scale. |
| Four balls, not three | Three balls give a fit with no redundancy. The fourth ball gives a residual that the solver examines (section 14). It also makes each ball different by its distances (section 5.5). |

Appendix A.4 gives the accuracy with one ball removed. Without the far-row depth offset (all balls at Y = 0), the turn about Z at 0.7 m has an error of 0.180 degrees, not 0.038 degrees.

### 5.3 Length, ball-centre accuracy and the accuracy of the aim and the level

These values come from the lens (interface constants):

- Focal length f = 4 mm / 3 micrometres = 1333.3 pixels.
- At 0.5 m, 1 pixel is 0.375 mm. At 0.6 m, 1 pixel is 0.450 mm. At 0.7 m, 1 pixel is 0.525 mm.
- Ball image radius: 56.9 pixels at 0.5 m, 47.4 pixels at 0.6 m, 40.7 pixels at 0.7 m.

Let σc be the error (1 sigma) of a ball centre in one image, in pixels. Let D be the distance, b the camera baseline and L the length between two balls along X.

- Position error across the line of sight: σlat = D × σc / f.
- Depth error from two cameras: σdepth = D² × √2 × σc / (f × b).
- Tilt of the line `B1`-`B2` up or down (from image positions): σ ≈ √2 × σlat / L.
- Turn of the line `B1`-`B2` about Z (from depth only): σ ≈ √2 × σdepth / L.

Example with σc = 0.1 pixel, b = 100 mm (the assumption of revision 2, section 6.1), L = 130 mm. The decided baseline of 0.25 m makes σdepth smaller; the far row (below) gives the aim in both cases:

| Distance | σlat | σdepth | Tilt from `B1`-`B2` | Turn from `B1`-`B2` (depth only) |
| --- | --- | --- | --- | --- |
| 0.5 m | 0.038 mm | 0.265 mm | 0.023 degrees | 0.165 degrees |
| 0.6 m | 0.045 mm | 0.382 mm | 0.028 degrees | 0.238 degrees |
| 0.7 m | 0.053 mm | 0.520 mm | 0.033 degrees | 0.324 degrees |

The depth error increases with D². Thus two balls along the target line alone do not give the aim to 0.1 degree. At 0.7 m that needs L = 420 mm. This is larger than the common view at 0.5 m (section 6.2) and larger than a printer bed.
The far row solves this problem: it gives the turn about Z from image positions (σlat), not from depth (σdepth).

### 5.4 Accuracy of the full fit and requirement FX-1

The fixture solver fits the known fixture (four balls) to the ball centres of the two cameras (section 14.2, step 7). The fit has seven unknowns: three angles, three positions and the scale. The script calculated the errors of this fit (Appendix A).
Camera A is on the perpendicular from the reference point, 0.10 m above the mat, and points at the centre of the fixture.
"Aim" is the error of the direction of the fixture +X axis. "Level" is the error of the direction of the fixture +Z axis. Values are 1 sigma, in degrees. "Scale" is the 1 sigma of `scale_error_ratio` (section 14.3).

Baseline b = 100 mm (assumption):

| Distance | σc (pixels) | Turn about Z | Tilt about Y | Tilt about X | Aim | Level | Distance error | Scale |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.5 m | 0.10 | 0.029 | 0.017 | 0.024 | 0.034 | 0.030 | 0.15 mm | 0.037 % |
| 0.5 m | 0.25 | 0.073 | 0.043 | 0.061 | 0.085 | 0.074 | 0.37 mm | 0.093 % |
| 0.5 m | 0.50 | 0.146 | 0.086 | 0.122 | 0.169 | 0.149 | 0.74 mm | 0.186 % |
| 0.6 m | 0.10 | 0.034 | 0.020 | 0.029 | 0.039 | 0.035 | 0.21 mm | 0.045 % |
| 0.6 m | 0.25 | 0.084 | 0.050 | 0.073 | 0.098 | 0.088 | 0.52 mm | 0.112 % |
| 0.6 m | 0.50 | 0.169 | 0.100 | 0.145 | 0.196 | 0.176 | 1.04 mm | 0.223 % |
| 0.7 m | 0.10 | 0.038 | 0.023 | 0.034 | 0.045 | 0.041 | 0.28 mm | 0.052 % |
| 0.7 m | 0.25 | 0.096 | 0.057 | 0.084 | 0.112 | 0.102 | 0.70 mm | 0.130 % |
| 0.7 m | 0.50 | 0.192 | 0.115 | 0.169 | 0.223 | 0.204 | 1.39 mm | 0.260 % |

Other baselines, at 0.7 m (aim / level / scale):

| σc (pixels) | b = 60 mm | b = 150 mm |
| --- | --- | --- |
| 0.10 | 0.045 / 0.041 / 0.074 % | 0.044 / 0.040 / 0.043 % |
| 0.25 | 0.112 / 0.102 / 0.184 % | 0.110 / 0.101 / 0.107 % |
| 0.50 | 0.225 / 0.205 / 0.368 % | 0.220 / 0.202 / 0.215 % |

The aim and the level almost do not change with the baseline, because the far row gives them from image positions. The scale error changes with the baseline.

**Decided arrangement (revision 3).** b = 0.25 m, each camera turned 11.8 degrees toward the other, level cameras 0.10 m above the mat, the placement of the camera geometry study (section 6.1). The same method (Appendix A.2, module `flopshot.synth.study.fixture`, [camera geometry study](camera-geometry-study.md), table `fixture_fx1`), σc = 0.1 pixel:

| Distance | Aim | Level | Scale | FX-1 | The check that limits FX-1 |
| --- | --- | --- | --- | --- | --- |
| 0.5 m | 0.031 degrees | 0.029 degrees | 0.026 % | 0.321 pixel | Aim |
| 0.7 m | 0.042 degrees | 0.039 degrees | 0.037 % | 0.239 pixel | Aim |

The fit is linear: the values are in proportion to σc. With the larger baseline the scale check is no longer the limit; the aim is the limit (study section 14.1). The same method gives the printed values of revision 2 for its own placement (0.192, 0.136 and 0.227 pixel: study, table `printed_check`).

**Measured unit (addition of 14 December 2026, issue #218).** The same method with the measured lens of each camera (with its distortion) and the measured camera arrangement (baseline 245.4 mm, camera A turned 11.7 degrees and camera B 10.7 degrees), at the placement of the study, σc = 0.1 pixel. The table gives the design value and the value of the measured unit (study section 14.1, table `fixture_fx1` of the folders `camera-geometry-study/design-unit` and `camera-geometry-study/measured`; the design values at 0.5 m and 0.7 m are those of the table above):

| Distance | Aim, design / measured | Level, design / measured | Scale, design / measured | Distance error, design / measured | FX-1, design / measured | The check that limits FX-1 |
| --- | --- | --- | --- | --- | --- | --- |
| 0.5 m | 0.031 / 0.031 degrees | 0.029 / 0.029 degrees | 0.026 / 0.028 % | 0.14 / 0.15 mm | 0.321 / 0.321 pixel | Aim (the two units) |
| 0.6 m | 0.037 / 0.036 degrees | 0.034 / 0.034 degrees | 0.032 / 0.033 % | 0.20 / 0.20 mm | 0.273 / 0.275 pixel | Aim (the two units) |
| 0.7 m | 0.042 / 0.042 degrees | 0.039 / 0.039 degrees | 0.037 / 0.039 % | 0.27 / 0.27 mm | 0.239 / 0.241 pixel | Aim (the two units) |

- For the measured unit the same method gives FX-1 = 0.241 pixel at 0.7 m, 0.275 pixel at 0.6 m and 0.321 pixel at 0.5 m. The difference from the design is less than 1 %. The aim is the limit at each distance.
- The measured values are first values of a rough tool (one set of 20 pairs). The requirement below does not change.

**Requirement FX-1 (first target).** The total error of the centre of a fixture ball in one image is **0.239 pixel or less (1 sigma) at 0.7 m**, with the decided arrangement. Revision 2 had 0.19 pixel for b = 100 mm.

- "Total" includes the sensor noise and the systematic part: the seat edge, the light from one side, the dimples and the model of the sphere image (section 14.2, step 3).
- The limits of section 14.3 set FX-1. For the decided arrangement the aim gives the smallest value (the table above). Revision 2, b = 100 mm: for no warning at 0.7 m, the aim and the level must be 0.1 degree or less: σc ≤ 0.224 pixel (aim) and σc ≤ 0.245 pixel (level). The scale check must find a scale error of 0.5 %: 3 × the scale uncertainty must be 0.3 % or less, thus σc ≤ 0.192 pixel. The scale check gives the smallest value.
- FX-1 depends on the baseline because of the scale check: 0.136 pixel at 0.7 m for b = 60 mm, 0.227 pixel for b = 150 mm (revision 2). From approximately b = 150 mm the aim is the limit, and FX-1 changes little with the baseline (study, table `fixture_fx1`: 0.233 to 0.240 pixel for 0.15 m to 0.30 m). The study calculated FX-1 again for the decided arrangement (the table above). If the real arrangement or placement is different, calculate it again with the same module.
- FX-1 is a requirement for the fixture solver and its fit of the sphere outline (section 14.2). It is not an assumption. The other vision documents refer to "requirement FX-1" and do not repeat the number.
- A moving ball image (one flash) is a different case. The vision design uses a design value of 0.25 pixel for it.
- The measured unit of the owner gives 0.241 pixel at 0.7 m (the table above). The requirement stays 0.239 pixel: it is the more strict value, and the measured values are first values. A change is a decision of the owner (study section 20.4).

**The mean of many frames.** The fixture does not move. Thus the mean of N calibration frames decreases only the sensor noise (by √N). The errors from the seat edge, the light from one side and the dimples are the same in each frame. They do not decrease. The fixture solver uses this rule (section 14.2, step 10).

**What occurs when FX-1 is not satisfied** (limits of section 14.3, b = 100 mm, revision 2; for the decided arrangement multiply the values of the table above by σc / 0.1 pixel):

| σc | 0.5 m | 0.6 m | 0.7 m |
| --- | --- | --- | --- |
| 0.10 pixel | Pass | Pass | Pass |
| 0.25 pixel (the design value of a moving ball) | Pass | Pass. Scale check weak (`scale_check_weak`: 3 × 0.112 % = 0.34 %). | Warning: aim 0.112 degrees, level 0.102 degrees (`accuracy_below_target`). Scale check weak. |
| 0.50 pixel | Warning: aim 0.169 degrees, level 0.149 degrees. Scale check weak. | Fail: level 0.176 degrees (`uncertainty_high`). | Fail: level 0.204 degrees (`uncertainty_high`). |

- A warning: the app uses the result and shows the reasons. The analysis sets the quality flag `calibration_scale_warning` when the scale check is weak (section 14.4).
- A fail: the app does not use the result. The app tells the user: "Calibration not accurate. Move the unit nearer to the ball (0.5 m to 0.6 m), or do the camera calibration again."

**How the tasks examine FX-1:**

- Task V2-T6 (#74), done: the study rendered the fixture with the decided arrangement, the seat, the light from one side and the lens blur. Its reference estimator gives a total error of 0.546 pixel at 0.7 m (0.94 to 0.96 pixel at 0.5 m), systematic: the mean of 8 frames does not decrease it. **It does not meet FX-1** (study section 9.3, table `fixture_rendered`). The aim and level errors that it gives are 0.18 to 0.31 degrees.
- Issue #218, done: the same rendered fixture with the measured lens and camera arrangement (study section 9.6.2, table `fixture_rendered` of the folder `camera-geometry-study/measured`). The reference estimator gives a total error of 0.646 pixel at 0.7 m with the strobe of the study (design 0.546 pixel) and 0.346 pixel with the strobe of the enclosure (design 0.590 pixel); at 0.5 m, 1.013 pixel and 0.914 pixel (8 frames). **It does not meet FX-1 with the measured lens.** The aim and level errors that it gives are 0.10 to 0.19 degrees. A part of the error is the shape of the outline: with the lens distortion the outline of a ball image is not a circle, and a circle fit without the sector of the seat has a centre error of up to approximately 1 pixel (study section 9.6.3). The fixture solver must fit the outline with the lens of the camera. The first detector was not measured on these images.
- Task V4-T1 (#83), done: the first detector gives 0.102 pixel at 0.7 m and 0.075 pixel at 0.5 m on synthetic calibration frames ([vision design](vision-design.md), section 7.3), but with the default rig of `flopshot.synth` (b = 0.10 m, parallel cameras), not with the decided arrangement and not on the study images.
- Task V3-T4 (#78), done: the outline fit of the fixture solver (section 14.2, `flopshot.calibration.fixture_solver`). Its error on the rendered fixture frames of the study is not measured (section 20).
- Issue #188: the measurement of the first detector on the rendered fixture frames of the study.
- The acceptance conditions AC3 and AC4 of [the vision design](vision-design.md), section 9.13, apply to the detector and to the fixture solver on the same images: the rendered fixture frames of the study (`step_fixture` of `python -m flopshot.synth.study`, 0.5 m, 0.6 m and 0.7 m, three placements, 1 and 8 frames). The limit: FX-1 (0.239 pixel at 0.7 m), and the aim, the level and the scale within the limits of section 14.3.
- Task V12-T2 (#120) does the session calibration many times on real images. The spread of `scale_error_ratio` and the residuals of the distances against the measured part give the real total σc.

These values do not include the errors of the camera calibration and of the measured positions. They are the errors that the ball centres cause. Section 12.3 gives the error budget of the measured positions.

### 5.5 Arrangement that is not symmetric

The distances between the balls (design values):

| Pair | Distance (mm) |
| --- | --- |
| `B3`-`B4` | 65.00 |
| `B1`-`B3` | 104.83 |
| `B2`-`B4` | 120.47 |
| `B1`-`B2` | 130.00 |
| `B2`-`B3` | 137.07 |
| `B1`-`B4` | 149.38 |

- The six distances are all different. The smallest difference between two distances is 7.07 mm.
- A rotation or a mirror of the arrangement that gives the same set of distances is a change of the ball names that keeps each distance. The script examined all 23 changes of the names of four balls (all the permutations except the identity). Each change of the ball names changes one or more distances by 15.65 mm or more. Thus no rotation and no mirror of the arrangement gives the same distances with different balls.
- For the match of the names (section 14.2, step 5) the RMS of the six differences is important. The smallest RMS difference of a different order of the names is 11.49 mm. After the best scale factor is applied to the distances, it is 11.48 mm.
- A mirror image of the full fixture has the same distances with the same names. The sign of the volume tells it: (B2 − B1) × (B3 − B1) · (B4 − B1) = +260 000 mm³ for the design. A mirror image gives a negative value. The fixture solver examines this sign (section 14.2, step 6). It cannot make this check with three balls, because three balls are always in one plane.
- Thus the solver finds the name of each ball from its distances, and the direction of the fixture from the names. It cannot read the direction incorrectly.

## 6. View of the two cameras

### 6.1 Assumptions for the cameras

**Decided arrangement (revision 3).** The owner decided the arrangement on 10 December 2026. The camera geometry study (task V2-T6) gives these values ([camera geometry study](camera-geometry-study.md), sections 6, 13 and 14):

- Camera B is 0.25 m from camera A, toward the target. The baseline is horizontal and approximately along the target line. Because camera A is turned toward camera B, the baseline is not along the X axis of camera A: camera B is at approximately 0.245 m along X and 0.051 m along Z of camera frame A (`profiles.unit(PROFILES["study"], d)` of `flopshot.synth.sets.profiles`, `t_unit_cam_b` = (0.2447, 0, 0.0510) m at each distance d).
- Each camera is turned 11.8 degrees toward the other camera. The two optical axes cross 0.60 m in front of the centre of the baseline. The optical axes do not point at the fixture: the view is centred on the shot.
- The cameras are level, 0.10 m above the mat (first value, study requirement E4).
- The user puts the unit so that the tee (the reference point) is 0.08 m from the left edge of the common view (study assumption S3). Then camera A is 0.020 m (at 0.5 m), 0.046 m (at 0.6 m) and 0.070 m (at 0.7 m) in front of the reference point along the target line (study section 6.2).
- The distance from camera A to the reference point is 0.5 m to 0.7 m (no change). This is the range of the calculation; the permitted range is 0.50 m to 0.78 m (section 14.3).

What the study found for the fixture in the view of the decided arrangement (study section 14.2, table `fixture_view`):

- With a camera height of 0.05 m and 0.10 m, the four balls are fully in the two images at 0.5 m, 0.6 m and 0.7 m, at the nominal place of the unit and with the unit 0.10 m away from the target along the target line. For these placements, the smallest gap between two ball outlines is 0.866 to 1.017 times the radius (table `fixture_view`, column `min_gap_ratio`; the requirement of section 6.3 is 0.20).
- **The camera height is limited.** With level cameras 0.20 m or more above the mat, `B1` and `B2` are below the bottom of the image at 0.5 m and 0.6 m. At 0.7 m, 0.20 m passes and 0.30 m fails. Revision 2 permitted 0 m to 0.30 m.
- **The place of the unit toward the target is limited.** With the unit 0.10 m toward the target from its nominal place, the fixture is at the left edge of the common view and is not fully in the two images, at all three distances.
- The study did not calculate a placement window in pixels (section 6.2) or the gaps of section 6.4 (the sights and the posts) for the decided arrangement. These stay open (section 20).

**Measured unit (addition of 14 December 2026, issue #218).** The study calculated the fixture in the view again with the measured lenses and the measured camera arrangement (study section 14.2; tables `fixture_view` and `fixture_limits` of the folders `camera-geometry-study/measured` and `camera-geometry-study/design-unit`). The design values of the first table are those of the committed table `fixture_view`; the design values of the second table are only in `design-unit`.

- The measured unit: camera B is at (0.2404, −0.0025, 0.0496) m in camera frame A (design (0.2447, 0, 0.0510) m). The two optical axes cross 0.62 m in front of the baseline.
- With the same rule for the tee (0.08 m from the left edge of the common view), camera A of the measured unit is 0.052 m (at 0.5 m), 0.087 m (at 0.6 m) and 0.118 m (at 0.7 m) in front of the reference point along the target line (design 0.020 m, 0.0455 m and 0.070 m).
- Each ball image has the true outline in the raw image (with the lens distortion).

The four balls in the two images. The number is the smallest distance of a ball outline from the edge of an image, in pixels (negative: a ball is not fully in an image). Design / measured unit:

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

- Each case has the same result for the design and for the measured unit. The two statements above stay true: the camera height is limited, and the place of the unit toward the target is limited.
- At the nominal place and a camera height of 0.10 m, the smallest gap between two ball outlines is 0.86 to 0.87 times the radius for the measured unit (design 0.91 to 0.93). For the placements of the table that have all balls in the view it is 0.80 to 1.00 (design 0.87 to 1.02). The requirement of section 6.3 is 0.20.

The limits on a grid of 0.01 m (table `fixture_limits`): the interval in which the four balls are fully in the two images. The camera height is at the nominal place of the unit. The place of the unit along the target line is at the camera height of 0.10 m; toward the target is positive. A value of 0.00 m or −0.30 m is the end of the grid.

| Distance | Camera height, design | Camera height, measured unit | Unit along the target line, design | Unit along the target line, measured unit | Smallest gap ratio in these intervals, design / measured |
| --- | --- | --- | --- | --- | --- |
| 0.5 m | 0.00 m to 0.14 m | 0.00 m to 0.16 m | −0.20 m to +0.07 m | −0.22 m to +0.07 m | 0.82 / 0.73 |
| 0.6 m | 0.00 m to 0.17 m | 0.00 m to 0.19 m | −0.27 m to +0.07 m | −0.30 m to +0.07 m | 0.84 / 0.75 |
| 0.7 m | 0.00 m to 0.20 m | 0.00 m to 0.22 m | −0.30 m to +0.07 m | −0.30 m to +0.07 m | 0.86 / 0.78 |

- **Camera height (level cameras):** 0.16 m or less at 0.5 m, 0.19 m or less at 0.6 m and 0.22 m or less at 0.7 m for the measured unit. The design gives 0.02 m less at each distance.
- **Place of the unit toward the target:** 0.07 m or less from the nominal place, for the design and for the measured unit, at the three distances. Away from the target: 0.22 m at 0.5 m (design 0.20 m), and 0.30 m or more at 0.6 m and 0.7 m.
- These limits are for the fixture only. They are first values for one camera height or one place at a time (the study did not examine the two together on the grid of 0.01 m).
- Not calculated for the measured unit: the placement window in pixels (section 6.2), the camera positions of section 6.3, and the gaps of the sights and the posts (section 6.4). They stay open (section 20).

**The placement limit of revision 2 stays as the first value:** camera A 0.20 m behind to 0.20 m in front of the reference point. The shot sets use it (the set `club-cover` puts camera A 0.20 m behind the reference point, [vision plan](vision-plan.md), section 4.8.1). For the decided arrangement the study shows a narrower limit toward the target (above). A calculation of the full limit for the decided arrangement replaces this value later.

**What does not change:** the positions of the four balls (section 5.1), the size of the fixture, the parts and the seats (sections 7 to 11), the measurement (section 12), the fixture definition data (section 13) and the steps of the fixture solver (section 14). All four balls are in the common view with a large gap (study section 14.3).

**Assumptions of revision 2.** The script of Appendix A used these assumptions. The numbers of sections 5.3, 5.4 (the tables with b = 100 mm), 6.2, 6.3, 6.4 and 12.3 come from them:

- Pinhole cameras with no lens distortion, 1280 x 800 pixels, f = 1333.3 pixels.
- Camera B is at the baseline b from camera A, along the X axis of camera A (thus approximately along the target line). The two optical axes are parallel.
- **Assumption: b = 100 mm.** The script also examined b = 60 mm and b = 150 mm.
- The optical axes point at the centre of the fixture, the point (65, 40, 65) mm. The shots need the view at the tee, thus the fixture is near the centre of the view.
- The camera height above the mat is 0 m to 0.30 m.
- **Assumption (and requirement for the setup, first value):** camera A is 0.20 m behind to 0.20 m in front of the reference point, along the target line.
- The distance from camera A to the reference point is 0.5 m to 0.7 m (the range of the calculation; permitted: 0.50 m to 0.78 m, section 14.3).

### 6.2 The fixture in the common view

The numbers of this section are those of revision 2 (parallel cameras, b = 100 mm, f = 1333.3 pixels, no lens distortion). They were not calculated again for the decided arrangement or for the measured unit (section 6.1).

One camera sees approximately 0.48 m x 0.30 m at 0.5 m and 0.67 m x 0.42 m at 0.7 m. With parallel axes, the common view of the two cameras is smaller by the baseline:

| Depth | One camera | Common view (b = 100 mm) |
| --- | --- | --- |
| 0.5 m | 480 mm x 300 mm | 380 mm x 300 mm |
| 0.6 m | 576 mm x 360 mm | 476 mm x 360 mm |
| 0.7 m | 672 mm x 420 mm | 572 mm x 420 mm |
| 0.8 m (far row at 0.7 m) | 768 mm x 480 mm | 668 mm x 480 mm |

The balls of the fixture fill this part of the image (outline of all the balls, camera A on the perpendicular, 0.10 m above the mat, b = 100 mm):

| Distance | One camera (width x height) | Both cameras together (width) | Free width | Free height |
| --- | --- | --- | --- | --- |
| 0.5 m | 461 x 327 pixels | 733 pixels of 1280 | 547 pixels | 473 pixels |
| 0.6 m | 384 x 273 pixels | 610 pixels of 1280 | 670 pixels | 527 pixels |
| 0.7 m | 329 x 234 pixels | 522 pixels of 1280 | 758 pixels | 566 pixels |

With b = 150 mm, the two cameras together need 870 pixels at 0.5 m. With b = 60 mm, 624 pixels. Thus the fixture is fully in the view of the two cameras at 0.5 m for all three baselines.

**Placement window** (requirement for the setup, first value, b = 100 mm): the centre of the fixture must be in this area around the centre of the common view:

| Distance | Horizontal | Vertical |
| --- | --- | --- |
| 0.5 m | ±270 pixels (approximately ±100 mm) | ±230 pixels (approximately ±88 mm) |
| 0.7 m | ±379 pixels (approximately ±199 mm) | ±283 pixels (approximately ±149 mm) |

The pages of the app with the pictures of the cameras do not show the outline of the fixture. If a ball is not fully in the image of each camera, the fixture solver stops with the reason `ball_missing` (section 14.3).

The ball images of the near row have a radius of approximately 57 pixels at 0.5 m. The far row at 0.7 m is at a depth of approximately 0.78 m: its ball images have a radius of approximately 36 pixels. The two values are inside the radius range of the fixture solver.

**Radius range of the ball images** (first values; decided by the owner, 21 December 2026, issue #330). The range comes from the depth limits of a ball, 0.40 m (`PAIR_DEPTH_MIN_M`) and 0.90 m (`PAIR_DEPTH_MAX_M`), with a margin:

- Smallest radius: 0.65 × `fx` × `R` / 0.90 m.
- Largest radius: 1.35 × `fx` × `R` / 0.40 m.

`fx` is the focal length of the camera calibration of each camera, and `R` = 21.335 mm is the ball radius. With the nominal focal length (1333.3 pixels), the range is 20.5 to 96.0 pixels. The range is wider than the ball images at the permitted distances. Thus the fixture solver can also find a fixture that is outside the permitted distance, and tell it with the reason `distance_out_of_range` (section 14.3).

### 6.3 No ball hides a different ball

The unit is on the -Y side and looks to +Y. A ball that is nearer to the unit can hide a ball that is farther.

- The far row is 80 mm farther and 58 mm to 83 mm higher than the near row. The bottom of the far-row balls (68.7 mm) is above the top of the near-row balls (53.3 mm). Thus the near row cannot hide the far row when the camera is at the height of the mat or higher.
- The script examined the camera positions of section 6.1 (distances 0.5 m to 0.7 m in steps of 0.025 m, camera A in steps of 0.01 m along the target line, camera heights in steps of 0.025 m), with b = 60 mm, 100 mm and 150 mm, for the two cameras.
- Result: the smallest gap between the outlines of two ball images is 13.0 pixels (0.27 times the ball radius), for `B1` and `B3`. This is at 0.5 m, with camera A 0.20 m behind the reference point at the height of the mat. The result is the same for the three baselines.
- If camera A can be 0.25 m from the reference point along the target line, the smallest gap is 12.0 pixels (0.25 times the radius) for b = 100 mm and 11.5 pixels (0.24 times the radius) for b = 60 mm. For b = 150 mm it is 8.3 pixels (0.14 times the radius), for `B3` and `B4`, with camera B 0.40 m in front of the reference point and 0.30 m above the mat. This is the reason for the setup requirement of section 6.1.
- Requirement (first value): the gap between two ball images is 0.20 times the ball radius or more. The fixture solver must separate two ball images with this gap.

### 6.4 Parts of the fixture in front of a ball

The dark parts of the fixture must not hide a part of the outline of a ball. The script examined the sights and the posts of the far row, with the camera positions of section 6.3 (camera A within 0.20 m). It counted only the parts that are nearer to the camera than the ball.

| Ball | Part | Smallest gap to the ball outline (b = 60 / 100 / 150 mm) |
| --- | --- | --- |
| `B2` | Front sight | 32.1 / 26.7 / 19.8 pixels (0.49 / 0.41 / 0.30 times the radius) |
| `B1` | Rear sight | 21.5 pixels (0.36 times the radius) for the three baselines |
| `B3` | Rear sight | 36.8 pixels (0.76 times the radius) |
| `B3` | Post of `B4` | 53.5 / 47.8 / 40.8 pixels (0.94 / 0.84 / 0.72 times the radius) |

The post under a ball hides the bottom of that ball. Section 8.2 gives this effect.

## 7. Material, colour and the detector

The cameras see only strobe light through the 850 nm filters. A calibration frame can include the light of more than one calibration flash (task V3-T9). The fixture body gets this light too.

### 7.1 Body

- The body must be dark at 850 nm. Thus the balls are the only bright objects of the fixture.
- Recommendation (first value): matte black PLA or PETG with carbon-black pigment. Carbon black absorbs near-infrared light.
- Do not use white, grey or coloured filament, transparent filament, "silk" or glossy filament, or filament that shines in the dark.
- Some black plastics have a dye that lets near-infrared light through or reflects it. These plastics can be bright in the images. The datasheet of a filament usually does not give the reflection at 850 nm. Thus examine the filament (item below).
- Requirement (first target): in a calibration frame, each part of the body is 20 grey values or less above the background. The threshold of the first detector is the background plus 40 grey values (vision design, section 7.3). Thus the body stays below the threshold with a margin. No part of the body is saturated.

**Item to examine (task V3-T11, issue #134):** record a printed sample of the selected filament next to a golf ball with the 850 nm lamp, through the filter. Give the grey values of the sample, of the background and of the ball. If the body is too bright, select a different filament or paint the body with a matte black paint that is dark at 850 nm. Then examine it again.

### 7.2 No part that looks like a ball

- The fixture has no round hole, round boss or round edge with a diameter of 20 mm to 80 mm that the cameras can see, except the seats under the balls.
- The seats are under the balls (section 8). The posts are cylinders. From the side, a cylinder shows as a rectangle, not as a circle.
- The sights are thin plates (section 9). They are 13 mm or more from the nearest ball in X.
- The spirit level (section 10) has a diameter of 16 mm or less. It is in the base, at the near edge, between `B1` and `B2` in X.
- Letters and marks on the body are engraved 0.6 mm deep, not printed in a different colour.

### 7.3 Balls

- Use four new white golf balls of one model. Do not use balls with a colour, a matte coloured paint or large printed patterns.
- Turn the logo and the number of each ball to +Y and up (away from the unit) before you bond it. A dark mark can cut the image of a ball (vision plan, section 7).
- Do not use marked balls (the balls for the spin) in the fixture.

## 8. Ball seats

### 8.1 Seat

Each ball sits in a seat: a hole with a chamfer at its top edge. The ball touches the outer edge of the chamfer, on a full circle (the contact circle).

| Item | Value |
| --- | --- |
| Hole | 18.0 mm diameter, 4.0 mm deep |
| Chamfer at the top edge of the hole | 0.3 mm x 45 degrees |
| Contact circle | The outer edge of the chamfer, in the top face: radius rc = 9.3 mm |
| Height of the ball centre above the top face | √(R² − rc²) = 19.20 mm for R = 21.335 mm |
| Outer diameter of the seat (post or pedestal) | 22.0 mm |
| Space under the ball inside the hole | 2 mm or more |
| Top face of the seat, `B1` and `B2` | Z = 12.80 mm (on a pedestal on the base) |
| Top face of the seat, `B3` | Z = 70.80 mm (top of a post) |
| Top face of the seat, `B4` | Z = 95.80 mm (top of a post) |

How the seat makes the centre independent of the ball diameter:

- The contact circle is a circle. Thus the centre of the ball is always on the axis of the hole. X and Y of the centre do not change with the diameter.
- Z of the centre changes with the diameter: dZ/dR = R / √(R² − rc²) = 1.111. A ball that is 0.1 mm larger in diameter has its centre 0.056 mm higher.
- A golf ball has a minimum diameter of 42.67 mm and no maximum. The user measures the diameter of each ball and the height of each ball (section 12). Thus the measured positions include this change.
- A smaller contact circle decreases dZ/dR, but holds the ball less well. A larger one hides more of the ball (section 8.2). The radius of 9.3 mm is a compromise (first value).

### 8.2 The seat hides the bottom of the ball

The bottom of the ball is in the hole, below the top face of the seat. The seat hides this part of the outline of the ball.

- For a camera at the height of the ball, the hidden arc is approximately 52 degrees.
- For a camera 20 degrees above the ball, it is approximately 33 degrees.
- For a camera below the ball, the side of the post also hides the outline. The hidden arc is then larger. A camera near the mat is below `B4`.

The hidden arc is at the bottom of the ball in the fixture (the -Z direction of the fixture), not at the bottom of the image. The first detector would use the edge between the ball and the dark seat in its circle fit. Thus the fixture solver does its own fit of the sphere outline (section 14.2, steps 2 and 3). It calculates the part of the outline that the seat hides from the projected seat, with a margin.

### 8.3 How the ball stays in the seat

- Bond the ball to the seat with adhesive. Use a two-part epoxy adhesive (first value). Apply a small quantity on the chamfer. Put the ball in the seat, and push it down while the adhesive cures.
- The adhesive must not come above the top face. Thus the outline of the ball stays clean.
- Do not move the balls after the measurement. If you remove or replace a ball, measure the fixture again and give it a new `fixture_id` (section 13).

## 9. Pointing feature

### 9.1 Sight line

The sight line is the primary pointing feature. It is in the plane Y = 0. The design puts it on the line from `B1` to `B2`. It defines +X of the fixture frame (section 4).

| Part | Position | Dimensions |
| --- | --- | --- |
| Rear sight | Plate at X = -36 mm (from -37.5 mm to -34.5 mm), Y from -5 mm to +5 mm, from the base to Z = 66 mm | Rectangular notch at the top: 2.0 mm wide, 4.0 mm deep. Bottom of the notch at Z = 62.0 mm, centred on Y = 0. |
| Front sight | Plate at X = 166 mm (from 164.5 mm to 167.5 mm), Y from -5 mm to +5 mm, from the base to Z = 56 mm, then a blade to Z = 62.0 mm | Blade: 1.6 mm wide, centred on Y = 0. Top of the blade at Z = 62.0 mm. |
| Length of the sight line | 202 mm | |

- The sight line is at Z = 62 mm. The tops of `B1` and `B2` are at Z = 53.3 mm. Thus the near row does not hide the front sight.
- The sights are below the far row (bottom of `B3` at 68.7 mm). Section 6.4 gives the gaps.

How the user points the fixture:

1. Put the fixture on the mat with `B1` at the tee position and the far row away from the unit.
2. Go behind the fixture (on the -X side, opposite the target). Put your eye 300 mm or more behind the rear sight, at the height of the sight line.
3. Look through the notch of the rear sight. Turn the fixture about `B1` until the blade of the front sight is in the centre of the notch, and the target is immediately above the blade.
4. Release the fixture with care. Look again.

You can also look along the sight line with the camera of a phone, held behind the rear sight. Then your head is not near the mat.

The target is the point on the screen of the simulator that gives the target line. The simulator software sets this point. The user must know it.

### 9.2 Long edge

The near edge of the base (Y = -30 mm) is a straight edge of 210 mm, parallel to the sight line.
The user can put an alignment stick or a straight board along this edge. Then the user aligns the stick with the target.
The edge is parallel to the target line and 30 mm to the right of it. Thus a stick along the edge must point at a point 30 mm to the right of the target.
If the user points the stick at the target itself, the error is 30 mm divided by the distance to the target (0.43 degrees at 4 m).
The long edge is less accurate than the sight line. Use the sight line.

### 9.3 Estimate of the pointing error

The aim of a session calibration is relative to the sight line of the fixture.
The fixture solver gives the direction of the fixture. It cannot find if the user pointed the fixture incorrectly. This error goes into the horizontal launch angle of each shot of the session (vision plan, section 7).

| Cause | Estimate (first value) |
| --- | --- |
| The blade is not in the centre of the notch (0.3 mm over 202 mm) | 0.09 degrees |
| The fixture moves when the user releases it (0.2 mm at each end, 210 mm) | 0.11 degrees |
| The sights and the seats of `B1` and `B2` are not on one line (tolerance of section 11.2, root sum square) | 0.07 degrees (0.14 degrees worst case) |
| `B1` is not on the target line (5 mm, section 4, target at 4 m) | 0.07 degrees |
| The user does not know the target point exactly (25 mm at 4 m) | 0.36 degrees |
| Total (root sum square) | Approximately 0.4 degrees |

- The session calibration records this estimate as `pointing_sigma_deg` = 0.4 (first value, section 14.5).
- The pointing error is an offset that is constant for all the shots of a session. It is not a random error of a shot. Thus the uncertainty of the horizontal launch angle of a shot does not include it. The analysis result carries `pointing_sigma_deg` apart (vision design).
- The largest cause is not the fixture: it is the target point on the screen. No person measured these values. Task V12-T1 can measure the pointing error with real users (repeat the pointing ten times and compare the aims).

## 10. Spirit level

**Owner decision (8 December 2026):** the fixture has a spirit level. The base has a pocket for a bought circular spirit level (bull's-eye level). The app does not read the spirit level. The app asks the user.

Reason:

- The fixture gives the plane of the mat, not the horizontal plane. The level of a session calibration is the direction of the fixture +Z axis. It is the vertical direction only if the base is horizontal (glossary).
- If the mat is not horizontal, the vertical launch angle has an offset. A mat slope of 1 degree gives 1.00 degree in the vertical launch angle (coordinate frames document, section 6.4).
- FlopShot has no other reference for the horizontal plane. The board has no accelerometer.
- A circular spirit level shows a tilt of the mat in the two directions. With a vial of 30 arc minutes for 2 mm, a person sees a tilt of approximately 0.25 degrees (first value; get the sensitivity from the datasheet of the vial that you buy).

| Item | Value |
| --- | --- |
| Pocket | Diameter to suit the vial (14 mm to 16 mm), depth to suit the vial |
| Position | Centre at X = 65 mm, Y = -18 mm (near edge, between `B1` and `B2`) |
| Top of the vial | Not higher than Z = 14 mm |

How the app uses the answer of the user:

| Case | `level_reference` (section 14.5) | Effect |
| --- | --- | --- |
| The fixture definition has `spirit_level` true. The user confirms that the spirit level shows level after an adjustment of the mat (for example with thin plates under the mat). | `"spirit_level_adjusted"` | The level is the vertical direction, within the resolution of the spirit level (approximately 0.25 degrees, first value). |
| The fixture definition has `spirit_level` true. The user does not confirm. | `"mat"` | The level is perpendicular to the mat. The analysis sets the quality flag `level_not_confirmed` (vision design). |
| The fixture definition has `spirit_level` false. The app does not ask. | `"mat"` | As above. |
| Not known (for example an old record) | `null` | As above. |

The resolution of the spirit level (approximately 0.25 degrees) is more than the limit of the fixture solver for the level (section 14.3). Thus `"spirit_level_adjusted"` tells that the mat is horizontal within approximately 0.25 degrees. It does not make the level more accurate than that.

The vial is clear plastic with liquid. It can reflect the strobe light.
**Item to examine (task V3-T11):** record the vial in the infrared images. If it shows as a bright spot near a ball image, move the pocket or cover the vial during the calibration flashes.

## 11. Part dimensions, tolerances and print

### 11.1 Base and features

| Feature | Dimensions (mm, fixture frame) |
| --- | --- |
| Base | Rectangle X from -40 to +170, Y from -30 to +110 (210 x 140). Thickness 8.0 (Z from 0 to 8). Corner radius 5. Bottom face flat. |
| Pedestal of `B1` | Cylinder, diameter 22.0, axis at X = 0, Y = 0, from Z = 8 to the top face at Z = 12.80 |
| Pedestal of `B2` | Cylinder, diameter 22.0, axis at X = 130, Y = 0, from Z = 8 to Z = 12.80 |
| Post of `B3` | Cylinder, diameter 22.0, axis at X = 35, Y = 80, from Z = 8 to Z = 70.80. Fillet radius 4 at the base. |
| Post of `B4` | Cylinder, diameter 22.0, axis at X = 95, Y = 80, from Z = 8 to Z = 95.80. Fillet radius 4 at the base. |
| Seat (each pedestal and post) | Hole of 18.0 diameter in the top face, 4.0 deep, with the chamfer of section 8.1 |
| Rear sight | Section 9.1 |
| Front sight | Section 9.1 |
| V-notches for the reference point | Two V-notches at X = 0: in the near edge (Y = -30) and in the far edge (Y = +110). 90 degrees, 2.0 deep. |
| Pocket for the spirit level | Section 10 |
| Engraved marks, 0.6 deep | "B1" to "B4" near each seat. An arrow with the word "TARGET" along +X. The word "UNIT SIDE" along the near edge. The `fixture_id` (written by the user with a marker, or engraved). |

Height of the print without the balls: 95.8 mm (post of `B4`). Height with the balls: 136.3 mm.

The ball centres are at the positions of section 5.1 when R = 21.335 mm.

### 11.2 Tolerances of the printed part

The user measures the ball positions after the print (section 12). Thus the ball positions need only a coarse tolerance. The features that the user does not measure need a fine tolerance.

| Feature | Tolerance (first value) | Why |
| --- | --- | --- |
| Positions of the seats in X, Y and Z | ±0.5 mm | Measured after the print. The tolerance keeps the gaps of sections 6.3 and 6.4. |
| Lateral position (Y) of the seats of `B1` and `B2`, the notch of the rear sight and the blade of the front sight, relative to one straight line | ±0.1 mm | These four features give the sight line relative to the line `B1`-`B2`. ±0.1 mm gives 0.07 degrees (root sum square) and 0.14 degrees worst case. If task V3-T3 gives a method to measure `aim_offset_deg`, the measurement removes this error. |
| Width of the notch and of the blade | ±0.1 mm | Pointing accuracy |
| Near edge: straightness, and parallel to the sight line | 0.2 mm over 210 mm (0.05 degrees) | Not measured |
| Bottom face: flatness | 0.3 mm over the full base | The bottom face gives the level |
| Diameter of the hole and size of the chamfer | ±0.2 mm | Changes Z of the ball by approximately ±0.1 mm. Measured. |

Print the base with the X axis of the fixture parallel to one axis of the printer. Then a skew of the printer axes does not move the four features of the sight line from one line.

### 11.3 Print

| Item | Value (first value) |
| --- | --- |
| Number of pieces | One |
| Size of the print | 210 mm x 140 mm x 96 mm |
| Printer bed | 220 mm x 220 mm or larger (for example 220 x 220, 250 x 210, 256 x 256). On a bed of 220 x 220 there is 5 mm on each side: use no brim, or a brim of 4 mm or less. |
| Orientation | Bottom face on the bed. Fixture X axis parallel to a printer axis. |
| Material | Section 7.1 |
| Layer height | 0.2 mm or less |
| Walls | 4 or more |
| Infill | 30 % or more |
| Supports | Not necessary |

If the bed is smaller than 215 mm x 145 mm, task V3-T3 can divide the base at X = 65 mm into two pieces. Each piece then has two holes for 4 mm pins at the joint. The user bonds the two pieces with the pins. After the bond, the tolerances of section 11.2 apply to the assembly. This specification does not give this version in more detail.

## 12. Measurement of the printed part

The checks are only as accurate as the known positions of the balls (vision plan, section 7). Thus the user measures the fixture with the balls bonded, and gives the measured values to the app.
Task V3-T3 writes the full procedure. This section gives the method, the calculation and the error budget.

### 12.1 Measurements

Tools (owner decision): a digital caliper of 200 mm and a height gauge. The largest span (`B1`-`B4`) is approximately 192 mm. The top of `B4` is approximately 136 mm above the surface plate. A caliper cannot measure this height accurately, because the base is in the way.

1. Before you bond the balls: measure the diameter of each ball in three different directions with the caliper. Record the mean for each ball (`D1` to `D4`).
2. After the adhesive is fully cured: put the fixture on a surface plate (for example a granite plate or a thick glass plate). Measure at a temperature within 5 K of the temperature of the room where you use the fixture. Record the temperature.
3. Measure the height of the top of each ball above the surface plate with the height gauge (four values).
4. Measure the outside span of each pair of balls with the caliper (six values). Put the jaws of the caliper on the outer sides of the two balls. Turn the caliper slowly. Record the largest value. The largest value is the distance between the centres plus the half diameters of the two balls.
5. If the caliper cannot reach one pair, record five pairs. The calculation then has no redundancy (section 12.2).

Measure the fixture again (and give it a new `fixture_id`) after one of these events:

- The fixture fell or got a knock.
- A ball was removed or replaced.
- Two session calibrations in sequence give the reason `scale_corrected` (section 14.3).

### 12.2 Calculation of the fixture definition

The app (or a tool of task V3-T3) calculates the positions:

1. Z of each ball: Zi = top height i − Di / 2.
2. Distance of each pair: dij = span ij − (Di + Dj) / 2.
3. Unknowns: X of `B2`, X and Y of `B3`, X and Y of `B4`. `B1` is at X = 0, Y = 0. `B2` is at Y = 0. These are the positions in the measured frame (section 4).
4. Fit the five unknowns to the six distances with a least-squares fit. Start from the design positions. Use the solution with Y > 0 for `B3` and `B4`.
5. Calculate the root mean square (RMS) of the six distance residuals. If the RMS is more than 0.15 mm (first value), the app does not accept the measurement. Measure again.
6. Turn the positions into the fixture frame, one time: p_fixture = Rz(−θ) · p_measured, with θ = `aim_offset_deg`. Rz(−θ) is a turn about +Z by −θ. If `aim_offset_deg` is not measured, θ = 0.
7. Store the result in `measured_positions_m` (section 13).

Example (the values of the example in section 13.3): the fit gives an RMS of 0.001 mm. These values come from a simulated printed part with the rounding of the caliper as the only error. They are not a measurement of a real part.

### 12.3 Error budget of the measured positions

An error of the measured positions goes directly into the aim and the level. The fixture solver cannot find it (section 15).

The script calculated these sensitivities (b = 100 mm, 0.5 m and 0.7 m; the fixture definition is different from the real part by the given shift):

| Shift of the far row (`B3` and `B4`) | Aim error | Level error | Image residual RMS |
| --- | --- | --- | --- |
| 0.1 mm in X | 0.081 to 0.084 degrees | 0.006 to 0.009 degrees | 0.008 to 0.016 pixel |
| 0.1 mm in Z | 0.002 to 0.003 degrees | 0.071 degrees | 0.005 to 0.009 pixel |
| 0.1 mm in Y | 0.002 degrees | 0.001 degrees or less | 0.005 to 0.010 pixel |

Requirement (first value): the error of each measured coordinate of the far row is 0.1 mm or less (1 sigma). This gives approximately 0.08 degrees of aim and 0.07 degrees of level (estimate, for a shift of the two balls together).

The script also calculated the error of the measured positions from the error of the tools (300 simulated measurements):

| Error of a span (caliper) | Error of a height (height gauge) | Error of X of the far row | Error of Y of the far row | Error of Z |
| --- | --- | --- | --- | --- |
| 0.05 mm | 0.03 mm | 0.07 mm | 0.06 to 0.07 mm | 0.03 mm |
| 0.10 mm | 0.05 mm | 0.13 mm | 0.12 to 0.14 mm | 0.05 mm |

Thus the requirement needs a span error of approximately 0.05 to 0.08 mm and a height error of 0.05 mm or less.

The part also changes with temperature. PLA expands by approximately 68 × 10⁻⁶ per K (first value from typical datasheets). A difference of 20 K gives 0.14 % on each dimension. This looks like a scale error (section 14.3). It uses approximately one half of the pass limit of 0.3 %. Thus measure at the temperature of use (section 12.1, step 2).

## 13. Fixture definition data

### 13.1 Rules

- The fixture definition is a JSON file (UTF-8). The app reads it. It has one fixture definition for each `fixture_id`.
- Lengths are in metres, as the field names show (`_m`). Angles are in degrees (`_deg`).
- Positions are `[X, Y, Z]` in the fixture frame of section 4 (+X is the sight line). `aim_offset_deg` is already applied (section 12.2, step 6).
- A new measurement gives a new `fixture_id`. The app does not change a fixture definition that a session calibration used. The session calibration record (task V3-T10) keeps the `fixture_id` and a copy of the definition.
- Where the app keeps the file (task V3-T5, pull request #202): `fixture.json` in the calibration store of the app, `<data root>\calibrations\fixture.json` ([camera calibration](calibration.md), section 10.1). The user selects the file of the measured part on the page `Session calibration` ("Select fixture file..."). The app checks it (it must be a valid fixture definition) and copies it into the store. The page shows the fixture definition of the store: none, design positions only (`fixture_not_measured`) or measured.
- Without that file the session calibration fails with the reason `no_fixture_definition` (section 14.3: the app writes the record and the failed result), and the page tells the user to select the file. The example definition of the program (`DEFAULT_FIXTURE_DEFINITION`, the design positions of section 5.1) is only for the tests and the synthetic data. The app never uses it in place of the file of the user, and the fixture solver never corrects the scale with it.

### 13.2 Fields

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `format` | Text | - | Always `"flopshot-fixture-definition"` |
| `format_version` | Integer | - | `1` |
| `fixture_id` | Text, 1 to 64 characters: letters, digits, `.`, `_`, `-` | - | Identifies this fixture and this measurement |
| `design` | Text | - | The design of this document: `"four-ball-v1"` |
| `spirit_level` | Boolean | - | True if the fixture has a spirit level (section 10). The app asks the user about the level only if it is true. |
| `ball_names` | List of text | - | `["B1", "B2", "B3", "B4"]` |
| `design_positions_m` | Object: ball name to `[X, Y, Z]` | m | The positions of section 5.1 |
| `measured_positions_m` | Object: ball name to `[X, Y, Z]`, or `null` | m | The positions of section 12.2, in the fixture frame. `null` if the user did not measure the part. |
| `print_scale` | Number, 0.98 to 1.02. Optional: a file without the field is valid and means 1.0 | - | The size of the printed part divided by the size of the design (section 13.4). It applies only if `measured_positions_m` is `null`. |
| `measurement` | Object, or `null` | - | The values that the user measured. `null` if `measured_positions_m` is `null`. |
| `measurement.date` | Text, ISO 8601 date | - | The date of the measurement |
| `measurement.temperature_degc` | Number, or `null` | °C | The temperature of the room during the measurement |
| `measurement.ball_diameter_m` | Object: ball name to number | m | `D1` to `D4` |
| `measurement.ball_top_height_m` | Object: ball name to number | m | Step 3 of section 12.1 |
| `measurement.pair_span_m` | Object: pair name (`"B1-B2"`, ...) to number | m | Step 4 of section 12.1. Five or six pairs. |
| `measurement.fit_rms_m` | Number | m | The RMS of section 12.2 |
| `aim_offset_deg` | Number | degrees | Angle of the sight line relative to the line `B1`-`B2`, positive to +Y. `0.0` if not measured. Information only: step 6 of section 12.2 applied it. No later step turns the aim. |
| `notes` | Text | - | Free text |

The app uses `measured_positions_m` if it is not `null`. Else it uses `design_positions_m` × `print_scale`. The scale check then gives only the warning `fixture_not_measured` (section 14.3).

### 13.3 Example

```json
{
  "format": "flopshot-fixture-definition",
  "format_version": 1,
  "fixture_id": "fixture-01-2026-12-20",
  "design": "four-ball-v1",
  "spirit_level": true,
  "ball_names": ["B1", "B2", "B3", "B4"],
  "design_positions_m": {
    "B1": [0.0, 0.0, 0.032],
    "B2": [0.13, 0.0, 0.032],
    "B3": [0.035, 0.08, 0.09],
    "B4": [0.095, 0.08, 0.115]
  },
  "measured_positions_m": {
    "B1": [0.0, 0.0, 0.03201],
    "B2": [0.130024, 0.0, 0.032155],
    "B3": [0.035286, 0.080039, 0.089865],
    "B4": [0.095352, 0.079746, 0.115]
  },
  "measurement": {
    "date": "2026-12-20",
    "temperature_degc": 20.5,
    "ball_diameter_m": {"B1": 0.04268, "B2": 0.04271, "B3": 0.04269, "B4": 0.0427},
    "ball_top_height_m": {"B1": 0.05335, "B2": 0.05351, "B3": 0.11121, "B4": 0.13635},
    "pair_span_m": {
      "B1-B2": 0.17272, "B1-B3": 0.14756, "B1-B4": 0.19215,
      "B2-B3": 0.17949, "B2-B4": 0.16281, "B3-B4": 0.10781
    },
    "fit_rms_m": 0.000001
  },
  "aim_offset_deg": 0.0,
  "notes": "Example values from a simulated part. Not a real measurement."
}
```

### 13.4 Size of the print

A printed part can be smaller than its design, because the material shrinks when it becomes cold. The printed fixture of the bench gave a `scale_error_ratio` of −0.32 % to −0.39 % in each session calibration (30 December 2026 and 1 January 2027, two camera calibrations). Decision of the owner (1 January 2027, issue #681): one factor for the complete part, `print_scale`. The full measurement of section 12 stays the better method.

- The solver multiplies the design positions by the factor, about the origin of the fixture frame. The scale check is then relative to the scaled fixture. The ball diameter does not change: the balls are not printed. Thus the height of the centres has an error of 0.08 mm for a factor of 0.9965 (0.35 % of the ball radius). It is the same for the four balls.
- The result keeps the warning `fixture_not_measured` and gets the reason `print_scale=<factor>`, for example `print_scale=0.9965` (section 14.3).
- The user enters the factor on the page `Session calibration`, card "Fixture and mat", button "Size of the print..." (only for a fixture without measured positions). The app writes the field into the `fixture.json` of the calibration store and puts the factor at the end of `fixture_id` (`-ps0.9965`, always 4 decimals), because another size is another definition (section 13.1). The value 1 removes the field and the end of the identifier. The app removes only the end that it wrote for the factor in the file: a name of the user that looks like it does not change. If the identifier is longer than 64 characters with the factor, the app refuses the factor and tells it. It does not cut the name. It is also permitted to write the field into the file by hand.
- **How to find the factor.** Measure a long dimension of the printed part with a caliper, and divide it by the dimension of the design. Example: 129.55 mm / 130.00 mm = 0.9965. Do not calculate the factor from `scale_error_ratio`: this value also contains the scale error of the camera calibration, and the factor would hide that error.
- **Effect on the bench data.** The kept frames of the nine session calibrations of 1 January 2027 were solved again with the factor 0.9965. Eight of them have a fit (the other one is `ball_ambiguous` in the two cases). `scale_error_ratio` changed from −0.32 % to −0.39 % to values between −0.04 % and +0.03 %. `ball_residual_max_m` decreased by 0.14 mm to 0.21 mm (from 0.99 mm to 1.35 mm, to 0.79 mm to 1.14 mm). Of the eight failed results, four are then `warning` and four still fail. Thus the shrinkage is only a small part of the residual: the largest part has another cause. These results are from solver 0.5.0. With solver 0.6.0 (the limit of 135 for the brightest light, section 14.2, and the distance to 0.78 m; issue #693), each of the nine has the status `warning`, also the one that was `ball_ambiguous` (number of the reviewer of pull request #700).

## 14. What the app examines

### 14.1 Inputs of the fixture solver

- The calibration frames of camera A and camera B of one session calibration (calibration record, task V3-T10). The fixture does not move, thus all the frames of one camera show the same image.
- The camera calibration (`calibration_id`, task V3-T2): the lens data of each camera and the position of camera B relative to camera A (`R_unit_cam_b`, `t_unit_cam_b`).
- The fixture definition (section 13).
- The answer of the user about the spirit level (section 10), if the fixture definition has `spirit_level` true.

### 14.2 Steps of the fixture solver

The fixture solver does its own fit of the sphere outline for the balls of the fixture. It does not use the acceptance rules of the first detector (vision design, section 7.3), because the seat is a part of the outline of each ball (section 8.2). The detector interface does not change. The fixture solver uses functions from the vision design (section 7.3): `find_regions` (the region stage), `fit_circle` (the circle fit with edge points from the caller), `shading.refine_circle` (the sphere shading fit), and the edge and circle-search helpers of the first detector. The fit for balls with marks is a function of the fixture solver (`flopshot.calibration.marked_ball`).

1. **Mean image.** For each camera, calculate the mean of the calibration frames (pixel by pixel). This decreases only the sensor noise (section 5.4).
2. **Regions.** Run `find_regions` on the mean image of each camera, with the radius range of section 6.2 (0.65 × `fx` × `R` / 0.90 m to 1.35 × `fx` × `R` / 0.40 m; 20.5 to 96.0 pixels with the nominal focal length). Each region that can be a ball is a candidate. If the shading fit of step 3 refuses a region, or if the region is larger than the area limit of `find_regions`, split it again: the pixels at the background + 0.5 × the contrast of the region or above it give pieces, and each piece in the area limits is a candidate. Reason: the threshold of `find_regions` is low (background + 40 grey levels). A lit object behind a ball is frequently above it, and the ball and the object are then one region.
3. **Circle, pass 1.** Two fits use the same picture. The solver selects between them, the user does not. In the two fits, a sector of 120 degrees, centred on the down direction of the image, is not used. The frames document (section 6.5) requires that up in the scene is up in the image within 60 degrees. Thus this sector covers the seat.
   - **Shading fit, first.** Find the edge points on 128 radial lines from the centre of the candidate (first value; sub-pixel maximum of the gradient), and fit a circle to them with `fit_circle`. From this circle, `shading.refine_circle` fits the image of a lit matt sphere. Its circle is the result only if the model explains the image: the residual is 3.5 × the pixel noise or less. On such an image this fit is the more accurate one. The uncertainty comes from the fit, minimum 0.10 pixel. The circle must also agree with the outline circle of the same candidate, if there is one: the centres are 6.5 pixels or less apart, and the radius is not more than 3.0 pixels smaller. Reason: if a mark on the ball gives the strongest edges, the fit can accept a small circle inside the ball, with an error of approximately 7 to 19 pixels and a small uncertainty. On synthetic balls, the correct shading circles are 5.9 pixels or less from the outline circle and 0.5 pixel or less smaller, and the wrong ones are 7.1 pixels or more away and 5.6 pixels or more smaller.
   - **Outline circle, if the shading fit refuses the candidate or does not agree.** The model does not explain the real balls (below, "Why the shading fit refuses the real balls"). The first circle goes through the outer border of the candidate. Then, on 256 radial lines, the outline point is the outermost point, 8 pixels or less from the circle, where the grey level falls through the level: local background + 0.2 × (limb − local background). Fit a circle to these points with `fit_circle`, and do this 4 times. The candidate is a ball if the arc is 120 degrees or more and the RMS of the points is 1.0 pixel or less, and if the outline is sharp (an RMS of 1.0 to 1.5 pixels is permitted if the circle is fully in the image and the fit for balls with marks of step 6 explains the candidate): on the sharpest quarter of the lines, 0.42 or more of the step from the limb to the local background is 2 pixels or less from the outline point. If not, it is not a ball. The sharpness refuses a soft light spot that has no edge (0.36 or less on synthetic pictures; the real balls have 0.50 or more, synthetic balls 0.49 or more). The strongest edge of a line is not used here, because it is frequently a mark on the ball. The uncertainty of the centre is 0.02 × the radius (below, "Known limits of the ball finder"). The outline circle is the start of the fit of step 6, which gives the accurate centre. All these numbers are first values.
4. **Image of a sphere.** The outline of a sphere off the optical axis is an ellipse. Its centre is not the projection of the centre of the sphere. The difference is along the line from the principal point to the ball image: Δ = f × (tan(θ + α) + tan(θ − α)) / 2 − f × tan θ, where θ is the angle between the optical axis and the line to the ball, and α = asin(R / distance to the ball). For the fixture at 0.5 m, Δ is 0.15 to 0.37 pixel. At the corner of the image it is 1.4 pixels. This is more than requirement FX-1. Thus the solver corrects each centre by Δ (in undistorted image coordinates, with the lens data of the camera calibration), or fits the exact image of the sphere.
5. **Pairs.** A ball image of camera A and a ball image of camera B are a candidate pair if the image of camera B is 3 pixels or less from the epipolar line (first value), and if the depth is 0.4 m to 0.9 m.
6. **Names.** Calculate the position of each candidate pair from the two cameras. For each set of four positions and each of the 24 orders of the names `B1` to `B4`:
   - Calculate the scale s that fits the six distances best to the fixture definition: s = Σ(d_obs × d_def) / Σ(d_def²).
   - Calculate the RMS of (d_obs / s − d_def) over the six pairs.
   - The limit of the RMS is 4 × σd + 1 mm. σd = 2 × D² × σc / (f × b), with D the distance of the fixture and σc the largest `centre_sigma_px` of the ball images, minimum 0.1 pixel (first values).
   - Accept the best order if its RMS is less than the limit, its s is 0.95 to 1.05, and the next order has an RMS of more than the limit and more than 3 times the best RMS. The arrangement gives 11.48 mm or more for a different order (section 5.5).
   - If the best order has s outside 0.95 to 1.05, the reason is `scale_error_high`, not `fixture_not_found`.
   - **The fit for balls with marks.** If one of the four ball images of a camera has an outline circle, fit the four balls of this camera together (`marked_ball.fit_marked_balls`), and use the new circles in place of the outline circles. Then do step 5 and this step again for these four pairs. This is also done if the first result is `fixture_not_found` or `ball_ambiguous`: with the uncertainty of the outline circles, the limit of the RMS is frequently above 11.48 mm from approximately 0.6 m. If the second result is not good, the first result stays, with the outline circles. A ball with a circle of the shading fit keeps it.
     - The model: the sphere through the lens of the camera, as in the shading fit; the light from one position, with a soft end; the lens blur; and a free grey curve. The grey level is a smooth function (cubic spline, 14 knots) of the light. The four balls have the same light, blur and curve. Each ball has its sphere, its background (a plane) and a small difference of brightness.
     - The marks: the pixels that are more than 3 × the robust scale of the residuals from the model get no weight (Tukey). This includes the mirror images of the strobe and the objects at the outline.
     - The circle is used only if the scale of the residuals is 8 grey levels or less, the model explains 70 % of the pixels or more, the grey curve increases by 2 % or more from half of the brightest light to the brightest light that the fit uses (synthetic discs with uniform light: 0.6 % or less; synthetic balls: 4 % or more; the real balls: 16 % or more), the grey level of the brightest light is 135 or more (180 before issue #693), the fit converges in 150 iterations, and the circle agrees with the outline circle (the limits of step 3).
     - A ball with a shadow: the shadow gets no weight, as a mark, and the sphere moves to the lit part. Its centre then has an error of 0.5 to 1.9 pixels, and neither the residuals nor the uncertainty of the fit show it. Thus the circle is also refused if the model explains a smaller part of the pixels than for the best ball of the same camera, by more than 0.13, or if the outline has a dark arc of 45 degrees or more. The outline is the ring from 0.8 × the radius to 2 pixels outside the circle, in 48 sectors. A sector is dark if more than half of its pixels are darker than the model by more than 3 × the scale. A lit object at the outline does not give such an arc: it is brighter than the model. The real balls have 0.12 or less, and an arc of 22.5 degrees or less. The outline circle stays, and the result is `uncertainty_high`.
     - The robust fit can stop at more than one minimum. Thus it is done two times: the second start is on the other side of the first result, 1.5 pixels from it or less. The fit with the smaller residuals is the result.
     - The uncertainty is √(0.12² + (3.5 × s)² + d²) pixel. d is the difference of the two results (one axis). s is the uncertainty from the fit itself: 64 times, one of the 16 sectors of one ball is left out (jackknife). All these numbers are first values.
7. **Mirror.** Calculate the sign of (B2 − B1) × (B3 − B1) · (B4 − B1). It must be the sign of the fixture definition.
8. **Fit.** Fit the fixture to the ball centres of the two cameras: minimise the difference between the measured image positions and the image positions of the fixture balls. The unknowns are the rotation and the position of the fixture in the unit frame (six values) and the scale error ε (one value). The fit puts camera B at `t_unit_cam_b` / (1 + ε). Thus ε is `scale_error_ratio`: (distances from the two cameras with the camera calibration) / (measured distances) − 1. Start from the positions of step 6. Use the positions of the fixture definition.
9. **Outline, pass 2.** With the pose of step 8, project the seat of each ball (the contact circle and the side of the post) into each image. Remove the edge points that are within 2 pixels (first value) of the projected seat. Do the shading fit of step 3 again, correct the circle again (step 4), and do the fit of step 8 again. If the shading fit refuses a ball, or if its circle does not agree with the outline circle of the ball (step 3), the ball keeps its circle of step 6.
10. **Uncertainty.** Use σc = the largest of these values: the floor σfloor = 0.10 pixel (first value; task V12-T2 replaces it with a measured value), the RMS image residual of the fit × √(16 / 9), and the uncertainty of the ball images. This last value is the mean `centre_sigma_px` if all the ball images have a shading circle. If one ball image or more has a circle of the fit for balls with marks, it is the root mean square of the `centre_sigma_px` of the eight images. The errors of this fit are not independent: a large part is common to the four balls of one camera. This part moves the fixture along the view and almost does not turn it, thus the aim and the level contain their error, but the uncertainty of the distance is too small (below, "Known limits of the fit for balls with marks"). If one ball image or more has an outline circle, it is the largest `centre_sigma_px`: the error of an outline circle is systematic, the fit gives all the balls the same weight, and a mean with accurate shading circles hides the error. The covariance of the fit is σc² × (JᵀJ)⁻¹. The floor is not divided by the number of frames, because the systematic errors are the same in each frame. `aim_sigma_deg` = √(σ² of the turn about Z + σ² of the tilt about Y). `level_sigma_deg` = √(σ² of the tilt about X + σ² of the tilt about Y).
11. **Checks.** Do the checks of section 14.3.
12. **Correction.** If the scale check gives `scale_corrected` (section 14.3), the corrected position of camera B is `t_unit_cam_b` / (1 + `scale_error_ratio`). Do the fit of step 8 again with this position and ε = 0. The correction does not change the camera calibration file. The session calibration result stores the corrected position in `t_unit_cam_b`.
13. **Result.** Make the result of section 14.5.

**Why the shading fit refuses the real balls** (issue #535, 28 December 2026). The cause is the grey curve of the camera, not the marks. The pictures of the calibration trial have frames with 1 to 7 flashes of the same scene. From them, the grey level is almost in proportion to the light only below a grey level of 60. From 180 to 240, two times more light increases the grey level by only approximately 15 % (approximately 10 % near 200). `shading.refine_circle` needs a grey level in proportion to the light.

| Real balls, 16 ball images (two placements) | Residual of the shading fit (robust, grey levels) | `fit_ratio` |
| --- | --- | --- |
| Picture of the camera | 9.5 to 15.9 | 33 to 60 |
| Without the 5 % darkest pixels (the marks) | 9.2 to 15.2 | 32 to 55 |
| Made linear with the measured curve | 2.5 to 4.2 | 7 to 16 |
| Made linear, without the marks | - | 6 to 15 |

A ball without marks has the same problem: in a synthetic picture with this grey curve, its `fit_ratio` is 57 to 63. The part that stays after the correction is from the dimples and from the noise estimate: the JPEG compression removes the fine noise, thus the estimate is at its smallest value (0.29 grey level). The start circle here is the outline circle; the solver starts from the edge points, and its ratio is different.

**Known limits of the fit for balls with marks** (issue #535):

- **Synthetic check.** These numbers are from the first version of the fit (8 knots, no check for a shadow). Fixtures with marks and dimples, 0.5 m to 0.7 m, random turns, JPEG quality 75 to 95, nine combinations of the strobe, the shading law and the grey curve, 15 solves each (135): 113 `ok`, 10 `warning`, 12 `fail` (9 `ball_missing`, 2 `uncertainty_high`, 1 `fixture_not_found`). With the grey curve of the real cameras, the error of a centre is 0.05 to 0.16 pixel in one axis (RMS), and the error divided by the stated uncertainty is 0.36 to 0.80 (RMS), 3.1 at most. The true aim error is 0.1 to 0.5 × the stated uncertainty (RMS), 1.0 × at most. The level error is 0.3 to 0.7 ×, 1.5 × at most. Requirement FX-1 (0.239 pixel) is met. With a grey curve in proportion to the light, the fit is less certain: from start circles that are 1 pixel wrong at random, the error divided by the uncertainty was 1.2 (RMS), 3.8 at most.
- **A common error stays, and `distance_sigma_m` is too small.** In the check of the review (221 accepted solves of 270, a different generator), the part of the centre error that is the same for the four balls of one camera is 0.11 pixel in x and 0.10 pixel in y (RMS). The part of each ball is 0.06 and 0.06 pixel. With 8 knots, the common part was 0.18 and 0.12 pixel, in opposite x directions in the two cameras. The residual of the solver does not show the common part. The aim and the level contain it: their error was 1.7 × and 1.5 × the stated uncertainty at most. The distance does not: its error is 1.3 × `distance_sigma_m` (RMS), and 1.5 × with the grey curve of the real cameras (4.1 × at most; the mean error is 0.2 mm). With 8 knots these values were 1.9 and 2.3.
- **The robust fit can have more than one minimum.** A different start (1.5 pixels) moves a centre by up to 0.3 pixel. On the real pictures, the centres of single bright frames have a scatter of 0.1 to 0.2 pixel.
- **The true error on the real balls is not known.** No camera calibration of the present arrangement exists. The checks that are possible: all 16 ball images of the two placements get this fit, with an uncertainty of 0.2 to 0.4 pixel, and also each ball in each of the 36 single bright frames. The new centres are 0.1 to 1.8 pixels from the outline centres, in opposite directions in x in the two cameras, as a strobe between the cameras gives. The change from 8 to 14 knots moved them by up to 0.46 pixel. In one camera of the nearer placement, the centres from one half of the frames are up to 0.65 pixel from those of all the frames. With camera B from the same pictures (not an independent check), the residual of the fixture is 0.1 to 0.2 pixel RMS. The radius of the balls is approximately 0.5 pixel larger than the geometry gives (0.6 pixel with 8 knots): the reason is not known. Do not use the radius for a distance.
- **Shadows.** The check for a shadow (step 6) was selected on 112 synthetic solves with a shadow on one ball and on the real pictures. None of these solves is accepted. Of 90 new solves with random shadows on one or two balls, 13 are accepted, with an aim or level error of 1.8 × the stated uncertainty at most. A true shadow was not examined on real pictures.
- **Shapes that are not balls.** The fit accepts some of them, with a small uncertainty: a disc with a light gradient, a cone, a lamp dome, and an egg shape that is 5 % to 10 % longer than a ball. Four such shapes at the four correct places can give `ok` with a wrong aim. The names of step 6 refuse shapes at other places. Use only the balls of the fixture.
- **The surface of the balls.** The model uses the law of Lambert. With a rough surface (Oren-Nayar) the result is frequently `fit_residual_high`, and the centres of an accepted result had errors of up to 7 × the stated uncertainty (its aim and level: 1.3 ×). If the surface is only a little different, the distance error is larger (3 × `distance_sigma_m`). The real balls give small residuals, thus this is possibly not a problem for them.
- **Marks and light.** A mark that covers a large part of one ball (a grey area, a wide band) looks like a shadow: the result is frequently `uncertainty_high`. Strobes more than approximately 0.2 m apart were not examined. In a picture whose brightest ball level is below 135 the fit is refused, the outline circles stay, and the result is a failure: use more light, or put the fixture nearer. The limit was 180, because the first version of the fit stated an uncertainty that was up to 10 × too small in dark synthetic pictures. On 1 January 2027 (enclosure version 1), camera B had a level of 171 to 173 with the fixture at 0.664 m to 0.668 m: the three tries there failed only because of this limit. With the limit 135 they pass: aim 0.080 to 0.099 degrees, level 0.068 to 0.085 degrees. The centres of real balls at 140 to 180 are 0.6 pixel or less (usually 0.3 pixel or less) from those of the same balls in other, brighter pictures, as between two bright pictures. Synthetic pictures at 79 to 245 with four grey curves gave errors of 1.4 × the stated uncertainty or less. The same applies if approximately half of the ball or more is saturated.
- **A strobe beside a camera.** At 0.5 m and 0.55 m, the result is frequently `ball_missing`: the dark side of the ball is not in the outline.

**Known limits of the ball finder** (issue #530, 28 December 2026):

- **What was measured.** The first pictures of the real fixture: two placements in one room (the reference point at approximately 0.61 m, and a nearer placement with the balls at 0.42 m to 0.53 m), two cameras, four balls, light of the strobe, 850 nm filters. The finder of before found 2 of 8 balls in the mean pictures at 0.61 m. The finder of this section finds 8 of 8, and 4 of 4 in each of the 70 single lit frames, with no false ball. The values were selected on the scene at 0.61 m only. The nearer scene caused one more change (the split of regions that are larger than the area limit). Other rooms, other balls and pictures that are too bright are not examined.
- **The outline circle does not satisfy FX-1.** The strobe lights a ball from one side. On the side away from the light, the grey level goes to approximately zero inside the true outline, and the circle moves toward the light. On synthetic matt balls (strobe at the centre of the baseline or in the enclosure, 0.5 m to 0.7 m), the outline centre has an error of up to 2.3 pixels in one axis and up to 2.8 pixels in the two axes together (table below), in opposite x directions in the two cameras. The aim and the level of the solver then have errors of 0.25 to 0.34 degrees. This agrees with a σc of 0.017 to 0.022 × the radius. Thus the stated uncertainty is 0.02 × the radius (approximately 0.9 pixel to 1.0 pixel at 0.61 m). **This value is only for a strobe between the cameras, as on the unit.** With a strobe beside one camera, the error in the other camera is 4 to 7 times larger than the stated value.

  | Strobe | Distance | Largest error, one axis | Largest error, two axes |
  | --- | --- | --- | --- |
  | Centre of the baseline | 0.5 m | 1.8 px | 2.1 px |
  | Enclosure | 0.5 m | 2.3 px | 2.6 px |
  | Enclosure | 0.55 m | 2.1 px | 2.8 px |
  | Enclosure | 0.6 m | 2.0 px | 2.6 px |
  | Enclosure | 0.7 m | 1.8 px | 2.2 px |
  | Beside camera A | 0.5 m | 4.4 px | 5.9 px |
  | Beside camera A | 0.6 m | 3.0 px | 3.9 px |
  | Beside camera A | 0.7 m | 2.7 px | 3.7 px |

- **The scatter does not show this error.** The centres of the real balls change by 0.03 pixel to 0.2 pixel between single frames at 0.61 m, because the error is the same in each frame. The true error on the real balls is not known.
- **The centre depends on the outline level.** This table gives the largest shift of the centre of a real ball from its position at the level 0.2 (mean pictures). In the nearer placement the shift at 0.35 is larger than the stated uncertainty of some balls (1.1 pixel to 1.4 pixels).

  | Outline level | Placement at 0.61 m | Nearer placement |
  | --- | --- | --- |
  | 0.10 | 2.5 px | 3.6 px |
  | 0.15 | 0.5 px | 1.3 px |
  | 0.25 | 0.3 px | 0.8 px |
  | 0.35 | 0.7 px | 1.5 px |

- **What the solver does with it.** If the fit for balls with marks (step 6) refuses a ball, its outline circle stays. One such circle in the two cameras is sufficient: σc is then 0.02 × the radius of that ball or more (step 10). The uncertainty of the aim is then approximately 0.3 degrees and that of the level 0.25 degrees or more. Thus **a session calibration that uses one outline circle or more ends with `uncertainty_high`**, also when all the balls are found. At 0.7 m it can end with `ball_ambiguous`, because the limit of step 6 increases with σc.
- **Dark pictures.** The error numbers of the outline circle are for balls with much light. On synthetic marked balls with a largest grey level of approximately 80, the error is up to 4.9 pixels, 6.7 times the stated uncertainty.
- **A fixture at 0.5 m.** The outline circle of a true ball can have an RMS above 1.0 pixel: a synthetic matt ball at 0.5 m with the strobe of the enclosure has 1.11 pixel (0.97 pixel at 0.55 m). From 1.0 to 1.5 pixels, the fit of step 6 must confirm the ball. Above 1.5 pixels, or without this confirmation, the result is `ball_missing`. A higher limit without a confirmation is not better: an octagon has 1.04 pixel, a ball that is cut by the image border gives a wrong circle with 1.18 pixel, and objects on the real pictures start at 1.7 pixels. A ball that has no outline circle also has no check of its shading circle (step 3).
- **Objects that look like a ball.** The outline step accepts each bright object with a sharp round outline above the sector of the seat. On synthetic pictures these were accepted: a flat disc, the round top of a bright cylinder, a thin bright ring, and the dimmer mirror image of a ball below the ball. The names (step 6) must refuse them: four pairs must have the distances of the fixture.
- **A bright object behind a ball.** The split operates only for an object that is darker than background + 0.5 × the contrast of the ball. A brighter object that touches the ball image hides the ball. An object behind the ball also moves the outline points of its side (0.7 pixel in the synthetic test).
- **Not done.** At the time of these measurements, no camera calibration of the present arrangement existed. Thus `solve_fixture` was not run on real pictures with an independent camera calibration. Since 29 December 2026 there is a provisional calibration, with errors above the limits (issue #541). No solve with it is recorded.

### 14.3 Checks and limits

All the limits are first values. The limits of the aim, the level and the distance are owner decisions (8 December 2026).

| Check | Balls | Pass | Warning (result used) | Fail (result not used) |
| --- | --- | --- | --- | --- |
| Aim (column 1 of `R_unit_fixture`) | All four. `B1`-`B2` give the tilt. The far row gives the turn about Z. | `aim_sigma_deg` 0.1 or less | `aim_sigma_deg` more than 0.1 and 0.25 or less: `accuracy_below_target` | `aim_sigma_deg` more than 0.25: `uncertainty_high` |
| Level (column 3 of `R_unit_fixture`) | All four. `B1`-`B2` give the tilt along the target line. The far row gives the tilt across it. | `level_sigma_deg` 0.1 or less | `level_sigma_deg` more than 0.1 and 0.15 or less: `accuracy_below_target` | `level_sigma_deg` more than 0.15: `uncertainty_high` |
| Direction (coordinate frames document, section 6.5) | All four | The three checks of that section pass | - | Aim more than 45 degrees from the X axis of camera A (row 1, column 1 of `R_unit_fixture` less than 0.707): `fixture_direction`. Level more than 60 degrees from the up direction of camera A (row 2, column 3 more than −0.5): `not_upright`. The unit is not on the -Y side: `unit_side`. |
| Distance (`distance_m`) | The reference point from the fit (below `B1`) | 0.50 m to 0.78 m from camera A, with a tolerance of 2 mm at each limit (below) | - | Less than 0.498 m or more than 0.782 m: `distance_out_of_range`. The app tells the measured distance, the permitted range, and the direction and the length of the movement. |
| Scale (`scale_error_ratio`) | All six pairs in the fit. The four pairs between the near row and the far row (`B1`-`B3`, `B1`-`B4`, `B2`-`B3`, `B2`-`B4`) give the depth scale. | \|ε\| 0.3 % or less | \|ε\| more than 0.3 % and 2 % or less: the solver corrects the position of camera B (step 12). Reason `scale_corrected`. | \|ε\| more than 2 %: `scale_error_high`. Tell the user to do the camera calibration again. |
| Scale check possible | All four | 3 × the uncertainty of ε is 0.3 % or less | 3 × the uncertainty of ε is more than 0.3 %: `scale_check_weak`. The solver does not correct the scale. | - |
| Position of camera B relative to camera A: epipolar distance | Each ball in the two cameras (after step 4) | RMS 0.5 pixel or less | RMS more than 0.5 pixel and 1.5 pixels or less: `epipolar_warning` | RMS more than 1.5 pixels: `epipolar_error_high`. Tell the user to do the camera calibration again. |
| Fit residual | All four | RMS image residual 0.5 pixel or less, and the position of each ball within 1.0 mm of the fixture definition | - | `fit_residual_high` (a ball moved, an incorrect fixture definition, or an incorrect ball image) |
| Names of the balls | All four | Step 6 passes | - | `fixture_not_found` (no order passes) or `ball_ambiguous` (two orders pass) |
| Mirror | All four | Step 7 passes | - | `mirror` |
| Fixture definition | - | Measured positions | `fixture_not_measured`: the app uses the design positions. It does not correct the scale. | No fixture definition: `no_fixture_definition` |
| Size of the print | - | `print_scale` is 1.0, or the positions are measured | `print_scale=<factor>`, for example `print_scale=0.9965`: the app used the design positions × this factor (section 13.4). It comes together with `fixture_not_measured`. This is the only reason with a value. | - |

Other fail reasons: `ball_missing` (fewer than four balls in one camera, or a ball image at the edge of the image), `saturated` (more than 50 % of the outline points of a ball are in saturated pixels, first value).

The largest distance (issue #693, first value, a decision for the owner) was 0.70 m. On enclosure version 2 the design place of the ball is 0.703 m from camera A, and the old limit refused a correct fixture there. Synthetic pictures of that unit give the same accuracy at 0.58 m to 0.77 m: aim 0.05 to 0.09 degrees, level 0.05 to 0.08 degrees, errors 0.02 degrees or less. The uncertainty limits refuse a picture that is not accurate. The recommended range is 0.60 m to 0.70 m: the light decreases with the distance. The design place at 0.703 m is correct.

The tolerance of the distance (`FIXTURE_DISTANCE_TOL_M`, 2 mm, first value): a fixture that the user places at 0.50 m or 0.78 m exactly gives a fitted distance a little below or above the limit, because of the noise of the fit. Without the tolerance such a placement can fail (the tests of the solver at 0.50 m and 0.70 m need it). The value is not derived from a measured distance uncertainty. Decided (owner, 13 December 2026): keep the tolerance.

No fixture definition (owner decision of 13 December 2026): the session calibration is done as for each other fail. The app writes the calibration record (the frames, `link.txt`, `calibration.json` with `fixture_id` empty and no `fixture.json`) and the result with the status `"fail"` and the reason `no_fixture_definition`, and it gives a warning that names the path of the missing file. The ball gate does what it does for each other fail: the state "session calibration" starts when the session calibration starts (the fixture is on the mat), and ends with the presence check or with the button "Leave calibration state" (section 14.6). A fixture file that is not valid is an error of the file: the app does not start the session calibration, and the gate stays as it was.

How the checks examine the position of camera B relative to camera A:

- An error of the length of the baseline changes all the positions from the two cameras by the same factor. The scale check finds it as `scale_error_ratio`. Example: a printed target of the camera calibration with a scale error of +0.5 % gives a calibrated baseline that is 0.5 % too long, and `scale_error_ratio` ≈ +0.005.
- A tilt or a turn of camera B relative to camera A moves the ball images away from the epipolar lines. The epipolar check finds it. The solver does not correct it.
- A turn of camera B about its vertical axis changes the disparity. At the distance of the fixture this looks almost like a scale error. Thus the correction of step 12 is correct near the distance of the session calibration. The shots are at this distance.

What the checks cannot find:

- A shift of a ball in the real part relative to the fixture definition (for example after a knock). A shift of the far row of 0.1 mm gives approximately 0.08 degrees of aim or 0.07 degrees of level, but the image residual is only 0.005 to 0.016 pixel (section 12.3). The fit residual check cannot find it.
- A pointing error of the user (section 9.3).

### 14.4 Result status, reasons and quality flags

| Status | Meaning |
| --- | --- |
| `ok` | All the checks pass. |
| `warning` | One or more warnings, no fail. The app uses the result and shows the reasons. |
| `fail` | One or more fails. The app never uses the result. The app shows the reason and what to do. |

The vision design (section 11.1) tells which session calibration applies to a record. It never uses a session calibration with `fail`. A session calibration after a record does not apply to that record by itself. The user can give it by hand ([calibration](calibration.md), section 10.2).

The vision design owns the rules of the quality flags. These are the conditions that come from the session calibration:

- `calibration_scale_warning`: the reasons of the session calibration contain `scale_corrected`, `scale_check_weak` or `fixture_not_measured`. In each of these cases the scale is corrected or not examined.
- `level_not_confirmed`: `level_reference` is not `"spirit_level_adjusted"` (section 10).

### 14.5 Results

The fixture solver gives these values. Task V3-T5 writes them in the session calibration record. The names agree with the coordinate frames document and the vision design (section 6.6).

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `session_calibration_id` | Text | - | The identifier of this session calibration (task V3-T5 makes it) |
| `created_utc` | Text, ISO 8601 time, UTC | - | When the app made the session calibration |
| `status` | Text | - | `"ok"`, `"warning"` or `"fail"` (section 14.4) |
| `reasons` | List of text | - | The reasons of sections 14.3 and 14.4. Empty for `ok`. |
| `solver_version` | Text | - | The version of the fixture solver |
| `calibration_id` | Text | - | The camera calibration that the solver used |
| `fixture_id` | Text | - | From the fixture definition |
| `ball_diameter_m` | Object: ball name to number | m | From the fixture definition (`null` values if not measured) |
| `R_unit_fixture` | List of 3 rows, each a list of 3 numbers | - | The rotation of the fixture frame in the unit frame (coordinate frames document, section 6.2). Column 1 is the aim (the sight line). Column 3 is the level. |
| `t_unit_fixture` | List of 3 numbers | m | The reference point of the fixture in the unit frame |
| `distance_m` | Number | m | The length of `t_unit_fixture` |
| `aim_sigma_deg` | Number | degrees | Uncertainty of the aim (1 sigma), from the fit (step 10) |
| `level_sigma_deg` | Number | degrees | Uncertainty of the level (1 sigma), from the fit |
| `distance_sigma_m` | Number | m | Uncertainty of the distance (1 sigma) |
| `pointing_sigma_deg` | Number | degrees | The estimate of the pointing error of the user: 0.4 (first value, section 9.3). Not included in `aim_sigma_deg`. |
| `level_reference` | Text or `null` | - | `"mat"`, `"spirit_level_adjusted"` or `null` (section 10) |
| `scale_error_ratio` | Number | - | ε of step 8: (distances from the two cameras with the camera calibration) / (measured distances) − 1. Positive: the cameras measure too large. Value before the correction. |
| `scale_error_ratio_sigma` | Number | - | Uncertainty of `scale_error_ratio` (1 sigma) |
| `t_unit_cam_b` | List of 3 numbers | m | The position of camera B in the unit frame that the analysis must use with this session calibration: the value of the camera calibration, or the corrected value of step 12. The reason `scale_corrected` tells that it is corrected. |
| `centre_sigma_px` | Number | pixels | The σc that step 10 used |
| `epipolar_rms_px` | Number | pixels | Result of the epipolar check |
| `fit_rms_px` | Number | pixels | RMS image residual of the fit |
| `ball_residual_max_m` | Number | m | The largest distance of a ball from the fixture definition, after the fit |
| `frames_used` | Object: `"a"` and `"b"` to an integer | - | The number of calibration frames of each camera |
| `balls` | List of objects: `name`, `camera`, `x`, `y`, `r`, `n_frames` | pixels | The ball images that the fit used, in image coordinates |

The app writes these fields into the result file of the session calibration and into `session.json` ([shot record format](shot-record-format.md), section 6.5). A number that is not finite (a failed result) is written as `null`.

`aim_offset_deg` is not in the result. The fixture definition applied it one time (section 12.2).

### 14.6 Is a fixture in the image?

The core keeps the state "session calibration" while a fixture is on the mat (issue #133). The ball gate stays closed in this state. The cameras see only strobe light: a dark frame shows no balls. Thus a dark frame must not end the state.

The module `flopshot.calibration.presence` gives this function (task V3-T4, updated by issue #247):

    fixture_presence(frames_a, frames_b, last_result, *, camera_calibration=None, fixture_definition=None, min_frames=10) -> "present" | "absent" | "unknown"

- `frames_a`, `frames_b`: the newest frames of each camera with strobe light. These are the watch frames with watch flashes of the tee watcher (`flash_seen` true; pull request #56). The app does not give the calibration frames of the command `calframes` to this function.
- `last_result`: the newest session calibration result of this state, or `None`.
- `camera_calibration`: the camera calibration that matches the frame sizes (used for the ball radius range and the projections of the non-tee balls), or `None` (uses the nominal lens).
- `fixture_definition`: the fixture definition that gives the positions of the non-tee fixture balls, or `None` (uses the default four-ball definition).

| Result | Condition |
| --- | --- |
| `"absent"` | Both cameras each have 10 or more lit frames (99.5th percentile grey level 15.0 or more) in the last 2 seconds. Across the last 10 lit frames of each camera, in the full image: (1) each frame shows one or fewer ball-like objects anywhere in the image (`find_regions`, with circle search in `merged` regions and sphere validation so overlapping fixture balls count while bright bars, wide tee stems and wall glare do not); and (2) when `last_result` is valid and its status is not `"fail"`, no frame shows a ball-like object within `2 * r` of a non-tee fixture ball (`B2`, `B3`, `B4`, all fixture balls except the tee ball); and (3) the light is sufficient to find a fixture ball (see below). |
| `"unknown"` | Fewer than 10 frames with strobe light in the last 2 seconds for a camera (dark or old frames). Or nothing was found, but the light is not sufficient to tell that no fixture is there. |
| `"present"` | All the other cases. One or more of the last 10 lit frames of camera A or camera B shows two or more ball-like objects anywhere in the full image. Or `last_result` is valid and not `"fail"`, and a frame shows a ball-like object within `2 * r` of a non-tee fixture ball. |

- **Sufficient light** (review of pull request 529). The ball finder needs 40 grey levels above the background, but a frame is lit from 15. Between these limits the finder does not find the fixture. The light of a picture is its 99.9th percentile above its 5th percentile, in the mean of the lit frames of a camera. Below 90 (`DIM_LIGHT_DN`), the check amplifies the mean picture to a light of 200 and searches again. If this search finds what gives `"present"` in full light, the result is `"unknown"`. Below 15 (`MIN_ABSENT_LIGHT_DN`), the result is always `"unknown"`. A fixed limit of the light alone is not possible: an empty mat gives much less light than the fixture (22 against 170 in synthetic pictures).
- The state "session calibration" ends only on `"absent"`, and only after the check gave `"present"` in the same state. `"unknown"` keeps the state. If the check gives `"absent"` and the fixture was never seen in the watch light of this state, the state stays, and a warning tells the user to remove the fixture and to push "Leave calibration state". A new session calibration in the same state keeps this knowledge; the start of a state (also after a restart of the app) does not have it.
- The state stays through a disarm, the removal of the fixture and the next arm. At the next arm, the watch frames with watch flashes give `"absent"`, and the state ends. Then the tee watcher can open the ball gate again.
- The tee watcher can see `B1` at the tee position. It can also see more than one ball near the tee zone and give `ONE BALL ONLY`. Task V3-T10 handles these statuses in the state "session calibration".

What the app does (pull request #202; the calibration frames of the command `calframes`: issue #79; only in stream mode: issue #527, owner decisions of 28 December 2026):

- **The frames.** The strobe must be armed with the ball gate closed, with the fixture on the mat: the start of the step arms: the button of the page `Session calibration`, issue #655 (`ArmForCalibration` in the state "session calibration", without a tee zone; issue #614, [capture app design](capture-app-design.md), section 9.1). An arm of the user (Ready with the tee watch on) that has the watch flashes is also sufficient: the page uses it and does not stop it. The two cameras must be in the stream mode (the default). The controller must have firmware 0.8.0 or later.
  - The app sends `calframes 8` ([controller link](controller-link.md), section 11) and uses the calibration frames of that command. The arm manager sends the command, only while the normal arm of the user runs and the ball gate is closed. The command never arms the strobe, never extends the arm time and never opens the ball gate. A `stop`, a fault, the end of the arm, a lost link, a restart of the controller, the end of the session or the end of the state during the frames ends the session calibration with a message, and the app does not solve the frames that came. After a `cal` end record with the reason of a stop, a disarm, a fault or the end of the arm time, the app never solves the frames, also when the `state` line is lost. After a `cal` end record with a reason, the app solves the frames that came only for these two reasons, and only while the controller still shows the arm: a calibration frame was too late, or the strobe module refused the calibration flashes. Each other reason, also a reason that the app does not know, gives no solve. While the state "session calibration" holds the ball gate, the tee watcher does not ask for `ball present`: a request in the queue would refuse the command `calframes`.
  - **The setting `camera_sync`.** Cameras in stream mode make their images without the camera trigger, and the controller sees no shutter signal. With `camera_sync strobe` (the default) it gives no calibration flash. Thus the app sets `camera_sync` to `delay` for all of a session with cameras in stream mode, before each arm ([capture app design](capture-app-design.md), section 7.3). The session calibration sends no setting itself.
  - **The pictures, by the light in the frame.** The flashes are not synchronized with the cameras: the 8 flashes of one calibration frame (10.5 ms) are in 2 or 3 stream frames. For each calibration frame, the app takes the brightest stream frame of each camera. It uses the light measure of the shots (`flopshot.core.stream`, [shot record format](shot-record-format.md), section 5.7).
    - The time window is a rough one: from the camera trigger to 100 ms (`STREAM_DELAY_MAX_MS`) after the last flash, but not after the next camera trigger. The fixture does not move, thus each lit frame of the window shows the correct scene.
    - A picture is good if the light measure finds it lit, and if its mean level is 3 grey values (`CAL_LIGHT_MIN`) or more above the dark frames of the window. The weakest lit frame of the bench trial had a mean level of 6. A calibration frame with no such stream frame gives no picture for that camera.
    - **Each camera needs 4 good pictures (`CAL_FRAMES_MIN`) or more** of the 8 calibration frames. The solver uses the mean image of each camera, thus the two cameras can have different numbers of pictures. With 4 to 7 pictures, the app solves and gives a warning with the numbers. With fewer, the session calibration fails: "Good pictures: 2 of 8 of camera A, 8 of 8 of camera B.", the cause of the first bad frame, "Each camera needs 4 or more." and what to examine (the lenses, the exposure, the gain, the strobe).
    - The app does not examine if a picture is too bright. With a long exposure, all 8 flashes can be in one frame.
  - **The Missed shot key.** Do not use this key during the calibration frames (approximately 2 s). The app does not refuse it. It sends `dump`, which can make a calibration frame late. The controller then ends the frames, and the calibration record is `partial` or `failed`.
  - **The end of the state during the frames** (`SetSessionCalibrationState(False)`). The core sends no command to the controller. It tells the user that the controller can still give calibration flashes for approximately 2 s, and that Stop (Esc) ends them. The page has no button for this end while the frames or the calculation are in work.
  - **The start button during the frames.** The event `CalibrationStatusEvent` has the field `frames_running`: true from the accepted request until the frames ended (with a solve job or without). The page does not show its start button from the click to the result, or to an end that the controller confirmed. The button never takes the keyboard focus.
  - **The controller data.** The calibration record keeps the `hello` data of the start of the frames, also after a restart of the controller during the frames.
  - Older firmware (protocol version 5 or less): the app refuses the session calibration: "The session calibration needs the controller firmware 0.8.0 or later. Write the newer firmware to the controller."
  - Cameras in trigger mode: the app refuses the session calibration and tells the user to start the app without `--camera-mode trigger`.
  - Before the first `hello` record, the app does not know the controller, and it refuses the session calibration.
  - The presence check uses only the lit watch frames, and the movement check uses the lit watch frames and the frames of the shots. The two checks never use the calibration frames of `calframes` as their new frames.
  - **Bench trial of 28 December 2026** (firmware 0.13.0, the two real cameras in stream mode, 1280 x 800, one frame each 8.0 ms, exposure -6, gain 15, 850 nm filters; without the fixture and without the app). `camera_sync strobe`: no flash. `camera_sync delay`: 64 flashes for 8 calibration frames, 19 lit frames of each camera with mean levels of 6 to 48, and dark frames with 0.0. The brightest frame of each sequence was a good picture (largest pixel 248 to 252). After this trial, the app did a session calibration with the real fixture and a synthetic camera calibration (28 December 2026, issue #527). It got 8 good pictures of each camera. The result was `fail` (`ball_missing`), because the ball finder of that time refused the real balls (issue #530). No session calibration with a real camera calibration is recorded.
- **The start of the state.** The core locks the ball gate (the state "session calibration") only after all the checks that can refuse the session calibration: a camera calibration that applies to the cameras, a fixture file that is valid when it exists (section 13.1), the frames (the strobe is armed in a normal arm with the tee watch on or with the setup light of this step, the two cameras are in the stream mode, no shot record is open, the app takes no pictures for the camera calibration and its burst settings are not in the controller any more ([camera calibration](calibration.md), section 5.5), and no other rule of the arm manager refuses the command), and the calibration record folder on the disk (a disk error refuses with a message). A refused session calibration does not change the state. A missing fixture file does not refuse: the session calibration continues and writes the failed result `no_fixture_definition` (section 14.3), and the state starts as for each other session calibration. The app sends `calframes 8` after the start of the state, when the controller tells that the ball gate is closed. Each step has a time limit (`flopshot/core/calibration.py`). The app examines the image size when the frames are there. If the controller refuses the command, or if a camera has fewer than 4 good pictures at the end of the frames or of a time limit, the session calibration fails with a message. After a session calibration that ended without a result, the state stays active until the presence check or the user ends it.
- **The button "Lock ball gate (fixture on mat)".** The page `Session calibration` has a button that starts the state without a session calibration: the user pushes it before the fixture goes on the mat, so that the tee watcher cannot open the ball gate for the ball `B1`. The state then ends as above (the presence check or the button "Leave calibration state").
- **The presence check uses the full image and only the result of this state** (review R1-N1 of pull request #202; updated by issue #247). Each session calibration starts a new state number, also when the state was active. While the solve job of this state is in flight, no presence check starts and no presence result is used. In every case, `fixture_presence` checks the full image of each of the last 10 lit frames of both cameras for two or more ball-like objects. It searches `merged` regions for multiple circles and checks size, exterior darkness and sphere shading. When a valid non-failed session calibration result exists from this state, `fixture_presence` also checks if a ball-like object is within `2 * r` of a non-tee fixture ball (`B2`, `B3`, `B4`). If `camera_calibration` matches the frame sizes, it projects the non-tee balls with that calibration; else if `last_result` has `matched_balls`, it uses those image coordinates directly. Else (the button, a restart with the state active, a failed result, or a solve error) it runs with `last_result` equal to `None`. Thus a result of an older pose never clears the gate. A single golf ball on the tee near `B1` does not match `B2`, `B3` or `B4`, so it gives `"absent"` after the fixture leaves the mat.
- **Only lit watch frames of this state.** When the state starts (by session calibration or `"Lock ball gate (fixture on mat)"`) or ends, the core clears the stored watch frames of the presence check. It accepts into that list only lit watch frames whose time is at or after the time the state started, and orders them by time. Watch frames captured before the state started cannot end it.
- **A value of `session_calibration_state` that is not valid** in `session.json` locks the gate, with a warning. A missing key means "not active".
- **The end of the state and the tee watcher.** The core runs `fixture_presence` on the lit watch frames of this state, with the window of 2 s and 10 frames above. There is 0.5 s or more between the starts of two checks (issue #532). Only `"absent"` after `"present"` ends the state. When the state ends, the core runs the gate decision of the tee watcher on its current status. If a ball is already still on the tee, the tee watcher opens the gate on that decision or on the next watch frames or ticks. With the tee watch off, the strobe not armed or dark frames, the result is `"unknown"` and the state stays. **In stream mode**, the lit frames are the stream frames with the light of a watch flash ([capture app design](capture-app-design.md), section 7.3; issue #527): approximately 7 each second for each camera in the bench trial, thus more than 10 in 2 s. The state ends by itself as in trigger mode. A watch flash gives less light than the calibration flashes. In three real pictures of each camera with the fixture in the light of a watch flash, the check gave `"present"` with the light of the pictures and with half of it, and `"unknown"` with 0.4 of it or less. The page `Session calibration` tells the user how the state ends. **After the click of the page, the app usually does not see the fixture in the watch flashes** (checked with the simulated controller, issue #655): the strobe goes off after the calibration frames, thus the check never gave `"present"`, and the state does not end by itself. The user then leaves it by hand.
- **New sessions and the state** (owner decision of 14 December 2026, issue #247). A new session starts idle and does not lock the ball gate by default. The app adds no ball-count guard outside this state. The user enters the state while the fixture is on the mat. When the fixture leaves the mat and `fixture_presence` gives `"absent"`, the state ends and the tee watcher controls the gate again.
- **After a restart.** The state is in `session.json` (`session_calibration_state`, [shot record format](shot-record-format.md), section 6.1). When the app opens the same session again, the state is active again and the core gives a warning. A new session does not get the state of an earlier session (decided by the owner, 13 December 2026).
- **A result of an earlier state.** Each start and end of the state, and each session calibration, has a new number. A presence result for the frames of an earlier state does not end the state.
- **The badge** of the main window shows "Calibrating (gate locked)" while the state is active, also when the movement check found a movement (the tooltip then also tells the movement).
- **A movement result of an earlier reference** (a check that ends after a new session calibration) is dropped: it does not latch "moved" on the new session calibration, and the record gets no `movement.json`. Exception: a session calibration that the app solved again after a new camera calibration has the same reference images ([shot record format](shot-record-format.md), section 6.5). A check that was open during that solve stays valid, and a movement that was found stays.
- **The button "Leave calibration state".** The page `Session calibration` has a button that ends the state without the presence check, for example when the cameras cannot see the mat. The button is in a card of its own. The app asks the user first to confirm that the fixture is off the mat, and tells what happens if it is not: the tee watcher takes a ball of the fixture for a golf ball and opens the ball gate of an armed strobe (issue #647). Decided (owner, 13 December 2026): the button stays, with the confirmation.
- **The stricter rule for `"absent"`** (owner decision of 14 December 2026, issue #247). The presence check examines the full image and checks the non-tee balls (`B2`, `B3`, `B4`). Thus moving a calibrated fixture (for example 6 cm, 10 cm or 12 cm along the target line), turning it (for example 5 degrees), or moving it partly out of view keeps `"present"`. An empty mat or a single golf ball on the tee (0.5 m to 0.7 m) gives `"absent"`.
- **The movement check** after the session calibration uses the reference images and their record (`reference_geometry`: the rotation and the size of each camera) of the result ([vision design](vision-design.md), section 6.8; [shot record format](shot-record-format.md), section 6.5).

## 15. Limits of the fixture

- **The fixture does not replace the camera calibration.** One view of a small object does not give the lens data (focal length, centre of the image, distortion). The fixture solver uses the camera calibration. It examines it, and corrects only the length of the baseline.
- **The fixture examines only balls that do not move.** It does not examine the times of the flashes, the speed, the blur of a ball that moves, or the association of the ball images. The launch angles and the spin of a real shot need a different source: the milestone "Reference data" (issue #138).
- **The fixture examines a small volume.** The balls are in a volume of approximately 200 mm x 120 mm x 130 mm at the tee. The ball of a shot goes outside this volume, to the edges of the image. The errors of the lens data can be larger there.
- **The fixture gives the plane of the mat.** It gives the horizontal plane only when the user adjusts the mat with the spirit level, and then only within approximately 0.25 degrees (section 10).
- **The fixture cannot find a pointing error of the user** (section 9.3), or a shift of a ball after the measurement (section 14.3). The reference data of issue #145 can find a constant aim offset or level offset of a session.
- **The temperature changes the part.** 20 K gives 0.14 % on each dimension (section 12.3).
- **The accuracy of section 5.4 does not include the errors of the camera calibration and of the measurement of the part.** The synthetic tests (task V3-T8) include these errors.
- **The correction of the scale is correct near the distance of the session calibration** (section 14.3).
- **The range is 0.50 m to 0.78 m from camera A. Best: 0.60 m to 0.70 m.** The ball mark of enclosure version 2 (0.703 m) is correct. A session calibration outside this range fails (section 14.3).

## 16. Safety

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. DO NOT LOOK AT THE EMITTERS WHEN THE BOARD HAS POWER. THE RADIATION CAN CAUSE INJURY TO YOUR EYES.**

**WARNING: THE STROBE FLASHES DURING THE SESSION CALIBRATION. READ [THE SAFETY DOCUMENT](../../docs/safety.md) BEFORE YOU USE THE CALIBRATION FLASHES.**

**WARNING: KEEP 100 MM OR MORE BETWEEN THE EMITTERS AND THE EYES OF PERSONS AND ANIMALS. THE EXPOSURE VALUES OF THE CALIBRATION FLASHES ARE CALCULATED. NO PERSON MEASURED THEM.**

This document gives no exposure values. [The safety document](../../docs/safety.md), section 2.5, gives the exposure and the distances of the calibration flashes (task V3-T9, issue #132). They are a calculation, not a measurement.

How the fixture design helps:

- The user points the fixture before the strobe is armed. The user arms the strobe (Ready key, or the start of the session calibration, issue #614) only after the pointing.
- The user points the fixture from behind it (the -X side). The eye looks along +X. The unit is on the -Y side, 0.50 m to 0.78 m from the fixture, and looks to +Y. Thus the eye does not look at the emitters, and is not between the unit and the fixture.
- The user can point the fixture with the camera of a phone (section 9.1). Then the eye is not near the mat.
- The spirit level and the marks are on the top of the fixture. The user reads them from above or from behind. No feature is on the side of the fixture that is near the unit.
- After the user arms the strobe, the user does not touch the fixture. The user goes away from the unit, to the computer. The user does not stand in front of the unit (on the +Y side, where the player stands).
- The app tells the user to move, point or remove the fixture only when the strobe is not armed (task V3-T5).
- Keep children and animals away from the unit during the session calibration.

## 17. Sequence for the user

The vision plan (section 4.4) gives the full sequence. The cameras must be in the stream mode (the default), and the controller must have firmware 0.8.0 or later. For the fixture:

1. Remove the tee. Put the fixture on a flat part of the mat with `B1` at the tee position and the far row away from the unit (section 4).
2. Look at the spirit level. If the bubble is not in the circle, make the mat level (for example with thin plates under the mat), or continue without an adjustment.
3. Point the fixture with the sight line (section 9.1). Release it with care.
4. Go to the computer. On the page "Session calibration" of the app (menu "Tools", "Session calibration..."), tell the app if you made the mat level with the spirit level ("Level reference"). Then push "Start the calibration: this arms the strobe". You do not push R. The app arms the strobe with the ball gate closed, takes the pictures and stops the strobe.
5. The app shows the result. If the result is `fail`, do the instruction of the app. Point the fixture again only when the strobe is not armed.
6. Remove the fixture only when the strobe is not armed. Put the tee back. The ball gate stays closed until the state "session calibration" ends (section 14.6). Push "Leave calibration state..." on the page, only after the fixture is off the mat. If the app saw the fixture before in the watch flashes of an arm with R, the state ends by itself after the next arm.

## 18. Left-handed players

This document is for right-handed players only. For a left-handed player the unit is on the +Y side. Then the far row must be on the -Y side: a mirror image of the fixture, with a negative sign in the mirror check (section 5.5), and a different fixture definition.

## 19. Assumptions

1. Revision 3: camera B is 0.25 m from camera A, toward the target along the target line, each camera turned 11.8 degrees toward the other (in camera frame A: approximately 0.245 m along X and 0.051 m along Z) (owner decision of 10 December 2026, section 6.1). Revision 2 (the script of Appendix A): 100 mm with parallel optical axes; the script also examined 60 mm and 150 mm.
2. Revision 3: level cameras 0.10 m above the mat, the view centred on the shot (the tee 0.08 m from the left edge of the common view). Revision 2: the cameras point at the fixture, and the fixture is near the centre of the common view; the camera height is 0 m to 0.30 m. Camera A is 0.20 m behind to 0.20 m in front of the reference point (section 6.1, the first value of the placement limit).
3. The error of a ball centre is random and the same in the two cameras in the calculation of section 5.4. Requirement FX-1 gives the permitted total error. No person measured this error.
4. No lens distortion in the script. The camera calibration corrects the distortion in the real system.
5. The golf balls have a diameter of 42.67 mm to 42.80 mm.
6. Carbon-black PLA or PETG is dark at 850 nm. Task V3-T11 examines this.
7. The user can remove the tee from the mat, or uses the rule of section 4.
8. The user has a digital caliper of 200 mm and a height gauge (owner decision).
9. The simulator software shows a target point on the screen that gives the target line (section 9.3).
10. Approximately 4 m from the ball to the screen (for the pointing estimate).
11. PLA expands by approximately 68 × 10⁻⁶ per K.

## 20. Items that are open

| Item | Who |
| --- | --- |
| Done for the decided arrangement (revision 3): FX-1 for the baseline of 0.25 m (section 5.4). Open: the placement window in pixels (section 6.2), the gaps of the sights and the posts (section 6.4) and the full placement limit (section 6.1) for the cameras turned toward each other (camera geometry study, O6). Calculate FX-1 again if the real camera height or placement is different. | Task V3-T3 (#77), V3-T4 (#78) |
| The measured unit (issue #218): FX-1 and the fixture in the view are calculated with first values of a rough tool (sections 5.4 and 6.1). Calculate them again with the camera calibration of the app. Not calculated for the measured lens: sections 5.3, 6.2, 6.3 and 6.4. The decision on the value of FX-1 (0.239 or 0.241 pixel) | Owner; camera geometry study, items O21 and O22 |
| Reflection of the body, the balls and the spirit level at 850 nm (sections 7 and 10) | Task V3-T11 (#134) |
| The real error of a fixture-ball centre (requirement FX-1) and the floor σfloor of section 14.2, step 10. First the acceptance conditions AC3 and AC4 of [the vision design](vision-design.md), section 9.13, on the rendered fixture frames of the camera geometry study: the detector (V4-T1) meets FX-1 on them (0.117 px at 0.7 m with the strobe of the study, 0.216 px with the strobe of the enclosure; issue #188, camera geometry study section 19), and the reference estimator of the study does not meet FX-1. The outline circle of the fixture solver (section 14.2, step 3) does not meet FX-1 on synthetic balls. The fit for balls with marks (step 6, issue #535) meets it on synthetic balls. Its error on the real balls is not measured: do it with the first camera calibration of the present arrangement | Tasks V4-T1 (#83), V3-T4 (#78) and V12-T2 (#120) |
| A method to measure `aim_offset_deg` | Task V3-T3 (#77) |
| A caliper can reach each pair of balls (section 12.1) | Task V3-T3 |
| The flash pattern of the calibration frames. The first value is 8 flashes of 40 us, 1500 us apart ([controller link](controller-link.md), section 11). The exposure calculation is done ([safety document](../../docs/safety.md), section 2.5). The light was sufficient in the bench trials of 28 December 2026 at approximately 0.61 m (section 14.2). Open: the light at 0.7 m and with other camera settings | Task V3-T9 (#132) |
| The function `fixture_presence` and the statuses of the tee watcher in the state "session calibration" (section 14.6). Stricter rule for `"absent"` done (issue #247, 14 December 2026). | Tasks V3-T4 (#78) and V3-T10 (#133), issue #247 |
| The pointing error of real users (section 9.3) | Task V12-T1 |
| A constant aim offset or level offset of a session, from the reference data | Issue #145 |

## 21. Complete when

A person can make the 3D model of the fixture from sections 5, 8, 9, 10 and 11, and the measurement from section 12.
A developer can write the fixture solver from sections 4, 5, 13 and 14.

## Appendix A. Geometry check

A Python script (NumPy and SciPy) calculated the numbers of sections 5, 6, 8, 9 and 12. The script is not in the repository. The pull request of this document gives it.

### A.1 Camera model

Pinhole cameras: f = 1333.3 pixels, image 1280 x 800, centre of the image at (639.5, 399.5). No lens distortion. Camera B at the baseline b along the X axis of camera A. Parallel optical axes, which point at the point (65, 40, 65) mm of the fixture. Ball diameter 42.67 mm.
The image of a ball is the image of the sphere outline: centre and minor semi-axis of the ellipse.

### A.2 Accuracy (section 5.4)

A linear least-squares model of the fit of step 8 (section 14.2). The observations are the centres of the four balls in the two cameras (16 values). The noise is σc on each value. The unknowns are three angles and three positions of the fixture, and the scale error ε (seven values). The covariance is σc² (JᵀJ)⁻¹, with the Jacobian J from numerical derivatives. Requirement FX-1 is the largest σc that gives an aim and a level of 0.1 degree or less and 3 × the uncertainty of ε of 0.3 % or less.

### A.3 View and gaps (section 6)

Distances 0.5 m to 0.7 m. Camera A 0.20 m behind to 0.20 m in front of the reference point (and 0.25 m for the comparison of section 6.3). Camera heights 0 m to 0.30 m. Baselines 60 mm, 100 mm and 150 mm.
For each position and each camera: the gap between the outlines of each pair of ball images, and the gap between each ball outline and the image of each dark part (sights and posts) that is nearer to the camera than the ball.

### A.4 What each ball gives (section 5.2)

Uncertainty (1 sigma, degrees) with b = 100 mm and σc = 0.1 pixel. Turn about Z / tilt about Y / tilt about X, and uncertainty of ε:

| Balls | 0.5 m | 0.7 m |
| --- | --- | --- |
| All four | 0.029 / 0.017 / 0.024, ε 0.037 % | 0.038 / 0.023 / 0.034, ε 0.052 % |
| Without `B1` | 0.060 / 0.038 / 0.060, ε 0.077 % | 0.079 / 0.051 / 0.079, ε 0.105 % |
| Without `B2` | 0.056 / 0.038 / 0.060, ε 0.080 % | 0.075 / 0.051 / 0.079, ε 0.108 % |
| Without `B3` | 0.040 / 0.020 / 0.030, ε 0.041 % | 0.051 / 0.026 / 0.042, ε 0.058 % |
| Without `B4` | 0.034 / 0.019 / 0.029, ε 0.041 % | 0.045 / 0.025 / 0.040, ε 0.058 % |
| Four balls, but `B3` and `B4` at Y = 0 | 0.091 / 0.013 / 0.151, ε 0.036 % | 0.180 / 0.018 / 0.299, ε 0.051 % |

The last row shows why the far row is 80 mm farther from the unit.

### A.5 Measurement (section 12)

The script made a simulated printed part: the design positions with a random error of 0.15 mm (1 sigma) on each coordinate. It calculated the values that a caliper and a height gauge show (rounded to 0.01 mm), then the positions with the fit of section 12.2. The largest difference from the simulated part was 0.008 mm. This includes only the rounding. Section 13.3 gives these values.
For the error budget of section 12.3, the script added random errors to the spans and the heights (300 simulated measurements), and moved the far row of the real part by 0.1 mm relative to the fixture definition.

### A.6 Match of the names (section 14.2, step 6)

For each of the 23 other orders of the names, the script calculated the RMS of the six distance differences, before and after the best scale factor. The smallest values are 11.49 mm and 11.48 mm.
