# The first detector on the images of the camera geometry study (issue #188)

Made by `python -m flopshot.synth.study --detector`. Do not edit: run the command again. The
document `software/docs/camera-geometry-study.md` (section 19) explains the tables. The tables
of the study (folder `camera-geometry-study`) do not change.

All numbers are calculations on synthetic images. They are not measurements.

## Acceptance conditions of vision-design.md section 9.13 for the first detector

File: `detector_conditions.csv`.

AC1: spread_px of table detector_centres against the largest sigma_c of the pattern (0.35 px with 8 flashes, 0.25 px with 7 flashes). AC2 centre: the largest absolute mean error of x and of y of the two cameras (bias_x, bias_y of table detector_centres; with the strobe below the cameras the direction toward the strobe is y). AC2 speed: the largest absolute speed_mean_pct of the shot classes (table detector_e2e). AC3: rms_total_px of table detector_fixture, 8 frames, against FX-1 of that distance (0.321 px at 0.5 m, 0.273 px at 0.6 m, 0.239 px at 0.7 m; no flash pattern). The limit at 0.5 m and 0.6 m is a decision for the owner; the other reading (0.239 px at each distance, as column fx1_px of table fixture_rendered) gives the same results here. AC5: the ball at rest found in all frames in each camera, and the larger RMS centre error of the two cameras (table detector_rest) against 0.239 px. The limits of AC2 and AC5 are first values.

