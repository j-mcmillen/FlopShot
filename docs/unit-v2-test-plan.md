# Test plan of the unit with enclosure version 2

This is the first test of the unit of [the geometry study](../software/docs/unit-geometry-study.md) (issue #621). Status: 31 December 2026, not done. The limits are first values from the study and from the records of 30 December 2026.

Do the steps in this sequence. If a step fails, stop and correct it before the next step.

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. THIS UNIT HAS NO EYE GUARD. KEEP THE EYES OF ALL PERSONS AND ANIMALS 100 MM OR MORE FROM THE EMITTERS WHEN THE UNIT HAS POWER. READ [THE SAFETY DOCUMENT](safety.md).**

## 1. Before you take the present unit apart

1. Do the noise test with the present radar on the board (test A of [the build sheet of the radar board](../hardware/docs/external-radar-wiring.md#noise-test)). You cannot do it later without a new assembly.
2. Install firmware 0.15.1 or later (the flash table of pull request #649). The limits of section 7 are for this table.
3. Write down the software version, the firmware version and the settings of the controller.

## 2. Assembly

1. Build the unit as [the README of enclosure version 2](../hardware/enclosure/README-v2.md#assemble) tells.
2. Measure and write down:

| Measurement | Expected | Pass |
| --- | --- | --- |
| Between the centres of the two lenses | 350 mm | ±3 mm |
| Height of the lens centres above the floor | 146 mm | ±5 mm |
| Middle of the board to the middle of the radar | 120 mm | ±2 mm |
| A push with one finger on each camera | No movement that you can see or feel | - |

## 3. Radar board

1. Do all the checks before power of [the build sheet](../hardware/docs/external-radar-wiring.md#checks-before-power), with the module NOT installed.
2. Install the module. Do the noise test (test B) and compare it with test A. The limits are in the build sheet.

## 4. Position on the floor

1. Put the unit on the floor. The distance from the front of the lenses to the ball is approximately 670 mm. The ball is in front of the middle of the board.
2. Put a mark on the mat for the ball and a straight line of tape through it for the target line. The line is parallel to the rails: measure the distance from the line to the two ends of a rail. Pass: the two distances are equal to 3 mm or better (0.4°).
3. Look at the pictures of the two cameras. Pass: the ball on the mark is fully in the two pictures.
4. If a picture is upside down, set the rotation of that camera to 180.

## 5. Camera calibration

Use an app version that has the field "Camera spacing (mm)" on the page "Camera calibration" (pull request #659). An older version expects 250 mm between the cameras and refuses the correct result of this unit.

1. Let the unit operate for 15 minutes first, so that its temperature is stable (the time is a judgement).
2. Make sure that the 850 nm filters are on the two lenses. Then set the focus. Do not touch the lenses after that.
3. On the page "Camera calibration", set "Camera spacing (mm)" to 350, and the height of the cameras above the mat to the measured value (120 mm with a mat of 26 mm). Without the height, the app asks for places that a board on the mat cannot get, and the pictures have no end. Set "Optics" to "Final (IR filters installed, focus locked)" and set the two check boxes. Make sure that the sizes of the board are the measured sizes.
4. Take the pictures of the board until the page tells that they are enough. The app then calculates and uses the result. The boxes that show where to hold the board are possibly not in the centre: the app expects that the directions of view cross at 0.60 m, and in this unit they cross at approximately 0.79 m (calculated). This has no effect on the result.
5. Make sure that this calibration is active, and write down its values.

If the page refuses the result because of the distance between the cameras, first measure the squares of the board and the distance between the lenses. Do not push "Use ... mm" before that: a wrong size of the squares gives the same difference.

| Value | Pass |
| --- | --- |
| Result | Not refused |
| Baseline | 343 mm to 357 mm (2 %). A warning above 1 % is permitted for this first test: tell it |
| Reprojection error of each camera, RMS | 0.3 px or less |
| Epipolar error, RMS | 0.3 px or less |

7. Do the session calibration with the fixture. Align the fixture with the tape line.
8. **Second calibration at the end of the test.** Do steps 3 to 5 again, but only after the last shot, because the app then uses the new result. The analysis compares the two calibrations. Pass: the baseline changes by 0.5 mm or less, and the rotation of camera B by 0.05° or less. This shows if the frame moves.

## 6. Radar settings

1. Set `impact_offset_mm` to 100. Let the app learn the value. Use `club_auto` 2. Expected: approximately 80 to 105.
2. If the learned value goes below 50 or above 150, stop and write it down. The radar factor is then different from the study.
3. Above 128, the app can warn that `mic_wait_ms` is too short. Follow the warning.

## 7. Shots

Record in the capture app. Use the same ball mark for each shot. Write down the club, and if the ball touched the mat again before the net.

| Shots | Type | Quantity |
| --- | --- | --- |
| 1 to 4 | Chip | 4 |
| 5 to 8 | Pitch, two of them with the lob wedge | 4 |
| 9 to 12 | Half swing with a 6-iron | 4 |
| 13 to 15 | Full wedge | 3 |
| 16 to 18 | Full 6-iron | 3 |
| 19 to 20 | Driver | 2 |

Do shots 13 to 20 where a full swing is safe (the simulator). If this is a different place, do section 4 and the session calibration (section 5, step 7) again there. Do not move or loosen the cameras.

**Full swings are a special condition.** The firmware table of the radar speeds ends at approximately 27 m/s of real club speed. A full swing can thus have wrong flash times. This is not a fault of the geometry: judge the shots 13 to 20 alone, and keep all their radar records. They are the data for the extension of the table.

### 7.1 Limits

| Value | 30 December 2026 (measured) | Expected (calculated) | Pass, shots 1 to 12 |
| --- | --- | --- | --- |
| Shots with a ball speed | 52 of 70 (74 %, two days together; 19 of these only after a bounce) | 100 % | 11 of 12 |
| Shots with a ball speed before a bounce | 33 of 70 (47 %) | 100 % | 10 of 12 |
| Flashes with the ball in the two cameras | - | Chip 6, pitch 7, lob wedge 5, half swing 3 to 4 | Shots 1 to 8: 4 or more in 7 of 8. Shots 9 to 12: 3 or more in 3 of 4 |
| Two or more club images in the two cameras | - | 100 % | 10 of 12 |
| Residual of the fit of one shot | 0.9 px for each axis | 0.9 px | 1.2 px or less (median) |
| Error of the first ball flash | 2.3 ms to 2.7 ms RMS | The same | 3.5 ms RMS or less |
| HLA scatter between two halves of the images of a shot | 0.64° | 0.3° to 0.6° | 0.7° or less |
| Ball after the impact too dark to find | Net grey 20 to 38 | The same | No shot |

For the shots 13 to 20: write down the same values. The target is that the ball is in the two cameras for two flashes or more in 6 of 8 shots (expected: full wedge 4 to 5, 6-iron 3, driver 2).

There is no reference launch monitor in this test. Thus it shows if the unit gives results, and how much they scatter. It does not show if they are correct.

## 8. Send the records for the analysis

1. Close the app.
2. Copy the full session folder (the records, `session.json`, the radar dumps) and the full folder `calibrations`, with the pictures of the board, to the folder that the owner shares between the two computers.
3. Tell the analysis session the names of the new folders. It copies them to its own data folder and does not change the originals.
4. Give also: the measurements of section 2, the noise results, the list of the shots with the clubs, and all that was not normal.

**Do not put shot pictures, records or calibration pictures on GitHub. The repository is public.**

## 9. Decision after the test

- **All limits pass:** the arrangement stays. Next: the extension of the radar table.
- **The calibration changes between the start and the end:** correct the frame before more shots.
- **The ball leaves the pictures too early on one side:** first examine the position of the ball and the turn of the unit. Then change the turn of a camera in the script and print only that camera mount again.
- **The radar noise fails:** shorten the cable and examine the shield, as the build sheet tells.
