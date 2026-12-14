# Camera geometry study: the tables of one unit (measured)

Made by `python -m flopshot.synth.study --unit measured` (issue #218). Do not edit: run the command again. The document `software/docs/camera-geometry-study.md` explains the tables.

Unit: stereo calibration of the unit of the owner, 12 December 2026, with the 850 nm filters and an infrared lamp; values: issue #219, comment 'The full values of the stereo calibration with the 850 nm filters, 12 December 2026'; comparison with room light: issue #75; first values (the camera calibration of the app will replace them).

All numbers are calculations on a model and on synthetic images. They are not measurements of the accuracy of the unit. The Monte Carlo and the rendered images use the true lens of each camera: an error of the camera calibration is not in the numbers.

The measured values are first values of a rough tool (`software/tools/bench`): one set of 20 pairs of frames, no uncertainty for the lens values. The camera calibration of the app will replace them, and these tables must then be made again.

## Summary (measured)

File: `summary.csv`.

Each value comes from the table that the item names.

| item | value |
| --- | --- |
| baseline mm (unit) | 245.43 |
| turn of camera A and camera B deg (unit) | 11.66 and 10.73 |
| common view at 0.5 m along the target line m (views, true outline) | -0.085 to 0.380 |
| common view at 0.7 m along the target line m (views, true outline) | -0.083 to 0.514 |
| requirement FX-1 at 0.5 m px (fixture_fx1) | 0.321 |
| requirement FX-1 at 0.6 m px (fixture_fx1) | 0.275 |
| requirement FX-1 at 0.7 m px (fixture_fx1) | 0.241 |
| 2+6@1750: largest part of a target, sigma_c 0.25 px (accuracy_worst) | 0.71 |
| 2+6@1750: largest sigma_c px, distances all (sigma_c_max) | 0.35 |
| 2+6@1750: largest sigma_c px, distances 0.5 and 0.7 (sigma_c_max) | 0.35 |
| 2+6@1750, strobe centre: spread of a moving ball centre px (rendered_centres, all distances) | 0.142 |
| 2+6@1750, strobe centre: strobe energy for 220 DN at 0.5 m (e_per_us_at_ref) | 663.6 |
| 2+6@1750, strobe enclosure: spread of a moving ball centre px (rendered_centres, all distances) | 0.167 |
| 2+6@1750, strobe enclosure: strobe energy for 220 DN at 0.5 m (e_per_us_at_ref) | 626.3 |
| 2+5@2000: largest part of a target, sigma_c 0.25 px (accuracy_worst) | 0.84 |
| 2+5@2000: largest sigma_c px, distances all (sigma_c_max) | 0.30 |
| 2+5@2000: largest sigma_c px, distances 0.5 and 0.7 (sigma_c_max) | 0.30 |
| 2+5@2000, strobe centre: spread of a moving ball centre px (rendered_centres, all distances) | 0.141 |
| 2+5@2000, strobe centre: strobe energy for 220 DN at 0.5 m (e_per_us_at_ref) | 663.6 |
| 2+5@2000, strobe enclosure: spread of a moving ball centre px (rendered_centres, all distances) | 0.166 |
| 2+5@2000, strobe enclosure: strobe energy for 220 DN at 0.5 m (e_per_us_at_ref) | 626.3 |

## The unit: measured

File: `unit.csv`.

Source: stereo calibration of the unit of the owner, 12 December 2026, with the 850 nm filters and an infrared lamp; values: issue #219, comment 'The full values of the stereo calibration with the 850 nm filters, 12 December 2026'; comparison with room light: issue #75; first values (the camera calibration of the app will replace them). The turn of each camera is toward the other camera, in the rig frame (x along the baseline, z the mean direction of the two optical axes). Distortion at the corners: the distance between a corner of the raw image and the pinhole position of the same line of sight (smallest and largest of the four corners).

| item | camera_a | camera_b |
| --- | --- | --- |
| focal length fx px | 1372.5 | 1371.6 |
| focal length fy px | 1372.7 | 1372.6 |
| image centre x px | 703.0 | 689.4 |
| image centre y px | 351.2 | 372.9 |
| k1 | -0.3750 | -0.3764 |
| k2 | 0.1764 | 0.1841 |
| distortion at the corners px | 73 to 138 | 79 to 127 |
| turn toward the other camera deg | 11.66 | 10.73 |
| baseline mm | 245.43 |  |
| angle between the optical axes deg | 22.40 |  |
| the optical axes cross in front of the baseline m | 0.620 |  |

## Placement and common view (measured)

File: `views.csv`.

The placement of the study: the unit level, the baseline along the target line, the centre of the baseline 0.1 m above the mat, the tee 0.08 m from the left edge of the view of the placement rule. Intervals along the target line (fixture X, 30 mm above the mat); camera A position in the fixture frame. rule: the rule of the placement, the image of the ball centre with a margin of the pinhole radius f R / Z in the two images (`common_view_x`; the rule of the design tables and of the shot set profiles). common: the full TRUE outline of the ball is in the two images (with the lens distortion the ball image is smaller near the edges; without distortion the two rules are the same). common_z: the interval of heights at the view centre (true outline). camera_a, camera_b: the interval of which each point is in the image of one camera.

| distance_m | view_centre_x_m | cam_a_x_m | cam_a_y_m | rule_x_min_m | rule_x_max_m | rule_width_m | common_x_min_m | common_x_max_m | common_width_m | common_z_min_m | common_z_max_m | camera_a_x_min_m | camera_a_x_max_m | camera_b_x_min_m | camera_b_x_max_m |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.5 | 0.175 | 0.052 | -0.487 | -0.080 | 0.377 | 0.457 | -0.085 | 0.380 | 0.465 | -0.039 | 0.209 | -0.109 | 0.407 | -0.113 | 0.421 |
| 0.55 | 0.194 | 0.071 | -0.536 | -0.080 | 0.427 | 0.508 | -0.084 | 0.430 | 0.514 | -0.054 | 0.221 | -0.107 | 0.461 | -0.135 | 0.452 |
| 0.6 | 0.210 | 0.087 | -0.585 | -0.080 | 0.456 | 0.536 | -0.083 | 0.458 | 0.541 | -0.070 | 0.234 | -0.106 | 0.512 | -0.160 | 0.480 |
| 0.65 | 0.225 | 0.102 | -0.634 | -0.080 | 0.484 | 0.564 | -0.084 | 0.486 | 0.570 | -0.085 | 0.247 | -0.107 | 0.563 | -0.185 | 0.508 |
| 0.7 | 0.241 | 0.118 | -0.683 | -0.080 | 0.511 | 0.591 | -0.083 | 0.514 | 0.598 | -0.101 | 0.259 | -0.106 | 0.614 | -0.210 | 0.536 |

## Field of view of each camera (measured)

File: `lens_view.csv`.

The angle from the optical axis to the middle of each edge of the image and to the corners, with the lens distortion (the line of sight of the edge of the outer pixel). horizontal = left + right, vertical = up + down. The window of the enclosure must not cut these angles.

| camera | left_deg | right_deg | horizontal_deg | up_deg | down_deg | vertical_deg | corner_min_deg | corner_max_deg |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| a | 29.7 | 24.3 | 54.0 | 14.7 | 18.8 | 33.5 | 28.6 | 35.3 |
| b | 29.2 | 24.9 | 54.1 | 15.6 | 17.9 | 33.5 | 29.5 | 34.4 |

## Ball image size (measured)

File: `ball_size.csv`.

radius_axis: the pinhole radius f R / D on the optical axis (D: the session distance, f: fx of the camera). radius_tee, radius_view_centre, radius_view_end: the radius of the true circle of the ball image (with the lens distortion) of a ball on the target line at the tee, at the centre and at the far end of the common view. one_px: D / f. motion_60: the movement during one flash of 12 us at 60 m/s, on the optical axis.

| distance_m | camera | radius_axis_px | radius_tee_px | radius_view_centre_px | radius_view_end_px | one_px_mm | motion_60_px |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 0.5 | a | 58.6 | 59.2 | 58.4 | 49.3 | 0.364 | 1.98 |
| 0.5 | b | 58.5 | 50.8 | 56.9 | 58.6 | 0.365 | 1.98 |
| 0.6 | a | 48.8 | 49.1 | 49.0 | 41.9 | 0.437 | 1.65 |
| 0.6 | b | 48.8 | 43.2 | 48.2 | 48.5 | 0.437 | 1.65 |
| 0.7 | a | 41.8 | 42.0 | 42.3 | 36.9 | 0.510 | 1.41 |
| 0.7 | b | 41.8 | 37.6 | 41.7 | 41.6 | 0.510 | 1.41 |

## The depth of the optical centre in the camera bar: a calculation

File: `optical_centre.csv`.

A CALCULATION, NOT A MEASUREMENT. No person measured the position of the optical centre, and this table does not change the design value. The model (function `bar_model`): the camera bar holds the centre of the rear face of each camera board at its design position, and the optical centre is `depth` in front of that point along the optical axis (`OPTICAL_CENTRE_DEPTH` of hardware/enclosure/make_enclosure.py, 10 mm, first value). With cameras that are turned toward each other, more depth gives a shorter baseline. Row `design`: the design values. Rows `depth for the measured baseline`: the depth at which the model gives the measured baseline, with the design turn of each camera, and with the measured turn of each camera. Row `measured`: the values of the calibration. t_x, t_z: camera B in camera frame A along x and along the optical axis; they show how much of the measured position the model gives (the model has one free value). Other causes give the same baseline: the print of the bar, the seat of the boards, the lens in its holder. The measured values are first values of a rough tool (one set of 20 pairs).

| model | turn_a_deg | turn_b_deg | depth_mm | more_depth_mm | baseline_mm | t_x_mm | t_z_mm |
| --- | --- | --- | --- | --- | --- | --- | --- |
| design | 11.77 | 11.77 | 10.0 | 0.0 | 250.00 | 244.7 | 51.0 |
| depth for the measured baseline, design turns | 11.77 | 11.77 | 21.2 | 11.2 | 245.43 | 240.3 | 50.1 |
| depth for the measured baseline, measured turns | 11.66 | 10.73 | 22.3 | 12.3 | 245.43 | 240.4 | 49.7 |
| design depth, measured turns | 11.66 | 10.73 | 10.0 | 0.0 | 250.20 | 245.0 | 50.6 |
| measured | 11.66 | 10.73 | - | - | 245.43 | 240.4 | 49.6 |

## Requirement FX-1 (measured; method of calibration-fixture-spec appendix A)

File: `fixture_fx1.csv`.

aim, level, scale and the distance error (1 sigma) for sigma_c = 0.1 px. FX-1: the largest sigma_c that gives aim and level of 0.1 degree or less and 3 x the scale uncertainty of 0.3 % or less. The placement of the study. The projection of each camera has its lens distortion.

| distance_m | aim_deg | level_deg | scale_pct | distance_err_mm | fx1_px | limited_by |
| --- | --- | --- | --- | --- | --- | --- |
| 0.5 | 0.031 | 0.029 | 0.028 | 0.145 | 0.321 | aim |
| 0.6 | 0.036 | 0.034 | 0.033 | 0.203 | 0.275 | aim |
| 0.7 | 0.042 | 0.039 | 0.039 | 0.271 | 0.241 | aim |

## Fixture in the view of the two cameras (measured)

File: `fixture_view.csv`.

The four balls of the fixture (design positions). height: the camera height. shift: the unit along the target line from its nominal place. min_gap_ratio: the smallest gap between two ball outlines / the smaller radius (requirement 0.20, calibration-fixture-spec 6.3). min_edge_px: the smallest distance of a ball outline from the edge of an image. With lens distortion: the true outline in the raw image.

| distance_m | height_m | shift_m | all_in_view | min_gap_ratio | min_edge_px |
| --- | --- | --- | --- | --- | --- |
| 0.5 | 0.05 | -0.1 | yes | 0.97 | 151 |
| 0.5 | 0.05 | 0 | yes | 0.91 | 147 |
| 0.5 | 0.05 | 0.1 | no | 0.74 | -51 |
| 0.5 | 0.1 | -0.1 | yes | 0.99 | 179 |
| 0.5 | 0.1 | 0 | yes | 0.86 | 152 |
| 0.5 | 0.1 | 0.1 | no | 0.66 | -55 |
| 0.5 | 0.2 | -0.1 | no | 0.94 | -110 |
| 0.5 | 0.2 | 0 | no | 0.75 | -100 |
| 0.5 | 0.2 | 0.1 | no | 0.48 | -125 |
| 0.5 | 0.3 | -0.1 | no | 0.88 | -430 |
| 0.5 | 0.3 | 0 | no | 0.61 | -434 |
| 0.5 | 0.3 | 0.1 | no | 0.28 | -556 |
| 0.6 | 0.05 | -0.1 | yes | 1.00 | 179 |
| 0.6 | 0.05 | 0 | yes | 0.91 | 177 |
| 0.6 | 0.05 | 0.1 | no | 0.76 | -50 |
| 0.6 | 0.1 | -0.1 | yes | 0.98 | 222 |
| 0.6 | 0.1 | 0 | yes | 0.87 | 180 |
| 0.6 | 0.1 | 0.1 | no | 0.70 | -51 |
| 0.6 | 0.2 | -0.1 | no | 0.93 | -12 |
| 0.6 | 0.2 | 0 | no | 0.78 | -6 |
| 0.6 | 0.2 | 0.1 | no | 0.56 | -53 |
| 0.6 | 0.3 | -0.1 | no | 0.88 | -259 |
| 0.6 | 0.3 | 0 | no | 0.67 | -264 |
| 0.6 | 0.3 | 0.1 | no | 0.41 | -303 |
| 0.7 | 0.05 | -0.1 | yes | 0.99 | 201 |
| 0.7 | 0.05 | 0 | yes | 0.91 | 153 |
| 0.7 | 0.05 | 0.1 | no | 0.78 | -44 |
| 0.7 | 0.1 | -0.1 | yes | 0.97 | 252 |
| 0.7 | 0.1 | 0 | yes | 0.87 | 154 |
| 0.7 | 0.1 | 0.1 | no | 0.73 | -44 |
| 0.7 | 0.2 | -0.1 | yes | 0.93 | 54 |
| 0.7 | 0.2 | 0 | yes | 0.80 | 60 |
| 0.7 | 0.2 | 0.1 | no | 0.62 | -44 |
| 0.7 | 0.3 | -0.1 | no | 0.89 | -151 |
| 0.7 | 0.3 | 0 | no | 0.72 | -155 |
| 0.7 | 0.3 | 0.1 | no | 0.50 | -180 |

## Limits of the camera height and of the place of the unit for the fixture (measured)

File: `fixture_limits.csv`.

The interval in which the four balls are fully in the two images. height: the camera height at the nominal place of the unit (grid 0 m to 0.30 m, steps of 0.01 m). shift: the unit along the target line from its nominal place, toward the target is positive, at the camera height 0.1 m (grid -0.30 m to 0.30 m, steps of 0.01 m). A value at the end of a grid means 'this value or more'. gap_ratio: the smallest gap between two ball outlines / the smaller radius in the interval (requirement 0.20). The design tables do not have this table: `--unit design` gives its values for the design.

| distance_m | height_min_m | height_max_m | height_gap_ratio | shift_min_m | shift_max_m | shift_gap_ratio |
| --- | --- | --- | --- | --- | --- | --- |
| 0.5 | 0.00 | 0.16 | 0.80 | -0.22 | 0.07 | 0.73 |
| 0.6 | 0.00 | 0.19 | 0.79 | -0.30 | 0.07 | 0.75 |
| 0.7 | 0.00 | 0.22 | 0.78 | -0.30 | 0.07 | 0.78 |

## Monte Carlo of the two patterns (measured): worst 95th percentile at each distance

File: `accuracy_worst.csv`.

Worst of the two shot classes, with and without a covered first image (table accuracy). worst_ratio: the largest part of a target that the worst 95th percentile uses. margin_pct: 100 x (1 - worst_ratio). passes_margin: worst_ratio less than 0.9. images_in_view: the images after the impact in the common view for the worst shot of the class (driver 60 m/s, and 35 m/s). all_in_view_up_to: the largest ball speed (driver launch angles) at which all the images after the impact stay in the common view. As table pattern_worst of the design.

| plan | sigma_c_px | distance_m | speed_p95_pct | vla_p95_deg | hla_p95_deg | worst_ratio | margin_pct | passes | passes_margin | min_mean_used | images_in_view_fastest | images_in_view_35 | all_in_view_up_to_mps |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2+6@1750 | 0.1 | 0.5 | 0.06 | 0.20 | 0.23 | 0.46 | 54 | yes | yes | 2.71 | 3 | 6 | 34.9 |
| 2+6@1750 | 0.1 | 0.55 | 0.05 | 0.20 | 0.22 | 0.44 | 56 | yes | yes | 3.17 | 3 | 6 | 39.9 |
| 2+6@1750 | 0.1 | 0.6 | 0.05 | 0.20 | 0.23 | 0.45 | 55 | yes | yes | 3.47 | 4 | 6 | 43.4 |
| 2+6@1750 | 0.1 | 0.65 | 0.05 | 0.20 | 0.23 | 0.46 | 54 | yes | yes | 3.74 | 4 | 6 | 46.1 |
| 2+6@1750 | 0.1 | 0.7 | 0.05 | 0.20 | 0.23 | 0.47 | 53 | yes | yes | 4.01 | 4 | 6 | 48.8 |
| 2+6@1750 | 0.25 | 0.5 | 0.15 | 0.21 | 0.36 | 0.71 | 29 | yes | yes | 2.70 | 3 | 6 | 34.9 |
| 2+6@1750 | 0.25 | 0.55 | 0.12 | 0.20 | 0.31 | 0.62 | 38 | yes | yes | 3.17 | 3 | 6 | 39.9 |
| 2+6@1750 | 0.25 | 0.6 | 0.12 | 0.20 | 0.31 | 0.62 | 38 | yes | yes | 3.47 | 4 | 6 | 43.4 |
| 2+6@1750 | 0.25 | 0.65 | 0.12 | 0.20 | 0.32 | 0.65 | 35 | yes | yes | 3.74 | 4 | 6 | 46.1 |
| 2+6@1750 | 0.25 | 0.7 | 0.11 | 0.20 | 0.35 | 0.70 | 30 | yes | yes | 4.02 | 4 | 6 | 48.8 |
| 2+6@1750 | 0.5 | 0.5 | 0.31 | 0.25 | 0.63 | 1.26 | -26 | no | no | 2.71 | 3 | 6 | 34.9 |
| 2+6@1750 | 0.5 | 0.55 | 0.25 | 0.22 | 0.50 | 0.99 | 1 | yes | no | 3.17 | 3 | 6 | 39.9 |
| 2+6@1750 | 0.5 | 0.6 | 0.24 | 0.22 | 0.52 | 1.05 | -5 | no | no | 3.46 | 4 | 6 | 43.4 |
| 2+6@1750 | 0.5 | 0.65 | 0.23 | 0.22 | 0.53 | 1.06 | -6 | no | no | 3.74 | 4 | 6 | 46.1 |
| 2+6@1750 | 0.5 | 0.7 | 0.23 | 0.22 | 0.60 | 1.21 | -21 | no | no | 4.01 | 4 | 6 | 48.8 |
| 2+5@2000 | 0.1 | 0.5 | 0.07 | 0.20 | 0.24 | 0.48 | 52 | yes | yes | 2.25 | 3 | 5 | 36.6 |
| 2+5@2000 | 0.1 | 0.55 | 0.06 | 0.20 | 0.24 | 0.48 | 52 | yes | yes | 2.65 | 3 | 5 | 41.9 |
| 2+5@2000 | 0.1 | 0.6 | 0.06 | 0.20 | 0.24 | 0.47 | 53 | yes | yes | 2.91 | 3 | 5 | 45.6 |
| 2+5@2000 | 0.1 | 0.65 | 0.05 | 0.20 | 0.25 | 0.49 | 51 | yes | yes | 3.14 | 4 | 5 | 48.4 |
| 2+5@2000 | 0.1 | 0.7 | 0.06 | 0.20 | 0.26 | 0.51 | 49 | yes | yes | 3.39 | 4 | 5 | 51.2 |
| 2+5@2000 | 0.25 | 0.5 | 0.18 | 0.21 | 0.40 | 0.80 | 20 | yes | yes | 2.25 | 3 | 5 | 36.6 |
| 2+5@2000 | 0.25 | 0.55 | 0.16 | 0.21 | 0.38 | 0.77 | 23 | yes | yes | 2.65 | 3 | 5 | 41.9 |
| 2+5@2000 | 0.25 | 0.6 | 0.14 | 0.21 | 0.34 | 0.68 | 32 | yes | yes | 2.91 | 3 | 5 | 45.6 |
| 2+5@2000 | 0.25 | 0.65 | 0.13 | 0.21 | 0.38 | 0.76 | 24 | yes | yes | 3.15 | 4 | 5 | 48.4 |
| 2+5@2000 | 0.25 | 0.7 | 0.14 | 0.21 | 0.42 | 0.84 | 16 | yes | yes | 3.39 | 4 | 5 | 51.2 |
| 2+5@2000 | 0.5 | 0.5 | 0.36 | 0.26 | 0.73 | 1.45 | -45 | no | no | 2.25 | 3 | 5 | 36.6 |
| 2+5@2000 | 0.5 | 0.55 | 0.33 | 0.24 | 0.68 | 1.36 | -36 | no | no | 2.65 | 3 | 5 | 41.9 |
| 2+5@2000 | 0.5 | 0.6 | 0.28 | 0.23 | 0.59 | 1.18 | -18 | no | no | 2.91 | 3 | 5 | 45.6 |
| 2+5@2000 | 0.5 | 0.65 | 0.27 | 0.23 | 0.66 | 1.32 | -32 | no | no | 3.15 | 4 | 5 | 48.4 |
| 2+5@2000 | 0.5 | 0.7 | 0.29 | 0.24 | 0.75 | 1.50 | -50 | no | no | 3.39 | 4 | 5 | 51.2 |

## Largest centre error that passes all targets (measured)

File: `sigma_c_max.csv`.

The largest value of the grid 0.05 px to 0.6 px at which all three targets pass for both shot classes, with and without a covered first image, with all the smaller values of the grid. distances `all`: at each distance of table accuracy (as sigma_c_max of table pattern_candidates of the design). distances `0.5 and 0.7`: at 0.5 m and 0.7 m only (as table required_sigma_c of the design). '<' the first value of the grid: no value passes.

| plan | distances | trials | sigma_c_max_px |
| --- | --- | --- | --- |
| 2+6@1750 | all | 1000 | 0.35 |
| 2+6@1750 | 0.5 and 0.7 | 1000 | 0.35 |
| 2+5@2000 | all | 1000 | 0.30 |
| 2+5@2000 | 0.5 and 0.7 | 1000 | 0.30 |

## Largest session distance at which each first target passes (measured)

File: `dmax.csv`.

The largest distance of the grid 0.50 m to 1.00 m at which the target passes, with all the smaller distances of the grid, for both shot classes, with and without a covered first image (1000 trials). A value at the end of the grid means 'this value or more'. The range of the product is 0.5 m to 0.7 m: a larger value shows the margin only. '<0.50': fails at 0.5 m.

| plan | sigma_c_px | speed_dmax_m | vla_dmax_m | hla_dmax_m |
| --- | --- | --- | --- | --- |
| 2+6@1750 | 0.1 | 1.00 | 1.00 | 1.00 |
| 2+6@1750 | 0.25 | 1.00 | 1.00 | 0.90 |
| 2+6@1750 | 0.5 | 1.00 | 1.00 | <0.50 |
| 2+5@2000 | 0.1 | 1.00 | 1.00 | 1.00 |
| 2+5@2000 | 0.25 | 1.00 | 1.00 | 0.75 |
| 2+5@2000 | 0.5 | 1.00 | 1.00 | <0.50 |

## Monte Carlo with the spread of the rendered images (measured)

File: `accuracy_spread.csv`.

sigma_c: the pooled spread of the centre of the rendered moving ball images of this pattern and strobe position (all distances, the bias not included; rounded to 0.001 px). 10000 trials, worst of the two shot classes, with and without a covered first image, with the calibration terms.

| plan | strobe | sigma_c_px | distance_m | speed_p95_pct | vla_p95_deg | hla_p95_deg | worst_ratio | passes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2+6@1750 | centre | 0.142 | 0.5 | 0.08 | 0.20 | 0.26 | 0.51 | yes |
| 2+6@1750 | centre | 0.142 | 0.6 | 0.07 | 0.20 | 0.24 | 0.49 | yes |
| 2+6@1750 | centre | 0.142 | 0.7 | 0.06 | 0.20 | 0.26 | 0.52 | yes |
| 2+6@1750 | enclosure | 0.167 | 0.5 | 0.10 | 0.20 | 0.28 | 0.56 | yes |
| 2+6@1750 | enclosure | 0.167 | 0.6 | 0.08 | 0.20 | 0.25 | 0.51 | yes |
| 2+6@1750 | enclosure | 0.167 | 0.7 | 0.08 | 0.20 | 0.29 | 0.57 | yes |
| 2+5@2000 | centre | 0.141 | 0.5 | 0.10 | 0.20 | 0.28 | 0.56 | yes |
| 2+5@2000 | centre | 0.141 | 0.6 | 0.08 | 0.20 | 0.26 | 0.52 | yes |
| 2+5@2000 | centre | 0.141 | 0.7 | 0.08 | 0.20 | 0.29 | 0.59 | yes |
| 2+5@2000 | enclosure | 0.166 | 0.5 | 0.12 | 0.20 | 0.30 | 0.60 | yes |
| 2+5@2000 | enclosure | 0.166 | 0.6 | 0.09 | 0.20 | 0.28 | 0.55 | yes |
| 2+5@2000 | enclosure | 0.166 | 0.7 | 0.09 | 0.20 | 0.32 | 0.64 | yes |

## Rendered moving ball images (measured): centre error of the reference estimator at each distance

File: `rendered_centres.csv`.

spread: the pooled standard deviation of the x and y errors about the mean of each camera and shot class. bias_x, bias_y: the mean error of each camera (both classes). bias_r: the mean radius error. As table pattern_rendered_centres of the design.

| plan | strobe | distance_m | images | spread_px | bias_x_a_px | bias_x_b_px | bias_y_a_px | bias_y_b_px | bias_r_px |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2+6@1750 | centre | 0.5 | 314 | 0.185 | 0.860 | -0.961 | -0.427 | -0.613 | -1.008 |
| 2+6@1750 | centre | 0.6 | 333 | 0.112 | 0.692 | -0.738 | -0.333 | -0.416 | -0.840 |
| 2+6@1750 | centre | 0.7 | 365 | 0.123 | 0.461 | -0.542 | -0.235 | -0.313 | -0.696 |
| 2+6@1750 | centre-wide | 0.7 | 365 | 0.089 | 0.576 | -0.617 | -0.284 | -0.340 | -0.813 |
| 2+6@1750 | enclosure | 0.5 | 314 | 0.222 | 1.033 | -0.695 | 1.061 | 0.834 | -1.141 |
| 2+6@1750 | enclosure | 0.6 | 333 | 0.143 | 0.721 | -0.548 | 0.736 | 0.600 | -0.884 |
| 2+6@1750 | enclosure | 0.7 | 365 | 0.128 | 0.451 | -0.319 | 0.533 | 0.390 | -0.676 |
| 2+5@2000 | centre | 0.5 | 265 | 0.177 | 0.889 | -0.964 | -0.433 | -0.618 | -1.021 |
| 2+5@2000 | centre | 0.6 | 289 | 0.121 | 0.685 | -0.733 | -0.334 | -0.425 | -0.839 |
| 2+5@2000 | centre | 0.7 | 312 | 0.123 | 0.463 | -0.535 | -0.233 | -0.306 | -0.694 |
| 2+5@2000 | centre-wide | 0.7 | 312 | 0.087 | 0.573 | -0.609 | -0.279 | -0.338 | -0.816 |
| 2+5@2000 | enclosure | 0.5 | 265 | 0.218 | 1.058 | -0.700 | 1.060 | 0.850 | -1.152 |
| 2+5@2000 | enclosure | 0.6 | 289 | 0.140 | 0.712 | -0.540 | 0.740 | 0.606 | -0.883 |
| 2+5@2000 | enclosure | 0.7 | 312 | 0.133 | 0.457 | -0.317 | 0.529 | 0.391 | -0.676 |

## Rendered moving ball images (measured): bias and spread of the centre (reference estimator)

File: `rendered_summary.csv`.

bias: the mean error (the estimated circle centre minus the true circle centre in the raw image; with lens distortion the true circle is the circle of the distorted outline). std: the standard deviation about the bias. psf: the lens blur for one focus at 0.583 m and F2.0 with the focal length of the unit. strobe `centre`: between the cameras, 0.05 m above the baseline (the strobe of the design tables). `enclosure`: 0.10 m below the centre of the baseline (the strobe board of the enclosure). `centre-wide`: `centre` with a flash width of 12 us x (D / 0.5)^2. For each strobe position the brightest moving ball pixel is 220 DN at 0.5 m without noise; the energy is the same at all distances.

| plan | strobe | distance_m | shot_class | camera | n | bias_x_px | bias_y_px | bias_r_px | std_x_px | std_y_px | std_r_px | peak_dn | mean_dn | psf_px |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2+6@1750 | centre | 0.5 | driver | a | 59 | 0.88 | -0.48 | -0.99 | 0.27 | 0.11 | 0.13 | 243 | 169 | 0.31 |
| 2+6@1750 | centre | 0.5 | driver | b | 63 | -0.92 | -0.63 | -1.05 | 0.26 | 0.15 | 0.11 | 248 | 167 | 0.31 |
| 2+6@1750 | centre | 0.5 | short_iron | a | 96 | 0.85 | -0.39 | -0.95 | 0.26 | 0.09 | 0.12 | 250 | 174 | 0.31 |
| 2+6@1750 | centre | 0.5 | short_iron | b | 96 | -0.99 | -0.60 | -1.04 | 0.15 | 0.13 | 0.06 | 250 | 173 | 0.31 |
| 2+6@1750 | centre | 0.6 | driver | a | 73 | 0.66 | -0.35 | -0.83 | 0.20 | 0.06 | 0.09 | 171 | 118 | 0.24 |
| 2+6@1750 | centre | 0.6 | driver | b | 68 | -0.72 | -0.43 | -0.86 | 0.15 | 0.07 | 0.07 | 171 | 119 | 0.24 |
| 2+6@1750 | centre | 0.6 | short_iron | a | 96 | 0.71 | -0.32 | -0.83 | 0.13 | 0.05 | 0.05 | 172 | 121 | 0.24 |
| 2+6@1750 | centre | 0.6 | short_iron | b | 96 | -0.75 | -0.41 | -0.84 | 0.10 | 0.07 | 0.04 | 174 | 121 | 0.24 |
| 2+6@1750 | centre | 0.7 | driver | a | 93 | 0.43 | -0.24 | -0.68 | 0.18 | 0.06 | 0.08 | 125 | 86 | 0.31 |
| 2+6@1750 | centre | 0.7 | driver | b | 80 | -0.49 | -0.32 | -0.71 | 0.19 | 0.06 | 0.09 | 124 | 88 | 0.31 |
| 2+6@1750 | centre | 0.7 | short_iron | a | 96 | 0.49 | -0.23 | -0.67 | 0.19 | 0.05 | 0.08 | 129 | 89 | 0.31 |
| 2+6@1750 | centre | 0.7 | short_iron | b | 96 | -0.58 | -0.31 | -0.72 | 0.07 | 0.06 | 0.03 | 128 | 89 | 0.31 |
| 2+6@1750 | centre-wide | 0.7 | driver | a | 93 | 0.55 | -0.29 | -0.83 | 0.15 | 0.06 | 0.09 | 248 | 172 | 0.31 |
| 2+6@1750 | centre-wide | 0.7 | driver | b | 80 | -0.62 | -0.37 | -0.89 | 0.11 | 0.06 | 0.06 | 250 | 176 | 0.31 |
| 2+6@1750 | centre-wide | 0.7 | short_iron | a | 96 | 0.60 | -0.28 | -0.77 | 0.10 | 0.04 | 0.04 | 251 | 178 | 0.31 |
| 2+6@1750 | centre-wide | 0.7 | short_iron | b | 96 | -0.62 | -0.31 | -0.77 | 0.08 | 0.05 | 0.03 | 251 | 178 | 0.31 |
| 2+6@1750 | enclosure | 0.5 | driver | a | 59 | 1.01 | 1.06 | -1.27 | 0.28 | 0.15 | 0.13 | 231 | 155 | 0.31 |
| 2+6@1750 | enclosure | 0.5 | driver | b | 63 | -0.68 | 0.89 | -1.06 | 0.38 | 0.10 | 0.19 | 231 | 154 | 0.31 |
| 2+6@1750 | enclosure | 0.5 | short_iron | a | 96 | 1.05 | 1.06 | -1.24 | 0.14 | 0.15 | 0.07 | 228 | 156 | 0.31 |
| 2+6@1750 | enclosure | 0.5 | short_iron | b | 96 | -0.70 | 0.80 | -1.02 | 0.31 | 0.14 | 0.17 | 230 | 156 | 0.31 |
| 2+6@1750 | enclosure | 0.6 | driver | a | 73 | 0.69 | 0.75 | -0.94 | 0.15 | 0.10 | 0.08 | 160 | 108 | 0.24 |
| 2+6@1750 | enclosure | 0.6 | driver | b | 68 | -0.49 | 0.60 | -0.81 | 0.31 | 0.12 | 0.18 | 161 | 110 | 0.24 |
| 2+6@1750 | enclosure | 0.6 | short_iron | a | 96 | 0.75 | 0.72 | -0.93 | 0.06 | 0.11 | 0.04 | 158 | 110 | 0.24 |
| 2+6@1750 | enclosure | 0.6 | short_iron | b | 96 | -0.59 | 0.60 | -0.85 | 0.15 | 0.08 | 0.08 | 157 | 111 | 0.24 |
| 2+6@1750 | enclosure | 0.7 | driver | a | 93 | 0.43 | 0.56 | -0.73 | 0.10 | 0.13 | 0.06 | 118 | 79 | 0.31 |
| 2+6@1750 | enclosure | 0.7 | driver | b | 80 | -0.24 | 0.38 | -0.59 | 0.27 | 0.08 | 0.15 | 117 | 81 | 0.31 |
| 2+6@1750 | enclosure | 0.7 | short_iron | a | 96 | 0.47 | 0.51 | -0.71 | 0.08 | 0.13 | 0.06 | 115 | 82 | 0.31 |
| 2+6@1750 | enclosure | 0.7 | short_iron | b | 96 | -0.38 | 0.40 | -0.65 | 0.09 | 0.05 | 0.05 | 116 | 82 | 0.31 |
| 2+5@2000 | centre | 0.5 | driver | a | 50 | 0.90 | -0.48 | -1.01 | 0.25 | 0.12 | 0.11 | 244 | 172 | 0.31 |
| 2+5@2000 | centre | 0.5 | driver | b | 55 | -0.94 | -0.65 | -1.08 | 0.25 | 0.14 | 0.10 | 245 | 170 | 0.31 |
| 2+5@2000 | centre | 0.5 | short_iron | a | 80 | 0.88 | -0.40 | -0.97 | 0.23 | 0.09 | 0.11 | 252 | 172 | 0.31 |
| 2+5@2000 | centre | 0.5 | short_iron | b | 80 | -0.98 | -0.60 | -1.04 | 0.15 | 0.14 | 0.06 | 251 | 172 | 0.31 |
| 2+5@2000 | centre | 0.6 | driver | a | 66 | 0.66 | -0.35 | -0.83 | 0.19 | 0.06 | 0.08 | 170 | 118 | 0.24 |
| 2+5@2000 | centre | 0.6 | driver | b | 63 | -0.71 | -0.45 | -0.87 | 0.18 | 0.08 | 0.07 | 170 | 119 | 0.24 |
| 2+5@2000 | centre | 0.6 | short_iron | a | 80 | 0.71 | -0.32 | -0.82 | 0.15 | 0.05 | 0.06 | 175 | 121 | 0.24 |
| 2+5@2000 | centre | 0.6 | short_iron | b | 80 | -0.75 | -0.41 | -0.84 | 0.11 | 0.07 | 0.05 | 173 | 121 | 0.24 |
| 2+5@2000 | centre | 0.7 | driver | a | 80 | 0.43 | -0.24 | -0.68 | 0.20 | 0.07 | 0.09 | 125 | 87 | 0.31 |
| 2+5@2000 | centre | 0.7 | driver | b | 72 | -0.49 | -0.31 | -0.70 | 0.19 | 0.05 | 0.09 | 127 | 88 | 0.31 |
| 2+5@2000 | centre | 0.7 | short_iron | a | 80 | 0.49 | -0.23 | -0.68 | 0.17 | 0.05 | 0.07 | 125 | 89 | 0.31 |
| 2+5@2000 | centre | 0.7 | short_iron | b | 80 | -0.58 | -0.30 | -0.72 | 0.07 | 0.05 | 0.03 | 124 | 89 | 0.31 |
| 2+5@2000 | centre-wide | 0.7 | driver | a | 80 | 0.55 | -0.29 | -0.84 | 0.15 | 0.06 | 0.09 | 248 | 174 | 0.31 |
| 2+5@2000 | centre-wide | 0.7 | driver | b | 72 | -0.61 | -0.37 | -0.89 | 0.11 | 0.06 | 0.06 | 247 | 176 | 0.31 |
| 2+5@2000 | centre-wide | 0.7 | short_iron | a | 80 | 0.60 | -0.27 | -0.77 | 0.10 | 0.03 | 0.03 | 243 | 177 | 0.31 |
| 2+5@2000 | centre-wide | 0.7 | short_iron | b | 80 | -0.61 | -0.31 | -0.77 | 0.07 | 0.05 | 0.04 | 245 | 177 | 0.31 |
| 2+5@2000 | enclosure | 0.5 | driver | a | 50 | 1.05 | 1.08 | -1.29 | 0.26 | 0.15 | 0.12 | 233 | 158 | 0.31 |
| 2+5@2000 | enclosure | 0.5 | driver | b | 55 | -0.68 | 0.89 | -1.06 | 0.40 | 0.12 | 0.20 | 234 | 157 | 0.31 |
| 2+5@2000 | enclosure | 0.5 | short_iron | a | 80 | 1.07 | 1.05 | -1.24 | 0.13 | 0.15 | 0.07 | 231 | 156 | 0.31 |
| 2+5@2000 | enclosure | 0.5 | short_iron | b | 80 | -0.71 | 0.82 | -1.04 | 0.30 | 0.09 | 0.14 | 233 | 156 | 0.31 |
| 2+5@2000 | enclosure | 0.6 | driver | a | 66 | 0.69 | 0.76 | -0.95 | 0.15 | 0.10 | 0.07 | 161 | 109 | 0.24 |
| 2+5@2000 | enclosure | 0.6 | driver | b | 63 | -0.47 | 0.60 | -0.80 | 0.30 | 0.07 | 0.17 | 159 | 110 | 0.24 |
| 2+5@2000 | enclosure | 0.6 | short_iron | a | 80 | 0.73 | 0.72 | -0.92 | 0.06 | 0.11 | 0.05 | 160 | 110 | 0.24 |
| 2+5@2000 | enclosure | 0.6 | short_iron | b | 80 | -0.60 | 0.61 | -0.85 | 0.14 | 0.07 | 0.07 | 159 | 110 | 0.24 |
| 2+5@2000 | enclosure | 0.7 | driver | a | 80 | 0.44 | 0.56 | -0.74 | 0.11 | 0.13 | 0.07 | 118 | 80 | 0.31 |
| 2+5@2000 | enclosure | 0.7 | driver | b | 72 | -0.24 | 0.38 | -0.60 | 0.28 | 0.09 | 0.16 | 118 | 81 | 0.31 |
| 2+5@2000 | enclosure | 0.7 | short_iron | a | 80 | 0.47 | 0.50 | -0.71 | 0.07 | 0.12 | 0.05 | 114 | 82 | 0.31 |
| 2+5@2000 | enclosure | 0.7 | short_iron | b | 80 | -0.38 | 0.40 | -0.65 | 0.09 | 0.06 | 0.06 | 114 | 82 | 0.31 |

## Rendered shots (measured): shot values from the reference estimator (end to end)

File: `rendered_e2e.csv`.

Only the flashes after the launch are rendered. The centres of the reference estimator, the correction of the sphere image (vision-design 8.3 step 1; with lens distortion the inversion of the analysis, `flopshot.analysis.geometry.sphere_from_circles`), the triangulation and the fit with the true lens of each camera. 16 shots for each row. No calibration terms (the true aim and level, no error of the camera calibration).

| plan | strobe | distance_m | shot_class | shots | mean_used | speed_mean_pct | speed_std_pct | speed_p95_pct | vla_mean_deg | vla_std_deg | vla_p95_deg | hla_mean_deg | hla_std_deg | hla_p95_deg |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2+6@1750 | centre | 0.5 | driver | 16 | 3.7 | -0.285 | 0.028 | 0.333 | -0.004 | 0.004 | 0.009 | -0.046 | 0.028 | 0.090 |
| 2+6@1750 | centre | 0.5 | short_iron | 16 | 6.0 | -0.295 | 0.010 | 0.307 | -0.000 | 0.004 | 0.007 | -0.028 | 0.017 | 0.053 |
| 2+6@1750 | centre | 0.6 | driver | 16 | 4.2 | -0.251 | 0.019 | 0.275 | -0.002 | 0.002 | 0.004 | -0.026 | 0.023 | 0.064 |
| 2+6@1750 | centre | 0.6 | short_iron | 16 | 6.0 | -0.258 | 0.011 | 0.274 | -0.005 | 0.003 | 0.008 | 0.025 | 0.015 | 0.049 |
| 2+6@1750 | centre | 0.7 | driver | 16 | 5.0 | -0.173 | 0.015 | 0.198 | -0.003 | 0.004 | 0.008 | -0.006 | 0.020 | 0.038 |
| 2+6@1750 | centre | 0.7 | short_iron | 16 | 6.0 | -0.187 | 0.014 | 0.205 | -0.010 | 0.003 | 0.014 | 0.066 | 0.017 | 0.087 |
| 2+6@1750 | centre-wide | 0.7 | driver | 16 | 5.0 | -0.248 | 0.012 | 0.265 | -0.000 | 0.003 | 0.006 | -0.008 | 0.015 | 0.029 |
| 2+6@1750 | centre-wide | 0.7 | short_iron | 16 | 6.0 | -0.241 | 0.010 | 0.258 | -0.007 | 0.003 | 0.011 | 0.048 | 0.016 | 0.072 |
| 2+6@1750 | enclosure | 0.5 | driver | 16 | 3.7 | -0.303 | 0.027 | 0.338 | 0.002 | 0.008 | 0.017 | -0.012 | 0.030 | 0.064 |
| 2+6@1750 | enclosure | 0.5 | short_iron | 16 | 6.0 | -0.273 | 0.019 | 0.300 | 0.009 | 0.006 | 0.018 | 0.038 | 0.021 | 0.069 |
| 2+6@1750 | enclosure | 0.6 | driver | 16 | 4.2 | -0.195 | 0.032 | 0.235 | 0.002 | 0.004 | 0.007 | -0.027 | 0.020 | 0.060 |
| 2+6@1750 | enclosure | 0.6 | short_iron | 16 | 6.0 | -0.222 | 0.009 | 0.234 | 0.012 | 0.005 | 0.018 | 0.027 | 0.015 | 0.055 |
| 2+6@1750 | enclosure | 0.7 | driver | 16 | 5.0 | -0.119 | 0.021 | 0.147 | 0.006 | 0.005 | 0.012 | -0.001 | 0.024 | 0.045 |
| 2+6@1750 | enclosure | 0.7 | short_iron | 16 | 6.0 | -0.155 | 0.017 | 0.179 | 0.014 | 0.006 | 0.023 | 0.045 | 0.025 | 0.080 |
| 2+5@2000 | centre | 0.5 | driver | 16 | 3.1 | -0.285 | 0.022 | 0.312 | -0.001 | 0.005 | 0.007 | -0.038 | 0.052 | 0.109 |
| 2+5@2000 | centre | 0.5 | short_iron | 16 | 5.0 | -0.290 | 0.011 | 0.304 | -0.005 | 0.004 | 0.010 | -0.002 | 0.024 | 0.041 |
| 2+5@2000 | centre | 0.6 | driver | 16 | 3.9 | -0.238 | 0.016 | 0.257 | -0.001 | 0.003 | 0.006 | -0.028 | 0.026 | 0.067 |
| 2+5@2000 | centre | 0.6 | short_iron | 16 | 5.0 | -0.251 | 0.017 | 0.272 | -0.005 | 0.004 | 0.010 | 0.050 | 0.026 | 0.086 |
| 2+5@2000 | centre | 0.7 | driver | 16 | 4.5 | -0.165 | 0.022 | 0.193 | -0.002 | 0.003 | 0.006 | -0.011 | 0.016 | 0.034 |
| 2+5@2000 | centre | 0.7 | short_iron | 16 | 5.0 | -0.191 | 0.016 | 0.212 | -0.008 | 0.003 | 0.012 | 0.067 | 0.019 | 0.085 |
| 2+5@2000 | centre-wide | 0.7 | driver | 16 | 4.5 | -0.246 | 0.014 | 0.263 | -0.001 | 0.002 | 0.005 | -0.017 | 0.014 | 0.038 |
| 2+5@2000 | centre-wide | 0.7 | short_iron | 16 | 5.0 | -0.237 | 0.012 | 0.249 | -0.006 | 0.003 | 0.009 | 0.049 | 0.025 | 0.085 |
| 2+5@2000 | enclosure | 0.5 | driver | 16 | 3.1 | -0.315 | 0.038 | 0.359 | 0.006 | 0.013 | 0.022 | -0.000 | 0.050 | 0.087 |
| 2+5@2000 | enclosure | 0.5 | short_iron | 16 | 5.0 | -0.292 | 0.014 | 0.310 | 0.014 | 0.005 | 0.021 | 0.057 | 0.032 | 0.097 |
| 2+5@2000 | enclosure | 0.6 | driver | 16 | 3.9 | -0.194 | 0.027 | 0.230 | 0.001 | 0.006 | 0.011 | -0.024 | 0.029 | 0.072 |
| 2+5@2000 | enclosure | 0.6 | short_iron | 16 | 5.0 | -0.225 | 0.010 | 0.243 | 0.012 | 0.007 | 0.024 | 0.047 | 0.026 | 0.088 |
| 2+5@2000 | enclosure | 0.7 | driver | 16 | 4.5 | -0.124 | 0.027 | 0.156 | 0.005 | 0.004 | 0.010 | -0.009 | 0.025 | 0.040 |
| 2+5@2000 | enclosure | 0.7 | short_iron | 16 | 5.0 | -0.158 | 0.013 | 0.181 | 0.016 | 0.005 | 0.025 | 0.046 | 0.029 | 0.096 |

## Rendered fixture balls (measured): centre error (reference estimator)

File: `fixture_rendered.csv`.

Calibration frames with one flash of the shot width, the same strobe as the shots. The mean of `frames` frames. After the correction of the sphere image. rms_total: sqrt(mean(dx^2 + dy^2) / 2) of all balls and cameras: the value that requirement FX-1 limits. fit_rms_x: the same without the correction (circle centre minus the true circle centre, x only). fx1: requirement FX-1 of this unit at this distance (table fixture_fx1; the design table gives the value at 0.7 m in each row). aim_err, level_err: the largest error of the aim and of the level, and scale_err the mean scale error, that these centre errors give through the linear fit of the fixture solver (limits of the specification 14.3: 0.1 degree and 0.3 %).

| strobe | distance_m | frames | n | bias_x_px | bias_y_px | std_x_px | std_y_px | rms_total_px | max_abs_px | bias_r_px | fit_rms_x_px | peak_dn | fx1_px | aim_err_deg | level_err_deg | scale_err_pct |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| centre | 0.5 | 1 | 24 | -0.066 | -1.091 | 0.884 | 0.439 | 1.031 | 2.260 | -1.311 | 0.869 | 224 | 0.321 | 0.162 | 0.167 | -0.243 |
| centre | 0.5 | 8 | 24 | -0.063 | -1.075 | 0.863 | 0.431 | 1.013 | 2.184 | -1.289 | 0.848 | 220 | 0.321 | 0.149 | 0.152 | -0.235 |
| centre | 0.6 | 1 | 24 | -0.064 | -0.927 | 0.651 | 0.337 | 0.830 | 1.637 | -1.128 | 0.641 | 156 | 0.275 | 0.193 | 0.180 | -0.245 |
| centre | 0.6 | 8 | 24 | -0.060 | -0.909 | 0.630 | 0.325 | 0.810 | 1.591 | -1.105 | 0.620 | 152 | 0.275 | 0.194 | 0.175 | -0.236 |
| centre | 0.7 | 1 | 24 | -0.074 | -0.784 | 0.471 | 0.277 | 0.673 | 1.299 | -0.980 | 0.467 | 114 | 0.241 | 0.162 | 0.150 | -0.207 |
| centre | 0.7 | 8 | 24 | -0.093 | -0.752 | 0.453 | 0.255 | 0.646 | 1.236 | -0.946 | 0.453 | 111 | 0.241 | 0.160 | 0.144 | -0.181 |
| enclosure | 0.5 | 1 | 24 | 0.023 | 0.139 | 1.326 | 0.416 | 0.967 | 1.765 | -1.537 | 1.298 | 223 | 0.321 | 0.128 | 0.124 | -0.400 |
| enclosure | 0.5 | 8 | 24 | -0.007 | 0.115 | 1.249 | 0.413 | 0.914 | 1.668 | -1.474 | 1.223 | 218 | 0.321 | 0.139 | 0.126 | -0.371 |
| enclosure | 0.6 | 1 | 24 | -0.037 | 0.073 | 0.805 | 0.284 | 0.594 | 1.120 | -1.121 | 0.789 | 153 | 0.275 | 0.158 | 0.127 | -0.305 |
| enclosure | 0.6 | 8 | 24 | -0.046 | 0.053 | 0.771 | 0.281 | 0.570 | 1.039 | -1.090 | 0.757 | 149 | 0.275 | 0.152 | 0.120 | -0.281 |
| enclosure | 0.7 | 1 | 24 | -0.029 | 0.009 | 0.498 | 0.194 | 0.371 | 0.762 | -0.881 | 0.488 | 111 | 0.241 | 0.151 | 0.101 | -0.229 |
| enclosure | 0.7 | 8 | 24 | -0.017 | -0.006 | 0.456 | 0.205 | 0.346 | 0.681 | -0.847 | 0.447 | 108 | 0.241 | 0.149 | 0.105 | -0.219 |

## Ball at rest with the tee and the mat (measured): reference estimator

File: `rest_centre.csv`.

4 frames (noise seeds) for each row: one driver shot (60 m/s, VLA 12 degrees), the first image after the impact 0.75 dt after it, the ball, the tee and the mat, the lens blur and the noise. found: the part of the frames in which the estimator gave a circle. saturated_fraction: the part of the pixels of the ball at rest at 255. region_ratio: the area of the region above the threshold that contains the ball / the area of the ball image. dx, dy, dr: the mean error of the circle (estimator minus the true circle) of the frames with a circle. tee_sector_excluded: no radial lines in 120 degrees around the down direction. As table rest_centre of the design.

| plan | strobe | distance_m | camera | tee_sector_excluded | frames | found | saturated_fraction | region_ratio | dx_px | dy_px | dr_px |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2+6@1750 | centre | 0.5 | a | no | 4 | 0.00 | 0.59 | 25.2 | - | - | - |
| 2+6@1750 | centre | 0.5 | a | yes | 4 | 0.00 | 0.59 | 25.2 | - | - | - |
| 2+6@1750 | centre | 0.5 | b | no | 4 | 0.00 | 0.58 | 31.0 | - | - | - |
| 2+6@1750 | centre | 0.5 | b | yes | 4 | 0.00 | 0.58 | 31.0 | - | - | - |
| 2+6@1750 | centre | 0.6 | a | no | 4 | 1.00 | 0.16 | 1.0 | -0.21 | 0.47 | -0.11 |
| 2+6@1750 | centre | 0.6 | a | yes | 4 | 1.00 | 0.16 | 1.0 | 0.38 | -1.23 | -1.38 |
| 2+6@1750 | centre | 0.6 | b | no | 4 | 1.00 | 0.16 | 1.0 | -0.35 | -0.23 | -0.53 |
| 2+6@1750 | centre | 0.6 | b | yes | 4 | 1.00 | 0.16 | 1.0 | -0.77 | -1.47 | -1.39 |
| 2+6@1750 | centre | 0.7 | a | no | 4 | 1.00 | 0.00 | 1.0 | -0.25 | 0.55 | -0.03 |
| 2+6@1750 | centre | 0.7 | a | yes | 4 | 1.00 | 0.00 | 1.0 | 0.29 | -1.27 | -1.32 |
| 2+6@1750 | centre | 0.7 | b | no | 4 | 1.00 | 0.00 | 1.0 | -0.31 | 0.02 | -0.44 |
| 2+6@1750 | centre | 0.7 | b | yes | 4 | 1.00 | 0.00 | 1.0 | -0.57 | -0.96 | -1.07 |
| 2+6@1750 | enclosure | 0.5 | a | no | 4 | 1.00 | 0.52 | 1.0 | 1.00 | 1.65 | -1.19 |
| 2+6@1750 | enclosure | 0.5 | a | yes | 4 | 1.00 | 0.52 | 1.0 | 1.33 | 0.36 | -1.81 |
| 2+6@1750 | enclosure | 0.5 | b | no | 4 | 1.00 | 0.52 | 1.0 | 0.08 | 0.94 | -0.74 |
| 2+6@1750 | enclosure | 0.5 | b | yes | 4 | 1.00 | 0.52 | 1.0 | -1.34 | -0.79 | -2.01 |
| 2+6@1750 | enclosure | 0.6 | a | no | 4 | 1.00 | 0.07 | 1.0 | 0.61 | 1.39 | -0.83 |
| 2+6@1750 | enclosure | 0.6 | a | yes | 4 | 1.00 | 0.07 | 1.0 | 0.80 | 0.03 | -1.44 |
| 2+6@1750 | enclosure | 0.6 | b | no | 4 | 1.00 | 0.07 | 1.0 | -0.14 | 0.87 | -0.64 |
| 2+6@1750 | enclosure | 0.6 | b | yes | 4 | 1.00 | 0.07 | 1.0 | -0.94 | -0.50 | -1.47 |
| 2+6@1750 | enclosure | 0.7 | a | no | 4 | 1.00 | 0.00 | 1.0 | 0.37 | 1.24 | -0.65 |
| 2+6@1750 | enclosure | 0.7 | a | yes | 4 | 1.00 | 0.00 | 1.0 | 0.53 | -0.22 | -1.32 |
| 2+6@1750 | enclosure | 0.7 | b | no | 4 | 1.00 | 0.00 | 1.0 | -0.21 | 0.84 | -0.62 |
| 2+6@1750 | enclosure | 0.7 | b | yes | 4 | 1.00 | 0.00 | 1.0 | -0.61 | -0.06 | -1.08 |
| 2+5@2000 | centre | 0.5 | a | no | 4 | 0.00 | 0.58 | 24.1 | - | - | - |
| 2+5@2000 | centre | 0.5 | a | yes | 4 | 0.00 | 0.58 | 24.1 | - | - | - |
| 2+5@2000 | centre | 0.5 | b | no | 4 | 0.00 | 0.57 | 29.2 | - | - | - |
| 2+5@2000 | centre | 0.5 | b | yes | 4 | 0.00 | 0.57 | 29.2 | - | - | - |
| 2+5@2000 | centre | 0.6 | a | no | 4 | 1.00 | 0.16 | 1.0 | -0.23 | 0.48 | -0.09 |
| 2+5@2000 | centre | 0.6 | a | yes | 4 | 1.00 | 0.16 | 1.0 | 0.39 | -1.26 | -1.39 |
| 2+5@2000 | centre | 0.6 | b | no | 4 | 1.00 | 0.15 | 1.0 | -0.36 | -0.23 | -0.54 |
| 2+5@2000 | centre | 0.6 | b | yes | 4 | 1.00 | 0.15 | 1.0 | -0.78 | -1.45 | -1.39 |
| 2+5@2000 | centre | 0.7 | a | no | 4 | 1.00 | 0.00 | 1.0 | -0.25 | 0.56 | -0.02 |
| 2+5@2000 | centre | 0.7 | a | yes | 4 | 1.00 | 0.00 | 1.0 | 0.31 | -1.30 | -1.34 |
| 2+5@2000 | centre | 0.7 | b | no | 4 | 1.00 | 0.00 | 1.0 | -0.31 | -0.01 | -0.46 |
| 2+5@2000 | centre | 0.7 | b | yes | 4 | 1.00 | 0.00 | 1.0 | -0.57 | -0.97 | -1.07 |
| 2+5@2000 | enclosure | 0.5 | a | no | 4 | 1.00 | 0.52 | 1.0 | 1.01 | 1.66 | -1.20 |
| 2+5@2000 | enclosure | 0.5 | a | yes | 4 | 1.00 | 0.52 | 1.0 | 1.33 | 0.35 | -1.82 |
| 2+5@2000 | enclosure | 0.5 | b | no | 4 | 1.00 | 0.52 | 1.0 | 0.07 | 0.91 | -0.73 |
| 2+5@2000 | enclosure | 0.5 | b | yes | 4 | 1.00 | 0.52 | 1.0 | -1.34 | -0.79 | -2.00 |
| 2+5@2000 | enclosure | 0.6 | a | no | 4 | 1.00 | 0.07 | 1.0 | 0.60 | 1.36 | -0.82 |
| 2+5@2000 | enclosure | 0.6 | a | yes | 4 | 1.00 | 0.07 | 1.0 | 0.76 | 0.01 | -1.41 |
| 2+5@2000 | enclosure | 0.6 | b | no | 4 | 1.00 | 0.07 | 1.0 | -0.15 | 0.85 | -0.66 |
| 2+5@2000 | enclosure | 0.6 | b | yes | 4 | 1.00 | 0.07 | 1.0 | -0.91 | -0.46 | -1.45 |
| 2+5@2000 | enclosure | 0.7 | a | no | 4 | 1.00 | 0.00 | 1.0 | 0.36 | 1.22 | -0.65 |
| 2+5@2000 | enclosure | 0.7 | a | yes | 4 | 1.00 | 0.00 | 1.0 | 0.52 | -0.22 | -1.30 |
| 2+5@2000 | enclosure | 0.7 | b | no | 4 | 1.00 | 0.00 | 1.0 | -0.22 | 0.81 | -0.61 |
| 2+5@2000 | enclosure | 0.7 | b | yes | 4 | 1.00 | 0.00 | 1.0 | -0.63 | -0.13 | -1.10 |

## Ball at rest with the tee and the mat (measured): error of the position

File: `rest_position.csv`.

The corrected centres of the two cameras, triangulated, minus the true centre, in the fixture frame, the mean of the frames in which both cameras gave a circle. launch_us_err_60: the error of the launch time that this position gives for a ball of 60 m/s. As table rest_position of the design.

| plan | strobe | distance_m | tee_sector_excluded | frames | found | err_x_mm | err_y_mm | err_z_mm | launch_us_err_60 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2+6@1750 | centre | 0.5 | no | 4 | 0.00 | - | - | - | - |
| 2+6@1750 | centre | 0.5 | yes | 4 | 0.00 | - | - | - | - |
| 2+6@1750 | centre | 0.6 | no | 4 | 1.00 | -0.06 | -0.27 | -0.04 | -1 |
| 2+6@1750 | centre | 0.6 | yes | 4 | 1.00 | 0.41 | -1.47 | 0.78 | 9 |
| 2+6@1750 | centre | 0.7 | no | 4 | 1.00 | -0.10 | -0.20 | -0.14 | -2 |
| 2+6@1750 | centre | 0.7 | yes | 4 | 1.00 | 0.43 | -1.46 | 0.74 | 10 |
| 2+6@1750 | enclosure | 0.5 | no | 4 | 1.00 | 0.42 | -0.67 | -0.41 | 5 |
| 2+6@1750 | enclosure | 0.5 | yes | 4 | 1.00 | 0.74 | -2.31 | 0.38 | 13 |
| 2+6@1750 | enclosure | 0.6 | no | 4 | 1.00 | 0.37 | -0.84 | -0.42 | 5 |
| 2+6@1750 | enclosure | 0.6 | yes | 4 | 1.00 | 0.68 | -2.14 | 0.35 | 12 |
| 2+6@1750 | enclosure | 0.7 | no | 4 | 1.00 | 0.33 | -0.91 | -0.46 | 4 |
| 2+6@1750 | enclosure | 0.7 | yes | 4 | 1.00 | 0.60 | -1.86 | 0.26 | 11 |
| 2+5@2000 | centre | 0.5 | no | 4 | 0.00 | - | - | - | - |
| 2+5@2000 | centre | 0.5 | yes | 4 | 0.00 | - | - | - | - |
| 2+5@2000 | centre | 0.6 | no | 4 | 1.00 | -0.06 | -0.27 | -0.04 | -1 |
| 2+5@2000 | centre | 0.6 | yes | 4 | 1.00 | 0.42 | -1.50 | 0.79 | 10 |
| 2+5@2000 | centre | 0.7 | no | 4 | 1.00 | -0.10 | -0.21 | -0.13 | -2 |
| 2+5@2000 | centre | 0.7 | yes | 4 | 1.00 | 0.45 | -1.48 | 0.75 | 10 |
| 2+5@2000 | enclosure | 0.5 | no | 4 | 1.00 | 0.42 | -0.68 | -0.41 | 5 |
| 2+5@2000 | enclosure | 0.5 | yes | 4 | 1.00 | 0.74 | -2.32 | 0.39 | 13 |
| 2+5@2000 | enclosure | 0.6 | no | 4 | 1.00 | 0.37 | -0.85 | -0.41 | 5 |
| 2+5@2000 | enclosure | 0.6 | yes | 4 | 1.00 | 0.65 | -2.06 | 0.33 | 12 |
| 2+5@2000 | enclosure | 0.7 | no | 4 | 1.00 | 0.33 | -0.92 | -0.45 | 4 |
| 2+5@2000 | enclosure | 0.7 | yes | 4 | 1.00 | 0.60 | -1.89 | 0.28 | 11 |

## Monte Carlo of the two patterns (measured): each case

File: `accuracy.csv`.

10000 trials each, with the calibration terms (aim and level 0.1 degree). p95: the 95th percentile of the absolute error. Targets (Vision 4): speed 1 %, VLA 0.5 degree, HLA 0.5 degree for 95 of 100 shots. mean_used: the mean number of images in the fit. The centre error sigma_c is in the raw image (with the lens distortion); the triangulation uses the lens of each camera without an error of the camera calibration.

120 rows (CSV file only).

## Rendered moving ball images (measured): the error of each centre

File: `rendered_images.csv`.

4433 rows (CSV file only).
