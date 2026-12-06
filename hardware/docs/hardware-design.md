# FlopShot hardware design

Applies to: timing and strobe board, revision M (6 December 2026).

## 1. About this document

This document tells you how the timing and strobe board operates.
It also gives the procedures to assemble the board and to apply power for the first time.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.
[specifications.md](specifications.md) gives the values.
[The glossary](../../docs/glossary.md) gives the technical names.

The folder [timing-strobe-board](../timing-strobe-board) contains the KiCad project.
The file `README.md` in that folder is the engineering record.
It contains more data than this document, but it does not obey the STE rules.

## 2. Status

Revision M is a design. No board of this revision exists at this time.
Revision M has the same circuit and the same parts as revision L. The board is smaller: 99 mm x 99 mm. The positions of the parts and the tracks are new.
Revision L has a different camera trigger circuit and a different strobe input circuit from revision K, and it has no optical gate input. The other circuits are the same.
No person can change a surface-mount part on this board after the assembly. Thus revision L has no option that needs a change of a surface-mount part. Headers with shunts make the selections.
Revision K changed the controller and the board layout of revision J.
The board has six emitter strings.
The radar channel Q uses the first amplifier and channel I uses the second amplifier.
Section 7 gives the board layout. Revision L had the layout of revision K, with small changes at the two camera connectors. In revision M, the flash limiter is below the controller board, and the circuits below the controller are 4 mm nearer to the top edge.
The design passed the KiCad design rule check with no errors.
The owner examined revision M in KiCad 10.0.8 on 6 December 2026. The design rule check found no errors. The electrical rule check found no errors and 21 warnings. All the warnings are about symbols that are different from the symbols in the KiCad 10 libraries. They do not change the connections. Do not update the symbols from the library.
A script compared each pad on the board with the schematic. It found no differences.
No person made a simulation of the circuits.

## 3. Design files

| File or folder | Contents |
| --- | --- |
| `timing-strobe-board.kicad_pro` | KiCad project. Open this file. |
| `timing-strobe-board.kicad_sch` | Schematic, one sheet, 13 blocks (A to M) |
| `timing-strobe-board.kicad_pcb` | Board, 4 layers |
| `GolfSim.kicad_sym`, `GolfSim.pretty/` | Project symbol library and footprint library |
| `docs/` | Schematic as a PDF file, images of the board, parts list, design review of revision F |
| `fab/rev-J/` | Files for manufacture: Gerber files, drill files, assembly parts list, placement file |
| `generator/` | Python scripts that make the schematic and the board |
| `archive/rev-F/` | Revision F, a board with 2 layers. For reference only. |

The files are in the KiCad 7 format.
KiCad 7 and later versions can open them.

## 4. Schematic blocks

### Block A: power input

J1 is a USB-C receptacle.
U10 (CH224A) asks the power supply for 15 V.
R7 (56 kilohm) sets this voltage.
The current goes through the fuse F1 and the diode D1 to the +15V supply.
D1 prevents current from the bank back into the receptacle.
D2 absorbs voltage peaks.
D3 comes on through an 11 V Zener diode when the supply is more than approximately 13 V.

**CAUTION: DO NOT REMOVE R7. WITHOUT R7 THE POWER SUPPLY CAN GIVE 20 V.**

### Block B: capacitor bank

C3 and C4 (1000 microfarad each) hold the energy for the flashes.
R2 and R3 (68 ohm each, in parallel) charge the bank from the +15V supply.
R4 (4.7 kilohm) discharges the bank when the power is off.
The discharge to less than 1 V takes approximately 30 seconds (calculated).

### Block C: emitter strings

There are six strings.
Each string has two emitters and one 3.0 ohm resistor.
The resistor connects directly to the switched bus. Revision K had a 0 ohm link in each string; revision L has none.
Use the flash time in the firmware to set the brightness.
The emitter is the JNJ-3838JID0113B90/42mil. Its maximum pulse current is 3 A.
The resistor sets the current to approximately 2.4 A (calculated). This is approximately 80 % of the maximum.
The datasheet gives the voltage and the radiation of the emitter only to 1 A. The values at 2.4 A are estimates.
The strings connect between the bank and the switch.
The centre pad of each emitter connects to its anode.
The copper below an emitter is not ground.

