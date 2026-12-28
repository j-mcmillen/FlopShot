# FlopShot: what works today

## 1. About this document

This document tells a builder which functions of FlopShot operate, and what the evidence is.
It shows the status at 24 December 2026.
It applies to revision N of the timing and strobe board (the board) and to enclosure version 1.
Revision O of the board is a design for assembly by hand. No board of revision O exists ([hardware README](../hardware/README.md#status)).
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.
[The glossary](glossary.md) gives the technical names.

**No person operated the full system.** No board exists at this time. No real shot was recorded.

[Getting started](getting-started.md) gives the steps for a builder. [Troubleshooting](troubleshooting.md) gives the symptoms and the actions.

## 2. Status words

| Status | Meaning |
| --- | --- |
| Works on hardware | A person did it with real hardware, or with the real OpenGolfSim program. The row gives the date and the hardware. |
| Works in part | A person did a part of it with real hardware or with the real OpenGolfSim program. The row tells which part. |
| Simulated only | It works with the simulated controller or with synthetic images only. This is not a test of the hardware. |
| Made, not tested | The part, the program or the procedure exists. No person tested it for its use. |
| Designed, not built | The files of the design exist. The part does not exist. |
| Not made | The function or the part does not exist. |

The words **not measured** show that no person measured the function on hardware.
Each status starts with one of these words. The text after it gives the conditions.

## 3. Functions

The rows are in the sequence of the steps of [getting started](getting-started.md).
Some status texts in other documents are older than this table. The evidence column gives the newest dated source.

| Function | Status | Evidence |
| --- | --- | --- |
| **The board** | | |
| The board, revision N | Designed, not built; **not measured**. The owner ordered it on 6 December 2026. | [Hardware design, section 2.2](../hardware/docs/hardware-design.md#22-revision-n) |
| Installation of the parts by hand, resistance checks and polarity check | Made, not tested: the procedure is written; **not measured** | [Hardware design, section 9](../hardware/docs/hardware-design.md#9-procedure-install-the-parts-by-hand) |
| First power and first flashes | Made, not tested: the procedure is written; **not measured** | [Hardware design, section 10](../hardware/docs/hardware-design.md#10-procedure-apply-power-for-the-first-time) |
| Eye safety of the strobe | Made, not tested: a calculation exists. No person measured the radiation; **not measured**. | [Safety, section 2.2](safety.md#22-exposure-calculation-for-revision-j-to-revision-o) |
| **The enclosure and the printed parts** | | |
| Camera bar revision 2 | Works on hardware: the owner printed it and installed the two cameras. A calibration measured the camera positions on 12 December 2026. It is the bar before the present design. | [Enclosure README, "Measured arrangement"](../hardware/enclosure/README.md#measured-arrangement) |
| Camera bar revision 3 and tower revision 2 (the present design, with the board on the bar) | Designed, not built; **not measured** | [Enclosure README, "Status"](../hardware/enclosure/README.md#status) |
| Front cover that keeps the eyes 100 mm from the emitters | Not made; **not measured** | [Enclosure README, "Later"](../hardware/enclosure/README.md#later) |
| Filter cap | Designed, not built; **not measured** | [Filter cap README, "Status"](../hardware/filter-cap/README.md#status) |
| Calibration target, bottom variant | Works on hardware: printed on 12 December 2026. The two cameras found its corners, also with the 850 nm filters and an infrared lamp. Some small black cells did not attach well. The flatness is **not measured**. | [Calibration target README, "Status"](../hardware/calibration-target/README.md#status) |
| Calibration target, top variant | Designed, not built; **not measured** | [Calibration target README, "Status"](../hardware/calibration-target/README.md#status) |
| Target holder | Designed, not built; **not measured**. Its README tells that no person printed it. But the enclosure README gives a measurement from "one view of the target on its holder" (12 December 2026). The two documents do not agree. | [Target holder README, "Status"](../hardware/calibration-target-holder/README.md#status); [enclosure README, "Measured arrangement"](../hardware/enclosure/README.md#measured-arrangement) |
| Calibration fixture | Designed, not built; **not measured**. The spirit level is not selected. | [Calibration fixture README, "Status"](../hardware/calibration-fixture/README.md#status) |
| Ball marking jig, two halves | Made, not tested: the owner printed them. No marked ball is recorded in the repository; **not measured**. | [Ball marking jig README, "Status"](../hardware/ball-marking-jig/README.md#status) |
| Ball marking jig, clip revision 2 | Designed, not built; **not measured**: this is the present clip, with two guides. The owner printed the clip before it (23 December 2026): the grip was good, the sides were too tight. | [Ball marking jig README, "Status"](../hardware/ball-marking-jig/README.md#status) |
| **The controller firmware** | | |
| Version 0.6.1 (the present version) | Made, not tested: CI builds it and the unit tests pass on a computer. No person operated it on hardware; **not measured**. | [Firmware README, "Status"](../software/firmware/README.md#status) |
| Start, console and link of version 0.6.0 | Works on hardware: 12 December 2026, the controller board alone, without the board | [Firmware README, "First run on hardware"](../software/firmware/README.md#first-run-on-hardware) |
| Strobe control, watch flashes and fault monitor | Works in part: on 28 December 2026 the controller gave watch flashes (firmware 0.13.0), and the two cameras in stream mode showed approximately 3 of 4 of them. The app uses them in stream mode: simulated only. The other parts: **not measured**. | [Firmware README, "Known limits"](../software/firmware/README.md#known-limits) |
| Camera trigger and shutter signals | Made, not tested; **not measured**. The trigger delay and the level of the shutter signal are not known. | [Hardware interface, section 5.2](../software/docs/hardware-interface.md#52-cameras-gpio17-gpio11-gpio15-gpio16) |
| Microphone trigger | Made, not tested; **not measured** | [Firmware README, "Known limits"](../software/firmware/README.md#known-limits) |
| Radar data of the side radar | Made, not tested; **not measured**. The dump ran on the controller board alone, with no side radar. | [Firmware README, "First run on hardware"](../software/firmware/README.md#first-run-on-hardware) |
| Club detection from the radar data | Not made: the detection of version 0.6.1 is a placeholder. It does not find a club; **not measured**. | [Firmware README, "Status"](../software/firmware/README.md#status) |
| Firmware update with `flopshot-firmware-update` | Works on hardware: 12 December 2026, the controller board alone, Windows 10, version 0.1.0 to 0.6.0 with the recovery steps. With the board: **not measured**. | [Capture app README, "Recovery"](../software/host/README.md#recovery) |
| Firmware update from the tab "Firmware" of the capture app | Made, not tested; **not measured** | [Capture app README, "Recovery"](../software/host/README.md#recovery) |
| **The link** | | |
| Link check with `flopshot-link-check` | Works on hardware: 12 December 2026, the controller board alone, Windows 10. No error; 50 of 50 clock requests; the dump of 10 s was complete in 12.0 s. | [Firmware README, "First run on hardware"](../software/firmware/README.md#first-run-on-hardware) |
| Link between the capture app and the controller board | Simulated only; **not measured** | [Capture app design, section 2](../software/docs/capture-app-design.md#2-status) |
| **The cameras** | | |
| Live picture (stream mode), cameras 0C45:636D | Works on hardware: 11 December 2026, the two cameras of the owner, DirectShow, 1280 x 800 | [Capture app README, "Camera models"](../software/host/README.md#camera-models) |
| Camera model 32E4:9281 (Innomaker U20CAM-9281M) | Made, not tested: the software knows the model from its datasheet; **not measured** | [Capture app README, "Camera models"](../software/host/README.md#camera-models) |
| Trigger mode | Works in part: "Focus Auto" stops the frames of the 0C45:636D cameras (11 December 2026). One frame for each trigger signal: **not measured**. | [Capture app README, "Camera models"](../software/host/README.md#camera-models) |
| Camera probe `flopshot-camera-probe` | Works in part: the probe measured the two 0C45:636D cameras of the owner (11 December 2026). The trigger mode with a trigger signal and the time from the trigger to the frame are open (issue #26): **not measured**. | [Capture app design, section 5](../software/docs/capture-app-design.md#5-architecture); [capture app README, "Camera models"](../software/host/README.md#camera-models); open items: [capture app design, section 17](../software/docs/capture-app-design.md#17-items-that-are-open) |
| Focus of the lenses with the 850 nm filters | Works on hardware: 12 December 2026, with the bench tool `focus_gui.py` and an infrared lamp. The setup preview of the capture app: **not measured**. | [Bench tool README](../software/tools/bench/README.md) |
| **The capture app** | | |
| Start, main window, arm functions, record of the shots | Simulated only; **not measured** | [Capture app README, first section](../software/host/README.md) |
| Tee watcher and ball gate | Simulated only; **not measured** | [Capture app design, section 18.6](../software/docs/capture-app-design.md#186-items-that-only-the-real-cameras-can-confirm) |
| Shot browser, labels, statistics and export | Simulated only: records of the simulated controller and synthetic sessions. No real shot exists; **not measured**. | [Capture app design, section 2](../software/docs/capture-app-design.md#2-status) |
| **The calibration** | | |
| Lens and position of the two cameras | Works on hardware: 12 December 2026, 20 pairs of frames, with an earlier script that is now in the archive. These are first values for camera bar revision 2. | [Enclosure README, "Measured arrangement"](../hardware/enclosure/README.md#measured-arrangement) |
| Camera calibration with `flopshot-calibrate` | Simulated only (synthetic pictures); **not measured** | [Camera calibration, sections 1 and 9](../software/docs/calibration.md#9-synthetic-tests) |
| Session calibration with the calibration fixture | Simulated only. No person printed the fixture; **not measured**. | [Calibration fixture specification, section 2](../software/docs/calibration-fixture-spec.md#2-status) |
| Calibration flashes for the session calibration | Works in part: on 28 December 2026 the controller gave them (firmware 0.13.0) and the two cameras in stream mode showed them, without the fixture. The app uses them: simulated only. | [Calibration fixture specification, section 14.6](../software/docs/calibration-fixture-spec.md#146-is-a-fixture-in-the-image); [safety, section 2.5](safety.md#25-calibration-flashes-of-the-session-calibration) |
| Ball marks at 850 nm | Made, not tested: the pattern A1 is provisional. Its contrast at 850 nm is **not measured**. | [Ball marking jig README, "Pattern status"](../hardware/ball-marking-jig/README.md#pattern-status) |
| **The live analysis** | | |
| Analysis of each shot after the capture | Simulated only; **not measured**. The live analysis does not use the calibration of a real session: its values are "estimated". `flopshot-analyse` uses it after the capture. | [Capture app README, "Live analysis"](../software/host/README.md#live-analysis-issue-90) |
| Ball speed and the two launch angles | Simulated only; **not measured**. The target is met in 20 of 24 rows of the benchmark of full swings (14 December 2026). | [Vision 4 benchmark, section 2](../software/docs/vision-benchmark-vision-4.md#2-result-against-the-targets) |
| Horizontal launch angle in a live real session | Not made: the live analysis uses one camera, and the value is `none`. The OpenGolfSim output sends 0 with a note; **not measured**. | [OpenGolfSim output, section 4.1](../software/docs/opengolfsim-output.md#41-rule-of-the-values-live-output) |
| Club speed from the images | Simulated only; **not measured**. The target is not met: 230 of 240 synthetic records with a club gave no value. | [Vision design, section 14, item 19](../software/docs/vision-design.md#14-open-items-and-messages) |
| Speeds from the side radar | Simulated only: the test signals come from a program; **not measured** | [Vision design, section 14](../software/docs/vision-design.md#14-open-items-and-messages) |
| Estimated spin from a model | Simulated only; **not measured**. The value is always "estimated". | [Software overview, section 5](../software/docs/software-overview.md#5-computer-software) |
| Measured spin of a marked ball | Simulated only; **not measured**. In the set for the targets (the measured cameras of the owner), 48 of 52 synthetic shots at each distance gave a spin, all inside the targets. One rule of the check (the orientation of the ball in one image) fails at 0.5 m. | [Vision 8 benchmark, section 2](../software/docs/vision-benchmark-vision-8.md#2-the-rule-and-the-result) |
| Chips | Simulated only; **not measured**. With the present flash pattern, 38 (at 0.5 m) and 23 (at 0.7 m) of 100 synthetic chips pass. No flash pattern for chips is selected. | [Flash pattern study, section 2](../software/docs/vision-flash-pattern-study.md#2-result-in-short); [vision plan, Vision 7](../software/docs/vision-plan.md#vision-7-chips) |
| Putts, left-handed players | Not made (later work); **not measured** | [Critical path, section 8](critical-path.md#8-stage-4-software-iteration-with-images) |
| **The OpenGolfSim output** | | |
| Shots sent to the real OpenGolfSim with the FlopShot commands | Works on hardware: 9, 10 and 11 December 2026, OpenGolfSim Desktop on Windows. The shots were test shots and one synthetic shot, not real shots. | [OpenGolfSim output, section 2](../software/docs/opengolfsim-output.md#live-tested-server-behavior-9-december-2026) |
| Live output of the capture app to the real OpenGolfSim | Made, not tested: the repository gives no test of the app with the real program; **not measured** | [OpenGolfSim output, section 9](../software/docs/opengolfsim-output.md#9-the-control-in-the-capture-app-issue-61) |
| Sign of the horizontal launch angle | Works in part: one shot on 11 December 2026. Negative goes to the left. A positive angle was not sent. | [Vision frames, section 10.2.1](../software/docs/vision-frames.md#1021-results) |
| Sign of the spin axis | Made, not tested: the sign is not examined on OpenGolfSim; **not measured** | [OpenGolfSim output, section 3](../software/docs/opengolfsim-output.md#3-not-confirmed-requires-directional-sign-test) |
| Shot data less than 2 s after the impact | Simulated only. The result on the capture computer with OpenGolfSim is open; **not measured**. | [Capture app README, "Time test"](../software/host/README.md#time-test-of-the-live-analysis-issue-93) |
| A real shot in OpenGolfSim | Not made: it needs the board; **not measured** | [Critical path, section 9](critical-path.md#9-stage-5-opengolfsim-integration) |
| **The operating system of the computer** | | |
| Windows 10 or Windows 11, 64-bit | Works in part: this is the supported system. The tests of 11 and 12 December 2026 used Windows 10. The repository gives no test with the hardware on Windows 11. | [Capture app design, section 4](../software/docs/capture-app-design.md#4-decisions) |
| Linux and macOS | Not made: the design is for Windows only. Some tools for synthetic images ran on Linux. The repository gives no test with the hardware; **not measured**. | [Capture app design, section 4](../software/docs/capture-app-design.md#4-decisions) |
