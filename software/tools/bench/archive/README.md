# Archive: the scripts of the first lens calibration

**These scripts are not tools for new work.** The command `flopshot-calibrate` of the capture app replaces them ([camera calibration](../../../docs/calibration.md)). Only its result is a calibration file of the app.

The scripts are here as a record: they show how the lens values of issue #219 were measured on 12 December 2026 (the unit of the owner, the 850 nm filters, 20 pairs of pictures). `flopshot.synth.measured` and `flopshot.analysis.default_lens` have these values. The scripts came into the repository with commit `9225eff` (pull request #224), in the folder `software/tools/bench`. They were not changed after that commit.

The archived scripts get no corrections. They have no tests, and CI does not examine them.

## Known fault

Line 128 of `lens_calibrate.py` prints "leave-one-out sd" for the baseline. It calculates `np.std(loo)`: the spread of the `n` baselines that each leave one pair out. These fits have almost the same pairs, so their spread is much smaller than the uncertainty of the baseline. The correct leave-one-out (jackknife) standard deviation is

    sqrt((n - 1) / n * sum((loo - mean(loo))^2)) = sqrt(n - 1) * np.std(loo)

Thus the correct number is `sqrt(n - 1)` times larger: 4.4 times for 20 pairs. The measurement with the filters printed 0.03 mm (pull request #224): the correct number is approximately 0.13 mm. The fault changes only this printed number. It does not change the lens values, the position of camera B or `calibration.json`.

## Before you run a script again

- **The capture script opens the real cameras** (Windows, DirectShow, 1280 x 800, MJPG, camera index 0 and 1). Only one program can use the cameras at a time. An agent runs it only when its task tells it to.
- The scripts turn each frame 180 degrees (the cameras of the unit are upside down). All saved pictures and all values are for the upright picture.
- The scripts use the measured square of the print of the owner, 23.90 mm (`SQUARE`), and the target of [hardware/calibration-target](../../../../hardware/calibration-target/README.md).
- Do not put the saved pictures in the repository.

## lens_capture_gui.py: capture 20 pairs

    python lens_capture_gui.py <output folder>

The window shows the two cameras, the corners that it finds, and one instruction for each of 20 positions of the target. Hold the target still: after 0.8 s the tool saves the pair (`pairNN_cam0.png`, `pairNN_cam1.png`) and the window becomes green. Then move the target to the next position. A pair needs 16 or more of the 48 corners in each picture. Keys: space = save now, `b` = go back one pair, `q` = quit.

## lens_calibrate.py: rough lens and stereo calibration

    python lens_calibrate.py <folder with the pairs>

It prints the values and writes `calibration.json` in the folder:

- for each camera: the focal length, the image centre, the distortion (k1, k2, p1, p2; k3 is 0) and the fit error. The fit removes the corners with an error of more than 3 times the RMS error and runs again;
- the position of camera B in the frame of camera A (`p_a = R p_b + t`), the baseline with a standard deviation from 20 fits that each leave one pair out (this number is too small, see "Known fault"), and the turn of each camera.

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
