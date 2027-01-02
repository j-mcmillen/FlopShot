# Run sheet: a net session with full swings and a Rapsodo MLM2PRO

Issue #683. This document is for the owner: what to do, in sequence, at a place with a net. The related work has its own issues: the start of the flashes for fast swings (#690, with #643), the request for the reference data after each shot (#691), fast balls with few images (#692), and the session calibration at a new place (#693).

**Status: 2 January 2027.** The numbers of section 2 are calculations with the real camera calibration and the real session calibration of 1 January 2027. Nobody hit a full swing in front of the unit, and nobody put the ball at the recommended place.

## 1. What to bring

- The unit, its power supply, the USB cables, an extension cable, the computer and its power supply.
- The calibration fixture with its four balls, and the board of the camera calibration. The board is necessary only if a camera or a lens moved.
- A tape measure, and tape to mark the place of the unit and of the ball on the mat.
- The tee pegs, and the balls. The MLM2PRO shows spin only with a Titleist or Callaway RPT ball ([FAQ of Rapsodo](https://rapsodo.com/pages/frequently-asked-golf-questions-golf-faq?s=mlm2pro)).
- The MLM2PRO, its tripod, and the phone or tablet with its app. Both charged.

Do not change the firmware or the focus of a lens at the place.

## 2. The place of the ball

### 2.1 Measure it

The app supports a right-handed player only. The player looks at the unit across the ball. The ball flies from the side of camera A to the side of camera B.

1. Put the unit with its face parallel to the target line.
2. Put the ball **0.69 m** from the plane of the two lenses (at a right angle to the face).
3. Put the ball **0.10 m behind camera A**: from the lens of camera A, 0.10 m along the face, against the flight direction. It is then not between the two cameras.

This is the **recommended place** for all the clubs. It is 0.25 m against the flight direction from the place of 1 January 2027.

- Do not go farther than 0.02 m more against the flight: the club head must be in the two pictures before the impact, and the left edge of camera A is then too near.
- 0.05 m less is acceptable (the table). More than that loses images.
- The ball is then at approximately column 240 of 1280 and row 520 of 800 in camera A, and at column 330 and row 480 in camera B.

**Settings for the recommended place.** The ball is hit before the club passes the radar. The default settings then refuse the sound of the impact as too early, and the flashes start when the ball is gone. Use these values on the page `Settings`, section "Flashes", "More settings":

> **TO REPLACE AT THE JOIN (firmware 0.16.0, issue #690). Settings until the main session replaces them:**
>
> | Setting | Value |
> | --- | --- |
> | "Club: learn the distance from the shots" | Off |
> | "Club: distance from the radar to the impact" (`impact_offset_mm`) | 0 |
> | "Club: ignore a sound before the impact" (`mic_early_us`) | 15000 |

With these settings, the microphone must hear the impact: without its signal, the flashes start too late for each club. A loud sound up to 15 ms before the predicted impact can start them too early. These values are a calculation (section 2.4).

### 2.2 The number of ball pictures

Each cell gives camera A / camera B, of 8 flashes. The first flash is 2 ms after the launch: the microphone hears the impact after approximately 2 ms. The flight is along the target line. The flash period is that of firmware 0.15.1: 3.5 ms for the chip, 2.0 ms for the other clubs.

| Place against the flight, from the place of 1 January | Driver on a peg (70 m/s, 11 degrees) | Mid iron (54 m/s, 17 degrees) | Wedge, short iron (40 m/s, 28 degrees) | Chip (25 m/s, 12 degrees) |
| --- | --- | --- | --- | --- |
| 0 (the fallback) | 2 / 1 | 2 / 2 | 4 / 3 | 4 / 3 |
| 0.10 m | 2 / 2 | 3 / 3 | 5 / 4 | 5 / 4 |
| 0.15 m | 3 / 2 | 4 / 3 | 6 / 5 | 5 / 4 |
| 0.20 m | 3 / 3 | 4 / 4 | 7 / 6 | 6 / 5 |
| **0.25 m (recommended)** | **4 / 3** | **5 / 4** | **7 / 6** | **6 / 6** |
| 0.30 m (the club head is too near to the edge) | 4 / 3 | 5 / 5 | 7 / 6 | 7 / 6 |

- **Direction.** At the recommended place, a launch 6 degrees to the right (toward the unit) gives one image less in some cases: driver 3 / 3, iron 5 / 4, wedge 6 / 5, chip 6 / 5. To the left, the count is the same or one more.
- **Start of the flashes.** Each millisecond later costs approximately half an image. A flash at the launch gives 5 / 4 (driver), 6 / 5 (iron), 8 / 7 (wedge) and 7 / 6 (chip).
- **Flash period.** 1.5 ms in place of 2.0 ms gives 5 / 4 (driver), 6 / 5 (iron) and 8 / 7 (wedge). A period of 1.0 ms is below the limit of 1.5 ms of issue #643, and the images of a wedge and of a chip then touch.
- **The edge.** The driver and the iron leave the picture at the right edge. A wedge leaves it at the top edge at the recommended place.
- **Sharpness.** In the pictures, the ball is 0.68 m to 0.82 m from the cameras. With the design values of the lens (F2.0, focus at 0.58 m), the blur is 0.8 px at 0.70 m and 1.4 px at 0.82 m. Nobody measured the focus of the real lenses at 0.8 m.

### 2.3 What changes for each club

| Clubs | Place | What changes |
| --- | --- | --- |
| Chips (the control) | Recommended | Nothing is lost: 6 / 6 in place of 4 / 3. If the sound of a soft chip is too low, the flashes start too late. |
| Wedges and short irons | Recommended, from the mat | The ball leaves at the top. A tee peg costs 1 to 2 images (5 / 4): do not use one. |
| Mid irons | Recommended, from the mat | Nothing. |
| Driver and woods | Recommended, on the peg | The peg puts the ball 40 mm to 50 mm higher. The count does not change (calculated for 45 mm). The ball is approximately 90 rows higher in the pictures: **set the tee zones again** when you change between the mat and the peg. |

**The fallback** is the place of 1 January 2027: 0.15 m from camera A toward camera B, 0.69 m from the lenses. Use it if the shots at the recommended place have no ball images. Set "learn the distance" on, `impact_offset_mm` 45 and `mic_early_us` 7000 again. It is sufficient for chips and wedges. A driver gives 2 / 1 images there.

### 2.4 Why the settings change

The radar finds the time at which the club passes the radar. The controller adds the distance from this pass to the impact. On 1 January 2027, the launch came 0.4 ms to 4.6 ms after the pass in the direct shots. The place of the ball does not change the pass, but the impact comes 0.25 m earlier on the path of the club: approximately 13 ms earlier for a chip with a club speed of 19 m/s, 7 ms for 38 m/s, and 5 ms for 47 m/s. The correct distance is then approximately -110 mm in the scale of the radar. Firmware 0.15.1 permits 0 to 400 mm, and it refuses a sound that comes more than 7 ms before the prediction.

**An idea that nobody tried:** turn the unit approximately 20 degrees toward the target, and keep the distance between the ball and the radar. The calculation gives similar counts (driver 5 / 3, iron 7 / 5, wedge 8 / 6), and the distance from the pass to the impact stays. But the beam of the radar turns too, away from the club that comes. Nobody knows if the radar then finds the swing in time. Do not start the session with it.

## 3. The sequence at the place

1. **Safety.** The strobe is infrared: you cannot see it. Nobody puts the eyes nearer than 100 mm to the emitters. The unit is beside the ball: make sure that the club cannot touch it, and that no ball comes back from the net to it.
2. **The unit.** Put it on a stable surface at its place (section 2.1). Keep direct sunlight off the ball and the lenses. Mark the place with tape.
3. **Power and USB.** Connect the power supply, then the controller and the two cameras. Start the app.
4. **A session in capture mode.** Select "Capture mode". Give the name, the clubs and the ball. Switch on the request for the reference data after each shot (issue #691).
5. **Page `Setup`, steps 1 to 4.** The connection is done. The two pictures are sharp, and the rotation is correct. The camera calibration of 2 January 2027 is valid while no camera and no lens moved.
6. **Session calibration.** Put the fixture with its arrow "TARGET" toward the target. Its reference point must be 0.60 m to 0.65 m from camera A and in the two pictures: on 1 January, the tries at 0.665 m or more failed (issue #693 has the newest guidance). The fixture does not have to be at the place of the ball: it gives the direction of the target line and the level. Take it away after the calibration.
   - If it fails, do it again 2 or 3 times, a little nearer. Then **continue without it**: the app records each shot, and the frames of the tries stay in the session folder.
   - Do not move the unit after it. If the unit moves, do it again.
7. **The ball.** Put a ball at the recommended place. Set the tee zones, then switch the tee watcher on. Check the settings of section 2.1.
8. **The number of the ball pictures.** Step 7 of the page `Setup` tells it for the ball that it sees. The small button "Shot: iron" in that row selects the shot: chip, wedge, iron, driver. Compare it with section 2.2. Move the ball only if the text tells a move of more than 0.05 m, then set the tee zones again. Without a session calibration there is no text: use the tape measure and the columns of section 2.1.
9. **The MLM2PRO.** Put it behind the ball on the target line, in front of the net, level, and aimed at the target. Rapsodo gives 6.5 to 8.5 feet (2.0 m to 2.6 m) behind the ball, 7.5 feet (2.3 m) for the club data, and 8 feet (2.4 m) from the ball to the net ([FAQ](https://rapsodo.com/pages/frequently-asked-golf-questions-golf-faq?s=mlm2pro), [alignment article](https://rapsodo.com/blogs/golf/aligning-and-leveling-your-rapsodo-mlm2pro-for-club-data)).
   - **Open point:** the manual itself was not read. Check there the distance, and the height of the device relative to the mat.
   - Select the indoor or net mode, the correct club and the ball type in its app.
   - **Aim the two devices at the same target.** A difference of the aim is a constant difference of the launch direction.
   - **Open point:** nobody operated the two devices together. Before the first hit, arm FlopShot with the MLM2PRO on, and swing no club for one minute. If FlopShot records shots, the two radars possibly disturb each other. Switch the MLM2PRO off and compare.
10. **Hit.** Push R, put a ball on the tee, wait for TEE READY, hit. Type the reference data. Give "no reading" if the MLM2PRO did not read the shot: an empty entry and a missed shot are not the same.

Start with 3 chips, then wedges, then irons, then the driver. Select the club in the app each time: the comparison uses it.

## 4. After the first 3 shots

| Check | Good | If not |
| --- | --- | --- |
| Each shot has a record | 3 records, no "MISSED" | The radar or the ball gate: see section 5. |
| The ball images of a chip | 5 or more in each camera | See the two rows below. |
| The flag `ball_left_picture` | It names only late flashes, for example 7 and 8 | It starts at flash 2 or 3: the ball is too far in the flight direction, or the flashes start late. |
| What started the ball flashes (`ball_start` in `shot.json`) | `mic` | `predicted` at the recommended place: the sound came too early for the setting, or it was too low. Examine `mic_early_us`. |
| The ball speed | Within some per cent of the MLM2PRO | Do not correct anything at the place. Record more shots: the comparison comes later. |
| The launch direction | Near the value of the MLM2PRO, or a constant difference | A constant difference is the aim. Write it down, do not turn the unit. |

Do the same check again after the first wedge, the first iron and the first driver. The driver gives 3 to 4 images in each camera at most.

If three shots in sequence at the recommended place have no ball image in flight, go to the fallback (section 2.3).

## 5. When something fails

**Rule: continue to hit, and keep the records.** A record has the pictures, the radar data and the times. `flopshot-analyse` can analyse the session again later, with a newer program. Thus a wrong value on the screen is not a lost shot. Lost are only: a shot without a record, a ball outside the pictures, and reference data that nobody typed.

| Problem | Do this |
| --- | --- |
| The session calibration fails | Continue without it. Do not move the unit. Try again in a pause, also at the end. The later analysis of these shots is the subject of issue #693. |
| No trigger for a swing | Check that the strobe is armed and that TEE READY shows. Then key M (missed shot), and go on. |
| No ball image | The settings of section 2.1, then the fallback of section 2.3. |
| The tee watcher does not see the ball | Set the tee zones again: the ball is on a peg, or it moved. |
| A camera or the controller is lost | Push Esc. Check the cable. Use "Connect again" on the page `Setup`. If it stays lost, end the session and start a new one: the records stay. |
| The unit moved | Push Esc. Put it back to the tape, then do the session calibration again. |
| The reference data is for the wrong shot | Use the shot browser. Write the shot number of the MLM2PRO in the note if you are not sure. |
| The values are far from the MLM2PRO | Do not change settings between shots. Write down when you changed something. |

**At the end:** do one more session calibration at the same place if the first one was not good. End the session in the app. Copy the complete session folder to a second disk before you analyse it. Do not delete a record.
