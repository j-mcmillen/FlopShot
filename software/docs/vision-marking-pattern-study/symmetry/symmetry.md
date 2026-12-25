# The near-symmetries of the dot patterns: the tables (issue #305)

Made by `uv run python -m flopshot.synth.study.marking.symmetry_cli tables` from the CSV files of this folder. Do not edit: make the file again. Definitions: the module texts of `flopshot.synth.study.marking.symmetry` and `symmetry_shots`. All images are synthetic (no dimples, no gloss).

### The margin against the best wrong orientation

| Pattern | Kind | D | Images | Marks in view, median / least | Margin, median | Margin, 1 % value | Margin, least | Wrong one wins | Margin < 0.05 | Margin < 0.10 | Search wrong: ambiguity | Search wrong: search | Error of the true one, median / 95 % (deg) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| a1 | ideal | 0.5 m | 800 | 7 / 5 | 0.452 | 0.302 | 0.274 | 0.0 % | 0.0 % | 0.0 % | 0 | 2 | 0.05 / 0.11 |
| a1 | ideal | 0.7 m | 800 | 7 / 4 | 0.452 | 0.308 | 0.275 | 0.0 % | 0.0 % | 0.0 % | 0 | 2 | 0.08 / 0.18 |
| a1 | real | 0.5 m | 800 | 7 / 5 | 0.317 | 0.160 | 0.090 | 0.0 % | 0.0 % | 0.1 % | 0 | 2 | 1.50 / 2.76 |
| a1 | real | 0.7 m | 800 | 7 / 4 | 0.326 | 0.183 | 0.100 | 0.0 % | 0.0 % | 0.1 % | 0 | 0 | 1.53 / 2.83 |

### The strongest wrong turns of `a1` (margin < 0.20, 3200 images)

| Turn | Angle (deg) | Axis, latitude / longitude (deg) | Images | Ideal / real | Wrong one wins | Largest wrong score | Margin, median | Margin, least | Margin of the two cameras, least | Dots put on a dot |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 123.1 | 81.1 / 103 | 13 | 0 / 13 | 0 | 0.713 | 0.154 | 0.090 | 0.098 | 10>5 11>7 |
| 2 | 176.7 | 35.3 / 98.1 | 9 | 0 / 9 | 0 | 0.708 | 0.180 | 0.151 | 0.155 | 10>11 11>10 14>17 17>14 |
| 3 | 131.8 | -39.1 / 168.7 | 8 | 0 / 8 | 0 | 0.681 | 0.195 | 0.176 | 0.187 | 12>14 23>13 |
| 4 | 103.8 | -20.8 / -140.8 | 8 | 0 / 8 | 0 | 0.708 | 0.150 | 0.115 | 0.127 | 3>17 10>7 11>5 |
| 5 | 117.6 | -12.1 / -20.8 | 6 | 0 / 6 | 0 | 0.708 | 0.180 | 0.147 | 0.174 | 13>3 24>2 |
| 6 | 163.7 | -51.5 / -146.7 | 4 | 0 / 4 | 0 | 0.623 | 0.194 | 0.190 | 0.224 | 16>23 19>1 21>3 |
| 7 | 148.6 | -42.4 / 163.5 | 4 | 0 / 4 | 0 | 0.567 | 0.169 | 0.150 | 0.158 | 3>18 7>5 |
| 8 | 83.8 | 28.6 / -119.7 | 3 | 0 / 3 | 0 | 0.605 | 0.200 | 0.188 | 0.194 | 8>18 13>12 15>23 17>13 24>11 |
| 9 | 124.0 | -28.6 / -108.6 | 3 | 0 / 3 | 0 | 0.652 | 0.152 | 0.126 | 0.139 | 3>18 11>7 |
| 10 | 52.2 | 67.4 / 157.9 | 3 | 0 / 3 | 0 | 0.548 | 0.190 | 0.176 | 0.184 | 1>12 7>5 10>7 18>17 22>21 |
| 11 | 151.7 | -54.5 / -14.4 | 3 | 0 / 3 | 0 | 0.618 | 0.185 | 0.179 | 0.186 | 11>2 12>3 21>14 |
| 12 | 128.1 | -44.7 / 66.4 | 2 | 0 / 2 | 0 | 0.584 | 0.196 | 0.195 | 0.207 | 8>23 10>24 |
| 13 | 170.0 | 0.2 / -25.4 | 2 | 0 / 2 | 0 | 0.558 | 0.195 | 0.192 | 0.199 | 6>18 11>24 12>23 23>12 |
| 14 | 85.7 | 21.3 / -139.9 | 2 | 0 / 2 | 0 | 0.666 | 0.178 | 0.161 | 0.178 | 13>12 24>11 |
| 15 | 110.8 | -15.2 / -28.1 | 2 | 0 / 2 | 0 | 0.658 | 0.175 | 0.168 | 0.187 | 13>3 24>2 |

