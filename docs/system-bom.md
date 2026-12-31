# FlopShot system bill of materials

## 1. About this document

This document gives all the items that you must buy or make for one FlopShot unit with the timing and strobe board (the board) of revision N.
It does not give the parts that are on the board. [The bill of materials of the board](../hardware/docs/bom.md) gives them.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.
[The glossary](glossary.md) gives the technical names. [The getting started page](getting-started.md#3-buy-the-parts) tells you when you need the items.

This page is for revision N only. Revision O is a design for assembly by hand with other parts: see [section 0 of the bill of materials of the board](../hardware/docs/bom.md#0-revision-o).

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. KEEP A DISTANCE OF 100 MM OR MORE BETWEEN THE EMITTERS AND THE EYES OF PERSONS AND ANIMALS. READ [THE SAFETY DOCUMENT](safety.md) BEFORE YOU BUY OR MAKE A PART.**

How to read the tables:

- The column "Specification" gives only values that are in the repository. The column "Source" gives the document of the value.
- The column "Status" gives the status at 29 December 2026.
- **Used by the owner**: a document tells that the owner has this part and used it. The column gives the evidence.
- **not measured**: no document tells that a person used this part, or this part in this function, with the hardware.
- "The repository does not give this value.": you must select the value yourself. [Section 9](#9-parts-with-no-value-in-the-repository) lists these values.
- "Optional" in the column "Quantity": the system can operate without the item.

The documents give no full list of the shops. This page names a shop only if a document names it.

## 2. Electronics

The assembly service installs only the surface-mount parts of the board. You buy the other eight parts and solder them.
[Section 6 of the bill of materials of the board](../hardware/docs/bom.md#6-parts-list-of-the-board) shows them with "By hand". Read [section 4](../hardware/docs/bom.md#4-parts-that-you-must-buy-with-care) of that document before you order.

| Item | Quantity | Specification | Source | Status |
| --- | --- | --- | --- | --- |
| The board, revision N, with the surface-mount parts installed | 1 | 99 mm x 99 mm, 4 copper layers, 1.6 mm thick, covered vias. Order it from JLCPCB with the files of `fab/rev-N/`. Do not use the files of `fab/rev-M/`. For a new order, the Standard assembly service is safer than the Economic service. | [Hardware design, section 8](../hardware/docs/hardware-design.md#8-manufacture) and [section 8.1](../hardware/docs/hardware-design.md#81-type-of-assembly); [order files](../hardware/timing-strobe-board/fab/rev-N/) | **Used by the owner**: ordered on 6 December 2026 (Economic service), in operation since 26 December 2026 (issue #37). |
| Controller board | 1 | ESP32-S3 development board with the pin sequence of the ESP32-S3-DevKitC-1. Module ESP32-S3-WROOM-1 N16R8 (16 MB flash, 8 MB PSRAM). Two rows of 22 pins, 25.4 mm apart. Two USB-C sockets. Length 56.5 mm. The distance between the rows must agree with the sockets J2 and J3. | [Specifications, section 3.7](../hardware/docs/specifications.md#37-controller-pins); [README of revision N](../hardware/timing-strobe-board/archive/rev-N/README-rev-N.md#open-items-before-ordering), item 15 | **Used by the owner**: firmware 0.6.0 operated on it on 12 December 2026, without the timing and strobe board ([firmware README](../software/firmware/README.md#first-run-on-hardware)), and on the board since 26 December 2026 (issue #37). The solder link IN-OUT of this controller board had to be closed to get 5 V at its 5V pin. |
| Side radar (A1) | 1 | RFbeam K-LC2, manufacturer part K-LC2-RFB-00D, 24 GHz. JLCPCB does not have it. Mouser number: 62-K-LC2. | [Board parts, section 4](../hardware/docs/bom.md#4-parts-that-you-must-buy-with-care); [parts list of revision N](../hardware/timing-strobe-board/archive/rev-N/bom-rev-N.csv), line 2 | **Used by the owner** (26 December 2026, issue #37) |
| Socket strips for the controller board (J2, J3) | 2 | 1 x 22 positions, 2.54 mm pitch, female. The strips are 8.5 mm high in the design. You can cut strips of 40 positions. No part number is selected. | [Board parts, section 4](../hardware/docs/bom.md#4-parts-that-you-must-buy-with-care); [specifications, section 3.1](../hardware/docs/specifications.md#31-mechanical) | **not measured** |
| Pin headers J9 and J10 | 2 | 1 x 3 pins, 2.54 mm pitch, JLCPCB C49257 | [Board parts, section 6](../hardware/docs/bom.md#6-parts-list-of-the-board) | **not measured** |
| Pin header J6 | 1 | 1 x 4 pins, 2.54 mm pitch. No part number is selected. | [Board parts, section 4](../hardware/docs/bom.md#4-parts-that-you-must-buy-with-care) | **not measured** |
| Pin header J12 (DEBUG) | 1 | 1 x 6 pins, 2.54 mm pitch, JLCPCB C492405 | [Board parts, section 6](../hardware/docs/bom.md#6-parts-list-of-the-board) | **not measured** |
| Connector J13 (SYNC) | Optional, 1 | JST PH, 4 pins, B4B-PH-K-S(LF)(SN), JLCPCB C131334. The critical path does not use it. | [Board parts, section 6](../hardware/docs/bom.md#6-parts-list-of-the-board); [critical path, section 5](critical-path.md#not-necessary-for-this-stage) | **not measured** |
| Shunts for J6, J9 and J10 | 3 | Standard, 2.54 mm. J10 (SAFE) needs one. J6 needs one for the microphone on the board. J9 needs one only for a gain of 23 or 105. | [Board parts, section 4](../hardware/docs/bom.md#4-parts-that-you-must-buy-with-care); [hardware design, section 5](../hardware/docs/hardware-design.md#5-headers-and-links) | **not measured** |

## 3. Cameras and optics

| Item | Quantity | Specification | Source | Status |
| --- | --- | --- | --- | --- |
| Camera (camera A and camera B) | 2 | USB camera with a trigger input and a strobe output, 1280 x 800 pixels, OV9281 sensor, M12 lens mount. The software knows two models: see the text below the table. | [System overview, section 4](system-overview.md#4-parts-of-the-system); [capture app README, "Camera models"](../software/host/README.md#camera-models); [specifications, section 3.4](../hardware/docs/specifications.md#34-camera-interface) | 0C45:636D: **Used by the owner** in the stream mode (measured on 11 December 2026). Its trigger mode operated in a bench test on 27 December 2026 (issue #502). 32E4:9281: **not measured**. |
| Lens | 2 | M12 mount, focal length 4 mm, F2.0, image circle 1/2.5 inch. The filter cap needs a lens front of 14.0 mm outside diameter. The lens has a lock ring. | [Filter cap README](../hardware/filter-cap/README.md#parts-that-the-cap-is-made-for) | **Used by the owner**: camera calibrations of 12 December 2026 ([vision design](../software/docs/vision-design.md), the row `FOCAL_NOMINAL_PX`). The owner measured the 14.0 mm. |
| Band-pass filter | 2 | 850 nm, round disc, diameter 12.4 mm, thickness 1.0 mm (value of the seller). It passes approximately 815 nm to 880 nm (read from the graph of the seller). | [Filter cap README](../hardware/filter-cap/README.md#parts-that-the-cap-is-made-for) | **Used by the owner**: second camera calibration of 12 December 2026 ([enclosure README](../hardware/enclosure/README.md#measured-arrangement)). The owner measured the diameter only. |

The two camera models:

| USB identifiers | Name | What the repository tells |
| --- | --- | --- |
| VID:PID 0C45:636D | "USB Camera" (USB name) | The cameras of the owner. The repository does not give the manufacturer, the product name or the seller. |
| VID:PID 32E4:9281 | Innomaker U20CAM-9281M | The camera interface of the board and the camera supports of the enclosure use its datasheet and its manual. No document tells that a person connected this camera. |

- The repository does not tell if the two names are the same product. The filter cap README names the Innomaker model as the camera, and the software found 0C45:636D on the cameras of the owner.
- The software finds the camera model with the USB identifiers. If your camera has other identifiers, do the camera probe first ([capture app README, "Camera probe"](../software/host/README.md#camera-probe-issue-26)).
- The camera supports are for a camera board of 32 mm x 32 mm with four holes of 2.1 mm on a square of 28 mm, for M2 screws ([enclosure README, "Hardware"](../hardware/enclosure/README.md#hardware); the script [make_enclosure.py](../hardware/enclosure/make_enclosure.py), values `CAM_BOARD` and `CAM_HOLE_PITCH`). Compare the drawing of your camera before you print.

## 4. Cables and power

| Item | Quantity | Specification | Source | Status |
| --- | --- | --- | --- | --- |
| Power supply for the strobe and the side radar | 1 | USB-C, USB Power Delivery, with a 15 V output. Use a supply that shows 15 V on its label. Usually a supply of approximately 30 W or more has this output. A telephone charger of 18 W to 25 W usually has only 5 V and 9 V. The board uses less than 1 A (calculated). A supply with 5 V only does not let the strobe flash. | [Specifications, section 3.2](../hardware/docs/specifications.md#32-power); [README of revision N, "USB-C power input"](../hardware/timing-strobe-board/archive/rev-N/README-rev-N.md#usb-c-power-input); [design review of revision F](../hardware/timing-strobe-board/docs/design-review-rev-F.md#to-buy-that-is-not-on-the-bom) (the label and the telephone chargers) | **Used by the owner**: the board got 15 V from a USB-C power supply on 26 December 2026 (issue #37). The issue does not give the model. |
| Cable, power supply to J1 | 1 | USB-C to USB-C. The enclosure model has a space of 12.5 mm x 6.5 mm x 25 mm for the plug. The repository does not give the length. | [Design review of revision F](../hardware/timing-strobe-board/docs/design-review-rev-F.md#to-buy-that-is-not-on-the-bom) (the type of the cable); [system overview, section 4](system-overview.md#4-parts-of-the-system); [enclosure README, "Connections"](../hardware/enclosure/README.md#connections) | **not measured** |
| USB cable, camera to computer | 2 | It sends data. The repository does not give the connector at the camera or the length. | [System overview, section 4](system-overview.md#4-parts-of-the-system) | **Used by the owner** (the two cameras gave frames on 11 December 2026). No document describes the cable. |
| USB cable, controller board to computer | 1 | USB-C plug at the controller board. It sends data. Put it in the socket marked USB, not UART. The plug space is the same as for J1. The repository does not give the length. | [Firmware README, "Load the firmware without ESP-IDF"](../software/firmware/README.md#load-the-firmware-without-esp-idf); [enclosure README, "Connections"](../hardware/enclosure/README.md#connections) | **Used by the owner** (12 December 2026). No document describes the cable. |
| Camera cable (trigger and strobe) | 2, you make them | 4 wires. At the board: JST PH plug, 4 pins, 2.0 mm pitch. At the camera: two headers with two pins each. The polarity is important. 300 mm fits. The distance is approximately 70 mm (from the model). | [Hardware design, section 11](../hardware/docs/hardware-design.md#11-items-that-are-open); [specifications, section 3.4](../hardware/docs/specifications.md#34-camera-interface); [enclosure README, "Connections"](../hardware/enclosure/README.md#connections) | **Used by the owner**: two cables operate (27 December 2026, issue #37). No document describes them. |
| Housing for the camera cable, at the board | 2 | JST PH, 4 positions: PHR-4 (LCSC C111514) | See the note below the table | **not measured** |
| Crimp contact for this housing | 8 | JST SPH-002T-P0.5S (LCSC C111515) | See the note below the table | **not measured** |
| Plug for the camera, and the wire | 4 plugs with 2 positions; wire for 2 cables | The repository does not give the plug, its pitch or the size of the wire. | [Hardware design, section 11](../hardware/docs/hardware-design.md#11-items-that-are-open) | **not measured** |

- The part numbers of the housing and of the contact come from [the kit list of revision O](../hardware/timing-strobe-board/fab/rev-O/kit-parts-list.csv). The parts list of revision N does not give them. [The board README](../hardware/timing-strobe-board/README.md) tells that the camera connectors of the two revisions have the same pinout and the same cable.
- The controller board gets its power from its own USB cable. J1 does not supply it ([specifications, section 3.2](../hardware/docs/specifications.md#32-power)).
- The cameras get their power from their USB cables ([camera calibration, section 11](../software/docs/calibration.md#11-light-and-safety)).

## 5. Printed parts and their hardware

You need a 3D printer. The camera bar is 300 mm long. It fits a print bed of 256 mm x 256 mm on the diagonal ([enclosure README, "Print"](../hardware/enclosure/README.md#print)).

| Item | Quantity | Specification | Source | Status |
| --- | --- | --- | --- | --- |
| Camera bar, revision 3 | 1 | `enclosure-v1-camera-bar-r3.stl`. PETG or PLA, matte black is better. It holds the two cameras and the board. Use it only with tower revision 2. | [Enclosure README, "Parts"](../hardware/enclosure/README.md#parts) and ["Print"](../hardware/enclosure/README.md#print) | **not measured**. Designed and examined by the script. No person printed it. The owner printed and used camera bar revision 2. |
| Tower, revision 2 | 1 | `enclosure-v1-tower-r2.stl`. PETG or PLA, matte black is better. | The same sections | **not measured**. No person printed it. The unit of the owner has tower revision 1. |
| Test coupon for the inserts | 1 | `insert-test-coupon.stl`. Print it before the camera bar. | [Enclosure README, "Hardware"](../hardware/enclosure/README.md#hardware) | **not measured** |
| Filter cap | 2 | `filter-cap-bore-14.2.stl`. Print one and examine it before you print the second cap. If it is loose, use `filter-cap-bore-14.1.stl`. If it does not go on the lens, use `filter-cap-bore-14.3.stl`. Matte black PETG or PLA. | [Filter cap README, "Files"](../hardware/filter-cap/README.md#files) and ["Print"](../hardware/filter-cap/README.md#print) | **not measured**. The README tells that no person printed it. |
| Retainer ring for the filter | 0 to 2 | `filter-retainer-ring.stl`. Necessary only if the opening of the lens rim is 12.4 mm or larger. | [Filter cap README, "Assemble"](../hardware/filter-cap/README.md#assemble) | **not measured** |
| Heat-set insert M3 | 8 | Outside diameter 4.5 mm to 4.6 mm, for a hole of 4.0 mm. The repository does not give the length. | [Enclosure README, "Hardware"](../hardware/enclosure/README.md#hardware) | **not measured** |
| Heat-set insert M2 | 8 | Outside diameter 3.5 mm to 3.6 mm, for a hole of 3.2 mm. The repository does not give the length. | The same section | **not measured** |
| Screw M3 x 6 | 4 | For the board. A nylon screw is better at the hole H1, near the antenna. | The same section | **not measured** |
| Screw M3 x 8 | 4 | For the tower, from the rear | The same section | **not measured** |
| Screw M2 x 5 | 8 | For the cameras, 4 for each camera | The same section | **not measured** with this length. An M2 screw goes through the holes of the cameras of the owner (11 December 2026). |
| Cable tie | Approximately 16 | 5 mm wide or less | [Enclosure README, "Cable ties"](../hardware/enclosure/README.md#cable-ties) | **not measured** |
| Rubber feet | Optional. The repository does not give the quantity. | They go below the base of the tower. The repository does not give the dimensions. | [Enclosure README, "Use"](../hardware/enclosure/README.md#use) | **not measured** |

- The enclosure has no front cover. It does not keep the eyes 100 mm from the emitters. The repository has no part for this ([enclosure README, "Status"](../hardware/enclosure/README.md#status)).
- The folder also has the files of camera bar revision 2 and tower revision 1. They are the unit of the owner. Do not mix them with the new parts: the screw positions and the board supports are different.
- The repository gives no quantity of filament for these parts.
- The owner used the filters for a camera calibration, but the filter cap README tells that no person printed the cap. No document tells how the owner attached the filters.

## 6. Calibration and ball marking

| Item | Quantity | Specification | Source | Status |
| --- | --- | --- | --- | --- |
| Calibration target, bottom variant | 1 | `calibration-target-white.stl` and `calibration-target-black.stl`, printed together as one object. 230 mm x 182 mm x 5 mm. Matte white PLA and matte black PLA. The black material must be dark at 850 nm. | [Calibration target README, "Files"](../hardware/calibration-target/README.md#files) and ["Print"](../hardware/calibration-target/README.md#print) | **Used by the owner**: printed and used for the camera calibrations of 12 December 2026 ([README, "Status"](../hardware/calibration-target/README.md#status)). Its flatness: **not measured**. |
| Calibration target, top variant | Alternative to the bottom variant | `calibration-target-top-white.stl` and `calibration-target-top-black.stl` | [Calibration target README, "Two variants"](../hardware/calibration-target/README.md#two-variants) | **not measured**. No person printed it. |
| Stiff, flat backing for the calibration target | Optional, 1 | Float glass, a machined aluminium plate or a thick acrylic plate. Glue or screw the target to it if the target is not flat. The repository does not give the dimensions. | [Camera calibration, section 3.2](../software/docs/calibration.md#32-making-the-board) | **not measured** |
| Target holder | 2 feet | `calibration-target-holder.stl`, printed two times. The repository does not give the material. | [Target holder README](../hardware/calibration-target-holder/README.md#print) | **not measured**. The README tells that no person printed it. But [the enclosure README](../hardware/enclosure/README.md#measured-arrangement) gives a measurement from "one view of the target on its holder" (12 December 2026). The two documents do not agree. |
| 850 nm lamp | Optional, 1 | Continuous infrared lamp, for example an infrared illuminator of a security camera. The camera calibration and the pages `Camera pictures` and `Tee zones` can use the strobe and do not need it. With a lamp, the page `Tee zones` shows pictures while the strobe is off. The repository does not give a model, a power or a beam angle. | [Camera calibration, section 11](../software/docs/calibration.md#11-light-and-safety) | **Used by the owner** on 12 December 2026 ([enclosure README](../hardware/enclosure/README.md#measured-arrangement)). No document describes the lamp. |
| Calibration fixture | 1 | `calibration-fixture.stl`, 210 mm x 140 mm x 95.8 mm. Print bed of 220 mm x 220 mm or larger. Matte black PLA or PETG with carbon black. | [Calibration fixture README, "Material"](../hardware/calibration-fixture/README.md#material) and ["Print"](../hardware/calibration-fixture/README.md#print) | **Used by the owner**: a printed fixture with four balls (28 December 2026, issue #527). Its dimensions: **not measured**. |
| Golf balls for the calibration fixture | 4 | New, white, all of one model. No marked balls. The specification assumes a diameter of 42.67 mm to 42.80 mm. | [Calibration fixture README, "Parts to buy"](../hardware/calibration-fixture/README.md#parts-to-buy); [specification, section 19](../software/docs/calibration-fixture-spec.md#19-assumptions) (diameter) | **Used by the owner** (28 December 2026, issue #527). The issue does not give the model. Their diameter: **not measured**. |
| Circular spirit level | 1 | First value: 15 mm diameter, 8 mm high. Maximum diameter 15.5 mm. The vial is not selected. | [Calibration fixture README, "Spirit level pocket"](../hardware/calibration-fixture/README.md#spirit-level-pocket) | **not measured** |
| Two-part epoxy adhesive | 1 | For the balls and the spirit level. The repository does not give a product. | [Calibration fixture README, "Parts to buy"](../hardware/calibration-fixture/README.md#parts-to-buy) | **not measured** |
| Ball marking jig, half A and half B | Optional, 1 each | `ball-marking-jig-half-a.stl` and `ball-marking-jig-half-b.stl`. PLA or PETG. The colour is not important. | [Ball marking jig README, "Files"](../hardware/ball-marking-jig/README.md#files) and ["Print"](../hardware/ball-marking-jig/README.md#print) | The owner printed them ([README, "Status"](../hardware/ball-marking-jig/README.md#status)). The marking of a ball: **not measured**. |
| Clip for the ball marking jig, revision 2 | Optional, 2 | `ball-marking-jig-clip-r2.stl`. PLA or PETG. | The same sections | **not measured**. The owner printed an earlier clip of revision 2 (23 December 2026). No person printed the clip with the guides, which is in this file. |
| Paint marker | Optional, 1 | Liquitex Professional paint marker, Fine, chisel nib 2 mm, water-based acrylic, carbon black (PBk7) | [Ball marking jig README](../hardware/ball-marking-jig/README.md#parts-that-the-jig-is-made-for) | **not measured**. The owner ordered it. No person measured the nib or examined the paint at 850 nm. |
| Golf balls for the shots | The repository does not give this value. | Diameter 42.67 mm to approximately 42.8 mm. Mark them only if you want the measured spin. | [Ball marking jig README](../hardware/ball-marking-jig/README.md#parts-that-the-jig-is-made-for) | **not measured** |

- The jig, the clips and the marker are optional. Without a marked ball, the analysis gives an estimated spin ([critical path, section 8](critical-path.md#8-stage-4-software-iteration-with-images)).
- The dot pattern of the jig is a first candidate. It is not the selected pattern.
- The default board of the command `flopshot-calibrate` is not this calibration target. Give the command the file [board.json](../hardware/calibration-target/board.json) ([calibration target README, "Pattern"](../hardware/calibration-target/README.md#pattern)).

## 7. Tools and materials

"Necessary" in the column "Quantity": a procedure in the source uses the item and gives no other method. "Optional": you can do the work without it.
The owner did a part of the procedures of the hardware design, sections 9 and 10, on the first board (26 December 2026, issue #37). The polarity check, the first power from a laboratory power supply and the test with the logic analyser were not done. Thus the tools for these checks are **not measured** in that use.

| Item | Quantity | Specification | Source | Status |
| --- | --- | --- | --- | --- |
| 3D printer | Necessary, 1 | Nozzle 0.4 mm. Print bed of 256 mm x 256 mm for the camera bar. The calibration target needs two filaments in one print. | [Enclosure README, "Print"](../hardware/enclosure/README.md#print); [ball marking jig README](../hardware/ball-marking-jig/README.md#parts-that-the-jig-is-made-for) | **Used by the owner**: Bambu Lab P1S (camera bar revision 2, calibration target, jig) |
| Soldering iron, grounded | Necessary, 1 | For the parts of section 2 and for the inserts. The radar module is sensitive to static electricity. | [Safety, section 4](safety.md#4-static-electricity); [enclosure README, "Assemble"](../hardware/enclosure/README.md#assemble) | **not measured** |
| Solder | Necessary | The repository does not give the type for revision N. | [Hardware design, section 9](../hardware/docs/hardware-design.md#9-procedure-install-the-parts-by-hand) | **not measured** |
| Wrist strap | Necessary, 1 | For the work with the radar module | [Safety, section 4](safety.md#4-static-electricity) | **not measured** |
| Crimp tool for the JST PH contacts | Necessary, 1 | The repository does not give a model. | The contacts of section 4 are crimp contacts | **not measured** |
| Multimeter | Necessary, 1 | It measures resistance and voltage (to 15 V, and some millivolts) | [Hardware design, section 6.1](../hardware/docs/hardware-design.md#61-instruments) | The owner has one. **not measured** |
| Laboratory power supply | Necessary, 1 | 0 V to 15 V, with an adjustable current limit (50 mA, 100 mA and 500 mA are used) | [Hardware design, section 9.2](../hardware/docs/hardware-design.md#92-polarity-check-of-the-emitters) and [section 10](../hardware/docs/hardware-design.md#10-procedure-apply-power-for-the-first-time) | The owner has one ([README of revision N](../hardware/timing-strobe-board/archive/rev-N/README-rev-N.md#what-changed-from-rev-m-rev-n)). **not measured** |
| Logic analyser | Necessary, 1 | 8 channels, sample rate 24 MHz (4 MHz is also sufficient), inputs for 5 V or less | [Hardware design, section 6.1](../hardware/docs/hardware-design.md#61-instruments); [critical path, section 6](critical-path.md#6-stage-2-capture-firmware) | The owner has one. **not measured** |
| Oscilloscope | Optional | Only for TP2 and TP4 | [Hardware design, section 6.1](../hardware/docs/hardware-design.md#61-instruments) | The owner has none. **not measured** |
| USB-C meter | Optional, 1 | It shows the voltage between the power supply and J1 | [Hardware design, section 10.2](../hardware/docs/hardware-design.md#102-first-connection-of-the-usb-c-power-supply) | **not measured** |
| Telephone with a camera | Necessary, 1 | It shows the infrared light in the polarity check | [Hardware design, section 9.2](../hardware/docs/hardware-design.md#92-polarity-check-of-the-emitters) | **not measured** |
| Tape, a cover for the emitters, a short wire | Necessary | Tape for TP3. The cover stays on the emitters during the first power procedures. The wire goes to the right pad of R2. The repository does not give the materials. | [Hardware design, section 10](../hardware/docs/hardware-design.md#10-procedure-apply-power-for-the-first-time) | **not measured** |
| Jumper wire | Optional, 1 | For the self test of the controller board (GPIO8 to GPIO12) and for GPIO10 to ground | [Firmware README, "Self test"](../software/firmware/README.md#self-test) | **not measured** |
| Screwdrivers for M2 and M3 | Necessary | The model has a free space of 7 mm diameter behind each M3 screw of the bar. The repository does not give the shape of the screw heads. | [Enclosure README, "Assemble"](../hardware/enclosure/README.md#assemble); [make_enclosure.py](../hardware/enclosure/make_enclosure.py), `SCREWDRIVER_D` | **not measured** |
| Digital caliper, 200 mm | Necessary, 1 | It measures the calibration target and the calibration fixture | [Calibration fixture README, "Parts to buy"](../hardware/calibration-fixture/README.md#parts-to-buy) | **Used by the owner**: a caliper, for the calibration target on 12 December 2026. Its length is not given. On the calibration fixture: **not measured**. |
| Height gauge | Necessary, 1 | Each height must be correct to 0.05 mm or better | [Calibration fixture README, "Measurement procedure"](../hardware/calibration-fixture/README.md#measurement-procedure) | **not measured** |
| Surface plate | Necessary, 1 | Granite plate or thick glass plate. The repository does not give the dimensions. | The same section | **not measured** |
| Reference spirit level | Necessary, 1 | It shows that the surface is horizontal when you bond the spirit level | [Calibration fixture README, "Assembly"](../hardware/calibration-fixture/README.md#assembly) | **not measured** |
| Straight edge | Necessary, 1 | It examines the calibration target along its two diagonals | [Calibration target README, "Checks after the print"](../hardware/calibration-target/README.md#checks-after-the-print) | **not measured** |
| Tape measure | Necessary, 1 | It measures from the enclosure to the target holder | [Target holder README, "Use"](../hardware/calibration-target-holder/README.md#use) | **not measured** |
| Isopropyl alcohol, lens tissue | Necessary | For the filters and for the balls before you mark them | [Filter cap README, "Assemble"](../hardware/filter-cap/README.md#assemble); [ball marking jig README, "Use"](../hardware/ball-marking-jig/README.md#use) | **not measured** |
| Aluminium foil | Necessary | For the check of the filter cap | [Filter cap README, "Checks"](../hardware/filter-cap/README.md#checks) | **not measured** |
| Net or screen that stops the ball | Necessary, 1 | The repository does not give the dimensions. | [Safety, section 6](safety.md#6-golf) | **not measured** |
| Mat and tee | 1 each | With the unit on the floor, a mat 30 mm thick puts the cameras 100 mm above the mat. The repository does not give a mat or a tee. | [Enclosure README, "Geometry"](../hardware/enclosure/README.md#geometry) | **not measured** |

Do not use cyanoacrylate adhesive near the filters or the lenses ([filter cap README, "Assemble"](../hardware/filter-cap/README.md#assemble)).

## 8. Computer and software

| Item | Quantity | Specification | Source | Status |
| --- | --- | --- | --- | --- |
| Computer | 1 | Windows 10 or Windows 11, 64-bit. A screen of 1366 x 768 pixels or more ([main window](../software/host/README.md#main-window)). The app does not arm the strobe with less than 2 GB of free disk space, and gives a warning below 10 GB. The repository does not give a minimum processor, memory or graphics processor. | [Capture app design, section 4](../software/docs/capture-app-design.md#4-decisions); [capture app README, "Data folder"](../software/host/README.md#data-folder) | **Used by the owner**: a computer with Windows 10 operated the controller board (12 December 2026). The computer at the bench operated the app with the board and the two cameras on 29 December 2026 (issue #546). The app used approximately 88 % of the processor (issue #544). |
| USB ports for the cameras and the controller board | 3 | The two cameras must be on two different USB host controllers. Connect each camera directly, not through a hub, if possible. | [Camera calibration, section 5.2](../software/docs/calibration.md#52-camera-mode-of-the-capture-command); [capture app README, "Before you start"](../software/host/README.md#before-you-start) | Measured on 11 December 2026: on one host controller, the two cameras of the owner did not operate together at 1280 x 800 ( [capture app design, section 5](../software/docs/capture-app-design.md#5-architecture)). |
| USB 3 card | Optional, 1 | Only if the computer has one USB host controller. The repository does not give a model. | [Camera calibration, section 5.2](../software/docs/calibration.md#52-camera-mode-of-the-capture-command) | **not measured** |
| uv | 1 | It installs Python 3.13 and the packages. The repository does not give a version. | [Capture app README, "Install"](../software/host/README.md#install-windows) | No document gives a test of a new installation: **not measured** |
| Capture app | 1 | The files of this repository, folder `software/host` | [Capture app README](../software/host/README.md) | Tested with the simulated controller and with synthetic images. The camera tools operated with the cameras of the owner (11 December 2026). The owner used the app with the board and the cameras on 29 December 2026 (issue #546). |
| Controller firmware | 1 | Version 0.13.0, the merged file `flopshot-firmware-0.13.0-esp32s3.bin` of the CI build. You must be signed in to GitHub to download it. | [Firmware README, "Builds from CI"](../software/firmware/README.md#builds-from-ci) | **Used by the owner** on the board (28 and 29 December 2026, issues #527 and #546). |
| Chrome or Edge | Optional, 1 | Only to load the firmware with the esptool-js page. The capture app can also load it. | [Firmware README, "Load the firmware without ESP-IDF"](../software/firmware/README.md#load-the-firmware-without-esp-idf) | **not measured** |
| ESP-IDF 5.5 | Optional, 1 | Only to build the firmware yourself | [Firmware README, "Build"](../software/firmware/README.md#build) | CI builds with ESP-IDF 5.5.6. |
| OpenGolfSim | 1 | OpenGolfSim Desktop on Windows. Version 1.21.2 was used in a test. | [OpenGolfSim output, section 2](../software/docs/opengolfsim-output.md#2-confirmed-protocol-opengolfsim-documentation-and-live-test) | Used in tests: test shots were sent to it from 9 to 11 December 2026. With a real shot: **not measured**. |
| Slicer for the 3D printer | 1 | It must load two STL files as one object with two parts. The repository does not give a program. | [Calibration target README, "Print"](../hardware/calibration-target/README.md#print) | The owner printed parts, but no document gives the name of the program. |

## 9. Parts with no value in the repository

The builder needs these values. The repository does not give them.

| Item | Value that is missing |
| --- | --- |
| Camera | The manufacturer, the product name and the seller of the cameras of the owner (0C45:636D). If they are the same product as the Innomaker U20CAM-9281M. If they are sold with a lens or with cables. |
| Lens and filter | The manufacturer, the part number and the seller |
| Controller board | The manufacturer, the product name and the seller. If its pin rows are soldered. |
| The board | The number of boards in the smallest order with the assembly service. The order of the owner for revision N contains five bare boards. The number of assembled boards in it is not recorded ([README of the board](../hardware/timing-strobe-board/README.md#ordering-rev-o-files-in-fabrev-o)). |
| Sockets J2 and J3, header J6 | The part number. The bill of materials tells that none is selected. |
| Power supply | A model that a person tested. The smallest power that is sufficient. |
| Cable, power supply to J1 | The length |
| USB cables | The connector at the camera. The length of the three cables. |
| Camera cable | The plug and the pitch of the two headers at the camera. The size of the wire. The length for camera bar revision 3 (it tells you to measure it on the unit). |
| Inserts M3 and M2 | The length. The holes in the model are 10 mm (board posts), 6.5 mm (rear of the bar) and 5.5 mm (cameras) deep ([make_enclosure.py](../hardware/enclosure/make_enclosure.py)). |
| Screws | The shape of the heads |
| Rubber feet | The quantity and the dimensions |
| Filament | The quantity, and a product that is dark at 850 nm (issue #134). The material of the target holder. |
| 850 nm lamp | The model, the power and the beam angle |
| Backing for the calibration target | The dimensions |
| Circular spirit level | The model. The vial is not selected. |
| Two-part epoxy adhesive | The product |
| Surface plate | The dimensions |
| Tools and materials | The type of the solder, the crimp tool, the cover for the emitters |
| Net or screen, mat, tee, golf balls for the shots | The dimensions, the products and the quantity |
| Barrier or front cover in front of the emitters | A design. The enclosure has none, and [the safety document](safety.md#2-infrared-radiation) needs the distance of 100 mm. |
| Computer | The minimum processor, memory and graphics processor, also for OpenGolfSim |
| USB 3 card | The model |
| Slicer | The name of a program that a person used |
