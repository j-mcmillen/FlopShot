# Reviewer `power`: power path and switched high-current circuit, rev M

Scope: J1, U10, F1, D1, D2, +15V, R2/R3, bank, six strings, Q1, U1, D7/R101, snubber, D4, flash limiter (U2 to U5, C103, R34), U14/R98, logic rails from the controller pins.
All positions are mm from the board's top left corner, front view. Scripts and raw output: `calc.py`, `calc_out.txt`, `pos.py`, `geom.py`, `trk.py`, `vias.py`, `vias2.py` in this folder.

Bottom line: I found no single fault and no power-up order that leaves the emitters at flash current. The worst single fault (Q1 shorted, U1 output stuck high) gives 0.27 to 0.30 A total, continuously, with no fuse action and no indication. The project's own numbers for this are right. No BLOCKER and no MAJOR in this slice. Five MINOR items and several notes.

## Sources opened

- JNJ emitter datasheet (uploaded PDF, rev A4, 2025/06/05), page 4 table and page 5 Fig. 1, 2, 6.
- RFbeam K-LC2 datasheet (uploaded), supply table.
- WCH CH224 manual V2.1 (covers CH224A): https://atta.szlcsc.com/upload/public/pdf/source/20250227/6D68A1393FFD6E9F0B2393231A5DDBA5.pdf
- TI UCC27511A: https://www.ti.com/lit/ds/symlink/ucc27511a.pdf
- TI SN74LVC1G123: https://www.ti.com/lit/ds/symlink/sn74lvc1g123.pdf
- TI SN74LVC1G10: https://www.ti.com/lit/ds/symlink/sn74lvc1g10.pdf ; SN74LVC1G02: https://www.ti.com/lit/ds/symlink/sn74lvc1g02.pdf
- AOS AOD4184A: https://www.aosmd.com/pdfs/datasheet/AOD4184A.pdf
- ST L78M: https://www.st.com/resource/en/datasheet/l78m.pdf
- TI PCM1808: https://www.ti.com/lit/ds/symlink/pcm1808.pdf
- F1 BSMD1812-050-30V, JLCPCB part page (summary values only): https://jlcpcb.com/partdetail/BSMD1812-050-30V/C883141
- SMAJ16A, LCSC page for the Littelfuse part (the board's part is another maker's, C41376405): https://www.lcsc.com/product-detail/C74561.html
- EEE-FT1E102UP: Digi-Key listing title, "60 mOhm @ 100 kHz": https://www.digikey.ca/en/products/detail/panasonic-industry/EEE-FT1E102UP/7560207
- Espressif ESP32-S3 schematic checklist (power-up glitches): https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32s3/schematic-checklist.html

## Q1. Flash current

Emitter forward voltage, datasheet: table 2.8 V typ / 3.4 V max at 350 mA, 3.0 V typ / 3.6 V max at 1 A. Fig. 2 reads higher than the table: about 2.44 V at 1 mA, 2.55 V at 10 mA, 2.72 V at 100 mA, 2.92 V at 350 mA, 3.22 V at 1 A. The data stop at 1 A, so 2.4 A is 2.4 times beyond the last point. No minimum Vf is given.

Model: Vf(I) = V(1 A) + 0.06 ln(I) + Rs (I - 1), Rs fitted between the 350 mA and 1 A points (0.21 ohm from the table, 0.36 ohm from Fig. 2).

Bank voltage: 15.0 V source, D1 about 0.25 V, 3 mA of R4 bleeder through 34 ohm 0.1 V: VBANK 14.65 V (13.9 to 15.4 V for a source at +/-5 %, the USB PD tolerance as I remember it; not re-read).

Common path: two 60 milliohm cans in parallel 30, Q1 7, R23 10, copper about 5: 52 milliohm, which acts as 0.31 ohm more per string.

| Case | Per string | Total | TP4 |
|---|---|---|---|
| 15.0 V, table typical | 2.40 A | 14.4 A | 144 mV |
| 15.0 V, Fig. 2 curve | 2.19 A | 13.1 A | 131 mV |
| 15.0 V, table maximum Vf | 2.09 A | 12.5 A | 125 mV |
| 15.75 V, Vf 0.3 V below typical (assumed) | 2.84 A | 17.0 A | 170 mV |
| 12 V source, typical | 1.6 A | 9.7 A | |
| 9 V source, typical | 0.8 A | 5.0 A | |
| 20 V source (R7 open), typical / low | 3.7 A / 4.0 A | 22 to 24 A | |

