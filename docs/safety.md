# FlopShot safety

## 1. About this document

This document gives the hazards of the FlopShot system.
Read it before you assemble or operate the system.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.

No person did a full safety analysis of this design.
Section 2 gives an exposure calculation for the infrared radiation. This calculation is not a measurement and not a certified classification.

## 2. Infrared radiation

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. DO NOT LOOK AT THE EMITTERS WHEN THE BOARD HAS POWER. THE RADIATION CAN CAUSE INJURY TO YOUR EYES.**

- The strobe has twelve emitters. Each flash is short, but the current is high.
- Your eyes do not close because you cannot see the radiation.
- Use a camera to see if the strobe operates.
- Keep a distance of 100 mm or more between the emitters and the eyes of persons and animals. The enclosure must make sure of this distance.
- Install a shunt on J10 pins 1-2 (SAFE) when you do work on the board. In this condition the controller cannot command a flash.
- The hardware keeps each flash to a maximum time. The resistors R2 and R3 keep the continuous current low. Do not change these parts.

### 2.1 Failure condition: the emitters stay on

**WARNING: IF A FAILURE KEEPS THE EMITTERS ON, THE RADIATION CAN BE DANGEROUS TO THE EYES AT A DISTANCE OF LESS THAN 77 MM FROM THE EMITTERS. PUT THE SYSTEM IN A POSITION WHERE THE EYES OF PERSONS AND ANIMALS CANNOT COME NEARER THAN THIS DISTANCE.**

This failure is not probable. But you must include it when you select the position of the system.

- In normal operation, the flashes are short and the exposure is small at all distances (see section 2.2).
- In a failure, the emitters can stay on continuously. The resistors R2 and R3 then keep the total current to approximately 0.3 A.
- These failures can cause this condition: a short circuit in the switch Q1, a gate driver that stays on, a tool that connects the switch node (TP3) to ground, solder or a tool that connects the 12 V supply of the gate driver to its input (revision N: the left pads of C20 and C103 are 0.6 mm apart; revision O: C20 and C103 are 7.9 mm apart, and the nearest 12 V copper to the input is U1 pin 1, 0.96 mm from pin 6), or firmware that gives flashes without a stop at the maximum rate.
- You cannot see the radiation. Revision N has a red lamp with the text "IR ON" (D8), at the left end of the emitter block. Revision O (second layout) has the same lamp at the right end of the emitter strings, above the test point SW (TP3); revision O mounts the right way up, with the emitters at the top. On camera bar revision 3 of the enclosure the board (revision N) is upside down: seen from the front, the lamp IR ON is to the right of the emitters and below them, all the silkscreen text is upside down, and the SAFE position (J10 pins 1-2) is the two pins nearer the centre of the board. This lamp gives a continuous light in this condition. The lamp ARMED shows only the ARM signal.
- If the lamp IR ON gives a continuous light, disconnect the USB-C power supply immediately. Keep your eyes away from the emitters.
- One flash gives a very short light of this lamp. This is normal.
- During the watch frames of firmware 0.5.0 and later, the lamp blinks at the rate of the watch flashes (section 2.3). At 10 flashes per second you can see each blink. This is normal. A continuous light is not normal.
- The lamp IR ON is an aid. Do not use a dark lamp as proof that the emitters are off.
- The shunt on J10 pins 1-2 (SAFE) does not prevent this condition if the cause is in the switch or the gate driver.
- At 100 mm, the exposure of the cornea and the lens is 60 % of the limit for a long exposure. At 77 mm it is 100 % of the limit.
- At 50 mm, the exposure is more than the limit after 6 to 11 minutes. At 20 mm, it is more than the limit after 1 to 2 minutes.
- Children and animals can come very near to the emitters and can look at them for a long time. Put the system where they cannot do this, or put a cover or a barrier in front of the emitters that keeps this distance.
- Do not let the system have power when no person is there to monitor it.
- Disconnect the USB-C power supply when you do not use the system. Without this power supply, the emitters cannot come on.
- The owner kept R2 and R3 at 68 ohm in revision N. Revision O keeps 68 ohm. A larger value decreases the distance, but the bank then charges more slowly.

### 2.2 Exposure calculation for revision J to revision O

Revision K, revision L, revision M and revision N have the same emitters, the same currents and the same hardware limits as revision J. Thus the result is the same.

Revision O (a design, 17 December 2026) has the same emitters, the same string resistors (3.0 ohm), the same bank and the same R2 and R3 (68 ohm). Its flash limiter is a different part (SN74LV123A). Its limits, calculated over all tolerances of the part, the resistors and the capacitors: a flash stops after 40.0 to 50.8 microseconds, and a new flash is not possible for 299.9 to 381.5 microseconds after each flash. The calculation below uses 52 microseconds as the longest flash and 300 microseconds as the shortest hold-off. For revision O:

- The longest flash is 50.8 microseconds. This is less than 52 microseconds.
- The shortest hold-off is 299.9 microseconds. This is 0.1 microseconds less than the 300 microseconds of the calculation. The value that sets the result of the fastest burst is the duty cycle (flash time divided by flash time plus hold-off). For revision O the largest duty cycle is 50.8 / (50.8 + 299.9) = 14.5 %. The calculation uses 52 / (52 + 300) = 14.8 %. Thus revision O stays inside the calculation.

Thus the result applies to revision O. No calculation in this section was changed for revision O.
The calculation uses the procedure of the ams-OSRAM application note AN090 and the limits of IEC 62471:2006.
The inputs are the datasheet of the emitter and the hardware limits of the board.
The file `hardware/timing-strobe-board/generator/eye_safety_revJ.py` gives the calculation.
An independent reviewer did the calculation again on 6 December 2026 and got the same results.

| Condition | Distance from the emitters | Result |
| --- | --- | --- |
| One flash at the maximum current | 200 mm | 1.1 % of the limit for the retina |
| One flash at the maximum current | 100 mm | 2.2 % of the limit for the retina |
| Flashes at the maximum rate | 100 mm | 1.3 % of the limit for the retina |
| Failure: the switch stays on | 200 mm | 15 % of the limit for the cornea |
| Failure: the switch stays on | 100 mm | 60 % of the limit for the cornea |
| Failure: the switch stays on | 77 mm | 100 % of the limit for the cornea |
| Failure: the switch stays on | 50 mm | More than the limit for the cornea after 6 to 11 minutes |
| Watch flashes, 9.5 per second, the setting of the capture app (section 2.3) | 100 mm | 1.6 % of the limit for the cornea (3 % of the failure condition) |
| Watch flashes, 10 per second (section 2.3) | 100 mm | 1.7 % of the limit for the cornea (3 % of the failure condition) |
| Watch flashes, 10 per second (section 2.3) | 13 mm | 100 % of the limit for the cornea |
| Watch flashes, 40 per second (comparison only) | 100 mm | 6.9 % of the limit for the cornea (11 % of the failure condition) |
| Watch flashes, 40 per second (comparison only) | 26 mm | 100 % of the limit for the cornea |
| Calibration frames at the limit of rule R14, with 10 watch flashes per second and one shot of 8 flashes each 10 seconds (section 2.5, which also gives the results for more shots) | 100 mm | 2.6 % of the limit for the cornea (4 % of the failure condition) |
| Calibration frames at the limit of rule R14, with 10 watch flashes per second and one shot of 8 flashes each 10 seconds (section 2.5, which also gives the results for more shots) | 16 mm | 100 % of the limit for the cornea |
| Calibration frames without a stop, 4 per second (a firmware fault), with 10 watch flashes per second and one shot of 8 flashes each 10 seconds (section 2.5, which also gives the results for more shots) | 100 mm | 12.9 % of the limit for the cornea (21 % of the failure condition) |
| Calibration frames without a stop, 4 per second (a firmware fault), with 10 watch flashes per second and one shot of 8 flashes each 10 seconds (section 2.5, which also gives the results for more shots) | 36 mm | 100 % of the limit for the cornea |
| One shot of 32 flashes, 440 microseconds apart (section 2.6) | 100 mm | 1.1 % of the limit for the retina (one flash: 2.2 %) |
| Shots without a stop at the limit of rule R15 (32 flashes in each 500 milliseconds), with 10 watch flashes per second and the calibration frames at the limit of rule R14 (section 2.6) | 100 mm | 13.5 % of the limit for the cornea (22 % of the failure condition) |
| Shots without a stop at the limit of rule R15 (32 flashes in each 500 milliseconds), with 10 watch flashes per second and the calibration frames at the limit of rule R14 (section 2.6) | 37 mm | 100 % of the limit for the cornea |

- The failure condition gives the largest exposure. R2 and R3 set this value. The quantity of emitters does not change it.
- Firmware that gives flashes without a stop at the maximum rate gives approximately 90 % of the exposure of the failure condition.
- The limit for the cornea in the table is the limit for an exposure of more than 1000 seconds (100 W/m2).
- With typical emitters, the distance in the failure condition is approximately 60 mm. The value of 77 mm is for emitters that give 30 % more radiation than the typical value. Use 77 mm.
- The result for one flash is the result for one emitter. The quantity of emitters does not change it.
- The calculation assumes that the brightest emitter gives 30 % more radiation than the typical value. The datasheet does not give a maximum.
- The datasheet gives the radiation only to a current of 1 A. The calculation assumes that the radiation increases in proportion to the current.
- No person measured the radiation.

### 2.3 Watch flashes

Firmware 0.5.0 and later can give watch flashes while it waits for a ball. A watch flash lets the cameras see the ball through the 850 nm filter ([controller link](../software/docs/controller-link.md), section 8).

**CAUTION: THE WATCH FLASHES OCCUR WHILE A PERSON PUTS THE BALL ON THE TEE. THE HANDS AND POSSIBLY THE HEAD OF THIS PERSON ARE NEAR THE EMITTERS AT THIS TIME. CHILDREN AND ANIMALS CAN ALSO BE NEAR THE TEE.**

