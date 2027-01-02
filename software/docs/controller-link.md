# FlopShot controller link, protocol versions 1, 2, 3, 4, 5, 6, 7, 8, 9, 10 and 11

Applies to: controller firmware 0.3.0 (protocol version 1, sections 2 to 6), controller firmware 0.4.0 (protocol version 2, sections 2 to 7), controller firmware 0.5.0 (protocol version 3, sections 2 to 8), controller firmware 0.6.0 and 0.6.1 (protocol version 4, sections 2 to 9; section 9.5 gives the changes of 0.6.1), controller firmware 0.7.0 (protocol version 5, sections 2 to 10), controller firmware 0.8.0 (protocol version 6, sections 2 to 11) and controller firmware 0.9.0, 0.10.0 and 0.11.0 (protocol version 7, sections 2 to 12; 0.10.0 changes no record and no command; section 12.4 gives the changes of 0.11.0) and controller firmware 0.12.0 (protocol version 8, sections 2 to 13) and controller firmware 0.13.0 (protocol version 9, sections 2 to 14) and controller firmware 0.14.0 (protocol version 10, sections 2 to 15) and controller firmware 0.15.0 and 0.15.1 (protocol version 11, sections 2 to 16) and controller firmware 0.16.0 (protocol version 11, sections 2 to 17).

## 1. About this document

This document gives the records that the controller firmware sends to the computer.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.

