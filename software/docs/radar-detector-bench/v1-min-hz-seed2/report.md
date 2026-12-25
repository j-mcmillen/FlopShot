# Report of the radar club detector v1

**The data of the set is a model. It is not a measurement of a real swing. A result of this report does not prove that a detector operates on the board.**

## The set

- Name: `set2`
- SHA-256 of `set.json`: `2f12ca5dce25b903b6c0db4dc8cae1807661589cff14a47c15ab7bdfb5c0f386`. It does not include the sample files.
- Cases: 201 (100 swings, 101 that are not a swing)
- SHA-256 of the C sources of the detectors: `8642ce138709a39883d6a24c6a7f59415495a63eb3d680daec1d216bc319bc34`
- Generator:

```json
{
 "name": "flopshot.radarbench.generate",
 "version": "1.0.0",
 "note": "The data is a model. It is not a measurement of a real swing.",
 "seed": 2,
 "counts": {
  "swing": 60,
  "practice_swing": 20,
  "address_then_swing": 20,
  "noise": 20,
  "waggle": 20,
  "walk": 20,
  "ball_place": 20,
  "other": 21
 },
 "ranges": {
  "radar_side_m": [
   0.25,
   1.5,
   "side distance from the ball to the radar"
  ],
  "ball_place.radar_side_m": [
   0.25,
   0.8,
   "the same; the hand is near the radar"
  ],
  "radar_ahead_m": [
   0.18,
   0.23,
   "the radar is this far ahead of the ball"
  ],
  "beam_yaw_deg": [
   -10.0,
   10.0,
   "direction error of the beam, positive to the target"
  ],
  "beam_pitch_deg": [
   -5.0,
   10.0,
   "direction error of the beam, positive up"
  ],
  "noise_sigma": [
   500.0,
   1500.0,
   "noise of each channel (counts)"
  ],
  "dc_q": [
   -20000.0,
   20000.0,
   "DC value of Q (counts)"
  ],
  "dc_i": [
   -20000.0,
   20000.0,
   "DC value of I (counts)"
  ],
  "noise.dc_q": [
   -200000.0,
   200000.0,
   "DC value of Q (counts)"
  ],
  "noise.dc_i": [
   -200000.0,
   200000.0,
   "DC value of I (counts)"
  ],
  "hum_counts": [
   0.0,
   300.0,
   "amplitude of the mains hum (counts)"
  ],
  "noise.hum_counts": [
   0.0,
   5000.0,
   "amplitude of the mains hum (counts)"
  ],
  "iq_gain_db": [
   -1.5,
   1.5,
   "gain of I against Q"
  ],
  "iq_phase_deg": [
   -10.0,
   10.0,
   "phase error between I and Q"
  ],
  "fade_db": [
   0.0,
   3.0,
   "standard deviation of the fading of a reflector"
  ],
  "noise_only_s": [
   2.0,
   2.5,
   "time before the first movement"
  ],
  "noise.duration_s": [
   4.0,
   8.0,
   "length of the case"
  ],
  "head_counts": [
   20000.0,
   120000.0,
   "club head at 0.5 m on the axis (counts)"
  ],
  "shaft_ratio": [
   0.1,
   0.4,
   "each point of the shaft against the club head"
  ],
  "hands_ratio": [
   0.3,
   1.0,
   "hands and elbow against the club head"
  ],
  "body_counts": [
   150000.0,
   600000.0,
   "chest at 0.5 m on the axis (counts)"
  ],
  "ball_z_m": [
   0.021335,
   0.05,
   "height of the ball centre (mat to tee)"
  ],
  "arm_m": [
   0.6,
   0.7,
   "from the hub to the hands"
  ],
  "club_m": [
   0.85,
   1.16,
   "hands to club head; 0.88 (5 m/s) to 1.13 (55 m/s) +/- 0.03"
  ],
  "plane_deg": [
   42.0,
   65.0,
   "swing plane; 62 (5 m/s) to 45 (55 m/s) +/- 3"
  ],
  "attack_deg": [
   -5.0,
   5.0,
   "attack angle"
  ],
  "path_deg": [
   -4.0,
   4.0,
   "club path"
  ],
  "body_sway_m": [
   0.02,
   0.1,
   "movement of the chest in a swing"
  ],
  "club_speed_mps": [
   5.0,
   55.0,
   "club head speed at the impact"
  ],
  "hands_fraction": [
   0.15,
   0.45,
   "hands against club head at the impact; 0.4 to 0.2"
  ],
  "backswing_s": [
   0.8,
   1.2,
   "duration of the backswing"
  ],
  "top_s": [
   0.0,
   0.08,
   "stop at the top"
  ],
  "downswing_s": [
   0.21,
   0.4,
   "duration of the downswing; 0.36 to 0.25 +/- 0.03"
  ],
  "arm_power": [
   1.5,
   1.9,
   "exponent of the downswing of the arms"
  ],
  "club_power": [
   2.0,
   2.6,
   "exponent of the downswing of the club"
  ],
  "follow": [
   0.7,
   1.0,
   "follow-through against the backswing"
  ],
  "after_s": [
   0.4,
   0.6,
   "length of the case after the impact"
  ],
  "smash": [
   0.9,
   1.5,
   "ball speed / club speed; 1.0 to 1.4 +/- 0.08"
  ],
  "head_kg": [
   0.19,
   0.3,
   "mass of the club head; 0.29 to 0.20 +/- 0.01"
  ],
  "vla_deg": [
   5.0,
   45.0,
   "launch angle; 35 to 12 +/- 7"
  ],
  "hla_deg": [
   -6.0,
   6.0,
   "launch direction"
  ],
  "launch_delay_us": [
   400.0,
   500.0,
   "from the impact to the start of the ball"
  ],
  "ball_ratio": [
   0.8,
   1.6,
   "ball against the club head (amplitude)"
  ],
  "net_m": [
   2.0,
   5.0,
   "distance to the net, where the ball signal ends"
  ],
  "waggle_mps": [
   0.5,
   3.0,
   "largest club head speed of the waggles"
  ],
  "waggle_s": [
   2.0,
   5.0,
   "duration of the waggles"
  ],
  "waggle_hz": [
   0.8,
   2.0,
   "frequency of the waggles"
  ],
  "wait_s": [
   0.3,
   1.0,
   "at rest between the waggles and the swing"
  ],
  "walk_mps": [
   1.0,
   2.0,
   "speed of the body"
  ],
  "walk_near_m": [
   0.9,
   3.0,
   "smallest distance from the line of the walk to the radar"
  ],
  "walk_heading_deg": [
   -8.0,
   8.0,
   "direction of a pass against the target line"
  ],
  "walk_from_deg": [
   -60.0,
   60.0,
   "direction from which an approach comes; 0 is the axis"
  ],
  "walk_m": [
   3.0,
   6.0,
   "length of the walk"
  ],
  "stride_m": [
   1.2,
   1.6,
   "length of two steps"
  ],
  "hand_counts": [
   40000.0,
   150000.0,
   "hand at 0.5 m on the axis (counts)"
  ],
  "hand_mps": [
   0.6,
   2.0,
   "largest speed of the hand"
  ],
  "hand_x_m": [
   -0.4,
   0.4,
   "start of the hand along the target line"
  ],
  "hand_y_m": [
   0.6,
   1.0,
   "start of the hand, from the ball to the player"
  ],
  "hand_z_m": [
   0.8,
   1.1,
   "start of the hand, height"
  ],
  "hand_stay_s": [
   0.3,
   1.2,
   "time of the hand at the ball"
  ],
  "club_move_mps": [
   0.8,
   3.0,
   "largest speed of the club head or of the hands"
  ],
  "body_move_mps": [
   0.4,
   1.0,
   "largest speed of the body to the address"
  ],
  "body_move_m": [
   0.6,
   1.5,
   "distance of the body to the address"
  ]
 },
 "max_speed_mps": {
  "noise": 0.0,
  "waggle": 3.1,
  "walk": 5.5,
  "ball_place": 2.1,
  "other": 3.1
 }
}
```