### Block D: strobe switch

Q1 (AOD4184A) connects the strings to ground during a flash.
U1 (UCC27511A) drives the gate of Q1.
R101 and D7 hold the supply of U1 at 12 V.
C103 (22 nanofarad) connects the logic output to the input of U1.
R34 (10 kilohm) holds the input of U1 low.
Thus a logic output that stays high cannot keep the strobe on.
R23 (10 milliohm) measures the flash current. The total flash current is approximately 15 A (calculated). TP4 then shows approximately 150 mV.
D4 absorbs the voltage peak when Q1 opens.
R24 (10 ohm) and C22 (1 nanofarad) are a snubber on the switch node. The assembler installs them. No person measured their values.

### Block E: flash limiter

The controller gives the flash command on GPIO8.
U2 makes a pulse of a maximum of 47 microseconds from each command.
U5 prevents a new pulse for approximately 300 microseconds.
U3 and U4 let the pulse go to the gate driver only when ARM is high.
R102 (1 kilohm) connects GPIO9 to ARM.
A shunt on J10 pins 1-2 connects ARM to ground.

The controller firmware must obey this rule (see also [the hardware interface document](../../software/docs/hardware-interface.md)):
Set ARM to high only when the flash command is low.
If ARM goes high while the flash command is high, U2 makes one flash.

### Block F: controller

The controller is an ESP32-S3 development board with the pin sequence of the ESP32-S3-DevKitC-1.
It installs in the sockets J2 and J3. Each socket has 22 pins. The two sockets are 25.4 mm apart.
The antenna end of the controller board points to the left. Its two USB sockets are at the right edge of the board. The plugs stay outside the board.
All signals are on J2, the row that points into the board. J3 connects only to ground.
The controller board supplies 5 V and 3.3 V to the logic on the board.
The board does not use the strapping pins, the USB pins and the PSRAM pins of the ESP32-S3.

### Block G: camera interface

The trigger input of the camera is the LED of an optocoupler. The camera has 200 ohm in series with this LED.
GPIO17 supplies the trigger current for camera A through the link R51.
GPIO11 supplies the trigger current for camera B through the link R52.
R51 and R52 are 0 ohm. The trigger current is approximately 9 mA for each camera (calculated).
The camera makes an image when the trigger goes from low to high.
Revision K had two 5 V buffers and 1 kilohm resistors in this circuit. They gave approximately 3 mA, which is less than the camera datasheet shows.
The strobe output of the camera is the transistor of an optocoupler. It is a switch to ground that is closed while the shutter is open.
R111 and R112 (4.7 kilohm) pull the two strobe lines up to 3.3 V.
R54 and R56 (1 kilohm) connect the strobe lines to GPIO15 and GPIO16.
Thus the signal at the controller is low while the shutter is open.
The strobe signal does not start a flash. It tells the firmware when the shutter is open. The firmware gives the flash command.
Revision K had a comparator (U8) in this circuit, because the level of the camera signal was not known.

### Block H: microphone trigger

U9 (LM393) is a window comparator.
Its output goes low when the microphone signal moves away from its centre voltage by more than the threshold.
RV1 adjusts the threshold.

### Block I: mounting

The board has four mounting holes and three tooling holes.
The mounting holes of revision M are not in the same positions as in revision L. [specifications.md](specifications.md) gives the positions.
Revision L has no header for an external radar converter.

### Block J: microphone

MK1 (ZTS6117) is on the front of the board.
The sound port is in the top of the part.
Make an opening in the enclosure above the port.
U11 (LMV321) amplifies the signal.
A shunt on J9 sets the gain.
A shunt on J6 pins 2-3 connects the amplifier to block H.
To use an external microphone module, remove the shunt and connect the module to J6 pin 1 (3.3 V), pin 2 (signal) and pin 4 (ground).

### Block K and block L: side radar

