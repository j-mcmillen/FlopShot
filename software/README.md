# FlopShot software

This folder is for the software portion of FlopShot.

## Status

A bring-up build of the controller firmware exists. No other code exists at this time.
The documents give the functions that the software must have and the rules from the hardware.

## Contents

| Folder or file | Contents |
| --- | --- |
| [docs/software-overview.md](docs/software-overview.md) | Parts of the software, necessary functions, open decisions |
| [docs/hardware-interface.md](docs/hardware-interface.md) | Controller pins and the rules that the firmware must obey |
| [firmware/](firmware/) | Controller firmware for the ESP32-S3 controller board (ESP-IDF). A bring-up build exists. It does not operate the strobe. |
| [host/](host/) | Computer software: image capture, vision, link to the simulator software. Empty at this time. |

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. READ [THE SAFETY DOCUMENT](../docs/safety.md) BEFORE YOU OPERATE FIRMWARE THAT CONTROLS THE STROBE.**
