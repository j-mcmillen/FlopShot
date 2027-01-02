# FlopShot triage report

## 1. About this document

This document tells what the command `flopshot-triage` writes and which rules it uses. The text obeys the writing rules of ASD-STE100, Simplified Technical English. An STE checker tool did not examine the text.

Issue #420 is the record of this specification. The code is the package `flopshot.triage`. The module `records` has the rules of sections 4 and 5, the module `conditions` has the rules of section 6, and the module `sources` opens the images and removes the paths from the texts. A change of a rule changes the code, its module text and this document together.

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
2. **Causes over the session.** The causes that are most frequently in the first failed step are first. A cause that is only in a later step is possibly an effect: for example, the output refuses each record with a bad-capture report.
3. **Conditions of stages 3, 4 and 5** (section 6).
4. **Records**, in the sequence of their numbers: the state of the 8 steps, the causes, the small images, the times, the shot data, the analysis. A record in which each step passes is folded, but not if one of its image files is missing or cannot be used, or if its radar file is missing.

With more than one session, the page starts with a table of the sessions and the conditions for the set. The table names the most frequent first failed step. If two steps or more have the same largest count, it names each of them.

The page has folder names, but no path of a folder. In each text of a file and of an error, only the file name of a full path stays. A full path that ends with a folder becomes "(path)": its last name can be the name of a user. A path that is not full ("a/b.png") stays.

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
| Frames | The controller record is lost. A failed capture check `frame_a`, `frame_b`, `flash_count` or `radar_data`. | An image file is not in the record folder now, or it is not an 8-bit grey image (for example a damaged file). The record names `radar.npy` (or a missed-shot record names `detector.npy`), but the file is not in the record folder now (`radar_file`, `detector_file`): the notes of the session also tell it. | A missed-shot record. The record does not have one of these checks, and no other cause is a fail. |
| Exposure | A failed check `flashes_in_exposure`. The images of a camera without a usable ball are dark (nothing is lit: no bright region) or white (nothing is brighter than the background). | The flags `saturated` and `flash_not_exposed`. | The controller record is lost, or the record does not have the check `flashes_in_exposure`, or the controller did not know the exposures (the flag is `null` with `camera_sync` `delay`, [controller link](controller-link.md), section 13.3), and no image is dark or white. |
| Ball found | A bad-capture report. A camera does not show the ball. The flag `ball_not_found`. | A failed check `ball_seen` of a camera that gave ball positions to the result. The flag `club_overlap`. | A camera gave no frame. A false trigger. |
| Association | The flash numbers are not certain and the values depend on them. Only one camera gave the ball positions, but the two cameras show the ball. | Only the club speed comes from one camera. | No analysis result. No ball that moves. A camera without the ball. The controller record is lost. |
| Fit | The analysis stopped with an error. The result is "failed". A flag of section 5. The ball speed or the vertical launch angle is not measured, and no flag of another step explains it. | A flag that limits only the club speed or the spin. | No analysis result. No ball image that the fit can use. |
| Calibration | No camera calibration or no session calibration applies. A flag of section 5. | The movement of the unit or the level of the mat is not known. | No analysis result. The analysis stopped with an error. |
| Output | The rule of the OpenGolfSim output refuses the values or the record. The record is a practice swing (the ball did not move). | - | No analysis result. |

More rules:

