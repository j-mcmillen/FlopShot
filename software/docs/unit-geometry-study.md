# FlopShot study of the geometry of the unit: cameras, radar, light and enclosure

## 1. About this document

This document gives the result of the study of issue #621 for a unit with the board of revision N, two cameras and a K-LC2 radar module that is not on the board. It gives the positions, the reasons, the expected accuracy and the items that are not proved.

Status: 31 December 2026. **The arrangement is calculated. No person built or tested it.** The test is in [the test plan of the enclosure version 2](../../docs/unit-v2-test-plan.md). The parts are in [enclosure version 2](../../hardware/enclosure/README-v2.md).

Each number has one of these labels:

- **measured**: from the records of real shots of 29 and 30 December 2026, from a calibration, or from a measurement of the owner;
- **calculated**: from the model of section 4;
- **assumed**: a value that no person measured.

## 2. Result

![Positions, seen from behind the unit, and from the top](unit-geometry-study/dimensions.png)

| Item | Value | Permitted change (calculated) |
| --- | --- | --- |
| Cameras | Side by side, 350 mm between the optical centres | ±5 mm |
| Camera A (side of the backswing) | Turned 15° toward the target | ±1° |
| Camera B (side of the target) | Turned 10° back toward the ball | ±1° |
| Tilt of the two cameras | 1° up | ±2° |
| Height of the lenses and of the emitters | 146 mm above the floor, 120 mm above a mat of 26 mm | ±25 mm |
| Ball | In front of the middle of the unit, 670 mm from the lenses | 585 mm to 785 mm; 40 mm to each side |
| Radar | 120 mm from the middle, toward camera A, level with the lenses, no turn, no tilt | ±10 mm (from the radar study, no script here) |
| Radar pin row | Horizontal: the 80° beam is then horizontal | - |
| Frame | Two aluminium rails 2020, 400 mm, one above the other | - |

The permitted changes are for the build. After the build, the camera calibration measures the real positions, and then nothing must move (section 7).

## 3. Decisions of the owner

- The use is a simulator. All clubs count equally, from a chip to a full swing with a driver. The weakest shot type judges an arrangement.
- The distance is 635 mm (25 inches) from the bottom of the unit to the middle of the mat. The mat is 26 mm thick, and the unit is on the floor.
- Right-handed first. The radar can move to the other end of the unit.
- The radar is fixed with screws and inserts. It has no tilt and no adjustment, because an adjustment is a source of error.
- PLA for all the printed parts. Aluminium rails 2020 for the frame.
- No eye guard on enclosure version 2 (section 9).

## 4. Method

