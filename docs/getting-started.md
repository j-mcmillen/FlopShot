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

Do the electrical checks with the board on the table, the right way up. In the enclosure the board is upside down, and the words "left", "right" and "below" in the procedures are then not correct. This is why the board goes into the enclosure only in step 6.8. The repository does not give this sequence: it is a selection of this page.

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

## 6. Write the firmware

Do steps 6.1 to 6.3 with the controller board alone on the table, not on the board. This section also contains the checks that need the firmware, and the assembly of the enclosure.

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. IN STEP 6.6 THE EMITTERS FLASH. KEEP THE COVER ON THE EMITTERS.**

### 6.1 Get the firmware file

You need the merged file `flopshot-firmware-0.6.1-esp32s3.bin`. The repository has no release of the firmware at 24 December 2026. Thus use one of these two methods:

- Download the artifact of a run of the workflow "Controller firmware" on `main`. You must be signed in to GitHub, and GitHub keeps an artifact for 30 days ([firmware, builds from CI](../software/firmware/README.md#builds-from-ci)).
- If there is no artifact, build the file with ESP-IDF 5.5 ([firmware, build](../software/firmware/README.md#build)). This needs the command line.

- **Result:** the SHA-256 of a downloaded file agrees with its `.sha256` file.
- **Status:** the CI build of version 0.6.1 has no errors ([firmware, status](../software/firmware/README.md#status)). This is not a test of the hardware.

### 6.2 Load the firmware into the controller board

Connect the USB port of the ESP32-S3, not the UART port. Then use one of these two methods:

- The web page esptool-js, in Chrome or Edge ([load the firmware without ESP-IDF](../software/firmware/README.md#load-the-firmware-without-esp-idf)). You do not need the capture app.
- The command `flopshot-firmware-update` ([load the firmware from the capture app](../software/firmware/README.md#load-the-firmware-from-the-capture-app)). It examines the file and the result, but you must do step 7.1 first. If the command refuses a new controller board, put the chip in the ROM download mode ([recovery](../software/host/README.md#recovery)).

- **Result:** the command `info` in the console shows the version 0.6.1, an ESP32-S3, 16 MB of flash and 8 MB of PSRAM.
- **Status:** version 0.6.0 was loaded with `flopshot-firmware-update` on the controller board alone on 12 December 2026 ([first run on hardware](../software/firmware/README.md#first-run-on-hardware)). Version 0.6.1 on hardware: **not measured**. The web page with a FlopShot file: **not measured**.

**CAUTION: WHEN THE CONTROLLER BOARD IS ON THE BOARD, INSTALL THE SHUNT ON J10 PINS 1-2 (SAFE) BEFORE EACH FIRMWARE UPDATE.** The [firmware README](../software/firmware/README.md#load-the-firmware-from-the-capture-app) gives the reason.

### 6.3 Examine the controller board alone

1. Do the [self test](../software/firmware/README.md#self-test) with a jumper wire from GPIO8 to GPIO12.
2. Measure the 5V pin from each USB socket ([hardware design, section 10.3](../hardware/docs/hardware-design.md#103-controller-board-and-flash-limiter), step 1).
3. Compare the pin labels with the pin sequence of the ESP32-S3-DevKitC-1 ([specifications, section 3.7](../hardware/docs/specifications.md#37-controller-pins)).

Remove the jumper wire after the self test. The [bench procedure with nothing attached](../software/firmware/README.md#bench-procedure-with-nothing-attached) is an optional test of the full shot sequence.

- **Result:** each pulse of the self test agrees with the command within 1 us, and the 5V pin is between 4.5 V and 5.0 V.
- **Status:** **not measured**.

### 6.4 Install the controller board

Disconnect all power. Install the controller board in J2 and J3, with its USB sockets at the right edge ([hardware design, section 10.3](../hardware/docs/hardware-design.md#103-controller-board-and-flash-limiter), steps 3 to 5). Then connect only its USB cable. Do not connect the USB-C power supply.

- **Result:** the console answers `info`, and TP1 is less than 1 V. In this condition the strobe cannot flash.
- **Status:** **not measured**.

### 6.5 Examine the flash limiter with a logic analyser

Do [hardware design, section 10.3](../hardware/docs/hardware-design.md#103-controller-board-and-flash-limiter), steps 6 to 10. The procedure does not name the console commands. They are in [console commands](../software/firmware/README.md#console-commands): `arm bench` sets ARM to high, `flash` gives flash commands, and `hold` holds the flash command high for 1 ms. The firmware limits a flash to 40 us. Thus only `hold` shows the limit of the hardware.

Step 9 of the procedure needs the radio of the controller. The firmware does not start the radio, and the repository gives no method to do this step.

- **Result:** TP11 is 2.3 V or more. With `hold`, the pulse at TP10 is between 44 and 55 microseconds. The time before a new pulse is between 282 and 350 microseconds. At the end the shunt is on J10 pins 1-2 (SAFE) again.
- **Status:** **not measured**.

### 6.6 Give the first flashes

Do this step only if step 6.5 was correct. Do [hardware design, section 10.4](../hardware/docs/hardware-design.md#104-first-flashes) with the cover on the emitters: first with the laboratory power supply, then with the USB-C power supply. The command `flashtest` gives one flash and measures the bank voltage before and after it. Use `arm bench` first when the bank voltage is less than 13.0 V.

- **Result:** at 15 V the bank voltage decreases by 0.2 V to 0.55 V. The lamp IR ON stays dark between the flashes. At the end the shunt is on J10 pins 1-2 (SAFE) again.
- **Status:** **not measured**.

If a check of step 6.5 or 6.6 is not correct, stop. Do not continue to section 7 with this board.

### 6.7 Install the lenses and the filters

Disconnect all power. Install the lenses in the cameras. Put a filter in each filter cap, and put the cap on the lens ([filter cap, assemble](../hardware/filter-cap/README.md#assemble), steps 1 to 6). Do not use cyanoacrylate adhesive near the glass. You adjust the focus in step 8.2.

- **Result:** the caps do not move when you touch them lightly, and the corners of the image are not darker with the cap ([checks](../hardware/filter-cap/README.md#checks); do this check after step 7.4).
- **Status:** the owner used the two cameras with 850 nm filters on 12 December 2026 ([enclosure, measured arrangement](../hardware/enclosure/README.md#measured-arrangement)). The printed filter cap: **not measured**.

### 6.8 Assemble the enclosure

Make sure that the bank voltage is less than 1 V. Do [enclosure, assemble](../hardware/enclosure/README.md#assemble), steps 1 to 5. Remember:

- The board is upside down on the camera bar. The SAFE position of J10 is the two pins nearer the centre of the board.
- Camera A is on the right, seen from the front. Connect camera A to J4 and camera B to J5.
- Attach the cables as in [cable ties](../hardware/enclosure/README.md#cable-ties). A pull on the cables must not pull the connectors.
- Keep the shunt on J10 pins 1-2 (SAFE).

- **Result:** nothing moves when you touch the unit, and the USB plugs go into their sockets without force.
- **Status:** the owner installed the two cameras in camera bar revision 2 ([enclosure, status](../hardware/enclosure/README.md#status)). Camera bar revision 3, the tower revision 2 and the board in the enclosure: **not measured**.

## 7. Install the capture app

The computer must have Windows 10 or Windows 11, 64-bit ([capture app design, section 4](../software/docs/capture-app-design.md#4-decisions)). The app has no installer: you must use the command line.

Keep the shunt on J10 pins 1-2 (SAFE) and the USB-C power supply disconnected in this section.

### 7.1 Install the app

Get a copy of this repository on the computer. The repository gives no procedure for this: use git or the ZIP file of GitHub. Then install uv and do the command `uv sync` in the folder `software\host` ([capture app, install](../software/host/README.md#install-windows)).

- **Result:** the command `uv run flopshot --version` shows the version of the app.
- **Status:** tools of the app operated on the Windows 10 computer of the owner on 12 December 2026 ([firmware, first run on hardware](../software/firmware/README.md#first-run-on-hardware)). An install by a different person: **not measured**.

### 7.2 Operate the app with the simulated controller

Do the command `uv run flopshot --sim` and start a session ([run the app](../software/host/README.md#run-the-app)). Push R to arm the simulated controller. Push Esc to stop it. This step uses no hardware.

- **Result:** a shot shows each 15 s with a verdict, the images and the shot data.
- **Status:** the tests of the app use the simulated controller and the test cameras ([capture app design, section 2](../software/docs/capture-app-design.md#2-status)). This is not a test of the hardware.

### 7.3 Examine the link to the controller

Find the port in the Windows Device Manager. Do the command `uv run flopshot-link-check --port COM5` with the name of your port ([link check](../software/host/README.md#link-check-controller-board-on-the-desk)). The command does not arm the strobe.

- **Result:** the summary shows the `hello` record with the version of the firmware, the answers to the `clock` requests and a complete dump. The open of the port does not reset the controller.
- **Status:** done on 12 December 2026 with the controller board alone and firmware 0.6.0 ([first run on hardware](../software/firmware/README.md#first-run-on-hardware)). With the board attached: **not measured**.

### 7.4 Examine the cameras

1. Connect the two cameras to two different USB host controllers of the computer ([calibration, section 5.2](../software/docs/calibration.md#52-camera-mode)).
2. Do the command `uv run flopshot-camera-probe --list`. Write down the identification of each camera: its USB serial number, or its device path.
3. Find which one is camera A: disconnect one camera and do the command again.
4. If the VID:PID of your cameras is not in the table of [camera models](../software/host/README.md#camera-models), do the full [camera probe](../software/host/README.md#camera-probe-issue-26). It gives the stream flag that the app needs.

A camera without a serial number has the identity of its USB port. Do not move it to a different port.

- **Result:** the list shows two cameras, and you know which one is camera A.
- **Status:** the owner's two cameras (0C45:636D) gave images on 11 December 2026 ([camera models](../software/host/README.md#camera-models)). The camera model 32E4:9281: **not measured**. The trigger mode with a trigger signal: **not measured**.

### 7.5 Operate the app with the unit

1. Do the command `uv run flopshot --port COM5 --camera-a <text> --camera-b <text>` with your port and the identifications of step 7.4 ([options](../software/host/README.md#options)). Start a session.
2. Open the setup preview in the menu "Tools". The images must be upright. If they are not, set "Rotation" to 180 degrees in the tab "Cameras" of the settings window. The value applies from the next session ([settings and setup preview](../software/host/README.md#settings-and-setup-preview)).
3. End the session. Set the rotation before you calibrate: a calibration is valid only for the rotation of its pictures.

With the 850 nm filters, the image is dark in room light. Use the infrared lamp of step 8.1 to see an image.

- **Result:** the status row shows the controller with its firmware version and the two cameras. The two images are upright. The arm state is "NOT ARMED".
- **Status:** **not measured** ([capture app, status](../software/host/README.md#flopshot-capture-app)).

## 8. Calibrate the cameras

Do the camera calibration one time. Do it again after you loosen a camera, change the focus or remove the camera bar from the tower ([enclosure, use](../hardware/enclosure/README.md#use)). The session calibration is a different procedure. You do it at the start of each session (step 10.5).

### 8.1 Prepare the light

Disconnect the USB-C power supply of the board. The cameras get their power from USB. With the filters, the cameras need a continuous 850 nm lamp ([calibration, section 11](../software/docs/calibration.md#11-light-and-safety)). Put it at the side, not behind the cameras. The radiation of this lamp is also not visible: obey the rules of its maker, and do not look into it from near. The repository does not give a lamp model or its power.

Look at the calibration target through one camera ([calibration target, checks](../hardware/calibration-target/README.md#checks-after-the-print), "Infrared contrast").

- **Result:** the white squares are bright and the black squares are dark.
- **Status:** the cameras found the target of the owner with the filters and an infrared lamp on 12 December 2026 ([calibration target, status](../hardware/calibration-target/README.md#status)). Your filament and your lamp: **not measured**.

### 8.2 Set the focus and lock it

Close the capture app. Use the bench tool `focus_gui.py` with the calibration target ([bench tool](../software/tools/bench/README.md#focus_guipy-set-the-focus)). It is a rough tool: it opens camera index 0 and 1 and turns each image 180 degrees. You can also use the focus value of the setup preview. Put the target at approximately 0.58 m: this one focus is sharp from 0.5 m to 0.7 m by calculation ([camera geometry study, section 11](../software/docs/camera-geometry-study.md#11-focus)). Lock each lens. The filter cap README tells you to use the light of the strobe, but the setup preview does not arm the strobe. Use the lamp.

- **Result:** the focus score stays at its best value after you lock the lens.
- **Status:** the owner set the focus of the two lenses with this tool, the filters and an infrared lamp on 12 December 2026 ([bench tool](../software/tools/bench/README.md#bench-tool-for-the-cameras)). The focus with the printed filter cap: **not measured**.

### 8.3 Do the camera calibration

Hold the target at its edges, 0.3 m or more from the unit. In the folder `software\host`, do this command with a new folder, your two cameras and your measured square size:

    uv run flopshot-calibrate capture <new folder> --board ..\..\hardware\calibration-target\board.json --square-mm <measured size> --camera-a <text> --camera-b <text> --optics final --filters-installed --focus-locked --store

[Calibration, section 4](../software/docs/calibration.md#4-the-pictures) tells how to hold the target, and [section 10](../software/docs/calibration.md#10-the-command) gives the options. The option `--board` is necessary: the default board of the tool is a different one. Measure some markers too, and give their size with `--marker-mm`.

The tool compares the distance between the cameras with 250 mm. It gives a warning above 1 % and refuses above 2 % ([section 6.1](../software/docs/calibration.md#61-limits)). The unit of the owner had 245.4 mm, which is 1.8 % less. Thus a warning is possible with a correct unit. First examine the measured square size if you get this result.

- **Result:** the status is `ok` or `warning`, not `refused`. The tab "Camera calibration" of the app (menu "Tools", "Calibration...") shows the calibration as the active one.
- **Status:** the owner's cameras were calibrated on 12 December 2026 with a different, rough script on camera bar revision 2 ([enclosure, measured arrangement](../hardware/enclosure/README.md#measured-arrangement)). The command `flopshot-calibrate` with real cameras, and camera bar revision 3: **not measured**.

### 8.4 Assemble and measure the calibration fixture

You need the calibration fixture for the session calibration. Install four golf balls and the spirit level ([assembly](../hardware/calibration-fixture/README.md#assembly)). Measure the fixture and make its fixture definition file ([measurement procedure](../hardware/calibration-fixture/README.md#measurement-procedure)). This needs a height gauge, a surface plate, a caliper and a Python command. Then select the file in the calibration window with "Select fixture file...".

Without a measurement you can select `hardware/calibration-fixture/fixture-definition-design.json`. The app then gives the warning `fixture_not_measured` and does not correct the scale.

- **Result:** the tool gives an RMS below approximately 0.06 mm, and the tab "Session calibration" shows your `fixture_id` with "measured positions".
- **Status:** **not measured** ([calibration fixture, status](../hardware/calibration-fixture/README.md#status)).