- **A camera shows the ball** if it gave ball positions to the result. Else fewer than 2 ball images of the analysis are a fail, also if the check `ball_seen` passes: that check counts bright round objects, and a shoe can be one. Without counts of the analysis, the check decides.
- **Dark and white images** are examined only for a camera for which one of these is true: its check `ball_seen` failed and it gave no ball positions; the analysis did not find its ball; the association failed for it. If the association failed because the flash numbers are not certain, the two cameras are examined. A saturated ball is only a warning: it does not limit the ball speed or the launch angles ([vision design](vision-design.md), section 10.1).
- **Limit of a dark image.** With nothing lit in the image, the tool cannot tell an empty view from a view without light. The first failed step is then "exposure", and the text gives the possible causes: no light reached the view of this camera, its lens is covered, or it does not look at the region that the strobe lights. If the other camera shows the ball of the same shot, the text tells it: the strobe gave light, thus the cause is at this camera. An image with light and without a ball (the mat is visible) gives "ball found".
- **Too few ball positions.** A fit with fewer than 3 ball positions gives a large uncertainty. If the ball speed or the vertical launch angle is not measured for this reason only, the flag `few_ball_images` is a fail and the first cause of the step "fit". The general cause (the uncertainty is possibly above the limit) comes after it.
- **No camera calibration as a possible cause.** If the analysis had no camera calibration, and it found the cause of a first failed step "ball found", "association" or "fit", the text of that step and a warning tell that this is a possible cause: there are then no ball values (since analysis 0.19.0; before, the analysis used the default lens). The sequence of the steps does not change. If the result tells that there is no ball path because of the missing calibration (`ball_path.reason` = `no_calibration`), the step "fit" is not known, and the first failed step is "calibration".
- **A number that is not possible** (not finite, or a whole number above 2^53) is not known. It does not stop the report.
- **A false trigger** has no shot: the steps from "ball found" are not known.
- **The fit passes** also if the values are only estimated because of a flag of another step. That step then has the fail. The horizontal launch angle is not necessary: the result `ok` of the analysis does not need it.
- **The output** uses the default options of the live output ([OpenGolfSim output](opengolfsim-output.md)), but it accepts a result of the replay tool also. The app can have different options. The output can accept the values and refuse the record: after a bad-capture report, without a controller record, or for a practice swing. A manual trigger is not a cause here.
- **A failed capture check alone is not a cause of the step "output"**: the live output sends such a shot when the values are good ([OpenGolfSim output](opengolfsim-output.md), section 4). The check stays a cause or a warning of its own step. For example, a shot with a lost radar record and a good result has "frames" as its first failed step, and its step "output" passes.
- **A practice swing** has the cause `output:practice_swing`. The rule is that of the live output: the checks `ball_seen_a` and `ball_seen_b` both did not pass, and the flag `one_camera`, `few_ball_images` or `ball_images_disagree` applies to the ball. The step "output" can be the only failed step, because the analysis can take parts of the club for ball images. A record that the output refuses for another reason does not get this cause.

## 5. The quality flags

[The vision design](vision-design.md), section 10.1, gives the best status of a value for each flag. A flag is a fail if it does not let the ball speed or a launch angle be "measured". A flag that only decreases a confidence, or that limits only the club speed or the spin, is a warning.