### The margin against the best wrong orientation

| Pattern | Kind | D | Images | Marks in view, median / least | Margin, median | Margin, 1 % value | Margin, least | Wrong one wins | Margin < 0.05 | Margin < 0.10 | Search wrong: ambiguity | Search wrong: search | Error of the true one, median / 95 % (deg) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| a1-small | ideal | 0.5 m | 120 | 7 / 3 | 0.459 | 0.268 | 0.261 | 0.0 % | 0.0 % | 0.0 % | 0 | 3 | 0.06 / 0.12 |
| a1-small | ideal | 0.7 m | 120 | 4 / 2 | 0.453 | 0.282 | 0.279 | 0.0 % | 0.0 % | 0.0 % | 0 | 0 | 0.12 / 0.28 |
| a1-small | real | 0.5 m | 120 | 7 / 4 | 0.270 | 0.058 | 0.007 | 0.0 % | 0.8 % | 2.5 % | 0 | 5 | 1.62 / 3.13 |
| a1-small | real | 0.7 m | 120 | 4 / 1 | 0.279 | 0.077 | 0.054 | 0.0 % | 0.0 % | 2.5 % | 0 | 1 | 1.77 / 2.91 |
| a1-12 | ideal | 0.5 m | 120 | 4 / 2 | 0.223 | 0.071 | 0.069 | 0.0 % | 0.0 % | 7.5 % | 0 | 1 | 0.08 / 0.18 |
| a1-12 | ideal | 0.7 m | 120 | 4 / 2 | 0.224 | 0.058 | 0.055 | 0.0 % | 0.0 % | 5.0 % | 0 | 2 | 0.12 / 0.28 |
| a1-12 | real | 0.5 m | 120 | 4 / 2 | 0.158 | -0.028 | -0.063 | 1.7 % | 6.7 % | 22.5 % | 2 | 3 | 1.97 / 3.64 |
| a1-12 | real | 0.7 m | 120 | 4 / 2 | 0.159 | -0.008 | -0.087 | 2.5 % | 3.3 % | 20.0 % | 3 | 4 | 1.94 / 4.09 |
| a1-6large | ideal | 0.5 m | 120 | 2 / 0 | 0.046 | -0.095 | -0.104 | 28.3 % | 53.3 % | 71.7 % | 33 | 12 | 0.12 / 5.60 |
| a1-6large | ideal | 0.7 m | 120 | 2 / 0 | 0.040 | -0.250 | -0.316 | 28.3 % | 55.0 % | 75.8 % | 29 | 8 | 0.18 / 3.78 |
| a1-6large | real | 0.5 m | 120 | 2 / 0 | 0.005 | -0.096 | -0.940 | 38.3 % | 70.0 % | 88.3 % | 37 | 10 | 2.47 / 7.20 |
| a1-6large | real | 0.7 m | 120 | 2 / 0 | 0.028 | -0.130 | -0.136 | 34.2 % | 58.3 % | 80.8 % | 35 | 4 | 2.54 / 6.63 |

### The strongest wrong turns of `a1-small` (margin < 0.20, 480 images)

