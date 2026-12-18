# FlopShot radar expansion ports

Applies to: timing and strobe board, revision O (design of 17 December 2026).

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

## 3. Summary

| Item | Value |
| --- | --- |
| Ports | 2: RADAR 1 (J14) and RADAR 2 (J15) |
| Connector | 2 x 7 shrouded box header, 2.54 mm pitch, vertical, through-hole, with a key slot |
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
side of pins 1, 3, 5, 7, 9, 11 and 13 (the odd row).

| Pin | Signal | Direction (from the main board) | Pin | Signal | Direction |
| --- | --- | --- | --- | --- | --- |
| 1 | +15V_EXP | Supply out | 2 | GND | |
| 3 | +5V | Supply out | 4 | GND | |
| 5 | +3V3 | Supply out | 6 | GND | |
| 7 | MCLK | Out | 8 | GND | |
| 9 | BCLK | Out | 10 | WS | Out |
| 11 | DATA | In | 12 | GND | |
| 13 | SDA | In and out (open drain) | 14 | SCL | Out (open drain) |

In a ribbon cable the conductors are in the sequence of the pin numbers (1, 2, 3, ... 14). Thus:

- MCLK (pin 7) has GND on its two sides (pins 6 and 8).
- DATA (pin 11) has GND on one side (pin 12). Pin 12 isolates DATA from the I2C lines.
- BCLK and WS are adjacent. They are synchronous signals, thus crosstalk between them has no effect.

### 5.1 Signals of each port

| Signal | RADAR 1 (J14) | RADAR 2 (J15) | Part on the main board |
| --- | --- | --- | --- |
| MCLK | GPIO7, I2S0 master clock | GPIO47, I2S1 master clock | R100 (port 1), R45 (port 2): 47 ohm in series, at the controller pin |
| BCLK | GPIO5, I2S0 | GPIO40, I2S1 | R43, R46: 47 ohm in series, at the controller pin |
| WS | GPIO6, I2S0 | GPIO39, I2S1 | R44, R47: 47 ohm in series, at the controller pin |
| DATA | GPIO4, I2S0 data in | GPIO21, I2S1 data in | R40, R48: 100 ohm in series, at the controller pin |
| SDA | GPIO1 | GPIO1 (same bus) | R61: 4.7 k pull-up to +3V3 |
| SCL | GPIO2 | GPIO2 (same bus) | R62: 4.7 k pull-up to +3V3 |

- RADAR 1 uses the same controller pins as the radar converter of revision N (GPIO4 to GPIO7, I2S0).
  A K-LC2 daughterboard with a PCM1808 converter on RADAR 1 thus uses the present firmware pins
  without a change. Section 9 gives the conditions.
- Each port has its own MCLK. Reasons:
  - Each I2S controller of the ESP32-S3 has its own clock. The two ports can thus use different
    sample rates and different converters.
  - One controller pin drives one cable. The load of the cable is not doubled.
  - A fault on one cable (for example a short circuit of MCLK) does not stop the other port.
  - The ESP-IDF documentation gives this rule: if independent MCLK outputs are necessary, they must
    come from different I2S controllers. This design obeys the rule.
- The series resistors at the clock pins decrease the edge speed and the reflections on the
  cable. 47 ohm plus the output resistance of the pin is near the impedance of a ribbon cable
  conductor beside a ground conductor (approximately 100 ohm, not measured).
- The daughterboard must put a series resistor (22 to 100 ohm) at the output of its converter on
  DATA. R40 and R48 on the main board only protect the controller pin if the two sides drive the
  line at the same time.
- I2C is one bus for the two ports. Each device on the bus must have a different address.
  The pull-up resistors are on the main board. A daughterboard must not have pull-up resistors
  that are stronger than 10 k.
- If no daughterboard uses I2C, GPIO1 and GPIO2 are two spare pins on the two ports. They are ADC1
  channels 0 and 1 of the ESP32-S3. The 4.7 k pull-up resistors stay on these pins: do not install
  R61 and R62 if you use the pins as analog inputs.

### 5.2 Supplies of each port

Each port has its own resettable fuse (PTC) in each supply line. A short circuit on one port does not
remove the supply of the other port or of the main board.

| Supply | Source on the main board | Fuse, port 1 / port 2 | Fuse rating | Design current for each port | Total for the two ports |
| --- | --- | --- | --- | --- | --- |
| +15V_EXP | +15V rail after D1 (only with a USB-C PD charger that gives 15 V) | F2 / F5 | 0.2 A hold, 0.46 A trip, 24 V, 0.35 ohm | 150 mA maximum | 300 mA |
| +5V | 5V pin of the controller board (USB of the controller board) | F3 / F6 | 0.1 A hold, 0.3 A trip, 15 V, 1.0 ohm | 50 mA maximum | 100 mA |
| +3V3 | 3V3 pin of the controller board | F4 / F7 | 0.1 A hold, 0.3 A trip, 15 V, 1.0 ohm | 50 mA maximum | 100 mA |

