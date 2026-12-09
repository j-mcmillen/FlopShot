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
- These failures can cause this condition: a short circuit in the switch Q1, a gate driver that stays on, a tool that connects the switch node (TP3) to ground, solder or a tool that connects the 12 V supply of the gate driver to its input (the left pads of C20 and C103 are 0.6 mm apart), or firmware that gives flashes without a stop at the maximum rate.
- You cannot see the radiation. Revision N has a red lamp with the text "IR ON" (D8), at the left end of the emitter block. This lamp gives a continuous light in this condition. The lamp ARMED shows only the ARM signal.
- If the lamp IR ON gives a continuous light, disconnect the USB-C power supply immediately. Keep your eyes away from the emitters.
- One flash gives a very short light of this lamp. This is normal.
- During the watch frames of firmware 0.5.0, the lamp blinks at the rate of the watch flashes (section 2.3). At 10 flashes per second you can see each blink. This is normal. A continuous light is not normal.
- The lamp IR ON is an aid. Do not use a dark lamp as proof that the emitters are off.
- The shunt on J10 pins 1-2 (SAFE) does not prevent this condition if the cause is in the switch or the gate driver.
- At 100 mm, the exposure of the cornea and the lens is 60 % of the limit for a long exposure. At 77 mm it is 100 % of the limit.
- At 50 mm, the exposure is more than the limit after 6 to 11 minutes. At 20 mm, it is more than the limit after 1 to 2 minutes.
- Children and animals can come very near to the emitters and can look at them for a long time. Put the system where they cannot do this, or put a cover or a barrier in front of the emitters that keeps this distance.
- Do not let the system have power when no person is there to monitor it.
- Disconnect the USB-C power supply when you do not use the system. Without this power supply, the emitters cannot come on.
- The owner kept R2 and R3 at 68 ohm in revision N. A larger value decreases the distance, but the bank then charges more slowly.

### 2.2 Exposure calculation for revision J to revision N

Revision K, revision L, revision M and revision N have the same emitters, the same currents and the same hardware limits as revision J. Thus the result is the same.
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

- The failure condition gives the largest exposure. R2 and R3 set this value. The quantity of emitters does not change it.
- Firmware that gives flashes without a stop at the maximum rate gives approximately 90 % of the exposure of the failure condition.
- The limit for the cornea in the table is the limit for an exposure of more than 1000 seconds (100 W/m2).
- With typical emitters, the distance in the failure condition is approximately 60 mm. The value of 77 mm is for emitters that give 30 % more radiation than the typical value. Use 77 mm.
- The result for one flash is the result for one emitter. The quantity of emitters does not change it.
- The calculation assumes that the brightest emitter gives 30 % more radiation than the typical value. The datasheet does not give a maximum.
- The datasheet gives the radiation only to a current of 1 A. The calculation assumes that the radiation increases in proportion to the current.
- No person measured the radiation.

### 2.3 Watch flashes

Firmware 0.5.0 can give watch flashes while it waits for a ball. A watch flash lets the cameras see the ball through the 850 nm filter ([controller link](../software/docs/controller-link.md), section 8).

**CAUTION: THE WATCH FLASHES OCCUR WHILE A PERSON PUTS THE BALL ON THE TEE. THE HANDS AND POSSIBLY THE HEAD OF THIS PERSON ARE NEAR THE EMITTERS AT THIS TIME. CHILDREN AND ANIMALS CAN ALSO BE NEAR THE TEE.**

- The firmware gives watch flashes only after the user arms the strobe (key R in the capture app). The detection of the ball never arms the strobe.
- The firmware gives watch flashes only in a normal arm. It does not give them in bench arm or when the strobe is disarmed.
- The firmware gives a maximum of 10 watch flashes per second (rule R11). The strobe module enforces this limit itself. The settings cannot change it. The settings permit less than 10 watch flashes per second. The capture app uses 9.5 watch flashes per second.
- Each watch flash is 40 microseconds or less. The hardware stops a flash after a maximum of 52 microseconds.
- The watch flashes stop when the app finds the ball and opens the ball gate, during a shot and the lock-out, and at `stop` or `disarm`. They also stop at the end of the arm time.
- The watch flashes continue while the gate is closed. This can be all of the arm time: 600 seconds after the last arm or extension, and with automatic extensions up to `auto_limit_s` (3600 seconds as standard).
- During the watch flashes, the lamp IR ON (D8) blinks at the rate of the watch flashes. At 10 flashes per second you can see each blink. A continuous light still shows a fault (section 2.1). Disconnect the USB-C power supply immediately.

The calculation uses the method of section 2.2. It uses the worst-case values. Each flash is 52 microseconds (the hardware limit). The current is 2.9 A (the worst corner), and the emitter is the brightest part (30 % more radiation than the typical value). The file `hardware/timing-strobe-board/generator/eye_safety_revJ.py` gives the calculation (the lines "watch flashes"). The value for 40 flashes per second is only for comparison. The firmware does not permit it.

| Watch flashes | Cornea at 100 mm | Part of the exposure of the failure condition | Distance for 100 W/m2 (limit for a long exposure) | Retina, long exposure |
| --- | --- | --- | --- | --- |
| 9.5 per second (the setting of the capture app) | 1.6 W/m2 of 100 W/m2 (1.6 %) | Approximately 3 % | 13 mm | 0.11 % of the limit |
| 10 per second (the firmware limit) | 1.7 W/m2 of 100 W/m2 (1.7 %) | Approximately 3 % | 13 mm | 0.12 % of the limit |
| 40 per second (comparison) | 6.9 W/m2 of 100 W/m2 (6.9 %) | Approximately 11 % | 26 mm | 0.46 % of the limit |

- The limits in the table are the limits for a long exposure (more than 1000 seconds for the cornea, more than 10 seconds for the retina). Thus the time of the watch flashes does not change the result.
- Keep the rules of section 2: 100 mm or more between the emitters and the eyes of persons and animals, and 77 mm for the failure condition (section 2.1).
- The failure condition (section 2.1) stays the worst case. The distance of 77 mm does not change.
- The watch flashes add to the flashes of the shots. A shot gives a maximum of 16 flashes, and the firmware does not give watch flashes during a shot. Thus the sum stays much less than the failure condition.
- No person measured the radiation.

## 3. Electrical energy

**CAUTION: THE CAPACITOR BANK HOLDS ENERGY AFTER YOU DISCONNECT THE POWER SUPPLY. WAIT 30 SECONDS. THEN MEASURE THE VOLTAGE AT TP1 BEFORE YOU DO WORK ON THE BOARD.**

- The maximum voltage on the board is 15 V in normal operation.
- With an incorrect value of R7, the power supply can give 20 V or more. Do not remove R7 and do not change it.
- The firmware must not arm the strobe if the bank voltage is more than 15.8 V. At 20 V the flash current is more than the maximum of the emitters.
- The resistors R2, R3 and R98 and the regulator U14 can be hot. If the bank has a short circuit, R2 and R3 get more power than their rating. Do not touch these parts when the board has power.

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