| condition | strobe | plan | distance_m | value | limit | result |
| --- | --- | --- | --- | --- | --- | --- |
| AC1 spread | centre | 2+6@1750 | 0.5 | 0.013 | 0.350 | pass |
| AC2 centre bias | centre | 2+6@1750 | 0.5 | 0.024 | 0.100 | pass |
| AC2 speed bias | centre | 2+6@1750 | 0.5 | 0.010 | 0.100 | pass |
| AC1 spread | centre | 2+6@1750 | 0.6 | 0.010 | 0.350 | pass |
| AC2 centre bias | centre | 2+6@1750 | 0.6 | 0.013 | 0.100 | pass |
| AC2 speed bias | centre | 2+6@1750 | 0.6 | 0.007 | 0.100 | pass |
| AC1 spread | centre | 2+6@1750 | 0.7 | 0.009 | 0.350 | pass |
| AC2 centre bias | centre | 2+6@1750 | 0.7 | 0.006 | 0.100 | pass |
| AC2 speed bias | centre | 2+6@1750 | 0.7 | 0.006 | 0.100 | pass |
| AC1 spread | centre | 2+5@2000 | 0.5 | 0.013 | 0.250 | pass |
| AC2 centre bias | centre | 2+5@2000 | 0.5 | 0.021 | 0.100 | pass |
| AC2 speed bias | centre | 2+5@2000 | 0.5 | 0.010 | 0.100 | pass |
| AC1 spread | centre | 2+5@2000 | 0.6 | 0.010 | 0.250 | pass |
| AC2 centre bias | centre | 2+5@2000 | 0.6 | 0.010 | 0.100 | pass |
| AC2 speed bias | centre | 2+5@2000 | 0.6 | 0.005 | 0.100 | pass |
| AC1 spread | centre | 2+5@2000 | 0.7 | 0.009 | 0.250 | pass |
| AC2 centre bias | centre | 2+5@2000 | 0.7 | 0.005 | 0.100 | pass |
| AC2 speed bias | centre | 2+5@2000 | 0.7 | 0.005 | 0.100 | pass |
| AC3 fixture (FX-1) | centre | any | 0.5 | 0.072 | 0.321 | pass |
| AC3 fixture (FX-1) | centre | any | 0.6 | 0.095 | 0.273 | pass |
| AC3 fixture (FX-1) | centre | any | 0.7 | 0.117 | 0.239 | pass |
| AC5 ball at rest | centre | 2+6@1750 | 0.5 | 0.118 | 0.239 | pass |
| AC5 ball at rest | centre | 2+6@1750 | 0.6 | 0.024 | 0.239 | pass |
| AC5 ball at rest | centre | 2+6@1750 | 0.7 | 0.026 | 0.239 | pass |
| AC5 ball at rest | centre | 2+5@2000 | 0.5 | 0.101 | 0.239 | pass |
| AC5 ball at rest | centre | 2+5@2000 | 0.6 | 0.022 | 0.239 | pass |
| AC5 ball at rest | centre | 2+5@2000 | 0.7 | 0.025 | 0.239 | pass |
| AC1 spread | enclosure | 2+6@1750 | 0.5 | 0.008 | 0.350 | pass |
| AC2 centre bias | enclosure | 2+6@1750 | 0.5 | 0.014 | 0.100 | pass |
| AC2 speed bias | enclosure | 2+6@1750 | 0.5 | 0.008 | 0.100 | pass |
| AC1 spread | enclosure | 2+6@1750 | 0.6 | 0.007 | 0.350 | pass |
| AC2 centre bias | enclosure | 2+6@1750 | 0.6 | 0.007 | 0.100 | pass |
| AC2 speed bias | enclosure | 2+6@1750 | 0.6 | 0.007 | 0.100 | pass |
| AC1 spread | enclosure | 2+6@1750 | 0.7 | 0.007 | 0.350 | pass |
| AC2 centre bias | enclosure | 2+6@1750 | 0.7 | 0.004 | 0.100 | pass |
| AC2 speed bias | enclosure | 2+6@1750 | 0.7 | 0.006 | 0.100 | pass |
| AC1 spread | enclosure | 2+5@2000 | 0.5 | 0.009 | 0.250 | pass |
| AC2 centre bias | enclosure | 2+5@2000 | 0.5 | 0.016 | 0.100 | pass |
| AC2 speed bias | enclosure | 2+5@2000 | 0.5 | 0.009 | 0.100 | pass |
| AC1 spread | enclosure | 2+5@2000 | 0.6 | 0.007 | 0.250 | pass |
| AC2 centre bias | enclosure | 2+5@2000 | 0.6 | 0.008 | 0.100 | pass |
| AC2 speed bias | enclosure | 2+5@2000 | 0.6 | 0.007 | 0.100 | pass |
| AC1 spread | enclosure | 2+5@2000 | 0.7 | 0.007 | 0.250 | pass |
| AC2 centre bias | enclosure | 2+5@2000 | 0.7 | 0.004 | 0.100 | pass |
| AC2 speed bias | enclosure | 2+5@2000 | 0.7 | 0.006 | 0.100 | pass |
| AC3 fixture (FX-1) | enclosure | any | 0.5 | 0.189 | 0.321 | pass |
| AC3 fixture (FX-1) | enclosure | any | 0.6 | 0.208 | 0.273 | pass |
| AC3 fixture (FX-1) | enclosure | any | 0.7 | 0.216 | 0.239 | pass |
| AC5 ball at rest | enclosure | 2+6@1750 | 0.5 | 0.048 | 0.239 | pass |
| AC5 ball at rest | enclosure | 2+6@1750 | 0.6 | 0.025 | 0.239 | pass |
| AC5 ball at rest | enclosure | 2+6@1750 | 0.7 | 0.003 | 0.239 | pass |
| AC5 ball at rest | enclosure | 2+5@2000 | 0.5 | 0.006 | 0.239 | pass |
| AC5 ball at rest | enclosure | 2+5@2000 | 0.6 | 0.037 | 0.239 | pass |
| AC5 ball at rest | enclosure | 2+5@2000 | 0.7 | 0.005 | 0.239 | pass |

## Moving ball images of the two patterns: centre error of the first detector (AC1, AC2)

File: `detector_centres.csv`.

