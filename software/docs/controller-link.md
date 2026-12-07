# FlopShot controller link, protocol version 1

Applies to: controller firmware 0.3.0.

## 1. About this document

This document gives the records that the controller firmware sends to the computer.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.

**Nobody has run this protocol on hardware.** The firmware build has no errors and no warnings. No computer software reads the records at this time.

Section 7 gives protocol version 2. Version 2 is a plan for the capture app. No firmware has it at this time. Sections 2 to 6 give version 1, which firmware 0.3.0 has.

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

## 7. Protocol version 2 (plan)

**Status: plan.** No firmware has these functions at this time. Issue #27 adds them to the firmware. Issue #22 is the record of this specification. When the firmware has them, move this text into sections 2 to 6 and remove this section.

The capture app needs these functions. Version 2 keeps all records of version 1 without change. It adds commands and records.

| Change | Why the capture app needs it |
| --- | --- |
| 7.1 Requests with a number | The app must know if a command succeeded, without reading console text. |
| 7.2 Clock request | The app must convert controller times to computer times. It uses them to find the camera frames of a shot. |
| 7.3 Settings as a record | The app must save the settings of each shot. |
| 7.4 Extension of the arm time | The user hits one ball every 10 s to 20 s. The strobe must stay armed while the user hits, and disarm when the user stops. |
| 7.5 Longer radar history and trigger history | The app must show why the controller did not see a shot. |
| 7.6 Missed-shot dump | The user reports a missed shot after the shot. The controller sends the last 10 s of data. The capture continues during the transfer. |
| 7.7 Detector values in the shot record | The data set for the training of the club detection. |
| 7.8 Changes to `hello` | The app checks the protocol version and the clock at the start. |

### 7.1 Requests with a number

The app sends a command with a request number in front of it:

    @<number> <command>

- `<number>` is 1 to 999999. The app selects it. Each request has a different number.
- `<command>` is the same text as the console command, for example `set flash_count 4`.
- The firmware does the command. Then it sends one `ack` record.
- A command without `@<number>` is a console command for persons. It operates as in version 1. It gives no `ack` record.

Record `ack`:

| Field | Unit | Meaning |
| --- | --- | --- |
| `t` | - | `"ack"` |
| `req` | - | The request number |
| `cmd` | - | The first word of the command |
| `ok` | - | `true` if the firmware did the command. `false` if it refused the command. |
| `text` | - | The console answer, or the reason for the refusal, in words |

Some commands add fields to the `ack` record (sections 7.2 and 7.3).

The firmware sends the `ack` record in 100 ms or less after it receives the line (first value). Exception: `dump` sends its `ack` before the dump records (section 7.6).

Examples:

    @{"t":"ack","req":17,"cmd":"set","ok":true,"text":"flash_count = 4"}
    @{"t":"ack","req":18,"cmd":"trig","ok":false,"text":"Refused: the sequencer is not in READY."}

### 7.2 Clock request

Command `clock`. The `ack` record has one more field:

| Field | Unit | Meaning |
| --- | --- | --- |
| `now_us` | us | The `esp_timer` time when the firmware made the record |

Method for the app:

1. Record the computer time T1. Send `@<number> clock`.
2. Receive the `ack` record. Record the computer time T2.
3. The round-trip time is T2 - T1. The controller time `now_us` agrees approximately with the computer time (T1 + T2) / 2.
4. Do this 8 times. Keep the result with the shortest round-trip time.
5. Do it again each 10 s, and at each start of a session.

The error of the relation is approximately half the shortest round-trip time (estimate: 1 ms or less). Nobody measured it.

### 7.3 Settings as a record

Command `get` with a request number. The `ack` record has one more field:

| Field | Unit | Meaning |
| --- | --- | --- |
| `settings` | - | An object with all settings and their values, for example `{"flash_count":3,"flash_width_us":12,...}` |

The names and the units are the names and the units of the firmware README, section "Settings".

### 7.4 Extension of the arm time

In version 1, the firmware refuses `ready` when the sequencer is not in IDLE.

In version 2: if the sequencer is in READY, the command `ready [seconds]` starts the arm time again.

- The arm mode does not change. The command cannot change normal arm to bench arm, or bench arm to normal arm.
- The maximum arm time is 600 s, as in version 1.
- The firmware sends a `state` record with the new `seconds`.
- During a shot or the lock-out, the firmware keeps the command. It applies it when the sequencer goes back to READY.

The arm time stays a safety limit: if the user stops, the strobe disarms at the end of the time. The app sends this command only after a shot or after a key that the user pushes. Section 9 of [the capture app design](capture-app-design.md) gives the rule.

### 7.5 Longer radar history and trigger history

