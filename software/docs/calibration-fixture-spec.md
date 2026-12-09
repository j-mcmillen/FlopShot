# FlopShot calibration fixture specification

## 1. About this document

This document specifies the calibration fixture.
The calibration fixture is a 3D-printed part that holds four golf balls at known positions.
The user puts it on the mat at the tee position at the start of a session and points it along the target line.
The fixture solver uses its images to find the aim, the level and the distance from the unit to the ball, and to examine the camera calibration.

A person can make the 3D model (task V3-T3, issue #77) from this document.
A developer can write the fixture solver (task V3-T4, issue #78) from this document.

The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.
[The glossary](../../docs/glossary.md) gives the technical names.
[The vision plan](vision-plan.md) (sections 4.3, 4.4 and 7) gives the scope.
Issue #67 is the record of this specification (task V1-T5).

Values that show "(first value)" or "(first target)" are not measured.
Change them when the camera geometry study (task V2-T6, issue #74), the infrared examination (task V3-T11, issue #134) and the first printed fixture give data.

## 2. Status

**Status: draft, 8 December 2026.** No person made a model or a print of the fixture. No code of the fixture solver exists.
A short script (not in the repository) calculated the geometry numbers of this document. Appendix A gives the method and the results.

The enclosure is not designed. The position of camera B relative to camera A is not known.
Section 6 states the assumptions for the cameras. Task V2-T6 gives the real requirement.

## 3. Summary

| Item | Value | Section |
| --- | --- | --- |
| Balls | Four golf balls, `B1` to `B4`, at three heights, not in one plane | 5 |
| Reference point | On the bottom plane of the base, directly below the centre of `B1` | 4 |
| Pointing feature | Sight line along the target line: a rear notch and a front post, 202 mm apart. Also a long straight edge. | 9 |
| Spirit level | Recommendation: a pocket for a bought circular spirit level. Decision for the owner. | 10 |
| Ball seat | Circular edge of 18.0 mm diameter. The ball is bonded with adhesive. | 8 |
| Body | Matte black PLA or PETG with carbon-black pigment (first value) | 7 |
| Base | 210 mm x 140 mm x 8 mm. Height of the print 96 mm. One piece. | 11 |
| Printer bed | 220 mm x 220 mm or larger | 11 |
| Measurement | The user measures the ball diameters, the ball heights and the six ball-to-ball spans with a 200 mm caliper | 12 |
| Fixture definition | JSON data with `fixture_id`, design positions and measured positions, in metres | 13 |
| Accuracy of the fixture solver (calculated, 1 sigma, 0.1 pixel centre error, baseline 100 mm) | Aim 0.034 degrees at 0.5 m and 0.061 degrees at 1.0 m. Level 0.029 degrees and 0.055 degrees. Scale 0.037 % and 0.074 %. | 5.4 |
| Pointing error of a person (estimate) | Approximately 0.4 degrees (1 sigma, first value). The fixture solver cannot find this error. | 9.3 |

## 4. Fixture frame and reference point

[The frame document](vision-frames.md) (task V1-T2) defines the frames. This document uses the fixture frame (`fixture`) as follows:

- The origin is the reference point.
- +X is along the target line, to the target.
- +Z is up, perpendicular to the bottom plane of the base. The bottom plane of the base is the plane of the mat.
- +Y is to the left of the target line (right-handed axes). The unit is on the -Y side and looks to +Y.
- The data uses metres. The tables of this document use millimetres.

**Reference point.** The reference point is the point on the bottom plane of the base (Z = 0) directly below the centre of ball `B1`.
Thus `B1` is where the ball of a shot is. The user puts `B1` where the ball of a shot goes.

How the user finds the reference point on the part:

- `B1` is directly above it. The user puts `B1` at the tee position.
- Two V-notches, one on the near edge and one on the far edge of the base, are at X = 0. The line between them goes through the reference point.
- The sight line (section 9) is in the plane Y = 0. It goes over `B1`.

Remove the tee before you put the fixture on the mat. If the tee cannot be removed, put `B1` immediately next to the tee, on the target line.

**Accuracy of the placement.** Each shot measures the position of its own ball (vision plan, section 4.3). The target frame of each shot has its origin at that ball.
Thus the reference point needs only an approximate placement: within 20 mm of the tee position (first value).
The distance from the unit to the reference point is used for the range check (0.5 m to 1.0 m) and to show the tee position in the images.

**Measured frame.** The printed part is not exactly the model. For the measured positions (section 12), the frame is defined from the balls:

- Z = 0 is the plane of the bench on which the base stands during the measurement.
- The origin is directly below the measured centre of `B1`.
- +X is the horizontal direction from the centre of `B1` to the centre of `B2`. Thus the measured `B2` has Y = 0.

The design puts the sight line on the line from `B1` to `B2` (section 9). Thus the two definitions agree within the tolerances of section 11.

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
- The far row is higher than the near row, thus the near row does not hide it (section 6.3).
- All the balls are on the far side of the reference point (Y ≥ 0). Thus no ball is nearer to the unit than the reference point. At the minimum distance of 0.5 m, no ball is nearer than 0.5 m.

### 5.2 What each ball gives

| Ball or pair | What it gives |
| --- | --- |
| `B1` | The reference point (origin). The position of the ball of the shots. |
| `B1` and `B2` | The direction of the target line in the image (130 mm along X). Its tilt up or down gives the level along the target line. The pair gives the scale along the image. |
| `B3` and `B4` (far row) | The far row is 80 mm deeper than the near row. When the fixture turns about Z, the far row moves to the left or right in the image, relative to the near row. Thus the far row gives the aim with the accuracy of the image position, not with the accuracy of the depth. The far row also gives the level across the target line (it moves up or down in the image when the fixture tilts about X). |
| Depth difference (near row to far row) | The disparity between camera A and camera B changes from the near row to the far row. This examines the scale of the depth, thus the position of camera B relative to camera A. |
| `B4` | `B4` is not in the plane of `B1`, `B2` and `B3`. Thus a mirror image of the fixture does not fit (section 5.5). The three heights examine the vertical scale. |
| Four balls, not three | Three balls give a fit with no redundancy. The fourth ball gives a residual that the solver examines (section 14). It also makes each ball different by its distances (section 5.5). |

Appendix A.4 gives the accuracy with one ball removed. Without the far-row depth offset (all balls at Y = 0), the aim error at 1.0 m is 0.37 degrees, not 0.052 degrees.

### 5.3 Length, ball-centre accuracy and the accuracy of the aim and the level

These values come from the lens (interface constants):

- Focal length f = 4 mm / 3 micrometres = 1333.3 pixels.
- At 0.5 m, 1 pixel is 0.375 mm. At 1.0 m, 1 pixel is 0.750 mm.
- Ball image radius: 56.9 pixels at 0.5 m, 28.5 pixels at 1.0 m.

Let σc be the error (1 sigma) of a ball centre in one image, in pixels. Let D be the distance, b the camera baseline and L the length between two balls along X.

- Position error across the line of sight: σlat = D × σc / f.
- Depth error from two cameras: σdepth = D² × √2 × σc / (f × b).
- Tilt of the line `B1`-`B2` up or down (from image positions): σ ≈ √2 × σlat / L.
- Turn of the line `B1`-`B2` about Z (from depth only): σ ≈ √2 × σdepth / L.

Example with σc = 0.1 pixel (first value), b = 100 mm (assumption, section 6.1), L = 130 mm:

| Distance | σlat | σdepth | Tilt from `B1`-`B2` | Turn from `B1`-`B2` (depth only) |
| --- | --- | --- | --- | --- |
| 0.5 m | 0.038 mm | 0.265 mm | 0.023 degrees | 0.165 degrees |
| 1.0 m | 0.075 mm | 1.061 mm | 0.047 degrees | 0.661 degrees |

The depth error increases with D². Thus two balls along the target line alone do not give the aim at 1.0 m to 0.2 degrees. That needs L = 430 mm. This is larger than the common view at 0.5 m (section 6.2) and larger than a printer bed.
The far row solves this problem: it gives the turn about Z from image positions (σlat), not from depth (σdepth).

### 5.4 Accuracy of the full fit

The fixture solver fits the known fixture (four balls) to the ball centres of the two cameras (section 14.2). The script calculated the errors of this fit (Appendix A).
Camera A is on the perpendicular from the reference point, 0.10 m above the mat, and points at the centre of the fixture.
"Aim" is the error of the direction of the fixture +X axis. "Level" is the error of the direction of the fixture +Z axis. Values are 1 sigma, in degrees.

Baseline b = 100 mm (assumption):

| Distance | σc (pixels) | Turn about Z | Tilt about Y | Tilt about X | Aim | Level | Distance error | Scale error |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.5 m | 0.05 | 0.015 | 0.009 | 0.012 | 0.017 | 0.014 | 0.06 mm | 0.019 % |
| 0.5 m | 0.10 | 0.029 | 0.017 | 0.023 | 0.034 | 0.029 | 0.12 mm | 0.037 % |
| 0.5 m | 0.20 | 0.058 | 0.034 | 0.046 | 0.068 | 0.057 | 0.23 mm | 0.074 % |
| 0.5 m | 0.50 | 0.146 | 0.086 | 0.115 | 0.169 | 0.143 | 0.58 mm | 0.186 % |
| 1.0 m | 0.05 | 0.026 | 0.016 | 0.022 | 0.030 | 0.027 | 0.21 mm | 0.037 % |
| 1.0 m | 0.10 | 0.052 | 0.032 | 0.045 | 0.061 | 0.055 | 0.41 mm | 0.074 % |
| 1.0 m | 0.20 | 0.104 | 0.063 | 0.089 | 0.122 | 0.109 | 0.82 mm | 0.149 % |
| 1.0 m | 0.50 | 0.260 | 0.158 | 0.223 | 0.304 | 0.273 | 2.06 mm | 0.372 % |

With b = 60 mm the aim and the level are almost the same (the far row gives them from image positions). The scale error increases: 0.053 % at 0.5 m and 0.104 % at 1.0 m (σc = 0.1 pixel).

Result for the first targets of the plan (aim and level 0.2 degrees, distance 5 mm, scale error of 0.5 % found):

- Aim and level: for an error of 0.2 degrees at 2 sigma, the aim needs 0.1 degree at 1 sigma. Thus σc must be 0.16 pixel or less at 1.0 m (first target for the detector).
- Distance: 5 mm is easy. The error is less than 2.1 mm at 1.0 m also with σc = 0.5 pixel.
- Scale: the check must find an error of 0.5 %. With the limit of 0.3 % (section 14.3), the scale error must be 0.1 % or less at 1 sigma. Thus σc must be 0.13 pixel or less at 1.0 m with b = 100 mm, and 0.1 pixel or less with b = 60 mm.
- The fixture solver uses all the calibration frames of a session calibration. The random part of σc decreases with the square root of the number of frames. A constant error (for example, of the camera calibration or of the seat) does not decrease.

These values do not include the errors of the camera calibration and of the measured positions. They are the errors that the ball centres cause.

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
- A rotation or a mirror of the arrangement that gives the same set of distances is a change of the ball names that keeps each distance. The script examined all 23 changes of the names of four balls (all the permutations except the identity). For each change, at least one distance changes by 15.65 mm or more. Thus no rotation and no mirror of the arrangement gives the same distances with different balls.
- A mirror image of the full fixture has the same distances with the same names. The sign of the volume tells it: (B2 − B1) × (B3 − B1) · (B4 − B1) = +260 000 mm³ for the design. A mirror image gives a negative value. The fixture solver examines this sign (section 14.3). It cannot make this check with three balls, because three balls are always in one plane.
- Thus the solver finds the name of each ball from its distances, and the direction of the fixture from the names. It cannot read the direction incorrectly.
