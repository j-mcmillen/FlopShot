# Camera geometry study: the tables of one unit (design)

Made by `python -m flopshot.synth.study --unit design` (issue #218). Do not edit: run the command again. The document `software/docs/camera-geometry-study.md` explains the tables.

Unit: the arrangement that the owner decided on 10 December 2026 (0.25 m, toed, the axes cross at 0.60 m) with the nominal lens (f = 1333.3 px, no distortion).

All numbers are calculations on a model and on synthetic images. They are not measurements of the accuracy of the unit. The Monte Carlo and the rendered images use the true lens of each camera: an error of the camera calibration is not in the numbers.

**This run is not complete. Stages that are not in these tables: fixture_rendered_centre, fixture_rendered_enclosure, rest_2-6-1750, rest_2-5-2000, spread.**

## Summary (design)

File: `summary.csv`.

Each value comes from the table that the item names.

| item | value |
| --- | --- |
| baseline mm (unit) | 250.00 |
| turn of camera A and camera B deg (unit) | 11.77 and 11.77 |
| common view at 0.5 m along the target line m (views, true outline) | -0.080 to 0.370 |
| common view at 0.7 m along the target line m (views, true outline) | -0.080 to 0.470 |
| requirement FX-1 at 0.5 m px (fixture_fx1) | 0.321 |
| requirement FX-1 at 0.6 m px (fixture_fx1) | 0.273 |
| requirement FX-1 at 0.7 m px (fixture_fx1) | 0.239 |
| 2+6@1750: largest part of a target, sigma_c 0.25 px (accuracy_worst) | 0.76 |
| 2+6@1750: largest sigma_c px, distances all (sigma_c_max) | 0.35 |
| 2+6@1750: largest sigma_c px, distances 0.5 and 0.7 (sigma_c_max) | 0.35 |
| 2+6@1750, strobe centre: spread of a moving ball centre px (rendered_centres, all distances) | 0.264 |
| 2+6@1750, strobe centre: strobe energy for 220 DN at 0.5 m (e_per_us_at_ref) | 670.0 |
| 2+6@1750, strobe enclosure: spread of a moving ball centre px (rendered_centres, all distances) | 0.330 |
| 2+6@1750, strobe enclosure: strobe energy for 220 DN at 0.5 m (e_per_us_at_ref) | 632.8 |
| 2+5@2000: largest part of a target, sigma_c 0.25 px (accuracy_worst) | 0.89 |
| 2+5@2000: largest sigma_c px, distances all (sigma_c_max) | 0.25 |
| 2+5@2000: largest sigma_c px, distances 0.5 and 0.7 (sigma_c_max) | 0.30 |
| 2+5@2000, strobe centre: spread of a moving ball centre px (rendered_centres, all distances) | 0.227 |
| 2+5@2000, strobe centre: strobe energy for 220 DN at 0.5 m (e_per_us_at_ref) | 670.0 |
| 2+5@2000, strobe enclosure: spread of a moving ball centre px (rendered_centres, all distances) | 0.278 |
| 2+5@2000, strobe enclosure: strobe energy for 220 DN at 0.5 m (e_per_us_at_ref) | 632.8 |

## The unit: design

File: `unit.csv`.

Source: the arrangement that the owner decided on 10 December 2026 (0.25 m, toed, the axes cross at 0.60 m) with the nominal lens (f = 1333.3 px, no distortion). The turn of each camera is toward the other camera, in the rig frame (x along the baseline, z the mean direction of the two optical axes). Distortion at the corners: the distance between a corner of the raw image and the pinhole position of the same line of sight (smallest and largest of the four corners).

| item | camera_a | camera_b |
| --- | --- | --- |
| focal length fx px | 1333.3 | 1333.3 |
| focal length fy px | 1333.3 | 1333.3 |
| image centre x px | 639.5 | 639.5 |
| image centre y px | 399.5 | 399.5 |
| k1 | 0.0000 | 0.0000 |
| k2 | 0.0000 | 0.0000 |
| distortion at the corners px | 0 to 0 | 0 to 0 |
| turn toward the other camera deg | 11.77 | 11.77 |
| baseline mm | 250.00 |  |
| angle between the optical axes deg | 23.54 |  |
| the optical axes cross in front of the baseline m | 0.600 |  |

## Placement and common view (design)

File: `views.csv`.

The placement of the study: the unit level, the baseline along the target line, the centre of the baseline 0.1 m above the mat, the tee 0.08 m from the left edge of the view of the placement rule. Intervals along the target line (fixture X, 30 mm above the mat); camera A position in the fixture frame. rule: the rule of the placement, the image of the ball centre with a margin of the pinhole radius f R / Z in the two images (`common_view_x`; the rule of the design tables and of the shot set profiles). common: the full TRUE outline of the ball is in the two images (with the lens distortion the ball image is smaller near the edges; without distortion the two rules are the same). common_z: the interval of heights at the view centre (true outline). camera_a, camera_b: the interval of which each point is in the image of one camera.

| distance_m | view_centre_x_m | cam_a_x_m | cam_a_y_m | rule_x_min_m | rule_x_max_m | rule_width_m | common_x_min_m | common_x_max_m | common_width_m | common_z_min_m | common_z_max_m | camera_a_x_min_m | camera_a_x_max_m | camera_b_x_min_m | camera_b_x_max_m |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.5 | 0.145 | 0.020 | -0.489 | -0.080 | 0.370 | 0.450 | -0.080 | 0.370 | 0.450 | -0.030 | 0.230 | -0.101 | 0.394 | -0.104 | 0.391 |
| 0.55 | 0.159 | 0.034 | -0.540 | -0.080 | 0.397 | 0.477 | -0.080 | 0.397 | 0.477 | -0.045 | 0.244 | -0.099 | 0.446 | -0.129 | 0.417 |
| 0.6 | 0.170 | 0.045 | -0.590 | -0.080 | 0.421 | 0.501 | -0.080 | 0.421 | 0.501 | -0.060 | 0.259 | -0.100 | 0.496 | -0.155 | 0.441 |
| 0.65 | 0.183 | 0.058 | -0.640 | -0.080 | 0.446 | 0.526 | -0.080 | 0.446 | 0.526 | -0.074 | 0.274 | -0.099 | 0.547 | -0.181 | 0.466 |
| 0.7 | 0.195 | 0.070 | -0.689 | -0.080 | 0.470 | 0.550 | -0.080 | 0.470 | 0.550 | -0.089 | 0.288 | -0.100 | 0.597 | -0.207 | 0.490 |

## Field of view of each camera (design)

File: `lens_view.csv`.

The angle from the optical axis to the middle of each edge of the image and to the corners, with the lens distortion (the line of sight of the edge of the outer pixel). horizontal = left + right, vertical = up + down. The window of the enclosure must not cut these angles.

| camera | left_deg | right_deg | horizontal_deg | up_deg | down_deg | vertical_deg | corner_min_deg | corner_max_deg |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| a | 25.6 | 25.6 | 51.3 | 16.7 | 16.7 | 33.4 | 29.5 | 29.5 |
| b | 25.6 | 25.6 | 51.3 | 16.7 | 16.7 | 33.4 | 29.5 | 29.5 |

## Ball image size (design)

File: `ball_size.csv`.

radius_axis: the pinhole radius f R / D on the optical axis (D: the session distance, f: fx of the camera). radius_tee, radius_view_centre, radius_view_end: the radius of the true circle of the ball image (with the lens distortion) of a ball on the target line at the tee, at the centre and at the far end of the common view. one_px: D / f. motion_60: the movement during one flash of 12 us at 60 m/s, on the optical axis.

| distance_m | camera | radius_axis_px | radius_tee_px | radius_view_centre_px | radius_view_end_px | one_px_mm | motion_60_px |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 0.5 | a | 56.9 | 61.2 | 56.7 | 54.2 | 0.375 | 1.92 |
| 0.5 | b | 56.9 | 54.7 | 56.7 | 65.1 | 0.375 | 1.92 |
| 0.6 | a | 47.4 | 51.3 | 47.4 | 45.1 | 0.450 | 1.60 |
| 0.6 | b | 47.4 | 45.5 | 47.4 | 54.1 | 0.450 | 1.60 |
| 0.7 | a | 40.6 | 44.2 | 40.7 | 38.7 | 0.525 | 1.37 |
| 0.7 | b | 40.6 | 39.0 | 40.7 | 46.3 | 0.525 | 1.37 |

## Requirement FX-1 (design; method of calibration-fixture-spec appendix A)

File: `fixture_fx1.csv`.

aim, level, scale and the distance error (1 sigma) for sigma_c = 0.1 px. FX-1: the largest sigma_c that gives aim and level of 0.1 degree or less and 3 x the scale uncertainty of 0.3 % or less. The placement of the study. The projection of each camera has its lens distortion.

| distance_m | aim_deg | level_deg | scale_pct | distance_err_mm | fx1_px | limited_by |
| --- | --- | --- | --- | --- | --- | --- |
| 0.5 | 0.031 | 0.029 | 0.026 | 0.143 | 0.321 | aim |
| 0.6 | 0.037 | 0.034 | 0.032 | 0.199 | 0.273 | aim |
| 0.7 | 0.042 | 0.039 | 0.037 | 0.265 | 0.239 | aim |

## Fixture in the view of the two cameras (design)

File: `fixture_view.csv`.

The four balls of the fixture (design positions). height: the camera height. shift: the unit along the target line from its nominal place. min_gap_ratio: the smallest gap between two ball outlines / the smaller radius (requirement 0.20, calibration-fixture-spec 6.3). min_edge_px: the smallest distance of a ball outline from the edge of an image. With lens distortion: the true outline in the raw image.

| distance_m | height_m | shift_m | all_in_view | min_gap_ratio | min_edge_px |
| --- | --- | --- | --- | --- | --- |
| 0.5 | 0.05 | -0.1 | yes | 0.87 | 199 |
| 0.5 | 0.05 | 0 | yes | 0.93 | 183 |
| 0.5 | 0.05 | 0.1 | no | 0.79 | -74 |
| 0.5 | 0.1 | -0.1 | yes | 0.97 | 151 |
| 0.5 | 0.1 | 0 | yes | 0.91 | 146 |
| 0.5 | 0.1 | 0.1 | no | 0.77 | -83 |
| 0.5 | 0.2 | -0.1 | no | 0.94 | -167 |
| 0.5 | 0.2 | 0 | no | 0.84 | -176 |
| 0.5 | 0.2 | 0.1 | no | 0.69 | -233 |
| 0.5 | 0.3 | -0.1 | no | 0.80 | -603 |
| 0.5 | 0.3 | 0 | no | 0.69 | -618 |
| 0.5 | 0.3 | 0.1 | no | 0.53 | -740 |
| 0.6 | 0.05 | -0.1 | yes | 0.97 | 231 |
| 0.6 | 0.05 | 0 | yes | 0.94 | 202 |
| 0.6 | 0.05 | 0.1 | no | 0.82 | -66 |
| 0.6 | 0.1 | -0.1 | yes | 1.01 | 197 |
| 0.6 | 0.1 | 0 | yes | 0.92 | 188 |
| 0.6 | 0.1 | 0.1 | no | 0.81 | -71 |
| 0.6 | 0.2 | -0.1 | no | 0.95 | -52 |
| 0.6 | 0.2 | 0 | no | 0.86 | -70 |
| 0.6 | 0.2 | 0.1 | no | 0.74 | -110 |
| 0.6 | 0.3 | -0.1 | no | 0.85 | -355 |
| 0.6 | 0.3 | 0 | no | 0.76 | -387 |
| 0.6 | 0.3 | 0.1 | no | 0.63 | -460 |
| 0.7 | 0.05 | -0.1 | yes | 1.02 | 253 |
| 0.7 | 0.05 | 0 | yes | 0.94 | 174 |
| 0.7 | 0.05 | 0.1 | no | 0.84 | -57 |
| 0.7 | 0.1 | -0.1 | yes | 1.00 | 225 |
| 0.7 | 0.1 | 0 | yes | 0.93 | 172 |
| 0.7 | 0.1 | 0.1 | no | 0.83 | -61 |
| 0.7 | 0.2 | -0.1 | yes | 0.96 | 16 |
| 0.7 | 0.2 | 0 | yes | 0.88 | 1 |
| 0.7 | 0.2 | 0.1 | no | 0.78 | -79 |
| 0.7 | 0.3 | -0.1 | no | 0.88 | -223 |
| 0.7 | 0.3 | 0 | no | 0.80 | -249 |
| 0.7 | 0.3 | 0.1 | no | 0.70 | -299 |

## Limits of the camera height and of the place of the unit for the fixture (design)

File: `fixture_limits.csv`.

The interval in which the four balls are fully in the two images. height: the camera height at the nominal place of the unit (grid 0 m to 0.30 m, steps of 0.01 m). shift: the unit along the target line from its nominal place, toward the target is positive, at the camera height 0.1 m (grid -0.30 m to 0.30 m, steps of 0.01 m). A value at the end of a grid means 'this value or more'. gap_ratio: the smallest gap between two ball outlines / the smaller radius in the interval (requirement 0.20). The design tables do not have this table: `--unit design` gives its values for the design.

| distance_m | height_min_m | height_max_m | height_gap_ratio | shift_min_m | shift_max_m | shift_gap_ratio |
| --- | --- | --- | --- | --- | --- | --- |
| 0.5 | 0.00 | 0.14 | 0.85 | -0.20 | 0.07 | 0.82 |
| 0.6 | 0.00 | 0.17 | 0.88 | -0.27 | 0.07 | 0.84 |
| 0.7 | 0.00 | 0.20 | 0.88 | -0.30 | 0.07 | 0.86 |

## Monte Carlo of the two patterns (design): worst 95th percentile at each distance

File: `accuracy_worst.csv`.

Worst of the two shot classes, with and without a covered first image (table accuracy). worst_ratio: the largest part of a target that the worst 95th percentile uses. margin_pct: 100 x (1 - worst_ratio). passes_margin: worst_ratio less than 0.9. images_in_view: the images after the impact in the common view for the worst shot of the class (driver 60 m/s, and 35 m/s). all_in_view_up_to: the largest ball speed (driver launch angles) at which all the images after the impact stay in the common view. As table pattern_worst of the design.

| plan | sigma_c_px | distance_m | speed_p95_pct | vla_p95_deg | hla_p95_deg | worst_ratio | margin_pct | passes | passes_margin | min_mean_used | images_in_view_fastest | images_in_view_35 | all_in_view_up_to_mps |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2+6@1750 | 0.1 | 0.5 | 0.07 | 0.20 | 0.24 | 0.48 | 52 | yes | yes | 2.58 | 3 | 5 | 33.9 |
| 2+6@1750 | 0.1 | 0.55 | 0.06 | 0.20 | 0.23 | 0.46 | 54 | yes | yes | 2.87 | 3 | 6 | 37.7 |
| 2+6@1750 | 0.1 | 0.6 | 0.05 | 0.20 | 0.23 | 0.46 | 54 | yes | yes | 3.11 | 4 | 6 | 40.0 |
| 2+6@1750 | 0.1 | 0.65 | 0.06 | 0.20 | 0.23 | 0.46 | 54 | yes | yes | 3.35 | 4 | 6 | 42.4 |
| 2+6@1750 | 0.1 | 0.7 | 0.05 | 0.20 | 0.23 | 0.47 | 53 | yes | yes | 3.60 | 4 | 6 | 44.7 |
| 2+6@1750 | 0.25 | 0.5 | 0.17 | 0.21 | 0.38 | 0.76 | 24 | yes | yes | 2.59 | 3 | 5 | 33.9 |
| 2+6@1750 | 0.25 | 0.55 | 0.14 | 0.21 | 0.35 | 0.70 | 30 | yes | yes | 2.87 | 3 | 6 | 37.7 |
| 2+6@1750 | 0.25 | 0.6 | 0.14 | 0.21 | 0.34 | 0.67 | 33 | yes | yes | 3.12 | 4 | 6 | 40.0 |
| 2+6@1750 | 0.25 | 0.65 | 0.14 | 0.20 | 0.35 | 0.70 | 30 | yes | yes | 3.34 | 4 | 6 | 42.4 |
| 2+6@1750 | 0.25 | 0.7 | 0.14 | 0.21 | 0.36 | 0.72 | 28 | yes | yes | 3.58 | 4 | 6 | 44.7 |
| 2+6@1750 | 0.5 | 0.5 | 0.35 | 0.26 | 0.70 | 1.40 | -40 | no | no | 2.58 | 3 | 5 | 33.9 |
| 2+6@1750 | 0.5 | 0.55 | 0.29 | 0.24 | 0.60 | 1.20 | -20 | no | no | 2.87 | 3 | 6 | 37.7 |
| 2+6@1750 | 0.5 | 0.6 | 0.28 | 0.23 | 0.58 | 1.17 | -17 | no | no | 3.11 | 4 | 6 | 40.0 |
| 2+6@1750 | 0.5 | 0.65 | 0.28 | 0.23 | 0.61 | 1.23 | -23 | no | no | 3.35 | 4 | 6 | 42.4 |
| 2+6@1750 | 0.5 | 0.7 | 0.26 | 0.22 | 0.62 | 1.24 | -24 | no | no | 3.58 | 4 | 6 | 44.7 |
| 2+5@2000 | 0.1 | 0.5 | 0.08 | 0.20 | 0.24 | 0.49 | 51 | yes | yes | 2.13 | 2 | 5 | 35.7 |
| 2+5@2000 | 0.1 | 0.55 | 0.08 | 0.20 | 0.25 | 0.50 | 50 | yes | yes | 2.39 | 3 | 5 | 39.6 |
| 2+5@2000 | 0.1 | 0.6 | 0.08 | 0.20 | 0.25 | 0.50 | 50 | yes | yes | 2.59 | 3 | 5 | 42.0 |
| 2+5@2000 | 0.1 | 0.65 | 0.07 | 0.20 | 0.25 | 0.49 | 51 | yes | yes | 2.81 | 3 | 5 | 44.5 |
| 2+5@2000 | 0.1 | 0.7 | 0.06 | 0.20 | 0.25 | 0.51 | 49 | yes | yes | 3.01 | 3 | 5 | 46.9 |
| 2+5@2000 | 0.25 | 0.5 | 0.19 | 0.21 | 0.41 | 0.81 | 19 | yes | yes | 2.14 | 2 | 5 | 35.7 |
| 2+5@2000 | 0.25 | 0.55 | 0.19 | 0.21 | 0.43 | 0.86 | 14 | yes | yes | 2.39 | 3 | 5 | 39.6 |
| 2+5@2000 | 0.25 | 0.6 | 0.19 | 0.21 | 0.44 | 0.89 | 11 | yes | yes | 2.59 | 3 | 5 | 42.0 |
| 2+5@2000 | 0.25 | 0.65 | 0.17 | 0.21 | 0.43 | 0.85 | 15 | yes | yes | 2.81 | 3 | 5 | 44.5 |
| 2+5@2000 | 0.25 | 0.7 | 0.15 | 0.21 | 0.42 | 0.85 | 15 | yes | yes | 3.01 | 3 | 5 | 46.9 |
| 2+5@2000 | 0.5 | 0.5 | 0.38 | 0.26 | 0.73 | 1.46 | -46 | no | no | 2.14 | 2 | 5 | 35.7 |
| 2+5@2000 | 0.5 | 0.55 | 0.39 | 0.25 | 0.82 | 1.63 | -63 | no | no | 2.38 | 3 | 5 | 39.6 |
| 2+5@2000 | 0.5 | 0.6 | 0.38 | 0.26 | 0.86 | 1.73 | -73 | no | no | 2.58 | 3 | 5 | 42.0 |
| 2+5@2000 | 0.5 | 0.65 | 0.33 | 0.24 | 0.76 | 1.52 | -52 | no | no | 2.81 | 3 | 5 | 44.5 |
| 2+5@2000 | 0.5 | 0.7 | 0.30 | 0.24 | 0.74 | 1.49 | -49 | no | no | 3.01 | 3 | 5 | 46.9 |

## Largest centre error that passes all targets (design)

File: `sigma_c_max.csv`.

The largest value of the grid 0.05 px to 0.6 px at which all three targets pass for both shot classes, with and without a covered first image, with all the smaller values of the grid. distances `all`: at each distance of table accuracy (as sigma_c_max of table pattern_candidates of the design). distances `0.5 and 0.7`: at 0.5 m and 0.7 m only (as table required_sigma_c of the design). '<' the first value of the grid: no value passes.

| plan | distances | trials | sigma_c_max_px |
| --- | --- | --- | --- |
| 2+6@1750 | all | 1000 | 0.35 |
| 2+6@1750 | 0.5 and 0.7 | 1000 | 0.35 |
| 2+5@2000 | all | 1000 | 0.25 |
| 2+5@2000 | 0.5 and 0.7 | 1000 | 0.30 |

## Largest session distance at which each first target passes (design)

File: `dmax.csv`.

The largest distance of the grid 0.50 m to 1.00 m at which the target passes, with all the smaller distances of the grid, for both shot classes, with and without a covered first image (1000 trials). A value at the end of the grid means 'this value or more'. The range of the product is 0.5 m to 0.7 m: a larger value shows the margin only. '<0.50': fails at 0.5 m.

| plan | sigma_c_px | speed_dmax_m | vla_dmax_m | hla_dmax_m |
| --- | --- | --- | --- | --- |
| 2+6@1750 | 0.1 | 1.00 | 1.00 | 1.00 |
| 2+6@1750 | 0.25 | 1.00 | 1.00 | 0.85 |
| 2+6@1750 | 0.5 | 1.00 | 1.00 | <0.50 |
| 2+5@2000 | 0.1 | 1.00 | 1.00 | 1.00 |
| 2+5@2000 | 0.25 | 1.00 | 1.00 | 0.75 |
| 2+5@2000 | 0.5 | 1.00 | 1.00 | <0.50 |

## Rendered moving ball images (design): centre error of the reference estimator at each distance

File: `rendered_centres.csv`.

spread: the pooled standard deviation of the x and y errors about the mean of each camera and shot class. bias_x, bias_y: the mean error of each camera (both classes). bias_r: the mean radius error. As table pattern_rendered_centres of the design.

| plan | strobe | distance_m | images | spread_px | bias_x_a_px | bias_x_b_px | bias_y_a_px | bias_y_b_px | bias_r_px |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2+6@1750 | centre | 0.5 | 309 | 0.321 | 1.384 | -1.366 | -0.469 | -0.220 | -1.164 |
| 2+6@1750 | centre | 0.6 | 328 | 0.211 | 0.964 | -0.993 | -0.351 | -0.230 | -0.919 |
| 2+6@1750 | centre | 0.7 | 356 | 0.252 | 0.807 | -0.807 | -0.289 | -0.196 | -0.818 |
| 2+6@1750 | centre-wide | 0.7 | 356 | 0.119 | 0.766 | -0.752 | -0.286 | -0.226 | -0.872 |
| 2+6@1750 | enclosure | 0.5 | 309 | 0.403 | 1.166 | -1.492 | 0.466 | 0.842 | -1.234 |
| 2+6@1750 | enclosure | 0.6 | 328 | 0.269 | 0.784 | -1.011 | 0.375 | 0.588 | -0.934 |
| 2+6@1750 | enclosure | 0.7 | 356 | 0.310 | 0.489 | -0.769 | 0.151 | 0.427 | -0.717 |
| 2+5@2000 | centre | 0.5 | 258 | 0.256 | 1.327 | -1.292 | -0.476 | -0.258 | -1.141 |
| 2+5@2000 | centre | 0.6 | 279 | 0.212 | 0.967 | -0.984 | -0.352 | -0.246 | -0.921 |
| 2+5@2000 | centre | 0.7 | 302 | 0.214 | 0.807 | -0.761 | -0.288 | -0.202 | -0.806 |
| 2+5@2000 | centre-wide | 0.7 | 302 | 0.107 | 0.764 | -0.747 | -0.280 | -0.236 | -0.869 |
| 2+5@2000 | enclosure | 0.5 | 258 | 0.323 | 1.141 | -1.408 | 0.536 | 0.844 | -1.219 |
| 2+5@2000 | enclosure | 0.6 | 279 | 0.260 | 0.786 | -0.982 | 0.386 | 0.590 | -0.929 |
| 2+5@2000 | enclosure | 0.7 | 302 | 0.251 | 0.504 | -0.705 | 0.170 | 0.413 | -0.710 |

## Rendered moving ball images (design): bias and spread of the centre (reference estimator)

File: `rendered_summary.csv`.

bias: the mean error (the estimated circle centre minus the true circle centre in the raw image; with lens distortion the true circle is the circle of the distorted outline). std: the standard deviation about the bias. psf: the lens blur for one focus at 0.583 m and F2.0 with the focal length of the unit. strobe `centre`: between the cameras, 0.05 m above the baseline (the strobe of the design tables). `enclosure`: 0.10 m below the centre of the baseline (the strobe board of the enclosure). `centre-wide`: `centre` with a flash width of 12 us x (D / 0.5)^2. For each strobe position the brightest moving ball pixel is 220 DN at 0.5 m without noise; the energy is the same at all distances.

| plan | strobe | distance_m | shot_class | camera | n | bias_x_px | bias_y_px | bias_r_px | std_x_px | std_y_px | std_r_px | peak_dn | mean_dn | psf_px |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2+6@1750 | centre | 0.5 | driver | a | 59 | 1.39 | -0.39 | -1.17 | 0.31 | 0.28 | 0.11 | 243 | 168 | 0.31 |
| 2+6@1750 | centre | 0.5 | driver | b | 58 | -1.46 | -0.33 | -1.26 | 0.57 | 0.22 | 0.27 | 244 | 168 | 0.31 |
| 2+6@1750 | centre | 0.5 | short_iron | a | 96 | 1.38 | -0.51 | -1.13 | 0.29 | 0.15 | 0.11 | 246 | 173 | 0.31 |
| 2+6@1750 | centre | 0.5 | short_iron | b | 96 | -1.31 | -0.16 | -1.13 | 0.34 | 0.33 | 0.16 | 247 | 173 | 0.31 |
| 2+6@1750 | centre | 0.6 | driver | a | 72 | 1.02 | -0.32 | -0.92 | 0.20 | 0.13 | 0.08 | 168 | 116 | 0.24 |
| 2+6@1750 | centre | 0.6 | driver | b | 64 | -1.15 | -0.26 | -1.05 | 0.53 | 0.14 | 0.26 | 167 | 119 | 0.24 |
| 2+6@1750 | centre | 0.6 | short_iron | a | 96 | 0.93 | -0.37 | -0.87 | 0.13 | 0.08 | 0.06 | 169 | 121 | 0.24 |
| 2+6@1750 | centre | 0.6 | short_iron | b | 96 | -0.89 | -0.21 | -0.87 | 0.14 | 0.13 | 0.06 | 169 | 121 | 0.24 |
| 2+6@1750 | centre | 0.7 | driver | a | 89 | 0.86 | -0.28 | -0.84 | 0.29 | 0.10 | 0.14 | 124 | 85 | 0.31 |
| 2+6@1750 | centre | 0.7 | driver | b | 75 | -1.00 | -0.19 | -0.95 | 0.64 | 0.11 | 0.34 | 123 | 87 | 0.31 |
| 2+6@1750 | centre | 0.7 | short_iron | a | 96 | 0.76 | -0.30 | -0.78 | 0.20 | 0.08 | 0.10 | 126 | 89 | 0.31 |
| 2+6@1750 | centre | 0.7 | short_iron | b | 96 | -0.65 | -0.20 | -0.74 | 0.08 | 0.07 | 0.04 | 124 | 89 | 0.31 |
| 2+6@1750 | centre-wide | 0.7 | driver | a | 89 | 0.79 | -0.27 | -0.92 | 0.11 | 0.09 | 0.09 | 242 | 170 | 0.31 |
| 2+6@1750 | centre-wide | 0.7 | driver | b | 75 | -0.85 | -0.23 | -1.01 | 0.25 | 0.13 | 0.15 | 244 | 174 | 0.31 |
| 2+6@1750 | centre-wide | 0.7 | short_iron | a | 96 | 0.74 | -0.30 | -0.80 | 0.12 | 0.05 | 0.06 | 245 | 178 | 0.31 |
| 2+6@1750 | centre-wide | 0.7 | short_iron | b | 96 | -0.68 | -0.23 | -0.79 | 0.08 | 0.06 | 0.04 | 246 | 178 | 0.31 |
| 2+6@1750 | enclosure | 0.5 | driver | a | 59 | 1.30 | 0.57 | -1.23 | 0.36 | 0.42 | 0.13 | 234 | 154 | 0.31 |
| 2+6@1750 | enclosure | 0.5 | driver | b | 58 | -1.47 | 0.71 | -1.32 | 0.51 | 0.39 | 0.21 | 232 | 155 | 0.31 |
| 2+6@1750 | enclosure | 0.5 | short_iron | a | 96 | 1.08 | 0.40 | -1.07 | 0.20 | 0.53 | 0.18 | 227 | 156 | 0.31 |
| 2+6@1750 | enclosure | 0.5 | short_iron | b | 96 | -1.50 | 0.92 | -1.34 | 0.52 | 0.13 | 0.25 | 229 | 156 | 0.31 |
| 2+6@1750 | enclosure | 0.6 | driver | a | 72 | 0.86 | 0.34 | -0.91 | 0.24 | 0.39 | 0.18 | 159 | 107 | 0.24 |
| 2+6@1750 | enclosure | 0.6 | driver | b | 64 | -1.11 | 0.52 | -1.05 | 0.50 | 0.22 | 0.23 | 160 | 109 | 0.24 |
| 2+6@1750 | enclosure | 0.6 | short_iron | a | 96 | 0.73 | 0.40 | -0.85 | 0.11 | 0.26 | 0.13 | 158 | 110 | 0.24 |
| 2+6@1750 | enclosure | 0.6 | short_iron | b | 96 | -0.95 | 0.63 | -0.97 | 0.23 | 0.08 | 0.10 | 157 | 110 | 0.24 |
| 2+6@1750 | enclosure | 0.7 | driver | a | 89 | 0.52 | 0.08 | -0.61 | 0.17 | 0.47 | 0.25 | 116 | 78 | 0.31 |
| 2+6@1750 | enclosure | 0.7 | driver | b | 75 | -0.93 | 0.39 | -0.92 | 0.67 | 0.16 | 0.36 | 117 | 81 | 0.31 |
| 2+6@1750 | enclosure | 0.7 | short_iron | a | 96 | 0.46 | 0.22 | -0.61 | 0.10 | 0.28 | 0.14 | 114 | 82 | 0.31 |
| 2+6@1750 | enclosure | 0.7 | short_iron | b | 96 | -0.64 | 0.45 | -0.76 | 0.12 | 0.07 | 0.06 | 114 | 82 | 0.31 |
| 2+5@2000 | centre | 0.5 | driver | a | 49 | 1.36 | -0.42 | -1.18 | 0.25 | 0.27 | 0.10 | 244 | 172 | 0.31 |
| 2+5@2000 | centre | 0.5 | driver | b | 49 | -1.40 | -0.32 | -1.24 | 0.46 | 0.24 | 0.21 | 244 | 171 | 0.31 |
| 2+5@2000 | centre | 0.5 | short_iron | a | 80 | 1.31 | -0.51 | -1.11 | 0.20 | 0.17 | 0.09 | 248 | 172 | 0.31 |
| 2+5@2000 | centre | 0.5 | short_iron | b | 80 | -1.22 | -0.22 | -1.09 | 0.22 | 0.25 | 0.10 | 246 | 171 | 0.31 |
| 2+5@2000 | centre | 0.6 | driver | a | 63 | 1.00 | -0.31 | -0.92 | 0.18 | 0.16 | 0.08 | 170 | 117 | 0.24 |
| 2+5@2000 | centre | 0.6 | driver | b | 56 | -1.14 | -0.26 | -1.04 | 0.54 | 0.13 | 0.27 | 168 | 119 | 0.24 |
| 2+5@2000 | centre | 0.6 | short_iron | a | 80 | 0.94 | -0.38 | -0.88 | 0.14 | 0.08 | 0.07 | 171 | 121 | 0.24 |
| 2+5@2000 | centre | 0.6 | short_iron | b | 80 | -0.87 | -0.23 | -0.87 | 0.11 | 0.11 | 0.05 | 172 | 120 | 0.24 |
| 2+5@2000 | centre | 0.7 | driver | a | 78 | 0.86 | -0.28 | -0.84 | 0.29 | 0.12 | 0.15 | 123 | 86 | 0.31 |
| 2+5@2000 | centre | 0.7 | driver | b | 64 | -0.91 | -0.20 | -0.89 | 0.49 | 0.09 | 0.25 | 123 | 88 | 0.31 |
| 2+5@2000 | centre | 0.7 | short_iron | a | 80 | 0.76 | -0.30 | -0.78 | 0.20 | 0.07 | 0.10 | 123 | 89 | 0.31 |
| 2+5@2000 | centre | 0.7 | short_iron | b | 80 | -0.64 | -0.20 | -0.73 | 0.06 | 0.06 | 0.03 | 123 | 88 | 0.31 |
| 2+5@2000 | centre-wide | 0.7 | driver | a | 78 | 0.79 | -0.27 | -0.92 | 0.13 | 0.09 | 0.09 | 243 | 172 | 0.31 |
| 2+5@2000 | centre-wide | 0.7 | driver | b | 64 | -0.84 | -0.26 | -0.99 | 0.20 | 0.09 | 0.11 | 246 | 176 | 0.31 |
| 2+5@2000 | centre-wide | 0.7 | short_iron | a | 80 | 0.74 | -0.29 | -0.80 | 0.12 | 0.05 | 0.06 | 240 | 177 | 0.31 |
| 2+5@2000 | centre-wide | 0.7 | short_iron | b | 80 | -0.67 | -0.22 | -0.79 | 0.07 | 0.06 | 0.04 | 240 | 177 | 0.31 |
| 2+5@2000 | enclosure | 0.5 | driver | a | 49 | 1.26 | 0.61 | -1.23 | 0.34 | 0.39 | 0.15 | 233 | 158 | 0.31 |
| 2+5@2000 | enclosure | 0.5 | driver | b | 49 | -1.44 | 0.77 | -1.33 | 0.46 | 0.32 | 0.21 | 233 | 158 | 0.31 |
| 2+5@2000 | enclosure | 0.5 | short_iron | a | 80 | 1.07 | 0.49 | -1.09 | 0.19 | 0.42 | 0.16 | 232 | 156 | 0.31 |
| 2+5@2000 | enclosure | 0.5 | short_iron | b | 80 | -1.38 | 0.89 | -1.27 | 0.30 | 0.10 | 0.11 | 231 | 156 | 0.31 |
| 2+5@2000 | enclosure | 0.6 | driver | a | 63 | 0.88 | 0.36 | -0.92 | 0.30 | 0.31 | 0.16 | 159 | 109 | 0.24 |
| 2+5@2000 | enclosure | 0.6 | driver | b | 56 | -1.07 | 0.52 | -1.04 | 0.50 | 0.22 | 0.23 | 159 | 110 | 0.24 |
| 2+5@2000 | enclosure | 0.6 | short_iron | a | 80 | 0.71 | 0.40 | -0.84 | 0.13 | 0.27 | 0.14 | 159 | 110 | 0.24 |
| 2+5@2000 | enclosure | 0.6 | short_iron | b | 80 | -0.92 | 0.64 | -0.95 | 0.15 | 0.06 | 0.06 | 157 | 110 | 0.24 |
| 2+5@2000 | enclosure | 0.7 | driver | a | 78 | 0.54 | 0.10 | -0.64 | 0.19 | 0.43 | 0.22 | 116 | 79 | 0.31 |
| 2+5@2000 | enclosure | 0.7 | driver | b | 64 | -0.80 | 0.36 | -0.84 | 0.43 | 0.17 | 0.20 | 116 | 82 | 0.31 |
| 2+5@2000 | enclosure | 0.7 | short_iron | a | 80 | 0.46 | 0.24 | -0.63 | 0.09 | 0.25 | 0.13 | 115 | 82 | 0.31 |
| 2+5@2000 | enclosure | 0.7 | short_iron | b | 80 | -0.63 | 0.45 | -0.76 | 0.12 | 0.06 | 0.06 | 115 | 82 | 0.31 |

## Rendered shots (design): shot values from the reference estimator (end to end)

File: `rendered_e2e.csv`.

Only the flashes after the launch are rendered. The centres of the reference estimator, the correction of the sphere image (vision-design 8.3 step 1; with lens distortion the inversion of the analysis, `flopshot.analysis.geometry.sphere_from_circles`), the triangulation and the fit with the true lens of each camera. 16 shots for each row. No calibration terms (the true aim and level, no error of the camera calibration).

| plan | strobe | distance_m | shot_class | shots | mean_used | speed_mean_pct | speed_std_pct | speed_p95_pct | vla_mean_deg | vla_std_deg | vla_p95_deg | hla_mean_deg | hla_std_deg | hla_p95_deg |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2+6@1750 | centre | 0.5 | driver | 16 | 3.6 | -0.466 | 0.051 | 0.544 | -0.003 | 0.006 | 0.011 | 0.151 | 0.047 | 0.200 |
| 2+6@1750 | centre | 0.5 | short_iron | 16 | 6.0 | -0.413 | 0.021 | 0.441 | -0.015 | 0.010 | 0.029 | 0.121 | 0.040 | 0.179 |
| 2+6@1750 | centre | 0.6 | driver | 16 | 4.0 | -0.436 | 0.055 | 0.515 | -0.004 | 0.005 | 0.012 | 0.100 | 0.061 | 0.197 |
| 2+6@1750 | centre | 0.6 | short_iron | 16 | 6.0 | -0.341 | 0.011 | 0.358 | -0.006 | 0.005 | 0.013 | 0.026 | 0.027 | 0.065 |
| 2+6@1750 | centre | 0.7 | driver | 16 | 4.7 | -0.447 | 0.052 | 0.506 | 0.000 | 0.003 | 0.005 | 0.070 | 0.016 | 0.091 |
| 2+6@1750 | centre | 0.7 | short_iron | 16 | 6.0 | -0.327 | 0.014 | 0.346 | -0.001 | 0.004 | 0.007 | -0.023 | 0.019 | 0.052 |
| 2+6@1750 | centre-wide | 0.7 | driver | 16 | 4.7 | -0.360 | 0.021 | 0.393 | -0.009 | 0.004 | 0.015 | 0.029 | 0.023 | 0.059 |
| 2+6@1750 | centre-wide | 0.7 | short_iron | 16 | 6.0 | -0.312 | 0.008 | 0.327 | 0.000 | 0.003 | 0.005 | -0.007 | 0.022 | 0.037 |
| 2+6@1750 | enclosure | 0.5 | driver | 16 | 3.6 | -0.349 | 0.063 | 0.455 | 0.048 | 0.019 | 0.070 | 0.099 | 0.050 | 0.170 |
| 2+6@1750 | enclosure | 0.5 | short_iron | 16 | 6.0 | -0.362 | 0.041 | 0.413 | 0.024 | 0.020 | 0.047 | 0.044 | 0.031 | 0.093 |
| 2+6@1750 | enclosure | 0.6 | driver | 16 | 4.0 | -0.350 | 0.065 | 0.452 | 0.027 | 0.020 | 0.059 | 0.075 | 0.040 | 0.141 |
| 2+6@1750 | enclosure | 0.6 | short_iron | 16 | 6.0 | -0.291 | 0.024 | 0.326 | -0.007 | 0.015 | 0.026 | 0.006 | 0.030 | 0.053 |
| 2+6@1750 | enclosure | 0.7 | driver | 16 | 4.7 | -0.330 | 0.070 | 0.421 | 0.009 | 0.011 | 0.026 | 0.034 | 0.021 | 0.060 |
| 2+6@1750 | enclosure | 0.7 | short_iron | 16 | 6.0 | -0.223 | 0.019 | 0.253 | -0.027 | 0.010 | 0.041 | -0.023 | 0.026 | 0.047 |
| 2+5@2000 | centre | 0.5 | driver | 16 | 3.1 | -0.446 | 0.055 | 0.545 | -0.005 | 0.008 | 0.018 | 0.139 | 0.095 | 0.272 |
| 2+5@2000 | centre | 0.5 | short_iron | 16 | 5.0 | -0.385 | 0.017 | 0.411 | -0.005 | 0.008 | 0.017 | 0.069 | 0.042 | 0.132 |
| 2+5@2000 | centre | 0.6 | driver | 16 | 3.5 | -0.422 | 0.064 | 0.507 | -0.004 | 0.004 | 0.011 | 0.073 | 0.040 | 0.119 |
| 2+5@2000 | centre | 0.6 | short_iron | 16 | 5.0 | -0.339 | 0.011 | 0.353 | -0.003 | 0.003 | 0.009 | 0.010 | 0.036 | 0.066 |
| 2+5@2000 | centre | 0.7 | driver | 16 | 4.0 | -0.424 | 0.036 | 0.491 | -0.002 | 0.004 | 0.007 | 0.055 | 0.052 | 0.131 |
| 2+5@2000 | centre | 0.7 | short_iron | 16 | 5.0 | -0.325 | 0.022 | 0.356 | -0.000 | 0.004 | 0.007 | -0.034 | 0.034 | 0.096 |
| 2+5@2000 | centre-wide | 0.7 | driver | 16 | 4.0 | -0.353 | 0.019 | 0.376 | -0.006 | 0.006 | 0.014 | 0.022 | 0.028 | 0.067 |
| 2+5@2000 | centre-wide | 0.7 | short_iron | 16 | 5.0 | -0.314 | 0.014 | 0.335 | -0.001 | 0.003 | 0.005 | -0.019 | 0.031 | 0.064 |
| 2+5@2000 | enclosure | 0.5 | driver | 16 | 3.1 | -0.326 | 0.086 | 0.450 | 0.035 | 0.043 | 0.098 | 0.102 | 0.077 | 0.236 |
| 2+5@2000 | enclosure | 0.5 | short_iron | 16 | 5.0 | -0.316 | 0.030 | 0.366 | 0.002 | 0.021 | 0.033 | 0.026 | 0.031 | 0.074 |
| 2+5@2000 | enclosure | 0.6 | driver | 16 | 3.5 | -0.310 | 0.065 | 0.393 | 0.019 | 0.015 | 0.036 | 0.073 | 0.035 | 0.133 |
| 2+5@2000 | enclosure | 0.6 | short_iron | 16 | 5.0 | -0.273 | 0.020 | 0.300 | -0.017 | 0.015 | 0.041 | -0.005 | 0.028 | 0.046 |
| 2+5@2000 | enclosure | 0.7 | driver | 16 | 4.0 | -0.280 | 0.065 | 0.379 | 0.002 | 0.020 | 0.029 | 0.053 | 0.037 | 0.112 |
| 2+5@2000 | enclosure | 0.7 | short_iron | 16 | 5.0 | -0.222 | 0.022 | 0.247 | -0.025 | 0.014 | 0.050 | -0.038 | 0.030 | 0.085 |

## Monte Carlo of the two patterns (design): each case

File: `accuracy.csv`.

10000 trials each, with the calibration terms (aim and level 0.1 degree). p95: the 95th percentile of the absolute error. Targets (Vision 4): speed 1 %, VLA 0.5 degree, HLA 0.5 degree for 95 of 100 shots. mean_used: the mean number of images in the fit. The centre error sigma_c is in the raw image (with the lens distortion); the triangulation uses the lens of each camera without an error of the camera calibration.

120 rows (CSV file only).

## Rendered moving ball images (design): the error of each centre

File: `rendered_images.csv`.

4322 rows (CSV file only).