| Turn | Angle (deg) | Axis, latitude / longitude (deg) | Images | Ideal / real | Wrong one wins | Largest wrong score | Margin, median | Margin, least | Margin of the two cameras, least | Dots put on a dot |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 115.8 | -12.9 / -20.2 | 9 | 0 / 9 | 0 | 0.644 | 0.168 | 0.136 | 0.152 | 13>3 24>2 |
| 2 | 157.2 | -44.1 / -165.5 | 8 | 0 / 8 | 0 | 0.663 | 0.136 | 0.061 | 0.070 | 10>5 21>3 |
| 3 | 76.2 | 8.1 / -8.6 | 6 | 0 / 6 | 0 | 0.660 | 0.138 | 0.007 | 0.081 | 1>12 2>11 20>16 |
| 4 | 136.2 | 8.7 / 28.8 | 6 | 0 / 6 | 0 | 0.627 | 0.147 | 0.119 | 0.127 | 1>13 2>24 15>3 |
| 5 | 172.8 | -1.4 / -118.5 | 6 | 0 / 6 | 0 | 0.587 | 0.192 | 0.162 | 0.201 | 3>15 24>5 |
| 6 | 172.1 | -0.4 / 6.6 | 6 | 0 / 6 | 0 | 0.591 | 0.192 | 0.164 | 0.196 | 22>4 24>2 |
| 7 | 109.1 | 12.4 / -38.3 | 5 | 0 / 5 | 0 | 0.667 | 0.104 | 0.054 | 0.080 | 2>10 3>9 |
| 8 | 50.5 | 67 / 160.1 | 5 | 0 / 5 | 0 | 0.641 | 0.113 | 0.065 | 0.089 | 1>12 7>5 10>7 18>17 22>21 |
| 9 | 149.8 | 43.4 / 130.7 | 5 | 0 / 5 | 0 | 0.622 | 0.196 | 0.187 | 0.196 | 5>24 6>13 23>8 |
| 10 | 83.9 | 24.9 / -129 | 5 | 0 / 5 | 0 | 0.619 | 0.175 | 0.158 | 0.168 | 13>12 24>11 |
| 11 | 148.3 | -46 / -39.5 | 4 | 0 / 4 | 0 | 0.617 | 0.189 | 0.183 | 0.186 | 8>23 13>6 24>5 |
| 12 | 167.8 | -1 / 121.1 | 4 | 0 / 4 | 0 | 0.612 | 0.160 | 0.142 | 0.161 | 13>8 24>10 |
| 13 | 120.4 | -39.5 / -15.9 | 4 | 0 / 4 | 0 | 0.535 | 0.161 | 0.155 | 0.161 | 10>24 |
| 14 | 176.1 | -45 / -8.6 | 4 | 0 / 4 | 0 | 0.567 | 0.130 | 0.101 | 0.117 | 2>11 9>14 11>2 14>9 |
| 15 | 81.6 | 37.7 / 129.3 | 4 | 0 / 4 | 0 | 0.545 | 0.155 | 0.106 | 0.148 | 22>9 |

### The strongest wrong turns of `a1-12` (margin < 0.20, 480 images)