- **Camera model.** It uses the measured lenses (calibration of 29 December 2026) and a calculation of the uncertainty of one joint fit of all the ball images, as in the flight fit of pull request #644 (not merged at this date).
- **Check of the model against real shots.** The total number of ball images of the real shots: 132 calculated against 129 real for camera A, and 99 against 98 for camera B. For the moved unit of 30 December it predicted 35 % usable shots; the real result was 30 %.
- **Error of one image.** 0.9 px on each axis (measured, from the residuals of the real shots).
- **Shot types.** Chip, pitch, lob wedge, half iron, full wedge, full 6-iron, driver and low driver. The launch directions are −6°, 0° and 6°. The flash times are those of the table of firmware 0.15.1 (`radar_flash_table`, pull request #649).
- **Usable shot**: four or more ball images, at least one flash with the ball in the two cameras, and the ball at rest in one camera.
- **Radar.** The recorded radar signals of 30 December were used again with the method of the firmware, for different positions of the radar and for faster swings. A faster swing is the same signal with a shorter time. It is not a real fast swing.

The scripts of the camera model are in [the folder of this study](unit-geometry-study/). They need no shot records. See section 11.

## 5. Cameras

### 5.1 Side by side, vertical or diagonal

HLA is the horizontal launch angle. The table gives the calculated standard deviation of one shot with a large timing error of 2.8 ms. Each arrangement has its best aim for the ball in front of the middle, except the present unit and the selected aim.

| Arrangement | Driver, usable | Driver, HLA | Lob wedge, HLA | Two or more club images |
| --- | --- | --- | --- | --- |
| Present unit (250 mm) | 67 % | Not usable | 0.64° | 91 % |
| Side by side, 250 mm, new aim | 91 % | 0.76° | 0.43° | 84 % |
| Side by side, 300 mm | 91 % | 0.66° | 0.39° | 90 % |
| **Side by side, 350 mm** | **91 %** | **0.55°** | **0.31°** | **90 %** |
| Vertical, 350 mm | 91 % | 0.59° | 0.35° | 83 % |
| Diagonal, 350 mm | 91 % | 0.58° | 0.36° | 86 % |
| Side by side, 350 mm, the selected aim (15° and 10°) | 85 % | 0.63° | 0.38° | 90 % |

The selected aim is not the best one in this table. It was selected for a ball that is 40 mm to each side or at another distance, with the smaller timing error of section 5.2. **With a timing error of 2.8 ms, the selected unit loses approximately 15 % of the driver shots.** Thus the timing of the radar is important for fast swings.

- The distance between the cameras is important. The direction is not: the three arrangements of 350 mm are almost equal.
- Side by side is the lowest and the simplest unit, and it sees the club best.
- The new aim is more important than all the other changes. The present unit loses fast balls too early.

### 5.2 Expected accuracy of the selected arrangement

Calculated for 670 mm, one standard deviation, with the timing error of the radar study (1.5 ms to 4 ms, by shot type).

| Shot | Usable | Flashes in the two cameras | Speed | VLA | HLA | Two or more club images |
| --- | --- | --- | --- | --- | --- | --- |
| Chip | 100 % | 6.4 | 0.18 % | 0.08° | 0.25° | 100 % |
| Pitch | 100 % | 7.3 | 0.18 % | 0.09° | 0.33° | 100 % |
| Lob wedge | 100 % | 5.0 | 0.20 % | 0.09° | 0.38° | 100 % |
| Half iron | 100 % | 3.6 | 0.30 % | 0.12° | 0.36° | 100 % |
| Full wedge | 100 % | 4.6 | 0.23 % | 0.09° | 0.31° | 100 % |
| Full 6-iron | 100 % | 3.0 | 0.33 % | 0.13° | 0.45° | 100 % |
| Driver | 100 % | 2.3 | 0.47 % | 0.18° | 0.61° | 86 % |
| Low driver | 100 % | 2.5 | 0.48 % | 0.14° | 0.43° | 86 % |

- **HLA of the driver is the weak value**: approximately 0.6°, and the target is 0.5°. The other shot types are inside the target in this calculation.
- These numbers contain only the random error of the images. The real shots of 30 December, divided into two halves, had a larger scatter: approximately 1.0 % for the speed, 0.21° for VLA and 0.64° for HLA (measured). Expect real values between the two.
- The records contain no full swing with a driver. The rows for fast swings are calculations only.

### 5.3 The position of the ball

- 40 mm to each side and 585 mm to 785 mm lose no shot type.
- 100 mm too far toward the target loses shots: the worst shot type is then usable in 57 % of the cases. Put a mark on the mat.

## 6. Radar

![Position of the radar and effect of the position on the timing](unit-geometry-study/radar-position.png)

- The radar gives a speed that is 1.53 times too low in this position beside the ball line (measured, standard deviation 9 %).
- It finds the club approximately 1.2 m before the impact (measured).
- The timing error of the first ball flash is 2.3 ms to 2.7 ms for the recorded swings. It almost does not change with the position of the radar (the diagram).
- 120 mm is a compromise. There is more time between the pass and the impact, thus the error of the first club flash for a driver decreases from 2.8 ms to 1.7 ms (calculated). There is also free space between the board and camera A.
- **`impact_offset_mm`:** start with 100. The true distance divided by 1.53 is 78. But the app learned 50 at the present position, approximately 40 mm behind the ball, where this calculation gives 26 (measured against calculated): the value also contains the travel time of the sound to the microphone. The same difference gives approximately 100 here. With the image analysis as the reference, the app can learn a value near 80.
- The height of the radar (level with the lenses) is a judgement. The records do not have two heights to compare.

**Limit of the firmware.** The table of the radar speeds ends at approximately 27 m/s of real club speed. Full swings are faster. The table needs an extension with real records of fast swings. This study does not change the firmware.

The wires, the pin table and the checks before power are in [the build sheet of the radar board](../../hardware/docs/external-radar-wiring.md).

## 7. Frame

The camera calibration removes each error of the build. It does not remove a movement after the calibration. Largest effect on a shot when camera B turns by 0.1° after the calibration (calculated):

| Movement of camera B | Speed | VLA | HLA |
| --- | --- | --- | --- |
| Turn to the side | 0.35 % | 0.01° | 0.03° |
| Turn about the direction of view | 0.06 % | 0.07° | 0.16° |
| Tilt | 0.01 % | 0.01° | 0.02° |

Effect of a difference in temperature between the front and the rear of the frame:

| Frame | Difference (assumed) | Speed error |
| --- | --- | --- |
| PLA, 30 mm deep | 5 °C | 0.80 % |
| Aluminium 2020 | 0.5 °C | 0.04 % |

Thus the two cameras, the board and the radar are on two aluminium rails. PLA becomes soft at approximately 55 °C to 60 °C and slowly changes its shape under a load. Do not leave the unit in a hot car or in the sun. Do the calibration again after a print is changed or a camera screw is loosened.

## 8. Light

- 182 real ball images of 30 December: the ball is approximately 38 grey levels above the background when it is near, and 20 when it is far. The background is 1 to 4 (measured).
- The emitters stay level, with no change of the strobe. The strobe limits and the shot safety logic do not change.

## 9. Eye safety

The emitters are 146 mm above the floor and point level to the front. The owner decided on 31 December 2026 to make enclosure version 2 with no eye guard. **Thus nothing on the unit keeps the eyes 100 mm from the emitters. [The safety document](../../docs/safety.md), section 2, tells that the enclosure must make sure of this distance. Version 2 does not fulfil this requirement.** Version 1 also does not fulfil it. The person who uses the unit must keep the distance.

A guard was designed and checked in this study. It kept 102 mm, but 2 of the 12 emitters then had no direct line to the ball. It is not in the files.

## 10. What is not proved

1. The arrangement with real shots, and all the numbers for fast swings.
2. The app and the baseline of 350 mm. The page "Camera calibration" compares the result with 250 mm (`mechanical_baseline_m`) and refuses a difference of more than 2 %. **The page thus refuses each correct calibration of this unit.** The command `flopshot-calibrate solve --baseline-mm 350` is the solution until the app has a setting. See the test plan.
3. The radar speed factor of 1.53 at the new position.
4. The noise of the radar signal with a cable of 200 mm.
5. The position of the optical centre: 21.5 mm in front of the rear face of the camera board. It comes from the calibrations, not from a measurement. The calibration of the new unit measures it again.
6. The temperature of the frame in use.
7. The height of the mat and the free space of the simulator.

## 11. How to make the camera numbers again

The scripts need the Python environment of `software/host`, with its folder `src` in `PYTHONPATH`. They use up to 8 processes. Go to the folder `software/docs/unit-geometry-study` and run:

- `python chosen_layout.py`: the table of section 5.2, also for 585 mm and 785 mm;
- `python arrangements.py`: the table of section 5.1;
- `python tolerances.py`: the permitted changes of section 2 and the tables of section 7.

`cams.py` is the camera model, `layouts.py` is the calculation for the shot types, and `rig.py` is the arrangement with the turn of each camera. The script of the enclosure is `hardware/enclosure/make_enclosure_v2.py`.

The three pictures of this study have no script in the repository. The numbers with the label "measured" and the radar numbers come from shot records that are not public.
