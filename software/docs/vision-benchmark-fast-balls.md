# Benchmark of fast balls with few ball images

This document is the error report of issue #692. It compares the analysis before the issue (version 0.22.0, settings 0.15.0) with version 0.23.0 (settings 0.16.0). The tool `tools/fast_balls.py` (`software/host/README.md`, "Fast balls with few ball images") makes the shots and the numbers. The values of each shot are in [`vision-benchmark-fast-balls/`](vision-benchmark-fast-balls/): for each set one file `-before` and one file `-now`. Only the tool reads the truth, not the analysis.

**Limit: all the shots are synthetic.** The calibration of the cameras is exact, the ball has no glare, each flash gives the same light and the background is dark. A real shot has larger errors. No real shot of more than 27 m/s exists at this time.

## 1. The shots

Two units:

- **Enclosure version 2, the main case** (`software/docs/unit-geometry-study.md`, section 2): 350 mm between the cameras, camera A turned 15 degrees toward the target, camera B 10 degrees back toward the ball, 1 degree up, 120 mm above the mat. The ball is 640 mm to 700 mm in front of the unit and up to 40 mm from its middle. The turns are those of the design, with the measured lenses. The number of the ball images is a result.
- **The unit with 250 mm, the hard case:** the ball at rest is near the middle of the picture, or nearer to the edge, so that the camera with fewer images has exactly 2, 3 or 4 complete images. 550 mm to 700 mm from the ball.

