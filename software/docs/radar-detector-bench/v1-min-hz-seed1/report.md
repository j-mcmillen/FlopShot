# Report of the radar club detector v1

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
| v1 | defaults | threshold 6, blocks 3, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 19.9 % (159) | 3.0 % (24) | 62.0 % (496) | 0.0 % (0) | 1.1 % (9) | 14.0 % (112) | 0 of 101 | 0 |
| v1 | best point | threshold 6, blocks 3, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 19.9 % (159) | 3.0 % (24) | 62.0 % (496) | 0.0 % (0) | 1.1 % (9) | 14.0 % (112) | 0 of 101 | 0 |

## Detector v1

### v1: defaults, also the best point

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

### v1: the grid

| Parameters | in_time | late | early | false | after_impact | missed | Median lead (ms) | Other cases with a detection |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| threshold 6, blocks 3, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 (defaults) | 19.9 % (159) | 3.0 % (24) | 62.0 % (496) | 0.0 % (0) | 1.1 % (9) | 14.0 % (112) | 24.37 | 0 of 101 |
| threshold 6, blocks 3, min_hz 2000, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 19.5 % (156) | 2.4 % (19) | 53.8 % (430) | 0.0 % (0) | 1.0 % (8) | 23.4 % (187) | 20.67 | 0 of 101 |
| threshold 6, blocks 3, min_hz 1750, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 19.2 % (154) | 2.6 % (21) | 55.0 % (440) | 0.0 % (0) | 1.1 % (9) | 22.0 % (176) | 21.29 | 0 of 101 |
| threshold 6, blocks 3, min_hz 1250, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 17.6 % (141) | 3.4 % (27) | 64.2 % (514) | 0.0 % (0) | 1.1 % (9) | 13.6 % (109) | 24.87 | 0 of 101 |
| threshold 6, blocks 3, min_hz 1000, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 17.5 % (140) | 3.4 % (27) | 69.0 % (552) | 0.0 % (0) | 1.2 % (10) | 8.9 % (71) | 26.28 | 0 of 101 |
| threshold 6, blocks 3, min_hz 1500, max_hz 10000, dir_ratio 2, direction 1, track_hz 800 | 17.4 % (139) | 1.0 % (8) | 61.9 % (495) | 0.0 % (0) | 0.0 % (0) | 19.8 % (158) | 25.62 | 0 of 101 |
| threshold 6, blocks 3, min_hz 2000, max_hz 10000, dir_ratio 2, direction 1, track_hz 800 | 16.9 % (135) | 0.8 % (6) | 53.8 % (430) | 0.0 % (0) | 0.0 % (0) | 28.6 % (229) | 22.54 | 0 of 101 |
| threshold 6, blocks 3, min_hz 1000, max_hz 10000, dir_ratio 2, direction 1, track_hz 800 | 16.6 % (133) | 1.0 % (8) | 67.4 % (539) | 0.0 % (0) | 0.0 % (0) | 15.0 % (120) | 26.84 | 0 of 101 |
| threshold 6, blocks 3, min_hz 1750, max_hz 10000, dir_ratio 2, direction 1, track_hz 800 | 16.5 % (132) | 0.9 % (7) | 55.0 % (440) | 0.0 % (0) | 0.0 % (0) | 27.6 % (221) | 23.17 | 0 of 101 |
| threshold 6, blocks 3, min_hz 1250, max_hz 10000, dir_ratio 2, direction 1, track_hz 800 | 16.4 % (131) | 1.0 % (8) | 62.9 % (503) | 0.0 % (0) | 0.0 % (0) | 19.8 % (158) | 25.87 | 0 of 101 |
| threshold 6, blocks 3, min_hz 750, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 17.1 % (137) | 3.2 % (26) | 76.4 % (611) | 0.0 % (0) | 1.2 % (10) | 2.0 % (16) | 28.56 | 4 of 101 |
| threshold 6, blocks 3, min_hz 750, max_hz 10000, dir_ratio 2, direction 1, track_hz 800 | 15.9 % (127) | 0.9 % (7) | 75.0 % (600) | 0.0 % (0) | 0.0 % (0) | 8.2 % (66) | 29.69 | 4 of 101 |
| threshold 6, blocks 3, min_hz 500, max_hz 10000, dir_ratio 2, direction 1, track_hz 0 | 15.2 % (122) | 3.8 % (30) | 74.2 % (594) | 4.0 % (32) | 1.4 % (11) | 1.4 % (11) | 28.50 | 8 of 101 |
| threshold 6, blocks 3, min_hz 500, max_hz 10000, dir_ratio 2, direction 1, track_hz 800 | 14.4 % (115) | 1.0 % (8) | 72.6 % (581) | 4.0 % (32) | 0.0 % (0) | 8.0 % (64) | 30.10 | 8 of 101 |
