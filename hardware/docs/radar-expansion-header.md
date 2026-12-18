# FlopShot radar expansion ports

Applies to: timing and strobe board, revision O (design of 17 December 2026, corrected on 18 December 2026 after the
review of pull request #315), and its daughterboards (additions of 18 December 2026 after the review of pull request #317).

## 1. About this document

This document gives the definition of the two radar expansion ports of the timing and strobe board,
revision O. A radar module and its circuit are on a daughterboard. The daughterboard connects to one
of the two ports through a ribbon cable or directly.

The text obeys the writing rules of ASD-STE100, Simplified Technical English. An STE checker tool did
not examine the text.

## 2. Status

- Revision O is a design. No board of revision O exists. No person measured the values in this
  document. The values that show "(calculated)" come from datasheets and from arithmetic.
- Revision N is the revision that the owner ordered. Revision N has the radar circuit (K-LC2 module,
  amplifier, PCM1808 converter and 5 V regulator) on the main board. Revision N has no radar port.
- The K-LC2 daughterboard is issue #314. The K-LC7 daughterboard is not designed.
- The owner decided on 17 December 2026: two radar daughterboards can operate at the same time, a
  K-LC2 board (2 channels: I, Q) and a K-LC7 board (4 channels: I1, Q1, I2, Q2). Each board must
  also operate alone.
- **"K-LC2 and K-LC7 at the same time" is not proven.** It needs a converter for the K-LC7 board that
  the ESP32-S3 can read on its second I2S controller (section 8), and a bench test (section 8.3).

## 3. Summary

| Item | Value |
| --- | --- |
| Ports | 2: RADAR 1 (J14) and RADAR 2 (J15), at the bottom edge of the board (second layout). RADAR 1 is on the right, on the side of camera A. |
| Connector | 2 x 7 shrouded box header, 2.54 mm pitch, vertical, through-hole, with a key slot. Holes 1.1 mm. |
| Pinout | The same on the two ports (section 5) |
| Data | Digital audio (I2S or TDM) from the daughterboard to the controller, one data line for each port |
| Clocks | MCLK, BCLK and WS from the controller, one set for each port, each line with its own series resistor |
| Control bus | I2C, one bus for the two ports |
| Cable | Ribbon cable for IDC connectors, 150 mm maximum, or a direct plug |
| Optional | Each port is an optional section. Do not install it if you do not use a radar daughterboard. |

## 4. Why the converters are on the daughterboards

The radar outputs are small: approximately 0.06 mV at the module for a ball at 0.5 m (calculated
for revision N). The strobe switches approximately 15 A on the main board. Thus the radar signal
must not go through a ribbon cable as an analog signal at module level, and an amplified signal
in a cable is also a risk. Section 8 compares the options. The selected option is option (a):
each daughterboard has its amplifier and its converter, and sends digital data to the main board.

## 5. Pinout

The two ports have the same pinout. Pin 1 is the square pad. The key slot of the shroud is on the
side of pins 1, 3, 5, 7, 9, 11 and 13 (the odd row). On the board (second layout) the odd row is the upper
row, away from the bottom edge.

| Pin | Signal | Direction (from the main board) | Pin | Signal | Direction |
| --- | --- | --- | --- | --- | --- |
| 1 | +15V_EXP | Supply out | 2 | GND | |
| 3 | GND | | 4 | +5V | Supply out |
| 5 | +3V3 | Supply out | 6 | GND | |
| 7 | MCLK | Out | 8 | GND | |
| 9 | BCLK | Out | 10 | WS | Out |
| 11 | DATA | In | 12 | GND | |
| 13 | SDA | In and out (open drain) | 14 | SCL | Out (open drain) |

- Correction of 18 December 2026 (review of pull request #315): the first issue of this document had
  +5V on pin 3 and GND on pin 4. Now no supply pin is one pin pitch (2.54 mm, in the same row or in
  the same column) from a different supply pin. A solder bridge or a bent pin between two adjacent
  pins cannot connect two supplies.
- In a ribbon cable the conductors are in the sequence of the pin numbers (1, 2, 3, ... 14). Thus
  MCLK (pin 7) has GND on its two sides (pins 6 and 8), and DATA (pin 11) has GND on one side (pin 12).
  BCLK and WS are adjacent. They are synchronous signals. Crosstalk between BCLK and WS was not checked.

### 5.1 Signals of each port

| Signal | RADAR 1 (J14) | RADAR 2 (J15) | Part on the main board |
| --- | --- | --- | --- |
| MCLK | GPIO7, I2S0 master clock | GPIO47, I2S1 master clock | R100 (port 1), R45 (port 2): 47 ohm in series, at the controller pin |
| BCLK | GPIO5, I2S0 | GPIO40, I2S1 | R43, R46: 47 ohm in series, at the controller pin |
| WS | GPIO6, I2S0 | GPIO39, I2S1 | R44, R47: 47 ohm in series, at the controller pin |
| DATA | GPIO4, I2S0 data in | GPIO21, I2S1 data in | R40, R48: 100 ohm in series. R65, R66: 100 kilohm to ground at the controller pin (always installed) |
| SDA | GPIO1 | GPIO1 (same bus) | R61: 4.7 k pull-up to +3V3 |
| SCL | GPIO2 | GPIO2 (same bus) | R62: 4.7 k pull-up to +3V3 |

- RADAR 1 uses the same controller pins as the radar converter of revision N (GPIO4 to GPIO7, I2S0).
  A K-LC2 daughterboard with a PCM1808 converter on RADAR 1 thus uses the present firmware pins
  without a change (section 9).
- **R65 and R66 (100 kilohm pull-downs on the data inputs) are always installed**, also when the ports are
  not. Without a radar board, GPIO4 has no connection. The present firmware has the setting
  `radar_enable` = 1 as default, and noise on a floating GPIO4 can then start a shot. With R65 the
  converter reads zeros. Also set `radar_enable` to 0 when no radar board is connected.
- Each port has its own MCLK. Reasons:
  - Each I2S controller of the ESP32-S3 has its own clock. The two ports can thus use different
    sample rates and different converters.
  - One controller pin drives one cable. The load of the cable is not doubled.
  - A fault on one cable (for example a short circuit of MCLK) does not stop the other port.
  - The ESP-IDF documentation gives this rule: if independent MCLK outputs are necessary, they must
    come from different I2S controllers.
- The series resistors at the clock pins decrease the edge speed and the reflections on the
  cable. 47 ohm plus the output resistance of the pin is near the impedance of a ribbon cable
  conductor beside a ground conductor (approximately 100 ohm, not measured).
- The daughterboard must put a series resistor (22 to 100 ohm) at the output of its converter on
  DATA. R40 and R48 on the main board only protect the controller pin if the two sides drive the
  line at the same time.
- I2C is one bus for the two ports. Each device on the bus must have a different address (section 7.6).
  The pull-up resistors are on the main board. A daughterboard must not have pull-up resistors
  that are stronger than 10 k.
- If no daughterboard uses I2C, GPIO1 and GPIO2 are two spare pins on the two ports. They are ADC1
  channels 0 and 1 of the ESP32-S3. Do not install R61 and R62 if you use the pins as analog inputs.

### 5.2 Supplies of each port

Each port has its own resettable fuse (PTC) in each supply line, and a series resistor in +15V_EXP.
A short circuit on one port does not remove the supply of the other port or of the main board.

| Supply | Source on the main board | Parts, port 1 / port 2 | Rating | Design current for each port | Total for the two ports |
| --- | --- | --- | --- | --- | --- |
| +15V_EXP | +15V rail after D1 | F2 / F5, then R63 / R64 (4.7 ohm, 1 W, 2512) | Fuse 0.2 A hold, 0.46 A trip, 24 V, 0.35 ohm | 150 mA maximum | 300 mA |
| +5V | 5V pin of the controller board (USB of the controller board) | F3 / F6 | 0.1 A hold, 0.3 A trip, 15 V, 1.0 ohm | 50 mA maximum | 100 mA |
| +3V3 | 3V3 pin of the controller board | F4 / F7 | 0.1 A hold, 0.3 A trip, 15 V, 1.0 ohm | 50 mA maximum | 100 mA |

- The fuse values come from the LCSC data of 17 December 2026 (BSMD1206-020-24V, C883117;
  SMD0805-010, C70054). After a trip the resistance can be up to 2.7 ohm (0.2 A fuse) and 6 ohm (0.1 A fuse).
- At 50 mA, a 0.1 A fuse drops 0.05 V (new) to 0.3 V (after a trip) (calculated). Thus a daughterboard must
  not use +3V3 or +5V from the port as the supply of its analog circuits. Make the analog supply on the
  daughterboard from +15V_EXP with a linear regulator. Use +3V3 from the port for the digital interface
  of the converter (IOVDD).
- +5V and +3V3 are present when the controller board has USB power. +15V_EXP is present only when the
  USB-C power input has power.
- The fuse F1 at the USB-C input is 0.75 A hold in revision O (0.5 A in revision N). The bank charge
  current (up to 0.44 A for a short time, through R2 and R3) and the two ports (up to 0.3 A) can then
  flow at the same time. The margin to the hold current is 0.01 A in this worst case; the bank charge
  current decreases with a time constant of approximately 70 ms (calculated).

#### 5.2.1 +15V_EXP: voltage range

| Condition | Voltage at pin 1 (calculated) |
| --- | --- |
| USB-C power connected, before the charger gives 15 V (USB default 5 V) | Approximately 4.5 V (5 V less the diode D1) |
| Normal operation (the charger gives 15 V) | Approximately 14.5 V, less the drop in R63/R64 (0.7 V at 150 mA) |
| A charger that gives 20 V | Approximately 19.5 V |
| Fault: R7 wrong or open, so that U10 requests more than 15 V | Up to approximately 28 V (the CH224A datasheet gives 28 V for its highest setting) |
| Transient on the 15 V rail | Limited by D2 (SMAJ20A): it starts to conduct at approximately 22 V and clamps at approximately 32 V at its peak pulse current (typical values of the SMAJ20A family, not read from the datasheet of this maker) |

- A daughterboard must use input parts (regulator, capacitors, protection) rated **30 V or more** on
  +15V_EXP. 35 V gives margin to the clamp level of D2.
- Below approximately 7 V, a 5 V linear regulator on the daughterboard cannot give 5 V (5 V plus its dropout,
  plus margin). The K-LC2 needs 4.75 V or more (RFbeam datasheet). Thus a radar board does not operate before
  the charger gives 15 V. The firmware must ignore the radar data until the bank voltage (GPIO10) shows
  the 15 V supply.

#### 5.2.2 +15V_EXP: current, capacitance and short circuit

- **Why 4.7 ohm and not 22 ohm** (the review proposed 22 ohm, "or another value with a calculation"):
  - With 22 ohm, a short circuit on pin 1 gives 14.5 V / (22 + 0.35) ohm = 0.65 A. This is only 1.4 times the
    trip current of the 0.2 A fuse (0.46 A). The trip time at this current is not given in the data that we
    have; it is probably seconds. The resistor then dissipates 0.65 A x 0.65 A x 22 ohm = 9.3 W, in a 1 W part,
    for that time.
  - With 4.7 ohm, a short circuit gives approximately 14.5 V / (4.7 + 0.35) ohm = 2.9 A (less if the charger or
    F1 limits the current). That is 6 times the trip current. The LCSC data gives 0.1 s as the maximum time to
    trip for the 0.2 A fuse (the test current was not read). The resistor then gets approximately 40 W x 0.1 s =
    4 J. It can be damaged. It is then the weak point, and the main board is not damaged.
  - At the design current (150 mA), 4.7 ohm dissipates 0.11 W and drops 0.7 V.
- **Maximum capacitance on +15V_EXP: 22 uF for each daughterboard** (all capacitors between +15V_EXP and GND,
  before the regulator of the daughterboard). Calculation:
  - The USB Power Delivery specification, revision 3.0 version 1.1 (table 7-19 and 7-20; read from a copy on a
    secondary host, not from usb.org): cSnkBulkPd (sink capacitance after the power contract) 100 uF maximum;
    cSnkBulk (at attach) 10 uF maximum; vSrcSlewPos (rise of the source voltage) 30 mV/us maximum; pSnkStdby
    (power of the sink while the voltage changes) 2.5 W maximum. These values were not checked against a later
    revision of the specification.
  - The main board has 12 uF on the input (C1, C9, C10). Two daughterboards with 22 uF each give 56 uF, less
    than 100 uF.
  - While the voltage rises from 5 V to 15 V at 30 mV/us, 22 uF takes 22 uF x 30 mV/us = 0.66 A (R63 with
    22 uF has a time constant of 0.1 ms, shorter than the 0.33 ms rise, so the current follows the rise).
    This current lasts 0.33 ms. The bank of the main board also takes current through R2 and R3 at this time
    (up to approximately 0.29 A). The main board is thus above the 2.5 W of pSnkStdby during the rise; revision N
    is the same. No charger was tested.
  - When a daughterboard is connected to a port that has power (do not do this), the peak current is
    approximately 2.9 A for approximately 0.1 ms. Connect and disconnect daughterboards only when the USB-C
    power input is disconnected.
  - The 12 uF on the input of the main board is more than the 10 uF of cSnkBulk at attach. Revision N has the same
    capacitance (C1 is 10 uF on the 15 V rail behind D1). This was not changed in revision O.
- **Capacitance after the regulator of a daughterboard: not defined.** It does not count in the 22 uF, because the
  regulator limits its charge current. The regulator charges it from +15V_EXP at the regulator's current limit, after
  the supply comes on and during the rise from 5 V to 15 V. A sound limit needs the current limit of the regulator, the
  trip time of the fuse of the port and the behaviour of the charger; these were not examined. Example, the K-LC2 board:
  30.4 uF on its 5 V rail, charged by its L78M05 at 0.3 A to 0.7 A (datasheet short-circuit values) for about 0.2 ms to
  0.5 ms (estimate). Keep the capacitance after the regulator as small as the circuit allows.
- **Capacitance on +3V3 and +5V of the port: not defined.** These are the supplies of the controller board (its 3.3 V
  regulator and its USB 5 V), through 0.1 A fuses (1 ohm). They can be present when a daughterboard is connected (with
  the controller's USB). Their limits were not examined. Example, the K-LC2 board: 10.2 uF on +3V3, nothing on +5V.

#### 5.2.3 Supply of the radar modules

| Module | Supply (RFbeam datasheet) | Current | Linear 5 V regulator from +15V_EXP (calculated) |
| --- | --- | --- | --- |
| K-LC2 | 4.75 V to 5.25 V | 35 mA (typical, read from the datasheet table) to 65 mA (maximum) | Board with amplifier and PCM1808: approximately 70 mA total (revision N figure). At 13.8 V in (14.5 V less 0.7 V) the regulator dissipates (13.8 - 5) V x 0.07 A = 0.62 W. Revision N put 68 ohm (R98) before its regulator to take part of this heat. |
| K-LC7 | 3.2 V to 5.5 V (built-in regulator) | 90 mA (one value in the datasheet) | Module plus four amplifier channels and a converter: estimate 0.12 A. At 13.8 V in, (13.8 - 5) V x 0.12 A = 1.06 W. Use a dropping resistor before the regulator, as revision N did, or a larger regulator package. |

The K-LC7 values come from its datasheet, revision C, 12/2018 (a distributor's copy). Its output offset is
+/-200 mV. Its outline (approximately 38 mm x 25 mm) was not confirmed from the drawing.

#### 5.2.4 Charger voltages and supply order for a daughterboard

The main board asks the charger for 15 V. A charger that does not give 15 V can settle on 9 V or 12 V; a fault of R7
can give 20 V or up to 28 V (section 5.2.1).

- A daughterboard must **operate from 9 V to 15 V chargers** where its circuit allows it (a linear 5 V regulator with
  a dropout of 2 V or less, and no dropping resistor, allows it). If it cannot, its README says from which charger
  voltage it operates.
- A daughterboard must have **no damage at 20 V and in the 28 V fault** (parts rated 30 V or more, section 5.2.1;
  a regulator with thermal protection). It need not operate there.
- With the USB default 5 V (before the contract) a daughterboard does not operate. Its parts must stay inside their
  ratings.
- **Supply order:** +3V3 and +5V come with the USB of the controller board; +15V_EXP comes later, when the charger
  gives its voltage. A daughterboard must tolerate this. A converter that does its power-on reset from its digital
  supply only (for example the PCM1808, datasheet 7.3.4) needs a new reset when its analog supply comes. For the
  K-LC2 board: give the firmware command `radar restart` after the 15 V supply is present (the restart stops MCLK, and a
  clock halt resets the PCM1808).

What the K-LC2 board does (its README, section "Supply", with R14 = 0 ohm as fitted; typical / maximum current
53 mA / 86 mA):

| Charger | K-LC2 board |
| --- | --- |
| 5 V | Does not operate (5 V rail about 2 to 2.5 V). No part above its rating. |
| 9 V | Operates (regulator input about 8.1 V, 1 V of margin). |
| 12 V | Operates. |
| 15 V | Operates. Regulator 0.49 W typical, 0.78 W maximum. |
| 20 V | Operates; regulator up to 1.21 W, near its thermal limit at the maximum current. No damage. |
| 28 V (fault) | Inside the 35 V rating of the regulator; its thermal protection can decrease the output. No damage. |

With the option R14 = 68 ohm 2 W the K-LC2 board needs a 15 V charger (it drops out below about 13.8 V at the
maximum current).

## 6. Controller pins and boot safety

The new pins come from the outer pin row of the controller board (J3) and from the two pins of the
inner row that revision N did not use (GPIO3, GPIO46). Section 3.7 of
[the specifications](specifications.md) gives the full pin map. The data of the pins comes from the
ESP32-S3 datasheet, version 2.2 (tables 2-1, 2-2 and 3-1 to 3-5).

| Pin | Use | State at reset | Power-up glitch | Why it is safe |
| --- | --- | --- | --- | --- |
| GPIO47 | RADAR 2 MCLK (output) | Input | None listed | Not a strapping pin. 3.3 V on the WROOM-1 N16R8 (1.8 V only on modules with an R8V or R16V chip). Not used by the RGB LED on Espressif's board versions (GPIO38 or GPIO48). |
| GPIO40 | RADAR 2 BCLK (output) | Input (MTDO) | None listed | JTAG uses the USB Serial/JTAG controller when the eFuses are not burnt (default). Thus MTDO is not driven. |
| GPIO39 | RADAR 2 WS (output) | Input with weak pull-up (MTCK) | None listed | A weak high level on WS has no effect on a converter before its clocks start. |
| GPIO21 | RADAR 2 DATA (input) | No function enabled | None listed | Input. R66 holds it low when no board is connected. Not a strapping pin. |
| GPIO1 | I2C SDA | Input | Low, 60 us | A low pulse on the two I2C lines can look like a start condition. The firmware must clear the bus (nine clock pulses and a stop condition) before it uses I2C. |
| GPIO2 | I2C SCL | Input | Low, 60 us | As for GPIO1. |

## 7. Daughterboard interface

### 7.1 Clocks and format on RADAR 1 (what the present firmware does)

From `software/firmware/main/radar.c` (firmware 0.6.1): I2S0 is the master, receive only, standard
(Philips) I2S format, stereo, 32-bit slots, sample rate 48 kHz. MCLK = 256 x 48 kHz = 12.288 MHz on GPIO7.
BCLK = MCLK / 4 = 3.072 MHz. WS = 48 kHz. The left slot is Q, the right slot is I. The firmware takes
the upper 24 bits of each slot. The firmware starts BCLK and WS immediately after MCLK.

**Bit position in the slot.** The data starts one BCLK period after each WS edge (I2S delay of one bit), MSB first,
two's complement. A 24-bit converter (PCM1808 in I2S mode, FMT = low: 24 bits, MSB first) fills bits 31 to 8 of the
32-bit slot; bits 7 to 0 are not used. The firmware takes the slot shifted right by 8 bits
(`radar_s24_from_slot` in `software/firmware/main/radar_dsp.h`). WS low is the left slot (Q), WS high the right slot (I).

The present firmware does not use RADAR 2 or I2C.

### 7.2 Logic levels

All port signals are 3.3 V logic. The ESP32-S3 inputs (DATA) need 0.75 x 3.3 V = 2.5 V or more for a high
and 0.25 x 3.3 V = 0.8 V or less for a low (ESP32-S3 datasheet, DC characteristics). Do not connect a 5 V
output to a port pin. The outputs (MCLK, BCLK, WS) are 3.3 V push-pull through 47 ohm.

**Clock inputs on a daughterboard.** The 47 ohm resistors at the controller pins are the source termination of MCLK,
BCLK and WS. A daughterboard needs no series resistor and no termination at its clock inputs. Keep the load small: the
inputs of one converter on short tracks. Example, the K-LC2 board: each clock goes to one PCM1808 input only (SCKI, BCK,
LRCK; 5 V tolerant SCKI, Schmitt-trigger BCK and LRCK with 50 kohm pull-downs), no resistor, tracks of 42 mm to 54 mm.
The DATA output has the series resistor of section 5.1 (K-LC2 board: 47 ohm). The PCM1808 datasheet gives its output
timing for 20 pF of load; DATA with 150 mm of cable is probably more (not measured).

### 7.3 Connectors, cable and keying

| Item | Part | Note |
| --- | --- | --- |
| Header on the main board | 2 x 7 box header, vertical, 2.54 mm (LCSC C132432, Ckmtw B-3000S14P-0110) | Its drawing shows straight pins, 1.1 mm holes, 8.8 mm body height and a 4.4 mm key slot. The word "vertical" is not in the drawing. Check the part before an order. |
| Header on a daughterboard (cable version) | The same part (LCSC C132432) and the same KiCad footprint (`Connector_IDC:IDC-Header_2x07_P2.54mm_Vertical`, holes 1.1 mm) | Pin 1 is the square pad. Odd pins (1, 3, ... 13) in one row; the key slot of the shroud is on the side of the odd row, as on the main board. A straight cable then connects pin n to pin n. The K-LC2 board does this. |
| Plug on the cable | 2 x 7 IDC female connector with a key, 2.54 mm (LCSC C5274610, ZHOURI FC-2.54-14P) | |
| Cable | 14-way flat ribbon cable, 1.27 mm pitch | Not found on LCSC on 18 December 2026. Use any 14-way 1.27 mm ribbon cable. |
| Length | 150 mm maximum | |

- Use keyed plugs and a keyed header on the daughterboard. A plug with no key can go on the header the
  wrong way round. Then pin 1 (+15V_EXP) connects to pin 14 (SCL, GPIO2) of the other side, and pin 4 (+5V)
  to pin 11 (DATA): this destroys the controller board.
- A daughterboard that plugs directly onto the port needs a 2 x 7 female header that faces down and the
  key in the same orientation.
- A socket that is crimped on the wrong face of the cable changes odd and even pins at that end; the keys still fit.
  This connects +15V_EXP, +5V, +3V3, MCLK and DATA of the main board together through the ground of the daughterboard,
  and can destroy the controller board. Measure each conductor of a new cable from end to end (pin n to pin n) before
  its first use.

### 7.4 Mechanical limits

**Mechanical rules for a daughterboard (size, holes, how it is fixed, cable exit, orientation of a radar beam) are not
defined.** Each daughterboard README gives its own (the K-LC2 board: 84 x 70 mm, three M3 holes, beam axis printed).

Only the header position is defined. The headers are at the top edge of the board, J14 with its pin 1 at
66 mm from the left edge, J15 with its pin 1 at 100 mm, both 10 mm from the top edge (pin row of pin 1).
The space above the main board near the headers was not checked for a daughterboard that plugs on
directly: the controller board stands approximately 16 mm high beside them, and the mounting holes H1 and
H2 are in the top corners. A daughterboard on a ribbon cable has no limit from the main board.


Only the header position is defined. Second layout of revision O (150 mm x 100 mm): the headers are at the
bottom edge of the board, J14 (RADAR 1) with its pin 1 at 131.0 mm from the left edge, J15 (RADAR 2) with its pin 1
at 97.0 mm, both 92.2 mm from the top edge (pin row of pin 1, the row of the odd pins, the upper row). The bodies are
from 88.5 mm to 98.4 mm from the top edge; the bottom edge is at 100 mm. A ribbon cable leaves the plug toward the
front and folds down past the bottom edge: it does not cross the emitters (top edge), the view of the cameras or the
USB-C plugs (left edge). On the unit the K-LC2 daughterboard is probably on the side of camera A or below the board
(enclosure README, issue #284); RADAR 1 is the port on that side.
The space in front of the main board near the headers was not checked for a daughterboard that plugs on
directly: the debug header J12 and the sync connector J13 are 11 mm to 16 mm above the headers, the antenna end of
the controller board is 8 mm to the left of J15, and the mounting hole H4 is in the bottom right corner. A
daughterboard on a ribbon cable has no limit from the main board.

### 7.5 Grounding

- The port has five ground pins (2, 3, 6, 8, 12). Connect all of them on the daughterboard.
- Make one ground plane on the daughterboard. Connect the analog ground of the amplifier and the converter
  to it at one point, near the converter.
- Do not connect the daughterboard ground to the main board by another path (for example a metal frame that
  touches the ground of both boards). A second path makes a loop for the strobe current.

### 7.6 I2C addresses and board identification

| Device | Addresses (7-bit) |
| --- | --- |
| PCM1808 (K-LC2 board) | None (no I2C) |
| ES7210 | 0x40 to 0x43 (pins AD0, AD1) |
| TLV320ADC5140 | 0x4C to 0x4F (pins ADDR0, ADDR1) |
| Recommended identification memory on each daughterboard | 24C02 type EEPROM, 0x50 to 0x57; one address for each board type (table below) |

Addresses of the identification memories (decided in the review of pull request #317, 18 December 2026):

| Address (7-bit) | Board type |
| --- | --- |
| 0x50 | K-LC2 board (memory U4, optional) |
| 0x51 | Reserved for the K-LC7 board |
| 0x52 to 0x57 | Reserved for future daughterboards |

- The firmware can identify a daughterboard by its I2C address or by an identification memory. A board with no I2C
  device and no memory (the K-LC2 board without U4) cannot be identified in this way. This is a recommendation for the
  daughterboards; nothing on the main board needs it. The present firmware does not read the memories.
- The two ports share one bus. Two boards of the same type (the same address) must not both carry the memory.
- The memory of a board that is not identified by its port (shared bus) tells only that the board type is present, not
  on which port.

### 7.7 Bandwidth of the Doppler signal

The Doppler frequency is f = 2 x v x f0 / c. At f0 = 24.125 GHz this is 161 Hz for each m/s of radial speed
(calculated).

| Object | Radial speed (estimate) | Doppler frequency |
| --- | --- | --- |
| Club head before the impact | 20 m/s to 55 m/s (less, because the club crosses the beam) | 3.2 kHz to 8.9 kHz |
| Ball after the impact | 30 m/s to 80 m/s | 4.8 kHz to 12.9 kHz |

At 48 kHz the converter passes up to 24 kHz. This is more than 12.9 kHz. The amplifier of revision N passes
16 Hz to 16 kHz.

## 8. Options for the converters (owner question of 17 December 2026)

The owner asked if an external converter (ADC) on the main board is necessary for six channels.
The table compares three options. Prices are LCSC prices of 17 and 18 December 2026 for one part.

| Item | (a) Converters on the daughterboards (selected) | (b) One multi-channel converter on the main board | (c) Mix: stereo converter on the main board, 4-channel converter on the K-LC7 board |
| --- | --- | --- | --- |
| Parts | K-LC2 board: PCM1808 (2 channels). K-LC7 board: a 4-channel converter (section 8.2) | Main board: a 4-channel converter and a PCM1808, or one 6 to 8 channel converter | Main board: PCM1808. K-LC7 board: 4-channel converter |
| Packages | PCM1808: TSSOP-14, 0.65 mm. 4-channel candidates: QFN or WQFN (section 8.2) | An 8-channel part is CS5368 (LQFP-48, 0.5 mm): it does not obey the beginner rule | As (a) and (b) |
| Noise and cable risk | Low. Only digital signals go through the cable. | High. Six analog signals of a few millivolts go through 150 mm of cable, near a 15 A switch. | Mixed: K-LC2 analog in the cable |
| Present firmware | K-LC2 board with PCM1808 on RADAR 1: same pins and same I2S0 setup as revision N | PCM1808 on the main board on GPIO4 to GPIO7: same as revision N | As (b) for the K-LC2 |
| Main board | No converter: simpler and cheaper for a beginner | A converter in QFN or LQFP: not for a beginner | One converter on the main board |

Reasons for option (a): the radar signals are small, a digital cable is not sensitive to the strobe current,
and the main board stays simple. GPIO1 and GPIO2 (pins 13 and 14) are ADC-capable if a board needs an
analog line without I2C.

### 8.1 What the ESP32-S3 can read

- The ESP32-S3 has two I2S controllers. In standard (I2S) mode each controller has one data input with two
  channels. **A second DATA line on a port would not help**: there are only two controllers, and each has
  one data input. Two stereo converters on one port can thus not be read.
- Four channels on one port need TDM mode on one data line. The ESP-IDF documentation for the ESP32-S3
  (section "TDM Mode" of the I2S page, read on 18 December 2026) gives this limit: up to 4 slots at 32-bit
  width, 8 slots at 16-bit width, 16 slots at 8-bit width. That is a frame of 128 bits (128 BCLK
  periods) or less.
- **Correction (review of pull request #315):** the first issue of this document named the TI PCM1865 as the
  converter for the K-LC7 board. The PCM186x uses a fixed TDM frame of 256 BCLK periods (PCM186x datasheet,
  section "Time Division Multiplex"). That is more than 128. The PCM1865 is thus not a candidate.

### 8.2 Two routes for a K-LC7 board on the six signal pins of RADAR 2

The port does not change: MCLK, BCLK, WS, DATA, and the shared SDA, SCL.

**Route 1: a TDM converter with a frame of 128 bits or less (4 x 32 or 8 x 16 bits).**

| Part | What its datasheet gives | Package | LCSC (18 December 2026) |
| --- | --- | --- | --- |
| TI TLV320ADC5140 (4 channels) | TDM, I2S, LJ; 16 to 32-bit words; BCLK to FSYNC ratios 16 to 2048, including 128 (4 x 32 bits); slave mode; makes its own clock from BCLK (MCLK not necessary); I2C 0x4C to 0x4F | WQFN-24, 4 mm x 4 mm, 0.5 mm pitch: leadless | C2876368, $4.26, 987 in stock |
| Everest ES7210 (4 channels) | I2S, LJ, DSP, TDM; 16 to 32-bit words; slave mode with MCLK from the host; I2C 0x40 to 0x43. The datasheet does not give the number of BCLK periods in a TDM frame: not confirmed | QFN-32, 4 mm x 4 mm: leadless | C365743, $0.89, 20,803 in stock |

Both are leadless packages. They do not obey the beginner rule. They are acceptable only on a daughterboard
that a person assembles with a stencil and hot air or a hot plate, or that a board maker assembles.
**No leaded 4-channel audio converter with a TDM frame of 128 bits or less was found.**

**Route 2: a simultaneous-sampling converter with SPI on the same pins** (the port pins are ordinary GPIO of
the ESP32-S3: MCLK can give the converter clock, BCLK the SPI clock, WS the chip select, DATA the data from
the converter; the data to the converter and a data-ready line would need SDA and SCL, which are shared with
RADAR 1).

| Part | What its datasheet gives | Package | LCSC (18 December 2026) |
| --- | --- | --- | --- |
| TI ADS131M04 (4 channels, simultaneous) | Up to 64 kSPS per channel (with an 8.192 MHz clock input); +/-1.2 V input at gain 1, gain 1 to 128; 2.7 V to 3.6 V supply; SPI | TSSOP-20 (pitch 0.65 mm for this body size, not confirmed from the drawing) or WQFN-20 | C2862562, $4.76, 2,725 in stock |

64 kSPS per channel is more than two times 12.9 kHz (section 7.7). Route 2 needs a new firmware driver (no
I2S), and the two I2C lines become SPI lines: then no other I2C device can be on the bus. This route was not
examined further. Microchip MCP3912A1 (SSOP-28) was seen in a distributor list only; its datasheet was not
read.

### 8.3 Bench test before the K-LC7 board is designed

Do this test on a controller board alone (not on the timing and strobe board), before the K-LC7 board is designed:

1. Start I2S0 as the present firmware does (standard mode, 48 kHz, MCLK on GPIO7).
2. At the same time start I2S1 in TDM mode with 4 slots of 32 bits (128 BCLK per frame), MCLK on GPIO47,
   BCLK on GPIO40, WS on GPIO39, DATA on GPIO21.
3. Connect a converter evaluation board (route 1) or a signal from a second controller in the same format.
4. Make sure that the two controllers give data without lost samples for 10 minutes, with Wi-Fi off.

Until this test passes, "K-LC2 and K-LC7 at the same time" is a plan, not a property of the board.

## 9. What revision O means for the K-LC2 daughterboard (issue #314)

The K-LC2 daughterboard is designed (not built, reviewed once): [its KiCad project and README](../radar-daughterboard-klc2/README.md).
The points where the first issue of this document was not sufficient for its design are now in sections 5.2.2, 5.2.4,
7.1 to 7.4, 7.6 and in this section.

- Put the K-LC2 board on RADAR 1. Use the revision N circuit: K-LC2 module, MCP6022 amplifier,
  PCM1808 converter, and a 5 V linear regulator from +15V_EXP (section 5.2.3).
- The PCM1808 is an I2S slave. It gets MCLK, BCLK and WS from GPIO7, GPIO5 and GPIO6. Its data
  output goes to GPIO4. This is the revision N connection, thus the present firmware reads it.
- The firmware of revision N reads Q on the left channel and I on the right channel. Keep this
  sequence on the daughterboard.
- The PCM1808 has no I2C. The K-LC2 board uses pins 13 and 14 only if its optional identification memory U4 is
  fitted (address 0x50, section 7.6). Fit it only if it is needed: a plug forced the wrong way round puts +15V_EXP on
  SCL, and the memory then conducts it into the board's +3V3. Two K-LC2 boards must not both carry it.
- Give the firmware command `radar restart` after the 15 V supply is present (section 5.2.4).
- Keep the capacitance on +15V_EXP at 22 uF or less. Use input parts rated 30 V or more.
- Use the pinout of section 5 (the corrected one: +5V on pin 4).
- On RADAR 2, the K-LC2 board operates only with a firmware that starts I2S1 on GPIO47, GPIO40,
  GPIO39 and GPIO21. The present firmware does not do this.
