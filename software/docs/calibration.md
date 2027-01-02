# FlopShot camera calibration

## 1. About this document

This document describes the camera calibration tool of task V3-T1 (issue #75): the board, the pictures, the calculation, the limits, the result file and the command `flopshot-calibrate`. The code is in the package `flopshot.calibration`. The analysis uses the result through `CalibrationResult.camera_calibration()` ([vision design](vision-design.md), section 6.5). The calibration store of the app, the link to the sessions and the first windows for it come from pull request #202 (tasks V3-T2 and others); section 10.1 tells how they use the result of this tool.

Owner decisions of 11 December 2026 for this task:

1. **Optics.** The infrared filters are now fitted (the first measurement of the two cameras with the 850 nm filters and the focus set: 12 December 2026, issue #219; [vision design](vision-design.md), the row of `FOCAL_NOMINAL_PX`). A final camera calibration is thus possible. The tool was made and tested with synthetic pictures. The first use with the real cameras and the strobe was on 29 December 2026 (issue #541): the tool refused the two runs. After that, the app got the short bursts of section 5.5. The tool also refused the pictures of 1 January 2027; the calculation of issue #679 accepts them with a warning (section 2.2). Each result records the state of the optics: `"final"` (filters installed, focus locked) or `"provisional"`. A provisional calibration must be done again with the final optics.
2. **Target.** A ChArUco board that the owner makes with a 3D printer. The board is a parameter.
3. **Scope.** The tool only. No window, no change of `session.json`.

## 2. Method

1. **Pictures.** The user holds the board in front of the two cameras. The cameras run free in stream mode (section 5). The app gives the light with the calibration flashes of the strobe, two short flash sequences for each position of the board (section 5.5, issues #528 and #541). A picture can also have only one camera.
2. **Detection.** OpenCV finds the markers and the inner corners of the board (`cv2.aruco.CharucoDetector`). The tool refines each corner with `cv2.cornerSubPix`, measures the sharpness and the saturation, and rejects a bad picture (section 5.1). The window of `cornerSubPix` does not reach the markers of the board: on a steep board far from the camera a larger window moved corners by up to 1.7 px.
3. **Order and copies.** The calculation sorts the pictures by their names: the order of the input does not change the result or its identifier. A picture that shows the same pose of the board as an earlier picture is a copy (the rule of `check_picture`, section 4.3). The calculation does not use a copy and names it in the warning `copies`. Copies (for example frames of a video) would make the uncertainty of step 6 too small.
4. **First values.** `cv2.calibrateCamera` with all the accepted pictures of each camera and a flat board.
5. **The common solution** (`flopshot.calibration.bundle`, issue #679). One least-squares calculation has all the unknown values at the same time: the two lenses, the position of camera B, the pose of the board in each picture and the shape of the board (section 6.4). The model of the lens is a pinhole with the radial and tangential distortion of OpenCV (section 2.1). The scale comes only from the board numbers. A pair has one pose of the board for the two cameras: a part of the board is sufficient. The result is `R_unit_cam_b` and `t_unit_cam_b` in the unit frame (the frame of camera A, [vision frames](vision-frames.md), section 5.2). Single wrong corners have almost no effect (section 2.2).
6. **Quality numbers** (section 6.2) and an uncertainty from a grouped jackknife: the calculation is done again 10 times, each time without one tenth of the pictures (and with the shape of the board estimated again). The spread gives the standard deviations of the position of camera B and of the effect on the shot values (section 7).
7. **Status.** `"refused"` if a refusal rule applies, `"warning"` if only warnings apply, else `"ok"`. Each reason tells the problem in plain words, and the picture if one picture is the cause. The analysis does not use a refused result. An error of OpenCV in a step is the refusal `failed`, which names the step (not a crash of the tool).

The same detections give the same result and the same identifier: the calculation uses no random numbers and no clock time.

### 2.1 The distortion model

The analysis takes 5 distortion coefficients `k1, k2, p1, p2, k3` (the order of OpenCV, [vision design](vision-design.md), section 6.5). Thus the tool has two models:

| Model | Coefficients | Use |
| --- | --- | --- |
| `radial3` (default) | k1, k2, p1, p2, k3 | The model of the analysis. |
| `radial2` | k1, k2, p1, p2; k3 = 0 | Pictures that do not cover the corners of the image well. |

Why not a model with more coefficients:

- The rational model of OpenCV (8 coefficients) and the fisheye model are not supported by the analysis (`analysis.geometry` uses `cv2.undistortPoints` with 5 values).
- The lenses are M12 lenses with a horizontal field of view of approximately 50 degrees (4 mm, 3 µm pixels, 1280 px). This is a wide lens, but not a fisheye. The 5-coefficient model fits such a lens well.

The synthetic truth lens of the tests has a barrel distortion of `k1 = -0.30` (approximately 8 % at the corners of the image), and `k2`, `k3`, `p1` and `p2` that are not zero (section 9). With the default model the error at the edge of the image is the same as at the centre (0.137 px and 0.136 px): the model fits. A truth lens outside the model, an equidistant fisheye (`r = f θ`) at the real field of view of 55°, also gives the same error at the edge and at the centre, and the shot values stay inside half of the budget (test `test_a_lens_outside_the_model_gives_the_shot_values`).

The warning `edge_error` (the error at the edge more than 2 times the error at the centre, and more than 0.3 px) is a weak check. With equidistant lenses of 81°, 105° and 133° field of view (much wider than the real lens) the ratio was only 0.98, 1.08 and 1.43, and the RMS at the edge 0.14 px to 0.24 px: the 5 coefficients spread the error of the model over the full image. Thus the warning did not fire in any case of the review. A lower factor would also fire for good fits (a ratio up to 1.15 occurs with the default lens). The rule stays; the tool does not rely on it. A lens that the model does not fit shows mostly as a large reprojection error, a large epipolar error, or a false bend of the board (section 6.4). For a real lens that is much wider than 55°, the analysis needs a model with more coefficients (open item, section 12).

### 2.2 Why one common solution, and the wrong corners

Until issue #679 the tool calculated each lens from the pictures of its camera, and then the position of camera B with these two lenses fixed (`cv2.stereoCalibrate`). Single wrong corners had the full weight. The tool refused the first real calibration with good pictures (1 January 2027, 34 pairs in the hand). The trial with these pictures:

| Method | Reprojection RMS A / B (px) | Epipolar RMS (px) | Baseline (mm) | 2 standard deviations: speed / VLA / HLA |
| --- | --- | --- | --- | --- |
| Before: the lenses first, then camera B | 0.56 / 0.50 | 0.83 | 244.3 | 0.297 % / 0.187° / 0.228° |
| Common solution, each corner with the full weight | 0.59 / 0.53 | 0.42 | 245.0 | 0.061 % / 0.044° / 0.054° |
| Common solution, robust weight, a smooth bend | 0.62 / 0.54 | 0.42 | 245.1 | 0.017 % / 0.034° / 0.023° |
| The same and the place of each corner (the tool now); the errors without the wrong corners | 0.22 / 0.23 | 0.24 | 245.1 | 0.024 % / 0.025° / 0.013° |

What the pictures show:

- **Single corners were wrong, not the pictures.** 68 of 2486 corners (2.7 %) had an error of more than 0.8 px, up to 5 px. The causes: a fault of the print at the first corner of the board, the glitter of the strobe light on the print, and covered squares. The median error of all the corners is 0.15 px.
- **The movement of the board was not the cause**, and a bend for each picture did not help: the error of pictures that the calculation did not use changed from 0.310 px to 0.307 px only.
- **The errors are constant in pixels, not in mm on the board**, after the wrong corners are out: 0.20 px at 0.4 m and 0.23 px at 0.9 m (0.05 mm and 0.16 mm). Thus the limits of section 6.1 stay in pixels.
- **The check with pictures that the calculation did not use** (5 parts, each part left out one time; the same correct corners for each method): epipolar 0.83 px before, 0.24 px now.
- `cv2.calibrateCameraRO` (the board points as unknowns) needs the same corners in each picture: only 4 of 34 pictures of camera A and 3 of 34 of camera B had all the 48 corners. It cannot be used.

**The weight.** Each corner has the weight `1 / (1 + (e / 0.4 px)²)` (`e`: its error). After the calculation, a corner is **wrong** when its error is more than 0.8 px and more than 4 times the usual error (the median of all the errors gives the usual error). The quality numbers of section 6.2 do not contain the wrong corners; `capture.wrong_corners` counts them. When most of the corners have a large error (for example pairs that were not taken at the same time), the usual error is large too, no corner is wrong, and the limits refuse the result.

## 3. The board

### 3.1 Default board

| Value | Default | Note |
| --- | --- | --- |
| Squares | 11 across, 9 down | 80 inner corners, 49 markers |
| Square side | 18 mm | |
| Marker side | 13 mm | A marker cell is 2.17 mm: 3.6 px at 0.8 m |
| Dictionary | `DICT_4X4_50` | |
| Legacy flag | no | With 9 rows the flag does not change the board |
| White border | 5 mm | |
| Outer size | 208 mm x 172 mm | It fits the bed of a usual 3D printer (220 mm x 220 mm) |

These are first values (decision for the owner). A board of 10 x 7 squares of 20 mm (54 corners) gave a 2 times larger uncertainty of the focal length with the same pictures (synthetic sessions, section 9).

Any ChArUco board of OpenCV is accepted: give its numbers (`--cols`, `--rows`, `--square-mm`, `--marker-mm`, `--dictionary`, `--legacy`, `--margin-mm`), or the file `board.json` of the board command (`--board`). The corner identifiers and the frame of the board are those of OpenCV: the origin is at the top-left corner of the squares, x to the right, y down.

### 3.2 Making the board

`flopshot-calibrate board --out <folder>` writes the sheet: the board with its white border, a label strip of 8 mm under the board, and (`--grip-mm W`) a white area of W mm at the left and at the right to hold the board without covering the squares or the border.

- `board.svg`: the sheet at the exact scale (1 user unit = 1 mm, the size in mm). **Only the SVG has an exact scale.** Use it for the 3D printer (for example as the shape of the black parts) or for a printer at 100 % scale. The black areas are rectangles: the black squares and the black cells of the markers. The label is a text element.
- `board.png`: an image of the sheet, 10 pixels for each mm (`--px-per-mm`, 1 to 20). The file has the resolution in a `pHYs` chunk, but some programs ignore it and print at another size. Measure the print (below).
- `board.json`: the numbers of the board (format `flopshot-charuco-board`, version 1), and the sizes of the board and of the sheet.

The label tells the board numbers (squares, square size, marker size, dictionary, legacy flag): a printed board that was found later can be used again. `--no-label`: no label strip.

The command refuses a board that the tool cannot use, with exit status 2:

- fewer inner corners than the detection needs in one picture (8; for example a board of 3 x 3 squares has 4);
- a marker cell (the marker side divided by its bits and its black border: 13 mm / 6 = 2.17 mm for the default board) smaller than 1.0 mm: a 0.4 mm nozzle cannot print it well. Proposed value (a decision for the owner). A cell smaller than 1.5 mm (2.5 px at 0.8 m) gives a warning: the detection at the far distances is not certain.
- a PNG resolution that gives less than 3 px for a marker cell.

It gives a warning when the sheet is larger than the print bed (`--bed-mm WIDTH DEPTH`, default 220 x 220 mm, in each orientation).

**A two-colour board with a 3D printer** (one nozzle, a filament change):

1. Make the model from `board.svg`: a white plate of the size of the sheet, 3 mm or more thick, and the black areas of the SVG as a black layer.
2. Print the board **face down** on a smooth, flat plate (glass or a smooth PEI plate): the face of the board is then the flat, smooth surface of the plate. Print the black parts first: 2 or 3 layers (0.4 to 0.6 mm) of black filament in the shape of the black areas (inlaid black squares). Then change the filament (the filament change by layer of the slicer, at the first white layer) and print the white plate on top. The black and the white are then in one flat surface.
3. The other method: print the white plate face up, then raised black squares 0.4 mm high with a filament change. The edges of the raised squares make small shadows under a lamp at the side. The inlaid method is better.
4. Print with 100 % infill near the face, or with a thick plate, so that the board does not bend when it cools.

Rules:

- **Flat.** A bent board changes the measured lenses and the scale. Synthetic sessions (the corrections of the review of pull request #201) gave the effect of a bend (sag at the centre) on the speed of the nominal shot: 0.05 mm gives 0.037 %, 0.1 mm gives 0.063 %, 0.2 mm gives 0.114 % (the limit of the calibration is 0.1 %, section 6.1). The board must be **flat to 0.1 mm or better**; 0.05 mm is the target. The calculation corrects a smooth bend (section 6.4), gives a warning from approximately 0.1 mm and refuses approximately 1 mm; a bend that is not smooth (a lifted corner, a wave) is not corrected. A 3D-printed plate can bend: glue or screw it to a flat, stiff backing (float glass, a machined aluminium plate, a thick acrylic plate), and examine it with a straight edge. The calculation also measures the bend of the board from the pictures and gives a quality number and a warning for a bent board (sections 6.1 and 6.2).
- **Matte.** The surface must be matte. A shiny surface reflects the lamp and saturates a part of the picture (the rejection `saturated`). The face printed on a smooth plate can be shiny: examine it under the lamp.
- **Contrast at 850 nm.** With the infrared filters, the cameras see only the light near 850 nm. Some black filaments and inks are bright at 850 nm. Examine a sample of the black and the white material with the cameras and the 850 nm lamp before you make the board (task V3-T11, issue #134).
- **Measure the board.** Do not use the numbers of the file: a print is never exactly at its scale. Measure the length of a full row of squares with calipers (for example 11 squares: 198 mm), in the two directions. Divide by the number of squares and give the measured square size with `--square-mm`. Measure some markers and give the measured marker size with `--marker-mm`. The scale of the calibration comes only from these numbers (section 6.3).

## 4. The pictures

### 4.1 How many and which

The guidance asks for **20 pairs** (`GuidanceSettings.recommended_pairs`). The calculation needs at least 12 accepted pictures for each camera and 8 pairs. Synthetic sessions with the default board (section 9):

| Pairs | 2 standard deviations of the effect on the shots (3 sessions) |
| --- | --- |
| 12 | speed 0.05 % to 0.08 %, VLA 0.04° to 0.06°, HLA 0.05° to 0.09° |
| 16 | speed 0.04 % to 0.09 %, VLA 0.02° to 0.04°, HLA 0.04° to 0.06° |
| 20 | speed 0.03 % to 0.08 %, VLA 0.02° to 0.03°, HLA 0.03° to 0.05° |

The limit is 0.1 % and 0.1° (section 6.1). 20 pairs leave a margin for a real detection that is less good than the synthetic detection.

The pictures must have:

- **The board in all parts of the image of each camera**, also in the four corners of the image. The distortion is largest at the corners. The guidance names the empty parts ("top left", "bottom").
- **Tilt.** The board tilted up or down and to the sides by 20 to 45 degrees, in at least 3 pictures of each camera. A board that is always parallel to the image does not give the focal length (the focal length and the distance then have the same effect).
- **Distances.** From approximately 0.35 m to 0.8 m: the range of the ball (0.5 m to 0.7 m) and more. The targets of the app permit 0.40 m to 0.80 m for a place in the image, and 0.30 m to 0.80 m for a place in the lower part of the image: there the board stands on the mat, and a nearer board has its corners lower in the image. 0.30 m is the smallest permitted distance (section 11).
- **Both cameras.** Most of the pictures with the board seen by the two cameras: only these give the position of camera B. Hold the board between the cameras, at the distance of the ball.

### 4.2 Holding the board

- Hold the board at its edges. Do not cover the squares.
- Hold it still while the display shows HOLD STILL (approximately 1.5 s). Then move it to the next position.
- Do not bend the board.
- Do not hold it nearer than 0.3 m to the unit (section 11).

### 4.3 Guidance

`flopshot.calibration.guidance` has two pure functions (no camera, no window). The app uses them for the pictures with the strobe (section 5.5), and the capture command uses them too.

- `guidance(pictures, board)` gives `ready`, `enough`, the state of each camera (pictures, coverage, tilted pictures, distance range) and the list `missing` of instructions, the most important first.
  - `ready`: the rules of the calculation for the number of pictures and pairs, the coverage and the tilt do not refuse the pictures. This is necessary, not sufficient: the result can still be refused, for example by its uncertainty (section 6.1).
  - `enough`: ready, 20 pairs, and a trial calculation with the uncertainty (`calibrate` with the jackknife, approximately 2 s to 5 s for 20 to 34 pairs) does not refuse the pictures. Its result is `trial_result`. If the trial calculation refuses, `missing` tells its reasons and asks for pictures at other distances and tilts. Example: 24 pairs with a detection error of 0.6 px pass the rules of `ready`, and the calculation refuses them; the guidance does not say enough.
  - The instructions count the pictures in words ("1 more picture", "8 more pictures").
- With the height of the cameras above the mat (`GuidanceSettings.camera_height_m`, entered by the user, issue #679), the guidance does not ask for the lowest cells, which a board on the mat cannot get at 0.40 m or more (section 6.1). Without the height it asks for all the cells.
- `check_picture(picture, previous, board)` tells if a new picture is useful: accepted by the detection, not a copy of an earlier picture, and the number of new cells of the coverage grid.
  - **The rule of a copy** (`same_pose`). A camera can compare two pictures if they have 80 % or more of the corners of the smaller one in common. The board did not move in this camera if the median distance of the common corners is less than 25 px. The picture is a copy if one camera or more can compare the two pictures, and the board did not move in each of these cameras. Thus a board that did not move is a copy also when one camera finds fewer corners, or does not find the board (the light of the flashes can be weak).

The guidance estimates the tilt and the distance with the nominal lens (1333.3 px, the principal point at the centre, no distortion). The values are approximate (a few degrees); the calculation measures them again with the calibrated lens.

## 5. Detection and capture

### 5.1 Detection

`detect_board(image, board)` gives the identifier and the image position of each corner, and:

- `sharpness`: the median, over the corners, of the largest grey-level slope near the corner divided by the local contrast. A sharp edge gives approximately 0.5; a blur with a standard deviation of `s` px gives approximately `0.4 / s`.
- `saturated_fraction`: the part of the pixels in the area of the corners that is at 255.

Rejection codes: `no_board`, `no_corners` (markers but no corner: a mirrored image, wrong board numbers, or a small part of the board), `few_corners` (fewer than 8), `one_line` (all the corners on one line, also a diagonal), `blurred` (sharpness less than 0.25), `saturated` (more than 2 %).

Measured on rendered pictures of the synthetic renderer (`flopshot.synth`, full size 1280 x 800, test `test_calibration_board.py`): corner error RMS 0.09 px to 0.12 px, sharpness approximately 0.5. The detector of OpenCV alone gave 0.45 px; the additional `cornerSubPix` gives the difference.

### 5.2 Camera mode of the capture command

This section and section 5.3 are for the command `flopshot-calibrate capture`. The procedure of the app (section 5.5) does not use this command.

The capture uses the stream mode of the camera, but not the format of a session in stream mode (MJPG, a frame each 8 ms, issue #532). It uses: **YUY2, 1280 x 800, 10 frames each second**. YUY2 is not compressed: the corners have no JPEG artefacts. MJPG gives 120 frames each second, but the board is still for each picture: the calibration does not need the frame rate.

**Two USB host controllers.** 1280 x 800 YUY2 from the two cameras needs more bandwidth than one USB 2.0 host controller gives. Connect the two cameras to ports of two different USB host controllers (for example one port at the front and one at the back of the computer, or one USB 3 card; examine the controllers in the device manager or with `flopshot-camera-probe`). On one controller, one camera often gives no frames.

**A camera without frames.** When a camera gives no frame for 10 s (`--no-frame-seconds`), the capture stops with exit status 1 and tells the probable causes: another program uses the camera (close the capture app), the two cameras are on one USB host controller, the camera is not connected or the camera option is wrong. Then examine the cameras with `flopshot-camera-probe`.

The camera layer turns the frames of a camera with the rotation 180 ([shot record format](shot-record-format.md), section 5.4). The pictures and the result are for the turned frames. The result records the rotation of each camera, and `camera_calibration()` refuses frames with another rotation (section 8).

### 5.3 Pairs from free-running cameras (capture command)

The two cameras have no common trigger in stream mode. Their frames are up to one frame period apart (0.1 s). A pair is correct only if the board did not move between the two frames. Thus `CaptureSession` takes a pair when:

- in each camera that sees the board, the median movement of the corners between the last two new frames is 0.4 px or less (the board is still). The time from the first to the second of these frames is the still interval of the camera;
- the still intervals of the two cameras overlap: `max(prev_t_a, prev_t_b) <= min(t_a, t_b)`. Then there is a time at which the two cameras both show the board at rest. Without this rule, a camera that drops frames, or that runs at a lower frame rate, gives a pair with an old position of the board in one camera (review finding U3 of pull request #201; test `test_calibration_review_b.py`);
- a frame with exactly the same pixels as the frame before it is not a new frame (some modes of the cameras repeat a frame); a real sensor always has some noise;
- the two latest frames are 0.15 s apart or less;
- the board moved (more than 15 px, or it left the view of a camera) since the last picture;
- the picture is not a copy of an earlier picture (`check_picture`).

### 5.4 The picture folder

The app and the capture command write the pictures into a new folder. The folder of the app is `<data root>\calibrations\board-pictures\<UTC time>`:

    <folder>\
        pair_0001_a.png, pair_0001_b.png     one picture: camera A and camera B
        pair_0002_a.png                      a picture of camera A only
        capture.json                         board, rotation, optics, camera settings, identity, times
        camera_calibration_<id>.json         the result (section 8); <id> is its calibration_id

The names are `<name>_a.<extension>` and `<name>_b.<extension>` (PNG, JPEG, BMP or TIFF, 8-bit grey). The `solve` command reads any folder with these names. Thus pictures from another program can also be used. Without `capture.json`, give the board and the rotation with the options. All the pictures of one camera must have one size; the error names the two files. A 16-bit picture is read as its 8 high bits: a picture with 10 or 12 significant bits is then almost black, and the command gives a hint (convert it to 8-bit with the full range). An empty file or a file that is not an image is an error with the file name.

The result file has the identifier in its name: a second calculation of the same folder (for example with `--exclude`) gives a second file and does not replace the first one. A program that reads the result of a folder (`read_calibration(folder)`) reads the one result file of the folder; with two or more it stops and asks for the file.

The command checks `capture.json`: the rotation of each camera must be 0 or 180, and the board numbers must be complete and valid. Else it stops with exit status 1 and the reason.

**The identity of the cameras (issue #422).** `capture.json` has the field `devices`: `{"a": ..., "b": ...}`, the identity of each camera that the camera layer reports, or `null` for a camera without an identity. An identity is `{"kind", "value", "name"}`. The kind `usb-serial` is the USB serial number: it stays with the camera. The kind `usb-path` is the USB path of a camera without a serial number: it stays with the USB port. `solve` (the command and the page "Camera calibration") copies `devices` into the result. Pictures without this information (from another program, or an old `capture.json`) give a result with `null` for each camera and the warning `no_camera_identity`. A field that is not valid is an error with the reason.

### 5.5 The pictures with the strobe, in the app

This is the procedure for the camera calibration (owner decision, issue #528). It is the page "Camera calibration" of the page `Setup` ([capture app design](capture-app-design.md), section 10.1, issue #637). The core does the work (`flopshot.core.board_capture`), the page only shows it. No continuous lamp is necessary.

**Conditions.** A session with the two cameras in stream mode, firmware 0.8.0 or later, and a normal arm with the ball gate: the user pushes the Ready key with the tee watch on, or the start of the step arms (issue #614, owner decision of 30 December 2026; the command `ArmAndStartBoardCapture`, issue #638). The button "Start the pictures: this arms the strobe" does the second one: the user does not push R, and a tee zone is not necessary. The core starts the pictures when the light of the watch flashes is on. If it is not on after 20 s, or if a camera or the link is lost before, the pictures do not start, the app stops the strobe of the step, and the page tells the reason. The cycle itself never arms and never extends the arm time. The user gives the file of the board, and the app keeps it with the measured sizes for the next time: the page does not start without it, because a wrong board gives a wrong scale or no detection.

**The cycle.** No key is necessary for a pose. The display shows one large word, the time that is left, and the picture that the app kept of each camera.

| Word | Time | What occurs |
| --- | --- | --- |
| GO TO THE UNIT | 10 s, one time | The user takes the board. In the mode "When the board is in the box and still", the first bursts come at the end of this time if the board is still. The word is then HOLD STILL, with the same count. |
| HOLD STILL | 1.5 s, then the two bursts (approximately 0.6 s) | Two bursts, approximately 0.3 s apart. Each one is a calibration frame (`calframes 1`) with 4 flashes of 40 us, 450 us apart. |
| MOVE | The remaining time of the pose, 1.5 s or more | The result of the pose (GOOD or NOT USED, with the reason), the two pictures, the count of the good poses, and what is missing (section 4.3). |
| WAIT | 4 s, or until the limit has room | The firmware refused a sequence because of its limit, or the count of the app shows that it would refuse it. The cycle continues by itself. |
| PAUSED | Until the user continues | The strobe is not armed any more (Stop, a fault, the end of the arm time), or 5 poses one after the other gave no burst with the pictures of the two cameras (also when frames of a camera were there), or the settings of the burst are not correct. The app keeps each good picture. The text tells the reason, or that the arm state in the top bar tells if the strobe is armed: look at it before you go to the unit. A pause ends an arm that the start of the step made: "Continue" then arms again. |
| CALCULATING | Some seconds | The calculation of this document. |
| DONE, NO RESULT | | The result with its errors, or the reasons of the refusal. The strobe of the step is off: the app sent `stop` when the calculation started. An arm of the tee watcher from before the click is still on: push Stop (Esc). |

- One pose takes 8 s (the user can select 8 s to 30 s) and has two sequences. Thus there are at most 16 sequences in 60 s, the limit of the firmware (rule R14). An arm time of 300 s is sufficient for approximately 35 poses.
- **The settings of the burst.** The app sets `cal_flash_count` 4 and `cal_flash_period_us` 450 when the cycle starts. It does not change `cal_flash_width_us`. It sets the values of the session again when the cycle does not run any more: a pause, a stop, a fault, the calculation, the end, and the end of the session. If the link is lost, the values go back after the next connection; if a `set` fails, the app tells it and tries again each 5 s. A restart of the controller clears the values, and the app sends those of the session. Only an app that ends without its normal end (a crash) can leave the values in the controller, until the next restart of the controller. A session calibration does not start while the controller did not confirm the values of the session: the text asks the user to try again after some seconds. The app examines the flash times of each `calframe` record: if they are not those of the burst, the cycle pauses.
- While the cycle runs, the core also gives a live view (issue #558): the pictures in the light of the watch flashes with the place, the distance and the tilt of the board, at most 5 times each second, and the state of the coverage of each camera after each pose. The live view does not decide if a picture is good. In the mode by the time, it changes no flash and no time of the cycle. The page "Camera calibration" shows it during the pictures (issue #665), as a mirror, because the user stands in front of the unit. Its texts about the place of the board tell the left and the right of the user; a text about the position of the cameras does not change. The format is in the [capture app design](capture-app-design.md), section 10.2.
- **The automatic picture** (issue #558). `StartBoardCapture(trigger="still")` takes the picture when the board is in a target and almost still, and not by the clock. The page "Camera calibration" uses it when "Take each picture" is "When the board is in the box and still" (the selection when the app starts). The other selection is "By the time". The core selects the target from what is missing (section 4.3): the empty parts of the picture of a camera, a tilt, a distance, or another pair. The user has 20 s for a pose; then the clock takes a picture. A board that is still for 3 s at another place counts too if it gives a new pair; the page tells this before the click and during the pictures. The highest rate is 8 poses in 60 s (rule R14). A synthetic user who followed the targets needed 20 poses for the 20 pairs, the smallest possible number, if the user was exact, and also in each of 120 runs with a user who was not exact (0.25, 0.5, 1 and 1.5 times 15 px, 3 % of the distance and 3 degrees, 30 runs each). The number depends on the user: a user who does not follow the target, or a camera that does not find the board, needs more poses. A good plan by the time needs 20 to 22. This was not done with a real board. The rules and the data are in the [capture app design](capture-app-design.md), section 10.2.
- `SetBoardPoseTime` changes the time of a pose while the pictures run by the time (8 s to 30 s). The page sends it from the buttons "-" and "+".
- The cycle stops when the guidance says enough, or at 40 pictures. It also stops when the trial calculation refuses the pictures only because of the distance between the cameras (`baseline`): more pictures do not correct it. The result then shows the measured distance (issue #658). The user can also push "Calculate now".
- After a result that is refused, and after a pause, "Continue with these pictures" adds pictures to the same folder. The page shows the mode that it uses above the button. The cycle does not continue when the rotation or the identity of a camera changed.
- "Continue with these pictures" and "Calculate now" use the sizes of the board that are on the page at that time, for all the pictures until now: the corners in a picture do not depend on the sizes. The app writes the new sizes into `capture.json` and tells them. Thus the user can correct the size of the squares after a refusal (`baseline`). A board with another number of squares or another dictionary is refused.
- **The camera spacing** (issue #658). The field "Camera spacing (mm)" on the page has the expected distance between the cameras of the unit: 250 mm (default), or for example 350 mm for enclosure version 2. The range is 100 mm to 600 mm. The app keeps it between the sessions; another board does not change it. The trial calculation of the guidance, "Continue with these pictures", "Calculate now" and the calculation from a folder use the value of that time, for all the pictures.
- **The measured camera spacing.** After a calculation, the page shows the measured distance if it is not equal to the field, and the button "Use ... mm" puts it into the field. After a refusal, "Calculate now" then calculates again with the same pictures. The button is there after a good result and after a refusal with only the reason `baseline`; with another reason, the number is not reliable. The button goes away when the user changes the board or its sizes: the measured distance is only for the sizes of that calculation. The app never changes the field by itself: a wrong size of the board gives the same difference (section 6.3). Thus the user first makes sure that the sizes of the board are correct.
- The ball gate stays closed during the focus step, the cycle and a pause. The calculation starts without a key, when the user is still at the unit. Thus the gate also stays closed during the calculation and after the result, until the user ends the procedure (the button "End", or a way out of the page after a good result), makes a new arm, or starts a session calibration (which keeps the gate closed itself). The presence check of the fixture and the movement check do not use the images of this time. The detector of the ball does not run during the focus step and the cycle. It operates again in a pause, during the calculation and while the result shows (owner decision of 1 January 2027, issue #675; [capture app design](capture-app-design.md), section 7.3). Thus the gate can open at once when this time ends, if the ball is still on the tee. The new arm must have the ball gate: an arm of the tee watcher, or an arm for the setup light. An arm that gets a `stop` does not count. In all of this time, the app arms only with the ball gate: without a tee zone or with the tee watcher off, it refuses the Ready key and tells the reason, and it stops an arm that has no ball gate (issue #605). This rule ends together with the closed gate. Thus after a new arm with the ball gate during the calculation or the result, the app also arms without the ball gate, while the page still shows the result.
- Esc sends `stop`, as in each window: the cycle pauses and keeps the pictures, and the page stays. When the user leaves the page while the cycle runs, the cycle ends, and the pictures stay only in their folder. When the user leaves the page in a pause or after a refused result, the app keeps the pictures until the end of the session, and the strobe is off: when the user comes back, "Continue with these pictures" adds more. "End without a result" drops them. While the app keeps the pictures of a pause, the ball gate stays closed, and R, the focus step and the session calibration are not possible: the user pushes "End without a result" first. A calculation that runs goes to its end, and its result is on the page when the user comes back.

**The picture of a pose** (`flopshot.calibration.flash_pictures`). The app finds the lit stream frames with the same measure as for the session calibration ([calibration fixture specification](calibration-fixture-spec.md)). Issue #541 has the measurements of this part.

- **One burst.** The 4 flashes of a burst are inside 1.39 ms. The cameras run free (a frame each 8.0 ms to 8.3 ms), thus a burst is in one frame of a camera, or in two consecutive frames. Measured with the real cameras: 13 of 16 bursts in one frame, and in 1 of 32 cases a camera gave no lit frame. The picture is the sum of these frames, at most 255 for each pixel. All the light of the two pictures of a pose is thus inside the same 1.39 ms, and the movement of a board in the hand has no effect on the pair.
- **The same burst.** The two pictures of a pose are always from the same burst. A burst that has no picture of one of the cameras is not used. If no burst of the pose has the two pictures, the pose is refused, and the text names the camera. A picture of only one camera is possible only when the other camera has a picture of the same burst that does not show the board.
- **The frame of the burst.** The tee watch gives a flash each 105 ms, and 51 ms or more before and after the flashes of a burst (controller link, section 11.3). The arrival time does not tell which frame has the burst. Measured with the real cameras on a computer with a processor load of 97 % to 100 %: the frame of the burst came 37 ms to 67 ms after the first flash, the frame of the next watch flash 91 ms to 99 ms after it, and in 11 of 32 cases no frame of the burst came in the first 100 ms. Thus the core gives all the lit frames from the camera trigger to 200 ms after the last flash, and the light tells which one is the burst:
  - The unit is the light of a watch flash in the same scene: the brightest frame of the camera with the light of a watch flash, from the half second before the first burst of the pose. The user holds the board still at that time, and no burst is possible.
  - **The pixels that tell the light** (issues #616 and #679, `burst_light`). The grey levels of the camera are not proportional to the light: a bright pixel gets less for each flash. The mean level of a complete frame is thus not a measure: with a board near the cameras, a complete burst had only 1.9 to 2.1 times the mean level of the watch frame. But a pixel with the same light always gets the same level. Thus only the pixels count that have 8 to 40 grey levels in the watch frame: they have room for four flashes, and they are above the black limit of the camera. Three ratios are made, and the smallest one counts: the mean and the median of the pixels compared in the sequence of their level (the darkest with the darkest), and the median of the pixels compared at their place. With a board that does not move, the three are almost equal. A board that moves nearer after the watch frame is larger and brighter in the picture, and this makes the ratio larger. Calculated with the measured levels of the camera: half of a burst stays below the limit up to 10 % nearer in all the scenes of the tests, and at 15 % nearer it can pass. Measured with the 315 saved frames of 75 bursts (30 December 2026, mean level of the watch frame 8 to 42; the number of the flashes comes from the ratios, which make clear groups):

    | Light in the frame | Ratio of the mean levels | Ratio of the pixels of 8 to 40 |
    | --- | --- | --- |
    | Complete burst | 2.44 to 4.58 | 3.2 to 4.1 |
    | Three flashes | 2.27 to 3.26 | 3.0 to 3.1 |
    | Half of a burst | 1.60 to 2.18 | 2.0 to 2.2 |
    | The sum of the two halves | 3.3 to 4.2 | 4.1 to 4.3 |
    | The next watch flash | 1.00 or less | 1.00 or less |

  - The brightest frame of the window, together with its lit neighbour (the next or the previous sequence number), is the burst if it has 2.6 times the light of the watch flash or more. This limit is the same at each level. One watch flash has 1 time this light, and two of them have 2 times if the board does not move. A frame with 4.3 times this light or more has all the flashes and gets no neighbour: the sequence numbers count only the frames that arrived, thus on a busy computer the neighbour can be the frame of a watch flash.
  - If less than 2 % of the pixels have 8 to 40 grey levels in the watch frame, the ratio of the mean levels counts, without the pixels at the limit (250 or more). Its limit (`burst_min`) is 2.6 if the mean level of the watch frame is 20 or less, 2.2 if it is 30 or more, and linear between them.
  - **The refused bursts of 1 January 2027.** With the rule of before (the ratio of the mean levels), the app refused 28 bursts with the board near the cameras. In the same poses, the readers of the cameras counted 22 lost frames, none of them read too late by the app.
    - 4 bursts of camera A (ratio 1.90 to 2.09, watch level 46 to 59) came before the first lost frame of this camera. They were complete. The rule of now uses such a burst (calculated with the measured levels of the camera, not tried on the real unit).
    - 8 bursts of camera A had the ratio 0.99 to 1.21. A watch flash has 0.99 times the light of the one before it: the frame of the burst was lost, and the picture showed only a watch flash. No rule can use them.
    - The other 16 had the ratio 1.46 to 2.14, and the count of the lost frames agrees with them: the frames had a part of the burst. The pictures were not kept, thus it is not known which of them had three flashes. Such a burst is used now.
  - **The limits of this rule.**
    - Two frames with a watch flash have 2.0 times the light only if the board does not move. If it moves nearer after the watch frame, two neighbour frames with a watch flash pass when each one has 1.3 times the light of the watch frame or more. They are neighbours only if all the frames between two watch flashes were lost without a sign from the reader.
    - A part of a burst can pass together with its neighbour, if that is the frame of a watch flash: a half (2.0 to 2.2) and a watch flash have more than 2.6 times the light. This too is possible only if frames were lost without a sign.
  - If one of the two frames of a divided burst is lost, the other one is a good picture if it has the necessary light: three of the four flashes have it, two do not. With a board in approximately 90 % of the picture, three flashes do not have it.
  - The light of the two bursts of a pose in one camera must agree: a picture with less than half of the light of the other one is not a complete burst. The same applies to a picture whose ratio is less than 0.68 of the ratio of the other one.
  - Without a frame of a watch flash before the burst, the app cannot tell the difference, and the camera has no picture of this pose.
  - **Room light.** The rule assumes that the light of the room is much less than one watch flash (the dark frames had 0.0 grey levels with the 850 nm filters). More room light makes the rule more strict: from approximately 1.3 times the light of a watch flash, the app refuses a burst that is in one frame (calculated, for grey levels that are proportional to the light). It does not make a picture of a watch flash if the board does not move.
  - **A refused burst.** The text of the camera is "the camera lost the frame of the burst" if its reader counted a lost frame between the first flash and 50 ms after the last one, else "no picture with the complete light of the burst". A lost frame does not change the rule. If the pictures pause because of it, the text of the pause also tells the probable causes (lost camera frames because the board is very near the cameras or the computer is busy, a board that moved away between the watch flash and the burst, much room light) and what to do: hold the board still and a little farther away, close other programs, use less room light, then push "Continue with these pictures". If the reader of a camera counted a lost frame, the text tells this as the cause, and only the two remedies for it (farther away, close other programs). The log file has one line for each burst that a camera refuses because of its light, and for each burst that the app uses: the camera, the burst of the pose, the level of the watch frame, the level of the picture (one frame, or the sum of two), the ratio, the limit and the lost frames. Two kinds of line are different: if the light of the two bursts of a pose does not agree, the line has only the levels of the two pictures; if each lit frame is from before the first flash of the burst, the line tells this and has no number.
- **Movement.** The display tells the median movement of the corners between the two bursts of the pose, in px. It is information and does not refuse the pose: the light of a pair is inside 1.39 ms, and the bursts are approximately 0.3 s apart. The movement value does not see a turn of the board in its plane. If only one burst shows the board in a camera, the movement is not known; the display and the result text tell the number of these pictures ("Movement not known"). `capture.json` has the movement of each picture (`movement_px`, `null` if it is not known). The second burst is a spare for a lost frame.
- **Too bright.** With 4 flashes, the white of the board was near the largest grey level at 0.57 m (largest pixel 250). The app does not change the number of the flashes. A picture that is too bright (section 5.1) is refused with "too bright (too near)": hold the board farther away, or tilt it.
- `capture.json` has the field `burst`: `count`, `period_us` and `width_us` of its flashes, and `for_each_pose` (the bursts of one pose). Pictures from before issue #541 do not have it: the light of their two pictures can be up to 10.5 ms apart.
- A pose with the board in only one camera is kept, but it is not a pair. A copy of an earlier pose is not kept (`check_picture`).
- **A bad picture.** One picture with a large error (reason code `outlier`, section 6.1) refuses the complete calibration, and more pictures do not repair it. The app takes the picture with the largest error out and calculates again, for at most 3 pictures of one capture. After that, one more bad picture refuses each calculation, and the text tells the user to start again. The app moves the files into the folder `not-used`, writes them in `not_used` of `capture.json`, and names them in the result text. The calculation of a folder on the page and the command `solve` do not do this: use `--exclude`.
- The stream frames are MJPG, not YUY2 as in section 5.2. The effect of the JPEG compression on the corners of a real board is not measured. The RMS error of the first real calibration shows it.

**The result** is the result of `flopshot-calibrate solve FOLDER --store` (one function, `solve_picture_folder`): a result that is not refused goes into the store, it becomes the active camera calibration, and the session uses it immediately. Do a new session calibration after it.

**The focus step (optional).** It is the page "Focus of the lenses" of the page `Setup` ([capture app design](capture-app-design.md), section 10.1, issue #630). One button starts the step and arms the strobe; you do not push R, and a tee zone is not necessary. The page shows for each camera the picture, a large sharpness number, the best value until now with a bar, and BETTER or WORSE. It uses the board and its measured sizes that you gave on the page "Camera calibration": the app keeps them. The light is that of the watch flashes (approximately 10 each second); the step starts no flash itself (it only closes an open ball gate). When the board is found, the number is the sharpness of the board of section 5.1, times 1000 (`flopshot.calibration.lens_focus`): the light does not change it. Else it is the focus value of the centre of the picture, which changes with the light. The text below the bar tells which one it is: "board found", or "NO BOARD FOUND: value of the picture centre". The two numbers are not comparable: each one has its own last values, its own best value and its own BETTER or WORSE. In weak light the app finds the board in some pictures only, and the number then changes between the two. There is no time limit, except the arm time. The step ends with "The focus is set" or when you leave the page. Then do the pictures of the board on the page "Camera calibration". A new focus makes each earlier camera calibration not valid.

**From a script.** Send the commands `SetFocusStep`, `ArmForCalibration` (it arms the strobe), `StartBoardCapture` (or `ArmAndStartBoardCapture`, which arms the strobe and starts the pictures at the light, issue #638) and `EndBoardCapture` (`flopshot.core.commands`) to the app, and read the events `BoardCaptureEvent` and `FocusEvent` (`flopshot.core.outputs`). `tests/test_board_capture_e2e.py` is an example with the simulated controller.

## 6. Limits and quality numbers

The vision design gives no limit for the camera calibration (open item 7 of the [vision design](vision-design.md), section 14). These are first values proposed by this task (decisions for the owner). They are in `CalibrationSettings` and `DetectSettings`.

### 6.1 Limits

| Rule | Limit | Result | Reason for the value |
| --- | --- | --- | --- |
| Effect of the uncertainty on the shots (section 7) | 2 standard deviations. Target: speed 0.1 %, VLA 0.1°, HLA 0.1°. Limit: 0.3 %, 0.3°, 0.3° (owner decision, issue #679) | warning above the target (the result is stored and used), refused above the limit | The measured limits are 0.5 % (speed), 0.25° (VLA) and 0.6° (HLA) (one standard deviation). The calibration is a bias of all the shots; 0.1 % and 0.1° are small parts of these limits, and the same value as the detector bias limit of AC2 (0.1 %). |
| Pictures of each camera | 12 or more | refused | Fewer pictures give an uncertain distortion. |
| Pairs | 8 or more, with 8 common corners or more | refused | The position of camera B. |
| Coverage | 70 % or more of the required cells of a grid of 8 x 5 over the image, and the four corner cells of the required part. Without a camera height all the cells are required; else see below the table | refused | The distortion is largest at the corners; the ball path crosses the full width of the image. |
| Tilt | 3 pictures with a tilt of 20° or more; a tilt of 15° or more about each axis | refused | Without tilt the focal length is not known. |
| Reprojection error of a camera (RMS) | warning above 0.3 px, refused above 0.5 px | warning / refused | The detection gives 0.14 px RMS (0.1 px in x and in y). 0.5 px means a wrong model or wrong detections. The wrong corners (section 2.2) are not in this number. |
| Wrong corners of a camera (section 2.2) | warning above 5 % of its corners, refused above 15 % | warning / refused | The real pictures of 1 January 2027 had 2.7 %. First values. |
| Print of the board (section 6.4) | one corner more than 0.3 mm from its place, the other corners more than 0.15 mm (RMS), or more than 0.5 mm out of a plane | warning (`board_print`), the result is corrected | The real board: 1.0 mm (a fault of the print), 0.05 mm and 0.09 mm. First values. |
| Shape of the board (section 6.4) | the change of the shot values by the shape: warning above 0.5 times the budget, refused above 5 times the budget | warning / refused (`bend` or `board_places`) | The budget of this table (0.1 %, 0.1°). The tool corrects a smooth error; the refusal limit keeps the part that the correction cannot model small. |
| Difference between the scale of the board along its rows and along its columns (section 6.4) | warning above 0.15 %, refused above 0.4 % | warning / refused (`board_scale_direction`) | The speed error is up to approximately 0.8 times the difference: 0.12 % and 0.32 %. A correct synthetic board gives up to 0.10 %, the real board 0.01 %. First values. |
| Orientation | camera B turned by more than 90° about its optical axis relative to camera A, or camera B on the -x side of camera A | refused | The analysis expects upright images and camera B toward the target ([vision frames](vision-frames.md), sections 4.4 and 14). A camera image turned by 180° or mirrored, or cameras A and B exchanged. |
| Copies | a picture with the same pose of the board as an earlier picture | warning, the copy is not used | Section 2, step 3. |
| An error of OpenCV in a step | - | refused (`failed`), the step is named | For example corners that do not give a pose. |
| Epipolar error of the pairs (RMS) | warning above 0.3 px, refused above 0.5 px | warning / refused | Pairs that were not taken at the same time, or wrong detections. The text tells which one: the tool also calculates with separate poses for each camera. If the median error is then less than 0.67 times as large, each camera alone agrees with the board, and the text names a movement between the two pictures. Else it does not. |
| One picture | more than one third of its corners are wrong, or RMS more than 3 times the median of the pictures and more than 0.3 px | refused, the picture is named | A glare or a hand over a large part of the board, or a pair that was not taken at the same time. Remove it (`--exclude`) and calculate again. |
| Edge against centre | RMS at the edge more than 2 times the RMS at the centre and more than 0.3 px | warning | The lens model does not fit (section 2.1). |
| Baseline against the expected value (250 mm, or the camera spacing that the user gives) | warning above 1 %, refused above 2 % | warning / refused | A wrong square size of the board. The refusal limit is the tolerance of the camera bar (section 6.3). |
| Distance range | less than 0.25 m for a camera | warning | All the boards at 0.6 m from the camera that they face give 0.18 m (the other camera sees them nearer or farther); the plan of section 4.1 gives 0.4 m. |
| Optics | provisional | warning | Owner decision 1. |

**The cells that a board can reach** (`flopshot.calibration.reach`, issue #679). The cameras look level, near the mat. The lowest corners of a board that stands on the mat are one square and the white border above the mat (`board_margin_m`): 31 mm for the board of the bench (24 mm and 7 mm), 23 mm for the default board (18 mm and 5 mm). Near the unit these corners are still above the bottom of the image. With the setting `camera_height_m` (the height of the cameras above the mat, 0.040 m to 0.500 m; `--camera-height-mm`), a cell is not required when its top row is below `centre row + nominal focal length * (camera height - margin) / 0.40 m - 85 px`. The 85 px (`REACH_MARGIN_PX`, issue #693, first value) are for the real lens: its centre was up to 48 px above the centre of the image, its distortion moves a point near the lower corners up by 20 px to 25 px, and a target needs 12 px in the cell. Without them, the rule asked the unit of enclosure version 2 (height 0.120 m) for the bottom row, and a board on the mat did not get it: the pictures had no end, and the calculation refused them. 0.40 m is the smallest distance of a usual target of the app (section 4.1). The user can hold the board at 0.30 m to get low cells, but the rule does not ask for cells that only a board nearer than 0.40 m gets. The rule uses the nominal lens (1333.3 px, the principal point at the centre of the image, row 399.5), not the solved lens. Thus the region is known before the pictures, and the guidance and the calculation use the same region (`coverage_cells`). Example, the unit of 1 January 2027: height 0.094 m, margin 0.031 m: the limit is row 524.5, and the bottom row of cells (from row 640) is not required. Enclosure version 2: height 0.120 m, the same board: row 611.2, thus also not required. From a height of 0.129 m with this board (0.121 m with the default board) the bottom row is required. The targets for it are then nearer than 0.55 m (`reach_distance_m`). **Enter the height.** Without it, all the cells are required, and a board on the mat does not get the lowest ones. `coverage_fraction` is the part of the required cells that have corners. The corners of the required part are the left and the right cell of its first row and of its lowest row (`corner_cells`): in the example, of the row from 480 to 640. The distortion is not measured in the cells without corners. A ball there has a larger error than `budget_sigma` tells.

The proposed limits of the error against the truth for the synthetic tests (section 9) come from the same budget.

### 6.2 Quality numbers

The result file has these numbers (section 8):

- **Reprojection error** (`rms_px`, `max_px` of each camera): the distance between a detected corner and the corner that the calibration projects, without the wrong corners (section 2.2). Also near the centre and near the edge of the image (`rms_inner_px`, `rms_outer_px`: the edge is more than 60 % of the half diagonal from the centre), and for each picture (`pictures`).
- **Epipolar error** (`epipolar_rms_px`, `epipolar_max_px`): the distance of a corner of camera B from the line that its corner in camera A gives, in pixels of the image without distortion. Without the wrong corners. It tests the position of camera B. The analysis makes pairs of ball images with a limit of 2 px ([vision design](vision-design.md), section 8, step 7).
- **Coverage** (`coverage`, `coverage_fraction`): the number of corners in each cell of the grid of 8 x 5, and the part of the required cells that have corners (section 6.1).
- **Distance and tilt** of the board in each picture.
- **Standard deviations** of the solver (`sigma` of each camera: fx, fy, cx, cy and the distortion), and of the jackknife (`sigma` of `stereo`: the baseline, the position and the rotation of camera B).
- **Effect on the shots** (`budget_sigma`, section 7).
- **Baseline check** (`baseline_check`): the calibrated baseline against the expected value.
- **Shape of the board** (`capture.board_shape`, section 6.4): `bend_mm` (the corners out of their best plane, highest minus lowest) and `bend_sigma_mm`, `sag_x_mm` and `sag_y_mm` (the centre line of the squares relative to the two edges, along the rows and along the columns; positive is away from the cameras), `twist_mm`, `direction_pct` (the scale along the rows against the scale along the columns, percent; negative: the squares are too short along the rows), and `effect_speed_pct`, `effect_vla_deg`, `effect_hla_deg`: the change of the shot values by the shape (a calculation with a flat board against the corrected calculation). `print_rms_mm`, `print_max_mm`, `print_max_row`, `print_max_col`: the corners in the plane of the board against the board numbers (the RMS without the corners that have a fault, the largest distance, and the row and the column of this corner from the top left). `corner_offsets_mm`: x, y and z of each corner (mm), in the order of the identifiers.
- **Wrong corners** (`capture.wrong_corners`, section 2.2): `count`, `corners` (all the corners) and `pictures` (the number for each picture and camera).
- **Pictures not used**: `rejected` of a picture is a code of the detection (section 5.1), `"excluded"` (`--exclude`) or `"copy"` (section 2, step 3).

### 6.3 The scale and a wrong square size

The scale of the calibration (the baseline, the distances) comes only from the square size of the board. A board that is 10 % smaller than its numbers gives the same lenses, the same errors, and a baseline that is 10 % too long. The tool cannot find this from the pictures. It finds it only with the mechanical baseline (the field "Camera spacing" of the app, or `--baseline-mm`; default 250 mm, [vision design](vision-design.md), section 9.11): a difference of more than 2 % is refused, more than 1 % gives a warning. Test `test_a_wrong_square_size_is_found_by_the_baseline_only`.

The refusal limit is the tolerance of the mechanical baseline. The documents give no measured tolerance of the camera bar. The printed bar of revision 2 gave a calibrated baseline of 245.4 mm ([enclosure](../../hardware/enclosure/README.md), section "Measured arrangement"). This is 1.8 % less than 250 mm: a correct calibration of this unit gives the warning, and a small additional error gives the refusal (issue #541). Such a unit can use its measured value: the button "Use ... mm" of the page (section 5.5), or the option `--baseline-mm` of the command. Do this only after a careful measurement of the board. From then on, the check compares with the real unit, and it finds a wrong board better. If the board was wrong, the check no longer finds this error. The estimate of this tool (first value, decision for the owner):

| Part of the tolerance | Value | Effect on the baseline |
| --- | --- | --- |
| Shrinkage of the printed bar (PLA or PETG, 0.2 % to 0.5 %, not compensated) | 0.5 mm to 1.25 mm over 250 mm | up to 0.5 % |
| Position of the optical centre along the optical axis: a first value, 10 mm in front of the camera board (open item O8 of the study); assumed ±5 mm | with the turn of 11.8° of each camera, the baseline changes by 2 sin(11.8°) = 0.41 times the error | up to 0.8 % |
| The lens on the camera board, the holes and the screws | approximately ±0.5 mm | up to 0.2 % |
| Sum (worst case) | | 1.5 % |

Thus a refusal at 2 % does not refuse a correct board on a bar inside its tolerance, and it refuses a wrong square size of more than 2 %. A warning at 1 % asks the user to measure the board and the bar.

**A scale error smaller than 2 % is not found by this tool, and it is not in `budget_sigma` (section 7).** A scale error goes fully into the ball speed: 1 % of scale is 1 % of speed, 10 times the budget of 0.1 %. The scale check of the fixture solver ([calibration fixture specification](calibration-fixture-spec.md), section 14; task V3-T4) must find it in each session. Measure the board (section 3.2).

**A mean scale error of the board cannot be found from the pictures**, also when it is not an equal shrinkage. Example: a flat board with a gap of 0.5 mm in its middle (the right half of the corners 0.5 mm too far to the right) gave a speed error of 0.35 % and an uncertainty of 0.045 %. The rule `board_print` does not find it: its first limits (0.15 mm RMS, 0.3 mm for one corner) are high compared with the limit of 0.3 % for the speed. This example gets only the warning `board_scale_direction` (section 6.4), because the gap is in one direction. An equal shrinkage of 0.3 % in the two directions gave a speed error of 0.29 % and no reason. Thus a result without `board_print` is not a proof of a correct scale.

### 6.4 The shape of the board

A real board is not exactly as its numbers: it is bent, and a print has small errors of the places of its corners. The common solution (section 2, step 5) has the shape of the board as unknowns. One shape for the two cameras and all the pictures: it is one board. The setting `board_shape`:

- `"corners"` (default): the bend and the place of each corner in the plane of the board.
- `"quadratic"`: the bend only.
- `"flat"`: the board numbers as they are.

**The bend.** Each corner gets a height `z = c1 u² + c2 v² + c3 u v` over the board plane (`u` and `v` go from -1 to 1 over the squares; a constant and a tilt are a pose of the board, not a bend).

**The places in the plane.** Each corner gets an offset in x and in y, with a prior of 0.1 mm for a square of 24 mm (`1/240` of the square side). The offsets together contain no movement, no turn and no common scale: the scale comes only from the board numbers (section 6.3). A corner with an offset of more than 0.3 mm for a square of 24 mm has a fault of the print and does not count for this rule. Without this exception, the fault of 1 mm of the real board changed the scale by 0.07 %.

The real board of 1 January 2027: the first corner (row 1, column 1) is 1.0 mm from its place (a fault of the print), the other corners 0.05 mm (RMS), and the board is 0.09 mm out of a plane. The two halves of the pictures gave the same offsets in the plane (correlation 0.91 in x and 0.97 in y).

**The effect of the bend is small now.** A pair fixes the lenses better than the pictures of one camera. Synthetic boards (24 pairs, noise 0.1 px): with the board numbers as they are (`"flat"`) the speed error stays less than 0.05 % for a sag of 0.2 mm, 0.5 mm and 1 mm. Before issue #679 it was 0.11 %, 0.27 % and 0.49 %. With the shape the errors are less than 0.05 % and 0.05°, and the measured sag is correct to 0.04 mm (test `test_a_bent_board_is_corrected_and_reported`).

**The rules.** The warning `board_print` tells how far the board is from its numbers (section 6.1). The rule about the shape uses the effect of the complete shape (the bend and the places in the plane) on the shot values (`effect_speed_pct` and the angles): a warning above 0.5 times the budget, a refusal above 5 times. Then the tool calculates one more time with the bend only. This divides the effect into the part of the bend and the part of the places. The reason is `bend` (make the board flatter), or `board_places` when more than one half comes from the places (examine the print and measure the squares).

**A board that is smaller than its numbers** in the two directions changes only the scale (section 6.3): no calculation finds it from the pictures.

**A board that is smaller in one direction** gives a sign. The pixels of the cameras are square, thus `fx` and `fy` are equal. When the board is upright in all the pictures, a large part of the difference goes into `fx / fy` of the two cameras, and the other part into the places of the corners. When the board is turned by 90° in some of the pictures, all of it goes into the places. `direction_pct` is the sum of the two parts. The part of the lenses is the smaller of the two values of `fx / fy - 1`, and 0 when they have different signs. Synthetic boards (24 pairs, noise 0.15 px; the truth lenses have `fx / fy` 0.12 % and 0.07 % below 1):

| Scale along the rows, along the columns | Pictures | `direction_pct` | Speed error | Result |
| --- | --- | --- | --- | --- |
| 0.997, 1 | upright | -0.37 % | 0.24 % | warning |
| 0.995, 1 | upright | -0.56 % | 0.41 % | refused |
| 0.99, 1 | upright | -1.06 % | 0.82 % | refused |
| 0.99, 1 | each second pair of pictures turned by 90° | -1.01 % | 0.61 % | refused |

The pictures tell the difference, but not which direction is wrong. Thus the calculation does not correct the speed, also not with turned pictures: the mean scale stays wrong. Measure the squares along the rows and along the columns. For a difference that gives only the warning, enter the mean of the two as the square size and turn the board by 90° in some of the pictures: then the speed error of the example 0.997 is less than 0.05 %. The warning stays, because the tool cannot examine the measurement. For a larger difference, print the board again with the scale of each direction corrected. The pictures of 1 January 2027 gave 0.01 %: that board has no difference. When this rule applies, no reason tells that the result is corrected.

**The rule for the board stays**: make it flat to 0.1 mm or better (glue it to a flat, stiff plate), and examine the print for faults at the corners of the squares.

## 7. Effect on the shot values

`flopshot.calibration.budget` calculates the effect of a calibration error on a nominal shot:

- The ball moves along the baseline direction, 12° up, at 0.5 m, 0.6 m and 0.7 m from the cameras: 5 ball centres over 0.24 m.
- The tool projects the ball centres with one calibration (the reference) and triangulates them with the other.
- The angles are relative to the calibration fixture, as in a real session: the fixture solver measures the aim and the level with the same camera calibration as the shots ([vision design](vision-design.md), section 6.6). The nominal fixture has the four balls of the fixture definition ([calibration fixture specification](calibration-fixture-spec.md), section 5.1); a rigid fit gives its pose. Thus an error that turns the whole reconstruction (for example the principal point of camera A) does not change the angles.
- The speed error includes the scale error (the fixture fit does not correct the scale).

The result gives the largest error of the speed (percent), of the VLA and of the HLA (degrees) over the three distances. The tool uses it two times:

- For the uncertainty of a real calibration: the jackknife gives a calibration without each group of pictures; the spread of their effects gives `budget_sigma` (one standard deviation).
- In the tests: the effect of the difference between the result and the truth.

**What `budget_sigma` does not contain.** It is the random part of the calibration: the spread of the result over the pictures. It does not contain a bias that is the same in all the pictures:

- **The scale** (section 6.3): a wrong square size of less than 2 % is not refused and goes fully into the speed. The scale check of the fixture (task V3-T4) must find it.
- **The shape of the board** (section 6.4): the part of a real bend that the quadratic model does not take, and the mean scale of the board.
- **A bias of the lens model**: a real lens that the 5 coefficients do not fit (section 2.1).
- **A bias of the detection** that is the same in all the pictures (for example the corners of a real print at 850 nm).

Thus a result inside the budget of section 6.1 is not proof that the calibration error is inside it. The limits 0.1 % and 0.1° are a choice (section 6.1), not derived from the accuracy targets.

A first version of this tool took the angles relative to the camera frame of camera A, without the fixture. Then an error of 1 px of the principal point of camera A gave approximately 0.05° of HLA: a turn of the whole reconstruction that the fixture removes in a session. That method refused good calibrations.

## 8. The result file

`camera_calibration_<calibration_id>.json` (in the folder of the pictures; `<calibration_id>.json` in the calibration store), format `flopshot-camera-calibration`, version 1. The fields are in the [shot record format](shot-record-format.md), section 6.6. Rules:

- **Identifier.** `calibration_id` is `cam-` and the first 16 hexadecimal digits of the SHA-256 of the canonical JSON of the file without `calibration_id`. The same content gives the same identifier. A program that reads the file calculates it again: `read_calibration` refuses a changed file.
- **Rotation.** `rotation` gives the rotation of each camera (0 or 180) at the pictures. `camera_calibration(rotations=..., sizes=...)` raises `CalibrationMismatch` for frames with another rotation or another size. For the rotation 180 the lens values are those of the turned image: the principal point is at `(w - 1 - cx, h - 1 - cy)` and `p1`, `p2` change their sign (test `test_turned_images_give_the_turned_values_and_are_refused`).
- **Cameras.** `devices` gives the identity of camera A and of camera B at the pictures (section 5.4), or `null`. `camera_calibration(devices=...)` raises `CalibrationMismatch` for other cameras (the rules are in section 10.1). The field is optional and `format_version` stays 1: a file from before issue #422 has no such field, it is read, and it keeps its identifier. An older program reads a new file, verifies its identifier and ignores the field: it does not check the cameras. An older program that writes a new file again drops `devices`, and the identifier changes.
- **Optics.** `optics.state` is `"final"` or `"provisional"`, `optics.note` a text.
- **Refused results** are written too (the user can see the reasons). `camera_calibration()` refuses them.
- The tool writes the file with a temporary name, then a rename.

## 9. Synthetic tests

`flopshot.synth.camcal` makes synthetic sessions with a known truth:

- Truth lenses: a wide M12 lens for each camera (camera A: fx 1340.0 px, fy 1341.6 px, cx 646.3 px, cy 394.1 px, k1 -0.30, k2 0.12, p1 0.0006, p2 -0.0004, k3 -0.02; camera B: slightly different values).
- Rig: the arrangement of the owner (baseline 0.25 m, toed cameras, [vision design](vision-design.md), section 9.11), with 0.3° of pitch and -0.2° of roll of camera B.
- A plan of board poses (`board_poses`): the board centre in 9 parts of the image of each camera, at 0.36 m to 0.78 m, with tilts of 25°.
- Three ways to make the pictures: the exact corner positions with a noise of 0.1 px and only the corners in the image (fast, for the accuracy tests); the synthetic renderer (`rendered_pictures`, for the detection accuracy); a fast renderer (`FastBoardRenderer`, the truth lens with the distortion and noise, for the command and the capture tests).
- A bent board (`truth_pictures(..., sag_m=...)`, `bent_corner_points`: a cylinder over the width of the squares, the print keeps its length along the board) and a truth lens outside the model (`EquidistantLens`, the equidistant fisheye projection).

Main synthetic session (24 pairs, default board, corner noise 0.1 px, test `test_the_main_session_recovers_the_truth`):

| Parameter | Truth | Recovered | Error | Limit of the test |
| --- | --- | --- | --- | --- |
| A fx (px) | 1340.00 | 1340.05 | +0.05 | 2.0 |
| A fy (px) | 1341.60 | 1341.66 | +0.06 | 2.0 |
| A cx (px) | 646.30 | 646.09 | -0.21 | 2.5 |
| A cy (px) | 394.10 | 394.19 | +0.09 | 2.5 |
| A k1 | -0.30000 | -0.30067 | -0.00067 |  |
| A k3 | -0.02000 | -0.02824 | -0.00824 |  |
| B fx (px) | 1327.50 | 1327.40 | -0.10 | 2.0 |
| B cx (px) | 633.20 | 633.18 | -0.02 | 2.5 |
| B cy (px) | 405.70 | 405.56 | -0.14 | 2.5 |
| Baseline (mm) | 250.000 | 249.994 | -0.006 | 0.3 |
| Toe of B (°) | -23.537 | -23.529 | +0.008 | rotation 0.25 |
| Pitch of B (°) | 0.300 | 0.310 | +0.010 | rotation 0.25 |
| Roll of B (°) | -0.200 | -0.202 | -0.002 | rotation 0.25 |
| Speed of the nominal shot (%) | | | +0.001 | 0.05 |
| VLA (°) | | | -0.000 | 0.05 |
| HLA (°) | | | +0.002 | 0.05 |

RMS reprojection error 0.137 px (A) and 0.137 px (B); epipolar RMS 0.150 px; 2 standard deviations of the effect: speed 0.012 %, VLA 0.004°, HLA 0.009°; measured bend 0.012 mm (the board is flat). The tests also check that each error of fx, cx and cy is less than 4 standard deviations of the solver.

The limits of the tests: the shot values at half of the budget of section 6.1; the lens values at approximately 2 to 3 standard deviations of the solver with 24 pairs (the errors of cx and cy have a small effect on the shot values, because the fixture removes a turn). A second board (8 x 6 squares of 25 mm, `DICT_5X5_100`, legacy) passes the same limits of the shot values and of camera B; its smaller number of corners gives an error of cx of up to 3.6 px.

Other tests: the default model fits the lens (section 2.1); the refusals (too few pictures, the centre only, no tilt, one bad picture that is named, a wrong square size, pairs not taken at the same time, no pairs); the rotation 180; the file and its identifier; the guidance; the capture with test cameras; the command.

Tests of the review of pull request #201 (`test_calibration_solve_checks.py`): a bent board of 0.2 mm, 0.5 mm and 1 mm is corrected inside half of the budget, a flat board is not made worse by the correction (section 6.4); the equidistant lens (section 2.1); the reverse order of the pictures gives the same identifier; 12 pairs, each 3 times, give the uncertainty of the 12 pairs once (the copies are named and not used); 20 copies of one picture are refused without a false baseline reason; the edge of the image; all boards at one distance; corners on a diagonal (rejected `one_line`); an error of OpenCV (the refusal `failed`); a mirrored picture (`no_corners`); turned images (`orientation`); three steep boards of the plan `board_poses(60, seed=5)` (32° to 48° of tilt at 0.6 m to 0.9 m: corner error 0.37 px to 0.53 px RMS before the correction of the corner window, less than 0.25 px now).

Tests of issue #679 (`test_calibration_bundle.py`): one wrong corner of 4 px in each picture does not change the result; many wrong corners give a warning, then a refusal; a board with a bend, a different shrinkage in x and y and a fault of 1 mm gives the correct cameras; an equal shrinkage changes only the scale; a flat board gives the same result with each shape; the text of the epipolar rule; the cells that a board can reach.

With the plan of 60 pairs of the review (`board_poses(60, seed=5)`, `FastBoardRenderer`, full size) the outliers went from three pictures (0.38 px to 0.58 px against a median of 0.10 px) to one (`pair_0049`, camera B: one corner 2.25 px from the truth, the picture RMS 0.40 px against the truth). The remaining outlier was a real detection error of one corner; since issue #679 such a corner has almost no weight. The recommended tilt (20° to 45°, section 4.1) stays.

## 10. The command

    flopshot-calibrate board [--out FOLDER] [--px-per-mm 10] [--grip-mm 0] [--bed-mm 220 220]
                       [--no-label] [board options]
    flopshot-calibrate capture FOLDER [--rotation-a 0|180] [--rotation-b 0|180] [--camera-a ID]
                       [--camera-b ID] [--camera-stream-focus auto|manual] [--max-pictures 40]
                       [--seconds S] [--no-frame-seconds 10] [--continue-after-enough]
                       [--no-solve] [optics options] [board options] [calculation options]
    flopshot-calibrate solve FOLDER [--rotation-a 0|180] [--rotation-b 0|180] [optics options]
                       [board options] [calculation options]

Board options: `--board FILE` (`board.json`), `--cols N`, `--rows N`, `--square-mm MM`, `--marker-mm MM`, `--dictionary NAME`, `--legacy yes|no`, `--margin-mm MM`.

Optics options: `--optics provisional|final`, `--filters-installed`, `--focus-locked`, `--optics-note TEXT`. `--optics final` needs `--filters-installed` and `--focus-locked`; else the command stops with an error. The default is provisional.

Calculation options: `--distortion-model radial3|radial2`, `--baseline-mm 250` (0: no check), `--camera-height-mm MM` (the height of the cameras above the mat, 40 mm to 500 mm, section 6.1; default: not known, all the cells are required), `--exclude NAME` (repeat; a name that is not a picture of the folder is an error), `--no-uncertainty`, `--out FILE|FOLDER`, `--store`, `--store-root FOLDER`, `--no-activate`.

`--max-pictures`, `--seconds`, `--no-frame-seconds` and `--px-per-mm` must be more than 0 (`--px-per-mm` 1 to 20).

The procedure for the camera calibration is on the page "Camera calibration" of the app (section 5.5). The command `capture` needs a continuous 850 nm lamp and is not a part of this procedure (owner decision, issue #528). The commands `board` and `solve` stay in use.

`capture` opens the two cameras through the camera layer and the camera service, as the capture app (stream mode). Close the capture app first: a camera can be open in one program only. Connect the two cameras to two USB host controllers (section 5.2). Without `--rotation-a` and `--rotation-b` it uses the rotation that the capture app stored (as `flopshot-record`). The console shows the state of each camera ("54 corners, still", "moving 3.2 px", "no board"), each picture, and the guidance. The capture stops when the guidance says enough (`--continue-after-enough`: it does not stop then), at `--max-pictures`, at `--seconds` or at Ctrl+C. Then it calculates (not with `--no-solve`). When a camera gives no frame for `--no-frame-seconds` (default 10 s), the capture stops with exit status 1 and the probable causes (section 5.2).

The result file is `camera_calibration_<calibration_id>.json` in the folder of the pictures (section 5.4), or the file or the folder of `--out`. The console shows each quality number of the result and each reason with its code (for example `REFUSED: ... [uncertain]`).

`--store` (`solve` and `capture`): the command also keeps a result that is not refused in the calibration store of the app (section 10.1) and makes it the active camera calibration. `--no-activate`: keep it, but do not make it active. `--store-root FOLDER`: another store folder (the tests use it). A refused result does not change the store.

Exit status:

| Status | Meaning |
| --- | --- |
| 0 | The result is `ok` or `warning`. |
| 1 | An error of the input: a file or a folder that is not valid (for example an empty picture, a bad `capture.json`), a camera without frames. |
| 2 | A bad argument: a value out of its range, `--optics final` without the two flags, a capture folder that is not empty or is a file, an unknown `--exclude` name, a board that the tool cannot use. |
| 3 | The calculation refused the calibration. The file is written (with the reasons); the analysis does not use it. |
| 130 | Stopped with Ctrl+C during the calculation. No result file is written. (Ctrl+C during the capture only ends the capture; then the calculation starts.) |

### 10.1 The calibration store of the app

The app keeps the camera calibrations in one folder, the calibration store (`flopshot.calibration.store`). The store is the folder `calibrations` in the data root of the app: `<data root>\calibrations` (`calibration_root_for(data_root)`; the data root: [shot record format](shot-record-format.md), section 4). The store follows the data root setting of the app (review of pull request #202, finding F9):

- The app (the core, the main window with the pages "Camera calibration" and "Session calibration") uses the store of the data root of the session. The analysis of a session (`RealCalibrationProvider`) uses the store of the data root that contains the session folder: `<session folder>\..\calibrations`.
- `flopshot-calibrate --store` does not know the data root setting of the app. It uses the store of the default data root (`%USERPROFILE%\FlopShot\data\calibrations`, `default_calibration_root()`). If the data root of the app is another folder, give `--store-root <data root>\calibrations`. Else the app does not see the calibration.
- The tests use a temporary store; a guard test makes sure that a core test does not use the store of the user home folder.
- The store also keeps the fixture definition of the user, `fixture.json` ([calibration fixture specification](calibration-fixture-spec.md), section 13.1).

- Each calibration is one file `<calibration_id>.json` with the content of section 8. The file name is the identifier. The store reads a file with the identifier check: a changed file, or a file whose identifier is not its name, is not used.
- `active.json` has one field, `calibration_id`: the active camera calibration. If `active.json` names a calibration that cannot be read, the app uses no camera calibration (it does not use another one in its place). The start of a session, the session tab and the badge of the calibration show "The active camera calibration cannot be read" and the reason, not "No camera calibration stored".
- Without `active.json` the newest calibration of the store is active. "The newest" is the calibration with the latest `created_utc` in its file, not the time of the file on the disk. A file with a time in the future thus stays the newest until a calibration is made active. A file that is not valid or was changed is not used, also when it is the newest: the next valid calibration is active. The app then gives a warning that names the file that is not used (at the start of the session, and on the page "Camera calibration"), not only a line in the log. Make a calibration active on that page to stop this choice.
- The store does not keep a refused result.
- An identifier must be `cam-` and 16 hexadecimal digits in lower case, and nothing more (no path, no line end). One function, `check_camera_id`, does this check for the store, for `active.json` and for the identifier of `session.json` that the analysis uses. The store refuses other text before it makes a file name. The store reads a calibration only by its identifier; a file at another path is read with `read_calibration`.

The page "Camera calibration" of the app calculates a calibration from a folder of pictures (a folder of section 5.4), as `flopshot-calibrate solve FOLDER --store`. The calculation runs in a worker thread. Only one calculation runs at a time in the app: it goes on when the user leaves the page, and its result is there when the user comes back. The page shows the quality numbers, the reasons, the optics state and the identifier, and it writes `camera_calibration_<calibration_id>.json` into the folder. The page can make another stored calibration active. The same page starts the pictures with the strobe (section 5.5).

The rotation of each camera (0 or 180) is an input of the page. The values come from `capture.json` of the folder. A folder without the rotation in `capture.json` gets the rotation that the app stored for the cameras (page `Settings`), and the user must confirm the values before the calculation. A value that the user changes from that of `capture.json` must also be confirmed. Thus a folder is never calculated with the rotation 0 without a word.

**The rotation and the image size at the use.** The values for the analysis come from `CalibrationResult.camera_calibration(rotations, sizes)`. It raises `CalibrationMismatch` when the rotation or the image size of a camera is not that of the calibration.

- The analysis (`RealCalibrationProvider`, `flopshot-analyse --calibration real` or `auto`): the rotation of each camera comes from the record, `settings.cameras.<x>.rotation` ([shot record format](shot-record-format.md), section 5.4; a record without the field has the rotation 0). The image size comes from the first frame of the camera in the record. On a mismatch, `flopshot-analyse` stops the analysis of the record with the message, and the result of the record is a failed result. The analysis never uses a calibration of another rotation. A changed calibration file also stops the analysis of the record. A calibration file that is not in the store gives no camera calibration (the nominal lens), with a warning in the log.
- The live analysis of the app reads the same values with the same checks, but such a record does not stop it (owner decision of 25 December 2026, issue #411). For a mismatch, a refused calibration, or a file that is damaged or not in the store, it uses the nominal calibration for that record: the result has no ball speed and no launch angle, and the word `failed` with the reason (since analysis 0.19.0, issue #627; before, it had estimated values from one camera), nothing goes to OpenGolfSim, and the main window shows a warning that stays, with the reason, while the OpenGolfSim output is on ([capture app design](capture-app-design.md), sections 10.1 and 16.1).
- The core: the rotation of each camera comes from the settings that the camera layer reports at the connect. A camera that reported no rotation (or no settings) has the rotation 0, as in the analysis. The core compares the rotation of the active calibration with these rotations at the start, at each connect or change of the camera settings, and when a calibration becomes active (also from the page "Camera calibration"). On a mismatch the core gives a warning with the message of the analysis, the badge shows "Cam cal problem", and the core does not use the calibration: it does not link it into `session.json` and it does not do a session calibration. The core links the calibration into `session.json` (`calibration_id`) only when at least one camera reported its rotation and the check passes. A session that was linked before the mismatch (for example camera B connects later with another rotation) keeps its link: the warning says so. Then `flopshot-analyse` refuses each record of the other rotation with the same message, and the live analysis uses the nominal calibration for it.
- A new camera calibration after a session calibration: the shots use the camera calibration that their session calibration names ([vision design](vision-design.md), section 11.1). Thus, when a new camera calibration becomes the calibration of the session and a session calibration applies, the app solves the session calibration again with the new camera calibration, from the fixture frames in memory (owner decision of 25 December 2026, issue #411). The next shots then use the two new calibrations. If the app cannot do this (for example after a restart of the app, or when the unit moved), a warning tells the user to do the session calibration again ([capture app design](capture-app-design.md), section 16.1).
- The session calibration with the fixture: the rotation check runs before the ball gate is locked, so a mismatch does not lock the gate. The image size comes from the fixture frames; on a size mismatch the core does not do the session calibration and gives a warning with the message.
- **The cameras at the use (issue #422).** The lens values of camera A are for one device. Camera A and camera B can change places, for example after a restart without `--camera-a` and `--camera-b`; the rotation and the image size are then correct, and the shots have wrong angles. Thus the core and the analysis also compare `devices` of the calibration with the cameras (`flopshot.calibration.devices`). The core uses the identity that each camera reported at its last connect: when another device connects during a session, the core does the check again. Exchanged cameras then give the mismatch, and correct cameras make the calibration usable again without a restart of the app. A session that was linked before the mismatch keeps its link, as for the rotation. (`session.json` keeps the identity of the first connect; the record of a session calibration has the cameras of its frames.) When a camera connects with the device of the other camera, and the other camera is not connected, the core does not know the device of the other camera until it connects again. The analysis uses `cameras.<x>.device` of the record. The rules:
  1. **The identity cannot be checked: a warning, the calibration is used.** The calibration has no identity of a camera (an old file), or the camera reports none. The rule also applies when one value is a serial number and the other a USB path (but see rule 2 and rule 3 for an identity that the other camera had), and when the two cameras have the same serial number.
  2. **Another camera: a mismatch, the calibration is not used.** Camera A and camera B are exchanged (the identity of camera A in the calibration is the present camera B, and the reverse; for the two kinds of identity), or a USB serial number is different, or a camera has the USB serial number that the other camera had. The last part also applies when the calibration has a USB path or `null` for this camera: a serial number stays with its camera. This is the same as a wrong rotation: the core shows "Cam cal problem" and does not link the calibration, and the analysis of the record stops with the message. The message names the cause and what to do: close the app, start it again and select the devices of camera A and camera B on the connection page (or use `--camera-a` and `--camera-b`), or do the calibration again. For a USB path the message tells only that a camera is on the USB port that the other camera had, and it also gives the remedy to put the USB cables back.
  3. **Another USB path, and the cameras are not exchanged: a warning, the calibration is used.** It is possibly the same camera on another USB port, or another camera. The message tells the two possibilities. A camera on the USB port that the other camera had gets its own warning, also when the calibration has a serial number or `null` for this camera.

  **The limit for cameras without a serial number.** Their identity is the USB port, not the camera. Thus the check does not find exchanged USB cables when the selection of the devices did not change: the paths are the same, there is no warning, and the lens values are those of the other camera. The reverse also occurs: when the user exchanges the cables and also exchanges the selection, the assignment is correct, but the check refuses the calibration (rule 2). Do not change the cables after the calibration, or do the calibration again.

  Two cameras with equal identities (the test cameras) are never "exchanged". The core gives each warning one time for each calibration, the analysis writes it one time into the log. When the first camera that connects is on the USB port of the other camera, the core links the calibration only after the second camera connected. Until then the warning and the badge tell that the app waits for the second camera before it uses the calibration.
- The optics state of the active calibration is in the status event of the core, in the badge (for example "Cal ok 0.60 m (provisional)") and in the session tab. A provisional calibration is used for the analysis, with the mark "(provisional)" (owner decision of 13 December 2026). The infrared filters are now fitted: do a final calibration (`--optics final --filters-installed --focus-locked`). `session.json` and `analysis.json` do not record the optics state at this time.

### 10.2 A session calibration that was made after the shots, or that is given by hand

A session without a good session calibration still records each shot: the pictures, the radar and the sound do not need it. The live result of such a shot has the ball speed (from the two cameras and the camera calibration) but no horizontal launch angle. Thus do not stop a session at a new place because the session calibration fails. Do the shots, and do the session calibration again in the same session, before or after the shots.

The automatic rule does not change: the newest session calibration **before** a shot applies to it, and none applies if that one failed ([vision design](vision-design.md), section 11.1). For the other shots, the user gives the session calibration by hand, after the session:

    flopshot-analyse <session folder> --records <numbers> --session-calibration latest --force

| Value of `--session-calibration` | Session calibration |
| --- | --- |
| `latest` | The newest one of the session that did not fail |
| An identifier, for example `sc-2027-01-01-3` | That one of the session |
| A path | A session calibration file, `calibrations\sc-<day>-<n>.json`, also of another session |

- It applies to each selected record, **also to a record that has its own good session calibration before it**: the new result then replaces that one as the best result. Thus give the numbers of the records with `--records`, for example `--records 1-4,7`. Without `--records`, all the records get the given session calibration.
- **The unit must not have moved between the shots and that session calibration.** Only the user knows this. The movement status of the record stays only if its check used the same session calibration. Else it is `"not_run"`, and the result has the quality flag `movement_not_known`.
- A session calibration with the status `"fail"` is never used, also not by hand. One with a number that is not finite (`NaN`), or with an `R_unit_fixture` that is not a rotation, is refused. Its camera calibration must be in the store of the data root of the session (section 10.1). If not, the command stops and writes nothing.
- Records of the live analysis have a result of the same version: `--force` is then necessary. Without it the command does not analyse these records, and the last line tells that the given session calibration was not used for them. The new result is one more file, and it becomes the best result of the record. Its object `session_calibration_by_hand` tells that the session calibration was given by hand, its time, and if it was made after the shot or in another session ([shot record format](shot-record-format.md), section 12.3).
- Without the option, the command tells which of the selected records have no session calibration, if the session has one that can be used. It gives the full command with the numbers of these records, and the number of the other records that would lose their own session calibration without `--records`.
- The option is only for the real calibration. A played (synthetic) session needs `--calibration real`.

**If also the camera calibration fails or is not there** (issue #693). The shots are still recorded, and the live values come from the nominal lens. Do not stop the session and do not move the unit. After the last shot, with the same session open and no change of the unit, a camera, a lens or the focus:

1. Do the camera calibration: on the page "Camera calibration", or from a folder of pictures with `flopshot-calibrate solve FOLDER --store --baseline-mm <spacing> --camera-height-mm <height>` (enclosure version 2 on a mat: 350 and 120). The folder of refused pictures stays. Thus a later calculation with other options (`--exclude`, a corrected board size) is also possible at home.
2. Do the session calibration with the fixture. It uses the new camera calibration. This step needs the fixture in front of the unit at its place: **do it before you move the unit**. If step 1 failed again, no session calibration is possible. Then the records get only the camera calibration of a later day, and only if the cameras did not move in the enclosure: the ball speed and no horizontal launch angle.
3. Give the two to the records. The session calibration names its camera calibration, thus one option is sufficient:

        flopshot-analyse <session folder> --records <numbers> --session-calibration latest --force

If the app was closed between the shots and the calibrations, the session calibration is in the folder of another session. Give its file: `--session-calibration <other session folder>\calibrations\sc-<day>-<n>.json`.

A test plays this sequence (two shots without a calibration, then the camera calibration and the session calibration). The ball speed, the VLA and the HLA are equal to those of a session that had the two calibrations before the shots.

## 11. Light and safety

**Light.** With the infrared filters the cameras see only the light near 850 nm. The room light gives almost nothing. The light for the pictures is that of the strobe of the unit: the calibration flashes for the pictures, and the watch flashes for the focus step (section 5.5). A continuous lamp is not necessary. The board must be matte (section 3.2): a glossy board reflects the strobe into the cameras. If a picture is too bright, hold the board farther away or tilt it.

**Safety** ([safety](../../docs/safety.md), sections 2, 2.1, 2.3 and 2.5). The strobe is armed while a person holds the board in front of the unit:

- Hold the board 0.3 m or more from the unit. Keep 100 mm or more between the emitters and the eyes, also when you turn a lens in the focus step.
- Do not put your head between the board and the unit. Keep children and animals away.
- The lamp IR ON (D8) blinks at each watch flash and at each flash sequence: this is normal. A continuous light shows a fault: disconnect the USB-C power supply immediately.
- The app arms the strobe for these pictures only when the user pushes the Ready key, or a button whose text tells that it arms the strobe (issue #614). It never arms by itself. The firmware enforces its limit of 16 flash sequences in 60 s. The ball gate stays closed until the end of the procedure (section 5.5): a trigger does not start a shot.
- Push Stop (Esc) after the result, before you do other work at the unit.
- If the app stops by itself, the watch flashes continue until the arm time ends. Step back, and obey section 2.5 of the safety document.

The command `flopshot-calibrate capture` uses a continuous 850 nm lamp and does not talk to the controller. For this command only: disconnect the USB-C power supply of the strobe board, and obey the rules of the maker of the lamp.

## 12. Open items and decisions for the owner

| No. | Item |
| --- | --- |
| 1 | The limits of section 6.1 and the default board of section 3.1 are first values. Decision for the owner. |
| 2 | Measured on 1 January 2027 (issue #679): the median error of a corner is 0.15 px, the RMS without the wrong corners 0.22 px to 0.23 px. 20 pairs gave 2 standard deviations of 0.04 % and 0.03°: the guidance does not need more pairs. |
| 3 | The rule for `rms_px` in the ball fit of the analysis ([vision design](vision-design.md), open item 7) stays open. |
| 4 | A lens that the 5-coefficient model does not fit needs a change of the analysis (a model with more coefficients). The warning `edge_error` does not find such a lens reliably (section 2.1): the first real calibration must examine the errors over the image. |
| 8 | The tolerance of the mechanical baseline (2 %, section 6.3) is an estimate: the optical centre is not measured. The printed bar of revision 2 gave 245.2 mm to 245.4 mm in three calibrations, not 250 mm (issue #541). Decision for the owner. A smaller scale error must be found by the scale check of the fixture (task V3-T4). |
| 9 | The limits of the bend, of the print and of the wrong corners (section 6.1) are first values from one real board. Decision for the owner. |
| 5 | The contrast of the board materials at 850 nm in the light of the strobe (issue #134). Also not measured: the brightness of the board at 0.35 m (too bright or not) and the movement of a board in the hand (section 5.5). |
| 13 | The command `flopshot-calibrate capture` is not a part of the procedure now (issue #528), but its code stays. Remove it or keep it: decision for the owner. |
| 6 | Decided (owner, 13 December 2026): the store of section 10.1 is in the data root of the app (`<data root>\calibrations`). Each shot and missed-shot record has `calibration_id` when the session is linked (task V3-T2, issue #76). Still open: `flopshot-calibrate --store` uses the store of the default data root, not the data root setting of the app (section 10.1); the command can read the setting of the app later, or keep the option `--store-root`. |
| 10 | Decided (owner, 13 December 2026): a provisional camera calibration is used for the analysis, with the mark "(provisional)" (section 10.1). The infrared filters are now fitted: a final calibration is possible. |
| 7 | Decided for the live analysis (owner, 25 December 2026, issue #411): when a record has a rotation that is not the rotation of the camera calibration, the live analysis uses the nominal calibration for that record, and the main window shows a warning that stays (section 10.1). `flopshot-analyse` gives a failed result for such a record; this did not change. |
| 11 | The three rules for the identity of the cameras (section 10.1, issue #422): a warning when the identity cannot be checked, a mismatch for exchanged cameras or another serial number, a warning for another USB path. For cameras without a serial number the identity is the USB port: exchanged cables with the same selection are not found, and exchanged cables with an exchanged selection are refused although the assignment is correct. The other choice for USB paths is a warning in place of the mismatch. Decision for the owner. |
| 12 | `devices` is an optional field of `format_version` 1 (section 8). The other choice is version 2: an older program then refuses each new calibration file. Decision for the owner. |
