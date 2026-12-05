# FlopShot

FlopShot is a launch monitor for an indoor golf simulator that you can make yourself.
Two cameras and an infrared strobe record the ball immediately after the club hits it.
A computer calculates the speed and the direction of the ball and sends them to the simulator software.

![Front of the timing and strobe board, revision G](hardware/timing-strobe-board/docs/preview-front.png)

## Structure of the repository

FlopShot has a hardware portion and a software portion.
Each portion has its own folder and its own documents.

| Folder | Contents | Status |
| --- | --- | --- |
| [docs/](docs/) | Documents for the full system | Written |
| [hardware/](hardware/) | Timing and strobe board (KiCad project, files for manufacture) and the hardware documents | Design at revision G. No board exists at this time. |
| [software/](software/) | Controller firmware, computer software and the software documents | No code exists at this time. |

## Documents

| Subject | Document | Contents |
| --- | --- | --- |
| Full system | [docs/system-overview.md](docs/system-overview.md) | Purpose, portions, parts, sequence of operation, interfaces |
| Full system | [docs/safety.md](docs/safety.md) | Hazards |
| Full system | [docs/glossary.md](docs/glossary.md) | Technical names |
| Hardware | [hardware/docs/specifications.md](hardware/docs/specifications.md) | Specifications of the board |
| Hardware | [hardware/docs/hardware-design.md](hardware/docs/hardware-design.md) | How the board operates, manufacture, procedures, open items |
| Hardware | [hardware/docs/bom.md](hardware/docs/bom.md) | Bill of materials |
| Software | [software/docs/software-overview.md](software/docs/software-overview.md) | Parts of the software, necessary functions, open decisions |
| Software | [software/docs/hardware-interface.md](software/docs/hardware-interface.md) | Controller pins and rules for the firmware |

The documents obey the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine them.
The engineering record in `hardware/timing-strobe-board/README.md` is not in Simplified Technical English.

## Safety

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. DO NOT LOOK AT THE EMITTERS WHEN THE BOARD HAS POWER.**

No person did an eye safety calculation for this design.
Read [docs/safety.md](docs/safety.md) before you assemble or operate the system.

## License

The file [LICENSE](LICENSE) gives the license of this repository (GNU General Public License, version 3).

The schematic and the board contain symbols and footprints from the KiCad libraries.
The letters of the FlopShot name on the board come from the Montserrat font (SIL Open Font License).