- The fuse values come from the LCSC data of 17 December 2026 (BSMD1206-020-24V, C883117;
  SMD0805-010, C70054). The resistance is the value at 25 C. After a trip the resistance can be up
  to 2.7 ohm (0.2 A fuse) and 6 ohm (0.1 A fuse).
- Voltage drop (calculated): at 50 mA, a 0.1 A fuse drops 0.05 V (new) to 0.3 V (after a trip).
  Thus a daughterboard must not use +3V3 or +5V from the port as the supply of its analog
  circuits. Make the analog supply on the daughterboard from +15V_EXP with a linear regulator.
  Use +3V3 from the port for the digital interface of the converter (IOVDD).
- +15V_EXP is present only when a USB-C PD charger gives 15 V to the main board. +5V and +3V3 are
  present when the controller board has USB power.
- The fuse F1 at the USB-C input is 0.75 A hold in revision O (0.5 A in revision N). The bank charge
  current (up to 0.44 A for a short time, through R2 and R3) and the two ports (up to 0.3 A) can
  then flow at the same time.
- A daughterboard must have its own decoupling capacitors. The total capacitance on +15V_EXP for
  each port must be 100 uF or less, so that the PTC fuse does not trip at power-up.

## 6. Controller pins and boot safety

The new pins come from the outer pin row of the controller board (J3) and from the two pins of the
inner row that revision N did not use (GPIO3, GPIO46). Section 3.7 of
[the specifications](specifications.md) gives the full pin map. The data of the pins comes from the
ESP32-S3 datasheet, version 2.2 (tables 2-1, 2-2 and 3-1 to 3-5).

| Pin | Use | State at reset | Power-up glitch | Why it is safe |
| --- | --- | --- | --- | --- |
| GPIO47 | RADAR 2 MCLK (output) | Input | None listed | Not a strapping pin. 3.3 V on the WROOM-1 N16R8 (1.8 V only on modules with an R8V or R16V chip). Not used by the RGB LED on either board version (GPIO38 or GPIO48). |
| GPIO40 | RADAR 2 BCLK (output) | Input (MTDO) | None listed | JTAG uses the USB Serial/JTAG controller when the eFuses are not burnt (default). Thus MTDO is not driven. |
| GPIO39 | RADAR 2 WS (output) | Input with weak pull-up (MTCK) | None listed | A weak high level on WS has no effect on a converter before its clocks start. |
| GPIO21 | RADAR 2 DATA (input) | No function enabled | None listed | Input. The daughterboard drives it. Not a strapping pin. |
| GPIO1 | I2C SDA | Input | Low, 60 us | A low pulse on the two I2C lines can look like a start condition. The firmware must clear the bus (nine clock pulses and a stop condition) before it uses I2C. |
| GPIO2 | I2C SCL | Input | Low, 60 us | As for GPIO1. |

## 7. What a daughterboard must do

- Use a shrouded box header with the same key position, or a ribbon cable with keyed IDC sockets.
  Then the cable cannot be installed the wrong way round.
- Make its analog supply from +15V_EXP with a linear regulator. Use +3V3 only for the digital
  interface.
- Be an I2S or TDM slave: the controller supplies MCLK, BCLK and WS. (A converter that can be a
  master is possible, but then the firmware must use the I2S controller as a slave. The present
  firmware uses I2S0 as master.)
- Drive DATA through a series resistor, 22 to 100 ohm.
- Keep its total capacitance on +15V_EXP at 100 uF or less.
- Not put more than 150 mA on +15V_EXP, 50 mA on +5V and 50 mA on +3V3.
- Not pull SDA or SCL harder than 10 k. Each I2C device must have a different address.
- Not drive any port pin before its supplies are present. All controller pins of the ports go to
  ESP32-S3 inputs or outputs at 3.3 V. Do not connect a 5 V output to a port pin.

## 8. Options for the converters (owner question of 17 December 2026)

The owner asked if an external converter (ADC) on the main board is necessary for six channels.
The table compares three options. Prices are LCSC prices of 17 December 2026 for one part.