## The method

Each detector runs on each case with 8 block phases (frames: 0, 30, 60, 90, 120, 150, 180, 210). The block phase is the start of the first block in the data. On the board it is random. One case at one block phase is one run.

The time of a detection is the end of the block that completes it. Only the first detection of a swing counts: in the firmware one detection disarms the detector. The lead is the time from the first detection to the impact. Each run of a swing has one class:

| Class | Meaning |
| --- | --- |
| `in_time` | The first detection is 4 ms to 12 ms before the impact. |
| `late` | The first detection is before the impact, but less than 4 ms: too late for the flash sequence. |
| `early` | The first detection is in the downswing, more than 12 ms before the impact. |
| `false` | The first detection is before the start of the downswing: a movement before the swing started the shot. |
| `after_impact` | The first detection is at the impact or after it. |
| `missed` | The run has no detection. |

**The limits 4 ms and 12 ms are parameters of the report. The first values are 4 ms and 12 ms. They are a decision of the owner.** The minimum is the time that the default flash pattern needs before the impact (approximately 3.5 ms, plus `flash_delay_us`). The maximum is approximately the length of the default flash sequence (7 x 1750 us).

A case that is not a swing must have no detection. The target of `docs/critical-path.md` is: no detection in 20 of 20 movements that are not a swing. The kind `noise` is not a movement. A case counts if it has a detection at one block phase or more.

