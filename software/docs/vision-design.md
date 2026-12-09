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
