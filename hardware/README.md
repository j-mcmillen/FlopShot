# FlopShot hardware

This folder is for the hardware portion of FlopShot.
The hardware portion is the timing and strobe board.
The board controls the cameras and the strobe and holds the trigger sensors and the side radar.

![Front of the timing and strobe board, revision J](timing-strobe-board/docs/preview-front.png)

## Status

The timing and strobe board is at revision J.
Revision J has twelve JNJ 3838 emitters and a new board layout.
The two camera connectors are opposite each other. The two USB sockets are on the bottom edge.
No board of revision J exists at this time. No person measured the design.
Read [section 11 of the hardware design](docs/hardware-design.md#11-items-that-are-open) before you order a board.

## Contents

| Folder or file | Contents |
| --- | --- |
| [docs/specifications.md](docs/specifications.md) | Specifications of the board |
| [docs/hardware-design.md](docs/hardware-design.md) | How the board operates, test points, manufacture, procedures |
| [docs/bom.md](docs/bom.md) | Bill of materials |
| [timing-strobe-board/](timing-strobe-board/) | KiCad project: schematic, board with 4 layers, symbol library, footprint library |
| [timing-strobe-board/fab/rev-J/](timing-strobe-board/fab/rev-J/) | Files for manufacture: Gerber files, drill files, assembly parts list, placement file |
| [timing-strobe-board/docs/](timing-strobe-board/docs/) | Schematic as a PDF file, images of the board, parts list, design review of revision F |
| [timing-strobe-board/generator/](timing-strobe-board/generator/) | Python scripts that make the schematic and the board |
| [timing-strobe-board/archive/rev-F/](timing-strobe-board/archive/rev-F/) | Revision F (2 layers), for reference only |
| [timing-strobe-board/README.md](timing-strobe-board/README.md) | Engineering record of the board. This file is not in Simplified Technical English. |

The KiCad files are in the KiCad 7 format. KiCad 7 and later versions can open them.

[The system overview](../docs/system-overview.md) shows how the board operates with the other parts of the system.

Other hardware of the system is not in this folder at this time: the enclosure and the camera mount.

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. READ [THE SAFETY DOCUMENT](../docs/safety.md) BEFORE YOU APPLY POWER TO THE BOARD.**

## Material from other sources

The schematic and the board contain symbols and footprints from the KiCad libraries.
The letters of the FlopShot name on the board come from the Montserrat font (SIL Open Font License).

