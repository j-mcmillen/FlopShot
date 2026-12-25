# OpenGolfSim shot output

## 1. Purpose

This document gives the host-software contract for the OpenGolfSim output.
The capture app sends one completed shot result to OpenGolfSim on the local network.

## 2. Confirmed protocol (OpenGolfSim documentation and live test)

The items in this section come from the public OpenGolfSim help pages (checked 8 December 2026) and live testing against OpenGolfSim Desktop on Windows (checked 9 December 2026):

- [OpenGolfSim Developer API](https://help.opengolfsim.com/desktop/apis/)
- [OpenGolfSim Shot Data API](https://help.opengolfsim.com/desktop/apis/shot-data/)

The OpenGolfSim Developer API listens on TCP port `3111`.

### Client messages

1. `shot`: sends one ball shot:

```json
{"type":"shot","unit":"imperial","shot":{"ballSpeed":150.0,"verticalLaunchAngle":12.5,"horizontalLaunchAngle":0.0,"spinSpeed":2500.0,"spinAxis":0.0}}
```

| Field | Unit | Required | Documented range / meaning |
| --- | --- | --- | --- |
| `type` | - | Yes | Must be `shot`. |
| `unit` | - | Optional | `imperial` (default) for mph and degrees, or `metric`. |
| `ballSpeed` | mph | Yes | Ball speed. |
| `verticalLaunchAngle` | degrees | Yes | Vertical launch angle (documented range `0` to `45`; `50` accepted in live test). |
| `horizontalLaunchAngle` | degrees | Yes | Horizontal launch angle (documented range `-45` to `45`). |
| `spinSpeed` | rpm | Yes for the FUSE object | Total spin speed (`0` accepted in live test). |
| `spinAxis` | degrees | Yes for the FUSE object | Spin-axis tilt angle (documented range `-45` to `45`). |

2. `device`: sets the launch monitor status (`"ready"` or `"busy"`):

```json
{"type":"device","status":"ready"}
```

### Live-tested server behavior (9 December 2026)

- **Echo & errors**: OpenGolfSim echoes each accepted shot as `{"type":"shot","shot":{...}}` (omitting `unit`) and returns `{"status":400,"error":"Unable to parse payload"}` for malformed JSON.
- **Message pacing**: Sending two JSON messages back-to-back in a single TCP read buffer causes `{"status":400,"error":"Unable to parse payload"}`. Send one JSON line per write and pause or wait for the echo before sending the next message.
- **Connection lifetime**: OpenGolfSim accepts shots over both one-shot and persistent TCP connections, and records them in `RECENT SHOTS`. Closing the socket causes the `LAUNCH MONITOR` card to show `Connecting...`; keeping a persistent connection open after sending `{"type":"device","status":"ready"}` keeps the link active and delivers `player` and `result` events (`apex`, `carry`, `roll`, `total`, `lateral`) while in Practice Range / Course mode.
- **Second observation (10 December 2026)**: one shot sent with `flopshot-opengolfsim-test --send` (OpenGolfSim 1.21.2 on Windows, the same computer, open on the driving range before the test) over a one-shot connection, without a `device` message. OpenGolfSim played the shot and returned the `type: "shot"` echo with the five values unchanged and without `unit`. Not examined: whether OpenGolfSim needs `device: ready` to leave "Initializing" when it is not on the range before the shot, and the reply to a shot with an angle outside the ranges of the help pages (a VLA of 50 was accepted, section 4.1).

## 3. Not confirmed (requires directional sign test)

| Item | Current status | Test to confirm |
| --- | --- | --- |
| Horizontal launch angle sign | Examined with one shot (11 December 2026, [vision-frames.md §10.2.1](vision-frames.md)): a shot with `HLA -3.61` went to the left of the target line (lateral distance −18 yd on the shot panel). Thus negative is to the left, the same sign as FlopShot, and the output does not change the sign. This is one shot: a shot with a positive angle was not sent. An earlier Practice Range test with `HLA 0`, `spin 0` returned `lateral: 20.32` (likely range aim/wind offset), so one lateral value alone is not a calibration. | Run the shots `HLA +5` and `HLA 0` of the spaced sign test of `vision-frames.md` §10.2 in Practice Range. |
| Spin-axis sign | Not examined. The shot of 11 December 2026 had `spinAxis 0`. | Run the shot `spinAxis +10` of `vision-frames.md` §10.2 in Practice Range. |

## 4. FlopShot values and integration (`#59`)

- **The live output sends the result of the live analysis.** The app analyses each shot record after the storage writer finished it, and writes `analysis.json` with `origin` `"live"` ([capture app design](capture-app-design.md), section 16.1, issue #90). The core gives the record to the output only when that file is on the disk. With the option `--no-live-analysis` no live result exists, and each shot record gives the status "not sent: no live analysis result (analysis.json)". The option `--opengolfsim` of the headless runner (`flopshot-record --opengolfsim`) turns the live output on; a bad `--opengolfsim-host` or `--opengolfsim-port` gives an argument error. In the capture app, the OpenGolfSim tab and the option `--opengolfsim` of `flopshot` turn it on (section 9). To send recorded or synthetic shots, use the command of section 8.
- **The calibration of the live result.** The live analysis uses the stored camera calibration and the session calibration (capture app design, section 16.1, issue #411). When no camera calibration applies (the result comes from one camera with the default lens) or no session calibration applies (no HLA), this state does not block the send (owner decisions of 24 and 25 December 2026). The rules of section 4.1 still apply: an HLA `"none"` is sent as 0, and an estimated value is sent only with `allow_estimated`. The values of the nominal calibration are estimated at best, thus with `allow_estimated` off the output refuses these shots (for example "record 2 not sent: the ball speed is estimated"). The main window then shows a warning that stays while the output is on (capture app design, section 10.1).
- **The test shot is a real shot.** The command `TestOpenGolfSim` (`OpenGolfSimBridge.send_test_shot`) sends its values as given, without the rule of the values. OpenGolfSim plays it as a real shot: it goes into the session of the simulator (its shot list, and the score of a round on a course). Send it on the practice range.
- **Shot-result conversion** ([shot-record-format.md §12.9](shot-record-format.md), [vision-frames.md §10.1](vision-frames.md)):
  - `ball_speed_mph = ball_speed_mps / 0.44704`
  - `vertical_launch_angle_deg = vla_deg`
  - `horizontal_launch_angle_deg = hla_deg`
  - `spin_speed_rpm = spin_rate_rpm`
  - `spin_axis_deg = spin_axis_deg`
  - `club_speed_mps` is kept on FlopShot's `ShotResult` model and omitted from the OpenGolfSim FUSE payload.
- **Eligibility**: Only completed `ShotRecord`s that are not `manual` triggers (unless configured) and are not marked `false_trigger` or `bad_capture` are sent. Never send `MissedRecord`s or incomplete records (a record whose controller record is lost).
- **The capture checks are not a gate** (owner decision of 24 December 2026, issue #432). The analysis examined the images, and the value status of the result is the gate (section 4.1). The quality flags of the result have their effect through the value status: the analysis applies the best status of each flag before it writes the file ([vision design](vision-design.md), sections 10.1 and 10.3). The verdict of the checks (`checks.verdict`, [capture app design](capture-app-design.md), section 13) stays as it is for the dataset, and `checks.is_real_shot` stays the rule of the automatic arm extension. For example, a shot with one lost `radar` record is sent when the images give a good result. The two checks `ball_seen_a` and `ball_seen_b` have an effect only as one part of the practice swing rule below.
- **A practice swing is not sent** (owner decision of 25 December 2026, issue #432: "It's only sent if the ball moves; if a swing is detected but the ball doesn't move it is a practice swing."). Two sources tell that the ball did not move:
  - The practice swing rule of the live output (`practice_swing_reason` of `flopshot.output.integration`). A record is a practice swing when both are true: (a) no camera saw the ball in flight: the capture checks `ball_seen_a` and `ball_seen_b` both do not pass; (b) the result does not show a moved ball with certainty: the quality flag `one_camera` or `few_ball_images` applies to the ball ([shot-record-format.md §12.6](shot-record-format.md)). The analysis can take parts of the club for ball images: such a result has estimated values that the rule of section 4.1 accepts.
  - The automatic false-trigger report of the tee watcher, when the ball is still on the tee after the shot ("still_there", [capture app design](capture-app-design.md)): a record marked `false_trigger` is not sent.
- **Details of the practice swing rule.** The rule comes after the rule of the values, thus a refusal for the values keeps its reason. A check that is not in the list `checks.results` did not pass (also when the list is empty). A record without that list has no information about the ball: the rule does not apply to it. A flag whose `keys` have none of `ball_speed_mps`, `vla_deg` and `hla_deg` does not count (`one_camera` of the club points only). A lost radar record alone never stops a shot. An analyzer of the app that gives a `ShotResult` object gives no flags: the rule does not apply to that result. Known limit: `ball_seen_a` and `ball_seen_b` do not find a slow ball ([capture app design](capture-app-design.md), section 13), thus a chip, a pitch or a putt is not sent when its result has one of the two flags.
- **A failed capture check gives a note**: one note with the names of all the failed checks, in the order of `checks.results`, for example "capture check failed: radar_data". The note names the required checks and the other checks, each one time; an entry whose name is not a text is not named. If no failed check has a name but the verdict is not `"pass"` (a damaged record), the note is "capture verdict: fail" (with the verdict of the record). A check that does not apply to the shot counts too: `detection_before_impact` fails for each shot that the microphone started. The code is `failed_capture_checks` and `capture_check_note` of `flopshot.output.integration`. The note is the last note of the shot (`OpenGolfSimShotOutcome.notes`).
- **Live `analysis.json` rule**: When reading from disk, send only `analysis.json` with `origin == "live"`, with the rule of the values below.

### 4.1 Rule of the values (live output)

The code is `flopshot.output.shotvalues` (`decide_shot`, `ValueRules`). The command of section 8 uses the same code with its own options (section 8.2). `OpenGolfSimConfig` gives the options of the live output:

| Value status | Sent by the live output |
| --- | --- |
| `result` | `"ok"`. `"partial"` only with `allow_estimated`. `"failed"`: never. |
| Ball speed, VLA | `"measured"`. `"estimated"` only with `allow_estimated`. `"none"`: not sent. |
| HLA | `"measured"`. `"estimated"` only with `allow_estimated`. `"none"` (no session calibration applies, or no camera calibration and no session calibration): sent as 0, with the note "direction not measured: sent as 0" (`hla_if_none` `"zero"`, the default; `"refuse"` does not send). |
| Spin rate | `"measured"`. `"estimated"` only with `allow_estimated`, except two methods that go in both positions of the switch: the spin of the spin model (method `"model"`), because it is the only spin of a ball that is not marked, with the note "spin rate from the spin model (model, estimated)"; and the spin measured from a marked ball (method `"pattern"`, Vision 8), with the note "spin rate measured from the marked ball (pattern, estimated)" (owner decision of 18 December 2026, issue #308: the measured value is sent as the model value would be). An estimated spin rate of another method is not sent with the switch off. This exception trusts the `method` field of the file. The plausible ranges below apply as before: for example a measured spin axis of more than 45 degrees is not sent. `"none"` (no club selected, an unknown club name, the putter): the spin policy `spin_if_none`, see below. |
| Spin axis | `"measured"` or `"estimated"`: an `"estimated"` spin axis is sent in both positions of the `allow_estimated` switch. `"none"`: sent as 0 (pure back spin, the rule of the spin model). Only the debug log tells it: this is the one replacement without a note for the user. Another status: not sent. |

- **`allow_estimated`** (one switch). The default is ON: most shots are estimated today. Off: a shot goes only when the ball speed and the VLA are `"measured"`, and the HLA and the spin rate are `"measured"` or absent under the rules of the table.
- **`spin_if_none`** (the decision of the owner is open). Three choices: `"refuse"`: do not send, the reason is "no spin: select a club"; `"default"`: send `spin_default_rpm` (default `DEFAULT_SPIN_RPM`, 3000 rpm, a guess near the spin of a driver); `"zero"`: send 0. The default is `"refuse"`: the one constant `DEFAULT_SPIN_IF_NONE` sets it.
- **Plausible ranges.** A shot with a value out of its range is not sent, and the reason names the value: ball speed more than 0 and at most 100 m/s (`MAX_BALL_SPEED_MPS`: more than any golf shot); VLA -10 to 60 degrees (the help pages give 0 to 45; a live test accepted 50); HLA -45 to 45 degrees and spin axis -45 to 45 degrees (the help pages, [vision-frames.md §10.1](vision-frames.md)); spin rate 0 to 15000 rpm (`MAX_SPIN_RPM`). The ranges apply also to a result of an analyzer of the app.
- **A shot that does not go is visible.** Each shot record that is not sent gives one status text (`OpenGolfSimSnapshot.last_refusal`, the event `OpenGolfSimStatus.last_refusal`) and one message with the reason, for example "OpenGolfSim record 3 not sent: the spin rate is none: no spin: select a club." A missed-shot record, a false trigger, a bad capture and a manual trigger stay quiet (debug log only). A sent shot shows the notes of the rule in its status text, in its message and in `notes`.
- **The messages with the note of the capture checks** (section 4), if a capture check failed:
  - a sent shot, after the notes of the rule: "OpenGolfSim record 3: sent: shot echoed; capture check failed: radar_data.";
  - each "not sent" message of a record that the gate of section 4, the rule of the values or the practice swing rule refuses, after its reason: "OpenGolfSim record 3 not sent: the ball speed is none; capture check failed: ball_seen_a, ball_seen_b." and "OpenGolfSim record 3 not sent: practice swing: the ball did not move (no ball image in camera A or B; analysis flags: one_camera, few_ball_images); capture check failed: ball_seen_a, ball_seen_b."

  The message of a shot that the output took but did not send (the send failed, the queue dropped it, or the output closed) does not have the note, and also not the notes of the rule. The bridge keeps these notes with the shot, but only the outcome of a sent shot (`OpenGolfSimSnapshot.last_sent_shot`) shows them. The message of an analyzer that raises an exception does not have the note.

## 5. Transport rules

- Default host: `127.0.0.1`.
- Default port: `3111`.
- Each TCP write sends one JSON object and one newline, spaced from previous writes.
- The adapter uses a finite socket timeout and bounded queue (`max_queue`, dropping oldest queued shots when full).
- In persistent session mode, the worker maintains a socket, sends `device` status (`ready`/`busy`), receives `player`/`result` events, and reconnects automatically without blocking the capture core.
- **Reconnect rule (persistent mode).** After each loss of the connection (OpenGolfSim closes it, a read or write error, connect refused, connect timed out) the next connect waits. The first wait is `reconnect_s` (`RECONNECT_INTERVAL_S`, 2 s). Each further failure in a row doubles the wait, up to `reconnect_max_s` (`RECONNECT_MAX_S`, 15 s). A connection that lasted `STABLE_CONNECTION_S` (5 s) or more resets the wait to `reconnect_s`. Thus, when OpenGolfSim starts after FlopShot, the connection comes within 15 s plus one connect time-out.
- **Status on a change only.** The worker gives one `"connected"` when the connection comes, and one `"disconnected: <reason>"` when it goes or when the first attempt fails. A failed attempt while the state is already "disconnected" gives no status. The bridge gives one message to the user for each such change.
- **A shot does not wait for the back-off.** If there is no connection when a shot is next, the worker makes one connect attempt at once. If that attempt fails, or the connection is lost before the shot line is written, the shot is not sent (`"send failed (not sent): ..."`). A shot causes at most one extra attempt.
- **No polling (persistent mode).** A connected worker with no work waits for data from OpenGolfSim and for its wake socket, at most `IDLE_WAIT_S` (1 s). The wake socket is a UDP socket on `127.0.0.1` with a free port. It is not connected and sends only to its own address: the output makes a connection only to OpenGolfSim. `submit`, `set_device_status` and `close` send one byte to it, so the worker continues at once. This send never waits: when the buffer is full, bytes that wake the worker are there already. A byte from another program on the computer has no effect other than one more turn of the loop. A new wake socket sends one byte to itself. If the byte does not arrive in `WAKE_TEST_S` (0.2 s), for example because security software blocks UDP, or if the system gives no socket, the worker uses no wake socket: it looks for new work each `IO_SLICE_S` (0.1 s). The worker closes the wake socket at its end.
- The persistent socket is non-blocking. Each wait of the worker during a connect, a write or the wait for an answer is at most `IO_SLICE_S` (0.1 s) and the worker examines `close()` after each wait. Thus the worker ends within about 0.1 s after `close()`, also while it waits for an answer (a name look-up of a host name can take longer).
- A connect or socket-write failure gives `"send failed (not sent): ..."`, with one exception: in per-shot mode, a connection that is reset or aborted gives `"send failed: ..."` (the kind `failed`, see below). A connect without an answer (refused or timed out; on Windows a refused local port can time out) gives a plain text with the technical reason after it: `"disconnected: no answer from 127.0.0.1:3111 (is OpenGolfSim running?) [timed out]"`, and the same text in the `"send failed (not sent): ..."` of the shot.
- **One outcome for each shot.** `submit` gives the shot a token (the bridge gives its own). Each shot gets exactly one `SendResult`, and `on_shot_status(token, result)` names the token. The bridge finds the record by the token, not by the place in a list. Without `on_shot_status` the text of the result goes to `on_status`, and the drop warning names the token in its text.
- **The result of a send** (`SendResult`) has a kind (`kind`), the text for the user (`text`) and the answer of OpenGolfSim to a sent shot (`answer`, for example "shot echoed"). A reader uses the kind, never the start of the text. The kinds (`SendKind`) are: `sent` (`"sent..."`), `refused` (OpenGolfSim refused the shot), `failed` (the shot is possibly in OpenGolfSim: an answer that is not understood; in per-shot mode also a connection that is reset or aborted, during the write too; in the bridge also no outcome before the output closed), `not_sent` (the shot line did not go out completely: for example no connection, or a fault during the write, in persistent mode each fault, in per-shot mode each fault that is not a reset or an abort, for example a time-out; a part of the line is then possibly written), `closed` (the output closed before the write) and `dropped` (`"send warning: queue full, dropped oldest queued shot"`, not sent).
- **No write after `close()`.** The worker examines `close()` immediately before it writes a shot (after the spacing wait; in per-shot mode after the connect), under the lock of `close()`. After `close()` returns, no shot write starts. A shot that is not written for this reason, and each queued shot that `close()` drops, gives `"send failed (not sent): output closed"`.
- A JSON refusal (`status >= 400` or `Code >= 400`) gives the kind `refused`, and invalid JSON gives the kind `failed`. The text of both is `"send failed: ..."`. In the code, a refusal is the exception `ShotRefused`, a subclass of `ConnectionError`. After a refusal the persistent connection stays.
- A successful write with no response before timeout gives `"sent (no acknowledgement)"`. In persistent mode, a connection that is lost after the write gives the same result.
- A send failure does not change a shot record or stop capture recording.
- `on_status` and `on_event` may be called from the worker thread or from the thread calling `close()`.
- `OpenGolfSimOutput.close(timeout_s)` drops unstarted queued shots, stops the worker and waits at most `timeout_s` for it (`0`: no wait). The worker gives `"closed"` last.
- **Non-blocking rule.** The core thread calls the bridge (`OpenGolfSimBridge`): `configure` (the command `SetOpenGolfSim`), the delivery of a record and of an `analysis.json`, `send_test_shot` (the command `TestOpenGolfSim`), the ball gate (`device` status) and `snapshot`. None of these calls waits on the network or on the worker thread: they only put work in the queue of the worker. `configure` retires the old output with `close(0)`: its daemon worker ends by itself (persistent mode: within about 0.1 s; per-shot mode: after the send that runs). The bridge ignores each later status of a retired output, except the outcome of a shot: it gives the message of its record (an outcome after "off" is "not sent: output closed", level info). The retire-and-start sequence of `configure` is one step: a second `configure` from another thread waits for it (no network wait is in it). At the app end, `OpenGolfSimBridge.close()` waits at most `CLOSE_WAIT_S` (0.5 s) for the worker.
- **The session end (issue #243).** Each shot that the bridge gave to the output gets exactly one outcome that the user sees, also the last shots before the end. At each session end, with and without the live analysis, the core waits at most `OGS_END_FLUSH_S` (1 s) for the shots in the queue (`flush`), then it calls `OpenGolfSimBridge.close()`, which waits at most `CLOSE_WAIT_S` (0.5 s) for the worker. `close()` stops the output first and still takes the outcomes of the shots: a shot in the queue gives `"send failed (not sent): output closed"`, and the shot on its way gives its true outcome if the worker ends in `CLOSE_WAIT_S` (persistent mode: a shot that waits for its answer gives `"sent (no acknowledgement)"`). A shot that has no outcome after that (per-shot mode, when the send that runs does not end in time) gives the warning `"OpenGolfSim record N: no outcome: the send did not end before the output closed (0.5 s). FlopShot does not know if OpenGolfSim got this shot."`: the shot is possibly in OpenGolfSim. During `close()` and after it, the bridge ignores each connection status of the output, and `configure` does nothing: no new output starts. If the stop of the output raises an exception, the bridge is closed all the same: `close()` does not raise, it gives the warning `"OpenGolfSim output did not stop: ..."` and each shot without an outcome gets its line. The core handles the messages and the statuses that the bridge gave, after `flush` and after `close()`. The last status of a session has the state `closed`; it keeps the last sent shot, the last error and the last refusal. Thus the session end can take about 1.5 s longer when shots wait (before issue #243: at most 0.5 s without the live analysis, because `flush` ran only with the live analysis). When no shot waits, `flush` returns at once.
- `OpenGolfSimConfig.timeout_s` (connect, write, wait for the answer) is more than 0 and at most `MAX_TIMEOUT_S` (10 s).

## 6. Validation

The adapter rejects:

- negative ball speed;
- negative spin speed;
- text in number fields;
- Boolean values in number fields;
- `NaN` or infinity;
- a non-string or empty host;
- a port outside `1` through `65535`, or a Boolean/float port;
- a non-finite, Boolean, or invalid `timeout_s`.

The adapter (`OpenGolfSimShot`) does not reject launch or spin-axis angles outside the documented `0`–`45` / `-45`–`45` ranges as long as they are finite numbers. The rule of the values (section 4.1) refuses a value out of its plausible range before it comes to the adapter.

## 7. Not on the first plugin

The first plugin does not:

- measure spin;
- send club data unless OpenGolfSim confirms a field;
- replace shot calculation;
- make a hardware false trigger into a shot: a record marked `false_trigger` (by the user or by the tee watcher) and a practice swing (section 4) are not sent;
- send missed shots or incomplete records.

## 8. Send a recorded session (`flopshot-opengolfsim-send`)

The command `flopshot-opengolfsim-send` sends the analysis results of a recorded session to OpenGolfSim. It is an explicit action of the user. It is not the live output: the live output of the app sends only `analysis.json` with `origin` `"live"` (section 4 and [shot-record-format.md §12.9](shot-record-format.md)), and the command does not change that rule. The command uses the rule of the values and the transport of this document: `decide_shot` (section 4.1, with the options of section 8.2) and `OpenGolfSimOutput.send_now`. The code is `flopshot.output.session_send`.

    flopshot-opengolfsim-send <session folder> [--records 3-10] [--host 127.0.0.1] [--port 3111]
                              [--timeout 2] [--gap 5] [--analyse] [--dry-run] [--allow-estimated]
                              [--missing-hla-as-zero] [--spin-if-none RPM]

For each shot record, the command reads the best result of the record: the analysis result with the highest `analysis_version`, then the highest `run` ([shot-record-format.md §12.2](shot-record-format.md); the code is `flopshot.storage.results.best_result`). A file that cannot be read, a file of a later `format_version` and a file whose `analysis_version` is not a version number do not count: the next file then counts, and the line of the record names each file that does not count. A result that the rule of the values refuses (for example `"failed"`) counts: the command does not send an older result in its place. The command sends one shot line for each record, on one connection for each shot.

**Each run sends each selected shot again.** The command keeps no record of what it sent. Two runs on the same records give each shot two times in OpenGolfSim. Use `--records` to send only the shots that are not in OpenGolfSim.

### 8.1 The gates of sections 4 and 7 for a recorded session

Sections 4 and 7 give the gates of the live output. For a recorded session the command applies them as this table tells. Where the table differs from sections 4 and 7, the table is the rule of this command; sections 4 and 7 stay the rule of the live output.

| Gate of the live output (section) | For a recorded session |
| --- | --- |
| Never a `MissedRecord` (4, 7) | Applies: never sent. |
| Not marked `false_trigger` or `bad_capture` (4, 7) | Applies: never sent. |
| Not a `manual` trigger, unless configured (4) | Applies, and stricter: a manual trigger in each letter case (`"Manual"`, `"MANUAL"`) is never sent, and no option sends it. |
| The trigger (not a gate of section 4: the live output sends a record without a trigger or with an unknown trigger word) | Stricter: only the shot triggers `"radar"` and `"mic"` ([shot-record-format.md](shot-record-format.md), section 4) are sent. A record without a trigger or with another trigger word is never sent. The trigger is `trigger` of `shot.json`, else `trigger` of the controller record. |
| The capture checks are not a gate (4) | The same rule: the analysis examined the images, and the value status of the result is the gate. The line of the record shows the failed checks with the same note, for example "capture check failed: radar_data". |
| Never an incomplete record (4, 7) | Does not apply to a record without a controller record: the analysis result decides, and the line of the record shows a note. A missed-shot record and a `.partial` folder are never sent. |
| Only `analysis.json` with `origin` `"live"` (4) | Does not apply. The command sends the best result of section 12.2 with the origin `"live"`, `"replay"` or `"benchmark"`. A result of another origin is not sent. |
| The rule of the values (4.1; the live output sends estimated values by default) | Applies with the options of this command, strict by default: the table of section 8.2. |
| Do not make a hardware false trigger into a shot (7) | Applies through the label false trigger and the trigger rule above. |
| A practice swing is not sent (4) | Does not apply: the command is an explicit action of the user on a recorded session. The line of the record shows the failed checks `ball_seen_a` and `ball_seen_b` in its note. |

### 8.2 Rule of the values

The command uses the rule of the values of section 4.1 (`decide_shot`) with its own options (`session_send.value_rules`): strict by default, because it is an explicit tool. For the spin axis a 0 for the status `"none"` is correct: the spin model gives no axis, and 0 is pure back spin. For the HLA and the spin rate a 0 is not a value, so the command does not send it silently:

| Value | Sent by default | Option |
| --- | --- | --- |
| Ball speed, VLA | `"measured"` only | `--allow-estimated`: also `"estimated"` |
| HLA | `"measured"` only | `--allow-estimated`: also `"estimated"`. `--missing-hla-as-zero`: a record with HLA `"none"` goes with HLA 0. |
| Spin rate | `"measured"` or `"estimated"`, of each method (the spin of the spin model is always `"estimated"`; an estimated spin of the method `"model"` or `"pattern"` gets the note of section 4.1) | `--spin-if-none RPM` (0 to 15000 rpm): a record with spin rate `"none"` goes with this spin rate |
| Spin axis | `"measured"` or `"estimated"`; `"none"` goes as 0. Another status: not sent. | - |
| `result` | `"ok"`. `"failed"` is never sent. | `--allow-estimated`: also `"partial"` (the reader of section 4 sends `"partial"` only with estimated values enabled) |

A value with the status `"measured"` or `"estimated"` must be a finite number (not negative for the ball speed and the spin rate), and in the plausible range of section 4.1. A record that the rule refuses is not sent. Its line tells the reason and the option. A value that the conversion cannot send (for example a ball speed so large that it is not finite in mph) gives a "not sent" line for its record, and the next records follow.

### 8.3 Other rules

- `--analyse` first does the analysis with the code of `flopshot-analyse` for each selected shot record that has no result. That analysis takes the session lock and writes the result files (and the lock file `session.lock`). If an app has the session open and a selected record needs the analysis, the command stops with the exit status 3 and sends nothing. If each selected shot record has a result, `--analyse` does nothing, and the command does not take the lock.
- Without `--analyse` the command only reads. It does not take the session lock and it changes no file of the session.
- `--dry-run` prints each shot line that the command would send, and opens no connection.
- `--gap SECONDS` (default 5, 0 to 60): the wait between two sent shots. No wait after the last shot and none with `--dry-run`. Section 2 tells that two messages in one read buffer give an error; the command uses one connection for each shot, but OpenGolfSim very probably also cannot play several shots that arrive together. **The right gap is not measured on OpenGolfSim yet.**
- If the connection fails (refused, timed out), the command does not try the next records. An answer of OpenGolfSim that refuses one shot (`Code` or `status` 400 or more) does not stop the next records.
- If OpenGolfSim received the shot but its answer is not understood (not JSON, not an object, too long), the line says that the shot was delivered and the answer was not understood. The shot can be in OpenGolfSim: look in OpenGolfSim (`RECENT SHOTS`) before you send that record again. The exit status is 1. The next records follow.
- An error in the handling of one record gives a "not sent" line for that record. The next records and the summary follow.
- The output has one line for each record: the file, the origin, each value with its unit and its status, and the answer of OpenGolfSim; or the reason why the record is not sent. Then a summary. The summary names at most 5 selected record numbers that are not in the session, then their count.

Exit status: 0 when each selected shot record was sent (with `--dry-run`: would be sent); 1 when a selected shot record was not sent, a send failed, a shot was delivered with an answer that is not understood, or a selected record number is not in the session; 2 for a bad argument; 3 when the session cannot be used. The records that are never sent (missed shot, false trigger, bad capture, a trigger that is not a shot trigger) do not change the exit status.

From a synthetic session to OpenGolfSim in three commands (the host README gives the details):

    uv run flopshot-synth session data --seed 7 --shots 3 --scale 0.25
    uv run flopshot-analyse data\<session folder>
    uv run flopshot-opengolfsim-send data\<session folder> --allow-estimated --missing-hla-as-zero

## 9. The control in the capture app (issue #61)

The capture app (`flopshot`) has the tab "OpenGolfSim" in its settings window. The menu "Connection", "OpenGolfSim..." opens it. The code is `flopshot.ui.opengolfsim_panel` and `flopshot.ui.opengolfsim_settings`; [the capture app design](capture-app-design.md), section 10.2, gives the details.

- **Connect and Disconnect** send `SetOpenGolfSim` with `OpenGolfSimConfig(enabled=True)` or `enabled=False`, through the app proxy. The UI thread never opens a socket, never waits on the network and never reads a record file: the rules of section 5 apply. Its only file work for the tab is the write of the small preference store (on Connect and on a change of a switch).
- **Host and port**: default `127.0.0.1` and `3111`, checked with `validate_endpoint`. A bad value sends nothing. Locked while the output is on. A host that is not this computer gives a warning, not a refusal.
- **The rule of the values** (section 4.1): "Send estimated values" is `allow_estimated` (on by default). "When a shot has no spin" is `spin_if_none`: "Do not send" (`"refuse"`, default), "Send a default spin" (`"default"` with `spin_default_rpm`, 0 to 15000 rpm), "Send 0 rpm" (`"zero"`). The tab has no control for `hla_if_none`: an HLA `"none"` goes as 0, and the status shows the note. A change applies at once without a new connection.
- **Status**: from `OpenGolfSimStatus` (`UiEvents.opengolfsim_status`): the connection (off, connecting, connected, disconnected with the reason and the reconnect rule of section 5), the last sent shot, the `result` event, `last_refusal` and `last_error`. A new session clears these texts; the last error goes when the connection is back.
- **The last sent shot** is `OpenGolfSimSnapshot.last_sent_shot` (and `OpenGolfSimStatus.last_sent_shot`), an `OpenGolfSimShotOutcome` of `flopshot.output.integration`: `shot` (the `OpenGolfSimShot` that the bridge gave to the output, in the units of the payload: mph, degrees, rpm, after the rule of the values, for example HLA 0 or the default spin), `ball_speed_mps`, `record` (None for the test shot, `is_test_shot`), `notes` (the notes of that shot), `result` (the `SendResult` of section 5), and from it `sent` and `outcome` (its text, for example "sent: shot echoed"). The bridge keeps the shot in the pending entry of its token and sets the field when the outcome of the shot comes. The tab shows only this field: the values and the notes always belong to the same shot, and a later change of a switch or of `analysis.json` does not change them. `last_test_shot` is the outcome of the last test shot, sent or not (`test_number` counts the test shots of the bridge).
- **Test shot**: the button "Send test shot" sends `TestOpenGolfSim` with 150 mph, VLA 12.5 degrees, HLA 0, spin 2500 rpm, spin axis 0 (the example of section 2). It operates only while connected. It is a real shot for OpenGolfSim (section 4). The click says "Test shot queued"; `last_test_shot` then gives "Test shot sent" with the answer, or "Test shot not sent" with the reason.
- **Start**: the output is off at each start of the app. Only the option `--opengolfsim` of `flopshot` (with `--opengolfsim-host` and `--opengolfsim-port`) turns it on at the start. The output belongs to the session; the app turns it on again for each next session of the same run. The preference store keeps the host, the port and the switches that the user sets in the tab, never the values of `--opengolfsim-host` and `--opengolfsim-port`, and never "on". Issue #61 asks to save the settings; "on" is not saved for safety: the app never connects to OpenGolfSim without an action of the user in this run (Connect or `--opengolfsim`). With `--opengolfsim` and a host that is not this computer, the main window gives a warning.