A1 (K-LC2) sends a 24 GHz signal and receives the reflection.
The outputs I and Q show the movement of the club and the ball.
U12 (MCP6022) amplifies the two outputs.
The first amplifier of U12 (pins 1 to 3) amplifies Q. The second amplifier (pins 5 to 7) amplifies I.
Thus the tracks from the module to the amplifier do not go across each other.
U13 (PCM1808) changes them to digital data on the I2S pins. Q is the left channel. I is the right channel.
U14 (78M05) makes 5 V for the radar section from the +15V supply.
The data output of U13 connects directly to GPIO4.

### Block M: safety, access and synchronization

This block is new in revision G.
It contains the SAFE header (J10), the debug header (J12) and the SYNC connector (J13).
U15 sends the flash signal to J13 at 5 V logic.
A second radar unit can use this signal.
R103 and R104 divide the bank voltage for GPIO10.

## 5. Headers and links

| Reference | Name on the board | Positions |
| --- | --- | --- |
| J9 | GAIN | No shunt: gain 5. Pins 1-2: gain 23. Pins 2-3: gain 105. |
| J10 | SAFE | Pins 1-2: the strobe cannot flash. Pins 2-3: normal operation. |
| J6 | MIC SRC | Pins 2-3 (marked INT): the microphone on the board. No shunt: an external module on pins 1, 2 and 4. |
| R51, R52 | - | 0 ohm links in the camera trigger outputs. Permanent parts. To decrease the trigger current, install a resistor in the trigger wire of the camera cable. |

## 6. Test points

| Test point | Signal | Test point | Signal |
| --- | --- | --- | --- |
| TP1 | Bank voltage (VBANK) | TP14 | Strobe signal B at the controller side of R56 |
| TP2 | Gate of Q1 | TP15 | Microphone signal at the comparator |
| TP3 | Switch node (SW) | TP16 | Microphone trigger output |
| TP4 | Flash current, 10 mV for each ampere | TP17 | +15V supply |
| TP5, TP6 | Ground | TP18 | 5 V supply of the radar section |
| TP7 | Flash command | TP19 | Radar amplifier output I (second amplifier) |
| TP8 | Output of U2 | TP20 | Radar amplifier output Q (first amplifier) |
| TP9 | Hold-off signal (HOLD) | TP22 | Trigger output to camera B |
| TP10 | Flash pulse to the gate driver circuit | TP23 to TP26 | Ground posts with a 1 mm hole |
| TP11 | ARM | | |
| TP12 | Trigger output to camera A | | |
| TP13 | Strobe signal A at the controller side of R54 | | |

## 7. Board layout

- The board has four copper layers.
- The two inner layers are ground planes. Only via holes go through them.
- The front has all the parts and the copper for the flash current.
- The back has signal tracks and a ground fill.
- The board is 99 mm wide and 99 mm high. Revision L was 100 mm wide and 103 mm high.
- The controller board is along the top edge. Its USB sockets are at the right edge.
- The radar module is in the top left corner. Its amplifier and its regulator are below its pins. The radar converter is adjacent to the amplifier, below the I2S pins of the controller.
- The emitters are at the bottom centre. The two bank capacitors are in the bottom corners.
- The MOSFET is in the centre, directly above the emitter strings. The gate driver is on its right. The current sensor is on its left.
- The flash limiter is below the controller board, between the two socket strips. It is adjacent to the flash pin and the ARM pin of the controller. Its output goes down the board to the gate driver.
- The parts of the flash limiter are not higher than 1.5 mm. The controller board in its sockets is approximately 8.5 mm above the board.
- You cannot touch the parts of the flash limiter while the controller board is in its sockets. The test points TP7, TP8 and TP9 of the flash limiter are in the row of test points.
- The ARMED lamp (D5) is at the left end of the row of test points.
- The camera connectors are on the left edge and the right edge. They are opposite each other, 75.5 mm from the top edge.
- The power input is on the right edge, below the controller board.
- The microphone circuit is on the left, below the radar circuits.
- The header DEBUG is directly below the controller pins that it uses. The connector SYNC is in the centre. The header SAFE is at the end of the row of test points.
- The strobe circuit has the same layout as in revision J, turned 180 degrees, without the row of links.
- On the front, the area of each analog circuit contains only the tracks of that circuit. Other tracks go across on the back.
- Signal tracks are 0.25 mm wide. Power tracks are 0.5 mm wide. The minimum clearance is 0.2 mm.
- Vias are 0.6 mm in diameter with a 0.3 mm hole. The solder mask covers them.
- A script made the tracks. No person examined each track.

