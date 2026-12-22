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
- The watch flashes add to the flashes of the shots. A shot gives a maximum of 16 flashes, and the firmware does not give watch flashes during a shot. Thus the sum stays much less than the failure condition. Section 2.4 gives the sum for a shot pattern of 7 flashes.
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

- The pattern of 7 flashes stays much less than the limits at 100 mm and at 77 mm.
- One flash stays the largest result for the retina. The 7 flashes together give less than one flash, because the limit increases with the time.
- IEC 62471:2006 has no correction for a sequence of pulses. The laser standard has one: the limit of one pulse multiplied by the number of pulses to the power -0.25 (not less than 0.2). This is a check only. With this correction, one flash of 52 microseconds in one shot of 7 flashes gives 3.6 % of the limit at 100 mm and 4.6 % at 77 mm. With all the flashes of 10 seconds (one shot each 10 seconds and 10 watch flashes per second, 107 flashes) it gives 7.1 % at 100 mm and 9.2 % at 77 mm. With the bound of 10 shots each second (801 flashes) it gives 11 % at 100 mm and 14 % at 77 mm.
- An independent reviewer did the calculation again from the inputs on 10 December 2026 and got the same results for the radiation. The reviewer did not examine the inputs: the radiation of the brightest part, the dimension of the source and the assumption that the radiation increases in proportion to the current.
- The failure condition (section 2.1) stays the worst case. The distance of 77 mm does not change. The rule of 100 mm (section 2) does not change.
- With flashes of 12 microseconds and one shot each 10 seconds, the shots add approximately 0.02 W/m2 to the watch flashes at 100 mm.
- The emitter has a rating of 3 A for pulses of 100 microseconds at a duty cycle of 10 %. The pattern has a duty cycle of 0.6 % with flashes of 12 microseconds and 2.6 % with flashes of 52 microseconds.
- The owner permits a maximum of 8 flashes (10 December 2026). The same file gives the results for 8 flashes that are 1500, 1750 or 2000 microseconds apart, with flashes of 52 microseconds. At 100 mm: one flash stays the largest result for the retina (2.2 %), the 8 flashes together give 0.26 % to 0.33 %, and one shot each 10 seconds with the watch flashes gives 1.9 W/m2 at the cornea. With flashes of 12 microseconds, flash 8 has 94 % of the current of flash 1 (worst case 93 %). The conclusions of this section are the same for these patterns.
- Firmware 0.6.1 has the default pattern of 8 flashes, 1750 microseconds apart, 12 microseconds wide (owner decision of 12 December 2026: test this pattern first). This pattern is in the range of this section. The firmware limits (16 flashes, 401 microseconds or more apart) do not change: a person who sets a pattern outside the range of this section must do the calculation again.
- A pattern with more than 8 flashes, or with less than 1500 microseconds between the flashes, needs the calculation again. The command `python3 eye_safety_shot_pattern.py <count> <period_us>` does it.
- The calibration flashes of the session calibration are not in this calculation. Task V3-T9 gives their calculation. Do not use calibration flashes before that calculation is done.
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
