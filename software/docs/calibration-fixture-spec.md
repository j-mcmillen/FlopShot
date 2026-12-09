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

## 6. View of the two cameras

### 6.1 Assumptions for the cameras

The enclosure is not designed. The script uses these assumptions. Task V2-T6 gives the real values.

- Pinhole cameras with no lens distortion, 1280 x 800 pixels, f = 1333.3 pixels.
- Camera B is at the baseline b from camera A, along the X axis of camera A (thus approximately along the target line). The two optical axes are parallel.
- **Assumption: b = 100 mm.** The script also examined b = 60 mm and b = 150 mm.
- The optical axes point at the centre of the fixture, the point (65, 40, 65) mm. The shots need the view at the tee, thus the fixture is near the centre of the view.
- The camera height above the mat is 0 m to 0.30 m. The position of camera A along the target line is 0.25 m behind to 0.25 m in front of the reference point. The distance from camera A to the reference point is 0.5 m to 1.0 m.

### 6.2 The fixture in the common view

One camera sees approximately 0.48 m x 0.30 m at 0.5 m. With parallel axes, the common view of the two cameras is smaller by the baseline:

| Depth | One camera | Common view (b = 100 mm) |
| --- | --- | --- |
| 0.5 m | 480 mm x 300 mm | 380 mm x 300 mm |
| 0.6 m (far row at 0.5 m) | 576 mm x 360 mm | 476 mm x 360 mm |
| 1.0 m | 960 mm x 600 mm | 860 mm x 600 mm |

The balls of the fixture fill this part of the image (outline of all the balls, camera A on the perpendicular, 0.10 m above the mat):

| Distance | One camera (width x height) | Both cameras together (width) | Free width | Free height |
| --- | --- | --- | --- | --- |
| 0.5 m | 461 x 327 pixels | 733 pixels of 1280 (b = 100 mm) | 547 pixels | 473 pixels |
| 1.0 m | 230 x 165 pixels | 364 pixels of 1280 (b = 100 mm) | 916 pixels | 635 pixels |

With b = 150 mm, the two cameras together need 870 pixels at 0.5 m. Thus the fixture is fully in the view of the two cameras at 0.5 m for all three baselines.

Requirement for the setup (first value): at 0.5 m, the centre of the fixture must be within 270 pixels (approximately 100 mm) horizontally and within 230 pixels (approximately 85 mm) vertically of the centre of the common view. At 1.0 m the free space is approximately three times larger.
The session calibration in the app (task V3-T5) can show the outline of the fixture in the setup preview. If a ball is not fully in the image of each camera, the fixture solver stops with the reason `ball_missing` (section 14.4).

At 1.0 m, the ball images have a radius of approximately 28 pixels. The far row is farther: its ball images have a radius of approximately 26 pixels at 1.0 m. The detector must accept radii of 26 to 60 pixels for the session calibration (first value).

### 6.3 No ball hides a different ball

The unit is on the -Y side and looks to +Y. A ball that is nearer to the unit can hide a ball that is farther.

- The far row is 80 mm farther and 58 mm to 83 mm higher than the near row. The bottom of the far-row balls (68.7 mm) is above the top of the near-row balls (53.3 mm). Thus the near row cannot hide the far row when the camera is at the height of the mat or higher.
- The script examined all the camera positions of section 6.1 (distance 0.5 m, 0.75 m and 1.0 m), with b = 60 mm, 100 mm and 150 mm, for the two cameras.
- Result: the smallest gap between the outlines of two ball images is 12.0 pixels (0.25 times the ball radius), for `B1` and `B3`. This is at 0.5 m, with camera B 0.25 m behind the reference point at the height of the mat (b = 100 mm). In all other positions the gap is larger.
- Requirement (first value): the gap between two ball images is 0.25 times the ball radius or more. The detector must separate two ball images with this gap.

### 6.4 Parts of the fixture in front of a ball

