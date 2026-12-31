# FlopShot

FlopShot is a launch monitor for an indoor golf simulator that you can make yourself.
A launch monitor measures the movement of the golf ball immediately after the club hits it.
The simulator software uses these measurements to show the flight of the ball.

## How it operates

Two cameras and an infrared strobe record the ball immediately after the impact.
A controller gets a signal from a trigger sensor and commands the cameras and the strobe.
A computer finds the ball in the images and calculates the speed and the direction of the ball.
The computer sends this data to the simulator software (OpenGolfSim).

```mermaid
flowchart LR
    T[Trigger sensors] --> C[Controller firmware]
    C -->|flash command| S[Strobe]
    C -->|trigger command| K[Two cameras]
    K -->|images| H[Computer software]
    C -->|flash times| H
    H -->|shot data| O[OpenGolfSim]
```

[The system overview](docs/system-overview.md) gives the full sequence and the parts of the system.

## Make a unit

[The getting started guide](docs/getting-started.md) gives the sequence for a builder, from the purchase of the parts to the first shot.

## Structure of the repository

FlopShot has a hardware portion and a software portion.
Each portion has its own folder, its own README file and its own documents.

| Folder | Contents |
| --- | --- |
| [docs/](docs/) | Documents for the full system |
| [hardware/](hardware/) | The electronics of the launch monitor and the hardware documents |
| [software/](software/) | The controller firmware, the computer software and the software documents |

## Status

| Portion | Status |
| --- | --- |
| Full system | The plan and the requirements are written. A first unit operates on the bench: a board of revision N, two cameras and the capture app. No real shot gave a ball speed at this time (issue #562). |
| Hardware | The owner ordered the first boards (revision N) on 6 December 2026. A board operates on the bench since 26 December 2026 (issue #37). Revision O is a new design for assembly by hand (17 December 2026). See [hardware/](hardware/). |
| Software | The controller firmware exists at version 0.13.0. It operates on the timing and strobe board of revision N (issues #37 and #546). The capture app records the shots and has the tee watcher. It calculates the shot data of each shot after the capture (the live analysis) and can send it to OpenGolfSim. The accuracy of the analysis was examined only on synthetic images. The app recorded the first real shots on 29 December 2026 (issue #546), but the analysis gave no ball speed for them (issue #562). [software/docs/vision-plan.md](software/docs/vision-plan.md) gives the milestones of the vision software. See [software/](software/). |

## Documents

| Subject | Document | Contents |
| --- | --- | --- |
| Full system | [docs/getting-started.md](docs/getting-started.md) | Guide for a builder, in sequence: buy, print, solder, write the firmware, install the app, calibrate, connect OpenGolfSim, first shot |
| Full system | [docs/system-bom.md](docs/system-bom.md) | The parts of the system that are not on the board |
| Full system | [docs/what-works-today.md](docs/what-works-today.md) | The functions that work at this time, with the evidence |
| Full system | [docs/troubleshooting.md](docs/troubleshooting.md) | Symptom, cause, action |
| Full system | [docs/bench-test-checklist.md](docs/bench-test-checklist.md) | The measurements that wait for a session at the bench, in groups, each with its issue |
| Full system | [docs/unit-v2-test-plan.md](docs/unit-v2-test-plan.md) | Test plan of the unit with enclosure version 2 (design, not built, issue #621) |
| Full system | [docs/system-overview.md](docs/system-overview.md) | Purpose, portions, parts, sequence of operation, interfaces |
| Full system | [docs/critical-path.md](docs/critical-path.md) | Sequence of the work from the present condition to a shot in the simulator software |
| Full system | [docs/safety.md](docs/safety.md) | Hazards |
| Full system | [docs/glossary.md](docs/glossary.md) | Technical names |
| Hardware | [hardware/README.md](hardware/README.md) | Contents and status of the hardware portion |
| Full system | [CONTRIBUTING.md](CONTRIBUTING.md) | How to contribute: set-up, tests, issues, safety rules |
| Software | [software/README.md](software/README.md) | Contents and status of the software portion |
| Software | [software/docs/vision-plan.md](software/docs/vision-plan.md) | Plan for the vision software and the OpenGolfSim output: milestones Vision 1 to Vision 12 |

The documents obey the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine them.

## Safety

**WARNING: THE SYSTEM USES AN INFRARED STROBE THAT YOU CANNOT SEE. READ [THE SAFETY DOCUMENT](docs/safety.md) BEFORE YOU ASSEMBLE OR OPERATE THE SYSTEM.**

**WARNING: IF A FAILURE KEEPS THE INFRARED EMITTERS ON, THE RADIATION CAN BE DANGEROUS TO THE EYES AT A DISTANCE OF LESS THAN 77 MM FROM THE EMITTERS.**

**WARNING: KEEP A DISTANCE OF 100 MM OR MORE BETWEEN THE EMITTERS AND THE EYES OF PERSONS AND ANIMALS.**

- This failure is not probable. But you must include it when you select the position of the system.
- The rule is 100 mm or more ([safety document, section 2](docs/safety.md#2-infrared-radiation)). The distance of 77 mm is the limit in the failure condition. It is not the distance to use.
- Put the system where the eyes of persons and animals cannot come nearer than 100 mm to the emitters. Think of children and pets.
- You cannot see the radiation. A red lamp on the board ("IR ON") gives a continuous light in this condition. Disconnect the USB-C power supply if you see it.
- [The safety document](docs/safety.md) gives the causes of this failure and the exposure values.

## License

The file [LICENSE](LICENSE) gives the license of this repository (GNU General Public License, version 3).
