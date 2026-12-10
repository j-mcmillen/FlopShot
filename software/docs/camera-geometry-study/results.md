# Camera geometry study: result tables

Made by `python -m flopshot.synth.study` (task V2-T6, issue #74). Do not edit: run the command
again. The document `software/docs/camera-geometry-study.md` explains the tables.

All numbers are calculations on a model and on synthetic images. They are not measurements.

## Summary

File: `summary.csv`.

The recommended arrangement and plan come from the rule of `step_select`.

| item | value |
| --- | --- |
| recommended arrangement | b250-toed |
| baseline m | 0.25 |
| orientation | toed |
| toe of each camera deg | 11.77 |
| axes cross at m (from the centre of the baseline) | 0.60 |
| recommended plan | 2+5@2000 |
| flashes | 7 |
| passes with margin at the design centre error | True |
| common view at 0.5 m along the target line m | -0.080 to 0.370 |
| common view at 0.7 m along the target line m | -0.080 to 0.470 |
| measured spread of a moving ball centre px | 0.248 |
| rms bias x of a moving ball centre px | 1.078 |
| mean radius error px | -0.971 |
| best focus m | 0.583 |
| std of the normalised HLA error in the sweep (sigma_c 0.25 px, 90 % valid trials) | 0.928 to 1.083 |
| strobe energy for 220 DN at 0.5 m (e_per_us_at_ref, centre) | 670.0 |
| selected pattern for 0.25 m toed (step_pattern) | 2+6@1750 |
| alternative pattern for 0.25 m toed (step_pattern) | 2+5@2000 |

## Printed numbers of the Vision 1 documents, calculated again

File: `printed_check.csv`.

kind `check`: the calculation that the document tells. kind `comparison`: a different calculation of the same value (not expected to agree).

316 rows (CSV file only).

## Printed numbers that do not agree (kind check)

File: `printed_disagree.csv`.

| document | section | item | printed | calculated |
| --- | --- | --- | --- | --- |
| vision-design.md | 9.2 | sigma_l mm, D=0.7, sigma_c=0.1 | 0.052 | 0.0525 |
| vision-design.md | 9.3 | exact model speed %, D=0.5, b=0.3, 35 m/s, centred, unweighted fit | 0.1 | 0.0946 |
| vision-design.md | 9.7 | VLA deg, D=0.5, b=0.1, 60 m/s, first-order formulas (as the text tells) | 0.1 | 0.1085 |
| vision-design.md | 9.7 | VLA deg, D=0.5, b=0.1, 35 m/s, first-order formulas (as the text tells) | 0.11 | 0.1234 |
| vision-design.md | 9.7 | VLA deg, D=0.5, b=0.2, 60 m/s, first-order formulas (as the text tells) | 0.1 | 0.1085 |
| vision-design.md | 9.7 | VLA deg, D=0.5, b=0.2, 35 m/s, first-order formulas (as the text tells) | 0.11 | 0.1234 |
| vision-design.md | 9.7 | VLA deg, D=0.5, b=0.3, 60 m/s, first-order formulas (as the text tells) | 0.1 | 0.1085 |
| vision-design.md | 9.7 | VLA deg, D=0.5, b=0.3, 35 m/s, first-order formulas (as the text tells) | 0.11 | 0.1234 |
| vision-design.md | 9.7 | VLA deg, D=0.7, b=0.1, 60 m/s, first-order formulas (as the text tells) | 0.11 | 0.1162 |
| vision-design.md | 9.7 | VLA deg, D=0.7, b=0.1, 35 m/s, first-order formulas (as the text tells) | 0.12 | 0.1423 |
| vision-design.md | 9.7 | VLA deg, D=0.7, b=0.2, 60 m/s, first-order formulas (as the text tells) | 0.11 | 0.1162 |
| vision-design.md | 9.7 | VLA deg, D=0.7, b=0.2, 35 m/s, first-order formulas (as the text tells) | 0.12 | 0.1423 |
| vision-design.md | 9.7 | VLA deg, D=0.7, b=0.3, 60 m/s, first-order formulas (as the text tells) | 0.11 | 0.1162 |
| vision-design.md | 9.7 | VLA deg, D=0.7, b=0.3, 35 m/s, first-order formulas (as the text tells) | 0.12 | 0.1423 |
| calibration-fixture-spec.md | 5.3 | sigma_lat mm at 0.7 | 0.052 | 0.0525 |

## Flash plans

File: `flash_plans.csv`.

plan `B+A@P`: B flashes before the launch, A after it, P microseconds apart. sequence: first flash start to last flash end. spin limit: 30 / dt (vision-design 8.7.1). separate above: the speed at which two ball images do not touch (2 R / dt). span: the largest distance from the ball at rest to the last image (A x dt x v). first flash before impact: B x dt (vision-design 5.1). meets 5.1: 2 flashes or more before and 3 or more after (vision-design 5.1).

| plan | flashes | period_us | sequence_us | spin_limit_rpm | separate_above_mps | span_60_m | span_35_m | first_flash_before_impact_us | meets_5_1 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0+3@1500 | 3 | 1500 | 3012 | 2e+04 | 28.4 | 0.270 | 0.158 | 0 | no |
| 2+3@1500 | 5 | 1500 | 6012 | 2e+04 | 28.4 | 0.270 | 0.158 | 3000 | yes |
| 2+3@1750 | 5 | 1750 | 7012 | 1.714e+04 | 24.4 | 0.315 | 0.184 | 3500 | yes |
| 2+3@2000 | 5 | 2000 | 8012 | 1.5e+04 | 21.3 | 0.360 | 0.210 | 4000 | yes |
| 2+3@2250 | 5 | 2250 | 9012 | 1.333e+04 | 19.0 | 0.405 | 0.236 | 4500 | yes |
| 2+3@2500 | 5 | 2500 | 10012 | 1.2e+04 | 17.1 | 0.450 | 0.263 | 5000 | yes |
| 2+4@1500 | 6 | 1500 | 7512 | 2e+04 | 28.4 | 0.360 | 0.210 | 3000 | yes |
| 2+4@1750 | 6 | 1750 | 8762 | 1.714e+04 | 24.4 | 0.420 | 0.245 | 3500 | yes |
| 2+4@2000 | 6 | 2000 | 10012 | 1.5e+04 | 21.3 | 0.480 | 0.280 | 4000 | yes |
| 2+4@2250 | 6 | 2250 | 11262 | 1.333e+04 | 19.0 | 0.540 | 0.315 | 4500 | yes |
| 2+4@2500 | 6 | 2500 | 12512 | 1.2e+04 | 17.1 | 0.600 | 0.350 | 5000 | yes |
| 2+5@1500 | 7 | 1500 | 9012 | 2e+04 | 28.4 | 0.450 | 0.263 | 3000 | yes |
| 2+5@1750 | 7 | 1750 | 10512 | 1.714e+04 | 24.4 | 0.525 | 0.306 | 3500 | yes |
| 2+5@2000 | 7 | 2000 | 12012 | 1.5e+04 | 21.3 | 0.600 | 0.350 | 4000 | yes |
| 2+5@2250 | 7 | 2250 | 13512 | 1.333e+04 | 19.0 | 0.675 | 0.394 | 4500 | yes |
| 2+5@2500 | 7 | 2500 | 15012 | 1.2e+04 | 17.1 | 0.750 | 0.438 | 5000 | yes |
| 2+6@1500 | 8 | 1500 | 10512 | 2e+04 | 28.4 | 0.540 | 0.315 | 3000 | yes |
| 2+6@1750 | 8 | 1750 | 12262 | 1.714e+04 | 24.4 | 0.630 | 0.367 | 3500 | yes |
| 2+6@2000 | 8 | 2000 | 14012 | 1.5e+04 | 21.3 | 0.720 | 0.420 | 4000 | yes |
| 2+6@2250 | 8 | 2250 | 15762 | 1.333e+04 | 19.0 | 0.810 | 0.472 | 4500 | yes |
| 2+6@2500 | 8 | 2500 | 17512 | 1.2e+04 | 17.1 | 0.900 | 0.525 | 5000 | yes |

## Placement and common view of each arrangement

File: `views.csv`.

Common view: the interval of the target line (fixture X, 30 mm above the mat) in which the full ball is in the two images. Vertical: the interval of heights at the view centre. Camera A position in the fixture frame. Cameras 0.1 m above the mat, level; toed cameras cross at 0.6 m; the tee 0.08 m from the left edge of the common view.

| arrangement | toe_deg | distance_m | view_centre_x_m | cam_a_x_m | cam_a_y_m | one_camera_width_m | common_x_min_m | common_x_max_m | common_width_m | common_z_min_m | common_z_max_m |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| b60-parallel | 0.0 | 0.5 | 0.101 | 0.071 | -0.485 | 0.4653 | -0.08 | 0.282 | 0.362 | -0.024 | 0.224 |
| b60-parallel | 0.0 | 0.55 | 0.124 | 0.094 | -0.533 | 0.5113 | -0.08 | 0.328 | 0.408 | -0.038 | 0.238 |
| b60-parallel | 0.0 | 0.6 | 0.147 | 0.117 | -0.580 | 0.5567 | -0.08 | 0.374 | 0.454 | -0.0525 | 0.2525 |
| b60-parallel | 0.0 | 0.65 | 0.169 | 0.139 | -0.627 | 0.6019 | -0.08 | 0.419 | 0.499 | -0.0665 | 0.2665 |
| b60-parallel | 0.0 | 0.7 | 0.192 | 0.162 | -0.674 | 0.6467 | -0.08 | 0.464 | 0.544 | -0.0805 | 0.2805 |
| b60-toed | 2.9 | 0.5 | 0.129 | 0.099 | -0.480 | 0.4607 | -0.08 | 0.337 | 0.417 | -0.0225 | 0.2225 |
| b60-toed | 2.9 | 0.55 | 0.151 | 0.121 | -0.527 | 0.5062 | -0.08 | 0.381 | 0.461 | -0.037 | 0.237 |
| b60-toed | 2.9 | 0.6 | 0.170 | 0.140 | -0.575 | 0.5518 | -0.0805 | 0.4205 | 0.501 | -0.051 | 0.251 |
| b60-toed | 2.9 | 0.65 | 0.190 | 0.160 | -0.622 | 0.5971 | -0.08 | 0.46 | 0.54 | -0.065 | 0.265 |
| b60-toed | 2.9 | 0.7 | 0.210 | 0.180 | -0.669 | 0.6423 | -0.08 | 0.5 | 0.58 | -0.0795 | 0.2795 |
| b100-parallel | 0.0 | 0.5 | 0.083 | 0.033 | -0.489 | 0.4692 | -0.08 | 0.246 | 0.326 | -0.025 | 0.225 |
| b100-parallel | 0.0 | 0.55 | 0.106 | 0.056 | -0.538 | 0.5164 | -0.08 | 0.293 | 0.373 | -0.04 | 0.24 |
| b100-parallel | 0.0 | 0.6 | 0.130 | 0.080 | -0.586 | 0.5627 | -0.08 | 0.34 | 0.42 | -0.0545 | 0.2545 |
| b100-parallel | 0.0 | 0.65 | 0.152 | 0.102 | -0.634 | 0.6087 | -0.0805 | 0.3855 | 0.466 | -0.0685 | 0.2685 |
| b100-parallel | 0.0 | 0.7 | 0.176 | 0.126 | -0.681 | 0.6541 | -0.08 | 0.431 | 0.511 | -0.083 | 0.283 |
| b100-toed | 4.8 | 0.5 | 0.131 | 0.081 | -0.483 | 0.4638 | -0.08 | 0.342 | 0.422 | -0.024 | 0.224 |
| b100-toed | 4.8 | 0.55 | 0.151 | 0.101 | -0.531 | 0.51 | -0.0805 | 0.3835 | 0.464 | -0.0385 | 0.2385 |
| b100-toed | 4.8 | 0.6 | 0.170 | 0.120 | -0.579 | 0.5562 | -0.08 | 0.42 | 0.5 | -0.053 | 0.253 |
| b100-toed | 4.8 | 0.65 | 0.189 | 0.139 | -0.627 | 0.6021 | -0.08 | 0.457 | 0.537 | -0.067 | 0.267 |
| b100-toed | 4.8 | 0.7 | 0.207 | 0.157 | -0.675 | 0.6479 | -0.08 | 0.493 | 0.573 | -0.0815 | 0.2815 |
| b150-parallel | 0.0 | 0.5 | 0.059 | -0.016 | -0.490 | 0.47 | -0.08 | 0.197 | 0.277 | -0.0255 | 0.2255 |
| b150-parallel | 0.0 | 0.55 | 0.083 | 0.008 | -0.541 | 0.5192 | -0.08 | 0.246 | 0.326 | -0.0405 | 0.2405 |
| b150-parallel | 0.0 | 0.6 | 0.107 | 0.032 | -0.591 | 0.5671 | -0.08 | 0.294 | 0.374 | -0.0555 | 0.2555 |
| b150-parallel | 0.0 | 0.65 | 0.130 | 0.055 | -0.640 | 0.6143 | -0.08 | 0.341 | 0.421 | -0.0705 | 0.2705 |
| b150-parallel | 0.0 | 0.7 | 0.154 | 0.079 | -0.688 | 0.6608 | -0.08 | 0.388 | 0.468 | -0.085 | 0.285 |
| b150-toed | 7.1 | 0.5 | 0.135 | 0.060 | -0.486 | 0.4668 | -0.08 | 0.35 | 0.43 | -0.026 | 0.226 |
| b150-toed | 7.1 | 0.55 | 0.154 | 0.079 | -0.535 | 0.5137 | -0.08 | 0.387 | 0.467 | -0.0405 | 0.2405 |
| b150-toed | 7.1 | 0.6 | 0.170 | 0.095 | -0.584 | 0.5606 | -0.08 | 0.42 | 0.5 | -0.055 | 0.255 |
| b150-toed | 7.1 | 0.65 | 0.186 | 0.112 | -0.633 | 0.6072 | -0.08 | 0.453 | 0.533 | -0.0695 | 0.2695 |
| b150-toed | 7.1 | 0.7 | 0.202 | 0.127 | -0.681 | 0.6538 | -0.08 | 0.485 | 0.565 | -0.084 | 0.284 |
| b200-parallel | 0.0 | 0.5 | 0.031 | -0.069 | -0.485 | 0.4657 | -0.08 | 0.143 | 0.223 | -0.024 | 0.224 |
| b200-parallel | 0.0 | 0.55 | 0.057 | -0.043 | -0.539 | 0.5176 | -0.08 | 0.194 | 0.274 | -0.04 | 0.24 |
| b200-parallel | 0.0 | 0.6 | 0.083 | -0.017 | -0.591 | 0.5677 | -0.08 | 0.245 | 0.325 | -0.056 | 0.256 |
| b200-parallel | 0.0 | 0.65 | 0.107 | 0.007 | -0.642 | 0.6166 | -0.08 | 0.293 | 0.373 | -0.071 | 0.271 |
| b200-parallel | 0.0 | 0.7 | 0.131 | 0.031 | -0.692 | 0.6645 | -0.08 | 0.341 | 0.421 | -0.086 | 0.286 |
| b200-toed | 9.5 | 0.5 | 0.140 | 0.040 | -0.488 | 0.4688 | -0.08 | 0.359 | 0.439 | -0.028 | 0.228 |
| b200-toed | 9.5 | 0.55 | 0.156 | 0.056 | -0.538 | 0.5164 | -0.08 | 0.392 | 0.472 | -0.0425 | 0.2425 |
| b200-toed | 9.5 | 0.6 | 0.170 | 0.070 | -0.587 | 0.564 | -0.08 | 0.42 | 0.5 | -0.057 | 0.257 |
| b200-toed | 9.5 | 0.65 | 0.184 | 0.084 | -0.637 | 0.6112 | -0.08 | 0.449 | 0.529 | -0.072 | 0.272 |
| b200-toed | 9.5 | 0.7 | 0.198 | 0.098 | -0.686 | 0.6584 | -0.08 | 0.477 | 0.557 | -0.0865 | 0.2865 |
| b250-parallel | 0.0 | 0.5 | 0.001 | -0.124 | -0.474 | 0.455 | -0.08 | 0.082 | 0.162 | -0.0205 | 0.2205 |
| b250-parallel | 0.0 | 0.55 | 0.029 | -0.096 | -0.532 | 0.511 | -0.08 | 0.138 | 0.218 | -0.038 | 0.238 |
| b250-parallel | 0.0 | 0.6 | 0.055 | -0.070 | -0.588 | 0.564 | -0.08 | 0.191 | 0.271 | -0.0545 | 0.2545 |
| b250-parallel | 0.0 | 0.65 | 0.081 | -0.044 | -0.641 | 0.6151 | -0.08 | 0.242 | 0.322 | -0.0705 | 0.2705 |
| b250-parallel | 0.0 | 0.7 | 0.106 | -0.019 | -0.693 | 0.6649 | -0.08 | 0.292 | 0.372 | -0.086 | 0.286 |
| b250-toed | 11.8 | 0.5 | 0.145 | 0.020 | -0.489 | 0.4699 | -0.08 | 0.37 | 0.45 | -0.03 | 0.23 |
| b250-toed | 11.8 | 0.55 | 0.159 | 0.034 | -0.540 | 0.5182 | -0.08 | 0.397 | 0.477 | -0.0445 | 0.2445 |
| b250-toed | 11.8 | 0.6 | 0.170 | 0.045 | -0.590 | 0.5663 | -0.08 | 0.421 | 0.501 | -0.0595 | 0.2595 |
| b250-toed | 11.8 | 0.65 | 0.183 | 0.058 | -0.640 | 0.6141 | -0.08 | 0.446 | 0.526 | -0.074 | 0.274 |
| b250-toed | 11.8 | 0.7 | 0.195 | 0.070 | -0.689 | 0.6617 | -0.08 | 0.47 | 0.55 | -0.0885 | 0.2885 |
| b300-parallel | 0.0 | 0.5 | -0.034 | -0.184 | -0.454 | 0.4361 | -0.08 | 0.013 | 0.093 | -0.0145 | 0.2145 |
| b300-parallel | 0.0 | 0.55 | -0.003 | -0.153 | -0.519 | 0.4981 | -0.08 | 0.075 | 0.155 | -0.034 | 0.234 |
| b300-parallel | 0.0 | 0.6 | 0.026 | -0.124 | -0.578 | 0.5553 | -0.08 | 0.132 | 0.212 | -0.052 | 0.252 |
| b300-parallel | 0.0 | 0.65 | 0.053 | -0.097 | -0.635 | 0.6095 | -0.08 | 0.186 | 0.266 | -0.069 | 0.269 |
| b300-parallel | 0.0 | 0.7 | 0.079 | -0.071 | -0.689 | 0.6617 | -0.08 | 0.239 | 0.319 | -0.085 | 0.285 |
| b300-toed | 14.0 | 0.5 | 0.151 | 0.001 | -0.490 | 0.4703 | -0.08 | 0.381 | 0.461 | -0.032 | 0.232 |
| b300-toed | 14.0 | 0.55 | 0.161 | 0.011 | -0.541 | 0.5191 | -0.08 | 0.402 | 0.482 | -0.0465 | 0.2465 |
| b300-toed | 14.0 | 0.6 | 0.171 | 0.021 | -0.591 | 0.5676 | -0.08 | 0.423 | 0.503 | -0.0615 | 0.2615 |
| b300-toed | 14.0 | 0.65 | 0.182 | 0.032 | -0.641 | 0.6158 | -0.08 | 0.444 | 0.524 | -0.076 | 0.276 |
| b300-toed | 14.0 | 0.7 | 0.192 | 0.042 | -0.692 | 0.6639 | -0.08 | 0.464 | 0.544 | -0.0905 | 0.2905 |

## Monte Carlo sweep (all configurations)

File: `sweep.csv`.

One row for each arrangement, distance, flash plan, centre error, shot class and covered first image. Errors: speed in percent, angles in degrees. p95: 95th percentile of the absolute error. cal: with the aim and the level of the session calibration (0.1 and 0.1 degrees, vision-design 8.5). lin: the linear model of the same trials. first_order: the formula of vision-design 9.4 (parallel cameras) with N = the planned number of images.

15120 rows (CSV file only).

## Smallest baseline that passes all targets at all distances (sigma_c = 0.25 px)

File: `smallest_baseline.csv`.

For each flash plan and orientation: the smallest baseline of the sweep whose worst 95th percentile (all distances 0.5 m to 0.7 m, both shot classes, with and without a covered first image) is less than 0.9 x the target (margin 0.9), or else less than the target (margin 1.0). '-': no baseline of the sweep passes.

| plan | flashes | orientation | baseline_m | worst_speed_p95_pct | worst_vla_p95_deg | worst_hla_p95_deg | margin |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 0+3@1500 | 3 | parallel | - | - | - | - | - |
| 0+3@1500 | 3 | toed | - | - | - | - | - |
| 2+3@1500 | 5 | parallel | - | - | - | - | - |
| 2+3@1500 | 5 | toed | - | - | - | - | - |
| 2+3@1750 | 5 | parallel | - | - | - | - | - |
| 2+3@1750 | 5 | toed | - | - | - | - | - |
| 2+3@2000 | 5 | parallel | - | - | - | - | - |
| 2+3@2000 | 5 | toed | - | - | - | - | - |
| 2+3@2250 | 5 | parallel | - | - | - | - | - |
| 2+3@2250 | 5 | toed | - | - | - | - | - |
| 2+3@2500 | 5 | parallel | - | - | - | - | - |
| 2+3@2500 | 5 | toed | - | - | - | - | - |
| 2+4@1500 | 6 | parallel | - | - | - | - | - |
| 2+4@1500 | 6 | toed | - | - | - | - | - |
| 2+4@1750 | 6 | parallel | - | - | - | - | - |
| 2+4@1750 | 6 | toed | - | - | - | - | - |
| 2+4@2000 | 6 | parallel | - | - | - | - | - |
| 2+4@2000 | 6 | toed | - | - | - | - | - |
| 2+4@2250 | 6 | parallel | - | - | - | - | - |
| 2+4@2250 | 6 | toed | - | - | - | - | - |
| 2+4@2500 | 6 | parallel | - | - | - | - | - |
| 2+4@2500 | 6 | toed | 0.30 | 0.21 | 0.22 | 0.48 | 1 |
| 2+5@1500 | 7 | parallel | - | - | - | - | - |
| 2+5@1500 | 7 | toed | 0.30 | 0.18 | 0.22 | 0.50 | 1 |
| 2+5@1750 | 7 | parallel | - | - | - | - | - |
| 2+5@1750 | 7 | toed | 0.30 | 0.16 | 0.22 | 0.42 | 0.9 |
| 2+5@2000 | 7 | parallel | - | - | - | - | - |
| 2+5@2000 | 7 | toed | 0.25 | 0.20 | 0.23 | 0.43 | 0.9 |
| 2+5@2250 | 7 | parallel | - | - | - | - | - |
| 2+5@2250 | 7 | toed | - | - | - | - | - |
| 2+5@2500 | 7 | parallel | - | - | - | - | - |
| 2+5@2500 | 7 | toed | 0.30 | 0.21 | 0.22 | 0.48 | 1 |
| 2+6@1500 | 8 | parallel | - | - | - | - | - |
| 2+6@1500 | 8 | toed | 0.20 | 0.15 | 0.21 | 0.44 | 0.9 |
| 2+6@1750 | 8 | parallel | - | - | - | - | - |
| 2+6@1750 | 8 | toed | 0.20 | 0.20 | 0.22 | 0.44 | 0.9 |
| 2+6@2000 | 8 | parallel | - | - | - | - | - |
| 2+6@2000 | 8 | toed | 0.30 | 0.19 | 0.22 | 0.39 | 0.9 |
| 2+6@2250 | 8 | parallel | - | - | - | - | - |
| 2+6@2250 | 8 | toed | 0.30 | 0.20 | 0.22 | 0.47 | 1 |
| 2+6@2500 | 8 | parallel | - | - | - | - | - |
| 2+6@2500 | 8 | toed | - | - | - | - | - |

## Worst 95th percentile at 0.5 m and 0.7 m for each arrangement (sigma_c = 0.25 px)

File: `tradeoff.csv`.

Worst of both shot classes, with and without a covered first image, with the calibration terms. frac_lost: the largest part of the trials in which an image is not in the common view. Plans: the recommended plan, the plan of assumption A4 and the 6-flash plans.

| plan | arrangement | distance_m | speed_p95_pct | vla_p95_deg | hla_p95_deg | frac_lost | passes |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2+5@2000 | b60-parallel | 0.5 | 0.61 | 0.25 | 1.45 | 1.00 | no |
| 2+5@2000 | b60-parallel | 0.7 | 0.42 | 0.20 | 0.72 | 0.98 | no |
| 2+5@2000 | b60-toed | 0.5 | 0.60 | 0.25 | 1.40 | 1.00 | no |
| 2+5@2000 | b60-toed | 0.7 | 0.34 | 0.22 | 0.66 | 0.74 | no |
| 2+5@2000 | b100-parallel | 0.5 | 0.36 | 0.24 | 1.04 | 1.00 | no |
| 2+5@2000 | b100-parallel | 0.7 | 0.44 | 0.21 | 1.22 | 1.00 | no |
| 2+5@2000 | b100-toed | 0.5 | 0.38 | 0.22 | 0.90 | 1.00 | no |
| 2+5@2000 | b100-toed | 0.7 | 0.25 | 0.22 | 0.62 | 0.78 | no |
| 2+5@2000 | b150-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+5@2000 | b150-parallel | 0.7 | 0.34 | 0.24 | 1.02 | 1.00 | no |
| 2+5@2000 | b150-toed | 0.5 | 0.28 | 0.22 | 0.60 | 1.00 | no |
| 2+5@2000 | b150-toed | 0.7 | 0.20 | 0.21 | 0.52 | 0.88 | no |
| 2+5@2000 | b200-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+5@2000 | b200-parallel | 0.7 | 0.32 | 0.24 | 0.89 | 1.00 | no |
| 2+5@2000 | b200-toed | 0.5 | 0.22 | 0.22 | 0.48 | 1.00 | yes |
| 2+5@2000 | b200-toed | 0.7 | 0.16 | 0.21 | 0.47 | 0.93 | yes |
| 2+5@2000 | b250-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+5@2000 | b250-parallel | 0.7 | 0.31 | 0.24 | 0.71 | 1.00 | no |
| 2+5@2000 | b250-toed | 0.5 | 0.20 | 0.23 | 0.39 | 1.00 | yes |
| 2+5@2000 | b250-toed | 0.7 | 0.15 | 0.21 | 0.43 | 0.98 | yes |
| 2+5@2000 | b300-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+5@2000 | b300-parallel | 0.7 | 0.34 | 0.25 | 0.85 | 1.00 | no |
| 2+5@2000 | b300-toed | 0.5 | 0.17 | 0.21 | 0.36 | 1.00 | yes |
| 2+5@2000 | b300-toed | 0.7 | 0.14 | 0.21 | 0.38 | 1.00 | yes |
| 0+3@1500 | b60-parallel | 0.5 | 0.63 | 0.34 | 3.32 | 0.00 | no |
| 0+3@1500 | b60-parallel | 0.7 | 1.81 | 0.38 | 6.36 | 0.00 | no |
| 0+3@1500 | b60-toed | 0.5 | 0.73 | 0.33 | 3.40 | 0.00 | no |
| 0+3@1500 | b60-toed | 0.7 | 1.98 | 0.38 | 6.18 | 0.00 | no |
| 0+3@1500 | b100-parallel | 0.5 | 0.45 | 0.32 | 1.94 | 0.20 | no |
| 0+3@1500 | b100-parallel | 0.7 | 1.06 | 0.33 | 3.93 | 0.00 | no |
| 0+3@1500 | b100-toed | 0.5 | 0.52 | 0.29 | 1.98 | 0.00 | no |
| 0+3@1500 | b100-toed | 0.7 | 1.14 | 0.37 | 3.73 | 0.00 | no |
| 0+3@1500 | b150-parallel | 0.5 | 0.38 | 0.30 | 1.35 | 0.78 | no |
| 0+3@1500 | b150-parallel | 0.7 | 0.68 | 0.35 | 2.72 | 0.00 | no |
| 0+3@1500 | b150-toed | 0.5 | 0.44 | 0.28 | 1.43 | 0.00 | no |
| 0+3@1500 | b150-toed | 0.7 | 0.85 | 0.36 | 2.56 | 0.00 | no |
| 0+3@1500 | b200-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 0+3@1500 | b200-parallel | 0.7 | 0.57 | 0.35 | 2.01 | 0.00 | no |
| 0+3@1500 | b200-toed | 0.5 | 0.39 | 0.29 | 1.04 | 0.00 | no |
| 0+3@1500 | b200-toed | 0.7 | 0.76 | 0.34 | 2.04 | 0.00 | no |
| 0+3@1500 | b250-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 0+3@1500 | b250-parallel | 0.7 | 0.54 | 0.35 | 1.76 | 0.00 | no |
| 0+3@1500 | b250-toed | 0.5 | 0.41 | 0.30 | 0.90 | 0.00 | no |
| 0+3@1500 | b250-toed | 0.7 | 0.61 | 0.34 | 1.67 | 0.00 | no |
| 0+3@1500 | b300-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 0+3@1500 | b300-parallel | 0.7 | 0.51 | 0.36 | 1.38 | 0.29 | no |
| 0+3@1500 | b300-toed | 0.5 | 0.41 | 0.28 | 0.79 | 0.00 | no |
| 0+3@1500 | b300-toed | 0.7 | 0.60 | 0.33 | 1.42 | 0.00 | no |
| 2+4@1500 | b60-parallel | 0.5 | 0.63 | 0.29 | 1.86 | 0.79 | no |
| 2+4@1500 | b60-parallel | 0.7 | 0.58 | 0.24 | 2.19 | 0.00 | no |
| 2+4@1500 | b60-toed | 0.5 | 0.37 | 0.23 | 1.22 | 0.17 | no |
| 2+4@1500 | b60-toed | 0.7 | 0.64 | 0.24 | 2.17 | 0.00 | no |
| 2+4@1500 | b100-parallel | 0.5 | 0.43 | 0.27 | 1.16 | 1.00 | no |
| 2+4@1500 | b100-parallel | 0.7 | 0.40 | 0.25 | 1.70 | 0.00 | no |
| 2+4@1500 | b100-toed | 0.5 | 0.24 | 0.21 | 0.89 | 0.13 | no |
| 2+4@1500 | b100-toed | 0.7 | 0.51 | 0.23 | 1.69 | 0.00 | no |
| 2+4@1500 | b150-parallel | 0.5 | 0.32 | 0.24 | 0.76 | 1.00 | no |
| 2+4@1500 | b150-parallel | 0.7 | 0.30 | 0.23 | 1.24 | 0.00 | no |
| 2+4@1500 | b150-toed | 0.5 | 0.21 | 0.22 | 0.66 | 0.06 | no |
| 2+4@1500 | b150-toed | 0.7 | 0.38 | 0.23 | 1.20 | 0.00 | no |
| 2+4@1500 | b200-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+4@1500 | b200-parallel | 0.7 | 0.26 | 0.24 | 1.05 | 0.12 | no |
| 2+4@1500 | b200-toed | 0.5 | 0.19 | 0.22 | 0.54 | 0.02 | no |
| 2+4@1500 | b200-toed | 0.7 | 0.33 | 0.24 | 1.00 | 0.00 | no |
| 2+4@1500 | b250-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+4@1500 | b250-parallel | 0.7 | 0.32 | 0.25 | 0.84 | 0.67 | no |
| 2+4@1500 | b250-toed | 0.5 | 0.20 | 0.22 | 0.49 | 0.00 | yes |
| 2+4@1500 | b250-toed | 0.7 | 0.31 | 0.23 | 0.86 | 0.00 | no |
| 2+4@1500 | b300-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+4@1500 | b300-parallel | 0.7 | 0.34 | 0.27 | 0.81 | 1.00 | no |
| 2+4@1500 | b300-toed | 0.5 | 0.19 | 0.21 | 0.44 | 0.00 | yes |
| 2+4@1500 | b300-toed | 0.7 | 0.27 | 0.24 | 0.76 | 0.00 | no |
| 2+4@1750 | b60-parallel | 0.5 | 0.60 | 0.27 | 1.55 | 1.00 | no |
| 2+4@1750 | b60-parallel | 0.7 | 0.47 | 0.23 | 1.68 | 0.00 | no |
| 2+4@1750 | b60-toed | 0.5 | 0.55 | 0.24 | 1.51 | 0.70 | no |
| 2+4@1750 | b60-toed | 0.7 | 0.50 | 0.24 | 1.78 | 0.00 | no |
| 2+4@1750 | b100-parallel | 0.5 | 0.39 | 0.23 | 1.00 | 1.00 | no |
| 2+4@1750 | b100-parallel | 0.7 | 0.33 | 0.22 | 1.42 | 0.00 | no |
| 2+4@1750 | b100-toed | 0.5 | 0.36 | 0.22 | 0.90 | 0.69 | no |
| 2+4@1750 | b100-toed | 0.7 | 0.36 | 0.23 | 1.43 | 0.00 | no |
| 2+4@1750 | b150-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+4@1750 | b150-parallel | 0.7 | 0.27 | 0.24 | 1.08 | 0.22 | no |
| 2+4@1750 | b150-toed | 0.5 | 0.24 | 0.21 | 0.60 | 0.60 | no |
| 2+4@1750 | b150-toed | 0.7 | 0.28 | 0.22 | 1.03 | 0.00 | no |
| 2+4@1750 | b200-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+4@1750 | b200-parallel | 0.7 | 0.33 | 0.24 | 0.87 | 0.65 | no |
| 2+4@1750 | b200-toed | 0.5 | 0.20 | 0.22 | 0.51 | 0.51 | no |
| 2+4@1750 | b200-toed | 0.7 | 0.25 | 0.23 | 0.87 | 0.00 | no |
| 2+4@1750 | b250-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+4@1750 | b250-parallel | 0.7 | 0.30 | 0.26 | 0.81 | 1.00 | no |
| 2+4@1750 | b250-toed | 0.5 | 0.20 | 0.23 | 0.42 | 0.43 | yes |
| 2+4@1750 | b250-toed | 0.7 | 0.25 | 0.23 | 0.73 | 0.00 | no |
| 2+4@1750 | b300-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+4@1750 | b300-parallel | 0.7 | 0.28 | 0.26 | 0.68 | 1.00 | no |
| 2+4@1750 | b300-toed | 0.5 | 0.16 | 0.21 | 0.38 | 0.31 | yes |
| 2+4@1750 | b300-toed | 0.7 | 0.23 | 0.23 | 0.62 | 0.00 | no |
| 2+4@2000 | b60-parallel | 0.5 | 0.56 | 0.25 | 1.44 | 1.00 | no |
| 2+4@2000 | b60-parallel | 0.7 | 0.41 | 0.22 | 1.45 | 0.06 | no |
| 2+4@2000 | b60-toed | 0.5 | 0.62 | 0.25 | 1.42 | 1.00 | no |
| 2+4@2000 | b60-toed | 0.7 | 0.44 | 0.23 | 1.44 | 0.00 | no |
| 2+4@2000 | b100-parallel | 0.5 | 0.38 | 0.23 | 1.05 | 1.00 | no |
| 2+4@2000 | b100-parallel | 0.7 | 0.34 | 0.23 | 1.16 | 0.32 | no |
| 2+4@2000 | b100-toed | 0.5 | 0.38 | 0.22 | 0.88 | 1.00 | no |
| 2+4@2000 | b100-toed | 0.7 | 0.29 | 0.22 | 1.16 | 0.00 | no |
| 2+4@2000 | b150-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+4@2000 | b150-parallel | 0.7 | 0.37 | 0.23 | 1.04 | 0.69 | no |
| 2+4@2000 | b150-toed | 0.5 | 0.26 | 0.22 | 0.58 | 0.98 | no |
| 2+4@2000 | b150-toed | 0.7 | 0.25 | 0.23 | 0.96 | 0.00 | no |
| 2+4@2000 | b200-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+4@2000 | b200-parallel | 0.7 | 0.33 | 0.24 | 0.88 | 1.00 | no |
| 2+4@2000 | b200-toed | 0.5 | 0.22 | 0.22 | 0.47 | 0.95 | yes |
| 2+4@2000 | b200-toed | 0.7 | 0.21 | 0.22 | 0.72 | 0.00 | no |
| 2+4@2000 | b250-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+4@2000 | b250-parallel | 0.7 | 0.28 | 0.23 | 0.81 | 1.00 | no |
| 2+4@2000 | b250-toed | 0.5 | 0.18 | 0.21 | 0.40 | 0.88 | yes |
| 2+4@2000 | b250-toed | 0.7 | 0.23 | 0.21 | 0.63 | 0.01 | no |
| 2+4@2000 | b300-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+4@2000 | b300-parallel | 0.7 | 0.30 | 0.25 | 0.83 | 1.00 | no |
| 2+4@2000 | b300-toed | 0.5 | 0.18 | 0.21 | 0.35 | 0.78 | yes |
| 2+4@2000 | b300-toed | 0.7 | 0.21 | 0.22 | 0.56 | 0.05 | no |
| 2+4@2250 | b60-parallel | 0.5 | 0.56 | 0.23 | 1.22 | 1.00 | no |
| 2+4@2250 | b60-parallel | 0.7 | 0.57 | 0.22 | 2.02 | 0.48 | no |
| 2+4@2250 | b60-toed | 0.5 | 0.58 | 0.23 | 1.26 | 1.00 | no |
| 2+4@2250 | b60-toed | 0.7 | 0.44 | 0.22 | 1.28 | 0.21 | no |
| 2+4@2250 | b100-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+4@2250 | b100-parallel | 0.7 | 0.49 | 0.23 | 1.43 | 0.73 | no |
| 2+4@2250 | b100-toed | 0.5 | 0.37 | 0.22 | 0.74 | 1.00 | no |
| 2+4@2250 | b100-toed | 0.7 | 0.34 | 0.22 | 1.05 | 0.26 | no |
| 2+4@2250 | b150-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+4@2250 | b150-parallel | 0.7 | 0.40 | 0.23 | 0.98 | 0.99 | no |
| 2+4@2250 | b150-toed | 0.5 | 0.25 | 0.21 | 0.54 | 1.00 | no |
| 2+4@2250 | b150-toed | 0.7 | 0.27 | 0.22 | 0.78 | 0.34 | no |
| 2+4@2250 | b200-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+4@2250 | b200-parallel | 0.7 | 0.30 | 0.24 | 0.81 | 1.00 | no |
| 2+4@2250 | b200-toed | 0.5 | 0.21 | 0.22 | 0.45 | 1.00 | yes |
| 2+4@2250 | b200-toed | 0.7 | 0.22 | 0.21 | 0.68 | 0.39 | no |
| 2+4@2250 | b250-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+4@2250 | b250-parallel | 0.7 | 0.25 | 0.23 | 0.64 | 1.00 | no |
| 2+4@2250 | b250-toed | 0.5 | 0.18 | 0.21 | 0.39 | 1.00 | yes |
| 2+4@2250 | b250-toed | 0.7 | 0.21 | 0.21 | 0.59 | 0.42 | no |
| 2+4@2250 | b300-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+4@2250 | b300-parallel | 0.7 | inf | inf | inf | 1.00 | no |
| 2+4@2250 | b300-toed | 0.5 | 0.16 | 0.21 | 0.35 | 1.00 | yes |
| 2+4@2250 | b300-toed | 0.7 | 0.20 | 0.22 | 0.51 | 0.45 | no |
| 2+4@2500 | b60-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+4@2500 | b60-parallel | 0.7 | 0.75 | 0.22 | 2.08 | 0.84 | no |
| 2+4@2500 | b60-toed | 0.5 | 0.52 | 0.23 | 1.17 | 1.00 | no |
| 2+4@2500 | b60-toed | 0.7 | 0.68 | 0.21 | 1.80 | 0.59 | no |
| 2+4@2500 | b100-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+4@2500 | b100-parallel | 0.7 | 0.53 | 0.22 | 1.32 | 1.00 | no |
| 2+4@2500 | b100-toed | 0.5 | 0.35 | 0.21 | 0.71 | 1.00 | no |
| 2+4@2500 | b100-toed | 0.7 | 0.43 | 0.21 | 1.20 | 0.65 | no |
| 2+4@2500 | b150-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+4@2500 | b150-parallel | 0.7 | 0.37 | 0.23 | 0.90 | 1.00 | no |
| 2+4@2500 | b150-toed | 0.5 | 0.25 | 0.22 | 0.50 | 1.00 | yes |
| 2+4@2500 | b150-toed | 0.7 | 0.32 | 0.22 | 0.88 | 0.70 | no |
| 2+4@2500 | b200-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+4@2500 | b200-parallel | 0.7 | 0.29 | 0.23 | 0.72 | 1.00 | no |
| 2+4@2500 | b200-toed | 0.5 | 0.19 | 0.21 | 0.40 | 1.00 | yes |
| 2+4@2500 | b200-toed | 0.7 | 0.25 | 0.21 | 0.69 | 0.73 | no |
| 2+4@2500 | b250-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+4@2500 | b250-parallel | 0.7 | 0.30 | 0.23 | 0.93 | 1.00 | no |
| 2+4@2500 | b250-toed | 0.5 | 0.17 | 0.21 | 0.35 | 1.00 | yes |
| 2+4@2500 | b250-toed | 0.7 | 0.23 | 0.22 | 0.56 | 0.81 | no |
| 2+4@2500 | b300-parallel | 0.5 | inf | inf | inf | 1.00 | no |
| 2+4@2500 | b300-parallel | 0.7 | inf | inf | inf | 1.00 | no |
| 2+4@2500 | b300-toed | 0.5 | 0.16 | 0.21 | 0.33 | 1.00 | yes |
| 2+4@2500 | b300-toed | 0.7 | 0.21 | 0.22 | 0.48 | 0.84 | yes |

## Rendered moving ball images: bias and spread of the centre (reference estimator)

File: `rendered_summary.csv`.

bias: the mean error (estimated circle centre minus the true ellipse centre). std: the standard deviation about the bias. peak_dn: the brightest pixel of a ball image. mean_dn: the mean grey level inside 0.8 x the radius. psf: the lens blur (Gaussian sigma) for one focus at 0.583 m and F2.0. The strobe energy is the same at all distances: the brightest moving ball pixel is 220 DN at 0.5 m without noise. 'centre-wide': the same strobe with a flash width of 12 us x (D / 0.5)^2 (24 us at 0.7 m): the same light as at 0.5 m, and more motion blur.

| strobe | distance_m | shot_class | camera | n | bias_x_px | bias_y_px | bias_r_px | std_x_px | std_y_px | std_r_px | peak_dn | mean_dn | psf_px |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| centre | 0.5 | driver | a | 51 | 1.39 | -0.42 | -1.18 | 0.31 | 0.24 | 0.12 | 243 | 168 | 0.31 |
| centre | 0.5 | driver | b | 49 | -1.39 | -0.33 | -1.23 | 0.52 | 0.22 | 0.25 | 246 | 169 | 0.31 |
| centre | 0.5 | short_iron | a | 80 | 1.35 | -0.49 | -1.13 | 0.25 | 0.16 | 0.09 | 248 | 173 | 0.31 |
| centre | 0.5 | short_iron | b | 80 | -1.30 | -0.21 | -1.13 | 0.32 | 0.26 | 0.15 | 247 | 173 | 0.31 |
| centre | 0.6 | driver | a | 62 | 1.03 | -0.34 | -0.95 | 0.21 | 0.16 | 0.10 | 168 | 119 | 0.24 |
| centre | 0.6 | driver | b | 58 | -1.12 | -0.24 | -1.03 | 0.52 | 0.15 | 0.27 | 168 | 120 | 0.24 |
| centre | 0.6 | short_iron | a | 80 | 0.94 | -0.39 | -0.89 | 0.15 | 0.08 | 0.07 | 169 | 122 | 0.24 |
| centre | 0.6 | short_iron | b | 80 | -0.86 | -0.22 | -0.87 | 0.09 | 0.12 | 0.05 | 168 | 122 | 0.24 |
| centre | 0.7 | driver | a | 76 | 0.83 | -0.29 | -0.82 | 0.27 | 0.10 | 0.14 | 122 | 85 | 0.31 |
| centre | 0.7 | driver | b | 65 | -0.96 | -0.20 | -0.92 | 0.60 | 0.09 | 0.32 | 123 | 87 | 0.31 |
| centre | 0.7 | short_iron | a | 80 | 0.76 | -0.30 | -0.77 | 0.20 | 0.08 | 0.10 | 123 | 88 | 0.31 |
| centre | 0.7 | short_iron | b | 80 | -0.64 | -0.20 | -0.73 | 0.06 | 0.07 | 0.03 | 124 | 88 | 0.31 |
| side | 0.5 | driver | a | 50 | -1.02 | -0.45 | -1.05 | 0.28 | 0.34 | 0.06 | 255 | 167 | 0.31 |
| side | 0.5 | driver | b | 49 | -1.84 | -0.08 | -1.37 | 1.45 | 0.32 | 0.86 | 255 | 132 | 0.31 |
| side | 0.5 | short_iron | a | 79 | -0.86 | -0.37 | -0.93 | 0.11 | 0.35 | 0.08 | 255 | 172 | 0.31 |
| side | 0.5 | short_iron | b | 79 | -1.26 | 0.19 | -0.96 | 0.56 | 0.36 | 0.31 | 255 | 135 | 0.31 |
| side | 0.6 | driver | a | 64 | -0.75 | -0.31 | -0.86 | 0.18 | 0.27 | 0.07 | 197 | 120 | 0.24 |
| side | 0.6 | driver | b | 56 | -1.44 | -0.07 | -1.11 | 1.04 | 0.20 | 0.61 | 197 | 106 | 0.24 |
| side | 0.6 | short_iron | a | 80 | -0.64 | -0.39 | -0.81 | 0.05 | 0.12 | 0.04 | 197 | 132 | 0.24 |
| side | 0.6 | short_iron | b | 80 | -0.96 | 0.03 | -0.80 | 0.30 | 0.18 | 0.18 | 197 | 111 | 0.24 |
| side | 0.7 | driver | a | 76 | -0.61 | -0.26 | -0.77 | 0.21 | 0.17 | 0.11 | 144 | 89 | 0.31 |
| side | 0.7 | driver | b | 64 | -1.36 | -0.06 | -1.06 | 1.01 | 0.15 | 0.59 | 144 | 83 | 0.31 |
| side | 0.7 | short_iron | a | 80 | -0.52 | -0.33 | -0.72 | 0.05 | 0.10 | 0.03 | 145 | 101 | 0.31 |
| side | 0.7 | short_iron | b | 80 | -0.79 | -0.05 | -0.71 | 0.18 | 0.11 | 0.11 | 144 | 89 | 0.31 |
| centre-wide | 0.7 | driver | a | 79 | 0.78 | -0.27 | -0.92 | 0.13 | 0.09 | 0.09 | 239 | 168 | 0.31 |
| centre-wide | 0.7 | driver | b | 64 | -0.82 | -0.24 | -0.98 | 0.18 | 0.10 | 0.10 | 238 | 173 | 0.31 |
| centre-wide | 0.7 | short_iron | a | 80 | 0.74 | -0.29 | -0.80 | 0.12 | 0.06 | 0.06 | 246 | 178 | 0.31 |
| centre-wide | 0.7 | short_iron | b | 80 | -0.67 | -0.22 | -0.79 | 0.07 | 0.05 | 0.04 | 244 | 178 | 0.31 |

## Rendered shots: shot values from the reference estimator (end to end)

File: `rendered_e2e.csv`.

Plan 2+5@2000 (only the 5 flashes after the launch are rendered), arrangement b250-toed. The centres of the reference estimator, the correction of the sphere image (vision-design 8.3 step 1), the triangulation and the fit. No calibration terms (the true aim and level).

| strobe | distance_m | shot_class | shots | mean_used | speed_mean_pct | speed_std_pct | speed_p95_pct | vla_mean_deg | vla_std_deg | vla_p95_deg | hla_mean_deg | hla_std_deg | hla_p95_deg |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| centre | 0.5 | driver | 16 | 3.1 | -0.442 | 0.060 | 0.559 | -0.003 | 0.007 | 0.016 | 0.142 | 0.094 | 0.279 |
| centre | 0.5 | short_iron | 16 | 5.0 | -0.402 | 0.024 | 0.436 | -0.012 | 0.007 | 0.021 | 0.110 | 0.061 | 0.206 |
| centre | 0.6 | driver | 16 | 3.6 | -0.424 | 0.055 | 0.536 | -0.004 | 0.003 | 0.009 | 0.076 | 0.041 | 0.146 |
| centre | 0.6 | short_iron | 16 | 5.0 | -0.337 | 0.015 | 0.359 | -0.002 | 0.004 | 0.008 | -0.000 | 0.030 | 0.053 |
| centre | 0.7 | driver | 16 | 4.1 | -0.441 | 0.069 | 0.557 | 0.001 | 0.004 | 0.007 | 0.071 | 0.062 | 0.164 |
| centre | 0.7 | short_iron | 16 | 5.0 | -0.324 | 0.022 | 0.360 | -0.000 | 0.006 | 0.009 | -0.043 | 0.035 | 0.089 |
| side | 0.5 | driver | 16 | 3.1 | -0.304 | 0.202 | 0.662 | 0.017 | 0.012 | 0.033 | -0.022 | 0.167 | 0.282 |
| side | 0.5 | short_iron | 16 | 4.9 | -0.085 | 0.039 | 0.144 | -0.032 | 0.021 | 0.056 | -0.206 | 0.044 | 0.273 |
| side | 0.6 | driver | 16 | 3.5 | -0.232 | 0.087 | 0.395 | 0.016 | 0.011 | 0.031 | 0.004 | 0.092 | 0.156 |
| side | 0.6 | short_iron | 16 | 5.0 | -0.044 | 0.041 | 0.117 | -0.005 | 0.012 | 0.025 | -0.158 | 0.075 | 0.261 |
| side | 0.7 | driver | 16 | 4.0 | -0.293 | 0.129 | 0.487 | 0.011 | 0.008 | 0.023 | 0.037 | 0.086 | 0.155 |
| side | 0.7 | short_iron | 16 | 5.0 | -0.035 | 0.027 | 0.081 | -0.001 | 0.009 | 0.018 | -0.138 | 0.043 | 0.188 |
| centre-wide | 0.7 | driver | 16 | 4.0 | -0.350 | 0.016 | 0.377 | -0.008 | 0.004 | 0.015 | 0.017 | 0.021 | 0.050 |
| centre-wide | 0.7 | short_iron | 16 | 5.0 | -0.314 | 0.011 | 0.329 | -0.000 | 0.005 | 0.009 | -0.017 | 0.027 | 0.056 |

## Light on the ball against the distance (rendered, one strobe setting)

File: `light.csv`.

Strobe between the cameras, the same energy at all distances. mean_dn: the mean grey level inside 0.8 x the radius of all moving ball images (both cameras, both classes). ratio_to_0_5: mean_dn / mean_dn at 0.5 m. inverse_square: (0.5 / D)^2.

| distance_m | mean_dn | peak_dn | ratio_to_0_5 | inverse_square |
| --- | --- | --- | --- | --- |
| 0.5 | 171.4 | 248 | 1.000 | 1.000 |
| 0.6 | 120.7 | 169 | 0.704 | 0.694 |
| 0.7 | 87.1 | 124 | 0.508 | 0.510 |

## Rendered moving ball images: the error of each centre (reference estimator)

File: `rendered_images.csv`.

1981 rows (CSV file only).

## Requirement FX-1 for each arrangement (method of calibration-fixture-spec appendix A)

File: `fixture_fx1.csv`.

aim, level and scale (1 sigma) for sigma_c = 0.1 px. FX-1: the largest sigma_c that gives aim and level of 0.1 degree or less and 3 x the scale uncertainty of 0.3 % or less. The placement of this study (not of the specification).

| arrangement | distance_m | aim_deg | level_deg | scale_pct | fx1_px | limited_by |
| --- | --- | --- | --- | --- | --- | --- |
| b60-parallel | 0.5 | 0.033 | 0.029 | 0.052 | 0.193 | scale |
| b60-parallel | 0.7 | 0.042 | 0.039 | 0.071 | 0.141 | scale |
| b60-toed | 0.5 | 0.033 | 0.029 | 0.051 | 0.196 | scale |
| b60-toed | 0.7 | 0.041 | 0.038 | 0.070 | 0.143 | scale |
| b100-parallel | 0.5 | 0.033 | 0.029 | 0.037 | 0.273 | scale |
| b100-parallel | 0.7 | 0.042 | 0.039 | 0.051 | 0.197 | scale |
| b100-toed | 0.5 | 0.032 | 0.029 | 0.036 | 0.278 | scale |
| b100-toed | 0.7 | 0.041 | 0.039 | 0.050 | 0.201 | scale |
| b150-parallel | 0.5 | 0.033 | 0.029 | 0.030 | 0.304 | aim |
| b150-parallel | 0.7 | 0.043 | 0.040 | 0.042 | 0.234 | aim |
| b150-toed | 0.5 | 0.032 | 0.029 | 0.030 | 0.311 | aim |
| b150-toed | 0.7 | 0.042 | 0.039 | 0.041 | 0.240 | aim |
| b200-parallel | 0.5 | 0.032 | 0.028 | 0.027 | 0.314 | aim |
| b200-parallel | 0.7 | 0.043 | 0.040 | 0.039 | 0.233 | aim |
| b200-toed | 0.5 | 0.032 | 0.029 | 0.027 | 0.316 | aim |
| b200-toed | 0.7 | 0.042 | 0.039 | 0.038 | 0.239 | aim |
| b250-parallel | 0.5 | 0.030 | 0.027 | 0.025 | 0.333 | aim |
| b250-parallel | 0.7 | 0.043 | 0.039 | 0.037 | 0.235 | aim |
| b250-toed | 0.5 | 0.031 | 0.029 | 0.026 | 0.321 | aim |
| b250-toed | 0.7 | 0.042 | 0.039 | 0.037 | 0.239 | aim |
| b300-parallel | 0.5 | 0.027 | 0.025 | 0.023 | 0.366 | aim |
| b300-parallel | 0.7 | 0.042 | 0.039 | 0.036 | 0.239 | aim |
| b300-toed | 0.5 | 0.031 | 0.029 | 0.026 | 0.326 | aim |
| b300-toed | 0.7 | 0.042 | 0.040 | 0.036 | 0.240 | aim |

## Fixture in the view of the two cameras (b250-toed)

File: `fixture_view.csv`.

The four balls of the fixture (design positions). height: the camera height. shift: the unit along the target line from its nominal place. min_gap_ratio: the smallest gap between two ball outlines / the smaller radius (requirement 0.20, calibration-fixture-spec 6.3). min_edge_px: the smallest distance of a ball outline from the edge of an image.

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

## Rendered fixture balls: centre error (reference estimator, b250-toed)

File: `fixture_rendered.csv`.

Calibration frames with one flash of the shot width, the same strobe as the shots. The mean of `frames` frames. After the correction of the sphere image. rms_total: sqrt(mean(dx^2 + dy^2) / 2) of all balls and cameras: the value that requirement FX-1 limits. fit_rms_x: the same without the correction (circle centre minus ellipse centre, x only). aim_err, level_err: the largest error of the aim and of the level, and scale_err the mean scale error, that these centre errors give through the linear fit of the fixture solver (one value for each placement; the limits of the specification 14.3 are 0.1 degree and 0.3 %).

| distance_m | frames | n | bias_x_px | bias_y_px | std_x_px | std_y_px | rms_total_px | max_abs_px | bias_r_px | fit_rms_x_px | peak_dn | fx1_px | aim_err_deg | level_err_deg | scale_err_pct |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.5 | 1 | 24 | 0.242 | -0.268 | 0.991 | 0.900 | 0.961 | 2.369 | -0.864 | 1.013 | 227 | 0.239 | 0.307 | 0.305 | -0.412 |
| 0.5 | 8 | 24 | 0.243 | -0.234 | 0.960 | 0.894 | 0.939 | 2.394 | -0.829 | 0.984 | 221 | 0.239 | 0.307 | 0.308 | -0.402 |
| 0.6 | 1 | 24 | 0.163 | -0.120 | 0.764 | 0.505 | 0.650 | 1.483 | -0.671 | 0.775 | 157 | 0.239 | 0.262 | 0.247 | -0.325 |
| 0.6 | 8 | 24 | 0.174 | -0.130 | 0.772 | 0.492 | 0.652 | 1.616 | -0.677 | 0.786 | 154 | 0.239 | 0.246 | 0.232 | -0.340 |
| 0.7 | 1 | 24 | 0.158 | 0.019 | 0.661 | 0.394 | 0.544 | 1.463 | -0.551 | 0.676 | 116 | 0.239 | 0.222 | 0.217 | -0.331 |
| 0.7 | 8 | 24 | 0.158 | 0.021 | 0.665 | 0.393 | 0.546 | 1.515 | -0.541 | 0.681 | 112 | 0.239 | 0.184 | 0.189 | -0.360 |

## Pass or fail of the first targets: b250-toed, plan 2+5@2000

File: `recommended.csv`.

10000 trials each. p95 with the calibration terms (aim and level 0.1 degree). Targets (Vision 4): speed 1 %, VLA 0.5 degree, HLA 0.5 degree for 95 of 100 shots. sigma_c 0.248 px: the spread that the rendered images give with the reference estimator (bias not included).

| sigma_c_px | distance_m | shot_class | covered | mean_used | speed_p95_pct | vla_p95_deg | hla_p95_deg | speed_pass | vla_pass | hla_pass |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.1 | 0.5 | driver | no | 3.13 | 0.04 | 0.20 | 0.21 | yes | yes | yes |
| 0.1 | 0.5 | driver | yes | 2.13 | 0.08 | 0.20 | 0.24 | yes | yes | yes |
| 0.1 | 0.5 | short_iron | no | 5.00 | 0.03 | 0.20 | 0.21 | yes | yes | yes |
| 0.1 | 0.5 | short_iron | yes | 4.00 | 0.04 | 0.19 | 0.23 | yes | yes | yes |
| 0.1 | 0.6 | driver | no | 3.59 | 0.04 | 0.19 | 0.21 | yes | yes | yes |
| 0.1 | 0.6 | driver | yes | 2.59 | 0.08 | 0.20 | 0.25 | yes | yes | yes |
| 0.1 | 0.6 | short_iron | no | 5.00 | 0.04 | 0.20 | 0.22 | yes | yes | yes |
| 0.1 | 0.6 | short_iron | yes | 4.00 | 0.05 | 0.20 | 0.24 | yes | yes | yes |
| 0.1 | 0.7 | driver | no | 4.01 | 0.04 | 0.20 | 0.21 | yes | yes | yes |
| 0.1 | 0.7 | driver | yes | 3.01 | 0.06 | 0.20 | 0.24 | yes | yes | yes |
| 0.1 | 0.7 | short_iron | no | 5.00 | 0.04 | 0.19 | 0.23 | yes | yes | yes |
| 0.1 | 0.7 | short_iron | yes | 4.00 | 0.05 | 0.20 | 0.25 | yes | yes | yes |
| 0.25 | 0.5 | driver | no | 3.13 | 0.09 | 0.20 | 0.26 | yes | yes | yes |
| 0.25 | 0.5 | driver | yes | 2.14 | 0.19 | 0.21 | 0.41 | yes | yes | yes |
| 0.25 | 0.5 | short_iron | no | 5.00 | 0.07 | 0.20 | 0.24 | yes | yes | yes |
| 0.25 | 0.5 | short_iron | yes | 4.00 | 0.10 | 0.20 | 0.28 | yes | yes | yes |
| 0.25 | 0.6 | driver | no | 3.59 | 0.10 | 0.20 | 0.28 | yes | yes | yes |
| 0.25 | 0.6 | driver | yes | 2.59 | 0.19 | 0.21 | 0.44 | yes | yes | yes |
| 0.25 | 0.6 | short_iron | no | 5.00 | 0.09 | 0.20 | 0.28 | yes | yes | yes |
| 0.25 | 0.6 | short_iron | yes | 4.00 | 0.12 | 0.20 | 0.34 | yes | yes | yes |
| 0.25 | 0.7 | driver | no | 4.01 | 0.10 | 0.20 | 0.27 | yes | yes | yes |
| 0.25 | 0.7 | driver | yes | 3.01 | 0.15 | 0.20 | 0.38 | yes | yes | yes |
| 0.25 | 0.7 | short_iron | no | 5.00 | 0.10 | 0.20 | 0.32 | yes | yes | yes |
| 0.25 | 0.7 | short_iron | yes | 4.00 | 0.14 | 0.21 | 0.42 | yes | yes | yes |
| 0.248 | 0.5 | driver | no | 3.13 | 0.09 | 0.20 | 0.26 | yes | yes | yes |
| 0.248 | 0.5 | driver | yes | 2.13 | 0.19 | 0.21 | 0.40 | yes | yes | yes |
| 0.248 | 0.5 | short_iron | no | 5.00 | 0.07 | 0.20 | 0.25 | yes | yes | yes |
| 0.248 | 0.5 | short_iron | yes | 4.00 | 0.10 | 0.20 | 0.28 | yes | yes | yes |
| 0.248 | 0.6 | driver | no | 3.59 | 0.10 | 0.20 | 0.27 | yes | yes | yes |
| 0.248 | 0.6 | driver | yes | 2.60 | 0.18 | 0.21 | 0.45 | yes | yes | yes |
| 0.248 | 0.6 | short_iron | no | 5.00 | 0.09 | 0.20 | 0.27 | yes | yes | yes |
| 0.248 | 0.6 | short_iron | yes | 4.00 | 0.12 | 0.20 | 0.34 | yes | yes | yes |
| 0.248 | 0.7 | driver | no | 4.01 | 0.10 | 0.20 | 0.27 | yes | yes | yes |
| 0.248 | 0.7 | driver | yes | 3.01 | 0.15 | 0.20 | 0.38 | yes | yes | yes |
| 0.248 | 0.7 | short_iron | no | 5.00 | 0.10 | 0.20 | 0.32 | yes | yes | yes |
| 0.248 | 0.7 | short_iron | yes | 4.00 | 0.13 | 0.21 | 0.42 | yes | yes | yes |
| 0.5 | 0.5 | driver | no | 3.13 | 0.19 | 0.21 | 0.38 | yes | yes | yes |
| 0.5 | 0.5 | driver | yes | 2.14 | 0.38 | 0.26 | 0.73 | yes | yes | no |
| 0.5 | 0.5 | short_iron | no | 5.00 | 0.14 | 0.21 | 0.34 | yes | yes | yes |
| 0.5 | 0.5 | short_iron | yes | 4.00 | 0.20 | 0.22 | 0.43 | yes | yes | yes |
| 0.5 | 0.6 | driver | no | 3.59 | 0.20 | 0.22 | 0.42 | yes | yes | yes |
| 0.5 | 0.6 | driver | yes | 2.58 | 0.38 | 0.26 | 0.86 | yes | yes | no |
| 0.5 | 0.6 | short_iron | no | 5.00 | 0.18 | 0.21 | 0.42 | yes | yes | yes |
| 0.5 | 0.6 | short_iron | yes | 4.00 | 0.24 | 0.23 | 0.58 | yes | yes | no |
| 0.5 | 0.7 | driver | no | 4.01 | 0.19 | 0.21 | 0.42 | yes | yes | yes |
| 0.5 | 0.7 | driver | yes | 3.01 | 0.30 | 0.23 | 0.67 | yes | yes | no |
| 0.5 | 0.7 | short_iron | no | 5.00 | 0.21 | 0.22 | 0.53 | yes | yes | no |
| 0.5 | 0.7 | short_iron | yes | 4.00 | 0.27 | 0.24 | 0.74 | yes | yes | no |

## Largest session distance at which each first target passes

File: `dmax.csv`.

The largest distance of the grid 0.50 m to 1.00 m (steps of 0.05 m) at which the target passes, with all the smaller distances of the grid, for both shot classes, with and without a covered first image. A value at the end of the grid means 'this value or more'. The range of the product is 0.5 m to 0.7 m (owner decision): a larger value shows the margin only. '<0.50': fails at 0.5 m.

| arrangement | plan | sigma_c_px | speed_dmax_m | vla_dmax_m | hla_dmax_m |
| --- | --- | --- | --- | --- | --- |
| b250-toed | 2+5@2000 | 0.1 | 1.00 | 1.00 | 1.00 |
| b250-toed | 2+5@2000 | 0.25 | 1.00 | 1.00 | 0.75 |
| b250-toed | 2+5@2000 | 0.248 | 1.00 | 1.00 | 0.75 |
| b250-toed | 2+5@2000 | 0.5 | 1.00 | 1.00 | <0.50 |
| b250-toed | 0+3@1500 | 0.1 | 1.00 | 1.00 | 0.55 |
| b250-toed | 0+3@1500 | 0.25 | 0.90 | 1.00 | <0.50 |
| b250-toed | 0+3@1500 | 0.248 | 0.95 | 1.00 | <0.50 |
| b250-toed | 0+3@1500 | 0.5 | 0.55 | 0.55 | <0.50 |

## Largest centre error that passes all targets at 0.5 m and 0.7 m (b250-toed)

File: `required_sigma_c.csv`.

The largest value of the grid 0.05 px to 0.6 px (steps of 0.05 px) at which all three targets pass at 0.5 m and at 0.7 m for both shot classes, with and without a covered first image. '<' the first value of the grid: no value passes.

| plan | flashes | spin_limit_rpm | sigma_c_max_px |
| --- | --- | --- | --- |
| 0+3@1500 | 3 | 20000 | 0.05 |
| 2+3@1500 | 5 | 20000 | 0.05 |
| 2+3@1750 | 5 | 17143 | 0.05 |
| 2+3@2000 | 5 | 15000 | 0.05 |
| 2+3@2250 | 5 | 13333 | 0.05 |
| 2+3@2500 | 5 | 12000 | 0.10 |
| 2+4@1500 | 6 | 20000 | 0.10 |
| 2+4@1750 | 6 | 17143 | 0.15 |
| 2+4@2000 | 6 | 15000 | 0.15 |
| 2+4@2250 | 6 | 13333 | 0.20 |
| 2+4@2500 | 6 | 12000 | 0.20 |
| 2+5@1500 | 7 | 20000 | 0.20 |
| 2+5@1750 | 7 | 17143 | 0.25 |
| 2+5@2000 | 7 | 15000 | 0.30 |
| 2+5@2250 | 7 | 13333 | 0.20 |
| 2+5@2500 | 7 | 12000 | 0.20 |
| 2+6@1500 | 8 | 20000 | 0.30 |
| 2+6@1750 | 8 | 17143 | 0.35 |
| 2+6@2000 | 8 | 15000 | 0.30 |
| 2+6@2250 | 8 | 13333 | 0.20 |
| 2+6@2500 | 8 | 12000 | 0.20 |

## Ball image size

File: `ball_size.csv`.

Pinhole radius f R / D (f = 1333.3 px). motion: the movement during one flash of 12 us. motion_60_wide: at 60 m/s during a flash of 12 us x (D / 0.5)^2 (the 'centre-wide' option of table rendered_summary).

| distance_m | radius_px | diameter_px | one_px_mm | motion_60_px | motion_35_px | motion_60_wide_px |
| --- | --- | --- | --- | --- | --- | --- |
| 0.5 | 56.9 | 113.8 | 0.375 | 1.92 | 1.12 | 1.92 |
| 0.6 | 47.4 | 94.8 | 0.450 | 1.60 | 0.93 | 2.27 |
| 0.7 | 40.6 | 81.3 | 0.525 | 1.37 | 0.80 | 2.74 |

## Field of view of one camera (nominal lens)

File: `lens_view.csv`.

atan(half the image size / f), f = 1333.3 px. The window of the enclosure must not cut these angles; with toed cameras, add the toe angle on the inner side.

| direction | half_angle_deg | full_angle_deg |
| --- | --- | --- |
| horizontal | 25.6 | 51.3 |
| vertical | 16.7 | 33.4 |
| diagonal | 29.5 | 59.0 |

## Correction of the sphere image (vision-design 8.3 step 1): what remains

File: `sphere_correction.csv`.

A ball at the depth D, offset_px from the image centre along x (camera without distortion). ellipse_minus_centre: the difference that the step corrects (9.6). residual: the corrected centre minus the image of the sphere centre, with r = sqrt(a b) (the radius of a circle fit) and with r = the semi-major axis a (the radial extent of the ellipse).

| distance_m | offset_px | ellipse_minus_centre_px | residual_circle_r_px | residual_major_axis_px |
| --- | --- | --- | --- | --- |
| 0.5 | 0 | -0.000 | -0.000 | -0.0000 |
| 0.5 | 160 | 0.292 | 0.002 | -0.0000 |
| 0.5 | 320 | 0.584 | 0.016 | 0.0000 |
| 0.5 | 480 | 0.876 | 0.052 | 0.0000 |
| 0.5 | 640 | 1.167 | 0.115 | 0.0000 |
| 0.7 | 0 | -0.000 | -0.000 | -0.0000 |
| 0.7 | 160 | 0.149 | 0.001 | 0.0000 |
| 0.7 | 320 | 0.298 | 0.008 | -0.0000 |
| 0.7 | 480 | 0.446 | 0.026 | 0.0000 |
| 0.7 | 640 | 0.595 | 0.059 | 0.0000 |

## Focus: one setting at 0.583 m (the same blur at 0.5 m and 0.7 m)

File: `focus.csv`.

blur: the geometric blur diameter (thin lens, f = 4 mm). 0.45 m and 0.8 m: a ball nearer than the range (HLA toward the unit) and the far row of the fixture at 0.7 m. airy: the diameter of the first dark ring at 850 nm. dof: the near and far limits for a blur of 1 px (3 um) and 2 px. F2.0 is the value of the seller (not measured).

| f_number | blur_0_45_px | blur_0_5_px | blur_0_7_px | blur_0_8_px | airy_px | psf_sigma_0_5_px | psf_sigma_0_7_px | dof_1px_near_m | dof_1px_far_m | dof_2px_near_m | dof_2px_far_m |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1.4 | 1.95 | 1.10 | 1.10 | 1.78 | 0.97 | 0.32 | 0.32 | 0.506 | 0.688 | 0.447 | 0.838 |
| 2 | 1.36 | 0.77 | 0.77 | 1.25 | 1.38 | 0.31 | 0.31 | 0.479 | 0.745 | 0.407 | 1.032 |
| 2.8 | 0.97 | 0.55 | 0.55 | 0.89 | 1.94 | 0.36 | 0.36 | 0.447 | 0.838 | 0.363 | 1.489 |
| 4 | 0.68 | 0.38 | 0.38 | 0.62 | 2.77 | 0.49 | 0.49 | 0.407 | 1.032 | 0.312 | 4.453 |

## Spin and club speed: first-order estimates

File: `spin_club.csv`.

orientation_needed: the orientation error of one image (1 sigma) that gives a spin rate error of 10 % for 95 of 100 shots (2 sigma) with 3 images (vision-design 8.7.1). from_marks: ASSUMPTION of the study: 4 marks, 0.25 px each, an angle of sigma / r. club: 1 sigma of the club speed from 2 club images, 3 px each (vision-design 8.6), at 43 m/s; ball_depth adds 20 mm of depth (assumption A8). club_point_px_for_3pct: the error of the club point (stereo) that gives 3 % for 95 of 100 shots (1.5 % for 1 sigma).

| distance_m | period_us | orientation_needed_3000_deg | orientation_needed_8000_deg | orientation_from_marks_deg | club_stereo_pct | club_ball_depth_pct | club_point_px_for_3pct |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 0.5 | 1500 | 1.91 | 5.09 | 0.13 | 2.47 | 4.70 | 1.82 |
| 0.5 | 2000 | 2.55 | 6.79 | 0.13 | 1.85 | 4.41 | 2.43 |
| 0.5 | 2500 | 3.18 | 8.49 | 0.13 | 1.48 | 4.27 | 3.04 |
| 0.7 | 1500 | 1.91 | 5.09 | 0.18 | 3.45 | 4.48 | 1.30 |
| 0.7 | 2000 | 2.55 | 6.79 | 0.18 | 2.59 | 3.86 | 1.74 |
| 0.7 | 2500 | 3.18 | 8.49 | 0.18 | 2.07 | 3.53 | 2.17 |

## Flash pattern candidates for b250-toed: requirements and selection

File: `pattern_candidates.csv`.

plan `B+A@P`. in_safety_2_4: 7 or 8 flashes, 1500 us or more apart (docs/safety.md 2.4). meets_5_1: 2 flashes before the impact and 4 or more after it (vision-design 5.1). worst_ratio: the largest value of table pattern_worst (all distances). sigma_c_max: the largest centre error of the grid at which all targets pass at all distances (1000 trials). spin limit: 30 / dt. separate_above: two moving images do not touch above this speed (2 R / dt). sequence: the first flash start to the last flash end. lead: the first flash before the impact (before x dt; lead_min if the first image after the impact comes a full interval after it). exposure: flash_delay_us (200 us) + sequence. exposure_ratio_default: exposure / the exposure of the firmware default (3 flashes, 1500 us: 3212 us); the light that is not from the strobe increases in the same ratio. blank_end: the end of the blank window of the firmware after the first flash (sequence + 1500 us, issue #162). sound: the impact sound at the unit after the first flash (lead + 0.5 m to 0.7 m at 343 m/s). last_flash_light: the current of the last flash / the first flash with flashes of 12 us (docs/safety.md 2.4, typical and worst case). choice: the rule of `select_pattern`.

| plan | flashes | before | after | period_us | in_safety_2_4 | meets_5_1 | worst_ratio | passes | passes_margin | sigma_c_max_px | spin_limit_rpm | separate_above_mps | sequence_us | lead_us | lead_min_us | exposure_us | exposure_ratio_default | blank_end_us | sound_min_us | sound_max_us | sound_in_blank | last_flash_light | last_flash_light_worst | choice |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1+6@1500 | 7 | 1 | 6 | 1500 | yes | no | 0.81 | yes | yes | 0.35 | 20000 | 28.4 | 9012 | 1500 | 0 | 9212 | 2.87 | 10512 | 1458 | 3541 | yes | 0.95 | 0.94 |  |
| 1+6@1750 | 7 | 1 | 6 | 1750 | yes | no | 0.77 | yes | yes | 0.30 | 17143 | 24.4 | 10512 | 1750 | 0 | 10712 | 3.33 | 12012 | 1458 | 3791 | yes | 0.95 | 0.94 |  |
| 1+6@2000 | 7 | 1 | 6 | 2000 | yes | no | 0.92 | yes | no | 0.25 | 15000 | 21.3 | 12012 | 2000 | 0 | 12212 | 3.80 | 13512 | 1458 | 4041 | yes | 0.95 | 0.94 |  |
| 2+5@1500 | 7 | 2 | 5 | 1500 | yes | yes | 1.10 | no | no | 0.20 | 20000 | 28.4 | 9012 | 3000 | 1500 | 9212 | 2.87 | 10512 | 2958 | 5041 | yes | 0.95 | 0.94 |  |
| 2+5@1750 | 7 | 2 | 5 | 1750 | yes | yes | 0.93 | yes | no | 0.25 | 17143 | 24.4 | 10512 | 3500 | 1750 | 10712 | 3.33 | 12012 | 3208 | 5541 | yes | 0.95 | 0.94 |  |
| 2+5@2000 | 7 | 2 | 5 | 2000 | yes | yes | 0.89 | yes | yes | 0.25 | 15000 | 21.3 | 12012 | 4000 | 2000 | 12212 | 3.80 | 13512 | 3458 | 6041 | yes | 0.95 | 0.94 | alternative |
| 1+7@1500 | 8 | 1 | 7 | 1500 | yes | no | 0.66 | yes | yes | 0.45 | 20000 | 28.4 | 10512 | 1500 | 0 | 10712 | 3.33 | 12012 | 1458 | 3541 | yes | 0.94 | 0.93 |  |
| 1+7@1750 | 8 | 1 | 7 | 1750 | yes | no | 0.74 | yes | yes | 0.35 | 17143 | 24.4 | 12262 | 1750 | 0 | 12462 | 3.88 | 13762 | 1458 | 3791 | yes | 0.94 | 0.93 |  |
| 1+7@2000 | 8 | 1 | 7 | 2000 | yes | no | 0.91 | yes | no | 0.25 | 15000 | 21.3 | 14012 | 2000 | 0 | 14212 | 4.42 | 15512 | 1458 | 4041 | yes | 0.94 | 0.93 |  |
| 2+6@1500 | 8 | 2 | 6 | 1500 | yes | yes | 0.81 | yes | yes | 0.30 | 20000 | 28.4 | 10512 | 3000 | 1500 | 10712 | 3.33 | 12012 | 2958 | 5041 | yes | 0.94 | 0.93 |  |
| 2+6@1750 | 8 | 2 | 6 | 1750 | yes | yes | 0.76 | yes | yes | 0.35 | 17143 | 24.4 | 12262 | 3500 | 1750 | 12462 | 3.88 | 13762 | 3208 | 5541 | yes | 0.94 | 0.93 | selected |
| 2+6@2000 | 8 | 2 | 6 | 2000 | yes | yes | 0.91 | yes | no | 0.25 | 15000 | 21.3 | 14012 | 4000 | 2000 | 14212 | 4.42 | 15512 | 3458 | 6041 | yes | 0.94 | 0.93 |  |

## Flash pattern candidates: worst 95th percentile at each distance (b250-toed, sigma_c = 0.25 px)

File: `pattern_worst.csv`.

Worst of the two shot classes, with and without a covered first image. worst_ratio: the largest part of a target that the worst 95th percentile uses (speed / 1 %, VLA / 0.5 degree, HLA / 0.5 degree). margin_pct: 100 x (1 - worst_ratio). passes_margin: worst_ratio less than 0.9. images_in_view: the images after the impact in the common view for the worst shot of the class (driver 60 m/s, and the short iron 35 m/s): the corners of the launch angles, the last image after x dt after the impact. all_in_view_up_to: the largest ball speed (driver launch angles) at which all the images after the impact stay in the common view.

| plan | distance_m | speed_p95_pct | vla_p95_deg | hla_p95_deg | worst_ratio | margin_pct | passes | passes_margin | min_mean_used | images_in_view_fastest | images_in_view_35 | all_in_view_up_to_mps |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1+6@1500 | 0.5 | 0.13 | 0.20 | 0.30 | 0.60 | 40 | yes | yes | 3.18 | 3 | 6 | 39.6 |
| 1+6@1500 | 0.55 | 0.12 | 0.20 | 0.30 | 0.60 | 40 | yes | yes | 3.52 | 4 | 6 | 44.0 |
| 1+6@1500 | 0.6 | 0.12 | 0.21 | 0.33 | 0.66 | 34 | yes | yes | 3.79 | 4 | 6 | 46.7 |
| 1+6@1500 | 0.65 | 0.12 | 0.20 | 0.36 | 0.73 | 27 | yes | yes | 4.08 | 4 | 6 | 49.5 |
| 1+6@1500 | 0.7 | 0.13 | 0.21 | 0.40 | 0.81 | 19 | yes | yes | 4.35 | 5 | 6 | 52.1 |
| 1+6@1750 | 0.5 | 0.17 | 0.21 | 0.38 | 0.77 | 23 | yes | yes | 2.58 | 3 | 5 | 33.9 |
| 1+6@1750 | 0.55 | 0.14 | 0.21 | 0.35 | 0.70 | 30 | yes | yes | 2.87 | 3 | 6 | 37.7 |
| 1+6@1750 | 0.6 | 0.14 | 0.21 | 0.33 | 0.66 | 34 | yes | yes | 3.12 | 4 | 6 | 40.0 |
| 1+6@1750 | 0.65 | 0.14 | 0.20 | 0.35 | 0.69 | 31 | yes | yes | 3.36 | 4 | 6 | 42.4 |
| 1+6@1750 | 0.7 | 0.14 | 0.20 | 0.35 | 0.71 | 29 | yes | yes | 3.58 | 4 | 6 | 44.7 |
| 1+6@2000 | 0.5 | 0.19 | 0.21 | 0.41 | 0.81 | 19 | yes | yes | 2.13 | 2 | 5 | 29.7 |
| 1+6@2000 | 0.55 | 0.20 | 0.21 | 0.44 | 0.88 | 12 | yes | yes | 2.38 | 3 | 5 | 33.0 |
| 1+6@2000 | 0.6 | 0.19 | 0.21 | 0.46 | 0.92 | 8 | yes | no | 2.59 | 3 | 6 | 35.0 |
| 1+6@2000 | 0.65 | 0.18 | 0.21 | 0.43 | 0.86 | 14 | yes | yes | 2.80 | 3 | 6 | 37.1 |
| 1+6@2000 | 0.7 | 0.15 | 0.21 | 0.37 | 0.75 | 25 | yes | yes | 3.01 | 3 | 6 | 39.1 |
| 2+5@1500 | 0.5 | 0.12 | 0.21 | 0.33 | 0.67 | 33 | yes | yes | 3.18 | 3 | 5 | 47.5 |
| 2+5@1500 | 0.55 | 0.14 | 0.21 | 0.37 | 0.75 | 25 | yes | yes | 3.52 | 4 | 5 | 52.8 |
| 2+5@1500 | 0.6 | 0.15 | 0.21 | 0.43 | 0.86 | 14 | yes | yes | 3.79 | 4 | 5 | 56.0 |
| 2+5@1500 | 0.65 | 0.16 | 0.21 | 0.49 | 0.99 | 1 | yes | no | 4.00 | 4 | 5 | 59.3 |
| 2+5@1500 | 0.7 | 0.18 | 0.22 | 0.55 | 1.10 | -10 | no | no | 4.00 | 5 | 5 | 62.6 |
| 2+5@1750 | 0.5 | 0.17 | 0.21 | 0.38 | 0.77 | 23 | yes | yes | 2.59 | 3 | 5 | 40.7 |
| 2+5@1750 | 0.55 | 0.15 | 0.21 | 0.35 | 0.70 | 30 | yes | yes | 2.86 | 3 | 5 | 45.2 |
| 2+5@1750 | 0.6 | 0.13 | 0.20 | 0.38 | 0.75 | 25 | yes | yes | 3.11 | 4 | 5 | 48.0 |
| 2+5@1750 | 0.65 | 0.14 | 0.21 | 0.42 | 0.85 | 15 | yes | yes | 3.35 | 4 | 5 | 50.9 |
| 2+5@1750 | 0.7 | 0.15 | 0.21 | 0.46 | 0.93 | 7 | yes | no | 3.57 | 4 | 5 | 53.6 |
| 2+5@2000 | 0.5 | 0.19 | 0.21 | 0.41 | 0.81 | 19 | yes | yes | 2.14 | 2 | 5 | 35.7 |
| 2+5@2000 | 0.55 | 0.19 | 0.21 | 0.43 | 0.86 | 14 | yes | yes | 2.39 | 3 | 5 | 39.6 |
| 2+5@2000 | 0.6 | 0.19 | 0.21 | 0.44 | 0.89 | 11 | yes | yes | 2.59 | 3 | 5 | 42.0 |
| 2+5@2000 | 0.65 | 0.17 | 0.21 | 0.43 | 0.85 | 15 | yes | yes | 2.81 | 3 | 5 | 44.5 |
| 2+5@2000 | 0.7 | 0.15 | 0.21 | 0.42 | 0.85 | 15 | yes | yes | 3.01 | 3 | 5 | 46.9 |
| 1+7@1500 | 0.5 | 0.12 | 0.21 | 0.30 | 0.60 | 40 | yes | yes | 3.18 | 3 | 6 | 33.9 |
| 1+7@1500 | 0.55 | 0.12 | 0.20 | 0.30 | 0.61 | 39 | yes | yes | 3.52 | 4 | 7 | 37.7 |
| 1+7@1500 | 0.6 | 0.12 | 0.21 | 0.31 | 0.61 | 39 | yes | yes | 3.80 | 4 | 7 | 40.0 |
| 1+7@1500 | 0.65 | 0.11 | 0.20 | 0.30 | 0.60 | 40 | yes | yes | 4.08 | 4 | 7 | 42.4 |
| 1+7@1500 | 0.7 | 0.11 | 0.20 | 0.33 | 0.66 | 34 | yes | yes | 4.34 | 5 | 7 | 44.7 |
| 1+7@1750 | 0.5 | 0.17 | 0.21 | 0.37 | 0.74 | 26 | yes | yes | 2.59 | 3 | 5 | 29.1 |
| 1+7@1750 | 0.55 | 0.15 | 0.21 | 0.35 | 0.70 | 30 | yes | yes | 2.87 | 3 | 6 | 32.3 |
| 1+7@1750 | 0.6 | 0.14 | 0.21 | 0.33 | 0.67 | 33 | yes | yes | 3.11 | 4 | 7 | 34.3 |
| 1+7@1750 | 0.65 | 0.14 | 0.20 | 0.35 | 0.70 | 30 | yes | yes | 3.35 | 4 | 7 | 36.3 |
| 1+7@1750 | 0.7 | 0.14 | 0.20 | 0.36 | 0.72 | 28 | yes | yes | 3.58 | 4 | 7 | 38.3 |
| 1+7@2000 | 0.5 | 0.19 | 0.21 | 0.41 | 0.81 | 19 | yes | yes | 2.13 | 2 | 5 | 25.5 |
| 1+7@2000 | 0.55 | 0.19 | 0.21 | 0.43 | 0.86 | 14 | yes | yes | 2.39 | 3 | 5 | 28.3 |
| 1+7@2000 | 0.6 | 0.19 | 0.21 | 0.46 | 0.91 | 9 | yes | no | 2.59 | 3 | 6 | 30.0 |
| 1+7@2000 | 0.65 | 0.17 | 0.21 | 0.42 | 0.84 | 16 | yes | yes | 2.81 | 3 | 6 | 31.8 |
| 1+7@2000 | 0.7 | 0.15 | 0.20 | 0.37 | 0.75 | 25 | yes | yes | 3.01 | 3 | 6 | 33.5 |
| 2+6@1500 | 0.5 | 0.12 | 0.20 | 0.29 | 0.59 | 41 | yes | yes | 3.17 | 3 | 6 | 39.6 |
| 2+6@1500 | 0.55 | 0.12 | 0.20 | 0.30 | 0.60 | 40 | yes | yes | 3.51 | 4 | 6 | 44.0 |
| 2+6@1500 | 0.6 | 0.12 | 0.20 | 0.32 | 0.65 | 35 | yes | yes | 3.80 | 4 | 6 | 46.7 |
| 2+6@1500 | 0.65 | 0.12 | 0.20 | 0.37 | 0.73 | 27 | yes | yes | 4.07 | 4 | 6 | 49.5 |
| 2+6@1500 | 0.7 | 0.13 | 0.21 | 0.40 | 0.81 | 19 | yes | yes | 4.35 | 5 | 6 | 52.1 |
| 2+6@1750 | 0.5 | 0.17 | 0.21 | 0.38 | 0.76 | 24 | yes | yes | 2.59 | 3 | 5 | 33.9 |
| 2+6@1750 | 0.55 | 0.14 | 0.21 | 0.35 | 0.70 | 30 | yes | yes | 2.87 | 3 | 6 | 37.7 |
| 2+6@1750 | 0.6 | 0.14 | 0.21 | 0.34 | 0.67 | 33 | yes | yes | 3.12 | 4 | 6 | 40.0 |
| 2+6@1750 | 0.65 | 0.14 | 0.20 | 0.35 | 0.70 | 30 | yes | yes | 3.34 | 4 | 6 | 42.4 |
| 2+6@1750 | 0.7 | 0.14 | 0.21 | 0.36 | 0.72 | 28 | yes | yes | 3.58 | 4 | 6 | 44.7 |
| 2+6@2000 | 0.5 | 0.19 | 0.21 | 0.40 | 0.80 | 20 | yes | yes | 2.13 | 2 | 5 | 29.7 |
| 2+6@2000 | 0.55 | 0.19 | 0.21 | 0.43 | 0.86 | 14 | yes | yes | 2.39 | 3 | 5 | 33.0 |
| 2+6@2000 | 0.6 | 0.19 | 0.21 | 0.45 | 0.91 | 9 | yes | no | 2.59 | 3 | 6 | 35.0 |
| 2+6@2000 | 0.65 | 0.17 | 0.21 | 0.42 | 0.84 | 16 | yes | yes | 2.81 | 3 | 6 | 37.1 |
| 2+6@2000 | 0.7 | 0.15 | 0.21 | 0.38 | 0.76 | 24 | yes | yes | 3.01 | 3 | 6 | 39.1 |

## Flash pattern candidates: Monte Carlo at b250-toed (sigma_c = 0.25 px)

File: `pattern_accuracy.csv`.

10000 trials each, with the calibration terms (aim and level 0.1 degree). mean_used: the mean number of images in the fit.

240 rows (CSV file only).

## The turn of the cameras for the baseline of 0.25 m: common view and accuracy

File: `pattern_toe.csv`.

converge: the distance from the centre of the baseline at which the two optical axes cross (the toe of each camera is atan(b / 2 / converge)). Common view along the target line as table views (the tee 0.08 m from its left edge). The worst 95th percentile of the selected and the alternative pattern, sigma_c = 0.25 px, 10000 trials.

| converge_m | toe_deg | distance_m | common_x_min_m | common_x_max_m | common_width_m | plan | speed_p95_pct | vla_p95_deg | hla_p95_deg | worst_ratio | passes_margin |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.45 | 15.5 | 0.5 | -0.08 | 0.305 | 0.385 | 2+6@1750 | 0.22 | 0.22 | 0.47 | 0.95 | no |
| 0.45 | 15.5 | 0.5 | -0.08 | 0.305 | 0.385 | 2+5@2000 | 0.20 | 0.22 | 0.43 | 0.86 | yes |
| 0.45 | 15.5 | 0.6 | -0.08 | 0.342 | 0.422 | 2+6@1750 | 0.24 | 0.23 | 0.58 | 1.15 | no |
| 0.45 | 15.5 | 0.6 | -0.08 | 0.342 | 0.422 | 2+5@2000 | 0.24 | 0.23 | 0.56 | 1.13 | no |
| 0.45 | 15.5 | 0.7 | -0.08 | 0.378 | 0.458 | 2+6@1750 | 0.23 | 0.22 | 0.64 | 1.29 | no |
| 0.45 | 15.5 | 0.7 | -0.08 | 0.378 | 0.458 | 2+5@2000 | 0.26 | 0.22 | 0.70 | 1.39 | no |
| 0.50 | 14.0 | 0.5 | -0.08 | 0.331 | 0.411 | 2+6@1750 | 0.20 | 0.22 | 0.45 | 0.89 | yes |
| 0.50 | 14.0 | 0.5 | -0.08 | 0.331 | 0.411 | 2+5@2000 | 0.20 | 0.22 | 0.43 | 0.86 | yes |
| 0.50 | 14.0 | 0.6 | -0.08 | 0.373 | 0.453 | 2+6@1750 | 0.20 | 0.22 | 0.49 | 0.98 | no |
| 0.50 | 14.0 | 0.6 | -0.08 | 0.373 | 0.453 | 2+5@2000 | 0.22 | 0.22 | 0.54 | 1.08 | no |
| 0.50 | 14.0 | 0.7 | -0.08 | 0.414 | 0.494 | 2+6@1750 | 0.16 | 0.21 | 0.42 | 0.85 | yes |
| 0.50 | 14.0 | 0.7 | -0.08 | 0.414 | 0.494 | 2+5@2000 | 0.23 | 0.22 | 0.60 | 1.20 | no |
| 0.60 | 11.8 | 0.5 | -0.08 | 0.37 | 0.45 | 2+6@1750 | 0.17 | 0.21 | 0.38 | 0.76 | yes |
| 0.60 | 11.8 | 0.5 | -0.08 | 0.37 | 0.45 | 2+5@2000 | 0.19 | 0.21 | 0.41 | 0.81 | yes |
| 0.60 | 11.8 | 0.6 | -0.08 | 0.421 | 0.501 | 2+6@1750 | 0.14 | 0.21 | 0.34 | 0.67 | yes |
| 0.60 | 11.8 | 0.6 | -0.08 | 0.421 | 0.501 | 2+5@2000 | 0.19 | 0.21 | 0.44 | 0.89 | yes |
| 0.60 | 11.8 | 0.7 | -0.08 | 0.47 | 0.55 | 2+6@1750 | 0.14 | 0.21 | 0.36 | 0.72 | yes |
| 0.60 | 11.8 | 0.7 | -0.08 | 0.47 | 0.55 | 2+5@2000 | 0.15 | 0.21 | 0.42 | 0.85 | yes |
| 0.70 | 10.1 | 0.5 | -0.08 | 0.328 | 0.408 | 2+6@1750 | 0.21 | 0.22 | 0.45 | 0.89 | yes |
| 0.70 | 10.1 | 0.5 | -0.08 | 0.328 | 0.408 | 2+5@2000 | 0.21 | 0.22 | 0.43 | 0.85 | yes |
| 0.70 | 10.1 | 0.6 | -0.08 | 0.456 | 0.536 | 2+6@1750 | 0.12 | 0.21 | 0.31 | 0.61 | yes |
| 0.70 | 10.1 | 0.6 | -0.08 | 0.456 | 0.536 | 2+5@2000 | 0.15 | 0.21 | 0.35 | 0.69 | yes |
| 0.70 | 10.1 | 0.7 | -0.08 | 0.511 | 0.591 | 2+6@1750 | 0.11 | 0.20 | 0.35 | 0.70 | yes |
| 0.70 | 10.1 | 0.7 | -0.08 | 0.511 | 0.591 | 2+5@2000 | 0.14 | 0.21 | 0.42 | 0.84 | yes |
| 0.80 | 8.9 | 0.5 | -0.08 | 0.296 | 0.376 | 2+6@1750 | 0.22 | 0.22 | 0.47 | 0.94 | no |
| 0.80 | 8.9 | 0.5 | -0.08 | 0.296 | 0.376 | 2+5@2000 | 0.21 | 0.22 | 0.43 | 0.86 | yes |
| 0.80 | 8.9 | 0.6 | -0.08 | 0.434 | 0.514 | 2+6@1750 | 0.13 | 0.21 | 0.32 | 0.65 | yes |
| 0.80 | 8.9 | 0.6 | -0.08 | 0.434 | 0.514 | 2+5@2000 | 0.17 | 0.21 | 0.40 | 0.81 | yes |
| 0.80 | 8.9 | 0.7 | -0.08 | 0.542 | 0.622 | 2+6@1750 | 0.11 | 0.20 | 0.35 | 0.70 | yes |
| 0.80 | 8.9 | 0.7 | -0.08 | 0.542 | 0.622 | 2+5@2000 | 0.14 | 0.21 | 0.42 | 0.83 | yes |
| 1.00 | 7.1 | 0.5 | -0.08 | 0.252 | 0.332 | 2+6@1750 | 0.23 | 0.22 | 0.47 | 0.93 | no |
| 1.00 | 7.1 | 0.5 | -0.08 | 0.252 | 0.332 | 2+5@2000 | 0.21 | 0.22 | 0.43 | 0.87 | yes |
| 1.00 | 7.1 | 0.6 | -0.0805 | 0.3845 | 0.465 | 2+6@1750 | 0.18 | 0.22 | 0.44 | 0.88 | yes |
| 1.00 | 7.1 | 0.6 | -0.0805 | 0.3845 | 0.465 | 2+5@2000 | 0.22 | 0.22 | 0.52 | 1.04 | no |
| 1.00 | 7.1 | 0.7 | -0.08 | 0.508 | 0.588 | 2+6@1750 | 0.12 | 0.20 | 0.35 | 0.70 | yes |
| 1.00 | 7.1 | 0.7 | -0.08 | 0.508 | 0.588 | 2+5@2000 | 0.14 | 0.21 | 0.42 | 0.84 | yes |

## Rendered frames of each candidate (b250-toed): worst values of the two cameras and the two shot classes

File: `pattern_light_summary.csv`.

One shot of each class (driver 60 m/s, VLA 12 degrees; short iron 35 m/s, VLA 20 degrees; HLA 0), the first image after the impact 0.75 dt after it, the ball, the tee and the mat of the renderer of flopshot.synth (mat albedo 0.12, tee 0.80, ball 0.90), no noise, the strobe between the cameras with the energy of table rendered_summary (a moving ball image at 0.5 m: 220 DN). Objects that do not move get the light of each flash (vision-design 5, fact 1); the ball at rest gets the flashes before the impact. threshold: the first detector (vision-design 7.3 step 2: the median of each 8th pixel + 40 DN, not below 30). saturated_fraction: the part of the pixels inside the circle at 255. tee: its box without the ball. mat_at_tee: the mat beside the foot of the tee; tee_joins_mat: mat_at_tee more than the threshold (the region of the ball at rest then joins the tee and the mat). mat_near_path: the largest median in a ring of 1.3 to 1.6 radii around the moving images. mat_over_threshold_pct: the part of the frame (without balls and tee) above the threshold. moving_*: the moving images fully in the view; contrast: the mean inside 0.8 radii minus the median of the ring. last_contrast_droop: the contrast of the last moving image x the worst-case light of the last flash (docs/safety.md 2.4); an estimate: the renderer gives each flash the same energy.

| plan | distance_m | threshold_dn | rest_saturated_fraction | tee_saturated_fraction | mat_at_tee_dn | tee_joins_mat | mat_near_path_dn | mat_over_threshold_pct | moving_max_saturated_fraction | moving_min_contrast_dn | last_contrast_droop_dn |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1+6@1500 | 0.5 | 40 | 0.00 | 0.66 | 48 | yes | 10 | 20.1 | 0.00 | 156 | 147 |
| 1+6@1750 | 0.5 | 40 | 0.00 | 0.66 | 48 | yes | 9 | 20.2 | 0.00 | 157 | 148 |
| 1+6@2000 | 0.5 | 40 | 0.00 | 0.66 | 48 | yes | 8 | 20.2 | 0.00 | 157 | 148 |
| 2+5@1500 | 0.5 | 40 | 0.65 | 0.66 | 48 | yes | 10 | 19.9 | 0.05 | 156 | 147 |
| 2+5@1750 | 0.5 | 40 | 0.60 | 0.66 | 48 | yes | 9 | 19.9 | 0.00 | 165 | 155 |
| 2+5@2000 | 0.5 | 40 | 0.60 | 0.66 | 48 | yes | 8 | 19.9 | 0.00 | 157 | 148 |
| 1+7@1500 | 0.5 | 40 | 0.00 | 0.70 | 55 | yes | 12 | 22.0 | 0.00 | 156 | 145 |
| 1+7@1750 | 0.5 | 40 | 0.00 | 0.70 | 55 | yes | 10 | 22.0 | 0.00 | 157 | 146 |
| 1+7@2000 | 0.5 | 40 | 0.00 | 0.70 | 55 | yes | 9 | 21.8 | 0.00 | 157 | 146 |
| 2+6@1500 | 0.5 | 40 | 0.66 | 0.70 | 55 | yes | 12 | 21.7 | 0.05 | 156 | 145 |
| 2+6@1750 | 0.5 | 40 | 0.61 | 0.70 | 55 | yes | 10 | 21.8 | 0.00 | 157 | 146 |
| 2+6@2000 | 0.5 | 40 | 0.61 | 0.70 | 55 | yes | 9 | 21.8 | 0.00 | 157 | 146 |
| 1+6@1500 | 0.6 | 40 | 0.00 | 0.62 | 29 | no | 6 | 19.7 | 0.00 | 105 | 99 |
| 1+6@1750 | 0.6 | 40 | 0.00 | 0.62 | 29 | no | 5 | 19.7 | 0.00 | 109 | 102 |
| 1+6@2000 | 0.6 | 40 | 0.00 | 0.62 | 29 | no | 5 | 19.7 | 0.00 | 103 | 97 |
| 2+5@1500 | 0.6 | 40 | 0.21 | 0.62 | 29 | no | 6 | 19.6 | 0.00 | 105 | 99 |
| 2+5@1750 | 0.6 | 40 | 0.21 | 0.62 | 29 | no | 5 | 19.6 | 0.00 | 109 | 102 |
| 2+5@2000 | 0.6 | 40 | 0.21 | 0.62 | 29 | no | 5 | 19.6 | 0.00 | 103 | 97 |
| 1+7@1500 | 0.6 | 40 | 0.00 | 0.63 | 33 | no | 7 | 21.5 | 0.00 | 105 | 98 |
| 1+7@1750 | 0.6 | 40 | 0.00 | 0.63 | 33 | no | 6 | 21.5 | 0.00 | 109 | 101 |
| 1+7@2000 | 0.6 | 40 | 0.00 | 0.63 | 33 | no | 5 | 21.4 | 0.00 | 103 | 95 |
| 2+6@1500 | 0.6 | 40 | 0.22 | 0.63 | 33 | no | 7 | 21.3 | 0.00 | 105 | 98 |
| 2+6@1750 | 0.6 | 40 | 0.22 | 0.63 | 33 | no | 6 | 21.3 | 0.00 | 109 | 101 |
| 2+6@2000 | 0.6 | 40 | 0.22 | 0.63 | 33 | no | 5 | 21.3 | 0.00 | 103 | 96 |
| 1+6@1500 | 0.7 | 40 | 0.00 | 0.54 | 19 | no | 4 | 19.4 | 0.00 | 76 | 71 |
| 1+6@1750 | 0.7 | 40 | 0.00 | 0.54 | 19 | no | 3 | 19.4 | 0.00 | 77 | 73 |
| 1+6@2000 | 0.7 | 40 | 0.00 | 0.54 | 19 | no | 3 | 19.4 | 0.00 | 71 | 67 |
| 2+5@1500 | 0.7 | 40 | 0.00 | 0.54 | 19 | no | 4 | 19.3 | 0.00 | 82 | 77 |
| 2+5@1750 | 0.7 | 40 | 0.00 | 0.54 | 19 | no | 3 | 19.3 | 0.00 | 77 | 73 |
| 2+5@2000 | 0.7 | 40 | 0.00 | 0.54 | 19 | no | 3 | 19.3 | 0.00 | 71 | 67 |
| 1+7@1500 | 0.7 | 40 | 0.00 | 0.61 | 21 | no | 4 | 21.1 | 0.00 | 76 | 70 |
| 1+7@1750 | 0.7 | 40 | 0.00 | 0.61 | 21 | no | 4 | 21.1 | 0.00 | 77 | 72 |
| 1+7@2000 | 0.7 | 40 | 0.00 | 0.61 | 21 | no | 3 | 21.1 | 0.00 | 71 | 66 |
| 2+6@1500 | 0.7 | 40 | 0.00 | 0.61 | 21 | no | 4 | 21.0 | 0.00 | 76 | 70 |
| 2+6@1750 | 0.7 | 40 | 0.00 | 0.61 | 21 | no | 4 | 21.0 | 0.00 | 77 | 72 |
| 2+6@2000 | 0.7 | 40 | 0.00 | 0.61 | 21 | no | 3 | 21.0 | 0.00 | 71 | 66 |

## Rendered frames of each candidate (b250-toed): brightness (grey levels)

File: `pattern_light.csv`.

144 rows (CSV file only).

## Mount bar: length for the baseline of 0.25 m and the largest baseline that prints in one piece on the diagonal of the bed

File: `mount_bar.csv`.

Bed 256 x 256 mm (Bambu Lab P1S), the bar on the diagonal, 5 mm clear at each edge of the bed: bed_limit = sqrt(2) x (256 - 2 x 5) - bar width. bar_length = b + w cos(toe) + 2 x 10 mm x sin(toe) + 2 x 5 mm (each board centred on its optical centre and turned by the toe; the rear of the board 10 mm behind the optical centre; an end wall of 5 mm). The axes cross at 0.6 m. The board width, the bar width, the depth and the end wall are first values: the camera board and the bar are not designed.

| board_width_mm | bar_width_mm | toe_deg | bar_length_mm | bed_limit_mm | spare_mm | fits | largest_baseline_m |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 30 | 30 | 11.8 | 293.4 | 317.9 | 24.4 | yes | 0.274 |
| 30 | 40 | 11.8 | 293.4 | 307.9 | 14.4 | yes | 0.264 |
| 38 | 30 | 11.8 | 301.3 | 317.9 | 16.6 | yes | 0.266 |
| 38 | 40 | 11.8 | 301.3 | 307.9 | 6.6 | yes | 0.257 |
| 45 | 30 | 11.8 | 308.1 | 317.9 | 9.8 | yes | 0.260 |
| 45 | 40 | 11.8 | 308.1 | 307.9 | -0.2 | no | 0.250 |

## Rendered moving ball images of the selected and the alternative pattern (b250-toed): centre error of the reference estimator

File: `pattern_rendered_centres.csv`.

spread: the pooled standard deviation of the x and y errors about the mean of each camera and shot class (as the summary value of table rendered_summary). bias_x: the mean x error of each camera (both classes). bias_r: the mean radius error.

| plan | distance_m | images | spread_px | bias_x_a_px | bias_x_b_px | bias_r_px |
| --- | --- | --- | --- | --- | --- | --- |
| 2+6@1750 | 0.5 | 309 | 0.321 | 1.384 | -1.366 | -1.164 |
| 2+6@1750 | 0.6 | 328 | 0.211 | 0.964 | -0.993 | -0.919 |
| 2+6@1750 | 0.7 | 356 | 0.252 | 0.807 | -0.807 | -0.818 |
| 2+5@2000 | 0.5 | 258 | 0.256 | 1.327 | -1.292 | -1.141 |
| 2+5@2000 | 0.6 | 279 | 0.212 | 0.967 | -0.984 | -0.921 |
| 2+5@2000 | 0.7 | 302 | 0.214 | 0.807 | -0.761 | -0.806 |

## Rendered shots of the selected and the alternative pattern (b250-toed): shot values from the reference estimator (end to end)

File: `pattern_rendered_e2e.csv`.

As table rendered_e2e (strobe between the cameras, the same strobe energy, the flashes after the launch only, the lens blur, the noise), with the flashes after the impact of each pattern. 16 shots for each row. No calibration terms. mean_used: the images in the two cameras that the fit used.

| plan | distance_m | shot_class | shots | mean_used | speed_mean_pct | speed_p95_pct | vla_p95_deg | hla_mean_deg | hla_p95_deg |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2+6@1750 | 0.5 | driver | 16 | 3.6 | -0.466 | 0.544 | 0.011 | 0.151 | 0.200 |
| 2+6@1750 | 0.5 | short_iron | 16 | 6.0 | -0.413 | 0.441 | 0.029 | 0.121 | 0.179 |
| 2+6@1750 | 0.6 | driver | 16 | 4.0 | -0.436 | 0.515 | 0.012 | 0.100 | 0.197 |
| 2+6@1750 | 0.6 | short_iron | 16 | 6.0 | -0.341 | 0.358 | 0.013 | 0.026 | 0.065 |
| 2+6@1750 | 0.7 | driver | 16 | 4.7 | -0.447 | 0.506 | 0.005 | 0.070 | 0.091 |
| 2+6@1750 | 0.7 | short_iron | 16 | 6.0 | -0.327 | 0.346 | 0.007 | -0.023 | 0.052 |
| 2+5@2000 | 0.5 | driver | 16 | 3.1 | -0.446 | 0.545 | 0.018 | 0.139 | 0.272 |
| 2+5@2000 | 0.5 | short_iron | 16 | 5.0 | -0.385 | 0.411 | 0.017 | 0.069 | 0.132 |
| 2+5@2000 | 0.6 | driver | 16 | 3.5 | -0.422 | 0.507 | 0.011 | 0.073 | 0.119 |
| 2+5@2000 | 0.6 | short_iron | 16 | 5.0 | -0.339 | 0.353 | 0.009 | 0.010 | 0.066 |
| 2+5@2000 | 0.7 | driver | 16 | 4.0 | -0.424 | 0.491 | 0.007 | 0.055 | 0.131 |
| 2+5@2000 | 0.7 | short_iron | 16 | 5.0 | -0.325 | 0.356 | 0.007 | -0.034 | 0.096 |

## Ball at rest with the tee and the mat (b250-toed): reference estimator

File: `rest_centre.csv`.

4 frames (noise seeds) for each row: one driver shot (60 m/s, VLA 12 degrees), the first image after the impact 0.75 dt after it, the ball, the tee and the mat, the lens blur and the noise, the strobe of table rendered_summary. found: the part of the frames in which the estimator gave a circle. saturated_fraction: the part of the pixels of the ball at rest at 255. region_ratio: the area of the region above the threshold that contains the ball / the area of the ball image (more than 1: the region joins the tee and the mat). dx, dy, dr: the mean error of the circle (estimator minus the true ellipse) of the frames with a circle. tee_sector_excluded: no radial lines in 120 degrees around the down direction (as the seat of a fixture ball).

| plan | distance_m | camera | tee_sector_excluded | frames | found | saturated_fraction | region_ratio | dx_px | dy_px | dr_px |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2+6@1750 | 0.5 | a | no | 4 | 0.00 | 0.61 | 18.6 | - | - | - |
| 2+6@1750 | 0.5 | a | yes | 4 | 0.00 | 0.61 | 18.6 | - | - | - |
| 2+6@1750 | 0.5 | b | no | 4 | 0.00 | 0.61 | 23.1 | - | - | - |
| 2+6@1750 | 0.5 | b | yes | 4 | 0.00 | 0.61 | 23.1 | - | - | - |
| 1+7@1750 | 0.5 | a | no | 4 | 0.00 | 0.00 | 18.6 | - | - | - |
| 1+7@1750 | 0.5 | a | yes | 4 | 0.00 | 0.00 | 18.6 | - | - | - |
| 1+7@1750 | 0.5 | b | no | 4 | 0.00 | 0.00 | 23.1 | - | - | - |
| 1+7@1750 | 0.5 | b | yes | 4 | 0.00 | 0.00 | 23.1 | - | - | - |
| 2+6@1750 | 0.6 | a | no | 4 | 1.00 | 0.22 | 1.0 | 1.08 | -0.13 | -0.63 |
| 2+6@1750 | 0.6 | a | yes | 4 | 1.00 | 0.22 | 1.0 | 1.28 | -0.05 | -0.63 |
| 2+6@1750 | 0.6 | b | no | 4 | 1.00 | 0.21 | 1.0 | -0.36 | 0.76 | -0.17 |
| 2+6@1750 | 0.6 | b | yes | 4 | 1.00 | 0.21 | 1.0 | -0.33 | 0.74 | -0.15 |
| 1+7@1750 | 0.6 | a | no | 4 | 1.00 | 0.00 | 1.0 | 0.97 | 0.93 | 0.01 |
| 1+7@1750 | 0.6 | a | yes | 4 | 1.00 | 0.00 | 1.0 | 1.44 | -0.18 | -0.79 |
| 1+7@1750 | 0.6 | b | no | 4 | 1.00 | 0.00 | 1.0 | 0.64 | 2.57 | 1.29 |
| 1+7@1750 | 0.6 | b | yes | 4 | 1.00 | 0.00 | 1.0 | -0.37 | 0.70 | -0.20 |
| 2+6@1750 | 0.7 | a | no | 4 | 1.00 | 0.00 | 1.0 | 0.87 | 0.23 | -0.40 |
| 2+6@1750 | 0.7 | a | yes | 4 | 1.00 | 0.00 | 1.0 | 1.02 | 0.28 | -0.38 |
| 2+6@1750 | 0.7 | b | no | 4 | 1.00 | 0.00 | 1.0 | -0.35 | 0.63 | -0.24 |
| 2+6@1750 | 0.7 | b | yes | 4 | 1.00 | 0.00 | 1.0 | -0.39 | 0.39 | -0.37 |
| 1+7@1750 | 0.7 | a | no | 4 | 1.00 | 0.00 | 0.9 | -3.38 | 8.77 | 7.15 |
| 1+7@1750 | 0.7 | a | yes | 4 | 1.00 | 0.00 | 0.9 | 1.24 | 0.05 | -0.63 |
| 1+7@1750 | 0.7 | b | no | 4 | 1.00 | 0.00 | 0.9 | 2.01 | 5.32 | 3.80 |
| 1+7@1750 | 0.7 | b | yes | 4 | 1.00 | 0.00 | 0.9 | -0.43 | 0.39 | -0.37 |

## Ball at rest with the tee and the mat (b250-toed): error of the position

File: `rest_position.csv`.

The corrected centres of the two cameras, triangulated (vision-design 8.3), minus the true centre, in the fixture frame (X along the target line, Y toward the unit side is negative, Z up), the mean of the frames in which both cameras gave a circle. launch_us_err_60: the error of the launch time that this position gives for a ball of 60 m/s (the error along the path / the speed, vision-design 8.4 step 5).

| plan | distance_m | tee_sector_excluded | frames | found | err_x_mm | err_y_mm | err_z_mm | launch_us_err_60 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2+6@1750 | 0.5 | no | 4 | 0.00 | - | - | - | - |
| 2+6@1750 | 0.5 | yes | 4 | 0.00 | - | - | - | - |
| 1+7@1750 | 0.5 | no | 4 | 0.00 | - | - | - | - |
| 1+7@1750 | 0.5 | yes | 4 | 0.00 | - | - | - | - |
| 2+6@1750 | 0.6 | no | 4 | 1.00 | 0.54 | -1.46 | 0.03 | 9 |
| 2+6@1750 | 0.6 | yes | 4 | 1.00 | 0.64 | -1.62 | 0.03 | 11 |
| 1+7@1750 | 0.6 | no | 4 | 1.00 | 0.40 | -0.11 | -0.75 | 4 |
| 1+7@1750 | 0.6 | yes | 4 | 1.00 | 0.72 | -1.82 | 0.10 | 12 |
| 2+6@1750 | 0.7 | no | 4 | 1.00 | 0.57 | -1.69 | -0.06 | 9 |
| 2+6@1750 | 0.7 | yes | 4 | 1.00 | 0.67 | -1.96 | 0.01 | 11 |
| 1+7@1750 | 0.7 | no | 4 | 1.00 | -2.35 | 7.69 | -4.50 | -54 |
| 1+7@1750 | 0.7 | yes | 4 | 1.00 | 0.80 | -2.29 | 0.11 | 13 |
