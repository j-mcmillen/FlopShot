# FlopShot vision software and simulator link: plan

## 1. About this document

This document gives the plan for the vision software and for the link to the simulator software.
It gives a design outline, the milestones and the tasks.
The work is stage 4 and stage 5 of [the critical path](../../docs/critical-path.md).
Each task is an issue on GitHub. One person can do one task.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.
[The glossary](../../docs/glossary.md) gives the technical names.

Values that show "(first target)" are the first targets.
Change them when the camera geometry study and the first real shots give data.

## 2. Status

**Status: draft, 8 December 2026.** The owner made the decisions in section 3. No code of the vision software exists at this time.
The design outline in section 4 is not the design. The first milestone writes the design documents.

## 3. Decisions

| Subject | Decision |
| --- | --- |
| Shot data | The software measures the speed of the ball, the vertical launch angle, the horizontal launch angle, the speed of the club and the spin. |
| Method | The software calculates the shot data with geometry from the two calibrated cameras. The detector is a part that can be replaced. |
| Trained detector | A trained detector is a later milestone. It replaces the first detector only if the benchmark shows that it is better. |
| Labels | The app gets a labelling tool. A person marks the ball and the club in the images. |
| Vision language model (VLM) | A VLM can make labels as an optional function. It is not necessary for the first version. A person examines a sample of its labels to measure their accuracy. The first VLM is the Claude API, behind an interface. |
| Types of shot | Full swings and chips. Putts are later work. |
| Data before the board is available | Synthetic images with known shot data. |
| Aim and level | The user puts a 3D-printed calibration fixture on the mat at the start of a session. The mat gets no marks. Between the shots, the app only finds out if the unit moved. |
| Balls for the spin | Balls with a known pattern first. Balls without a pattern are later work. |
| Accuracy check | Synthetic shot data, the comparison with the side radar, and the check with the calibration fixture. The system has no second launch monitor. |
| Sequence | The simulator link and the vision software are parallel work. |
| Persons | More than one person does the work. Each task is small. |
| Computer | The capture app and OpenGolfSim operate on the same Windows computer. |

These decisions of the capture app stay applicable: Windows only, records on the local disk only, no record is deleted, Claude reviews and the author merges.

## 4. Design outline

### 4.1 Where the code is

The capture app design (section 16) gives two record consumers for later functions. This plan uses them.

- **Analysis** (package `flopshot.analysis`). It gets each completed record and calculates the shot data. It writes the file `analysis.json` in the record folder. It does not change the raw files.
- **Outputs** (package `flopshot.output`). They get the shot data. The first output is the OpenGolfSim output.

The same analysis code operates in three places: in the app for each live shot, in a command for recorded sessions, and in the benchmark for synthetic sessions.

### 4.2 Steps of the analysis

| Step | Input | Output | Notes |
| --- | --- | --- | --- |
| 1. Detect | One frame of one camera | The images of the ball (centre, radius, confidence) and of the club head | The detector can be replaced. The first detector uses a threshold, edge points and a circle fit. |
| 2. Associate | The ball images of the two cameras, the flash times, the tee position | The flash number of each ball image, and its pair in the other camera | The tee watcher gives the position of the ball before the shot. |
| 3. Position | The pairs, the camera calibration | One position in three dimensions for each flash | If only one camera shows the ball, the radius of the ball image gives the distance. This result is less accurate and has a flag. |
| 4. Fit | The positions, the flash times | The speed and the direction, with an uncertainty | The fit includes gravity. |
| 5. Reference | The direction, the aim and the level of the session | The two launch angles | Only this step uses the position of the unit. |
| 6. Club | The images of the club head before the impact | The speed of the club | The analysis compares it with the radar value. |
| 7. Spin | The ball images for each flash, the positions | The spin rate and the spin axis | For balls with a known pattern. |
| 8. Quality | All the results | Flags and a confidence for each value | The app does not send a value with a bad confidence as a measured value. |

### 4.3 Calibration

