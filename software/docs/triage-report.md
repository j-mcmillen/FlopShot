# FlopShot triage report

## 1. About this document

This document tells what the command `flopshot-triage` writes and which rules it uses. The text obeys the writing rules of ASD-STE100, Simplified Technical English. An STE checker tool did not examine the text.

Issue #420 is the record of this specification. The code is the package `flopshot.triage`. The module `records` has the rules of sections 4 and 5, and the module `conditions` has the rules of section 6. A change of a rule changes the code, its module text and this document together.

## 2. Purpose

After a session at the bench, the builder must know which records failed, and where. The report answers these questions:

- At which step did each record fail first, and what is the cause?
- Which cause occurs most frequently in the session?
- Which "complete when" lines of stages 3, 4 and 5 of [the critical path](../../docs/critical-path.md) does the data satisfy?

A synthetic session gives the same report. It examines the software, not the hardware: the report marks it as synthetic.

## 3. The command and the report

    uv run flopshot-triage <session folder>... --output <file>

[The README of the capture app](../host/README.md), section "Triage report (flopshot-triage)", gives all the options and the exit status.

The result is one HTML file. It has no script and no link to another file: the small images are in it. The parts of the page for each session:

1. **Where the records fail.** The number of records for each first failed step, with links to the records.
2. **Causes over the session.** The causes that are most frequently in the first failed step are first. A cause that is only in a later step is possibly an effect: for example, the output refuses each record that failed a capture check.
3. **Conditions of stages 3, 4 and 5** (section 6).
4. **Records**, in the sequence of their numbers: the state of the 8 steps, the causes, the small images, the times, the shot data, the analysis. A record in which each step passes is folded.

With more than one session, the page starts with a table of the sessions and the conditions for the set.

The page has folder names, but no path of a folder.

## 4. The steps of a record

### 4.1 The states

Each record has 8 steps, in this sequence: trigger, frames, exposure, ball found, association, fit, calibration, output. This is the sequence of issue #420. The owner can change it. The calibration comes after the fit; thus a record without a calibration has "calibration" as its first failed step only if the fit gave values.

| State | Meaning |
| --- | --- |
| pass | The data exists and is good. A warning can stay. |
| fail | The step has a cause that makes it fail. |
| not known | The data to examine the step does not exist. This is not a pass. |

The first failed step is the first step with the state "fail". The steps are independent: a step after a failed step keeps its own state if its data exists. "All steps pass" needs 8 times "pass".

The analysis result is the best result file of the record ([shot record format](shot-record-format.md), section 12.2).

### 4.2 The rule of each step

| Step | Fail | Warning | Not known |
| --- | --- | --- | --- |
| Trigger | A missed-shot record. A false-trigger report. | The microphone started the shot (the second trigger). The microphone heard no impact. The detection was not before the impact. | A manual trigger. No trigger source in the record. |
| Frames | The controller record is lost. A failed capture check `frame_a`, `frame_b`, `flash_count` or `radar_data`. | An image file is not in the record folder now. | A missed-shot record. |
| Exposure | A failed check `flashes_in_exposure`. The images of a camera are dark (no bright region) or white (nothing is brighter than the background). | The flag `saturated`. | The controller record is lost. |
| Ball found | A bad-capture report. A camera does not show the ball. The flag `ball_not_found`. | A failed check `ball_seen` of a camera that gave ball positions to the result. The flag `club_overlap`. | A camera gave no frame. A false trigger. |
| Association | The flash numbers are not certain and the values depend on them. Only one camera gave the ball positions, but the two cameras show the ball. | Only the club speed comes from one camera. | No analysis result. No ball that moves. A camera without the ball. The controller record is lost. |
| Fit | The analysis stopped with an error. The result is "failed". A flag of section 5. The ball speed or the vertical launch angle is not measured, and no flag explains it. | A flag that limits only the club speed or the spin. | No analysis result. No ball image that the fit can use. |
| Calibration | No camera calibration or no session calibration applies. A flag of section 5. | The movement of the unit or the level of the mat is not known. | No analysis result. The analysis stopped with an error. |
| Output | The rule of the OpenGolfSim output refuses the values or the record. | - | No analysis result. |

