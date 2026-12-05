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
- It measures the spin of the ball in a later version.

Version 1 does not measure the club.
Version 1 is not for putts and is not for use outdoors.

## 3. Portions of the system

FlopShot has a hardware portion and a software portion.

| Portion | Contents | Folder | Status |
| --- | --- | --- | --- |
| Hardware | The timing and strobe board, the cameras, the lenses, the radar module, the power supply | [hardware/](../hardware/) | The board design is at revision K. No board exists at this time. |
| Software | The controller firmware and the computer software | [software/](../software/) | No code exists at this time. The requirements from the hardware are written. |

## 4. Parts of the system

| Item | Quantity | Function |
| --- | --- | --- |
| Camera, Innomaker U20CAM-9281M (OV9281 sensor, global shutter, monochrome, USB) | 2 | Records the images of the ball. Has a trigger input and a strobe output. |
| Lens, M12 mount, 4 mm focal length | 2 | One for each camera. |
| Band-pass filter, 850 nm | 2 | Lets only the strobe light go into the camera. |
| Timing and strobe board | 1 | Controls the cameras and the strobe. Holds the trigger sensors. |
| ESP32-S3 development board (ESP32-S3-DevKitC-1 pin sequence, WROOM-1 N16R8 module) | 1 | Controller. Installs in two sockets on the board. Operates the controller firmware. |
| RFbeam K-LC2 radar module | 1 | Side radar. Installs on the board by hand. |
| USB-C power supply with USB Power Delivery and a 15 V output | 1 | Supplies the strobe and the radar. |
| Computer | 1 | Operates the computer software and the simulator software. |
| Enclosure | 1 | Holds the cameras above the board. Not designed at this time. |

Cables:

| Cable | Quantity | From | To |
| --- | --- | --- | --- |
| USB | 2 | Each camera | Computer |
| USB | 1 | Controller board | Computer |
| 4 wires, JST PH | 2 | Each camera | Timing and strobe board |
| USB-C | 1 | Power supply | Timing and strobe board |

## 5. How the system operates

This sequence is the plan. No person made a test of it.

1. The player hits the ball.
2. A trigger sensor on the board gives a signal to the controller. The trigger sensor is the microphone, the optical gate or the side radar.
3. The controller sends a trigger command to the two cameras.
4. The controller commands the strobe to flash two or more times.
5. Each flash makes one sharp image of the ball in each camera.
6. The cameras send their images to the computer through USB.
7. The computer software finds the ball in the images of the two cameras.
8. The computer software calculates the speed and the launch angles of the ball.
9. The computer software sends the result to the simulator software.

The microphone gets the sound of the impact after a delay.
Sound moves 50 cm in approximately 1.5 milliseconds.
Thus the first flash occurs approximately 1.5 to 1.75 milliseconds after the impact (calculated).
The software must include this delay in its calculations.

## 6. Interfaces between the portions

| Interface | Between | Document |
| --- | --- | --- |
| Controller pins and signal rules | Board and controller firmware | [software/docs/hardware-interface.md](../software/docs/hardware-interface.md) |
| USB link | Controller firmware and computer software | Not defined at this time |
| Camera images through USB | Cameras and computer software | Not defined at this time |
| Shot data | Computer software and simulator software | Not defined at this time |

## 7. Documents

| Subject | Document |
| --- | --- |
| Full system | This document, [safety.md](safety.md), [glossary.md](glossary.md) |
| Hardware | [hardware/docs/specifications.md](../hardware/docs/specifications.md), [hardware/docs/hardware-design.md](../hardware/docs/hardware-design.md), [hardware/docs/bom.md](../hardware/docs/bom.md) |
| Software | [software/docs/software-overview.md](../software/docs/software-overview.md), [software/docs/hardware-interface.md](../software/docs/hardware-interface.md) |
