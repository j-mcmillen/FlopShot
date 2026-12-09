# FlopShot shot record format, version 1

## 1. About this document

This document tells how the capture app stores each shot on the disk.
The data set for the shot calculation and for the training of models uses this format. Thus the format must stay stable.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.

Issue #21 is the record of this specification.

## 2. Status

**Status: draft.** The storage package of the capture app (`flopshot.storage` in `software/host`) writes and reads this format. No data set uses it at this time.
The folder [examples/shot-record/](examples/shot-record/) has one example session with one shot. The images and the radar data of the example are synthetic. They are not from a camera or a radar.

## 3. Rules

- **Keep all records.** The app does not delete a record. A failed shot, a false trigger and a missed shot are data. The labels mark them (section 5.2).
- **The raw data does not change.** The app writes the files of a record one time. Only the labels file (`labels.json`) can change after the record is complete.
- **A record is complete or it is not there.** The app writes a new record into a folder with the extension `.partial`. When all files are complete, the app renames the folder. A program that reads the data ignores the folders with the extension `.partial`.
  - The app writes the main JSON file (`shot.json` or `missed.json`) last, after all the other files are on the disk. Thus a `.partial` folder with a valid main JSON file is complete.
  - Windows can refuse the rename for a short time, for example while an antivirus program examines a new file. The app tries the rename again for approximately 20 s. If the rename is still refused, the app keeps the record in a list and tries again before each new record, and at the end of the session.
  - When the app opens a session again, or at the end of a session, it renames each `.partial` folder that has a valid main JSON file. The `record` event of this rename has the field `"recovered": true` (section 6.2). The app does not change other `.partial` folders.
- **Keep the recorded data.** The app does not discard a shot because of a problem in its data. If an image size, the number of radar rows or the number of detector values is not the value that the app expected, the app writes the data as it is. The JSON fields (`width`, `height`, `n`) then give the size of the data in the file. If the app cannot write an image in the format of section 5.4, it does not write that file. The frame then has `status` `"error"`, `file` `null` and the reason in `error`. The app writes the other files of the record. Each such problem gives an `error` event with the source `"storage"` (section 6.2).
- **Safe change of a file.** To change `labels.json` or `session.json`, the app writes the new content to a temporary file in the same folder, then replaces the old file with it. Thus a stop or a power failure does not leave a damaged file. When the app opens a session again, it removes the temporary files that a stop left.
- **Keep the controller data as received.** Each record contains the controller lines (`link.txt`). The app keeps the text of each line without change. It removes only the line end (CR LF) and the empty lines that the firmware sends between the records. The storage writer of the app removes them when it writes `link.txt`. If a line contains a line end, the storage writer writes the parts as separate lines. If a reader has an error, a new reader can read the lines again.
- **Numbers in JSON.** JSON has no value for a number that is not finite (NaN or infinity). The app writes such a number as `null`.
- **Ignore unknown fields.** A reader ignores the JSON fields that it does not know. A later version can add fields. When the app writes `labels.json` or `session.json` again, it keeps the fields that it does not know, also in the objects in these files.

## 4. Folders

The data root is a folder on the local disk of the capture computer. The default is `%USERPROFILE%\FlopShot\data`. The user can change it in the settings.

    <data root>\
        2026-12-20_143005_driver-tests\       session folder
            session.json                       the session
            session.lock                       the lock of an open session (section 6.1)
            events.jsonl                       events of the session, one JSON object on each line
            link.log                           all lines from the controller, with the computer time
            records\
                0001_shot\                     one record: a shot
                0002_shot\
                0003_missed\                   one record: a missed shot that the user reported
                0004_shot.partial\             a record that is not complete: ignore it
            orphans\                           camera frames that the app could not match to a shot

### 4.1 Names

- **Session folder:** `YYYY-MM-DD_hhmmss_<name>`. The date and the time are the local time of the computer at the start of the session. `<name>` is the session name with lower-case letters, digits and hyphens only. The maximum length of the name is 40 characters.
- **Record folder:** `<number>_<kind>`. `<number>` has 4 digits, starts at 0001 in each session and increases by 1 for each record. `<kind>` is `shot` or `missed`. If a session has more than 9999 records, the number has more digits.
  - The app gives the number when the record starts: at the first line of a shot, or when the user pushes the missed-shot key. At that time, the app makes the empty folder `<number>_<kind>.partial`. Thus the number is on the disk from the start. The app does not use a number again, also if a record stays `.partial`. The app does not use a number that has a folder of the other kind.
- **Files of the app:** lower-case letters, digits, hyphens and underscores. Exception: the names of the orphan files contain the capital letters `T` and `Z` of the time (section 6.4).

### 4.2 Times

- Computer times are UTC, in ISO 8601 format with microseconds, for example `2026-12-20T19:30:05.123456Z`.
- Controller times are microseconds of the controller clock (`esp_timer`), as in [the controller link document](controller-link.md). The record keeps the relation between the two clocks (section 5.3).

## 5. Files of a shot record

| File | Contents | Can change |
| --- | --- | --- |
| `shot.json` | The record: times, settings, the controller record, camera data, checks | No |
| `labels.json` | Club, ball, player, reports, note, and the history of the changes | Yes |
| `cam_a_0.png`, `cam_b_0.png`, ... | The images of camera A and camera B, one file for each frame (section 5.4) | No |
| `radar.npy` | The radar data of the shot (section 5.5) | No |
| `link.txt` | The controller lines of this shot (section 3): the `shot` record, the `radar` records, the `shot_det` records and the `shot_end` record | No |

If a file is missing, `shot.json` tells why. For example, `cameras.b.status` is `"missing"` if camera B gave no frame. If the app could not write an image, the frame has `status` `"error"` and the camera has `status` `"error"` (section 3).

### 5.1 shot.json

| Field | Type | Meaning |
| --- | --- | --- |
| `format` | text | `"flopshot-record"` |
| `format_version` | number | `1` |
| `kind` | text | `"shot"` |
| `record` | number | The record number in the session |
| `session_id` | text | The `session_id` of the session (section 6) |
| `created_utc` | time | When the app completed the record |
| `app` | object | `version` (text), `commit` (text, the git commit, or `null`) |
| `controller` | object | `fw` (firmware version), `proto` (protocol version), `boot` (the number of the controller start-up in this session, from 1; it increases at each restart that the app finds), `boot_id` (the `boot` value of the `hello` record), `shot_id` (the shot number of the firmware; it starts at 1 after each start-up, thus `boot` and `shot_id` together identify the shot) |
| `trigger` | text | `"radar"`, `"mic"` or `"manual"`, from the controller record |
| `clock` | object | The relation of the clocks (section 5.3) |
| `pc_times` | object | `record_received_utc`: when the app received the `shot_end` record. `camera_trigger_utc`: the first camera trigger of the shot, changed to computer time. |
| `controller_record` | object | The `shot` record of the controller, without change. It contains all the times, the settings and the flags. `null` if the `shot` line was lost (the design document, section 7.2). |
| `settings` | object | `controller`: all controller settings for this shot, from the `settings` field of the `shot` record. `cameras`: the settings of the two cameras (section 5.4). |
| `cameras` | object | `a` and `b` (section 5.4) |
| `radar` | object | Section 5.5 |
| `checks` | object | Section 5.6 |

