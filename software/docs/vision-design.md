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
| `flash` | int | - | The flash number: the index of the flash in `flash_us` of the frame in the shot record, from 0. `annotations.json` uses the same number (shot record format, section 5.8). |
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

### 6.6 Session calibration (values that the analysis uses)

Tasks V3-T5 and V3-T10 give the record of the session calibration. Task V3-T4 (the fixture solver) calculates these values. The definitions of the aim, the level and the distance are in [the coordinate frames document](vision-frames.md).

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `session_calibration_id` | text | - | The identifier |
| `calibration_id` | text | - | The camera calibration that the fixture solver used |
| `fixture_id` | text | - | The fixture definition ([calibration fixture specification](calibration-fixture-spec.md)) |
| `created_utc` | time | - | When the app made the session calibration |
| `R_unit_fixture` | `Mat3` | - | The rotation of the fixture frame in the unit frame ([coordinate frames](vision-frames.md), section 6.2). Column 1 is the aim. Column 3 is the level. |
| `t_unit_fixture` | `Vec3` | m | The reference point of the fixture in the unit frame |
| `distance_m` | float | m | `‖t_unit_fixture‖`: the distance from the origin of the unit frame to the reference point. Permitted: 0.5 m to 1.0 m. |
| `aim_sigma_deg`, `level_sigma_deg` | float | deg | The standard uncertainty of the aim and of the level |
| `scale_check` | text | - | `"pass"`, `"warning"` or `"fail"`: the result of the check of the distances between the fixture balls (vision plan, section 4.4, step 7) |
| `scale_error_ratio` | float | - | The measured distances divided by the known distances, minus 1. For example 0.004 is 0.4 %. |
| `t_unit_cam_b` | `Vec3` or `None` | m | A corrected position of camera B, if the check made a small correction. `None` if no correction. |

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
| Input | All the `FrameDetections` of the record, the flashes (section 6.3), the camera calibration (or `None`), the tee zones (a hint), the radar ball speed (a hint, or `None`) |
| Output | `Association` |

`BallImage`: one ball observation with its place in the shot.

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `obs` | `BallObservation` | - | The observation |
| `at_rest` | bool | - | `true` for the ball before the impact. It does not move and gets the light of each flash before the impact. It has no flash number. `annotations.json` uses the same name (shot record format, section 5.8). |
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
| `flashes_at_rest` | int or `None` | - | The estimated number of flashes before the impact (`k` in section 5). `None` if not known. |
| `moving` | dict of camera to tuple of `BallImage` | - | The images of the ball that moves, in the sequence of the flashes |
| `pairs` | tuple of `StereoPair` | - | The flashes with an image in the two cameras that pass the epipolar check |
| `club` | dict of camera to tuple of `ClubImage` | - | The club head images |
| `rejected` | tuple of `BallObservation` | - | The ball observations that the step did not use. The review queue (task V9-T4) can show them. |
| `ambiguous` | bool | - | `true` if two assignments of the flash numbers were almost equally good (method, step 5) |

Method (first version, task V4-T2). All thresholds are first values.

