# Review report: analog-digital (signal chains and controller pins), rev M

Reviewer slice: microphone chain, radar chain, camera interface, bank voltage sense, sync output, ESP32-S3 pin behaviour.
Source of truth used: `context/netlist_by_net.txt`, `context/components.txt`, the `.kicad_pcb` file (positions and tracks measured with `pcbnew`), and datasheets opened during the review (URLs in section 6). Positions are in mm from the top left corner of the board, front view.
Scripts and their output are in this folder: `scripts/calc.py` (all arithmetic, output in `calc-output.txt`), `scripts/pos.py`, `scripts/pads.py`, `scripts/xtalk.py`, `scripts/pair.py`.

## 1. Short answer to the lead's two worries

1. **No controller pin can fire the flash, raise ARM or trigger a camera at power-up or reset.** Espressif's datasheet (Table 2-2) lists only a 60 us *low-level* glitch on GPIO8 (flash), GPIO9 (ARM), GPIO11 and GPIO17 (camera triggers). The only pin the board uses that has a *high-level* glitch is GPIO18, and that is an input net (microphone trigger). In reset the used pins are high impedance with no internal pull-up (Table 2-1); R31 and R32 hold FLASH_CMD and ARM low. None of the used pins is a strapping, flash/PSRAM, USB, JTAG, UART0 or LED pin.
2. **The radar amplifier neither saturates on, nor filters out, the club and ball signal.** It is AC-coupled three times (16 Hz, 16 Hz, 2.7 Hz), so the +/-200 mV IF offset is never amplified; the pass band is 16 Hz to 15.9 kHz against Doppler of at most 9.4 kHz (club, 130 mph, fully radial) and 12.9 kHz (ball, 180 mph, fully radial). Estimated signal at the converter is 2 to 60 mV peak against a 1.5 V peak full scale. What the geometry does do is covered in finding 5: looking across the swing the radar never sees the full Doppler shift, and sees zero at the ball.

No BLOCKER and no MAJOR finding in this slice. Two MINOR findings, the rest are notes for firmware and first-board checks.

## 2. Findings, ranked

