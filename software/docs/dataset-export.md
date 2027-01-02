# FlopShot data set export, version 1

## 1. About this document

This document tells how the capture app exports a data set of shot records. The model work uses the export.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.

Issue #40 is the record of this specification. [The shot record format](shot-record-format.md) gives the files of each record.

## 2. Status

**Status: draft.** The package `flopshot.dataset` (function `export_manifest`) writes this format. The shot browser (issue #39) starts the export.

## 3. Rules

- **The export does not change the data.** The app only reads the session folders. It does not write into a session folder. The export folder must not be in a session folder. A session folder is a folder with `session.json`, or a folder with the name of a session folder and a `records` folder. The app examines the real path of the export folder: a link or a junction to a session folder does not get through.
- **The export takes the records of the browser.** The export contains the records that the filter of the shot browser shows, in the sequence of the list. The export does not divide the records into training, validation and test sets.
- **Synthetic records are marked.** A record of a synthetic session ([shot record format](shot-record-format.md), section 6.1) has `session.synthetic` `true` in the manifest, and `export.json` gives the number of these records. The shot browser shows a synthetic session only when the user selects it. A program that uses the export must not use a synthetic record as a real shot.
- **Two modes.** The user selects one mode in the export window:
  - **Manifest only.** The app writes the manifest. The manifest gives the absolute paths of the original files in the data root.
  - **Manifest and copy.** The app copies each record folder into the export folder, then writes the manifest. The manifest gives the paths relative to the export folder.
- **The copy does not change the files.** The app copies each file of a record folder without change. It does not encode an image again. It does not copy the temporary files (`*.tmp`) that a stopped label change can leave.
- **The shot data is in the manifest.** Each line of the manifest has the shot data of the record: the best analysis result of the record ([shot record format](shot-record-format.md), section 12.2) and the paths of all its analysis result files (sections 6.2 and 6.6). The app reads the result files when it makes the export. Thus a result that the analysis wrote a short time before the export is in the manifest. In the mode "Manifest and copy", the analysis result files are in the copy, because the app copies each file of a record folder. A record without an analysis result stays in the export: its `analysis` is `null`.
- **An analysis result file that the app cannot read.** There are two conditions. A damaged analysis result file keeps the record in the export: the record is in the manifest, its `analysis` is `null` (if no other result file counts) and `files.analysis_files` lists the file. A result file is damaged if it is not JSON, has a different format, or has a content that the app cannot use (for example, a number that is too large). An analysis result file that the app cannot read now (for example, a different program has the file open) skips the record: the app does not add the record to the manifest, it removes the copy of that record, and `export.json` gives the record with the reason `OSError: an analysis result file cannot be read now` (`skipped`). Thus the manifest does not give `null` for a result that is there.
- **The image labels are in the manifest.** Each line of a shot record has the path of `annotations.json` (`files.annotations_json`) and a summary of the image labels of each frame (`image_labels`, section 6.7). In the mode "Manifest and copy", `annotations.json` is in the copy. The temporary files `annotations.json.<id>.tmp` are not copied.
- **The image labels for the training of a detector.** If the user selects "Image labels (COCO JSON file)", the app also writes `image_labels_coco.json` (section 7). It uses the same files as the manifest: the copy, or the original files. A damaged `annotations.json` keeps the record in the export: the COCO file then has no label of that record, and `info.flopshot.problems` gives the reason. An `annotations.json` that the app cannot read now (for example, a different program has the file open) skips the record, as for an analysis result file.
- **The reference data is in the manifest.** Each line has the path of `reference.json` (`files.reference_json`) and the object `reference` (section 6.8): the shot data that a second launch monitor gave for the shot ([shot record format](shot-record-format.md), section 5.10). If one line or more has reference data, the app also writes `reference.csv` (section 6.9). In the mode "Manifest and copy", `reference.json` is in the copy, because the app copies each file of a record folder. A damaged `reference.json` keeps the record in the export: `reference.error` gives the reason. A `reference.json` that the app cannot read now (for example, a different program has the file open) skips the record, as for an analysis result file.
- **A new folder.** For a copy, the export folder must not exist. For the manifest only, the export folder must not exist or it must be empty.
- **Free space.** Before a copy, the app adds the sizes of all files. It finds the disk of the export folder (the nearest folder of the path that exists). If this is the disk of the data root, 10 GB must stay free after the copy (the warning level of the capture app). Thus a session that records at the same time can continue to arm. On a different disk, 256 MiB must stay free. If there is not sufficient free space, the app does not start the copy.
- **The manifest is written last.** The app writes `manifest.jsonl` after all the other files, first with a temporary name. Then it renames the file. Thus an export folder without `manifest.jsonl` is not complete. Do not use it.
- **A damaged record.** If the app cannot read a record during the export (also a record with a `format_version` that the app cannot read: a later version, no version, or a value that is not a whole number of 1 or more), it does not add the record to the manifest. It does not copy the files of the record. `export.json` gives the record and the reason (`skipped`).
- **A file that the app cannot copy.** If the app cannot copy a file of a record (for example, a different program has the file open), it removes the copy of that record. It does not add the record to the manifest. `export.json` gives the record and the reason (`skipped`). The export continues with the next record.
- **Other errors stop the export.** If the export stops because of a different error (for example, the app cannot write the manifest) or because the user cancels it, the app removes the files of the export. If the app made the export folder, it removes the folder.

## 4. Folders

Manifest and copy:

    <export folder>\
        export.json                                 the export
        manifest.jsonl                              one line for each record
        reference.csv                               the reference data (only if a line has it, section 6.9)
        image_labels_coco.json                      the image labels (only if selected, section 7)
        2026-12-20_143005_driver-tests\             a session folder (same name as in the data root)
            session.json                            copy of the session file
            records\
                0001_shot\                          copy of the record folder, without change
                0003_missed\

Manifest only:

    <export folder>\
        export.json
        manifest.jsonl
        reference.csv                               only if a line has reference data
        image_labels_coco.json                      only if selected

## 5. export.json

| Field | Type | Meaning |
| --- | --- | --- |
| `format` | text | `"flopshot-export"` |
| `format_version` | number | `2` if an image of the manifest has a `file_rotation` (section 6.2), else `1` |
| `created_utc` | time | When the app made the export (UTC, as in the shot record format, section 4.2) |
| `app` | object | `version`: the version of the app |
| `filter` | text | The filter of the shot browser in words, for example `verdict pass; club 7i`. `all records` if there is no filter. |
| `count` | number | The lines in `manifest.jsonl` |
| `synthetic` | number | The lines in `manifest.jsonl` of records of synthetic sessions |
| `with_analysis` | number | The lines in `manifest.jsonl` that have an analysis result (`analysis` is not `null`, section 6.6) |
| `with_reference` | number | The lines in `manifest.jsonl` with reference data: `reading` of `reference` is `"values"` or `"no_reading"` (section 6.8) |
| `copy_files` | true or false | `true`: manifest and copy. `false`: manifest only. |
| `skipped` | list | The records that the app could not read: `session` (folder name), `record`, `kind`, `reason` |
| `manifest` | text | `"manifest.jsonl"` |
| `image_labels` | object | The COCO file of the image labels (section 7), or `null` if the user did not select it: `file` (`"image_labels_coco.json"`), `format` (`"coco"`), `images` and `annotations` (the numbers in the file), `options` (the selection, section 7.2) |
| `reference_csv` | text | `"reference.csv"` (section 6.9), or `null` if `with_reference` is 0: the export then has no such file |

## 6. manifest.jsonl

One JSON object on each line (UTF-8, a line feed at the end of each line). The sequence is the sequence of the list in the shot browser.

The paths are text:

- Manifest and copy: relative to the export folder, with `/` between the folder names. Example: `2026-12-20_143005_driver-tests/records/0001_shot/cam_a_0.png`.
- Manifest only: absolute paths of the computer that made the export. Example: `C:\Users\<user>\FlopShot\data\2026-12-20_143005_driver-tests\records\0001_shot\cam_a_0.png`.

A value that is not in the record is `null`.

### 6.1 Identification

| Field | Type | Meaning |
| --- | --- | --- |
| `session` | object | `folder` (the name of the session folder), `name`, `session_id`, `start_utc`, `synthetic` (`true` for a synthetic session, [shot record format](shot-record-format.md) section 6.1, else `false`) |
| `record` | number | The record number in the session |
| `kind` | text | `"shot"` or `"missed"` |
| `created_utc` | time | `created_utc` of the record |

The session folder name, the record number and the kind together identify a record.

### 6.2 files

| Field | Type | Meaning |
| --- | --- | --- |
| `folder` | path | The record folder |
| `record_json` | path | `shot.json` or `missed.json` |
| `labels_json` | path | `labels.json` |
| `link_txt` | path | `link.txt`, or `null` |
| `radar_npy` | path | `radar.npy`, or `null` |
| `detector_npy` | path | `detector.npy` of a missed-shot record, or `null` |
| `truth_json` | path | `truth.json` of a record of a synthetic session ([shot record format](shot-record-format.md), section 13), or `null` |
| `reference_json` | path | `reference.json` of a shot record or of a missed-shot record ([shot record format](shot-record-format.md), section 5.10), or `null`. The file can be there without reference data: the user removed the data (`reference` is then `null`). |
| `analysis_json` | path | The file of the best analysis result of the record ([shot record format](shot-record-format.md), section 12.2): `analysis.json` or `analysis_<n>.json`. `null` if `analysis` is `null` (section 6.6): the record has no analysis result that the app can read, or it is a missed-shot record. Thus the field has a path only if the line has the shot data of that file. |
| `analysis_files` | list | The paths of all analysis result files of the record folder, in the sequence of `run`. The list includes a file that the app cannot read. Empty if the record has no analysis result file, and for a missed-shot record. |
| `annotations_json` | path | `annotations.json` of a shot record ([shot record format](shot-record-format.md), section 5.9), or `null` |
| `images` | list | One object for each image file: `camera` (`"a"` or `"b"`), `frame`, `path`, `encoding`, `width`, `height`, and `file_rotation` if a reader must turn the picture after the decode ([shot record format](shot-record-format.md), section 5.4). The export does not change the file. Empty for a missed-shot record. A frame without a file is not in the list. |

### 6.3 labels

The values of `labels.json` at the time of the export: `club`, `ball`, `player`, `note` (text, empty if none), `false_trigger` and `bad_capture` (`true` or `false`). The manifest does not contain the history of the labels.

### 6.4 capture

Shot records:

| Field | Type | Meaning |
| --- | --- | --- |
| `verdict` | text | `"pass"` or `"fail"` (`checks.verdict`) |
| `checks_version` | number | The version of the check set |
| `failed_checks` | list | The names of all checks that did not pass, also the checks that the verdict does not need |
| `real_shot` | true or false | The checks `frame_a`, `frame_b`, `ball_seen_a` and `ball_seen_b` pass (capture app design, section 9) |
| `trigger` | text | `"radar"`, `"mic"`, `"manual"`, or `null` |
| `camera_status` | object | `a` and `b`: `cameras.<x>.status` |
| `flash_us` | list | The flashes of the shot, in controller time (`flash_us` of the controller record). From controller protocol version 8, these are the ball flashes only: the club flashes (`club_flash_us` of the controller record) are not in this list. `club_flashes` of `frames` gives them for a stream window. |
| `flash_error` | text | `flash_error` of the controller record |
| `frames` | list | One object for each frame: `camera`, `frame`, `status`, `trigger_us`, `flash_us` (the flashes in the exposure of this frame), `frame_delay_ms`. A frame of a stream window ([shot record format](shot-record-format.md), section 5.7) also has `open_us`, `close_us`, `ball_flashes`, `club_flashes`, `level` and `light`. |
| `stream` | object | `a` and `b`: how far the flash lists of the frames can be trusted. `null` for a camera without a stream window. Else the values of `cameras.<x>.stream` ([shot record format](shot-record-format.md), section 5.7): `shutter_source` and `open_rule` (`shutter.source` and `shutter.open_rule`), `frame_delay_source`, `light` (`frames_lit`, `lit_without_flash`, `flash_without_light`), `frames_missing` and `flashes_outside`. `open_rule` is `null` with `shutter_source` `"flashes"` (issue #533) and `"none"`. For data that must have the correct flash times, use only cameras with an `open_rule` that is not `"longer_interval"`, with `frame_delay_source` `"light"`, and with 0 for `lit_without_flash` and `flash_without_light`. This is necessary, but it is not a proof for each frame (section 5.7 tells the limit). |
| `settings` | object | `controller` and `cameras`: the `settings` of `shot.json` |
| `clock_offset_us` | number | `clock.offset_us`: add it to a controller time to get the computer time (shot record format, section 5.3) |

Missed-shot records: `verdict` `null`, `failed_checks` empty, `real_shot` `false`, `trigger` `null`, `missed_status` (`status` of `missed.json`), `press_utc`, `detector` (`block_us`, `first_us`, `n`) and `clock_offset_us`.

### 6.5 radar

| Field | Type | Meaning |
| --- | --- | --- |
| `status`, `fs`, `first_us`, `n`, `missing` | | As `radar` in `shot.json` or `missed.json` |
| `chunks_expected`, `chunks_received` | number | Shot records only |
| `trigger_us` | number | The trigger time of the shot (`trigger_us` of the controller record), in controller time (microseconds) |
| `radar_us` | number | The radar detection (`radar_us` of the controller record), or `null` |
| `impact_us` | number | The microphone time (`mic_us`), if the microphone heard the impact. The sound delay from the ball to the microphone is not removed. |
| `detection_lead_us` | number | The value of the check `detection_before_impact`: the impact time (with the sound delay removed) minus the radar detection, in microseconds. Positive: the radar detected the shot before the impact. `null` if the check has no value. The sound delay uses the distance of the session calibration for a new record (1.0 m if none applies), and always 1.0 m for a record of an app before the change of issue #498. |

For a missed-shot record, `trigger_us`, `radar_us`, `impact_us` and `detection_lead_us` are `null`.

The row of a controller time `t` in `radar.npy` is `(t - first_us) x fs / 1000000`.

### 6.6 analysis

The shot data of the record: the fields of the best analysis result that the data set tools use ([shot record format](shot-record-format.md), sections 12.2 and 12.10). The object is `null` in these conditions:

- The record has no analysis result file. For example, the analysis was off, or the record is a missed-shot record.
- The app cannot read an analysis result file of the record that counts. For example, the only file is damaged, or its `analysis_version` is not a version number. `files.analysis_files` then lists the file.
- The `result` of the best result file is not `"ok"`, `"partial"` or `"failed"`. `files.analysis_files` then lists the file.

If `analysis` is `null`, `files.analysis_json` is `null` too.

| Field | Type | Meaning |
| --- | --- | --- |
| `file` | text | The name of the result file: `"analysis.json"` or `"analysis_<n>.json"`. `files.analysis_json` gives its path. |
| `result` | text | `"ok"`, `"partial"` or `"failed"` (`result` of the result file) |
| `run` | number | `run` of the result file |
| `origin` | text | `"live"`, `"replay"` or `"benchmark"` |
| `analysis_version` | text | The version of the analysis that made the result |
| `cameras_used` | list, or `null` | The cameras that gave ball positions to the result: `["a", "b"]`, `["a"]`, `["b"]` or `[]`. One camera in the list: a result from one camera only (shot record format, section 12.8). `null` if the result file does not give a list. |
| `error` | text | Why the result is `"failed"`. `null` if the result is not `"failed"`. |
| `flags` | list | The names of the quality flags that apply (`quality.flags` of the result file), for example `["one_camera", "club_overlap"]`. The result file gives the keys, the value and the text of each flag. |
| `shot` | object | One object for each shot data key (shot record format, section 12.5): `ball_speed_mps`, `vla_deg`, `hla_deg`, `club_speed_mps`, `spin_rate_rpm`, `spin_axis_deg`. Each object has `value` (number, or `null`), `status` (`"measured"`, `"estimated"` or `"none"`) and `confidence` (0 to 1, or `null`). |

The values of `shot` have the units of the result file: m/s for the speeds, degrees for the angles, RPM for the spin rate. A number of `shot` (`value` and `confidence`) is the number of the result file: the app does not round it, and a whole number stays a whole number (`7300` in the file is `7300` in the manifest, not `7300.0`). A value that the app cannot read as a value object of the format (shot record format, section 12.4) has the status `"none"`, the value `null` and the confidence `null`. This applies also to a `value` that is not a finite number (for example text, `true`, or `NaN`). A `confidence` that is not a finite number is `null`. The manifest does not contain the uncertainty and the method of a value, the radar values or the times: read them from the result file.

Example of a result from one camera only:

```json
"analysis": {
  "file": "analysis.json",
  "result": "partial",
  "run": 1,
  "origin": "live",
  "analysis_version": "0.5.0",
  "cameras_used": ["a"],
  "error": null,
  "flags": ["one_camera", "club_overlap"],
  "shot": {
    "ball_speed_mps": {"value": 51.7, "status": "estimated", "confidence": 0.58},
    "vla_deg": {"value": 18.4, "status": "estimated", "confidence": 0.65},
    "hla_deg": {"value": 2.9, "status": "estimated", "confidence": 0.49},
    "club_speed_mps": {"value": 37.6, "status": "estimated", "confidence": 0.54},
    "spin_rate_rpm": {"value": 7300, "status": "estimated", "confidence": 0.65},
    "spin_axis_deg": {"value": null, "status": "none", "confidence": null}
  }
}
```

### 6.7 image_labels

A summary of `annotations.json` of a shot record. `null` if the record has no `annotations.json`, and for a missed-shot record. The review queue and the training tools use it to select records. The labels are in `annotations.json` and in the COCO file (section 7).

| Field | Type | Meaning |
| --- | --- | --- |
| `error` | text | Why the app cannot read `annotations.json` (a damaged file), or `null`. With an error, `frames` is empty. |
| `items` | number | All items of the file, in all states |
| `problems` | number | The problems of the reader: ignored items, or a state that does not agree with the history ([shot record format](shot-record-format.md), section 5.9.9) |
| `frames` | list | One object for each frame that the file names: `camera`, `frame`, `ball` and `club` (the state of the frame for the kind, [shot record format](shot-record-format.md) section 5.9.6: `"not_examined"`, `"source_only"`, `"human_with_labels"` or `"human_no_object"`), `current` (the number of current ball circles and club boxes of each source: `human`, `finder`, `vlm`), `tags` (the names of the current image tags of all sources) |

### 6.8 reference

The reference data of the record ([shot record format](shot-record-format.md), section 5.10), of a shot record or of a missed-shot record. The reference data is the shot data of a second launch monitor. **It is not a true value**: do not use it as the truth of a training or of a test. The object is `null` if the record has no reference data and its file (if there is one) has no problem.

| Field | Type | Meaning |
| --- | --- | --- |
| `reading` | text | `"values"`, `"no_reading"` (the device did not read the shot), or `"none"` (the file has only values that the app cannot use: refer to `problems`). `null` if the app cannot read the file. |
| `error` | text | Why the app cannot read `reference.json`, or `null`. With an error, the fields below have no data. |
| `problems` | list of text | The problems of the reader: the fields that it ignores. Empty if none. |
| `source`, `entry_utc`, `ball`, `match` | | As in `reference.json` (section 5.10.1 of the shot record format) |
| `device` | object | `model`, `serial`, `app_version`, `firmware_version` |
| `values` | object | For each field key: `value`, `unit`, `kind` (`"measured"` or `"calculated"`: the split of the manufacturer) and, if the device showed a letter, `side`. These are the numbers, the units and the signs that the device showed. |
| `flopshot` | object | The same values in the units and with the signs of FlopShot, one for each FlopShot key of section 5.10.6 of the shot record format (`ball_speed_mps` to `shot_type`). `null`: the device gave no value, or the app cannot change it. The keys of section 6.6 are in it with the same names, thus the two objects can be compared. |
| `signs_confirmed` | true or false | `true` if a person examined each sign rule of the conversion on the device. At this time it is `false`: a sign of `flopshot` can be wrong. The numbers of `values` do not depend on these rules. |

Example (made values, not from a device; `flopshot` shows two of its keys):

```json
"reference": {
  "reading": "values",
  "error": null,
  "problems": [],
  "source": "manual",
  "entry_utc": "2026-12-27T15:04:05.000000Z",
  "device": {"model": "Rapsodo MLM2PRO", "serial": null, "app_version": null, "firmware_version": null},
  "ball": "rpt",
  "match": null,
  "values": {
    "ball_speed": {"value": 100.0, "unit": "mph", "kind": "measured"},
    "launch_direction": {"value": 2.5, "unit": "deg", "side": "L", "kind": "measured"}
  },
  "flopshot": {"ball_speed_mps": 44.704, "hla_deg": -2.5},
  "signs_confirmed": false
}
```

### 6.9 reference.csv

The reference data as a table for a spreadsheet program. The app writes it when one line of the manifest or more has reference data. It has one row for each line of the manifest, in the same sequence. It has the rules of the other CSV files of the app: UTF-8 with a byte order mark, a header line, the separator `,`, an empty cell for a value that is not known, 6 significant digits, `yes` and `no`, and a `'` before a text that a spreadsheet program can read as a formula.

| Column | Meaning |
| --- | --- |
| `session`, `record`, `kind` | The identification of the record (section 6.1; `session` is the name of the session folder) |
| `created_utc`, `synthetic` | As in section 6.1 |
| `club`, `ball`, `false_trigger`, `bad_capture` | The labels (section 6.3) |
| `reference_reading` | `values`, `no_reading` or `none`. Empty if the app cannot read `reference.json`. |
| `reference_source` | `manual`, `import` or `live`. Empty without reference data. |
| `reference_<key>`, `reference_<key>_kind` | For each FlopShot key of section 5.10.6 of the shot record format, for example `reference_ball_speed_mps`: the value in the unit and with the sign of FlopShot, and its kind (`measured` or `calculated`). The kind shows also for a value that the app cannot change. |

The sign rules are not confirmed on the device (`signs_confirmed` of section 6.8).

## 7. Image labels in the COCO format (task V9-T5)

### 7.1 The format

The file `image_labels_coco.json` is an object detection file of the COCO format (Common Objects in Context, cocodataset.org). Most training scripts for detectors can read it without a change, for example with `pycocotools` or `torchvision.datasets.CocoDetection`. The data of FlopShot that COCO does not have is in the field `flopshot` of each image and of each annotation. A COCO reader ignores this field.

Reasons for this format (a decision for the owner, issue #110):

1. COCO is the most used format for the object detectors, and it is one JSON file. A YOLO export needs one text file for each image and has no place for the extra data.
2. The box of a ball circle and the club box are COCO boxes. The club point is a COCO key point. The circle is in `flopshot.circle`.
3. One file can keep the frames with no object (an image without annotations), the sources and the replaced items. The selection of section 7.2 needs this.

Coordinates. COCO puts the origin at the top-left corner of the top-left pixel. The shot record format puts it at the centre of that pixel (section 5.9.3). Thus the export adds 0.5 to each coordinate of `bbox` and `keypoints` ([shot record format](shot-record-format.md), section 5.9.3, conversion rules). The fields `flopshot.circle`, `flopshot.box` and `flopshot.point` have the values of `annotations.json` without a change.

| Field | Meaning |
| --- | --- |
| `info` | `description`, `version`, `date_created` (UTC), and `flopshot`: `format` (`"flopshot-coco"`), `format_version` (`1`), `filter` (the filter of the browser), `options` (section 7.2), `coordinates` (a text), `left_out` (the number of frames that the selection left out: `tag`, `not_examined`, `no_file`), `problems` (the records with an `annotations.json` that the app could not use, and the problems of the reader) |
| `licenses` | Empty |
| `categories` | `1` `"ball"`; `2` `"club_head"` with the key point `"club_point"` |
| `images` | One object for each frame of the selection: `id` (from 1), `file_name` (the path of the image, as in the manifest: relative to the export folder for a copy, else absolute; for a frame with a `file_rotation`, a turned grey PNG copy in the folder `image_labels_coco`, because a training program does not know the field), `width`, `height` (from `shot.json`), and `flopshot` (below) |
| `annotations` | One object for each ball circle or club box of the selection: `id` (from 1), `image_id`, `category_id`, `bbox` (`[x, y, width, height]`), `area`, `iscrowd` (`0`), for a club also `keypoints` (`[x, y, 2]`) and `num_keypoints` (`1`), and `flopshot` (below) |

`bbox` of a ball circle: the square around the circle, `[x - r + 0.5, y - r + 0.5, 2r, 2r]`. If the ball is `partial`, the square can go out of the frame: a training script can cut it at the frame edges. `area` of a ball: the area of the circle (π r²). `bbox` of a club: `[box_x_min + 0.5, box_y_min + 0.5, box_x_max - box_x_min, box_y_max - box_y_min]`, `area` = width × height.

`flopshot` of an image: `session` (the folder name), `synthetic`, `record`, `camera`, `frame`, `examined` (for `ball` and `club`: the selected sources with a current examination of the kind, for example `["human"]` or `["finder classic 0.1.0"]`), `frame_state` (the state of the frame for each kind, of all sources), `complete` (for each kind: `true` if a person examined it; then each object of the kind in the frame has a human label), `tags` (the current tags of the selected sources: `tag`, `note`, `source`, `source_version`, `confidence`).

A training script uses only the kinds that are `complete`, or the kinds that a selected source examined: a kind that nobody examined can have objects without a label.

`flopshot` of an annotation: `item_id` (the `id` in `annotations.json` of the record), `type`, `source`, `source_version`, `prompt_version`, `state`, `confidence`, `replaces`, `confirmed_from`, `flash`, `partial`, and `circle` and `at_rest` (ball), or `box` and `point` (club). `replaced`: the same fields of each item that this item replaces, also of a source that is not selected. Thus the accuracy of a source can be measured against the human labels (task V10-T3).

### 7.2 The selection

The export window has the check box "Image labels (COCO JSON file)", the sources ("a person", "the detectors", "the VLM") and "Current labels only". The function `export_manifest` has more options (`flopshot.dataset.label_export.ImageLabelOptions`). The defaults give the labels of a person for the training of a detector.

| Option | Default | Meaning |
| --- | --- | --- |
| `sources` | `["human"]` | The sources of the items: `"human"`, `"finder"`, `"vlm"` |
| `source_versions` | all | For `"finder"` and `"vlm"`: only these `source_version` values |
| `states` | `"current"` | `"current"`: the items with the state `"active"`. `"all"`: all items, for a comparison of the sources. |
| `frames` | `"examined"` | `"examined"`: the frames with a current examination of a selected source, also with no object (examples without a ball). `"labelled"`: also the frames with an item of the selection. `"all"`: each image of the records. |
| `exclude_tags` | `["not_usable"]` | A frame with a current tag of this name, from a selected source, is left out |

A frame is in the file one time, also if two sources examined it. The examinations and the tags count only when they are current, also with `states` `"all"`.

## 8. Changes to the format

- A new field does not change `format_version`. A reader ignores the fields that it does not know.
- A change that an old reader cannot read correctly increases `format_version`. An export without such data keeps the older version, thus an old reader can continue to read it (as version 3 of the [shot record format](shot-record-format.md)).

## 9. Versions

| Version | Date | Change |
| --- | --- | --- |
| 1 | 2026-12 | First version (draft) |
| 1 | 2026-12 | Synthetic sessions (issue #70). New fields: `synthetic` in `export.json` (section 5), `session.synthetic` and `files.truth_json` in the manifest (sections 6.1 and 6.2). No change of `format_version` (section 8). |
| 1 | 2026-12 | Shot data (issue #92, task V5-T3). New fields: `with_analysis` in `export.json` (section 5), `files.analysis_json`, `files.analysis_files` and the object `analysis` in the manifest (sections 6.2 and 6.6). No change of `format_version` (section 8). |
| 1 | 2026-12 | Image labels (issue #110, task V9-T5). New fields: `image_labels` in `export.json` (section 5), `files.annotations_json` and the object `image_labels` in the manifest (sections 6.2 and 6.7). New file `image_labels_coco.json` (section 7). No change of `format_version` (section 8). |
| 1 | 2026-12 | Reference data (issue #144). New fields: `with_reference` and `reference_csv` in `export.json` (section 5), `files.reference_json` and the object `reference` in the manifest (sections 6.2 and 6.8). New file `reference.csv` (section 6.9). No change of `format_version` (section 8). |
| 1 | 2026-12 | Stream window (issue #512). New optional fields of `frames` in the manifest: `open_us`, `close_us`, `ball_flashes`, `club_flashes`, `level`, `light`, and the new object `stream` of `capture` (section 6.4). `trigger_us` and `frame_delay_ms` of these frames are `null`. |
| 2 | 2026-12 | Image files that a reader must turn (issue #603). New field `file_rotation` of `files.images` (section 6.2): a reader that does not know it shows the picture upside down. `format_version` is 2 only if an image has this field. The COCO file (section 7) names the turned copies of these images in the new folder `image_labels_coco`; it needs no change of its reader. |

## 10. Comparison report of the reference data

The command `flopshot-compare-reference` (issue #144, module `flopshot.dataset.reference_comparison`) compares the shot data of FlopShot with the reference data of a second launch monitor. It is not a part of the export: it reads the sessions of the data root. Its pattern is the report `flopshot-compare` ([vision design](vision-design.md), section 12.7).

    flopshot-compare-reference SESSION [SESSION ...] [--out DIR] [--utc TEXT]

### 10.1 What it reads

- `session.json`, the list of the records and `reference.json` of each record. For a record with reference data, also `labels.json` (club, ball, reports) and the best analysis result (shot record format, section 12.2). It does the full check of the result, as `flopshot-compare`: a result that does not agree with the format is not used, and the next file counts.
- It calls no analysis step and reads no `truth.json`. It writes nothing into a session folder: `--out` in a session folder is refused.

### 10.2 Rules

- **Quantities.** The six shot data keys (shot record format, section 12.5).
- **Difference.** FlopShot minus reference, in the unit and with the sign of the key. For example, a positive difference of `hla_deg` tells that the FlopShot value is more to the right. The difference of two angles is in −180 to +180 degrees. The code is `flopshot.dataset.reference_view`; the shot browser uses the same rule.
- **Which rows count.** The statistics use only the shot records with reference values and without a report, and only the differences of a FlopShot value with the status `"measured"` and a reference value with the kind `"measured"`. For each quantity, a shot record that does not count is in one column only, the first one that applies: `n_reported` (the record has the report "false trigger" or "bad capture"), `n_no_reference_value`, `n_no_flopshot_value`, `n_estimated` (the FlopShot value is estimated), `n_reference_calculated`. Thus `n` and these five columns together give `records`.
- **Reports.** A record with the report "false trigger" or "bad capture" does not count, for each quantity: the user marked it as a record without a hit, or as a record that is not usable. The record and its differences stay in the shots file with the two reports. The page marks these records in the table of the records and in the charts, and it gives the number of the false triggers and of the bad captures with reference values for each session.
- **A `labels.json` that cannot be read.** The club and the reports of the record are not known. Thus the record is in the group `(no club)`, and it counts as a record without a report. The notes at the top of the page and the output of the command name these records.
- **Numbers that are not finite.** If a value is so large that a statistic is not a finite number, the cell of the statistic is empty, and the page has a note.
- **Groups.** Each session, each club, each session and club, and all together. The club is the club of `labels.json`; a record without a club is in the group `(no club)`.
- **Synthetic sessions** are never counted together with real sessions (shot record format, section 6.1). They have their own groups.
- **Missed shots.** A missed-shot record with reference values is a row of the shots file, but it does not count in the statistics: FlopShot has no value.

### 10.3 Limits

The page shows these limits at the top:

- The reference values are not true values. A difference does not tell which of the two values is wrong.
- The sign rules of the device are not confirmed on the device. The page gives each rule with its source and the mark "not confirmed" (shot record format, section 5.10.6).
- The difference of the horizontal launch angle contains the angle between the aim line of the device and the target line of the session calibration. This angle is a constant of the session ([vision frames](vision-frames.md), section 10.3). Thus its bias is not an error of FlopShot alone. Look at the spread of each session. A group with more than one session also contains the differences between the angles of these sessions. The tables "By club" and "All sessions and clubs" tell this next to each angle of such a group.
- If the level of a session is not confirmed (flag `level_not_confirmed`, vision frames, section 6.4), the launch angles and the spin axis of FlopShot are relative to the mat. The page gives the level of each session, and the summary gives the number of these shots.
- The definition of the spin rate and of the spin axis of the device was not found. The report assumes the definition of FlopShot.

### 10.4 Files

The CSV files have the rules of section 6.9.

`reference_shots.csv`: one row for each record with reference data (values or "no reading"), and for each record whose `reference.json` has a problem. The rows are sorted by the session folder name, then the record number.

| Column | Meaning |
| --- | --- |
| `session`, `synthetic`, `record`, `kind` | The session folder name, the synthetic mark, the record number, `shot` or `missed` |
| `club`, `ball`, `false_trigger`, `bad_capture` | The labels of the record |
| `reading`, `source`, `entry_utc` | `values`, `no_reading` or `none` (no value that can be used); empty if the file cannot be read. The source and the time of the entry. |
| `device_model`, `device_serial`, `device_ball` | The device and its ball type, as in the record |
| `analysis_file`, `analysis_version`, `result` | The best analysis result. Empty if the record has none that can be read. |
| `level_reference`, `level_not_confirmed` | The level reference of the result, and `yes` if it has the flag `level_not_confirmed`. Empty without a result. |
| `<key>`, `<key>_status` | For each of the six keys: the FlopShot value and its status |
| `reference_<key>`, `reference_<key>_kind` | The reference value in the unit and with the sign of FlopShot, and its kind |
| `<key>_difference` | FlopShot minus reference. Empty if one of the two values is not known. |
| `<key>_use` | `counts`, or why the row does not count: `reported` (a false trigger or a bad capture), `estimated`, `reference_calculated`, `no_flopshot_value`, `no_reference_value`. Empty for a record that is not in the statistics. |
| `note` | The problems of the files, for example `no analysis result` or `labels.json cannot be read` |

`reference_summary.csv`: one row for each group and quantity, first the real sessions, then the synthetic sessions.

| Column | Meaning |
| --- | --- |
| `group` | `session`, `club`, `session_club` or `all` |
| `session`, `club` | The session folder name and the club of the group. `all` if the group does not select one. |
| `synthetic` | `yes` for a group of synthetic sessions |
| `quantity` | The shot data key |
| `records` | The shot records of the group with reference values |
| `n` | The differences in the statistics |
| `n_reported`, `n_estimated`, `n_reference_calculated`, `n_no_flopshot_value`, `n_no_reference_value` | The shot records that do not count (section 10.2) |
| `n_level_not_confirmed` | Those of `n` whose result has the flag `level_not_confirmed`. 0 for a quantity that the flag does not apply to. |
| `mean`, `sd` | The mean of the differences (the bias) and their sample standard deviation (the spread; divisor n - 1; empty for fewer than 2 values) |
| `median`, `mean_abs`, `min`, `max` | The median, the mean of the absolute values, the smallest and the largest difference |

`reference_report.html`: one page without a script or a link to another file. It has the limits and the sign rules; the device, its ball type, its position and the level of each session; the counts of each session (shot records, with reference values, no reading, without reference data, false triggers and bad captures with reference values, missed shots with reference values, files with a problem, `.partial` folders, which the report ignores); the summary; for each quantity a chart of FlopShot against the reference (with the line of equal values) and a chart of the differences by club; and the table of the records. A hollow mark is a difference that does not count; a hollow mark with a broken line is a record with a report. A speed shows in m/s and in mph. The files keep m/s.

`reference_offsets.csv`: three rows for each session, the constant differences of section 10.6. Columns: `session`, `synthetic`, `quantity` (`hla_offset_deg`, `vla_offset_deg`, `ball_speed_factor`), `shots` (that can count), `used`, `estimated` (those of `used` with an estimated FlopShot value), `value`, `scatter` (of one shot; for the factor relative to it), `uncertainty` (1 sigma of `value`), `low`, `high` (limits of 95 %), `wrong_records` (the records that the fit left out), `opposite` (the two devices have opposite signs). Without a result, the cells of the numbers are empty.

### 10.5 Exit status

| Status | Meaning |
| --- | --- |
| 0 | The files are written. This is also the status for a session without reference data and for a `reference.json` or a `labels.json` that cannot be read (`flopshot-compare` has the same rule for a `shot.json` that cannot be read): the page and the output tell it. |
| 1 | The files are written, but a shot record with reference values has no analysis result that can be read. Also: the files cannot be written. |
| 2 | A bad argument: also `--out` in a session folder, or two different session folders with the same name |
| 3 | A session folder cannot be read. No file is written. |

### 10.6 The constant differences of a session

Issue #693, module `flopshot.dataset.reference_offsets`. The page, `reference_offsets.csv` and the output of the command give three numbers for each session: the offset of the horizontal launch angle (the aim), the offset of the vertical launch angle (the level) and the factor of the ball speed (FlopShot / reference, the scale). **The reference device is not a true value:** a difference can be an error of each of the two devices, and the aim also contains the angle between the aim line of the device and the target line of the session calibration. The report changes no value of FlopShot.

- **Which shots count.** Shot records without a report, with a measured reference value and a FlopShot value, also an `"estimated"` one. This is wider than section 10.2: with a fixture that is not measured, each ball speed is `"estimated"`. A shot after a bounce on the mat (flag `ball_bounced`) does not count.
- **The fit.** The median of the differences (for the speed: of the logarithms of the ratios) and the scale 1.4826 × MAD, not below 0.5 degrees (aim), 0.3 degrees (level) and 1 % (speed). A shot that is more than 3.5 × this scale from the median is a wrong shot and is left out. The mean of the other shots is the result. The uncertainty is their standard deviation / √n, and the limits of 95 % use Student's t. All these numbers are first values. The limits of 95 % are too narrow in two cases (simulated, pull request #700): with 6 to 8 shots and a scatter of 1.5 degrees or more, they contain the true value in only 90 % to 91 % of the sessions; with wrong shots that are all on one side and only 3 to 8 × the scatter away, in only 88 % and 50 % of the sessions in the two simulated cases.
- **5 shots or more** must stay after the wrong shots are left out. Else there is no result.
- **The sign.** The sign rules of the device are not confirmed (section 10.3). The report tells to examine the sign rule first if the angles of the two devices go in opposite directions: the MAD of the sums (FlopShot + reference) is less than 0.5 × the MAD of the differences (FlopShot − reference), a first value. All the shots that can count are in this check, also the wrong ones, because with opposite signs the fit does not know which shots are wrong. The offset then has no meaning. The check needs launch directions that are different from shot to shot by more than the scatter of one shot.
- Sessions are never put together: the aim and the level are constants of one session only.