The dark parts of the fixture must not hide a part of the outline of a ball. The script examined the sights and the posts of the far row, with the camera positions of section 6.3. It counted only the parts that are nearer to the camera than the ball.

| Ball | Part | Smallest gap to the ball outline |
| --- | --- | --- |
| `B3` | Rear sight | 9.7 pixels (0.20 times the radius) |
| `B1` | Rear sight | 19.3 pixels (0.33 times the radius) |
| `B2` | Front sight | 24.0 pixels (0.37 times the radius) |
| `B3` | Post of `B4` | 39.8 pixels (0.76 times the radius) |

The post under a ball hides the bottom of that ball. Section 8 gives this effect.

## 7. Material, colour and the detector

The cameras see only strobe light through the 850 nm filters. A calibration frame can include the light of more than one calibration flash (task V3-T9). The fixture body gets this light too.

### 7.1 Body

- The body must be dark at 850 nm. Thus the balls are the only bright objects of the fixture.
- Recommendation (first value): matte black PLA or PETG with carbon-black pigment. Carbon black absorbs near-infrared light.
- Do not use white, grey or coloured filament, transparent filament, "silk" or glossy filament, or filament that shines in the dark.
- Some black plastics have a dye that lets near-infrared light through or reflects it. These plastics can be bright in the images. The datasheet of a filament usually does not give the reflection at 850 nm. Thus examine the filament (item below).
- Requirement (first target): in a calibration frame, the mean grey level of the body is 25 % of the mean grey level of a ball image or less. No part of the body is saturated.

