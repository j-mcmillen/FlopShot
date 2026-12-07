# FlopShot software

This folder is for the software portion of FlopShot.

## Status

The controller firmware exists at version 0.3.0 (strobe control and capture sequence). No computer software exists at this time.
The documents give the functions that the software must have and the rules from the hardware.

## Contents

| Folder or file | Contents |
| --- | --- |
| [docs/software-overview.md](docs/software-overview.md) | Parts of the software, necessary functions, open decisions |
| [docs/hardware-interface.md](docs/hardware-interface.md) | Controller pins and the rules that the firmware must obey |
| [firmware/](firmware/) | Controller firmware for the ESP32-S3 controller board (ESP-IDF). Version 0.3.0 has the strobe control and the capture sequence for one shot (radar, microphone, cameras, flashes, record to the computer). Nobody ran it on the timing and strobe board. |
| [host/](host/) | Computer software: image capture, vision, link to the simulator software. Empty at this time. |

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. READ [THE SAFETY DOCUMENT](../docs/safety.md) BEFORE YOU OPERATE FIRMWARE THAT CONTROLS THE STROBE.**
