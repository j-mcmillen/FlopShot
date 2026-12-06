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
- Install a shunt on J10 pins 1-2 (SAFE) when you do work on the board. In this condition the strobe cannot flash.
- The hardware keeps each flash to a maximum time. The resistors R2 and R3 keep the continuous current low. Do not change these parts.

### 2.1 Exposure calculation for revision J, revision K and revision L

Revision K and revision L have the same emitters, the same currents and the same hardware limits as revision J. Thus the result is the same.
The calculation uses the procedure of the ams-OSRAM application note AN090 and the limits of IEC 62471:2006.
The inputs are the datasheet of the emitter and the hardware limits of the board.
The file `hardware/timing-strobe-board/generator/eye_safety_revJ.py` gives the calculation.

| Condition | Distance from the emitters | Result |
| --- | --- | --- |
| One flash at the maximum current | 200 mm | 1.1 % of the limit for the retina |
| One flash at the maximum current | 100 mm | 2.2 % of the limit for the retina |
| Flashes at the maximum rate | 100 mm | 1.3 % of the limit for the retina |
| Failure: the switch stays on | 200 mm | 15 % of the limit for the cornea |
| Failure: the switch stays on | 100 mm | 60 % of the limit for the cornea |
| Failure: the switch stays on | 77 mm | 100 % of the limit for the cornea |

- The failure condition gives the largest exposure. R2 and R3 set this value. The quantity of emitters does not change it.
- The result for one flash is the result for one emitter. The quantity of emitters does not change it.
- The calculation assumes that the brightest emitter gives 30 % more radiation than the typical value. The datasheet does not give a maximum.
- The datasheet gives the radiation only to a current of 1 A. The calculation assumes that the radiation increases in proportion to the current.
- No person measured the radiation.

## 3. Electrical energy

**CAUTION: THE CAPACITOR BANK HOLDS ENERGY AFTER YOU DISCONNECT THE POWER SUPPLY. WAIT 30 SECONDS. THEN MEASURE THE VOLTAGE AT TP1 BEFORE YOU DO WORK ON THE BOARD.**

- The maximum voltage on the board is 15 V in normal operation.
- If R7 is not installed, the power supply can give 20 V. Do not remove R7.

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
