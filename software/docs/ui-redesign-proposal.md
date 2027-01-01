# FlopShot capture app: proposal for a new user interface

## 1. About this document

This document is the result of phase 1 of issue #542: the analysis of the present user interface of the capture app, and a proposal for a new one. It is a proposal. The owner decides (section 11).

- Section 3 shows the present windows. Section 4 gives the present flows, step by step. Section 5 gives the gaps.
- Section 6 gives three directions for a new user interface, with mockups. Section 7 recommends one. Section 8 gives its rules.
- Section 9 gives the parts that need a change of the core. Section 10 gives the plan of the build. Section 11 gives the decisions for the owner. Section 12 tells what was not checked.

How the analysis was made:

- The code of `software/host/src/flopshot/ui` and of the core, and the documents [capture app design](capture-app-design.md), [camera calibration](calibration.md) and [calibration fixture](calibration-fixture-spec.md), were read. Each cause in this document names a file and a line of `main` at the commit `f4946585`. Pull request 549 came after this commit: the time for each pose of the camera calibration is now 8 s to 30 s (default 8 s, before 4 s to 30 s and 5 s), and each pose has two short flash sequences. The numbers for a pose in sections 4.4 and 5.1 are from before this change.
- The app was run with the simulated controller and the offscreen Qt platform. The script `software/host/tools/ui_screenshots.py` made the screenshots in [`ui-redesign/present`](ui-redesign/present/README.md). All pictures are simulated pictures or drawings.
- No hardware was used. The observations of the bench session of 29 December 2026 come from the owner (issues #541 and #542).
- The numbers of clicks are counted from the code of the windows. A click on a menu title is 1 click, a click on a menu item is 1 click, and a selection in a list is 2 clicks.

Words in this document:

| Word | Meaning |
| --- | --- |
| Player | A person who hits balls. The player stands at the mat, 2 m to 3 m from the screen, with a club in the hand. |
| Hit state | One statement for the player: can the player hit now, and if not, what must the player do. |
| Arm state | The safety statement: is the strobe armed, and for how long. The texts of the arm state do not change in this proposal. |
| Page | A view inside the one window of the new app. A page is not a window. |

## 2. Summary

1. The present app has 9 windows and approximately 80 settings. The functions are correct, but a task is spread over more than one window, and no window tells the user what is missing before a shot.
2. The largest gaps are these:
   - There is no single place that tells "ready" or "not ready". The player must join a red "ARMED" text with a small tee text.
   - The largest text of the window (PASS) is the result of the capture checks. It is not the result of the shot. A green PASS can show together with "Shot data: failed".
   - The shot data is too small to read from the mat (22 point numbers, 10 point marks).
   - The light for the focus step and for the tee zones needs conditions in three windows, and no window names all of them.
   - The values that the user types are lost: the board file, the measured sizes of the board, the arm time, the mode. The stored tee zones are not sent in a new session.
   - The camera calibration runs on a clock and has no live view. A refused calibration gives one paragraph.
3. Three directions are compared: A, one guided window with steps; B, a play screen with a setup assistant; C, a dashboard with panels.
4. **Direction B is recommended.** One window. The play screen is the home page: a large hit state, large shot data, the history, and the camera pictures, the tee status and the radar that the owner likes. A page "Setup" is a list of the steps of a session with their state, and each line has one button. The arm state and the Stop button are in the same place on each page.
5. Most of the gaps can be closed in the user interface. Seven items need a change of the core (section 9). The most important ones are the light without a tee zone, the live view of the board, and the change of the rotation during a session.
6. The build has 11 small parts (section 10). The app can be used after each part.

## 3. The present windows

The table gives each window of the present app. The folder [`ui-redesign/present`](ui-redesign/present/README.md) has all the screenshots, with the state of each one and how it was made.

| Window | How the user opens it | Contents |
| --- | --- | --- |
| Connection page | At the start of the app | Controller (serial port, simulator, TCP), camera A, camera B, camera mode |
| Start a session | After the connection page, and the menu "Session" | 22 controls: the names, the club list, the notes, the mode, and 11 controls of the reference device |
| Main window | After the start | 11 rows: status, session counts, verdict, shot data, labels, images and checks, radar, history, buttons, messages |
| Settings | Menu "Tools" | 6 tabs: Controller (40 values), Cameras, Session, Strobe, OpenGolfSim, Firmware |
| Setup preview | Menu "Tools" | The live image of each camera, the focus value, the tee zones |
| Calibration | Menu "Tools", or the calibration badge | 3 tabs: Session calibration, Camera calibration, Pictures of the board |
| Unit profile | Menu "Tools" | The stored settings of the unit and their differences |
| Shot browser | Menu "Tools" | The recorded sessions |
| Fault | The app opens it | The fault text. The user must close it before the next arm. |

The main window before the session, and after the start (not armed):

![The main window with no session](ui-redesign/present/10-main-no-session.png)

![The main window after the start of a session](ui-redesign/present/20-main-session-started.png)

The connection page and the window "Start a session":

![The connection page](ui-redesign/present/01-connection-first-start.png)

![The window Start a session](ui-redesign/present/12-session-dialog.png)

The main window with the strobe armed: the tee watcher off, and the tee watcher on with the ball ready. The player must read the two indicators at the top right.

![Armed, tee watcher off](ui-redesign/present/21-main-armed.png)

![Armed, the ball is ready](ui-redesign/present/28-main-armed-tee-ready.png)

The main window at 1366 x 768:

![The main window at 1366 x 768](ui-redesign/present/23-main-pass-1366x768.png)

A shot that failed, a record of a missed shot, and a controller that does not answer:

![FAIL](ui-redesign/present/30-main-fail.png)

![MISSED](ui-redesign/present/32-main-missed.png)

![The controller does not answer](ui-redesign/present/34-main-link-silent.png)

The fault window of a controller fault, and the same window for the health check of the tee watcher (gap M8):

![The fault window](ui-redesign/present/40-fault-window.png)

![The fault window for the tee watcher](ui-redesign/present/43-fault-window-watch-flash.png)

The settings window: the tab "Controller" (the tab that opens), the rotation in the tab "Cameras", and the tab "Session":

![Settings, Controller](ui-redesign/present/51-settings-controller.png)

![Settings, the rotation of the cameras](ui-redesign/present/55-settings-camera-rotation.png)

![Settings, Session](ui-redesign/present/56-settings-session.png)

The setup preview with the tee zones:

![The setup preview](ui-redesign/present/61-preview-zones-drawn.png)

The calibration window: the tab "Camera calibration" as it opens, and all its content (1447 pixels high):

![Calibration, the tab Camera calibration](ui-redesign/present/100-camera-calibration.png)

![All the content of the tab Camera calibration](ui-redesign/present/101-camera-calibration-all.png)

The focus step, a pose of the cycle, and a calibration that is refused:

![The focus step](ui-redesign/present/104-focus-step.png)

![Pictures of the board, move](ui-redesign/present/107-board-move.png)

![A refused camera calibration](ui-redesign/present/110-board-refused.png)

The session calibration: the tab as it opens, and a result that failed:

![Session calibration](ui-redesign/present/120-session-calibration.png)

![Session calibration, failed](ui-redesign/present/128-session-calibration-failed.png)

The main window after the end of a session:

![After the end of a session](ui-redesign/present/92-main-session-ended.png)

## 4. The present flows

Each flow is written as a new user does it. "Windows" is the number of windows and dialogs that the user must use.

### 4.1 First start and connection

| Step | Window | Action | Clicks |
| --- | --- | --- | --- |
| 1 | Connection page | Select the serial port in the list. The first entry is "(select the serial port)". | 2 |
| 2 | Connection page | The cameras are "automatic (the sequence of the devices)". The camera mode is "Stream". Push "Connect". | 1 |
| 3 | Start a session | The window opens by itself. All 22 controls have a value or can stay empty. Push "Start the session". | 1 |
| 4 | Main window | The app tells: "The session started. Folder: ... Push R to arm the strobe." | 0 |

Total: 4 clicks, 3 windows. Each later start: 2 clicks, 3 windows.

The flow is short, but its end is not a session that is ready for a shot. After step 4 there is no tee zone in use, the tee watcher is off, and the session has no session calibration. The only next step that the app tells is "Push R".

### 4.2 Camera settings and the rotation of the cameras

The camera settings are in four places: the connection page (which device is A and B, the camera mode), the tab "Cameras" of the settings window (rotation, exposure, gain and up to 13 more controls), the setup preview (the live image and a focus value) and the calibration window (the focus step). The tab with the controls shows no image. The window with the image has no controls.

To change the rotation of the two cameras during a session:

| Step | Window | Action | Clicks |
| --- | --- | --- | --- |
| 1 | Main window | Menu "Tools", "Settings...", tab "Cameras" | 3 |
| 2 | Settings | Select "180 degrees" in "Rotation" of camera A and of camera B. The app tells: "Rotation 180 degrees stored. It applies when the cameras open at the start of the next session." | 4 |
| 3 | Main window | Menu "Session", "End the session", "Yes" | 3 |
| 4 | Main window | Menu "Session", "Start a session...", "Start the session" | 3 |
| 5 | Setup preview | Set the tee zones again (flow 4.6): the app does not use a zone that was saved with the other rotation. | 5 or more |

Total: 13 clicks and the tee zones again, 3 windows and 1 question.

### 4.3 The focus step

The focus step is in the calibration window. Its picture gets its light only from the watch flashes of the tee watcher.

| Step | Window | Action | Clicks and values |
| --- | --- | --- | --- |
| 1 | Setup preview | Open it (menu "Tools"). Draw a tee zone for a camera, on a black picture when the 850 nm filters are installed. "Save tee zones". "Close". | 2 + 2 drags + 2 |
| 2 | Settings | Only when the tee watcher was switched off in this session: tab "Session", "Tee watcher on", "Watch flashes", "Apply", "Close". | 0 to 7 |
| 3 | Calibration | Menu "Tools", "Calibration...", tab "Camera calibration". Select the board file. Type the measured square and the measured marker. | 3, a file dialog, 2 values |
| 4 | Calibration | Set "Set the focus of the lenses first (optional)...". Push "Start". | 2 |
| 5 | Main window | Go to the main window. Push R. The arm time of 300 s starts. | 1 key |
| 6 | Calibration | Turn the lens. Read the number. Push "The focus is set: take the pictures". | 1 |

Total: approximately 20 clicks, 2 to 8 typed values, 4 windows and a file dialog.

### 4.4 The camera calibration with the board

| Step | Window | Action |
| --- | --- | --- |
| 1 | - | The steps 1 to 3 of flow 4.3 (a tee zone, the tee watcher, the board values). |
| 2 | Calibration | Select "Optics: Final" and set "IR filters installed" and "Focus locked". Select "Time for each pose (s)" (default 5.0). |
| 3 | Main window | Push R. |
| 4 | Calibration | Push "Start". The window changes to the tab "Pictures of the board". |
| 5 | At the unit | "GO TO THE UNIT" (10 s). Then for each pose: "HOLD STILL" (1.5 s), the flash, "MOVE" (3.5 s at the most with the default). The app continues until it has 20 pairs or 40 pictures. |
| 6 | Main window | When the arm time ends, the cycle is "PAUSED". Go to the main window, push R, go back, push "Continue with these pictures". With 5 s for a pose, an arm time of 300 s is sufficient for approximately 55 poses. With 10 s it is sufficient for approximately 28. |
| 7 | Calibration | The result: "Camera calibration ... OK" or "The camera calibration is REFUSED and not used: ...". Push Esc. Push "End". |

Total: approximately 20 clicks before the first picture, 3 windows, and 3 changes of the window for each pause.

### 4.5 The session calibration with the ball fixture

| Step | Where | Action |
| --- | --- | --- |
| 1 | At the mat | Remove the tee. Put the fixture on the mat, with ball B1 at the tee position, 0.50 m to 0.70 m from the unit. |
| 2 | Calibration | Menu "Tools", "Calibration...". The first tab is "Session calibration". The first time: "Select fixture file..." (a file dialog). Select the "Level reference". |
| 3 | Main window | Push R. |
| 4 | Calibration | Push "Run session calibration" (8 frames, approximately 2 s). Read the status lines. |
| 5 | Main window, then the mat | Push Esc. Remove the fixture. Put the tee back. |
| 6 | Main window | Push R again. The app sees that the fixture is gone and ends the calibration state. If not: "Leave calibration state" and a question. |

Total: 8 to 10 clicks, 2 times R, 2 windows and a file dialog, and 2 to 3 walks between the mat and the computer. The instruction is one text of approximately 250 words in the window, thus the user cannot read it at the mat.

### 4.6 The tee zones and the tee watcher

By the code, the path is this:

| Step | Window | Action | Clicks |
| --- | --- | --- | --- |
| 1 | Main window | Menu "Tools", "Setup preview...". The app sends `stop`. | 2 |
| 2 | Setup preview | Draw a zone on the image of camera A and of camera B. | 2 drags |
| 3 | Setup preview | Put a ball on the tee (for the ball size). Push "Save tee zones". The app tells: "Saved. The tee watcher is on." | 1 |
| 4 | Setup preview | "Close" | 1 |
| 5 | Main window | Push R. | 1 key |

Total: 7 actions, 2 windows.

The path of the owner at the bench was longer: after step 4, the settings window, the tab "Session", "Tee watcher on", "Watch flashes", "Apply", "Close", and then R. Total: 14 actions, 3 windows. By the code, "Save tee zones" switches the tee watcher on with its watch flashes, and the settings window is necessary only when the user switched the tee watcher off in the same session. But three texts of the app tell the user to switch it on (gap T3 in section 5). The app did not guide the user, and the texts guided the user to steps that were not necessary.

### 4.7 Arm and ready

| Step | Window | Action |
| --- | --- | --- |
| 1 | Main window | Push R (or the button "R  Ready"). The arm state shows "ARMED 300 s" in red. |
| 2 | At the mat | Put a ball on the tee. Read the tee indicator: "NO BALL", "KEEP STILL", "BALL PLACED" or "TEE READY". |

Total: 1 key. The player must read two indicators to know if a hit is recorded: the arm state (20 point, red when armed) and the tee indicator (14 point). When the tee watcher is off, the tee indicator shows "TEE NOT WATCHED" in grey, and R arms the strobe without a remark.

### 4.8 A shot and its result

The player does nothing. The window shows, in this sequence: "Shot #0042: receiving the data" (13 point, the old result stays), then the verdict of the capture checks (PASS or FAIL, 40 point), then "Shot data: analysis..." and then the five values (22 point).

![The present main window after a shot](ui-redesign/present/22-main-pass.png)

### 4.9 A missed shot

The app does not find a missed shot itself. The player sees that the window did not change, goes to the computer and pushes M. The app makes a record with the radar data and shows "MISSED". Total: 1 key and 1 walk. The app does not tell why the shot was missed.

### 4.10 A lost controller link

The controller indicator shows "Controller DISCONNECTED" (red, 14 point). The arm state adds "(link lost)". A message tells: "The controller is disconnected. The app tries to connect again each 2 s. If the strobe was armed, it stays armed until the end of its arm time." The user waits, or pushes "Connect". When the link is back, the user pushes R again. Total: 0 to 2 actions.

### 4.11 The end of a session and the start of the next one

| Step | Action | Clicks |
| --- | --- | --- |
| 1 | Menu "Session", "End the session", "Yes" | 3 |
| 2 | Wait. The app shows "The session ended. Counts: {...}". The main window stays, with the old records and no session. | 0 |
| 3 | Menu "Session", "Start a session...", "Start the session" | 3 |
| 4 | The tee zones again (flow 4.6, 5 actions with stored zones), and the session calibration again (flow 4.5). | 5 or more |

Total: 6 clicks, 1 question and 1 dialog, then the steps of the setup again.

## 5. The gaps

Severity: **high** = the user cannot complete the task, loses data or shots, or a safety statement is hidden. **Medium** = the user completes the task with a detour or with help. **Low** = the user is slowed.

"Owner" in the first column marks an observation of the owner from the bench session of 29 December 2026.

### 5.1 The observations of the owner and their causes

| ID | Where | What the user sees | Why it is a problem | Severity | Cause in the code |
| --- | --- | --- | --- | --- | --- |
| O1 Owner | Settings, tab "Cameras" | "Stored for this computer. It applies at the start of the next session." | A correction of an image that is upside down needs 13 clicks, the end of the session, and the tee zones again. | High | The rotation is read one time, when the session makes the cameras: `ui/app.py:193-207` calls `load_rotations`, and `real_cameras` (`ui/app.py:126-140`) puts the value in the frozen `OpenCvConfig`. No command changes it (`core/commands.py` has `SetCameraControls` only). The layer turns each frame in software (`cameras/opencv_layer.py:751-756`), thus the camera does not need to close. |
| O2 Owner | All windows | "The UI is ultra confusing at all points." The settings panels are not clear. | Refer to the gaps of 5.2 to 5.6. | High | The windows were made one after the other, each for one function of the development. No window has the task of the user as its subject. |
| O3 Owner | Calibration window, tab "Camera calibration" | The fields "Board", "Measured square (mm)" and "Measured marker (mm)" are empty at each open. | The user types them again. An empty size means "as the board": the app then uses the nominal size, with no warning, and the scale of the calibration can be wrong. | High | The fields are made with fixed start values (`ui/calibration_window.py:430-452`). No code stores them. The window is deleted when it closes (`ui/calibration_window.py:340-352`). |
| O4 Owner | Setup preview, settings, tab "Session" | The tee zones show as a broken circle with "These are the tee zones of an earlier session. Check them, then push Save." "Tee watcher on" is not set. | The tee watcher is off in each new session, and nothing tells it at the start. | High | The tee settings are stored (`ui/tee_settings.py:187-191`) and loaded (`ui/main_window.py:206-209`), but the app does not send them: the comment tells "The app does not send them (the tee watcher starts off in each session)". Each session starts with `_tee_watch = None` (`ui/bridge.py:350`). This was a decision of an earlier review: the user must examine old zones, because the unit can be in a different position. |
| O5 Owner | Calibration, tab "Pictures of the board" | A large word ("HOLD STILL", "MOVE"), a still picture of the last pose, and lines of 11 point text: "- camera A: show the board in the top left, ... of the image". | The user at the unit cannot read where the board must go. There is no live view. | High | The specification has text only ([camera calibration](calibration.md), section 4.3). The state of the coverage (`CameraState` in `calibration/guidance.py:174-254`) is not in the event. Lit pictures with the found board come as events only in the focus step (`FocusEvent`), not during the cycle. |
| O6 Owner | The same | A picture each 5 s. | The time to read the result, move the board, tilt it and hold it still is 3.5 s at the most. A picture is taken if the user is ready or not. | High | The cycle runs on time only: `HOLD_S = 1.5`, `MOVE_MIN_S = 1.5` (`core/board_capture.py:78-86`). The pose time (4 s to 30 s, default 5.0) is a field of the other tab, and the user cannot change it during the cycle. |
| O7 Owner | The same, after the calculation | "The camera calibration is REFUSED and not used: " and then all reasons in one paragraph (12 reasons, approximately 250 words). The window became 1859 pixels high. | The user cannot find the cause and the next action. The buttons are off the screen. | High | `"; ".join(r.text for r in result.refusals())` (`core/board_capture.py:490-499`). The same text shows in three labels with word wrap and in the main window. The reasons with their codes are in `BoardCaptureEvent.result`, thus the user interface can show a list without a change of the core. |
| O8 Owner | Calibration, focus step; setup preview | A black picture. After 2 s: "No light from the watch flashes. The strobe must be armed (Ready key), with the tee watch and its watch flashes on." | The text does not tell which condition is missing, and it does not name the tee zone. The setup preview tells nothing about light, and it shows a focus value on a black picture. | High | The focus step sends nothing to the controller (`core/board_capture.py:522-552`). Its light is the watch flashes, which need a session, the stream mode, the tee watcher on, the watch flashes on, a tee zone in one camera, and an arm (`core/tee.py:483-505`). The setup preview sends `stop` and blocks the arm (`core/arm.py:483-484`). |
| O9 Owner | Setup preview, settings, main window | Refer to flow 4.6. | The function is in three windows. No window tells the next step. | High | The zones are in the setup preview, the switch is in the settings window, and the arm is in the main window. The texts of gap T3 tell the user to do steps that the app did already. |
| O10 Owner | Calibration, "Pictures of the board" | One beep for "hold still", two for "move", three for the end. | The computer of the bench has no speaker. The result of a pose ("GOOD", "NOT USED") has no sound and is 24 point text. | Medium | `QApplication.beep` (`ui/board_capture.py:381-385`). This is the only sound of the app. Each beep has a 72 point word as its visual signal, but the result of the pose is small. No other event has a sound: ready, shot received, no result, lost link. |
| O11 Owner | Main window, after a shot | A green "PASS" (40 point) and "Shot data: failed" (13 point), or no change of the window at all. | The player cannot see why a shot has no result. | High | The verdict is the result of the capture checks (`ui/last_shot.py`). The reason of the analysis is in the shot data row (`ui/shot_data_row.py:499-525`, 11 point). A hit while the app was not ready makes no record and no event. |
| O12 Owner | Main window, before a shot | "ARMED 287 s" in red, and a tee text of 14 point. | The player does not see "not ready" before the hit, and the shot is then missed. | High | There is no single hit state. "BALL PLACED" is grey, and the text "a trigger does not start a shot" is only in a tooltip (`ui/tee_status.py:67`, `:95-98`). |

### 5.2 Start, connection and session

| ID | Where | What the user sees | Why it is a problem | Severity | Cause |
| --- | --- | --- | --- | --- | --- |
| S1 | Connection page | The page shows only at the start of the app. | A wrong port, or cameras that are exchanged, are seen only in the main window. The only way back is the end of the app. | High | The session factory gets the options one time (`ui/app.py`). The menu "Connection" only connects the same device again (`ui/main_window.py:367-383`). |
| S2 | Connection page | "(select the serial port)" and a list of port names | A new user does not know which port is the controller. | Medium | The page opens no port. |
| S3 | Connection page | The live images show without the stored rotation, and only when the user sets "Show the live images (opens the cameras)". | The user must know that this switch is the only way to tell camera A from camera B. | Medium | `ui/connection_page.py:140-150`, `:458` |
| S4 | Start a session | 22 controls in two columns. None is marked as optional. 11 are for a second launch monitor. | The window reads as a form that the user must complete. | High | One dialog for the capture mode, the development and the play. |
| S5 | Start a session | The mode is always "Capture mode". | A player who uses OpenGolfSim must change it in each session. If not, "Connect" in the OpenGolfSim tab does nothing. | High | `new_session_mode = "capture"` (`ui/main_window.py:222`) |
| S6 | Main window, after the start | "Push R to arm the strobe." | The text does not tell that the tee zones and the calibration are missing. | High | A fixed text. No check of the readiness. |
| S7 | Main window, after "Cancel" of the dialog | An empty main window. | The start of a session is only a menu item. | Medium | - |
| S8 | A start that failed | "The session did not start: " and the name of a Python exception | No next action. | Medium | `ui/bridge.py:360` |
| S9 | Main window, after the end of a session | "The session ended. Counts: {...}" (a Python dictionary). The old records stay. | Nothing offers the next session. | High | `on_app_ended` (`ui/main_window.py:1126-1130`) only shows messages. |
| S10 | New session | The arm time is 300 s again. The notes are empty. | Values that the user gave are lost. | Medium | The arm time is only in `session.json`. |

### 5.3 Settings

| ID | Where | What the user sees | Why it is a problem | Severity | Cause |
| --- | --- | --- | --- | --- | --- |
| P1 | Settings | The window opens at the tab "Controller": 40 names of the firmware (`flash_delay_us`, `radar_dir_ratio`, ...), with no unit and no help. | A player sees variables of the firmware first. | High | The rows are made from the answer of the controller (`ui/settings_window.py:474-505`). The units and the help texts exist only in `sim/settings.py`. |
| P2 | Settings | The tab "Session" has two "Apply" buttons. The tab "Cameras" has one for each camera, and the rotation applies at once for the next session. The tab "OpenGolfSim" applies at once. | The user cannot learn one rule. | High | Each tab was built apart. |
| P3 | Settings | "Close" | The values that were not sent are lost, with no question. | High | `closeEvent` (`ui/settings_window.py:1547-1552`) does not examine them. |
| P4 | Settings | A changed value is bold. | The mark is not easy to see and not explained. | Medium | `_mark` (`ui/settings_window.py:396`) |
| P5 | Settings, tab "Controller" | The rows `watch_hz`, `watch_flash_div`, `watch_flash_width_us`, `ball_gate` and `ball_hold_s` can be changed. | The app writes these five values itself at each arm (`core/tee_fw.py:85-111`). The change of the user is lost, and the tab does not tell it. | High | - |
| P6 | Settings | "Arm time" is in the tab "Session" (300 s) and in the tab "Strobe" (30 s). | The same name for two functions. | Medium | - |
| P7 | Settings, tab "Cameras" | "exposure -9" | The value is the logarithm of the time. A user cannot read it as a time. | Medium | The raw value of the driver. |
| P8 | Unit profile | The controller loses its settings at a restart. The only way to keep them is the window "Unit profile...". | The name does not tell this function. The window opens by itself, with the names of the firmware. | High | `ui/profiles.py` |
| P9 | OpenGolfSim | The output needs the mode (start dialog or menu "Session") and "Connect" (settings), and "Connect" again after each start of the app. | Two settings in two places. | High | `ui/opengolfsim_panel.py:284-313` |
| P10 | All windows | No window keeps its size, its position or its tab. | - | Low | No `saveGeometry` in `ui/`. |

### 5.4 Tee zones, focus and light

| ID | Where | What the user sees | Why it is a problem | Severity | Cause |
| --- | --- | --- | --- | --- | --- |
| T1 | Setup preview | A black picture with the 850 nm filters. | The user draws the zones on nothing. | High | The preview blocks the arm, and the strobe flashes only while it is armed. A light without an arm needs a change of the core and a safety decision. |
| T2 | Setup preview | "Close" with zones that are not saved | The zones are lost, with no question. | High | `ui/preview_window.py:1081-1105` |
| T3 | Settings, calibration, main window | "Check them in the setup preview and push Save tee zones. Then turn the tee watcher on." (`ui/settings_window.py:911-914`); "Switch the tee watch on with its watch flashes, and arm the strobe" (`ui/calibration_window.py:142-143`); "TEE NOT WATCHED" until R, also when the tee watcher is on. | The texts tell the user to switch on what is on already. | High | The texts were written before "Save tee zones" switched the tee watcher on. |
| T4 | New session after a change of the rotation | "The tee zone of camera A was saved with the rotation 0 degrees, but the camera now turns its frames by 180 degrees. The zone is not used." | The app has the image size and the two rotations. It can turn the zone itself. | Medium | `cameras/rotation.py:61-67` |
| T5 | Two focus tools | The setup preview has a focus value. The calibration window has the focus step. | It is not clear which one to use. | Medium | - |
| T6 | Words | "tee watcher", "tee watch", "watch flashes", "watch frames", "ball gate", "tee zone", "still time" | Names of the design in the texts for the user. | Medium | - |

### 5.5 Calibration

| ID | Where | What the user sees | Why it is a problem | Severity | Cause |
| --- | --- | --- | --- | --- | --- |
| K1 | Calibration | The first tab is "Session calibration". It is the last step. | A new user starts with the wrong step and gets "No camera calibration exists. Do camera calibration first." | Medium | `ui/calibration_window.py:301-307` |
| K2 | Calibration, session tab | "Session calibration #3 failed (distance_out_of_range)." | A code, with no action. The specification of the fixture (section 14.4) tells: "The app shows the reason and what to do". | High | The window shows `", ".join(reasons)`. No table of texts for the codes exists. |
| K3 | Main window, after a session calibration | The badge "Calibrating (gate locked)" and "ARMED" | The ball gate stays closed until the app saw that the fixture is gone. The player hits, and no shot is recorded. | High | `core/calibration.py:743-796`. The state shows only in a small badge. |
| K4 | Calibration, camera tab | "Optics: Final", "IR filters installed" and "Focus locked" | Three controls for one fact. | Medium | `ui/calibration_window.py:812-817` |
| K5 | Calibration, during the cycle | The arm time ends: "PAUSED". | The user goes to the main window for R, at each pause. The other windows do not extend the arm. | Medium | Only the main window sends `Ready` and `UserActivity`. |
| K6 | Calibration, after "End" | The good pictures of a refused run cannot be used again. | The user starts from zero. In the bench session, two runs were refused, and the two runs together gave a stable result (#541). | Medium | `_capture = None` after the end. No command opens a picture folder again. Needs the core. |
| K7 | Calibration, result | A warning or a refusal with the code `baseline` for a correct unit | The design value is 250 mm. The unit of the owner has approximately 245 mm. | Medium | `calibration/solve.py:859-869`. Needs the core. It is a subject of #541. |
| K8 | Main window | "No sess cal" (grey badge). The value HLA shows "-". | The window does not tell that a step is missing. The warning bar shows only while the OpenGolfSim output is on. | Medium | `ui/calibration_warning.py:107-108` (issue #411) |

### 5.6 Main window during the shots

| ID | Where | What the user sees | Why it is a problem | Severity | Cause |
| --- | --- | --- | --- | --- | --- |
| M1 | Main window | The states of 5.1, O12. "ARMED" is red, and the same red is "FAIL". | Red is the state that the player wants. | High | One colour rule, made for the safety only. |
| M2 | Main window, during a shot | The old verdict and the old values stay during the transfer. | The player reads the wrong shot. | High | `on_shot_started` (`ui/main_window.py:1324-1326`) changes only a 13 point line. |
| M3 | Shot data row | Numbers of 22 point (5.8 mm on a 24 inch screen). Marks of 10 point. | Text needs approximately 10 mm to be read at 3 m. Only the verdict (40 point) has this size. | High | All 11 rows of the window must fit 1366 x 768. |
| M4 | Shot data row | The spin axis does not show. | The analysis gives it for a ball with marks. | Low | `MAIN_WINDOW_KEYS` (`dataset/shotdata.py:65`) |
| M5 | Shot data row | "estimated" with no reason. The uncertainty does not show. | The player does not know why a value is not certain. | Medium | The flags are in `analysis.json`, not in the event. |
| M6 | Main window | A missed shot is told only by key M. The app does not tell why. | The controller counts the triggers that the closed gate blocked (`gated` in the `watch` records, [controller link](controller-link.md)). The core does not use this count. | High | No event. Needs a small change of the core. |
| M7 | Main window, lost link while armed | "ARMED 120 s (link lost)". The text "The app cannot stop the strobe. The strobe stays armed until the end of the arm time." is only in a tooltip. | A safety statement is hidden. | High | `ui/status.py:135-137` |
| M8 | Fault window | "STROBE FAULT. DO NOT ARM THE STROBE." with the text "Watch flash not seen. Push R to arm again." | A slow tee watcher looks like a dangerous fault of the hardware, and the two instructions do not agree. | High | The health check of the tee watcher uses the event of the controller faults (`core/arm.py:738-751`). The event has no field for the source. |
| M9 | Session row | "Cannot arm: ..." in 13 point, cut with "...", with no button. | The user does not find the reason. | Medium | A label that is cut (`ui/status.py`) |
| M10 | Message area | One line. The next message replaces it. | A warning disappears. | Medium | `ui/messages.py` |
| M11 | Session row | "ball images in a row 0 / 100", "first-trigger complete 0 of 0", "auto 41 min" | Counts of the development are always in view. | Medium | Made for stage 3 of the critical path. |
| M12 | Keys | Ctrl+T (manual trigger) and D (reference panel) have no button. No window lists the keys. A key does nothing when another window has the focus. | Functions that are not visible. | Low | `ui/keys.py` |
| M13 | Main window | The connect buttons show at all times, also when the device is connected. | No clear next action. | Low | - |

### 5.7 The values that the user gives, and where they stay

| Value | Kept for the next session | Cause when not |
| --- | --- | --- |
| Connection (port, cameras, mode) | Yes | - |
| Names, club list, reference device | Yes | - |
| Rotation of the cameras | Yes | - |
| Tee zones, ball size | Stored, but not sent (O4) | A decision of an earlier review |
| Tee watcher on | No: off (O4) | The same |
| Arm time | No: 300 s | Only in `session.json` |
| Mode | No: capture mode | `ui/main_window.py:222` |
| Exposure and gain of the cameras | Not sent again by the app | `CameraSetup.controls` is empty (`ui/app.py:126-140`) |
| Board file, measured square, measured marker, optics | No, also not until the next open of the window (O3) | Nothing stores them |
| Settings of the controller | Only until the controller starts again | The firmware starts with its defaults. The unit profile is the store. |
| Fixture definition, active camera calibration | Yes | - |
| OpenGolfSim host, port and options | Yes | - |
| OpenGolfSim connected | No, after a start of the app | A decision of issue #61 |
| Window sizes and tabs | No | - |

### 5.8 Gaps that the run of the app showed

These gaps were found while the screenshots were made. The number in the first column is the screenshot in [`ui-redesign/present`](ui-redesign/present/README.md).

| ID | Screenshot | What the user sees | Why it is a problem | Severity |
| --- | --- | --- | --- | --- |
| R1 | 103 to 109 | The calibration window shows no arm state and no arm time. It can cover the main window. | The user at the unit does not see when the arm time ends. | High |
| R2 | 120, 122 | The tab "Session calibration" does not show step 5 of its text (the safety step) when it opens. Later its first line is cut, and there is no scroll bar. | A safety instruction is not in view. | High |
| R3 | 100, 101 | "Start" of the camera calibration is below the visible part of the tab. The content is 1447 pixels high, and the tab scrolls in two directions. | The user does not find the start. | High |
| R4 | 50 to 62, 80 | The settings window (1378 pixels), the setup preview (1522 pixels) and the shot browser (1539 pixels) are wider than a screen of 1366 pixels. The calibration window grows to 1300 x 950 pixels. | The windows do not fit the small screen that the main window was made for. | Medium |
| R5 | 102 | The user must select the board file. | The repository has the file of the default board (`hardware/calibration-target/board.json`). The app can offer it. | Medium |
| R6 | 33 | With camera B disconnected, R arms the strobe. | That shot can only fail. Nothing tells it before the hit. | High |
| R7 | 41 | After a power fault is closed, the controller mark is green and the arm state is "NOT ARMED". | "Restart the controller before you arm again" is only in the message line. | High |
| R8 | 108 | A green "board found" shows together with "NOT USED". | Two statements that do not agree. | Medium |
| R9 | 112 | A green "DONE" shows with the status WARNING and a coverage of 70 %. | The user reads a full success. | Medium |
| R10 | 128 | After a second run that failed, the status line still tells "ok" from the first run. | The user reads an old result. | High |
| R11 | 29 | A ball is on the tee, and the tee indicator shows "NO TEE IMAGE" until the strobe is armed. | The words tell a fault of the camera. The cause is that the watch starts at the arm. | Medium |
| R12 | 22, 23 | The radar plot takes the most space of the window. The pictures use approximately 40 % of their panels. At 1366 x 768 the plots are flat. | The space does not follow what the player needs. | Medium |
| R13 | 25 | Key N writes the note of the last record while the window shows an older record. | The note goes to a record that the user does not see. | Medium |
| R14 | - | `flopshot --sim` uses the trigger mode of the cameras. The session calibration and the pictures of the board need the stream mode. | A user cannot try the calibration flows with the simulated controller. | Low |
| R15 | all | The Stop button is red at all times, with the same red as "ARMED" and "FAIL". The Ready button is the smallest button and grey. | The most used action is the least visible. Stop must stay easy to see. | Medium |

## 6. Three directions

The three directions have these parts in common. They are the answer to the gaps of section 5, and they do not depend on the direction.

- **One hit state**, large, always in the same place, with one next action (section 8.1).
- **One safety block**, always in the same place on each screen: the arm state with its present texts and its time, the button "R  Ready" and the button "Esc  Stop" (section 8.2).
- **Large shot data** with a mark below each number, and a history of the last shots (section 8.3).
- The camera pictures, the tee status, the radar and the capture checks of the present main window stay.
- Each value that the user gives is kept (section 5.7).

The mockups are HTML files in [`ui-redesign/mockups`](ui-redesign/mockups/index.html). Each one has a picture at 1920 x 1080 and at 1366 x 768 in `ui-redesign/mockups/png`. The camera pictures in the mockups are drawings. Some values in the mockups are examples (the uncertainties, the older rows of the history, the errors of the pictures of the board).

### 6.1 Direction A: one guided window with steps

**Idea.** The app is a sequence. A rail at the left side shows the steps: Connect, Cameras, Focus, Camera calibration, Tee, Session calibration, Play. The user goes down the rail. "Play" is the last step, and the app opens there when the steps before it are done.

| Screen | Mockup |
| --- | --- |
| Play, before a shot | [a1-play-ready](ui-redesign/mockups/a1-play-ready.html) |
| Play, after a shot | ![Direction A, play after a shot](ui-redesign/mockups/png/a2-play-result-1920.png) |
| Play, missed shot | [a3-play-missed](ui-redesign/mockups/a3-play-missed.html) |
| Step "Cameras" | ![Direction A, cameras](ui-redesign/mockups/png/a4-setup-cameras-1920.png) |
| Step "Camera calibration" | [a5-camera-calibration](ui-redesign/mockups/a5-camera-calibration.html) |
| Step "Session calibration" | [a6-session-calibration](ui-redesign/mockups/a6-session-calibration.html) |

**Cost.** 13 parts of the user interface. The start of a session, the connection and each setup function become steps of one sequence, thus the session dialog and the connection page must be made again before the first part can be used. The rail takes 230 pixels of the width from the play screen at all times.

**Risks.**
- The largest number is 85 pixels high at 1920 x 1080: six tiles in one row do not leave more width. This is below the size for 3 m.
- A sequence is good for the first session, and slow for each later session, where only one or two steps are necessary.
- A step that the user does again during the play (the session calibration after a movement of the unit) takes the user out of the play screen and back through "Next".
- The first part of the build is large, and the app has two start paths until it is complete.

### 6.2 Direction B: a play screen with a setup assistant (recommended)

**Idea.** One window with four pages: Play, Setup, Shots, Settings. The play screen is the home page. The page "Setup" is a list of the steps of a session, in their sequence. Each line shows its state (done, to do, optional, problem), its present value in one line, and one button. The button opens the step as a page of the same window. The tab "Setup" shows how many steps remain, thus the user sees from the play screen that a step is missing. The hit state tells the first missing step and has the button for it.

**The play screen before a shot.** The state is READY. The tiles are empty.

![Direction B, ready](ui-redesign/mockups/png/b1-main-ready-1920.png)

**The play screen after a shot.** The hit state gives the result. Each tile has its mark. The history has a row for each shot, also for a shot without a result and for a missed shot.

![Direction B, result](ui-redesign/mockups/png/b2-main-result-1920.png)

The same screen at 1366 x 768. The history has 4 rows, and the largest numbers are 71 pixels high.

![Direction B, result, 1366 x 768](ui-redesign/mockups/png/b2-main-result-1366.png)

**A missed shot.** The app tells that it heard a hit while it was not ready, and why. The values of the shot before are dim and have the title "Last shot #0042". This screen needs the count of the blocked triggers from the core (section 9, C5). Without it, the state shows NOT READY before the hit, and the key M makes the record, as today.

![Direction B, missed shot](ui-redesign/mockups/png/b3-main-missed-1920.png)

**A shot with no result.** The hit state tells the reason and the next action. The capture checks show the failed check.

![Direction B, no result](ui-redesign/mockups/png/b4-main-no-result-1920.png)

**A lost controller link.** The safety block tells that the app cannot stop the strobe. The last shot stays in view.

![Direction B, link lost](ui-redesign/mockups/png/b5-main-link-lost-1920.png)

**Setup.** The list of the steps. At the right, the user sees what the cameras see.

![Direction B, setup](ui-redesign/mockups/png/b6-setup-1920.png)

**Settings.** One page with sections. Each setting has a name in plain words, its unit, its default and one line of help. The name of the firmware is at the right in small letters. There is one rule for all sections: a bar at the bottom lists the changes that are not applied, with "Apply" and "Discard".

![Direction B, settings](ui-redesign/mockups/png/b7-settings-1920.png)

**Focus.** The page lists the conditions of the light, each with its state. The second picture shows the page when the strobe is not armed: the page tells why the picture is black.

![Direction B, focus](ui-redesign/mockups/png/b8-focus-1920.png)

![Direction B, focus without light](ui-redesign/mockups/png/b8b-focus-no-light-1920.png)

**Camera calibration with the live view and the target box.** This is the proposal of the owner. Each camera shows the live picture with the found board (green) and the box for the next pose (cyan, broken line). A grid shows the areas of the image that have a good picture. The arm state and its time are on the page. This page needs data from the core (section 9, C4).

![Direction B, camera calibration](ui-redesign/mockups/png/b9-camera-calibration-1920.png)

The same page at 1366 x 768:

![Direction B, camera calibration, 1366 x 768](ui-redesign/mockups/png/b9-camera-calibration-1366.png)

**A camera calibration that is not accepted.** A short list. Each line has the cause, the measured value, the limit and the action. The first button continues with the poses that are missing.

![Direction B, camera calibration not accepted](ui-redesign/mockups/png/b10-camera-calibration-refused-1920.png)

**Session calibration.** Four steps. The app sets the mark of a step itself when it sees that the step is done. The result is in plain words, with the action.

![Direction B, session calibration](ui-redesign/mockups/png/b11-session-calibration-1920.png)

**Cost.** 11 parts of the user interface (section 10). Each part replaces one window or one row of the present app, and the present windows stay in use until their part is built: the buttons of the page "Setup" open the present windows first.

**Risks.**
- The pages "Focus" and "Camera calibration" depend on the core for the light and for the live view (C3 and C4). Without these, the pages are better than today (kept values, a list of the conditions, a short list of the reasons, larger texts), but the black picture without a tee zone and the clock of the cycle stay.
- The page "Setup" can become a second settings window, if each new function gets a line. The rule: a line is a step that a session needs. All other values are in "Settings".
- One window has less space than two screens with two windows. The camera pictures are smaller on the play screen than today (680 x 420 pixels for the two, today 1250 x 160). The user can make a picture large with "Fit" and the zoom.

### 6.3 Direction C: a dashboard with panels

**Idea.** All is on one screen, in panels that the user can move, hide and make large. There are no pages. The setup functions open as a drawer at the right side, over the dashboard, thus the pictures stay in view.

| Screen | Mockup |
| --- | --- |
| Dashboard, before a shot | [c1-dashboard-ready](ui-redesign/mockups/c1-dashboard-ready.html) |
| Dashboard, after a shot | ![Direction C, result](ui-redesign/mockups/png/c2-dashboard-result-1920.png) |
| Dashboard, problem of the tee watcher | [c3-dashboard-fault](ui-redesign/mockups/c3-dashboard-fault.html) |
| Settings in the drawer | ![Direction C, settings](ui-redesign/mockups/png/c4-settings-drawer-1920.png) |
| Camera calibration | [c5-camera-calibration](ui-redesign/mockups/c5-camera-calibration.html) |
| Session calibration | [c6-session-calibration](ui-redesign/mockups/c6-session-calibration.html) |

**Cost.** 14 parts. The panels need a frame for the arrangement (move, hide, large), a store for the arrangement, and a rule for each panel at each size. The tests must examine the arrangements.

**Risks.**
- The largest number is 82 pixels high. Eight panels share the screen at all times, thus each one is small. At 1366 x 768 the dashboard is dense.
- An arrangement that the user changed can hide a panel that the user needs (the readiness, the tee). The hit state then is the only guide.
- A drawer of 480 pixels is too narrow for the live view of the camera calibration. That step needs a full overlay, which is a page with a different name.
- It gives the least guidance of the three directions. The observation of the owner was that the app does not lead the user.

### 6.4 The flows again, with the number of steps

The numbers are actions of the user (clicks, keys, drags), and the windows or pages that the user must use. "Core" marks a number that needs a part of section 9. The numbers of the directions are estimates from the mockups.

| Flow | Today | A: guided steps | B: play screen with setup | C: dashboard |
| --- | --- | --- | --- | --- |
| First start and connection | 4 actions, 3 windows, and the end is not ready | 4 actions, 1 window (step 1, then "Next") | 3 actions, 1 window (port, "Connect", "Start the session"); the hit state then tells the next step | 3 actions, 1 window |
| Change of the rotation | 13 actions, 3 windows, and the tee zones again | 2 actions (Core C2), or 3 with a new session that the app makes itself | 3 actions: "Setup", "Adjust...", "180" (Core C2), or 4 with a new session that the app makes itself | 3 actions (Core C2) |
| Focus | 20 actions, 4 windows, 2 to 8 values | 4 actions, 1 page | 4 actions, 1 page: "Setup", "Open", R, "The focus is set" | 4 actions, drawer |
| Camera calibration, to the first picture | 20 actions, 3 windows | 4 actions, 1 page | 4 actions, 1 page: "Setup", "New calibration...", R, "Start" | 4 actions, overlay |
| Camera calibration, after a pause | 3 changes of the window | R on the same page | R on the same page | R on the same screen |
| Session calibration | 8 to 10 actions, 2 windows, a file dialog | 5 actions, 1 page | 5 actions, 1 page: "Start", R, "Run", Esc, R | 5 actions, drawer |
| Tee zones, first time | 7 actions, 2 windows (14 actions, 3 windows as the owner did it) | 4 actions, 1 page | 5 actions, 1 page: "Setup", "Change...", 2 drags, "Save" | 5 actions, drawer |
| Tee zones, later session | 5 actions, 2 windows | 1 action ("Next") | 0 actions (decision D7), else 1 | 0 or 1 action |
| Arm and ready | 1 key, 2 indicators to read | 1 key, 1 state | 1 key, 1 state | 1 key, 1 state |
| Shot and result | 0 actions, 4 places to read | 0 actions, 1 state and the tiles | 0 actions, 1 state and the tiles | 0 actions |
| Missed shot | 1 walk and 1 key, no reason | The state tells it (Core C5); M is optional | The same | The same |
| Lost link | 0 to 2 actions, the safety text is in a tooltip | 0 actions, the text is in the safety block | The same | The same |
| End and next session | 6 actions, then the setup again | 3 actions, then the rail again | 3 actions: "Session", "New session with the same values", "Yes"; then only the session calibration | 3 actions |

## 7. Recommendation

**Direction B.**

| Criterion | A | B | C |
| --- | --- | --- | --- |
| Keeps what the owner likes on the main screen | Yes, but smaller | Yes | Yes, but smaller |
| Size of the shot data at 1920 x 1080 (largest number) | 85 px | 108 px | 82 px |
| Leads a new user | Best | Good: the hit state and the list of the steps | Weak |
| Fast for the tenth session | Slow | Fast | Fast |
| Parts of the build | 13 | 11 | 14 |
| The app can be used after each part | Not after the first parts | Yes | Yes |
| Risk for the safety functions | Low | Low: one block, one place | Medium: the user can move panels |

The reasons:

1. It is the only direction that gives the shot data the size that the owner asked for, and that keeps the pictures, the tee status and the radar on the same screen.
2. It leads the user without a fixed sequence. A new user follows the list of the page "Setup" from the top to the bottom. A user who knows the app sees "1 to do" and does only that step.
3. It can be built in small parts, and each part can be merged alone. The present windows stay until their page is built.
4. The arm state and Stop are in one block, in one place, on each page. This is simpler than today, where each window has its own way to Stop.

From direction A, the recommendation takes the sequence of the steps (the list of the page "Setup" has the sequence of the rail). From direction C, it takes nothing: the free arrangement costs the most and helps the least.

## 8. The rules of the recommended direction

### 8.1 The hit state

One function of the user interface calculates the hit state from the events that the core sends today. It needs no change of the core. The first row that is true gives the state.

| Sequence | State | Condition (from the events) | Next action |
| --- | --- | --- | --- |
| 1 | FAULT | A fault is open (`FaultRaised`). | The fault text. The fault window stays as it is. |
| 2 | NOT CONNECTED | No session, or the controller link is not ready (`LinkStatus`), or a camera is not connected (`CameraStatus`). | "Start a session", or the cause and what to examine. |
| 3 | SHOT #n | A shot started (`ShotStarted`) and its record or its analysis is not complete. | "Receiving the data..." |
| 4 | RESULT #n | The analysis of the last shot is complete (`AnalysisWritten`), or the record failed. It stays until the tee status changes, or for 8 s. | The main values, or "NO RESULT" with the reason and the action. |
| 5 | NOT CALIBRATED | The strobe is not armed, and there is no camera calibration or no session calibration (`CalibrationStatusEvent`, `LiveCalibrationStatus`). | The button for the missing calibration, and "Hit without it". |
| 6 | NOT READY | The strobe is not armed; or the tee state is not "open gate" (`TeeEvent`): no ball, more than one ball, the ball moves, too dark; or the calibration state is active. | The first missing condition: "Push R.", "Put a ball on the tee.", "Move the ball 12 mm left.", "Keep still.", "Remove the fixture." |
| 7 | ARMED, TEE NOT WATCHED | The strobe is armed and the tee watcher is off or cannot operate. | "A trigger starts a shot. The app does not know if a ball is on the tee." and the button for the tee zones. |
| 7a | NO TEE IMAGE | The strobe is armed, the arm state is confirmed, and the ball gate is open, but the tee status is old ("stale"). | "The ball gate is open: a trigger starts a shot." The colour and the symbol of state 7. |
| 8 | READY | The strobe is armed, the arm state is confirmed, the ball gate is open (`TeeEvent.gate` "open"), the core knows the state of the gate (`TeeEvent.gate_known`), and the tee status is not old. | "Hit the ball." |

The review of the build (pull request 563) added these rows and notes:

- Row 7a. An old status never gives READY, but "Wait" is wrong: no watch frames come while the gate is open (issue #567 is the cause in the core).
- Row 4a, NOT READY with "Hit heard, but no shot recorded: <reason>." and the button "M  Record it as a missed shot" (decision D12, issue #588): the closed ball gate blocked a trigger (`TriggerBlocked`) in the last 15 s. The button shows for 8 s after the time of the event: later, the dump does not have the radar data of the hit, and the second line tells this. It ends at the next READY, at the next shot, and at the next missed-shot transfer. The states 1 to 4 come before it. The words are "Swing or hit heard" when only the radar can give the trigger.
- NOT READY for a problem of the tee watcher (`TeeWatchProblem`, decision D13, issue #588): the text of the core and "Push R to arm again.", until the next arm of the user. The states 1 to 3 come before it, and it comes before the states 4 to 8. It is not a FAULT and it opens no fault window.
- NOT READY when the core does not know the state of the ball gate: "The app does not know the state of the ball gate. Wait."
- NOT READY when a part of the controller did not start (`LinkStatus.failed`) and a hit gives no shot or no good record without it: `sequencer`, `strobe`, `adc`, `camera` or `radar`. The `radar` alone is an owner decision of 29 December 2026: the microphone still starts a shot, but each such shot fails the required check `radar_data`. The text is the text of the core. This condition comes before the states 5, 7 and 8. It is a point for the owner: the first table had no row for it.

Rules:

- Each state has its own word, its own symbol and its own colour. A state is never told by the colour alone.
- The hit state never tells that the strobe is not armed. Only the safety block tells the arm state. In a state of doubt ("MAYBE ARMED ..."), the hit state is NOT READY.
- The words of the tee indicator stay as they are ("TEE READY", "NO BALL", "KEEP STILL", ...). The tee panel shows them with a drawing of the tee zone and of the found ball. While the ball gate is open, the app does not look at the tee: after 2 s the drawing shows the ball of the moment when the gate opened, with lines of dashes and the words "Ball seen when the gate opened." An arrow to the centre shows only when the ball is outside the zone. Mockup `b3` shows an arrow with "KEEP STILL" too: the build does not do this, because the arrow would tell the user to move a ball that must stay still.
- One hit has one row in the history. A missed-shot record replaces the row "no record: ..." of its hit only when the ball gate did not open between the two, and when the key press is not later than 8 s after the event. Design section 10.1 has the full rule.
- The word of the state READY. The mockups show "READY". The safety scan of the source (`tests/test_core_safety.py`) refuses each text of the user interface that starts with the word of the arm command, and its allow list changes only with a decision of the owner. Thus the build shows this state with the present text "TEE READY" and the action "Hit the ball." (decision D19).
- When the user armed without a session calibration ("Hit without it"), the states 6 to 8 apply, and the hit state has the mark "not calibrated: no horizontal launch angle".

### 8.2 The safety block and the safety functions

The safety functions of the present windows stay. The list is from the code of the present windows.

1. The arm state and its time are in view on each page, with the present texts: "NOT ARMED", "ARMED 287 s", "ARMED (bench test) 25 s", "STOP SENT - STILL ARMED 12 s", "MAYBE ARMED until 14:36:05 (not confirmed)", "FAULT - STOP NOT CONFIRMED", and "(link lost)". The block never shows "NOT ARMED" in a state of doubt.
2. Esc is Stop in each page and in each dialog, with each modifier, also from a text field. The Stop button is always enabled. Stop sends no user activity.
3. The ways to arm are the key R, the button "R  Ready" of the safety block, and the bench arm with its warning and its question. No page adds a way to arm.
4. The ways to make a flash are the ones of today: a shot, the manual trigger, the watch flashes, the session calibration, the pictures of the board, and the bench arm. No page adds one.
5. The fault window stays a window of its own. Esc, Space and Enter do not close it. The app does not arm until the user closes it.
6. The app does not arm while the tee zone editor shows the cameras in the present way (`SetPreview`), during a firmware update, with less than 2 GB of free space, or while a fault is open.
7. The ball gate stays closed during the focus step, the pictures of the board and the session calibration. The question of "Leave calibration state" keeps its default "No".
8. The safety texts of the calibration pages keep their words ([safety](../../docs/safety.md), section 2.5).
9. "UNIT MOVED" stays until the next session calibration.
10. New: when the link is lost while the strobe is armed, the text "The app cannot stop the strobe. It stays armed until the end of the arm time." shows in the safety block. Today it is in a tooltip.

One point is for the owner (decision D8): today the key R operates only while the main window has the focus. In one window, the safety block with its button "R  Ready" is on each page, also on the calibration pages. This is the same control and the same command. It removes the walk to the main window at each pause of the calibration (gap K5).

### 8.3 The shot data

| Tile | Source | When it has no value |
| --- | --- | --- |
| BALL SPEED (mph, and m/s in small letters) | `ball_speed_mps` | "not available" and the reason |
| LAUNCH (vertical launch angle, degrees) | `vla_deg` | The same |
| DIRECTION (horizontal launch angle, degrees, L or R) | `hla_deg` | "not available: no session calibration" |
| CLUB SPEED (mph) | `club_speed_mps` | "not available: club not found" |
| SPIN (rpm) | `spin_rate_rpm` | "not available" and the reason |
| SPIN AXIS (degrees) | `spin_axis_deg`. The analysis gives it only for a ball with marks. The present main window does not show it. | "not available: ball has no marks" |
| SMASH FACTOR | Not in the analysis. The user interface can calculate it: ball speed / club speed (decision D5). | Not shown as a number when one of the two speeds is missing or estimated |
| CARRY | Not in the analysis. OpenGolfSim sends a carry back when the output is connected (`OpenGolfSimStatus.last_result`). The tile has the mark "from OpenGolfSim" (decision D5). | "not available: OpenGolfSim is not connected" |
| CLUB PATH, FACE ANGLE | The app does not measure them. | "not measured by this unit" (decision D5: show the tiles, or hide them) |

The mark below each number is a word with a symbol, as today: "measured", "estimated" (the number is orange and italic), "low confidence" (a broken orange border), "not available" with the reason. New: the uncertainty of the value (`uncertainty`, 1 sigma) shows as "± 0.4".

The verdict of the capture checks (PASS, FAIL) goes from the largest text of the window to the box "Capture checks" (decision D4). The hit state tells the result of the shot: the values, or "NO RESULT" with the reason.

The history is a table: the number, the time, the club, the ball speed, the launch, the direction, the spin and the result. A shot with no result and a missed shot have a row with the reason.

### 8.4 Sizes of the texts

| Text | Size at 1920 x 1080 | Size at 1366 x 768 |
| --- | --- | --- |
| Hit state | 64 px | 46 px |
| Main numbers of the shot data | 108 px | 71 px |
| Arm state | 34 px | 24 px |
| Tee state | 30 px | 22 px |
| Next action of the hit state | 26 px | 18 px |
| History, labels, buttons | 19 px | 15 px |

On a 24 inch screen of 1920 x 1080 (0.277 mm for each pixel), a number of 108 px has digits of approximately 21 mm. The rule for the build: a text that the player needs at the mat is 36 px or more at 1920 x 1080.

### 8.5 Signals without sound

The app gives no signal by sound alone. Each event that the player must see has a change of the hit state: its word, its symbol and its colour change together. In the camera calibration, the result of a pose shows as a full-width word ("GOOD", "NOT USED: the board moved") and as a mark in the row of the poses. The beeps stay as an addition.

## 9. The parts that need the core

The task of #542 changes only the user interface. These items need data or a command that the core does not give. Each one gets its own issue. The user interface does not build a way around them.

| ID | Need | For which screen | Size | Decision of the owner |
| --- | --- | --- | --- | --- |
| C1 | The kept values of the unit are applied at the start of a session: the tee zones and the tee watcher, the arm time, the exposure and the gain of the cameras. Today `SessionParams` has no field for them. | Setup, Settings | Small | Yes (D7): it changes an earlier decision about the tee zones. |
| C2 | A command that changes the rotation of a camera during a session, only while the strobe is not armed. The core must drop the old frames, examine the tee zones and the calibration again, and write the change in the session. | Setup, "Camera pictures" | Medium | Yes (D10): a session then has records with two rotations. |
| C3 | Watch light without a tee zone, for the focus step, the tee zone editor and the camera calibration. Today the light needs a tee zone, and the tee zone editor blocks the arm. | Focus, Tee zones, Camera calibration | Medium | Yes (D9): it changes when the strobe flashes. |
| C4 | For the live view of the board: the lit pictures with the found board during the cycle (today only in the focus step); the state of the coverage (`CameraState`) in the event; a target pose for the next picture; and a picture that is taken when the board is in the box and still. | Camera calibration | Large. It can be made in 3 steps. | Yes (D11): it changes the cycle, and pull request 549 changes the same files. |
| C5 | An event when the controller blocked a trigger because the ball gate was closed. The firmware sends the count already (`gated` in the `watch` records). | Play: "Hit heard, but no shot recorded" | Small | Yes (D12): the radar also counts a practice swing. |
| C6 | A field for the source in `FaultRaised`: a fault of the controller, or the health check of the tee watcher. | Play, fault window | Small | Yes (D13): the fault window is a safety function. |
| C7 | A command that continues with the pictures of an earlier run of the camera calibration. | Camera calibration | Medium | No. It is a subject of #541. |

Items that are not in this list, because the user interface can do them with the present events: the short list of the reasons of a refused calibration (the reasons with their codes are in the event), the texts for the codes of the session calibration, the hit state, the kept values of the board (the store of the app that keeps the fields of the session dialog), and the change of the connection without a new start of the app (the session factory is in `ui/app.py`).

## 10. The plan of the build

Each part has its own issue and its own pull request. The app can be used after each part. Each part has tests with the offscreen platform and screenshots that the script `tools/ui_screenshots.py` makes.

| Part | Contents | Replaces | Needs |
| --- | --- | --- | --- |
| 1 | The hit state (a pure function with tests) and the top bar: the hit state, the connection marks and the safety block. | The status row and the "Cannot arm" text | - |
| 2 | The shot data panel with large tiles, the marks, the uncertainty and the spin axis. The history as a table with the reasons. | The verdict bar, the shot data row and the history strip | Part 1 |
| 3 | The play page: the layout with the pictures, the tee panel with its drawing, the capture checks and the radar. (The page frame is in part 4.) | The layout of the main window | Part 2 |
| 4 | The page frame with the tabs Play and Setup. The tabs Shots and Settings come with their pages (Settings: part 5): until then, the menu "Tools" opens these windows. The page "Setup": the list of the steps with their state. Each button opens the present window of its step. The short start of a session, and "New session with the same values". | The menus as the only way to the setup | Part 3 |
| 5 (built, issue #599) | The page "Settings": the sections, the names with units and help, one rule for "Apply", the question at a change that is not applied. | The settings window | Part 3 |
| 6 (built, issue #613) | The steps "Connection" and "Camera pictures" as pages inside the page Setup: the live picture with the rotation and the exposure, and a button that asks for the light. The connection page of the first start stays: the change of the port or of a camera still needs a new start of the app. The section "Cameras" of the page Settings stays too, for the other controls. | The buttons "Details..." and "Adjust..." that opened the page Settings | Part 4. C2 for the rotation during a session. |
| 7 (built, issue #623) | The step "Tee zones" as a page inside the page Setup: the light of part 6, the zones on the pictures, the question at each way to leave with zones that are not saved, and the button "The zones are correct" for the kept zones. The core has no command that only records the check: the button sends the same command as Save. | The window of the setup preview | Part 4. C1. C3 for the light. |
| 8 (built, issue #630) | The step "Focus" as a page inside the page Setup: one button that starts the step and arms the strobe (issue #614), the list of the conditions, the kept values of the board, and a focus value that the user can read from the unit. | The focus step of the calibration window | Part 4 |
| 9 (built, issue #637) | The page "Camera calibration", first step: one button that arms the strobe and starts the pictures (issue #614), the kept values, the pose time on the page, large results of a pose, the short list of the reasons with "Continue". The stored calibrations and the calculation from a folder are on the same page. The calibration window had only the session calibration until part 11. | The tabs "Camera calibration" and "Pictures of the board" | Part 8, and `main` with pull request 549 |
| 10 (built, issue #665) | The page "Camera calibration", second step: the live view with the found board, the grid and the target box, the selection of the mode (the board or the clock starts each picture), and the time of a pose during the pictures. | - | Part 9. C4. |
| 11 (built, issue #655) | The page "Session calibration": the four steps, one button that arms the strobe and starts the calibration frames (issue #614), the texts for the codes, the state "Remove the fixture" in the hit state, and the end of the calibration state by hand in a card of its own. | The calibration window | Part 9 |

The core parts C1, C5 and C6 are small. They can be built as their own pull requests when the owner agrees. C2, C3 and C4 change the design and wait for the decision.

## 11. Decisions for the owner

The main session made these decisions for the proposal. **The owner answered on 29 December 2026.** The owner agreed with the proposal of each decision of the table below that was asked (D1 to D5, D7 to D15 and D19), with one change:

- **D5:** the tiles of the club path and of the face angle are hidden until the app has the values. The mockups still show them as "not measured by this unit". The smash factor is calculated in the user interface from two measured speeds, and the carry is the value that OpenGolfSim sends back.

Thus the direction is B, and the core parts C1 to C6 of section 9 are approved: the kept tee zones at the start of a session (D7), the rotation during a session (D10), the watch light without a tee zone (D9), the live view of the board after pull request 549 is merged (D11), the event for a hit while the ball gate is closed (D12), and the tee watcher problem as a state and not as the strobe fault window (D13). The decisions D6, D16, D17 and D18 were not asked: they stay proposals of the main session.

| ID | Decision | Proposal |
| --- | --- | --- |
| D1 | The direction | B: a play screen with a setup assistant. |
| D2 | The hit state | The eight states and their sequence of section 8.1. "NOT CALIBRATED" does not block the arm: the user can select "Hit without it". |
| D3 | Colours | The arm state stays red when the strobe is armed. READY is green. Thus the screen shows red and green together when all is good. The other way is a neutral colour for "ARMED" while the hit state is READY. |
| D4 | PASS and FAIL | The verdict of the capture checks goes to the box "Capture checks". The hit state tells the result of the shot. The counts of stage 3 of the critical path ("ball images in a row", "first-trigger complete") go to the page "Shots". |
| D5 | Values that the analysis does not give | The smash factor is calculated in the user interface, only from two measured speeds. The carry comes from OpenGolfSim, with the mark "from OpenGolfSim". The club path and the face angle show as "not measured by this unit". The other way is to hide these tiles until the app has the values. |
| D6 | Units | mph, with m/s in small letters, as today. Yards for the carry, as OpenGolfSim sends it. |
| D7 | Kept tee zones | The app sends the stored tee zones and switches the tee watcher on at the start of a session, when the rotation and the image size agree. The page "Setup" tells "Kept from the last session: check the circle in the pictures." This changes the earlier decision that the user must save old zones again. |
| D8 | "R  Ready" on each page | The safety block, with its Ready button, is on each page, also on the calibration pages. It is the same command as today. |
| D9 | Light without a tee zone (C3) | The focus step, the tee zone editor and the camera calibration get the watch light while the strobe is armed, without a tee zone. This needs the core. |
| D10 | Rotation during a session (C2) | A command of the core, only while the strobe is not armed. Until the core has it, the page offers "Apply: the app ends the session and starts a new one with the same values". |
| D11 | The live view of the board (C4) | Built in the core after pull request 549 is merged, in 3 steps: the lit pictures with the found board during the cycle; the coverage in the event; the target box and the picture when the board is still. |
| D12 | The missed shot (C5) | The app tells "Hit heard, but no shot recorded" from the count of the blocked triggers, with the reason. The text does not tell "shot" with certainty, because the radar also sees a practice swing. |
| D13 | The stop of the tee watcher (C6) | A problem of the tee watcher ("Watch flash not seen", "No watch frames") is a state of the hit state with "Push R to arm again", not the window "STROBE FAULT. DO NOT ARM THE STROBE." |
| D14 | The start of a session | A short form: the session name, the player, the club and the mode (kept from the last session). The other 18 controls are behind "More". |
| D15 | The detections on the camera picture | The pictures of a shot in the present main window have no marks. The tee zone and the found ball are drawn in the setup preview. The proposal draws the tee zone and the found ball in the tee panel of the play screen. The owner tells if this is the function that the owner likes. |
| D16 | The settings of the controller | The sections "Trigger" and "Tee watcher" show for all users. The 30 values of the flashes and the times are behind "Expert". The five values that the app writes itself are read only. The app sends the kept values again after a restart of the controller; the window "Unit profile" stays for the comparison. |
| D17 | The mode | The mode of the last session is the default of the next one. Today each session starts in capture mode. |
| D18 | The store of the kept values | The values of the board (file, measured square, measured marker, optics) go to the store of the app (`capture.ini`), with the fields of the session dialog. The values that the core must apply (C1) need a field in `SessionParams`. |
| D19 | The word of the ready state | The build uses "TEE READY", the text of today for this condition. The single word "READY" needs a new entry in the allow list of the safety scan (`DECIDED_ARM_WORD_ALLOWED`), which only the owner decides. |

## 12. What was not checked

- Nothing was checked with the real hardware. All screenshots come from the simulated controller.
- The numbers of clicks of section 4 are counted from the code. The numbers of section 6.4 are estimates from the mockups.
- The history of the bench session of 29 December is known only from the issues #541 and #542.
- The mockups were made with the font of a Linux computer, not with Segoe UI of Windows.
- The fonts and the scale of Windows (125 % and more) change the sizes of section 8.4 in proportion.
- If the firmware refuses a setting while the strobe is armed was not checked.
- If a camera keeps its exposure and its gain between two sessions was not checked.
- How frequently the radar counts a blocked trigger without a hit (C5) can only be measured at the bench.
- Pull requests 549 and 551 are not in this analysis. The parts 9 and 10 read them again before the build.