The images of step_pattern_rendered (the same seeds, b250-toed, 16 shots of each shot class, the lens blur and the noise). strobe: centre (the study, 0.05 m above the centre of the baseline) or enclosure (0.10 m below it). estimator: detector (flopshot.analysis.detect.ClassicDetector on the full frame) or reference (the reference estimator of the study on the same images; with the strobe centre it gives table pattern_rendered_centres again). images: the ball images fully in the view. found: the images with a result (detector: an observation less than half a radius from the true centre). refined: the results of the shading refinement (step 6a). spread: the pooled standard deviation of the x and y errors about the mean of each camera and shot class (AC1). bias_x, bias_y: the mean error of each camera (AC2). rms: the RMS of the x and y errors (bias and spread together). max_abs: the largest x or y error.

| strobe | plan | distance_m | estimator | images | found | refined | spread_px | bias_x_a_px | bias_x_b_px | bias_y_a_px | bias_y_b_px | bias_r_px | rms_px | max_abs_px |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| centre | 2+6@1750 | 0.5 | detector | 309 | 309 | 309 | 0.013 | -0.010 | 0.024 | -0.000 | 0.001 | 0.017 | 0.018 | 0.077 |
| centre | 2+6@1750 | 0.5 | reference | 309 | 309 | 0 | 0.321 | 1.384 | -1.366 | -0.469 | -0.220 | -1.164 | 1.058 | 3.149 |
| centre | 2+6@1750 | 0.6 | detector | 328 | 328 | 328 | 0.010 | 0.000 | 0.013 | -0.002 | -0.000 | 0.010 | 0.012 | 0.052 |
| centre | 2+6@1750 | 0.6 | reference | 328 | 328 | 0 | 0.211 | 0.964 | -0.993 | -0.351 | -0.230 | -0.919 | 0.756 | 2.937 |
| centre | 2+6@1750 | 0.7 | detector | 356 | 356 | 356 | 0.009 | 0.002 | 0.006 | -0.004 | -0.001 | 0.008 | 0.010 | 0.034 |
| centre | 2+6@1750 | 0.7 | reference | 356 | 356 | 0 | 0.252 | 0.807 | -0.807 | -0.289 | -0.196 | -0.818 | 0.654 | 2.818 |
| centre | 2+5@2000 | 0.5 | detector | 258 | 258 | 258 | 0.013 | -0.005 | 0.021 | -0.002 | -0.001 | 0.014 | 0.017 | 0.071 |
| centre | 2+5@2000 | 0.5 | reference | 258 | 258 | 0 | 0.256 | 1.327 | -1.292 | -0.476 | -0.258 | -1.141 | 0.999 | 2.959 |
| centre | 2+5@2000 | 0.6 | detector | 279 | 279 | 279 | 0.010 | 0.003 | 0.010 | -0.004 | -0.002 | 0.008 | 0.011 | 0.041 |
| centre | 2+5@2000 | 0.6 | reference | 279 | 279 | 0 | 0.212 | 0.967 | -0.984 | -0.352 | -0.246 | -0.921 | 0.756 | 2.902 |
| centre | 2+5@2000 | 0.7 | detector | 302 | 302 | 302 | 0.009 | 0.004 | 0.005 | -0.003 | -0.001 | 0.008 | 0.010 | 0.039 |
| centre | 2+5@2000 | 0.7 | reference | 302 | 302 | 0 | 0.214 | 0.807 | -0.761 | -0.288 | -0.202 | -0.806 | 0.625 | 2.429 |
| enclosure | 2+6@1750 | 0.5 | detector | 309 | 309 | 309 | 0.008 | -0.003 | 0.014 | -0.009 | -0.010 | 0.021 | 0.014 | 0.051 |
| enclosure | 2+6@1750 | 0.5 | reference | 309 | 309 | 0 | 0.403 | 1.166 | -1.492 | 0.466 | 0.842 | -1.234 | 1.137 | 3.423 |
| enclosure | 2+6@1750 | 0.6 | detector | 328 | 328 | 328 | 0.007 | 0.001 | 0.007 | -0.005 | -0.004 | 0.015 | 0.009 | 0.035 |
| enclosure | 2+6@1750 | 0.6 | reference | 328 | 328 | 0 | 0.269 | 0.784 | -1.011 | 0.375 | 0.588 | -0.934 | 0.776 | 2.747 |
| enclosure | 2+6@1750 | 0.7 | detector | 356 | 356 | 356 | 0.007 | 0.002 | 0.004 | -0.003 | -0.001 | 0.012 | 0.008 | 0.037 |
| enclosure | 2+6@1750 | 0.7 | reference | 356 | 356 | 0 | 0.310 | 0.489 | -0.769 | 0.151 | 0.427 | -0.717 | 0.596 | 2.978 |
| enclosure | 2+5@2000 | 0.5 | detector | 258 | 258 | 258 | 0.009 | -0.003 | 0.016 | -0.009 | -0.011 | 0.021 | 0.014 | 0.053 |
| enclosure | 2+5@2000 | 0.5 | reference | 258 | 258 | 0 | 0.323 | 1.141 | -1.408 | 0.536 | 0.844 | -1.219 | 1.085 | 3.535 |
| enclosure | 2+5@2000 | 0.6 | detector | 279 | 279 | 279 | 0.007 | -0.000 | 0.008 | -0.006 | -0.005 | 0.015 | 0.009 | 0.033 |
| enclosure | 2+5@2000 | 0.6 | reference | 279 | 279 | 0 | 0.260 | 0.786 | -0.982 | 0.386 | 0.590 | -0.929 | 0.766 | 2.977 |
| enclosure | 2+5@2000 | 0.7 | detector | 302 | 302 | 302 | 0.007 | 0.001 | 0.004 | -0.003 | -0.001 | 0.013 | 0.008 | 0.025 |
| enclosure | 2+5@2000 | 0.7 | reference | 302 | 302 | 0 | 0.251 | 0.504 | -0.705 | 0.170 | 0.413 | -0.710 | 0.547 | 2.286 |

