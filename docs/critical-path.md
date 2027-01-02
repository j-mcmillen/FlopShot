# FlopShot critical path

Status of this document: agreed on 5 December 2026. Changed on 8 December 2026 for [the vision plan](../software/docs/vision-plan.md): stage 4, stage 5, the present condition and the work that can start early. Changed on 10 December 2026: the present condition (section 4), the mount of stage 1, the status of stage 4 and stage 5, the work that can start early and the open decisions. Changed on 11 December 2026: the open decisions (section 12) after the design revision of issue #168. Changed on 21 December 2026: the present condition (section 4), the status of the OpenGolfSim output (section 9) and the work that can start early (section 11), to agree with the code on the main branch. Changed on 29 December 2026: the present condition (section 4), the distance in stage 1 (section 5) and the open decisions (section 12). The values are first targets.

## 1. About this document

This document gives the shortest sequence of work from the present condition to a shot in the simulator software.
Each stage has a result that you can show.
A stage is complete only when the stage before it is complete.
Work that does not need hardware can start early. Section 11 gives this work.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.
[The glossary](glossary.md) gives the technical names.

Values that show "(first target)" are the first targets.
Change them when the first board gives measured data.

## 2. The critical path

```mermaid
flowchart LR
    S1[1. Capture hardware] --> S2[2. Capture firmware]
    S2 --> S3[3. Reliable images of the ball and the club]
    S3 --> S4[4. Software iteration with images]
    S4 --> S5[5. OpenGolfSim integration]
```

| Stage | Result | Portion |
| --- | --- | --- |
| 1. Capture hardware | The board, the cameras and the strobe operate on the bench. | Hardware |
| 2. Capture firmware | The controller finds the club with the side radar before the impact. It triggers the cameras and the strobe safely and at accurate times. | Software (controller firmware) |
| 3. Reliable images of the ball and the club | Each real shot gives images of the club before the impact and of the ball after the impact. | Hardware and software |
| 4. Software iteration with images | The computer software calculates the speed of the club and the shot data of the ball from the recorded images. | Software (computer software) |
| 5. OpenGolfSim integration | A real shot shows in OpenGolfSim. | Software (computer software) |

## 3. Why the club is on the critical path

The microphone gets the sound of the impact approximately 1.5 milliseconds after the impact.
A trigger from the microphone is thus always late.
If the controller finds the club before the impact, it can start the cameras and the strobe at the correct time.
The images then show the club before the impact and the ball after the impact.

The system must do these two functions to make sure that the trigger is correct:

- **Club detection.** The side radar tells the controller that the club comes to the ball.
- **Club speed.** The system measures the speed of the club immediately before the impact.

The system has two triggers:

| Trigger | Sensor | When | Images |
| --- | --- | --- | --- |
| First trigger | Side radar | Before the impact | The club before the impact and the ball after the impact |
| Second trigger | Microphone | After the impact, if the side radar did not find the club | The ball only |

The microphone also gives the time of the impact for each shot.
The time between the club detection and the impact shows if the club detection is correct.
A shot from the second trigger has no speed of the club.

## 4. Present condition

