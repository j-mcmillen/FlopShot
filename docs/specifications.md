# FlopShot specifications

Applies to: timing and strobe board, revision G (4 December 2026).

## 1. About this document

This document gives the specifications of the FlopShot hardware.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.
Section 9 gives the technical names that the documents use.

## 2. Status

- Revision G is a design. No board of this revision exists at this time.
- No person measured the values in this document.
- The values that show "(calculated)" come from datasheets and from arithmetic.
- The computer software and the controller firmware are not in this repository at this time.

## 3. Purpose of the system

FlopShot is a launch monitor for an indoor golf simulator.
Two cameras record the ball immediately after the club hits it.
An infrared strobe gives short flashes of light.
Each flash makes one sharp image of the ball.
A computer uses the images to calculate the speed and the direction of the ball.
The computer sends the result to the simulator software (OpenGolfSim).

## 4. Parts of the system

| Item | Quantity | Function |
| --- | --- | --- |
| Camera, Innomaker U20CAM-9281M (OV9281 sensor, global shutter, monochrome, USB) | 2 | Records the images of the ball. Has a trigger input and a strobe output. |
| Lens, M12 mount, 4 mm focal length | 2 | One for each camera. |
| Band-pass filter, 850 nm | 2 | Lets only the strobe light go into the camera. |
| Timing and strobe board (this repository) | 1 | Controls the cameras and the strobe. Holds the trigger sensors. |
| ESP32-C3 SuperMini | 1 | Controller. Installs in two sockets on the board. |
| RFbeam K-LC2 radar module | 1 | Side radar. Installs on the board by hand. |
| USB-C power supply with USB Power Delivery and a 15 V output | 1 | Supplies the strobe and the radar. |
| Computer | 1 | Operates the vision software and the simulator software. |

Cables:

- Two USB cables, one from each camera to the computer.
- One USB cable from the ESP32-C3 SuperMini to the computer.
- Two 4-wire cables, one from each camera to the board.
- One USB-C cable from the power supply to the board.

## 5. Specifications of the board

### 5.1 Mechanical

| Parameter | Value |
| --- | --- |
| Dimensions | 100 mm x 100 mm |
| Thickness | 1.6 mm |
| Copper layers | 4 (front, ground plane, ground plane, back) |
| Mounting holes | 4, for M3 screws, 4 mm from each edge at each corner |
| Side for parts | Front only |
| Maximum height of parts | Approximately 14 mm (the SuperMini in its sockets) |
| Height of the bank capacitors | 10.5 mm |

### 5.2 Power

| Parameter | Value |
| --- | --- |
| Power input | USB-C receptacle (J1), USB Power Delivery |
| Voltage that the board requests | 15 V (set by R7, 56 kilohm) |
| Voltage at TP17 (+15V) | Approximately 14.5 V (calculated) |
| Current from the 15 V supply | Less than 1 A (calculated) |
| Parts on the 15 V supply | Strobe, gate driver, radar section |
| Supply for the logic | 5 V and 3.3 V from the SuperMini. The SuperMini gets power from its own USB socket. |
| Indicator | D3 ("15V OK") comes on when the supply is more than approximately 13 V. |

A power supply that gives only 5 V does not let the strobe flash.
A power supply that gives 9 V or 12 V lets the strobe flash at a lower current.
In that condition D3 stays off.

### 5.3 Strobe

| Parameter | Value |
| --- | --- |
| Emitter | ams-OSRAM SFH 4715AS A01, 850 nm |
| Quantity of emitters | 8, in 4 strings of 2 |
| Resistor in each string | 2.4 ohm |
| Current in each string during a flash | Approximately 3 A (calculated, range 2.3 A to 3.9 A) |
| Maximum current of the emitter | 5 A for pulses (datasheet) |
| Maximum time of one flash | Approximately 47 microseconds (hardware limit, calculated) |
| Minimum time between two flashes | Approximately 300 microseconds (hardware limit, calculated) |
| Capacitor bank | 2 x 1000 microfarad |
| Resistance between the supply and the bank | 34 ohm (2 x 68 ohm in parallel) |
| Current if the switch stays on because of a failure | Approximately 0.3 A in total (calculated) |
| Switch | N-channel MOSFET AOD4184A, between the strings and ground |
| Gate driver | UCC27511A, supply held at 12 V |
| Current sensor | 10 milliohm resistor. TP4 shows 10 mV for each ampere. |

Each string has a 0 ohm link (JP1 to JP4).
Remove a link to switch off that string.

### 5.4 Camera interface

| Parameter | Value |
| --- | --- |
| Connectors | J4 (CAM A) and J5 (CAM B), JST PH, 4 pins, side entry |
| Pin 1 | FSIN: trigger output to the camera |
| Pin 2 | Ground |
| Pin 3 | STROBE: input from the camera |
| Pin 4 | Ground |
| Trigger output level | 5 V logic through a 1 kilohm resistor |
| Trigger output, 3.3 V option | Install R109 and R110 (2 kilohm) |
| Strobe input | Comparator. The threshold is approximately 0.9 V. |
| Strobe input, pull-up option | Install R111 and R112 (10 kilohm to 3.3 V) |

One controller pin (GPIO5) gives the trigger command for the two cameras.

### 5.5 Impact trigger

