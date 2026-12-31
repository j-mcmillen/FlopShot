# Contract of the flight fit (issue #627)

This document is for the build. The build moves its content to `vision-design.md` and removes it.

## The function

`flopshot.analysis.flight.fit_flight(...)` replaces the steps associate, position and fit for the
ball. It returns a `FlightResult` (frozen dataclass) with three fields:

| Field | Type | Contents |
| --- | --- | --- |
| `association` | `Association` | Flashes, ball at rest, moving ball images with flash numbers, pairs. `club` stays empty: the pipeline fills it as now. No rivals. |
| `positions` | `BallPositions` | One position for each used flash, and the ball at rest |
| `fit` | `BallFit` | With the new fields `model`, `bounce_us` and `image_checks` |

Input: the calibration (cameras and session), the flashes and the flash list of each picture, the
pictures `{(camera, frame): image}`, the detections (only for start points and for the ball at
rest), and the settings. The radar and the microphone are not inputs of the fit. They stay checks
(`FitChecks`), and the microphone stays off by default.

## The values

- `status` "ok" only if the path agrees with the pictures. Else `rejected` or `none` with a `reason`.
- Straight: `t0_us` = `launch_us`; the path starts at the ball at rest.
- Bounce: `t0_us` = `bounce_us`; the velocity is the velocity after the bounce.
- `image_checks` has each predicted ball image that is fully in the picture. The fit does not hide
  an image that does not agree.
- The uncertainty must be honest: the prototype gave values that are too small. Compare with the
  difference between two halves of the images.

## The status of the values

| Case | Best status of ball speed, VLA, HLA |
| --- | --- |
| Straight, all image checks agree | `measured` |
| One or more `off`, or `not_measured` for a clearly visible ball | `estimated`, with the flag `ball_images_disagree` |
| Bounce | `estimated`, with the flag `ball_bounced` |
| One camera only | `estimated` |
| `rejected` or `none` | no value, with a text of the reason |

The two flags are new. The numbers of `off` that reject a fit are settings.

## Compiled code

NumPy is the reference. Rust in `software/host/native` can make it faster with the same result,
as `native.py` tells. No new Python dependency (no SciPy) in the app.