1. **Ball at rest.** In each camera, a ball observation is a candidate for the ball at rest if one of these is true: its `brightness` is 1.5 times or more the median `brightness` of the other ball observations of the frame, its `saturated_fraction` is more than 0.3, or its centre is in the tee zone. The step selects the candidate that is nearest to the start of the line of the moving images (step 2). The other candidates are objects that do not move, for example a second ball on the mat. They go to `rejected`.
2. **Line of the moving ball.** The images of the moving ball are on an approximately straight line in the image. Gravity bends the line by less than 0.1 px in 3 ms. The spaces between the images are in proportion to the differences of the flash times. The direction of the movement in the image comes from [the coordinate frames document](vision-frames.md), section 12 (for a right-handed player, the ball image goes to the right).
3. **Search.** For each set of 2 or more candidates (maximum 10 candidates) and for each assignment of increasing flash numbers along the direction of the movement, fit `x(t)` and `y(t)` as straight lines in time. Calculate the residual, normalized with `centre_sigma_px`. The radii of the images must agree within 15 percent. The step selects the assignment with the smallest value of (normalized residual) − 2 × (number of images). Thus it prefers more images.
4. **Two images.** Two images give no residual. The step accepts them only if the speed (from the spacing and the expected distance) is 3 m/s to 90 m/s and the direction is within 45 degrees of the expected direction. If a ball at rest is there, the line must pass within 3 radii of it.
5. **Missing images.** If the club head covers the first image after the impact, an image is missing. Equal spaces between the flashes then make the assignment ambiguous: flash numbers (1, 2) and (0, 2) give a speed that is different by a factor of 2. The step uses these facts to decide: the estimated number of flashes at rest (step 6), the distance of the first moving image from the ball at rest, the radar ball speed (if known), and the box of the club head over the place of a missing image. If two assignments stay almost equal (score difference less than 1), the step selects the assignment nearest to the radar ball speed, or else the assignment with consecutive flash numbers, and sets `ambiguous`.
6. **Flashes at rest.** `flashes_at_rest` = round(brightness of the ball at rest / median brightness of the moving images), limited to 0 to (number of flashes − number of moving images). If the ball at rest is saturated, this value is a lower limit only.
7. **Pairs.** For each flash with an image in the two cameras, calculate `epipolar_px` with the camera calibration (undistorted centres). Accept the pair if `epipolar_px` is 2 px or less. If the two cameras have different flash numbers for the same images (for example, one camera did not see the first image), try the flash numbers of camera B shifted by −1 and +1. Use the shift with the smallest sum of `epipolar_px`. Without a camera calibration, the step makes no pairs.
8. **Club images.** Sort the club observations of each camera along the direction of the movement. The club head gets the light of each flash. Thus the last club image gets the last flash number, the one before it the flash number before, and so on. If two club images overlap (`merged` region), the step gives `flash` `None` for them.

Cases that fail:

- Ball images that overlap (a slow ball): too few separate images. The quality flag is `few_ball_images` or `ball_not_found`.
- The club head covers ball images: missing images and a possible wrong assignment (step 5). The quality flag is `club_overlap`.
- A bright object that is on the line of the ball by chance: a wrong image in the line. The fit residual (section 8.4) finds it if there are 4 or more positions.
- No ball at rest: all the flashes were after the ball left its position. The analysis then has no `p0_unit` from the image. Section 8.4 tells what it uses.
- A camera without a frame: no pairs. The quality flag is `one_camera`.

### 8.3 Step 3: position

| Item | Value |
| --- | --- |
| Input | The `Association`, the camera calibration (or `None`) |
| Output | `BallPositions` |

`BallPosition`:

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `flash` | int or `None` | - | The flash number. `None` for the ball at rest. |
| `t_us` | float or `None` | µs | The time of the position. `None` for the ball at rest. |
| `p_unit_m` | `Vec3` | m | The centre of the ball in the unit frame |
| `p_unit_cov` | `Mat3` | m² | The covariance of `p_unit_m` |
| `method` | text | - | `"stereo"` (two cameras) or `"radius"` (one camera, the depth from the radius of the ball image) |
| `reprojection_px` | float or `None` | px | The RMS reprojection error of a stereo position |

`BallPositions`:

| Field | Type | Meaning |
| --- | --- | --- |
| `moving` | tuple of `BallPosition` | One position for each flash of the moving ball, in the sequence of the flashes |
| `at_rest` | `BallPosition` or `None` | The ball before the impact. Its `p_unit_m` is `p0_unit` of [the coordinate frames document](vision-frames.md), section 7. |
| `method` | text | `"stereo"`, `"radius"` or `"none"`: the method of the positions in `moving` |
| `radius_camera` | text or `None` | The camera of the radius method |

Method (first version, task V4-T3):

1. **Line of sight to the centre of the ball.** The image of a sphere is an ellipse. Its centre is not the image of the centre of the sphere. At the edge of the image, at 0.5 m, the difference is approximately 1.2 px (section 9.6). The step corrects it as follows. Undistort the points of the circle (OpenCV `undistortPoints`) to normalized coordinates. Let `ρ` be the distance of the circle centre from the principal point and `r` the radius, both normalized (divided by the focal length). The two edge points on the radial line are at `ρ − r` and `ρ + r`. Then:

        θ₁ = atan(ρ − r),  θ₂ = atan(ρ + r)
        θ  = (θ₁ + θ₂) / 2          angle of the centre of the sphere from the optical axis
        α  = (θ₂ − θ₁) / 2          half-angle of the cone that touches the sphere

   The line of sight to the centre of the sphere is in the radial direction of the circle centre, at the angle `θ` from the optical axis. For a circle at the principal point, `θ` is 0.