## Rendered shots of the two patterns: shot values from the first detector (AC2)

File: `detector_e2e.csv`.

As table pattern_rendered_e2e, with the centres of the detector: the correction of the sphere image, the triangulation and the fit of the study (stereo), no calibration terms. mean_used: the images in the two cameras that the fit used (a flash is used if the detector found its image in the two cameras).

| strobe | plan | distance_m | shot_class | shots | mean_used | speed_mean_pct | speed_p95_pct | vla_p95_deg | hla_mean_deg | hla_p95_deg |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| centre | 2+6@1750 | 0.5 | driver | 16 | 3.6 | 0.010 | 0.016 | 0.003 | 0.007 | 0.015 |
| centre | 2+6@1750 | 0.5 | short_iron | 16 | 6.0 | 0.009 | 0.011 | 0.002 | 0.007 | 0.011 |
| centre | 2+6@1750 | 0.6 | driver | 16 | 4.0 | 0.007 | 0.012 | 0.003 | 0.003 | 0.008 |
| centre | 2+6@1750 | 0.6 | short_iron | 16 | 6.0 | 0.004 | 0.006 | 0.002 | 0.003 | 0.007 |
| centre | 2+6@1750 | 0.7 | driver | 16 | 4.7 | 0.006 | 0.010 | 0.002 | 0.002 | 0.006 |
| centre | 2+6@1750 | 0.7 | short_iron | 16 | 6.0 | 0.002 | 0.003 | 0.002 | 0.003 | 0.007 |
| centre | 2+5@2000 | 0.5 | driver | 16 | 3.1 | 0.010 | 0.018 | 0.003 | 0.001 | 0.012 |
| centre | 2+5@2000 | 0.5 | short_iron | 16 | 5.0 | 0.007 | 0.009 | 0.003 | 0.003 | 0.007 |
| centre | 2+5@2000 | 0.6 | driver | 16 | 3.5 | 0.005 | 0.011 | 0.003 | -0.001 | 0.007 |
| centre | 2+5@2000 | 0.6 | short_iron | 16 | 5.0 | 0.003 | 0.005 | 0.002 | 0.002 | 0.005 |
| centre | 2+5@2000 | 0.7 | driver | 16 | 4.0 | 0.005 | 0.009 | 0.002 | -0.001 | 0.008 |
| centre | 2+5@2000 | 0.7 | short_iron | 16 | 5.0 | 0.001 | 0.004 | 0.003 | 0.000 | 0.008 |
| enclosure | 2+6@1750 | 0.5 | driver | 16 | 3.6 | 0.008 | 0.011 | 0.001 | 0.005 | 0.009 |
| enclosure | 2+6@1750 | 0.5 | short_iron | 16 | 6.0 | 0.008 | 0.010 | 0.001 | 0.003 | 0.006 |
| enclosure | 2+6@1750 | 0.6 | driver | 16 | 4.0 | 0.007 | 0.011 | 0.001 | 0.000 | 0.004 |
| enclosure | 2+6@1750 | 0.6 | short_iron | 16 | 6.0 | 0.005 | 0.006 | 0.001 | 0.001 | 0.004 |
| enclosure | 2+6@1750 | 0.7 | driver | 16 | 4.7 | 0.006 | 0.009 | 0.001 | 0.000 | 0.005 |
| enclosure | 2+6@1750 | 0.7 | short_iron | 16 | 6.0 | 0.003 | 0.004 | 0.001 | -0.000 | 0.003 |
| enclosure | 2+5@2000 | 0.5 | driver | 16 | 3.1 | 0.009 | 0.013 | 0.002 | 0.001 | 0.008 |
| enclosure | 2+5@2000 | 0.5 | short_iron | 16 | 5.0 | 0.006 | 0.009 | 0.001 | 0.001 | 0.003 |
| enclosure | 2+5@2000 | 0.6 | driver | 16 | 3.5 | 0.007 | 0.011 | 0.002 | 0.001 | 0.006 |
| enclosure | 2+5@2000 | 0.6 | short_iron | 16 | 5.0 | 0.005 | 0.006 | 0.001 | 0.000 | 0.003 |
| enclosure | 2+5@2000 | 0.7 | driver | 16 | 4.0 | 0.006 | 0.009 | 0.001 | 0.000 | 0.005 |
| enclosure | 2+5@2000 | 0.7 | short_iron | 16 | 5.0 | 0.003 | 0.005 | 0.001 | -0.000 | 0.007 |