**Item to examine (task V3-T11, issue #134):** record a printed sample of the selected filament next to a golf ball with the 850 nm lamp, through the filter. Give the grey levels of the sample and of the ball. If the body is too bright, select a different filament or paint the body with a matte black paint that is dark at 850 nm, and examine it again.

### 7.2 No part that looks like a ball

- The fixture has no round hole, round boss or round edge with a diameter of 20 mm to 80 mm that the cameras can see, except the seats under the balls.
- The seats are under the balls (section 8). The posts are cylinders. From the side, a cylinder shows as a rectangle, not as a circle.
- The sights are thin plates (section 9). They are 12 mm or more from the nearest ball in X.
- The spirit level (if the owner selects it, section 10) has a diameter of 16 mm or less, is near the base and is at the near edge, between `B1` and `B2` in X.
- Letters and marks on the body are engraved 0.6 mm deep, not printed in a different colour.

### 7.3 Balls

- Use four new white golf balls of one model. Do not use balls with a colour, a matte coloured paint or large printed patterns.
- Turn the logo and the number of each ball to +Y and up (away from the unit) before you bond it. A dark mark can cut the image of a ball (vision plan, section 7).
- Do not use marked balls (the balls for the spin) in the fixture.

## 8. Ball seats

### 8.1 Seat

Each ball sits on a circular edge (the seat ring):

| Item | Value |
| --- | --- |
| Diameter of the seat ring | 18.0 mm (ring radius rs = 9.0 mm) |
| Edge of the ring | 0.3 mm x 45 degrees chamfer |
| Height of the ball centre above the ring | √(R² − rs²) = 19.34 mm for R = 21.335 mm |
| Outer diameter of the seat (post or pedestal) | 22.0 mm |
| Space under the ball inside the ring | 2 mm or more |
| Height of the seat ring, `B1` and `B2` | Z = 12.66 mm (on a pedestal on the base) |
| Height of the seat ring, `B3` | Z = 70.66 mm (top of a post) |
| Height of the seat ring, `B4` | Z = 95.66 mm (top of a post) |

How the seat makes the centre independent of the ball diameter:

- The seat ring is a circle. The ball touches it on a full circle. Thus the centre of the ball is always on the axis of the ring. X and Y of the centre do not change with the diameter.
- Z of the centre changes with the diameter: dZ/dR = R / √(R² − rs²) = 1.10 for rs = 9 mm. A ball that is 0.1 mm larger in diameter has its centre 0.055 mm higher.
- A golf ball has a minimum diameter of 42.67 mm and no maximum. The user measures the diameter of each ball and the height of each ball (section 12). Thus the measured positions include this change.
- A smaller ring decreases dZ/dR, but holds the ball less well. A larger ring hides more of the ball (section 8.2). The ring radius of 9 mm is a compromise (first value).

### 8.2 The seat hides the bottom of the ball

The ball is in the seat below the ring. The seat hides the bottom 50 degrees of the outline of the ball (the part below the ring, for a camera at the height of the ball).
The detector must not fit a circle to the edge between the ball and the seat. The fixture solver knows where the seat is. It removes the edge points in the sector of 60 degrees at the bottom of each ball image (first value) before the circle fit, or it uses a robust circle fit.

### 8.3 How the ball stays in the seat

- Bond each ball to its seat with a two-part epoxy adhesive (first value). Apply a small quantity on the ring. Put the ball on the ring, and push it down while the adhesive cures.
- The adhesive must not come above the ring. Thus the outline of the ball stays clean.
- Do not move the balls after the measurement. If you remove or replace a ball, measure the fixture again and give it a new `fixture_id` (section 13).

## 9. Pointing feature

### 9.1 Sight line

The sight line is the primary pointing feature. It is in the plane Y = 0, on the line from `B1` to `B2`.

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
The user can put an alignment stick or a straight board along this edge, then align the stick with the target.
The edge is 30 mm to the right of the target line. Thus a stick along the edge must point at a point 30 mm to the right of the target. This error is small for a stick that is parallel to the target line, but the user must not point the edge at the target itself.
The long edge is less accurate than the sight line. Use the sight line.

### 9.3 Estimate of the pointing error

The fixture solver gives the direction of the fixture. It cannot find if the user pointed the fixture incorrectly. This error goes into the horizontal launch angle of each shot of the session (vision plan, section 7).

| Cause | Estimate (first value) |
| --- | --- |
| The blade is not in the centre of the notch (0.3 mm over 202 mm) | 0.09 degrees |
| The fixture moves when the user releases it (0.2 mm at each end, 210 mm) | 0.11 degrees |
| The sights and the seats of `B1` and `B2` are not on one line (tolerance of section 11, root sum square) | 0.07 degrees (0.14 degrees worst case) |
| The user does not know the target point exactly (25 mm at 4 m) | 0.36 degrees |
| Total (root sum square) | Approximately 0.4 degrees |

The largest cause is not the fixture: it is the target point on the screen. No person measured these values. Task V12-T1 can measure the pointing error with real users (repeat the pointing ten times and compare the aims).

## 10. Spirit level: decision for the owner

**Recommendation:** the base has a pocket for a bought circular spirit level (bull's-eye level), and the user installs one. The app does not read the spirit level.

Reason:

- The fixture gives the plane of the mat, not the horizontal plane. If the mat is not level, the vertical launch angle has an offset (vision plan, section 7).
- FlopShot has no other reference for the horizontal plane. The board has no accelerometer.
- A circular spirit level costs little and shows a tilt of the mat in the two directions. With a vial of 30 arc minutes for 2 mm, a person sees a tilt of approximately 0.25 degrees (first value, from the datasheet of the vial that you buy).
- The user then makes the mat level (for example with thin plates under the mat), or accepts the offset.

Alternative: no spirit level. Then the level of the session is the plane of the mat, and the user must know that the floor is level.

| Item | Value (if the owner selects the spirit level) |
| --- | --- |
| Pocket | Diameter to suit the vial (14 mm to 16 mm), depth to suit the vial |
| Position | Centre at X = 65 mm, Y = -18 mm (near edge, between `B1` and `B2`) |
| Top of the vial | Not higher than Z = 14 mm |

The vial is clear plastic with liquid. It can reflect the strobe light.
**Item to examine (task V3-T11):** record the vial in the infrared images. If it shows as a bright spot near a ball image, move the pocket or cover the vial during the calibration flashes.

**OWNER DECISION: SPIRIT LEVEL, YES OR NO.** The design in section 11 includes the pocket. If the owner says no, remove the pocket. Nothing else changes.

## 11. Part dimensions, tolerances and print

### 11.1 Base and features

| Feature | Dimensions (mm, fixture frame) |
| --- | --- |
| Base | Rectangle X from -40 to +170, Y from -30 to +110 (210 x 140). Thickness 8.0 (Z from 0 to 8). Corner radius 5. Bottom face flat. |
| Pedestal of `B1` | Cylinder, diameter 22.0, axis at X = 0, Y = 0, from Z = 8 to the seat ring at Z = 12.66 |
| Pedestal of `B2` | Cylinder, diameter 22.0, axis at X = 130, Y = 0, from Z = 8 to Z = 12.66 |
| Post of `B3` | Cylinder, diameter 22.0, axis at X = 35, Y = 80, from Z = 8 to Z = 70.66. Fillet radius 4 at the base. |
| Post of `B4` | Cylinder, diameter 22.0, axis at X = 95, Y = 80, from Z = 8 to Z = 95.66. Fillet radius 4 at the base. |
| Seat ring (each seat) | Hole of 18.0 diameter in the top face of the pedestal or post, 4.0 deep, with the edge chamfer of section 8.1 |
| Rear sight | Section 9.1 |
| Front sight | Section 9.1 |
| V-notches for the reference point | Two V-notches at X = 0: in the near edge (Y = -30) and in the far edge (Y = +110). 90 degrees, 2.0 deep. |
| Pocket for the spirit level | Section 10 (if the owner selects it) |
| Engraved marks, 0.6 deep | "B1" to "B4" near each seat. An arrow with the word "TARGET" along +X. The word "UNIT SIDE" along the near edge. The `fixture_id` (written by the user with a marker, or engraved). |

Height of the print without the balls: 95.66 mm (post of `B4`). Height with the balls: 136.3 mm.

The ball centres are at the positions of section 5.1 when R = 21.335 mm.

### 11.2 Tolerances of the printed part

The user measures the ball positions after the print (section 12). Thus the ball positions need only a coarse tolerance. The features that the user does not measure need a fine tolerance.

| Feature | Tolerance (first value) | Why |
| --- | --- | --- |
| Positions of the seats in X, Y and Z | ±0.5 mm | Measured after the print. The tolerance keeps the gaps of sections 6.3 and 6.4. |
| Lateral position (Y) of the seats of `B1` and `B2`, the notch of the rear sight and the blade of the front sight, relative to one straight line | ±0.1 mm | Not measured. These four features give the sight line relative to the line `B1`-`B2`. ±0.1 mm gives 0.07 degrees (root sum square) and 0.14 degrees worst case. |
| Width of the notch and of the blade | ±0.1 mm | Pointing accuracy |
| Near edge: straightness, and parallel to the sight line | 0.2 mm over 210 mm (0.05 degrees) | Not measured |
| Bottom face: flatness | 0.3 mm over the full base | The bottom face gives the level |
| Diameter of the seat ring | ±0.2 mm | Changes Z of the ball by ±0.05 mm. Measured. |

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

If the bed is smaller than 215 mm x 145 mm, task V3-T3 can divide the base at X = 65 mm into two pieces. Each piece then has two holes for 4 mm pins at the joint, and the user bonds the two pieces with the pins. After the bond, the tolerances of section 11.2 apply to the assembly. This specification does not give this version in more detail.

## 12. Measurement of the printed part

The checks are only as accurate as the known positions of the balls (vision plan, section 7). Thus the user measures the fixture with the balls bonded, and gives the measured values to the app.
Task V3-T3 writes the full procedure. This section gives the idea and the calculation.

### 12.1 Measurements

Tool: a digital caliper of 200 mm. The largest span (`B1`-`B4`) is approximately 192 mm.

1. Before you bond the balls: measure the diameter of each ball in three different directions. Record the mean for each ball (`D1` to `D4`).
2. After the adhesive is fully cured: put the fixture on a flat surface (for example a glass plate or a stone plate).
3. Measure the height of the top of each ball above the flat surface (four values).
4. Measure the outside span of each pair of balls (six values). Put the jaws of the caliper on the outer sides of the two balls. Turn the caliper slowly. Record the largest value. The largest value is the distance between the centres plus the half diameters of the two balls.
5. If the caliper cannot reach one pair, record five pairs. The calculation then has no redundancy (section 12.2).

### 12.2 Calculation of the measured positions

The app (or a tool of task V3-T3) calculates the measured positions in the measured frame (section 4):

1. Z of each ball: Zi = top height i − Di / 2.
2. Distance of each pair: dij = span ij − (Di + Dj) / 2.
3. Unknowns: X of `B2`, X and Y of `B3`, X and Y of `B4`. `B1` is at X = 0, Y = 0. `B2` is at Y = 0.
4. Fit the five unknowns to the six distances with a least-squares fit. Start from the design positions. Use the solution with Y > 0 for `B3` and `B4`.
5. Calculate the root mean square (RMS) of the six distance residuals. If the RMS is more than 0.15 mm (first value), the app does not accept the measurement. Measure again.

Example (the values of the example in section 13.3): the fit gives an RMS of 0.001 mm. These values come from a simulated printed part. They are not a measurement of a real part.

## 13. Fixture definition data

### 13.1 Rules

- The fixture definition is a JSON file (UTF-8). The app reads it. It has one fixture definition for each `fixture_id`.
- Lengths are in metres, as the field names show (`_m`). Angles are in degrees (`_deg`). This agrees with the rule for units of the vision documents.
- The fixture frame is the frame of section 4. Positions are `[X, Y, Z]`.
- A new measurement gives a new `fixture_id`. The app does not change a fixture definition that a session calibration used. The session calibration record (task V3-T10) keeps the `fixture_id` and a copy of the definition.
- Task V3-T5 decides where the app keeps the files.

### 13.2 Fields

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `format` | Text | - | Always `"flopshot-fixture-definition"` |
| `format_version` | Integer | - | `1` |
| `fixture_id` | Text, 1 to 64 characters: letters, digits, `.`, `_`, `-` | - | Identifies this fixture and this measurement |
| `design` | Text | - | The design of this document: `"four-ball-v1"` |
| `ball_names` | List of text | - | `["B1", "B2", "B3", "B4"]` |
| `design_positions_m` | Object: ball name to `[X, Y, Z]` | m | The positions of section 5.1 |
| `measured_positions_m` | Object: ball name to `[X, Y, Z]`, or `null` | m | The positions of section 12.2. `null` if the user did not measure the part. |
| `measurement` | Object, or `null` | - | The values that the user measured. `null` if `measured_positions_m` is `null`. |
| `measurement.date` | Text, ISO 8601 date | - | The date of the measurement |
| `measurement.ball_diameter_m` | Object: ball name to number | m | `D1` to `D4` |
| `measurement.ball_top_height_m` | Object: ball name to number | m | Step 3 of section 12.1 |
| `measurement.pair_span_m` | Object: pair name (`"B1-B2"`, ...) to number | m | Step 4 of section 12.1. Five or six pairs. |
| `measurement.fit_rms_m` | Number | m | The RMS of section 12.2 |
| `aim_offset_deg` | Number | degrees | Angle of the sight line relative to the line `B1`-`B2`, positive to +Y. `0.0` if not measured. Task V3-T3 can give a method to measure it. |
| `notes` | Text | - | Free text |

The app uses `measured_positions_m` if it is not `null`. Else it uses `design_positions_m`, and the scale check gives only a warning (section 14.3).

### 13.3 Example

```json
{
  "format": "flopshot-fixture-definition",
  "format_version": 1,
  "fixture_id": "fixture-01-2026-12-20",
  "design": "four-ball-v1",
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
