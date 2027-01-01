# Vision 4: the cause of the HLA uncertainty above 0.25 degrees at 0.7 m

This document is the report of issue #232. The owner decided on 12 December 2026: find the cause first, then decide between a correction of the analysis, the limit and the geometry. This report changes no analysis code and no rule. It gives the cause with numbers, and the options with the shots that each option recovers.

The tables are in [`vision-hla-uncertainty-study/`](vision-hla-uncertainty-study/), one CSV file for each table. Section 8 tells how to make them again.

Limit: all numbers come from synthetic shots with a perfect calibration (the benchmark of Vision 4, [vision-benchmark-vision-4.md](vision-benchmark-vision-4.md)). They show how the analysis behaves on these images. They do not show the centre error, the calibration error or the bias on real frames (vision plan, section 7; vision design, open item 6). In this report "real" means real frames only. The error of a value or of a ball centre against the truth of the synthetic images is the "synthetic error" (for the centres: the "synthetic centre error").

**The analysis changed after this report** (issue #627, analysis 0.19.0): one flight fit replaced the steps associate, position and fit. The numbers of this report, and the names of steps, settings, flags and reasons that are not there any more, are the record of the analysis of that time. `collect.py` runs only with the code of that time.

## 1. Result in short

1. **At 0.7 m, the uncertainty of the HLA is the only cause of the failure of 9 shots of `study` and 43 shots of `study-7`** (the six sets of the "Complete when", 600 shots of each profile). The HLA of these 52 shots has an error of 0.071 degrees or less. No shot fails only because of the uncertainty of the ball speed or of the VLA (table `causes_cells`).
2. **These 52 shots are slow shots, not drivers.** All are wedges, pitching wedges and short irons with a ball speed of 30.5 m/s or less (the fastest: 30.546 m/s; `full-wedges` 6 and 31, `tee-offset` 3 and 10, `full-irons` with `study-7` 2). No driver shot at 0.7 m has an HLA uncertainty above 0.25 degrees (the largest is 0.18 degrees). The failures of `full-driver` at 0.7 m (8 and 9 shots) have other causes: an ambiguous association (`few_ball_images`, 4 and 3) and `radius_contradiction` (4 and 6; section 3 and issue #241). The statement in issue #232 that the driver cells fail because of the HLA uncertainty is not correct.
3. **The cause of the large uncertainty is the slow ball, with the uncertainty of the ball centre that the position step uses.** The HLA comes from the velocity across the target line (the depth of the cameras). Its uncertainty is approximately the depth uncertainty of one position divided by the length of the path in the fit. A ball at 25 m/s moves 150 mm to 250 mm in the fit (a driver 380 mm). The depth uncertainty comes from the centre uncertainty of each image: at least 0.25 px (the floor `centre_sigma_floor_px`, vision design 8.3 step 4). With the aim term (0.1 degrees) and the level term, the fit can use approximately 0.222 to 0.228 degrees of the limit 0.25 degrees.
4. **The stated uncertainty is too cautious on these images, by a factor of approximately 10.** At 0.7 m the RMS of (error / stated uncertainty) of the HLA is 0.069 (`study`, 576 shots) and 0.061 (`study-7`, 594 shots); with the fit part of the uncertainty only, 0.102 and 0.086. A correct model gives 1. All 1170 two-camera HLA values have an error less than one stated uncertainty (a correct model: 68 %); the largest error is 0.23 stated uncertainties. The cause: the synthetic centre error is 0.035 px RMS, the position step uses 0.25 px or more. The synthetic depth error of a position is 0.08 mm RMS, the stated depth uncertainty 0.69 mm. The fit sees this too: the median chi-square per degree of freedom of the fit is 0.0026 (1 for a correct model). The factor of approximately 10 is a property of the synthetic images with a perfect calibration, not of the analysis: the floor of 0.25 px also covers error sources that these images do not contain (section 7.1).
5. **Why `study-7` has more of these shots:** with 7 flashes (5 after the impact) the fit of a slow ball has at most 5 positions over 8.0 ms; with 8 flashes, 6 positions over 8.75 ms. The HLA uncertainty of the fit is then approximately 15 % to 30 % larger (median 0.191 against 0.150 degrees for `full-wedges`). Many slow shots are just above the limit: 47 of the 52 have an uncertainty from 0.253 to 0.334 degrees.
6. **Options** (section 7; the numbers are calculations from the tables, not a new benchmark run): a smaller centre uncertainty in the position step (option a: a floor of 0.15 px recovers 48 of the 52 shots, a floor of 0.05 px 51), or a larger "measured" limit of the HLA (option b: 0.35 degrees recovers 48 of the 52 shots). **No option makes `full-driver`, `tee-offset` or `full-wedges` pass at 0.7 m**: their other causes stay (the ambiguous association, `radius_contradiction`, the merged images of slow wedges of issue #100). With either option `full-irons` of `study-7` passes (96). The numbers show that the uncertainty is too large on synthetic images. They do not show the centre error on real frames, and a smaller floor removes the only margin of the covariance for the errors that the synthetic images do not contain. Thus no option is supported for real shots by these numbers alone (section 7.4).

## 2. Data and method

| Item | Value |
| --- | --- |
| Source table | `vision-benchmark-vision-4/shots.csv` of pull request #229 (the benchmark of Vision 4, commit `e8d5fdfb1ddd82620f56d1af34c20218547e7aa4`, analysis 0.4.0, settings 0.7.0, detector classic 1.4.0) |
| Sets | The six sets of the "Complete when": `full-driver`, `full-woods`, `full-hybrids`, `full-irons`, `full-wedges`, `tee-offset`; profiles `study` (8 flashes, 1750 µs) and `study-7` (7 flashes, 2000 µs); 0.5 m and 0.7 m. Seeds: the seeds of the benchmark report, section 1. |
| Per-shot data | `collect.py` on the kept full-size sessions of the benchmark run: all 1200 shots at 0.7 m; at 0.5 m the records 1, 5, 9, ... 97 of each session (300 shots), for comparison. The code of the branch `v4-t7-benchmark` (commit `e1477a22e66c2b0424446195176e3988138c0603`; the same analysis and settings versions). |
| Check | The status of the ball speed, the VLA and the HLA of each of the 1500 shots of `collect.py` is the status of `shots.csv` (0 differences). |
| Truth | The measurement scripts read `truth.json` to compare (as the benchmark does). The analysis does not read it. |

`collect.py` runs `analyse_record` with the input of the benchmark and writes, for each shot, the terms of the HLA uncertainty, the positions of the fit with their stated covariance and their error against the truth, and the error of each ball centre against the truth. Then it runs the steps 3 to 5 (position, fit, reference) and the first part of the quality step again on the same association, with other centre uncertainties (section 7.1). This is a calculation: the analysis is not changed. The associate step (step 2) also uses the floor (`associate.py`, the gates of the association); the calculation keeps the association of the run (section 7.1).

"Error" is the value less the truth. "Stated uncertainty" is the `uncertainty` of the value in the result (the total of section 4) or its fit part only (`hla_fit_sigma_deg`). "rms z" is the RMS of (error / stated uncertainty).

## 3. Why the shots fail the strict rule

Table `causes_cells` (from `shots.csv`). Each shot that fails the strict rule (reading (b) of the benchmark) is in one column. "sigma": the stated uncertainty is more than the measured limit of vision design 10.2. A cause counts only if it limits the ball speed, the VLA or the HLA (the club causes, for example `few_club_images`, do not count). Table `causes_detail` gives each combination. A shot with more than one cause goes into one column only, in this order: `radius_contradiction` (also when `few_ball_images` is a cause too), then sigma with `few_ball_images`, then `few_ball_images`. At 0.7 m, 3 shots have both `few_ball_images` and `radius_contradiction`: `study` `full-driver` 24, `study-7` `full-woods` 4 and `full-irons` 11; they are in the column `radius_contradiction`.

0.7 m, the cells that fail (the other cells pass: `full-woods` 96 and 97, `full-hybrids` 99 and 98, `full-irons` of `study` 96):

| Profile | Set | Pass | Fail | No two-camera result | Outside a limit | Only HLA: sigma | BS VLA HLA: `few_ball_images` | BS VLA HLA: `radius_contradiction` | BS VLA HLA: sigma and `few_ball_images` |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | `full-driver` | 92 | 8 | 0 | 0 | 0 | 4 | 4 | 0 |
| `study` | `full-wedges` | 74 | 26 | 20 | 0 | 6 | 0 | 0 | 0 |
| `study` | `tee-offset` | 85 | 15 | 4 | 0 | 3 | 8 | 0 | 0 |
| `study-7` | `full-driver` | 91 | 9 | 0 | 0 | 0 | 3 | 6 | 0 |
| `study-7` | `full-irons` | 94 | 6 | 0 | 0 | 2 | 1 | 3 | 0 |
| `study-7` | `full-wedges` | 61 | 39 | 5 | 1 | 31 | 0 | 0 | 2 |
| `study-7` | `tee-offset` | 80 | 20 | 1 | 0 | 10 | 9 | 0 | 0 |

- The columns "only HLA: a flag", "only VLA" and "only BS" are 0 in all 24 cells: no shot fails because of the uncertainty or a flag of one of these values alone, except the HLA uncertainty.
- All six sets at 0.7 m together: `study` 58 failures (24 no two-camera result, 9 HLA sigma only, 25 with a cause of the quality step), `study-7` 79 (6, 1 outside a limit, 43, 29).
- Two-camera shots of `study-7` at 0.7 m with an HLA uncertainty above 0.25 degrees: 46 (the 43, the 2 with `few_ball_images` and the 1 outside a limit, `full-wedges` 87: HLA error 0.526 degrees, `estimated`). This agrees with the review of pull request #229.
- `few_ball_images` here is the cause of an ambiguous association (vision design 8.8), not the count of positions. `radius_contradiction` marks a position whose radius contradicts its stereo depth. Both are outside this issue; issue #241 has them at 0.7 m (issue #231 has the cells at 0.5 m).
- The `radius_contradiction` of `full-driver` at 0.7 m (measured by the reviewer of pull request #234, on a sample; not measured by this report): in 9 of the 10 sampled driver shots with this cause, one position of the fit (the last flash) has a wrong ball centre in camera B, 6.2 px to 9.0 px in `y`, which gives a position error of 8.7 mm to 12.1 mm. The other images of these shots are inside 0.15 px. It is a bad image centre, not a wrong pair. It is not known if the image is cut by the edge of the frame.
- At 0.5 m the failures are almost all `few_ball_images` (an ambiguous association): 372 of the 402 failures of `study` and 293 of the 312 of `study-7` have `few_ball_images` in their causes (issue #231). In the table `causes_cells` some of them are in the column `radius_contradiction` (the order above). The HLA uncertainty alone: 4 (`study`) and 2 (`study-7`) shots.

## 4. Where the stated HLA uncertainty comes from

### 4.1 The chain of the formulas

1. **Ball centre (detector, vision design 7.3 step 7).** For a refined circle the detector reports `centre_sigma_px = √((σ_fit × k)² + m² + s²)`, at least 0.05 px. `σ_fit` is the fit part, `k` = max(1, fit ratio), `m` = 0.001 × r × (1 + 12 × (fit ratio − 1)) is the model term, `s` = 0.003 × r × the saturated fraction (`detect/classic.py`, `_model_sigma`). On these images the median is 0.050 px; 9 % of the images report more than 0.25 px (up to 0.96 px), when the fit ratio is above 1 (table `centres`).
2. **The floor (position step, vision design 8.3 step 4).** The position step uses `σ = max(centre_sigma_px, centre_sigma_floor_px)` with the floor 0.25 px (settings 0.7.0; `position.py`, `centre_sigma_px` and `radius_sigma_px`). Thus 91 % of the images get 0.25 px, 5 times the median that the detector reports, and 7 times the synthetic centre error (0.035 px). By the design the floor also includes the parts of the error that the detector does not report ("noise, blur, the lens model", vision design 8.3 step 4).
3. **Stereo position (vision design 8.3 step 2 and 4).** The covariance is `(Jᵀ J)⁻¹` of the reprojection residuals of the two centres, each divided by its `σ`. The radius does not go into it. The depth uncertainty is approximately `σ_l / (√2 sin(γ/2))`, with `σ_l = D σ / f` and the angle `γ` between the two lines of sight. At 0.7 m (the 5971 positions of the fits of the two-camera shots): range 0.64 m to 0.86 m (the mean of each set 0.70 m to 0.73 m), `γ` 16.4° to 22.3° (98 % of the positions 17.3° to 21.6°), stated depth uncertainty 0.69 mm RMS (0.46 mm to 0.80 mm in the sample of section 4.2). Across the line of sight the uncertainty is approximately 0.13 mm. There is no term for the error of the camera calibration (`rms_px` is not used; vision design 8.3 step 4 and open item 7) and no bias term (vision design 9.12).
4. **Fit (vision design 8.4).** Generalised least squares of a straight path with gravity through the `N` positions, with the full covariance of each position. The velocity covariance is the inverse of the normal matrix; it is not scaled with the chi-square of the fit. It depends on `N`, the time span and the depth uncertainty. For `N` positions at equal intervals over the time span `T` with a path of length `L = v T`, the depth part is approximately `σ_hla ≈ σ_Z √(12 (N − 1) / (N (N + 1))) / L` (radians; vision design 9.3 and 9.4 with `S_N`). The scale and drag terms of step 8 are along the velocity and do not change the angles.
5. **Reference (vision design 8.5, `reference.py`).** The fit part `hla_fit` is the gradient of the HLA through the velocity covariance in the target frame. The total: `σ_hla² = hla_fit² + aim² + (level × tan(vla))²`. The synthetic session calibration states `aim_sigma_deg` = `level_sigma_deg` = 0.1 degrees (`errors.AIM_SIGMA_FIRST_DEG`); the synthetic aim and level have no error.
6. **Status (vision design 10.3).** `σ_hla` more than 0.25 degrees gives `estimated`. Thus the fit part must be 0.228 degrees or less at a VLA of 12 degrees (level term 0.021 degrees) and 0.222 degrees or less at 30 degrees (a wedge: level term 0.058 degrees).

The fit part is approximately half the variance of the total (median 0.46 with `study`, 0.53 with `study-7`): the constant aim term of 0.1 degrees is the other half for most shots.

### 4.2 The terms for a sample of shots

Table `terms_sample` (0.7 m; for each profile and set, 2 shots near the median of the HLA uncertainty and the 3 shots with the largest). `N`: positions in the fit. `σ_Z`: the mean stated depth uncertainty of the positions; "synthetic Z": the RMS of the depth error against the truth. "synthetic centre": the RMS of the synthetic centre error. "det σ": the mean centre uncertainty that the detector reports. "fixed 0.05": the fit part with a centre uncertainty of 0.05 px (section 7.1).

| Profile | Set | Record | Speed m/s | `N` | Span ms | Path mm | `γ` ° | `σ_Z` mm | Synthetic Z mm | Det σ px | Synthetic centre px | HLA fit ° | Aim ° | Level ° | Total ° | Status | Error ° | Fixed 0.05 ° |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | `full-driver` | 93 | 47.0 | 6 | 8.75 | 411 | 20.1 | 0.683 | 0.084 | 0.180 | 0.042 | 0.087 | 0.10 | 0.017 | 0.133 | measured | 0.005 | 0.013 |
| `study` | `full-driver` | 27 | 71.2 | 4 | 5.25 | 374 | 19.8 | 0.795 | 0.092 | 0.245 | 0.041 | 0.133 | 0.10 | 0.029 | 0.169 | estimated (`few_ball_images`) | 0.012 | 0.018 |
| `study` | `tee-offset` | 18 | 43.6 | 6 | 8.75 | 382 | 19.0 | 0.750 | 0.100 | 0.173 | 0.035 | 0.107 | 0.10 | 0.014 | 0.147 | measured | 0.000 | 0.016 |
| `study` | `tee-offset` | 63 | 25.3 | 6 | 8.75 | 221 | 19.3 | 0.728 | 0.032 | 0.174 | 0.031 | 0.227 | 0.10 | 0.052 | 0.253 | estimated | 0.002 | 0.035 |
| `study` | `tee-offset` | 95 | 24.8 | 5 | 7.00 | 174 | 18.9 | 0.538 | 0.034 | 0.050 | 0.028 | 0.250 | 0.10 | 0.050 | 0.274 | estimated | 0.015 | 0.050 |
| `study-7` | `full-driver` | 37 | 41.4 | 5 | 8.00 | 331 | 20.1 | 0.507 | 0.106 | 0.050 | 0.039 | 0.094 | 0.10 | 0.014 | 0.138 | measured | −0.001 | 0.019 |
| `study-7` | `full-driver` | 54 | 38.4 | 5 | 8.00 | 307 | 20.0 | 0.734 | 0.100 | 0.207 | 0.077 | 0.150 | 0.10 | 0.030 | 0.183 | measured | 0.021 | 0.033 |
| `study-7` | `tee-offset` | 100 | 43.3 | 5 | 8.00 | 346 | 19.8 | 0.744 | 0.064 | 0.203 | 0.036 | 0.126 | 0.10 | 0.018 | 0.162 | measured | 0.005 | 0.018 |
| `study-7` | `tee-offset` | 64 | 22.9 | 5 | 8.00 | 183 | 20.1 | 0.755 | 0.049 | 0.202 | 0.018 | 0.306 | 0.10 | 0.055 | 0.326 | estimated | 0.020 | 0.045 |
| `study-7` | `tee-offset` | 95 | 24.8 | 4 | 6.00 | 149 | 18.9 | 0.537 | 0.050 | 0.050 | 0.018 | 0.314 | 0.10 | 0.050 | 0.334 | estimated | 0.021 | 0.063 |

(The CSV file has all 20 rows. `study` driver 27 is `estimated` by the cause `few_ball_images`, not by the uncertainty.)

What the sample shows:

- The fit part of a driver is 0.09 to 0.15 degrees: the path is long (300 mm to 410 mm). A driver with fewer positions (4 at 71 m/s) has the same path length; its fit part is larger (0.13 degrees) but far below the limit.
- The fit part of a slow shot (23 m/s to 25 m/s) is 0.23 to 0.31 degrees with the same depth uncertainty: the path is 150 mm to 220 mm.
- The stated depth uncertainty (0.54 mm to 0.80 mm) is 5 to 20 times the synthetic depth error (0.03 mm to 0.11 mm). With a centre uncertainty of 0.05 px the fit part of the slowest shots is 0.035 to 0.063 degrees.

## 5. Is the stated uncertainty honest?

### 5.1 All two-camera shots

Table `honesty_total` (the total stated uncertainty, from `shots.csv`) and `honesty_fit` (the fit part only, from `collect.py`). Ball speed in % of the true speed, angles in degrees. Ratio: RMS error / RMS stated uncertainty. "< 1 σ", "< 2 σ": the share of the shots with an error less than 1 or 2 stated uncertainties (a correct model: 68 % and 95 %).

| D | Profile | Value | Uncertainty | Shots | RMS error | RMS stated | Ratio | rms z | < 1 σ | < 2 σ |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0.7 m | `study` | HLA | total | 576 | 0.0111 | 0.154 | 0.072 | 0.069 | 100 % | 100 % |
| 0.7 m | `study` | HLA | fit | 576 | 0.0111 | 0.113 | 0.098 | 0.102 | 100 % | 100 % |
| 0.7 m | `study-7` | HLA | total | 594 | 0.0322 | 0.376 | 0.086 | 0.061 | 100 % | 100 % |
| 0.7 m | `study-7` | HLA | fit | 594 | 0.0322 | 0.361 | 0.089 | 0.086 | 100 % | 100 % |
| 0.7 m | `study` | VLA | total / fit | 576 | 0.0014 | 0.103 / 0.023 | 0.013 / 0.061 | 0.013 / 0.063 | 100 % | 100 % |
| 0.7 m | `study-7` | VLA | total / fit | 594 | 0.0040 | 0.116 / 0.059 | 0.034 / 0.067 | 0.017 / 0.066 | 100 % | 100 % |
| 0.7 m | `study` | BS | total / fit | 576 | 0.0118 | 0.139 / 0.051 | 0.085 / 0.233 | 0.074 / 0.245 | 100 % / 99 % | 100 % |
| 0.7 m | `study-7` | BS | total / fit | 594 | 0.0340 | 0.185 / 0.137 | 0.184 / 0.249 | 0.090 / 0.272 | 100 % / 98 % | 100 % |
| 0.5 m | `study` | HLA | total | 577 | 0.0270 | 0.249 | 0.108 | 0.090 | 100 % | 100 % |
| 0.5 m | `study-7` | HLA | total | 593 | 0.1000 | 0.368 | 0.271 | 0.148 | 99 % | 100 % |
| 0.5 m | `study` | VLA | total | 577 | 0.0036 | 0.111 | 0.032 | 0.022 | 100 % | 100 % |
| 0.5 m | `study-7` | VLA | total | 593 | 0.0177 | 0.126 | 0.141 | 0.089 | 100 % | 100 % |
| 0.5 m | `study` | BS | total | 577 | 0.0138 | 0.154 | 0.090 | 0.100 | 100 % | 100 % |
| 0.5 m | `study-7` | BS | total | 593 | 0.1588 | 0.203 | 0.782 | 0.327 | 100 % | 100 % |

At 0.5 m (`collect.py`, every fourth record: 147 `study` and 150 `study-7` two-camera shots; table `honesty_fit`), the fit part of the HLA uncertainty gives rms z 0.164 (`study`) and 0.270 (`study-7`), the VLA 0.086 and 0.224, the ball speed 0.272 and 0.671. The synthetic centre error is 0.056 px and 0.053 px RMS, the synthetic depth error 0.067 mm and 0.065 mm against a stated 0.396 mm and 0.400 mm (ratio 0.17 and 0.16; table `centres`, only 39 and 64 shots without a cause of the quality step, because most shots at 0.5 m have an ambiguous association). The median chi-square per degree of freedom of the fit is 0.0066 and 0.0054 (table `fit_chi2`). Thus the model is also too cautious at 0.5 m, by a factor of approximately 6 for the HLA without the outliers. The larger rms z of `study-7` comes from two driver shots with the cause `radius_contradiction` (records 53 and 73: HLA errors of 2.6 and 1.1 fit uncertainties, both `estimated`).

**Answer: on the synthetic images the model is too cautious, by a factor of approximately 10 for the HLA** (rms z 0.06 to 0.10 at 0.7 m, 1170 shots), approximately 15 to 70 for the VLA (the level term of 0.1 degrees has no error in the synthetic sessions) and approximately 4 to 14 for the ball speed. It is never too bold in these sets: of the 1170 two-camera values of each kind at 0.7 m, none has an error of more than one stated uncertainty (the largest: ball speed 0.75, VLA 0.11, HLA 0.23 stated uncertainties; HLA against its fit part 0.29). The large ratios at 0.5 m with `study-7` (BS 0.78) come from a few shots with a wrong flash assignment (ambiguous association, `estimated`; benchmark report, section 6), not from the model of the uncertainty. This factor is a property of the synthetic images with a perfect calibration (section 7.1), not a measurement of the model on real frames.

### 5.2 Against the stated uncertainty, the speed, the positions and the tee

Table `honesty_bins` (0.7 m, the two profiles together; HLA error against the fit part of the HLA uncertainty; the tee bins only for `tee-offset`). The last column: the shots with a total HLA uncertainty above 0.25 degrees.

| Bin of | Bin | Shots | RMS error ° | RMS fit σ ° | rms z | < 1 σ | Above 0.25 ° |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Stated fit σ | below 0.10 ° | 570 | 0.0087 | 0.084 | 0.106 | 100 % | 0 |
| Stated fit σ | 0.10 to 0.15 ° | 401 | 0.0100 | 0.121 | 0.083 | 100 % | 0 |
| Stated fit σ | 0.15 to 0.20 ° | 118 | 0.0144 | 0.171 | 0.085 | 100 % | 0 |
| Stated fit σ | 0.20 to 0.23 ° | 30 | 0.0132 | 0.215 | 0.061 | 100 % | 4 |
| Stated fit σ | 0.23 ° or more | 51 | 0.106 | 1.17 | 0.077 | 100 % | 51 |
| Ball speed | below 40 m/s | 384 | 0.0404 | 0.450 | 0.087 | 100 % | 55 |
| Ball speed | 40 to 55 m/s | 478 | 0.0086 | 0.096 | 0.098 | 100 % | 0 |
| Ball speed | 55 to 65 m/s | 208 | 0.0087 | 0.090 | 0.100 | 100 % | 0 |
| Ball speed | 65 m/s or more | 100 | 0.0090 | 0.101 | 0.090 | 100 % | 0 |
| Positions | 2 or 3 | 22 | 0.159 | 1.74 | 0.100 | 100 % | 4 |
| Positions | 4 | 199 | 0.0102 | 0.122 | 0.090 | 100 % | 9 |
| Positions | 5 | 582 | 0.0106 | 0.132 | 0.092 | 100 % | 37 |
| Positions | 6 | 367 | 0.0115 | 0.117 | 0.100 | 100 % | 5 |
| Tee X | below −40 mm | 54 | 0.0104 | 0.130 | 0.095 | 100 % | 5 |
| Tee X | −40 to 0 mm | 46 | 0.0121 | 0.126 | 0.096 | 100 % | 3 |
| Tee X | 0 to 40 mm | 35 | 0.0112 | 0.153 | 0.083 | 100 % | 3 |
| Tee X | 40 mm or more | 60 | 0.0108 | 0.146 | 0.079 | 100 % | 2 |
| Tee Y | below −25 mm | 47 | 0.0106 | 0.126 | 0.099 | 100 % | 1 |
| Tee Y | −25 to 0 mm | 48 | 0.0097 | 0.135 | 0.079 | 100 % | 2 |
| Tee Y | 0 to 25 mm | 60 | 0.0117 | 0.135 | 0.092 | 100 % | 3 |
| Tee Y | 25 mm or more | 40 | 0.0120 | 0.162 | 0.082 | 100 % | 7 |

The rms z is 0.06 to 0.11 in each bin: the model is too cautious by the same factor everywhere. It does not hide a group of shots where it is correct or too bold. The shots above 0.25 degrees are all below 40 m/s (all 55 of them are at 30.5 m/s or less).

### 5.3 The cause of the factor

Table `centres` (0.7 m, the two-camera shots without a cause of the quality step: 551 `study`, 564 `study-7`; the images of the positions of the fit). Table `fit_chi2`.

| Profile | Images | Synthetic centre error RMS / p95 | Detector σ median | Images with detector σ above 0.25 px | Positions | Synthetic depth error RMS | Stated depth σ RMS | Ratio | Median fit chi-square / dof |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | 6132 | 0.036 / 0.080 px | 0.050 px | 9 % | 3066 | 0.083 mm | 0.693 mm | 0.120 | 0.0026 |
| `study-7` | 5311 | 0.034 / 0.076 px | 0.050 px | 9 % | 2655 | 0.080 mm | 0.689 mm | 0.116 | 0.0026 |

- The synthetic centre error (0.035 px) is 7 times less than the floor of 0.25 px. Thus the stated depth uncertainty of a position is approximately 8 times too large (ratio 0.12), and the HLA uncertainty approximately 10 times (rms z 0.09 to 0.10 for the fit part). The small difference between the two ratios is not examined.
- The fit itself shows it: the median chi-square per degree of freedom is 0.0026 (√ = 0.05): the positions lie on the path 20 times closer than the stated scatter. 8 (`study`) and 12 (`study-7`) fits have a chi-square per degree of freedom above 1.
- The section 8.3 of the vision design already says this for rendered frames ("the reported covariance is conservative"; "the minimum stays until the benchmark measures the error on real frames"), and AC6 of section 9.13 is not met for the same reason.

## 6. What the HLA uncertainty depends on

Tables `depends_set` and `depends_n` (0.7 m, two-camera shots, the fit part of the HLA uncertainty).

| Profile | Set | Shots | Mean speed m/s | Mean `N` | `N` counts | Mean path mm | Mean range m | Mean `σ_Z` mm | Fit median / p95 / max ° | Total above 0.25 ° |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | `full-driver` | 100 | 56.6 | 5.12 | 4:25 5:38 6:37 | 395 | 0.725 | 0.620 | 0.086 / 0.121 / 0.133 | 0 |
| `study` | `full-woods` | 100 | 50.8 | 5.44 | 4:11 5:34 6:55 | 385 | 0.724 | 0.606 | 0.090 / 0.124 / 0.150 | 0 |
| `study` | `full-hybrids` | 100 | 47.8 | 5.57 | 4:5 5:33 6:62 | 375 | 0.720 | 0.610 | 0.094 / 0.139 / 0.162 | 0 |
| `study` | `full-irons` | 100 | 45.1 | 5.71 | 4:3 5:23 6:74 | 366 | 0.718 | 0.616 | 0.094 / 0.153 / 0.206 | 0 |
| `study` | `full-wedges` | 80 | 33.9 | 5.92 | 5:6 6:74 | 293 | 0.703 | 0.646 | 0.150 / 0.238 / 0.420 | 6 |
| `study` | `tee-offset` | 96 | 43.9 | 5.53 | 3:2 4:10 5:19 6:65 | 338 | 0.713 | 0.601 | 0.104 / 0.202 / 0.250 | 3 |
| `study-7` | `full-driver` | 100 | 56.6 | 4.48 | 3:7 4:38 5:55 | 383 | 0.725 | 0.628 | 0.095 / 0.137 / 0.150 | 0 |
| `study-7` | `full-woods` | 100 | 50.8 | 4.64 | 3:2 4:32 5:66 | 362 | 0.722 | 0.595 | 0.097 / 0.153 / 0.190 | 0 |
| `study-7` | `full-hybrids` | 100 | 47.8 | 4.71 | 4:29 5:71 | 350 | 0.719 | 0.604 | 0.101 / 0.164 / 0.205 | 0 |
| `study-7` | `full-irons` | 100 | 45.1 | 4.82 | 4:18 5:82 | 341 | 0.716 | 0.610 | 0.106 / 0.181 / 0.259 | 2 |
| `study-7` | `full-wedges` | 95 | 32.1 | 4.81 | 2:3 3:1 4:7 5:84 | 248 | 0.700 | 0.683 | 0.191 / 0.335 / 4.889 | 34 |
| `study-7` | `tee-offset` | 99 | 43.3 | 4.65 | 3:7 4:21 5:71 | 306 | 0.711 | 0.600 | 0.122 / 0.279 / 0.314 | 10 |

- **Ball speed.** The main dependence. A fast ball has fewer positions in the common view (`study`, all sets: the shots with 4 positions have 67 m/s on average, the shots with 6 positions 41 m/s), but the path in the view stays long (350 mm to 400 mm): the common view limits the path, not the speed. A slow ball keeps all its positions, but its path is short (the speed times the time span). Thus the HLA uncertainty increases fast below approximately 35 m/s. All shots with a total above 0.25 degrees are at 30.5 m/s or less; the slowest shot with a total of 0.25 degrees or less is at 24.4 m/s (`study`) and 26.9 m/s (`study-7`).
- **Count of positions.** At the same speed, fewer positions give a larger uncertainty. It is the reason for the difference between the profiles (next item), not a separate cause.
- **Pattern (7 against 8 flashes).** With the same shots, `study-7` has one position less after the impact (at most 5) and a span of 8.0 ms against 8.75 ms. For `full-wedges` the median fit part is 0.191 degrees against 0.150 degrees and the mean path 248 mm against 293 mm. Many slow shots are near the limit, thus this 25 % gives 43 shots against 9.
- **Tee position.** Not a main cause (section 5.2): the shots of `tee-offset` above the limit are its slow clubs (PW, SW, 9i at 21.7 m/s to 30.5 m/s). `tee-offset` has a larger share of slow clubs than `full-driver` to `full-irons` (3 of its 8 clubs). The bin "tee Y 25 mm or more" (the ball farther from the unit) has 7 of 40 shots above the limit against 1 to 3 in the other bins: a weak effect of the depth, with few shots.
- **Depth.** At 0.7 m the mean range of the positions is 0.70 m to 0.73 m in all sets, and `γ` is 16.4° to 22.3° (section 4.1). It changes the uncertainty little inside one session distance. Between the distances it is the `D²` of vision design 9.4.
- **Why the driver and `tee-offset` are the worst cells:** they are not the worst for the HLA uncertainty. The driver has the smallest HLA uncertainty of the full swings; its cell fails by `few_ball_images` and `radius_contradiction` (section 3, issue #241). `tee-offset` fails for three causes: the slow clubs (HLA uncertainty, 3 and 10 shots), an ambiguous association (8 and 9) and no two-camera result (4 and 1).

## 7. Options for the owner

All numbers of this section are **calculated** from the tables (the steps 3 to 5 again on the same association, or the limit applied to `shots.csv`). They are not a new benchmark run. A real run with another floor can differ by a few shots in each direction, because the associate step also uses the floor (section 7.1). "Recovered" counts only the shots that fail now only because of the uncertainty (section 3), or that pass now. A shot whose other cause disappears in a calculation (for example `radius_contradiction`: a smaller centre uncertainty makes the reprojection gate of step 3 remove the wrong pair) is counted apart ("other cause gone") and not as recovered.

### 7.1 Option (a): a correction of the analysis (the centre uncertainty)

The place: the floor `centre_sigma_floor_px` (settings, `AnalysisSettings`; used in `position.py`, `centre_sigma_px` and `radius_sigma_px`, and in `associate.py`, the gates of the association), and the uncertainty that the detector reports (`detect/classic.py`, `_model_sigma`: `MODEL_SIGMA_FRACTION`, `FIT_RATIO_GAIN`). Other information that the analysis has and does not use: the chi-square of the fit (section 5.3); a scale of the covariance with it is not proposed here, because with 2 to 4 degrees of freedom it is not stable and it cannot see a bias.

Table `floor_option` (0.7 m; pass = the strict rule, now and with each variant) and `floor_honesty`:

| Profile | Set | Now | Floor 0.15 px | Floor 0.10 px | Floor 0.05 px / no floor | Fixed 0.10 px | Fixed 0.05 px |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | `full-driver` | 92 | 92 (1) | 92 (2) | 92 (2) | 92 (3) | 92 (3) |
| `study` | `full-wedges` | 74 | 78 | 79 | 80 | 80 | 80 |
| `study` | `tee-offset` | 85 | 88 | 88 | 88 | 88 | 88 |
| `study-7` | `full-driver` | 91 | 91 | 91 | 91 | 90 (6) | 90 (6) |
| `study-7` | `full-irons` | 94 | 96 (1) | 96 (1) | 96 (1) | 96 (2) | 96 (2) |
| `study-7` | `full-wedges` | 61 | 90 | 91 | 91 | 92 | 92 |
| `study-7` | `tee-offset` | 80 | 90 | 90 | 90 | 90 | 90 |
| HLA rms z, `study` / `study-7` | | 0.10 / 0.09 | 0.18 / 0.15 | 0.26 / 0.22 | 0.53 / 0.45 | 0.28 / 0.25 | 0.55 / 0.48 |

(In brackets: "other cause gone", not counted. "Floor": the floor changes, the detector values stay. "Fixed": the centre and radius uncertainty of each moving image is this value, without a floor. The cells that pass now stay at 95 or more, except `study` `full-irons` with "fixed 0.05 px": 94.)

- Recovered of the 52 shots of section 3: 48 with a floor of 0.15 px, 50 with 0.10 px, 51 with 0.05 px or no floor, 52 with a fixed 0.10 px or 0.05 px. `full-irons` of `study-7` passes (96) in each variant. `full-wedges` and `tee-offset` stay below 95 in both profiles, and `full-driver` does not change (with a fixed uncertainty `study-7` `full-driver` loses 1 shot: 90).
- The largest error of a value that is `measured` in any variant is 0.26 of its target (a `study` wedge with the floor 0.05 px); 0.11 of its target or less in the variants with a floor of 0.10 px or more and the fixed variants. No `measured` value is outside its target (columns "worst" of `floor_option`).
- Even with a fixed 0.05 px the model stays cautious (rms z approximately 0.5): the synthetic centre error is 0.035 px.
- The calculation keeps the association of the run. The associate step also uses the floor. The reviewer of pull request #234 ran the complete analysis with a lower floor (the association made again) on a sample (**measured by the reviewer**, not by this report): the association changed for 0 of 180 shots (floor 0.15 px), 1 of 180 (0.10 px) and 2 of 180 (0.05 px) at 0.7 m, and for 1 of 25 shots at 0.5 m; such a shot gains or loses `few_ball_images`. The recovered counts 48 / 50 / 51 of the 52 shots were the same; no new `radius_contradiction`; no `measured` value at or outside its target.
- Risk: the floor of 0.25 px is the design value for real frames (vision design 7.3 and 8.3 step 4, assumption A1). By the design it covers more than the synthetic centre error:
  - the parts of the centre error that the detector does not report: "noise, blur, the lens model" (vision design 8.3 step 4), and the real light, dimples and ambient light (open item 6; the shading model of the detector is the light model of the renderer);
  - the error of the camera calibration: the covariance has no term for it (vision design 8.3 step 4); an error of 0.1 % of the focal length gives an HLA bias of 0.12 / 0.16 degrees with the study profile at 0.5 / 0.7 m, not in the covariance (open item 7);
  - the bias of the centre toward the strobe, not measured on real frames (AC2, section 9.12, open item 13);
  - the real centre error itself, not known (open item 6, AC1, AC6).
- The synthetic images of this report do not contain these error sources: the analysis uses the calibration of the renderer (a perfect calibration); the shading model of the detector is the light model of the renderer; the synthetic aim and level have no error, while the analysis states 0.1 degrees for each; the flash times of the record are exactly the flash times of the renderer (no jitter of the flash timing). The detector bias measured in pull request #226 is also a measurement on synthetic images.
- Thus the factor of approximately 10 is a property of the synthetic images with a perfect calibration, not of the analysis. On synthetic frames a smaller floor is honest. On real frames a smaller floor removes the only margin of the covariance for these errors, and it can make the status too bold. The camera geometry study gives the largest centre error at which the targets pass: 0.35 px with 8 flashes and 0.25 px with 7 flashes (AC1, table `pattern_candidates`): the targets themselves need a real centre error near or below 0.25 px for 7 flashes.

### 7.2 Option (b): the "measured" limit of the HLA

Table `limit_option` (from `shots.csv`; a shot passes if all its values are `measured` or `estimated` only by `sigma` below the new limit):

| Profile | Set | Now (0.25 °) | 0.30 ° | 0.35 ° | 0.40 ° | 0.50 ° | Largest HLA error of the recovered shots |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | `full-wedges` | 74 | 77 | 78 | 79 | 80 | 0.034 ° (0.064 ° at 0.50 °) |
| `study` | `tee-offset` | 85 | 88 | 88 | 88 | 88 | 0.020 ° |
| `study-7` | `full-irons` | 94 | 96 | 96 | 96 | 96 | 0.013 ° |
| `study-7` | `full-wedges` | 61 | 75 | 90 | 90 | 91 | 0.037 ° |
| `study-7` | `tee-offset` | 80 | 84 | 90 | 90 | 90 | 0.034 ° |

`full-driver` does not change (92 and 91). With 0.30 degrees: 26 of the 52 shots; with 0.35 degrees: 48 of the 52.

- The synthetic errors of the recovered shots are 0.037 degrees or less: a `measured` HLA would not be outside 0.5 degrees in these sets. On real frames the errors of section 7.1 add to them.
- Risk: the limit is half the target (vision design 10.2: 95 of 100 shots inside the target are about 2 standard deviations). A limit of 0.35 degrees with an honest uncertainty gives about 84 % of the `measured` HLA values inside 0.5 degrees (0.5 / 0.35 = 1.43 standard deviations), not 95 %. The limit then depends on a model that is too cautious; if a later correction makes the model honest, the limit must come back to 0.25 degrees. The change is a change of the rule for all shots, not for slow shots.

### 7.3 Option (c): the geometry or the pattern

- The camera geometry study (sections 7.4 and 8) selected the arrangement and the pattern with two shot classes, a driver at 60 m/s and a short iron at 35 m/s. Slow wedges (20 m/s to 30 m/s) are not in its Monte Carlo. The HLA uncertainty of a slow shot is limited by its short path. Its 95th percentile at 0.7 m with `σ_c` = 0.25 px is 0.36 degrees (8 flashes) and 0.42 degrees (7 flashes) for the worst of the two classes (vision design 9.11). The HLA error increases with `D²` and with 1 / `b` (study section 8.3), and the largest distance of the HLA at `σ_c` = 0.25 px is 0.75 m (study section 8.2, 7 flashes).
- What reduces the uncertainty of a slow shot: a longer time span (more flashes after the impact or a longer interval; both limited by the safety section 2.4, the maximum of 8 flashes, the touching images below 24.4 m/s (8 flashes) and 21.3 m/s (7 flashes), and the common view of a fast ball), a larger baseline (limited by the enclosure and the common view), a shorter distance. The numbers of this report show the effect of the pattern: with 8 flashes 9 shots, with 7 flashes 43 shots.
- The flash pattern for slow shots is already planned: issue #98 (V7-T1, the decision: a longer time between flashes for slow shots, different times between flashes, or two frames) and issue #99 (V7-T2, the firmware change for the selected pattern) (vision plan).
- Risk and cost: a change of the hardware or of the pattern changes the safety calculation and the other results of the study. It does not change the causes of `full-driver`, `tee-offset` and `full-wedges` that are not the uncertainty.

### 7.4 What the numbers support, and what stays open

- **Supported:** the cause is the slow ball together with a centre uncertainty that is approximately 7 times the synthetic centre error. On the synthetic images the model of the uncertainty is too cautious by a factor of approximately 10 for the HLA; it is not too bold in any group of shots. This factor is a property of the synthetic images with a perfect calibration, not of the analysis. The 7-flash pattern makes the effect larger.
- **Supported:** 8 flashes (`study`) instead of 7 flashes (`study-7`) reduces the shots with an HLA uncertainty above the limit from 43 to 9 (and these 9 cells fail for other causes too). This is a fact of the existing profiles, without a change of the analysis.
- **Not supported by these numbers:** a smaller floor or a larger limit for real shots. The synthetic images give the centre error of the synthetic renderer only. They contain no calibration error, no strobe bias of real frames, no difference of the light model, no error of the aim and of the level and no jitter of the flash timing; the floor of 0.25 px is by the design the margin for these errors (section 7.1). A smaller floor removes the only margin for them on real frames. Option (a) or (b) makes 48 to 51 more shots pass on synthetic data, but only `full-irons` of `study-7` changes from fail to pass. The decision needs the centre error on real frames (open item 6 of the vision design; AC1 and AC6 of section 9.13; Vision 12), or an owner decision that accepts the synthetic numbers for Vision 4 with that risk.
- **Open, outside this issue:** at 0.7 m, `full-driver` fails by an ambiguous association (`few_ball_images`, 4 and 3 shots) and `radius_contradiction` (4 and 6); `tee-offset` by the ambiguous association (8 and 9) and the missing two-camera results (4 and 1); `full-wedges` by the missing two-camera results (20 and 5; merged images of slow wedges, issue #100). Issue #241 has the `radius_contradiction` of the driver (section 3) and the `few_ball_images` failures at 0.7 m. With any option of this report these cells stay below 95 of 100.

## 8. How to make the tables again

From `software/host`, with the interpreter of the project and `PYTHONPATH=src` (no package is installed and no file of the sessions is changed):

1. The tables from `shots.csv` (`causes_cells`, `causes_detail`, `honesty_total`, `limit_option`):

        python ../docs/vision-hla-uncertainty-study/make_tables.py --out ../docs/vision-hla-uncertainty-study

2. The per-shot data. The sessions are the full-size sessions of the benchmark run of section 2 (`flopshot-benchmark-v4 run --part full --profile study,study-7 --distance 0.5,0.7`, the work folder of the run; the sessions of one set, profile and distance are in `<work>/<profile>/<set>/<distance>m/<session>/`). For 0.7 m all records, for 0.5 m every fourth record:

        python ../docs/vision-hla-uncertainty-study/collect.py --out shots-0.70.jsonl --jobs 3 <the 12 sessions at 0.7 m>
        python ../docs/vision-hla-uncertainty-study/collect.py --out shots-0.50.jsonl --jobs 3 --every 4 <the 12 sessions at 0.5 m>

   Time: approximately 60 minutes for 1200 shots on 3 processes of the development PC, with other work running. The output files (about 20 MB) are not committed.

3. All tables:

        python ../docs/vision-hla-uncertainty-study/make_tables.py --out ../docs/vision-hla-uncertainty-study --shots shots-0.70.jsonl shots-0.50.jsonl

   The script prints the number of shots whose status differs from `shots.csv` (must be 0).

The script `collect.py` uses one OpenCV thread in each process; the check of item 3 shows that the results are the same as the benchmark run.