## Rendered fixture balls: centre error of the first detector (AC3)

File: `detector_fixture.csv`.

The images of step_fixture (the same seeds, 3 placements, calibration frames with one flash of the shot width; the frames do not depend on the flash pattern). The detector gets the mean of the frames rounded to 8 bits, and the full frame: it has no rule for the sector of the seat. As table fixture_rendered: the centre after the correction of the sphere image minus the image of the true centre. rms_total: sqrt(mean(dx^2 + dy^2) / 2), the value that requirement FX-1 limits. fx1: FX-1 at this distance (the method of table fixture_fx1, the placement of this distance): 0.321 px at 0.5 m, 0.273 px at 0.6 m, 0.239 px at 0.7 m. This column is different from the column fx1_px of table fixture_rendered, which gives the value of 0.7 m (0.239 px) on each row. aim_err, level_err, scale_err: through the linear fit of the fixture solver (AC4, for information; the fixture solver does not exist).

| strobe | distance_m | frames | balls | found | refined | bias_x_px | bias_y_px | std_x_px | std_y_px | rms_total_px | max_abs_px | bias_r_px | fx1_px | aim_err_deg | level_err_deg | scale_err_pct |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| centre | 0.5 | 1 | 24 | 24 | 24 | -0.012 | -0.069 | 0.092 | 0.028 | 0.083 | 0.137 | -0.088 | 0.321 | 0.005 | 0.011 | -0.019 |
| centre | 0.5 | 8 | 24 | 24 | 24 | -0.010 | -0.061 | 0.080 | 0.019 | 0.072 | 0.120 | -0.078 | 0.321 | 0.006 | 0.007 | -0.017 |
| centre | 0.6 | 1 | 24 | 24 | 24 | -0.012 | -0.092 | 0.097 | 0.029 | 0.096 | 0.159 | -0.101 | 0.273 | 0.013 | 0.009 | -0.032 |
| centre | 0.6 | 8 | 24 | 24 | 24 | -0.003 | -0.093 | 0.097 | 0.024 | 0.095 | 0.146 | -0.103 | 0.273 | 0.010 | 0.011 | -0.032 |
| centre | 0.7 | 1 | 24 | 24 | 24 | 0.000 | -0.126 | 0.110 | 0.027 | 0.118 | 0.173 | -0.122 | 0.239 | 0.016 | 0.020 | -0.052 |
| centre | 0.7 | 8 | 24 | 24 | 24 | -0.006 | -0.125 | 0.107 | 0.029 | 0.117 | 0.188 | -0.121 | 0.239 | 0.016 | 0.025 | -0.051 |
| enclosure | 0.5 | 1 | 24 | 24 | 24 | 0.014 | -0.148 | 0.258 | 0.072 | 0.213 | 0.501 | -0.192 | 0.321 | 0.035 | 0.056 | -0.063 |
| enclosure | 0.5 | 8 | 24 | 24 | 24 | 0.004 | -0.142 | 0.222 | 0.065 | 0.189 | 0.294 | -0.167 | 0.321 | 0.013 | 0.049 | -0.055 |
| enclosure | 0.6 | 1 | 24 | 24 | 24 | 0.006 | -0.202 | 0.230 | 0.065 | 0.219 | 0.511 | -0.171 | 0.273 | 0.038 | 0.068 | -0.083 |
| enclosure | 0.6 | 8 | 24 | 24 | 24 | -0.004 | -0.199 | 0.212 | 0.063 | 0.208 | 0.301 | -0.162 | 0.273 | 0.011 | 0.056 | -0.077 |
| enclosure | 0.7 | 1 | 24 | 24 | 24 | 0.003 | -0.237 | 0.189 | 0.056 | 0.216 | 0.359 | -0.146 | 0.239 | 0.018 | 0.048 | -0.078 |
| enclosure | 0.7 | 8 | 24 | 24 | 24 | 0.004 | -0.233 | 0.193 | 0.060 | 0.216 | 0.345 | -0.147 | 0.239 | 0.029 | 0.051 | -0.090 |

