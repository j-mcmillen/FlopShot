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
| Vision software | The part of the computer software that finds the ball in the images |
| Shot data | The speed, the launch angles and the spin of the ball for one shot |
