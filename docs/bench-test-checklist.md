# Bench test checklist

This page collects the measurements and the checks that need the real hardware and a person at the bench. Each item names its issue. The issue stays the record of the work: write each result in the issue, then set the mark in this page.

The items are in groups. One group is one session at the bench: do the items of one group together, because they use the same setup.

The owner started this page on 28 December 2026.

## How to use this page

1. Select one group. Read "Before the session" of that group.
2. Do the items. For each item, write the result (the numbers, the firmware version, the date) as a comment in its issue.
3. Change `[ ]` to `[x]` in this page and add the date. If a result makes a new item, add it to the correct group with its issue.
4. Obey [the safety rules](safety.md) in each session. An item of this page does not change a safety rule.

A new item goes into this page when an issue or a pull request tells that a value or a decision waits for a measurement at the bench.

## State of the bench on 28 December 2026

- Timing and strobe board revision N, with firmware 0.13.0 (protocol 9) on the controller.
- Two cameras in stream mode, a radar and the microphone on the board.
- No camera calibration and no session calibration: there is no calibration board at this time.
- Pull requests 517, 519, 520 and 521 are not merged. Group 1 needs pull request 517.

## Group 1: shots through the capture app in stream mode

**Before the session:** pull request 517 (issue #512) is merged and the app runs from the current `main`. Use the app, not a test script, so that the records have the format of the app.

| Done | Item | What it decides | Issue |
| --- | --- | --- | --- |
| [ ] | Record 10 or more real hits with the app in stream mode. Keep the session folder. | The first real records in the new format. They are the test data for the next three items and for group 6. | #512, #37 |
| [ ] | Read the delay from the flash to the frame in these records (the field `frame_delay_source` and the times of the frames). | The values of `STREAM_DELAY_MAX_MS` and `STREAM_DELAY_FIRST_MS`. The values of today come from a script, not from the app. | #512, #502 |
| [ ] | Look at the frames with the forced exposure of -6. | If the rule "stream mode forces the exposure -6" stays (decision of the owner on 28 December 2026: it stays until this check). | #512 |
| [ ] | Count the flashes that no camera exposed (the flag `flash_not_exposed`). | If a missing flash stays a warning, or gets a status limit (decision of the owner on 28 December 2026: a warning until there is more data). | #515 |
| [ ] | Do the analysis of the records again and compare with the table of issue #523. | The progress of the analysis on real hits. | #523 |

## Group 2: radar trigger and timing

**Before the session:** firmware 0.13.0 or later. A ball, a club and space for a real swing. A tape measure.

| Done | Item | What it decides | Issue |
| --- | --- | --- | --- |
| [ ] | Measure the distance from the radar to the ball with the tape measure. | The geometry that the radar step of the analysis needs. Without it the radar speed has no check. | #516, #122 |
| [ ] | Real swings with the setting `club_auto` 1: fast, normal and slow swings, 5 or more of each. Record the radar dump and the flash times. | If the firmware starts the club flashes at the correct time and changes to the ball pattern at the impact. | #286, #504 |
| [ ] | From the same swings: the time from the radar trigger to the impact, against the radar speed. | The refit of the timing rule (the values a = 7 and b = 676 and the speed factor 1.7 come from few hits). | #286, #504 |
| [ ] | From the same swings: the error of the predicted impact time. | The value of the setting `impact_margin_us`. | #286 |
| [ ] | Do a radar dump while the cameras stream, 10 times. | If the fault "a radar dump stopped before its end" occurs again. | #505 |
| [ ] | Compare the club speed of the radar with the club speed of the pictures for the same swings. | If the radar step of the analysis can accept a speed for real hits. | #516, #122 |

## Group 3: microphone

**Before the session:** the microphone is connected (the jumper wire of revision N is in its place). The room is quiet.

| Done | Item | What it decides | Issue |
| --- | --- | --- | --- |
| [ ] | Hits with the microphone: the time from the impact to the sound edge, for 10 or more hits. | The default of `mic_wait_ms`. With the defaults of today the fallback to the predicted ball flashes does not operate (50 ms against 62 ms). | #504 |
| [ ] | Hits with the microphone disconnected or covered. | That a shot with no sound falls back to the predicted ball flashes (requirement of the owner). | #504 |
| [ ] | Flashes with no hit, while the microphone and the radar record. | If a flash disturbs the microphone or the radar. This decides `mic_blank`. | #221 |
| [ ] | Measure the distance from the microphone to the ball. | The default microphone distance (the old value 1.0 m is still in three places). | #498 |

## Group 4: flash pattern for slow shots

**Before the session:** group 1 is done. A wedge and room for chips.

| Done | Item | What it decides | Issue |
| --- | --- | --- | --- |
| [ ] | Slow hits (chips) with the ball flashes further apart than 1.75 ms. Try 2 or 3 values. | If the ball images stop to overlap, and which spacing the firmware uses for which radar speed. | #286, #98, #99 |
| [ ] | The same hits with the spacing of today. | The comparison set for the fit of ball images that overlap. | #100, #523 |
| [ ] | The cameras: count the wrong directions of a shutter edge in the records of this session. | If the fault of the shutter edge occurs with the firmware of today. | #503 |

## Group 5: calibration

**Before the session:** a calibration board and the printed fixture are available. The cameras do not move after this session.

| Done | Item | What it decides | Issue |
| --- | --- | --- | --- |
| [ ] | Focus step of the calibration window with the real board (tee watch on, strobe armed). Turn one lens a little to the two sides. | If the light of the watch flashes is sufficient, if the board is found, and if the number follows the focus. | #528 |
| [ ] | Camera calibration with the strobe in the calibration window, with the real board and `board.json`. Write down the count of the good poses, the poses that were not used with their reason, the error of each camera and the distance of the cameras. Keep the folder `board-pictures`. | The first real calibration. All speeds and angles in metres need it. If the flashes make the board too bright at 0.35 m or too dark at 0.8 m, if a person can hold the board sufficiently still, and if the display is readable from the unit. | #528, #119, #476 |
| [ ] | In the same calibration: push Esc in the middle, look at the lamp IR ON, arm again and continue. | If the pause keeps the pictures. | #528 |
| [ ] | Session calibration with the fixture, with the sequence that the app gives. | If the app sequence and the documents agree. | #119, #79, #474 |
| [ ] | The same session calibration, app in stream mode (the default), firmware 0.13.0. Write down the numbers of good pictures, the levels in `calibration.json` and the largest pixel of the pictures. `camera_sync` must be `delay` during the session, and it must have its old value after the session. | If the brightest stream frame of each flash sequence is a good picture of the real fixture: not too dark, not too bright, and the solver finds the 4 balls. | #527 |
| [ ] | After it: Esc, leave the fixture on the mat, arm, and wait 30 s. Then Esc, remove the fixture, and arm again. Do this with the finder of issue #530. | If the state "session calibration" stays while the fixture is on the mat, and ends by itself in some seconds after the removal. | #527, #530 |
| [ ] | The same session, no change of the camera mode: put a ball on the tee, wait for "TEE READY", and hit it. Read the lamp, the messages and the record. | If the tee watcher finds the ball in the dim light of one watch flash of 40 µs (the limits of the detector are first values), if there is no wrong message "Watch flash not seen", and if the shot has its flashes with `camera_sync` `delay`. | #527 |
| [ ] | The same session: turn the unit by approximately 1 degree with the strobe not armed, then arm. | If the movement check finds the movement in stream mode, and gives no wrong alarm before it. | #527 |
| [ ] | Scale and position check with the fixture. | The error of a known distance. | #120 |
| [ ] | Calibration frames: look at the noise of the calibration pictures. | The calibration code has the same noise fault as the detector had (found in pull request 521). | #119 |

## Group 6: accuracy with real shots

**Before the session:** groups 1 and 5 are done, and the analysis gives a result for a real hit (issue #523).

| Done | Item | What it decides | Issue |
| --- | --- | --- | --- |
| [ ] | 20 or more real hits with a calibration. Read the ball images by eye for a part of them. | The limits of the detector on real frames, and the floor of the centre uncertainty. | #121, #251, #318 |
| [ ] | The same hits: the time of the live analysis for each shot. | If a shot is done in approximately 2 s. | #418, #93 |
| [ ] | Hits with a reference launch monitor behind the ball. | The error of the ball speed and the angles. | #143, #89 |
| [ ] | 50 real shots in a row to OpenGolfSim. | The full chain with no stop. | #124 |

## Done

Move a group here when each of its items has a mark. Keep the date and the issue of each item.

- 27 December 2026: the bank voltage after flashes of 5, 12 and 40 microseconds (issue #506). The result is in [the safety document](safety.md), section 2.6.
- 27 December 2026: the first real hits with revision N, with a script and not with the app (issue #37).
