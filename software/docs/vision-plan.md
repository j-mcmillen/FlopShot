# FlopShot vision software and simulator link: plan

## 1. About this document

This document gives the plan for the vision software and for the link to the simulator software.
It gives a design outline, the milestones and the tasks.
The work is stage 4 and stage 5 of [the critical path](../../docs/critical-path.md).
Each task is an issue on GitHub. One person can do one task.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.
[The glossary](../../docs/glossary.md) gives the technical names.

Values that show "(first target)" are the first targets.
Change them when the camera geometry study and the first real shots give data.

## 2. Status

**Status: draft, revision 4, 11 December 2026.** The owner made the decisions in section 3. The code of Vision 2, Vision 4, Vision 6 and Vision 8, and of tasks of Vision 3, 5, 7 (a part of V7-T3), 9 and 10, is on the main branch. Work after Vision 8 is also on the main branch (state of 29 December 2026): the stream mode of the cameras (issues #512 and #533), the session calibration with frames of the stream mode (#527), the camera calibration with the flashes of the strobe (#528), and club flashes and flash times from the radar speed in the firmware (#504 and #286). The first real shots with the revision N board were recorded on 27 and 29 December 2026. The analysis gave no ball speed for them (issues #523 and #562). Code on the main branch does not mean that a milestone is complete: only the milestones Vision 1 and Vision 2 are closed on GitHub, the "Complete when" of Vision 4 is not met yet, and some issues stay open after their code was merged. The issues on GitHub give the state of each task.

| Revision | Date | Change |
| --- | --- | --- |
| 1 | 8 December 2026 | First version |
| 2 | 8 December 2026 | The results of an independent review of this document |
| 3 | 8 December 2026 | The decisions of the owner after the review of the Vision 1 documents: a smaller distance range, a spirit level on the fixture, an estimated spin from a model, and Vision 12 without the task V12-T7 as a condition |
| - | 9 to 10 December 2026 | Changes without a new revision number: the tee watcher, the shot sets, the profiles, the club model and the result tables of Vision 2 |
| 4 | 11 December 2026 | Design revision (issue #168): only the rows of section 7 that the camera geometry study, the club head model and the design revision made wrong, and one new row |
The design outline in section 4 is not the design. The first milestone writes the design documents.

## 3. Decisions

| Subject | Decision |
| --- | --- |
| Shot data | The software measures the speed of the ball, the vertical launch angle, the horizontal launch angle, the speed of the club and the spin. |
| Method | The software calculates the shot data with geometry from the two calibrated cameras. A different detector can replace the first detector. |
| Trained detector | A trained detector is a later milestone. It replaces the first detector only if the benchmark shows that it is better. |
| Image labels | The app gets a labelling tool. A person marks the ball and the club in the images. |
| Vision language model (VLM) | A VLM can make image labels as an optional function. It is not necessary for the first version. A person examines a sample of its image labels to measure their accuracy. The labeller has one interface and four backends (task V10-T1): the Claude API, the Gemini API, the command line tool Claude Code and the Gemini CLI. |
| Types of shot | Full swings and chips. Putts are later work. |
| Players | Right-handed players only at this time. Left-handed players are later work. The unit is then on the other side of the ball. |
| Distance | The unit is 0.5 m to 0.7 m from the ball. The distance can be different in each session. The session calibration measures it. The owner made the range smaller on 8 December 2026 (it was 0.5 m to 1.0 m): the error model of the vision design shows that the horizontal launch angle does not meet its first target at 1.0 m with two cameras in one enclosure. |
| Data before the board is available | Synthetic images with known shot data. |
| Aim and level | The user puts a 3D-printed calibration fixture on the mat at the start of a session. The mat gets no marks. The fixture has a spirit level. The app asks the user if the mat was made level. If not, the shots get a warning. |
| Light for the session calibration | The firmware gets calibration flashes. They give more light than a watch flash. |
| Movement check | Between the shots, the app finds out if the unit moved. This function is best effort: it gives "not known" if the images do not show a background. |
| Balls for the spin | Balls with a known pattern first. Balls without a pattern are later work. |
| Spin values | The software calculates the spin as OpenGolfSim takes it: a spin speed in RPM and a spin axis in degrees. |
| Estimated spin | Until the software measures the spin, the analysis gives a spin from a model (task V4-T8). This spin always has the status "estimated". |
| Status of a value | The analysis gives each value a status: measured, estimated or none. The OpenGolfSim plugin decides what it sends for each status. |
| Accuracy check | Synthetic shot data, the comparison with the side radar, and the check with the calibration fixture. A session can also have a reference device: a second launch monitor, the Rapsodo MLM2PRO (issue #138). Its values are not true values, and the accuracy check does not use them as a proof. Rapsodo gives 15 values and marks 8 of them as measured (ball speed, club speed, launch angle, launch direction, spin rate, spin axis, club path, angle of attack). The 7 other values, for example the carry, have no such mark: FlopShot calls them calculated. The measured spin needs an RPT ball. Section 7 gives the limits. |
| Sequence | The simulator link and the vision software are parallel work. |
| Persons | More than one person does the work. Each task is small. |
| Computer | The capture app and OpenGolfSim operate on the same Windows computer. |

These decisions of the capture app stay applicable: Windows only, records on the local disk only, no record is deleted, Claude reviews and the author merges.

## 4. Design outline

### 4.1 Where the code is

The capture app design (section 16) gives two record consumers for later functions. This plan uses them.

- **Analysis** (package `flopshot.analysis`). It gets each completed record and calculates the shot data. It writes the analysis result (`analysis.json`) in the record folder. It does not change the raw files.
- **Outputs** (package `flopshot.output`). They get the shot data. The first output is the OpenGolfSim output.

The same analysis code operates in three places: in the app for each live shot, in a command for recorded sessions, and in the benchmark for synthetic sessions.

The cameras have band-pass filters. Thus the cameras see only the light of the strobe. A frame without a flash is dark.

### 4.2 Steps of the analysis

| Step | Input | Output | Notes |
| --- | --- | --- | --- |
| 1. Detect | One frame of one camera | The images of the ball (centre, radius, confidence) and of the club head | The first detector uses a threshold, edge points and a circle fit. |
| 2. Associate | The ball images of the two cameras, the flash times | The flash number of each ball image, and its pair in the other camera | The ball before the impact does not move. It gets the light of all the flashes, thus the analysis finds it in the frame. The object `tee` of the tee watcher gives only an approximate position, and many records do not have it. |
| 3. Position | The pairs, the camera calibration | One position in three dimensions for each flash | If only one camera shows the ball, the radius of the ball image gives the distance. This result is less accurate. It has no measured horizontal launch angle. |
| 4. Fit | The positions, the flash times | The speed and the direction, with an uncertainty | The fit includes gravity. |
| 5. Reference | The direction, the aim and the level of the session | The two launch angles | Only this step uses the position of the unit. |
| 6. Club | The images of the club head | The speed of the club and the time of the impact | The analysis compares them with the radar and the microphone. |
| 7. Spin | The ball images for each flash, the positions | The spin rate and the spin axis | For balls with a known pattern. |
| 8. Quality | All the results | Flags and a confidence for each value | The app does not send a value with a bad confidence as a measured value. |

### 4.3 Calibration

| Type | What it gives | When |
| --- | --- | --- |
| Camera calibration | The lens data of each camera, and the position of camera B relative to camera A | One time, with a printed flat target that the user shows in many positions. It stays correct while the two cameras do not move in the enclosure, the filters are installed and the focus is locked. |
| Session calibration | The aim (the target line), the level, the distance from the unit to the ball, and a check of the camera calibration | At the start of each session, with the calibration fixture. Again when the user moves the unit. |
| Ball position | The position of the ball before the shot | For each shot, from the frame of the shot. |
| Movement check | A warning that the unit turned or tilted after the session calibration | For each shot, automatically, best effort. It does not measure the aim. |

The speed of the ball, the speed of the club and the spin do not use the aim and the level. Only the two launch angles use them.

### 4.4 Session calibration with the calibration fixture

The calibration fixture is a 3D-printed part. The user puts it on the mat at the tee position and points it along the target line.

The fixture:

- It holds three golf balls or more at known positions. The balls are not in one line, and they are at two heights or more. The calibration fixture specification (task V1-T5) gives the design, with four balls.
- It has a spirit level. The session calibration records if the level comes from the mat only, or if the user made the mat level with the spirit level.
- The arrangement of the balls is not symmetric. Thus the app cannot read the direction incorrectly.
- It holds golf balls, thus the fixture does not need a printed mark that shows in infrared light. The first detector finds the balls.
- It does not replace the camera calibration. One view of a small object does not give the lens data.

The sequence:

1. The user puts the fixture on the mat and starts the session calibration in the app.
2. The user arms the strobe: with the Ready key, or with a button of the session calibration whose text tells that it arms (issue #614; the windows do not have it yet). The app never arms by itself.
3. The controller gives calibration frames with calibration flashes. A calibration flash gives more light than a watch flash. The firmware permits a maximum of 40 microseconds for one flash and 16 flashes in one sequence. The task V3-T9 selects the flash pattern and does the exposure calculation of [the safety document](../../docs/safety.md).
4. The app keeps the calibration frames in a calibration record of the session.
5. The fixture solver finds the balls and calculates their positions.
6. The position and the direction of the fixture give the aim, the level and the distance from the unit to the ball. If the distance is not between 0.5 m and 0.7 m, the session calibration fails.
7. The app compares the distances between the balls with the measured dimensions of the printed part. This is a check of the scale and of the two cameras together. A small difference corrects the position of camera B relative to camera A. A large difference tells the user to do the camera calibration again.
8. The user removes the fixture.

**WARNING: THE STROBE FLASHES DURING THE SESSION CALIBRATION. THE USER IS NEAR THE UNIT AT THIS TIME. THE TASK V3-T9 MUST GIVE THE EXPOSURE VALUES AND THE SAFE DISTANCE IN THE SAFETY DOCUMENT BEFORE A PERSON USES THE CALIBRATION FLASHES.**

The ball gate stays closed during the session calibration. The tee watcher can give the status "placed" for one ball of the fixture. Thus the core gets a state "session calibration". In this state the arm manager does not send `ball present`. The state stays until the presence check (`flopshot.calibration.presence`) finds no fixture in the images, or until the user pushes "Leave calibration state..." on the page `Session calibration`.

### 4.5 Movement check

The movement check is a best-effort function.

- It uses objects in the background that do not move. It does not use the mat. A mat that moves does not change the launch angles. A unit that turns or tilts changes them.
- It uses only frames with strobe light: the watch frames with watch flashes, and the frames of the shot.
- If the frames do not show a background, the result is "not known". The app then cannot tell the user that the unit moved.
- The task V3-T11 examines early what the cameras see in the real room.

### 4.6 Detector and image labels

- The detector has one interface: one frame goes in, a list of ball and club observations comes out.
- The first detector uses classical image processing. It also gives the first image labels in the labelling tool.
- The radius of the ball image is approximately 41 pixels at 0.7 m and 57 pixels at 0.5 m (calculated from the lens of 4 mm and the pixel size of 3 micrometres).
- The image labels of a record are in a new file, `annotations.json`. Each image label has a source: `finder`, `human` or `vlm`. The file keeps the history of the changes.
- The trained detector must operate on the computer of the app (CPU or the AMD graphics card) while OpenGolfSim operates.

### 4.7 OpenGolfSim output

The milestone "OpenGolfSim plugin: shot output" contains this work. [The OpenGolfSim output document](opengolfsim-output.md) gives the protocol (issue #57).

The OpenGolfSim help pages (https://help.opengolfsim.com/desktop/apis/, read on 8 December 2026) give this data:

- The Developer API is on TCP port 3111. Each message is one JSON object on one line.
- A `shot` message has the speed of the ball, the two launch angles, the spin rate and the spin axis. It has no field for the speed of the club.
- A `device` message has the status `ready` or `busy`.
- OpenGolfSim sends a `player` event with the club that the player selected.
- OpenGolfSim sends a `result` event after a shot, with the carry, the height, the roll, the total distance and the lateral distance.
- The help pages tell that the vertical launch angle "should be" 0 to 45 degrees, and the horizontal launch angle and the spin axis -45 to 45 degrees.
- The code example tells that a positive spin axis is a hook (left). The help pages do not give the sign of the horizontal launch angle.
- The help pages do not give an acknowledgement line after a shot.

The output sends the shot data of the analysis result. This plan adds no tasks to that milestone. The owner decided that the items for the OpenGolfSim output go in the review comments of pull request #62.

### 4.8 Synthetic shots

A generator makes the two frames of a shot from known shot data.
The known shot data are the speed and the launch angles of the ball, the spin, the speed of the club, the position of the ball and the position of the unit.
The generator writes a session in the shot record format, and a file `truth.json` in each record.

The generator includes these items, because they make a real image difficult:

- An object that does not move gets the light of all the flashes. The ball before the impact, the tee and the mat are much brighter than one image of the ball that moves.
- After the impact, the club head follows the ball and can cover a part of the first images of the ball (section 4.8.1).
- The legs and the shoes of the player are in the image.
- The strobe is at one side, thus the brightness changes across the ball.

The generator also makes the frames of the session calibration, the watch frames and the flat target of the camera calibration.
The app can play a synthetic session as live shots (task V2-T7).
The benchmark uses fixed sets of synthetic shots (section 4.8.1).

#### 4.8.1 Shot sets

Task V2-T4 (issue #72) makes the shot sets. The command is `flopshot-synth sets` (package `flopshot.synth.sets`, `software/host/README.md`).

Rules:

- Each set comes from a fixed seed. Each run gives the same images. The repository has no images: make the sets when you need them.
- Each set is one or more synthetic sessions. `session.json` has the name of the set in `set` of the synthetic mark (shot record format, section 6.1). The benchmark groups the records by this name.
- Each set is at 0.5 m, 0.6 m and 0.7 m. Each distance has the same shot data. Only the noise is different.
- The sets have two sizes. `full`: the counts of the table below, 1280 x 800 pixels. `ci`: 1 to 3 shots for each set and distance, 320 x 200 pixels, for the tests.
- The manifest (`flopshot/synth/sets/manifest.json`) has the sets, the seeds, the counts, the profiles and three hashes for each session: the specification (the same on each computer), the pixels and the files (for each platform). The files hash uses the exact bytes of each file, but for `truth.json` the data with each floating-point number rounded to 6 decimals: the last digits depend on the type of the processor (issue #396). `flopshot-synth sets --verify` checks a set against the manifest. The entry of a measured profile tells the unit (`unit`: `measured`) and the source of its values (`unit_source`). The manifest has the pixel and file hashes of the `ci` size only (Linux, x86-64). For the `full` size it has only the specification hash: one run of the `full` size takes approximately 2 hours (`default`) to 3.5 hours (`study`) for each profile (the measured profiles: an estimate of 1.5 to 2 times the time of `study`; these times do not include the sets `difficult-player` and `full-scene`), thus it is not part of the work of each change. The option `--workers` renders the records in more processes at the same time; the images and the hashes of the complete sessions do not change (after an error the files of the stopped session can be different: `software/host/README.md`). The owner makes the `full` hashes on Windows (issue #169, `software/host/README.md`).
- Each flash pattern of a set is in the range of the exposure calculation of [the safety document](../../docs/safety.md), section 2.4: 8 flashes or fewer for each shot, 1500 µs or more between two flashes.
- The values of the shot data are first values. Change them when real data (issue #138) is available.

Profiles (the camera arrangement and the flash pattern):

| Profile | Cameras | Flash pattern | Status |
| --- | --- | --- | --- |
| `default` | The model default: camera B parallel to camera A, 0.10 m toward the target ([vision frames](vision-frames.md), section 14). Camera A 0.10 m above the mat, opposite the reference point. | 3 flashes, 12 µs, 1500 µs apart (the firmware default until 12 December 2026, [vision design](vision-design.md) assumption A4). 1 flash before the impact, 2 after it. | Not the default profile since 12 December 2026. The name stays: the set names and the session names of this profile have no profile text. |
| `study` (the default) | The arrangement of the owner decision of 10 December 2026: baseline 0.25 m, each camera turned 11.8 degrees toward the other camera (the axes cross 0.60 m in front of the centre of the baseline), the placement of the study ([camera geometry study](camera-geometry-study.md), revision 2) | 8 flashes, 12 µs, 1750 µs apart. 2 before the impact, 6 after it. The pattern that the study selects (section 7.4). | The arrangement is decided. The owner tests this flash pattern first (12 December 2026); the choice of 7 or 8 flashes stays open (section 7). The pattern is in the range of [the safety document](../../docs/safety.md), section 2.4. |
| `study-7` | As `study` | 7 flashes, 12 µs, 2000 µs apart. 2 before the impact, 5 after it. The alternative of the study (section 7.4). | As `study` |
| `measured` | The measured unit of the owner (`flopshot.synth.measured`, issue #219): each camera has its measured lens with the distortion (73 px to 138 px at the corners of the image), and camera B is at its measured position (baseline 245.4 mm, camera A turned 11.7 degrees and camera B 10.7 degrees). The values are those of the stereo calibration of 12 December 2026 with the 850 nm filters. The placement of the study for this rig (`place_rig`): the baseline level and along the target line, the mean direction of the two optical axes level, the left edge of the common view 0.08 m behind the tee. | As `study` | Added on 13 December 2026 (owner decision, issue #219), so that the sets and the benchmark have images of the real lenses. The values are first values: a new measurement changes the images and the hashes of this profile. Not a default profile of the Vision 4 benchmark. |
| `measured-7` | As `measured` | As `study-7` | As `measured` |

The set name of a profile that is not `default` has `-<profile>` at the end: `chips-study`, `chips-study-7`, `chips-measured`, `chips-measured-7`.

A new profile is added after the profiles that exist: the seed of a session has the index of its profile. Thus the two measured profiles did not change the seeds, the specification hashes or the images of `default`, `study` and `study-7`. As for each profile, the shot data of a set are the same, and the flash pattern of `measured` is that of `study` (of `measured-7`: that of `study-7`). The cameras, the placement and the noise are different. Two sets also depend on the view of the cameras: the tee position of `tee-offset` (moved into the common view of the rig) and the added flashes of `difficult-out`. In the profiles with the nominal lens the two cameras have one lens without distortion (focal length 1333.3 pixels, the image centre in the centre of the image).

The set `club-cover` (camera A 0.20 m behind the reference point) has less common view in front of the ball with the measured unit. The set does not change. The common view of the two cameras on the target line ends at these positions in front of the reference point:

| Distance | `study`, `study-7` | `measured`, `measured-7` |
|---|---|---|
| 0.5 m | 0.117 m | 0.096 m |
| 0.6 m | 0.167 m | 0.162 m |
| 0.7 m | 0.194 m | 0.189 m |

Thus at 0.5 m more shots have only 1 moving ball image that is fully in the images of the two cameras. Of the 100 shots of the `full` size at 0.5 m: 10 (`study`) and 20 (`measured`), 19 (`study-7`) and 32 (`measured-7`). At 0.6 m and 0.7 m each shot of each of the four profiles has 2 or more such images. These numbers are from the plan and the geometry (no render).

The impact can come at each time between two flashes: the trigger of the controller is not fixed to the impact. Thus the first flash after the impact comes 100 µs to (the interval − 100 µs) after the impact, from the seed. Only the set `club-cover` has a different value. The impact is the start of the contact of the club and the ball (`times.impact_us` of `truth.json`) in a set with the club head, and `launch_us` in a set without it (shot record format, section 13).

Sets (count: the shots for each distance and each profile; for the moved sets, the sessions):

| Set | Seed | Count `full` / `ci` | Shots | Objects | Used by (the "Complete when" of) |
| --- | --- | --- | --- | --- | --- |
| `full-driver` | 72001 | 100 / 2 | Full swings, `DR` | None | Vision 4 (V4-T7), Vision 5 (V5-T4) |
| `full-woods` | 72002 | 100 / 2 | Full swings, `3W`, `5W`, `7W` in turn | None | Vision 4, Vision 5 |
| `full-hybrids` | 72003 | 100 / 2 | Full swings, `2H` to `6H` in turn | None | Vision 4, Vision 5 |
| `full-irons` | 72004 | 100 / 2 | Full swings, `2i` to `9i` in turn | None | Vision 4, Vision 5 |
| `full-wedges` | 72005 | 100 / 2 | Full swings, `PW`, `GW`, `SW`, `LW` in turn. VLA up to 36 degrees (study item O11). | None | Vision 4, Vision 5 |
| `chips` | 72101 | 100 / 3 | Chips, 5 m/s to 33 m/s, one shot in each equal part of the range. VLA 15 to 45 degrees. Below approximately 28 m/s the ball images overlap with 1500 µs ([vision design](vision-design.md), section 5). Wedges. | None | Vision 7 (V7-T3, V7-T4) |
| `tee-offset` | 72102 | 100 / 2 | Full swings, the ball at X −0.08 m to +0.10 m and Y −0.05 m to +0.05 m from the reference point (fixture frame). X is only in the part where the full ball at rest is in the two images. | None | Vision 4 (V4-T3, V4-T7) |
| `moved-background` | 72103 | 10 / 1 sessions | Sessions of 6 shots (`ci`: 2). After one half of the shots, the unit turns 0.5, −1 or 2 degrees about the vertical through camera A, or tilts 0.5 degrees down. One session in five has no movement. | Background | Vision 3 (V3-T6, V3-T7, V3-T8): the check finds a turn of 0.5 degrees |
| `moved-plain` | 72104 | 10 / 1 sessions | As `moved-background`, without a background. The movement check must give "not known" (section 4.5). | None | Vision 3 (V3-T6, V3-T8) |
| `difficult-glare` | 72105 | 50 / 1 | Full swings | Background with glare patches | Vision 4 (V4-T1, V4-T5, V4-T7) |
| `difficult-round` | 72106 | 50 / 1 | Full swings | Background with round bright objects: 2 far, and 3 on the mat behind the flight of the ball | Vision 4 (V4-T1, V4-T2, V4-T7) |
| `difficult-out` | 72107 | 50 / 1 | Full swings. More flashes after the impact (at the interval of the profile) until a ball image is cut by the edge of an image, or is outside it. 8 flashes at most (the safety range); then a longer interval, in steps of 250 µs, up to 10 000 µs. | None | Vision 4 (V4-T1, V4-T2, V4-T5, V4-T7) |
| `club-cover` | 72108 | 100 / 2 | Full swings. Camera A 0.20 m behind the reference point along the target line (the limit of the placement, [calibration fixture specification](calibration-fixture-spec.md), section 6.1). The first flash 20 µs to 700 µs after the impact: in the contact phase of the club (approximately 450 µs) or soon after it. | Club head, hosel and shaft | Vision 4 (V4-T2, V4-T5 flag `club_overlap`, V4-T7), Vision 6 (V6-T1, V6-T2) |
| `two-images` | 72109 | 100 / 1 | Full swings with only 2 flashes after the impact. The other flashes of the profile come before the impact. | Club head, hosel and shaft | Vision 4 (V4-T2, V4-T4, V4-T5, V4-T7), Vision 6 (V6-T1, V6-T2) |
| `difficult-player` | 72112 | 50 / 1 | Full swings. The ball flies in front of the legs of the player in camera A: the detector can lose the ball images there (issue #414). With two moving images left, the ball speed depends on their flash numbers (issue #415). | The legs and the shoes of the player, and a background. No club head. | Vision 4 (V4-T1, V4-T2, V4-T5, V4-T7) |
| `full-scene` | 72113 | 100 / 2 | Full swings, the clubs `DR`, `3W`, `4H`, `5i`, `7i`, `9i`, `PW`, `SW` in turn. The usual position of the unit and all the flashes of the profile: the scene of a real full swing (issue #416). | Club head, hosel and shaft; the legs and the shoes of the player; background | Vision 4 (V4-T7, reported), issues #414, #415 and #418 |

The full swings of each club have random shot data in the ranges of `flopshot.synth.sets.clubs`. The driver and the 6-iron come from the USGA report R22-01 (launch conditions of golfers of different skill levels): from the slowest group to the professional men. The other clubs are between these values and the TrackMan PGA Tour averages. The horizontal launch angle is −4 to +4 degrees. The spin axis is −12 to +12 degrees.

Limits of the sets:

- **Club cover.** The club model of issue #166 has the loft, the contact time (approximately 450 µs: the ball stays on the face) and the real dimensions of a driver, an iron and a wedge (`flopshot.synth.objects.club`). The club head covers only a part of a ball image, never the full image. It covers a ball image only in a camera that is behind the face plane: approximately 0.04 m to 0.08 m or more behind the ball along the target line (more for a larger loft). In the set `club-cover` (camera A 0.20 m behind the reference point, the first flash in the contact phase or soon after it), the part of the first ball image after the impact that the club head covers (the object truth of the 100 shots of the `full` size, `ball_covered` in `truth.json`):

  | Profile, camera | 0.5 m: median, maximum | 0.6 m: median, maximum | 0.7 m: median, maximum | More than 50 % (0.5 m, 0.6 m, 0.7 m) | 100 % |
  | --- | --- | --- | --- | --- | --- |
  | `study` and `study-7`, camera A | 31 %, 71 % | 24 %, 58 % | 19 %, 50 % | 22 %, 7 %, 0 % of the shots | None |
  | `study` and `study-7`, camera B | 0 %, 5 % | 0 %, 5 % | 0 %, 6 % | None | None |
  | `default`, camera A | 31 %, 71 % | 25 %, 59 % | 20 %, 50 % | 22 %, 7 %, 1 % of the shots | None |
  | `default`, camera B | 12 %, 39 % | 9 %, 32 % | 7 %, 28 % | None | None |

  A driver covers most (camera A at 0.5 m: median 54 %, maximum 71 %), an iron and a wedge less (median 25 % to 27 %, maximum 35 % to 42 %). Camera B of the `study` arrangement is in front of the face: it sees only the part that the face cuts from the compressed ball (5 % or less). In the set `two-images`, at the position of each profile, the club head covers 5 % or less of a ball image. The cover decreases quickly after the separation: the ball moves away from the face at approximately 20 m/s (wedge) to 37 m/s (driver), and the cover is 0 approximately 500 µs to 1000 µs after the separation.
- **Two ball images.** With the `default` profile, each shot has 1 flash before the impact and 2 after it. Thus each set of the `default` profile has only 2 ball images after the impact. The set `two-images` is different from the full swings only by the club head. With the `study` profile it has 6 flashes before the impact and 2 after it (`study-7`: 5 and 2).
- **The player.** The set `difficult-player` came later (issue #415), with a new seed: the seeds, the specification hashes and the images of the other sets did not change. Measured with analysis 0.10.1, before the correction of issue #415 (size `ci`, `study` and `study-7`, the three distances, 40 shots for each case, 240 shots): 118 results with a ball speed; 20 of them were wrong by 59 % to 200 %, each `estimated` with a confidence of 0.19 to 0.45. 19 of the 20 have a fit of 2 positions with a wrong flash spacing, 1 has a fit of 3 positions. The set is not in a part of the benchmark of Vision 4 (`flopshot-benchmark-v4`).
- **Two visible images without a render.** The test helper `software/host/tests/two_image_rig.py` makes shots where only two moving ball images are visible, from the perfect observations of the synthetic truth. A case gives the flash numbers of the two images, the cameras that see them, and the ball at rest (apart, merged or saturated), with or without a radar ball speed and an impact time of the microphone. Thus these tests do not depend on the images that the detector loses. The helper also has the rendered shot of issue #415 with a detector that keeps only two images.
- **Full scene.** In the set `full-scene`, the player has the default stance of the generator (`PlayerOptions`): the feet 0.55 m from the target line and 0.42 m apart, the ball in the middle of the stance. The stance is the same for each club; a real player stands farther from the ball with a driver than with a wedge. The albedo values (leg 0.30, shoe 0.55) are first values. The player does not move: the slow movement of the generator is 0.1 mm or less in one frame, and it would have the same value in each shot (15 s between two shots are 6 full periods of 0.4 Hz). The table gives the 6 ball images after the impact of each of the 100 shots of the `full` size with the profile `measured`, from the plan and the geometry (no render). "In front of the player": the legs or the shoes are behind a part of the ball image or touch it (a border of 1 pixel). The counts come from a grid of 41 × 41 points for each ball image: with another sampling, the counts of the two columns "in front of the player" can differ by some images.

  | Distance, camera | Ball images fully in the image (of 600) | In front of the player | Fully in front of the player | Smallest number of ball images in the image for one shot |
  | --- | --- | --- | --- | --- |
  | 0.5 m, camera A | 515 | 231 (45 %) | 11 | 3 |
  | 0.5 m, camera B | 528 | 372 (70 %) | 32 | 3 |
  | 0.7 m, camera A | 597 | 264 (44 %) | 46 | 5 |
  | 0.7 m, camera B | 582 | 418 (72 %) | 35 | 4 |

  Each shot has 1 or more ball images in front of the player in camera A and 2 or more in camera B, and 3 or more (0.5 m) or 4 or more (0.7 m) flashes with a ball image fully in the images of the two cameras. The club head covers 5 % or less of a ball image after the impact (the largest cover: 4.5 % at 0.5 m and 3.8 % at 0.7 m in camera A, less than 1 % in camera B).
- **Movement.** The sets have the movement only in the frames of the shots. The watch frames of a session are not in the shot record format (shot record format, section 13.1).
- **Spin.** The sets of the table above have no marked ball. The spin sets of Vision 8 (below) have one.

The spin sets of Vision 8 (task V8-T4, issue #105; `flopshot.synth.sets.plan`, `SPIN_SETS`). They are not in the table above and not in the manifest of the sets: the benchmark of Vision 8 (`flopshot-benchmark-v8`) makes them, and its work folder keeps their spec hashes. Thus the manifest and the hashes of the sets above do not change.

| Set | Seed | Count `full` / `ci` | Shots | Ball | Used by |
| --- | --- | --- | --- | --- | --- |
| `spin-nominal` | 72110 | 52 / 6 | Full swings, the clubs `DR`, `3W`, `4H`, `5i`, `7i`, `PW`, `SW`, `DR`, `5W`, `3H`, `9i`, `GW`, `LW` in turn (each club group); the first driver of each turn has a low spin (1800 RPM to 2600 RPM) | Marked ball, the pattern `a1` with the nominal dots, a random orientation at rest for each shot | Vision 8 (V8-T4), reported |
| `spin-placed` | 72111 | 52 / 6 | The shots of `spin-nominal` | The balls of `spin-nominal`, each dot moved by a random placement error of 1.5 degrees (owner decision 4 of 17 December 2026; an assumption: the accuracy of the printed jig is not measured) | Vision 8 (V8-T4), the targets |

The two spin sets have the same shot data and the same orientation of each ball at rest (the seeds `SPIN_SHOTS_SEED` and `SPIN_BALL_SEED` of the plan); the analysis uses the nominal pattern in both. The benchmark uses the profile `measured` (the measured unit of the owner, 8 flashes 1750 µs apart) at 0.5 m and 0.7 m, full size (the size `ci`, 320 x 200 pixels, is too small for the pattern). Its part `profiles` (issue #310) also runs the spin sets with the profiles `measured-7`, `study`, `study-7` and `default`; these are reported only, and the check of the targets applies to the profile `measured`. A synthetic marked ball has the ball label `marked` (`labels.json` and `notes.ball` of `session.json`).

## 5. Milestones

The milestones on GitHub have the names "Vision 1" to "Vision 12". The task identifiers (for example V4-T2) are only in this document and in the issues.

```mermaid
flowchart LR
    V1[Vision 1: design]
    V2[Vision 2: synthetic shots]
    V3[Vision 3: calibration]
    V4[Vision 4: ball speed and angles]
    V5[Vision 5: live analysis]
    V6[Vision 6: club speed]
    V7[Vision 7: chips]
    V8[Vision 8: spin]
    V9[Vision 9: labelling tool]
    V10[Vision 10: VLM labels]
    V11[Vision 11: trained detector]
    V12[Vision 12: real shots]
    V1 --> V2
    V1 --> V9
    V2 --> V3
    V3 --> V4
    V4 --> V5
    V4 --> V6
    V4 --> V7
    V4 --> V8
    V5 --> V12
    V6 --> V12
    V9 --> V10
    V9 --> V12
    V12 --> V11
```

The graph shows the milestones. It comes from the dependencies of the tasks, with one exception: the task V4-T1 (the first detector) starts with Vision 2, because the fixture solver (V3-T4) and the labelling tool (V9-T3) use it. The task V12-T7 (chips and spin with real shots) also uses Vision 7 and Vision 8, but it is not a condition for the completion of Vision 12. Thus the graph does not show these two dependencies. Section 6 gives the sequence of the tasks.

The column "Labels" gives the labels of the issue. The label `needs-board` shows a task that needs the timing and strobe board.

### Vision 1: design and specs

Write the documents that let several persons do the work at the same time.

Depends on: Nothing.

| Task | Issue | Labels | Result |
| --- | --- | --- | --- |
| V1-T1 | #63 | `vision`, `design` | Vision design document: the steps of the analysis, the interface of each step, the error model |
| V1-T2 | #64 | `vision`, `design` | Coordinate frames and sign conventions, with an example that has numbers |
| V1-T3 | #65 | `vision`, `design`, `capture-app` | Format of `analysis.json`: values, units, uncertainty, flags, versions |
| V1-T4 | #66 | `vision`, `design`, `capture-app` | Format of `annotations.json` (image labels) and the sources of an image label |
| V1-T5 | #67 | `vision`, `design`, `hardware` | Calibration fixture specification: ball positions and heights, tolerances, how the user points it, what the app examines |
| V1-T6 | #68 | `documentation` | Critical path, software overview and README files agree with the vision plan |

Complete when: Two reviewers approve the pull request of each document.

### Vision 2: synthetic shots and benchmark

Make images of shots with known shot data, and a tool that compares the analysis with these data.

Depends on: Vision 1. No board is necessary.

| Task | Issue | Labels | Result |
| --- | --- | --- | --- |
| V2-T1 | #69 | `vision` | Camera and scene model: lens, two cameras, ball, flash pattern, exposure, noise |
| V2-T2 | #70 | `vision`, `capture-app` | Session writer: synthetic sessions in the shot record format, with `truth.json` |
| V2-T3 | #71 | `vision` | Club head, player, marked balls, the calibration fixture, the calibration target and a background in the synthetic images |
| V2-T4 | #72 | `vision` | Shot sets: full swings for each club, chips, different tee positions, a unit that moved, difficult images |
| V2-T5 | #73 | `vision`, `capture-app` | Benchmark runner: does the analysis on sessions, compares with the truth, writes a report. It runs in CI. |
| V2-T6 | #74 | `vision`, `design` | Camera geometry study: accuracy against the camera arrangement, for 0.5 m to 0.7 m. It gives the requirements for the enclosure and the fixture. Result: [the camera geometry study](camera-geometry-study.md). |
| V2-T7 | #131 | `vision`, `capture-app` | Session player: the app plays a synthetic session as live shots, with the simulated controller |

Complete when: A synthetic session opens in the shot browser as a real session does. The app can play a synthetic session as live shots. The benchmark report runs with an empty analysis.

### Vision 3: calibration, aim and level

Get the camera calibration, and get the aim and the level of each session from the calibration fixture.

Depends on: Vision 1 and Vision 2, the first detector (task V4-T1), and the tee watcher (#53, #54). The tasks V3-T1, V3-T2 and V3-T11 can use the cameras that are available. The task V3-T3 needs a 3D printer.

| Task | Issue | Labels | Result |
| --- | --- | --- | --- |
| V3-T1 | #75 | `vision` | Camera calibration tool: printed flat target, capture guide, result for the lenses and for the two cameras together |
| V3-T2 | #76 | `vision`, `capture-app` | Calibration file, its identifier in the session and in each record, and a calibration window in the app |
| V3-T3 | #77 | `hardware` | Calibration fixture: the 3D model and the print files, and a procedure to measure the printed part |
| V3-T4 | #78 | `vision` | Fixture solver: finds the balls of the fixture, gives the aim, the level and the distance, and examines the scale and the two cameras |
| V3-T5 | #79 | `vision`, `capture-app` | Session calibration in the app: the instructions, the result on the screen, the values in `session.json` |
| V3-T6 | #80 | `vision` | Movement check (best effort): finds a turn or a tilt of the unit from the background of the frames with light |
| V3-T7 | #81 | `vision`, `capture-app` | Movement warning in the app, the flag in each record after a movement, and the instruction to do the session calibration again |
| V3-T8 | #82 | `vision` | Tests with synthetic sessions: fixture at different positions and distances, incorrect scale, unit moved during the session |
| V3-T9 | #132 | `firmware`, `vision` | Calibration frames: a command of the controller that gives frames with more light, for the session calibration |
| V3-T10 | #133 | `vision`, `capture-app` | Calibration record: the app keeps the frames of each session calibration. The ball gate stays closed during the calibration. |
| V3-T11 | #134 | `vision` | Infrared examination: what the two cameras see through their filters in the real room |

Complete when: On synthetic sessions, at 0.5 m and at 0.7 m (first targets): the error of the aim is less than 0.2 degrees. The error of the level is less than 0.2 degrees. The check finds a scale error of 0.5 percent. The movement check finds a turn of the unit of 0.5 degrees when the images show a background.

### Vision 4: ball speed and launch angles

Calculate the speed and the two launch angles of the ball for full swings, from recorded sessions.

Depends on: Vision 2 and Vision 3. The task V4-T1 (the first detector) is an exception: it starts with Vision 2, because the tasks V3-T4 and V9-T3 use it.

| Task | Issue | Labels | Result |
| --- | --- | --- | --- |
| V4-T1 | #83 | `vision` | Detector interface, and the first ball detector with a circle fit of less than one pixel |
| V4-T2 | #84 | `vision` | Association: the flash number of each ball image, and its pair in the other camera |
| V4-T3 | #85 | `vision` | Ball position in three dimensions for each flash, and the method with one camera |
| V4-T4 | #86 | `vision` | Speed and launch angles from the positions and the flash times, with an uncertainty |
| V4-T5 | #87 | `vision` | Quality flags and the rules for the confidence of each value |
| V4-T6 | #88 | `vision`, `capture-app` | Replay tool: `flopshot-analyse` does the analysis on a session and writes `analysis.json` |
| V4-T7 | #89 | `vision` | Benchmark result and the error report for full swings |
| V4-T8 | #150 | `vision` | Spin model: an estimated spin rate from the club, the ball speed and the vertical launch angle, until the spin is measured |

Complete when: On the synthetic sets of full swings, at 0.5 m and at 0.7 m, for 95 of 100 shots (first targets): the error of the ball speed is less than 1 percent, the error of the vertical launch angle is less than 0.5 degrees, and the error of the horizontal launch angle is less than 0.5 degrees. A result from one camera only does not count.

### Vision 5: live analysis in the app

Do the analysis in the capture app for each shot, and show the shot data.

Depends on: Vision 4, and the session player (task V2-T7).

| Task | Issue | Labels | Result |
| --- | --- | --- | --- |
| V5-T1 | #90 | `vision`, `capture-app` | Analysis as a record consumer, in its own thread |
| V5-T2 | #91 | `vision`, `capture-app` | Shot data in the main window, with the mark "estimated" or "measured" |
| V5-T3 | #92 | `vision`, `capture-app` | Shot data in the shot browser, the statistics and the data set export |
| V5-T4 | #93 | `vision`, `capture-app` | Time test: shot data less than 2 seconds after the impact, while OpenGolfSim operates |

Complete when: A synthetic shot that the app plays as a live shot shows its shot data on the screen in less than 2 seconds.

### Vision 6: club speed from images

Calculate the speed of the club from the images, and compare it with the side radar.

Depends on: Vision 4.

| Task | Issue | Labels | Result |
| --- | --- | --- | --- |
| V6-T1 | #94 | `vision` | Club head detector for the frames before the impact |
| V6-T2 | #95 | `vision` | Speed of the club immediately before the impact, from the images |
| V6-T3 | #96 | `vision` | Speed of the club and of the ball from the side radar, corrected for the direction of the radar |
| V6-T4 | #97 | `vision`, `capture-app` | Comparison report for each shot and each session: images against radar, impact time against microphone |

Complete when: On synthetic shots, the error of the speed of the club is less than 3 percent (first target). The comparison report runs on a recorded session.

### Vision 7: chips

Get shot data for slow shots, where the images of the ball overlap.

Depends on: Vision 4, and issue #42. This milestone needs a change of the firmware. The check of the new flash pattern on the board needs the board.

| Task | Issue | Labels | Result |
| --- | --- | --- | --- |
| V7-T1 | #98 | `vision`, `design`, `firmware`, `needs-board` | Decision: a longer time between flashes for slow shots, different times between flashes, or two frames (#42) |
| V7-T2 | #99 | `firmware`, `vision`, `needs-board` | Firmware change for the flash pattern that the decision selects |
| V7-T3 | #100 | `vision`, `needs-board` | Fit for ball images that touch or overlap |
| V7-T4 | #101 | `vision`, `needs-board` | Benchmark result for chips from 5 m/s to 33 m/s |

Complete when: The synthetic set of chips obeys the targets of Vision 4 down to 5 m/s (first target).

### Vision 8: measured spin with marked balls

Measure the spin rate and the spin axis of a ball that has a known pattern.

Depends on: Vision 4, the camera geometry study (V2-T6) and the infrared examination (V3-T11).

| Task | Issue | Labels | Result |
| --- | --- | --- | --- |
| V8-T1 | #102 | `vision`, `design` | Marking pattern of the ball, selected with the geometry study |
| V8-T2 | #103 | `vision` | Orientation of the ball for each flash, from the pattern |
| V8-T3 | #104 | `vision` | Spin rate and spin axis from the rotation between the flashes |
| V8-T4 | #105 | `vision` | Benchmark result for the spin |
| V8-T5 | #135 | `vision`, `capture-app` | Marked balls in the capture path: the ball type in the labels, and the ball finders |

Complete when: On synthetic shots (first targets): the error of the spin rate is less than 10 percent and the error of the spin axis is less than 3 degrees.

Task V8-T1: [the ball marking pattern study](ball-marking-pattern.md) gives a recommended pattern from synthetic images. The owner decided on 17 December 2026: the analysis uses the pattern `a1` with the nominal dot positions. The decision is provisional until the infrared examination (#134).

Task V8-T4: [the benchmark of Vision 8](vision-benchmark-vision-8.md) gives the result against these targets on the spin sets of section 4.8.1, with the rule of the shots that count. The small part (the first 6 shots of `spin-placed` at each distance) runs in the CI job "Light" of each pull request.

The time of a marked shot (issue #306, owner decisions of 18 December 2026): the target is the live budget of 2 s for the marked shot at 0.5 m and 0.7 m, as for a plain ball. The way to it is a faster spin step, not a time limit in the spin step. The time is a reported number of the benchmark of Vision 8 (section 6 of the report: the marked shot, the same records as a plain ball, their ratio, and the first shot of a process), not a rule of its check.

### Vision 9: labelling tool

Let a person mark the ball and the club in the recorded images, to make data for a trained detector.

Depends on: Vision 1. The task V9-T3 uses the first detector (task V4-T1). No board is necessary. The work can start with the example session and the synthetic sessions.

| Task | Issue | Labels | Result |
| --- | --- | --- | --- |
| V9-T1 | #106 | `vision`, `capture-app` | Image label store: reads and writes `annotations.json`, with the history |
| V9-T2 | #107 | `vision`, `capture-app` | Labelling view in the shot browser: ball circles, club head, image tags. The keyboard is the primary input. |
| V9-T3 | #108 | `vision`, `capture-app` | First image labels from the detector. The user confirms or corrects them. |
| V9-T4 | #109 | `vision`, `capture-app` | Review queue: images with no image label, with a low confidence, or where two sources do not agree |
| V9-T5 | #110 | `vision`, `capture-app` | Export of the image labels in a standard format for detectors, as a part of the data set export |

Complete when: A person can label 100 images in less than 20 minutes (first target). A training script can read the export.

### Vision 10: VLM labelling (optional)

Let a vision language model make labels, and measure how accurate these labels are. This function is optional. It is off by default.

Depends on: Vision 9.

| Task | Issue | Labels | Result |
| --- | --- | --- | --- |
| V10-T1 | #111 | `vision`, `capture-app` | Labeller interface, and four labellers: the Claude API, the Gemini API, Claude Code and the Gemini CLI (below) |
| V10-T2 | #112 | `vision`, `capture-app` | Batch run on selected sessions. A clear message tells that the images go out of the computer. |
| V10-T3 | #113 | `vision` | Accuracy report: VLM labels against human labels on the same images |
| V10-T4 | #114 | `vision`, `design` | Decision rule: which types of label the model can supply without a review of each image |

Complete when: The accuracy report exists for 200 images (first target). It tells if the images are synthetic or real.

#### The VLM labeller (task V10-T1)

The package `flopshot.vlm` gets one frame and gives image labels in the format of the image label store ([shot record format](shot-record-format.md), section 5.9). The function is off by default (`VlmSettings.enabled` is `false`).

The plan named only the Claude API. Task V10-T1 adds three more backends, so that a contributor can use the service and the type of account that they have (a subscription, or an API key). This is a decision for the owner: the owner can accept it, or remove backends. Each backend is one module. To remove a backend, remove its module and its line in `flopshot.vlm.factory.BACKENDS`.

| Backend | Module | Access | Default model | How the image goes to the model |
| --- | --- | --- | --- | --- |
| `claude_api` | `claude_api.py` | API key in `ANTHROPIC_API_KEY` | `claude-sonnet-5-5` | Anthropic Python SDK: the image in the request, the answer with the JSON schema (structured outputs) |
| `gemini_api` | `gemini_api.py` | API key in `GEMINI_API_KEY` or `GOOGLE_API_KEY` | `gemini-3.8-flash` | Google Gen AI Python SDK (`google-genai`): the image in the request, the answer as JSON with the schema |
| `claude_cli` | `claude_cli.py` | The subscription that the user logged in to with `claude` | `sonnet` | `claude -p` with JSON output and the JSON schema. The tool reads the image file with its Read tool. |
| `gemini_cli` | `gemini_cli.py` | The account that the user logged in to with `gemini` | `gemini-3.8-flash` | `gemini -p` with JSON output in the read-only mode `plan`. The prompt includes the image file with `@`. |

Rules:

- All backends send the same request text and ask for the same JSON answer (`flopshot.vlm.prompt`). `PROMPT_VERSION` goes into `prompt_version` of each item. The model name that the service gives goes into `source_version`.
- The positions are pixels of the frame (shot record format, section 5.9.3). The parser refuses an item with a number that is not finite, a confidence out of 0 to 1, `r` not more than 0, a club box out of the frame, a club point out of the box, a tag that is not a standard tag, or a kind that was not requested. It tells the reason of each refused item.
- The result becomes one command of the image label store (`to_command`): one examination with the source `"vlm"` for each requested kind.
- API keys come only from the environment. The app never writes a key to a file, the settings, a log or an error text. An error text has the value of each key removed.
- The SDKs are optional: `uv sync --extra vlm`. The app imports an SDK only when its backend runs, and tells the user if it is missing. A missing command line tool also gives a clear message.
- A command line tool runs in a new temporary folder that contains only the image, and the folder is removed after the run. Claude Code gets only its Read tool, no MCP tool, and the permission mode `dontAsk`. The child process does not get `ANTHROPIC_API_KEY`, so that the tool uses the subscription. The Gemini CLI runs in the read-only mode `plan`. A command line tool never gets the API keys of the other service: Claude Code does not get `GEMINI_API_KEY` and `GOOGLE_API_KEY`, the Gemini CLI does not get `ANTHROPIC_API_KEY`.
- The model name of the settings must be 1 to 100 characters: a letter or a digit first, then letters, digits and `. _ : / @ -`. The labeller refuses a different name (it goes to a command line).
- On Windows, a tool that is a `.cmd` file (an npm installation) cannot get the JSON schema as an argument, because `cmd.exe` changes the quotes. Claude Code then runs without `--json-schema`, and the parser reads the JSON from the text of the answer.
- The images go out of the computer with each backend. Task V10-T2 shows a clear message before a batch run: the shot browser, tab "Labels", button "VLM: selected records" ([capture app design](capture-app-design.md), section about the shot browser, "VLM labels").
- The tests use fakes only: fake SDK clients and a fake command line tool. They make no network call.

#### The accuracy report (task V10-T3)

The module `flopshot.labelling.vlm_accuracy` compares the VLM labels with the human labels of the same frames. The reference is the human labels in `annotations.json` ([shot record format](shot-record-format.md), section 5.9.5): the accuracy of a source is the difference between its items and the human items that replace them. A confirmation has the difference 0. The report never reads `truth.json`.

Command:

    python -m flopshot.labelling.vlm_accuracy <folders> --json report.json --text report.md

`<folders>`: session folders or data roots (folders that contain session folders). Without `--json` and `--text`, the command writes the Markdown report to the standard output.

Rules:

- **Groups.** One group for each model (`source_version`), prompt version (`prompt_version`) and type of images. The type of images comes from the session: `"synthetic"` if `session.json` has the synthetic mark (shot record format, section 6.1), else `"real"`. The report gives `images`: `"synthetic"`, `"real"` or `"mixed"`, and the number of sessions of each type. The groups never mix synthetic and real images.
- **The VLM items of a frame.** For each group, frame and kind (`"ball"`, `"club"`), the newest VLM examination. Its items are the VLM items of the same kind, model, prompt version, frame and time (`created_utc`): the items of the same command.
- **Reviewed frame.** A current human examination of the kind, made at or after the VLM examination, and before a newer examination of the same model outdated it (else the person did not see its items). A frame that is not reviewed is counted in `frames_not_reviewed` only.
- **Matched.** A VLM item that a current human item replaces. The chain of replacements is followed: if a person corrects a human item later, the last human item is the reference. `confirmed`: the person confirmed this VLM item (`confirmed_from` is its id).
- **False.** A VLM item that the person removed, or whose chain ends in a removed item. A second VLM item for the same human item is also false.
- **Missed.** A current human item of a reviewed frame that no VLM item of the examination gave.
- **Errors**, in pixels, for each matched item. Ball: `centre` (the distance between the centres) and `radius` (the absolute difference). Club: `box_edge_max` (the largest absolute difference of the four box edges) and `club_point` (the distance between the club points). For each error: `n`, `median`, `p90` (90th percentile, linear interpolation) and `max`.
- **Tags.** For each tag name: `confirmed` (a person accepted the VLM tag), `false` (a person removed or replaced it), `missed` (a current human tag of a reviewed frame that the VLM did not give), `open` (nobody decided yet). A frame is reviewed for the tags if a person examined it for a kind after the run. The tags of a run are the tags that it wrote and the current tags of the same model and prompt version at the time of the run: the store does not write a tag again (section 5.9.9). Thus a tag of an earlier run counts for the newest run. `agreement` = confirmed / (confirmed + false + missed). A frame without a tag is not a statement that the condition is absent (section 5.9.8). Thus `missed` counts only the tags that a person added.
- **Target.** `target_met` is true when one group has 200 reviewed frames or more (the first target of this milestone).

The JSON report has `format` `"flopshot-vlm-accuracy"` and `format_version` `1`.

### Vision 11: trained detector

Train a detector with the labels, and use it only if it is better than the first detector.

Depends on: Vision 9, and the labelled real shots of Vision 12 (task V12-T3).

| Task | Issue | Labels | Result |
| --- | --- | --- | --- |
| V11-T1 | #115 | `vision` | Training set from synthetic images and labelled real images, with a fixed test part |
| V11-T2 | #116 | `vision` | Model selection and the training script |
| V11-T3 | #117 | `vision`, `capture-app` | Trained detector behind the detector interface. The circle fit stays as the last step. |
| V11-T4 | #118 | `vision`, `design` | Benchmark of the trained detector against the first detector, and the decision on the default |

Complete when: The benchmark shows, with its numbers, which detector is the default.

### Vision 12: real-shot tuning and acceptance

Adjust the analysis with real shots until critical path stage 4 and stage 5 are complete.

Depends on: The board, capture app milestone 5, and the milestones Vision 3, 5, 6 and 9. The OpenGolfSim output (#59). The task V12-T7 also uses Vision 7 and Vision 8.

| Task | Issue | Labels | Result |
| --- | --- | --- | --- |
| V12-T1 | #119 | `vision`, `needs-board` | Real camera calibration, and the first session calibration with the printed fixture |
| V12-T2 | #120 | `vision`, `needs-board` | Scale and position check: measured ball positions against the measured dimensions of the printed part |
| V12-T3 | #121 | `vision`, `needs-board` | Detector adjustment on the first 100 real shots |
| V12-T4 | #122 | `vision`, `needs-board` | Radar comparison on real shots, and the time check with the microphone |
| V12-T5 | #123 | `vision`, `needs-board` | Movement check on real images: thresholds for the real background and the real light |
| V12-T6 | #124 | `vision`, `needs-board` | 50 real shots in a row show in OpenGolfSim |
| V12-T7 | #136 | `vision`, `needs-board` | Chips and spin on real shots, and a static check of the ball orientation |

Complete when: The lists "complete when" of critical path stage 4 and stage 5 are satisfied. The task V12-T7 (chips and spin with real shots) is not a condition: the targets of the critical path do not need chips or a measured spin (owner decision).

## 6. Sequence of the tasks

The table comes from the dependencies of the tasks. A task can start when all the tasks that it depends on are complete.
All the tasks of one group can occur at the same time. A task with "(board)" needs the timing and strobe board.

Some tasks also depend on work that is not in this plan: the tee watcher (#53, #54; merged on 9 December 2026), the OpenGolfSim output (#59, pull request #62) and the firmware issue #42. The issues give these dependencies.

| Group | Tasks that can start |
| --- | --- |
| 0 | V1-T1, V1-T2, V1-T3, V1-T4, V1-T5, V1-T6, V3-T11 |
| 1 | V2-T1, V3-T3, V3-T9, V4-T1, V6-T3, V9-T1 |
| 2 | V2-T2, V2-T3, V2-T6, V7-T3, V9-T2, V9-T5, V10-T1 |
| 3 | V2-T4, V2-T5, V2-T7, V3-T1, V3-T6, V6-T1, V8-T1, V9-T3, V9-T4, V10-T2 |
| 4 | V3-T2, V3-T4, V4-T2, V8-T5, V10-T3 |
| 5 | V3-T8, V3-T10, V4-T3, V10-T4 |
| 6 | V3-T5, V4-T4, V6-T2, V8-T2 |
| 7 | V3-T7, V4-T5, V4-T6, V4-T8, V6-T4, V8-T3, V12-T1 (board) |
| 8 | V4-T7, V5-T1, V8-T4, V12-T2 (board), V12-T3 (board), V12-T5 (board) |
| 9 | V5-T2, V5-T3, V5-T4, V7-T1, V11-T1, V12-T4 (board), V12-T6 (board) |
| 10 | V7-T2, V11-T2 |
| 11 | V7-T4, V11-T3 |
| 12 | V11-T4, V12-T7 (board) |

All the tasks without "(board)" can occur before the board is available. The task V7-T2 changes the firmware without the board, but its last check needs the board.

## 7. Risks and items that are open

| Item | Why it is important | Where the plan includes it |
| --- | --- | --- |
| No second source for a real ball that moves | Synthetic shot data proves the calculations. The calibration fixture examines positions and scale on real images, but only for balls that do not move. The side radar examines the speeds only. The reference device (Rapsodo MLM2PRO, issue #138) gives a second value for the launch angles, the speeds and the spin of a real shot. This is a comparison, not a proof: a difference does not tell which device is wrong, and the errors of the reference device are not known for each value. Rapsodo publishes only comparisons with other launch monitors: a mean absolute difference of 2.24 yd (Foresight GC3) and 0.66 yd (TrackMan 4) for the [carry](https://rapsodo.com/blogs/golf/mlm2pro-ball-flight-algorithm-vs-foresight-gc3-trackman-tm4-accuracy-performance-comparison), a mean absolute error of 1.19 degrees for the club path and of 1.05 degrees for the angle of attack against a [Foresight GCQuad](https://rapsodo.com/blogs/golf/mlm2pro-vs-foresight-gcquad-clubdata) (1021 shots). For the spin with an RPT ball, the [FAQ](https://www.rapsodo.com/faq) tells "spin measurements within 1% of the accuracy of high-priced launch monitors". This sentence compares the accuracy, and it gives no difference between two values. These are numbers of Rapsodo: FlopShot did not measure them. A tolerance for the ball speed, the club speed, the launch angle and the launch direction was not found. A time error of FlopShot changes its speeds. The comparison can show such a difference, but it does not find the cause. The aim line of the reference device is not the target line of the session calibration: an angle between the two lines goes into each difference of the launch direction ([vision frames](vision-frames.md), section 10.3). The signs and the units of the device are not confirmed on the device. | Each report includes this limit. Issues #140 and #144 add the entry and the comparison of the reference data. In a session without a reference device, the side radar is the only second source, and it examines the speeds only. The owner can decide later to make a test rig. |
| Safety of the calibration flashes | The user is near the unit during the session calibration, and the strobe flashes. | Task V3-T9 does the exposure calculation before a person uses the function. |
| The club and the ball overlap in one frame | After the impact, the club head can cover a part of the first ball images, never the full image: up to approximately two thirds in a camera behind the face plane, during the contact and up to 1 ms after it ([vision design](vision-design.md), section 5, fact 2). A flash in the contact phase gives a ball image that is not on the line of the free flight (vision design, section 8.4). Issue #42 (two frames) is the alternative. | The synthetic sets include these shots (V2-T3, V2-T4). The targets of Vision 4 apply to them. |
| Movement check | The check needs a background that shows in strobe light. It can give "not known" for all the shots of a room. A movement of the unit that the check does not find gives incorrect launch angles until the next session calibration. The owner accepts this risk. | Tasks V3-T11 and V3-T6, then task V12-T5 with real images. |
| Accuracy of the printed fixture | The checks are only as accurate as the known positions of the balls. A printed part can be some tenths of a millimetre different from its model. A shift of the two far balls of 0.5 mm gives an aim error of approximately 0.4 degrees, and no check finds it. | The user measures the printed part with a height gauge and a caliper, and gives the measured dimensions to the app (task V3-T3). The user measures again after a knock. |
| The user points the fixture | The target line is the direction of the fixture. An error of the user goes into each horizontal launch angle of the session. The fixture specification estimates this error at approximately 0.4 degrees. It is not in the uncertainty of a shot. | The fixture has a sight line (task V1-T5). The session calibration records the estimate. The reference data of issue #145 can find a constant offset. |
| Level | The fixture gives the plane of the mat. If the mat is not level, the vertical launch angle has an offset. | Tasks V1-T2 and V1-T5. The fixture has a spirit level (section 3). The app asks the user if the mat was made level. |
| Distance from 0.5 m to 0.7 m | The size of the ball image, the light on the ball and the accuracy change with the distance. One focus setting must be sharp for the full range. | Done: the camera geometry study (task V2-T6) gives a pass for each first target at 0.5 m and at 0.7 m with the decided arrangement and the two candidate patterns, and one focus setting at 0.58 m ([camera geometry study](camera-geometry-study.md), sections 3.2 and 11). These are calculations on synthetic images. |
| Horizontal launch angle | The error model of the vision design shows that the error of the horizontal launch angle increases with the square of the distance and decreases with the distance between the cameras. This is the reason for the smaller range. At the far end of the range, the value can have the status "estimated". | The camera geometry study gives the largest distance for each target (study section 8.2) and the margins of the two patterns ([vision design](vision-design.md), sections 5.1 and 9.11). |
| Number of flashes | Three flashes cannot give the speed of the club and a fit of three ball images together. The targets of Vision 4 with the decided arrangement need 7 or 8 flashes; the owner permits a maximum of 8 ([vision design](vision-design.md), section 5.1). The choice of 7 or 8 flashes is open for the owner. With 8 flashes the analysis of Vision 4 has three weak cases (pull request #185, issue #190), and with `mic_blank` 1 and a `mic_blank_after_us` of 1500 µs the microphone is open for 17 µs between two flashes (267 µs with 7 flashes; vision design, section 5.1). Since firmware 0.6.1 the default is `mic_blank` 0 (also in 0.13.0): the firmware does not ignore the microphone. | The owner; [the safety document](../../docs/safety.md), section 2.4; issue #190; tasks V6-T2 and V7-T1 (#42). |
| Position of the cameras | The accuracy depends on the distance and the angle between the cameras. The horizontal launch angle is the value that depends most on them. | The owner decided on 10 December 2026: 0.25 m between the cameras, each camera turned toward the other. The camera geometry study gives the requirements for the enclosure (study section 13). |
| Centre error of the real detector and of the fixture solver | The study found a bias of approximately 1 px toward the strobe with an edge fit (a speed bias of −0.3 % to −0.5 %), a fixture ball error that does not meet requirement FX-1, and a ball at rest at 0.5 m that the region of the tee and the bright mat hides. The first detector corrects these on the frames of `flopshot.synth` and on the study images (issue #188, [vision design](vision-design.md), section 9.13). The fixture solver exists (`flopshot.calibration.fixture_solver`), but its outline fit and the errors of its aim, level and scale are not measured on the study images. | The acceptance conditions of [the vision design](vision-design.md), section 9.13 (issue #188, tasks V4-T1, V3-T4). The owner decides on the options for the ball at rest at 0.5 m (issue #189, vision design, section 14, item 11). |
| Light for the camera calibration and the ball marks | The filters stop the room light. Some printer inks and pens do not show in infrared light. | Task V3-T11 examines this with the cameras that are available. |
| Marked balls in the capture app | A dark mark can cut the image of a ball into pieces. The checks that decide the automatic extension of the arm time, and the tee watcher, can then fail. | Task V8-T5: done for dot patterns in pull request #297, examined on synthetic images only ([ball marking pattern](ball-marking-pattern.md), section 9.5). Line patterns are not corrected. |
| Flash pattern for chips | Two ball images touch below 28.4 m/s with 1500 microseconds between the flashes, 24.4 m/s with 1750 microseconds and 21.3 m/s with 2000 microseconds ([vision design](vision-design.md), section 5). A longer time between the flashes makes the spin measurement of a chip more difficult. | Vision 7 includes a change of the firmware and a new exposure calculation (#42). Firmware 0.13.0 can select a longer time between the flashes from the radar speed (setting `club_auto`, default 0; [controller link](controller-link.md), section 14). The decision of task V7-T1 (#98) is open. |
| Record files | The files of a record do not change after the record is complete. A newer analysis and the image labels need a rule. | Tasks V1-T3 and V1-T4. |
| Sessions without a session calibration | A session of real shots without a session calibration has no aim. The aim cannot be calculated later. | Task V12-T1: do a session calibration at the start of each session of real shots. |
| OpenGolfSim output | These items are open for the OpenGolfSim output: the sign of the spin axis is not examined, and a vertical launch angle can be above 45 degrees or below 0 degrees. The device status and the events use the connection that stays open (done). The output sent a spin of 0 RPM at first; it now sends the spin of the analysis: the estimated spin of the spin model (task V4-T8), or the spin measured from a marked ball (Vision 8, issue #308; [OpenGolfSim output](opengolfsim-output.md)). The sign of the horizontal launch angle was examined with one shot ([coordinate frames](vision-frames.md), section 10.2.1). | The review comments of pull request #62. This plan has no tasks for them. |
| Left-handed players | The plan does not include them. The unit is then on the other side of the ball, and the ball moves in the other direction in the image. | Task V1-T2 writes what changes, for later work. |
| Training hardware | The computer of the app has an AMD graphics card. Most training tools use NVIDIA cards. | Task V11-T2. |
