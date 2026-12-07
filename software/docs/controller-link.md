# FlopShot controller link, protocol version 1

Applies to: controller firmware 0.3.0.

## 1. About this document

This document gives the records that the controller firmware sends to the computer.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.

**Nobody has run this protocol on hardware.** The firmware build has no errors and no warnings. No computer software reads the records at this time.

## 2. Connection

- The link uses the USB port of the ESP32-S3. This is the same port as the console.
- The port is a USB serial port (USB Serial/JTAG). The baud rate has no effect.
- The firmware sends lines. A line ends with CR and LF.
- A machine record is one line. The line starts with `@`. One JSON object follows the `@`.
- Console text for persons never starts with `@`.
- The firmware sends an empty line before each record. Thus the `@` is at the start of a line also after a console prompt. Ignore empty lines.
- Each line has less than 4000 characters.
- Ignore all lines that do not start with `@`.
- Ignore a line that is not a correct JSON object. The port can lose characters if the computer does not read the data quickly. The firmware does not repeat a record.
- Ignore the fields that you do not know. A later version can add fields.

The computer sends commands as console text, for example `set flash_count 4` or `ready bench 60`. The firmware README gives the commands. The answers to the commands are console text, not records.

## 3. Units and values

- All times are in microseconds (us). They are values of the `esp_timer` clock of the controller. This clock starts at 0 at each start-up of the controller.
- The value `null` shows that the event did not occur.
- Voltages are in millivolts (mV).
- `true` and `false` are flags.

## 4. Record types

| Type (`t`) | When the firmware sends it |
| --- | --- |
| `hello` | At start-up, and after the command `info` |
| `state` | When the sequencer goes to READY or to IDLE |
| `shot` | After each shot. It is the first record of the shot. |
| `radar` | After the `shot` record. One record for each part ("chunk") of the radar data. |
| `shot_end` | After the last `radar` record of the shot |
| `fault` | When the strobe monitor finds a fault |

### 4.1 hello

| Field | Unit | Meaning |
| --- | --- | --- |
| `t` | - | `"hello"` |
| `fw` | - | Firmware version |
| `proto` | - | Protocol version. This document is version 1. |

Example:

    @{"t":"hello","fw":"0.3.0","proto":1}

### 4.2 state

| Field | Unit | Meaning |
| --- | --- | --- |
| `t` | - | `"state"` |
| `state` | - | `"ready"` or `"idle"` |
| `mode` | - | Only for `ready`. The arm mode: `"normal"` or `"bench"`. |
| `seconds` | s | Only for `ready`. The arm time. |
| `reason` | - | Only for `idle`. Why the sequencer stopped, in words. |

The sequencer goes from READY to a shot and back to READY. The firmware does not send a `state` record for these steps. The `shot` records show them.

Examples:

    @{"t":"state","state":"ready","mode":"bench","seconds":60}
    @{"t":"state","state":"idle","reason":"The command 'stop' was given."}
    @{"t":"state","state":"idle","reason":"The strobe is disarmed (the arm time ended, or a disarm or a fault occurred)."}

### 4.3 shot

| Field | Unit | Meaning |
| --- | --- | --- |
| `t` | - | `"shot"` |
| `id` | - | Shot number. It starts at 1 after each start-up. |
| `trigger` | - | What started the shot: `"radar"`, `"mic"` or `"manual"` |
| `trigger_us` | us | Time of the event that started the shot |
| `radar_us` | us | Radar detection: the end of the last radar block of the detection. `null` if the radar did not start the shot. |
| `mic_us` | us | First falling edge of the microphone trigger (GPIO18). `null` if none. The sound delay is not subtracted. |
| `camera_us` | us | Camera trigger. The time immediately before the two trigger pins go high. |
| `shutter_a`, `shutter_b` | - | The shutter signal of camera A (GPIO15) and camera B (GPIO16). See the table below. |
| `flash_us` | us | Start of each flash. Empty if the firmware gave no flash. |
| `flash_error` | - | Why the firmware gave no flash, in words. `null` if the flashes occurred. |
| `flash` | - | The flash settings of this shot: `count`, `width_us` (us), `period_us` (us, start to start), `delay_us` (us, from "both shutters open" to the first flash) |
| `camera_sync` | - | `"strobe"`: the firmware waited for the shutter signals. `"delay"`: the firmware waited `camera_delay_us` after the camera trigger. |
| `camera_delay_us` | us | The setting `camera_delay_us` |
| `trigger_high_us` | us | Time that the camera trigger pins stayed high |
| `shutter_open_level` | - | The level (0 or 1) that the firmware used for "shutter open" |
| `bank_mv` | mV | Bank voltage before the shot. `null` if no measurement exists. |
| `bank_t_us` | us | Time of that measurement. The firmware measures every 200 ms while it waits for a shot. |
| `flags` | - | See the table below |
| `ignored_triggers` | - | Triggers that the firmware ignored since start-up (a second trigger during a shot or during the lock-out) |
| `radar` | - | The radar window: `fs` (Hz), `first_us` (us, time of the first sample, `null` if no data), `n` (samples for each channel), `missing` (samples that the firmware did not receive; they are 0 in the data), `chunks` (number of `radar` records that follow) |

Fields of `shutter_a` and `shutter_b`:

