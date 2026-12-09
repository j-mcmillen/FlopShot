# FlopShot software

This folder is for the software portion of FlopShot.

## Status

The controller firmware exists at version 0.3.0 (strobe control and capture sequence).
The computer software is the capture app. Its design is a draft (milestone 1). The project structure exists. The app has no functions at this time.
The documents give the functions that the software must have and the rules from the hardware.

## Contents

| Folder or file | Contents |
| --- | --- |
| [docs/software-overview.md](docs/software-overview.md) | Parts of the software, necessary functions, open decisions |
| [docs/hardware-interface.md](docs/hardware-interface.md) | Controller pins and the rules that the firmware must obey |
| [docs/controller-link.md](docs/controller-link.md) | Records and commands between the controller and the computer. Section 7 is the plan for protocol version 2. |
| [docs/capture-app-design.md](docs/capture-app-design.md) | Design of the capture app (draft) |
| [docs/shot-record-format.md](docs/shot-record-format.md) | How the capture app stores each shot (draft), with an example session |
| [docs/vision-plan.md](docs/vision-plan.md) | Plan for the vision software and the simulator link: design outline, milestones and tasks (draft) |
| [firmware/](firmware/) | Controller firmware for the ESP32-S3 controller board (ESP-IDF). Version 0.3.0 has the strobe control and the capture sequence for one shot (radar, microphone, cameras, flashes, record to the computer). Nobody ran it on the timing and strobe board. |
| [host/](host/) | Computer software: the capture app (Python 3.13, PySide6). Project structure and first tests only. |

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. READ [THE SAFETY DOCUMENT](../docs/safety.md) BEFORE YOU OPERATE FIRMWARE THAT CONTROLS THE STROBE.**
