# FlopShot test bench for the radar club detection

## 1. About this document

This document is the specification of the test bench for the club detection of the controller firmware (issue #413).
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.

The bench runs the C code of the club detectors on a computer. It needs no board.

## 2. Status

**Status: draft.** No person ran a detector on a board with a radar. **The data of the generator is a model. It is not a measurement of a real swing.** A result of the bench does not prove that a detector operates on the board.

Detection v0 ([firmware README](../firmware/README.md)) stays the detector of the firmware and the default. The bench changes no behaviour of a shot. The firmware does not use the detector interface of section 3 at this time: `radar.c` calls v0 directly.

## 3. The interface of a detector (C)

The file `software/firmware/main/radar_detector.h` is the interface. The comment at its top gives the rules for each detector. A summary:

- A detector is a `radar_detector_t`: a name, the description of its parameters, `reset()` and `step()`.
- One call of `step()` is one block of 240 frames (5 ms at 48 kHz), with the channel Q and the channel I as 24-bit values. The blocks come in sequence.
- The complex signal is `z = Q + jI`. In the synthetic data, a reflector that comes nearer to the radar gives a positive frequency. The sign of the real module (K-LC2) is not known. Thus a detector that uses the direction has a parameter for the sign.
- The parameters of a step are `threshold` and `blocks` (the firmware settings `radar_threshold` and `radar_blocks`) and a maximum of 6 extra parameters that the detector describes (name, unit, default, range).
- The result of a block is: `detected`, `value` (the value that the detector compares with `threshold`), `freq_hz` (the frequency with its sign, 0 if the detector measures none) and `aux` (one more value for the reports).
- The time of a detection is the end of the block that completes it. This is the time that `radar.c` gives to the shot.
- A blanked block (a flash, the start of the clocks) gives no detection, does not change a noise floor and starts the count of consecutive blocks again.
- A detector is pure code: no hardware access, no allocation, no lock, no static data that changes. The caller owns the state (`radar_det_state_t`, 8192 bytes maximum).

The file `radar_detector.c` has the list of the detectors (`radar_detector_count`, `radar_detector_get`, `radar_detector_find`) and detection v0 behind the interface (`radar_detector_v0`). The adapter of v0 does the same floating-point operations in the same sequence as `radar.c`: `radar_block_stats`, `radar_det_value`, then `radar_det_step`.

A new detector is one file pair `radar_det_<name>.c` and `radar_det_<name>.h` in `software/firmware/main`, which exports `const radar_detector_t radar_detector_<name>`, and one line in the list of `radar_detector.c`.

## 4. The format of the I/Q data: a radar bench set

A set is a folder:

    <set>/set.json            the list of the cases and their truth
    <set>/cases/<name>.npy    the samples of one case

The module `flopshot.radarbench.format` reads and writes a set (`read_set`, `write_set`).

### 4.1 A case file

A case file has the format of `radar.npy` of a shot record ([shot record format](shot-record-format.md), section 5.5): an array of the type int32 and the shape (n, 2). Column 0 is Q and column 1 is I. The values are 24-bit values (-8 388 608 to 8 388 607). The sample rate is 48 000 Hz. Row k is at the time `first_us + k x 1000000 / fs`.

Thus the tool that reads a case also reads the `radar.npy` of a shot record and of a missed-shot dump.

### 4.2 `set.json`

| Field | Type | Meaning |
| --- | --- | --- |
| `format` | text | `"flopshot-radar-bench-set"` |
| `version` | integer | 1 |
| `fs` | integer | 48000 |
| `generator` | object | The data of the program that made the set: its name, its version, the seed and the parameters of the set |
| `cases` | list | One object for each case (the table below) |

A case:

| Field | Type | Meaning |
| --- | --- | --- |
| `name` | text | The name of the case: lower-case letters, digits, `_`, `.`, `-`. Each name occurs one time. |
| `file` | text | `cases/<name>.npy` |
| `kind` | text | `swing`, `practice_swing` (a swing through the position of the ball with no ball), `address_then_swing` (movements at the address, then a swing), `noise`, `waggle`, `walk`, `ball_place`, `other` |
| `swing` | boolean | `true` for the kinds `swing`, `practice_swing` and `address_then_swing`. Such a case must give one detection before the impact. Each other case must give no detection. |
| `n` | integer | The number of rows of the case file |
| `first_us` | number | The time of row 0 (us) |
| `impact_us` | number or `null` | The time (us) when the club head is at the position of the ball. `null` if `swing` is `false`. |
| `motion_from_us` | number or `null` | The time (us) of the first movement. Before it, the data is noise only. `null` if the case has no movement or the time is not known. |
| `swing_from_us` | number or `null` | The start (us) of the downswing of a swing. A detection before it is a false detection. `null` if `swing` is `false` or the time is not known. |
| `blank_us` | list of [from, to] | Intervals (us) that a detector must ignore, as the flashes on the board. A block that has a part in such an interval is a blanked block. |
| `params` | object | The values that the generator used for this case (for example the club speed, the distance of the radar and the seed) |

Rules:

- Each case starts with noise only for 2 s or more (`motion_from_us - first_us`), so that the noise floor of a detector is stable before the first movement.
- The sign of the frequency is the sign of section 3: a reflector that comes nearer gives a positive frequency of `Q + jI`.
- The truth of a set is for the bench only. Analysis code does not read it.

## 5. The generator

The module `flopshot.radarbench.generate` makes a set (`generate_set`, `make_case`). **The data is a model. It is not a measurement.**

    uv run flopshot-radar-bench generate <folder> --seed 1

- The standard set has 201 cases: 60 `swing`, 20 `practice_swing`, 20 `address_then_swing`, 20 `noise`, 20 `waggle`, 20 `walk`, 20 `ball_place` and 21 `other`. `--count KIND=NUMBER` and `--only` change the numbers. The club speeds of each kind of swing fill 5 m/s to 55 m/s.
- The same seed gives the same set. A different processor or a different version of numpy can change a sample by 1 count.
- The signal of a reflector: the phase is `-4 pi r / lambda`, with the range loss and the beam of the K-LC2 (80 x 34 degrees). The model adds fading, the pass band of the amplifier (16 Hz to 16 kHz), gain and phase errors between I and Q, a DC value, mains hum and noise.
- A swing: a double pendulum in the swing plane, with a slow backswing before the downswing. The reflectors are the club head, 3 points of the shaft, the hands, an elbow, the chest and the knees. The ball leaves after the impact (a line with drag and gravity, to a net at 2 m to 5 m).
- The cases that are not a swing: `waggle` (0.5 m/s to 3 m/s), `walk` (the body at 1 m/s to 2 m/s; a foot has a maximum of 2.7 times the body speed), `ball_place` (a hand puts a ball down and goes back, 0.6 m/s to 2 m/s), `other` (the player takes the address position, puts the club down, or lifts it to the shoulder) and `noise` (noise only, also with a large DC value and hum).
- The radar is 0.18 m to 0.23 m ahead of the ball and 0.25 m to 1.5 m to the side. The noise of each channel is 500 to 1500 counts. `RANGES` in the module has all the ranges, and the `generator` object of `set.json` has a copy.
- The amplitudes, the durations and the angles are first values. No measurement gives the values of the body, the hands, the fading or the I/Q errors.
- Not in the model: reflections from the floor and the walls, shadows, vibration of the enclosure, the flashes (`blank_us` is empty), saturation before the converter, the filter delay of the converter, left-handed players.
- `params.club_snr_db` of a swing is the level of the club head against the noise, in the best 5 ms of the last 50 ms before the impact. Use it to examine the swings that a detector does not find.

## 6. The replay tool

The command `flopshot-radar-bench` compiles the C code of the detectors on the computer and runs it on radar data. It compiles `software/firmware/test/radar_replay.c` with `radar_dsp.c`, `radar_detector.c` and each file `radar_det_*.c` of `software/firmware/main`. It needs a C compiler: the variable `CC`, else gcc, cc or clang (on Windows: MinGW-w64). The program is in a cache folder of the user; the variable `FLOPSHOT_RADAR_BENCH_CACHE` gives another folder. A change of a C source, of the compiler or of its options gives a new build. The option `-ffp-contract=off` makes the values the same on computers with and without a fused multiply-add; the values on the controller can be different in the last bits.

    uv run flopshot-radar-bench detectors
    uv run flopshot-radar-bench replay <input> --detector v0 --threshold 6 --blocks 3 --phases 8 --out <folder>
    uv run flopshot-radar-bench report <set> --detector v0 --detector v1 --out <folder> --csv

- `detectors` shows each detector, its defaults and its extra parameters. The tool reads them from the C code.
- A value of `--threshold`, `--blocks` or `--param name=v1,v2` can start with a detector name and a colon. It is then for that detector only.
- `--phases N` gives N block phases with equal distances in one block. The block phase is the frame at which the first block starts. On the board it is random. The default is 1 for `replay` and 8 for `report`.
- Exit status: 0 normal; 2 a bad argument; 3 an input that cannot be read, no C compiler, or an error of the C code.

The inputs of `replay`:

- A set folder, or one `.npy` file (row 0 is at 0 us).
- A shot record: the data from the start of each flash to 1.5 ms after its end is blanked. The reference time is the microphone time, else the trigger time. The firmware blanks one interval from the first flash to 1.5 ms after the last flash: the result is different only if a complete block fits between two flashes.
- A missed-shot dump: the reference time is the last microphone event of the dump. The dump does not have the times of its flashes, thus nothing is blanked.
- A session folder: each record of it. A record with no radar data is skipped with a message.

`replay --out` writes `detections.csv` (each detection), `blocks.csv` (each block with `value`, `freq_hz`, `aux`, `blanked` and `detected`; with a reference time, the blocks from 100 ms before it to 50 ms after it) and `replay.json`.

## 7. The report

A run is one case at one block phase. Only the first detection of a swing counts, because one detection disarms the detector in the firmware. The lead is `impact_us` minus the time of that detection.

| Class | Meaning |
| --- | --- |
| `in_time` | `lead_min_ms` <= lead <= `lead_max_ms` |
| `late` | 0 < lead < `lead_min_ms`: too late for the flash sequence |
| `early` | lead > `lead_max_ms`, in the downswing |
| `false` | The first detection is before `swing_from_us` (if that is `null`: before `motion_from_us`) |
| `after_impact` | lead <= 0 |
| `missed` | No detection |

- `--lead-min-ms` (first value 4 ms) and `--lead-max-ms` (first value 12 ms) are parameters of the report. The default flash pattern needs approximately 3.5 ms before the impact, and the default flash sequence is approximately 12 ms long. The owner decides these limits.
- The lead values (minimum, 5 %, median, 95 %, maximum) come from the runs of the classes `in_time`, `late`, `early` and `after_impact`. A negative lead is after the impact.
- "Other cases with a detection": the cases that are not a swing and that have a detection at one block phase or more, for each kind. The target of the critical path is no detection in 20 of 20 movements that are not a swing. The kind `noise` is not a movement.
- `--group-by <key of params>` with `--bins` gives the values for groups, for example for the club speed.
- The grid: the defaults are always the first point. With no option, the grid is 0.5, 0.7, 1, 1.5, 2, 3 and 5 times the default threshold and 1 to 6 blocks.
- The best point, in this sequence: the fewest other cases with a detection; the most `in_time` runs; the fewest `false` runs; the fewest `missed` and `after_impact` runs; the fewest detections in the other cases; the first point of the grid. The best point comes from the same set as its numbers, thus these numbers are optimistic. Examine the point with a second set (another seed).
- The files: `report.md`, `report.json` (all numbers of all points) and, with `--csv`, `grid.csv` and `runs.csv`. The report names the generator object, the SHA-256 of `set.json` and the SHA-256 of the C sources.

## 8. Results

**The results are from the model data of the generator. They are not from real swings.**

### 8.1 Detection v0 on the standard set, seed 1

The folder [radar-detector-bench/v0-seed1](radar-detector-bench/v0-seed1) has the report (`flopshot-radar-bench generate <set> --seed 1`, then `report <set> --detector v0 --csv`; 201 cases, 8 block phases).

- With the defaults (threshold 6, 3 blocks): 757 of 800 swing runs (94.6 %) have their first detection before the downswing starts (class `false`). 4 runs (0.5 %) are `in_time`. 57 of the 101 cases that are not a swing have a detection: `waggle` 13 of 20, `walk` 10 of 20, `ball_place` 19 of 20, `other` 15 of 21, `noise` 0 of 20.
- No point of the grid is good. The point with the fewest other cases with a detection (threshold 30, 1 block: 7 of 101) has 0.1 % of the swing runs `in_time`, 49.2 % `false`, 30.9 % `after_impact` and 19.4 % `missed`.
- Thus the block power alone does not separate a swing from the other movements in this model. This agrees with the text of `radar_dsp.h`: v0 is a placeholder.

### 8.2 Detector v1

Detector v1 (`radar_det_v1.c`; the method text is in `radar_det_v1.h`) is a candidate. **The firmware does not use it**, and it is not in the firmware build.

The method, for each block of 240 frames:

1. Subtract the mean of the block from each channel. Multiply by a Hann window.
2. Add 16 zeros and calculate a 256-point FFT of `Q + jI`. One bin is 187.5 Hz (1.2 m/s along the line of sight; 161 Hz is 1 m/s).
3. Keep a noise floor for each of the 256 bins: a slow mean of the power (1 s; 10 s while the band is over the threshold). The first 20 blocks after a reset (100 ms) make only the floor.
4. The value is the sum of the power in the band `min_hz` to `max_hz` on the approaching side, divided by the sum of the floor in that band.
5. A block is "over" if the value is more than `threshold` and the band has more than `dir_ratio` times the power of the same band on the receding side.
6. `blocks` consecutive over-blocks give a detection.
7. The track rule (`track_hz`, off by default): if the peak frequency of an over-block is more than `track_hz` from the peak of the over-block before it, the count starts again with this block.

| Parameter | Default (first value) | Range | Meaning |
| --- | --- | --- | --- |
| `threshold` | 6 | - | The value of the band against its noise floor |
| `blocks` | 3 | - | Consecutive over-blocks |
| `min_hz` | 1500 Hz | 200 to 5000 | Low limit of the band (9.3 m/s along the line of sight) |
| `max_hz` | 10 000 Hz | 1000 to 23 800 | High limit of the band (62 m/s) |
| `dir_ratio` | 2 | 0 to 100 | The approaching band against the receding band |
| `direction` | 1 | -1, 0, 1 | The sign of an approaching reflector: 1 positive, -1 negative, 0 the two sides with no comparison |
| `track_hz` | 0 (off) | 0 to 10 000 | The track rule |

`freq_hz` of a block is the centre of the bin with the largest power above its floor, with its sign. `aux` is the direction ratio in dB. The state has 5072 bytes. One step took 1.9 us on a computer (v0: 0.3 us). An estimate for the ESP32-S3, not a measurement, is 0.25 ms to 0.4 ms for each 5 ms block.

### 8.3 Comparison of v0 and v1 on the standard set

The folders [v0-v1-seed1](radar-detector-bench/v0-v1-seed1) (the two detectors with the grid of thresholds and block counts), [v0-v1-seed2-defaults](radar-detector-bench/v0-v1-seed2-defaults), [v1-min-hz-seed1](radar-detector-bench/v1-min-hz-seed1) and [v1-min-hz-seed2](radar-detector-bench/v1-min-hz-seed2) (the sweep of `min_hz` with the track rule off and at 800 Hz) have the reports. The file `report.json` of these runs is not in the repository: the command of each report makes it again.

    uv run flopshot-radar-bench report <set> --detector v0 --detector v1 --group-by club_speed_mps --bins 10,15,20,30,40 --out <folder> --csv
    uv run flopshot-radar-bench report <set> --detector v1 --threshold 6 --blocks 3 --param min_hz=500,750,1000,1250,1500,1750,2000 --param track_hz=0,800 --group-by club_speed_mps --bins 10,15,20,30,40 --out <folder> --csv

The defaults of each detector, 800 swing runs and 101 cases that are not a swing for each seed. The defaults of v1 were selected with seed 1. Seed 2 is a check.

| Seed | Detector | in_time | late | early | false | after_impact | missed | Other cases with a detection |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | v0 | 4 | 0 | 1 | 757 | 27 | 11 | 57 of 101 |
| 1 | v1 | 159 | 24 | 496 | 0 | 9 | 112 | 0 of 101 |
| 2 | v0 | 0 | 0 | 0 | 699 | 64 | 37 | 61 of 101 |
| 2 | v1 | 93 | 35 | 534 | 0 | 14 | 124 | 0 of 101 |

- **v1 separates a swing from the other movements in this model.** No swing run has a detection before the downswing, and no case that is not a swing has a detection (`waggle`, `walk`, `ball_place`, `other`, `noise`: 0 of 20 or 21 each).
- **v1 does not give the time of the impact.** 62 % to 67 % of the swing runs are `early` (more than 12 ms before the impact) and 12 % to 20 % are `in_time`. The median lead is 24 ms (seed 1) and 29 ms (seed 2); the largest lead is 107 ms and 120 ms. The lead is smaller for a faster club: on seed 1 the median is 58 ms for 10 m/s to 15 m/s and 10 ms for 40 m/s or more. A flash sequence of approximately 12 ms that starts at the detection does not include the impact of an `early` run. The use of v1 as the start of a shot needs a decision on this (for example a longer flash sequence, or a different source for the time of the flashes). This is out of the scope of issue #413.
- **Slow swings.** With `min_hz` 1500 Hz, v1 finds no swing with a club speed of less than 10 m/s (80 of 80 runs `missed` on seed 1) and 70 % of the runs of 10 m/s to 15 m/s.
- **The sweep of `min_hz`** (threshold 6, 3 blocks, track rule off; `in_time` / `missed` / `false` / other cases with a detection):

  | `min_hz` | Seed 1 | Seed 2 |
  | --- | --- | --- |
  | 500 | 122 / 11 / 32 / 8 | 100 / 14 / 32 / 11 |
  | 750 | 137 / 16 / 0 / 4 | 100 / 28 / 0 / 2 |
  | 1000 | 140 / 71 / 0 / 0 | 95 / 91 / 0 / 0 |
  | 1250 | 141 / 109 / 0 / 0 | 96 / 112 / 0 / 0 |
  | 1500 | 159 / 112 / 0 / 0 | 93 / 124 / 0 / 0 |
  | 1750 | 154 / 176 / 0 / 0 | 86 / 193 / 0 / 0 |
  | 2000 | 156 / 187 / 0 / 0 | 84 / 219 / 0 / 0 |

  The rule for the default (first no detection in the other cases, then the most `in_time` runs) gives 1500 Hz on seed 1. Seed 2 does not confirm the advantage of 1500 Hz against 1000 Hz: 1000 Hz also has no wrong detection and has 33 fewer `missed` runs. The owner decides between 1500 Hz and 1000 Hz.
- **The track rule** has no advantage on this data: with the rule off there is no false detection to remove. With `track_hz` 800 the `late` and `after_impact` runs decrease (seed 1: 24 to 8 and 9 to 0), but the `missed` runs increase (112 to 158), because the frequency of an accelerating club changes from block to block.
- **The direction.** The build agent of v1 measured: with `direction` -1 on this data (the wrong sign), v1 gives no detection before the impact in the downswing. Thus the sign of the real module must be measured before v1 is used on a board.
- **The best point of the grid** for v1 on seed 1 is threshold 30 with 1 block (217 runs `in_time`, 154 `missed`, 0 of 101 other cases). It comes from the amplitudes of the model, which are first values. It is not a recommendation.

## 9. Not done

- No detector ran on a board, and there is no radar data of a real swing. The thresholds from real swings are a later task.
- The firmware has no setting that selects v1, and `main/CMakeLists.txt` does not have `radar_detector.c` and `radar_det_v1.c`. When they are added, add the two files at the same time.
