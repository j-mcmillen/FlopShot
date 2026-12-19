# Vision 8 benchmark: measured spin of a marked ball

This document is the error report of task V8-T4 (issue #105). A command makes it: do not edit it by hand. To make it again, run the command of section 1 (`software/host/README.md`). The data tables are in [`vision-benchmark-vision-8/`](vision-benchmark-vision-8/): `shots.csv` (one row for each shot), `images.csv` (one row for each moving ball image), `cells.csv` (the table of section 3) and `run.json` (the run).

Limit: synthetic shot data proves the calculations only. The images and the truth come from a model. A real ball that moves has no second source at this time. A real camera, a real strobe and a real time error can give errors that this report does not show (vision plan, section 7). The marked ball of the renderer has no dimples and no gloss, and the light model of the renderer is approximately the light model of the method (the method fits the light from the image). The pattern `a1` is provisional (#134). Nobody printed the jig: the placement error of 1.5 degrees is an assumption. The check with real shots is #136.

## 1. The run

| Item | Value |
| --- | --- |
| Part | `full`: The full run: all the shots of spin-placed and spin-nominal, full size. |
| Versions | analysis 0.9.1 |
| Commit | `c2321ebac4efb4c92ad33b32ff2d737beb37262d` |
| Date (UTC) | 2026-12-19T06:05:07Z |
| Profiles | `measured` |
| Distances | 0.5 m, 0.7 m |
| Image size | 1280 x 800 |
| Shots | 208 |
| Sets and seeds | `spin-nominal` 72110 (sessions 721103000, 721103200); `spin-placed` 72111 (sessions 721113000, 721113200) |
| Time | 579.2 s on 1 process (render 2163.0 s, of which 0.0 s in this run; analysis 578.4 s; sums of the processes). The render time of the sessions that this run did not make is the time of the run that made them (row "Load") |
| Platform | Windows AMD64, Python 3.13.18 |
| Load | no other work during the analysis (1 process); the sessions and the render time are of an earlier run of the same command with --jobs 4 |
| Command | `flopshot-benchmark-v8 run --part full --profile measured --distance 0.5,0.7 --jobs 1` |
| Note | Development PC (Windows, 8 threads). The sessions were rendered by an earlier run of the same command with --jobs 4 and reused (the same spec hashes). |

## 2. The rule and the result

The targets (vision-plan.md section 5, Vision 8): the error of the spin rate less than 10 %, the error of the spin axis less than 3 degrees, for 95 of 100 shots (vision-design.md section 10.2), at 0.5 m and at 0.7 m. The targets apply to the set `spin-placed` (the dots of the ball moved by 1.5 degrees; owner decision 4 of 17 December 2026). The analysis uses the nominal pattern. The set `spin-nominal` (the same shots and balls with the nominal dots) is reported only.

Which shots count:

- A shot has a **measured spin** when the spin rate has the method `pattern`. A shot without a measured spin has the spin of the spin model (or none). It is not in the rule of the errors (rule 2), and it counts against the share of the shots with a measured spin (rule 3). The table of section 4 gives the reason of each such shot.
- Reading (a): a measured spin with the two errors less than the limits, whatever the status. Reading (b): reading (a), and the two values have the status `measured`. The rules use reading (a); the tables give both.
- A spin axis error is the difference of the angles (degrees). A measured spin without a spin axis (a spin rate of less than 100 RPM) is outside.

The rules:

0. The shots are the part: each set of the part at each distance (0.5 m and 0.7 m) with all its shots, no other shot, and the run is complete. A run of only a part of the sets, shots or distances does not pass.

The other rules apply to the set `spin-placed`, each distance:

1. No measured spin value (each status) has an error of the limit or more. A value that is not a finite number counts as outside.
2. Reading (a) for 95 of 100 of the shots with a measured spin.
3. Part `full`: 85 of 100 of the shots or more have a measured spin. Part `ci`: 11 shots or more of the part inside by reading (a).
4. The orientation error of one image, for each camera: 95 % of the images within 4 degrees and none above 5 degrees. A camera without an image with an orientation fails.

Rule 4 checks only a part of the limit of the orientation error of one image of vision-design.md section 8.7.1: the 95 % value and the largest value of the set `spin-placed`. The median of 2 degrees and the limit of 0.5 degrees of the nominal dots (set `spin-nominal`) are not checked. The set `spin-nominal` breaks the limit of the nominal dots: one shot at 0.5 m has an orientation error of approximately 23 degrees in each image (a near-symmetry of the visible dots; the spin of that shot is correct; section 5 and section 8).

Result:

- PASS rule 0: the shots of the part: 208 of 208
- PASS rule 1: measured spin values outside the limits: 0
- PASS rule 2: 0.5 m: reading (a) 48 of 48 shots with a measured spin, 46 required
- PASS rule 2: 0.7 m: reading (a) 48 of 48 shots with a measured spin, 46 required
- PASS rule 3: 0.5 m: shots with a measured spin 48 of 52, 45 required
- PASS rule 3: 0.7 m: shots with a measured spin 48 of 52, 45 required
- FAIL rule 4: 0.5 m camera A: orientation error 95 % 2.89 deg (at most 4), largest 33.61 deg (at most 5), 205 images
- FAIL rule 4: 0.5 m camera B: orientation error 95 % 3.27 deg (at most 4), largest 34.10 deg (at most 5), 203 images
- PASS rule 4: 0.7 m camera A: orientation error 95 % 2.92 deg (at most 4), largest 4.06 deg (at most 5), 254 images
- PASS rule 4: 0.7 m camera B: orientation error 95 % 2.90 deg (at most 4), largest 3.78 deg (at most 5), 232 images

**The check of the targets (full): fail.**

## 3. Errors by set, distance and club group

Measured: shots with a measured spin. Outside: measured spin values with an error of the limit or more (rule 1). Required: 95 of 100 of the shots with a measured spin. Errors: absolute values. z: the error divided by the uncertainty (an honest uncertainty gives an RMS of approximately 1 and few values above 3); the uncertainty of the spin axis contains the uncertainty of the level. `driver-low`: driver shots of 2600 RPM or less.

| Set | D | Group | Shots | Measured | (a) | (b) | Outside | Required | Rate error median / max (%) | Axis error median / max (deg) | Rate z RMS / > 3 | Axis z RMS / > 3 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `spin-placed` | 0.5 m | driver-low | 5 | 5 | 5 | 5 | 0 | 5 | 1.26 / 2.24 | 0.06 / 0.30 | 1.12 / 0 | 0.24 / 0 |
| `spin-placed` | 0.5 m | driver | 3 | 3 | 3 | 3 | 0 | 3 | 1.04 / 1.57 | 0.22 / 0.48 | 1.41 / 0 | 0.40 / 0 |
| `spin-placed` | 0.5 m | woods | 8 | 8 | 8 | 8 | 0 | 8 | 0.66 / 1.14 | 0.10 / 0.42 | 0.91 / 0 | 0.44 / 0 |
| `spin-placed` | 0.5 m | hybrids | 8 | 8 | 8 | 8 | 0 | 8 | 0.33 / 0.80 | 0.21 / 0.68 | 0.78 / 0 | 0.43 / 0 |
| `spin-placed` | 0.5 m | irons | 12 | 11 | 11 | 9 | 0 | 11 | 0.26 / 1.22 | 0.07 / 0.20 | 1.07 / 0 | 0.27 / 0 |
| `spin-placed` | 0.5 m | wedges | 16 | 13 | 13 | 9 | 0 | 13 | 0.18 / 0.57 | 0.09 / 0.24 | 1.15 / 0 | 0.32 / 0 |
| `spin-placed` | 0.5 m | **all** | 52 | 48 | 48 | 42 | 0 | 46 | 0.30 / 2.24 | 0.09 / 0.68 | 1.06 / 0 | 0.35 / 0 |
| `spin-placed` | 0.7 m | driver-low | 5 | 5 | 5 | 5 | 0 | 5 | 0.80 / 1.03 | 0.09 / 0.22 | 0.92 / 0 | 0.21 / 0 |
| `spin-placed` | 0.7 m | driver | 3 | 3 | 3 | 1 | 0 | 3 | 0.70 / 1.03 | 0.11 / 0.31 | 1.43 / 0 | 0.44 / 0 |
| `spin-placed` | 0.7 m | woods | 8 | 8 | 8 | 6 | 0 | 8 | 0.42 / 0.79 | 0.17 / 0.37 | 0.98 / 0 | 0.60 / 0 |
| `spin-placed` | 0.7 m | hybrids | 8 | 8 | 8 | 6 | 0 | 8 | 0.36 / 0.92 | 0.07 / 0.73 | 1.15 / 0 | 0.69 / 0 |
| `spin-placed` | 0.7 m | irons | 12 | 11 | 11 | 8 | 0 | 11 | 0.13 / 0.51 | 0.12 / 0.27 | 0.69 / 0 | 0.46 / 0 |
| `spin-placed` | 0.7 m | wedges | 16 | 13 | 13 | 9 | 0 | 13 | 0.13 / 0.29 | 0.16 / 0.36 | 0.64 / 0 | 0.54 / 0 |
| `spin-placed` | 0.7 m | **all** | 52 | 48 | 48 | 35 | 0 | 46 | 0.22 / 1.03 | 0.13 / 0.73 | 0.91 / 0 | 0.53 / 0 |
| `spin-nominal` | 0.5 m | driver-low | 5 | 5 | 5 | 5 | 0 | 5 | 0.05 / 0.17 | 0.06 / 0.15 | 0.05 / 0 | 0.08 / 0 |
| `spin-nominal` | 0.5 m | driver | 3 | 3 | 3 | 3 | 0 | 3 | 0.06 / 0.11 | 0.01 / 0.02 | 0.07 / 0 | 0.02 / 0 |
| `spin-nominal` | 0.5 m | woods | 8 | 8 | 8 | 7 | 0 | 8 | 0.04 / 0.08 | 0.01 / 0.02 | 0.06 / 0 | 0.02 / 0 |
| `spin-nominal` | 0.5 m | hybrids | 8 | 8 | 8 | 7 | 0 | 8 | 0.03 / 0.08 | 0.03 / 0.11 | 0.05 / 0 | 0.08 / 0 |
| `spin-nominal` | 0.5 m | irons | 12 | 11 | 11 | 9 | 0 | 11 | 0.03 / 0.06 | 0.01 / 0.03 | 0.07 / 0 | 0.05 / 0 |
| `spin-nominal` | 0.5 m | wedges | 16 | 13 | 13 | 8 | 0 | 13 | 0.01 / 0.04 | 0.01 / 0.03 | 0.06 / 0 | 0.04 / 0 |
| `spin-nominal` | 0.5 m | **all** | 52 | 48 | 48 | 39 | 0 | 46 | 0.02 / 0.17 | 0.01 / 0.15 | 0.06 / 0 | 0.05 / 0 |
| `spin-nominal` | 0.7 m | driver-low | 5 | 5 | 5 | 4 | 0 | 5 | 0.05 / 0.08 | 0.04 / 0.07 | 0.06 / 0 | 0.09 / 0 |
| `spin-nominal` | 0.7 m | driver | 3 | 3 | 3 | 1 | 0 | 3 | 0.02 / 0.06 | 0.03 / 0.04 | 0.05 / 0 | 0.08 / 0 |
| `spin-nominal` | 0.7 m | woods | 8 | 8 | 8 | 6 | 0 | 8 | 0.04 / 0.11 | 0.03 / 0.05 | 0.11 / 0 | 0.09 / 0 |
| `spin-nominal` | 0.7 m | hybrids | 8 | 8 | 8 | 6 | 0 | 8 | 0.03 / 0.04 | 0.01 / 0.03 | 0.06 / 0 | 0.05 / 0 |
| `spin-nominal` | 0.7 m | irons | 12 | 11 | 11 | 8 | 0 | 11 | 0.02 / 0.03 | 0.02 / 0.07 | 0.05 / 0 | 0.11 / 0 |
| `spin-nominal` | 0.7 m | wedges | 16 | 13 | 13 | 9 | 0 | 13 | 0.01 / 0.03 | 0.03 / 0.08 | 0.06 / 0 | 0.11 / 0 |
| `spin-nominal` | 0.7 m | **all** | 52 | 48 | 48 | 34 | 0 | 46 | 0.02 / 0.11 | 0.02 / 0.08 | 0.07 / 0 | 0.09 / 0 |

## 4. Shots without a measured spin, and the status

Reason: the reason of the spin step (`no_images`: too few moving ball images give an orientation; `no_anchor`, `few_orientations`, `fit_failed`, `rate_too_high`, `turns_unknown`, `error`: vision-design.md section 8.7.1 step 6), or `no_fit` (the fit of the trajectory is not `ok`: the spin step does not run). Image reasons: the reasons of the images of the shot (vision-design.md section 8.7.1 step 4). Status: of the measured spin rate.

| Set | D | Shots | No measured spin | Reasons | Status measured / estimated | The shots |
| --- | --- | --- | --- | --- | --- | --- |
| `spin-placed` | 0.5 m | 52 | 4 | no_images 4 | 42 / 6 | record 7 SW no_images (touches:5); record 19 PW no_images (touches:9); record 24 9i no_images (saturated:1;touches:10); record 25 GW no_images (saturated:2;touches:10) |
| `spin-placed` | 0.7 m | 52 | 4 | no_images 4 | 35 / 13 | record 7 SW no_images (touches:7); record 19 PW no_images (touches:6); record 24 9i no_images (saturated:1;touches:10); record 25 GW no_images (saturated:1;touches:5) |
| `spin-nominal` | 0.5 m | 52 | 4 | no_images 4 | 39 / 9 | record 7 SW no_images (touches:5); record 19 PW no_images (touches:9); record 24 9i no_images (saturated:2;touches:10); record 25 GW no_images (saturated:2;touches:10) |
| `spin-nominal` | 0.7 m | 52 | 4 | no_images 4 | 34 / 14 | record 7 SW no_images (touches:7); record 19 PW no_images (touches:6); record 24 9i no_images (saturated:2;touches:10); record 25 GW no_images (saturated:1;touches:5) |

All sets: 150 measured spins with the status `measured`, 42 with `estimated` (a flag of vision-design.md section 10.1, for example `saturated`, or a top spin).

## 5. Orientation error of one image

The angle between the orientation of the ball in one moving ball image and the truth, for the images that give an orientation (`images.csv`). Reasons: the images that give no orientation.

| Set | D | Camera | Images | Median (deg) | 95 % (deg) | Largest (deg) | Reasons |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `spin-placed` | 0.5 m | A | 205 | 1.45 | 2.89 | 33.61 | edge 12, saturated 24, touches 31 |
| `spin-placed` | 0.5 m | B | 203 | 1.62 | 3.27 | 34.10 | edge 12, saturated 10, touches 29 |
| `spin-placed` | 0.7 m | A | 254 | 1.42 | 2.92 | 4.06 | edge 2, saturated 18, touches 24 |
| `spin-placed` | 0.7 m | B | 232 | 1.55 | 2.90 | 3.78 | edge 5, saturated 15, touches 43 |
| `spin-nominal` | 0.5 m | A | 205 | 0.07 | 0.19 | 23.12 | edge 13, saturated 22, touches 31 |
| `spin-nominal` | 0.5 m | B | 203 | 0.08 | 0.19 | 23.06 | edge 11, saturated 14, touches 29 |
| `spin-nominal` | 0.7 m | A | 255 | 0.11 | 0.24 | 0.33 | edge 2, saturated 18, touches 23 |
| `spin-nominal` | 0.7 m | B | 229 | 0.11 | 0.22 | 0.43 | edge 5, saturated 17, touches 43 |

## 6. Time of the analysis of one shot

The time of `analyse_record` for each shot, against the live budget of 2 s (reported, not a rule). The mark fields of the pattern and the grid of the search of all orientations are made before the first shot of each process (the warm-up of the spin step). The run had 1 process at the same time (row "Load" of section 1): a time with more than one process, or with other work on the computer, is longer than the time of a computer that does only this analysis.

Marked: the time of the marked shot (`time_s`). Plain: the time of the same record with the ball label `normal` (a plain ball, no spin step; `plain_time_s`), in the same process directly before or after the marked shot: the same computer, load and images. The order changes for each record in turn (the index of the record in its session: even, the marked shot first; odd, the plain shot first), thus a cache that the first analysis of a record makes warm helps the two times equally. Ratio: the median of the marked times divided by the median of the plain times. Marked - plain: the median and the largest difference of the two times of one shot (the cost of the marked ball).

| Set | D | Shots | Marked median (s) | Marked 90 % (s) | Marked largest (s) | Marked above 2 s | Plain median (s) | Plain largest (s) | Plain above 2 s | Ratio | Marked - plain median / largest (s) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `spin-placed` | 0.5 m | 52 | 1.60 | 1.98 | 2.33 | 5 | 1.36 | 2.10 | 1 | 1.18 | 0.27 / 0.62 |
| `spin-placed` | 0.7 m | 52 | 1.36 | 1.66 | 1.71 | 0 | 0.99 | 1.34 | 0 | 1.38 | 0.39 / 0.85 |
| `spin-nominal` | 0.5 m | 52 | 1.61 | 2.01 | 2.36 | 6 | 1.34 | 2.07 | 1 | 1.20 | 0.25 / 0.41 |
| `spin-nominal` | 0.7 m | 52 | 1.37 | 1.61 | 1.83 | 0 | 1.01 | 1.51 | 0 | 1.36 | 0.36 / 0.58 |

The first marked shot of a process (after the warm-up of the spin step and after one analysis of the same record as a plain ball, not timed: thus the time does not contain the first-call costs of the steps of a plain ball), and the same shot analysed again at the end of its session: `spin-placed` 0.5 m record 1: 1.51 s, again 1.46 s.

## 7. Number of turns

The candidates of the number of turns that fit the images (vision-design.md section 8.7.1 step 7), for the shots with a measured spin: 1 candidate: 192 shots. Shots where the data prefer another candidate than the spin model: 0.

## 8. Notes

Written by a person, not by the command (the file `vision-benchmark-vision-8/notes.md`).

### 8.1 The largest orientation errors of the set `spin-nominal`

Section 5 gives a largest orientation error of 23 degrees for `spin-nominal` at 0.5 m. All these values are of one shot: record 40, a driver at 2195 RPM. All the 9 images of the two cameras that give an orientation have the same error of 23 degrees, with a score of 0.996. The error is the same turn in the ball frame for each image: the visible dots of the pattern `a1` are almost the same after this turn of the ball (a near-symmetry), and a low spin shows almost the same part of the ball in each flash. The rotations between the flashes are thus correct, and the spin of this shot is within the targets (rate error 0.05 %, axis error less than 0.15 degrees). The same shot of `spin-placed` gives orientation errors of less than 2.1 degrees. The orientation of one image is not in `analysis.json`; the spin is the result. vision-design.md section 8.7.1 tells it. Not corrected.

Analysis 0.9.1 (detector 1.8.0, #302; measured again in pull request #322, the results of #322 are the same as those of 0.9.1 before #306): the same near-symmetry now also occurs in the set `spin-placed` at 0.5 m, record 47 (a driver at 3233 RPM). The 8 images that give an orientation have errors of 33.1 to 34.1 degrees; the spin of the shot is within the targets (rate error 0.07 %, axis error 0.2 degrees). This shot makes rule 4 fail at 0.5 m (largest 33.6 degrees for camera A and 34.1 degrees for camera B; the limit is 5 degrees). With analysis 0.9.0 the largest values were 4.68 and 3.60 degrees. Not corrected (a decision of the owner).

### 8.2 The time of one shot

Issue #306 (pull request #322, the faster spin step). On 1 process without other work, section 6: at 0.5 m 5 of 52 shots of `spin-placed` and 6 of 52 of `spin-nominal` take more than 2 s (largest 2.36 s); at 0.7 m none (largest 1.83 s). The same records as a plain ball (no spin step) take 1.36 s and 0.99 s (median, `spin-placed`), and at 0.5 m one plain shot of each set takes more than 2 s (largest 2.10 s). Thus at 0.5 m the time above 2 s comes mostly from the steps of a plain ball (the detection of the frames, approximately 1 s of the time of a shot at 0.5 m; issue #323); the spin step adds 0.27 s (median) at 0.5 m and 0.39 s at 0.7 m. The sessions were rendered by a run on 4 processes; this run used them again. The budget of 2 s is reported, not a rule.

The live path of the app was measured with `python -m flopshot.runner.livetime` (the marked sessions of this report, a shot each 4 s): the calculation of a marked shot took longer than in this report (median 2.1 s to 2.2 s in one run, 1.7 s at 0.7 m in a second run of the same records). The cause is not known: issue #325.

### 8.3 Numbers of other issues (measured only, nothing corrected)

These numbers were measured on the development PC during the work of the spin step (pull request #303), on the sets of full swings of `flopshot.synth.sets` (profile `measured`, 0.5 m and 0.7 m, the pattern `a1`, the dots with a placement error of 1.5 degrees), not on the spin sets. No new set was made for them.

- Slow shots with overlapping ball images (#100): `LW` at 1750 µs gives no measured spin (`no_images`, the images touch) in 6 of 72 shots. Chips (8 shots, 0.5 m): 2 with a measured spin (within 0.5 % and 0.3 degrees), 3 `no_images` (saturated or touching images), 3 without a trajectory fit. In the spin sets of this report: 4 of 52 shots at each distance (`SW`, `PW`, `9i`, `GW` with a high spin and a low speed), all `no_images` with touching images (section 4).
- A longer time between the flashes (#98, #286): at 3000 µs, 7 of 8 shots with a measured spin (within 0.8 % and 0.5 degrees). At 3500 µs, 8 of 8 shots with a measured spin, after the correction of the selection of the number of turns in pull request #303 (it compares the spin vectors). The earlier version, which compared only the spin rates, selected the opposite sense of the spin (a top spin) in 4 of 8 shots.
- A saturated marked ball (#302): with the strobe 2.5 times brighter (`full-irons`, 0.5 m, 4 shots) the trajectory fit is `ok` in 4 of 4, but all the moving ball images are saturated: no measured spin, the spin of the model is used. The marked ball at rest at 0.5 m on the profile `measured` gave no failed fit in 72 shots. The study profile of #302 was not run.