| Type | What it gives | When |
| --- | --- | --- |
| Camera calibration | The lens data of each camera, and the position of camera B relative to camera A | One time, with a printed flat target that the user shows in many positions. It stays correct while the two cameras do not move in the enclosure. |
| Session calibration | The aim (the target line), the level, and a check of the camera calibration | At the start of each session, with the calibration fixture. Again when the app finds that the unit moved. |
| Ball position | The position of the ball before the shot | For each shot, automatically (tee watcher). |
| Movement check | A warning that the unit turned or tilted after the session calibration | For each shot, automatically. It does not measure the aim. |

The speed of the ball, the speed of the club and the spin do not use the aim and the level. Only the two launch angles use them.

### 4.4 Calibration fixture

The calibration fixture is a 3D-printed part. The user puts it on the mat and points it along the target line.

- The fixture holds two or three golf balls at known positions and at two heights or more. The detector of the shots finds these balls. Thus no printed mark must show in infrared light, and the check uses the same software as a shot.
- The arrangement of the balls is not symmetric. Thus the app cannot read the direction incorrectly.
- The app measures the positions of the balls and compares the distances between them with the measured dimensions of the printed part. This is a check of the scale and of the two cameras together.
- A small difference corrects the position of camera B relative to camera A. A large difference tells the user to do the camera calibration again.
- The position and the direction of the fixture give the aim and the level of the session.
- The fixture does not replace the camera calibration. One view of a small object does not give the lens data.
- The user removes the fixture before the first shot. The ball gate stays closed while the fixture is in the image.

The movement check uses objects in the background that do not move. It does not use the mat. A mat that moves does not change the launch angles. A unit that turns or tilts changes them.

### 4.5 Detector and labels

- The detector has one interface: one frame goes in, a list of ball and club observations comes out.
- The first detector uses classical image processing. It also gives the first labels in the labelling tool.
- The labels of a record are in a new file, `annotations.json`. Each label has a source: `finder`, `human` or `vlm`. The file keeps the history of the changes.
- The trained detector must operate on the computer of the app (CPU or the AMD graphics card) while OpenGolfSim operates.

### 4.6 OpenGolfSim output