Droop inside one 55 us flash: 0.4 to 0.6 V (bank at -20 %), so the current falls about 5 % during a flash.

Against the pulse rating (3 A, tp 100 us, duty 10 %): current inside at 15 V (95 % at the assumed low-Vf corner); width inside (55 us worst); duty outside (13.5 % nominal, 16.3 % worst) but only while the bank lasts, about 20 flashes or 7 ms; after that the average per string cannot exceed 50 mA (R2, R3). Not a concern.

Pulse energy: each 3.0 ohm resistor 17 W peak, 0.8 to 1.3 mJ per flash (2.6 mJ at 20 V); backstop pulse (0.29 ms at 2.84 A) 7 mJ. R23: 2.3 to 2.9 W peak against 3 W continuous, 0.1 mJ. All far below what a 2 W 2512 takes; the RESI pulse curve itself could not be opened.

## Q2. Flash limiter

Logic from the netlist: GATE_LOGIC = OS1_Q and ARM and FLASH_CMD and not HOLD.
U2: A grounded, B = FLASH_CMD, CLR = ARM. U5: A = GATE_LOGIC (falling edge), B and CLR at 3V3. U3 is a 3-input NAND (pin 1, 3, 6 inputs, pin 4 output: checked with TI), U4 a NOR (pins 1, 2 inputs, 4 output: checked).

Timing: TI gives 100 to 110 us for 10 k and 10 nF at 3.3 V, so K = 1.00 to 1.10. R 1 %, C0G 5 %.

| | Minimum | Nominal | Maximum |
|---|---|---|---|
| On-time, U2 (4.7 k, 10 nF) | 44 us | 49 us | 55 us |
| Hold-off, U5 (30 k, 10 nF) | 282 us | 315 us | 350 us |
| Backstop pulse, C103/R34 (stuck-high input) | 0.12 ms | 0.21 ms | 0.29 ms |

The eye safety script uses 52 us; the worst case is 55 us (6 % more).

