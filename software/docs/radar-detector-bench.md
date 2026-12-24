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

## 5. The parts of the bench

The sections below are written when the parts are joined: the generator, the replay tool, the reports and the candidate detector v1.