### 5.2 labels.json

This file is the same for all kinds of records.

| Field | Type | Meaning |
| --- | --- | --- |
| `format` | text | `"flopshot-labels"` |
| `format_version` | number | `1` |
| `club` | text | Club name, for example `"7i"`. `null` if not known. Section 7 gives the names. |
| `ball` | text | `"normal"` or `"radar"`. `"radar"` is a ball with a metal dot for the radar. `null` if not known. |
| `player` | text | Player name, from the list of the session. `null` if not known. |
| `reports` | object | `false_trigger` (`true` if the user reported a trigger without a ball hit), `bad_capture` (`true` if the user reported that the record is not usable) |
| `note` | text | A note from the user. Empty if none. |
| `history` | list | Each change: `utc` (time), `field` (name), `old` (value), `new` (value), `source` (`"capture"`, `"key"` or `"browser"`) |

At the start of a record, the app copies the current club, ball and player of the session into `labels.json`. The first entries of `history` have the source `"capture"`. A value that is not known (`null`) gets no entry.

One command of the user can change more than one field. For example, key L applies the current club, ball and player to the record. The app then writes one entry for each field that changes. These entries have the same `utc` and the same `source`. They are one change.

The command "undo the last label" uses `history`:

- It finds the last change: the last entry with the source `"key"` or `"browser"`, and the entries directly before it with the same `utc` and the same `source`. It ignores the entries with the source `"capture"`. Thus undo does not clear the values that the record got at the start.
- For each entry of that change, from the last entry to the first, it sets the field to the `old` value of the entry. It adds one entry for each field, with the source `"key"` and one `utc`. It does not remove entries.
- A second undo applies to the entries that the first undo added. Thus it sets all the values back ("redo").
- The reports are fields too: `reports.false_trigger` and `reports.bad_capture`.

### 5.3 Relation of the clocks

| Field | Type | Meaning |
| --- | --- | --- |
| `offset_us` | number | Computer time minus controller time, in microseconds. The computer time is the UTC time in microseconds since 1970-01-01. |
| `rtt_us` | number | The shortest round-trip time of the measurement (controller link, section 7.2) |
| `measured_utc` | time | When the app made the measurement |

To change a controller time `c` to computer time: `c + offset_us`.
The error is approximately `rtt_us / 2`.

### 5.4 Images

A shot can have more than one frame from each camera. Each camera trigger of the shot gives one frame from each camera. The default is one camera trigger for each shot. Thus most records have one frame from each camera. Section 5.7 tells why a shot can have more frames.

Each frame contains the images of the ball and the club at each flash in its exposure. One frame with 3 flashes shows the ball 3 times.

The camera layer stores the image as the camera sends it, without a change of the pixels:

- If the camera sends an uncompressed image, the app writes a PNG file: 8 bits, one channel (grey), no change of the size.
- If the camera sends only a JPEG image, the app writes the JPEG data without change. It does not compress the image again.

The file name is `cam_<camera>_<frame>.<extension>`, for example `cam_a_0.png` or `cam_b_1.jpg`. `<frame>` is the number of the camera trigger in the shot, from 0.

Issue #26 (camera probe) finds which format the cameras can send in the trigger mode.

Fields of `cameras.a` and `cameras.b`:

| Field | Type | Meaning |
| --- | --- | --- |
| `status` | text | `"ok"` (all frames are there), `"partial"` (some frames are missing), `"missing"` (no frame) or `"error"` |
| `device` | object | The identification of the camera: `name`, `path` (USB path), `serial` (or `null`) |
| `frames` | list | One object for each camera trigger of the shot, in the sequence of the triggers. The fields are in the next table. |
| `error` | text | The reason, if `status` is not `"ok"` |

Fields of each object in `frames`:

| Field | Type | Meaning |
| --- | --- | --- |
| `frame` | number | The number of the camera trigger in the shot, from 0 |
| `status` | text | `"ok"`, `"missing"` (no frame in the time limit) or `"error"` |
| `file` | text | The name of the image file, or `null` |
| `width`, `height` | number | Pixels |
| `encoding` | text | `"png-gray8"` or `"jpeg"` |
| `trigger_us` | number | The camera trigger of this frame, in controller time |
| `trigger_utc` | time | The same time, changed to computer time |
| `flash_us` | list | The flashes that the firmware gave in the exposure of this frame, in controller time |
| `frame_utc` | time | When the app received the frame |
| `frame_delay_ms` | number | `frame_utc` minus `trigger_utc`, in milliseconds |
| `error` | text | The reason, if `status` is not `"ok"` |