## 8. Manufacture

The folder `fab/rev-M/` contains the files for JLCPCB.
The folders `fab/rev-L/`, `fab/rev-K/`, `fab/rev-J/`, `fab/rev-H/` and `fab/rev-G/` contain the files of older revisions. Do not use them for a new order.

| File | Use |
| --- | --- |
| `timing-strobe-board-revM-gerbers.zip` | Gerber files and drill files. Upload this file. |
| `jlcpcb-bom.csv` | Parts that the assembler installs (surface-mount parts, front side) |
| `jlcpcb-cpl.csv` | Position and rotation of each part |
| `fit-by-hand.csv` | Parts that you install by hand |
| `assembly-notes.txt` | Text for the order remarks |

Order a board with 4 layers, 1.6 mm thickness and covered vias.

**CAUTION: MAKE SURE THAT EACH PART HAS THE CORRECT ROTATION IN THE PLACEMENT PREVIEW OF THE ASSEMBLER. NO PERSON COMPARED THE ROTATIONS IN THE PLACEMENT FILE WITH THE PREVIEW.**

For the emitters D10 to D21, the placement file gives a rotation of 90. The footprint of the assembler for this part has three pads and a mark "+" adjacent to pad 1. In the preview, pad 3 must be at the top of each emitter, adjacent to the short white line. The mark "+" must point to the bottom edge of the board. If the mark "+" is at the top, change the rotation to 270.

**CAUTION: THE EMITTERS CAN GO THROUGH THE REFLOW OVEN ONE TIME ONLY. USE THE EMITTERS IN LESS THAN 24 HOURS AFTER YOU OPEN THE BAG.**

## 9. Procedure: install the parts by hand

Do the polarity check of the emitters before you install parts and before you connect the USB-C power supply.
No person did this check on a real board.

**WARNING: THE EMITTERS GIVE INFRARED RADIATION THAT YOU CANNOT SEE. DO NOT LOOK AT THE EMITTERS DURING THIS CHECK. USE THE CAMERA OF A TELEPHONE.**

1. Set a laboratory power supply to 5.0 V. Set its current limit to 50 mA.
2. Connect the positive output to TP1 (VBANK). Connect the negative output to TP3 (SW).
3. Make sure that the power supply shows 5.0 V. Other circuits on the board also use some of the current.
4. Decrease the light in the room. Look at the emitters through the camera of a telephone.
5. If all twelve emitters give light, the polarity is correct. Disconnect the laboratory power supply. The check is complete.
6. If you see no light, increase the voltage slowly. Do not go above 6.0 V.
7. If the emitters give light, the polarity is correct. If a pair of emitters gives no light at 6.0 V, or if no emitter gives light, do not connect the USB-C power supply. The polarity of these emitters is possibly incorrect.
8. Disconnect the laboratory power supply.

The maximum reverse voltage of an emitter is 5 V. At 5.0 V, an emitter with the incorrect polarity stays in this limit. Above 5.0 V, one emitter with the incorrect polarity can get more than 5 V. The current limit keeps the power low.

Then install the parts:

**CAUTION: THE RADAR MODULE IS SENSITIVE TO STATIC ELECTRICITY. USE A GROUNDED SOLDERING IRON AND A WRIST STRAP.**

1. Install the sockets J2 and J3.
2. Install the headers J6, J9, J10 and J12.
3. Install the connector J13.
4. Put the radar module A1 on the front of the board with its cover against the board.
5. Make sure that the pin row of the module is at the bottom of the module, adjacent to the amplifier.
6. Solder the five pins of the module.
7. Install a shunt on J6 pins 2-3 (marked INT). This connects the microphone on the board.

If you install the emitters by hand, obey these steps:

