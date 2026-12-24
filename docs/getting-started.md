# FlopShot getting started: from an empty table to the first shot

## 1. About this document

This document gives the sequence of the work for a builder who starts with nothing: buy, print, solder, write the firmware, install the capture app, calibrate, connect OpenGolfSim, first shot.
It does not repeat the procedures. Each step links to the document that has the procedure.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.
[The glossary](glossary.md) gives the technical names.

**Nobody did this full sequence.** At 24 December 2026 no timing and strobe board (the board) of revision N exists: the first boards are on order ([hardware status](../hardware/README.md#status)). No person operated the capture app with the board ([capture app design, section 2](../software/docs/capture-app-design.md#2-status)). [What works today](what-works-today.md) gives the status of each function.

This page is for revision N of the board, the controller firmware 0.6.1 and enclosure version 1 (camera bar revision 3 with tower revision 2).

**Note:** revision O is a different design, for assembly by hand. It has its own [assembly guide](../hardware/docs/assembly-guide-rev-O.md). Do not use this page for revision O.

How to read the steps:

- **Result** is the result that you must see before you go to the next step.
- **Status** tells if a person did the step with the hardware, with the date and the source. The words **not measured** tell that there is no evidence of this.
- The dates are from the unit of the owner. Your parts can give a different result.

You must be able to solder through-hole parts and to use a multimeter. You must also have a laboratory power supply and a logic analyser ([instruments](../hardware/docs/hardware-design.md#61-instruments)).

The analysis was examined only on synthetic images, not on real shots ([README, status](../README.md#status)). Thus do not expect correct shot data from the first shots.

## 2. Safety

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. DO NOT LOOK AT THE EMITTERS WHEN THE BOARD HAS POWER. THE RADIATION CAN CAUSE INJURY TO YOUR EYES. READ [THE SAFETY DOCUMENT](safety.md) BEFORE YOU START SECTION 5.**

- Keep a distance of **100 mm or more** between the emitters and the eyes of persons and animals ([safety, section 2](safety.md#2-infrared-radiation)).
- Enclosure version 1 has no front cover. It does not keep this distance. Do not use it where children or animals can come near the unit ([enclosure, status](../hardware/enclosure/README.md#status)).
- The red lamp "IR ON" (D8) shows that the emitters are on. If it gives a continuous light, disconnect the USB-C power supply immediately ([safety, section 2.1](safety.md#21-failure-condition-the-emitters-stay-on)). A dark lamp is not proof that the emitters are off.
- Disconnect the USB-C power supply when you do not use the unit. Do not let the unit have power when no person is there.
- After you disconnect the power supply, wait 30 seconds and measure TP1 before you do work on the board ([safety, section 3](safety.md#3-electrical-energy)).

**Safety gate before the first flash:** keep the shunt on J10 pins 1-2 (SAFE) until the strobe control is correct on a logic analyser ([critical path, section 6](critical-path.md#safety-gate)). Steps 6.5 and 6.6 are this gate. Each procedure tells when you can move the shunt.

## 3. Buy the parts

### 3.1 Read the list of parts

[The system bill of materials](system-bom.md) gives all the parts that are not on the board, the tools and the computer. Read it fully before you order. Some values are not in the repository: its section 9 lists them.

- **Result:** you know each part that you must buy, and each part that you must select yourself.
- **Status:** the owner has the controller boards, the two cameras and the two lenses ([critical path, section 4](critical-path.md#4-present-condition)). A full unit from this list: **not measured**.

### 3.2 Order the board

Order the board with the surface-mount parts installed. Use the files of `hardware/timing-strobe-board/fab/rev-N/` and the procedure in [hardware design, section 8](../hardware/docs/hardware-design.md#8-manufacture). Do not use the folder `fab/rev-M/`. Before you pay:

- Select the type of assembly ([section 8.1](../hardware/docs/hardware-design.md#81-type-of-assembly)). The Standard service is the safer selection for the emitters.
- Make sure that no part is missing from the order ([section 8.2](../hardware/docs/hardware-design.md#82-stock)). You cannot install a surface-mount part later.
- Examine the placement preview ([section 8.3](../hardware/docs/hardware-design.md#83-placement-preview)).

- **Result:** the assembler accepts the order with all 169 parts, and each part of the table in section 8.3 is correct in the preview.
- **Status:** the owner ordered revision N on 6 December 2026 with the Economic service, and all the parts in the preview were correct ([hardware design, section 11](../hardware/docs/hardware-design.md#11-items-that-are-open)). An assembled board: **not measured**.

### 3.3 Order the parts that you install on the board

The assembler does not install eight parts: the side radar (A1), the sockets J2 and J3, and the connectors J6, J9, J10, J12 and J13. The list is `hardware/timing-strobe-board/fab/rev-N/fit-by-hand.csv`. Read also [the parts that you must buy with care](../hardware/docs/bom.md#4-parts-that-you-must-buy-with-care). You also need shunts for J6, J9 and J10.

- **Result:** you have the eight parts, the shunts and the controller board.
- **Status:** **not measured**.

## 4. Print the parts

Print these parts while you wait for the board. Each README gives the material, the orientation and the settings.

### 4.1 Print the insert test coupon

Print `insert-test-coupon.stl` and install one M3 insert and one M2 insert in it ([enclosure, hardware](../hardware/enclosure/README.md#hardware)).

- **Result:** the two inserts go in and are not loose. If not, change the diameter in the script before you print the camera bar.
- **Status:** **not measured**.

### 4.2 Print the enclosure

Print the camera bar revision 3 and the tower revision 2 ([enclosure, print](../hardware/enclosure/README.md#print)). Do not mix them with bar revision 2 or tower revision 1: the screw positions are different. The bar is 300 mm long. The README gives its position on a print bed of 256 mm x 256 mm. The repository has no bar in two pieces for a smaller bed.

- **Result:** the bar is flat, and the insert holes are open.
- **Status:** **not measured**. The owner printed and used only camera bar revision 2 ([enclosure, status](../hardware/enclosure/README.md#status)).

### 4.3 Print the filter caps

Print one filter cap with the bore of 14.2 mm. Do the fit check, then print the second cap ([filter cap, print](../hardware/filter-cap/README.md#print) and [checks](../hardware/filter-cap/README.md#checks)). Measure the thickness of your filter disc first.

- **Result:** the cap goes on the lens by hand and stays in position.
- **Status:** **not measured** ([filter cap, status](../hardware/filter-cap/README.md#status)).

### 4.4 Print the calibration target and its holder

Print the calibration target in white and black filament ([calibration target, print](../hardware/calibration-target/README.md#print)). Then do the checks "Scale" and "Flat" ([checks after the print](../hardware/calibration-target/README.md#checks-after-the-print)). Write down the measured size of a square: step 8.3 needs it. The [target holder](../hardware/calibration-target-holder/README.md#print) (two feet) is optional: step 8.3 does not need it.

- **Result:** the scale and the flatness are in the limits of the table.
- **Status:** the owner printed the bottom variant and measured its scale on 12 December 2026: a square of 23.90 mm ([calibration target, status](../hardware/calibration-target/README.md#status)). The flatness, the top variant and the target holder: **not measured**.

### 4.5 Print the calibration fixture

Print the calibration fixture ([calibration fixture, print](../hardware/calibration-fixture/README.md#print)). It needs a print bed of 220 mm x 220 mm or larger. The spirit level is not selected: measure yours and set the pocket in the script before you print ([spirit level pocket](../hardware/calibration-fixture/README.md#spirit-level-pocket)).

- **Result:** the bottom face is flat, and the notch and the blade are in their tolerances.
- **Status:** **not measured** ([calibration fixture, status](../hardware/calibration-fixture/README.md#status)).

### 4.6 Optional: print the ball marking jig

You need the ball marking jig only for the measured spin. Without it, the analysis estimates the spin from a model. Print the two halves and two clips of revision 2 ([ball marking jig, print](../hardware/ball-marking-jig/README.md#print)).

- **Result:** the checks of [the first print](../hardware/ball-marking-jig/README.md#checks-on-the-first-print) are satisfactory.
- **Status:** the owner printed the two halves of revision 1, which are the present files, and a first clip of revision 2 on 23 December 2026 ([ball marking jig, status](../hardware/ball-marking-jig/README.md#status)). The clip in the folder has a change after that print: **not measured**.

## 5. Solder and assemble

Do the electrical checks with the board on the table, the right way up. In the enclosure the board is upside down, and the words "left", "right" and "below" in the procedures are then not correct. This is why the board goes into the enclosure only in step 6.7. The repository does not give this sequence: it is a selection of this page.

### 5.1 Examine the board before you install a part

Do the resistance checks ([hardware design, section 9.1](../hardware/docs/hardware-design.md#91-resistance-checks)). Look at the tops of C3 and C4: a top that is not flat shows damage from heat.

- **Result:** each value is in the limits of section 9.1. If not, do not apply power.
- **Status:** **not measured**.

### 5.2 Do the polarity check of the emitters

Do the check with a laboratory power supply at 5.0 V and 50 mA ([hardware design, section 9.2](../hardware/docs/hardware-design.md#92-polarity-check-of-the-emitters), steps 1 to 8). Look at the emitters only through the camera of a telephone.

- **Result:** all twelve emitters give an equal dim light, and the lamp IR ON gives a red light. If not, do not connect the USB-C power supply.
- **Status:** **not measured**.

### 5.3 Solder the connectors

Install J2, J3, J6, J9, J10, J12 and J13 in the sequence of section 9.2, "Then install the parts" ([hardware design, section 9.2](../hardware/docs/hardware-design.md#92-polarity-check-of-the-emitters)). Do the resistance checks at the pins of J2 after you solder the sockets. Then install a shunt on J10 pins 1-2 (SAFE) and a shunt on J6 pins 2-3 (INT). Do not install the side radar or the controller board at this time.

- **Result:** the resistance checks at J2 agree with the list.
- **Status:** **not measured**.

### 5.4 Make the two camera cables

Each cable has four wires, from J4 (camera A) or J5 (camera B) to the two headers with two pins on the camera. A plus sign on the camera shows the positive pin of each header. The sources are [specifications, section 3.4](../hardware/docs/specifications.md#34-camera-interface) and the last item of "before the board arrives" in [hardware design, section 11](../hardware/docs/hardware-design.md#11-items-that-are-open).

| Pin of J4 or J5 | Signal | Pin on the camera |
| --- | --- | --- |
| 1 | Trigger output to the camera | Positive pin of the trigger header (FSIN) |
| 2 | Ground | Negative pin of the trigger header |
| 3 | Strobe signal from the camera | Positive pin of the strobe header |
| 4 | Ground | Negative pin of the strobe header |

A cable of 300 mm fits the enclosure ([enclosure, connections](../hardware/enclosure/README.md#connections)). The repository gives no procedure to make the cable, and it does not give the type of the connector on the camera.

- **Result:** a multimeter shows a connection from each pin to its correct pin, and no connection between two pins.
- **Status:** **not measured**.

### 5.5 Apply power for the first time

Use the laboratory power supply, without the controller board and without the side radar ([hardware design, section 10.1](../hardware/docs/hardware-design.md#101-first-power-from-a-laboratory-power-supply)). Put a cover on the emitters.

- **Result:** TP1 is almost equal to the supply voltage. D3 ("15V OK") comes on above approximately 13 V. The lamp IR ON stays dark. TP18 is between 4.8 V and 5.2 V.
- **Status:** **not measured**.

### 5.6 Connect the USB-C power supply for the first time

Do [hardware design, section 10.2](../hardware/docs/hardware-design.md#102-first-connection-of-the-usb-c-power-supply). The power supply must have USB Power Delivery and a 15 V output.

- **Result:** the +15V supply and TP1 are between 13.5 V and 15.5 V. A value of approximately 6 V at TP1 shows that the emitters are on: disconnect the power supply immediately.
- **Status:** **not measured**. The request for 15 V (U10 with R7) was also not tested.

### 5.7 Install the side radar

Do this only if TP18 was correct in step 5.5. The side radar is sensitive to static electricity: use a wrist strap and a grounded soldering iron. Follow "To install the radar module A1" in [hardware design, section 9.2](../hardware/docs/hardware-design.md#92-polarity-check-of-the-emitters). First make sure that the laws of your country let you operate a 24 GHz module ([safety, section 5](safety.md#5-radio)).

- **Result:** the cover of the module is against the board, and its pin row is adjacent to the amplifier.
- **Status:** **not measured**.
