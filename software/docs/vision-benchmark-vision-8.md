# Vision 8 benchmark: measured spin of a marked ball

This document is the error report of task V8-T4 (issue #105). A command makes it: do not edit it by hand. To make it again, run the command of section 1 (`software/host/README.md`). The data tables are in [`vision-benchmark-vision-8/`](vision-benchmark-vision-8/): `shots.csv` (one row for each shot), `images.csv` (one row for each moving ball image), `cells.csv` (the table of section 3) and `run.json` (the run).

Limit: synthetic shot data proves the calculations only. The images and the truth come from a model. A real ball that moves has no second source at this time. A real camera, a real strobe and a real time error can give errors that this report does not show (vision plan, section 7). The marked ball of the renderer has no dimples and no gloss, and the light model of the renderer is approximately the light model of the method (the method fits the light from the image). The pattern `a1` is provisional (#134). Nobody printed the jig: the placement error of 1.5 degrees is an assumption. The check with real shots is #136.

## 1. The run

| Item | Value |
| --- | --- |
| Part | `profiles`: The full run with each profile: all the shots of spin-placed and spin-nominal, full size, the profiles measured, measured-7, study, study-7, default. The rules 1 to 4 apply to the profile measured; the other profiles are reported (issue #310). |
| Versions | analysis 0.10.0 |
| Commit | `37da00106e7280b786810e5f18f07563d8d79e16` |
| Date (UTC) | 2026-12-19T12:47:02Z |
| Profiles | `measured`, `measured-7`, `study`, `study-7`, `default` |
| Distances | 0.5 m, 0.7 m |
| Image size | 1280 x 800 |
| Shots | 1040 |
| Sets and seeds | `spin-nominal` 72110 (sessions 721100000, 721100200, 721101000, 721101200, 721102000, 721102200, 721103000, 721103200, 721104000, 721104200); `spin-placed` 72111 (sessions 721110000, 721110200, 721111000, 721111200, 721112000, 721112200, 721113000, 721113200, 721114000, 721114200) |
| Time | 2259.3 s on 1 process (render 7737.7 s, of which 0.0 s in this run; analysis 2254.4 s; sums of the processes). The render time of the sessions that this run did not make is the time of the run that made them (row "Load") |
| Platform | Windows AMD64, Python 3.13.18 |
| Load | no other work during the analysis (1 process); the sessions and the render time are of earlier runs of the same command with --jobs 4, with other work at the same time |
| Command | `flopshot-benchmark-v8 run --part profiles --profile measured,measured-7,study,study-7,default --distance 0.5,0.7 --jobs 1` |
| Note | Development PC (Windows, 8 threads). The sessions were rendered by earlier runs of the same command with --jobs 4 and reused (the same spec hashes). |

## 2. The rule and the result

The targets (vision-plan.md section 5, Vision 8): the error of the spin rate less than 10 %, the error of the spin axis less than 3 degrees, for 95 of 100 shots (vision-design.md section 10.2), at 0.5 m and at 0.7 m. The targets apply to the set `spin-placed` (the dots of the ball moved by 1.5 degrees; owner decision 4 of 17 December 2026). The analysis uses the nominal pattern. The set `spin-nominal` (the same shots and balls with the nominal dots) is reported only.

Which shots count:

- A shot has a **measured spin** when the spin rate has the method `pattern`. A shot without a measured spin has the spin of the spin model (or none). It is not in the rule of the errors (rule 2), and it counts against the share of the shots with a measured spin (rule 3). The table of section 4 gives the reason of each such shot.
- Reading (a): a measured spin with the two errors less than the limits, whatever the status. Reading (b): reading (a), and the two values have the status `measured`. The rules use reading (a); the tables give both.
- A spin axis error is the difference of the angles (degrees). A measured spin without a spin axis (a spin rate of less than 100 RPM) is outside.
- The share of the status `measured` (issue #307): of the shots with a measured spin, the shots whose two spin values have the status `measured`. Section 4 gives it for each profile, set and distance, with the flags that limit the status. It is reported, not a rule.
- The rules 1 to 4 apply to the profile `measured` only (the measured unit of the owner). The other profiles of the part `profiles` are reported: section 8 gives for each of them the result that the rules 1 to 4 would give (issue #310; a decision of the owner).

The rules:

0. The shots are the part: each set of the part at each profile of the part and at each distance (0.5 m and 0.7 m) with all its shots, no other shot, and the run is complete. A run of only a part of the sets, shots, profiles or distances does not pass.

The other rules apply to the set `spin-placed` of the profile `measured`, each distance:

1. No measured spin value (each status) has an error of the limit or more. A value that is not a finite number counts as outside.
2. Reading (a) for 95 of 100 of the shots with a measured spin.
3. Part `full`: 85 of 100 of the shots or more have a measured spin. Part `ci`: 11 shots or more of the part inside by reading (a).
4. The orientation error of one image against the flash number given (the data tables of this report cannot give the comparison with the true flash of each image, below), for each camera: 95 % of the images within 4 degrees and none above 5 degrees. A camera without an image with an orientation fails.

The true flash of rule 4 (issue #305): the owner decided on 25 December 2026 that the benchmark compares the orientation of an image with the truth of the flash that the image really shows, not of the flash number that the associate step gave. The limits of rule 4 did not change. The true flash is the flash whose true circle in the same camera is nearest to the circle of the image; the orientation has no part in this selection. It cannot be found when the distance of the two centres is more than 0.25 radii, when the second nearest true circle is less than 0.5 radii away, or when the ball at rest is as near or nearer: such an image keeps the error against the flash number given. Section 5 of this report gives only the error against the flash number given.

**The data tables of this report have no true flash** (they are of a version of the benchmark before the decision of 25 December 2026). Rule 4 and section 5 of this report thus use the error against the flash number given. A shot whose flash numbers are shifted by one then has the turn of the ball in one flash time as its orientation error, also when its orientations are right, and it can make rule 4 fail. This report cannot give the number of the shots with shifted flash numbers.

Rule 4 checks only a part of the limit of the orientation error of one image of vision-design.md section 8.7.1: the 95 % value and the largest value of the set `spin-placed`. The median of 2 degrees and the limit of 0.5 degrees of the nominal dots (set `spin-nominal`) are not checked; section 5 gives the values of that set. With the flash number given, the set `spin-nominal` is above the limit of the nominal dots in the shots with shifted flash numbers: the error is then the turn of the ball in one flash time, not an error of the orientation or of the spin.

Result:

- PASS rule 0: the shots of the part: 1040 of 1040
- PASS rule 1: measured spin values outside the limits: 0
- PASS rule 2: 0.5 m: reading (a) 48 of 48 shots with a measured spin, 46 required
- PASS rule 2: 0.7 m: reading (a) 48 of 48 shots with a measured spin, 46 required
- PASS rule 3: 0.5 m: shots with a measured spin 48 of 52, 45 required
- PASS rule 3: 0.7 m: shots with a measured spin 48 of 52, 45 required
- FAIL rule 4: 0.5 m camera A: orientation error against the flash number given 95 % 2.89 deg (at most 4), largest 33.61 deg (at most 5), 205 images
- FAIL rule 4: 0.5 m camera B: orientation error against the flash number given 95 % 3.27 deg (at most 4), largest 34.10 deg (at most 5), 203 images
- PASS rule 4: 0.7 m camera A: orientation error against the flash number given 95 % 2.92 deg (at most 4), largest 4.06 deg (at most 5), 254 images
- PASS rule 4: 0.7 m camera B: orientation error against the flash number given 95 % 2.90 deg (at most 4), largest 3.78 deg (at most 5), 232 images

**The check of the targets (profiles): fail.**

## 3. Errors by profile, set, distance and club group

Measured: shots with a measured spin. Status `measured`: measured spins whose two values have the status `measured` (issue #307). Outside: measured spin values with an error of the limit or more (rule 1). Required: 95 of 100 of the shots with a measured spin. Errors: absolute values. z: the error divided by the uncertainty (an honest uncertainty gives an RMS of approximately 1 and few values above 3); the uncertainty of the spin axis contains the uncertainty of the level. `driver-low`: driver shots of 2600 RPM or less. The club groups are given for the profile `measured`; for the other profiles only all the shots (`cells.csv` has each group).

| Profile | Set | D | Group | Shots | Measured | Status `measured` | (a) | (b) | Outside | Required | Rate error median / max (%) | Axis error median / max (deg) | Rate z RMS / > 3 | Axis z RMS / > 3 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `measured` | `spin-placed` | 0.5 m | driver-low | 5 | 5 | 5 | 5 | 5 | 0 | 5 | 1.26 / 2.24 | 0.06 / 0.30 | 1.12 / 0 | 0.24 / 0 |
| `measured` | `spin-placed` | 0.5 m | driver | 3 | 3 | 3 | 3 | 3 | 0 | 3 | 1.04 / 1.57 | 0.22 / 0.48 | 1.41 / 0 | 0.40 / 0 |
| `measured` | `spin-placed` | 0.5 m | woods | 8 | 8 | 8 | 8 | 8 | 0 | 8 | 0.66 / 1.14 | 0.10 / 0.42 | 0.91 / 0 | 0.44 / 0 |
| `measured` | `spin-placed` | 0.5 m | hybrids | 8 | 8 | 8 | 8 | 8 | 0 | 8 | 0.33 / 0.80 | 0.21 / 0.68 | 0.78 / 0 | 0.43 / 0 |
| `measured` | `spin-placed` | 0.5 m | irons | 12 | 11 | 11 | 11 | 11 | 0 | 11 | 0.26 / 1.22 | 0.07 / 0.20 | 1.07 / 0 | 0.27 / 0 |
| `measured` | `spin-placed` | 0.5 m | wedges | 16 | 13 | 13 | 13 | 13 | 0 | 13 | 0.18 / 0.57 | 0.09 / 0.24 | 1.15 / 0 | 0.32 / 0 |
| `measured` | `spin-placed` | 0.5 m | **all** | 52 | 48 | 48 | 48 | 48 | 0 | 46 | 0.30 / 2.24 | 0.09 / 0.68 | 1.06 / 0 | 0.35 / 0 |
| `measured` | `spin-placed` | 0.7 m | driver-low | 5 | 5 | 5 | 5 | 5 | 0 | 5 | 0.80 / 1.03 | 0.09 / 0.22 | 0.92 / 0 | 0.21 / 0 |
| `measured` | `spin-placed` | 0.7 m | driver | 3 | 3 | 3 | 3 | 3 | 0 | 3 | 0.70 / 1.03 | 0.11 / 0.31 | 1.43 / 0 | 0.44 / 0 |
| `measured` | `spin-placed` | 0.7 m | woods | 8 | 8 | 8 | 8 | 8 | 0 | 8 | 0.42 / 0.79 | 0.17 / 0.37 | 0.98 / 0 | 0.60 / 0 |
| `measured` | `spin-placed` | 0.7 m | hybrids | 8 | 8 | 8 | 8 | 8 | 0 | 8 | 0.36 / 0.92 | 0.07 / 0.73 | 1.15 / 0 | 0.69 / 0 |
| `measured` | `spin-placed` | 0.7 m | irons | 12 | 11 | 11 | 11 | 11 | 0 | 11 | 0.13 / 0.51 | 0.12 / 0.27 | 0.69 / 0 | 0.46 / 0 |
| `measured` | `spin-placed` | 0.7 m | wedges | 16 | 13 | 13 | 13 | 13 | 0 | 13 | 0.13 / 0.29 | 0.16 / 0.36 | 0.64 / 0 | 0.54 / 0 |
| `measured` | `spin-placed` | 0.7 m | **all** | 52 | 48 | 48 | 48 | 48 | 0 | 46 | 0.22 / 1.03 | 0.13 / 0.73 | 0.91 / 0 | 0.53 / 0 |
| `measured` | `spin-nominal` | 0.5 m | driver-low | 5 | 5 | 5 | 5 | 5 | 0 | 5 | 0.05 / 0.17 | 0.06 / 0.15 | 0.05 / 0 | 0.08 / 0 |
| `measured` | `spin-nominal` | 0.5 m | driver | 3 | 3 | 3 | 3 | 3 | 0 | 3 | 0.06 / 0.11 | 0.01 / 0.02 | 0.07 / 0 | 0.02 / 0 |
| `measured` | `spin-nominal` | 0.5 m | woods | 8 | 8 | 8 | 8 | 8 | 0 | 8 | 0.04 / 0.08 | 0.01 / 0.02 | 0.06 / 0 | 0.02 / 0 |
| `measured` | `spin-nominal` | 0.5 m | hybrids | 8 | 8 | 8 | 8 | 8 | 0 | 8 | 0.03 / 0.08 | 0.03 / 0.11 | 0.05 / 0 | 0.08 / 0 |
| `measured` | `spin-nominal` | 0.5 m | irons | 12 | 11 | 11 | 11 | 11 | 0 | 11 | 0.03 / 0.06 | 0.01 / 0.03 | 0.07 / 0 | 0.05 / 0 |
| `measured` | `spin-nominal` | 0.5 m | wedges | 16 | 13 | 13 | 13 | 13 | 0 | 13 | 0.01 / 0.04 | 0.01 / 0.03 | 0.06 / 0 | 0.04 / 0 |
| `measured` | `spin-nominal` | 0.5 m | **all** | 52 | 48 | 48 | 48 | 48 | 0 | 46 | 0.02 / 0.17 | 0.01 / 0.15 | 0.06 / 0 | 0.05 / 0 |
| `measured` | `spin-nominal` | 0.7 m | driver-low | 5 | 5 | 5 | 5 | 5 | 0 | 5 | 0.05 / 0.08 | 0.04 / 0.07 | 0.06 / 0 | 0.09 / 0 |
| `measured` | `spin-nominal` | 0.7 m | driver | 3 | 3 | 3 | 3 | 3 | 0 | 3 | 0.02 / 0.06 | 0.03 / 0.04 | 0.05 / 0 | 0.08 / 0 |
| `measured` | `spin-nominal` | 0.7 m | woods | 8 | 8 | 8 | 8 | 8 | 0 | 8 | 0.04 / 0.11 | 0.03 / 0.05 | 0.11 / 0 | 0.09 / 0 |
| `measured` | `spin-nominal` | 0.7 m | hybrids | 8 | 8 | 8 | 8 | 8 | 0 | 8 | 0.03 / 0.04 | 0.01 / 0.03 | 0.06 / 0 | 0.05 / 0 |
| `measured` | `spin-nominal` | 0.7 m | irons | 12 | 11 | 11 | 11 | 11 | 0 | 11 | 0.02 / 0.03 | 0.02 / 0.07 | 0.05 / 0 | 0.11 / 0 |
| `measured` | `spin-nominal` | 0.7 m | wedges | 16 | 13 | 13 | 13 | 13 | 0 | 13 | 0.01 / 0.03 | 0.03 / 0.08 | 0.06 / 0 | 0.11 / 0 |
| `measured` | `spin-nominal` | 0.7 m | **all** | 52 | 48 | 48 | 48 | 48 | 0 | 46 | 0.02 / 0.11 | 0.02 / 0.08 | 0.07 / 0 | 0.09 / 0 |
| `measured-7` | `spin-placed` | 0.5 m | **all** | 52 | 52 | 52 | 52 | 52 | 0 | 50 | 0.40 / 2.69 | 0.15 / 0.62 | 1.13 / 1 | 0.42 / 0 |
| `measured-7` | `spin-placed` | 0.7 m | **all** | 52 | 52 | 52 | 52 | 52 | 0 | 50 | 0.26 / 2.09 | 0.12 / 0.92 | 0.97 / 0 | 0.54 / 0 |
| `measured-7` | `spin-nominal` | 0.5 m | **all** | 52 | 52 | 52 | 52 | 52 | 0 | 50 | 0.02 / 0.10 | 0.02 / 0.08 | 0.05 / 0 | 0.06 / 0 |
| `measured-7` | `spin-nominal` | 0.7 m | **all** | 52 | 52 | 52 | 52 | 52 | 0 | 50 | 0.01 / 0.11 | 0.02 / 0.09 | 0.05 / 0 | 0.09 / 0 |
| `study` | `spin-placed` | 0.5 m | **all** | 52 | 48 | 48 | 48 | 48 | 0 | 46 | 0.38 / 1.84 | 0.11 / 0.45 | 1.07 / 0 | 0.37 / 0 |
| `study` | `spin-placed` | 0.7 m | **all** | 52 | 48 | 48 | 48 | 48 | 0 | 46 | 0.27 / 1.61 | 0.09 / 0.69 | 1.03 / 0 | 0.49 / 0 |
| `study` | `spin-nominal` | 0.5 m | **all** | 52 | 48 | 48 | 48 | 48 | 0 | 46 | 0.02 / 0.14 | 0.02 / 0.08 | 0.04 / 0 | 0.06 / 0 |
| `study` | `spin-nominal` | 0.7 m | **all** | 52 | 48 | 48 | 48 | 48 | 0 | 46 | 0.02 / 0.19 | 0.03 / 0.09 | 0.07 / 0 | 0.10 / 0 |
| `study-7` | `spin-placed` | 0.5 m | **all** | 52 | 52 | 50 | 52 | 50 | 0 | 50 | 0.37 / 4.04 | 0.13 / 0.76 | 1.21 / 1 | 0.43 / 0 |
| `study-7` | `spin-placed` | 0.7 m | **all** | 52 | 52 | 52 | 52 | 52 | 0 | 50 | 0.18 / 1.57 | 0.10 / 0.64 | 0.97 / 0 | 0.44 / 0 |
| `study-7` | `spin-nominal` | 0.5 m | **all** | 52 | 52 | 50 | 52 | 50 | 0 | 50 | 0.02 / 0.14 | 0.02 / 0.12 | 0.05 / 0 | 0.04 / 0 |
| `study-7` | `spin-nominal` | 0.7 m | **all** | 52 | 52 | 52 | 52 | 52 | 0 | 50 | 0.02 / 0.17 | 0.02 / 0.11 | 0.06 / 0 | 0.11 / 0 |
| `default` | `spin-placed` | 0.5 m | **all** | 52 | 18 | 0 | 18 | 0 | 0 | 18 | 0.74 / 6.06 | 0.24 / 1.15 | 0.73 / 0 | 0.47 / 0 |
| `default` | `spin-placed` | 0.7 m | **all** | 52 | 18 | 0 | 18 | 0 | 0 | 18 | 1.09 / 7.20 | 0.30 / 0.96 | 0.88 / 0 | 0.34 / 0 |
| `default` | `spin-nominal` | 0.5 m | **all** | 52 | 18 | 0 | 18 | 0 | 0 | 18 | 0.06 / 0.26 | 0.02 / 0.14 | 0.03 / 0 | 0.04 / 0 |
| `default` | `spin-nominal` | 0.7 m | **all** | 52 | 18 | 0 | 18 | 0 | 0 | 18 | 0.11 / 0.38 | 0.06 / 0.16 | 0.07 / 0 | 0.06 / 0 |

## 4. Shots without a measured spin, and the status

Reason: the reason of the spin step (`no_images`: too few moving ball images give an orientation; `no_anchor`, `few_orientations`, `fit_failed`, `rate_too_high`, `turns_unknown`, `error`: vision-design.md section 8.7.1 step 6), or `no_fit` (the fit of the trajectory is not `ok`: the spin step does not run). Image reasons: the reasons of the images of the shot (vision-design.md section 8.7.1 step 4).

The share of the status `measured` (issue #307): of the shots with a measured spin, the shots whose spin rate and spin axis both have the status `measured`. Flags of the `estimated` spins: the quality flags with the key `spin_rate_rpm` of the measured spins that are not `measured` (vision-design.md section 10.1; for example `spin_few_flashes`: the images of the spin come from fewer than 3 flashes), and `top spin` (a spin axis of more than 90 degrees from back spin, section 8.7.1 step 10). Flashes used: the smallest and the median number of flashes of the images of the fit of the spin step.

| Profile | Set | D | Shots | No measured spin | Reasons | Status `measured` (share) | Flags of the `estimated` spins | Flashes used min / median | The shots without a measured spin |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `measured` | `spin-placed` | 0.5 m | 52 | 4 | no_images 4 | **48 of 48 (100 %)** | - | 3 / 4 | record 7 SW no_images (touches:5); record 19 PW no_images (touches:9); record 24 9i no_images (saturated:1;touches:10); record 25 GW no_images (saturated:2;touches:10) |
| `measured` | `spin-placed` | 0.7 m | 52 | 4 | no_images 4 | **48 of 48 (100 %)** | - | 3 / 5 | record 7 SW no_images (touches:7); record 19 PW no_images (touches:6); record 24 9i no_images (saturated:1;touches:10); record 25 GW no_images (saturated:1;touches:5) |
| `measured` | `spin-nominal` | 0.5 m | 52 | 4 | no_images 4 | **48 of 48 (100 %)** | - | 3 / 4 | record 7 SW no_images (touches:5); record 19 PW no_images (touches:9); record 24 9i no_images (saturated:2;touches:10); record 25 GW no_images (saturated:2;touches:10) |
| `measured` | `spin-nominal` | 0.7 m | 52 | 4 | no_images 4 | **48 of 48 (100 %)** | - | 4 / 5 | record 7 SW no_images (touches:7); record 19 PW no_images (touches:6); record 24 9i no_images (saturated:2;touches:10); record 25 GW no_images (saturated:1;touches:5) |
| `measured-7` | `spin-placed` | 0.5 m | 52 | 0 | - | **52 of 52 (100 %)** | - | 3 / 4 | - |
| `measured-7` | `spin-placed` | 0.7 m | 52 | 0 | - | **52 of 52 (100 %)** | - | 3 / 4 | - |
| `measured-7` | `spin-nominal` | 0.5 m | 52 | 0 | - | **52 of 52 (100 %)** | - | 3 / 4 | - |
| `measured-7` | `spin-nominal` | 0.7 m | 52 | 0 | - | **52 of 52 (100 %)** | - | 3 / 4 | - |
| `study` | `spin-placed` | 0.5 m | 52 | 4 | no_images 4 | **48 of 48 (100 %)** | - | 3 / 4 | record 7 SW no_images (touches:10); record 19 PW no_images (touches:10); record 24 9i no_images (saturated:1;touches:10); record 25 GW no_images (saturated:2;touches:10) |
| `study` | `spin-placed` | 0.7 m | 52 | 4 | no_images 4 | **48 of 48 (100 %)** | - | 4 / 5 | record 7 SW no_images (touches:7); record 19 PW no_images (touches:10); record 24 9i no_images (saturated:2;touches:10); record 25 GW no_images (saturated:2;touches:10) |
| `study` | `spin-nominal` | 0.5 m | 52 | 4 | no_images 4 | **48 of 48 (100 %)** | - | 3 / 4 | record 7 SW no_images (touches:10); record 19 PW no_images (touches:10); record 24 9i no_images (saturated:1;touches:10); record 25 GW no_images (saturated:2;touches:10) |
| `study` | `spin-nominal` | 0.7 m | 52 | 4 | no_images 4 | **48 of 48 (100 %)** | - | 4 / 5 | record 7 SW no_images (touches:5); record 19 PW no_images (touches:10); record 24 9i no_images (saturated:2;touches:10); record 25 GW no_images (saturated:2;touches:10) |
| `study-7` | `spin-placed` | 0.5 m | 52 | 0 | - | **50 of 52 (96 %)** | few_ball_images 2, spin_few_flashes 2 | 2 / 4 | - |
| `study-7` | `spin-placed` | 0.7 m | 52 | 0 | - | **52 of 52 (100 %)** | - | 4 / 4 | - |
| `study-7` | `spin-nominal` | 0.5 m | 52 | 0 | - | **50 of 52 (96 %)** | few_ball_images 2, spin_few_flashes 2 | 2 / 4 | - |
| `study-7` | `spin-nominal` | 0.7 m | 52 | 0 | - | **52 of 52 (100 %)** | - | 4 / 4 | - |
| `default` | `spin-placed` | 0.5 m | 52 | 34 | no_images 34 | **0 of 18 (0 %)** | few_ball_images 18, spin_few_flashes 18 | 2 / 2 | record 3 4H no_images (not_searched:2;saturated:2); record 4 5i no_images (not_searched:2;saturated:2); record 5 7i no_images (not_searched:1;saturated:1); record 6 PW no_images (not_searched:2;saturated:2); record 7 SW no_images (saturated:2;touches:2); record 9 5W no_images (not_searched:2;saturated:2); record 10 3H no_images (not_searched:2;saturated:2); record 12 GW no_images (not_searched:2;saturated:2); record 13 LW no_images (saturated:2;touches:2); record 16 4H no_images (not_searched:2;saturated:2); record 17 5i no_images (not_searched:2;saturated:2); record 19 PW no_images (saturated:1;touches:2); record 21 DR no_images (not_searched:2;saturated:2); record 22 5W no_images (not_searched:2;touches:2); record 24 9i no_images (saturated:2;touches:2); record 25 GW no_images (saturated:2;touches:2); record 26 LW no_images (not_searched:2;saturated:2); record 28 3W no_images (not_searched:2;touches:2); record 29 4H no_images (not_searched:2;saturated:2); record 32 PW no_images (not_searched:2;saturated:2); record 33 SW no_images (saturated:2;touches:2); record 35 5W no_images (not_searched:2;saturated:2); record 38 GW no_images (not_searched:2;saturated:1;touches:1); record 40 DR no_images (not_searched:2;saturated:1); record 42 4H no_images (not_searched:2;touches:2); record 43 5i no_images (not_searched:2;touches:2); record 44 7i no_images (not_searched:2;saturated:2); record 45 PW no_images (saturated:1;touches:1); record 46 SW no_images (not_searched:2;touches:2); record 47 DR no_images (not_searched:2;saturated:2); record 49 3H no_images (not_searched:2;saturated:2); record 50 9i no_images (not_searched:2;saturated:2); record 51 GW no_images (not_searched:1;saturated:2;touches:1); record 52 LW no_images (not_searched:2;saturated:2) |
| `default` | `spin-placed` | 0.7 m | 52 | 34 | no_images 34 | **0 of 18 (0 %)** | few_ball_images 18, spin_few_flashes 18 | 2 / 2 | record 3 4H no_images (not_searched:2;touches:2); record 4 5i no_images (not_searched:2;touches:2); record 5 7i no_images (not_searched:2;touches:2); record 6 PW no_images (not_searched:2;touches:2); record 7 SW no_images (touches:4); record 9 5W no_images (not_searched:2;touches:2); record 10 3H no_images (not_searched:2;touches:2); record 12 GW no_images (not_searched:2;touches:2); record 13 LW no_images (touches:4); record 16 4H no_images (not_searched:2;touches:2); record 17 5i no_images (not_searched:2;touches:2); record 19 PW no_images (touches:4); record 21 DR no_images (not_searched:2;touches:2); record 22 5W no_images (not_searched:2;touches:2); record 24 9i no_images (touches:4); record 25 GW no_images (touches:4); record 26 LW no_images (not_searched:2;touches:2); record 28 3W no_images (not_searched:2;touches:2); record 29 4H no_images (not_searched:2;touches:2); record 32 PW no_images (not_searched:2;touches:2); record 33 SW no_images (touches:4); record 35 5W no_images (not_searched:2;touches:2); record 38 GW no_images (not_searched:2;touches:2); record 40 DR no_images (not_searched:2;touches:2); record 42 4H no_images (not_searched:2;touches:2); record 43 5i no_images (not_searched:2;touches:2); record 44 7i no_images (not_searched:2;touches:2); record 45 PW no_images (touches:4); record 46 SW no_images (not_searched:2;touches:2); record 47 DR no_images (not_searched:2;touches:2); record 49 3H no_images (not_searched:2;touches:2); record 50 9i no_images (not_searched:2;touches:2); record 51 GW no_images (touches:4); record 52 LW no_images (not_searched:2;touches:2) |
| `default` | `spin-nominal` | 0.5 m | 52 | 34 | no_fit 1, no_images 33 | **0 of 18 (0 %)** | few_ball_images 18, spin_few_flashes 18 | 2 / 2 | record 3 4H no_images (not_searched:2;saturated:2); record 4 5i no_images (not_searched:2;saturated:2); record 5 7i no_fit (-); record 6 PW no_images (not_searched:2;saturated:2); record 7 SW no_images (saturated:2;touches:2); record 9 5W no_images (not_searched:2;saturated:2); record 10 3H no_images (not_searched:2;saturated:2); record 12 GW no_images (not_searched:2;saturated:2); record 13 LW no_images (saturated:2;touches:2); record 16 4H no_images (not_searched:2;saturated:2); record 17 5i no_images (not_searched:2;saturated:2); record 19 PW no_images (saturated:2;touches:2); record 21 DR no_images (not_searched:2;saturated:2); record 22 5W no_images (not_searched:2;touches:2); record 24 9i no_images (saturated:2;touches:2); record 25 GW no_images (saturated:2;touches:2); record 26 LW no_images (not_searched:2;saturated:2); record 28 3W no_images (not_searched:2;touches:2); record 29 4H no_images (not_searched:2;saturated:2); record 32 PW no_images (not_searched:2;saturated:2); record 33 SW no_images (saturated:2;touches:2); record 35 5W no_images (not_searched:2;saturated:2); record 38 GW no_images (not_searched:2;saturated:1;touches:1); record 40 DR no_images (not_searched:2;saturated:2); record 42 4H no_images (not_searched:2;touches:2); record 43 5i no_images (not_searched:2;touches:2); record 44 7i no_images (not_searched:2;saturated:2); record 45 PW no_images (saturated:2;touches:2); record 46 SW no_images (not_searched:2;touches:2); record 47 DR no_images (not_searched:2;saturated:2); record 49 3H no_images (not_searched:2;saturated:2); record 50 9i no_images (not_searched:2;saturated:2); record 51 GW no_images (not_searched:1;saturated:2;touches:1); record 52 LW no_images (not_searched:2;saturated:2) |
| `default` | `spin-nominal` | 0.7 m | 52 | 34 | no_images 34 | **0 of 18 (0 %)** | few_ball_images 18, spin_few_flashes 18 | 2 / 2 | record 3 4H no_images (not_searched:2;touches:2); record 4 5i no_images (not_searched:1;touches:1); record 5 7i no_images (not_searched:2;touches:2); record 6 PW no_images (not_searched:2;touches:2); record 7 SW no_images (touches:4); record 9 5W no_images (not_searched:2;touches:2); record 10 3H no_images (not_searched:2;touches:2); record 12 GW no_images (not_searched:2;touches:2); record 13 LW no_images (touches:4); record 16 4H no_images (not_searched:2;touches:2); record 17 5i no_images (not_searched:2;touches:2); record 19 PW no_images (touches:4); record 21 DR no_images (not_searched:2;touches:2); record 22 5W no_images (not_searched:2;touches:2); record 24 9i no_images (touches:2); record 25 GW no_images (touches:4); record 26 LW no_images (not_searched:2;touches:2); record 28 3W no_images (not_searched:2;touches:2); record 29 4H no_images (not_searched:2;touches:2); record 32 PW no_images (not_searched:2;touches:2); record 33 SW no_images (touches:4); record 35 5W no_images (not_searched:2;touches:2); record 38 GW no_images (not_searched:2;touches:2); record 40 DR no_images (not_searched:2;touches:2); record 42 4H no_images (not_searched:2;touches:2); record 43 5i no_images (not_searched:2;touches:2); record 44 7i no_images (not_searched:2;touches:2); record 45 PW no_images (touches:4); record 46 SW no_images (not_searched:2;touches:2); record 47 DR no_images (not_searched:2;touches:2); record 49 3H no_images (not_searched:2;touches:2); record 50 9i no_images (not_searched:2;touches:2); record 51 GW no_images (touches:4); record 52 LW no_images (not_searched:2;touches:2) |

All profiles and sets: 796 of 872 measured spins (91 %) have the status `measured`.

## 5. Orientation error of one image

The angle between the orientation of the ball in one moving ball image and the truth, for the images that give an orientation (`images.csv`). Reasons: the images that give no orientation.

The data tables have no true flash (section 2): all the errors of this table are against the flash number given.

| Profile | Set | D | Camera | Images | Median (deg) | 95 % (deg) | Largest (deg) | Reasons |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `measured` | `spin-placed` | 0.5 m | A | 205 | 1.45 | 2.89 | 33.61 | edge 12, saturated 24, touches 31 |
| `measured` | `spin-placed` | 0.5 m | B | 203 | 1.62 | 3.27 | 34.10 | edge 12, saturated 10, touches 29 |
| `measured` | `spin-placed` | 0.7 m | A | 254 | 1.42 | 2.92 | 4.06 | edge 2, saturated 18, touches 24 |
| `measured` | `spin-placed` | 0.7 m | B | 232 | 1.55 | 2.90 | 3.78 | edge 5, saturated 15, touches 43 |
| `measured` | `spin-nominal` | 0.5 m | A | 205 | 0.07 | 0.19 | 23.12 | edge 13, saturated 22, touches 31 |
| `measured` | `spin-nominal` | 0.5 m | B | 203 | 0.08 | 0.19 | 23.06 | edge 11, saturated 14, touches 29 |
| `measured` | `spin-nominal` | 0.7 m | A | 255 | 0.11 | 0.24 | 0.33 | edge 2, saturated 18, touches 23 |
| `measured` | `spin-nominal` | 0.7 m | B | 229 | 0.11 | 0.22 | 0.43 | edge 5, saturated 17, touches 43 |
| `measured-7` | `spin-placed` | 0.5 m | A | 196 | 1.54 | 2.93 | 27.56 | edge 10, saturated 20, touches 7 |
| `measured-7` | `spin-placed` | 0.5 m | B | 191 | 1.65 | 3.26 | 28.97 | edge 9, saturated 12, touches 15 |
| `measured-7` | `spin-placed` | 0.7 m | A | 229 | 1.50 | 2.91 | 4.19 | edge 1, saturated 19, touches 11 |
| `measured-7` | `spin-placed` | 0.7 m | B | 211 | 1.44 | 2.82 | 4.08 | edge 1, saturated 16, touches 21 |
| `measured-7` | `spin-nominal` | 0.5 m | A | 196 | 0.07 | 0.15 | 0.26 | edge 10, saturated 20, touches 7 |
| `measured-7` | `spin-nominal` | 0.5 m | B | 192 | 0.08 | 0.20 | 0.27 | edge 8, saturated 11, touches 15 |
| `measured-7` | `spin-nominal` | 0.7 m | A | 229 | 0.11 | 0.25 | 0.37 | edge 1, saturated 19, touches 11 |
| `measured-7` | `spin-nominal` | 0.7 m | B | 211 | 0.11 | 0.23 | 0.38 | edge 1, saturated 16, touches 21 |
| `study` | `spin-placed` | 0.5 m | A | 201 | 1.51 | 2.72 | 49.31 | edge 13, saturated 22, touches 33 |
| `study` | `spin-placed` | 0.5 m | B | 190 | 1.56 | 3.28 | 47.27 | edge 8, saturated 16, touches 35 |
| `study` | `spin-placed` | 0.7 m | A | 252 | 1.47 | 2.68 | 4.80 | edge 1, saturated 18, touches 34 |
| `study` | `spin-placed` | 0.7 m | B | 223 | 1.51 | 2.93 | 3.31 | edge 4, saturated 14, touches 39 |
| `study` | `spin-nominal` | 0.5 m | A | 201 | 0.07 | 0.19 | 47.34 | edge 13, saturated 22, touches 33 |
| `study` | `spin-nominal` | 0.5 m | B | 193 | 0.09 | 0.21 | 47.32 | edge 6, saturated 18, touches 34 |
| `study` | `spin-nominal` | 0.7 m | A | 252 | 0.11 | 0.24 | 0.43 | edge 1, saturated 18, touches 34 |
| `study` | `spin-nominal` | 0.7 m | B | 226 | 0.11 | 0.21 | 0.44 | edge 4, saturated 16, touches 38 |
| `study-7` | `spin-placed` | 0.5 m | A | 193 | 1.54 | 2.99 | 27.31 | edge 10, saturated 18, touches 7 |
| `study-7` | `spin-placed` | 0.5 m | B | 181 | 1.64 | 3.42 | 28.91 | edge 11, saturated 11, touches 15 |
| `study-7` | `spin-placed` | 0.7 m | A | 228 | 1.44 | 2.77 | 3.84 | edge 4, saturated 17, touches 10 |
| `study-7` | `spin-placed` | 0.7 m | B | 205 | 1.61 | 3.19 | 4.02 | edge 5, saturated 14, touches 21 |
| `study-7` | `spin-nominal` | 0.5 m | A | 193 | 0.07 | 0.15 | 0.23 | edge 10, saturated 19, touches 7 |
| `study-7` | `spin-nominal` | 0.5 m | B | 182 | 0.08 | 0.17 | 0.30 | edge 11, saturated 12, touches 14 |
| `study-7` | `spin-nominal` | 0.7 m | A | 228 | 0.11 | 0.23 | 0.47 | edge 3, saturated 16, touches 10 |
| `study-7` | `spin-nominal` | 0.7 m | B | 205 | 0.11 | 0.25 | 0.34 | edge 5, saturated 15, touches 21 |
| `default` | `spin-placed` | 0.5 m | A | 36 | 1.44 | 2.72 | 3.32 | not_searched 25, saturated 27, touches 14 |
| `default` | `spin-placed` | 0.5 m | B | 36 | 1.43 | 3.20 | 3.56 | not_searched 27, saturated 26, touches 11 |
| `default` | `spin-placed` | 0.7 m | A | 36 | 1.47 | 2.76 | 2.80 | not_searched 26, touches 42 |
| `default` | `spin-placed` | 0.7 m | B | 36 | 1.37 | 2.87 | 3.24 | not_searched 26, touches 42 |
| `default` | `spin-nominal` | 0.5 m | A | 36 | 0.08 | 0.14 | 0.14 | not_searched 25, saturated 27, touches 14 |
| `default` | `spin-nominal` | 0.5 m | B | 36 | 0.05 | 0.11 | 0.12 | not_searched 26, saturated 28, touches 12 |
| `default` | `spin-nominal` | 0.7 m | A | 36 | 0.10 | 0.22 | 0.24 | not_searched 26, touches 40 |
| `default` | `spin-nominal` | 0.7 m | B | 36 | 0.11 | 0.20 | 0.20 | not_searched 25, touches 41 |

**The shots with shifted flash numbers** (reported, not a rule; issue #494). A shot is shifted when the flash number that the associate step gave to one or more of its moving ball images is not the true flash of the image (each image of the spin measurement in the two cameras, also an image without an orientation; an image without a true flash does not count). Not known: the shots without an image with a true flash (for example without a trajectory fit). The benchmark does not correct the flash numbers.

Not measured: the data tables have no true flash (section 2).

## 6. Time of the analysis of one shot

The time of `analyse_record` for each shot, against the live budget of 2 s (reported, not a rule). The mark fields of the pattern and the grid of the search of all orientations are made before the first shot of each process (the warm-up of the spin step). The run had 1 process at the same time (row "Load" of section 1): a time with more than one process, or with other work on the computer, is longer than the time of a computer that does only this analysis.

Marked: the time of the marked shot (`time_s`). Plain: the time of the same record with the ball label `normal` (a plain ball, no spin step; `plain_time_s`), in the same process directly before or after the marked shot: the same computer, load and images. The order changes for each record in turn (the index of the record in its session: even, the marked shot first; odd, the plain shot first), thus a cache that the first analysis of a record makes warm helps the two times equally. Ratio: the median of the marked times divided by the median of the plain times. Marked - plain: the median and the largest difference of the two times of one shot (the cost of the marked ball).

| Profile | Set | D | Shots | Marked median (s) | Marked 90 % (s) | Marked largest (s) | Marked above 2 s | Plain median (s) | Plain largest (s) | Plain above 2 s | Ratio | Marked - plain median / largest (s) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `measured` | `spin-placed` | 0.5 m | 52 | 1.61 | 1.98 | 2.70 | 5 | 1.36 | 2.47 | 1 | 1.19 | 0.28 / 1.10 |
| `measured` | `spin-placed` | 0.7 m | 52 | 1.37 | 1.63 | 1.79 | 0 | 1.00 | 1.33 | 0 | 1.37 | 0.40 / 0.57 |
| `measured` | `spin-nominal` | 0.5 m | 52 | 1.62 | 2.01 | 2.42 | 6 | 1.35 | 2.08 | 2 | 1.20 | 0.26 / 0.40 |
| `measured` | `spin-nominal` | 0.7 m | 52 | 1.39 | 1.66 | 1.89 | 0 | 1.02 | 1.49 | 0 | 1.36 | 0.38 / 0.58 |
| `measured-7` | `spin-placed` | 0.5 m | 52 | 1.53 | 1.86 | 2.08 | 2 | 1.23 | 1.83 | 0 | 1.24 | 0.26 / 0.37 |
| `measured-7` | `spin-placed` | 0.7 m | 52 | 1.21 | 1.51 | 1.80 | 0 | 0.88 | 1.25 | 0 | 1.39 | 0.36 / 0.66 |
| `measured-7` | `spin-nominal` | 0.5 m | 52 | 1.51 | 1.83 | 2.30 | 2 | 1.25 | 1.98 | 0 | 1.20 | 0.24 / 0.34 |
| `measured-7` | `spin-nominal` | 0.7 m | 52 | 1.21 | 1.50 | 1.61 | 0 | 0.87 | 1.20 | 0 | 1.39 | 0.36 / 0.59 |
| `study` | `spin-placed` | 0.5 m | 52 | 1.46 | 1.77 | 1.95 | 0 | 1.19 | 1.86 | 0 | 1.23 | 0.25 / 0.45 |
| `study` | `spin-placed` | 0.7 m | 52 | 1.20 | 1.47 | 1.69 | 0 | 0.84 | 1.19 | 0 | 1.42 | 0.37 / 0.53 |
| `study` | `spin-nominal` | 0.5 m | 52 | 1.39 | 1.69 | 2.00 | 1 | 1.16 | 1.69 | 0 | 1.20 | 0.24 / 0.48 |
| `study` | `spin-nominal` | 0.7 m | 52 | 1.17 | 1.41 | 1.79 | 0 | 0.82 | 1.32 | 0 | 1.42 | 0.36 / 0.51 |
| `study-7` | `spin-placed` | 0.5 m | 52 | 1.22 | 1.66 | 1.87 | 0 | 1.00 | 1.63 | 0 | 1.23 | 0.23 / 0.32 |
| `study-7` | `spin-placed` | 0.7 m | 52 | 1.03 | 1.31 | 1.38 | 0 | 0.71 | 1.05 | 0 | 1.44 | 0.34 / 0.47 |
| `study-7` | `spin-nominal` | 0.5 m | 52 | 1.19 | 1.56 | 1.76 | 0 | 0.97 | 1.52 | 0 | 1.23 | 0.22 / 0.32 |
| `study-7` | `spin-nominal` | 0.7 m | 52 | 1.04 | 1.29 | 1.73 | 0 | 0.70 | 1.21 | 0 | 1.47 | 0.32 / 0.52 |
| `default` | `spin-placed` | 0.5 m | 52 | 0.48 | 0.69 | 0.84 | 0 | 0.40 | 0.83 | 0 | 1.19 | 0.01 / 0.22 |
| `default` | `spin-placed` | 0.7 m | 52 | 0.39 | 0.50 | 0.59 | 0 | 0.31 | 0.56 | 0 | 1.26 | 0.01 / 0.35 |
| `default` | `spin-nominal` | 0.5 m | 52 | 0.48 | 0.68 | 0.82 | 0 | 0.40 | 0.79 | 0 | 1.21 | 0.02 / 0.20 |
| `default` | `spin-nominal` | 0.7 m | 52 | 0.37 | 0.51 | 0.57 | 0 | 0.30 | 0.55 | 0 | 1.26 | 0.01 / 0.32 |

The first marked shot of a process (after the warm-up of the spin step and after one analysis of the same record as a plain ball, not timed: thus the time does not contain the first-call costs of the steps of a plain ball), and the same shot analysed again at the end of its session: `spin-placed` 0.5 m record 1: 2.38 s, again 1.49 s.

## 7. Number of turns

The candidates of the number of turns that fit the images (vision-design.md section 8.7.1 step 7), for the shots with a measured spin of each profile. Not the best fit: the shots where the spin model selected a candidate that is not the candidate with the smallest chi2 (`turns_disagree`). Wrong turns: shots with a measured spin rate error of 10 % or more and more than one candidate.

| Profile | Flashes | Measured spins | Candidates: shots | Not the best fit | The shots that are not the best fit | Wrong turns |
| --- | --- | --- | --- | --- | --- | --- |
| `measured` | 8 x 1750 us, 2 before the impact | 192 | 1: 192 | 0 | - | 0 |
| `measured-7` | 7 x 2000 us, 2 before the impact | 208 | 1: 208 | 0 | - | 0 |
| `study` | 8 x 1750 us, 2 before the impact | 192 | 1: 192 | 0 | - | 0 |
| `study-7` | 7 x 2000 us, 2 before the impact | 208 | 1: 208 | 0 | - | 0 |
| `default` | 3 x 1500 us, 1 before the impact | 72 | 1: 72 | 0 | - | 0 |

## 8. The profiles

The rules 1 to 4 of section 2 on the set `spin-placed` of each profile (issue #310). Only the profile `measured` is in the result of section 2; the other lines are reported, not a rule (a decision of the owner). The profile `default` has 1 flash before the impact, thus 2 moving ball flashes: a measured spin of it has the status `estimated` (flag `spin_few_flashes`, vision-design.md section 10.1).

| Profile | Flashes | Shots `spin-placed` | Measured | (a) | (b) | Status `measured` | Outside | Rules 1 to 4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `measured` | 8 x 1750 us, 2 before the impact | 104 | 96 | 96 | 96 | 96 | 0 | fail: rule 4 (0.5 m camera A), rule 4 (0.5 m camera B) |
| `measured-7` | 7 x 2000 us, 2 before the impact | 104 | 104 | 104 | 104 | 104 | 0 | fail: rule 4 (0.5 m camera A), rule 4 (0.5 m camera B) |
| `study` | 8 x 1750 us, 2 before the impact | 104 | 96 | 96 | 96 | 96 | 0 | fail: rule 4 (0.5 m camera A), rule 4 (0.5 m camera B) |
| `study-7` | 7 x 2000 us, 2 before the impact | 104 | 104 | 104 | 102 | 102 | 0 | fail: rule 4 (0.5 m camera A), rule 4 (0.5 m camera B) |
| `default` | 3 x 1500 us, 1 before the impact | 104 | 36 | 36 | 0 | 0 | 0 | fail: rule 3 (0.5 m), rule 3 (0.7 m) |

## 9. Notes

Written by a person, not by the command (the file `vision-benchmark-vision-8/notes.md`).

### 9.1 The largest orientation errors (flash numbers shifted by one)

The largest orientation errors of section 5 are not errors of the orientations. The associate step gave each image of these shots the number of the flash before the true one (vision-design.md section 8.2 step 5, the reason `rival`), and the data tables of this report compare each image with the truth of the flash number given. The error is thus the turn of the ball in one flash time, the same turn in the ball frame for each image. The earlier version of this text called the cause a near-symmetry of the pattern `a1`. That was wrong: the study of issue #305 (pull request #446; ball-marking-pattern.md section 6.1) found no near-symmetry of `a1`. The errors against the true flash in this section are numbers of that study (analysis 0.10.1).

- `spin-nominal` at 0.5 m (profile `measured`), record 40, a driver at 2195 RPM: all the 9 images of the two cameras that give an orientation have the same error of 23 degrees, with a score of 0.996. The ball turns 23.1 degrees in one flash time. Against the true flash the largest error is 0.18 degrees. The spin of this shot is within the targets (rate error 0.05 %, axis error less than 0.15 degrees). The same shot of `spin-placed` gives orientation errors of less than 2.1 degrees.
- `spin-placed` at 0.5 m (profile `measured`), record 47, a driver at 3233 RPM: since analysis 0.9.1 (detector 1.8.0, #302; measured again in pull request #322) the 8 images that give an orientation have errors of 33.1 to 34.1 degrees. The ball turns 33.9 degrees in one flash time. Against the true flash the largest error is 1.83 degrees. The spin of the shot is within the targets (rate error 0.07 %, axis error 0.2 degrees). This shot makes rule 4 fail at 0.5 m in this report (largest 33.6 degrees for camera A and 34.1 degrees for camera B; the limit is 5 degrees). With analysis 0.9.0 the largest values were 4.68 and 3.60 degrees. Analysis 0.10.0 (issue #307) gives the same orientations: rule 4 fails at 0.5 m for this cause only.
- The other profiles at 0.5 m (part `profiles`, issue #310), each time in all the images of one shot with a correct spin: `measured-7` and `study-7` `spin-placed` record 40 (the driver at 2195 RPM; 26.8 to 29.0 degrees; rate errors -0.89 % and -1.94 %, axis errors less than 0.25 degrees), `study` record 4 of the two sets (a 5i at 4502 RPM; 45.2 to 49.3 degrees; rate errors 0.03 % and -1.22 %, axis errors less than 0.15 degrees). The ball turns 26.3 and 47.3 degrees in one flash time. The study rendered these shots again: each image is shifted by one flash, and the largest errors against the true flash are 0.22 to 3.11 degrees. Rule 4 would fail at 0.5 m on each of these profiles for this cause (section 8).

The spin does not change with a shift that is the same for all the images of a shot: only the differences of the times of the flashes count, and the times between the flashes of these profiles are equal. The launch time and the impact time of such a shot are wrong by one flash time. The orientation of one image is not in `analysis.json`; the spin is the result.

The owner decided on 25 December 2026 (issue #305): the benchmark compares the orientation of each image with the truth of the flash that the image really shows, and it reports the shots with shifted flash numbers as a number of its own. The limits of rule 4 did not change. The data tables of this report are of an earlier version and have no true flash, thus rule 4 still fails here. The flash numbers of the associate step are not corrected: issue #494.

### 9.2 The time of one shot

Issue #306 (pull request #322, the faster spin step). Profile `measured`, on 1 process without other work, section 6 (analysis 0.10.0): at 0.5 m 5 of 52 shots of `spin-placed` and 6 of 52 of `spin-nominal` take more than 2 s (largest 2.70 s); at 0.7 m none (largest 1.89 s). The same records as a plain ball (no spin step) take 1.36 s and 1.00 s (median, `spin-placed`), and at 0.5 m 1 plain shot of `spin-placed` and 2 of `spin-nominal` take more than 2 s (largest 2.47 s). Thus at 0.5 m the time above 2 s comes mostly from the steps of a plain ball (the detection of the frames, approximately 1 s of the time of a shot at 0.5 m; issue #323); the spin step adds 0.28 s (median) at 0.5 m and 0.40 s at 0.7 m. The final run of pull request #322 (analysis 0.9.1, the same computer without other work) gave 5 and 6 shots above 2 s at 0.5 m (largest 2.36 s) and none at 0.7 m: the new status rule of analysis 0.10.0 does not change the time. The sessions were rendered by runs on 4 processes; this run used them again. The budget of 2 s is reported, not a rule.

The live path of the app was measured with `python -m flopshot.runner.livetime` (the marked sessions of this report, a shot each 4 s): the calculation of a marked shot took longer than in this report (median 2.1 s to 2.2 s in one run, 1.7 s at 0.7 m in a second run of the same records). The cause is not known: issue #325.

### 9.3 Numbers of other issues (measured only, nothing corrected)

These numbers were measured on the development PC during the work of the spin step (pull request #303), on the sets of full swings of `flopshot.synth.sets` (profile `measured`, 0.5 m and 0.7 m, the pattern `a1`, the dots with a placement error of 1.5 degrees), not on the spin sets. No new set was made for them.

- Slow shots with overlapping ball images (#100): `LW` at 1750 µs gives no measured spin (`no_images`, the images touch) in 6 of 72 shots. Chips (8 shots, 0.5 m): 2 with a measured spin (within 0.5 % and 0.3 degrees), 3 `no_images` (saturated or touching images), 3 without a trajectory fit. In the spin sets of this report: 4 of 52 shots at each distance (`SW`, `PW`, `9i`, `GW` with a high spin and a low speed), all `no_images` with touching images (section 4).
- A longer time between the flashes (#98, #286): at 3000 µs, 7 of 8 shots with a measured spin (within 0.8 % and 0.5 degrees). At 3500 µs, 8 of 8 shots with a measured spin, after the correction of the selection of the number of turns in pull request #303 (it compares the spin vectors). The earlier version, which compared only the spin rates, selected the opposite sense of the spin (a top spin) in 4 of 8 shots.
- A saturated marked ball (#302): with the strobe 2.5 times brighter (`full-irons`, 0.5 m, 4 shots) the trajectory fit is `ok` in 4 of 4, but all the moving ball images are saturated: no measured spin, the spin of the model is used. The marked ball at rest at 0.5 m on the profile `measured` gave no failed fit in 72 shots. The study profile of #302 was not run.

### 9.4 The status `measured` and the profiles (issues #307 and #310)

The share of the status `measured` (section 4): on the profile `measured`, 192 of 192 measured spins (48 of 48 in each set and distance). With analysis 0.9.1 (the data of pull request #322) it was 42, 35, 39 and 34 of 48 (`spin-placed` 0.5 m and 0.7 m, `spin-nominal` 0.5 m and 0.7 m): the other spins had the flag `saturated` (issue #307). A run of the other profiles with analysis 0.9.1 (the same sessions, numbers of the build agent of #307, #308 and #310) gave 38 to 45 of 52 (`measured-7`, `study-7`), 35 to 37 of 48 (`study`) and 9 or 10 of 18 (`default`).

The profiles other than `measured` are reported only (section 8). `measured-7` and `study-7` (7 flashes, 2000 µs) give a measured spin in each of the 104 shots of each set, also the 4 slow wedge shots that the 8 flashes at 1750 µs lose (the ball images touch). `default` (3 flashes, 1 before the impact) gives a measured spin in 18 of 52 shots: only 2 flashes have moving ball images, thus the spin step needs both flashes in the two cameras, and a saturated or touching image, or an image that is not searched, leaves no spin. Each of these 18 spins is within the targets, and each is `estimated` (flag `spin_few_flashes`). On this profile rule 3 fails. Rule 4 fails at 0.5 m on each other profile (section 9.1).

The number of turns: each measured spin of each profile has 1 candidate (section 7), thus the spin model had nothing to select (no shot with `turns_disagree`). The cause: a candidate differs by one turn (360 degrees) between two flashes. For a rotation of φ between two flashes the nearest other candidate is the opposite sense with 360 degrees − φ: for the spins of these sets (at most approximately 10 500 RPM, φ at most 110 degrees at 1750 µs and 126 degrees at 2000 µs) that is a spin of more than 19 000 RPM, above the limit of 16 000 RPM (`rate_max_rpm`). The rate of that candidate is 30 000 RPM less the spin at 2000 µs, and 34 286 RPM less the spin at 1750 µs: a second candidate below 16 000 RPM needs a spin of 14 000 RPM or more at 2000 µs (the profiles with 7 flashes), and is not possible at 1750 µs. The sets have no such spin; the selection of the turns of the profiles with 7 flashes is thus not tested by these sets.
