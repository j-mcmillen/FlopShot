# Holder for the camera calibration target

This folder contains the print file for a holder of [the camera calibration target](../calibration-target/README.md).
The holder is a foot. Two feet hold the target on the floor or on the mat, at a known angle.
Thus a person can measure the position of the target relative to the enclosure with a tape measure, and the software knows the angle of the target.

![The profile of the foot, with the target in red](calibration-target-holder-profile.png)

## Status

No person printed the holder at this time. No person measured the angle of a printed foot.
The fit of the target on the seat is not examined.

## Dimensions

| Parameter | Value |
| --- | --- |
| Angle of the target | The target leans back 10.0 degrees from the vertical |
| Foot | 75.0 mm long, 96.6 mm high, 20.0 mm wide |
| Seat | 8.0 mm long, for the target of 5 mm. The seat goes down to the rear at 10.0 degrees. |
| Rest | 90.0 mm along the rear face of the target |
| Front face of the foot | Vertical, 9.4 mm high. Measure to this face. |
| Bottom edge of the pattern face | 15.1 mm behind the front face of the foot, 8.9 mm above the floor |
| Centre of the pattern face | 30.9 mm behind the front face of the foot, 98.5 mm above the floor |
| Volume of one foot | 65.0 cm3 |

`holder.json` contains these values for the software.

- The target stands on its long edge (230 mm). Its weight moves it down the seat and against the rest. The foot has no slot, thus there is no clearance that changes the angle.
- No part of the foot is in front of the pattern.
- The centre of the pattern is approximately at the height of the cameras (0.10 m above the mat, [calibration fixture specification](../../software/docs/calibration-fixture-spec.md), section 6.1).

## Files

| File | Contents |
| --- | --- |
| `calibration-target-holder.stl` | One foot. Print two. |
| `calibration-target-holder-profile.png` | The profile of the foot with the target |
| `holder.json` | The dimensions for the software |
| `make_target_holder.py` | Python script that makes all the files and does the checks |

## Print

1. Print two feet.
2. Put the profile on the print bed (the part is then 20 mm high). The angle then comes from the X axis and the Y axis of the printer. The part needs no supports.
3. Use a layer height of 0.2 mm and an infill of 15 % or more (first values).

## Use

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. READ [THE SAFETY DOCUMENT](../../docs/safety.md) BEFORE YOU PUT THE TARGET IN FRONT OF THE UNIT.**

1. Put the two feet on a flat surface, with their front faces on one line and toward the cameras. Put one foot near each end of the target.
2. Put the target on the two seats, on its long edge, with the pattern toward the cameras. Make sure that the rear face of the target touches the two rests.
3. Measure from the bottom front of the enclosure to the front face of each foot with a tape measure.
4. Add 15.1 mm to get the distance to the bottom edge of the pattern face.

If the two distances are different, the target is not square to the enclosure.

## Change the dimensions

1. Open `make_target_holder.py`.
2. Change the values in the section `PARAMETERS`.
3. Run `python3 make_target_holder.py`. The script needs `numpy` and, for the picture, `opencv`.
4. The script makes the files again and does the checks: the mesh is closed, and the centre of mass of the target is above the base. A check that fails stops the script.
