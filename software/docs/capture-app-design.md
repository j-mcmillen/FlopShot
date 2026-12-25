# FlopShot capture app: design

## 1. About this document

This document gives the design of the capture app. The capture app is the program on the capture computer. It records the shots and shows if each capture was successful.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.

Issue #20 is the record of this design. The first comment of issue #20 gives the decisions of the owner.

Related documents:

| Document | Contents |
| --- | --- |
| [Shot record format](shot-record-format.md) | How the app stores the shots on the disk |
| [Controller link](controller-link.md) | The records and the commands between the controller and the app. Section 7 is protocol version 2. Section 8 is protocol version 3 (the tee watcher). Section 9 is protocol version 4 (the microphone blank). |
| [Hardware interface](hardware-interface.md) | The controller pins and the strobe rules |
| [Critical path](../../docs/critical-path.md) | Stage 3 gives the targets of the capture |

## 2. Status

**Status: the code exists (24 December 2026).** The capture app is in `software/host`: the code of milestones 1 to 4 and 6 is on the main branch. These functions are also on the main branch:

- the tee watcher (issues #53 and #54, section 7.3);
- the live analysis: it calculates the shot data of each shot after the capture (issue #90, section 16.1). The main window and the shot browser show the shot data. It does not use the camera calibration and the session calibration of a real session yet (issue #411, section 16.1);
- the OpenGolfSim output (section 10.2);
- the calibration window, with the session calibration and the camera calibration (section 10.2);
- the shot browser, with the labelling view, the image labels from the detector, the VLM labels and the review queue (section 10.2);
- the firmware update (section 10.2).

All tests use the simulated controller and the test cameras. No person operated the app with the board or with the real cameras: that is milestone 5. Some tools ran with hardware. On 12 December 2026, the firmware update tool loaded firmware 0.6.0 on the controller board, and the link check tool ran one time with the controller board alone ([firmware README](../firmware/README.md), section "First run on hardware"). The camera probe ran with the two real cameras on 11 December 2026, but it got no real frame: it set the flag of Focus that stops the frames of these cameras. On 12 December 2026, only its list of the cameras (`--list`) ran. Thus the measurements of the full probe are not available (issue #26).
This document changes with the code. A change of the design goes through a pull request with a review.

## 3. Scope

The capture app has two jobs at this time:

1. Record a data set of shots: the images of the two cameras, the radar data and the times from the controller.
2. Help the user to adjust the hardware until the capture is reliable (critical path, stage 3).

The capture app calculates the shot data of each shot after the capture (the live analysis, Vision 5, issue #90, section 16.1). The same analysis exists as a separate command (`flopshot-analyse`, Vision 4): it adds the shot data to the records of a recorded session.

The capture app becomes the main FlopShot program later. The shot calculation in the app exists as the live analysis (section 16.1). The link to OpenGolfSim exists (section 10.2); it sends the result of the live analysis of each shot. Section 16 tells how the design lets these functions connect without a rewrite.

## 4. Decisions

| Subject | Decision | Reason |
| --- | --- | --- |
| Operating system | Windows 10 or Windows 11, 64-bit | The capture computer uses Windows. The two developers use Windows. |
| Language | Python 3.13 | The shot calculation and the model training use Python. One language for all the computer software. From Python 3.13, `time.time()` on Windows uses the precise system clock (better than 1 us). Before 3.13, the resolution was approximately 15.6 ms. |
| User interface | Qt, with PySide6 | A desktop toolkit that is stable on Windows. LGPL licence. |
| Plots | pyqtgraph | Fast plots of the radar data in Qt |
| Cameras | OpenCV (opencv-python), behind an interface | The usual library for UVC cameras. The interface lets a different camera layer replace it if the camera probe (issue #26) finds a problem. |
| Controller | pyserial | Serial port library |
| Arrays and files | numpy | Radar data and `.npy` files |
| Project tools | uv (environment and lock file), ruff (lint and format), pytest (tests) | Fast and simple. One lock file gives the same versions on the two computers. |
| Folder | `software/host/` | [The software overview](software-overview.md) gives this folder for the computer software. |
| Package name | `flopshot` | |
| Storage | Local disk of the capture computer | Owner decision |

## 5. Architecture

The core of the app does not use Qt. Thus the tests can run the core without a window, and a later version can run the core without a window.

```mermaid
flowchart LR
    CTRL[Controller<br/>USB serial] <--> LINK[Link]
    CAMA[Camera A] --> CA[Camera service A]
    CAMB[Camera B] --> CB[Camera service B]
    LINK -- records --> CORE
    CA -- frames --> CORE
    CB -- frames --> CORE
    CORE[Core<br/>assembler, checks,<br/>session, arm manager] -- records to write --> STORE[Storage writer]
    STORE --> DISK[(Data root)]
    CORE -- events --> UI[User interface<br/>Qt]
    UI -- user commands --> CORE
    CORE -- commands --> LINK
    CORE -. written shot records .-> ANA[Live analysis:<br/>shot calculation<br/>(section 16.1)]
    ANA -. results .-> OUT[Outputs:<br/>OpenGolfSim<br/>(section 10.2)]
```

| Part | Function |
| --- | --- |
| Link | Reads the lines from the controller. Converts the `@` records to objects. Sends the commands with a request number and waits for the `ack` record. Measures the relation of the clocks. Finds a restart of the controller (section 7.2). Connects again if the port disappears. Writes all received and sent lines to `link.log`. Releases the port for the firmware update: it closes the port and does not open it or send a line until the core takes the port back; then it opens the port again and does the handshake again (`release_port`, `resume_port`, section 10.2). |
| Camera service | One for each camera. Opens the camera, sets the mode (trigger or stream) and the exposure. Receives the frames and gives each frame a computer time. Keeps the recent frames in a ring: 5 s in trigger mode, 4 s in stream mode. The maximum memory for the frames is 256 MiB for each camera. With frames of 1 MB at 120 fps, this limit makes the stream-mode time 2.18 s. |
| Core | One thread with one input queue. It receives the records, the frames, the user commands and a timer. It joins each shot (section 7), does the checks (section 13), keeps the session and the labels (section 8), and controls the arm (section 9). The requests that wait for an acknowledgement go in job threads: `stop` has a job thread of its own (section 9.1). |
| Storage writer | Writes the records to the disk in the shot record format. It encodes the images. It writes each record into a `.partial` folder, then renames it. |
| User interface | The windows (section 10). It shows the events of the core and sends the user commands to the core. It does no capture work. |
| Simulated controller | A program that operates as the controller (issue #25). The tests and the developers use it when no hardware is available. |

The real cameras operate in stream mode by default. The option `--camera-mode trigger` of `flopshot` and `flopshot-record` opens them in trigger mode: then the controller triggers each frame. Use it only with cameras that have the hardware trigger (camera probe, issue #26). Only trigger mode gives the watch frames and the watch flashes of the tee watcher (section 7.3). Stream mode has no watch frames and no watch flashes. The simulator (`--sim`) always uses its test cameras in trigger mode.

The start of `flopshot` (issue #422, `flopshot/ui/connection.py`, `flopshot/ui/connection_page.py`, `run_app` in `flopshot/ui/app.py`):

- With `--sim`, `--port` or `--tcp`, the app uses that controller. It shows no connection page and does not change the stored connection.
- Without these options, the app shows the connection page (section 10.2) with the stored connection selected. The app stores the selection of the user, then opens the main window. If the user closes the page, or pushes Ctrl+C in the console while the page is open, the app ends with exit status 0: no window opens and no session starts. If the stored connection is damaged, the app writes a warning in the log and shows the page without a stored connection.
- `--camera-a`, `--camera-b`, `--camera-mode` and `--no-cameras` have priority over the selection of the page, for this run only. The page shows these options as fixed fields (section 10.2). The app stores the selection of the page, not these options. After it applied the options to the selection, the app examines the result again: camera A and camera B must not be the same device. If there is a fault, the app shows a text and ends with exit status 1: it stores nothing and no session starts.
- The lists of the serial ports and of the cameras come from the system. To make them, the app opens no port and no camera. The page opens the cameras only while the user shows the live images (section 10.2), and it closes them before the main window opens.
- The app does not arm at the start (section 9): the page sends nothing to the controller, and the start of a session sends no arm command.

The stored connection is in the preference store (on Windows the file `%APPDATA%\FlopShot\capture.ini`):

| Key | Value |
| --- | --- |
| `connection/controller` | `sim`, `serial` or `tcp`. No key: nothing is stored. |
| `connection/port` | The name of the serial port, for example `COM5` |
| `connection/port_usb_id` | The USB numbers of that port at the time of the save, for example `303A:1001`, or empty. If the port has other USB numbers later, the page can give a warning: possibly a different device has the name of the port. |
| `connection/tcp` | `HOST:PORT` |
| `connection/camera_a`, `connection/camera_b` | The serial number or the path of the camera (a valid text for `--camera-a`), or empty: the camera comes from the order of the list |
| `connection/camera_a_kind`, `connection/camera_b_kind` | `usb-serial` or `usb-path`, or empty |
| `connection/camera_mode` | `stream` or `trigger` |

The real cameras (OpenCV camera layer, `flopshot/cameras/opencv_layer.py`; status 11 December 2026):

- Camera models. The camera selects the stream mode or the trigger mode with the flag (Auto or Manual) of the UVC control "Focus". The meaning of the flag is a property of the camera model. One table (`flopshot/cameras/models.py`) gives it by the USB VID:PID: 32E4:9281 (U20CAM-9281M), stream mode = Focus Auto (datasheet); 0C45:636D (the cameras of the owner, name "USB Camera"), stream mode = Focus Manual (measured on 11 December 2026; that Focus Auto is the trigger mode is not proven with a trigger signal). Each part of the layer that sets or checks the mode uses this table: the mode change, the check of the trigger mode, the liveness check, the close and the restore at the end of the program (atexit). The layer refuses a camera of an unknown model: its message names the VID:PID. The option `--camera-stream-focus auto|manual` gives the meaning for such a camera only. For a camera of a known model the table applies: the same value as the table is accepted, another value is refused before the layer opens the camera (the message gives the model, the value of the table and the given value). The camera probe can measure the meaning (host README, "Camera models"). Without the device enumeration (DirectShow on Windows) the layer does not know the VID:PID: then each camera is of an unknown model and needs the option.
- Safety property: the software sets the stream mode again when it ends, so that other programs get frames. What holds exactly: (1) `close()` sets the stream flag of the model whenever Focus does not have the confirmed stream flag, also after an error, a failed change to the stream mode or Ctrl+C (the app closes the cameras in its end). (2) If the program ends without `close()` (Python ends normally, for example after an exception that was not caught), an atexit hook sets the stream flag on each open camera through the device controls (DirectShow). Not covered: an end of the process without the atexit hooks (the process is killed, a crash of Python or of a driver, a power loss); a camera without device access (no DirectShow device: the atexit hook cannot set the flag); a camera that is disconnected at that time. After such an end, a camera can stay in trigger mode: disconnect it and connect it again, or set the stream flag of "Focus" in AMCap (host README, "Camera probe").
- Backend. The default is DirectShow (CAP_DSHOW) on Windows. Media Foundation (CAP_MSMF) gave no frames from the 0C45:636D cameras (error -1072873821); it stays selectable in the code (`OpenCvConfig(backend="MSMF")`). DirectShow converts each frame to BGR; the layer makes 8-bit grey from it and records the conversion in `pixels` (shot record format, section 5.4).
- Empty frames. A DirectShow read of a 0C45:636D camera that gets no frame waits about 1 s (measured 999.3 ms to 1001.2 ms on 11 December 2026; a real frame takes 8 ms to 100 ms) and then gives a frame. In the 1280 x 800 modes this frame has all pixels 0. The layer (and the probe) count a frame as empty only when all pixels are 0 and the read took 0.8 s or more (`EMPTY_READ_MIN_S`, `probe/reader.py`). An empty frame is a failed read that waited (normal in trigger mode). A dark real frame (all pixels 0, a fast read) is a frame: it is used, also in trigger mode, and it does not count to a disconnect. In stream mode 5 failed reads in a row are a disconnect. Limit: in the 640 x 480 and 640 x 400 modes the read after 1 s gives the old image data (not all 0). The rule does not find such a frame: the layer uses it as a frame. The default mode (YUY2 1280 x 800, 10 fps) is not affected.
- Trigger mode check. After the change to the trigger flag, the layer reads the camera for 1.2 s. If the frames do not stop (more frames than the guard rate of 5 fps plus the watch rate of the tee watcher), the camera did not take the trigger mode: the layer sets the stream flag again and reports "not verified". The frames that the check reads are given later by `read()`. Measured on 11 December 2026 with the two 0C45:636D cameras: in YUY2 1280 x 800 10 fps and MJPG 1280 x 800 30 fps the frames stopped each time; in MJPG 1280 x 800 at 60 and 120 fps they often went on with Focus Auto. The device call (DirectShow `IAMCameraControl`) stopped them more often than the OpenCV call, thus the layer uses the device call first.
- Settings of a camera: `focus_flag` (the raw flag of Focus, "Auto" or "Manual") and `focus_stream` (true: the flag is the stream flag of the model). The old key `focus_auto` is not written.
- Two cameras on one USB host controller. With the two 0C45:636D cameras on one controller, only MJPG 640 x 400 at 120 fps gave frames from both cameras at the same time (measured on 11 December 2026). The 1280 x 800 modes (MJPG 120, 60 and 30 fps, YUY2 10 fps), 1280 x 720 and 800 x 600 did not: the second camera did not open, or did not take the mode. The layer error then names the probable cause (the USB bandwidth) and what to do (separate USB host controllers, or a smaller mode). The probe shows the largest mode that gives frames from both cameras. The default mode is not changed; the app has no option for the video mode at this time.
- Rotation. Each camera has the setting `rotation`, 0 or 180 degrees (default 0). The layer turns each frame directly after it made the frame. Thus the preview, the records, the tee watcher and a later calibration use the same turned frame. The app keeps the value in its preference store (settings window, tab "Cameras"); `flopshot-record` has the options `--rotation-a` and `--rotation-b`. The records keep `rotation` in the camera settings. The tee zones and the reference sizes of the tee watcher are positions on the turned frame: after a change of the rotation, the user sets the zones again. The 0C45:636D cameras of the owner are mounted upside down: set 180 degrees for both one time in the Cameras tab. The app does not set it by the camera model (the mounting is a property of the enclosure).
- Exposure and the flash sequence (issue #222). Each frame must contain the full flash sequence of the controller:
  `min_exposure_us = flash_delay_us + (flash_count - 1) * flash_period_us + flash_width_us`
  (12 462 us for the default 8 flashes, 1750 us apart, with `flash_delay_us` 200 and `flash_width_us` 12). When `exposure_unit` is `log2 s` (DirectShow, Media Foundation: value `v` gives `2^v s`), the smallest integer control value that covers `min_exposure_us` is `ceil(log2(min_exposure_us / 1_000_000))` (`-6`, giving 15 625 us, for 12 462 us; `-8`, giving 3 906.25 us, for 3 flashes, 3 212 us). When controller settings become known or change (`get`, `ChangeSetting`, restart restore) or a camera connects, the core checks each connected camera with `exposure_unit` in `log2 s`. If its manual exposure is shorter than this minimum or `exposure_auto` is `true`, the core sets `{"exposure": min_log2}` (which switches automatic exposure off) and records the change in `events.jsonl` and `session.json`. A manual exposure at or longer than the minimum stays unchanged. If the camera refuses the change, readback stays below the minimum or with `exposure_auto` `true`, `exposure` cannot be read (`null`), or `exposure_unit` is unknown, the core shows one warning without looping and without blocking the arm (`Ready`). The core refuses a `SetCameraControls` command whose `log2 s` `exposure` is below the minimum (the whole command is refused with an error and `CameraStatus`, so controls stay consistent).

### 5.1 Clocks

- The app uses one clock for all times in the app: `time.perf_counter_ns()`. This clock does not jump when Windows adjusts the system time.
- At the start, the app records the UTC time and the `perf_counter_ns()` value together. It uses them to change each time to UTC for the files.
- The link measures the relation between the controller clock and the app clock (controller link, section 7.2) each 10 s. The core uses the newest measurement.

### 5.2 Sleep of the computer (issue #428)

A player gives no keyboard input for a long time, so the computer can go to sleep during a session. The module `flopshot.core.power` has two parts for this:

- **The request against the sleep** (`SleepBlock`). On Windows it calls `SetThreadExecutionState` with `ES_CONTINUOUS`, `ES_SYSTEM_REQUIRED` and `ES_DISPLAY_REQUIRED`. The app holds the request from the start of the session to its end and releases it on each exit path. The request is for one thread, so one own thread sets it, lives while it is held, and clears it. If the process ends with no release, Windows drops the request. The request is for the system and for the display (owner decision of 25 December 2026): a player looks at the picture of the simulator and gives no input for a long time, so the display stays on also. It does not prevent a sleep that the user starts (the lid, the power button, the menu). If the system refuses the request, the session continues and a warning tells the reason.
- **The wake watch** (`WakeWatch`). A thread makes a step each 1 s and compares the time between two steps on the monotonic clock and on the wall clock. If one of them shows more than 10 s, the computer probably slept, and the app asks for a new measurement of the clock relation of the controller. With a closed port the request does nothing: the next connect measures the relation. A large forward correction of the system time looks the same. The result is only one more measurement. The app also shows a warning with the length of the stop. The warning is only in the window: no file of the session tells it.

On Linux and macOS the app does not make a request. A message of the level "info" at each session start tells the user to switch the sleep off in the settings of the system (it is not a warning: it is not a fault of the session). The wake watch operates on each platform.

The session wiring (`CaptureApp`, `core/app.py`) holds the request as the last step of the session start, when all the parts run. It releases the request as the last step of the session end, after the last writes of the session and after the stop of the link and of the cameras, also when a step of the end failed or was interrupted. A start that fails releases it also. The wake watch starts after the request and stops before the link. In the process of the tests, each `CaptureApp` gets a simulated system call (`tests/conftest.py`). The runner processes that `tests/test_runner.py` starts make the real call on Windows; the request ends at the latest with the process.

After a sleep, the UTC anchor of section 5.1 does not change. On Windows `perf_counter_ns()` continues during the sleep, so the anchor stays correct, apart from the drift between the two clocks. On Linux it does not continue: after a sleep, the UTC times of the files are too early by the time of the sleep.

Not verified on Windows: that the request prevents the sleep, that a real sleep gives a call of the wake watch, and that `perf_counter_ns()` continues during the sleep (the documents of Windows tell it). Also not verified: if OpenGolfSim prevents the sleep already. The tests that examine the request and the wake use a simulated system call and simulated clocks.

## 6. Threads

| Thread | Work | Must not |
| --- | --- | --- |
| Link reader | Reads the serial port without stop. Converts the lines. Puts them in the core queue. | Wait for other threads. If the app does not read the port, the controller drops lines (controller link, section 2). |
| Camera A, camera B | Wait for frames. Keep them in the ring of the camera service. Put each trigger-mode frame in the core queue. Stream-mode frames stay in the ring only. | Encode or write images |
| Core | All decisions and all state. Takes the frames of each shot from the rings. | Write files, or do slow work |
| Storage writer | Encodes and writes the records. Writes all the files of the session that change during the session, except `link.log`. | Change the state |
| Tee watcher detector | Section 7.3. Finds the ball in the tee zones of the watch frames. All calls of the detector go through this one thread, in order. | Change the state |
| Ball gate commands | Section 9.2. Sends `ball present` and `ball absent`, so that `stop` never waits for their acknowledgement. | Send an arm command |
| Arm commands | Section 9.1. Sends the tee watcher settings before an arm and the arm commands. | Send `stop` |
| Stop command | Section 9.1. Sends only `stop`, at once. It does not wait for an arm job, for the tee watcher settings or for the acknowledgement of another command. | Send an arm command |
| Link commands | The other requests to the controller that wait for an acknowledgement (for example `get`, `set`, `dump`). | Send an arm command |
| Disk jobs | The check of the free disk space (section 16.1). | Change the state |
| Calibration jobs | The jobs of the calibration: the fixture solve and the checks of the presence and of the movement (section 16.1). A solve can take some seconds. The check of the free disk space does not wait for it. Writes the files of the session calibration. | Change the state |
| Live analysis | Section 16.1 (`core-live-analysis`). Reads the calibration that applies to each written shot record, and analyses the record. The warm-up of the spin step has a thread of its own (`core-spin-warm-up`). | Write files (the storage writer writes `analysis.json`) |
| OpenGolfSim output | The worker of the OpenGolfSim output ([OpenGolfSim output](opengolfsim-output.md), section 5). All network work of the output. | Block the core |
| Qt main thread | The windows | Capture work |

The threads exchange data through queues only. The core keeps all the state, so the state needs no locks. The rings of the camera services are the only exception: the camera thread adds frames, and the core finds and takes frames. Each ring has a lock.

The I/O path: all writes of the records, `labels.json`, `session.json` and `events.jsonl` go through the storage writer thread, in the order that the core gives them. The core puts each write in the queue of the writer. Thus a change of the labels of a record occurs after the record is on the disk. The link writes `link.log` in its own thread.

The state of the core has more than one part. Each part has one owner, a manager in its own module, and only the manager changes it: the arm (`core/arm.py`), the tee watcher flow (`core/tee.py`), the calibration (`core/calibration.py`), the missed-shot dump (`core/dumping.py`) and the camera controls (`core/controls.py`). All the managers run in the core thread. `CameraControls` keeps the last known settings of each camera, the changes that the camera service did not confirm yet, and the state of the automatic exposure. Each change has its own number. The camera service gives the controls of the change in its event, and the manager finds the change by these controls, not by its position. The camera service does the changes of one camera in their order. Thus the event of a change also ends the older changes of that camera that wait for an event: they can get none any more.

At the session end the core reads its queue in three steps: after the stop of the cameras (and during the wait for the live analysis), at the end of the OpenGolfSim output, and after the close of the job runners. One table (`_END_INPUTS` in `core/core.py`) tells for each type of input the last step that handles it. The core drops the other inputs. In these steps the core handles the results of the storage writer and of the live analysis only when the live analysis is on. Before the first step, when the controller is connected, there is a grace time after `stop` (`end_grace_s` in `core/config.py`): in it the core handles all types of input as usual, except a second `EndSession`. Section 16.1 gives the sequence of the session end.

The core gives its events to the user interface in the core thread. The user interface (and `flopshot-record`) must only put each event in a queue and return. A window or a console that waits must not stop the core.

## 7. Sequence of one shot

```mermaid
sequenceDiagram
    participant C as Controller
    participant K as Cameras
    participant A as App core
    participant S as Storage writer
    participant U as User interface
    C->>K: Camera trigger (pins)
    K->>A: Frame A, frame B (with computer time)
    C->>A: shot record
    C->>A: radar records, shot_det records
    C->>A: shot_end record
    A->>A: Match the frames, do the checks
    A->>S: Record to write
    A->>U: Verdict, images, radar
    S->>A: Record written
```

1. The controller triggers the two cameras. Each camera trigger gives one frame from each camera. The default is one camera trigger for each shot (shot record format, section 5.7). The camera service gives each frame a computer time when it arrives.
2. The controller sends the `shot` record, the `radar` records, the `shot_det` records and the `shot_end` record. The firmware sends them after the radar window ends (approximately 0.2 s to 0.5 s after the trigger with the default settings).
3. When the `shot` record arrives, the core changes each camera trigger time to app time with the relation of the clocks.
4. For each camera trigger and each camera, the core takes the first frame in the time window of the camera mode (table below) from the ring of the camera service. It starts when the `shot` record arrives. Then it tries again at each new frame and at each timer tick. The window uses the mode that the camera service has at that time. The window ends earlier at the next camera trigger, and at the earliest time of the next shot: the trigger plus `radar_post_ms` plus `lockout_ms` (the controller cannot trigger again before this time). The core uses each frame for one shot only. If a frame is not there yet, the core waits a maximum of 2 s after `shot_end` (first value).
5. When `shot_end` has arrived and each frame is there or missing, the core does the checks (section 13).
6. The core gives the record to the storage writer, then to the other record consumers (section 16). Then it sends the verdict to the user interface.

Time window for the frame, from the camera trigger (first values; milestone 5 and the camera probe, issue #26, tune them):

| Camera mode | Window | Reason |
| --- | --- | --- |
| Trigger | 20 ms before to 1000 ms after the trigger | The camera trigger starts the frame. |
| Stream | 0 ms to 1000 ms after the trigger | The frame that contains the flashes arrives after the trigger. |

In trigger mode, the frames that the core does not select stay in the camera service for 5 s. Then the core gives them to the storage writer as orphan frames (shot record format, section 6.4).

The setup preview (section 10.2) puts the cameras in stream mode. The matching of a shot uses the mode of the camera service. Thus, if the preview opens while a shot record is open, or less than 2 s after a trigger-mode frame (its `shot` record can still arrive), the core changes the mode after that record. The `stop` of the preview goes immediately.

In stream mode, the camera service keeps the frames for 4 s. With frames of 1 MB at 120 fps, the memory limit makes this time 2.18 s. Thus the core takes the frames when the `shot` record arrives, not at the end of the shot. The core accepts a stream-mode frame only if the ring still has a frame from before the window. If not, the ring can have lost the first frame of the window, and the frame is "missing". The frames that the core does not take leave the ring. Thus stream mode gives no orphan frames.

### 7.1 Time budget

The user hits one ball each 10 s to 20 s. The app must be ready again approximately 5 s after a shot.

| Step | Time (estimate) |
| --- | --- |
| Impact to `shot_end` record | 0.2 s to 0.5 s |
| Frames to the computer | Not known. Issue #26 measures it. |
| Checks | Less than 0.1 s |
| Verdict on the screen | Less than 1 s after the impact (target) |
| Write to the disk | 0.1 s to 0.5 s, in the storage writer |
| Controller back in READY | `lockout_ms` (500 ms) after the controller sent the records: approximately 0.7 s to 1 s after the impact |
| Shot data (the event `AnalysisWritten` of the live analysis, section 16.1) | Less than 2 s after the impact (first target, task V5-T4, issue #93) |

The controller goes back to READY by itself. The app does not need to do something. The app must not hold the controller: the link reader reads all the time.

**The time to the shot data (task V5-T4, issue #93).** After the write to the disk, a shot has these stages: the wait for the movement check of the record (only in a session with a session calibration; section 16.1), the wait for the analysis of the shot before (none when the time between two shots is sufficient), the read of the record by the analysis thread, the calculation (`times.duration_ms` of `analysis.json`), the write of `analysis.json` by the storage writer, and the event `AnalysisWritten`. The user interface reads its events each 30 ms (`ui/bridge.py`), then it shows the shot data. The time test (`python -m flopshot.runner.livetime`; README of `software/host`, section "Time test of the live analysis") plays synthetic sessions of the full image size as live shots and measures each stage with one clock of the computer, from the impact of the played shot. `analysis.json` gets no new field for this. A shot has shot data only if the result word of its analysis is `ok` or `partial`: a shot with the result `failed`, with a result that was not written or without a result event does not pass, also when it was fast. The time from a real camera to the computer and the time of the lines on the serial link are not in this measurement (task V12-T6 measures the full time with the board). The measurement uses the simulated controller: its time from the impact to the complete record is approximately 0.14 s, where the table above gives 0.2 s to 0.5 s from the impact to the `shot_end` record for the real firmware. Thus the time with the board is probably up to approximately 0.36 s longer than the measured time; the report of the time test computes this difference from its run. The measurement also does not have the user interface (in the real app it is in the same process as the analysis thread and draws the images of each record), the tee watcher, the stored calibration of a real session and the wait for its movement check (usually 0.25 s to 0.55 s on a cloud computer, section 16.1). The result that counts is the result on the capture computer while OpenGolfSim operates. The report shows the slow wedge shots apart (the ball images of a slow ball overlap, and their fit takes more time): they do not count for the target at this time (owner decision, issue #253).

### 7.2 Lost records and controller restart

The controller drops a line if the computer does not read the port, and it does not send a line again (controller link, section 2). The app must keep a record also when lines are lost.

| Condition | What the app does |
| --- | --- |
| A `shot` record arrived, but no `shot_end` in 3 s (first value) | Completes the record with the data that it has. `radar.status` is `"incomplete"`. |
| `radar`, `shot_det` or `shot_end` records arrived for a shot number with no `shot` record | The `shot` record is the first record of a shot (controller link, section 4). Thus the first record of a different type shows that the `shot` record is lost. The app estimates the trigger time from the radar records and takes the frames at once (also in stream mode). It waits 3 s for more records, then writes a record with `controller_record` `null` and `radar.status` `"incomplete"`. The frames in the time window go into this record. |
| `shot_end` says more records than arrived | `radar.status` is `"incomplete"`. The lost rows are 0. |
| A `dump` with no `dump_end` in 30 s | Completes the missed-shot record with `status` `"incomplete"`. |
| The controller refused the `dump`, or the link stopped before the dump data arrived | Writes the missed-shot record with `status` `"failed"`. The record has no radar data. |
| The `dump` record is lost, but `dump_radar` records arrive | Takes the dump number from the first `dump_radar` record after the key press. Completes the missed-shot record with `status` `"incomplete"`. |
| The app cannot make the record from the data (bad values in a record) | Writes the record without the radar data. If this also fails, writes it without the frames too. `link.txt` has all the lines. |

Each of these conditions also gives an `error` event in `events.jsonl`.

A `hello` record with a new `boot` value shows a restart of the controller (controller link, section 7.8). After a restart:

1. The app sets its state to "not armed". The controller is disarmed after a restart. The app removes the arm commands that wait in its queue.
2. It completes an open shot or dump as incomplete.
3. It forgets the relation of the clocks and measures it again before it matches frames. Frames that arrive before the new measurement become orphan frames.
4. It reads the settings again with `get`. The controller uses the default settings after a restart. If the settings of the session are different, the app sends them again and records this in `events.jsonl`. If `get` or `set` fails, the app tries one more time at the next measurement of the clocks.
5. It increases the restart count of the session (`controller.boot` in each record, shot record format, section 5.1) and adds a `controller` event.
6. It tells the user. The user must push Ready again.

### 7.3 Tee watcher: watch frames and the ball gate

The tee watcher (issues #53 and #54) finds the ball on the tee before the shot. It needs controller protocol version 3 (firmware 0.5.0 or later). The section "Tee watcher detector" gives the detector. This section gives the flow in the core (`core/tee.py`).

```mermaid
sequenceDiagram
    participant U as User
    participant A as App core
    participant C as Controller
    participant K as Cameras
    U->>A: Key R
    A->>C: set (watch and gate settings), then ready
    C->>A: state (gate closed), watch start
    loop Watch frames, 19 each second
        C->>K: Camera trigger (every 2nd frame with a watch flash)
        K->>A: Frame A, frame B
        A->>A: Detector: ball in the zone and still?
    end
    A->>C: ball present
    C->>A: watch stop, state (gate open), ack
    Note over A: The gate is open only after the ok ack
    C->>K: Camera trigger of the shot (radar trigger)
    C->>A: shot record (gate open)
    Note over C: Lock-out
    C->>A: state (gate closed), watch start
    K->>A: First watch frames: is the ball gone?
```

The settings:

1. The user sets the tee watcher in the setup preview (`SetTeeWatch`: on or off, a zone for each camera, the still time, the watch flashes). The core writes the settings in `session.json` (shot record format, section 6.1). The default is off. If the user sets the tee watcher off while the app's arm uses it, the app sends `stop`: the firmware keeps the watch flashes and the closed gate until the end of the arm. The message is "The tee watcher was switched off. Push R to arm again."
2. The cameras with a zone must be in one mode (all trigger or all stream). Else the tee watcher is off, and the reason tells it.
3. The firmware changes its watch and gate settings only in IDLE. The core sends them in IDLE (after the `stop` of the session start, after a restart of the controller, and after a change of the settings). It sends them again in the arm job, before each `ready` from IDLE. The order: `set watch_hz 0` (only if the value is not 0), `set watch_flash_div` (2 with watch flashes, else 0), `set watch_hz` (19 in trigger mode, 0 in stream mode), `set watch_flash_width_us 12`, `set ball_gate 1`, `set ball_hold_s 120`. Tee watcher off: `set ball_gate 0`, `set watch_hz 0` and `set watch_flash_div 0` (only the values that change). Just after `stop` the firmware can wait 2.5 s before the acknowledgement of a watch `set` (controller link 8.1). The core waits 4.2 s for each `get` and `set` of these settings (controller link 7.1). The settings in IDLE do not start while an arm job waits or runs: the arm job sends them. If the settings in IDLE fail (no answer, or the settings of the controller are not known), the core sends them again after 5 s, not at each tick. A stop stops the settings of an arm job before the next `set`: then the arm command does not go, and the core sends the settings again in IDLE.
4. If a `set` fails (refused, or no acknowledgement), the core sends the settings for "off", so that the gate does not block the shots. Then a last `get` decides. If the controller has the complete settings for "on" that the app wants, the tee watcher is on for the arm. If it has the complete settings for "off", the tee watcher is off for that arm, the arm continues, and the main window shows the reason. Else the settings of the controller are not known: the arm command does not go, and the user pushes R again.
5. A controller with protocol version 2 gets no `set` of these settings. The tee watcher is off. The reason is "The controller firmware is older than 0.5.0".
6. The restore of the session settings after a restart (section 7.2, step 4) does not send these five settings. Step 3 sends them.

The watch frames (trigger mode):

1. The controller triggers the cameras 19 times each second while the gate is closed (rule R13). Frame i has its trigger at `start_us` + i x `period_us` of the `watch` start record. Every second frame has a watch flash (frame index 0, 2, 4 ...).
2. The core changes the controller times to app times with the relation of the clocks of that moment (the clocks drift: the core calculates the start of the run again at each use). It finds the frames of a watch run in the rings of the camera services by their time. The index of a frame is round((frame time - camera delay - start) / period).
3. The camera delay of a run comes from all its frames: the median of (frame time - start) modulo the period of the last 64 frames of each camera (the phase). Thus a missing frame 0 or a late frame does not change it, and the phase follows a drift of the clocks. The whole periods come from the last value of the run, else from the known camera delay: the median `frame_delay_ms` of the recent shot records, the delay that the index test found, or the value in `session.json` (also of the newest earlier session; shot record format, section 6.1). A value of `session.json` counts only for the same camera in trigger mode (its source: the camera mode and the camera identity). The core forgets the measured delay of a camera when the camera connects again, and then it does not use the value of `session.json` for that camera. The core writes the delay only in a trigger-mode session with the tee watcher on, and not with the simulated controller.
4. The index test: before the health check gives "Watch flash not seen", the core compares the mean grey level near the zone of the frames that it called lit with the other frames. If other frames are the bright ones (by 4 times the noise of the difference, the standard error from the spread of the grey levels, and by 0.5 grey levels or more), the index of that camera was wrong by whole frames: the core corrects it, writes a message, and judges again after 2 s more. It corrects each camera once in a run.
5. A watch run ends at the `watch` stop record, a `state` record with `watch` false, the ok acknowledgement of `ball present`, a `shot` record, a new `watch` start, the end of the arm (a `state` record with `idle`, the acknowledgement of `stop`, the end of the arm time) or a restart. A lost link does not end it: the firmware can continue the watch frames. After the end, the frames to a quarter period after the last frame of the schedule are watch frames. While the whole periods of the camera delay are not known (no shot record, no index correction, no value of `session.json`), the last frames can come whole periods later: the frames up to the whole periods of (first frame of the run - start) later are watch frames too (a maximum of 3 periods). A run never takes a frame of the next run.
6. A run that `ball present` ended: a shot can start some milliseconds after the last watch frame. The frames from a quarter period before the last watch frame of the schedule stay in the rings. At the `shot` record, the frames nearer to the first camera trigger of the shot than to the last watch frame (both plus the camera delay) stay for the shot record; the others are watch frames. Without a `shot` record, the frames are watch frames after `radar_post_ms` + `lockout_ms` + 0.5 s.
7. The core takes each watch frame from the ring. Thus a watch frame never goes into a shot record and never becomes an orphan frame. A watch frame that leaves the ring by its time is dropped, not written. The core gives the watch frames to the detector thread (one job for each run) and then drops them.
8. The camera service permits the watch frames: its limit for a camera that streams in trigger mode is 5 frames each second plus the watch rate. The core sets the watch rate only while the tee watcher can operate on protocol 3 in trigger mode, or while the controller makes watch frames.

Stream mode: the controller gives no watch frames and no watch flashes (`watch_hz` 0). `TeeEvent.lit` and `tee.lit` of the record are false. The core gives the newest stream frame of each camera with a zone to the detector, a maximum of 20 frames each second for each camera. The setup preview also uses stream mode: the main window can show the status of the tee watcher while the preview is open.

The ball gate:

1. The detector gives the status "placed" when the ball is in the zone of each camera and still for `still_s` (1 s). Then the core asks the arm manager to send `ball present` (section 9.2). Only a status of this arm counts: a status from frames after the first `watch` start of the arm (trigger mode) or after the first `state` record of the arm (stream mode). At the start of each arm (the first `state` record with `ready` or the first `watch` start of the arm), at the end of the arm, at a stop and at a restart, the core clears the status and resets the detector. Thus the still time of the detector starts again in each arm.
2. A `state` record with the gate "open" shows the gate as open (a trigger is possibly live). The core does its work of the opening (item 3) only after the ok acknowledgement of `ball present`: the record can come a short time before the gate opens. If the acknowledgement does not come (a time-out after 4.5 s, or a lost link), the firmware possibly opened the gate: the core sends `ball absent`. The gate is not known until the next `state` record, a `watch` start or tick record (firmware rule R13: watch frames only with the gate closed) or the acknowledgement of `ball absent`; it shows as open, and no `ball present` goes. A `ball absent` that fails goes again after 1 s while the gate can be open. When the link is ready again, the core sends `ball absent` at once if the gate is not known, or open without the ok acknowledgement of the app. An ok acknowledgement that comes after a `shot` record (the shot started after the request) does not open the gate: the gate closed at the shot (rule R12).
3. When the gate opens, the core resets the detector and keeps the status of that moment (the position of the ball and the still time). If a shot starts before the acknowledgement, the core does this at the start of the shot.
4. Stream mode: the core sends `ball absent` when the ball left the tee for 0.5 s while the gate is open: the status is "no_ball", "outside", "several", "dark", "stale" or "off". A short status "moving" does not close the gate (a club at address or the takeaway can move the image of the ball for a short time). A status "moving" for more than 3 s closes the gate: that is not a ball on the tee (for example a ball in a hand that moves, or a ball that a child rolls about in the zone). A status older than 0.5 s is "stale" (the cameras give no frames).
5. In trigger mode the cameras are free while the gate is open (no watch frames). The gate closes at the start of a shot, after `ball_hold_s` (120 s), at `ball absent`, at the end of the arm, and at `stop`, a fault or a restart.

After the shot:

1. A shot with the gate open gets the object `tee` in `shot.json` (shot record format, section 5.8). `gone` is `null` there.
2. After the lock-out the watch frames start again. The core gives the first 0.5 s of frames of the new `watch` start to the detector and then asks for the check `gone`. Only frames after the shot count: in trigger mode the core resets the detector at the start of the shot and does not give it the late watch frames of before the shot. Stream mode: the check starts with the first `state` record after the end of the lock-out (the trigger time of the shot record plus `radar_post_ms` and `lockout_ms` of its settings), at the latest 1 s after that end. A `state` record during the lock-out (an extension of the arm time) does not start it. If the frames do not arrive, the check runs 2 s after its start with the frames that it has.
3. The result goes into `labels.json` (`tee`) through the label path of the storage writer. `shot.json` is not written again.
4. "still_there": the core sets the false-trigger report of that record with the history source "auto", and writes the `report` event. The false-trigger key and undo remove it. If the record has a false-trigger report already (the user pushed the key first), the core changes only `tee`: no event and no warning. "gone" and "unknown": no report.
5. The core does not send `ball present` until the check of the last shot is complete.
6. If the arm ends or the controller restarts before the check starts, the check does not run. `gone` stays `null`.

The real-shot rule and the automatic extension of the arm time do not change (section 9).

The core sends `TeeEvent` to the user interface when a value changes, a maximum of 10 events each second: on or off, the reason, the status of the detector, the gate, the watch frames, the watch flashes, the result of the health check, and the settings of the session (`config`, `config_enabled`: also after the app opened a session again). `config` is null until a `SetTeeWatch` of this session or the settings of `session.json`: then the windows keep the settings that they remember. A status older than 0.5 s shows as "stale" while frames are due (stream mode, or watch frames in trigger mode). The end of the arm (also the end of the arm time that the arm manager finds without a record) and a lost link with no arm clear the gate and the watch run: the event shows no gate. While the strobe is armed, on or off, the watch frames and the watch flashes are those of the controller for this arm (`lit`: the `flash_div` of the running watch frames); in IDLE, on or off is the session setting with protocol 3.

## 8. Missed shot, reports and labels

### 8.1 Missed shot

The user pushes the missed-shot key when the controller did not see a shot.

1. The core gives the next record number to the missed shot, records the time and sends `dump 10` (controller link, section 7.6).
2. The user interface shows "Missed shot: receiving data" and the progress.
3. The capture continues during the transfer. A new shot during the transfer is a normal shot.
4. When `dump_end` arrives, the core gives a missed-shot record to the storage writer (shot record format, section 8).
5. The user can type a note. The note goes into `labels.json`.

The app does one dump at a time. If the user pushes the key again during a dump, the app tells the user to wait.

### 8.2 Reports

The reports apply to the last record: the newest record that has a number. A record gets its number at the first record of its shot, or at the missed-shot key. Thus a report key 0.5 s after a shot applies to that shot, also while the app waits for its frames. The app puts the change into the record when it completes the record. In the shot browser (milestone 6), the reports apply to the selected record.

| Report | Meaning | Effect |
| --- | --- | --- |
| False trigger | A trigger without a ball hit, for example a practice swing | `reports.false_trigger` = `true` |
| Bad capture | The record is not usable, for example the ball went out of the image | `reports.bad_capture` = `true` |
| Undo the last label | The last change of a label was wrong | Sets the old value again (shot record format, section 5.2) |

The tee watcher can set the false-trigger report of a record automatically when the ball is still on the tee after the shot (section 7.3). Its history entry has the source "auto". The false-trigger key and undo remove it.

The reference data of a record (section 10.3) is not a label and not a report: it has its own file, its own keys and its own undo.

Each report key is a toggle: push it again to remove the report. Each change goes into the `history` of `labels.json`, with the field name `reports.false_trigger` or `reports.bad_capture`. Thus undo also applies to a report.

### 8.3 Labels

- The session has a current club, a current ball type and a current player.
- Each new record gets the current values in `labels.json`.
- When the user changes the current club after a shot, the app asks nothing. It applies the new club to the next shot only. To change the last shot, use the key for "apply to the last shot" (section 11).

## 9. Arm and safety

The firmware enforces the strobe rules (firmware README, rules R1 to R10). The app does not replace them. The app must not make them weaker.

- The app does not arm the strobe at the start. The user starts a session, then pushes the Ready key or the Ready button.
- The app arms with `ready <seconds>` (normal arm). The arm time is a setting: default 300 s, maximum 600 s.
- While the strobe is armed, the Ready key (R) and the Ready button send `ready <seconds>` (user extension, controller link section 7.4). In IDLE, only the Ready key arms.
- Each other key and each other button of the main window, but not Stop, sends `ready extend <seconds>` while the app's arm is on (the extend-only command, protocol version 5, controller link section 10). This command extends a normal arm that runs. It never arms. With firmware of protocol version 4 or less, the app does not send it: then only the Ready key and the Ready button extend the arm time.
- After a record that the app judges to be a real shot, the app sends `ready auto <seconds>` (automatic extension). A real shot: the checks `frame_a`, `frame_b`, `ball_seen_a` and `ball_seen_b` pass (section 13). A record without a moving ball does not extend the arm time.
- The firmware refuses an automatic extension when the last key of the user is more than `auto_limit_s` ago (default 3600 s, owner decision). The app shows the time that remains.
- A timer never extends the arm time. Thus the strobe disarms at the end of the arm time when the user stops, and a maximum of `auto_limit_s` after the last key when shots continue without a key.
- The user extension of the Ready key (`ready <seconds>`) is the same command as a normal arm. If the controller is in IDLE when it arrives, the controller arms. Thus only the Ready key and the Ready button send it. The app never sends it in place of `ready extend`. Section 9.1 gives the guards of the arm manager.
- Bench arm is only in the settings window, with a warning. It is for the first-power procedure. No key starts bench arm.
- The Stop key (Esc) and the Stop button send `stop` immediately (owner rule: `stop` always goes at once). `stop` does not wait for an arm command, for the tee watcher settings before an arm, or for a command that waits for its acknowledgement. They send no user extension before or after `stop`. The end of a session and the end of the app also send `stop`. At the end, `stop` is the last command: the app does not send the commands that still wait.
- A `stop` during a flash sequence acts at the end of the sequence (12.3 ms or less with the default 8-flash pattern of firmware 0.6.1). Because the shot task of the firmware has a higher priority than the console, the `ack` of a `stop` during a shot can arrive before or after the shot lines and the `state` record `idle`. The core and the arm manager accept both orders.
- The app keeps a stop until the controller confirms it. If `stop` fails, the app sends it again when the link is ready. The app waits 0.5 s for the acknowledgement of `stop` and of each `ready` command, also when a slow dump can make it later (owner decision, [controller link](controller-link.md), section 7.1): a lost `stop` must go again fast, and the app must not show "Not armed" for a long time while an arm command is on its way. Thus, during a slow dump, a second `stop` can go although the controller did the first one (this does no damage), or the app tells that the controller did not confirm the arm and the user pushes R again. Only the Ready key, the Ready button and a bench arm cancel a stop that waits.
- When the setup preview opens, the app always sends `stop`, also when it shows "not armed".
- If the link stops, the app cannot stop the strobe. The firmware disarms at the end of the arm time. The app shows this time.
- When a `fault` record arrives, or a `state` record with `fault` `true` (controller link, section 7.8), the app shows the text of the firmware in a red window over the main window. The app goes to "stopped" and sends `stop` one time, also if the firmware reports the fault two times (a `fault` record and a `state` record). It does not arm again until the user closes the window. If the text tells the user to disconnect the power supply, the window shows this instruction first.
- The app does not arm when the free disk space is less than 2 GB. If the free space goes below 2 GB while the strobe is armed, the app sends `stop` after the current record. If no record is open, it sends `stop` immediately.

- The ball gate (protocol version 3, section 9.2): a radar trigger or a microphone trigger starts a shot only while the gate is open (firmware rule R12). The gate is an additional restriction. The tee watcher never arms the strobe. Only the user arms (key R).
- The health check of the watch flashes (section 9.2): if the app sees no strobe light in the watch frames, it sends `stop` and shows a fault.

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. READ [THE SAFETY DOCUMENT](../../docs/safety.md) BEFORE YOU OPERATE THE STROBE FROM THE APP.**

### 9.1 Arm manager (milestone 4)

The arm manager is part of the core (`core/arm.py`). It applies the rules above. This section gives the details of the implementation.

The path of the commands:

- The arm manager is the only part of the app that sends `ready`, `ready extend`, `ready auto`, `ready bench` and `calframes`. It has its own link object (`ArmLink`). For the arm, this object accepts only the four `ready` commands, with 1 s to 600 s. For the calibration frames, it accepts only `calframes <n>`, with a whole number from 1 to 8. The other parts of the core use `SafeLink`. `SafeLink` refuses all these commands. The guard of the link client accepts them only with the arm key, which only the `ArmLink` has.
- `calframes <n>` (protocol version 6, [controller link](controller-link.md) section 11) makes the strobe flash with the ball gate closed. It goes in the arm job thread, only for a session calibration that the user started. It never arms, never extends the arm time and never opens the ball gate, and it causes no other command. It goes only in the app's normal arm that the controller confirmed, with the tee watch on, the two cameras in the trigger mode, the ball gate closed, no `ball present` in the queue or on its way, no shot record open, no fault, no stop that waits and no `stop` on its way. The arm manager checks this when it puts the command in the queue, and again with the send lock of the `ArmLink` held, just before the send. Then the arm session and the number of the stops must also be the same as before. A stop, a restart of the controller, the low disk space and the end of the session calibration remove a command that waits. It is not an arm command for the rules below: without an acknowledgement, or after it crossed a `stop`, it does not show an arm (the firmware refuses it in IDLE), and the app does not send it again.
- The arm manager sends `stop` in a job thread of its own, through `SafeLink` (owner rule: `stop` always goes at once). The arm commands and the tee watcher settings before an arm go in the arm job thread. The link client writes each line at once: only the wait for the acknowledgement takes time, so `stop` never waits for another command. The order on the wire: an arm job waits until the core has the result of each `stop` on its way (a maximum of 2 s, then the arm command does not go), and it checks the rules again with the send lock of the `ArmLink` held, just before the send.
- A test reads the source code. Only `core/arm.py` can contain the text of an arm command or of `calframes`. The guard of the link client (`link/client.py`) has the words that it refuses, also `calframes`.
- The user interface never sends a link command. It sends commands to the core.

The arm state comes from the controller: the `state` records (with the seconds) and the `ack` records of the arm commands. The user interface gets these states:

| State | Meaning |
| --- | --- |
| `idle` | The strobe is not armed. |
| `armed` | Normal arm. |
| `bench` | Bench arm. |
| `stopped` | The app sent `stop` (or sends it at the first link ready of the session). The controller did not confirm it yet. |
| `fault` | A fault occurred. The user did not close the fault window yet. |

The principle of the arm manager: it checks the rules when it sends a command, not only when it puts the command in the queue. An arm command without an answer counts as done. A stop stays until the controller confirms it.

An unknown result counts as armed. The arm state has the field `unconfirmed`. It is true when the app assumes the arm and the controller did not confirm it:

- An arm command got no `ack` (time-out or link lost), and no `state` record confirmed the arm. The controller possibly did the command. The app shows the strobe as armed until the end of the arm time of that command. It tells the user to push Ready again.
- The app sent `stop`, and the controller did not confirm it yet.
- A session starts, and the controller did not confirm its arm state yet (see "Session start" below).

While `unconfirmed` is true, the state stays "armed" (`armed` is true). The exception is the session start: there `armed` is false, because the controller reported no arm. The user interface never shows "not armed" while `armed` or `unconfirmed` is true.

Session start:

- A new session sends `stop` first. A crashed app or an earlier session can leave the strobe armed. The new session cannot know this.
- The session starts with a stop intention. The arm manager sends `stop` in its own queue at the first link ready of the session.
- Until the controller confirms its arm state, the state is "stopped" and `unconfirmed` is true. The controller confirms its arm state with the `ack` of `stop`, a `state` record, the `ack` of an arm command, or a restart.
- The Ready key and the Ready button stay possible after the link is ready. The `stop` of the session start goes first. Then the arm command goes.
- If the controller does not confirm the stop, the arm manager sends `stop` again as for each stop intention. 600 s after the session start, an arm from before the session has ended (firmware rule R5). Then the state is "idle".
- If the last session ended while the strobe was possibly armed, the user interface keeps the time of that arm (section 10.1). It keeps it until the controller confirms the arm state in the new session, or until the time ends.

Extensions:

- The app extends only an arm that it started (the app's arm). Example: the simulated controller of `flopshot-record --sim` arms itself. The app shows this arm, but it does not extend it. The arm is no longer the app's arm after `stop`, a fault or a lost link. An arm that the controller confirms while a stop waits is not the app's arm either. Then only the Ready key arms or extends.
- The user interface sends "user activity" before the command of each key and each button of the main window, but not for Stop. No timer, record, watch frame or status update sends it. If the controller has protocol version 5 or more, the arm manager then sends `ready extend <seconds>` with the arm time setting. It does this only for the app's arm, only while the controller is armed in a normal arm, and only when no stop waits. In all other conditions it sends nothing and shows no message, because the user did not ask for an arm.
- The fallback: if the controller has protocol version 4 or less, the arm manager ignores the user activity. No command goes, and the arm time and the time of the last user extension do not change.
- An extend-only command that the controller accepted sets the time of the last user extension, as the Ready key does. It does not change if the arm is the app's arm.
- If the controller refuses the extend-only command (for example because it disarmed while the command was on its way), the app shows this as information. It does not arm, it does not send `ready` in its place, and it does not send `stop`.
- If the `ack` of an extend-only command does not arrive, the extension is possibly done, but the command cannot have armed. If the app shows an arm of the same arm session, it shows the strobe as armed until the end of the possible new arm time, with `unconfirmed` true. The time of the last user extension does not change. If the arm session ended meanwhile, the state stays "idle". The app does not send the command again by itself.
- If the `ack` of an extend-only command shows a new arm all the same, the app sends `stop` at once. It does the same if a `state` record shows an arm after `idle` while the answer to an extend-only command is missing and the user did not push Ready after it. An arm that comes while a Ready command is in the queue or on its way is the arm that the user asked for: it gets no `stop` for this reason, also if one more key came after the Ready. A restart of the controller and a lost link end the wait for the answer: a later arm is then not an arm by that extension.
- The Ready key also sends the user activity first. An extend-only command that still waits in the queue does not go: `ready <seconds>` goes in its place, because the user pushed Ready. If it is on its way already, the two commands go one after the other.
- If an extension of the user waits in the queue, the user activity does not add one more, and one more Ready does not add a second `ready`. After Stop, the next Ready always sends a new command, also when an extension is still on its way. A Ready after Stop, before the controller confirmed the stop, is an arm from IDLE, not an extension: the tee watcher settings go after the stop, then the arm command.
- The firmware refuses an automatic extension in IDLE. If the `ack` of an automatic extension shows a new arm all the same, the app sends `stop` at once.
- The firmware refuses an automatic extension after `auto_limit_s`. The app shows this refusal as information. The time when the automatic extensions stop is the last user extension plus `auto_limit_s`. The app calculates it from the time when it sent the user extension. The app shows it.

Guards at the send. The arm manager sends the commands in its own job thread. Just before it sends an arm command, the job checks the rules again. If a rule does not permit the command now, the job does not send it:

- The refusals below apply to each arm command.
- No arm command goes while a stop waits for the confirmation of the controller, or while a `stop` is on its way.
- The last check is done with the send lock of the `ArmLink` held: an arm command that waits there for the acknowledgement of `ball present` does not go after a `stop`.
- An automatic extension and an extend-only command go only for the same arm session that they were queued for (the arm session changes at each disarm), only for the app's arm, and only while the controller is armed.
- A user extension goes only for the same arm session that it was queued for. A user extension that waited (for example behind a `ball present` that waits for its acknowledgement) never goes as a plain `ready` into an arm session that ended or a new one: from IDLE it would arm without the tee watcher settings. The Ready key means arm: if the arm session ended without a stop after the key (for example at the end of the arm time), the arm manager arms from IDLE in its place, with the tee watcher settings first. If a stop came after the key, the stop wins: nothing arms, and the app tells the user to push R again.
- An extend-only command also goes only if the controller still has protocol version 5 or more. If its arm session ended, it does not go, and no arm goes in its place.
- The Ready key always means "arm": a Ready command that waits also goes after the end of the arm time.

Checks at each sign of an arm. When an arm command gets its `ack` (or no answer), when a `state` record shows an arm, and when the link is ready again, the arm manager checks the rules again:

- If the fault window or the setup preview is open, it sends `stop`.
- If a stop waits and no `stop` is on its way, it sends `stop`.
- If the free disk space is less than 2 GB, it applies the disk rule below.

Refusals: the app does not arm, and it tells the user why, in these conditions:

- The session ends.
- The controller is not connected, or it has protocol version 1.
- The fault window is open.
- The setup preview is open.
- The free disk space is less than 2 GB.
- The strobe has a bench arm. The firmware does not extend a bench arm.
- The port is released for the firmware update (section 10.2).

Stop:

- The Stop key, the Stop button, a fault, the setup preview and the low disk space send `stop`. The arm manager sets the stop intention, removes the arm commands and the `trig` commands that wait in the queue, and sends `stop` at once in its own job thread. The tee watcher settings of an arm job stop before their next `set`.
- An arm command that was on its way when `stop` came "crossed" the stop: it can reach the controller after `stop`. If it was possibly done (an ok acknowledgement or no answer), the arm manager sends `stop` again and the arm is not the app's arm. Until the result of the crossing command, the stop intention stays, also after the acknowledgement of the first `stop`: the state is "stopped" (a doubt shows as armed). If the Ready key ends the stop intention meanwhile, the crossing command is what the user wants: no second `stop`. For an extend-only command that crossed the stop, the app also sends `stop` again, but its text does not say that the controller possibly armed, because this command cannot arm.
- The setup preview always sends `stop` when it opens, also when the app shows "idle": an arm command can be on its way.
- The stop stays until the controller confirms it: the `ack` of `stop`, a `state` record with `idle`, a restart of the controller, or the end of the arm time (2 s after the end, if no record tells it). Until then the state is "stopped". If the strobe can be armed, `armed` stays true.
- A `stop` during a flash sequence acts at the end of the sequence (12.3 ms or less with the default 8-flash pattern of firmware 0.6.1). Because the shot task of the firmware has a higher priority than the console, the `ack` of a `stop` during a shot can arrive before or after the shot lines and the `state` record `idle`. The core and the arm manager accept both orders (issue #191).
- If `stop` fails and the link is ready, the arm manager sends `stop` one more time. Then it sends `stop` again each time the link becomes ready. The strobe stays armed until the end of its arm time if the controller cannot get `stop`.
- If a `stop` is in the queue or on its way, a second Stop sends no second `stop`.
- The Ready key, the Ready button and a bench arm cancel a stop that waits. The `stop` that is on its way goes first. The arm job waits for its result, then the arm command goes.
- If an arm command does not go (a rule, a stop, or the tee watcher settings are not known), the text of the arm state gives the reason (for example "Ready not sent: ..."), not "Arm requested.".

Fault:

- One fault gives one fault window and one `stop`. A second report of the same fault (the `fault` record and the `state` record) gives no second window and no second `stop`.
- A report belongs to the same fault until the controller reports a new arm after the disarm of the fault, or until the controller restarts.
- The window shows the power-off instruction first when the text tells the user to disconnect the power supply. The app also does this when the text tells that a failure possibly keeps the emitters on (the latched fault of a `state` record).
- A restart of the controller does not close the fault window.

Free disk space less than 2 GB: if the strobe is armed and a shot record is open, the arm manager sends `stop` when the record is complete. Else it sends `stop` immediately, also when the app shows "idle". The record does not extend the arm time.

Link lost while the strobe is armed (the port disappeared, or the controller does not answer while the port stays open, section 12): the state stays "armed" until the end of the arm time. The text tells the user that the strobe stays armed. When no `state` record arrives, the app shows "idle" 2 s after the end of the arm time. The arm is no longer the app's arm: no automatic extension after the link is ready again.

Restart of the controller: the arm manager removes the arm commands that wait in the queue. The user must push Ready again.

Bench arm: only from the settings window, after the user confirmed the warning. The arm time is 1 s to 600 s. The app sends `ready bench <seconds>` only in IDLE.

The arm time setting is 10 s to 600 s (default 300 s). The app writes it in `session.json` (`settings.arm_time_s`, shot record format section 6.1).

End of the session and of the app: the arm manager closes its link object. It waits for an arm command that is on its way. Then the core sends `stop` as the last command.

The guard of the link client. The link client of the app refuses the arm words (`ready`, `bench`, and the console commands `arm`, `flash`, `flashtest`, `hold`, `selftest`). Only a request with the private arm key of the client can send `ready`. The link object of the arm manager takes this key when it starts. No other part of the app can get it. A console command never sends an arm word. The source-code test also finds the console commands.

The guard also refuses each line (request and console command) with a character that is not printable ASCII (0x21 to 0x7E) or the space, and each line with `"` or `\`. The line reader of the firmware ignores control bytes and non-ASCII bytes, and it applies backspace, Ctrl-C and escape sequences. The command line of the firmware (esp_console) removes quotes and backslashes. Thus such a line can become an arm word in the firmware. Example: `re<0x01>ady 300` becomes `ready 300`.

A request that fails because the link was not connected before the write is not "possibly done": the line did not go to the controller. A link that stops during the write or during the wait for the `ack` leaves the result unknown.

### 9.2 Ball gate and health check (protocol version 3)

The ball gate:

- `ball present` opens the gate. Only the arm manager sends it, through its `ArmLink`. The guard of the link client accepts it only with the arm key, and only as exactly the two words `ball present`. Any other line that starts with `ball` needs the key too, except `ball` and `ball absent`.
- `ball absent` closes the gate. Any part of the core can send it (`SafeLink`). The `SafeLink` refuses all other `ball` lines except `ball`.
- The arm manager sends `ball present` only for the app's normal arm, with no stop intention and no fault, in the same arm session, and only while the tee watcher sees the status "placed" with a new status of this arm. It checks these rules, also the tee status, again just before the send, with the send lock of the `ArmLink` held. If a rule does not permit it at that moment, `ball present` does not go.
- `ball present` and `ball absent` go in their own job thread. The firmware sends the acknowledgement of `ball present` only after the end of the last watch frame and the records of its sequencer (approximately 2.4 s on a slow link; it refuses after 3 s). The app waits 4.5 s. `stop` (in its own job thread) never waits for it. An arm command waits for it (the `ArmLink` sends one command at a time); it checks the rules again after the wait.
- `stop` removes a `ball present` that waits in the queue. A restart of the controller and the end of the session do the same. The end of the session does not wait for a `ball present` on its way: it sends `stop` at once, and again after the `ball present` (so `stop` is the last command). A late acknowledgement of `stop` after a `state` record with `idle` gives no warning.
- The source-code test also finds the text `ball present`, also when the code makes it from constants (a tuple or a list of words, `+`, `str.format` or `%` of constants, an f-string of constants, a name with one text constant) or has it as bytes (`b"ball present"`). The test finds the arm commands in the same forms. Only `core/arm.py` and the two guard modules can contain it: `link/client.py` (the guard of the link) and `core/safety.py` (the `ArmLink`), with exactly that text.

The health check (trigger mode with watch flashes):

- The check starts 2 s after the `watch` start record.
- The check uses the lit frames of the last 2 s of each camera with a zone. If less than 20 % of them show strobe light (`flash_seen` true) on each camera, the app sends `stop` and shows the fault "Watch flash not seen". A lit frame without a judgement of the detector (`flash_seen` null) counts as not seen. Before the fault, the core does the index test (section 7.3).
- If a camera with a zone gives no watch frame for 1 s while the `watch` tick records of the controller show new frames, the app sends `stop` and shows the fault "No watch frames".
- If the detector is too slow and the core drops the watch frames for 2 s while the check is due, the check cannot see the watch flashes: the app sends `stop` and shows the fault "No watch frames (the tee watcher is too slow)".
- The fault is as a fault of the controller (section 9.1): one fault window, one `stop`, no arm until the user closes the window. Then the user must push R again. `TeeEvent.flash_ok` is false.
- The times (2 s, 2 s, 1 s) and the share (20 %) are first values.

## 10. Screens

The app has a main window and these other windows: the start-session window, the settings window, the setup preview, the fault window, the shot browser and the calibration window. All windows show the events of the core. They send commands only to the core (section 9.1). They never send a link command.

### 10.1 Main window

The main window must be easy to read from the mat. The verdict is large and has a colour: green for pass, red for fail, orange for a missed-shot record.

The main window fits a screen of 1366 x 768 pixels. The app opens it maximised.

The status row gives the connections, the free disk space, the tee indicator and the arm state. While the controller reports a start failure (section 12), its indicator is red and shows the names of the parts, for example "Controller START FAILURE: radar", not a green "Controller OK". This stays until the controller starts again without a failure or the link is lost. A narrow window shows the start of the text and "...". The tooltip gives all of the names, what does not operate and what to do. "Controller DISCONNECTED", "Controller NO ANSWER" and "Controller RELEASED (firmware update)" come first: without a link, the health is not known. The arm state indicator never shows "NOT ARMED" when the strobe can be armed:

| Text | When |
| --- | --- |
| `ARMED 287 s` | Normal arm. The time that remains. |
| `ARMED (bench test) 25 s` | Bench arm. |
| `STOP SENT - STILL ARMED 12 s` | The app sent `stop`. The controller did not confirm it yet. |
| `FAULT - STOP NOT CONFIRMED` | A fault. The controller did not confirm the disarm yet. |
| `MAYBE ARMED until 14:36:05 (not confirmed)` | The controller did not confirm the arm state (for example no `ack` of an arm command). The time is the end of the arm time. |
| `FAULT - NOT ARMED` | A fault. The strobe is not armed. The fault window is open. |
| `NOT ARMED (stopped)` | The state is "stopped", but the strobe is not armed and the arm state is confirmed (`armed` and `unconfirmed` are false). |
| `NOT ARMED` | The strobe is not armed. |
| `MAYBE ARMED until 14:36:05 (stop not confirmed)` | No session, or a new session before the controller confirmed the `stop` of the session start (section 9.1). The last session ended while the strobe was armed, and the controller did not confirm a stop. The text stays until 2 s after the end of the arm time, or until the controller confirms the arm state in the new session. |
| `MAYBE ARMED (stop not confirmed)` | A new session. The controller did not confirm the `stop` of the session start yet (section 9.1). The app does not know the arm state: for example, a crashed app can leave the strobe armed. With a controller that is connected, this text stays for less than 1 s. |
| `Arm state not known (no session)` | No session. |

If the link is lost while the strobe is armed, the text ends with "(link lost)".

The tooltip of the arm state gives the text of the core. When an arm request did not arm (for example the controller refused a tee watcher setting), the tooltip gives the message of the core ("Ready not sent: ...") until the next arm state or the next R.

The status row also has the tee indicator (tee watcher, issues #53 and #54). It is to the left of the arm state. It shows the state text in large letters and, below it, the placement help of the tee watcher (for example "Move the ball 12 mm left"). The tooltip gives all of the text and the reason from the core.

| Text | Colour | When |
| --- | --- | --- |
| `TEE NOT WATCHED` | Grey | The tee watcher is off, or it cannot operate (for example firmware older than 0.5.0). The tooltip gives the reason. |
| `NO TEE ZONE` | Grey | No camera has a tee zone. Set the zones in the setup preview. |
| `NO TEE IMAGE` | Grey | No frame yet, or no frame for a short time (the status of the core is "stale"). In trigger mode, the watch frames start only when the strobe is armed. If the ball gate is open, the tooltip says this: a trigger starts a shot. |
| `NO BALL` | Orange | No ball in the tee zone, or the ball is outside the zone. The second line tells where to move the ball, or "Put a ball on the tee". |
| `ONE BALL ONLY` | Orange | More than one ball near the tee zone. |
| `KEEP STILL` | Orange | The ball is in the zone, but it moved in the still time. The second line is "Take your hand away from the ball" when a hand (or a different object that moves) is at the ball. |
| `TEE TOO DARK` | Orange | The image of the tee zone is too dark to find a ball. The second line can give the cause (for example an image size that is not the size of the saved zone). |
| `BALL PLACED` | Grey | The ball is in the zone and still, but the ball gate of the controller is not open. The tooltip says "a trigger does not start a shot" only when the gate is closed (`TeeEvent.gate` "closed") and the strobe can be armed. Without a gate (for example not armed, or a bench arm), the tooltip does not say this. |
| `TEE READY` | Green | The ball gate of the controller is open (`TeeEvent.gate` "open"), and the arm state shows that the strobe is armed or can be armed. A trigger starts a shot now. The core also reports "open" when the ack of `ball present` was lost but the `state` record of the controller said "open". Without the arm (for example after the end of the arm time with the link lost), the indicator does not use the gate value. A status that is "stale" never gives `TEE READY`. |
| `WATCH FLASH NOT SEEN` | Red | The lit watch frames show no strobe light. The app sent `stop`. Push R to arm again. |
| `NO WATCH FRAMES` | Red | No watch frame arrived, but the controller makes watch frames. The app sent `stop`. Push R to arm again. |

Rules of the tee indicator (safety):

- The watch frames have watch flashes. Thus the strobe flashes while the tee watcher watches the tee. The arm state indicator keeps its rules: it shows "ARMED" also during the watch frames.
- The tee indicator never shows "safe" or "off". The off state is "TEE NOT WATCHED". A dark tee zone is "TEE TOO DARK", not "no light".
- While the strobe can be armed and the controller makes watch frames, the tooltip tells if the watch frames have watch flashes. It uses `TeeEvent.lit` (the value of the firmware, from the core). It also does this when the tee watcher of the app is off (`TEE NOT WATCHED`).
- Only an open ball gate gives "TEE READY". The text is not "READY" alone: the source scan of the app refuses a text that starts with the word of the arm command.
- The indicator does not arm and does not stop the strobe. It only shows the state.

The session row gives the counts for critical path stage 3. An attempt is a shot record with the trigger "radar" or "mic" and no false-trigger report, or a missed-shot record. Manual-trigger records and records with a false-trigger report are not attempts.

| Count | Meaning |
| --- | --- |
| Ball images in a row (target 100) | The attempts back from the newest attempt with a ball in the images of both cameras. A missed-shot record, a shot without the ball and a bad-capture report stop the row. |
| First-trigger complete sets (target 95 of 100) | Of the last 100 attempts (or fewer), the attempts with the trigger "radar" and the verdict "pass". |
| False triggers | The records with a false-trigger report. |
| Attempts, missed | All the attempts of the session, and the missed-shot records. |

The session row also gives the time that remains for automatic extensions and the reason why the app cannot arm. A new session starts with an empty window: the counts, the history, the shot data, the reference data, the images, the checks and the radar data of the last session do not stay. A session that the app continues starts with the counts and with the last 10 records (in the history) of its earlier part (section 10.2). The start-session window offers to continue a session only when the app runs with a controller (`--port` or `--tcp`). With `--sim` or `--play` there is no offer, and the app does not examine the data root: simulated shots must not go into a session of real shots, and a played session is always a new session.

After the session name, the session row gives the mode of the session: "Capture" or "OpenGolfSim" (section 10.3). The tooltip gives the full name. In capture mode it also gives the count of the reference data, for example "reference 12 of 41": the records with reference data (values or "no reading") of all the complete records of the session. For a session that the app continues (section 10.2), this count includes the records of its earlier part.

    +----------------------------------------------------------------------------+
    | Controller OK fw 0.5.0 | Camera A OK | Camera B OK | 80 GB | NO BALL |ARMED|
    | [Connect]              | [Connect]   | [Connect]   | free  | Move it |287 s|
    |                        |             |             |       | 12 mm   |     |
    |                        |             |             |       | left    |     |
    | Session: driver-tests  Capture  reference 12 of 41                         |
    |   ball images in a row 37 / 100   first-trigger complete 38 of 40          |
    |   false triggers 2   attempts 41  missed 1   auto 41 min                   |
    +----------------------------------------------------------------------------+
    |   PASS    #0042   radar trigger   14:31:05     Club 7i  Ball normal  Jordan |
    +----------------------------------------------------------------------------+
    | Shot data:  | BALL  125.3  | VLA 17.8 | HLA 1.6 L | CLUB  85.2   | SPIN    |
    | ok          | mph 56.0 m/s | deg      | deg       | mph 38.1 m/s | 7100 rpm|
    | #0042       | measured     | measured | estimated | measured     | est. low|
    +----------------------------------------------------------------------------+
    | Club [7i]  Ball [normal]  Player [Jordan]  [L Apply]  [note field]         |
    +----------------------------------------------------------------------------+
    | Reference entry for   | Ball mph | Club mph | Launch ° | ... | [No reading]|
    | #0042: Enter saves    | [125.3 ] | [      ] | [      ] |     | [Undo ref.] |
    +-------------------------------+-------------------------------+------------+
    |                               |                               | Checks     |
    |        Camera A image         |        Camera B image         | ok frame A |
    |                               |                               | ok frame B |
    |                               |                               | ok flashes |
    +-------------------------------+-------------------------------+------------+
    |  Radar: Q and I, detector value, trigger, impact, flashes                  |
    +----------------------------------------------------------------------------+
    |  #0042 PASS 7i | #0041 FAIL no frame B | #0040 MISSED | #0039 PASS 7i      |
    +----------------------------------------------------------------------------+
    | [R Ready] [Esc Stop] [M Missed shot] [F False trigger] [B Bad capture]     |
    | [Ctrl+Z Undo]                                                              |
    +----------------------------------------------------------------------------+

The session row is one line in the window. The mock-up shows it in three lines because of the width of this page. For the same reason the mock-up shows the shot data row in three lines, with "deg" for the degree sign and with a short mark for the spin rate: in the window, the row has two lines (the number with its unit, then the marks), and the mark of the spin rate is "estimated, low confidence". When the window is too narrow for all of the session row, the texts become shorter in this order: first the reason why the app cannot arm, then the mode, then the session name, then the counts (also the count of the reference data) and the time for automatic extensions. A shorter text shows its start and "...". The tooltip gives all of the text. At a width of 1366 pixels, the counts and the time for automatic extensions are complete. The targets of the counts are in the tooltips (the row shows "/ 100" for the ball images in a row).

In the status row, the tee indicator has three lines at most. The arm state has two lines at most and is at the right. The free disk space is a badge in the free space between the connections and the tee indicator. Its colour is green when the space is sufficient, orange when the space is low, and red when the app cannot arm because of the space. Above 999 GB the badge shows TB (1 TB = 1024 GB, as Windows Explorer) with one decimal below 100 TB, for example "11.7 TB free". Thus the number has four characters or fewer. When the window is narrow, the badge shows only the number and "...". The tooltip gives the text of the core. Below it, in the same free space, are the button of the calibration and the badge of the link to OpenGolfSim ("OGS OFF", "OGS ...", "OGS OK" or "OGS ERR"; [OpenGolfSim output](opengolfsim-output.md), section 11). The time for automatic extensions is only in the session row. The status row has no other column: the window must also fit the screen when each character is 1 em wide (the test platform of CI on Windows has no fonts).

The verdict bar shows the reports of the record. When the tee watcher found the ball still on the tee after the shot, the app sets the false-trigger report itself (history source "auto"). The verdict bar then shows "FALSE TRIGGER (auto)", and the history shows "FT auto". Push F to remove the report, as for a report of the user. The verdict bar also shows the result of the ball-gone check (the `tee` object of the record, also when it comes later with the labels): "Tee: ball gone", "Tee: BALL STILL THERE", "Tee: not known" or "Tee: not checked". The tooltip gives the reason and the position of the ball when the gate opened. The record tab of the shot browser shows the same result and "FALSE TRIGGER (auto)". The verdict bar and the history also show if the OpenGolfSim output sent the record ([OpenGolfSim output](opengolfsim-output.md), section 11). A record keeps this state when the output goes off; a shot that was made while the output was off shows nothing. The labels and the reports have priority on the line: the text of the send state is cut first.

The shot data row is below the verdict bar and above the labels (issue #91). It shows the shot data of the record that the window shows, from the event `AnalysisWritten` of the live analysis (section 16.1). The code is `flopshot.ui.shot_data_row`. The texts of the values come from `flopshot.dataset.shotdata`, which the shot browser also uses.

- The row has five tiles: BALL (ball speed), VLA, HLA, CLUB (club speed) and SPIN (spin rate). Each tile shows the number in large letters, the unit and, below the number, the marks. The row is approximately 60 pixels high.
- A speed shows in mph in large letters and in m/s in small letters next to it. The files keep m/s. The HLA shows its side with a letter: `R` (to the right of the target line) or `L`.
- The marks are the status of the value ("measured" or "estimated") and "low confidence" when the confidence is below 0.8. An estimated number is also orange and italic, and a tile with a low confidence has a broken orange border. Thus the difference is not only a colour.
- A value with the status "none" shows "-", without a unit and without marks. A number that rounds to zero shows without a sign ("0.0", not "-0.0").
- At the left, the first line gives the result: "Shot data: ok", "Shot data: partial" or "Shot data: failed". A result from one camera adds "one camera" and the camera, for example "Shot data: partial, one camera (b)". The row shows the statuses that the analysis gives: with one camera, the ball speed, the VLA and the HLA are "estimated" at the best ([shot record format](shot-record-format.md), section 12.8). The second line gives the record number, the calibration ("nominal calibration" or the calibration identifier) and the time of the calculation.
- A record without values (no result, or a failed result without a value) shows no tiles. The first line is "Shot data: failed" (red) or "No shot data", and the second line gives the record number and the reason. These two lines use all the width of the row. A reason that is longer than the row shows its start and "..."; the tooltip gives all of it. The height of the row is the same with and without the tiles: the rows below it do not move. A result that has one value or more keeps its tiles, with "-" for each value with the status "none". The reasons: the reason of a failed result, the text of the core when no result was written, "a missed-shot record has no analysis", "the live analysis is off" (option `--no-live-analysis`; the window reads `CaptureApp.live_analysis`), "the record was not written", and "the session ended before the analysis was done".
- When a shot record is complete, the row shows "Shot data: analysis..." and "-" in each tile for that record: the tiles stay in the row from shot to shot. It does not show the values of the record before. The values come with the event `AnalysisWritten` of that record.
- The window keeps the shot data of the 10 records of the history, also for the records whose images left the memory. A click on a record of the history shows its shot data. The event of a record that the window does not show is kept and does not change the row. An event that comes during the end of the session is shown too. A record that still waits for its analysis when the app of the session ended gets "No shot data".
- A new session starts with an empty row ("Shot data: no record yet" and "-" in each tile).
- When the window is too narrow for all the texts of the row, the texts become shorter in this order: first the unit, the m/s text and the marks of each tile, then the result text at the left. A shorter text shows its start and "...". The tooltip of a tile gives all the texts of its value, and the tooltip of the result text gives all of that text. With the style of the app and a normal font, the short name and the number of each tile are complete down to a window width of 1100 pixels, and all the texts of the row are complete at 1366 pixels. With very wide fonts, the names and the numbers can also become shorter.

**The warning of the live calibration** (issue #411, owner decisions of 24 and 25 December 2026). The live analysis can use a calibration that is not complete. This state does not block the send of the shots to OpenGolfSim (section 16.1). Then the main window shows a warning that stays. It is not only a message. The window gets the state from the event `LiveCalibrationStatus` of the core. The warning shows while the two conditions are true:

- the OpenGolfSim output is on (`OpenGolfSimStatus.enabled`);
- the state of the event is one of the three states in this table. Each state has its own text.

| State | What the warning tells |
| --- | --- |
| `nominal` | No camera calibration applies: the analysis uses the default lens of another unit and one camera, and the shot data is estimated. If no session calibration applies (the usual case), there is no horizontal launch angle. In the rare case that a session calibration applies (`session_calibration_id` is not `null`: the analysis itself refused the camera calibration), the horizontal launch angle is estimated too, and the warning tells this. |
| `no_session` | The camera calibration is good, but no session calibration applies: the shot data has no horizontal launch angle. |
| `full` with the reason code `session_calibration_old_camera` | The shots still use the session calibration with the old camera calibration, because the app did not solve it again for the new one (section 16.1). The shot data has a horizontal launch angle. The first line names the state. The second line tells what the user must do: a new session calibration, or first the correction of the new camera calibration when that one cannot be used. |

The first line tells the state and its effect on the values. The second line gives the reason (the `text` of the event), for example that the calibration was made with another rotation. A line that is too long shows its start and "...". The two lines do not tell that a shot is sent, because the rules of the output decide that ([OpenGolfSim output](opengolfsim-output.md), section 4.1). The tooltip has the full text and these rules: a missing horizontal launch angle is sent as 0, and the switch "Send estimated values" of the OpenGolfSim tab decides about the estimated values. The tooltip tells the present position of the switch. With the switch off, the output does not send a shot with an estimated ball speed or launch angle, thus no shot of the mode `nominal`. It goes when one of the two conditions is no longer true, for example at the first `full` state after a session calibration. The modes `full` without a reason code, `synthetic` and `unknown` (the analysis thread did not answer yet) give no warning.

The reference panel (issue #140) is a row below the labels. Section 10.3 gives its functions. It is hidden until key D (or the automatic open). It hides again when the user leaves it with an empty Enter, when the session ends and when the mode changes. The code is `flopshot.ui.reference_panel`; the parse rules and the range warnings are in `flopshot.dataset.reference_entry`.

- At the left: the title and a status line. In the middle: one field for each field key of the session setting, in that sequence, with a short name and the unit above it. The tooltip gives the full name. At the right: the buttons "No reading" and "Undo reference". The buttons do not take the keyboard focus.
- While a field has the focus, the panel has a blue frame and the title is "Reference entry for #0042: Enter saves". The letter keys of the main window do not operate then. Without the focus the title is "Reference #0042: D opens", and with a typed text that is not saved "Reference #0042 not saved: D opens".
- A text that is not a value has a red border. A value out of the usual range has an orange border. The status line gives the text of the error or of the warning, the text "saved" with the values, or the text of a change that failed.
- The height of the panel (approximately 50 pixels) comes from the list of the message area. The images and the radar plot keep their heights. While the panel shows, the message area is lower by this height, and the list hides when less than 36 pixels stay for it (on a screen of 1366 x 768 pixels). The large line of the message area always stays. When the panel hides, the list shows again. Thus the window also fits 1366 x 768 pixels with the panel. The panel and the warning of the live calibration do not show together: in capture mode the output is off.

The window fits 1366 x 768 pixels with the shot data row: the minimum height of the images is 84 pixels and the minimum height of the radar plot is 92 pixels. The message area has no height that depends on its width: on a small screen it gives its height to the images. The large line of the message area is always one line, with the height of one line of its font: it is not cut at any window size. A message that is longer than the width shows its start and "..."; the tooltip gives all of the message, and the list below the line has the message too.

The label of each button shows the key first, then the function. Example: "R  Ready". A click on a button has the same function as its key (section 11). The buttons do not take the keyboard focus. Thus the space bar does not push a button.

A click on a record of the history shows that record. The keys F, B, L and N always change the last record. When the window shows an older record, the verdict bar tells this and gives the number of the last record. The note field (key N) starts with the note of the last record.

### 10.2 Other windows

| Window | Contents |
| --- | --- |
| Connection | Only at the start of the app without `--sim`, `--port` and `--tcp` (section 5): the controller (simulated, serial port or TCP), camera A, camera B and the camera mode. The stored connection is selected. Refer to the list below. |
| Start session | Name, players, current club, ball type, notes (location, light, setup). At the right: the mode of the session and the settings of the reference data (section 10.3). When the data root has sessions with no end: the offer to continue one of them (not with `--sim` or `--play`). Refer to "A session with no end" below. |
| Reference data settings | The menu "Session", "Reference data settings...": the settings of the reference data of the running session, with the same fields as the start-session window. The window does not block the other windows. "Save" sends `SetReferenceSettings`. The settings apply to the next entries; the stored values do not change. A text that the user typed in the reference panel stays when its field stays. If the unit of a typed text changed, a message tells the user to check the typed values. If the field of a typed text goes, a message gives the text. |
| Settings | Six tabs: Controller, Cameras, Session, Strobe, OpenGolfSim and Firmware. Refer to the list below. |
| Setup preview | The live image of each camera in stream mode, with a centre cross, a focus value and the tee zone tool. Refer to the list below. |
| Fault | Section 9. The power-off instruction is first, and the title is "STROBE FAULT. THE EMITTERS CAN STILL BE ON." when the text tells the user to disconnect the power supply. Only a click on its button or on the close button of its title bar closes the window. Esc, Space and Enter do not close it. After the close, the app tells the user to do the steps of the fault text before the next arm (the firmware can need a restart of the controller). |
| Shot browser | The recorded sessions and records, the labels, the statistics and the export (issues #39 and #40). Refer to the list below. |
| Calibration | The menu "Tools", "Calibration...". Two tabs: "Session calibration" and "Camera calibration" (code `ui/calibration_window.py`). [The camera calibration](calibration.md), section 10.1, gives the details. When the window closes (the Close button, the close button of the title bar, or Esc), the app releases it: the window stops getting the events of the core, its job runner stops, and the window is deleted. Esc also sends `Stop()` one time, through the main window. A window that is closed during its camera calculation stays until the calculation ends (the menu item shows it again); then the app releases it, if it is not shown again (issue #345). The window reads the picture folder (`capture.json`) when the user stops typing in the folder field (0.4 s) or leaves the field, not at each key. It reads the calibration store one time for each refresh of the list. |

The connection page (issue #422, `ui/connection_page.py`):

- Controller: "Serial port" with the list of the ports (name, description, USB numbers) and Refresh, "Simulator" (not the firmware, test cameras) or "TCP" with the field `HOST:PORT`. At the first start no port is selected: the user selects it. If the stored port has other USB numbers than at the last start, the page shows a warning.
- Cameras: a list for camera A and a list for camera B, and Refresh. Each entry has the name and the serial number or the path of a camera. If two cameras have the same serial number, their entries have the path. A camera with no serial number and no path cannot be selected. The entry "automatic" uses the sequence of the devices; this sequence can change after a restart, and then A and B can change places. A thread makes the list, because it can take some seconds. The page shows "Searching for the cameras..." during that time. The status line then shows the number of the cameras and the errors of the list (the tooltip has all of a long text).
- A stored port or camera that is not in the lists stays selected and has the text "not connected". The page does not replace it. If the system did not give the PnP data (the serial numbers and the USB location paths) or no list at all, the page cannot know if a camera is connected: the camera then has the text "not known if connected", and the status line tells that the identity of the cameras is not known at this time, or that there is no list.
- The options of the command line. A field that `--camera-a`, `--camera-b` or `--camera-mode` fixes shows the value of the option and the text "from the option --camera-a" (`--camera-b`, `--camera-mode`). The user cannot change it. "Exchange A and B" is off while `--camera-a` or `--camera-b` is given, because the device of the option cannot go to the other camera. The live images use the cameras of the options and the value of `--camera-stream-focus`, as the session does. The stored value of a fixed field does not change. One exception: if the user selects the stored device of the fixed camera for the other camera, the stored value of the fixed camera becomes "automatic", because one device cannot be stored two times. Connect refuses the same device for camera A and camera B also when an option gives it. The page can find that two different texts (a serial number and a path) are of one device only when the list of the cameras has that device.
- With `--no-cameras`, the lists of the cameras, Refresh, "Exchange A and B" and the live images are off, with the text "The cameras are off: from the option --no-cameras". The page does not make the list of the cameras and opens no camera. The stored cameras stay stored.
- "Exchange A and B" gives camera A the device of camera B, and camera B the device of camera A. With "automatic", it selects the devices that the sequence gives at that time.
- "Show the live images (opens the cameras)" is off at the start. While it is set, the page has the two cameras open in stream mode. It shows the frames without the stored rotation. It closes a camera before it opens the next one after a change of the selection, the exchange or Refresh. A camera that does not open shows the reason in its image area; Refresh tries again.
- The page closes only after the cameras are closed (Connect, Close, Esc, the close button of the window and Ctrl+C in the console). Thus the session can open them. If a camera does not close in 10 s, the page tells the user to disconnect the USB cable of the cameras, and it continues to wait. If the user closes the window or pushes Ctrl+C during the wait of Connect, the app ends as with Close.
- Camera mode: Stream (no watch frames, thus no tee watcher and no session calibration) or Trigger (the controller triggers the cameras).
- With "Simulator", the cameras and the camera mode are not enabled. The page keeps their selection.
- Connect is the default button. It examines the selection: an error shows a text and the page stays open. The page opens no port, sends nothing to the controller and never arms.

**A session with no end** (issue #428). After a crash, the app can continue the session ([shot record format](shot-record-format.md), section 6.1). The offer is a widget of its own (`ui/continue_offer.py`, `ContinueOffer`): the data root goes in, the folder of the selected session comes out. The start-session window shows it, but not when the app runs with the simulated controller (`--sim`) or with a played session (`--play`): section 10.1.

- The widget examines the data root in a worker thread. It completes the `.partial` records of each session with no end, then shows these sessions, the newest first: the start time, the number of records and of records that are not complete, then the name. A long name is shortened, and the tooltip has the full name. It does not show a session that an app has open. A damaged session folder gives a line in the log and is not shown. Without such a session the widget is hidden.
- "Continue the session" starts the session on the same path as a new session, with `SessionParams.continue_folder`. The values of the form are not used and not stored.
- "End the session" asks a question first (it gives the session name; the default answer is "No"). Then it writes the end of the session: `end_utc` is the time of its last event or of its last record (the later one). The app does not end a session without this action.
- For the selected session, the widget tells if the last session calibration can be used (`core/calibration.py`, `check_session_calibration`). The core gives the same text as a message after the start. It gives no such message when it can read no session calibration of the session. The text does not stop the continue.

| The last session calibration | What the app tells |
| --- | --- |
| There is none | "This session has no session calibration." |
| Its result file cannot be read | Do it again. An older one does not apply. |
| It failed | Do it again. An older one does not apply ([vision design](vision-design.md), section 11.1). |
| A movement of the unit after it is recorded (`movement.json` of a record) | Do it again. The state "moved" stays after the continue. |
| Its camera calibration cannot be read, or another camera calibration is active now | Do it again |
| All other cases | Its time, that no movement of the unit is recorded for it, and the limits below. There is no limit for the age. |

The limits of this check: only a record gets a file with its movement check. A movement that the app found on the watch frames, between two shots, is only in memory, so after a crash the app does not know it. The app also cannot know if the unit moved while the app was off. After the continue, the app does the movement check on the watch frames again with the same reference images, but this check does not find each movement. If the unit moved, the user does the session calibration again. The text tells all this.

What a continued session has again from its earlier part: the record numbers, the counts of the session row, the last 10 records in the history (their summaries, not their images), the labels of the last records (a report key changes the last record, also before the first new shot), the current club, ball type and player (those of the last record), the players, the arm time, the settings of the tee watcher, the session calibration with its reference images and its state, and the number of the controller start-up. The strobe is not armed: the user pushes Ready.

The mode and the reference data of a continued session (issue #140):

- The mode is the mode of its `session.json`, and the settings of the reference data are those of its `settings.reference`. The mode and the settings that the start-session window shows are for a new session only. The option `--opengolfsim` and the stored settings of the app do not change them either. Section 10.3 gives the effect on the OpenGolfSim output.
- The records of the earlier part keep their `reference.json`, and the count of the session row includes them. Until the first new shot, the last record of the earlier part is also the last record for the reference panel: key D opens the panel with its stored values. For the other records of the earlier part, use the shot browser.
- A text of the reference panel that was not saved before the crash is lost. The panel starts hidden and empty.

The core tells the user about these differences, and does not change them:

- The controller has other settings than in the earlier part (for example after a power failure). The app does not send the earlier settings.
- Camera A or camera B is not the camera of the earlier part.

The tabs of the settings window:

- Controller: the controller settings from `get`, with their ranges (controller link section 7.3). The app shows a number in a field with the limits of its range. It shows a list of permitted values as a choice. Apply sends only the values that the user changed. The app then reads the settings again. If the controller refuses a value, the window shows the text of the controller. New values from the controller do not delete a change that the user did not send yet: the field keeps the value of the user.
- Cameras: the exposure, the gain and the other controls of camera A and camera B, each with its range or "range not known". When controller flash settings are known, each camera box shows the required minimum exposure for the flash sequence (in microseconds and `log2 s`). When `exposure_unit` is `log2 s` (or when the camera has no settings yet because it is not connected), the box sets this minimum on the `exposure` field and updates it when controller settings change. If the camera reports an exposure below the minimum, the box shows that reported value in its note and keeps the field unchanged until the user edits it. If a connected camera has another `exposure_unit` or no `exposure_unit`, the box tells the user and does not limit the field. The device controls (DirectShow) are whole numbers. The image format is for information only. The box reads the camera settings again at each camera status (also at each arm and disarm) and with "Read again". A new read does not delete a change that the user did not send yet (issue #366, owner decision of 21 December 2026, as the Controller tab): the field keeps the value of the user, and the read value becomes the value that Apply compares with. A control of the last Apply whose field still has the sent value shows the value that the camera reports; an edit made after the Apply, with another value, stays. When the range of a control changes, an edit of that control that was not sent is dropped and the field shows the read value (as the Controller tab). A read without a range (for example while the camera is disconnected) does not change the range. Apply sends each value that is marked as changed, also an older edit that was not sent. The rotation of each camera (0 or 180 degrees) is a stored setting of the app: a change is stored at once and applies when the cameras open at the start of the next session (section 5). Without a preference store the rotation control is disabled. The tab also shows the rotation and the stream flag of "Focus" of the open camera.
- Session: the arm time (10 s to 600 s) and the arm time that the core uses now. The data root and the session folder are for information only. The club list is in the start-session window. The tab also has the tee watcher settings (issues #53 and #54): the tee watcher on or off, the watch flashes on or off, and the still time (0.5 s to 3 s, default 1.0 s). Apply sends the settings to the core (command `SetTeeWatch`) with the tee zones of the setup preview. The tee watcher does not go on without a tee zone. The tee watcher does not go on with the zones of an earlier session: check them in the setup preview and push "Save tee zones" first. With such zones and the tee watcher off, Apply sends nothing and keeps the values for the next "Save tee zones". The tab uses the settings that the core reports for the session (`TeeEvent.config`), also for a session that the app opened again. While the strobe is armed, the window tells you that the settings apply at the next arm. The tab also shows the tee watcher state of the core, and the reason when the tee watcher cannot operate.
- Strobe: the bench arm for the first-power procedure, with the warnings in red (the infrared radiation, "DO NOT LOOK AT THE EMITTERS", 100 mm or more). The arm time of the bench arm is 1 s to 600 s (default 30 s). The bench arm button operates only when the strobe is not armed and the app can arm. The button does not take the keyboard focus and has no key. A click opens a confirmation window. Its answers are "Yes" and "No" without a key letter. The default answer is "No". Enter, Space and Esc give "No". Only a click on "Yes" sends the bench arm, and only if the button still operates after the answer (the arm state did not change). After the bench arm is sent, the button does not operate until the arm state changes (or for 3 s). The tab also has a Stop button.
- OpenGolfSim (issue #61): the OpenGolfSim output ([OpenGolfSim shot output](opengolfsim-output.md), section 9). The menu "Connection" also opens it ("OpenGolfSim..."). The tab has:
  - Host and port (default `127.0.0.1` and `3111`) and the button Connect / Disconnect. Connect checks the values with `validate_endpoint`. A bad value shows an error below the fields and sends nothing. Connect sends `SetOpenGolfSim` with the output on; Disconnect sends it with the output off. While the output is on, the host and the port are locked: to change them, push Disconnect first. A host that is not this computer gives a warning (the shot data goes to another computer); the app does not block it.
  - "Send estimated values" (`allow_estimated`, on by default) and "When a shot has no spin" (`spin_if_none`): "Do not send" (default), "Send a default spin" with its rpm (0 to 15000), "Send 0 rpm". The tab tells that a club gives the spin of a shot, and that a shot without a measured direction goes with HLA 0 and a note. A change applies at once: while the output is on, the app sends `SetOpenGolfSim` again with the same host and port, and the connection stays.
  - The status area, from `OpenGolfSimStatus`: the connection state in words and colour (OFF grey, CONNECTING orange, CONNECTED green, DISCONNECTED red with the reason and the reconnect rule), the last sent shot (the record number or "Test shot", the ball speed in mph and m/s, VLA, HLA, spin, spin axis, the notes of the rule of the values and the answer of OpenGolfSim), the result event of OpenGolfSim, the last shot that was not sent with its reason, and the last error. The values and the notes of the last sent shot come only from `OpenGolfSimStatus.last_sent_shot` ([OpenGolfSim shot output](opengolfsim-output.md), section 9): the payload that the bridge gave to the output, after the rule of the values. Thus they belong to the shot that went; a later change of a switch or of `analysis.json` does not change them, and the tab reads no record file. A new session clears the status area. The last error goes when the connection is back.
  - "Send test shot" sends `TestOpenGolfSim` with the test shot (150 mph, VLA 12.5 degrees, HLA 0, 2500 rpm, spin axis 0). It operates only while the status is CONNECTED. The button has no keyboard focus. The tab and the tooltip tell that OpenGolfSim plays it as a real shot in its session. After the click the tab says "Test shot queued"; the result comes from `OpenGolfSimStatus.last_test_shot`: "Test shot sent" with the answer of OpenGolfSim, or "Test shot not sent" with the reason. The next result replaces it; Disconnect and a new session clear it.
  - "Send the last shot again" (issue #425), with the number and the send state of the last shot record. The menu "Connection" has the same action after "OpenGolfSim...". It sends `SendOpenGolfSimAgain`; a question comes first when OpenGolfSim has the shot or possibly has it ([OpenGolfSim shot output](opengolfsim-output.md), section 12.2).
  - The rpm field applies a typed number on Enter, on the loss of the focus or with the arrows, not each part of it. A bad port gives "The port is a number from 1 to 65535." (ASCII digits only).

  The output belongs to the core of a session. The main window keeps the settings and the wish of the user for the run of the app (`OpenGolfSimControl`): when a session starts and the user turned the output on, the app sends `SetOpenGolfSim` again (only for a session in OpenGolfSim mode, section 10.3). Without a session the tab shows "NO SESSION". At each start of the app the output is off. Only the option `--opengolfsim` of `flopshot` turns it on at the start (the tab shows it as on). The preference store keeps the host, the port and the switches (when the user pushes Connect or changes a switch). It never keeps the host and the port of `--opengolfsim-host` and `--opengolfsim-port`: the app uses them for this run only. With `--opengolfsim` and a host that is not this computer (of the option or of the store), the main window gives a warning in its message area.

  The store never keeps "on", although issue #61 asks to save the settings. This is a safety decision: the app never connects to OpenGolfSim (and never sends a shot into its session) without an action of the user in this run, Connect or the option `--opengolfsim`.

  The UI thread never opens a socket and never reads a record file: the core thread and the worker of the output do the network work, and the status gives the values of the last sent shot. The only file work of the UI thread for the tab is the write of the small preference store (on Connect and on a change of a switch).
- Firmware (issue #195): the firmware update of the controller from a local file. The tab uses the module `flopshot.firmware` (the same steps as the command `flopshot-firmware-update`, [host README](../host/README.md), section "Firmware update"). The main window keeps the state of the update for the run of the app (`FirmwareUpdateControl`, ui/firmware_panel.py); the texts and the rules are in ui/firmware_view.py. The tab has:
  - "Controller now": the state (NO SESSION, NOT CONNECTED, PORT OPEN, NO ANSWER, CONNECTED, RELEASED), the firmware and the protocol version, the port and, from protocol version 7, the start failures and the reason of the last reset (for example "All parts started. Last reset: power on."). The values come from the last `LinkStatus` of the core (its `hello` record and `port`). The tab sends no command and opens no port for them. PORT OPEN is a port without a `hello` record (an empty board, a damaged firmware, an old firmware, the ROM download mode). The tab then tells the rule of the update: without a `hello` record it loads a file only if the port is the USB connector of the controller (USB Serial/JTAG, USB 303A:1001) and the port sends nothing; else it refuses. The tab also shows the USB identity of the port (`lookup_port_identity`: the system list of the ports, no open; the control reads it one time each time the state becomes PORT OPEN or NO ANSWER). NO ANSWER is a controller that does not answer while the port stays open (section 12). The rule of the update is the same as for PORT OPEN. A port with a known identity that is not 303A:1001 stops the Update button ("The port is not the USB connector of the controller ..."). With the simulated controller (`--sim`), the tab shows "SIMULATED CONTROLLER" and the Update button does not operate: "The simulated controller has no firmware to load."
  - "Firmware file": "Select file..." opens a file window in the last folder (the preference store keeps the folder, key `firmware/last_folder`). Nothing comes from the network. A worker thread checks the file (`inspect_image`); a file of more than 16 MB is refused before it is read. A good file shows the project, the version, the build date, the ESP-IDF version, the size, the SHA-256 and the result of the `.sha256` file next to it. A file that is not FlopShot firmware shows "REFUSED:" and the reason of the check. There is no override.
  - "Update": the NOTICE (plain text, no confirmation; owner decision): the strobe rules of the firmware do not operate while the chip is in reset and in the ROM download mode, and the text of `SAFE_SHUNT_TEXT` of the module: fit the SAFE shunt (J10 pins 1-2) for every firmware update until FLASH_CMD and ARM are measured on the board, and park it again (J10 pins 2-3) after the update. Then the button "Update..." and, next to it on one line, each reason that the button does not operate: an update that runs, the update cannot start (`Flasher.unavailable()`: a packed app or no esptool; the control keeps the result for each flasher object, so the check does not run for each refresh, and the app does not release its port for an update that cannot start), no valid file, no session, the session starts or ends, the simulated controller, no port known, a link that is not a serial port, a PORT OPEN or NO ANSWER port that is not the USB connector, the strobe armed (also the bench arm), and a stop that the controller did not confirm ("wait for the controller to confirm the stop"). The state "stopped" with `armed` False does not stop the update: this is the state at the session start, before the controller reported its strobe state. Then `update_firmware` reads the strobe and sequencer state of the firmware itself and refuses while the strobe is armed. The button has no keyboard focus.
  - A click opens a confirmation window: "Controller: 0.5.0 (protocol 3) -> file: 0.6.0", a downgrade or the same version in capitals, the port, that the controller restarts and the app disconnects during the update and connects again after it, and one line of the NOTICE: "Fit the SAFE shunt (J10 pins 1-2) now. Park it again (J10 pins 2-3) after the update." The answers are "Update" and "Cancel". The default answer is "Cancel" (Enter, Space and Esc). After "Update", the control checks all the rules again.
  - The update: the control sends `ReleaseController(release=True)`. The core refuses it (answer `ControllerReleased` with `ok` False and the reason) while the strobe is armed, while an arm command is not answered, while a shot record or a dump is open, while the session ends, or when the port is released already. Else the link client closes the port and does not open it, send a line or reconnect until the port is taken back (also not on "Connect the controller again"), and the core sends `ControllerReleased(released=True, ok=True)` and a `LinkStatus` with `released` True. The arm manager refuses each arm while the port is released ("The controller port is released for the firmware update."). The control waits for this answer (5 s at most, then REFUSED). Then a worker thread runs `update_firmware` on the port of the last `LinkStatus`. `update_firmware` checks the controller again (strobe and sequencer state), sends `stop`, closes the port, and esptool writes the file. The tab shows a progress bar (the six stages of the update) and the stage text. Cancel operates only before the write starts.
  - At the end (also after an error in the worker thread, which gives FAILED) the control sends `ReleaseController(release=False)`: the core sends a `LinkStatus` (not released, not connected, "The app connects to the controller again.") at once, so that the tab and the status row do not show RELEASED also if the controller does not come back, and it connects again with the same path as the menu "Connect the controller again". The tab shows the outcome: UPDATED (with the confirmed version), WRITTEN NOT CONFIRMED, WRITTEN PROTOCOL NOT SUPPORTED, FAILED, REFUSED or CANCELLED, with the text of the result. "Show details" shows the notes and the output lines of esptool.
  - The recovery text after FAILED follows `UpdateResult.download_mode_likely` of the module. True (the chip is probably still in the ROM download mode, for example the port disappeared while esptool talked with the chip): "the chip is probably still in the ROM download mode", keep the SAFE shunt fitted, push Update again. False (esptool reset the chip, also after a failed write or verification: the board possibly has a part of the file and sends no `hello` record): no recovery text; the outcome text of the module tells what to do. None after a failure in the write (esptool did not get an answer from the chip, or an error of the flasher): "The state of the chip is not known", and if the controller then sends no `hello` record: fit the SAFE shunt, do the BOOT and RESET steps, then push Update again. A failure before the write did not touch the chip: no recovery text. The tab does not repeat the BOOT and RESET steps when the outcome text has them.
  - The tab adds one line where the text of the module is for the command: after UPDATED, "The controller has new firmware. End this session and start a new session before you record shots."; after a busy port (the module says "Close the FlopShot app ..."), that another program holds the port (close serial terminals and the esptool-js page); after a refusal for an armed strobe or a sequencer that is not IDLE (the module says "End the session ..."), push Stop and wait for the confirmation.
  - The update and the session: the new firmware starts with its default settings. When the app takes the port back, the core finds the restart of the controller (a new `boot` value) and does the steps of section 7.2: not armed, it measures the clock relation again, and it sends the session settings again (with a `settings` event in `events.jsonl`). `session.json` keeps the `hello` record of the first connection (the old firmware); the shot records after the update have the new firmware version and the new restart count. For this reason the tab tells the user to start a new session. If the new firmware renamed or removed a setting of the session, the restore gives an error message for that setting, and the controller uses its default value. While the port is released, the core refuses the settings commands ("Not sent: the controller port is released for the firmware update. Change the settings after the update."). The message area of the main window gets one line: info for UPDATED and CANCELLED, warning for REFUSED and NOT CONFIRMED, error for PROTOCOL NOT SUPPORTED and FAILED.
  - While an update runs (from the release request to the end): the settings window does not close (the Close button and the close button of the title bar give "The firmware update runs. Wait for its end, then close the window."), the main window does not close and does not end the session, the Ready key and the bench arm do not send an arm command, and the tab tells so. Ctrl+C in the console closes the app after the update.

  The update needs a session: only the core of a session holds the port, and the tab uses the port of its link. Without a session, use the command `flopshot-firmware-update`. The UI sends only `ReleaseController` for the update; it never sends an arm command. The core does not write the release into `events.jsonl` (no change of the shot record format).

The settings window can open without a session. A command that the app cannot send (no session) gives the text "No session: not sent." The window reads the controller settings again when the next session starts.

Esc in the settings window sends `stop`. The window does not close. Use the Close button to close it.

The setup preview:

- It opens only while a session runs. The menu item does not operate without a session. If the core does not get the open command, the window closes at once.
- While the window is open, the core keeps the cameras in stream mode and does not arm the strobe. When it closes, the cameras go back to the camera mode of the session.
- It closes at the end of the session, also when the end has an error.
- It starts with the last status of each camera.
- The focus value is the mean of the squared gradient (5 x 5 Sobel) in the centre quarter of the image. Turn the lens until the value is at its maximum. The "best" value is the largest median of 5 frames in a row. Thus one noisy frame does not set it.
- When no new frame arrives for more than 1 s, the view shows "-- fps" and the time without a new image.
- The app does not decode a JPEG frame when the size in its header is not the size of the frame.
- The UI thread does not decode the frames (issue #367). One worker thread for each camera decodes the JPEG, calculates the focus value and scales the image to the size of the view. The worker keeps only the newest frame: a frame that waits is replaced by a newer frame. The UI thread reads the frames 15 times each second, counts them (the frames per second and the time without a new image), gives each new frame to the worker and shows the newest result of the worker at the next read. Thus an image shows at least one read (66 ms) later than with a decode in the UI thread, and later again when a decode takes more time than one read. When the camera gives no frame, a result of an older frame is not shown. After an error of a frame read, the error text stays for that read (a result of the worker shows at the next read). When the window closes, it sends `SetPreview(open=False)`, sets the stop mark of each worker, and then waits for the workers 0.25 s at most for all of them together (`WORKER_JOIN_S`). A worker that is still in a decode after this time stores nothing and ends after the decode. A window that is deleted with its parent window also stops its workers.
- The tee zone tool (issues #53 and #54): each camera image has one tee zone, a circle in image pixels. Click the centre of the tee on the image, and drag to set the radius. A click without a drag sets the centre and keeps the radius (a new zone gets a radius of 60 pixels). You can also type the centre and the radius below the image. Clear removes the zone of that camera.
- "Save tee zones" sends the zones to the core (command `SetTeeWatch`). For each camera with a zone, it also sends the image size and the radius of the ball image: the median of the last radii of a ball in the zone (the last 3 s, at least 3 values). The detector then accepts only a ball of 0.75 to 1.3 times this radius. If the preview did not measure a ball for a camera, the window says "Put a ball on the tee to measure it". The zone is saved without a ball radius, and the detector uses the radius range of the settings. To measure the ball, the preview detector always uses the radius range of the settings. A zone that is not saved shows as a dashed circle. A saved zone shows as a solid circle. When you save a zone, the tee watcher goes on, except when you set it to off in the settings window in this session. When you save without a zone, the tee watcher goes off. While the strobe is armed, the settings apply at the next arm.
- A new session starts with the tee watcher off. The app keeps the last saved settings for the next sessions. The setup preview and the settings window start from them, but the app does not send them: check the zones, then push "Save tee zones". The app puts each remembered value in its range (for example the still time 0.5 s to 3 s).
- If the image of a camera has a different size from the size of its saved zone, the window tells you. A zone that is not fully in the image moves into the image (also a typed value); the numbers show the zone that the app uses, and the zone is not saved.
- When the tee watcher detector is available, the image also shows the ball that the detector finds in the stream frames, the state of the camera (for example "ball still 1.2 s") and the position of the ball from the zone centre. The app gives the detector a maximum of 5 frames each second for each camera. If the detector is not available or stops with an error, the images show only the zones.

Esc in the setup preview sends `stop` and closes the preview.

The shot browser:

- The menu "Tools" opens it. It opens also without a session and while a session records. The app opens one shot browser only.
- Left: the sessions (select one or more) and the filters: verdict (pass, fail, missed), club, ball, player, false trigger, bad capture, failed check, date range and the text of the note, and three filters of the reference data (below). Each filter field lets through the records that have one of its selected values. All filter fields must agree. The entry "(none)" of club, ball and player lets through the records without a value. The count gives the shown records and the records of the selected sessions. The Find box shows only the sessions with its text. A session that the Find box hides is not part of the selection.
- Middle: the records table. Click a column title to sort. Select one or more rows.
- Tab "Record": the images (with zoom), the checks and the radar plot of the selected record, read from the disk. The labels of the selected record: club, ball, player, note, false trigger, bad capture and Undo. Undo is available only when the record has a change of the user or the automatic false-trigger report (history source "auto"). The labels line shows "FALSE TRIGGER (auto)" for the automatic report. With more than one row selected: club, ball and player for all of them, "Mark bad" and "Mark good" (`reports.bad_capture`). The app asks before a change of more than one record. The browser does not delete a record. The record tab never shows a record that is not selected.
- Tab "Record", shot data (task V5-T3, issue #92): above the images, the tab shows the shot data of the selected record. This is the best analysis result of the record ([shot record format](shot-record-format.md), sections 12.2 and 12.10), which the index read. The first line gives the result (`ok`, `partial` or `failed` with the reason), "one camera" with the camera when the result is from one camera only, and at the right the result file, the run, the origin and the analysis version. Then the tab shows all six shot data keys: ball speed, vertical launch angle, horizontal launch angle, club speed, spin rate and spin axis. Each key has its value, its status (measured or estimated) and the mark "low confidence" when the confidence is less than 0.8. A speed shows in miles per hour first, then in m/s. A key without a value shows `-`. The tooltip of a value gives the long name, the method and the confidence. If a cell is too narrow, the number has the priority: the name becomes the short name (for example `VLA`), and the number with its unit stays complete while the cell is wide enough. The last line gives the names of the quality flags. Its tooltip gives the text of each flag. If a result file of the record does not count (for example, a file of a later format: a newer result exists), the last line starts with a note about that file, before the names of the flags. Thus a long list of flags does not cut the note. A record without a result shows "No shot data": a shot record that the analysis did not examine, and each missed-shot record. If a result file is there but the app cannot read it, the line gives the file and the type of the error. The records table has no column for shot data. The texts of the values come from `flopshot.dataset.shotdata`, as in the main window.
- The browser reads the records again after each new record, each label change and each new analysis result (event `AnalysisWritten`) of the session that this app records. Thus the record tab and the statistics show the shot data of a shot a short time after the capture: the record stays selected, and its images are not read again. The button "Read again" reads the list of the sessions and the selected sessions again: it finds the records and the analysis results that a different program wrote, for example the replay tool `flopshot-analyse`. This read never changes a label field that the user edits: a field with the keyboard focus, a text that the user changed and did not send, or a value that waits for its change.
- A change of a record of the session that this app records goes to the core (command `EditRecordLabels` with a request number). The storage writer writes it, in sequence with the label keys. The core sends one answer for each command (`LabelEditResult`). The browser shows a refusal of the core in its message line, and the field shows the stored value again. A change of the running session waits until the core answered the change before it. Thus the change starts from the labels that the core accepted. The browser shows the labels of `LabelsChanged` until `labels.json` has them.
- For a record of a different session, the browser takes the session lock for the time of the change. If a different app holds the lock, the browser shows an error and does not change the record.
- Tab "Record", side tab "Reference" (issue #140): the editor of the reference data of the selected record (a shot or a missed shot, one record only). It is next to the side tab "Labels". The code is `ui/browser_reference.py` and `dataset/reference_edit.py`.
  - The fields have the parse rules, the range warnings and the keys of the reference panel (section 10.3). "Save" (or Enter) writes all the values, "No reading" (or Ctrl+D) marks the record, "Clear" removes the reference data, and "Undo" (or Ctrl+Z) sets the state before the last change of the record again. The history of the file stays.
  - The units and the fields come from the settings of the session of the record. A stored value keeps its unit. A record that has reference data keeps its device and its ball type; a record without it gets those of the settings.
  - A record of the session that this app records: the change goes to the core (command `EditRecordReference`), in the two modes of the session. A record of a different session: the browser writes the file with the session lock, as for a label.
  - The browser makes the change from the data that it shows. If the file changed after the browser read it, nothing is written: the editor tells it and shows the new data. If the write is refused or fails for a different reason (another app has the session open, the disk is full, the session ended), the editor tells the reason and keeps the typed values: push Save again. The editor also shows a change of the reference panel of the main window.
  - Esc in a field sends `stop`, as in all windows, and saves nothing. The browser does not close while a change waits.
  - **Comparison with the shot data** (issue #144): a table below the editor. For each stored value it shows the value as the device showed it (with its unit and side letter), its kind ("meas." or "calc."), the FlopShot value of the best analysis result, and the difference FlopShot minus reference in the unit and with the sign of FlopShot. A field that FlopShot does not calculate has no FlopShot value. A grey difference does not count in the comparison report, because one of the two values is not measured, or because the record has the report "false trigger" or "bad capture". The table gives the answer of the report ([data set export](dataset-export.md), section 10.2). Thus the browser does the full check of the analysis results of the selected record, as the report. The index does a lighter check. If the report refuses a result, the table shows no FlopShot value and the tooltip gives the reason, also when the tab shows the shot data of this result. A difference that rounds to zero has no sign and no direction word. The tooltip gives the full text. The sign rules of the device are not confirmed. The table takes no keyboard focus. The code of the texts is `dataset/reference_view.py`.
- Reference data in the records table and in the filters (issue #144): the column "Reference" shows "values", "no reading", or "file error" when `reference.json` cannot be read; the tooltip gives the values or the reason. The filter "Reference" (any, yes, no) selects the records with values or with the mark "no reading". The filter "No reading" selects the records with this mark, or the others. The filter "Ref. source" selects the sources (`manual`, `import`, `live`). They operate together with the other filters. A record whose file cannot be read counts as a record without reference data. After a change of the reference data in the browser or in the main window, the browser reads the session again, thus the column, the filters and the statistics are correct. The record can then leave the table.
- Tab "Labels" (task V9-T2, issue #107): the labelling view. A person marks the ball images and the club head images in the frames of the selected record (`annotations.json`, [shot record format](shot-record-format.md), section 5.9). The code is in `ui/label_panel.py`, `ui/label_canvas.py` and `ui/label_model.py`. The rules:
  - The view shows one frame of one camera at a time: camera A first, then camera B, in the frame order. Only a frame with the status `ok` and an image shows. At the last frame, "next frame" selects the next row of the records table; at the first frame, "previous frame" selects the row before it (and shows its last frame). The view gets the record that the tab "Record" read. It reads `annotations.json` only while the tab is shown.
  - The view draws the current items of the frame: a ball circle with its centre, a club box with its club point, and the id of each item. The colour gives the source: a person green, the finder orange, a VLM violet. The selected item is yellow. A change that is not written yet has a dashed line. The list at the right gives each item with its values, its source and its confidence, the state of the frame for each kind (section 5.9.6) and the image tags.
  - **Draft.** A move, a change of size, of `flash`, of `at_rest` or of `partial` stays in the view until the person confirms the item (Space), selects another item, goes to another frame or completes the frame. Then the view writes it: a correction if the geometry changed, else a confirmation (section 5.9.5).
  - **Object of two sources.** A confirmation, a correction or a removal includes the current items of the other sources that agree with the item: two ball circles agree if the centres are within 3 pixels and the radii within 2 pixels; two club boxes agree if each edge and the club point are within 3 pixels (`label_model.BALL_CENTRE_AGREE_PX`, `BALL_RADIUS_AGREE_PX`, `CLUB_AGREE_PX`).
  - **Complete a frame (Enter).** The person tells that the items of the view are correct and complete, for the kinds ball and club (Shift+Enter: ball only). Each current item of a different source gets a confirmation, or a correction if it has a draft of a changed geometry. Then the next frame shows. Thus a frame with correct items of the finder needs one key. A human item of the same object is replaced in the same command (no second human item for one object). A frame that a person completed before, without a new item of a different source, gets no second examination: Enter only shows the next frame. Before the write, the job reads the file again: if a different program added an item of a completed kind, the view does not write, shows the frame again with the new items and tells the person.
  - **Tag keys.** A tag key removes the human tag of that name. If the frame has the tag only from a different source, the key confirms it. Else the key adds a human tag.
  - **Undo** (Ctrl+Z) undoes the last change of a person in the record (section 5.9.7). A second undo is the redo.
  - **Writes.** Each change is one command of the image label store, through `AnnotationEditor` (task V9-T1), in the worker lane of the record (the order of the changes stays). The view applies the command to its copy at once, so that the next key starts from the new state. When all writes are done, it reads the file again. If the store refuses a command (a different program changed the file) or a write fails, the view reads the file again, shows its items and tells the person (section 5.9.6, "Completion fails"). The browser does not close while a write of the view is not done.
  - **Mouse.** A click selects an item. A drag of the selected item moves it. A drag of the edge of a ball circle changes the radius. A drag of a corner of a club box changes the box. A drag of the club point moves the point (it stays in the box). A drag on the image outside the items adds a ball circle (centre at the press) or a club box (two corners): the keys B and K select which. Wheel: zoom. Right or middle drag: pan.
  - **Finder labels** (task V9-T3, issue #108, `flopshot/labelling/finder_labels.py`). The key R (or "Finder: frame") runs the first detector (`classic`, vision design section 7.3) on the shown frame. "Finder: selected records" runs it on each frame of the selected shot records, in the file worker of the browser; a second click stops it after the record that runs. The result is written with `examine` of the image label store: one examination of the kind ball and one of the kind club for each frame with a usable image, with the source `"finder"` and `source_version` `"<detector> <version>"`, for example `"classic 1.6.0"`. A ball observation gives a ball circle with its confidence (`flash` and `at_rest` `null`). An observation with `merged` true gives the tag `balls_overlap`, not a ball circle (vision design section 7.4). A club observation gives a club box with its club point. `partial` is true when the circle or the box goes out of the frame. "Finder: selected records" skips a frame that the same detector version examined before; R always runs again (the new examination outdates the older items of the same version, shot record format section 5.9.6). The detector gets the real camera calibration and session calibration of the session if the host has them, else the default lens (vision design section 11.4). It never uses the synthetic calibration (it reads `truth.json`). The person then confirms or corrects the items (Enter, Space). The browser does not close while the finder runs.
  - **VLM labels** (task V10-T2, issue #112, `flopshot/labelling/vlm_batch.py`, `ui/vlm_dialog.py`). "VLM: selected records" sends each frame of the selected shot records to a vision language model (the VLM labeller of task V10-T1, [vision plan](vision-plan.md), Vision 10) and writes its labels with the source `"vlm"`. The function is off by default. Before each run, a dialog tells that the images go out of the computer: it names the service, the backend and the model. The dialog also has the settings: on or off, backend, model (empty: the default model of the backend) and the timeout of one frame (5 to 900 s, first value 120 s). The run starts only when the person switches the labeller on and clicks "Send the images". The settings are in the preference store of the app (key `vlm`). They never contain an API key: the keys stay in the environment. The run uses the file worker of the browser; a second click stops it before the next frame (a call to the model that runs is not interrupted; the timeout limits it). The rules:
    - For each frame: the labeller gets the image file. No session lock is held while the model works. Then the job reads `annotations.json` again, makes the command with `examine` (source `"vlm"`, `source_version` = the model name that the service gives, `prompt_version` = the version of the request text), and writes it with `AnnotationEditor.submit`. The editor takes the session lock for this one write (shot record format, section 5.9.9). The new examination outdates the older items of the same model in the frame (section 5.9.6).
    - A frame is skipped if it has a current `"vlm"` examination of each kind with the same model and the same prompt version. The model name that the service gives can be different from the name of the settings (for example `sonnet` gives `claude-sonnet-5-5`). Thus the app keeps the names that the service gave for each backend and model (key `vlm_served_names` of the preference store, maximum 10 names) and the skip uses them.
    - A failed frame (an error of the service, an answer that is not usable, a write that the store or the lock refuses) is counted, and the run continues. After 5 failed frames in a row the run stops (`MAX_FAILURES_IN_ROW`): the service is possibly not available. A missing package, tool or key (`LabellerUnavailable`) stops the run at once. The failure texts never contain an API key.
    - The message line shows the progress ("frame n of N") and, at the end, the number of frames labelled, skipped and failed, and the first failure. The browser does not close while the run is not done.
  - The keys are in section 11 ("Keys of the labelling view").
- Tab "Review queue" (task V9-T4, issue #109): the frames that a person must look at, for the records that the filter shows. "Make the queue" reads `shot.json` and `annotations.json` of each shot record (`read_annotations`) in the file worker of the browser; a second click stops it. The queue is a picture of the files at that time. The code: `flopshot/labelling/review.py` (no Qt) and `ui/review_panel.py`. The reasons, from the most important (the rows are in this order):
  1. A newer source does not agree with the person: a person completed the frame for a kind, and a source examined the frame for that kind after the person (a larger id). The current items of that source do not agree with the current human items (shot record format, section 5.9.6, "Examination after a person").
  2. Two sources do not agree: no person completed the frame for a kind, and the current items of two sources for that kind do not agree.
  3. Low confidence: no person completed the frame for a kind, and a current item of a source has a confidence less than 0.5 (`review.LOW_CONFIDENCE`, first value).
  4. No image label: no source examined the frame for ball, and the frame has no current ball circle or club box.
  5. Not checked by a person: a source examined the frame for ball, but no person.

  The agreement uses the limits of shot record format section 5.9.5. For each source, the queue compares only the version with the newest current examination of the kind in the frame. A check box for each reason shows or hides its rows. A double click or Enter on a row shows that frame in the tab "Labels" (the row of the record is selected in the table). In the labelling view, the key N shows the next row of the queue.
- Tab "Statistics": the statistics of the selected sessions, one row for each count. "Save CSV" writes one row for each session (UTF-8 with a byte order mark for Excel). "Save report" writes an HTML page with charts. The default folder is `<data root>\reports`.
- Tab "Statistics", shot data (task V5-T3, issue #92): for each selected session and for the total, the rows "Shot data: ok", "Shot data: partial", "Shot data: failed" and "Shot data: no result" count the shot records by the result of the analysis, and "Shot data: one camera" counts the results from one camera only. Then two rows for each shot data key give the mean and the standard deviation of the measured values (for example "mean 52.00, SD 2.00"), and the number of measured and of estimated values (row "<key>: values"). The texts are short, because a column of the table is not wider than 280 pixels; the tooltip of a cell gives its full text. The standard deviation is the sample standard deviation (divisor n - 1). A key without a measured value has no mean, and a key with fewer than 2 measured values has no standard deviation. The statistics, the CSV file and the report keep the units of the files: m/s, degrees and RPM. The CSV file and the report have the same values (section 16).
- Tab "Statistics", reference data (issue #144): the row "Reference data" counts the records with reference data, and "Reference: no reading" those of them that the device did not read. The CSV file has them in the columns `reference_records` and `no_readings`, and the report in the table of the counts.
- Synthetic sessions ([shot record format](shot-record-format.md), sections 6.1 and 13): the sessions list and the records table show `[synthetic]` after the name of the session. At the start, the browser selects the newest session of real shots, not a synthetic session. The total of the statistics does not count the records of synthetic sessions when real records are selected too. The summary line gives their number. The statistics of synthetic sessions only start with "Synthetic:". The CSV file and the report mark each synthetic session.
- "Export the shown records": the export takes the records that the filter shows. Select "Manifest only" or "Manifest and a copy of the files", and a new folder. The default folder is `<data root>\exports`. The window shows the progress and the result. The manifest has the shot data of each record ([data set export](dataset-export.md), section 6.6), and the result line gives the number of records with shot data. It also has the reference data (data set export, sections 6.8 and 6.9), and the result line gives their number.
- The questions and the file windows of the browser are not modal. Thus the Stop button of the main window operates while they are open.
- The browser does its file work in its own threads. Thus the capture does not wait for the browser. After a record of the session that this app records, the browser calculates the statistics again only for that session and for the total. A burst of label changes (a change of many records) changes the table one time.
- The browser does not close while an export runs or while a label change is not complete. The main window asks the browser before it closes. If the browser cannot close, the main window does not close.
- The keys of the main window do not operate in the browser. Esc in the browser sends `stop`. The browser stays open.

### 10.3 Capture mode and OpenGolfSim mode

Issue #138 defines the two modes, and issue #140 made the code. The mode, the settings and the data are in `settings.mode`, `settings.reference` and `reference.json` ([shot record format](shot-record-format.md), sections 5.10 and 6.1). The code of the core is `core/referencing.py`.

- **Capture mode**: the app records the shots, and the user can type the reference data of each shot. The reference data is the shot data of a second launch monitor.
- **OpenGolfSim mode**: the app records the shots and can send the shot data to OpenGolfSim.

| Function | Capture mode | OpenGolfSim mode |
| --- | --- | --- |
| Records, labels, live analysis | Yes | Yes |
| Reference panel (key D, or automatically after a record) | Yes | No. Key D gives a message: the panel is for capture mode only. |
| Edit of the reference data in the shot browser | Yes | Yes. It is a change of recorded data. |
| OpenGolfSim output | Off. The core refuses to turn it on. | As section 10.2 tells: on only after Connect or with the option `--opengolfsim` |

Rules:

- The mode is a setting of the session: `settings.mode` in `session.json`. The user selects it in the start-session window. The window starts with capture mode selected.
- The option `--opengolfsim` of `flopshot` makes OpenGolfSim mode the mode of each new session of the run: the start-session window starts with this mode selected, and the user can change it. At the start of each new session in OpenGolfSim mode the app turns the output on, as before. (As before, Disconnect ends this: the output then stays off until Connect.)
- The user can change the mode during the session, in the menu "Session" of the main window. The app writes each change to `session.json` and as a `settings` event.
- The main window shows the mode in the session row.
- When the mode becomes capture mode, the core turns the OpenGolfSim output off. While the mode is capture mode, the core refuses `SetOpenGolfSim` with the output on, and a message tells the reason. Thus a capture session does not send shots into a round of the simulator. The core also refuses "Send the last shot again" in capture mode. The tooltip of the OpenGolfSim badge and of this action tells the mode. [OpenGolfSim shot output](opengolfsim-output.md), section 9 ("Mode"), gives the effect of the mode on each part of the output.
- A session that starts in capture mode, and a change to capture mode, clear the wish "output on" of the run (section 10.2). The app then sends no `SetOpenGolfSim` with the output on. A Connect of an earlier session does not apply after that. (With the option `--opengolfsim`, the next new session in OpenGolfSim mode turns the output on again: the rule above.)
- When the mode of an open session becomes OpenGolfSim mode, the output does not start automatically. The user pushes Connect, also if the output was on before.
- When the app continues a session with no end (section 10.2), it uses the mode in the file, also with the option `--opengolfsim`, and it does not write the mode. A session without `settings.mode` is in capture mode: the output stays off. If the user asked for the output (the option, or Connect before in this run), a message tells the reason and where to change the mode (menu "Session", "Mode"). For a session with `"opengolfsim"` in the file, the rules of a new session in OpenGolfSim mode apply.
- The mode does not change the arm rules and the safety rules of section 9. No record is lost in one of the two modes.

The settings of the reference data are also settings of the session (`settings.reference`): the device, its position, the ball type of the device, the units, the sequence of the fields, and the automatic open of the panel. Each change of the reference data goes through the queue of the storage writer (`StorageWriter.submit_reference_command`). The reference data has its own history and its own undo. "Undo the last label" of the main window does not change it. The analysis does not read it.

The start-session window keeps the settings of the reference data for the next session (as the club list). It does not keep the mode.

The entry in the reference panel:

- **Open.** Key D opens the panel for the last record: the newest record that has a number, as for the reports (section 8.2). The first field gets the focus. The fields show the stored values of the record. A click on a field also opens the panel. With `auto_open`, the panel opens and takes the focus when a record is complete.
- **Type.** A number with a decimal point or a decimal comma. For a value with a direction: a sign ("-3.2") or a side letter ("3.2 L", "L3.2", "3.2r"), as the screen of the device shows it. The app does not accept a sign together with a side letter, and it does not accept a comma before three digits ("7,100"): it is not clear if this comma is a decimal comma.
- **Tab and Shift+Tab** go to the next and the previous field, and stay in the panel.
- **Enter** saves all the fields and leaves the panel: the letter keys operate again. If a text is not a value, nothing is saved, and that field gets the focus. If all the fields are empty, Enter saves nothing, and the panel hides.
- **No reading**: Ctrl+D (in a field, or without a text field active), or the button, marks the record of the title. If the panel is hidden, Ctrl+D marks the last record.
- **Undo**: Ctrl+Z in a field, or the button, undoes the last change that the panel made in this run of the app and that was written. A second undo is the redo. An Enter that changes nothing does not count. The app refuses the undo with a message, and changes nothing, in these cases: the last change of the panel is of a record that the title does not show; the write of the last change failed; the record changed after it (for example in the shot browser). Then use the shot browser. Ctrl+Z without a text field active is the undo of the last label.
- **Range warnings.** A value out of the usual range of a golf shot gives a warning. The app saves the value. The ranges are not data of the device.
- **The record of the title.** Key D, Ctrl+D and the buttons of the panel always use the record that its title shows, and the core writes to this record only. A panel without a typed text goes to the last record at once, also after a save. A typed text that is not saved keeps the panel at its record, with and without the focus. When a newer record starts, the panel tells its number (without the focus, also in the message area). Then push D, and Enter to save the text; or remove the text and push Enter. With `auto_open`, the panel opens for the newer record after the save. The automatic open does not take the focus from the note field: the panel opens after the note.
- **Esc** is Stop (section 11). It saves nothing. A typed text stays for the same record: push D to continue. After Stop there is no automatic open for a record that was there before the Stop, also not for the record of a shot that was in work at the Stop and that is complete later. Thus R operates. The next shot opens the panel again.
- **The end of the session** does not save a typed text. The question at the end of the session (and at the close of the window) names the record and the text that is not saved. After the end, a message names them again. The same message comes when the mode changes to OpenGolfSim mode. Esc and the Stop button have no question.

The commands of the core: `SetMode`, `SetReferenceSettings`, `EnterReference` (values or "no reading"), `UndoReference` and `EditRecordReference` (the shot browser). They never arm, never extend the arm and never send `stop`. The keys D, Ctrl+D, Enter (a save) and Ctrl+Z, the buttons of the panel and a click on a field send user activity first, as each key of the main window (sections 9.1 and 11): it can extend a normal arm that runs, and it never arms. A letter or a number in a field, Tab, an Enter with all the fields empty, the automatic open and Esc send no user activity. The events: `ModeChanged`, `ReferenceSettingsChanged`, `ReferenceChanged`, `ReferenceLoaded` (only at the start of a continued session: the reference data of its last record) and `ReferenceCount`.

- The core keeps the newest state of each record that it changed. Thus two changes in a short time are both written, in sequence.
- An entry for a record that waits for its frames (or for its dump) waits too. The core gives it to the storage writer directly after the record. If the record is not written, the app tells the user that the entry is lost.
- Each accepted change gives two `ReferenceChanged` events: `queued`, then the result of the write. If a write fails, the app tells the reason. The changes of the same record that were in the queue after it are not written either: one warning tells them all. The panel shows the texts that were not written again, for their record, also when it was at a newer record: push D and Enter to try again. If the panel has a typed text for the newer record, that text stays, and a message gives the record number and the values that were not written: enter them in the shot browser. The core reads the file before the next change.
- The changes that are in the queue at the session end are written. A change that comes later is refused with a message.
- The mode changes no arm rule. The commands of the mode and of the reference data send nothing to the controller.

## 11. Keyboard

The keys operate when the main window has the focus and no text field of the main window is active. Each key sends "user activity" to the core before its command (section 9.1). The Stop key is different: it sends only `stop`.

With firmware 0.7.0 or later (protocol version 5), the user activity extends the arm time while the app's normal arm runs. With older firmware, the core ignores the user activity for the arm: only R and the Ready button extend a normal arm. The user activity never arms. The automatic extension after a real shot stays (section 9).

Rules for Esc (safety):

- Esc in the main window always sends `stop`. This is also true when a text field has the focus.
- Esc in a dialog of the main window also sends `stop`. Then the dialog gets the key as usual. Example: the setup preview closes.
- The fault window does not close with Esc. Only its button and the close button of its title bar close it, because the close tells the core that the user read the fault.
- The reference panel (section 10.3, issue #140) does not change these rules. Esc in a field of the panel sends `stop`, with any modifier, also when the field has a typed text and also while the session ends. It sends no user activity before it. The panel is a row of the main window and not a dialog for this reason.
- The Stop button always operates.
- Stop sends no user extension.
- Without a session, Esc and the Stop button show "No session: the app cannot send stop."
- While the session ends, only Esc and the Stop button operate. The other keys send nothing.
- One Stop path (issue #365, `ui/stop_path.py`): the main window, the shot browser and the settings window use the same function to send `Stop()` and the same check of the key and of the window. Esc with any modifier is Stop. Esc in one of these windows sends `Stop()` also when a field or another widget of the window has the focus, and the window keeps the key (the window does not close). The settings window did this before #365 too; its event filter adds the case of a widget that accepts Esc itself (the key then did not get to the window, and no `Stop()` was sent). Esc at a dialog of a window without a parent window (the main window, a shot browser that has no parent) sends `Stop()`, and the dialog then gets the key as usual. A window that sends `Stop()` for Esc itself gets no second one. Each result of the command that is not true counts as "not sent". An error of the command is shown as "Stop was not sent: ..." and does not stop the path.

| Key | Function |
| --- | --- |
| R | Ready: arm, or extend the arm time |
| Esc | Stop: disarm now |
| M | Missed shot |
| F | False trigger (toggle) on the last record |
| B | Bad capture (toggle) on the last record |
| Ctrl+Z | Undo the last label change. In a field of the reference panel: undo the last change of the panel (section 10.3). |
| 1 to 9, 0 | Select a club from the first 10 clubs of the session list |
| C, Shift+C | Next club, previous club |
| T | Ball type: the next value of the list normal, radar, marked, radar-marked (after the last, the first) |
| P | Next player |
| L | Apply the current club, ball type and player to the last record |
| N | Type a note for the last record |
| Ctrl+T | Manual trigger (`trig`) |
| D | Open the reference panel for the last record (or for the record of a typed text that is not saved), only in capture mode (section 10.3) |
| Ctrl+D | "No reading" for the record that the title of the reference panel shows, only in capture mode. If the panel is hidden: for the last record. |
| Enter (in a field of the reference panel) | Save the values and leave the panel. All the fields empty: leave and hide the panel. |
| Tab, Shift+Tab (in a field of the reference panel) | Next field, previous field |

A held key sends its command one time. Esc is different: a held Esc sends `stop` for each repeat of the key.

Ctrl+C in the console window of the app has the same effect as the end of the app from the window, without the question: the app sends `stop`, ends the session and closes. While the connection page is open, Ctrl+C has the same effect as the button Close of the page: the cameras close and the app ends with exit status 0.

The command `flopshot-app` (Windows: a program with no console, `flopshot.gui`) starts the same app with the same options as `flopshot`. It has no Ctrl+C. If the start fails (an argument error, an exception or an exit status that is not 0), a message window shows the reason, because no terminal shows it.

### 11.1 Keys of the labelling view

These keys operate when the image of the labelling view (shot browser, tab "Labels") has the keyboard focus. They are not keys of the main window: they send no command to the core and no user activity. Esc stays Stop, as in all windows. The code: `keys.label_action_for_key` and `keys.LABEL_KEY_HELP` (the view shows this list).

| Key | Action |
| --- | --- |
| Enter | Complete the frame for ball and club, then the next frame |
| Shift+Enter | Complete the frame for ball only, then the next frame |
| PgDn or `.` | Next frame (at the last frame: the next record) |
| PgUp or `,` | Previous frame |
| Tab, Shift+Tab | Select the next or the previous item (from left to right) |
| Space | Confirm the selected item, or write its draft. Then the next item. |
| Delete, Backspace or X | Remove the selected item and the items of other sources that agree with it (the object is not there) |
| Arrows | Move the selected item by 1 pixel (Shift: 10 pixels) |
| Ctrl+Arrows | Move the club point only |
| `]`, `+`, `=` and `[`, `-` | Larger or smaller: the radius, or each edge of a club box, by 0.5 pixels (Shift: 5 pixels) |
| 0 to 9 | The flash of the selected item. `` ` `` (back quote): the flash is not known |
| A | At rest: yes or no (ball; the first press after "not known" gives yes) |
| P | Partial: yes or no |
| B, K | A mouse drag adds a ball circle, or a club box |
| R | Finder labels: the first detector on the shown frame |
| N | The next frame of the review queue |
| G, O, V, E, L, D, U | Tags: `glare`, `club_covers_ball`, `balls_overlap`, `ball_at_edge`, `player_visible`, `dark`, `not_usable` |
| Ctrl+Z | Undo the last change of a person in the record. Again: redo. |
| F | Fit the image |
| H or ? | Show or hide the key help |

## 12. Errors

| Condition | What the app does |
| --- | --- |
| Controller disconnected | Shows it in the status row. With no arm, the tee watcher shows no ball gate. Tries to connect again each 2 s. The user can also tell the app to connect again immediately. If the controller is connected and the strobe is not armed, the app closes the port and opens it again at once. From this request until the link is ready again, the app sends no arm command, and no line goes to the old connection. If the strobe is armed, if an arm command or a `stop` is on its way, or if the arm state is not known, the app does not close the port and tells the user to stop the arm first. If a shot record or a missed-shot dump is open, the app also does not close the port (the records that come would be lost) and tells the user to wait for its end. These refusals are only for a ready link: if the link is not ready, the request is always permitted. Tells the user that the strobe stays armed until the end of the arm time. A `stop` that failed goes again when the link is ready (section 9.1). |
| Controller does not answer while the port stays open | After 2 failed clock measurements one after the other, or the same number of failed handshakes one after the other on one connection, the app leaves the ready state, closes the port and opens it again after 2 s. It does this until the controller answers (one try takes approximately 10 s). Measured with the simulated controller: the port closes 19 s after the last good clock measurement. That is 10 s to 19 s after the controller stops its answers, because the app measures the clock each 10 s. The link is ready again approximately 2 s after the controller answers again. Only the acknowledgement of `clock` and a `hello` record are an answer for this rule: a controller that sends other records but does not acknowledge `clock` is also a controller that does not answer, and the records that come while the port is closed are lost. The status row shows "Controller NO ANSWER" (not DISCONNECTED) until the controller answers, also while the port is open for a new try. The app shows one warning for this time, not one for each try, and each text of a link problem one time. The user can also tell the app to connect again immediately, also while the port is open. The rules for the arm state, the tee watcher and a `stop` that failed are the same as for "Controller disconnected". If the port itself disappears while it is open, the status row shows DISCONNECTED. If it disappears while the app has it closed (approximately 2 s of each 10 s), the status row continues to show NO ANSWER until the port opens again and the controller answers, or until the port disappears while it is open: a failed open gives no new status. |
| Protocol version less than 2 | Does not connect. Tells the user to load the firmware again. Closes the port and does not try again until the user tells the app to connect again. The status row shows DISCONNECTED, and the firmware tab shows the reason. The firmware update operates. |
| Protocol version later than the app knows (issue #429) | The same, but the app tells the user to update the app, or to load a firmware that the app knows. |
| Controller reports a start failure or a bad reset reason (protocol version 7, [controller link](controller-link.md) section 12) | A start failure (`failed` has names): shows one error with the names, what does not operate and what to do, and writes an `error` line to `events.jsonl`. The status row shows "Controller START FAILURE: " and the names in red (`LinkStatus.failed`) until the controller starts again without a failure or the link is lost (section 10.1). A reset reason `brownout`, `panic`, `int_wdt`, `task_wdt` or `wdt`: shows one warning, before the error. The two messages come one time for each start-up of the controller (`boot`) in a session. The arm rules do not change. `failed` tells only the start: a part can fail later, and `hello` does not tell it. Protocol version 6 or less: no message, the health is not known. |
| Controller port released for the firmware update | The status row shows "Controller RELEASED (firmware update)" (not DISCONNECTED). No reconnect, no arm, no settings command ("Not sent: the controller port is released for the firmware update."). A `stop` that fails goes again when the link is ready (section 10.2). |
| The take-back of the port after the firmware update, and the controller does not come back | The core shows "The app connects to the controller again." at once, not RELEASED. Then the same as "Controller disconnected" (the port does not open: the app tries to connect again each 2 s) or as "Controller does not answer while the port stays open" (the port opens, but no answer comes). The tab shows the outcome of the update (for example WRITTEN, NOT CONFIRMED) and the recovery text (section 10.2). |
| Camera disconnected | Shows it. Tries to connect again. The user can also tell the app to connect again immediately. If the camera is connected, the app tells the user and does not open it again. The shots continue: the check "frame" fails for that camera. |
| No frame in the time limit | The record has `status` `"missing"` for that camera. The check fails. |
| The camera calibration cannot be used for a shot (another rotation or image size, a refused calibration, or a file that is missing or damaged) | The live analysis uses the nominal calibration for that shot. The result is written, and the output gets it: the rules of the output decide if the shot is sent (the values are estimated). The main window shows a warning that stays, with the reason (sections 10.1 and 16.1). |
| No session calibration applies to a shot (none before it, or the newest one failed) | The live analysis uses the camera calibration without a session calibration: no horizontal launch angle. The main window shows a warning that stays, with its own text (sections 10.1 and 16.1). |
| A new camera calibration becomes the calibration of the session, and the app cannot solve the session calibration again | The main window shows a warning that stays: do the session calibration again (sections 10.1 and 16.1). |
| The movement check of a shot record does not end in its time limit | The core gives the record to the live analysis without the check. The movement status is `"not_run"` if `movement.json` is still not there when the analysis reads the record. Shows a warning (section 16.1). |
| `radar` records lost | The record has `status` `"incomplete"`. The check fails. |
| `shot` or `shot_end` record lost | Section 7.2 |
| Controller restart | Section 7.2 |
| Clock relation older than 60 s | Shows a warning. The frame matching continues with the old relation. |
| Free disk space less than 10 GB | Shows a warning |
| Free disk space less than 2 GB | Does not arm. Sends `stop` after the current record if armed. If no record is open, sends `stop` immediately. Tells the user. |
| `fault` record, or `state` with `fault` `true` | Section 9 |
| Tee watcher: protocol version less than 3 | The tee watcher is off. The reason is "The controller firmware is older than 0.5.0". The capture continues as with firmware 0.4.0. |
| Tee watcher: the controller refuses a watch or gate setting, or does not acknowledge it | The app sends the settings for "off" and reads the settings again (section 7.3). Complete "off": the tee watcher is off for that arm, the app shows the reason, and the arm continues. Settings not known: the arm command does not go; the user pushes R again. |
| Tee watcher: the user sets it off while the app's arm uses it | `stop`. "The tee watcher was switched off. Push R to arm again." |
| Tee watcher: the cameras with a zone are in different modes | The tee watcher is off. The reason tells it. |
| Tee watcher: the detector is not installed or does not start | The tee watcher is off. The reason starts with "Tee watcher not available". |
| Tee watcher: no strobe light in the lit watch frames | The index test first (section 7.3). Then fault "Watch flash not seen": `stop`, fault window, push R again (section 9.2) |
| Tee watcher: no watch frames while the controller makes them | Fault "No watch frames": `stop`, fault window, push R again (section 9.2) |
| Tee watcher: `ball present` refused | Shows the text. The app tries again after 1 s while the status is "placed". |
| Tee watcher: `ball present` not acknowledged | `ball absent`. The gate shows as open until a `state` record, a `watch` record or the acknowledgement of `ball absent` tells it (section 7.3). A `ball absent` that fails goes again after 1 s, and at once when the link is ready again. |
| Tee watcher: the link is lost during the watch frames | The watch run continues: its frames stay watch frames, not orphan frames. |
| Tee watcher: the detector is too slow | The app drops watch frames (it takes them from the rings) and shows a warning. If it drops them for 2 s while the health check is due: fault "No watch frames" (section 9.2). |
| Tee watcher: the settings in IDLE fail | The app sends them again after 5 s. The arm job sends them before each arm from IDLE. |
| Controller setting: no answer to `set` | Reads the settings again with `get` and shows them. If `get` shows the new value, the app keeps it as the session value. |
| Controller setting: `set` done, `get` failed | Keeps the sent value as the session value (section 7.2, step 4) and records it in `events.jsonl`. |
| Camera control that the camera refuses (for example an unknown name) | Shows the error. The camera service does not keep the control: the next open of the camera is not affected. |
| Camera exposure cannot be set or read for the flash sequence, or `exposure_unit` is unknown | Shows one warning until flash settings change or the camera connects again, without looping. Does not block the arm. |
| User requests a camera exposure below the minimum for the flash sequence | Refuses the command, shows an error message with the minimum, and refreshes the camera controls in the window. |
| Crash of the app or a power failure during a session | The next start-session window completes the `.partial` records and offers to continue the session (section 10.2). Not with `--sim` or `--play`: then there is no offer and no completion. |
| Error in the app | Writes it to the app log (section 12.1) and to `events.jsonl`. Shows it. The capture continues if possible. |
| Unexpected error (an exception that no code of the app catches) | Writes it to the app log with the traceback (section 12.1). An exception in a Qt slot or in a Qt event handler does not stop the app. |
| Crash of the process (for example in a library) | The fault file of the run has the stack of each Python thread (section 12.1). |
| The log folder cannot be written | Shows one warning on the console. The app continues. If the error occurs during the run, the app tries again later (section 12.1). |

### 12.1 App log

The command `flopshot` writes a log file for each run (issue #423, `flopshot/applog.py`). The other commands write their log lines only to the console.

- **Folder:** `FlopShot/logs` in the user folder (on Windows `%USERPROFILE%\FlopShot\logs`). It does not move with `--data-root`. The option `--log-dir` gives another folder (the app makes an absolute path of a relative folder).
- **Name:** `flopshot-<YYYYMMDD>T<HHMMSS>Z-p<process id>.log`, with the start time of the run in UTC.
- **Rotation:** at 5 MB the file gets the suffix `.1` and a new file starts. A run keeps at most 3 old parts (`.1` is the newest of them, `.3` the oldest). At the start the app keeps the files of the newest 20 runs, with the new run, and deletes the files of the older runs. If a part cannot get its new name (on Windows, when another program has the file open), all the parts keep their names, and the lines continue in the same part. The app tries again each time that the part is 100 kB larger. Thus a part can be larger than 5 MB, and no part is lost.
- **Errors of the disk:** if the app cannot write a line (for example the disk is full or the drive is gone), the console gets one warning for the run, and the app continues. The app tries again for a line after 30 s, and it makes the folder again if it is gone. A line of the level CRITICAL (an unexpected error) does not wait: the app tries it at once. When the log continues, a line tells the number of the missing lines, before the next line. The start of a missing line can stay in the file; the next line then starts on a new line. An error in the text of a log line (a fault in the code) is not an error of the disk: the console gets its traceback, and the next lines are written. On Linux, if a person deletes the log folder while the files are open, the lines up to the next rotation (or up to the end of the run) are lost without a message: the system gives no error. Windows refuses this deletion. An error at the end of the run gives a warning, not a different exit code.
- **Line:** `<time> <level> <thread> <logger>: <text>`. The time is UTC with milliseconds. The file is UTF-8, with the line end of the system (`\r\n` on Windows).
- **Level:** `--log-level debug`, `info` (default), `warning` or `error`, for the file and for the console. `debug` applies to the app and to the Qt messages. The other packages stay at `info`, because their debug lines can have complete requests.
- **Header:** the first lines of the run, at each level: the version and the commit of the app, Python, the operating system, the log level, the options of the command line and the values of the settings store. For a key whose name tells a secret, the header has only `<set>` or `<not set>`. The rule for these names is in `flopshot/secretnames.py`; the problem report (section 12.2) uses the same rule. The names: a name with an API key, an access key, a private key, a password, a passphrase, a secret, a token, a credential or an authorization in it, the name `key`, and a name that ends with `key` after a character that is not a letter (`gemini_key`, but not `hotkey` or `keys`). The rule also applies in a setting that is a JSON text. A damaged JSON text with such a name in it becomes `<set>` as a whole.
- **Unexpected errors:** the logger `flopshot.unexpected` writes them at the level CRITICAL with the traceback: an error of the main thread (`sys.excepthook`; PySide6 also calls it for an error in a slot or in an event handler), of another thread (`threading.excepthook`), and an error that Python cannot raise, for example in `__del__` (`sys.unraisablehook`). The earlier hook runs after that and prints the error on the console. Ctrl+C is not an unexpected error.
- **Qt messages:** the logger `qt` (`flopshot/ui/qtlog.py`). A Qt "critical" message has the level ERROR, a "fatal" message has the level CRITICAL.
- **Fault file:** `flopshot-<time>-p<process id>.fault.log`, the output of `faulthandler`. A normal end deletes it if it is empty. On Windows, `faulthandler` also writes some errors that a library handles itself: a fault file with text does not always tell that the app stopped.
- **End:** the last line of a normal end is `End of the log.` A file without this line is from a run that operates now, that crashed, or that was stopped from outside.

The log file can have the paths of the user folder, the names of the players and the place of the session. The app does not send it.

### 12.2 Problem report (issue #423)

The menu "Help" has two items. "Open the log folder" opens the folder of the app log. "Save a problem report..." opens a window that writes one zip file with the data that a person needs to examine a fault (code `flopshot/problemreport.py` without Qt, window `ui/problem_report.py`). The app never uploads the report: the module opens no network connection. The user selects the place of the file and decides who gets it.

The window shows the list of the files with their sizes, and the text of the selected file as the zip gets it, before the save. The user selects the session (default: the session that runs, else the newest session of the data root) and the records. The window is not modal, and the file work runs in worker threads. Thus the report can be made while a session records. The main window does not close while the app writes the zip file.

| Entry in the zip | Content | Default |
| --- | --- | --- |
| `report.json` | The format (`flopshot-problem-report`, version 1), the time (UTC), the version and the commit of the app, the list of the entries, the entries that are not in the report with the reason, and what was replaced | always |
| `versions.txt` | The versions of the app, Python, the operating system and the packages, and the clock resolution | always |
| `cameras.json` | The cameras of the session that runs (identification, model from the table of the camera models, connection, mode, settings), else the cameras of the `session.json` of the selected session | always |
| `settings.json` | The settings of the app | always |
| `logs/` | The log files and the fault files of this run and of the 2 runs before it, with all their parts | on |
| `session/session.json`, `session/events.jsonl` | The selected session | on |
| `session/records/<record>/` | The JSON files of the format and `link.txt` of the last 5 records | on |
| The images, `radar.npy` and `detector.npy` of these records | Copied without a change | on (one check box) |
| `problems.txt` | The files that the app could not read during the save | only then |

The size in the list is the size of the file on the disk, before the removal of personal data and before the compression. The `link.log` of the session, the orphan frames and the calibration records are not in the report. A record can be a `.partial` folder.

The report changes nothing in the session and takes no session lock. A file that is missing or that the app cannot read gives a line with the reason; the report continues. At the save, the app reads the list of the log files again, because the log can start a new part while the window is open. The other entries are those of the list. The zip gets a temporary name in the target folder first (`<name>.<8 characters>.tmp`), then the app renames it. The temporary file stays only if the process is stopped from outside during the save. The app refuses a place in a session folder.

**Removal of personal data.** It applies to each entry that is a text, thus not to the images and the `.npy` files. The line ends of a text stay as they are in the file. The images can show persons: the window tells this.

| Data | Replaced by |
| --- | --- |
| The path of a user folder (`C:\Users\<name>`, `/home/<name>`, `/Users/<name>`), with `\`, `/` or `\\`, in capital or small letters, also of another user or another computer | `<home>` |
| The user name of the account and the name of the user folder, in the forms below | `<user>` |
| The player names of the session, of the selected records, of the settings and of the settings in the first lines of the log files; also a first name or a family name alone, if the word in the text starts with a capital letter | `player 1`, `player 2`, ... (the same number in all the files of one report) |
| The computer name (of `session.json` and of this computer) | `computer` |
| The setting `location`, in `settings.json` and in the first lines of the log files (the location in the notes of `session.json` stays) | `<location>` |
| The serial number of a camera, and the values of the options `camera_a` and `camera_b` in the first lines of the log files | `camera a`, `camera b` |
| The value of a setting whose name tells that it is a secret (the same rule as for the log, section 12.1), and the login in a URL | `<set>` |

The forms of a complete name: in capital or small letters, with or without its accents (`José` and `Jose`), with the escapes of JSON or of a URL, and with a space, `_`, `-`, `+` or `%20` between its words.

The radar data of the controller lines (the fields `q` and `i`, base64) does not change, in `link.txt` and in a line that another file has a copy of.

In a JSON file, only the texts in the strings change. Thus the file stays valid JSON, and the numbers and the field names stay as they are. A damaged JSON file loses the names too.

Limits of the removal:

- For an account name or a folder name of two words, the app replaces only the complete name: `John` or `Doe` of `John Doe` alone stays.
- A first name or a family name alone changes only if it starts with a capital letter in the player list and also in the text. For the player `Joe Bridge`, `Bridge` and `BRIDGE` change; `bridge` alone stays, because it is possibly a usual word, a name of the format or the name of a logger (`flopshot.ui.bridge`). The complete name changes also in small letters (`joe_bridge`). A name of a player that has only one word is a complete name.
- A first name or a family name alone that is a usual name of an account or of a computer (for example `Guest`, `Home`, `Root`) stays.
- A first name or a family name of two letters alone stays: `Li` of `Ming Li`.
- For a name with a hyphen, only the complete name has the forms with other separators. For the player `Anne-Marie Li`, `anne_marie_li` and `Anne-Marie` change; `Anne Marie`, `Anne_Marie` and `Marie` alone stay.
- An apostrophe in its URL form stays, and the name with it: `O%27Neil`.
- The host name of the OpenGolfSim computer stays (in the settings and in the logs).
- A device path in `camera_a` or `camera_b` changes only in the first lines of the log files.
- The app replaces a name only as a whole word: `alex` in `alexander` or in `alex2` stays. A complete name of two letters (for example `al`) changes only with the same capital letters, or as a folder of a path. A name of one letter or of digits only changes only in the player fields and in the path of the user folder.
- An account name that is also a usual word (for example `admin`, `root`, `user`, `owner`) changes only in the path of the user folder.
- A name that is also a usual word changes that word in the logs and in the notes. The code fields of the formats (for example `verdict` and `status`) do not change.
- The app does not know other names: a person in a note, a nickname, the name of a player of a record that is not selected and not in `session.json`, or the user name of another computer outside the path of its user folder. The notes, the location and the session name stay, without the names that the app knows. The user looks at the text in the window before the save.
- The value of a secret setting is always hidden in `settings.json`. In the other texts (for example in a log line) the app replaces it only with the same capital letters, and it stays there if it has less than 6 characters, if it has only digits, or if it is a usual name of an account (for example `administrator`).
- A secret with more than one line can stay in part or completely in the other texts: at the limit between two blocks of a long text (the app changes a long text in blocks of approximately 32,000 characters), and in a text that also has radar data. The view of a long text in the window can also show a part of it, at the place where the view leaves out the middle of the text.
- The login in a URL is hidden in the report, but not in the log file. A key in the query of a URL (`?key=...`) stays in the two of them.
- The app replaces a camera serial number of less than 6 characters only in the fields that have it. The USB path of the camera stays.

## 13. Checks (first set)

| Check | Required for "pass" | Pass when |
| --- | --- | --- |
| `frame_a`, `frame_b` | Yes | The camera gave a frame for each camera trigger in the time limit |
| `flash_count` | Yes | The number of values in `flash_us` is `flash.count` for each camera trigger, and `flash_error` is `null` |
| `flashes_in_exposure` | Yes | The flag `flashes_in_exposure` of the controller record is `true` |
| `radar_data` | Yes | `radar.status` is `"ok"` and `missing` is 0. If `radar.chunks_expected` and `radar.chunks_received` are known, they are equal. |
| `trigger_source` | No | Gives the source. It does not fail. |
| `ball_seen_a`, `ball_seen_b` | No | The image has at least 2 bright round objects at different positions (simple first method: threshold, size and shape). A ball that does not move gives one position only. |
| `impact_time` | No | The record has a microphone time (`mic_seen`) |
| `detection_before_impact` | No | The radar started the shot, and `radar_us` is before `mic_us` minus the sound delay. The sound delay is the distance from the ball to the microphone divided by 343 m/s (a setting of the session). The value is the lead time in microseconds: `mic_us` minus the sound delay minus `radar_us`. A positive value means that the radar detected the shot before the impact. |

Known limit of `ball_seen_a` and `ball_seen_b` (owner decision): two bright round objects that do not move (for example a second ball or a lamp) also pass `ball_seen_a` and `ball_seen_b`. Thus a false trigger can extend the arm time. The firmware limit `auto_limit_s` still applies.

The thresholds of the ball finder are first values. Milestone 5 tunes them with real images of real shots. The first method does not find these balls (false negatives):

- A slow ball. The images of the ball overlap. With 1500 us between the flashes, the images are separate only at more than approximately 33 m/s (synthetic images). Thus chips, pitches and putts do not pass.
- A frame that is more than half bright. The threshold then goes above the images of the ball.

The checks `ball_seen_a` and `ball_seen_b` also decide the automatic extension of the arm time (section 9).

The checks and the verdict are for the dataset and for the arm time. They do not decide if a shot goes to OpenGolfSim: the result of the analysis decides, and a failed check gives a note. One exception: when `ball_seen_a` and `ball_seen_b` both fail and the result of the analysis does not show a moved ball with certainty, the record is a practice swing and is not sent ([OpenGolfSim shot output](opengolfsim-output.md), section 4).

The check set has a version number. A change of a check increases it (shot record format, section 5.6).

## 14. Code layout and tools

    software/host/
        pyproject.toml
        uv.lock
        README.md
        src/flopshot/
            gui.py         start with no terminal (flopshot-app)
            link/          serial port, record parser, requests, clock relation
            cameras/       camera interface, OpenCV camera layer, test camera layer, camera probe
            core/          assembler, checks, session, labels, arm manager, tee watcher flow,
                           camera controls and automatic exposure, live analysis
            storage/       writer and reader of the shot record format
            ui/            Qt windows
            sim/           simulated controller, session player
            firmware/      firmware file check and firmware update (esptool)
            runner/        headless runner flopshot-record, time test of the live analysis
            teewatch/      tee watcher detector (section 18)
            output/        OpenGolfSim output and flopshot-opengolfsim-send
            analysis/      analysis of a shot record (flopshot-analyse)
            calibration/   camera calibration, calibration store (flopshot-calibrate)
            dataset/       index of the data root, statistics, export (shot browser)
            labelling/     finder labels and review queue (no Qt)
            vlm/           VLM labeller
            synth/         synthetic frames and sessions (flopshot-synth)
            benchmark/     benchmark of the analysis (flopshot-benchmark)
        tests/

- Only the package `ui` imports Qt. One exception: `gui.py` imports Qt in a function, only when it shows a message window. The parts in `link`, `core`, `storage` and `firmware` do not import Qt. The test `tests/test_no_qt.py` imports each module out of `flopshot.ui` in one new Python process and fails if a Qt module is loaded (issue #250).
- The firmware update (issue #195): `flopshot.firmware` checks a merged firmware file (`inspect_image`) and loads it (`update_firmware`), with the command `flopshot-firmware-update`. It refuses the update while the strobe is armed or a session runs, and also without a `hello` record, except for a silent USB Serial/JTAG port of the ESP32-S3 (USB 303A:1001: the recovery case). It sends `stop` (only after a `hello` record), releases the port, runs esptool in a separate process, and compares the version of the new `hello` record with the version of the file. It sends only `info`, `clock`, `status`, `shot` and `stop`. The host README (section "Firmware update") has the details. The settings tab of the app uses the same module (issue #195, part 2).
- The test camera layer gives frames from files. The tests and the simulated controller use it.
- The session player (`sim/play.py`, task V2-T7, issue #131) plays the records of a synthetic session as live shots: `flopshot-record --sim --play <session folder>` and `flopshot --sim --play <session folder>`. It is a part of the simulated controller and of the test cameras. It is not available without `--sim`: the tools refuse `--play` with `--port` or `--tcp`. The rules of the arm and of the ball gate (sections 7.3 and 9) do not change: the simulated controller starts a played shot only while it is armed, in READY, and with the ball gate open when the gate applies.
  - The simulated controller sends the controller lines of each record (`link.txt`) with each controller time moved by `offset_us` (one value for each record, a multiple of 5000 us: one detector block). The new trigger is 0 to 5 ms after the start of the shot. The lines come `radar_post_ms` plus the send delay after the trigger, as for a live shot. The live values `id`, `gate` and `ignored_triggers` come from the simulated controller. Thus the relation of the clocks and the checks (section 13) operate as for a live shot, and the flash times relative to the trigger are equal to the source.
  - At the camera trigger of a played shot, the test cameras give the stored images of the record (the same pixels).
  - The watch frames and the calibration frames are not in a session (shot record format section 13.1). The player makes them again from `truth.json` (`flopshot.synth.replay`): lit and unlit watch frames with the ball of the next record on the tee before each shot, and without the ball from the shot to 1.5 s after the end of the lock-out (the check `gone` of section 7.3). The calibration frames (option `--play-calibration`) come at the camera triggers of the command `calframes` of the simulated controller (protocol version 6), which the app sends for a session calibration ([calibration fixture specification](calibration-fixture-spec.md), section 14.6). Without the option, these frames are dark. The tests of the live calibration (section 16.1) give their frames to the core with the command `RunSessionCalibration`.
  - The time between two shots is that of the source session (`--speed` divides it), or `--every` seconds. After the last record the player stops and the tools tell the user. `flopshot-record` then ends the session.
  - A halt during a played shot or a simulated shot (issue #167): a `stop`, a `disarm`, a fault of the strobe monitor or the end of the arm time. The simulated controller follows the source of firmware 0.6.0 (`shot.c`, `strobe.c`, the module text of `flopshot.sim.records` gives the lines), not this list, if they differ:
    - The flash sequence is one transmission. It holds the strobe mutex from its start to its end. The disarm of `stop` and `disarm` and the strobe monitor wait for the mutex. Thus a halt after the start of the first flash does not cut the flashes: all the flashes fire. A fault in the sequence is found at its end.
    - The console waits for the end of a running sequence: the `ack` of a `stop` or `disarm` in the sequence and the commands after it come after the last flash, in their order.
    - A halt before the first flash: no flash fires. The firmware waits for the two shutters (`camera_sync` `strobe`), then for the flash time. A `stop` ends these waits: no flash, `flash_error` `null`, no time-out. The last part of the wait for the flash time is a busy wait that does not see a `stop`. It starts when 3000 us or less remain: at once after the shutters open, or at the camera trigger with `camera_sync` `delay` and `camera_delay_us` 3000 or less. A `stop` in the busy wait, and a `disarm`, a fault or the end of the arm time before the first flash, give a `flash_error`: "The strobe is not armed." (`stop`, `disarm`), "A fault is latched, so restart the controller." (fault) or "The arm time ended, so the strobe is now disarmed." (end of the arm time).
    - The halt time is not before the camera trigger: the firmware gives the camera trigger first. Thus the camera always gives a frame.
    - Only a `stop` during the data collection ends the record early: `aborted` is `true`. A `stop` during the flash sequence acts at the end of the sequence. The record has only the shutter edges, the microphone edge and the radar blocks before that time. The radar window keeps its length; the samples that did not arrive are `missing`. The collection ends by itself when the radar window, the microphone wait and the close edges are complete (approximately 100 ms to 110 ms after the trigger with the default settings). A `stop` after that time gives the complete record with `aborted` `false`. After a `stop` the `state` record `idle` has the reason "The command 'stop' was given during a shot.".
    - A `disarm`, a fault and the end of the arm time do not end the shot. The record is complete (`aborted` `false`) and comes at its usual time. After a `disarm` the sequencer goes to IDLE at once. After a fault or the end of the arm time it goes to the lock-out, and at its first check (50 ms, or the lock-out time if it is shorter) to IDLE with the fault text and `fault` `true`, or with the disarm reason. A `ready` before IDLE is refused ("The strobe is not armed.").
    - For a played shot without a flash, the test cameras give a dark frame (all pixels 0, the size of the stored image): a synthetic scene has no light without the strobe. With the flashes, they give the stored image.
    - A played shot without a flash gets no `truth.json`. A played shot with its flashes gets `truth.json` with the object `halt` in `played` (shot record format section 13.5).
    - After the halt, the player continues with the next record at the next shot after a new arm. The ball of the stopped shot was hit, so a real session does not hit it again.
    - The app records what it gets: the checks of section 13 give the verdict. A shot without a flash fails `flash_count` and `flashes_in_exposure`. A `stop` before the end of the radar window fails `radar_data` (`missing` is more than 0).
    - The order of the `ack` of a `stop` and the shot lines (in the firmware the shot task has a higher priority than the console, so the order can change): `SimController` models both orders (`stop_shot_before_ack`, default `false` for `ack` first; `true` sends the shot lines and `state` `idle` before the `ack`). Not modelled: a microphone edge in the last millisecond before a `stop` (the firmware can lose it).
  - The new session has the synthetic mark of the source with `played`, and each record has `truth.json` with the moved times (shot record format sections 6.1 and 13.5). It does not mix with real sessions in the statistics.
- GitHub Actions runs ruff and pytest on Windows for each pull request that changes `software/host/` (workflow `host.yml`: the tiers "Light" and "Changed"). All tests run each day on `main` (workflow `host-full.yml`, the tier "Full"). The host README, section "The tiers of the tests", gives the tiers.

## 15. Tests

| Level | What | Hardware |
| --- | --- | --- |
| Unit tests | Record parser, assembler (with a test clock), checks, storage writer and reader, labels and undo | None |
| Integration tests | The app core with the simulated controller and the test camera layer. Replay of `link.log` files. | None |
| Bench tests | The controller board on the desk (issue #24). The cameras (issue #26). | Controller board, cameras |
| System tests | Real shots with the board (milestone 5) | All |

The example session in [examples/shot-record/](examples/shot-record/) is the first test data.

## 16. Later functions

The core sends each completed record to a list of "record consumers". At this time, the storage writer, the user interface and the OpenGolfSim output (section 10.2) are the consumers. Later, or in part done:

- **Analysis** gets each shot record and adds the shot data (ball speed, launch angles, club speed, spin). It writes its result in a new file in the record folder (`analysis.json`). It does not change the raw files. Section 16.1 gives the live analysis (issue #90).
- **Outputs** get the shot data. The first output is the link to OpenGolfSim ([OpenGolfSim output](opengolfsim-output.md)). It sends a shot only when the record has a result of the live analysis on the disk. The command `flopshot-opengolfsim-send` sends the shots of a recorded session.

These later parts do not change the capture, the record format or the link.

### 16.1 Live analysis (issue #90)

The code is `flopshot.core.analysis` (`LiveAnalysis`). The programs `flopshot` and `flopshot-record` switch it on. The option `--no-live-analysis` switches it off: then no record gets a live result, and the OpenGolfSim output tells "not sent: no live analysis result (analysis.json)" for each shot.

1. The live analysis is not a consumer of the completed record. It gets the shot record when the storage writer finished the record on the disk (`WriteResult` `WRITTEN`). Reason: a result file goes only into a finished record folder, never into a `.partial` folder ([shot record format](shot-record-format.md), section 12.1). It also waits for the movement check of the record (the rule "Movement status" below). A missed-shot record gets no analysis. If Windows refuses the rename of the record folder, the writer tries it for 0.2 s (`RENAME_FIRST_BUDGET_S`), gives the result `RENAME_PENDING` and continues with the next record (shot record format, section 3; owner decision of 24 December 2026, issue #433). The core shows a warning with the record and the cause. This shot gets its analysis and its output late, after the rename, or not at all if the rename is not done before the limit of the session end (see "The session end" below). The other shots are on time: their results can come before the result of this shot.
2. The core calls `LiveAnalysis.submit` in its thread. `submit` puts the job in a queue and does not wait. The analysis runs in its own thread (`core-live-analysis`): it reads the record from the disk and runs the same steps as `flopshot-analyse` (`record_input`, `analyse_record`, `to_json`). The result has `origin` `"live"`. An analysis that stops with an exception, or a record that cannot be read, gives a `"failed"` result with the reason (section 12.1 of the format).
3. The analysis thread gives the write to the storage writer (`submit_task`, the task name `analysis.json of record <n>`). The writer writes the file with `write_analysis_file` (temporary file, then a name operation that does not replace a file). Thus the storage writer, which has the session lock, is the only program that writes into the session folder.
4. The writer gives the result of the task to the core. Then the core gives the event `AnalysisWritten` (the result word, the file name, the `shot` object, the calibration identifier, the time of the calculation, one line of text and the `cameras_used` of the file) and a message (source `analysis`). The result of the task also has the calibration that the analysis used (`LiveWrite.calibration`, the rule "Calibration" below). The main window shows the event in its shot data row (section 10.1). A record that the live analysis refuses (the queue limit, or the session ends) also gives the event, without a result. Then the core gives the record to the OpenGolfSim output (`on_analysis_written`). Thus an output gets a result only when its `analysis.json` is on the disk (owner decision). A result that the writer cannot write gives a warning, and the output tells that the record has no result.

Rules (owner decisions of 11 December 2026; the rules "Calibration", "A calibration that cannot be used" and "Movement status": owner decisions of 24 and 25 December 2026, issue #411):

- **Calibration.** A session with the synthetic mark (a played session) uses the synthetic calibration, as `flopshot-analyse --calibration auto`. Each other session uses the stored calibration, as `flopshot-analyse --calibration real` (`RealCalibrationProvider`): the camera calibration in the calibration store ([camera calibration](calibration.md), section 10.1) and the session calibration in the session folder ([shot record format](shot-record-format.md), section 6.5).
  - Each shot uses the calibration that was active at that shot ([vision design](vision-design.md), section 11.1): the newest session calibration made before the record, and the camera calibration that this session calibration names. If the session has no session calibration, the camera calibration is that of `session.json`. The live analysis keeps no copy of the session calibrations between two shots. Thus a session calibration that is made during the session is used from the next shot. A camera calibration that is made during the session is used from the next shot only if the session has no session calibration; else the next rule applies. The results of the shots before it do not change.
  - **A new camera calibration after a session calibration** (owner decision of 25 December 2026). When a new camera calibration becomes the calibration of the session and a session calibration applies, the app solves the session calibration again: it uses the fixture frames that it has in memory, with the new camera calibration. The result is a new session calibration with its own identifier, and the next shots use it with the new camera calibration. Thus the horizontal launch angle stays, and the aim and the level agree with the new lens data. The rule above and `flopshot-analyse` do not change. The app does not solve again when the unit moved after the session calibration, when the fixture frames are not in memory (after a restart of the app), or when the new camera calibration cannot be used. Then the shots still use the session calibration that they had, with its camera calibration, and the main window shows a warning that stays (section 10.1). While another solve runs, or while the app waits for the calibration frames of `calframes`, the app does not start a second one: it waits for the end and then does this rule again. When the second solve gives the status `"fail"`, that result is the newest session calibration, thus none applies (state `no_session`). In all these cases the user must do the session calibration again. If the new camera calibration cannot be used, the user must first correct that problem.
  - The option `calibration` of `LiveAnalysis` has three values: `"auto"` (the default, the rule above), `"real"` (the stored calibration also for a session with the synthetic mark: the tests use it, because the session player plays only synthetic sessions) and `"none"` (always the nominal calibration). The programs have no option for it.
- **A calibration that cannot be used.** The live analysis gives a result for the shot. The state of the calibration does not block the send to OpenGolfSim (owner decision of 24 December 2026 for the results from one camera); the rules of the output still apply, for example the switch "Send estimated values" ([OpenGolfSim output](opengolfsim-output.md), section 4.1). `LiveCalibration` tells the calibration of each result:

  | `mode` | When | The result |
  | --- | --- | --- |
  | `full` | A camera calibration and a session calibration apply | Two cameras, the reference of the session calibration |
  | `no_session` | A camera calibration applies, but no session calibration: none was made before the record, the newest one has the status `"fail"`, or it used another camera calibration. An older session calibration is not used in place of a failed one, because the unit can have moved. | Two cameras. The horizontal launch angle has the status `"none"` (vision design, section 11.3). |
  | `nominal` | No camera calibration applies: the session names none, its file is missing or damaged, it was refused, or it was made with another rotation or image size | The default lens (the measured lens of one unit, not of this unit) and one camera (vision design, section 11.4). The values are `"estimated"` at best and `calibration_id` is `null`. |
  | `synthetic` | The synthetic calibration of a played session | Two cameras |

  `reason_code` and `text` give the reason for the modes `no_session` and `nominal`, and for the mode `full` with the reason code `session_calibration_old_camera` (the rule above: the app could not solve the session calibration again). A program error in the read of the calibration that is not expected (not a mismatch, not a file error) does not give the nominal calibration: the record gets a failed result with the reason, as each other error of the analysis. `flopshot-analyse --calibration real` is different in one point, and this does not change: a record whose camera calibration has another rotation or image size, was refused or has a damaged file gets a failed result with the message (camera calibration, section 10.1). The live analysis uses the nominal calibration for that shot (owner decision of 25 December 2026).
- **The state for the user interface.** The core gives the event `LiveCalibrationStatus` (mode, reason, text, identifiers) at the start of the session, after a change of the calibration state of the session, and after a live result, when a field differs from the last event. Before the first shot and after a change, the core asks the analysis thread for the calibration that the next shot gets (`LiveAnalysis.check_calibration`). That answer comes from the files of the session and of the store, and from what the core knows (`CameraState`): the rotation of each camera, the image size of its last frames, a problem of the active camera calibration (it does not apply to the cameras, or its file cannot be read) and whether a solve of a session calibration runs. The core gives these values to the analysis before each record and each check. Thus a check uses the same test of the rotation and of the image size as a shot, and the state does not become better between two shots. When the session names no camera calibration because the active one has a problem, the reason is that problem, not "no camera calibration". A message tells each change of the mode between two shots, not only the state at the start of the session. The main window shows a warning that stays (section 10.1).
- **Movement status.** The analysis reads the movement status of the record from `movement.json` (shot record format, section 6.5). The calibration job runner makes the check, and the storage writer writes the file after the record. Thus the core gives a shot record to the live analysis only after the movement check of that record is settled: `movement.json` is on the disk, or no file comes for this record (no check applies to it, or the result was dropped). Thus the first shot after a movement of the unit has the flag `unit_moved`. The wait has a time limit (the constant `LIVE_MOVEMENT_WAIT_S` of `core/core.py`: 2 s after the write of the record). In a session with a session calibration, each shot waits for its movement check before the analysis, and this wait is a part of the time to the shot data (section 7.1). The usual time of one check with two images of 1280 x 800 was 0.25 s to 0.55 s. This was measured on a cloud computer with 4 processors while other processes ran, not on the capture computer. The limit is as long as the full time target (less than 2 s from the impact to the shot data): a shot that reaches the limit does not meet the target. The time test `flopshot.runner.livetime` does not measure this wait, because its played sessions have no session calibration made by the app and thus no movement check. At the limit the core gives the record to the analysis without the check, and gives a warning. The analysis reads `movement.json` when it reads the record at the start of its job. Thus the movement status is `"not_run"` only if the file is still not there at that time: when other records wait in the queue of the analysis, a late file can still be used. The capture does not wait for the movement check.
- **Each shot gets an analysis, in sequence.** The capture never waits for the analysis. When 5 or more shot records wait (`LIVE_QUEUE_WARN`), the core gives one warning, and again only after the queue became short. When 50 shot records wait (`LIVE_QUEUE_LIMIT`), the next record gets no live result: a warning names the record and tells to use `flopshot-analyse` on the session later. The limit protects the memory and the time of the session end.
- **The session end.** The core ends before the storage writer closes. At the end, when the live analysis is on, the core does the last shot records itself: it handles the results of the writer (also the records that the session end completes), gives each written shot record to the analysis, and handles the results of the analysis tasks (the event, the message and the OpenGolfSim output). It stops when the writer is idle, no job waits and its inbox is empty, or at `CoreConfig.live_analysis_close_s` (10 s). A record with a refused rename counts as work of the writer (`StorageWriter.pending`): the core waits for the rename up to the same limit, and the shot then gets its analysis and its output. If the rename is still refused at the limit, the shot gets no live result, and the writer completes the folder when it closes, or the end or the next open of the session completes it (issue #433). If the time is not sufficient, one warning gives the number and the numbers of the shot records without a live result. Then, at each session end, with and without the live analysis, the OpenGolfSim output gets at most 1 s to send the shots that wait (`OGS_END_FLUSH_S`) and at most 0.5 s to close (`CLOSE_WAIT_S`). Thus the session end can take about 1.5 s longer when shots wait (before issue #243: at most 0.5 s without the live analysis). During the session end the core also handles the messages and the statuses of the OpenGolfSim output, with and without the live analysis, and it reads its inbox again after the wait for the last shots and after the close. Thus each shot that the output got gives its one line (sent or not sent) and its status before the core ends: a shot that is still in the queue at the close is not sent ("output closed"), and a shot whose send did not end in time gets the text that it has no outcome and that FlopShot does not know if OpenGolfSim got this shot ([OpenGolfSim output](opengolfsim-output.md), section 5). The last status tells that the output is closed. A change of the image labels (command `EditRecordAnnotations`) that comes during the session end goes to the storage writer, which is still open. A command that comes after the end fails at once with the text that the session ended (issue #339). The job runner of the disk does the check of the free disk space after each written record. The job runner of the calibration does the jobs of the calibration (`cal_solve`, `cal_presence`, `cal_move`, `cal_shot_move`; issue #362). The two runners close after these two steps, also when one of them fails: a write result that comes during the wait for the live analysis checks the disk too (issue #293). The two closes wait at most 5 s together for the jobs in the queues, as before issue #293; these jobs now run during the two steps. At the session end the core does not handle the results of these jobs.
- **An error outside the analysis** (for example the detector cannot be made, or the writer refuses the task) gives a warning for the record, and the outputs get the record: they tell that it has no live result.
- **Memory.** The record that waits for the OpenGolfSim output is a copy without the images, the radar data and the link lines. The core keeps the last 128 of these copies after the analysis, for "Send the last shot again" (section 10.2). The analysis reads the record from the disk.

**The test of the stored calibration without hardware (issue #411).** `tests/test_live_calibration_play.py` plays a synthetic session through the app core with stored calibration files and the option `"real"`. It compares each live result with `flopshot-analyse --calibration real` on a copy of the session. All the fields must be equal, but `origin`, `run`, `created_utc` and `times`. For a camera calibration that cannot be used, the live result must be equal to `--calibration none`. One difference is by design: `session.json` gives no time for its camera calibration. Thus a replay uses a camera calibration that was made during the session also for the shots before it, and the live analysis does not.

**The warm-up of the spin step of a marked ball (issue #306).** The spin step of a marked ball needs data that is the same for each shot: the mark fields of the pattern at the 4 levels of the search and the grid of the search of all orientations ([vision design](vision-design.md), section 8.7.1; `flopshot.analysis.spin.warm_up`). It takes approximately 0.7 s, one time in each process. The core gives the ball type of the session to the live analysis (`LiveAnalysis.ball_type`) at the start of the session and at each change of the current ball type. When the ball type is `marked` or `radar-marked` for the first time in the session, the live analysis starts the warm-up in its own thread (`core-spin-warm-up`) and does not wait. Thus the first marked shot does not make the data. A session with a plain ball (`normal`, `radar` or no ball type) does not make the data of the spin step and does not run the warm-up (the module of the spin step is loaded with the pipeline of the analysis; that costs no data and no warm-up). The warm-up is not a job of the analysis thread: a shot in the queue does not wait for it. A marked shot that comes while the warm-up runs waits for the end of the warm-up in the spin step and does not make the same data a second time (thus its time is not longer than without the warm-up). The data stays in the process for the later sessions. The warm-up is not at the start of the app: a plain session must not pay for it. Without the live analysis there is no warm-up.

**Dataset tools (milestone 6, issues #39 and #40).** The package `flopshot.dataset` reads the data root for the shot browser and makes the statistics and the export. It does not import Qt. The index reads only `session.json`, `shot.json`, `missed.json`, `labels.json`, the analysis result files of a shot record (`analysis.json`, `analysis_<n>.json`) and `annotations.json` (a summary of the image labels, [shot record format](shot-record-format.md) section 5.9.9), and `reference.json` (the reference data, section 5.10 of that document). It ignores the `.partial` folders and skips a damaged record (the browser shows the problem). Shot data (task V5-T3, issue #92; [shot record format](shot-record-format.md), section 12.10): each shot record carries its best analysis result (module `flopshot.dataset.analysis_index`). A damaged analysis result file does not skip the record: the record has no shot data, and the record tab shows the reason. The index keeps the names and the file signatures of the result files of each shot record, so that it finds a result that arrives after the record (the live analysis, or the replay tool). The statistics give, for the shot records of each session and of the total, the number of results `ok`, `partial` and `failed`, the number of shot records without a result, the number of results from one camera, and for each shot data key the number of measured and of estimated values and the mean and the sample standard deviation (divisor n - 1) of the measured values, in the units of the files. The CSV file has these values in the columns `results_ok`, `results_partial`, `results_failed`, `results_none`, `results_one_camera` and, for each key, `<key>_measured`, `<key>_estimated`, `<key>_mean` and `<key>_sd`. The report has a chart of the results and a table of the keys. The export manifest has the shot data of each record. The shot browser changes only `labels.json` (history source `"browser"`; "mark as bad" sets `reports.bad_capture`, and nothing is deleted). A record of the session that the app records now goes through the core (command `EditRecordLabels`, then `submit_labels` of the storage writer), so the change is in order with the label keys. The core refuses the change if the labels changed after the browser read them: the history of the new labels must start with the history that the core knows. For a record in the label book, the core knows the labels of the book. For an older record, the core keeps the labels that it accepted from the browser in this run. The core answers each command with `LabelEditResult` (accepted, no change, or refused). If the storage writer cannot write `labels.json`, the core sends `LabelsNotWritten`, and it forgets the labels of an older record. For a record of another session, the browser takes the session lock for the time of the write and uses the atomic rewrite of `labels.json`. If another app has the session open, the browser does not change it. The image labels (`annotations.json`, [shot record format](shot-record-format.md), section 5.9.9) use the same two paths: `AnnotationEditor` gives a command for a record of the running session to the core (command `EditRecordAnnotations`, then `submit_annotation_command` of the storage writer), and writes a record of another session under the session lock. The index reads a record again if a file could not be read for a moment (for example, a different program had the file open). The statistics use the counts of the session row (`core.counts`). The total of more than one session counts each record one time. The index marks each session and record of a synthetic session (`synthetic`), and the statistics of real records do not count synthetic records. The app writes them as a CSV file and as an HTML page with inline SVG charts (`<data root>\reports`). [The data set export](dataset-export.md) gives the manifest of the export. Its section 10 gives the command `flopshot-compare-reference`, which compares the shot data with the reference data (issue #144).

## 17. Items that are open

| Item | Issue |
| --- | --- |
| Can OpenCV set the trigger mode and get uncompressed frames from the cameras? Answered in part with the 0C45:636D cameras (11 December 2026): the uncompressed mode YUY2 1280 x 800 at 10 fps gives frames, and OpenCV sets the flag of Focus that stops the frames. Open: the next two rows. | #26 |
| Is Focus Auto the trigger mode of the 0C45:636D cameras? Focus Auto stops the frames (measured on 11 December 2026). A test with a trigger signal must show a frame for each trigger. | #26 |
| Can a backend give the raw data of the 0C45:636D cameras? CAP_MSMF gave no frames; CAP_DSHOW gives BGR (section 5). | #26 |
| Time from the camera trigger to the frame on the computer | #26 |
| How to identify camera A and camera B. Answered in part: the options `--camera-a` and `--camera-b` give the USB serial number or a device path of each camera; without them, the app uses the sequence of the devices (`flopshot/cameras/assignment.py`). Open: only one of the two cameras of the owner has a serial number. The identity of the other camera is its USB port, and it changes when the camera moves to a different port. Without the options, the sequence of the devices can change after a restart of the app: then A and B can change places. The app does not store the selection. | #26, #422 |
| Speed of the controller link for the dump. Measured on 12 December 2026 with the controller board alone (firmware 0.6.0): 10 s of radar data in 12.0 s (291 kB/s). The limit is 16 s (controller link, section 7.6). This is one run on one computer. Open: the other checks of issue #27 with the board. | #27 |
| A test with two frames for each shot (club frame and ball frame), and a flash pattern with different intervals. Do it only if one frame shows overlap problems in stage 3. | #42 |
| Does opening the serial port reset the controller (DTR and RTS lines)? The app must not reset it on connect. Answered for Windows (driver `usbser.sys`, 12 December 2026): with DTR 0 and RTS 0 it does not. Open: Linux and macOS are not measured. | #24 |
| Distance from the ball to the microphone, for the sound delay | Milestone 5 |
| The time limits in section 7 (20 ms, 1000 ms, 2 s, 5 s, 4 s) | #28, then milestone 5 |
| The time window in stream mode (0 ms to 1000 ms after the camera trigger). The frame time is the time when the frame arrives on the computer. If the camera sends a frame later than the end of its exposure, a window that starts at 0 ms can select the frame before the flashes. The window start can need the measured delay. | Milestone 5, camera probe (#26) |
| Stream mode with frames of 1 MB at 120 fps keeps only 2.18 s in the ring (256 MiB). The `shot` record must arrive in this time. | Milestone 5 |

## 18. Tee watcher detector

The package `flopshot.teewatch` finds the ball in the tee zone of each camera (issues #53 and #54). It does not import Qt. The core gives each watch frame to `TeeWatcher.feed` and reads `TeeWatcher.status`. Section 7 and section 9 give the flow (watch frames, `ball present`, the ball-gone check after a shot). This section gives only the decisions of the detector.

### 18.1 One frame of one camera

1. The radius range of a ball image: 0.75 to 1.3 times `ball_r_ref_px` of the camera (the radius that the setup preview measured), else `ball_r_min_px` to `ball_r_max_px`. The detector uses only a region around the zone. A ball is "near the zone" when its centre is in the zone radius plus the largest radius. The region is one largest radius larger, so that a ball near the zone is fully in the region. Below the zone, the region is larger: a tee stem 2.5 times the largest radius long below a ball in the zone does not reach the edge of the region.
2. If `image_sizes` has a size for the camera and the frame has a different size, the view is `dark`. The hint gives the cause ("Camera A gives 1280 x 800 images, but its tee zone is for 1920 x 1200. Save the tee zones again").
3. Lit frame (a watch flash): if an unlit frame of the same camera came in the last 0.2 s, the detector calculates the strobe light level of (lit frame minus unlit frame) in the zone: the 95th percentile, less the noise (the 5th percentile when it is less than 0). This level is the level of the brightest 5 % of the zone. Thus it needs strobe light on at least 5 % of the zone: a ball that covers less of the zone gives the level of the mat. An empty tee on a dark mat gives the level of the mat. The strobe light is seen (`flash_seen` true) when:
   - the level is `flash_min_delta` or more above the room light change. The room light change is the largest level between two unlit frames (in the two directions) in the last 1 s. Thus a lamp on mains power that flickers does not look like a watch flash.
   - the lit frame before it also passes this test against its two unlit neighbours (the unlit frame before it and the unlit frame after it).

   If these tests fail, the strobe light is also seen when the zone mean gives it: for each lit frame, the zone mean less the mean of its two unlit neighbours. A lamp that flickers gives values around 0, and a slow change of the room light gives approximately 0. A working strobe gives the strobe light of the zone (also of an empty tee). The detector uses the values of the last 2 s (8 or more), less the largest and the smallest value (a lamp that comes on). Their mean must be `flash_min_delta` or more, and 3 or more times its standard error (a strong flicker spreads the values). The two newest values must also be half of `flash_min_delta` or more: a lamp that flickers near an odd multiple of half the lit frame rate gives values that change slowly, and their mean can be high while the newest values are low.

   Until the camera gave two unlit frames in 0.3 s, `flash_seen` is empty (null). If `flash_seen` is false, the view is `dark`. If not, the detector searches the difference image. The difference image shows only the strobe light, thus room light and lamps do not show. Without a recent unlit frame, the detector searches the lit frame itself and `flash_seen` is empty (null).
4. Unlit frame: it becomes the reference for the next lit frame. It also gives a view from the image itself.
5. Stream frame (no watch flashes): the detector searches the image itself. `flash_seen` is empty (null).
6. The ball finder (`teewatch/finder.py`) uses the first steps of the ball finder of the checks (median background, small box filter, threshold above the background, connected regions). Then:
   - Dark marks on the ball (issue #135, section 18.5): the detector fills the small holes of each bright region (a hole of not more than 5 % of the region and of a disc of the largest radius) and the narrow dents of its outline (a mouth of not more than 0.7 times and a depth of not more than 0.5 times the radius of the largest disc in the region, and a depth of 1 px or more). The dent between the ball and the tee, and between two balls that touch, has a long mouth: it stays, and the detector searches the dents in its part of the outline again (two levels, the longest dents first). Thus the region of a ball with dark dots is the region of the plain ball; but a dot on the lower half of the ball, between the tangent lines from the bottom of the tee to the ball, is not filled (section 18.5). The largest disc and the peel below use the filled region; the ring test uses the region with only its holes filled; the bright area outside the ball and the second try at half level use the region as it is. After a fill, the disc is around the centre of the plateau of the distance transform (the pixels within 0.05 times the largest radius of its maximum, at most 0.5 px below the maximum), not around the maximum: a dent that stays makes the plateau long, and the maximum moves with the noise. The ring test and the peel use the disc around the maximum, as before. The detector makes not more than 32 searches of a hull for the dents of one image (the regions in their sequence, the largest first), and not more than 24 for one region (a hand on the ball must not take the searches of the brighter part with the ball); a region after the limit of the image is used as it is. A ring with a hole of more than approximately 0.25 times its radius (0.3 times for a small ball image), a ring with a narrow gap (the dent is too deep) and a square or a bar with dark holes stay refused. A disc with a smaller hole is a ball.
   - The largest disc in each bright region gives the ball centre and the radius.
   - A ring outside the disc must be mostly dark. The gap between the disc and the ring is a part of the radius (12 % and 24 %, at least 1.5 px and 2.5 px). For the first disc of a region, the ring starts at the radius of the largest disc in the region. A disc with a radius less than 12 px needs a larger dark part of the ring. A ball that is lit from one side gives a lit part that is narrower than high (section 18.5): its two ends cross the inner ring, but not the outer ring. Thus a disc of 12 px or more also passes when the outer ring is 0.92 dark or more, the inner ring 0.5 dark or more, and the lit samples of the inner ring make 3 arcs or fewer (a square has 4, one at each corner; issue #300). A ball passes. A ball on a thin tee passes. A square (also a small square), a bar and the cup of a tee do not pass. A round object of the size of a ball passes: only the radius range of the measured ball radius stops a smaller round object. The second rule also accepts shapes that are nearly round, because the side-lit ball is itself an ellipse of approximately 1.16: in drawn images most ellipses of 1.2 (82 of 100), some ellipses of 1.25 (22 of 100) and capsules of 1.2 (26 of 100), and triangles with much rounded corners (79 of 100) pass; an ellipse of 1.3, a square, a crescent and a trapezoid stay refused (section 18.5).
   - The detector removes the disc from the region and searches the remainder again. Thus two balls that touch give two balls. The thin tee stays and the detector ignores it.
   - The radius is measured again at half the level between the background and the ball. The level of the ball is the median of the core pixels (within half the radius) that are above the half level of their first median, and the small holes of the pixels at the half level count as ball: dark marks do not make the radius smaller. A ball without marks gets the same value as before.
   - The bright area of the region that is not part of a ball: the region less its thin vertical parts (a horizontal opening 0.45 times the radius plus 3 px wide), less the discs of the balls, less the tee stem below each ball. The detector follows the stem down from the ball, one row at a time, while it is not wider than the radius plus 3 px. Thus a wide rubber tee is not a hand. A stem that is more than 2.5 times the radius long below the ball, or that reaches the edge of the region, is not a tee (for example one or two fingers below the ball): all of its pixels count, also its thin parts.
   - A region that gives no ball (its largest disc fails the ring test, or it is larger than a ball) is tried again at half the level between the background and its brightest part (the 95th percentile). Thus bright specks of the mat that touch the ball do not hide it. The detector does this only when the dimmer part is more than a band of 2 px around the bright part: a square keeps its corners.
7. A hand on the ball: a ball that is not still yet does not become still when the bright area of its region outside the ball is more than 30 % of the ball area, or when the search region outside the ball changed since the last frame of the camera while the ball stayed (more than 10 % of the ball area in pixels changed, after the change of the whole region is removed). A pixel changed when it changed by 25 grey levels or more, and by 6 times the noise or more. The noise is a robust sigma of the change of the region (1.4826 times the median absolute value). The still time then starts again, and the hint is "Take your hand away from the ball" until the still time runs again.

   These rules do not end a still ball. A still ball stays still while its centre stays in `still_px` (a club at address, the takeaway beside the ball, a hand that touches the ball). If the ball finder does not find the still ball (for example, a club head touches it and their bright regions join), the ball stays still while its image stays: of the bright pixels of the ball in the first still frame, at most the radius times `still_px` become dark. A ball that moves by `still_px` makes approximately twice this number dark. Also, 35 % or more of the ring around the ball must stay dark (the ring of the ball finder). A club head covers a part of the ring. A hand over the tee covers all of it, also after it took the ball away: the still time ends. A ball that moves or leaves ends the still time.
8. A gap: when a frame comes more than `stale_s` after the last position of the ball, the still time starts again. The detector does not compare that frame with the scene of the frame before the gap.
9. The balls near the zone give the state:

| Balls near the zone | State |
| --- | --- |
| None, and the image itself (not a difference image) has a zone mean less than 10 grey levels | `dark` |
| None | `no_ball` |
| More than one | `several` |
| One, centre outside the zone | `outside` |
| One, centre in the zone | `moving`, then `still` when the centre stays in `still_px` for `still_s` |

The offset in millimetres comes from the radius of the ball image: one pixel is 42.67 mm divided by the diameter of the ball image.

### 18.2 All cameras together

- With `lit` true in the settings, only the lit frames and the stream frames make the status. The unlit frames do not change the status.
- `stale`: a camera with a zone has no frame in the last `stale_s`.
- If one camera shows one of these states, the status is the first of: `dark`, `several`, `outside`, `no_ball`, `moving`.
- `placed`: every camera with a zone shows `still`. The main window shows "BALL PLACED" for this state. It shows "TEE READY" only when the ball gate of the controller is open (section 10.1).
- `dx_mm` and `dy_mm`: the mean of the cameras that see one ball.

The hint uses the image directions of camera A (camera B if camera A has no zone). Left, right, up and down are directions in the image, not on the mat.

| Status | Hint |
| --- | --- |
| `stale` | "No frames from camera A" |
| `dark` | "No light in the tee zone", or the cause (for example a different image size) |
| `several` | "More than one ball in the zone" |
| `outside` | "Move the ball 12 mm left" (an axis with less than 2 mm is not in the hint). "Move the ball into the tee zone" if camera A does not see the ball. |
| `no_ball` | "Put a ball on the tee" |
| `moving` | "Keep the ball still", or "Take your hand away from the ball" (step 7 of section 18.1) |
| `placed`, `off` | No hint |

### 18.3 Ball-gone check

The core calls `reset` when the gate opens. After the lock-out, it feeds the first 0.5 s of watch frames and calls `gone` with the status of the gate opening. The detector uses the frames that make the status (the first 200 after the reset).

| Result | When |
| --- | --- |
| `unknown` | No frames, or more than half of the frames are dark, or fewer than 3 frames with light |
| `gone` | In all frames with light, no camera sees a ball 5 mm or less from the ball position before the shot |
| `still_there` | A camera sees a ball there in more than half of the frames with light |
| `unknown` | All other cases (mixed frames) |

If a camera did not see the ball before the shot, the detector uses the zone of that camera in place of the ball position.

### 18.4 First values

| Value | First value | Where |
| --- | --- | --- |
| Age of the unlit reference frame | 0.2 s or less | `watcher.REF_MAX_AGE_S` |
| Zone mean of a dark image (no difference image) | 10 grey levels | `watcher.DARK_MEAN_LEVEL` |
| Bright pixel | 30 grey levels above the median, a minimum of 20 | `finder.TEE_ABOVE_BACKGROUND`, `finder.TEE_MIN_LEVEL` |
| Smoothing filter | 3 x 3 pixels | `finder.TEE_BLUR_PX` |
| Dark part of the ring around a ball | 0.8 or more (0.88 for a radius less than 12 px) | `finder.TEE_RING_MIN_DARK`, `finder.TEE_RING_MIN_DARK_SMALL` |
| Dark part of the ring: a lit part that is narrower than high (a ball lit from one side), radius 12 px or more | Outer ring 0.92 or more, inner ring 0.5 or more, 3 lit arcs or fewer on the inner ring (a dark gap of 2 samples or less does not separate two arcs) | `finder.TEE_RING_LONG_OUTER`, `finder.TEE_RING_LONG_INNER`, `finder.TEE_RING_LONG_ARCS`, `finder.TEE_RING_ARC_GAP` |
| Gap between the disc and the ring | 12 % and 24 % of the radius, at least 1.5 px and 2.5 px | `finder.TEE_RING_INNER`, `finder.TEE_RING_OUTER` |
| Width that removes thin vertical parts | 0.45 times the radius plus 3 px | `finder.TEE_STEM_FRACTION`, `finder.TEE_STEM_ADD_PX` |
| Widest tee stem below the ball | The radius plus 3 px; it starts within 0.35 times the radius of the ball centre | `finder.TEE_STEM_MAX_FRACTION`, `finder.TEE_STEM_CENTRE_FRACTION` |
| Longest tee stem below the ball | 2.5 times the radius, and not at the edge of the region | `finder.TEE_STEM_MAX_LENGTH` |
| Dark marks: a hole that is filled | 5 % or less of the region and of a disc of the largest radius | `finder.TEE_HOLE_MAX_FRACTION` |
| Dark marks: a dent that is filled | Mouth 0.7 times and depth 0.5 times the radius of the largest disc or less, depth 1 px or more; two levels in a long dent | `finder.TEE_DENT_MOUTH`, `finder.TEE_DENT_MAX_DEPTH`, `finder.TEE_DENT_MIN_DEPTH_PX`, `finder.TEE_DENT_LEVELS` |
| Dark marks: the work of the dent fill | 32 searches of a hull for one image, 24 for one region; a marked ball on a tee takes 14 to 28 (24 give the same spot) | `finder.TEE_DENT_MAX_CALLS`, `finder.TEE_DENT_REGION_CALLS` |
| Dark marks: the plateau of the distance transform | Within 0.05 times the largest radius of the maximum, at most 0.5 px below it | `finder.TEE_PLATEAU_RADIUS`, `finder.TEE_PLATEAU_DEPTH_PX` |
| Second try of a region at half level | The 95th percentile; only when the dimmer part is more than a band of 2 px | `finder.TEE_HIGH_PERCENTILE`, `finder.TEE_RETRY_MIN_BAND_PX` |
| Radius range with a measured ball radius | 0.75 to 1.3 times the radius | `watcher.REF_MIN_FACTOR`, `watcher.REF_MAX_FACTOR` |
| Strobe light level | 95th percentile of the difference, less the noise | `watcher.LIGHT_PERCENTILE` |
| Room light change | The largest level between two unlit frames in the last 1 s | `watcher.AMBIENT_WINDOW_S` |
| Zone mean of the strobe light | The last 2 s, 8 values or more, the mean 3 or more times its standard error; the two newest values half of `flash_min_delta` or more | `watcher.LIGHT_MEAN_WINDOW_S`, `watcher.LIGHT_MEAN_MIN_PAIRS`, `watcher.LIGHT_MEAN_Z`, `watcher.LIGHT_MEAN_NEWEST_FACTOR` |
| Hand: bright area outside the ball | 30 % of the ball area | `watcher.HAND_EXTRA_FRACTION` |
| Hand: change outside the ball | 25 grey levels and 6 times the noise, in more than 10 % of the ball area | `watcher.SCENE_CHANGE_LEVEL`, `watcher.SCENE_NOISE_FACTOR`, `watcher.SCENE_MAX_FRACTION` |
| A still ball that the finder does not find | At most the radius times `still_px` of its bright pixels become dark, and 35 % or more of its ring stays dark | `watcher.KEEP_LOST_FACTOR`, `watcher.KEEP_RING_MIN_DARK` |
| Stream mode: "moving" that closes the gate | More than 3 s | `core.tee.MOVING_ABSENT_S` |
| Distance to the ball position for the ball-gone check | 5 mm | `gone.GONE_NEAR_MM` |
| Frames with light for the ball-gone check | 3 or more | `gone.GONE_MIN_FRAMES` |
| Smallest hint offset | 2 mm | `hints.HINT_MIN_MM` |
| `flash_min_delta` (4 grey levels, 1 or more), `still_s` (0.5 s to 3 s), `still_px` (0.5 px to 10 px), `stale_s`, ball radius range | See `TeeWatchConfig`. A value out of its range is clamped (`teewatch/limits.py`). | Session settings |

The detector needs approximately 1.1 ms to 1.9 ms for each watch frame of one camera with a ball on a tee (`TeeWatcher.feed` with the drawn tee scene of the tests; the smaller value with a measured ball radius, because the region is smaller), and 3.2 ms to 3.7 ms for a whole 1280 x 800 frame (`find_spots`). Before the fill of the dark marks (issue #135) it was 0.8 ms to 1.4 ms for each watch frame and 2.4 ms to 2.8 ms for a whole frame. The worst case of review 2 is a frame with 10 bright squares of ball size with 30 dark dots each (rough outlines): 3.8 ms to 4.1 ms (the largest of 20 frames 5.1 ms) with a measured ball radius, and 4.9 ms to 5.4 ms (largest 6.3 ms) without one; before the fill 1.4 ms to 1.5 ms and 2.7 ms to 3.0 ms; with the fill and without the limits of its work (`finder.TEE_DENT_MAX_CALLS`, `finder.TEE_DENT_REGION_CALLS`) 21 ms and 25 ms. The limit of 24 searches for one region costs approximately 0.5 ms in this frame (against 32 for one region), and keeps the marked ball under a hand. The test `test_the_work_of_the_dent_fill_is_limited` counts the searches in a similar frame (254 without the limits, 32 or less with them). Measured on a computer with 4 processor cores, load 0.7 to 2.4 (median of the minimum of 3 runs for each frame; the ranges are of 3 to 4 runs), thus these values are possibly a little too large. A JPEG frame needs more time, because the detector must decode it.

Issue #300 made the finder faster with no change of the result. Changes: a region that fails the ring test gets no plateau and no second disc; the 95th percentile of step 7 uses a partial sort (`finder.percentile`, the value of `np.percentile`); the medians of the background, of the half-level radius and of the scene change are counted (`finder.median_int`, the value of `np.median`); the stem trace takes the runs of all rows at once; the outline parts of the dent fill are slices; the numpy path of the dent search (an open part of an outline where `cv2.convexityDefects` fails) uses exact integer cross products; the two rings of the ring test are sampled together. The same results were checked: the tee watcher tests (931 calls of the tests with `teewatch`, `tee_` or `calibration_gate_tee` in their names, with 30371 calls of `find_spots` and 6797 of the scene-change check also done with the code of the first part of #300 (below): the same result in each call, except 6 calls of tests that change a constant of the finder for the test); 3000 random drawn scenes (balls with dots, balls on a tee, rough squares, bars, ellipses, side-lit balls, two balls that touch; with and without a radius range) and the 240 search images of the command below: the same result, except one scene where `cv2.distanceTransform` (OpenCV 5.1.0) gives different values (up to 1e-6) for the same input from run to run and two discs of the same size change their sequence (the code before the change does the same); `python -m flopshot.synth.study.marking.tee_finder rings`: 40 of 40 in each of the 4 cases.

Method of the time: `python -m flopshot.synth.study.marking.tee_finder time` measures `TeeWatcher.feed` with 20 frames (1280 x 800) of the drawn tee scene, with and without 10 rough squares of ball size with 30 dark dots each, in stream mode (`lit` None, thus no difference image), with and without a measured ball radius of 18 px (5 rounds; each frame gets the minimum of 3 runs; the result is the median and the largest of the 20 frames). Measured on 17 December 2026 on a computer with 4 processor cores (8 threads; processor load 1 % to 4 % before and after each run, no other Python process), one state after the other: `main` before #300, the first part of #300 (the ring test, the plateau after the ring test, `finder.percentile`) and all of #300:

| Frames | `main` before #300: median / largest frame | First part of #300 | All of #300 |
| --- | --- | --- | --- |
| Rough squares, measured radius | 6.74 ms / 7.50 ms | 6.17 ms / 6.99 ms | 4.20 ms / 4.76 ms |
| Rough squares, no measured radius | 9.01 ms / 10.02 ms | 7.95 ms / 8.99 ms | 5.68 ms / 6.41 ms |
| Tee scene, measured radius | 3.88 ms / 3.94 ms | 3.85 ms / 4.00 ms | 2.19 ms / 2.25 ms |
| Tee scene, no measured radius | 5.11 ms / 5.16 ms | 5.10 ms / 5.19 ms | 3.14 ms / 3.22 ms |

For the rough squares this command gives approximately 1.6 to 1.8 times the values of the paragraph above; the finder before pull request #297 also gives larger values with this command (rough squares 2.57 ms and 4.63 ms, tee scene 2.28 ms and 3.52 ms), thus the cause is the method or the state of the computer, not the finder. The largest frame with the rough squares and without a measured radius stays above 5 ms. Profile of that frame (search region 417 x 325 px, 6.4 ms): the dent fill with its 32 searches 1.9 ms (the cv2 path approximately 25 us for each search; the numpy path, approximately 28 % of the searches, before the change approximately 160 us, now approximately 90 us, of which 29 us are the failing `cv2.convexityDefects` call); the peel of the 10 square regions 1.6 ms (approximately 120 us for each region: distance transform 20 us, disc fit 30 us, ring test 48 us); the hole fill 0.3 ms; the check if the dents can give a ball 0.3 ms; the half-level radius 0.25 ms; the stem trace 0.2 ms; the blur, threshold and labels 0.4 ms. With a measured radius the search region is 216 x 179 px. Fewer searches of the dent fill give less time (largest frame without a measured radius: 24 searches for each image 5.8 ms, 16 for each image and 16 for each region 5.3 ms), but each limit change is not made: it is not tested on the marked scenes, and also 16 searches do not give 5 ms. The plain tee scene needs most of its time for the 11 searches of the dent fill of the plain ball (approximately 1.3 ms before the change).

When the image itself is searched, without a difference image (`watcher.py`, `_feed`): `search` is the region of the frame; only a lit frame (`lit` True) with an unlit frame of the same camera of at most `REF_MAX_AGE_S` (0.2 s) before it is searched as the difference (lit - unlit). Thus each unlit frame, each stream frame (`lit` None) and each lit frame without a recent unlit frame searches the raw image, with the rough objects in the zone. How often: in trigger mode the cameras make watch frames 19 times each second and every second frame is lit (section 7), thus approximately 9.5 raw searches each second for each camera; in stream mode `TeeManager.feed_stream` (`core/tee.py`, `STREAM_FEED_HZ`) gives the newest frame of each camera with a zone, at most 20 frames each second for each camera, all of them raw searches; the setup preview (`ui/tee_zone.py`, `PreviewDetector`) searches at most 5 frames each second (`DETECT_INTERVAL_S` 0.2 s), raw. When the search has no measured ball radius (`TeeWatcher.radius_range`): when the tee zones were saved without a measured radius (fewer samples than `RADIUS_MIN_SAMPLES` in the setup preview), with a settings file of before the measured radius, and in the setup preview always (it has no measured radius). Then the radius range is 6 px to 60 px and the search region is larger. In these cases a frame with many rough objects of ball size in the zone takes more than 5 ms in this measurement; at 20 frames each second for each of 2 cameras this is approximately 26 % of one processor core.

### 18.5 A ball with dark marks

A marked ball (ball type `marked` or `radar-marked`, the dot pattern of [the ball marking pattern](ball-marking-pattern.md)) has dark dots on its image. The detector does not know the ball type: it finds a plain ball and a marked ball with the same rules (owner decision, issue #135). Before the change of issue #135, one dark dot near the centre of the ball image made the largest disc in the bright region less than half of the ball radius, and the detector found no ball (0 % of the balls with the pattern `a1` in black ink, [ball marking pattern](ball-marking-pattern.md), section 9).

The limits, with the numbers of the synthetic tee scenes of the marking study (`flopshot.synth.study.marking.fragment`, scene `tee`: pattern `a1`, mark albedo 0.08, 0.3 and 0.5, 0.5 m and 0.7 m, cameras A and B, the 8 random orientations of seed 102: 16 scenes for each albedo and distance; the radius range of the true radius; the plain ball with the same noise is the reference):

| Value | Limit (tests) | Largest value measured |
| --- | --- | --- |
| Found (the view `still`, the centre within 0.25 times the true radius of the true centre) | 100 % | 100 % in each of the 6 rows (before: 0 % to 75 %) |
| Centre of the marked ball from the centre of the plain ball (the last lit frame) | 1.5 px | 0.97 px (median 0.06 px to 0.48 px) |
| Radius of the marked ball against the radius of the plain ball | 2.5 % | -0.54 px, -1.7 % (median -0.05 px to -0.17 px) |

The median of the centre difference is larger than before the correction of review 2 (0.01 px to 0.06 px), because the disc of a filled region is now around the centre of the plateau of the distance transform, and the disc of the plain ball (no fill) is around its maximum, as before. Against the true centre the marked ball is as near as the plain ball: over the 160 scenes of the seeds 7, 11, 13, 102 and 2026 (black ink), the mean distance of the mean centre from the true centre is 2.81 px against 2.95 px (camera A, 0.5 m), 8.90 px against 9.01 px (camera B, 0.5 m), 2.11 px against 2.23 px (camera A, 0.7 m) and 5.39 px against 5.38 px (camera B, 0.7 m). (The distance of the plain ball from the true centre is the bias of the lit part of a ball that is lit from one side.)

The tests are `tests/test_teewatch_marked_render.py` (these scenes) and `tests/test_teewatch_marked.py` (drawn scenes: a marked ball on a tee, two marked balls that touch, a hand on a marked ball, the ball-gone check, and the objects that stay refused).

- The 3 worst orientations of the study (the most mark area in the centre, the smallest largest bright piece, the most mark area on the outline; 36 scenes): the detector finds all. With black ink the centre is within 1.00 px and the radius within -2.0 % of the plain ball.
- Other seeds of the random orientations (review 2, finding 1; black ink, 8 orientations, cameras A and B). The seeds of issue #300 (7, 11, 13, 102 and 2026): the detector finds 40 of 40 scenes in each of the 4 cases (cameras A and B, 0.5 m and 0.7 m; the plain ball 40 of 40; synthetic images, `python -m flopshot.synth.study.marking.tee_finder rings`). This result of 40 of 40 is for these 5 seeds only. Before the ring test for a lit part that is narrower than high (issue #300), camera B at 0.5 m found 37 of 40: seed 7 `random-05` and `random-06` and seed 13 `random-03` were missed (below); with seed 7 and the mark albedos 0.3 and 0.5 it found 7 of 8 (`random-05`). The test `test_another_seed_of_orientations` states that seeds 7 (0.5 m and 0.7 m) and 13 (0.5 m) have no miss.
- 10 other seeds (review of pull request #311, finding 1; seeds 1, 2, 3, 4, 5, 6, 8, 9, 10 and 12; 8 orientations each; `a1`, mark albedo 0.08; synthetic images; `python -m flopshot.synth.study.marking.tee_finder rings --seeds 1,2,3,4,5,6,8,9,10,12`, which prints the scenes that are not found and the scenes out of the limits): camera B at 0.5 m finds 78 of 80 marked balls, the plain ball 80 of 80. Not found: seed 3 `random-00` and `random-04`. Out of the limits: seed 8 `random-01` (centre 1.95 px from the plain ball, the limit is 1.5 px) and seed 3 `random-07` (radius -2.72 %, the limit is 2.5 %). The other 3 cases: 80 of 80, in the limits. `main` before #300 gives the same views in these 4 scenes (check of the reviewer), thus #300 did not cause them, but gives no margin there. The main session repeated seeds 3 and 8 (14 of 16 on camera B at 0.5 m, the same 2 scenes not found and the same 2 scenes out of the limits), and the fix agent of pull request #311 repeated all 10 seeds with the command above (the same numbers). On camera B at 0.5 m, 4 of the 1040 lit frames of the marked ball fail both rules of the ring test (2 in the 2 scenes not found, 2 in scenes that become still in time); all 1040 lit frames of the plain ball pass. "Not found" means: not `still` at the last lit frame (1.26 s). The ball is not lost: it is late by one still period. The cause, in the 2 scenes not found: the scene is the same in each frame, only the noise changes. The lit part of the ball is 85 px wide and 99 px high, thus the distance transform of its region has a ridge with two maxima 3 px apart (42.2 px and 42.0 px for the plain ball; a small dot on the outline of the lit part makes the lower one 0.2 px smaller, thus the two are equal or nearly equal). In 1 of 13 lit frames the noise of one edge pixel makes the upper one the maximum (`cv2.minMaxLoc` gives the first of equal values, the upper one), the disc of the ring test is 2.9 px higher, and the bottom of the outer ring is inside the lower end of the lit part: outer ring 0.859 (`random-04`: 0.875), inner ring 0.719, 1 lit arc. Both rules fail, the view is `no_ball`, and the still time starts again. `test_one_lit_frame_without_the_ball_today` (`tests/test_teewatch_marked_render.py`) states this behaviour for seed 3 `random-00`. No correction is made in #300 (a wider rule accepts more shapes that are not round, see below). A decision for the owner: accept this until the test with the real cameras (#53), or a rule of the watcher for one lit frame without a ball in the still period.
- The other dot patterns of the study with black ink (`a1-small`, `a1-12`, `a1-big`, `a1-equal`, `a1-6large`; before the change 0 % to 38 %; measured before the correction of review 2): the detector finds 31 or 32 of the 32 random scenes of each pattern and all 12 worst scenes. The two misses (`a1-big` and `a1-equal`, camera B at 0.5 m) and the largest radius error (+7.9 %, `a1-big`, `worst-pieces`, camera B at 0.5 m) come from camera B at 0.5 m (below). Else the centre is within 0.99 px and the radius within -2.7 % of the plain ball. The line patterns (`lines-3`, `lines-3-wide`, `lines-2`) are not corrected: a black line cuts the ball image into pieces, and the detector finds 0 % to 33 % of them, as before.
- Camera B at 0.5 m in these scenes was near two limits also for the plain ball. The side of the ball away from the strobe is dark, thus the lit part is narrower than high: both rings together were 0.805 to 0.812 dark (the limit is 0.8). The cause (issue #300, seed 7, the plain ball, synthetic images): the true radius is 50.8 px, the lit region is 85 px wide and 99 px high, and its largest disc has a radius of 41.7 px. The inner ring (radius 46.7 px) is lit at 24 of its 64 samples, at the two ends of the lit part (62 to 129 degrees and 259 to 321 degrees, 90 degrees down), and is 0.61 to 0.63 dark; the outer ring (51.7 px) is lit at 0 or 1 sample and is 0.98 to 1.0 dark. The tee is not part of the bright region of the ball in these scenes. In the synthetic scene the strobe is 0.10 m beside camera A, on the side away from camera B, and 0.08 m above it (this position is not a design): seen from the ball, the strobe is 38 degrees from camera B at 0.5 m and 27 degrees at 0.7 m (camera A: 15 and 11 degrees). Thus camera B sees a ball that is lit from one side. Whether the real rig has the same angle is open (issue #53). The detector keeps the limit 0.8 and adds the test for a lit part that is narrower than high (section 18.1, step 6): the plain ball of camera B at 0.5 m has an outer ring of 0.98 to 1.0 (limit 0.92), an inner ring of 0.63 (limit 0.5) and 2 arcs (limit 3) in all 520 lit frames of the 40 scenes. The marked ball there has the smallest margin: an outer ring of 0.922 to 1.0 (0.922 is 5 lit samples of 64; 6 lit samples fail), an inner ring of 0.61 to 0.70 and 2 arcs; all 520 lit frames pass. The margin of the plain ball in the other cases is the first test: both rings together 1.0 (camera A, 0.5 m and 0.7 m) and 0.906 to 0.930 (camera B, 0.7 m), against 0.8. In drawn images of a ball with Lambert shading (`side_lit_ball` of `tests/test_teewatch_side_light.py`, radius range 0.6 to 1.4 times the radius; 8 directions of the light, 0 to 315 degrees in steps of 45 degrees; measured by the fix agent of pull request #311), the found count of the 8 directions, before #300 (the first rule only) / now:

  | Radius | 30 degrees | 34 | 36 | 38 | 40 | 42 | 45 | 48 and 50 |
  | --- | --- | --- | --- | --- | --- | --- | --- | --- |
  | 18 px | 8 / 8 | 8 / 8 | 6 / 8 | 7 / 8 | 0 / 1 | 0 / 1 | 0 / 4 | 0 / 0 |
  | 30 px | 8 / 8 | 8 / 8 | 8 / 8 | 8 / 8 | 8 / 8 | 4 / 8 | 0 / 7 | 0 / 0 |
  | 40 px | 8 / 8 | 8 / 8 | 8 / 8 | 8 / 8 | 8 / 8 | 0 / 7 | 0 / 7 | 0 / 0 |
  | 50 px | 8 / 8 | 8 / 8 | 8 / 8 | 8 / 8 | 8 / 8 | 8 / 8 | 0 / 6 | 0 / 0 |

  Thus with both rules the ball is found in all 8 directions up to 38 degrees, and for a radius of 30 px to 50 px in 6 to 8 of 8 directions at 42 and 45 degrees; at 48 and 50 degrees the lit part is too narrow for both rules. For a radius of 18 px the second rule has almost no margin: at 40 to 45 degrees the inner ring is 0.469 to 0.531 dark (the limit is 0.5) and the outer ring 0.81 to 1.0 (the limit is 0.92), and the count is 1, 1 and 4 of 8 at 40, 42 and 45 degrees: it is not monotonic, because one pixel decides. (The text before this correction gave "2 to 4 of 4 directions" for 18 px to 50 px; that was not true for 18 px.) `test_a_small_ball_lit_from_one_side_today` states the counts of 18 px. A square (also with round or cut corners, also turned), a bar, an ellipse of 1.3 and fingers on the ball stay refused; a smaller limit of the first test, or a ring further out, lets more squares pass. And the radius range of the tests is that of the true radius, while the half-level radius of the plain ball is 22 % less than the true radius: it is only 4 % above the smallest radius of the range. (In the app the setup preview measures the reference radius with the same finder, thus the range is around the half-level radius.) A dot on the dim edge that is not a narrow dent (part of the dot is just below the threshold) can make the largest disc 0.4 px smaller, and the ring test fails in some frames; or the half-level radius falls below the range, and the radius of the threshold region (3 px larger) is used. Example (seed 7, `random-05`): both rings of the marked ball together were 0.797 dark in most lit frames (the plain ball: 0.805), thus the ball was not found in most frames and never became still; the second test of the ring finds it now (outer ring 0.92 to 0.95, inner ring 0.61 to 0.66, 2 arcs).
- A dot on the lower half of the ball, between the two tangent lines from the bottom of the tee to the ball (approximately 20 to 160 degrees, 90 degrees down), is not filled (review 2, finding 3). The tee makes one long dent there. The detector searches the dents in its part of the outline again, but in that part the hull of the outline is on the side of the ball: a dot that cuts into the ball outline there is no dent. The effect is not only a centre that moves: the ball can be lost. In the drawn tee scene with one black dot of 0.13 R (the 5.5 mm dots of `a1`, not foreshortened) with its centre at 0.95 R, the detector finds the ball at 6, 11 and 12 of the 13 angles from 30 to 150 degrees (R = 18, 30 and 40 px; `test_a_dot_on_the_lower_half_above_the_tee`; before the second ring test of issue #300: 1 or 2 of 13); without the tee it finds the ball at all 13. The second ring test finds the ball because the dot makes the lit part narrower than high, as the light from one side does. With the dot centre at 1.0 R it finds 12 to 13 of the 13 (before: 6 to 13). Issue #301 (drawn images, `python -m flopshot.synth.study.marking.tee_finder dots`, angles 20 to 160 degrees in steps of 5 degrees, 29 angles): with the dot centre at 0.95 R, 12, 3, 1 and 0 of 29 angles lose the ball for R = 18, 30, 40 and 50 px (before #300: 22, 24, 23 and 23); at 0.9 R 13, 18, 18 and 19 (before: 16, 22, 21 and 21); at 1.0 R 3, 0, 0 and 0 (before: 9, 12, 0 and 1). With the dots of `a1` drawn on a sphere (orthographic, foreshortened at the edge of the image; 500 random orientations of seed 1 for each radius, 416 to 482 of them with a dot on the lower outline), no orientation loses the ball for R = 18, 30, 40 and 50 px, before and after #300. (An earlier measurement with another drawing, before #300, lost 4 of 336 scenes for R = 18 px.) In the rendered scenes of the study the tee does not join the bright region of the ball (the plain ball, last lit frame, at 0.5 m and 0.7 m, cameras A and B; the synthetic tee is a cylinder of 5 mm, 0.23 times the ball radius wide, without a cup, and a dark line separates it from the ball), thus this limit cannot occur there: 0 of 80 scenes are lost in each of the 4 cases (seeds 7, 11, 13, 102 and 2026, 16 orientations each; a scene is lost when the marked ball is not found and the plain ball is found). All these numbers are from synthetic and drawn images. The commands that make them again: `python -m flopshot.synth.study.marking.tee_finder dots --part single` (one flat dot), `... dots --part drawn --count 500 --seed 1` (the dots of `a1` on a sphere) and `... dots --part rendered --count 16` (the rendered scenes). Decision: the owner decided on 17 December 2026 that no correction is made now. The case must be tested with real marked balls on a real tee with the real cameras in the milestone "Vision 12: real-shot tuning and acceptance" (issue #301, which stays open in that milestone). The two questions of that test: does the real tee (with a cup) join the bright region of the ball in the image, and is a real marked ball on the tee lost in some orientations. A dot where the tee meets the ball moves the centre by up to 2.2 px (0.05 times the radius, R = 40 px, `test_a_mark_where_the_tee_meets_the_ball`). A trial that also filled the dents of the region less its thin vertical parts (the opening of step 6 of section 18.1) found the ball at nearly all these angles, but it lost the marked ball under a hand with two fingers (`test_a_hand_on_a_marked_ball_is_not_placed`): it is not in the code.
- The centre of a marked ball from frame to frame (review 2, finding 4). Before the correction of review 2 the centre of one scene (seed 7, `random-00`, camera A, 0.5 m) jumped by 1.5 px between two positions: the distance transform of the filled region had a long plateau, and its maximum moved with the noise. With a `still_px` of 1 px, the ball never became still. Now the spread of the centre around its mean is 0.43 px in that scene (the plain ball 0.02 px), and the ball becomes still in the same frame as the plain ball also with a `still_px` of 1 px. Over the 160 scenes above, the largest spread is 0.43 px (camera A, 0.5 m), 0.46 px (camera A, 0.7 m), 0.60 px (camera B, 0.5 m) and 0.95 px (camera B, 0.7 m); the plain ball has up to 0.06 px, 0.51 px, 0.89 px and 0.85 px. Thus a `still_px` of 2 px (the default) has a margin of approximately 2 times the largest spread; a smaller `still_px` can delay the still state with camera B, for the plain ball too. The plateau is small (0.05 times the radius: 0.9 px for a radius of 18 px): with a larger plateau (0.25 times the radius) the spread was a little smaller, but bright specks of the mat that touch a plain ball moved its centre by up to 0.77 px from the true centre (0.21 px before), because the dent fill joins the specks to the ball. `test_the_centre_of_a_marked_ball_is_stable` states the spread of the scene of seed 7.
- Round objects of ball size with small holes or shallow notches are balls now (review 2, finding 7): a disc with a hole of up to approximately 0.25 times its radius (0.3 times for a radius of 10 px to 12 px), a wheel with 8 to 16 spokes, a disc of mesh, a disc with 8 to 12 shallow notches, a hexagon or an octagon with 2 holes, an ellipse of 1.1 or 1.2 with one dot (since the second rule of the ring test of issue #300 also most plain ellipses of 1.2 and some of 1.25: see the next item). This follows from the rule that a round object of the size of a ball passes (section 18.1). A cog with 10 notches (radius 24 px in a disc of 30 px) passed with the fill without a limit; with the limit of 24 searches for a region it is refused. Pac-man and C shapes, crescents, squares with notches, cut corners or slots, a hand with fingers, club heads with grooves, the tee alone, cogs with 6 or 8 notches and an ellipse of 1.3 stay refused.
- Shapes that are not round (review of pull request #311, finding 2). The second rule of the ring test (a lit part that is narrower than high) accepts more shapes that are nearly round. Drawn shapes (level 12 + 170 on a mat with noise of sigma 3, with and without a Gaussian blur of sigma 1 px; 10 half sizes from 8 px to 50 px; 5 rotations, 0 to 90 degrees; radius range 6 px to 60 px; thus 100 images for each shape; numbers of the reviewer, repeated by the main session and by the fix agent), found of 100, `main` before #300 → now:

  | Shape | Before | Now |
  | --- | --- | --- |
  | Ellipse 1.2 | 28 | 82 |
  | Ellipse 1.25 | 2 | 22 |
  | Capsule (a rectangle with two round ends) 1.15 | 68 | 78 |
  | Capsule 1.2 | 19 | 26 |
  | Triangle with corners rounded by 0.85 of the inscribed radius | 55 | 79 |
  | Rectangle 1.1, corners rounded by 0.7 of the half height | 13 | 21 |
  | Rectangle 1.15, corners rounded by 0.85 of the half height | 13 | 26 |
  | Disc with a straight cut, 0.2 times the radius deep (10 % of the diameter) | 61 | 80 |

  A disc of radius 30 px that the edge of the image cuts by 20 % is now found in 3 of 3 images (before: 0 of 3), with an x error of 2.9 px. The cause is the purpose of the rule: the side-lit ball of camera B at 0.5 m is itself an ellipse of approximately 1.16 (85 px wide and 99 px high), thus a rule that accepts it also accepts an ellipse of 1.2. Stay refused (0 of 100, also before): an ellipse of 1.3 or more, a square, a crescent, a trapezoid (a club head or a shoe), a rounded rectangle of 1.25 or more; a square with corners rounded by 0.3 of the half side is found in 2 of 100 (half size 8 px with the blur, also before), and a capsule of 1.3 in 2 of 100 (before: 1). The tests: `test_shapes_that_stay_refused` (a square, a square with corners rounded by 0.3, an ellipse of 1.3, crescents, trapezoids; half sizes 10 px to 50 px, 4 rotations, with and without the blur: no image is found) and `test_ellipses_of_1_2_and_1_25_today` (the behaviour of today, not a goal: 39 and 8 of 48 images; before #300 11 and 1).
- The radius changes pixels into millimetres (the offset of the hint, the 5 mm of the ball-gone check, and the reference radius that the setup preview measures). A radius that is 1.7 % too small gives millimetres that are 1.7 % too large: 0.2 mm in a hint of 12 mm, 0.09 mm in the 5 mm of the ball-gone check. This is small against the bias of the half-level radius for a ball lit from one side (section 18.6: approximately 13 %; in the tee scenes of the study, the half-level radius of the plain ball is 15 % to 22 % less than the true radius).
- The ball-gone check and the tee zone preview use the same finder: they give the same result for a marked ball as for a plain ball (`tests/test_teewatch_marked.py`, `tests/test_teewatch_marked_preview.py`).
- The plain ball does not change: the same scenes with the plain ball give the same centre (largest difference 0.03 px) and radius (0.01 px). In the frames of the tests of the tee watcher, 4 of 22144 calls of the ball finder give a different number of balls (a dim ball with noise holes is now found; a ball inside the bright region of a hand is not found), the largest difference of a centre is 0.26 px and of a radius 0.90 px; all these tests pass without a change (measured again after the correction of review 2).
- The time of the detector for one watch frame: see section 18.4.
- Limits of these numbers: all are from synthetic images. The pattern `a1` is provisional. The real contrast of the marker at 850 nm is not known until issue #134. The synthetic ball has no dimples and no gloss. Nobody operated the tee watcher with a marked ball and the real cameras (issue #53).

### 18.6 Items that only the real cameras can confirm

- The level of the ball in the difference image with a watch flash of 12 us, through the 850 nm filter. This sets the threshold and `flash_min_delta`.
- The level of the mat in the difference image. A ball that covers less than 5 % of the zone does not change the strobe light level. A mat that gives less than `flash_min_delta` (4 grey levels) with the noise of the real camera gives `dark` without a ball, and the health check of the core then stops the strobe. Measure the level of an empty tee, and set `flash_min_delta` below it.
- Room light that flickers strongly at 850 nm (for example a lamp with a filament near the tee): the room light change is subtracted from the strobe light level. The zone mean of the strobe light then decides. In the tests, an empty tee on a mat with +15 grey levels of strobe light passes with 60 grey levels of room light at 30 % flicker and 100 grey levels at 10 %. A dark mat (+6) with strong flicker (60 at 50 %, 100 at 30 %) can still give `dark`. A lamp with a flicker frequency that is a multiple of the lit frame rate (9.5 Hz at 19 watch frames each second) looks constant to both rules. A lamp with a flicker frequency at (or very near) an odd multiple of 9.5 Hz (for example 123.5 Hz) is bright in each lit frame and dark in each unlit frame: it looks like a watch flash to both rules, also when the strobe does not flash. Lamps on mains power flicker at 100 Hz or 120 Hz, which is not such a frequency.
- The shape of the ball image with the real light: the shading on the ball, the tee, and the dimples. These can change the radius and thus the millimetres. With a ball that is lit from one side (Lambert shading), the half-level radius is smaller than the true radius: the millimetres are approximately 13 % too large (review note N3). The positions in pixels and the still test do not change.
- The width and the length of the real tee and of a finger in the image. A finger directly below the ball, not wider than the radius and not longer than 2.5 times the radius below the ball, looks like a tee stem; a hand that moves is still found by the scene rule. A tall rubber tee that shows more than 2.5 times the radius below the ball is not a tee: if it is wide, the ball does not become still. A light that flickers in the search region (a lamp reflection) changes the region between frames and stops the start of the still time, as a hand does.
- A club head at address: the real image of the club against the ball (stream mode). A club that covers the ball in the image ends the still time.
- The radius range of the ball image at the real camera distance.
- A marked ball (section 18.5): the contrast of the real marker at 850 nm (issue #134), the dots with the dimples and the gloss of a real ball, and a dot on the edge of the real ball image.
- The noise of the ball centre from frame to frame, against `still_px`.
- Room light that changes in 50 ms (lamps on mains power), which can show in the difference image.
- The relation between the image directions of camera A and the directions on the mat.