2. **Stereo.** If the flash has a `StereoPair`, intersect the two lines of sight. Use the mid-point of the shortest segment between the lines as the first value, then 2 Gauss-Newton iterations that make the reprojection error in the two images a minimum. Use `t_unit_cam_b` of the session calibration if it has one, else the value of the camera calibration.
3. **Radius.** Without a pair, the distance from the optical centre to the centre of the ball is `BALL_RADIUS_M / sin(α)`. The position is this distance along the line of sight.
4. **Covariance.** Propagate the uncertainty of the image values (`centre_sigma_px` for `x` and `y`, `r_sigma_px` for `r`, with a minimum of 0.2 px each, first value) through the Jacobian of the calculation: `p_unit_cov = J · diag(σ²) · Jᵀ`.
5. **Selection.** If 2 or more flashes have a stereo position, `moving` contains only the stereo positions. Else it contains the radius positions of the camera with more moving images (camera A if they are equal). The step does not mix the two methods in one fit.
6. **Ball at rest.** Stereo if the two cameras have it, else radius. A saturated ball at rest can have a radius that is too large (section 7.3). Thus its radius depth is less accurate.

Cases that fail:

- No camera calibration: the step uses the nominal lens (section 6.5), no distortion and the radius method. The quality flags are `no_camera_calibration` and `one_camera`.
- A pair with a reprojection error of more than 2 px: the step removes the pair.
- A ball near the edge of the image: the distortion model is less accurate there.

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
| `chi2_per_dof` | float or `None` | - | The sum of the squares of the normalized residuals, divided by the degrees of freedom. `None` for 2 positions. |
| `gravity` | bool | - | `true` if the fit included gravity |

Method (first version, task V4-T4):

1. Model, with `t` in seconds from `t0`:

        p(t) = p₀ + v · t + ½ · g · t²
        g    = −GRAVITY_MPS2 × (column 3 of R_unit_fixture)

   The unknowns are `p₀` and `v` (6 values). Without a session calibration, the direction of gravity is not known. Then `g` = 0 and `gravity` is `false`. Over 3 ms, gravity moves the ball by 0.044 mm. Thus the error is very small for the first flash pattern. For the longer patterns of Vision 7 (for example 100 ms), gravity moves the ball by 49 mm and the session calibration is necessary.
2. Weighted least squares with the full covariance of each position (generalized least squares). The depth of a stereo position is much less accurate than its other two components. The covariance gives each component its correct weight.
3. Two positions or more are necessary. With two positions, the fit has no residual.
4. Outliers: with 4 positions or more, if `chi2_per_dof` is more than 9, remove the position with the largest normalized residual and fit again. Do this one time only.
5. Launch time: find `t` where `(p(t) − p_rest) · v = 0`, with `p_rest` the position of the ball at rest. Then move the reference time to `launch_us` and give `p_unit_m` and `v_unit_mps` at that time. The ball leaves the club during the contact time (approximately 0.45 ms, assumption A9). Thus `launch_us` is approximately the time of the impact plus half the contact time.
6. Without a ball at rest, `p0_unit` is the position of the fit at the first flash after the impact, moved back along `v` to the tee zone if one is known. The launch angles do not use `p0_unit` (coordinate frames, section 7).
7. Air drag is not in the model. At 60 m/s it reduces the speed by approximately 0.07 m/s (0.1 %) in 3 ms (assumption A10). The first version does not correct it.

Cases that fail:

