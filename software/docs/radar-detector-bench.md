# FlopShot test bench for the radar club detection

## 1. About this document

This document is the specification of the test bench for the club detection of the controller firmware (issue #413).
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.

The bench runs the C code of the club detectors on a computer. It needs no board.

## 2. Status

**Status: draft.** Detector v1 ran on a board with a radar on 27 December 2026, in a bench build (section 8.4). The firmware has it from version 0.11.0. Later firmware with v1 ran on the revision N board with real hits: 0.12.0 (27 December 2026) and 0.13.0 (29 December 2026, issue #546). **The data of the generator is a model. It is not a measurement of a real swing.** A result of the bench does not prove that a detector operates on the board. Section 10 uses 19 recorded ball hits of that day.

The setting `radar_detector` of the firmware selects the detector: 0 is v0, 1 is v1 (the default). [The controller link](controller-link.md), section 12.4, gives the settings of v1. The firmware runs the two detectors through the interface of section 3 (`radar_run.c`). The bench changes no behaviour of a shot.

## 3. The interface of a detector (C)

The file `software/firmware/main/radar_detector.h` is the interface. The comment at its top gives the rules for each detector. A summary:

- A detector is a `radar_detector_t`: a name, the description of its parameters, `reset()` and `step()`.
- One call of `step()` is one block of 240 frames (5 ms at 48 kHz), with the channel Q and the channel I as 24-bit values. The blocks come in sequence.
- The complex signal is `z = Q + jI`. In the synthetic data, a reflector that comes nearer to the radar gives a positive frequency. The real module (K-LC2, rev N board) gives a **negative** frequency (measured on 27 December 2026, section 8.4). Thus a detector that uses the direction has a parameter for the sign. The default of the firmware setting `radar_direction` is -1. The default of the descriptor of v1, which the bench uses, stays 1, because it is the sign of the synthetic data.
- The parameters of a step are `threshold` and `blocks` (the firmware settings `radar_threshold` and `radar_blocks`) and a maximum of 6 extra parameters that the detector describes (name, unit, default, range).
- `warmup_blocks` of the descriptor is the number of blocks after `reset()` in which the detector cannot give a detection, because it has no noise floor yet (v0: 1; v1: 20). The first possible detection after a reset is at block `warmup_blocks` + `blocks`, counted from 1. A blanked block does not count.
- The result of a block is: `detected`, `value` (the value that the detector compares with `threshold`), `freq_hz` (the frequency with its sign, 0 if the detector measures none) and `aux` (one more value for the reports).
- The time of a detection is the end of the block that completes it. This is the time that `radar.c` gives to the shot.
- A blanked block (a flash, the start of the clocks) gives no detection, does not change a noise floor and starts the count of consecutive blocks again.
- A detector is pure code: no hardware access, no allocation, no lock, no static data that changes. The caller owns the state (`radar_det_state_t`, 8192 bytes maximum).

The file `radar_detector.c` has the list of the detectors (`radar_detector_count`, `radar_detector_get`, `radar_detector_find`) and detection v0 behind the interface (`radar_detector_v0`). The adapter of v0 does the same floating-point operations in the same sequence as `radar.c` before 0.11.0: `radar_block_stats`, `radar_det_value`, then `radar_det_step`.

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
| `blank_us` | list of [from, to] | Intervals (us) that a detector must ignore, as the flashes on the board. A block that touches such an interval is a blanked block (section 6). |
| `params` | object | The values that the generator used for this case (for example the club speed, the distance of the radar and the seed) |

Rules:

- Each number is finite. `read_set` and `write_set` refuse a set with a value that is not (NaN or infinity).
- Each case starts with noise only for 2 s or more (`motion_from_us - first_us`), so that the noise floor of a detector is stable before the first movement.
- The sign of the frequency is the sign of section 3: a reflector that comes nearer gives a positive frequency of `Q + jI`.
- The truth of a set is for the bench only. Analysis code does not read it.

## 5. The generator

The module `flopshot.radarbench.generate` makes a set (`generate_set`, `make_case`). **The data is a model. It is not a measurement.**

    uv run flopshot-radar-bench generate <folder> --seed 1

- The standard set has 201 cases: 60 `swing`, 20 `practice_swing`, 20 `address_then_swing`, 20 `noise`, 20 `waggle`, 20 `walk`, 20 `ball_place` and 21 `other`. `--count KIND=NUMBER` changes the number of a kind. With `--only`, the set has only the kinds that `--count` names (`--only` needs `--count`). The club speeds of each kind of swing fill 5 m/s to 55 m/s.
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

- `detectors` shows each detector, its defaults, its warm-up (`warmup_blocks`) and its extra parameters. The tool reads them from the C code.
- A value of `--threshold`, `--blocks` or `--param name=v1,v2` can start with a detector name and a colon. It is then for that detector only.
- `--phases N` gives N block phases with equal distances in one block. The block phase is the frame at which the first block starts. On the board it is random. The default is 1 for `replay` and 8 for `report`.
- `report --defaults-only` uses no grid: only the defaults of each detector. It does not go with `--threshold`, `--blocks` and `--param`.
- A block that touches a blank interval is a blanked block: the end of the block is at or after the start of the interval, and the start of the block is at or before the end of the interval. This is the rule of the firmware (`blank_overlaps()` in `main/blank.c`).
- Exit status: 0 normal; 2 a bad argument; 3 an input that cannot be read, no C compiler, or an error of the C code.

The inputs of `replay`:

- A set folder, or one `.npy` file (row 0 is at 0 us).
- A shot record: the data from the start of each flash to 1.5 ms after its end is blanked, also of each club flash (protocol version 8). A block has 5 ms: with club flashes 5 ms apart or less, no block between them is free, and a detector gives nothing in this time. The reference time is the microphone time, else the trigger time. The firmware blanks one interval from the first flash to 1.5 ms after the last flash: the result is different only if a complete block fits between two flashes.
- A missed-shot dump: the reference time is the last microphone event of the dump. The dump does not have the times of its flashes, thus nothing is blanked.
- A session folder: each record of it. A record with no radar data is skipped with a message.

**The limit of a shot record for v1.** A detector starts with a reset at the first block of the data. It can detect before the reference time only if the data has `warmup_blocks` + `blocks` blocks (and the block phase) before that time. v1 needs 100 ms plus `blocks` x 5 ms: 115 ms with the default. The firmware default of `radar_pre_ms` is 50 ms. Thus `replay` of a normal shot record cannot show a detection of v1 before the impact. A record for v1 needs a longer `radar_pre_ms` (the maximum is 500 ms). A missed-shot dump is long enough. When the data is too short, `replay` gives a message with the necessary time and the time in the data. Do not read "no detection" of such a record as a result of the detector. The example record has 56.4 ms before the microphone time: `replay` gives the message for v1 and not for v0. The second reviewer cut the 70 swings of seed 1 that are faster than 20 m/s to the form of that record: v1 detected before the impact in 0 of 70, v0 in 40 of 70.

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

Detector v1 (`radar_det_v1.c`; the method text is in `radar_det_v1.h`) was a candidate when this section was written. Since firmware 0.11.0 it is in the firmware build, and it is the default detector (the setting `radar_detector`).

The method, for each block of 240 frames:

1. Subtract the mean of the block from each channel. Multiply by a Hann window.
2. Add 16 zeros and calculate a 256-point FFT of `Q + jI`. One bin is 187.5 Hz (1.2 m/s along the line of sight; 161 Hz is 1 m/s).
3. Keep a noise floor for each of the 256 bins: a slow mean of the power, with a time constant of 1 s. The time constant is 10 s for all bins while the value (step 4) of one of the two sides, approaching or receding, is over the threshold. The first 20 blocks after a reset (100 ms) make only the floor.
4. The value is the sum of the power in the band `min_hz` to `max_hz` on the approaching side, divided by the sum of the floor in that band.
5. A block is "over" if the value is more than `threshold` and the band has more than `dir_ratio` times the power of the same band on the receding side.
6. `blocks` consecutive over-blocks give a detection.
7. The track rule (`track_hz`, off by default): if the peak frequency of an over-block is more than `track_hz` from the peak of the over-block before it, the count starts again with this block.

| Parameter | Default (first value) | Range | Meaning |
| --- | --- | --- | --- |
| `threshold` | 6 | - | The value of the band against its noise floor |
| `blocks` | 3 | - | Consecutive over-blocks |
| `min_hz` | 1050 Hz (firmware 0.14.0 and before: 1500 Hz) | 200 to 5000 | Low limit of the band (6.5 m/s along the line of sight; 1500 Hz: 9.3 m/s). The results of sections 5 to 10 are for 1500 Hz, if they give no other value |
| `max_hz` | 10 000 Hz | 1000 to 23 800 | High limit of the band (62 m/s) |
| `dir_ratio` | 2 | 0 to 100 | The approaching band against the receding band |
| `direction` | 1 | -1 to 1 | The sign of an approaching reflector. 0.5 or more: positive. -0.5 or less: negative. Between them (0): the side with the larger value, with no comparison (`dir_ratio` has no effect) |
| `track_hz` | 0 (off) | 0 to 10 000 | The track rule |

`freq_hz` of a block is the centre of the bin with the largest power above its floor, with its sign. `aux` is the direction ratio in dB. The state has 5072 bytes. One step took 1.9 us on a computer (v0: 0.3 us). An estimate for the ESP32-S3, not a measurement, is 0.25 ms to 0.4 ms for each 5 ms block.

Properties of v1 that a user must know (the numbers are from the reviewer of the C code, with tones in noise of sigma 900 counts, not from the generator):

- **A movement in the warm-up makes v1 insensitive for some seconds.** The first 20 blocks after a reset go into the floor with no check of their power. A tone of 4000 Hz in the warm-up, then noise, then a tone of 5000 counts: after 20 000 counts in the warm-up, the value of the later tone is 0.07 at 0 s, 1.84 at 2 s and 11.7 at 4 s, and the first detection is possible from 4 s. After 50 000 counts it is possible from 6 s, and after 2000 counts from 1 s. The main session measured the case of 20 000 counts again: no detection at 0.2 s, 1 s and 2 s, a detection at 4 s. With no tone in the warm-up, it found a detection at each time.
- **`min_hz` is not a sharp limit.** The Hann window puts a part of a slower strong reflector into the band. The table has the smallest amplitude of a constant tone that gives a detection with the defaults (`min_hz` 1500 Hz):

  | Frequency of the tone | Smallest amplitude (counts) |
  | --- | --- |
  | 1400 Hz | 1846 |
  | 1300 Hz | 3228 |
  | 1200 Hz | 9876 |
  | 1000 Hz | 60 763 |
  | 800 Hz | approximately 179 000 |

  For comparison, the largest sample in a small set of the generator was 66 344 counts for `walk` and 127 728 counts for `ball_place`. The real limit for a strong reflector is approximately 300 Hz below `min_hz`. The decision between 1500 Hz and 1000 Hz (section 8.3) must include this.
- **`direction` 0 and a permanent rise of the noise.** With `direction` 0, a permanent rise of the noise (3 to 1000 times) gives a series of detections (26 to 112) that ends after approximately 2 s; with `direction` 1 or -1 it gives none.

### 8.3 Comparison of v0 and v1 on the standard set

The folders [v0-v1-seed1](radar-detector-bench/v0-v1-seed1) (the two detectors with the grid of thresholds and block counts), [v0-v1-seed2-defaults](radar-detector-bench/v0-v1-seed2-defaults), [v1-min-hz-seed1](radar-detector-bench/v1-min-hz-seed1) and [v1-min-hz-seed2](radar-detector-bench/v1-min-hz-seed2) (the sweep of `min_hz` with the track rule off and at 800 Hz) have the reports. The file `report.json` of these runs is not in the repository: the command of each report makes it again.

    uv run flopshot-radar-bench report <set> --detector v0 --detector v1 --group-by club_speed_mps --bins 10,15,20,30,40 --out <folder> --csv
    uv run flopshot-radar-bench report <set> --detector v0 --detector v1 --defaults-only --group-by club_speed_mps --bins 10,15,20,30,40 --out <folder> --csv
    uv run flopshot-radar-bench report <set> --detector v1 --threshold 6 --blocks 3 --param min_hz=500,750,1000,1250,1500,1750,2000 --param track_hz=0,800 --group-by club_speed_mps --bins 10,15,20,30,40 --out <folder> --csv

The first command made the report of seed 1. The second command, with `--defaults-only`, made the report of seed 2. The third command made the two sweeps. After the review, the C code got the field `warmup_blocks`, the edge rule of the blank intervals and corrected texts. Thus the SHA-256 of the C sources in the stored reports is that of the code before these corrections. The corrections change no result: the fix agent made the set of seed 1 again, and the default rows of `grid.csv` are the same.

The defaults of each detector, 800 swing runs and 101 cases that are not a swing for each seed. The defaults of v1 were selected with seed 1. Seed 2 is a check.

| Seed | Detector | in_time | late | early | false | after_impact | missed | Other cases with a detection |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | v0 | 4 | 0 | 1 | 757 | 27 | 11 | 57 of 101 |
| 1 | v1 | 159 | 24 | 496 | 0 | 9 | 112 | 0 of 101 |
| 2 | v0 | 0 | 0 | 0 | 699 | 64 | 37 | 61 of 101 |
| 2 | v1 | 93 | 35 | 534 | 0 | 14 | 124 | 0 of 101 |

- **v1 separates a swing from the other movements in this model.** No swing run has a detection before the downswing, and no case that is not a swing has a detection (`waggle`, `walk`, `ball_place`, `other`, `noise`: 0 of 20 or 21 each).
- **The result "0 of 101" follows from the ranges of the generator.** The band of v1 starts at 1500 Hz (9.3 m/s). The fastest reflector of a movement that is not a swing is at approximately 900 Hz (5.6 m/s, a foot in `walk`, seed 2); the other kinds have 550 Hz or less (measured by the second reviewer). A faster movement gives detections. The second reviewer made 20 `waggle` cases for each largest speed. The table has the cases with a detection:

  | Largest waggle speed | `min_hz` 1000 | `min_hz` 1500 |
  | --- | --- | --- |
  | 5 m/s | 0 of 20 | 0 of 20 |
  | 6 m/s | 1 of 20 | 0 of 20 |
  | 7 m/s | 5 of 20 | 0 of 20 |
  | 8 m/s | 11 of 20 | 0 of 20 |
  | 9 m/s | 14 of 20 | 0 of 20 |
  | 10 m/s | 14 of 20 | 6 of 20 |
  | 12 m/s | 17 of 20 | 13 of 20 |

  The main session measured 4 rows again with other seeds and got the same numbers: 5 m/s 0 / 0, 8 m/s 11 / 0, 10 m/s 14 / 6, 12 m/s 17 / 13. Thus the margin of 1000 Hz against a fast waggle is much smaller than the margin of 1500 Hz. No measurement gives the speed of a real waggle.
- **v1 does not give the time of the impact.** 62 % to 67 % of the swing runs are `early` (more than 12 ms before the impact) and 12 % to 20 % are `in_time` on the seeds 1 and 2 (9 % to 20 % on six seeds, see below). The median lead is 24 ms (seed 1) and 29 ms (seed 2); the largest lead is 107 ms and 120 ms. The lead is smaller for a faster club: on seed 1 the median is 58 ms for 10 m/s to 15 m/s and 10 ms for 40 m/s or more. A flash sequence of approximately 12 ms that starts at the detection does not include the impact of an `early` run. The use of v1 as the start of a shot needs a decision on this (for example a longer flash sequence, or a different source for the time of the flashes). This is out of the scope of issue #413.
- **Slow swings.** With `min_hz` 1500 Hz, v1 finds no swing with a club speed of less than 10 m/s (80 of 80 runs `missed` on seed 1) and 70 % of the runs of 10 m/s to 15 m/s.
- **Other causes of `missed`.** A radar far to the side with a weak club signal is also a cause. On seed 2, 28 of the 124 `missed` runs have a club speed of 20 m/s or more. All five of these cases have the radar at 1.2 m or more to the side and a `club_snr_db` of 5.2 dB or less. With the radar at 1.25 m or more, 71 of 208 runs of seed 2 are `missed` (measured by the second reviewer).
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

  The rule for the default (first no detection in the other cases, then the most `in_time` runs) gives 1500 Hz on seed 1. Seed 2 does not confirm the advantage of 1500 Hz against 1000 Hz: 1000 Hz also has no wrong detection and has 33 fewer `missed` runs. The owner decided on 30 December 2026 for a lower value (issue #625): the default is 1050 Hz from firmware 0.15.0 (section 11.6).
- **The differences between the seeds are larger than the differences between the points.** The second reviewer measured the 100 swings of six seeds (defaults of v1, only `min_hz` changed; `in_time` / `missed`, 800 runs for each seed):

  | Seed | 1500 Hz | 1000 Hz |
  | --- | --- | --- |
  | 1 | 159 / 112 | 140 / 71 |
  | 2 | 93 / 124 | 95 / 91 |
  | 3 | 98 / 136 | 99 / 65 |
  | 4 | 90 / 121 | 85 / 88 |
  | 5 | 73 / 143 | 72 / 88 |
  | 6 | 123 / 133 | 111 / 80 |
  | All (4800 runs) | 636 (13.3 %) / 769 (16.0 %) | 602 (12.5 %) / 483 (10.1 %) |

  Seed 1 is the best seed, and the default was selected with it. Six seeds give 9 % to 20 % `in_time`. The 8 phases of one case are not independent: in 78 of 100 swings (seed 1) and 80 of 100 swings (seed 2), all 8 phases have the same class. Thus the sample is approximately 100 swings for each seed, not 800. The advantage of 1500 Hz in `in_time` is almost zero, and its cost is approximately 6 % more `missed` runs. Its real advantage is the margin against faster movements that are not a swing (the table of the waggle speeds).
- **The track rule** has no advantage on this data: with the rule off there is no false detection to remove. With `track_hz` 800 the `late` and `after_impact` runs decrease (seed 1: 24 to 8 and 9 to 0), but the `missed` runs increase (112 to 158), because the frequency of an accelerating club changes from block to block.
- **The direction.** The build agent of v1 measured: with `direction` -1 on this data (the wrong sign), v1 gives no detection before the impact in the downswing. The second reviewer measured that 27 of the 800 runs of each of the seeds 1 and 2 are then `false`: v1 detects the backswing. `direction` 0 also gives 27 `false` runs for each of these seeds. The sign of the real module was measured after this comparison: the rev N board needs `direction` -1 (issue #413). The default of v1 is 1, the sign of the model data.
- **The best point of the grid** for v1 on seed 1 is threshold 30 with 1 block (217 runs `in_time`, 154 `missed`, 0 of 101 other cases). It comes from the amplitudes of the model, which are first values. It is not a recommendation.

### 8.4 First real swings, 27 December 2026

The source is the comments of 27 December 2026 on issue #413. The board was revision N. All swings were short wedge swings of one person with one club in one position. The first microphone edge is not the exact time of the impact: in some shots it was approximately 15 ms early.

**Recorded data** (firmware 0.9.0, the microphone started the shots). The replay used a Python copy of the method of v1, not the C code, with the defaults of v1 and `direction` -1.

- A club that comes nearer gives a negative frequency with `z = Q + jI`.
- v0 detected 1206 ms before the impact on the first hit (threshold 6, 3 blocks). This is the backswing or the movement before it.
- v1 detected 55 ms to 87 ms before the first microphone edge in the 12 hits with complete data. In the first 6 of these hits, it gave no earlier detection.

**Live test with `direction` 1** (bench build 0.9.99): 8 shots, and no shot had pictures of the impact. The detector started on the club that moved away, or after the impact.

**Live test with `direction` -1** (bench build 0.9.98): v1 detected 8 of 8 swings. For the 7 swings with a ball, the detection came 47 ms to 106 ms before the first microphone edge. The 106 ms were a swing that was slow on purpose. In 6 of these 7 shots, the two cameras recorded the club before the impact and the ball after it. A period of approximately 40 s with walking and club waggle gave no detection.

These numbers do not show that the target of no detection in 20 of 20 other movements is reached.

## 9. Not done

- There is no radar data of a full swing, of a different club or of a different person. The thresholds from such swings are a later task.
- The test with 20 movements that are not a swing was not done.
- The time of a step of v1 on the ESP32-S3 was measured one time, with one board ([the firmware README](../firmware/README.md), section "The club detector").
- The recorded swings are not a bench set in the repository, and the C code did not replay them.

## 10. The club speed after a detection

Issue #286. The files `software/firmware/main/radar_speed.h` and `radar_speed.c` are pure code. Since firmware 0.13.0, the firmware uses them with the setting `club_auto` 1 ([controller link](controller-link.md), section 14). The default is 0. It ran on the revision N board on 29 December 2026: 13 chip shots with `club_auto` 1 (issue #546, section 10.4). All values are first values.

### 10.1 Method

- Input: the power spectrum `P` and the noise floor `F` of each 5 ms block after the detection, as detector v1 makes them (256 bins of 187.5 Hz), and the direction. -1 is the measured case of the rev N board: a club that comes nearer gives a negative frequency of `Q + jI`.
- Start: **only the first detection of a swing starts a measurement** (`radar_speed_start()`). The caller ignores the later detections of the same swing until the shot ends. Detector v1 sets its count to 0 after a detection, thus it detects again each 15 ms in the same swing: 4 to 6 detections for each of the 19 hits of 10.2. The window needs 30 ms. With a new start at each detection, the value comes 75 ms to 105 ms after the first detection, and the impact is at 53 ms to 101 ms (numbers of the review of pull request #508). A host test shows this with 4 detections: 30 ms with the rule, 75 ms without it.
- Window: the blocks that are complete between 10 ms and 30 ms after the detection (4 blocks). The time of the detection is the end of the block that completes it.
- Speed: the mean of the speed over the bins from 4 m/s to 60 m/s of the approaching side, weighted with `P - F`. 161 Hz is 1 m/s along the line of sight. The bins in the band have their centres from 4.7 m/s to 59.4 m/s.
- No value: fewer than 2 blocks that are not blanked, power of 3 times the floor or less, a direction of 0, a window that is not complete, or a result in the first or the last bin of the band.
- The rule of the first and the last bin: a strong signal outside the band has a part of its power in the bins at the edge of the band. Without the rule, a tone of 3.0 m/s gives 4.67 m/s and a tone of 61 m/s gives 59.4 m/s. A result less than half a bin from the centre of the first or the last bin thus gives no value: the possible results are 5.24 m/s to 58.8 m/s. The rule does not stop each signal: a tone outside the band that is approximately 60 dB or more above the floor of one bin can also have sufficient power in the bins after the first one (synthetic data, Python copy).
- Time from the detection to the impact: `t_ms = 7 + 676 / speed`. No value for a speed out of 4 m/s to 60 m/s, or for a time out of 30 ms to 180 ms. The speed is known 30 ms after the detection, thus a shorter time is in the past. **A speed of more than 29.4 m/s thus gives no time.**

The table of the flash periods is for the speed of the club **at the impact**:

| Club speed at the impact | Ball flashes | Club period |
| --- | --- | --- |
| Below 8 m/s | 8, 8500 us apart | 5000 us |
| 8 m/s to 10 m/s | 7, 4400 us apart | 5000 us |
| 10 m/s to 25 m/s | 8, 3500 us apart | 3500 us |
| 25 m/s to 30 m/s | 8, 2000 us apart | 1750 us |
| 30 m/s to 60 m/s | 8, 1500 us apart | 1500 us |

This is the table of firmware 0.16.0. The last row is for a full swing (issue #690): a ball of 45 m/s moves 68 mm in 1500 us, and its 8 images are in 0.47 m. 1500 us is the limit of the owner (issue #643). The strobe rules permit it: rule R3 needs 412 us with a width of 12 us, and rule R15 permits 32 flashes in 500 ms. Firmware 0.15.1 had the same rows with 2000 us from 25 m/s. The ball columns are a decision of the owner (issue #643); the reason is below. Firmware 0.13.0 to 0.15.0 had `opt1-t3x4` of the [flash pattern study](vision-flash-pattern-study.md) (synthetic images): below 12 m/s 8 x 8500 us, 12 m/s to 25 m/s 7 x 4400 us, 25 m/s or more 8 x 1750 us. The bench results of this document are from before 0.15.1. No study gives the club periods: the bench of 27 December 2026 used 3500 us, and with this table the club moves 88 mm or less between two flashes up to 50 m/s. With no speed, or with a count or a width that does not obey the strobe limits, the function gives no row: the caller uses its settings, never the slowest row. With a club flash count of 0 (no club flashes) the function does not check the club flashes and gives the row for the ball flashes.

**The reason for 3500 us (31 December 2026, issue #643).** An agent made synthetic shots and gave each one to the new flight fit (issue #627) with different periods. "Good" is an error of 3 % of the speed, 1 degree of the VLA and 2 degrees of the HLA or less:

| Period | Shots with a bounce on the mat: good | Of these shots: a speed below 70 % of the true speed | Shots without a bounce: good |
| --- | --- | --- | --- |
| 2000 us | 7 of 46 | 5 | 221 of 234 |
| 2800 us | 31 of 46 | 2 | 231 of 234 |
| 3500 us | 44 of 46 | 0 | 233 of 234 |
| 4400 us (7 flashes) | 44 of 46 | 0 | 231 of 234 |

- At 2000 us, few images of a slow ball remain after its bounce. The overlap of the images of a ball without a bounce is not a large problem for the new fit.
- **The limits.** These are synthetic shots with a simple model of the bounce. No real record has 3500 us. A bench session must compare chips with a bounce at 2000, 3500 and 4400 us ([bench test checklist](../../docs/bench-test-checklist.md)). In the last row (25 m/s or more, 2000 us), a ball that bounces keeps this risk.
- **The rows that real shots get.** A calculation with the C code of 0.15.1 (the radar curve, `radar_min_hz` 1050, `impact_offset_mm` 50, `impact_margin_us` 5000) on 53 recorded shots of 30 December 2026: 46 get 3500 us, 4 get 4400 us, 2 get 2000 us and 1 gets 8500 us. Thus these shots say almost nothing about the row of 8500 us.

**The exposure.** The row 8 x 8500 us has 59.5 ms between its first and its last flash. It needs a camera exposure of 2^-4 s, 4 times the ambient light of today (2^-6 s). The app sets the exposure before the shot, thus the longest row that the firmware can select sets the exposure for each shot.

### 10.2 Result on 19 recorded ball hits

The data: missed-shot dumps of the rev N board, 27 December 2026, one person, short swings. The recordings are not in the repository. Detector v1 with threshold 6, 3 blocks, `min_hz` 1500, `direction` -1; the first detection of each dump.

**The selection of the hits.** There are 23 dumps of the series `wedge`, `six`, `rad` and `neg`. A dump is in the table if its radar data is complete, v1 has a detection and the microphone has an edge. 4 dumps are not in the table: `rad_2`, `rad_3` and `neg_2` have detections of v1 but no microphone edge, thus they have no real time; the radar data of `six_6` is not complete.

**The numbers come from a copy of the C code in Python** (`software/firmware/test/radar_speed_replay.py`), because the computer with the recordings has no C compiler. A host test compares the C code with values of the copy on synthetic data: the speed, and the first detection of v1 with its value.

"Real" is the time from the detection to the first microphone edge. This is not an exact impact time. "Error" is the predicted time minus the real time, with a = 7 and b = 676. "Leave one out" uses a and b from the other 18 hits.

| Hit | Detection in the dump (ms) | Speed (m/s) | Predicted (ms) | Real (ms) | Error (ms) | Leave one out (ms) |
| --- | --- | --- | --- | --- | --- | --- |
| wedge_1 | 1900 | 9.8 | 75.8 | 86.5 | -10.7 | -8.5 |
| six_1 | 2020 | 12.7 | 60.0 | 57.4 | +2.7 | +4.1 |
| six_2 | 1955 | 9.3 | 79.5 | 75.2 | +4.2 | +9.5 |
| six_3 | 2025 | 12.7 | 60.4 | 65.6 | -5.2 | -4.2 |
| six_4 | 1990 | 12.8 | 59.8 | 64.0 | -4.2 | -3.2 |
| six_5 | 2005 | 13.0 | 58.9 | 64.6 | -5.7 | -5.0 |
| rad_4 | 2605 | 9.3 | 80.0 | 86.9 | -6.9 | -3.8 |
| rad_5 | 2705 | 11.7 | 64.8 | 63.8 | +1.0 | +2.9 |
| rad_6 | 1875 | 13.2 | 58.0 | 59.1 | -1.1 | -0.2 |
| rad_7 | 1895 | 12.7 | 60.2 | 58.0 | +2.3 | +3.7 |
| rad_8 | 1870 | 14.2 | 54.7 | 54.9 | -0.2 | +0.3 |
| rad_9 | 1920 | 13.0 | 59.1 | 60.5 | -1.4 | -0.3 |
| neg_3 | 1990 | 13.2 | 58.1 | 57.2 | +0.9 | +1.9 |
| neg_4 | 1915 | 12.8 | 59.6 | 63.5 | -3.9 | -3.0 |
| neg_5 | 1985 | 13.2 | 58.0 | 55.9 | +2.1 | +3.2 |
| neg_6 | 1980 | 12.9 | 59.5 | 52.9 | +6.6 | +8.2 |
| neg_7 | 1970 | 7.7 | 95.4 | 101.3 | -5.9 | -0.4 |
| neg_8 | 1975 | 14.4 | 54.0 | 58.9 | -4.9 | -5.0 |
| neg_9 | 1975 | 12.7 | 60.1 | 61.9 | -1.8 | -0.7 |

| Error | 1 block phase (19 rows) | 8 block phases (152 rows) |
| --- | --- | --- |
| a = 7, b = 676: rms / largest | 4.6 ms / 10.7 ms | 5.7 ms / 17.2 ms |
| Leave one hit out: rms / largest | 4.5 ms / 9.5 ms | 5.2 ms / 20.7 ms |
| Leave one hit out: more than 10 ms | 0 of 19 | 9 of 152 |
| No model, the mean time: rms / largest | 12.5 ms / 35.6 ms | 13.6 ms / 39.7 ms |

The correlation of the speed with the real time is -0.93. **Use the column with 8 block phases.** The block phase (the sample at which the first block starts) is random on the board, and the phase of the first column is a good one. The 8 phases of one hit are not independent: the sample is 19 hits. With another phase the first detection of one hit came 24 ms earlier, and its error was 21 ms.

**The origin of a = 7 and b = 676.** These values are not the fit of the method of 10.1. They come from the first analysis in #504 (an 8192-point FFT over one piece of 20 ms). The fit of the method that is in the code, on the same hits, is a = 1.3 and b = 764 (1 block phase), or a = -3.8 and b = 826 (8 block phases). The constants in the code did not change: they are first values, and new values need more data and a decision of the owner.

- **The bias.** With 7 / 676 the prediction is too early: the mean error is -1.4 ms to -2.7 ms in each of the 8 block phases.
- The range of the fit is large. A bootstrap of the review (pull request #508) gives 95 % ranges of -14 to 19 for a and 522 to 951 for b.
- The difference between the values is small at normal speeds and large for a slow swing:

| Speed | 7 / 676 | 1.3 / 764 | -3.8 / 826 |
| --- | --- | --- | --- |
| 4.7 m/s | 151 ms | 164 ms | 172 ms |
| 7.7 m/s | 95 ms | 101 ms | 103 ms |
| 25 m/s | 34 ms | 32 ms | 29 ms |

The first row shows only the formula: a speed of 4.7 m/s is in the first bin of the band and gives no value.

**What the result proves: the model separates slow swings from normal swings.** Most of the improvement against "no model" comes from the 4 slower swings (`wedge_1`, `six_2`, `rad_4`, `neg_7`). The other 15 hits are between 11.7 m/s and 14.4 m/s. For them, the leave-one-out rms is 3.7 ms with the model and 4.0 ms with only their mean time (1 block phase), and the correlation is -0.46, not -0.93. The data does not prove that the model is better than a constant time for swings of almost the same speed.

The numbers of the last two parts come from the review of pull request #508. The correction of the pull request measured them again with the recordings, but not the bootstrap. The "no model" rows of the table above use the mean of all hits. A strict leave-one-out gives 13.2 ms, not 12.5 ms (1 block phase).

### 10.3 Comparison of methods

- **The noise floor.** On the 19 hits the subtraction changes nothing (leave-one-out rms 4.5 ms and 5.2 ms with it and without it): the power in the window was 115 to 840 times the floor. The subtraction is for a weak signal. Host test with synthetic noise, a peak at 10.5 m/s and a total power of approximately 5 times the floor, 200 cases: mean 10.48 m/s with the subtraction, 14.65 m/s without it.
- **The window.** Leave-one-out rms with 1 phase / mean of the rms of 8 phases, a and b made again for each window:

| Window after the detection | 1 phase (ms) | 8 phases (ms) |
| --- | --- | --- |
| 0 to 20 ms | 10.1 | 10.0 |
| 5 to 25 ms | 6.8 | 7.0 |
| **10 to 30 ms** | 4.5 | 5.4 |
| 15 to 30 ms | 4.8 | 6.0 |
| 20 to 40 ms | 6.0 | 7.0 |
| 0 to 30 ms | 5.0 | 5.6 |

`radar_speed_replay.py` does not print the column "8 phases" of this table. With `--phases 8` it gives the rms of all 152 rows with one fit for all phases (5.2 ms for 10 to 30 ms, the number in 10.2). The table has the mean of the 8 rms values with one fit for each phase (5.4 ms). To make the column again, use the script with one phase at a time: this needs a change of the script.

**The window was selected on the same 19 hits that measure it.** The main session compared several windows and selected the best one, and this comparison also uses the same data. A new data set can give a larger error.

### 10.4 Limits

- **The start.** The caller must start a measurement only at the first detection of a swing and must ignore the later detections until the shot ends (10.1). The code of `radar_speed.c` cannot know this: it is a task of the caller. In firmware 0.13.0 the reader task does it (`radar_measure_start()` in `radar_run.c`): only the detection that starts a shot starts a measurement.
- One person, one club, one position of the radar, one very slow swing (7.7 m/s) and no full swing. The other speeds are 9.3 m/s to 14.4 m/s. Out of this range the time model is an extrapolation.
- **The value is not the club speed at the impact.** In the recordings the radar speed increases to 10 m/s to 15 m/s (in `neg_7` only to 8.4 m/s or less, measured by the review) and then decreases before the impact, although the bench measured balls of up to 25 m/s to 29 m/s (rough values, #286). A probable cause is the angle between the path of the club and the line of sight of the radar. This was not measured. Thus the radar speed must not go directly into the table of 10.1: it would select a step that is too slow. A relation between the two speeds is necessary first.
- **The relation of firmware 0.13.0 is a rough first value: club speed at the impact = 1.7 x radar speed** (`RADAR_CLUB_RATIO`). It comes from rough numbers, not from a measurement: 13 m/s on the radar for the normal swings, balls of 25 m/s to 29 m/s, and a ball speed of 1.2 to 1.3 times the club speed (an assumption for a wedge). This gives 19 m/s to 24 m/s for the club, or 1.5 to 1.9 times the radar speed. With 1.7, the 19 hits of 10.2 (7.7 m/s to 14.4 m/s) are 13.1 m/s to 24.5 m/s at the impact. They all select the row of 3500 us of firmware 0.15.1 (the row of 4400 us with 0.13.0 to 0.15.0). The limits of the rows of 0.15.1 are 4.7 m/s, 5.9 m/s and 14.7 m/s on the radar (0.13.0 to 0.15.0: 7.1 m/s and 14.7 m/s), so the hit with 14.4 m/s is near a limit. Only the table uses the factor. The time to the impact uses the radar speed, because the model of 10.1 was made with it.
- **The relation of firmware 0.16.0 is 1.53 x radar speed.** The recorded chips gave it, with a standard deviation of 9 % (issue #690). The limits of the rows are 5.2, 6.5, 16.3 and 19.6 m/s on the radar. A chip with a ball of 25 m/s has a club of approximately 20 m/s and 13 m/s on the radar: it is far from the row of 1500 us. **Nobody measured the relation for a full swing, and it is not a constant.** In the model of a reviewer (section 11.7), more of the club speed points at the radar in a full downswing: the ratio is 1.57 for a wedge, 1.46 for an iron and 1.41 for a driver (1.44, 1.37 and 1.27 for the club head alone).
- **Fast swings.** The model gives no valid time above 29.4 m/s on the radar (less than 30 ms). The firmware then uses the settings. The impact of such a swing can come before the speed is known.
- The noise floor and the detection of v1 must come from the same blocks. Since firmware 0.11.0, `radar_v1_power()` gives `P` of the last block of v1. Since firmware 0.13.0, `radar_v1_floor()` gives `F`.
- A flash in the window blanks its blocks. Thus the first club flash must come 30 ms or more after the detection, or the value has fewer blocks. In the recordings the first flash was after the window for the detection of the first column.
- **The first real shots (issue #546, 29 December 2026).** Firmware 0.13.0, `club_auto` 1, 13 chip shots. The controller gave a radar speed for each shot (8.8 m/s to 13.8 m/s). The prediction started the ball flashes in 9 of the 13 shots. For the 12 shots with a microphone edge, the edge came from 2.3 ms before to 30.2 ms after the predicted impact (median 5.4 ms after it). The error has no clear relation to the radar speed, thus a different constant does not remove the spread. The pictures of two of these shots show that most ball flashes came before the impact. The microphone edge is possibly not the impact in each shot (open in issue #546).
- The time of this calculation on the controller is not measured.

## 11. The pass time from the radar curve

The design is [the prediction of the impact](radar-impact-prediction.md) (issue #546). The code is `radar_curve.h` and `radar_curve.c`; the comment at the top of `radar_curve.h` gives the method and each value. The firmware uses it with `club_auto` 2 (`radar_predict_block()` in `radar_run.c`). **On a controller, the time of the steps was measured for firmware 0.14.0 (section 11.4).** All other results of this section are calculations on session records. Sections 11.2 and 11.3 are for the table of 0.14.0 (35 shots, 13 reference speeds). Section 11.6 is for the present table (0.15.0, issue #625).

### 11.1 Tools

| File in `software/firmware/test` | Function |
| --- | --- |
| `radar_curve_table.py` | Makes `main/radar_curve_table.h`, the mean curve, from session records. It also finds the reference of the pass, the **zero**: the time when the balance of the approaching and the receding power changes its sign, with windows of 10 ms around each time. The zero uses samples after the pass, thus it is not possible in real time. |
| `radar_curve_replay.py` | Compiles the C code and runs it on the records of a session. It compares the estimates with the zero, with the microphone edge and with firmware 0.13.0. |
| `radar_curve_replay.c` | The C part of the replay. |
| `radar_fast_replay.py` | Plays the recorded swings faster (`--factor`), also for another place of the ball (`--place-mm`), and gives the start of the ball flashes with the C code of the detector, of the fit and of the shot plan (section 11.7). |

```
python radar_curve_table.py --out ../main/radar_curve_table.h <session> [...]
python radar_curve_replay.py --each --test <session> [...] --train <session> [...]
python radar_curve_replay.py --each --test <session>
```

- With `--train`, the replay makes a table of these sessions for each session under test, and the session under test is never in its own table. Without it, the replay uses the table of the repository. A result on a session that is in the table is too good: do not use it.
- The detection is that of the record. The blocks have the same phase as on the controller. `--shift N` moves the blocks and the detection by N samples.
- `--min-hz H` (the two tools): the tool runs the C code of the detector at `radar_min_hz` H on the recorded data, and uses the detection that it gives in place of that of the record. It needs records with `radar_pre_ms` 300 or more; from the others it uses the detection of the record. Shots that the microphone started, with no detection in the record, are then also usable.
- `--offset-mm MM [...]`: the distance for the line "impact in use at the start of the ball flashes", one value or one for each session under test. This line uses the rules of the firmware: the estimate that is in use when an accepted edge comes or when the predicted start comes. The predicted start is the predicted impact plus the margin.
- `--margin-us US`: `impact_margin_us` for this line and for the line "no edge" (default 5000). The line "no edge" is for a microphone that gives no edge: the start of the ball flashes, minus the margin, minus the true edge. An estimate that comes in the margin still moves this start, and if it moves the start into the past, the flashes start at once.
- The C part knows only the flashes that started before the end of a block, as the controller.
- The table in the repository comes from 71 shots of six sessions, made with `--min-hz 1050`: 29 December (13), 30 December morning (7), and four sessions of 30 December evening (17, 10, 10 and 16). Of these 73 usable records, the tool used 71. It contains only the mean of them. The recordings are not in the repository.

### 11.2 Result of the C code

Notice = the predicted pass minus the time of the end of the block, at the first estimate where it is 16 ms (or 8 ms) or less. The unit was at its normal position in the first three sessions. For each of them, the table comes from the other two. The error is the estimate minus the zero, in ms: mean, standard deviation (SD), largest.

| Session | Shots | 16 ms of notice | 8 ms of notice | Firmware 0.13.0 |
| --- | --- | --- | --- | --- |
| 29 December | 13 | -2.3, SD 3.2, 6.1 | -2.0, SD 2.3, 5.0 | -10.8, SD 9.9, 29.7 |
| 30 December, morning | 7 | -0.8, SD 2.2, 3.6 | -0.8, SD 1.4, 2.2 | -2.4, SD 5.7, 14.4 |
| 30 December, evening | 15 | -0.1, SD 3.9, 11.1 | +0.1, SD 3.6, 11.1 | +0.6, SD 4.6, 10.1 |
| **The three together** | 35 | **-1.1, SD 3.4, 11.1** | **-0.8, SD 2.9, 11.1** | -4.2, SD 8.8, 29.7 |
| Unit moved, 30 December (unseen) | 9 | +3.2, SD 2.2, 5.8 | +1.6, SD 1.6, 4.3 | +6.5, SD 6.7, 17.4 |

The last session had no part in a selection of a value, and the code ran on it with the table of the repository. One of its 10 shots has no zero.

The impact against the microphone edge: impact = pass + distance / speed, and the distance is the median of the OTHER shots of the same session, as the app learns it (the design, section 5). RMS error in ms:

| Session | Shots with an edge | 16 ms of notice | 8 ms of notice | Firmware 0.13.0 |
| --- | --- | --- | --- | --- |
| 29 December | 12 | 7.2 | 5.9 | 13.6 |
| 30 December, morning | 7 | 4.5 | 3.6 | 9.9 |
| 30 December, evening | 11 | 2.9 | 2.2 | 5.3 |
| Unit moved (unseen) | 10 | 4.9 | 3.9 | 9.1 |

- The microphone is not a perfect reference. On 29 December, 4 of the 12 edges came 5.6 ms to 15.0 ms BEFORE the zero, where the other 8 came 0.5 ms to 6.1 ms after it. These 4 edges are probably false. In the session with the moved unit, the edge of shot 8 is probably false. All these shots are in the numbers.
- **The notice is a prediction, not a guarantee.** If the estimate is too late, less time is left. At 16 ms of notice, the smallest time left up to the zero was 5.6 ms; at 8 ms it was 0.6 ms, and -0.9 ms in the unseen session.
- **The first estimate** came 10 ms after the detection in 33 of the 35 shots, and after 25 ms and 30 ms in the other two. This is 31 ms to 92 ms before the zero (median 58 ms). From a median of 43 ms before the zero, all later estimates were 5 ms or less from it. But in 5 of the 35 shots this was only true in the last 12 ms before the zero.
- The estimate after the pass (the last one) is not better in each session: the mean error was +3.2 ms on 30 December evening and +2.8 ms in the unseen session. Thus the app does not learn the offset distance from the last estimate. The firmware freezes the estimate when the ball flashes start, and the record has this one ([the design](radar-impact-prediction.md), section 4).
- Noise only: 40 synthetic runs gave no estimate; the score was 0 or less. `RC_MIN_SCORE` is 0.45. The recorded shots had a score of 0.61 to 0.76 at 16 ms of notice.

### 11.3 Selection of the values

All comparisons used the three sessions at the normal position, with the session under test not in the table. The SD of the error at 16 ms / 8 ms of notice, for four phases of the steps, from a Python model of the method:

| Version | SD (ms) |
| --- | --- |
| 71 bands of 0.75 m/s, 13 speeds, full table | 3.3 / 3.0 |
| 36 bands of 1.5 m/s, 6 speeds, full table (the first plan) | 4.4 / 3.6 |
| 72 bands with the same speeds on the two sides, 13 speeds, 12 numbers for each row, pass times in steps of 2 ms | 3.5 / 3.0 |
| The same, with the exponent 1.25 for the time scale | 3.3 / 2.9 |
| The same, 10 numbers for each row (**in the firmware**) | 3.3 / 2.8 |
| 71 bands, 13 speeds, full table, with no slices before the detection | 5.7 / 3.0 |

**The error and the speed.** With a time scale of 1 / speed, the estimates were too early for slow swings. The C code, 35 shots x 4 block phases:

| Time scale | Error against speed at 16 ms (in each session) | At 8 ms | Mean error of the slowest / middle / fastest third at 16 ms |
| --- | --- | --- | --- |
| (12 / speed)^1.00 | +0.72 (+0.52) ms for each m/s | +0.62 (+0.50) | -2.0 / -0.3 / -0.1 ms |
| (12 / speed)^1.25 | +0.13 (+0.07) | +0.33 (+0.25) | -1.1 / -0.5 / -1.3 ms |

Exponents of 1.5 and more made the opposite error. The exponent was selected on these shots; the speeds were 8.8 m/s to 15.3 m/s. A correction that is a straight line of the speed gave no better result.

### 11.4 Time on the controller

**This measurement is for firmware 0.14.0, with 13 reference speeds x 58 pass times. The present 16 x 68 is not measured: see the end of section 11.6.**

**Measured** on 30 December 2026: a rev N board, the joined firmware 0.14.0 (before the corrections of the review), 240 MHz, `-O2`. The times are for one block of 5 ms.

| State | Time of a step |
| --- | --- |
| Detector only (no `club_auto` 2) | 305 us mean, 528 us longest |
| Detector and curve, strobe disarmed | 1165 us longest |
| Detector and curve, armed, after detections that noise started | 2244 us longest |

- The longest step is below the target of 2.5 ms.
- 0 of 19399 blocks were dropped.
- 2888 bytes of the stack of the reader task were never used. 194 kB of the internal RAM are free.
- **Not measured:** a real swing, and a `dump` at the same time.

**Estimate, made before the measurement.** It comes from the machine code of `radar_curve.c` (xtensa-esp32s3-elf-gcc, `-O2`), with the cycles counted by hand, for a block of 5 ms with two steps, at 240 MHz:

| Part | Cycles | Notes |
| --- | --- | --- |
| Input, low-pass filter | 37 000 | +33 000 while a flash is in the last two blocks |
| 72 bands, 2 slices | 86 000 | the two sides and the two halves of the window share the products: 9360 products for a slice in place of 138 000 |
| Logarithm, 10 numbers | 22 000 | |
| 754 hypotheses, 2 steps | 118 000 | only during the comparison |
| 3 slices of the history | 147 000 | only in the first two blocks after the detection |

Thus approximately 0.6 ms for each block with no swing, 1.1 ms during the comparison, 1.2 ms with flashes and 1.7 ms in the first two blocks. With the detector (0.30 ms, measured): 0.9 ms, 1.4 ms, 1.5 ms and 2.0 ms. The limit is 2.5 ms. Interrupts and cache misses are not in it: the longest measured step was 0.24 ms longer. The command `radar` shows the real time.

The state is 29 KB and the table 38 KB, both in the internal RAM: from the flash memory, the cache misses of the table would take approximately 1 ms for each step.

### 11.5 Limits

- One person, one club (6-iron), one room, 71 shots with 7 slow chips. No shot was faster than 15.3 m/s on the radar, and full swings are not tested. The reference speeds end at 19 m/s, thus the speed of an estimate ends at 17.48 m/s (0.92 x 19). A faster swing gives a valid estimate with this speed and a pass time that is late ([the design](radar-impact-prediction.md), section 2).
- A pass earlier than 25 ms or later than 159 ms after the detection is not in the hypotheses: there is no estimate at these limits.
- The estimates come at the end of a block, thus each 5 ms. The calculation and the start of the shot task add their time.
- After a block that the reader task did not get, the window needs 12.5 ms of new samples. During this time the estimates use only the slices before.

### 11.6 Slow chips (0.15.0, issue #625)

**What changed.** The recorded evening sessions of 30 December have 49 swings, all with `radar_pre_ms` 500, so the detector can run again on them. The table has reference speeds from 4 m/s (before: 7), pass times up to 159 ms (before: 139), and 71 shots of six sessions. The speed that places a training shot in the table is now the centre of the approaching power above the noise, in a time window that is longer for a slow swing. Before, a chip of 5 m/s got 13.7 m/s.

**The detector** (C code, 49 swings, no change of the other settings):

| `radar_min_hz` | Swings found | Detections more than 250 ms before the edge |
| --- | --- | --- |
| 900 to 1100 | 49 | 0 |
| 1200 | 48 | 0 |
| 1500 | 46 | 0 |

With 1050 the detection came 79 ms before the edge (median), with 1500 it came 64 ms before it. With 900 the estimates have errors of up to 77 ms, because some detections come much earlier than in the table: **do not use a value below 938 Hz with this table.** The value 1050 is near the middle of the step from 938 to 1125 Hz. **The price:** a fast movement that is not a swing starts a shot more easily (the table of the waggle speeds in the section with the results of v1). The recorded sessions have 49 swings, but they do not have fast movements without a swing that were recorded for this test.

**The predicted impact in use at the start of the ball flashes, minus the microphone edge**, in ms: mean / RMS / largest. New: each session is not in its own table (leave one session out). Offset distance 50 mm, for the moved unit 120 mm. `impact_margin_us` is the default of each version: 0 for the table of 0.14.0, 5000 for the new one.

| Session (30 December) | Table of 0.14.0, 1500 Hz | New, 1050 Hz |
| --- | --- | --- |
| 17:39 | 12 of 13 swings: -0.3 / 3.7 / 11.2 | 13 of 13: +1.0 / 2.3 / 4.8 |
| 18:18 | 10 of 10: +0.2 / 1.1 / 2.4 | 10 of 10: +0.3 / 1.0 / 1.9 |
| 19:57 (slow chips, half swings and hard swings) | 14 of 16: -0.1 / 3.2 / 6.5 | 16 of 16: +0.5 / 2.9 / 5.2 |
| **The three together** (normal position) | 36 of 39: -0.1 / 3.0 / 11.2 | 39 of 39: +0.6 / 2.3 / 5.2 |
| 18:03 (moved unit) | 10 of 10: +1.7 / 3.7 / 10.7 | 10 of 10: +1.6 / 3.6 / 10.4 |

The table of 0.14.0 contains the session 17:39: its results there are too good. The table of 0.14.0 with 1050 Hz is not usable: -1.0 / 5.2 / 23.7. The largest error of the moved unit is shot 8, whose edge is probably false.

**With no microphone edge** (new table, 1050 Hz, margin 5000): the start of the ball flashes minus the margin, minus the true edge, in ms.

| Session (30 December) | Mean / RMS / largest |
| --- | --- |
| 17:39 | +0.7 / 1.9 / 4.6 |
| 18:18 | +0.1 / 0.9 / 1.8 |
| 19:57 | +0.7 / 3.8 / 12.5 |
| **The three together** | +0.6 / 2.7 / 12.5 |
| 18:03 (moved unit) | +1.4 / 3.5 / 10.4 |

The estimate in use at a start by an edge is not the last one: without the edge, an estimate that comes in the margin still moves the start. The largest error is the slow chip 19:57, record 6: with the edge the prediction is 4.6 ms late, and with no edge the flashes start 17.5 ms after the true impact (12.5 ms plus the margin). **Correction (review of pull request #626):** before, the tool did not know `impact_margin_us`, and the two tables above had the numbers for a margin of 0. They changed by 0.3 ms or less. In 20 000 random cases, the rule of the tool and the C code of the shot plan give the same start and the same predicted impact.

**The slow chips** (error in ms, the same conditions):

| Session, record | Table of 0.14.0, 1500 Hz | Table of 0.14.0, 1050 Hz | New, 1050 Hz |
| --- | --- | --- | --- |
| 17:39, 4 | -11.2 | -11.7 | -1.0 |
| 17:39, 6 | not detected | -4.5 | +4.8 |
| 19:57, 6 | not detected | -23.7 | +4.6 |
| 19:57, 7 | not detected | -11.5 | -2.6 |
| 19:57, 8 | -4.3 | - | -0.1 |
| 19:57, 9 | -6.5 | - | +0.1 |
| 19:57, 10 | -2.1 | - | -3.4 |

"-": not noted.

**How strong is this evidence? Weak.** There are 7 slow chips of one person with one club, in two sessions. No constant was tuned to a single shot, but the need for speeds below 7 m/s was seen on these same chips. A table made with no slow chip at all gives RMS 2.4 and largest 5.3 (calculated with a margin of 0): the gain comes from the lower reference speeds and not from the slow chips in the table. The table in the repository contains all the sessions, so no recorded session can test it.

- With `impact_margin_us` 5000, an accepted edge starts the ball flashes in all the 39 shots at the normal position.
- Blocks moved by 48 to 192 samples: RMS 2.2 to 2.3, largest 4.9 to 6.5. With no microphone edge: RMS 2.4 to 2.9, largest 8.5 to 13.5.
- A training window with other limits: RMS 2.2 to 2.7, largest 6.7 (calculated with a margin of 0).
- **Early estimates of slow chips can be wrong.** 19:57, record 10: the estimate 15 ms after the detection gives a pass at 29 ms in place of approximately 117 ms, and the next one is correct. 19:57, record 6: from 15 to 40 ms after the detection the estimates give a pass at 34 to 43 ms in place of 68 ms. The correct one comes at 45 ms, some milliseconds before the ball flashes would have started. At 16 ms of notice, the largest error of this session is 87.5 ms.

**Time on the controller: an estimate, not a measurement.** The hypotheses are 1088 (before: 754), 1.44 times as many. The work of the first two blocks after a detection goes from approximately 443 000 to 560 000 cycles. Thus the longest step goes from 2.28 ms (measured) to approximately 2.8 ms, and from 2.62 ms to approximately 3.1 ms with a `dump` at the same time: 1.2 times. The limit is 5 ms. The table has approximately 8 KB more and the state 1.3 KB more, in the internal RAM. The use of the stack does not change. Read the real step time with the command `radar` before you use this version.

### 11.7 Fast swings (0.16.0, issue #690)

**NO FULL SWING IS RECORDED. This section is a model.** `radar_fast_replay.py` takes the recorded swings with a microphone edge (47 swings of four sessions of 30 December with sufficient data before the trigger) and divides the time of the I and Q samples by a factor. All speeds are then multiplied by the factor. The C code of the detector, of the fit and of the shot plan operates on the result. The sound of the impact comes 1.4 ms after it. A person who swings harder does not make the same movement, and the ball and the follow-through are also different. Thus these numbers show faults of the software. They do not show the quality for a real full swing.

**This replay cannot show a start that is too early.** It makes the short downswing of a chip still shorter, and the detection moves with it. A real full downswing is longer, and the radar detects it earlier. "A longer downswing" below gives the result of a different model. Also, the evidence is from few independent swings: one evening, one person, one club. `RC_PASS_MIN_MM` (300 mm) was selected with the same records.

For each session, the table of the fit comes only from the other sessions (the numbers of 0.15.1 use its table, which contains the sessions: they are a little too good). The place is the recorded one and `impact_offset_mm` is 45. The median distance in the sessions is 32 mm to 36 mm, and 103 mm in the session 18:03, where the unit was farther away. `impact_margin_us` is 5000 and `mic_early_us` 7000. "Radar" is the median radar speed: x 1.53 it is the club speed (17, 25, 33, 42 and 50 m/s). The detector found 46 of the 47 swings with a factor of 1.0, and all with the others.

| Factor | Radar | 0.15.1: start by the edge / by the prediction | 0.15.1: first flash more than 2 ms after the impact | 0.16.0: edge / prediction | 0.16.0: more than 2 ms |
| --- | --- | --- | --- | --- | --- |
| 1.0 | 10.9 m/s | 40 / 6 | 0 | 40 / 6 | 0 |
| 1.5 | 16.3 m/s | 43 / 4 | 3 | 47 / 0 | 0 |
| 2.0 | 21.7 m/s | 30 / 17 | 17 | 47 / 0 | 0 |
| 2.5 | 27.2 m/s | 20 / 27 | 27 | 46 / 1 | 1 |
| 3.0 | 32.6 m/s | 22 / 25 | 22 | 47 / 0 | 0 |

- **The fault of 0.15.1.** The fit does not know a speed above 17.5 m/s. Its first estimates are those of a slow swing with a pass tens of milliseconds too late. The controller then refused the edge of the impact as too early, and the ball flashes started at the wrong prediction: up to 109 ms after the impact.
- **With an edge, the first flash of 0.16.0 is 1.4 ms after the impact**: the travel time of the sound in the model.
- **With no edge, the prediction is not sufficient for a full swing.** The first flash comes 6 ms to 9 ms after the impact (median, with the margin of 5 ms), and for a factor of 2.5 or more up to 117 ms after it. With a factor of 2.5, the first estimate of 27 of the 47 swings has a pass error of more than 10 ms, and 4 swings have no estimate.
- **The pass time**, RMS error of the estimate in use: factor 1.0 2.7 ms, 1.5 2.2 ms (0.15.1: 5.5 ms), 2.0 14 ms (0.15.1: 38 ms; most of it comes from a few shots). Above a factor of 2.0 the fit is not usable alone.
- **The period of the ball flashes.** Of the swings with 19.6 m/s or more on the radar, 27 of 30 (factor 2.0), 31 of 40 (2.5) and 26 of 41 (3.0) get 1500 us. In 1, 7 and 9 of them, the edge comes before the first estimate: these get `flash_count` and `flash_period_us` of the settings (default 1750 us). With a factor of 1.0, no swing gets 1500 us or 2000 us. All 47 swings, with an edge:

| Factor | 1500 us | `flash_period_us` of the settings | 2000 us | 3500 us | Swings that are really below 16.3 m/s on the radar (3500 us is then correct) |
| --- | --- | --- | --- | --- | --- |
| 2.0 | 27 | 1 | 12 | **7** | 7 |
| 2.5 | 31 | 7 | 1 | **8** | 6 |
| 3.0 | 26 | 9 | 7 | **5** | 5 |

  Of these 20 swings with 3500 us, 2 are too fast for this row (factor 2.5: 33.0 m/s and 16.4 m/s on the radar). The others are slow chips that stay slow also when they are played faster. In the model of a longer downswing, the fault is much more frequent (below).

**The place of the ball.** The same swings, but with the impact earlier, as with a ball that is against the flight from its recorded place. `impact_offset_mm` has the correct value for the place. Number of shots with the first flash before the impact / more than 2 ms after it, of 47, with an edge at the impact:

| Distance from the pass to the impact | `mic_early_us` / `impact_margin_us` | 1.0 | 1.5 | 2.0 | 2.5 | 3.0 |
| --- | --- | --- | --- | --- | --- | --- |
| +100 mm | 7000 / 5000 | 5 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| +35 mm | 7000 / 5000 | 4 / 0 | 0 / 0 | 0 / 0 | 0 / 1 | 0 / 0 |
| 0 mm | 7000 / 5000 | 4 / 1 | 1 / 0 | 0 / 1 | 0 / 1 | 0 / 0 |
| -32 mm | 7000 / 5000 | 6 / 1 | 2 / 1 | 0 / 1 | 0 / 2 | 0 / 0 |
| -60 mm | 7000 / 5000 | 6 / 1 | 2 / 1 | 0 / 1 | 0 / 2 | 0 / 0 |
| -110 mm | 7000 / 5000 | 7 / 1 | 2 / 1 | 1 / 1 | 0 / 1 | 0 / 0 |
| +35 mm | 15000 / 8000 | 1 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| -32 mm | 15000 / 8000 | 1 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| **+35 mm, but the setting is 0** | 15000 / 8000 | 6 / 0 | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| **-32 mm, but the setting is 0** | 15000 / 8000 | 0 / 0 | 0 / 1 | 0 / 0 | 0 / 0 | 0 / 0 |

- With +35 mm and +45 mm, all 4 starts before the impact with a factor of 1.0 are of the session 18:03 (0.6 ms to 3.7 ms). Its true distance is approximately 70 mm more than that of the other sessions, and the table uses one value for all.
- **With `mic_early_us` 15000 and `impact_margin_us` 8000, a setting of 0 operates for +35 mm and for -32 mm.** But 0 is not a safe first value: with a true distance of +65 mm, 13 of 46 chips start before the impact. Start with 35 (section 11.8). The price: with no edge, the ball flashes start 3 ms later, and a false sound up to 15 ms before the impact starts them.
- **A false sound** 20 ms before the impact (in the recorded time; the factor divides it, so it is 10 ms before it with a factor of 2.0): with the correct distance and 7000 / 5000, 4 of 47 starts are before the impact with a factor of 1.0, and 13 of 47 with 2.0. With a setting of 0 and 15000 / 8000, such a sound starts the flashes in 37 to 47 of the 47 swings for a factor of 2.0 or more. This run has another phase of the detector than the tables above.

**A correction of the fit for all swings.** Reference speed x pass time must be 300 mm or more: the recorded swings have 439 mm or more. Without this limit, 2 slow chips (6 m/s) at the place -110 mm get their flashes 84 ms and 98 ms before the impact. One chip (factor 1.3, -110 mm) still has this fault: 70 ms too early. The hypotheses are 1191 (before: 1088).

**The early start of a slow swing also occurs with the usual distances.** A review agent played the same swings with 5 phases of the detector and with more factors. The setting is the true distance. Runs that flash more than 10 ms before the impact, of approximately 235 in each cell (in brackets: the earliest):

| Factor | +35 mm, 7000 / 5000 | +35 mm, 15000 / 8000 | -32 mm, 7000 / 5000 | -32 mm, 15000 / 8000 |
| --- | --- | --- | --- | --- |
| 1.0 | 0 | 0 | 0 | 0 |
| 1.1 | 2 (-53 ms) | 2 (-50 ms) | 3 (-56 ms) | 3 (-53 ms) |
| 1.2 | 4 (-71 ms) | 4 (-68 ms) | 4 (-75 ms) | 4 (-72 ms) |
| 1.3 | 0 | 0 | 3 (-65 ms) | 3 (-62 ms) |

- All these runs are of one chip (30 December 17:39, record 4). With the table that does not contain its session, one phase with a factor of 1.0 is 10 ms to 14 ms too early. With a factor of 2.5, another chip is 20 ms to 23 ms too early in one phase.
- **The cause: an old prediction starts the flashes.** The swing is slow (5 m/s to 6.6 m/s on the radar), and the detection comes 154 ms to 164 ms before the impact. The fit changes to its lowest speed with a pass that is much too early, and then gives no estimate for approximately 50 ms. `club_next()` starts the flashes at the predicted time and does not examine the age of the estimate. Firmware 0.16.0 does not use such a prediction to refuse an edge, but it still uses it to start the flashes.
- **Firmware 0.15.1 has the same fault**: with a factor of 1.1 and 10 phases, 8 of 470 runs (0.16.0: 4 of 470).
- The shot is lost. The exposure does not increase: the shot has one sequence of ball flashes, then the lock-out.

**A longer downswing: a model of a reviewer, not a measurement.** A review agent made radar signals from the movement of a club. The radar is 0.67 m from the ball line. The club head, the shaft, the hands, the arms and the chest reflect, and the noise is that of the records. "Full" is a double pendulum with a downswing of 0.26 s at 48 m/s. "Arc" is a rigid movement of 110 degrees. "Chip" is a rigid movement of 60 degrees and the control. 20 swings in each row, with a microphone edge 1.4 ms after each impact, firmware 0.16.0, `impact_offset_mm` 35, `mic_early_us` 15000, `impact_margin_us` 8000:

| Movement and club speed | First flash before the impact | Earliest | The same with a radar signal of +8 dB |
| --- | --- | --- | --- |
| Chip movement, 30 / 40 / 48 m/s (control) | 0 / 0 / 0 | - | Not run |
| Full, wedge, 30 m/s | 7 | -8.0 ms | 18 |
| Full, iron, 40 m/s | 4 | -17.9 ms | 10 |
| Full, driver, 48 m/s | 7 | -15.3 ms | 16 |
| Arc, wedge, 30 m/s | 9 | -15.8 ms | 19 |
| Arc, iron, 40 m/s | 8 | -16.3 ms | 18 |
| Arc, driver, 48 m/s | 8 | -21.1 ms | 18 |

- **The mechanism.** A long downswing is above 7 m/s much earlier. The detection comes 61 ms to 94 ms before the impact (medians, 133 ms at most). The fast rows of the table contain only 53 ms before the pass at 23 m/s and 36 ms at 34 m/s. A slow row then wins. A typical last estimate for a driver is 8 m/s with a pass 20 ms too early, and the predicted start comes before the sound.
- **In this model, 0.16.0 is not better than 0.15.1.** Early starts of 0.15.1 / 0.16.0: full wedge 8 / 7, full iron 2 / 4, full driver 1 / 7, arc iron 8 / 8. 0.15.1 is not late there.
- 7 to 9 of 20 swings get the row of 3500 us, and `club_fast` marks none of them. At 3500 us, a ball of 71 m/s moves 249 mm between two flashes.
- **The speed of a driver is beyond the end of the fit, not at it.** A driver of 48 m/s is 34 m/s to 37 m/s in the scale of the fit, and the end is 31.28 m/s. At 30 m/s to 40 m/s on the radar, the detector found each swing, but the fit gives no estimate or a wrong slow one. With no estimate and a good edge, the result is good: the settings give the pattern.
- **Few or no club flashes.** The median is 0 club flashes before the impact for the iron at 40 m/s and the driver at 45 m/s in the full movement.
- **The settings change the result.** Of 220 model swings with an edge, the first flash is before the impact in 115 with a margin of 8000, in 57 with 20000 and in 0 with 30000. With `ball_predict_us` 0 it is 0. With `club_auto` 0 also, each swing gets the period of the settings. Section 11.8 uses this.
- The fault needs the echo of the shaft and of the body. With the club head alone, almost no swing has an estimate, and 0 or 1 of 24 starts are early. Nobody measured the real echo. The model shows a fault that is possible. It does not show how frequently it occurs.

**The recorded chips did not become worse.** The impact in use at the start of the ball flashes minus the microphone edge (`radar_curve_replay.py`, each session not in its own table, `--min-hz 1050`, offset distance 50 mm), mean / RMS / largest in ms:

| Session | 0.15.1, with edge | 0.16.0, with edge | 0.15.1, no edge | 0.16.0, no edge |
| --- | --- | --- | --- | --- |
| 30 December 17:39 (13) | +1.0 / 2.3 / 4.8 | +0.8 / 2.1 / 4.9 | +0.7 / 1.9 / 4.6 | +0.5 / 1.5 / 2.2 |
| 30 December 18:18 (10) | +0.3 / 1.0 / 1.9 | +0.1 / 1.1 / 1.9 | +0.1 / 0.9 / 1.8 | +0.1 / 1.2 / 2.4 |
| 30 December 19:57 (16) | +0.5 / 2.9 / 5.2 | +0.5 / 3.0 / 5.3 | +0.7 / 3.8 / 12.5 | +0.4 / 2.9 / 7.5 |
| All six sessions (68) | +0.3 / 4.4 / 14.2 | +0.2 / 4.3 / 14.2 | +0.2 / 4.4 / 14.2 | +0.0 / 4.3 / 14.2 |

"All six sessions" contains the moved unit (18:03) with the wrong distance of 50 mm, and 29 December.

**The limit of the sample rate.** The fit has samples of 12 kHz. 161 Hz is 1 m/s, thus 6 kHz is 37.3 m/s, and the low-pass filter starts to remove the signal at 33 m/s to 34 m/s. The detector uses 48 kHz and `radar_max_hz` 10000 (62 m/s): it found all the fast swings. With the ratio of the chips (1.53), a driver of 47 m/s would have approximately 31 m/s on the radar. The ratio of a full swing is probably smaller, and a driver is then beyond the end of the fit. The microphone is the start.

**Time on the controller: an estimate, not a measurement.** 1191 hypotheses in place of 1088: approximately 3.0 ms for the longest step, 3.3 ms with a `dump`. The limit is 5 ms. Read the real step time with the command `radar`.

### 11.8 Settings for the first session with full swings (0.16.0)

**FIRST VALUES, from the models of section 11.7. No default changes: set them by hand.** After a restart, the controller has its defaults again.

For all shots:

| Setting | Value | Range | Reason |
| --- | --- | --- | --- |
| `radar_pre_ms` | 500 | 0 to 500 | The default is 50. The tools need 300 ms or more before the trigger to run the detector again. The first real full swings are the data for the next table |
| `radar_min_hz` | 1050 | 200 to 5000 | The default. The table of the fit is for it |
| `mic_wait_ms` | 200 | 0 to 1000 | The default |

The other values depend on the type of the shot:

| Setting (range) | Chips | Full swings | Full swings, fallback |
| --- | --- | --- | --- |
| `club_auto` (0 to 2) | 2 | **0** | 2 |
| `ball_predict_us` (0 to 500000) | 62000 (the default; not 0) | **0** | 62000 (not 0) |
| `flash_period_us` (412 or more with a width of 12 us) | 1750 (the default) | 1500 | 1500 |
| `flash_count` (1 to 16) | 8 | 8 | 8 |
| `mic_early_us` (0 to 50000) | 15000 | No effect | 15000 |
| `impact_margin_us` (0 to 50000) | 8000 | No effect | 30000 |
| `impact_offset_mm` (-300 to 400) | 35 at first | No effect | 35, or the value of the chips |
| The learning of the distance in the app | On or off | Off | Off |

**Full swings: the microphone alone starts the ball flashes.** The price:

- **With no microphone edge in `mic_wait_ms` after the detection, the shot has no ball flash.** Adjust the threshold of the microphone first.
- **Nothing protects the shot from an early false sound.** The first edge after the radar detection starts the ball flashes, also if it is long before the impact.
- **The club flashes come at fixed times.** With the default values they are 30, 35, 40 and 45 ms after the detection (`club_delay_us` 30000, `club_flash_period_us` 5000, `club_flash_count` 4). They do not move with the impact, and the edge stops them. In the model of a full downswing the impact is 61 ms to 94 ms after the detection (medians), thus the last club flash is then 15 ms or more before it, and the club is possibly not in the pictures near the ball. An edge immediately after a club flash makes the first ball flash up to 0.42 ms later (rule R3).
- The record has no club speed, no pass time and no prediction. The radar samples are in the record.

**The fallback is for a microphone that gives no edge.** It is a weak one. The ball flashes start 30 ms after the predicted impact, and a ball of 60 m/s moves 1.8 m in this time. Thus the ball is in the pictures only if the prediction was much too early, or if an edge came. The margin of 30000 prevented each early start in the model, but only with an edge: the edge then starts the flashes before the prediction does. `impact_offset_mm` must be 36 or less with these values, or the controller gives the warning that `mic_wait_ms` is too short (160 ms + distance / 3.68 + margin). The latest predicted starts then do not come.

**The distance `impact_offset_mm`: only from chips.**

- Start with 35, not with 0. With a setting that is 30 mm too small, some starts are before the impact (played chips, factor 1.0, 46 swings):

| Setting | True distance | 7000 / 5000 | 15000 / 8000 |
| --- | --- | --- | --- |
| 35 | 35 | 0 | 0 |
| 35 | 65 | 10 | 4 |
| -32 | -32 | 3 | 0 |
| -32 | -2 | 9 | 3 |
| 0 | 65 | Not run | 13 |

- Thus use 15000 / 8000 for chips also, until the distance is known. The price is in section 11.7: a false sound up to 15 ms before the impact starts the flashes.
- The distance of one shot, in mm: (`mic_us` - 1400 - `club_pass_us`) / 1000 x `club_speed_mps`. Use the median of **10 chips or more** with `club_auto` 2, with `mic_us` and without `club_fast`. 5 chips give an error of approximately 20 mm.
- **Never use full swings for it.** The result is not correct for a fast swing (calculated with played chips):

| True distance | Factor 1 | 1.5 | 2 | 3 |
| --- | --- | --- | --- | --- |
| +35 mm | 31 | 19 | 24 | -9 |
| -32 mm | -33 | -48 | -41 | -71 |

- For the same reason, switch the learning off for full swings: "Learn the distance from the shots" in the settings of the app. With `club_auto` 0 the app learns nothing.

Set the values back before you play chips again. The two tables of the distance, the model of the long downswing and the counts of the margin come from a review agent (pull request #697).