The rule for the best point: fewest cases that are not a swing and that have a detection; then the most runs of the class in_time; then the fewest runs of the class false; then the fewest runs of the classes missed and after_impact; then the fewest detections in the cases that are not a swing; then the first point of the grid (the defaults come first). **The best point comes from the same set as its numbers. Thus these numbers are optimistic. Use a second set (another seed) to examine a point.**

## Summary

| Detector | Point | Parameters | in_time | late | early | false | after_impact | missed | Other cases with a detection | Detections in them |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| v1 | defaults | threshold 6, blocks 3, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 11.6 % (93) | 4.4 % (35) | 66.8 % (534) | 0.0 % (0) | 1.8 % (14) | 15.5 % (124) | 0 of 101 | 0 |
| v1 | best point | threshold 6, blocks 3, min_hz 1250, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 12.0 % (96) | 4.5 % (36) | 67.6 % (541) | 0.0 % (0) | 1.9 % (15) | 14.0 % (112) | 0 of 101 | 0 |

## Detector v1

### v1: defaults

Parameters: threshold 6, blocks 3, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0.

3 of 100 swings are `in_time` at each block phase. The number of all detections in the swings is 1941. The lead (ms) of the runs of the classes `in_time`, `late`, `early` and `after_impact` (a negative lead is after the impact):

| Swings | in_time | late | early | false | after_impact | missed | Runs with a lead | Minimum | 5 % | Median | 95 % | Maximum |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| all swings | 11.6 % (93) | 4.4 % (35) | 66.8 % (534) | 0.0 % (0) | 1.8 % (14) | 15.5 % (124) | 676 | -5.20 | 2.86 | 28.91 | 90.22 | 119.94 |
| kind `swing` | 10.0 % (48) | 2.7 % (13) | 69.8 % (335) | 0.0 % (0) | 1.9 % (9) | 15.6 % (75) | 405 | -2.96 | 3.89 | 30.60 | 99.80 | 119.94 |
| kind `practice_swing` | 18.8 % (30) | 3.1 % (5) | 60.0 % (96) | 0.0 % (0) | 0.6 % (1) | 17.5 % (28) | 132 | -1.87 | 4.81 | 19.36 | 70.13 | 73.20 |
| kind `address_then_swing` | 9.4 % (15) | 10.6 % (17) | 64.4 % (103) | 0.0 % (0) | 2.5 % (4) | 13.1 % (21) | 139 | -5.20 | 1.61 | 28.95 | 83.97 | 92.66 |
| `club_speed_mps`: less than 10 | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 100.0 % (80) | 0 | - | - | - | - | - |
| `club_speed_mps`: 10 to 15 | 0.0 % (0) | 0.0 % (0) | 80.0 % (64) | 0.0 % (0) | 0.0 % (0) | 20.0 % (16) | 64 | 19.85 | 23.07 | 57.99 | 86.31 | 92.66 |
| `club_speed_mps`: 15 to 20 | 0.0 % (0) | 0.0 % (0) | 100.0 % (80) | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 80 | 40.67 | 42.67 | 60.04 | 104.31 | 108.56 |
| `club_speed_mps`: 20 to 30 | 14.4 % (23) | 2.5 % (4) | 71.2 % (114) | 0.0 % (0) | 0.0 % (0) | 11.9 % (19) | 141 | 2.11 | 7.46 | 36.30 | 103.97 | 119.94 |
| `club_speed_mps`: 30 to 40 | 18.8 % (30) | 2.5 % (4) | 78.8 % (126) | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 160 | 2.91 | 5.40 | 23.95 | 65.75 | 69.08 |
| `club_speed_mps`: 40 or more | 16.7 % (40) | 11.2 % (27) | 62.5 % (150) | 0.0 % (0) | 5.8 % (14) | 3.8 % (9) | 231 | -5.20 | -0.52 | 15.82 | 45.56 | 71.46 |