| Flag | Step | Fail or warning |
| --- | --- | --- |
| `ball_not_found` | Ball found | Fail. Warning if the controller record is lost: then no flash number is known, and the flag does not tell that no camera shows the ball. |
| `saturated` | Exposure | Warning |
| `flash_not_exposed` | Exposure | Warning (a flash between two frames of a stream) |
| `ball_left_picture` | Ball found | Warning (the cause of few ball images) |
| `club_overlap` | Ball found | Warning |
| `few_ball_images` | Association | Fail if the flash numbers are not certain and limit the values (only a result before analysis 0.19.0 tells this), else warning. Fail of the step "fit" if the fit has fewer than 3 positions and this is the reason why a value is not measured (section 4.2). |
| `one_camera` | Association | Fail for the ball. Warning if it is only for the club speed, if there is no camera calibration (the analysis then always uses one camera), or if a camera does not show the ball (an earlier step has the cause). |
| `fit_rejected` | Fit | Fail |
| `path_misses_rest` (only a result before analysis 0.19.0) | Fit | Fail (the path of the ball images is not the launch, for example after a bounce on the mat) |
| `ball_bounced` | Fit | Fail (the values are those of the flight after a bounce on the mat, not those of the launch) |
| `ball_images_disagree` | Fit | Fail |
| `radius_contradiction` (only a result before analysis 0.19.0) | Fit | Fail |
| `launch_outside_window` (only a result before analysis 0.19.0) | Fit | Fail |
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
- **An attempt**: a shot record with the trigger "radar" or "mic" and no false-trigger report, or a missed-shot record (the rule of the counts of the app, `flopshot.core.counts`). A shot record that cannot be read, or that does not tell its trigger (a lost controller record), is possibly an attempt: it is not known, and it prevents a certain pass across it. This is for the lines 3.1, 3.2, 4.1 and 5.2. The text gives the number of these records.
- **A complete set**: an attempt with the trigger "radar", the verdict "pass" and the known times of the club detection, the impact (microphone) and the flashes, as line 3.2 tells. The count of the app (`flopshot.core.counts`) does not examine the times, thus it can be larger.
- **The impact (microphone)**: the microphone time minus the sound delay. The distance to the microphone is that of the session calibration that applies to the record, by the rule of the analysis (vision design, section 6.4). The option `--mic-distance-m` replaces it. Without the two, it is the default of 1.0 m, and the page tells that this is not a measured distance (issue #498). The capture check of a record keeps the distance of the recording. If this is not the distance of the page (for example a record of an older app, which always used 1.0 m, in a session with a session calibration), the session has a note with the number of these records, and the times of the record show the value of the check. The tool finds this from the stored value of the check, not from its text. Line 3.3 uses the distance of the page, or the stored value if the page has only the default distance.
- **A recorded shot**: an attempt with a shot record and without a bad-capture report.
- **"N of 100"**: any 100 consecutive shots of the session can satisfy the line. With fewer than 100, the state is "fail" only if there are already more bad shots than the line permits.
- **"Each"**: one bad record is a fail. A pass needs all the records to be good, and it can come from a few records: the text then tells that the target is 100 shots.
- **A set of sessions**: if it has a real session, the synthetic sessions do not count. The lines 3.1, 3.2, 3.7, 5.1 and 5.2 use the best session: a session with a pass, else a session that is not known, else a session with a fail, and of these the largest count. Thus these lines fail only if they fail in each session. The other lines use the records of all the sessions; one bad record of one session is then a fail of an "each" line. The line 4.1 is not known, not a fail, if one session alone can still satisfy it.

### 6.2 The lines

The report has the full text of each line. A number is the stage and the place of the line in the list of that stage.

| Line | Rule | "Not known" means |
| --- | --- | --- |
| 3.1 Ball images, 100 of 100 | The evidence of the step "ball found". With an analysis result: good if that step passes, bad if it fails or if a camera gave no frame. Without one, or if the analysis stopped with an error: good if the checks `frame_a`, `frame_b`, `ball_seen_a` and `ball_seen_b` pass, else bad. A missed shot and a bad-capture report are always bad. | Fewer than 100 attempts without a bad one, a record that is possibly an attempt, or a record without capture checks. |
| 3.2 Complete sets, 95 of 100 | Good: a complete set. If 100 shots satisfy 3.1, only such rows count. The text also gives the count of the app for the same attempts: it does not examine the times. | Fewer than 100 attempts, with 5 bad ones or fewer, or records that are possibly attempts. |
| 3.3 Detection before the impact | The time from the club detection to the impact is more than 0 in each complete set. A record with the verdict "pass" and without one of the times is not a complete set: the text gives the number of these records. | No complete set. |
| 3.4 Club 2 times | The detector found 2 club images or more in each camera of each complete set. The count does not tell if an image is before the impact. | No complete set, or no analysis result with the counts. |
| 3.5 Ball 2 times | The detector found 2 ball images or more after the impact in each camera. The ball at rest does not count. | As 3.4, or 2 images of which one is possibly the ball at rest. |
| 3.6 Blur less than 2 pixels | None. | Always: no file has the blur. The software calculates only a prediction. A person examines the images. |
| 3.7 No false trigger in 30 minutes | The time in which the controller was ready, with the ball gate not closed, is added. Pass: 30 minutes or more of it without a false trigger, at any place of the session. Fail: 30 minutes or more in total, but no 30 minutes without a false trigger. The value gives the longest time without one, and the number of the false triggers. The 5 seconds before the time of a false-trigger record do not count: the trigger was in them. If the app stopped and started again, the ready time ends at the last event before the start. | Less than 30 minutes in total, a record without a known report or time, or no `state` events in the session (also each synthetic session). The files do not tell if the room had normal sounds. |
| 3.8 200 saved shots | The number of recorded shots that have the frames of the two cameras. Fewer is a fail: the tool sees only the sessions that it gets. | Only if the records that cannot be read, or whose trigger is not known, could complete the number. |
| 4.1 Shot data for 95 of 100 | Good: the ball speed and the two launch angles are measured, and the club speed has a value. | Fewer than 100 recorded shots with 5 bad ones or fewer, records without an analysis result, or records that are possibly attempts. |
| 4.2 The times agree | For each recorded shot with a ball speed: the detection is before the impact, and the analysis examined `mic_disagrees` and did not set it (nor `launch_outside_window`, which only a result before analysis 0.19.0 can have). **Limit:** by default the analysis does not use the microphone as evidence (the setting `mic_hint` is off, vision design, section 8.4). The flag `mic_disagrees` then cannot occur, and this line does not compare the images with the microphone: it can pass with a large microphone difference (issue #498). Read the largest microphone difference in the text of the line. | No such shot, or a time is missing. |
| 4.3 Club speed, radar | The difference between the images and the side radar is 10 percent or less. Only the shots with the two values count. | No shot has the two values. The simulated radar gives no speed. |
| 4.4 Ball speed, radar | As 4.3, for the ball speed. | As 4.3. |
| 4.5 Launch angles | None. | Always: there is no second source. A person examines the scale check and the flight in the simulator software. |
| 4.6 Less than 2 seconds | The time of the live analysis. This is only a part of the time from the shot to the shot data. | No live result with shot data. A newer result of the replay tool hides the live result. |
| 5.1 A shot shows in OpenGolfSim | None. The value gives the number of live results that the output accepts. A result of a practice swing does not count. | Always: the tool does not read the send events of `events.jsonl`. |
| 5.2 50 shots in a row | Fail if no 50 attempts in a row are possible without a shot that certainly did not show: a missed shot, or a live analysis that failed. The value gives the longest row that the output accepts. | Each other condition: the tool does not read the send events of `events.jsonl`. |

## 7. The small images

- Each shot record gets a small image of each frame that arrived. A camera with a stream window ([shot record format](shot-record-format.md), section 5.7) gets only the images of the frames with a flash. If the exposures of the window are not known (`shutter.source` is `"none"`), it gets the images of all the frames. The option `--failed-images-only` limits them to the records in which not all the steps pass.
- The analysis result does not keep the circles that the detector found. Thus the tool starts the detector again for each image.
- **The circles can be different from the analysis.** The new run has no calibration: it uses the default lens ([vision design](vision-design.md), section 11.4), which gives other limits for the radius of the ball. The number of ball images below an image and the number "in the analysis" are then not equal. The difference is large for a synthetic session with a different lens or a different arrangement of the cameras. The states of the steps use only the numbers of the analysis. The page tells this in three places that a print also shows: the text below each image ("A new detector run found ..."), a note at the start of the records, and the legend of the marks.
- A circle is a ball image. A circle with a cross is the ball at rest of the analysis result. A square is a club head image.
- If a frame did not arrive, there is no image. If its file cannot be read or is not an image, the page shows "No image" and the reason, and the record has a warning at the step "frames".

## 8. Limits

- The tool only reads. It writes nothing into a session folder, also no lock file. It refuses an output file in a session folder. It replaces an earlier output file only if that is a regular file, not a folder or a device.
- The report is complete also if the summary cannot be written to the standard output. The exit status is then 0, and the error output tells it.
- The tool never reads `truth.json`, also not if `shot.json` gives this name for a frame. Thus it does not know if a value is correct. The benchmark compares values with the truth.
- The tool starts no analysis. Without an analysis result, the steps from "association" are not known.
- The tool does not read the records of the sends to OpenGolfSim (the events `opengolfsim_send` of `events.jsonl`, [shot record format](shot-record-format.md), section 6.2). No file tells what OpenGolfSim showed. Thus the lines 5.1 and 5.2 never pass.
- No file has the blur of the ball. Thus the line 3.6 is never known.
- The false triggers and the bad captures come from the reports of the user and of the tee watcher. The tool does not find them itself.
- If two records of a session have the same number, only the first one gets images.