- The radar ring buffer keeps 12 s of data (version 1: 3 s). This is 2400 blocks of 5 ms, approximately 4.6 MB of the 8 MB PSRAM.
- The firmware keeps the detector value of each 5 ms block for the same 12 s. The detector value is the block power divided by the noise floor. This is the value that the firmware compares with `radar_threshold`.
- The firmware keeps the times of the last 64 microphone events. A microphone event is the first falling edge on GPIO18 after 20 ms without an edge (first value). The firmware records the events also when the sequencer is in IDLE. It does not record the edges during the blanking time of the flashes.
- The firmware keeps the times of the last 64 triggers that it ignored (during a shot or during the lock-out), with the source (`radar` or `mic`).

### 7.6 Missed-shot dump

Command `dump [seconds]`. The default is 10 s. The range is 1 s to 10 s.

The firmware sends the data of the last `seconds` before the command:

1. The `ack` record.
2. One `dump` record.
3. The `dump_radar` records, the oldest data first.
4. The `dump_det` records.
5. One `dump_end` record.

The capture does not stop during the dump:

- The radar data continue into the ring buffer.
- The sequencer stays in READY. A shot can occur during the dump. The firmware sends the records of the shot before the next `dump_radar` record. Thus the records of a shot can come between the records of a dump.
- The ring buffer keeps 12 s, and the dump sends a maximum of 10 s. The firmware sends the oldest data first. Thus the new data does not overwrite the data that the firmware did not send, if the link sends 1 s of radar data in 1 s or less. Issue #27 measures the speed of the link.
- If the new data overwrites data that the firmware did not send, the firmware stops the dump. It sends `dump_end` with `complete` `false`.
- The firmware does one dump at a time. It refuses a second `dump` command until the first dump is complete.

The amount of data: 10 s of radar data is 480 000 samples for each channel, 1067 `dump_radar` records, approximately 4.0 MB of text. The time of the transfer is not known. The estimate is 4 s to 7 s.

Record `dump`:

| Field | Unit | Meaning |
| --- | --- | --- |
| `t` | - | `"dump"` |
| `dump` | - | Dump number. It starts at 1 after each start-up. |
| `req` | - | The request number of the command |
| `cmd_us` | us | Time when the firmware received the command |
| `from_us`, `to_us` | us | The time window of the data |
| `state` | - | The state of the sequencer when the firmware received the command (`"idle"`, `"ready"`, `"shot"`, `"lockout"`) |
| `radar` | - | `fs` (Hz), `first_us` (us), `n` (samples for each channel), `missing` (samples that the firmware did not receive; they are 0 in the data), `chunks` (number of `dump_radar` records) |
| `det` | - | `block_us` (5000), `first_us` (us, start of the first block), `n` (number of values), `chunks` (number of `dump_det` records) |
| `mic_us` | us | The times of the microphone events in the window (section 7.5) |
| `ignored` | - | The ignored triggers in the window: a list of objects with `us` (us) and `src` (`"radar"` or `"mic"`) |
| `shots` | - | The shot numbers of the shots that started in the window |
| `settings` | - | The settings at the time of the command, as in section 7.3 |

Record `dump_radar`: the same fields as the `radar` record (section 4.4), but with the field `dump` (the dump number) in place of `id`.

Record `dump_det`:

| Field | Unit | Meaning |
| --- | --- | --- |
| `t` | - | `"dump_det"` |
| `dump` | - | Dump number |
| `seq`, `of` | - | Number of this chunk, from 0, and number of chunks |
| `first_us` | us | Start of the first block of this chunk |
| `v` | - | Detector values, rounded to 0.01. Maximum 400 values in one record. |

Record `dump_end`:

| Field | Unit | Meaning |
| --- | --- | --- |
| `t` | - | `"dump_end"` |
| `dump` | - | Dump number |
| `complete` | - | `true` if the firmware sent all records |
| `reason` | - | `null`, or why the dump stopped, in words |
| `radar_chunks`, `det_chunks` | - | Number of records that the firmware sent |
| `send_ms` | ms | Time from the `dump` record to the `dump_end` record |

### 7.7 Detector values in the shot record

The `radar` object of the `shot` record gets two more fields:

| Field | Unit | Meaning |
| --- | --- | --- |
| `det_first_us` | us | Start of the first 5 ms block in the radar window |
| `det` | - | The detector value of each block in the radar window, rounded to 0.01 |

With the default window (150 ms), this is 30 values.

### 7.8 Changes to hello

| Field | Unit | Meaning |
| --- | --- | --- |
| `proto` | - | `2` |
| `now_us` | us | The `esp_timer` time when the firmware made the record |
| `ring_s` | s | The length of the radar ring buffer: 12 |

The app refuses a controller with `proto` less than 2. It tells the user to load the firmware again.

### 7.9 Items that are open

- The speed of the link for long transfers. Issue #27 measures it. If the link cannot send 1 s of radar data in 1 s, the dump becomes shorter, or the firmware stops the ring buffer during the dump.
- The time between the microphone edges of one impact. The value 20 ms is a first value.
- The firmware README must give the new commands when the firmware has them.
