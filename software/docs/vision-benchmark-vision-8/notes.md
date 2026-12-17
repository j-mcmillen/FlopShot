### 8.1 The largest orientation errors of the set `spin-nominal`

Section 5 gives a largest orientation error of 23 degrees for `spin-nominal` at 0.5 m. All these values are of one shot: record 40, a driver at 2195 RPM. All the 9 images of the two cameras that give an orientation have the same error of 23 degrees, with a score of 0.996. The error is the same turn in the ball frame for each image: the visible dots of the pattern `a1` are almost the same after this turn of the ball (a near-symmetry), and a low spin shows almost the same part of the ball in each flash. The rotations between the flashes are thus correct, and the spin of this shot is within the targets (rate error 0.05 %, axis error less than 0.15 degrees). The same shot of `spin-placed` gives orientation errors of less than 2.1 degrees. The orientation of one image is not in `analysis.json`; the spin is the result. vision-design.md section 8.7.1 tells it. Not corrected.

### 8.2 The time of one shot

On 1 process without other work, 11 of the 104 shots at 0.5 m take more than 2 s (largest 2.47 s), and none at 0.7 m. In the earlier render run on 4 processes with the tests running at the same time, 158 of 208 shots took more than 2 s (median 2.66 s, largest 4.68 s). The budget of 2 s is reported, not a rule.

### 8.3 Numbers of other issues (measured only, nothing corrected)

These numbers were measured on the development PC during the work of the spin step (pull request #303), on the sets of full swings of `flopshot.synth.sets` (profile `measured`, 0.5 m and 0.7 m, the pattern `a1`, the dots with a placement error of 1.5 degrees), not on the spin sets. No new set was made for them.

- Slow shots with overlapping ball images (#100): `LW` at 1750 µs gives no measured spin (`no_images`, the images touch) in 6 of 72 shots. Chips (8 shots, 0.5 m): 2 with a measured spin (within 0.5 % and 0.3 degrees), 3 `no_images` (saturated or touching images), 3 without a trajectory fit. In the spin sets of this report: 4 of 52 shots at each distance (`SW`, `PW`, `9i`, `GW` with a high spin and a low speed), all `no_images` with touching images (section 4).
- A longer time between the flashes (#98, #286): at 3000 µs, 7 of 8 shots with a measured spin (within 0.8 % and 0.5 degrees). At 3500 µs, 8 of 8 shots with a measured spin, after the correction of the selection of the number of turns in pull request #303 (it compares the spin vectors). The earlier version, which compared only the spin rates, selected the opposite sense of the spin (a top spin) in 4 of 8 shots.
- A saturated marked ball (#302): with the strobe 2.5 times brighter (`full-irons`, 0.5 m, 4 shots) the trajectory fit is `ok` in 4 of 4, but all the moving ball images are saturated: no measured spin, the spin of the model is used. The marked ball at rest at 0.5 m on the profile `measured` gave no failed fit in 72 shots. The study profile of #302 was not run.