More rules:

- **A camera shows the ball** if it gave ball positions to the result. Else fewer than 2 ball images of the analysis are a fail, also if the check `ball_seen` passes: that check counts bright round objects, and a shoe can be one. Without counts of the analysis, the check decides.
- **Dark and white images** are examined only for a camera whose check `ball_seen` failed and which gave no ball positions.
- **A false trigger** has no shot: the steps from "ball found" are not known.
- **The fit passes** also if the values are only estimated because of a flag of another step. That step then has the fail. The horizontal launch angle is not necessary: the result `ok` of the analysis does not need it.
- **The output** uses the default options of the live output ([OpenGolfSim output](opengolfsim-output.md)), but it accepts a result of the replay tool also. The app can have different options. The output can accept the values and refuse the record, for example after a failed capture check. A manual trigger is not a cause here.

## 5. The quality flags

[The vision design](vision-design.md), section 10.1, gives the best status of a value for each flag. A flag is a fail if it does not let the ball speed or a launch angle be "measured". A flag that only decreases a confidence, or that limits only the club speed or the spin, is a warning.

| Flag | Step | Fail or warning |
| --- | --- | --- |
| `ball_not_found` | Ball found | Fail. Warning if the controller record is lost: then no flash number is known, and the flag does not tell that no camera shows the ball. |
| `saturated` | Exposure | Warning |
| `club_overlap` | Ball found | Warning |
| `few_ball_images` | Association | Fail if the flash numbers are not certain and limit the values, else warning |
| `one_camera` | Association | Fail for the ball. Warning if it is only for the club speed, if there is no camera calibration (the analysis then always uses one camera), or if a camera does not show the ball (an earlier step has the cause). |
| `fit_rejected` | Fit | Fail |
| `radius_contradiction` | Fit | Fail |
| `launch_outside_window` | Fit | Fail |
| `mic_disagrees` | Fit | Fail |
| `radar_disagrees` | Fit | Fail for the ball speed, warning for the club speed |
| `club_not_found` | Fit | Warning |
| `spin_few_flashes` | Fit | Warning |
| `no_camera_calibration` | Calibration | Fail |
| `no_session_calibration` | Calibration | Fail |
| `unit_moved` | Calibration | Fail |
| `calibration_scale_warning` | Calibration | Fail |
| `calibration_scale_not_known` | Calibration | Fail for the ball speed. Warning if it is only for the club speed, or if the ball positions come from one camera. |
| `movement_not_known` | Calibration | Warning |
| `level_not_confirmed` | Calibration | Warning |
| A flag that the tool does not know | Fit | Warning |

## 6. The conditions of stages 3, 4 and 5

### 6.1 General rules

- **Fail** needs data that shows it. If the data does not exist, the state is **not known**, and the text tells which data is missing.
- **An attempt**: a shot record with the trigger "radar" or "mic" and no false-trigger report, or a missed-shot record (the rule of the counts of the app, `flopshot.core.counts`). A shot record that cannot be read is possibly an attempt: it is not known, and it ends a row.
- **A complete set**: an attempt with the trigger "radar" and the verdict "pass".
- **A recorded shot**: an attempt with a shot record and without a bad-capture report.
- **"N of 100"**: any 100 consecutive shots of the session can satisfy the line. With fewer than 100, the state is "fail" only if there are already more bad shots than the line permits.
- **"Each"**: one bad record is a fail. A pass needs all the records to be good, and it can come from a few records: the text then tells that the target is 100 shots.
- **A set of sessions**: if it has a real session, the synthetic sessions do not count. The lines 3.1, 3.2, 3.7, 5.1 and 5.2 use the best session. The other lines use the records of all the sessions.

### 6.2 The lines

The report has the full text of each line. A number is the stage and the place of the line in the list of that stage.

