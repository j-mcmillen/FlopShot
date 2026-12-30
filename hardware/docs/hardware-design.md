# FlopShot hardware design

Applies to: timing and strobe board, revision N (ordered on 6 December 2026, in use since 26 December 2026). Section 2.1 gives the differences of revision O (a design of 17 December 2026). For revision O, the procedures of section 9 and section 10 are in [the assembly guide for revision O](assembly-guide-rev-O.md).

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

### 2.1 Revision O

Revision O is a design (issue #313). No board of revision O exists. No person measured it. Three independent reviewers examined the first layout of revision O, and two independent reviewers examined the second layout (pull request #315, 18 December 2026). The corrections of the two reviews are in the board. The KiCad project folder now contains revision O. Revision N is in the folder `archive/rev-N/` and its files for manufacture stay in `fab/rev-N/`.

| Block | Revision O, differences from revision N |
| --- | --- |
| A: power input | Power-only USB-C receptacle (6 contacts). No 0 ohm links at U10. Fuse F1 0.75 A. |
| B: capacitor bank | Radial through-hole capacitors, 16 mm tall, 16 mm or more from the emitters. |
| C: emitter strings | No change. |
| D: strobe switch | The clamp diode D4 and a new 10 uF capacitor C23 are adjacent to the drain of Q1. This keeps the loop of the switch-off current short on a board with two layers. |
| E: flash limiter | One SN74LV123A (SOIC-16) in place of two 74LVC1G123. R33 4.53 kilohm, R35 34.0 kilohm, C30 and C34 10 nF with 1 % tolerance. Flash limit 40.0 to 50.8 microseconds, hold-off 300 to 382 microseconds (calculated over all tolerances). R36 (ARMED lamp) 2.2 kilohm: ARM gets to approximately 2.9 V (calculated). |
| F: controller | The same controller board and the same pins. The outer row of the sockets now has signals. |
| G and L: cameras | Four camera ports. C and D are an optional section with the same circuit as A and B. Through-hole connectors. |
| H and J: microphone | Electret capsule (through-hole) in place of the MEMS part. Multi-turn trimmer. |
| I: mounting | Four M3 holes in new positions. No tooling holes. Three fiducial marks (FID1 to FID3) for the alignment of the stencil. |
| K: radar | No radar circuit. Two radar expansion ports ([radar-expansion-header.md](radar-expansion-header.md)). |
| M: safety | No change in the circuit. |

- Passive parts are 0805 or larger, with land patterns for hand soldering. ICs are in leaded packages. Connectors and headers are through-hole. All parts are on the front.
- The board is 150 mm x 100 mm with two copper layers. The back is a ground plane. Below the strobe circuit, the back has only ground.
- Layout of revision O (second layout, 18 December 2026). The board hangs between the cameras the right way up. The emitters are at the top centre: the centre of the two rows is on the vertical centre line, 16.0 mm below the top edge. The bank capacitors are left and right of the emitters. The gate driver and the flash limiter are below the emitters. The controller board is at the bottom left: its USB end is at the left edge and its antenna end points to the right. The 15 V input J1 is at the left edge, 39.0 mm from the top edge. Camera ports A and C are at the right edge, B and D at the left edge, near the top. The microphone and its trigger are on the right side. The radar ports are at the bottom edge, right of the controller board. The board README gives all positions.
- Revision O mounts with the emitters at the top. The front has the text "THIS EDGE UP" at the top edge, and the back has "TOP EDGE".
- The front shows the value beside most parts, the names of the blocks, and dashed boxes with the word OPTIONAL around the optional sections.
- The build agent ran the checks on 17 and 18 December 2026 in KiCad 10.0.8: electrical rule check 0 errors, 0 warnings; design rule check with the schematic parity check 0 violations, 0 unconnected pads.
- The test points have the same names as in revision N, with four new test points for cameras C and D (TP28 to TP31). TP18 to TP20 (radar) are removed.

### 2.2 Revision N

The owner has a board of revision N. The first bring-up was on 26 December 2026 (issue #37). It is in use with two cameras since 27 December 2026.
The owner ordered revision N from JLCPCB on 6 December 2026, with the Economic assembly service. Section 8.1 gives the risk of this service for the emitters.
Ten independent reviewers examined revision M on 6 December 2026. The file `docs/design-review-rev-M.md` in the KiCad project folder gives the result.
Revision N includes all the corrections of the design review but one: R2 and R3 stay at 68 ohm.
Three independent reviewers examined revision N on 6 December 2026. The file `docs/design-review-rev-N.md` gives the result. They found no fault that prevents an order. The owner decided to order revision N without more layout changes (section 11).
The parts of revision N were placed again and the tracks are new. The board dimensions, the mounting holes, the connectors and the emitters did not move.

- The placement file of revision M had incorrect rotations for seven parts and incorrect positions for three parts. Do not use the files of revision M for an order.
- R102 is 470 ohm (revision M: 1 kilohm). ARM now gets to approximately 2.7 V.
- D2 is an SMAJ20A (revision M: SMAJ16A).
- The front of the board shows the safe position of the SAFE header.
- The test point TP17 (+15V) is removed. It was 1.4 mm from the test point of ARM.
- A red lamp (D8, "IR ON") shows that the emitters are on continuously.
- The test points TP8 and TP9 connect to the flash limiter through 10 kilohm resistors (R37, R38).
- TP27 is a new test point for ARM at the controller pin.
- The test points of the switch node (TP3) and the gate (TP2) are in new positions, away from other bare pads.
- R40 and R41 are series resistors between the board and two controller pins that must be inputs.
- C106, C107 and C108 are capacitors at the pins of the radar module. R42 (0 ohm) is the only connection between the reference of the radar amplifier and ground.
- The tracks that go across the inner socket row are on the front, at the centre between two pins.
- No track goes below the PD controller U10 that is not a track of U10.
- R2 and R98 have more copper at their two pads for their heat. R3 has more copper at its bank pad.

Revision M has the same circuit and the same parts as revision L. The board is smaller: 99 mm x 99 mm. The positions of the parts and the tracks are new.
Revision L has a different camera trigger circuit and a different strobe input circuit from revision K, and it has no optical gate input. The other circuits are the same.
No person can change a surface-mount part on this board after the assembly. Thus revision L has no option that needs a change of a surface-mount part. Headers with shunts make the selections.
Revision K changed the controller and the board layout of revision J.
The board has six emitter strings.
The radar channel Q uses the first amplifier and channel I uses the second amplifier.
Section 7 gives the board layout. Revision L had the layout of revision K, with small changes at the two camera connectors. In revision M, the flash limiter is below the controller board, and the circuits below the controller are 4 mm nearer to the top edge.
Revision N passed the design rule check of KiCad 7 with no errors.
The owner examined revision N in KiCad 10.0.8 on 6 December 2026. The design rule check found no errors. The electrical rule check found no errors and 22 warnings. All the warnings are about symbols that are different from the symbols in the KiCad 10 libraries. They do not change the connections. Do not update the symbols from the library.
A script compared each pad on the board with the schematic. It found no differences.
No person made a simulation of the circuits.

## 3. Design files

| File or folder | Contents |
| --- | --- |
| `timing-strobe-board.kicad_pro` | KiCad project. Open this file. |
| `timing-strobe-board.kicad_sch` | Schematic, revision O, one sheet, 13 blocks (A to M) |
| `timing-strobe-board.kicad_pcb` | Board, revision O, 2 layers |
| `archive/rev-N/` | Revision N (ordered): project, parts list, schematic as a PDF file, images |
| `GolfSim.kicad_sym`, `GolfSim.pretty/` | Project symbol library and footprint library |
| `docs/` | Schematic as a PDF file, images of the board, parts list, design reviews of revision N, revision M and revision F |
| `fab/rev-O/` | Revision O: Gerber files, drill files, kit parts list |
| `fab/rev-N/` | Revision N: files for manufacture: Gerber files, drill files, assembly parts list, placement file |
| `generator/` | Python scripts that make the schematic and the board |
| `archive/` | Revision F (a board with 2 layers) to revision N. For reference. |

Revision O was made with KiCad 10. Open it in KiCad 10. The archived revisions are in the KiCad 7 format.

The blocks, headers, test points and layout in sections 4 to 7 are for revision N. Section 2.1 gives the differences of revision O. In revision O the board is turned: left, right, top and bottom in sections 4 to 7 are not correct for revision O.

## 4. Schematic blocks

### Block A: power input

J1 is a USB-C receptacle.
U10 (CH224A) asks the power supply for 15 V.
R7 (56 kilohm) sets this voltage.
The current goes through the fuse F1 and the diode D1 to the +15V supply.
D1 prevents current from the bank back into the receptacle.
D2 absorbs voltage peaks.
D3 comes on through an 11 V Zener diode when the supply is more than approximately 13 V.

D2 is an SMAJ20A. It does not conduct at 20 V.

**CAUTION: DO NOT REMOVE R7. WITH AN INCORRECT VALUE OF R7 THE POWER SUPPLY CAN GIVE 20 V OR MORE. THE DATASHEET DOES NOT GIVE THE VOLTAGE WITHOUT R7.**

### Block B: capacitor bank

C3 and C4 (1000 microfarad each) hold the energy for the flashes.
R2 and R3 (68 ohm each, in parallel) charge the bank from the +15V supply.
R2 and R3 also set the continuous current if the strobe stays on because of a failure. This current is approximately 0.3 A. [The safety document](../../docs/safety.md) gives the hazard.
If the bank has a short circuit, each resistor gets approximately 3.1 W. This is more than its rating of 2 W. No part protects the resistors in this condition.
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
A connection between the 12 V supply of U1 and the input of U1 keeps the strobe on. The pads of C20 and C103 are 0.6 mm apart at this point. Section 6.1 gives the warning.
R23 (10 milliohm) measures the flash current. The total flash current is approximately 15 A (calculated). TP4 then shows approximately 150 mV.
D4 absorbs the voltage peak when Q1 opens.
R24 (10 ohm) and C22 (1 nanofarad) are a snubber on the switch node. The assembler installs them. No person measured their values.

### Block E: flash limiter

The controller gives the flash command on GPIO8.
U2 makes a pulse of a maximum of 47 microseconds from each command.
U5 prevents a new pulse for approximately 300 microseconds.
U3 and U4 let the pulse go to the gate driver only when ARM is high.
R102 (470 ohm) connects GPIO9 to ARM.
A shunt on J10 pins 1-2 connects ARM to ground.
The shunt prevents only the flashes that the controller commands. It does not prevent light from the emitters if Q1 has a short circuit, if U1 stays on, or if a tool connects the switch node to ground.
D5 (ARMED) shows the level of ARM. D8 (IR ON, block M) shows that the emitters are on.
R37 and R38 (10 kilohm) connect the output of U2 and the hold-off signal to the test points TP8 and TP9. Thus a probe or a solder bridge at these test points cannot change the signals of the flash limiter.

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
R41 (470 ohm) connects the two comparator outputs to GPIO18. It protects the comparator if the firmware makes GPIO18 an output.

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
R40 (100 ohm) connects the data output of U13 to GPIO4. It protects U13 if the firmware makes GPIO4 an output.
C106, C107 and C108 (100 picofarad) are at the I pin, the Q pin and the VCO pin of the module. They decrease the radio signals that the pins pick up.
The gain resistors of the two amplifiers connect to ground through C83 and C87. The net RAD_REF connects these capacitors to ground at one point only: R42 (0 ohm), below the ground pin of the module. Thus the flash current in the ground planes does not add a voltage to the radar signal.

### Block M: safety, access and synchronization

This block is new in revision G.
It contains the SAFE header (J10), the debug header (J12) and the SYNC connector (J13).
U15 sends the flash signal to J13 at 5 V logic.
A second radar unit can use this signal.
R103 and R104 divide the bank voltage for GPIO10.
D8 (red, "IR ON") and R39 (1 kilohm) connect between the bank and the switch node, adjacent to D4.
D8 comes on while the switch node is low. This is the condition in which the emitters are on.
One flash gives a very short red light that you can possibly see. This is normal. If D8 gives a continuous light, the emitters are on continuously: disconnect the USB-C power supply and keep away from the emitters.
Flashes at a rate of more than approximately 50 in one second also look continuous.
D8 also comes on during the polarity check of the emitters (section 9.2).

## 5. Headers and links

| Reference | Name on the board | Positions |
| --- | --- | --- |
| J9 | GAIN | No shunt: gain 5. Pins 1-2: gain 23. Pins 2-3: gain 105. |
| J10 | SAFE, PARK | Pins 1-2 (marked SAFE, with a line below the two pins): the controller cannot command a flash. Pins 2-3 (pin 3 is marked PARK): normal operation. |
| J6 | MIC SRC | Pins 2-3 (marked INT): the microphone on the board. No shunt: an external module on pins 1, 2 and 4. |
| R51, R52 | - | 0 ohm links in the camera trigger outputs. Permanent parts. To decrease the trigger current, install a resistor in the trigger wire of the camera cable. |

## 6. Test points

The documents use the test point numbers. The board shows the name of the signal at most test points, not the number. Use the column "Printed on the front" to find the test point on the board. The back of the board gives the full list.

| Test point | Printed on the front | Signal |
| --- | --- | --- |
| TP1 | VBANK | Bank voltage |
| TP2 | GATE_Q | Gate of Q1. Adjacent to the gate pin of Q1. |
| TP3 | SW | Switch node. At the left end of the emitter block, adjacent to D4 and to the lamp IR ON. |
| TP4 | ISENSE | Flash current, 10 mV for each ampere |
| TP5, TP6 | GND | Ground |
| TP7 | FLASH_CMD | Flash command |
| TP8 | TP8 | Output of U2, through 10 kilohm |
| TP9 | TP9 | Hold-off signal (HOLD), through 10 kilohm |
| TP10 | TP10 | Flash pulse to the gate driver circuit |
| TP11 | ARM | ARM, at the flash limiter side of R102 |
| TP12 | FSIN_A | Trigger output to camera A |
| TP13 | STB_A | Strobe signal A at the controller side of R54 |
| TP14 | STB_B | Strobe signal B at the controller side of R56 |
| TP15 | MIC_IN | Microphone signal at the comparator |
| TP16 | MIC_TRIG_N | Microphone trigger output, at the controller side of R41 |
| TP18 | RAD_5V | 5 V supply of the radar section |
| TP19 | RAD_IA | Radar amplifier output I (second amplifier) |
| TP20 | RAD_QA | Radar amplifier output Q (first amplifier) |
| TP22 | FSIN_B | Trigger output to camera B |
| TP23 to TP26 | GND | Ground posts with a 1 mm hole |
| TP27 | TP27 | ARM at the controller pin (controller side of R102) |

- The row of test points below the controller board has this sequence from left to right: FLASH_CMD (TP7), TP10, TP8, TP9, ARM (TP11), TP27.
- There is no TP17 and no TP21. Revision M had a test point TP17 for the +15V supply. It was 1.4 mm from TP11 (ARM), and a probe that touched the two pads put 15 V on the flash limiter.
- To measure the +15V supply, put the positive probe on the lower pad of D2 or on the left pad of C1. Put the negative probe on TP6, which is adjacent to C1.
- TP9 is 1.4 mm above a bare pad of R5 that has the voltage of the power input. A probe that touches the two pads cannot cause damage, because TP9 connects through 10 kilohm.
- When the SAFE shunt is installed, TP11 stays at 0 V. Use TP27 to see the ARM output of the controller.
- If a tool connects TP3 (switch node) to ground, the emitters come on. No bare pad of a different net is nearer than 3.7 mm to TP3. Put tape on TP3 when you do not use it.

### 6.1 Instruments

The procedures in this document need a multimeter, a logic analyser and a laboratory power supply (15 V, with an adjustable current limit). They do not need an oscilloscope.
A logic analyser with 8 channels and a sample rate of 24 MHz is sufficient. One sample is then approximately 0.04 microseconds. A sample rate of 4 MHz is also sufficient.

**CAUTION: THE INPUTS OF A LOGIC ANALYSER ARE FOR 5 V OR LESS. DO NOT CONNECT A LOGIC ANALYSER TO TP1, TP2, TP3, D2 OR C1. THESE POINTS HAVE 12 V TO 15 V.**

| Instrument | Test points |
| --- | --- |
| Multimeter | TP1, TP3, TP11, TP18, TP27, the +15V supply at D2 or C1, and all ground points. Also TP15, TP19 and TP20 for the DC level only (approximately 1.65 V, 2.5 V and 2.5 V). |
| Logic analyser | TP7, TP8, TP9, TP10, TP11, TP27 (flash limiter, 3.3 V logic). TP12, TP13, TP14, TP22 (cameras). TP16 (microphone trigger). J13 pin 1 (the flash pulse at 5 V logic). |
| Oscilloscope only | TP2 (gate of Q1, 12 V pulses) and TP4 (flash current, 150 mV pulses). The procedures do not use these two test points. |

- TP8 and TP9 connect through 10 kilohm. A logic analyser and a multimeter read the correct level through this resistance.
- Connect the ground of the logic analyser to a ground post (TP23 to TP26).
- Without an oscilloscope, you cannot measure the flash current at TP4. Section 10.4 gives an estimate from the bank voltage.
- If you use TP4, put tape on C22 and R24 first. These parts are 1.2 mm to 1.7 mm from TP4. A probe that touches TP4 and one of them connects the switch node to ground through 10 ohm, and the emitters come on.
- To measure the 12 V supply of the gate driver, use the left pad of R101. Do not use C20.

**WARNING: THE LEFT PAD OF C20 (12 V) IS 0.6 MM FROM THE LEFT PAD OF C103 (INPUT OF THE GATE DRIVER). A PROBE OR SOLDER THAT CONNECTS THESE TWO PADS KEEPS THE EMITTERS ON CONTINUOUSLY. THE FLASH LIMITER AND THE SAFE SHUNT CANNOT STOP THIS. DO NOT PUT A PROBE ON C20 OR C103 WHEN THE BOARD HAS POWER.**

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
- The parts of the flash limiter are not higher than 1.5 mm. With socket strips that are 8.5 mm high, the bottom of the controller board is approximately 11 mm above the board.
- You cannot touch the parts of the flash limiter while the controller board is in its sockets. The test points of the flash limiter are in the row of test points.
- Five tracks of the flash limiter go across the inner socket row: the flash command, the flash pulse, ARM and the two tracks to TP8 and TP9. Each track is on the front, at the centre between two pins, 0.395 mm from each pad. No other track goes between two pins of this row. On the back, no track of a different net is nearer than 1.0 mm to a pin of this row.
- The flash pulse goes between the two pins that the board does not use.
- The ARMED lamp (D5) is on the right of the FlopShot name, above the test points of ARM.
- The lamp IR ON (D8) is at the left end of the emitter block, adjacent to D4.
- The camera connectors are on the left edge and the right edge. They are opposite each other, 75.5 mm from the top edge.
- The power input is on the right edge, below the controller board.
- The microphone circuit is on the left, below the radar circuits.
- The header DEBUG is directly below the controller pins that it uses. The connector SYNC is in the centre. The header SAFE is at the end of the row of test points.
- The strobe circuit has the same layout as in revision J, turned 180 degrees, without the row of links.
- On the front, the area of each analog circuit contains only the tracks of that circuit. Other tracks go across on the back.
- Signal tracks are 0.25 mm wide. Power tracks are 0.5 mm wide. The minimum clearance is 0.2 mm.
- Vias are 0.6 mm in diameter with a 0.3 mm hole. The solder mask covers them.
- A script made the tracks. A person drew the five tracks across the socket row and some short tracks of the flash limiter. An independent reviewer measured the new tracks on 6 December 2026. No person examined each track.

## 8. Manufacture

The folder `fab/rev-N/` contains the files for JLCPCB.

**CAUTION: DO NOT USE THE FOLDER `fab/rev-M/` FOR AN ORDER. ITS PLACEMENT FILE INSTALLS THE TWO BANK CAPACITORS IN THE INCORRECT DIRECTION.**

The folders of older revisions contain files for reference only. Do not use them for a new order.

| File | Use |
| --- | --- |
| `timing-strobe-board-revN-gerbers.zip` | Gerber files and drill files. Upload this file. |
| `jlcpcb-bom.csv` | Parts that the assembler installs (surface-mount parts, front side): 55 part numbers, 169 parts |
| `jlcpcb-cpl.csv` | Position and rotation of each part |
| `fit-by-hand.csv` | Parts that you install by hand |
| `assembly-notes.txt` | Text for the order remarks (10 points) |

Order a board with 4 layers, 1.6 mm thickness and covered vias.

### 8.1 Type of assembly

The assembler has two services: Economic and Standard.

| Item | Economic | Standard |
| --- | --- | --- |
| Reflow temperature | 255 °C ± 5 °C. You cannot adjust it. | 240 °C ± 5 °C |
| Rails and fiducial marks | Not necessary | Necessary |
| Price in the quotes of 6 December 2026 (without transport) | 150.39 dollars | 222.37 dollars |

The datasheet of the emitter permits 245 °C for 10 seconds.
Thus the Economic service is hotter than the limit of the emitter by 5 °C to 15 °C.

The owner ordered the first boards with the Economic service because of the price. The owner accepted this risk:

- Heat can cause damage to the lens or to the connections in an emitter. The emitter can have less radiation, or it can fail early.
- The assembler accepted this emitter for the Economic service. This is not a guarantee.
- No person can replace an emitter on this board.
- No person found the reflow limit of the bank capacitors C3 and C4.

Section 9.2 has a check of the brightness of each emitter. Do this check on the first boards.
For a subsequent order, the Standard service is the safer selection.
The Standard service needs rails on the board edges and fiducial marks. The assembler can add them. Point 9 of `assembly-notes.txt` asks for this.
Put the rails on the top edge and the bottom edge. The left edge and the right edge have connectors.
Rails of 5 mm increase the panel to 99 mm x 109 mm. The price of the board can change with this size. Read the price in the quote.

### 8.2 Stock

Read the stock quantity of each part when you upload the parts list.
On 6 December 2026, JLCPCB had stock of each part. These parts had the smallest stock:

| Part | JLCPCB part | Stock on 6 December 2026 |
| --- | --- | --- |
| U1 (gate driver) | C2676982 | 22 |
| J4, J5 (camera connectors) | C265102 | 90 to 140 |
| D10 to D21 (emitters) | C19185848 | 1030 |
| J1 (USB-C receptacle) | C5143397 | 2680 |

The stock of U1 is small. Read this line first. Make the order soon.
If a part has no stock, order the part first and wait.
The stock number that LCSC or EasyEDA shows is not the stock of the assembler. Use the parts step of the JLCPCB order.

**CAUTION: DO NOT ACCEPT AN ORDER WITHOUT A PART. NO PERSON CAN INSTALL A SURFACE-MOUNT PART ON THIS BOARD AFTER THE ASSEMBLY.**

### 8.3 Placement preview

The rotations and the positions in the placement file come from the footprint data of JLCPCB for each part number.
The owner examined the placement preview of the assembler on 6 December 2026. All the parts in the table below were correct.

**CAUTION: MAKE SURE THAT EACH PART HAS THE CORRECT ROTATION AND POSITION IN THE PLACEMENT PREVIEW OF THE ASSEMBLER BEFORE YOU PAY.**

Examine these parts first:

| Part | Correct result in the preview |
| --- | --- |
| C3, C4 (bank capacitors) | The mark "+" of each capacitor points to the centre of the board. |
| D10 to D21 (emitters) | Pad 3 is at the top of each emitter, adjacent to the short white line. The mark "+" points to the bottom edge of the board. |
| J4, J5 (camera connectors) | The opening of each connector points away from the board. |
| J1 (USB-C receptacle) | The opening points away from the board. The body is on its pads. |
| Q1, U14 | The body is on its pads. The large tab is on the large pad. |
| U1, U3, RV1 | Each pin is on a pad. Pin 1 is at the pin 1 mark. |
| D2, D1, D4, D7 | The cathode line is on the side of the cathode mark on the board. |
| D5, D8 (red lamps) | The cathode mark is at the bottom of D5 and at the top of D8. |

If a part is incorrect in the preview, do not pay. Tell the assembler, or change the rotation in the preview.

**CAUTION: THE EMITTERS CAN GO THROUGH THE REFLOW OVEN ONE TIME ONLY. USE THE EMITTERS IN LESS THAN 24 HOURS AFTER YOU OPEN THE BAG.**

## 9. Procedure: install the parts by hand

Do the checks in section 9.1 and section 9.2 before you install parts and before you connect a power supply.
The 5 V check of the emitters (section 9.2) was not done on the board of the owner. All twelve emitters of that board gave light on 26 December 2026 (issue #37). There is no record of the other checks.

### 9.1 Resistance checks

1. Measure the resistance of R7. It must be approximately 56 kilohm.
2. Measure the resistance between TP1 (VBANK) and TP3 (SW). Then change the positions of the two probes and measure again. A value of approximately 3 ohm in the two directions shows that the two emitters of one string are in the incorrect direction.
3. A value of some kilohms between TP1 and TP3 is normal. The lamp D8 with R39 is between these points.
4. Measure the resistance between TP1 (VBANK) and TP6 (ground). The value changes while the bank charges from the meter. A stable value of less than 100 ohm shows a fault.
5. Measure the resistance between the left pad of C87 and ground. It must be less than 1 ohm. This shows that R42 is installed.
6. Measure the resistance between the left pad of R34 and ground. It must be approximately 10 kilohm. R34 is on the right of U1. A value of less than 1 kilohm, or a connection to the 12 V supply, is a fault that can keep the emitters on: do not apply power.

### 9.2 Polarity check of the emitters

An emitter in the incorrect direction is a short circuit across its footprint. It is not a diode with reverse voltage. It stays dark, and its string then gets too much current during each flash.

**WARNING: THE EMITTERS GIVE INFRARED RADIATION THAT YOU CANNOT SEE. DO NOT LOOK AT THE EMITTERS DURING THIS CHECK. USE THE CAMERA OF A TELEPHONE.**

1. Set a laboratory power supply to 5.0 V. Set its current limit to 50 mA.
2. Connect the positive output to TP1 (VBANK). Connect the negative output to TP3 (SW). TP3 is at the left end of the emitter block, adjacent to D4. Do not use TP4 or the ground post TP24. They are above TP3 and on its right, adjacent to the current sensor.
3. Decrease the light in the room. Look at the emitters through the camera of a telephone.
4. Compare the result with this table. Compare also the brightness of the twelve emitters. All twelve must be approximately equal. An emitter that is darker than the others possibly has damage from the reflow heat (section 8.1). Write the result in your notes.

| Result | Cause |
| --- | --- |
| All twelve emitters give a dim light. The power supply shows 5.0 V or a small quantity less. | The polarity is correct. |
| The power supply shows approximately 0 V at the current limit. No emitter gives light. | The two emitters of one string, or all the emitters, are in the incorrect direction. |
| The power supply shows approximately 2.6 V. One emitter gives a bright light and eleven are dark. | One emitter is in the incorrect direction. The bright emitter is in the same string. |
| The two emitters of one string are dark and the others give a dim light. | The dark string possibly has a bad solder joint. Do step 6. |

5. Look at the lamp IR ON (D8) and at the voltage of the power supply:

   | Power supply | Lamp D8 | Cause |
   | --- | --- | --- |
   | 5.0 V | Red light | Normal |
   | Approximately 2.6 V | Dim red light | One emitter is in the incorrect direction |
   | Approximately 0 V | Dark | A string has a short circuit, or the two probes are in the incorrect positions |
   | 5.0 V | Dark | D8 or R39 has a fault, or D8 is in the incorrect direction. Do not use this lamp as a safety aid. |
6. Measure the voltage across each of the resistors R10 to R15. Each resistor must show a voltage of some millivolts. A resistor that shows 0 mV is in a string with no current. Use this step also if you have no camera.
7. Disconnect the laboratory power supply.
8. If the result is not correct, do not connect the USB-C power supply.

Then install the parts:

**CAUTION: THE RADAR MODULE IS SENSITIVE TO STATIC ELECTRICITY. USE A GROUNDED SOLDERING IRON AND A WRIST STRAP.**

1. Install the sockets J2 and J3. The 22 small parts between the two rows are correct in this position. Do not touch them with the soldering iron.
2. Make sure that the solder did not connect a socket pin to a track that goes between the pins. Count the pins of J2 from the antenna end. Measure the resistance:
   - TP7 to pin 13: no connection. (TP7 to pin 12 shows 100 ohm. This is R30.)
   - TP10 to pin 13 and to pin 14: no connection.
   - TP11 to pin 16: more than 10 kilohm. (TP11 to pin 15 shows 470 ohm. This is R102.)
   - TP8 to pin 14 and to pin 15: more than 5 kilohm.
   - TP9 to pin 16 and to pin 17: more than 5 kilohm.
3. Install the headers J6, J9, J10 and J12.
4. Install the connector J13. Before you solder it, make sure that the housing is flat on the board. The pad of R107 is 0.47 mm from the housing.
5. Install a shunt on J10 pins 1-2 (SAFE).
6. Install a shunt on J6 pins 2-3 (marked INT). This connects the microphone on the board.
7. Do not install the radar module A1 at this time. Section 10 tells you when to install it.

To install the radar module A1 (after step 9 of section 10.1):

1. Put the radar module on the front of the board with its cover against the board. The antenna points away from the board.
2. Make sure that the pin row of the module is at the bottom of the module, adjacent to the amplifier.
3. Solder the five pins of the module.

If you install the emitters by hand, obey these steps:

1. Look at the top of the emitter. You can see a narrow strip through the lens. The strip is not at the centre of the lens. The strip is on the side of the cathode. Use a diode tester to make sure.
2. Do not use the bottom of the emitter to find the cathode. The two outer pads have the same width.
3. Find the short white line above the footprint on the board. This line is on the side of the cathode.
4. Put the emitter on the footprint with the cathode pad on the side of the white line.
5. Do this for all twelve emitters. All twelve point in the same direction.
6. Do not touch the lens with the soldering iron. Do not push on the lens.

**CAUTION: AN EMITTER IN THE OPPOSITE DIRECTION IS A SHORT CIRCUIT. IT CAN CAUSE DAMAGE TO THE OTHER EMITTER AND THE RESISTOR OF ITS STRING. USE A DIODE TESTER ON ONE EMITTER BEFORE YOU INSTALL THE EMITTERS. THE CATHODE IS THE UPPER PAD OF THE FOOTPRINT WHEN THE TEXT "IR STROBE" IS AT THE BOTTOM.**

## 10. Procedure: apply power for the first time

**WARNING: THE EMITTERS GIVE INFRARED RADIATION THAT YOU CANNOT SEE. DO NOT LOOK AT THE EMITTERS WHEN THE BOARD HAS POWER. PUT A COVER ON THE EMITTERS DURING THESE PROCEDURES.**

The bring-up of the first board on 26 December 2026 did only a part of these procedures (issue #37). The first power came from the USB-C power supply, not from a laboratory power supply (section 10.1). The check of the hardware limit of the flash time (section 10.3, steps 6 to 10) was not a part of that bring-up. **The owner told on 30 December 2026 that this check was done later and passed (issue #37). The longest pulse was 52 microseconds or less.** The exact value and the date of the check are not recorded. The exposure calculation uses 52 microseconds as the longest flash ([safety](../../docs/safety.md), section 2.2), thus this board agrees with it. Step 8 permits a pulse of up to 55 microseconds: a pulse of more than 52 microseconds is outside the calculation. Do this check on each new board and write down the value.

### 10.1 First power from a laboratory power supply

Use a laboratory power supply for the first power. If a capacitor or a diode is in the incorrect direction, the current limit prevents damage.

1. Make sure that the shunt is on J10 pins 1-2 (SAFE).
2. Do not install the controller board. Do not install the radar module.
3. Put tape on TP3 (SW).
4. Set the laboratory power supply to 0 V. Set its current limit to 100 mA.
5. Connect the positive output to the +15V supply: solder a short wire to the right pad of R2. This pad has a large copper area. Connect the negative output to a ground post.
6. Increase the voltage slowly to 15 V. The current must stay below the limit after the bank is charged. If the power supply stays at the current limit, stop and find the fault.
7. Measure the voltage at TP1. It must be almost equal to the supply voltage.
8. Make sure that D3 ("15V OK") comes on above approximately 13 V. Make sure that the lamp IR ON (D8) stays dark.
   Then look at D8 in a dark room. A very dim light that you can see only in the dark comes from the leakage current of Q1. It is not a fault. Write it in your notes. A light that you can see in room light is a fault: remove the power.
9. Measure the voltage at TP18. The voltage must be between 4.8 V and 5.2 V. If it is correct, you can install the radar module later (section 9).
10. Set the power supply to 0 V and disconnect it. Wait 30 seconds.
11. Measure the voltage at TP1. Continue only when the voltage is less than 1 V.

### 10.2 First connection of the USB-C power supply

1. Do not put a probe on the row of test points below the controller board during this procedure. The flash limiter has no supply at this time, and the bare pad of R5 below TP9 has the voltage of the power input.
2. If you have a USB-C meter, connect it between the USB-C power supply and J1.
3. Connect the USB-C power supply to J1.
4. Read the meter or measure the +15V supply at the lower pad of D2. The voltage must be between 13.5 V and 15.5 V.
5. If the voltage is more than 16 V, disconnect the power supply immediately. Then examine R7.
6. Measure the voltage at TP1. The voltage must be between 13.5 V and 15.5 V. A value of approximately 6 V shows that the emitters are on: disconnect the power supply immediately.
7. Disconnect the power supply. Wait 30 seconds. Measure the voltage at TP1. Continue only when the voltage is less than 1 V.

### 10.3 Controller board and flash limiter

1. Before you install the controller board, connect it to the computer and measure its 5V pin. Do this from each of its USB sockets. The voltage must be between 4.5 V and 5.0 V. Some controller boards give less until you connect a solder link on them.
2. Install the radar module (section 9).
3. Install the controller board with its USB sockets at the right edge of the board. The text "ANTENNA END" and "USB END" on the board shows the direction.
4. Connect the controller board to the computer. Do not connect the USB-C power supply.
5. Make sure that the voltage at TP1 is less than 1 V. In this condition the gate driver has no supply and the strobe cannot flash.
6. Remove the shunt from J10 pins 1-2 and install it on pins 2-3.
7. Let the firmware set ARM to high: give the console command `arm bench 600`. The bank is empty, thus the command `arm` is refused. The arm stops after 600 seconds or with the command `disarm`. Measure TP11. The voltage must be 2.3 V or more. The calculated value is 2.7 V. TP27 shows the voltage at the controller pin.
8. Connect the logic analyser to TP7, TP8, TP9 and TP10. Let the firmware give flash commands (command `flash`). Let the firmware also hold the flash command high for 1 millisecond (command `hold`, only after `arm bench` with a bank voltage of less than 2.0 V): the pulse at TP10 must stop without a command from the firmware. Measure the pulse at TP10. TP8 shows the same pulse at the output of U2. TP9 is high during the time in which a new pulse is not possible. The pulse must be between 44 and 55 microseconds. The time before a new pulse is possible must be between 282 and 350 microseconds.
9. Do step 8 again with the radio of the controller on. This step is not possible with the present firmware (0.13.0): it does not start Wi-Fi or Bluetooth.
10. Install the shunt on J10 pins 1-2 (SAFE) again.

### 10.4 First flashes

1. Keep the cover on the emitters. Keep the tape on TP3.
2. Connect the laboratory power supply as in section 10.1. Set it to 6 V with a current limit of 500 mA.
3. Install the shunt on J10 pins 2-3.
4. Give the console command `arm bench`, then the command `flashtest`. The firmware measures the bank voltage (GPIO10), gives one flash of 40 microseconds, and measures the bank voltage again 5 milliseconds after the flash. The difference is the voltage that the flash took from the bank.
5. The lamp IR ON (D8) must stay dark between flashes. If it gives a continuous light, disconnect the power supply.
6. Increase the voltage in steps to 15 V. Give one flash at each step. The difference must increase with the voltage.
7. At 15 V, the difference must be between 0.2 V and 0.55 V. The calculated value is 0.32 V (a flash of 15 A for 47 microseconds from a bank of 2040 microfarad, less the charge that returns in 5 milliseconds). The longest flash of the firmware is 40 microseconds: the calculated value is then 0.28 V. A difference of 0 V shows that there was no flash. A difference of more than 0.55 V shows too much current or a flash that is too long: stop and find the cause.
8. If you have an oscilloscope, measure TP4 at 15 V. It must show between 125 mV and 170 mV. This step is optional.
9. Disconnect the laboratory power supply. Then do the same check with the USB-C power supply.
10. Install the shunt on J10 pins 1-2 (SAFE) when you do not make flashes. Keep it there until the firmware is correct.

The value from the bank voltage is an estimate. The capacitors have a tolerance of 20 %. Measured on the board of the owner on 27 December 2026 (bank at 14.8 V, issue #506): one flash of 40 microseconds decreased the bank voltage by 0.285 V, and one of 12 microseconds by 0.115 V.

## 11. Items that are open

The owner ordered the board on 6 December 2026 (JLCPCB, Economic assembly service). The board is in use since 26 December 2026.

The owner did these items before the order:

- The owner examined the placement preview of the assembler. All the parts in section 8.3 were correct.
- The parts list of the assembler showed each of the 55 lines with the correct part number and with stock.
- The owner selected the Economic assembly service. Section 8.1 gives the risk.

These items were for the time before the board arrived. Do them again for a new board:

- If the assembler asks a question about the layer sequence, the sequence is: front, inner 1, inner 2, back.
- The pin sequence of the controller board agrees with the pin sheet of the seller. Read the pin labels on one controller board again before you install it.
- Measure the 5V pin of the controller board from each USB socket (section 10.3, step 1).
- Make the two camera cables. The camera has two headers with two pins each. Connect pin 1 of J4 or J5 to the positive trigger pin and pin 3 to the positive strobe pin. Pins 2 and 4 are the negative pins.

These items are complete (6 December 2026):

- The JNJ datasheet shows the cathode side of the emitter in three drawings: the top view, the pad view and the tape. The footprint of JLCPCB for this part agrees. The cathode land on the board agrees.
- The footprint of the K-LC2 module agrees with the RFbeam datasheet, revision 2.3: dimensions, pin sequence and direction. The datasheet does not give the distance from the edge of the module to its pin row. This distance changes only the position of the printed outline.
- The owner measured the controller board. It is 56.5 mm long. The footprint agrees.
- The owner did the design rule check and the electrical rule check on revision N in KiCad 10.0.8. Section 2 gives the results.
- Three independent reviewers examined revision N. They found no fault that prevents an order. The report recommends a layout change at C20 and C103 and nine smaller changes. The owner decided to order revision N without these changes. The procedures in sections 6, 9 and 10 contain the precautions. The report keeps the list for a subsequent revision.
- Ten independent reviewers examined revision M. Revision N includes the corrections, with one exception: R2 and R3 stay at 68 ohm.

A board exists since 26 December 2026. These items are open, or only a part is done (then the item tells it):

- All twelve emitters of the first board gave light (issue #37), but no person did the check of section 9.2 on it. For a new board, do the polarity check in section 9.2 before you apply power.
- The emitters of the first boards got a reflow temperature above their limit (section 8.1). Compare the brightness of the twelve emitters in section 9.2. Make sure that the result of section 10.4 is in its limits. Examine the tops of C3 and C4: a top that is not flat shows damage.
- Compare the noise of the radar signal with the radio of the controller on and with the radio off. The present firmware does not start the radio, thus this is necessary only before a firmware uses it. The antenna of the controller is approximately 10 mm from the radar module.
- The CH224A with a 56 kilohm resistor gave the 15 V supply on the first board: the bank had 14.6 V to 14.8 V from the USB-C power supply (26 December 2026, issue #37). One power supply was examined.
- The footprint of the CH224A has a centre pad of 2.1 mm x 3.3 mm. The package dimension sheet of WCH gives this dimension for the eSSOP10 package. No person compared the footprint with a real part. Examine the solder joint of the centre pad on the first board.
- The eye safety result is a calculation. No person measured the radiation of the emitters.
- The current in the strings at 2.4 A is an estimate. Section 10.4 gives an estimate of the flash current from the bank voltage. An accurate measurement at TP4 needs an oscilloscope.
- The flash limiter is below the controller board. No person measured the effect of the controller board on the flash limiter. Measure the maximum flash time at TP10 while the controller operates. The present firmware does not start the radio.
- A script made the board layout of revision K to revision N. Make sure that three USB-C plugs go into the three sockets on the right edge at the same time.
- Find if a flash causes a false signal in the microphone trigger and in the radar data. Put a cover on the emitters and keep all objects still. For the microphone trigger, connect the logic analyser to TP10 and TP16. For the radar, let the firmware record the data of the converter during flashes. The firmware must ignore these sensors during the time in which a flash causes a signal.
- Find which level of the camera strobe signal shows an open shutter. Connect the logic analyser to the trigger (TP12 or TP22) and the strobe signal (TP13 or TP14) of one camera.

Revision N includes these items of the design review. Three independent reviewers examined them after the change and found them correct:

- The trigger track of camera B does not go below U10.
- The tracks of the flash limiter go across the socket row at the centre between two pins, on the front only.
- TP3 (switch node) and TP2 (gate) are away from other bare pads.
- Three decoupling capacitors have short connections.
- R2 and R98 have more copper at their two pads for their heat. R3 has more copper at its bank pad.
- The radar amplifier has one ground point (R42), and the radar module has capacitors at its pins.
- TP27 is the test point on the controller side of R102. The lamp IR ON shows that the emitters are on.

The owner did not change this item:

- The value of R2 and R3 stays at 68 ohm. A larger value decreases the hazard distance in the safety document, but the bank then charges more slowly.

Section B of `docs/design-review-rev-M.md` gives the details.

