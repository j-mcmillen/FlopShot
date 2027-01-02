# Bench test checklist

This page collects the measurements and the checks that need the real hardware and a person at the bench. Each item names its issue. The issue stays the record of the work: write each result in the issue, then set the mark in this page.

The items are in groups. One group is one session at the bench: do the items of one group together, because they use the same setup.

The owner started this page on 28 December 2026. On 30 December 2026 it got the checks that were only in issues and pull requests (groups 7 to 9, and rows in the other groups).

## How to use this page

1. Select one group. Read "Before the session" of that group.
2. Do the items. For each item, write the result (the numbers, the firmware version, the date) as a comment in its issue.
3. Change `[ ]` to `[x]` in this page and add the date. If a result makes a new item, add it to the correct group with its issue.
4. Obey [the safety rules](safety.md) in each session. An item of this page does not change a safety rule.
5. An issue in the column "Issue" is possibly closed. Then its software is complete, and only this page keeps its check. Write the result as a comment in the closed issue. If the check finds a fault, open the issue again, or make a new issue and name it in the row.

A new item goes into this page when an issue or a pull request tells that a value or a decision waits for a measurement at the bench.

## State of the bench on 29 December 2026

- Timing and strobe board revision N, with firmware 0.13.0 (protocol 9) on the controller.
- Two cameras in stream mode, a radar and the microphone on the board.
- A printed calibration target and a printed fixture with four balls. The store has a provisional camera calibration of 29 December 2026 with wider limits (issue #541). The records of 29 December 2026 have a session calibration (issue #533).
- Pull requests 517, 519, 520 and 521 are merged.

## Group 1: shots through the capture app in stream mode

**Before the session:** the app runs from the current `main`. Use the app, not a test script, so that the records have the format of the app.

| Done | Item | What it decides | Issue |
| --- | --- | --- | --- |
| [x] 29 December 2026 | Record 10 or more real hits with the app in stream mode. Keep the session folder. Result: 9 shots with the default settings and 13 chip shots with `club_auto` 1 (issue #546). | The first real records in the new format. They are the test data for the next three items and for group 6. | #512, #37 |
| [x] 29 December 2026 | Read the delay from the flash to the frame in these records (the field `frame_delay_source` and the times of the frames). Result: 31 ms to 39 ms from the opening of the shutter to the frame; one shot had 19 ms and 23 ms (pull request 551). | The values of `STREAM_DELAY_MAX_MS` (100) and `STREAM_DELAY_FIRST_MS` (20). The two values did not change: the decision is open. | #512, #28 |
| [ ] | Look at the frames with the forced exposure of -6. | If the rule "stream mode forces the exposure -6" stays (decision of the owner on 28 December 2026: it stays until this check). | #512 |
| [ ] | Count the flashes that no camera exposed (the flag `flash_not_exposed`). The app examines it only when `frame_delay_source` is `light`, thus use club flashes. Measure also the frame period and the time with the shutter closed, for the stream mode that the app uses. | If a missing flash stays a warning, or gets a status limit (decision of the owner on 28 December 2026: a warning until there is more data). | #515 |
| [ ] | Do the analysis of the records again and compare with the table of issue #523. The analysis of 29 December 2026 gave no ball speed for the 13 chip shots. After the correction of pull request 570, 5 of these 13 shots give a ball speed. Open: the six hits of 27 December 2026 with the new analysis, and new shots that were not used to select the limits. | The progress of the analysis on real hits. | #523 |
| [ ] | Change the exposure and the gain of the two cameras in the settings. Compare the limits that the app shows with the values that change the image. | If the ranges from the driver are the real limits. | #35 |
| [ ] | Aim and focus the two cameras with the page `Tee zones` (the light of the page or a lamp of 850 nm). Turn one lens a little to the two sides. Keep 100 mm or more between the emitters and the eyes. | If the focus value of the page follows the focus with real camera noise. | #36 |
| [ ] | Look at the shots of the live app (not a new analysis of a stored record): each lit frame has its flash times. With 8 ball flashes and no club flashes (the default before firmware 0.15.0) the rule gives no flash times: use club flashes. | If the flash times of pull request 551 also operate live with the real cameras. | #533 |
| [ ] | Record frames with the usual room light, with more light and with the light off. | The effect of the room light on the stream frames. | #512 |
| [ ] | Put the same ball at rest at the same position. Take frames with 1, 2, 3, 4, 6 and 8 flashes at the usual gain and at a lower gain, and one frame with no flash. Read the grey levels, and the camera controls gamma, contrast and sharpness. | The grey curve of the camera, for the model of the detector (`vision-design.md`, section 7.3 and section 14, item 6). | #513 |
| [ ] | Start the app with `--camera-mode trigger` one time. Then, in stream mode, cover one camera for some seconds, and after that disconnect it. | If the change of the stream format (pull request 534) did not change the trigger mode (YUY2, 10 frames each second), and if the hint is the correct one for a covered and for a disconnected camera. | #532 |
| [ ] | In `shot.json` of some shots: `requested_format`, `requested_fps`, `format`, the number of frames and `frames_missing`. Expected: MJPG, 60, MJPG, and approximately 33 frames in 270 ms together with the missing frames. | If the cameras give the stream that the app asks for. | #532 |
| [ ] | Tee watcher armed for 2 minutes or more, with no ball, with one ball and with two balls. Count how often `placed` changes to `stale`. | If the tee watcher follows the stream: no `stale`, no "The tee watcher is too slow", no "Watch flash not seen". | #532 |
| [ ] | After pull requests for #603 and #604 are merged: measure the stops of the app, the processor load and the lost frames, with an armed session, during a session calibration and during an analysis. Write down the number of processors. | If the switch interval of 0.5 ms can stay. | #552 |

## Group 2: radar trigger and timing

**Before the session:** firmware 0.13.0 or later. A ball, a club and space for a real swing. A tape measure.

| Done | Item | What it decides | Issue |
| --- | --- | --- | --- |
| [ ] | Measure the distance from the radar to the ball with the tape measure. | The geometry that the radar step of the analysis needs. Without it the radar speed has no check. | #516, #122 |
| [ ] | Real swings with the setting `club_auto` 1: fast, normal and slow swings, 5 or more of each. Record the radar dump and the flash times. Done at this time: only 13 chip shots, 8.8 m/s to 13.8 m/s (29 December 2026, issue #546). | If the firmware starts the club flashes at the correct time and changes to the ball pattern at the impact. | #286 |
| [ ] | From the same swings: the time from the radar trigger to the impact, against the radar speed. | The refit of the timing rule (the values a = 7 and b = 676 and the speed factor 1.7 come from few hits). | #286 |
| [ ] | From the same swings: the error of the predicted impact time. For the 12 chip shots with an edge, the edge came from 2.3 ms before to 30.2 ms after the predicted time (issue #546). It is not proved that each edge is the impact. | The value of the setting `impact_margin_us`. | #286 |
| [ ] | Do a radar dump while the cameras stream, 10 times. | If the fault "a radar dump stopped before its end" occurs again. | #505 |
| [ ] | Compare the club speed of the radar with the club speed of the pictures for the same swings: fast swings, other clubs, and the new position of the radar in the unit version 2. | If the radar step is also correct there. It was examined only with one 6-iron at 14 m/s to 23 m/s and the radar 36 mm from the middle of the unit. | #516, #122, #627 |
| [ ] | **The strobe is not armed.** Make 20 movements that are not a swing: walk, waggle the club, put a ball on the tee. After each movement, send `dump 10` and read the detector values. | If the radar gives no club detection in 20 of 20 movements (first target). Also if `radar_min_hz` stays 1500 or becomes 1000. | #413 |
| [ ] | Look for the club head in the frames of new shots, which were not used to select the constants. | If the detection of the club head (80 of 85 on the first six shots) is also good on new shots. | #514 |
| [ ] | Push key M after a swing, 3 times or more. Look at the count of the radar blocks and the detector blocks in the missed record. | If a missed record is complete (status `ok`). The two records of 29 December 2026 were not. | #31, #544 |

## Group 3: microphone

**Before the session:** the microphone is connected (the jumper wire of revision N is in its place). The room is quiet.

| Done | Item | What it decides | Issue |
| --- | --- | --- | --- |
| [ ] | Hits with the microphone: the time from the impact to the sound edge, for 10 or more hits. | The default of `mic_wait_ms`. With the defaults of today the fallback to the predicted ball flashes does not operate (50 ms against 62 ms). | #286 |
| [ ] | Hits with the microphone disconnected or covered. One chip shot of 29 December 2026 had no edge, and the predicted time started its ball flashes (issue #546, with `club_auto` 1 and `mic_wait_ms` 150). | That a shot with no sound falls back to the predicted ball flashes (requirement of the owner). | #286, #546 |
| [ ] | Flashes with no hit, while the microphone and the radar record. | If a flash disturbs the microphone or the radar. This decides `mic_blank`. | #221 |
| [ ] | Measure the distance from the microphone to the ball. | The default microphone distance (the old value 1.0 m is still in three places). | #498 |

## Group 4: flash pattern for slow shots

**Before the session:** group 1 is done. A wedge and room for chips.

| Done | Item | What it decides | Issue |
| --- | --- | --- | --- |
| [ ] | Slow hits (chips) with the ball flashes further apart than 1.75 ms. Try 2 or 3 values. | If the ball images stop to overlap, and which spacing the firmware uses for which radar speed. | #286, #98 |
| [ ] | The same hits with the spacing of today. | The comparison set for the fit of ball images that overlap. | #100, #523 |
| [ ] | Hits with wider ball flashes (for example 20 µs and 25 µs, after a decision of the owner). | If the detector finds the moving ball. At 12 µs, only the finder of pull request 570 finds it, with limits from the same 13 shots. | #523, #546 |
| [ ] | The cameras: count the wrong directions of a shutter edge in the records of this session. | If the fault of the shutter edge occurs with the firmware of today. | #503 |

## Group 5: calibration

**Before the session:** a calibration board and the printed fixture are available. The cameras do not move in this session, except in its last two items.

| Done | Item | What it decides | Issue |
| --- | --- | --- | --- |
| [ ] | Measure the printed fixture (section 12 of the fixture specification), make the fixture definition with the measured values, and select the vial of the spirit level. Do this first. | The true positions of the four balls. Without them, a scale check has no reference. | #77, #120 |
| [ ] | Page "Focus of the lenses" with the real board (tee watch off, no tee zone, strobe not armed before). Push its button: the strobe arms without R. Turn one lens a little to the two sides. Read the value from the unit, 1 m to 2 m from the screen. Leave the page: the strobe stops. The owner used the earlier step of the app on 29 December 2026 (issue #541). The issue does not tell if the number follows the focus. | If the light of the watch flashes is sufficient, if the board is found, if the number follows the focus, and if the user can read it. | #528, #630 |
| [ ] | Page "Camera calibration" with the real board and `board.json` (tee watch off, no tee zone, strobe not armed before). Push its button: the strobe arms without R, and the pictures start by themselves when the light is on. Read the display from the unit, 1 m to 2 m from the screen. Do it one time with "When the board is in the box and still" and one time "By the time". Make sure that the board goes to the right on the screen when you move it to your right, for the two cameras. The app refused the two runs of 29 December 2026 (issue #541). Do this again with the new method of the pictures (pull request 549). Write down the count of the good poses, the poses that were not used with their reason, the error of each camera and the distance of the cameras. Keep the folder `board-pictures`. | The first real calibration. All speeds and angles in metres need it. If the flashes make the board too bright at 0.35 m or too dark at 0.8 m, if a person can hold the board sufficiently still, and if the display is readable from the unit. | #528, #119, #476, #637 |
| [ ] | In the same calibration: push Esc in the middle, look at the lamp IR ON, then push "Continue with these pictures: this arms the strobe". | If the pause keeps the pictures, and if one click arms again and continues. | #528, #637 |
| [ ] | In the same calibration: go to the page `Play` while the strobe is armed. Look at the lamp IR ON. | If the way out stops the strobe. | #637 |
| [ ] | Session calibration with the fixture, with the sequence that the app gives. | If the app sequence and the documents agree. | #119 |
| [ ] | The same session calibration, app in stream mode (the default), firmware 0.13.0. On 28 December 2026 there were 8 good pictures of each camera, but the solver did not find the balls. The search for the balls was then corrected (issue #530). Write down the numbers of good pictures, the levels in `calibration.json` and the largest pixel of the pictures. `camera_sync` must be `delay` during the session, and it must have its old value after the session. | If the brightest stream frame of each flash sequence is a good picture of the real fixture: not too dark, not too bright, and the solver finds the 4 balls. | #527 |
| [ ] | Do the session calibration on the page `Session calibration` with the button that arms, without R. Leave the page during the pictures one time. Read the page from the place of the fixture. Then remove the fixture and push "Leave calibration state...". | If the light and the pictures come after one click, if the strobe stops after the pictures and at each way out, and if the texts are clear. | #655 |
| [ ] | After it: Esc, leave the fixture on the mat, arm, and wait 30 s. Then Esc, remove the fixture, and arm again. Do this with the finder of issue #530. | If the state "session calibration" stays while the fixture is on the mat, and ends by itself in some seconds after the removal. | #527 |
| [ ] | The same session, no change of the camera mode: put a ball on the tee, wait for "TEE READY", and hit it. Read the lamp, the messages and the record. | If the tee watcher finds the ball in the dim light of one watch flash of 40 µs (the limits of the detector are first values), if there is no wrong message "Watch flash not seen", and if the shot has its flashes with `camera_sync` `delay`. | #527 |
| [ ] | Scale and position check with the fixture. | The error of a known distance. | #120 |
| [ ] | Calibration frames: look at the noise of the calibration pictures. | The calibration code has the same noise fault as the detector had (found in pull request 521). | #119 |
| [ ] | Solve the session calibration with a camera calibration that does not come from the same pictures. Write down the fit residual of the centres (0.1 to 0.2 pixels expected), the epipolar residual, and the fitted radius of the balls against the radius from the geometry (approximately 0.6 pixels too large in pull request 536, cause not known). | If the accuracy of the centre of marked balls is real (pull request 536 had no independent proof). | #535 |
| [ ] | Do two session calibrations. Between them, push Esc before you touch the fixture, then turn the four balls in their positions and move nothing else. | If the marks on the balls change the result. | #535 |
| [ ] | After the end of a session, read `watch_hz` and `watch_flash_div` in the controller. | If the watch settings stay in the controller (19 and 2 on 28 December 2026), and if this is a fault. | #527 |
| [ ] | With the filters and the 850 nm light: pictures of balls with different marks (pen types, bought patterns), and of the room behind the ball. | Which ball marks show at 850 nm (the pattern A1 is provisional), and which background objects the movement check can use. | #134 |
| [ ] | Put a marked ball on the fixture and turn it by known angles. Push Esc before you touch the fixture. | The error of the measured orientation of a ball at rest. | #136 |
| [ ] | Do this at the end of the group: the calibrations are not valid after it. Turn the unit by approximately 1 degree with the strobe not armed, then arm. | If the movement check finds the movement in stream mode, and gives no wrong alarm before it. | #527 |
| [ ] | Do this at the end of the group: the calibrations are not valid after it. Turn the unit by 0.5 degrees with the strobe not armed, then arm. Then make 50 shots with no movement of the unit. | If the movement check finds 0.5 degrees and gives no false alarm in 50 shots. | #123 |

## Group 6: accuracy with real shots

**Before the session:** groups 1 and 5 are done, and the analysis gives a result for a real hit (issue #523).

| Done | Item | What it decides | Issue |
| --- | --- | --- | --- |
| [ ] | 20 or more real hits with a calibration. Read the ball images by eye for a part of them. | The limits of the detector on real frames, and the floor of the centre uncertainty. | #121, #251, #318, #320 |
| [ ] | The same hits: the time of the live analysis for each shot. | If a shot is done in approximately 2 s. | #418, #93 |
| [ ] | Hits with a reference launch monitor behind the ball. | The error of the ball speed and the angles. | #143, #89 |
| [ ] | 50 real shots in a row to OpenGolfSim, with a real camera calibration and a session calibration. | The full chain with no stop, and if each shot has a horizontal launch angle. | #124, #411 |
| [ ] | Real shots with marked balls, and real chips after the flash pattern is selected (group 4). | The measured spin and its uncertainty with the real error of the marks. | #136 |
| [ ] | Slow wedges (ball speed below 20 m/s) and full shots, with 8 flashes 1750 µs apart, with 7 flashes 2000 µs apart and, for full shots, with 8 flashes 1500 µs apart (firmware 0.16.0). | The number of ball flashes. The owner decides, also about the search limits or a time limit of the associate step (`vision-design.md`, section 14, item 10). | #190 |
| [ ] | Real chips that bounce on the mat, with ball flashes 2000, 3500 and 4400 µs apart (`club_auto` 0 and `flash_period_us`), and a club speed of 10 m/s to 25 m/s. Compare the speed and the angles of the flight fit (#627). | If 3500 µs in the flash table of firmware 0.15.1 and 0.16.0 is correct. The reason for it is synthetic shots with a simple model of the bounce ([radar test bench](../software/docs/radar-detector-bench.md), section 10.1). No real record has 3500 µs. | #643, #627 |

## Group 7: tee watcher, ball gate and loss of the link

**Before the session:** a tee zone, the tee watcher on, a ball on the tee. Read `link.log` and `events.jsonl` after each item. `ball_hold_s` has its default (120 s).

**WARNING: WHILE THE LINK IS LOST, THE APP CANNOT STOP THE STROBE. IT CAN FLASH UNTIL THE END OF THE ARM TIME. KEEP 100 MM OR MORE BETWEEN THE EMITTERS AND THE EYES. DO NOT GO TO THE UNIT. TO STOP THE STROBE, DISCONNECT THE USB-C POWER SUPPLY.** ([Safety](safety.md), sections 2.3 and 2.5.)

**How to make a link loss: not decided (owner).** Do not pull the USB cable of the controller board. The board gets its power from this cable: a pull restarts the controller, and the item then tests a different case. The items with the text "Link loss" wait for a method that stops the data and keeps the power. Two ideas, not tried: power through the second USB-C socket of the controller board (nobody examined if the two sockets supply the 5V pin), or disable and enable the serial device in Windows. In each such item, compare `boot` in the `hello` record before and after. If it changed, the controller restarted and the item is not valid.

| Done | Item | What it decides | Issue |
| --- | --- | --- | --- |
| [ ] | Arm, put a ball on the tee and wait until the gate opens. Do not hit for 10 s or more. Do this 10 times in trigger mode and 10 times in stream mode, with watch flashes. Then hit one ball after a wait of more than 2 s. | If the status stays TEE READY and does not change to "NO TEE IMAGE", and if the shot record and the check `gone` are as usual. | #567 |
| [ ] | With the gate open, take the ball away and wait for the end of the hold time. | If the gate closes, and the status then changes to "no ball". | #567 |
| [ ] | Leave the ball on the tee for longer than the hold time. In `link.log`, look at each `ball present`: no `watch` tick may come between its `ack` and the next `state` record "closed" or `watch` start record. Then hit some shots. | If the gate closes and opens again as before, and if the app never closes an open gate. Each hit with TEE READY must be recorded. | #586 |
| [ ] | **Link loss** shortly before the end of the hold time. The link comes back after it. | If the app shows the gate as closed approximately 1 s after the link is ready, and if the gate opens again after Stop, then R. `link.log` shows if the USB driver keeps records during the loss. | #580 |
| [ ] | **Link loss** in trigger mode, for approximately 3 s over the end of the hold time. Do it again for approximately 20 s. | If the app shows "Push Stop, then R", and if `orphans` has 4 to 12 files after 3 s and approximately 20 files for each camera after 20 s, not hundreds. | #585 |
| [ ] | **Link loss** in trigger mode with the gate open, then make a shot while the link is lost. **This is the most important item of this group.** | If the frame of the shot is in `orphans`: no picture of a shot is lost. | #585 |
| [ ] | A normal session with some shots. | If `orphans` stays empty and `events.jsonl` has no line `watch_frames_dropped`. | #585 |
| [ ] | **Link loss** in trigger mode, for a moment at the shot, with `lockout_ms` 0 or 20. Look for the frame in the record and in `orphans`. Then do it with the default of 500 ms. | If the frame of a shot can go into the watch run, and if this occurs with the default. | #597 |
| [ ] | Different balls on the real tee: white, coloured, with marks. Turn each marked ball to some orientations. | If the tee watcher finds each ball, and if the image of the tee joins the image of the ball. | #53, #301 |
| [ ] | Real shots, and triggers with no hit. | If the check `gone` and the automatic report of a false trigger are correct. | #53 |
| [ ] | Sessions of 30 minutes or more. Add one part after the other: the windows of the app, calibration frames, shots with dumps. | What makes the app lose the link. A run of 27 minutes without these parts had no loss. | #545 |
| [ ] | The setup light, when a window or a script sends the command. Keep 100 mm or more between the emitters and the eyes. Do not go to the unit before the app tells that the light is on ([safety](safety.md), section 2.3). Do the 7 steps of the description of pull request 598, for example: clap, or move a club in front of the radar, during the light. Step 4 of them is a link loss: see the text above the table. | If the light is sufficient, if no shot flash comes during the light, and if the light always ends. | #557 |

## Group 8: controller board and logic analyser

**Before the session:** a logic analyser. The items tell if the controller board is alone or on the timing and strobe board. The procedures are in [the firmware README](../software/firmware/README.md) and in [the hardware design](../hardware/docs/hardware-design.md).

| Done | Item | What it decides | Issue |
| --- | --- | --- | --- |
| [x] reported 30 December 2026 | **Safety.** On the timing and strobe board: the test of the flash limiter, [section 10.3 of the hardware design](../hardware/docs/hardware-design.md#103-controller-board-and-flash-limiter), steps 4 to 10. **Before step 6: the USB-C power supply is disconnected, TP1 is less than 1 V, and a cover is on the emitters.** At the end, install the shunt on J10 pins 1-2 (SAFE) again. Step 9 is not possible with the present firmware. Result: passed, as the owner told. The longest pulse at TP10 was 52 µs or less, thus it agrees with the exposure calculation of the safety document. The exact value and the date of the test are not recorded. | If the hardware stops a flash command that stays high. It is the limit that does not depend on the firmware. | #37 |
| [ ] | On the timing and strobe board: adjust RV1, the threshold of the microphone. Obey step 10.8 of [getting started](getting-started.md#108-adjust-the-trigger): push Esc, disconnect the USB-C power supply, wait 30 seconds and measure TP1 **before** you touch J9 or RV1. Write down the setting. | A setting that another builder can use. | #37 |
| [ ] | Controller board alone: the bench test of protocol version 6, steps 1 to 16. | If rule R14 refuses what it must refuse, if `stop` ends the calibration frames, and if the widths and intervals of the flashes are correct. | #132 |
| [ ] | On the timing and strobe board: all measurements of the last paragraph of the bench test of protocol version 6. Read [safety](safety.md), section 2.5, first. Measure the time from the shutter to the first flash, the time between the sequences, and the bank voltage after 8 frames. Use the default pattern, then 16 flashes 440 µs apart. | The times of the calibration flashes. With 16 flashes: each light pulse is 52 µs or less, and no low-voltage fault occurs. | #132 |
| [ ] | **Controller board alone**, with the logic analyser on GPIO8: the flash patterns of the table of firmware 0.16.0: 8 flashes 8500 µs apart, 7 flashes 4400 µs apart, 8 flashes 3500 µs apart, 8 flashes 2000 µs apart and 8 flashes 1500 µs apart (new in 0.16.0). Set each pattern with `flash_count` and `flash_period_us`, then use `trig`: this command does not use the table. The exposure calculation of [safety](safety.md), section 2.4, covers these patterns (31 December 2026 and 2 January 2027). It was repeated by a review agent, except for the pattern of 3500 µs, and not by a person. | If the pulses agree with the settings and with the record. | #286, #643, #690 |
| [ ] | Controller board alone, with the voltage divider of the bench test of protocol version 2, step 9: measure the time from the planned to the real first flash command on GPIO8, with the monitor on and with `status` commands during the arm time. | How late a flash can start behind the ADC measurements. | #606 |
| [ ] | Controller board alone: the bench test of protocol version 2, step 9. | If the extension rules of the arm time operate (`ready auto`, `auto_limit_s`). | #27 |
| [ ] | Controller board alone: the bench test of protocol version 3, steps 11 to 19. | If the watch frames run only in READY with the gate closed, and if the gate closes at the end of the hold time, at a shot and at `stop`. Examine also `ball absent` with an open gate, `disarm`, a fault and a restart: these steps do not have them. | #53 |
| [ ] | Controller board alone: the bench test of protocol version 7, steps 1 to 6. | If the reset word and the list `failed` of the `hello` record are correct. | #429 |
| [ ] | Controller board alone, **the strobe not armed**: the four checks of issue #486. They are many closes and opens of the port, the write time-out, the close of a port that hangs (Linux), and a controller that does not answer. | If the reconnect does not restart the controller, and if the app shows "Controller NO ANSWER" after 10 s to 19 s. | #486 |

## Group 9: Windows computer, without the board

**Before the session:** the capture computer with Windows. No board and no camera are necessary. For the items of issue #428, the app does not offer to continue a session of `--sim`. A possible method, not tried: start `flopshot-sim`, then `flopshot --tcp 127.0.0.1:7878 --no-cameras --data-root <a temporary folder>`. A person does the items with OpenGolfSim: a test or an agent does not send data to a running OpenGolfSim.

| Done | Item | What it decides | Issue |
| --- | --- | --- | --- |
| [ ] | `flopshot-opengolfsim-send` by hand to the real OpenGolfSim: a horizontal launch angle of +5 and of 0, a spin axis of +10, angles outside the range, two shots with a short time between them, device status ready and busy. | The signs of the angles. A wrong sign mirrors each shot. | #435 |
| [ ] | In the same session, record the real `player` lines for each club, and the real `result` lines. | The club identifiers (issue #424), and the test data for the simulated server. | #435 |
| [ ] | In the same `result` lines: compare the form of `data.shot` with the document, and `carry` with the number and the unit on the screen. | If the tile CARRY can be switched on (`SHOW_OPENGOLFSIM_CARRY`), and with which unit. | #577, #435 |
| [ ] | The time test `flopshot.runner.livetime` while OpenGolfSim operates, with plain and marked balls at 0.5 m, and with `--compare`. | If a shot is done in less than 2 s on this computer, and if the live analysis is slower than the same record offline. | #93 |
| [ ] | During a session, look at `powercfg /requests`. Look again after the session end, after a failed start and after a crash of the app. Look also if OpenGolfSim makes such a request. | If the app prevents the sleep of the computer only during a session, and if the display stays on during it. | #428 |
| [ ] | Let the computer sleep during a session (lid or power button), then wake it. | If the app gives the warning with the length of the stop, and if the app measures the clock relation of the controller again, and if the UTC times of the next records are correct. | #428 |
| [ ] | Stop the app with the task manager during a session, start it again, and continue the session. Look at the start window on a display of 1366 x 768. | If the offer to continue operates, and if "Start the session" is visible. | #428 |
| [ ] | Type the reference data of 20 shots in the reference panel. | If a person needs less than 20 s for each shot. The check against the screen of the Rapsodo app is in issue #141. | #140, #143 |
| [ ] | Label 100 images in the labelling view. Synthetic images are sufficient. | If a person needs less than 20 minutes. | #107 |

## Done

Move a group here when each of its items has a mark. Keep the date and the issue of each item.

- 27 December 2026: the bank voltage after flashes of 5, 12 and 40 microseconds (issue #506). The result is in [the safety document](safety.md), section 2.6.
- 27 December 2026: the first real hits with revision N, with a script and not with the app (issue #37).
- 29 December 2026: the brightness of a ball at rest against the flash width, 12 to 40 microseconds (issue #562).
