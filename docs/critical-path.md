# FlopShot critical path

Status of this document: agreed on 5 December 2026. The values are first targets.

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

- The design of the timing and strobe board is at revision N. No board exists.
- Ten independent reviewers examined revision M. Revision N includes the corrections, with one exception: R2 and R3 stay at 68 ohm.
- Three independent reviewers examined revision N on 6 December 2026. They found no fault that prevents an order. The owner examined revision N in KiCad 10 and found no errors. The owner decided to order revision N.
- The owner ordered the board from JLCPCB on 6 December 2026, with the Economic assembly service. No board exists at this time.
- Revision N has twelve emitters. The radar channel Q is the left channel of the converter and channel I is the right channel.
- The controller of revision N is an ESP32-S3 development board. It has two processor cores. The controller boards are available.
- The two cameras and the two lenses are available.
- The controller firmware exists at version 0.3.0. No person operated it with the board at this time. No computer software exists.
- The requirements for the firmware are in [the hardware interface document](../software/docs/hardware-interface.md).

## 5. Stage 1: capture hardware

### Purpose

Get hardware that can light the ball and record it with two cameras.

### Work

1. The boards are ordered. Close the hardware issue [#4](https://github.com/j-mcmillen/FlopShot/issues/4) when the assembler accepts the files for production. The issues #2, #3, #5 and #6 are closed.
2. Order the parts that the assembler does not install. The boards are ordered.
3. Install the parts that the assembler does not install.
4. Do the checks before power and the procedure "apply power for the first time" in [the hardware design](../hardware/docs/hardware-design.md), sections 9 and 10.
5. Install the band-pass filters and the lenses on the cameras.
6. Make a rigid mount that holds the two cameras and the board in a fixed position. The mount, a cover or a barrier must keep the eyes of persons and animals 77 mm or more away from the emitters. [The safety document](safety.md) gives the reason.
7. Connect the cameras to the computer and to the board.

### Complete when

- The board passes the procedure "apply power for the first time".
- The two cameras send images to the computer through USB.
- A test signal on the trigger input of each camera starts an exposure.
- The mount holds the cameras and the board. The cameras do not move when you touch the mount.
- No person and no animal can put their eyes nearer than 77 mm to the emitters.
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

### Work

1. Select the programming language and the vision library.
2. Write the calibration of the two cameras.
3. Find the ball in each image.
4. Calculate the position of the ball in three dimensions for each flash.
5. Calculate the speed and the two launch angles of the ball.
6. Find the club in the images before the impact.
7. Calculate the speed of the club immediately before the impact from the images.
8. Calculate the speed of the club and the speed of the ball from the radar data. Correct the values for the direction of the radar.
9. Compare the time of the impact from the images with the time from the microphone and with the club detection.
10. Compare the speeds from the images with the speeds from the side radar for each shot.
11. Examine the scale of the images with an object of a known dimension.
12. Adjust the software until the two sources agree as well as possible.
13. Operate the software on live shots, not only on recorded shots.

### Reference

The system has no independent reference, for example a second launch monitor.
The side radar is the only second source.
The side radar looks across the ball, thus its speed values need a correction for the direction.
The accuracy of the shot data is thus an estimate, not a proven value.
Write the difference between the two sources in the results.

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

### Work

1. Find the method that OpenGolfSim uses to get shot data from a launch monitor. This method is not known at this time.
2. Write the link from the computer software to OpenGolfSim.
3. Send the speed and the two launch angles of the ball for each shot. Send an estimated spin until the system measures the spin.
4. Send the speed of the club if OpenGolfSim can use it.
5. Do a session of shots from the start to the end.

### Complete when

- A real shot shows in OpenGolfSim with no manual step.
- 50 consecutive shots (first target) show in OpenGolfSim with no failure of the software.

## 10. Work that is not on the critical path

Do this work only when it does not delay a stage.

| Work | Why it is not on the critical path |
| --- | --- |
| Optical gate | The side radar is the sensor for the club detection. The microphone is the second trigger. Revision N has no optical gate input. |
| Measured spin | The first version uses an estimated spin. |
| Other club data (path, face angle, position of the impact on the face) | The critical path needs only the club detection and the speed of the club. |
| Final enclosure | Stage 1 needs only a rigid mount. |
| SYNC connector and a second radar unit | Not necessary for a shot in the simulator software. |

## 11. Work that can start early

This work does not need the board. It can start before stage 1 is complete.

| Work | Stage |
| --- | --- |
| Select the development framework and write the structure of the firmware | 2 |
| Write the recorder program with the two cameras | 3 |
| Write the calibration of the two cameras | 4 |
| Find the method that OpenGolfSim uses to get shot data | 5 |

## 12. Decisions

| Subject | Decision |
| --- | --- |
| Club | The club detection and the speed of the club are on the critical path. |
| Sensor for the club detection | The side radar. The board has no optical gate input. |
| Second trigger | The microphone, if the side radar does not find the club. |
| Source of the speed of the club | The images and the side radar. The system compares the two values. |
| Reference for the accuracy | No independent reference is available. The side radar is the second source. The software is adjusted for the best agreement. |
| Values in this document | First targets. Change them when measured data is available. |
| Sequence | A stage is complete only after the stage before it. Work without hardware can start early. |

Decisions that are open:

- The tolerance between the images and the side radar after the first recorded shots.
- The method to send the shot data to OpenGolfSim.