The camera settings are in `settings.cameras.a` and `settings.cameras.b`: `mode`, `width`, `height`, `format`, `exposure`, `gain`, and the other controls that the camera layer can read. The units are the units of the camera driver. The camera probe (issue #26) gives them.

### 5.7 More than one frame for each shot

One frame is sufficient for the speed of the ball and the club: the flashes in one exposure show each object at known times. More frames from each camera cannot show the ball again: the minimum time between two frames is approximately 8 ms to 10 ms, and a ball at 70 m/s moves approximately 0.6 m in that time.

A second frame can help for the club. The first frame shows the club before the impact, with a trigger from the radar. The second frame shows the ball after the impact. Thus the images of the club and the ball do not overlap. The controller link, section 7.7, gives the settings `frames` and `frame_period_us` for this test. The firmware does not have them at this time.

The format permits more frames now. Thus a test with more frames does not need a new format version.

### 5.5 Radar data

`radar.npy` is a NumPy array file (format version 1.0, see the NumPy documentation for `.npy`). Other languages can read it: the header is text, the data is a plain array.

- Data type: 32-bit signed integer, little-endian (`<i4`).
- Shape: (`n`, 2). Column 0 is channel Q. Column 1 is channel I.
- The values are the 24-bit values of the converter: -8388608 to 8388607.
- The time of row k is `first_us + k x 1000000 / fs`, in controller time.
- Missing samples are 0, as in the controller record.

Fields of `radar` in `shot.json`:

| Field | Type | Meaning |
| --- | --- | --- |
| `status` | text | `"ok"`, `"incomplete"` (some `radar` records are lost) or `"none"` (the controller sent no radar data) |
| `file` | text | `"radar.npy"`, or `null` |
| `fs` | number | Sample rate (Hz) |
| `first_us` | number | Controller time of the first row |
| `n` | number | Rows |
| `missing` | number | Samples that the controller did not receive |
| `chunks_expected` | number | `chunks` from the `shot_end` record |
| `chunks_received` | number | `radar` records that the app received. If a record is lost, its rows are 0 and `status` is `"incomplete"`. |
| `det_first_us`, `det` | number, list | The detector values of the shot, from the `shot_det` records (controller link, section 7.7). `null` with protocol version 1, or if a `shot_det` record is lost. |

### 5.6 Checks

The app does the checks immediately after the shot. The design document gives the checks.

| Field | Type | Meaning |
| --- | --- | --- |
| `version` | number | The version of the check set. It increases when a check changes. |
| `verdict` | text | `"pass"` or `"fail"`. `"pass"` if all checks with `required` `true` pass. |
| `results` | list | One object for each check: `name` (text), `pass` (`true` or `false`), `required` (`true` or `false`), `value` (number, text or `null`), `text` (the result in words) |

A later program can do the checks again with a newer check set. It writes the result in a new file, for example `checks_v2.json`. It does not change `shot.json`.

## 6. Files of a session

### 6.1 session.json

The app writes this file at the start of the session. It writes it again at the end of the session and when the user changes the session data.

While a session is open, the app keeps a lock on the file `session.lock` in the session folder. A second app cannot open the same session: it tells the user that the session is in use. The system removes the lock when the app stops. The file stays in the folder. A reader ignores it.

The app can open a session again, for example after a restart of the app. It then sets `end_utc` to `null` and adds a `session_start` event with `"resume": true`. The next record number follows the highest number in `records`, `.partial` folders included. At the end, the app writes `end_utc` and `counts` again.

| Field | Type | Meaning |
| --- | --- | --- |
| `format` | text | `"flopshot-session"` |
| `format_version` | number | `1` |
| `session_id` | text | A random UUID |
| `name` | text | The session name |
| `start_utc`, `end_utc` | time | Start and end. `end_utc` is `null` while the session is open. If the app stops without an end, `end_utc` stays `null`. If the app opens the session again, `end_utc` is `null` again. |
| `computer` | text | The computer name |
| `app` | object | `version`, `commit` |
| `controller` | object | The first `hello` record of the session, without change. The `controller` events give the `hello` records after a restart. |
| `cameras` | object | `a` and `b`: the identification (`name`, `path`, `serial`). Optional: `settings`, the camera settings (as `settings.cameras` in `shot.json`). The app writes them at the first connection of the camera, and again after the first frame. When the user changes a camera control in the settings window, the app writes them again with the new values (each change is also a `settings` event). For a camera that is not connected, the app writes the requested values, and the settings of the camera after its next connection. The settings of each shot are in `shot.json`. |
| `players` | list | The player names of the session |
| `notes` | object | `location`, `light`, `setup`, `text`: text from the user. Optional: `ball`, the ball type at the start of the session (`"normal"` or `"radar"`). |
| `counts` | object | `shots`, `missed`, `pass`, `fail`, `false_trigger`, `bad_capture`, `restarts`. The app updates them at the end of the session. They are a copy for a quick view. The records are the correct data: a label change after the session does not change the counts. |
| `settings` | object | Optional. The settings of the app for the session. `arm_time_s`: the arm time of the strobe in seconds, 10 to 600 (capture app design, section 9). The app writes it at the start of the session and when the user changes it. If the app opens the session again, it uses the value in the file and does not write it again. If the field is not there, the arm time was 300 s. |

### 6.2 events.jsonl

One JSON object on each line. The app adds lines. It does not change or remove lines.

Each object has `utc` (time) and `type` (text). The other fields depend on the type.

| `type` | When |
| --- | --- |
| `session_start`, `session_end` | Start and end of the session. When the app opens the session again, it adds a `session_start` event with the field `resume` (`true`). |
| `settings` | The user changed a controller setting or a camera setting. Fields: `target` (`"controller"`, `"camera_a"`, `"camera_b"`), `name`, `old`, `new`. |
| `state` | A `state` record from the controller (armed, not armed). Field `record`: the record. |
| `fault` | A `fault` record from the controller. Field `record`: the record. |
| `record` | The app completed a record. Fields: `record`, `kind`, `verdict`. `verdict` is `null` for a missed-shot record. The field `recovered` (`true`) tells that the app completed a `.partial` folder when it opened or ended the session (section 3). |
| `report` | The user pushed a report key. Fields: `record`, `report`. |
| `orphan_frame` | A camera frame with no shot. Fields: `camera`, `file`. |
| `controller` | The link connected, disconnected, or found a restart. Fields: `event` (`"connect"`, `"disconnect"`, `"restart"`), `boot` (the restart count), `hello` (the `hello` record, or `null`). |
| `error` | An error. Fields: `source`, `text`. The source `"storage"` is the storage writer: a record or a file that it could not write, a problem in the data of a record (section 3), or a rename that Windows refused. |

### 6.3 link.log

All lines that the app received from the controller and all lines that it sent to the controller in the session, also the console text.

Each line of the file has three parts, separated by a tab character:

1. The computer time (UTC).
2. The direction: `<` for a line that the app received, `>` for a line that the app sent.
3. The line, as in section 3 (without the line end, without the empty lines).

The app writes each line to the disk immediately (flush). Thus the file is complete up to the last line if the app stops.

The simulated controller (issue #25) can send a `link.log` file again. Thus a session can be replayed for tests.

### 6.4 orphans

Camera frames that the app could not match to a shot. The name is `<utc>_<camera>.png` (or `.jpg`), with the characters `:` and `.` of the time changed to `-`. The capital letters `T` and `Z` of the time stay. Example: `2026-12-20T19-30-05-123456Z_a.png`.

If a file with that name exists (two frames of one camera with the same time), the app adds `_2`, `_3` and so on: `2026-12-20T19-30-05-123456Z_a_2.png`. It does not overwrite a file.

The `orphan_frame` event tells about each file.

## 7. Club names

| Name | Club |
| --- | --- |
| `DR` | Driver |
| `3W`, `5W`, `7W` | Fairway woods |
| `2H` to `6H` | Hybrids |
| `2i` to `9i` | Irons |
| `PW`, `GW`, `SW`, `LW` | Wedges |
| `PT` | Putter |

The user can add names in the settings.

## 8. Missed-shot records

The user reports a missed shot when the controller did not see a shot. The app gets the last 10 s of data from the controller (controller link, section 7.6).

| File | Contents | Can change |
| --- | --- | --- |
| `missed.json` | The record (fields below) | No |
| `labels.json` | As in section 5.2 | Yes |
| `radar.npy` | The radar data of the dump. The same format as section 5.5. Approximately 3.8 MB for 10 s. | No |
| `detector.npy` | The detector values: 32-bit floating point (`<f4`), one value for each 5 ms block | No |
| `link.txt` | The controller lines of the dump, without change | No |

A missed-shot record has no images. The cameras did not get a trigger.

Fields of `missed.json`: `format`, `format_version`, `record`, `session_id`, `created_utc`, `app`, `controller` and `clock` as in `shot.json`, and the fields in the table below. A missed-shot record has no shot of the firmware: `controller.shot_id` is `null`. `clock` is `null` if the app had no relation of the clocks.

| Field | Type | Meaning |
| --- | --- | --- |
| `kind` | text | `"missed"` |
| `press_utc` | time | When the user pushed the key |
| `dump_record` | object | The `dump` record of the controller, without change |
| `dump_end` | object | The `dump_end` record of the controller, without change |
| `radar` | object | As in section 5.5, without `det_first_us` and `det` |
| `detector` | object | `file`, `block_us`, `first_us`, `n` |
| `status` | text | `"ok"`, `"incomplete"` (the dump stopped, or records are lost) or `"failed"` (no data) |

## 9. Disk space

Estimates. Nobody measured them.

| Item | Size |
| --- | --- |
| One image (PNG, 1280 x 800, mostly dark) | 0.2 MB to 1 MB |
| Radar data of one shot (150 ms) | 0.06 MB |
| One shot record | 0.5 MB to 2 MB |
| One missed-shot record | Approximately 8 MB (radar data and `link.txt`) |
| 10 000 shots | 5 GB to 20 GB |

The app warns when the free space is less than 10 GB. It does not arm the strobe when the free space is less than 2 GB, and it disarms after the current record if the free space goes below 2 GB while the strobe is armed.

These limits use the unit that Windows Explorer shows as GB: 1 GB = 1024 x 1024 x 1024 bytes (GiB). Thus the limits agree with the free space that the user sees.

## 10. Changes to the format

- A new optional field does not change `format_version`. Readers ignore fields that they do not know.
- A change that an old reader cannot read correctly increases `format_version`. A reader must read all older versions, or tell the user that it cannot read them.
- Each change goes into section 11 of this document.

## 11. Versions

| Version | Date | Change |
| --- | --- | --- |
| 1 | 2026-12 | First version (draft) |
| 1 | 2026-12 | New optional fields: `notes.ball` and `cameras.a.settings`, `cameras.b.settings` in `session.json` (section 6.1). New optional event fields: `resume` of `session_start`, `recovered` of `record` (section 6.2). New file `session.lock` in the session folder (section 6.1). No change of `format_version` (section 10). |
| 1 | 2026-12 | Clarifications, no change of the data: the empty `.partial` folder at the start of a record and the orphan names with `T` and `Z` (section 4.1); the completion of a `.partial` folder, the data that the app keeps as it is, numbers that are not finite (section 3); undo of key L (section 5.2); `controller.shot_id` and `clock` of a missed-shot record (section 8); the orphan name suffix (section 6.4); GiB (section 9). |
| 1 | 2026-12 | New optional field: `settings` (`arm_time_s`) in `session.json` (section 6.1). No change of `format_version` (section 10). |
| 1 | 2026-12 | Clarifications, no change of the data: `cameras.<x>.settings` changes when the user changes a camera control; a session that the app opens again keeps `settings.arm_time_s` (section 6.1). |

## 12. Analysis result (`analysis.json`)

The analysis (package `flopshot.analysis`) calculates the shot data of one shot record. This section gives the files that it adds to the record folder.
Issue #65 is the record of this section.

**Status: draft.** No program writes these files at this time. The example session has one example file (section 12.11). The values of the examples are invented: no analysis program made them.

This section gives the encoding and the file mechanics: the file names, the fields, the names of the methods and of the flags, and who writes the file. [The vision design](vision-design.md) gives the rules: the steps of the analysis, the rule of the value status, the rule of each quality flag and the calculation of the confidence. [The vision frames](vision-frames.md) give the frames, the axes and the signs.

### 12.1 Files

| File | Contents | Who writes it | Can change |
| --- | --- | --- | --- |
| `analysis.json` | The first analysis result of the record | The live analysis in the app, or the replay tool if the record has no result | No |
| `analysis_2.json`, `analysis_3.json`, ... | A newer analysis result of the same record (section 12.2) | The replay tool (`flopshot-analyse`, task V4-T6) | No |

All these files have the same structure (sections 12.3 to 12.8). In this section, "the analysis result" is one of these files.

- The analysis writes a result only for a shot record. A missed-shot record has no images, thus it gets no analysis result.
- The analysis calculates the result. The module `flopshot.analysis.result` makes the JSON object of the result (vision design).
- In the app, the storage writer runs this function as a task in its queue (`StorageWriter.submit_task`). The task comes after the files of the record and after the rename of the record folder.
- No program writes into a `.partial` folder. If the rename of the record folder waits (section 3), the result waits in the queue. If the app stops before the write, the record has no result file. The replay tool can then do the analysis again.
- If the analysis stops with an error (an exception), the caller writes a result with `result` `"failed"` and the reason in `error`.
- If a record has a result file, the analysis examined the record. If a record has no analysis result file, the analysis did not examine the record. For example, the analysis was off, or the app stopped before the write.
- The files are small: approximately 4 KB for each file (estimate).

### 12.2 Rule for a newer analysis

The files of a record do not change after the record is complete (section 3). A newer analysis adds a file. It does not change a file that is there. Section 5.6 gives the same rule for the checks (`checks_v2.json`).

- The first analysis result of a record is `analysis.json`. Its field `run` is `1`.
- A newer analysis writes `analysis_<n>.json`. `<n>` is the next number that has no file in the folder: 2, 3, 4, and so on. The field `run` is `<n>`.
- A newer analysis can have a newer `analysis_version`, a different `calibration_id` or `session_calibration_id`, or the same values. The number tells the sequence. It does not tell the version.
- No program deletes or changes an analysis result file.

How a program writes a file:

1. It writes the full content to a temporary file in the record folder, with `run` = `<n>`. The name of the temporary file is `<final name>.<id>.tmp`, for example `analysis_2.json.3f9a01c2.tmp`.
2. It gives the final name to the content with an operation that fails if a file with the final name exists. Examples: `os.link` from the temporary file to the final name, then the removal of the temporary file; or an open of the final name with the mode `"x"`, then a copy of the content. A rename that can replace a file is not permitted: `os.rename` replaces a file on Linux.
3. If the operation fails because the file exists, the program writes the temporary file again with `run` = `<n>` + 1, and tries the next name.
4. When the app opens a session again, it removes the temporary files of the analysis, as it does for `labels.json` (section 3).

Who can write:

- In a session that an app has open, only the live analysis of that app writes.
- The replay tool takes the session lock (section 6.1) while it writes. It does not write into a session that an app has open.
- The benchmark (task V2-T5) writes only into synthetic sessions or into copies of sessions. It takes the session lock as the replay tool does.
- A program that does an older version of the analysis, for example to compare two versions, writes its results outside the record folder.

Which file to read:

| Purpose | File |
| --- | --- |
| The result that the OpenGolfSim output used | `analysis.json` with `origin` `"live"` (section 12.9) |
| The best shot data of the record | The analysis result with the highest `analysis_version` (compared as version numbers), then the highest `run` |
| A comparison of the runs | All analysis result files, in the sequence of `run` |

A reader that cannot read the `format_version` of a file uses the file with the highest `run` that it can read. It tells the user that a newer result exists.

### 12.3 Fields of the analysis result

| Field | Type | Meaning |
| --- | --- | --- |
| `format` | text | `"flopshot-analysis"` |
| `format_version` | number | `1` |
| `record` | number | The record number in the session |
| `session_id` | text | The `session_id` of the session (section 6.1) |
| `run` | number | `1` for `analysis.json`, `<n>` for `analysis_<n>.json` (section 12.2) |
| `origin` | text | `"live"`: the analysis in the app, for a live shot. `"replay"`: the replay tool, on a recorded session. `"benchmark"`: the benchmark, on a synthetic session (task V2-T5). |
| `created_utc` | time | When the analysis completed the result |
| `app` | object | `version` (text), `commit` (text, the git commit, or `null`), as in `shot.json` |
| `analysis_version` | text | The version of the package `flopshot.analysis`, in the form `MAJOR.MINOR.PATCH`. It increases when a change of a step can change a result. |
| `settings_version` | text | The version of the settings of the analysis: the thresholds and the limits (vision design) |
| `detector` | text | The name of the detector that found the ball images, for example `"classic"` for the first detector (task V4-T1) |
| `detector_version` | text | The version of that detector |
| `calibration_id` | text | The identifier of the camera calibration that the analysis used. `null` if the analysis had no camera calibration. Task V3-T2 (#76) defines the calibration file and the form of the identifier. |
| `session_calibration_id` | text | The identifier of the session calibration that applies to this record. `null` if no session calibration applies. The vision design gives the rule: the last session calibration of the session before the record. A session calibration after the record does not apply. Tasks V3-T5 (#79) and V3-T10 (#133) define the calibration record and the form of the identifier. |
| `level_reference` | text | A copy from the session calibration that applies: `"mat"` (the fixture was on the mat as it is) or `"spirit_level_adjusted"` (the user made the mat level with the spirit level of the fixture). `null` if not known, or if no session calibration applies. |
| `pointing_sigma_deg` | number | A copy from the session calibration that applies: the standard uncertainty of the direction in which the user pointed the fixture, in degrees. `null` if no session calibration applies. It is an offset that is the same for all the shots of the session. The uncertainty of `hla_deg` does not include it. |
| `result` | text | `"ok"`, `"partial"` or `"failed"` (refer to the list below) |
| `error` | text | Why the result is `"failed"`, in words. `null` if the result is not `"failed"`. |
| `cameras_used` | list | The cameras that gave ball positions to the result: `["a", "b"]`, `["a"]`, `["b"]` or `[]` |
| `cameras` | object | `a` and `b`: what the analysis found in each camera (section 12.6) |
| `times` | object | The times that the analysis used and calculated (section 12.6) |
| `ball_at_rest` | object | The ball before the impact (section 12.6) |
| `shot` | object | The shot data: one value object for each shot data key (sections 12.4 and 12.5) |
| `radar` | object | The values from the side radar, apart from the values from the images (section 12.7) |
| `comparison` | object | The differences between the images and the radar (section 12.7) |
| `quality` | object | The quality flags (section 12.6) |

Values of `result`:

- `"ok"`: `shot.ball_speed_mps` and `shot.vla_deg` have the status `"measured"`.
- `"partial"`: the analysis calculated one value or more, but not the two measured values of `"ok"`.
- `"failed"`: the analysis calculated no value. All values of `shot` have the status `"none"`.

The result file does not keep the other outputs of the steps (the observations of the detector, the association, the positions of each flash, the details of the fit). The analysis gives the same result for the same input (vision design). Thus the debug view and the benchmark calculate them again. A detector run that makes image labels writes them to `annotations.json` (section 5.9).

Section 3 applies: a reader ignores the fields that it does not know. A number that is not finite is `null` (section 3), and its status is then `"none"`.

### 12.4 Value object and value status

Each value of `shot` and of `radar` is an object with these fields:

| Field | Type | Meaning |
| --- | --- | --- |
| `value` | number | The value, in the unit of the key (section 12.5). `null` if the status is `"none"`. |
| `uncertainty` | number | The standard uncertainty of the value: one standard deviation, in the unit of the key. `null` if it is not known, or if the status is `"none"`. |
| `status` | text | The value status: `"measured"`, `"estimated"` or `"none"` |
| `confidence` | number | 0 to 1. The vision design gives the calculation. `null` if the status is `"none"`. |
| `method` | text | How the analysis got the value (refer to the table below). `null` if the status is `"none"`. |

The meaning of each value status:

- `"measured"`: the analysis calculated the value from the data of this record, and the value obeys the limits of the vision design for a measured value.
- `"estimated"`: the value is not a measured value. Examples: a spin rate from a model, a horizontal launch angle from one camera, a value with an uncertainty that is more than the limit for a measured value.
- `"none"`: the analysis has no value. `value`, `uncertainty`, `confidence` and `method` are `null`.

The vision design gives the rule of the status. The confidence does not change the status. The analysis gives the status of each value, thus an output can decide what it does with an estimated value.

Only a measured value counts for the accuracy targets of the vision plan. A comparison report can show the estimated values apart. Issue #138 adds the reference data of a second launch monitor to each record. Issue #145 lets the benchmark compare the analysis result with these data.

The names of `method` (one list for the file and for the vision design):

| `method` | Meaning | Keys |
| --- | --- | --- |
| `"stereo"` | From the images of the two cameras | `ball_speed_mps`, `vla_deg`, `hla_deg`, `club_speed_mps`; `ball_at_rest` |
| `"radius"` | From the images of one camera. The radius of the ball image gives the distance to the camera. | `ball_speed_mps`, `vla_deg`, `hla_deg`; `ball_at_rest` |
| `"ball_depth"` | From the images of one camera. The club is at the distance of the ball before the impact. | `club_speed_mps` |
| `"pattern"` | From the pattern of a marked ball (Vision 8) | `spin_rate_rpm`, `spin_axis_deg` |
| `"model"` | From other values and a model, not from a measurement. The spin model of task V4-T8 gives the spin rate from the club of the labels, the ball speed and the vertical launch angle. A value from a model is always `"estimated"`. | `spin_rate_rpm` |
| `"radar"` | From the side radar data, with the correction for the direction of the radar (task V6-T3) | `radar.club_speed_mps`, `radar.ball_speed_mps` |

A reader that does not know a value of `method` uses the status only.

### 12.5 Shot data keys

The keys of `shot` are the shot data keys. Each key has a value object (section 12.4). Each key is always in the file. A key without a value has the status `"none"`.

| Key | Unit | Meaning | Sign |
| --- | --- | --- | --- |
| `ball_speed_mps` | m/s | Speed of the ball immediately after the impact | 0 or more |
| `vla_deg` | degrees | Vertical launch angle, in the target frame | Positive up |
| `hla_deg` | degrees | Horizontal launch angle, in the target frame | Positive when the ball goes to the right of the target line, seen from behind the ball |
| `club_speed_mps` | m/s | Speed of the club head immediately before the impact, from the images | 0 or more |
| `spin_rate_rpm` | RPM (revolutions per minute) | The part of the spin vector that is perpendicular to the direction of the ball: the back spin and the side spin, without the spin about the direction of the ball. This is the spin speed that OpenGolfSim takes. | 0 or more |
| `spin_axis_deg` | degrees | The direction of that part of the spin vector. 0 is pure back spin. | Positive when the ball curves to the left (a hook for a right-handed player), as OpenGolfSim |

The units are SI units, with the unit in the key. RPM is the unit of the spin rate. Only the OpenGolfSim output changes a speed to miles per hour. [The vision frames](vision-frames.md), section 8.2, give the formulas and the signs. The signs in this table are a summary. If the two documents do not agree, the vision frames document applies.

Until Vision 8 measures the spin, `spin_rate_rpm` comes from the spin model (method `"model"`, status `"estimated"`), and `spin_axis_deg` has the status `"none"`.

### 12.6 Cameras, times, ball at rest and quality flags

Fields of `cameras.a` and `cameras.b`:

| Field | Type | Meaning |
| --- | --- | --- |
| `frames` | list | The frames of this camera that the analysis used: the frame numbers, as in `cam_a_0.png` (section 5.4). Empty if the camera gave no frame. |
| `ball_images` | number | The ball images that the detector found in these frames. The ball before the impact counts as one image. |
| `club_images` | number | The images of the club head that the detector found |
| `text` | text | A note about this camera, for example why it gave no ball position. Empty if none. |

Fields of `times`:

| Field | Type | Meaning |
| --- | --- | --- |
| `flash_us` | list | The flash times that the analysis used for the positions, in controller time (from `cameras.<x>.frames[].flash_us` of `shot.json`) |
| `launch_us` | number | The time when the path of the ball passes the centre of the ball at rest, in controller time. `null` without a ball at rest. |
| `impact_us` | number | The time of the impact from the images, in controller time. `null` if not known. |
| `impact_utc` | time | The same time, changed to computer time (section 5.3). `null` if not known. |
| `mic_difference_us` | number | `impact_us` minus the microphone time of the impact (`mic_us` of the controller record minus the sound delay), in microseconds. `null` if one of these times is not known. |
| `duration_ms` | number | The time that the analysis took to calculate the result, in milliseconds. Task V5-T4 uses it for the time target. |

The analysis result has no flash number at this time. A later field with a flash number uses the numbering of the image label file (section 5.9): the index in the list `flash_us` of the frame in `shot.json`, from 0.

Fields of `ball_at_rest` (the ball before the impact):

| Field | Type | Meaning |
| --- | --- | --- |
| `position_unit_m` | list | The centre of the ball in the unit frame: 3 numbers (metres). `null` if not known. |
| `position_fixture_m` | list | The same point in the fixture frame of the session calibration that applies: 3 numbers (metres). `null` if not known, or if no session calibration applies. |
| `uncertainty_m` | number | The standard uncertainty of the position, in metres: the square root of the largest eigenvalue of the covariance of the position (vision design, `BallAtRest`, section 8.3). `null` if the position is not known. |
| `status` | text | `"measured"`, `"estimated"` or `"none"`, as in section 12.4 |
| `method` | text | `"stereo"` or `"radius"`. `null` if the status is `"none"`. |
| `cameras` | object | `a` and `b`: the circle of the ball image in image coordinates, `{"x": ..., "y": ..., "r": ...}` (pixels), or `null` if the camera does not show the ball at rest |

The comparison with the tee watcher, the reference data of issue #138 and the benchmark use `ball_at_rest`.

Fields of `quality`:

| Field | Type | Meaning |
| --- | --- | --- |
| `examined` | list | The names of the quality flags that this version of the analysis examined |
| `flags` | list | One object for each quality flag that applies to this result (refer to the table below) |

A quality flag applies to the full result. Fields of each object in `flags`:

| Field | Type | Meaning |
| --- | --- | --- |
| `name` | text | The name of the quality flag |
| `keys` | list | The shot data keys that the flag affects |
| `value` | number, text or `null` | A value that tells more, for example the number of positions of the fit. The vision design gives the `value` of each flag. |
| `text` | text | The flag in words, for the user |

How to read the flags:

- A flag in `flags` applies to the result.
- A flag in `examined` that is not in `flags` does not apply.
- A flag that is not in `examined` was not examined. Its condition is not known.
- A reader that does not know a name shows its `text`.

The names of the quality flags are in the table below. The vision design gives the rule of each flag, its limit of the status and its factor of the confidence. The column `keys` gives the encoding of these keys in the file. If the two documents do not agree, the vision design applies.

| Name | `keys` |
| --- | --- |
| `ball_not_found` | `ball_speed_mps`, `vla_deg`, `hla_deg`, `club_speed_mps`, `spin_rate_rpm`, `spin_axis_deg` |
| `one_camera` | `ball_speed_mps`, `vla_deg`, `hla_deg`, `club_speed_mps` |
| `no_camera_calibration` | `ball_speed_mps`, `vla_deg`, `hla_deg`, `club_speed_mps` |
| `few_ball_images` | `ball_speed_mps`, `vla_deg`, `hla_deg`, `spin_rate_rpm`, `spin_axis_deg` |
| `club_overlap` | All six keys |
| `saturated` | `ball_speed_mps`, `vla_deg`, `hla_deg`, `spin_rate_rpm`, `spin_axis_deg` |
| `fit_rejected` | `ball_speed_mps`, `vla_deg`, `hla_deg`, `spin_rate_rpm`, `spin_axis_deg` |
| `no_session_calibration` | `vla_deg`, `hla_deg`, `spin_axis_deg` |
| `unit_moved` | `vla_deg`, `hla_deg`, `spin_axis_deg` |
| `movement_not_known` | `vla_deg`, `hla_deg`, `spin_axis_deg` |
| `level_not_confirmed` | `vla_deg`, `hla_deg`, `spin_axis_deg` |
| `calibration_scale_warning` | `ball_speed_mps`, `club_speed_mps` |
| `radar_disagrees` | The key that disagrees: `ball_speed_mps` or `club_speed_mps` |

An author that needs a new flag adds its rule to the vision design and its name and keys to this table.

### 12.7 Radar values and comparison

The object `radar` contains the values that the analysis calculated from the side radar data of the record (`radar.npy`). The comparison of the images with the radar (task V6-T4) uses them. They are apart from the values of `shot`: a radar value never replaces an image value in `shot`.

| Key | Unit | Meaning |
| --- | --- | --- |
| `club_speed_mps` | m/s | Speed of the club head immediately before the impact, from the radar |
| `ball_speed_mps` | m/s | Speed of the ball after the impact, from the radar |

Each key has a value object (section 12.4), with the method `"radar"`. The radar looks across the ball. Thus a radar value needs a correction for the direction of the radar. Task V6-T3 gives the method. Until that method exists, the two values have the status `"none"`. A radar value has the status `"measured"` or `"none"`, and its confidence is `null`. Task V6-T3 can change this rule.

Fields of `comparison`:

| Field | Type | Meaning |
| --- | --- | --- |
| `radar_ball_difference` | number | (`shot.ball_speed_mps` minus `radar.ball_speed_mps`) divided by `radar.ball_speed_mps`. `null` if one of the two values has the status `"none"`. |
| `radar_club_difference` | number | The same calculation for the club speed |

The values are ratios: 0.02 is 2 percent. The flag `radar_disagrees` uses them (vision design).

### 12.8 Result from one camera only

If fewer than 2 flashes give a ball position in the two cameras, the analysis uses the method with one camera (`"radius"`). The radius of the ball image gives the distance to the camera. This distance is less accurate than a distance from two cameras.

- `cameras_used` contains one camera.
- The flag `one_camera` applies.
- The horizontal launch angle has no measured value: most of the movement for this angle is along the optical axis of the camera, thus the radius gives it with a large error. `shot.hla_deg` has the status `"estimated"` or `"none"`. The club speed is `"estimated"` at best (method `"ball_depth"`).
- The ball speed and the vertical launch angle can be measured, with the method `"radius"`.
- The flag `ball_not_found` does not apply when one camera has 2 or more moving ball images. A note in `cameras.<x>.text` tells why the other camera gave no position.
- The benchmark of Vision 4 does not count a result from one camera.

Section 12.11 gives an example.

### 12.9 OpenGolfSim output

The OpenGolfSim output (issue #59) sends the shot data of an analysis result to OpenGolfSim. The analysis side gives these guarantees:

- The output sends only the shot data of `analysis.json` with `origin` `"live"`. A result of the replay tool or of the benchmark does not go to OpenGolfSim.
- In the app, the output gets a result only after its `analysis.json` is on the disk (section 12.1). Thus each result that the output can send is in the record folder.
- No program changes or deletes that file (section 12.2). Thus the result that went to OpenGolfSim stays.
- The file gives the value status of each value. The output decides what it sends for each status.

The record of a send (which file, the values that the output sent, the answer of OpenGolfSim) is the work of issue #59. [The vision frames](vision-frames.md), section 10.1, give the relation of each shot data key to its OpenGolfSim field: the unit conversion (a speed in m/s divided by 0.44704 gives mph) and the signs.

### 12.10 Data set index

Decision: the index of the data set tools (`flopshot.dataset.index`, capture app design, section 16) does not read the analysis result files in this version. From task V5-T3 (shot data in the shot browser, the statistics and the export), it reads one file for each shot record: the best result of section 12.2.

Reasons:

- The index reads only the small files that it needs, so that it stays fast for many records (capture app design, section 16). The shot browser has no column for shot data at this time.
- One file for each record is sufficient: section 12.2 gives the best result.
- No change of the data set export is necessary now. The mode "Manifest and copy" copies all files of a record folder without change ([data set export](dataset-export.md), section 3). Thus the analysis result files are in the copy.
- Task V5-T3 adds the fields of the shot data to the index and to the manifest. It uses the value and the status of each key, `result`, `run`, `analysis_version` and the names of the flags.

### 12.11 Examples

The values of these examples are invented. No analysis program made them. They do not come from the images or the radar data of the example session. The unit is 0.6 m from the ball, in the range of 0.5 m to 0.7 m. The confidences obey the vision design (the limits of the uncertainty and the factors of the flags). The identifiers `cam-2026-12-14-1` and `sess-2026-12-20-1` are invented: tasks V3-T2 and V3-T5 give the real form. The example session has no session calibration record at this time.

#### Result from two cameras

The example session has this file: [records/0001_shot/analysis.json](examples/shot-record/2026-12-20_143005_example/records/0001_shot/analysis.json). The script `make_example.py` writes it. This text shows the same data with fewer lines.

```json
{
  "format": "flopshot-analysis",
  "format_version": 1,
  "record": 1,
  "session_id": "05eb487d-beff-4607-a4be-a47777c7da46",
  "run": 1,
  "origin": "live",
  "created_utc": "2026-12-20T19:30:36.238767Z",
  "app": {"version": "0.1.0", "commit": null},
  "analysis_version": "0.1.0",
  "settings_version": "0.1.0",
  "detector": "classic",
  "detector_version": "0.1.0",
  "calibration_id": "cam-2026-12-14-1",
  "session_calibration_id": "sess-2026-12-20-1",
  "level_reference": "mat",
  "pointing_sigma_deg": 0.4,
  "result": "ok",
  "error": null,
  "cameras_used": ["a", "b"],
  "cameras": {
    "a": {"frames": [0], "ball_images": 3, "club_images": 1, "text": ""},
    "b": {"frames": [0], "ball_images": 3, "club_images": 1, "text": ""}
  },
  "times": {
    "flash_us": [41205431, 41206931, 41208431],
    "launch_us": 41206186,
    "impact_us": 41205961,
    "impact_utc": "2026-12-20T19:30:35.179417Z",
    "mic_difference_us": null,
    "duration_ms": 412
  },
  "ball_at_rest": {
    "position_unit_m": [-0.0177, 0.0137, 0.598],
    "position_fixture_m": [0.004, -0.003, 0.0215],
    "uncertainty_m": 0.0008,
    "status": "measured",
    "method": "stereo",
    "cameras": {"a": {"x": 600.0, "y": 430.0, "r": 47.6}, "b": {"x": 640.0, "y": 410.0, "r": 46.9}}
  },
  "shot": {
    "ball_speed_mps": {"value": 52.3, "uncertainty": 0.2, "status": "measured", "confidence": 1.0, "method": "stereo"},
    "vla_deg": {"value": 17.8, "uncertainty": 0.2, "status": "measured", "confidence": 0.9, "method": "stereo"},
    "hla_deg": {"value": -1.6, "uncertainty": 0.62, "status": "estimated", "confidence": 0.87, "method": "stereo"},
    "club_speed_mps": {"value": 38.1, "uncertainty": 0.5, "status": "measured", "confidence": 1.0, "method": "stereo"},
    "spin_rate_rpm": {"value": 7100, "uncertainty": 1500, "status": "estimated", "confidence": 0.82, "method": "model"},
    "spin_axis_deg": {"value": null, "uncertainty": null, "status": "none", "confidence": null, "method": null}
  },
  "radar": {
    "club_speed_mps": {"value": 37.5, "uncertainty": 0.8, "status": "measured", "confidence": null, "method": "radar"},
    "ball_speed_mps": {"value": 51.6, "uncertainty": 0.9, "status": "measured", "confidence": null, "method": "radar"}
  },
  "comparison": {
    "radar_ball_difference": 0.0136,
    "radar_club_difference": 0.016
  },
  "quality": {
    "examined": ["ball_not_found", "one_camera", "no_camera_calibration", "few_ball_images", "club_overlap", "saturated", "fit_rejected", "no_session_calibration", "unit_moved", "movement_not_known", "level_not_confirmed", "calibration_scale_warning", "radar_disagrees"],
    "flags": [
      {"name": "movement_not_known", "keys": ["vla_deg", "hla_deg", "spin_axis_deg"], "value": "not_known", "text": "The frames show no background. The movement check cannot tell if the unit moved."},
      {"name": "level_not_confirmed", "keys": ["vla_deg", "hla_deg", "spin_axis_deg"], "value": "mat", "text": "The fixture was on the mat. Nobody confirmed that the mat is level."}
    ]
  },
  "_example": "INVENTED VALUES. No analysis program made this file."
}
```

The field `_example` is only in the example. Notes on the values:

- `hla_deg` has an uncertainty of 0.62 degrees. This is more than the limit for a measured value (0.25 degrees), thus the status is `"estimated"`.
- The fixture was on the mat as it is (`level_reference` `"mat"`), thus the flag `level_not_confirmed` applies. The frames show no background, thus the flag `movement_not_known` applies. Each flag multiplies the confidence of `vla_deg`, `hla_deg` and `spin_axis_deg` by 0.95 (first value). They do not change the status.
- The spin rate is from the spin model. The spin axis has no value.
- `times.mic_difference_us` is `null`: the sound delay from the ball to the microphone is not known at this time (capture app design, section 17).
- The radar values show the fields after task V6-T3.

#### Result from one camera only

Camera B shows no moving ball image: the club head covers the ball images. Camera A gives the result. This example is only in this document.

```json
{
  "format": "flopshot-analysis",
  "format_version": 1,
  "record": 7,
  "session_id": "05eb487d-beff-4607-a4be-a47777c7da46",
  "run": 1,
  "origin": "live",
  "created_utc": "2026-12-20T19:40:47.178187Z",
  "app": {"version": "0.1.0", "commit": null},
  "analysis_version": "0.1.0",
  "settings_version": "0.1.0",
  "detector": "classic",
  "detector_version": "0.1.0",
  "calibration_id": "cam-2026-12-14-1",
  "session_calibration_id": "sess-2026-12-20-1",
  "level_reference": "mat",
  "pointing_sigma_deg": 0.4,
  "result": "ok",
  "error": null,
  "cameras_used": ["a"],
  "cameras": {
    "a": {"frames": [0], "ball_images": 3, "club_images": 2, "text": ""},
    "b": {"frames": [0], "ball_images": 1, "club_images": 2, "text": "No moving ball image: the club head covers the ball images."}
  },
  "times": {
    "flash_us": [652118204, 652119704, 652121204],
    "launch_us": 652118956,
    "impact_us": 652118731,
    "impact_utc": "2026-12-20T19:40:46.092187Z",
    "mic_difference_us": null,
    "duration_ms": 436
  },
  "ball_at_rest": {
    "position_unit_m": [-0.0223, 0.0165, 0.601],
    "position_fixture_m": [-0.006, 0.002, 0.0214],
    "uncertainty_m": 0.0009,
    "status": "measured",
    "method": "stereo",
    "cameras": {"a": {"x": 590.0, "y": 436.0, "r": 47.3}, "b": {"x": 631.0, "y": 415.0, "r": 46.7}}
  },
  "shot": {
    "ball_speed_mps": {"value": 51.7, "uncertainty": 0.25, "status": "measured", "confidence": 0.72, "method": "radius"},
    "vla_deg": {"value": 18.4, "uncertainty": 0.22, "status": "measured", "confidence": 0.65, "method": "radius"},
    "hla_deg": {"value": 2.9, "uncertainty": 4.0, "status": "estimated", "confidence": 0.49, "method": "radius"},
    "club_speed_mps": {"value": 37.6, "uncertainty": 1.4, "status": "estimated", "confidence": 0.68, "method": "ball_depth"},
    "spin_rate_rpm": {"value": 7300, "uncertainty": 1500, "status": "estimated", "confidence": 0.74, "method": "model"},
    "spin_axis_deg": {"value": null, "uncertainty": null, "status": "none", "confidence": null, "method": null}
  },
  "radar": {
    "club_speed_mps": {"value": null, "uncertainty": null, "status": "none", "confidence": null, "method": null},
    "ball_speed_mps": {"value": null, "uncertainty": null, "status": "none", "confidence": null, "method": null}
  },
  "comparison": {
    "radar_ball_difference": null,
    "radar_club_difference": null
  },
  "quality": {
    "examined": ["ball_not_found", "one_camera", "no_camera_calibration", "few_ball_images", "club_overlap", "saturated", "fit_rejected", "no_session_calibration", "unit_moved", "movement_not_known", "level_not_confirmed", "calibration_scale_warning", "radar_disagrees"],
    "flags": [
      {"name": "one_camera", "keys": ["ball_speed_mps", "vla_deg", "hla_deg", "club_speed_mps"], "value": "a", "text": "Only camera A gave the ball positions. The horizontal launch angle is not measured."},
      {"name": "club_overlap", "keys": ["ball_speed_mps", "vla_deg", "hla_deg", "club_speed_mps", "spin_rate_rpm", "spin_axis_deg"], "value": 2, "text": "The club head covers the ball in camera B."},
      {"name": "movement_not_known", "keys": ["vla_deg", "hla_deg", "spin_axis_deg"], "value": "not_known", "text": "The frames show no background. The movement check cannot tell if the unit moved."},
      {"name": "level_not_confirmed", "keys": ["vla_deg", "hla_deg", "spin_axis_deg"], "value": "mat", "text": "The fixture was on the mat. Nobody confirmed that the mat is level."}
    ]
  }
}
```

The result is `"ok"`: the ball speed (uncertainty 0.48 percent) and the vertical launch angle (0.22 degrees) are measured. The horizontal launch angle and the club speed are estimated. The flag `ball_not_found` does not apply, because camera A has 2 or more moving ball images.
