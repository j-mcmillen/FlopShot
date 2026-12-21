# Bench tools for the cameras

These are small scripts for the first work with the two cameras on a bench. They are **rough tools**: they are not a part of the capture app, they have no tests in CI, and CI does not examine them. The camera calibration of the app (`flopshot-calibrate`, Vision 3; [camera calibration](../../docs/calibration.md)) replaces `lens_capture_gui.py` and `lens_calibrate.py`: only its result is a calibration file of the app.

The owner used them on 12 December 2026 to set the focus of the two lenses with the 850 nm filters and to make a first lens calibration.

## Rules

- **The scripts open the real cameras.** Only one program can use the cameras at a time: close the capture app and each other camera program first. An agent runs them only when its task tells it to.
- The scripts do not use the controller, the strobe or OpenGolfSim. The light comes from the room or from a continuous infrared lamp.
- The scripts do not change a setting of the cameras.
- Do not put the saved pictures in the repository.

## What you need

- Python with OpenCV 4.8 or later and NumPy. The environment of the capture app has them: run the scripts with `uv run --project software/host python <script>`.
- Windows: the scripts open the cameras with DirectShow, 1280 x 800, MJPG. Camera index 0 and camera index 1.
- The cameras of the unit are upside down. The scripts turn each frame 180 degrees. All saved pictures and all values are for the turned (upright) picture.
- The calibration target of [hardware/calibration-target](../../../hardware/calibration-target/README.md): 9 x 7 squares, `DICT_4X4_50`. `lens_capture_gui.py` and `lens_calibrate.py` use the measured square of the print of the owner, 23.90 mm (`SQUARE`). Change this value for a different print. `focus_gui.py` only finds the target: its square size has no effect on the score.

## focus_gui.py: set the focus

    python focus_gui.py
    python focus_gui.py --selftest

The window shows the two cameras. For each camera it shows:

- the full picture with a box around the target (green: the target was found; orange: not found, the tool uses the centre of the picture);
- a focus score for each of 3 x 3 areas of the target (a difference between two sides shows a tilt);
- the centre of the target at the actual pixel size;
- the focus score, the best score since the last reset, and a bar with the score as a percentage of the best score.

Procedure: turn the lens slowly through the best focus and past it. Then turn back until the bar is green ("AT THE BEST": 97 % or more of the best score). Lock the lens. Press `r` to reset the best scores. Keys: `r` reset, `s` save the two frames, `q` quit.

The score is the gradient of the black-to-white edges (98th percentile) divided by the contrast of the area. Thus the brightness of the light changes the score only a little. A score of 100 is an edge with a width of one pixel. The tool shows "TOO BRIGHT" if more than 2 % of the area is saturated: the score is then not reliable.

`--selftest` does not open the cameras. It examines the score on a calculated picture with different blur values.

## lens_capture_gui.py: capture 20 pairs

    python lens_capture_gui.py <output folder>

The window shows the two cameras, the corners that it finds, and one instruction for each of 20 positions of the target. Hold the target still: after 0.8 s the tool saves the pair (`pairNN_cam0.png`, `pairNN_cam1.png`) and the window becomes green. Then move the target to the next position. A pair needs 16 or more of the 48 corners in each picture. Keys: space = save now, `b` = go back one pair, `q` = quit.

## lens_calibrate.py: rough lens and stereo calibration

    python lens_calibrate.py <folder with the pairs>

It prints the values and writes `calibration.json` in the folder:

- for each camera: the focal length, the image centre, the distortion (k1, k2, p1, p2; k3 is 0) and the fit error. The fit removes the corners with an error of more than 3 times the RMS error and runs again;
- the position of camera B in the frame of camera A (`p_a = R p_b + t`), the baseline with the standard deviation from 20 fits that each leave one pair out, and the turn of each camera.

Limits: there is no check of the coverage of the picture, no check of the result against a limit, and no uncertainty for the lens values. The output is not the calibration file of the app.

## First results (12 December 2026, the unit of the owner, 20 pairs for each row)

| Value | Room light, no filters | Infrared lamp, 850 nm filters, after the focus was set |
| --- | --- | --- |
| Camera A: focal length, image centre | 1368.9 px, (710.7, 358.6) | 1372.5 px, (703.0, 351.2) |
| Camera A: k1, k2, fit error | -0.372, 0.173, 0.230 px | -0.375, 0.176, 0.227 px |
| Camera B: focal length, image centre | 1374.6 px, (699.3, 371.0) | 1371.6 px, (689.4, 372.9) |
| Camera B: k1, k2, fit error | -0.378, 0.184, 0.224 px | -0.376, 0.184, 0.182 px |
| Baseline | 245.6 mm | 245.4 mm |
| Turn of camera A and camera B | 12.0 and 10.8 degrees | 11.7 and 10.7 degrees |
| Stereo fit error | 0.307 px | 0.259 px |

The script of the room-light row was an earlier version that is lost. It used the same method.
