# Changelog of the capture app

This file gives the changes of the capture app that a user can see. The form is similar to [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). The controller firmware has [its own changelog](../firmware/CHANGELOG.md). [The compatibility table](../docs/compatibility.md) gives the firmware and the formats of each app version.

Rules:

- Each pull request that changes the behaviour for a user adds a line to the part "Unreleased". A change of only the tests, the code structure or the documents needs no line.
- A line tells what changed for the user and gives the number of the issue or of the pull request. Use the parts `### Added`, `### Changed`, `### Fixed` and `### Removed`.
- The heading of a version has a fixed form, because a program reads it: `## [X.Y.Z] - YYYY-MM-DD`. The newest version is the first one. A version that is not released has the text `not released yet` in place of the date.
- [The README](README.md), section "How to make a release", tells what to do with this file at a release.

## [Unreleased]

### Added

- The core of the app can use the watch flashes as light for the setup preview and the camera calibration, without a tee zone. You arm with R, and the ball gate stays closed: a trigger starts no shot. The pages Camera pictures (#613) and Tee zones (#623) have a button for it; the calibration window does not have one (#557).
- The core of the app can arm the strobe at the start of a calibration step (the focus step, the pictures of the board, the session calibration), without R and without a tee zone. The ball gate stays closed: a trigger starts no shot. Only R and the Ready button extend such an arm. The page Focus of the lenses has a button for it (#630); the pictures of the board and the session calibration do not have one yet (#614).
- The core of the app can arm the strobe for the pictures of the board and start them when the light is on, with one command. Stop, a lost camera or a lost link in this time cancels the pictures. The calibration window does not use it yet (#638).
- The core of the app gives the shot record of each result that OpenGolfSim sends back, when the values of the shot prove it, and keeps the carry of each record. The play screen does not show the carry yet: the tile CARRY has no number until the result is checked with the real program (#577, #435).
- Each record and each `session.json` has the git commit of the app in `app.commit`. Before, the value was always `null` (#430).
- A built package of the app (wheel and sdist) contains the git commit of the build (#430).
- `flopshot --env` shows the git commit of the app (#430).
- `flopshot` writes a log file for each run in the folder `FlopShot/logs` of the user, with the options `--log-level` and `--log-dir`. An unexpected error of the main thread, of another thread or of Qt is in the file, and a crash of the process is in a second file (#423).
- New menu "Help": "Open the log folder" and "Save a problem report...". The problem report is a zip file with the logs, the versions, the settings and the selected records of one session. The app shows its content before the save, removes the user name, the user folder, the computer name and the player names, and never uploads it (#423).
- The app tells the user when a part of the controller did not start (for example the radar), or when the last restart of the controller had a bad cause (supply voltage too low, an error of the firmware). The status row shows a part that did not start in red. The tab "Firmware" shows the same values. This needs firmware 0.9.0 (#429).
- "Compare with the firmware defaults" operates with firmware 0.10.0 (#506).
- The settings window and the unit profiles have the six settings of the club detector of the radar (`radar_detector` and five settings of detector v1). This needs firmware 0.11.0 (#413).
- The app accepts protocol version 8 (firmware 0.12.0). The settings window and the unit profiles have the four settings of the club flashes, with the predicted start of the ball flashes (#504).
- The radar analysis and the replay tool ignore the radar data near the club flashes (#504).
- The core of the app can change the rotation of a camera during a session, without a new session. It refuses the change while the strobe is armed, during a shot and during a calibration. The pages Settings and Camera pictures use it (#556, #613).
- The app accepts protocol version 9 (firmware 0.13.0). The settings window and the unit profiles have the settings `club_auto` (the club speed gives the times of the flashes) and `impact_margin_us` (the time from the predicted impact to the predicted ball flashes). The owner recorded the first real chip shots with it on 29 December 2026 (#286).
- The triage report tells "not known" for the exposure when the controller did not know the exposures (#504).
- The check `flashes_in_exposure` does not fail when the controller does not know the exposures (`camera_sync delay`, firmware 0.12.0) (#504).
- In stream mode, a shot record has all the frames of each camera from 50 ms before the radar detection to 220 ms after it, with the shutter time and the flashes of each frame. Before, it had one frame, which could be dark. Such a `shot.json` has format version 2; an older app cannot read it (#512, #625).

- The calibration window takes the pictures for the camera calibration with the flashes of the strobe, and calculates. A large display tells when to hold the board still and when to move it. A continuous infrared lamp is not necessary. An optional step before it helps to set the focus of the lenses. This needs firmware 0.8.0 and the stream mode (#528).
- `events.jsonl` has a line `trigger_blocked` when the controller blocked a trigger because the ball gate was closed, with the reason (for example no ball on the tee) (#559).
- The core of the app gives a live view of the calibration board during the camera calibration: the lit pictures with the place, the distance and the tilt of the board, and the regions, the tilts and the distances that each camera has already. The calibration window does not show it yet (#558).
- The main window has a tee panel. A drawing shows the tee zone, the ball and the direction to move it, beside the state of the tee watcher in large letters. The state of the tee is no longer in the top bar. When the closed ball gate blocks a trigger, the window tells "Hit heard, but no shot recorded" with the reason, the history has a row for it, and a button records a missed shot (as the key M). A problem of the tee watcher shows as NOT READY until the next arm (#588).
- The main window has the pages Play and Setup (Ctrl+1 and Ctrl+2). The page Setup shows each step before the first hit, its state and a button for it, and the session counts. The window "Start a session" is short, with the other values below "More...", and it keeps the mode. After the end of a session, "New session with the same values" starts the next one. "Switch off" of the tee watcher tells before the click when it stops the strobe (#593).
- The page Settings (Ctrl+3) replaces the settings window. Each setting has a name in words, its unit, its range, its default and a help text. A change operates only after "Apply", and the page tells before the click when it takes effect, if it stops the strobe, or why it is not possible now. If you leave the page with changes that are not applied, it asks "Apply", "Discard" or "Stay". After "Apply" it waits for the answers, and the app does not go on if a change is refused. A mark beside the tab shows the number of the changes that are not applied (#599).
- The steps "Connection" and "Camera pictures" of the page Setup open a page of their own. "Connection" shows the controller and each camera with the last error and "Connect again". "Camera pictures" shows the live pictures with the rotation and the exposure. A button prepares the light of the strobe for the pictures, also without a tee zone: it stops the strobe, you arm with R, and no trigger starts a shot. While the light is on, the page also shows a dark picture, with the text to make the exposure time longer. The app ends the light when you leave the page or when another window opens (#613).
- A change of the rotation of a camera applies at once during a session, when the strobe is not armed. Before the click, the app tells if you must set the tee zones or do the calibration again (#613).
- New command `flopshot-evaluate`: the analysis, or a function of your own, on many recorded shots in more than one process, with a low priority. It writes one JSON line for each shot and nothing into the sessions. It keeps the detections of the frames on the disk: a second evaluation with the same detector code does not calculate them again (`FLOPSHOT_DETECTIONS`) (#582).
- A checkout without its own compiled kernels (for example a git worktree) uses the library that this user built from the same sources: `native/build_library.py` also puts a copy into a store in the cache folder of the user (`FLOPSHOT_NATIVE_STORE`, `--share`). The library also contains a hash of the NumPy code that it replaces, thus it does not hide a change of that code. In a checkout, build the library again one time after this change (#582).
- A compiled reader for the cameras in stream mode on Windows (Media Foundation). It gives the JPEG data of the camera without a decode. It is optional: without it, the app uses DirectShow and tells it. `FLOPSHOT_CAPTURE_LIBRARY=0` switches it off, and `flopshot --env` shows it (#603).
- New option `--camera-backend auto`, `mf` or `dshow` for `flopshot` and `flopshot-record`: the reader of the cameras in stream mode (#603).
- The app counts the camera frames that are lost and tells them. If Windows gives wrong times for the frames of a camera, the app uses the times of arrival and tells it (#603).
- The app accepts protocol version 10 (firmware 0.14.0). The page Settings and the unit profiles have the radar curve (`club_auto` 2: the controller follows the club on the radar and predicts the impact), the distance from the radar to the impact (`impact_offset_mm`) and the time before the impact in which a sound does not count (`mic_early_us`). The app learns the distance from the shots. The page Settings shows the learned distance and the number of the shots, and has a switch for it. It also tells when the sound is far from the prediction in 5 shots one after the other: set the distance by hand then. `flopshot-record` does not learn the distance. With older firmware, the page tells that the function is not available (#546).
- The app accepts protocol version 11 (firmware 0.15.0). With this firmware, a new learned distance from the radar to the impact goes to the controller between two shots, and the next shot uses it. Before, it waited for the end of the arm. An app without this change refuses firmware 0.15.0: update the two together (#625).
- Firmware 0.15.0 has four new defaults (`club_auto` 2, `impact_margin_us` 5000, `radar_min_hz` 1050, `mic_wait_ms` 200), and "Compare with the firmware defaults" knows them. A unit profile with the old values shows differences at the session start: save the present values in the profile to use the new ones (#625).

### Changed

- The app calculates the ball speed and the launch angles with a new fit: one path for the pictures of all the flashes and the two cameras. It replaces the old steps at once. On the 57 real hits of 30 December 2026 it gives many more shots with a ball speed (#627).
- The app can show a shot that bounced on the mat: the ball speed and the launch angles after the bounce, marked as estimated, with the note "after a bounce on the mat". Such a shot has no smash factor and no spin from the club, and OpenGolfSim gets it with the spin 0 if no other spin is set (#627).
- A shot without a ball speed tells the reason in short words, for example "the ball left the pictures too early". A shot with ball pictures that do not fit the path is marked (#627).
- Without a camera calibration the app gives no ball speed and no launch angle. Before, it gave estimated values from one camera with the lens values of another unit. Calibrate the cameras first (#627).
- While the state "session calibration" is active, the strobe does not arm without the ball gate: R is refused with the reason, and such an arm that is on gets a stop. Set a tee zone and switch the tee watcher on, or leave the state (#614).
- The focus step has a page in the page Setup ("Focus of the lenses") in place of the check box "Set the focus of the lenses first" of the calibration window. One button starts the step and arms the strobe: you do not push R, and a tee zone is not necessary. The page shows the focus value in large letters, with a bar to the best value, and the reason when a picture is dark. When you leave the page, the strobe stops. The app keeps the board and its measured sizes, also for the calibration window (#630).
- The tee zones have a page in the page Setup in place of the window "Setup preview". To show the page does not stop the strobe: only its buttons do, and they tell it before the click. The page can get light from the watch flashes, tells what "Save tee zones" does to the strobe, shows when the zones are saved, and has the button "The zones are correct" for the zones of the last session. When you leave with zones that are not saved, it asks "Save", "Discard" or "Stay". A Save without a ball on the tee keeps the ball size of each camera whose zone did not change. The menu entry is "Tee zones..." (#623).
- With firmware 0.15.0, a shot that the radar starts has 4 club flashes by default (`club_flash_count` 4, before: 0). A unit profile with the value 0 keeps 0 after "Apply the differences..." (#625).
- The strobe does not arm without the ball gate during the camera calibration (the focus step, the pictures of the board and their result). Before, R armed without a tee zone, and a trigger could start a shot while you were at the unit. Now the app refuses R and tells the reason, and it stops such an arm when the calibration starts. Set a tee zone and switch the tee watcher on, or end the calibration, then push R (#605).
- While a control of the page Settings has the focus (also a choice or a check box), only Esc operates: R does not arm (#599).
- In the confirmation of the bench arm, no key gives "Yes", also not Tab and then Space or Enter: only a click with the mouse arms the strobe (#599).
- The rotation of a camera and the switches of the OpenGolfSim output operate after "Apply" on the page Settings, not at once. The buttons of the page start the arm time again, as the other buttons of the main window; those of the settings window did not (#599).
- The analysis of a shot uses less processor time: the wheel for Windows (`py3-none-win_amd64`) contains two parts of the ball detector as compiled code. The results are the same. `flopshot --env` shows if the compiled code is active, and `FLOPSHOT_NATIVE=0` stops it. The wheel `py3-none-any` has no compiled code. In a checkout, the app uses compiled code only if it is from the Rust sources of that checkout (#572).
- The main window has a new top bar. One large word tells if a hit is recorded now (for example TEE READY or NOT READY), with the next action. The buttons Ready and Stop, the arm state, a bar of the arm time and the time for automatic extensions are together at the right. If the link is lost while the strobe is armed, a line tells that the app cannot stop the strobe. "Connect" shows only for a device that is not connected (#554).
- The main window has two columns. The left column has the shot data in large tiles, with the mark of each value in words, its uncertainty, the spin axis and the smash factor, and the history as a table with the values or the reason. The right column has the images, the capture checks with PASS or FAIL in the title, and the radar plot. While a new shot comes, all the parts of the shot before are dim with the title "Previous shot", and the header tells which record the keys F, B, L and N change (#576).
- In stream mode, the analysis finds the dim images of the moving ball (one short flash for each image). Before, it found none of them in the real shots, and thus gave no ball speed. The results of trigger mode do not change (#562).
- In stream mode, a shot with two ball positions gives a ball speed when the frames of the images leave only one possible time between them. Before, the analysis compared the images with all the flashes of the shot and removed correct ball speeds (#562).
- In stream mode, the analysis does not take the first image of the moving ball as the ball at rest when the light falls along the path (#562).
- In stream mode, the analysis counts the club flashes that light the ball at rest, and permits a launch shortly before the last frame of the ball at rest. Before, it could select a wrong time between two images and give a wrong ball speed (#562).
- In stream mode, a shot whose ball images do not pass the place of the ball at rest gives no ball speed, no launch angles and no spin, for example after a bounce on the mat. The quality has the new flag `path_misses_rest` (#562).
- The finder for dim ball images does not take a shoe, a leg or a club head as a ball so frequently, and a ball that is partly hidden has a larger uncertainty (#562).
- The analysis finds more real balls, mostly a ball at rest with the light of 2 flashes or more. The camera compresses the images, and the analysis then refused each real ball as "not a lit sphere". The uncertainty of such a ball is 2 % of its radius or more (#513).
- The analysis of a record of the stream mode uses the frames with ball flashes, each with its own flashes (#512).
- The analysis of a record of the stream mode accepts a ball flash between two exposures of a camera: it does not look for the image, and the other flash numbers stay correct. A ball image gets only a flash number of its own frame. The result tells the missing flashes (the quality flag `flash_not_exposed` and the text of the camera) (#515).
- The checks `frame_a`, `frame_b`, `ball_seen_a` and `ball_seen_b` of a record of the stream mode examine the frames with a flash (#512).
- A new session starts with the tee watcher settings and the arm time that the user set last. Before, it started with the tee watcher off and an arm time of 300 s. The app uses a tee zone only after its camera connected with the same rotation and image size, and it tells the zone that it does not use. The app does not arm: check the circle in the pictures, then push R (#555).
- The app refuses a controller with a later protocol version than it knows, and tells the user to update the app. Before, it connected with no message (#429).
- The app waits longer for the answer to a command that does not arm and does not stop the strobe (1.7 s for most of these commands, before 0.5 s), because the firmware can answer late during a slow missed-shot dump. For `stop` and the arm commands (`ready`) the app still waits 0.5 s, so that a lost `stop` goes again fast. Thus during a slow dump the app can send a second `stop`, or tell that the controller did not confirm the arm: then push R again. The time to find a controller that does not answer did not change (#429).
- The result of the analysis has the difference between the microphone and the images (`times.mic_difference_us` of `analysis.json`) when a session calibration applies. Before, the value was always `null`. The microphone does not change the other values of the result (#335).
- The simulated controller gives the same answers to the commands as the firmware (#429).
- The session calibration operates with the cameras in stream mode (the default). For each of the 8 calibration frames, the app takes the brightest frame of each camera; each camera needs 4 good pictures or more. After the removal of the fixture and the next arm, the calibration state ends by itself, if the app saw the fixture in the watch flashes before (#527).
- With the cameras in stream mode, the app sets `camera_sync` to `delay` for the session, because these cameras give no shutter signal. Before, the shots had no flash with the default value `strobe`. The settings window and the unit profile window tell it. At the session end the app sets the earlier value again, or a warning tells that it cannot. With firmware before 0.5.0 the app does not arm with these cameras (#527).
- A session with the cameras in trigger mode that finds `camera_sync` `delay` in the controller at its start gives a warning and sets `strobe` (#527).
- The tee watcher operates with watch flashes in stream mode too. A watch flash is then 40 µs long. Thus one session in stream mode is sufficient for the tee watcher, the session calibration and the shots (#527).
- The camera calibration finds a picture of a board that did not move also when one camera found fewer corners of the board, or did not find it. It does not use such a picture. Thus an old folder of pictures can give a result with fewer pictures (#528).
- In stream mode, the app asks the cameras for MJPG with 60 frames each second. The cameras then give a frame each 8 ms. Before, they gave 10 frames each second: a shot had 2 frames for each camera, and the app stopped the strobe with "Watch flash not seen" (#532).
- The live analysis calculates the shots in two worker processes, not in the process of the app: the shot data comes earlier, uses less processor time, and the camera threads wait less for the calculation. The results do not change (on some computers, the last digits of a value in `analysis.json` can be different). The app uses approximately 0.2 GB more memory during a session (#571).
- When the app did not get the start record of the watch frames from the controller, the app stops the strobe itself after 3 s, and the user pushes R to arm again. Before, the watch flashes went on until the user pushed Stop or the arm time ended, and the ball gate could not open (#594).
- "Watch flash not seen" and "No watch frames" of the tee watcher are not a strobe fault. The app stops the strobe as before and shows an error message, but no fault window opens. Push R to arm again (#560).
- `flopshot-benchmark-v4` and `flopshot-benchmark-v8` with more than one process use one thread for each process and a low priority: they need less processor time, and other programs come first. The results do not depend on `--jobs`; in a few shots the last digits are different from an earlier report (#582).
- In stream mode, the search for dim ball images needs approximately one fifth of the processor time with the compiled kernels (synthetic frames), and a little less than before without them. The balls are the same: a centre changes by less than 0.001 px, with rare exceptions for a ball that is mostly hidden. In a checkout, build the library again one time after this change (#587).
- The app uses less processor time during a session. The image library OpenCV uses one thread in the process of the app, and the window does not calculate its layout again when no text or colour changed. The calculation of the camera calibration takes a little longer: 3.4 s in place of 2.8 s for 20 poses in a test (#604).
- The tee watcher uses less processor time, mostly when no ball is on the tee and when the zone is dark. The results do not change (#604).
- The stream mode reads the cameras with the compiled reader. The trigger mode uses DirectShow as before (#603).
- The shot records of the stream mode keep the JPEG data of the camera. A camera that is mounted upside down gives shot record format 3: the record tells the turn, and an older version of the app cannot read it (#603).
- A data set export with images that a reader must turn has format version 2 (#603).
- The flash lists of a shot come from the times of the frames and from the light, also for a shot with only a few lit frames (#603).
- `native/build_library.py` builds two libraries (`--only` selects one), and the wheel for Windows contains the two (#603).

### Fixed

- The app no longer sends settings of the tee watcher that waited to the controller directly after it armed the strobe. The controller refused them, and the app showed a warning (#632).
- The top bar no longer shows "auto 59 min" in an arm that a calibration step started. Nothing extends this arm automatically: it ends at the end of its arm time (300 s if you did not change the setting) (#633).
- The strobe no longer stays armed after the end of a calibration step while the pictures of the board pause: the end of the focus step sends `stop` also in a pause. The same applies when "Continue" is refused because the app still examines the last pose. An arm that you made with R goes on as before (#642).
- After "Apply the differences..." and after a learned distance, the app shows the warning of the controller that `mic_wait_ms` is too short: a shot from the radar then possibly has no ball flash. Before, the app did not show it (#625).
- The app learns the distance from the radar to the impact also from the slowest swings that the controller can measure (3.68 m/s to 4 m/s) (#625).
- An old settings job of the app can no longer switch the ball gate off directly before the arm command. Before, with a tee zone or with the light for the setup, a trigger could then start a shot in such an arm (#614).
- If the controller tells that an arm for the light of the setup has no closed ball gate, the app stops the strobe at once (#614).
- The state of the tee watcher does not change to "stale" ("Camera A did not see the last watch flashes") when the last watch frames come after the ball gate opened (#567).
- The session calibration finds the real balls of the calibration fixture: balls with a drawn line or a logo, and balls with a lit object behind them (#530).
- The session calibration can end with `ok` or with a warning with the real balls of the fixture, if the pictures are bright. A new fit gives an accurate centre for balls with marks, and for a camera that compresses the bright grey levels. Before, each such calibration ended with `uncertainty_high`. A shadow or a large mark on one ball still ends with a failure: put the fixture where the light reaches each ball. The true error on real balls is not measured until a camera calibration exists (#535).
- After a short link loss at the end of the hold time of the ball gate, the app shows that the gate is closed at the next record of the watch frames (1 s or less after the link is back). Before, the tee indicator could show an open gate until the end of the arm time, and a hit was not recorded. The app then tells you to push Stop, then R, to hit again (#580).
- The app shows that the ball gate is closed also when the controller could not send the two records of the closing (`state` and `watch` start) and the link stayed up. The next record of the watch frames shows it, 1 s or less later on a free link. Before, the app continued to show TEE READY, and a hit was not recorded (#586).
- In trigger mode, the app does not fill the folder `orphans` of the session with watch frames (approximately 38 files each second) when the start record of the watch frames was lost. It keeps the first frames of each camera (2, or 20 after a longer link loss), because one of them can be the frame of a shot whose records were lost. One message tells how many frames it did not write, and `events.jsonl` has a line `watch_frames_dropped` (#585).

### Removed

- The session calibration does not operate with the cameras in trigger mode, and it needs firmware 0.8.0 or later. The app tells it. Before, it used the watch flashes with older firmware (#527).
- The option `--play-calibration` of `flopshot` and `flopshot-record` (#527).

### Fixed

- The app loses fewer camera frames in stream mode while it computes (#532).
- The state of the tee watcher does not change to "No frames from camera A" when only a watch flash came between two exposures of the camera (#532).
- A shot record in stream mode tells how many frames are missing, also if the controller did not give the shutter times (#532).
- Link: a false read error of pyserial on Windows ("ReadFile failed" with the Windows error 0)
  is not a loss of the link. Before, the app disconnected the controller for 2 s during an
  armed session (issue #538).
- When the link to the controller is lost, the log file and `events.jsonl` tell the cause: the error text of the serial port and the counts of the false read errors (#545).
- The missed-shot key M operates without an error while a session calibration is in use. Before, the record was on the disk, but the app showed an error, and the missed shot was not in the counts and not in the main window (#543).
- The two pictures of a pose of the camera calibration have the light of the same 1.4 ms. Before,
  the light of the two pictures was up to 10.5 ms apart, and a board in the hand moved in that time.
  Each pose has two short flash sequences: the second one is a spare for a lost frame, and it tells
  how much the board moved. Thus a pose takes 8 s or more (before 4 s), and the default is 8 s
  (issue #541).
- In stream mode, a shot record has the flash times of each frame, also if the controller did not
  give the shutter times (the normal case). The analysis can then use the frames. If the flash
  times are not certain, the record and the analysis tell the reason. This is always so for a shot
  with only 8 ball flashes 1750 us apart (the default): the flashes are then in too few frames. A
  new analysis of an older record (`flopshot-analyse`) finds the flash times too (#533).

## [0.1.0] - not released yet

The first version. The owner operates the app with the timing and strobe board and recorded the first real shots with it in December 2026. The analysis did not give a ball speed for a real shot yet (#523, #562). All accuracy numbers of the analysis come from synthetic images.

### Added

- **The capture app** (`flopshot`): the main window with the verdict, the images, the checks and the radar data of each shot, the arm functions, the settings window, the setup preview, and the detection of missed shots. It operates with the controller board, or without hardware with a simulated controller (`--sim`).
- **The sessions**: each shot is a record on the disk, in the shot record format. The command `flopshot-record` records a session without windows.
- **The tee watcher**: it finds the ball on the tee before the shot, then opens the ball gate of the firmware (firmware 0.5.0 or later).
- **The shot browser**: filters, statistics, corrections of the labels and the data set export. It also has the labelling view for the images, with the export in the COCO format and an optional VLM labeller.
- **The analysis**: the ball speed, the launch angles, the club speed and the spin rate (estimated from a model, or measured on a marked ball). The app analyses each shot after the capture. The command `flopshot-analyse` analyses a recorded session, and `flopshot-compare` compares the images with the radar.
- **The calibration**: the camera calibration (`flopshot-calibrate` and the calibration window) and the session calibration with the calibration fixture.
- **The OpenGolfSim output**: the app sends the shot data of each shot, and `flopshot-opengolfsim-send` sends a recorded session. `flopshot-opengolfsim-test` sends a test shot.
- **The firmware update**: the tab "Firmware" of the settings window and the command `flopshot-firmware-update`.
- **The tools**: the camera probe, the link check, the simulated controller, the synthetic sessions and the benchmarks. [The README](README.md) gives the commands.
