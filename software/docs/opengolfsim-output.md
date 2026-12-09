# OpenGolfSim shot output

## 1. Purpose

This document gives the host-software contract for the OpenGolfSim output.
The capture app sends one completed shot result to OpenGolfSim on the local network.

## 2. Confirmed protocol

The public OpenGolfSim Developer API listens on TCP port 3111.
It accepts newline-terminated JSON objects.
Each message sends one shot:

```json
{"type":"shot","unit":"imperial","shot":{"ballSpeed":150.0,"verticalLaunchAngle":12.5,"horizontalLaunchAngle":0.0,"spinSpeed":2500.0,"totalSpin":2500.0,"spinAxis":0.0}}
```

The fields have these meanings:

| Field | Unit | Required by the first plugin | Meaning |
| --- | --- | --- | --- |
| `type` | - | Yes | Must be `shot`. |
| `unit` | - | Yes | `imperial` for the mph and degree values. |
| `ballSpeed` | mph | Yes | Speed of the ball. |
| `verticalLaunchAngle` | degrees | Yes | Vertical launch angle. |
| `horizontalLaunchAngle` | degrees | Yes | Horizontal launch angle. |
| `spinSpeed` | rpm | Yes for the FUSE object | Estimated spin. |
| `totalSpin` | rpm | Optional compatibility field | Same value as `spinSpeed`. |
| `spinAxis` | degrees | Yes for the FUSE object | Estimated spin-axis angle. |

OpenGolfSim sends a JSON acknowledgement after a received shot.
Examples include `{ "status": 200, "message": "Shot received" }` and GSPro-style `{ "Code": 200, "Message": "Shot received successfully" }`.

The source information was checked in public OpenGolfSim repositories and help pages on 8 December 2026.

## 3. FlopShot first values

Version 1 does not measure spin.
The first plugin therefore sends:

- `spinSpeed`: `0` RPM;
- `totalSpin`: `0` RPM;
- `spinAxis`: `0` degrees.

The club speed is not part of the first Developer API payload unless OpenGolfSim confirms that a compatible field exists.

The horizontal-launch-angle sign and spin-axis sign need a hardware calibration test.
Until that test occurs, FlopShot sends the values that its shot-calculation model produces.
The documentation must not call these signs calibrated values before a real test.

## 4. Transport rules

- Default host: `127.0.0.1`.
- Default port: `3111`.
- Each TCP send has one JSON object and one newline.
- The adapter uses a finite socket timeout.
- The adapter does not block the capture core.
- A send failure gives a status event.
- A send failure does not change a shot record or stop capture recording.
- The adapter closes safely when the capture app stops.

## 5. Validation

The adapter rejects:

- negative ball speed;
- negative spin speed;
- text in number fields;
- Boolean values in number fields;
- `NaN` or infinity;
- an empty host;
- a port outside 1 through 65535.

## 6. Not on the first plugin

The first plugin does not:

- measure spin;
- send club data unless OpenGolfSim confirms a field;
- replace shot calculation;
- make a hardware false trigger into a shot;
- send missed shots or incomplete records.
