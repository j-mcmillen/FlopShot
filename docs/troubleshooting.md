# FlopShot troubleshooting

**WARNING: DO THE ACTION OF THIS ROW FIRST. DO NOT EXAMINE THE CAUSE BEFORE YOU DISCONNECT THE POWER SUPPLY.**

| Symptom | Cause | Action |
| --- | --- | --- |
| The red lamp "IR ON" on the board is on continuously | A failure possibly keeps the emitters on. You cannot see this radiation. | Disconnect the USB-C power supply immediately. Keep your eyes away from the emitters. Then read [the safety document, section 2.1](safety.md#21-failure-condition-the-emitters-stay-on). |

A dark lamp is not proof that the emitters are off. One short light for each flash is normal. A lamp that blinks while the app waits for a ball is normal ([safety, section 2.3](safety.md#23-watch-flashes)).
Keep a distance of 100 mm or more between the emitters and the eyes of persons and animals ([safety, section 2](safety.md#2-infrared-radiation)).

## About this document

This document gives symptoms, their causes and the actions for a builder.
It applies to revision N of the timing and strobe board (the board) and to enclosure version 1, at 24 December 2026.
For revision O, read [the assembly guide for revision O](../hardware/docs/assembly-guide-rev-O.md).
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.
[The glossary](glossary.md) gives the technical names.

- The sections have the names of the steps of [getting started](getting-started.md).
- A text in `code format` is the text that the program or the firmware shows. `<...>` is a value that changes. `...` shows that the text continues.
- No board exists at this time. Thus most rows come from the design and from the code. The first sentence of each section tells which rows a person saw on hardware. All the other rows are **not measured**.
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

No person saw a row of this section on a real board. All the rows are **not measured**.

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
| The 5V pin of the controller board has less than 4.5 V | Some controller boards need a solder link | Read [hardware design, section 10.3](../hardware/docs/hardware-design.md#103-controller-board-and-flash-limiter). |
| TP11 (ARM) stays at 0 V, but TP27 shows ARM | The SAFE shunt is on J10 pins 1-2 | This is correct. For normal operation, put the shunt on pins 2-3: [hardware design, section 5](../hardware/docs/hardware-design.md#5-headers-and-links). |
| First flashes: the bank voltage does not change after a flash | There was no flash | Read [hardware design, section 10.4](../hardware/docs/hardware-design.md#104-first-flashes). Make sure that the shunt is on J10 pins 2-3. |
| First flashes: the bank voltage changes by more than 0.55 V at 15 V | Too much current, or a flash that is too long | Stop and find the cause: [hardware design, section 10.4](../hardware/docs/hardware-design.md#104-first-flashes). |

## Write the firmware

A person saw two rows on 12 December 2026 with the controller board alone: the row of the device that sends text and the row of the flash size ([capture app README, "Recovery"](../software/host/README.md#recovery), [firmware README, "First run on hardware"](../software/firmware/README.md#first-run-on-hardware)). All the other rows are **not measured**.

**NOTICE: If the controller board is on the board, install the SAFE shunt (J10 pins 1-2) for each firmware update. [The firmware README](../software/firmware/README.md#load-the-firmware-from-the-capture-app) gives the reason.**

| Symptom | Cause | Action |
| --- | --- | --- |
| `Cannot open the port <port>: ...` | Another program uses the port, or the port name is wrong | Close the capture app, the serial terminal and the esptool-js page. Examine the port name: [capture app README, "Link check"](../software/host/README.md#link-check-controller-board-on-the-desk). |
| `No answer from <port>...` and the update is refused | You possibly selected the UART socket of the controller board | Use the USB socket of the ESP32-S3: [hardware interface, section 7](../software/docs/hardware-interface.md#7-items-that-are-open). |
| `The device on <port> sends text, but no hello record.` | An old firmware (0.1.0 or 0.2.0) or an unknown program | Do the BOOT and RESET steps, then do the command again: [capture app README, "Recovery"](../software/host/README.md#recovery). This operated on 12 December 2026. |
| `The chip does not answer.` | The chip is not in the ROM download mode | Do the BOOT and RESET steps, then do the command again: [capture app README, "Recovery"](../software/host/README.md#recovery). |
| `The strobe is <state>. The update starts only while the strobe is disarmed.` or `The sequencer is <state>: a session runs.` | A session runs | End the session. Then do the update again: [capture app README, "Firmware update"](../software/host/README.md#firmware-update-flopshot-firmware-update). |
| `This is an application image only (for the address 0x10000).` | You selected `flopshot.bin`, not the merged file | Use the merged file: [firmware README, "Builds from CI"](../software/firmware/README.md#builds-from-ci). |
| `The SHA-256 of the file does not agree with <file>.` | The file is damaged, or it is from a different build | Get the file again. Do not load it: [firmware README, "Builds from CI"](../software/firmware/README.md#builds-from-ci). |
| `The version of the application is '<version>'.` and the file is refused | The file is from an old build with the git hash as its version | Get a newer build, or use the esptool-js page: [firmware README, "Load the firmware from the capture app"](../software/firmware/README.md#load-the-firmware-from-the-capture-app). |
| The write failed, or the controller sends no `hello` record after the update | The flash memory possibly holds only a part of the file | Do the command again. If it does not operate, do the BOOT and RESET steps first: [capture app README, "Recovery"](../software/host/README.md#recovery). |
| `The file was written and verified, but the controller did not answer in <n> s after the reset.` (exit code 4) | The version is not confirmed | Push the RESET button. If the controller does not answer, do the update again: [capture app README, "Recovery"](../software/host/README.md#recovery). |
| The start messages show `Detected size(16384k) larger than the size in the binary image header(4096k)` | The image header has a flash size of 4 MB (seen with version 0.1.0) | The repository does not give an action. |
| `FAIL: No edges arrived. The jumper from GPIO8 to GPIO12 is probably missing.` (command `selftest`) | The jumper wire is missing | Do the steps of [firmware README, "Self test"](../software/firmware/README.md#self-test). |
| Controller board alone: the firmware refuses an arm, or it reports a fault of the bank voltage | GPIO10 has no connection. The measured value has no meaning. | Connect GPIO10 to a GND pin: [firmware README, "Tests on a controller board without the timing and strobe board"](../software/firmware/README.md#tests-on-a-controller-board-without-the-timing-and-strobe-board). |