| Field | Unit | Meaning |
| --- | --- | --- |
| `open_us` | us | First change to the open level. `null` if none. |
| `close_us` | us | First change back after `open_us`. `null` if none. This edge comes some tens of microseconds late. Do not use it for accurate timing. |
| `edges` | - | All edges during the shot. Only the first 16 are in the lists. |
| `edge_us` | us | Time of each edge (maximum 16) |
| `edge_level` | - | Level of the pin after each edge: 0 or 1 |

Fields of `flags`:

| Field | Meaning |
| --- | --- |
| `flashes_in_exposure` | `true` if each flash was between the open edge and the close edge of the two cameras |
| `shutter_timeout` | `true` if the two shutters did not open within `shutter_timeout_us` (`camera_sync` `"strobe"` only). The firmware then gives no flash. |
| `shutter_a_seen`, `shutter_b_seen` | `true` if the firmware saw the open edge of that camera |
| `mic_seen` | `true` if the firmware has a microphone time for this shot |
| `aborted` | `true` if the command `stop` ended the shot early |
| `radar_ok` | `true` if the record has radar data |

Example (bench, no cameras, `camera_sync` `"delay"`, empty bank):

    @{"t":"shot","id":1,"trigger":"manual","trigger_us":41203311,"radar_us":null,"mic_us":null,"camera_us":41203392,"shutter_a":{"open_us":null,"close_us":null,"edges":0,"edge_us":[],"edge_level":[]},"shutter_b":{"open_us":null,"close_us":null,"edges":0,"edge_us":[],"edge_level":[]},"flash_us":[41205398,41206898,41208398],"flash_error":null,"flash":{"count":3,"width_us":12,"period_us":1500,"delay_us":200},"camera_sync":"delay","camera_delay_us":2000,"trigger_high_us":1000,"shutter_open_level":0,"bank_mv":12,"bank_t_us":41150002,"flags":{"flashes_in_exposure":false,"shutter_timeout":false,"shutter_a_seen":false,"shutter_b_seen":false,"mic_seen":false,"aborted":false,"radar_ok":true},"ignored_triggers":0,"radar":{"fs":48000,"first_us":41153311,"n":7200,"missing":0,"chunks":16}}

### 4.4 radar

| Field | Unit | Meaning |
| --- | --- | --- |
| `t` | - | `"radar"` |
| `id` | - | Shot number |
| `seq` | - | Number of this chunk, from 0 |
| `of` | - | Number of chunks of this shot |
| `fs` | Hz | Sample rate: 48000 |
| `first_us` | us | Time of the first sample of this chunk |
| `n` | - | Samples for each channel in this chunk (450 maximum) |
| `fmt` | - | `"s24le_b64"`: base64 of signed 24-bit numbers, 3 bytes for each sample, least significant byte first |
| `q` | - | Channel Q (left channel of the converter) |
| `i` | - | Channel I (right channel of the converter) |

- The time of sample k of a chunk is `first_us` + k x 1000000 / 48000.
- The firmware subtracts the filter delay of the converter (363 us) from the times. Thus the time is the time of the signal at the radar.
- Full scale is -8388608 to 8388607.
- The window starts `radar_pre_ms` before `trigger_us` and ends `radar_post_ms` after it.
- If `missing` in the `shot` record is not 0, the times are possibly not correct.

Example (shortened: the real `q` and `i` have 4 characters for each sample):

    @{"t":"radar","id":1,"seq":0,"of":16,"fs":48000,"first_us":41153311,"n":450,"fmt":"s24le_b64","q":"AAAAAAAA...","i":"AAAAAAAA..."}

### 4.5 shot_end

| Field | Unit | Meaning |
| --- | --- | --- |
| `t` | - | `"shot_end"` |
| `id` | - | Shot number |
| `chunks` | - | Number of `radar` records that the firmware sent for this shot |

If the computer received fewer `radar` records than `chunks`, some records are lost.

Example:

    @{"t":"shot_end","id":1,"chunks":16}

### 4.6 fault

| Field | Unit | Meaning |
| --- | --- | --- |
| `t` | - | `"fault"` |
| `text` | - | The fault message of the strobe monitor. The same text goes to the console. A line break is `\u000a`. |

The strobe is disarmed when the firmware sends this record.
If the text tells you to disconnect the power supply, do it immediately. Keep away from the emitters.

Example:

    @{"t":"fault","text":"FAULT: The bank voltage is 16.02 V, above 15.8 V. The strobe is disarmed. Disconnect the power supply and examine it."}

## 5. Sequence of one shot

1. `shot`
2. `radar` with `seq` 0 to `of` - 1
3. `shot_end`

Records of other types can come between these records. For example, a `fault` record can come between two `radar` records.

## 6. Accuracy of the times

| Time | Accuracy |
| --- | --- |
| `edge_us`, `open_us`, `close_us` | Hardware capture (12.5 ns). The relation to `esp_timer` has an error of some microseconds. |
| `flash_us` | The intervals between flashes are exact (RMT, 0.1 us). The first value comes from an interrupt. It is late by the interrupt latency (some microseconds). |
| `camera_us` | Read immediately before the register write. Error less than 1 us. |
| `mic_us` | Read in the interrupt handler. Late by the interrupt latency (some microseconds). |
| `radar_us` | End of the 5 ms block that completed the detection. The detection can be up to one block late. |
| Radar sample times | The sample clock and `esp_timer` use the same crystal. The error of the start time is some tens of microseconds (first value, not measured). |
| `trigger_us` (manual) | Time of the command in the console task |

No person measured these values on a board.
