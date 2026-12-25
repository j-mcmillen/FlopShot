# Comparison of the radar club detectors v0, v1

**The data of the set is a model. It is not a measurement of a real swing. A result of this report does not prove that a detector operates on the board.**

## The set

- Name: `set1`
- SHA-256 of `set.json`: `ab1c55648319cb7399311162800972df2abbc3e34d18475ac3906e59ef9f42f9`. It does not include the sample files.
- Cases: 201 (100 swings, 101 that are not a swing)
- SHA-256 of the C sources of the detectors: `8642ce138709a39883d6a24c6a7f59415495a63eb3d680daec1d216bc319bc34`
- Generator:

```json
{
 "name": "flopshot.radarbench.generate",
 "version": "1.0.0",
 "note": "The data is a model. It is not a measurement of a real swing.",
 "seed": 1,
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
| v0 | defaults | threshold 6, blocks 3 | 0.5 % (4) | 0.0 % (0) | 0.1 % (1) | 94.6 % (757) | 3.4 % (27) | 1.4 % (11) | 57 of 101 | 15293 |
| v0 | best point | threshold 30, blocks 1 | 0.1 % (1) | 0.4 % (3) | 0.0 % (0) | 49.2 % (394) | 30.9 % (247) | 19.4 % (155) | 7 of 101 | 1674 |
| v1 | defaults | threshold 6, blocks 3, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 19.9 % (159) | 3.0 % (24) | 62.0 % (496) | 0.0 % (0) | 1.1 % (9) | 14.0 % (112) | 0 of 101 | 0 |
| v1 | best point | threshold 30, blocks 1, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 27.1 % (217) | 3.8 % (30) | 49.6 % (397) | 0.0 % (0) | 0.2 % (2) | 19.2 % (154) | 0 of 101 | 0 |

## Detector v0

### v0: defaults

Parameters: threshold 6, blocks 3.

0 of 100 swings are `in_time` at each block phase. The number of all detections in the swings is 18306. The lead (ms) of the runs of the classes `in_time`, `late`, `early` and `after_impact` (a negative lead is after the impact):

| Swings | in_time | late | early | false | after_impact | missed | Runs with a lead | Minimum | 5 % | Median | 95 % | Maximum |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| all swings | 0.5 % (4) | 0.0 % (0) | 0.1 % (1) | 94.6 % (757) | 3.4 % (27) | 1.4 % (11) | 32 | -44.08 | -41.23 | -11.55 | 11.17 | 12.14 |
| kind `swing` | 0.8 % (4) | 0.0 % (0) | 0.2 % (1) | 97.7 % (469) | 1.2 % (6) | 0.0 % (0) | 11 | -9.20 | -9.03 | -7.61 | 11.83 | 12.14 |
| kind `practice_swing` | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 90.0 % (144) | 3.1 % (5) | 6.9 % (11) | 5 | -20.86 | -20.74 | -19.61 | -18.49 | -18.36 |
| kind `address_then_swing` | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 90.0 % (144) | 10.0 % (16) | 0.0 % (0) | 16 | -44.08 | -42.20 | -23.28 | -9.20 | -8.74 |
| `club_speed_mps`: less than 10 | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 100.0 % (80) | 0.0 % (0) | 0.0 % (0) | 0 | - | - | - | - | - |
| `club_speed_mps`: 10 to 15 | 5.0 % (4) | 0.0 % (0) | 1.2 % (1) | 83.8 % (67) | 10.0 % (8) | 0.0 % (0) | 13 | -44.08 | -42.58 | -34.70 | 11.77 | 12.14 |
| `club_speed_mps`: 15 to 20 | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 100.0 % (80) | 0.0 % (0) | 0.0 % (0) | 0 | - | - | - | - | - |
| `club_speed_mps`: 20 to 30 | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 100.0 % (160) | 0.0 % (0) | 0.0 % (0) | 0 | - | - | - | - | - |
| `club_speed_mps`: 30 to 40 | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 88.1 % (141) | 5.0 % (8) | 6.9 % (11) | 8 | -20.86 | -20.64 | -18.67 | -8.17 | -7.95 |
| `club_speed_mps`: 40 or more | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 95.4 % (229) | 4.6 % (11) | 0.0 % (0) | 11 | -13.11 | -12.80 | -9.99 | -7.92 | -7.61 |

| Cases that are not a swing | Cases | With a detection | All detections |
| --- | --- | --- | --- |
| `noise` | 20 | 0 | 0 |
| `waggle` | 20 | 13 | 3596 |
| `walk` | 20 | 10 | 237 |
| `ball_place` | 20 | 19 | 8258 |
| `other` | 21 | 15 | 3202 |

### v0: best point

Parameters: threshold 30, blocks 1.

0 of 100 swings are `in_time` at each block phase. The number of all detections in the swings is 12430. The lead (ms) of the runs of the classes `in_time`, `late`, `early` and `after_impact` (a negative lead is after the impact):

| Swings | in_time | late | early | false | after_impact | missed | Runs with a lead | Minimum | 5 % | Median | 95 % | Maximum |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| all swings | 0.1 % (1) | 0.4 % (3) | 0.0 % (0) | 49.2 % (394) | 30.9 % (247) | 19.4 % (155) | 251 | -37.84 | -11.24 | -4.53 | -1.27 | 6.74 |
| kind `swing` | 0.2 % (1) | 0.6 % (3) | 0.0 % (0) | 51.2 % (246) | 32.7 % (157) | 15.2 % (73) | 161 | -37.84 | -12.23 | -4.57 | -1.03 | 6.74 |
| kind `practice_swing` | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 50.0 % (80) | 13.8 % (22) | 36.2 % (58) | 22 | -6.82 | -6.16 | -3.87 | -1.04 | -0.92 |
| kind `address_then_swing` | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 42.5 % (68) | 42.5 % (68) | 15.0 % (24) | 68 | -15.93 | -7.86 | -4.53 | -1.53 | -1.05 |
| `club_speed_mps`: less than 10 | 0.0 % (0) | 3.8 % (3) | 0.0 % (0) | 25.0 % (20) | 31.2 % (25) | 40.0 % (32) | 28 | -12.86 | -12.02 | -5.17 | 2.57 | 3.34 |
| `club_speed_mps`: 10 to 15 | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 50.0 % (40) | 15.0 % (12) | 35.0 % (28) | 12 | -37.84 | -37.50 | -4.45 | -1.36 | -1.02 |
| `club_speed_mps`: 15 to 20 | 1.2 % (1) | 0.0 % (0) | 0.0 % (0) | 52.5 % (42) | 36.2 % (29) | 10.0 % (8) | 30 | -16.17 | -12.38 | -4.16 | -1.04 | 6.74 |
| `club_speed_mps`: 20 to 30 | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 48.1 % (77) | 39.4 % (63) | 12.5 % (20) | 63 | -17.07 | -12.34 | -5.57 | -3.02 | -2.39 |
| `club_speed_mps`: 30 to 40 | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 57.5 % (92) | 22.5 % (36) | 20.0 % (32) | 36 | -6.29 | -5.76 | -3.54 | -1.39 | -0.77 |
| `club_speed_mps`: 40 or more | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 51.2 % (123) | 34.2 % (82) | 14.6 % (35) | 82 | -11.49 | -10.11 | -4.23 | -1.45 | -0.80 |

| Cases that are not a swing | Cases | With a detection | All detections |
| --- | --- | --- | --- |
| `noise` | 20 | 0 | 0 |
| `waggle` | 20 | 3 | 860 |
| `walk` | 20 | 0 | 0 |
| `ball_place` | 20 | 4 | 814 |
| `other` | 21 | 0 | 0 |

### v0: the grid

The best 20 of 42 points, in the sequence of the rule. The file `report.json` has all points.

| Parameters | in_time | late | early | false | after_impact | missed | Median lead (ms) | Other cases with a detection |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| threshold 30, blocks 1 | 0.1 % (1) | 0.4 % (3) | 0.0 % (0) | 49.2 % (394) | 30.9 % (247) | 19.4 % (155) | -4.53 | 7 of 101 |
| threshold 30, blocks 6 | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 41.2 % (330) | 3.5 % (28) | 55.2 % (442) | -26.86 | 7 of 101 |
| threshold 30, blocks 5 | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 41.6 % (333) | 6.9 % (55) | 51.5 % (412) | -23.28 | 7 of 101 |
| threshold 30, blocks 4 | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 42.9 % (343) | 15.2 % (122) | 41.9 % (335) | -18.28 | 7 of 101 |
| threshold 30, blocks 3 | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 43.4 % (347) | 24.6 % (197) | 32.0 % (256) | -13.86 | 7 of 101 |
| threshold 30, blocks 2 | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 46.2 % (370) | 27.6 % (221) | 26.1 % (209) | -9.17 | 7 of 101 |
| threshold 18, blocks 6 | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 63.6 % (509) | 8.9 % (71) | 27.5 % (220) | -26.68 | 12 of 101 |
| threshold 18, blocks 4 | 0.5 % (4) | 0.1 % (1) | 0.0 % (0) | 65.0 % (520) | 13.1 % (105) | 21.2 % (170) | -17.87 | 14 of 101 |
| threshold 18, blocks 5 | 0.0 % (0) | 0.2 % (2) | 0.0 % (0) | 64.1 % (513) | 12.5 % (100) | 23.1 % (185) | -22.53 | 14 of 101 |
| threshold 18, blocks 3 | 0.6 % (5) | 0.9 % (7) | 0.0 % (0) | 67.0 % (536) | 14.8 % (118) | 16.8 % (134) | -13.92 | 16 of 101 |
| threshold 18, blocks 2 | 1.1 % (9) | 0.2 % (2) | 0.6 % (5) | 69.2 % (554) | 15.8 % (126) | 13.0 % (104) | -9.12 | 18 of 101 |
| threshold 18, blocks 1 | 1.0 % (8) | 0.4 % (3) | 0.8 % (6) | 70.8 % (566) | 19.4 % (155) | 7.8 % (62) | -4.27 | 22 of 101 |
| threshold 12, blocks 5 | 0.1 % (1) | 0.0 % (0) | 0.0 % (0) | 74.0 % (592) | 10.8 % (86) | 15.1 % (121) | -21.98 | 23 of 101 |
| threshold 12, blocks 6 | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 73.1 % (585) | 8.0 % (64) | 18.9 % (151) | -25.53 | 23 of 101 |
| threshold 12, blocks 4 | 0.2 % (2) | 0.0 % (0) | 0.0 % (0) | 75.4 % (603) | 12.5 % (100) | 11.9 % (95) | -17.55 | 24 of 101 |
| threshold 12, blocks 3 | 0.4 % (3) | 0.8 % (6) | 0.2 % (2) | 77.5 % (620) | 12.6 % (101) | 8.5 % (68) | -12.47 | 26 of 101 |
| threshold 12, blocks 2 | 1.1 % (9) | 0.4 % (3) | 0.6 % (5) | 80.2 % (642) | 12.0 % (96) | 5.6 % (45) | -7.32 | 30 of 101 |
| threshold 9, blocks 6 | 1.0 % (8) | 0.0 % (0) | 0.0 % (0) | 79.2 % (634) | 9.4 % (75) | 10.4 % (83) | -22.18 | 31 of 101 |
| threshold 9, blocks 5 | 0.1 % (1) | 0.0 % (0) | 0.9 % (7) | 81.8 % (654) | 9.1 % (73) | 8.1 % (65) | -17.62 | 35 of 101 |
| threshold 12, blocks 1 | 0.9 % (7) | 1.4 % (11) | 1.4 % (11) | 85.6 % (685) | 7.8 % (62) | 3.0 % (24) | -2.07 | 36 of 101 |

## Detector v1

### v1: defaults

Parameters: threshold 6, blocks 3, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0.

9 of 100 swings are `in_time` at each block phase. The number of all detections in the swings is 1800. The lead (ms) of the runs of the classes `in_time`, `late`, `early` and `after_impact` (a negative lead is after the impact):

| Swings | in_time | late | early | false | after_impact | missed | Runs with a lead | Minimum | 5 % | Median | 95 % | Maximum |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| all swings | 19.9 % (159) | 3.0 % (24) | 62.0 % (496) | 0.0 % (0) | 1.1 % (9) | 14.0 % (112) | 688 | -5.18 | 4.11 | 24.37 | 76.83 | 107.09 |
| kind `swing` | 22.3 % (107) | 3.8 % (18) | 58.3 % (280) | 0.0 % (0) | 1.9 % (9) | 13.8 % (66) | 414 | -5.18 | 3.49 | 25.58 | 75.23 | 91.85 |
| kind `practice_swing` | 17.5 % (28) | 3.1 % (5) | 65.6 % (105) | 0.0 % (0) | 0.0 % (0) | 13.8 % (22) | 138 | 2.20 | 5.24 | 20.09 | 98.43 | 107.09 |
| kind `address_then_swing` | 15.0 % (24) | 0.6 % (1) | 69.4 % (111) | 0.0 % (0) | 0.0 % (0) | 15.0 % (24) | 136 | 3.76 | 6.72 | 25.35 | 83.87 | 88.08 |
| `club_speed_mps`: less than 10 | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 100.0 % (80) | 0 | - | - | - | - | - |
| `club_speed_mps`: 10 to 15 | 0.0 % (0) | 0.0 % (0) | 70.0 % (56) | 0.0 % (0) | 0.0 % (0) | 30.0 % (24) | 56 | 25.27 | 26.98 | 57.57 | 86.90 | 88.08 |
| `club_speed_mps`: 15 to 20 | 0.0 % (0) | 0.0 % (0) | 100.0 % (80) | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 80 | 22.99 | 26.71 | 55.91 | 102.84 | 107.09 |
| `club_speed_mps`: 20 to 30 | 5.0 % (8) | 0.0 % (0) | 95.0 % (152) | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 160 | 4.77 | 14.32 | 29.80 | 75.55 | 78.05 |
| `club_speed_mps`: 30 to 40 | 21.9 % (35) | 3.1 % (5) | 71.2 % (114) | 0.0 % (0) | 0.0 % (0) | 3.8 % (6) | 154 | 2.37 | 5.70 | 19.43 | 39.65 | 46.72 |
| `club_speed_mps`: 40 or more | 48.3 % (116) | 7.9 % (19) | 39.2 % (94) | 0.0 % (0) | 3.8 % (9) | 0.8 % (2) | 238 | -5.18 | 1.74 | 9.83 | 41.36 | 57.26 |

| Cases that are not a swing | Cases | With a detection | All detections |
| --- | --- | --- | --- |
| `noise` | 20 | 0 | 0 |
| `waggle` | 20 | 0 | 0 |
| `walk` | 20 | 0 | 0 |
| `ball_place` | 20 | 0 | 0 |
| `other` | 21 | 0 | 0 |

### v1: best point

Parameters: threshold 30, blocks 1, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0.

13 of 100 swings are `in_time` at each block phase. The number of all detections in the swings is 3052. The lead (ms) of the runs of the classes `in_time`, `late`, `early` and `after_impact` (a negative lead is after the impact):

| Swings | in_time | late | early | false | after_impact | missed | Runs with a lead | Minimum | 5 % | Median | 95 % | Maximum |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| all swings | 27.1 % (217) | 3.8 % (30) | 49.6 % (397) | 0.0 % (0) | 0.2 % (2) | 19.2 % (154) | 646 | -0.80 | 4.10 | 15.10 | 51.64 | 78.97 |
| kind `swing` | 31.5 % (151) | 5.2 % (25) | 45.4 % (218) | 0.0 % (0) | 0.4 % (2) | 17.5 % (84) | 396 | -0.80 | 3.60 | 14.29 | 46.82 | 71.29 |
| kind `practice_swing` | 16.9 % (27) | 0.0 % (0) | 56.2 % (90) | 0.0 % (0) | 0.0 % (0) | 26.9 % (43) | 117 | 5.04 | 7.85 | 15.75 | 68.34 | 78.97 |
| kind `address_then_swing` | 24.4 % (39) | 3.1 % (5) | 55.6 % (89) | 0.0 % (0) | 0.0 % (0) | 16.9 % (27) | 133 | 0.01 | 6.39 | 16.01 | 68.96 | 73.08 |
| `club_speed_mps`: less than 10 | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 0.0 % (0) | 100.0 % (80) | 0 | - | - | - | - | - |
| `club_speed_mps`: 10 to 15 | 0.0 % (0) | 0.0 % (0) | 50.0 % (40) | 0.0 % (0) | 0.0 % (0) | 50.0 % (40) | 40 | 24.72 | 25.94 | 46.97 | 71.87 | 73.08 |
| `club_speed_mps`: 15 to 20 | 0.0 % (0) | 0.0 % (0) | 91.2 % (73) | 0.0 % (0) | 0.0 % (0) | 8.8 % (7) | 73 | 14.24 | 15.71 | 32.70 | 72.72 | 78.97 |
| `club_speed_mps`: 20 to 30 | 13.1 % (21) | 2.5 % (4) | 79.4 % (127) | 0.0 % (0) | 0.0 % (0) | 5.0 % (8) | 152 | 2.89 | 5.08 | 19.47 | 41.26 | 51.80 |
| `club_speed_mps`: 30 to 40 | 30.0 % (48) | 1.2 % (2) | 58.8 % (94) | 0.0 % (0) | 0.0 % (0) | 10.0 % (16) | 144 | 3.71 | 5.08 | 14.74 | 28.07 | 32.90 |
| `club_speed_mps`: 40 or more | 61.7 % (148) | 10.0 % (24) | 26.2 % (63) | 0.0 % (0) | 0.8 % (2) | 1.2 % (3) | 237 | -0.80 | 2.23 | 8.84 | 22.02 | 27.26 |

| Cases that are not a swing | Cases | With a detection | All detections |
| --- | --- | --- | --- |
| `noise` | 20 | 0 | 0 |
| `waggle` | 20 | 0 | 0 |
| `walk` | 20 | 0 | 0 |
| `ball_place` | 20 | 0 | 0 |
| `other` | 21 | 0 | 0 |

### v1: the grid

The best 20 of 42 points, in the sequence of the rule. The file `report.json` has all points.

| Parameters | in_time | late | early | false | after_impact | missed | Median lead (ms) | Other cases with a detection |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| threshold 30, blocks 1, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 27.1 % (217) | 3.8 % (30) | 49.6 % (397) | 0.0 % (0) | 0.2 % (2) | 19.2 % (154) | 15.10 | 0 of 101 |
| threshold 18, blocks 2, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 23.0 % (184) | 8.5 % (68) | 49.9 % (399) | 0.0 % (0) | 1.6 % (13) | 17.0 % (136) | 15.62 | 0 of 101 |
| threshold 12, blocks 2, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 22.8 % (182) | 2.4 % (19) | 59.0 % (472) | 0.0 % (0) | 0.9 % (7) | 15.0 % (120) | 19.91 | 0 of 101 |
| threshold 30, blocks 2, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 22.6 % (181) | 14.5 % (116) | 34.8 % (278) | 0.0 % (0) | 5.6 % (45) | 22.5 % (180) | 10.61 | 0 of 101 |
| threshold 12, blocks 3, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 21.2 % (170) | 11.5 % (92) | 46.5 % (372) | 0.0 % (0) | 4.5 % (36) | 16.2 % (130) | 15.36 | 0 of 101 |
| threshold 9, blocks 3, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 20.6 % (165) | 8.6 % (69) | 52.5 % (420) | 0.0 % (0) | 2.8 % (22) | 15.5 % (124) | 19.23 | 0 of 101 |
| threshold 6, blocks 3, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 (defaults) | 19.9 % (159) | 3.0 % (24) | 62.0 % (496) | 0.0 % (0) | 1.1 % (9) | 14.0 % (112) | 24.37 | 0 of 101 |
| threshold 18, blocks 3, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 19.6 % (157) | 11.2 % (90) | 37.6 % (301) | 0.0 % (0) | 10.6 % (85) | 20.9 % (167) | 11.22 | 0 of 101 |
| threshold 18, blocks 1, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 18.9 % (151) | 1.0 % (8) | 64.9 % (519) | 0.0 % (0) | 0.1 % (1) | 15.1 % (121) | 20.27 | 0 of 101 |
| threshold 9, blocks 2, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 18.8 % (150) | 1.4 % (11) | 64.9 % (519) | 0.0 % (0) | 0.6 % (5) | 14.4 % (115) | 24.24 | 0 of 101 |
| threshold 30, blocks 3, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 18.0 % (144) | 10.8 % (86) | 23.2 % (186) | 0.0 % (0) | 16.6 % (133) | 31.4 % (251) | 6.87 | 0 of 101 |
| threshold 6, blocks 4, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 15.5 % (124) | 10.4 % (83) | 52.8 % (422) | 0.0 % (0) | 5.2 % (42) | 16.1 % (129) | 19.85 | 0 of 101 |
| threshold 9, blocks 4, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 15.0 % (120) | 9.8 % (78) | 44.4 % (355) | 0.0 % (0) | 11.6 % (93) | 19.2 % (154) | 15.35 | 0 of 101 |
| threshold 18, blocks 4, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 14.6 % (117) | 9.6 % (77) | 27.8 % (222) | 0.0 % (0) | 15.1 % (121) | 32.9 % (263) | 8.25 | 0 of 101 |
| threshold 4.2, blocks 6, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 13.8 % (110) | 5.8 % (46) | 46.0 % (368) | 0.0 % (0) | 9.2 % (74) | 25.2 % (202) | 19.45 | 0 of 101 |
| threshold 9, blocks 6, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 13.8 % (110) | 3.5 % (28) | 26.9 % (215) | 0.0 % (0) | 10.9 % (87) | 45.0 % (360) | 11.70 | 0 of 101 |
| threshold 4.2, blocks 4, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 13.6 % (109) | 6.8 % (54) | 63.1 % (505) | 0.0 % (0) | 2.1 % (17) | 14.4 % (115) | 25.06 | 0 of 101 |
| threshold 4.2, blocks 5, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 13.6 % (109) | 6.4 % (51) | 55.4 % (443) | 0.0 % (0) | 7.6 % (61) | 17.0 % (136) | 20.99 | 0 of 101 |
| threshold 12, blocks 4, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 13.2 % (106) | 10.0 % (80) | 39.0 % (312) | 0.0 % (0) | 15.0 % (120) | 22.8 % (182) | 12.24 | 0 of 101 |
| threshold 6, blocks 5, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 12.9 % (103) | 7.6 % (61) | 44.8 % (358) | 0.0 % (0) | 12.1 % (97) | 22.6 % (181) | 16.21 | 0 of 101 |
