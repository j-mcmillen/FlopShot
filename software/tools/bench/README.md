# Bench tool for the cameras

`focus_gui.py` is a small script for the work with the two cameras on a bench: it helps to set the focus of the lenses. It is a **rough tool**: it is not a part of the capture app, it has no tests in CI, and CI does not examine it. The owner used it on 12 December 2026 to set the focus of the two lenses with the 850 nm filters.

To calibrate the cameras, use the page "Camera calibration" of the capture app ([camera calibration](../../docs/calibration.md)). It takes the pictures with the light of the strobe. To set the focus of the lenses, the app has the page "Focus of the lenses". The command `flopshot-calibrate` makes the board and calculates again from a folder of pictures. They replace the two scripts of the first lens calibration. They are in [archive/](archive/README.md), as a record.

## Rules

- **The script opens the real cameras.** Only one program can use the cameras at a time: close the capture app and each other camera program first. An agent runs it only when its task tells it to.
- The script does not use the controller, the strobe or OpenGolfSim. The light comes from the room or from a continuous infrared lamp.
- The script does not change a setting of the cameras.
- Do not put the saved pictures in the repository.

## What you need

- Python with OpenCV 4.8 or later and NumPy. The environment of the capture app has them: run the script with `uv run --project software/host python <script>`.
- Windows: the script opens the cameras with DirectShow, 1280 x 800, MJPG. Camera index 0 and camera index 1.
- The cameras of the unit are upside down. The script turns each frame 180 degrees. All saved pictures are for the turned (upright) picture.
- The calibration target of [hardware/calibration-target](../../../hardware/calibration-target/README.md): 9 x 7 squares, `DICT_4X4_50`. The script only finds the target: its square size has no effect on the score.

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

`--cameras` gives the camera indexes (default `0,1`). `--save-dir` gives the folder of the saved frames (default `focus_frames` in the current folder).

`--selftest` does not open the cameras. It examines the score on a calculated picture with different blur values.
