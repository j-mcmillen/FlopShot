# Vision 4 benchmark: ball speed and launch angles

This document is the error report of task V4-T7 (issue #89). A command makes it: do not edit it by hand. To make it again, run the command of section 1 (vision-design.md section 12.5.2, `software/host/README.md`). The data tables are in [`vision-benchmark-vision-4/`](vision-benchmark-vision-4/): `shots.csv` (one row for each shot), `cells.csv` (the table of section 2) and `run.json` (the run).

Limit: synthetic shot data proves the calculations only. The images and the truth come from a model. A real ball that moves has no second source at this time. A real camera, a real strobe and a real time error can give errors that this report does not show (vision plan, section 7).

## 1. The run

| Item | Value |
| --- | --- |
| Part | `full`: The full run: all the shots of the sets of full swings and of the difficult sets, full size. |
| Versions | analysis 0.5.0, settings 0.8.0, detector classic 1.4.0 (3000 shots) |
| Commit | `50dc81160a359117504a2195c26a18055c952069` |
| Date (UTC) | 2026-12-13T14:42:08Z |
| Profiles | `study`, `study-7` |
| Distances | 0.5 m, 0.7 m |
| Image size | 1280 x 800 |
| Shots | 3000 |
| Sessions | 36 of 36 |
| Sets and seeds (set seed, session seeds) | `difficult-glare` 72105 (sessions 721051000, 721051200, 721052000, 721052200); `difficult-out` 72107 (sessions 721071000, 721071200, 721072000, 721072200); `difficult-round` 72106 (sessions 721061000, 721061200, 721062000, 721062200); `full-driver` 72001 (sessions 720011000, 720011200, 720012000, 720012200); `full-hybrids` 72003 (sessions 720031000, 720031200, 720032000, 720032200); `full-irons` 72004 (sessions 720041000, 720041200, 720042000, 720042200); `full-wedges` 72005 (sessions 720051000, 720051200, 720052000, 720052200); `full-woods` 72002 (sessions 720021000, 720021200, 720022000, 720022200); `tee-offset` 72102 (sessions 721021000, 721021200, 721022000, 721022200) |
| Time | 4947 s on 3 processes (analysis 14637 s; render 23891 s, of which 0 s in this run (the other sessions were made by an earlier run: the time is from the index of the work folder); the analysis and the render are sums of the processes) |
| Platform | Windows AMD64, Python 3.13.18 |
| Command | `flopshot-benchmark-v4 run --part full --profile study,study-7 --distance 0.5,0.7 --jobs 3` |

## 2. Result against the targets

The targets (vision-plan.md section 5, Vision 4): ball speed error less than 1 %, VLA and HLA errors less than 0.5°, for 95 of 100 shots, at 0.5 m and at 0.7 m. A result from one camera only does not count.

- Reading (a): the result comes from the two cameras and the three errors are less than the limits, whatever the status of the values.
- Reading (b): reading (a), and the three values have the status `measured`. This is the rule of the targets of the benchmark (shot record format, sections 12.4 and 12.8) and of the "Complete when".
- Required: the rule "95 of 100" applied to the number of shots of the row.
- Measured outside: shots with a `measured` value from the two cameras outside its limit (must be 0).
- Complete when: "yes" for the sets of full swings; the difficult sets are reported only.

**Result:** reading (b) obeys "95 of 100" in 9 of 24 rows of the "Complete when" (reading (a): 20 of 24). Shots with a `measured` value outside its limit: 0.

| Profile | D | Set | Shots | Two cameras | One camera | No result | (a) all three | (b) all three | (b) speed / VLA / HLA | Measured outside | Required | (a) | (b) | Complete when |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | 0.5 m | `full-driver` | 100 | 100 | 0 | 0 | 100 | 94 | 94 / 94 / 94 | 0 | 95 | pass | fail | yes |
| `study` | 0.5 m | `full-woods` | 100 | 100 | 0 | 0 | 100 | 91 | 91 / 91 / 91 | 0 | 95 | pass | fail | yes |
| `study` | 0.5 m | `full-hybrids` | 100 | 100 | 0 | 0 | 100 | 93 | 93 / 93 / 93 | 0 | 95 | pass | fail | yes |
| `study` | 0.5 m | `full-irons` | 100 | 100 | 0 | 0 | 100 | 94 | 94 / 94 / 94 | 0 | 95 | pass | fail | yes |
| `study` | 0.5 m | `full-wedges` | 100 | 81 | 11 | 8 | 81 | 70 | 74 / 74 / 70 | 0 | 95 | fail | fail | yes |
| `study` | 0.5 m | `tee-offset` | 100 | 96 | 2 | 2 | 96 | 93 | 94 / 94 / 93 | 0 | 95 | pass | fail | yes |
| `study` | 0.5 m | `difficult-glare` | 50 | 47 | 3 | 0 | 47 | 40 | 45 / 45 / 40 | 0 | 48 | fail | fail | no |
| `study` | 0.5 m | `difficult-round` | 50 | 46 | 3 | 1 | 46 | 39 | 43 / 43 / 39 | 0 | 48 | fail | fail | no |
| `study` | 0.5 m | `difficult-out` | 50 | 50 | 0 | 0 | 50 | 47 | 47 / 47 / 47 | 0 | 48 | pass | fail | no |
| `study` | 0.5 m | **all full swings** | 600 | 577 | 13 | 10 | 577 | 535 | 540 / 540 / 535 | 0 | 570 | pass | fail | yes |
| `study` | 0.7 m | `full-driver` | 100 | 100 | 0 | 0 | 100 | 95 | 95 / 95 / 95 | 0 | 95 | pass | pass | yes |
| `study` | 0.7 m | `full-woods` | 100 | 100 | 0 | 0 | 100 | 96 | 96 / 96 / 96 | 0 | 95 | pass | pass | yes |
| `study` | 0.7 m | `full-hybrids` | 100 | 100 | 0 | 0 | 100 | 99 | 99 / 99 / 99 | 0 | 95 | pass | pass | yes |
| `study` | 0.7 m | `full-irons` | 100 | 100 | 0 | 0 | 100 | 97 | 97 / 97 / 97 | 0 | 95 | pass | pass | yes |
| `study` | 0.7 m | `full-wedges` | 100 | 80 | 7 | 13 | 80 | 74 | 80 / 80 / 74 | 0 | 95 | fail | fail | yes |
| `study` | 0.7 m | `tee-offset` | 100 | 96 | 3 | 1 | 96 | 93 | 96 / 96 / 93 | 0 | 95 | pass | fail | yes |
| `study` | 0.7 m | `difficult-glare` | 50 | 49 | 1 | 0 | 49 | 38 | 49 / 49 / 38 | 0 | 48 | pass | fail | no |
| `study` | 0.7 m | `difficult-round` | 50 | 47 | 1 | 2 | 47 | 37 | 44 / 44 / 37 | 0 | 48 | fail | fail | no |
| `study` | 0.7 m | `difficult-out` | 50 | 50 | 0 | 0 | 50 | 48 | 48 / 48 / 48 | 0 | 48 | pass | pass | no |
| `study` | 0.7 m | **all full swings** | 600 | 576 | 10 | 14 | 576 | 554 | 563 / 563 / 554 | 0 | 570 | pass | fail | yes |
| `study-7` | 0.5 m | `full-driver` | 100 | 100 | 0 | 0 | 97 | 87 | 87 / 87 / 87 | 0 | 95 | pass | fail | yes |
| `study-7` | 0.5 m | `full-woods` | 100 | 100 | 0 | 0 | 100 | 98 | 98 / 98 / 98 | 0 | 95 | pass | pass | yes |
| `study-7` | 0.5 m | `full-hybrids` | 100 | 100 | 0 | 0 | 100 | 97 | 97 / 97 / 97 | 0 | 95 | pass | pass | yes |
| `study-7` | 0.5 m | `full-irons` | 100 | 100 | 0 | 0 | 100 | 96 | 96 / 96 / 96 | 0 | 95 | pass | pass | yes |
| `study-7` | 0.5 m | `full-wedges` | 100 | 96 | 3 | 1 | 94 | 89 | 89 / 89 / 89 | 0 | 95 | fail | fail | yes |
| `study-7` | 0.5 m | `tee-offset` | 100 | 99 | 1 | 0 | 99 | 92 | 94 / 94 / 92 | 0 | 95 | pass | fail | yes |
| `study-7` | 0.5 m | `difficult-glare` | 50 | 50 | 0 | 0 | 50 | 45 | 49 / 49 / 45 | 0 | 48 | pass | fail | no |
| `study-7` | 0.5 m | `difficult-round` | 50 | 49 | 1 | 0 | 47 | 34 | 44 / 44 / 34 | 0 | 48 | fail | fail | no |
| `study-7` | 0.5 m | `difficult-out` | 50 | 50 | 0 | 0 | 50 | 45 | 45 / 45 / 45 | 0 | 48 | pass | fail | no |
| `study-7` | 0.5 m | **all full swings** | 600 | 595 | 4 | 1 | 590 | 559 | 561 / 561 / 559 | 0 | 570 | pass | fail | yes |
| `study-7` | 0.7 m | `full-driver` | 100 | 100 | 0 | 0 | 100 | 92 | 92 / 92 / 92 | 0 | 95 | pass | fail | yes |
| `study-7` | 0.7 m | `full-woods` | 100 | 100 | 0 | 0 | 100 | 97 | 97 / 97 / 97 | 0 | 95 | pass | pass | yes |
| `study-7` | 0.7 m | `full-hybrids` | 100 | 100 | 0 | 0 | 100 | 98 | 98 / 98 / 98 | 0 | 95 | pass | pass | yes |
| `study-7` | 0.7 m | `full-irons` | 100 | 100 | 0 | 0 | 100 | 94 | 96 / 96 / 94 | 0 | 95 | pass | fail | yes |
| `study-7` | 0.7 m | `full-wedges` | 100 | 95 | 2 | 3 | 94 | 61 | 92 / 92 / 61 | 0 | 95 | fail | fail | yes |
| `study-7` | 0.7 m | `tee-offset` | 100 | 99 | 1 | 0 | 99 | 86 | 96 / 96 / 86 | 0 | 95 | pass | fail | yes |
| `study-7` | 0.7 m | `difficult-glare` | 50 | 50 | 0 | 0 | 50 | 35 | 49 / 49 / 35 | 0 | 48 | pass | fail | no |
| `study-7` | 0.7 m | `difficult-round` | 50 | 50 | 0 | 0 | 50 | 35 | 47 / 47 / 35 | 0 | 48 | pass | fail | no |
| `study-7` | 0.7 m | `difficult-out` | 50 | 50 | 0 | 0 | 50 | 46 | 46 / 46 / 46 | 0 | 48 | pass | fail | no |
| `study-7` | 0.7 m | **all full swings** | 600 | 594 | 3 | 3 | 593 | 528 | 571 / 571 / 528 | 0 | 570 | pass | fail | yes |

## 3. Status and errors of each value

The sets of full swings together. The status counts are of all the shots. The errors are of the values with a number from the two cameras (any status): speed in percent, VLA and HLA in degrees. "Measured, max": the largest error of a `measured` value. "Measured, one camera": `measured` values of a result from one camera (they do not count).

| Profile | D | Value | Measured | Estimated | None | Measured, one camera | RMS | 95th percentile | Max | Measured, max | Limit |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | 0.5 m | speed | 540 | 48 | 12 | 0 | 0.014 | 0.025 | 0.092 | 0.048 | 1 % |
| `study` | 0.5 m | VLA | 544 | 46 | 10 | 4 | 0.004 | 0.004 | 0.071 | 0.011 | 0.5° |
| `study` | 0.5 m | HLA | 535 | 53 | 12 | 0 | 0.027 | 0.024 | 0.431 | 0.046 | 0.5° |
| `study` | 0.7 m | speed | 563 | 22 | 15 | 0 | 0.012 | 0.013 | 0.122 | 0.022 | 1 % |
| `study` | 0.7 m | VLA | 565 | 21 | 14 | 2 | 0.001 | 0.002 | 0.009 | 0.009 | 0.5° |
| `study` | 0.7 m | HLA | 554 | 31 | 15 | 0 | 0.011 | 0.019 | 0.064 | 0.039 | 0.5° |
| `study-7` | 0.5 m | speed | 561 | 36 | 3 | 0 | 0.159 | 0.026 | 3.498 | 0.054 | 1 % |
| `study-7` | 0.5 m | VLA | 563 | 34 | 3 | 2 | 0.018 | 0.004 | 0.356 | 0.009 | 0.5° |
| `study-7` | 0.5 m | HLA | 559 | 38 | 3 | 0 | 0.100 | 0.027 | 1.847 | 0.049 | 0.5° |
| `study-7` | 0.7 m | speed | 571 | 26 | 3 | 0 | 0.034 | 0.016 | 0.589 | 0.028 | 1 % |
| `study-7` | 0.7 m | VLA | 572 | 25 | 3 | 1 | 0.004 | 0.003 | 0.085 | 0.016 | 0.5° |
| `study-7` | 0.7 m | HLA | 528 | 69 | 3 | 0 | 0.032 | 0.021 | 0.526 | 0.026 | 0.5° |

## 4. Error against the ball speed

The sets of full swings together, in bins of the true ball speed. p95: the 95th percentile of the absolute error of the two-camera values; max: the largest.

| Profile | D | Ball speed | Shots | Two cameras | (a) | (b) | Speed p95 / max, % | VLA p95 / max, ° | HLA p95 / max, ° |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | 0.5 m | 0 to 30 m/s | 67 | 44 | 44 | 34 | 0.033 / 0.085 | 0.011 / 0.071 | 0.084 / 0.431 |
| `study` | 0.5 m | 30 to 40 m/s | 140 | 140 | 140 | 132 | 0.012 / 0.037 | 0.003 / 0.005 | 0.016 / 0.026 |
| `study` | 0.5 m | 40 to 50 m/s | 179 | 179 | 179 | 161 | 0.045 / 0.088 | 0.004 / 0.009 | 0.019 / 0.026 |
| `study` | 0.5 m | 50 to 60 m/s | 125 | 125 | 125 | 119 | 0.024 / 0.092 | 0.004 / 0.009 | 0.024 / 0.035 |
| `study` | 0.5 m | 60 to 70 m/s | 72 | 72 | 72 | 72 | 0.024 / 0.033 | 0.004 / 0.006 | 0.026 / 0.046 |
| `study` | 0.5 m | 70 m/s or more | 17 | 17 | 17 | 17 | 0.047 / 0.048 | 0.007 / 0.008 | 0.043 / 0.043 |
| `study` | 0.7 m | 0 to 30 m/s | 67 | 43 | 43 | 34 | 0.005 / 0.011 | 0.003 / 0.006 | 0.033 / 0.064 |
| `study` | 0.7 m | 30 to 40 m/s | 140 | 140 | 140 | 140 | 0.009 / 0.013 | 0.003 / 0.009 | 0.019 / 0.039 |
| `study` | 0.7 m | 40 to 50 m/s | 179 | 179 | 179 | 175 | 0.009 / 0.014 | 0.002 / 0.006 | 0.015 / 0.026 |
| `study` | 0.7 m | 50 to 60 m/s | 125 | 125 | 125 | 119 | 0.015 / 0.122 | 0.002 / 0.008 | 0.016 / 0.022 |
| `study` | 0.7 m | 60 to 70 m/s | 72 | 72 | 72 | 69 | 0.021 / 0.091 | 0.002 / 0.004 | 0.017 / 0.024 |
| `study` | 0.7 m | 70 m/s or more | 17 | 17 | 17 | 17 | 0.017 / 0.020 | 0.002 / 0.003 | 0.016 / 0.017 |
| `study-7` | 0.5 m | 0 to 30 m/s | 67 | 62 | 60 | 54 | 0.055 / 1.295 | 0.031 / 0.223 | 0.236 / 1.847 |
| `study-7` | 0.5 m | 30 to 40 m/s | 140 | 140 | 140 | 138 | 0.012 / 0.017 | 0.002 / 0.004 | 0.015 / 0.027 |
| `study-7` | 0.5 m | 40 to 50 m/s | 179 | 179 | 179 | 165 | 0.020 / 0.097 | 0.004 / 0.010 | 0.017 / 0.245 |
| `study-7` | 0.5 m | 50 to 60 m/s | 125 | 125 | 125 | 117 | 0.024 / 0.068 | 0.004 / 0.007 | 0.023 / 0.208 |
| `study-7` | 0.5 m | 60 to 70 m/s | 72 | 72 | 70 | 69 | 0.037 / 3.498 | 0.005 / 0.356 | 0.034 / 0.627 |
| `study-7` | 0.5 m | 70 m/s or more | 17 | 17 | 16 | 16 | 0.040 / 0.051 | 0.007 / 0.008 | 0.030 / 0.049 |
| `study-7` | 0.7 m | 0 to 30 m/s | 67 | 61 | 60 | 16 | 0.009 / 0.589 | 0.011 / 0.085 | 0.071 / 0.526 |
| `study-7` | 0.7 m | 30 to 40 m/s | 140 | 140 | 140 | 136 | 0.010 / 0.012 | 0.003 / 0.005 | 0.020 / 0.027 |
| `study-7` | 0.7 m | 40 to 50 m/s | 179 | 179 | 179 | 177 | 0.012 / 0.022 | 0.003 / 0.011 | 0.015 / 0.020 |
| `study-7` | 0.7 m | 50 to 60 m/s | 125 | 125 | 125 | 111 | 0.083 / 0.122 | 0.004 / 0.007 | 0.014 / 0.023 |
| `study-7` | 0.7 m | 60 to 70 m/s | 72 | 72 | 72 | 72 | 0.017 / 0.020 | 0.002 / 0.004 | 0.019 / 0.024 |
| `study-7` | 0.7 m | 70 m/s or more | 17 | 17 | 17 | 16 | 0.026 / 0.028 | 0.003 / 0.004 | 0.013 / 0.026 |

## 5. Error against the tee position

The set `tee-offset`, in bins of the position of the ball at rest in the fixture frame (X along the target line, Y across it; from `truth.json`).

| Profile | D | Tee X | Shots | Two cameras | (a) | (b) | Speed p95 / max, % | VLA p95 / max, ° | HLA p95 / max, ° |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | 0.5 m | below -40 mm | 22 | 22 | 22 | 21 | 0.016 / 0.028 | 0.002 / 0.011 | 0.023 / 0.025 |
| `study` | 0.5 m | -40 to 0 mm | 27 | 27 | 27 | 27 | 0.014 / 0.027 | 0.002 / 0.003 | 0.018 / 0.021 |
| `study` | 0.5 m | 0 to 40 mm | 20 | 18 | 18 | 18 | 0.009 / 0.015 | 0.003 / 0.004 | 0.021 / 0.027 |
| `study` | 0.5 m | 40 to 70 mm | 15 | 14 | 14 | 14 | 0.026 / 0.045 | 0.003 / 0.004 | 0.024 / 0.029 |
| `study` | 0.5 m | 70 mm or more | 16 | 15 | 15 | 13 | 0.020 / 0.025 | 0.004 / 0.004 | 0.017 / 0.018 |
| `study` | 0.7 m | below -40 mm | 27 | 27 | 27 | 25 | 0.012 / 0.022 | 0.004 / 0.009 | 0.018 / 0.027 |
| `study` | 0.7 m | -40 to 0 mm | 23 | 23 | 23 | 22 | 0.010 / 0.010 | 0.002 / 0.002 | 0.022 / 0.025 |
| `study` | 0.7 m | 0 to 40 mm | 19 | 17 | 17 | 17 | 0.013 / 0.018 | 0.002 / 0.003 | 0.023 / 0.023 |
| `study` | 0.7 m | 40 to 70 mm | 16 | 15 | 15 | 15 | 0.007 / 0.012 | 0.001 / 0.001 | 0.020 / 0.025 |
| `study` | 0.7 m | 70 mm or more | 15 | 14 | 14 | 14 | 0.009 / 0.016 | 0.002 / 0.002 | 0.018 / 0.020 |
| `study-7` | 0.5 m | below -40 mm | 22 | 22 | 22 | 21 | 0.014 / 0.025 | 0.002 / 0.003 | 0.015 / 0.019 |
| `study-7` | 0.5 m | -40 to 0 mm | 27 | 27 | 27 | 25 | 0.024 / 0.068 | 0.005 / 0.010 | 0.027 / 0.245 |
| `study-7` | 0.5 m | 0 to 40 mm | 20 | 19 | 19 | 17 | 0.015 / 0.025 | 0.003 / 0.007 | 0.017 / 0.034 |
| `study-7` | 0.5 m | 40 to 70 mm | 15 | 15 | 15 | 14 | 0.030 / 0.055 | 0.004 / 0.005 | 0.032 / 0.062 |
| `study-7` | 0.5 m | 70 mm or more | 16 | 16 | 16 | 15 | 0.018 / 0.037 | 0.008 / 0.009 | 0.039 / 0.074 |
| `study-7` | 0.7 m | below -40 mm | 27 | 27 | 27 | 23 | 0.012 / 0.016 | 0.003 / 0.003 | 0.018 / 0.021 |
| `study-7` | 0.7 m | -40 to 0 mm | 23 | 23 | 23 | 21 | 0.010 / 0.011 | 0.003 / 0.004 | 0.026 / 0.034 |
| `study-7` | 0.7 m | 0 to 40 mm | 19 | 18 | 18 | 15 | 0.010 / 0.011 | 0.002 / 0.003 | 0.016 / 0.019 |
| `study-7` | 0.7 m | 40 to 70 mm | 16 | 16 | 16 | 15 | 0.017 / 0.028 | 0.003 / 0.004 | 0.018 / 0.020 |
| `study-7` | 0.7 m | 70 mm or more | 15 | 15 | 15 | 12 | 0.009 / 0.010 | 0.002 / 0.003 | 0.022 / 0.024 |

| Profile | D | Tee Y | Shots | Two cameras | (a) | (b) | Speed p95 / max, % | VLA p95 / max, ° | HLA p95 / max, ° |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | 0.5 m | below -25 mm | 25 | 23 | 23 | 22 | 0.026 / 0.045 | 0.003 / 0.004 | 0.015 / 0.029 |
| `study` | 0.5 m | -25 to 0 mm | 24 | 24 | 24 | 23 | 0.024 / 0.028 | 0.003 / 0.004 | 0.018 / 0.023 |
| `study` | 0.5 m | 0 to 25 mm | 31 | 29 | 29 | 29 | 0.013 / 0.015 | 0.003 / 0.004 | 0.018 / 0.021 |
| `study` | 0.5 m | 25 mm or more | 20 | 20 | 20 | 19 | 0.015 / 0.015 | 0.003 / 0.011 | 0.026 / 0.027 |
| `study` | 0.7 m | below -25 mm | 25 | 23 | 23 | 23 | 0.012 / 0.016 | 0.002 / 0.009 | 0.024 / 0.027 |
| `study` | 0.7 m | -25 to 0 mm | 24 | 24 | 24 | 24 | 0.012 / 0.022 | 0.003 / 0.003 | 0.017 / 0.023 |
| `study` | 0.7 m | 0 to 25 mm | 31 | 29 | 29 | 29 | 0.010 / 0.018 | 0.003 / 0.003 | 0.022 / 0.025 |
| `study` | 0.7 m | 25 mm or more | 20 | 20 | 20 | 17 | 0.008 / 0.011 | 0.002 / 0.004 | 0.020 / 0.023 |
| `study-7` | 0.5 m | below -25 mm | 25 | 24 | 24 | 19 | 0.051 / 0.068 | 0.007 / 0.010 | 0.058 / 0.245 |
| `study-7` | 0.5 m | -25 to 0 mm | 24 | 24 | 24 | 23 | 0.014 / 0.016 | 0.003 / 0.004 | 0.018 / 0.019 |
| `study-7` | 0.5 m | 0 to 25 mm | 31 | 31 | 31 | 30 | 0.020 / 0.037 | 0.003 / 0.009 | 0.021 / 0.074 |
| `study-7` | 0.5 m | 25 mm or more | 20 | 20 | 20 | 20 | 0.016 / 0.025 | 0.002 / 0.002 | 0.014 / 0.027 |
| `study-7` | 0.7 m | below -25 mm | 25 | 24 | 24 | 21 | 0.014 / 0.028 | 0.002 / 0.003 | 0.019 / 0.020 |
| `study-7` | 0.7 m | -25 to 0 mm | 24 | 24 | 24 | 21 | 0.012 / 0.016 | 0.003 / 0.004 | 0.014 / 0.024 |
| `study-7` | 0.7 m | 0 to 25 mm | 31 | 31 | 31 | 28 | 0.012 / 0.013 | 0.003 / 0.003 | 0.020 / 0.027 |
| `study-7` | 0.7 m | 25 mm or more | 20 | 20 | 20 | 16 | 0.006 / 0.007 | 0.004 / 0.004 | 0.021 / 0.034 |

## 6. Why shots are not inside

The shots of the sets of full swings that are not inside by reading (b), by cause. "estimated: <names>": the three errors are inside the limits, but a value has the status `estimated`; the names are the causes of the quality step (`quality.causes`) of the ball speed, the VLA and the HLA (not the causes of the club speed, for example `few_club_images`) and `sigma_<value>` (the uncertainty is more than the "measured" limit of vision-design.md section 10.2); the flags only if there is no cause of these two kinds. "estimated, no cause given": the result gives no cause. "one camera": a result from one camera with values. "no result": no result, a result `failed` or no value.

| Profile | D | Cause | Shots |
| --- | --- | --- | --- |
| `study` | 0.5 m | estimated: radius_contradiction | 20 |
| `study` | 0.5 m | estimated: few_ball_images | 13 |
| `study` | 0.5 m | one camera | 13 |
| `study` | 0.5 m | no result | 10 |
| `study` | 0.5 m | estimated: sigma_HLA | 5 |
| `study` | 0.5 m | estimated: few_ball_images sigma_speed sigma_VLA sigma_HLA | 2 |
| `study` | 0.5 m | estimated: few_ball_images radius_contradiction | 1 |
| `study` | 0.5 m | estimated: sigma_speed sigma_VLA sigma_HLA | 1 |
| `study` | 0.7 m | no result | 14 |
| `study` | 0.7 m | one camera | 10 |
| `study` | 0.7 m | estimated: sigma_HLA | 9 |
| `study` | 0.7 m | estimated: radius_contradiction | 8 |
| `study` | 0.7 m | estimated: few_ball_images | 4 |
| `study` | 0.7 m | estimated: few_ball_images radius_contradiction | 1 |
| `study-7` | 0.5 m | estimated: radius_contradiction | 12 |
| `study-7` | 0.5 m | estimated: few_ball_images | 10 |
| `study-7` | 0.5 m | one camera | 4 |
| `study-7` | 0.5 m | estimated: few_ball_images radius_contradiction | 3 |
| `study-7` | 0.5 m | estimated: few_ball_images sigma_speed sigma_VLA sigma_HLA | 3 |
| `study-7` | 0.5 m | outside the limit | 3 |
| `study-7` | 0.5 m | estimated: sigma_HLA | 2 |
| `study-7` | 0.5 m | no value | 2 |
| `study-7` | 0.5 m | estimated: sigma_speed sigma_VLA sigma_HLA | 1 |
| `study-7` | 0.5 m | no result | 1 |
| `study-7` | 0.7 m | estimated: sigma_HLA | 43 |
| `study-7` | 0.7 m | estimated: radius_contradiction | 11 |
| `study-7` | 0.7 m | estimated: few_ball_images | 7 |
| `study-7` | 0.7 m | no result | 3 |
| `study-7` | 0.7 m | one camera | 3 |
| `study-7` | 0.7 m | estimated: few_ball_images radius_contradiction | 2 |
| `study-7` | 0.7 m | estimated: few_ball_images sigma_speed sigma_VLA sigma_HLA | 2 |
| `study-7` | 0.7 m | outside the limit | 1 |

The cause `few_ball_images` in the sets of full swings, counted in three ways: "only cause": the row "estimated: few_ball_images" above; "with an estimated value": the cause is in the result and a value of the three is `estimated`; "flag": the flag `few_ball_images` is in the result.

| Profile | D | Only cause | With an estimated value | Flag |
| --- | --- | --- | --- | --- |
| `study` | 0.5 m | 13 | 25 | 378 |
| `study` | 0.7 m | 4 | 12 | 30 |
| `study-7` | 0.5 m | 10 | 19 | 299 |
| `study-7` | 0.7 m | 7 | 13 | 22 |

Shots of the sets of full swings that are not inside by reading (a):

| Profile | D | Set | Record | Club | Ball speed, m/s | Source | Status speed / VLA / HLA | Error speed % / VLA ° / HLA ° | Flags and causes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | 0.5 m | `full-wedges` | 8 | LW | 19.0 | no result | none / none / none | - / - / - | ball_not_found few_ball_images movement_not_known level_not_confirmed |
| `study` | 0.5 m | `full-wedges` | 12 | LW | 17.6 | no result | none / none / none | - / - / - | ball_not_found movement_not_known level_not_confirmed |
| `study` | 0.5 m | `full-wedges` | 19 | SW | 19.7 | one camera | none / estimated / none | - / -0.307 / - | one_camera few_ball_images movement_not_known level_not_confirmed calibration_scale_not_known |
| `study` | 0.5 m | `full-wedges` | 24 | LW | 18.1 | no result | none / none / none | - / - / - | ball_not_found movement_not_known level_not_confirmed |
| `study` | 0.5 m | `full-wedges` | 35 | SW | 22.8 | one camera | estimated / estimated / estimated | -0.120 / -0.021 / -0.097 | one_camera few_ball_images movement_not_known level_not_confirmed calibration_scale_not_known |
| `study` | 0.5 m | `full-wedges` | 40 | LW | 24.2 | one camera | estimated / estimated / estimated | -0.094 / 0.013 / -0.033 | one_camera few_ball_images saturated movement_not_known level_not_confirmed calibration_scale_not_known |
| `study` | 0.5 m | `full-wedges` | 44 | LW | 23.5 | one camera | estimated / estimated / estimated | -0.103 / -0.054 / 0.020 | one_camera few_ball_images movement_not_known level_not_confirmed calibration_scale_not_known club_not_found |
| `study` | 0.5 m | `full-wedges` | 50 | GW | 22.4 | one camera | estimated / estimated / estimated | 0.009 / -0.066 / 0.115 | one_camera few_ball_images movement_not_known level_not_confirmed calibration_scale_not_known |
| `study` | 0.5 m | `full-wedges` | 54 | GW | 24.3 | one camera | estimated / estimated / estimated | -0.141 / -0.035 / -0.023 | one_camera few_ball_images movement_not_known level_not_confirmed calibration_scale_not_known |
| `study` | 0.5 m | `full-wedges` | 60 | LW | 17.2 | no result | none / none / none | - / - / - | ball_not_found movement_not_known level_not_confirmed |
| `study` | 0.5 m | `full-wedges` | 61 | PW | 22.7 | one camera | estimated / measured / estimated | -0.108 / -0.070 / -0.038 | one_camera movement_not_known level_not_confirmed launch_outside_window calibration_scale_not_known |
| `study` | 0.5 m | `full-wedges` | 63 | SW | 20.5 | no result | none / none / none | - / - / - | ball_not_found few_ball_images movement_not_known level_not_confirmed |
| `study` | 0.5 m | `full-wedges` | 69 | PW | 22.2 | no result | none / none / none | - / - / - | ball_not_found few_ball_images movement_not_known level_not_confirmed |
| `study` | 0.5 m | `full-wedges` | 74 | GW | 24.0 | one camera | estimated / measured / estimated | -0.113 / -0.077 / 0.038 | one_camera movement_not_known level_not_confirmed launch_outside_window calibration_scale_not_known |
| `study` | 0.5 m | `full-wedges` | 79 | SW | 21.0 | no result | none / none / none | - / - / - | ball_not_found few_ball_images movement_not_known level_not_confirmed |
| `study` | 0.5 m | `full-wedges` | 84 | LW | 21.0 | one camera | none / estimated / none | - / 0.409 / - | one_camera few_ball_images movement_not_known level_not_confirmed calibration_scale_not_known |
| `study` | 0.5 m | `full-wedges` | 87 | SW | 19.1 | no result | none / none / none | - / - / - | ball_not_found few_ball_images movement_not_known level_not_confirmed |
| `study` | 0.5 m | `full-wedges` | 96 | LW | 24.0 | one camera | estimated / estimated / estimated | -0.060 / 0.009 / -0.011 | one_camera few_ball_images saturated movement_not_known level_not_confirmed calibration_scale_not_known |
| `study` | 0.5 m | `full-wedges` | 97 | PW | 23.4 | one camera | estimated / measured / estimated | -0.130 / -0.065 / 0.002 | one_camera saturated movement_not_known level_not_confirmed launch_outside_window calibration_scale_not_known |
| `study` | 0.5 m | `tee-offset` | 15 | PW | 23.6 | one camera | estimated / estimated / estimated | -0.075 / 0.005 / 0.011 | one_camera few_ball_images saturated movement_not_known level_not_confirmed calibration_scale_not_known |
| `study` | 0.5 m | `tee-offset` | 40 | SW | 20.1 | no result | none / none / none | - / - / - | ball_not_found movement_not_known level_not_confirmed |
| `study` | 0.5 m | `tee-offset` | 64 | SW | 22.9 | one camera | estimated / measured / estimated | -0.119 / -0.064 / -0.032 | one_camera movement_not_known level_not_confirmed launch_outside_window calibration_scale_not_known |
| `study` | 0.5 m | `tee-offset` | 80 | SW | 21.7 | no result | none / none / none | - / - / - | ball_not_found movement_not_known level_not_confirmed |
| `study` | 0.7 m | `full-wedges` | 8 | LW | 19.0 | no result | none / none / none | - / - / - | ball_not_found movement_not_known level_not_confirmed |
| `study` | 0.7 m | `full-wedges` | 12 | LW | 17.6 | no result | none / none / none | - / - / - | ball_not_found movement_not_known level_not_confirmed |
| `study` | 0.7 m | `full-wedges` | 19 | SW | 19.7 | no result | none / none / none | - / - / - | ball_not_found movement_not_known level_not_confirmed |
| `study` | 0.7 m | `full-wedges` | 24 | LW | 18.1 | no result | none / none / none | - / - / - | ball_not_found movement_not_known level_not_confirmed |
| `study` | 0.7 m | `full-wedges` | 27 | SW | 23.9 | one camera | estimated / estimated / estimated | -0.008 / 0.012 / 0.020 | one_camera few_ball_images saturated movement_not_known level_not_confirmed calibration_scale_not_known |
| `study` | 0.7 m | `full-wedges` | 35 | SW | 22.8 | one camera | estimated / estimated / estimated | -0.138 / -0.020 / -0.040 | one_camera few_ball_images movement_not_known level_not_confirmed calibration_scale_not_known |
| `study` | 0.7 m | `full-wedges` | 39 | SW | 21.4 | no result | none / none / none | - / - / - | ball_not_found few_ball_images movement_not_known level_not_confirmed |
| `study` | 0.7 m | `full-wedges` | 44 | LW | 23.5 | one camera | estimated / estimated / estimated | -0.097 / -0.026 / -0.003 | one_camera few_ball_images movement_not_known level_not_confirmed calibration_scale_not_known |
| `study` | 0.7 m | `full-wedges` | 50 | GW | 22.4 | no result | none / none / none | - / - / - | ball_not_found few_ball_images movement_not_known level_not_confirmed |
| `study` | 0.7 m | `full-wedges` | 60 | LW | 17.2 | no result | none / none / none | - / - / - | ball_not_found movement_not_known level_not_confirmed |
| `study` | 0.7 m | `full-wedges` | 61 | PW | 22.7 | one camera | estimated / estimated / estimated | -0.013 / -0.004 / -0.142 | one_camera few_ball_images movement_not_known level_not_confirmed calibration_scale_not_known |
| `study` | 0.7 m | `full-wedges` | 63 | SW | 20.5 | no result | none / none / none | - / - / - | ball_not_found few_ball_images movement_not_known level_not_confirmed |
| `study` | 0.7 m | `full-wedges` | 69 | PW | 22.2 | no result | none / none / none | - / - / - | ball_not_found movement_not_known level_not_confirmed |
| `study` | 0.7 m | `full-wedges` | 74 | GW | 24.0 | one camera | estimated / measured / estimated | -0.122 / -0.040 / -0.094 | one_camera saturated movement_not_known level_not_confirmed launch_outside_window calibration_scale_not_known |
| `study` | 0.7 m | `full-wedges` | 76 | LW | 22.2 | no result | none / none / none | - / - / - | ball_not_found movement_not_known level_not_confirmed |
| `study` | 0.7 m | `full-wedges` | 79 | SW | 21.0 | no result | none / none / none | - / - / - | ball_not_found few_ball_images movement_not_known level_not_confirmed |
| `study` | 0.7 m | `full-wedges` | 84 | LW | 21.0 | no result | none / none / none | - / - / - | ball_not_found movement_not_known level_not_confirmed |
| `study` | 0.7 m | `full-wedges` | 87 | SW | 19.1 | no result | none / none / none | - / - / - | ball_not_found movement_not_known level_not_confirmed |
| `study` | 0.7 m | `full-wedges` | 96 | LW | 24.0 | one camera | estimated / measured / estimated | -0.035 / -0.058 / 0.059 | one_camera movement_not_known level_not_confirmed launch_outside_window calibration_scale_not_known |
| `study` | 0.7 m | `full-wedges` | 97 | PW | 23.4 | one camera | estimated / estimated / estimated | 0.074 / -0.001 / 0.140 | one_camera few_ball_images movement_not_known level_not_confirmed calibration_scale_not_known |
| `study` | 0.7 m | `tee-offset` | 15 | PW | 23.6 | one camera | estimated / estimated / estimated | 0.042 / 0.004 / 0.092 | one_camera few_ball_images movement_not_known level_not_confirmed calibration_scale_not_known |
| `study` | 0.7 m | `tee-offset` | 40 | SW | 20.1 | no result | none / none / none | - / - / - | ball_not_found few_ball_images movement_not_known level_not_confirmed |
| `study` | 0.7 m | `tee-offset` | 64 | SW | 22.9 | one camera | estimated / estimated / estimated | -0.019 / 0.006 / 0.050 | one_camera few_ball_images movement_not_known level_not_confirmed calibration_scale_not_known |
| `study` | 0.7 m | `tee-offset` | 80 | SW | 21.7 | one camera | none / estimated / none | - / 0.441 / - | one_camera few_ball_images movement_not_known level_not_confirmed calibration_scale_not_known |
| `study-7` | 0.5 m | `full-driver` | 19 | DR | 71.7 | two cameras | none / none / none | - / - / - | few_ball_images fit_rejected movement_not_known level_not_confirmed |
| `study-7` | 0.5 m | `full-driver` | 73 | DR | 65.9 | two cameras | estimated / estimated / estimated | -3.498 / 0.356 / 0.627 | few_ball_images movement_not_known level_not_confirmed radius_contradiction launch_outside_window |
| `study-7` | 0.5 m | `full-driver` | 98 | DR | 69.9 | two cameras | none / none / none | - / - / - | few_ball_images fit_rejected movement_not_known level_not_confirmed |
| `study-7` | 0.5 m | `full-wedges` | 12 | LW | 17.6 | no result | none / none / none | - / - / - | ball_not_found few_ball_images movement_not_known level_not_confirmed |
| `study-7` | 0.5 m | `full-wedges` | 24 | LW | 18.1 | two cameras | estimated / estimated / estimated | 0.959 / 0.223 / 1.319 | few_ball_images movement_not_known level_not_confirmed |
| `study-7` | 0.5 m | `full-wedges` | 60 | LW | 17.2 | two cameras | estimated / estimated / estimated | 1.295 / 0.031 / 1.847 | few_ball_images movement_not_known level_not_confirmed |
| `study-7` | 0.5 m | `full-wedges` | 63 | SW | 20.5 | one camera | estimated / measured / estimated | -0.159 / -0.073 / -0.041 | one_camera movement_not_known level_not_confirmed launch_outside_window calibration_scale_not_known |
| `study-7` | 0.5 m | `full-wedges` | 79 | SW | 21.0 | one camera | estimated / estimated / estimated | -0.142 / -0.039 / -0.079 | one_camera few_ball_images movement_not_known level_not_confirmed calibration_scale_not_known |
| `study-7` | 0.5 m | `full-wedges` | 84 | LW | 21.0 | one camera | estimated / measured / estimated | -0.125 / -0.076 / 0.047 | one_camera saturated movement_not_known level_not_confirmed launch_outside_window calibration_scale_not_known |
| `study-7` | 0.5 m | `tee-offset` | 40 | SW | 20.1 | one camera | estimated / estimated / estimated | -0.078 / -0.071 / 0.049 | one_camera few_ball_images movement_not_known level_not_confirmed calibration_scale_not_known |
| `study-7` | 0.7 m | `full-wedges` | 12 | LW | 17.6 | no result | none / none / none | - / - / - | ball_not_found few_ball_images movement_not_known level_not_confirmed |
| `study-7` | 0.7 m | `full-wedges` | 24 | LW | 18.1 | no result | none / none / none | - / - / - | ball_not_found movement_not_known level_not_confirmed |
| `study-7` | 0.7 m | `full-wedges` | 60 | LW | 17.2 | no result | none / none / none | - / - / - | ball_not_found few_ball_images movement_not_known level_not_confirmed |
| `study-7` | 0.7 m | `full-wedges` | 63 | SW | 20.5 | one camera | estimated / measured / estimated | 1.603 / -0.862 / 5.960 | one_camera movement_not_known level_not_confirmed launch_outside_window calibration_scale_not_known |
| `study-7` | 0.7 m | `full-wedges` | 79 | SW | 21.0 | one camera | estimated / estimated / estimated | 0.030 / -0.009 / 0.126 | one_camera few_ball_images saturated movement_not_known level_not_confirmed calibration_scale_not_known |
| `study-7` | 0.7 m | `full-wedges` | 87 | SW | 19.1 | two cameras | estimated / estimated / estimated | 0.589 / -0.085 / 0.526 | few_ball_images movement_not_known level_not_confirmed |
| `study-7` | 0.7 m | `tee-offset` | 40 | SW | 20.1 | one camera | estimated / estimated / estimated | -0.149 / -0.033 / -0.157 | one_camera movement_not_known level_not_confirmed calibration_scale_not_known |