| Item | (a) Converters on the daughterboards (selected) | (b) One multi-channel converter on the main board | (c) Mix: stereo converter on the main board, 4-channel converter on the K-LC7 board |
| --- | --- | --- | --- |
| Parts | K-LC2 board: PCM1808 (2 channels). K-LC7 board: a 4-channel converter with TDM output | Main board: PCM1865 (4 channels) and PCM1808 (2 channels), or one 6 to 8 channel converter | Main board: PCM1808. K-LC7 board: 4-channel converter |
| Packages | PCM1808: TSSOP-14, 0.65 mm. PCM1865: TSSOP-30, 0.65 mm. ES7210: QFN-32 (leadless). | Same parts. An 8-channel part is CS5368 (LQFP-48, 0.5 mm): it does not obey the beginner rule. TLV320ADC5140/6140 (4 channels): WQFN only. | As (a) and (b) |
| Price | PCM1808 C55513: $0.64. PCM1865 C181312: $4.58 (530 in stock). | The same, plus approximately 20 support parts on the main board | As (a) |
| Noise and cable risk | Low. Only digital signals go through the cable. The analog signal stays short and far from the strobe. | High. Six analog signals of a few millivolts go through 150 mm of cable, near a 15 A switch. | Mixed: K-LC2 analog in the cable |
| Controller pins | 4 for each port, 2 for I2C | The same | The same |
| Present firmware | K-LC2 board with PCM1808 on RADAR 1: same pins and same I2S0 setup as revision N | PCM1808 on the main board on GPIO4 to GPIO7: same as revision N | As (b) for the K-LC2 |
| Main board | No converter: simpler and cheaper for a beginner | A converter in TSSOP-30, an optional section, a 5 V analog supply on the main board | One converter on the main board |

Reasons for option (a):

- The radar signals are small. A digital cable is not sensitive to the strobe current. An analog
  cable is.
- The main board stays simple. A beginner who does not use a radar does not buy converter parts.
- Option (a) keeps option (b) possible for a later revision: the ports carry the same clocks and
  the I2C bus that a converter on the main board would need. GPIO1 and GPIO2 (pins 13 and 14) are
  ADC-capable if a board needs an analog line without I2C.

### 8.1 What the K-LC7 board needs

- The ESP32-S3 has two I2S controllers. In standard (I2S) mode, each controller reads one data line
  with two channels. Thus two stereo converters on one port (two data lines) cannot be read. Four
  channels on one port need TDM mode on one data line.
- Source: ESP-IDF I2S documentation for the ESP32-S3 (read on 17 December 2026): standard mode has
  one data input for each channel; TDM mode supports up to 16 slots; the two controllers can operate
  at the same time with separate pins and clocks; "the output MCLK signal can only be attached to one
  channel ... if independent MCLK output is required for each channel, they must be allocated on
  different I2S controllers."
- **Open risk:** the ESP-IDF documentation of version 5.2 has this note: "only up to 4 slots are
  supported while the slot is set to 32 bit-width, and 8 slots for 16 bit-width". The note is in the
  PDM section and the version 6.0 page does not have it. The PCM186x datasheet gives a TDM frame of
  256 BCK cycles (for example 8 slots of 32 bits, with 4 used). Whether the ESP32-S3 reads this frame
  is not known. Test it before the K-LC7 board is designed.
- Converter class for the K-LC7 board: a 4-channel audio ADC with TDM output, slave mode, 3.3 V I/O,
  I2C control. Candidates:
  - TI PCM1865 (TSSOP-30, 0.65 mm pitch, LCSC C181312, $4.58): TDM with a 256-BCK frame, can make
    its own system clock from BCK with its PLL, I2C control. Obeys the beginner rule.
  - Everest ES7210 (QFN-32, leadless): Espressif uses it in TDM mode with the ESP32-S3 on its own
    development boards. It does not obey the beginner rule.
- If TDM on I2S1 does not operate, the alternative is two K-LC7 data lines on I2S0 and I2S1 in
  standard mode. Then the K-LC2 board cannot operate at the same time. This is a decision for the
  owner after the test.

## 9. What revision O means for the K-LC2 daughterboard (issue #314)

- Put the K-LC2 board on RADAR 1. Use the revision N circuit: K-LC2 module, MCP6022 amplifier,
  PCM1808 converter, and a 5 V linear regulator from +15V_EXP.
- The PCM1808 is an I2S slave. It gets MCLK, BCLK and WS from GPIO7, GPIO5 and GPIO6. Its data
  output goes to GPIO4. This is the revision N connection, thus the present firmware reads it.
- The firmware of revision N reads Q on the left channel and I on the right channel. Keep this
  sequence on the daughterboard.
- The PCM1808 has no I2C. The K-LC2 board does not use pins 13 and 14.
- Current from +15V_EXP: approximately 70 mA (calculated from the revision N radar section). This is
  less than the 150 mA limit.
- On RADAR 2, the K-LC2 board operates only with a firmware that starts I2S1 on GPIO47, GPIO40,
  GPIO39 and GPIO21. The present firmware does not do this.