## Ball at rest with the tee and the mat: the first detector (AC5)

File: `detector_rest.csv`.

The frames of step_rest (the same seeds for the plan 2+6@1750; one driver shot, 60 m/s, VLA 12 degrees, the first image after the impact 0.75 dt after it, the ball, the tee and the mat, the lens blur and the noise). found: the part of the frames with a result. saturated_fraction: the part of the pixels inside the true circle at 255. dx, dy, dr: the mean error of the frames with a result. rms: the RMS of the x and y errors of these frames. reference: the reference estimator with all radial lines (as table rest_centre, tee_sector_excluded no).

| strobe | plan | distance_m | camera | estimator | frames | found | refined | merged | saturated_fraction | dx_px | dy_px | dr_px | rms_px |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| centre | 2+6@1750 | 0.5 | a | detector | 4 | 1.00 | 4 | 0 | 0.61 | 0.142 | -0.074 | -0.171 | 0.118 |
| centre | 2+6@1750 | 0.5 | a | reference | 4 | 0.00 | 0 | 0 | 0.61 | - | - | - | - |
| centre | 2+6@1750 | 0.5 | b | detector | 4 | 1.00 | 4 | 0 | 0.61 | -0.067 | -0.059 | -0.102 | 0.068 |
| centre | 2+6@1750 | 0.5 | b | reference | 4 | 0.00 | 0 | 0 | 0.61 | - | - | - | - |
| centre | 2+6@1750 | 0.6 | a | detector | 4 | 1.00 | 4 | 0 | 0.22 | 0.024 | -0.019 | -0.035 | 0.024 |
| centre | 2+6@1750 | 0.6 | a | reference | 4 | 1.00 | 0 | 0 | 0.22 | 1.082 | -0.128 | -0.633 | 0.771 |
| centre | 2+6@1750 | 0.6 | b | detector | 4 | 1.00 | 4 | 0 | 0.21 | -0.008 | -0.021 | -0.022 | 0.016 |
| centre | 2+6@1750 | 0.6 | b | reference | 4 | 1.00 | 0 | 0 | 0.21 | -0.355 | 0.755 | -0.171 | 0.590 |
| centre | 2+6@1750 | 0.7 | a | detector | 4 | 1.00 | 4 | 0 | 0.00 | 0.030 | -0.022 | -0.034 | 0.026 |
| centre | 2+6@1750 | 0.7 | a | reference | 4 | 1.00 | 0 | 0 | 0.00 | 0.868 | 0.226 | -0.401 | 0.635 |
| centre | 2+6@1750 | 0.7 | b | detector | 4 | 1.00 | 4 | 0 | 0.00 | -0.017 | -0.024 | -0.023 | 0.022 |
| centre | 2+6@1750 | 0.7 | b | reference | 4 | 1.00 | 0 | 0 | 0.00 | -0.354 | 0.635 | -0.241 | 0.515 |
| centre | 2+5@2000 | 0.5 | a | detector | 4 | 1.00 | 4 | 0 | 0.60 | 0.121 | -0.063 | -0.145 | 0.101 |
| centre | 2+5@2000 | 0.5 | a | reference | 4 | 0.00 | 0 | 0 | 0.60 | - | - | - | - |
| centre | 2+5@2000 | 0.5 | b | detector | 4 | 1.00 | 4 | 0 | 0.60 | -0.073 | -0.060 | -0.106 | 0.072 |
| centre | 2+5@2000 | 0.5 | b | reference | 4 | 0.00 | 0 | 0 | 0.60 | - | - | - | - |
| centre | 2+5@2000 | 0.6 | a | detector | 4 | 1.00 | 4 | 0 | 0.21 | 0.018 | -0.017 | -0.027 | 0.018 |
| centre | 2+5@2000 | 0.6 | a | reference | 4 | 1.00 | 0 | 0 | 0.21 | 1.094 | -0.080 | -0.621 | 0.776 |
| centre | 2+5@2000 | 0.6 | b | detector | 4 | 1.00 | 4 | 0 | 0.20 | -0.017 | -0.025 | -0.030 | 0.022 |
| centre | 2+5@2000 | 0.6 | b | reference | 4 | 1.00 | 0 | 0 | 0.20 | -0.385 | 0.737 | -0.196 | 0.589 |
| centre | 2+5@2000 | 0.7 | a | detector | 4 | 1.00 | 4 | 0 | 0.00 | 0.028 | -0.019 | -0.029 | 0.025 |
| centre | 2+5@2000 | 0.7 | a | reference | 4 | 1.00 | 0 | 0 | 0.00 | 0.849 | 0.247 | -0.387 | 0.625 |
| centre | 2+5@2000 | 0.7 | b | detector | 4 | 1.00 | 4 | 0 | 0.00 | -0.015 | -0.016 | -0.020 | 0.017 |
| centre | 2+5@2000 | 0.7 | b | reference | 4 | 1.00 | 0 | 0 | 0.00 | -0.330 | 0.621 | -0.233 | 0.499 |
| enclosure | 2+6@1750 | 0.5 | a | detector | 4 | 1.00 | 4 | 0 | 0.55 | 0.007 | 0.007 | -0.004 | 0.017 |
| enclosure | 2+6@1750 | 0.5 | a | reference | 4 | 1.00 | 0 | 0 | 0.55 | 0.263 | -0.323 | -0.310 | 0.295 |
| enclosure | 2+6@1750 | 0.5 | b | detector | 4 | 1.00 | 4 | 0 | 0.55 | -0.022 | 0.017 | -0.024 | 0.048 |
| enclosure | 2+6@1750 | 0.5 | b | reference | 4 | 1.00 | 0 | 0 | 0.55 | -1.613 | 1.161 | -1.130 | 1.406 |
| enclosure | 2+6@1750 | 0.6 | a | detector | 4 | 1.00 | 4 | 0 | 0.13 | 0.014 | 0.011 | -0.015 | 0.025 |
| enclosure | 2+6@1750 | 0.6 | a | reference | 4 | 1.00 | 0 | 0 | 0.13 | 0.447 | -0.003 | -0.430 | 0.317 |
| enclosure | 2+6@1750 | 0.6 | b | detector | 4 | 1.00 | 4 | 0 | 0.13 | -0.000 | 0.002 | 0.007 | 0.002 |
| enclosure | 2+6@1750 | 0.6 | b | reference | 4 | 1.00 | 0 | 0 | 0.13 | -0.920 | 1.024 | -0.759 | 0.974 |
| enclosure | 2+6@1750 | 0.7 | a | detector | 4 | 1.00 | 4 | 0 | 0.00 | 0.001 | 0.001 | 0.007 | 0.003 |
| enclosure | 2+6@1750 | 0.7 | a | reference | 4 | 1.00 | 0 | 0 | 0.00 | 0.577 | 0.540 | -0.487 | 0.559 |
| enclosure | 2+6@1750 | 0.7 | b | detector | 4 | 1.00 | 4 | 0 | 0.00 | -0.002 | 0.000 | 0.007 | 0.002 |
| enclosure | 2+6@1750 | 0.7 | b | reference | 4 | 1.00 | 0 | 0 | 0.00 | -0.626 | 0.943 | -0.576 | 0.801 |
| enclosure | 2+5@2000 | 0.5 | a | detector | 4 | 1.00 | 4 | 0 | 0.55 | -0.002 | 0.004 | 0.004 | 0.004 |
| enclosure | 2+5@2000 | 0.5 | a | reference | 4 | 1.00 | 0 | 0 | 0.55 | 0.281 | -0.309 | -0.335 | 0.296 |
| enclosure | 2+5@2000 | 0.5 | b | detector | 4 | 1.00 | 4 | 0 | 0.55 | 0.007 | -0.002 | 0.011 | 0.006 |
| enclosure | 2+5@2000 | 0.5 | b | reference | 4 | 1.00 | 0 | 0 | 0.55 | -1.592 | 1.162 | -1.112 | 1.394 |
| enclosure | 2+5@2000 | 0.6 | a | detector | 4 | 1.00 | 4 | 0 | 0.13 | 0.036 | 0.027 | -0.041 | 0.037 |
| enclosure | 2+5@2000 | 0.6 | a | reference | 4 | 1.00 | 0 | 0 | 0.13 | 0.494 | 0.030 | -0.460 | 0.352 |
| enclosure | 2+5@2000 | 0.6 | b | detector | 4 | 1.00 | 4 | 0 | 0.13 | -0.002 | 0.003 | 0.003 | 0.003 |
| enclosure | 2+5@2000 | 0.6 | b | reference | 4 | 1.00 | 0 | 0 | 0.13 | -0.939 | 1.015 | -0.780 | 0.978 |
| enclosure | 2+5@2000 | 0.7 | a | detector | 4 | 1.00 | 4 | 0 | 0.00 | -0.002 | -0.001 | 0.011 | 0.003 |
| enclosure | 2+5@2000 | 0.7 | a | reference | 4 | 1.00 | 0 | 0 | 0.00 | 0.575 | 0.543 | -0.521 | 0.560 |
| enclosure | 2+5@2000 | 0.7 | b | detector | 4 | 1.00 | 4 | 0 | 0.00 | -0.000 | 0.002 | 0.005 | 0.005 |
| enclosure | 2+5@2000 | 0.7 | b | reference | 4 | 1.00 | 0 | 0 | 0.00 | -0.628 | 0.943 | -0.580 | 0.801 |

## Time of the detector on the frames of the three steps

File: `detector_time.csv`.

Time of ClassicDetector.detect only (one process, one processor core).

| strobe | step | frames | detector_s | per_frame_s |
| --- | --- | --- | --- | --- |
| centre | pattern_rendered | 384 | 737 | 1.92 |
| enclosure | pattern_rendered | 384 | 648 | 1.69 |
