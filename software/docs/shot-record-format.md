# FlopShot shot record format, version 1

## 1. About this document

This document tells how the capture app stores each shot on the disk.
The data set for the shot calculation and for the training of models uses this format. Thus the format must stay stable.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.

Issue #21 is the record of this specification.

## 2. Status

**Status: draft.** The storage package of the capture app (`flopshot.storage` in `software/host`) writes and reads this format. The app recorded real shots in this format (first on 29 December 2026).
The folder [examples/shot-record/](examples/shot-record/) has one example session with one shot. The images and the radar data of the example are synthetic. They are not from a camera or a radar.
The generator of synthetic sessions (package `flopshot.synth`, command `flopshot-synth`, task V2-T2) also writes this format, through the storage package. Its sessions have the synthetic mark (section 6.1), and each record has the file `truth.json` (section 13).
The app writes the calibration records of section 6.5 and the session calibration results (tasks V3-T5 and V3-T10, issues #79 and #133). The calibration frames are stream frames with the light of the command `calframes` (issues #132 and #527).

## 3. Rules

- **Keep all records.** The app does not delete a record. A failed shot, a false trigger and a missed shot are data. The labels mark them (section 5.2).
- **The raw data does not change.** The app writes the raw files of a record one time: the main JSON file, the images, `radar.npy` and `link.txt`. Later, a program can add a file to a complete record. The section of each added file tells if the file can change. At this time, only `labels.json` (section 5.2), `annotations.json` (section 5.9) and `reference.json` (section 5.10) can change. The files of section 12 do not change after the program writes them.
- **A record is complete or it is not there.** The app writes a new record into a folder with the extension `.partial`. When all files are complete, the app renames the folder. A program that reads the data ignores the folders with the extension `.partial`.
  - The app writes the main JSON file (`shot.json` or `missed.json`) last, after all the other files are on the disk. Thus a `.partial` folder with a valid main JSON file is complete.
  - Windows can refuse the rename for a short time, for example while an antivirus program examines a new file. The app tries the rename again for approximately 0.2 s. If the rename is still refused, the app keeps the record in a list and continues with the next record: a refused rename does not delay the next shots (issue #433). It tries the renames of the list again before each next write, and for approximately 20 s at the end of the session. When there is no write, it tries after 0.1 s, then with a wait that becomes two times longer each time, up to 1 s. A warning names the record and the cause, and a message tells when the rename is done.
  - When the app opens a session again, or at the end of a session, it renames each `.partial` folder that has a valid main JSON file. The `record` event of this rename has the field `"recovered": true` (section 6.2). The app does not change other `.partial` folders.
  - When the start-session window looks for the sessions with no end (section 6.1), the app also does this for each session that has no end and that no app has open, also if the user does not continue that session. The command line tool `flopshot-record` does not look for these sessions: it completes only the records of the session of `--continue`.
- **Keep the recorded data.** The app does not discard a shot because of a problem in its data. If an image size, the number of radar rows or the number of detector values is not the value that the app expected, the app writes the data as it is. The JSON fields (`width`, `height`, `n`) then give the size of the data in the file. If the app cannot write an image in the format of section 5.4, it does not write that file. The frame then has `status` `"error"`, `file` `null` and the reason in `error`. The app writes the other files of the record. Each such problem gives an `error` event with the source `"storage"` (section 6.2).
- **Safe change of a file.** To change `labels.json`, `annotations.json`, `reference.json` or `session.json`, the app writes the new content to a temporary file in the same folder, then replaces the old file with it. To add a file to a complete record, a program writes it with a temporary name in the same folder, then renames it. The rename does not replace a file. Thus a stop or a power failure does not leave a damaged file. When the app opens a session again, it removes the temporary files that a stop left of `session.json` and, in the record folders, of `labels.json`, `annotations.json`, `reference.json`, the analysis results and `movement.json`. It keeps the temporary files in `orphans` (section 6.4) and in `calibrations`.
- **Keep the controller data as received.** Each record contains the controller lines (`link.txt`). The app keeps the text of each line without change. It removes only the line end (CR LF) and the empty lines that the firmware sends between the records. The storage writer of the app removes them when it writes `link.txt`. If a line contains a line end, the storage writer writes the parts as separate lines. If a reader has an error, a new reader can read the lines again.
- **Numbers in JSON.** JSON has no value for a number that is not finite (NaN or infinity). The app writes such a number as `null`.
- **Ignore unknown fields.** A reader ignores the JSON fields that it does not know. A later version can add fields. When the app writes `labels.json`, `annotations.json`, `reference.json` or `session.json` again, it keeps the fields that it does not know, also in the objects in these files.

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
            calibrations\                      the calibration records of the session (section 6.5)
                0001_calibration\              one session calibration
                sc-2026-12-20-1.json           the result of the session calibration (section 6.5)
                sc-2026-12-20-1_ref_a.png      its reference images (section 6.5)
        calibrations\                          the calibration store of the app (section 6.6)

### 4.1 Names

- **Session folder:** `YYYY-MM-DD_hhmmss_<name>`. The date and the time are the local time of the computer at the start of the session. `<name>` is the session name with lower-case letters, digits and hyphens only. The maximum length of the name is 40 characters.
  - If the data root has a folder with this name, the app adds `-2` to `<name>`, for example `2026-12-20_143005_driver-tests-2`. If that name is also used, the app adds `-3`, and so on. It uses the first name that is free. The largest number is 999: if that name is also used, the app does not make the session.
  - The maximum length of 40 characters includes the added part. If necessary, the app removes characters from the end of `<name>` before it adds the number, and also the hyphens that are then at the end.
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
| `annotations.json` | The image labels: ball circles, club heads, image tags, the examinations of the images, and the history of the changes (section 5.9). Only in a record where a source labelled or examined an image. | Yes |
| `reference.json` | The reference data: the shot data of a second launch monitor for this shot, and the history of the changes (section 5.10). Only in a record that got reference data. | Yes |
| `cam_a_0.png`, `cam_b_0.png`, ... | The images of camera A and camera B, one file for each frame (section 5.4) | No |
| `radar.npy` | The radar data of the shot (section 5.5) | No |
| `link.txt` | The controller lines of this shot (section 3): the `shot` record, the `radar` records, the `shot_det` records and the `shot_end` record | No |
| `analysis.json`, `analysis_2.json`, ... | The analysis results: the shot data of the record (section 12). The analysis adds these files after the record is complete. | No; the analysis adds files |
| `truth.json` | The known values of a synthetic record (section 13). Only in a record of a synthetic session. | No |
| `movement.json` | The movement check of the unit for this record (section 6.5). Only in a session with a session calibration that did not fail. The app adds it after the record is complete. | No; the app adds it |

If a file is missing, `shot.json` tells why. For example, `cameras.b.status` is `"missing"` if camera B gave no frame. If the app could not write an image, the frame has `status` `"error"` and the camera has `status` `"error"` (section 3).

### 5.1 shot.json

| Field | Type | Meaning |
| --- | --- | --- |
| `format` | text | `"flopshot-record"` |
| `format_version` | number | `3` if a frame has a `file_rotation` that is not 0 (section 5.4), else `2` if a camera has a stream window (section 5.7), else `1` |
| `kind` | text | `"shot"` |
| `record` | number | The record number in the session |
| `session_id` | text | The `session_id` of the session (section 6) |
| `created_utc` | time | When the app completed the record |
| `app` | object | `version` (text), `commit` (text or `null`). `commit` is the full git commit of the app: 40 hexadecimal characters (`0` to `9`, `a` to `f`), with `-dirty` at the end if tracked files had changes that are not in the commit. If git tracks the package of the app (the app runs from a clone), the value comes from git. Else, or if there is no git program, it comes from the file that the build puts in the package (`_build_commit.txt`). The app finds it one time for each start: it is the commit of the start, not of the first session. `null`: the app does not know its commit, and its log gives the reason. The records from before issue #430 have `null`. The files of a synthetic session that `flopshot-synth` writes always have `null`, so that they stay the same bit for bit. |
| `controller` | object | `fw` (firmware version), `proto` (protocol version), `boot` (the number of the controller start-up in this session, from 1; it increases at each restart that the app finds, also a restart before the app continued the session), `boot_id` (the `boot` value of the `hello` record), `shot_id` (the shot number of the firmware; it starts at 1 after each start-up, thus `boot` and `shot_id` together identify the shot) |
| `trigger` | text | `"radar"`, `"mic"` or `"manual"`, from the controller record |
| `clock` | object | The relation of the clocks (section 5.3) |
| `pc_times` | object | `record_received_utc`: when the app received the `shot_end` record. `camera_trigger_utc`: the first camera trigger of the shot, changed to computer time. |
| `controller_record` | object | The `shot` record of the controller, without change. It contains all the times, the settings and the flags. `null` if the `shot` line was lost (the design document, section 7.2). With controller protocol version 4, a value of `mic_blank_us` that is not `null` shows that the flash blanking ignored an earlier edge of the microphone: `mic_us` is then possibly late ([controller link](controller-link.md), section 9.3). |
| `settings` | object | `controller`: all controller settings for this shot, from the `settings` field of the `shot` record. `cameras`: the settings of the two cameras (section 5.4). |
| `cameras` | object | `a` and `b` (section 5.4) |
| `radar` | object | Section 5.5 |
| `checks` | object | Section 5.6 |
| `tee` | object | Optional. The tee watcher for this shot (section 5.8). Only in a session with the tee watcher on and controller protocol version 3 or later, and only when the ball gate opened for the shot. The app writes it as it knows it when it writes the record: `gone` is `null` here. Section 5.8 tells where the result of the check goes. |
| `calibration_id` | text | Optional. The camera calibration that the session was linked to when the app wrote the record (`calibration_id` of `session.json`, section 6.1; issue #76). Only when the session is linked to a camera calibration. Information only: the analysis takes the camera calibration from the session calibration that applies, else from `session.json` (section 6.5). `missed.json` can have the same field (section 8). |

### 5.2 labels.json

This file is the same for all kinds of records.

| Field | Type | Meaning |
| --- | --- | --- |
| `format` | text | `"flopshot-labels"` |
| `format_version` | number | `1` |
| `club` | text | Club name, for example `"7i"`. `null` if not known. Section 7 gives the names. |
| `ball` | text | The ball type: `"normal"`, `"radar"`, `"marked"` or `"radar-marked"`. `"radar"` is a ball with a metal dot for the radar. `"marked"` is a ball with dark marks (for the measured spin, [ball marking pattern](ball-marking-pattern.md)). `"radar-marked"` is a ball with a metal dot for the radar and with dark marks. `null` if not known. A reader keeps a value that it does not know (section 10). |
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

A shot can have more than one frame from each camera. In stream mode, a camera gives all the frames of a time window (section 5.7). In trigger mode, each camera trigger of the shot gives one frame from each camera. The default is one camera trigger for each shot. Thus most records have one frame from each camera. Section 5.7 tells why a shot can have more frames.

Each frame contains the images of the ball and the club at each flash in its exposure. One frame with 3 flashes shows the ball 3 times.

The camera layer stores the image as the camera sends it, without a change of the pixels:

- If the camera sends an uncompressed image, the app writes a PNG file: 8 bits, one channel (grey), no change of the size.
- If the camera sends only a JPEG image, the app writes the JPEG data without change. It does not compress the image again. If the picture needs a turn, the file is not turned: `file_rotation` of the frame tells the turn (below).

The file name is `cam_<camera>_<frame>.<extension>`, for example `cam_a_0.png` or `cam_b_1.jpg`. `<frame>` is the number of the camera trigger in the shot, from 0 (stream mode: the number of the frame in the window).

The app asks for the format `"YUY2"` in trigger mode and `"MJPG"` in stream mode (`requested_format`, below).

What the camera layers give at this time (30 December 2026). A session in stream mode uses the camera reader of the app (issue #603, decision of the owner). Trigger mode uses DirectShow (OpenCV CAP_DSHOW), and the user can select DirectShow for the stream mode too:

- The camera reader (Media Foundation) gives the JPEG data as the camera sent them. `encoding` is `"jpeg"`, `pixels` is `"unchanged"`, and `backend` is `"MF"`.
- DirectShow does not give the data as the camera sends it. It converts each frame (YUY2 or MJPG) to BGR. The camera layer then takes one channel and writes 8-bit grey PNG files. Thus the images of a record made with DirectShow are not the raw data of the camera: for MJPG the JPEG compression is already in the pixels, and the conversion to BGR and back can change a pixel value. `settings.cameras.<x>.pixels` gives the conversion, for example "converted from YUY2 to BGR by DirectShow, green channel". The rule above ("without a change of the pixels") applies only when `pixels` is `"unchanged"`. `requested_format` and `requested_fps` give what the app asked the camera for: `"MJPG"` and 60 in stream mode, `"YUY2"` and 10 in trigger mode (issue #532; an older record does not have these fields).
- **The turn of a JPEG file** (`file_rotation`, issue #603). A JPEG file of the camera reader has the picture as the sensor made it. A reader decodes the file, and then turns the picture by `file_rotation` degrees (a flip of both axes). All positions in the record are on the turned picture. No field, or `0`: nothing to turn. A program that shows the file without this turn shows it upside down. `file_rotation` is not `settings.cameras.<x>.rotation`: that field tells the mounting of the camera, also for a file that is turned already. For example, a PNG file of a camera with `rotation` 180 has no `file_rotation`. The one function of the app is `flopshot.cameras.jpeg.decode_grey`.
- **The grey levels.** The app decodes the JPEG data to the full levels 0 to 255. DirectShow does not do the last step: its levels are lower by approximately 1.
- Rotation: a camera that is mounted upside down has the setting `rotation` 180. The camera layer turns each grey frame by 180 degrees directly after it made the frame (a flip of both axes; each pixel keeps its value). For a grey frame, the files thus contain the turned images, and all positions in the record (tee zones, image labels, analysis) are on the turned image. A JPEG frame cannot be turned without a decode: the file keeps the data of the camera and gets `file_rotation` 180. In a record from before issue #603, `pixels` can say "JPEG decoded to grey by OpenCV for the rotation": its files are PNG files that are turned. A record without the field `rotation` has rotation 0. The rotation can change during a session (issue #556): all the frames of one camera in one record have the same rotation, but two records of one session can have different rotations. A program that uses positions of a session (for example the tee zones) or a calibration compares the rotation of the record, not that of `session.json`.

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
| `file` | text | The name of the image file, or `null`. A plain file name in the record folder: a reader ignores a name with a path separator or a name out of the folder, and tells the problem |
| `width`, `height` | number | Pixels |
| `encoding` | text | `"png-gray8"` or `"jpeg"` |
| `file_rotation` | number | Optional. `0` or `180`: the turn that a reader does after it decoded the file (above). The app writes it only if it is not 0. A different value is an error of the record. |
| `trigger_us` | number | The camera trigger of this frame, in controller time |
| `trigger_utc` | time | The same time, changed to computer time |
| `flash_us` | list | The flashes that the firmware gave in the exposure of this frame, in controller time |
| `frame_utc` | time | When the app received the frame |
| `frame_time_utc` | time | Optional. The time of the frame from the frame clock of the camera reader ([capture app design](capture-app-design.md), section 5.3): approximately 0.2 ms after the end of the exposure. It is 0 ms to 25 ms before `frame_utc`, and more if the computer had other work. No field: the clock was not sure, or the camera has no such clock. |
| `frame_time_source` | text | Optional, together with `frame_time_utc`: `"frame_clock"` |
| `frame_delay_ms` | number | `frame_utc` minus `trigger_utc`, in milliseconds |
| `error` | text | The reason, if `status` is not `"ok"` |

The camera settings are in `settings.cameras.a` and `settings.cameras.b`: `mode`, `width`, `height`, `format`, `exposure`, `gain`, and the other controls that the camera layer can read. The units are the units of the camera driver. The camera probe (issue #26) gives them.

Optional fields of the camera settings of the camera layers (also in `cameras.<x>.settings` of `session.json`, section 6.1). A reader that does not find a field uses the value in brackets:

| Field | Type | Meaning |
| --- | --- | --- |
| `backend` | text | `"DSHOW"` or `"MSMF"` (OpenCV), or `"MF"` (the camera reader of the app, issue #603) |
| `pixels` | text | How the image was changed before the file, or `"unchanged"` |
| `rotation` | number | `0` or `180`: the angle by which the camera layer turned each frame (`0`) |
| `usb_id` | text | The USB VID:PID of the camera, for example `"0C45:636D"`, or `"not known"` (`null`) |
| `stream_focus` | text | `"auto"` or `"manual"`: the flag of the UVC control Focus that gives the stream mode of this camera (`null`) |
| `focus_meaning_source` | text | Where `stream_focus` comes from: `"model"` (the table of the camera models), `"setting"` (the option `--camera-stream-focus`, only for a camera of a model that the app does not know) (`null`) |
| `focus_flag` | text | `"Auto"` or `"Manual"`: the flag of the UVC control Focus that the layer read back (`null`) |
| `focus_stream` | true or false | `true`: `focus_flag` is the stream flag of the camera model (stream mode); `false`: the trigger flag (`null`) |
| `frame_clock` | text | Only the camera reader: the state of its frame clock at that time: `"locked"` (sure), `"search"`, or `"arrival"` (the sample times of Windows were wrong, and the frame times are the times of arrival) (no field) |
| `frames_lost`, `frames_damaged` | number | Only the camera reader: the frames that were lost in the session up to that time, and the frames whose JPEG data were damaged (no field) |

With the camera reader, `fps` is the measured frame rate. `null`: not measured at that time, or `frame_clock` is `"arrival"`.

The ranges of the controls (`ranges`, which the page `Settings` shows) are not stored.

### 5.5 Radar data

`radar.npy` is a NumPy array file (format version 1.0, see the NumPy documentation for `.npy`). Other languages can read it: the header is text, the data is a plain array.

- Data type: 32-bit signed integer, little-endian (`<i4`).
- Shape: (`n`, 2). Column 0 is channel Q. Column 1 is channel I.
- The values are the 24-bit values of the converter: -8388608 to 8388607.
- The time of row k is `first_us + k x 1000000 / fs`, in controller time.
- Missing samples are 0, as in the controller record.
- If `file` has a name and the file is not in the record folder, a reader reads the record without this data and tells the problem. A damaged file is an error of the record.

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
| `version` | number | The version of the check set. It increases when a check changes. `1`: one frame for each camera trigger. `2`: a record with a stream window (issue #512). |
| `verdict` | text | `"pass"` or `"fail"`. `"pass"` if all checks with `required` `true` pass. |
| `results` | list | One object for each check: `name` (text), `pass` (`true` or `false`), `required` (`true` or `false`), `value` (number, text or `null`), `text` (the result in words) |

A later program can do the checks again with a newer check set. It writes the result in a new file, for example `checks_v2.json`. It does not change `shot.json`.

### 5.7 More than one frame for each shot (stream window)

There are two cases for each camera. The two cameras of one record can be different.

- **One frame for each camera trigger** (trigger mode; all records of format version 1). `cameras.<x>` has no field `stream`. Section 5.4 gives the fields. With one camera trigger, there is one frame. One case of stream mode looks like this too: if the app has no relation of the controller clock and the computer clock for the shot (section 5.3), it cannot select the frames of a window. The camera then has no field `stream`, its frames have the status `"missing"`, no image and the error text "no clock relation for this controller start-up", and `clock` is `null`. If this is true for the two cameras, the record has format version 1.
- **A stream window** (stream mode, issue #512; format version 2). `cameras.<x>` has the object `stream`. A camera in stream mode exposes all the time, thus the flashes of one shot are in two or more frames, and a flash can fall between two exposures. `frames` has each frame whose exposure is partly or fully in the window, with a flash or without one.

`format_version` of `shot.json` is 2 if one camera or the two cameras have a stream window (3 if a frame has a `file_rotation` that is not 0, section 5.4), else 1. The other files of the record and `session.json` stay at version 1.

**The window.** From 50 ms before the radar detection (`controller_record.radar_us`) to 220 ms after it (decision of the owner, issue #625; it replaces the 150 ms of issue #512). A record from before this change has the window of 150 ms: read `window.from_us` and `window.to_us`, not a constant. The 8 ball flashes of a slow chip take 59.5 ms. In a calculation with 49 recorded swings, the last flash came up to 199.7 ms after the detection. The latest predicted start with the default settings is 178.6 ms, thus a last flash up to approximately 238 ms is possible: such a flash is not in the window. For a shot that the radar did not start: from the trigger (`controller_record.trigger_us`). The constants are `STREAM_BEFORE_MS` and `STREAM_AFTER_MS` in `flopshot/core/config.py`.

Fields of `cameras.<x>.stream`:

| Field | Type | Meaning |
| --- | --- | --- |
| `window` | object | `reference`: `"radar_us"`, `"trigger_us"`, or `"estimate"` (the `shot` record is lost: the time comes from the radar records). `reference_us`: that time. `from_us`, `to_us`: the start and the end of the window. Controller time; `null` if no time is known. |
| `shutter` | object | The exposures of the camera. `source`: `"edges"` (from the edges of its shutter signal), `"flashes"` (from the flash times and the levels of the frames, issue #533: see "The flash times without shutter edges"), `"frame_clock"` (from the times of the frame clock, issue #603: see "The flash times with the frame clock"), or `"none"` (the exposures are not known: the other numbers are `null`). Exposure `k` opens at `first_open_us` + `k` x `period_us` and is open for `exposure_us` (numbers, microseconds). `open_rule`: how the app selected the edges that open the shutter (see below); `null` if `source` is not `"edges"`. `phase_window_us`: with `"flashes"`, the width of the range in which each border of the exposures with flashes can be, for all the possible periods: the real opening or closing can be half of it earlier or later. With `"frame_clock"`: the same, from the error of the clocks and from the light. For a dark frame before or after them, the error can be larger: up to 2.5 % of the period more for each exposure of distance. Else `null`. `reason`: with `"none"`, why the flash times do not give the exposures (a text of the list below). Else `null`. A record from before issue #533 does not have the last two fields. |
| `frame_delay_us` | number | The time from the opening of the shutter to the arrival of the frame on the computer. If all the frames have `frame_time_utc`: to that time. It is then the exposure plus 200 us. |
| `frame_delay_source` | text | `"light"`: the frames with light are the exposures with flashes. `"session"`: the value of an earlier shot of the session. `"assumed"`: the first value of the app (20 ms), or a pattern of the frame clock that is not certain. `"frame_clock"`: the frame times alone give it, and the light does not confirm it. See "What the light confirms". |
| `frames_missing` | number | The exposures of the window that have no frame. With the frame clock, this comes from the places without a frame in the line of the frame times. Else, with `shutter.source` `"none"` or `"flashes"`, this is an estimate from the arrival times of the frames and the period of the camera (issue #532; before, the value was `null`): see "The number of the missing frames". `null` if the period of the camera is not known. |
| `frames_missing_period_us` | number | The period of the camera that the app used for `frames_missing`, in microseconds. `null` or no field: no period was used, or the record is older than this field. |
| `frames_missing_period_source` | text | Where this period comes from. `"edges"`: the shutter edges of this shot. `"earlier_edges"`: the shutter edges of an earlier shot of the session. `"session"`: the shortest stable period of the arrival times that the app saw in the session before the end of this shot. `"frame_clock"`: the times of the frames of this shot. `null` or no field: as above. |
| `flashes_outside` | object | `ball` and `club`: lists of the flashes that are in no saved frame of this camera. Each entry has `flash` (the flash number), `start_us` and `reason`: `"between_exposures"` (the shutter was closed) or `"no_frame"` (the exposure has no saved frame). |
| `light` | object | The comparison of the light of the saved frames with their flash lists. `frames_lit`: the number of the frames that are lit (`null` if no level is known). `lit_without_flash`: the frames that are lit but have no flash in their lists. `flash_without_light`: the frames that have a flash in their lists but are dark. The last two are `null` if the app did not compare: no frame is lit, no flash is in an exposure, or `shutter.source` is `"none"`. |

Fields of each frame of a stream window, in addition to those of section 5.4:

| Field | Type | Meaning |
| --- | --- | --- |
| `open_us`, `close_us` | number | The shutter of this frame opened and closed (controller time). `null` if the exposures are not known. |
| `ball_flashes` | list | The ball flashes in the exposure of this frame: objects with `flash` (the index in `controller_record.flash_us`, from 0) and `start_us` (the start of the flash, controller time) |
| `club_flashes` | list | The same for the club flashes. `flash` is the index in `controller_record.club_flash_us`. |
| `level` | number | The mean grey level of the image. PNG: each 8th pixel of each 8th row. JPEG: a decode at 1/8 of the size, thus the mean of all the pixels. |
| `light` | `true`, `false` or `null` | `true`: the frame is lit, that is, brighter than the slow baseline of the levels of the window. `false`: it is dark, and other frames are lit. `null`: the level is not known, or no frame is lit. This is a measurement: it does not use the flash times. |

The fields of section 5.4 in a frame of a stream window:

- `frame` is the number of the frame in the window, from 0, in the sequence of the time. The numbers of camera A and camera B do not agree: frame 5 of the two cameras is not the same time.
- `trigger_us`, `trigger_utc` and `frame_delay_ms` are `null`: no camera trigger made this frame.
- `flash_us` has the times of `ball_flashes` only.
- `status` of a frame is always `"ok"`: a frame that did not arrive has no object. `status` of the camera is `"ok"`, `"partial"` (exposures of the window without a frame) or `"missing"` (no frame).

Rules:

- A flash is in an exposure if its middle (`start_us` + half of the flash width) is not before `open_us` and not after `close_us`. With shutter edges, the app permits a difference of 0.001 us, because the calculation of the exposures has a rounding error.
- Each ball flash and each club flash is one time in each camera: in one frame, or in `flashes_outside`. Exception: with `shutter.source` `"none"`, all the lists are empty. The app then does not know the flashes of a frame, and it does not guess. With `"flashes"`, all the flashes are in saved frames and `flashes_outside` is empty.
- The record has the first 16 edges of the shutter signal (approximately 66 ms). The app calculates the later exposures from the period.
- **The flash times without shutter edges** (issue #533, `flopshot.analysis.streamflash`). With `camera_sync` `delay`, the controller does not record the shutter edges. The app then finds the number of flashes in each frame:
    1. The exposures are one grid with the period of the camera, without a closed time between them. The phase of the grid is not known. The app goes through all the phases and through the periods from 0.99 to 1.04 of the period of the session. This gives all the possible patterns: the number of flashes in each exposure.
    2. A pattern agrees if each frame with a flash is brighter than each frame without one, if a frame with more flashes is brighter than a frame with fewer flashes, and if one straight line from the level to the number of flashes gives each number with an error of 0.3 flash or less. The line has a start from 0 to 1 flash, because the camera shows the first flash less bright. There is no fixed limit in grey levels: the levels depend on the flash width and on the scene.
    3. If exactly one pattern agrees (no other pattern has an error of 0.5 flash or less), if its flashes are in 4 frames or more, and if no frame has more than 3 flashes, `source` is `"flashes"`. The frames get `ball_flashes`, `club_flashes`, `flash_us`, `open_us` and `close_us`. `close_us` is the opening of the next exposure, and `exposure_us` is equal to `period_us`: the closed time is not known. `frame_delay_source` is `"light"`, `frame_delay_us` is the median of the frames with flashes, and `light` of a frame tells if it has a flash.
    4. Else `source` stays `"none"`, no frame gets a flash, and `reason` is one of: `"no_flashes"` (the controller record has no flash time), `"no_period"` (the period of the camera or the arrival times are not known), `"no_light"` (no frame is brighter, or a level is not known), `"no_pattern"` (no pattern agrees; also a flash that is divided between two frames), `"more_patterns"` (more than one agrees), `"frame_lost"` (only a pattern with flashes in a lost frame agrees), `"many_gaps"` (more than 6 long times between frames), `"few_frames"` (one pattern agrees, but its flashes are in fewer than 4 frames, or a frame has more than 3 flashes), `"exposure_short"` (the exposure setting of the camera is known and is shorter than the period: a flash can be in the closed time, and the patterns do not have a closed time). A flash time that is too large for the calculation gives `"no_pattern"`.
    - **A long time between two frames.** From 1.4 periods, a frame can be lost between them, or the later frames only arrive one period later. The two occur, and the app examines the two cases. In the records of 29 December 2026 the frames arrived each 8.0 ms, and at 22 of 693 steps after two periods. Four of these steps were between frames with flashes, and no flash was missing. A frame on the other side of a long time has `open_us` and `close_us` `null`, if it has no flash: its exposure can be one period different.
    - **The period.** The flashes of the same records permit only a period from 8.14 ms to 8.39 ms. The period of the session (`frames_missing_period_us`) was 8.03 ms to 8.19 ms there: it is too short in a part of the records.
    - **The measured numbers.** In 30 of 30 camera records exactly one pattern agreed (26 with 4 club flashes and 7 ball flashes, 4 with 8 ball flashes 1750 us apart). The 26 records with club flashes get flash times. The 4 others give `"few_frames"`: their flashes are in 2 or 3 frames with up to 5 flashes each. The largest error was 0.22 flash, the smallest error of a second pattern 0.55 flash. The phase window of the 26 records was 1.5 ms to 4.0 ms wide. The number of ball images in the pictures agreed in the 26 records with a club flash.
    - **Why 4 frames and 3 flashes.** The number of frames with flashes depends on the distance between the flashes. With 8 ball flashes 1750 us apart, the flashes are in 2 or 3 frames, with up to 5 flashes in a frame. A line through 2 or 3 levels then also agrees with wrong patterns. Without this limit, a simulation gave many wrong results when the light fell from the first to the last frame with flashes: 21 % of the accepted results were wrong with a fall to 0.7 of the light, and 70 % with a fall to 0.5 (0.7 % with a fall to 0.8). In the real records the light of frames with 2 flashes fell to 0.8 in one shot. Thus a shot with only 8 ball flashes 1750 us apart gets no flash times. With 7 or 8 ball flashes 4400 us apart, the flashes are in 4 or 5 frames, and the rule can give a result.
    - **The limits.** The simulation is a model of the camera. With 4 club flashes and 7 ball flashes, 0 of 2000 shots for each case had a wrong result when the light of equal frames differed by 5 % to 20 % (1 sigma), when the light fell to 0.5, or when one frame had 0.5 to 1.5 of its light; if the light differs much, the result is more frequently "not certain". With 8 ball flashes 4400 us apart, 0 of 500 were wrong in the same cases. A wrong result stays possible in two cases: a flash that is divided between two frames (up to approximately 3 % of the accepted results of such shots; one of the two frames gets the flash), and one frame with 2 times its light (16 % of the accepted results with club flashes). The app does not have a check that finds such a wrong result.
    - The analysis uses the same rule for a stored record with `source` `"none"` (vision design, section 6.3). It does not change `shot.json`.
- **The flash times with the frame clock** (issue #603, `flopshot.analysis.clockflash`). The camera reader gives each frame the time when the frame ended on the USB line, and the exposure ended 0.2 ms before it. The relation of the clocks (section 5.3) gives this time in controller time. Thus the exposure of each frame is known with an error of approximately 1 ms, also without shutter edges:
    1. The frame times are one grid with the period of the camera. An empty place of the grid is a lost frame. A frame without a sure time gets a place only if the frames around it leave exactly the places for it.
    2. All the exposures together can be earlier or later by the tolerance: `rtt_us` / 2, plus 50 parts of a million of the age of the relation, plus 0.2 ms. If this is more than a quarter of the period, the frame clock gives no result, and the rule without it applies. The tolerance gives the patterns that are possible. Usually this is one. A flash near the start or the end of an exposure gives two or three.
    3. The light selects. If the levels agree with one pattern only, `frame_delay_source` is `"light"`. If only one pattern is possible and the light does not contradict it, it is `"frame_clock"`. If the light agrees with more than one pattern and no flash is nearer than 0.4 ms to a border, the pattern of the frame times is the result, and `frame_delay_source` is `"assumed"`: it is not certain.
       - **The light can fall during a shot.** The levels then also agree with a wrong pattern. Thus the app compares each other possible pattern with a light that changes linearly from the first flash to the last one (to 0.4 to 1.6 times), and with a camera that does not show the first 0 to 0.5 flashes of light of a frame. With fewer than 4 frames with light: if another pattern explains the levels to 0.25 flashes (0.2 with one flash that is divided between two frames), the light does not select. With 4 frames or more, only a pattern that explains the levels better than the selected one counts. Then the result is `"assumed"` (only if the pattern of the frame times is the one that the levels gave) or `"border_flash"`.
    4. Else `shutter.source` stays `"none"`, no frame gets a flash, and `reason` is `"border_flash"` (a flash is too near to the start or the end of an exposure, and the light does not decide it), `"no_pattern"` (the light and the frame times disagree) or `"frame_times"` (a frame that can have a flash has no sure time).
    - A flash that gives light to two frames belongs to the frame with the larger part of its light.
    - The exposure is the smaller one of the exposure setting and the period. If the setting is shorter than the period, a flash can be between two exposures. It is then in `flashes_outside`, with its reason. A flash in a lost frame has the reason `"no_frame"`.
    - The limits "4 frames" and "3 flashes" of the rule without the frame clock do not apply: also a shot with its flashes in 2 or 3 frames can get its lists. The comparison with a light that changes (above) replaces them.
    - If the frames have no sure times, the rule without the frame clock applies. With shutter edges, the edges give the exposures and the frame clock gives the delay, thus only one relation is possible.
    - **The measured numbers.** On the bench (30 December 2026) the frame times alone gave the correct frame of each flash in 76 of 80 camera records. The other 4 had a flash 0.2 ms or less from a border. In a simulation with a clock error of 0.9 ms or less, with and without a closed time, with 0 % or 4 % lost frames and 1 to 13 flashes (24 cases of 300 shots) and a light that does not fall, no result with `"light"` or `"frame_clock"` was wrong, and at most 5 of 300 results with `"assumed"` were wrong. The simulation is a model of the camera.
    - **With light that falls.** The table gives a simulation of 500 shots for each case: a clock error of 0.6 ms or less, 5 % difference between the flashes, and a camera that does not show 0.46 flashes of light of each frame. "Sure" is `"light"` or `"frame_clock"` without a frame whose light disagrees. The last two columns are the sure results, and the wrong ones of them, without the comparison above and with it.

      | Flashes | Exposure setting | Light of the last flash | Without: sure (wrong) | With: sure (wrong) |
      | --- | --- | --- | --- | --- |
      | 8, 1750 us apart | -6 | 1.0 / 0.8 / 0.6 / 0.5 | 490 (0) / 487 (0) / 28 (3) / 182 (120) | 356 (0) / 428 (0) / 11 (0) / 39 (0) |
      | 8, 1750 us apart | -7 | 1.0 / 0.8 / 0.6 / 0.5 | 49 (0) / 74 (0) / 62 (59) / 93 (92) | 9 (0) / 11 (0) / 0 / 0 |
      | 7, 4400 us apart | -6 | 1.0 / 0.8 / 0.6 / 0.5 | 497 (0) / 496 (0) / 282 (0) / 97 (3) | 497 (0) / 496 (0) / 282 (0) / 95 (1) |
      | 7, 4400 us apart | -7 | 1.0 / 0.8 / 0.6 / 0.5 | 488 (1) / 487 (1) / 297 (0) / 70 (5) | 488 (1) / 486 (1) / 296 (0) / 67 (2) |

      From firmware 0.15.1 (issue #643), most shots of `club_auto` have ball flashes 3500 us apart, a very fast club has 2000 us, and only slow shots have 4400 us or 8500 us. The table below gives the same simulation for the new periods (31 December 2026, seeds 0 to 499, the function `make` of `tests/clock_shots.py`). The seeds of the table above are not known. With the new seeds, its numbers change by 23 or less, thus compare the rows inside one table.

      | Flashes | Exposure setting | Light of the last flash | Without: sure (wrong) | With: sure (wrong) |
      | --- | --- | --- | --- | --- |
      | 8, 1750 us apart | -6 | 1.0 / 0.8 / 0.6 / 0.5 | 497 (0) / 487 (0) / 38 (7) / 194 (122) | 340 (0) / 405 (0) / 13 (0) / 38 (0) |
      | 8, 1750 us apart | -7 | 1.0 / 0.8 / 0.6 / 0.5 | 51 (0) / 63 (0) / 73 (71) / 96 (96) | 11 (0) / 4 (0) / 0 / 0 |
      | 8, 2000 us apart | -6 | 1.0 / 0.8 / 0.6 / 0.5 | 497 (0) / 483 (0) / 58 (3) / 150 (104) | 405 (0) / 420 (0) / 52 (0) / 43 (0) |
      | 8, 2000 us apart | -7 | 1.0 / 0.8 / 0.6 / 0.5 | 154 (0) / 111 (0) / 34 (33) / 89 (89) | 83 (0) / 59 (0) / 0 / 0 |
      | 8, 3500 us apart | -6 | 1.0 / 0.8 / 0.6 / 0.5 | 497 (0) / 493 (0) / 79 (0) / 25 (6) | 497 (0) / 493 (0) / 79 (0) / 19 (0) |
      | 8, 3500 us apart | -7 | 1.0 / 0.8 / 0.6 / 0.5 | 139 (0) / 97 (0) / 41 (3) / 35 (27) | 137 (0) / 97 (0) / 34 (0) / 1 (0) |
      | 7, 4400 us apart | -6 | 1.0 / 0.8 / 0.6 / 0.5 | 497 (0) / 499 (0) / 273 (0) / 87 (5) | 497 (0) / 499 (0) / 273 (0) / 82 (0) |
      | 7, 4400 us apart | -7 | 1.0 / 0.8 / 0.6 / 0.5 | 486 (0) / 488 (0) / 281 (1) / 59 (4) | 486 (0) / 488 (0) / 280 (0) / 55 (0) |
      | 4 club and 8 ball, all 3500 us apart | -6 | 1.0 / 0.8 / 0.6 / 0.5 | 495 (0) / 459 (0) / 25 (5) / 9 (5) | 495 (0) / 459 (0) / 20 (0) / 4 (0) |
      | 4 club and 8 ball, all 3500 us apart | -7 | 1.0 / 0.8 / 0.6 / 0.5 | 81 (0) / 80 (1) / 32 (22) / 17 (17) | 81 (0) / 79 (0) / 10 (0) / 0 |
      | 4 club 1750 us apart, 8 ball 2000 us apart | -6 | 1.0 / 0.8 / 0.6 / 0.5 | 495 (0) / 376 (0) / 58 (46) / 80 (55) | 454 (0) / 321 (0) / 13 (1) / 33 (8) |
      | 4 club 1750 us apart, 8 ball 2000 us apart | -7 | 1.0 / 0.8 / 0.6 / 0.5 | 168 (0) / 111 (0) / 67 (64) / 29 (29) | 109 (0) / 64 (0) / 3 (1) / 6 (6) |

      With the exposure -6 and light that falls little (1.0 to 0.8), 3500 us is almost as good as 4400 us. With the exposure -7, or with light that falls to 0.6, fewer shots with 3500 us get sure lists than with 4400 us, but none of the sure lists is wrong. With 4 club flashes and 8 ball flashes 2000 us apart (a very fast club), a sure list can be wrong when the light falls to 0.6 or 0.5. No real record has 3500 us. Without the frame clock, 8 ball flashes 3500 us apart are in 4 frames for 96 % of the phases (else in 3), and 8 ball flashes 2000 us apart are in 2 or 3 frames.

      In the wrong results with 4400 us at 1.0 and 0.8 (the first table), the border of an exposure cut a flash that is alone in its frame. The frame was too dark to see, and the list tells that the flash is in no exposure. With 5 club flashes and 8 ball flashes, all 1750 us apart, 3 of 819 sure results of 3200 shots were wrong (without the comparison: 94 of 928). A wrong result stays possible, more frequently if the light of the club flashes differs much from the light of the ball flashes. In 64 camera records of the bench (30 December 2026) all 20 with 4400 us keep the source `"light"`; of 44 with 1750 us, 30 keep it, 8 are `"assumed"` and 6 have no lists.
    - The analysis uses the same rule for a stored record with `source` `"none"` whose frames have `frame_time_utc`.
- **The number of the missing frames** without shutter edges (`shutter.source` `"none"` or `"flashes"`) is an estimate. A time of two periods between two frames counts as a lost frame, but it is not always one (see above). A frame that is only late is not counted: its delay is not in the frames after it. A lost frame makes all the later frames one period later. The limits:
    - In simulations with the correct period, the number was correct without lost frames, also with frames that were 20 ms late. With lost frames, the error was 1 frame or less in 99 % of the windows or more.
    - With `"session"`, the period is correct only if the app got almost all the frames of the camera for 0.8 s (96 frames) one time or more since the session started or the camera settings changed. If the app was too slow all the time, the period is too long, and `frames_missing` is too small (0 is possible). Compare `frames_missing_period_us` with the known period of the camera (approximately 8.1 ms to 8.3 ms for the U20CAM-9281M in stream mode).
    - An error of 1 % in the period changes the number by approximately 0.3 in a window of 270 ms.
- **Lit frames.** The app calculates a slow baseline from the levels of the dark frames, thus the light of the room can change slowly in the window. A frame is lit if it is above the baseline by more than 0.2 grey levels, more than 4 times the noise of the dark frames, and more than 4 % of the brightest frame.
- **What the light confirms.** `frame_delay_source` tells how the app found which frame belongs to which exposure:
    - `"light"`: the lit frames and the exposures with flashes make the same pattern. This confirms the delay of the window as a whole. It does not confirm each frame: the app accepts frames that disagree, up to half of the number of the lit frames. `light` gives their number. A sum of 0 is not a proof for each frame. If the computer got a frame very late, or if frames are lost, a dark frame can have the times of an adjacent exposure, and the light cannot show it (in a simulation with late and lost frames: 1 % to 5 % of the shots). A lit frame can also have the flashes of an adjacent lit exposure with a sum of 0, but this is rare (the same simulation: 0.3 % of the shots or less).
    - `"session"`: the light did not confirm the relation. The delay is that of an earlier shot of the session with `"light"`. It is probably correct, because the delay of a camera is almost constant.
    - `"assumed"`: the light did not confirm the relation, and no earlier shot did. The delay is a guess. The flash lists can be wrong by one exposure or more.
    - With `"session"` and `"assumed"`, look at `light`. If the sum of the two numbers is not 0, the light disagrees with the flash lists: the check `frame_a` or `frame_b` fails, and the analysis does not use a dark frame as a frame with the ball. If the numbers are `null`, nothing confirms the flash lists and nothing disagrees with them.
- **The direction of an edge** (issue #503). The recorded level of an edge (`edge_level`) is frequently wrong; its time is good. The app does not use the level of one edge. The edges make two groups with a constant distance. `open_rule` tells how the app selected the group of the openings:
    - `"exposure_setting"`: the exposure of the camera settings agrees with one selection (error 100 us or less) and not with the other one. If it agrees with none of them: it is nearer to one by more than 10 % of the period.
    - `"levels"`: all the recorded levels agree with one selection.
    - `"longer_interval"`: the longer interval is the exposure. This is correct for a camera that exposes for more than half of its period. It is an assumption, and nothing in the record confirms it.

Example (a part of `cameras.a`):

    "stream": {
      "window": {"reference": "radar_us", "reference_us": 5000000, "from_us": 4950000, "to_us": 5150000},
      "shutter": {"source": "edges", "first_open_us": 5004210, "period_us": 8290.0, "exposure_us": 7831.0,
                  "open_rule": "exposure_setting"},
      "frame_delay_us": 14000, "frame_delay_source": "light", "frames_missing": 0,
      "frames_missing_period_us": 8290.0, "frames_missing_period_source": "edges",
      "flashes_outside": {"ball": [{"flash": 3, "start_us": 5012250, "reason": "between_exposures"}], "club": []},
      "light": {"frames_lit": 6, "lit_without_flash": 0, "flash_without_light": 0}
    }

The firmware setting `frames` with more than one camera trigger (controller link, section 7.7) does not exist at this time. It would give more frames of the first case.

### 5.8 Tee watcher

The tee watcher (issues #53 and #54, capture app design section 7.3) finds the ball on the tee before the shot and checks after the shot that the ball has gone. A shot record gets the object `tee` only when the ball gate opened for the shot.

    "tee": {"gate": "open", "lit": true, "ready_dx_mm": -3.2, "ready_dy_mm": 1.0, "still_s": 1.4,
            "gone": "gone", "gone_reason": "No ball in the zone in 10 frames", "gone_frames": 10}

| Field | Type | Meaning |
| --- | --- | --- |
| `gate` | text | `"open"`: the ball gate opened for this shot |
| `lit` | true or false | `true`: the watch frames had watch flashes (from issue #527 also in stream mode). `false`: no watch flashes (the setting is off, or stream mode before issue #527). |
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

### 5.9 annotations.json (image labels)

This file contains the image labels of a shot record. An image label is a mark that tells where the ball or the club head is in a frame. The file also contains the image tags and the examinations of the frames. The labelling tool (vision plan, milestone Vision 9), the detectors of the analysis and the VLM labeller write it. A training set for a detector and the benchmark read it.

This file is apart from `labels.json` (section 5.2). `labels.json` contains the labels of the shot: club, ball type, player, reports and note. `annotations.json` contains only the marks in the frames.

#### 5.9.1 Words in this section

| Word | Meaning |
| --- | --- |
| Frame | One frame of one camera: the file `cam_<camera>_<frame>` of section 5.4. The camera (`"a"` or `"b"`) and the frame number identify it. |
| Ball image, club head image | The image of the ball or of the club head at one flash, in a frame. A frame with 3 flashes shows 3 ball images. |
| Item | One object in the list `items`: a ball circle, a club box, an image tag or an examination |
| Ball circle | An image label for one ball image: a circle in image coordinates |
| Club box | An image label for one club head image: a rectangle and a point in image coordinates |
| Image tag | A word that tells a condition of the frame, for example glare |
| Examination | A statement that a source looked for all the objects of one kind in one frame. Thus a frame with an examination of the kind `"ball"` and with no ball circle has no ball. |
| Source | Who made an item: `"finder"`, `"human"` or `"vlm"` (section 5.9.4) |
| Same source | For `"human"`: the source. For `"finder"` and `"vlm"`: the same `source` and the same `source_version`. |
| Current item | An item with the state `"active"` (section 5.9.6) |
| Complete a frame | A person tells the labelling tool that the image labels of a kind in the frame are correct and complete (section 5.9.6) |
| Image label store | The code that reads and writes this file (task V9-T1). No other code writes the file. |

#### 5.9.2 The file

| Field | Type | Meaning |
| --- | --- | --- |
| `format` | text | `"flopshot-annotations"` |
| `format_version` | number | `1`. This is the version of this file. Section 10 gives the rules for a change. |
| `items` | list | All the items of the record, in the sequence of their `id`. The image label store does not remove an item. |
| `history` | list | Each change of the state of an item (section 5.9.7) |

A record without this file has no image labels and no examinations: no source examined its frames.

Fields of each item. The column "Types" tells which item types have the field.

| Field | Types | Type | Meaning |
| --- | --- | --- | --- |
| `id` | all | number | A positive integer. Unique in the file. The image label store gives the next id: the highest id in the file plus 1. It does not use an id again. |
| `type` | all | text | `"ball"`, `"club"`, `"tag"` or `"examination"` |
| `camera` | all | text | `"a"` or `"b"` |
| `frame` | all | number | The frame number, as `frame` in `cameras.<camera>.frames` of `shot.json` (section 5.4). The frame `cam_a_0.png` has `camera` `"a"` and `frame` `0`. |
| `source` | all | text | `"finder"`, `"human"` or `"vlm"` (section 5.9.4) |
| `source_version` | all | text | The name and the version of the detector for `"finder"`, the name of the model for `"vlm"`. `null` for `"human"`. |
| `prompt_version` | all | text | Optional, only for `"vlm"`: the version of the request text that the labeller sent to the model. `null` if not known. |
| `confidence` | ball, club, tag | number | 0 to 1, from the source. `null` if the source gives no confidence. Always `null` for `"human"`. |
| `created_utc` | all | time | When the source made the item |
| `state` | all | text | `"active"`, `"replaced"`, `"removed"` or `"outdated"` (section 5.9.6) |
| `replaces` | ball, club, tag | list | Only for `"human"`: the ids of the items that this item replaces (section 5.9.5). Empty for a new item. |
| `confirmed_from` | ball, club, tag | number | Only for `"human"`: the id of the item whose geometry (or tag) the person accepted without a change (section 5.9.5). `null` for a new or a corrected item. |
| `x`, `y`, `r` | ball | number | The ball circle (section 5.9.3) |
| `flash` | ball, club | number | The flash that made this ball image or club head image (section 5.9.3). `null` if not known, or if more than one flash made it. |
| `at_rest` | ball | true or false | `true`: the ball did not move during the exposure (the ball before the impact). `null` if not known. |
| `partial` | ball, club | true or false | `true`: a part of the ball image or club head image is hidden or outside the frame (section 5.9.3) |
| `box_x_min`, `box_y_min`, `box_x_max`, `box_y_max` | club | number | The box of the club head image (section 5.9.3) |
| `x`, `y` | club | number | The club point (section 5.9.3) |
| `tag` | tag | text | The name of the image tag (section 5.9.8) |
| `note` | tag | text | Optional: a note in words. Empty if none. |
| `kind` | examination | text | The kind of image label that the source looked for in the frame: `"ball"` or `"club"` |

A field that is "only for" a source is `null` (or empty, for a list) for the other sources. A reader accepts an item without an optional field. The file contains no name of a person: an item and a history entry tell the source only.

#### 5.9.3 Geometry

All positions are in image coordinates, as the vision frames document defines them (`vision-frames.md`, task V1-T2, issue #64): pixels, `x` to the right, `y` down. The point (0, 0) is the centre of the top-left pixel. The values are decimal numbers. The frame size is in `width` and `height` of the frame in `shot.json` (1280 by 800 at this time). The detectors of the analysis use the same geometry (`vision-design.md`, task V1-T1, issue #63, section 7.2).

**Ball circle.** `x`, `y`: the centre of the ball image. `r`: the radius of the ball image, in pixels. The circle goes along the edge of the ball image. `r` is more than 0. The radius of a ball image is approximately 41 pixels at 0.7 m and 57 pixels at 0.5 m.

- One ball circle is for one ball image in a frame. A frame with 3 flashes after the impact shows the ball 3 times. Thus it gets 3 ball circles.
- `flash` is the index into the list `flash_us` of the frame of the camera of the item (section 5.4), from 0. Thus the image label tells which flash made the ball image. A detector does not know the flash. The associate step of the analysis finds it (vision design, section 8.2). A source that does not know it writes `null`.
- The ball before the impact does not move. It gets the light of all the flashes before the impact, thus one ball image shows it. It gets one ball circle with `at_rest` `true` and `flash` `null`. A detector does not know `at_rest`: it writes `null`.
- If a part of the ball image is hidden or outside the frame, `partial` is `true`. The circle then shows the full ball, as well as the source can estimate it. The centre can then be outside the frame.
- A detector can give one observation for two ball images that touch or overlap (`merged` `true` in the vision design). The finder does not write such an observation as a ball circle. It writes the tag `balls_overlap` (source `"finder"`).

**Club box.** `box_x_min`, `box_y_min`, `box_x_max`, `box_y_max`: the edges of the smallest rectangle, parallel to the frame edges, that contains the visible part of one club head image. The shaft is not in the box. The edges are on the outer side of the outer pixels. Thus `box_x_min` is less than `box_x_max`, and `box_y_min` is less than `box_y_max`. The box stays in the frame: -0.5 to `width` - 0.5, and -0.5 to `height` - 0.5.

`x`, `y`: the club point: the centre of the region of the club head, without the shaft. The speed of the club (task V6-T2) uses this point. The labelling tool puts the point at the centre of the box first. The person moves it to the centre of the region if necessary.

Conversion rules:

- A source that makes a box from pixel indices (the pixels `i_min` to `i_max` in x, and `j_min` to `j_max` in y) writes `box_x_min` = `i_min` - 0.5 and `box_x_max` = `i_max` + 0.5. It writes `box_y_min` = `j_min` - 0.5 and `box_y_max` = `j_max` + 0.5. Example: a box around the pixels 10 to 20 has `box_x_min` 9.5 and `box_x_max` 20.5.
- An export to a format with the origin at the corner of the top-left pixel adds 0.5 to each coordinate: `x`, `y` and the box edges. The radius `r` does not change.

More rules for the club box:

- One club box is for one club head image, with the `flash` that made it. If the club head images of two flashes touch and the source cannot separate them, one box contains them and `flash` is `null`.
- The geometry of the club head is a box and a point, not an outline. The reasons:
  1. A box is the label of the standard formats for detectors (task V9-T5). Thus the export can use it without a change.
  2. A person marks a box with two points. An outline needs many points. The first target of the labelling tool is 100 frames in 20 minutes (vision plan, Vision 9).
  3. The point `x`, `y` is the point that the speed of the club uses (vision design, section 8.6). A box alone has a different centre when a part of the club head is hidden.

#### 5.9.4 Sources

| Source | Who makes the item | `source_version` | `confidence` |
| --- | --- | --- | --- |
| `"finder"` | Any detector of the analysis (vision design, section 7), for example the first detector `classic` (task V4-T1) or a trained detector (task V11-T3). It is not the ball finder of the capture checks. | The name and the version of the detector, from `detector` and `detector_version` of its result, for example `"classic 0.1.0"` | The confidence of the detector |
| `"human"` | A person, in the labelling tool | `null` | `null` |
| `"vlm"` | A vision language model, through the VLM labeller (task V10-T1): the Claude API, the Gemini API, Claude Code or the Gemini CLI ([vision plan](vision-plan.md), Vision 10) | The name of the model, as the service gives it, for example `"claude-sonnet-4-5"` or `"gemini-3.8-flash"`. If the service does not give it, the model name of the settings. | The confidence that the model gives, or `null` |

An item has one source. The image label store does not merge the items of two sources. Thus the items of two sources for the same object stay apart (section 5.9.5).

#### 5.9.5 Changes: correction, confirmation, removal

The image label store does not change the geometry, the tag or the source of an item after it wrote the item. It changes only the field `state`. Each change of `state` gets an entry in `history` (section 5.9.7). Thus the file keeps each value that a source gave.

| Action | What the image label store writes |
| --- | --- |
| A source adds an item | A new item with the state `"active"` |
| A person corrects an item (for example moves a ball circle of the finder) | A new item with the source `"human"`, the new geometry and `replaces` = the id of the old item. The old item gets the state `"replaced"`. The old item can be from any source, also from `"human"`. |
| A person confirms an item | A new item with the source `"human"` and a copy of the geometry (or of the tag). `replaces` and `confirmed_from` contain the id of the old item. The old item gets the state `"replaced"`. |
| Two sources marked the same object, and a person corrects or confirms it | One new human item. `replaces` contains the ids of all the items of that object. Each of these items gets the state `"replaced"`. For a confirmation, `confirmed_from` is the id of the item that the person selected. |
| A person removes an item (the object is not there) | The item gets the state `"removed"` |
| A source examines a frame again (section 5.9.6) | The older items of the same source get the state `"outdated"` |

Rules for the values of a new human item:

- A correction and a confirmation copy `flash`, `at_rest` and `partial` from the old item, unless the person changes them.
- In a confirmation, the person accepts the geometry (`x`, `y` and `r`, or the box and its point) without a change. The person can give or change `flash`, `at_rest` and `partial`. The item is still a confirmation.
- A change of the geometry is a correction: `confirmed_from` is `null`.

Thus:

- The current image labels of a person are the current items with the source `"human"`.
- The accuracy of a source is the difference between its items and the human items that replace them (task V10-T3). A confirmation has the difference 0.
- Two sources for the same object stay apart until a person decides. The review queue (task V9-T4) compares the current items of the different sources in one frame. Two ball circles "agree" if the distance between their centres is 3 pixels or less and the difference of their radii is 2 pixels or less. Two club boxes agree if each edge and the club point are within 3 pixels. Two sets of items of one kind agree if each item of one set agrees with a different item of the other set. These are the first values of task V9-T4 (`flopshot/labelling/review.py`: `BALL_CENTRE_AGREE_PX`, `BALL_RADIUS_AGREE_PX`, `CLUB_AGREE_PX`). The labelling tool uses the same limits to find the items of the same object.

#### 5.9.6 States of an item and of a frame

States of an item:

| State | Meaning | Current |
| --- | --- | --- |
| `"active"` | The item is valid | Yes |
| `"replaced"` | A human item replaced it. That item has its id in `replaces`. | No |
| `"removed"` | A person removed it: the object is not there, or a person removed an item of its own | No |
| `"outdated"` | A newer examination of the same source replaced it (below) | No |

An examination tells that the source looked for all the objects of its `kind` in the frame. Its result is the current items of the same source and kind in that frame. Thus an empty result is a result. A frame without an examination of a kind is not examined for that kind. A source can also write an item without an examination. Such an item tells nothing about the other objects of that kind in the frame.

States of a frame, for each kind (`"ball"` or `"club"`). The labelling tool and the review queue use them:

| State of the frame | Condition |
| --- | --- |
| Not examined | No current examination of the kind |
| Examined by a source, not by a person | A current examination of the kind from `"finder"` or `"vlm"`, and none from `"human"` |
| Examined by a person, with labels | A current examination of the kind from `"human"`, and current human items of the kind |
| Examined by a person, no object | A current examination of the kind from `"human"`, and no current human item of the kind. For a ball: the frame has no ball. |

The state of a frame uses the examinations of all versions of a source. The review queue (task V9-T4) selects the versions that it compares.

Rules:

- **New examination.** A new examination of a source outdates the older current examination of the same source and kind in that frame. It also outdates the older current items of the same source and kind in that frame. Thus a trained detector does not outdate the items of the first detector. The image label store finds the older items in the content of the file at the time of the write. Thus an item that a different program wrote after the source read the file is also outdated.
- **Human examination.** A new human examination does not change an older human examination or a human item.
- **Complete a frame.** The labelling tool writes one examination with the source `"human"` for each kind that the person completes. In the same command, the person confirms, corrects or removes each current item of these kinds from a different source. For two kinds, the command contains two examinations with the same `utc`.
- **Completion fails.** The command must resolve each current item of the completed kinds from a different source. If not, the image label store refuses the command. The store does this check against the content of the file at the time of the write, not against the copy that the tool read. This occurs if a different program added an item after the tool read the file. The tool then reads the file again and shows the new items to the person.
- **Examination after a person.** A source can examine the frame again after a human examination, for example a newer detector. Its new items stay current. The frame stays "examined by a person". The review queue can show the frame again if the new items do not agree with the human items.
- **Tags.** An image tag does not have an examination. A frame without a tag is not a statement that the condition is absent.

#### 5.9.7 History

Each entry of `history`:

| Field | Type | Meaning |
| --- | --- | --- |
| `utc` | time | When the change occurred |
| `id` | number | The id of the item |
| `old` | text | The state before the change. `null` for a new item. |
| `new` | text | The state after the change |
| `source` | text | Who made the change: `"finder"`, `"human"` or `"vlm"` |

This is the method of `labels.json` (section 5.2): `old` and `new` for each change.

- One command can change more than one item. For example, a correction adds one item and replaces one or more items. The image label store writes one entry for each item. These entries have the same `utc` and the same `source`. They are one change.
- The `state` of each item is equal to the `new` value of its last entry. If they do not agree, a reader uses `state` and tells the problem.
- The command "undo" of the labelling tool uses the method of section 5.2. It finds the last change with the source `"human"`. It ignores the entries of other sources.
- For each entry of that change, from the last entry to the first, undo sets the state of the item to `old`. If `old` is `null` (a new item), it sets `"removed"`.
- An item of `"finder"` or `"vlm"` can become active again in an undo. If the same source has a newer examination of that kind in that frame, undo sets `"outdated"`, not `"active"`.
- Undo adds one entry for each item, with the source `"human"` and one `utc`. It does not remove entries. A second undo sets all the states back ("redo").
- The image label store refuses an undo that would make an item current while an item that replaced it is current. This can occur only if a different command changed the same items between the two.

#### 5.9.8 Image tags

Start list:

| Tag | The frame shows this condition |
| --- | --- |
| `glare` | A bright reflection or an area with the maximum pixel value hides or changes a part of an object |
| `club_covers_ball` | The club head covers a part or all of a ball image |
| `balls_overlap` | Two ball images (two flashes) touch or overlap, for example in a slow shot |
| `ball_at_edge` | A ball image is cut by the edge of the frame |
| `player_visible` | The legs, the shoes or the hands of the player are in the frame |
| `dark` | The frame has no strobe light |
| `not_usable` | Do not use this frame for training. The `note` tells why. |

"Ball not in the frame" is not a tag. The examination gives it (section 5.9.6): a human examination of the kind `"ball"` and no current human ball circle. Thus two different methods cannot give two different answers.

To add a tag:

- A tag name has lower-case letters, digits and underscores only, maximum 32 characters.
- A new standard tag goes into the table above, with one row in section 11. This does not change `format_version`.
- A user can add a tag in the settings of the labelling tool. Such a tag starts with `user_`, for example `user_wet_ball`. Thus it cannot be the same as a later standard tag.
- A reader keeps a tag that it does not know. The labelling tool shows its name.

#### 5.9.9 Write rules

- **When.** This file changes after the record is complete. The storage writer does not write it when it writes the record. The image label store makes the file at the first item. It never writes the file in a `.partial` folder. A missed-shot record (section 8) has no frames, thus it has no `annotations.json`.
- **Who.** Only the image label store writes the file. The labelling tool (tasks V9-T2 and V9-T3), the VLM batch run (task V10-T2) and a detector run use it. The analysis does not write this file.
- **A session that the app records now.** The change goes through the queue of the storage writer, as a change of `labels.json` does (capture app design, section 16). If the rename of the record folder waits (section 3), the change waits too.
- **A different session.** The program takes the session lock (section 6.1) for the time of the write. If a different app holds the lock, the program does not change the record and tells the user. A long VLM run does not hold the lock while it waits for the model. It takes the lock for each write.
- **One command, one write.** The image label store reads the file from the disk and applies all the changes of one command. Then it writes the file. It compares the state of each item on the disk with `old`. If one state is different, a different program changed the item. The image label store then refuses the full command, and the file does not change. The tool reads the file again and tells the user.
- **Safe write.** The method of section 3 ("Safe change of a file"): the image label store writes a temporary file `annotations.json.<id>.tmp` in the record folder. Then it replaces the old file with it. When the app opens a session again, it removes these temporary files, as for `labels.json`. The data set export does not copy them.
- **JSON.** The JSON style of the other files of the record. Each coordinate must be a finite number. A reader ignores an item with a coordinate that is `null` or that is not a number, and tells the problem.
- **Unknown fields.** The rule of section 3 applies: the image label store keeps the fields that it does not know, also in the items and in the entries of `history`. A reader ignores an item of a `type` that it does not know. It keeps the item when it writes the file.
- **Wrong references.** A reader ignores an item if its camera or frame is not in `shot.json`, or if its frame has no image file. It tells the problem. A reader ignores an id in `replaces` that is not in the file.
- **Size.** Less than 50 KB for one record (first estimate). Section 9 does not change.

Changes of the code that these rules need:

1. **Storage writer (task V9-T1, done).** `StorageWriter.submit_annotation_command` puts one command of the image label store into the queue. The writer thread reads the file, compares the states and writes it (`write_command`). The caller gets a future with the new content or the error. The object of a pending rename keeps a list of the commands that wait for the rename. The writer applies them in order when the rename completes. If the folder stays `.partial` when the writer stops, the writer does not write these commands: their futures get an error.
2. **Clean-up (task V9-T1, done).** `remove_stale_temp_files` in `flopshot/storage/session.py` also removes `records/*/annotations.json.*.tmp`.
3. **Dataset index (task V9-T5, done).** The index reads `annotations.json` of each shot record and keeps a small summary: the state of each frame for each kind, and the number of current items of each source (`RecordSummary.image_labels`). A damaged file does not skip the record.
4. **Data set export.** No change: it does not copy the `*.tmp` files.

The path of a command (task V9-T1). The tools give each command to `AnnotationEditor` (`flopshot/dataset/annotation_edit.py`):

- A record of the session that the app records now: the editor gives the command to the running session. The shot browser sends it to the core (command `EditRecordAnnotations`, with the session folder), and the core gives it to the storage writer. The core refuses the command if the folder is not the folder of the running session. The editor waits for the result (first value 30 s). If the command waits for a rename, the result tells that the command was sent and is not written yet.
- A record of a different session: the editor takes the session lock, writes, and releases the lock.
- A `ConflictError` gives a result that is not ok, with a text for the user. The tool then reads the file again.

Rules of the store for the values of a command (task V9-T1):

- A builder refuses a bad value with `ValueError`: a coordinate that is not a finite number, `r` not more than 0, a box with a minimum that is not less than its maximum, a `flash` less than 0, a `confidence` out of 0 to 1, a confidence or a `source_version` for `"human"`, a `prompt_version` for a source that is not `"vlm"`, a tag name that is not a standard tag and does not start with `user_`.
- `write_command` refuses a new item on a frame that is not in `shot.json` or has no image file, and a club box out of the frame (section 5.9.3).
- If the same source (same `source_version` and same `prompt_version`) already has the same current tag in the frame, `examine` does not add it again. Thus a second run of a VLM does not add a second `glare` tag.
- A correction copies `flash` and `at_rest` from the first old item that has a value (two sources for one object), and `partial` if the first old item has `true`. A confirmation copies them from the selected item first. The person can also give a value. The builders have a value "keep" (`KEEP`) for this copy, different from `null`: a person can set `flash` or `at_rest` back to `null` (not known) and `partial` to `false`.
- The store also refuses a command that makes an item current while a current item has its id in `replaces`. This is the rule of undo in section 5.9.7, applied to each command.

#### 5.9.10 What the export for training needs

The export of the image labels (task V9-T5) is in [the data set export](dataset-export.md), section 7 (COCO format). This file gives it the data to select:

- by `source`, and by `source_version` for `"finder"` and `"vlm"`;
- the current items only (`state` `"active"`), or all items for a comparison of the sources;
- the frames that a person examined, also the frames with no object (examples without a ball for the training);
- the frames to leave out, from the tags, for example `not_usable`;
- for each human item, the items of other sources that it replaced (`replaces`), and if the person changed their geometry (`confirmed_from`).

The frame size comes from `shot.json`.

#### 5.9.11 Example

The shot of record 0001 has one frame from each camera, with 4 flashes. Flashes 0 and 1 occurred before the impact, flashes 2 and 3 after the impact.

The values are an example for a unit at 0.6 m from the ball. The ball image radius is then approximately 47.4 pixels (1333.3 × 21.335 / 600). A ball at 70 m/s moves 105 mm between two flashes (1500 microseconds): approximately 233 pixels at 2.22 pixels for each millimetre. With a vertical launch angle of 10 degrees, the ball image goes up approximately 41 pixels for each flash. The club box (89 by 100 pixels) is approximately 40 mm by 45 mm.

The sequence:

1. The finder (`classic 0.1.0`) examined the two frames for the kind `"ball"` (items 1 to 8). It does not know the flash or `at_rest`, thus these are `null`.
2. A VLM examined the frame of camera A for the kind `"ball"` (items 9 to 12). It also gave one club box (item 13) without a club examination.
3. Glare changed the ball image of flash 3. The finder circle (item 4) is too small, and the VLM circle (item 11) is also not correct. The person corrects them with one human item (item 14) and gives the flash (3).
4. The person adds the tag `glare` (item 15).
5. The person confirms the club box of the VLM and gives the flash (item 16 from item 13). The geometry does not change, thus this is a confirmation.
6. The person completes the frame of camera A for the kind `"ball"`. The command confirms the ball at rest (item 17 from item 2, also replaces the VLM item 12) and sets `at_rest` `true`. It confirms the ball of flash 2 (item 18 from item 3, also replaces the VLM item 10) and gives the flash (2). It writes the human examination (item 19).

The example has fewer line breaks than the file that the app writes.

```json
{
 "format": "flopshot-annotations",
 "format_version": 1,
 "items": [
  {"id": 1, "type": "examination", "camera": "a", "frame": 0, "source": "finder", "source_version": "classic 0.1.0", "created_utc": "2026-12-21T09:00:00.104211Z", "state": "active", "kind": "ball"},
  {"id": 2, "type": "ball", "camera": "a", "frame": 0, "source": "finder", "source_version": "classic 0.1.0", "confidence": 0.98, "created_utc": "2026-12-21T09:00:00.104211Z", "state": "replaced", "replaces": [], "confirmed_from": null, "x": 300.2, "y": 560.4, "r": 48.1, "flash": null, "at_rest": null, "partial": false},
  {"id": 3, "type": "ball", "camera": "a", "frame": 0, "source": "finder", "source_version": "classic 0.1.0", "confidence": 0.95, "created_utc": "2026-12-21T09:00:00.104211Z", "state": "replaced", "replaces": [], "confirmed_from": null, "x": 533.1, "y": 519.1, "r": 47.1, "flash": null, "at_rest": null, "partial": false},
  {"id": 4, "type": "ball", "camera": "a", "frame": 0, "source": "finder", "source_version": "classic 0.1.0", "confidence": 0.41, "created_utc": "2026-12-21T09:00:00.104211Z", "state": "replaced", "replaces": [], "confirmed_from": null, "x": 770.8, "y": 475.8, "r": 42.8, "flash": null, "at_rest": null, "partial": false},
  {"id": 5, "type": "examination", "camera": "b", "frame": 0, "source": "finder", "source_version": "classic 0.1.0", "created_utc": "2026-12-21T09:00:00.131870Z", "state": "active", "kind": "ball"},
  {"id": 6, "type": "ball", "camera": "b", "frame": 0, "source": "finder", "source_version": "classic 0.1.0", "confidence": 0.97, "created_utc": "2026-12-21T09:00:00.131870Z", "state": "active", "replaces": [], "confirmed_from": null, "x": 372.6, "y": 571.2, "r": 46.6, "flash": null, "at_rest": null, "partial": false},
  {"id": 7, "type": "ball", "camera": "b", "frame": 0, "source": "finder", "source_version": "classic 0.1.0", "confidence": 0.93, "created_utc": "2026-12-21T09:00:00.131870Z", "state": "active", "replaces": [], "confirmed_from": null, "x": 603.6, "y": 531.3, "r": 46.0, "flash": null, "at_rest": null, "partial": false},
  {"id": 8, "type": "ball", "camera": "b", "frame": 0, "source": "finder", "source_version": "classic 0.1.0", "confidence": 0.91, "created_utc": "2026-12-21T09:00:00.131870Z", "state": "active", "replaces": [], "confirmed_from": null, "x": 834.6, "y": 491.4, "r": 45.8, "flash": null, "at_rest": null, "partial": false},
  {"id": 9, "type": "examination", "camera": "a", "frame": 0, "source": "vlm", "source_version": "claude-sonnet-4-5", "prompt_version": "1", "created_utc": "2026-12-21T09:05:12.550031Z", "state": "active", "kind": "ball"},
  {"id": 10, "type": "ball", "camera": "a", "frame": 0, "source": "vlm", "source_version": "claude-sonnet-4-5", "prompt_version": "1", "confidence": 0.8, "created_utc": "2026-12-21T09:05:12.550031Z", "state": "replaced", "replaces": [], "confirmed_from": null, "x": 534.1, "y": 519.8, "r": 46.5, "flash": null, "at_rest": false, "partial": false},
  {"id": 11, "type": "ball", "camera": "a", "frame": 0, "source": "vlm", "source_version": "claude-sonnet-4-5", "prompt_version": "1", "confidence": 0.6, "created_utc": "2026-12-21T09:05:12.550031Z", "state": "replaced", "replaces": [], "confirmed_from": null, "x": 765.5, "y": 479.3, "r": 46.0, "flash": null, "at_rest": false, "partial": true},
  {"id": 12, "type": "ball", "camera": "a", "frame": 0, "source": "vlm", "source_version": "claude-sonnet-4-5", "prompt_version": "1", "confidence": 0.9, "created_utc": "2026-12-21T09:05:12.550031Z", "state": "replaced", "replaces": [], "confirmed_from": null, "x": 301.0, "y": 561.0, "r": 48.5, "flash": null, "at_rest": true, "partial": false},
  {"id": 13, "type": "club", "camera": "a", "frame": 0, "source": "vlm", "source_version": "claude-sonnet-4-5", "prompt_version": "1", "confidence": 0.7, "created_utc": "2026-12-21T09:05:12.550031Z", "state": "replaced", "replaces": [], "confirmed_from": null, "x": 205.3, "y": 571.8, "box_x_min": 160.5, "box_y_min": 520.5, "box_x_max": 249.5, "box_y_max": 620.5, "flash": null, "partial": false},
  {"id": 14, "type": "ball", "camera": "a", "frame": 0, "source": "human", "source_version": null, "confidence": null, "created_utc": "2026-12-21T10:12:10.020400Z", "state": "active", "replaces": [4, 11], "confirmed_from": null, "x": 766.9, "y": 477.8, "r": 47.3, "flash": 3, "at_rest": false, "partial": true},
  {"id": 15, "type": "tag", "camera": "a", "frame": 0, "source": "human", "source_version": null, "confidence": null, "created_utc": "2026-12-21T10:12:18.731002Z", "state": "active", "replaces": [], "confirmed_from": null, "tag": "glare", "note": ""},
  {"id": 16, "type": "club", "camera": "a", "frame": 0, "source": "human", "source_version": null, "confidence": null, "created_utc": "2026-12-21T10:12:24.118530Z", "state": "active", "replaces": [13], "confirmed_from": 13, "x": 205.3, "y": 571.8, "box_x_min": 160.5, "box_y_min": 520.5, "box_x_max": 249.5, "box_y_max": 620.5, "flash": 1, "partial": false},
  {"id": 17, "type": "ball", "camera": "a", "frame": 0, "source": "human", "source_version": null, "confidence": null, "created_utc": "2026-12-21T10:12:30.442918Z", "state": "active", "replaces": [2, 12], "confirmed_from": 2, "x": 300.2, "y": 560.4, "r": 48.1, "flash": null, "at_rest": true, "partial": false},
  {"id": 18, "type": "ball", "camera": "a", "frame": 0, "source": "human", "source_version": null, "confidence": null, "created_utc": "2026-12-21T10:12:30.442918Z", "state": "active", "replaces": [3, 10], "confirmed_from": 3, "x": 533.1, "y": 519.1, "r": 47.1, "flash": 2, "at_rest": false, "partial": false},
  {"id": 19, "type": "examination", "camera": "a", "frame": 0, "source": "human", "source_version": null, "created_utc": "2026-12-21T10:12:30.442918Z", "state": "active", "kind": "ball"}
 ],
 "history": [
  {"utc": "2026-12-21T09:00:00.104211Z", "id": 1, "old": null, "new": "active", "source": "finder"},
  {"utc": "2026-12-21T09:00:00.104211Z", "id": 2, "old": null, "new": "active", "source": "finder"},
  {"utc": "2026-12-21T09:00:00.104211Z", "id": 3, "old": null, "new": "active", "source": "finder"},
  {"utc": "2026-12-21T09:00:00.104211Z", "id": 4, "old": null, "new": "active", "source": "finder"},
  {"utc": "2026-12-21T09:00:00.131870Z", "id": 5, "old": null, "new": "active", "source": "finder"},
  {"utc": "2026-12-21T09:00:00.131870Z", "id": 6, "old": null, "new": "active", "source": "finder"},
  {"utc": "2026-12-21T09:00:00.131870Z", "id": 7, "old": null, "new": "active", "source": "finder"},
  {"utc": "2026-12-21T09:00:00.131870Z", "id": 8, "old": null, "new": "active", "source": "finder"},
  {"utc": "2026-12-21T09:05:12.550031Z", "id": 9, "old": null, "new": "active", "source": "vlm"},
  {"utc": "2026-12-21T09:05:12.550031Z", "id": 10, "old": null, "new": "active", "source": "vlm"},
  {"utc": "2026-12-21T09:05:12.550031Z", "id": 11, "old": null, "new": "active", "source": "vlm"},
  {"utc": "2026-12-21T09:05:12.550031Z", "id": 12, "old": null, "new": "active", "source": "vlm"},
  {"utc": "2026-12-21T09:05:12.550031Z", "id": 13, "old": null, "new": "active", "source": "vlm"},
  {"utc": "2026-12-21T10:12:10.020400Z", "id": 14, "old": null, "new": "active", "source": "human"},
  {"utc": "2026-12-21T10:12:10.020400Z", "id": 4, "old": "active", "new": "replaced", "source": "human"},
  {"utc": "2026-12-21T10:12:10.020400Z", "id": 11, "old": "active", "new": "replaced", "source": "human"},
  {"utc": "2026-12-21T10:12:18.731002Z", "id": 15, "old": null, "new": "active", "source": "human"},
  {"utc": "2026-12-21T10:12:24.118530Z", "id": 16, "old": null, "new": "active", "source": "human"},
  {"utc": "2026-12-21T10:12:24.118530Z", "id": 13, "old": "active", "new": "replaced", "source": "human"},
  {"utc": "2026-12-21T10:12:30.442918Z", "id": 17, "old": null, "new": "active", "source": "human"},
  {"utc": "2026-12-21T10:12:30.442918Z", "id": 2, "old": "active", "new": "replaced", "source": "human"},
  {"utc": "2026-12-21T10:12:30.442918Z", "id": 12, "old": "active", "new": "replaced", "source": "human"},
  {"utc": "2026-12-21T10:12:30.442918Z", "id": 18, "old": null, "new": "active", "source": "human"},
  {"utc": "2026-12-21T10:12:30.442918Z", "id": 3, "old": "active", "new": "replaced", "source": "human"},
  {"utc": "2026-12-21T10:12:30.442918Z", "id": 10, "old": "active", "new": "replaced", "source": "human"},
  {"utc": "2026-12-21T10:12:30.442918Z", "id": 19, "old": null, "new": "active", "source": "human"}
 ]
}
```

What the example shows:

- Camera A, kind `"ball"`: examined by a person, with labels: items 14, 17 and 18. Kind `"club"`: not examined. It has one human club box (item 16), but this does not tell that the frame has no other club head image.
- Camera B, kind `"ball"`: examined by a source, not by a person (items 6, 7 and 8). Kind `"club"`: not examined.
- Item 14 is a correction: `confirmed_from` is `null`. Items 16, 17 and 18 are confirmations: the geometry did not change, and the person gave `flash` or `at_rest`.
- The finder and the VLM items stay in the file, with the state `"replaced"`. Thus the accuracy of each source can be measured against items 14, 16, 17 and 18.
- An undo after the completion restores the state `"active"` of items 2, 3, 10 and 12. It sets `"removed"` for items 17, 18 and 19.

### 5.10 reference.json (reference data of a second launch monitor)

This file contains the shot data that a second launch monitor gave for the shot of this record. This data is the reference data. The first reference device is the Rapsodo MLM2PRO, a launch monitor behind the ball. Issue #138 is the record of this section.

The file is optional. A shot record and a missed-shot record (section 8) can have it: the reference device can read a shot that FlopShot missed. The code is `flopshot.storage.reference`. No other code writes the file.

- **The file keeps what the screen of the device shows.** Each value has the number that the screen shows, with its unit and with its sign or its side letter. The file contains no unit and no sign that FlopShot calculated. One function changes a value to the units and the signs of FlopShot (section 5.10.6).
- **The reference data is not a true value.** The device has its own errors ([vision plan](vision-plan.md), section 3).
- **The analysis does not read `reference.json`.** This is a second source for a comparison, as `truth.json` is for a synthetic record (section 13.1). Only the tools that show, export or compare the data read it. This rule is a proposal for the owner.

#### 5.10.1 The file

| Field | Type | Meaning |
| --- | --- | --- |
| `format` | text | `"flopshot-reference"` |
| `format_version` | number | `1`. This is the version of this file. Section 10 gives the rules for a change. |
| `reading` | text | `"values"`, `"no_reading"` or `"none"` (section 5.10.2) |
| `source` | text | How the data came: `"manual"` (a person typed it), `"import"` (from an export file of the device) or `"live"` (from the device during the session). `null` if `reading` is `"none"`. |
| `entry_utc` | time | When the data of this reading came into the record. `null` if `reading` is `"none"`. An undo gives the time of the old reading back. |
| `device` | object | `model`, `serial`, `app_version`, `firmware_version`: text, or `null` if not known. A copy of the session settings (section 6.1) at the time of the entry. All `null` if `reading` is `"none"`. |
| `ball` | text | The ball type as the device needs it: `"rpt"` is a ball with the RPT marks of Rapsodo. `null` if not known. A copy of the session settings at the time of the entry. A reader keeps a value that it does not know. This is not `ball` of `labels.json`. |
| `match` | object | Only for the source `"import"`: how the program found the record for the data. `confidence` (number, 0 to 1), and other fields of the import. Else `null`. |
| `values` | object | The values of the device: one value object for each field key (sections 5.10.3 and 5.10.4). A field without a value is not in the object. |
| `history` | list | Each change (section 5.10.5) |

#### 5.10.2 The reading

| `reading` | Meaning | `values` |
| --- | --- | --- |
| `"values"` | The device gave one value or more. | One field or more |
| `"no_reading"` | The device did not read the shot. | Empty |
| `"none"` | No reference data: the user removed it, or undid the first entry. The file stays, because its history stays. | Empty |

A record without the file has no reference data. This is the same as `"none"`.

#### 5.10.3 The fields

The sequence of this table is the default sequence of the fields in the app.

| Field key | Value of the device | Units | Side letter | Number less than 0 | Kind |
| --- | --- | --- | --- | --- | --- |
| `ball_speed` | Ball speed | `"mph"`, `"km/h"`, `"m/s"` | No | No | measured |
| `club_speed` | Club speed | `"mph"`, `"km/h"`, `"m/s"` | No | No | measured |
| `launch_angle` | Launch angle | `"deg"` | No | Yes | measured |
| `launch_direction` | Launch direction | `"deg"` | Yes | Yes | measured |
| `spin_rate` | Spin rate | `"rpm"` | No | No | measured only with `ball` `"rpt"`, else calculated |
| `spin_axis` | Spin axis | `"deg"` | Yes | Yes | measured only with `ball` `"rpt"`, else calculated |
| `carry` | Carry distance | `"yd"`, `"m"`, `"ft"` | No | No | calculated |
| `total` | Total distance | `"yd"`, `"m"`, `"ft"` | No | No | calculated |
| `side_carry` | Side carry | `"yd"`, `"m"`, `"ft"` | Yes | Yes | calculated |
| `apex` | Apex | `"yd"`, `"ft"`, `"m"` | No | No | calculated |
| `descent_angle` | Descent angle | `"deg"` | No | Yes | calculated |
| `smash_factor` | Smash factor | `null` | No | No | calculated |
| `club_path` | Club path | `"deg"` | Yes | Yes | measured |
| `attack_angle` | Angle of attack | `"deg"` | No | Yes | measured |
| `shot_type` | Shot type (text) | `null` | No | - | calculated |

- **Units.** The app offers mph, km/h or m/s for a speed, yd or m for a distance, and yd, ft or m for the apex. The first unit is the default. The units that the screen of the MLM2PRO shows are **not confirmed on the device**. Pages of other persons give yards, mph, rpm and degrees ([source](https://flushlabgolf.com/blog/blog-rapsodo.html)). The unit of the apex was not found.
- **Kind.** The split comes from the [FAQ of Rapsodo](https://www.rapsodo.com/faq). The FAQ marks 8 of the 15 values "(measured)". It gives no mark for the 7 other values. The word "calculated" for these 7 values is the word of this document, not of Rapsodo.
- **Spin.** The FAQ tells that a Titleist or Callaway RPT ball is necessary to show the spin. Whether the MLM2PRO shows a spin without an RPT ball is **not confirmed on the device**. If the user types such a spin, its kind is `"calculated"`.
- The app sets the kind (`default_kind`). The user does not type it. The column "Kind" gives this default kind. It is not a limit of the file: a command accepts the two kinds for each field. An import or a live source can know the kind of a value, and what the device does without an RPT ball is not confirmed.

#### 5.10.4 Value object

| Field | Type | Meaning |
| --- | --- | --- |
| `value` | number or text | The number as the screen shows it. Text for `shot_type`. |
| `unit` | text | The unit of the number (section 5.10.3). `null` for a value without a unit. |
| `side` | text | Optional: `"L"` or `"R"`, if the screen shows a letter and not a sign. The number is then 0 or more. Only for the fields with a side letter in section 5.10.3. |
| `kind` | text | `"measured"` or `"calculated"`: the split of the manufacturer |

It is not known if the screen of the MLM2PRO shows a sign or a letter. Thus the file can keep the two forms.

#### 5.10.5 Changes, history and write rules

Each entry of `history`:

| Field | Type | Meaning |
| --- | --- | --- |
| `utc` | time | When the change occurred |
| `source` | text | `"manual"` (the main window), `"browser"` (the shot browser), `"import"` or `"live"` |
| `old` | object | The state before the change. `null` for the first entry. |
| `new` | object | The state after the change |

A state is an object with the fields `reading`, `source`, `entry_utc`, `device`, `ball`, `match` and `values` of section 5.10.1.

- **One change, one entry.** The changes are: set the values, set "no reading", clear, and undo. A change replaces the full state. If the new data is the same as the data in the file, there is no change: no entry and no write. The time of the entry alone is not a difference.
- **What a new entry contains.** The new state has the reading, the values, `ball`, `match` and `device` that the caller gives. The app gives `device` and `ball` from the session settings (section 6.1), thus an unknown field of the old `device` does not go into the new state. When the caller sets values, two things of the old state stay: a value with a field key that the app does not know, and the unknown JSON fields of a value that did not change. All the other content of the old state is then only in the state `old` of the entry.
- **Undo** uses the method of section 5.2. It sets the state `old` of the last entry again (`null` gives `"none"`) and adds one entry. It does not remove an entry. A second undo sets the state back ("redo"). Undo applies to an entry of each source, also to an import.
- **The history and the data agree.** The state `new` of the last entry is equal to the data of the file. This comparison ignores the unknown fields of the state, of `device` and of each value object. A field key in `values` that the reader does not know is data: the comparison uses it. If they do not agree, a reader uses the data and tells the problem, and undo is not available until the next change.
- **When.** The file changes after the record is complete. The storage writer does not write it when it writes the record. The first change makes the file. A clear of a record without the file makes no file. No program writes the file in a `.partial` folder.
- **A session that the app records now.** The change goes through the queue of the storage writer (`StorageWriter.submit_reference_command`), as a command for `annotations.json` does (section 5.9.9). If the rename of the record folder waits (section 3), the change waits too. If the folder stays `.partial` when the writer stops, the change is not written, and the caller gets an error.
- **A different session.** The program takes the session lock (section 6.1) for the time of the write.
- **Conflict.** The caller reads the file and makes a command. The command contains the state and the number of history entries that the caller read. The write reads the file again and compares them. If they are different, a different program changed the file. The write then refuses the command (`ConflictError`), and the file does not change.
- **Safe write.** The method of section 3, also for the first write: a temporary file `reference.json.<id>.tmp` in the record folder, then the replacement. When the app opens a session again, it removes these temporary files.
- **Values.** A command refuses a bad value (`ValueError`): a number that is not finite, a number less than 0 where section 5.10.3 does not permit it, a side letter for a field without a side, a number less than 0 with a side letter, a unit that is not in section 5.10.3, a `shot_type` with no text or with only spaces, or "values" without a value. It also refuses, in the free fields of `match`, of `device` and of a value object, a number that is not finite, a key that is not text, the name of a field of this format, and a type that JSON does not have. Thus the content that a command gives back is the content of the file. A value that did not change is always accepted. A sensible range is not a rule of this file.
- **Bad fields.** A reader ignores a field with a bad value and tells the problem. The field stays in the file and in the history. A new entry does not take it into the new state: the field is then only in the state `old` of that entry, and an undo gives it back. An `entry_utc` that is not a time (section 4.2) and a `match` with a source that is not `"import"` are bad values.
- **Content that a reader tells but does not ignore.** An unknown `source` of the data, and an unknown `source` or an `utc` that is not a time in an entry of `history`: the reader tells the problem and keeps the value as text (section 10). A reading `"values"` with no value that the reader can use: the reader tells the problem, and the record counts as a record without reference data.
- **Files that cannot be used.** A file that is not JSON, that has a different `format` or a later `format_version`, an unknown `reading`, a `values` or `history` that is damaged, or too many levels of objects and lists cannot be used: the reader gives an error, and no program replaces the file.
- **Unknown fields.** The rule of section 3 applies, also in the objects of this file. A reader keeps a field key and a unit that it does not know. The conversion of section 5.10.6 gives no value for them.

#### 5.10.6 Conversion to the units and the signs of FlopShot

**No rule of this table is confirmed on the device.** The function is `to_flopshot`, the table of the signs is `SIGN_RULES`, and each rule has the mark `confirmed` (`false` at this time). If a check with the device finds that a rule is wrong, only this table, the table of the vision frames (section 10.3) and the table of the code change. The stored files do not change.

| Field key | FlopShot key | Unit | Number with a sign | Side letter | Source of the sign rule |
| --- | --- | --- | --- | --- | --- |
| `ball_speed` | `ball_speed_mps` | m/s | - | - | - |
| `club_speed` | `club_speed_mps` | m/s | - | - | - |
| `launch_angle` | `vla_deg` | degrees | Same sign (positive up) | - | Assumption |
| `launch_direction` | `hla_deg` | degrees | Same sign (positive right) | R positive, L negative | Assumption. The [user manual](https://cdn.shopify.com/s/files/1/0628/8710/0602/files/Rapsodo_MLM2PRO_User_Manual.pdf) tells only that the target line in the app is a launch direction of 0 degrees. |
| `spin_rate` | `spin_rate_rpm` | RPM | - | - | - |
| `spin_axis` | `spin_axis_deg` | degrees | **Opposite sign** (FlopShot: positive when the ball curves left) | L positive, R negative | A [page of another person](https://flushlabgolf.com/blog/blog-rapsodo.html): a positive value is a fade for a right-handed player |
| `carry` | `carry_m` | m | - | - | - |
| `total` | `total_m` | m | - | - | - |
| `side_carry` | `side_carry_m` | m | Same sign (positive right) | R positive, L negative | The [converter of another person](https://gist.github.com/pblittle/1dcaa232b7beb1f2b6baa1ccf1ed3eba): a positive value is to the right |
| `apex` | `apex_m` | m | - | - | - |
| `descent_angle` | `descent_angle_deg` | degrees below the horizontal | The number without its sign | - | Assumption |
| `smash_factor` | `smash_factor` | - | - | - | - |
| `club_path` | `club_path_deg` | degrees | Same sign (positive in-to-out, right-handed player) | R positive, L negative (assumption: in-to-out goes to the right) | An [article of Rapsodo](https://rapsodo.com/blogs/golf/understanding-club-path-and-attack-angle-for-your-golf-launch-monitor): positive is in-to-out |
| `attack_angle` | `attack_angle_deg` | degrees | Same sign (positive up) | - | The same article, and a [second article](https://rapsodo.com/blogs/golf/mlm2pro-vs-foresight-gcquad-clubdata): a downward strike is negative |
| `shot_type` | `shot_type` | Text, no change | - | - | - |

The factors: 1 mph = 0.44704 m/s, 1 m/s = 3.6 km/h, 1 yd = 0.9144 m, 1 ft = 0.3048 m.

The articles of Rapsodo explain the words. They do not prove how the screen shows the number. [The vision frames](vision-frames.md), section 10.3, compare the frame of the device with the frames of FlopShot. The keys that are in section 12.5 have the definitions of that section. The other keys are only in the reference data.

#### 5.10.7 Example

The values are invented. They are not from a device. The user typed three values.

```json
{
 "format": "flopshot-reference",
 "format_version": 1,
 "reading": "values",
 "source": "manual",
 "entry_utc": "2026-12-27T15:04:05.123456Z",
 "device": {"model": "Rapsodo MLM2PRO", "serial": null, "app_version": null, "firmware_version": null},
 "ball": "rpt",
 "match": null,
 "values": {
  "ball_speed": {"value": 100.0, "unit": "mph", "kind": "measured"},
  "launch_direction": {"value": 1.5, "unit": "deg", "side": "R", "kind": "measured"},
  "carry": {"value": 140.0, "unit": "yd", "kind": "calculated"}
 },
 "history": [
  {
   "utc": "2026-12-27T15:04:05.123456Z",
   "source": "manual",
   "old": null,
   "new": {
    "reading": "values",
    "source": "manual",
    "entry_utc": "2026-12-27T15:04:05.123456Z",
    "device": {"model": "Rapsodo MLM2PRO", "serial": null, "app_version": null, "firmware_version": null},
    "ball": "rpt",
    "match": null,
    "values": {
     "ball_speed": {"value": 100.0, "unit": "mph", "kind": "measured"},
     "launch_direction": {"value": 1.5, "unit": "deg", "side": "R", "kind": "measured"},
     "carry": {"value": 140.0, "unit": "yd", "kind": "calculated"}
    }
   }
  }
 ]
}
```

The conversion of these values gives `ball_speed_mps` 44.704, `hla_deg` 1.5 and `carry_m` 128.016.

## 6. Files of a session

### 6.1 session.json

The app writes this file at the start of the session. It writes it again at the end of the session and when the user changes the session data.

While a session is open, the app keeps a lock on the file `session.lock` in the session folder. A second app cannot open the same session: it tells the user that the session is in use. The system removes the lock when the app stops. The file stays in the folder. A reader ignores it.

The app can open a session again, for example after a restart of the app. It then sets `end_utc` to `null` and adds a `session_start` event with `"resume": true`. The next record number follows the highest number in `records`, `.partial` folders included. At the end, the app writes `end_utc` and `counts` again.

**A session with no end** (issue #428). After a crash of the app or a power failure, `end_utc` is `null` and no app has the lock. The start-session window finds these sessions in the data root ([capture app design](capture-app-design.md), section 10.2). The app completes their `.partial` records (section 3), and then the user can:

- **Continue the session.** The app opens it again, as above. `session_id`, `name`, `start_utc`, `computer`, `app` and `controller` stay those of the first start. `app` in each new record is the version of the app that wrote the record. `cameras` keeps the data of a camera that does not connect again. `counts` at the end has all the records of the session. If the controller restarted while the app was off, `boot` of the next records increases (section 5.1), but `counts.restarts` counts only the restarts that the app saw while it ran. The app does not continue a synthetic session. It also refuses a session that has an end, and then changes no file of it.
- **End the session.** `end_utc` is the latest time of the session, not the present time: the latest of `start_utc`, the `utc` of the events and the `created_utc` of each complete record. A record counts also if its `record` event is not there. The events with `"recovered": true` and the `error` events of a refused rename (`stays .partial`) do not count, because a later start of the app wrote them. The `session_end` event has the same time and the field `"recovered": true`.
- **Do nothing.** `end_utc` stays `null`. The app does not end a session without an action of the user.

| Field | Type | Meaning |
| --- | --- | --- |
| `format` | text | `"flopshot-session"` |
| `format_version` | number | `1` |
| `session_id` | text | A random UUID |
| `name` | text | The session name |
| `start_utc`, `end_utc` | time | Start and end. `end_utc` is `null` while the session is open. If the app stops without an end, `end_utc` stays `null`. If the app opens the session again, `end_utc` is `null` again. |
| `computer` | text | The computer name |
| `app` | object | `version`, `commit`, as in `shot.json` (section 5.1) |
| `controller` | object | The first `hello` record of the session, without change. The `controller` events give the `hello` records after a restart. |
| `cameras` | object | `a` and `b`: the identification (`name`, `path`, `serial`). Optional: `settings`, the camera settings (as `settings.cameras` in `shot.json`). The app writes them at the first connection of the camera, and again after the first frame. When the user changes a camera control on the page `Settings` (or the core adjusts a short or automatic camera exposure for the flash sequence), the app writes them again with the new values (each change is also a `settings` event). For a camera that is not connected, the app writes the requested values, and the settings of the camera after its next connection. After a change of the rotation during the session (section 6.2), the app writes them again: they are the values of now, not the values of all the records. The settings of each shot are in `shot.json`. |
| `players` | list | The player names of the session |
| `notes` | object | `location`, `light`, `setup`, `text`: text from the user. Optional: `ball`, the ball type at the start of the session (a value of `ball` of `labels.json`, section 5.2). |
| `counts` | object | `shots`, `missed`, `pass`, `fail`, `false_trigger`, `bad_capture`, `restarts`. The app updates them at the end of the session. They are a copy for a quick view. The records are the correct data: a label change after the session does not change the counts. |
| `synthetic` | object | Optional. The synthetic mark: a program calculated the images and the data of this session from known shot data (section 13). Only a synthetic session has this field. `generator` (text, the program, for example `"flopshot-synth"`), `version` (text, the version of the program), `seed` (number, the seed of the random values). Optional: `set` (text, the name of the shot set of the session, task V2-T4; for a set of a profile that is not `default`, the name has `-<profile>` at the end, for example `chips-study`: [vision plan](vision-plan.md), section 4.8.1). The benchmark (task V2-T5) groups the records by `set`. Without `set`, it uses `name`. A session without this field, or with a value that is not an object, is a session of real shots. |
| `settings` | object | Optional. The settings of the app for the session. `arm_time_s`: the arm time of the strobe in seconds, 10 to 600 (capture app design, section 9). The app writes it at the start of the session and when the user changes it. If the app opens the session again, it uses the value in the file and does not write it again. If the field is not there, the arm time was 300 s. `tee_watch`: the settings of the tee watcher (the table below). The app writes it when the user changes these settings, and in a session with the kept settings of the app, after the check of a zone was good (capture app design, section 7.3). A kept zone without a good check is not in the file. If the field is not there, the tee watcher is off. `tee_watch_camera_delay_ms` and `tee_watch_camera_delay_source`: the camera delay of the watch frames and its source (below). `mode` and `reference`: the mode of the session and the settings of the reference data (below). |
| `calibration_id` | text | Optional. The camera calibration of the session (section 6.6, issue #76): the identifier of the active camera calibration of the calibration store. The app writes it when at least one camera reported its rotation and the calibration applies to it ([camera calibration](calibration.md), section 10.1), and after each session calibration (the camera calibration that it used). A session without it has no camera calibration. |
| `calibration_ids` | list of text | Optional. Each `calibration_id` that the session used, in order |
| `session_calibration_ids` | list of text | Optional. The `session_calibration_id` of each session calibration of the session, in order (section 6.5) |
| `session_calibrations` | list of objects | Optional. The result of each session calibration (section 6.5): the same content as the file `calibrations\<session_calibration_id>.json`. The analysis uses the files; it uses this list only when the files are not there. |
| `session_calibration_state` | object | Optional. The state "session calibration" of the core ([calibration fixture specification](calibration-fixture-spec.md), section 14.6): `active` (true or false) and `utc` (the time of the last change). While `active` is true the ball gate stays closed. When the app opens the session again, it starts in this state if `active` is true (the fixture can still be on the mat). A value that is not valid (not an object, or `active` not true or false) also starts the state, with a warning: when in doubt the gate stays closed. No field: the state is not active. |

The synthetic mark (task V2-T2, issue #70):

    "synthetic": {"generator": "flopshot-synth", "version": "0.1.0", "seed": 7}

A played session (task V2-T7, issue #131): the app recorded the shots that the simulated controller played from a synthetic session (`--sim --play`, [capture app design](capture-app-design.md), section 14). The images and the data come from the synthetic session, thus the new session is synthetic too. Its mark is the mark of the source session (`generator`, `version`, `seed`, `set`) with one more object `played`:

    "synthetic": {"generator": "flopshot-synth", "version": "0.1.0", "seed": 7, "set": "chips",
                  "played": {"player": "flopshot-sim", "version": "0.1.0",
                             "session_id": "5c9e7239-...", "name": "chips-0.60m"}}

| Field of `played` | Type | Meaning |
| --- | --- | --- |
| `player` | text | The program that played the session: `"flopshot-sim"` (the simulated controller) |
| `version` | text | The version of the app that recorded the session |
| `session_id` | text | The `session_id` of the source session |
| `name` | text | The name of the source session |

The rules of the synthetic mark apply to a played session. The benchmark groups a played session with its source when they have the same `set`.

- The tools that count records of more than one session (the statistics, the report, the shot browser) do not count the records of a synthetic session together with real records. The shot browser shows the mark `[synthetic]` next to the name of the session. It does not select a synthetic session first. The data set export gives the mark of each record ([data set export](dataset-export.md)).
- The app does not use the data of a synthetic session for a real session, for example the camera delay of the tee watcher (below).
- A reader that does not know the field ignores it (section 3). It then reads a synthetic session as a session of real shots. The files are correct for that reader.
- When the app writes `session.json` again, it keeps the field (section 3).

The object `settings.tee_watch` (issues #53 and #54):

    "tee_watch": {"enabled": true, "zones": {"a": {"cx": 640.0, "cy": 520.0, "r": 60.0}},
                  "ball_r_min_px": 6.0, "ball_r_max_px": 60.0, "still_s": 1.0, "still_px": 2.0,
                  "stale_s": 0.5, "lit": true, "flash_min_delta": 8.0,
                  "ball_r_ref_px": {"a": 21.5}, "image_sizes": {"a": [1280, 800]},
                  "rotations": {"a": 180}}

| Field | Type | Meaning |
| --- | --- | --- |
| `enabled` | true or false | The tee watcher is on for the session. Default: `false`. |
| `zones` | object | `a` and `b` (optional): the tee zone on the image of the camera, a circle in pixels (`cx`, `cy`: the centre, origin top left; `r`: the radius). A camera without a zone does not take part. |
| `ball_r_min_px`, `ball_r_max_px` | number | The range of the radius of the ball image, in pixels |
| `still_s` | number | The ball must be still for this time (seconds) before the app opens the ball gate. The owner value is 1 s. The range is 0.5 s to 3 s: the app uses the nearest limit for a value outside the range, and tells the user. |
| `still_px` | number | "Still": the ball stays within this distance (pixels) |
| `stale_s` | number | A camera with a zone and no frame for this time makes the status "stale" |
| `lit` | true or false | `true`: the controller gives a watch flash on every second watch frame |
| `flash_min_delta` | number | The mean difference (8-bit grey levels) in the zone between a lit frame and the unlit frame before it that shows the strobe light |
| `ball_r_ref_px` | object | `a` and `b` (optional): the radius of the ball image (pixels) that the page `Tee zones` measured when the user saved the zone. The detector then accepts only a ball of approximately this size. Empty: the range `ball_r_min_px` to `ball_r_max_px` applies. |
| `image_sizes` | object | `a` and `b` (optional): the image size `[width, height]` (pixels) of the camera when the user saved its zone. A frame of another size does not agree with the zone. |
| `rotations` | object | `a` and `b` (optional): the rotation (`0` or `180` degrees, section 5.4) of the camera when the user saved its zone. When the camera now turns its frames by another angle, the zone is at the wrong place in the image: the app does not use the zone and tells the user to set it again on the page `Tee zones`. The file keeps the zone. The analysis does the same for each record: it uses a zone only for the records with this rotation (`settings.cameras.<x>.rotation` of `shot.json`). A zone without a rotation (a file of an older app) is used without this check. When the rotation of its camera changes during the session, the app writes the rotation from before the change for this zone. |

A field that is not there, or that has a value that is not correct, gets its default value. The app tells the user about a value that is not correct when it opens the session. A file of the first version of the tee watcher has no `ball_r_ref_px` and no `image_sizes`: the app reads them as empty. A file of an app before the camera rotation has no `rotations`: the app reads it as empty.

The object `settings.tee_watch_camera_delay_ms` (optional): the camera delay of each camera (the frame time minus the camera trigger, in milliseconds: the median `frame_delay_ms` of the recent shot records, or the delay that the app found from the watch flashes). The app writes it when the value changes by 0.5 ms or more. The core uses it to find the index of the watch frames (capture app design, section 7.3).

The object `settings.tee_watch_camera_delay_source` (optional): the source of the delay of each camera. `mode`: the camera mode (always `"trigger"`). `camera`: the identity of the camera (its serial number, else its USB path, else its name), or `null` if not known.

    "tee_watch_camera_delay_ms": {"a": 30.2, "b": 34.1},
    "tee_watch_camera_delay_source": {"a": {"mode": "trigger", "camera": "SN0001"},
                                      "b": {"mode": "trigger", "camera": "SN0002"}}

The app writes the delay only in a trigger-mode session with the tee watcher on, and not with the simulated controller. A session uses a delay of the same session or of the newest earlier session in the same data root, but only for the same camera in trigger mode (`mode` and `camera` agree). The app does not examine synthetic sessions for a delay. A delay without a source is not used in another session. When a camera connects again during the session, the app does not use the delay of the file for that camera.

The value `settings.mode` (optional, issue #138): the mode of the session, `"capture"` (capture mode) or `"opengolfsim"` (OpenGolfSim mode). The capture app design, section 10.3, gives the modes. If the field is not there, or if its value is not one of the two values, the mode is `"capture"`. The app tells the user about a value that is not correct. A session of an app before the modes has no `mode`: it can contain shots that went to OpenGolfSim. When the app continues a session with no end, it uses `settings.mode` and `settings.reference` of the file and does not change them.

The object `settings.reference` (optional, issue #138): the settings of the reference data (section 5.10).

    "mode": "capture",
    "reference": {"device": {"model": "Rapsodo MLM2PRO", "serial": null, "app_version": null,
                             "firmware_version": null},
                  "ball": "rpt",
                  "position": {"behind_ball_m": 2.3, "offset_right_m": 0.0},
                  "units": {"speed": "mph", "distance": "yd", "apex": "yd"},
                  "fields": ["ball_speed", "launch_angle", "launch_direction", "carry"],
                  "auto_open": false}

| Field | Type | Meaning | Default |
| --- | --- | --- | --- |
| `device` | object | The reference device: `model`, `serial`, `app_version`, `firmware_version` (text, or `null` if not known). Each entry of reference data gets a copy. | `model` `"Rapsodo MLM2PRO"`, the others `null` |
| `ball` | text | The ball type as the device needs it (section 5.10.1), for example `"rpt"`. Each entry of reference data gets a copy. | `null` (not known) |
| `position` | object | The position of the device. `behind_ball_m`: the distance behind the ball in metres, 0 or more. `offset_right_m`: the distance from the target line in metres, positive to the right, seen from behind the ball. | `null` for each (not known) |
| `units` | object | The unit that the user types: `speed` (`"mph"`, `"km/h"` or `"m/s"`), `distance` (`"yd"` or `"m"`), `apex` (`"yd"`, `"ft"` or `"m"`) | `"mph"`, `"yd"`, `"yd"` |
| `fields` | list of text | The field keys of section 5.10.3 that the user types, in the sequence of the screen of the device | All the fields, in the sequence of section 5.10.3 |
| `auto_open` | true or false | The app opens the reference panel after each record in capture mode | `false` |

A field that is not there, or that has a value that is not correct, gets its default value. The app tells the user about a value that is not correct. A field key in `fields` that is not known, or that is there two times, is left out; the other keys stay. An empty text in `device` is the same as `null`. The app keeps the unknown fields of these objects when it writes the file. It also keeps a unit (text) and a field key that it does not know (section 10): when the app writes the settings and the user did not change that unit or the list `fields`, the file gets the stored unit and the stored list again. When the user changes that unit or the list, the new value replaces the stored value. Other values that are not correct are not kept: the next write replaces them.

If `settings` of `session.json` is not an object, the app uses the defaults for the mode and for the reference data, and tells the problem. The next write of the mode or of these settings replaces it with an object.

The app writes the mode and these settings at the start of a new session and when the user changes them (issue #140, `flopshot.storage.reference`).

### 6.2 events.jsonl

One JSON object on each line. The app adds lines. It does not change or remove lines.

Each object has `utc` (time) and `type` (text). The other fields depend on the type.

| `type` | When |
| --- | --- |
| `session_start`, `session_end` | Start and end of the session. When the app opens the session again, it adds a `session_start` event with the field `resume` (`true`). The field `recovered` (`true`) of `session_end` tells that the user ended the session after a crash (section 6.1). Its `utc` can then be earlier than that of the events before it. |
| `settings` | The user changed a controller setting or a camera setting, or the core adjusted a camera exposure for the flash sequence. Also the change of the mode of the session (section 6.1). Fields: `target` (`"controller"`, `"camera_a"`, `"camera_b"`, or `"app"` for the mode), `name` (`"mode"` for the mode), `old`, `new` (when switching auto exposure off, `name` can also be `"exposure_auto"`). For the rotation of a camera that changed during the session: `name` `"rotation"`, `old` and `new` in degrees (`old` is `null` if the rotation was not known: the camera did not connect before), and the additional field `from_record` (number): the first record number that can have the new rotation. The settings of the record itself are the correct value. A change to the same value gives no event. |
| `state` | A `state` record from the controller (armed, not armed). Field `record`: the record. |
| `fault` | A `fault` record from the controller. Field `record`: the record. |
| `record` | The app completed a record. Fields: `record`, `kind`, `verdict`. `verdict` is `null` for a missed-shot record. The field `recovered` (`true`) tells that the app completed a `.partial` folder when the start-session window looked for the sessions with no end, or when it opened or ended the session (section 3). If the app stopped between the rename of the record folder and this event, the event is not there: the record folder is the correct data. |
| `report` | The user pushed a report key. Fields: `record`, `report`. The field `source` (`"auto"`) tells that the app made the report (the tee watcher, section 5.8). |
| `orphan_frame` | A camera frame with no shot. Fields: `camera`, `file`. |
| `controller` | The link connected, disconnected, or found a restart. Fields: `event` (`"connect"`, `"disconnect"`, `"restart"`), `boot` (the restart count), `hello` (the `hello` record, or `null`). A `"disconnect"` also has the optional fields `reason` (text: why the connection ended; for a serial port that had an error, the text of that error), `false_reads_in_sequence` and `false_reads_total` (the false read errors of the serial port: the errors one after the other immediately before the end of the connection, and all of them since the start of the app; the error that ended the connection is not in the counts; `null` for a link that is not a serial port). |
| `error` | An error. Fields: `source`, `text`. The source `"storage"` is the storage writer: a record or a file that it could not write, a problem in the data of a record (section 3), or a rename that Windows refused. Its texts give the name of a file or a folder, not the full path: a path can show the name of the user (issue #483). |
| `calibration` | The app completed a calibration record (section 6.5). Fields: `calibration_number`, `status`. The field `recovered` (`true`) as for `record`. |
| `opengolfsim_send` | One attempt to send a shot to OpenGolfSim ended (issue #425). Fields: the table below. |
| `trigger_blocked` | The controller blocked triggers because the ball gate was closed (issue #559). It is not certain that there was a hit. Fields: `since_utc`, `until_utc` (the triggers came between these times), `count`, `source` (`"manual"`, `"radar"`, `"mic"`, or `null`: radar or microphone, not known), `reason`, `reasons` (list of texts), `arm_state`. [Capture app design](capture-app-design.md), section 7.3, gives the meaning and the values. |
| `watch_frames_dropped` | The app did not write watch frames of the tee watcher, because their `watch` start record was lost (issue #585). One event for each time span without a start record in which the app dropped frames; it comes some seconds after the end of the span, or at the end of the session. If the app stops by a crash, the event of the last span is not there. Fields: `count` (object: the number of dropped frames of camera `a` and of camera `b`), `first_utc` and `last_utc` (the times of the first and of the last dropped frame). The first frames of the span are in `orphans` (section 6.4). |

The fields of `opengolfsim_send`. The app writes one event for each attempt, also for an attempt that sent nothing. [OpenGolfSim shot output](opengolfsim-output.md), section 12.1, tells when. The code that reads these events is `flopshot.output.sendlog`.

| Field | Type | Meaning |
| --- | --- | --- |
| `record` | number or `null` | The record number. `null` for the test shot. |
| `outcome` | text | `"sent"`: the shot line went out and OpenGolfSim did not refuse it. `"not_sent"`: each other outcome. |
| `kind` | text | The kind of the outcome. `"sent"`; `"refused"` (OpenGolfSim refused the shot); `"failed"` (a fault during or after the write, or an answer that is not understood: the shot is possibly in OpenGolfSim); `"not_sent"` (for example no connection); `"closed"` (the output closed before the send); `"dropped"` (the queue was full); `"refused_by_rule"` (the gate or the rule of the values refused the record: no shot was given to the output). |
| `attempt` | number | The number of the attempt for this record, from 1. |
| `again` | boolean | `true` if the user sent the shot again (`attempt` is 2 or more). |
| `reason` | text | Why the shot was not sent. Empty for `"sent"`. |
| `answer` | text | The answer of OpenGolfSim to a sent shot, at most 200 characters. Empty if it gave no answer. |
| `notes` | list of texts | The notes of the shot, for example about an estimated value. |
| `values` | object or `null` | The values for OpenGolfSim, in its units (below). `null` if no shot was made from the record. |
| `unit` | text | The value of `unit` in the message to OpenGolfSim: `"imperial"`. |
| `file` | text or `null` | The analysis result file that gave the values (`"analysis.json"`). `null` for the test shot, and if the values do not come from a file. |
| `origin` | text | `"live"`: the output of the app. |
| `host`, `port` | text, number | The address of OpenGolfSim. |
| `played` | boolean | `true` if the session has the synthetic mark (section 6.1). |

The keys of `values` are the keys of the message to OpenGolfSim: `ballSpeed` (mph), `verticalLaunchAngle` (degrees), `horizontalLaunchAngle` (degrees), `spinSpeed` (RPM) and `spinAxis` (degrees).

### 6.3 link.log

All lines that the app received from the controller and all lines that it sent to the controller in the session, also the console text.

Each line of the file has three parts, separated by a tab character:

1. The computer time (UTC).
2. The direction: `<` for a line that the app received, `>` for a line that the app sent.
3. The line, as in section 3 (without the line end, without the empty lines).

The app writes each line to the disk immediately (flush). Thus the file is complete up to the last line if the app stops.

The simulated controller (issue #25) can send a `link.log` file again. Thus a session can be replayed for tests.

### 6.4 orphans

Camera frames that the app could not match to a shot, for example the frames of a shot whose records were lost. The watch frames of the tee watcher are usually not here. Exception: when their `watch` start record was lost, some of them are here, because the app cannot tell the first ones from the frame of a shot. These are the first 2 frames of each camera (more if a record came late or if the firmware skipped frames), or the first 20 of each camera for each link loss if no record came in the 5 s after them. The app drops the later watch frames, and the event `watch_frames_dropped` (section 6.2) tells their number and their times ([capture app design](capture-app-design.md), section 7.3, item 8). The name is `<utc>_<camera>.png` (or `.jpg`), where `<utc>` is the time of arrival, with the characters `:` and `.` of the time changed to `-`. The capital letters `T` and `Z` of the time stay. Example: `2026-12-20T19-30-05-123456Z_a.png`.

If a file with that name exists (two frames of one camera with the same time), the app adds `_2`, `_3` and so on: `2026-12-20T19-30-05-123456Z_a_2.png`. It does not overwrite a file.

The picture of an orphan file is always upright: a JPEG frame with a turn to do is decoded, turned and written as PNG.

The app writes the file as `<name>.tmp`, then renames it. If a stop leaves a `.tmp` file, the app does not remove it: it can contain the only copy of the frame.

The `orphan_frame` event tells about each file.

### 6.5 Calibration records

**Status: implemented (tasks V3-T5 and V3-T10, issues #79 and #133).** The storage package writes the calibration records; the app writes one for each session calibration, and the result of the fixture solver (below, "The result").

- **The calibration frames are the frames of the command `calframes 8`** ([controller link](controller-link.md), section 11; [calibration fixture specification](calibration-fixture-spec.md), section 14.6). The session calibration needs firmware 0.8.0 or later and the two cameras in stream mode (issue #527). For each calibration frame, the record has the brightest stream frame of each camera in the time of its flashes.
  - `trigger_us` of each frame is the controller time of its camera trigger (`camera_us` of the `calframe` record), and `trigger_utc` is the same time in UTC. `flash_us` has the times of all the calibration flashes of the sequence (empty if they did not occur); the picture has the light of only some of them. `frame_utc` is the time of arrival of the stream frame, and `file_rotation`, `frame_time_utc` and `frame_time_source` are as in section 5.4. `frame_delay_ms` is the time from the camera trigger to that frame; the camera did not use that trigger. `level` is the mean grey level of the picture. A camera with no lit stream frame has the status `"missing"` for that frame, with the times of the controller and the cause in `error`. If the `calframe` record of a frame did not come, the frame has the status `"missing"` and no times.
  - `link.txt` has the `cal` and `calframe` lines of the command, and the `watch` and `state` lines from 1 s before the start of the session calibration to the end of the frames. It also has the last `watch` `start` line before them.
  - `settings.controller` has all the controller settings of the session at that time. The calibration flashes have the settings `cal_flash_count`, `cal_flash_width_us` and `cal_flash_period_us`.
  - `status` is `"ok"` if each camera has 8 good pictures. It is `"partial"` if there is one good picture or more, but there was a problem: a camera has fewer than 8 pictures, or the app did not solve them (for example fewer than 4 of a camera, after a `stop`, or if the camera calibration does not apply to their image size). It is `"failed"` if there is no good picture, for example because the controller refused the command. `error` tells the reason. The app writes the record in each of these cases. It writes no record for a session calibration that it refused before the start of the state "session calibration".
- **Records of an older app.** Before issue #527, the app used the lit watch frames of the tee watcher with firmware before 0.8.0, and before issue #79 with each firmware. The next three items apply to these records. Records of `calframes` from cameras in trigger mode have one image for each camera trigger and no `level`.
- **The frame times.** `frame_utc` of each frame is the time of the watch frame (the computer clock, as `frame_utc` of a watch frame, section 5.8). `trigger_utc` and `trigger_us` are `null` and `flash_us` is empty: the app does not know the trigger and the flash times of a watch frame. A calibration record from frames that a program gave (the tests, the tools) also has `frame_utc` `null`.
- **`link.txt`** has the controller lines of the watch flashes: the last `watch` `start` line before the frames (it has the watch flash settings of the run: `flash_div`, `width_us`, `period_us`) and the `watch` and `state` lines from 1 s before the first frame to the start of the session calibration.
- **`settings.controller`** has all the controller settings of the session at that time (with the watch settings). An older firmware has no settings of calibration flashes.

The user must have the tee watch on and the strobe armed.

A calibration record keeps the frames of one session calibration and the data that the fixture solver needs ([vision plan](vision-plan.md), section 4.4, step 4). Thus a later program can run the fixture solver again on the same frames, and examine the aim, the level, the distance and the scale check of the session. This is the smallest data for that purpose. The watch frames of the tee watcher stay not stored (section 5.8, [capture app design](capture-app-design.md), section 7.3).

Folder (section 4):

    <session folder>\
        calibrations\
            0001_calibration\              one session calibration
                calibration.json             the record (fields below); the app writes it last
                cam_a_0.png, cam_b_0.png     the calibration frames, one file for each frame
                cam_a_1.png, cam_b_1.png     ...
                fixture.json                 a copy of the fixture definition that the app used
                link.txt                     the controller lines of the calibration frames
            0002_calibration.partial\       a calibration record that is not complete: ignore it
            sc-2026-12-20-1.json            the result of the fixture solver for 0001 (below, "The result")
            sc-2026-12-20-1_ref_a.png       the reference image of camera A for the movement check
            sc-2026-12-20-1_ref_b.png       the reference image of camera B

Rules:

- **Name.** `<number>_calibration`. `<number>` has 4 digits, starts at 0001 in each session and increases by 1 for each session calibration. It is the sequence number of the calibration record (issue #133), the field `calibration_number` of `calibration.json`. It is a different sequence from the record numbers of `records\`. A session can have more than one calibration record (for example a new session calibration after a movement, task V3-T7). The app does not use a number again, also if a folder stays `.partial`.
- **The rules of section 3 apply:** the app does not delete a calibration record; it writes the files one time; it writes into a `.partial` folder and renames it when all files are complete; it writes `calibration.json` last; it completes the `.partial` folders with a valid `calibration.json` when it opens or ends the session.
- **A refused rename.** If Windows refuses the rename of the folder, the calibration record has the same state as a shot record (section 3): its files are complete on the disk, the folder stays `.partial`, and the app keeps it in the list and tries the rename again. This is not a failed write: the app shows a warning, and an `error` event with the source `"storage"` tells the refused rename. The event `calibration` (below) comes only after the rename.
- **A calibration that fails is kept.** The app writes the calibration record when the frames are complete, also if the fixture solver then fails or the user cancels. The result of the fixture solver tells the failure, not the absence of the record.
- **The images** have the format of section 5.4 (PNG 8 bits grey, or the JPEG data without change, possibly with a `file_rotation`) and the names `cam_<camera>_<frame>.<extension>`. `<frame>` is the index of the calibration frame in the record, from 0. Each calibration frame is one flash sequence of the command `calframes` (issue #132), or a lit watch frame in the records of an older app (the status above).
- **`link.txt`** has the controller lines of the calibration frames (the records of the command `calframes`, issue #132), with the rules of section 3. In the records of an older app it can have the watch lines (the status above).
- **`fixture.json`** is a copy, without change, of the fixture definition data that the app gave to the fixture solver ([calibration fixture specification](calibration-fixture-spec.md), section 13). The user can measure the printed part again and change the definition later. The copy keeps the definition of this calibration.
- **The camera calibration is not copied in this design.** The record keeps only its identifier `calibration_id`. Open point for Vision 3 (tasks V3-T2 and V3-T10): copy the file of the camera calibration into the record, as `fixture.json`, if the app can replace or delete that file later. Section 6.6 gives the file (task V3-T1, issue #75).
- **The identifier.** When the app starts a session calibration, it makes its `session_calibration_id` ([vision design](vision-design.md), section 6.6) and writes it into `calibration.json`. The form is `sc-<date>-<number>`: `<date>` is the UTC date (`YYYY-MM-DD`) of the start, and `<number>` is the `calibration_number` of the record (without the leading zeros). For example `sc-2026-12-20-1` for the folder `0001_calibration`. The core takes the number before the record is written, and does not use a number again in the session: two session calibrations of a session never have the same identifier. The result of the fixture solver and `session_calibration_id` of each analysis result (section 12) use the same value. Thus the identifier of a result gives its calibration record, and the folder number gives the identifier.
- **The result.** The calibration record does not contain the result of the fixture solver. The app writes the result into the file `calibrations\<session_calibration_id>.json` (fields below), and the same object into the list `session_calibrations` of `session.json` (section 6.1). Then it sets `calibration_id` of `session.json` and adds the identifiers to `calibration_ids` and `session_calibration_ids`. A later run of the fixture solver does not change the calibration record or the result file of the app. It can add a result file to the folder with the rule of section 3 (a new file with a temporary name, then a rename).
- **The reference images.** For a result that is not `"fail"`, the app writes the image of the fixture-free background of each camera that the movement check uses: `<session_calibration_id>_ref_a.png` and `_ref_b.png` (PNG 8 bits grey, the size of the frames).
- **No fixture definition.** If the calibration store has no fixture definition (section 6.6), the session calibration fails as each other fail (owner decision of 13 December 2026): the app writes the calibration record, with `fixture_id` empty and without `fixture.json`, and the result with the status `"fail"` and the reason `no_fixture_definition` ([calibration fixture specification](calibration-fixture-spec.md), section 14.3). A warning names the path of the missing file. A fixture file that is not valid is an error of the file: the app writes no record.

Fields of the result file `calibrations\<session_calibration_id>.json` (one JSON object, UTF-8; the fields of the [calibration fixture specification](calibration-fixture-spec.md), section 14.5):

| Field | Type | Meaning |
| --- | --- | --- |
| `format` | text | `"flopshot-session-calibration"` |
| `version` | number | `1`. The version of this object. Note: the name is `version`, not `format_version`. |
| `session_calibration_id`, `calibration_id`, `fixture_id`, `created_utc`, `level_reference` | | As in `calibration.json` |
| `calibration_number` | number | The number of the calibration record |
| `status` | text | `"ok"`, `"warning"` or `"fail"` |
| `reasons` | list of text | The reason codes (section 14.3 of the specification) |
| `R_unit_fixture`, `t_unit_fixture`, `t_unit_cam_b` | arrays | The position of the fixture and of camera B ([vision design](vision-design.md), section 6.6) |
| `distance_m`, `distance_sigma_m` | number | The distance of the fixture and its standard deviation |
| `aim_sigma_deg`, `level_sigma_deg`, `pointing_sigma_deg` | number | The standard deviations of the aim, the level and the pointing |
| `scale_error_ratio`, `scale_error_ratio_sigma` | number | The scale check. `scale_error_ratio_sigma` is `null` if not known. |
| `solver_version` | text | The version of the fixture solver |
| `ball_diameter_m` | object | The measured diameter of each ball (`B1` to `B4`), from the fixture definition. `null` for a ball that was not measured. |
| `centre_sigma_px`, `epipolar_rms_px`, `fit_rms_px`, `ball_residual_max_m` | number | The quality numbers of the solution |
| `frames_used` | object | `a` and `b`: the number of frames that the solver used |
| `balls` | list | One object for each ball and camera: `name`, `camera`, `x`, `y`, `r` (pixels: the ball in the frames of that camera, as the solver found it) and `n_frames` (the frames of that camera that the solver used) |
| `reference_geometry` | object | The record of the reference images of the movement check ([vision design](vision-design.md), section 6.8): for each camera with a reference image, `rotation` (`0` or `180`: the rotation that the camera reported when the session calibration was done; no value: 0), `width_px` and `height_px` (the size of the reference image). `{}` for a result without reference images. An older result without the field: the movement check uses the rotation 0 and the size of the reference image. |

A number that is not finite (a result with the status `"fail"`) is `null`. The app does not write the full `FixtureSolveResult` of the specification, section 14.5: the fields `reference_images` (the images are files, above) and `matched_balls` (the field `balls` has their values) are not in the file.

`movement.json` in a record folder (task V3-T7): when the session has a session calibration that did not fail and its reference images, the app checks each shot and missed-shot record for a movement of the unit and adds this file to the record folder after the record (section 3: a program can add a file to a complete record). Fields: `movement` (`"not_moved"`, `"moved"`, `"not_known"` or `"not_run"`), `session_calibration_id`, and the values of the check: `shift_px_by_cam`, `matched_patches_by_cam`, `textured_patches_by_cam`, `reasons` (a list of text: why the comparison was not done or not complete, for example `rotation_mismatch_a`, `size_mismatch_b` or `calibration_size_mismatch_a`; [vision design](vision-design.md), section 6.8) and `region_by_cam` (for each compared camera, `"geometry"` or `"fixed"`: the source of the background region); or `reason` `"latched"` when an earlier check of the session found a movement. The check compares the rotation of each camera in the record (`settings.cameras.<x>.rotation`, section 5.4) and the size of its first frame with `reference_geometry` of the result: a difference gives `"not_known"`, never `"moved"`. The analysis uses the file (section 12). The core gives a shot record to the live analysis only after the movement check of the record is settled: the file is written, or no file comes for this record. The wait has a time limit; a file that comes later is still written, and the live result can have `"not_run"` ([capture app design](capture-app-design.md), section 16.1; issue #411). When the app opens a session again, it reads the newest result of the session, its reference images and `reference_geometry`, and the check continues with them. A check that ends after a newer session calibration (it used the earlier reference) is dropped: the record gets no `movement.json`, and the analysis has `"not_run"` for it. A repeated solve (below) is the exception: it has the same reference images, thus a check that was open during the solve stays valid, its `movement.json` has the new `session_calibration_id`, and a movement that was found stays.

A repeated solve (issue #411, owner decision of 25 December 2026): when a new camera calibration becomes the calibration of the session and a session calibration applies, the app solves the session calibration again from the frames in memory ([capture app design](capture-app-design.md), section 16.1). The repeated solve takes the next calibration number and writes a result `<session_calibration_id>.json` with its reference images and an entry in `session.json`, but no second calibration record: the folder `<number>_calibration.partial` of that number stays empty (the app counts the numbers from the folder names, thus the folder must stay). The result has the optional object `solved_again`: `reason` (`"camera_calibration_changed"`), `session_calibration_id` (the result that it replaces), `calibration_id` (the camera calibration of that result), `new_calibration_id` and `frames_calibration_number` (the calibration record that has the frames and `fixture.json`). Thus the rule "the number of a result gives its calibration record" has this exception: for a result with `solved_again`, a reader uses `frames_calibration_number`.

Fields of `calibration.json`:

| Field | Type | Meaning |
| --- | --- | --- |
| `format` | text | `"flopshot-calibration"` |
| `format_version` | number | `1` |
| `calibration_number` | number | The sequence number (the number of the folder) |
| `session_calibration_id` | text | The identifier of this session calibration (rule "The identifier" above) |
| `session_id` | text | The `session_id` of the session |
| `start_utc` | time | When the app started the session calibration |
| `created_utc` | time | When the app completed the record, as in `shot.json` (section 5.1) |
| `app` | object | `version`, `commit`, as in `shot.json` |
| `controller` | object | The `hello` record of the controller at that time (firmware version and protocol version), or `null` |
| `clock` | object | The relation of the controller clock and the computer clock, as in `shot.json` (section 5.3), or `null` if the app had none |
| `calibration_id` | text or `null` | The identifier of the camera calibration that the app had for the session (task V3-T2, issue #76; the file and the form of the identifier: section 6.6), the same name as in the [vision design](vision-design.md), section 6.6, and in the analysis result. The fixture solver uses it. `null` if none. |
| `fixture_id` | text | The `fixture_id` of the fixture definition, as in `fixture.json` |
| `level_reference` | text or `null` | The answer of the user about the spirit level of the fixture (issue #79): `"mat"` (the mat was not made level) or `"spirit_level_adjusted"` (the user made the mat level with the spirit level). The same values as `level_reference` of the [vision design](vision-design.md), section 6.6. The app asks the question before the calibration frames. `null`: no answer. |
| `cameras` | object | `a` and `b`, with the fields of section 5.4: `status`, `device`, `frames`, `error`. Each object in `frames` has the fields of section 5.4: `frame`, `status`, `file`, `width`, `height`, `encoding`, `trigger_us`, `trigger_utc`, `flash_us`, `frame_utc`, `frame_delay_ms`, `error`, and `level` (issue #527). `flash_us` gives the times of the calibration flashes of the sequence. |
| `settings` | object | `controller`: the flash settings that the controller used for the calibration frames (for example the number of flashes, the flash width and the time between the flashes: `cal_flash_count`, `cal_flash_width_us` and `cal_flash_period_us`, firmware 0.8.0 or later). `cameras`: the camera settings (`exposure`, `gain` and the other controls), as `settings.cameras` of `shot.json` (section 5.4). These include `rotation` (`0` or `180`) of each camera: the calibration frames are turned images, as the images of a shot record (section 5.4). A fixture solver result is valid only for frames with the same rotation; a later program compares `rotation` of the calibration record with `rotation` of the shot records. |
| `status` | text | `"ok"` (all the calibration frames are there), `"partial"` (some frames are missing, or the app did not solve the frames) or `"failed"` (no frame that the app can use). The status above gives the rules for the frames of `calframes`. |
| `error` | text or `null` | The reason, if `status` is not `"ok"` |

`calibration.json` gives the times of the flashes and of the frames, the flash settings and the exposure. Thus a later program can examine the light of each frame against the settings (for example the brightness of the fixture balls against requirement FX-1, [calibration fixture specification](calibration-fixture-spec.md), section 5.4).

Event: when the app completes a calibration record, it adds the event `calibration` to `events.jsonl` (section 6.2), with the fields `calibration_number` and `status`. The field `recovered` (`true`) tells that the app completed a `.partial` folder when it opened or ended the session, as for the event `record` (section 3).

A reader of an older program: the folder `calibrations` is a new optional folder of the session. A reader that does not know it reads only `records` and `orphans` (section 4) and ignores the folder. The reader of the storage package lists only `records\`; the storage package uses the folder `calibrations` only to write the calibration records, to complete the `.partial` folders and to find the next `calibration_number`. Thus the records and the counts of `session.json` (section 6.1) do not change. The data set export ([data set export](dataset-export.md)) copies only record folders: an exported data set has no calibration records. It also ignores the event type `calibration` (the counts use only the types of section 6.2). A calibration record of a synthetic session has no truth file in this design: the generator gives the truth of the fixture through its Python interface only (section 13.1). Open point for task V3-T8 (issue #82): a truth file for a synthetic calibration record. A session without the folder `calibrations` has no calibration record: a session of an older app, or a session without a session calibration. A reader must accept it. No change of `format_version` (section 10).

### 6.6 Camera calibration file

**Status: implemented by the camera calibration tool (task V3-T1, issue #75, [camera calibration](calibration.md)).** The file is not in a session folder. The command `flopshot-calibrate` writes it into the folder of the calibration pictures, or to the path that the user gives. The calibration store of the app keeps a copy of each calibration that is not refused, as `<calibration_id>.json`, and `active.json` names the active calibration ([camera calibration](calibration.md), section 10.1). Task V3-T2 (issue #76) adds `calibration_id` to the sessions (section 6.1) and the records (sections 5.1 and 8).

The place of the calibration store: the folder `calibrations` in the data root of the app (the folder of the session folders, section 4): `<data root>\calibrations\`. The store also keeps the fixture definition of the user, `fixture.json` ([calibration fixture specification](calibration-fixture-spec.md), section 13.1). The user selects it on the page `Session calibration` ("Select fixture file..."); the app checks it and copies it into the store. The app does not use the example definition of the program: without `fixture.json` the session calibration gives `no_fixture_definition` (section 6.5).

One file keeps one camera calibration: `camera_calibration_<calibration_id>.json`, one JSON object, UTF-8. The file name has the identifier: a second calculation of the same pictures with another result writes another file and does not replace the first file. A calculation that gives the same content gives the same identifier, thus the same name and the same content. It has its own `format_version`. The program writes it with a temporary name, then a rename (section 3). It does not change the content of a file after it wrote it.

The identifier: `calibration_id` is `"cam-"` and the first 16 hexadecimal digits (in lower case) of the SHA-256 of the canonical JSON text of the file without the field `calibration_id`. The canonical text has the keys sorted, no spaces, ASCII characters only (`\uXXXX` for the others) and `null` for the numbers that are not finite. The numbers are written as Python 3 `json.dumps` writes them (`repr` of the float: the shortest text that gives the same value). Thus `-0.0` and `0.0` are different texts, and `0` and `0.0` are different texts. A reader in another language must use the same rule for the numbers to calculate the identifier again, or it must trust the stored identifier. A reader calculates the identifier again and refuses a file where it does not agree: the file was changed. Thus the identifier also tells the content: two files with the same identifier have the same calibration.

Fields:

| Field | Type | Meaning |
| --- | --- | --- |
| `calibration_id` | text | The identifier (above), for example `"cam-b54f608b4428cf85"` |
| `format` | text | `"flopshot-camera-calibration"` |
| `format_version` | number | `1` |
| `tool` | object | `name` (`"flopshot-calibrate"`) and `version` of the tool |
| `created_utc` | time | When the tool calculated the calibration |
| `status` | text | `"ok"`, `"warning"` or `"refused"`. The analysis does not use a refused calibration. |
| `reasons` | list | The reasons of the status. Each: `level` (`"refuse"` or `"warning"`), `code`, `text` (plain words), `picture` and `camera` (or `null`). |
| `optics` | object | `state`: `"final"` (infrared filters installed and focus locked) or `"provisional"`; `note`: a text |
| `rotation` | object | `a` and `b`: the rotation of the camera layer of the pictures (section 5.4). The value is `0` or `180`; a reader refuses a file with another value. The calibration is valid only for frames with the same rotation. |
| `devices` | object | Optional (issue #422). `a` and `b`: the identity of the camera at the pictures, or `null` if it is not known. An identity has `kind` (`"usb-serial"`: `value` is the USB serial number; `"usb-path"`: the camera has no serial number and `value` is its path), `value` and `name` (only for the reader, not compared). The values come from the same source as `cameras.<x>.device` (section 5.4). A file from before this field does not have it: a reader accepts the file with a warning. |
| `board` | object | The board: `kind` (`"charuco"`), `cols`, `rows`, `square_m`, `marker_m`, `dictionary`, `legacy`, `margin_m` |
| `distortion_model` | text | `"radial3"` (k1, k2, p1, p2, k3) or `"radial2"` (k3 = 0) |
| `cameras` | object | `a` and `b`: `fx_px`, `fy_px`, `cx_px`, `cy_px`, `dist` (5 values: k1, k2, p1, p2, k3), `width_px`, `height_px` (the values of `CameraModel`, [vision design](vision-design.md), section 6.5); the quality numbers `rms_px`, `max_px`, `rms_inner_px`, `rms_outer_px`, `sigma` (standard deviations of the lens values), `views`, `corners`, `coverage` (corners in each cell of a grid over the image, top row first), `coverage_fraction` |
| `stereo` | object or `null` | The position of camera B: `R_unit_cam_b` (3 x 3), `t_unit_cam_b` (m), as in the [vision design](vision-design.md), section 6.5; `baseline_m`, `toe_deg`, `pitch_deg`, `roll_deg`; `rms_px`, `epipolar_rms_px`, `epipolar_max_px`, `pairs`, `corners`, `sigma` (`baseline_mm`, `t_x_mm`, `t_y_mm`, `t_z_mm`, `rotation_deg`). `null` when the pictures give no position of camera B. |
| `budget_sigma` | object or `null` | One standard deviation of the effect of the calibration on a nominal shot: `speed_pct`, `vla_deg`, `hla_deg` ([camera calibration](calibration.md), section 7) |
| `baseline_check` | object or `null` | `mechanical_m`, `calibrated_m`, `difference_mm`, `relative` |
| `pictures` | list | One object for each picture of each camera: `name`, `camera`, `corners`, `rejected` (`null`, a code of the detection, `"excluded"` or `"copy"`: a picture with the same view as an earlier picture is not used), `rms_px`, `distance_m`, `tilt_deg`, `tilt_x_deg`, `tilt_y_deg`, `sharpness` |
| `settings` | object | The limits and options of the calculation |
| `capture` | object | Information on the pictures, for example `camera_mode` and `camera_settings`. `board_shape`: the measured bend of the board (`bend_mm`, `bend_sigma_mm`, `sag_x_mm`, `sag_y_mm`, `twist_mm`, and the effect of the bend on the shot values `effect_speed_pct`, `effect_vla_deg`, `effect_hla_deg`; since issue #679 also `print_rms_mm`, `print_max_mm`, `print_max_row`, `print_max_col` and `corner_offsets_mm`; [calibration](calibration.md), sections 6.2 and 6.4). `wrong_corners` (issue #679): `count`, `corners` and `pictures` ([calibration](calibration.md), section 2.2). |

`active.json` of the calibration store: one JSON object with one field, `calibration_id` (text): the identifier of the active camera calibration, never a path. The file of that identifier must be in the store. A reader refuses a value that is not an identifier (the form above, nothing more).

A program that uses the calibration for frames compares `rotation` and `width_px`, `height_px` with the rotation (section 5.4) and the size of the frames, and does not use the calibration when they are different. It also compares `devices` with the cameras: the rules are in [camera calibration](calibration.md), section 10.1.

## 7. Club names

| Name | Club |
| --- | --- |
| `DR` | Driver |
| `3W`, `5W`, `7W` | Fairway woods |
| `2H` to `6H` | Hybrids |
| `2i` to `9i` | Irons |
| `PW`, `GW`, `SW`, `LW` | Wedges |
| `PT` | Putter |

The synthetic sessions use the names of the table. The first list of the app has a different spelling for some clubs: `Dr`, `3w`, `5w`, `4h`, `4i` to `9i`, `PW`, `GW`, `SW`, `LW` and `Putter`. The app writes the name as it is in its list. Thus a reader must accept the two spellings, and it must compare the names without the difference of upper case and lower case.

The user can add names in the settings.

## 8. Missed-shot records

The user reports a missed shot when the controller did not see a shot. The app gets the last 10 s of data from the controller (controller link, section 7.6).

| File | Contents | Can change |
| --- | --- | --- |
| `missed.json` | The record (fields below) | No |
| `labels.json` | As in section 5.2 | Yes |
| `radar.npy` | The radar data of the dump. The same format as section 5.5. Approximately 3.8 MB for 10 s. | No |
| `detector.npy` | The detector values: 32-bit floating point (`<f4`), one value for each 5 ms block. If the file is missing or damaged: as in section 5.5. | No |
| `link.txt` | The controller lines of the dump, without change. With controller protocol version 3 or later, this includes the `dump_gated` record: the triggers that the ball gate blocked in the window. | No |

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
| `calibration_id` | text | Optional. As in `shot.json` (section 5.1) |

A missed-shot record can also get the file `movement.json` (section 6.5) and the file `reference.json` (section 5.10).

## 9. Disk space

Estimates. Nobody measured them, except the stream window.

| Item | Size |
| --- | --- |
| One image (PNG, 1280 x 800, mostly dark) | 0.2 MB to 1 MB |
| Radar data of one shot (150 ms) | 0.06 MB |
| One shot record | 0.5 MB to 2 MB |
| One shot record with a stream window (section 5.7), JPEG files of the camera reader: approximately 33 frames for each camera | 1.3 MB to 3.2 MB (calculated, see below) |
| The same with PNG files (DirectShow) | 4 MB to 21 MB (calculated from a measurement, see below) |
| One missed-shot record | Approximately 8 MB (radar data and `link.txt`) |
| One calibration record (section 6.5) | 0.2 MB to 1 MB for each image: two images for each calibration frame. The app takes 8 calibration frames. |
| 10 000 shots | 5 GB to 20 GB |

The JPEG file of a dark frame of the bench cameras has approximately 21 kB, and that of a lit frame up to 50 kB (30 December 2026). The value for the PNG files is a measurement of 27 December 2026 with two cameras of 25 frames (1280 x 800), the lit frames from the bench test and synthetic dark frames: 3 MB with dark frames without noise, 16 MB with noise of 0.8 grey levels. Nobody measured it with real dark frames. The window had 200 ms then. The table has these values for the 33 frames of the window of 270 ms (issue #625). The JPEG records of the bench with 25 frames for each camera had approximately 1.9 MB (58 records, 30 December 2026); with 33 frames, approximately 2.3 MB. The frames use the same PNG compression as the other images (level 1, lossless). 10 000 such shots need 40 GB to 210 GB, and 13 GB to 32 GB with JPEG files.

The app warns when the free space is less than 10 GB. It does not arm the strobe when the free space is less than 2 GB, and it disarms after the current record if the free space goes below 2 GB while the strobe is armed.

These limits use the unit that Windows Explorer shows as GB: 1 GB = 1024 x 1024 x 1024 bytes (GiB). Thus the limits agree with the free space that the user sees.

## 10. Changes to the format

- A new optional field does not change `format_version`. Readers ignore fields that they do not know.
- A new value of a text field that has a list of values (for example `ball` of `labels.json`) does not change `format_version` if an old reader can read and keep the value as text. A reader keeps a value that it does not know: it shows it as text and writes it again without a change. A reader does not change the value to a known value.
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
| 1 | 2026-12 | New optional files in the record folder: the image label file `annotations.json` (section 5.9, issue #66) and the analysis results `analysis.json` and `analysis_<n>.json` (section 12, issue #65). Changed rules: a program can add a file to a complete record, and `annotations.json` can change (section 3). No change of `format_version` (section 10). |
| 1 | 2026-12 | Synthetic sessions (issue #70). New optional field: `synthetic` in `session.json` (section 6.1). New optional file in the record folder: `truth.json` (section 13), with its own `format_version`. The tee watcher does not take a camera delay from a synthetic session (section 6.1). No change of `format_version` (section 10). |
| 1 | 2026-12 | Played sessions (issue #131). New optional object `played` in the synthetic mark of `session.json` (section 6.1). `truth.json` of a played record: moved times and the object `played` (section 13.5). No change of `format_version` (section 10) or of the `format_version` of `truth.json`. |
| 1 | 2026-12 | Controller protocol version 4 (firmware 0.6.0, issue #162). Clarifications, no change of the data: `controller_record` can have the fields `mic_blank_us` and `mic_blanked` (section 5.1); `tee` and `link.txt` apply to protocol version 3 or later (sections 5.1 and 8). The check `impact_time` adds a sentence to its text when `mic_blank_us` is not `null`. Its result does not change. No change of `format_version` (section 10). |
| 1 | 2026-12 | Club head model with a contact phase (issue #166). `truth.json`: `times.impact_us` has a value for a shot with a contact phase, else `null` (section 13.2); the new field `in_contact` of each flash (section 13.2); `at_rest` means "the flash ends before the impact" (before: "before the launch"; the same for a shot without a contact phase, because then the impact is at the launch); new fields of the object `club` and `separation_us` with the moved times of a played record (sections 13.4 and 13.5). No change of `format_version` (section 10) or of the `format_version` of `truth.json`: a reader of version 1 can read each file, the old meaning of `at_rest` applies without change to all the records without the club head, and only synthetic records with the club head have a contact phase (a reader that knows `in_contact` can tell these flashes apart). |
| 1 | 2026-12 | Calibration records, designed, not implemented (issues #168 and #133). New optional folder `calibrations` in the session folder with one folder `<number>_calibration` for each session calibration: `calibration.json`, the calibration frames, `fixture.json` and `link.txt` (section 6.5). New event type `calibration` (section 6.2). A reader that does not know the folder reads the session as before. No change of `format_version` (section 10). |
| 1 | 2026-12 | A halt (`stop`, `disarm`, fault, end of the arm time) during a played shot (issue #167). `truth.json` of a played record: the new optional object `played.halt` (section 13.5). A played shot with a halt before its first flash has no `truth.json` (sections 13.1 and 13.5). No change of `format_version` (section 10) or of the `format_version` of `truth.json`. |
| 1 | 2026-12 | The 0C45:636D cameras (issue #26). New optional fields of the camera settings (`settings.cameras.<x>` of `shot.json` and `cameras.<x>.settings` of `session.json`): `rotation`, `usb_id`, `stream_focus`, `focus_meaning_source` (section 5.4). The images of a camera with `rotation` 180 are turned by 180 degrees. Description of the DirectShow conversion (section 5.4). A record without `rotation` has rotation 0. New optional field `rotations` in `settings.tee_watch` (section 6.1). The camera settings of the calibration record design include `rotation` (section 6.5). No change of `format_version` (section 10). |
| 1 | 2026-12 | The camera calibration file (issue #75): new section 6.6, `camera_calibration_<calibration_id>.json` with its own `format_version` and the form of `calibration_id`. The sessions and the records do not change. No change of `format_version` (section 10). |
| 1 | 2026-12 | Session calibration, implemented (issues #76, #79, #133; pull request #202). The calibration records of section 6.5 are written; their frames are the lit watch frames (no calibration flashes yet, issue #132): the frame times, `link.txt` and `settings.controller` as section 6.5 tells. New optional files in `calibrations\`: the result `<session_calibration_id>.json` (with its own `version`) and the reference images `<session_calibration_id>_ref_a.png`, `_ref_b.png`. The form `sc-<date>-<number>` of `session_calibration_id`. New optional file `movement.json` in a record folder (section 6.5). New optional fields: `calibration_id`, `calibration_ids`, `session_calibration_ids`, `session_calibrations` and `session_calibration_state` in `session.json` (section 6.1); `calibration_id` in `shot.json` and `missed.json` (sections 5.1 and 8). The place of the calibration store and of the fixture definition (section 6.6). No change of `format_version` (section 10). |
| 1 | 2026-12 | Join step of pull request #202. New optional field `reference_geometry` of the session calibration result; new optional fields `reasons` and `region_by_cam` of `movement.json` (section 6.5). Without a fixture definition the app writes a calibration record and a failed result (`no_fixture_definition`, section 6.5). A value of `session_calibration_state` that is not valid starts the state (section 6.1). A movement check of an earlier reference writes no `movement.json` (section 6.5). No change of `format_version` (section 10). |
| 1 | 2026-12 | Live analysis with the stored calibrations (issue #411). New optional object `solved_again` of the session calibration result, for a session calibration that the app solved again after a new camera calibration; such a result has no calibration record of its own (section 6.5). The order of `movement.json` and the live analysis (section 6.5). No change of `format_version` (section 10). |
| 1 | 2026-12 | Clarification, no change of the data (issue #252): the check of the fields refuses a `"measured"` ball speed, VLA or HLA of a result from one camera for `analysis_version` 0.4.0 or later; for an older version it refuses only the HLA, as before (section 12.8). No change of `format_version` (section 10) or of the `format_version` of the analysis result. |
| 1 | 2026-12 | Marked balls (issue #135). New values `"marked"` and `"radar-marked"` of `ball` in `labels.json` (section 5.2) and of the optional `notes.ball` in `session.json` (section 6.1). The rule for a new value of a field with a list of values (section 10). No change of `format_version` (section 10): an app before this change reads the new values as text and keeps them on the disk, but its shot browser shows a wrong ball type for such a record: the value of the record that it showed before (or `-`). |
| 1 | 2026-12 | The record of a send to OpenGolfSim (issue #425). New event type `opengolfsim_send` (section 6.2). The command `flopshot-opengolfsim-send` skips the shots that have this event with the outcome `"sent"` (section 12.9). A session without these events stays correct, and a reader that does not know the type ignores the event. No change of `format_version` (section 10). |
| 1 | 2026-12 | Calibration frames of the command `calframes` (issue #79; firmware 0.8.0, protocol version 6, issue #132). No new field: with this firmware, `trigger_us`, `trigger_utc` and `flash_us` of the frames of a calibration record get values, `link.txt` has the `cal` and `calframe` lines, and `settings.controller` has the settings of the calibration flashes (section 6.5). With older firmware, the frames stay the lit watch frames, as before. No change of `format_version` (section 10). |
| 1 | 2026-12 | Reference data (issue #138). New optional file in the record folder of a shot and of a missed shot: `reference.json` (section 5.10), with its own `format_version`. It can change (section 3). New optional fields: `settings.mode` and `settings.reference` in `session.json` (section 6.1). No change of `format_version` (section 10). |
| 1 | 2026-12 | Sessions with no end (issue #428). New optional field `recovered` of the event `session_end` (section 6.2). The app completes the `.partial` records of such a session when the start-session window looks for these sessions; the user continues or ends the session (section 6.1). No change of `format_version` (section 10). |
| 2 | 2026-12 | Stream window (issue #512). Only `shot.json`, and only if a camera has a stream window: the new object `stream` of `cameras.<x>`, and the new fields `open_us`, `close_us`, `ball_flashes`, `club_flashes`, `level` and `light` of its frames (section 5.7). `trigger_us`, `trigger_utc` and `frame_delay_ms` of these frames are `null`. The version increases because an old reader would take the first frame, which is dark, as the frame of the shot. All other records and files stay at version 1. A reader of version 2 reads version 1. |
| 1 | 2026-12 | Session calibration in stream mode (issue #527). Only `calibration.json`: the new optional field `level` of a frame. The picture is the brightest stream frame of the flash sequence, and the session calibration has no lit watch frames any more (section 6.5). No change of `format_version` (section 10). |
| 1 | 2026-12 | Watch flashes in stream mode (issue #527). No new field: `tee.lit` and `settings.tee_watch.lit` can be `true` with cameras in stream mode, and the controller setting `camera_sync` of a shot is `delay` there. No change of `format_version`. |
| 1 | 2026-12 | The rotation of a camera can change during a session (issue #556). New optional field `from_record` of the event `settings` with the `name` `"rotation"` (section 6.2). The records of one session can have two rotations (section 5.4); `cameras.<x>.settings` of `session.json` has the value of now (section 6.1). No change of `format_version` (section 10): each record has its rotation in `settings.cameras`, as before. |
| 1 | 2026-12 | The cause of a lost controller link (issue #545). New optional fields of the `controller` event `"disconnect"`: `reason`, `false_reads_in_sequence` and `false_reads_total` (section 6.2). No change of `format_version` (section 10). |
| 2 | 2026-12 | Flash times without shutter edges (issue #533). New value `"flashes"` of `shutter.source` and new optional fields `shutter.phase_window_us` and `shutter.reason` of a stream window (section 5.7). No change of `format_version` (section 10): an old reader uses the flash lists of the frames as before. |
| 1 | 2026-12 | Blocked triggers (issue #559). New event type `trigger_blocked` (section 6.2). A reader that does not know the type ignores the event. No change of `format_version` (section 10). |
| 1 | 2026-12 | Dropped watch frames (issue #585). New event type `watch_frames_dropped` (section 6.2). Clarification: some watch frames can be in `orphans` (section 6.4). A reader that does not know the type ignores the event. No change of `format_version` (section 10). |
| 3 | 2026-12 | The frames of the camera reader (issue #603). A camera in stream mode gives its JPEG data without change, also with a rotation of 180: the new optional field `file_rotation` of a frame tells the turn that a reader does (section 5.4). `format_version` of `shot.json` is 3 only if a frame has a `file_rotation` that is not 0, and that of `calibration.json` is then 2: an old reader would show the picture upside down. Without such a frame the versions are as before. A reader of version 3 reads the versions 1 and 2, and a file without the field has no turn to do. |
| 2 | 2026-12 | The times and the flash lists of the camera reader (issue #603). New optional fields `frame_time_utc` and `frame_time_source` of a frame (sections 5.4 and 6.5); `frame_utc` stays the time of arrival. New value `"frame_clock"` of `shutter.source`, `frame_delay_source` and `frames_missing_period_source`, and new values `"border_flash"` and `"frame_times"` of `shutter.reason` (section 5.7). `level` of a JPEG frame comes from a picture of 1/8 of the size. No change of `format_version` (section 10): an old reader uses the flash lists of the frames as before. |
| 1 | 2026-12 | The flight fit of the ball (issue #627). Only `analysis.json`: the new optional object `ball_path` and the new flags `ball_bounced` and `ball_images_disagree` (section 12.6). With `ball_bounced`, `radar_ball_difference` is `null` (section 12.7). No change of `format_version` (section 10): a file without `ball_path` stays valid. |
| 1 | 2026-12 | The club speed from the images and the radar (issue #627). Only `analysis.json`: the new optional object `club_speed_sources` and the new value `"fusion"` of `method`; `shot.club_speed_mps` can have the methods `"fusion"` and `"radar"` (sections 12.4, 12.5 and 12.7). `radar_club_difference` compares the two inputs. No change of `format_version` (section 10). |
| 1 | 2027-01 | The attack angle, the height at the impact and the contact class of the club (issue #689). Only `analysis.json`: the new optional object `club` and the new values `"curve"` and `"last_interval"` of `method` (sections 12.3, 12.4 and 12.7). `shot` does not change. No change of `format_version` (section 10): a file without `club` stays valid. |

## 12. Analysis result (`analysis.json`)

The analysis (package `flopshot.analysis`) calculates the shot data of one shot record. This section gives the files that it adds to the record folder.
Issue #65 is the record of this section.

**Status: draft.** The benchmark (task V2-T5) writes these files, with the origin `"benchmark"`, into synthetic sessions. The replay tool `flopshot-analyse` (task V4-T6) writes them with the origin `"replay"`. The live analysis in the app (task V5-T1, issue #90, `flopshot.core.analysis`) writes `analysis.json` with the origin `"live"`. The example session has one example file (section 12.11). The values of the examples are invented: no analysis program made them.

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

The module `flopshot.storage.results` does steps 1 to 3 (`write_analysis_file`). The live analysis, the replay tool and the benchmark use it.

Who can write:

- In a session that an app has open, only the live analysis of that app writes.
- The replay tool takes the session lock (section 6.1) while it writes. It does not write into a session that an app has open.
- The benchmark (task V2-T5) writes only into synthetic sessions or into copies of sessions. It takes the session lock as the replay tool does.
- A program that does an older version of the analysis, for example to compare two versions, writes its results outside the record folder.

Which file to read:

| Purpose | File |
| --- | --- |
| The result that the OpenGolfSim output used | `analysis.json` with `origin` `"live"` (section 12.9). The events `opengolfsim_send` of `events.jsonl` (section 6.2) tell which shots the app sent, when, and with which values. The command `flopshot-opengolfsim-send` keeps no record of its own sends: no file tells which result it sent, or when. |
| The best shot data of the record | The analysis result with the highest `analysis_version` (compared as version numbers), then the highest `run` (`flopshot.storage.results.best_result`; a file whose `analysis_version` is not a version number does not count) |
| A comparison of the runs | All analysis result files, in the sequence of `run` |

If the best file cannot be used, the next file of the same sequence counts (the highest `analysis_version`, then the highest `run`):

- A file does not count if the reader cannot read it (damaged, or not the format), if it has a later `format_version`, or if its `analysis_version` is not a version number. A reader that cannot read the `format_version` of a file thus uses the best result of the files that it can read. It tells the user that a newer result exists.
- Each reader adds its own check. The index: the program can make the shot data (section 12.10). The comparison report: the full check of the fields. The command `flopshot-opengolfsim-send`: the rule of the values gives no error. A file that does not pass the check of the reader does not count for that reader. This check also finds a number that the reader cannot use, for example a whole number that is too large for a 64-bit float. Such a number in a field that the reader does not use has no effect on that reader.
- A result with `result` `"failed"`, or a result that the OpenGolfSim output refuses, is a file that can be used: it counts. An older result does not go in its place.
- The reader tells the user the name of each file that does not count and the reason.

One function has this rule: `flopshot.storage.results.best_result`. The index, the export, the comparison report and `flopshot-opengolfsim-send` use it. Thus one record gives the same result in each of them. The only differences come from the checks of the readers. For example, if the best file does not agree with the format, the report uses the next file and its note tells it, and the index shows the best file.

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
| `app` | object | `version` (text), `commit` (text or `null`), as in `shot.json` (section 5.1) |
| `analysis_version` | text | The version of the package `flopshot.analysis`, in the form `MAJOR.MINOR.PATCH`. It increases when a change of a step can change a result. |
| `settings_version` | text | The version of the settings of the analysis: the thresholds and the limits (vision design) |
| `detector` | text | The name of the detector that found the ball images, for example `"classic"` for the first detector (task V4-T1) |
| `detector_version` | text | The version of that detector |
| `calibration_id` | text | The identifier of the camera calibration that the analysis used. `null` if the analysis had no camera calibration. Section 6.6 gives the calibration file and the form of the identifier (task V3-T1, #75). |
| `session_calibration_id` | text | The identifier of the session calibration that applies to this record. `null` if no session calibration applies. The vision design gives the rule: the last session calibration of the session before the record. A session calibration after the record does not apply. Section 6.5 gives the calibration record and the form of the identifier (`sc-<date>-<number>`). |
| `level_reference` | text | A copy from the session calibration that applies: `"mat"` (the fixture was on the mat as it is) or `"spirit_level_adjusted"` (the user made the mat level with the spirit level of the fixture). `null` if not known, or if no session calibration applies. |
| `pointing_sigma_deg` | number | A copy from the session calibration that applies: the standard uncertainty of the direction in which the user pointed the fixture, in degrees. `null` if no session calibration applies. It is an offset that is the same for all the shots of the session. The uncertainty of `hla_deg` does not include it. |
| `result` | text | `"ok"`, `"partial"` or `"failed"` (refer to the list below) |
| `error` | text | Why the result is `"failed"`, in words. `null` if the result is not `"failed"`. |
| `cameras_used` | list | The cameras that gave ball positions to the result: `["a", "b"]`, `["a"]`, `["b"]` or `[]` |
| `cameras` | object | `a` and `b`: what the analysis found in each camera (section 12.6) |
| `times` | object | The times that the analysis used and calculated (section 12.6) |
| `ball_at_rest` | object | The ball before the impact (section 12.6) |
| `ball_path` | object | Optional (issue #627): the path of the flight fit and its ball images, or why it gave no path (section 12.6). A file of an earlier analysis does not have it. |
| `shot` | object | The shot data: one value object for each shot data key (sections 12.4 and 12.5) |
| `radar` | object | The values from the side radar, apart from the values from the images (section 12.7) |
| `comparison` | object | The differences between the images and the radar (section 12.7) |
| `club_speed_sources` | object | Optional (issue #627): the speeds of the images and of the radar that gave `shot.club_speed_mps`, and the rule (section 12.7). A file of an earlier analysis does not have it. |
| `club` | object | Optional (issue #689): the attack angle of the club, its height at the impact and the contact class (section 12.7). A file of an earlier analysis and a file of a failed analysis do not have it. |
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

Only a measured value counts for the accuracy targets of the vision plan. A comparison report can show the estimated values apart. Issue #138 adds the reference data of a second launch monitor to each record. The report `flopshot-compare-reference` compares the analysis result with these data ([data set export](dataset-export.md), section 10). Issue #145 lets the benchmark compare them too.

The names of `method` (one list for the file and for the vision design):

| `method` | Meaning | Keys |
| --- | --- | --- |
| `"stereo"` | From the images of the two cameras | `ball_speed_mps`, `vla_deg`, `hla_deg`, `club_speed_mps`; `ball_at_rest` |
| `"radius"` | From the images of one camera. The radius of the ball image gives the distance to the camera. | `ball_speed_mps`, `vla_deg`, `hla_deg`; `ball_at_rest` |
| `"ball_depth"` | From the images of one camera. The club is at the distance of the ball before the impact. | `club_speed_mps` |
| `"pattern"` | From the pattern of a marked ball (Vision 8) | `spin_rate_rpm`, `spin_axis_deg` |
| `"model"` | From other values and a model, not from a measurement. The spin model of task V4-T8 gives the spin rate from the club of the labels, the ball speed and the vertical launch angle. A value from a model is always `"estimated"`. | `spin_rate_rpm` |
| `"radar"` | From the side radar data, with the correction for the direction of the radar | `radar.club_speed_mps`, `radar.ball_speed_mps`; `club_speed_mps` if only the radar gave a speed or if the radar is the better source of two that disagree |
| `"fusion"` | The mean of the images and the radar, each with a weight from its uncertainty (issue #627, section 12.7) | `club_speed_mps` |
| `"curve"` | From the curve through 3 club points or more, at the time of the impact (issue #689, section 12.7) | `club.attack_angle_deg`, `club.height_at_impact_mm` |
| `"last_interval"` | From the last 2 club points before the impact, without the curve: an attack angle is the angle before the impact, usually too much down (issue #689, section 12.7) | `club.attack_angle_deg`, `club.height_at_impact_mm` |

A reader that does not know a value of `method` uses the status only.

### 12.5 Shot data keys

The keys of `shot` are the shot data keys. Each key has a value object (section 12.4). Each key is always in the file. A key without a value has the status `"none"`.

| Key | Unit | Meaning | Sign |
| --- | --- | --- | --- |
| `ball_speed_mps` | m/s | Speed of the ball immediately after the impact. With the flag `ball_bounced`: immediately after the bounce on the mat; this applies also to the two launch angles and to the spin (section 12.6). | 0 or more |
| `vla_deg` | degrees | Vertical launch angle, in the target frame | Positive up |
| `hla_deg` | degrees | Horizontal launch angle, in the target frame | Positive when the ball goes to the right of the target line, seen from behind the ball |
| `club_speed_mps` | m/s | Speed of the club head immediately before the impact. Since `analysis_version` 0.20.0 from the images and the radar (`method` and section 12.7 tell the sources); before, from the images only | 0 or more |
| `spin_rate_rpm` | RPM (revolutions per minute) | The part of the spin vector that is perpendicular to the direction of the ball: the back spin and the side spin, without the spin about the direction of the ball. This is the spin speed that OpenGolfSim takes. | 0 or more |
| `spin_axis_deg` | degrees | The direction of that part of the spin vector. 0 is pure back spin. | Positive when the ball curves to the left (a hook for a right-handed player), as OpenGolfSim |

The units are SI units, with the unit in the key. RPM is the unit of the spin rate. Only the OpenGolfSim output changes a speed to miles per hour. [The vision frames](vision-frames.md), section 8.2, give the formulas and the signs. The signs in this table are a summary. If the two documents do not agree, the vision frames document applies.

For a ball of the type `"marked"` or `"radar-marked"` (`labels.ball`, section 5.2), the analysis measures the spin from the pattern of the ball (`analysis_version` 0.9.0 or later; [vision design](vision-design.md), section 8.7.1): `spin_rate_rpm` and `spin_axis_deg` have the method `"pattern"`, and the status of section 12.4 (`"measured"` or `"estimated"`; a spin axis of more than 90 degrees from back spin, a top spin, is never better than `"estimated"`; since `analysis_version` 0.10.0 the flag `saturated` does not limit this spin, and the flag `spin_few_flashes` limits it to `"estimated"` when the spin comes from the images of fewer than 3 flashes, section 12.6). A spin rate of less than 100 RPM gives no spin axis (status `"none"`). When the pattern gives no spin (for example the ball images touch, or they are saturated), and for each other ball type, `spin_rate_rpm` comes from the spin model (method `"model"`, status `"estimated"`), and `spin_axis_deg` has the status `"none"`. The format of the file does not change.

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
| `launch_us` | number | The time when the path of the ball passes the centre of the ball at rest, in controller time. `null` without a ball at rest, and when the time between the two ball images of the result is not certain (`few_ball_images`, below). |
| `impact_us` | number | The time of the impact from the images, in controller time. `null` if not known. |
| `impact_utc` | time | The same time, changed to computer time (section 5.3). `null` if not known. |
| `mic_difference_us` | number | `impact_us` minus the microphone time of the impact (`mic_us` of the controller record minus the sound delay), in microseconds. `null` if one of these times is not known. Since `analysis_version` 0.13.0 the sound delay comes from the session calibration. A comparison only: with the default settings (`settings_version` 0.11.0) the microphone changes no other value of the result ([vision design](vision-design.md), section 8.4). |
| `duration_ms` | number | The time that the analysis took to calculate the result, in milliseconds. `null` if not known. Task V5-T4 uses it for the time target. |

The flash number of `ball_path.image_checks` (below) uses the numbering of the image label file (section 5.9): the index in the list `flash_us` of the frame in `shot.json`, from 0.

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
Fields of `ball_path` (issue #627). The object is optional: it is in the file each time that the flight fit ran, with a path or with the reason why there is none. A reader accepts a file without it. No value of `shot` depends on it: it tells how good the path is.

| Field | Type | Meaning |
| --- | --- | --- |
| `status` | text | `"ok"`, `"rejected"` or `"none"`: the status of the fit |
| `reason` | text | Why the fit gave no path, or `null`: `"no_calibration"`, `"no_path"`, `"few_images"`, `"left_view"`, `"image_mismatch"`, or a reason of the earlier fit (vision design, section 8.4). A reader that does not know the word ignores it. |
| `model` | text | `"straight"`: the ball flew from the tee. `"bounce"`: the ball touched the mat, and the path is the flight after it. `null` without a path. |
| `bounce_us` | number | The time of the bounce, in controller time. `null` if the model is not `"bounce"`. |
| `image_checks` | list | One object for each ball image that the path predicts (below). Empty without a path. |

Fields of each object in `ball_path.image_checks`:

| Field | Type | Meaning |
| --- | --- | --- |
| `camera` | text | `"a"` or `"b"` |
| `frame` | number | The number of the saved frame that shows this image |
| `flash` | number | The flash number, or `null` |
| `t_us` | number | The time of the image, in controller time |
| `x`, `y`, `r` | number | The circle of the ball that the path predicts, in image coordinates (pixels) |
| `state` | text | `"agrees"`, `"off"` (the picture shows the ball at another place) or `"not_measured"` (the edge of the ball cannot be measured in the picture) |
| `distance_px` | number | The distance between the predicted edge and the edge in the picture, in pixels. `null` if not measured. |
| `used` | `true` or `false` | `true` if the image has a part in the calculation of the path |

Fields of `quality`:

| Field | Type | Meaning |
| --- | --- | --- |
| `examined` | list | The names of the quality flags that this version of the analysis examined |
| `flags` | list | One object for each quality flag that applies to this result (refer to the table below) |

A quality flag applies to the full result. Fields of each object in `flags`:

| Field | Type | Meaning |
| --- | --- | --- |
| `name` | text | The name of the quality flag |
| `keys` | list | The shot data keys that the flag affects in this result: a part of the keys of the table below (for example only `club_speed_mps` for `one_camera` when only the club points come from one camera) |
| `value` | number, text or `null` | A value that tells more, for example the number of positions of the fit. The vision design gives the `value` of each flag. |
| `text` | text | The flag in words, for the user |

How to read the flags:

- A flag in `flags` applies to the result.
- A flag in `examined` that is not in `flags` does not apply.
- A flag that is not in `examined` was not examined. Its condition is not known.
- A reader that does not know a name shows its `text`.

The names of the quality flags are in the table below, in the sequence of the vision design (section 10.1): `examined` and `flags` use this sequence. The vision design gives the rule of each flag, its limit of the status and its factor of the confidence. The column `keys` gives the keys that a flag can have in the file. If the two documents do not agree, the vision design applies.

| Name | `keys` |
| --- | --- |
| `ball_not_found` | `ball_speed_mps`, `vla_deg`, `hla_deg`, `club_speed_mps`, `spin_rate_rpm`, `spin_axis_deg` |
| `one_camera` | `ball_speed_mps`, `vla_deg`, `hla_deg` (the ball positions of one camera); `club_speed_mps` (the club points of one camera) |
| `no_camera_calibration` | `ball_speed_mps`, `vla_deg`, `hla_deg`, `club_speed_mps` |
| `few_ball_images` | `ball_speed_mps`, `vla_deg`, `hla_deg`, `spin_rate_rpm`, `spin_axis_deg`; also `club_speed_mps` when the time between the two ball images is not certain (issue #415, see below) |
| `club_overlap` | All six keys |
| `saturated` | `ball_speed_mps`, `vla_deg`, `hla_deg`; also `spin_rate_rpm`, `spin_axis_deg` when the spin is not measured from a marked ball (a spin of the method `pattern` has not these two keys, `analysis_version` 0.10.0 or later, issue #307) |
| `fit_rejected` | `ball_speed_mps`, `vla_deg`, `hla_deg`, `spin_rate_rpm`, `spin_axis_deg` |
| `no_session_calibration` | `vla_deg`, `hla_deg`, `spin_axis_deg` |
| `unit_moved` | `vla_deg`, `hla_deg`, `spin_axis_deg` |
| `movement_not_known` | `vla_deg`, `hla_deg`, `spin_axis_deg` |
| `calibration_scale_warning` | `ball_speed_mps`, `club_speed_mps` |
| `radar_disagrees` | The key that disagrees: `ball_speed_mps` or `club_speed_mps`. For a ball speed from only two ball positions also `spin_rate_rpm` and `spin_axis_deg`, and `club_speed_mps` if there is a club speed (see below) |
| `level_not_confirmed` | `vla_deg`, `hla_deg`, `spin_axis_deg` |
| `mic_disagrees` | `ball_speed_mps` |
| `calibration_scale_not_known` | `ball_speed_mps`, `club_speed_mps` |
| `club_not_found` | `club_speed_mps` |
| `spin_few_flashes` | `spin_rate_rpm`, `spin_axis_deg` |
| `flash_not_exposed` | `ball_speed_mps`, `vla_deg`, `hla_deg` |
| `ball_bounced` | `ball_speed_mps`, `vla_deg`, `hla_deg`, `spin_rate_rpm`, `spin_axis_deg` |
| `ball_images_disagree` | `ball_speed_mps`, `vla_deg`, `hla_deg` |
| `ball_left_picture` | `ball_speed_mps`, `vla_deg`, `hla_deg` |

The three names from `mic_disagrees` to `club_not_found` are additions of task V4-T5 (issue #87). `spin_few_flashes` is an addition of issue #307 (`analysis_version` 0.10.0): an older analysis did not examine it. `flash_not_exposed` is an addition of issue #515 (`analysis_version` 0.15.0): a ball flash is in no saved frame of a camera in stream mode (`flashes_outside`, section 5.7), or its frame is missing or dark. It changes no status and no confidence. It is in `examined` only for a record with a stream window whose `frame_delay_source` is `"light"` in one camera or in the two cameras. The `text` of the flag and `cameras.<x>.text` have the flash numbers. **Old names.** Issue #627 (`analysis_version` 0.19.0) removed `radius_contradiction` and `launch_outside_window` (from 0.4.0) and `path_misses_rest` (from 0.18.0): the flight fit rejects such a path itself. A file of an older analysis can have them; a reader accepts them. An analysis before `analysis_version` 0.4.0 examined no flag: `examined` and `flags` are empty.

**`ball_left_picture`** (issue #683, `analysis_version` 0.22.0). At these ball flashes the ball is outside the picture of a camera. It changes no status and no confidence. It is in `examined` only if the analysis has a ball path with certain flash numbers. Before this version, these flashes were frequently in `flash_not_exposed`.

**`ball_bounced` and `ball_images_disagree`** (issue #627). Only a result of the flight fit examines them. With `ball_bounced` the ball values and a measured spin are those of the flight after the bounce, `"estimated"` at best; the spin model gives no value, and `comparison.radar_ball_difference` is `null`. The vision design gives the rules (section 8.8).

**Two ball images only** (issue #415). Their flash numbers alone give the time between them. Since `analysis_version` 0.19.0: if another time is possible, there are no ball values (`fit_rejected`, the reason `few_images` in `ball_path`). If the time is certain but the radar contradicts the ball speed, `ball_speed_mps`, `spin_rate_rpm` and `spin_axis_deg` have the status `"none"`, `club_speed_mps` is `"estimated"` at best, `times.launch_us` and `times.impact_us` are `null`, `vla_deg` and `hla_deg` keep their values, and `result` is `"partial"`. Analysis 0.11.0 to 0.18.1 kept the launch angles also in the first case, with the flag `few_ball_images`. An older analysis gave such a ball speed the status `"estimated"`.

An author that needs a new flag adds its rule to the vision design and its name and keys to this table.

### 12.7 Radar values and comparison

The object `radar` contains the values that the analysis calculated from the side radar data of the record (`radar.npy`). The comparison of the images with the radar (task V6-T4) uses them. They are apart from the values of `shot`. Since `analysis_version` 0.20.0 the radar club speed is also one of the two inputs of `shot.club_speed_mps` (see `club_speed_sources` below). The radar ball speed never goes into `shot`.

| Key | Unit | Meaning |
| --- | --- | --- |
| `club_speed_mps` | m/s | Speed of the club head immediately before the impact, from the radar |
| `ball_speed_mps` | m/s | Speed of the ball after the impact, from the radar. Since `analysis_version` 0.20.0 always `"none"` ([vision design](vision-design.md), section 8.10) |

Each key has a value object (section 12.4), with the method `"radar"`. The radar looks across the ball. Thus a radar value needs a correction for the direction of the radar. Task V6-T3 gives the method ([vision design](vision-design.md), section 8.10). A radar value has the status `"measured"` (a value that passed the gates of section 8.10) or `"none"`, and its confidence is `null`. The toy radar signal of the simulated controller gives no value: the synthetic sets have the status `"none"` for both.

Fields of `comparison`:

| Field | Type | Meaning |
| --- | --- | --- |
| `radar_ball_difference` | number | (`shot.ball_speed_mps` minus `radar.ball_speed_mps`) divided by `radar.ball_speed_mps`. `null` if one of the two values has the status `"none"`, and with the flag `ball_bounced` (issue #627). |
| `radar_club_difference` | number | The club speed of the images minus `radar.club_speed_mps`, divided by `radar.club_speed_mps`. `null` if one of the two sources has no speed, or if `shot.club_speed_mps` has the status `"none"`. With `club_speed_sources`, the speed of the images is there and not in `shot`. |

The values are ratios: 0.02 is 2 percent. The flag `radar_disagrees` uses them (vision design).

Fields of `club_speed_sources` (issue #627; the [vision design](vision-design.md), section 8.6.2, gives the rules):

| Field | Type | Meaning |
| --- | --- | --- |
| `rule` | text | `"merged"` (the mean of the two), `"images"` or `"radar"` (only this source has a speed), `"disagree"` (no mean: the speed of the better source), `"none"` |
| `images`, `radar` | object | The source: `value` and `uncertainty` (m/s, one standard deviation), `weight` (0 to 1, its part in the club speed of the shot), `method`. `null` if the source has no speed. |
| `difference` | number | The images minus the radar, divided by the radar. `null` if a source has no speed. |
| `z` | number | The same difference in combined standard uncertainties. `null` if a source has no speed. |

The object gives the sources before the limits of the status. Thus `shot.club_speed_mps` can have the status `"none"` while a source has a speed with a large uncertainty.

Fields of `club` (issue #689; the [vision design](vision-design.md), section 8.6.3, gives the rules and the limits):

| Field | Type | Meaning |
| --- | --- | --- |
| `attack_angle_deg` | value object | The angle of the movement of the club at the impact, above the horizontal plane, in degrees. Negative: the club moves down. With the method `"last_interval"` it is the angle between the last 2 club points, before the impact. It can have the status `"none"` while there is a height. |
| `height_at_impact_mm` | value object | The height of the club point above the centre of the ball at the impact, in mm. Negative: below the centre. The club point is a bright edge near the toe and the sole, not the centre of the face. `"estimated"` at best. |
| `contact` | text | `"solid"` or `"topped"`, always an estimate from the height. `null` without a height. |
| `points` | integer | The number of the club points before the impact |
| `reason` | text | Why the height, or the two values, are missing, for example `"few_club_images"`, `"no_ball_at_rest"`, `"no_impact_time"`, `"impact_before_point"` (the impact time is before the last club point), `"impact_too_late"` (the impact is too long after the last club point), `"not_at_ball"`, `"level_not_known"` or `"not_certain"`. `null` with a height. |

These values are not shot data keys: they are not in `shot`, in the data set index or in the OpenGolfSim output. Example:

```json
"club": {
  "attack_angle_deg": {"value": -3.9, "uncertainty": 3.4, "status": "estimated", "confidence": 0.6, "method": "curve"},
  "height_at_impact_mm": {"value": 8.8, "uncertainty": 4.1, "status": "estimated", "confidence": 0.6, "method": "curve"},
  "contact": "solid",
  "points": 3,
  "reason": null
}
```

### 12.8 Result from one camera only

If fewer than 2 flashes give a ball position in the two cameras, the analysis uses the method with one camera (`"radius"`). The radius of the ball image gives the distance to the camera. This distance is less accurate than a distance from two cameras.

- `cameras_used` contains one camera.
- The flag `one_camera` applies.
- The horizontal launch angle has no measured value: most of the movement for this angle is along the optical axis of the camera, thus the radius gives it with a large error. `shot.hla_deg` has the status `"estimated"` or `"none"`. If the method of the club speed is `"ball_depth"` (the club points of one camera), the club speed is `"estimated"` at best. A club speed with the method `"stereo"` is not limited by a ball fit from one camera (vision design, section 10.1, `one_camera`).
- With the flag `one_camera` for the ball (the method `radius`), the ball speed, the VLA and the HLA are never above `estimated` (owner decision of 12 December 2026; vision design, sections 10.1 and 10.3), also when the uncertainty is below the measured limit. The flag `calibration_scale_not_known` also applies to the ball speed: the calibration does not give the uncertainty of the scale of the radius method (vision design, section 8.4 step 8). Before the second correction of pull request #227, an analysis of version 0.4.0 could give the VLA of a one-camera result the status `"measured"`.
- The check of the fields (`check_analysis_object` of `flopshot.storage.results`) applies these rules to a file with one camera in `cameras_used`. It uses `analysis_version`, compared as a version number (section 12.2). In this check, a missing part of the version number is 0: `"0.4"` is 0.4.0. The rule for a newer analysis (section 12.2) does not add these parts.
  - Each version: `shot.hla_deg` does not have the status `"measured"`.
  - Version 0.4.0 or later: `shot.ball_speed_mps` and `shot.vla_deg` also do not have the status `"measured"`. Thus the `result` of such a file is not `"ok"` (section 12.3).
  - A version before 0.4.0: a `"measured"` ball speed and a `"measured"` VLA are valid (owner decision, issue #252). These versions permitted them.
  - An `analysis_version` that is not a version number: only the rule of each version applies.
  - The files of version 0.4.0, 0.5.0 or 0.6.0 that a commit of a branch from before the second correction of pull request #227 made (for example the benchmark runs of these branches) can have a `"measured"` VLA from one camera. The check refuses these files, and the comparison report (`flopshot-compare`, vision design) uses the next file of section 12.2 for a record whose best result the check refuses, or shows no result if there is no other file. A new analysis of these records gives a valid result: `flopshot-analyse` adds it when the analysis is newer (section 12.2), or with `--force` when its versions are the same (vision design, the replay tool).
- The flag `ball_not_found` does not apply when one camera has 2 or more moving ball images. A note in `cameras.<x>.text` tells why the other camera gave no position.
- The benchmark of Vision 4 does not count a result from one camera.
- What an output sends (owner decision, 12 December 2026; vision design, section 10.3): the shot with the ball speed, the vertical launch angle and the horizontal launch angle, with the status `"estimated"`. The output does not replace the horizontal launch angle with 0 and does not drop the shot.

Section 12.11 gives an example.

### 12.9 OpenGolfSim output

The OpenGolfSim output (issue #59) sends the shot data of an analysis result to OpenGolfSim. The analysis side gives these guarantees:

- The live output sends only the shot data of `analysis.json` with `origin` `"live"`. It does not send a result of the replay tool or of the benchmark. The one exception is the command `flopshot-opengolfsim-send` ([OpenGolfSim shot output](opengolfsim-output.md), section 8): the user starts it to send the results of a recorded session, also with `origin` `"replay"` or `"benchmark"`. It is not the live output. It reads the best result of section 12.2. It changes no file, except with `--analyse`: then it first writes the missing result files with the code of the replay tool (and takes the session lock, `session.lock`).
- In the app, the output gets a result only after its `analysis.json` is on the disk (section 12.1). Thus each result that the output can send is in the record folder.
- No program changes or deletes that file (section 12.2). Thus the result that went to OpenGolfSim stays.
- The file gives the value status of each value. The output decides what it sends for each status.

The record of a send is the event `opengolfsim_send` of `events.jsonl` (section 6.2): the file, the values that the output sent and the answer of OpenGolfSim. The app writes one event for each attempt of the live output. The command `flopshot-opengolfsim-send` reads these events and skips the shots that were sent, but it writes no event for its own sends. [The vision frames](vision-frames.md), section 10.1, give the relation of each shot data key to its OpenGolfSim field: the unit conversion (a speed in m/s divided by 0.44704 gives mph) and the signs.

### 12.10 Data set index

Decision: the index of the data set tools (`flopshot.dataset.index`, capture app design, section 16) reads one analysis result for each shot record: the best result of section 12.2 (`flopshot.storage.results.best_result`). Task V5-T3 (issue #92: shot data in the shot browser, the statistics and the export) added this. Before that task, the index did not read the analysis result files.

What the index keeps from the best result:

- The value, the status and the confidence of each shot data key (section 12.5).
- `result`, `run`, `origin`, `analysis_version`, `cameras_used` and `error`.
- The names of the quality flags that apply (`quality.flags`), and their texts for the shot browser.
- The name of the result file, and the names of all analysis result files of the record folder.

Rules:

- The index reads only the small files that it needs, so that it stays fast for many records (capture app design, section 16). It does not read `truth.json`.
- The cost of the shot data in the index (measured on one Linux computer with `tests/bench_dataset_index.py`, 25 000 records, one read thread; not measured on Windows): the first read takes approximately 2 times longer when each shot record has one result file (3.3 s without the result files, 5.7 s with them). The cost is one more small JSON file for each shot record (approximately 90 µs). When the index reads a session of 500 records again and no file changed, the time is approximately the same (13 ms without, 16 ms with): the index does one more `scandir` and one more `stat` for each shot record.
- One result for each record is sufficient: section 12.2 gives the best result. To find it, the index reads each analysis result file of the record one time and applies the rule of section 12.2 (`best_result`). Most records have one file.
- A record without an analysis result file is normal: it has no shot data. A missed-shot record has no result (section 12.1).
- An analysis result file that the index cannot read does not remove the record from the index, and it does not stop the read of the session. If no other file counts, the record has no shot data, and the shot browser shows the reason: the name of the file and the type of the error. The same applies to a file with a later `format_version`, to a file whose `analysis_version` is not a version number (section 12.2), and to a file whose content gives an error in the program.
- If the read of an analysis result file fails because the file is in use (for example, a different program has the file open), the index shows the record without shot data and reads the record again at the next read of the session. The error of the read decides this, not a second attempt to open the file.
- The index does not do the full check of the fields (`check_analysis_object`). A value object that it cannot read has the status `"none"` (section 12.4). A value that is too large for a 64-bit float also gives the status `"none"`, and such a confidence is shown as no confidence: the file counts. The comparison report (`flopshot-compare`) does the full check and uses no result that fails it: the next file of section 12.2 then counts.
- A result can arrive after the record: the live analysis writes `analysis.json` after the record folder is complete (section 12.1), and the replay tool adds `analysis_<n>.json` later (section 12.2). Thus the index keeps, for each shot record, the names of the analysis result files with the time, the size and the file number of each file. When the index reads a session again, it lists each shot record folder. If the list is different, it reads that record again.
- The shot browser has no column for shot data in the records table. The record tab shows the shot data of the selected record (capture app design, section 10.2).
- The statistics use the status and the value of each key, `result` and `cameras_used` (capture app design, section 16).
- The data set export puts the same fields into the manifest: the object `analysis`, and `files.analysis_json` and `files.analysis_files` ([data set export](dataset-export.md), sections 6.2 and 6.6). The mode "Manifest and copy" copies all files of a record folder without change. Thus the analysis result files are in the copy.
- **Reference data** (issue #144). For each shot record and each missed-shot record, the index also keeps the data of `reference.json` (section 5.10) without its history. A file that cannot be used does not remove the record from the index: the shot browser shows the reason. The index keeps the time, the size and the file number of `reference.json`, thus it reads the record again after a change. A file that is in use is read again at the next read of the session, as an analysis result file. The records table has the column "Reference" (capture app design, section 10.2), the export has the data ([data set export](dataset-export.md), sections 6.8 and 6.9), and a report compares it with the best analysis result (data set export, section 10). A record without the file costs one more `stat`. A record with a file of all 15 fields and two history entries costs approximately 1 ms more at the first read (measured on one Linux computer with a load, `tests/bench_dataset_index.py`).

### 12.11 Examples

The values of these examples are invented. No analysis program made them. They do not come from the images or the radar data of the example session. The unit is 0.6 m from the ball, in the range of 0.5 m to 0.7 m. The confidences obey the vision design (the limits of the uncertainty and the factors of the flags). The identifiers `cam-5f1c2e7a9b3d4c60` and `sc-2026-12-20-1` are invented. `cam-5f1c2e7a9b3d4c60` has the form of section 6.6, but no calibration file has this identifier. The example session has no session calibration record at this time.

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
  "analysis_version": "0.7.2",
  "settings_version": "0.8.0",
  "detector": "classic",
  "detector_version": "0.1.0",
  "calibration_id": "cam-5f1c2e7a9b3d4c60",
  "session_calibration_id": "sc-2026-12-20-1",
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
    "spin_rate_rpm": {"value": 7100, "uncertainty": 2130, "status": "estimated", "confidence": 0.72, "method": "model"},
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
    "examined": ["ball_not_found", "one_camera", "no_camera_calibration", "few_ball_images", "club_overlap", "saturated", "fit_rejected", "no_session_calibration", "unit_moved", "movement_not_known", "calibration_scale_warning", "radar_disagrees", "level_not_confirmed", "radius_contradiction", "launch_outside_window", "mic_disagrees", "calibration_scale_not_known", "club_not_found"],
    "flags": [
      {"name": "movement_not_known", "keys": ["vla_deg", "hla_deg", "spin_axis_deg"], "value": "not_known", "text": "The frames show no background. The movement check cannot tell if the unit moved."},
      {"name": "level_not_confirmed", "keys": ["vla_deg", "hla_deg", "spin_axis_deg"], "value": "mat", "text": "The fixture was on the mat. Nobody confirmed that the mat is level."}
    ]
  },
  "_example": "INVENTED VALUES. No analysis program made this file."
}
```

The field `_example` is only in the example. Notes on the values:

- `hla_deg` has an uncertainty of 0.62 degrees. This is more than the limit for a measured value (0.6 degrees), thus the status is `"estimated"`.
- The fixture was on the mat as it is (`level_reference` `"mat"`), thus the flag `level_not_confirmed` applies. The frames show no background, thus the flag `movement_not_known` applies. Each flag multiplies the confidence of `vla_deg`, `hla_deg` and `spin_axis_deg` by 0.95 (first value). They do not change the status.
- The spin rate is from the spin model. Its uncertainty is 30 % of the value (`MODEL_SIGMA_RATIO`, vision design section 8.7.2), thus its confidence is 0.72: a spin rate from the model never has a good confidence (vision design, section 10.4). The spin axis has no value.
- `times.mic_difference_us` is `null`: this invented result has no sound delay from the ball to the microphone. Since analysis version 0.13.0, the session calibration gives the sound delay (vision design, section 6.4).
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
  "analysis_version": "0.7.2",
  "settings_version": "0.8.0",
  "detector": "classic",
  "detector_version": "0.1.0",
  "calibration_id": "cam-5f1c2e7a9b3d4c60",
  "session_calibration_id": "sc-2026-12-20-1",
  "level_reference": "mat",
  "pointing_sigma_deg": 0.4,
  "result": "partial",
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
    "ball_speed_mps": {"value": 51.7, "uncertainty": 0.25, "status": "estimated", "confidence": 0.58, "method": "radius"},
    "vla_deg": {"value": 18.4, "uncertainty": 0.22, "status": "estimated", "confidence": 0.65, "method": "radius"},
    "hla_deg": {"value": 2.9, "uncertainty": 4.0, "status": "estimated", "confidence": 0.49, "method": "radius"},
    "club_speed_mps": {"value": 37.6, "uncertainty": 1.4, "status": "estimated", "confidence": 0.54, "method": "ball_depth"},
    "spin_rate_rpm": {"value": 7300, "uncertainty": 2190, "status": "estimated", "confidence": 0.65, "method": "model"},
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
    "examined": ["ball_not_found", "one_camera", "no_camera_calibration", "few_ball_images", "club_overlap", "saturated", "fit_rejected", "no_session_calibration", "unit_moved", "movement_not_known", "calibration_scale_warning", "radar_disagrees", "level_not_confirmed", "radius_contradiction", "launch_outside_window", "mic_disagrees", "calibration_scale_not_known", "club_not_found"],
    "flags": [
      {"name": "one_camera", "keys": ["ball_speed_mps", "vla_deg", "hla_deg", "club_speed_mps"], "value": "a", "text": "Only camera A gave the ball positions. The horizontal launch angle is not measured."},
      {"name": "club_overlap", "keys": ["ball_speed_mps", "vla_deg", "hla_deg", "club_speed_mps", "spin_rate_rpm", "spin_axis_deg"], "value": 2, "text": "The club head covers the ball in camera B."},
      {"name": "movement_not_known", "keys": ["vla_deg", "hla_deg", "spin_axis_deg"], "value": "not_known", "text": "The frames show no background. The movement check cannot tell if the unit moved."},
      {"name": "level_not_confirmed", "keys": ["vla_deg", "hla_deg", "spin_axis_deg"], "value": "mat", "text": "The fixture was on the mat. Nobody confirmed that the mat is level."},
      {"name": "calibration_scale_not_known", "keys": ["ball_speed_mps", "club_speed_mps"], "value": null, "text": "The calibration does not give the uncertainty of its scale."}
    ]
  }
}
```

The result is `"partial"`: the ball speed, the vertical launch angle and the horizontal launch angle are estimated (flag `one_camera`, section 12.8). The uncertainties of the ball speed (0.48 percent) and of the vertical launch angle (0.22 degrees) are less than the measured limits, but a result from one camera is never `"measured"` for these values. The calibration also gives no uncertainty of the scale of the radius method (flag `calibration_scale_not_known`). The club speed is estimated. The flag `ball_not_found` does not apply, because camera A has 2 or more moving ball images. The confidence of the ball speed is 0.8 (`one_camera`) × 0.9 (`club_overlap`) × 0.8 (`calibration_scale_not_known`) = 0.58. The output sends the ball speed, the two angles and the spin rate (section 12.8).

## 13. Truth of a synthetic record (`truth.json`)

The generator of synthetic sessions (package `flopshot.synth`, task V2-T2) calculates the two frames of each shot from known values. It writes these known values ("the truth") into the file `truth.json` in each record. The benchmark (task V2-T5) compares the analysis result (section 12) with the truth.
Issue #70 is the record of this section.

### 13.1 Rules

- Only a record of a synthetic session (section 6.1) has `truth.json`. A record of real shots never has it.
- **The analysis does not read `truth.json`** ([vision design](vision-design.md), section 4.3). Only the benchmark and the tests read it.
- The generator writes `truth.json` into the `.partial` folder of the record, before the other files of the record. The storage writer then writes the other files and renames the folder (section 3). Thus a complete synthetic record always has its truth.
- The file does not change after the record is complete.
- The definitions, the signs, the units and the key names are those of `analysis.json`. `shot` has the shot data keys of section 12.5. `times` and `ball_at_rest` have keys of section 12.6. Thus the benchmark compares the two files key by key. [The vision frames](vision-frames.md) give the frames, the formulas and the signs (sections 3 to 8).
- The values are plain numbers, not value objects (section 12.4). A value that is not known or not defined is `null`. A number that is not finite is `null` (section 3).
- Positions are lists of 3 numbers in metres. A rotation matrix is a list of 3 rows (vision frames, section 3.1).
- Times of the controller are microseconds (`_us`), as in `shot.json`. The flash times are the times that the generator used for the images. They are equal to `flash_us` of the frame in `shot.json` and of the controller record.
- The truth of other objects of the scene (the club head, the legs and the shoes, a marked ball, a background) is in `objects` (section 13.4, task V2-T3). These fields did not change `format_version`.
- A record of a played session (section 6.1) has a copy of `truth.json` of its source record. Section 13.5 gives the changes. Exception: a played shot with a halt (a `stop`, a `disarm`, a fault or the end of the arm time) before its first flash has no `truth.json` (section 13.5).
- Only shot records have `truth.json`. The generator also makes calibration frames, frames of the flat target of the camera calibration and watch frames of the tee watcher (task V2-T3). This format does not keep these frames: the generator does not write calibration records (section 6.5: a calibration record of a synthetic session has no truth file), and the app does not write watch frames (section 5.8). The generator gives them through its Python interface only.
- `format_version` increases only for a change that an older reader cannot read (section 10). A reader that cannot read the `format_version` of the file does not use it, and tells the user.

### 13.2 Fields

| Field | Type | Meaning |
| --- | --- | --- |
| `format` | text | `"flopshot-truth"` |
| `format_version` | number | `1` |
| `record` | number | The record number in the session |
| `session_id` | text | The `session_id` of the session (section 6.1) |
| `generator` | object | `name` (text, `"flopshot-synth"`), `version` (text, the version of the program) |
| `shot` | object | The shot data: the six keys of section 12.5 (`ball_speed_mps`, `vla_deg`, `hla_deg`, `club_speed_mps`, `spin_rate_rpm`, `spin_axis_deg`). Each value is a number. `club_speed_mps` is `null` if the shot has no club speed. `spin_axis_deg` is `null` if the vision frames (section 8.3) do not define it. |
| `launch` | object | The vectors of the launch: `v_target_mps` (the velocity of the ball immediately after the impact, in the target frame), `omega_target_radps` (the spin vector, in the target frame, radians per second), `v_unit_mps` (the velocity in the unit frame) |
| `times` | object | `flash_us`: the start of each flash of the frame, in controller time (as `flash_us` of section 5.4). `launch_us`: the time when the ball leaves the position at rest, in controller time (the definition of section 12.6). `impact_us`: the start of the contact of the club face and the ball, in controller time, for a shot with the contact phase of the club model (section 13.4, `club`). `null` for a shot without a contact phase (a scene without the club head). |
| `ball_at_rest` | object | The ball before the impact: `position_unit_m` (`p0_unit`), `position_fixture_m` (the same point in the fixture frame), `cameras` (`a` and `b`: the image of the ball, table below) |
| `geometry` | object | The position of the unit for this shot: `R_unit_fixture`, `t_unit_fixture` and `distance_m`, as in the session calibration ([vision design](vision-design.md), section 6.6). A different value in two records of one session is a unit that moved. |
| `rig` | object | The two cameras: `cameras` (`a` and `b`: the fields of `CameraModel`, [vision design](vision-design.md), section 6.5: `fx_px`, `fy_px`, `cx_px`, `cy_px`, `dist`, `width_px`, `height_px`), `R_unit_cam_b`, `t_unit_cam_b`, `baseline_m` (the length of `t_unit_cam_b`), `sensors` (`a` and `b`: the model of the sensor: size, pixel pitch, full well, gain, read noise, black level, bits) |
| `model` | object | The model of the flight: `ball_radius_m`, `gravity_fixture_mps2` (the acceleration of gravity in the fixture frame, or `null` without gravity), `drag_k_per_m` (the factor of the air drag, 0 without drag) |
| `scene` | object | The scene and the render: `noise_seed` (the seed of the noise of the two frames, `null` without noise), `tee`, `mat` (`true` if the scene has them), `ball` (the name of the object of the ball of the shot: `"ball"` for a plain ball, `"marked_ball"` for a ball with a pattern, section 13.4), `extra` (the names of the other objects), `strobe` (`position_unit_m`, `e_per_us_at_ref`, `ref_distance_m`), `render` (`supersample`, `blur_samples`, `shading`) |
| `flashes` | list | One object for each flash of the frame, in the sequence of `flash_us` (table below) |
| `objects` | object | The truth of other objects of the scene: the name of the object and an object with its values. Empty if the scene has no other object. Section 13.4 gives the fields of each object. |

Fields of each object in `flashes`:

| Field | Type | Meaning |
| --- | --- | --- |
| `frame` | number | The frame (camera trigger) of the flash, from 0 |
| `flash` | number | The index of the flash in `flash_us` of the frame, from 0. `annotations.json` uses the same number (section 5.9). |
| `start_us` | number | The start of the flash, in controller time |
| `t_us` | number | The time of the images of this flash: `start_us` + `width_us` / 2 ([vision design](vision-design.md), section 6.3) |
| `width_us` | number | The flash width |
| `at_rest` | true or false | `true`: the flash ends before the impact (`times.impact_us`, or `times.launch_us` for a shot without a contact phase). The image of this flash is the ball at rest. |
| `in_contact` | true or false | `true`: `t_us` is in the contact phase of the club (from `times.impact_us` to the separation, section 13.4, `club`). The ball touches the club face: its image is not on the line of the free flight, and the club can cover a part of it. `false` for a shot without a contact phase. The benchmark reports these images apart (`in_contact` of `centres.csv`). |
| `p_unit_m` | list | The centre of the ball at `t_us`, in the unit frame |
| `p_target_m` | list | The same point in the target frame ([vision frames](vision-frames.md), section 7) |
| `v_unit_mps` | list | The velocity of the ball at `t_us`, in the unit frame |
| `cameras` | object | `a` and `b`: the image of the ball (table below) |

Fields of the image of the ball in one camera (`ball_at_rest.cameras.<x>` and `flashes[].cameras.<x>`). The values are in image coordinates, in pixels, with the lens distortion ([vision frames](vision-frames.md), section 4.1):

| Field | Type | Meaning |
| --- | --- | --- |
| `x`, `y`, `r` | number | The circle of the ball image: the circle that fits the exact outline of the ball. These are the names of the circle of `ball_at_rest.cameras` (section 12.6) and of the ball circle of `annotations.json` (section 5.9). |
| `centre_x_px`, `centre_y_px` | number | The image of the centre of the ball. A ball away from the optical axis has an image that is an ellipse, and the centre of the ellipse is not the image of the centre of the ball ([vision design](vision-design.md), section 9.6). The benchmark measures the error of a ball centre against these values. |
| `ellipse` | object | The exact outline of the ball without the lens distortion: `x_px`, `y_px` (the centre of the ellipse), `semi_major_px`, `semi_minor_px`, `angle_deg` (the angle of the major axis, from +x toward +y) |
| `depth_m` | number | The distance of the centre of the ball along the optical axis of the camera |
| `range_m` | number | The distance from the optical centre of the camera to the centre of the ball |
| `visible` | true or false | `true` if a part of the outline is in the image |

A ball that is behind the camera has `null` values and `visible` `false`.

### 13.3 Example

The first record of the session of `flopshot-synth session <data root> --seed 7`. This text shows the data with fewer digits and fewer lines. `{...}` shows the place of the data of camera B.

```json
{
 "format": "flopshot-truth",
 "format_version": 1,
 "record": 1,
 "session_id": "6293fa8a-ef64-4e66-8e53-a1c6f01c0ef6",
 "generator": {"name": "flopshot-synth", "version": "0.1.0.dev0"},
 "shot": {"ball_speed_mps": 65.8864, "vla_deg": 14.8736, "hla_deg": -3.5045, "club_speed_mps": 46.0751,
          "spin_rate_rpm": 2285.5415, "spin_axis_deg": -4.4597},
 "launch": {"v_target_mps": [63.5597, 3.8925, 16.9122], "omega_target_radps": [19.3542, -237.8785, -17.987],
            "v_unit_mps": [62.022, -18.4706, 12.3743]},
 "times": {"flash_us": [29998794, 30000294, 30001794], "launch_us": 30000000.0, "impact_us": null},
 "ball_at_rest": {
  "position_unit_m": [-0.0986, 0.0019, 0.5875], "position_fixture_m": [0.0, 0.0, 0.03],
  "cameras": {
   "a": {"x": 415.4398, "y": 403.8888, "r": 48.7875, "centre_x_px": 415.7353, "centre_y_px": 403.883,
         "ellipse": {"x_px": 415.4398, "y_px": 403.8888, "semi_major_px": 49.1281, "semi_minor_px": 48.4494,
                     "angle_deg": -1.1221},
         "depth_m": 0.5875, "range_m": 0.5957, "visible": true},
   "b": {...}}},
 "geometry": {"R_unit_fixture": [[0.986, -0.1667, 0.0], [-0.0193, -0.1143, -0.9933], [0.1655, 0.9794, -0.1159]],
              "t_unit_fixture": [-0.0986, 0.0317, 0.591], "distance_m": 0.6},
 "rig": {
  "cameras": {"a": {"fx_px": 1333.3, "fy_px": 1333.3, "cx_px": 639.5, "cy_px": 399.5, "dist": [0.0, 0.0, 0.0, 0.0, 0.0],
                    "width_px": 1280, "height_px": 800},
              "b": {...}},
  "R_unit_cam_b": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]], "t_unit_cam_b": [0.1, 0.0, 0.0], "baseline_m": 0.1,
  "sensors": {"a": {"width_px": 1280, "height_px": 800, "pixel_pitch_um": 3.0, "full_well_e": 9000.0,
                    "gain_dn_per_e": 0.0283, "read_noise_e": 4.0, "black_level_dn": 0.0, "bit_depth": 8},
              "b": {...}}},
 "model": {"ball_radius_m": 0.021335, "gravity_fixture_mps2": [0.0, 0.0, -9.81], "drag_k_per_m": 0.0},
 "scene": {"noise_seed": 604133646, "tee": true, "mat": true, "ball": "ball", "extra": [],
           "strobe": {"position_unit_m": [-0.1, -0.08, 0.0], "e_per_us_at_ref": 700.0, "ref_distance_m": 0.5},
           "render": {"supersample": 8, "blur_samples": 8, "shading": "lambert"}},
 "flashes": [
  {"frame": 0, "flash": 0, "start_us": 29998794, "t_us": 29998800.0, "width_us": 12, "at_rest": true, "in_contact": false,
   "p_unit_m": [-0.0986, 0.0019, 0.5875], "p_target_m": [0.0, 0.0, 0.0], "v_unit_mps": [0.0, 0.0, 0.0],
   "cameras": {"a": {"x": 415.4398, "y": 403.8888, "r": 48.7875, "centre_x_px": 415.7353, "centre_y_px": 403.883,
                     "ellipse": {...}, "depth_m": 0.5875, "range_m": 0.5957, "visible": true},
               "b": {...}}},
  {"frame": 0, "flash": 1, "start_us": 30000294, "t_us": 30000300.0, "width_us": 12, "at_rest": false, "in_contact": false,
   "p_unit_m": [-0.08, -0.0036, 0.5912], "p_target_m": [0.0191, 0.0012, 0.0051], "v_unit_mps": [62.022, -18.4677, 12.3747],
   "cameras": {"a": {"x": 458.8655, "y": 391.3497, "r": 48.3643, "centre_x_px": 459.1008, "centre_y_px": 391.3603,
                     "ellipse": {...}, "depth_m": 0.5912, "range_m": 0.5966, "visible": true},
               "b": {...}}},
  {"frame": 0, "flash": 2, ...}
 ],
 "objects": {}
}
```

The ball at rest is at the reference point of the fixture, 30 mm above the mat. The horizontal launch angle is negative: the ball goes to the left of the target line (section 12.5). The image of the ball at rest in camera A is an ellipse: the circle `x` is 0.30 pixels from the image of the centre of the ball.

### 13.4 Objects of the scene

Task V2-T3 (issue #71) adds these objects. Each object is optional: `objects` has a key only for an object that is in the scene. The package `flopshot.synth.objects` gives the model of each object. A reader must accept other keys.

Words in this section:

- "The image of a point" has the fields `x_px`, `y_px` (the image of the point with the lens distortion, `null` if the point is behind the camera), `depth_m` (along the optical axis) and `in_image` (`true` if the point is in the image area).
- "The image of a ball" has the fields of the table of the image of the ball in section 13.2.
- A rotation `R_a_b` changes a vector of frame `b` to frame `a`: `p_a = R_a_b p_b` ([vision frames](vision-frames.md), section 3).

**`club`**: the club head, the hosel and the shaft (issue #166). The reference point of the club is the point of the face that touches the ball at the impact. The club turns on a circle (the arc) in the swing plane. A right-handed player swings from the left of the image to the right ([vision frames](vision-frames.md), section 12). The module `flopshot.synth.objects.club` gives the model and its sources. In short:

- The head is a union of simple solids: for a `"driver"`, a box for the front of the head (the face) and an ellipsoid for the body; for an `"iron"` and a `"wedge"`, a thin box for the blade and a box behind it at the bottom. The face has the dynamic loft `loft_deg` and the face angle `face_angle_deg`: the vertical launch angle and the horizontal launch angle of the shot, divided by `launch_ratio`.
- The contact phase: the ball touches the face from `contact_us` (the impact) to `separation_us`. The contact time `contact_time_us` comes from the Hertz law (approximately 450 µs for a driver at 45 m/s). The ball is compressed by 0 to `compression_max_m` during the contact. The time of the force on the ball has its centre at `times.launch_us`. Thus `times.launch_us` keeps the definition of section 12.6, and `contact_us` = `times.impact_us` = `launch_us` − `contact_time_us` × e / (1 + e), with e = `restitution_normal`. For e = 1 this is half the contact time ([vision design](vision-design.md), section 8.6 step 5 and assumption A9). For e less than 1 it is less than half the contact time.
- The head speed after the impact `speed_after_mps` comes from the momentum along the club path, with `head_mass_kg` and `ball_mass_kg`.
- `ClubOptions(contact_time_us=0)` gives the model without a contact phase: the impact is at `times.launch_us`, `contact_time_us` is 0 and `times.impact_us` is `null`.

| Field | Type | Meaning |
| --- | --- | --- |
| `kind` | text | The shape of the head: `"driver"` (also the woods and the hybrids), `"iron"` or `"wedge"` |
| `hand` | text | `"right"` or `"left"`: the hand of the player, from the position of the unit |
| `club_speed_mps` | number | The speed of the reference point before the impact. It is equal to `shot.club_speed_mps`. |
| `speed_after_mps` | number | The speed of the reference point after the separation (less than the ball speed) |
| `head_mass_kg`, `ball_mass_kg` | number | The masses of the momentum |
| `loft_deg`, `face_angle_deg` | number | The dynamic loft and the face angle at the impact (degrees) |
| `launch_ratio` | number | The launch angles divided by the loft and by the face angle |
| `normal_fixture` | list | The face normal at the impact (fixture frame, unit vector toward the target) |
| `reference_fixture_m` | list | The reference point at the impact (fixture frame) |
| `contact_us` | number | The time of the impact (controller time). It is equal to `times.impact_us` (or to `times.launch_us` without a contact phase). |
| `separation_us` | number | The time when the ball leaves the face (controller time) |
| `contact_time_us` | number | `separation_us` − `contact_us` (a duration, µs) |
| `restitution_normal` | number | e: the restitution along the face normal, from the shot data and the momentum |
| `compression_max_m` | number | The largest compression of the ball during the contact |
| `arc` | object | `centre_fixture_m` (the centre of the arc), `axis_fixture` (the axis of the turn, a unit vector), `radius_m`, `plane_deg` (the angle of the swing plane above the horizontal) |
| `head` | object | `depth_m`, `length_m` (heel to toe), `height_m`, `face_width_m`, `face_height_m`, `hosel_length_m`, `shaft` (`true` if the image has the shaft), `shaft_length_m` |
| `flashes` | list | One object for each flash, in the sequence of `flash_us` (table below) |

Fields of each object in `flashes` of `club`:

| Field | Type | Meaning |
| --- | --- | --- |
| `flash`, `t_us` | number | The flash and the time of its images |
| `before_impact` | true or false | `true` if `t_us` is before `contact_us` |
| `in_contact` | true or false | `true` if `t_us` is from `contact_us` to `separation_us` |
| `p_fixture_m`, `p_unit_m` | list | The reference point |
| `v_unit_mps` | list | The velocity of the reference point |
| `normal_unit` | list | The face normal (unit frame) |
| `ball_gap_m` | number | The distance of the ball from the face plane along the normal. Negative: the ball is compressed (in the contact phase). |
| `cameras` | object | `a` and `b`: the image of the reference point, and `ball_covered` |

`ball_covered` is the part of the silhouette of the ball of that flash (0 to 1) that the club covers in that camera, at `t_us`. The club covers a point of the ball when it is nearer to the camera on the same line of sight. `null` if the ball is behind the camera. The benchmark can compare it with the quality flag `club_overlap` ([vision design](vision-design.md), sections 5 and 10.1).

**`player`**: the legs and the shoes of the player, on the side of the player, behind the ball in the image.

| Field | Type | Meaning |
| --- | --- | --- |
| `hand` | text | `"right"` or `"left"` |
| `feet_fixture_m` | list | The centres of the two shoes on the mat, without the movement |
| `leg_radius_m`, `leg_height_m` | number | The size of each leg (a vertical cylinder) |
| `shoe_size_m` | list | Length, width and height of each shoe |
| `sway_m`, `sway_hz` | number | The slow movement along the target line: `sway_m × sin(2π × sway_hz × t)`, with `t` the controller time in seconds. `sway_m` is 0 without a movement. |
| `moves` | true or false | `true` if the legs move |
| `flashes` | list | For each flash: `t_us` and `offset_fixture_m` (the movement at that time) |

The movement is too slow to show in one frame (less than 0.1 mm in the flashes of one frame). The image shows the legs at the position of the middle of the frame.

**`marked_ball`**: the ball of the shot with a pattern (a marked ball for the measured spin, Vision 8). It replaces the plain ball (`scene.ball` is `"marked_ball"`). The positions and the images of the ball are those of `flashes`. The orientation is `R_unit_ball(t) = Rot(ω, |ω| × (t − launch_us)) × R0_unit_ball` after the launch and `R0_unit_ball` before it. `ω` is `omega_unit_radps`, `Rot(a, φ)` is the turn by `φ` about `a`, and the time is in seconds. A synthetic record with a marked ball has the ball type `"marked"` in `labels.json` (section 5.2), and its session has `notes.ball` `"marked"` when all its records have a marked ball (since issue #105; before, `"normal"`).

| Field | Type | Meaning |
| --- | --- | --- |
| `pattern` | object | `kind` (`"dots"`, `"line"`, `"logo"`, `"dotset"` or `"bands"`) and `mark_albedo`. For `"dots"`, `"line"` and `"logo"`: `size_m` (the radius of a dot, the half width of the line, the half height of the logo). For `"dots"`: `dot_directions_ball` (the direction of the centre of each dot in the frame of the ball). For `"dotset"` (a set of round dots, for example pattern A1 of the ball marking jig) and `"bands"` (bands on great circles): see the next table. These two kinds have no `size_m`. |
| `omega_unit_radps` | list | The spin vector in the unit frame: `R_unit_fixture × launch.omega_target_radps` |
| `R0_unit_ball` | list | The orientation of the ball at rest |
| `flashes` | list | For each flash: `flash`, `t_us` and `R_unit_ball` (the orientation at `t_us`) |

The fields of `pattern` for the kinds `"dotset"` and `"bands"` (issue #102). A distance on the surface is an arc length on the ball of radius `R` (the ball radius of the shot).

| Field | Kind | Type | Meaning |
| --- | --- | --- | --- |
| `name` | both | text | The name of the set, for example `"a1"` or `"lines-3"` (the candidate patterns of `flopshot.synth.objects.marked.candidate_names`) |
| `dot_directions_ball` | `"dotset"` | list | The unit vector of the centre of each dot in the frame of the ball |
| `dot_radii_m` | `"dotset"` | list | The radius of each dot on the surface, in the sequence of `dot_directions_ball`. A direction `n` is on dot i when the angle between `n` and its direction is not more than `radius_i / R`. |
| `band_normals_ball` | `"bands"` | list | The unit normal of the plane of the great circle of each band, in the frame of the ball |
| `band_half_widths_m` | `"bands"` | list | The half width of each band on the surface, in the sequence of `band_normals_ball`. A direction `n` is on band i when `\|n · normal_i\| ≤ sin(half_width_i / R)`. |

The turn from one flash to the next is `R_unit_ball(t₂) × R_unit_ball(t₁)ᵀ`: the angle is `|ω| × (t₂ − t₁)` about `ω` ([vision design](vision-design.md), section 8.7.1).

**`background`**: objects that do not move, on the far side of the mat (the side of the player). They get the light of the strobe with the inverse-square falloff. Thus far objects are dim.

| Field | Type | Meaning |
| --- | --- | --- |
| `wall` | object or `null` | A wall or a net: `y_fixture_m` (its plane), `width_m`, `height_m`, `albedo` |
| `edges` | object or `null` | `mat_edge_y_fixture_m` (a light strip on the floor along the target line: the far edge of the mat) and `posts_fixture_m` (the bottom of two vertical posts in front of the wall) |
| `round_objects` | list | Bright spheres, for example spare balls: `centre_fixture_m`, `radius_m`, `albedo`, `cameras` (`a` and `b`: the image of a ball) |
| `glare_patches` | list | Discs on the wall that reflect the strobe strongly: `centre_fixture_m`, `radius_m`, `albedo` (more than 1) |

### 13.5 Truth of a played record

The app writes `truth.json` into each record of a played session (section 6.1, task V2-T7). It writes it into the `.partial` folder of the record before the other files, through the storage writer (section 13.1). The file is the `truth.json` of the source record with these changes:

- Each controller time moves by `offset_us`: the values of the keys `flash_us`, `launch_us`, `impact_us`, `start_us`, `t_us`, `contact_us` and `separation_us`, at each depth of the object (also in `objects`). A value `null` stays `null`. Durations (`width_us`, `period_us`, `contact_time_us`) do not move.
- `record` and `session_id` are those of the new record.
- One more object `played`: `session_id` (the source session), `record` (the source record number), `offset_us` (number), and `halt` (object, only after a halt during the shot, table below).

`offset_us` is the difference of the controller clocks: each controller time of the new record (`shot.json` and `link.txt`) is the time of the source record plus `offset_us`. It is a multiple of 5000 us (one detector block of the radar, so that the radar samples stay on the sample grid of the controller). Thus the flash times relative to the trigger are equal to the source, and `times.flash_us` is equal to `flash_us` of the frame in `shot.json` (section 13.1). The other values (the shot data, the positions, the images of the ball) do not change: the images of the new record have the same pixels as the source.

A halt during a played shot (issue #167, [capture app design](capture-app-design.md), section 14): a `stop`, a `disarm`, a fault of the strobe monitor or the end of the arm time. The simulated controller acts as the firmware:

- The halt came before the first flash: no flash fired. The frame has no ball images (the test cameras give a dark frame), and `flash_us` of the frame is empty. The truth of the source does not agree with this record. Thus the app writes **no** `truth.json` for it. The record is still a record of the played session. The benchmark skips it ("no truth.json").
- The halt came after the start of the first flash: all the flashes fired (the firmware cannot stop a flash sequence). The frame is the stored image, and the truth is correct for it. `truth.json` has the object `halt` in `played`. A `stop` during the data collection gives a controller record with `aborted` `true` that can be short (missing radar samples, no close edges of the shutters, no microphone time).

| Field of `played.halt` | Type | Meaning |
| --- | --- | --- |
| `cause` | text | The first halt: `"stop"`, `"disarm"`, `"fault"` (a fault of the strobe monitor) or `"arm_end"` (the end of the arm time) |
| `at_us` | number | The controller time (new clock) when the first halt came, not before the camera trigger. If it came during the flash sequence, the strobe disarmed (or found the fault) only at the end of the sequence. |
| `stop_us` | number or `null` | The controller time (new clock) of a `stop`, also if it was not the first halt. `null` if no `stop` came. |
| `aborted` | true or false | `true` if the `stop` ended the data collection early: the flag `aborted` of the controller record |