Retriggering cannot stretch a flash: a new rising edge needs FLASH_CMD (or ARM) to go low first, which drops GATE_LOGIC and starts the hold-off. The only gap is a low pulse under about 3 ns (the minimum input pulse of the '123), which the controller cannot make through R30.

The AC coupling passes normal flashes with margin even in the fastest burst (IN+ starts at 3.1 V, ends the pulse at 2.2 V, against thresholds 2.4 V max rising and about 1.2 V falling). IN+ swings to -1.1 V after a flash and -3.3 V after a stuck-high event; the UCC27511A is rated to -6 V on its inputs.

The AC coupling limits the length of one pulse. It does not limit duty: a toggling input passes up to about 30 % duty. The final limit in every fault is R2 and R3.

### Single faults

| Fault | Result | Emitters stay on? |
|---|---|---|
| FLASH pin stuck high | No edge, no flash. One 49 us flash each time ARM rises. | No |
| ARM pin stuck high | Limiter still limits width and rate. SAFE shunt still wins (3.3 mA through R102). | No |
| FLASH and ARM both stuck high | At most one flash. | No |
| ARM floating (controller absent, pin in reset) | R32 holds it low. U2 cleared, U3 blocked. | No |
| U4 output (GATE_LOGIC) stuck high, or TP10 touched to 3.3 V | One pulse of 0.12 to 0.29 ms, then dark. | No |
| C103 short | Works as before, backstop lost. Needs a second fault to matter. | No |
| C103 open | No flash. | No |
| R34 open | Still works; backstop becomes about 5 ms (assumes the driver's internal pull-down). | No |
| R33 open, C30 short, or R33 short (OS1_Q may stay high) | Flash length follows the firmware, cut at 0.12 to 0.29 ms by C103; hold-off still applies. | No |
| C30 open | Flash far shorter than 1 us or none. | No |
| R35 open or C34 short (HOLD stays high) | No further flashes. | No |
| R35 short or C34 open (no hold-off) | Rate follows the firmware; width still 49 us; average limited by R2, R3. | No (pulsed, up to 0.3 A average) |
| 3.3 V lost with 15 V present | LVC parts go high impedance (Ioff), R34 holds IN+ low, DC blocked by C103. | No |
| 15 V present before the controller is powered | Same. While 3.3 V rises, GATE_LOGIC cannot exceed the rail, and ARM low forces it low once the logic works. The '123 has a glitch-free power-up reset. | No |
| Controller reset or power-up | GPIO8 and GPIO9 show only low-level glitches (Espressif table). | No |
| R21 open (bad joint) | Gate discharges through R22: flash about 40 us longer. | No |
| U1 pin 1 to pin 2 solder bridge | Driver pulls its own 1 k supply down through R20/R21 and goes into lock-out: gate low. | No |
| Q1 drain-source short, or U1 output stuck high | Bank dumps (0.22 J, about 1.3 ms), then 0.27 to 0.30 A continuous. | YES, at 45 to 50 mA per string |
| R7 open | Source may give 20 V: see finding 2. | No |

## Q3. Switch stuck on

Solved with D1 0.35 V, F1 0.5 ohm, emitter Vf from Fig. 2 at low current.

| Source | Total | Per string | VBANK | R2, R3 each | Each 3.0 ohm | Each emitter |
|---|---|---|---|---|---|---|
| 15.0 V | 0.27 A | 44 to 46 mA | 5.2 to 5.5 V | 1.2 to 1.3 W (2 W part) | 6 mW | 0.12 W |
| 15.75 V | 0.29 to 0.30 A | 48 to 49 mA | 5.2 to 5.5 V | 1.4 to 1.5 W | 7 mW | 0.13 W |
| 20 V (second fault) | 0.41 A | 68 mA | 5.3 to 5.6 V | 2.8 to 2.9 W, over rating | 14 mW | 0.18 W |

F1 holds 0.5 A, so it never acts (total with the radar about 0.33 A). D3 stays lit. D5 says nothing. Radiant intensity at 46 mA from the datasheet (250 mW/sr at 350 mA, linear per Fig. 1): about 33 mW/sr each, 0.4 W/sr for twelve, about 40 W/m2 at 100 mm typical. The project's 60 W/m2 is on the safe side.

## Q4. Gate drive

- R101 gives 2.65 mA at 15 V (1.9 mA at 14.25 V). U1 needs about 0.1 mA static plus Qg x f: about 40 nC x 2.9 kHz = 0.11 mA at the fastest burst. R22 takes 1.2 mA only while the gate is high. The clamp stays in regulation. C20 droops 36 mV per flash.
- Gate voltage: about 12 V (zener tolerance 11.4 to 12.7 V), 11.6 V from a 12 V source, 8.6 V from 9 V, 4.6 V from 5 V. AOD4184A: +/-20 V gate, threshold 1.7 to 2.6 V, 9.5 milliohm max at 4.5 V.
- Lock-out: on 3.91 to 4.5 V, off 3.45 to 4.35 V, 0.3 V hysteresis, output held low below it. A slow rise or sag cannot give a half-on gate at high bank voltage because the gate supply and the bank come from the same rail, and the lowest gate voltage that passes (3.45 V) is above the threshold. From a 5 V source the driver sits at its lock-out threshold, with no bank voltage to switch.
- Speed: about 10 ns on, about 8 to 11 ns off (Qgd 6 nC, R20 + 5 to 7.5 ohm + Rg 3.5; R21 + 0.4 + 3.5). About 1.5 A/ns. With 5 to 10 nH in the part of the loop that D4 does not cover (Q1, R23, the bus), the drain overshoot is 8 to 15 V: about 30 V peak against 40 V. Each string's own inductance is damped by its 3 ohm. Estimate only: measure TP3 on the first board with a short ground lead.
- D4 also keeps the strings from reverse bias when the bank discharges.
- Layout: C21 2 mm from U1 pin 1; C103 and R34 within 4 mm of U1 pin 6 (the long run is the low-impedance side); Q1 source to R23 is a 1.0 mm track 3.3 mm long (1.6 milliohm, fine for pulses); each bank can has four ground vias, R23 three, each ceramic one.

## Q5. USB PD

- Wiring agrees with the WCH manual: pin 1 VHV straight to VBUS with 1 uF, pin 8 tied to pin 1, 56 k for 15 V, exposed pad ground, spare configuration pins open. VHV and the CC pins are rated 32 V.
- The manual is silent on: CFG1 open, DP/DM open, and what is requested when the source has no 15 V level. The table goes on to 120 k = 20 V and 210 k = 28 V, so an open R7 may mean 20 V, or 28 V from an extended-range charger and cable. `docs/bom.csv` says "not fitted = 20 V"; the README says the datasheet does not say. One of them should be corrected.
- 5 V only: bank at 4.65 V, below two emitters (4.9 V at 1 mA): no flash. D3 off. U1 at its lock-out threshold. U14 out of regulation, radar dead. Nothing is stressed.
- F1: largest normal current is the first charge, 0.43 A falling with a 70 ms time constant, plus 0.05 A. No trip. Its resistance (0.15 to 1.4 ohm) costs up to 0.1 V in normal use.
- D2 at 15 V: standoff 16 V against a rail of at most 15.5 V: sound.
- D2 at 20 V: see finding 2.
- Capacitance on VBUS at attach: C10 1 uF + C9 1 uF + C1 10 uF (through F1 and D1) = 12 uF nominal against the USB PD limit of 10 uF (limit quoted from memory of the specification, not re-read). Bias and tolerance bring it close to 10. Note only.

## Q6. Back-feed, U14

- 15 V side to controller: only R103 (100 k) into GPIO10, 0.1 mA at most. C103 blocks DC to the driver. D1 blocks the bank from VBUS.
- Controller to this board: +5V feeds U9 and U15 only; 3V3 feeds the logic, microphone and the PCM1808's digital side. Nothing on this board drives either rail.
- PCM1808 with one supply present: no rating is exceeded in either order (BCK and LRCK are limited to VDD + 0.3 V, and both come from the same controller that supplies VDD).
- U14: load 52 mA typical, 85 mA maximum (K-LC2 35/65 mA). Input 11.2 V typical, 8.2 V at worst (14.25 V source, maximum load), against 7 V needed. R98 0.18 to 0.49 W, U14 0.3 W. From a 12 V source at maximum load, or any 9 V source, it drops out.
- U14 output short: R98 carries 0.215 A, 3.2 W in a 2 W part. Fault only.

## Findings

### 1. MINOR. The +15 V test pad sits between two ARM points
VERIFIED from the board file. TP17 (+15V) is at (87.95, 46.4). TP11 (ARM) is at (85.05, 46.4), 2.9 mm away, 1.4 mm between pad edges. J10 pin 1 (ARM) is at (91.35, 46.3), 1.8 mm between pad edges. All are bare 1.5 to 1.7 mm pads in one row with TP7 to TP10 (3.3 V logic). The printed labels of TP9/TP10 and TP11/TP17 overlap, and nothing marks TP17 as 15 V.
The first-power procedure (hardware-design.md section 10, step 5) probes TP17, and the README says a bench supply must be soldered to TP17.
ARM goes to U2 pin 3 and U3 pin 3. LVC inputs are rated 6.5 V absolute maximum (read from TI's SN74LVC1G02 sheet; U2 and U3 are the same family, their own tables were not re-read for this figure). A slip or a solder strand from TP17 to ARM with the SAFE shunt off puts 15 V on them: the limiter is destroyed and the board cannot be repaired. With the SAFE shunt on pins 1-2 the slip is a short of the rail through the shunt and the ARM net's 0.25 mm track.
Fix without a new board: measure and feed +15 V at D2 or C1 (D2 pads at about (69.75, 58) and (69.75, 62): the neighbour is ground); keep the SAFE shunt on whenever TP17 is probed; put tape over TP11. On a new board: move TP17 away from the logic row and label it.

### 2. MINOR. A 20 V input is only partly covered
LIKELY (calculation; the TVS temperature coefficient is assumed). If R7 is open the rail may be 19.5 V. The driver is protected (D7). The rest is not:
- String current 3.4 to 4.0 A against the 3 A absolute maximum.
- D2 (breakdown from 17.8 V) conducts continuously. Its breakdown rises with temperature, so it should settle at some tens of mA and 0.5 to 1 W, hot, without clamping the rail. At 28 V it would fail, most likely short, and F1 would then trip.
- With a stuck switch as well, R2 and R3 carry 2.8 W each.
The procedure catches this once (TP17 before the controller is fitted). Nothing catches it later.
Fix without a new board: firmware reads GPIO10 before raising ARM and refuses outside about 13.0 to 15.8 V at the bank (1.70 to 2.06 V at the pin). Add it to hardware-interface.md section 5.3.

### 3. MINOR. A stuck switch is silent
VERIFIED by calculation (Q3). 0.27 to 0.30 A flows for as long as the charger is connected; F1 never trips; no lamp changes. The bank then sits at 5.2 to 5.5 V instead of 14.6 V, which GPIO10 can see.
Fix without a new board: firmware treats a bank below about 12 V for more than a second, while it is not flashing, as a fault and tells the user to unplug the charger. On a new board: an indicator on the switched node or a way to disconnect the bank.

### 4. MINOR. ARM high level is 2.3 to 2.5 V
VERIFIED by calculation. R102 1 k from the pin, R36 1 k and the red lamp D5 (about 1.75 V at 0.6 mA: my assumption for a red 0603 lamp, its datasheet was not opened) and R32 10 k to ground: (3.3 + 1.75) / 2.1 = 2.40 V; 2.24 V with a 3.1 V pin and a 1.6 V lamp. The LVC inputs need 2.0 V. It works, with 0.25 to 0.45 V of guaranteed margin, and the failure direction is safe (disarmed), but noise during a 15 A flash could clear U2 and cut a flash short. D5 gets only 0.6 mA.
Fix: none needed on this board; watch TP11 during a flash on the first board. Next board: R36 3.3 k (ARM 2.7 V) or drive D5 another way.

### 5. NOTE. The backstop does not limit duty
VERIFIED by calculation. C103/R34 cut one stuck-high pulse to 0.12 to 0.29 ms but pass a toggling signal up to about 30 % duty. With a limiter part failed and firmware out of control, only R2 and R3 limit the light. This agrees with the README's fault case; the documents should not describe C103 as more than a single-pulse limit.

### 6. NOTE. Datasheet disagreement on forward voltage
The JNJ table (3.0 V at 1 A) and its Fig. 2 (3.22 V at 1 A) differ. Expect 131 to 144 mV at TP4, 125 mV with high-Vf parts, up to 170 mV with low-Vf parts on a high source.

### 7. NOTE. A flash command late in the hold-off gives a shortened flash
If FLASH_CMD rises less than 49 us before the hold-off ends and stays high, the output turns on for the remainder only. The firmware rule (400 us between flashes) avoids it; 400 us covers the 350 us worst-case hold-off.

### 8. NOTE. Document slips
`docs/bom.csv` R7 note ("not fitted = 20 V") against README ("does not say"). README block C still lists "a 0 ohm enable link" per string; the netlist has none. Eye safety script uses 52 us, worst case is 55 us.

## Found sound

- Limiter logic, pin numbers of U2 to U5, trigger conditions, glitch-free power-up, Ioff.
- AC coupling levels in normal use; negative input swing within the driver's rating.
- U1 pinout, supply, clamp, lock-out behaviour; gate voltage; Q1 ratings (40 V, 50 A, +/-20 V gate).
- CH224A wiring against the WCH manual; CC crossing harmless.
- D1, D4, D6, D7 directions in the netlist; D2 pad 1 on +15V; C3, C4 polarity in the netlist.
- R2/R3 inrush (0.11 J each over 70 ms); R4, R1, R101 dissipation at 15 V and 20 V.
- Bank voltage divider: 1.91 V at 14.65 V; harmless when the controller is unpowered.
- U14 headroom and dissipation at 15 V; K-LC2 supply range met by the L78M05AB (4.9 to 5.1 V).
- 5 V-only, 9 V and 12 V sources: nothing damaged.
- Every plug-in order of the two USB cables and the controller board.
- Ground return of the strobe loop (vias at C3, C4, C5 to C8, R23).
- First-power procedure order (shunt on, controller out, measure, discharge, then fit the controller).

## Could not check

- CH224A with CFG1 open, with DP/DM open, and with a source that has no 15 V level: the manual does not say. Bench test only.
- Emitter forward voltage and output above 1 A, and the minimum forward voltage: not in the datasheet.
- Pulse curves of the RESI 3.0 ohm and the 68 ohm 2512 parts; the full F1 datasheet (JLCPCB summary only); SMAJ16A maximum breakdown and temperature coefficient for the fitted maker's part.
- K of the '123 at 4.7 k and 30 k exactly (taken from the 10 k row).
- The UCC27511A internal pull-down value on IN+ (230 k assumed from the block diagram).
- Placement-file rotations of the polarised parts in this slice. `jlcfab.py` has no correction for D_SMA, SOD-123, TO-252 or 0603 lamps. Consequences if wrong: D2 reversed shorts +15V; D4 reversed shorts the bank through Q1 at the first flash; C3 or C4 reversed vents. These must be looked at in JLCPCB's preview.
- Drain overshoot and real loop inductance: estimate only.
- The clone controller board's regulator and 5V pin wiring.
