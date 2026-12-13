# Vision 4 benchmark: ball speed and launch angles

This document is the error report of task V4-T7 (issue #89). A command makes it: do not edit it by hand. To make it again, run the command of section 1 (vision-design.md section 12.5.2, `software/host/README.md`). The data tables are in [`vision-benchmark-vision-4/`](vision-benchmark-vision-4/): `shots.csv` (one row for each shot), `cells.csv` (the table of section 2) and `run.json` (the run).

Limit: synthetic shot data proves the calculations only. The images and the truth come from a model. A real ball that moves has no second source at this time. A real camera, a real strobe and a real time error can give errors that this report does not show (vision plan, section 7).

## 1. The run

| Item | Value |
| --- | --- |
| Part | `full`: The full run: all the shots of the sets of full swings and of the difficult sets, full size. |
| Versions | analysis 0.6.0, settings 0.8.0, detector classic 1.5.0 (3000 shots) |
| Commit | `ac31bb4b08ecab7e777fd655a0db39480fe3bfc7` |
| Date (UTC) | 2026-12-13T20:06:33Z |
| Profiles | `study`, `study-7` |
| Distances | 0.5 m, 0.7 m |
| Image size | 1280 x 800 |
| Shots | 3000 |
| Sessions | 36 of 36 |
| Sets and seeds (set seed, session seeds) | `difficult-glare` 72105 (sessions 721051000, 721051200, 721052000, 721052200); `difficult-out` 72107 (sessions 721071000, 721071200, 721072000, 721072200); `difficult-round` 72106 (sessions 721061000, 721061200, 721062000, 721062200); `full-driver` 72001 (sessions 720011000, 720011200, 720012000, 720012200); `full-hybrids` 72003 (sessions 720031000, 720031200, 720032000, 720032200); `full-irons` 72004 (sessions 720041000, 720041200, 720042000, 720042200); `full-wedges` 72005 (sessions 720051000, 720051200, 720052000, 720052200); `full-woods` 72002 (sessions 720021000, 720021200, 720022000, 720022200); `tee-offset` 72102 (sessions 721021000, 721021200, 721022000, 721022200) |
| Time | 3150 s on 3 processes (analysis 9248 s; render 23891 s, of which 0 s in this run (the other sessions were made by an earlier run: the time is from the index of the work folder); the analysis and the render are sums of the processes) |
| Platform | Windows AMD64, Python 3.13.18 |
| Command | `flopshot-benchmark-v4 run --part full --profile study,study-7 --distance 0.5,0.7 --jobs 3 (the sessions of the earlier run, without a new render)` |

## 2. Result against the targets

The targets (vision-plan.md section 5, Vision 4): ball speed error less than 1 %, VLA and HLA errors less than 0.5°, for 95 of 100 shots, at 0.5 m and at 0.7 m. A result from one camera only does not count.

- Reading (a): the result comes from the two cameras and the three errors are less than the limits, whatever the status of the values.
- Reading (b): reading (a), and the three values have the status `measured`. This is the rule of the targets of the benchmark (shot record format, sections 12.4 and 12.8) and of the "Complete when".
- Required: the rule "95 of 100" applied to the number of shots of the row.
- Measured outside: shots with a `measured` value from the two cameras outside its limit (must be 0).
- Speed z: the `measured` ball speeds from the two cameras, error / uncertainty (value minus truth, divided by the uncertainty): their number, the RMS, and the number above 3 in absolute value. An honest uncertainty gives an RMS of 1 or less and few above 3.
- Complete when: "yes" for the sets of full swings; the difficult sets are reported only.

**Result:** reading (b) obeys "95 of 100" in 14 of 24 rows of the "Complete when" (reading (a): 24 of 24). Shots with a `measured` value outside its limit: 0. `measured` ball speeds with |error / uncertainty| above 3: 0 of 2869.

| Profile | D | Set | Shots | Two cameras | One camera | No result | (a) all three | (b) all three | (b) speed / VLA / HLA | Measured outside | Speed z: n / RMS / > 3 | Required | (a) | (b) | Complete when |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | 0.5 m | `full-driver` | 100 | 100 | 0 | 0 | 100 | 95 | 95 / 95 / 95 | 0 | 95 / 0.10 / 0 | 95 | pass | pass | yes |
| `study` | 0.5 m | `full-woods` | 100 | 100 | 0 | 0 | 100 | 94 | 94 / 94 / 94 | 0 | 94 / 0.08 / 0 | 95 | pass | fail | yes |
| `study` | 0.5 m | `full-hybrids` | 100 | 100 | 0 | 0 | 100 | 93 | 93 / 93 / 93 | 0 | 93 / 0.05 / 0 | 95 | pass | fail | yes |
| `study` | 0.5 m | `full-irons` | 100 | 100 | 0 | 0 | 100 | 94 | 94 / 94 / 94 | 0 | 94 / 0.06 / 0 | 95 | pass | fail | yes |
| `study` | 0.5 m | `full-wedges` | 100 | 99 | 1 | 0 | 99 | 95 | 95 / 95 / 95 | 0 | 95 / 0.07 / 0 | 95 | pass | pass | yes |
| `study` | 0.5 m | `tee-offset` | 100 | 98 | 0 | 2 | 98 | 96 | 97 / 97 / 96 | 0 | 97 / 0.09 / 0 | 95 | pass | pass | yes |
| `study` | 0.5 m | `difficult-glare` | 50 | 49 | 1 | 0 | 49 | 44 | 48 / 48 / 44 | 0 | 48 / 0.19 / 0 | 48 | pass | fail | no |
| `study` | 0.5 m | `difficult-round` | 50 | 46 | 3 | 1 | 46 | 39 | 44 / 44 / 39 | 0 | 44 / 0.19 / 0 | 48 | fail | fail | no |
| `study` | 0.5 m | `difficult-out` | 50 | 50 | 0 | 0 | 50 | 47 | 47 / 47 / 47 | 0 | 47 / 0.05 / 0 | 48 | pass | fail | no |
| `study` | 0.5 m | **all full swings** | 600 | 597 | 1 | 2 | 597 | 567 | 568 / 568 / 567 | 0 | 568 / 0.08 / 0 | 570 | pass | fail | yes |
| `study` | 0.7 m | `full-driver` | 100 | 100 | 0 | 0 | 100 | 95 | 95 / 95 / 95 | 0 | 95 / 0.06 / 0 | 95 | pass | pass | yes |
| `study` | 0.7 m | `full-woods` | 100 | 100 | 0 | 0 | 100 | 96 | 96 / 96 / 96 | 0 | 96 / 0.05 / 0 | 95 | pass | pass | yes |
| `study` | 0.7 m | `full-hybrids` | 100 | 100 | 0 | 0 | 100 | 99 | 99 / 99 / 99 | 0 | 99 / 0.04 / 0 | 95 | pass | pass | yes |
| `study` | 0.7 m | `full-irons` | 100 | 100 | 0 | 0 | 100 | 97 | 97 / 97 / 97 | 0 | 97 / 0.04 / 0 | 95 | pass | pass | yes |
| `study` | 0.7 m | `full-wedges` | 100 | 98 | 2 | 0 | 98 | 78 | 98 / 98 / 78 | 0 | 98 / 0.21 / 0 | 95 | pass | fail | yes |
| `study` | 0.7 m | `tee-offset` | 100 | 99 | 1 | 0 | 99 | 93 | 99 / 99 / 93 | 0 | 99 / 0.05 / 0 | 95 | pass | fail | yes |
| `study` | 0.7 m | `difficult-glare` | 50 | 49 | 1 | 0 | 49 | 38 | 49 / 49 / 38 | 0 | 49 / 0.18 / 0 | 48 | pass | fail | no |
| `study` | 0.7 m | `difficult-round` | 50 | 47 | 3 | 0 | 47 | 38 | 45 / 45 / 38 | 0 | 45 / 0.19 / 0 | 48 | fail | fail | no |
| `study` | 0.7 m | `difficult-out` | 50 | 50 | 0 | 0 | 50 | 48 | 48 / 48 / 48 | 0 | 48 / 0.03 / 0 | 48 | pass | pass | no |
| `study` | 0.7 m | **all full swings** | 600 | 597 | 3 | 0 | 597 | 558 | 584 / 584 / 558 | 0 | 584 / 0.10 / 0 | 570 | pass | fail | yes |
| `study-7` | 0.5 m | `full-driver` | 100 | 100 | 0 | 0 | 98 | 89 | 89 / 89 / 89 | 0 | 89 / 0.12 / 0 | 95 | pass | fail | yes |
| `study-7` | 0.5 m | `full-woods` | 100 | 100 | 0 | 0 | 100 | 98 | 98 / 98 / 98 | 0 | 98 / 0.08 / 0 | 95 | pass | pass | yes |
| `study-7` | 0.5 m | `full-hybrids` | 100 | 100 | 0 | 0 | 100 | 97 | 97 / 97 / 97 | 0 | 97 / 0.06 / 0 | 95 | pass | pass | yes |
| `study-7` | 0.5 m | `full-irons` | 100 | 100 | 0 | 0 | 100 | 97 | 97 / 97 / 97 | 0 | 97 / 0.07 / 0 | 95 | pass | pass | yes |
| `study-7` | 0.5 m | `full-wedges` | 100 | 100 | 0 | 0 | 100 | 97 | 99 / 99 / 97 | 0 | 99 / 0.07 / 0 | 95 | pass | pass | yes |
| `study-7` | 0.5 m | `tee-offset` | 100 | 100 | 0 | 0 | 100 | 95 | 95 / 95 / 95 | 0 | 95 / 0.07 / 0 | 95 | pass | pass | yes |
| `study-7` | 0.5 m | `difficult-glare` | 50 | 50 | 0 | 0 | 50 | 46 | 49 / 49 / 46 | 0 | 49 / 0.17 / 0 | 48 | pass | fail | no |
| `study-7` | 0.5 m | `difficult-round` | 50 | 49 | 1 | 0 | 47 | 36 | 45 / 45 / 36 | 0 | 45 / 0.11 / 0 | 48 | fail | fail | no |
| `study-7` | 0.5 m | `difficult-out` | 50 | 50 | 0 | 0 | 50 | 45 | 45 / 45 / 45 | 0 | 45 / 0.05 / 0 | 48 | pass | fail | no |
| `study-7` | 0.5 m | **all full swings** | 600 | 600 | 0 | 0 | 598 | 573 | 575 / 575 / 573 | 0 | 575 / 0.08 / 0 | 570 | pass | pass | yes |
| `study-7` | 0.7 m | `full-driver` | 100 | 100 | 0 | 0 | 100 | 92 | 92 / 92 / 92 | 0 | 92 / 0.06 / 0 | 95 | pass | fail | yes |
| `study-7` | 0.7 m | `full-woods` | 100 | 100 | 0 | 0 | 100 | 97 | 97 / 97 / 97 | 0 | 97 / 0.05 / 0 | 95 | pass | pass | yes |
| `study-7` | 0.7 m | `full-hybrids` | 100 | 100 | 0 | 0 | 100 | 98 | 98 / 98 / 98 | 0 | 98 / 0.05 / 0 | 95 | pass | pass | yes |
| `study-7` | 0.7 m | `full-irons` | 100 | 100 | 0 | 0 | 100 | 94 | 96 / 96 / 94 | 0 | 96 / 0.05 / 0 | 95 | pass | fail | yes |
| `study-7` | 0.7 m | `full-wedges` | 100 | 100 | 0 | 0 | 100 | 61 | 100 / 100 / 61 | 0 | 100 / 0.12 / 0 | 95 | pass | fail | yes |
| `study-7` | 0.7 m | `tee-offset` | 100 | 100 | 0 | 0 | 100 | 86 | 97 / 97 / 86 | 0 | 97 / 0.05 / 0 | 95 | pass | fail | yes |
| `study-7` | 0.7 m | `difficult-glare` | 50 | 50 | 0 | 0 | 50 | 35 | 49 / 49 / 35 | 0 | 49 / 0.17 / 0 | 48 | pass | fail | no |
| `study-7` | 0.7 m | `difficult-round` | 50 | 50 | 0 | 0 | 50 | 35 | 47 / 47 / 35 | 0 | 47 / 0.19 / 0 | 48 | pass | fail | no |
| `study-7` | 0.7 m | `difficult-out` | 50 | 50 | 0 | 0 | 50 | 46 | 46 / 46 / 46 | 0 | 46 / 0.04 / 0 | 48 | pass | fail | no |
| `study-7` | 0.7 m | **all full swings** | 600 | 600 | 0 | 0 | 600 | 528 | 580 / 580 / 528 | 0 | 580 / 0.07 / 0 | 570 | pass | fail | yes |

## 3. Status and errors of each value

The sets of full swings together. The status counts are of all the shots. The errors are of the values with a number from the two cameras (any status): speed in percent, VLA and HLA in degrees. "Measured, max": the largest error of a `measured` value. "Measured, one camera": `measured` values of a result from one camera (they do not count).

| Profile | D | Value | Measured | Estimated | None | Measured, one camera | RMS | 95th percentile | Max | Measured, max | Limit |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | 0.5 m | speed | 568 | 30 | 2 | 0 | 0.014 | 0.025 | 0.092 | 0.048 | 1 % |
| `study` | 0.5 m | VLA | 568 | 30 | 2 | 0 | 0.010 | 0.008 | 0.079 | 0.079 | 0.5° |
| `study` | 0.5 m | HLA | 567 | 31 | 2 | 0 | 0.019 | 0.029 | 0.132 | 0.132 | 0.5° |
| `study` | 0.7 m | speed | 584 | 16 | 0 | 0 | 0.016 | 0.014 | 0.189 | 0.189 | 1 % |
| `study` | 0.7 m | VLA | 584 | 16 | 0 | 0 | 0.011 | 0.004 | 0.122 | 0.122 | 0.5° |
| `study` | 0.7 m | HLA | 558 | 42 | 0 | 0 | 0.022 | 0.023 | 0.353 | 0.084 | 0.5° |
| `study-7` | 0.5 m | speed | 575 | 23 | 2 | 0 | 0.013 | 0.024 | 0.097 | 0.054 | 1 % |
| `study-7` | 0.5 m | VLA | 575 | 23 | 2 | 0 | 0.008 | 0.005 | 0.102 | 0.102 | 0.5° |
| `study-7` | 0.5 m | HLA | 573 | 25 | 2 | 0 | 0.021 | 0.026 | 0.245 | 0.104 | 0.5° |
| `study-7` | 0.7 m | speed | 580 | 20 | 0 | 0 | 0.016 | 0.016 | 0.127 | 0.127 | 1 % |
| `study-7` | 0.7 m | VLA | 580 | 20 | 0 | 0 | 0.008 | 0.004 | 0.135 | 0.135 | 0.5° |
| `study-7` | 0.7 m | HLA | 528 | 72 | 0 | 0 | 0.012 | 0.021 | 0.089 | 0.026 | 0.5° |

## 4. Error against the ball speed

The sets of full swings together, in bins of the true ball speed. p95: the 95th percentile of the absolute error of the two-camera values; max: the largest.

| Profile | D | Ball speed | Shots | Two cameras | (a) | (b) | Speed p95 / max, % | VLA p95 / max, ° | HLA p95 / max, ° |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | 0.5 m | 0 to 30 m/s | 67 | 64 | 64 | 62 | 0.023 / 0.091 | 0.064 / 0.079 | 0.111 / 0.132 |
| `study` | 0.5 m | 30 to 40 m/s | 140 | 140 | 140 | 133 | 0.012 / 0.037 | 0.004 / 0.006 | 0.016 / 0.026 |
| `study` | 0.5 m | 40 to 50 m/s | 179 | 179 | 179 | 163 | 0.045 / 0.088 | 0.004 / 0.009 | 0.019 / 0.026 |
| `study` | 0.5 m | 50 to 60 m/s | 125 | 125 | 125 | 120 | 0.024 / 0.092 | 0.004 / 0.009 | 0.024 / 0.035 |
| `study` | 0.5 m | 60 to 70 m/s | 72 | 72 | 72 | 72 | 0.024 / 0.033 | 0.004 / 0.006 | 0.026 / 0.046 |
| `study` | 0.5 m | 70 m/s or more | 17 | 17 | 17 | 17 | 0.047 / 0.048 | 0.008 / 0.008 | 0.043 / 0.043 |
| `study` | 0.7 m | 0 to 30 m/s | 67 | 64 | 64 | 38 | 0.072 / 0.189 | 0.067 / 0.122 | 0.081 / 0.353 |
| `study` | 0.7 m | 30 to 40 m/s | 140 | 140 | 140 | 140 | 0.009 / 0.013 | 0.003 / 0.004 | 0.020 / 0.039 |
| `study` | 0.7 m | 40 to 50 m/s | 179 | 179 | 179 | 175 | 0.009 / 0.014 | 0.002 / 0.006 | 0.016 / 0.026 |
| `study` | 0.7 m | 50 to 60 m/s | 125 | 125 | 125 | 119 | 0.015 / 0.122 | 0.002 / 0.008 | 0.016 / 0.022 |
| `study` | 0.7 m | 60 to 70 m/s | 72 | 72 | 72 | 69 | 0.021 / 0.091 | 0.003 / 0.005 | 0.018 / 0.024 |
| `study` | 0.7 m | 70 m/s or more | 17 | 17 | 17 | 17 | 0.017 / 0.020 | 0.002 / 0.003 | 0.016 / 0.017 |
| `study-7` | 0.5 m | 0 to 30 m/s | 67 | 67 | 67 | 65 | 0.012 / 0.045 | 0.055 / 0.102 | 0.071 / 0.137 |
| `study-7` | 0.5 m | 30 to 40 m/s | 140 | 140 | 140 | 138 | 0.011 / 0.016 | 0.002 / 0.006 | 0.015 / 0.021 |
| `study-7` | 0.5 m | 40 to 50 m/s | 179 | 179 | 179 | 167 | 0.020 / 0.097 | 0.003 / 0.010 | 0.017 / 0.245 |
| `study-7` | 0.5 m | 50 to 60 m/s | 125 | 125 | 125 | 117 | 0.024 / 0.068 | 0.004 / 0.007 | 0.023 / 0.208 |
| `study-7` | 0.5 m | 60 to 70 m/s | 72 | 72 | 71 | 70 | 0.034 / 0.055 | 0.005 / 0.009 | 0.030 / 0.062 |
| `study-7` | 0.5 m | 70 m/s or more | 17 | 17 | 16 | 16 | 0.040 / 0.051 | 0.007 / 0.008 | 0.030 / 0.049 |
| `study-7` | 0.7 m | 0 to 30 m/s | 67 | 67 | 67 | 16 | 0.018 / 0.127 | 0.046 / 0.135 | 0.039 / 0.089 |
| `study-7` | 0.7 m | 30 to 40 m/s | 140 | 140 | 140 | 136 | 0.010 / 0.012 | 0.003 / 0.005 | 0.020 / 0.027 |
| `study-7` | 0.7 m | 40 to 50 m/s | 179 | 179 | 179 | 177 | 0.011 / 0.016 | 0.003 / 0.011 | 0.015 / 0.020 |
| `study-7` | 0.7 m | 50 to 60 m/s | 125 | 125 | 125 | 111 | 0.083 / 0.122 | 0.004 / 0.007 | 0.014 / 0.023 |
| `study-7` | 0.7 m | 60 to 70 m/s | 72 | 72 | 72 | 72 | 0.017 / 0.020 | 0.002 / 0.004 | 0.019 / 0.024 |
| `study-7` | 0.7 m | 70 m/s or more | 17 | 17 | 17 | 16 | 0.026 / 0.028 | 0.003 / 0.004 | 0.013 / 0.026 |

## 5. Error against the tee position

The set `tee-offset`, in bins of the position of the ball at rest in the fixture frame (X along the target line, Y across it; from `truth.json`).

| Profile | D | Tee X | Shots | Two cameras | (a) | (b) | Speed p95 / max, % | VLA p95 / max, ° | HLA p95 / max, ° |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | 0.5 m | below -40 mm | 22 | 22 | 22 | 21 | 0.016 / 0.028 | 0.003 / 0.007 | 0.022 / 0.025 |
| `study` | 0.5 m | -40 to 0 mm | 27 | 27 | 27 | 27 | 0.014 / 0.027 | 0.003 / 0.004 | 0.017 / 0.021 |
| `study` | 0.5 m | 0 to 40 mm | 20 | 18 | 18 | 18 | 0.009 / 0.015 | 0.003 / 0.004 | 0.021 / 0.027 |
| `study` | 0.5 m | 40 to 70 mm | 15 | 15 | 15 | 15 | 0.026 / 0.045 | 0.015 / 0.037 | 0.055 / 0.115 |
| `study` | 0.5 m | 70 mm or more | 16 | 16 | 16 | 15 | 0.024 / 0.025 | 0.013 / 0.024 | 0.034 / 0.081 |
| `study` | 0.7 m | below -40 mm | 27 | 27 | 27 | 25 | 0.012 / 0.022 | 0.004 / 0.005 | 0.020 / 0.027 |
| `study` | 0.7 m | -40 to 0 mm | 23 | 23 | 23 | 22 | 0.010 / 0.010 | 0.002 / 0.002 | 0.022 / 0.025 |
| `study` | 0.7 m | 0 to 40 mm | 19 | 18 | 18 | 17 | 0.012 / 0.018 | 0.011 / 0.055 | 0.024 / 0.027 |
| `study` | 0.7 m | 40 to 70 mm | 16 | 16 | 16 | 15 | 0.010 / 0.012 | 0.008 / 0.028 | 0.033 / 0.060 |
| `study` | 0.7 m | 70 mm or more | 15 | 15 | 15 | 14 | 0.014 / 0.016 | 0.008 / 0.021 | 0.031 / 0.057 |
| `study-7` | 0.5 m | below -40 mm | 22 | 22 | 22 | 21 | 0.014 / 0.025 | 0.002 / 0.003 | 0.015 / 0.019 |
| `study-7` | 0.5 m | -40 to 0 mm | 27 | 27 | 27 | 25 | 0.024 / 0.068 | 0.005 / 0.010 | 0.027 / 0.245 |
| `study-7` | 0.5 m | 0 to 40 mm | 20 | 20 | 20 | 19 | 0.015 / 0.025 | 0.013 / 0.033 | 0.018 / 0.065 |
| `study-7` | 0.5 m | 40 to 70 mm | 15 | 15 | 15 | 14 | 0.030 / 0.055 | 0.006 / 0.007 | 0.032 / 0.062 |
| `study-7` | 0.5 m | 70 mm or more | 16 | 16 | 16 | 16 | 0.018 / 0.037 | 0.008 / 0.009 | 0.020 / 0.027 |
| `study-7` | 0.7 m | below -40 mm | 27 | 27 | 27 | 23 | 0.012 / 0.016 | 0.003 / 0.003 | 0.018 / 0.021 |
| `study-7` | 0.7 m | -40 to 0 mm | 23 | 23 | 23 | 21 | 0.010 / 0.011 | 0.003 / 0.004 | 0.026 / 0.034 |
| `study-7` | 0.7 m | 0 to 40 mm | 19 | 19 | 19 | 15 | 0.011 / 0.012 | 0.004 / 0.015 | 0.016 / 0.019 |
| `study-7` | 0.7 m | 40 to 70 mm | 16 | 16 | 16 | 15 | 0.017 / 0.028 | 0.003 / 0.004 | 0.018 / 0.020 |
| `study-7` | 0.7 m | 70 mm or more | 15 | 15 | 15 | 12 | 0.009 / 0.010 | 0.002 / 0.003 | 0.022 / 0.024 |

| Profile | D | Tee Y | Shots | Two cameras | (a) | (b) | Speed p95 / max, % | VLA p95 / max, ° | HLA p95 / max, ° |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | 0.5 m | below -25 mm | 25 | 23 | 23 | 23 | 0.026 / 0.045 | 0.004 / 0.005 | 0.015 / 0.029 |
| `study` | 0.5 m | -25 to 0 mm | 24 | 24 | 24 | 23 | 0.024 / 0.028 | 0.004 / 0.006 | 0.017 / 0.018 |
| `study` | 0.5 m | 0 to 25 mm | 31 | 31 | 31 | 31 | 0.017 / 0.024 | 0.014 / 0.037 | 0.051 / 0.115 |
| `study` | 0.5 m | 25 mm or more | 20 | 20 | 20 | 19 | 0.015 / 0.015 | 0.007 / 0.009 | 0.026 / 0.027 |
| `study` | 0.7 m | below -25 mm | 25 | 24 | 24 | 23 | 0.012 / 0.016 | 0.002 / 0.055 | 0.027 / 0.027 |
| `study` | 0.7 m | -25 to 0 mm | 24 | 24 | 24 | 24 | 0.012 / 0.022 | 0.003 / 0.005 | 0.019 / 0.023 |
| `study` | 0.7 m | 0 to 25 mm | 31 | 31 | 31 | 29 | 0.012 / 0.018 | 0.012 / 0.028 | 0.041 / 0.060 |
| `study` | 0.7 m | 25 mm or more | 20 | 20 | 20 | 17 | 0.008 / 0.011 | 0.002 / 0.005 | 0.020 / 0.023 |
| `study-7` | 0.5 m | below -25 mm | 25 | 25 | 25 | 21 | 0.050 / 0.068 | 0.012 / 0.033 | 0.064 / 0.245 |
| `study-7` | 0.5 m | -25 to 0 mm | 24 | 24 | 24 | 23 | 0.014 / 0.016 | 0.004 / 0.007 | 0.018 / 0.019 |
| `study-7` | 0.5 m | 0 to 25 mm | 31 | 31 | 31 | 31 | 0.020 / 0.037 | 0.005 / 0.009 | 0.017 / 0.027 |
| `study-7` | 0.5 m | 25 mm or more | 20 | 20 | 20 | 20 | 0.016 / 0.025 | 0.002 / 0.003 | 0.011 / 0.027 |
| `study-7` | 0.7 m | below -25 mm | 25 | 25 | 25 | 21 | 0.014 / 0.028 | 0.002 / 0.015 | 0.019 / 0.020 |
| `study-7` | 0.7 m | -25 to 0 mm | 24 | 24 | 24 | 21 | 0.012 / 0.016 | 0.003 / 0.004 | 0.014 / 0.024 |
| `study-7` | 0.7 m | 0 to 25 mm | 31 | 31 | 31 | 28 | 0.012 / 0.013 | 0.003 / 0.003 | 0.020 / 0.027 |
| `study-7` | 0.7 m | 25 mm or more | 20 | 20 | 20 | 16 | 0.006 / 0.007 | 0.004 / 0.004 | 0.021 / 0.034 |

## 6. Why shots are not inside

The shots of the sets of full swings that are not inside by reading (b), by cause. "estimated: <names>": the three errors are inside the limits, but a value has the status `estimated`; the names are the causes of the quality step (`quality.causes`) of the ball speed, the VLA and the HLA (not the causes of the club speed, for example `few_club_images`) and `sigma_<value>` (the uncertainty is more than the "measured" limit of vision-design.md section 10.2); the flags only if there is no cause of these two kinds. "estimated, no cause given": the result gives no cause. "one camera": a result from one camera with values. "no result": no result, a result `failed` or no value.

| Profile | D | Cause | Shots |
| --- | --- | --- | --- |
| `study` | 0.5 m | estimated: radius_contradiction | 15 |
| `study` | 0.5 m | estimated: few_ball_images | 13 |
| `study` | 0.5 m | no result | 2 |
| `study` | 0.5 m | estimated: few_ball_images radius_contradiction | 1 |
| `study` | 0.5 m | estimated: sigma_HLA | 1 |
| `study` | 0.5 m | one camera | 1 |
| `study` | 0.7 m | estimated: sigma_HLA | 26 |
| `study` | 0.7 m | estimated: radius_contradiction | 8 |
| `study` | 0.7 m | estimated: few_ball_images | 4 |
| `study` | 0.7 m | one camera | 3 |
| `study` | 0.7 m | estimated: few_ball_images radius_contradiction | 1 |
| `study-7` | 0.5 m | estimated: radius_contradiction | 12 |
| `study-7` | 0.5 m | estimated: few_ball_images | 9 |
| `study-7` | 0.5 m | estimated: few_ball_images radius_contradiction | 2 |
| `study-7` | 0.5 m | estimated: sigma_HLA | 2 |
| `study-7` | 0.5 m | no value | 2 |
| `study-7` | 0.7 m | estimated: sigma_HLA | 52 |
| `study-7` | 0.7 m | estimated: radius_contradiction | 11 |
| `study-7` | 0.7 m | estimated: few_ball_images | 7 |
| `study-7` | 0.7 m | estimated: few_ball_images radius_contradiction | 2 |

The cause `few_ball_images` in the sets of full swings, counted in three ways: "only cause": the row "estimated: few_ball_images" above; "with an estimated value": the cause is in the result and a value of the three is `estimated`; "flag": the flag `few_ball_images` is in the result.

| Profile | D | Only cause | With an estimated value | Flag |
| --- | --- | --- | --- | --- |
| `study` | 0.5 m | 13 | 14 | 357 |
| `study` | 0.7 m | 4 | 6 | 17 |
| `study-7` | 0.5 m | 9 | 11 | 284 |
| `study-7` | 0.7 m | 7 | 9 | 14 |

Shots of the sets of full swings that are not inside by reading (a):

| Profile | D | Set | Record | Club | Ball speed, m/s | Source | Status speed / VLA / HLA | Error speed % / VLA ° / HLA ° | Flags and causes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | 0.5 m | `full-wedges` | 74 | GW | 24.0 | one camera | estimated / estimated / estimated | -0.123 / -0.079 / -0.011 | one_camera few_ball_images movement_not_known level_not_confirmed launch_outside_window calibration_scale_not_known |
| `study` | 0.5 m | `tee-offset` | 40 | SW | 20.1 | no result | none / none / none | - / - / - | ball_not_found movement_not_known level_not_confirmed |
| `study` | 0.5 m | `tee-offset` | 80 | SW | 21.7 | no result | none / none / none | - / - / - | ball_not_found movement_not_known level_not_confirmed |
| `study` | 0.7 m | `full-wedges` | 27 | SW | 23.9 | one camera | estimated / estimated / estimated | -0.008 / 0.012 / 0.020 | one_camera few_ball_images saturated movement_not_known level_not_confirmed calibration_scale_not_known |
| `study` | 0.7 m | `full-wedges` | 74 | GW | 24.0 | one camera | estimated / estimated / estimated | -0.122 / -0.040 / -0.094 | one_camera saturated movement_not_known level_not_confirmed launch_outside_window calibration_scale_not_known |
| `study` | 0.7 m | `tee-offset` | 80 | SW | 21.7 | one camera | estimated / estimated / estimated | -0.035 / 0.077 / -0.287 | one_camera movement_not_known level_not_confirmed calibration_scale_not_known |
| `study-7` | 0.5 m | `full-driver` | 19 | DR | 71.7 | two cameras | none / none / none | - / - / - | few_ball_images fit_rejected movement_not_known level_not_confirmed |
| `study-7` | 0.5 m | `full-driver` | 98 | DR | 69.9 | two cameras | none / none / none | - / - / - | few_ball_images fit_rejected movement_not_known level_not_confirmed |