- The firmware gives watch flashes only after the user arms the strobe. In the capture app, three actions arm the strobe, and nothing else does:
  1. The Ready key (R) or the Ready button: the normal arm.
  2. The bench arm on the page `Settings`, after you confirmed its warning. It has no ball gate and gives no watch flashes.
  3. The start of a calibration step: "The arm of a calibration step" below (issue #614). The pages "Focus of the lenses" (issue #630), "Camera calibration" (issue #637) and "Session calibration" (issue #655) have a button for it.
- The detection of the ball never arms the strobe.
- The firmware gives watch flashes only in a normal arm. It does not give them in bench arm or when the strobe is disarmed.
- The firmware gives a maximum of 10 watch flashes per second (rule R11). The strobe module enforces this limit itself. The settings cannot change it. The settings permit less than 10 watch flashes per second. The capture app uses 9.5 watch flashes per second.
- Each watch flash is 40 microseconds or less. The hardware stops a flash after a maximum of 52 microseconds.
- The watch flashes stop when the app finds the ball and opens the ball gate, during a shot and the lock-out, and at `stop` or `disarm`. They also stop at the end of the arm time.
- The pages "Tee zones" and "Camera pictures" of the app and the camera calibration can also use the watch flashes as light ("The setup light" below).
- The capture app examines the watch frames. If the cameras do not see the watch flashes, or if a camera gives no watch frames, the app sends `stop`. The app also sends `stop` if it does not know the start of the watch frames, because a record of the controller was lost: then it cannot examine the watch frames and cannot open the ball gate again. This `stop` comes 3 seconds after the app found this condition, or after 20 seconds if the controller also gives no count of the watch frames (issue #594). The time starts again when you push Ready (R). While the link is lost, no `stop` can go. This rule does not cover two conditions: the link fails again and again (each time, the 3 or 20 seconds start again), or all the records about the watch frames are lost and the app does not know that the watch frames operate. During the first 20 seconds without a count, the app waits. In these conditions the watch flashes can continue until you push Stop or until the end of the arm time. The strobe is off when the controller confirms the `stop`; if the link is lost, it can stay armed until the end of the arm time. This is a problem of the tee watcher, not a fault of the strobe: the app shows a message, but no fault window. Only you can arm the strobe again: with the Ready key (R), with a bench arm that you confirm, or with the start of a calibration step. Before you do it, examine the cameras, the zones and the strobe.
- For a fault that the controller reports, the app shows the fault window. It does not arm the strobe until you close that window.
- The watch flashes continue while the gate is closed. This can be all of the arm time: 600 seconds after the last arm or extension, and with automatic extensions up to `auto_limit_s` (3600 seconds as standard).
- During the watch flashes, the lamp IR ON (D8) blinks at the rate of the watch flashes. At 10 flashes per second you can see each blink. A continuous light still shows a fault (section 2.1). Disconnect the USB-C power supply immediately.

**The setup light** (issue #557). The capture app can use the watch flashes as light while a person draws the first tee zone, sets the focus or holds the calibration target. The tee watcher can be off, and a tee zone is not necessary. The rate, the pulse width and the limits of the watch flashes do not change.

**CAUTION: DURING THE SETUP LIGHT A PERSON IS AT THE UNIT WHILE THE STROBE IS ARMED. KEEP 100 MM OR MORE BETWEEN THE EMITTERS AND THE EYES, ALSO WHEN YOU TURN A LENS. KEEP CHILDREN AND ANIMALS AWAY.**

In this list, "the window" is the page "Tee zones" of the app, the page "Camera pictures", the page "Focus of the lenses", or the page "Camera calibration". The pages "Tee zones" and "Camera pictures" make the same request (issues #613 and #623). The pages "Focus of the lenses" (issue #630) and "Camera calibration" (issue #637) make the request of the camera calibration. "The setup preview" is the state of the app from the push of a button of such a page until you leave the page or end the light or the pictures. The page before this push is not "the window": it blocks nothing and stops nothing. The camera calibration is active during the focus step, during the pictures of the board and during their pause.

1. **What gives light.** Only an arm that you start: with the Ready key (R), or with the button of a calibration step ("The arm of a calibration step" below). A window that only asks for the light does not arm the strobe and does not make the arm time longer. The usual rules for the arm time apply: another push of R, or a key or a button of the main window, extends your arm. In an arm that a calibration step started, only R and the Ready button extend it.
2. **What prevents a shot.**
   - In an arm for the light, the ball gate of the firmware (rule R12) is closed before the arm starts, and the app does not open it. A trigger of the radar, of the microphone or of the manual trigger (Ctrl+T) starts no shot. If the controller does not confirm the settings of the ball gate and of the watch flashes, the app does not arm. The app sends no other setting between these settings and the arm command.
   - After the arm, the controller also tells the state of the ball gate. **Only then does the app tell that a trigger starts no shot.** If the controller tells that the closed ball gate is not there (for example because it restarted in the short time before the arm command), the app sends `stop` immediately and tells the reason. If the controller tells nothing about the gate for 4 seconds, the app also sends `stop`. Until the controller confirms that `stop`, a trigger can still start a shot.
   - The app refuses a bench arm while the window has a request, because a bench arm has no ball gate.
   - The window can also ask during an arm of the tee watcher. The ball gate can be open at that time, or an opening can be on its way. **Until the ball gate is closed, a trigger can still start a shot.** The app closes the gate and tells "on" only when the controller confirmed that the gate is closed. Before that, it tells "waiting" and gives this warning. This can take some seconds. If the controller does not answer the command for the opening, the app waits 4.5 seconds before it sends the command to close the gate. If the controller does not answer that command too, the app sends it again until the gate is closed or the arm ends. Do not go to the unit before the app tells "on".
3. **What ends the light.** The end of the arm time, the Stop key, a fault, less than 2 GB of free disk space, a restart of the controller, a lost link, an error in this part of the app, the end of the session, and the end of the request. The request ends when the window lets it go, when the setup preview closes, and when the focus step or the pictures of the board end.
   - If the strobe is still armed for the light, the app sends `stop`. The watch flashes stop when the controller does the `stop`. Until the controller confirms it, the app tells that the strobe possibly still flashes.
   - With a lost link the `stop` cannot go (point 6).
   - If the request came during an arm of the tee watcher and the window lets it go or ends, that arm goes on with its watch flashes. The ball gate can open again for a ball on the tee, but not while the camera calibration is active.
   - The pages "Tee zones" and "Camera pictures" make their request only when you push the button "Stop the strobe, prepare the light" (or "Ask for the light again"). They end the request, and the app sends `stop`, when you push "End the light", when you go to another page, when the app window is made small, and when another window of the app opens or comes to the front (also a question). If the page "Tee zones" asks about zones that are not saved, the request ended before the question shows, and "Stay" does not bring the light back: the page tells "The light ended. R now arms for a shot."
   - "Save tee zones" and "The zones are correct" do not end the light and do not open the ball gate. The strobe stays armed for the light.
   - **A Save in an arm of the tee watcher, with the ball gate closed, can open the gate.** The app looks for the ball in the new zones at once. When the ball is there, a hit starts a shot, without another push of R. The page tells it before the click.
4. **No arm without the light after a request.** The light does not come back by itself: the window must ask again, and you must push R again (or push the button of the calibration step again, which does the two). When a window asked for the light one time, and it has no light request now, the app does not arm and does not extend an arm while that window is active. This applies after the end of the light, after the window let the light go, and after the app refused the request. The app tells the reason. The block ends when the same window asks again and the app accepts it, or when you leave the page or push its "End the light", or when the focus step and the pictures of the board end. If an arm shows during the block, the app sends `stop`.
   - **An arm that is on already.** The button of the pages "Tee zones" and "Camera pictures" always stops it before the request. An arm without a ball gate gets a `stop` in the camera calibration (point 8). If an arm with the ball gate, but without watch flashes, is on when the window asks, the app refuses the request, and this arm goes on. The text of the app tells that a trigger can start a shot: obey it, also if the ball gate is possibly closed. Push Stop, ask for the light again, then push R.
   - **A focus step or a calibration that never asked for the light.** The block of this point does not apply, but point 8 applies: the app arms only with the ball gate.
   - **Pictures with a lamp.** The button "Stop the strobe, use a lamp" of the page "Tee zones" sends `stop` and does not ask for the light. The app does not arm while the page has the cameras. These ways end this state: the button "End the pictures", another page, another window of the app that opens or comes to the front (also a question), the app window made small, and the end of the session. **After each of them, R can arm for a shot again.** If you started to leave the page and stayed, or another window opened, the page tells "The pictures ended. R now arms for a shot." With a lost link this button also operates, but the `stop` cannot go: the strobe possibly flashes until the link is back (the app then sends `stop`) or the arm time ends (point 6). The page tells it.
5. **No light in the pictures.** The app examines the pictures of each camera in an arm for the light. If no camera shows the light of a watch flash for 4 seconds, the app sends `stop`. If only one camera shows no light for 2 seconds, the light stays on, and the app tells which camera is dark. This is not a proof that the strobe is off: other light that changes at the same rate can look like a watch flash.
6. **A lost link, or a crash of the app.** Nothing can send `stop`. The watch flashes of an arm for the light continue with the closed ball gate. They end when the link is back (the app then sends `stop`), or when the arm time ends: 300 seconds after the last push that armed or extended as standard, and never more than 600 seconds after it (the firmware enforces this maximum, rule R5). With a lost link, the app tells that the strobe possibly still flashes. After a crash, do the steps of section 2.5, "If the app stops by itself".
7. **The pictures of the board.** During these pictures, the calibration flashes of section 2.5 also occur, with the limits of that section (rule R14). In an arm that is only for the light of the pages "Tee zones" and "Camera pictures", the app gives no calibration flashes.
8. **No arm without the ball gate in a calibration** (issues #605 and #614). This rule does not need a request for the light. It applies in the camera calibration: during the focus step, during the pictures of the board and their pause, during the calculation, and while the app shows the result. It also applies while the state "session calibration" is active: from its start until you leave the state or until the app finds that the fixture is not there, also after a restart of the app. A person is possibly at the unit in this time. For the camera calibration, the rule ends when you end the calibration (the button "End", or leave the page), or when you arm the strobe again with the ball gate after the pictures of the board (during the calculation or the result). **After such an arm, the rule does not apply any more, also if the result still shows:** if you then switch the tee watcher off and push R, the strobe arms without a ball gate, and a trigger starts a shot. Thus arm the strobe only when no person is at the unit.
   - If the next arm would have no ball gate, the app refuses R and tells the reason. This occurs when there is no tee zone, when the tee watcher is off, or when the controller does not take the settings of the ball gate. Set a tee zone and switch the tee watcher on, or end the calibration (leave the state "session calibration"). Then push R. With firmware that has no ball gate (older than 0.5.0), the only way is to end the calibration.
   - If the strobe is armed without a ball gate when the calibration starts, or if such an arm shows later, the app sends one `stop` and tells the reason. It also stops an arm that the app did not start, because it does not know if that arm has the ball gate. A shot that is in progress at that time can be cut. **Until the controller confirms the `stop`, a trigger can still start a shot.** With a lost link the `stop` cannot go (point 6).
   - An arm of the tee watcher and an arm for the light (also the arm of a calibration step) have the ball gate, and the app does not open it during the calibration. These arms operate as usual: a trigger starts no shot.
   - **What the app does not block: a bench arm** (the page "Settings", section "First power", with its own warning). A bench arm has no ball gate. Do not start a bench arm while a person is at the unit.

**The arm of a calibration step** (issue #614; decision of the owner of 30 December 2026: who starts a calibration does not also have to push Ready). The core of the app has one command that asks for the setup light of a calibration step and arms the strobe, in one action. The points 1 to 8 above apply to it. In the app, three pages arm in this way, each with one button. The page "Focus of the lenses" (issue #630) has "Start the focus step: this arms the strobe" (after a start or an end: "Start it again: this arms the strobe"). The page "Camera calibration" (issue #637) has "Start the pictures: this arms the strobe" (after an end: "Start them again: this arms the strobe"; after a pause or a refused result: "Continue with these pictures: this arms the strobe"). The page "Session calibration" (issue #655) has "Start the calibration: this arms the strobe" (after a start: "Do it again: this arms the strobe"). A script can also send it. A second command does the same for the pictures of the board: it arms, waits until the light is on with the closed ball gate, and then starts the pictures (issue #638). It is the same click, and all the points below apply to it. The page "Camera calibration" sends this command, and the two other pages send the first one.

**CAUTION: THE BUTTON OF A CALIBRATION STEP ARMS THE STROBE. THE FLASHES START IMMEDIATELY AFTER THE CLICK, OR SOME SECONDS AFTER IT (POINT 8 BELOW). BEFORE YOU CLICK, MAKE SURE THAT NO PERSON HAS THE EYES NEARER THAN 100 MM TO THE EMITTERS.**

1. **Who can send it.** Only a button that you click, and whose text tells that it arms the strobe. A window never sends it when it opens, and no timer sends it. The core accepts it only for a step that is active: the focus step, the pictures of the board or their pause, and the session calibration from its start until its calibration frames end. The command that also starts the pictures is itself the start of that step. Not for the setup preview: there you push R.
2. **The ball gate must be closed.** The controller must confirm the settings of the ball gate before the app sends the arm command. If it does not, the app does not arm. After the arm, the controller must tell that the gate is closed. If it does not, the app sends `stop` (point 2 of the list above). With the closed gate, a trigger of the radar, of the microphone or of the manual trigger starts no shot. An arm without watch flashes that is on (an arm without a tee zone, a bench arm) gets a `stop` first. **Until the controller confirms that `stop`, a trigger can still start a shot.** The app tells "waiting" until then. Do not go to the unit before the app tells that the light is on.
3. **What refuses it.** Each reason that also refuses R (for example a fault window that is open, a lost link, less than 2 GB of free disk space, the end of the session), firmware older than 0.5.0 (0.8.0 for the session calibration), cameras that are not in one mode, and, for the pictures of the board and the session calibration, cameras that are not in the stream mode. The focus step can also arm in the trigger mode. Also your Stop: until the controller confirmed it, and for 1 second after it. The app tells the reason and what to do. It keeps nothing for later: you must push the button again. If a new push cannot help in this session (the camera modes or the firmware), the text tells how to go on without the button, and R operates as before, with the rule of point 8 above.
4. **What ends it.** The end of the step (also the end of the focus step while the pictures of the board pause, issue #642), a pause of the pictures of the board, an error of the focus measurement, the end of the calibration frames of the session calibration, a refused start of the pictures or of the session calibration, and all of point 3 of the list above. The app then sends `stop`, also when the setup preview is open and asked for the light: the preview needs its own push of R. If your arm of the tee watcher was on before the step, that arm goes on (point 3 above).
5. **What it never does.** It never opens the ball gate, never makes the arm time longer, and never arms again by itself. **A key or a button of the main window does not extend an arm that a calibration step started**, because it does not show that a person needs this light. Only R and the Ready button extend it. Without them, the strobe is off at the end of the arm time. If you push the button again while the light is on, nothing goes to the controller. After a pause, the button "Continue" is a new click that arms again.
   - The page "Focus of the lenses" ends its step, and the app sends `stop` for the arm of the step, when you push "The focus is set" or "End the focus step", when you go to another page, when the app window is made small, when another window of the app opens or comes to the front (also a question), and at the end of the session. If the core refuses the start, the page also ends the step. If the core does not confirm the end in 3 seconds, the page tells "possibly on", and you cannot start the step again. Keep away from the emitters. Push "End the focus step" again, or push Stop. The page also sends the end again when you leave it. If your arm of the tee watcher was on before the click, that arm goes on: the page tells it before the click, and after the end it tells that the strobe is still armed. Push Stop before you go to the unit.
   - The page "Camera calibration" (issue #637) obeys the same rules. Its click arms the strobe. **When the light of this click is on, the core of the app starts the pictures by itself: the calibration flashes come without one more click.** The first ones come 10 s after that. The page sends one command at the click, and nothing when the light comes (issue #638). Each way out before the light is on also cancels this start. The page ends its step when you push "End without a result" or "End", and in each way that hides the page or puts another window in front, as above. Stop, the end of the arm time and a pause stop the strobe of the step, and the app keeps the pictures. In a pause and after a refused result, a way out of the page also keeps the pictures, and the strobe is off. When you come back, nothing arms: only a new click on "Continue with these pictures: this arms the strobe" does. If the click does not reach the pictures (a lost camera, a lost link, a refusal, no light), the core sends `stop` for the arm of the step (issue #642), also after a pause. The page tells the reason. It tells "possibly on" and permits no new start until the controller confirmed that the strobe is off. An arm of the tee watcher that was on before the click is an exception: it goes on after the refusal. The page then tells "refused, but armed", the strobe is still armed, and a new start is possible. Push Stop before you go to the unit. If you leave the page while "Continue" waits for the light, the page sends Stop. If you push Stop directly after the click, the pictures do not go on. "Calculate now" sends no arm command. When the calculation starts, the core ends the light, and the app sends `stop` for the arm of the step. An arm of the tee watcher that was on before the click goes on, also during the calculation and the result: push Stop before you do other work at the unit. If the core does not confirm the end, the page tells "possibly on", and you cannot start again.
   - The page "Session calibration" (issue #655) obeys the same rules. Its click also locks the ball gate for the fixture (the state "session calibration"). **When the core confirms the light of this click, the calibration frames start by themselves, without one more click** (approximately 2 s). After the pictures, the app sends `stop` for the arm of the step. "End the pictures", and each way that hides the page or puts another window in front, send one `stop` before the pictures are complete, and no result comes. An arm of the tee watcher that was on before the click goes on after complete pictures: push Stop before you go to the fixture. The page tells "off" only when the controller confirmed it, else "possibly on". **The calibration state stays after each of these ends**, because the fixture is on the mat: the ball gate stays locked.
   - **Remove the fixture before you push "Leave calibration state...".** If the fixture is still on the mat, the tee watcher takes one of its balls for a golf ball: when the strobe is armed, the ball gate opens, and a trigger starts a shot (issue #647). The page tells this beside the button and in a question, whose usual answer is "No". The app does not prevent it.
6. **Stop always wins.** If you push Stop at the same time as the button, no arm stays on. If the app waits for the light to start the pictures of the board, Stop also cancels these pictures. The same applies to each other end of the light, to a lost camera, and to 20 seconds without the light: the app sends `stop` for the arm of the step, and gives no calibration flash. In the app, a `stop` never waits for the lock of the controller settings, also not at the end of a session.
7. **A crash of the app, or a lost link:** the same as point 6 of the list above. The watch flashes continue with the closed ball gate, until the link is back or until the arm time ends.
8. **The flashes can start some seconds after the click.** This also applies to R. If the app waits for the answer to a setting of the controller, the arm command goes after it: 1.7 s and 4.2 s after R in two tests with the simulated controller. More than one lost answer makes the time longer. Until then the app tells "Not armed. Arm requested.": **the strobe can arm at any moment.** Do not go to the unit. If you do not want the arm any more, push Stop: it cancels the arm.

The calculation uses the method of section 2.2. It uses the worst-case values. Each flash is 52 microseconds (the hardware limit). The current is 2.9 A (the worst corner), and the emitter is the brightest part (30 % more radiation than the typical value). The file `hardware/timing-strobe-board/generator/eye_safety_revJ.py` gives the calculation (the lines "watch flashes"). The value for 40 flashes per second is only for comparison. The firmware does not permit it.

| Watch flashes | Cornea at 100 mm | Part of the exposure of the failure condition | Distance for 100 W/m2 (limit for a long exposure) | Retina, long exposure |
| --- | --- | --- | --- | --- |
| 9.5 per second (the setting of the capture app) | 1.6 W/m2 of 100 W/m2 (1.6 %) | Approximately 3 % | 13 mm | 0.11 % of the limit |
| 10 per second (the firmware limit) | 1.7 W/m2 of 100 W/m2 (1.7 %) | Approximately 3 % | 13 mm | 0.12 % of the limit |
| 40 per second (comparison) | 6.9 W/m2 of 100 W/m2 (6.9 %) | Approximately 11 % | 26 mm | 0.46 % of the limit |

- The limits in the table are the limits for a long exposure (more than 1000 seconds for the cornea, more than 10 seconds for the retina). Thus the time of the watch flashes does not change the result.
- Keep the rules of section 2: 100 mm or more between the emitters and the eyes of persons and animals, and 77 mm for the failure condition (section 2.1).
- The failure condition (section 2.1) stays the worst case. The distance of 77 mm does not change.
- The watch flashes add to the flashes of the shots. One flash sequence has a maximum of 16 flashes. The shots give a maximum of 32 flashes in each 500 milliseconds (rule R15, firmware 0.10.0). The firmware does not give watch flashes during a shot. The sum stays much less than the failure condition. Section 2.4 gives the sum for a shot pattern of 7 flashes, and section 2.6 gives it for the limit of rule R15.
- No person measured the radiation.

### 2.4 Shot pattern of 7 or 8 flashes

[The camera geometry study](../software/docs/camera-geometry-study.md), section 7, recommends 7 flashes for each shot, 2000 microseconds apart. This section gives the exposure calculation for that pattern. The calculation was done on 10 December 2026.

The calculation uses the method and the worst-case values of section 2.2: a current of 2.9 A (the worst corner) and the brightest part (30 % more radiation than the typical value). The file `hardware/timing-strobe-board/generator/eye_safety_shot_pattern.py` gives the calculation. It examines one flash, the 7 flashes of one shot together, and shots that repeat with the watch flashes of section 2.3 between them. For shots that repeat, it examines each time interval from 10 microseconds to 1000 seconds.

One shot of 7 flashes:

| Flash time | Distance | Retina, one flash | Retina, the 7 flashes together (12 milliseconds) | Cornea, the 7 flashes together |
| --- | --- | --- | --- | --- |
| 12 microseconds (the firmware default) | 100 mm | 1.5 % of the limit | 0.06 % of the limit | 0.005 % of the limit |
| 24 microseconds | 100 mm | 1.8 % | 0.12 % | 0.009 % |
| 40 microseconds (the firmware limit) | 100 mm | 2.1 % | 0.20 % | 0.016 % |
| 52 microseconds (the hardware limit) | 100 mm | 2.2 % | 0.26 % | 0.020 % |
| 52 microseconds (the hardware limit) | 77 mm | 2.9 % | 0.34 % | 0.034 % |

Shots that repeat, each flash at the hardware limit of 52 microseconds, with 10 watch flashes per second between the shots:

| Shots | Cornea at 100 mm, long exposure | Part of the exposure of the failure condition | Distance for 100 W/m2 | Retina, largest result of all time intervals at 100 mm |
| --- | --- | --- | --- | --- |
| No shots, watch flashes only (section 2.3) | 1.7 W/m2 of 100 W/m2 | Approximately 3 % | 13 mm | 2.2 % (one flash) |
| One shot each 10 seconds | 1.8 W/m2 | Approximately 3 % | 14 mm | 2.2 % (one flash) |
| One shot each second | 2.9 W/m2 | Approximately 5 % | 17 mm | 2.2 % (one flash) |
| 2 shots each second (the default lock-out of 500 milliseconds) | 4.1 W/m2 | Approximately 7 % | 20 mm | 2.2 % (one flash) |
| 10 shots each second (a bound: lock-out 0 and triggers without a stop) | 13.8 W/m2 | Approximately 23 % | 37 mm | 2.2 % (one flash) |

Firmware 0.10.0 does not permit the last row: rule R15 permits a maximum of 64 shot flashes each second (section 2.6). The row stays as a bound for the earlier versions.

- The pattern of 7 flashes stays much less than the limits at 100 mm and at 77 mm.
- One flash stays the largest result for the retina. The 7 flashes together give less than one flash, because the limit increases with the time.
- IEC 62471:2006 has no correction for a sequence of pulses. The laser standard has one: the limit of one pulse multiplied by the number of pulses to the power -0.25 (not less than 0.2). This is a check only. With this correction, one flash of 52 microseconds in one shot of 7 flashes gives 3.6 % of the limit at 100 mm and 4.6 % at 77 mm. With all the flashes of 10 seconds (one shot each 10 seconds and 10 watch flashes per second, 107 flashes) it gives 7.1 % at 100 mm and 9.2 % at 77 mm. With the bound of 10 shots each second (801 flashes) it gives 11 % at 100 mm and 14 % at 77 mm.
- An independent reviewer did the calculation again from the inputs on 10 December 2026 and got the same results for the radiation. The reviewer did not examine the inputs: the radiation of the brightest part, the dimension of the source and the assumption that the radiation increases in proportion to the current.
- The failure condition (section 2.1) stays the worst case. The distance of 77 mm does not change. The rule of 100 mm (section 2) does not change.
- With flashes of 12 microseconds and one shot each 10 seconds, the shots add approximately 0.02 W/m2 to the watch flashes at 100 mm.
- The emitter has a rating of 3 A for pulses of 100 microseconds at a duty cycle of 10 %. The pattern has a duty cycle of 0.6 % with flashes of 12 microseconds and 2.6 % with flashes of 52 microseconds.
- The owner permits a maximum of 8 flashes (10 December 2026). The same file gives the results for 8 flashes that are 1500, 1750 or 2000 microseconds apart, with flashes of 52 microseconds. At 100 mm: one flash stays the largest result for the retina (2.2 %), the 8 flashes together give 0.26 % to 0.33 %, and one shot each 10 seconds with the watch flashes gives 1.9 W/m2 at the cornea. With flashes of 12 microseconds, flash 8 has 94 % of the current of flash 1 (worst case 93 %). The conclusions of this section are the same for these patterns.
- The firmware from version 0.6.1 to the present version 0.16.0 has the default pattern of 8 flashes, 1750 microseconds apart, 12 microseconds wide (owner decision of 12 December 2026: test this pattern first). This pattern is in the range of this section. The firmware limits for one sequence (16 flashes, 401 microseconds or more apart) do not change: a person who sets a pattern outside the range of this section must do the calculation again.
- From firmware 0.15.0, a shot that the radar starts has 4 club flashes before the ball flashes by default (issue #625): 12 flashes or fewer. Section 2.6 contains this pattern (32 flashes, 440 microseconds apart). The same file with 12 flashes that are 1750 microseconds apart (the shortest period of the firmware table up to version 0.15.1, where only the club flashes have it; firmware 0.16.0 has 1500 microseconds for a full swing, see the point about that row below), at 100 mm: with flashes of 52 microseconds, one flash stays the largest result for the retina (2.2 %), and one shot each 10 seconds with the watch flashes gives 1.9 W/m2 at the cornea. With flashes of 12 microseconds and the bank at 14.5 V, the bank voltage after the shot is 13.65 V (worst case 13.30 V). No rule and no limit changes.
- **The patterns of the firmware table (`club_auto`), firmware 0.15.1 (issue #643).** The radar speed selects one of these patterns for the ball flashes. Firmware 0.16.0 has the same patterns and one more: 8 flashes, 1500 microseconds apart (the point about that row is below). Each one has 8 flashes or fewer, 1500 microseconds or more apart, thus it is in the range of this section. The same file gives the results (31 December 2026), at 100 mm, for the ball flashes of one shot:

| Pattern | Light-on time, 12 / 40 / 52 microseconds | Duty cycle, 12 / 52 microseconds (rating: 10 %) | Retina, one flash of 52 microseconds | Retina, the flashes together, 52 microseconds | Cornea, the flashes together, 52 microseconds | Current of the last flash, 12 microseconds | Bank voltage after the shot, 12 microseconds |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 8 flashes, 8500 microseconds apart | 96 / 320 / 416 microseconds | 0.14 % / 0.61 % | 2.2 % | 0.09 % | 0.015 % | 96 % (worst case 95 %) | 14.1 V (worst case 14.0 V) |
| 7 flashes, 4400 microseconds apart | 84 / 280 / 364 microseconds | 0.27 % / 1.18 % | 2.2 % | 0.14 % | 0.017 % | 95 % (worst case 95 %) | 14.0 V (worst case 13.9 V) |
| 8 flashes, 3500 microseconds apart | 96 / 320 / 416 microseconds | 0.34 % / 1.49 % | 2.2 % | 0.17 % | 0.019 % | 95 % (worst case 94 %) | 13.95 V (worst case 13.7 V) |
| 8 flashes, 2000 microseconds apart | 96 / 320 / 416 microseconds | 0.60 % / 2.60 % | 2.2 % | 0.26 % | 0.022 % | 94 % (worst case 93 %) | 13.9 V (worst case 13.7 V) |

- For these patterns, one shot each 10 seconds with the watch flashes gives 1.8 W/m2 to 1.9 W/m2 at the cornea at 100 mm (flashes of 52 microseconds), and 2 shots each second give 4.1 W/m2 to 4.5 W/m2, of 100 W/m2. With the 4 club flashes, a shot has 12 flashes or fewer: the point above gives this case for the shortest period of firmware 0.15.1, and the point about the row of 1500 microseconds gives it for firmware 0.16.0. No rule and no limit changes.
- **The row of 3500 microseconds with its 4 club flashes** is a train of 12 flashes, 3500 microseconds apart (38.5 milliseconds). The same file (`12 3500`), at 100 mm, with flashes of 52 microseconds: one flash stays the largest result for the retina (2.2 %), the 12 flashes together give 0.19 % for the retina and 0.026 % for the cornea. One shot each 10 seconds with the watch flashes gives 1.9 W/m2 at the cornea, and 2 shots each second give 5.9 W/m2, of 100 W/m2. The duty cycle is 0.34 % with flashes of 12 microseconds and 1.5 % with flashes of 52 microseconds (rating: 10 %). With flashes of 12 microseconds and the bank at 14.5 V, the bank voltage after the shot is 13.77 V (worst case 13.51 V); with the bank at the lowest voltage that permits an arm (13.0 V) it is 12.30 V, thus more than 12.0 V. With flashes of 40 microseconds (the firmware limit) the worst case is 11.6 V, and the voltage is below 12.0 V for 9 milliseconds (40 milliseconds from 13.0 V): the low-voltage fault needs more than 1 second.
- The rules of the firmware for this shot: the planned gap between two flashes is 3460 microseconds or more (rule R3: 400 or more). No sequence has more than 8 flashes or is longer than 25 milliseconds (rule R4: 16 or fewer, 500 milliseconds or less). A microphone edge can start the ball flashes 420 microseconds or more after a club flash: the shot is then shorter (35.4 milliseconds), but the cases of 12 flashes 1750 microseconds apart (19.3 milliseconds) and, from firmware 0.16.0, 1500 microseconds apart (16.5 milliseconds) are worse. The shot has 12 shot flashes, and two shots have 24 (rule R15: 32 or fewer in each 500 milliseconds).
- A review agent (not a person) did the calculation for the patterns of 8500, 4400, 2800 and 2000 microseconds again on 31 December 2026, with the file and with its own calculation. All values agree. The row of 3500 microseconds came after that review: it has no independent repeat, but each of its values is between those of the rows of 4400 and 2000 microseconds.
- **The row of 1500 microseconds of firmware 0.16.0 with its 4 club flashes (full swings, issue #690)** is a train of 12 flashes, 1500 microseconds apart (16.5 milliseconds). The 8 ball flashes alone are in the range of this section. The same file (`12 1500`), at 100 mm, with flashes of 52 microseconds: one flash stays the largest result for the retina (2.2 %), and the 12 flashes together give 0.35 % for the retina and 0.032 % for the cornea. At 77 mm the values are 2.9 %, 0.45 % and 0.054 %. One shot each 10 seconds with the watch flashes gives 1.9 W/m2 at the cornea at 100 mm, and 2 shots each second give 5.9 W/m2, of 100 W/m2. The duty cycle is 0.80 % with flashes of 12 microseconds and 3.5 % with flashes of 52 microseconds (rating: 10 %). With flashes of 12 microseconds and the bank at 14.5 V, the bank voltage after the shot is 13.63 V (worst case 13.27 V); with the bank at the lowest voltage that permits an arm (13.0 V) it is 12.13 V, thus more than 12.0 V. With flashes of 40 microseconds (the firmware limit) the worst case is 10.91 V, and the voltage is below 12.0 V for 20 milliseconds (51 milliseconds from 13.0 V): the low-voltage fault needs more than 1 second.
- The rules of the firmware for this shot: the planned gap between two flashes is 1460 microseconds or more (rule R3: 400 or more). No sequence has more than 8 flashes, and the 8 ball flashes take 10.5 milliseconds. A microphone edge can start the ball flashes 420 microseconds or more after a club flash: the shot is then approximately 1 millisecond shorter. The pattern of section 2.6 (32 flashes, 440 microseconds apart) contains this case. The speed limits of the other rows also changed in firmware 0.16.0, but not their patterns.
- A build agent did the calculation for the row of 1500 microseconds on 2 January 2027. It was repeated by a review agent and by the main session, not by a person. All values agree. The review agent used the file and its own calculation.
- A pattern with more than 8 flashes, or with less than 1500 microseconds between the flashes, needs the calculation again. The command `python3 eye_safety_shot_pattern.py <count> <period_us>` does it.
- The calibration flashes of the session calibration are not in this section. Section 2.5 gives their calculation.
- No person measured the radiation.

The capacitor bank can supply the pattern. The same file gives the calculation.

| Flash time | Current of flash 7 (flash 1 = 100 %) | Bank voltage after the shot | Time until the bank is 0.1 V from full |
| --- | --- | --- | --- |
| 12 microseconds | 95 % (worst case 94 %) | 14.0 V (worst case 13.7 V) | Approximately 0.11 s |
| 24 microseconds | 90 % (worst case 88 %) | 13.5 V (worst case 13.0 V) | Approximately 0.16 s |
| 40 microseconds (the firmware limit) | 84 % (worst case 81 %) | 12.8 V (worst case 12.1 V) | Approximately 0.19 s |
| 52 microseconds (the hardware limit) | 79 % (worst case 76 %) | 12.4 V (worst case 11.6 V) | Approximately 0.21 s |

- The worst case is a bank of 1600 microfarad (20 % less than the nominal value) and a string current of 2.9 A.
- With flashes of 12 microseconds, the bank voltage stays above 12.0 V, also when the bank starts at the lowest voltage that permits an arm (13.0 V). With flashes of 24 microseconds or more, the bank voltage can be less than 12.0 V for a maximum of approximately 40 milliseconds after a shot. The low-voltage fault of the firmware needs less than 12.0 V for more than 1 second. Thus one shot does not cause this fault.
- The independent reviewer used a different model for the worst case and got a lower current for flash 7: 93 % with flashes of 12 microseconds and 78 % with flashes of 40 microseconds. The two models agree in 4 %.
- The last image of a shot gets less light than the first image: 5 % less with flashes of 12 microseconds. The analysis must permit this difference.
- The numbers use a model of the current against the bank voltage. The model gives the two values of [the specifications](../hardware/docs/specifications.md), section 3.3, to 1 %. No person measured the current.

### 2.5 Calibration flashes of the session calibration

Firmware 0.8.0 and later can give calibration frames for the session calibration with the [calibration fixture](../software/docs/calibration-fixture-spec.md). A calibration frame is one exposure of the cameras with a sequence of flashes (the calibration flashes). The calculation was done on 24 December 2026. The results for more shots were added on 25 December 2026.

**CAUTION: A PERSON IS NEAR THE UNIT DURING THE SESSION CALIBRATION. THIS PERSON POINTS THE FIXTURE, WHICH IS 0.5 M TO 0.7 M FROM THE UNIT. POINT THE FIXTURE BEFORE YOU ARM THE STROBE. KEEP CHILDREN AND ANIMALS AWAY FROM THE UNIT DURING THE SESSION CALIBRATION.**

The calibration flashes do not change the distances: 100 mm or more between the emitters and the eyes of persons and animals, and 77 mm for the failure condition (section 2.1). Point the fixture before you arm the strobe (with R, or with the start of the session calibration, section 2.3: its flashes start immediately after the click). While the state "session calibration" is active, the app arms only with the ball gate. Then go to the computer. Do not put your head between the unit and the fixture.

**The camera calibration** (issue #528) uses the same calibration flashes. One pose of the target is two calibration frames, with 4 flashes each (issue #541). By the time, a pose comes each 8 seconds or more. If a user or a script starts the cycle again and again, the time between two calibration frames can be shorter. The limit of rule R14 in the firmware (16 calibration frames in each 60 seconds) is the protection. The watch flashes of section 2.3 occur between them. A person holds the calibration target in front of the unit while the strobe is armed. This person also turns the lenses in the optional focus step.

**The app counts too** (issue #558). The app counts the calibration frames of the last 60 seconds, also those of a session calibration and those that the controller tells. It starts a pose only if the limit has room for the two calibration frames. Else it waits, tells "The strobe reached its limit of 16 flash sequences in 60 s. The app continues by itself.", and goes on without a key. This is not the protection: the count of the firmware does not depend on it.

**The automatic picture** (issue #558). The core of the app has a second mode for the pictures: the app starts the two calibration frames of a pose by itself when the board is in its place and almost still (the rule is below). The page "Camera calibration" uses this mode when "Take each picture" is "When the board is in the box and still" (issue #665). This is the selection when the app starts. The other selection is "By the time". You select it before the click, and the selection does not arm. The warning above the button tells that the flashes possibly come without a countdown. These rules apply:

- The mode never arms the strobe and never extends the arm time. The calibration frames come only while the pictures of the board run, with the closed ball gate. `ArmAndStartBoardCapture` starts the pictures only after the light of the watch flashes is confirmed. `StartBoardCapture` starts them in an arm that is there already and does not examine this light, as by the time: if the watch flashes do not operate, the app does not see the board, and the clock starts the calibration frames after approximately 20 seconds (the last item of this list). They do not come in a pause, in the calculation, after the end, after Stop, after a fault, or after the camera or the link is lost.
- **The flashes come without a countdown.** The board does not have to stop. The app takes it as still if it moved less than 12 pixels in 0.4 seconds or more. Thus the flashes can also start while a person still moves the board slowly: below approximately 30 pixels each second, which is 12 mm each second at 0.55 m. The first ones can come immediately when the 10 seconds of "GO TO THE UNIT" end, if the board is still at that time: 0.05 to 0.1 seconds after it, measured with the simulated controller. The page tells this during the count, and it shows "HOLD STILL" with the count when the board is still. Later they can start 0.4 seconds after a quick movement ends. In the mode by the time, the app tells "Hold the board still" 1.5 seconds before them. The watch flashes operate before, between and after the calibration frames in the two modes, thus the distances of this section do not change: keep 100 mm or more between the emitters and the eyes for all of the time.
- **A board that is not in its place also starts them.** If the board is still for 3 seconds at another place, and the picture helps the calibration, the app takes it. Before this, the page can show "MOVE TO THE BOX", and "HOLD STILL" possibly shows for only a short time (0.1 seconds) before the flashes. Do not think that no flashes come while the board is outside the box.
- There are 6 seconds or more from the start of a pose to the start of the next one of the same pictures (a new start of the pictures does not wait for this time), and never more than 8 poses (16 calibration frames) in 60 seconds. The calculation of this section is for this limit.
- If no automatic picture came for 20 seconds, the app tells it and takes one picture by the clock, 1.5 seconds later. This also occurs when nobody holds the board. Thus the calibration frames go on until the pictures are enough, until you push Stop (Esc), or until the arm time ends, as by the time.

**CAUTION: DURING THE CAMERA CALIBRATION, HOLD THE CALIBRATION TARGET 0.3 M OR MORE FROM THE UNIT. KEEP 100 MM OR MORE BETWEEN THE EMITTERS AND THE EYES, ALSO WHEN YOU TURN A LENS. DO NOT PUT YOUR HEAD BETWEEN THE CALIBRATION TARGET AND THE UNIT. KEEP CHILDREN AND ANIMALS AWAY.**

The calculation of this section includes this use: the quantity of calibration frames is below the limit of rule R14, and the calculation is for that limit with 10 watch flashes per second.

The app keeps the ball gate closed during the camera calibration, also during the calculation and after its result. The gate can open again only when the user ends the procedure, leaves the page "Camera calibration" (but not during a pause: then the app keeps the pictures and the closed gate, and it refuses R until "End without a result" or the end of the session), or arms the strobe again. Push Stop (Esc) or "End" after the result, before you do other work at the unit.

**If the app stops by itself (a crash) during the camera calibration,** nothing sends `stop`. The strobe stays armed, and the watch flashes continue until the arm time ends: 300 seconds after the last arm or extension as standard, and never more than 600 seconds. The firmware gives no more calibration frames, because only the app asks for them. The ball gate stays closed. The watch flashes stay inside the limits of this section and of section 2.3. If the display stops or the window goes away while you are at the unit:

1. Step back from the unit. Keep 100 mm or more between the emitters and the eyes.
2. Disconnect the USB-C power supply of the board, or wait 10 minutes: the arm time is then at its end. A dark lamp IR ON (D8) is no proof that the emitters are off (section 2.1). You can also start the app and a session again: the app sends `stop` at the start of each session.
3. If the lamp IR ON (D8) gives a continuous light, disconnect the USB-C power supply immediately (section 2.1).

The rules of the firmware:

- The firmware gives calibration flashes only after the user arms the strobe (in the capture app: with key R, or with the start of a calibration step, section 2.3). The command for the calibration frames never arms the strobe and never extends the arm time.
- The firmware gives calibration flashes only in a normal arm. It does not give them in bench arm or when the strobe is disarmed.
- The ball gate stays closed during the calibration frames. Thus a trigger does not start a shot.
- One command gives a maximum of 8 calibration frames.
- There are 250 milliseconds or more between two calibration frames (rule R14); the command plans them 255 milliseconds apart. This is the time from the start of one flash sequence to the start of the next.
- There is a maximum of 16 calibration frames in each 60 seconds (rule R14). The strobe module enforces the two limits of rule R14 itself. The settings cannot change them. `stop` and a new arm do not clear the count of the 60 seconds. Only a restart of the controller clears it. After a restart, the user must arm the strobe again.
- One calibration frame has a maximum of 16 flashes, with 400 microseconds or more from the end of one flash to the start of the next. The default is 8 flashes of 40 microseconds, 1500 microseconds apart.
- Each calibration flash is 40 microseconds or less. The hardware stops a flash after a maximum of 52 microseconds.
- No new calibration frame starts after `stop`, `disarm`, a fault or the end of the arm time. But a calibration sequence that runs goes to its end. With the default pattern, a sequence takes 10.5 milliseconds. The longest sequence that the firmware permits takes 500 milliseconds. A shot sequence does the same (issue #192 is the open decision about it). The exposure stays inside the calculation, because this sequence is one of the sequences that the calculation counts.
- During the calibration frames, the lamp IR ON (D8) blinks approximately 4 times per second. A continuous light still shows a fault (section 2.1). Disconnect the USB-C power supply immediately.

The calculation uses the method and the worst-case values of section 2.2: a current of 2.9 A (the worst corner) for each flash, and the brightest part (30 % more radiation than the typical value). The bank voltage decreases during a frame and the current decreases with it, but the calculation of the radiation does not use this decrease. The file `hardware/timing-strobe-board/generator/eye_safety_shot_pattern.py` gives the calculation. The command is `python3 eye_safety_shot_pattern.py cal <count> <width_us> <period_us>`.

The limits in this section are the limits for the eye. This section does not examine the skin. Sections 2.2 to 2.4 also do not examine it.

The calculation examines the default and the largest exposure that the firmware permits for the calibration flashes: 16 flashes in each frame. The shortest period for flashes of 40 microseconds is 440 microseconds.

One calibration frame, each flash at the hardware limit of 52 microseconds:

| Flashes in one frame | Distance | Retina, one flash | Retina, the flashes of one frame together | Cornea, the flashes of one frame together |
| --- | --- | --- | --- | --- |
| 8, 1500 microseconds apart (the default) | 100 mm | 2.2 % of the limit | 0.33 % of the limit | 0.024 % of the limit |
| 8, 1500 microseconds apart (the default) | 77 mm | 2.9 % | 0.42 % | 0.040 % |
| 16, 1500 microseconds apart | 100 mm | 2.2 % | 0.37 % | 0.039 % |
| 16, 1500 microseconds apart | 77 mm | 2.9 % | 0.48 % | 0.067 % |
| 16, 800 microseconds apart | 100 mm | 2.2 % | 0.59 % | 0.046 % |
| 16, 800 microseconds apart | 77 mm | 2.9 % | 0.77 % | 0.078 % |
| 16, 440 microseconds apart (the firmware limit) | 100 mm | 2.2 % | 0.92 % | 0.054 % |
| 16, 440 microseconds apart (the firmware limit) | 77 mm | 2.9 % | 1.20 % | 0.090 % |

- With flashes of 40 microseconds, the default gives 2.1 % for one flash, 0.25 % for the retina and 0.018 % for the cornea at 100 mm. At 77 mm it gives 2.7 %, 0.33 % and 0.031 %.
- The 8 frames of one command together (1.8 seconds) give 0.12 % of the limit for the retina and 0.11 % of the limit for the cornea at 100 mm, with 16 flashes of 52 microseconds in each frame. At 77 mm they give 0.15 % and 0.18 %.
- The 16 frames in the shortest time that rule R14 permits (3.76 seconds) give 0.13 % of the limit for the retina and 0.18 % of the limit for the cornea at 100 mm. At 77 mm they give 0.17 % and 0.30 %.
- The same 16 frames as a mean of 60 seconds give 0.05 % of the limit for the retina and 0.09 % of the limit for the cornea at 100 mm. At 77 mm they give 0.06 % and 0.15 %.

Calibration frames that repeat, each flash at the hardware limit of 52 microseconds. The calculation adds 10 watch flashes per second (section 2.3) and one shot of 8 flashes each 10 seconds. **The firmware does not enforce this rate of the shots:** the results for more shots are in the subsequent table. The calculation adds the watch flashes and the shots also during the calibration frames, when the firmware does not give them. The calculation examines each time interval from 10 microseconds to 1000 seconds.

| Calibration frames | Distance | Cornea, long exposure | Part of the exposure of the failure condition | Distance for 100 W/m2 | Retina, largest result of all time intervals |
| --- | --- | --- | --- | --- | --- |
| 16 in each 60 seconds, 8 flashes (the default) | 100 mm | 2.2 W/m2 of 100 W/m2 | Approximately 4 % | 15 mm | 2.2 % (one flash) |
| 16 in each 60 seconds, 8 flashes (the default) | 77 mm | 3.8 W/m2 | Approximately 4 % | 15 mm | 2.9 % (one flash) |
| 16 in each 60 seconds, 16 flashes (the limit of the firmware for calibration frames) | 100 mm | 2.6 W/m2 | Approximately 4 % | 16 mm | 2.2 % (one flash) |
| 16 in each 60 seconds, 16 flashes (the limit of the firmware for calibration frames) | 77 mm | 4.4 W/m2 | Approximately 4 % | 16 mm | 2.9 % (one flash) |
| 4 per second without a stop, 8 flashes (a firmware fault) | 100 mm | 7.4 W/m2 | Approximately 12 % | 27 mm | 2.2 % (one flash) |
| 4 per second without a stop, 8 flashes (a firmware fault) | 77 mm | 12.4 W/m2 | Approximately 12 % | 27 mm | 2.9 % (one flash) |
| 4 per second without a stop, 16 flashes (a firmware fault) | 100 mm | 12.9 W/m2 | Approximately 21 % | 36 mm | 2.2 % (one flash) |
| 4 per second without a stop, 16 flashes (a firmware fault) | 77 mm | 21.7 W/m2 | Approximately 21 % | 36 mm | 2.9 % (one flash) |

More shots. Before and after the calibration frames, the firmware can give more than one shot each 10 seconds. The default lock-out (500 milliseconds) permits 2 shots each second. The lock-out can be 0, and one flash sequence can have 16 flashes. From firmware 0.10.0, rule R15 permits a maximum of 32 shot flashes in each 500 milliseconds (section 2.6). The shot rows of section 2.4 give the results for more shots without calibration frames. This table gives them with the calibration frames (16 flashes in each frame, 440 microseconds apart) and 10 watch flashes per second, each flash at the hardware limit of 52 microseconds. The shots of 16 flashes have 440 microseconds between the starts of the flashes.

| Calibration frames | Shots | Cornea, long exposure, at 100 mm | Cornea, long exposure, at 77 mm | Part of the exposure of the failure condition | Distance for 100 W/m2 | Retina, largest result at 100 mm and at 77 mm |
| --- | --- | --- | --- | --- | --- | --- |
| 16 in each 60 seconds | One shot of 8 flashes each 10 seconds (the case of the table above) | 2.6 W/m2 of 100 W/m2 | 4.4 W/m2 of 100 W/m2 | Approximately 4 % | 16 mm | 2.2 % and 2.9 % (one flash) |
| 16 in each 60 seconds | 2 shots of 8 flashes each second (the default lock-out) | 5.2 W/m2 | 8.8 W/m2 | Approximately 9 % | 23 mm | 2.2 % and 2.9 % (one flash) |
| 16 in each 60 seconds | 2 shots of 16 flashes each second | 8.0 W/m2 | 13.4 W/m2 | Approximately 13 % | 28 mm | 2.2 % and 2.9 % (one flash) |
| 16 in each 60 seconds | 10 shots of 8 flashes each second (a bound: lock-out 0 and triggers without a stop) | 16.2 W/m2 | 27.3 W/m2 | Approximately 27 % | 40 mm | 2.2 % and 2.9 % (one flash) |
| 16 in each 60 seconds | 10 shots of 16 flashes each second (a bound: lock-out 0 and triggers without a stop) | 30.0 W/m2 | 50.5 W/m2 | Approximately 50 % | 55 mm | 2.2 % and 2.9 % (one flash) |
| 4 per second without a stop (a firmware fault) | 2 shots of 8 flashes each second | 15.5 W/m2 | 26.1 W/m2 | Approximately 26 % | 39 mm | 2.2 % and 2.9 % (one flash) |
| 4 per second without a stop (a firmware fault) | 10 shots of 16 flashes each second (a bound: lock-out 0 and triggers without a stop) | 40.2 W/m2 | 67.8 W/m2 | Approximately 67 % | 63 mm | 2.7 % and 3.4 % (13 seconds) |

- The rows with 10 shots each second have 80 or 160 shot flashes each second. Firmware 0.10.0 does not permit them: rule R15 permits 64. They stay as a bound for the earlier versions.
- In each of these cases, the long exposure of the cornea at 100 mm and at 77 mm is less than 100 W/m2, and the distance for 100 W/m2 is less than 77 mm. The failure condition (section 2.1) thus stays the worst case. This is the reason why the calibration flashes do not change the distances.
- The calculation does not examine more than 10 shots each second. The bound for more flashes is section 2.1: flashes without a stop at the maximum rate give approximately 90 % of the exposure of the failure condition.
- With one shot each 10 seconds and the calibration frames at the limit of the firmware, the largest result of all the limits is 2.6 % at 100 mm and 4.4 % at 77 mm. With 2 shots of 8 flashes each second it is 5.2 % and 8.8 %. With the bound of 10 shots of 16 flashes each second it is 30.0 % and 50.5 %, and with the firmware fault in addition 40.2 % and 67.8 %. In each case the largest result is the cornea in a long exposure.
- One flash stays the largest result for the retina, except in the last row of the table (2.7 % at 100 mm and 3.4 % at 77 mm, in 13 seconds).
- The result of a long exposure is the same for 440, 800 and 1500 microseconds between the flashes.
- The rows "without a stop" are for a failure of the limit of 16 frames in each 60 seconds. The distance for 100 W/m2 is then 36 mm with one shot each 10 seconds, and 63 mm with the largest number of shots in the table. These are less than the 77 mm of the failure condition.
- These rows assume that the other limits stay correct: 250 milliseconds between the frames and 16 flashes in each frame. If a firmware fault removes both parts of rule R14, the bound is section 2.1: flashes without a stop at the maximum rate give approximately 90 % of the exposure of the failure condition. Thus the distance of 77 mm still covers this fault.
- The failure condition (section 2.1) stays the worst case. The distance of 77 mm does not change. The rule of 100 mm (section 2) does not change.
- The check with the correction of the laser standard (section 2.4), with flashes of 52 microseconds: one flash in one frame of 8 flashes gives 3.7 % of the limit at 100 mm and 4.8 % at 77 mm. In one frame of 16 flashes it gives 4.4 % and 5.7 %. With all the flashes of 10 seconds, the calibration frames at the limit of the firmware and one shot each 10 seconds (364 flashes) it gives 9.6 % and 12.5 %. With more shots or with the frames without a stop it gives a maximum of 11 % and 14 %, because the correction is not less than 0.2.
- The emitter has a rating of 3 A for pulses of 100 microseconds at a duty cycle of 10 %. The default pattern has a duty cycle of 2.7 % with flashes of 40 microseconds and 3.5 % with flashes of 52 microseconds.
- **The shortest period of 440 microseconds is outside the rating of the emitter if each flash is 52 microseconds: the duty cycle is then 11.8 %.** This needs a fault that makes each flash longer than the firmware limit. With flashes of 40 microseconds, the duty cycle is 9.1 %, which is inside the rating. With 520 microseconds or more between the starts of the flashes, the duty cycle is 10 % or less also with flashes of 52 microseconds.
- The calculation is not a measurement. No person measured the radiation.
- The calibration flashes ran on a board of revision N on 28 December 2026 (issue #527): 64 of 64 calibration flashes with `camera_sync` `delay`. The bank voltage was 13.75 V to 14.83 V during the command.
- The calculation covers the limits that the firmware enforces for the calibration flashes. The settings cannot go outside them. A change of these limits in the firmware needs the calculation again.
- A review agent (not a person) did the calculation again from the inputs on 25 December 2026, with its own code, and got the same numbers for the radiation. It did not examine the inputs: the radiation of the brightest part, the dimension of the source, the assumption that the radiation increases in proportion to the current, and the current of 2.9 A of the worst corner. It found that one sentence was wrong: the text said that one shot each 10 seconds is more than the firmware can give. This section was then corrected, and the table with more shots was added.

The capacitor bank and the calibration flashes, with flashes of 40 microseconds. The same file gives the calculation.

| Flashes in one frame | Current of the last flash (flash 1 = 100 %) | Bank voltage after the frame | Time below 12.0 V | Time until the bank is 0.1 V from full |
| --- | --- | --- | --- | --- |
| 8, 1500 microseconds apart (the default) | 81 % (worst case 77 %) | 12.5 V (worst case 11.7 V) | 0 ms (worst case 6 ms) | Approximately 0.20 s |
| 16, 800 microseconds apart | 64 % (worst case 58 %) | 11.0 V (worst case 9.8 V) | 27 ms (worst case 42 ms) | Approximately 0.24 s |
| 16, 440 microseconds apart (the firmware limit) | 63 % (worst case 56 %) | 10.9 V (worst case 9.6 V) | 28 ms (worst case 41 ms) | Approximately 0.25 s |

- The worst case is the worst case of section 2.4: a bank of 1600 microfarad and a string current of 2.9 A.
- With 250 milliseconds from frame to frame, the bank is almost full before each frame. Before frame 8 the voltage is 14.4 V with each of these patterns (14.5 V is full), and flash 1 has 99 % of the current of flash 1 in frame 1. Thus the frames of one command have almost the same light.
- With 16 flashes, the last flash gives much less light than the first flash. More flashes thus do not increase the light of a frame in proportion.
- The low-voltage fault of the firmware needs less than 12.0 V for more than 1 second. The patterns of the table do not cause this fault, also when the bank starts at the lowest voltage that permits an arm (13.0 V): the longest time is then 76 milliseconds.
- Extreme combinations can cause this fault. They need a bank that charges to approximately 13 V only, together with a sequence that is almost as long as the time between the frames (16 flashes, approximately 16 milliseconds apart). The command `python3 eye_safety_shot_pattern.py cal scan` examines the patterns that the firmware permits, with 13.0 V, flashes of 40 microseconds and steps of 10 microseconds:
  - With a string current of 2.46 A (typical), the longest time below 12.0 V is 0.12 s. No pattern causes the fault.
  - With a string current of 2.9 A (the worst corner), 16 flashes that are 15.4 to 16.3 milliseconds apart can give more than 1 second (a maximum of 3.9 s, in the 16 frames that rule R14 permits, with a bank of 2000 microfarad). Thus these permitted settings can possibly cause the fault. The result changes suddenly with a small change of the period, the current or the bank, thus it is not an exact value. The review agent did a scan with its own model and got a maximum of 0.18 s with this current. The difference shows how sensitive the result is.
  - With flashes of 52 microseconds (a fault of the firmware limit), also the typical current can cause the fault.
- If the low-voltage fault occurs, the firmware stops the flashes. This is a failed function. The exposure does not increase.
- The model of the current is the model of section 2.4. That model agrees with the specifications for currents of 70 % or more of flash 1. The values below 70 % are an extrapolation. No person measured the current.

### 2.6 Shots with 32 flashes (rule R15)

Firmware 0.10.0 has rule R15 (issue #506). The owner decided on 27 December 2026 to permit 16 flashes for the club and 16 flashes for the ball. The calculation was done by a build agent (not a person) on 27 December 2026.

The rules of the firmware:

- One flash sequence has a maximum of 16 flashes and a maximum length of 500 milliseconds (rule R4, no change).
- The shot flashes of all the sequences are 32 or less in each interval of 500 milliseconds (rule R15). The strobe module counts them itself. The settings cannot change this limit. `stop`, `disarm` and a new arm do not clear the count. Only a restart of the controller clears it. After a restart, the user must arm the strobe again.
- A sequence that would break the rule gives no flash.
- Before firmware 0.10.0, only the shot sequence limited the number of flashes for each shot. The strobe module had no limit for the rate of the shots.
- The watch flashes (rule R11) and the calibration flashes (rule R14) do not count for rule R15. The command `flashtest` and the hold test also do not count. A person gives these commands on the bench. The rows below do not include them. One `flashtest` holds the lock of the strobe module for more than 5 milliseconds, thus its rate is below 200 flashes per second: the cornea exposure is less than 34.4 W/m2 at 100 mm and 58.0 W/m2 at 77 mm, and with the shots at the limit of rule R15 in addition less than 45.4 W/m2 and 76.5 W/m2, of 100 W/m2.

The calculation uses the method and the worst-case values of section 2.2: each flash is 52 microseconds (the hardware limit), the current is 2.9 A (the worst corner), and the emitter is the brightest part. The file `hardware/timing-strobe-board/generator/eye_safety_revJ.py` gives the calculation (the lines "rule R15").

One shot of 32 flashes:

| Pattern | Distance | Retina, one flash | Retina, the 32 flashes together | Cornea, the 32 flashes together |
| --- | --- | --- | --- | --- |
| 440 microseconds apart (the firmware limit) | 100 mm | 2.2 % of the limit | 1.08 % of the limit | 0.089 % of the limit |
| 440 microseconds apart (the firmware limit) | 77 mm | 2.9 % | 1.40 % | 0.151 % |
| 1750 microseconds apart | 100 mm | 2.2 % | 0.38 % | 0.063 % |
| 1750 microseconds apart | 77 mm | 2.9 % | 0.50 % | 0.107 % |
| In 500 milliseconds | 100 mm | 2.2 % | 0.07 % | 0.036 % |
| In 500 milliseconds | 77 mm | 2.9 % | 0.09 % | 0.061 % |

Shots without a stop at the limit of rule R15. This is a bound: a person cannot hit 2 balls each second. For each time interval from 10 microseconds to 1000 seconds, the calculation takes the largest number of flashes that the rules permit in this interval. It adds the largest numbers of the shot flashes, the watch flashes and the calibration flashes. This is more than the firmware can give, because the firmware does not give these flashes at the same time.

| Flashes | Distance | Cornea, long exposure | Part of the exposure of the failure condition | Distance for 100 W/m2 | Retina, largest result of all time intervals |
| --- | --- | --- | --- | --- | --- |
| Shots only: 64 flashes each second | 100 mm | 11.0 W/m2 of 100 W/m2 | Approximately 18 % | 33 mm | 2.2 % (one flash) |
| Shots only: 64 flashes each second | 77 mm | 18.6 W/m2 | Approximately 18 % | 33 mm | 2.9 % (one flash) |
| Shots and 10 watch flashes per second | 100 mm | 12.7 W/m2 | Approximately 21 % | 36 mm | 2.2 % (one flash) |
| Shots and 10 watch flashes per second | 77 mm | 21.5 W/m2 | Approximately 21 % | 36 mm | 2.9 % (one flash) |
| Shots, watch flashes, and calibration frames at the limit of rule R14 (16 flashes in each frame) | 100 mm | 13.5 W/m2 | Approximately 22 % | 37 mm | 2.2 % (one flash) |
| Shots, watch flashes, and calibration frames at the limit of rule R14 (16 flashes in each frame) | 77 mm | 22.7 W/m2 | Approximately 22 % | 37 mm | 2.9 % (one flash) |
| Shots, watch flashes, and 4 calibration frames per second without a stop (a firmware fault) | 100 mm | 23.7 W/m2 | Approximately 40 % | 49 mm | 2.2 % (one flash) |
| Shots, watch flashes, and 4 calibration frames per second without a stop (a firmware fault) | 77 mm | 40.0 W/m2 | Approximately 40 % | 49 mm | 2.9 % (one flash) |

- All the results are less than the limits at 100 mm and at 77 mm. The largest result with the firmware limits is 13.5 % of the limit at 100 mm and 22.7 % at 77 mm: the cornea in a long exposure.
- The failure condition (section 2.1) stays the worst case. The distance of 77 mm does not change. The rule of 100 mm (section 2) does not change.
- One flash stays the largest result for the retina.
- The check with the correction of the laser standard (section 2.4): one flash in one shot of 32 flashes gives 5.2 % of the limit at 100 mm and 6.8 % at 77 mm. The correction is not less than 0.2, thus a longer train gives a maximum of 11 % and 14 %.
- If a firmware fault removes rule R15, the bound is section 2.1: flashes without a stop at the maximum rate give approximately 90 % of the exposure of the failure condition.
- The rating of the emitter is 3 A for pulses of 100 microseconds at a duty cycle of 10 %. Flashes of 40 microseconds that are 440 microseconds apart have a duty cycle of 9.1 %. Section 2.5 gives the result for a flash of 52 microseconds with this period: it is outside the rating. This is also true for 32 flashes.
- These results are a calculation. No person measured the radiation. A review agent (not a person) did the exposure calculation again on 27 December 2026 with its own code and got the same numbers (pull request #507).

**The capacitor bank and 32 flashes.** The bank is C3 and C4 (2 x 1000 microfarad). It charges through R2 and R3 (68 ohm in parallel: 34 ohm, time constant 68 milliseconds). The current model is the model of section 2.4. The measurements are from 27 December 2026 (issue #506): revision N, bank at 14.8 V.

| One flash | Calculated decrease, 5 ms after the flash | Measured decrease |
| --- | --- | --- |
| 40 microseconds | 279 mV | 285 mV |
| 12 microseconds | 85 mV | 115 mV |
| 5 microseconds | 35 mV | 54 mV |

The calculation agrees with the measurement for 40 microseconds (2 %). For short flashes the measured decrease is larger. A possible cause is that the light and the current stay on some microseconds longer than the command. Nobody examined this.

32 flashes with the bank at 14.8 V. The lowest bank voltage:

| Pattern | 40 microseconds | 12 microseconds | 5 microseconds |
| --- | --- | --- | --- |
| 32 flashes, 440 microseconds apart | 9.2 V (7.5 V; 5.8 V) | 12.5 V (11.6 V; 11.2 V) | 13.8 V (13.3 V; 13.1 V) |
| 32 flashes, 1750 microseconds apart | 10.3 V (9.1 V; 8.0 V) | 13.0 V (12.5 V; 12.1 V) | 14.0 V (13.7 V; 13.5 V) |
| 16 flashes 4 milliseconds apart, then 16 flashes 1.75 milliseconds apart | 10.6 V (9.4 V; 8.6 V) | 13.2 V (12.7 V; 12.3 V) | 14.1 V (13.8 V; 13.6 V) |
| 32 flashes in 500 milliseconds, 16.1 milliseconds apart | 13.5 V (13.3 V; 13.3 V) | 14.4 V (14.3 V; 14.2 V) | 14.6 V (14.6 V; 14.5 V) |

- The first value is with the nominal bank and the typical current. The first value in the parentheses is the worst case (a bank of 1600 microfarad and a current of 2.9 A). The second one uses the measured decrease for each flash. It does not include that the current decreases with the voltage, thus the real voltage is higher.
- **32 flashes of 40 microseconds stay above 13.0 V only if they are spread over approximately 320 milliseconds or more (worst case: approximately 400 milliseconds).** This is a scan with equal spacing and the bank at 14.8 V: 317 milliseconds from the first flash to the last flash with the nominal bank and the typical current, and 404 milliseconds with 1600 microfarad and 2.9 A. With the patterns that a shot needs, the voltage decreases to approximately 9 V to 11 V. The voltage is below 13.0 V for approximately 0.1 second (a maximum of 0.13 second).
- With 12 microseconds (the default), the lowest voltage of the three patterns that a shot needs is 12.5 V to 13.2 V. In the worst case it is 11.6 V to 12.7 V, and with the measured decrease 11.2 V to 12.3 V.
- The limit of 13.0 V is the limit for a normal arm (rule R6). It is not a limit during an arm. The low-voltage fault (rule R8) needs less than 12.0 V for more than 1 second. The longest time below 12.0 V in these patterns is 0.08 second. If the bank charges to 13.0 V only, it is 0.16 second. Thus one shot with these patterns does not cause the fault. The calculation did not examine all the patterns that the firmware permits.
- **Flashes of 40 microseconds at the limit of rule R15 without a stop can cause the low-voltage fault (rule R8) if the bank charges to approximately 13.0 V only.** The table below gives the calculation. The fault is a failed function: the strobe disarms and gives no more flashes. It does not give more exposure.
- The last flashes give less light than the first flash. The model of the current is an extrapolation below 70 % of the current of flash 1 (section 2.5).
- A low bank voltage does not increase the exposure. The calculation of the radiation does not use the decrease.

Shots without a stop at the limit of rule R15: flashes of 40 microseconds, 15.7 milliseconds apart, for 4 seconds, with a current of 2.9 A. The lowest bank voltage, and in parentheses the longest time below 12.0 V:

| The bank charges to | 1600 microfarad | 2000 microfarad (nominal) | 2400 microfarad |
| --- | --- | --- | --- |
| 13.0 V | 11.69 V (15 ms) | 11.73 V (**3759 ms: fault**) | 11.75 V (**3777 ms: fault**) |
| 13.2 V | 11.86 V (6 ms) | 11.90 V (6 ms) | 11.92 V (5 ms) |
| 14.8 V | 13.23 V (0 ms) | 13.28 V (0 ms) | 13.30 V (0 ms) |

With the typical current (2.46 A), the longest time below 12.0 V is not more than 4 milliseconds in each of these cases. A larger bank does not help: the charge current through R2 and R3 sets the mean voltage. The voltage of a larger bank changes less around this mean, thus it stays below 12.0 V between the flashes.

## 3. Electrical energy

**CAUTION: THE CAPACITOR BANK HOLDS ENERGY AFTER YOU DISCONNECT THE POWER SUPPLY. WAIT 30 SECONDS. THEN MEASURE THE VOLTAGE AT TP1 BEFORE YOU DO WORK ON THE BOARD.**

- The maximum voltage on the board is 15 V in normal operation.
- With an incorrect value of R7, the power supply can give 20 V or more. Do not remove R7 and do not change it.
- The firmware must not arm the strobe if the bank voltage is more than 15.8 V. At 20 V the flash current is more than the maximum of the emitters.
- The resistors R2 and R3 and the 5 V regulator of the radar can be hot. Revision N: the resistor R98 and the regulator U14. Revision O: the regulator U1 on the K-LC2 daughterboard (and R14 if it has a 68 ohm resistor). If the bank has a short circuit, R2 and R3 get more power than their rating. Do not touch these parts when the board has power.

## 4. Static electricity

**CAUTION: THE RADAR MODULE IS SENSITIVE TO STATIC ELECTRICITY. USE A WRIST STRAP AND A GROUNDED SOLDERING IRON.**

The manufacturer gives a limit of 250 V of static electricity for the module.

## 5. Radio

The K-LC2 radar module transmits at 24 GHz.
Make sure that the laws of your country let you operate this module.

## 6. Golf

A golf ball and a golf club can cause injury and damage.
Put the system in a position where the ball and the club cannot hit it.
Use a net or a screen that can stop the ball.