The milestone "OpenGolfSim plugin: shot output" contains this work. [The OpenGolfSim output document](opengolfsim-output.md) gives the protocol (issue #57). Pull request #62 adds this document.

- OpenGolfSim has a Developer API on TCP port 3111. Each message is one JSON object on one line.
- A `shot` message has the speed of the ball, the two launch angles, the spin rate and the spin axis.
- A `device` message with the status `ready` tells OpenGolfSim that the launch monitor is ready.
- The OpenGolfSim help pages give these limits: vertical launch angle 0 to 45 degrees, horizontal launch angle and spin axis -45 to 45 degrees.
- Source: https://help.opengolfsim.com/desktop/apis/ (read on 8 December 2026).

The output sends the shot result of the analysis (`analysis.json`). Section 5 gives the tasks that this plan adds to the milestone.

### 4.7 Synthetic shots

A generator makes the two frames of a shot from known shot data: the speed and the launch angles of the ball, the spin, the speed of the club, the position of the ball and the position of the unit.
It writes a session in the shot record format, and a file `truth.json` in each record.
It includes the lens, the flash pattern, the exposure, noise, motion blur, the club head, balls with a pattern, the calibration fixture and a background.

The synthetic sessions are for the tests, for the benchmark, for the camera geometry study and for the training of the detector.

## 5. Milestones

The milestones on GitHub have the names "Vision 1" to "Vision 12". The task identifiers (for example V4-T2) are only in this document and in the issues.

```mermaid
flowchart LR
    V1[Vision 1: design] --> V2[Vision 2: synthetic shots]
    V1 --> V3[Vision 3: calibration]
    V1 --> V9[Vision 9: labelling tool]
    V1 --> O[OpenGolfSim plugin]
    V2 --> V4[Vision 4: ball speed and angles]
    V3 --> V4
    V4 --> V5[Vision 5: live analysis]
    V4 --> V6[Vision 6: club speed]
    V4 --> V7[Vision 7: chips]
    V4 --> V8[Vision 8: spin]
    V5 --> O
    V9 --> V10[Vision 10: VLM labels]
    V9 --> V11[Vision 11: trained detector]
    V5 --> V12[Vision 12: real shots]
```

The column "Labels" gives the labels of the issue. The label `needs-board` shows a task that needs the timing and strobe board.

### Vision 1: design and specs

Write the documents that let several persons do the work at the same time.

Depends on: Nothing.

| Task | Issue | Labels | Result |
| --- | --- | --- | --- |
| V1-T1 | #63 | `vision`, `design` | Vision design document: the steps of the analysis, the interface of each step, the error model |
| V1-T2 | #64 | `vision`, `design` | Coordinate frames and sign conventions, with an example that has numbers |
| V1-T3 | #65 | `vision`, `design`, `capture-app` | Format of `analysis.json`: values, units, uncertainty, flags, versions |
| V1-T4 | #66 | `vision`, `design`, `capture-app` | Format of `annotations.json` and the sources of a label |
| V1-T5 | #67 | `vision`, `design`, `hardware` | Calibration fixture specification: ball positions and heights, tolerances, how the user points it, what the app examines |
| V1-T6 | #68 | `documentation` | Critical path, software overview and README files agree with the vision plan |

Complete when: Two reviewers agree on each document.

### Vision 2: synthetic shots and benchmark

Make images of shots with known shot data, and a tool that compares the analysis with these data.

Depends on: Vision 1. No board is necessary.

| Task | Issue | Labels | Result |
| --- | --- | --- | --- |
| V2-T1 | #69 | `vision` | Camera and scene model: lens, two cameras, ball, flash pattern, exposure, noise |
| V2-T2 | #70 | `vision`, `capture-app` | Session writer: synthetic sessions in the shot record format, with `truth.json` |
| V2-T3 | #71 | `vision` | Club head, marked balls, the calibration fixture and a background in the synthetic images |
| V2-T4 | #72 | `vision` | Shot sets: full swings for each club, chips, different tee positions, a unit that moved, difficult images |
| V2-T5 | #73 | `vision`, `capture-app` | Benchmark runner: does the analysis on sessions, compares with the truth, writes a report. It runs in CI. |
| V2-T6 | #74 | `vision`, `design` | Camera geometry study: accuracy against camera distance and angle. It gives the requirements for the enclosure and the fixture. |

Complete when: A synthetic session opens in the shot browser as a real session does. The benchmark report runs with an empty analysis.

### Vision 3: calibration, aim and level

Get the camera calibration, and get the aim and the level of each session from the calibration fixture.

Depends on: Vision 1. The tasks V3-T1 and V3-T2 can use the cameras that are available. The task V3-T3 needs a 3D printer.

| Task | Issue | Labels | Result |
| --- | --- | --- | --- |
| V3-T1 | #75 | `vision` | Camera calibration tool: printed flat target, capture guide, result for the lenses and for the two cameras together |
| V3-T2 | #76 | `vision`, `capture-app` | Calibration file, its identifier in the session and in each record, and a calibration window in the app |
| V3-T3 | #77 | `hardware` | Calibration fixture: the 3D model and the print files, and a procedure to measure the printed part |
| V3-T4 | #78 | `vision` | Fixture solver: finds the balls of the fixture, gives the aim and the level, and examines the scale and the two cameras |
| V3-T5 | #79 | `vision`, `capture-app` | Session calibration in the app: the instruction at the start of the session, the result on the screen, the values in `session.json` |
| V3-T6 | #80 | `vision` | Movement check: finds a turn or a tilt of the unit from the background of the frames |
| V3-T7 | #81 | `vision`, `capture-app` | Movement warning in the app, the flag in each record after a movement, and the instruction to do the session calibration again |
| V3-T8 | #82 | `vision` | Tests with synthetic sessions: fixture at different positions, incorrect scale, unit moved during the session |

Complete when: On synthetic sessions (first targets): the error of the aim and of the level is less than 0.2 degrees, the check finds a scale error of 1 percent, and the movement check finds a turn of the unit of 0.5 degrees.

### Vision 4: ball speed and launch angles

Calculate the speed and the two launch angles of the ball for full swings, from recorded sessions.

Depends on: Vision 2 and Vision 3.

| Task | Issue | Labels | Result |
| --- | --- | --- | --- |
| V4-T1 | #83 | `vision` | Detector interface, and the first ball detector with a circle fit of less than one pixel |
| V4-T2 | #84 | `vision` | Association: the flash number of each ball image, and its pair in the other camera |
| V4-T3 | #85 | `vision` | Ball position in three dimensions for each flash, and the method with one camera |
| V4-T4 | #86 | `vision` | Speed and launch angles from the positions and the flash times, with an uncertainty |
| V4-T5 | #87 | `vision` | Quality flags and the rules for the confidence of each value |
| V4-T6 | #88 | `vision`, `capture-app` | Replay tool: `flopshot-analyse` does the analysis on a session and writes `analysis.json` |
| V4-T7 | #89 | `vision` | Benchmark result and the error report for full swings |

Complete when: On the synthetic set of full swings (first targets): 95 of 100 shots give shot data, the ball speed is correct in 1 percent, and each launch angle is correct in 0.5 degrees.

### Vision 5: live analysis in the app

Do the analysis in the capture app for each shot, and show the shot data.

Depends on: Vision 4.

| Task | Issue | Labels | Result |
| --- | --- | --- | --- |
| V5-T1 | #90 | `vision`, `capture-app` | Analysis as a record consumer, in its own thread |
| V5-T2 | #91 | `vision`, `capture-app` | Shot data in the main window, with the mark "estimated" or "measured" |
| V5-T3 | #92 | `vision`, `capture-app` | Shot data in the shot browser, the statistics and the data set export |
| V5-T4 | #93 | `vision`, `capture-app` | Time test: shot data less than 2 seconds after the impact, while OpenGolfSim operates |

Complete when: A shot of the simulated controller shows its shot data on the screen in less than 2 seconds.

### OpenGolfSim plugin: shot output (additions)

This milestone exists. The issues #57 to #61 give its first work: the protocol document, the TCP adapter, the test sender and receiver, the output of the capture records, and the settings.
This plan adds these tasks to it.

| Task | Issue | Labels | Result |
| --- | --- | --- | --- |
| O-T1 | #125 | `enhancement`, `capture-app` | Estimated spin from the ball speed, the launch angle and the club label |
| O-T2 | #126 | `enhancement`, `capture-app` | Sign and unit check against the real OpenGolfSim |
| O-T3 | #127 | `enhancement`, `capture-app` | The `device` ready message, sent when the tee watcher shows TEE READY |
| O-T4 | #128 | `enhancement`, `capture-app` | Session test: 50 shots in a row from a synthetic session, with no failure |
| O-T5 | #129 | `enhancement`, `capture-app` | Measured spin in the output when its confidence is good, estimated spin if not |

### Vision 6: club speed from images

Calculate the speed of the club from the images, and compare it with the side radar.

Depends on: Vision 4.

| Task | Issue | Labels | Result |
| --- | --- | --- | --- |
| V6-T1 | #94 | `vision` | Club head detector for the frames before the impact |
| V6-T2 | #95 | `vision` | Speed of the club immediately before the impact, from the images |
| V6-T3 | #96 | `vision` | Speed of the club and of the ball from the side radar, corrected for the direction of the radar |
| V6-T4 | #97 | `vision`, `capture-app` | Comparison report for each shot and each session: images against radar, impact time against microphone |

Complete when: On synthetic shots, the speed of the club is correct in 3 percent (first target). The comparison report runs on a recorded session.

### Vision 7: chips

Get shot data for slow shots, where the images of the ball overlap.

Depends on: Vision 4. This milestone needs a change of the firmware.

| Task | Issue | Labels | Result |
| --- | --- | --- | --- |
| V7-T1 | #98 | `vision`, `design`, `firmware` | Decision: a longer time between flashes for slow shots, different times between flashes, or two frames (#42) |
| V7-T2 | #99 | `firmware`, `vision` | Firmware change for the flash pattern that the decision selects |
| V7-T3 | #100 | `vision` | Fit for ball images that touch or overlap |
| V7-T4 | #101 | `vision` | Benchmark result for chips from 5 m/s to 33 m/s |

Complete when: The synthetic set of chips obeys the targets of Vision 4 down to 5 m/s (first target).

### Vision 8: measured spin with marked balls

Measure the spin rate and the spin axis of a ball that has a known pattern.

Depends on: Vision 4, and the camera geometry study (V2-T6).

| Task | Issue | Labels | Result |
| --- | --- | --- | --- |
| V8-T1 | #102 | `vision`, `design` | Marking pattern of the ball, selected with the geometry study |
| V8-T2 | #103 | `vision` | Orientation of the ball for each flash, from the pattern |
| V8-T3 | #104 | `vision` | Spin rate and spin axis from the rotation between the flashes |
| V8-T4 | #105 | `vision` | Benchmark result for the spin |

Complete when: On synthetic shots (first targets): the spin rate is correct in 10 percent and the spin axis is correct in 3 degrees.

### Vision 9: labelling tool

Let a person mark the ball and the club in the recorded images, to make data for a trained detector.

Depends on: Vision 1. No board is necessary. The work can start with the example session and the synthetic sessions.

| Task | Issue | Labels | Result |
| --- | --- | --- | --- |
| V9-T1 | #106 | `vision`, `capture-app` | Label store: reads and writes `annotations.json`, with the history |
| V9-T2 | #107 | `vision`, `capture-app` | Labelling view in the shot browser: ball circles, club head, image tags. The keyboard is the primary input. |
| V9-T3 | #108 | `vision`, `capture-app` | First labels from the detector. The user confirms or corrects them. |
| V9-T4 | #109 | `vision`, `capture-app` | Review queue: images with no label, with a low confidence, or where two sources do not agree |
| V9-T5 | #110 | `vision`, `capture-app` | Export of the labels in a standard format for detectors, as a part of the data set export |

Complete when: A person can label 100 images in less than 20 minutes (first target). A training script can read the export.

### Vision 10: VLM labelling (optional)

Let a vision language model make labels, and measure how accurate these labels are. This function is optional. It is off by default.

Depends on: Vision 9.

| Task | Issue | Labels | Result |
| --- | --- | --- | --- |
| V10-T1 | #111 | `vision`, `capture-app` | Labeller interface, and the first labeller that uses the Claude API |
| V10-T2 | #112 | `vision`, `capture-app` | Batch run on selected sessions. A clear message tells that the images go out of the computer. |
| V10-T3 | #113 | `vision` | Accuracy report: VLM labels against human labels on the same images |
| V10-T4 | #114 | `vision`, `design` | Decision rule: which types of label the model can supply without a review of each image |

Complete when: The accuracy report exists for a sample of 200 images (first target).

### Vision 11: trained detector

Train a detector with the labels, and use it only if it is better than the first detector.

Depends on: Vision 9, and labelled images of real shots (Vision 12).

| Task | Issue | Labels | Result |
| --- | --- | --- | --- |
| V11-T1 | #115 | `vision` | Training set from synthetic images and labelled real images, with a fixed test part |
| V11-T2 | #116 | `vision` | Model selection and the training script |
| V11-T3 | #117 | `vision`, `capture-app` | Trained detector behind the detector interface. The circle fit stays as the last step. |
| V11-T4 | #118 | `vision`, `design` | Benchmark of the trained detector against the first detector, and the decision on the default |

Complete when: The benchmark shows, with its numbers, which detector is the default.

### Vision 12: real-shot tuning and acceptance

Adjust the analysis with real shots until critical path stage 4 and stage 5 are complete.

Depends on: The board, capture app milestone 5, and Vision 5.

| Task | Issue | Labels | Result |
| --- | --- | --- | --- |
| V12-T1 | #119 | `vision`, `needs-board` | Real camera calibration, and the first session calibration with the printed fixture |
| V12-T2 | #120 | `vision`, `needs-board` | Scale and position check: measured ball positions against the measured dimensions of the printed part |
| V12-T3 | #121 | `vision`, `needs-board` | Detector adjustment on the first 100 real shots |
| V12-T4 | #122 | `vision`, `needs-board` | Radar comparison on real shots, and the time check with the microphone |
| V12-T5 | #123 | `vision`, `needs-board` | Movement check on real images: thresholds for the real background and the real light |
| V12-T6 | #124 | `vision`, `needs-board` | 50 real shots in a row show in OpenGolfSim |

Complete when: The lists "complete when" of critical path stage 4 and stage 5 are satisfied.

## 6. Work that can occur at the same time

| Group | Milestones | Notes |
| --- | --- | --- |
| 0 | Vision 1 | All persons write and review. |
| 1 | Vision 2, Vision 3, Vision 9, OpenGolfSim plugin (#59, #61, and the estimated spin) | A maximum of four parallel tracks. |
| 2 | Vision 4, Vision 10 | |
| 3 | Vision 5, Vision 6, Vision 7, Vision 8, OpenGolfSim plugin (session test, ready message) | A maximum of four parallel tracks. |
| 4 | Vision 11, Vision 12 | These milestones need real shots. |

The groups 0 to 3 do not need the board.

## 7. Risks and items that are open

| Item | Why it is important | Where the plan includes it |
| --- | --- | --- |
| No second source for a real ball that moves | Synthetic shot data proves the calculations. The calibration fixture examines positions and scale on real images, but only for balls that do not move. The side radar examines the speeds only. The launch angles and the spin of a real shot have no second source. A time error does not show. | Each report tells this. The owner can decide later to make a test rig or to borrow a launch monitor. |
| Accuracy of the printed fixture | The checks are only as accurate as the known positions of the balls. A printed part can be some tenths of a millimetre different from its model. | The user measures the printed part and gives the measured dimensions to the app (task V3-T3). |
| The user points the fixture | The target line is the direction of the fixture. An error of the user goes into each horizontal launch angle of the session. | The fixture has a long edge or a sight line (task V1-T5). |
| Level | The fixture gives the plane of the mat. If the mat is not level, the vertical launch angle has an offset. | Tasks V1-T2 and V1-T5. A spirit level on the fixture is an option. |
| Movement check | The check needs objects in the background that do not move. A dark background in infrared light can show too few objects. The check does not find a movement that is smaller than its threshold. | Task V3-T6, then task V12-T5 with real images. |
| Size of the ball image | The example images show a ball of approximately 30 to 40 pixels. This can be too small for the spin. | The camera geometry study (task V2-T6) decides before Vision 8 starts. |
| Position of the cameras | The enclosure is not designed. The accuracy depends on the distance and the angle between the cameras. | The camera geometry study (task V2-T6) gives the requirements. |
| Flash pattern for chips | With 1500 microseconds between the flashes, the ball images overlap below approximately 33 m/s. | Vision 7 includes a change of the firmware. |
| Vertical launch angle above 45 degrees | The OpenGolfSim help pages give 0 to 45 degrees. A shot can be higher. | Task O-T2. |
| Spin of 0 RPM | The OpenGolfSim output sends a spin of 0 RPM at this time. The critical path tells to send an estimated spin. | Task O-T1. |
| The tee watcher is not merged | The analysis uses the ball position of the tee watcher. The ready message and the fixture rule use the ball gate. | Merge the pull requests #55 and #56 before Vision 4 starts. |
| Training hardware | The computer of the app has an AMD graphics card. Most training tools use NVIDIA cards. | Task V11-T2. |
