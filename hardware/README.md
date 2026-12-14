# FlopShot hardware

This folder is for the hardware portion of FlopShot.
The hardware portion is the timing and strobe board.
The board controls the cameras and the strobe and holds the trigger sensors and the side radar.
The folder also contains the print files for the filter cap of the camera lens and for the ball marking jig.

![Front of the timing and strobe board, revision N](timing-strobe-board/docs/preview-front.png)

## Status

The timing and strobe board is at revision N.
The board is 99 mm x 99 mm.
Ten independent reviewers examined revision M on 6 December 2026. [The design review](timing-strobe-board/docs/design-review-rev-M.md) gives the result.
Revision N includes the corrections of the design review, with one exception: R2 and R3 stay at 68 ohm. The placement file is corrected. The parts were placed again and the tracks are new.
Revision N has a red lamp ("IR ON") that shows that the emitters are on continuously.
Three independent reviewers examined revision N on 6 December 2026. [The follow-up review](timing-strobe-board/docs/design-review-rev-N.md) gives the result: no fault that prevents an order. The owner decided to order revision N without more layout changes.
The owner examined revision N in KiCad 10.0.8 on 6 December 2026. The design rule check and the electrical rule check found no errors.
Revision N has an ESP32-S3 controller board and twelve JNJ 3838 emitters.
Each camera has its own trigger pin on the controller. There is no optical gate input.
The flash limiter is below the controller board, between the two socket strips.
The controller board is along the top edge. The radar module is in the top left corner. The emitters are at the bottom centre.
The two camera connectors are opposite each other. The three USB sockets are on the right edge.
The owner ordered revision N from JLCPCB on 6 December 2026, with the Economic assembly service. [Section 8.1 of the hardware design](docs/hardware-design.md#81-type-of-assembly) gives the risk of this service for the emitters.
No board of revision N exists at this time. No person measured the design.
Read [section 11 of the hardware design](docs/hardware-design.md#11-items-that-are-open) before you order more boards or apply power to a board.

## Contents

| Folder or file | Contents |
| --- | --- |
| [docs/specifications.md](docs/specifications.md) | Specifications of the board |
| [docs/hardware-design.md](docs/hardware-design.md) | How the board operates, test points, manufacture, procedures |
| [docs/bom.md](docs/bom.md) | Bill of materials |
| [timing-strobe-board/](timing-strobe-board/) | KiCad project: schematic, board with 4 layers, symbol library, footprint library |
| [timing-strobe-board/fab/rev-N/](timing-strobe-board/fab/rev-N/) | Files for manufacture: Gerber files, drill files, assembly parts list, placement file. Do not use the folder `fab/rev-M/`: its placement file is incorrect. |
| [timing-strobe-board/docs/](timing-strobe-board/docs/) | Schematic as a PDF file, images of the board, parts list, design reviews of revision N and revision M with the reports of the reviewers, design review of revision F |
| [timing-strobe-board/generator/](timing-strobe-board/generator/) | Python scripts that make the schematic and the board |
| [timing-strobe-board/archive/](timing-strobe-board/archive/) | Revision F (2 layers) to revision M, for reference only |
| [timing-strobe-board/README.md](timing-strobe-board/README.md) | Engineering record of the board. This file is not in Simplified Technical English. |
| [calibration-target/](calibration-target/) | Print files for the flat target of the camera calibration: a ChArUco board for white and black filament, with the pattern on the bottom face or on the top face. |
| [calibration-target-holder/](calibration-target-holder/) | Print file for a foot that holds the camera calibration target at 10 degrees from the vertical. No person printed the foot at this time. |
| [enclosure/](enclosure/) | Print files for the enclosure, version 1: an open frame that holds the board and the two cameras. No person printed the parts at this time. |
| [filter-cap/](filter-cap/) | Print files for the cap that holds the 850 nm filter in front of the camera lens. No person printed the cap at this time. |
| [ball-marking-jig/](ball-marking-jig/) | Print files for a jig that goes around a golf ball. You use it to put the dots of pattern A1 on the ball with a paint marker. No person printed the jig at this time. |

The KiCad files are in the KiCad 7 format. KiCad 7 and later versions can open them.

[The system overview](../docs/system-overview.md) shows how the board operates with the other parts of the system.

The enclosure of version 1 has no front cover. A front cover is not designed at this time.

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. READ [THE SAFETY DOCUMENT](../docs/safety.md) BEFORE YOU APPLY POWER TO THE BOARD.**

**WARNING: IF A FAILURE KEEPS THE EMITTERS ON, THE RADIATION CAN BE DANGEROUS TO THE EYES AT A DISTANCE OF LESS THAN 77 MM FROM THE EMITTERS.**

This failure is not probable. But you must include it when you select the position of the board: put it where the eyes of persons and animals cannot come nearer than 77 mm to the emitters.

## Material from other sources

The schematic and the board contain symbols and footprints from the KiCad libraries.
The letters of the FlopShot name on the board come from the Montserrat font (SIL Open Font License).

