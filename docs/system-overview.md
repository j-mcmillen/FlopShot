# FlopShot system overview

## 1. About this document

This document tells you what FlopShot is and how its parts operate together.
It applies to the full system: the hardware and the software.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.
[The glossary](glossary.md) gives the technical names.

## 2. Purpose

FlopShot is a launch monitor for an indoor golf simulator.
A launch monitor measures the movement of the ball immediately after the club hits it.
The simulator software uses these measurements to show the flight of the ball.

FlopShot has these aims:

- You can make it yourself from parts that you can buy.
- It operates with the OpenGolfSim simulator software.
- It measures the speed of the ball and the two launch angles.
- It finds the club before the impact and measures the speed of the club.
- It measures the spin of the ball in a later version.

Version 1 does not measure other club data, for example the path or the face angle.
Version 1 is not for putts and is not for use outdoors.

## 3. Portions of the system

FlopShot has a hardware portion and a software portion.

| Portion | Contents | Folder | Status |
| --- | --- | --- | --- |
| Hardware | The timing and strobe board, the cameras, the lenses, the radar module, the power supply | [hardware/](../hardware/) | A board of revision N operates on the bench since 26 December 2026 (issue #37). Revision O is a design for assembly by hand, with four camera ports and radar ports for daughterboards (17 December 2026). |
| Software | The controller firmware and the computer software | [software/](../software/) | The controller firmware exists at version 0.13.0. It operates on the timing and strobe board of revision N (issues #37 and #546). The computer software is the capture app. It records the shots and has the tee watcher. It calculates the shot data of each shot after the capture (the live analysis) and can send it to OpenGolfSim. The accuracy of the analysis was examined only on synthetic images. The app recorded the first real shots on 29 December 2026 (issue #546), but the analysis gave no ball speed for them (issue #562). [software/docs/vision-plan.md](../software/docs/vision-plan.md) gives the milestones of the vision software. |

## 4. Parts of the system

| Item | Quantity | Function |
| --- | --- | --- |
| Camera, USB, with a trigger input (the cameras in use: USB VID:PID 0C45:636D, USB name "USB Camera", 1280 x 800 pixels; the software also knows the Innomaker U20CAM-9281M, VID:PID 32E4:9281, OV9281 sensor; table of the camera models: `software/host/README.md`, "Camera models") | 2 | Records the images of the ball. In the stream mode (the default) the camera makes frames all the time. In the trigger mode the controller triggers each frame through the trigger input. |
| Lens, M12 mount, 4 mm focal length | 2 | One for each camera. |
| Band-pass filter, 850 nm | 2 | Lets only the strobe light go into the camera. |
| Timing and strobe board | 1 | Controls the cameras and the strobe. Holds the trigger sensors. |
| ESP32-S3 development board (ESP32-S3-DevKitC-1 pin sequence, WROOM-1 N16R8 module) | 1 | Controller. Installs in two sockets on the board. Operates the controller firmware. |
| RFbeam K-LC2 radar module | 1 | Side radar. Revision N: installs on the board by hand. Revision O: on a K-LC2 daughterboard (issue #314) on the radar port RADAR 1. |
| USB-C power supply with USB Power Delivery and a 15 V output | 1 | Supplies the strobe and the radar (revision O: the radar daughterboards through the radar ports). |
| Computer | 1 | Operates the computer software and the simulator software. |
| Enclosure | 1 | Holds the two cameras and the board. Version 1, camera bar revision 3 (design; the printed unit is revision 2): the board is between the cameras, with the emitters level with the cameras ([hardware/enclosure](../hardware/enclosure/README.md)). This enclosure is for revision N of the board. Revision O needs a new camera bar (issue #321). |

Cables:

| Cable | Quantity | From | To |
| --- | --- | --- | --- |
| USB | 2 | Each camera | Computer |
| USB | 1 | Controller board | Computer |
| 4 wires, JST PH | 2 (revision O: up to 4) | Each camera | Timing and strobe board |
| USB-C | 1 | Power supply | Timing and strobe board |

## 5. How the system operates

This sequence is the plan. A part of it operates: on 29 December 2026 the app recorded real shots that the side radar started (issue #546). With the default settings, the flashes of these shots came before the impact. No real shot gave shot data at this time (issue #562).
In the stream mode (the default) the cameras do not use the trigger command of step 3. The flashes come at a fixed time after this command.

1. The player starts the swing.
2. The side radar on the board finds the club before the impact.
3. The controller sends a trigger command to the two cameras.
4. The controller commands the strobe to flash two or more times.
5. Each flash makes one sharp image in each camera. The images show the club before the impact and the ball after the impact.
6. The microphone gives the time of the impact to the controller.
7. The cameras send their images to the computer through USB.
8. The computer software finds the club and the ball in the images of the two cameras.
9. The computer software calculates the speed of the club, the speed of the ball and the launch angles of the ball.
10. The computer software sends the result to the simulator software.

If the side radar does not find the club, the microphone starts the cameras and the strobe.
The microphone gets the sound of the impact after a delay.
Sound moves 50 cm in approximately 1.5 milliseconds.
Thus a trigger from the microphone is always late, and the images show only the ball.
The software must include this delay when it calculates the time of the impact.

[The critical path](critical-path.md) gives the sequence of the work.

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. IF A FAILURE KEEPS THE EMITTERS ON, THE RADIATION CAN BE DANGEROUS TO THE EYES AT A DISTANCE OF LESS THAN 77 MM. THIS FAILURE IS NOT PROBABLE, BUT YOU MUST INCLUDE IT WHEN YOU SELECT THE POSITION OF THE SYSTEM. READ [THE SAFETY DOCUMENT](safety.md).**

## 6. Interfaces between the portions

| Interface | Between | Document |
| --- | --- | --- |
| Controller pins and signal rules | Board and controller firmware | [software/docs/hardware-interface.md](../software/docs/hardware-interface.md) |
| USB link | Controller firmware and computer software | [software/docs/controller-link.md](../software/docs/controller-link.md) |
| Camera images through USB | Cameras and computer software | [software/docs/capture-app-design.md](../software/docs/capture-app-design.md), section 5: the camera layer (package `flopshot.cameras`), the camera models and the modes. [software/docs/shot-record-format.md](../software/docs/shot-record-format.md#54-images), section 5.4: the images that the software stores |
| Shot data in the computer software | Analysis and outputs | The analysis result (`analysis.json`): [software/docs/shot-record-format.md](../software/docs/shot-record-format.md#12-analysis-result-analysisjson), section 12 |
| Shot data to the simulator software | OpenGolfSim output and OpenGolfSim | The Developer API of OpenGolfSim: TCP port 3111, one JSON object on each line. [The vision plan](../software/docs/vision-plan.md), section 4.7, gives the data. The output sends the shot data of the analysis result. |

## 7. Documents

| Subject | Document |
| --- | --- |
| Full system | This document, [critical-path.md](critical-path.md), [safety.md](safety.md), [glossary.md](glossary.md) |
| For a builder | [getting-started.md](getting-started.md), [system-bom.md](system-bom.md), [what-works-today.md](what-works-today.md), [troubleshooting.md](troubleshooting.md), [bench-test-checklist.md](bench-test-checklist.md) |
| Hardware | [hardware/docs/specifications.md](../hardware/docs/specifications.md), [hardware/docs/hardware-design.md](../hardware/docs/hardware-design.md), [hardware/docs/bom.md](../hardware/docs/bom.md) |
| Software | [software/docs/software-overview.md](../software/docs/software-overview.md), [software/docs/hardware-interface.md](../software/docs/hardware-interface.md), [software/docs/vision-plan.md](../software/docs/vision-plan.md), [software/docs/shot-record-format.md](../software/docs/shot-record-format.md) |
| Vision software | [software/docs/vision-design.md](../software/docs/vision-design.md), [software/docs/vision-frames.md](../software/docs/vision-frames.md), [software/docs/calibration-fixture-spec.md](../software/docs/calibration-fixture-spec.md) |
