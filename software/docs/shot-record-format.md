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
| `tee` | object | Optional. The tee watcher for this shot (section 5.8). Only in a session with the tee watcher on and controller protocol version 3, and only when the ball gate opened for the shot. The app writes it as it knows it when it writes the record: `gone` is `null` here. Section 5.8 tells where the result of the check goes. |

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
| `history` | list | Each change: `utc` (time), `field` (name), `old` (value), `new` (value), `source` (`"capture"`, `"key"`, `"browser"` or `"auto"`) |
| `tee` | object | Optional. The tee watcher for this shot with the result of the check after the shot (section 5.8). The app writes it, not the user. |

The source `"auto"` is a change that the app made. At this time, only the tee watcher makes such a change: the automatic false-trigger report (`reports.false_trigger` = `true`) when the ball is still on the tee after the shot (section 5.8). The user can remove it with the false-trigger key (a `"key"` entry) or with undo.

At the start of a record, the app copies the current club, ball and player of the session into `labels.json`. The first entries of `history` have the source `"capture"`. A value that is not known (`null`) gets no entry.

One command of the user can change more than one field. For example, key L applies the current club, ball and player to the record. The app then writes one entry for each field that changes. These entries have the same `utc` and the same `source`. They are one change.

The command "undo the last label" uses `history`:

- It finds the last change: the last entry with the source `"key"`, `"browser"` or `"auto"`, and the entries directly before it with the same `utc` and the same `source`. It ignores the entries with the source `"capture"`. Thus undo does not clear the values that the record got at the start. Undo also removes an automatic report (source `"auto"`) when it is the last change.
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

### 5.7 More than one frame for each shot

One frame is sufficient for the speed of the ball and the club: the flashes in one exposure show each object at known times. More frames from each camera cannot show the ball again: the minimum time between two frames is approximately 8 ms to 10 ms, and a ball at 70 m/s moves approximately 0.6 m in that time.

A second frame can help for the club. The first frame shows the club before the impact, with a trigger from the radar. The second frame shows the ball after the impact. Thus the images of the club and the ball do not overlap. The controller link, section 7.7, gives the settings `frames` and `frame_period_us` for this test. The firmware does not have them at this time.

The format permits more frames now. Thus a test with more frames does not need a new format version.

### 5.8 Tee watcher