### F1. The board's +5V rail depends on the controller board's 5V pin being an output; on common two-socket clones it is not until a solder pad is bridged
- **Severity:** MINOR (fixable on the controller board, no new board). Listed first because it can be settled today with a meter.
- **Confidence:** SUSPECTED for the owner's board; the behaviour itself is reported for this family of clones. Confirm: plug only the controller board into USB (each socket in turn) and measure pin "5V" (row with 3V3, pin 21) to G. Expect 4.5 to 5.0 V.
- **Evidence:** Net `+5V` has one source: J2.21. It supplies U9 (LM393, pin 8) and U15 (74AHCT1G125, pin 5) and nothing else. Users of ESP32-S3 N16R8 DevKitC-1 clones report 0.65 V, 1.8 V or 2.8 V on the 5V pin under USB power until the pad marked "IN-OUT" is bridged (https://forum.arduino.cc/t/chinese-esp32-s3-5v-pin-warning/1192758); the YD-ESP32-S3 schematic shows a 0603 position named IN-OUT beside a USB socket (https://mischianti.org/wp-content/uploads/2023/08/YD-ESP32-S3-SCH-V1.4.pdf). The owner's board is a clone with two USB-C sockets and a CH343P or CP2102 bridge (`hardware-interface.md` section 7), the same description as the boards in those reports; whether it is the same design is not known. README open item 16 says the 5V pin "was not looked up for this clone".
- **Effect if the pin is not an output:** U9 has no supply, MIC_TRIG_N stays high, the microphone trigger never fires and nothing reports an error. J13 sync stays low. Nothing is damaged (LM393 inputs and AHCT inputs tolerate voltage with no supply).
- **Fix:** bridge the IN-OUT pad on the controller board (a solder blob with an iron), then re-measure. An Espressif-style board feeds the pin through a diode, about 4.6 V: enough for both parts (74AHCT1G125 needs 4.5 V; LM393 common-mode limit V+ - 2 V = 2.6 V is above the highest threshold, 2.50 V).

### F2. ARM reaches only 2.3 to 2.6 V when the controller drives it high
- **Severity:** MINOR. Works as built; worth a value change while the files are open.
- **Confidence:** VERIFIED by calculation from the netlist; the LED forward voltage (1.7 to 2.1 V at about 0.5 mA) is assumed, not read from the KT-0603R datasheet.
- **Evidence:** Net `/ARM`: R102 1 k from GPIO9, R32 10 k to ground, R36 1 k + D5 (red) to ground, inputs U2.3 (CLR) and U3.3. Node voltage = (3.3 + Vf)/2.1: 2.38 V at Vf 1.7, 2.48 V at 1.9, 2.57 V at 2.1; 2.33 V if the 3.3 V rail is 3.2 V. SN74LVC1G123 and SN74LVC1G10 need VIH >= 2.0 V at 3.0 to 3.6 V supply (TI datasheets). Margin is 0.3 to 0.6 V instead of about 1.2 V. The error direction is safe (a missed high means no flash), but a marginal CLR level on U2 is not wanted, and U3 draws extra supply current (up to 0.5 mA, delta-ICC) with an input at VCC - 0.8 V. D5 runs at about 0.5 mA, so it is dim.
- **Fix:** on the first board measure TP11 with GPIO9 high and the shunt parked: accept 2.3 V or more. While the files are open: R102 470 ohm (gives 2.76 V; the SAFE shunt then sinks 7 mA from the pin, which is fine) or R36 4.7 k (gives 2.81 V, LED dimmer). No rework needed on a built board.

### F3. In the planned shot sequence the flashes run while the microphone is still waiting for the impact sound; nothing shows the flash does not trip the microphone chain
- **Severity:** NOTE (bench check and firmware). **Confidence:** SUSPECTED; confirm on the first board as below.
- **Evidence:** `docs/system-overview.md` section 5: radar finds the club, cameras and flashes start, then "the microphone gives the time of the impact". Sound takes 1.46 ms to cover 0.5 m, so flashes at up to one every 0.35 ms come before the acoustic edge. The comparator has no hysteresis and no latch (U9: pins 2/3 and 5/6 straight to MIC_IN, MIC_VH, MIC_VL; no feedback part). At J9 2-3 (gain 105) with RV1 at minimum the trip level is 0.90 mV at the microphone pin. Paths that could reach that: ground shift between MK1 (5.8, 58.9), the gain-leg ground at J9 pin 2 (15.6, 53.0) and C79 (15.2, 61.3) while 15 A enters the plane at R23 (41.0, 58.0), about 25 to 35 mm away; structure-borne "tick" from the bank MLCCs and the board; infrared reaching the microphone port (MEMS microphones respond to light). At J9 open (gain 5) the trip level is 18 mV at the microphone and the risk is small. The comparator stage itself is robust: its window is +/-79 mV or more.
- **What is sound here:** no digital track runs beside the microphone nets closely enough to matter (measured: MIC_IN and MIC_TRIG_N are closer than 1.0 mm for about 2 mm only; threshold nodes carry 100 nF).
- **Fix (no board change):** first-board test: emitters covered, quiet room, flash train running, scope on TP16 and TP15 at each J9 position. If TP16 moves with the flash: lower the gain step and raise RV1; blank GPIO18 in firmware from each flash start for a measured time; or use an external microphone at the tee on J6 (already the owner's fallback). Firmware must timestamp the first falling edge only and then lock out for the shot (already in `hardware-interface.md` 5.1), and must ignore GPIO18 for about 0.5 s after power-up (the amplifier output sits at the rail for about 60 to 70 ms while C77 charges).

### F4. The strobe line's rising edge (shutter closed) is late by the optocoupler's turn-off time, so the planned "all flashes were inside the strobe window" check passes flashes that were not
- **Severity:** NOTE. **Confidence:** VERIFIED from datasheets for the mechanism; the size on this camera is unmeasured.
- **Evidence:** camera datasheet section 2.4: strobe output is a TLP281 transistor. TLP281 (Toshiba, https://www.farnell.com/datasheets/24736.pdf): tON 2 us, storage time 25 us, tOFF 40 us typical with a 1.9 k load at IF 16 mA. The board's load is R111/R112 4.7 k, which lengthens turn-off further. Cable capacitance is not the limit (200 pF x 4.7 k = 0.9 us). `hardware-interface.md` 5.2 already says the edge is "some tens of microseconds" late, but its last rule uses that edge as the end of the valid window.
- **Fix:** firmware: take shutter-close as shutter-open (falling edge) plus the exposure time set over USB, not the rising edge; or measure the turn-off delay once and subtract it. Levels are fine: low is 0.1 to 0.4 V at 0.7 mA against VIL 0.825 V; high is 3.3 V; no camera reads high.

### F5. Across the swing the radar sees a chirp that passes through zero at the ball, never a steady tone
- **Severity:** NOTE (firmware and expectations; the hardware passes these frequencies). **Confidence:** VERIFIED by calculation.
- **Evidence:** 24.125 GHz gives 160.9 Hz per m/s = 71.9 Hz per mph. Fully radial: 60 mph 4.32 kHz, 130 mph 9.35 kHz, 180 mph 12.95 kHz. With the radar 0.5 m from the target line the radial factor is sin(angle off boresight) = x / sqrt(x^2 + d^2):

| Angle off boresight | Distance from ball | Factor | 60 mph club | 130 mph club | 180 mph ball |
|---|---|---|---|---|---|
| 10 deg | 88 mm | 0.17 | 0.75 kHz | 1.62 kHz | 2.25 kHz |
| 20 deg | 182 mm | 0.34 | 1.48 kHz | 3.20 kHz | 4.43 kHz |
| 40 deg (edge of the 80 deg beam) | 420 mm | 0.64 | 2.78 kHz | 6.01 kHz | 8.33 kHz |
| 60 deg | 866 mm | 0.87 | 3.74 kHz | 8.10 kHz | 11.2 kHz |

  The 80 degree plane is along the pin row (K-LC2 datasheet page 3); A1's pin row is horizontal on the board (pads at y = 25.63, x = 8.67 to 18.83), so the wide plane lies along the swing if the board stands with its top edge up. The club is inside the 80 degree beam for the last 7 ms (130 mph) to 16 ms (60 mph) before impact; the tone falls at 1.1 kHz per ms (130 mph) near the ball. The 16 Hz corner removes only the last 1 to 2 mm.
- **Consequence:** club speed has to come from fitting f(t) = (2v/lambda) * v(t - t0) / sqrt(v^2 (t - t0)^2 + d^2), with d known or fitted; a plain FFT peak reads low by 36 % or more. Detection has to be made in a few ms: converter group delay is 0.36 ms (17.4/fs), so keep I2S buffers to about 1 ms. 48 kHz sampling is enough.

### F6. After the 15 V supply appears the radar outputs sit at the rail for about 0.7 s, and the module itself needs 1 s (typical) to 6 s (maximum)
- **Severity:** NOTE (firmware). **Confidence:** VERIFIED by calculation and K-LC2 datasheet ("Turn-on time 1 s typ, 6 s max").
- **Evidence:** C83/C87 (10 uF) charge to 2.5 V only through R89/R93 (100 k): tau 1.0 s; the output stays at +5 V until the capacitor reaches 2.475 V, 0.69 s. The radar supply is on the PD input, the controller on its own USB, so either can come up first.
- **Fix:** firmware: detect the 15 V rail with GPIO10, then wait several seconds (and restart the I2S clocks, as the interface document says) before trusting club detection.

### F7. Class 2 capacitors with 2.5 V across them sit in the radar's gain-of-101 path
- **Severity:** NOTE. **Confidence:** SUSPECTED; confirm by tapping the board while watching TP19 and TP20.
- **Evidence:** C81/C85 (1 uF X5R, module side near 0 V, amplifier side 2.5 V) and C83/C87 (10 uF X5R, 2.5 V to ground) are in series with the input and the gain leg. A biased class 2 ceramic turns board vibration into voltage at exactly the point that is amplified 101 times. README item 6 raises this for C77 in the microphone amplifier; the radar has four such parts and the impact shock and flashes arrive when its data matters. (C84/C88 have no DC across them.)
- **Fix (no board change):** mount the board on soft supports; high-pass the radar data in firmware at a few hundred Hz (the useful club signal is above 0.7 kHz until the last 90 mm).

### F8. Smaller points for the firmware document and the next file edit
- **GPIO17 and GPIO18 default to 10 mA drive, other pins to 20 mA** (ESP32-S3 datasheet Table 2-1 note). Left at default, camera A gets less trigger current and a slower edge than camera B. The interface document already says "set the drive strength to the maximum"; this is the reason it is mandatory. NOTE, VERIFIED.
- **Bank reading needs the 12 dB attenuation setting**: 1.96 V at 15 V and 2.61 V at 20 V are outside the 0 to 1.6 V range of the next step down; the 0 to 2.9 V range is specified to +/-50 mV, which is +/-0.4 V of bank voltage. Good enough to tell 15 V from 20 V and charged from empty. NOTE, VERIFIED.
- **Controller unpowered, bank charged:** R103 pushes about 0.1 mA into GPIO10's protection diode. Harmless, but it is there. NOTE, VERIFIED by calculation.
- **GPIO4 has no series resistor to U13 DOUT**, and GPIO17/GPIO11 go straight to the cable. Firmware must never make GPIO4 an output; plug camera cables with the power off. While the files are open, 100 to 330 ohm in I2S_DIN costs nothing. NOTE.
- **U13 SCKI floats while GPIO7 is in reset** (PCM1808 has pull-downs on BCK, LRCK, MD0, MD1, FMT, none listed on SCKI). It is a Schmitt input, so this is cosmetic. NOTE.
- **A clean master clock is available by asking for 48 077 Hz**: 160 MHz / 13 exactly = 12.3077 MHz. At 48 000 Hz the divider is 13 + 1/48 and one clock period in 48 is 6.25 ns longer. Either meets the PCM1808's 40 to 60 % duty requirement. NOTE.
- **J13 is a 5 V output through 470 ohm.** A 3.3 V receiver that is not 5 V tolerant gets about 2 mA into its clamp. NOTE.
- **Keep the controller's radio off** (antenna about 10 mm from A1; the amplifier inputs have no RF filtering). Already an open item.

## 3. Pin-by-pin table (ESP32-S3-WROOM-1 N16R8 on a DevKitC-1 pinout)

Sources: ESP32-S3 datasheet Table 2-1 (pin settings, drive strength note), Table 2-2 (power-up glitches), Tables 2-8/2-9 (ADC), section 2.3.4/Table 3-1 (strapping), Table 2-14 (flash/PSRAM pins); DevKitC-1 user guide (header order, LED pin, GPIO35 to 37 note).

| J2 pin | GPIO | Net | In reset | Power-up glitch (60 us) | Special function | Result on this board |
|---|---|---|---|---|---|---|
| 4 | 4 | I2S_DIN, from U13.9 | high-Z | low | ADC1_CH3 | none |
| 5 | 5 | I2S_BCLK to U13.8 | high-Z (50 k pull-down in U13) | low | ADC1_CH4 | none |
| 6 | 6 | I2S_WS to U13.7 | high-Z (50 k pull-down in U13) | low | ADC1_CH5 | none |
| 7 | 7 | MCLK via R100 to U13.6 | high-Z, SCKI floats | low | ADC1_CH6 | none |
| 8 | 15 | STB_A via R54 1 k | high-Z, R111 holds high | low | XTAL_32K_P (not fitted, not enabled) | sinks 0.6 mA through 1 k; none |
| 9 | 16 | STB_B via R56 1 k | high-Z, R112 holds high | low | XTAL_32K_N | same |
| 10 | 17 | FSIN_A_CMD, direct | high-Z, input enabled | low only | U1TXD option, default drive 10 mA | cannot trigger camera A |
| 11 | 18 | MIC_TRIG_N | high-Z, R76 holds high | low and high | U1RXD option, default drive 10 mA | input net; a high glitch against an active LM393 output is about 10 to 16 mA for 60 us: harmless |
| 12 | 8 | FLASH via R30 | high-Z, R31 holds low | low only | SUBSPICS1 option | cannot fire |
| 13 | 3 | not connected | | | strapping (JTAG source) | left floating, as Espressif allows |
| 14 | 46 | not connected | | | strapping | untouched |
| 15 | 9 | ARM via R102 | high-Z, R32 holds low | low only | FSPIHD option | cannot arm |
| 16 | 10 | VBANK_SNS | high-Z | low: discharges C104 once, about 0.2 uJ | ADC1_CH9: yes, ADC1 | none |
| 17 | 11 | FSIN_B_CMD, direct | high-Z | low only | ADC2_CH0 | cannot trigger camera B |
| 18-20 | 12, 13, 14 | J12 | high-Z | low | FSPI options | none |

Not used anywhere on the board, checked in the netlist: GPIO0, 3, 45, 46 (strapping); GPIO19, 20 (USB); GPIO26 to 32 (module flash/PSRAM, not on the headers); GPIO33 to 37 (octal PSRAM of the R8 module; 35 to 37 are on J3 pins 11 to 13, unconnected); GPIO39 to 42 (JTAG); GPIO43, 44 (UART0); GPIO38 and 48 (RGB LED, J3 pins 10 and 16, unconnected). J3 connects only pins 1, 21, 22 to ground, which are G pins on the DevKitC-1 header.

FLASH (GPIO8), ARM (GPIO9) and both camera triggers (GPIO11, GPIO17) are all in GPIO 0 to 31, so one register write can set them together.

## 4. Chain by chain: what was checked and the numbers

### 4.1 Camera interface
- Trigger: camera datasheet section 2.3 shows an optocoupler LED with R4 = 200 ohm, "3.3v-5v", and section 3.2 drives it from a Raspberry Pi 3.3 V pin directly. Board: GPIO to R51/R52 (0 ohm) to J4/J5 pin 1, return pin 2 to ground. Current (3.3 - Vf)/(200 + Rpin): 9.2 to 10.6 mA at maximum drive (Rpin about 17 ohm), 7.5 to 8.6 mA at the 10 mA default of GPIO17. ESP32-S3 Table 5-4: IOH 40 mA typical at VOH >= 2.64 V, maximum drive. Two pins at 10 mA are inside the ratings. The optocoupler type on the camera's trigger input is not legible in the datasheet, so its minimum current is not known: stays an open item (README item 2).
- Strobe: see F4. With no camera, or the camera unpowered, the line reads high = "shutter closed". J4/J5 put a ground between trigger and strobe (pins 1 FSIN, 2 GND, 3 STROBE, 4 GND): keep that order, or twist each signal with its ground, in the home-made cable.

### 4.2 Radar chain
- Module: pins as datasheet page 4 (1 IF Q, 2 VCC, 3 IF I, 4 GND, 5 VCO open). Supply 4.75 to 5.25 V from U14. IF output 50 ohm, offset +/-200 mV, rated into 1 k; the board loads it with 10 k through 1 uF.
- Amplifier (each half of U12): non-inverting, gain 1 + 100k/1k = 101; DC gain 1. Corners: C81 x R88 15.9 Hz; C83 x R90 15.9 Hz; R89 // C82 15.9 kHz; C84 into the converter's 60 k, 2.65 Hz. Gain at 4.3 kHz 97.5, at 9.35 kHz 87 (-1.3 dB), at 12.95 kHz 78 (-2.2 dB). MCP6022 (DS21685B): 2.5 to 5.5 V supply (7.0 V absolute), rail-to-rail input (VSS - 0.3 to VDD + 0.3) and output (within 20 mV at 10 k), 10 MHz, 8.7 nV/rtHz, 1 pA bias, +/-0.5 mV offset. Bias 2.5 V from R96/R97 with C89; headroom +/-2.4 V.
- Converter: pins match TI's table (1 VREF, 2 AGND, 3 VCC, 4 VDD, 5 DGND, 6 SCKI, 7 LRCK, 8 BCK, 9 DOUT, 10 MD0, 11 MD1, 12 FMT, 13 VINL, 14 VINR). MD0 = MD1 = low: slave, 256/384/512 fs detected. FMT low: I2S, 24 bit. VCC 5 V (RAD_5V), VDD 3.3 V. Full scale 0.6 x VCC = 3 V p-p, so the converter clips at +/-14.9 mV at the module pin, before the amplifier does (+/-23.8 mV). Slave mode needs 64 bit clocks per frame (32 is refused): the interface document's "32-bit slots" is right. Reset is taken from VDD only; no VCC/VDD sequence is required. VREF has 100 nF + 10 uF as TI asks.
- Levels (estimate, radar equation with the datasheet's -94 dBm = 1.96 uV rms; radar cross-sections are guesses, good to perhaps 10 dB): club head 0.01 m^2 at 0.5 m, 24 mV peak at the converter (-36 dBFS); ball at 0.5 m, 9 mV; ball at 1 m, 2.2 mV; a person at 1 m, 59 mV; a person at 0.5 m, 237 mV. Noise about 0.5 mV rms over the full band. Saturation needs a large reflector within a few centimetres.
- Clock: the ESP-IDF I2S driver limits the master clock pin to GPIO0/1/3 only on the original ESP32; the ESP32-S3 page has no such limit and the clock source is the 160 MHz PLL. GPIO7 is an ordinary pin. LIKELY sound; not run.

### 4.3 Microphone chain
- MK1: VDD through R77 1 k with 1.1 uF: 3.1 to 3.2 V (limit 3.6 V). -42 dBV/Pa, output impedance 400 ohm maximum, overload 130 dB SPL. C76 is C0G as the maker asks.
- U11 (LMV321 on 3.3 V, pinout as TI: 1 IN+, 2 GND, 3 IN-, 4 OUT, 5 V+): bias 1.65 V; input corner 339 Hz; feedback corner 15.9 kHz; gains 5.17 / 23.0 / 105.2 with gain-leg corners 7 / 35 / 166 Hz. The part's 1 MHz bandwidth limits the 105 step to about 9.5 kHz (the documents say 16 kHz for all steps).
- To the comparator: R70 10 k into R71 // R72 (50 k to mid-rail): x 0.833, C70 gives 191 kHz.
- Thresholds: ladder R73 10 k, R75 1 k, RV1 0 to 20 k (wiper tied to one end, so an open wiper gives the least sensitive setting), R74 10 k. Window +/-79 mV to +/-845 mV about 1.65 V at MIC_IN, symmetrical. As sound level (peak): 101 to 122 dB at gain 5, 88 to 109 dB at gain 23, 75 to 96 dB at gain 105. The specification's figures (98 to 119, 85 to 106, 72 to 93 dB SPL for a tone) agree.
- U9 (LM393, onsemi): window comparator, outputs wired together, R76 4.7 k to 3.3 V; MIC_TRIG_N low when the signal leaves the window. Low level 0.15 V typical (0.4 V maximum at 4 mA). Response about 0.3 to 1.3 us. No hysteresis: the pin will show a burst of pulses for one impact. Noise at gain 105 is about 1 mV rms at the amplifier output against a 94 mV minimum threshold.
- Worst-case static offset between signal and window centre is about 40 mV (LMV321 bias current in 100 k and 47 k, 1 % dividers, LM393 offset): half of the smallest window. Do not expect the lowest RV1 settings to be symmetrical.

### 4.4 Bank voltage sense
R103 100 k / R104 15 k: ratio 0.1304, source resistance 13 k, C104 100 nF (as Espressif's ADC test condition), time constant 1.3 ms. 14.5 V 1.89 V; 15 V 1.96 V; 20 V 2.61 V; 26 V (TVS clamp) 3.39 V, still below VDD + 0.3 V. Pin leakage 50 nA gives 0.65 mV error. GPIO10 is ADC1_CH9.

### 4.5 Sync output
U15 pins as TI (1 OE, 2 A, 3 GND, 4 Y, 5 VCC). OE tied low: always enabled. Input is GATE_LOGIC (3.3 V logic from U4), not a controller pin; AHCT VIH is 2.0 V. Output 5 V through R107 470 ohm (10 mA into a short). While the controller is in reset GATE_LOGIC is low, so J13 is low. With the controller unpowered U15 has no supply.

### 4.6 Layout checks in this slice (measured from the board file)
- Analog tracks are all on the front; the only inner copper is ground. No digital net lies within 0.6 mm (centre to centre) of any radar or microphone signal net for more than 2 mm. The longest neighbours are other analog nets and supply rails.
- VBANK_SNS runs 11 mm beside GATE_LOGIC at 0.7 mm; with 100 nF on the node this is harmless.
- Radar section (A1, U12 at 27.6, 37.7) is 40 mm or more from the strobe loop (Q1 at 49.5, 61.4; emitters y 79 to 87). Estimated effect of a flash on the radar through the supply is about 1 mV at the converter; check TP19/TP20 with the flash train running.

## 5. Could not check
- The owner's actual controller board (5V pin behaviour, which regulator, LED pin).
- The camera's trigger optocoupler type, its minimum current and its delay; the strobe turn-off delay at 4.7 k.
- MCP6022 pin numbers from the datasheet text (the copy that opened had an unreadable pin table); the netlist uses the standard dual op-amp order, which is what KiCad's library symbol gives.
- KT-0603R (D5) forward voltage: assumed.
- Whether the flash disturbs the microphone or radar chains, and how light-sensitive this microphone is: bench only.
- Radar signal levels are estimates.
- The I2S clock on GPIO7 was confirmed from documents, not run.

## 6. Sources
- ESP32-S3 datasheet: https://documentation.espressif.com/esp32-s3_datasheet_en.pdf
- ESP32-S3-DevKitC-1 user guide: https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32s3/esp32-s3-devkitc-1/user_guide.html
- ESP-IDF I2S (ESP32-S3): https://docs.espressif.com/projects/esp-idf/en/v5.4/esp32s3/api-reference/peripherals/i2s.html ; (ESP32, for the MCLK pin limit that applies only there): https://docs.espressif.com/projects/esp-idf/en/release-v6.0/esp32/api-reference/peripherals/i2s.html
- PCM1808: https://www.ti.com/lit/ds/symlink/pcm1808.pdf
- LMV321: https://www.ti.com/lit/ds/symlink/lmv321.pdf
- LM393: https://www.onsemi.com/pdf/datasheet/lm393-d.pdf
- MCP6021/2/3/4 (DS21685B copy): https://www.farnell.com/datasheets/32347.pdf (Microchip's own site refused the fetch)
- SN74AHCT1G125: https://www.ti.com/lit/ds/symlink/sn74ahct1g125.pdf
- SN74LVC1G123: https://www.ti.com/lit/ds/symlink/sn74lvc1g123.pdf ; SN74LVC1G10: https://www.ti.com/lit/ds/symlink/sn74lvc1g10.pdf
- TLP281: https://www.farnell.com/datasheets/24736.pdf
- Clone 5V pin reports: https://forum.arduino.cc/t/chinese-esp32-s3-5v-pin-warning/1192758 ; YD-ESP32-S3: https://github.com/vcc-gnd/YD-ESP32-S3 and https://mischianti.org/wp-content/uploads/2023/08/YD-ESP32-S3-SCH-V1.4.pdf
- K-LC2, U20CAM-9281M and ZTS6117 datasheets: the supplied PDFs.