| Item | Value |
| --- | --- |
| Cameras | 1280 × 800, the measured lenses, the lamp between the cameras |
| Mode | Stream mode: the exposure is one frame period (8.29 ms) without a gap; the two cameras are not synchronized |
| Flashes | 8 ball flashes of 12 µs. In half of the shots, 4 club flashes before the impact light the ball at rest. In the other half, no picture shows the ball at rest (the radar gave no estimate, issue #690) |
| Club head | In half of the shots, with its shaft and the contact phase (approximately 0.45 ms) |
| Ball | VLA 8 to 30 degrees, HLA -6 to +6 degrees, with air drag |
| The grid | Ball speed 40, 55, 65 and 75 m/s; period 2000, 1500 and 1000 µs; first flash 0, 1000 and 2000 µs after the launch; seed 1. Version 2: 144 shots; 250 mm: 210 shots |
| The random shots | Ball speed 40 to 75 m/s, period 1500 or 2000 µs, first flash 0 to 2500 µs after the launch. Version 2: 108 shots (seed 2) and 108 new shots (seed 4); 250 mm: 108 shots (seed 2) |

The development used seed 0 with the unit of 250 mm. One correction (the contact with the club in the uncertainty) came after the first results of version 2 with the seeds 1 and 2. Thus the **new shots (seed 4)** are the independent check of the final version.

**The number of complete ball images in each camera with version 2** (calculated, VLA 14 degrees, first flash 0 / 1000 / 2000 µs after the launch). With the period of the flash table (2000 µs), a driver has only 2 or 3.

| Ball speed | 2000 µs | 1500 µs |
| --- | --- | --- |
| 25 m/s | 7 to 8 / 7 / 6 to 7 | 8 / 8 / 8 |
| 40 m/s | 5 / 4 / 4 | 6 / 6 / 5 |
| 55 m/s | 4 / 3 / 3 | 5 / 4 / 3 |
| 65 m/s | 3 / 3 / 2 | 4 / 3 / 3 |
| 75 m/s | 3 / 2 / 2 | 4 / 3 / 2 |

**The period of 1000 µs is for the calculation only.** It is outside the range of docs/safety.md section 2.4 (1500 µs or more).

"Wrong": an error of more than 3 % (speed), 2 degrees (VLA) or 3 degrees (HLA), whatever the status is.

## 2. Enclosure version 2 (the main case)

The new random shots (seed 4):

| Shots | Number | Speed before | Speed now | `measured` before | `measured` now | Wrong before / now | Speed error now: RMS / max, % | VLA: RMS / max, ° | HLA: RMS / max, ° |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| All | 108 | 78 | 107 | 65 | 91 | 0 / 0 | 0.15 / 0.93 | 0.01 / 0.05 | 0.05 / 0.34 |
| 40 m/s | 22 | 21 | 22 | 17 | 22 | 0 / 0 | 0.11 / 0.14 | 0.01 / 0.01 | 0.03 / 0.07 |
| 55 m/s | 42 | 36 | 42 | 32 | 42 | 0 / 0 | 0.12 / 0.15 | 0.00 / 0.01 | 0.03 / 0.06 |
| 65 m/s | 32 | 16 | 31 | 13 | 21 | 0 / 0 | 0.21 / 0.93 | 0.01 / 0.05 | 0.07 / 0.34 |
| 75 m/s | 12 | 5 | 12 | 3 | 6 | 0 / 0 | 0.13 / 0.16 | 0.00 / 0.01 | 0.03 / 0.05 |
| period 2000 µs | 57 | 34 | 56 | 30 | 44 | 0 / 0 | 0.17 / 0.93 | 0.01 / 0.05 | 0.06 / 0.34 |
| period 1500 µs | 51 | 44 | 51 | 35 | 47 | 0 / 0 | 0.12 / 0.25 | 0.01 / 0.02 | 0.03 / 0.09 |
| first flash 0 µs after the launch | 24 | 18 | 23 | 12 | 21 | 0 / 0 | 0.23 / 0.93 | 0.01 / 0.05 | 0.08 / 0.34 |
| first flash 1000 µs after the launch | 40 | 28 | 40 | 24 | 36 | 0 / 0 | 0.11 / 0.14 | 0.01 / 0.01 | 0.03 / 0.06 |
| first flash 2000 µs after the launch | 44 | 32 | 44 | 29 | 34 | 0 / 0 | 0.13 / 0.18 | 0.01 / 0.02 | 0.03 / 0.08 |
| 2 images | 18 | 5 | 18 | 4 | 5 | 0 / 0 | 0.13 / 0.16 | 0.01 / 0.01 | 0.04 / 0.08 |
| 3 images | 52 | 38 | 51 | 34 | 48 | 0 / 0 | 0.18 / 0.93 | 0.01 / 0.05 | 0.06 / 0.34 |
| 4 images | 19 | 17 | 19 | 13 | 19 | 0 / 0 | 0.13 / 0.25 | 0.01 / 0.01 | 0.03 / 0.09 |
| 5 or more images | 19 | 18 | 19 | 14 | 19 | 0 / 0 | 0.12 / 0.14 | 0.01 / 0.01 | 0.04 / 0.07 |
| ball at rest visible | 54 | 50 | 53 | 48 | 48 | 0 / 0 | 0.13 / 0.16 | 0.01 / 0.01 | 0.03 / 0.06 |
| ball at rest not visible | 54 | 28 | 54 | 17 | 43 | 0 / 0 | 0.17 / 0.93 | 0.01 / 0.05 | 0.06 / 0.34 |
| with a club head | 54 | 41 | 54 | 36 | 47 | 0 / 0 | 0.18 / 0.93 | 0.01 / 0.05 | 0.06 / 0.34 |
| without a club head | 54 | 37 | 53 | 29 | 44 | 0 / 0 | 0.12 / 0.16 | 0.01 / 0.01 | 0.03 / 0.06 |

The first random shots (seed 2):

| Shots | Number | Speed before | Speed now | `measured` before | `measured` now | Wrong before / now | Speed error now: RMS / max, % | VLA: RMS / max, ° | HLA: RMS / max, ° |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| All | 108 | 77 | 106 | 63 | 94 | 0 / 0 | 0.14 / 0.72 | 0.01 / 0.03 | 0.05 / 0.33 |

The grid:

| Shots | Number | Speed before | Speed now | `measured` before | `measured` now | Wrong before / now | Speed error now: RMS / max, % | VLA: RMS / max, ° | HLA: RMS / max, ° |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| All | 144 | 109 | 140 | 98 | 126 | 0 / 0 | 0.20 / 1.83 | 0.02 / 0.20 | 0.10 / 1.13 |
| 40 m/s | 36 | 34 | 36 | 29 | 36 | 0 / 0 | 0.11 / 0.14 | 0.01 / 0.04 | 0.04 / 0.07 |
| 55 m/s | 36 | 31 | 36 | 30 | 35 | 0 / 0 | 0.33 / 1.83 | 0.03 / 0.20 | 0.19 / 1.13 |
| 65 m/s | 36 | 25 | 35 | 23 | 32 | 0 / 0 | 0.13 / 0.16 | 0.01 / 0.01 | 0.03 / 0.06 |
| 75 m/s | 36 | 19 | 33 | 16 | 23 | 0 / 0 | 0.13 / 0.18 | 0.01 / 0.01 | 0.03 / 0.10 |
| period 2000 µs | 48 | 27 | 46 | 24 | 34 | 0 / 0 | 0.30 / 1.83 | 0.03 / 0.20 | 0.17 / 1.13 |
| period 1500 µs | 48 | 36 | 46 | 32 | 44 | 0 / 0 | 0.12 / 0.15 | 0.01 / 0.01 | 0.04 / 0.08 |
| period 1000 µs | 48 | 46 | 48 | 42 | 48 | 0 / 0 | 0.12 / 0.18 | 0.01 / 0.01 | 0.04 / 0.10 |
| first flash 0 µs after the launch | 48 | 36 | 47 | 36 | 41 | 0 / 0 | 0.29 / 1.83 | 0.03 / 0.20 | 0.17 / 1.13 |
| first flash 1000 µs after the launch | 48 | 41 | 47 | 34 | 46 | 0 / 0 | 0.11 / 0.16 | 0.01 / 0.01 | 0.04 / 0.10 |
| first flash 2000 µs after the launch | 48 | 32 | 46 | 28 | 39 | 0 / 0 | 0.13 / 0.18 | 0.01 / 0.02 | 0.03 / 0.06 |
| 2 images | 19 | 4 | 16 | 4 | 8 | 0 / 0 | 0.13 / 0.15 | 0.01 / 0.01 | 0.03 / 0.08 |
| 3 images | 34 | 21 | 33 | 17 | 27 | 0 / 0 | 0.34 / 1.83 | 0.03 / 0.20 | 0.20 / 1.13 |
| 4 images | 33 | 27 | 33 | 23 | 33 | 0 / 0 | 0.13 / 0.18 | 0.01 / 0.02 | 0.03 / 0.10 |
| 5 or more images | 58 | 57 | 58 | 54 | 58 | 0 / 0 | 0.12 / 0.16 | 0.01 / 0.04 | 0.04 / 0.07 |
| ball at rest visible | 72 | 62 | 68 | 62 | 62 | 0 / 0 | 0.13 / 0.18 | 0.01 / 0.01 | 0.03 / 0.06 |
| ball at rest not visible | 72 | 47 | 72 | 36 | 64 | 0 / 0 | 0.25 / 1.83 | 0.02 / 0.20 | 0.14 / 1.13 |
| with a club head | 72 | 52 | 69 | 48 | 59 | 0 / 0 | 0.25 / 1.83 | 0.03 / 0.20 | 0.14 / 1.13 |
| without a club head | 72 | 57 | 71 | 50 | 67 | 0 / 0 | 0.13 / 0.16 | 0.01 / 0.02 | 0.03 / 0.06 |

## 3. The unit with 250 mm (the hard case)

The random shots:

| Shots | Number | Speed before | Speed now | `measured` before | `measured` now | Wrong before / now | Speed error now: RMS / max, % | VLA: RMS / max, ° | HLA: RMS / max, ° |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| All | 108 | 64 | 101 | 49 | 68 | 0 / 0 | 0.12 / 0.19 | 0.01 / 0.03 | 0.05 / 0.27 |
| 40 m/s | 25 | 15 | 22 | 8 | 12 | 0 / 0 | 0.09 / 0.13 | 0.01 / 0.03 | 0.08 / 0.27 |
| 55 m/s | 46 | 26 | 43 | 21 | 29 | 0 / 0 | 0.12 / 0.19 | 0.01 / 0.02 | 0.05 / 0.15 |
| 65 m/s | 24 | 14 | 23 | 11 | 17 | 0 / 0 | 0.13 / 0.19 | 0.01 / 0.01 | 0.04 / 0.07 |
| 75 m/s | 13 | 9 | 13 | 9 | 10 | 0 / 0 | 0.16 / 0.19 | 0.00 / 0.01 | 0.05 / 0.07 |
| period 2000 µs | 57 | 33 | 55 | 23 | 35 | 0 / 0 | 0.13 / 0.19 | 0.01 / 0.02 | 0.04 / 0.09 |
| period 1500 µs | 51 | 31 | 46 | 26 | 33 | 0 / 0 | 0.12 / 0.18 | 0.01 / 0.03 | 0.07 / 0.27 |
| first flash 0 µs after the launch | 19 | 11 | 15 | 8 | 10 | 0 / 0 | 0.10 / 0.16 | 0.01 / 0.02 | 0.04 / 0.07 |
| first flash 1000 µs after the launch | 42 | 25 | 39 | 21 | 28 | 0 / 0 | 0.12 / 0.18 | 0.01 / 0.03 | 0.07 / 0.27 |
| first flash 2000 µs after the launch | 47 | 28 | 47 | 20 | 30 | 0 / 0 | 0.13 / 0.19 | 0.01 / 0.02 | 0.05 / 0.15 |
| 2 images, ball at rest visible | 18 | 4 | 14 | 0 | 0 | 0 / 0 | 0.09 / 0.13 | 0.01 / 0.03 | 0.09 / 0.27 |
| 3 images, ball at rest visible | 18 | 16 | 17 | 14 | 14 | 0 / 0 | 0.12 / 0.19 | 0.01 / 0.02 | 0.05 / 0.09 |
| 4 images, ball at rest visible | 18 | 18 | 18 | 18 | 18 | 0 / 0 | 0.15 / 0.19 | 0.01 / 0.02 | 0.05 / 0.06 |
| 2 images, ball at rest not visible | 18 | 1 | 16 | 0 | 1 | 0 / 0 | 0.09 / 0.13 | 0.01 / 0.02 | 0.06 / 0.15 |
| 3 images, ball at rest not visible | 18 | 7 | 18 | 2 | 17 | 0 / 0 | 0.12 / 0.16 | 0.00 / 0.01 | 0.03 / 0.06 |
| 4 images, ball at rest not visible | 18 | 18 | 18 | 15 | 18 | 0 / 0 | 0.14 / 0.18 | 0.00 / 0.01 | 0.05 / 0.07 |
| with a club head | 54 | 32 | 49 | 23 | 33 | 0 / 0 | 0.12 / 0.19 | 0.01 / 0.03 | 0.06 / 0.27 |
| without a club head | 54 | 32 | 52 | 26 | 35 | 0 / 0 | 0.12 / 0.19 | 0.01 / 0.02 | 0.05 / 0.12 |

The grid:

| Shots | Number | Speed before | Speed now | `measured` before | `measured` now | Wrong before / now | Speed error now: RMS / max, % | VLA: RMS / max, ° | HLA: RMS / max, ° |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| All | 210 | 117 | 179 | 84 | 112 | 0 / 0 | 0.18 / 1.84 | 0.02 / 0.14 | 0.07 / 0.68 |
| 40 m/s | 54 | 32 | 42 | 20 | 27 | 0 / 0 | 0.30 / 1.84 | 0.02 / 0.11 | 0.12 / 0.68 |
| 55 m/s | 54 | 30 | 48 | 21 | 28 | 0 / 0 | 0.12 / 0.23 | 0.02 / 0.14 | 0.05 / 0.12 |
| 65 m/s | 53 | 30 | 47 | 24 | 31 | 0 / 0 | 0.13 / 0.19 | 0.01 / 0.02 | 0.05 / 0.17 |
| 75 m/s | 49 | 25 | 42 | 19 | 26 | 0 / 0 | 0.14 / 0.23 | 0.01 / 0.05 | 0.06 / 0.22 |
| period 2000 µs | 67 | 31 | 58 | 29 | 38 | 0 / 0 | 0.13 / 0.20 | 0.01 / 0.02 | 0.04 / 0.10 |
| period 1500 µs | 71 | 41 | 62 | 34 | 42 | 0 / 0 | 0.26 / 1.84 | 0.02 / 0.11 | 0.10 / 0.68 |
| period 1000 µs | 72 | 45 | 59 | 21 | 32 | 0 / 0 | 0.10 / 0.23 | 0.02 / 0.14 | 0.07 / 0.22 |
| first flash 0 µs after the launch | 72 | 30 | 49 | 20 | 30 | 0 / 0 | 0.29 / 1.84 | 0.03 / 0.14 | 0.10 / 0.68 |
| first flash 1000 µs after the launch | 71 | 44 | 67 | 32 | 43 | 0 / 0 | 0.10 / 0.21 | 0.01 / 0.05 | 0.06 / 0.22 |
| first flash 2000 µs after the launch | 67 | 43 | 63 | 32 | 39 | 0 / 0 | 0.13 / 0.19 | 0.01 / 0.02 | 0.04 / 0.14 |
| 2 images, ball at rest visible | 36 | 10 | 21 | 0 | 0 | 0 / 0 | 0.10 / 0.15 | 0.02 / 0.05 | 0.07 / 0.22 |
| 3 images, ball at rest visible | 36 | 28 | 31 | 22 | 22 | 0 / 0 | 0.11 / 0.19 | 0.01 / 0.03 | 0.04 / 0.10 |
| 4 images, ball at rest visible | 35 | 35 | 35 | 34 | 34 | 0 / 0 | 0.13 / 0.20 | 0.01 / 0.02 | 0.04 / 0.12 |
| 2 images, ball at rest not visible | 36 | 1 | 27 | 0 | 1 | 0 / 0 | 0.12 / 0.23 | 0.01 / 0.02 | 0.06 / 0.17 |
| 3 images, ball at rest not visible | 35 | 13 | 34 | 5 | 24 | 0 / 0 | 0.33 / 1.84 | 0.03 / 0.14 | 0.13 / 0.68 |
| 4 images, ball at rest not visible | 32 | 30 | 31 | 23 | 31 | 0 / 0 | 0.13 / 0.21 | 0.01 / 0.02 | 0.05 / 0.09 |
| with a club head | 104 | 57 | 81 | 43 | 52 | 0 / 0 | 0.24 / 1.84 | 0.02 / 0.14 | 0.10 / 0.68 |
| without a club head | 106 | 60 | 98 | 41 | 60 | 0 / 0 | 0.12 / 0.23 | 0.01 / 0.02 | 0.04 / 0.12 |

## 4. The launch time, the uncertainty and the time of the analysis

"Error / uncertainty": the RMS and the largest value, for the speed, the VLA and the HLA. Times of `analyse_record`: median / largest in s, before ; now.

| Shots | Wrong launch times before | Wrong launch times now | Error / uncertainty now | Time without a club head | Time with a club head |
| --- | --- | --- | --- | --- | --- |
| v2, grid | 30 of 98 | 0 of 57 | 0.50 / 1.2 ; 0.09 / 0.9 ; 0.12 / 1.0 | 1.0 / 1.7 ; 1.1 / 1.8 | 2.9 / 6.9 ; 3.1 / 7.2 |
| v2, random | 31 of 75 | 0 of 45 | 0.45 / 1.1 ; 0.04 / 0.2 ; 0.09 / 0.5 | 0.9 / 1.9 ; 1.0 / 1.6 | 3.2 / 7.7 ; 3.3 / 8.4 |
| v2, random, new | 22 of 73 | 0 of 45 | 0.47 / 1.1 ; 0.05 / 0.3 ; 0.09 / 0.5 | 0.9 / 1.4 ; 0.9 / 1.5 | 2.8 / 7.6 ; 3.1 / 8.3 |
| 250 mm, grid | 30 of 100 | 0 of 62 | 0.41 / 1.0 ; 0.06 / 0.4 ; 0.09 / 0.4 | 0.9 / 1.7 ; 1.0 / 2.2 | 3.4 / 9.0 ; 3.4 / 7.4 |
| 250 mm, random | 27 of 62 | 0 of 44 | 0.46 / 0.8 ; 0.04 / 0.1 ; 0.10 / 0.3 | 1.2 / 1.7 ; 0.9 / 1.4 | 4.3 / 8.0 ; 3.6 / 7.5 |

- The times are from a cloud computer with 4 processors, 4 analyses at the same time and without the compiled kernels (issue #572). The app is faster. Use them only to compare the two versions.
- An RMS of the error divided by the uncertainty of less than 1 is usual here: the uncertainty has the terms of real pictures (vision-design.md section 8.4), and the synthetic pictures do not have these errors.
- Fewer shots have a launch time now. A launch time that the pictures do not show is not given. Without it there is no club speed from the images and no smash factor.

## 5. What was wrong

1. **No picture of the ball at rest.** The fit took the first image in flight as the ball at rest. It lost one image, thus a shot with 2 images had no result and one with 3 images had only 2, and the launch time was wrong without a sign.
2. **A ball on a tee** without a picture of the ball at rest: the search permitted only paths that come from the height of the mat at the tee.
3. **Two images.** Another pair of flashes with another time between them was always possible, thus there was no result. Now a dark place in the pictures excludes it, and the speed is `estimated` (vision-design.md section 8.4, "Two flashes only").
4. **The launch time in stream mode** was one of some possible times.
5. **The contact with the club.** A first flash in the contact phase gave a speed error of up to 1.6 % with the status `measured`. Now the path does not use that flash if its images do not agree; else the change of the velocity without it is a part of the uncertainty. The error can still be 1 % to 2 %, with the status `estimated`.
6. **The club head as a ball.** Its images gave slow paths that took the places of the true path in the search, and in one shot of the development set a result of 17.6 m/s for a ball of 75 m/s (status `estimated`).

The limits that were set for chips were not the cause: the speed range (3 m/s to 90 m/s) and the size of the ball images are sufficient for 75 m/s.

## 6. What stays

- **Shots without a speed now:**

  | Shots | Without a speed | Reasons |
  | --- | --- | --- |
  | v2, grid | 4 of 144 | `few_images` 3, `image_mismatch` 1 |
  | v2, random | 2 of 108 | `few_images` 2 |
  | v2, random, new | 1 of 108 | `few_images` 1 |
  | 250 mm, grid | 31 of 210 | `no_path` 17, `few_images` 7, `left_view` 4, `image_mismatch` 3 |
  | 250 mm, random | 7 of 108 | `few_images` 5, `image_mismatch` 1, `no_path` 1 |
- **One usable image.** With the first flash at the launch and 2 images, only one image shows the ball away from its start. One image gives no speed. This is the case for 24 shots of the grid with 250 mm; 6 of them have a speed, because a flash exactly at the launch without the contact phase is a position with a known time.
- **Two images and a visible ball at rest.** Some shots have no result (`few_images`): the first image can be from the last club flash. Then the time between the two images is another one, and the next image is outside the picture in the two cases. The time of the microphone could tell it, but it changes no value (the setting `mic_hint`, decision of the owner).
- **A period of 1000 µs at 40 m/s:** the ball images touch each other, and the fit frequently finds no path. The flash table does not use such a period.
- **Two images, the first one in the contact phase:** nothing in the pictures shows this. The speed can be up to 3 % too low. Without a picture of the ball at rest, the speed and the HLA are thus `estimated` at best.
- **The turn of the cameras.** With a turn of 0.1 degrees of camera B about the vertical axis after the calibration, the speed changes by 0.3 % (0.2 % to 0.4 %, 36 shots with the unit of 250 mm). In a test with random turns (standard deviation 0.15 degrees about the vertical axis, 0.07 degrees about the others) on the 213 shots of the development set, no result was wrong by a factor, the RMS error of the speed was 0.7 % and the largest one 2.2 %. The uncertainty of the speed has this error only as the scale uncertainty of the session calibration.
