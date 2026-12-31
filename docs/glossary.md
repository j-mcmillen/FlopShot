# FlopShot glossary

This document gives the technical names that the FlopShot documents use.
The documents obey the writing rules of ASD-STE100, Simplified Technical English.
These names are the technical names that those rules permit.

## System

| Name | Meaning |
| --- | --- |
| Launch monitor | A device that measures the movement of a golf ball immediately after the impact |
| Impact | The moment when the club hits the ball |
| Launch angle | The direction of the ball after the impact. There is a vertical angle and a horizontal angle. |
| Simulator software | The program that shows the flight of the ball. FlopShot uses OpenGolfSim. |
| Shot | One impact and the data that the system records for it |
| Club detection | The signal from the side radar that tells the controller that the club comes to the ball, before the impact |
| First trigger | The start of the cameras and the strobe from the club detection |
| Second trigger | The start of the cameras and the strobe from the microphone, if no club detection occurred |

## Hardware

| Name | Meaning |
| --- | --- |
| Board | The timing and strobe board |
| ARM | The signal that lets the strobe flash |
| Bank | The two 1000 microfarad capacitors that supply the flash current |
| Emitter | An infrared light-emitting diode of the strobe |
| Flash | One pulse of light from the strobe |
| FSIN | The trigger input of the camera |
| Optical gate | An external sensor that gives a signal when the club or the ball goes through a light beam. The board had an input for it up to revision K. |
| Shunt | A removable jumper for a pin header |
| Side radar | The K-LC2 radar module. Revision N: on the board. Revision O: on a K-LC2 daughterboard on a radar port of the board. |
| String | Two emitters and one resistor in series |
| Strobe | The twelve emitters and the circuit that operates them |
| Controller board | The ESP32-S3 development board that installs in the sockets J2 and J3 |
| Test point (TP) | A bare pad for a measurement |
| Logic analyser | An instrument that records the high and low levels of many digital signals against time |
| Trigger sensor | A sensor that tells the controller that an impact occurred |

## Software

