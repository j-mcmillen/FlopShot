# FlopShot test bench for the radar club detection

## 1. About this document

This document is the specification of the test bench for the club detection of the controller firmware (issue #413).
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.

The bench runs the C code of the club detectors on a computer. It needs no board.

## 2. Status

**Status: draft.** Detector v1 ran on a board with a radar on 27 December 2026, in a bench build (section 8.4). The firmware has it from version 0.11.0. Nobody has run version 0.11.0 on a board. **The data of the generator is a model. It is not a measurement of a real swing.** A result of the bench does not prove that a detector operates on the board.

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
| `min_hz` | 1500 Hz | 200 to 5000 | Low limit of the band (9.3 m/s along the line of sight) |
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

  The rule for the default (first no detection in the other cases, then the most `in_time` runs) gives 1500 Hz on seed 1. Seed 2 does not confirm the advantage of 1500 Hz against 1000 Hz: 1000 Hz also has no wrong detection and has 33 fewer `missed` runs. The owner decides between 1500 Hz and 1000 Hz.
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
- **The direction.** The build agent of v1 measured: with `direction` -1 on this data (the wrong sign), v1 gives no detection before the impact in the downswing. The second reviewer measured that 27 of the 800 runs of each of the seeds 1 and 2 are then `false`: v1 detects the backswing. `direction` 0 also gives 27 `false` runs for each of these seeds. Thus the sign of the real module is important. Section 8.4 gives the measurement: -1.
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
