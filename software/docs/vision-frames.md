# FlopShot vision: coordinate frames and sign conventions

## 1. About this document

This document defines the coordinate frames, the axes, the angles and the signs that the vision software uses.
All parts of the vision software, the synthetic shots, the calibration and the OpenGolfSim output use these definitions.
[The vision design](vision-design.md) links to this document. It does not define an axis or a sign again.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.
[The glossary](../../docs/glossary.md) gives the technical names.

Issue #64 is the record of this specification. [The vision plan](vision-plan.md) gives the scope (task V1-T2).

Values that show "(first value)" are not measured. Change them when the camera geometry study (task V2-T6) and the first real shots give data.

## 2. Status

**Status: draft, revision 2, 8 December 2026.** Revision 2 includes the results of an independent review and the owner decisions of 8 December 2026: the distance range 0.5 m to 0.7 m, the spirit level, the level reference and the definition of the spin rate. The code uses these definitions: the analysis (`flopshot.analysis`: the reference step `reference.py` for the launch angles, the spin step `spin.py` for the spin rate and the spin axis), the fixture solver (`flopshot.calibration.fixture_solver`) and the synthetic shots (`flopshot.synth`).

- Right-handed players only. Section 13 tells what changes for a left-handed player. It does not design that case.
- The owner decided the position of camera B relative to camera A on 10 December 2026: a baseline of 0.25 m, each camera turned toward the other camera ([vision design](vision-design.md), sections 2 and 9.11). This document uses the symbol `b` (baseline). The examples use a simpler assumed value (section 14).
- The sign of the spin axis is **not examined on OpenGolfSim**. The sign of the horizontal launch angle was examined with one shot on 11 December 2026 (section 10.2.1). Section 10.2 gives the full test.

## 3. Summary of the frames

| Name | Identifier | Origin | Axes | Unit of measurement | Stored transform and its direction | Data that gives the transform |
| --- | --- | --- | --- | --- | --- | --- |
| Image coordinates | - | Centre of the top-left pixel | `x` to the right, `y` down | Pixel | Projection: camera frame to image coordinates. The inverse gives a ray, not a position (section 4.3). | Camera calibration: lens data of each camera |
| Camera frame A | `cam_a` | Optical centre of camera A | X right in the image, Y down in the image, Z out of the lens along the optical axis | Metre | None: equal to the unit frame | - |
| Camera frame B | `cam_b` | Optical centre of camera B | As camera frame A, for camera B | Metre | `R_unit_cam_b`, `t_unit_cam_b`: camera frame B to unit frame (section 5.2) | Camera calibration: position of camera B relative to camera A |
| Unit frame | `unit` | Equal to camera frame A | Equal to camera frame A | Metre | - | - |
| Fixture frame | `fixture` | Reference point of the calibration fixture | +X along the sight line of the fixture (the target line) to the target, +Y to the left of the target line, +Z up, perpendicular to the base of the fixture | Metre | `R_unit_fixture`, `t_unit_fixture`: fixture frame to unit frame. For unit frame to fixture frame, use the transpose (section 3.1). | Session calibration (section 6.2) |
| Target frame | `target` | Centre of the ball before the impact, for each shot | Parallel to the axes of the fixture frame | Metre | `p0_unit`: the origin of the target frame in the unit frame. The axes come from `R_unit_fixture` (section 7). | Ball position of the shot |

The analysis goes from the image coordinates to the camera frame (A or B), then to the unit frame, then to the target frame.
The stored transforms change a position in the other direction, to the unit frame (section 3.1). Use each transform in the direction that the table gives.
The launch angles and the spin axis are in the target frame.
The ball speed and the spin rate do not use the session calibration (vision plan, section 4.3).

All the coordinate frames are right-handed: the X axis multiplied (cross product) by the Y axis gives the Z axis.

### 3.1 Notation

- A position is a column vector of three numbers in metres. `p_unit` is a position in the unit frame.
- `R_a_b` is a 3 by 3 rotation matrix and `t_a_b` is a vector in metres. They change a position from coordinate frame `b` to coordinate frame `a`:

  `p_a = R_a_b · p_b + t_a_b`

- The columns of `R_a_b` are the X, Y and Z axes of coordinate frame `b`, given in coordinate frame `a`. `t_a_b` is the origin of coordinate frame `b`, given in coordinate frame `a`.
- The inverse: `p_b = R_a_bᵀ · (p_a − t_a_b)`. `ᵀ` is the transpose.
- A direction (a velocity or a spin vector) changes with the rotation only: `v_a = R_a_b · v_b`.
- In code, use 64-bit floating-point numbers. Store a rotation matrix as a list of 3 rows, each a list of 3 numbers. Store a vector as a list of 3 numbers. The field names in the files are given by the documents that own the files (section 3.2).

### 3.2 Who stores which value

