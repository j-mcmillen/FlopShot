# Run sheet: a net session with full swings and a Rapsodo MLM2PRO

Issue #683. This document is for the owner: what to do, in sequence, before and at a place with a net. The unit has enclosure version 2, which is built on the day before the session. The related work has its own issues: the start of the flashes for fast swings (#690, with #643), the request for the reference data after each shot (#691), fast balls with few images (#692), and the session calibration at a new place (#693).

**Status: 2 January 2027.** The numbers of section 3 are calculations from the design values of enclosure version 2. Nobody built this unit at this date, and no full swing was recorded. The app on the day calculates the numbers again with the real calibrations: **the app is correct if it does not agree with this document.** One exception is the radar (section 3.3).

## 1. After the build of enclosure version 2

Do this at home, before the session. [The test plan of the unit](../../docs/unit-v2-test-plan.md) has the details and the limits.

1. **Before you take the present unit apart:** the noise test of the radar on the board, and the list of the settings (section 1 of the test plan).
2. Build the unit ([README of enclosure version 2](../../hardware/enclosure/README-v2.md)). Measure the distance between the two lenses: 350 mm.
3. **Write down where the radar is.** Case 1: on its own board, 120 mm from the middle toward camera A. Case 2: not moved, on the main board. The settings are different (section 3.3).
4. Set the focus. Then do not touch the lenses, and do not loosen a camera, a mount or a rail screw.
5. **Camera calibration.** On the page `Camera calibration`, set "Camera spacing (mm)" to **350**: with 250, the app refuses this unit. Do the pictures with the board ([camera calibration](calibration.md), section 5.5). Limits: section 5 of the test plan. The camera calibration of 2 January (`cam-2b574ae017b44467`) is for version 1. Make sure that the new one is active.
6. **Session calibration** with the fixture on a flat mat, ball `B1` on the mark of section 3.1. Then end the calibration state (section 4, step 6).
7. **The advice.** Set the tee zones and switch the tee watcher on. Push R. Put a ball on the mark of section 3.1, wait for TEE READY, **do not hit**. Read step 7 of the page `Setup` for the four shots. The text needs the watch flashes of an arm; it stays after Stop. Push Esc before you go to the unit. Compare the numbers with section 3.2. A difference of one image is normal. If it is more, examine the mount and the mark of the ball before the session.
8. **Some chips**, with the settings for the first shots (section 3.3): 5 or more, to find the distance from the radar to the impact. Examine them as in section 5. A fault is easier to correct at home than at the net.

## 2. What to bring

