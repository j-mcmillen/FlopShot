# OpenGolfSim shot output

## 1. Purpose

This document gives the host-software contract for the OpenGolfSim output.
The capture app sends one completed shot result to OpenGolfSim on the local network.

## 2. Confirmed protocol (OpenGolfSim documentation)

The items in this section come from the public OpenGolfSim help pages (checked 8 December 2026):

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
| `verticalLaunchAngle` | degrees | Yes | Vertical launch angle (documented range `0` to `45`). |
| `horizontalLaunchAngle` | degrees | Yes | Horizontal launch angle (documented range `-45` to `45`). |
| `spinSpeed` | rpm | Yes for the FUSE object | Total spin speed. |
| `spinAxis` | degrees | Yes for the FUSE object | Spin-axis tilt angle (documented range `-45` to `45`). |

2. `device`: sets the launch monitor status (`"ready"` or `"busy"`):

```json
{"type":"device","status":"ready"}
```

### Server events

The server can send `player` (selected player/club) and `result` (simulated shot outcome) JSON events on the socket.

## 3. Test with real OpenGolfSim

The items in this section are not specified in the OpenGolfSim help pages.
A test with a running OpenGolfSim desktop installation must confirm each item before issue #59.

### 3.1 Confirmed by one test (10 December 2026)

The test used OpenGolfSim 1.21.2 on Windows, on the same computer as the sender.
OpenGolfSim was open on the driving range before the test.
The command was:

    uv run flopshot-opengolfsim-test --send --ball-speed 150 --vla 12.5 --hla -2.5 --spin 2500 --spin-axis -3.2

The test sent one shot. It is one observation, not a repeated test.

| Item | Adapter behaviour | Result |
| --- | --- | --- |
| Framing | One JSON object followed by `\n` per send. | OpenGolfSim accepted the shot and showed the flight of the ball. |
| Acknowledgement of a valid shot | Reads until a `type: "shot"` echo or `status`/`Code` JSON line. | OpenGolfSim replied with a `type: "shot"` echo. The echo had the five values of `shot` with no change. It did not have the key `unit`. |
| Connection lifetime and `device` message | Opens one TCP connection per shot and does not send `{"type":"device","status":"ready"}`. | OpenGolfSim played the shot. A persistent connection and a `device: ready` message were not necessary in this condition. |

The test did not examine the signs of the horizontal launch angle and of the spin axis (section 4).

### 3.2 Not confirmed

| Item | Current adapter assumption | Test to confirm |
| --- | --- | --- |
| Acknowledgement of a refused shot | Reads a `status`/`Code` JSON line, or treats read timeout/EOF after `sendall` as `"sent (no acknowledgement)"`. Public connector reports for OpenGolfSim 1.21.2 describe `{"status":400,"error":...}` refusals. | Send an invalid payload to live OpenGolfSim on port `3111` and inspect the reply. |
| `device` message from the state "Initializing" | Does not send `{"type":"device","status":"ready"}`. | Verify whether OpenGolfSim needs a `device: ready` message to leave "Initializing" when it was not open on the driving range before the shot. |
| `player` and `result` events | Does not read them. | Verify whether `player`/`result` events need a persistent reader. |
| Angle limits | Adapter does not clamp or reject angles outside `0`–`45` or `-45`–`45`. | Send a high-VLA shot (`> 45` degrees) to live OpenGolfSim to see if OpenGolfSim accepts or refuses it. |

## 4. FlopShot first values

Version 1 does not measure spin.
The first plugin therefore sends:

- `spinSpeed`: `0` RPM;
- `spinAxis`: `0` degrees.

The club speed is not part of the first Developer API payload unless OpenGolfSim confirms that a compatible field exists.

The horizontal-launch-angle sign and spin-axis sign need a hardware calibration test.
Until that test occurs, FlopShot sends the values that its shot-calculation model produces.
The documentation must not call these signs calibrated values before a real test.

## 5. Transport rules

- Default host: `127.0.0.1`.
- Default port: `3111`.
- Each TCP send writes one JSON object and one newline.
- The adapter uses a finite socket timeout.
- The adapter does not block the capture core.
- A connect or socket-write failure gives `"send failed (not sent): ..."`.
- A JSON refusal (`status >= 400` or `Code >= 400`) or invalid JSON gives `"send failed: ..."`.
- A successful write with no response before timeout gives `"sent (no acknowledgement)"`.
- A send failure does not change a shot record or stop capture recording.
- `on_status` may be called from the worker thread or from the thread calling `close()`.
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