1. Look at the top of the emitter. You can see a narrow strip through the lens. The strip is not at the centre of the lens. The strip is on the side of the cathode. Use a diode tester to make sure.
2. Look at the bottom of the emitter. The cathode pad is the outer pad that is 0.5 mm wide. The other outer pad is 0.4 mm wide.
3. Find the short white line above the footprint on the board. This line is on the side of the cathode.
4. Put the emitter on the footprint with the cathode pad on the side of the white line.
5. Do this for all twelve emitters. All twelve point in the same direction.
6. Do not touch the lens with the soldering iron. Do not push on the lens.

**CAUTION: AN EMITTER IN THE OPPOSITE DIRECTION CAN CAUSE DAMAGE TO THE EMITTER. USE A DIODE TESTER ON ONE EMITTER BEFORE YOU INSTALL THE EMITTERS. THE CATHODE IS THE UPPER PAD OF THE FOOTPRINT WHEN THE TEXT "IR STROBE" IS AT THE BOTTOM.**

## 10. Procedure: apply power for the first time

**WARNING: THE EMITTERS GIVE INFRARED RADIATION THAT YOU CANNOT SEE. DO NOT LOOK AT THE EMITTERS WHEN THE BOARD HAS POWER.**

1. Install a shunt on J10 pins 1-2 (SAFE).
2. Do not install the controller board.
3. Connect the USB-C power supply to J1.
4. Make sure that D3 ("15V OK") comes on.
5. Measure the voltage at TP17. The voltage must be between 14 V and 15 V.
6. If the voltage is more than 16 V, disconnect the power supply immediately. Then examine R7.
7. Measure the voltage at TP1. The voltage must be between 14 V and 15 V.
8. Measure the voltage at TP18. The voltage must be between 4.8 V and 5.2 V.
9. Disconnect the power supply.
10. Wait 30 seconds.
11. Measure the voltage at TP1. Continue only when the voltage is less than 1 V.
12. Install the controller board with its USB sockets at the right edge of the board. The text "ANTENNA END" and "USB END" on the board shows the direction.
13. Connect the controller board to the computer.
14. Connect the USB-C power supply to J1.
15. Keep the shunt on J10 pins 1-2 until the firmware is correct.

## 11. Items that are open

Do these items before you order the board:

- Examine the twelve emitters in the placement preview of the assembler. Section 8 gives the correct result.
- The pin sequence of the controller board agrees with the pin sheet of the seller. Read the pin labels on one controller board again before you order.
- Make the two camera cables. The camera has two headers with two pins each. Connect pin 1 of J4 or J5 to the positive trigger pin and pin 3 to the positive strobe pin. Pins 2 and 4 are the negative pins.
- Examine the placement preview of the assembler.

These items are complete (6 December 2026):

- The JNJ datasheet shows the cathode side of the emitter in three drawings: the top view, the pad view and the tape. The footprint of JLCPCB for this part agrees. The cathode land on the board agrees.
- The footprint of the K-LC2 module agrees with the RFbeam datasheet, revision 2.3: dimensions, pin sequence and direction. The datasheet does not give the distance from the edge of the module to its pin row. This distance changes only the position of the printed outline.
- The owner measured the controller board. It is 56.5 mm long. The footprint agrees.
- The owner did the design rule check and the electrical rule check in KiCad 10.0.8. Section 2 gives the results.

These items stay open until a board exists:

- No person tested the polarity of a real emitter. Do the polarity check in section 9 before you apply power.
- Compare the noise of the radar signal with the radio of the controller on and with the radio off. The antenna of the controller is approximately 10 mm from the radar module.
- The CH224A with a 56 kilohm resistor was not tested.
- The footprint of the CH224A has a centre pad of 2.1 mm x 3.3 mm. The package dimension sheet of WCH gives this dimension for the eSSOP10 package. No person compared the footprint with a real part. Examine the solder joint of the centre pad on the first board.
- No independent person examined revision G, revision H, revision J, revision K, revision L or revision M. The design review in `docs/` is for revision F.
- The eye safety result is a calculation. No person measured the radiation of the emitters.
- The current in the strings at 2.4 A is an estimate. Measure the flash current at TP4.
- The flash limiter is below the controller board. No person measured the effect of the controller board on the flash limiter. Measure the maximum flash time at TP8 while the radio of the controller operates.
- A script made the board layout of revision K, revision L and revision M. Make sure that three USB-C plugs go into the three sockets on the right edge at the same time.
