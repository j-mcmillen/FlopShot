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

## 3. Not confirmed (requires directional sign test)

| Item | Current status | Test to confirm |
| --- | --- | --- |
| Horizontal launch angle and spin-axis signs | Not calibrated on target line. Live Practice Range test with `HLA 0`, `spin 0` returned `lateral: 20.32` (likely range aim/wind offset), so isolated delta sign test of [vision-frames.md §10.2](vision-frames.md) is still needed. | Run the spaced sign test of `vision-frames.md` §10.2 (`HLA +5`, `HLA 0`, `spinAxis +10`) in Practice Range. |

## 4. FlopShot values and integration (`#59`)

- **Shot-result conversion** ([shot-record-format.md §12.9](shot-record-format.md), [vision-frames.md §10.1](vision-frames.md)):
  - `ball_speed_mph = ball_speed_mps / 0.44704`
  - `vertical_launch_angle_deg = vla_deg`
  - `horizontal_launch_angle_deg = hla_deg` (`0.0` if status is `"none"`)
  - `spin_speed_rpm = spin_rate_rpm` (`0.0` if status is `"none"`)
  - `spin_axis_deg = spin_axis_deg` (`0.0` if status is `"none"`)
  - `club_speed_mps` is kept on FlopShot's `ShotResult` model and omitted from the OpenGolfSim FUSE payload.
- **Eligibility**: Only completed `ShotRecord`s that pass required checks and ball-seen checks (`checks.is_real_shot`), are not `manual` triggers (unless configured), and are not marked `false_trigger` or `bad_capture` are sent. Never send `MissedRecord`s or incomplete records.
- **Live `analysis.json` rule**: When reading from disk, send only `analysis.json` with `origin == "live"`, after `ball_speed_mps` and `vla_deg` have status `"measured"` (unless estimated values are explicitly enabled for testing).

## 5. Transport rules

- Default host: `127.0.0.1`.
- Default port: `3111`.
- Each TCP write sends one JSON object and one newline, spaced from previous writes.
- The adapter uses a finite socket timeout and bounded queue (`max_queue`, dropping oldest queued shots when full).
- In persistent session mode, the worker maintains a socket, sends `device` status (`ready`/`busy`), receives `player`/`result` events, and reconnects automatically without blocking the capture core.
- A connect or socket-write failure gives `"send failed (not sent): ..."`.
- A JSON refusal (`status >= 400` or `Code >= 400`) or invalid JSON gives `"send failed: ..."`.
- A successful write with no response before timeout gives `"sent (no acknowledgement)"`.
- A send failure does not change a shot record or stop capture recording.
- `on_status` and `on_event` may be called from the worker thread or from the thread calling `close()`.
- `close()` drops unstarted queued shots and waits for the worker thread so `"closed"` is emitted last.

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

The adapter does not reject launch or spin-axis angles outside the documented `0`–`45` / `-45`–`45` ranges as long as they are finite numbers.

## 7. Not on the first plugin

The first plugin does not:

- measure spin;
- send club data unless OpenGolfSim confirms a field;
- replace shot calculation;
- make a hardware false trigger into a shot;
- send missed shots or incomplete records.