| Turn | Angle (deg) | Axis, latitude / longitude (deg) | Images | Ideal / real | Wrong one wins | Largest wrong score | Margin, median | Margin, least | Margin of the two cameras, least | Dots put on a dot |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 119.2 | 80.2 / 126.2 | 69 | 17 / 52 | 4 | 0.923 | 0.136 | -0.082 | -0.041 | 4>2 11>9 12>10 |
| 2 | 178.7 | -35.6 / -83.7 | 53 | 24 / 29 | 0 | 0.925 | 0.134 | 0.004 | 0.045 | 4>5 5>4 8>9 9>8 |
| 3 | 51.6 | 69.6 / 159.3 | 52 | 18 / 34 | 0 | 0.927 | 0.149 | 0.019 | 0.047 | 3>2 4>3 10>9 |
| 4 | 156.9 | -44.1 / -165.5 | 39 | 6 / 33 | 0 | 0.880 | 0.150 | 0.068 | 0.100 | 4>2 |
| 5 | 173.3 | 0.3 / -119.8 | 39 | 9 / 30 | 0 | 0.841 | 0.168 | 0.090 | 0.113 | 6>2 |
| 6 | 107.0 | 12.9 / 147.8 | 34 | 12 / 22 | 0 | 0.900 | 0.141 | 0.027 | 0.066 | 8>11 9>10 |
| 7 | 165.8 | 43.7 / 150.7 | 31 | 6 / 25 | 0 | 0.823 | 0.185 | 0.093 | 0.141 | 6>3 |
| 8 | 76.4 | 69.3 / 80.5 | 29 | 12 / 17 | 2 | 0.891 | 0.155 | -0.036 | 0.015 | 4>3 5>4 |
| 9 | 119.4 | -27.5 / -110 | 28 | 9 / 19 | 2 | 0.897 | 0.173 | -0.016 | 0.023 | 5>3 |
| 10 | 87.9 | 23.9 / -143.3 | 26 | 4 / 22 | 0 | 0.864 | 0.167 | 0.031 | 0.067 | 6>5 |
| 11 | 178.9 | 49 / -18.5 | 26 | 9 / 17 | 0 | 0.939 | 0.114 | 0.034 | 0.071 | 2>3 3>2 |
| 12 | 179.1 | -52.4 / 75.8 | 23 | 10 / 13 | 0 | 0.927 | 0.126 | 0.050 | 0.073 | 1>2 2>1 |
| 13 | 178.7 | 39.1 / 44.4 | 20 | 8 / 12 | 0 | 0.881 | 0.145 | 0.094 | 0.118 | 3>4 4>3 |
| 14 | 93.2 | -82.7 / -17.3 | 20 | 1 / 19 | 0 | 0.847 | 0.174 | 0.084 | 0.129 | 1>2 5>1 |
| 15 | 119.4 | 39.4 / 165.8 | 18 | 3 / 15 | 0 | 0.814 | 0.179 | 0.126 | 0.139 | 6>4 |

### The strongest wrong turns of `a1-6large` (margin < 0.20, 480 images)

| Turn | Angle (deg) | Axis, latitude / longitude (deg) | Images | Ideal / real | Wrong one wins | Largest wrong score | Margin, median | Margin, least | Margin of the two cameras, least | Dots put on a dot |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 61.3 | 39.1 / -9.8 | 144 | 76 / 68 | 43 | 0.994 | 0.001 | -0.116 | -0.001 | 1>5 |
| 2 | 51.9 | 70 / 158.2 | 111 | 52 / 59 | 11 | 0.985 | 0.075 | -0.027 | -0.022 | 3>2 4>3 |
| 3 | 31.3 | 38.9 / -10.2 | 103 | 47 / 56 | 57 | 0.995 | -0.000 | -0.940 | -0.470 | - |
| 4 | 132.2 | 8.4 / 169.6 | 99 | 46 / 53 | 12 | 0.994 | 0.046 | -0.072 | -0.000 | 1>6 6>5 |
| 5 | 76.1 | -68.7 / -99.7 | 84 | 41 / 43 | 2 | 0.959 | 0.089 | -0.036 | 0.006 | 3>4 4>5 |
| 6 | 124.1 | 80.7 / 92.8 | 73 | 31 / 42 | 9 | 0.986 | 0.133 | -0.087 | -0.043 | 4>2 5>3 |
| 7 | 93.0 | 83.3 / 158.6 | 68 | 33 / 35 | 3 | 0.989 | 0.102 | -0.276 | -0.026 | 1>5 2>1 |
| 8 | 79.1 | -39.1 / 170.3 | 65 | 42 / 23 | 28 | 0.994 | 0.000 | -0.081 | -0.027 | - |
| 9 | 148.9 | 43.5 / 127.2 | 65 | 25 / 40 | 16 | 0.990 | 0.002 | -0.940 | -0.470 | 2>6 |
| 10 | 100.1 | -38.9 / 170.3 | 60 | 25 / 35 | 31 | 0.994 | -0.000 | -0.102 | -0.018 | - |
| 11 | 150.3 | 45.5 / 158.1 | 56 | 25 / 31 | 14 | 0.990 | 0.001 | -0.001 | -0.001 | 2>6 |
| 12 | 16.6 | -43.2 / 155.7 | 56 | 29 / 27 | 21 | 0.994 | 0.000 | -0.013 | -0.005 | - |
| 13 | 109.8 | 36.4 / -147 | 53 | 25 / 28 | 0 | 0.928 | 0.121 | 0.032 | 0.079 | 5>2 |
| 14 | 151.8 | -34.1 / -78.4 | 52 | 19 / 33 | 20 | 0.989 | 0.000 | -0.940 | -0.470 | 6>2 |
| 15 | 122.9 | 39 / -9.9 | 49 | 24 / 25 | 20 | 0.995 | 0.000 | -0.009 | -0.001 | - |

