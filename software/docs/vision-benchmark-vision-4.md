# Vision 4 benchmark: ball speed and launch angles

**Versions of this report:** analysis 0.11.0, settings 0.10.0, detector classic 1.9.0 (4000 shots).

This document is the error report of task V4-T7 (issue #89). A command makes it: do not edit it by hand. To make it again, run the command of section 1 (vision-design.md section 12.5.2, `software/host/README.md`). The data tables are in [`vision-benchmark-vision-4/`](vision-benchmark-vision-4/): `shots.csv` (one row for each shot), `cells.csv` (the table of section 2) and `run.json` (the run).

Limit: synthetic shot data proves the calculations only. The images and the truth come from a model. A real ball that moves has no second source at this time. A real camera, a real strobe and a real time error can give errors that this report does not show (vision plan, section 7).

## 1. The run

| Item | Value |
| --- | --- |
| Part | `full`: The full run: all the shots of the sets of full swings, of the difficult sets and of the sets with the objects of a real swing, full size. |
| Versions | analysis 0.11.0, settings 0.10.0, detector classic 1.9.0 (4000 shots) |
| Commit | `a601a0518062baad9b826784cf494d6a8f6d709e` |
| Date (UTC) | 2026-12-25T14:14:54Z |
| Profiles | `study`, `study-7`, `measured` |
| Distances | 0.5 m, 0.7 m |
| Image size | 1280 x 800 |
| Shots | 4000 |
| Sessions | 46 of 46 |
| Sets and seeds (set seed, session seeds) | `full-driver` 72001 (profiles `study`, `study-7`; sessions 720011000, 720011200, 720012000, 720012200); `full-woods` 72002 (profiles `study`, `study-7`; sessions 720021000, 720021200, 720022000, 720022200); `full-hybrids` 72003 (profiles `study`, `study-7`; sessions 720031000, 720031200, 720032000, 720032200); `full-irons` 72004 (profiles `study`, `study-7`; sessions 720041000, 720041200, 720042000, 720042200); `full-wedges` 72005 (profiles `study`, `study-7`; sessions 720051000, 720051200, 720052000, 720052200); `tee-offset` 72102 (profiles `study`, `study-7`; sessions 721021000, 721021200, 721022000, 721022200); `difficult-glare` 72105 (profiles `study`, `study-7`; sessions 721051000, 721051200, 721052000, 721052200); `difficult-round` 72106 (profiles `study`, `study-7`; sessions 721061000, 721061200, 721062000, 721062200); `difficult-out` 72107 (profiles `study`, `study-7`; sessions 721071000, 721071200, 721072000, 721072200); `full-scene` 72113 (profiles `measured`; sessions 721133000, 721133200); `club-cover` 72108 (profiles `study`, `study-7`; sessions 721081000, 721081200, 721082000, 721082200); `two-images` 72109 (profiles `study`, `study-7`; sessions 721091000, 721091200, 721092000, 721092200) |
| Time | 1055 s on 4 processes (analysis 3965 s; render 21222 s, of which 0 s in this run (the other sessions were made by an earlier run: the time is from the index of the work folder); the analysis and the render are sums of the processes) |
| Platform | Linux x86_64, Python 3.13.18 |
| Computer | Intel(R) Xeon(R) Processor @ 2.30GHz, 4 logical processors |
| Command | `flopshot-benchmark-v4 run --part full --distance 0.5,0.7 --jobs 4` |
| Note | The baseline of issue #416. The sessions were rendered before this run on the same computer (a cloud computer, Linux) from the seeds of the benchmark; this run made only the analysis, with 4 processes and no other work on the computer, thus the times of the analysis have no render at the same time. |

## 2. Result against the targets

The targets (vision-plan.md section 5, Vision 4): ball speed error less than 1 %, VLA and HLA errors less than 0.5°, for 95 of 100 shots, at 0.5 m and at 0.7 m. A result from one camera only does not count.

- Reading (a): the result comes from the two cameras and the three errors are less than the limits, whatever the status of the values.
- Reading (b): reading (a), and the three values have the status `measured`. This is the rule of the targets of the benchmark (shot record format, sections 12.4 and 12.8) and of the "Complete when".
- Required: the rule "95 of 100" applied to the number of shots of the row.
- Measured outside: shots with a `measured` value from the two cameras outside its limit (must be 0).
- Speed z: the `measured` ball speeds from the two cameras, error / uncertainty (value minus truth, divided by the uncertainty): their number, the RMS, and the number above 3 in absolute value. An honest uncertainty gives an RMS of 1 or less and few above 3.
- Complete when: "yes" for the sets of full swings; the difficult sets are reported only.
- The sets with the objects of a real swing are in section 7, not in this section.

**Result:** reading (b) obeys "95 of 100" in 19 of 24 rows of the "Complete when" (reading (a): 23 of 24). Shots with a `measured` value outside its limit: 0. `measured` ball speeds with |error / uncertainty| above 3: 0 of 2948. The flash count as a cause (issue #231, section 6): 12 of 12 rows at 0.5 m obey "2 of 100 or fewer" (the largest count of a row: 0). The causes `radius_contradiction` and `few_ball_images` (issue #241, section 6): 12 of 12 rows at 0.7 m obey "2 of 100 or fewer" (the largest count of a row: 1).

**The sets with the objects of a real swing** (section 7; not in the result above): 1000 shots, reading (a) 15, reading (b) 1. Shots with a `measured` value outside its limit: 7.

| Profile | D | Set | Shots | Two cameras | One camera | No result | (a) all three | (b) all three | (b) speed / VLA / HLA | Measured outside | Speed z: n / RMS / > 3 | Required | (a) | (b) | Complete when |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | 0.5 m | `full-driver` | 100 | 100 | 0 | 0 | 100 | 100 | 100 / 100 / 100 | 0 | 100 / 0.07 / 0 | 95 | pass | pass | yes |
| `study` | 0.5 m | `full-woods` | 100 | 100 | 0 | 0 | 100 | 100 | 100 / 100 / 100 | 0 | 100 / 0.05 / 0 | 95 | pass | pass | yes |
| `study` | 0.5 m | `full-hybrids` | 100 | 100 | 0 | 0 | 100 | 100 | 100 / 100 / 100 | 0 | 100 / 0.04 / 0 | 95 | pass | pass | yes |
| `study` | 0.5 m | `full-irons` | 100 | 100 | 0 | 0 | 100 | 100 | 100 / 100 / 100 | 0 | 100 / 0.05 / 0 | 95 | pass | pass | yes |
| `study` | 0.5 m | `full-wedges` | 100 | 98 | 2 | 0 | 98 | 98 | 98 / 98 / 98 | 0 | 98 / 0.15 / 0 | 95 | pass | pass | yes |
| `study` | 0.5 m | `tee-offset` | 100 | 98 | 0 | 2 | 96 | 95 | 96 / 98 / 97 | 0 | 96 / 0.08 / 0 | 95 | pass | pass | yes |
| `study` | 0.5 m | `difficult-glare` | 50 | 49 | 1 | 0 | 49 | 46 | 49 / 49 / 46 | 0 | 49 / 0.19 / 0 | 48 | pass | fail | no |
| `study` | 0.5 m | `difficult-round` | 50 | 45 | 4 | 1 | 42 | 40 | 41 / 44 / 40 | 0 | 41 / 0.18 / 0 | 48 | fail | fail | no |
| `study` | 0.5 m | `difficult-out` | 50 | 50 | 0 | 0 | 50 | 49 | 49 / 49 / 49 | 0 | 49 / 0.04 / 0 | 48 | pass | pass | no |
| `study` | 0.5 m | **all full swings** | 600 | 596 | 2 | 2 | 594 | 593 | 594 / 596 / 595 | 0 | 594 / 0.08 / 0 | 570 | pass | pass | yes |
| `study` | 0.7 m | `full-driver` | 100 | 100 | 0 | 0 | 100 | 100 | 100 / 100 / 100 | 0 | 100 / 0.03 / 0 | 95 | pass | pass | yes |
| `study` | 0.7 m | `full-woods` | 100 | 100 | 0 | 0 | 100 | 100 | 100 / 100 / 100 | 0 | 100 / 0.02 / 0 | 95 | pass | pass | yes |
| `study` | 0.7 m | `full-hybrids` | 100 | 100 | 0 | 0 | 100 | 100 | 100 / 100 / 100 | 0 | 100 / 0.02 / 0 | 95 | pass | pass | yes |
| `study` | 0.7 m | `full-irons` | 100 | 100 | 0 | 0 | 100 | 100 | 100 / 100 / 100 | 0 | 100 / 0.02 / 0 | 95 | pass | pass | yes |
| `study` | 0.7 m | `full-wedges` | 100 | 98 | 2 | 0 | 98 | 78 | 98 / 98 / 78 | 0 | 98 / 0.21 / 0 | 95 | pass | fail | yes |
| `study` | 0.7 m | `tee-offset` | 100 | 99 | 1 | 0 | 99 | 93 | 99 / 99 / 93 | 0 | 99 / 0.03 / 0 | 95 | pass | fail | yes |
| `study` | 0.7 m | `difficult-glare` | 50 | 49 | 1 | 0 | 49 | 38 | 49 / 49 / 38 | 0 | 49 / 0.19 / 0 | 48 | pass | fail | no |
| `study` | 0.7 m | `difficult-round` | 50 | 48 | 2 | 0 | 47 | 36 | 42 / 42 / 36 | 0 | 42 / 0.16 / 0 | 48 | fail | fail | no |
| `study` | 0.7 m | `difficult-out` | 50 | 50 | 0 | 0 | 50 | 50 | 50 / 50 / 50 | 0 | 50 / 0.01 / 0 | 48 | pass | pass | no |
| `study` | 0.7 m | **all full swings** | 600 | 597 | 3 | 0 | 597 | 571 | 597 / 597 / 571 | 0 | 597 / 0.09 / 0 | 570 | pass | pass | yes |
| `study-7` | 0.5 m | `full-driver` | 100 | 100 | 0 | 0 | 93 | 93 | 93 / 100 / 100 | 0 | 93 / 0.06 / 0 | 95 | fail | fail | yes |
| `study-7` | 0.5 m | `full-woods` | 100 | 100 | 0 | 0 | 100 | 100 | 100 / 100 / 100 | 0 | 100 / 0.05 / 0 | 95 | pass | pass | yes |
| `study-7` | 0.5 m | `full-hybrids` | 100 | 100 | 0 | 0 | 100 | 100 | 100 / 100 / 100 | 0 | 100 / 0.05 / 0 | 95 | pass | pass | yes |
| `study-7` | 0.5 m | `full-irons` | 100 | 100 | 0 | 0 | 100 | 100 | 100 / 100 / 100 | 0 | 100 / 0.05 / 0 | 95 | pass | pass | yes |
| `study-7` | 0.5 m | `full-wedges` | 100 | 100 | 0 | 0 | 100 | 97 | 100 / 100 / 97 | 0 | 100 / 0.09 / 0 | 95 | pass | pass | yes |
| `study-7` | 0.5 m | `tee-offset` | 100 | 100 | 0 | 0 | 96 | 95 | 96 / 100 / 99 | 0 | 96 / 0.06 / 0 | 95 | pass | pass | yes |
| `study-7` | 0.5 m | `difficult-glare` | 50 | 50 | 0 | 0 | 49 | 47 | 49 / 50 / 47 | 0 | 49 / 0.16 / 0 | 48 | pass | fail | no |
| `study-7` | 0.5 m | `difficult-round` | 50 | 49 | 1 | 0 | 46 | 37 | 45 / 48 / 38 | 0 | 45 / 0.11 / 0 | 48 | fail | fail | no |
| `study-7` | 0.5 m | `difficult-out` | 50 | 50 | 0 | 0 | 50 | 50 | 50 / 50 / 50 | 0 | 50 / 0.04 / 0 | 48 | pass | pass | no |
| `study-7` | 0.5 m | **all full swings** | 600 | 600 | 0 | 0 | 589 | 585 | 589 / 600 / 596 | 0 | 589 / 0.06 / 0 | 570 | pass | pass | yes |
| `study-7` | 0.7 m | `full-driver` | 100 | 100 | 0 | 0 | 100 | 100 | 100 / 100 / 100 | 0 | 100 / 0.03 / 0 | 95 | pass | pass | yes |
| `study-7` | 0.7 m | `full-woods` | 100 | 100 | 0 | 0 | 100 | 100 | 100 / 100 / 100 | 0 | 100 / 0.03 / 0 | 95 | pass | pass | yes |
| `study-7` | 0.7 m | `full-hybrids` | 100 | 100 | 0 | 0 | 100 | 99 | 99 / 99 / 99 | 0 | 99 / 0.02 / 0 | 95 | pass | pass | yes |
| `study-7` | 0.7 m | `full-irons` | 100 | 100 | 0 | 0 | 100 | 98 | 100 / 100 / 98 | 0 | 100 / 0.03 / 0 | 95 | pass | pass | yes |
| `study-7` | 0.7 m | `full-wedges` | 100 | 100 | 0 | 0 | 100 | 61 | 100 / 100 / 61 | 0 | 100 / 0.12 / 0 | 95 | pass | fail | yes |
| `study-7` | 0.7 m | `tee-offset` | 100 | 100 | 0 | 0 | 100 | 88 | 99 / 99 / 88 | 0 | 99 / 0.03 / 0 | 95 | pass | fail | yes |
| `study-7` | 0.7 m | `difficult-glare` | 50 | 50 | 0 | 0 | 49 | 35 | 49 / 50 / 35 | 0 | 49 / 0.18 / 0 | 48 | pass | fail | no |
| `study-7` | 0.7 m | `difficult-round` | 50 | 50 | 0 | 0 | 48 | 36 | 47 / 48 / 36 | 0 | 47 / 0.18 / 0 | 48 | pass | fail | no |
| `study-7` | 0.7 m | `difficult-out` | 50 | 50 | 0 | 0 | 50 | 50 | 50 / 50 / 50 | 0 | 50 / 0.02 / 0 | 48 | pass | pass | no |
| `study-7` | 0.7 m | **all full swings** | 600 | 600 | 0 | 0 | 600 | 546 | 598 / 598 / 546 | 0 | 598 / 0.05 / 0 | 570 | pass | fail | yes |

## 3. Status and errors of each value

The sets of full swings together. The status counts are of all the shots. The errors are of the values with a number from the two cameras (any status): speed in percent, VLA and HLA in degrees. "Measured, max": the largest error of a `measured` value. "Measured, one camera": `measured` values of a result from one camera (they do not count).

| Profile | D | Value | Measured | Estimated | None | Measured, one camera | RMS | 95th percentile | Max | Measured, max | Limit |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | 0.5 m | speed | 594 | 2 | 4 | 0 | 0.008 | 0.013 | 0.119 | 0.119 | 1 % |
| `study` | 0.5 m | VLA | 596 | 2 | 2 | 0 | 0.010 | 0.005 | 0.085 | 0.085 | 0.5° |
| `study` | 0.5 m | HLA | 595 | 3 | 2 | 0 | 0.017 | 0.028 | 0.109 | 0.109 | 0.5° |
| `study` | 0.7 m | speed | 597 | 3 | 0 | 0 | 0.011 | 0.008 | 0.185 | 0.185 | 1 % |
| `study` | 0.7 m | VLA | 597 | 3 | 0 | 0 | 0.011 | 0.003 | 0.125 | 0.125 | 0.5° |
| `study` | 0.7 m | HLA | 571 | 29 | 0 | 0 | 0.022 | 0.022 | 0.360 | 0.076 | 0.5° |
| `study-7` | 0.5 m | speed | 589 | 0 | 11 | 0 | 0.007 | 0.013 | 0.056 | 0.056 | 1 % |
| `study-7` | 0.5 m | VLA | 600 | 0 | 0 | 0 | 0.007 | 0.004 | 0.106 | 0.106 | 0.5° |
| `study-7` | 0.5 m | HLA | 596 | 4 | 0 | 0 | 0.018 | 0.022 | 0.277 | 0.130 | 0.5° |
| `study-7` | 0.7 m | speed | 598 | 2 | 0 | 0 | 0.008 | 0.008 | 0.126 | 0.126 | 1 % |
| `study-7` | 0.7 m | VLA | 598 | 2 | 0 | 0 | 0.008 | 0.003 | 0.134 | 0.134 | 0.5° |
| `study-7` | 0.7 m | HLA | 546 | 54 | 0 | 0 | 0.012 | 0.021 | 0.074 | 0.049 | 0.5° |

## 4. Error against the ball speed

The sets of full swings together, in bins of the true ball speed. p95: the 95th percentile of the absolute error of the two-camera values; max: the largest.

| Profile | D | Ball speed | Shots | Two cameras | (a) | (b) | Speed p95 / max, % | VLA p95 / max, ° | HLA p95 / max, ° |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | 0.5 m | 0 to 30 m/s | 67 | 63 | 63 | 62 | 0.026 / 0.119 | 0.060 / 0.085 | 0.091 / 0.109 |
| `study` | 0.5 m | 30 to 40 m/s | 140 | 140 | 140 | 140 | 0.008 / 0.012 | 0.003 / 0.009 | 0.016 / 0.023 |
| `study` | 0.5 m | 40 to 50 m/s | 179 | 179 | 179 | 179 | 0.010 / 0.027 | 0.002 / 0.017 | 0.015 / 0.063 |
| `study` | 0.5 m | 50 to 60 m/s | 125 | 125 | 125 | 125 | 0.014 / 0.024 | 0.003 / 0.005 | 0.021 / 0.035 |
| `study` | 0.5 m | 60 to 70 m/s | 72 | 72 | 72 | 72 | 0.015 / 0.026 | 0.003 / 0.008 | 0.023 / 0.033 |
| `study` | 0.5 m | 70 m/s or more | 17 | 17 | 15 | 15 | 0.026 / 0.036 | 0.004 / 0.006 | 0.031 / 0.040 |
| `study` | 0.7 m | 0 to 30 m/s | 67 | 64 | 64 | 38 | 0.070 / 0.185 | 0.058 / 0.125 | 0.075 / 0.360 |
| `study` | 0.7 m | 30 to 40 m/s | 140 | 140 | 140 | 140 | 0.006 / 0.009 | 0.003 / 0.006 | 0.020 / 0.031 |
| `study` | 0.7 m | 40 to 50 m/s | 179 | 179 | 179 | 179 | 0.005 / 0.009 | 0.002 / 0.004 | 0.015 / 0.018 |
| `study` | 0.7 m | 50 to 60 m/s | 125 | 125 | 125 | 125 | 0.007 / 0.011 | 0.002 / 0.005 | 0.015 / 0.024 |
| `study` | 0.7 m | 60 to 70 m/s | 72 | 72 | 72 | 72 | 0.010 / 0.014 | 0.002 / 0.004 | 0.016 / 0.022 |
| `study` | 0.7 m | 70 m/s or more | 17 | 17 | 17 | 17 | 0.011 / 0.011 | 0.003 / 0.003 | 0.015 / 0.017 |
| `study-7` | 0.5 m | 0 to 30 m/s | 67 | 67 | 67 | 63 | 0.024 / 0.056 | 0.048 / 0.106 | 0.067 / 0.277 |
| `study-7` | 0.5 m | 30 to 40 m/s | 140 | 140 | 140 | 140 | 0.007 / 0.011 | 0.002 / 0.004 | 0.014 / 0.020 |
| `study-7` | 0.5 m | 40 to 50 m/s | 179 | 179 | 179 | 179 | 0.008 / 0.018 | 0.002 / 0.006 | 0.014 / 0.018 |
| `study-7` | 0.5 m | 50 to 60 m/s | 125 | 125 | 125 | 125 | 0.013 / 0.018 | 0.003 / 0.004 | 0.021 / 0.028 |
| `study-7` | 0.5 m | 60 to 70 m/s | 72 | 72 | 66 | 66 | 0.019 / 0.027 | 0.004 / 0.006 | 0.024 / 0.044 |
| `study-7` | 0.5 m | 70 m/s or more | 17 | 17 | 12 | 12 | 0.023 / 0.026 | 0.005 / 0.006 | 0.028 / 0.040 |
| `study-7` | 0.7 m | 0 to 30 m/s | 67 | 67 | 67 | 17 | 0.018 / 0.126 | 0.045 / 0.134 | 0.039 / 0.074 |
| `study-7` | 0.7 m | 30 to 40 m/s | 140 | 140 | 140 | 136 | 0.006 / 0.008 | 0.003 / 0.005 | 0.019 / 0.033 |
| `study-7` | 0.7 m | 40 to 50 m/s | 179 | 179 | 179 | 179 | 0.007 / 0.011 | 0.002 / 0.004 | 0.015 / 0.018 |
| `study-7` | 0.7 m | 50 to 60 m/s | 125 | 125 | 125 | 125 | 0.007 / 0.016 | 0.003 / 0.003 | 0.013 / 0.017 |
| `study-7` | 0.7 m | 60 to 70 m/s | 72 | 72 | 72 | 72 | 0.011 / 0.012 | 0.003 / 0.010 | 0.018 / 0.049 |
| `study-7` | 0.7 m | 70 m/s or more | 17 | 17 | 17 | 17 | 0.013 / 0.018 | 0.003 / 0.004 | 0.013 / 0.013 |

## 5. Error against the tee position

The set `tee-offset`, in bins of the position of the ball at rest in the fixture frame (X along the target line, Y across it; from `truth.json`).

| Profile | D | Tee X | Shots | Two cameras | (a) | (b) | Speed p95 / max, % | VLA p95 / max, ° | HLA p95 / max, ° |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | 0.5 m | below -40 mm | 22 | 22 | 22 | 21 | 0.009 / 0.009 | 0.003 / 0.004 | 0.015 / 0.021 |
| `study` | 0.5 m | -40 to 0 mm | 27 | 27 | 27 | 27 | 0.010 / 0.010 | 0.003 / 0.004 | 0.016 / 0.018 |
| `study` | 0.5 m | 0 to 40 mm | 20 | 18 | 18 | 18 | 0.010 / 0.010 | 0.002 / 0.003 | 0.020 / 0.030 |
| `study` | 0.5 m | 40 to 70 mm | 15 | 15 | 14 | 14 | 0.016 / 0.019 | 0.014 / 0.035 | 0.052 / 0.095 |
| `study` | 0.5 m | 70 mm or more | 16 | 16 | 15 | 15 | 0.028 / 0.030 | 0.019 / 0.028 | 0.066 / 0.076 |
| `study` | 0.7 m | below -40 mm | 27 | 27 | 27 | 25 | 0.010 / 0.012 | 0.005 / 0.006 | 0.025 / 0.028 |
| `study` | 0.7 m | -40 to 0 mm | 23 | 23 | 23 | 22 | 0.006 / 0.006 | 0.003 / 0.005 | 0.017 / 0.026 |
| `study` | 0.7 m | 0 to 40 mm | 19 | 18 | 18 | 17 | 0.008 / 0.014 | 0.011 / 0.054 | 0.021 / 0.026 |
| `study` | 0.7 m | 40 to 70 mm | 16 | 16 | 16 | 15 | 0.007 / 0.007 | 0.008 / 0.028 | 0.030 / 0.055 |
| `study` | 0.7 m | 70 mm or more | 15 | 15 | 15 | 14 | 0.010 / 0.014 | 0.008 / 0.021 | 0.035 / 0.061 |
| `study-7` | 0.5 m | below -40 mm | 22 | 22 | 22 | 22 | 0.010 / 0.016 | 0.002 / 0.003 | 0.017 / 0.018 |
| `study-7` | 0.5 m | -40 to 0 mm | 27 | 27 | 26 | 26 | 0.009 / 0.009 | 0.002 / 0.002 | 0.019 / 0.020 |
| `study-7` | 0.5 m | 0 to 40 mm | 20 | 20 | 20 | 19 | 0.013 / 0.046 | 0.005 / 0.015 | 0.027 / 0.277 |
| `study-7` | 0.5 m | 40 to 70 mm | 15 | 15 | 14 | 14 | 0.009 / 0.013 | 0.004 / 0.005 | 0.016 / 0.019 |
| `study-7` | 0.5 m | 70 mm or more | 16 | 16 | 14 | 14 | 0.012 / 0.014 | 0.004 / 0.005 | 0.018 / 0.019 |
| `study-7` | 0.7 m | below -40 mm | 27 | 27 | 27 | 24 | 0.008 / 0.009 | 0.003 / 0.003 | 0.016 / 0.027 |
| `study-7` | 0.7 m | -40 to 0 mm | 23 | 23 | 23 | 21 | 0.003 / 0.006 | 0.003 / 0.004 | 0.031 / 0.034 |
| `study-7` | 0.7 m | 0 to 40 mm | 19 | 19 | 19 | 15 | 0.010 / 0.011 | 0.010 / 0.014 | 0.022 / 0.049 |
| `study-7` | 0.7 m | 40 to 70 mm | 16 | 16 | 16 | 15 | 0.009 / 0.018 | 0.003 / 0.003 | 0.018 / 0.022 |
| `study-7` | 0.7 m | 70 mm or more | 15 | 15 | 15 | 13 | 0.008 / 0.009 | 0.002 / 0.003 | 0.022 / 0.023 |

| Profile | D | Tee Y | Shots | Two cameras | (a) | (b) | Speed p95 / max, % | VLA p95 / max, ° | HLA p95 / max, ° |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | 0.5 m | below -25 mm | 25 | 23 | 21 | 21 | 0.011 / 0.012 | 0.003 / 0.005 | 0.015 / 0.033 |
| `study` | 0.5 m | -25 to 0 mm | 24 | 24 | 24 | 24 | 0.012 / 0.024 | 0.005 / 0.005 | 0.015 / 0.019 |
| `study` | 0.5 m | 0 to 25 mm | 31 | 31 | 31 | 31 | 0.017 / 0.030 | 0.015 / 0.035 | 0.047 / 0.095 |
| `study` | 0.5 m | 25 mm or more | 20 | 20 | 20 | 19 | 0.011 / 0.027 | 0.005 / 0.017 | 0.031 / 0.063 |
| `study` | 0.7 m | below -25 mm | 25 | 24 | 24 | 23 | 0.007 / 0.009 | 0.002 / 0.054 | 0.022 / 0.026 |
| `study` | 0.7 m | -25 to 0 mm | 24 | 24 | 24 | 24 | 0.010 / 0.012 | 0.004 / 0.005 | 0.023 / 0.026 |
| `study` | 0.7 m | 0 to 25 mm | 31 | 31 | 31 | 29 | 0.011 / 0.014 | 0.013 / 0.028 | 0.041 / 0.061 |
| `study` | 0.7 m | 25 mm or more | 20 | 20 | 20 | 17 | 0.004 / 0.007 | 0.002 / 0.005 | 0.023 / 0.028 |
| `study-7` | 0.5 m | below -25 mm | 25 | 25 | 22 | 21 | 0.013 / 0.046 | 0.004 / 0.015 | 0.018 / 0.277 |
| `study-7` | 0.5 m | -25 to 0 mm | 24 | 24 | 24 | 24 | 0.011 / 0.014 | 0.003 / 0.004 | 0.017 / 0.019 |
| `study-7` | 0.5 m | 0 to 25 mm | 31 | 31 | 30 | 30 | 0.009 / 0.010 | 0.004 / 0.005 | 0.017 / 0.020 |
| `study-7` | 0.5 m | 25 mm or more | 20 | 20 | 20 | 20 | 0.009 / 0.016 | 0.002 / 0.003 | 0.018 / 0.019 |
| `study-7` | 0.7 m | below -25 mm | 25 | 25 | 25 | 22 | 0.010 / 0.018 | 0.003 / 0.014 | 0.016 / 0.022 |
| `study-7` | 0.7 m | -25 to 0 mm | 24 | 24 | 24 | 22 | 0.009 / 0.010 | 0.003 / 0.010 | 0.026 / 0.049 |
| `study-7` | 0.7 m | 0 to 25 mm | 31 | 31 | 31 | 28 | 0.006 / 0.008 | 0.002 / 0.003 | 0.022 / 0.033 |
| `study-7` | 0.7 m | 25 mm or more | 20 | 20 | 20 | 16 | 0.004 / 0.004 | 0.003 / 0.004 | 0.020 / 0.034 |

## 6. Why shots are not inside

The shots of the sets of full swings that are not inside by reading (b), by cause. "estimated: <names>": the three errors are inside the limits, but a value has the status `estimated`; the names are the causes of the quality step (`quality.causes`) of the ball speed, the VLA and the HLA (not the causes of the club speed, for example `few_club_images`) and `sigma_<value>` (the uncertainty is more than the "measured" limit of vision-design.md section 10.2); the flags only if there is no cause of these two kinds. "estimated, no cause given": the result gives no cause. "one camera": a result from one camera with values. "no result": no result, a result `failed` or no value. "no ball speed: <names>" (also "no VLA", "no HLA"): a result from the two cameras without this value; the names are the causes of the result (`quality.causes`). Since analysis 0.11.0 (issue #415, pull request #454) a fit of 2 ball positions whose flash spacing is ambiguous gives no ball speed, because the speed can be wrong by a whole factor; it keeps the VLA and the HLA, and its cause is `spacing_ambiguous`. "no value": a result from the two cameras without the three values.

| Profile | D | Cause | Shots |
| --- | --- | --- | --- |
| `study` | 0.5 m | no ball speed: spacing_ambiguous | 2 |
| `study` | 0.5 m | no result | 2 |
| `study` | 0.5 m | one camera | 2 |
| `study` | 0.5 m | estimated: sigma_HLA | 1 |
| `study` | 0.7 m | estimated: sigma_HLA | 26 |
| `study` | 0.7 m | one camera | 3 |
| `study-7` | 0.5 m | no ball speed: spacing_ambiguous | 11 |
| `study-7` | 0.5 m | estimated: sigma_HLA | 4 |
| `study-7` | 0.7 m | estimated: sigma_HLA | 52 |
| `study-7` | 0.7 m | estimated: few_ball_images | 2 |

The cause `few_ball_images` in the sets of full swings, counted in three ways: "only cause": the row "estimated: few_ball_images" above; "with an estimated value": the cause is in the result and a value of the three is `estimated`; "flag": the flag `few_ball_images` is in the result.

| Profile | D | Only cause | With an estimated value | Flag |
| --- | --- | --- | --- | --- |
| `study` | 0.5 m | 0 | 1 | 356 |
| `study` | 0.7 m | 0 | 1 | 13 |
| `study-7` | 0.5 m | 0 | 0 | 280 |
| `study-7` | 0.7 m | 2 | 2 | 7 |

The flash count as a cause (issue #231). The shots of the two cameras that are not inside by reading (b) and have the cause `few_ball_images`, by their reasons (the column `ambiguous_reasons` of `shots.csv`: the reasons of the associate step, vision-design.md section 8.2 step 5, and the reason `spacing` of the fit, section 8.8, issue #415). Each shot is in one column, the first that applies: `unused-on-path` (a detection on the path that no flash explains: a cause of the detector, issue #100; also together with other reasons); `launch-at-flash` (also together with `rival`; the rule of the rival assignments does not apply, the shot stays `estimated`); "`rival` only" (the flash count is a cause: rival flash numberings are the only reason); "other" (also `rival` together with `spacing`). The rule of issue #231 (rule 3 of the check): the column "`rival` only" is 2 of 100 shots or fewer in each row at 0.5 m. The rows of the other distances are not in the rule.

| Profile | D | Set | Shots | Failed, `few_ball_images` | `rival` only | `unused-on-path` | `launch-at-flash` | Other | Reasons not known | Rule |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | 0.5 m | `full-driver` | 100 | 0 | 0 | 0 | 0 | 0 | 0 | pass |
| `study` | 0.5 m | `full-woods` | 100 | 0 | 0 | 0 | 0 | 0 | 0 | pass |
| `study` | 0.5 m | `full-hybrids` | 100 | 0 | 0 | 0 | 0 | 0 | 0 | pass |
| `study` | 0.5 m | `full-irons` | 100 | 0 | 0 | 0 | 0 | 0 | 0 | pass |
| `study` | 0.5 m | `full-wedges` | 100 | 0 | 0 | 0 | 0 | 0 | 0 | pass |
| `study` | 0.5 m | `tee-offset` | 100 | 0 | 0 | 0 | 0 | 0 | 0 | pass |
| `study` | 0.7 m | `full-driver` | 100 | 0 | 0 | 0 | 0 | 0 | 0 | - |
| `study` | 0.7 m | `full-woods` | 100 | 0 | 0 | 0 | 0 | 0 | 0 | - |
| `study` | 0.7 m | `full-hybrids` | 100 | 0 | 0 | 0 | 0 | 0 | 0 | - |
| `study` | 0.7 m | `full-irons` | 100 | 0 | 0 | 0 | 0 | 0 | 0 | - |
| `study` | 0.7 m | `full-wedges` | 100 | 0 | 0 | 0 | 0 | 0 | 0 | - |
| `study` | 0.7 m | `tee-offset` | 100 | 0 | 0 | 0 | 0 | 0 | 0 | - |
| `study-7` | 0.5 m | `full-driver` | 100 | 0 | 0 | 0 | 0 | 0 | 0 | pass |
| `study-7` | 0.5 m | `full-woods` | 100 | 0 | 0 | 0 | 0 | 0 | 0 | pass |
| `study-7` | 0.5 m | `full-hybrids` | 100 | 0 | 0 | 0 | 0 | 0 | 0 | pass |
| `study-7` | 0.5 m | `full-irons` | 100 | 0 | 0 | 0 | 0 | 0 | 0 | pass |
| `study-7` | 0.5 m | `full-wedges` | 100 | 0 | 0 | 0 | 0 | 0 | 0 | pass |
| `study-7` | 0.5 m | `tee-offset` | 100 | 0 | 0 | 0 | 0 | 0 | 0 | pass |
| `study-7` | 0.7 m | `full-driver` | 100 | 0 | 0 | 0 | 0 | 0 | 0 | - |
| `study-7` | 0.7 m | `full-woods` | 100 | 0 | 0 | 0 | 0 | 0 | 0 | - |
| `study-7` | 0.7 m | `full-hybrids` | 100 | 1 | 0 | 0 | 1 | 0 | 0 | - |
| `study-7` | 0.7 m | `full-irons` | 100 | 0 | 0 | 0 | 0 | 0 | 0 | - |
| `study-7` | 0.7 m | `full-wedges` | 100 | 0 | 0 | 0 | 0 | 0 | 0 | - |
| `study-7` | 0.7 m | `tee-offset` | 100 | 1 | 0 | 0 | 1 | 0 | 0 | - |

The causes `radius_contradiction` and `few_ball_images` (issue #241). The shots of the two cameras that are not inside by reading (b) and have one of these causes for the ball speed, the VLA or the HLA. The rule of issue #241 (rule 4 of the check): the total is 2 of 100 shots or fewer in each row at 0.7 m. The rows of the other distances are not in the rule.

| Profile | D | Set | Shots | `radius_contradiction` only | `few_ball_images` only | Both | Total | Rule |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | 0.5 m | `full-driver` | 100 | 0 | 0 | 0 | 0 | - |
| `study` | 0.5 m | `full-woods` | 100 | 0 | 0 | 0 | 0 | - |
| `study` | 0.5 m | `full-hybrids` | 100 | 0 | 0 | 0 | 0 | - |
| `study` | 0.5 m | `full-irons` | 100 | 0 | 0 | 0 | 0 | - |
| `study` | 0.5 m | `full-wedges` | 100 | 0 | 0 | 0 | 0 | - |
| `study` | 0.5 m | `tee-offset` | 100 | 0 | 0 | 0 | 0 | - |
| `study` | 0.7 m | `full-driver` | 100 | 0 | 0 | 0 | 0 | pass |
| `study` | 0.7 m | `full-woods` | 100 | 0 | 0 | 0 | 0 | pass |
| `study` | 0.7 m | `full-hybrids` | 100 | 0 | 0 | 0 | 0 | pass |
| `study` | 0.7 m | `full-irons` | 100 | 0 | 0 | 0 | 0 | pass |
| `study` | 0.7 m | `full-wedges` | 100 | 0 | 0 | 0 | 0 | pass |
| `study` | 0.7 m | `tee-offset` | 100 | 0 | 0 | 0 | 0 | pass |
| `study-7` | 0.5 m | `full-driver` | 100 | 0 | 0 | 0 | 0 | - |
| `study-7` | 0.5 m | `full-woods` | 100 | 0 | 0 | 0 | 0 | - |
| `study-7` | 0.5 m | `full-hybrids` | 100 | 0 | 0 | 0 | 0 | - |
| `study-7` | 0.5 m | `full-irons` | 100 | 0 | 0 | 0 | 0 | - |
| `study-7` | 0.5 m | `full-wedges` | 100 | 0 | 0 | 0 | 0 | - |
| `study-7` | 0.5 m | `tee-offset` | 100 | 0 | 0 | 0 | 0 | - |
| `study-7` | 0.7 m | `full-driver` | 100 | 0 | 0 | 0 | 0 | pass |
| `study-7` | 0.7 m | `full-woods` | 100 | 0 | 0 | 0 | 0 | pass |
| `study-7` | 0.7 m | `full-hybrids` | 100 | 0 | 1 | 0 | 1 | pass |
| `study-7` | 0.7 m | `full-irons` | 100 | 0 | 0 | 0 | 0 | pass |
| `study-7` | 0.7 m | `full-wedges` | 100 | 0 | 0 | 0 | 0 | pass |
| `study-7` | 0.7 m | `tee-offset` | 100 | 0 | 1 | 0 | 1 | pass |

Shots of the sets of full swings that are not inside by reading (a):

| Profile | D | Set | Record | Club | Ball speed, m/s | Source | Status speed / VLA / HLA | Error speed % / VLA ° / HLA ° | Flags and causes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | 0.5 m | `full-wedges` | 74 | GW | 24.0 | one camera | estimated / estimated / estimated | -0.076 / -0.078 / 0.037 | one_camera movement_not_known level_not_confirmed launch_outside_window calibration_scale_not_known |
| `study` | 0.5 m | `full-wedges` | 79 | SW | 21.0 | one camera | estimated / estimated / estimated | 0.154 / 0.050 / -0.194 | one_camera few_ball_images movement_not_known level_not_confirmed calibration_scale_not_known |
| `study` | 0.5 m | `tee-offset` | 33 | DR | 71.9 | two cameras | none / measured / measured | - / 0.000 / -0.006 | few_ball_images movement_not_known level_not_confirmed spacing_ambiguous |
| `study` | 0.5 m | `tee-offset` | 40 | SW | 20.1 | no result | none / none / none | - / - / - | ball_not_found movement_not_known level_not_confirmed |
| `study` | 0.5 m | `tee-offset` | 80 | SW | 21.7 | no result | none / none / none | - / - / - | ball_not_found movement_not_known level_not_confirmed |
| `study` | 0.5 m | `tee-offset` | 98 | 3W | 71.2 | two cameras | none / measured / measured | - / 0.003 / -0.000 | few_ball_images movement_not_known level_not_confirmed spacing_ambiguous |
| `study` | 0.7 m | `full-wedges` | 27 | SW | 23.9 | one camera | estimated / estimated / estimated | 0.057 / -0.010 / 0.137 | one_camera few_ball_images saturated movement_not_known level_not_confirmed calibration_scale_not_known |
| `study` | 0.7 m | `full-wedges` | 74 | GW | 24.0 | one camera | estimated / estimated / estimated | -0.144 / -0.025 / -0.173 | one_camera saturated movement_not_known level_not_confirmed launch_outside_window calibration_scale_not_known |
| `study` | 0.7 m | `tee-offset` | 80 | SW | 21.7 | one camera | estimated / estimated / estimated | -0.030 / 0.071 / -0.262 | one_camera movement_not_known level_not_confirmed calibration_scale_not_known |
| `study-7` | 0.5 m | `full-driver` | 26 | DR | 68.8 | two cameras | none / measured / measured | - / -0.002 / -0.004 | few_ball_images movement_not_known level_not_confirmed spacing_ambiguous |
| `study-7` | 0.5 m | `full-driver` | 30 | DR | 73.3 | two cameras | none / measured / measured | - / -0.005 / -0.040 | few_ball_images movement_not_known level_not_confirmed spacing_ambiguous |
| `study-7` | 0.5 m | `full-driver` | 32 | DR | 75.3 | two cameras | none / measured / measured | - / 0.004 / 0.013 | few_ball_images movement_not_known level_not_confirmed spacing_ambiguous |
| `study-7` | 0.5 m | `full-driver` | 46 | DR | 67.2 | two cameras | none / measured / measured | - / 0.004 / 0.044 | few_ball_images movement_not_known level_not_confirmed spacing_ambiguous |
| `study-7` | 0.5 m | `full-driver` | 50 | DR | 71.8 | two cameras | none / measured / measured | - / 0.000 / -0.007 | few_ball_images movement_not_known level_not_confirmed spacing_ambiguous |
| `study-7` | 0.5 m | `full-driver` | 73 | DR | 65.9 | two cameras | none / measured / measured | - / -0.001 / -0.013 | few_ball_images movement_not_known level_not_confirmed spacing_ambiguous |
| `study-7` | 0.5 m | `full-driver` | 98 | DR | 69.9 | two cameras | none / measured / measured | - / -0.002 / -0.002 | few_ball_images movement_not_known level_not_confirmed spacing_ambiguous |
| `study-7` | 0.5 m | `tee-offset` | 9 | DR | 66.6 | two cameras | none / measured / measured | - / -0.003 / -0.003 | few_ball_images movement_not_known level_not_confirmed spacing_ambiguous |
| `study-7` | 0.5 m | `tee-offset` | 17 | DR | 69.1 | two cameras | none / measured / measured | - / -0.002 / -0.005 | few_ball_images movement_not_known level_not_confirmed spacing_ambiguous |
| `study-7` | 0.5 m | `tee-offset` | 33 | DR | 71.9 | two cameras | none / measured / measured | - / -0.004 / 0.017 | few_ball_images movement_not_known level_not_confirmed spacing_ambiguous |
| `study-7` | 0.5 m | `tee-offset` | 98 | 3W | 71.2 | two cameras | none / measured / measured | - / 0.001 / 0.019 | few_ball_images movement_not_known level_not_confirmed spacing_ambiguous |

## 7. The sets with the objects of a real swing

These sets show how the analysis operates when the images have the objects of a real swing (issue #416). They are not in the "Complete when", and no rule of the check counts their results (rule 0 checks that the shots are there). The numbers of the sections 2 to 6 do not include them. Bad numbers here are a result, not a fault of the run.

- `full-scene`: The scene of a real full swing: the club head with the shaft, the legs and the shoes of the player behind the flight of the ball, and the background; the usual position of the unit and all the flashes of the profile.
- `club-cover`: The club head; camera A 0.20 m behind the reference point; the first flash 20 us to 700 us after the impact (in the contact phase or soon after it): the club head covers a part of a ball image in camera A.
- `two-images`: The club head, and only 2 flashes after the impact (the other flashes of the profile before the impact).

Result against the targets, with the columns of section 2:

| Profile | D | Set | Shots | Two cameras | One camera | No result | (a) all three | (b) all three | (b) speed / VLA / HLA | Measured outside | Speed z: n / RMS / > 3 | Required | (a) | (b) | Complete when |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | 0.5 m | `club-cover` | 100 | 0 | 6 | 94 | 0 | 0 | 0 / 0 / 0 | 0 | 0 / - / 0 | 95 | fail | fail | no |
| `study` | 0.5 m | `two-images` | 100 | 1 | 6 | 93 | 0 | 0 | 0 / 1 / 0 | 0 | 0 / - / 0 | 95 | fail | fail | no |
| `study` | 0.7 m | `club-cover` | 100 | 34 | 45 | 21 | 2 | 0 | 3 / 5 / 0 | 5 | 6 / 2.30 / 0 | 95 | fail | fail | no |
| `study` | 0.7 m | `two-images` | 100 | 12 | 22 | 66 | 0 | 0 | 0 / 1 / 0 | 0 | 0 / - / 0 | 95 | fail | fail | no |
| `study-7` | 0.5 m | `club-cover` | 100 | 0 | 4 | 96 | 0 | 0 | 0 / 0 / 0 | 0 | 0 / - / 0 | 95 | fail | fail | no |
| `study-7` | 0.5 m | `two-images` | 100 | 1 | 9 | 90 | 0 | 0 | 0 / 0 / 0 | 0 | 0 / - / 0 | 95 | fail | fail | no |
| `study-7` | 0.7 m | `club-cover` | 100 | 42 | 37 | 21 | 5 | 0 | 14 / 16 / 0 | 2 | 16 / 1.90 / 1 | 95 | fail | fail | no |
| `study-7` | 0.7 m | `two-images` | 100 | 19 | 25 | 56 | 0 | 0 | 0 / 5 / 0 | 0 | 0 / - / 0 | 95 | fail | fail | no |
| `measured` | 0.5 m | `full-scene` | 100 | 15 | 62 | 23 | 2 | 0 | 1 / 11 / 0 | 0 | 1 / 0.14 / 0 | 95 | fail | fail | no |
| `measured` | 0.7 m | `full-scene` | 100 | 41 | 24 | 35 | 6 | 1 | 5 / 32 / 1 | 0 | 5 / 0.34 / 0 | 95 | fail | fail | no |

Status and errors of each value, with the columns of section 3:

| Profile | D | Set | Value | Measured | Estimated | None | Measured, one camera | RMS | 95th percentile | Max | Measured, max | Limit |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | 0.5 m | `club-cover` | speed | 0 | 0 | 100 | 0 |  |  |  |  | 1 % |
| `study` | 0.5 m | `club-cover` | VLA | 0 | 6 | 94 | 0 |  |  |  |  | 0.5° |
| `study` | 0.5 m | `club-cover` | HLA | 0 | 0 | 100 | 0 |  |  |  |  | 0.5° |
| `study` | 0.5 m | `two-images` | speed | 0 | 0 | 100 | 0 |  |  |  |  | 1 % |
| `study` | 0.5 m | `two-images` | VLA | 1 | 6 | 93 | 0 | 0.079 | 0.079 | 0.079 | 0.079 | 0.5° |
| `study` | 0.5 m | `two-images` | HLA | 0 | 1 | 99 | 0 | 0.584 | 0.584 | 0.584 |  | 0.5° |
| `study` | 0.7 m | `club-cover` | speed | 7 | 31 | 62 | 1 | 1.102 | 1.451 | 1.559 | 1.400 | 1 % |
| `study` | 0.7 m | `club-cover` | VLA | 9 | 70 | 21 | 1 | 0.413 | 0.767 | 0.824 | 0.570 | 0.5° |
| `study` | 0.7 m | `club-cover` | HLA | 0 | 64 | 36 | 0 | 1.736 | 3.149 | 3.511 |  | 0.5° |
| `study` | 0.7 m | `two-images` | speed | 0 | 0 | 100 | 0 |  |  |  |  | 1 % |
| `study` | 0.7 m | `two-images` | VLA | 1 | 33 | 66 | 0 | 0.088 | 0.159 | 0.175 | 0.027 | 0.5° |
| `study` | 0.7 m | `two-images` | HLA | 0 | 15 | 85 | 0 | 0.576 | 0.979 | 1.308 |  | 0.5° |
| `study-7` | 0.5 m | `club-cover` | speed | 0 | 0 | 100 | 0 |  |  |  |  | 1 % |
| `study-7` | 0.5 m | `club-cover` | VLA | 0 | 4 | 96 | 0 |  |  |  |  | 0.5° |
| `study-7` | 0.5 m | `club-cover` | HLA | 0 | 1 | 99 | 0 |  |  |  |  | 0.5° |
| `study-7` | 0.5 m | `two-images` | speed | 0 | 1 | 99 | 0 |  |  |  |  | 1 % |
| `study-7` | 0.5 m | `two-images` | VLA | 0 | 10 | 90 | 0 | 0.005 | 0.005 | 0.005 |  | 0.5° |
| `study-7` | 0.5 m | `two-images` | HLA | 0 | 2 | 98 | 0 | 0.009 | 0.009 | 0.009 |  | 0.5° |
| `study-7` | 0.7 m | `club-cover` | speed | 17 | 14 | 69 | 1 | 0.674 | 1.136 | 1.696 | 1.696 | 1 % |
| `study-7` | 0.7 m | `club-cover` | VLA | 17 | 62 | 21 | 1 | 0.406 | 0.805 | 0.832 | 0.336 | 0.5° |
| `study-7` | 0.7 m | `club-cover` | HLA | 0 | 68 | 32 | 0 | 2.071 | 3.701 | 6.242 |  | 0.5° |
| `study-7` | 0.7 m | `two-images` | speed | 0 | 0 | 100 | 0 |  |  |  |  | 1 % |
| `study-7` | 0.7 m | `two-images` | VLA | 5 | 39 | 56 | 0 | 0.050 | 0.087 | 0.093 | 0.051 | 0.5° |
| `study-7` | 0.7 m | `two-images` | HLA | 0 | 22 | 78 | 0 | 0.472 | 0.755 | 1.185 |  | 0.5° |
| `measured` | 0.5 m | `full-scene` | speed | 1 | 24 | 75 | 0 | 0.032 | 0.042 | 0.044 | 0.044 | 1 % |
| `measured` | 0.5 m | `full-scene` | VLA | 11 | 66 | 23 | 0 | 0.092 | 0.144 | 0.202 | 0.202 | 0.5° |
| `measured` | 0.5 m | `full-scene` | HLA | 0 | 53 | 47 | 0 | 0.172 | 0.307 | 0.427 |  | 0.5° |
| `measured` | 0.7 m | `full-scene` | speed | 5 | 12 | 83 | 0 | 0.269 | 0.533 | 0.690 | 0.168 | 1 % |
| `measured` | 0.7 m | `full-scene` | VLA | 32 | 33 | 35 | 0 | 0.077 | 0.097 | 0.180 | 0.115 | 0.5° |
| `measured` | 0.7 m | `full-scene` | HLA | 1 | 57 | 42 | 0 | 0.268 | 0.315 | 1.417 | 0.036 | 0.5° |

Why shots are not inside by reading (b), with the causes of section 6:

| Profile | D | Set | Cause | Shots |
| --- | --- | --- | --- | --- |
| `study` | 0.5 m | `club-cover` | no result | 94 |
| `study` | 0.5 m | `club-cover` | one camera | 6 |
| `study` | 0.5 m | `two-images` | no result | 93 |
| `study` | 0.5 m | `two-images` | one camera | 6 |
| `study` | 0.5 m | `two-images` | no ball speed: spacing_ambiguous | 1 |
| `study` | 0.7 m | `club-cover` | one camera | 45 |
| `study` | 0.7 m | `club-cover` | no result | 21 |
| `study` | 0.7 m | `club-cover` | outside the limit | 14 |
| `study` | 0.7 m | `club-cover` | no ball speed: spacing_ambiguous | 11 |
| `study` | 0.7 m | `club-cover` | no ball speed: spacing_ambiguous few_ball_images | 6 |
| `study` | 0.7 m | `club-cover` | estimated: sigma_HLA | 1 |
| `study` | 0.7 m | `club-cover` | estimated: sigma_speed sigma_VLA sigma_HLA | 1 |
| `study` | 0.7 m | `club-cover` | no ball speed: spacing_ambiguous radius_contradiction | 1 |
| `study` | 0.7 m | `two-images` | no result | 66 |
| `study` | 0.7 m | `two-images` | one camera | 22 |
| `study` | 0.7 m | `two-images` | no ball speed: spacing_ambiguous | 11 |
| `study` | 0.7 m | `two-images` | no ball speed: spacing_ambiguous few_ball_images | 1 |
| `study-7` | 0.5 m | `club-cover` | no result | 96 |
| `study-7` | 0.5 m | `club-cover` | one camera | 4 |
| `study-7` | 0.5 m | `two-images` | no result | 90 |
| `study-7` | 0.5 m | `two-images` | one camera | 9 |
| `study-7` | 0.5 m | `two-images` | no ball speed: spacing_ambiguous few_ball_images | 1 |
| `study-7` | 0.7 m | `club-cover` | one camera | 37 |
| `study-7` | 0.7 m | `club-cover` | no result | 21 |
| `study-7` | 0.7 m | `club-cover` | outside the limit | 15 |
| `study-7` | 0.7 m | `club-cover` | no ball speed: spacing_ambiguous | 13 |
| `study-7` | 0.7 m | `club-cover` | no ball speed: spacing_ambiguous few_ball_images | 7 |
| `study-7` | 0.7 m | `club-cover` | estimated: sigma_HLA | 4 |
| `study-7` | 0.7 m | `club-cover` | no ball speed: spacing_ambiguous radius_contradiction | 2 |
| `study-7` | 0.7 m | `club-cover` | estimated: few_ball_images sigma_HLA | 1 |
| `study-7` | 0.7 m | `two-images` | no result | 56 |
| `study-7` | 0.7 m | `two-images` | one camera | 25 |
| `study-7` | 0.7 m | `two-images` | no ball speed: spacing_ambiguous | 19 |
| `measured` | 0.5 m | `full-scene` | one camera | 62 |
| `measured` | 0.5 m | `full-scene` | no result | 23 |
| `measured` | 0.5 m | `full-scene` | no ball speed: spacing_ambiguous | 10 |
| `measured` | 0.5 m | `full-scene` | no ball speed: spacing_ambiguous few_ball_images | 3 |
| `measured` | 0.5 m | `full-scene` | estimated: few_ball_images sigma_HLA | 1 |
| `measured` | 0.5 m | `full-scene` | estimated: sigma_HLA | 1 |
| `measured` | 0.7 m | `full-scene` | no result | 35 |
| `measured` | 0.7 m | `full-scene` | no ball speed: spacing_ambiguous | 26 |
| `measured` | 0.7 m | `full-scene` | one camera | 24 |
| `measured` | 0.7 m | `full-scene` | no ball speed: spacing_ambiguous few_ball_images | 8 |
| `measured` | 0.7 m | `full-scene` | estimated: sigma_HLA | 4 |
| `measured` | 0.7 m | `full-scene` | estimated: few_ball_images sigma_HLA | 1 |
| `measured` | 0.7 m | `full-scene` | outside the limit | 1 |

Each `measured` value from the two cameras outside its limit (its uncertainty is wrong): 8 values of 7 shots.

| Profile | D | Set | Record | Club | Value | Truth | Result | Uncertainty | Error | Limit | Flags and causes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | 0.7 m | `club-cover` | 16 | SW | VLA | 27.036° | 26.524° | 0.231° | -0.513° | 0.5° | few_ball_images movement_not_known level_not_confirmed club_not_found |
| `study` | 0.7 m | `club-cover` | 24 | SW | speed | 31.008 m/s | 31.353 m/s | 0.147 m/s | 1.114 % | 1 % | few_ball_images club_overlap movement_not_known level_not_confirmed club_not_found |
| `study` | 0.7 m | `club-cover` | 62 | 9i | speed | 30.034 m/s | 30.454 m/s | 0.150 m/s | 1.400 % | 1 % | few_ball_images movement_not_known level_not_confirmed club_not_found |
| `study` | 0.7 m | `club-cover` | 62 | 9i | VLA | 23.756° | 23.236° | 0.200° | -0.520° | 0.5° | few_ball_images movement_not_known level_not_confirmed club_not_found |
| `study` | 0.7 m | `club-cover` | 70 | 9i | speed | 31.152 m/s | 31.523 m/s | 0.125 m/s | 1.189 % | 1 % | few_ball_images movement_not_known level_not_confirmed club_not_found |
| `study` | 0.7 m | `club-cover` | 72 | SW | VLA | 26.362° | 25.793° | 0.212° | -0.570° | 0.5° | few_ball_images movement_not_known level_not_confirmed club_not_found |
| `study-7` | 0.7 m | `club-cover` | 86 | 9i | speed | 42.023 m/s | 41.592 m/s | 0.166 m/s | -1.027 % | 1 % | few_ball_images saturated movement_not_known level_not_confirmed |
| `study-7` | 0.7 m | `club-cover` | 100 | 5i | speed | 42.806 m/s | 42.080 m/s | 0.155 m/s | -1.696 % | 1 % | few_ball_images saturated movement_not_known level_not_confirmed |

## 8. The time of the analysis of a shot

The time of the analysis of each shot, without the time to read the record (the column `analysis_ms` of `shots.csv`), for each set. The times are of the computer of section 1 with 4 processes at the same time: compare the sets of one report with each other, not the seconds of two computers. The first shot of a process also pays for the first use of the code. Above 2 s: the shots whose analysis alone is longer than the live budget (vision-plan.md section 5, Vision 5; issue #418). It is not a rule of the check.

| Profile | D | Set | Shots | Time known | Median, s | 95th percentile, s | Max, s | Above 2 s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `study` | 0.5 m | `full-driver` | 100 | 100 | 0.71 | 1.35 | 1.72 | 0 |
| `study` | 0.5 m | `full-woods` | 100 | 100 | 0.75 | 1.39 | 1.84 | 0 |
| `study` | 0.5 m | `full-hybrids` | 100 | 100 | 0.83 | 1.54 | 2.07 | 1 |
| `study` | 0.5 m | `full-irons` | 100 | 100 | 0.86 | 1.69 | 2.30 | 3 |
| `study` | 0.5 m | `full-wedges` | 100 | 100 | 1.04 | 2.48 | 2.86 | 17 |
| `study` | 0.5 m | `tee-offset` | 100 | 100 | 0.90 | 1.73 | 3.12 | 3 |
| `study` | 0.5 m | `difficult-glare` | 50 | 50 | 1.01 | 1.87 | 2.23 | 1 |
| `study` | 0.5 m | `difficult-round` | 50 | 50 | 1.47 | 2.34 | 2.81 | 6 |
| `study` | 0.5 m | `difficult-out` | 50 | 50 | 0.86 | 1.69 | 1.98 | 0 |
| `study` | 0.5 m | `club-cover` | 100 | 100 | 1.59 | 4.01 | 5.48 | 23 |
| `study` | 0.5 m | `two-images` | 100 | 100 | 1.13 | 2.87 | 5.13 | 17 |
| `study` | 0.5 m | **all full swings** | 600 | 600 | 0.83 | 1.81 | 3.12 | 24 |
| `study` | 0.7 m | `full-driver` | 100 | 100 | 0.49 | 0.75 | 0.95 | 0 |
| `study` | 0.7 m | `full-woods` | 100 | 100 | 0.50 | 0.76 | 0.97 | 0 |
| `study` | 0.7 m | `full-hybrids` | 100 | 100 | 0.49 | 0.76 | 0.98 | 0 |
| `study` | 0.7 m | `full-irons` | 100 | 100 | 0.55 | 0.87 | 1.37 | 0 |
| `study` | 0.7 m | `full-wedges` | 100 | 100 | 0.65 | 1.38 | 1.62 | 0 |
| `study` | 0.7 m | `tee-offset` | 100 | 100 | 0.58 | 1.20 | 1.40 | 0 |
| `study` | 0.7 m | `difficult-glare` | 50 | 50 | 0.69 | 1.07 | 1.31 | 0 |
| `study` | 0.7 m | `difficult-round` | 50 | 50 | 1.15 | 2.02 | 2.47 | 4 |
| `study` | 0.7 m | `difficult-out` | 50 | 50 | 0.52 | 0.80 | 0.82 | 0 |
| `study` | 0.7 m | `club-cover` | 100 | 100 | 1.69 | 3.80 | 5.46 | 35 |
| `study` | 0.7 m | `two-images` | 100 | 100 | 1.13 | 2.93 | 5.13 | 17 |
| `study` | 0.7 m | **all full swings** | 600 | 600 | 0.53 | 1.02 | 1.62 | 0 |
| `study-7` | 0.5 m | `full-driver` | 100 | 100 | 0.67 | 1.41 | 1.65 | 0 |
| `study-7` | 0.5 m | `full-woods` | 100 | 100 | 0.63 | 1.33 | 1.54 | 0 |
| `study-7` | 0.5 m | `full-hybrids` | 100 | 100 | 0.68 | 1.18 | 1.65 | 0 |
| `study-7` | 0.5 m | `full-irons` | 100 | 100 | 0.70 | 1.28 | 1.79 | 0 |
| `study-7` | 0.5 m | `full-wedges` | 100 | 100 | 0.80 | 2.10 | 2.76 | 6 |
| `study-7` | 0.5 m | `tee-offset` | 100 | 100 | 0.72 | 1.64 | 2.74 | 1 |
| `study-7` | 0.5 m | `difficult-glare` | 50 | 50 | 0.77 | 1.44 | 3.08 | 2 |
| `study-7` | 0.5 m | `difficult-round` | 50 | 50 | 1.39 | 2.35 | 3.14 | 7 |
| `study-7` | 0.5 m | `difficult-out` | 50 | 50 | 0.83 | 1.58 | 1.79 | 0 |
| `study-7` | 0.5 m | `club-cover` | 100 | 100 | 1.73 | 4.27 | 6.10 | 35 |
| `study-7` | 0.5 m | `two-images` | 100 | 100 | 1.28 | 2.91 | 3.93 | 14 |
| `study-7` | 0.5 m | **all full swings** | 600 | 600 | 0.71 | 1.41 | 2.76 | 7 |
| `study-7` | 0.7 m | `full-driver` | 100 | 100 | 0.46 | 0.75 | 1.01 | 0 |
| `study-7` | 0.7 m | `full-woods` | 100 | 100 | 0.41 | 0.65 | 0.98 | 0 |
| `study-7` | 0.7 m | `full-hybrids` | 100 | 100 | 0.39 | 0.68 | 0.75 | 0 |
| `study-7` | 0.7 m | `full-irons` | 100 | 100 | 0.44 | 0.69 | 1.25 | 0 |
| `study-7` | 0.7 m | `full-wedges` | 100 | 100 | 0.47 | 0.93 | 1.69 | 0 |
| `study-7` | 0.7 m | `tee-offset` | 100 | 100 | 0.47 | 0.75 | 1.20 | 0 |
| `study-7` | 0.7 m | `difficult-glare` | 50 | 50 | 0.64 | 1.03 | 1.34 | 0 |
| `study-7` | 0.7 m | `difficult-round` | 50 | 50 | 1.25 | 1.82 | 2.06 | 2 |
| `study-7` | 0.7 m | `difficult-out` | 50 | 50 | 0.53 | 0.89 | 1.09 | 0 |
| `study-7` | 0.7 m | `club-cover` | 100 | 100 | 1.62 | 4.42 | 5.37 | 34 |
| `study-7` | 0.7 m | `two-images` | 100 | 100 | 1.35 | 2.76 | 4.01 | 15 |
| `study-7` | 0.7 m | **all full swings** | 600 | 600 | 0.44 | 0.75 | 1.69 | 0 |
| `measured` | 0.5 m | `full-scene` | 100 | 100 | 1.39 | 2.43 | 4.44 | 16 |
| `measured` | 0.7 m | `full-scene` | 100 | 100 | 0.77 | 1.29 | 2.03 | 1 |