**The link check ran on hardware on 12 December 2026**, with firmware 0.6.0 (protocol 4) on the controller board alone (no timing and strobe board), on Windows: the `hello` record, 50 `clock` requests, `get`, a dump of 10 s and a `stop` during the dump were correct ([firmware README](../firmware/README.md), section "First run on hardware"). Later, firmware 0.13.0 (protocol 9) ran with the app on a timing and strobe board of revision N: watch flashes and calibration frames on 28 December 2026, and 13 real shots with club flashes on 29 December 2026 (issues #527, #528 and #546). There is no recorded test on hardware of the `fault` record, the `dump_gated` record and the microphone blank of section 9. The firmware build has no errors and no warnings.

Sections 2 to 6 give version 1, which firmware 0.3.0 has. Section 7 gives the changes of version 2, which firmware 0.4.0 has. Version 2 keeps all records of version 1. Other documents refer to the sections 7.1 to 7.8, so the text of version 2 stays in section 7. Section 8 gives the changes of version 3, which firmware 0.5.0 has. Version 3 keeps all records, fields and commands of version 2. Section 9 gives the changes of version 4, which firmware 0.6.0 and 0.6.1 have. Version 4 keeps all records, fields and commands of version 3. Section 10 gives the change of version 5, which firmware 0.7.0 has. Version 5 keeps all records, fields and commands of version 4 and adds one form of the command `ready`. Section 11 gives the changes of version 6, which firmware 0.8.0 has. Version 6 keeps all records, fields and commands of version 5. Section 12 gives the change of version 7, which firmware 0.9.0, 0.10.0 and 0.11.0 have. Version 7 keeps all records, fields and commands of version 6. Section 13 gives the changes of version 8, which firmware 0.12.0 has. Version 8 keeps all records, fields and commands of version 7. Section 14 gives the changes of version 9, which firmware 0.13.0 has. Version 9 keeps all records, fields and commands of version 8. Section 15 gives the changes of version 10, which firmware 0.14.0 has. Version 10 keeps all records, fields and commands of version 9. Section 16 gives the changes of version 11, which firmware 0.15.0 has. Version 11 keeps all records, fields and commands of version 10.

## 2. Connection

- The link uses the USB port of the ESP32-S3. This is the same port as the console.
- The port is a USB serial port (USB Serial/JTAG). The baud rate has no effect.
- The firmware sends lines. A line ends with CR and LF.
- A machine record is one line. The line starts with `@`. One JSON object follows the `@`.
- Console text for persons never starts with `@`.
- The firmware sends an empty line before each record. Thus the `@` is at the start of a line also after a console prompt. Ignore empty lines.
- Each line has less than 4000 characters. From protocol version 8: less than 5000 characters (section 13.2).
- Ignore all lines that do not start with `@`.
- Ignore a line that is not a correct JSON object. The port can lose characters if the computer does not read the data quickly. The firmware does not repeat a record.
- Ignore the fields that you do not know. A later version can add fields.

The computer sends commands as console text, for example `set flash_count 4` or `ready bench 60`. The firmware README gives the commands. The answers to the commands are console text, not records.

A controller can stop its answers while the port stays open. The app finds this condition as follows (issue #426). The times were measured with the simulated controller, not with hardware.

- The connection is complete when the app has the `hello` record (it sends `info`) and, from protocol version 2, the clock relation (section 7.2).
- Complete connection: the app measures the clock relation each 10 s. One measurement is 8 `clock` requests. If 2 measurements, one after the other, get no `ack`, the controller does not answer. The port closes 19 s after the last good clock measurement (approximately 9 s after the first request without an `ack`). That is 10 s to 19 s after the controller stops its answers. The link is ready again approximately 2 s after the controller answers again. A write to the port that times out is also a failed measurement. A refused request (`ok` false) is an answer, and a `hello` record is an answer. All other records are not an answer: if a controller sends records but no `ack` of `clock` in the time-out, the app closes the port, and the records that come while the port is closed are lost. Protocol version 1 has no `clock` request, thus the app does not find the condition in a complete connection.
- Connection that is not complete: the app tries again 2 s after a failed try (no `hello` record after 3 `info` commands, or no `ack` of `clock`). After 2 failed tries, the controller does not answer.
- Then the app closes the port, waits 2 s, opens the port and starts a new connection. It continues until the controller answers. The requests that wait for an `ack` fail when the port closes. It is not known if the controller did those commands.
- The user can ask for a new connection. The app then closes the port and opens it again without the wait of 2 s. From the request on, the app sends no line on the old connection.
- The tool `flopshot-link-check` and the firmware update do not close the port for this condition.
- On Windows, the serial port library can report a read error when the read did not fail (issue #538). The app does not close the port for 5 or fewer of these errors, one after the other. A correct read starts the count again. If the connection is lost, the log and `events.jsonl` give the cause and the number of these errors (issue #545).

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
| `proto` | - | Protocol version. This section is version 1. |

Example:

    @{"t":"hello","fw":"0.3.0","proto":1}

Section 7.8 gives the fields that version 2 adds. Section 12 gives the fields that version 7 adds.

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
    @{"t":"state","state":"idle","reason":"The strobe is disarmed (the arm time ended, or a disarm occurred)."}

Firmware 0.3.0 sent "(the arm time ended, or a disarm or a fault occurred)" in the last example. Firmware 0.4.0 sends the text of the example. If a fault caused the disarm, firmware 0.4.0 sends the fault message and `fault` `true` (section 7.8).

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
| `flash_us` | us | Start of each flash. Empty if the firmware gave no flash. Version 8: the ball flashes only, not the club flashes (section 13.2). |
| `flash_error` | - | Why the firmware gave no flash, in words. `null` if the flashes occurred, or if a `stop` came before them. |
| `flash` | - | The flash settings of this shot: `count` (the number of flashes for each camera trigger), `width_us` (us), `period_us` (us, start to start), `delay_us` (us, from "both shutters open" to the first flash) |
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
| `flashes_in_exposure` | `true` if each flash was between the open edge and the close edge of the two cameras. Version 8: `null` with `camera_sync` `"delay"` (section 13.3). |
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

## 7. Protocol version 2

**Status: implemented in firmware 0.4.0.** Firmware 0.4.0 did not run on hardware. With firmware 0.6.0, the link check of 12 December 2026 ran the `hello` record, the `clock` and `get` requests, the dump of 10 s and a `stop` during the dump on the controller board alone (section 1). On 28 and 29 December 2026 the app used the arm, the settings, the shot records and the missed-shot dump with firmware 0.13.0 on a board of revision N (issues #527, #544 and #546). Issue #27 added the functions to the firmware. Issue #22 is the record of this specification. The text stays in this section, because other documents refer to the sections 7.1 to 7.8. Section 7.10 gives the details of firmware 0.4.0.

The capture app needs these functions. Version 2 keeps all records of version 1. It adds commands, records and fields.

| Change | Why the capture app needs it |
| --- | --- |
| 7.1 Requests with a number | The app must know if a command succeeded, without reading console text. |
| 7.2 Clock request | The app must convert controller times to computer times. It uses them to find the camera frames of a shot. |
| 7.3 Settings and ranges as a record | The app must show the settings with their limits, and save the settings of each shot. |
| 7.4 Extension of the arm time | The user hits one ball every 10 s to 20 s. The strobe must stay armed while the user hits, and disarm when the user stops. |
| 7.5 Longer radar history and trigger history | The app must show why the controller did not see a shot. |
| 7.6 Missed-shot dump | The user reports a missed shot after the shot. The controller sends the last 10 s of data. The capture continues during the transfer. |
| 7.7 Changes to the shot records | The data set for the training of the club detection. The settings of each shot. |
| 7.8 Changes to `hello` and `state` | The app finds a restart of the controller, and a fault when the `fault` line is lost. |

### 7.1 Requests with a number

The app sends a command with a request number in front of it:

    @<number> <command>

- `<number>` is 1 to 999999. The app selects it. Each request has a different number.
- `<command>` is the same text as the console command, for example `set flash_count 4`.
- The line ends with LF. The firmware also accepts CR LF. The maximum length of the line is 127 characters.
- The firmware does the command. Then it sends one `ack` record.
- A command without `@<number>` is a console command for persons. It operates as in version 1. It gives no `ack` record.

Record `ack`:

| Field | Unit | Meaning |
| --- | --- | --- |
| `t` | - | `"ack"` |
| `req` | - | The request number |
| `cmd` | - | The first word of the command. Empty if the request has no command or is too long (section 7.10). |
| `ok` | - | `true` if the firmware did the command. `false` if it refused the command. |
| `text` | - | The console answer, or the reason for the refusal, in words. Maximum 1000 characters. If the answer is longer, the firmware cuts it and adds `...`. |

Some commands add fields to the `ack` record (sections 7.2 and 7.3).

Usual time to the `ack` record, from the end of the received line, when the port is not busy (first values):

| Commands | Time |
| --- | --- |
| `flash`, `flashtest`, `hold`, `selftest`, `radar restart` | 1 s or less |
| `dump` | 100 ms or less. The `ack` comes before the dump records (section 7.6). |
| All other commands | 100 ms or less |

Longest time to the `ack` record, when a slow dump holds the port (issue #429). The values come from the firmware source, not from a measurement:

- A record waits a maximum of 600 ms for the port (`LINK_LOCK_WAIT_MS`) and has a maximum of 200 ms to write its line (`LINK_WRITE_MS`): 800 ms together. After that time the firmware drops the record, and the `ack` does not come.
- A command writes its console text before its `ack`. One dump line holds the console output for a maximum of 500 ms (`DUMP_STALL_MS`). `clock` and `get` write no console text when they have a request number.

| Commands | Longest time | Time-out of the app (400 ms margin) |
| --- | --- | --- |
| `ready` (all forms): an extension sends its `state` record before the text and the `ack` | 800 + 500 + 800 = 2100 ms | 0.5 s, shorter on purpose (see below) |
| `stop`, `disarm` | 500 + 800 = 1300 ms | 0.5 s, shorter on purpose (see below) |
| `set` of a watch setting, a setting of the club detector or a club flash setting: it waits up to 2.5 s for IDLE (sections 8.1, 12.4, 13.1 and 14.1) | 2500 + 500 + 800 = 3800 ms | 4.2 s |
| `flash`, `flashtest`, `hold`, `selftest`, `radar restart` | 1000 + 500 + 800 = 2300 ms | 2.7 s |
| All other commands, also `dump` | 500 + 800 = 1300 ms | 1.7 s |
| `ball present` (section 8.6) | 4.0 s (first value) | 4.4 s. The arm manager of the app uses 4.5 s. |
| `clock` in the clock measurement of the app (section 7.2) | 800 ms | 0.5 s |

- **The app waits only 0.5 s for the `ack` of `stop` and of each form of `ready`** (decision of the owner, issue #429). This is shorter than the longest time of the firmware on purpose:
  - If the line `stop` is lost, the strobe stays armed until the app sends `stop` again. The app does this only after the time-out. A second Stop of the user does not go before that.
  - If the `ack` and the `state` record of a `ready` are lost, the app shows "Not armed" until the time-out while the strobe is armed. A session end waits for the arm command on its way before it sends its `stop`.
  - The cost: during a slow dump the `ack` can come after the time-out, although the controller did the command. After such a `stop`, the app sends `stop` a second time, which does no damage. After such a `ready`, the app tells that the controller did not confirm, and the user pushes R again.
  - The firmware update waits 1.7 s for the `ack` of its `stop`. It sends this `stop` one time, and only to a controller that is not armed.
- The time-out of `clock` in the clock measurement is shorter than its longest time on purpose. A late `ack` gives a bad measurement, and this time-out decides when the app finds a controller that does not answer (section 2). Thus a clock measurement during a very slow dump can fail.
- These times are not in the table: the time of a command that the console does before this one, the wait for the end of a flash sequence (`stop`, `disarm`, `ready`, `status`: a maximum of 500 ms, approximately 13 ms with the default settings), the wait of a second or later line of console text for one more dump line, and the wait of an extension for a `state` record that the sequencer sends at the same time (`s_rec_mx` in `shot.c`: a maximum of 800 ms, or 1300 ms if the sequencer also writes console text). They add to the longest time only if they occur in the same command as the longest wait for the port.
- `ball present`: the firmware refuses after approximately 3 s without an answer of the sequencer. Its text and its `ack` can then need 1300 ms more. Thus on a very slow link the longest time is near the time-out of the app, or a little longer. The app then sends `ball absent` ([the capture app design](capture-app-design.md), section 12).
- If the time-out ends, the app does not know if the controller did the command.

Examples:

    @{"t":"ack","req":17,"cmd":"set","ok":true,"text":"flash_count          4            (1 to 16) flashes per shot\u000aThe value applies from the next shot."}
    @{"t":"ack","req":18,"cmd":"trig","ok":false,"text":"Refused: The sequencer is IDLE. Type 'ready bench 60' or 'ready' first."}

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
5. Do it again each 10 s, at each start of a session, and after each restart of the controller (section 7.8).

The error of the relation is approximately half the shortest round-trip time (estimate: 1 ms or less). Nobody measured it.

### 7.3 Settings and ranges as a record

Command `get` with a request number. The `ack` record has two more fields:

| Field | Unit | Meaning |
| --- | --- | --- |
| `settings` | - | An object with all settings and their values, for example `{"flash_count":3,"flash_width_us":12,...}` |
| `ranges` | - | An object with the limits of each setting: `[minimum, maximum]` for a number, or the list of the permitted values, for example `{"flash_count":[1,16],"camera_sync":["strobe","delay"],...}` |

The names and the units are the names and the units of the firmware README, section "Settings".
The `text` field of this `ack` record is empty. Thus the line stays short.

### 7.4 Extension of the arm time

In version 1, the firmware refuses `ready` when the sequencer is not in IDLE.

Version 2 adds these rules. The firmware enforces them. They do not depend on the app.

| Command | Sequencer state | Result |
| --- | --- | --- |
| `ready [seconds]` | IDLE | Normal arm, as in version 1. This starts an arm session. |
| `ready bench [seconds]` | IDLE | Bench arm, as in version 1. This starts an arm session. |
| `ready [seconds]` | Normal arm (READY, a shot, or the lock-out) | User extension: a new arm time from now. |
| `ready auto [seconds]` | Normal arm (READY, a shot, or the lock-out) | Automatic extension: a new arm time from now, but not later than `auto_limit_s` after the last user extension (or the start of the arm session). Refused if that time has passed. |
| `ready auto [seconds]` | IDLE | Refused. An automatic extension cannot start an arm. |
| `ready extend [seconds]` (version 5) | Normal arm (READY, a shot, or the lock-out) | User extension: a new arm time from now, the same as `ready [seconds]` in this state. |
| `ready extend [seconds]` (version 5) | IDLE | Refused. An extend-only command cannot start an arm. |
| `ready ...` (any, also `ready extend`) | Bench arm | Refused. A bench arm cannot be extended. |
| `ready bench ...` | Normal arm | Refused. The mode cannot change. |

- The two rows of `ready extend` are protocol version 5 (firmware 0.7.0). Section 10 gives the details. The firmware of versions 2 to 4 refuses this form in each state.
- The maximum arm time is 600 s, as in version 1.
- The firmware applies an extension immediately, also during a shot or the lock-out. The extension only sets a new end time for the arm. It does not change the other strobe rules. The bank monitor continues.
- New setting `auto_limit_s`: default 3600, range 0 to 3600. 0 disables the automatic extension.
- The firmware sends a `state` record with the new `seconds` after each extension.

The result: while the user hits real shots, the strobe stays armed for a maximum of `auto_limit_s` after the last key of the user. When the user stops, the strobe disarms at the end of the arm time (300 s with the default of the app). The rule for `ready auto` in the app is in section 9 of [the capture app design](capture-app-design.md).

Rule R5 of the firmware README and section 4 of [the hardware interface document](hardware-interface.md) give these rules (firmware 0.4.0).

### 7.5 Longer radar history and trigger history

- The radar ring buffer keeps 16 s of data (version 1: 3 s). This is 3200 blocks of 5 ms, approximately 6.2 MB of the 8 MB PSRAM. With the two window buffers (0.6 MB), the PSRAM use is approximately 6.8 MB.
- The firmware keeps the detector value of each 5 ms block for the same 16 s. The detector value is the block power divided by the noise floor. This is the value that the firmware compares with `radar_threshold`. Firmware 0.11.0: the value is the value of the selected detector (section 12.4).
- The firmware keeps the times of the last 64 microphone events. A microphone event is a falling edge on GPIO18. After each event, the firmware ignores the pin for 20 ms (first value). Then it listens again. Thus one impact gives one event, and the interrupt stays off for most of the time. The firmware records the events also when the sequencer is in IDLE. It does not record the edges during the blanking time of the flashes. Firmware 0.6.0 records a mark for some of these edges (section 9.3).
- The firmware keeps the times of the last 64 triggers that it ignored (during a shot or during the lock-out), with the source (`radar` or `mic`).

### 7.6 Missed-shot dump

Command `dump [seconds]`. The default is 10 s. The range is 1 s to 10 s.

The firmware sends the data of the last `seconds` before the command:

1. The `ack` record.
2. One `dump` record.
3. The `dump_radar` records, the oldest data first.
4. The `dump_det` records.
5. One `dump_end` record.

The firmware does the dump in a separate task, not in the console task. Thus:

- The commands continue to operate during the dump.
- A request `@N stop` or `@N disarm` disarms the strobe before the firmware writes to the port. Thus the disarm does not wait for the link. The `ack` record can wait for the link.
- A `stop` or `disarm` that a person types can wait for the console output: the firmware echoes each character. If the computer does not read the port, this wait is approximately 1 s (one stalled dump line and the `dump_end` line). Issue #27 measures the time of `stop` during a dump.
- The radar data continue into the ring buffer.
- The sequencer continues. A shot can occur during the dump. The lines of the shot and the lines of the dump can come in any order. The app uses the fields `id` and `dump` to separate them.

Other rules:

- If the strobe monitor finds a fault, the firmware stops the dump. It sends `dump_end` with `complete` `false`.
- One line of the dump holds the port for a maximum of 500 ms. If the line needs more time, the firmware stops the dump. The other records (`fault`, `state`, the shot records, `ack`) wait a maximum of 600 ms for the port. Thus a slow line of the dump does not cause the firmware to drop them.
- The ring buffer keeps 16 s, and the dump sends a maximum of 10 s, the oldest data first. Thus the new data overwrites data that the firmware did not send only if the transfer takes more than 16 s. The link must send 10 s of radar data in 16 s: approximately 250 kB/s. Issue #27 measures the speed of the link.
- If the new data overwrites data that the firmware did not send, the firmware stops the dump. It sends `dump_end` with `complete` `false`.
- The firmware does one dump at a time. It refuses a second `dump` command until the first dump is complete.

The amount of data: 10 s of radar data is 480 000 samples for each channel, 1067 `dump_radar` records, approximately 4.0 MB of text (approximately 396 kB for each second of data). The link check of 12 December 2026 measured the transfer with the controller board alone (firmware 0.6.0): 10 s of radar data in 12.0 s (291 kB/s). This is one run on one computer.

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
| `v` | - | Detector values (section 7.7). Maximum 200 values in one record. |

Record `dump_end`:

| Field | Unit | Meaning |
| --- | --- | --- |
| `t` | - | `"dump_end"` |
| `dump` | - | Dump number |
| `complete` | - | `true` if the firmware sent all records |
| `reason` | - | `null`, or why the dump stopped, in words |
| `radar_chunks`, `det_chunks` | - | Number of records that the firmware sent |
| `send_ms` | ms | Time from the `dump` record to the `dump_end` record |

### 7.7 Changes to the shot records

Detector values:

- A detector value is rounded to 0.01. The maximum value that the firmware sends is 9999.99. A larger value is sent as 9999.99.
- The values are for the 5 ms blocks that are fully in the radar window.

New record `shot_det`, after the `radar` records of the shot and before `shot_end`:

| Field | Unit | Meaning |
| --- | --- | --- |
| `t` | - | `"shot_det"` |
| `id` | - | Shot number |
| `seq`, `of` | - | Number of this chunk, from 0, and number of chunks |
| `first_us` | us | Start of the first block of this chunk |
| `v` | - | Detector values. Maximum 200 values in one record. |

With the default window (150 ms), the shot has 29 to 30 values and one `shot_det` record.

New fields in the `shot` record:

| Field | Unit | Meaning |
| --- | --- | --- |
| `radar.det_chunks` | - | Number of `shot_det` records that follow |
| `settings` | - | All settings for this shot, as in section 7.3 |
| `camera_trigger_us` | us | The time of each camera trigger of the shot (a list). The first value is the same as `camera_us`. |
| `frame_flash_us` | us | For each camera trigger, the list of the flashes in that exposure |

Settings for more than one frame (plan for a test, shot record format, section 5.7). Issue #27 does not need to make them. Issue #42 makes them if the test is necessary.

| Name | Default | Range | Unit | Function |
| --- | --- | --- | --- | --- |
| `frames` | 1 | 1 to 4 | - | Camera triggers for each shot. Each camera trigger gets `flash_count` flashes. |
| `frame_period_us` | 10000 (first value) | 5000 to 100000 | us | From one camera trigger to the next. It must be more than the minimum frame time of the camera. |
| `flash_offsets_us` | empty | - | us | Optional list, for example `0,1200,3000`: the start of each flash after the first flash, in place of `flash_period_us`. Different intervals show the sequence of the images. |

The strobe rules apply to each flash sequence: a maximum of 16 flashes, a maximum of 500 ms from the first flash to the last flash, and 400 us or more from the end of one flash to the start of the next. From firmware 0.10.0, the flashes of all the sequences together are also 32 or less in each interval of 500 ms (rule R15, [the firmware README](../firmware/README.md), section "Strobe rules in the firmware"). Thus a shot can have two sequences: 16 flashes for the club and 16 flashes for the ball.

**CAUTION: MORE FLASHES FOR EACH SHOT GIVE MORE INFRARED RADIATION. BEFORE THE FIRST USE OF MORE THAN ONE FRAME, DO THE EXPOSURE CALCULATION OF [THE SAFETY DOCUMENT](../../docs/safety.md) AGAIN FOR THE NEW FLASH PATTERN.**

New field in the `shot_end` record: `det_chunks`, the number of `shot_det` records that the firmware sent.

Sequence of one shot in version 2:

1. `shot`
2. `radar` with `seq` 0 to `of` - 1
3. `shot_det` with `seq` 0 to `of` - 1
4. `shot_end`

### 7.8 Changes to hello and state

`hello`:

| Field | Unit | Meaning |
| --- | --- | --- |
| `proto` | - | `2` |
| `now_us` | us | The `esp_timer` time when the firmware made the record |
| `boot` | - | A random 32-bit number that the firmware selects at each start-up. It does not change until the next start-up. |
| `ring_s` | s | The length of the radar ring buffer: 16 |

Version 7 adds `reset` and `failed` (section 12).

- The firmware sends `hello` at start-up and after the command `info`. Thus `hello` alone does not show a restart. A different `boot` value shows a restart.
- The app refuses a controller with `proto` less than 2 or without `proto`. It tells the user to load the firmware again.
- The app refuses a controller with `proto` later than the app knows (issue #429). It tells the user the two versions, and to update the app or to load a firmware that the app knows. Thus each new protocol version needs an app that knows it, also if the version only adds fields. [The compatibility table](compatibility.md) gives the versions.
- After a refusal the app closes the port and does not open it again until the user tells it to connect again. The firmware update of the app still operates. The tool `flopshot-link-check` and the firmware update have no upper limit: the update can replace a firmware that the app refuses.

`state` with `state` `"idle"` has one more field:

| Field | Unit | Meaning |
| --- | --- | --- |
| `fault` | - | `true` if a fault of the strobe monitor caused the disarm. Then `reason` has the fault message. |

The `fault` record can be lost if the computer does not read the port (section 2). The `state` record gives the app a second signal.

### 7.9 Items that are open

- The speed of the link for long transfers. Measured on 12 December 2026 with the controller board alone (firmware 0.6.0): 10 s of radar data in 12.0 s (291 kB/s). This is one run on one computer. On a different computer, measure it with `dump 10` (`send_ms` in `dump_end`). If the link cannot send 10 s of radar data in 16 s, the dump stops before its end: `complete` is `false`, the newest radar data is absent, and all the detector values are absent, because they come last. This occurred in the two missed-shot dumps of 29 December 2026 (firmware 0.13.0, the app with cameras in stream mode): 1032 and 1035 of 1067 radar records (issue #544). The capture does not stop during a dump.
- The time of `disarm` during a dump is not measured. Measure it on the board. The time of `stop` during a dump is measured (12 December 2026, firmware 0.6.0, the controller board alone, one run on one computer): the `ack` came in 42 ms.
- The time that the firmware ignores GPIO18 after a microphone event. The value 20 ms is a first value.
- The time limit of one line of a dump (500 ms) is a first value. The wait of the other records for the port (600 ms) must stay longer than this limit. If you change one value, change the other value.
- The settings for more than one frame (section 7.7) are issue #42.
- The firmware README and section 4 of [the hardware interface document](hardware-interface.md) have the rules of section 7.4 (firmware 0.4.0).

### 7.10 Details of firmware 0.4.0

These details are not in the sections 7.1 to 7.8. The app can use them.

Requests (section 7.1):

- The firmware does not echo a line that starts with `@`, and it shows no prompt after it. The answer of the command also goes to the console as text.
- The number must come immediately after the `@`, and a space must follow it. A line that starts with `@` but has no correct number (1 to 999999) gives no `ack` record. The console shows the reason.
- A request with no command (`@9`) gives an `ack` record with `ok` `false`, an empty `cmd` and the text "Refused: The request has no command.". A command that the firmware does not know gives `ok` `false` and the text "Refused: The command 'x' is not known. Type 'help'.".
- A request line longer than 127 characters gives an `ack` record with `ok` `false` and an empty `cmd`.
- `cmd` has a maximum of 32 characters.
- `text`: the firmware removes CR and the line breaks at the end. A line break in the text is `\u000a`. Other control characters become `?`. The text also stops at 3000 characters after the JSON escapes. If the firmware cuts the text, the text ends with `...`.
- An `ack` record with more fields (`clock`, `get`) always has an empty `text`. `get` with a request number does not show the table on the console.
- `ok` is `false` also when a command operated but reported a failure, for example `selftest` with the result FAIL.
- The output of `help` does not go into `text`.

Extension of the arm time (section 7.4):

- The new arm time replaces the old end time, also if it is shorter.
- An automatic extension near the limit gives a shorter arm time: the end time is never later than `auto_limit_s` after the last user extension. The `state` record and the `ack` text give the arm time that the firmware applied, in whole seconds, rounded up. Thus the strobe never stays armed longer than `seconds`. The firmware refuses an automatic extension if less than 1 s remains to `auto_limit_s` after the last user extension. Thus the strobe stays armed for a maximum of `auto_limit_s` after the last key of the user when only automatic extensions follow.
- If a flash sequence runs, the extension waits for its end (500 ms maximum).
- The `state` record of an extension comes before the `ack` record. A `state` record with `idle` that follows a disarm never comes before the `state` record of an extension that the firmware did before the disarm.

History (section 7.5):

- The firmware records no microphone events in the first 5 s after start-up.
- The list of ignored triggers does not have the command `trig`. The firmware counts an ignored `trig` in `ignored_triggers` only.
- The detector value of a 5 ms block is 0 until the noise floor exists (the first block after the start or a restart of the radar clocks). Firmware 0.11.0 with detector v1: the first 20 blocks that the firmware does not ignore (section 12.4).

Dump (section 7.6):

- `req` is `null` if the command had no request number.
- `cmd_us` is the time of the end of the received line. `to_us` is `cmd_us`. `from_us` is `cmd_us` - `seconds` x 1000000.
- The firmware waits a maximum of 300 ms for the radar data up to `to_us`. Then it sends the dump.
- If the window starts before the start-up of the controller, the radar data starts at the first sample. If the ring has no data, `radar.n` is 0, `radar.first_us` is `null` and `radar.chunks` is 0.
- `det.first_us` is the start of the first block that is fully in the window. The `dump_det` records have the values of the blocks that are fully in the radar data of the dump.
- Limits of the lists, so that the line has less than 4000 characters: `mic_us` 64 (all events of the ring), `ignored` 32, `shots` 24. If the window has more ignored triggers or shots, the record has the newest ones. Firmware 0.6.0 sends a maximum of 31 ignored triggers (section 9.3).
- `shots` has the shots with `trigger_us` in the window.
- `radar_chunks` and `det_chunks` in `dump_end` are the records that the firmware wrote completely to the port.
- The reasons in `dump_end` are: "The strobe monitor found a fault.", "New radar data overwrote data that the firmware did not send.", "The link stalled: one line took more than 500 ms, or no computer read the port.", "The link was busy for more than 2 s." and "A line was too long (firmware error).".
- If no computer is connected to the USB port, the dump stops at the first line.
- `dump_end` can come without a `dump` record. This occurs if new radar data overwrote the data of the window before the firmware started to send it, or if the firmware cannot send the `dump` record (the link stalled, or the link was busy for more than 2 s). Then `radar_chunks` and `det_chunks` are 0. Also `dump_end` can be lost if the computer does not read the port.
- Times of the port: one line of a dump holds the port for a maximum of 500 ms. A different record waits a maximum of 600 ms for the port and then a maximum of 200 ms to write its line. If a record did not go out, the next records do not wait for space until a line goes out. A line of a dump that stalls does not change these times for the next record.

Shot records (section 7.7):

- The firmware gives one camera trigger for each shot. `camera_trigger_us` has one value, the same as `camera_us`. `frame_flash_us` has one list: the same values as `flash_us` (an empty list if the firmware gave no flash).
- The `settings` of a `shot` record are the settings at the trigger of the shot.
- If a block is missing in the radar window, the detector values after the gap have no value for that block. Then the time of value k is not `first_us` + k x 5000 us. The `shot` record shows this with `missing` not 0.

`hello` and `state` (section 7.8):

- `boot` comes from the random number generator of the ESP32-S3 with Wi-Fi and Bluetooth off. ESP-IDF uses the internal 8 MHz oscillator as the noise source in this condition. The value is not certified as random. If it is random, two start-ups give the same value with a probability of 1 in 4 294 967 296.
- `fault` is `true` if the strobe monitor reported a fault during the arm session (then `reason` is the text of the `fault` record), or if the strobe module has a latched fault (then `reason` starts with "The strobe module has a fault:").

## 8. Protocol version 3

**Status: implemented in firmware 0.5.0. The watch frames and the watch flashes ran on a board of revision N on 28 December 2026 with firmware 0.13.0 (issue #528). There is no recorded test of `ball present` on a board.** Issues #53 and #54 are the source. The lead fixed the details in the contract of the tee watcher build (8 December 2026).

The capture app uses version 3 for the tee watcher: it finds the ball on the tee in camera frames, and the strobe flashes only after the app found the ball. Version 3 keeps everything of version 2. It adds settings, rules, commands, records and fields only.

- `hello`: `fw` `"0.5.0"`, `proto` `3`.
- The default values of the new settings switch the new functions off. Firmware 0.5.0 with the default values operates as firmware 0.4.0. The records then have the new fields with the values `null`, `false` and empty lists.

| Change | Why the capture app needs it |
| --- | --- |
| 8.1 New settings | The app sets the watch frames and the ball gate before each arm. |
| 8.2 New strobe rules R11, R12, R13 | The firmware enforces the limits of the watch flashes and the gate itself. |
| 8.3 Watch frames | In trigger mode, a camera gives a frame only when the board triggers it. The watch frames let the app see the tee between shots. A watch flash lets the app see the ball through the 850 nm filter. |
| 8.4 New commands | The app tells the firmware that the ball is on the tee (`ball present`), or not (`ball absent`). |
| 8.5 Records | The app knows the state of the gate, the times of the watch frames and the gated triggers. |

### 8.1 New settings

`set`, `get` and the `get` ack record (section 7.3) have five more settings:

| Name | Default | Range | Unit | Function |
| --- | --- | --- | --- | --- |
| `watch_hz` | 0 | 0 to 20 | Hz | Watch frames per second. 0: no watch frames. |
| `watch_flash_div` | 0 | 0 to 20 | - | A watch flash on every Nth watch frame (frame index 0, N, 2N ...). 0: no watch flashes. |
| `watch_flash_width_us` | 12 | 1 to 40 | us | Time of one watch flash |
| `ball_gate` | 0 | 0 or 1 | - | 1: in a normal arm, a trigger starts a shot only while the gate is open |
| `ball_hold_s` | 120 | 10 to 600 | s | The gate closes after this time if no shot starts |

- These five settings change only in IDLE. Otherwise the firmware refuses the `set` with the text "Refused: change the watch settings while the strobe is disarmed."
- If `watch_hz` and `watch_flash_div` are both more than 0, `watch_flash_div` x `period_us` must be 101000 us or more (`period_us` = 1000000 / `watch_hz`, an integer). Thus the lit frames are more than 100 ms apart, and exactly 10 watch flashes per second is refused. The firmware refuses a `set` that breaks this rule with the current value of the other setting. Lower the rate first. For example, from `watch_hz` 19 and `watch_flash_div` 0, the firmware refuses `set watch_flash_div 1` and accepts `set watch_flash_div 2` (105262 us, 9.5 watch flashes per second). It refuses `watch_hz` 20 with `watch_flash_div` 2 (100000 us).
- With the tee watcher on, and in an arm for the setup light ([capture app design](capture-app-design.md), section 7.3), the app uses `watch_hz` 19, `watch_flash_div` 2, `ball_gate` 1 and `ball_hold_s` 120. `watch_flash_width_us` is 12 with cameras in trigger mode and 40 with cameras in stream mode. If the watch flashes are off, `watch_flash_div` is 0, and in stream mode `watch_hz` is also 0. With the tee watcher off, `ball_gate`, `watch_hz` and `watch_flash_div` are 0.
- After `stop`, the sequencer sends its last records before it is IDLE. A `set` of a watch setting in this time waits up to 2.5 s for IDLE, if the strobe is disarmed. Then the firmware does the `set`, or refuses it. **Thus the `ack` of a `set` of a watch setting can come up to 2.5 s after the command (plus the time of the link).** The app waits 4.2 s for the `ack` (section 7.1). During this wait the console does not read commands. Nothing can arm in this time, because the strobe is disarmed and only the console arms.
- The defaults switch the functions off.

### 8.2 New strobe rules

These rules are also in the firmware README, section "Strobe rules in the firmware". The hardware limits do not change. Rules R1 to R10 do not change. Rule R14 (calibration frames, protocol version 6) is in section 11.2.

- **R11. Watch flash.** One watch flash for one watch frame. The width is 1 us to 40 us. Only in a normal arm: never in bench arm, never in IDLE. The start of one watch flash to the start of the next is a minimum of 100 ms (10 watch flashes per second at most). R3 (400 us to any flash) also applies. The strobe module enforces R11 itself, with a new function. The settings alone are not the protection.
- **R12. Ball gate.** With `ball_gate` 1, in a normal arm, a radar trigger, a microphone trigger or `trig` starts a shot only while the gate is open. A trigger while the gate is closed does not start a shot: the firmware counts it as gated (section 8.5). The gate opens only with `ball present`. The gate closes at: the start of a shot, `ball absent`, `ball_hold_s`, the end of the arm, `stop`, `disarm`, a fault, a restart. Bench arm has no gate (`ball_gate` does not apply).
- **R13. Watch frames.** The watch frames run only while all of these conditions are true: normal arm, the sequencer is in READY (not a shot, not the lock-out), `ball_gate` 1, the gate is closed, `watch_hz` is more than 0. The watch frames stop before the gate opens.

The new function of the strobe module is `const char *strobe_watch_flash(uint32_t width_us, strobe_record_t *rec)`. It gives one pulse, under the mutex of the strobe module. The decision is the pure function `strobe_check_watch_flash()` in `main/strobe_logic.c` (host tests). No other file writes or configures GPIO8 or GPIO9.

### 8.3 Watch frames

- The sequencer task makes the watch frames, at `watch_hz`, on a fixed schedule: frame i has its camera trigger at `start_us` + i x `period_us`. `period_us` = 1000000 / `watch_hz` (an integer).
- The camera trigger is the camera trigger of a shot: both pins with one register write, high for `trigger_high_us`.
- Frame i gets a watch flash if `watch_flash_div` is more than 0 and i mod `watch_flash_div` is 0. The time of the flash follows the rules of a shot:
  - `camera_sync strobe`: `flash_delay_us` after both shutters are open. If the shutters do not open in `shutter_timeout_us`, the frame gets no flash. The count `no_shutter` increases.
  - `camera_sync delay`: `camera_delay_us` after the camera trigger.
- Rule R11 needs 100 ms from the start of the last watch flash. If the planned time of the flash is too early for this rule, the firmware moves the flash a maximum of 200 us later. If it must move the flash more than 200 us, the frame gets no flash. The count `late` increases. Thus the time of the flashes does not drift. A moved flash is in the exposure of its frame if the exposure continues for more than `flash_delay_us` (or `camera_delay_us`) + 200 us + `watch_flash_width_us` after it starts. Set the exposure of the cameras longer than this.
- The microphone and the radar ignore the triggers from the start of each watch flash to 1.5 ms after it, as for a shot flash. In firmware 0.6.0, the time for the microphone is the setting `mic_blank_after_us` (section 9.1). In firmware 0.6.1, the microphone ignores a watch flash only with the setting `mic_blank` 1 (section 9.5).
- If the firmware would trigger frame i more than a quarter period (`period_us` / 4) after its time on the schedule, it does not trigger it. It does not trigger the missed frames later. The index i continues to count by the schedule. Thus round((frame time - `start_us` - camera delay) / `period_us`) gives the correct index, with a margin of a quarter period for the clock error of the app. The app can find the lit frames by their time.

### 8.4 New commands

| Command | Where | Result |
| --- | --- | --- |
| `ball present` | Normal arm, READY, `ball_gate` 1, gate closed | Stops the watch frames. Waits for the end of the last watch frame (its trigger is low, and its shutters are closed or `shutter_timeout_us` has passed). Then opens the gate for `ball_hold_s`. Sends the `watch` stop record (if the watch frames run) and a `state` record. The `ack` comes after the gate opened: "Ball gate open for <n> s." |
| `ball present` | Gate already open | `ok` `true`, no change: "The ball gate is already open." It does not start `ball_hold_s` again. |
| `ball present` | IDLE, bench arm, `ball_gate` 0, a shot or the lock-out | Refused, with the reason |
| `ball absent` | Anywhere | Closes the gate if it is open. Then the watch frames start again, and a `state` record follows. `ok` `true` also if the gate was already closed. |
| `ball` | Anywhere | Shows the gate, the watch frames and the counts |

`status` also shows the gate and the watch counts. Firmware 0.10.0: also the shot flashes of the last 500 ms (rule R15 of the strobe, [the firmware README](../firmware/README.md)).

### 8.5 Records

`state` with `state` `"ready"` (protocol 3) has two more fields:

| Field | Unit | Meaning |
| --- | --- | --- |
| `gate` | - | `null` (bench arm, or `ball_gate` 0), `"closed"` or `"open"` |
| `watch` | - | `true` while the watch frames run, else `false` |

The firmware sends a `state` `"ready"` record each time the pair (`gate`, `watch`) changes, except during a shot. The `shot` record shows the start of a shot. After the lock-out, the `state` record shows the new pair. `seconds` is as before: the arm time that remains, in whole seconds, rounded up.

Examples:

    @{"t":"state","state":"ready","mode":"normal","seconds":300,"gate":"closed","watch":true}
    @{"t":"state","state":"ready","mode":"normal","seconds":291,"gate":"open","watch":false}
    @{"t":"state","state":"ready","mode":"bench","seconds":60,"gate":null,"watch":false}

New record `watch`:

    @{"t":"watch","ev":"start","start_us":123456789,"period_us":52631,"flash_div":2,"width_us":12}
    @{"t":"watch","ev":"tick","frames":19,"flashes":10,"no_shutter":0,"late":0,"gated":0}
    @{"t":"watch","ev":"stop","frames":57,"flashes":29,"no_shutter":0,"late":0,"gated":1,"why":"ball present"}

| Field | Unit | Meaning |
| --- | --- | --- |
| `ev` | - | `"start"`: the watch frames start. `"tick"`: once each second while the watch frames run. `"stop"`: the watch frames stop. |
| `start_us` | us | `start` only. The trigger time of frame 0 (`esp_timer`, the clock of all records). |
| `period_us` | us | `start` only. The time from one frame to the next |
| `flash_div` | - | `start` only. The setting `watch_flash_div` |
| `width_us` | us | `start` only. The setting `watch_flash_width_us` |
| `frames` | - | `tick` and `stop`. Watch frames since the `start` record |
| `flashes` | - | `tick` and `stop`. Watch flashes since the `start` record |
| `no_shutter` | - | `tick` and `stop`. Lit frames without a flash, because the shutters did not open in `shutter_timeout_us` |
| `late` | - | `tick` and `stop`. Lit frames without a flash, because rule R11 would move the flash more than 200 us (section 8.3) |
| `gated` | - | `tick` and `stop`. Triggers that the gate blocked since the `start` record. For the radar this is a count of detections (section 8.6). |
| `why` | - | `stop` only. `"ball present"`, `"disarm"` (also the end of the arm time), `"stop"` or `"fault"` |

New record `dump_gated` (protocol 3): the gated triggers in the window of a dump. The `dump` record does not change: it has no gated triggers, and the list `ignored` does not change.

    @{"t":"dump_gated","gated":[[41000000,"radar"],[41500000,"mic"],[42000000,"manual"]]}

- The firmware sends one `dump_gated` record after the `dump_radar` and `dump_det` records and before `dump_end`.
- Each entry is `[time_us, source]`. The source is `"radar"`, `"mic"` or `"manual"`. The entries are in time order, the oldest first. The list has a maximum of 64 entries.
- The firmware sends the record also when the window has no gated trigger: `"gated":[]`.
- If the dump stops before its end (`dump_end` with `complete` `false`), the `dump_gated` record can be missing.

Sequence of a dump in version 3: `ack`, `dump`, `dump_radar` records, `dump_det` records, `dump_gated`, `dump_end`.

`shot` record: its `settings` object has the five new settings (`watch_hz`, `watch_flash_div`, `watch_flash_width_us`, `ball_gate`, `ball_hold_s`). A new field `gate` follows the other fields: `"open"` if the gate was open for this shot, `null` if `ball_gate` is 0 or in bench arm.

Each new line has less than 4000 characters in the worst case.

### 8.6 Details of firmware 0.5.0

These details are not in the sections 8.1 to 8.5. The app can use them.

Order of the records:

- At the start of an arm with watch frames: `state` `"ready"` (`"gate":"closed","watch":true`), then `watch` `start`. Frame 0 is 5 ms after the firmware makes the `start` record (first value). If the link is slow, the first frames can be late or skipped.
- At `ball present`: `watch` `stop` (`"why":"ball present"`), then `state` (`"gate":"open","watch":false`), then the gate opens, then the `ack`. Thus the `watch` stop record and the `state` record can come a little before the gate opens. A trigger in this short time is gated, also if the `state` record came first. With a free link, this time is some microseconds. With a slow link (a dump), the `watch` stop record and the `state` record can take approximately 2.4 s. **The app treats the gate as open only after the `ack` of `ball present` with `ok` `true`.**
- At `ball absent`, at the end of `ball_hold_s` and after the lock-out of a shot: `state` (`"gate":"closed","watch":true`), then `watch` `start`. Each `start` record starts new counts and a new frame index (from 0). With a gate, the `state` record after the lock-out always comes, also when an extension record during the shot showed the same pair.
- `ball absent`: the console closes the gate, and the sequencer then sends the `state` record. Usually the `state` record comes before the `ack`. If the sequencer waits for the link, the `ack` can come first.
- `trig`: the console decides with the gate of that time and answers "Manual trigger.". The sequencer decides again with the time of the command. If the gate closed between the two (the end of `ball_hold_s`, or `ball absent`), the trigger is gated and counted once. Use the `shot` record, not the `ack` of `trig`, to know that a shot started.
- At `stop`, `disarm`, a fault or the end of the arm time: `watch` `stop`, then `state` `"idle"`.
- The `state` record of an extension of the arm time (section 7.4) has the pair of that time.
- The firmware sends the `tick` records from a task of low priority. A `tick` record never comes after the `stop` record of the same watch frames.
- **The app uses this sequence to decide that the gate is closed (issue #586).** A `watch` `start` or `tick` record that the app receives after the `ack` of `ball present` with `ok` `true` means that watch frames run again, thus the gate closed. A firmware change must keep the sequence: no `tick` record after the `stop` record of an opening, and the `ack` of `ball present` with `ok` `true` only after the gate opened. The app also uses the sequence after a shot, calibration frames or the end of an arm (issue #594): no `tick` record of the old watch frames after the `watch` `stop`, `state` or `shot` record that follows them, and the `shot` record before the `state` and `watch` `start` records of the next watch frames.

Settings:

- The firmware refuses the five watch settings also in IDLE while the strobe is armed (the console command `arm`).

The ball gate:

- The firmware decides each trigger with the time of the event (the radar detection, the microphone edge, or the time of `trig`). A trigger starts a shot only if its time is at or after the opening of the gate and before the end of `ball_hold_s`.
- A gated trigger: the firmware records its time and source (the last 64) and counts it. The microphone listens again at once (it has its own hold-off of 20 ms). The radar detector listens again 250 ms later (first value), so that a person who puts the ball on the tee gives few gated triggers. This hold-off applies only while the gate is closed. When the gate opens, the hold-off ends and the radar detector listens at once. A gated trigger while the gate is open (its event came before the opening) lets the detector listen again at once, as 0.4.0. Thus `gated` is a count of detections, not of shots. The app makes the event `TriggerBlocked` from this count ([capture app design](capture-app-design.md), section 7.3). The firmware does not count a gated trigger in `ignored_triggers` and does not put it in the list `ignored`.
- `trig` with the gate closed gives `ok` `false`: "Refused: The ball gate is closed. The trigger is gated and counted."
- The sequencer finds the end of the arm time within 50 ms (as 0.4.0). A trigger in this time with the gate open starts a shot without a flash.

`ball present`:

- The console waits a maximum of `trigger_high_us` + `shutter_timeout_us` + the time to the flash (`flash_delay_us` with `camera_sync strobe`, `camera_delay_us` with `camera_sync delay`) + `watch_flash_width_us` + 50 ms for the end of the last watch frame. With the default settings this is 72 ms. If the frame does not end in this time, the command is refused: "Refused: The last watch frame did not end in time. The ball gate stays closed." When the sequencer accepts the request, the console waits for the records of the sequencer (at most approximately 2.4 s if the link is slow).
- While the console waits, it reads the port. If a `stop` or `disarm` line arrives (also `@N stop`), the firmware disarms at once. The gate does not open: "Refused: The command 'stop' or 'disarm' came first. The ball gate stays closed." Then the `stop` or `disarm` line runs again as usual, with its own `ack` record. The console clears a line at Ctrl-C and refuses a line of more than 127 characters, as the line reader.
- If the sequencer accepted the request but does not answer in 3 s, the console refuses the command, if the sequencer did not open the gate yet. The sequencer then does not open the gate, and it sends a `state` record with the closed gate (it corrects its `state` record with `"gate":"open"`). If the sequencer opened the gate just before, the console waits 50 ms more for its answer.
- If a `stop` or `disarm` comes while the sequencer sends the records of `ball present`, the `watch` stop record has `"why":"stop"` or `"why":"disarm"`, not `"ball present"`. If it comes after the `watch` stop record, that record keeps `"ball present"`, and the gate does not open.
- Other texts of a refusal: "The sequencer is IDLE. The ball gate is only in a normal arm.", "A bench arm has no ball gate.", "The ball gate is off (ball_gate 0).", "A shot or the lock-out is in progress.", "The strobe is not armed. The ball gate stays closed.", "The sequencer went to IDLE. The ball gate stays closed.", "The sequencer is IDLE.", "The ball gate is not active in this arm.", "The arm mode of the session is not known.", "The sequencer did not start.", "The sequencer did not answer. Type 'ball' to see the gate.", "Not known.".
- The app uses `ok`, not the text.
- `ball absent` gives "The ball gate is closed." or "The ball gate was not open.".

Watch frames:

- The firmware triggers a frame that is late by a quarter period or less. It comes late. It does not trigger a frame that is late by more than a quarter period (section 8.3). The firmware checks this when it selects the next frame and again immediately before the camera trigger. Frames are late only if the work of one frame takes longer than one period (for example `shutter_timeout_us` near `period_us`), or if a slow link delays a `state` or `watch` record of the sequencer. Then the firmware skips frames; the counts `frames` show how many frames it triggered.
- After each frame, the firmware waits for the end of the frame: the trigger is low, and both shutters are closed or `shutter_timeout_us` has passed. With the default settings (`trigger_high_us` 1000, `shutter_timeout_us` 20000) and 19 Hz, the frames are on time.
- The watch flash of a lit frame starts a minimum of 100 ms plus 50 us after the start of the last watch flash. With the rate rule of section 8.1 the lit frames are 101 ms or more apart, so the flash is normally not moved. If it must move more than 200 us, the frame gets no flash (`late`). A host test models 10 minutes at 19 Hz and `watch_flash_div` 2: no flash is late or moved.
- If the strobe module refuses a watch flash (for example after the end of the arm time), the frame has no flash. The command `ball` shows the number and the last reason.
- `watch_hz` 0 with `ball_gate` 1: no watch frames, but the gate operates. `ball present` then opens the gate at once and sends no `watch` record.

Dump:

- The `dump_gated` record has all gated triggers of the window that are in the ring of the firmware (the last 64). Its worst line is 2081 characters (64 entries, every number at its maximum length, host test). The worst line of the `dump` record is 3979 characters.

### 8.7 Items that are open

- The watch frames and the watch flashes ran on a board on 28 December 2026 (firmware 0.13.0, issue #528): with cameras in stream mode, `camera_sync` `delay` gave 38 watch flashes in 76 watch frames, and `strobe` gave no flash (`no_shutter`). There is no recorded test of the opening of the ball gate with `ball present`.
- The jitter of the watch frame times, and the time from `ball present` to the `ack`, are not measured.
- The time of frame 0 after the `start` record (5 ms) is a first value.
- Light for the watch frames: the watch flashes are option 1 of issue #54. [The safety document](../../docs/safety.md), section 2.3, gives the exposure.

## 9. Protocol version 4

**Status: implemented in firmware 0.6.0. Only the link check of 12 December 2026 ran with this version (section 1). The microphone blank has no recorded test on hardware.** Issue #162 is the source. CI builds the firmware with ESP-IDF 5.5.6, and the host tests of the pure functions pass. Firmware 0.6.1 (section 9.5) keeps protocol version 4.

The owner changes to a flash pattern of 7 or 8 flashes, 1500 us to 2000 us apart. The first flash is approximately 4000 us before the impact (a shot from the radar). Version 3 ignores the microphone from the start of the first flash to 1.5 ms after the end of the last flash. With the new pattern, this time is approximately 13.5 ms. The impact sound comes in this time, approximately 5.5 ms to 6.0 ms after the first flash. Thus a shot from the radar has no microphone time, or it has the time of a later edge of the same sound, and the record does not show this. The critical path uses the microphone time to examine the club detection of the radar.

Version 4 keeps everything of version 3. It adds one setting and fields. It changes the time in which the firmware ignores the microphone during the flashes of a shot.

- `hello`: `fw` `"0.6.0"`, `proto` `4`.
- The default value of the new setting is the time of version 3 (1500 us). With one flash for each shot, and for a watch flash, the hold test and the flash test, firmware 0.6.0 with the default value operates as firmware 0.5.0.
- The radar detector does not change. It ignores the radar data from the start of the first flash to 1.5 ms after the end of the last flash, as in version 3.

| Change | Why the capture app needs it |
| --- | --- |
| 9.1 New setting | The owner sets the time after each flash on the first board, without new firmware. |
| 9.2 Blanking of the microphone | The microphone gives the impact time when the sound comes between two flashes. |
| 9.3 Records | The app knows when a flash possibly made the microphone time late. |

Why a new version number: section 2 says that a later version can add fields, and versions 2 and 3 added settings and fields with a new number. With the new number the app can tell the difference between "no edge was blanked" (`null` in version 4) and "the firmware does not tell" (no field, version 3 or earlier).

### 9.1 New setting

`set`, `get` and the `get` ack record (section 7.3) have one more setting:

| Name | Default | Range | Unit | Function |
| --- | --- | --- | --- | --- |
| `mic_blank_after_us` | 1500 (first value); firmware 0.6.1: 0 | 0 to 20000 | us | The time after each flash in which the firmware ignores the microphone |

- The setting changes at any time. It applies from the next shot, the next watch flash and the next command `flash`, `flashtest` or `hold`.
- The setting does not change the radar detector.
- The value 1500 is a first value. One test exists: the club flashes of 7 shots on 27 December 2026 caused no false edge (section 13.5). No person measured the disturbance of the microphone signal itself. Measure it on the board ([the hardware interface document](hardware-interface.md), section 5.1). Then set the value.

### 9.2 Blanking of the microphone

The flashes of a shot (the sequencer): the firmware ignores the microphone only near each flash. For flash k (k = 0 for the first flash), the firmware ignores the microphone:

- from the planned start of flash k minus 20 us
- to the planned start of flash k plus 200 us plus `flash_width_us` plus `mic_blank_after_us`.

The planned start of flash k is T + k x `flash_period_us`. T is the time immediately before the pulse generator (RMT) starts. Between these intervals, the firmware accepts the edges of the microphone as usual.

- The first flash starts at T or some microseconds later. The 200 us is the margin for this delay. The firmware does not use the time of the command to the strobe module. That time also has the wait for the lock of the strobe module (some hundreds of microseconds), which the firmware does not know before the flash.
- The other flashes come from the clock of the pulse generator. This clock and `esp_timer` use the same crystal. The 20 us before each flash is a margin for the two clocks.
- After the flashes, the firmware has the estimate of the start of the first flash (the first value of `flash_us`). If this estimate is more than 200 us after T, the end of the last interval comes from the estimate. The firmware also counts this sequence: the command `radar` shows the count ("Microphone blank"). During such a sequence, an edge between two intervals was possibly a false edge from a flash. The estimate is late by the interrupt latency, so the count can include sequences that started in time.
- If `mic_blank_after_us` is longer than the time between two intervals, the intervals overlap. Then the firmware ignores the microphone during all of the sequence, as in version 3.
- Examples with `flash_width_us` 12 and a flash that starts at T: 7 flashes 2000 us apart and `mic_blank_after_us` 1500 let the firmware accept an edge from 1713 us to 1979 us after the planned start of each flash, except the last flash. With `mic_blank_after_us` 300, this is from 513 us to 1979 us. With 8 flashes 1500 us apart, the intervals join if `mic_blank_after_us` is 1267 us or more.
- With the default value and 7 flashes 2000 us apart, an impact sound that comes 5.5 ms to 6.0 ms after the first flash is accepted only from 5713 us to 5979 us. Decrease `mic_blank_after_us` after the measurement on the first board.
- If the strobe module refuses the flashes, or the pulse generator fails, the firmware ignores the microphone from the command to the end of the command plus `mic_blank_after_us`.

The watch flash, the command `flash`, the flash test and the hold test: the firmware ignores the microphone from the command to the end of the flash plus `mic_blank_after_us`, as in version 3. The command `flash` uses this rule because the console task has a low priority: the delay from T to the start of the flash has no limit.

An edge in a blanked interval (a blanked edge):

- It is never a trigger and never `mic_us`. It is not a microphone event.
- It does not start the hold-off of 20 ms (section 7.5). Thus the firmware accepts the next edge after the interval.
- The firmware records the time of the first blanked edge of each interval as a mark (also in IDLE, section 9.3). It does not record the other blanked edges. Thus many blanked edges do not remove the events from the ring of 64.

The values 20 us and 200 us are first values. No person measured them.

### 9.3 Records

`shot` record: two new fields after the field `gate`:

| Field | Unit | Meaning |
| --- | --- | --- |
| `mic_blank_us` | us | The first blanked edge of the microphone while the shot waited for the microphone. `null` if none. |
| `mic_blanked` | - | The number of blanked edges while the shot waited for the microphone |

- Only a shot from the radar can have values. The shot waits for the microphone from the radar trigger to the first event (`mic_us`) or to the end of `mic_wait_ms`. A shot from the microphone or from `trig` has `null` and 0: its microphone time is before the flashes. With `mic_enable` 0, the values are also `null` and 0.
- If `mic_blank_us` is not `null` and `mic_us` is later, the impact sound possibly started in a blanked interval. Then `mic_us` is possibly late.
- If `mic_blank_us` is not `null` and `mic_seen` is `false`, the impact sound possibly came only during the flashes.

Example (the end of a `shot` record):

    ...,"gate":null,"mic_blank_us":41209011,"mic_blanked":7}

`dump` record: one new field after `mic_us`:

| Field | Unit | Meaning |
| --- | --- | --- |
| `mic_blank_us` | us | The times of the marks in the window (section 9.2), the oldest first |

- The events and the marks are in the same ring of 64. Thus the two lists have a maximum of 64 entries together.
- The list `ignored` has a maximum of 31 entries (version 3: 32). Thus the line has less than 4000 characters. The worst line of the `dump` record is 3987 characters (host test). Firmware 0.6.1: 30 entries (section 9.5).

The `settings` objects (the `get` ack record, the `shot` record and the `dump` record) have the new setting.

The app accepts the versions 2 to 9. A record of version 2 or 3 has no field `mic_blank_us`. Then the app does not know if the firmware ignored an edge of the impact sound.

### 9.4 Items that are open

- Firmware 0.6.0 ran only the link check on the controller board alone (section 1). Nobody ran firmware 0.6.1 on a board.
- The delay from T to the start of the first flash is not measured. Measure it on the first board: a logic analyser on GPIO8, and the count of the command `radar`. If the delay is often more than 200 us, increase the margin in the firmware.
- `mic_blank_after_us` (1500 us in 0.6.0, 0 in 0.6.1), the margin before each flash (20 us) and the margin for the delay (200 us) are first values.
- No host test compiles `blank.c`: it needs ESP-IDF, and CI only builds it. The host tests examine the pure rules in `blank_logic.c`, also the rule of firmware 0.6.1 for two flash calls that overlap (`blank_mic_end_call()`). The lock and the calls of `blank.c` are examined only by reading the code.
- The simulated controller of the app has no strobe. It never ignores an edge: its records have `null`, 0 and empty lists.

### 9.5 Firmware 0.6.1: the microphone blank is a setting, and new defaults

**Status: implemented in firmware 0.6.1. Nobody ran this version on hardware. The default pattern (8 flashes, 1750 us apart) ran on a board with firmware 0.13.0 on 28 December 2026 (issue #527).** CI builds it with ESP-IDF 5.5.6 with no compiler warnings, and the host tests pass. The owner decided on 12 December 2026: start with the assumption that a flash does not disturb the microphone, and measure it on the first board. Then the microphone gives data for all of the shot.

Firmware 0.6.1 keeps protocol version 4: `hello` has `fw` `"0.6.1"` and `proto` `4`. It has one more setting and three different defaults.

| Name | Default | Range | Unit | Function |
| --- | --- | --- | --- | --- |
| `mic_blank` | 0 | 0 or 1 | - | 1: the firmware ignores the microphone near each flash (sections 9.1 and 9.2). 0: the firmware does not ignore the microphone. |
| `mic_blank_after_us` | 0 (0.6.0: 1500) | 0 to 20000 | us | As section 9.1. It has an effect only with `mic_blank` 1. |
| `flash_count` | 8 (0.6.0: 3) | 1 to 16 | - | The pattern that the owner tests first |
| `flash_period_us` | 1750 (0.6.0: 1500) | 401 to 100000 | us | The pattern that the owner tests first |

- `mic_blank` changes at any time. It applies from the next shot, the next watch flash and the next command `flash`, `flashtest` or `hold`.
- With `mic_blank` 0, the firmware accepts each edge of the microphone during the flashes of a shot, a watch flash and a test flash. `mic_blank_us` is `null`, `mic_blanked` is 0, and the `dump` record has no blanked marks from these flashes. A blank that started with `mic_blank` 1 stays until its end.
- Two flash calls can overlap (for example the command `flash` during a shot). The end of the first of the two calls ends a blank that has no end yet, also if that call had `mic_blank` 0, as in firmware 0.6.0. The end of the second call does not change a blank that has an end.
- With `mic_blank` 0, a flash that disturbs the microphone gives a false edge. During a shot from the radar this edge can be the microphone time of the record: it is then a short time after a time of `flash_us`. A false edge from a watch flash comes only while the ball gate is closed (watch frames, section 8): it is a gated trigger (record `dump_gated`) and does not start a shot. A false edge from the command `flash`, `flashtest` or `hold` is a microphone event in IDLE. If the measurement on the first board shows such edges, set `mic_blank` to 1 and set `mic_blank_after_us`.
- With `mic_blank` 0, a false edge from a flash is a microphone event: it starts the hold-off of 20 ms (`MIC_HOLDOFF_US`, section 7.5). During the hold-off the firmware ignores the microphone, and at its end it clears the edges of that time. With the default pattern the impact sound comes 3208 us to 5541 us after the first flash (camera geometry study, section 7.4.3), thus in the hold-off of a false edge of each flash before the sound. Then the edge of the impact sound is lost (no event, no entry in the ring), not only late, and `mic_us` of a shot from the radar is the false edge, before the impact sound.
- With `mic_blank` 1 and `mic_blank_after_us` 0, the firmware ignores the microphone from 20 us before each flash to 200 us plus `flash_width_us` after its planned start: 232 us of each 1750 us with the default pattern.
- The default pattern needs a camera exposure of 12 462 us or more: `flash_delay_us` (200 us) + 7 x 1750 us + `flash_width_us` (12 us) (camera geometry study, section 7.4.3, table `pattern_candidates`). The time from the open shutter to the first flash also has a delay of an estimated 20 us to 100 us (firmware README, section "Timing"): set the exposure longer by this margin. With a shorter exposure the last flashes are after the shutter closes, and the `shot` record has `flashes_in_exposure` `false`. The exposure of 0.6.0 with the default (3 flashes, 1500 us) was 3212 us or more.
- The radar detector does not change: it ignores the radar data during the flashes as in section 8 and section 9. The firmware records the radar samples of all of the shot in each version.
- The `settings` objects have the new setting, after `mic_blank_after_us`. The list `ignored` of the `dump` record has a maximum of 30 entries (0.6.0: 31), so that the line has less than 4000 characters. The worst line of the `dump` record is 3968 characters with the line end (host test).
- The simulated controller of the app has the same settings and defaults (`fw` `"0.6.1-sim"`). It has no microphone blank. It has the number rules, the limits of the `dump` lists and the texts of `status`, `ball` and `shot` of the firmware. The host test `test_sim_firmware_agree.py` reads the firmware source and compares it with the simulated controller.

## 10. Protocol version 5

**Status: implemented in firmware 0.7.0, not run on hardware.** Issue #50 is the source. The host tests of the pure functions pass.

In version 2, a user extension is the same command as an arm: `ready [seconds]`. The app sends a user extension when the user pushes a key. If the strobe disarms after the app sends the command and before the firmware reads it (a fault, `stop`, or the end of the arm time), the firmware gets `ready` in IDLE. Then it arms again, and the user did not ask for an arm. For this reason, only the key R could extend the arm in the app.

Version 5 keeps everything of version 4. It adds one form of the command `ready`, which extends an arm and never starts an arm.

- `hello`: `fw` `"0.7.0"`, `proto` `5`.
- No record, no field and no setting changes.

Why a new version number: the app must know before it sends the command if the firmware has it.

### 10.1 The command `ready extend`

`ready extend [seconds]`. `seconds` is a whole number from 1 to 600. With no `seconds`, the value is 30, as in the other forms.

The command is a user extension (section 7.4) and nothing else. It never starts an arm.

| Sequencer state | Result | Text |
| --- | --- | --- |
| IDLE (also after a fault, after `stop`, and after the end of the arm time) | Refused | `Refused: An extend-only command cannot start an arm. Use 'ready [seconds]'.` |
| Bench arm | Refused | `Refused: A bench arm cannot be extended.` |
| The session mode is not known | Refused | `Refused: The arm mode of the session is not known.` |
| Normal arm (READY, a shot, or the lock-out), the strobe is armed | User extension, the same as `ready [seconds]` in this state: a new arm time from now, and the time of the last user extension is now. The firmware sends the `state` record, then the `ack`. | `User extension: the strobe stays armed for <n> s from now.`, then the line about the automatic extension, as for `ready [seconds]` |
| Normal arm session, but the strobe is not armed (a fault or the end of the arm time, and the sequencer is not IDLE yet) | Refused | `Refused: The strobe is not armed.` |

- The `ack` record has `cmd` `"ready"`. `ok` is `false` for each refusal. A refusal does not change the arm time, and no `state` record comes from it.
- Too many arguments: `Refused: Too many arguments. Use: ready [seconds], ready bench [seconds], ready auto [seconds] or ready extend [seconds].` This text is also for the other forms of `ready`.
- A wrong `seconds`: `Refused: The arm time must be a whole number of seconds from 1 to 600.`
- The new arm time replaces the old end time, also if it is shorter, as for `ready [seconds]`.
- As for each user extension, `auto_limit_s` does not limit the command, and the time of `auto_limit_s` starts again.

### 10.2 What the app does

- With `proto` 5 or more in the `hello` record, each key and each button of the main window other than Ready sends `ready extend <arm seconds>`. `<arm seconds>` is the arm time setting that the Ready key uses. The app sends it only while its own normal arm runs.
- With `proto` 4 or less, or with no `hello` record, these keys have no effect on the arm. Only Ready extends it.
- Ready does not change: `ready <seconds>`. The Stop key sends no extension.
- A refusal of `ready extend` is information, not a fault. The app does not arm and does not send `ready` in its place.
- If a new arm comes after `ready extend` all the same (this must not occur with firmware 0.7.0), the app sends `stop` immediately.

Section 9 of [the capture app design](capture-app-design.md) gives the rules of the app.

### 10.3 Old firmware

Firmware 0.4.0 to 0.6.1 does not have the form. It refuses the text and does not arm:

- `ready extend <seconds>`: "Too many arguments. Use: ready [seconds], ready bench [seconds] or ready auto [seconds]."
- `ready extend`: "The arm time must be a whole number of seconds from 1 to 600."

### 10.4 Items that are open

- Nobody ran firmware 0.7.0 on a board. The firmware README has the bench test (section "Bench test of protocol version 5").
- The host tests examine the parser of the arguments (`strobe_ready_parse()`), the decision (`strobe_ready_decide()`), the two together (a line that starts with `ready extend` never arms) and the check of the extension (`strobe_check_extend()`). No host test compiles `shot.c`: it needs ESP-IDF. The calls of these functions in `shot.c`, and the `state` record before the `ack`, are examined only by reading the code and by the build. A test of the host software (`tests/test_sim_firmware_agree.py`) compares the text of these calls.
- A `stop` that follows an extension waits for it. The console of the firmware does one line after the other, and during an extension it does not look for a `stop` that already arrived (it does this only during `ball present`, section 8.4). Thus a `stop` or `disarm` that arrives directly after `ready extend` (or `ready` or `ready auto` in a normal arm) acts after the `state` record and the `ack` of that extension. The strobe stays armed during this time. If the computer reads the port, this time is short (nobody measured it). With a slow link, the bound for the two records is 1.6 s (for each record 600 ms for the link and 200 ms to write). This exists since firmware 0.4.0 for the other forms. From version 5 the app sends an extension for each key, thus it is more frequent. The bench test in the firmware README measures it.

## 11. Protocol version 6

**Status: implemented in firmware 0.8.0. A bench trial with the real cameras in stream mode ran the command on 28 December 2026 (firmware 0.13.0, issue #527); the full bench test did not run.** Issue #132 is the source. The owner made the decisions on 24 December 2026. The host tests of the pure functions pass.

The session calibration of the app needs pictures of a fixture on the mat. The watch flashes and the flashes of a shot give too little light in one exposure, or need a trigger that starts a shot. Version 6 adds a command for calibration frames: camera triggers with a sequence of calibration flashes each. One longer flash is not possible: the flash limiter of the board stops each flash after 40 us to 52 us, and the firmware limit of 40 us does not change.

Version 6 keeps everything of version 5. It adds three settings, one strobe rule, one command and two records.

- `hello`: `fw` `"0.8.0"`, `proto` `6`.
- Without the new command, firmware 0.8.0 operates as firmware 0.7.0.

| Change | Why the capture app needs it |
| --- | --- |
| 11.1 New settings | The app sets the light of a calibration frame. |
| 11.2 New strobe rule R14 | The firmware enforces the limits of the calibration flashes itself. |
| 11.3 Command `calframes` | The app gets calibration frames while the user has the strobe armed and the ball gate is closed. No shot starts. |
| 11.4 Records | The app knows the time of each frame, and if each frame got its flashes. |

### 11.1 New settings

`set`, `get` and the `get` ack record (section 7.3) have three more settings. They come after `mic_blank` in each list:

| Name | Default | Range | Unit | Function |
| --- | --- | --- | --- | --- |
| `cal_flash_count` | 8 | 1 to 16 | - | Calibration flashes in one calibration frame |
| `cal_flash_width_us` | 40 | 1 to 40 | us | Time of one calibration flash |
| `cal_flash_period_us` | 1500 | 401 to 100000 | us | Start of one calibration flash to the start of the next |

- The limits are the limits of `flash_count`, `flash_width_us` and `flash_period_us`.
- The three values together must be correct, as the flash settings of a shot: the period must be the width plus 400 us or more, and (count - 1) x period + width must be 500000 us or less. The firmware refuses a `set` that breaks this rule with the current values of the other two settings.
- The settings change at any time. The firmware reads the three values one time at the command `calframes`. All the frames of that command use them.

### 11.2 New strobe rule R14

This rule is also in the firmware README, section "Strobe rules in the firmware". Rules R1 to R13 do not change.

- **R14. Calibration frames.** A calibration frame is one camera trigger with one sequence of calibration flashes. Only in a normal arm: never in bench arm, never when the strobe is not armed. The sequence obeys R2, R3 and R4 (1 to 16 flashes, 1 us to 40 us, 400 us or more from the end of one flash to the start of the next, 500 ms or less in total), and R3 to the last flash of any kind before it.
  - R14 (a): the start of one calibration sequence to the start of the next is a minimum of 250 ms.
  - R14 (b): a maximum of 16 calibration sequences start in each 60 s.

The strobe module enforces R14 itself, with the new function `const char *strobe_cal_flash(uint32_t count, uint32_t width_us, uint32_t period_us, strobe_record_t *rec)`. The decision is the pure function `strobe_check_cal_flash()` in `main/strobe_logic.c` (host tests). The settings, the command and the sequencer are not the protection.

- The strobe module keeps the start times of the last 16 calibration sequences. They stay through `stop`, `disarm`, a fault, the end of the arm time and a new arm. Only a restart of the controller clears them. Thus `stop` and `ready` do not give a new limit.
- A time that goes back is refused.
- A calibration sequence never arms, never extends an arm and never changes the arm time.

### 11.3 Command `calframes`

`calframes [frames]`. `frames` is a whole number from 1 to 8. With no `frames`, the value is 1.

The firmware accepts the command only in a normal arm, in READY (not a shot, not the lock-out), with `ball_gate` 1 and the gate closed, if no other `calframes` runs, and if R14 (b) has room for all the frames of the command. It answers at once and does not wait for the frames: `Calibration frames: <frames>, <count> flashes of <width> us, <period> us apart.`

If more than one condition is not correct, the text is the first one of this table:

| Condition | Text |
| --- | --- |
| Too many arguments | `Refused: Too many arguments. Use: calframes [frames].` |
| `frames` is not a whole number from 1 to 8 | `Refused: The number of calibration frames must be a whole number from 1 to 8.` |
| IDLE | `Refused: The sequencer is IDLE. A calibration frame is only in a normal arm.` |
| Bench arm | `Refused: A bench arm has no calibration frames.` |
| The session mode is not known | `Refused: The arm mode of the session is not known.` |
| `ball_gate` 0 | `Refused: The ball gate is off (ball_gate 0). A calibration frame needs the closed ball gate.` |
| The gate is open | `Refused: The ball gate is open. A calibration frame needs the closed ball gate.` |
| A shot or the lock-out | `Refused: A shot or the lock-out is in progress.` |
| The gate of the new arm is not closed yet (a short time after `ready`) | `Refused: The sequencer was not in READY with the closed ball gate.` |
| The frames of a command run or wait | `Refused: Calibration frames are in progress.` |
| R14 (b), no frame is permitted | `Refused: No more calibration frames are permitted in this 60 s (16 in each 60 s).` |
| R14 (b), fewer frames are permitted | `Refused: Only <n> more calibration frames are permitted in this 60 s (16 in each 60 s).` |
| The three settings are not correct (this does not occur: `set` refuses them) | `Refused: The calibration flash settings are not correct: ` and the reason |

What the sequencer does:

1. It stops the watch frames, if they run: a `watch` stop record with `"why":"calibration"`. Then it sends a `state` record with `"gate":"closed","watch":false`, if the last `state` record has other values. Without watch frames this occurs only if `calframes` comes directly after `ball absent`.
2. It sends the `cal` start record.
3. It makes the frames. The planned time of frame k is `start_us` + k x 255000 us. The camera trigger comes at the due time: the planned time, or 255000 us after the real camera trigger of the calibration frame before it, the later one. The camera trigger is that of a shot. The time of the flashes follows the rules of a shot: `camera_sync strobe`: `flash_delay_us` after both shutters are open, and no flash if they do not open in `shutter_timeout_us`; `camera_sync delay`: `camera_delay_us` after the camera trigger. The microphone and the radar ignore the flashes as those of a shot. After the end of each frame it sends the `calframe` record.
4. It sends the `cal` end record. Then the watch frames start again, as after `ball absent`: a `state` record, then a `watch` start record with new counts and a new frame index.

The schedule:

- `start_us` is the latest of three times: 5 ms after the firmware makes the start record; 255000 us after the camera trigger of the last calibration frame of any earlier command; one watch period (`period_us` of the `watch` start record) after the camera trigger of the last watch frame. Thus the firmware accepts a second command directly after the first, and its first frame waits. These times stay through `stop` and a new arm.
- The first watch frame after the calibration frames comes one watch period or more after the camera trigger of the last calibration frame. The `start_us` of the `watch` start record has this time. Thus two camera triggers around a command are not nearer to each other than two watch frames (52.6 ms with `watch_hz` 19). A start of the watch frames that does not follow calibration frames does not change (section 8.3).
- Two calibration camera triggers are never less than 255000 us apart. Thus a late frame moves the frames after it by the same time. No frame comes before its planned time. A slow link (a dump) or a long sequence can cause a late frame.
- If the link is slow at the `cal` start record, frame 0 comes when the record is sent. Frame 0 is never too late.
- **A sequence of more than approximately 300 ms makes the next frame too late.** Then one command gives one frame only, and the `cal` end record has `complete` `false`. For such a pattern, send one `calframes 1` for each frame.
- The distance is 255000 us, not 250000 us. The flashes follow the shutter signals, and the firmware knows the start of a sequence only as an estimate that is never early. With exactly 250000 us, a shutter that opens some microseconds earlier than in the frame before gives a sequence that R14 (a) refuses. The 5000 us are the margin.
- A sequence can also start late in its frame, for example if the shutters open late. If the sequence of the next frame would start less than 251000 us (250 ms of R14 (a), and a margin of 1000 us) after the start of the last sequence, the firmware waits until that time, 5000 us at most. If 5000 us are not sufficient, the frame gets no flash. The flag `flashes_in_exposure` tells if the flashes that waited are in the exposure.
- **Use `camera_us` of the `calframe` record for the time of a frame**, not the planned time.

The end before the last frame:

- `stop`, `disarm`, a fault and the end of the arm time end the frames. No camera trigger comes after the firmware found one of them. The `cal` end record has `complete` `false` and the reason. Then the firmware goes to IDLE as usual (`state` `"idle"`). A flash sequence that runs is not cut: it goes to its end, as the sequence of a shot (10.5 ms with the default settings, 500 ms at most).
- This is also true in the last frame, before and after its flashes: the firmware examines the four conditions one more time after the last frame, before it sends the `cal` end record. Then `complete` can be `false` when `frames` and `flashes` have their full values.
- `stop` and `disarm` also end the wait for the end of the frame. Then the `calframe` record does not have the shutter edges that come later (`close_us` `null`, `flashes_in_exposure` `false`). A fault and the end of the arm time do not end this wait: the record has all edges, and the `cal` end record and the `state` `"idle"` record come after the end of the frame.
- If the strobe module refuses the flashes of a frame, that frame has no flash, and the frames end after its record.
- If a frame after frame 0 is more than 62500 us later than its due time, the firmware does not trigger it, and the frames end. A smaller delay only moves the frames after it. Do not send `dump` during the frames: it can cause a long delay. The capture app does not prevent this: the Missed shot key sends `dump` also during the frames ([calibration fixture specification](calibration-fixture-spec.md), section 14.6).
- If the shutters of a frame do not open in time, the frame has no flash, but the next frames come. The `cal` end record then has `complete` `false` and `reason` `null`.
- If a sequence would start too near the last one (see the schedule), the frame has no flash, but the next frames come. The record of the frame has the `flash_error` `The calibration flashes would start less than 250 ms after the last calibration frame.` The `cal` end record then has `complete` `false` and `reason` `null`.
- If the state changed after the console accepted the command and before the first frame (for example `stop`), the firmware sends only the `cal` end record, with `frames` 0 and the reason. A command that waits never runs in a new arm.

During the frames:

- The ball gate stays closed. A radar trigger, a microphone trigger or `trig` does not start a shot. The firmware counts it as gated. It counts a trigger of the radar or the microphone after the frames: if the watch frames start again, this trigger is in the count `gated` of the new `watch` records, although it came before their start record. It counts a `trig` at once: this trigger is in no `watch` record. The `dump_gated` record has both.
- `ball present` is refused: `Refused: Calibration frames are in progress.` `ball absent` has no effect, as with each closed gate.
- `ready`, `ready auto` and `ready extend` act as in READY. Only they change the end of the arm time. `calframes` never arms, never extends the arm time and never opens the gate. The frames do not start `ball_hold_s` and no lock-out.
- A changed setting of the camera timing applies from the next frame. A changed setting of the radar or the microphone applies after the frames.

### 11.4 Records

New record `cal`, at the start and at the end of one command:

    @{"t":"cal","ev":"start","cal":1,"frames":8,"start_us":123456789,"period_us":255000,"flash":{"count":8,"width_us":40,"period_us":1500},"used":0,"max":16,"window_s":60}
    @{"t":"cal","ev":"end","cal":1,"frames":8,"flashes":64,"complete":true,"reason":null}

| Field | Unit | Meaning |
| --- | --- | --- |
| `ev` | - | `"start"` or `"end"` |
| `cal` | - | Number of the command. It starts at 1 after each start-up. A refused command has no number. |
| `frames` | - | `start`: the frames that the command asked for. `end`: the frames that the firmware triggered. |
| `start_us` | us | `start` only. The planned camera trigger of frame 0. Frame k is planned at `start_us` + k x `period_us`. A late frame moves the frames after it: use `camera_us` of the `calframe` record. |
| `period_us` | us | `start` only. 255000 |
| `flash` | - | `start` only. `count`, `width_us`, `period_us`: the three settings that all the frames of the command use |
| `used` | - | `start` only. Calibration sequences in the last 60 s before this command |
| `max`, `window_s` | - | `start` only. 16 and 60 (rule R14) |
| `flashes` | - | `end` only. The calibration flashes that the firmware gave in this command |
| `complete` | - | `end` only. `true` if the firmware triggered all the frames, each frame got its flash sequence, and no `stop`, `disarm`, fault or end of the arm time came before the end of the last frame. It does not mean that the flashes are in the exposure: the app must also examine `flashes_in_exposure` of each `calframe` record. |
| `reason` | - | `end` only. `null`, or why the frames stopped, in words |

The reasons of the `end` record:

- `The command 'stop' was given.`
- `The strobe is disarmed (the arm time ended, or a disarm occurred).`
- For a fault: the text of the fault, as in the `state` `"idle"` record that follows.
- `A calibration frame was more than 62500 us late.`
- `The strobe module refused the calibration flashes.` The `calframe` record before it has the reason in `flash_error`.
- `The sequencer was not in READY with the closed ball gate.`

New record `calframe`, one for each calibration frame that the firmware triggered, after the end of the frame:

    @{"t":"calframe","cal":1,"frame":0,"of":8,"camera_us":123456790,"shutter_a":{"open_us":123458790,"close_us":123471290,"edges":2,"edge_us":[123458790,123471290],"edge_level":[0,1]},"shutter_b":{"open_us":123458791,"close_us":123471291,"edges":2,"edge_us":[123458791,123471291],"edge_level":[0,1]},"flash_us":[123459010,123460510,123462010,123463510,123465010,123466510,123468010,123469510],"flash_error":null,"flash":{"count":8,"width_us":40,"period_us":1500,"delay_us":200},"camera_sync":"strobe","flags":{"flashes_in_exposure":true,"shutter_timeout":false,"shutter_a_seen":true,"shutter_b_seen":true},"bank_mv":14480,"bank_t_us":123400000}

| Field | Unit | Meaning |
| --- | --- | --- |
| `cal` | - | Number of the command |
| `frame`, `of` | - | Index of the frame, from 0, and the frames that the command asked for |
| `camera_us` | us | Camera trigger, as in the `shot` record |
| `shutter_a`, `shutter_b` | - | As in the `shot` record (section 4.3) |
| `flash_us` | us | Start of each calibration flash. Empty if the firmware gave no flash. |
| `flash_error` | - | Why the firmware gave no flash, in words. `null` if the flashes occurred. |
| `flash` | - | `count`, `width_us`, `period_us` (the three calibration settings) and `delay_us` (`flash_delay_us`) |
| `camera_sync` | - | As in the `shot` record |
| `flags` | - | `flashes_in_exposure`, `shutter_timeout`, `shutter_a_seen`, `shutter_b_seen`, as in the `shot` record |
| `bank_mv`, `bank_t_us` | mV, us | The last bank measurement before the frame, as in the `shot` record |

Changes of other records:

- `watch` stop record: `why` has one more value, `"calibration"`.
- The `settings` objects (the `get` ack record, the `shot` record and the `dump` record) have the three new settings at the end.
- The list `ignored` of the `dump` record has a maximum of 28 entries (0.7.0: 30), so that the line has less than 4000 characters.
- Worst lines with the line end (host test): `dump` 3978 characters, `shot` 3568, `calframe` 1933, `cal` start 232, `cal` end 2114.

Sequence of one command: the `ack`; `watch` stop (only if the watch frames ran); `state` (only if its values changed); `cal` start; the `calframe` records; `cal` end; `state` and `watch` start (only if the watch frames run again). The `ack` can come before or after the first records: use the `cal` records, not the place of the `ack`. When the app has the `cal` end record, the firmware accepts the next `calframes`.

### 11.5 Old firmware

Firmware 0.7.0 and earlier (`proto` 5 or less) does not have the command. It gives `ok` `false`: "Refused: The command 'calframes' is not known. Type 'help'."

### 11.6 Items that are open

- The bench trial of issue #527 ran `calframes 8` with the cameras in stream mode: 64 flashes with `camera_sync delay`, no flash with `strobe` ([calibration fixture specification](calibration-fixture-spec.md), section 14.6). The full bench test did not run. The firmware README has the bench test (section "Bench test of protocol version 6").
- The light was sufficient in one condition: with the fixture 0.61 m from the enclosure and cameras in stream mode (exposure -6, gain 15), the default pattern (8 flashes of 40 us, 1500 us apart) showed the four balls clearly, and the brightest pixel was 252 of 255 (28 December 2026, issue #527). The light for other distances and for the trigger mode is not known. The pattern is a first value.
- Nobody measured the shortest time that a camera needs between two triggers. The firmware gives one watch period or more around a command. The bench test measures the times between the camera triggers before and after a command: the cameras must give a frame for each trigger.
- The time of frame 0 after the start record (5 ms), the 255 ms between the frames, the limit for a late frame (62500 us) and the longest wait before a sequence (5000 us) are first values. Nobody measured the jitter of the shutter signals.
- No host test compiles `strobe.c` and `shot.c`: they need ESP-IDF. The host tests examine the decisions (`strobe_check_cal_flash()`, `cal_check_request()`), the schedule and the records.
- [The safety document](../../docs/safety.md), section 2.5, gives the exposure of the calibration flashes. It is a calculation, not a measurement.

## 12. Protocol version 7

**Status: implemented in firmware 0.9.0. The version ran on a board on 27 December 2026, but the bench test of the two fields did not run.** Issue #429 is the source. The owner made the decision on 25 December 2026. The host tests of the pure functions pass.

Before version 7, a part of the firmware that did not start, and the reason of the last reset, were only console text. The app does not read this text. Version 7 puts them in the `hello` record, so that the app can tell the user before the first shot.

Version 7 keeps everything of version 6. It adds two fields at the end of `hello`.

- `hello`: `fw` `"0.9.0"`, `proto` `7`.
- No command, no setting and no other record changes. The console text does not change. The start sequence and the strobe rules do not change.

### 12.1 The health of the controller in hello

| Field | Unit | Meaning |
| --- | --- | --- |
| `reset` | - | The reason of the last reset, one word (the table below) |
| `failed` | - | The names of the parts that did not start. An empty list if all parts started. |

Examples:

    @{"t":"hello","fw":"0.9.0","proto":7,"now_us":5000000,"boot":7,"ring_s":16,"reset":"power_on","failed":[]}
    @{"t":"hello","fw":"0.9.0","proto":7,"now_us":1,"boot":2,"ring_s":16,"reset":"brownout","failed":["mic","radar"]}

- The two values do not change until the next start-up. The `hello` at start-up and the `hello` after `info` have the same values.
- The longest line has 232 characters with the line end (host test: all parts failed).

| `reset` | Meaning |
| --- | --- |
| `power_on` | The power came on. The documents of the ESP32-S3 give the same reason for the RESET button (pin EN). It does not exclude a problem of the supply voltage (see below). |
| `external` | An external pin. The ESP32-S3 probably does not give it. |
| `software` | The firmware restarted itself |
| `panic` | The firmware stopped because of an error |
| `int_wdt`, `task_wdt`, `wdt` | The interrupt watchdog, the task watchdog, a different watchdog |
| `deep_sleep` | The end of a deep sleep. This firmware does not use it. |
| `brownout` | The supply voltage was too low |
| `sdio` | A reset through SDIO. The ESP32-S3 probably does not give it. |
| `usb`, `jtag` | A reset through the USB port (for example after a firmware update), a reset through JTAG |
| `unknown` | A different reason, or the chip does not know it. A disturbance (glitch) of the supply voltage or of the clock also gives it. |

**`power_on` does not exclude a problem of the supply voltage.** In the source of ESP-IDF 5.5, the ESP32-S3 has the same value (0x01) for three causes: the power came on, a chip reset because of a low supply voltage, and a reset by the super watchdog. The firmware cannot separate them, thus all three give `power_on`. Only a low supply voltage that the brownout detector reports gives `brownout`. The app gives no message for `power_on` and `unknown`. If the controller starts again and nobody disconnected it or pushed RESET, also examine the USB cable and the power supply when the word is `power_on` or `unknown`. This comes from the source, not from a test on a board.

`failed` has the names in this sequence:

| Name | Part | What does not operate |
| --- | --- | --- |
| `adc` | The measurement of the bank voltage | The firmware refuses to arm |
| `strobe` | The strobe module | The firmware refuses to arm. The flash command and ARM are low. |
| `link` | The driver of the USB port | The firmware cannot send a record, and the console does not start. Thus this name never comes in a record of the firmware. It is in the list only so that the list is complete. |
| `camera` | The camera triggers and the capture of the shutter signals | The triggers or the shutter times |
| `mic` | The microphone trigger | The microphone starts no shot |
| `radar` | The radar receiver and its ring buffer | Shots have no radar data, and the radar starts no shot. The data of a missed shot can also be absent: without the ring buffer, the firmware refuses the command `dump`, and `failed` has `radar`, not `dump`. |
| `sequencer` | The shot sequencer | The controller makes no shots |
| `dump` | The task for the data of a missed shot | The command `dump` |

**A name tells that the firmware could not start its own driver, timer, task or memory. It does not examine the part on the cable.** The radar, the microphone and the cameras give no answer that the start examines. If the radar is disconnected, `failed` is empty, and the samples are zeros or noise.

**`failed` tells only the result of the start.** A part can fail later, and `hello` does not tell it. For example, if the radar receiver does not start again after a restart of its clocks, `failed` stays empty. The start of `dump` also has no failure if there is no memory for the detector values: the dump then sends no detector values.

### 12.2 What the app does

- A `failed` list with names: one error message with the names, what does not operate, and what to do. It is also an `error` line in `events.jsonl`. The top bar shows the names in red until the controller starts again without a failure or the link is lost.
- `reset` is `brownout`, `panic`, `int_wdt`, `task_wdt` or `wdt`: one warning. It comes before the error.
- The messages come one time for each `boot` value in a session: not again at a new connection to the same start-up, but again after a restart.
- The arm rules of the app do not use the two fields.
- A field that is absent (version 6 or less) or that has a wrong type: the health is not known, and the app gives no message. A name or a word that the app does not know: the message has the name, and a word gives no message.

### 12.3 Items that are open

- The app read the `hello` record of firmware 0.13.0 from a board on 28 and 29 December 2026, but no document gives the values of the two fields. Nobody did the bench test of the firmware README (section "Bench test of protocol version 7").
- A check that finds a disconnected radar, microphone or camera at the start does not exist.

### 12.4 Firmware 0.11.0: the settings of the club detector

**Status: implemented in firmware 0.11.0. This version ran on a board of revision N on 27 December 2026 with no swing ([the firmware README](../firmware/README.md), section "The club detector"). With firmware 0.13.0, detector v1 started 13 real shots on 29 December 2026 (issue #546).** Issue #413 is the source. CI builds it with ESP-IDF 5.5.6 with no compiler warnings, and the host tests pass. Detector v1 with fixed parameters ran on a board in a bench build ([the test bench document](radar-detector-bench.md), section 8.4).

Firmware 0.11.0 keeps protocol version 7: `hello` has `fw` `"0.11.0"` and `proto` `7`. It adds six settings, as firmware 0.6.1 added a setting to version 4 (section 9.5). No record, no field outside `settings` and `ranges`, and no command is new. An app that knows version 7 reads the names and the ranges from the answer to `get`. A new protocol version would make such an app refuse the controller, with no advantage.

| Name | Default | Range | Unit | Function |
| --- | --- | --- | --- | --- |
| `radar_detector` | 1 | 0 or 1 | - | The club detector: 0: v0 (block power). 1: v1 (speed band and direction). |
| `radar_min_hz` | 1500 | 200 to 5000 | Hz | v1: low limit of the speed band. 161 Hz is 1 m/s. |
| `radar_max_hz` | 10000 | 1000 to 23800 | Hz | v1: high limit of the speed band |
| `radar_dir_ratio` | 2.0 | 0.0 to 100.0 | - | v1: the minimum of the approaching power divided by the receding power |
| `radar_direction` | -1 | -1 to 1 | - | v1: the sign of the frequency of a club that comes nearer. 0: the two sides. |
| `radar_track_hz` | 0 | 0 to 10000 | Hz | v1: the largest step of the peak between two consecutive blocks. 0: off. |

- `radar_direction` is the first setting with a negative value. The value and the low limit in `ranges` are JSON integers with a `-`. `set` accepts one `-` before the digits, and no `+`.
- The six settings change only while the sequencer is IDLE and the strobe is disarmed. The text of the refusal is `change the radar detector settings while the strobe is disarmed.` After `stop`, a `set` waits up to 2.5 s for IDLE, as for the watch settings (section 8.1). Thus the `ack` can be late by the same time.
- `radar_max_hz` must be `radar_min_hz` plus 200 Hz or more. The firmware examines the rule at each `set` with the current value of the other setting: the sequence of the two commands is important.
- A changed value that the selected detector uses starts the detector again. A `set` to the present value, or a change of a setting of v1 while `radar_detector` is 0, does not. v1 gives no detection for the first 20 blocks (100 ms) after a start.
- Known limit (firmware 0.11.0 to 0.14.0; section 16.5 changes the defaults): with the default settings, a radar start gives no images of the ball, and usually no microphone time. The flashes come immediately after the detection and end after approximately 12.5 ms, and the firmware waits only 50 ms (`mic_wait_ms`) for the microphone. The measured times from the detection to the first microphone edge are 47 ms to 106 ms (issue #413). The edge then comes during the shot or its lock-out, so the microphone cannot start a second shot. This also applies to firmware 0.12.0 and 0.13.0 with their default settings: in 9 of 9 shots of 29 December 2026 the ball was at rest in the pictures (issue #546). For a radar start, set the club flashes and `mic_wait_ms` (sections 13 and 14; they are off by default), or use the microphone start (`radar_enable` 0).
- Known limit: the first 20 blocks (100 ms) that the firmware does not ignore after a start of v1 make its noise floor, with no check of their power. A strong movement in this time makes v1 insensitive: in a computer test, the first detection came 1 s to 6 s later. A changed setting of the detector, `radar restart` and the end of the 5 s after the start of the radar clocks can cause this. Do not move in front of the radar at these times.
- `radar_threshold` and `radar_blocks` apply to the two detectors, and they change at any time as before.
- The values of `shot_det` and `dump_det` are the values of the selected detector. A block that the firmware ignores (a flash, the first 5 s after the start-up) has the value 0. Before 0.11.0 it had the value of v0.
- The `settings` objects have the six settings at the end. The list `ignored` of the `dump` record has a maximum of 24 entries (0.8.0 to 0.10.0: 28), so that the line has less than 4000 characters.
- Worst lines with the line end (host test): `dump` 3968 characters, `shot` 3726, `ack` of `get` 1945.
- The simulated controller has the six settings (`fw` `"0.11.0-sim"`). It keeps the values only: its detector values and its shots do not depend on them.
- The command `radar` shows the step time of the detector. [The firmware README](../firmware/README.md), section "The club detector", has the first measurement.

## 13. Protocol version 8

**Status: implemented in firmware 0.12.0.** Issue #504 is the source. The owner decided on 27 December 2026 that a shot has club flashes and ball flashes, and that a shot with no sound gets predicted ball flashes. The host tests of the pure functions pass. The club flashes ran on a rev N board on 27 December 2026 with no sound ([the firmware README](../firmware/README.md), section "Bench test of the club flashes"). With firmware 0.13.0 and `club_auto` 1, the microphone edge started the ball flashes in 4 of 13 real shots on 29 December 2026, and the prediction started them in 9 (issue #546). The predicted start from `ball_predict_us` alone has no recorded test on hardware.

On the bench, the radar detection came 47 ms to 106 ms before the first microphone edge. Version 8 uses this time: the radar detection starts flashes that show the club, and the microphone edge (the impact) starts the flashes that show the ball. If no edge comes, the ball flashes start at a predicted time.

Version 8 keeps everything of version 7 and of section 12.4. The changes are:

- `hello`: `fw` `"0.12.0"`, `proto` `8`.
- Four settings (section 13.1).
- Three fields at the end of the `shot` record (section 13.2). The `flash` fields and `frame_flash_us` do not change.
- `flashes_in_exposure` can be `null` in the `shot` record and in the `calframe` record (section 13.3).
- A line has less than 5000 characters (before: 4000).

No command is new. The strobe rules do not change.

### 13.1 The club flashes

| Name | Default | Range | Unit | Function |
| --- | --- | --- | --- | --- |
| `club_flash_count` | 0 | 0 to 16 | - | The largest number of club flashes. 0: no club flash. The shot is then the same as a shot of version 7. |
| `club_flash_period_us` | 5000 (first value) | 421 to 100000 | us | The time between two club flashes, start to start |
| `club_delay_us` | 30000 (first value) | 0 to 200000 | us | The time from the radar detection to the first club flash |
| `ball_predict_us` | 62000 (first value) | 0 to 500000 | us | The time from the radar detection to the ball flashes if no microphone edge came. 0: off. The default is the median of the measured times to the edge. |

- The width of a club flash is `flash_width_us`. A separate width does not exist.
- The rules of `flash_period_us` apply to the club flashes with `flash_width_us`: the period is the width plus 420 us or more (R3 and a margin of 20 us: the firmware cannot give a shorter period), and (count - 1) x period + width is 500000 us or less. The firmware examines them at each `set` of one of these settings, also of `flash_width_us`, and also with `club_flash_count` 0.
- The four settings change only while the sequencer is IDLE and the strobe is disarmed. The text of the refusal is `change the club flash settings while the strobe is disarmed.` After `stop`, a `set` waits up to 2.5 s for IDLE, as for the watch settings (section 8.1). A changed value applies from the next arm.

The sequence of a shot with club flashes:

1. Only a shot that the radar started has club flashes. A shot that the microphone or `trig` started does not change.
2. The first club flash comes `club_delay_us` after `radar_us`. With `camera_sync` `strobe` it does not come before the two shutters are open plus `flash_delay_us`. If the shutters do not open, the shot has no flash, as before.
3. Each next club flash comes on the schedule of `club_flash_period_us` from the planned time of the first one. A late flash does not move the schedule. No club flash starts later than `mic_wait_ms` after `radar_us`.
4. Each club flash is one flash sequence with one flash. The strobe module examines all its rules for each of them (R1 to R7, and R15: 32 shot flashes or less in 500 ms). 16 club flashes and 16 ball flashes obey R15.
5. The first microphone edge stops the club flashes, also if not all of them occurred. The ball flashes (`flash_count`, `flash_width_us`, `flash_period_us`) start immediately, but not less than 420 us after the end of the last club flash (R3 and a margin of 20 us). `camera_delay_us` has no effect on this shot.
6. If no edge came until `ball_predict_us` after `radar_us`, the club flashes stop and the ball flashes start at that time, with the same gap of 420 us after the last club flash. No club flash starts at or after the predicted time. An edge at the predicted time counts as an edge. A later edge does not change the flashes. If it comes until `mic_wait_ms` after `radar_us`, its time is in `mic_us` and `mic_seen` is `true`: the shot waits for it until then. With `camera_sync` `strobe`, the ball flashes do not come before the time of step 2.
7. If `ball_predict_us` is 0, or later than `mic_wait_ms`, step 6 does not apply. If no edge then comes until `mic_wait_ms` after `radar_us`, the shot has no ball flash. An edge at a later time does not count for this shot.
8. If the strobe module refuses a club flash, no more club flashes come. The microphone edge or the predicted time still starts the ball flashes, and the strobe module decides again.
9. `stop` ends the shot: no more flashes.

With `mic_enable` 0, no edge can come. The predicted ball flashes then come in each shot with club flashes. If step 6 does not apply, the shot ends after the last club flash with no ball flash.

Set `mic_wait_ms` before you use the club flashes. Its default (50 ms) is shorter than most of the measured times to the impact. 150 ms contains all of them. With the default, the predicted time (62 ms) is later than `mic_wait_ms`, so the shot also has no predicted ball flashes. Set `radar_post_ms` to 200 ms, so that the radar window contains the impact.

The answer to `set club_flash_count` and to `set mic_wait_ms` has one more line if `mic_wait_ms` ends before the end of the last club flash (`club_delay_us` + (count - 1) x `club_flash_period_us` + `flash_width_us`) and step 6 does not apply: `Warning: mic_wait_ms is shorter than the club flashes. With no microphone edge in this time, a shot has no ball flash.` The `set` is accepted (`ok` `true`). The other settings do not give this line (from version 9, the settings of section 14.1 and `radar_detector` also give it). No line does not tell that the wait is long enough for the impact: 4 club flashes end 45 ms after the detection, before the default wait ends.

Two limits:

- R15 counts the club flashes and the ball flashes of all shots. With 16 + 16 flashes and a `lockout_ms` that is too short, the club flashes of the next shot can use the budget, and its ball flashes are refused. The two error fields tell it. In a model of 4 shots in sequence, all flashes came with `lockout_ms` 400 and 500. With 300, the shots 2 and 4 had no flash.
- `camera_sync` `strobe` is permitted with club flashes, but it is not useful for cameras in the trigger mode: the camera trigger comes at the radar detection, and one exposure usually ends before the ball flashes. The club flashes are for cameras in the stream mode with `camera_sync` `delay`.

With `mic_blank` 1, the firmware also ignores the microphone near each club flash (section 9.2). An impact in this time gives no edge, and the ball flashes then start at the predicted time. Use `mic_blank` 0 (the default).

### 13.2 Records

The `shot` record has three new fields after `mic_blanked`:

| Field | Unit | Meaning |
| --- | --- | --- |
| `club_flash_us` | us | A list: the start of each club flash. Empty if there was none. The times have the same source as `flash_us`. |
| `club_flash_error` | - | Why the strobe module refused a club flash, in words. `null` if it refused none. The flashes before the refusal are in `club_flash_us`. |
| `ball_start` | - | What started the ball flashes of a shot with club flashes: `"mic"` (the microphone edge) or `"predicted"` (`ball_predict_us`). `null` if the shot has no ball flash, and in each shot without club flashes (`club_flash_count` 0, or a start from the microphone or `trig`). |

With `ball_start` `"predicted"`, the impact is possibly before or after the ball flashes. `mic_us` is then `null` or later than the predicted time.


- `flash_us`, `frame_flash_us` and `flash` are for the ball flashes only.
- `flash_error` is for the ball flashes only. New texts: `No microphone edge came within mic_wait_ms. No ball flash was given.` and, with `mic_enable` 0, `mic_enable is 0, so no microphone edge can start the ball flashes. No ball flash was given.`
- The firmware ignores the radar detection from the first flash of a group to 1.5 ms after the last one. Club flashes that are 20 ms apart or less are one group. Thus the detector values in `shot_det` are 0 for this time. The radar samples do not change.
- Worst lines with the line end (host test): `shot` 4447 characters, `dump` 4088, `ack` of `get` 2183. The list `ignored` of the `dump` record keeps its maximum of 24 entries.

### 13.3 The flag flashes_in_exposure

With `camera_sync` `delay`, the firmware does not wait for the shutter signals. Cameras in the stream mode make their images without the camera trigger. Thus the firmware does not know which exposures belong to the shot, and `true` or `false` would have no meaning.

- `camera_sync` `delay`: the flag is `null` in the `shot` record and in the `calframe` record. The edges in `shutter_a` and `shutter_b` stay in the record.
- `camera_sync` `strobe`: no change. The flag is for the ball flashes only.
- The app does not fail the check `flashes_in_exposure` for `null` with `camera_sync` `delay`. The text of the check tells that the app did not examine it. Before version 8, the firmware sent `false` for most of these shots, and each of them failed a necessary check. The triage report shows the step "exposure" as not known.
- This also applies with `club_flash_count` 0, to the shots of the microphone and of `trig`, and to the calibration frames.
- The app uses `camera_sync` `delay` for each session with cameras in stream mode: shots, watch frames and calibration frames (issue #527; [capture app design](capture-app-design.md), section 7.3). Thus this flag is always `null` there: the app examines the light in the pictures. A real fault of cameras in the trigger mode with `delay` does not fail the check any more.

This is a decision of the build agent. The owner has not confirmed it.

### 13.4 Old firmware and old apps

- An app that knows versions up to 7 refuses a controller with version 8 ([the compatibility table](compatibility.md)).
- An app that knows version 8 accepts the older versions. It then has no club flashes: `club_flash_us` is an empty list and `ball_start` is `None`.

### 13.5 Items that are open

- On the bench, the club flashes of 7 shots caused no false edge of the microphone (firmware README, section "Bench test of the club flashes"). A false edge starts the ball flashes too early. It is not known if the ball flashes cause a false edge: after a predicted start, such an edge would be in `mic_us`.
- The predicted ball flashes ran on a board only with `club_auto` 1 (section 14.5). The start at `ball_predict_us` has no recorded test on hardware.
- The time from the edge to the first ball flash is not measured.
- The defaults of the period, the delay and the predicted time are first values. The measured times to the edge are 47 ms to 106 ms, so one predicted time is not correct for each swing. The times do not follow the speed of the club. With `club_auto` 1 (version 9, section 14) the firmware calculates them from the speed, but the error can be large (section 14.5).
- The simulated controller has the club flashes (`fw` `"0.12.0-sim"`). With them, its microphone edge comes 60 ms after the radar detection. A test can change this time, or make a shot with no edge (attribute `club_mic_delay_us` of the simulator).
- The app ignores the radar data from each club flash to 0.3 ms after it (since the radar step 2.0.0, issue #627; 1.5 ms before). The club speed needs 2 ms of free data, so club flashes less than approximately 2.3 ms apart leave no data between them. The replay tool of the detectors uses blocks of 5 ms: with club flashes 5 ms apart or less, each block during the club flashes is blanked.

## 14. Protocol version 9

**Status: implemented in firmware 0.13.0. It ran on a board of revision N for 13 real chip shots on 29 December 2026 (issue #546). The bench test of the firmware README did not run.** Issue #286 (part C2 of issue #504) is the source. The host tests of the pure functions pass.

The radar measures the speed of the club after the detection, and the firmware uses it to set the times of the flashes of the shot. Version 9 keeps everything of version 8. The changes are:

- `hello`: `fw` `"0.13.0"`, `proto` `9`.
- Two settings, `club_auto` and `impact_margin_us` (section 14.1). With `club_auto` 0 (the default), a shot is the same as a shot of version 8, but the record has the two new fields.
- Two fields at the end of the `shot` record (section 14.3).

No command is new. The strobe rules do not change.

### 14.1 The settings club_auto and impact_margin_us

| Name | Default | Range | Unit | Function |
| --- | --- | --- | --- | --- |
| `club_auto` | 0 | 0 or 1 | - | 1: in a shot that the radar started with detector v1 (`radar_detector` 1), the club speed gives the times of the flashes. 0: the settings give all the times. |
| `impact_margin_us` | 0 | 0 to 50000 | us | With `club_auto` 1 and a predicted time of the impact: the time from the predicted impact to the start of the ball flashes, if no microphone edge came (section 14.2, step 8). |

- The two settings change only in IDLE, with the same refusal and the same wait as the club flash settings (section 13.1). They apply from the next arm.
- With `radar_detector` 0, `club_auto` has no effect. With `club_auto` 0, `impact_margin_us` has no effect.
- The answer to `set club_auto`, `set impact_margin_us`, `set radar_detector`, `set club_flash_count` and `set mic_wait_ms` has one more line if `club_auto` is 1 with detector v1 and `mic_wait_ms` is less than 140 ms plus `impact_margin_us`: `Warning: mic_wait_ms is less than 140 ms plus impact_margin_us. With club_auto 1, the impact of a slow swing or the predicted start can come later than mic_wait_ms, and the shot then has no ball flash.` The `set` is accepted. The slowest speed that the radar can give (5.24 m/s) has its predicted impact 136 ms after the detection. If this condition is not true, the condition of the warning of section 13.1 applies to these five settings.

### 14.2 The sequence of the shot

The rules of section 13.1 apply, with these changes:

1. The measurement uses the radar data from 10 ms to 30 ms after the detection. The speed is known approximately 31 ms after the detection (30 ms and the time of the detector, calculated from the measured step time of 0.6 ms to 1.0 ms). **No club flash comes before it.** A shorter `club_delay_us` or `ball_predict_us` applies only from this time.
2. **A microphone edge before the speed is known** starts the ball flashes immediately, with `flash_count` and `flash_period_us`. The shot has no club flash, and the two new fields are `null`.
3. When the speed is known, the firmware calculates the predicted time of the impact: 7 ms + 676 / speed (m/s) ms after the detection ([radar test bench](radar-detector-bench.md), section 10). It is valid from 30 ms to 180 ms.
4. A table gives the periods. Its input is 1.53 x the speed of the radar, because the club is faster at the impact than the radar speed. The recorded chips gave this factor, with a standard deviation of 9 %. **Nobody measured it for a full swing, and it is probably not the same there** (radar test bench, sections 10.4 and 11.7). Firmware 0.13.0 to 0.15.1 used 1.7, a rough first value.

| 1.53 x radar speed | Radar speed | Ball flashes | Period of the club flashes |
| --- | --- | --- | --- |
| less than 8 m/s | less than 5.2 m/s | 8, 8500 us apart | 5000 us |
| 8 m/s to less than 10 m/s | 5.2 m/s to less than 6.5 m/s | 7, 4400 us apart | 5000 us |
| 10 m/s to less than 25 m/s | 6.5 m/s to less than 16.3 m/s | 8, 3500 us apart | 3500 us |
| 25 m/s to less than 30 m/s | 16.3 m/s to less than 19.6 m/s | 8, 2000 us apart | 1750 us |
| 30 m/s or more | 19.6 m/s or more | 8, 1500 us apart | 1500 us |

   This is the table of firmware 0.16.0. The row of 1500 us is for a full swing (issue #690). The other rows are those of firmware 0.15.1, a decision of the owner (issue #643); there the last row started at 25 m/s, and the limits on the radar were 4.7, 5.9 and 14.7 m/s. The reason for the row of 3500 us is a calculation with synthetic shots, a simple model of the bounce on the mat and the new flight fit: at 2000 us, few images remain after the bounce of a slow ball ([radar test bench](radar-detector-bench.md), section 10.1). No real record has 3500 us: a bench session must check it. The radar gives no speed below 5.24 m/s here, thus no shot gets the first row with `club_auto` 1. With `club_auto` 2 (the default, section 16.2) it gives 3.68 m/s or more, thus a shot of 3.68 m/s to 5.2 m/s on the radar gets the first row. Firmware 0.13.0 to 0.15.0 had 3 rows: less than 12 m/s 8 flashes 8500 us apart (club 5000 us), 12 m/s to less than 25 m/s 7 flashes 4400 us apart (club 3500 us), 25 m/s or more 8 flashes 1750 us apart (club 1750 us). The protocol version does not tell which table a controller has: `fw` in `hello` tells it, and `flash` in the `shot` record gives the count and the period of the shot.

5. `flash_count` is the largest number of ball flashes: the table can give fewer, never more. `club_flash_count` is the largest number of club flashes, and `flash_width_us` is the width of all flashes. If a row does not obey the rules R3 and R4 with these settings, step 9 applies.
6. The last club flash is planned one period before the predicted time: the first one comes `club_flash_count` periods before it. If that time is in the past, the club flashes start immediately, and only the flashes before the predicted time come. `impact_margin_us` does not change this schedule: no club flash comes at or after the predicted time of the impact, also if the ball flashes start later.
7. A microphone edge that comes at or before the predicted start of step 8 stops the club flashes and starts the ball flashes, with the count and the period of the table. If step 8 gives no predicted start, this applies until `mic_wait_ms`. **An edge after the predicted start does not change the flashes**: the ball flashes started before it. The record has its time, as in section 13.1.
8. If no edge came until the predicted time of the impact plus `impact_margin_us`, the ball flashes start then (`ball_start` `"predicted"`). This start replaces the value of `ball_predict_us`, but `ball_predict_us` 0 still switches it off. If this start (with the margin) is later than `mic_wait_ms`, there is no predicted start: a shot with no edge until `mic_wait_ms` then has no ball flash. This is the same rule as for a `ball_predict_us` later than `mic_wait_ms` (section 13.1).
9. **No value.** If the radar gives no speed, or the speed has no valid predicted time (faster than 29.4 m/s on the radar), the settings `club_delay_us`, `club_flash_period_us`, `flash_count`, `flash_period_us` and `ball_predict_us` give all the times, as in version 8 but not before the speed is known. `impact_margin_us` is not used. `impact_pred_us` is then `null`.
10. If the radar gives no answer (for example after a stop of its clocks), the wait ends 40 ms after the detection, and step 9 applies.
11. With `club_flash_count` 0 and `club_auto` 1, the shot has no club flash, but it still waits for the edge or the predicted time before the ball flashes.

The strobe module examines its rules for each flash as before (R1 to R7 and R15).

### 14.3 Records

The `shot` record has two new fields after `ball_start`:

| Field | Unit | Meaning |
| --- | --- | --- |
| `club_speed_mps` | m/s | The club speed that the radar measured, with 2 decimals. It is the speed along the line of sight, without the factor 1.7: not the club speed at the impact. `null`: no value, an edge or a `stop` before the speed was known, `club_auto` 0, detector v0, or a start from the microphone or `trig`. |
| `impact_pred_us` | us | The predicted time of the impact, without `impact_margin_us`, a time of the controller as `radar_us`. **A number tells that the club speed gave the times of the flashes. `null` tells that the settings gave them.** |

- `flash` has the count and the period of the ball flashes that the firmware used: with a number in `impact_pred_us`, the values of the table. `settings` always has the settings.
- The period of the club flashes is not a field. `club_flash_us` has the times.
- A list for `club_speed_mps` and `impact_pred_us`: a number and a number (the speed gave the times), a number and `null` (the speed has no valid predicted time), `null` and `null` (no speed).
- Worst lines with the line end (host test): `shot` 4566 characters, `dump` 4141, `ack` of `get` 2283. The list `ignored` of the `dump` record keeps its maximum of 24 entries.

### 14.4 Old firmware and old apps

- An app that knows versions up to 8 refuses a controller with version 9 ([the compatibility table](compatibility.md)).
- An app that knows version 9 accepts the older versions. The two fields are then `None`.

### 14.5 Items that are open

- `club_auto` ran on a board for 13 chip shots on 29 December 2026 (issue #546, `impact_margin_us` 0, radar speed 8.8 m/s to 13.8 m/s). The prediction started the ball flashes in 9 shots and the microphone edge in 4. In the 12 shots with an edge, the edge came 2.3 ms before to 30.2 ms after the predicted time (median 5.4 ms after it), with no clear relation to the speed. It is not proved that each edge is the impact. No full swing was measured. The time at which the speed is known on the controller is not measured.
- The factor 1.7, the table and the model of the impact time are first values. The model comes from 19 short swings of one person (radar test bench, section 10.2).
- **With `impact_margin_us` 0, the predicted start frequently comes before the microphone edge.** This occurs in 12 of the 19 recorded hits (radar test bench, section 10.2; calculated, not run). With the row 7 x 4400 us of firmware 0.13.0 to 0.15.0, those 12 shots would have 1 to 3 ball flashes before the edge. The fast row of these versions (8 x 1750 us, 12.25 ms long) is more sensitive: with the largest error of the 19 hits (10.7 ms too early), 7 of the 8 flashes would come before the edge. No fast swing was measured.
- **The value of `impact_margin_us` is a decision of the owner after bench tests.** With 11000, no predicted start of the 19 hits comes before the edge. With 5000, 5 of them do. Each millisecond of the margin also moves the ball flashes 1 ms later in a shot with no edge.
- **A step at 29.4 m/s on the radar.** Immediately below this speed the predicted time is 30 ms after the detection. At or above it there is no predicted time, and the settings apply: with no edge, the ball flashes start at `ball_predict_us`. With its default (62 ms), this is approximately 32 ms later. The club flashes of the settings can then come after the impact. With a microphone edge, the edge starts the ball flashes in the two cases.
- The period of 8500 us needs 59.5 ms for 8 flashes, the row of 4400 us needs 26.4 ms for 7, and the row of 3500 us needs 24.5 ms for 8. The app calculates its exposure rule from the settings (`flash_delay_us` + (`flash_count` - 1) x `flash_period_us` + `flash_width_us`). It does not know the values of the table.
- The simulated controller does not measure a speed. Its attribute `club_speed_mps` gives it (12.7 m/s, or `None` for no value), and it is known 31 ms after the detection.
- The simulated controller has `fw` `"0.13.0-sim"` and `proto` 9. A test can select an older protocol version (2 to 8): it then has the `fw` text of that version, for example `"0.12.0-sim"` for version 8, and only the functions of that version. For version 7 it is `"0.11.0-sim"`, and for version 4 `"0.6.1-sim"`.

## 15. Protocol version 10

**Status: implemented in firmware 0.14.0.** It ran on a rev N board on 30 December 2026: first a measurement of the step time ([the test bench](radar-detector-bench.md), section 11.4), then 14 swings with a radar start and `club_auto` 2, with `impact_margin_us` 0 (issue #625). The microphone edge started the ball flashes in 7 of them and the prediction in 7. **Version 11 changes some numbers of this section: section 16.2.** Issue #546 is the source. [The design](radar-impact-prediction.md) gives the method. The host tests of the pure functions pass.

The radar data make a curve while the club moves past the radar. The firmware fits this curve during the shot and calculates the time of the pass. From it, it predicts the impact, again with each new estimate. Version 10 keeps everything of version 9. The changes are:

- `hello`: `fw` `"0.14.0"`, `proto` `10`.
- A new value 2 of `club_auto`, and two settings, `impact_offset_mm` and `mic_early_us` (section 15.1). With `club_auto` 0 or 1, a shot and its record are the same as in version 9.
- Two optional fields at the end of the `shot` record (section 15.3).

No command is new. The strobe rules do not change.

### 15.1 The settings

| Name | Default | Range | Unit | Function |
| --- | --- | --- | --- | --- |
| `club_auto` | 0 | 0 to 2 | - | 0 and 1: section 14.1. 2: in a shot that the radar started with detector v1 (`radar_detector` 1), the radar curve gives the times of the flashes. |
| `impact_offset_mm` | 50 | 0 to 400 | mm | With `club_auto` 2: the distance from the pass at the radar to the impact, in the speed scale of the radar. |
| `mic_early_us` | 7000 | 0 to 50000 | us | With `club_auto` 2: a microphone edge that comes more than this time before the predicted impact starts nothing. |

- The settings change only in IDLE, with the same refusal and the same wait as the club flash settings (section 13.1). They apply from the next arm.
- `impact_margin_us` operates with `club_auto` 2 as with 1.
- With `club_auto` 0 or 1, or with `radar_detector` 0, `impact_offset_mm` and `mic_early_us` have no effect.
- With `club_auto` 2 and detector v1, the settings of section 14.1 and `impact_offset_mm` give this warning if `mic_wait_ms` is less than 140 ms plus `impact_offset_mm` / 6.44 ms plus `impact_margin_us`: `Warning: mic_wait_ms is less than 140 ms plus impact_offset_mm / 6.44 plus impact_margin_us. With club_auto 2, the impact of a slow swing or the predicted start can come later than mic_wait_ms, and the shot then has no ball flash.` With the defaults, the limit is 147.8 ms. The number 6.44 is the lowest speed of a valid curve (6.44 m/s: 0.92 x the lowest reference speed of 7 m/s). This text replaces the text of section 14.1. If the condition is not true, the condition of section 13.1 applies.

### 15.2 The sequence of the shot

The rules of section 13.1 apply, with these changes:

1. After the detection, the radar task fits the curve again with each part of the radar data. An estimate has the pass time and the speed. **No club flash and no predicted start come before the first estimate.** The estimate can be known only 8 ms to 16 ms before the impact.
2. The predicted time of the impact is the pass time plus `impact_offset_mm` x 1000 / speed (m/s) us: 4.2 ms after the pass with 50 mm and 12 m/s.
3. The table of section 14.2 gives the periods and the count of the ball flashes, with the speed of the estimate. `flash_count` and `club_flash_count` are the largest numbers. The speed of an estimate is always 6.44 m/s to 17.48 m/s (the reference speeds of the fit), so the table always has a row. **A swing that is faster than approximately 17 m/s on the radar** gives an estimate with the highest speed and a pass time that is late: the ball flashes can come some milliseconds too late. The record does not mark it. The recorded swings go only up to 15.3 m/s, and full swings are not tested.
4. The club flashes come at whole periods before the predicted impact, the last one a period before it. If the time is short, fewer club flashes come. No club flash comes at or after the predicted impact.
5. **Each new estimate replaces the one before it until the ball flashes start.** The club flashes that remain move with it, and the period and the count can change. The firmware leaves out a time that is less than half a period after the last club flash.
6. The predicted start of the ball flashes is the predicted impact plus `impact_margin_us`. `ball_predict_us` 0 switches it off, and a start later than `mic_wait_ms` does not come, as in section 14.2, step 8. If a new estimate moves this start into the past, the ball flashes start at once (400 us or more after a club flash, rule R3). If the start of an estimate is later than `mic_wait_ms`, the shot does not end before the end of `mic_wait_ms`, also with `mic_enable` 0: a later estimate can still give a start in time.
7. **An early microphone edge** comes more than `mic_early_us` before the predicted impact in use at that time. It does not start the ball flashes. The firmware counts it, and the microphone listens again 2 ms later. The next edge that is not early starts the ball flashes. Without the rule, one sound before the impact would use the only edge of the shot. The firmware does not examine an ignored edge again: if a later estimate moves the prediction earlier, so that the edge would not be early any more, it still starts nothing. The next edge or the predicted start then starts the ball flashes. This did not occur in the replay of the 40 recorded shots.
8. **A microphone edge before the first estimate** starts the ball flashes immediately, with `flash_count` and `flash_period_us`, as in version 9.
9. **No estimate.** The wait ends 100 ms after the detection. The settings then give all the times, but not before the end of the wait: a `ball_predict_us` of less than 100 ms starts the ball flashes at this time, if it is not later than `mic_wait_ms`. If an estimate comes later, it replaces the settings.
10. `stop` stops the flashes at once, as before.
11. **The start of the ball flashes freezes the estimate**, at the predicted time and with a microphone edge. Later estimates have no effect on the shot and on its record.

The strobe module examines its rules for each flash as before (R1 to R7 and R15).

### 15.3 Records

The `shot` record has two new optional fields after `impact_pred_us`. An optional field with no value is not in the record.

| Field | Unit | Meaning |
| --- | --- | --- |
| `club_pass_us` | us | The time of the pass at the radar, a time of the controller as `radar_us`. It is from the estimate that the ball flashes used or, if the shot had no ball flashes, from the last estimate. Not in the record: `club_auto` 0 or 1, or no estimate before the start of the ball flashes. |
| `mic_early_ignored` | - | The number of the early microphone edges that started nothing. It is in the record, also with the value 0, if `club_pass_us` is in the record. |

- `club_pass_us`, `club_speed_mps` and `impact_pred_us` are of the same estimate: `impact_pred_us` is `club_pass_us` + `impact_offset_mm` x 1000 / speed. The speed in the record has two decimals, so a calculation from the record can be different by some microseconds.
- The reason for the frozen estimate: the app learns `impact_offset_mm` from `club_pass_us`, `club_speed_mps` and a reference time. The estimates after the pass are later (0.2 ms to 1.9 ms, the mean of each recorded session). A distance from them would be too small, and the next predicted start too early.
- The reference time of the app is the launch time of the image analysis. Only without it, the app uses the microphone time ([the design](radar-impact-prediction.md), section 5).
- If the ball flashes started before the first estimate, `club_speed_mps` and `impact_pred_us` are `null`, and `club_pass_us` is not in the record.
- `mic_us` is the first edge that was not early. If all the edges were early, it is the first early edge: `mic_early_ignored` is then 1 or more, and `ball_start` is not `"mic"`.
- `flash` has the count and the period that the firmware used.
- Worst lines with the line end (host test): `shot` 4689 characters, `dump` 4197, `ack` of `get` 2391.

### 15.4 Old firmware and old apps

- An app that knows versions up to 9 refuses a controller with version 10 ([the compatibility table](compatibility.md)).
- An app that knows version 10 accepts the older versions.

### 15.5 Items that are open

- Only 14 swings used `club_auto` 2 on hardware, all of one person with one club. The offset of 50 mm, the 7 ms, the wait of 100 ms and the 2 ms before the microphone listens again are first values.
- An early edge in the 2 ms after another early edge is not counted.
- With version 10, the app cannot change `impact_offset_mm` while the strobe is armed. A learned value applies from the next arm. Version 11 permits it (section 16.1).
- The clocks: the CPU has 240 MHz from this version (before: 160 MHz). The RMT (the strobe pulses), the capture timers of the shutter signals, the I2S of the radar and the system timer do not use the CPU clock.

## 16. Protocol version 11

**Status: implemented in firmware 0.15.0. It did not run on hardware.** Issue #625 is the source. The host tests of the pure functions pass.

Version 11 keeps everything of version 10. The changes are:

- `hello`: `fw` `"0.15.0"`, `proto` `11`. Firmware 0.15.1 also has version 11: it changes only the table of section 14.2 (issue #643). Firmware 0.16.0 also has version 11 (section 17).
- `set impact_offset_mm` is also permitted while the strobe is armed (section 16.1).
- Five defaults change (section 16.5).
- With `club_auto` 2: slower swings, a longer wait for the first estimate, and a different limit of the warning (section 16.2). A microphone edge in the margin starts the ball flashes with no delay (section 16.3).

No command, no record and no field is new. The strobe rules, the arm logic and the ranges of the settings do not change.

### 16.1 `impact_offset_mm` while the strobe is armed

- The firmware takes `set impact_offset_mm` in each state of the sequencer in which no shot runs: IDLE, READY and the lock-out. It does not disarm the strobe, and the arm time does not change. The second line of the answer is `The value applies from the next shot.`
- From the trigger of a shot to its last record, it refuses the command: `Refused: change impact_offset_mm while no shot is in progress.` After `stop`, while the last records go out, the command waits for IDLE as before (2.5 s at most).
- A shot takes one copy of all the settings at its start and uses only this copy, also for its record. A value that comes at the same time as the trigger is thus in the complete shot or not in it. `settings` in the `shot` record has the value that the shot used.
- The other settings of the club flashes, also `mic_early_us`, change only while the strobe is not armed, as before.
- The app sends the learned value between two shots only to a controller with version 11 or later. With version 10, the value waits for the end of the arm, as before.

### 16.2 The numbers of the radar curve

| Item | Version 10 | Version 11 |
| --- | --- | --- |
| Lowest speed of an estimate | 6.44 m/s (reference speed 7 m/s) | 3.68 m/s (reference speed 4 m/s) |
| Latest pass time after the detection | 139 ms | 159 ms |
| End of the wait with no estimate (section 15.2, step 9) | 100 ms | 140 ms |
| Limit of the warning for `mic_wait_ms` | 140 ms + `impact_offset_mm` / 6.44 ms + `impact_margin_us` | 160 ms + `impact_offset_mm` / 3.68 ms + `impact_margin_us` |

- The text of the warning is `Warning: mic_wait_ms is less than 160 ms plus impact_offset_mm / 3.68 plus impact_margin_us. With club_auto 2, the impact of a slow swing or the predicted start can come later than mic_wait_ms, and the shot then has no ball flash.` With 50 mm and a margin of 0, the limit is 173.6 ms. With a margin of 5000 it is 178.6 ms.
- The `set` that gives the warning is accepted. After "Apply the differences..." and after the `set` of a learned distance, the app shows the warning if it is still true after the last `set`. The app does not change a value because of it. An example is a unit profile from before version 9 with `mic_wait_ms` 50 and no `club_auto`: `club_auto` keeps the value of the controller, and with the value 2 a shot from the radar has no ball flash if its impact comes after 50 ms.
- [The test bench](radar-detector-bench.md), section 11.6, gives the reasons and the results.

### 16.3 The microphone corrects the start

With `club_auto` 2, a microphone edge from `mic_early_us` before the predicted impact to `impact_margin_us` after it starts the ball flashes. With no such edge, they start at the predicted impact plus the margin. Version 10 has this rule too, with one fault: an estimate that came in the margin could make a new schedule with a club flash after the first predicted impact. That flash and the gap of rule R3 (400 us) could delay the start by the edge. In version 11, no club flash comes after a predicted impact that passed, also if a later estimate moves the prediction.

The start of the ball flashes freezes the estimate, also for a start by an edge in the margin. An estimate that comes in the margin, before the start, replaces the one before it and goes into the record.

### 16.4 Old firmware and old apps

- An app that knows versions up to 10 refuses a controller with version 11 ([the compatibility table](compatibility.md)).
- An app that knows version 11 accepts the older versions.
- The simulated controller has `fw` `"0.16.0-sim"` and `proto` 11. It has the functions of section 17 and the table of 0.16.0 (section 14.2) with each protocol version from 9. With `proto` 10 it refuses `set impact_offset_mm` while the strobe is armed. It has the numbers of section 16.2 also with `proto` 10.

### 16.5 New defaults

Five settings have a new default (decisions of the owner of 30 December 2026, issue #625, and what they need to operate). The ranges do not change.

| Setting | Default of version 10 | Default of version 11 | Reason |
| --- | --- | --- | --- |
| `club_auto` | 0 | 2 | The prediction from the radar curve is the normal function |
| `impact_margin_us` | 0 | 5000 | The microphone corrects the start until 5 ms after the predicted impact |
| `radar_min_hz` | 1500 | 1050 | Slow chips. The mean curve is for the detections with this value |
| `mic_wait_ms` | 50 | 200 | The other defaults need 178.6 ms (section 16.2). 200 ms gives no warning with an `impact_offset_mm` of 128 or less |
| `club_flash_count` | 0 | 4 | Images of the club before the impact |

- `club_flash_count` 4: the complete default set obeys the strobe rules and gives no warning. A shot has 12 flashes or fewer (R15 permits 32 in 500 ms). A start by the microphone or by `trig`, and a shot with no estimate of the curve, have no club flash. With `club_auto` 2, the table of section 14.2 gives the period of the club flashes: `club_flash_period_us` and `club_delay_us` have no effect on them. A club flash immediately before the edge can delay the ball flashes by up to `flash_width_us` + 420 us (0.43 ms, R3).
- The club flashes need a predicted start. With `club_auto` 0 and a `mic_wait_ms` of less than 62 (`ball_predict_us`), an impact after `mic_wait_ms` gets no ball flash, and the warning of section 13 does not come, because the 4 club flashes end at 45 ms. The defaults do not have this combination.
- `ball_predict_us` stays 62000: it must not be 0, because 0 switches the predicted start off. `camera_sync` stays `strobe`.
- `radar_post_ms` stays 100: the start of the flashes does not need the radar data of the record. But this data can then end before the impact of a slow swing. Set 200 for the radar plot and the analysis of the radar data.
- The start of the sequence by the microphone or by `trig` does not change.
- The controller does not keep its settings: each restart gives the defaults. The app sends no value by itself for these five settings. A user with a unit profile thus gets the new defaults after a restart, and the app shows the differences from the profile. "Apply the differences..." sends the values of the profile, also old values such as `radar_min_hz` 1500 or `club_flash_count` 0. A profile of firmware 0.11.0 or earlier has no `club_flash_count`: the value of the controller stays. To use the new values, save the present values in the profile.
- The simulated controller has the new defaults with `proto` 11, and the old ones with `proto` 10 and lower.

## 17. Firmware 0.16.0 (protocol version 11)

**Status: implemented. It did not run on hardware, and no full swing was recorded.** Issue #690 is the source. The host tests of the pure functions pass.

The protocol version stays 11. The ranges of the settings come with `get`, and an app ignores a field that it does not know. Thus an app that accepts firmware 0.15.0 also accepts 0.16.0, and the app of 0.16.0 accepts the older firmware. This is also the way back to an older firmware. No default, no strobe rule and no arm rule changes.

### 17.1 A negative `impact_offset_mm`

- The range is -300 to 400 (before: 0 to 400). Negative: the club hits the ball before it passes the radar.
- The predicted impact is `club_pass_us` + `impact_offset_mm` / `club_speed_mps`, rounded to the nearest microsecond.
- Firmware 0.15.1 and older refuse a negative value. The app sends a learned negative value only to firmware 0.16.0 or later. Set a value of 0 or more in the unit profile before you go back to an older firmware.

### 17.2 The numbers of the radar curve

| Item | Firmware 0.15.0 and 0.15.1 | Firmware 0.16.0 |
| --- | --- | --- |
| Reference speeds | 4 to 19 m/s | 4 to 34 m/s, a model above 16 m/s |
| Highest speed of an estimate | 17.48 m/s | 31.28 m/s |
| Earliest pass time after the detection | 25 ms | 9 ms, but 300 mm / reference speed or more |

Section 14.2 has the table of the flash periods.

### 17.3 The microphone edge of a fast swing

Section 15.2 refuses a microphone edge that comes more than `mic_early_us` before the predicted impact. From firmware 0.16.0, the controller does **not** refuse the edge, and the ball flashes start, in these cases:

1. The last estimate came more than 8 ms before the edge. The fit gives an estimate each 5 ms while the curve agrees with the swing. With no new estimate, the prediction is not confirmed.
2. The estimate has the highest speed of the fit. The swing was possibly faster, and the prediction is then late.

In case 1, if the start is before the window of the prediction, the speed for the table of section 14.2 is the larger one of `club_speed_mps` and 1000 mm / (time from the detection to the start). If this is more than the table has (a start less than 25.5 ms after the detection), the last row of the table applies.

These rules do not prevent a start that is too early: the ball flashes start at the predicted time also if the fit does not confirm the prediction any more ([radar test bench](radar-detector-bench.md), section 11.7).

### 17.4 The field `club_fast`

The `shot` record has `"club_fast":true` after `mic_early_ignored` if the swing was possibly faster than `club_speed_mps`: the estimate is at the end of the table, or the ball flashes started before the window of a prediction that was not confirmed. `club_pass_us`, `club_speed_mps` and `impact_pred_us` are then probably not correct: do not calculate an offset distance from them. **A shot without the field is not always correct:** a full swing that the fit takes for a slow one, with an edge in the window of the prediction, has no mark (radar test bench, section 11.7). In all other cases the field is absent, also if `club_pass_us` is absent.
