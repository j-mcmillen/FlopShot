# FlopShot troubleshooting

**WARNING: DO THE ACTION OF THIS ROW FIRST. DO NOT EXAMINE THE CAUSE BEFORE YOU DISCONNECT THE POWER SUPPLY.**

| Symptom | Cause | Action |
| --- | --- | --- |
| The red lamp "IR ON" on the board is on continuously | A failure possibly keeps the emitters on. You cannot see this radiation. | Disconnect the power supply of the board (USB-C or laboratory) immediately. Keep your eyes away from the emitters. Then read [the safety document, section 2.1](safety.md#21-failure-condition-the-emitters-stay-on). |

A dark lamp is not proof that the emitters are off. One short light for each flash is normal. A lamp that blinks while the app waits for a ball is normal ([safety, section 2.3](safety.md#23-watch-flashes)).
During the polarity check of the emitters, a continuous light of this lamp is normal ([hardware design, section 9.2](../hardware/docs/hardware-design.md#92-polarity-check-of-the-emitters)).
Keep a distance of 100 mm or more between the emitters and the eyes of persons and animals ([safety, section 2](safety.md#2-infrared-radiation)).

## About this document

This document gives symptoms, their causes and the actions for a builder.
It applies to revision N of the timing and strobe board (the board) and to enclosure version 1, at 29 December 2026.
For revision O, read [the assembly guide for revision O](../hardware/docs/assembly-guide-rev-O.md).
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.
[The glossary](glossary.md) gives the technical names.

- The sections have the names of the steps of [getting started](getting-started.md).
- A text in `code format` is the text that the program or the firmware shows. `<...>` is a value that changes. `...` shows that the text continues.
- A board of revision N operates since 26 December 2026 (issue #37), but only some rows occurred on it. Most rows come from the design and from the code. The first sentence of each section tells which rows a person saw on hardware. All the other rows are **not measured**.
- [What works today](what-works-today.md) gives the status of each function.

## Buy the parts

A person saw the row of the M2 screws (11 December 2026) and the row of the camera model (11 December 2026) on hardware. All the other rows are **not measured**.

| Symptom | Cause | Action |
| --- | --- | --- |
| The assembler has no stock of a part of the board | The stock of some parts is small, for example of U1 | Do not accept an order without a part. Order the part first and wait: [hardware design, section 8.2](../hardware/docs/hardware-design.md#82-stock). |
| A part has an incorrect rotation or position in the placement preview | The placement data does not agree with the part of the assembler | Do not pay. Do the check of [hardware design, section 8.3](../hardware/docs/hardware-design.md#83-placement-preview). |
| An M3 screw does not go through the holes of the camera | The holes are for M2 screws. The 3D model of the manufacturer is not correct for this camera. | Use M2 screws and M2 inserts: [enclosure README, "Hardware"](../hardware/enclosure/README.md#hardware). |
| Your camera has a USB VID:PID that is not in the table of the camera models | The seller can supply a different camera model. The cameras of the owner are 0C45:636D, not 32E4:9281. | Read [capture app README, "Camera models"](../software/host/README.md#camera-models). The software does not guess the mode of an unknown model. |

## Print the parts

A person saw the row of the small black cells (12 December 2026) and the row of the clip of revision 1 (20 December 2026) on real prints. All the other rows are **not measured**.

| Symptom | Cause | Action |
| --- | --- | --- |
| An insert is loose or does not go into its hole | The diameter of the hole does not agree with the insert | Print the test coupon first. Change the diameter: [enclosure README, "Hardware"](../hardware/enclosure/README.md#hardware). |
| The camera bar does not fit on the print bed | The bar is 300 mm long | Put it on the diagonal, with no brim: [enclosure README, "Print"](../hardware/enclosure/README.md#print). |
| The filter cap is loose, or it does not go on the lens | The bore does not agree with the lens | Print the cap with the smaller or the larger bore: [filter cap README, "Files"](../hardware/filter-cap/README.md#files). |
| The image has darker corners with the filter cap | The opening is too small for the lens | A filter disc with a larger diameter is necessary: [filter cap README, "Checks"](../hardware/filter-cap/README.md#checks). |
| Small black cells of the calibration target come off the print bed | The cells of the first layer do not attach well | Print the top variant: [calibration target README, "Two variants"](../hardware/calibration-target/README.md#two-variants). No person printed this variant. |
| The black squares of the calibration target are bright in the camera image | Some black filaments are bright at 850 nm | Use a different black filament: [calibration target README, "Checks after the print"](../hardware/calibration-target/README.md#checks-after-the-print). |
| The body of the calibration fixture is bright in the camera image | The filament reflects light at 850 nm | Use a different filament or a matte black paint: [calibration fixture README, "Material"](../hardware/calibration-fixture/README.md#material). |
| The tool for the fixture definition stops, or gives a warning for the RMS | One measured value is probably wrong, or the values are in millimetres | Measure again. Use metres: [calibration fixture README, "Measurement procedure"](../hardware/calibration-fixture/README.md#measurement-procedure). |
| The clip of the ball marking jig goes on but does not come off | This is the clip of revision 1. Its pocket is too tight. | Print the clip of revision 2. The halves do not change: [ball marking jig README, "Status"](../hardware/ball-marking-jig/README.md#status). |
| The ball is too tight or loose in the jig, or the clip is too tight or loose | The print is different from the model | Change the value in the script: [ball marking jig README, "Checks on the first print"](../hardware/ball-marking-jig/README.md#checks-on-the-first-print). |

## Solder and assemble

A person saw the row of the 5V pin on the first board (26 December 2026, issue #37). All the other rows are **not measured**.

**WARNING: KEEP THE SHUNT ON J10 PINS 1-2 (SAFE) WHEN YOU DO WORK ON THE BOARD. THE SHUNT DOES NOT STOP THE EMITTERS IF THE CAUSE IS IN THE SWITCH OR THE GATE DRIVER.**

| Symptom | Cause | Action |
| --- | --- | --- |
| Before power: the resistance between TP1 and ground stays below 100 ohm | A fault in the circuit of the bank | Do not apply power. Do the checks of [hardware design, section 9.1](../hardware/docs/hardware-design.md#91-resistance-checks). |
| Before power: the left pad of R34 has less than 1 kilohm to ground, or a connection to the 12 V supply | A fault that can keep the emitters on | Do not apply power: [hardware design, section 9.1](../hardware/docs/hardware-design.md#91-resistance-checks). |
| Polarity check: one emitter is bright and eleven are dark, or the power supply shows approximately 0 V | One or more emitters are in the incorrect direction | Do not connect the USB-C power supply. Compare with the table of [hardware design, section 9.2](../hardware/docs/hardware-design.md#92-polarity-check-of-the-emitters). |
| Polarity check: one emitter is darker than the others | Possible damage from the reflow heat | Write the result in your notes: [hardware design, section 9.2](../hardware/docs/hardware-design.md#92-polarity-check-of-the-emitters). No person can replace an emitter on this board. |
| Polarity check: 5.0 V, but the lamp D8 (IR ON) is dark | D8 or R39 has a fault, or D8 is in the incorrect direction | Do not use this lamp as a safety aid: [hardware design, section 9.2](../hardware/docs/hardware-design.md#92-polarity-check-of-the-emitters). |
| First power: the laboratory power supply stays at the current limit | A fault, for example a capacitor or a diode in the incorrect direction | Stop and find the fault: [hardware design, section 10.1](../hardware/docs/hardware-design.md#101-first-power-from-a-laboratory-power-supply). |
| First power: the lamp D8 gives a very dim light that you see only in the dark | The leakage current of Q1. This is not a fault. | Write it in your notes. If you can see the light in room light, remove the power: [hardware design, section 10.1](../hardware/docs/hardware-design.md#101-first-power-from-a-laboratory-power-supply). |
| USB-C power supply: the +15V supply is more than 16 V | A fault at R7 | Disconnect the power supply immediately. Examine R7: [hardware design, section 10.2](../hardware/docs/hardware-design.md#102-first-connection-of-the-usb-c-power-supply). |
| USB-C power supply: TP1 (bank voltage) shows approximately 6 V | The emitters are on | Disconnect the power supply immediately: [hardware design, section 10.2](../hardware/docs/hardware-design.md#102-first-connection-of-the-usb-c-power-supply). |
| TP18 (radar supply) is not between 4.8 V and 5.2 V | The repository does not give the cause | Do not install the side radar: [hardware design, section 10.1](../hardware/docs/hardware-design.md#101-first-power-from-a-laboratory-power-supply). The repository does not give an action to correct it. |
| The 5V pin of the controller board has less than 4.5 V, or the microphone gives no events | The solder link IN-OUT on the controller board is open. The microphone trigger then has no supply. | Disconnect all power, then close the solder link. Read [hardware design, section 10.3](../hardware/docs/hardware-design.md#103-controller-board-and-flash-limiter). |
| TP11 (ARM) stays at 0 V, but TP27 shows ARM | The SAFE shunt is on J10 pins 1-2 | This is correct. For normal operation, disconnect the power supply first. Then put the shunt on pins 2-3: [hardware design, section 5](../hardware/docs/hardware-design.md#5-headers-and-links). |
| First flashes: the bank voltage does not change after a flash | There was no flash | Read [hardware design, section 10.4](../hardware/docs/hardware-design.md#104-first-flashes). Disconnect the power supply before you touch J10. Then make sure that the shunt is on J10 pins 2-3. |
| First flashes: the bank voltage changes by more than 0.55 V at 15 V | Too much current, or a flash that is too long | Stop and find the cause: [hardware design, section 10.4](../hardware/docs/hardware-design.md#104-first-flashes). |

## Write the firmware

A person saw two rows on 12 December 2026 with the controller board alone: the row of the device that sends text and the row of the flash size ([capture app README, "Recovery"](../software/host/README.md#recovery), [firmware README, "First run on hardware"](../software/firmware/README.md#first-run-on-hardware)). A person saw the row of the controller that sends nothing on 26 December 2026 (issue #37). All the other rows are **not measured**.

**NOTICE: If the controller board is on the board, install the SAFE shunt (J10 pins 1-2) for each firmware update. [The firmware README](../software/firmware/README.md#load-the-firmware-from-the-capture-app) gives the reason.**

| Symptom | Cause | Action |
| --- | --- | --- |
| `Cannot open the port <port>: ...` | Another program uses the port, or the port name is wrong | Close the capture app, the serial terminal and the esptool-js page. Examine the port name: [capture app README, "Link check"](../software/host/README.md#link-check-controller-board-on-the-desk). |
| `No answer from <port>...` and the update is refused | You possibly selected the UART socket of the controller board | Use the USB socket of the ESP32-S3: [hardware interface, section 7](../software/docs/hardware-interface.md#7-items-that-are-open). |
| `The device on <port> sends text, but no hello record.` | An old firmware (0.1.0 or 0.2.0) or an unknown program | Do the BOOT and RESET steps, then do the command again: [capture app README, "Recovery"](../software/host/README.md#recovery). This operated on 12 December 2026. |
| The controller sends nothing after a new connection, and no program operates | The controller board started in the ROM download mode. The cause is not known. This occurred three times on 26 December 2026 (issue #37). | Push the RESET button, or disconnect the USB cable and connect it again. |
| `The chip does not answer.` | The chip is not in the ROM download mode | Do the BOOT and RESET steps, then do the command again: [capture app README, "Recovery"](../software/host/README.md#recovery). |
| `The strobe is <state>. The update starts only while the strobe is disarmed.` or `The sequencer is <state>: a session runs.` | A session runs | End the session. Then do the update again: [capture app README, "Firmware update"](../software/host/README.md#firmware-update-flopshot-firmware-update). |
| `This is an application image only (for the address 0x10000).` | You selected `flopshot.bin`, not the merged file | Use the merged file: [firmware README, "Builds from CI"](../software/firmware/README.md#builds-from-ci). |
| `The SHA-256 of the file does not agree with <file>.` | The file is damaged, or it is from a different build | Get the file again. Do not load it: [firmware README, "Builds from CI"](../software/firmware/README.md#builds-from-ci). |
| `The version of the application is '<version>'.` and the file is refused | The file is from an old build with the git hash as its version | Get a newer build, or use the esptool-js page: [firmware README, "Load the firmware from the capture app"](../software/firmware/README.md#load-the-firmware-from-the-capture-app). |
| `The port is busy or it does not exist.` | Another program uses the port, or the port name is wrong | Close the other program and examine the port name: [capture app README, "Link check"](../software/host/README.md#link-check-controller-board-on-the-desk). |
| `The program esptool is not installed.` | The packages of the capture app are not installed | Do the command `uv sync`: [capture app README, "Install (Windows)"](../software/host/README.md#install-windows). |
| The write failed, or the controller sends no `hello` record after the update | The flash memory possibly holds only a part of the file | Do the command again. If it does not operate, do the BOOT and RESET steps first: [capture app README, "Recovery"](../software/host/README.md#recovery). |
| `The file was written and verified, but the controller did not answer in <n> s after the reset.` (exit code 4) | The version is not confirmed | Push the RESET button. If the controller does not answer, do the update again: [capture app README, "Recovery"](../software/host/README.md#recovery). |
| The start messages show `Detected size(16384k) larger than the size in the binary image header(4096k)` | The image header has a flash size of 4 MB (seen with version 0.1.0) | The repository does not give an action. |
| `FAIL: No edges arrived. The jumper from GPIO8 to GPIO12 is probably missing.` (command `selftest`) | The jumper wire is missing | Do the steps of [firmware README, "Self test"](../software/firmware/README.md#self-test). |
| Controller board alone: the firmware refuses an arm, or it reports a fault of the bank voltage | GPIO10 has no connection. The measured value has no meaning. | Connect GPIO10 to a GND pin and restart the controller. Then use `arm bench`. The firmware reads an empty bank, thus a normal arm is not possible without the board: [firmware README, "Tests on a controller board without the timing and strobe board"](../software/firmware/README.md#tests-on-a-controller-board-without-the-timing-and-strobe-board). |

## Install the capture app

A person saw these rows on hardware on 11 and 12 December 2026 with the 0C45:636D cameras: the camera without frames, the backend MSMF, the camera that is not in the list, the two cameras on one USB host controller, and the image that is upside down ([capture app README, "Camera models"](../software/host/README.md#camera-models); issue #26). On 29 December 2026 a person saw the row of the lost link in the capture app (issue #545). On 27 December 2026 a person saw the row of the camera that disconnects (issue #37). All the other rows are **not measured**.

| Symptom | Cause | Action |
| --- | --- | --- |
| `cannot open <port>: ...`, or the top bar shows that the controller is not connected | Another program uses the port, or the port name is wrong | Close the other programs. Do the [link check](../software/host/README.md#link-check-controller-board-on-the-desk). |
| `no hello record from the controller` (link check) | The controller does not answer. After a test with other DTR and RTS states, the chip can be in the ROM download mode. | Disconnect the USB cable and connect it again: [capture app README, "Link check"](../software/host/README.md#link-check-controller-board-on-the-desk). |
| `The controller has protocol version <n> (firmware <version>). This app needs protocol version <n> or later.` | The controller firmware is too old | Load the firmware again: [firmware README, "Load the firmware from the capture app"](../software/firmware/README.md#load-the-firmware-from-the-capture-app). |
| `The controller is disconnected. The app tries to connect again each 2 s.` | The link is lost. If the strobe was armed, it stays armed until the end of its arm time. | Keep away from the emitters. The app connects again, or push "Connect". Read [capture app design, section 12](../software/docs/capture-app-design.md#12-errors). |
| `The controller restarted. The strobe is not armed.` | The controller had a reset. It has its default settings until the app sends the session settings. | Push R again: [capture app design, section 7.2](../software/docs/capture-app-design.md#72-lost-records-and-controller-restart). |
| `No camera found. Connect the cameras and try again.` (camera probe) | Windows does not see the camera | Disconnect the camera and connect it again: [capture app README, "The camera settings after the probe"](../software/host/README.md#the-camera-settings-after-the-probe). |
| `Camera <A or B> did not open: the camera is not connected (no device agrees with the setting)` | The camera is not connected, or `--camera-a` or `--camera-b` has a wrong value. The identity of a camera with no serial number changes with its USB port. | Get the identity with `flopshot-camera-probe --list`: [capture app README, "Run it with the controller board"](../software/host/README.md#run-it-with-the-controller-board). |
| `The camera ... is not a known camera model` | The model is not in the table. The software does not guess its mode. | Do the camera probe. Then use the option `--camera-stream-focus`: [capture app README, "Camera models"](../software/host/README.md#camera-models). |
| `The setting --camera-stream-focus <value> differs from the table of the camera models` | The option is for an unknown model only | Remove the option: [capture app README, "Camera models"](../software/host/README.md#camera-models). |
| `Camera <A or B> is disconnected: no frame for <n> s in stream mode.`, or each image is black | The camera is in its trigger mode: the flag of the control "Focus" is wrong for this model | Disconnect the camera and connect it again, or set the flag: [capture app README, "The camera settings after the probe"](../software/host/README.md#the-camera-settings-after-the-probe). |
| One camera gives no frames when the two cameras operate at the same time | The two cameras are on one USB host controller. The bandwidth is not sufficient. | Connect the cameras to two different USB host controllers: [camera calibration, section 5.2](../software/docs/calibration.md#52-camera-mode-of-the-capture-command). |
| One camera disconnects again and again | The controller board is in the USB port adjacent to the camera. The cause is not known. | Connect the controller board to a different port (issue #37). |
| The camera gives no frames with the backend MSMF (error -1072873821) | The 0C45:636D cameras do not operate with Media Foundation | Use DirectShow, the default: [capture app README, "Camera models"](../software/host/README.md#camera-models). |
| `Camera <A or B> streams in trigger mode: <n> frames in one second.` | The camera did not take the trigger mode | Read [capture app README, "Camera models"](../software/host/README.md#camera-models). The repository does not give an action. |
| The image is upside down | The camera is installed upside down | On the page `Setup`, push "Adjust..." of the step "Camera pictures" and set the rotation to 180 degrees. Then set the tee zones again and do the camera calibration again: [capture app README, "Settings and tee zones"](../software/host/README.md#settings-and-tee-zones). |
| Camera A and camera B changed places | The app selected the cameras by their order | Give the identity of each camera with `--camera-a` and `--camera-b`: [capture app README, "Options"](../software/host/README.md#options). |
| `the session <name> is in use by another FlopShot app ...`, `The session is in use by another FlopShot app. ...`, or with `flopshot-record`: `The session folder is in use by another FlopShot program. ...` | Another FlopShot program has the session open | Close that program. Then try again: [capture app README, "Data folder"](../software/host/README.md#data-folder). |
| Windows refuses the rename of a record folder | A program such as OneDrive synchronises the data folder | Move the data root: [capture app README, "Data folder"](../software/host/README.md#data-folder). |
| The app stops its log output, or its work is late | You selected text in the console window (QuickEdit mode) | Push Enter or Esc. Disable the QuickEdit mode: [capture app README, "The console window (Windows)"](../software/host/README.md#the-console-window-windows). |

## Calibrate the cameras

On 29 December 2026 the owner did the camera calibration of the app two times, and the app refused the two results because of the errors of the pictures (issue #541). On 28 December 2026 a session calibration with the printed fixture failed with `ball_missing` (issue #527). The search for the balls was then corrected. All the other rows are **not measured**. One more value is from hardware: an earlier script gave a baseline of 245.4 mm for camera bar revision 2 (12 December 2026, [enclosure README](../hardware/enclosure/README.md#measured-arrangement)).

**WARNING: THE STROBE IS ARMED DURING THE CAMERA CALIBRATION. HOLD THE CALIBRATION TARGET 0.3 M OR MORE FROM THE UNIT, AND KEEP 100 MM OR MORE BETWEEN THE EMITTERS AND THE EYES ([CAMERA CALIBRATION, SECTION 11](../software/docs/calibration.md#11-light-and-safety)).**

### Camera calibration

| Symptom | Cause | Action |
| --- | --- | --- |
| `camera <A or B> gave no frames for <n> s. Probable causes:` | Another program uses the camera, the two cameras are on one USB host controller, or the camera is not connected | Read [camera calibration, section 5.2](../software/docs/calibration.md#52-camera-mode-of-the-capture-command). |
| The image is almost black with the 850 nm filters | The filters stop the room light | Take the pictures with the strobe on the page "Camera calibration" of the app: [camera calibration, section 5.5](../software/docs/calibration.md#55-the-pictures-with-the-strobe-in-the-app). |
| `NOT USED: no camera found the board.` for each pose | The file of the board is wrong, or the calibration target is not in the view | Select the file `board.json` of your calibration target. Look at the two pictures in the window. |
| `too bright (too near): hold the board farther away, or tilt it` | The strobe is too bright on the white squares | Hold the calibration target farther away, or tilt it. The setting `cal_flash_count` has no effect here: the app uses its own number of flashes. |
| `NOT USED: no burst with a picture of the two cameras` | The computer lost camera frames, or a camera did not see the flashes. The text of the camera tells which one | Continue: the app uses the next poses. If it occurs frequently, close other programs. Look at the lenses. |
| `The app took 3 pictures out because of a large error, and one more picture has a large error.` | The board moved or bent in some pictures | More pictures do not repair this. Push "End without a result", then start again. Hold the calibration target still and do not bend it. |
| The camera calibration is refused because of the distance between the cameras | The size of the squares or the field "Camera spacing (mm)" is wrong | Measure the calibration target and give the sizes on the page "Camera calibration". If the sizes are correct, give the camera spacing of your unit (350 mm for enclosure version 2), or push the button "Use ... mm" of the result. Then push "Calculate now". New pictures are not necessary. |
| `Camera calibration paused: ...` | The strobe is not armed any more, or some flash sequences gave no picture | Look at the arm state in the top bar before you go to the unit. Read the reason and correct it. Then push "Continue with these pictures: this arms the strobe". This button arms the strobe, thus R is not necessary. Some reasons still tell to push R or Ready: these texts are also for the other functions of the app. |
| `the board is not in the picture` | The calibration target is not in the view, or the image is too dark | Move the calibration target. Examine the light: [camera calibration, section 4](../software/docs/calibration.md#4-the-pictures). |
| `markers of the board are found, but no corner: ...` | The image is mirrored, the numbers of the calibration target are wrong, or only a small part is in the view | Give the file `board.json` of your calibration target with the option `--board`: [calibration target README, "Pattern"](../hardware/calibration-target/README.md#pattern). |
| `the picture is not sharp: ...` | The calibration target moved, or it is out of focus | Hold it still: [camera calibration, section 4.2](../software/docs/calibration.md#42-holding-the-board). |
| `a part of the board is too bright (saturated): ...` | The surface reflects the lamp | Turn the calibration target or the lamp: [camera calibration, section 11](../software/docs/calibration.md#11-light-and-safety). |
| `REFUSED: ... [few_pictures, camera <A or B>]`, `[no_tilt, camera <A or B>]`, or a reason for the coverage | The pictures are not sufficient | Make more pictures, with tilt, in all parts of the image: [camera calibration, section 4.1](../software/docs/calibration.md#41-how-many-and-which). |
| `REFUSED: ... [baseline]`, or a warning with this code | The square size or the expected camera spacing is wrong. The limits are 1 % (warning) and 2 % (refused) from the field "Camera spacing (mm)" of the page, or `--baseline-mm` of the command (250 mm by default). The measured 245.4 mm of camera bar revision 2 is 1.8 % less than 250 mm. | Measure the squares and give the measured size. If it is correct, give the camera spacing of the unit: [camera calibration, section 6.3](../software/docs/calibration.md#63-the-scale-and-a-wrong-square-size). |
| `REFUSED: ... [epipolar]` | The calibration target moved between the pictures of a pair | Hold it still for each picture: [camera calibration, section 5.3](../software/docs/calibration.md#53-pairs-from-free-running-cameras-capture-command). |
| `camera <A or B>: the picture <name> has an error of <n> px, the median is <n> px: remove this picture` | The calibration target moved or bent, or the detection is wrong | Calculate again without the picture (`--exclude`): [camera calibration, section 6.1](../software/docs/calibration.md#61-limits). |
| A warning or a refusal for the bend of the calibration target | The calibration target is not flat | Attach it to a flat, stiff plate: [camera calibration, section 6.4](../software/docs/calibration.md#64-the-bend-of-the-board). |
| `--optics final needs --filters-installed and --focus-locked` | A final calibration needs the filters and the locked focus | Install the filters and lock the focus. Then give the two options: [camera calibration, section 10](../software/docs/calibration.md#10-the-command). |
| The app shows `No camera calibration stored. Do the step Camera calibration on the page Setup.` after a good calibration | The command did not store the result, or it used the default data root | Use `--store`, and `--store-root` for a different data root: [camera calibration, section 10.1](../software/docs/calibration.md#101-the-calibration-store-of-the-app). |
| The badge shows `Cam cal problem` | The rotation of a camera is not the rotation of the calibration, or the app cannot read the active camera calibration | Read the tooltip of the badge: it gives the cause. Set the correct rotation, make a different calibration active, or calibrate again: [camera calibration, section 10.1](../software/docs/calibration.md#101-the-calibration-store-of-the-app). |

### Session calibration

| Symptom | Cause | Action |
| --- | --- | --- |
| `No camera calibration exists. Do camera calibration first.` | The session calibration needs a camera calibration | Do the camera calibration: [camera calibration, section 10](../software/docs/calibration.md#10-the-command). |
| `Session calibration not started: the session calibration needs the two cameras in the stream mode ...` | The app was started with `--camera-mode trigger` | Start the app without this option: [capture app README, "Options"](../software/host/README.md#options). |
| `Session calibration not started: the session calibration needs the controller firmware 0.8.0 or later ...` | The firmware is too old for the calibration flashes | Write the newer firmware to the controller: [firmware README](../software/firmware/README.md). |
| `Session calibration ... not done: ... No more calibration frames are permitted in this 60 s (16 in each 60 s).` | The firmware permits 2 session calibrations in each 60 s | Wait 60 s. Then start the calibration again. |
| `Good pictures: <n> of 8 of camera A, <n> of 8 of camera B. ... Each camera needs 4 or more.` | The pictures have no clear light of the calibration flashes: a cover on a lens, the exposure or the gain, or no strobe light | Look at the lenses, the camera settings and the strobe. Then do the session calibration again: [fixture specification, section 14.6](../software/docs/calibration-fixture-spec.md#146-is-a-fixture-in-the-image). |
| `Session calibration fails: no_fixture_definition.` | The app has no fixture definition | Select the file on the page "Session calibration" ("Select fixture file..."): [calibration fixture README, "Measurement procedure"](../hardware/calibration-fixture/README.md#measurement-procedure). |
| Reason `fixture_not_measured` (warning) | The fixture definition has only the design positions | Measure the fixture: [calibration fixture README, "Measurement procedure"](../hardware/calibration-fixture/README.md#measurement-procedure). |
| Reason `distance_out_of_range` | The fixture is not 0.50 m to 0.78 m from camera A | Move the unit or the fixture as the message tells. Best: 0.60 m to 0.70 m. The ball mark of enclosure version 2 (0.703 m) is correct. Then do the session calibration again: [fixture specification, section 14.3](../software/docs/calibration-fixture-spec.md#143-checks-and-limits). |
| Reason `scale_error_high` or `epipolar_error_high` | The camera calibration does not agree with the fixture | Do the camera calibration again: [fixture specification, section 14.3](../software/docs/calibration-fixture-spec.md#143-checks-and-limits). |
| Reason `scale_corrected` two times in sequence | The fixture possibly changed | Measure the fixture again: [calibration fixture README, "Measurement procedure"](../hardware/calibration-fixture/README.md#measurement-procedure). |
| Another reason, for example `ball_missing`, `saturated`, `fixture_direction` or `uncertainty_high` | One check of the fixture solver failed | The page "Session calibration" tells what each reason means and what to do. The limits: [fixture specification, section 14.3](../software/docs/calibration-fixture-spec.md#143-checks-and-limits). |
| The badge stays `Calibrating (gate locked)` | The app did not find that the fixture is off the mat. The watch flashes are possibly too dim to see the fixture, or the app did not see it before: then the state does not end by itself. After the start with the button of the page "Session calibration" this is the usual case, because the strobe goes off after the pictures | Remove the fixture with the strobe not armed. Then push "Leave calibration state..." on the page "Session calibration" and answer the question: [fixture specification, section 14.6](../software/docs/calibration-fixture-spec.md#146-is-a-fixture-in-the-image). |

## Connect OpenGolfSim

A person saw these rows with the real OpenGolfSim on 9 December 2026: the card with `Connecting...` and the error `Unable to parse payload` ([OpenGolfSim output, section 2](../software/docs/opengolfsim-output.md#live-tested-server-behavior-9-december-2026)). All the other rows are **not measured**.

| Symptom | Cause | Action |
| --- | --- | --- |
| `no answer from 127.0.0.1:3111 (is OpenGolfSim running?)` | OpenGolfSim does not operate, or the host or the port is wrong | Start OpenGolfSim. The app connects again without a command: [OpenGolfSim output, section 5](../software/docs/opengolfsim-output.md#5-transport-rules). |
| `No session: the app connects when a session starts.` | The output belongs to a session | Start a session: [capture app README, "OpenGolfSim in the app"](../software/host/README.md#opengolfsim-in-the-app). |
| The output is off after each start of the app | This is the design, for safety | Push Connect, or use the option `--opengolfsim`: [capture app README, "OpenGolfSim in the app"](../software/host/README.md#opengolfsim-in-the-app). |
| The card `LAUNCH MONITOR` of OpenGolfSim shows `Connecting...` | The connection was closed | Connect with the app. It keeps the connection open: [OpenGolfSim output, section 2](../software/docs/opengolfsim-output.md#live-tested-server-behavior-9-december-2026). |
| `Unable to parse payload` | The message is not correct, or two messages arrived together | Send one message for each write. The FlopShot output does this: [OpenGolfSim output, section 5](../software/docs/opengolfsim-output.md#5-transport-rules). |
| `OpenGolfSim record <n> not sent: ... no spin: select a club.` | The spin model needs a club | Select a club in the main window, or change "When a shot has no spin": [OpenGolfSim output, section 4.1](../software/docs/opengolfsim-output.md#41-rule-of-the-values-live-output). |
| `OpenGolfSim record <n> not sent: ... is out of the plausible range ...` | The analysis gave a value that is not possible | Examine the record in the shot browser: [OpenGolfSim output, section 4.1](../software/docs/opengolfsim-output.md#41-rule-of-the-values-live-output). |
| Each shot goes straight, with the note `direction not measured: sent as 0` | No camera calibration or no session calibration applies to the shot. Then the live analysis gives no horizontal launch angle | Do the camera calibration and the session calibration. The rule of the value: [OpenGolfSim output, section 4.1](../software/docs/opengolfsim-output.md#41-rule-of-the-values-live-output). |
| A shot curves to the incorrect side | The sign of the spin axis is not examined on OpenGolfSim | The repository does not give an action. [Vision frames, section 10.2](../software/docs/vision-frames.md#102-test-that-examines-the-signs) gives the test. |
| `flopshot-opengolfsim-send` sent a shot two times | Each run sends each selected shot again | Use the option `--records`: [OpenGolfSim output, section 8](../software/docs/opengolfsim-output.md#8-send-a-recorded-session-flopshot-opengolfsim-send). |

## First shot

Real shots were made with the board on 27 and 29 December 2026 (issues #37 and #546). The issues tell only these rows: the shot of the radar with no images of the ball in flight, no flash because of the shutter signals with `camera_sync` `strobe` (issue #527), and the fault "Watch flash not seen" (issue #527). All the other rows are **not measured**.

**WARNING: BEFORE YOU TOUCH J9, J10 OR RV1, OR WORK NEAR THE EMITTERS: PUSH ESC AND DISCONNECT THE USB-C POWER SUPPLY. THEN WAIT 30 SECONDS AND MEASURE THE VOLTAGE AT TP1 ([SAFETY, SECTION 3](safety.md#3-electrical-energy)).**

The repository gives no procedure for the adjustment of RV1. It does not tell if the adjustment needs power. Turn RV1 only when the USB-C power supply is disconnected. Then connect it and test again.

### Arm and faults

| Symptom | Cause | Action |
| --- | --- | --- |
| `DISCONNECT THE USB-C POWER SUPPLY (OR THE BENCH SUPPLY) NOW. KEEP AWAY FROM THE EMITTERS.` | The bank voltage stayed low for more than 1 s. A failure possibly keeps the emitters on. | Disconnect the USB-C power supply immediately. Restart the controller before you arm again: [firmware README, "Strobe rules in the firmware"](../software/firmware/README.md#strobe-rules-in-the-firmware). |
| `FAULT: The bank voltage is <n> V, above 15.8 V. The strobe is disarmed.` | The voltage of the power supply is too high, for example with an incorrect R7 | Disconnect the power supply and examine it: [safety, section 3](safety.md#3-electrical-energy). |
| `The bank voltage is below 13.0 V, so normal arm is not permitted.` | The emitters are possibly on: this decreases the bank voltage to approximately 6 V ([hardware interface, section 4.1](../software/docs/hardware-interface.md#41-bench-arm)). Other causes: the USB-C power supply is not connected, or it has no 15 V output. The causes come from the design: **not measured**. | First look at the lamp IR ON, not at the emitters. If it is on continuously, disconnect the USB-C power supply immediately. Do the same if TP1 shows approximately 6 V: [hardware design, section 10.2](../hardware/docs/hardware-design.md#102-first-connection-of-the-usb-c-power-supply). Then examine the power supply. The lamp D3 (15V OK) stays off if there is no 15 V: [specifications, section 3.2](../hardware/docs/specifications.md#32-power). |
| `A fault is latched, so restart the controller before you arm again.` | The firmware found a fault before | Find the cause of the fault first. Then restart the controller: [capture app README, "Fault"](../software/host/README.md#fault). |
| `Cannot arm: A fault occurred. Close the fault window first.` | The fault window is open | Do the steps of the fault text. Then close the window: [capture app README, "Fault"](../software/host/README.md#fault). |
| `The page Tee zones is open.` or `The page Camera pictures is open.` (also `Cannot arm: The page with the pictures is open.`) | The page has the cameras for its pictures, or its light ended. The app does not arm for a shot. | Leave the page, then push R. For more pictures, push "Ask for the light again", then R: [capture app README, "Settings and tee zones"](../software/host/README.md#settings-and-tee-zones). |
| `refused` with a reason (page `Focus of the lenses`) | The app did not arm the strobe for the focus step, and the step ended. Directly after Stop, or when another arm was on, this is usual. | Do what the text tells, then push "Start it again: this arms the strobe". |
| `No light in the pictures of camera <A or B>` (page `Focus of the lenses`) | The strobe flashes, but this camera does not see it: the exposure, the lens cap, or the lens | Examine the exposure on the page `Camera pictures`, and the lens. Keep 100 mm or more between the emitters and the eyes. |
| `Cannot arm: The free disk space is less than 2 GB.` | The disk is almost full | Make free space: [capture app README, "Data folder"](../software/host/README.md#data-folder). |
| `FAULT - STOP NOT CONFIRMED` | A fault. The controller did not confirm the disarm. The emitters can be on. | Disconnect the USB-C power supply immediately. Then read the fault window: [capture app README, "Fault"](../software/host/README.md#fault). |
| `MAYBE ARMED ...` or `STOP SENT - STILL ARMED ...` | The controller did not confirm the arm state or the stop | Keep away from the emitters until the time that the text shows. If the text shows no time, disconnect the USB-C power supply: [capture app README, "Main window"](../software/host/README.md#main-window). |
| The strobe is disarmed after some minutes | The arm time ended | Push R again: [capture app README, "Run the app"](../software/host/README.md#run-the-app). |
| The app shows ARMED, but there is no flash | The SAFE shunt is possibly on J10 pins 1-2. The firmware cannot see it. Or the tee watcher or its watch flashes are off: then the strobe flashes only for a shot. Or `camera_sync` is `strobe` and the cameras give no shutter signal. The causes come from the design: **not measured**. | Push Esc. Disconnect the USB-C power supply. Put the shunt on pins 2-3 only when you make flashes: [hardware design, section 5](../hardware/docs/hardware-design.md#5-headers-and-links). Switch the tee watcher and its watch flashes on, on the page `Settings` (Ctrl+3), then push "Apply". In stream mode the app sets `camera_sync` to `delay` itself: read it in the section "Flashes", below "More settings". |

### Tee watcher

| Symptom | Cause | Action |
| --- | --- | --- |
| `The app has no ball size for camera <A or B>` (page `Tee zones`) | You changed the zone of this camera, and the page did not measure a ball. The app then accepts a ball of each usual size. | Get a picture with a ball on the tee, wait 1 second, then push "Save tee zones": [capture app README, "Settings and tee zones"](../software/host/README.md#settings-and-tee-zones). |
| `Not saved. The app did not get an answer in the time limit.` (page `Tee zones`) | The app did not confirm the tee zones in 5 seconds | Push "Save tee zones" again. Your changes stay on the page. "Discard" shows the zones that the app reported last. |
| `The light ended. R now arms for a shot.` or `The pictures ended. R now arms for a shot.` | You started to leave the page, or another window of the app opened. The light or the pictures ended, and R arms for a hit again. | For more pictures, push the button for the light or for the lamp again. To hit, push R. |
| `TEE NOT WATCHED` | The tee watcher is off, or it has no tee zone | Set a tee zone for each camera on the page `Tee zones`: [capture app design, section 7.3](../software/docs/capture-app-design.md#73-tee-watcher-watch-frames-and-the-ball-gate). |
| `The controller firmware is older than 0.5.0` | The tee watcher needs protocol version 3 | Load a newer firmware: [firmware README, "Load the firmware from the capture app"](../software/firmware/README.md#load-the-firmware-from-the-capture-app). |
| `The tee watcher needs the cameras with a zone in one mode (all trigger or all stream).` | The two cameras have different modes | Use one mode for the two cameras: [capture app README, "Options"](../software/host/README.md#options). |
| `NO BALL` with a ball on the tee | The ball is not in the tee zone, or its image has an incorrect dimension | Set the tee zone again: [capture app design, section 18.1](../software/docs/capture-app-design.md#181-one-frame-of-one-camera). |
| `ONE BALL ONLY` | More than one ball is near the tee zone | Remove the other balls: [capture app design, section 18.2](../software/docs/capture-app-design.md#182-all-cameras-together). |
| `KEEP STILL` does not stop | The ball moves, or a hand is near the ball | Take your hand away from the ball: [capture app design, section 18.2](../software/docs/capture-app-design.md#182-all-cameras-together). |
| `TEE TOO DARK` | There is no light in the tee zone. Without watch flashes the cameras see nothing through the 850 nm filter. | Switch the watch flashes on, on the page `Settings`, section "Tee watcher", then push "Apply": [capture app README, "Settings and tee zones"](../software/host/README.md#settings-and-tee-zones). |
| `Camera <A or B> gives <size> images, but its tee zone is for <size>.` | The image size changed after you set the zone | Save the tee zones again: [capture app README, "Settings and tee zones"](../software/host/README.md#settings-and-tee-zones). |
| `Watch flash not seen` (error message; the app stopped the strobe) | The cameras do not see the strobe light in the watch frames (stream mode: in less than 20 % of the watch flashes in 2 s). The mat can also be too dark. The SAFE shunt is possibly on J10 pins 1-2: then there is no flash, and the firmware cannot see the shunt. | Examine the cameras and the zones. To examine J10, push Esc and disconnect the USB-C power supply first. For flashes, the shunt must be on pins 2-3: [hardware design, section 5](../hardware/docs/hardware-design.md#5-headers-and-links). Then connect the power supply and push R: [capture app design, section 9.2](../software/docs/capture-app-design.md#92-ball-gate-and-health-check-protocol-version-3). |
| `No watch frames (the start of the watch frames was lost)` (error message; the app stopped the strobe) | A record of the controller was lost on the USB link. The app cannot use the watch frames without it. The cameras, the zones and the strobe are possibly good. | Push R to arm again. If the message comes again and again, examine the USB cable and the USB port of the controller: [capture app design, section 9.2](../software/docs/capture-app-design.md#92-ball-gate-and-health-check-protocol-version-3). |
| `No watch frames` with another text in parentheses (error message; the app stopped the strobe) | The controller makes the watch frames, but a camera gives no frame. The tee watcher can also be too slow. | Examine the cameras, the zones and the strobe. Then push R: [capture app design, section 9.2](../software/docs/capture-app-design.md#92-ball-gate-and-health-check-protocol-version-3). |

### Shots

| Symptom | Cause | Action |
| --- | --- | --- |
| The controller does not see a shot | The trigger did not operate, or the ball gate was closed. Before firmware 0.11.0, the radar detection is a placeholder: it does not find a club. With firmware 0.11.0 to 0.14.0, the radar can start a shot, but with the default settings its flashes come before the impact: the images show the ball at rest (issue #546, [firmware README, "Known limits"](../software/firmware/README.md#known-limits)). | Push M: the app keeps the last 10 s of data ([capture app design, section 8.1](../software/docs/capture-app-design.md#81-missed-shot)). Push Esc and disconnect the USB-C power supply. Then adjust the gain (J9) and the threshold (RV1) of the microphone: [critical path, section 7](critical-path.md#7-stage-3-reliable-images-of-the-ball-and-the-club). |
| A shot record without a shot | A sound or a radar signal started the shot | Push F: [capture app README, "Keys"](../software/host/README.md#keys). Push Esc and disconnect the USB-C power supply. Then adjust J9 and RV1: [critical path, section 7](critical-path.md#7-stage-3-reliable-images-of-the-ball-and-the-club). |
| `Record <n>: the ball is still on the tee. The app marked it as a false trigger (Ctrl+Z removes the mark).` | A trigger occurred without a shot | If the record is a shot, push Ctrl+Z: [capture app design, section 7.3](../software/docs/capture-app-design.md#73-tee-watcher-watch-frames-and-the-ball-gate). |
| `The two shutters were not open within shutter_timeout_us. No flash was given.` | The firmware did not get the shutter signals. A camera is not connected to J4 or J5, it is not in the trigger mode, or the level of the signal is different. In stream mode, `camera_sync` must be `delay`: the app sets it. | Read [hardware interface, section 5.2](../software/docs/hardware-interface.md#52-cameras-gpio17-gpio11-gpio15-gpio16). No person measured the level of the signal. |
| `Not all flashes were in the exposure of the two cameras.` | The exposure is too short for the flash pattern | Set an exposure of 12 462 us or more for the default pattern: [capture app README, "Settings and tee zones"](../software/host/README.md#settings-and-tee-zones). |
| `No frame from camera <A or B>.`, or `no frame in the time limit` | The camera gave no frame for the trigger, or it is disconnected | The camera uses the trigger only in its trigger mode. Examine the mode: [hardware interface, section 5.2](../software/docs/hardware-interface.md#52-cameras-gpio17-gpio11-gpio15-gpio16). |
| `The controller lost <n> radar samples.`, or `The controller sent no radar data.` | Radar records or samples are lost | The repository does not give an action. [Capture app design, section 7.2](../software/docs/capture-app-design.md#72-lost-records-and-controller-restart) tells what the app does. |
| The radar data arrives, but it shows no signal of a movement | The USB-C power supply is not connected: the radar section operates only with it ([specifications, section 3.6](../hardware/docs/specifications.md#36-side-radar)). Or the radar supply changed after the radar clocks started. The firmware cannot find this change. | Connect the USB-C power supply. End the session. Then do the command `radar restart` in the console: [firmware README, "Console commands"](../software/firmware/README.md#console-commands). **not measured** |
| The checks `ball_seen_a` and `ball_seen_b` fail for a slow ball | The images of the ball overlap, or the frame is too bright. This is a known limit. | Read [capture app design, section 13](../software/docs/capture-app-design.md#13-checks-first-set). |
| `Shot data: failed` or `No shot data` | The analysis gave no values, or it did not examine the record. The app shows the reason. | Do the analysis again with `flopshot-analyse`: [capture app README, "Analysis of a recorded session"](../software/host/README.md#analysis-of-a-recorded-session-flopshot-analyse). |
| All the values are "estimated" | `Live analysis: No camera calibration. ...` No camera calibration applies to the shot: there is none, or it is for another rotation or image size. The live analysis then uses a default lens and one camera. | Do the camera calibration on the page "Camera calibration" (page `Setup`, step 4). The next shots use it: [capture app README, "Live analysis"](../software/host/README.md#live-analysis-issue-90). |
| The shots or the images are not reliable after the adjustments | The position, the light or the sensor is not sufficient | Read [critical path, section 7, "If the stage fails"](critical-path.md#if-the-stage-fails). |