### The other known cases of issue #305

| Session | Record | Turn of the ball in one flash time (deg) | Flash number given less the true one: images | Flashes at rest, range | Largest error, flash given (deg) | Largest error, true flash (deg) | Score of the result, all images | Score of the best other turn | Spin rate (%) / axis (deg) error | Shift with the sound delay |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| measured-7 spin-placed 0.5 m | 1 (DR, 2195 RPM) | 26.3 | -1:8 | 0-2 | 28.972 | 2.639 | 0.7852 | 0.5251 | -1.085 / 0.206 | +0:8 |
| measured full-irons 0.5 m | 1 (8i, 6500 RPM) | 68.2 | -1:8 | 0-2 | 67.606 | 1.251 | 0.8116 | 0.4851 | -0.56 / 0.565 | +0:8 |
| study-7 spin-placed 0.5 m | 1 (DR, 2195 RPM) | 26.3 | -1:7 | 0-2 | 28.908 | 2.591 | 0.7876 | 0.5176 | -1.942 / 0.206 | +0:7 |
| study spin-nominal 0.5 m | 1 (5i, 4502 RPM) | 47.3 | -1:10 | 0-2 | 47.335 | 0.216 | 0.9948 | 0.4955 | 0.032 / 0.027 | +0:10 |
| study spin-placed 0.5 m | 1 (5i, 4502 RPM) | 47.3 | -1:10 | 0-2 | 49.307 | 3.108 | 0.8655 | 0.4829 | -1.26 / -0.123 | +0:10 |

The errors of the other values of these shots, without / with the sound delay:

| Session | Record | Launch time (us) | Impact time (us) | Ball speed (m/s) | VLA (deg) | HLA (deg) | Club speed (m/s) | Result | Flags without the sound delay | Flags with it |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| measured-7 spin-placed 0.5 m | 1 | -1987.2 / 12.8 | -2182.2 / -182.2 | -0.002 / -0.002 | 0.002 / 0.002 | 0.011 / 0.011 | none / none | ok / ok | few_ball_images movement_not_known level_not_confirmed | movement_not_known level_not_confirmed |
| measured full-irons 0.5 m | 1 | -1742.4 / 7.6 | -1758.6 / -8.6 | 0.026 / 0.026 | -0.018 / -0.018 | -0.074 / -0.074 | none / none | ok / ok | few_ball_images club_overlap movement_not_known level_not_confirmed club_not_found spin_few_flashes | few_ball_images club_overlap movement_not_known level_not_confirmed club_not_found spin_few_flashes |
| study-7 spin-placed 0.5 m | 1 | -2000.4 / -0.4 | -2195.4 / -195.4 | 0.001 / 0.001 | -0.005 / -0.005 | 0.012 / 0.012 | none / none | ok / ok | few_ball_images movement_not_known level_not_confirmed | movement_not_known level_not_confirmed |
| study spin-nominal 0.5 m | 1 | -1750.3 / -0.3 | -1945.3 / -195.3 | -0.004 / -0.004 | 0.001 / 0.001 | 0.01 / 0.01 | none / none | ok / ok | few_ball_images movement_not_known level_not_confirmed | movement_not_known level_not_confirmed |
| study spin-placed 0.5 m | 1 | -1751.0 / -1.0 | -1946.0 / -196.0 | -0.004 / -0.004 | 0.002 / 0.002 | 0.014 / 0.014 | none / none | ok / ok | few_ball_images movement_not_known level_not_confirmed | movement_not_known level_not_confirmed |

### The records of the benchmark: the shots with a shifted flash number

Shots: 208. Shots with moving ball images in the spin step: 208. With a shifted flash number: 2.

