# FlopShot software overview

## 1. About this document

This document gives the plan for the software portion of FlopShot.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.
[The system overview](../../docs/system-overview.md) shows how the software and the hardware operate together.

## 2. Status

The controller firmware exists at version 0.13.0, with protocol version 9 of [the controller link](controller-link.md) (section 14). It operates on the timing and strobe board of revision N (issues #37 and #546). [The firmware README](../firmware/README.md) gives the status.
The computer software is the capture app. [The capture app design](capture-app-design.md) gives its design and its status. The capture app records the shots of a session with the simulated controller or with the controller board. The owner used it with the board and the two cameras on 29 December 2026 (issue #546). The link check tool (`flopshot-link-check`) ran on 12 December 2026 with the controller board alone (firmware 0.6.0) and on 26 December 2026 with the board (firmware 0.9.0, issue #37): it gave no error. The app has the main window, the arm functions and the shot browser. It has the tee watcher: it finds the ball on the tee in the camera frames before the shot, then opens the ball gate of the firmware. [The capture app design](capture-app-design.md), sections 7.3, 9.2 and 18, gives the tee watcher. It calculates the shot data of each shot after the capture (the live analysis) and can send it to OpenGolfSim. [The capture app README](../host/README.md) gives the status.
The vision software (the analysis) and the OpenGolfSim output are on the main branch. All the accuracy numbers of the analysis are calculations on synthetic images. No real shot gave a ball speed at this time (issues #523 and #562). [The vision plan](vision-plan.md) gives their design outline and their milestones.
This document gives the functions that the software must have.

## 3. Parts of the software

| Part | Operates on | Folder | Function |
| --- | --- | --- | --- |
| Controller firmware | ESP32-S3 controller board on the timing and strobe board | [software/firmware/](../firmware/) | Gets the trigger. Controls the cameras and the strobe. Reads the radar. |
| Computer software | Computer with the two cameras | [software/host/](../host/) | Gets the images. Calculates the shot data. Sends the shot data to the simulator software. |

The computer software has these packages (Python package `flopshot`):

| Package | Function | Status |
| --- | --- | --- |
| Capture app (`flopshot.link`, `flopshot.cameras`, `flopshot.core`, `flopshot.storage`, `flopshot.ui`, `flopshot.runner`, `flopshot.sim`, `flopshot.dataset`, `flopshot.teewatch`, `flopshot.firmware`) | Records the shots and shows if each capture was successful. Shot browser, statistics and data set export. Tee watcher. Firmware update. | Exists. [The capture app design](capture-app-design.md). |
| Analysis (`flopshot.analysis`) | Gets each completed record and calculates the shot data. Writes the analysis result (`analysis.json`) in the record folder. Does not change the raw files. | Exists. Examined only on synthetic images. [The vision plan](vision-plan.md), section 4. Design: [the vision design](vision-design.md) and [the vision frames](vision-frames.md). Result format: [the shot record format](shot-record-format.md#12-analysis-result-analysisjson), section 12. |
| Calibration (`flopshot.calibration`) | The camera calibration (command `flopshot-calibrate`) and the session calibration with the calibration fixture. | Exists. [The camera calibration](calibration.md). |
| Outputs (`flopshot.output`) | Get the shot data of the analysis result. The first output is the OpenGolfSim output. | Exists. [The OpenGolfSim output](opengolfsim-output.md). |
| Vision tools (`flopshot.synth`, `flopshot.benchmark`, `flopshot.labelling`, `flopshot.vlm`) | Synthetic sessions, the benchmarks, the image labels and the VLM labeller. | Exist. [The capture app README](../host/README.md). |
| Test tools (`flopshot.triage`, `flopshot.radarbench`) | The triage report of a recorded session (command `flopshot-triage`). The test bench of the club detectors of the firmware (command `flopshot-radar-bench`). | Exist. [The triage report](triage-report.md). [The radar test bench](radar-detector-bench.md). |

The analysis and the outputs are the "record consumers" of [the capture app design](capture-app-design.md), section 16.

The simulator software is OpenGolfSim.
OpenGolfSim is not a part of this repository.

## 4. Controller firmware

The controller firmware must do these functions:

- Obey the rules in [the hardware interface document](hardware-interface.md).
- Keep the strobe safe. Set ARM to high only while the system waits for a shot.
- Find the club before the impact with the side radar. This is the first trigger.
- Get the time of the impact from the microphone.
- Use the microphone as the second trigger if the side radar does not find the club.
- Send the trigger command to the cameras.
- Command the strobe to flash at accurate times after the trigger.
- Record the times of the club detection, the impact and each flash for the computer software.
- Read the data of the side radar and send it to the computer for each shot.
- Measure the bank voltage.
- Send the data of each shot to the computer through USB.
- Get the settings from the computer through USB.
- Make watch frames and watch flashes while the system waits for a ball. With the ball gate on, start a shot only while the gate is open.
- Make calibration frames for the camera calibration and the session calibration.
- Give club flashes before the impact, if the settings switch them on.
- Send the data of the last seconds on request (a missed shot).

Decisions that are made:

- The development framework for the ESP32-S3: ESP-IDF.
- The format of the messages on the USB link: [the controller link document](controller-link.md).
- The method to find the club in the radar data: the detector v1 (a speed band and the direction of the movement). It is the default from firmware 0.11.0 ([the firmware README](../firmware/README.md#the-club-detector)).

Decisions that are open:

- The number of flashes for each shot and the time between them.
- The settings of the club flashes and of the wait for the microphone in a session (issue #546).

## 5. Computer software

The computer software must do these functions:

- Get the images from the two cameras through USB.
- Get the times of the flashes from the controller firmware.
- Find the ball in each image.
- Calculate the position of the ball in three dimensions from the two cameras.
- Calculate the speed and the two launch angles of the ball.
- Find the club in the images and calculate the speed of the club before the impact.
- Calculate the speed of the club and the speed of the ball from the radar data.
- Compare the values from the images with the values from the side radar.
- Give an estimated spin rate from a model until the milestone Vision 8 measures the spin (task V4-T8, issue #150). The estimated value is never a measured value.
- Calculate the measured spin of the ball (milestone Vision 8). At this time the analysis measures the spin of a marked ball, examined only on synthetic images.
- Send the shot data to OpenGolfSim.
- Do the calibration of the two cameras.
- Do the session calibration with the calibration fixture at the start of each session.
- Measure the analysis against synthetic shots with known shot data. The command `flopshot-synth` makes synthetic sessions. The command `flopshot-benchmark` compares the analysis with the truth and writes a report. [The README of the computer software](../host/README.md) gives the commands and their options.

Decisions that are made (see [the capture app design](capture-app-design.md), section 4):

- The programming language: Python. The vision library: OpenCV.
- The operating system of the computer: Windows.

Decisions that are made (see [the vision plan](vision-plan.md), section 3 and section 4):

- The method to send the shot data to OpenGolfSim: the Developer API of OpenGolfSim, on TCP port 3111. Each message is one JSON object on one line. The `shot` message has no field for the speed of the club.
- The method of calibration: a camera calibration one time with a printed flat target, and a session calibration at the start of each session with the calibration fixture.
- The method to measure the spin: balls with a known pattern first.
- The types of shot: full swings and chips. Right-handed players only at this time. The unit is 0.5 m to 0.7 m from the ball (owner decision of 8 December 2026). The session calibration permits 0.50 m to 0.78 m (issue #693). The calibration fixture has a spirit level.

Decisions that are open:

- The measured spin of balls without a pattern.

## 6. Sequence of the work

The first board operates (issue #37), and the code of steps 2 to 5 is on the main branch. The measurements on the hardware continue ([the bench test checklist](../../docs/bench-test-checklist.md)).

1. Make a first board and do the measurements in [section 11 of the hardware design](../../hardware/docs/hardware-design.md#11-items-that-are-open).
2. Write controller firmware that can flash the strobe and trigger the cameras safely.
3. Write computer software that can record the images of a ball.
4. Add the calculation of the shot data. [The vision plan](vision-plan.md) gives the milestones Vision 1 to Vision 12.
5. Add the OpenGolfSim output. The milestone "OpenGolfSim plugin: shot output" gives the tasks.
