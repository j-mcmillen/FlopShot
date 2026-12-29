# FlopShot software

This folder is for the software portion of FlopShot.

## Status

The controller firmware exists at version 0.13.0 (strobe control, capture sequence, watch frames and ball gate, calibration frames, the club detector for the radar, club flashes, protocol version 9 of the controller link). Its default flash pattern is 8 flashes, 1750 µs apart. It operates on the timing and strobe board of revision N (issues #37 and #546).
The computer software is the capture app. Its design is a draft. The app records the shots of a session with the simulated controller or with the controller board. The owner used it with the board and the two cameras on 29 December 2026 (issue #546). It has the main window, the arm functions and the shot browser. It has the tee watcher: it finds the ball on the tee in the camera frames before the shot, then opens the ball gate of the firmware. It calculates the shot data of each shot after the capture (the live analysis) and can send it to OpenGolfSim.
The vision software (the analysis, `flopshot.analysis`) and the OpenGolfSim output (`flopshot.output`) are on the main branch. The analysis gives the ball speed, the launch angles, the club speed and the spin (estimated from a model, or measured on a marked ball). The camera calibration has the command `flopshot-calibrate`. All the accuracy numbers of the analysis are calculations on synthetic images. No real shot gave a ball speed at this time (issues #523 and #562). [The vision plan](docs/vision-plan.md) gives the design outline and the milestones Vision 1 to Vision 12. Some issues of the milestones Vision 3 to Vision 6 and Vision 8 to Vision 10 stay open. The milestones Vision 7, Vision 11 and Vision 12 need the board or real shots.
The documents give the functions that the software must have and the rules from the hardware.
For a builder: [getting started](../docs/getting-started.md), [what works today](../docs/what-works-today.md) and [troubleshooting](../docs/troubleshooting.md).

## Contents

| Folder or file | Contents |
| --- | --- |
| [docs/software-overview.md](docs/software-overview.md) | Parts of the software, necessary functions, open decisions |
| [docs/hardware-interface.md](docs/hardware-interface.md) | Controller pins and the rules that the firmware must obey |
| [docs/controller-link.md](docs/controller-link.md) | Records and commands between the controller and the computer. Section 7 gives protocol version 2. Section 8 gives protocol version 3 (watch frames and ball gate). Section 9 gives protocol version 4 (firmware 0.6.0 and later). Sections 10 to 14 give protocol versions 5 to 9 (firmware 0.7.0 to 0.13.0). |
| [docs/compatibility.md](docs/compatibility.md) | The versions of the app, the firmware, the protocol and the file formats that operate together |
| [docs/opengolfsim-output.md](docs/opengolfsim-output.md) | The OpenGolfSim output: the protocol, the rule of the values, the command `flopshot-opengolfsim-send` and the control in the capture app |
| [docs/capture-app-design.md](docs/capture-app-design.md) | Design of the capture app (draft) |
| [docs/shot-record-format.md](docs/shot-record-format.md) | How the capture app stores each shot (draft), with an example session. Section 5.9: the image labels (`annotations.json`). Section 12: the analysis result (`analysis.json`). |
| [docs/dataset-export.md](docs/dataset-export.md) | Format of the data set export of the shot browser |
| [docs/triage-report.md](docs/triage-report.md) | The triage report of a recorded session (`flopshot-triage`): the first failed step of each record, the conditions of stages 3, 4 and 5 |
| [docs/vision-plan.md](docs/vision-plan.md) | Plan for the vision software (the analysis) and the OpenGolfSim output: design outline, milestones and tasks (draft) |
| [docs/camera-geometry-study.md](docs/camera-geometry-study.md) | Camera geometry study (task V2-T6): the position of the two cameras, the flash pattern, the accuracy from 0.5 m to 0.7 m, the requirements for the enclosure and the fixture (draft). [docs/camera-geometry-study/](docs/camera-geometry-study/) has its result tables. |
| [docs/vision-design.md](docs/vision-design.md) | Design of the analysis: steps, data types, detector interface, error model, quality flags (draft) |
| [docs/vision-frames.md](docs/vision-frames.md) | Coordinate frames, sign conventions, relation to the OpenGolfSim values, worked examples (draft) |
| [docs/calibration.md](docs/calibration.md) | Camera calibration: the ChArUco board, the pictures, the calculation, the limits, the command `flopshot-calibrate` (issue #75) |
| [docs/calibration-fixture-spec.md](docs/calibration-fixture-spec.md) | Calibration fixture: ball positions, tolerances, sight line, spirit level, fixture definition, what the app examines (draft) |
| [docs/ball-marking-pattern.md](docs/ball-marking-pattern.md) | The marking pattern of the ball for the measured spin (task V8-T1). The recommended pattern is provisional. [docs/vision-marking-pattern-study/](docs/vision-marking-pattern-study/) has its data. |
| [docs/spin-model-sources.md](docs/spin-model-sources.md) | The sources of the table of the spin model (the estimated spin, issue #194) |
| [docs/radar-detector-bench.md](docs/radar-detector-bench.md) | The test bench for the club detection from the radar (issue #413), command `flopshot-radar-bench` (draft) |
| [docs/reference-data-without-typing.md](docs/reference-data-without-typing.md) | The methods to get the data of the Rapsodo MLM2PRO without typing (issue #141). The decision is open. |
| [docs/ui-redesign-proposal.md](docs/ui-redesign-proposal.md) | Proposal for a new user interface of the capture app (issue #542) |
| [docs/vision-benchmark-vision-4.md](docs/vision-benchmark-vision-4.md), [docs/vision-benchmark-vision-8.md](docs/vision-benchmark-vision-8.md) | The benchmark reports of Vision 4 (ball speed and launch angles) and Vision 8 (measured spin). A command makes them. |
| [docs/vision-hla-uncertainty-study.md](docs/vision-hla-uncertainty-study.md) | The cause of the uncertainty of the horizontal launch angle at 0.7 m (issue #232) |
| [docs/v7-research-and-findings.md](docs/v7-research-and-findings.md), [docs/vision-flash-pattern-study.md](docs/vision-flash-pattern-study.md) | Vision 7 (chips): the research and the flash pattern study for slow shots. No option is selected. |
| [docs/examples/](docs/examples/) | An example shot record session |
| [firmware/](firmware/) | Controller firmware for the ESP32-S3 controller board (ESP-IDF). Version 0.13.0 has the strobe control, the capture sequence for one shot (radar, microphone, cameras, flashes, record to the computer), the watch frames, the ball gate, the calibration frames, the club flashes and the dump of the radar buffer. The radar has the club detector v1 as the default. [The firmware README](firmware/README.md) tells which functions ran on the board. |
| [host/](host/) | Computer software: the capture app (Python 3.13, PySide6). It records sessions and has the shot browser and the tee watcher. It has the analysis (`flopshot.analysis`), the OpenGolfSim output (`flopshot.output`), the camera calibration, the synthetic sessions, the benchmarks, the labelling tools and the firmware update tool. [The capture app README](host/README.md) gives the status and the commands. |
| [tools/bench/](tools/bench/) | A rough bench tool for the two cameras: the focus tool. It opens the real cameras. CI does not examine it. The two scripts of the first lens calibration are in its archive: `flopshot-calibrate` replaces them. |

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. READ [THE SAFETY DOCUMENT](../docs/safety.md) BEFORE YOU OPERATE FIRMWARE THAT CONTROLS THE STROBE.**
