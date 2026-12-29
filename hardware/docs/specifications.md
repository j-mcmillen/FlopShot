# FlopShot hardware specifications

Applies to: timing and strobe board, revision O (design of 17 December 2026) and revision N (ordered on 6 December 2026, in use since 26 December 2026). Where the two revisions are different, the text tells the revision.

## 1. About this document

This document gives the specifications of the timing and strobe board.
The text obeys the writing rules of ASD-STE100, Simplified Technical English.
An STE checker tool did not examine the text.
[The glossary](../../docs/glossary.md) gives the technical names that the documents use.
[The system overview](../../docs/system-overview.md) gives the purpose and the parts of the system.

## 2. Status

- Revision O is a design (issue #313). No board of revision O exists. No person measured revision O. Revision O is for assembly by hand: a stencil, solder paste, a hot plate and a soldering iron. It has no assembly service. [The assembly guide](assembly-guide-rev-O.md) gives the procedure.
- Revision O has two copper layers (revision N: four). It is 150 mm x 100 mm (revision N: 99 mm x 99 mm). The owner set a maximum of 190 mm x 190 mm on 17 December 2026, so that the board fits on a hot plate of 200 mm x 200 mm.
- Revision O has a second layout (decision of the owner, 18 December 2026). On the unit, the board hangs between the two cameras, the right way up: the emitters are at the top edge, camera ports A and C at the right edge (the side of camera A), camera ports B and D at the left edge (the side of camera B), and the three USB-C plugs leave at the left edge. The circuit, the parts and the netlist did not change. The first layout (emitters at the bottom edge, 130 mm x 114 mm) is replaced.
- Revision O has four camera ports (revision N: two) and two radar expansion ports. The radar circuit is not on the board: it is on a daughterboard ([the radar expansion ports](radar-expansion-header.md)).
- Revision O keeps all the controller pins of revision N. It adds pins on the outer row of the controller board (section 3.7).
- Revision O has a different flash limiter part (one SN74LV123A in place of two 74LVC1G123) with recalculated timing parts. The limits are in section 3.3.
- The build agent ran the checks of revision O in KiCad 10.0.8 on 17 and 18 December 2026: electrical rule check 0 errors and 0 warnings; design rule check with the schematic parity check 0 violations and 0 unconnected pads. The owner did not run them.
- Three reviewers examined the first layout of revision O and two reviewers examined the second layout on 18 December 2026 (pull request #315). The corrections of that review are in revision O: a new pin sequence of the radar ports, a 4.7 ohm resistor in +15V_EXP of each port, 100 kilohm pull-downs on the two radar data inputs, R36 2.2 kilohm, R77 1 kilohm with C74 47 uF, 1.1 mm holes in the radar headers, fiducial marks, print of 1.0 mm or more, and 4 mm more board height for the print.
- Known items without a design change: in the second layout no part shades the beam inside 45 degrees from the axis (calculated, section 3.1); the net names CC1 and CC2 at U10 are the opposite of the CH224A pin names (no effect: the two pins do the same job); some tracks run under the antenna overhang of the controller board (the copper fill does not); the pin order of the outer row of the controller board (J3) must be checked on the real board before an order; U2 must get a clean supply ramp at power-up (the controller board's 3.3 V regulator gives it; a one-shot that sees a slow ramp can give one output pulse, which ARM low (R32) blocks).
- The items below are the status of revision N and of the earlier revisions.
- The owner has a board of revision N. It is in use with two cameras since 27 December 2026.
- The owner ordered revision N from JLCPCB on 6 December 2026, with the Economic assembly service.
- Revision N has the same board dimensions, mounting holes, connector positions and emitter positions as revision M. The other parts were placed again and the tracks are new.
- Revision N has two different part values: R102 is 470 ohm and D2 is an SMAJ20A. Its placement file is corrected. The front shows the safe position of the SAFE header.
- Revision N has ten more parts: a lamp that shows that the emitters are on (D8, R39), resistors that isolate two test points (R37, R38), series resistors at two controller pins (R40, R41), capacitors at the radar module (C106, C107, C108) and one ground link for the radar amplifier (R42).
- Revision N has no test point TP17. It has a new test point TP27.
- Ten independent reviewers examined revision M on 6 December 2026. Revision N includes the corrections, with one exception: R2 and R3 stay at 68 ohm.
- The owner examined revision N in KiCad 10.0.8 on 6 December 2026. The design rule check and the electrical rule check found no errors.
- Three independent reviewers examined revision N on 6 December 2026. They found no fault that prevents an order. The owner decided to order revision N without more layout changes.
- Revision M has the same circuit and the same parts as revision L. The board is smaller, and the positions of the parts are different.
- Revision M is 1 mm narrower and 4 mm shorter than revision L. The mounting holes moved. A bracket for revision L is not applicable to revision M.
- Revision L has a different camera trigger circuit from revision K: each camera has its own controller pin, and the pin connects directly to the camera.
- Revision L has a different strobe input circuit from revision K: a pull-up resistor for each camera and no comparator.
- Revision L has no optical gate input and no header for an external radar converter.
- Revision L has no option that needs a change of a surface-mount part. No position for a surface-mount part stays empty.
- Revision L is 7 mm shorter than revision K. The two mounting holes at the bottom moved with the bottom edge.
- Revision K and revision L have an ESP32-S3 controller board. Revision J had an ESP32-C3 SuperMini.
- Revision L has the same strobe, flash limiter, microphone and radar circuits as revision J: 12 emitters in 6 strings.
- The data about the camera comes from the datasheet of the Innomaker U20CAM-9281M, revision 1.0.
- The owner measured the controller board on 6 December 2026. The board is 56.5 mm long. The distance between its two pin rows is 25.4 mm. The antenna extends approximately 5.4 mm from the antenna end. The USB sockets extend approximately 1.2 mm from the USB end. The width of the board comes from a photograph.
- The values in this document are calculated or come from datasheets, if the text does not tell a measurement. Two groups of measurements exist for revision N: the camera timing (issue #502) and the decrease of the bank voltage for one flash (issue #506).
- The values that show "(calculated)" come from datasheets and from arithmetic.

## 3. Specifications of the board

### 3.1 Mechanical

| Parameter | Value |
| --- | --- |
| Dimensions | Revision O: 150 mm x 100 mm (width x height). Maximum (owner): 190 mm x 190 mm. Revision N: 99 mm x 99 mm. Revision L was 100 mm x 103 mm. Revision K was 100 mm x 110 mm. |
| Thickness | 1.6 mm |
| Copper layers | Revision O: 2 (front; back with a ground plane). Revision N: 4 (front, ground plane, ground plane, back). |
| Mounting holes | Revision O: 4, for M3 screws. Each pair is symmetrical about the vertical centre line. H1 and H2 at the top: 27.3 mm from the left and the right edge, 5.0 mm from the top edge (95.4 mm apart), between the camera ports and the bank capacitors. H3 and H4 at the bottom corners: 4.5 mm from the two edges (141 mm apart). Three fiducial marks (FID1 to FID3) for the alignment of the stencil. Revision N: 4, for M3 screws. Two are 4 mm from each edge at the bottom corners. One is 31.3 mm from the left edge and 5 mm from the top edge. One is 3.85 mm from the right edge and 39.9 mm from the top edge. The two holes at the bottom are 91 mm apart. |
| Side for parts | Front only |
| Maximum height of parts | Approximately 16 mm (the top of the controller board, on socket strips that are 8.5 mm high). A USB plug in the controller board is approximately 17.5 mm above the board. |
| Bottom of the controller board | Approximately 11 mm above the board |
| Radar module | Revision O: not on the board (daughterboards on the radar ports). Revision N: its antenna face is 6.0 mm above the board. Its pins extend approximately 4.6 mm from the back of the board. |
| Height of the bank capacitors | Revision O: 16 mm (radial, through-hole). The body is 16.3 mm or more from the body of the nearest emitter (courtyard to body). Revision N: 10.5 mm. |
| Parts near the emitters | Revision O: no part shades the beam inside 45 degrees from the axis (calculated with typical heights, `generator/shading.py`). Smallest angle: the bank capacitors, 50 degrees (16 mm tall); a 20 mm can would give 42.7 degrees. |
| Camera connectors | Revision O: right edge camera A (pin 1 9.5 mm from the top edge) and camera C (25.5 mm); left edge camera B (pin 1 3.5 mm) and camera D (19.5 mm). The opening of each connector points to its board edge. JST PH, side entry, through-hole. Revision N: left edge (camera A) and right edge (camera B), 75.5 mm from the top edge. |
| USB sockets | Revision O: the two USB sockets of the controller board at the left edge (centre line of the controller board 77.3 mm from the top edge). The 15 V power input J1 at the left edge, 39.0 mm from the top edge (centre). Revision N: all three at the right edge; the 15 V input 57 mm from the top edge. |
| Space at the edges | Revision O: three USB-C plugs at the left edge, camera cables at the two side edges (top part), radar ribbon cables at the bottom edge. |
| Emitters | Revision O: top centre. The centre of the two rows is on the vertical centre line, 16.0 mm below the top edge (rows 7 mm apart, x 60 mm to 90 mm). Revision N: bottom centre. |
| Microphone | Revision O: electret capsule, 6 mm, centre 143.3 mm from the left edge and 56.7 mm from the top edge (right side, below camera C), sound port in the top face. Revision N: MEMS part, 5.8 mm from the left edge and 58.9 mm from the top edge. |
| Radar ports | Revision O: RADAR 2 (J15) and RADAR 1 (J14) at the bottom edge, right of the controller board; pin 1 of J15 at x 97.0 mm, of J14 at x 131.0 mm, both 92.2 mm from the top edge. The ribbon cables go down. Revision N: radar module in the top left corner. |
| Controller board | Revision O: bottom left. The USB end is at the left edge; the antenna end points to the right (to the free area between the controller board and the radar ports). Revision N: along the top edge, antenna end to the left. |

### 3.2 Power

| Parameter | Value |
| --- | --- |
| Power input | USB-C receptacle (J1), USB Power Delivery. Revision O: power-only receptacle with 6 contacts (GCT USB4135). |
| Voltage that the board requests | 15 V (set by R7, 56 kilohm) |
| Voltage of the +15V supply | Approximately 14.5 V (calculated). Possible range: 13.8 V to 15.4 V. Measure at the lower pad of D2. Revision N has no test point for this supply. |
| Protection diode D2 | SMAJ20A. It does not conduct at 20 V. |
| Current from the 15 V supply | Less than 1 A (calculated). Revision O: fuse F1 0.75 A hold (revision N: 0.5 A). |
| Parts on the 15 V supply | Strobe, gate driver. Revision O: the two radar ports (+15V_EXP: a 0.2 A fuse and a 4.7 ohm resistor for each port; 150 mA for each port, 300 mA total). Revision N: the radar section. |
| Supply for the logic | 5 V and 3.3 V from the controller board. The controller board gets power from its own USB sockets. |
| Indicator | D3 ("15V OK") comes on when the supply is more than approximately 13 V. |

A power supply that gives only 5 V does not let the strobe flash.
A power supply that gives 9 V or 12 V lets the strobe flash at a lower current.
In that condition D3 stays off.

### 3.3 Strobe

| Parameter | Value |
| --- | --- |
| Emitter | JNJ Optoelectronics JNJ-3838JID0113B90/42mil, 850 nm (peak at 855 nm) |
| Quantity of emitters | 12, in 6 strings of 2 |
| Resistor in each string | 3.0 ohm |
| Current in each string during a flash | Approximately 2.4 A (calculated, range 2.1 A to 2.9 A) |
| Maximum current of the emitter | 3 A for pulses of 100 microseconds at a duty cycle of 10 % (datasheet). 1 A continuous. |
| Radiant intensity of all emitters during a flash | Approximately 21 W/sr on the axis (calculated) |
| Total current during a flash | Approximately 15 A (calculated, range 13 A to 17 A) |
| Maximum time of one flash | Revision O: 40.0 to 50.8 microseconds over all tolerances (hardware limit, calculated). Revision N: approximately 47 microseconds. |
| Minimum time between two flashes | Revision O: 300 to 382 microseconds over all tolerances (hardware limit, calculated). Revision N: approximately 300 microseconds. |
| Current of flash 10 in a sequence at the minimum time between flashes | Approximately 91 % of flash 1 for flashes of 12 microseconds. Approximately 70 % for flashes of 47 microseconds (calculated). |
| Current of flash 7 in a sequence of 7 flashes that are 2000 microseconds apart | Approximately 95 % of flash 1 for flashes of 12 microseconds. Approximately 90 % for 24 microseconds and 84 % for 40 microseconds (calculated, [safety document](../../docs/safety.md), section 2.4). |
| Capacitor bank | 2 x 1000 microfarad. Revision O: radial, through-hole, low ESR. |
| Resistance between the supply and the bank | 34 ohm (2 x 68 ohm in parallel) |
| Current if the switch stays on because of a failure | Approximately 0.3 A in total (calculated) |
| Switch | N-channel MOSFET AOD4184A, between the strings and ground |
| Gate driver | UCC27511A, supply held at 12 V |
| Current sensor | 10 milliohm resistor. TP4 shows 10 mV for each ampere. |

Revision L has no links in the strings. Each string resistor connects directly to the switch.
Use the flash time to set the brightness.

### 3.4 Camera interface

| Parameter | Value |
| --- | --- |
| Connectors | J4 (CAM A) and J5 (CAM B), JST PH, 4 pins, side entry. Revision O: also J7 (CAM C) and J8 (CAM D), an optional section; through-hole connectors (revision N: surface-mount). |
| Pin 1 | FSIN: trigger output to the camera |
| Pin 2 | Ground |
| Pin 3 | STROBE: input from the camera |
| Pin 4 | Ground |
| Trigger input of the camera | The LED of an optocoupler, with 200 ohm in series on the camera (camera datasheet) |
| Trigger output | Directly from a controller pin at 3.3 V. The camera makes an image at the change from low to high. Measured in the trigger mode (27 December 2026, issue #502): one change opens the shutter three times, and the image comes from the second opening, approximately 9 ms after the change. |
| Trigger current | Approximately 9 mA for each camera (calculated) |
| Links in the trigger outputs | R51 (camera A) and R52 (camera B), 0 ohm. In revision N these are permanent parts (assembled by the board maker). To decrease the trigger current, put a resistor in the trigger wire of the camera cable. |
| Strobe output of the camera | The transistor of an optocoupler: a switch between the two strobe pins. The switch is closed while the shutter is open (camera datasheet). |
| Strobe input | A 4.7 kilohm resistor to 3.3 V (R111, R112) and a 1 kilohm resistor in series to the controller pin (R54, R56) |
| Strobe signal at the controller | Low while the shutter is open. High when the shutter is closed or when no camera is connected. |
| Current in the camera switch | 0.7 mA (calculated) |

GPIO17 gives the trigger for camera A. GPIO11 gives the trigger for camera B. Revision O: GPIO3 gives the trigger for camera C and GPIO46 for camera D. R59 and R60 (100 kilohm) hold these two lines low; they are always installed. Links R51, R52, R53, R55 are 0 ohm. To decrease the trigger current, put a resistor in the trigger wire of the camera cable or (revision O, assembled by hand) fit a resistor in place of the link. The strobe inputs of cameras C and D are GPIO42 and GPIO41.
The camera has two headers with two pins each: one for the trigger and one for the strobe. A plus sign shows the positive pin of each header.
Pin 1 of J4 and J5 connects to the positive trigger pin. Pin 3 connects to the positive strobe pin.

### 3.5 Impact trigger

| Parameter | Value |
| --- | --- |
| Microphone | Revision O: electret capsule, 6 mm, approximately -42 dBV/Pa, through-hole, bias R78 (2.2 kilohm), supply filter R77 1 kilohm and C74 47 uF (corner approximately 3.4 Hz). Revision N: ZillTek ZTS6117, MEMS, top port. On the front of the board. |
| Amplifier gain | 5 (no shunt on J9), 23 (shunt on pins 1-2), 105 (shunt on pins 2-3) |
| Frequency range of the amplifier | Approximately 340 Hz (revision N) or 320 Hz (revision O) to 16 kHz (calculated) |
| Threshold adjustment | RV1. Revision O: multi-turn trimmer, through-hole. |
| Trigger range, no shunt | Approximately 98 to 119 dB SPL (calculated, for a constant tone) |
| Trigger range, gain 23 | Approximately 85 to 106 dB SPL (calculated, for a constant tone) |
| Trigger range, gain 105 | Approximately 72 to 93 dB SPL (calculated, for a constant tone) |
| Output to the controller | MIC_TRIG_N on GPIO18. The signal is low when the sound is above the threshold. |
| Microphone source | Header J6: pin 1 3.3 V, pin 2 signal, pin 3 microphone on the board, pin 4 ground. A shunt on pins 2-3 selects the microphone on the board. For an external module, remove the shunt and use pins 1, 2 and 4. |

### 3.6 Side radar

Revision O has no radar circuit on the board. It has two radar expansion ports. [The radar expansion ports](radar-expansion-header.md) give the pinout, the supplies, the current limits and the controller pins. The table below is for revision N.

| Parameter | Value |
| --- | --- |
| Module | RFbeam K-LC2, 24 GHz, outputs I and Q |
| Beam | 80 degrees x 34 degrees. The 80 degree direction is horizontal. |
| Amplifier gain | 101 for each channel |
| Frequency range of the amplifier | Approximately 16 Hz to 16 kHz (calculated) |
| Converter | PCM1808, stereo, I2S output |
| Sample rate | 48 kHz with a master clock of 12.288 MHz |
| Master clock | The controller supplies it on GPIO7. |
| Channels | Q is the left channel. I is the right channel. |
| Supply | 5 V from a regulator on the 15 V supply |

The radar section operates only when the USB-C power supply is connected.

### 3.7 Controller pins

[The hardware interface document](../../software/docs/hardware-interface.md) gives the rules for the firmware.

The controller is an ESP32-S3 development board with the pin sequence of the ESP32-S3-DevKitC-1.
It has two rows of 22 pins. The rows are 25.4 mm apart. The module is an ESP32-S3-WROOM-1 (N16R8).
Revision N: all signals are on the row that points into the board (J2). The other row (J3) connects only to ground. Revision O: J2 has the same signals as in revision N and also GPIO3 and GPIO46. J3 carries the new signals of revision O.

| Controller pin | Signal on the board | Function |
| --- | --- | --- |
| GPIO4 | I2S_DIN | Data from the radar converter |
| GPIO5 | I2S_BCLK | Bit clock to the radar converter |
| GPIO6 | I2S_WS | Word clock to the radar converter |
| GPIO7 | MCLK_MCU | Master clock to the radar converter |
| GPIO8 | FLASH_MCU | Flash command output |
| GPIO9 | ARM_MCU | ARM output |
| GPIO10 | VBANK_SNS | Bank voltage (analog input) |
| GPIO11 | FSIN_B_CMD | Trigger output to camera B |
| GPIO12 | IO12 | Debug header J12 |
| GPIO13 | IO13 | Debug header J12 |
| GPIO14 | IO14 | Debug header J12 |
| GPIO15 | STB_A | Strobe signal from camera A. Low while the shutter is open. |
| GPIO16 | STB_B | Strobe signal from camera B. Low while the shutter is open. |
| GPIO17 | FSIN_A_CMD | Trigger output to camera A |
| GPIO18 | MIC_TRIG_N | Impact trigger input |

Revision O: GPIO4 to GPIO7 go to the radar port RADAR 1 (same functions, through 100 ohm and 47 ohm). New pins of revision O:

| Controller pin | Signal on the board | Function |
| --- | --- | --- |
| GPIO3 | FSIN_C_CMD | Trigger output to camera C |
| GPIO46 | FSIN_D_CMD | Trigger output to camera D |
| GPIO42 | STB_C | Strobe signal from camera C. Low while the shutter is open. |
| GPIO41 | STB_D | Strobe signal from camera D. Low while the shutter is open. |
| GPIO47 | R2_MCLK_MCU | Master clock of RADAR 2 (I2S1) |
| GPIO40 | R2_BCLK_MCU | Bit clock of RADAR 2 (I2S1) |
| GPIO39 | R2_WS_MCU | Word clock of RADAR 2 (I2S1) |
| GPIO21 | R2_DIN_MCU | Data from RADAR 2 (I2S1) |
| GPIO1 | I2C_SDA | I2C data, both radar ports |
| GPIO2 | I2C_SCL | I2C clock, both radar ports |

[The radar expansion ports](radar-expansion-header.md), section 6, and the board README give the reason why each new pin is safe at boot.

Revision N does not use the strapping pins (GPIO0, GPIO3, GPIO45, GPIO46), the USB pins (GPIO19, GPIO20), the PSRAM pins (GPIO35 to GPIO37), the LED pins (GPIO38, GPIO47, GPIO48) and the UART pins. Revision O uses GPIO3, GPIO46 and GPIO47 (table above) and does not use GPIO0, GPIO45, GPIO19, GPIO20, GPIO35 to GPIO38, GPIO48 and the UART pins.

### 3.8 Other connectors

| Connector | Pins |
| --- | --- |
| J10 (SAFE) | 1 ARM, 2 ground, 3 not connected |
| J12 (DEBUG) | 1 3.3 V, 2 GPIO12, 3 GPIO13, 4 GPIO14, 5 ground, 6 ground |
| J13 (SYNC) | 1 flash signal at 5 V logic, 2 ground, 3 not connected, 4 not connected. Revision O: an optional section. |
| J14 (RADAR 1), J15 (RADAR 2), revision O | 2 x 7 box header: 1 +15V_EXP, 2 GND, 3 GND, 4 +5V, 5 +3V3, 6 GND, 7 MCLK, 8 GND, 9 BCLK, 10 WS, 11 DATA, 12 GND, 13 SDA, 14 SCL. Optional sections. |

The voltage at GPIO10 is 0.130 times the voltage of the bank.

## 4. Safety functions in the hardware

- A flash is possible only when the ARM signal is high. A resistor holds ARM low during reset.
- A shunt on J10 pins 1-2 (SAFE) holds ARM low. The controller cannot make a flash in this condition. The shunt does not prevent light from the emitters if the switch has a failure.
- R102 (470 ohm) is between the controller pin and ARM. ARM gets to approximately 2.7 V (calculated). Revision O: R36 (ARMED lamp) is 2.2 kilohm, so ARM gets to approximately 2.9 V (calculated); the input threshold of U2 is 2.3 V (0.7 x 3.3 V).
- The hardware stops each flash after approximately 47 microseconds (revision O: 40.0 to 50.8 microseconds, calculated over all tolerances).
- The hardware prevents a new flash for approximately 300 microseconds after each flash (revision O: 300 to 382 microseconds).
- A capacitor connects the logic to the gate driver. If the logic output stays high, the strobe goes off after approximately 0.2 milliseconds (calculated).
- The resistors R2 and R3 (68 ohm each) keep the continuous current to approximately 0.3 A if the switch stays on. This current is not safe for the eyes at a distance of less than 77 mm.
- The supply of the gate driver stays at 12 V if the power supply gives 20 V.
- D5 ("ARMED") comes on when ARM is high.
- D8 ("IR ON") comes on while the switch node is low. A continuous light shows that the emitters are on continuously. One flash gives a very short light that you can possibly see. This is normal.
- The test points TP8 and TP9 connect to the flash limiter through 10 kilohm. A probe at these test points cannot change the flash limiter.

## 5. Safety limits

These functions protect the emitters.
They also set the maximum radiation that a person can receive.
[The safety document](../../docs/safety.md) gives the result of the exposure calculation.

**WARNING: THE EMITTERS GIVE INFRARED RADIATION THAT YOU CANNOT SEE. DO NOT LOOK AT THE EMITTERS WHEN THE BOARD HAS POWER. USE A CAMERA TO SEE IF THE STROBE OPERATES.**

The exposure calculation is a calculation from datasheet values. No person measured the radiation.
Keep a distance of 100 mm or more between the emitters and the eyes of persons and animals.
If a failure keeps the emitters on, the radiation can be dangerous to the eyes at a distance of less than 77 mm. This failure is not probable, but you must include it when you select the position of the system.

## 6. Items that are not specifications at this time

- Revision O: all its values. No board of revision O exists.

- The delay between the camera trigger and the start of the exposure. First values are measured (issue #502): the image comes from the opening that starts 9.08 ms after the trigger, at approximately 120 frames each second.
- The delay of the strobe signal when the shutter closes. The optocoupler of the camera opens slowly.
- The trigger current that the camera needs.
- The accuracy of the measured ball speed and direction.
- The sound level of an impact at the microphone.

Measure the items that have no value on the board of revision N.