- A wrong assignment of the flash numbers with 2 positions: a wrong speed and no residual to find it. The associate step sets `ambiguous` (section 8.2).
- A speed of less than 3 m/s or more than 90 m/s, or a velocity that goes toward the unit side of the tee by more than 60 degrees (first values): not possible for a full swing or a chip. The quality flag is `fit_rejected`.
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
| `vla_deg`, `vla_sigma_deg` | float | deg | The vertical launch angle and its standard uncertainty |
| `hla_deg`, `hla_sigma_deg` | float | deg | The horizontal launch angle and its standard uncertainty |
| `reference` | text | - | `"session_calibration"` or `"nominal"` |
| `session_calibration_id` | text or `None` | - | The session calibration that the step used |

Method (first version, task V4-T4):

1. `R = R_unit_fixture` of the session calibration. Without a session calibration, `R` is the nominal `R_unit_fixture` of [the coordinate frames document](vision-frames.md), section 12 (the unit level, camera A perpendicular to the target line), and `reference` is `"nominal"`.
2. `v_target = Rᵀ · v_unit`, `v_target_cov = Rᵀ · v_unit_cov · R` ([coordinate frames](vision-frames.md), section 7).
3. The angles: the formulas of [the coordinate frames document](vision-frames.md), section 8.2. This document does not repeat them.
4. The uncertainty: propagate `v_target_cov` through the Jacobian of the formulas (`σ_fit`). Then add the uncertainty of the reference:

        vla_sigma² = σ_fit,vla² + level_sigma²
        hla_sigma² = σ_fit,hla² + aim_sigma² + (level_sigma × tan(vla))²

   The last term is a tilt of the level about the target line. It turns a part of the vertical velocity into a horizontal velocity. With the nominal reference, `aim_sigma_deg` and `level_sigma_deg` are 3 degrees (first value).

Only this step and the spin axis use the aim and the level (vision plan, section 4.2).

Cases that fail:

- No session calibration: the angles come from the nominal reference. The quality flag is `no_session_calibration`.
- The unit moved after the session calibration: an offset of the angles. The quality flag is `unit_moved`, if the movement check found it.
- The user pointed the fixture incorrectly: the error goes into each horizontal launch angle of the session, at a ratio of 1 to 1. Nothing in the analysis finds it (vision plan, section 7).
- The mat is not level: an offset of the vertical launch angle (vision plan, section 7).

### 8.6 Step 6: club

| Item | Value |
| --- | --- |
| Input | The club images of the `Association`, the `BallFit`, the ball at rest, the camera calibration, the radar values (or `None`), the microphone time `mic_us` of the controller record (or `None`), the sound delay |
| Output | `ClubResult` |

`RadarValues` (task V6-T3 gives the method):

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `club_speed_mps`, `club_speed_sigma_mps` | float or `None` | m/s | The club speed from the radar, corrected for the direction of the radar |
| `ball_speed_mps`, `ball_speed_sigma_mps` | float or `None` | m/s | The ball speed from the radar, corrected in the same way |

`ClubResult`:

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `club_speed_mps` | float or `None` | m/s | The speed of the club head immediately before the impact, from the images |
| `club_speed_sigma_mps` | float or `None` | m/s | Its standard uncertainty |
| `method` | text | - | `"stereo"`, `"ball_depth"` or `"none"` |
| `impact_us` | float or `None` | µs | The time of the impact, from the images |
| `mic_impact_us` | float or `None` | µs | `mic_us` minus the sound delay |
| `mic_difference_us` | float or `None` | µs | `impact_us` − `mic_impact_us` |
| `radar_club_difference` | float or `None` | - | (`club_speed_mps` − radar club speed) / radar club speed |
| `radar_ball_difference` | float or `None` | - | (`ball_speed_mps` of the fit − radar ball speed) / radar ball speed |

Method (first version, tasks V6-T1 and V6-T2):

1. Select the club images before the impact: `t_us` less than `launch_us`. Without `launch_us`, select the club images of the flashes before the first moving ball image.
2. Position of the reference point of the club head for each flash: stereo if the two cameras have a club image of that flash, else the depth of the ball at rest (assumption A8): the point is on its line of sight, at the depth of the ball at rest.
3. Speed: the distance between the positions of the last two club images before the impact, divided by their time difference. With 3 images or more, a straight-line fit of the last 3.
4. Uncertainty: 3 px for the reference point (first value: the centre of a region is less accurate than a circle fit), and 20 mm for the assumed depth (assumption A8).
5. `impact_us` = `launch_us` − 225 µs (half the contact time, assumption A9).
6. Calculate the differences to the radar and the microphone. The comparison report (task V6-T4) uses them.