| Session | Record | Turn of the ball in one flash time (deg) | Flash number given less the true one: images | Flashes at rest, range | Largest error, flash given (deg) | Largest error, true flash (deg) | Score of the result, all images | Score of the best other turn | Spin rate (%) / axis (deg) error | Shift with the sound delay |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| measured spin-placed 0.5 m | 47 (DR, 3233 RPM) | 33.9 | -1:10 | 0-2 | 34.095 | 1.833 | 0.9189 | 0.5006 | 0.132 / 0.32 | +0:10 |
| measured spin-nominal 0.5 m | 40 (DR, 2195 RPM) | 23.1 | -1:9 | 0-2 | 23.12 | 0.18 | 0.9954 | 0.5375 | 0.052 / 0.057 | +0:9 |

The errors of the other values of these shots, without / with the sound delay:

| Session | Record | Launch time (us) | Impact time (us) | Ball speed (m/s) | VLA (deg) | HLA (deg) | Club speed (m/s) | Result | Flags without the sound delay | Flags with it |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| measured spin-placed 0.5 m | 47 | -1746.3 / 3.7 | -1941.3 / -191.3 | 0.001 / 0.001 | 0.004 / 0.004 | 0.008 / 0.008 | none / none | ok / ok | few_ball_images movement_not_known level_not_confirmed | movement_not_known level_not_confirmed |
| measured spin-nominal 0.5 m | 40 | -1545.3 / 204.7 | -1740.3 / 9.7 | -0.002 / -0.002 | -0.002 / -0.002 | 0.011 / 0.011 | none / none | ok / ok | few_ball_images movement_not_known level_not_confirmed | movement_not_known level_not_confirmed |

### Rule 4 of the benchmark on these records (set `spin-placed`)

| Orientation error | D | Camera | Images | 95 % (deg) | Largest (deg) | Rule 4 |
| --- | --- | --- | --- | --- | --- | --- |
| as it is (the flash number given) | 0.5 m | A | 205 | 2.89 | 33.61 | fail |
| as it is (the flash number given) | 0.5 m | B | 203 | 3.27 | 34.09 | fail |
| as it is (the flash number given) | 0.7 m | A | 254 | 2.92 | 4.07 | pass |
| as it is (the flash number given) | 0.7 m | B | 232 | 2.90 | 3.78 | pass |
| with the prototype of the check, the true flash | 0.5 m | A | 205 | 2.67 | 4.68 | pass |
| with the prototype of the check, the true flash | 0.5 m | B | 203 | 3.12 | 3.60 | pass |
| with the prototype of the check, the true flash | 0.7 m | A | 254 | 2.92 | 4.07 | pass |
| with the prototype of the check, the true flash | 0.7 m | B | 232 | 2.90 | 3.78 | pass |
| against the true flash | 0.5 m | A | 205 | 2.67 | 4.68 | pass |
| against the true flash | 0.5 m | B | 203 | 3.12 | 3.60 | pass |
| against the true flash | 0.7 m | A | 254 | 2.92 | 4.07 | pass |
| against the true flash | 0.7 m | B | 232 | 2.90 | 3.78 | pass |
| with the sound delay, the flash number given | 0.5 m | A | 205 | 2.67 | 4.68 | pass |
| with the sound delay, the flash number given | 0.5 m | B | 203 | 3.12 | 3.60 | pass |
| with the sound delay, the flash number given | 0.7 m | A | 254 | 2.92 | 4.07 | pass |
| with the sound delay, the flash number given | 0.7 m | B | 232 | 2.90 | 3.78 | pass |

### The prototype of the check of the symmetric orientations

| Value | Number |
| --- | --- |
| Shots with an orientation | 192 |
| Images with an orientation | 1786 |
| Images with a wrong orientation (against the true flash) | 0 |
| Shots with a wrong orientation | 0 |
| Shots that the check changes | 0 |
| Shots whose anchor changes with 4 times the starts | 0 of 192 (0.0 %) |
| Score of the result less the best other turn, all images of the shot: median / least | 0.440 / 0.131 |
| Time of the check for one shot: median / largest (s) | 0.20 / 1.39 |
| Time of the anchor search with 4 times the starts: median / largest (s) | 0.23 / 0.88 |

