# FlopShot safety

## 1. About this document

This document gives the hazards of the FlopShot system.
Read it before you assemble or operate the system.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.

No person did a safety analysis of this design.
This document is not a safety analysis.

## 2. Infrared radiation

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. DO NOT LOOK AT THE EMITTERS WHEN THE BOARD HAS POWER. THE RADIATION CAN CAUSE INJURY TO YOUR EYES.**

- The strobe has eight emitters. Each flash is short, but the current is high.
- Your eyes do not close because you cannot see the radiation.
- Use a camera to see if the strobe operates.
- Do an exposure calculation to IEC 62471 before you operate the strobe at full current.
- Install a shunt on J10 pins 1-2 (SAFE) when you do work on the board. In this condition the strobe cannot flash.
- The hardware keeps each flash to a maximum time. This function protects the emitters. It is not an eye safety function.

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