- The first board of revision N operates on the bench since 26 December 2026 (issue #37). Revision O is a new design for assembly by hand (issue #313, 17 December 2026): four camera ports and two radar ports for daughterboards. No board of revision O exists. The stages below use the names of revision N.
- Ten independent reviewers examined revision M. Revision N includes the corrections, with one exception: R2 and R3 stay at 68 ohm.
- Three independent reviewers examined revision N on 6 December 2026. They found no fault that prevents an order. The owner examined revision N in KiCad 10 and found no errors. The owner decided to order revision N.
- The owner ordered the board from JLCPCB on 6 December 2026, with the Economic assembly service.
- Revision N has twelve emitters. The radar channel Q is the left channel of the converter and channel I is the right channel.
- The controller of revision N is an ESP32-S3 development board. It has two processor cores. The controller boards are available.
- The two cameras and the two lenses are available.
- The controller firmware exists at version 0.13.0, with protocol version 9 of [the controller link](../software/docs/controller-link.md) (section 14). It operates on the board of revision N. The radar finds the club with the detector v1 (issue #413). With the default settings, the flashes of a shot that the radar starts come before the impact (issue #546). [The firmware README](../software/firmware/README.md) gives the status.
- The requirements for the firmware are in [the hardware interface document](../software/docs/hardware-interface.md).
- The computer software is the capture app in [software/host/](../software/host/). It records the shots of a session with the simulated controller or with the controller board. The owner recorded the first real shots with it on 29 December 2026 (issue #546). It has the main window, the arm functions and the shot browser. It has the tee watcher: it finds the ball on the tee in the camera frames before the shot, then opens the ball gate of the firmware. It calculates the shot data of each shot after the capture (the live analysis). [The capture app README](../software/host/README.md) gives the status.
- The work of the milestone Vision 1 is on the main branch (9 December 2026): the design documents of the analysis, the frames, the calibration fixture and the files. Section 11 gives the links.
- The work of the milestone Vision 2 is on the main branch (10 December 2026): the generator of synthetic sessions (`flopshot-synth`), the shot sets, the benchmark (`flopshot-benchmark`), the session player (`flopshot-record --sim --play`) and [the camera geometry study](../software/docs/camera-geometry-study.md). All the numbers of this work are calculations on synthetic images. They are not measurements.
- The analysis (`flopshot.analysis`) is on the main branch: the ball speed, the launch angles, the club speed from the images, the estimated spin from a model and the measured spin of a marked ball. The camera calibration (`flopshot-calibrate`), the session calibration, the live analysis in the app, the labelling tool and the VLM labeller are on the main branch too. All the accuracy numbers of this work are calculations on synthetic images. No real shot gave a ball speed at this time (issues #523 and #562). Some issues of the milestones Vision 3 to Vision 6 and Vision 8 to Vision 10 stay open on GitHub. Vision 7, Vision 11 and Vision 12 need more real shots.
- The first OpenGolfSim output is on the main branch (pull request #62, 9 December 2026): the adapter and the test command `flopshot-opengolfsim-test`. [The OpenGolfSim output document](../software/docs/opengolfsim-output.md) gives the contract. Shots were sent to OpenGolfSim on 9, 10 and 11 December 2026 (the output document, sections 2 and 3). The capture app has the output (pull requests #171 and #180). The app analyses each shot after the capture (issue #90), and the live output sends that result; a recorded session goes with the command `flopshot-opengolfsim-send`.
- The camera geometry study recommends a camera arrangement and a flash pattern: 0.25 m between the cameras, each camera turned toward the other, and 7 flashes 2000 microseconds apart (2 before the impact and 5 after it). The earlier firmware default of 3 flashes 1500 microseconds apart does not give the target for the horizontal launch angle. The owner decided on 10 December 2026: 0.25 m between the cameras, each camera turned toward the other, and a maximum of 8 flashes. The study ran again for 7 and 8 flashes with this arrangement (section 7.4 of the study). It selects 8 flashes 1750 microseconds apart (2 before the impact and 6 after it). The alternative is 7 flashes 2000 microseconds apart (2 before and 5 after). The owner must accept the selection. [The safety document](safety.md), section 2.4, gives the exposure calculation and the bank calculation for 7 and 8 flashes (10 December 2026). The owner must examine it. On 12 December 2026 the owner decided to test the pattern of 8 flashes first: 8 flashes 1750 microseconds apart is the default of the firmware, of the simulated controller and of the shot sets. The choice between 7 and 8 flashes stays open. The board of revision N needs no change of parts for these patterns.

## 5. Stage 1: capture hardware

### Purpose

Get hardware that can light the ball and record it with two cameras.

### Work

1. Order the boards. Done: a board is on the bench. The hardware issues #2 to #6 are closed.
2. Order the parts that the assembler does not install. The boards are ordered.
3. Install the parts that the assembler does not install.
4. Do the checks before power and the procedure "apply power for the first time" in [the hardware design](../hardware/docs/hardware-design.md), sections 9 and 10.
5. Install the band-pass filters and the lenses on the cameras.
6. Make a rigid mount that holds the two cameras and the board in a fixed position. The mount, a cover or a barrier must keep the eyes of persons and animals 100 mm or more away from the emitters ([the safety document](safety.md#2-infrared-radiation), section 2). The distance of 77 mm is only the limit of the failure condition. The owner decided the arrangement on 10 December 2026: 0.25 m between the cameras, each camera turned toward the other. [The camera geometry study](../software/docs/camera-geometry-study.md), section 13, gives the requirements for the enclosure. Measure the camera board before you make the mount.
7. Connect the cameras to the computer and to the board.

### Complete when

- The board passes the procedure "apply power for the first time".
- The two cameras send images to the computer through USB.
- A test signal on the trigger input of each camera starts an exposure.
- The mount holds the cameras and the board. The cameras do not move when you touch the mount.
- No person and no animal can put their eyes nearer than 100 mm to the emitters.
- The two outputs of the side radar (TP19 and TP20) show a signal when a hand moves adjacent to the board.

### Not necessary for this stage

The SYNC connector and the external microphone header.
These functions are on the board, but the critical path does not use them.

The side radar is the sensor that finds the club.
Thus the radar section must operate at the end of this stage.

## 6. Stage 2: capture firmware

### Purpose

Get controller firmware that operates the strobe and the cameras for one shot.

### Work

1. Select the development framework for the ESP32-S3.
2. Write the strobe control. Obey the rules in [the hardware interface document](../software/docs/hardware-interface.md).
3. Write the camera trigger.
4. Write a manual trigger for tests on the bench.
5. Write the trigger from the microphone. This trigger gives the time of the impact.
6. Read the data of the side radar. Obey the rules for the radar converter in the hardware interface document.
7. Write the club detection from the radar data. It gives a signal when the club comes to the ball, before the impact.
8. Start the cameras and the strobe from the club detection. This is the first trigger.
9. If no club detection occurred, start the cameras and the strobe from the microphone trigger. This is the second trigger.
10. Tell the computer through USB which trigger started the shot.
11. Send the times of the club detection, the microphone trigger and each flash to the computer.
12. Send the radar data of each shot to the computer.
13. Get the settings (number of flashes, time between flashes, delays) from the computer through USB.

### Safety gate

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. KEEP THE SHUNT ON J10 PINS 1-2 (SAFE) UNTIL THE STROBE CONTROL IS CORRECT ON A LOGIC ANALYSER.**

The owner has a multimeter and a logic analyser, and no oscilloscope. [The hardware design](../hardware/docs/hardware-design.md), section 6.1, shows which test points each instrument can measure.

[The safety document](safety.md) gives the exposure calculation to IEC 62471 and the hazards.
If a failure keeps the emitters on, the radiation can be dangerous to the eyes at a distance of less than 77 mm. The firmware must find this condition from the bank voltage and tell the user.

### Complete when

- With the USB-C power supply disconnected, the bank voltage less than 1 V and the SAFE shunt in the normal position, the signals on TP7, TP10 and TP11 obey all the rules for the strobe. In this condition the strobe cannot flash.
- With the SAFE shunt installed, the signals on TP7 and TP27 obey the same rules. TP27 shows ARM at the controller pin. TP11 stays at 0 V in this condition.
- The firmware does not set ARM to high when the bank voltage is not in its limits.
- The firmware reports a bank voltage that stays low while ARM is high.
- With the SAFE shunt in the normal position, a manual trigger gives the set number of flashes.
- The flash time agrees with the specifications. Measure it with a logic analyser at TP10.
- The estimate of the flash current agrees with the specifications. [The hardware design](../hardware/docs/hardware-design.md), section 10.4, gives the procedure. It uses the bank voltage and does not need an oscilloscope.
- The measured time of each flash agrees with the time that the firmware sends, in 10 microseconds (first target).
- Each camera gives one image for each trigger. The image shows the light of the strobe.
- The firmware operates for 1000 manual triggers (first target) with no incorrect flash.
- A club that moves through the position of the ball gives a club detection from the side radar. No ball is necessary for this test.
- The club detection occurs before the club is at the position of the ball.
- A movement of the player that is not a swing gives no club detection in 20 of 20 tests (first target).
- With the club detection set to off, an impact sound starts the cameras and the strobe from the microphone trigger.
- One shot gives only one start of the cameras and the strobe.

## 7. Stage 3: reliable images of the ball and the club

### Purpose

Get a set of images for each real shot that the computer software can use.
This stage decides if the cameras, the strobe and the trigger are sufficient.

### Work

1. Put the system in its position adjacent to the ball. Record the position.
2. Adjust the microphone gain (J9) and the threshold (RV1) until each impact gives one trigger.
3. Adjust the club detection until each swing gives one detection before the impact.
4. Adjust the delays, the number of flashes and the time between flashes. The images must show the club before the impact and the ball after the impact.
5. Adjust the exposure and the gain of the cameras until the ball and the club are sharp and bright against the background.
6. Write a recorder program on the computer. It saves the images, the times from the firmware and the radar data for each shot.
7. Record shots with different clubs and different speeds.
8. For each shot, compare the time of the club detection with the time of the impact from the microphone.

### Complete when

- 100 of 100 consecutive shots (first target) give images of the ball from the two cameras. The first trigger or the second trigger can start the shot.
- 95 of these 100 shots (first target) start from the first trigger and give a complete set. A complete set has the images from the two cameras, the radar data and the times of the club detection, the impact and the flashes.
- In each complete set, the club detection occurs before the impact.
- Each complete set shows the club a minimum of 2 times (first target) before the impact in each camera.
- Each complete set shows the ball a minimum of 2 times (first target) after the impact in each camera.
- The images of the ball are sharp. The blur of the ball is less than 2 pixels (first target).
- No trigger occurs without a shot in 30 minutes (first target) of normal sounds in the room.
- A set of recorded shots is saved for stage 4: a minimum of 200 shots (first target).

### If the stage fails

These changes are possible. Each change is a return to stage 1 or stage 2.

- A different position or direction of the side radar.
- A different sensor for the time of the impact: an external microphone at the tee.
- More light: a lens with a larger aperture or a higher flash current.
- A different position of the system.

## 8. Stage 4: software iteration with images

### Purpose

Develop the computer software with the recorded shots.
The work does not need the hardware for each test, thus each change is fast to examine.

### Vision milestones

[The vision plan](../software/docs/vision-plan.md) divides this stage into the milestones Vision 1 to Vision 12 on GitHub.
Section 5 of the plan gives the tasks and the "complete when" targets of each milestone.
Most of the milestones use synthetic sessions and do not need the board.
Vision 12 adjusts the analysis with real shots until the "complete when" targets of this stage and of stage 5 are satisfied.

| Work of this stage | Milestones |
| --- | --- |
| Design documents of the analysis, the frames and the files | Vision 1 |
| Synthetic sessions and the benchmark | Vision 2 |
| Camera calibration and session calibration (steps 2 and 11) | Vision 3 |
| Ball, position, speed and launch angles (steps 3 to 5) | Vision 4 |
| Analysis of live shots in the app (step 13) | Vision 5 |
| Speed of the club and the comparison with the side radar (steps 6 to 10) | Vision 6 |
| Chips | Vision 7 |
| Measured spin with marked balls | Vision 8 |
| Image labels and the trained detector | Vision 9, Vision 10 and Vision 11 |
| Real shots (step 12) | Vision 12 |

These decisions of the owner apply to this stage (the vision plan, section 3):

- The types of shot are full swings and chips. Putts are later work.
- Right-handed players only at this time. Left-handed players are later work.
- The unit is 0.5 m to 0.7 m from the ball. The distance can be different in each session. The owner made this range smaller on 8 December 2026 (it was 0.5 m to 1.0 m). Since issue #693 the session calibration permits 0.50 m to 0.78 m from camera A, because the ball mark of enclosure version 2 is at 0.703 m.
- The camera calibration occurs one time. Do it again if the session calibration finds a large scale error, or if the cameras move in the enclosure.
- The session calibration occurs at the start of each session, with the calibration fixture. It gives the aim, the level and the distance from the unit to the ball, and it examines the scale.
- The calibration fixture has a spirit level. The app asks the user if the mat was made level.
- The session calibration uses calibration flashes. [The safety document](safety.md#25-calibration-flashes-of-the-session-calibration), section 2.5, gives the exposure values and the distance (task V3-T9).
- Until the milestone Vision 8 measures the spin, the analysis gives an estimated spin rate from a model (task V4-T8, issue #150). It never gives this value as a measured value.
- The movement check is best effort.
- The vision plan, section 3, gives the accuracy check. The milestone "Reference data: Rapsodo MLM2PRO comparison" (issues #138 and #140 to #145) adds the shot data of a second launch monitor as reference data. Issue #138 defines this data: the file `reference.json` of a record and the two modes of the app ([the shot record format](../software/docs/shot-record-format.md), section 5.10; [the capture app design](../software/docs/capture-app-design.md), section 10.3). The app has the entry of the data (issue #140).

### Work

1. Select the programming language and the vision library. Done: Python and OpenCV ([the software overview](../software/docs/software-overview.md), section 5).
2. Write the camera calibration and the session calibration with the calibration fixture.
3. Find the ball in each image.
4. Calculate the position of the ball in three dimensions for each flash.
5. Calculate the speed and the two launch angles of the ball.
6. Find the club in the images before the impact.
7. Calculate the speed of the club immediately before the impact from the images.
8. Calculate the speed of the club and the speed of the ball from the radar data. Correct the values for the direction of the radar.
9. Compare the time of the impact from the images with the time from the microphone and with the club detection.
10. Compare the speeds from the images with the speeds from the side radar for each shot.
11. Examine the scale of the images with an object of a known dimension. The calibration fixture is this object: the session calibration compares the distances between its balls with the measured dimensions of the printed part.
12. Adjust the software until the two sources agree as well as possible.
13. Operate the software on live shots, not only on recorded shots.

### Reference

The system has no independent reference that gives true values.
The side radar is the only second source for a real ball that moves in a session without reference data.
The side radar looks across the ball, thus its speed values need a correction for the direction.
The accuracy of the shot data is thus an estimate, not a proven value.
Write the difference between the two sources in the results.

The milestone "Reference data: Rapsodo MLM2PRO comparison" (issue #138) adds the shot data of a second launch monitor as reference data. Its values are not true values: the reference data is a comparison, not an independent proof. The user types it after each shot in capture mode (issue #140), and a report compares it with the shot data of FlopShot (issue #144). The vision plan, sections 3 and 7, gives the limits.

Two more checks do not use a ball that moves (the vision plan, section 7):

- Synthetic sessions have known shot data. They examine the calculations, but not the real cameras.
- The calibration fixture examines the positions and the scale on real images, but only for balls that do not move.

### Complete when

- The software gives the shot data of the ball and the speed of the club for 95 of 100 recorded shots (first target).
- The times of the club detection, the impact and the images agree for each of these shots.
- The speed of the club from the images and from the side radar agree in 10 percent (first target).
- The speed of the ball from the images and from the side radar agree in 10 percent (first target).
- The launch angles have no second source. Examine them with the scale check and with the flight that the simulator software shows.
- The software gives the shot data for a live shot in less than 2 seconds (first target).

## 9. Stage 5: OpenGolfSim integration

### Purpose

Show a real shot in the simulator software.

### Method

OpenGolfSim gets the shot data from a launch monitor through its Developer API.
The Developer API is on TCP port 3111. Each message is one JSON object on one line.
A `shot` message has the speed of the ball, the two launch angles, the spin rate and the spin axis.
It has no field for the speed of the club.
[The vision plan](../software/docs/vision-plan.md), section 4.7, gives the data from the OpenGolfSim help pages.
These facts come from the help pages (read on 8 December 2026) and from tests with OpenGolfSim Desktop (9 to 11 December 2026).
The sign of the horizontal launch angle was examined with one shot (11 December 2026: negative is to the left, the sign of FlopShot). The sign of the spin axis is not examined on OpenGolfSim. [The vision frames document](../software/docs/vision-frames.md#102-test-that-examines-the-signs), section 10.2, gives the test that examines them.

The milestone "OpenGolfSim plugin: shot output" on GitHub contains the work of this stage (issues #57 to #61).
A different contributor does this work. Pull request #62 added the protocol document and the first output. It is on the main branch (9 December 2026).
The output sends the shot data of the analysis result.
The output sends the spin of the analysis result: the estimated spin of the spin model (task V4-T8, issue #150) or the measured spin of a marked ball (issue #308). The rule of the values is in [the OpenGolfSim output document](../software/docs/opengolfsim-output.md), section 4.1.
The capture app sends the result of the live analysis of each shot (pull request #171, issue #90). The user connects the output in the section "OpenGolfSim" of the page `Settings` (the output document, section 9).
[The OpenGolfSim output document](../software/docs/opengolfsim-output.md) gives what the tests with OpenGolfSim Desktop confirmed (section 2: the frame of a message, the echo of a valid shot, the reply to a malformed message, the connection and the `player` and `result` events) and what is not confirmed (section 3: the sign of the spin axis, and a second shot for the sign of the horizontal launch angle).

### Work

1. Find the method that OpenGolfSim uses to get shot data from a launch monitor. Done: the Developer API (section "Method").
2. Write the link from the computer software to OpenGolfSim. The adapter and the test command are done (pull request #62). The connection to the capture app is done (pull request #171).
3. Send the speed and the two launch angles of the ball for each shot. Send an estimated spin until the system measures the spin.
4. Send the speed of the club if OpenGolfSim can use it. The `shot` message has no field for the speed of the club. Thus the OpenGolfSim output does not send it. The analysis result keeps the speed of the club.
5. Do a session of shots from the start to the end.

### Complete when

- A real shot shows in OpenGolfSim with no manual step.
- 50 consecutive shots (first target) show in OpenGolfSim with no failure of the software.

## 10. Work that is not on the critical path

Do this work only when it does not delay a stage.

| Work | Why it is not on the critical path |
| --- | --- |
| Optical gate | The side radar is the sensor for the club detection. The microphone is the second trigger. Revision N has no optical gate input. |
| Measured spin | The first version uses an estimated spin. The "complete when" targets of stage 4 and stage 5 do not need a measured spin. The milestone Vision 8 of the vision plan gives the tasks for the measured spin with marked balls. |
| Other club data (path, face angle, position of the impact on the face) | The critical path needs only the club detection and the speed of the club. |
| Final enclosure | Stage 1 needs only a rigid mount. |
| SYNC connector and a second radar unit | Not necessary for a shot in the simulator software. |

## 11. Work that can start early

This work does not need the board. It can start before stage 1 is complete.

| Work | Stage | Status on 29 December 2026 |
| --- | --- | --- |
| Select the development framework and write the structure of the firmware | 2 | Done. The framework is ESP-IDF. The firmware is at version 0.13.0 and operates on the board of revision N (issue #37). |
| Write the recorder program with the two cameras | 3 | The capture app records sessions ([software/host/](../software/host/)). The cameras operate in stream mode (decision of the owner of 27 December 2026, issue #502). The first real shots were recorded on 29 December 2026 (issue #546). |
| Write the camera calibration and the session calibration | 4 | The code is on the main branch: the command `flopshot-calibrate` ([the camera calibration](../software/docs/calibration.md)) and the session calibration with the fixture solver. The calibration flashes (task V3-T9) exist from firmware 0.8.0 and ran on the board (issue #527). Some issues of the milestone Vision 3 stay open. |
| Write the analysis with synthetic sessions | 4 | The design documents of Vision 1 are written: [the vision design](../software/docs/vision-design.md), [the vision frames](../software/docs/vision-frames.md), [the calibration fixture specification](../software/docs/calibration-fixture-spec.md), and [the shot record format](../software/docs/shot-record-format.md), sections 5.9 and 12. The synthetic sessions, the shot sets, the benchmark and the session player of Vision 2 are written. [The camera geometry study](../software/docs/camera-geometry-study.md) is written. The analysis is on the main branch (section 4); all its numbers are calculations on synthetic images. Milestones Vision 1, 2 and 4 to 10. Only the milestone Vision 12 and the last check of Vision 7 need the board. Vision 11 needs the labelled real shots of Vision 12 (task V12-T3). |
| Find the method that OpenGolfSim uses to get shot data | 5 | Done: the Developer API on TCP port 3111 (section 9). |
| Write the OpenGolfSim output | 5 | Done (milestone "OpenGolfSim plugin: shot output", closed). The adapter and the test command (pull request #62), the output of the capture app (pull request #171) and the command `flopshot-opengolfsim-send` (pull request #180) are on the main branch. Shots were sent to OpenGolfSim Desktop on 9, 10 and 11 December 2026 (section 4). |

## 12. Decisions

| Subject | Decision |
| --- | --- |
| Club | The club detection and the speed of the club are on the critical path. |
| Sensor for the club detection | The side radar. The board has no optical gate input. |
| Second trigger | The microphone, if the side radar does not find the club. |
| Source of the speed of the club | The images and the side radar. The system compares the two values. |
| Reference for the accuracy | No independent reference is available. The side radar is the second source. The reference data of a second launch monitor (issue #138) is a comparison, not a true value. The software is adjusted for the best agreement. Synthetic sessions and the calibration fixture also examine the analysis (section 8). |
| OpenGolfSim output | The Developer API of OpenGolfSim, on TCP port 3111 (section 9). |
| Vision software | The milestones Vision 1 to Vision 12 of [the vision plan](../software/docs/vision-plan.md). |
| Camera arrangement | 0.25 m between the cameras, each camera turned toward the other (10 December 2026). The mount bar must print in one piece on the printer of the owner. |
| Values in this document | First targets. Change them when measured data is available. |
| Sequence | A stage is complete only after the stage before it. Work without hardware can start early. |

Decisions that are open:

- The tolerance between the images and the side radar after the first recorded shots.
- The flash pattern: 7 or 8 flashes, and the time between them. The owner permits a maximum of 8 flashes (10 December 2026). [The camera geometry study](../software/docs/camera-geometry-study.md), section 7.4, selects 8 flashes 1750 microseconds apart (2 before the impact and 6 after it), with the alternative of 7 flashes 2000 microseconds apart. The owner must accept the selection. The decision sets the settings of stage 2 and stage 3. The owner must accept the exposure calculation for the pattern first ([the safety document](safety.md), section 2.4). [The vision design](../software/docs/vision-design.md), section 5.1, gives the evidence for the two patterns. New items: with 8 flashes the analysis of Vision 4 has three weak cases (pull request #185, issue #190); with the default `mic_blank_after_us` of firmware 0.6.0 (1500 µs) the microphone is open for 17 µs between two flashes with 8 flashes, and for 267 µs with 7 flashes. From firmware 0.6.1 the default is `mic_blank` 0: the firmware does not ignore the microphone near a flash.
- The ball at rest at 0.5 m: the mat near the tee is above the threshold of the detector, thus the region of the ball at rest joins the tee and the mat. The first detector has a rule for this case. The other options are a darker surface, a lower camera gain, a different strobe position or a shorter flash ([the vision design](../software/docs/vision-design.md), section 14, item 11; issue #189).
- A change of the firmware so that a `stop` or a `disarm` can cut a flash sequence that has started. The firmware to version 0.13.0 gives all the flashes of a sequence that has started (pull request #182, issue #192).