| Name | Meaning |
| --- | --- |
| Controller firmware | The program in the ESP32-S3 on the controller board |
| Computer software | The programs in the computer that get the images and calculate the shot data |
| Vision software | The part of the computer software that finds the ball and the club in the images and calculates the shot data |
| Shot data | The speed, the launch angles and the spin of the ball, and the speed of the club, for one shot |
| Analysis | The part of the vision software that calculates the shot data of one record |
| Detector | The part of the analysis that finds the images of the ball and of the club head in a frame. The radar detector of the firmware and the tee watcher detector are different parts. |
| Camera calibration | The measurement of the lens of each camera and of the position of camera B relative to camera A. The user does it one time. |
| Calibration fixture | A 3D-printed part that holds golf balls at known positions. The user puts it on the mat at the start of a session. [The calibration fixture specification](../software/docs/calibration-fixture-spec.md) gives the design. |
| Session calibration | The measurement of the aim, the level and the distance to the ball with the calibration fixture, at the start of a session |
| Tee watcher | The function of the capture app that finds the ball on the tee before the shot. Then the app opens the ball gate. After the shot, the tee watcher examines if the ball has gone. It needs firmware 0.5.0 or later (controller link protocol version 3) ([capture app design, section 7.3](../software/docs/capture-app-design.md#73-tee-watcher-watch-frames-and-the-ball-gate)). |
| Tee zone | The area of the image of one camera where the tee watcher looks for the ball. The user sets it on the page `Tee zones` ([capture app design, section 18](../software/docs/capture-app-design.md#18-tee-watcher-detector)). |
| Ball gate | A rule of the firmware (rule R12). With the setting `ball_gate` 1, in a normal arm, a trigger starts a shot only while the gate is open. Only the command `ball present` of the app opens the gate ([controller link, section 8.2](../software/docs/controller-link.md#82-new-strobe-rules)). |
| Watch frame | A camera frame that the controller triggers at a fixed rate while the ball gate is closed, before a shot. In stream mode the camera does not use the trigger: the tee watcher then uses the camera frames that have the light of a watch flash. The tee watcher looks for the ball in it ([controller link, section 8.3](../software/docs/controller-link.md#83-watch-frames)). |
| Watch flash | A short flash on some watch frames. It lets the cameras see the ball through the 850 nm filter. The firmware gives a maximum of 10 watch flashes each second, only in a normal arm ([safety, section 2.3](safety.md#23-watch-flashes)). |
| Calibration flash | A flash for the session calibration or for the camera calibration. The firmware gives it in a sequence of flashes for each calibration frame. |
| Club flash | A flash before the impact that shows the club. The radar starts the club flashes. The setting `club_flash_count` gives the largest number: the default is 4 from firmware 0.15.0, and 0 (no club flash) with 0.12.0 to 0.14.0. |
| Stream mode | The mode in which a camera makes frames all the time. It is the default of the capture app. |
| Trigger mode | The mode in which a camera makes a frame only after a trigger of the controller |
| Calibration record | The frames of one session calibration and the data that the fixture solver needs, in a folder of the session. The app writes one for each session calibration. Its frames are camera pictures of the calibration flashes ([shot record format, section 6.5](../software/docs/shot-record-format.md#65-calibration-records)). |
| Unit | The enclosure with the two cameras and the board. It is at the side of the ball. |
| Target line | The line from the tee position to the target on the screen of the simulator. The session calibration measures it as the +X axis of the fixture frame ([vision frames, section 6.3](../software/docs/vision-frames.md#63-target-line-aim-level-and-distance)). |
| Aim | The direction of the target line relative to the unit ([vision frames, section 6.3](../software/docs/vision-frames.md#63-target-line-aim-level-and-distance)) |
| Level | The direction of the +Z axis of the fixture frame relative to the unit. This axis is perpendicular to the base of the calibration fixture. It is the vertical direction only if the base is horizontal ([vision frames, section 6.4](../software/docs/vision-frames.md#64-the-level-and-the-spirit-level)). |
| Unit frame | The coordinate frame of the unit (identifier `unit`). It is equal to camera frame A. The origin is at the optical centre of camera A. X is to the right in the image. Y is down in the image. Z goes out of the lens along the optical axis. The values are in metres ([vision frames, section 5.2](../software/docs/vision-frames.md#52-unit-frame)). |
| Fixture frame | The coordinate frame of the calibration fixture (identifier `fixture`). The origin is at the reference point of the fixture, which the user puts at the tee position. +X is the direction of the sight line of the fixture, to the target. +Z is up, perpendicular to the base of the fixture. +Y is to the left of the target line. The values are in metres ([vision frames, section 6.1](../software/docs/vision-frames.md#61-fixture-frame)). |
| Target frame | The coordinate frame of the launch angles (identifier `target`). Its axes are parallel to the fixture frame of the session calibration. Its origin is at the centre of the ball before the impact, for each shot ([vision frames, section 7](../software/docs/vision-frames.md#7-target-frame)). |
| Movement check | The function that finds out if the unit moved after the session calibration |
| Synthetic session | A session with images that a program calculated from known shot data. Its `session.json` has the synthetic mark. |
| Profile (of the shot sets) | The camera arrangement and the flash pattern of a set of synthetic sessions. `default`: the model default (3 flashes, the firmware default until 12 December 2026). `study`: the decided arrangement with 8 flashes, 1750 microseconds apart, the pattern that the camera geometry study selects, and the default profile since 12 December 2026. `study-7`: the decided arrangement with 7 flashes, 2000 microseconds apart, the alternative of the study. `measured` and `measured-7`: the measured unit of the owner (measured lenses and camera positions), with the flash pattern of `study` and of `study-7` ([vision plan, section 4.8](../software/docs/vision-plan.md)). |
| Truth | The known values of a synthetic record: the shot data, the positions of the ball and of the unit, and the image of the ball at each flash. They are in the file `truth.json` of the record. The analysis does not read it. |
| Analysis result | The shot data, the uncertainty of each value and the quality flags that the analysis calculates for one record. The first analysis result of a record is the file `analysis.json` in the record folder. A newer analysis of the same record writes a new file `analysis_<n>.json`. No program changes or deletes an analysis result file. The analysis does not change the raw files ([shot record format, section 12.2](../software/docs/shot-record-format.md#122-rule-for-a-newer-analysis)). |
| Value status | The status of one value of the analysis result: `measured`, `estimated` or `none`. Example: a result from one camera only has no measured horizontal launch angle ([vision design, section 10.3](../software/docs/vision-design.md#103-status-of-each-value); [shot record format, section 12.4](../software/docs/shot-record-format.md#124-value-object-and-value-status)). |
| Benchmark | The comparison of the analysis with the known shot data of synthetic sessions and with labelled images |
| Image label | A mark that tells where the ball or the club head is in a frame. It is in the file `annotations.json` ([shot record format, section 5.9](../software/docs/shot-record-format.md#59-annotationsjson-image-labels)). The labels of a shot (club, ball type, player) are in the file `labels.json`. |

## Vision software

The vision documents use these names. Each entry gives the document that defines the name.

### Frames and shot data

| Name | Meaning |
| --- | --- |
| Image coordinates | The pixel coordinates of a frame. `x` increases to the right and `y` increases down. The point (0, 0) is the centre of the top-left pixel ([vision frames, section 4.1](../software/docs/vision-frames.md#41-definition)). |
| Camera frame | The coordinate frame of one camera: camera frame A (identifier `cam_a`) or camera frame B (`cam_b`). The origin is at the optical centre of the camera. X is to the right in the image. Y is down in the image. Z goes out of the lens along the optical axis. The values are in metres ([vision frames, section 5.1](../software/docs/vision-frames.md#51-camera-frame-a-and-camera-frame-b)). |
| Baseline | The distance between the optical centres of camera A and camera B (symbol `b`). The owner decided 0.25 m, with each camera turned toward the other (10 December 2026, [critical path](critical-path.md), section 12; [vision frames, section 5.2](../software/docs/vision-frames.md#52-unit-frame)). |
| Nominal orientation | The orientation of camera A with no turn and no tilt. The optical axis is horizontal and perpendicular to the target line, toward the ball ([vision frames, section 12](../software/docs/vision-frames.md#12-right-handed-player-positions-and-image-directions)). |
| Level reference | The value `level_reference` of the session calibration. It tells what the +Z axis of the fixture frame is. The values are `"spirit_level_adjusted"` (the vertical direction), `"mat"` (the perpendicular to the mat, the default) or `null` (not known) ([vision frames, section 6.4](../software/docs/vision-frames.md#64-the-level-and-the-spirit-level)). |
| Spin rate | The part of the spin of the ball that is perpendicular to the direction of the ball. It is the back spin and the side spin together, without the spin about the direction of the ball. The unit is RPM (`spin_rate_rpm`). OpenGolfSim gets this value as `spinSpeed` ([vision frames, section 8.2](../software/docs/vision-frames.md#82-formulas)). |
| Spin axis | The direction of the spin rate, in the plane perpendicular to the direction of the ball, in degrees (`spin_axis_deg`). 0 degrees is pure back spin. Positive is a hook: the ball curves to the left. This sign is the sign of OpenGolfSim. It is not examined on OpenGolfSim ([vision frames, section 8.3](../software/docs/vision-frames.md#83-spin-axis)). |

### Calibration fixture

| Name | Meaning |
| --- | --- |
| Reference point | The point on the bottom plane of the base of the calibration fixture, directly below the centre of ball `B1`. It is the origin of the fixture frame. The user puts `B1` at the tee position ([calibration fixture specification, section 4](../software/docs/calibration-fixture-spec.md#4-fixture-frame-and-reference-point)). |
| Sight line | The pointing feature of the calibration fixture: a rear notch and a front blade. The user points it at the target. It gives the +X axis of the fixture frame ([calibration fixture specification, section 9.1](../software/docs/calibration-fixture-spec.md#91-sight-line)). |
| Pointing error | The error of the direction in which the user points the calibration fixture (`pointing_sigma_deg`). It is the same for all the shots of a session. The fixture solver cannot find it ([calibration fixture specification, section 9.3](../software/docs/calibration-fixture-spec.md#93-estimate-of-the-pointing-error)). |
| Fixture definition | The data of one calibration fixture (identifier `fixture_id`): the positions of its balls in the fixture frame, and if it has a spirit level. It is a JSON file ([calibration fixture specification, section 13](../software/docs/calibration-fixture-spec.md#13-fixture-definition-data)). |
| Fixture solver | The part of the vision software that finds the balls of the calibration fixture in the calibration frames. It calculates the aim, the level and the distance, and examines the scale ([calibration fixture specification, section 14](../software/docs/calibration-fixture-spec.md#14-what-the-app-examines)). |
| Requirement FX-1 | The requirement for the error of the centre of a fixture ball in one image. The calibration fixture specification gives the value ([section 5.4](../software/docs/calibration-fixture-spec.md#54-accuracy-of-the-full-fit-and-requirement-fx-1)). |

### Analysis

| Name | Meaning |
| --- | --- |
| Ball at rest | The ball before the impact, and its images and its position. It does not move, thus it gets the light of each flash before the impact. It has no flash number ([vision design, section 8.2](../software/docs/vision-design.md#82-step-2-associate)). |
| Contact phase | The time from the impact to the separation, when the ball touches the club face (approximately 450 microseconds). A ball image of a flash in this time is not on the line of the free flight ([vision design, section 8.4](../software/docs/vision-design.md)). |
| Bias term | The part of the error of a ball centre that is the same for all the images of one camera, for example a movement of the centre toward the strobe. The fit does not decrease it. It is not in the design value of the centre error ([vision design, section 9.12](../software/docs/vision-design.md)). |
| Flash number | The index of a flash in the list `flash_us` of a frame of the shot record, from 0 ([vision design, section 6.3](../software/docs/vision-design.md#63-flash)) |
| Club point | The centre of the region of the club head in a frame, without the shaft. The speed of the club uses this point ([vision design, section 7.2](../software/docs/vision-design.md#72-output-types)). |
| Quality flag | A mark in the analysis result for a condition of the full result, for example `one_camera`. A flag can limit the value status and decrease the confidence of some values ([vision design, section 10.1](../software/docs/vision-design.md#101-flags); [shot record format, section 12.6](../software/docs/shot-record-format.md#126-cameras-times-ball-at-rest-and-quality-flags)). |
| Confidence | A number from 0 to 1 for each value of the analysis result. The app uses it to sort the shots. It does not change the value status ([vision design, section 10.4](../software/docs/vision-design.md#104-confidence-of-each-value)). |
| Standard uncertainty | One standard deviation of a value, in the unit of the value. Each value of the analysis result has one, or `null` ([shot record format, section 12.4](../software/docs/shot-record-format.md#124-value-object-and-value-status)). |
| Method (of a value) | How the analysis got a value: `stereo`, `radius`, `ball_depth`, `pattern`, `model` or `radar` ([shot record format, section 12.4](../software/docs/shot-record-format.md#124-value-object-and-value-status)) |
| Run (of the analysis) | The number of one analysis of a record: `1` for `analysis.json`, `<n>` for `analysis_<n>.json` ([shot record format, section 12.2](../software/docs/shot-record-format.md#122-rule-for-a-newer-analysis)) |

### Image labels

| Name | Meaning |
| --- | --- |
| Image label source | Who made an image label: `finder` (a detector of the analysis), `human` (a person in the labelling tool) or `vlm` (a vision language model) ([shot record format, section 5.9.4](../software/docs/shot-record-format.md#594-sources)) |
| Ball circle | An image label for one image of the ball: a circle in image coordinates ([shot record format, section 5.9.1](../software/docs/shot-record-format.md#591-words-in-this-section)) |
| Club box | An image label for one image of the club head: a rectangle and the club point in image coordinates ([shot record format, section 5.9.3](../software/docs/shot-record-format.md#593-geometry)) |
| Image tag | A word in `annotations.json` that tells a condition of a frame, for example glare ([shot record format, section 5.9.8](../software/docs/shot-record-format.md#598-image-tags)) |
| Examination (of an image) | A statement in `annotations.json` that a source looked for all the objects of one kind in one frame. A frame with an examination of the kind `"ball"` and with no ball circle has no ball. The verb "examine" keeps its usual meaning ([shot record format, section 5.9.1](../software/docs/shot-record-format.md#591-words-in-this-section)). |
