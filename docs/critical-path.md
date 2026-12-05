# FlopShot critical path

Status of this document: draft for review.

## 1. About this document

This document gives the shortest sequence of work from the present condition to a shot in the simulator software.
Each stage has a result that you can show.
A stage starts only when the stage before it is complete.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.
[The glossary](glossary.md) gives the technical names.

Values that show "(proposal)" are not agreed. Change them in the review.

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
| 2. Capture firmware | The controller triggers the cameras and the strobe safely and at accurate times. | Software (controller firmware) |
| 3. Reliable images of the ball and the club | Each real shot gives a set of images that the software can use. | Hardware and software |
| 4. Software iteration with images | The computer software calculates the shot data from the recorded images. | Software (computer software) |
| 5. OpenGolfSim integration | A real shot shows in OpenGolfSim. | Software (computer software) |

## 3. Present condition

- The design of the timing and strobe board is at revision G. No board exists.
- The two cameras and the two lenses are available.
- No firmware and no computer software exist.
- The requirements for the firmware are in [the hardware interface document](../software/docs/hardware-interface.md).

## 4. Stage 1: capture hardware

### Purpose

Get hardware that can light the ball and record it with two cameras.

### Work

1. Close the hardware issues that prevent manufacture: [#2](https://github.com/j-mcmillen/FlopShot/issues/2), [#3](https://github.com/j-mcmillen/FlopShot/issues/3), [#4](https://github.com/j-mcmillen/FlopShot/issues/4), [#5](https://github.com/j-mcmillen/FlopShot/issues/5) and [#6](https://github.com/j-mcmillen/FlopShot/issues/6).
2. Order the boards and the parts.
3. Install the parts that the assembler does not install.
4. Do the procedure "apply power for the first time" in [the hardware design](../hardware/docs/hardware-design.md).
5. Install the band-pass filters and the lenses on the cameras.
6. Make a rigid mount that holds the two cameras and the board in a fixed position.
7. Connect the cameras to the computer and to the board.

### Complete when

- The board passes the procedure "apply power for the first time".
- The two cameras send images to the computer through USB.
- A test signal on the trigger input of each camera starts an exposure.
- The mount holds the cameras and the board. The cameras do not move when you touch the mount.

### Not necessary for this stage

The side radar, the SYNC connector, the optical gate input and the external microphone header.
These functions are on the board, but the critical path does not use them.

## 5. Stage 2: capture firmware

### Purpose

Get controller firmware that operates the strobe and the cameras for one shot.

### Work

1. Select the development framework for the ESP32-C3.
2. Write the strobe control. Obey the rules in [the hardware interface document](../software/docs/hardware-interface.md).
3. Write the camera trigger.
4. Write a manual trigger for tests on the bench.
5. Write the trigger from the microphone.
6. Send the time of the trigger and the time of each flash to the computer through USB.
7. Get the settings (number of flashes, time between flashes, delays) from the computer through USB.

### Safety gate

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. KEEP THE SHUNT ON J10 PINS 1-2 (SAFE) UNTIL THE STROBE CONTROL IS CORRECT ON AN OSCILLOSCOPE.**

Do the exposure calculation to IEC 62471 before you operate the strobe at full current.
[The safety document](safety.md) gives the hazards.

### Complete when

- With the SAFE shunt installed, the signals on TP7 and TP11 obey all the rules for the strobe.
- With the SAFE shunt in the normal position, a manual trigger gives the set number of flashes.
- The flash current at TP4 and the flash time agree with the specifications.
- The measured time of each flash agrees with the time that the firmware sends, in 10 microseconds (proposal).
- Each camera gives one image for each trigger. The image shows the light of the strobe.
- The firmware operates for 1000 manual triggers (proposal) with no incorrect flash.

## 6. Stage 3: reliable images of the ball and the club

### Purpose

Get a set of images for each real shot that the computer software can use.
This stage decides if the cameras, the strobe and the trigger are sufficient.

### Work

1. Put the system in its position adjacent to the ball. Record the position.
2. Adjust the microphone gain (J9) and the threshold (RV1) until each impact gives one trigger.
3. Adjust the delays, the number of flashes and the time between flashes until the ball is in the view of the two cameras.
4. Adjust the exposure and the gain of the cameras until the ball is sharp and bright against the background.
5. Find out if the images also show the club before and during the impact.
6. Write a recorder program on the computer. It saves the images of the two cameras and the times from the firmware for each shot.
7. Record shots with different clubs and different speeds.

### Complete when

- 95 of 100 consecutive shots (proposal) give a complete set: images from the two cameras and the times of the flashes.
- Each complete set shows the ball a minimum of 2 times (proposal) in each camera.
- The images of the ball are sharp. The blur of the ball is less than 2 pixels (proposal).
- No trigger occurs without a shot in 30 minutes (proposal) of normal sounds in the room.
- A set of recorded shots is saved for stage 4: a minimum of 200 shots (proposal).
- The decision about the club is written: the images of the club are sufficient or not sufficient for a measurement.

### If the stage fails

These changes are possible. Each change is a return to stage 1 or stage 2.

- A different trigger sensor: an external microphone at the tee, the optical gate or the side radar.
- More light: a lens with a larger aperture or a higher flash current.
- A different position of the system.

## 7. Stage 4: software iteration with images

### Purpose

Develop the computer software with the recorded shots.
The work does not need the hardware for each test, thus each change is fast to examine.

### Work

1. Select the programming language and the vision library.
2. Write the calibration of the two cameras.
3. Find the ball in each image.
4. Calculate the position of the ball in three dimensions for each flash.
5. Calculate the speed and the two launch angles of the ball.
6. Compare the results with a reference. The method for the reference is an open decision.
7. Operate the software on live shots, not only on recorded shots.

### Complete when

- The software gives shot data for 95 of 100 recorded shots (proposal).
- The results agree with the reference in the agreed tolerance. The tolerance is an open decision.
- The software gives the shot data for a live shot in less than 2 seconds (proposal).

## 8. Stage 5: OpenGolfSim integration

### Purpose

Show a real shot in the simulator software.

### Work

1. Find the method that OpenGolfSim uses to get shot data from a launch monitor. This method is not known at this time.
2. Write the link from the computer software to OpenGolfSim.
3. Send the speed and the two launch angles for each shot. Send an estimated spin until the system measures the spin.
4. Do a session of shots from the start to the end.

### Complete when

- A real shot shows in OpenGolfSim with no manual step.
- 50 consecutive shots (proposal) show in OpenGolfSim with no failure of the software.

## 9. Work that is not on the critical path

Do this work only when it does not delay a stage.

| Work | Why it is not on the critical path |
| --- | --- |
| Side radar and its firmware | The cameras measure the ball. The radar is a second source for a later comparison. |
| Measured spin | The first version uses an estimated spin. |
| Measurement of the club | Stage 3 decides if the images of the club are sufficient. |
| Final enclosure | Stage 1 needs only a rigid mount. |
| SYNC connector and a second radar unit | Not necessary for a shot in the simulator software. |

## 10. Decisions for the review

- The values that show "(proposal)".
- The reference for the accuracy in stage 4 and its tolerance.
- The scope for the club. [The system overview](system-overview.md) says that version 1 does not measure the club. This document includes images of the club in stage 3.
- The rule that a stage starts only when the stage before it is complete. Some work can start early, for example the calibration software in stage 4.