| Line | Rule | "Not known" means |
| --- | --- | --- |
| 3.1 Ball images, 100 of 100 | Good: the checks `frame_a`, `frame_b`, `ball_seen_a` and `ball_seen_b` pass, and there is no bad-capture report. Bad: each other attempt, also a missed shot. | Fewer than 100 attempts without a bad one, or a record that cannot be read. |
| 3.2 Complete sets, 95 of 100 | Good: a complete set. If 100 shots satisfy 3.1, only such rows count. The verdict does not examine the impact time: the text gives the number of the sets without it. | Fewer than 100 attempts, with 5 bad ones or fewer. |
| 3.3 Detection before the impact | The time from the club detection to the impact is more than 0 in each complete set. | No complete set, or a set without a microphone time. |
| 3.4 Club 2 times | The detector found 2 club images or more in each camera of each complete set. The count does not tell if an image is before the impact. | No complete set, or no analysis result with the counts. |
| 3.5 Ball 2 times | The detector found 2 ball images or more after the impact in each camera. The ball at rest does not count. | As 3.4, or 2 images of which one is possibly the ball at rest. |
| 3.6 Blur less than 2 pixels | None. | Always: no file has the blur. The software calculates only a prediction. A person examines the images. |
| 3.7 No false trigger in 30 minutes | The time in which the controller was ready, with the ball gate not closed, is 30 minutes or more in total, and no record of that time has a false-trigger report. A false trigger in that time is a fail. | Less than 30 minutes, or no `state` events in the session (also each synthetic session). The files do not tell if the room had normal sounds. |
| 3.8 200 saved shots | The number of recorded shots. Fewer is a fail: the tool sees only the sessions that it gets. | Only if the records that cannot be read could complete the number. |
| 4.1 Shot data for 95 of 100 | Good: the ball speed and the two launch angles are measured, and the club speed has a value. | Fewer than 100 recorded shots with 5 bad ones or fewer, or records without an analysis result. |
| 4.2 The times agree | For each recorded shot with a ball speed: the detection is before the impact, and the analysis examined `mic_disagrees` and `launch_outside_window` and did not set them. | No such shot, or a time is missing. |
| 4.3 Club speed, radar | The difference between the images and the side radar is 10 percent or less. Only the shots with the two values count. | No shot has the two values. The simulated radar gives no speed. |
| 4.4 Ball speed, radar | As 4.3, for the ball speed. | As 4.3. |
| 4.5 Launch angles | None. | Always: there is no second source. A person examines the scale check and the flight in the simulator software. |
| 4.6 Less than 2 seconds | The time of the live analysis. This is only a part of the time from the shot to the shot data. | No live result with shot data. A newer result of the replay tool hides the live result. |
| 5.1 A shot shows in OpenGolfSim | None. The value gives the number of live results that the output accepts. | Always: no file tells what was sent (issue #425). |
| 5.2 50 shots in a row | Fail if no 50 attempts in a row are possible without a shot that certainly did not show: a missed shot, or a live analysis that failed. The value gives the longest row that the output accepts. | Each other condition: no file tells what was sent (issue #425). |

## 7. The small images

- Each shot record gets a small image of each frame that arrived. The option `--failed-images-only` limits them to the records in which not all the steps pass.
- The analysis result does not keep the circles that the detector found. Thus the tool starts the detector again for each image.
- **The circles can be different from the analysis.** The new run has no calibration: it uses the default lens ([vision design](vision-design.md), section 11.4), which gives other limits for the radius of the ball. The number of ball images below an image and the number "in the analysis" are then not equal. The difference is large for a synthetic session with a different lens or a different arrangement of the cameras. The states of the steps use only the numbers of the analysis.
- A circle is a ball image. A circle with a cross is the ball at rest of the analysis result. A square is a club head image.
- If a frame did not arrive, there is no image. If its file cannot be read, the page shows "No image" and the reason.

## 8. Limits

- The tool only reads. It writes nothing into a session folder, also no lock file. It refuses an output file in a session folder.
- The tool never reads `truth.json`: it does not know if a value is correct. The benchmark compares values with the truth.
- The tool starts no analysis. Without an analysis result, the steps from "association" are not known.
- No file tells what was sent to OpenGolfSim (issue #425). Thus the lines 5.1 and 5.2 never pass.
- No file has the blur of the ball. Thus the line 3.6 is never known.
- The false triggers and the bad captures come from the reports of the user and of the tee watcher. The tool does not find them itself.
- If two records of a session have the same number, only the first one gets images.