| Cases that are not a swing | Cases | With a detection | All detections |
| --- | --- | --- | --- |
| `noise` | 20 | 0 | 0 |
| `waggle` | 20 | 0 | 0 |
| `walk` | 20 | 0 | 0 |
| `ball_place` | 20 | 0 | 0 |
| `other` | 21 | 0 | 0 |

### v1: best point

Parameters: threshold 6, blocks 3, min_hz 1250, max_hz 10000, dir_ratio 2, direction 1, track_hz 0.

3 of 100 swings are `in_time` at each block phase. The number of all detections in the swings is 2178. The lead (ms) of the runs of the classes `in_time`, `late`, `early` and `after_impact` (a negative lead is after the impact):

| Swings | in_time | late | early | false | after_impact | missed | Runs with a lead | Minimum | 5 % | Median | 95 % | Maximum |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| all swings | 12.0 % (96) | 4.5 % (36) | 67.6 % (541) | 0.0 % (0) | 1.9 % (15) | 14.0 % (112) | 688 | -5.20 | 2.64 | 29.09 | 99.09 | 125.56 |
| kind `swing` | 10.6 % (51) | 2.7 % (13) | 71.2 % (342) | 0.0 % (0) | 1.9 % (9) | 13.5 % (65) | 415 | -2.96 | 3.91 | 30.93 | 102.17 | 125.56 |
| kind `practice_swing` | 18.8 % (30) | 3.8 % (6) | 60.0 % (96) | 0.0 % (0) | 1.2 % (2) | 16.2 % (26) | 134 | -3.75 | 3.62 | 18.86 | 92.60 | 98.20 |
| kind `address_then_swing` | 9.4 % (15) | 10.6 % (17) | 64.4 % (103) | 0.0 % (0) | 2.5 % (4) | 13.1 % (21) | 139 | -5.20 | 1.61 | 29.57 | 83.97 | 92.66 |
| `club_speed_mps`: less than 10 | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 100.0 % (80) | 0 | - | - | - | - | - |
| `club_speed_mps`: 10 to 15 | 0.0 % (0) | 0.0 % (0) | 90.0 % (72) | 0.0 % (0) | 0.0 % (0) | 10.0 % (8) | 72 | 23.60 | 26.51 | 82.27 | 100.25 | 101.73 |
| `club_speed_mps`: 15 to 20 | 0.0 % (0) | 0.0 % (0) | 100.0 % (80) | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 80 | 40.67 | 42.67 | 60.08 | 104.94 | 108.56 |
| `club_speed_mps`: 20 to 30 | 16.2 % (26) | 3.8 % (6) | 70.6 % (113) | 0.0 % (0) | 0.0 % (0) | 9.4 % (15) | 145 | 1.90 | 6.27 | 35.50 | 105.74 | 125.56 |
| `club_speed_mps`: 30 to 40 | 18.8 % (30) | 2.5 % (4) | 78.8 % (126) | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 160 | 2.91 | 5.40 | 23.02 | 66.60 | 70.33 |
| `club_speed_mps`: 40 or more | 16.7 % (40) | 10.8 % (26) | 62.5 % (150) | 0.0 % (0) | 6.2 % (15) | 3.8 % (9) | 231 | -5.20 | -0.78 | 15.82 | 57.15 | 73.96 |