Cases that fail:

- All the flashes after the impact: no club image before the impact. `club_speed_mps` is `None`.
- Club images that overlap (a driver head is long along the target line): `flash` is `None`, no speed.
- The club head outside the frame, or only the shaft in the frame.
- The reference point moves on the club head when the head turns. This gives a small error of the speed.

### 8.7 Step 7: spin

| Item | Value |
| --- | --- |
| Input | The moving ball images and their pixels, the `BallPositions`, the reference (`R`), the ball type of the labels, the definition of the marking pattern (task V8-T1) |
| Output | `SpinResult` |

`SpinResult`:

| Field | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `spin_rate_rpm`, `spin_rate_sigma_rpm` | float or `None` | RPM | The spin rate and its standard uncertainty |
| `spin_axis_deg`, `spin_axis_sigma_deg` | float or `None` | deg | The spin axis and its standard uncertainty |
| `omega_target_radps` | `Vec3` or `None` | rad/s | The spin vector in the target frame ([coordinate frames](vision-frames.md), section 8.1) |
| `method` | text | - | `"pattern"` or `"none"` |
| `orientations` | tuple of (`flash`, quaternion, `sigma_deg`) | - | The orientation of the ball for each flash, in the unit frame |

Method (Vision 8, tasks V8-T2 and V8-T3):

1. Only a ball with a known pattern (the ball type of task V8-T5). For a different ball, the result is `method` `"none"` and the status of the two spin values is `none`.
2. For each moving ball image, find the orientation of the ball: compare the image with the known pattern, seen along the line of sight of the position of that flash. The pattern makes the orientation unique.
3. For two consecutive flashes, the relative rotation `q₂ · q₁⁻¹` gives an angle `φ` and an axis `n`. The spin vector is `ω = φ · n / Δt`. The relative rotation is in the unit frame. Thus the change of the line of sight between the flashes does not go into the spin.
4. The rotation between two flashes must be less than 180 degrees, else it is ambiguous. With 1500 µs between the flashes, the maximum spin rate is 30 / Δt = 20 000 RPM.
5. With 3 images or more, a weighted mean of `ω`. Then `omega_target_radps = Rᵀ · ω`. The spin rate and the spin axis come from the formulas of [the coordinate frames document](vision-frames.md), sections 8.2 and 8.3.
6. The spin axis is not defined if the part of `ω` perpendicular to the direction of the ball is less than 100 RPM (first value). Its status is then `none`.

Uncertainty: with an orientation error `σ_o` (degrees) for each image, `σ_rate ≈ √2 · σ_o / (360 · Δt) × 60` RPM for 2 images. For `σ_o` = 2 degrees and Δt = 1.5 ms, this is 314 RPM. With 3 images, approximately 157 RPM.

Cases that fail:

- A ball without a pattern. Before Vision 8, all balls.
- Marks that do not show: saturated images, an ink that does not show in infrared light (vision plan, section 7), a small image at 1.0 m (a radius of 28 px).
- Fewer than 2 moving images.
- A spin rate of more than 20 000 RPM: the result is wrong (aliasing). No golf shot gives this. 
- A top spin result (a spin axis of more than 90 degrees from back spin): not possible for a full swing or a chip. The status of the two spin values becomes `estimated` at best.

Critical path stage 5 tells to send an estimated spin until the system measures the spin. This document does not design that estimate (section 14, open item 3).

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
| `uncertainty` | float or `None` | the unit of the key | The standard uncertainty (k = 1) |
| `status` | text | - | `measured`, `estimated` or `none` |
| `confidence` | float | 0 to 1 | Section 10.4 |

`Quality`:

| Field | Type | Meaning |
| --- | --- | --- |
| `flags` | tuple of text | The flags of section 10.1 that apply, in the sequence of that table |
| `values` | dict of key to `ShotValue` | The six values of the shot data |

Section 12 of the shot record format gives the encoding of the values and of the flags in `analysis.json`. Section 10 of this document gives the rules.
