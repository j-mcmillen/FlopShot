# FlopShot hardware

This folder is for the hardware portion of FlopShot.
The hardware portion is the timing and strobe board.
The board controls the cameras and the strobe and holds the trigger sensors and the side radar.
The folder also contains the print files for the enclosure, the filter cap of the camera lens, the calibration target and its holder, the calibration fixture and the ball marking jig.

![Front of the timing and strobe board, revision O (design)](timing-strobe-board/docs/preview-front.png)

The picture shows revision O, a design. The picture of revision N is `timing-strobe-board/archive/rev-N/preview-front-rev-N.png`.

## Status

Revision N is the revision that the owner has and uses. The firmware is for revision N.
Revision O is a new design (issue #313, 17 December 2026). No board of revision O exists. No person measured revision O. Three independent reviewers examined the first layout of revision O, and two independent reviewers examined the second layout (pull request #315, 18 December 2026). The corrections of the two reviews are in the board.

- Revision O is for assembly by hand: a stencil, solder paste, a hot plate and a soldering iron. It has no assembly service. [The assembly guide](docs/assembly-guide-rev-O.md) gives the procedure.
- Revision O is 150 mm x 100 mm (width x height), with two copper layers. It fits on a hot plate of 200 mm x 200 mm.
- Revision O has a second layout (18 December 2026, decision of the owner). The board hangs between the cameras with the emitters at the top edge. Camera ports A and C are on the right edge (the side of camera A), B and D on the left edge (the side of camera B). The three USB-C plugs leave at the left edge. The circuit did not change.
- Revision O has four camera ports (C and D are an optional section) and two radar expansion ports. The radar circuit is on daughterboards ([the radar expansion ports](docs/radar-expansion-header.md)). The K-LC2 daughterboard is issue #314: [its KiCad project](radar-daughterboard-klc2/) (a design, not built).
- Revision O keeps all the controller pins of revision N. The present firmware does not use the new pins.
- The enclosure of version 1 is for revision N. Revision O does not fit it. Revision O needs a new camera bar (issue #321); on that bar it mounts the right way up.
- [The board README](timing-strobe-board/README.md), section "The board (rev O)", gives the design decisions, the checks and the cost.

Revision N:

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
The owner has a board of revision N. It is in use with two cameras since 27 December 2026. Some values are measured (issues #502 and #506). No person measured the radiation of the emitters.
Read [section 11 of the hardware design](docs/hardware-design.md#11-items-that-are-open) before you order more boards or apply power to a board.

## Contents

| Folder or file | Contents |
| --- | --- |
| [docs/specifications.md](docs/specifications.md) | Specifications of the board |
| [docs/hardware-design.md](docs/hardware-design.md) | How the board operates, test points, manufacture, procedures |
| [docs/bom.md](docs/bom.md) | Bill of materials |
| [docs/radar-expansion-header.md](docs/radar-expansion-header.md) | Revision O: the two radar expansion ports |
| [docs/assembly-guide-rev-O.md](docs/assembly-guide-rev-O.md) | Revision O: assembly by hand |
| [timing-strobe-board/](timing-strobe-board/) | KiCad project, revision O: schematic, board with 2 layers, symbol library, footprint library |
| [radar-daughterboard-klc2/](radar-daughterboard-klc2/) | KiCad project of the K-LC2 radar daughterboard for the radar ports of revision O (issue #314): schematic, board with 2 layers, manufacture files, kit list |
| [timing-strobe-board/fab/rev-O/](timing-strobe-board/fab/rev-O/) | Revision O: Gerber and drill files for the bare board and the stencil, kit parts list with LCSC numbers |
| [timing-strobe-board/fab/rev-N/](timing-strobe-board/fab/rev-N/) | Revision N (ordered): files for manufacture: Gerber files, drill files, assembly parts list, placement file. Do not use the folder `fab/rev-M/`: its placement file is incorrect. |
| [timing-strobe-board/docs/](timing-strobe-board/docs/) | Schematic as a PDF file, images of the board, parts list, design reviews of revision N and revision M with the reports of the reviewers, design review of revision F |
| [timing-strobe-board/generator/](timing-strobe-board/generator/) | Python scripts that make the schematic and the board |
| [timing-strobe-board/archive/](timing-strobe-board/archive/) | Revision F (2 layers) to revision N, for reference. Revision N (`archive/rev-N/`) is the revision that the owner has. |
| [timing-strobe-board/README.md](timing-strobe-board/README.md) | Engineering record of the board. This file is not in Simplified Technical English. |
| [calibration-target/](calibration-target/) | Print files for the flat target of the camera calibration: a ChArUco board for white and black filament, with the pattern on the bottom face or on the top face. |
| [calibration-target-holder/](calibration-target-holder/) | Print file for a foot that holds the camera calibration target at 10 degrees from the vertical. No person printed the foot at this time. |
| [enclosure/](enclosure/) | Print files for the enclosure, version 1: an open frame that holds the board and the two cameras. The owner printed camera bar revision 2. The enclosure README has no record of a print of camera bar revision 3 and tower revision 2. |
| [filter-cap/](filter-cap/) | Print files for the cap that holds the 850 nm filter in front of the camera lens. No person printed the cap at this time. |
| [ball-marking-jig/](ball-marking-jig/) | Print files for a jig that goes around a golf ball. You use it to put the dots of pattern A1 on the ball with a paint marker. The owner printed the two halves and clips. No person printed the present clip (with the guides). |
| [calibration-fixture/](calibration-fixture/) | Print files for the calibration fixture: one part that holds four golf balls at known positions for the session calibration. |

Revision O was made with KiCad 10. Open it in KiCad 10. The archived revisions are in the KiCad 7 format.

[The system overview](../docs/system-overview.md) shows how the board operates with the other parts of the system.
[Getting started](../docs/getting-started.md) gives the sequence of the work. [What works today](../docs/what-works-today.md) gives the status of each function. [Troubleshooting](../docs/troubleshooting.md) helps you when a step fails.

The enclosure of version 1 has no front cover. A front cover is not designed at this time.

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. READ [THE SAFETY DOCUMENT](../docs/safety.md) BEFORE YOU APPLY POWER TO THE BOARD.**

**WARNING: IF A FAILURE KEEPS THE EMITTERS ON, THE RADIATION CAN BE DANGEROUS TO THE EYES AT A DISTANCE OF LESS THAN 77 MM FROM THE EMITTERS.**

This failure is not probable. But you must include it when you select the position of the board: put it where the eyes of persons and animals stay 100 mm or more from the emitters ([safety document](../docs/safety.md), section 2). At 77 mm, the radiation of this failure is at the limit.

## Material from other sources

The schematic and the board contain symbols and footprints from the KiCad libraries.
The letters of the FlopShot name on the board come from the Montserrat font (SIL Open Font License). Revision O uses a copy of the finished shapes from the board of revision N (`timing-strobe-board/generator/art/flopshot-logo.json`); `timing-strobe-board/generator/brand.py` is the original source.