| Value | Symbol | Defined in this document | File and field names |
| --- | --- | --- | --- |
| Lens data of camera A and camera B | `fx`, `fy`, `cx`, `cy`, distortion | Section 4.3 (meaning only) | Calibration file: task V3-T2 (#76). The lens model: task V3-T1 (#75). |
| Position of camera B relative to camera A | `R_unit_cam_b`, `t_unit_cam_b` | Section 5.2 | Calibration file: task V3-T2 (#76) |
| Aim, level, distance | `R_unit_fixture`, `t_unit_fixture`, `distance_m` | Section 6 | Session calibration result: the [calibration fixture specification](calibration-fixture-spec.md) gives the names. Tasks V3-T5 (#79) and V3-T10 (#133) give the record. `analysis.json` gives the identifier `session_calibration_id` (task V1-T3). |
| Level reference | `level_reference` | Section 6.4 | Session calibration result. `analysis.json` keeps a copy (task V1-T3). |
| Ball position of the shot | `p0_unit` | Section 7 | `analysis.json`, object `ball_at_rest` (task V1-T3): `position_unit_m` is `p0_unit`, `position_fixture_m` is the same position in the fixture frame |
| Shot data | `ball_speed_mps`, `vla_deg`, `hla_deg`, `spin_rate_rpm`, `spin_axis_deg` | Section 8 | `analysis.json` (task V1-T3) |

## 4. Image coordinates

### 4.1 Definition

- Values are in pixels. They are decimal numbers, because the detector gives positions of less than one pixel.
- `x` increases to the right. `y` increases down.
- The point (0, 0) is the centre of the top-left pixel. Thus the centre of the pixel in column `i` and row `j` is (`i`, `j`).
- The top-left corner of the image is (−0.5, −0.5). The bottom-right corner is (1279.5, 799.5) for an image of 1280 by 800 pixels.
- The centre of the image is (639.5, 399.5).
- Row 0 is the first row of the image file (the top row of a PNG file). Exception: a frame with a `file_rotation` ([shot record format](shot-record-format.md), section 5.4). Its positions are on the picture after the turn. Thus row 0 is the last row of the file, and column 0 is the last column.

This convention is the convention of OpenCV. Thus lens data from OpenCV applies without a change.

### 4.2 Ball observation

The detector gives the image of the ball as a circle: centre `x`, `y` and radius `r`, all in image coordinates (pixels), and a `confidence` from 0 to 1.
The values are in the raw image, before the correction of the lens distortion.

The nominal focal length is 4 mm / 3 micrometres = 1333.3 pixels (first value; the camera calibration gives the real value).
The radius of the ball image is approximately `r = 1333.3 × 0.021335 / Z`, with `Z` in metres. This gives approximately 57 pixels at 0.5 m, 47 pixels at 0.6 m and 41 pixels at 0.7 m.

### 4.3 From image coordinates to a camera frame

The camera calibration gives the lens data of each camera: the focal lengths `fx` and `fy` (pixels), the principal point `cx`, `cy` (image coordinates) and the distortion coefficients.

Without distortion, a point (X, Y, Z) of the camera frame, with Z > 0, has these image coordinates:

    x = fx · X / Z + cx
    y = fy · Y / Z + cy

The inverse gives a direction (a ray), not a position: `(X/Z, Y/Z) = ((x − cx) / fx, (y − cy) / fy)`.
The analysis first removes the distortion from (x, y), then uses these equations.
Two cameras (section 5), or the radius of the ball image (one camera), give the position along the ray.

Note: when the ball is far from the optical axis, the image of the ball is not a full circle. The centre of the image is then not exactly the image of the ball centre. The analysis corrects this ([vision design](vision-design.md), section 8.3).

### 4.4 Cases that fail

- **Mirrored or turned image.** A camera or its driver can send a mirrored image, or an image turned by 180 degrees. These definitions are then not correct for that image. The camera probe (issue #26) and the camera calibration (task V3-T1) must find this. A camera that is mounted upside down has the setting `rotation` 180: the camera layer turns each frame by 180 degrees directly after it made the frame, and the files contain the turned image (shot record format, section 5.4). These definitions apply to the turned image. The capture app does not correct a mirrored image. The fixture solver refuses a camera that is not upright (`not_upright`, section 6.5).
- **Different image size.** The definitions apply to all sizes. The lens data apply only to the image size of the camera calibration. The analysis does not use the camera calibration for an image with a different `width` or `height` (shot record format, section 5.4; [vision design](vision-design.md), sections 6.5 and 11.4).

## 5. Camera frames and the unit frame

### 5.1 Camera frame A and camera frame B

- Origin: the optical centre of the camera. It is in the lens, approximately 4 mm in front of the sensor.
- +X: to the right in the image (the direction of increasing `x`).
- +Y: down in the image (the direction of increasing `y`).
- +Z: out of the lens, along the optical axis, toward the scene.
- Values: metres.

This is the camera frame of OpenCV.

### 5.2 Unit frame

Owner decision: **the unit frame is camera frame A.** Thus `p_unit = p_cam_a`.

The camera calibration gives the position of camera B in the unit frame:

    p_unit = R_unit_cam_b · p_cam_b + t_unit_cam_b

- `t_unit_cam_b` is the optical centre of camera B in the unit frame. Its length is the baseline `b`.
- The columns of `R_unit_cam_b` are the axes of camera B in the unit frame.

OpenCV (`stereoCalibrate`) gives `R` and `T` in the other direction: `p_cam_b = R · p_cam_a + T`. This is correct only if camera A is the first camera of the function (`imagePoints1`, `cameraMatrix1` and `distCoeffs1` are of camera A). Change `R` and `T` as follows:

    R_unit_cam_b = Rᵀ
    t_unit_cam_b = −Rᵀ · T

The session calibration can correct the position of camera B (`t_unit_cam_b` of the session calibration result, calibration fixture specification). If it gives a corrected value, the analysis uses that value for the records of that session.

The same flash lights the ball for the two cameras. Thus the two images of one flash show the ball at the same time. The analysis pairs them (vision plan, section 4.2, step 2).

### 5.3 The unit frame and the physical unit

The unit frame is fixed to the enclosure. It does not change when the unit moves. The aim and the level (section 6) change when the unit moves.
The enclosure has a design, version 1, for revision N of the timing and strobe board. The [enclosure README](../../hardware/enclosure/README.md) gives the revisions and the status. Section 12 gives the orientation of the cameras that this document assumes.

## 6. Fixture frame and session calibration

### 6.1 Fixture frame

- Origin: the reference point of the calibration fixture. The user puts the fixture so that the reference point is at the tee position. The calibration fixture specification (task V1-T5) defines the reference point.
- +X: along the sight line of the fixture, to the target (calibration fixture specification, section 9.1). The user points the sight line at the target. Thus +X is the target line.
- +Z: up, perpendicular to the base of the fixture. The base is on the mat. Thus +Z is perpendicular to the plane of the mat.
- +Y: to the left of the target line, seen from behind the ball. +Y = +Z × +X (right-handed axes).
- Values: metres.

The fixture definition gives the positions of the fixture balls `B1`, `B2`, `B3`, ... in this coordinate frame.

The measurement of the printed part (calibration fixture specification, section 12) uses a measured frame: +X from `B1` to `B2`. The sight line can be at a small angle to this line: `aim_offset_deg`, positive when the sight line turns to +Y.
The tool that makes the fixture definition turns the measured positions by `aim_offset_deg` one time. It stores the positions in the fixture frame of this section.
Thus `aim_offset_deg` in the fixture definition is information only. No later step turns the aim: not the fixture solver, not the analysis. Column 1 of `R_unit_fixture` is the sight line.

### 6.2 Transform from the fixture frame to the unit frame

The session calibration gives `R_unit_fixture` and `t_unit_fixture`:

    p_unit = R_unit_fixture · p_fixture + t_unit_fixture

`R_unit_fixture` is a rotation matrix: its columns are vectors of length 1 at 90 degrees to each other, and its determinant is +1.
The fixture solver (task V3-T4) must give a matrix with these properties. If it fits the three columns one at a time, it must make them orthogonal before it stores them.

### 6.3 Target line, aim, level and distance

| Name | Definition | How to get it from the session calibration |
| --- | --- | --- |
| Target line | The line from the tee position to the target on the screen of the simulator. The session calibration measures it as the +X axis of the fixture frame: the line through the reference point, along the sight line, in the direction to the target. | - |
| Aim | The direction of the target line (the fixture +X axis) in the unit frame. A vector of length 1. | Column 1 of `R_unit_fixture` |
| Level | The direction of the fixture +Z axis in the unit frame. A vector of length 1. | Column 3 of `R_unit_fixture` |
| Distance | The length from the origin of the unit frame (the optical centre of camera A) to the reference point of the fixture. Metres. | `|t_unit_fixture|` (`distance_m`) |

The fixture +Y axis in the unit frame is column 2 of `R_unit_fixture`. It is equal to level × aim. Thus the aim and the level give the full rotation.

The distance must be 0.50 m to 0.78 m from camera A (issue #693; the owner decision of 8 December 2026 was 0.5 m to 0.7 m). The distance can be different in each session. A distance out of this range is a fail: the app does not use the session calibration and tells the user to move the unit (vision plan, section 4.4, step 6).

The target line goes through the reference point. The target on the screen of the simulator is far away. Thus the analysis uses a line parallel to the target line through the ball of the shot (section 7). The lateral distance between the ball and the reference point does not change the launch angles.

The user points the sight line at the target. An error of the user is an offset of the aim. It is the same for all the shots of the session. The session calibration gives its estimate as `pointing_sigma_deg` (calibration fixture specification). The uncertainty of the horizontal launch angle does not include it.

### 6.4 The level and the spirit level

The definition of the level is always the same: **the direction of the fixture +Z axis in the unit frame**. The fixture +Z axis is perpendicular to the base of the fixture, and the base is on the mat. The glossary gives the same definition: "The direction of the +Z axis of the fixture frame relative to the unit. This axis is perpendicular to the base of the calibration fixture. It is the vertical direction only if the base is horizontal."

Owner decision: the fixture has a spirit level (calibration fixture specification, section 10). The spirit level does not change the definition. It tells the user if the mat is level. The user can then make the mat level, for example with thin plates under the mat.

**Record.** The session calibration records `level_reference`. The app asks the user if the mat was made level.

| `level_reference` | When | What the fixture +Z axis is | Vertical launch angle |
| --- | --- | --- | --- |
| `"spirit_level_adjusted"` | The spirit level of the fixture showed level. The user made the mat level if it was necessary. | The vertical direction, in the limit of the spirit level (approximately 0.25 degrees) | Relative to the horizontal plane |
| `"mat"` (the default) | The user did not confirm that the mat is level, or the fixture has no spirit level (`spirit_level` false in the fixture definition) | The perpendicular to the mat | Relative to the plane of the mat, not to the horizontal plane |
| `null` | Not known (for example a session calibration of an earlier version) | As `"mat"` | As `"mat"` |

The analysis result keeps a copy of `level_reference` (shot record format, section 12).
When `level_reference` is not `"spirit_level_adjusted"`, the analysis sets the quality flag `level_not_confirmed` on `vla_deg`, `hla_deg` and `spin_axis_deg` (vision design, section 10.1). Owner decision: this flag is a warning only, with a confidence factor of 0.95 (first value). It does not change the status: a measured value stays `measured`.

**Effect of a mat that is not level.** The table gives the values that the analysis calculates relative to a mat with a slope of 1 degree. The shot is the shot of section 11.1, relative to the horizontal plane: vertical launch angle 12.00 degrees, horizontal launch angle 2.50 degrees, spin axis +10.00 degrees.

| Slope of the mat (1 degree) | `vla_deg` | `hla_deg` | `spin_axis_deg` |
| --- | --- | --- | --- |
| None (level mat) | 12.00 | 2.50 | 10.00 |
| The mat rises toward the target (+X higher) | 11.00 | 2.49 | 10.04 |
| The +Y side of the mat is higher | 12.04 | 2.29 | 11.02 |
| The −Y side of the mat is higher | 11.95 | 2.71 | 8.98 |

A slope of 1 degree toward the target gives 1.00 degree of error in the vertical launch angle. This is two times the first target of Vision 4 (0.5 degrees). The uncertainty of the launch angles does not include the slope. A comparison with the reference data (issue #138) must use sessions with `"spirit_level_adjusted"`, or show the flag.

### 6.5 Checks that use these definitions

The fixture solver (task V3-T4) does these checks. The calibration fixture specification (section 14.3) gives the reason of each fail and the limits of the uncertainty of the aim and the level. The limits below are first values.

| Check | Expected for a right-handed player | Fail reason |
| --- | --- | --- |
| Distance `|t_unit_fixture|` | 0.50 m to 0.78 m, with a tolerance of 2 mm at each limit | `distance_out_of_range`. The app tells the user to move the unit. |
| Side of the unit: the y value of the unit origin in the fixture frame, `−(R_unit_fixtureᵀ · t_unit_fixture)` | Less than 0 (the unit is on the −Y side) | `unit_side`: the unit is on the side of a left-handed player, or the fixture points away from the target. |
| Aim: angle between column 1 of `R_unit_fixture` and the X axis of camera A | 45 degrees or less (row 1, column 1 is 0.707 or more): the target line goes to the right in the image | `fixture_direction`: the camera is turned, or the fixture points the wrong way. |
| Level: angle between column 3 of `R_unit_fixture` and the up direction of camera A (−Y) | 60 degrees or less (row 2, column 3 is −0.5 or less): up in the scene is up in the image | `not_upright`: the camera is upside down or turned on its side. |

## 7. Target frame

- Origin: the centre of the ball before the impact. The analysis finds it for each shot in the images of the shot (vision plan, section 4.2, step 2). Its position in the unit frame is `p0_unit`.
- Axes: parallel to the axes of the fixture frame of the session calibration that applies to the shot.
- Values: metres.

The analysis result keeps this position in the object `ball_at_rest` (shot record format, section 12): `position_unit_m` is `p0_unit`, and `position_fixture_m` is `R_unit_fixtureᵀ · (p0_unit − t_unit_fixture)`. The comparison with the tee watcher, the benchmark and the reference data (issue #138) use it.

The transform from the unit frame to the target frame:

    p_target = R_unit_fixtureᵀ · (p_unit − p0_unit)
    v_target = R_unit_fixtureᵀ · v_unit

The launch angles and the spin axis use only directions. Thus they do not use `p0_unit` and `t_unit_fixture`. The positions in the target frame use `p0_unit`.

If the record has no session calibration, the analysis uses a nominal `R_unit_fixture`: the designed mounting of the unit (vision design, sections 8.5 and 11.3; for parallel cameras the nominal `R_unit_fixture` of section 12). The vertical launch angle and the spin axis then have the status `estimated` at best. The aim of the unit is not known: the horizontal launch angle has the status `none`. The quality flag is `no_session_calibration`. `position_fixture_m` is then `null`.

## 8. Shot data: definitions and signs

### 8.1 Input vectors

- `v = (vx, vy, vz)`: the velocity of the ball immediately after the impact, in the target frame, in m/s.
- `ω = (ωx, ωy, ωz)`: the spin vector of the ball, in the target frame, in radians per second. The direction obeys the right-hand rule: when the thumb of the right hand points along `ω`, the fingers show the direction of the rotation.

### 8.2 Formulas

| Value | Key | Formula | Sign | Range |
| --- | --- | --- | --- | --- |
| Ball speed | `ball_speed_mps` | `|v| = √(vx² + vy² + vz²)` | Always 0 or more | - |
| Vertical launch angle | `vla_deg` | `atan2(vz, √(vx² + vy²))`, in degrees | Positive: up from the X-Y plane of the target frame | −90 to +90 degrees |
| Horizontal launch angle | `hla_deg` | `atan2(−vy, vx)`, in degrees | Positive: to the right of the target line, seen from behind the ball (velocity toward −Y) | −180 to +180 degrees |
| Spin rate | `spin_rate_rpm` | `√(|ω|² − (ω · u)²) × 60 / (2π)`, with `u = v / |v|` (section 8.3) | Always 0 or more | - |
| Spin axis | `spin_axis_deg` | Section 8.3 | Positive: the ball curves to the left (a hook for a right-handed player) | −180 to +180 degrees |

The ball speed is the same in each frame, because a rotation does not change the length of a vector.

Owner decision: the spin rate is the part of the spin vector that is perpendicular to the direction of the ball. It is the back spin and the side spin together, without the spin about the direction of the ball (`ω · u`). Thus the pair (`spin_rate_rpm`, `spin_axis_deg`) is the pair that the two fields of OpenGolfSim represent (`spinSpeed`, `spinAxis`). The pair goes to OpenGolfSim without a conversion. The synthetic truth (task V2-T2) and the comparison with the reference data (issue #138) use the same definition. For a usual shot, the difference from `|ω|` is less than 0.5 percent.
The function `atan2(a, b)` is the angle of the point (b, a), as in the Python function `math.atan2(a, b)`.

### 8.3 Spin axis

Owner decision: FlopShot uses the sign of OpenGolfSim. **Positive is a hook: the ball curves to the left.** This sign is **not examined on OpenGolfSim** (section 10.2).

Definition:

1. Calculate the direction of the ball: `u = v / |v|`.
2. Calculate the back spin direction: `b̂ = (u × Ẑ) / |u × Ẑ|`. `Ẑ = (0, 0, 1)` is the +Z axis of the target frame. `b̂` is horizontal and at 90 degrees to `u`. For a ball that goes along +X, `b̂ = (0, −1, 0)`.
3. Calculate the lift direction: `l̂ = b̂ × u`. `l̂` is at 90 degrees to `u` and to `b̂`. For a ball that goes along +X, `l̂ = (0, 0, 1)`.
4. The spin axis angle is `atan2(ω · l̂, ω · b̂)`, in degrees.

Thus the spin axis angle is in the plane perpendicular to the direction of the ball. It is the angle from `b̂` to the spin vector, positive toward `l̂`.

"Left" and "right" in this section are relative to the start direction of the ball, not to the target line. The left of the ball is the direction `−b̂ = (Ẑ × u) / |Ẑ × u|`. It is horizontal and at 90 degrees to `u`. For a ball that goes along +X, it is +Y. For a ball with a horizontal launch angle, it is not +Y.

- 0 degrees: pure back spin. The spin vector points along `b̂`.
- Positive: the spin vector tilts from `b̂` toward `l̂` (up). The ball curves to the left.
- Negative: the ball curves to the right (a slice for a right-handed player).
- `ω · u` (the spin about the direction of the ball) is not part of the spin axis angle. It is not part of the spin rate (section 8.2).

Why the sign is correct: write `ω = |ω⊥| (cos α · b̂ + sin α · l̂) + (ω · u) u`, where α is the spin axis angle. The Magnus force has the direction `ω × v`. Because `b̂ × u = l̂` and `l̂ × u = −b̂`:

    ω × v = |v| · |ω⊥| · (cos α · l̂ + sin α · (−b̂))

The part `cos α · l̂` is the lift. The part `sin α · (−b̂)` is the side force. A positive α gives a side force to the left of the ball (`−b̂`).
To examine the sign of a spin vector, use `(ω × v) · (−b̂)`: positive is left. Do not use the Y component of `ω × v`: it gives an incorrect answer when the horizontal launch angle is not 0 (section 11.3).
- An angle of more than 90 degrees, or less than −90 degrees, is top spin. A full swing or a chip does not give top spin. The quality step gives a measured top spin the best status `estimated` for the spin rate and the spin axis ([vision design](vision-design.md), section 8.7.1, step 10).

In words for a person: seen from behind the ball, the axis of rotation is a line through the ball. For pure back spin, it is horizontal. For a hook, its left end is lower than its right end.

Cases that fail:

- `|v|` is 0, or `v` is vertical (`vx` and `vy` are 0): `b̂` has no direction. The spin axis is not defined. Its value status is `none`.
- The part of `ω` perpendicular to `u` is approximately 0: the spin axis is not defined. Its value status is `none`. The vision design (task V1-T1) gives the limit.

### 8.4 Units in the files

Owner decision: the files store SI units with the unit in the key: m/s for speeds, degrees for angles, RPM for the spin rate. Only the OpenGolfSim output changes the speeds to miles per hour.
Times in the shot record are in microseconds of controller time (`flash_us`, shot record format section 5.4). Change a difference of two flash times to seconds: `Δt = (t2 − t1) × 10⁻⁶`.

## 9. From positions to the velocity

The analysis gets one ball position for each flash, in the unit frame, with the flash time. The vision design (task V1-T1) gives the fit: it uses all the positions and includes gravity.

The hand example in section 11 uses only two positions and does not include gravity. The difference is small: gravity changes the vertical speed by `g × Δt / 2` = 9.81 × 0.0015 / 2 = 0.007 m/s in this example. This changes the vertical launch angle by approximately 0.006 degrees.

For two positions:

    v_unit   = (p2_unit − p1_unit) / Δt
    v_target = R_unit_fixtureᵀ · v_unit

Then use the formulas of section 8.2.

## 10. Relation to other devices

### 10.1 OpenGolfSim values

Sources (read on 8 December 2026):

- [The OpenGolfSim output document](opengolfsim-output.md) and the class `OpenGolfSimShot`. They were on the branch `tivoysasi/opengolfsimplugin` (pull request #62). The class is now `flopshot.output.opengolfsim.OpenGolfSimShot` on the main branch.
- The OpenGolfSim facts in the vision plan, section 4.7.

| FlopShot value | `OpenGolfSimShot` field | OpenGolfSim field | Unit conversion | Sign conversion | Examined on OpenGolfSim |
| --- | --- | --- | --- | --- | --- |
| `ball_speed_mps` | `ball_speed_mph` | `ballSpeed` (with `"unit": "imperial"`) | mph = m/s / 0.44704 | None | No. The unit is from the output document. |
| `vla_deg` | `vertical_launch_angle_deg` | `verticalLaunchAngle` | None (degrees) | None. Positive is up. | No. The help pages give the range 0 to 45 degrees, which agrees with positive up. |
| `hla_deg` | `horizontal_launch_angle_deg` | `horizontalLaunchAngle` | None (degrees) | None. OpenGolfSim positive is to the right. | Examined with one shot on 11 December 2026 (section 10.2.1): a negative angle went to the left. The full test of section 10.2 is not done. |
| `spin_rate_rpm` | `spin_speed_rpm` | `spinSpeed` | None (RPM) | None | No. For a marked ball, the analysis measures the spin from the pattern (Vision 8, method `pattern`). For a different ball, or when that measurement gives no spin, the analysis gives a spin rate from a model (task V4-T8), with the status `estimated`. |
| `spin_axis_deg` | `spin_axis_deg` | `spinAxis` | None (degrees) | None. Positive is a hook (left), from the OpenGolfSim code example. | **No. Not examined on OpenGolfSim.** Only a spin measured from a marked ball has a spin axis. The spin of the model has a spin axis with the status `none`. |
| `club_speed_mps` | None | None | - | - | OpenGolfSim has no field for the club speed (vision plan, section 4.7). The output does not send it. |

Notes:

- 1 mph is exactly 0.44704 m/s.
- The help pages tell that the vertical launch angle "should be" 0 to 45 degrees. They tell that the horizontal launch angle and the spin axis "should be" −45 to 45 degrees. FlopShot does not limit its values to these ranges. The output decides what to do with a value out of the range (vision plan, section 7).
- The analysis gives the value status of each value (shot record format, section 12). The OpenGolfSim output uses the status to decide what it sends. That rule is a rule of the output (issue #59), not of this document.
- OpenGolfSim does not tell how it makes a spin vector from `spinSpeed` and `spinAxis`. This document uses the plane perpendicular to the direction of the ball (section 8.3). Two other planes are possible: the vertical plane perpendicular to the target line, or a tilt from the horizontal plane. The test of section 10.2 finds the first of these. It cannot find the second: the difference from this document is `atan(tan α × cos(vla))` against α. For a spin axis of 10 degrees, the difference is 0.21 degrees at a vertical launch angle of 12 degrees. It is 2.9 degrees at 45 degrees (a chip). This item is open.
- The `result` event of OpenGolfSim has a lateral distance. Its sign is not examined. The shot panel of OpenGolfSim shows a lateral distance: it was negative for a ball that went to the left (section 10.2.1).

### 10.2 Test that examines the signs

This test needs OpenGolfSim and the OpenGolfSim output. It does not need the board.

1. Send a shot: ball speed 60 m/s (134.2 mph), vertical launch angle 12 degrees, horizontal launch angle +5 degrees, spin 3000 RPM, spin axis 0 degrees.
   Expected: the ball goes to the right of the target line and does not curve.
2. Send the same shot with horizontal launch angle 0 degrees and spin axis +15 degrees.
   Expected: the ball starts on the target line and curves to the left.
3. Record the sign of the lateral distance of the `result` event for each shot.

If a result is not as expected, the output changes the sign of that value. Update section 10.1 and the output document. Then write "examined" and the date in section 10.1.

Then send four more shots: ball speed 60 m/s, vertical launch angle 12 degrees, spin 3000 RPM. Record the lateral distance of the `result` event for each shot.

| Shot | Horizontal launch angle | Spin axis | Lateral distance |
| --- | --- | --- | --- |
| 4 | 0 degrees | 0 degrees | `L4` |
| 5 | 0 degrees | +10 degrees | `L5` |
| 6 | +10 degrees | 0 degrees | `L6` |
| 7 | +10 degrees | +10 degrees | `L7` |

Calculate `ratio = (L7 − L6) / (L5 − L4)`. It compares the curve of the ball at a horizontal launch angle of 10 degrees with the curve at 0 degrees.

- `ratio` is 0.95 or more: OpenGolfSim makes the spin relative to the direction of the ball, as this document does (or as a tilt from the horizontal plane, section 10.1).
- `ratio` is 0.85 or less: OpenGolfSim makes the spin in the vertical plane perpendicular to the target line. The expected value is then approximately 0.81. The reason: a spin axis of +10 degrees relative to the target line is +7.88 degrees relative to the direction of the ball at a horizontal launch angle of 10 degrees. At 0 degrees it is +9.79 degrees. The OpenGolfSim output must then convert the spin axis.
- Between 0.85 and 0.95: not known. Repeat the test with a spin axis of +20 degrees.

These first limits assume that the side force is in proportion to the sine of the spin axis relative to the direction of the ball.

### 10.2.1 Results

**11 December 2026: one shot with a negative horizontal launch angle.** The shot was not a shot of the test of section 10.2. It was record 1 of a synthetic session (seed 7), after `flopshot-analyse`, sent with `flopshot-opengolfsim-send` to OpenGolfSim Desktop on the practice range.

| Value | Sent | Shown by OpenGolfSim |
| --- | --- | --- |
| Ball speed | 147.39 mph | 147 mph |
| Vertical launch angle | 14.84 degrees | 14.8 degrees |
| Horizontal launch angle | −3.61 degrees | −3.6 degrees |
| Spin | 2603 RPM | 2603 RPM |
| Spin axis | 0 degrees | 0 degrees |

Result: the trace of the ball went to the left of the target line. The shot panel showed a lateral distance of −18 yd (carry 232 yd). Thus, for the horizontal launch angle, OpenGolfSim uses the sign of this document: negative is to the left. The output does not change the sign.

Limits of this result:

- It is one shot. A shot with a positive angle was not sent.
- The lateral distance is from the shot panel on the screen. The `result` event was not read.
- The spin axis was 0. This shot tells nothing about the sign of the spin axis or about the plane of the spin. Shots 2 and 4 to 7 of section 10.2 are not done.

### 10.3 Reference launch monitor (issue #138)

The milestone "Reference data: Rapsodo MLM2PRO comparison" adds a second launch monitor as a reference. Issue #138 writes the content of this section: the signs and the frame of the reference device against the frames of this document.

**No sign and no frame of the reference device in this section is confirmed on the device.** They come from published pages, or they are assumptions.

- The comparison uses the target line of the session calibration (fixture +X). The reference device has its own aim line. Its offset from the target line is a value of the session (issue #138).
- Compare the launch angles only for sessions with `level_reference` `"spirit_level_adjusted"`, or show the flag `level_not_confirmed` (section 6.4).
- The spin of the reference device must use the definition of section 8.2 and section 8.3. The definition of the spin rate and of the spin axis of the MLM2PRO was not found. Thus the comparison assumes that it is the same definition.

**The position and the aim line.** The device stands behind the ball. The [user manual](https://cdn.shopify.com/s/files/1/0628/8710/0602/files/Rapsodo_MLM2PRO_User_Manual.pdf) gives a distance of approximately 6.5 ft to 8.5 ft (2.0 m to 2.6 m), with the alignment line on top of the device toward the target. It also tells that the target line in the app is a launch direction of 0 degrees. This line is the aim line of the device.

- The session keeps the position of the device: `settings.reference.position` in `session.json` ([shot record format](shot-record-format.md), section 6.1). `behind_ball_m` is the distance behind the ball. `offset_right_m` is the distance from the target line, positive to the right (−Y of the target frame).
- The position is a distance. It does not give the angle between the aim line and the target line. The user points each of the two lines at the target in a separate step: the sight line of the fixture and the alignment line of the device. An angle between them adds a constant difference to the launch direction of all the shots of the session. **Assumption** (no source was found): the side carry gets a difference too, and the ball speed, the launch angle, the spin rate and the spin axis do not use the aim line.
- FlopShot does not correct a value for the position or for this angle.

**The signs.** The file `reference.json` keeps each value as the screen of the device shows it. The conversion (`flopshot.storage.reference`, shot record format, section 5.10.6) uses these rules for the values with a direction:

| Value of the device | Value in the frames of this document | Rule for a number with a sign | Rule for a letter | Source | Confirmed on the device |
| --- | --- | --- | --- | --- | --- |
| Launch direction | `hla_deg` (section 8.2): positive to the right of the target line | Same sign | R positive, L negative | Assumption: a positive value is to the right of the aim line | No |
| Spin axis | `spin_axis_deg` (section 8.3): positive when the ball curves to the left | Opposite sign | L positive, R negative | [A page of another person](https://flushlabgolf.com/blog/blog-rapsodo.html): a positive value is a fade for a right-handed player (the ball curves to the right) | No |
| Side carry | Distance to the right of the target line (−Y of the target frame), positive to the right | Same sign | R positive, L negative | [A converter of another person](https://gist.github.com/pblittle/1dcaa232b7beb1f2b6baa1ccf1ed3eba): a positive value is to the right | No |
| Launch angle | `vla_deg` (section 8.2): positive up | Same sign | - | Assumption | No |
| Descent angle | Angle below the horizontal, 0 or more | The number without its sign | - | Assumption | No |
| Club path | Direction of the club head, positive in-to-out for a right-handed player | Same sign | R positive, L negative | [Article of Rapsodo](https://rapsodo.com/blogs/golf/understanding-club-path-and-attack-angle-for-your-golf-launch-monitor) for the sign. Assumption for the letters. | No |
| Angle of attack | Positive up | Same sign | - | [Article of Rapsodo](https://rapsodo.com/blogs/golf/mlm2pro-vs-foresight-gcquad-clubdata): a downward strike is negative | No |

FlopShot does not calculate the side carry, the descent angle, the club path or the angle of attack at this time. If a check with the device shows that a rule is wrong, change the table here, the table in the shot record format and the table in the code. The stored files do not change.

## 11. Worked examples

### 11.1 Example 1: from two ball positions to the ball speed and the launch angles

All the input values are examples. They are not measured. The positions have 0.1 mm resolution.

**Input 1: session calibration.**

    R_unit_fixture = | 0.998477  −0.052336   0.017428 |
                     | 0.008101  −0.173410  −0.984816 |
                     | 0.054564   0.983458  −0.172722 |

    t_unit_fixture = (−0.0825, −0.0042, 0.5948) m

Meaning:

- Aim (column 1): (0.998477, 0.008101, 0.054564). The target line goes to the right in the image of camera A, and a little away from the camera.
- Level (column 3): (0.017428, −0.984816, −0.172722). Up in the scene is approximately up in the image (−Y). The camera looks down by approximately 10 degrees.
- Distance: √(0.0825² + 0.0042² + 0.5948²) = **0.6005 m**. This is in the range 0.5 m to 0.7 m.
- Side check (section 6.5): the unit origin in the fixture frame is `−R_unit_fixtureᵀ · t_unit_fixture` = (0.0500, −0.5900, 0.1000) m. The y value is less than 0. Thus the unit is on the side of a right-handed player. Row 1, column 1 is 0.998477 (0.707 or more) and row 2, column 3 is −0.984816 (−0.5 or less): the aim check and the level check pass.

**Input 2: ball position of the shot (target frame origin).**

    p0_unit = (−0.0717, −0.0328, 0.5852) m

In the fixture frame, this position is `R_unit_fixtureᵀ · (p0_unit − t_unit_fixture)` = (0.0100, −0.0050, 0.0300) m. The ball is 10 mm in front of the reference point, 5 mm to the right of the target line and 30 mm above the mat. The analysis result keeps these two positions in `ball_at_rest` (`position_unit_m`, `position_fixture_m`).

**Input 3: two ball positions and their flash times.** The positions are in the unit frame. The flash times are from `flash_us` of the frame.

| Flash | Flash time (`flash_us`, controller time) | Position in the unit frame (m) |
| --- | --- | --- |
| 1 | 48 213 600 µs | `p1_unit` = (−0.0423, −0.0385, 0.5845) |
| 2 | 48 215 100 µs | `p2_unit` = (0.0535, −0.0570, 0.5821) |

**Step 1: time between the flashes.**

    Δt = (48 215 100 − 48 213 600) × 10⁻⁶ s = 0.0015 s

**Step 2: velocity in the unit frame.**

    p2_unit − p1_unit = (0.0958, −0.0185, −0.0024) m
    v_unit = (0.0958, −0.0185, −0.0024) / 0.0015 = (63.8667, −12.3333, −1.6000) m/s

**Step 3: velocity in the target frame.** Multiply by the transpose: each component is the dot product of one column of `R_unit_fixture` with `v_unit`.

    vx = 0.998477 × 63.8667 + 0.008101 × (−12.3333) + 0.054564 × (−1.6000) =  63.5822 m/s
    vy = −0.052336 × 63.8667 + (−0.173410) × (−12.3333) + 0.983458 × (−1.6000) = −2.7773 m/s
    vz = 0.017428 × 63.8667 + (−0.984816) × (−12.3333) + (−0.172722) × (−1.6000) = 13.5355 m/s

**Step 4: shot data.**

    ball_speed_mps = √(63.5822² + 2.7773² + 13.5355²) = 65.07 m/s
    vla_deg        = atan2(13.5355, √(63.5822² + 2.7773²)) = atan2(13.5355, 63.6428) = 12.01 degrees
    hla_deg        = atan2(2.7773, 63.5822) = 2.50 degrees

**Result:**

| Key | Value | Meaning |
| --- | --- | --- |
| `ball_speed_mps` | 65.07 | 145.55 mph for the OpenGolfSim output |
| `vla_deg` | 12.01 | Up |
| `hla_deg` | 2.50 | To the right of the target line |

A calculated ball gave these positions. Its speed was 65.0 m/s, its vertical launch angle 12.0 degrees and its horizontal launch angle 2.5 degrees. The 0.1 mm resolution of the positions causes the small differences.

The speed of `v_unit` is also 65.07 m/s. A rotation does not change the speed. Thus the ball speed does not need the session calibration.

A hand calculation with a calculator must give the same values to ±0.01 m/s and ±0.01 degrees.

**Check (optional): the positions in the target frame.** `p_target = R_unit_fixtureᵀ · (p_unit − p0_unit)`:

- `p1_target` = (0.0293, −0.0012, 0.0062) m
- `p2_target` = (0.1246, −0.0054, 0.0265) m

The ball moves to +X (to the target), to −Y (to the right) and to +Z (up).

**Check (optional): the image coordinates.** This check uses the nominal lens (fx = fy = 1333.3 pixels, cx = 639.5, cy = 399.5, no distortion). For camera B, it uses the assumption of section 14: camera B is parallel to camera A, at `t_unit_cam_b` = (0.10, 0, 0) m. For this arrangement, `x_b = x_a − fx × b / Z`.

| Position | Camera A (x, y) | Camera B (x, y) | Ball image radius |
| --- | --- | --- | --- |
| `p0_unit` | (476.1, 324.8) | (248.3, 324.8) | 48.6 pixels |
| `p1_unit` | (543.0, 311.7) | (314.9, 311.7) | 48.7 pixels |
| `p2_unit` | (762.0, 268.9) | (533.0, 268.9) | 48.9 pixels |

The ball moves to the right (x increases) and up (y decreases) in the image of each camera.
The disparity `x_a − x_b` is 228.1 pixels for `p1_unit`. Then `Z = 1333.3 × 0.10 / 228.1 = 0.5845 m`, as in `p1_unit`.

### 11.2 Example 2: the spin axis and the spin rate

**Input:** a ball in the target frame with:

    v = (40.0, 0.0, 10.0) m/s
    ω = (6.2, −309.4, 57.8) rad/s

**Step 1: directions.**

    |v| = √(40² + 10²) = 41.2311 m/s
    u   = (0.970143, 0, 0.242536)
    b̂   = (u × Ẑ) / |u × Ẑ| = (0, −0.970143, 0) / 0.970143 = (0, −1, 0)
    l̂   = b̂ × u = (−0.242536, 0, 0.970143)

**Step 2: components of the spin vector.**

    ω · b̂ = 309.4
    ω · l̂ = 6.2 × (−0.242536) + 57.8 × 0.970143 = 54.571
    ω · u = 6.2 × 0.970143 + 57.8 × 0.242536 = 20.033 (spin about the direction of the ball)

**Step 3: spin axis and spin rate.**

    spin_axis_deg = atan2(54.571, 309.4) = +10.00 degrees
    |ω|²          = 6.2² + 309.4² + 57.8² = 99107.64
    spin_rate_rpm = √(99107.64 − 20.033²) × 60 / (2π) = 314.176 × 9.5493 = 3000.2 RPM

The full length of the spin vector gives 3006.2 RPM. The difference (0.2 percent) is the spin about the direction of the ball. Section 8.2 does not include it.

**Check of the sign.** `ω × v` = (−3094, 2250, 12376). The left of the ball is `−b̂` = (0, 1, 0). `(ω × v) · (−b̂)` = +2250 is positive. Thus the side force is to the left, the ball curves to the left, and the spin axis is positive. This agrees with section 8.3. The OpenGolfSim output sends `spinSpeed` = 3000.2 and `spinAxis` = +10.00 without a change.

The mirror ball has `ω = (32.6, −309.4, −48.0)` rad/s. It gives `ω · l̂ = −54.474`, a spin axis of −9.99 degrees and a spin rate of 3000.0 RPM. `(ω × v) · (−b̂)` = −2246: the ball curves to the right.

### 11.3 Example 3: the sign of the spin axis with a horizontal launch angle

This example shows why the sign test uses the left of the ball (`−b̂`), not +Y.

**Input:**

    v = (39.0, −7.0, 9.0) m/s           (horizontal launch angle +10.18 degrees, vertical launch angle +12.80 degrees)
    ω = (−53.1, −309.5, −10.7) rad/s

**Step 1: directions.**

    |v| = √(39² + 7² + 9²) = 40.6325 m/s
    u   = (0.959823, −0.172276, 0.221498)
    b̂   = (u × Ẑ) / |u × Ẑ| = (−0.176664, −0.984271, 0)
    l̂   = b̂ × u = (−0.218014, 0.039131, 0.975161)

**Step 2: components and results.**

    ω · b̂ = (−53.1) × (−0.176664) + (−309.5) × (−0.984271) = 314.013
    ω · l̂ = (−53.1) × (−0.218014) + (−309.5) × 0.039131 + (−10.7) × 0.975161 = −10.969
    ω · u = −0.017 (approximately 0)
    spin_axis_deg = atan2(−10.969, 314.013) = −2.00 degrees
    spin_rate_rpm = √(314.013² + (−10.969)²) × 9.5493 = 314.204 × 9.5493 = 3000.4 RPM

**Check of the sign.** `ω × v` = (−2860.4, 60.6, 12442.2).

- `(ω × v) · (−b̂)` = −445.7. This is negative: the side force is to the right of the ball. The ball curves to the right. This agrees with the spin axis of −2.00 degrees (a slice).
- The Y component of `ω × v` is +60.6. A test with +Y gives "left". That answer is incorrect, because the ball does not go along +X.

## 12. Right-handed player: positions and image directions

- The player stands on the +Y side of the target line (to the left of the ball, seen from behind the ball). The player looks toward −Y.
- The unit is on the −Y side of the target line, opposite the player. It looks toward +Y, at the ball.
- Assumption (section 14): each camera is installed upright: the top of the image is up in the scene. The optical axis is approximately horizontal or looks down a little.

Nominal orientation of camera A (no turn and no tilt):

| Camera axis | Direction in the fixture frame |
| --- | --- |
| +X (right in the image) | +X: to the target |
| +Y (down in the image) | −Z: down |
| +Z (optical axis) | +Y: from the unit across the ball, toward the player |

Thus the nominal `R_unit_fixture` is:

    | 1   0   0 |
    | 0   0  −1 |
    | 0   1   0 |

Movement in the image of camera A and of camera B (when camera B has approximately the orientation of camera A):

| Movement in the scene | Movement in the image |
| --- | --- |
| The ball goes to the target (+X) | The ball image goes to the right (`x` increases). The ball before the impact is in the left part of the image. |
| The ball goes up (positive vertical launch angle) | The ball image goes up (`y` decreases). |
| The ball goes to the right of the target line (positive horizontal launch angle, −Y) | The ball comes nearer to the unit. The ball image becomes larger, and the disparity between the cameras increases. |
| The ball goes to the left of the target line (negative horizontal launch angle, +Y) | The ball image becomes smaller. |
| The club head comes to the ball before the impact | From the left of the image to the right. |

The legs and the shoes of the player are behind the ball in the image (farther from the unit).

## 13. Left-handed player: what changes

This section tells what changes. It does not design the left-handed case.

- **Position of the unit.** The player stands on the −Y side. The unit is on the +Y side, opposite the player, and looks toward −Y.
- **The frames do not change.** The fixture frame keeps +X to the target, +Y to the left and +Z up. The target frame and the formulas of section 8 do not change.
- **Nominal orientation.** Camera +X is −X of the fixture frame, camera +Z is −Y. The nominal `R_unit_fixture` becomes:

      | −1   0   0 |
      |  0   0  −1 |
      |  0  −1   0 |

- **Image directions.** The ball and the club go from the right to the left of the image (`x` decreases). A positive horizontal launch angle (to the right, −Y) takes the ball away from the unit: the ball image becomes smaller. The vertical direction does not change.
- **Signs.** The horizontal launch angle keeps its sign (positive is to the right). The spin axis keeps its sign (positive curves to the left). For a left-handed player, positive is then a slice, not a hook. The owner must decide if the data keep these signs or mirror them, and how OpenGolfSim expects the data of a left-handed player. This is not known.
- **Session calibration checks (section 6.5).** The expected y value of the unit origin becomes more than 0. Row 1, column 1 of `R_unit_fixture` becomes −0.707 or less. The session needs a value that tells the hand of the player.
- **Calibration fixture.** The fixture is seen from the other side. The arrangement of the balls must still be identified without error from that side, and the pointing feature must be usable. The calibration fixture specification (task V1-T5) tells what changes.
- **Parts that use the direction in the image.** For example: the association of the ball images with the flash numbers, the search for the ball before the impact, the club detector and the synthetic shot generator. Each must take the direction from the hand of the player, not from a fixed value.
- **Camera B.** The user turns the full unit to the other side. Thus camera B is then on the other side of camera A along the target line. The camera calibration gives this. No change is necessary.

## 14. Assumptions

| Assumption | Why | Who confirms |
| --- | --- | --- |
| Camera B is parallel to camera A, at `t_unit_cam_b` = (0.10, 0, 0) m (baseline `b` = 0.10 m, toward the target). Used only in the optional image check of section 11.1. | A simple arrangement for a hand calculation. The decided arrangement (owner decision of 10 December 2026: 0.25 m, each camera turned toward the other) is in the vision design, section 9.11. | Camera geometry study, task V2-T6 (#74): done |
| Each camera is installed upright: the top of the image is up in the scene. | The image directions of section 12 and the checks of section 6.5 use it. The enclosure has a design (section 5.3), but a camera can be installed upside down in it. The setting `rotation` 180 then turns the image (section 4.4). | The user, at the installation of the cameras |
| The camera and its driver do not mirror or turn the image. | The definitions of section 4 use the image as the sensor gives it. | Camera probe, issue #26 |
| OpenGolfSim positive horizontal launch angle is to the right. | The help pages do not give the sign. Most simulator software uses this sign. | Test of section 10.2 |
| OpenGolfSim positive spin axis is a hook (left). | The OpenGolfSim code example tells this. | Test of section 10.2 |
| The reference launch monitor and FlopShot use the same target line. | The comparison of the horizontal launch angles needs one target line (section 10.3). | Issue #138 |
| The example values (positions, flash times, session calibration) are not measured. | They are for a calculation by hand. | - |

## 15. Complete when

A developer can calculate the example of section 11.1 by hand and get the same shot data: ball speed 65.07 m/s, vertical launch angle 12.01 degrees and horizontal launch angle 2.50 degrees. A developer can calculate the example of section 11.2 by hand and get a spin axis of +10.00 degrees and a spin rate of 3000.2 RPM. A developer can calculate the example of section 11.3 by hand and get a spin axis of −2.00 degrees, a curve to the right.