| Parameter | Value |
| --- | --- |
| Microphone | ZillTek ZTS6117, MEMS, top port, on the front of the board |
| Amplifier gain | 5 (no shunt on J9), 23 (shunt on pins 1-2), 105 (shunt on pins 2-3) |
| Frequency range of the amplifier | Approximately 340 Hz to 16 kHz (calculated) |
| Threshold adjustment | RV1 |
| Trigger range, no shunt | Approximately 98 to 119 dB SPL (calculated, for a constant tone) |
| Trigger range, gain 23 | Approximately 85 to 106 dB SPL (calculated, for a constant tone) |
| Trigger range, gain 105 | Approximately 72 to 93 dB SPL (calculated, for a constant tone) |
| Output to the controller | MIC_TRIG_N on GPIO3. The signal is low when the sound is above the threshold. |
| External microphone | Header J6 (3.3 V, ground, signal). Remove JP5 before you use J6. |
| Optical gate | Header J7 (3.3 V, ground, signal) |

### 5.6 Side radar

| Parameter | Value |
| --- | --- |
| Module | RFbeam K-LC2, 24 GHz, outputs I and Q |
| Beam | 80 degrees x 34 degrees. The 80 degree direction is horizontal. |
| Amplifier gain | 101 for each channel |
| Frequency range of the amplifier | Approximately 16 Hz to 16 kHz (calculated) |
| Converter | PCM1808, stereo, I2S output |
| Sample rate | 48 kHz with a master clock of 12.288 MHz |
| Master clock | The controller supplies it on GPIO2. |
| Channels | I is the left channel. Q is the right channel. |
| Supply | 5 V from a regulator on the 15 V supply |

The radar section operates only when the USB-C power supply is connected.

### 5.7 Controller pins

| SuperMini pin | Signal on the board | Function |
| --- | --- | --- |
| GPIO0 | GPIO0 | Optical gate input or bank voltage. J11 selects the function. |
| GPIO1 | I2S_WS | Word clock to the radar converter |
| GPIO2 | MCLK_MCU | Master clock to the radar converter |
| GPIO3 | MIC_TRIG_N | Impact trigger input |
| GPIO4 | FLASH_MCU | Flash command output |
| GPIO5 | FSIN_CMD | Camera trigger command output |
| GPIO6 | STB_A | Strobe signal from camera A |
| GPIO7 | STB_B | Strobe signal from camera B |
| GPIO8 | IO8 | Debug header J12 |
| GPIO9 | IO9 | Debug header J12 |
| GPIO10 | ARM_MCU | ARM output |
| GPIO20 | I2S_DIN | Data from the radar converter |
| GPIO21 | I2S_BCLK | Bit clock to the radar converter |

### 5.8 Other connectors

| Connector | Pins |
| --- | --- |
| J8 (RADAR) | 5 V, 3.3 V, ground, bit clock, word clock, data. For an external converter. |
| J10 (SAFE) | 1 ARM, 2 ground, 3 not connected |
| J11 (IO0 SEL) | 1 optical gate, 2 GPIO0, 3 bank voltage |
| J12 (DEBUG) | 1 3.3 V, 2 ground, 3 GPIO8, 4 GPIO9, 5 ground, 6 not connected |
| J13 (SYNC) | 1 flash signal at 5 V logic, 2 ground, 3 optical gate signal, 4 5 V (only with JP8 installed) |

The bank voltage at J11 pin 3 is 0.130 times the voltage of the bank.

## 6. Safety functions in the hardware

- A flash is possible only when the ARM signal is high. A resistor holds ARM low during reset.
- A shunt on J10 pins 1-2 (SAFE) holds ARM low. The controller cannot make a flash in this condition.
- The hardware stops each flash after approximately 47 microseconds.
- The hardware prevents a new flash for approximately 300 microseconds after each flash.
- A capacitor connects the logic to the gate driver. If the logic output stays high, the strobe goes off after approximately 0.2 milliseconds (calculated).
- The resistors R2 and R3 keep the continuous current low if the switch stays on.
- The supply of the gate driver stays at 12 V if the power supply gives 20 V.
- D5 ("ARMED") comes on when ARM is high.

## 7. Safety limits

These functions protect the emitters.
They are not an eye safety analysis.

**WARNING: THE EMITTERS GIVE INFRARED RADIATION THAT YOU CANNOT SEE. DO NOT LOOK AT THE EMITTERS WHEN THE BOARD HAS POWER. USE A CAMERA TO SEE IF THE STROBE OPERATES.**

Do an exposure calculation to IEC 62471 before you operate the strobe at full current.

## 8. Items that are not specifications at this time

- The delay between the camera trigger and the start of the exposure.
- The voltage of the camera strobe output.
- The accuracy of the measured ball speed and direction.
- The sound level of an impact at the microphone.

Measure these items on the first board.

## 9. Technical names

| Name | Meaning |
| --- | --- |
| ARM | The signal that lets the strobe flash |
| Bank | The two 1000 microfarad capacitors that supply the flash current |
| Emitter | An infrared light-emitting diode of the strobe |
| Flash | One pulse of light from the strobe |
| FSIN | The trigger input of the camera |
| Shunt | A removable jumper for a pin header |
| String | Two emitters and one resistor in series |
| Strobe | The eight emitters and the circuit that operates them |
| SuperMini | The ESP32-C3 SuperMini controller module |
| Test point (TP) | A bare pad for a measurement |
