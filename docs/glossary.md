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
| Side radar | The K-LC2 radar module on the board |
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
| Calibration fixture | A 3D-printed part that holds golf balls at known positions. The user puts it on the mat at the start of a session. |
| Session calibration | The measurement of the aim, the level and the distance to the ball with the calibration fixture, at the start of a session |
| Calibration flash | A flash for the session calibration. It gives more light than a watch flash. |
| Unit | The enclosure with the two cameras and the board. It is at the side of the ball. |
| Target line | The line from the tee position to the target on the screen of the simulator. The session calibration measures it as the +X axis of the fixture frame. |
| Aim | The direction of the target line relative to the unit |
| Level | The direction of the +Z axis of the fixture frame relative to the unit. This axis is perpendicular to the base of the calibration fixture. It is the vertical direction only if the base is horizontal. |
| Unit frame | The coordinate frame of the unit (identifier `unit`). It is equal to the frame of camera A. The origin is at the optical centre of camera A. X is to the right in the image. Y is down in the image. Z goes out of the lens along the optical axis. The values are in metres. |
| Fixture frame | The coordinate frame of the calibration fixture (identifier `fixture`). The origin is at the reference point of the fixture, which the user puts at the tee position. +X is the direction of the sight line of the fixture, to the target. +Z is up, perpendicular to the base of the fixture. +Y is to the left of the target line. The values are in metres. |
| Target frame | The coordinate frame of the launch angles (identifier `target`). Its axes are parallel to the fixture frame of the session calibration. Its origin is at the centre of the ball before the impact, for each shot. |
| Movement check | The function that finds out if the unit moved after the session calibration |
| Synthetic session | A session with images that a program calculated from known shot data |
| Analysis result | The shot data, the uncertainty of each value and the quality flags that the analysis calculates for one record. It is in the file `analysis.json` in the record folder. The analysis does not change the raw files. |
| Value status | The status of one value of the analysis result: `measured`, `estimated` or `none`. Example: a result from one camera only has no measured horizontal launch angle. |
| Benchmark | The comparison of the analysis with the known shot data of synthetic sessions and with labelled images |
| Image label | A mark that tells where the ball or the club head is in a frame. It is in the file `annotations.json`. The labels of a shot (club, ball type, player) are in the file `labels.json`. |