### The sound delay of the microphone with an error

Shots: 208. The true sound delay of the records: 2915 us to 2915 us. The error: the delay that the analysis gets less the true one. Rule 4: the set `spin-placed`, the orientation against the flash number given (95 % / largest, degrees).

| Error (us) | Error of the microphone distance (m) | Shots with shifted flash numbers | Of them with orientations | Shots `ok` | Shots `partial` | Shots with another result | Shifted, `ok` and no reason | Error of the launch time of the shifted shots (us) | 0.5 m A | 0.5 m B | 0.7 m A | 0.7 m B | Rule 4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| no delay | - | 2 | 2 | 198 | 10 | 0 | 0 | -1746 to -1545 | 2.89 / 33.61 | 3.26 / 34.09 | 2.92 / 4.07 | 2.90 / 3.78 | fail |
| -1500 | -0.51 | 46 | 46 | 44 | 164 | 0 | 40 | -1746 to +2201 | 55.24 / 61.55 | 55.39 / 61.00 | 2.92 / 4.07 | 2.90 / 3.78 | fail |
| -1200 | -0.41 | 46 | 46 | 39 | 169 | 0 | 37 | -1746 to +2201 | 55.24 / 61.55 | 55.39 / 61.00 | 2.92 / 4.07 | 2.90 / 3.78 | fail |
| -1000 | -0.34 | 46 | 46 | 41 | 167 | 0 | 37 | -1746 to +2201 | 55.24 / 61.55 | 55.39 / 61.00 | 2.92 / 4.07 | 2.90 / 3.78 | fail |
| -600 | -0.21 | 1 | 1 | 3 | 205 | 0 | 0 | -1746 to -1746 | 2.89 / 33.61 | 3.26 / 34.09 | 2.92 / 4.07 | 2.90 / 3.78 | fail |
| -300 | -0.10 | 0 | 0 | 200 | 8 | 0 | 0 | - | 2.67 / 4.68 | 3.12 / 3.60 | 2.92 / 4.07 | 2.90 / 3.78 | pass |
| -150 | -0.05 | 0 | 0 | 200 | 8 | 0 | 0 | - | 2.67 / 4.68 | 3.12 / 3.60 | 2.92 / 4.07 | 2.90 / 3.78 | pass |
| 0 | 0 | 0 | 0 | 200 | 8 | 0 | 0 | - | 2.67 / 4.68 | 3.12 / 3.60 | 2.92 / 4.07 | 2.90 / 3.78 | pass |
| +150 | +0.05 | 0 | 0 | 199 | 9 | 0 | 0 | - | 2.67 / 4.68 | 3.12 / 3.60 | 2.92 / 4.07 | 2.90 / 3.78 | pass |
| +300 | +0.10 | 0 | 0 | 197 | 11 | 0 | 0 | - | 2.67 / 4.68 | 3.12 / 3.60 | 2.92 / 4.07 | 2.90 / 3.78 | pass |
| +600 | +0.21 | 1 | 1 | 190 | 18 | 0 | 0 | -1545 to -1545 | 2.67 / 4.68 | 3.12 / 3.60 | 2.92 / 4.07 | 2.90 / 3.78 | pass |
| +1000 | +0.34 | 10 | 10 | 2 | 206 | 0 | 0 | -1746 to -1101 | 39.42 / 49.00 | 34.70 / 48.39 | 2.92 / 4.07 | 2.90 / 3.78 | fail |
| +1200 | +0.41 | 10 | 10 | 3 | 205 | 0 | 1 | -1545 to -1101 | 44.71 / 67.54 | 45.08 / 68.02 | 2.92 / 4.07 | 2.90 / 3.78 | fail |
| +1500 | +0.51 | 26 | 26 | 20 | 188 | 0 | 2 | -1758 to -1101 | 92.33 / 107.20 | 92.53 / 106.70 | 2.92 / 4.07 | 2.90 / 3.78 | fail |

### The fit of the spin when a part of the images has an extra turn

Each cell: wrong spin / no spin / tries. The other tries have a right spin.

