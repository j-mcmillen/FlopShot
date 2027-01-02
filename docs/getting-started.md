# FlopShot getting started: from an empty table to the first shot

## 1. About this document

This document gives the sequence of the work for a builder who starts with nothing: buy, print, solder, write the firmware, install the capture app, calibrate, connect OpenGolfSim, first shot.
It does not repeat the procedures. Each step links to the document that has the procedure.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.
[The glossary](glossary.md) gives the technical names.

**Nobody did this full sequence.** The owner did some of the steps with a first timing and strobe board (the board) of revision N, from 26 to 29 December 2026 (issues #37, #541 and #546). [What works today](what-works-today.md) gives the status of each function.

This page is for revision N of the board, the controller firmware 0.13.0 and enclosure version 1 (camera bar revision 3 with tower revision 2).

**Note:** revision O is a different design, for assembly by hand. It has its own [assembly guide](../hardware/docs/assembly-guide-rev-O.md). Do not use this page for revision O.

How to read the steps:

- **Result** is the result that you must see before you go to the next step.
- **Status** tells if a person did the step with the hardware, with the date and the source. The words **not measured** tell that there is no evidence of this.
- The dates are from the unit of the owner. Your parts can give a different result.

You must be able to solder through-hole parts and to use a multimeter. You must also have a laboratory power supply and a logic analyser ([instruments](../hardware/docs/hardware-design.md#61-instruments)).

The accuracy of the analysis was examined only on synthetic images, and the first real shots gave no ball speed (issue #562). Thus do not expect correct shot data from the first shots.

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

**Result:** you know each part that you must buy, and each part that you must select yourself.\
**Status:** the owner has the controller boards, the two cameras and the two lenses ([critical path, section 4](critical-path.md#4-present-condition)). A full unit from this list: **not measured**.

### 3.2 Order the board

Order the board with the surface-mount parts installed. Use the files of `hardware/timing-strobe-board/fab/rev-N/` and the procedure in [hardware design, section 8](../hardware/docs/hardware-design.md#8-manufacture). Do not use the folder `fab/rev-M/`. Before you pay:

- Select the type of assembly ([section 8.1](../hardware/docs/hardware-design.md#81-type-of-assembly)). The Standard service is the safer selection for the emitters.
- Make sure that no part is missing from the order ([section 8.2](../hardware/docs/hardware-design.md#82-stock)). You cannot install a surface-mount part later.
- Examine the placement preview ([section 8.3](../hardware/docs/hardware-design.md#83-placement-preview)).

**Result:** the assembler accepts the order with all 169 parts, and each part of the table in section 8.3 is correct in the preview.\
**Status:** the owner ordered revision N on 6 December 2026 with the Economic service. All the parts of the table in section 8.3 were correct in the preview ([hardware design, section 11](../hardware/docs/hardware-design.md#11-items-that-are-open)). An assembled board operates since 26 December 2026 (issue #37).

### 3.3 Order the parts that you install on the board

The assembler does not install eight parts: the side radar (A1), the sockets J2 and J3, and the connectors J6, J9, J10, J12 and J13. The list is `hardware/timing-strobe-board/fab/rev-N/fit-by-hand.csv`. Read also [the parts that you must buy with care](../hardware/docs/bom.md#4-parts-that-you-must-buy-with-care). You also need shunts for J6, J9 and J10.

**Result:** you have the eight parts, the shunts and the controller board.\
**Status:** **not measured**.

## 4. Print the parts

Print these parts while you wait for the board. Each README gives the material, the orientation and the settings.

### 4.1 Print the insert test coupon

Print `insert-test-coupon.stl` and install one M3 insert and one M2 insert in it ([enclosure, hardware](../hardware/enclosure/README.md#hardware)).

**Result:** the two inserts go in and are not loose. If not, change the diameter in the script before you print the camera bar.\
**Status:** **not measured**.

### 4.2 Print the enclosure

Print the camera bar revision 3 and the tower revision 2 ([enclosure, print](../hardware/enclosure/README.md#print)). Do not mix them with bar revision 2 or tower revision 1: the screw positions are different. The bar is 300 mm long. The README gives its position on a print bed of 256 mm x 256 mm. The repository has no bar in two pieces for a smaller bed.

**Result:** the bar is flat, and the insert holes are open.\
**Status:** **not measured**. The owner printed and used only camera bar revision 2 ([enclosure, status](../hardware/enclosure/README.md#status)).

### 4.3 Print the filter caps

Print one filter cap with the bore of 14.2 mm. Do the fit check, then print the second cap ([filter cap, print](../hardware/filter-cap/README.md#print) and [checks](../hardware/filter-cap/README.md#checks)). Measure the thickness of your filter disc first.

**Result:** the cap goes on the lens by hand and stays in position.\
**Status:** **not measured** ([filter cap, status](../hardware/filter-cap/README.md#status)).

### 4.4 Print the calibration target and its holder

Print the calibration target in white and black filament ([calibration target, print](../hardware/calibration-target/README.md#print)). Then do the checks "Scale" and "Flat" ([checks after the print](../hardware/calibration-target/README.md#checks-after-the-print)). Write down the measured size of a square: step 8.3 needs it. The [target holder](../hardware/calibration-target-holder/README.md#print) (two feet) is optional: step 8.3 does not need it.

**Result:** the scale and the flatness are in the limits of the table.\
**Status:** the owner printed the bottom variant and measured its scale on 12 December 2026: a square of 23.90 mm ([calibration target, status](../hardware/calibration-target/README.md#status)). The flatness, the top variant and the target holder: **not measured**.

### 4.5 Print the calibration fixture

Print the calibration fixture ([calibration fixture, print](../hardware/calibration-fixture/README.md#print)). It needs a print bed of 220 mm x 220 mm or larger. The spirit level is not selected: measure yours and set the pocket in the script before you print ([spirit level pocket](../hardware/calibration-fixture/README.md#spirit-level-pocket)).

**Result:** the bottom face is flat, and the notch and the blade are in their tolerances.\
**Status:** the owner has a printed fixture (28 December 2026, issue #527). Its dimensions: **not measured**.

### 4.6 Optional: print the ball marking jig

You need the ball marking jig only for the measured spin. Without it, the analysis estimates the spin from a model. Print the two halves and two clips of revision 2 ([ball marking jig, print](../hardware/ball-marking-jig/README.md#print)).

**Result:** the checks of [the first print](../hardware/ball-marking-jig/README.md#checks-on-the-first-print) are satisfactory.\
**Status:** the owner printed the two halves of revision 1. They are the present files. The owner printed a first clip of revision 2 on 23 December 2026 ([ball marking jig, status](../hardware/ball-marking-jig/README.md#status)). The clip in the folder has a change after that print: **not measured**.

## 5. Solder and assemble

Do the electrical checks with the board on the table, the right way up. In the enclosure the board is upside down, and the words "left", "right" and "below" in the procedures are then not correct. This is why the board goes into the enclosure only in step 6.8. The repository does not give this sequence: it is a selection of this page.

### 5.1 Examine the board before you install a part

Do the resistance checks ([hardware design, section 9.1](../hardware/docs/hardware-design.md#91-resistance-checks)). Look at the tops of C3 and C4: a top that is not flat shows damage from heat.

**Result:** each value is in the limits of section 9.1. If not, do not apply power.\
**Status:** **not measured**.

### 5.2 Do the polarity check of the emitters

Do the check with a laboratory power supply at 5.0 V and 50 mA ([hardware design, section 9.2](../hardware/docs/hardware-design.md#92-polarity-check-of-the-emitters), steps 1 to 8). Look at the emitters only through the camera of a telephone.

**Result:** all twelve emitters give an equal dim light, and the lamp IR ON gives a red light. If not, do not connect the USB-C power supply.\
**Status:** **not measured**: the owner did not do this check on the first board (issue #37).

### 5.3 Solder the connectors

Install J2, J3, J6, J9, J10, J12 and J13 in the sequence of section 9.2, "Then install the parts" ([hardware design, section 9.2](../hardware/docs/hardware-design.md#92-polarity-check-of-the-emitters)). Do the resistance checks at the pins of J2 after you solder the sockets. Then install a shunt on J10 pins 1-2 (SAFE) and a shunt on J6 pins 2-3 (INT). Do not install the side radar or the controller board at this time.

**Result:** the resistance checks at J2 agree with the list.\
**Status:** **not measured**.

### 5.4 Make the two camera cables

Each cable has four wires, from J4 (camera A) or J5 (camera B) to the two headers with two pins on the camera. A plus sign on the camera shows the positive pin of each header. The sources are [specifications, section 3.4](../hardware/docs/specifications.md#34-camera-interface) and the last item of "before the board arrives" in [hardware design, section 11](../hardware/docs/hardware-design.md#11-items-that-are-open).

| Pin of J4 or J5 | Signal | Pin on the camera |
| --- | --- | --- |
| 1 | Trigger output to the camera | Positive pin of the trigger header (FSIN) |
| 2 | Ground | Negative pin of the trigger header |
| 3 | Strobe signal from the camera | Positive pin of the strobe header |
| 4 | Ground | Negative pin of the strobe header |

A cable of 300 mm fits the enclosure ([enclosure, connections](../hardware/enclosure/README.md#connections)). The repository gives no procedure to make the cable, and it does not give the type of the connector on the camera. [The system bill of materials, section 4](system-bom.md#4-cables-and-power) gives the plug for the board.

**Result:** a multimeter shows a connection from each pin to its correct pin, and no connection between two pins.\
**Status:** the two cables of the owner operate at J4 and J5 (27 December 2026, issue #37).

### 5.5 Apply power for the first time

Use the laboratory power supply, without the controller board and without the side radar ([hardware design, section 10.1](../hardware/docs/hardware-design.md#101-first-power-from-a-laboratory-power-supply)). Put a cover on the emitters.

**Result:** TP1 is almost equal to the supply voltage. D3 ("15V OK") comes on above approximately 13 V. The lamp IR ON stays dark. TP18 is between 4.8 V and 5.2 V.\
**Status:** **not measured**: the owner did not do this step. The first power of the first board was from the USB-C power supply (issue #37).

### 5.6 Connect the USB-C power supply for the first time

Do [hardware design, section 10.2](../hardware/docs/hardware-design.md#102-first-connection-of-the-usb-c-power-supply). The power supply must have USB Power Delivery and a 15 V output.

**Result:** the +15V supply and TP1 are between 13.5 V and 15.5 V. A value of approximately 6 V at TP1 shows that the emitters are on: disconnect the power supply immediately.\
**Status:** done on 26 December 2026: the bank voltage was 14.6 V (issue #37). Thus the request for 15 V operates with the power supply of the owner.

### 5.7 Install the side radar

Do this only if TP18 was correct in step 5.5. The side radar is sensitive to static electricity: use a wrist strap and a grounded soldering iron. Follow "To install the radar module A1" in [hardware design, section 9.2](../hardware/docs/hardware-design.md#92-polarity-check-of-the-emitters). First make sure that the laws of your country let you operate a 24 GHz module ([safety, section 5](safety.md#5-radio)).

**Result:** the cover of the module is against the board, and its pin row is adjacent to the amplifier.\
**Status:** the side radar of the first board operates: it showed the movement of a hand on 26 December 2026 (issue #37).

## 6. Write the firmware

Do steps 6.1 to 6.3 with the controller board alone on the table, not on the board. This section also contains the checks that need the firmware, and the assembly of the enclosure.

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. IN STEP 6.6 THE EMITTERS FLASH. KEEP THE COVER ON THE EMITTERS.**

### 6.1 Get the firmware file

You need the merged file `flopshot-firmware-0.13.0-esp32s3.bin`. The repository has no release of the firmware at 29 December 2026. Thus use one of these two methods:

- Download the artifact of a run of the workflow "Controller firmware" on `main`. You must be signed in to GitHub, and GitHub keeps an artifact for 30 days ([firmware, builds from CI](../software/firmware/README.md#builds-from-ci)).
- If there is no artifact, build the file with ESP-IDF 5.5 ([firmware, build](../software/firmware/README.md#build)). This needs the command line.

**Result:** the SHA-256 of a downloaded file agrees with its `.sha256` file.\
**Status:** version 0.13.0 operates on the board of the owner (28 and 29 December 2026, issues #527 and #546).

### 6.2 Load the firmware into the controller board

Connect the USB port of the ESP32-S3, not the UART port. Then use one of these two methods:

- The web page esptool-js, in Chrome or Edge ([load the firmware without ESP-IDF](../software/firmware/README.md#load-the-firmware-without-esp-idf)). You do not need the capture app.
- The command `flopshot-firmware-update` ([load the firmware from the capture app](../software/firmware/README.md#load-the-firmware-from-the-capture-app)). It examines the file and the result, but you must do step 7.1 first. If the command refuses a new controller board, put the chip in the ROM download mode ([recovery](../software/host/README.md#recovery)).

**Result:** the command `info` in the console shows the version 0.13.0, an ESP32-S3, 16 MB of flash and 8 MB of PSRAM.\
**Status:** version 0.6.0 was loaded with `flopshot-firmware-update` on the controller board alone on 12 December 2026 ([first run on hardware](../software/firmware/README.md#first-run-on-hardware)). Version 0.9.0 was loaded with the same command on 26 December 2026, with the controller board on the board (issue #37). The web page with a FlopShot file: **not measured**.

**CAUTION: WHEN THE CONTROLLER BOARD IS ON THE BOARD, INSTALL THE SHUNT ON J10 PINS 1-2 (SAFE) BEFORE EACH FIRMWARE UPDATE.** The [firmware README](../software/firmware/README.md#load-the-firmware-from-the-capture-app) gives the reason.

### 6.3 Examine the controller board alone

1. Do the [self test](../software/firmware/README.md#self-test) with a jumper wire from GPIO8 to GPIO12.
2. Measure the 5V pin from each USB socket ([hardware design, section 10.3](../hardware/docs/hardware-design.md#103-controller-board-and-flash-limiter), step 1). If the pin has no 5 V, the solder link IN-OUT of the controller board is possibly open. This was the condition of the controller board of the owner: the microphone trigger cannot operate without this supply (issue #37).
3. Compare the pin labels with the pin sequence of the ESP32-S3-DevKitC-1 ([specifications, section 3.7](../hardware/docs/specifications.md#37-controller-pins)).

Remove the jumper wire after the self test. The [bench procedure with nothing attached](../software/firmware/README.md#bench-procedure-with-nothing-attached) is an optional test of the full shot sequence.

**Result:** each pulse of the self test agrees with the command within 1 us, and the 5V pin is between 4.5 V and 5.0 V.\
**Status:** the owner measured the 5V pin on 26 December 2026. It gave no 5 V until the solder link was closed (issue #37). The self test: **not measured**.

### 6.4 Install the controller board

Disconnect all power. Install the controller board in J2 and J3, with its USB sockets at the right edge ([hardware design, section 10.3](../hardware/docs/hardware-design.md#103-controller-board-and-flash-limiter), steps 3 to 5). Then connect only its USB cable. Do not connect the USB-C power supply.

**Result:** the console answers `info`, and TP1 is less than 1 V. In this condition the strobe cannot flash. If the console does not answer, push the RESET button: the controller board can start in the ROM download mode after a new connection.\
**Status:** the controller board of the owner operates on the board since 26 December 2026. It started in the ROM download mode three times. The RESET button or a new connection corrected this (issue #37).

### 6.5 Examine the flash limiter with a logic analyser

Do [hardware design, section 10.3](../hardware/docs/hardware-design.md#103-controller-board-and-flash-limiter), steps 6 to 10. The procedure does not name the console commands. They are in [console commands](../software/firmware/README.md#console-commands): `arm bench` sets ARM to high, `flash` gives flash commands, and `hold` holds the flash command high for 1 ms. The firmware limits a flash to 40 us. Thus only `hold` shows the limit of the hardware.

Step 9 of the procedure needs the radio of the controller. The firmware does not start the radio, and the repository gives no method to do this step.

**Result:** TP11 is 2.3 V or more. With `hold`, the pulse at TP10 is between 44 and 55 microseconds. The time before a new pulse is between 282 and 350 microseconds. At the end the shunt is on J10 pins 1-2 (SAFE) again.\
**Status:** **not measured**: the owner did not do this step on the first board (issue #37). This is not a permission to skip it.

### 6.6 Give the first flashes

Do this step only if step 6.5 was correct. Do [hardware design, section 10.4](../hardware/docs/hardware-design.md#104-first-flashes) with the cover on the emitters: first with the laboratory power supply, then with the USB-C power supply. The command `flashtest` gives one flash and measures the bank voltage before and after it. Arm the strobe before each `flashtest`: without an arm, the firmware refuses the command. Use `arm bench` when the bank voltage is less than 13.0 V. Use `arm` when it is from 13.0 V to 15.8 V. The arm ends after 30 s if you give no time.

**Result:** at 15 V the bank voltage decreases by 0.2 V to 0.55 V. The lamp IR ON stays dark between the flashes. At the end the shunt is on J10 pins 1-2 (SAFE) again.\
**Status:** 26 December 2026, with the USB-C power supply: a flash of 40 us decreased the bank voltage by 285 mV, and twelve of twelve emitters gave light (issue #37). The laboratory power supply was not used.

If a check of step 6.5 or 6.6 is not correct, stop. Do not continue to section 7 with this board.

### 6.7 Install the lenses and the filters

Disconnect all power. Install the lenses in the cameras. Put a filter in each filter cap, and put the cap on the lens ([filter cap, assemble](../hardware/filter-cap/README.md#assemble), steps 1 to 6). Do not use cyanoacrylate adhesive near the glass. You adjust the focus in step 8.2.

**Result:** the caps do not move when you touch them lightly. Step 7.5 shows if a cap makes the corners of the image darker.\
**Status:** the owner used the two cameras with 850 nm filters on 12 December 2026 ([enclosure, measured arrangement](../hardware/enclosure/README.md#measured-arrangement)). The printed filter cap: **not measured**.

### 6.8 Assemble the enclosure

Make sure that the bank voltage is less than 1 V. Remove the wire that you soldered to R2 for the laboratory power supply. The hardware design does not tell when to remove this wire. Do [enclosure, assemble](../hardware/enclosure/README.md#assemble), steps 1 to 5. Remember:

- The board is upside down on the camera bar. The SAFE position of J10 is the two pins nearer the centre of the board.
- Camera A is on the right, seen from the front. Connect camera A to J4 and camera B to J5.
- Attach the cables as in [cable ties](../hardware/enclosure/README.md#cable-ties). A pull on the cables must not pull the connectors.
- Keep the shunt on J10 pins 1-2 (SAFE).

**Result:** nothing moves when you touch the unit, and the USB plugs go into their sockets without force.\
**Status:** the owner uses camera bar revision 3 and tower revision 2 with the board and the two cameras ([enclosure, status](../hardware/enclosure/README.md#status)). The dimensions of the printed parts: **not measured**.

## 7. Install the capture app

The computer must have Windows 10 or Windows 11, 64-bit ([capture app design, section 4](../software/docs/capture-app-design.md#4-decisions)). The app has no installer: you must use the command line.

Keep the shunt on J10 pins 1-2 (SAFE) and the USB-C power supply disconnected in this section.

### 7.1 Install the app

Get a copy of this repository on the computer. The repository gives no procedure for this: use git or the ZIP file of GitHub. Then install uv and do the command `uv sync` in the folder `software\host` ([capture app, install](../software/host/README.md#install-windows)).

**Result:** the command `uv run flopshot --version` shows the version of the app.\
**Status:** tools of the app operated on the Windows 10 computer of the owner on 12 December 2026 ([firmware, first run on hardware](../software/firmware/README.md#first-run-on-hardware)). An install by a different person: **not measured**.

### 7.2 Operate the app with the simulated controller

Do the command `uv run flopshot --sim` and start a session: type a name and push Enter ([run the app](../software/host/README.md#run-the-app)). Push R to arm the simulated controller. Push Esc to stop it. This step uses no hardware.

**Result:** a shot shows each 15 s with a verdict (in the box "Capture checks") and the images. The main window shows "Shot data: failed" with the reason. This is correct here: the images of the test cameras do not show a ball that the analysis can find.\
**Status:** the tests of the app use the simulated controller and the test cameras ([capture app design, section 2](../software/docs/capture-app-design.md#2-status)). This is not a test of the hardware. The failed shot data was seen with `flopshot-record --sim`, not in the window of the app.

### 7.3 Examine the link to the controller

Find the port in the Windows Device Manager. Do the command `uv run flopshot-link-check --port COM5` with the name of your port ([link check](../software/host/README.md#link-check-controller-board-on-the-desk)). The command does not arm the strobe.

**Result:** the summary shows the `hello` record with the version of the firmware, the answers to the `clock` requests and a complete dump. The open of the port does not reset the controller.\
**Status:** done on 12 December 2026 with the controller board alone and firmware 0.6.0 ([first run on hardware](../software/firmware/README.md#first-run-on-hardware)). With the board attached: done on 26 December 2026 with firmware 0.9.0 (issue #37).

### 7.4 Examine the cameras

1. Connect the two cameras to two different USB host controllers of the computer ([calibration, section 5.2](../software/docs/calibration.md#52-camera-mode-of-the-capture-command)).
2. Do the command `uv run flopshot-camera-probe --list`. Write down the identification of each camera: its USB serial number, or its device path.
3. Find which one is camera A: disconnect one camera and do the command again.
4. If the VID:PID of your cameras is not in the table of [camera models](../software/host/README.md#camera-models), do the full [camera probe](../software/host/README.md#camera-probe-issue-26). It gives the stream flag that the app needs.

The app uses the cameras in stream mode with MJPG, 1280 x 800 pixels: a frame each 8 ms from each camera. Close the other programs that use much of the processor while you use the app.

A camera without a serial number has the identity of its USB port. Do not move it to a different port. Do not connect the controller board to the USB port adjacent to a camera: one camera of the owner then disconnected again and again (issue #37).

**Result:** the list shows two cameras, and you know which one is camera A.\
**Status:** the owner's two cameras (0C45:636D) gave images on 11 December 2026 ([camera models](../software/host/README.md#camera-models)). The camera model 32E4:9281: **not measured**. The trigger mode with a trigger signal: 27 December 2026, the picture came approximately 9.1 ms after the trigger (issue #502).

### 7.5 Operate the app with the unit

1. Do the command `uv run flopshot --port COM5 --camera-a <text> --camera-b <text>` with your port and the identifications of step 7.4 ([options](../software/host/README.md#options)). Start a session.
2. Open the page `Setup` (Ctrl+2) and push "Adjust..." of the step "Camera pictures". The images must be upright. If they are not, set "Rotation" to 180 degrees below the picture, then push "Apply". The value applies at once ([settings and tee zones](../software/host/README.md#settings-and-tee-zones)).
3. Do the check "Shade from the cap" for each filter cap ([filter cap, checks](../hardware/filter-cap/README.md#checks)). Remove the filter disc and the ring for this check. Install them again after it.
4. Set the rotation before you calibrate: a calibration is valid only for the rotation of its pictures.

With the 850 nm filters, the image is dark in room light. In stream mode, use an 850 nm lamp to see an image. In trigger mode, the page `Camera pictures` shows "No picture" without the light of the strobe, also with a lamp. When the strobe operates, the page can use its light in the two modes: read the text above the button before you push it. For the focus, the app can use the light of the strobe (step 8.2).

**Result:** the top bar shows the controller with its firmware version and the two cameras. The two images are upright. The corners of the images are not darker with the cap. The arm state is "NOT ARMED".\
**Status:** the owner used the app with the board and the two cameras on 29 December 2026 (issue #546). The check of the filter cap: **not measured**.

## 8. Calibrate the cameras

Do the camera calibration one time. Do it again after you loosen a camera, change the focus or remove the camera bar from the tower ([enclosure, use](../hardware/enclosure/README.md#use)). The session calibration is a different procedure. You do it at the start of each session (step 10.6).

### 8.1 Prepare the light

The strobe of the unit gives the light. A lamp is not necessary. The strobe will be armed while you hold the calibration target in front of the unit:

- Hold the calibration target 0.3 m or more from the unit. Keep 100 mm or more between the emitters and the eyes ([safety, section 2.5](safety.md#25-calibration-flashes-of-the-session-calibration)).
- The lamp IR ON blinks: this is normal. If it gives a continuous light, disconnect the USB-C power supply immediately.

1. Connect the USB-C power supply of the board. Start the capture app and a session with the two cameras in stream mode (the default) and firmware 0.8.0 or later.
2. Put the computer display where you can read it from the unit.
3. Set the tee zones and switch the tee watcher on, with its watch flashes ([step 10.5](#105-set-the-tee-zones)). There is no ball on the tee. The position of the zones is not important for this calibration.

**Result:** the app shows the controller and the two cameras as connected.\
**Status:** the app found the calibration target in the light of the strobe on 29 December 2026 (issue #541). The cameras found the calibration target of the owner with the filters and an infrared lamp on 12 December 2026 ([calibration target, status](../hardware/calibration-target/README.md#status)).

### 8.2 Set the focus and lock it

Do this step one time, or when a picture is not sharp. A new focus makes each earlier camera calibration not valid.

1. On the page `Setup`, open the step "Camera calibration". Select the file `hardware/calibration-target/board.json` in the field "Board". Measure some squares and some markers, and give their sizes. The app keeps these values. Then push "Focus of the lenses...".
2. Read the warning on the page. Make sure that no person has the eyes nearer than 100 mm to the emitters. Then push "Start the focus step: this arms the strobe". You do not push R, and a tee zone is not necessary. Do not go to the unit before the page tells "on".
3. Put the calibration target at approximately 0.58 m: this one focus is sharp from 0.5 m to 0.7 m by calculation ([camera geometry study, section 11](../software/docs/camera-geometry-study.md#11-focus)).
4. Turn the lens of one camera. The page shows a large number, BETTER or WORSE, and the best value. Turn the lens until the number is at its best value. Lock the lens. Do the same for the other camera.
5. Push "The focus is set": the app stops the strobe. Continue with step 8.3.

**Result:** the number stays at its best value after you lock the lens.\
**Status:** the page and its button are tested only with the simulated controller (issue #630): **not measured** with the hardware. The owner did the earlier focus step of the app on 29 December 2026, with the filters and the light of the strobe (issue #541). Before, the owner set the focus of the two lenses with the bench tool `focus_gui.py` ([bench tool](../software/tools/bench/README.md#focus_guipy-set-the-focus)), the filters and an infrared lamp on 12 December 2026. The focus with the printed filter cap: **not measured**.

### 8.3 Do the camera calibration

1. On the page `Setup`, open the step "Camera calibration" (or the menu "Tools", "Camera calibration..."). The page shows the board and its measured sizes of step 8.2. Correct them if necessary.
2. Set "Optics" to "Final", and select "IR filters installed" and "Focus locked", if this is correct. Keep "Take each picture" at "When the board is in the box and still". With "By the time", the app takes a picture after a fixed time.
3. Read the warning on the page. Make sure that no person has the eyes nearer than 100 mm to the emitters. Then push "Start the pictures: this arms the strobe". You do not push R, and a tee zone is not necessary. When the display shows GO TO THE UNIT, take the calibration target at its edges and go to the unit. You have 10 s.
4. Obey the large word on the display. Do not push a key. The live pictures are as a mirror: when you move the calibration target to your right, it goes to the right on the screen.
   - MOVE TO THE BOX: move the calibration target into the blue box on the picture, and hold it at the same size and tilt as the box. The text below the word tells the direction. The strobe also flashes if the calibration target is still for 3 s at another place.
   - HOLD STILL: do not move the calibration target. The strobe gives two short groups of flashes, without a countdown.
   - MOVE: go to the next position. If the board is not in the box after 20 s, the app takes a picture by the clock.
   - The display also shows GOOD or NOT USED, the count, the areas of each picture that are done (green), and what is missing.
5. The app stops when it has sufficient pictures (20 with the two cameras or more; approximately 2 to 3 minutes), and calculates.
6. If the display shows PAUSED (for example at the end of the arm time), push "Continue with these pictures: this arms the strobe". The same button is there after a result that is refused.
7. After the result, push "End". The app stopped the strobe when it started to calculate. If the top bar still shows ARMED (you armed with R before), push Esc.

[Calibration, section 4](../software/docs/calibration.md#4-the-pictures) tells how to hold the calibration target, and [section 5.5](../software/docs/calibration.md#55-the-pictures-with-the-strobe-in-the-app) tells what the app does.

The tool compares the distance between the cameras with the field "Camera spacing (mm)" of the page (250 mm by default; give 350 mm for enclosure version 2). It gives a warning above 1 % and refuses above 2 % ([section 6.1](../software/docs/calibration.md#61-limits)). The unit of the owner had 245.4 mm, which is 1.8 % less. Thus a warning is possible with a correct unit. First examine the measured square size if you get this result. If it is correct, the button "Use ... mm" of the result puts the measured distance into the field.

**Result:** the status is `ok` or `warning`, not `refused`. The page "Camera calibration" shows the calibration as the active one.\
**Status:** the page and its button are tested only with the simulated controller (issue #637): **not measured** with the hardware. The owner's cameras were calibrated on 12 December 2026 with a different, rough script on camera bar revision 2 ([enclosure, measured arrangement](../hardware/enclosure/README.md#measured-arrangement)). The owner did the procedure of the app with the strobe two times on 29 December 2026, and the app refused the two results (issue #541). Pull request #549 then changed how the app takes the pictures. This change with a person at the unit, and camera bar revision 3: **not measured**.

### 8.4 Assemble and measure the calibration fixture

You need the calibration fixture for the session calibration. Install four golf balls and the spirit level ([assembly](../hardware/calibration-fixture/README.md#assembly)). Measure the fixture and make its fixture definition file ([measurement procedure](../hardware/calibration-fixture/README.md#measurement-procedure)). This needs a height gauge, a surface plate, a caliper and a Python command. Then select the file on the page "Session calibration" with "Select fixture file...".

Without a measurement you can select `hardware/calibration-fixture/fixture-definition-design.json`. The app then gives the warning `fixture_not_measured` and does not correct the scale.

**Result:** the tool gives an RMS below approximately 0.06 mm, and the page "Session calibration" shows your `fixture_id` with "measured positions".\
**Status:** the fixture of the owner has its four golf balls (28 December 2026, issue #527). The measurement of the fixture: **not measured**.

## 9. Connect OpenGolfSim

### 9.1 Send a test shot from the command line

Install OpenGolfSim on the computer. The repository does not give a procedure for this: use the [help pages of OpenGolfSim](https://help.opengolfsim.com/desktop/apis/). Open its practice range. Then do the command:

    uv run flopshot-opengolfsim-test --send --host 127.0.0.1 --port 3111 --ball-speed 150 --vla 12.5 --hla 0 --spin 2500 --spin-axis 0

A test shot is a real shot for OpenGolfSim: use the practice range, not a round ([OpenGolfSim output, section 4](../software/docs/opengolfsim-output.md#4-flopshot-values-and-integration-59)).

**Result:** OpenGolfSim plays the shot, and the command shows the shot that OpenGolfSim sends back.\
**Status:** done on 10 December 2026 with OpenGolfSim 1.21.2 on Windows ([OpenGolfSim output, section 2](../software/docs/opengolfsim-output.md#2-confirmed-protocol-opengolfsim-documentation-and-live-test)).

### 9.2 Connect the capture app

Start the app and a session. Select "OpenGolfSim..." in the menu "Connection", push Connect, then push "Send test shot" ([OpenGolfSim in the app](../software/host/README.md#opengolfsim-in-the-app)). The output is off at each start of the app: push Connect each time. The output operates only in a session in OpenGolfSim mode: select this mode in the start-session window, or in the menu "Session", "Mode", before you push Connect.

Keep "Send estimated values" on. Without it, OpenGolfSim does not get a shot with an estimated ball speed or an estimated launch angle (step 10.9).

**Result:** the tab shows CONNECTED, then "Test shot sent".\
**Status:** the tab with OpenGolfSim Desktop: **not measured**.

## 10. First shot

**WARNING: IN THIS SECTION THE EMITTERS FLASH WITHOUT A COVER. KEEP THE EYES OF PERSONS AND ANIMALS 100 MM OR MORE FROM THE EMITTERS. PUSH ESC TO DISARM THE STROBE BEFORE YOU WORK NEAR THE UNIT. ALSO DISCONNECT THE USB-C POWER SUPPLY BEFORE YOUR HANDS COME NEAR THE BOARD.**

Start this section only if the checks of steps 6.5 and 6.6 were correct.

### 10.1 Optional: mark a ball

Do this only if you want the measured spin. Put the 24 dots on a ball ([ball marking jig, use](../hardware/ball-marking-jig/README.md#use)). Later, select the ball type "marked" in the app. The pattern is a first candidate, not the selected one.

**Result:** the dots are round and dry, and they are dark in the image of a camera with the filter.\
**Status:** **not measured** ([pattern status](../hardware/ball-marking-jig/README.md#pattern-status)).

### 10.2 Put the unit in its position

Put the unit on the ground with its front to the ball, 0.50 m to 0.78 m from the ball to camera A (best: 0.60 m to 0.70 m; the ball mark of enclosure version 2, 0.703 m, is correct) ([enclosure, use](../hardware/enclosure/README.md#use)). Camera B must be on the side of the target. Thus the unit is for a right-handed player only. The position along the target line has a limit: see [fixture specification, section 6.1](../software/docs/calibration-fixture-spec.md#61-assumptions-for-the-cameras). The ball and the club must not hit the unit. Use a net or a screen that can stop the ball ([safety, section 6](safety.md#6-golf)).

**Result:** the unit does not move when you touch it, and the distance is in the range. Step 10.5 shows if the tee is in the two images.\
**Status:** **not measured**.

### 10.3 Start the session with the strobe

1. With the USB-C power supply disconnected, move the shunt from J10 pins 1-2 (SAFE) to pins 2-3 ([headers and links](../hardware/docs/hardware-design.md#5-headers-and-links)).
2. Connect the USB-C power supply. Look at the lamp IR ON, not at the emitters.
3. Start the app with the command of step 7.5. The cameras operate in stream mode, the default ([options](../software/host/README.md#options)). The tee watcher, the session calibration and the shots all use this mode.
4. Select the club and the ball type. Without a club, a shot has no spin, and the app does not send it.
5. Open the practice range of OpenGolfSim. Use a session in OpenGolfSim mode and push Connect as in step 9.2: the output is off at each start of the app.

**Result:** the lamp IR ON is dark, D3 is on, and the arm state is "NOT ARMED". The tab "OpenGolfSim" shows CONNECTED.\
**Status:** the owner operated the strobe from the app on 29 December 2026 (issue #546). The connection to OpenGolfSim in this step: **not measured**.

### 10.4 Examine the camera trigger and the shutter signal

This step is only for cameras in trigger mode (the option `--camera-mode trigger`). In stream mode the cameras give no shutter signal, and the app sets `camera_sync` to `delay`: the flashes come a fixed time after the camera trigger. Then continue with step 10.5.

The firmware gives the flashes of a shot only when the signals of the two cameras show an open shutter. No person measured the level of this signal. If the setting `shutter_open_level` does not agree with the cameras, there is no flash. The sources are [hardware design, section 11](../hardware/docs/hardware-design.md#11-items-that-are-open) ("Find which level of the camera strobe signal shows an open shutter") and the last paragraph of [bench test of protocol version 4](../software/firmware/README.md#bench-test-of-protocol-version-4-060-and-061). They do not give each action. The use of the manual trigger is a selection of this page.

1. Push Esc and disconnect the USB-C power supply. Wait 30 seconds and measure TP1 ([safety, section 3](safety.md#3-electrical-energy)). Put the cover on the emitters.
2. Connect the logic analyser to the trigger (TP12) and the strobe signal (TP13) of camera A. For camera B, use TP22 and TP14. Read the CAUTION of [instruments](../hardware/docs/hardware-design.md#61-instruments) first.
3. Connect the USB-C power supply, start the app with the option `--camera-mode trigger` and start a session. If the app has tee zones of an earlier session, switch the tee watcher off on the page `Settings` (section "Tee watcher"), then push "Apply". If it is on, the ball gate is closed without a ball, and the controller refuses the manual trigger. Go away from the unit. Push R, then push Ctrl+T (manual trigger, [keys](../software/host/README.md#keys)). No ball is necessary.
4. Find the level of the strobe signal while the shutter is open. The default of `shutter_open_level` is 0 (low). If the level is high, set it to 1 on the page `Settings`, section "Flashes", below "More settings" ("Level of the shutter signal"), then push "Apply" ([settings](../software/firmware/README.md#settings)). Then do item 3 again.
5. Push Esc. If you switched the tee watcher off in item 3, switch it on again. Disconnect the USB-C power supply. Wait 30 seconds and measure TP1. Remove the logic analyser and the cover. Connect the USB-C power supply again. Start the app without the option.

**Result:** the strobe signal changes after the trigger. The check `flashes_in_exposure` of the record is satisfactory ([checks](../software/docs/capture-app-design.md#13-checks-first-set)).\
**Status:** **not measured**.

### 10.5 Set the tee zones

A new session starts with the tee zones of the last session if the rotation and the image size of the cameras are the same. Thus do this step in the first session. In each later session, the page `Setup` shows "done, check it" for the step "Tee zones": check the circle in the pictures, because the unit or the tee can be at another place, then push "The zones are correct".

**CAUTION: THE STROBE FLASHES WHILE YOU ARE AT THE UNIT. KEEP 100 MM OR MORE BETWEEN THE EMITTERS AND THE EYES. KEEP CHILDREN AND ANIMALS AWAY** ([safety, section 2.3](safety.md)).

Put a ball on the tee. Push "Set the zones..." on the page `Setup` (key Ctrl+2). Push "Stop the strobe, prepare the light", then push R: the watch flashes give the light, and no trigger starts a shot. Set a tee zone on the picture of each camera and push "Save tee zones" ([capture app README, "Settings and tee zones"](../software/host/README.md#settings-and-tee-zones)). Go back to the page `Setup`: the light ends.

**Result:** each image shows a solid circle and the ball that the detector found. The tee watcher is on.\
**Status:** **not measured**.

### 10.6 Do the session calibration

Do the [sequence for the user](../software/docs/calibration-fixture-spec.md#17-sequence-for-the-user) with the calibration fixture in the position of the tee. Select "Session calibration..." in the menu "Tools": the page "Session calibration" of the page `Setup` shows. Before you put the fixture on the mat, push "Lock ball gate (fixture on mat)" ([section 14.6](../software/docs/calibration-fixture-spec.md#146-is-a-fixture-in-the-image)). Move, point or remove the fixture only when the strobe is not armed.

The session calibration operates only with the cameras in stream mode (the default) and with firmware 0.8.0 or later. If the app runs with `--camera-mode trigger`, close it and start it without this option.

Go to the computer and push "Start the calibration: this arms the strobe". **This button arms the strobe, and the flashes start immediately or some seconds after the click.** You do not push R. When the light is on, the pictures start by themselves: the controller gives 8 calibration frames with calibration flashes (approximately 2 s). The app uses the brightest picture of each camera for each of them. Each camera needs 4 good pictures or more; a message tells the numbers when there are fewer than 8.

After the pictures the app stops the strobe and shows the result. Make sure that the top bar tells "NOT ARMED"; else push Esc. Remove the fixture and put the tee back. The ball gate stays closed until the calibration state ends. Push "Leave calibration state..." on the page and answer the question. **Remove the fixture before you do this:** else the app takes a ball of the fixture for a golf ball, and with an armed strobe a trigger starts a shot. The state ends by itself only if the app saw the fixture in the watch flashes of an arm with R before you removed it.

**Result:** the status is `ok` or `warning`, and the distance is between 0.50 m and 0.78 m. After you leave the calibration state, the mark of the calibration in the top bar does not show "Calibrating (gate locked)" any more.\
**Status:** the records of the app of 29 December 2026 have a session calibration (issue #533). The issue does not give its numbers. The automatic end of the calibration state: **not measured**.

### 10.7 Hit the ball

The radar of firmware 0.11.0 and later finds the club. But with the default settings of firmware 0.14.0 and older versions, the flashes of a shot that the radar starts come before the impact (issue #546). Firmware 0.15.0 predicts the impact by default, but it has no test on hardware (issue #625). Thus the microphone must start the first shots, and the images show the ball only.

1. Set `radar_enable` to 0 on the page `Settings`, section "Trigger" ("Start a shot with the radar"), then push "Apply". With the default value 1, a radar signal can also start a shot. The firmware does not keep its settings after a restart ([settings](../software/firmware/README.md#settings)). Examine the value again after each restart of the controller.
2. For the first shot, put the ball on the tee before you arm. Then your hands and your head are not near the emitters during the watch flashes ([safety, section 2.3](safety.md#23-watch-flashes)).
3. Go away from the unit and push R. The lamp IR ON blinks: this is normal. A continuous light is a fault.
4. Wait until the app shows "TEE READY" ([capture app design, section 18.2](../software/docs/capture-app-design.md#182-all-cameras-together)). Before this, the firmware ignores the impact.
5. Hit the ball. If the impact gives no shot, do step 10.8.

**Result:** the box "Capture checks" shows PASS, each camera shows an image of the ball after the impact, and the large tiles show the shot data. OpenGolfSim plays the shot.\
**Status:** done in part on 29 December 2026: the app recorded 22 real shots that the radar started (issue #546). The analysis gave no ball speed (issue #562). A real shot in OpenGolfSim: **not measured**.

### 10.8 Adjust the trigger

**WARNING: J9 AND RV1 ARE ON THE FRONT OF THE BOARD, NEAR THE EMITTERS. DO NOT TOUCH THEM WHILE THE USB-C POWER SUPPLY IS CONNECTED.**

Do this step if an impact gives no shot, or if a different sound starts a shot. Keep `radar_enable` at 0.

1. Push Esc. Disconnect the USB-C power supply. Wait 30 seconds and measure TP1 ([safety, section 3](safety.md#3-electrical-energy)).
2. Change the gain (J9) or the threshold (RV1). [Specifications, section 3.5](../hardware/docs/specifications.md#35-impact-trigger) gives the range of each gain. Start with no shunt on J9 ([README of revision N, "Onboard microphone"](../hardware/timing-strobe-board/archive/rev-N/README-rev-N.md#onboard-microphone)).
3. Connect the USB-C power supply. Hit a ball as in step 10.7.
4. Do items 1 to 3 again until each impact gives one trigger ([critical path, section 7](critical-path.md#7-stage-3-reliable-images-of-the-ball-and-the-club), step 2).

The repository gives no procedure and no start position for RV1. It does not tell if the adjustment needs power.

**Result:** each impact gives one shot, and the usual sounds of the room give none.\
**Status:** **not measured**. On the first board, with RV1 at its most sensitive end and no shunt on J9, 5 claps gave 8 microphone events (26 December 2026, issue #37).

### 10.9 Read the result with care

The live analysis uses your camera calibration and the newest session calibration before the shot. Without a camera calibration that applies, it uses the lens of the unit of the owner and one camera: the values are "estimated". Without one of the two calibrations there is no horizontal launch angle, and OpenGolfSim gets 0 ([live analysis](../software/host/README.md#live-analysis-issue-90)). To do the analysis again, end the session and do the command `uv run flopshot-analyse <session folder>` ([analysis of a recorded session](../software/host/README.md#analysis-of-a-recorded-session-flopshot-analyse)).

**Result:** the shot browser shows the new result of each record.\
**Status:** examined on synthetic images. The real shots of 29 December 2026 gave no ball speed (issue #562).

### 10.10 Stop

Push Esc. End the session and wait until the window closes. Disconnect the USB-C power supply. Install the shunt on J10 pins 1-2 (SAFE) before you work on the unit.

**Result:** the arm state was "NOT ARMED" before the window closed, and the lamp IR ON is dark.\
**Status:** **not measured**.

## 11. If a step fails

[Troubleshooting](troubleshooting.md) gives the symptoms, the causes and the actions for each section of this page.

- If the lamp IR ON gives a continuous light, disconnect the USB-C power supply immediately and keep your eyes away from the emitters.
- Do not go to the next step when a result is not correct. The electrical checks of sections 5 and 6 prevent damage and injury.
- If you do a step that is **not measured**, write down your result with the date. Then the project can use it as evidence.
