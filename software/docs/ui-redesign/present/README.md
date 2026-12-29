# Screenshots of the present user interface

These are the windows of the capture app before the redesign (issue #542). The script
`software/host/tools/ui_screenshots.py` makes them with the simulated controller, the test cameras
and synthetic pictures. There is no real picture. To make them again (folder `software/host`):

```
uv run python tools/ui_screenshots.py [output folder] [--only words] [--list]
```

The complete run takes approximately 3.5 minutes (17 scenes). The first run also makes a
synthetic session of 3 shots (approximately 30 s more).

Notes for the reader:

- The numbers are in the approximate sequence in which a new user meets the windows. The
  calibration windows have the numbers 100 to 128, because they have many states.
- The size is the size of the window when the state shows, in px. The main window has the size of
  the screen: 1920 x 1080, and one time 1366 x 768. The other windows have the size that the app
  gives them on a screen of 1920 x 1080.
- The offscreen platform draws no title bar, and the font is Inter. Windows has another font: a
  text can be cut at a different place. Check a cut text on Windows before you change it.
- The firmware is `0.13.0-sim`. The simulated controller is not the real firmware.

| File | Size (px) | Window and state | How it was made | Observation |
| --- | --- | --- | --- | --- |
| [`01-connection-first-start.png`](01-connection-first-start.png) | 1280 x 596 | Connection page, first start | real page, fake lists of the ports and of the cameras (tests) |  |
| [`02-connection-no-port.png`](02-connection-no-port.png) | 1280 x 621 | Connection page, Connect without a port | real page, fake lists of the ports and of the cameras (tests) | The error is a small line at the bottom, not at the field. |
| [`03-connection-live-images.png`](03-connection-live-images.png) | 1280 x 596 | Connection page, live images on | real page, fake lists of the ports and of the cameras (tests) | The camera names are USB paths. The hint "Automatic" stays also with a selected camera. |
| [`04-connection-devices-gone.png`](04-connection-devices-gone.png) | 1280 x 596 | Connection page, stored devices not there | real page, fake lists of the ports and of the cameras (tests) |  |
| [`10-main-no-session.png`](10-main-no-session.png) | 1920 x 1080 | Main window, no session | real core, played synthetic session | Arm state "not known". Nothing tells the first step (menu Session). All the buttons look enabled. |
| [`11-main-menus.png`](11-main-menus.png) | 980 x 224 | The four menus of the main window, side by side | real core, simulated controller, test cameras | The setup is in 5 entries (Settings, Unit profile, Setup preview, Calibration, OpenGolfSim), without a sequence. |
| [`12-session-dialog.png`](12-session-dialog.png) | 1022 x 513 | Start a session | real core, simulated controller, test cameras | The dialog asks for the reference device before the first shot. |
| [`13-session-dialog-no-name.png`](13-session-dialog-no-name.png) | 1022 x 513 | Start a session, OK without a name | real core, simulated controller, test cameras |  |
| [`14-session-dialog-continue.png`](14-session-dialog-continue.png) | 1022 x 683 | Start a session, sessions with no end | real core, simulated controller, test cameras; two sessions with no end made with the helper of the tests |  |
| [`15-end-old-session-question.png`](15-end-old-session-question.png) | 500 x 137 | End an old session | real core, simulated controller, test cameras; two sessions with no end made with the helper of the tests |  |
| [`20-main-session-started.png`](20-main-session-started.png) | 1920 x 1080 | Main window, session started, not armed | real core, played synthetic session | The camera area shows large texts "no image". There are no live images. |
| [`21-main-armed.png`](21-main-armed.png) | 1920 x 1080 | Main window, armed, tee watcher off | real core, played synthetic session |  |
| [`22-main-pass.png`](22-main-pass.png) | 1920 x 1080 | Main window, PASS with shot data | real core, played synthetic session | The shot data are a small row. The images use approximately 40 % of their area, the radar plot has the most space. "PASS" is the capture check, not the quality of the shot data. |
| [`23-main-pass-1366x768.png`](23-main-pass-1366x768.png) | 1366 x 768 | Main window, PASS, small screen | real core, played synthetic session | The radar plot has no usable height, its axis labels overlap, the state texts are cut ("No ca..."). |
| [`24-main-older-record.png`](24-main-older-record.png) | 1920 x 1080 | Main window, an older record of the history | real core, played synthetic session | PASS with one check "FAIL" (`ball_seen_b`): the difference between the checks is only the colour. |
| [`25-main-note.png`](25-main-note.png) | 1920 x 1080 | Main window, note field open (key N) | real core, played synthetic session | Key N writes the note of the last record (#0003), but the window shows #0001. Only the title tells it. |
| [`26-main-armed-no-ball.png`](26-main-armed-no-ball.png) | 1920 x 1080 | Main window, armed, tee watcher on, no ball | real core, synthetic tee scene |  |
| [`27-main-armed-keep-still.png`](27-main-armed-keep-still.png) | 1920 x 1080 | Main window, armed, the ball is not still yet | real core, synthetic tee scene |  |
| [`28-main-armed-tee-ready.png`](28-main-armed-tee-ready.png) | 1920 x 1080 | Main window, armed, ball ready, gate open | real core, synthetic tee scene |  |
| [`29-main-tee-not-armed.png`](29-main-tee-not-armed.png) | 1920 x 1080 | Main window, ball on the tee, not armed | real core, synthetic tee scene | A ball is on the tee, but the app shows "NO TEE IMAGE": the watch runs only while armed. |
| [`30-main-fail.png`](30-main-fail.png) | 1920 x 1080 | Main window, FAIL (no frame of camera B), armed | real core, simulated controller, test cameras | The reason is in the image panel, the table and the history button, but not beside the large FAIL. |
| [`31-main-missed-receiving.png`](31-main-missed-receiving.png) | 1920 x 1080 | Main window, key M, the data come | real core, simulated controller, test cameras |  |
| [`32-main-missed.png`](32-main-missed.png) | 1920 x 1080 | Main window, record of a missed shot | real core, simulated controller, test cameras | The text of the table is cut ("Missed-shot record: st..."). |
| [`33-main-camera-disconnected.png`](33-main-camera-disconnected.png) | 1920 x 1080 | Main window, camera B disconnected, after key R | real core, simulated controller, test cameras | In the trigger mode the app arms although camera B is disconnected. |
| [`34-main-link-silent.png`](34-main-link-silent.png) | 1920 x 1080 | Main window, armed, then no answer of the controller | real core, simulated controller, test cameras |  |
| [`35-main-controller-disconnected.png`](35-main-controller-disconnected.png) | 1920 x 1080 | Main window, controller disconnected | real core, simulated controller, test cameras | The countdown continues without a link. Correct, but Stop cannot reach the controller. |
| [`36-main-reference-panel.png`](36-main-reference-panel.png) | 1920 x 1080 | Main window, capture mode, reference panel (key D) | real core, simulated controller, test cameras | 15 fields in one row, small labels. |
| [`37-reference-settings.png`](37-reference-settings.png) | 662 x 505 | Settings of the reference device | real core, simulated controller, test cameras |  |
| [`38-main-cannot-arm.png`](38-main-cannot-arm.png) | 1920 x 1080 | Main window, the setup preview is open, key R refused | real core, simulated controller, test cameras | The reason is small, at the end of the counts and in the message line. The Ready button looks as before. |
| [`40-fault-window.png`](40-fault-window.png) | 936 x 360 | Fault window | real core, simulated controller, test cameras | "THE EMITTERS CAN STILL BE ON" and "The strobe is disarmed" are in the same window. |
| [`41-main-fault.png`](41-main-fault.png) | 1920 x 1080 | Main window, fault of the controller after the fault window | real core, simulated controller, test cameras | After the window is closed, the state is only NOT ARMED. The text "Restart the controller before you arm again" is only in the message line and the list. The controller badge is green. |
| [`43-fault-window-watch-flash.png`](43-fault-window-watch-flash.png) | 640 x 360 | Fault window, watch flash not seen | real core, synthetic tee scene | "DO NOT ARM THE STROBE" and "Push R to arm again" are in the same window. |
| [`50-settings-no-session.png`](50-settings-no-session.png) | 981 x 657 | Settings, no session | real core, simulated controller, test cameras | An empty table. Two texts tell "not sent". |
| [`51-settings-controller.png`](51-settings-controller.png) | 1378 x 657 | Settings, tab Controller | real core, simulated controller, test cameras | Wider than a 1366 px screen. Internal names, no units, no help. The order is that of the firmware. |
| [`52-settings-controller-changed.png`](52-settings-controller-changed.png) | 1378 x 657 | Settings, value changed, not applied | real core, simulated controller, test cameras | Only the bold name shows a change that is not applied. |
| [`53-settings-controller-refused.png`](53-settings-controller-refused.png) | 1378 x 682 | Settings, value refused by the core | real core, simulated controller, test cameras | The text names `get`, a command of the controller. The input field prevents this value: the script sent the command directly. |
| [`54-settings-cameras.png`](54-settings-cameras.png) | 1378 x 657 | Settings, tab Cameras | real core, simulated controller, test cameras | "range not known": the test camera gives no range. Some values are "not known" in a session. |
| [`55-settings-camera-rotation.png`](55-settings-camera-rotation.png) | 1378 x 682 | Settings, rotation of camera B changed | real core, simulated controller, test cameras | The rotation is stored at once (no Apply) and applies only at the next session start. The rows are cut when the message shows. |
| [`56-settings-session.png`](56-settings-session.png) | 1378 x 682 | Settings, tab Session | real core, simulated controller, test cameras | The tee watcher is here, but its zones are in the setup preview. |
| [`57-settings-tee-no-zones.png`](57-settings-tee-no-zones.png) | 1378 x 682 | Settings, tee watcher on without zones | real core, simulated controller, test cameras | The box stays checked although nothing was sent. The text is at the bottom. |
| [`58-settings-strobe.png`](58-settings-strobe.png) | 1378 x 682 | Settings, tab Strobe | real core, simulated controller, test cameras | Dark red text on grey: the safety warning is hard to read. |
| [`59-bench-arm-question.png`](59-bench-arm-question.png) | 500 x 327 | Bench arm question | real core, simulated controller, test cameras |  |
| [`60-preview.png`](60-preview.png) | 1522 x 520 | Setup preview, no tee zones | real core, synthetic tee scene | Wider than a 1366 px screen. The strobe is off here: with the real filters the images can be dark. |
| [`61-preview-zones-drawn.png`](61-preview-zones-drawn.png) | 1522 x 520 | Setup preview, zones drawn, not saved | real core, synthetic tee scene | The two Focus values have no scale or limit. |
| [`62-preview-zones-saved.png`](62-preview-zones-saved.png) | 1522 x 520 | Setup preview, zones saved | real core, synthetic tee scene | To save the zones also puts the tee watcher on. The settings window has the switch. |
| [`63-profile-none.png`](63-profile-none.png) | 820 x 560 | Unit profile, no stored profile | real core, simulated controller, test cameras |  |
| [`64-profile-differences.png`](64-profile-differences.png) | 820 x 560 | Unit profile, differences at the start | real core, simulated controller, test cameras |  |
| [`65-profile-apply.png`](65-profile-apply.png) | 439 x 289 | Unit profile, Apply | real core, simulated controller, test cameras |  |
| [`66-settings-firmware.png`](66-settings-firmware.png) | 981 x 657 | Settings, tab Firmware, no file | fake core of the tests (`UiRig`), firmware file made by the tests |  |
| [`67-settings-firmware-refused.png`](67-settings-firmware-refused.png) | 981 x 657 | Settings, Firmware, file refused | fake core of the tests (`UiRig`), firmware file made by the tests |  |
| [`68-settings-firmware-file.png`](68-settings-firmware-file.png) | 981 x 657 | Settings, Firmware, good file | fake core of the tests (`UiRig`), firmware file made by the tests |  |
| [`69-firmware-question.png`](69-firmware-question.png) | 500 x 327 | Firmware update question | fake core of the tests (`UiRig`), firmware file made by the tests |  |
| [`70-settings-opengolfsim-off.png`](70-settings-opengolfsim-off.png) | 1378 x 657 | Settings, OpenGolfSim, not connected | real core, played synthetic session, simulated OpenGolfSim |  |
| [`71-opengolfsim-played-question.png`](71-opengolfsim-played-question.png) | 500 x 137 | Question before played shots go to OpenGolfSim | real core, played synthetic session, simulated OpenGolfSim |  |
| [`72-settings-opengolfsim-connected.png`](72-settings-opengolfsim-connected.png) | 1378 x 657 | Settings, OpenGolfSim connected | real core, played synthetic session, simulated OpenGolfSim |  |
| [`73-main-calibration-warning.png`](73-main-calibration-warning.png) | 1920 x 1080 | Main window, OpenGolfSim on, no calibration (bar) | real core, simulated controller, test cameras, simulated OpenGolfSim | The only "calibration warning". It is a bar of the main window, and it shows only while the OpenGolfSim output is on. |
| [`74-main-opengolfsim-shot.png`](74-main-opengolfsim-shot.png) | 1920 x 1080 | Main window, OpenGolfSim mode, after a shot | real core, played synthetic session, simulated OpenGolfSim |  |
| [`75-opengolfsim-again-question.png`](75-opengolfsim-again-question.png) | 500 x 137 | Send the last shot again | real core, played synthetic session, simulated OpenGolfSim |  |
| [`80-browser-record.png`](80-browser-record.png) | 1539 x 846 | Shot browser, tab Record | real windows, synthetic session on the disk | Wider than a 1366 px screen. The table of the records has a height of one row. |
| [`81-browser-labels.png`](81-browser-labels.png) | 1539 x 846 | Shot browser, tab Labels | real windows, synthetic session on the disk |  |
| [`82-browser-review-queue.png`](82-browser-review-queue.png) | 1539 x 846 | Shot browser, tab Review queue | real windows, synthetic session on the disk |  |
| [`83-browser-statistics.png`](83-browser-statistics.png) | 1539 x 846 | Shot browser, tab Statistics | real windows, synthetic session on the disk |  |
| [`84-browser-reference.png`](84-browser-reference.png) | 1539 x 846 | Shot browser, side tab Reference | real windows, synthetic session on the disk |  |
| [`85-browser-export.png`](85-browser-export.png) | 720 x 360 | Shot browser, export | real windows, synthetic session on the disk |  |
| [`86-vlm-dialog.png`](86-vlm-dialog.png) | 680 x 299 | Label with a VLM | real windows, synthetic session on the disk |  |
| [`87-problem-report.png`](87-problem-report.png) | 1000 x 640 | Save a problem report | real windows, synthetic session on the disk |  |
| [`90-end-session-question.png`](90-end-session-question.png) | 473 x 103 | Session, End the session | real core, simulated controller, test cameras |  |
| [`91-close-app-question.png`](91-close-app-question.png) | 339 x 103 | Close the app in a session | real core, simulated controller, test cameras |  |
| [`92-main-session-ended.png`](92-main-session-ended.png) | 1920 x 1080 | Main window, after the end of the session | real core, simulated controller, test cameras | The counts are a Python dictionary. The records of the session are gone from the window. |
| [`100-camera-calibration.png`](100-camera-calibration.png) | 736 x 705 | Calibration, tab Camera calibration, opened | real core, cameras in stream mode, synthetic pictures of the board | 736 px wide: a vertical and a horizontal scroll bar. The start button is not visible. |
| [`101-camera-calibration-all.png`](101-camera-calibration-all.png) | 798 x 1447 | The complete content of the tab Camera calibration (without the scroll area) | real core, cameras in stream mode, synthetic pictures of the board | 1447 px high: more than a 1080 px screen. |
| [`102-camera-calibration-no-board.png`](102-camera-calibration-no-board.png) | 736 x 705 | Start without a board file | real core, cameras in stream mode, synthetic pictures of the board | The text of the steps is cut at the right. The repository has a board file, but the user must find it. |
| [`103-board-not-armed.png`](103-board-not-armed.png) | 1300 x 950 | Start with the strobe not armed | real core, cameras in stream mode, synthetic pictures of the board | The reason tells to arm in the other window. This view shows no arm state and no arm time. |
| [`104-focus-step.png`](104-focus-step.png) | 1300 x 950 | Focus step | real core, cameras in stream mode, synthetic pictures of the board | "Best value" is the highest value until now. No limit tells if the lens is sharp enough. No arm state. |
| [`105-board-start.png`](105-board-start.png) | 1300 x 950 | Pictures of the board, go to the unit | real core, cameras in stream mode, synthetic pictures of the board |  |
| [`106-board-hold-still.png`](106-board-hold-still.png) | 1300 x 950 | Pictures of the board, hold still | real core, cameras in stream mode, synthetic pictures of the board | No live view: the panels are black until the first pose is examined. |
| [`107-board-move.png`](107-board-move.png) | 1300 x 950 | Pictures of the board, move, last pose good | real core, cameras in stream mode, synthetic pictures of the board | "top right of the image" is for the camera picture. There is no target box. |
| [`108-board-pose-not-used.png`](108-board-pose-not-used.png) | 1300 x 950 | Pictures of the board, move, last pose not used | real core, cameras in stream mode, synthetic pictures of the board |  |
| [`109-board-paused.png`](109-board-paused.png) | 1300 x 950 | Pictures of the board, paused after Stop | real core, cameras in stream mode, synthetic pictures of the board | "the 2 good pictures", but the count shows 3: the last pose was examined after the stop. |
| [`110-board-refused.png`](110-board-refused.png) | 1300 x 952 | Camera calibration refused (3 pictures) | real core, cameras in stream mode, synthetic pictures of the board | The reasons are a long sentence and a second list, the two are cut. The images become a strip, with text on them. "GOOD" of the last pose stays below "NO RESULT". |
| [`111-board-calculating.png`](111-board-calculating.png) | 1300 x 952 | Camera calibration, the app calculates | real core, cameras in stream mode, synthetic pictures of the board | "Push Stop" can be read as "stop the calculation". |
| [`112-board-result.png`](112-board-result.png) | 1300 x 952 | Camera calibration, result warning | real core, cameras in stream mode, synthetic pictures of the board | "DONE" in green with the text "WARNING". The progress bar shows 70 %. |
| [`113-camera-calibration-result-all.png`](113-camera-calibration-result-all.png) | 1258 x 1409 | The complete content of the tab Camera calibration after the result | real core, cameras in stream mode, synthetic pictures of the board |  |
| [`120-session-calibration.png`](120-session-calibration.png) | 736 x 705 | Calibration, tab Session calibration, opened | real core, simulated controller, test cameras | The first tab, but it needs the camera calibration of the second tab. The text of the fixture is cut. Only the steps 1 to 3 show: the safety step 5 is not visible. |
| [`121-session-calibration-refused.png`](121-session-calibration-refused.png) | 736 x 705 | Run without a camera calibration | real core, simulated controller, test cameras |  |
| [`122-session-calibration-idle.png`](122-session-calibration-idle.png) | 736 x 705 | Camera calibration and fixture present | real core, cameras in stream mode, synthetic pictures of the fixture | The first line and the safety step 5 are cut. |
| [`123-session-calibration-not-armed.png`](123-session-calibration-not-armed.png) | 736 x 705 | Run with the strobe not armed | real core, cameras in stream mode, synthetic pictures of the fixture | The reason is cut and has no colour. |
| [`124-session-calibration-frames.png`](124-session-calibration-frames.png) | 736 x 705 | The calibration frames run | real core, cameras in stream mode, synthetic pictures of the fixture |  |
| [`125-session-calibration-result.png`](125-session-calibration-result.png) | 736 x 705 | Session calibration, result ok | real core, cameras in stream mode, synthetic pictures of the fixture | The result is cut (aim, level, distance). "ok" has no colour. |
| [`126-main-calibration-state.png`](126-main-calibration-state.png) | 1920 x 1080 | Main window in the session calibration state | real core, cameras in stream mode, synthetic pictures of the fixture | "BALL PLACED" is the ball of the fixture. |
| [`127-leave-calibration-question.png`](127-leave-calibration-question.png) | 500 x 175 | Leave the state | real core, cameras in stream mode, synthetic pictures of the fixture |  |
| [`128-session-calibration-failed.png`](128-session-calibration-failed.png) | 736 x 705 | Session calibration without light | real core, cameras in stream mode, synthetic pictures of the fixture | The status stays "ok" (the first calibration). The failure is only in the cut line "Checks / notes". |

## Not in the screenshots

| Window or state | Reason |
| --- | --- |
| The file windows (board, fixture, firmware, export, report) | Windows of the operating system. |
| Firmware update: progress, result, recovery | The script starts no update. |
| Unit profile: the name window, the question of Delete | Small standard windows. |
| Shot browser: finder in work, filled review queue, progress of the export | Not made. |
| Tee states "ONE BALL ONLY", "NO TEE ZONE", "TEE TOO DARK", "NO WATCH FRAMES" | Not made: the same badge with a different text. |
| Session calibration: "warning" and "moved" | The synthetic fixture gives "ok". |
| The offer to continue with a real controller | The app shows the offer only without `--sim`. The script switches it on. |
| Errors of the real cameras, less than 2 GB of disk space | Not made. |
| The title bars and the file icons of Windows | The offscreen platform does not draw them. |
