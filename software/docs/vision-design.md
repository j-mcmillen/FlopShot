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
| [Shot record format](shot-record-format.md) | The files of a record. Section 12 gives the analysis result (`analysis.json`). Section 5.8 gives the image labels (`annotations.json`). |
| [Calibration fixture specification](calibration-fixture-spec.md) | The calibration fixture, the fixture balls `B1`, `B2`, `B3` and the fixture definition data |
| [Capture app design](capture-app-design.md) | The record consumers (section 16) and the checks of the capture (section 13) |

Values that show "(first value)" or "(first target)" are not measured. Change them when the synthetic sessions, the camera geometry study (task V2-T6) and the first real shots give data.
Each assumption has a number (A1, A2, ...). Section 15 lists them.

## 2. Status

**Status: draft, 8 December 2026.** No code of the analysis exists at this time.
Two reviewers examine this document. The code of Vision 2 and Vision 4 starts after their approval.

The position of camera B relative to camera A is not designed. This document uses the symbol `b` (the baseline) and the angle `γ` (the angle between the two lines of sight at the ball). The numbers for `b` in section 9 are assumptions. The camera geometry study (task V2-T6, issue #74) gives the real requirement.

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
- The fields of `annotations.json`. Section 5.8 of [the shot record format](shot-record-format.md) gives them.
- The calibration fixture. [The calibration fixture specification](calibration-fixture-spec.md) gives it.
- The file of the camera calibration (task V3-T2) and the record of the session calibration (tasks V3-T5 and V3-T10). Section 11 gives only the values that the analysis needs from them.
- The OpenGolfSim output. It reads the analysis result.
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
| The capture app, for each live shot | A record consumer (capture app design, section 16) | Writes `analysis.json`, gives the shot data to the outputs and to the user interface | V5-T1 |
| The command `flopshot-analyse`, for recorded sessions | Reads the records from the disk | Writes `analysis.json` | V4-T6 |
| The benchmark, for synthetic sessions | Reads the records from the disk | Compares the result with `truth.json` (task V2-T2) | V2-T5 |

The three places call one function, `analyse_record` (section 12.2). They give the same input in the same form. Thus the same record gives the same result in the three places.

### 4.3 Rules

- **No Qt.** The package `flopshot.analysis` does not import Qt (`PySide6`, `shiboken6`, `pyqtgraph`), directly or through a different package. A test examines this, as the tests of the camera layer do.
- **The raw data does not change.** The analysis opens the files of a record for reading only. It writes only its result files, as section 12 of the shot record format tells. It does not change `shot.json`, `labels.json`, `annotations.json`, the images, `radar.npy` or `link.txt`.
- **No truth in the analysis.** The analysis does not read `truth.json`. Only the benchmark reads it.
- **Same input, same result.** The analysis uses no random numbers and no clock time in its calculations. If a method needs random samples, it uses a fixed seed. The result contains the analysis version, the detector name and the detector version (section 12 of the shot record format gives the fields).
- **SI units.** The data types use metres, seconds, metres per second, degrees and revolutions per minute (RPM), with the unit in the field name. Exception: the image coordinates are pixels, and the times of the controller are microseconds (`_us`), as in the shot record format. Only the OpenGolfSim output converts to miles per hour.
- **One value, one uncertainty.** Each value of the shot data has a standard uncertainty: one standard deviation (coverage factor k = 1), in the unit of the value. If section 12 of the shot record format stores a different coverage, the writer of the result converts it.
- **A failure is a result.** A step that cannot give a value gives the status `none` and a flag. It does not stop the analysis. Only an error in the code (an exception) stops the analysis of the record. The caller then writes the error in the log, and the record gets no `analysis.json` in that run.

## 5. Facts that make one frame difficult

Each camera gives one frame for each shot (shot record format, section 5.4). The frame contains one image of each object for each flash. These facts make the frame difficult. The synthetic sessions include them (vision plan, section 4.8).

1. **An object that does not move gets the light of each flash.** The ball before the impact, the tee and the mat are lit by each flash in the exposure. Thus they are brighter than one image of a ball that moves. The ball before the impact gets the light of each flash before the impact only. If `k` flashes occur before the impact, the image of the ball before the impact is approximately `k` times as bright as one image of the ball that moves. It is frequently saturated. The associate step uses this fact (section 8.2).
2. **The club head can cover ball images after the impact.** The club head follows the ball. In the first flash after the impact, the club head can be on the line of sight to the ball. Thus a fast shot can give only two ball images in a frame with three flashes. The associate step and the quality flag `club_overlap` (section 10.1) use this fact.
3. **A result from one camera has no measured horizontal launch angle.** One camera measures the movement in its image plane well. It measures the depth only from the radius of the ball image, and this depth is not accurate (section 9.5). The horizontal launch angle depends on the depth (section 9.4). Thus a result from one camera gives the horizontal launch angle the status `estimated` or `none`, never `measured`.

Other facts:

- The legs and the shoes of the player can be in the frame. They are lit by each flash and they move slowly.
- The strobe is at one side. Thus the brightness changes across the ball. The edge of the ball on the side away from the strobe is dark. The circle fit uses edge points with a weight (section 7.3).
- Each flash has a width of 12 microseconds (firmware default). A ball at 60 m/s moves 0.72 mm during one flash: 1.9 pixels at 0.5 m and 1.0 pixel at 1.0 m. The ball image is a little longer in the direction of the movement. The centre of the image is the position at the centre of the flash. Thus the time of each image is the start of the flash plus half the flash width (section 8.2).
- A frame without a flash is dark. The cameras see only the light of the strobe (vision plan, section 4.1).
- A slow ball gives ball images that overlap. With 1500 microseconds between the flashes, the images are separate only above approximately 33 m/s (capture app design, section 13). Vision 7 gives the method for chips. The first version gives the flag `few_ball_images` or `ball_not_found` for these shots.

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
| `FOCAL_NOMINAL_PX` | 1333.3 pixels (4 mm lens, 3 micrometre pixels) | Interface note. The camera calibration gives the real value. |
| `IMAGE_WIDTH_PX`, `IMAGE_HEIGHT_PX` | 1280, 800 | Interface note |
| `GRAVITY_MPS2` | 9.81 m/s² | - |
| `BALL_RADIUS_PX` at 0.5 m and at 1.0 m | Approximately 57 pixels and 28 pixels | `FOCAL_NOMINAL_PX` × `BALL_RADIUS_M` / distance |

### 6.3 Flash

The analysis gets the flash times from the record. One camera trigger gives the same flashes to the two cameras.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `frame` | int | - | The frame (camera trigger) of the flash |
| `flash` | int | - | The index of the flash in `flash_us` of that frame, from 0 |
| `start_us` | int | µs | The start of the flash, from `flash_us` (shot record format, section 5.4) |
| `t_us` | float | µs | The time of the images of this flash: `start_us` + `width_us` / 2 |
| `width_us` | int | µs | The flash width, from `controller_record.flash.width_us`. If the record has no controller record, from `settings.controller` (`flash_width_us`). |

Rules:

- The analysis uses `flash_us` of the frame of camera A. If the frame of camera A is missing, it uses camera B. If the two lists are not equal, the analysis uses the list of the controller record (`frame_flash_us`, or `flash_us` for one frame), and writes a warning in the log.
- The first value of `flash_us` comes from an interrupt and can be late by some microseconds. The intervals are exact to 0.1 µs (controller link). Thus this error moves all the times of a shot by the same value. It does not change a speed.
- If `flash_us` is empty, the frame has no flash. The analysis gives the flag `ball_not_found`.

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
| `r_b_from_a` | `Mat3` | - | The rotation from camera frame A to camera frame B: `p_cam_b = r_b_from_a @ p_cam_a + t_b_from_a_m` |
| `t_b_from_a_m` | `Vec3` | m | The translation of the same relation. The baseline `b` is the length of the position of the optical centre of camera B in camera frame A: `b = ‖r_b_from_a.T @ t_b_from_a_m‖`. |
| `rms_px` | dict of camera to float | px | The reprojection error of the camera calibration |

`CameraModel`:

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `fx_px`, `fy_px` | float | px | Focal length. Nominal 1333.3 px. |
| `cx_px`, `cy_px` | float | px | Principal point. Nominal 639.5 px, 399.5 px (the centre of the image). |
| `dist` | tuple of 5 floats | - | Lens distortion, in the order of OpenCV: k1, k2, p1, p2, k3 |
| `width_px`, `height_px` | int | px | The image size of the calibration. The analysis does not use the calibration for a frame of a different size. |

The unit frame is camera frame A. Thus the analysis gives all positions in camera frame A.

### 6.6 Session calibration (values that the analysis uses)

Tasks V3-T5 and V3-T10 give the record of the session calibration. Task V3-T4 (the fixture solver) calculates these values. The definitions of the aim, the level and the distance are in [the coordinate frames document](vision-frames.md).

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `session_calibration_id` | text | - | The identifier |
| `calibration_id` | text | - | The camera calibration that the fixture solver used |
| `fixture_id` | text | - | The fixture definition ([calibration fixture specification](calibration-fixture-spec.md)) |
| `created_utc` | time | - | When the app made the session calibration |
| `aim_unit` | `Vec3` | - | Unit vector: the direction of the fixture +X axis (the target line) in the unit frame |
| `up_unit` | `Vec3` | - | Unit vector: the direction of the fixture +Z axis (the level) in the unit frame |
| `reference_point_unit_m` | `Vec3` | m | The reference point of the fixture in the unit frame |
| `distance_m` | float | m | The distance from the origin of the unit frame to the reference point. Permitted: 0.5 m to 1.0 m. |
| `aim_sigma_deg`, `level_sigma_deg` | float | deg | The standard uncertainty of the aim and of the level |
| `scale_check` | text | - | `"pass"`, `"warning"` or `"fail"`: the result of the check of the distances between the fixture balls (vision plan, section 4.4, step 7) |
| `scale_error_ratio` | float | - | The measured distances divided by the known distances, minus 1. For example 0.004 is 0.4 %. |
| `t_b_from_a_m` | `Vec3` or `None` | m | A corrected translation of camera B, if the check made a small correction. `None` if no correction. |

### 6.7 Movement status

Tasks V3-T6 and V3-T7 give the movement check and the flag in each record. The analysis needs one value for each record:

| Field | Type | Meaning |
| --- | --- | --- |
| `movement` | text | `"not_moved"`: the check found no turn or tilt after the session calibration. `"moved"`: the check found a turn or a tilt. `"not_known"`: the frames did not show a background. `"not_run"`: no check was done for this record. |
| `session_calibration_id` | text or `None` | The session calibration that the check used as its reference |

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

### 7.2 Output types

`BallObservation`: one image of a ball in one frame. The ball circle of `annotations.json` uses the same geometry: `x`, `y`, `r` and `confidence` (shot record format, section 5.8).

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `camera` | text | - | `"a"` or `"b"` |
| `frame` | int | - | The frame index |
| `x`, `y` | float | px | The centre of the circle, in image coordinates |
| `r` | float | px | The radius of the circle |
| `confidence` | float | 0 to 1 | The confidence of the detector that this is one image of a ball |
| `centre_sigma_px` | float | px | The standard uncertainty of `x` and of `y`, from the residuals of the circle fit |
| `r_sigma_px` | float | px | The standard uncertainty of `r` |
| `brightness` | float | grey level | The mean grey level inside the circle |
| `saturated_fraction` | float | 0 to 1 | The part of the pixels inside the circle with the level 255 |
| `arc_deg` | float | deg | The angle of the edge that the circle fit used. 360 for a full edge. Less for a ball that the club covers or that is at the edge of the image. |
| `merged` | bool | - | `true` if the region is larger than one ball image and can contain two ball images that overlap |

`ClubObservation`: one image of the club head in one frame.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `camera`, `frame` | text, int | - | As above |
| `x`, `y` | float | px | The reference point of the club head: the centre of the region of the club head, without the shaft |
| `box_x_min`, `box_y_min`, `box_x_max`, `box_y_max` | float | px | The box that contains the club head |
| `confidence` | float | 0 to 1 | The confidence of the detector |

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

The first detector uses classical image processing. It uses the method of the ball finder of the capture checks (`flopshot.core.ballfind`) as its first stage. It adds a sub-pixel circle fit. All thresholds are first values.

1. Background: the median of a sub-sampled image (each 8th pixel and row).
2. Threshold: background + 40 grey levels, not below 30 (as `ballfind`). Close small holes (a morphological close of 3 px). A dark mark on a marked ball must not cut the region into pieces (vision plan, section 7).
3. Regions: connected components. Keep a region if its area is between π × (0.6 × `ball_r_min_px`)² and 4 × π × `ball_r_max_px`². A region that is larger than 1.6 × π × `ball_r_max_px`², or that is not round, can be a club head or two ball images that overlap (`merged`).
4. Edge points: from the centre of the region, 64 radial lines. On each line, find the maximum of the gradient with a parabola through three samples (sub-pixel). Keep the point if the gradient is more than 10 grey levels for each pixel.
5. Circle fit: an algebraic fit (Taubin) gives the first circle. Then a geometric least-squares fit (Gauss-Newton, 10 iterations maximum) with a robust weight (Huber, 1 px) and a weight from the gradient of each edge point. Thus the dark side of the ball away from the strobe gets less weight, but it stays in the fit.
6. Accept the circle if: `r` is in the range of the context, 16 or more edge points remain, `arc_deg` is 120 degrees or more, and the RMS of the residuals is 1.0 px or less.
7. `centre_sigma_px` = RMS of the residuals × √(2 / number of edge points), minimum 0.05 px.
8. `confidence` = (`arc_deg` / 360) × exp(−RMS / 0.5 px) × min(1, contrast / 80 grey levels).
9. Club head: a region that is not a ball and that has an area of 2 or more ball images. The first version gives the centre of the region and its box, with `confidence` 0.5. Task V6-T1 gives the club head detector.

The circle fit is a separate function (`flopshot.analysis.detect.circlefit`). A trained detector uses it as its last step (vision plan, task V11-T3).

First target: the random error of a ball centre is 0.5 px or less (one standard deviation) on the synthetic images. The error model (section 9) uses this value (assumption A1).

Cases that fail:

- **Ball images that overlap.** A slow ball (less than approximately 33 m/s) gives one region with two or more ball images. The detector gives one observation with `merged` `true`, or no observation. Vision 7 gives the fit for this case.
- **A ball that the club head covers.** The edge is partly hidden. If `arc_deg` is less than 120 degrees, the detector gives no observation. If the ball region touches the club region, the two can become one region.
- **A ball at the edge of the image.** As a covered ball.
- **A saturated ball before the impact.** The light of many flashes can make the image larger than the ball (blooming). The radius is then too large. The centre stays correct if the blooming is the same in all directions.
- **JPEG frames.** The compression changes the edges. The centre is less accurate. The shot record format tells the encoding of each frame.
- **Bright objects that do not move.** A second ball on the mat, the tee or a shoe can give a ball observation. The associate step rejects them.
- **A frame that is more than half bright.** The threshold is then above the ball images (capture app design, section 13).

### 7.4 Other detectors

- **Trained detector (Vision 11).** It obeys the same interface and gives the same types. The circle fit stays as its last step. A setting selects the detector by its name. The benchmark decides which detector is the default (task V11-T4).
- **Image label detector.** It reads the image labels of `annotations.json` for the frame and gives them as observations, with `confidence` 1 for a label with the source `human`. The benchmark uses it to measure the steps after the detect step without the errors of the detector. The analysis in the app does not use it.
- **Image labels from the detector.** The labelling tool (task V9-T3) writes the observations of the first detector as image labels with the source `finder`. The geometry is the same, thus no conversion is necessary.