| Cases that are not a swing | Cases | With a detection | All detections |
| --- | --- | --- | --- |
| `noise` | 20 | 0 | 0 |
| `waggle` | 20 | 0 | 0 |
| `walk` | 20 | 0 | 0 |
| `ball_place` | 20 | 0 | 0 |
| `other` | 21 | 0 | 0 |

### v1: the grid

| Parameters | in_time | late | early | false | after_impact | missed | Median lead (ms) | Other cases with a detection |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| threshold 6, blocks 3, min_hz 1250, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 12.0 % (96) | 4.5 % (36) | 67.6 % (541) | 0.0 % (0) | 1.9 % (15) | 14.0 % (112) | 29.09 | 0 of 101 |
| threshold 6, blocks 3, min_hz 1000, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 11.9 % (95) | 5.1 % (41) | 69.6 % (557) | 0.0 % (0) | 2.0 % (16) | 11.4 % (91) | 30.22 | 0 of 101 |
| threshold 6, blocks 3, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 (defaults) | 11.6 % (93) | 4.4 % (35) | 66.8 % (534) | 0.0 % (0) | 1.8 % (14) | 15.5 % (124) | 28.91 | 0 of 101 |
| threshold 6, blocks 3, min_hz 1250, max_hz 10000, dir_ratio 2, direction 1, track_hz 800 | 10.9 % (87) | 1.2 % (10) | 67.6 % (541) | 0.0 % (0) | 0.0 % (0) | 20.2 % (162) | 32.19 | 0 of 101 |
| threshold 6, blocks 3, min_hz 1000, max_hz 10000, dir_ratio 2, direction 1, track_hz 800 | 10.8 % (86) | 1.6 % (13) | 69.6 % (557) | 0.0 % (0) | 0.0 % (0) | 18.0 % (144) | 32.81 | 0 of 101 |
| threshold 6, blocks 3, min_hz 1750, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 10.8 % (86) | 4.1 % (33) | 59.4 % (475) | 0.0 % (0) | 1.6 % (13) | 24.1 % (193) | 26.09 | 0 of 101 |
| threshold 6, blocks 3, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 800 | 10.5 % (84) | 1.0 % (8) | 66.8 % (534) | 0.0 % (0) | 0.0 % (0) | 21.8 % (174) | 32.03 | 0 of 101 |
| threshold 6, blocks 3, min_hz 2000, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 10.5 % (84) | 4.0 % (32) | 56.8 % (454) | 0.0 % (0) | 1.4 % (11) | 27.4 % (219) | 24.56 | 0 of 101 |
| threshold 6, blocks 3, min_hz 1750, max_hz 10000, dir_ratio 2, direction 1, track_hz 800 | 9.5 % (76) | 0.9 % (7) | 59.4 % (475) | 0.0 % (0) | 0.0 % (0) | 30.2 % (242) | 29.09 | 0 of 101 |
| threshold 6, blocks 3, min_hz 2000, max_hz 10000, dir_ratio 2, direction 1, track_hz 800 | 9.2 % (74) | 0.9 % (7) | 56.8 % (454) | 0.0 % (0) | 0.0 % (0) | 33.1 % (265) | 27.68 | 0 of 101 |
| threshold 6, blocks 3, min_hz 750, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 12.5 % (100) | 5.1 % (41) | 76.0 % (608) | 0.0 % (0) | 2.9 % (23) | 3.5 % (28) | 34.51 | 2 of 101 |
| threshold 6, blocks 3, min_hz 750, max_hz 10000, dir_ratio 2, direction 1, track_hz 800 | 11.4 % (91) | 2.0 % (16) | 76.0 % (608) | 0.0 % (0) | 0.5 % (4) | 10.1 % (81) | 35.05 | 2 of 101 |
| threshold 6, blocks 3, min_hz 500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 12.5 % (100) | 5.1 % (41) | 73.2 % (586) | 4.0 % (32) | 3.4 % (27) | 1.8 % (14) | 33.14 | 11 of 101 |
| threshold 6, blocks 3, min_hz 500, max_hz 10000, dir_ratio 2, direction 1, track_hz 800 | 11.4 % (91) | 2.1 % (17) | 73.2 % (586) | 4.0 % (32) | 0.8 % (6) | 8.5 % (68) | 33.92 | 11 of 101 |
