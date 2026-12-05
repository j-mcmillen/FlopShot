# FlopShot

FlopShot is a launch monitor for an indoor golf simulator that you can make yourself.
Two cameras and an infrared strobe record the ball immediately after the club hits it.
A computer calculates the speed and the direction of the ball and sends them to the simulator software.

![Front of the timing and strobe board, revision G](hardware/timing-strobe-board/docs/preview-front.png)

## Status

- The hardware design of the timing and strobe board is at revision G.
- No board of revision G exists at this time. No person measured the design.
- The controller firmware and the computer software are not in this repository at this time.

Read [section 11 of the hardware design](docs/hardware-design.md#11-items-that-are-open) before you order a board.

## Documents

| Document | Contents |
| --- | --- |
| [docs/specifications.md](docs/specifications.md) | Purpose of the system, parts of the system, specifications of the board |
| [docs/hardware-design.md](docs/hardware-design.md) | How the board operates, test points, manufacture, procedures |
| [docs/bom.md](docs/bom.md) | Bill of materials |
| [hardware/timing-strobe-board/README.md](hardware/timing-strobe-board/README.md) | Engineering record of the board (not in Simplified Technical English) |

The three documents in `docs/` obey the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine them.

## Hardware files

| Folder | Contents |
| --- | --- |
| `hardware/timing-strobe-board/` | KiCad project: schematic, board, symbol library and footprint library |
| `hardware/timing-strobe-board/fab/rev-G/` | Files for manufacture: Gerber files, drill files, assembly parts list, placement file |
| `hardware/timing-strobe-board/docs/` | Schematic as a PDF file, images of the board, parts list, design review of revision F |
| `hardware/timing-strobe-board/generator/` | Python scripts that make the schematic and the board |
| `hardware/timing-strobe-board/archive/rev-F/` | Revision F (2 layers), for reference only |

The KiCad files are in the KiCad 7 format. KiCad 7 and later versions can open them.

## Safety

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. DO NOT LOOK AT THE EMITTERS WHEN THE BOARD HAS POWER.**

No person did an eye safety calculation for this design.
Do an exposure calculation to IEC 62471 before you operate the strobe.

## License

The file [LICENSE](LICENSE) gives the license of this repository (GNU General Public License, version 3).

The schematic and the board contain symbols and footprints from the KiCad libraries.
The letters of the FlopShot name on the board come from the Montserrat font (SIL Open Font License).
