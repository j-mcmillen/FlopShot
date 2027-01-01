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

## 2.1 The `result` event, and the shot that it belongs to (issue #577)

From the help pages only, not examined with the real program. The end of this section tells what must be checked.

The [Developer API page](https://help.opengolfsim.com/desktop/apis/) (read again on 30 December 2026) tells: "When a shot is completed in the simulator, the Developer API will send a result event with some details about the shot." The event goes "to any active TCP connection". The page gives this example:

```json
{"type":"result","data":{
  "result":{"carry":196.06776428222656,"height":18.728025436401367,"roll":6.482479572296143,"total":202.54876708984375,"lateral":-0.07558325678110123},
  "club":{"name":"5W","id":"5W","distance":205},
  "shot":{"ballSpeed":135,"verticalLaunchAngle":11.100000381469727,"horizontalLaunchAngle":1.2000000476837158,"spinAxis":-2.5,"spinSpeed":4800},
  "sessionId":22}}
```

- **The help pages tell that the unit is the metre.** The page tells: "at the time of writing result data will always be stored/sent in meters". This is a statement of the help pages, not a checked fact. The event itself has no unit. Thus the app keeps the number as OpenGolfSim sent it, without a conversion, and the play screen does not show it yet (see the end of this section).
- **There is no identifier of the shot.** A `shot` message has no field for an identifier, and the page gives no meaning for `sessionId`. The app does not use it.
- **The sequence proves nothing.** The app waits for the echo of a shot, not for its result. Thus a second shot can go before the first result comes. OpenGolfSim also gives a result for a shot that the app did not send, for example with its mouse control or from another program.
- **The time proves nothing**, for the same reasons.
- **The five values of `data.shot` prove the link, if the real event has the form of the example.** This rests on one example of the help pages, not on a test with the real program. The [code example](https://help.opengolfsim.com/desktop/apis/examples/) of the help pages sends 135, 11.1, 1.2, -2.5 and 4800. The example of the event has these values as 32-bit floats.

**The rule** (`OpenGolfSimBridge`, `flopshot.output.integration`). The app compares the five values as 32-bit floats, without a tolerance. A result belongs to a record only when all these conditions are true. In each other case the result has no record: the app does not guess.

1. `data.shot` has the five values, and each one is a finite number.
2. They are the values of a shot that this session gave to the output. A shot that OpenGolfSim does not have (the kinds `not_sent`, `closed`, `dropped` and `refused` of section 5) does not count.
3. All the shots with these values are of the same record. Two records with the same values, or a record and a test shot with the same values, prove nothing.
4. One of these shots has no result yet. Each sent shot takes one result.

| Case | Record of the result |
| --- | --- |
| Two shots, then their results, in each sequence | The record of each one |
| A result that comes late, after the next shot | The older record |
| A result before the echo of its shot | Its record |
| A result after a reconnect, or after the output was off and on again | Its record. A result that OpenGolfSim sends while there is no connection does not come to the app. |
| A record that was sent two times ("send again") | The record, for the two results. A third result has no record. |
| A shot that was made in OpenGolfSim | None, if its values are not equal to those of a sent shot that has no result yet |
| OpenGolfSim plays a sent shot one more time | None, after the result of the sent shot came. If that result was lost (no connection), the result of the replay takes its place: the two results have the same values. |
| A test shot | None |
| A shot of an earlier session | None, if its values are not equal to those of a sent shot that has no result yet |
| A result while the output is off | The app does not read it |
| A result without `data.shot` | None |

A shot that was made in OpenGolfSim, or a shot of an earlier session, can thus take the place of a sent shot with equal values. This is acceptable: the carry then comes from the same five values.

**What the core gives.** `OpenGolfSimStatus.last_result` is the last result, as before. `last_result_record` is its record, or null. `RecordSend.carry_m` (in `sends`, section 9) keeps the carry of each record as OpenGolfSim sent it (metres, as the help pages tell), thus a result of the next record does not remove it. After "send again" it is the carry of the newest attempt that has a result. If more than one attempt of the record has the same values, a result with these values counts for the newest of them: the result does not tell the attempt, and the values are the same. A carry that is not a finite number, that is negative or that is more than 1000 is not used, and the record keeps the carry that it had. Its result still names the record (`last_result_record`), because the five values prove the link, not the carry. A carry of -0.0 is 0.

**Not examined with the real program** (issue #435):

- If the real event has `data.shot`, and if its values are exactly the sent values. The live test of 9 December 2026 wrote down only the names of the distances, with `apex` where the help page has `height`. Thus the real event can be different from the help page. If the values are not there or are not exact, each result has no record, and no record gets a carry.
- If the distances are really in metres. To check it, compare one `carry` of a result with the screen of the program (the same shot, and the unit that the screen shows).

**The play screen does not show the carry before this check** (owner decision of 30 December 2026). The tile CARRY shows "not available: not checked with OpenGolfSim yet" while the output is on. When one real result line confirms the two points above, the tile can be switched on: set `SHOW_OPENGOLFSIM_CARRY` in `flopshot.ui.shot_panel` to `True` and change its tests. Which unit the tile then shows (metres or yards) is a decision of the owner. With the switch on, the present code shows the number as sent, with the mark "m, from OpenGolfSim".

If `data.shot` is not usable, the app needs one thing from OpenGolfSim: a field of the `shot` message that comes back in its `result`.

## 3. Not confirmed (requires directional sign test)

| Item | Current status | Test to confirm |
| --- | --- | --- |
| Horizontal launch angle sign | Examined with one shot (11 December 2026, [vision-frames.md §10.2.1](vision-frames.md)): a shot with `HLA -3.61` went to the left of the target line (lateral distance −18 yd on the shot panel). Thus negative is to the left, the same sign as FlopShot, and the output does not change the sign. This is one shot: a shot with a positive angle was not sent. An earlier Practice Range test with `HLA 0`, `spin 0` returned `lateral: 20.32` (likely range aim/wind offset), so one lateral value alone is not a calibration. | Run the shots `HLA +5` and `HLA 0` of the spaced sign test of `vision-frames.md` §10.2 in Practice Range. |
| Spin-axis sign | Not examined. The shot of 11 December 2026 had `spinAxis 0`. | Run the shot `spinAxis +10` of `vision-frames.md` §10.2 in Practice Range. |

## 4. FlopShot values and integration (`#59`)

- **The live output sends the result of the live analysis.** The app analyses each shot record after the storage writer finished it, and writes `analysis.json` with `origin` `"live"` ([capture app design](capture-app-design.md), section 16.1, issue #90). The core gives the record to the output only when that file is on the disk. With the option `--no-live-analysis` no live result exists, and each shot record gives the status "not sent: no live analysis result (analysis.json)". The option `--opengolfsim` of the headless runner (`flopshot-record --opengolfsim`) turns the live output on; a bad `--opengolfsim-host` or `--opengolfsim-port` gives an argument error. In the capture app, the section "OpenGolfSim" of the page `Settings` and the option `--opengolfsim` of `flopshot` turn it on (section 9). To send recorded or synthetic shots, use the command of section 8.
- **The calibration of the live result.** The live analysis uses the stored camera calibration and the session calibration (capture app design, section 16.1, issue #411). Two states are different. **No camera calibration applies:** the shot has no ball values (since analysis 0.19.0, issue #627), and nothing goes to OpenGolfSim (owner decision of 31 December 2026, section 4.1). **Only the session calibration is missing:** the shot has no HLA, and this state does not block the send (owner decision of 25 December 2026). The rules of section 4.1 still apply: an HLA `"none"` is sent as 0, and an estimated value is sent only with `allow_estimated`. In the two states the main window shows a warning that stays while the output is on (capture app design, section 10.1).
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
  - The practice swing rule of the live output (`practice_swing_reason` of `flopshot.output.integration`). A record is a practice swing when both are true: (a) no camera saw the ball in flight: the capture checks `ball_seen_a` and `ball_seen_b` both do not pass; (b) the result does not show a moved ball with certainty: the quality flag `one_camera`, `few_ball_images` or `ball_images_disagree` (issue #627) applies to the ball ([shot-record-format.md §12.6](shot-record-format.md)). The analysis can take parts of the club for ball images: such a result has estimated values that the rule of section 4.1 accepts.
  - The automatic false-trigger report of the tee watcher, when the ball is still on the tee after the shot ("still_there", [capture app design](capture-app-design.md)): a record marked `false_trigger` is not sent.
- **Details of the practice swing rule.** The rule comes after the rule of the values, thus a refusal for the values keeps its reason. A check that is not in the list `checks.results` did not pass (also when the list is empty). A record without that list has no information about the ball: the rule does not apply to it. A flag whose `keys` have none of `ball_speed_mps`, `vla_deg` and `hla_deg` does not count (`one_camera` of the club points only). A lost radar record alone never stops a shot. An analyzer of the app that gives a `ShotResult` object gives no flags: the rule does not apply to that result. Known limit: `ball_seen_a` and `ball_seen_b` do not find a slow ball ([capture app design](capture-app-design.md), section 13), thus a chip, a pitch or a putt is not sent when its result has one of the three flags.
- **A failed capture check gives a note**: one note with the names of all the failed checks, in the order of `checks.results`, for example "capture check failed: radar_data". The note names the required checks and the other checks, each one time; an entry whose name is not a text is not named. If no failed check has a name but the verdict is not `"pass"` (a damaged record), the note is "capture verdict: fail" (with the verdict of the record). A check that does not apply to the shot counts too: `detection_before_impact` fails for each shot that the microphone started. The code is `failed_capture_checks` and `capture_check_note` of `flopshot.output.integration`. The note is the last note of the shot (`OpenGolfSimShotOutcome.notes`).
- **Live `analysis.json` rule**: When reading from disk, send only `analysis.json` with `origin == "live"`, with the rule of the values below.

### 4.1 Rule of the values (live output)

The code is `flopshot.output.shotvalues` (`decide_shot`, `ValueRules`). The command of section 8 uses the same code with its own options (section 8.2). `OpenGolfSimConfig` gives the options of the live output:

| Value status | Sent by the live output |
| --- | --- |
| `result` | `"ok"`. `"partial"` only with `allow_estimated`. `"failed"`: never. |
| The camera calibration | A result without one is never sent, and no option changes this (owner decision of 31 December 2026, issue #627). The output reads it from the flag `no_camera_calibration`, or from `calibration_id` `null` in a file without the flags. The reason: "the result has no camera calibration: calibrate the cameras for the next shots". Such a result with values comes from an analysis before 0.19.0. |
| Ball speed, VLA | `"measured"`. `"estimated"` only with `allow_estimated`. `"none"`: not sent. |
| HLA | `"measured"`. `"estimated"` only with `allow_estimated`. `"none"` (no session calibration applies): sent as 0, with the note "direction not measured: sent as 0" (`hla_if_none` `"zero"`, the default; `"refuse"` does not send). |
| Spin rate | `"measured"`. `"estimated"` only with `allow_estimated`, except two methods that go in both positions of the switch: the spin of the spin model (method `"model"`), because it is the only spin of a ball that is not marked, with the note "spin rate from the spin model (model, estimated)"; and the spin measured from a marked ball (method `"pattern"`, Vision 8), with the note "spin rate measured from the marked ball (pattern, estimated)" (owner decision of 18 December 2026, issue #308: the measured value is sent as the model value would be). An estimated spin rate of another method is not sent with the switch off. This exception trusts the `method` field of the file. The plausible ranges below apply as before: for example a measured spin axis of more than 45 degrees is not sent. `"none"` (no club selected, an unknown club name, the putter): the spin policy `spin_if_none`, see below. |
| Spin axis | `"measured"` or `"estimated"`: an `"estimated"` spin axis is sent in both positions of the `allow_estimated` switch. `"none"`: sent as 0 (pure back spin, the rule of the spin model). Only the debug log tells it: this is the one replacement without a note for the user. Another status: not sent. |

- **`allow_estimated`** (one switch). The default is ON: most shots are estimated today. Off: a shot goes only when the ball speed and the VLA are `"measured"`, and the HLA and the spin rate are `"measured"` or absent under the rules of the table.
- **`spin_if_none`** (the decision of the owner is open). Three choices: `"refuse"`: do not send, the reason is "no spin: select a club"; `"default"`: send `spin_default_rpm` (default `DEFAULT_SPIN_RPM`, 3000 rpm, a guess near the spin of a driver); `"zero"`: send 0. The default is `"refuse"`: the one constant `DEFAULT_SPIN_IF_NONE` sets it. **After a bounce on the mat** (the flag `ball_bounced`, issue #627) this option does not apply: the spin rate and the spin axis are always sent as 0, with the note "after a bounce the spin is always sent as 0". This is the rule for each choice, and also if the result has a spin (owner decision of 31 December 2026). The command `flopshot-opengolfsim-send` (section 8) has the same rule.
- **A shot after a bounce on the mat** (the flag `ball_bounced`, issue #627) has estimated values: the ball speed, the VLA and the HLA of the flight after the bounce. It goes with the rules for estimated values above, and always with the note "the ball bounced on the mat: the values after the bounce".
- **Plausible ranges.** A shot with a value out of its range is not sent, and the reason names the value: ball speed more than 0 and at most 100 m/s (`MAX_BALL_SPEED_MPS`: more than any golf shot); VLA -10 to 60 degrees (the help pages give 0 to 45; a live test accepted 50); HLA -45 to 45 degrees and spin axis -45 to 45 degrees (the help pages, [vision-frames.md §10.1](vision-frames.md)); spin rate 0 to 15000 rpm (`MAX_SPIN_RPM`). The ranges apply also to a result of an analyzer of the app.
- **A file that cannot be read.** An `analysis.json` that is not JSON, or that has a whole number that is too large for a 64-bit float, is not sent. The reason is "analysis.json is not JSON (...)" or "analysis.json cannot be read (...)".
- **The labels of now.** The record goes to the output when its live analysis ends, some seconds after the record is complete. The core gives the record with its labels of that time. Thus a label "false trigger" or "bad capture" that comes in between stops the send (decision of the user of 25 December 2026). This applies to the keys and to the automatic report of the tee watcher.
- **A shot that does not go is visible.** Each shot record that is not sent gives one status text (`OpenGolfSimSnapshot.last_refusal`, the event `OpenGolfSimStatus.last_refusal`) and one message with the reason, for example "OpenGolfSim record 3 not sent: the spin rate is none: no spin: select a club." A missed-shot record, a false trigger, a bad capture and a manual trigger stay quiet (debug log only). A sent shot shows the notes of the rule in its status text, in its message and in `notes`.
- **The messages with the note of the capture checks** (section 4), if a capture check failed:
  - a sent shot, after the notes of the rule: "OpenGolfSim record 3: sent: shot echoed; capture check failed: radar_data.";
  - each "not sent" message of a record that the gate of section 4, the rule of the values or the practice swing rule refuses, after its reason: "OpenGolfSim record 3 not sent: the ball speed is none; capture check failed: ball_seen_a, ball_seen_b." and "OpenGolfSim record 3 not sent: practice swing: the ball did not move (no ball image in camera A or B; analysis flags: one_camera, few_ball_images); capture check failed: ball_seen_a, ball_seen_b."

  The message of a shot that the output took but did not send (the send failed, the queue dropped it, or the output closed) does not have the note, and also not the notes of the rule. The notes of such a shot are in the send state of the record (`RecordSend.notes`: the tooltip of the header of the record and of the history row, section 11) and in the event of the send (section 12.1). The message of an analyzer that raises an exception does not have the note.

## 5. Transport rules

- Default host: `127.0.0.1`.
- Default port: `3111`.
- Each TCP write sends one JSON object and one newline, spaced from previous writes.
- The adapter uses a finite socket timeout and bounded queue (`max_queue`, dropping oldest queued shots when full).
- In persistent session mode, the worker maintains a socket, sends `device` status (`ready`/`busy`), receives `player`/`result` events, and reconnects automatically without blocking the capture core. It gives each event when it arrives, also when the event comes in the same read as the echo of a shot or directly before the end of the connection (issue #601). In two cases a `result` is still lost: it comes in the same read as an answer to the shot that is not understood (the worker then closes the connection and discards the data that it did not examine), or the app closes the output directly after the echo, before the worker gives the event.
- **Reconnect rule (persistent mode).** After each loss of the connection (OpenGolfSim closes it, a read or write error, connect refused, connect timed out) the next connect waits. The first wait is `reconnect_s` (`RECONNECT_INTERVAL_S`, 2 s). Each further failure in a row doubles the wait, up to `reconnect_max_s` (`RECONNECT_MAX_S`, 15 s). A connection that lasted `STABLE_CONNECTION_S` (5 s) or more resets the wait to `reconnect_s`. Thus, when OpenGolfSim starts after FlopShot, the connection comes within 15 s plus one connect time-out.
- **Status on a change only.** The worker gives one `"connected"` when the connection comes, and one `"disconnected: <reason>"` when it goes or when the first attempt fails. A failed attempt while the state is already "disconnected" gives no status. The bridge gives one message to the user for each such change.
- **A shot does not wait for the back-off.** If there is no connection when a shot is next, the worker makes one connect attempt at once. If that attempt fails, or the connection is lost before the shot line is written, the shot is not sent (`"send failed (not sent): ..."`). A shot causes at most one extra attempt.
- **No polling (persistent mode).** A connected worker with no work waits for data from OpenGolfSim and for its wake socket, at most `IDLE_WAIT_S` (1 s). The wake socket is a UDP socket on `127.0.0.1` with a free port. It is not connected and sends only to its own address: the output makes a connection only to OpenGolfSim. `submit`, `set_device_status` and `close` send one byte to it, so the worker continues at once. This send never waits: when the buffer is full, bytes that wake the worker are there already. A byte from another program on the computer has no effect other than one more turn of the loop. A new wake socket sends one byte to itself. If the byte does not arrive in `WAKE_TEST_S` (0.2 s), for example because security software blocks UDP, or if the system gives no socket, the worker uses no wake socket: it looks for new work each `IO_SLICE_S` (0.1 s). The worker closes the wake socket at its end.
- The persistent socket is non-blocking. Each wait of the worker during a connect, a write or the wait for an answer is at most `IO_SLICE_S` (0.1 s) and the worker examines `close()` after each wait. Thus the worker ends within about 0.1 s after `close()`, also while it waits for an answer (a name look-up of a host name can take longer).
- A connect or socket-write failure gives `"send failed (not sent): ..."`, with one exception: in per-shot mode, a connection that is reset or aborted gives `"send failed: ..."` (the kind `failed`, see below). A connect without an answer (refused or timed out; on Windows a refused local port can time out) gives a plain text with the technical reason after it: `"disconnected: no answer from 127.0.0.1:3111 (is OpenGolfSim running?) [timed out]"`, and the same text in the `"send failed (not sent): ..."` of the shot.
- **One outcome for each shot.** `submit` gives the shot a token (the bridge gives its own). Each shot gets exactly one `SendResult`, and `on_shot_status(token, result)` names the token. The bridge finds the record by the token, not by the place in a list. Without `on_shot_status` the text of the result goes to `on_status`, and the drop warning names the token in its text.
- **The result of a send** (`SendResult`) has a kind (`kind`), the text for the user (`text`) and the answer of OpenGolfSim to a sent shot (`answer`, for example "shot echoed"). A reader uses the kind, never the start of the text. The kinds (`SendKind`) are: `sent` (`"sent..."`), `refused` (OpenGolfSim refused the shot), `failed` (the shot is possibly in OpenGolfSim: an answer that is not understood; in per-shot mode also a connection that is reset or aborted, during the write too; in the bridge also no outcome before the output closed), `not_sent` (the shot line did not go out completely: for example no connection, or a fault during the write, in persistent mode each fault, in per-shot mode each fault that is not a reset or an abort, for example a time-out; a part of the line is then possibly written), `closed` (the output closed before the write) and `dropped` (`"send warning: queue full, dropped oldest queued shot"`, not sent).
- **The texts of OpenGolfSim are cleaned** (`clean_text`). A text of an answer that goes into a `SendResult` has 200 characters or fewer (`MAX_ANSWER_CHARS`): a longer text is cut and ends with "...". A character that UTF-8 cannot write (half of a surrogate pair, which is correct JSON) becomes "?". Without this, the event of the send is not written (section 12.1).
- **No write after `close()`.** The worker examines `close()` immediately before it writes a shot (after the spacing wait; in per-shot mode after the connect), under the lock of `close()`. After `close()` returns, no shot write starts. A shot that is not written for this reason, and each queued shot that `close()` drops, gives `"send failed (not sent): output closed"`.
- A JSON refusal (`status >= 400` or `Code >= 400`) gives the kind `refused`, and invalid JSON gives the kind `failed`. The text of both is `"send failed: ..."`. In the code, a refusal is the exception `ShotRefused`, a subclass of `ConnectionError`. After a refusal the persistent connection stays.
- A successful write with no response before timeout gives `"sent (no acknowledgement)"`. In persistent mode, a connection that is lost after the write gives the same result.
- A send failure does not change a shot record or stop capture recording.
- The callbacks (`on_status`, `on_event` and `on_shot_status`) may be called from the worker thread, or from the thread that calls `submit()` (a shot that the full queue drops) or `close()`.
- `OpenGolfSimOutput.close(timeout_s)` drops unstarted queued shots, stops the worker and waits at most `timeout_s` for it (`0`: no wait). The worker gives `"closed"` last.
- **Non-blocking rule.** The core thread calls the bridge (`OpenGolfSimBridge`): `configure` (the command `SetOpenGolfSim`), the delivery of a record and of an `analysis.json`, `send_again` (section 12.2), `send_test_shot` (the command `TestOpenGolfSim`), the device status (`set_device_status`, section 10), `set_played` (section 13), `record_send` and `snapshot`. None of these calls waits on the network or on the worker thread: they only put work in the queue of the worker. `configure` retires the old output with `close(0)`: its daemon worker ends by itself (persistent mode: within about 0.1 s; per-shot mode: after the send that runs). The bridge ignores each later status of a retired output, except the outcome of a shot: it gives the message, the send state and the event of its record (an outcome after "off" is "not sent: output closed", level info). The retire-and-start sequence of `configure` is one step: a second `configure` from another thread waits for it (no network wait is in it). At the app end, `OpenGolfSimBridge.close()` waits at most `CLOSE_WAIT_S` (0.5 s) for the worker.
- **The session end (issue #243).** Each shot that the bridge gave to the output gets exactly one outcome that the user sees, also the last shots before the end. At each session end, with and without the live analysis, the core waits at most `OGS_END_FLUSH_S` (1 s) for the shots in the queue (`flush`), then it calls `OpenGolfSimBridge.close()`, which waits at most `CLOSE_WAIT_S` (0.5 s) for the worker. `close()` stops the output first and still takes the outcomes of the shots: a shot in the queue gives `"send failed (not sent): output closed"`, and the shot on its way gives its true outcome if the worker ends in `CLOSE_WAIT_S` (persistent mode: a shot that waits for its answer gives `"sent (no acknowledgement)"`). A shot that has no outcome after that (per-shot mode, when the send that runs does not end in time) gives the warning `"OpenGolfSim record N: no outcome: the send did not end before the output closed (0.5 s). FlopShot does not know if OpenGolfSim got this shot."`: the shot is possibly in OpenGolfSim. During `close()` and after it, the bridge ignores each connection status of the output, and `configure` does nothing: no new output starts. If the stop of the output raises an exception, the bridge is closed all the same: `close()` does not raise, it gives the warning `"OpenGolfSim output did not stop: ..."` and each shot without an outcome gets its line. The core handles the messages, the statuses and the send events (section 12.1) that the bridge gave, after `flush` and after `close()`. The last status of a session has the state `closed`; it keeps the last sent shot, the last error and the last refusal. Thus the session end can take about 1.5 s longer when shots wait (before issue #243: at most 0.5 s without the live analysis, because `flush` ran only with the live analysis). When no shot waits, `flush` returns at once.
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
                              [--timeout 2] [--gap 5] [--analyse] [--dry-run] [--again]
                              [--allow-estimated] [--missing-hla-as-zero] [--spin-if-none RPM]

For each shot record, the command reads the best result of the record: the analysis result with the highest `analysis_version`, then the highest `run` ([shot-record-format.md §12.2](shot-record-format.md); the code is `flopshot.storage.results.best_result`). A file that cannot be read, a file of a later `format_version` and a file whose `analysis_version` is not a version number do not count: the next file then counts, and the line of the record names each file that does not count. A result that the rule of the values refuses (for example `"failed"`) counts: the command does not send an older result in its place. The command sends one shot line for each record, on one connection for each shot.

**The command skips a shot that the app sent before.** The app writes an event for each send (section 12.1). If a record has an event with the outcome `"sent"`, the command does not send the record. Its line is `record 0003: skipped: sent to OpenGolfSim on <utc> (use --again to send it again)`. When the app sent the shot to another address than the address of this run, the line names the two: `skipped: sent to OpenGolfSim at 192.0.2.7:3111, not at 127.0.0.1:3111, on <utc> (...)`. With the option `--again` the command sends these records too, and OpenGolfSim then has the shots two times. An event with another outcome does not skip the record, also not the kind `"failed"` (the shot is possibly in OpenGolfSim). The line of such a record has the note "the app had a fault in the send of this shot on <utc>: OpenGolfSim possibly has it": look in OpenGolfSim (`RECENT SHOTS`) before you send such a session (`--dry-run` shows the note). If a line of `events.jsonl` or a send event cannot be read, the command gives one warning with their number: a shot that the app sent can then go a second time.

**The limit: the command writes no event for its own sends.** Only the app writes the events, because the app can have the session open and the command does not take the session lock. Thus two runs of the command on records that the app did not send give each shot two times in OpenGolfSim. Use `--records` to send only the shots that are not in OpenGolfSim.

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
| Spin rate | `"measured"` or `"estimated"`, of each method (the spin of the spin model is always `"estimated"`; an estimated spin of the method `"model"` or `"pattern"` gets the note of section 4.1) | `--spin-if-none RPM` (0 to 15000 rpm): a record with spin rate `"none"` goes with this spin rate. Not after a bounce on the mat: the spin is then always 0 (section 4.1) |
| Spin axis | `"measured"` or `"estimated"`; `"none"` goes as 0. Another status: not sent. | - |
| `result` | `"ok"`. `"failed"` is never sent. | `--allow-estimated`: also `"partial"` (the reader of section 4 sends `"partial"` only with estimated values enabled) |

A value with the status `"measured"` or `"estimated"` must be a finite number (not negative for the ball speed and the spin rate), and in the plausible range of section 4.1. A record that the rule refuses is not sent. Its line tells the reason and the option. No option sends a result without a camera calibration (section 4.1). A value that the conversion cannot send (for example a ball speed so large that it is not finite in mph) gives a "not sent" line for its record, and the next records follow.

### 8.3 Other rules

- `--analyse` first does the analysis with the code of `flopshot-analyse` for each selected shot record that has no result. That analysis takes the session lock and writes the result files (and the lock file `session.lock`). If an app has the session open and a selected record needs the analysis, the command stops with the exit status 3 and sends nothing. If each selected shot record has a result, `--analyse` does nothing, and the command does not take the lock.
- Without `--analyse` the command only reads. It does not take the session lock and it changes no file of the session.
- `--dry-run` prints each shot line that the command would send, and opens no connection. It also shows the skipped records.
- The skip comes after the records that are never sent (section 8.1) and before the rule of the values (section 8.2). `--analyse` does no analysis for a skipped record.
- `--gap SECONDS` (default 5, 0 to 60): the wait between two sent shots. No wait after the last shot and none with `--dry-run`. Section 2 tells that two messages in one read buffer give an error; the command uses one connection for each shot, but OpenGolfSim very probably also cannot play several shots that arrive together. **The right gap is not measured on OpenGolfSim yet.**
- If the connection fails (refused, timed out), the command does not try the next records. An answer of OpenGolfSim that refuses one shot (`Code` or `status` 400 or more) does not stop the next records.
- If OpenGolfSim received the shot but its answer is not understood (not JSON, not an object, too long), the line says that the shot was delivered and the answer was not understood. The shot can be in OpenGolfSim: look in OpenGolfSim (`RECENT SHOTS`) before you send that record again. The exit status is 1. The next records follow.
- An error in the handling of one record gives a "not sent" line for that record. The next records and the summary follow.
- The output has one line for each record: the file, the origin, each value with its unit and its status, and the answer of OpenGolfSim; or the reason why the record is not sent. Then a summary. The summary tells the number of the skipped records, if there are any. It names at most 5 selected record numbers that are not in the session, then their count.

Exit status: 0 when each selected shot record was sent (with `--dry-run`: would be sent); 1 when a selected shot record was not sent, a send failed, a shot was delivered with an answer that is not understood, or a selected record number is not in the session; 2 for a bad argument; 3 when the session cannot be used. The records that are never sent (missed shot, false trigger, bad capture, a trigger that is not a shot trigger) and the skipped records do not change the exit status.

From a synthetic session to OpenGolfSim in three commands (the host README gives the details):

    uv run flopshot-synth session data --seed 7 --shots 3 --scale 0.25
    uv run flopshot-analyse data\<session folder>
    uv run flopshot-opengolfsim-send data\<session folder> --allow-estimated --missing-hla-as-zero

## 9. The control in the capture app (issue #61)

The capture app (`flopshot`) has the section "OpenGolfSim" on its page `Settings`. The menu "Connection", "OpenGolfSim..." opens it. The code is `flopshot.ui.opengolfsim_panel` and `flopshot.ui.opengolfsim_settings`; [the capture app design](capture-app-design.md), section 10.2, gives the details.

- **Connect and Disconnect** send `SetOpenGolfSim` with `OpenGolfSimConfig(enabled=True)` or `enabled=False`, through the app proxy. The UI thread never opens a socket, never waits on the network and never reads a record file: the rules of section 5 apply. Its only file work for the tab is the write of the small preference store (on Connect and on a change of a switch).
- **Host and port**: default `127.0.0.1` and `3111`, checked with `validate_endpoint`. A bad value sends nothing. Locked while the output is on. A host that is not this computer gives a warning, not a refusal.
- **The rule of the values** (section 4.1): "Send estimated values" is `allow_estimated` (on by default). "When a shot has no spin" is `spin_if_none`: "Do not send" (`"refuse"`, default), "Send a default spin" (`"default"` with `spin_default_rpm`, 0 to 15000 rpm), "Send 0 rpm" (`"zero"`). The tab has no control for `hla_if_none`: an HLA `"none"` goes as 0, and the status shows the note. A change applies at once without a new connection.
- **Status**: from `OpenGolfSimStatus` (`UiEvents.opengolfsim_status`): the connection (off, connecting, connected, disconnected with the reason and the reconnect rule of section 5), the last sent shot, the `result` event (section 2.1; the tab shows its numbers as OpenGolfSim sent them, without a unit), `last_refusal` and `last_error`. A new session clears these texts; the last error goes when the connection is back.
- **The last sent shot** is `OpenGolfSimSnapshot.last_sent_shot` (and `OpenGolfSimStatus.last_sent_shot`), an `OpenGolfSimShotOutcome` of `flopshot.output.integration`: `shot` (the `OpenGolfSimShot` that the bridge gave to the output, in the units of the payload: mph, degrees, rpm, after the rule of the values, for example HLA 0 or the default spin), `ball_speed_mps`, `record` (None for the test shot, `is_test_shot`), `notes` (the notes of that shot), `result` (the `SendResult` of section 5), and from it `sent` and `outcome` (its text, for example "sent: shot echoed"). The bridge keeps the shot in the pending entry of its token and sets the field when the outcome of the shot comes. The tab shows only this field: the values and the notes always belong to the same shot, and a later change of a switch or of `analysis.json` does not change them. `last_test_shot` is the outcome of the last test shot, sent or not (`test_number` counts the test shots of the bridge).
- **Test shot**: the button "Send test shot" sends `TestOpenGolfSim` with 150 mph, VLA 12.5 degrees, HLA 0, spin 2500 rpm, spin axis 0 (the example of section 2). It operates only while connected. It is a real shot for OpenGolfSim (section 4). The click says "Test shot queued"; `last_test_shot` then gives "Test shot sent" with the answer, or "Test shot not sent" with the reason.
- **The state objects of issue #425.** `OpenGolfSimSnapshot` and `OpenGolfSimStatus` also have these fields (types: `flopshot.output.sendstate`):
  - `link`: `off`, `connecting`, `connected` or `disconnected`. In per-shot mode the last send that made a connection attempt gives it (`connecting` before the first one).
  - `sends`: the send state (`RecordSend`) of the 32 largest record numbers that had an attempt, the oldest first. Each record has one entry, for its last attempt: `pending`, `sent` or `not_sent`, with the kind, the reason, the answer, the notes, the payload and `again` ("send again": not possible, possible, or possible after a question). When OpenGolfSim gave no answer, `RecordSend.answer` is empty. `SendResult.answer` has the text "no acknowledgement" in that case. `carry_m` is the carry that OpenGolfSim sent for the record (section 2.1). After a shot went or possibly went one time, `again` stays "after a question" for each later outcome of that record, and `earlier` tells it after a later attempt ("sent" or "possibly sent"). With the label "false trigger" or "bad capture", `again` is "not possible" until the label goes: the core gives each change of the labels to the bridge (`set_labels`). `OpenGolfSimBridge.record_send` gives the state of each record of the session.
  - `device_status` and `device_reason`: the device status that OpenGolfSim has or gets at the next connect (section 10). The status is null while the output is off, closed or in per-shot mode. A new persistent output starts with the last known status, or with `"busy"`.
  - `played_held`: the output is on and holds the records of a played session back (section 13).

  - `last_result_record`: the record of `last_result`, or null when the link is not proved (section 2.1).

  `OpenGolfSimStatus` has two more fields, which the core fills:
  - `last_record`: the last shot record of the session, also a record without a send state (for example a shot that was made while the output was off). "Send the last shot again" uses it (section 12.2).
  - `last_record_refusal`: why that record cannot be sent now: "false trigger", "bad capture", "manual trigger", "incomplete controller record", "its write or its analysis did not end yet", "it was not written". Empty: it can be sent.

  `state` and `text` keep their meaning. Each change of a send state, and each change of the last record, gives a status. The snapshots of the bridge have a number (`sequence`): when one is older than the last status, the core uses the state of now. Thus an old state never stays in the window. The listener `on_send` of the bridge gets one `SendEvent` for each finished attempt (section 12.1). From the second attempt, the messages show the number of the attempt: "OpenGolfSim record 3 (attempt 2): sent: shot echoed."
- **Start**: the output is off at each start of the app. Only the option `--opengolfsim` of `flopshot` (with `--opengolfsim-host` and `--opengolfsim-port`) turns it on at the start. The output belongs to the session; the app turns it on again for each next session of the same run (only for a session in OpenGolfSim mode; capture mode clears this wish, see "Mode"). The preference store keeps the host, the port and the switches that the user sets in the tab, never the values of `--opengolfsim-host` and `--opengolfsim-port`, and never "on". Issue #61 asks to save the settings; "on" is not saved for safety: the app never connects to OpenGolfSim without an action of the user in this run (Connect or `--opengolfsim`). With `--opengolfsim` and a host that is not this computer, the main window gives a warning.
- **Mode** (issues #138 and #140): the output is off in capture mode. The core turns it off when the mode of the session becomes capture mode, and it refuses `SetOpenGolfSim` with the output on in that mode, with a message. The output can operate only in OpenGolfSim mode. A session that starts in capture mode, and a change to capture mode, clear the wish "output on" of the run: after a later change to OpenGolfSim mode, the user pushes Connect again. The parts of issue #425 obey the same rule. In capture mode: no device status goes (section 10, row 1), the core refuses "Send the last shot again" (section 12.2), and the permission of a played session ends (section 13). The send states of the earlier records stay, as after Disconnect. A record that waits for its analysis at a change of the mode does not go by itself, also when the output is on before the analysis ends. It stays the last shot record: in OpenGolfSim mode the user can send it with "Send the last shot again". The option `--opengolfsim` makes OpenGolfSim mode the mode of each new session of the run (the user can change it in the start-session window) and turns the output on at the start of each new session in that mode. Without the option, the window starts with capture mode selected. A session that the app continues after a crash ([capture app design](capture-app-design.md), section 10.2) uses the mode of its file, also with the option: with `"capture"` or no mode in the file the output stays off, and a message tells the reason and where to change the mode (menu "Session", "Mode"). With `"opengolfsim"` in the file, the rules of a new session in that mode apply. The same rules apply to `flopshot-record --continue` with `--opengolfsim`. That tool cannot change the mode. [The capture app design](capture-app-design.md), section 10.3, gives the two modes.

## 10. The device status (issue #425)

The device status tells OpenGolfSim if a shot can start now: `"ready"` or `"busy"` (the message `device` of section 2). One rule gives it. The user decided the rule on 24 December 2026. The code is `flopshot.output.device_status` (`device_status`, a pure function) and `flopshot.core.ogs_device` (`DeviceTracker`, which keeps the inputs of the rule). The rule reads only: it has no effect on the arm, the ball gate or the shot.

The first row that applies gives the status:

| # | Condition | Status | Reason (text for the user) |
| --- | --- | --- | --- |
| 1 | The output is off or closed, or it is in per-shot mode (no kept connection) | no device message | "output off", "no device status in per-shot mode" |
| 2 | No connection to OpenGolfSim | nothing can go; see "The reconnect" below | - |
| 3 | The controller link is not ready | `busy` | "controller link not ready" |
| 4 | A fault window is open | `busy` | "fault" |
| 5 | Not armed (idle, stopped) | `busy` | "not armed"; "stop not confirmed" for the arm state "stopped" |
| 6 | Bench arm | `busy` | "strobe armed for the bench test" |
| 7 | Armed, not confirmed ("maybe armed": an arm command got no answer) | `busy` | "the arm is not confirmed" |
| 8 | Armed, the tee watcher operates, the ball gate is closed or not known | `busy` | "ball gate closed", "ball gate not known" |
| 9 | Armed, the ball gate is open | `ready` | "armed, ball gate open" |
| 10 | Armed, no gate (the tee watcher is off, or the gate is off) | `ready` | "armed" |

A stop that is not confirmed has the arm state "stopped", thus row 5 applies before row 7. Its reason is not "not armed", because the strobe is possibly armed.

A problem of the tee watcher ("Watch flash not seen", "No watch frames", [capture app design](capture-app-design.md), section 9.2) is not a fault: row 4 does not apply. The app sends `stop`, thus row 5 gives `busy` at once, first with "stop not confirmed", then with "not armed". While the tee watcher operates, the status can be `ready` again only after the next Ready key of the user. If the controller reports an arm that nobody asked for and the tee watcher is off, `ready` can show for a moment before the app sends `stop`.

**The inputs** (`DeviceInputs`) come from the events of the core:

| Input | From |
| --- | --- |
| The output is on, and its mode | The configuration of the bridge (`DeviceTracker.set_output`) |
| The controller link | `LinkStatus.ready`. After a lost link the arm state stays "armed" until the end of the arm time, thus row 3 is necessary. |
| The fault window | `FaultRaised` until `FaultCleared`, or `ArmState.state` "fault" |
| The arm | `ArmState`: `state`, `armed`, `unconfirmed` |
| The tee watcher and the ball gate | `TeeEvent`: `enabled`, `gate`, `gate_known` |

- **The gate at the start of an arm.** The event "armed" comes before the first event with the gate of this arm. When the tee watcher operates, the firmware holds the gate closed from the start of the arm ([controller-link.md](controller-link.md), rule R12). Thus the tracker takes the gate as closed until the controller tells it (row 8). Without this, OpenGolfSim gets a short `ready` at each arm. If the controller told a gate in this arm and tells later that there is no gate, row 10 applies.
- **A gate that is not known counts as closed.** This is the case after `ball present` without an answer, and after a lost link: the firmware can close the gate while the link is lost (a shot, or the end of `ball_hold_s`). It ends with the next gate value of the controller (a `state` record or the answer to `ball present`), also when that value is the same as before. No rule makes the firmware send a `state` record after a reconnect. Thus the status can stay `busy` until the next shot or until the gate closes. Without a gate (row 10) the status is `ready` again immediately after the reconnect.
- **Limit: the arm state after a reconnect.** The rule uses the arm state of the app. If the controller disarmed itself while the link was lost, the app shows "armed" until a record of the controller tells it, or until the end of the arm time. In this time the status can be `ready` although the strobe is not armed: a shot is then not captured.
- **The start.** At the start of a session the status is `busy`: nothing is known yet. The core gives each event to the tracker, also while the output is off. Thus an output that the user turns on later starts with the status of now, for example `ready` while the strobe is armed.
- **Only on a change.** The status goes to OpenGolfSim only when it changes: the worker keeps the last status that it sent on the connection. Two fast changes that give the same status again send nothing. A change of the reason only (for example from "not armed" to "ball gate closed") changes the text for the user, but sends no message.
- **The reconnect (row 2).** While there is no connection, the output keeps the newest status. After each connect the worker sends the status of now first, before a shot, also when the status did not change.
- **A shot in work.** The time from the trigger to the outcome of the send is not an input of the rule: a shot in work does not change the status. The ball gate stays an input in this time. With the tee watcher, the firmware closes the gate at the start of the shot (rule R12), thus row 8 gives `busy` until the gate opens for the next ball. Without a gate, the status stays `ready`.
- **The user interface.** `OpenGolfSimStatus.device_status` and `device_reason` give the status and the reason to the main window. It shows them with the state of the connection (section 11).

## 11. The state in the main window (issue #425)

The main window shows the state of the link and the result of each send. The user does not have to open the settings. The code is `flopshot.ui.status` (the badge), `flopshot.ui.play_screen` and `flopshot.ui.shot_history` (the send state of a record). The data come from the event `OpenGolfSimStatus`.

**The badge.** The top bar has a small badge next to the free disk space. It shows `OpenGolfSimStatus.link`:

| Text | Colour | `link` | When |
| --- | --- | --- | --- |
| `OGS OFF` | Grey | OFF | The output is off, no session operates, or no status came yet. The output is off at each start of the app. |
| `OGS ...` | Grey | CONNECTING | The output is on, and no connection attempt has a result yet. In per-shot mode: no shot was sent yet. |
| `OGS OK` | Green | CONNECTED | The connection is there. In per-shot mode: the last send had a connection. |
| `OGS ERR` | Orange | DISCONNECTED | The connection is lost, or an attempt failed. In per-shot mode: the last send had no connection. |

The texts have seven characters or fewer. Thus the badge always shows all of its text, and the window fits a screen of 1366 x 768 pixels. OFF is grey, not an alarm: a user without OpenGolfSim sees it all the time.

The tooltip of the badge has these lines (a line without data is not there):

- the state in full, with the host and the port, for example "OpenGolfSim: CONNECTED (127.0.0.1:3111)";
- the text of the output (`text`);
- the device status and its reason (section 10): "OpenGolfSim shows: busy (not armed)" with a connection, "At the next connect: busy (not armed)" without one;
- "Last error: ...": the last error of the section "OpenGolfSim" of the page `Settings`. It goes when the connection is back (section 9);
- "Played session: shots held back" (`played_held`, section 13).

While the output is off, the first line tells how to turn it on, and there is no address, no text of the output and no device status. In capture mode the first line tells that the output stays off in this mode, and where to change the mode (section 9, "Mode").

**The send state of a record.** The second line of the header of the record shows the send state of the record that the window shows: the last shot, or the record that the user selected in the history. The text is "OpenGolfSim: " and `RecordSend.text`:

| Text | Colour |
| --- | --- |
| "OpenGolfSim: sending..." | Grey |
| "OpenGolfSim: sent", "OpenGolfSim: sent (no acknowledgement)" | Green |
| "OpenGolfSim: not sent: the spin rate is none: no spin: select a club" | Orange |

A second attempt adds "(attempt 2)". If that attempt did not go but an attempt before it went or possibly went, the text ends with "; an earlier attempt was sent" or "; an earlier attempt was possibly sent". The tooltip gives all of the text and the notes of the shot.

The reports (FALSE TRIGGER, BAD CAPTURE, the ball-gone check) are in the first line: a long text of the send state cannot cut them. In a narrow window the text of the send state shows its start and its colour, and its tooltip gives all of it.

In the history table, the result of a shot record that was not sent has the mark "no OGS" and orange letters. The letters show the state also when the column is too narrow for the mark. A shot that was sent has "sent to OpenGolfSim". A missed-shot record gets no mark: the app never sends it. A shot that went or possibly went in an earlier attempt gets no mark either: OpenGolfSim has it or possibly has it. The tooltip of each row gives the send state and the notes.

- A record without a send state shows nothing. Thus a user who does not use OpenGolfSim sees only the grey badge.
- When the user turns the output off, the records keep the send states that they have.
- An outcome can come after the next record, or during the end of the session. The window changes only the record of that outcome.
- A record that is still "sending..." when the session ended shows "not sent: no outcome before the end of the session".
- A new session starts without send states.

## 12. The record of a send, and "send the last shot again" (issue #425)

### 12.1 The event of a send

The app writes the event `opengolfsim_send` into `events.jsonl` of the session. [shot-record-format.md §6.2](shot-record-format.md) gives its fields: the record, the outcome, the reason, the answer of OpenGolfSim, the values in the units of OpenGolfSim, and the address.

- The app writes one event for each attempt, when the attempt has its outcome. A shot that waits in the queue has no event yet. At the session end, each shot gets its outcome and its event before the app closes the session.
- An attempt that sent nothing also gives an event: for example no connection, a full queue, or a record that the gate or the rule of the values refused (`kind` `"refused_by_rule"`).
- "Send the last shot again" (section 12.2) gives a new event with the next number in `attempt` and with `again` `true`. The earlier event stays. For a record without an earlier attempt, the event is the first one: `attempt` 1 and `again` `false`.
- The quiet reasons give no event, because the user gets no message for them: a missed-shot record, a false trigger, a bad capture, a manual trigger.
- The test shot gives an event with `record` `null`.
- The command `flopshot-opengolfsim-send` writes no event. It reads the events to skip the shots that were sent (section 8).

The bridge gives the outcome to the core (`on_send`), and the storage writer writes the event (`EventLog.opengolfsim_send`), in order with the other events of the session. `flopshot.output.sendlog` reads the events: `sent_records` gives the last event with the outcome `"sent"` for each record number.

### 12.2 Send the last shot again

The action "Send the last shot again" sends the last shot record of the session one more time. If that record had no attempt (for example the output was off at the shot), the action sends it the first time. The action never uses an older record: the last shot record is `OpenGolfSimStatus.last_record` (section 9). The code of the user interface is `flopshot.ui.opengolfsim_again`. The button is in the tab "OpenGolfSim" (section 9), at "Last shot record", with the record number and its send state ("Record 3: no attempt to send yet." for a record without an attempt). The menu "Connection" of the main window has the same action after "OpenGolfSim..."; its tooltip tells why it is not possible.

- **Never automatic.** Only a click of the user sends a shot again. A new connection, a club selection, a changed setting or a new session never does it.
- **The way of the command.** The click sends `SendOpenGolfSimAgain(record, confirmed)` through the app proxy. `record` is the number that the button showed at the click. The core gives the record and its folder to the bridge, and the bridge does the work (`OpenGolfSimBridge.send_again`). The UI thread and the core thread do not wait on the network (section 5).
- **The records that can go.** The core keeps the last 128 shot records (`OGS_AGAIN_LIMIT`) whose analysis ended since the start of the session in this run of the app, without their images. It also keeps the records from the time when the output was off. A kept record has its labels of now: a record that got the label "false trigger" or "bad capture" after its send does not go again. With `record=None` the command means the newest of these records. The core gives a warning when the output is off, when it does not have the record, and when the write or the analysis of the record did not end yet.
- **What the action sends.** It reads `analysis.json` of the record again, and applies the gate and the rule of the values (section 4.1) with the settings of now. Thus these changes after the shot count: the connection is back, "Send estimated values", and "When a shot has no spin".
- **A club selection after the shot does not count.** The live analysis reads the club label of the record one time, when it calculates the spin of the shot. A later club selection is only for the next shots. A later change of the club label of the record changes the label, not `analysis.json`: no program writes that file a second time. `flopshot-analyse` does not help either: it refuses a session that an app has open, and it writes its result to `analysis_<n>.json` with the origin `"replay"`, which the live output does not read. Thus a shot with the reason "no spin: select a club" gets the same reason again, until the user changes "When a shot has no spin" to a default spin or to 0 rpm. The tooltip of the button tells this.
- **The question.** `RecordSend.again` (`flopshot.output.sendstate`) gives the rule:

| Last attempt of the record | `again` | Action |
| --- | --- | --- |
| None (no attempt yet) | - | Sends without a question (`confirmed=False`). |
| No outcome yet, a record that can never be sent, or a record with the label "false trigger" or "bad capture" now | `no` | Not possible. The tooltip tells why, for example "This record cannot be sent: false trigger." |
| Not sent: the gate or the rule of the values refused the record, OpenGolfSim refused the shot, no connection, output closed, queue full | `free` | Sends without a question (`confirmed=False`). |
| Sent, with an acknowledgement | `confirm` | Question: OpenGolfSim has the record, and a second send gives the shot two times in OpenGolfSim. |
| Sent, without an acknowledgement | `confirm` | Question: the shot is possibly in OpenGolfSim. Look at `RECENT SHOTS` in OpenGolfSim first. |
| A fault during or after the write (`failed`) | `confirm` | The same question, with the fault. |

- The default button of the question is No. Only Yes sends the command, with `confirmed=True`. If the send state of the record changes or a newer shot record comes while the question is open, the app sends nothing and tells it. A record that went or possibly went in an earlier attempt keeps its question, also when its last attempt was not sent.
- **Not possible** also in these cases:
  - the output is off, there is no session, or the session has no shot record yet;
  - the session is in capture mode (section 9, "Mode"). The tooltip and the warning of the core tell the mode;
  - the last shot record cannot be sent now (`last_record_refusal`), for example while its analysis operates;
  - the output holds the shots of a played session back (section 13). The tooltip tells how to permit them.
- **A double click sends one time.** After the click the button is off until the send state of the record changes. If no new state comes in 3 s (`WAIT_MS`), for example because the bridge refused the command, the button is on again and the tab tells it.
- **The attempt number.** The first send of a record is attempt 1. Each "send again" is the last attempt plus 1, and the send state shows it, for example "sent (attempt 2)". Each attempt with an outcome gives one send event (section 12.1).

## 13. A played session (issue #425)

A **played session** is a session that the simulated controller plays from a synthetic session (`--sim --play`). `session.json` of the new session has the synthetic mark ([shot record format](shot-record-format.md), section 6.1). OpenGolfSim cannot see that a shot is synthetic: it plays each shot as a real shot (its shot list, the score of a round).

**Rule: the live output does not send the shots of a played session without the permission of the user.** The permission is `OpenGolfSimConfig.send_played` (default off). While it is off, the output holds each record of a played session back that it would send. The gate, the rule of the values and the practice swing rule (section 4) come first: a record that they refuse has their reason, for example "no spin: select a club". Each other record gets the state "not sent" with the reason "played session (synthetic shots): not sent without the permission of the user", the output gives one warning, and `OpenGolfSimStatus.played_held` is true. The core gives the synthetic mark to the output when it makes the output, thus the hold operates from the first record. The rule has no effect on a real session, and it is not a rule for the test shot (section 9) or for a recorded session (section 8): there the user selects the shots.

Three places turn the live output on. Each gets the permission in its own way:

| Place | Permission |
| --- | --- |
| `flopshot-record --sim --play FOLDER --opengolfsim` | Only the option `--opengolfsim-send-played`. Without it, the tool gives a warning at the start: the shots are not sent, and the option that sends them. With it, the warning tells that each shot goes as a real shot. The option without `--opengolfsim` gives an argument error. |
| The capture app: `flopshot --sim --play FOLDER` with `--opengolfsim` or with Connect on the page `Settings`, section "OpenGolfSim" | A question to the user: "This session is played: the shots are synthetic. OpenGolfSim plays each shot as a real shot (its shot list, the score of a round). Send the played shots to OpenGolfSim?" The default is No. |
| The time test: `python -m flopshot.runner.livetime --opengolfsim-send HOST:PORT` | The option is the permission: its only function is to send the played shots. |

The question of the capture app (`flopshot.ui.opengolfsim_played`):

- It comes one time for each session, when the status has `played_held` for the first time. The output is on at that time, but no played shot went.
- Yes: the app sends `SetOpenGolfSim` with the configuration of now and `send_played` on. A shot that was held back before does not go by itself.
- No: the app sends no command, and a message tells how to permit the shots later: push Disconnect, then Connect. The question then comes again.
- **The permission is for one session and is never stored.** It stays when the user changes a switch of the tab. It is off again after Disconnect, at the end of the session, for each new session and at each start of the app (the same safety rule as for "on", section 9, "Start"). A change to capture mode also ends it: after a later Connect in OpenGolfSim mode, the question comes again.
- An answer after the end of the session or after Disconnect has no effect. The same applies after a change to capture mode. In capture mode the output is off, thus no question comes.