- The unit, its power supply, the USB cables, an extension cable, the computer and its power supply.
- The calibration fixture with its four balls, **and the board of the camera calibration**: a camera can move on the way.
- A tape measure, and tape to mark the place of the unit and of the ball on the mat.
- The tee pegs, and the balls. The MLM2PRO shows spin only with a Titleist or Callaway RPT ball ([FAQ of Rapsodo](https://rapsodo.com/pages/frequently-asked-golf-questions-golf-faq?s=mlm2pro)).
- The MLM2PRO, its tripod, and the phone or tablet with its app. Both charged.
- Something to put under the unit, if the mat of the place is not 26 mm thick: the lenses must be approximately 120 mm above the mat (95 mm to 145 mm is permitted).

Do not leave the unit in a hot car: the printed parts become soft.

## 3. The place of the ball

### 3.1 The mark

The app supports a right-handed player only. The player looks at the unit across the ball. The ball flies from the side of camera A to the side of camera B.

1. Put the unit on the floor. Its rails are parallel to the target line: measure the distance from the line to the two ends of a rail. The two must be equal to 3 mm.
2. The target line is **670 mm** from the front of the lenses.
3. The design mark is on this line, in front of the middle of the unit. **Put the ball 0.10 m from the design mark, against the flight direction** (toward the side of camera A). It is then 75 mm from camera A toward the middle.

Put the fixture of the session calibration at the same place: **ball `B1` of the fixture goes on the mark of the ball** (0.10 m from the design mark), and the arrow `TARGET` points along the flight. The reference point of the fixture is on the mat below `B1`. On the design mark, this point is 0.703 m from camera A, and the solver permits 0.702 m: the calibration can fail there only because of the distance (issue #693). At 0.10 m it is 0.685 m.

### 3.2 The expected number of ball pictures

Each cell gives camera A / camera B, of 8 flashes. The first flash is 2 ms after the launch: the microphone hears the impact after approximately 2 ms. The ball speed and the launch angle are those of the app. **The period is that of firmware 0.16.0, and the speed of the club selects it:**

| Club speed | Period | Usual shots |
| --- | --- | --- |
| 30 m/s (67 mph) or more | **1500 us** | Driver, woods, irons, a fast wedge |
| 25 m/s to 30 m/s (56 mph to 67 mph) | **2000 us** | A slower wedge |
| 10 m/s to 25 m/s | 3500 us | Chips, pitches |

| Ball | Driver on a peg (70 m/s, 11 degrees), 1500 us | Mid iron (54 m/s, 17 degrees), 1500 us | Wedge (40 m/s, 28 degrees), club 30 m/s or more: 1500 us | The same wedge, club below 30 m/s: 2000 us | Chip (25 m/s, 12 degrees), 3500 us |
| --- | --- | --- | --- | --- | --- |
| On the design mark | 3 / 2 | 4 / 3 | 6 / 5 | 5 / 4 | 4 / 4 |
| **0.10 m against the flight** | **4 / 3** | **5 / 5** | **8 / 7** | **6 / 6** | **5 / 5** |
| 0.20 m against the flight | 5 / 4 | 6 / 6 | 8 / 8 | 8 / 7 | 6 / 6 |

- **The lenses** are those of the camera calibration of 2 January (`cam-2b574ae017b44467`). With those of 29 December, some counts differ by one image: the chip has 6 / 5 in place of 5 / 5 at 0.10 m. The new focus of version 2 gives a new calibration, and it can change each number by one image too.
- The controller takes the speed from the radar (1.53 x the radar speed). An estimate that is too low gives 2000 us to a fast club. At 0.10 m, 2000 us gives the driver 3 / 3 and the mid iron 4 / 4. The app knows only the shot type: it takes the ball speed / 1.3 for the club, thus its wedge has a club of 31 m/s.
- The same place is for all the clubs. Nothing is lost for the chips.
- **The driver is the weak shot.** On the design mark, camera B has only two images of it.
- **If the flashes start 1 ms later** (3 ms after the launch), a full swing usually loses one image in one camera or in the two. At 0.10 m: driver 3 / 3, mid iron 4 / 4, wedge 7 / 7 with 1500 us; driver 2 / 2, mid iron 3 / 3, wedge 6 / 5 with 2000 us.
- A build that is wrong by 1 degree or 5 mm, and a launch that goes 6 degrees to one side, change a count by one image at most.
- The ball must not be more than approximately 0.22 m from the design mark: the club head is then not in the picture of camera A before the impact.

| Clubs | What changes |
| --- | --- |
| Chips (the control) | Nothing. A soft chip can be too quiet for the microphone: the flashes then start at the prediction. |
| Wedges and short irons | From the mat. With a peg and 2000 us, camera B has one image less. |
| Mid irons | From the mat. Nothing. |
| Driver and woods | On the peg, 40 mm to 50 mm higher. The count does not change. The ball is higher in the pictures: **set the tee zones again** each time you change between the mat and the peg. |

### 3.3 The radar limits the move

The radar finds the time at which the club passes it. The controller adds the distance from this pass to the impact (`impact_offset_mm`, in the scale of the radar). If the ball is nearer to the side of camera A, the impact comes earlier, but the pass does not change. When the impact comes before the pass, the distance is negative. Firmware 0.16.0 permits -300 to 400; firmware 0.15.1 does not permit a negative value.

Estimates, **with an uncertainty of approximately 15 mm**:

| Ball | Case 1: radar 120 mm from the middle | Case 2: radar not moved |
| --- | --- | --- |
| On the design mark | 88 mm | 33 mm |
| 0.10 m against the flight | 23 mm | -32 mm |
| 0.20 m against the flight | -43 mm | -98 mm |

Where the numbers come from:

- **33 mm is measured, but at another place.** It is the median distance of the sessions of 30 December with enclosure version 1 (32 mm to 36 mm; 103 mm in one session, in which the unit was farther away; [test bench of the radar](radar-detector-bench.md), section 11.7), without the travel time of the sound. The table assumes that the ball was in front of the radar as it is on the design mark of version 2. Nobody measured that.
- **The other numbers are calculated from it.** The radar speed is 1.53 times too low ([unit study](unit-geometry-study.md), section 6), thus a move of 100 mm changes the distance by 65 mm. In case 1, the radar is 84 mm farther from the target: 120 mm in place of 36 mm from the middle.
- The unit study gives 100 mm for case 1 on the design mark, and its method gives approximately 45 mm for case 2. It starts from the 50 mm that the app learned, and that value contains the travel time of the sound (1.4 ms, 17 mm at 12 m/s).

**Thus stop at 0.10 m, also if the page `Setup` shows a larger move.** The page knows only the cameras. When the ball is already at 0.10 m, its text still gives one more move, for example 0.13 m for the driver. Do not follow it: the ball is then 0.15 m to 0.24 m from the design mark, the distance of the radar is negative in the two cases, and the side of the club is near the edge of picture A. The text says "The radar can limit the move." for this reason.

#### The settings for firmware 0.16.0

**These settings come from a model, not from full swings.** No full swing is recorded: the firmware was tested on a computer with recorded chips that were played faster (issue #690, pull request #697). When this was written (2 January 2027), the review of this firmware was not done, and it had not run on the controller. Examine the first records as below.

The names are those of the page `Settings`. Most of them are below "More settings". Change them while the strobe is not armed.

For all cases:

| Setting | Section | Value |
| --- | --- | --- |
| "Club: how the flashes find the impact" (`club_auto`) | Flashes | Radar curve (2) |
| "Flashes for each shot" (`flash_count`) | Flashes | 8 |
| "Time between two flashes" (`flash_period_us`) | Flashes | 1500. The table of section 3.2 replaces it. It applies when the sound of a fast swing comes before the first estimate of the radar. |
| "Speed band: low limit" (`radar_min_hz`) | Trigger | 1050 |
| "Longest wait for the microphone" (`mic_wait_ms`) | Trigger | 200 |

For each case, with the ball 0.10 m against the flight (section "Flashes"):

| Case | "Club: distance from the radar to the impact" (`impact_offset_mm`) | "Club: ignore a sound before the impact" (`mic_early_us`) | "Club: margin after the impact" (`impact_margin_us`) |
| --- | --- | --- | --- |
| **Not known yet: the first shots** | 0 | 15000 | 8000 |
| Case 1, radar at the place of version 2: chips | 35 | 7000 | 5000 |
| Case 1: full swings | 35 | 15000 | 8000 |
| Case 2, radar not moved: chips | -32 | 7000 | 5000 |
| Case 2: full swings | -32 | 15000 | 8000 |

- The 35 of case 1 is the value of the firmware test. It agrees with the estimate of 23 above inside the uncertainty.
- **Find the true distance from the first records.** Take 5 or more shots that have `mic_us` and `club_pass_us`, that do not have `club_fast`, and in which `ball_start` is `mic`. For each shot calculate

      (mic_us - 1400 - club_pass_us) / 1000 x club_speed_mps

  The median is the distance in mm. 1400 is the travel time of the sound in us. Near 35: case 1. Near -32: case 2. If it is another value, type that value, and use the two other settings of the row "full swings".
- **The price of `mic_early_us` 15000:** a false sound up to 15 ms before the predicted impact starts the flashes too early. With a margin of 8000, the flashes start 3 ms later than with 5000 if the microphone hears nothing. For full swings the microphone is necessary: without its signal, the flashes start 6 ms to 9 ms late (median of the model), and at worst more than 100 ms.
- To not change settings between chips and full swings, use the row "full swings" for the two. In the model, it was not worse for the chips.
- "Club: learn the distance from the shots": On. The app can learn a negative value with firmware 0.16.0, and it does not learn from a shot with `club_fast`. This switch is a proposal of this document, not of the firmware test. The formula does not depend on it.

**The way back to firmware 0.15.1:** first set `impact_offset_mm` to 0 or more, also in the unit profile, then write 0.15.1. It refuses a negative value. Its period is 2000 us for all full swings, and it can start the flashes of a full swing very late.

#### What to look at in the first records

The fields are in the file `shot.json`, in the object `controller_record`. The file is in the folder `records\<number>_shot\` of the session folder, for example `%USERPROFILE%\FlopShot\data\<session>\records\0003_shot\shot.json` (the default data root). Open it with a text editor, and do not change it.

| Field | Good | If not | In the app |
| --- | --- | --- | --- |
| `ball_start` | `"mic"` | `"predicted"`: the microphone did not start the flashes. Look at the next two rows. | No, only in the file |
| `mic_us` against `impact_pred_us` | `mic_us` is from 15000 us before the prediction to 8000 us after it (your `mic_early_us` and `impact_margin_us`) | The distance is wrong: use the formula. With `club_fast`, the prediction is not correct, and this row tells nothing. | The radar plot has the mark "impact (mic)". The prediction is only in the file. |
| `mic_early_ignored` | 0 | 1 or more: the controller refused a sound as too early. If `ball_start` is `"predicted"`, it was possibly the impact. | No, only in the file |
| `club_fast` | Absent for a chip. `true` is normal for a fast swing. | `true`: the swing was possibly faster than `club_speed_mps`. Do not use the shot for the formula. | No, only in the file |
| `club_speed_mps` x 1.53 | Approximately the club speed of the MLM2PRO (1 m/s is 2.24 mph). A difference of 10 % to 20 % is normal | Much too low with `club_fast`: normal. Much too low without it: write it down. The factor was measured with chips only. | No, only in the file. CLUB SPEED of the app is the result of the analysis, another value. |
| The flash period: the difference between two values of `flash_us` | 1500 for a club of 30 m/s or more, 2000 for 25 m/s to 30 m/s, 3500 for a chip | 2000 or 3500 for a fast swing: the estimate of the speed was too low. The shot is usable, with fewer images. | The radar plot has the marks "flash", without the number |

**The fallback** is the design mark. Use it if the shots have no ball images in flight, with the distance 90 (case 1) or 33 (case 2), and the other settings of the row "full swings". A driver then has only two images in camera B.

**An idea that nobody tried:** turn the complete unit toward the target in place of the move of the ball. The cameras then see more of the flight, and the distance from the radar to the impact stays almost the same. But the beam of the radar turns too, away from the club that comes. Nobody knows if the radar then finds the swing in time. Do not use it in this session.

## 4. The sequence at the place

1. **Safety.** The strobe is infrared: you cannot see it. Nobody puts the eyes nearer than 100 mm to the emitters. The unit is beside the ball: make sure that the club cannot touch it, and that no ball comes back from the net to it.
2. **The unit.** Put it on a stable surface at its place (section 3.1). Keep direct sunlight off the ball and the lenses. Mark the place with tape.
3. **Power and USB.** Connect the power supply, then the controller and the two cameras. Start the app.
4. **A session in capture mode.** Select "Capture mode". Give the name, the clubs and the ball. Switch on the request for the reference data after each shot (issue #691).
5. **Page `Setup`, steps 1 to 4.** The connection is done. The two pictures are sharp, and the rotation is correct. The camera calibration of section 1 is active. If a camera or a mount moved on the way, do it again now.
6. **Session calibration.** It is necessary at each new place. Put the fixture at the place of the ball (section 3.1): ball `B1` on the mark of the ball, its arrow `TARGET` along the target line. Issue #693 has the newest guidance.
   - **End the calibration state, also after a calibration that failed.** Until then the ball gate stays locked, and TEE READY never comes. Push Esc if the strobe is armed. Take the fixture away. Then push "Leave calibration state..." on the page `Session calibration`, and answer the question with Yes.
   - If it fails, do it again 2 or 3 times, a little nearer to the unit. Then **continue without it**: the app records each shot, and the frames of the tries stay in the session folder.
   - Do not move the unit after it. If the unit moves, do it again.
7. **The ball.** Put a ball at the place of section 3.1. Set the tee zones, then switch the tee watcher on. Check the settings of section 3.3 for your case of the radar: you can change them only while the strobe is not armed.
8. **The number of the ball pictures.** Push R. Put the ball on its mark, wait for TEE READY, **do not hit**. Without an arm, there is no text. Read step 7 of the page `Setup`. The small button "Shot: iron" in that row selects the shot: chip, wedge, iron, driver. If the row cuts the text, hold the mouse on it: the tooltip has all of it.
   - The numbers come from your calibrations. Compare the first numbers with section 3.2.
   - **The text also gives one more move, although the ball is at the correct place. Do not follow it** (section 3.3): do not go farther than 0.10 m from the design mark.
   - The text stays after Stop. Push Esc before you go to the unit.
   - Without a session calibration there is no text: use the tape measure.
9. **The MLM2PRO.** Put it behind the ball on the target line, in front of the net, level, and aimed at the target. Rapsodo gives 6.5 to 8.5 feet (2.0 m to 2.6 m) behind the ball, 7.5 feet (2.3 m) for the club data, and 8 feet (2.4 m) from the ball to the net ([FAQ](https://rapsodo.com/pages/frequently-asked-golf-questions-golf-faq?s=mlm2pro), [alignment article](https://rapsodo.com/blogs/golf/aligning-and-leveling-your-rapsodo-mlm2pro-for-club-data)).
   - **Open point:** the manual itself was not read. Check there the distance, and the height of the device relative to the mat.
   - Select the indoor or net mode, the correct club and the ball type in its app.
   - **Aim the two devices at the same target.** A difference of the aim is a constant difference of the launch direction.
   - **Open point:** nobody operated the two devices together. Before the first hit, arm FlopShot with the MLM2PRO on, and swing no club for one minute. If FlopShot records shots, the two radars possibly disturb each other. Switch the MLM2PRO off and compare.
10. **Hit.** Push R, put a ball on the tee, wait for TEE READY, hit. Type the reference data. Give "no reading" if the MLM2PRO did not read the shot: an empty entry and a missed shot are not the same.

Start with 3 chips, then wedges, then irons, then the driver. Select the club in the app each time: the comparison uses it.

## 5. After the first 3 shots

| Check | Good | If not |
| --- | --- | --- |
| Each shot has a record | 3 records, no "MISSED" | The radar or the ball gate: see section 6. |
| The ball images of a chip | 4 or more in each camera | See the two rows below. |
| The flag `ball_left_picture` | It names only late flashes, for example 7 and 8 | It starts at flash 2 or 3: the ball is too far in the flight direction, or the flashes start late (section 3.3). |
| What started the ball flashes (`ball_start`, only in the file `shot.json`: section 3.3 gives the folder) | `mic` | `predicted` in most shots: the sound came too early for the setting (`mic_early_ignored` in the same file is 1 or more), or it was too low. Examine the settings of section 3.3. |
| The distance from the radar to the impact | The formula of section 3.3 gives your setting, to approximately 15 mm | After 5 shots, type the value of the formula. |
| The ball speed | Within some per cent of the MLM2PRO | Do not correct anything at the place. Record more shots: the comparison comes later. |
| The launch direction | Near the value of the MLM2PRO, or a constant difference | A constant difference is the aim. Write it down, do not turn the unit. |

Do the same check again after the first wedge, the first iron and the first driver. The driver gives approximately 4 images in camera A and 3 in camera B. Look at `club_fast` and at the flash period (section 3.3).

If three shots in sequence have no ball image in flight, go to the fallback (section 3.3).

## 6. When something fails

**Rule: continue to hit, and keep the records.** A record has the pictures, the radar data and the times. `flopshot-analyse` can analyse the session again later, with a newer program. Thus a wrong value on the screen is not a lost shot. Lost are only: a shot without a record, a ball outside the pictures, and reference data that nobody typed.

| Problem | Do this |
| --- | --- |
| The session calibration fails | Continue without it. Do not move the unit. Try again in a pause, also at the end. The later analysis of these shots is the subject of issue #693. |
| TEE READY never comes | The calibration state is possibly active: the ball gate is then locked. Push Esc, take the fixture away, and push "Leave calibration state..." on the page `Session calibration`. If that button does not show, examine the tee zones. |
| No trigger for a swing | Check that the strobe is armed and that TEE READY shows. Then key M (missed shot), and go on. |
| No ball image | The settings of section 3.3, then the fallback of that section. |
| The tee watcher does not see the ball | Set the tee zones again: the ball is on a peg, or it moved. |
| A camera or the controller is lost | Push Esc. Check the cable. Use "Connect again" on the page `Setup`. If it stays lost, end the session and start a new one: the records stay. |
| The unit moved | Push Esc. Put it back to the tape, then do the session calibration again. If a camera moved in the unit, the camera calibration is not valid: do it again at the end, and tell it in the notes. |
| The reference data is for the wrong shot | Use the shot browser. Write the shot number of the MLM2PRO in the note if you are not sure. |
| The values are far from the MLM2PRO | Do not change settings between shots. Write down when you changed something. |

**At the end:** do one more session calibration at the same place if the first one was not good. End the session in the app. Copy the complete session folder to a second disk before you analyse it. Do not delete a record.
