# Versions that operate together

This document tells which versions of the capture app, the controller firmware, the controller link protocol and the file formats operate together.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.

## 1. The table

The newest app version is the first row. A row gives the values of the repository at the commit of that app version.

| App | Firmware | Protocol | Protocols that the app accepts | Shot record format | Analysis result format | Image label format | Data set export format |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 0.1.0 (not released yet) | 0.16.0 | 11 | 2 to 11 | 3 | 1 | 1 | 2 |

| Column | Source in the code |
| --- | --- |
| App | `__version__` in `software/host/src/flopshot/__init__.py`, without the part `.devN` |
| Firmware | `FW_VERSION` in `software/firmware/main/main.c` |
| Protocol | `LINK_PROTO` in `software/firmware/main/link_fmt.h`. The simulated controller has the same version (`PROTO` in `flopshot/sim/controller.py`). |
| Protocols that the app accepts | `SUPPORTED_PROTOCOLS` in `flopshot/firmware/update.py`: the lowest protocol of the link client, to the highest protocol that the app knows |
| Shot record format | `RECORD_FORMAT_VERSION` in `flopshot/storage/model.py`: the newest version of `shot.json` that the app writes and reads. `shot.json` has version 3 only if an image file needs a turn (`file_rotation`), version 2 with a stream window, else version 1. `calibration.json` has version 2 with such an image file (`CALIBRATION_FORMAT_VERSION`), else 1. `session.json`, `missed.json` and `labels.json` have version 1 (`FORMAT_VERSION`) ([the shot record format](shot-record-format.md), sections 5.1, 5.4 and 5.7) |
| Analysis result format | `ANALYSIS_FORMAT_VERSION` in `flopshot/storage/results.py`: `analysis.json` |
| Image label format | `FORMAT_VERSION` in `flopshot/storage/annotations.py`: `annotations.json` |
| Data set export format | `EXPORT_FORMAT_VERSION` in `flopshot/dataset/export.py`: the newest version. `export.json` has version 2 only if an image file needs a turn (`file_rotation`), else 1 ([the data set export](dataset-export.md)) |

## 2. Which firmware the app accepts

The app examines the protocol version in the `hello` record of the controller. It does not examine the firmware version.

| Firmware | Protocol | What the app does |
| --- | --- | --- |
| 0.1.0, 0.2.0 | none (no `hello` record) | It cannot connect. |
| 0.3.0 | 1 | It refuses the controller and tells the user to load the firmware again. Only the tools `flopshot-link-check` and `flopshot-firmware-update` talk to it. |
| 0.4.0 | 2 | It accepts the controller. The tee watcher is off: it needs protocol version 3. |
| 0.5.0 | 3 | It accepts the controller. |
| 0.6.0, 0.6.1 | 4 | It accepts the controller. |
| 0.7.0 | 5 | It accepts the controller. The controller has no calibration frames: they need protocol version 6. |
| 0.8.0 | 6 | It accepts the controller. The app does not know the health of the controller: it needs protocol version 7. |
| 0.9.0, 0.10.0, 0.11.0 | 7 | It accepts the controller. The controller has no club flashes: they need protocol version 8. |
| 0.12.0 | 8 | It accepts the controller. The controller does not have `club_auto` and `impact_margin_us`: they need protocol version 9. |
| 0.13.0 | 9 | It accepts the controller. The controller does not have the radar curve (`club_auto` 2), `impact_offset_mm` and `mic_early_us`: they need protocol version 10. |
| 0.14.0 | 10 | It accepts the controller. The controller takes `impact_offset_mm` only while the strobe is not armed: to change it between two shots of an arm needs protocol version 11. |
| 0.15.0, 0.15.1 | 11 | It accepts the controller. The controller does not take a negative `impact_offset_mm`: it needs firmware 0.16.0. |
| 0.16.0 | 11 | It accepts the controller. An app from before 0.16.0 also accepts it, but it does not learn a negative `impact_offset_mm`. |
| A later firmware | 12 or more | The app refuses the connection (issue #429). It tells the user to update the app, or to load a firmware that the app knows. It closes the port and does not open it again until the user tells it to connect again. The firmware update still operates, but it does not accept a protocol version that it does not know as a good result. The tool `flopshot-link-check` also talks to this firmware. |

[The controller link](controller-link.md) gives the records and the commands of each protocol version.

## 3. Rules

- The first row is the version of the current `main`. It has the text `(not released yet)` until its release.
- A pull request that changes one of the versions of the table changes the first row in the same pull request. It does not change the row of a released version.
- A new firmware or protocol version also gets its place in the table of section 2.
- A release of the app removes the text `(not released yet)`. The pull request that sets the next development version adds a new first row for it. [The README of the capture app](../host/README.md), section "How to make a release", gives all the steps.
- The test `software/host/tests/test_release.py` compares the first row with the code. It fails when they are different.