The tee watcher (issues #53 and #54, capture app design section 7.3) finds the ball on the tee before the shot and checks after the shot that the ball has gone. A shot record gets the object `tee` only when the ball gate opened for the shot.

    "tee": {"gate": "open", "lit": true, "ready_dx_mm": -3.2, "ready_dy_mm": 1.0, "still_s": 1.4,
            "gone": "gone", "gone_reason": "No ball in the zone in 10 frames", "gone_frames": 10}

| Field | Type | Meaning |
| --- | --- | --- |
| `gate` | text | `"open"`: the ball gate opened for this shot |
| `lit` | true or false | `true`: the watch frames had watch flashes (trigger mode). `false`: no watch flashes (stream mode, or the setting is off). |
| `ready_dx_mm`, `ready_dy_mm` | number | The offset of the ball from the centre of the tee zone when the gate opened, in millimetres. +x is right in the image, +y is down in the image. The mean of the cameras that saw the ball. `null` if not known. |
| `still_s` | number | The time in seconds that the ball was still when the gate opened. `null` if not known. |
| `gone` | text | The check after the shot: `"gone"` (the ball left the tee), `"still_there"` (the ball is still on the tee: a false trigger), `"unknown"` (the frames could not tell). `null`: the check did not run (yet). |
| `gone_reason` | text | The reason of the result, in words. `null` if the check did not run. |
| `gone_frames` | number | The number of frames that the check used. `null` if the check did not run. |

The check runs after the lock-out of the controller, with the first 0.5 s of the watch frames. Thus the app usually writes the record before the result is known. `shot.json` is not written again (section 3). Thus:

- `shot.json` has `tee` as the app knew it when it wrote the record. Usually `gone`, `gone_reason` and `gone_frames` are `null` there. If the check was complete before the app wrote the record (for example a record that waited for a frame until its time limit), `shot.json` has the complete object.
- When the check is complete, the app writes the complete object (all the fields) into `labels.json` (`tee`), through the storage writer in order with the other label changes.
- A reader uses `tee` of `labels.json` if it is there, else `tee` of `shot.json`.
- If the check did not run (for example the session ended, the controller restarted or the arm ended before the watch frames started again), `labels.json` has no `tee`. Then `gone` of `shot.json` stays `null`.

If the result is `"still_there"` and the record has no false-trigger report, the app also sets `reports.false_trigger` to `true` in `labels.json` with the history source `"auto"` (section 5.2), and adds a `report` event with `"source": "auto"` (section 6.2). If the user reported the false trigger first, the app changes only `tee`: no second report and no event. The result `"gone"` or `"unknown"` gives no report.

A record without `tee` (an older record, or a session without the tee watcher) is correct. A reader must accept it.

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
| `settings` | object | Optional. The settings of the app for the session. `arm_time_s`: the arm time of the strobe in seconds, 10 to 600 (capture app design, section 9). The app writes it at the start of the session and when the user changes it. If the app opens the session again, it uses the value in the file and does not write it again. If the field is not there, the arm time was 300 s. `tee_watch`: the settings of the tee watcher (the table below). The app writes it when the user changes these settings. If the field is not there, the tee watcher is off. `tee_watch_camera_delay_ms` and `tee_watch_camera_delay_source`: the camera delay of the watch frames and its source (below). |

The object `settings.tee_watch` (issues #53 and #54):

    "tee_watch": {"enabled": true, "zones": {"a": {"cx": 640.0, "cy": 520.0, "r": 60.0}},
                  "ball_r_min_px": 6.0, "ball_r_max_px": 60.0, "still_s": 1.0, "still_px": 2.0,
                  "stale_s": 0.5, "lit": true, "flash_min_delta": 8.0,
                  "ball_r_ref_px": {"a": 21.5}, "image_sizes": {"a": [1280, 800]}}

| Field | Type | Meaning |
| --- | --- | --- |
| `enabled` | true or false | The tee watcher is on for the session. Default: `false`. |
| `zones` | object | `a` and `b` (optional): the tee zone on the image of the camera, a circle in pixels (`cx`, `cy`: the centre, origin top left; `r`: the radius). A camera without a zone does not take part. |
| `ball_r_min_px`, `ball_r_max_px` | number | The range of the radius of the ball image, in pixels |
| `still_s` | number | The ball must be still for this time (seconds) before the app opens the ball gate. The owner value is 1 s. The range is 0.5 s to 3 s: the app uses the nearest limit for a value outside the range, and tells the user. |
| `still_px` | number | "Still": the ball stays within this distance (pixels) |
| `stale_s` | number | A camera with a zone and no frame for this time makes the status "stale" |
| `lit` | true or false | `true`: the controller gives a watch flash on every second watch frame (trigger mode) |
| `flash_min_delta` | number | The mean difference (8-bit grey levels) in the zone between a lit frame and the unlit frame before it that shows the strobe light |
| `ball_r_ref_px` | object | `a` and `b` (optional): the radius of the ball image (pixels) that the setup preview measured when the user saved the zone. The detector then accepts only a ball of approximately this size. Empty: the range `ball_r_min_px` to `ball_r_max_px` applies. |
| `image_sizes` | object | `a` and `b` (optional): the image size `[width, height]` (pixels) of the camera when the user saved its zone. A frame of another size does not agree with the zone. |

A field that is not there, or that has a value that is not correct, gets its default value. The app tells the user about a value that is not correct when it opens the session. A file of the first version of the tee watcher has no `ball_r_ref_px` and no `image_sizes`: the app reads them as empty.

The object `settings.tee_watch_camera_delay_ms` (optional): the camera delay of each camera (the frame time minus the camera trigger, in milliseconds: the median `frame_delay_ms` of the recent shot records, or the delay that the app found from the watch flashes). The app writes it when the value changes by 0.5 ms or more. The core uses it to find the index of the watch frames (capture app design, section 7.3).

The object `settings.tee_watch_camera_delay_source` (optional): the source of the delay of each camera. `mode`: the camera mode (always `"trigger"`). `camera`: the identity of the camera (its serial number, else its USB path, else its name), or `null` if not known.

    "tee_watch_camera_delay_ms": {"a": 30.2, "b": 34.1},
    "tee_watch_camera_delay_source": {"a": {"mode": "trigger", "camera": "SN0001"},
                                      "b": {"mode": "trigger", "camera": "SN0002"}}

The app writes the delay only in a trigger-mode session with the tee watcher on, and not with the simulated controller. A session uses a delay of the same session or of the newest earlier session in the same data root, but only for the same camera in trigger mode (`mode` and `camera` agree). A delay without a source is not used in another session. When a camera connects again during the session, the app does not use the delay of the file for that camera.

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
| `report` | The user pushed a report key. Fields: `record`, `report`. The field `source` (`"auto"`) tells that the app made the report (the tee watcher, section 5.8). |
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
| `link.txt` | The controller lines of the dump, without change. With controller protocol version 3, this includes the `dump_gated` record: the triggers that the ball gate blocked in the window. | No |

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
| 1 | 2026-12 | Tee watcher (issues #53 and #54). New optional fields: `tee` in `shot.json` (section 5.1) and in `labels.json` (section 5.2), section 5.8; `settings.tee_watch` in `session.json` (section 6.1); `source` of the `report` event (section 6.2). New history source `"auto"` (section 5.2). No change of `format_version` (section 10). |
| 1 | 2026-12 | Tee watcher, after the app review. New optional fields: `ball_r_ref_px` and `image_sizes` in `settings.tee_watch`, and `settings.tee_watch_camera_delay_ms` (section 6.1). Clarifications: `gone` of `shot.json` can have a value (section 5.8); no automatic report if the user reported first (section 5.8); the sections 5.5 to 5.8 are in their order. No change of `format_version` (section 10). |
| 1 | 2026-12 | Tee watcher, second app review. New optional field: `settings.tee_watch_camera_delay_source` (section 6.1). The range of `settings.tee_watch.still_s` (0.5 s to 3 s). No change of `format_version` (section 10). |