| Turned part | 3 flashes | 4 flashes | 6 flashes | 8 flashes | chi2 / dof of the wrong |
| --- | --- | --- | --- | --- | --- |
| one image | 6 / 0 / 240 | 0 / 0 / 240 | 0 / 0 / 240 | 0 / 0 / 240 | 0.9 |
| one flash (the last) | 231 / 2 / 240 | 210 / 0 / 240 | 114 / 0 / 240 | 0 / 0 / 240 | 147.2 |
| one flash (the first) | 217 / 15 / 240 | 189 / 23 / 240 | 112 / 26 / 240 | 65 / 32 / 240 | 160.9 |
| one camera | 13 / 5 / 240 | 14 / 10 / 240 | 13 / 10 / 240 | 11 / 10 / 240 | 4216.5 |
| each second flash | 155 / 26 / 240 | 151 / 26 / 240 | 102 / 27 / 240 | 96 / 27 / 240 | 432.8 |
| the last half of the flashes | 227 / 2 / 240 | 219 / 3 / 240 | 184 / 0 / 240 | 161 / 0 / 240 | 137.3 |
| all but the first flash | 207 / 20 / 240 | 189 / 29 / 240 | 107 / 28 / 240 | 71 / 31 / 240 | 158.6 |
| all but one image | 1 / 1 / 240 | 0 / 6 / 240 | 18 / 2 / 240 | 39 / 3 / 240 | 3140.8 |
| all | 0 / 0 / 240 | 0 / 0 / 240 | 0 / 0 / 240 | 0 / 0 / 240 | - |

### The real spin step on rendered images

| Shots | Anchor | Tries | Used images | Of them wrong | Shots with mixed orientations | Wrong anchor given | Its score, median / largest | Largest angle from the middle of the region (deg) / largest score inside the region | Wrong anchor used | Right spin | No spin | Wrong spin | Shots that the check changes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| low driver | natural | 200 | 1854 | 0 | 0 | - | - | - | - | 200 | 0 | 0 | 0 |
| low driver | forced1 | 200 | 1776 | 173 | 11 | 200 | 0.54 / 0.71 | - | 30 | 189 | 0 | 11 | 20 |
| low driver | forced2 | 200 | 1854 | 0 | 0 | 190 | 0.42 / 0.64 | 55 / 0.57 | 0 | 200 | 0 | 0 | 0 |
| all clubs | natural | 200 | 2204 | 0 | 0 | - | - | - | - | 200 | 0 | 0 | 0 |
| all clubs | forced1 | 200 | 2090 | 217 | 15 | 200 | 0.54 / 0.71 | - | 34 | 185 | 0 | 15 | 21 |
| all clubs | forced2 | 200 | 2196 | 2 | 1 | 195 | 0.41 / 0.63 | 55 / 0.60 | 1 | 199 | 0 | 1 | 0 |

### The search of an anchor (one search in one image of `a1`)

| Images | Number | True orientation lost | Share |
| --- | --- | --- | --- |
| all | 8000 | 30 | 0.38 % |
| ideal | 4000 | 7 | 0.17 % |
| real | 4000 | 23 | 0.57 % |
| 0.5 m | 4000 | 23 | 0.57 % |
| 0.7 m | 4000 | 7 | 0.17 % |
| coarse level with 500 pixels or fewer | 2272 | 12 | 0.53 % |
| coarse level with more than 500 pixels | 5728 | 18 | 0.31 % |

Anchors (views with the two cameras): 4000. The first image lost the true orientation: 13; the checks accept the wrong anchor: 3. With 4 times the starts the first image stays wrong: 0 of 13.

The whole shots of the wrong anchors that the checks accept:

| View | Kind | D | Shot | Score | All flashes: spin (wrong / used images; flashes) | From the flash of the view on |
| --- | --- | --- | --- | --- | --- | --- |
| 601 | real | 0.5 m | SW, 7981 RPM | 0.635 | right (0/12; 6.0) | no spin (0/0; ) |
| 672 | ideal | 0.5 m | DR, 2291 RPM | 0.628 | right (0/8; 4.0) | right (0/4; 2.0) |
| 677 | real | 0.5 m | 7i, 5778 RPM | 0.652 | right (0/12; 6.0) | right (0/8; 4.0) |
