# FlopShot software

This folder is for the software portion of FlopShot.

## Status

The controller firmware exists at version 0.6.1 (strobe control, capture sequence, watch frames and ball gate, the blanking of the microphone near each flash as a setting, protocol version 4 of the controller link). Its default flash pattern is 8 flashes, 1750 µs apart. No person operated it with the timing and strobe board.
The computer software is the capture app. Its design is a draft. The app records the shots of a session with the simulated controller. It can connect to the controller board, but no person did a test with the board at this time. It has the main window, the arm functions and the shot browser. It has the tee watcher: it finds the ball on the tee in the camera frames before the shot, then opens the ball gate of the firmware. It does not calculate the shot data at this time.
The vision software (the analysis) and the OpenGolfSim output do not exist on the main branch at this time. [The vision plan](docs/vision-plan.md) gives the design outline and the milestones Vision 1 to Vision 12.
The documents give the functions that the software must have and the rules from the hardware.

## Contents

| Folder or file | Contents |
| --- | --- |
| [docs/software-overview.md](docs/software-overview.md) | Parts of the software, necessary functions, open decisions |
| [docs/hardware-interface.md](docs/hardware-interface.md) | Controller pins and the rules that the firmware must obey |
| [docs/controller-link.md](docs/controller-link.md) | Records and commands between the controller and the computer. Section 7 gives protocol version 2. Section 8 gives protocol version 3 (watch frames and ball gate). |
| [docs/capture-app-design.md](docs/capture-app-design.md) | Design of the capture app (draft) |
| [docs/shot-record-format.md](docs/shot-record-format.md) | How the capture app stores each shot (draft), with an example session. Section 5.9: the image labels (`annotations.json`). Section 12: the analysis result (`analysis.json`). |
| [docs/dataset-export.md](docs/dataset-export.md) | Format of the data set export of the shot browser |
| [docs/vision-plan.md](docs/vision-plan.md) | Plan for the vision software (the analysis) and the OpenGolfSim output: design outline, milestones and tasks (draft) |
| [docs/camera-geometry-study.md](docs/camera-geometry-study.md) | Camera geometry study (task V2-T6): the position of the two cameras, the flash pattern, the accuracy from 0.5 m to 0.7 m, the requirements for the enclosure and the fixture (draft). [docs/camera-geometry-study/](docs/camera-geometry-study/) has its result tables. |
| [docs/vision-design.md](docs/vision-design.md) | Design of the analysis: steps, data types, detector interface, error model, quality flags (draft) |
| [docs/vision-frames.md](docs/vision-frames.md) | Coordinate frames, sign conventions, relation to the OpenGolfSim values, worked examples (draft) |
| [docs/calibration.md](docs/calibration.md) | Camera calibration: the ChArUco board, the pictures, the calculation, the limits, the command `flopshot-calibrate` (issue #75) |
| [docs/calibration-fixture-spec.md](docs/calibration-fixture-spec.md) | Calibration fixture: ball positions, tolerances, sight line, spirit level, fixture definition, what the app examines (draft) |
| [firmware/](firmware/) | Controller firmware for the ESP32-S3 controller board (ESP-IDF). Version 0.6.1 has the strobe control, the capture sequence for one shot (radar, microphone, cameras, flashes, record to the computer), the watch frames, the ball gate and the dump of the radar buffer. No person operated it with the timing and strobe board. The radar detection is a placeholder. |
| [host/](host/) | Computer software: the capture app (Python 3.13, PySide6). It records sessions and has the shot browser and the tee watcher. [The capture app README](host/README.md) gives the status. The analysis (`flopshot.analysis`) is a plan: [the vision plan](docs/vision-plan.md). |
| [tools/bench/](tools/bench/) | Rough bench tools for the two cameras: a focus tool, a capture tool for pictures of the calibration target and a rough lens and stereo calibration. They open the real cameras. CI does not examine them. |

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. READ [THE SAFETY DOCUMENT](../docs/safety.md) BEFORE YOU OPERATE FIRMWARE THAT CONTROLS THE STROBE.**
