# Benchmark of fast balls with few ball images

This document is the error report of issue #692. It compares the analysis before the issue (version 0.22.0, settings 0.15.0) with version 0.23.0 (settings 0.16.0). The tool `tools/fast_balls.py` (`software/host/README.md`, "Fast balls with few ball images") makes the shots and the numbers. The values of each shot are in [`vision-benchmark-fast-balls/`](vision-benchmark-fast-balls/): `grid-before.csv`, `grid-now.csv`, `random-before.csv`, `random-now.csv`. Only the tool reads the truth, not the analysis.

**Limit: all the shots are synthetic.** The calibration of the cameras is exact, the ball has no glare, each flash gives the same light and the background is dark. A real shot has larger errors. No real shot of more than 27 m/s exists at this time.

## 1. The shots

The ball at rest is near the middle of the picture, thus a ball of 60 m/s to 75 m/s is in the picture for 2 to 4 flashes only.

| Item | Value |
| --- | --- |
| Cameras | The measured unit of the owner, 1280 × 800, the lamp between the cameras, 0.55 m to 0.70 m from the ball |
| Mode | Stream mode: the exposure is one frame period (8.29 ms) without a gap; the two cameras are not synchronized |
| Flashes | 8 ball flashes of 12 µs. In half of the shots, 4 club flashes before the impact light the ball at rest. In the other half, no picture shows the ball at rest (the radar gave no estimate, issue #690) |
| Club head | In half of the shots, with its shaft and the contact phase (approximately 0.45 ms) |
| Ball images | 2, 3 or 4 complete images in the camera with fewer images. The place of the unit along the target line gives the number |
| Ball | VLA 8 to 30 degrees, HLA -6 to +6 degrees, with air drag |
| The grid | Ball speed 40, 55, 65 and 75 m/s; period 2000, 1500 and 1000 µs; first flash 0, 1000 and 2000 µs after the launch: 210 shots (6 combinations are not possible). Seed 1. The development used seed 0 |
| The random shots | Ball speed 40 to 75 m/s, period 1500 or 2000 µs, first flash 0 to 2500 µs after the launch: 108 shots. Seed 2, not used for the development |

**The period of 1000 µs is for the calculation only.** It is outside the range of docs/safety.md section 2.4 (1500 µs or more).

"Wrong": an error of more than 3 % (speed), 2 degrees (VLA) or 3 degrees (HLA), whatever the status is.

## 2. The grid

| Shots | Number | Speed before | Speed now | `measured` before | `measured` now | Wrong before / now | Speed error now: RMS / max, % | VLA: RMS / max, ° | HLA: RMS / max, ° |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| All | 210 | 117 | 179 | 84 | 115 | 0 / 0 | 0.18 / 1.84 | 0.02 / 0.14 | 0.07 / 0.68 |
| 40 m/s | 54 | 32 | 42 | 20 | 27 | 0 / 0 | 0.30 / 1.84 | 0.02 / 0.11 | 0.12 / 0.68 |
| 55 m/s | 54 | 30 | 48 | 21 | 28 | 0 / 0 | 0.12 / 0.23 | 0.02 / 0.14 | 0.05 / 0.12 |
| 65 m/s | 53 | 30 | 47 | 24 | 31 | 0 / 0 | 0.13 / 0.19 | 0.01 / 0.02 | 0.05 / 0.17 |
| 75 m/s | 49 | 25 | 42 | 19 | 29 | 0 / 0 | 0.14 / 0.23 | 0.01 / 0.05 | 0.06 / 0.22 |
| period 2000 µs | 67 | 31 | 58 | 29 | 40 | 0 / 0 | 0.13 / 0.20 | 0.01 / 0.02 | 0.04 / 0.10 |
| period 1500 µs | 71 | 41 | 62 | 34 | 43 | 0 / 0 | 0.26 / 1.84 | 0.02 / 0.11 | 0.10 / 0.68 |
| period 1000 µs | 72 | 45 | 59 | 21 | 32 | 0 / 0 | 0.10 / 0.23 | 0.02 / 0.14 | 0.07 / 0.22 |
| first flash 0 µs after the launch | 72 | 30 | 49 | 20 | 31 | 0 / 0 | 0.29 / 1.84 | 0.03 / 0.14 | 0.10 / 0.68 |
| first flash 1000 µs after the launch | 71 | 44 | 67 | 32 | 43 | 0 / 0 | 0.10 / 0.21 | 0.01 / 0.05 | 0.06 / 0.22 |
| first flash 2000 µs after the launch | 67 | 43 | 63 | 32 | 41 | 0 / 0 | 0.13 / 0.19 | 0.01 / 0.02 | 0.04 / 0.14 |
| 2 images, ball at rest visible | 36 | 10 | 21 | 0 | 0 | 0 / 0 | 0.10 / 0.15 | 0.02 / 0.05 | 0.07 / 0.22 |
| 3 images, ball at rest visible | 36 | 28 | 31 | 22 | 22 | 0 / 0 | 0.11 / 0.19 | 0.01 / 0.03 | 0.04 / 0.10 |
| 4 images, ball at rest visible | 35 | 35 | 35 | 34 | 34 | 0 / 0 | 0.13 / 0.20 | 0.01 / 0.02 | 0.04 / 0.12 |
| 2 images, ball at rest not visible | 36 | 1 | 27 | 0 | 4 | 0 / 0 | 0.12 / 0.23 | 0.01 / 0.02 | 0.06 / 0.17 |
| 3 images, ball at rest not visible | 35 | 13 | 34 | 5 | 24 | 0 / 0 | 0.33 / 1.84 | 0.03 / 0.14 | 0.13 / 0.68 |
| 4 images, ball at rest not visible | 32 | 30 | 31 | 23 | 31 | 0 / 0 | 0.13 / 0.21 | 0.01 / 0.02 | 0.05 / 0.09 |
| with a club head | 104 | 57 | 81 | 43 | 53 | 0 / 0 | 0.24 / 1.84 | 0.02 / 0.14 | 0.10 / 0.68 |
| without a club head | 106 | 60 | 98 | 41 | 62 | 0 / 0 | 0.12 / 0.23 | 0.01 / 0.02 | 0.04 / 0.12 |

## 3. The random shots

| Shots | Number | Speed before | Speed now | `measured` before | `measured` now | Wrong before / now | Speed error now: RMS / max, % | VLA: RMS / max, ° | HLA: RMS / max, ° |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| All | 108 | 64 | 101 | 49 | 71 | 0 / 0 | 0.12 / 0.19 | 0.01 / 0.03 | 0.05 / 0.27 |
| 40 m/s | 25 | 15 | 22 | 8 | 12 | 0 / 0 | 0.09 / 0.13 | 0.01 / 0.03 | 0.08 / 0.27 |
| 55 m/s | 46 | 26 | 43 | 21 | 29 | 0 / 0 | 0.12 / 0.19 | 0.01 / 0.02 | 0.05 / 0.15 |
| 65 m/s | 24 | 14 | 23 | 11 | 18 | 0 / 0 | 0.13 / 0.19 | 0.01 / 0.01 | 0.04 / 0.07 |
| 75 m/s | 13 | 9 | 13 | 9 | 12 | 0 / 0 | 0.16 / 0.19 | 0.00 / 0.01 | 0.05 / 0.07 |
| period 2000 µs | 57 | 33 | 55 | 23 | 37 | 0 / 0 | 0.13 / 0.19 | 0.01 / 0.02 | 0.04 / 0.09 |
| period 1500 µs | 51 | 31 | 46 | 26 | 34 | 0 / 0 | 0.12 / 0.18 | 0.01 / 0.03 | 0.07 / 0.27 |
| first flash 0 µs after the launch | 19 | 11 | 15 | 8 | 11 | 0 / 0 | 0.10 / 0.16 | 0.01 / 0.02 | 0.04 / 0.07 |
| first flash 1000 µs after the launch | 42 | 25 | 39 | 21 | 29 | 0 / 0 | 0.12 / 0.18 | 0.01 / 0.03 | 0.07 / 0.27 |
| first flash 2000 µs after the launch | 47 | 28 | 47 | 20 | 31 | 0 / 0 | 0.13 / 0.19 | 0.01 / 0.02 | 0.05 / 0.15 |
| 2 images, ball at rest visible | 18 | 4 | 14 | 0 | 0 | 0 / 0 | 0.09 / 0.13 | 0.01 / 0.03 | 0.09 / 0.27 |
| 3 images, ball at rest visible | 18 | 16 | 17 | 14 | 14 | 0 / 0 | 0.12 / 0.19 | 0.01 / 0.02 | 0.05 / 0.09 |
| 4 images, ball at rest visible | 18 | 18 | 18 | 18 | 18 | 0 / 0 | 0.15 / 0.19 | 0.01 / 0.02 | 0.05 / 0.06 |
| 2 images, ball at rest not visible | 18 | 1 | 16 | 0 | 4 | 0 / 0 | 0.09 / 0.13 | 0.01 / 0.02 | 0.06 / 0.15 |
| 3 images, ball at rest not visible | 18 | 7 | 18 | 2 | 17 | 0 / 0 | 0.12 / 0.16 | 0.00 / 0.01 | 0.03 / 0.06 |
| 4 images, ball at rest not visible | 18 | 18 | 18 | 15 | 18 | 0 / 0 | 0.14 / 0.18 | 0.00 / 0.01 | 0.05 / 0.07 |
| with a club head | 54 | 32 | 49 | 23 | 33 | 0 / 0 | 0.12 / 0.19 | 0.01 / 0.03 | 0.06 / 0.27 |
| without a club head | 54 | 32 | 52 | 26 | 38 | 0 / 0 | 0.12 / 0.19 | 0.01 / 0.02 | 0.05 / 0.12 |

## 4. The launch time, the uncertainty and the time of the analysis

| | Grid, before | Grid, now | Random, before | Random, now |
| --- | --- | --- | --- | --- |
| Shots with a launch time | 100 | 62 | 62 | 44 |
| of these wrong by one flash or more | 30 | 0 | 27 | 0 |
| Speed error / uncertainty: RMS / largest | 0.52 / 3.3 | 0.45 / 2.6 | 0.51 / 0.9 | 0.46 / 0.8 |
| VLA, the same | 0.11 / 0.8 | 0.06 / 0.4 | 0.10 / 0.6 | 0.04 / 0.1 |
| HLA, the same | 0.13 / 0.8 | 0.09 / 0.5 | 0.12 / 0.2 | 0.10 / 0.3 |
| Time of `analyse_record`, no club head: median / largest, s | 0.9 / 1.7 | 0.9 / 1.7 | 1.2 / 1.7 | 1.2 / 2.5 |
| The same with a club head, s | 3.4 / 9.0 | 3.3 / 7.3 | 4.3 / 8.0 | 4.4 / 8.8 |

- The times are from a cloud computer with 4 processors, 4 analyses at the same time and without the compiled kernels (issue #572). The app is faster. Use them only to compare the two versions.
- An RMS of the error divided by the uncertainty of less than 1 is usual here: the uncertainty has the terms of real pictures (vision-design.md section 8.4), and the synthetic pictures do not have these errors.
- Fewer shots have a launch time now. A launch time that the pictures do not show is not given. Without it there is no club speed from the images and no smash factor.

## 5. What was wrong

1. **No picture of the ball at rest.** The fit took the first image in flight as the ball at rest. It lost one image, thus a shot with 2 images had no result and one with 3 images had only 2, and the launch time was wrong without a sign.
2. **A ball on a tee** without a picture of the ball at rest: the search permitted only paths that come from the height of the mat at the tee.
3. **Two images.** Another pair of flashes with another time between them was always possible, thus there was no result. Now a dark place in the pictures excludes it, and the speed is `estimated` (vision-design.md section 8.4, "Two flashes only").
4. **The launch time in stream mode** was one of some possible times.
5. **The contact with the club.** A first flash in the contact phase gave a speed error of up to 1.6 % with the status `measured`.
6. **The club head as a ball.** Its images gave slow paths that took the places of the true path in the search, and in one shot of the development set a result of 17.6 m/s for a ball of 75 m/s (status `estimated`).

The limits that were set for chips were not the cause: the speed range (3 m/s to 90 m/s) and the size of the ball images are sufficient for 75 m/s.

## 6. What stays

- **Shots without a speed now.** Grid: `no_path` 17, `few_images` 7, `left_view` 4, `image_mismatch` 3. Random: `few_images` 5, `image_mismatch` 1, `no_path` 1.
- **One usable image.** With the first flash at the launch and 2 images, only one image shows the ball away from its start. One image gives no speed. This is the case for 24 shots of the grid; 6 of them have a speed, because a flash exactly at the launch without the contact phase is a position with a known time.
- **Two images and a visible ball at rest.** Some shots have no result (`few_images`): the first image can be from the last club flash. Then the time between the two images is another one, and the next image is outside the picture in the two cases. The time of the microphone could tell it, but it changes no value (the setting `mic_hint`, decision of the owner).
- **A period of 1000 µs at 40 m/s:** the ball images touch each other, and the fit frequently finds no path. The flash table does not use such a period.
- **Two images, the first one in the contact phase:** nothing in the pictures shows this. The speed can be up to 3 % too low.
- **The turn of the cameras.** With a turn of 0.1 degrees of camera B about the vertical axis after the calibration, the speed changes by 0.3 % (0.2 % to 0.4 %, 36 shots). In a test with random turns (standard deviation 0.15 degrees about the vertical axis, 0.07 degrees about the others) on the 213 shots of the development set, no result was wrong by a factor, the RMS error of the speed was 0.7 % and the largest one 2.2 %. The uncertainty of the speed has this error only as the scale uncertainty of the session calibration.
