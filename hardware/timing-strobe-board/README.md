# FlopShot timing and strobe board

KiCad project for the FlopShot golf launch monitor's timing and strobe board.

**This folder now holds revision O, a design (issue #313).** Rev O is made for hand assembly by a beginner (stencil, solder paste, hot plate, soldering iron; no assembly service), on two copper layers, 150 x 100 mm (second layout: emitters at the top edge), with four camera ports and two radar expansion ports; the radar circuit moved to daughterboards. **No rev O board exists and nobody has measured anything on it.** **Revision N is the revision that the owner has** (ordered from JLCPCB on 6 December 2026, in use since 27 December 2026) and the firmware targets it: its project is in `archive/rev-N/` and its order files stay in `fab/rev-N/`. The section "The board (rev O)" below is the rev O record; the sections after it are the record of the earlier revisions.

The controller is an ESP32-S3 development board (DevKitC-1 pin order) on two socket strips. The board takes its strobe power from a USB-C port with USB Power Delivery at 15 V and carries twelve JNJ 3838 emitters and a microphone trigger.

## What is here

| File | What it is |
| --- | --- |
| `timing-strobe-board.kicad_pro` | Project file. Open this in KiCad. |
| `timing-strobe-board.kicad_sch` | Schematic, rev O, one sheet, labelled blocks A to M (block K: radar ports, block L: cameras C and D). |
| `timing-strobe-board.kicad_pcb` | The board, rev O (second layout): 150 x 100 mm, two layers, all parts on the front, emitters at the top edge. |
| `timing-strobe-board.kicad_dru` | Board rules (0.2 mm copper clearance). KiCad loads this file with the board. |
| `docs/preview-front.png`, `docs/preview-back.png` | Rev O with its parts (KiCad's 3D renderer). The back is shown as you see it from the back. |
| `docs/board-front.png`, `docs/board-back.png` | The bare rev O board: copper under the mask, pads, print. |
| `docs/board-rev-A-front.png` | The board of revision A (the first board of this project), kept for comparison. It is not the first layout of rev O. |
| `docs/timing-strobe-board-schematic.pdf` | The rev O schematic as a PDF. |
| `docs/bom.csv` | Rev O parts list grouped by value and footprint, with the LCSC number. |
| `fab/rev-O/` | Rev O: Gerber and drill files (bare board and front stencil), the kit parts list with LCSC numbers and prices, a placement aid. No assembly files. |
| `fab/rev-N/` | **The revision that the owner has.** What JLCPCB needed for rev N: Gerber and drill files, the assembly parts list and placement file, and the list of parts to fit by hand. |
| `archive/rev-N/` | The rev N project as ordered, with its README, parts list, schematic PDF, pictures and generator scripts. |
| `../docs/radar-expansion-header.md` | Rev O: definition of the two radar ports. |
| `../docs/assembly-guide-rev-O.md` | Rev O: assembly guide for a beginner. |
| `fab/rev-K/`, `fab/rev-J/`, `fab/rev-H/`, `fab/rev-G/` | The same sets for rev K (5 V camera trigger buffers and an optical gate input), rev J (ESP32-C3 SuperMini controller, 100 x 100 mm), rev H (ten JNJ emitters) and rev G (eight OSRAM emitters), kept for reference. Do not order from them. |
| `fab/rev-M/`, `fab/rev-L/` | The sets for rev M and rev L, kept for reference. **Do not order from `fab/rev-M/`** (see `fab/rev-M/DO-NOT-ORDER.txt`). |
| `docs/design-review-rev-N.md` | The follow-up review of rev N (6 December 2026): three independent reviewers, no blocker, and the owner's decision to order rev N as it stands. The raw reports are in `docs/design-review-rev-N-reports/`. |
| `docs/design-review-rev-F.md` | The review that rev G answers. |
| `archive/rev-F/` | The two-layer rev F project as it stood before rev G, with its README and parts list. It opens in KiCad if its library files are copied beside it. |
| `archive/rev-G/` | The rev G project (eight SFH 4715AS A01 emitters at about 3 A) as it stood before rev H, with its README and parts list. It uses the library files in this folder. |
| `archive/rev-H/` | The rev H project (ten JNJ emitters, the placement that grew from rev A to rev H) as it stood before rev J, with its README and parts list. |
| `archive/rev-J/` | The rev J project (ESP32-C3 SuperMini at the bottom centre, emitters at the top, 100 x 100 mm) as it stood before rev K, with its README and parts list. |
| `archive/rev-M/` | The rev M project as it stood before rev N. **Do not order from `fab/rev-M/`: its placement file reverses both bank capacitors and misplaces eight other parts.** |
| `docs/design-review-rev-M.md` | The design review of rev M (6 December 2026): ten independent reviewers, one ranked report. The raw reports are in `docs/design-review-rev-M-reports/`. |
| `archive/rev-L/` | The rev L project (the same circuit on a 100 x 103 mm board, flash limiter beside the debug header) as it stood before rev M, with its README and parts list. |
| `archive/rev-K/` | The rev K project (camera triggers through two 5 V buffers from one controller pin, optical gate input on GPIO11) as it stood before rev L, with its README and parts list. |
| `GolfSim.pretty/` | Project footprint library: the emitter (`LED_JNJ_3838_3P`), the PD controller's package, the rev O electret microphone (`Electret_D6.0mm_P2.00mm_THT`), the FlopShot artwork (`FlopShot_Logo`, for use by hand; the board does not use it); the OSRAM emitter, the ZTS6117 microphone, the radar module and the tooling hole are kept for the archived boards. |
| `GolfSim.kicad_sym` | Project symbol library: the CH224A PD controller (the symbol keeps its old name, CH224K; the two parts share a pinout), the MOSFET symbol `Q_NMOS_GDS` (rev O: no longer in KiCad 10's library), and for the archived boards the ZTS6117 microphone, the K-LC2 radar module and the PCM1808 converter. |
| `fp-lib-table`, `sym-lib-table` | Tell KiCad where the two project libraries are. |
| `generator/` | The Python scripts that produced the rev O schematic and board, and the eye-safety calculations of `docs/safety.md`. The scripts of the earlier revisions are in `archive/rev-*/generator/` (see "Regenerating the schematic and the board"). |

The schematic is written in KiCad 7 format with symbols from KiCad 10's libraries; the board was made with KiCad 10's Python module, so open rev O in KiCad 10. The archived revisions open in KiCad 7 or later.

## Schematic blocks (rev O)

| Block | Function |
| --- | --- |
| A | USB-C PD input: receptacle, CH224A controller asking for 15 V, resettable fuse, back-feed diode, TVS, 15 V indicator |
| B | Capacitor bank: 2 x 1000 uF (radial, through-hole) plus ceramics, charged through 2 x 68 ohm |
| C | Emitter strings: 6 strings of 2 x JNJ 3838 (850 nm, two junctions), each with a 3.0 ohm resistor |
| D | Strobe switch: UCC27511A gate driver, AOD4184A MOSFET, 10 milliohm current sense, clamp diode D4 and ceramic C23 at the drain |
| E | Flash limiter: hardware cap on flash length and repeat rate (one SN74LV123A), plus an ARM gate |
| F | Controller: ESP32-S3 development board (DevKitC-1 pin order, WROOM-1 N16R8 module) on two 1x22 sockets |
| G | Camera interface A and B: one trigger line per camera, direct from the controller, and a pull-up on each STROBE input |
| H | Microphone trigger: window comparator with one trimmer |
| I | Mounting holes |
| J | Onboard microphone: electret capsule (rev N: MEMS), amplifier with a three-step gain header, and the header that feeds it to block H |
| K | Radar expansion ports RADAR 1 and RADAR 2 (optional): fused supplies, clock and data resistors, I2C pull-ups. Rev N: K-LC2 module and amplifier |
| L | Cameras C and D (optional), the same circuit as A and B. Rev N: radar converter and 5 V supply |
| M | Safety, access and sync: SAFE header, debug header, sync output, bank voltage sense, test points |

## Safety behaviour built into the hardware

Rev O keeps every function below. Rev O changes only the parts of the flash limiter (one SN74LV123A in place of two 74LVC1G123, R33 4.53k, R35 34.0k, C30 and C34 1 %); its limits are calculated in "Design decisions for rev O".

- A flash can only happen while `ARM` is high. `ARM` is pulled low, so the strobe is off through reset and boot.
- U2 limits any flash to about 47 us, whatever the firmware does (R33 4.7 k x C30 10 nF). Rev O: U2A, 40.0 to 50.8 us (calculated over the tolerances).
- U5 blocks a new flash for about 300 us after each one ends (30 k x 10 nF). Rev O: U2B, 300 to 382 us (calculated).
- R2 and R3 limit how fast the bank recharges. If the switch stuck on, total emitter current would settle near 0.3 A, with about 1.2 W in each of the two resistors. Firmware that flashes without end at the fastest rate the limiter allows reaches about 90 % of the same average. In that state the emitters could be dangerous to the eye within 77 mm: see "Eye safety". If the bank itself is shorted, R2 and R3 take about 3.1 W each, which is over their 2 W rating, and nothing protects them.
- The strobe needs the bank charged. From a charger that only gives 5 V the bank sits below the emitters' forward voltage and nothing flashes. From a charger that settles on 9 V or 12 V the strobe still flashes, at about 0.8 A or 1.6 A per string (calculated), with D3 off: D3 off does not mean the strobe cannot fire.
- New in rev G: the gate driver is AC coupled (C103, 22 nF, with R34, 10 k, to ground at the driver). A limiter output stuck high, or a probe slipping from TP10 to 3.3 V, now gives one pulse of roughly 0.2 ms (calculated) and then dark, where rev F would have lit the emitters continuously.
- New in rev G: a shunt on J10 pins 1-2 (SAFE) holds ARM at ground. With it fitted no flash can be commanded; U2 cannot be triggered. Park the shunt on pins 2-3 to run. R102 (470 ohm in rev N) between GPIO9 and ARM lets the shunt win against the controller. The shunt stops commanded flashes only: a shorted MOSFET, a stuck gate driver, a bridge between the driver's 12 V pad and its input pad (C20 and C103, 0.60 mm apart) or a ground clip on the SW test pad still lights the emitters (the IR ON lamp shows it). Rev O: C20 and C103 are about 8 mm apart; the nearest 12 V copper to the driver input is U1 pin 1, 0.96 mm from pin 6, and no other copper is within 1.55 mm of the input net outside U1, C103 and R34 (`netcheck.py`). On the front, a bar under pins 1 and 2 with the word SAFE at its end marks the safe position, and PARK marks pin 3 (rev N: SAFE under the bar). Rev O prints SAFE and PARK on the back too.
- New in rev G: the gate driver's supply is clamped to 12 V (R101, 1 k, and D7). If R7 is wrong or badly soldered the PD controller may ask for more than 15 V (the datasheet gives 20 V for 120 k and 28 V for 210 k, and nothing for an open pin); the driver, which is rated to 20 V absolute, no longer sees it. Measure the 15 V rail at D2 or C1 before fitting the controller board. (TP17 is gone in rev N: it sat 1.4 mm from the ARM test pad.)
- ARM rising while the flash command is high fires U2. Firmware must raise ARM only while the flash line is low.
- D5 (marked ARMED) lights while ARM is high. It shows ARM only.
- New in rev N: D8 (marked IR ON) lights while the switched bus is held low, which is when the emitters are lit. A faint blink at each shot is normal. A light that stays on means the emitters are lit continuously: unplug the charger and keep away from the emitters.
- These limits protect the emitters, and they also bound the light a person can receive. An exposure calculation from data sheet values is in "Eye safety" below. It is a calculation, not a measurement and not a certified classification. View the emitters only through a camera.

## What was checked

- **Rev O, second layout, after the corrections of its review (18 December 2026, KiCad 10.0.8, by the fix agent):** ERC 0 errors and 0 warnings; DRC with the schematic parity check 0 violations, 0 unconnected pads, 0 footprint errors, with and without filling the zones again; `compare.py` 489 pins on 197 parts, 0 differences; the netlist is identical to that of commit 3b9abde. Details in "The rev O layout".
- **Rev O, first layout (17 and 18 December 2026, KiCad 10.0.8, by the build agent; the owner has not run them):** `verify.py`: 190 parts, 481 pins, 108 nets, no single-pin nets, 0 errors against the design intent. KiCad's electrical rules check (`kicad-cli sch erc --severity-all`): 0 errors, 0 warnings. KiCad's design rules check with the schematic parity check (`kicad-cli pcb drc --severity-all --schematic-parity --refill-zones`): 0 violations, 0 unconnected pads, 0 footprint errors. `compare.py`: 481 pins on 190 parts, 0 differences. Details in "The rev O layout".
- The lines below are the record of the earlier revisions.
- Every pin of every part (518 pins on 209 parts in rev N; 498 pins on 199 parts in rev M and rev L) was compared with the intended design using KiCad's own netlist export. All match.
- Pin-type checks found no outputs tied together, no power pins on signal nets and no undriven inputs.
- All footprint names exist in the KiCad standard libraries, apart from four in the project library `GolfSim.pretty`: the emitter (`LED_JNJ_3838_3P`), the PD controller's package (`ESSOP-10-1EP_3.9x4.9mm_P1mm_EP2.1x3.3mm`), the microphone (`ZillTek_ZTS6117_2.75x1.85mm`) and the radar module (`RFbeam_K-LC2_THT`).
- The emitter footprint's pads were made from the recommended land drawing in the JNJ-3838JID0113B90/42mil data sheet: three lands 2.8 mm long, 0.6, 1.0 and 0.6 mm wide, 0.5 mm apart. JNJ also draws a short tab at each end of the centre land; the footprint leaves these out, because the average heat is a few milliwatts.
- The microphone footprint was drawn from the land pattern on page 7 of ZillTek's ZTS6117 datasheet (DS-1.1): four 0.6 x 0.54 mm pads, 1.05 mm apart one way and 1.93 mm the other, with the paste openings 0.025 mm smaller per side as the datasheet asks. Pin numbers follow the same drawing.

## What was not checked

- KiCad's Electrical Rules Checker was run in KiCad 10 on rev A, before the emitter footprint was assigned. It gave seven library warnings and no electrical errors. The warnings say that symbols differ from, or are missing in, the KiCad 10 libraries, because the symbols embedded here come from the KiCad 7 library. Do not update U2, U3 or U5 from the library without checking that the pins stay on their wires.
- Nothing has been simulated. A rev N board exists and operates since 27 December 2026; no rev O board exists. Component values are calculated, not measured.
- The Electrical Rules Checker and the Design Rules Checker were run on rev K in KiCad 10.0.8 on 6 December 2026, on the owner's computer.
  - **Design rules (board):** no issues.
  - **Electrical rules (schematic):** one error and 24 warnings.
  - **The error:** the supply pin of the gate driver (U1 pin 1, DRV_VDD) was reported as not driven. The net is fed through R101 and clamped by D7, which the checker does not count as a supply. A power flag on DRV_VDD was added to the schematic the same day. It changes no connection: the netlist is identical and the board is unchanged. The check has not been run again with the flag in place.
  - **The warnings:** 23 say that a symbol in the schematic differs from the copy in KiCad 10's own library (the emitters and the two lamps, the two LM393 comparators, the USB-C receptacle, the trimmer and one logic gate), and one says that the MOSFET symbol `Q_NMOS_GDS` no longer exists under that name. The schematic carries its own copies of these symbols, taken from KiCad 7's libraries. They do not change the netlist. Do not use "Update Symbols from Library" to clear them without checking pin numbers afterwards, above all for the MOSFET.
- **Rev N was checked in KiCad 10.** The owner ran both checkers on rev N in KiCad 10.0.8 on 6 December 2026. Design Rules Checker: 0 (reported by the owner). Electrical Rules Checker: 0 errors, 22 warnings, all library differences; the list is the rev M list below plus one line for the new lamp D8. The KiCad 7 checks by script also pass on rev N: design rules 0 violations, 0 unconnected pads, 0 footprint errors; board against netlist 0 differences.
- **Rev M was checked in KiCad 10.** The owner ran both checkers on rev M in KiCad 10.0.8 on 6 December 2026. Design Rules Checker: passed (reported by the owner; no report file). Electrical Rules Checker: 0 errors, 21 warnings. Twenty warnings say that a symbol in the schematic differs from the copy in KiCad 10's own library (J1, the twelve emitters, the lamps D3 and D5, RV1, U4 and the three units of U9), and one says that the MOSFET symbol `Q_NMOS_GDS` is not in the KiCad 10 library (Q1). They do not change the netlist. The undriven power pin that rev K reported on U1 is gone: the power flag works. Do not use "Update Symbols from Library": it can change pin numbers. Rev L was never checked in KiCad 10. The KiCad 7 checks by script also pass on rev M: design rules 0 violations, 0 unconnected pads, 0 footprint errors; board against netlist 0 differences.
- The Electrical Rules Checker was not run on rev F, rev G, rev H or rev J. The script check (`verify.py`) passes on rev N: 209 parts, no single-pin nets, no errors.

## The board (rev O)

Rev O is a new design (issue #313). **Rev N is the revision that the owner has; the firmware targets rev N. No rev O board exists, and no person has measured anything on the rev O design.** The rev N project is in `archive/rev-N/` and its order files stay in `fab/rev-N/`.

### Design decisions for rev O

The owner's goals (17 December 2026): (A) a beginner can assemble the board by hand, with a stencil, solder paste and a hot plate or hot air, and a soldering iron for the through-hole parts; no assembly service. (B) Cheaper: bare board plus a kit of parts. (C) Extensible: four camera ports, two radar ports, radar circuits only on daughterboards. (D) The hardware safety functions of the strobe stay as strong as in rev N.

**Owner decisions recorded here**

- The board outline must not be larger than 190 x 190 mm, so that it fits on a 200 x 200 mm hot plate. Smaller is better for the cost (JLCPCB's lowest price tier is 100 x 100 mm). Planned outline: 130 x 114 mm; second layout 150 x 100 mm ("Second layout" below).
- Two radar daughterboards can operate at the same time: a K-LC2 board (2 channels) and a K-LC7 board (4 channels). See `../docs/radar-expansion-header.md`.
- Radar circuits are only on daughterboards. The K-LC2 daughterboard is issue #314.
- Two more full camera ports (CAM C, CAM D), as an optional section.

**Parts removed**

| Rev N part | Why |
|---|---|
| A1 (K-LC2), U12 (MCP6022), U13 (PCM1808), U14 (78M05), R98, C81 to C102, C106 to C108, R42, R88 to R97, TP18 to TP20 | The radar circuit moves to a daughterboard. |
| U5 (second 74LVC1G123) and C35 | The two one-shots are now one dual part (U2). |
| R5, R6 (0 ohm links at the PD controller) | Direct copper. Two parts fewer. WCH's datasheet connects VDD and VBUS of the CH224A directly. |
| TH1 to TH3 (tooling holes) | They were for the assembly service. |
| MK1 (ZTS6117 MEMS microphone, LGA, 0.6 mm pads under the body) | Replaced by a through-hole electret capsule. |

**Parts changed** (all values and the circuit stay as in rev N unless the table says otherwise)

| Part | Rev N | Rev O | Why |
|---|---|---|---|
| U2 + U5 | 2 x SN74LVC1G123 (VSSOP-8, 0.5 mm pitch) | 1 x SN74LV123A (SOIC-16, 1.27 mm), unit 1 = flash limit, unit 2 = hold-off | Hand-solderable. Same function: retriggerable one-shot, A/B/CLR inputs, CLR low clears Q. Timing calculated below. |
| R33 | 4.7k | 4.53k 1% | The new part's K factor has a wider tolerance. This value keeps the flash limit between 40.0 and 50.8 us (calculated below). |
| R35 | 30k | 34.0k 1% | Keeps the hold-off at 300 us or more at every tolerance corner (calculated below). |
| C30, C34 | 10 nF C0G 5 % | 10 nF C0G 1 % | Narrower timing window. |
| J1 | GCT USB4110 (16 contacts, 0.5 mm pitch) | GCT USB4135-GF-A (power only, 6 contacts, 1.0 mm pitch at the CC pins) | Easier to solder. Only VBUS, GND, CC1 and CC2 were used in rev N. |
| F1 | 0.5 A hold | 0.75 A hold, 1812, 24 V | The radar ports can take up to 0.3 A from the 15 V rail. |
| C3, C4 | 1000 uF 25 V surface-mount can (10 x 10.5 mm) | 1000 uF 25 V radial through-hole (10 x 16 mm), low ESR | Approximately $0.14 against $0.93; soldered with an iron. The cans are 16 mm tall, so they sit 16 mm or more from the nearest emitter (rev N: 10 mm for a 10.5 mm can): they do not shade the beam inside 45 degrees off axis. |
| MK1 | ZTS6117 MEMS | Electret capsule, 6 mm, 2 through-hole pins, about -42 dBV/Pa | Same nominal sensitivity, so the trigger thresholds stay near the rev N values. New R78 (2.2k) biases it; R77 is 1 k and C74 47 uF (after the review), so that the capsule gets about 1.7 V or more. |
| J4, J5 | JST PH side entry, surface-mount (S4B-PH-SM4-TB) | JST PH side entry, through-hole (S4B-PH-K-S) | Same pinout and cable. Easier to solder and approximately $0.07 against $0.96. |
| RV1 | Bourns TC33X (SMD, 3 mm) | 20 k multi-turn cermet trimmer, through-hole, 3 pins in line (3296W type) | Easier to solder and easier to set. |
| Resistors, capacitors, LEDs | 0603 | 0805 (hand-solder land patterns); 1206 and 2512 where rev N had them | Beginner rule: 0805 or larger. |
| R100 | 100 ohm | 47 ohm | MCLK now drives a ribbon cable; 47 ohm at each clock pin of each port. |

**Parts added**

| Part | What it does |
|---|---|
| J7, J8 (CAM C, CAM D) with R53, R55 (0 ohm links), R57, R58 (1k), R113, R114 (4.7k pull-ups), R59, R60 (100k pull-downs), TP28 to TP31 | Two more camera ports, the same circuit and pinout as CAM A and CAM B. Optional section. R59 and R60 hold the two trigger lines low while the controller pins float (GPIO3 has no internal pull). |
| J14, J15 (RADAR 1, RADAR 2), F2 to F7, R43 to R48, R61, R62 | Two radar ports (2 x 7 box headers). See `../docs/radar-expansion-header.md`. Each port is an optional section. |
| R78 | Bias resistor of the electret capsule. |
| C23 (10 uF 50 V, 1206) | Added in part 3 (layout): a ceramic at the clamp diode D4, which moved beside the drain tab of Q1. It keeps the turn-off loop short on a two-layer board. |

**Controller pins.** Every rev N pin keeps its job (GPIO4 to GPIO18 as in `../docs/specifications.md` section 3.7), so the present firmware drives cameras A and B, the flash, ARM, the bank sense and the microphone trigger without a change. New pins:

| Pin | Socket pin | Use | Why it is safe at boot (ESP32-S3 datasheet v2.2) |
|---|---|---|---|
| GPIO3 | J2 pin 13 | CAM C trigger out | Strapping pin for the JTAG source, read only if the eFuse STRAP_JTAG_SEL is burnt (not burnt by default). Floating at reset, only a low glitch at power-up. R59 (100k) holds it low. A camera trigger input is an LED to ground: it cannot pull the pin high. A low level does not trigger a camera. |
| GPIO46 | J2 pin 14 | CAM D trigger out | Strapping pin for the boot mode (with GPIO0) and the ROM messages. Weak pull-down at reset, no glitch. Download boot needs it low; R60 (100k) and the camera input keep it low. SPI boot (GPIO0 high) ignores it. |
| GPIO42 | J3 pin 6 | CAM C STROBE in | Input (MTMS, JTAG pins not used by default). 4.7k pull-up and 1k series resistor on the board. |
| GPIO41 | J3 pin 7 | CAM D STROBE in | Input (MTDI). As GPIO42. |
| GPIO47 | J3 pin 17 | RADAR 2 MCLK out | Not a strapping pin, no glitch, 3.3 V on the N16R8 module. |
| GPIO40 | J3 pin 8 | RADAR 2 BCLK out | MTDO is not driven when JTAG uses the USB controller (default). No glitch. |
| GPIO39 | J3 pin 9 | RADAR 2 WS out | Weak pull-up at reset (MTCK). No glitch. |
| GPIO21 | J3 pin 18 | RADAR 2 DATA in | Input. No glitch. |
| GPIO1 | J3 pin 4 | I2C SDA (both radar ports) | Low glitch of 60 us at power-up. The firmware must clear the I2C bus before use. |
| GPIO2 | J3 pin 5 | I2C SCL (both radar ports) | As GPIO1. |

Nothing new can fire the strobe: the flash path (GPIO8, the limiter, ARM on GPIO9 with its pull-down and the SAFE shunt) is unchanged, and no new pin connects to it. Not used: GPIO0 and GPIO45 (strapping), GPIO19 and GPIO20 (USB), GPIO35 to GPIO37 (octal PSRAM), GPIO38 and GPIO48 (RGB LED, depends on the board version), GPIO43 and GPIO44 (UART0 to the USB bridge).

**Flash limiter timing with the SN74LV123A** (calculated from TI datasheet SCLS393Q: tw = K x Rext x Cext; with Rext = 10 k, Cext = 10 nF and VCC = 3.3 V +/- 0.3 V, tw is 90 / 100 / 110 us (min / typ / max) over -40 to 85 C, so K = 0.90 / 1.00 / 1.10; K does not depend on Rext for Cext of 1000 pF or more)

| | Min | Nominal | Max |
|---|---|---|---|
| Flash limit, R33 4.53k 1 % x C30 10 nF 1 % | 0.90 x 4.485k x 9.9 nF = 40.0 us | 45.3 us | 1.10 x 4.575k x 10.1 nF = 50.8 us |
| Hold-off, R35 34.0k 1 % x C34 10 nF 1 % | 0.90 x 33.66k x 9.9 nF = 299.9 us | 340 us | 1.10 x 34.34k x 10.1 nF = 381.5 us |

- The firmware's longest flash is 40 us (`strobe_logic.h`, R2), so the limiter never cuts a flash that the firmware asks for, at any corner. The eye-safety calculation uses 52 us as the longest flash the hardware lets through; 50.8 us is inside it, so its result does not change.
- The firmware's shortest gap between flashes is 400 us (R3). The longest hold-off (381.5 us) is shorter, so the hold-off never blocks a flash that the firmware asks for. The shortest hold-off (299.9 us) is the 300 us that the eye-safety burst calculation uses.
- Rev N's figures (47 us, 300 us) were nominal values for the 74LVC1G123.
- One package now holds both one-shots. A missing supply or a dead package leaves Q low on both, and GATE_LOGIC needs Q high on the flash one-shot: the strobe stays off.
- Unchanged: ARM rising while the flash command is high fires the flash one-shot (the same as the 74LVC1G123). The firmware must raise ARM only while the flash line is low.

**Safety functions** (goal D): unchanged in circuit and values except for the timing parts above: ARM pull-down R32 (10k) and SAFE shunt J10 with R102 (470 ohm); AC-coupled gate drive (C103 22 nF, R34 10k); 12 V clamp of the driver supply (R101, D7); R2 and R3 68 ohm 2 W; the ARMED (D5) and IR ON (D8) lamps; TP8 and TP9 behind 10k (R37, R38). `docs/safety.md` changes only where a part changed (see part 5 of the work).

**Two copper layers (plan).** Rev O is planned as a two-layer board. It stays two-layer only if all of these pass; if one fails, it goes back to four layers:

1. All nets routed, KiCad's design rule check gives 0 errors and 0 unconnected items.
2. The back is a ground plane under the whole strobe block (bank capacitors, emitter strings, switch, sense resistor, gate driver): no track crosses it on the back there, and the fill there is one piece.
3. The switching loop (the ceramic capacitor at the switch, the clamp diode, the MOSFET, the sense resistor and back to the capacitor's ground pad) is short and local: every ground pad of the strobe block has its own via(s) to the back plane, and the commutation loop is not larger than in rev N (compared by its area).
4. The calculated inductance of the strobe current loop is stated for both boards, and the higher value of rev O has no effect on the flash (the current rise time stays far below 1 us; the switch's 40 V rating is not reached).

### Corrections after the review (pull request #315, 18 December 2026)

Three independent reviewers examined the first issue of rev O. These corrections are in the board, by the decision of the main session:

| Item | Change |
|---|---|
| Radar ports J14, J15 | New pin sequence: 1 +15V_EXP, 2 GND, 3 GND, 4 +5V, 5 +3V3, 6 GND, 7 MCLK, 8 GND, 9 BCLK, 10 WS, 11 DATA, 12 GND, 13 SDA, 14 SCL. No supply pin is one pitch from a different supply pin. Holes 1.1 mm. |
| R63, R64 (new) | 4.7 ohm 1 W 2512 in +15V_EXP of each port, after the fuse. The review proposed 22 ohm; with 22 ohm a short circuit gives 0.65 A, only 1.4 times the fuse's trip current, and 9.3 W in the resistor for seconds. With 4.7 ohm the short-circuit current (about 2.9 A) trips the fuse in about 0.1 s. Daughterboards: 22 uF or less on +15V_EXP. Calculation: `../docs/radar-expansion-header.md`, section 5.2. |
| R65, R66 (new) | 100 k pull-downs on GPIO4 and GPIO21 (radar data inputs), always installed. With no radar board, GPIO4 floated and the present firmware (`radar_enable` = 1 by default) could start shots from noise. |
| R36 | 2.2 k (was 1 k). ARM = 2.9 V (calculated: (3.3 V / 470 + 1.8 V / 2.2 k) / (1/470 + 1/10 k + 1/2.2 k), LED at 1.8 V), against the 2.3 V input threshold of U2's clear input (0.7 x VCC); was 2.7 V. Lamp current about 0.5 mA (dim, visible). With the SAFE shunt the controller pin drives 3.3 V / 470 ohm = 7 mA into the shunt; ARM stays at 0 V. |
| R77, C74 | 1 k and 47 uF 10 V X5R 1206 (C96123). Filter corner 3.4 Hz. The capsule gets 3.3 V - 0.5 mA x 3.2 k = 1.7 V at its maximum current (0.5 mA), more at its usual 0.2 to 0.3 mA. |
| R59, R60 | Always installed (not part of the optional cameras C and D): they hold the strapping pins GPIO3 and GPIO46 low. |
| U1 | A second ground via at its ground pins 4 and 5. |
| FID1 to FID3 (new) | Fiducial marks for the stencil. |
| Board | 130 x 114 mm: 4 mm added at the top for the print (first layout; the second layout is 150 x 100 mm). |
| Print | All text 1.0 mm or more; references for every part and test point (see "Print" below). |
| Notes of R51 to R55 | Agree with `../docs/specifications.md`: put a resistor in the camera cable, or (rev O, assembled by hand) fit a resistor in place of the link. |
| Rules file | The "USB-C locating pegs" rule was for the USB4110 of rev N. GCT's drawing of the USB4135 (revision A2) shows no pegs and no holes: the rule is removed. |

### Second layout (18 December 2026)

**Why.** The first rev O layout kept rev N's arrangement: emitters at the bottom edge. On the real unit the rev N board had to be turned upside down on the camera bar, because the strobe was too low (issue #282, `../enclosure/README.md`). Rev O must be right for that unit when it is mounted the right way up.

**Owner decisions (18 December 2026).** (1) The IR emitters are at the top of the board. (2) The camera connectors change sides: CAM A on the right edge and CAM B on the left edge, seen from the front (parts side), so that each connector is on the side of its camera and the cables do not cross. (3) The three USB-C cables (J1 and the two sockets of the controller board) leave at the left edge (camera B side), as on camera bar revision 3. (4) The FlopShot artwork is on the board and its source is in the repository. (5) A new camera bar for rev O is issue #321, not this work.

**Decisions of the main session.** The circuit does not change (same netlist, parts, values and references; the radar port pinout of 3b9abde). The centre of the two emitter rows is on the vertical centre line, 16.0 mm below the top edge (on camera bar revision 3 the analysis uses this point, level with the lenses). No tall part inside the 45 degree half-angle of the emitters. Cameras C and D beside or below their neighbours. Wide rather than tall: about 100 mm high or less, width as needed up to the free width between the cameras. Four M3 holes for a future bar. Every print aid of the first layout stays.

**How it was made.** `outline.py` has a table `BLOCKS`: each block of the first layout (strobe with gate driver and flash limiter, controller, each camera port, USB-C input, microphone, radar ports, sync output) is moved onto the new board as one rigid piece, turned 180 degrees or not, and shifted. The tables of `pcbgen.py` keep the first-layout numbers. Thus the hand-drawn copper of the strobe loop keeps its exact shape: 172 of the 187 hand-drawn tracks and vias of the first layout are in the second layout unchanged after the move (checked by a script that moves each first-layout item and looks for it). The 15 changed items are the VBANK bus (2.5 mm longer at each end) and the ground stitching at the two bank capacitors, which moved 2.5 mm further out. Six short hand-drawn tracks were added at U2 (+3V3 at pins 16, 10 and 11, RC1 at pin 15): in this layout the controller pins are 10 mm left of the limiter, and without them the router could not reach pin 15 and pin 16 together. The router and the print scripts were then run again. `route.py` and `finish.py` move their areas with the same blocks.

**Corrections after the review of the second layout** (two independent reviewers, pull request #315, 18 December 2026):

- The gate driver input /GATE_DRV, the driver supply /DRV_VDD and the local part of /GATE_LOGIC (C103 to TP10, U2 and U4) are hand-drawn, the same copper as in the routed first layout, moved with the block. /GATE_DRV is 5.1 mm long (second layout before the correction: 99 mm round the flash limiter); /DRV_VDD is 16.1 mm on the front only (before: 56.5 mm, 26.2 mm of it on the back). A guard in `route.py` keeps every other net 1 mm from /GATE_DRV outside U1, C103 and R34; the nearest other copper is now 1.55 mm away (+15V). /MIC_TRIG_N keeps out of the driver block.
- Antenna area of the controller board (x 58.4 to 68.0, y 67 to 87): the rule area forbids vias. Only the radar 1 nets that must leave the space between the socket rows cross it, by the short way; every other net pays a very high cost there. Copper in it: front 19.0 mm, back 7.6 mm, 0 vias (first layout 67 mm, 11 mm, 3 vias; second layout before the correction 124.6 mm, 30.3 mm, 5 vias). Nets: /R1_BCLK, /R1_DATA, /R1_WS, +3V3, +5V.
- /R1_MCLK and /FSIN_A_CMD keep 1 mm apart (the router adds a high cost within 1 mm of the other net); the smallest gap is now 4.6 mm (before 0.45 mm over 75 mm).
- Every signal net pays for each 0.1 mm of track on the back (short crossings only). Back track 662 mm on 44 nets (before 729 mm on 37). Longest back chain of a signal net: /VBANK_SNS 11.8 mm (from R103 at the strobe block to the controller's ADC pin, past the flash limiter); all other signal nets 9.2 mm or less (before: 9 signal nets over 10 mm, the longest 44.6 mm). Supplies: +3V3 34.6 mm, +5V 30.8 mm, +15V 17.5 mm.
- `netcheck.py` (in `run_all.sh`) checks these limits and fails the run if one is not met: /GATE_DRV under 10 mm with 1 mm clearance, /DRV_VDD with no back track, no via and not more copper than the first layout in the antenna area, /R1_MCLK 1 mm or more from /FSIN_A_CMD. It also reports the longest back chain of each net.
- Not met: /FSIN_A_CMD is 217 mm long (first layout 84 mm; second layout before the correction 211 mm). Camera A is at the top right and the controller at the bottom left; the shortest way that keeps out of the strobe block, the gate driver, the antenna area and 1 mm from MCLK runs along the bottom and up the right edge. The back /I2C_SCL is within 0.5 mm of front radar 2 tracks for 10.4 mm, in short pieces at the pin field of J15, where SCL reaches J15 pin 14 between the radar 2 pins (longest back piece of SCL 7.5 mm). The debug lines /IO12 to /IO14 are 113 mm to 180 mm long (not in the antenna area).
- Microphone analog copper: 12.5 mm from the strobe power copper (first layout 32 mm; the microphone block is nearer to the strobe in the second layout) and 5.7 mm from /GATE_LOGIC (the branch to U15).

**Netlist.** The schematic file is not changed (`git diff 3b9abde -- timing-strobe-board.kicad_sch` is empty). The netlists exported by `kicad-cli sch export netlist` from 3b9abde and from this commit are identical: 197 components (value, footprint, fields), 132 nets, 489 pins.

**Size: 150 x 100 mm (width x height).**

- Height. On camera bar revision 3 the lens centres are 130 mm above the ground and the board must have the emitter centre at that height, 16.0 mm below the top edge: the top edge is at 146 mm. A board of 100 mm then ends 46 mm above the ground, 16 mm above a 30 mm mat (rev N: 99 mm high). The vertical stack is: the strobe block (0 to 55 mm), the controller board with its two socket rows 25.4 mm apart and the resistor row of radar port 2 (63 to 96 mm). The radar ports could not stay below the controller board inside 100 mm, so they are at the bottom edge to the right of it.
- Width. From `../enclosure/make_enclosure.py`: baseline 250 mm, camera board 32 mm square, each camera turned 11.77 degrees toward the centre. The inner edge of each camera board is at x = +/-111.0 mm (the transforms of `make_enclosure.py`: optical centre at +/-125 mm, 10 mm in front of the camera board, board turned 11.77 degrees). The camera mounts of the bar (x beyond +/-104 mm) are the same as on bar revision 2 and stay. A camera cable plug with its wires needs 26 mm beside the board edge (`JST_BOX_L`). With the strobe on the centre line, the board edge must be at +/-(104 - 26) = +/-78 mm or less: **free width 156 mm**. The board is 150 mm: 3 mm to spare on each side. The USB-C plugs are lower than the cameras (see "Camera bar" below).

**Floorplan** (front view, millimetres from the top-left corner, y down; from `generator/positions.py`):

| Item | Position |
|---|---|
| Emitters D10 to D21 | x 60 to 90 (centres), rows at y 12.5 and 19.5; centre of the rows (75.00, 16.00) |
| Bank capacitors C3, C4 | (111.0, 15.0) and (39.0, 15.0), right and left of the emitters |
| Gate driver, MOSFET, sense resistor | below the emitter strings, x 56 to 94, y 33 to 56 |
| Flash limiter (U2 to U4), test point row, SAFE header J10, ARMED lamp D5 | left of the gate driver, x 30 to 58, y 31 to 59; J10 at (51.0, 36.4), D5 at (40.6, 32.6), TP row at y 41 |
| IR ON lamp D8, TP3 (SW) | (95.0, 24.0) and (95.0, 28.4), at the right end of the emitter strings |
| CAM A (J4), CAM C (J7) | right edge, pin 1 at (142.8, 9.5) and (142.8, 25.5); bodies x 140.9 to 149.6 |
| CAM B (J5), CAM D (J8) | left edge, pin 1 at (7.2, 3.5) and (7.2, 19.5); bodies x 0.4 to 9.1 |
| 15 V USB-C input J1 | left edge, centre (3.45, 39.0); courtyard y 32.4 to 45.6; opening to the left |
| Controller board (J2, J3) | bottom left: rows at y 64.6 (J2) and 90.0 (J3), pin 1 (antenna end) at x 56.84, pin 22 (USB end) at x 3.50; USB sockets at the left edge; no copper fill under the antenna overhang (x 58.4 to 68, y 67 to 87), nothing tall right of it for 8 mm |
| Radar ports | bottom edge: J15 (RADAR 2) pin 1 at (97.0, 92.2), J14 (RADAR 1) pin 1 at (131.0, 92.2); ribbon cables go down |
| Microphone and trigger | right side below camera C, x 101 to 148, y 33 to 72; MK1 at (143.3, 56.7), its port to the front; courtyard to courtyard 39.0 mm from the bank capacitor C3 and 25.2 mm from camera port C (J7); trimmer RV1 at (127.9, 35.7) |
| Debug header J12, sync output J13 | one row above the radar ports: J12 pin 1 at (85.0, 75.0), J13 pin 1 at (109.5, 74.0) |
| Mounting holes (M3) | H1 (27.3, 5.0), H2 (122.7, 5.0): between the camera ports and the bank capacitors, 95.4 mm apart; H3 (4.5, 95.5), H4 (145.5, 95.5): bottom corners, 141.0 mm apart. Each pair is symmetrical about x = 75. No hole is behind the emitter block. |
| Fiducials | FID1 (3.0, 30.5), FID2 (147.5, 31.0), FID3 (72.0, 97.0) |

**Shading of the emitters** (`generator/shading.py`; typical part heights, not measured; distance in the board plane from the body of the nearest emitter to the courtyard of the part; angle from the emitter axis at which the top edge of the part is seen from the top of the emitter, 2.29 mm). Inside 45 degrees nothing may be in the way.

| Part | Height used | Distance | Free to |
|---|---|---|---|
| C3, C4 (1000 uF, 10 x 16 mm) | 16.0 mm | 16.3 mm | 50.0 degrees (a 20 mm can: 42.7 degrees) |
| J10 SAFE header with shunt | 9.0 mm | 14.2 mm | 64.8 degrees |
| J2, J3 with the controller board and a USB plug | 17.5 mm | 41.4 mm | 69.8 degrees |
| J12 debug header with jumper wires | 16.5 mm | 51.8 mm | 74.7 degrees |
| J6 microphone header with jumper wires | 16.5 mm | 54.7 mm | 75.4 degrees |
| RV1 trimmer | 10.0 mm | 35.4 mm | 77.7 degrees |
| J14, J15 box headers with IDC plugs | 15.0 mm | 67.1 mm | 79.3 degrees |
| J9 gain header with shunt | 9.0 mm | 36.5 mm | 79.6 degrees |
| J13 sync connector with plug | 8.0 mm | 53.6 mm | 83.9 degrees |
| MK1 microphone | 7.0 mm | 57.5 mm | 85.3 degrees |
| J4, J5, J7, J8 camera connectors with plugs | 6.0 mm | 49.0 mm | 85.7 degrees |
| J1 with its plug | 4.9 mm | 51.6 mm | 87.1 degrees |
| H1 to H4 screw heads | 3.0 mm | 27.4 mm or more | 88.5 degrees |

First layout for comparison (same script on 3b9abde): C3, C4 45.2 degrees (13.8 mm). The bank capacitors moved 2.5 mm further out for this reason. The cables of the camera ports and the USB-C plugs leave at the side edges, below the emitters only at the far edges; the radar ribbon cables leave at the bottom edge.

**Strobe loop against the first layout.** The strobe block is the same copper, moved as one piece (see "How it was made"). `loop_estimate.py` (a table of the drawing, not read from the board) gives the same values: flash loop about 8.7 nH (rev N 2.1 nH), turn-off loop about 10.2 nH (rev N 5.1 nH), drain peak about 22 V against the 40 V rating. The only change in the strobe copper: each bank capacitor is 2.5 mm further from the bus; with the microstrip formula of `loop_estimate.py` (2.5 mm wide, 1.6 mm over the plane: 0.34 nH/mm) that adds about 0.85 nH to each capacitor branch, 0.43 nH for the two in parallel, in the path that the bus ceramics C5 to C8 bypass during the fast edges.

**Camera bar (issue #321): what it needs to know.**

- Mount the board vertical, parts side to the front, emitters at the top. Top edge 146 mm above the ground when the emitter centre is level with the lenses at 130 mm. Board 150 x 100 x 1.6 mm, centred between the cameras (x = 0 at the board's x = 75).
- Holes: M3 at (27.3, 5.0), (122.7, 5.0), (4.5, 95.5), (145.5, 95.5) from the top-left corner. Distance from the hole centre to the nearest part courtyard: H1 and H2 6.1 mm (bank capacitors), H3 3.7 mm (J3), H4 4.6 mm (R63). A 7 mm post circle is clear of all parts (0.2 mm or more at H3); a 5.5 mm screw head has 0.96 mm or more.
- Through-hole leads behind the board (about 3 mm): camera connectors J4, J5, J7, J8, J2/J3 (two rows of 22), J6, J9, J10, J12, J13, J14/J15 (2 x 7), MK1, RV1, C3, C4, TP23 to TP26. J1 is surface-mount.
- Plugs: CAM A/C at the right edge (z = 146 - y: about 137 and 121 mm), CAM B/D at the left edge (about 143 and 127 mm), each needs 26 mm beside the edge (inside x = +/-104). J1 at the left edge, plug centre at z 107 mm: its plug (12.5 x 6.5 x 25 mm) ends at x = -100 mm, and its box reaches z 113.25 mm, about 4.3 mm into the height of the camera mounts (z 109 mm and up) beyond x = -104: the cable must turn to the rear before x = -104, or the bar needs a recess there. The two controller sockets are at z about 61 to 76 mm, 14.2 mm in front of the board, below the camera mounts: their plugs and cables need about 55 mm free to the left of the board.
- Radar: ribbon cables leave the bottom edge from x = +1 to +62 mm (board x 76 to 137). The IDC plugs stand about 18 mm in front of the board and the board bottom is 46 mm above the ground: a ribbon that folds straight down meets the base of the tower. It must turn sideways or forward. The K-LC2 daughterboard (issue #314) fits on the side of camera A or below the board.
- Post at H3: J3 pins 21 and 22 are 5.6 mm and 5.7 mm from the centre of H3. A cone post wider than about 8.5 mm, 3 mm behind the board, comes within about 0.5 mm of their solder joints.
- Front clearance: as on bar revision 3, 18 mm for the controller board with a USB plug.
- The camera calibration must be done again on the new bar (issue #283). The strobe position for the analysis is the centre of the rows, x = 0, level with the lenses, as on bar revision 3.

### The rev O layout

**Outline: 150 x 100 mm, two copper layers, 1.6 mm** (second layout; the first layout was 130 x 114 mm). Inside the owner's limit of 190 x 190 mm: it fits a 200 x 200 mm hot plate with 25 mm to spare at each side and 50 mm at the top and bottom. The floorplan is in "Second layout" above.

**Routing rules (route.py)**

- The back is a ground plane. Under the strobe block (the emitters, strings, buses, bank capacitors, MOSFET and gate driver) the back carries ground only.
- No track passes between two pins of the socket rows, on either layer, nor between the USB end of the rows and the left edge. Hand-soldered through-hole pins (connectors, headers, the microphone, the trimmer) keep other nets 0.7 mm further away on both layers. Fiducials keep 0.6 mm (their mask opening is 2 mm).
- Camera timing nets and /MIC_TRIG_N keep away from the gate driver. The microphone area takes only its own nets on the front.
- Second layout, after its review: /GATE_DRV has a 1 mm guard; no via and a very high cost under the controller's antenna; /R1_MCLK and /FSIN_A_CMD keep 1 mm apart; a signal net pays for track on the back; the I2C lines stay on the front where they can.

**Checks run on the finished board (18 December 2026, KiCad 10.0.8, by the fix agent of the second layout, after the corrections)**

| Check | Command | Result |
|---|---|---|
| Electrical rules | `kicad-cli sch erc --severity-all timing-strobe-board.kicad_sch` | 0 errors, 0 warnings |
| Netlist against 3b9abde | `kicad-cli sch export netlist` on both, compared part by part and net by net | identical: 197 parts, 132 nets, 489 pins |
| Design rules, schematic parity, zones as saved | `kicad-cli pcb drc --severity-all --schematic-parity timing-strobe-board.kicad_pcb` | 0 violations, 0 unconnected pads, 0 footprint errors |
| The same, zones filled again | the same with `--refill-zones` | 0 violations, 0 unconnected pads, 0 footprint errors |
| Board against the netlist, every pin | `compare.py out/board.net ../timing-strobe-board.kicad_pcb` | 489 pins, 197 parts, 0 differences |
| Courtyard overlaps and edge distances | `pcbcheck.py` | 0 issues |
| Two-layer criteria | `twolayer_check.py` | back: 662 mm of track on 44 nets (longest totals: +3V3 151 mm, +5V 84 mm, +15V 76 mm); 0 non-ground back tracks in the strobe block; back fill: the main piece and two slivers of 0.56 mm2 at the thermal relief of the ground post TP23 (each touches the TP23 pad); 97 % of a 1 mm grid over the strobe block has back fill, all in the main piece; 91 ground vias in the strobe block (first layout: 543 mm on 35 nets, 97 %, 102 vias) |
| Routing limits | `netcheck.py` | pass: /GATE_DRV 5.1 mm, nearest other copper 1.55 mm; /DRV_VDD 16.1 mm, front only; antenna area 19.0 mm front, 7.6 mm back, 0 vias; /R1_MCLK to /FSIN_A_CMD 4.63 mm; one signal net with a back chain over 10 mm (/VBANK_SNS 11.8 mm) |
| Shading | `shading.py` | 0 parts inside 45 degrees; smallest 50.0 degrees (C3, C4) |
| Printed pin lists | `finish.py` (check_pins) | 46 printed pin names agree with the netlist |
| Loop inductance (calculated) | `loop_estimate.py` | unchanged (see above) |

Track count: 2,252 segments, 670 vias. The committed board was saved after KiCad filled the zones (`run_all.sh`: `kicad-cli pcb drc --refill-zones --save-board`).

**Two layers: the result against the four criteria** (unchanged by the second layout)

1. Routed, DRC clean: **pass**.
2. Continuous ground under the strobe block: **pass** (no other net on the back there; the fill there is one piece).
3. Commutation loop not larger than rev N: **not met as written.** The loop is shorter than in rev N (D4 and C23 at the tab), but its height over the plane is 1.6 mm against 0.21 mm, so its calculated inductance is about 10 nH against about 5 nH.
4. Effect on the flash (calculated with `loop_estimate.py`, microstrip formulas, front ground fill left out on both boards so both values are high): flash current loop about 8.7 nH (rev N about 2.1 nH): current rise time constant about 14 ns (rev N 4 ns), against flashes of 1 to 40 us: **no effect**. Turn-off overshoot at the drain about 6 V (rev N about 3 V), drain peak about 22 V against the MOSFET's 40 V rating: **pass with 18 V margin**. These are estimates; nobody measured them.

Conclusion: rev O stays at two layers. This is listed as a decision for the owner: setting `LAYERS = 4` in `outline.py` and adding the inner planes in `route.py` gives the rev N stack-up again.

**Print (silkscreen)**

- All text is 1.0 mm high or more (project rule `min_text_height` 1.0 mm). Every part has its reference; 119 parts also their value, 43 the reference only (first layout: 107 and 55). Texts keep 0.4 mm apart. Where the reference and the value do not fit side by side, the value is on another side of the part, 0.7 mm or more from other texts. Where a reference could not be beside its part, a thin line joins it to the part (J12, Q1, U1). The values of C30 and C34 are printed as one note "C30, C34: 10n C0G" beside the block name FLASH LIMITER; "R101 1k", "R58 1k" and "R114 4.7k" are printed with their reference near the part. Each fuse label is in line with its fuse.
- Orientation mark: "THIS EDGE UP" with arrows at the top edge on each side of the emitters, and "TOP EDGE: THIS EDGE UP (EMITTERS AT THE TOP)" on the back.
- The IR caution "INVISIBLE 850 nm IR: DO NOT STARE, USE A CAMERA" along the top edge above the emitters.
- SAFE header J10: a bar under pins 1 (ARM) and 2 (GND) with the word SAFE at its end, and PARK at pin 3; the stock outline of the footprint (a box round pins 2 and 3) is removed. The back has the bar, SAFE and PARK too, and the names of the through-hole connectors.
- FlopShot artwork: 30 mm wide on the front, right of the controller's antenna end, with "TIMING + STROBE REV O 2026-12" below it (at 30 mm the thinnest lines of the artwork are 0.17 mm; only the slices of the ball, which touch and print as one disc, are narrower); 54 mm wide on the back, clear of the through-hole pads. Source: `generator/logo.py` and `generator/art/flopshot-logo.json` (the 47 polygons of the back artwork of the rev N board, made by `brand.py` with Montserrat, SIL Open Font License; turned to the front view; total area 279.76 mm2 against 279.76 mm2 in the rev N file; a preview is `generator/art/flopshot-logo-preview.png`, compared by eye with `archive/rev-N/preview-back-rev-N.png`). A footprint `GolfSim.pretty/FlopShot_Logo.kicad_mod` (30 mm; do not use it smaller than 30 mm) is for use by hand; the board does not use it. The back says "TIMING + STROBE REV O 2026-12 - TWO LAYERS" (no "NOT BUILT" text on either side).
- Pin lists are made from the netlist, not typed: the camera and radar port pin lists on the back ("RADAR PORTS: 1 +15V_EXP 2 GND 3 GND 4 +5V 5 +3V3 6 GND 7 MCLK 8 GND 9 BCLK 10 WS 11 DATA 12 GND 13 SDA 14 SCL"), and the names beside the header pins on the front. `finish.py` stops with an error if a printed pin list differs from the netlist (the first layout printed the old radar pinout on the back).
- The controller board text: ESP32-S3 BOARD, DEVKITC-1 PIN ORDER, ROWS 25.4 MM APART (N16R8 MODULE), "< USB END" and "ANTENNA END >"; the controller pin numbers along both socket rows; block names; connector and pin names; test point names.
- Dashed boxes with OPTIONAL round cameras C and D, each radar port and the sync output. The box of camera D has the word OPTIONAL only (no room for its full name). The radar resistors at the controller pins (R40, R43, R44, R100, R45 to R48, R61, R62) are outside the boxes and have no note on the board (no room): the assembly guide and the kit list name them. The test point TP31 shows no number (no room; it is the STROBE test point of camera D, beside R114).

Pictures: `docs/preview-front.png` and `docs/preview-back.png` (with parts, KiCad's 3D renderer), `docs/board-front.png` and `docs/board-back.png` (bare board). The build agent looked at the front and the back: no print on pads (the DRC agrees), the values beside their parts, the optional boxes round their parts, the artwork the right way round on both sides.

### Ordering rev O (files in `fab/rev-O/`)

- Bare boards only: Gerbers and drill files for a two-layer board, 150 x 100 mm, and a front stencil (`F_Paste`). No assembly service. See `fab/rev-O/README.txt`.
- `fab/rev-O/kit-parts-list.csv`: 65 lines after the header, one for each LCSC number, with the quantity for one board, stock, and the order quantity, unit price and line cost for 1, 2 and 5 boards at the price step of that quantity (LCSC product data, read on 17 and 18 December 2026). The column "Optional sections" names the parts that can stay out. The kit adds 3 shunts, 4 JST PH housings with 16 contacts (one cable plug for each camera port) and 4 keyed IDC sockets for the radar ribbon cables. Every line has an LCSC number. Low stock on the read date: MK1 (125), U2 (388), U4 (180). R21 is now C25301 (2.2 ohm 5 %, in stock; C17521 had none).
- `docs/bom.csv`: the parts list grouped by value and footprint, with the LCSC number.
- `fab/rev-O/placement-smd-front.csv`: positions of the surface-mount parts in millimetres from the upper-left corner of the board (x to the right, y down), as an aid for hand placement.

**Cost: rev N as ordered against rev O as a kit** (corrected after the review)

The rev N order cost $150.39 (JLCPCB quote of 6 December 2026, Economic assembly, without shipping). It contains five bare boards and the assembly of some of them with their surface-mount parts. **The number of assembled boards in that order is not recorded in this repository.** Thus a cost per rev N board cannot be given, and this file does not say that rev O is cheaper per board. The table gives the rev O cost for 2 and 5 boards, to compare with the rev N order if its quantity is known.

| Item | Rev O, 2 boards | Rev O, 5 boards | Source |
|---|---|---|---|
| Bare boards (5 pieces is the smallest order) | **estimate $5 to $15** | **estimate $5 to $15** | Not quoted. JLCPCB's $2 price is for 2 layers up to 100 x 100 mm only (JLCPCB help page, read 17 December 2026); larger boards are priced by area. |
| Stencil (front) | **estimate $7 to $10** | **estimate $7 to $10** | Not quoted. |
| Kit, all sections | $71.90 | $124.75 | `fab/rev-O/kit-parts-list.csv`: LCSC price at the price step of the ordered quantity, at least LCSC's minimum order (LCSC product data, read on 17 and 18 December 2026). The emitters are $1.10 each at 24 pieces, $0.97 at 60. |
| Kit, without the optional sections | $66.66 | $116.53 | Same file. |
| Kit for 1 board (for reference) | $53.74 all sections, $48.82 without the optional sections | | Same file. |
| K-LC2 daughterboard (issue #314) | **about $46 to $54 for one; $36 to $43 each for two** | | `../radar-daughterboard-klc2/README.md`, "Parts and cost": LCSC kit $10.00 (1 board) or $11.68 (2 boards), K-LC2 module about $25 to $30 (Digi-Key $25.21, 18 December 2026), ribbon cable about $2, estimates for its bare boards ($2) and stencil ($7 to $10). Designed, not built. |
| Shipping (LCSC and the board maker) | not known | not known | Not looked up. |
| **Total, estimate (without the radar and shipping)** | **about $84 to $97** (about $42 to $49 for each board) | **about $137 to $150** (about $27 to $30 for each board) | Contains the two estimates above. |
| Rev N, for comparison | $150.39 for the order, quantity of assembled boards not recorded; plus the hand-fitted parts and shipping | | JLCPCB quote of 6 December 2026. |

The rev O figures are for a builder who already has the tools. A hot plate, a stencil holder and paste add to the first build. The rev N order also contained the radar circuit (not the module).

### What rev O does not know yet

- Three independent reviewers examined the first layout of rev O and two independent reviewers examined the second layout (pull request #315, 18 December 2026); their corrections are in the board. Nobody has built or measured rev O. Every value is calculated.
- The checks were run by the build agent in KiCad 10.0.8, not by the owner.
- Footprints not compared with a real part or its drawing: the electret capsule (pin spacing taken from LCSC's data, 1.9 mm; the footprint has 2.0 mm with 1.0 mm holes), the GCT USB4135 (KiCad's own footprint; GCT's drawing USB4135 revision A2 was read: all pads surface-mount, no pegs and no holes, CC pads 1.0 mm apart, in agreement with the footprint; the pad widths were not compared one by one), the 2 x 7 box header (KiCad's footprint; LCSC does not state that C132432 is a vertical shrouded header: its 8.8 mm height suggests it), the 3296W trimmer clone (BOCHEN, KiCad's Bourns footprint).
- The bank capacitor C48935382: LCSC's data gives 16 mm in two fields and 20 mm in its description. In the second layout a 20 mm can shades the beam beyond 42.7 degrees off axis (16 mm: free to 50.0 degrees). CapXon KF102M025G160A (C89783, 10 x 16 mm) is an alternative.
- The radar ports: no daughterboard is built. The K-LC2 daughterboard is designed (`../radar-daughterboard-klc2/`). A K-LC7 board needs a 4-channel converter with a TDM frame of 128 BCLK periods or less (the ESP-IDF limit for the ESP32-S3); the candidates found are leadless. K-LC2 and K-LC7 at the same time are not proven (`../docs/radar-expansion-header.md`, section 8).
- GPIO47 (RADAR 2 MCLK): Espressif's boards use GPIO48 or GPIO38 for the RGB LED. If a clone has its LED on GPIO47, the LED shows random colours while RADAR 2 runs. Not checked on the owner's board.
- The hot plate profile in the assembly guide is a general profile. The emitters allow one reflow at 245 C for 10 s at most.
- The microphone trigger thresholds with the electret capsule are calculated from its nominal sensitivity (-42 dB). Capsules vary by +/- 3 dB.
- The tracks were placed by a script. Nobody has looked at each track. Some tracks run under the antenna overhang of the controller board (the copper fill does not).
- Second layout: no camera bar exists for it (issue #321). The plug and cable spaces at the left edge are calculated from the enclosure script's plug sizes, not tried with real plugs.
- Known items, no design change (review of pull request #315): the shading of the bank capacitors is removed in the second layout (they moved 2.5 mm out; 50 degrees free); the net names CC1 and CC2 at U10 are the opposite of the CH224A pin names (no effect: the two pins do the same job); the pin order of the outer row of the controller board (J3) comes from the seller's sheet and must be checked on the real board before an order; U2 must see a clean supply ramp at power-up (from the controller board's 3.3 V regulator); a pulse of a one-shot at power-up cannot fire the strobe, because ARM is low (R32) and clears U2A.
- U2 has no second source in SOIC-16 at LCSC (18 December 2026). Nexperia's 74LV123 uses a different timing constant (K about 0.45 at 3.3 V for Cext above 10 nF, against 0.90 to 1.10 for TI's SN74LV123A): with it, R33, R35, C30 and C34 must be calculated again. Do not substitute it without that calculation.



### What changed from rev M (rev N)

Rev N is the answer to the design review of rev M (`docs/design-review-rev-M.md`). It takes every item of the review except one: R2 and R3 stay at 68 ohm, by the owner's decision. The board was placed and routed again, so the copper is new. The size, the mounting holes, the connectors and the emitters are where they were.

**The placement file was wrong in rev M. Do not use `fab/rev-M/`.**

The review compared the placement file with JLCPCB's own footprint for each part number. Seven parts were turned wrongly and three were off centre.

| Part | Rev M file | Rev N file | In rev M |
|---|---|---|---|
| C3, C4 (1000 uF bank capacitors) | 180, 0 | 0, 180 | Both reversed |
| J4, J5 (camera sockets) | -90, 90 | 90, 270 | Half a turn out, opening inward |
| U1 (gate driver), U3 (limiter gate) | 180 | 270 | Quarter turn out |
| RV1 (trimmer) | 0 | 270 | Quarter turn out |
| Q1, U14 (TO-252) | | moved 1.89 mm | Off centre, toward the tab |
| J1 (USB-C socket) | | moved 1.43 mm | Off centre, toward the edge |

- **Cause:** `jlcfab.py` corrected rotations by package name. JLCPCB has several footprints per package, drawn in different orientations and with different origins. For the bank capacitor, JLCPCB's footprint has the positive pad on the same side as KiCad's, so the usual half turn for electrolytic cans reversed it.
- **Fix:** the corrections are now keyed on the JLCPCB part number (in `archive/rev-N/generator/jlcfab.py`), each worked out from JLCPCB's footprint data for that number on 6 December 2026. The script names any polarised or many-pin part that has no entry. Rev N adds one part number, D2 (C115250); the follow-up review checked its footprint.
- **Not yet done:** none of this has been seen in JLCPCB's placement preview. That is still the check that counts.
- The parts file has one line for each JLCPCB part number: 55 lines, 169 parts.

**Parts changed**

- **R102: 1 k to 470 ohm.** ARM only reached about 2.4 V against a 2.0 V threshold, because the ARMED lamp shares the node. It now reaches about 2.7 V and the lamp gets about 0.9 mA.
- **D2: SMAJ16A to SMAJ20A** (MDD, JLCPCB C115250, same footprint and orientation). On a 20 V source the SMAJ16A would conduct continuously and overheat. The SMAJ20A does not conduct at 20 V. It does not make 20 V safe for the emitters: firmware must refuse to arm when the bank reads above about 15.8 V.
- **R2 and R3 stay at 68 ohm.** The review recommended a higher value to bound continuous emission (see "Eye safety"). The owner chose to keep the recharge rate and to state the 77 mm distance as a placement rule.

**Parts added (ten, all with part numbers already on the list)**

| Part | What it does |
|---|---|
| D8 (red), R39 (1 k) | **IR ON lamp.** From the bank to the switched bus, beside the clamp diode. It lights while the switched bus is held low, which is when the emitters are lit. One 47 us flash gives at most a faint blink. A light that stays on means a fault, or firmware that flashes without end: unplug the charger. About 3.5 mA in the fault case. |
| R37, R38 (10 k) | TP8 and TP9 now read the one-shot output and the hold-off through 10 k. Nothing that touches those pads or their tracks (a probe slip, a solder bridge at the socket) can hold the limiter's internal signals. A x10 probe reads them without visible error. |
| R40 (100 ohm) | Between the converter's data output and GPIO4, in case firmware ever makes the pin an output. |
| R41 (470 ohm) | Between the comparator outputs and GPIO18, for the same reason. The pull-up R76 is on the comparator side. |
| C106, C107, C108 (100 pF C0G) | At the radar module's I, Q and VCO pins, just outside its outline: they shunt radio pickup. |
| R42 (0 ohm) | The return of the two gain legs (C83, C87) is now its own net, RAD_REF, which meets ground only here, under the module's ground pin. The flash current in the ground planes no longer appears between the module's ground and the amplifier's gain reference. |

**Parts removed**

- **TP17 (+15 V).** It was a bare pad 1.4 mm from the ARM test pad; a probe slip would have put 15 V on the limiter chips. Measure the 15 V rail at D2 (lower pad) or C1 (left pad), with TP6 as ground. For a bench supply, solder a short wire to the right pad of R2.

**Test points**

- **TP27 (new):** ARM at the controller pin, before R102. ARM can now be watched with the SAFE shunt fitted, which holds TP11 at 0 V.
- **TP3 (SW)** moved to the left end of the switched bus, beside the clamp diode: nothing bare that is not SW or VBANK lies within 3.7 mm (rev M: 1.3 mm from the sense resistor, 2.1 mm from TP4).
- **TP2 (gate)** moved up beside the gate pin: 3.9 mm from the drain tab (rev M: 1.75 mm). Its nearest neighbours are ground.
- **The limiter row** now reads, left to right: FLASH_CMD (TP7), TP10, TP8, TP9, ARM (TP11), TP27. The pad that sits 1.4 mm above a bare VBUS pad (R5) is TP9, which is behind 10 k; in rev M it was the gate signal.
- **The ARMED lamp** (D5, R36) moved from the left end of the row to the right of the logo, beside the ARM test points and the SAFE header.

**The socket row (review item: tracks beside hand-soldered pins)**

- The limiter is between the socket rows, so five nets must cross the inner row: FLASH_CMD, GATE_LOGIC, the TP8 branch, ARM and the TP9 branch.
- Each crosses on the front (the sockets are soldered from the back), drawn by hand exactly half way between two pins.
- The inner row's pads are now 1.5 mm wide along the row and 2.0 mm across it (were 1.7 mm round), so each crossing has 0.395 mm to the pad on either side (rev M: 0.23 to 0.31 mm).
- The gap for each net was chosen for what a solder bridge there could do. GATE_LOGIC runs between the two unconnected pins. FLASH_CMD runs beside its own source. ARM runs beside its own source and the bank sense line. The two test point branches are behind 10 k.
- Nothing else crosses the row between two pins, on either layer. On the back, no track or via of another net is within 1.0 mm of an inner row pad (rev M: 0.23 mm), 0.9 mm of a radar module pin, or 0.9 mm of any header pin. (Ground fill, under mask, still comes to 0.20 mm of every pin; a bridge to ground is the safe direction.)
- The 5 V rail no longer runs across the limiter between the rows. It still enters 5.6 mm at the right end to reach C42.

**Other copper**

- **Camera B trigger:** no longer under the PD controller. The front under U10 carries only its own nets; the trigger track is 4.6 mm from its nearest pad (rev M: 0.22 mm from the centre pad).
- **Decoupling:** U13 pin 4 to C97, U2 pin 8 to C31 and U5 pin 8 to C35 are now direct front tracks of 2.4, 1.8 and 1.4 mm (rev M: 16.3, 8.7 and 7.0 mm with vias). C31 and C35 moved to sit at their pins.
- **Heat:** copper added at both pads of R2 and R98 and at R3's bank pad. R3's 15 V pad has a 1.2 mm link to R2's block.
- **Sense path:** the track from the MOSFET's source to the sense resistor is 2.2 mm wide (was 1.0 mm).

**Print and solder mask**

- **SAFE header (J10):** the front shows the safe position: a bar and SAFE under pins 1 and 2, PARK at pin 3. In rev M the word SAFE spanned all three pins and the printed box enclosed the armed position.
- **IR ON** is printed at the new lamp.
- **Gain legend at J9:** 23 and 105 (the real gains), not 22 and 100.
- **Tooling holes:** the solder mask opening is now 1.448 mm, as JLCPCB asks. (The margin set on the footprint had no effect: KiCad ignores a mask margin on a pad that is on no copper layer.)
- **Schematic notes:** the radar module note said "pin row at the top"; on the board it is at the bottom. Corrected, with two other leftovers.
- Two pin names between the socket rows are printed 0.15 to 0.3 mm to one side, clear of R37 and R38.

**Corrections to earlier statements in this file**

- **A turned emitter is a short, not a reverse-biased diode.** The part's two anode pads are joined inside and the board ties two lands to the anode net, so a part turned half a turn bridges its footprint. Earlier text said a reversed string takes about 14 V in reverse; that was wrong. See open item 1 and the polarity check.
- **The emitter's underside is symmetric.** Both outer pads are 0.4 mm wide. Earlier text said the cathode pad is 0.5 mm wide; that was a misreading of the drawing.
- **USB-C power socket:** it stands 0.45 mm past the board edge, not about 1.0 mm.
- **Radar module:** its antenna face is 6.0 mm above the board and its pins come about 4.6 mm out of the back.
- **Controller board:** on 8.5 mm socket strips its underside is about 11 mm above the board, its top about 16 mm, and a plug about 17.5 mm.
- **Microphone:** centred 5.8 mm from the left edge and 58.9 mm from the top. (Earlier text said 6.3 mm; that was measured before rev M cut 0.55 mm from the left edge.)

**Rev N in numbers**

| | Rev M | Rev N |
|---|---|---|
| Parts on the board | 199 | 209 |
| Pins | 498 | 518 |
| Parts list | 73 lines, 167 parts | 83 lines, 177 parts |
| Fitted by the assembler | 159 parts | 169 parts, 55 part numbers |
| Fitted by hand | 8 | 8 |
| Track segments, vias | 1,592, 326 | 1,552, 326 |
| Track on the back | 576 mm on 23 nets | 408 mm on 23 nets |
| Parts between the socket rows | 20 | 22 |

**Checks on rev N (KiCad 7, by script)**

- Design rules 0 violations, 0 unconnected pads, 0 footprint errors; board against netlist 0 differences; schematic check 209 parts, no single-pin nets, no errors.
- Each review item above was measured on the finished board by script; the figures in this section come from those measurements.
- Placement file: every part number has a rotation entry checked against JLCPCB's footprint; the ten parts corrected in rev N are C3, C4, J1, J4, J5, U1, U3, RV1, Q1 and U14.

**Bench tools this board is now documented for**

- The owner has a bench supply, a multimeter and an 8-channel 24 MHz USB logic analyser (5 V inputs). No oscilloscope.
- Multimeter: TP1, TP3, TP11, TP18, TP27, the 15 V rail at D2 or C1, and the resting level of TP15, TP19 and TP20.
- Logic analyser: TP7 to TP10, TP11, TP27, TP12 to TP14, TP16, TP22 and J13 pin 1. Never TP1, TP2, TP3, D2 or C1 (12 to 15 V).
- Oscilloscope only: TP2 (gate) and TP4 (flash current). The first-power procedures no longer use them.
- Flash current without a scope: firmware reads the bank voltage just before one flash and 5 ms after it. A 15 A, 47 us flash takes about 0.32 V from the 2040 uF bank (calculated; pass window 0.2 to 0.55 V). It is an estimate: the capacitors are 20 % parts, and nobody has tried it.
- The limiter's 47 us cap is checked with the 15 V supply unplugged: firmware holds the flash command high for 1 ms and the analyser shows the pulse at TP10 end on its own.

**Follow-up review of rev N (6 December 2026)**

Three independent reviewers looked at the changed parts, the new copper and the JLCPCB files: `docs/design-review-rev-N.md`. No blocker and no major finding. The placement file is right for all 169 parts. The review recommended one more layout pass: the gate driver's input pad (C103) is 0.60 mm from a 12 V pad (C20), where one bridge or probe slip would light the emitters continuously.

**Decision (owner, 6 December 2026): no further layout pass. Rev N is ordered as it stands.** The spacing matters only with a solder bridge at assembly or a probe slip under power, rev M had the same spacing, and another routing pass has its own risk. The first-power procedure covers it: a resistance check at R34 before power, the IR ON lamp and the TP1 voltage at the first 15 V, and the driver supply measured at R101, never at C20. The items of sections A and B of the report stay listed for a later revision.

**What rev N does not know yet**

- Do not use "Update footprints from library" or "Update symbols from library" in KiCad: the oval pads of J2 exist only in the board file, and the symbols are stored in the schematic.
- JLCPCB's placement preview was checked on 6 December 2026 from the owner's captures: the emitters, the bank capacitors, the three sockets, Q1 and U14, every IC's pin 1, every diode and the two lamps were right.
- Stock: JLCPCB had every line on 6 December 2026. The thin ones were the gate driver U1 (C2676982, 22 pieces), the camera sockets (C265102, 90 to 140) and the emitters (1,030). An earlier "none" for the USB-C and camera sockets was LCSC's warehouse, not JLCPCB's. Check at upload. Do not let an order go ahead without a part.
- **Ordered with Economic assembly.** Economic reflows at 255 +/- 5 C (JLCPCB's capability table); the emitters are rated for 245 C for 10 s. The review recommended Standard (240 +/- 5 C). The owner chose Economic for the price and accepted the risk to the emitters. See "Ordering".
- The tracks were placed by script, as before. The router needed help in the limiter block: the crossings, three supply links and the hold-off timing node are drawn by hand in `pcbgen.py`.
- Everything in "What rev M does not know yet" below still applies.

### What changed from rev L (rev M)

Rev M is the rev L circuit on a smaller board: 99 x 99 mm (rev L: 100 x 103 mm). The netlist is the same, pin for pin. The parts list and the assembly files list the same 199 parts. Only places, tracks and print changed.

**Where the 4 mm of height came from**

- The flash limiter (U2, U3, U4, U5 and the resistors and capacitors around them) moved from beside the debug header to the space under the controller board, between its two socket strips. It sits beside the flash and arm pins (GPIO8, GPIO9), which it reads. The tallest part there is 1.45 mm (SOT-23); a controller board on socket strips stands about 8.5 mm above the board.
- The limiter's test points did not move with it: TP7, TP8 and TP9 are still in the test point row, so the limiter can be probed with the controller fitted. The parts themselves cannot be reached with the controller fitted.
- The ARMED lamp (D5, R36) left the limiter group. It is now at the left end of the test point row, in the open.
- The space the limiter left is what was taken out. Everything below the controller moved up 4 mm, except the radar chain and the microphone: the test point row, the SAFE header, the sync header, the USB-C and power delivery block, the MOSFET and its driver, the whole strobe loop, the camera connectors, the bank capacitors and the bottom holes.
- The radar converter (U13) did not move. It did not block anything.
- The microphone block moved 2.2 mm to the left, to clear the sense resistor R23, which came up beside it. J6 is now 2 mm from the left edge, so its legends are on its inner side (front: INT; back: 3V3, SIG, INT, GND).

**Where the 1 mm of width came from**

- 0.55 mm was cut from the left edge and 0.45 mm from the right. No part moved for this.
- The nearest pads to the new edges are the camera connectors' mounting pads: 0.85 mm on the left (J4), 0.95 mm on the right (J5).
- The USB-C receptacle now stands about 1.0 mm past the right edge (rev L: about 0.5 mm).

**Mounting holes: a rev L enclosure does not fit**

Positions are in mm from the top left corner of the board, front view.

| Hole | Rev L | Rev M |
|---|---|---|
| H1, between the radar module and the controller | 31.85, 5.0 | 31.3, 5.0 |
| H2, right edge | 96.2, 41.9 | 95.15, 39.9 |
| H3, bottom left | 4.0, 99.0 | 4.0, 95.0 |
| H4, bottom right | 96.0, 99.0 | 95.0, 95.0 |

The two bottom holes are 91 mm apart (rev L: 92 mm).

**Print**

- Front: the logo and the title (TIMING+STROBE REV M) are above the test point row, where the limiter was. The controller outline carries a short title (ESP32-S3 BOARD); the full text is on the back. The infrared caution is still on the left of the emitters, under CAM A.
- Back: DEBUG is printed beside the debug header's pin names (the mounting hole H2 is under them). SYNC is under its pin names. The test point list stops above the mounting hole H4.

**Measured on the routed board**

| | Rev L | Rev M |
|---|---|---|
| Board | 100 x 103 mm | 99 x 99 mm |
| Track segments, vias | 1,490, 322 | 1,592, 326 |
| Track on the back | 397 mm on 22 nets | 576 mm on 23 nets |
| Camera A trigger (GPIO17 to R51) | 106.9 mm, 2 vias | 95.1 mm, 2 vias |
| Camera B trigger (GPIO11 to R52) | 57.5 mm, 2 vias | 56.0 mm, no vias |
| Camera A strobe (R54 to GPIO15) | 100.0 mm, 2 vias | 98.7 mm, 3 vias |
| Camera B strobe (R56 to GPIO16) | 79.7 mm, 2 vias | 75.7 mm, 2 vias |
| Limiter output to the gate driver (GATE_LOGIC) | 66.0 mm, no vias | 86.3 mm, no vias |
| Microphone trigger to the controller | 75.4 mm, no vias | 78.7 mm, 4 vias |
| Radar I and Q into the amplifier | 15.6 and 20.9 mm, no vias | the same |
| Radar 5 V feed | 101.5 mm, 5 vias | 106.2 mm, 4 vias |

Checks on rev M (KiCad 7, by script): design rules 0 violations, 0 unconnected pads, 0 footprint errors; board against netlist 0 differences; no part outside the outline or over another; no print on a pad.

**What rev M costs**

- More track on the back: 576 mm (rev L: 397 mm). Most of the increase is the 3.3 V and 5 V feeds (116 mm and 107 mm) and the limiter's lines to its test points.
- The limiter's output to the gate driver is 20 mm longer. It is a logic level into an AC-coupled driver input; no change in behaviour is expected, and none was measured.
- The limiter now sits under the controller board. Pickup from the controller onto the limiter's timing parts was not measured. Check the 47 us limit at TP8 at first power, with the controller's radio on.
- The edges are closer to the camera connectors and the USB-C receptacle overhangs more. Neither was checked against a real part.
- An enclosure or bracket made for rev L does not fit (see the hole table).

**What rev M does not know yet**

- (Answered on 6 December 2026: rev M passed both checkers in KiCad 10.0.8, with 21 library warnings and no errors. The results are above, before "The board (rev M)".)
- The price: 99 x 99 mm is inside JLCPCB's 100 x 100 mm prototype size, but I did not get a quote.
- Everything in "What rev L does not know yet" below still applies.

### What changed from rev K (rev L)

Rev L changes the camera interface, both ways: how the board triggers the cameras and how it reads their strobe outputs. It removes the optical gate input. It removes every place where the design expected someone to change a surface-mount part by hand. And the board is 7 mm shorter: 100 x 103 mm. It follows the camera's datasheet (Innomaker U20CAM-9281M, revision 1.0), which was not to hand when the camera interface was designed. Everything else is electrically the same as rev K: a pin-by-pin comparison of the two netlists shows 31 parts removed, one pin added (J6 pin 4) and 19 pins on changed nets, and no other change.

**What the camera's datasheet says**

- **Trigger input (FSIN+ and FSIN-):** the LED of an optocoupler, with 200 ohm in series on the camera. It is not a logic input. The datasheet gives 3.3 V to 5 V for it. With 1.25 V across the LED (the datasheet's figure), that is about 10 mA at 3.3 V and about 19 mA at 5 V. The camera takes a picture on the rising edge. The datasheet's own example connects a 3.3 V controller pin straight to FSIN+, and ground to FSIN-.
- **Strobe output (STROBE+ and STROBE-):** the transistor of an optocoupler (TLP281): a switch between the two pins, closed while the shutter is open. Its saturation voltage is 0.1 V typical and 0.2 V at most at 1 mA. It needs a load to a supply; the datasheet's example is an LED and a resistor from 3.3 V.
- **Connectors:** the trigger and the strobe are two separate 2-pin headers on the camera, with a plus sign printed beside each. The cable from J4 or J5 is made by hand, and the polarity matters on both pairs.
- **Trigger mode:** the camera listens to the external trigger only after the UVC control "Focus" is switched (datasheet section 3.1), and the exposure must be set by hand.
- **Not given:** the delay from the trigger to the exposure.

**What was wrong in rev K**

- **Trigger:** rev K drove both cameras from one controller pin through two 5 V buffers (U6, U7), each with 1 k in series (R51, R52). Into a 200 ohm LED circuit that is about 3 mA: well under the 10 mA to 19 mA that the datasheet's voltage range gives.
- **Strobe:** rev K had 100 k to ground on each strobe line and its pull-ups marked "not fitted". With a switch to ground as the source, the line would have stayed at 0 V and the board would have read nothing.

**Trigger in rev L**

| Camera | Controller pin | Path |
| --- | --- | --- |
| A (J4) | GPIO17 | R51 (0 ohm link) to J4 pin 1 |
| B (J5) | GPIO11 | R52 (0 ohm link) to J5 pin 1 |

- **Current:** about 10 mA per camera at 3.3 V, less the drop in the controller's output: about 9 mA is expected. Espressif gives 40 mA typical for a pin at the strongest drive setting (ESP32-S3-WROOM-1 datasheet, table 6-3; a typical figure, not a guaranteed one). The firmware must set the two pins to that setting.
- **One pin per camera:** each pin carries one camera, and the firmware can time each camera on its own. To trigger both at the same instant, the firmware writes both pins in one register write.
- **Active level:** high. Low or floating is idle: a floating pin cannot supply the current the LED needs.
- **R51 and R52** are 0 ohm links. To lower the current, put a resistor in the trigger wire of the camera cable (nobody reworks the board).
- **What is given up:** the buffers stood between the camera cable and the controller. In rev L a wiring fault on a camera cable reaches a controller pin. The controller board is on sockets and can be replaced.

**Strobe in rev L**

| Camera | Pull-up to 3.3 V | Series resistor | Controller pin | Test point |
| --- | --- | --- | --- | --- |
| A (J4 pin 3) | R111, 4.7 k | R54, 1 k | GPIO15 (STB_A) | TP13 |
| B (J5 pin 3) | R112, 4.7 k | R56, 1 k | GPIO16 (STB_B) | TP14 |

- **Levels:** STB_A and STB_B are **low while the shutter is open** (the camera's switch pulls the line to about 0.1 V) and high when it is closed, or when no camera is connected. This is the opposite of what older sections of this file say.
- **Pull-up current:** 0.7 mA, inside the 1 mA at which the camera's datasheet gives the switch's saturation voltage.
- **Edges:** use the falling edge (shutter opens). Toshiba's TLP281 data gives about 2 us to turn on and about 40 us to turn off with a 1.9 k load; with 4.7 k the turn-off is slower again. So the rising edge (shutter closes) arrives late by some tens of microseconds.
- **No comparator:** rev K squared the signal up with an LM393 (U8) because its level was not known. With a pull-up it is already a logic signal.
- **The strobe signal does not fire the flash.** It tells the firmware when each shutter is open. The firmware decides when to flash, and the flash limiter caps what it asks for. Nothing in hardware ties the flash to the shutter.

**No surface-mount part has to be changed by hand**

The board is built by an assembler, and nobody will rework it afterwards. So rev L has no option that asks for a surface-mount part to be added, removed or swapped. What each option became:

| Option in rev K | Rev L |
| --- | --- |
| JP5, a 0 ohm link, removed to use an external microphone | J6 has four pins: 3.3 V, signal, onboard microphone, ground. A shunt on pins 2-3 selects the onboard microphone. For a module, take the shunt off and wire it to pins 1, 2 and 4. The supply pins are at the two ends, so a misplaced shunt cannot short 3.3 V to ground |
| JP6, a 0 ohm link, removed to use an external radar converter on J8 | Removed with the header J8. The onboard converter goes straight to GPIO4. The header's link has a 12 MHz clock and only reached a few centimetres, so it could not serve a remote radar |
| R24 and C22, a snubber on the switch node, fitted only if it rings | Fitted (10 ohm, 1 nF). The values are not measured |
| JP7, for a CH224K power controller | Removed. The board uses the CH224A. Its two data pins are open, as they were with JP7 unfitted |
| JP8 and R108, 5 V and a divider on the sync connector | Removed. J13 pins 3 and 4 are not connected. A cable can do either job |
| Six string links (JP1 to JP4, JP9, JP10), removed to switch a string off | Removed. Each string resistor ends directly on the switched bus. Set the brightness with the flash length in firmware |
| R51 and R52, a place to fit a resistor that lowers the trigger current | Stay as fixed links. To lower the current, put a resistor in the trigger wire of the camera cable |
| R5, R6 and R7 in the power input | Fixed design values |

Rev L leaves no surface-mount position empty. Three headers take a shunt: J6 (microphone source), J9 (microphone gain) and J10 (SAFE).

What this cannot cover: every value on the board is calculated, not measured. If a value is wrong, or if the emitters are the wrong way round, the remedy is a new board.

**Board size: 100 x 103 mm**

- The row of string links took 7 mm of the board's height. With the links gone, the string resistors, the emitters, the bank capacitors and the bottom edge all moved up by 7 mm. Nothing above the switched bus moved.
- The strobe loop is the same drawing with that row cut out: bank bus, emitters, string resistors, switched bus, MOSFET. Each string has two solder joints fewer, twelve in all.
- The clamp diode D4 moved down beside the last string resistor; it still sits between the bank branch and the switched bus.
- The two bottom mounting holes are now 99 mm from the top edge (they were at 106 mm). The two bottom tooling holes moved to the bottom edge, beside the mounting holes.
- Print that lost its place: the front logo is smaller and sits between the microphone and camera A, with a short title (TIMING+STROBE REV L); the infrared caution is on the left of the emitters, under CAM A; the test point list on the back is under the CAM B names.
- JLCPCB's low prototype price is for boards up to 100 x 100 mm; one of its help pages gives 102 x 102 mm. At 103 mm the board is still over both. I did not get a quote.

**Removed**

- Trigger: U6, U7, C50, C51, R50, and the unfitted positions R109 and R110.
- Strobe: U8, R53, R55, R57, R58, R59, R60, C52, C53.
- Optical gate input: J7, R80, R81. GPIO11, which read the gate, is now the trigger of camera B. Pin 3 of the sync connector J13, which carried the gate signal, is not connected. The side radar is the trigger now; there was no plan to fit a gate.
- Options: JP5, JP6, JP7, JP8, R108, the header J8 and the six string links JP1 to JP4, JP9 and JP10 (see the table above).

**Placement and routing**

- Each camera's parts are in line with the pins of its socket. Trigger: socket pin 1, test point, link. Strobe: socket pin 3, series resistor, test point, with the pull-up beside the series resistor.
- The centre of the board, where the comparator stood, is empty. So is the strip under the controller's I2S pins, where J8 stood.
- J6 moved up one pitch, so that the shunt on its pins 2-3 is clear of the microphone.
- The board was routed again. 199 parts, 1,490 track segments, 322 vias, no open connection.
- New step in the build: `dangle.py` removes a track stub of 0.1 mm that the router sometimes leaves with a free end. It uses KiCad's own connectivity test. This run needed none removed.

| Net | Rev K | Rev L |
| --- | --- | --- |
| Camera trigger, controller to camera A link | 163 mm, 6 vias (both cameras) | 107 mm, 2 vias |
| Camera trigger, controller to camera B link | (same net) | 58 mm, 2 vias |
| Trigger, link to camera socket A / B | not measured | 6.5 mm, 0 vias / 8.8 mm, 2 vias |
| Strobe, camera socket to the series resistor A / B | 83 mm, 4 vias / 57 mm, 2 vias (to the comparator) | 6.4 mm / 6.4 mm, 0 vias |
| Strobe, series resistor to the controller A / B | (comparator output, not measured) | 100 mm, 2 vias / 80 mm, 2 vias |
| Radar input I / Q | 15.6 mm / 20.9 mm, 0 vias | 15.4 mm / 20.9 mm, 0 vias |
| Converter clock (two parts) | 5.7 mm + 3.4 mm, 0 vias | the same |
| Flash gate, limiter to driver | 70 mm, 0 vias | 66 mm, 0 vias |
| Microphone trigger to the controller | 78 mm, 2 vias | 75 mm, 0 vias |
| Track on the back, all nets | 632 mm | 397 mm |

**Counts**

| | Rev K | Rev L |
| --- | --- | --- |
| Parts in the schematic | 230 | 199 |
| Parts list | 87 lines, 198 parts | 73 lines, 167 parts |
| Fitted by the assembler | 69 lines, 179 parts | 65 lines, 159 parts |
| Fitted by hand | 10 | 8 |
| Positions left empty | 8 lines, 9 parts | none |

The camera interface resistors (R51 and R52; R54 and R56; R111 and R112) carry their own notes and are listed apart from other resistors of the same value. They are the same JLCPCB parts.

**What rev L does not know yet**

- Whether 9 mA triggers the camera. The datasheet's own example is a 3.3 V pin with no resistor, which is the same circuit.
- The delay from the trigger to the exposure. The board can measure it at first power: the time from the trigger pin to the falling edge on STB_A or STB_B.
- Rev L has not been checked in KiCad 10.
- Everything in "What rev K does not know yet" below still applies.

### What changed from rev J (rev K)

Rev K changes the controller to an ESP32-S3 development board and places the board again around it. The strobe circuit, the flash limiter, the microphone stage, the radar chain and the 15 V input are electrically the same as in rev J.

**Controller**

- **Part:** an ESP32-S3 development board with the DevKitC-1 pin order: two rows of 22 pins, rows 25.4 mm apart (measured on the board in hand), ESP32-S3-WROOM-1 N16R8 module (16 MB flash, 8 MB PSRAM), two USB-C sockets. It plugs into two 1x22 socket strips (J2, J3).
- **Why:** two processor cores and a floating point unit for the radar signal, which is the first trigger; 33 pins on its headers against 13, of which 22 have no boot, USB, UART, LED or PSRAM job; four pulse-train outputs and four inputs, and capture timers that stamp an edge to 12.5 ns.
- **Position:** along the top edge, antenna end to the left, both USB sockets at the right edge. Socket pin 22 (the USB end) is 2.54 mm from the right edge, so the sockets stand a little proud of the board.
- **Pins:** every signal is on the inner row (J2), the row that faces into the board. Each signal leaves the row beside the block that uses it. The outer row (J3) is ground only.

| Pin | Signal | Note |
| --- | --- | --- |
| GPIO4 | I2S data in | From the radar converter (rev K: through link JP6; rev L: direct) |
| GPIO5 | I2S bit clock | |
| GPIO6 | I2S word clock | |
| GPIO7 | Converter master clock, 12.288 MHz | Through R100 |
| GPIO15 | Camera A STROBE in | Rev K: from the comparator. Rev L: through R54, low while the shutter is open |
| GPIO16 | Camera B STROBE in | Rev K: from the comparator. Rev L: through R56, low while the shutter is open |
| GPIO17 | Camera trigger out | Rev K: to both camera buffers. Rev L: camera A trigger, direct |
| GPIO18 | Microphone trigger in | Input only: this pin can glitch high at power-up |
| GPIO8 | Flash out | To the flash limiter |
| GPIO9 | ARM out | Through R102 |
| GPIO10 | Bank voltage, x 0.130 | ADC1 channel 9 |
| GPIO11 | Optical gate in | Rev K only. Rev L: camera B trigger, direct |
| GPIO12, GPIO13, GPIO14 | Debug header J12 | |

- **Pins not used:** the boot pins (GPIO0, 3, 45, 46), the USB pins (GPIO19, 20), the PSRAM pins (GPIO35 to 37), the LED pins (GPIO38, 47, 48: which one drives the RGB LED differs between board versions) and the UART pins (TX, RX).
- **Power-up:** the flash, ARM and camera trigger outputs are on pins that Espressif lists with a low-level glitch only at power-up. ARM is also pulled low on the board.
- **Removed:** the IO0 SEL header J11 (the optical gate and the bank voltage each have a pin now), the boot-pin pull-up R99, the two pull-up positions R105 and R106, and test point TP21.
- **Headers:** RADAR (J8) is now 5V, 3V3, GND, DIN, BCLK, WS; pins 2, 4, 5 and 6 sit directly under the controller pins they connect to. DEBUG (J12) is now 3V3, GPIO12, GPIO13, GPIO14, GND, GND; pins 2 to 4 sit under their controller pins.

**Placement**

- **Board size:** 100 x 110 mm (rev J: 100 x 100 mm). The controller board is about 57 mm long, against 23 mm for the SuperMini. The microphone stage under the radar chain sets the height.
- **Radar chain:** top-left corner: module, amplifier and regulator under its pins, converter beside the amplifier and under the controller's I2S pins. This is the corner furthest from the strobe switch. The module and its amplifier are the rev J arrangement turned 180 degrees as one piece.
- **Strobe:** the rev J strobe block turned 180 degrees as one piece. The emitters are now at the bottom centre, the bank capacitors in the bottom corners, the MOSFET in the centre above the switched bus. Its hand-drawn copper is the same.
- **Cables:** the controller's two USB sockets and the 15 V USB-C socket are all on the right edge. Camera A is on the left edge and camera B on the right edge, opposite each other, 79.5 mm from the top.
- **Flash limiter:** under the controller's flash and ARM pins. Its output runs down the centre to the gate driver.
- **Microphone stage:** left, under the radar chain.
- **Headers a person uses:** RADAR and DEBUG under the controller; GATE and SYNC in the centre; SAFE at the end of the test point row.
- **Mounting holes:** the two bottom corners, one between the radar module and the controller (31.9 mm from the left, 5 mm from the top) and one on the right edge 41.9 mm from the top. The top corners are taken by the radar module and the controller.

**Routing rules changed in `generator/route.py`**

- **A rule that was wrong in rev J:** the area around the MOSFET let through every net whose name starts with "/STR". That was meant for the string nets, but it also matched the camera STROBE nets. Rev K names the string nets one by one. On the first rev K run a camera STROBE track ran beside the switched bus; it does not now.
- The radar input tracks, the amplifier outputs and the gate signal are never taken up to let another net through.
- The I2S pins (controller socket, RADAR header, clock resistor) are an area of their own on the front.
- One supply link in the radar corner is drawn by hand: the 5 V for the amplifier's bias divider crosses under the two radar input tracks on the back, so no routed track crosses them on the front.

**Measured on the two boards** (`measure.py`; its last version is in `archive/rev-N/generator/`)

| Net | Rev J | Rev K |
| --- | --- | --- |
| Radar I input | 16 mm, 0 vias | 16 mm, 0 vias |
| Radar Q input | 21 mm, 0 vias | 21 mm, 0 vias |
| Converter master clock (both sides of R100) | 28 mm, 1 via | 9 mm, 0 vias |
| Gate driver output to gate | 12 mm, 0 vias | 12 mm, 0 vias |
| Flash signal (limiter to driver, sync buffer, test point) | 101 mm, 6 vias | 70 mm, 0 vias |
| Amplifier outputs to converter | 28 mm and 55 mm, 0 vias | 18 mm and 33 mm, 0 vias |
| Camera trigger command (controller to both buffers) | 234 mm, 4 vias | 163 mm, 6 vias |
| Camera STROBE inputs to the comparator | 135 mm and 88 mm | 83 mm and 57 mm |
| Microphone trigger to the controller | 58 mm, 3 vias | 78 mm, 2 vias |
| Track on the back, all nets | 1,016 mm | 632 mm |

One figure is worse: the microphone trigger is longer, because the microphone stage is on the left and its controller pin is on the right of the converter. It is a logic signal.

**What rev K does not know yet**

- The controller board's outline was taken from a photograph: about 57 x 28 mm, the last pin about 1.5 mm from the USB end. Only the row spacing was measured. Measure the length and the distance from the last pin to the USB end before the order. (Measured on 6 December 2026: see open item 15.)
- The pin order agrees, pin for pin, with the seller's pinout sheet for the N16R8 board (checked on 6 December 2026) and, for the outer row, with a photograph of a real board. It has not been read off the inner row of a real board.
- The seller's sheets show two variants with the same pin order. With a CH343P bridge (the variant in the photograph), the ESP32-S3's own USB socket is on the GPIO14 side: the lower of the two sockets on the right edge. With a CP2102 bridge the two sockets are swapped. The board takes either.
- The antenna end of the controller board reaches about 6 mm past its last pins, 8.5 mm above this board. No part stands under it.

### What changed from rev H (rev J)

Rev J has two more emitters, and its placement was made again from the start. Rev A to rev H each added to the placement before it; rev J does not start from that. Each functional group (for example the microphone stage, or the radar amplifier) keeps the arrangement of parts around its IC that rev H had, because the IC's pins fix that arrangement. Where each group sits, which way it faces and what it sits next to are new. `generator/pcbgen.py` gives the rules at its top.

**Circuit**

- **Emitter count:** twelve JNJ-3838JID0113B90/42mil in six strings of two (rev H: ten in five). The new string is D20, D21, R15 and link JP10. String current is unchanged: about 2.46 A typical, 2.9 A at the worst corner, against the 3 A pulse rating.
- **Light output:** about 21 W/sr on axis for the twelve emitters at the typical point (calculated, and extrapolated above 1 A as before). Rev H: 17.5 W/sr. Rev G: 18.8 W/sr.
- **Flash current:** about 14.8 A in total at the typical point, 17.3 A at the worst corner (rev H: 12.3 A and 14.4 A). The MOSFET is rated 50 A. TP4 gives 10 mV per amp: expect about 150 mV.
- **Bank droop in a burst:** each flash takes charge from the 2000 uF bank, and the bank does not recharge between flashes that are 300 us apart. Calculated: the tenth flash of a burst has about 91 % of the current of the first with 12 us flashes, and about 70 % with 47 us flashes (rev H: 93 % and 74 %).
- **Radar channels:** Q now uses the first amplifier (U12 pins 1 to 3) and the converter's left input; I uses the second amplifier and the right input. The module's Q pin is the left one and its I pin the right one, so the two input tracks now reach the amplifier without crossing. Firmware must read Q on the left channel and I on the right.

**Placement**

- **Cables:** camera A on the left edge and camera B on the right edge, exactly opposite each other, 36 mm from the top. The 15 V USB-C socket and the controller's USB socket are both on the bottom edge. No connector with a cable sits beside the emitters.
- **Controller socket:** bottom centre. The module's USB end is level with the board's bottom edge, so its socket stands proud of the board and no cable crosses the board (rev H: the cable crossed the bottom 30 mm, over the radar amplifier).
- **Strobe:** bank capacitors in the two top corners, the bus between them, six strings hanging from it, the switched bus under the links. The MOSFET now sits in the centre directly under the switched bus with its tab against the bus (rev H: at the right end of the bus). The gate driver is to its left, the sense resistor to its right.
- **Control path:** straight up the centre: controller, converter, flash limiter, gate driver, MOSFET.
- **Radar chain:** module on the right edge, its amplifier directly above its pins, its regulator beside its supply pin. The two module output tracks are 16 mm and 21 mm long, on the front, with no vias (rev H: 82 mm and 29 mm, with two vias each).
- **Microphone stage:** left centre. This group is where it was in rev H; the analysis put it in the same place.
- **Power input:** bottom left, turned a quarter turn so the socket faces down.
- **Headers a person uses:** GATE, IO0 SEL, RADAR and SYNC in a group left of the controller; SAFE and DEBUG right of it.
- **Sync output:** the buffer U15 and its series resistor now sit at the flash limiter, so only the buffered signal travels to the connector.
- **Board size:** still 100 x 100 mm. The top band needs about 94 mm of width (two 10 mm capacitors and six strings), and the bottom row needs the same (power input, headers, controller, radar module). The height is the strobe (51 mm), the flash limiter (16 mm), the converter (9 mm) and the controller (23 mm). A smaller board would need parts on the back.

**Routing rules added in `generator/route.py`**

- On the front, the area of each analog group (radar chain, microphone stage, converter), the area around the MOSFET and the area under the radar module carry only that group's own nets. Other nets cross on the back, with the two ground planes between. Measured on the finished board: 0.9 mm of the ARM net (at the SAFE header pin), 0.8 mm of two nets at the edge of the microphone area and 2.7 mm of two flash limiter nets at the edge of the MOSFET area; nothing else.
- The camera timing nets keep away from the gate driver on both layers.
- A track within 2 mm of the board edge costs four times as much, so tracks do not run along the edge.
- The radar inputs, the amplifier outputs, the flash signal, ARM and the converter clock are routed first, so they get the direct paths.

**Measured on the two boards** (`measure.py`; its last version is in `archive/rev-N/generator/`)

| Net | Rev H | Rev J |
| --- | --- | --- |
| Radar I input | 82 mm, 2 vias | 16 mm, 0 vias |
| Radar Q input | 29 mm, 2 vias | 21 mm, 0 vias |
| Converter master clock | 37 mm, 2 vias | 19 mm, 0 vias |
| Gate driver output to gate | 11 mm, 0 vias | 12 mm, 0 vias |
| Flash signal (limiter to driver, sync buffer, test point) | 131 mm, 7 vias | 101 mm, 6 vias |
| Amplifier outputs to converter | 9 mm and 26 mm, 0 vias | 28 mm and 55 mm, 0 vias |
| Camera trigger command (controller to both buffers) | 171 mm, 13 vias | 234 mm, 4 vias |

Two figures are worse. The amplifier outputs are longer, because the amplifier's inputs face the module and its outputs face away from the converter; they are low-impedance signals after a gain of 101. The camera trigger command is longer, because the controller is now at the bottom edge and the two camera connectors are 36 mm from the top; its two branches differ by about 65 mm, which is about 0.4 ns.


### Eye safety

**Placement warning.** In a fault (the switch stuck on, or firmware that flashes without end), the emitters stay lit. The infrared cannot be seen; in rev N the red IR ON lamp (D8) on the board lights. They could then be dangerous to the eye if you look at them from within 77 mm. At 50 mm the limit for the cornea and lens is passed after 6 to 11 minutes of looking; at 20 mm, after about one to two minutes. This is unlikely, but factor it into where you put the unit: place it so that nobody, in particular a child or a pet, can bring their eyes that close to the emitters, and do not leave it powered unattended. The owner chose to keep R2 and R3 at 68 ohm in rev N; a higher value would shorten the distance and slow the recharge.

Calculated on 5 December 2026 with the method of OSRAM application note AN090 (IEC 62471:2006, infrared). Inputs: the JNJ data sheet (720 mW/sr typical at 1 A; the brightest part assumed 30 % above typical, because the data sheet gives no maximum), the bare chip size (1.07 mm square) as the apparent source, and the hardware limits of this board. `generator/eye_safety_revJ.py` prints the numbers for twelve emitters. Rev K to rev N have the same emitters, currents and limits, so the result is the same. The review of rev M repeated the calculation independently and got the same figures (2.3 % against 2.2 % for one flash at 100 mm; the same 60 W/m2 and 77 mm for the fault).

- **One flash, worst corner (2.9 A, brightest part):** 1.1 % of the retinal limit at 200 mm from the board, 2.2 % at 100 mm.
- **Fastest burst the hardware allows:** 0.6 % of the retinal limit at 200 mm, 1.3 % at 100 mm.
- **Fault: switch stuck on, or firmware that retriggers without end.** R2 and R3 hold the total emitter current near 0.3 A. Cornea: 15 W/m2 at 200 mm and 60 W/m2 at 100 mm, against a limit of 100 W/m2 for long exposure. The limit is reached at about 77 mm. Retina: about 5 % of the long-exposure limit with equal string currents; up to about 25 % at 100 mm if one string took all the current.
- **Normal use:** less than 0.4 W/m2 at the cornea at 100 mm (shots only). `docs/safety.md` (repository root), sections 2.3 to 2.6, gives the results with the watch flashes, the calibration flashes and shots of 32 flashes.
- **Result:** the same as for rev G and rev H. One flash is set by one emitter, which has not changed, and the fault case is set by R2 and R3, not by the number of emitters. The enclosure must keep faces at least 100 mm from the emitters; inside 77 mm the fault case passes the limit. R2 and R3 are the parts that make the fault case safe: do not lower their value.
- **Limits of this result:** it is a calculation from one data sheet. The apparent source size and the output above 1 A are not in the data sheet. No measurement was made.

### What changed from rev G (rev H)

Rev H changes the emitters and nothing else in the circuit. The reason: JLCPCB had 4 of the OSRAM SFH 4715AS A01 in stock, and the JNJ part is in stock there at about a fifth of the price.

- **Emitters:** ten JNJ-3838JID0113B90/42mil (JLCPCB C19185848) in place of eight SFH 4715AS A01. 850 nm class (peak 855 nm), two junctions, 3.8 x 3.8 mm, 90 degree beam. Rated 1 A continuous and 3 A pulsed (100 us, 10 % duty).
- **Strings:** five strings of two (was four). The new string is D18, D19, R14 and link JP9.
- **Current:** R10 to R14 are 3.0 ohm (was 2.4 ohm), RESI MFCR2512F3R00Q9R, C42415570. Calculated string current: 2.46 A with a 14.5 V bank and typical parts, 2.9 A with a 15.4 V bank and parts 0.3 V low in forward voltage, 2.1 A with parts at the data sheet's maximum forward voltage. That is 82 % of the 3 A rating at the typical point and below the rating at the worst corner. Total flash current is about 12 A, as in rev G.
- **Light:** about 17.5 W/sr on axis for the ten emitters at the typical point (10 x 0.72 W/sr per amp x 2.46 A), against about 18.8 W/sr calculated for rev G. This assumes the output rises in proportion to current above 1 A. The data sheet gives output only up to 1 A, so measure it with the cameras.
- **Footprint:** new, `LED_JNJ_3838_3P`, from JNJ's land drawing. Pad 1 is the cathode (JNJ pad 3). Pad 2 is the anode (JNJ pads 1 and 2: the centre pad and the other outer pad).
- **Layout:** five columns 6 mm apart (was four at 7 mm). The four ceramic bank capacitors C5 to C8 moved between the columns, R4 moved 0.4 mm left, and the clamp diode D4 moved 1.1 mm right. The rest of the placement is the same. The board was routed again from scratch.
- **Print:** one short bar below each emitter marks the cathode side. The two bars of rev G (for the OSRAM package marks) are gone.
- **Flash duty:** unchanged. The hardware still limits a flash to about 47 us and holds off 300 us before the next. In the fastest burst the duty is about 15 %, above the 10 % at which JNJ gives the 3 A rating. A burst lasts about 10 ms before the bank is empty, and normal use is about ten flashes per shot.

### What changed from rev F (rev G)

### What changed from rev F

Rev G carries out section A of `docs/design-review-rev-F.md`. The board was placed again where parts were added and routed again from scratch.

- **Four layers.** Front, two inner ground planes, back. On two layers the added parts could not be routed without cutting the back plane further (the best attempt left two connections open and 486 mm of track on the back). The inner planes are now unbroken apart from via holes, and the back is an ordinary track layer with a ground fill. Order it as a four-layer board; see "Ordering" below.
- **PD controller:** CH224A (JLCPCB C42459160) in place of the CH224K, which JLCPCB no longer stocks. Same footprint and pinout. Following WCH's datasheet for the A part, R5 and R6 are now 0 ohm links. R7 (56 k) still selects 15 V. JP7 is an unfitted link position between the controller's DP and DM pins.
- **Gate drive:** AC coupled, and the driver supply clamped to 12 V (see "Safety behaviour" above). The MOSFET gate is therefore driven to 12 V, not 15 V.
- **SAFE header (J10)** and series resistor R102 on ARM. Pull-downs R31, R32 and R50 are 10 k.
- **GPIO0 selector (J11):** shunt 1-2 and GPIO0 is the optical gate input as before; shunt 2-3 and GPIO0 reads the bank voltage through R103/R104 (x 0.130, so 15 V reads 1.95 V).
- **Debug header (J12):** 3V3, GND, GPIO8, GPIO9, GND, one spare pin. R105 and R106 are unfitted 4.7 k pull-up positions for I2C. The review asked for NX and HOLD here too; they are not on the header, because their tracks would not fit past the limiter. HOLD is on TP9 and NX can be probed at U3 pin 4.
- **Sync output (J13, JST PH, 4 pins, top entry):** pin 1 is the flash gate buffered to 5 V logic through U15 and R107 (470 ohm), pin 2 ground, pin 3 the raw optical gate signal, pin 4 is 5 V only if JP8 is fitted. It is there to tell a second radar unit when the strobe fires.
- **Camera interface:** R51 and R52 are 1 k. Unfitted positions R109/R110 (2 k to ground, making a divider for a 3.3 V trigger) and R111/R112 (10 k pull-ups on the strobe inputs). The connector pin names are printed on the back.
- **Test access:** new points TP17 (+15V), TP18 (radar 5 V), TP19 and TP20 (radar amplifier outputs), TP21 (master clock at the controller), TP22 (camera B trigger). TP23 to TP26 are ground posts: 2 mm pads with a 1 mm hole for a pin or wire loop, one beside each group of test points. TP5 moved.
- **Master clock:** R100 and R99 now sit at the controller pin, not at the converter.
- **Layout faults found by the review, and what the new board measures** (`measure.py`; its last version is in `archive/rev-N/generator/`):
  - Tracks other than ground under the USB-C receptacle's shell: 2 in rev F, 0 now.
  - Vias whose ring touches a pad of their own net: 125 in rev F, 2 now. The two are the thermal vias in the PD controller's centre pad, which are meant to be there. The router now keeps a via's centre at least 0.45 mm from any surface-mount pad edge (0.55 mm for fine-pitch parts), so the ring is 0.15 mm clear and the hole 0.3 mm clear.
  - Audio clock and data tracks inside the microphone amplifier or radar amplifier areas: 0 mm.
  - Camera trigger command inside the switch-node area: 0.5 mm.
  - Copper fill is pulled back to 3.5 mm from each mounting hole centre on both outer layers.
- **Tooling holes:** three 1.152 mm unplated holes (TH1 to TH3) for JLCPCB's Economic assembly.
- **Emitter print (rev G):** two short bars beside each emitter showed where the OSRAM package's two marks go. Rev H replaces them with one bar on the cathode side.
- **3.3 V tracks** are now 0.25 mm wide, down from 0.5 mm. The rail carries tens of milliamps.

### Ordering (files in `fab/rev-N/`)

**Ordered from JLCPCB on 6 December 2026, Economic assembly.** JLCPCB's match sheet showed all 55 lines on the intended part numbers and in stock (the first download showed J1 and MK1 at quantity 0; that was corrected before ordering). The order remark was a condensed form of `assembly-notes.txt`, which is longer than JLCPCB's 500 characters. A parts list and a centroid file in NextPCB's format were also made, for a price comparison only; NextPCB was not used.

- `timing-strobe-board-revN-gerbers.zip`: eleven Gerber layers and two drill files, ready to upload. The same files are loose in `gerbers/`. Layer order: `F_Cu` (.gtl), `In1_Cu` (.g2), `In2_Cu` (.g3), `B_Cu` (.gbl).
- Board options: 4 layers, 99 x 99 mm, 1.6 mm, 1 oz outer copper, the default stack-up, vias covered ("tented"; the Gerbers leave no mask opening on them).
- `jlcpcb-bom.csv` and `jlcpcb-cpl.csv`: the surface-mount parts JLCPCB fits, 55 lines (one for each JLCPCB part number) and 169 parts, top side only.
- **Assembly type: the first order used Economic.** Quotes of 6 December 2026, without shipping: Economic $150.39, Standard $222.37. Of the $72 difference, $23.70 is the bare boards (Economic keeps an $8 special offer; with Standard's edge rails the boards are $31.70) and about $48 is assembly fees (Standard charges a feeder fee of $1.55 on all 55 lines; Economic charges about $3.09 on 21 Extended lines). Economic reflows at 255 +/- 5 C, not adjustable, against the emitters' 245 C for 10 s; Standard reflows at 240 +/- 5 C and needs edge rails and fiducials. JLCPCB's system accepted the emitter on Economic, which is not a guarantee. The bank capacitors' reflow limit for their size was not pinned down. On the first boards: compare the brightness of all twelve emitters in the polarity check, and look for a domed top on C3 and C4. For a later order Standard is the safer choice.
- **Stock:** read the stock for every line when you upload. Pre-order anything missing and wait. Do not accept an order with a part left out: nobody can fit it afterwards.
- `fit-by-hand.csv`: the seven through-hole connectors and the radar module, 8 parts. The pin headers have JLCPCB numbers if you prefer to add them to the order. The two 1x22 socket strips (J2, J3) and the 1x4 header J6 have no number chosen.
- **Check every polarised part and every IC in JLCPCB's placement preview before paying.** The rotations and positions in the placement file come from JLCPCB's own footprint data for each part number (see "What changed from rev M (rev N)"). None of it has been seen in JLCPCB's preview. Look first at C3 and C4 (both "+" marks face the middle of the board), the twelve emitters (pin 3 at the top, "+" toward the bottom edge), J4 and J5 (openings outward), U1, U3 and RV1.
- **Price and size:** rev N is 99 x 99 mm. On Economic the bare 4-layer boards were $8 (special offer). Standard needs 5 mm edge rails on two edges (ask for top and bottom: the left and right edges carry connectors), which made the boards $31.70 in the quote of 6 December 2026.
- `assembly-notes.txt`: ten points for the order remark: the emitters, the bank capacitors, the camera sockets, the PD controller's centre pad, the twenty-two parts between the socket strip holes, the two red lamps, the request for Standard assembly, and stock.
- Emitters: JNJ-3838JID0113B90/42mil, C19185848. JLCPCB showed 1,030 in stock at $1.33 each on 5 December 2026; each board needs 12. String resistors: C42415570, 8,193 in stock on the same day. Both are ordinary extended parts.

### Description


Rev B put every part on the front. Rev C replaced the 12 V jack with a USB-C PD input and added the onboard microphone. Rev E changes that microphone to a top-port part and adds the gain header; only the microphone corner was placed again. There is no rev D. Rev F grows the board from 70 to 100 mm tall and puts a side-looking radar section in the new strip along the bottom; nothing above the strip moved except the two lower mounting holes, and the board was routed again from scratch. Rev J placed the whole board again. Rev K changes the controller and places the board again around it; see "What changed from rev J" above. The list below describes rev K.

- **Size and stack:** 99 x 99 mm since rev M (100 x 103 mm in rev L, 100 x 110 mm in rev K), four copper layers (front, ground, ground, back), 1.6 mm, four M3 mounting holes: one in each bottom corner, one between the radar module and the controller, one on the right edge under the debug header. Positions: see "What changed from rev L (rev M)".
- **Everything on the front.** The back carries no parts. It carries tracks (408 mm of them on 23 nets in rev N) inside a ground fill.
- **Emitters:** bottom centre, six columns of two, 6 mm apart. Each column is one string, running from the bottom up: two emitters, then the 3.0 ohm resistor, which ends on the switched bus. (Up to rev K a 0 ohm link, JP1 to JP4, JP9 and JP10, sat between the resistor and the bus; rev L has none. Set the brightness with the flash length.)
- **Strobe loop:** drawn by hand in wide copper. The VBANK bus runs across the bottom between the two bank capacitors and rises into each string. The switched bus (SW) runs along the upper ends of the string resistors. The MOSFET sits above the middle of that bus, tab down, pins up; its source goes straight across to the sense resistor on its left, and the gate track comes up its right side from the two gate resistors. The clamp diode sits on a VBANK branch beside the last string.
- **Bank capacitors:** two surface-mount cans in the bottom corners, one at each end of the VBANK bus. They are 10.5 mm tall and sit about 10 mm from the centre of the nearest emitter, so they do not shade the beam inside about 48 degrees off axis.
- **Emitter thermal pads:** each emitter's centre pad is its anode. The copper under it is on the anode net, never ground.
- **Controller:** the ESP32-S3 board plugs into the two socket strips along the top edge, parts facing up, antenna end to the left, USB sockets at the right edge. Socket rows are 25.4 mm apart. Twenty-two small parts sit between the rows under it: the flash limiter (U2 to U5 and the parts around them, with R37 and R38), the three supply capacitors and the bottom half of the bank voltage divider. The tallest is 1.45 mm. Pin names are printed between the rows.
- **Around the controller:** radar module to its left. Under it: the flash limiter, between the socket rows. Below it, from left to right: the radar converter, the DEBUG header, the ARMED lamp. Below those: the microphone stage, the SYNC connector, the logo, the test point row with the SAFE header, then the 15 V input. The IR ON lamp is at the left end of the emitter block, beside the clamp diode.
- **Edges:** camera A connector on the left edge and camera B connector on the right edge. They are side-entry and open outward, and they mirror each other about the board's centre line: both are centred 75.5 mm down from the top edge with the contact row about 8.3 mm in from the side, and their names are printed in matching spots. The 15 V USB-C receptacle is on the right edge, centred 57 mm from the top (it stands 0.45 mm past the edge); its front face is flush with the board edge. The controller's own two USB sockets are on the right edge near the top.
- **Ground:** the two inner layers are ground planes, unbroken apart from via holes. Each ground pad on the front has a short stub and a via down to them, so there are no ground tracks. The front and the back also have a ground fill over the whole board, including between the emitter strings on the front. The front fill is tied to the planes by stitching vias about every 7 mm, and about every 4 mm between the emitter columns. No patch of fill is left unconnected. Rev F and earlier were two-layer boards with the plane on the back; what this file said about that plane being unbroken was wrong for rev F, which had 375 mm of track cut into it.
- **Tracks:** signals and the 3.3 V rail are 0.25 mm with 0.2 mm spacing. Other supply, gate drive and snubber tracks are 0.5 mm. Tracks run square to the board with 45 degree corners. Vias are 0.6 mm with a 0.3 mm hole.
- **Test points:** bare 1.5 mm pads on the front, labelled with their net names. Four have room only for their number (TP8, TP9, TP10 and TP27); their names are listed on the back. There is no TP17 and no TP21. TP23 to TP26 are ground posts with a 1 mm hole; TP5 and TP6 are plain pads.

### Silkscreen

- **Artwork:** the FlopShot name with a wedge as its underline and a ball lobbed over the top. It is on the front, right of centre above the test point row, 16 mm wide, and on the back at 54 mm wide. The lettering is Montserrat ExtraBold Italic (SIL Open Font License) converted to plain shapes, so the board does not need the font installed. The artwork is not editable as text in KiCad; change it in `generator/brand.py`.
- **Front:** connector names (CAM A, CAM B, MIC at the onboard microphone, MIC SRC at its source header, DEBUG, SYNC, K-LC2 beside the radar module's outline, 15V OK at the indicator, and ARMED and IR ON at the two red lamps), SAFE and PARK at the SAFE header, GAIN x 23 and 105 over the two shunt positions of the gain header, the controller board's pin names between its sockets with the antenna end and the USB end marked, test point names, an invisible-infrared caution beside the emitters, and part references.
- **Back:** the name of each controller pin and the net it carries, the pins of the MIC SRC, DEBUG, SAFE and SYNC connectors, the five pins of the radar module, the gain header's two shunt positions, the power input name, the camera connector names and the test point list.
- **Sizes:** all text has 0.15 mm strokes or wider. Names are 1.0 to 1.5 mm tall. References are 1.0 mm, or 0.8 mm where space is tight. JLCPCB gives 0.15 mm stroke and 0.8 mm height as its limits and recommends 1.0 mm height.
- **Clearances:** no print lies on a pad or closer than 0.2 mm to one. Labels avoid vias where there was room.
- **Vias moved:** in rev N, 25 ground stitching vias that sat under the front print were moved up to 3.5 mm to clear it. Another 28 vias stay under print; they are covered by solder mask and print over them may show a small dimple.

### USB-C power input

- **Port:** J1 is a GCT USB4110-GF-A, a 16-pin receptacle that is entirely surface-mount (contacts and shell tabs), with two plastic locating pegs in unplated holes. Only VBUS, ground and the two CC pins are used.
- **Controller:** U10 is a WCH CH224A. R7 (56 k) makes it ask the charger for 15 V. Other values in WCH's table: 6.8 k for 9 V, 24 k for 12 V, 120 k for 20 V. Never run without R7: the earlier CH224K asked for 20 V with the pin open, and the datasheet does not say what the CH224A does. The gate driver's supply is clamped to 12 V in case.
- **Which chargers:** 15 V is a standard USB-PD level, normally offered by chargers of about 30 W and up. The board draws well under 1 A.
- **CC pins crossed:** J1's CC1 goes to U10 pin 6 (named CC2) and CC2 to pin 7 (named CC1). The two pins do the same job, and this keeps the tracks from crossing. Both tracks are drawn by hand because the contacts are too fine for the router's grid.
- **Path:** VBUS, fuse F1, diode D1, then the 15 V rail. D1 stops the bank feeding back into the port when the cable is pulled. C1 is only 10 uF because USB-PD limits the capacitance a device may put straight on VBUS; the 2000 uF bank sits behind R2 and R3.
- **Indicator:** D3 (yellow) lights through an 11 V zener, so it shows that 15 V has arrived, not just that a cable is plugged in. The turn-on point assumes an LED that drops about 2 V; a green or white part that drops 3 V would raise it by a volt.
- **Changed for 15 V:** string resistors R10 to R13 are 2.4 ohm (was 1.5) to keep about 3.3 A per string, R2 and R3 are 68 ohm (was 47), and the TVS is an SMAJ16A. Rev H: R10 to R14 are 3.0 ohm, for about 2.4 A per string with the JNJ emitters.
- **Not powered from this port:** the controller board and the 5 V and 3.3 V logic take power from the controller board's own USB sockets.
- **VBUS:** the two VBUS contacts are joined by a short track on the back, under the receptacle. On the front, nothing but ground runs under the receptacle shell.

### Onboard microphone

- **Parts:** MK1 is a ZillTek ZTS6117 analog MEMS microphone (JLCPCB C481300): top port, 2.75 x 1.85 mm, -42 dBV/Pa, 130 dB SPL overload point. U11 (LMV321) amplifies it and passes sound between about 340 Hz and 16 kHz, which keeps floor thumps and radio pickup out of the trigger.
- **Where it listens:** from the front. The sound port is in the top of the part; the part is centred 5.8 mm from the left edge and 58.9 mm from the top edge of the board. There is no hole in the board. Leave an opening in the enclosure above the port.
- **Gain header (J9):** one 2.54 mm shunt sets the gain. No shunt: about 5. Pins 1-2 (marked 23): about 23. Pins 2-3 (marked 105): about 105. Pin 1 is the square pad; pin 2 is ground. The steps come from R84 (24 k, always in circuit), R85 (5.6 k) and R86 (1 k) against R83 (100 k). Changing a step needs no soldering. The shunt is not on the parts list; any standard jumper cap fits.
- **Supply:** the microphone runs from 3.3 V through R77 (1 k) with C74 and C75, which filter the controller board's supply noise. The amplifier's mid-rail reference is filtered the same way by C79, so supply noise is not amplified with the signal.
- **Capacitor type:** C76, between the microphone and the amplifier, must be C0G/NP0. ZillTek asks for no class 2 ceramic (X7R, X5R) near the microphone, because those turn vibration into signal.
- **Choosing the source:** in rev L the header J6 does this, with no part to remove. J6 has four pins: 3.3 V, the signal to the trigger comparator, the onboard microphone amplifier, ground. A shunt on pins 2-3 connects the onboard microphone. To use a microphone module instead, take the shunt off and wire the module to pin 1 (3.3 V), pin 2 (signal) and pin 4 (ground). The front print marks pins 2-3 with INT. (Up to rev K a 0 ohm link, JP5, did this and had to be removed.)
- **Setting the threshold:** pick the gain step, then trim with RV1. Trigger range at the board, per step: about 98 to 119 dB SPL with no shunt, 85 to 106 at 22, and 72 to 93 at 100. Those figures are calculated from the datasheet sensitivity for a steady tone, not measured; a click peaks about 3 dB above a tone of the same level. Start with no shunt: the 100 step triggers on speech.
- **Layout:** in rev J and rev K the radar input tracks, the amplifier's own nets and its two outputs are on the front with no vias (measured). The same sentence in the rev F issue of this file was wrong; rev F had two vias on each.

### Side radar (new in rev F)

- **What it is for:** a 24 GHz Doppler radar looking across the ball, in the same direction as the emitters. It sees the club coming before impact, which the microphone cannot, and it measures motion towards or away from the board. It does not give club speed directly, because at impact the club crosses its beam sideways.
- **Module:** A1 is an RFbeam K-LC2 (25 x 25 mm, 15 dBm, I and Q outputs, 80 x 34 degree beam). It is not on the assembler's list: solder it in by hand, back cover against the board, pin row at the bottom of its outline. The module is turned 180 degrees from rev J, which does not change the beam: with the pin row horizontal the 80 degree beam is horizontal. The module is rated to only 250 V of static, so use a grounded iron and a wrist strap.
- **Where:** in the top-left corner, 1.25 mm from the left edge and 1.9 mm from the top. Its amplifier and its 5 V regulator are directly under its pin row. The controller board's sockets are 16 mm away and its antenna end 10 mm away, standing about 4 mm above the antenna face and to the side of the beam. A ground patch under solder mask sits beneath the module's cover, and no tracks run under the cover on the front. The two radar output tracks do run inside the module outline, beside the pin row.
- **Amplifier:** U12 (MCP6022) amplifies Q (first half) and I (second half) by 101 each, from about 16 Hz to 16 kHz. Inputs are AC coupled because the module's outputs carry up to 200 mV of offset. Outputs sit at 2.5 V.
- **Converter:** U13 (PCM1808) is a stereo converter on the I2S pins: bit clock on GPIO5, word clock on GPIO6, data on GPIO4. It needs a master clock of 256 times the sample rate (12.288 MHz at 48 kHz), which the controller outputs on GPIO7. Q is the left channel and I the right.
- **Clock pin:** GPIO7 is an ordinary pin (rev J used a boot pin of the ESP32-C3 and needed a pull-up). R100 is a series resistor under the controller pin.
- **Supply:** U14 (78M05) makes a separate 5 V for the module, the amplifier and the converter's analog side from the 15 V rail. R98 (68 ohm) ahead of it drops about 4 V and takes that heat off the regulator. The radar section therefore only runs when the USB-C power input is live.
- **Switching it off:** rev L has no switch for the radar section and no header for an external converter. (Up to rev K, removing R98 cut its power, and removing JP6 freed the data pin for a converter on J8.)
- **Signal levels (calculated, not measured):** a ball at half a metre should give roughly 0.06 mV (by the datasheet sensitivity; the rev F issue of this file said 0.2 mV) at the module's output, which is about 6 mV at the converter, against a full scale of about 1 V. The amplifier and module noise together come to about 0.2 mV at the converter.
- **Strobe noise:** the flash switches about 15 A about 30 mm away (rev J: about 15 mm). I estimate the pickup at the amplifier input at around a microvolt, well under the signal, but that is an estimate.

### JLCPCB part numbers

Added on 4 December 2026, after rev F was first issued. Each fitted part with a chosen JLCPCB number carries it in a hidden `LCSC` field in the schematic and in the LCSC column of `docs/bom.csv`.

- **Feeder loading fee:** JLCPCB charges about $3 for each part type that is not on its "Basic & Promotional Extended" list when the order is Economic assembly. Every number in the BOM except the three named below was found on that list on 4 December 2026. The promotional half of the list changes, so the BOM upload at order time is the final word.
- **On the list:** all the 0603, 0805 and 1206 resistors and capacitors except the 10 nF C0G, both SS34 diodes, the BZT52C11 (C19077409), both indicator LEDs, the LM393 (onsemi LM393DR2G, C7955), the LMV321IDBVR (C7972) and the 78M05 (C58069).
- **Rev N correction:** JLCPCB's own data on 6 December 2026 lists 25 of the 55 part numbers as Extended and 30 as Basic. The parts step of the order shows the real fee. The two lines above and below this one are the earlier reading.
- **Numbered but ordinary extended parts:** the ZTS6117 microphone (C481300), the CH224A (C42459160; the CH224K it replaces showed no stock) and the USB4110-GF-A receptacle (C5143397, listed as hard to assemble).
- **Three changes made to get there:**
  - D3 is yellow (NCD0603Y2, C89811). No green 0603 LED is on the list. Yellow keeps the turn-on point where it was.
  - C30 is 10 nF C0G (was 4.7 nF) and R33 is 4.7k (was 10k). The flash cap stays near 47 us (calculated), and C30 now shares an order line with C34 and C76.
  - The 10 uF 1206 and 1 uF 0603 capacitors are the Basic X5R parts, rated 50 V. C76, C30 and C34 stay C0G.
- **Not on the list, and nothing on it can replace them:** the 1000 uF cans, the 10 nF C0G, the JNJ 3838 emitters, the resettable fuse, the USB-C receptacle, the camera connectors, the microphone, AOD4184A, the three 2512 resistor values, the trimmer, UCC27511A, 74LVC1G123, 74LVC1G10, 74LVC1G02, 74AHCT1G125, CH224K, MCP6022 and PCM1808. That is 20 part types, about $61 in feeder loading fees. The list has no single-gate logic, no 2512 or 1812 parts and no MOSFET in a TO-252.
- **Board:** rev G was routed afresh with these numbers in place. The numbers added in rev G are in `docs/bom.csv`. Rev H adds the emitter (C19185848) and the 3.0 ohm string resistor (C42415570).

### Surface-mount and through-hole

Surface-mount, placed by the assembler: everything except the eight parts below. That includes the USB-C port, the PD controller, the two bank capacitors, both camera connectors.

Through-hole, on the front: the two controller socket strips (J2, J3, 1x22 each), the microphone source header (J6, four pins), the microphone gain header (J9), and three rev G connectors: SAFE (J10), debug (J12) and sync (J13). They stay through-hole because they take plugging force. JLCPCB lists parts of these kinds for wave soldering, so they can be fitted as part of the same order instead of by hand. The eighth is the radar module (A1), which is marked not fitted and goes in by hand. Surface-mount versions exist if a fully surface-mount board is wanted.

The controller board came with its pin headers fitted.

### How the board was checked

- KiCad 7's design rule check reports 0 violations and 0 unconnected pads. One rule was relaxed to get there: the USB-C receptacle's two peg holes sit 0.19 mm from its own ground pads in GCT's land pattern, against the board's 0.25 mm hole rule. The allowance applies only between J1's own pads.
- Every pad on the board was compared with the schematic netlist. All pads are on the right nets, and every one of the 209 footprints carries its schematic symbol's identifier.
- Every ground via was checked to sit on the main body of the first inner ground plane after filling.
- Inside the controller board's outline lie only its two sockets and twenty-two small parts between the rows (the flash limiter, C40, C41, C42, R104, C104), none over 1.45 mm tall.
- Part outlines were checked for overlaps and against the board edge.
- Footprints compared with their manufacturers' drawings: the rev H emitter (5 December 2026: lands as JNJ draws them, less the two end tabs of the centre land), and on 4 December 2026 the trimmer RV1 (exact match with Bourns' land pattern, wiper on pin 2) and the PD controller (matches, except that WCH gives no size for the centre pad). Not compared: the radar module's pin row position and the camera cable's pin order, which need the parts.

### What was not checked

- The tracks apart from the strobe loop were placed by a script (`generator/route.py`), not by hand. They meet the rules. The layout reviewer of the rev N follow-up review measured the new copper and re-ran the rule check independently, but nobody has looked at each track.
- The rule check ran in KiCad 7, and the owner ran it again on rev N in KiCad 10.0.8 on 6 December 2026: 0 issues. Warnings that a footprint differs from the library are switched off in the project, because the footprints are embedded copies.
- "Update PCB from Schematic" has not been tried in KiCad 10. If it offers to replace footprints, cancel and choose to re-link by reference.
- Nothing mechanical has been checked against the cameras or an enclosure. The tallest parts are the controller board on its sockets (about 16 mm, and about 17.5 mm with a plug), and the bank capacitors (10.5 mm). The USB-C receptacle is about 3.3 mm tall.
- Twenty-six reference labels are missing from the rev N silkscreen for lack of room: C22, C32, C70, C74, C80, C92, C102, C106, C108, D5, R5, R37, R38, R41, R42, R70, R72, R77, R83, R85, R86, R88, R93, R95, R104 and R111. D5 carries its name (ARMED) instead. All are on the fabrication layer. The name of the power input (USB-C PD 15V) also has no room on the front; it is on the back.
- The silkscreen was checked by script and in rendered pictures only. How fine detail prints (the ball's dimples and the club face grooves on the small front artwork) depends on the board maker.

## Open items before ordering

This list is the record of the time before the order of rev N (6 December 2026). Status on 29 December 2026: a rev N board exists and operates. The firmware for the radar converter (item 9) is written (`software/firmware/main/radar.c`). TP17 (item 3) is not on rev N: for a bench supply, solder a wire to the right pad of R2. Measured camera times (item 2) are in issue #502. The radiation (item 12) is not measured.

1. **Emitter orientation at assembly.** Settled on paper on 6 December 2026; not confirmed on a real part. JNJ's data sheet names pad 3 as the cathode, and three of its drawings agree on which side that is: the top view shows a narrow strip through the lens, off-centre, on the pad 3 side; the pad view puts pad 3 on the same side; and the tape drawing shows the strip on the side marked "-", away from the sprocket holes. So the strip under the lens marks the cathode side. JLCPCB's own footprint for C19185848 agrees: pins 1 and 2 anode, pin 3 cathode, a "+" mark beside pad 1. On this board, read with IR STROBE at the bottom, the cathode land is the upper one, with a silkscreen bar above it. **Placement file:** JLCPCB draws this part a quarter turn from the footprint used here (their pads run left to right, these run top to bottom). The placement file gave the emitters a rotation of 0, which would have put them crosswise; it now gives 90. In JLCPCB's placement preview, all twelve must show pad 3 at the top beside the bar and the "+" mark toward the bottom edge; if the "+" is at the top, the rotation must be 270. **On the first board, before any power:** do the polarity check in `hardware/docs/hardware-design.md` section 9 (ohmmeter first, then 5.0 V, current limited, between the VBANK and SW pads; the emitters must glow in a phone camera; all turned shows as about 0 V in current limit, one turned as about 2.6 V with one bright emitter; the IR ON lamp lights during this check, which shows that the supply is on the right pads). That check has not been tried. A part turned half a turn is a short across its footprint, not a reverse-biased diode: its two anode pads are joined inside and bridge the anode lands to the cathode land. Turned emitters stay dark and the string then passes up to about 5 A through its 3 ohm resistor at each flash. `fab/rev-N/assembly-notes.txt` asks the assembler to confirm the polarity.
2. **Camera trigger and strobe.** The camera's datasheet (read on 6 December 2026) settles both: the trigger is an optocoupler LED for 3.3 V to 5 V, rising edge, and rev L drives it directly; the strobe is an optocoupler switch to ground, and rev L reads it through a pull-up, low while the shutter is open. Not measured: whether about 9 mA triggers the camera, the delay from trigger to exposure, and the gap between exposures. The board can measure the two times at first power.
3. **PD controller wiring.** Checked against WCH's CH224 datasheet V2.1 on 4 December 2026. For the CH224A it asks for 1 uF from pin 1 to ground (C9, 50 V), pin 8 tied directly to pin 1 (done through the 0 ohm links R5 and R6), and gives 56 k for 15 V (R7). It says the two spare configuration pins may be left open when one resistor sets the voltage. It does not say what the chip requests if R7 is open, or whether the unused data pins should be joined. Rev L leaves the two data pins open; the position for joining them (JP7) is gone, because nobody could fit it. Neither has been tried on a bench. If the board does not get 15 V from a charger, the only other way in is the test point TP17: a 1.5 mm surface pad, so a bench supply needs a wire soldered to it.
4. **PD controller footprint.** Pin pitch (1.0 mm), body (3.9 x 5.0 mm, drawn 4.9), lead span (6.0 mm) and lead width (0.43 mm) match WCH's ESSOP-10 drawing. WCH's CH224 datasheet draws the centre pad without dimensions. A second WCH document gives them: its package dimension sheet for the CH series ("常用封装尺寸", version 3B, read on 6 December 2026 from a distributor's copy) states "eSSOP10 Exposed Pad: 2.1*3.3". The land is 2.1 x 3.3 mm, 2.1 mm across the body and 3.3 mm along it, which is the only way round that fits a 3.9 mm body. Only the text of that sheet was read, not its drawing, and the sheet does not name the CH224A. The land sits 0.8 mm clear of the pin lands. The pad is the chip's only ground, so look at that joint on the first board.
5. **PD behaviour on the bench.** Not tested: what the controller does with a charger that has no 15 V level, and operation with D+ and D- left open (the board is PD only). Plug the first board into the charger you will use and check that D3 lights and TP1 reads about 14.5 V.
6. **Microphone on the bench.** Not tested: which gain step suits your room, and how the trigger behaves with real impacts. Start with no shunt. The feedback capacitor C77 is a class 2 ceramic (X5R); if the trigger proves sensitive to knocks on the board at the 100 step, that capacitor is the first suspect. The header for an external microphone is still there as a fallback.
7. **Parts at the assembler.** All 169 fitted parts have a JLCPCB number in `fab/rev-N/jlcpcb-bom.csv`. The reviews of rev M and rev N confirmed that each number is the part intended and that each lands the right way round. JLCPCB had every line in stock on 6 December 2026; the gate driver U1 was down to 22 pieces. The two 1x22 socket strips and the 1x4 header J6 have no number; 1x22 is an uncommon length, so plan to cut 1x40 strips.
8. **Radar module position.** Checked on 6 December 2026 against RFbeam's datasheet, revision 2.3. The footprint agrees with every dimension it gives: body 25 x 25 mm, five pins at 2.54 mm, pin 1 7.42 mm from the corner, pins 0.64 mm square. The pin order agrees (1 IF Q, 2 VCC, 3 IF I, 4 GND, 5 VCO), and so does the way round: seen from the antenna side with the pin row at the top, pin 1 is on the left. The pins leave the back of the module, so it sits on its back cover and the pins reach about 5.5 mm past the cover. The datasheet does not give the pin row's distance in from the module's edge. The drawing scales to about 1.4 mm; the footprint uses 1.27 mm. That only moves the printed outline and the ground patch by about 0.1 mm, not the pins. On rev M the module body is 1.25 mm from the left edge and 1.9 mm from the top edge.
9. **Radar on the bench.** Nothing in the radar section has been built or simulated. To check first: 5.0 V on the module's supply pin with R98 running warm but not hot, a clean 2.5 V at the amplifier outputs, and a tone on both channels when a hand moves in front of the module. The firmware to run the converter (master clock on GPIO7, I2S receive) is not written.
10. **Radar parts at the assembler.** The 78M05 (L78M05ABDT-TR, C58069) is a Basic part. The PCM1808PWR and the MCP6022 are not on the fee-free list, and their stock was not looked up. The MCP6002 (C7377) is fee-free and fits U12's footprint, but has about 2.5 times the noise and limits the amplifier to about 10 kHz, so it is not used. (Rev N follow-up review, 6 December 2026: JLCPCB had every line of the assembly parts list in stock, these two included.)
11. **Enclosure and the right edge.** All three USB sockets are on the right edge and their plugs stand out from it: leave room beside the board for three USB-C plugs and their cables.
12. **Eye safety.** The calculation is in "Eye safety" above. Still open: a measurement of the real output at 2.4 A, and an enclosure that keeps faces 100 mm or more from the emitters.
13. **Emitter data above 1 A.** JNJ gives forward voltage and output up to 1 A only. The 2.4 A string current and the light figure are extrapolated. On the first board, read the flash current at TP4, marked ISENSE (10 mV per amp, the sum of six strings: about 150 mV) and compare the picture brightness with the estimate. Reading TP4 needs an oscilloscope. Without one, use the estimate from the bank voltage (hardware design, section 10.4).
14. **One reflow only.** JNJ allows one reflow for this part. The board has parts on one side only, so one pass is enough; tell the assembler not to rework the emitters with a second pass.
15. **Controller board fit (new in rev K).** Measured by the owner on 6 December 2026: the board is 56.5 mm long (the printed outline is 56.4 mm); the pin row is 54 mm over the outside of its end pins, which is 22 pins at 2.54 mm; the antenna stands about 5.4 mm past the antenna end and the USB sockets about 1.2 mm past the USB end; about 64 mm over all. The row spacing is 25.4 mm. That leaves 3.2 mm beyond the end pins, about 1.6 mm at each end if the pins are centred; the footprint assumes 1.5 mm. With that, the controller board ends about 0.5 mm inside the right edge of the rev M board, its USB sockets reach about 0.7 mm past the edge, and the antenna tip is about 9.8 mm from the radar module. Not measured: how the 3.2 mm is split between the two ends; any split fits. The pin order agrees with the seller's pinout sheet; the inner row has not been read off a real board. The plugs pass above this board, so a distance of about 1 mm to 4 mm works. See "What rev K does not know yet" above.
16. **Controller board supply pins (new in rev K).** The board's 5 V and 3.3 V logic runs from the controller board's 5V and 3V3 pins. How much current its regulator can give, and whether its 5V pin is fed from both USB sockets, were not looked up for this clone.

## Regenerating the schematic and the board

Rev O. These need KiCad 7 or later with its Python module (`pcbnew`) and `kicad-cli` (rev O was made with KiCad 10.0.8). On Linux, `python3` has `pcbnew`. On Windows, KiCad's own Python has it: set `KPYTHON` to it. Set `KICAD_SYMBOL_DIR` and `KICAD_FOOTPRINT_DIR` when KiCad's libraries are not in `/usr/share/kicad/`. Run from `generator/`.

```
sh sch.sh            # design.py -> schematic, KiCad netlist, verify.py, ERC, schematic PDF
sh run_all.sh        # pcbgen.py (placement), pcbcheck.py, route.py (about 5 minutes), dangle.py, finish.py (with the pin list check), fields.py, DRC, compare.py, shading.py, netcheck.py
cp pcb/final.kicad_pcb ../timing-strobe-board.kicad_pcb
kicad-cli pcb drc --severity-all --schematic-parity --refill-zones ../timing-strobe-board.kicad_pcb
python3 twolayer_check.py ../timing-strobe-board.kicad_pcb     # the two-layer criteria
python3 loop_estimate.py                                         # loop inductance, rev N against rev O (calculated)
python3 positions.py ../timing-strobe-board.kicad_pcb           # positions of the emitters, connectors, holes (second layout)
python3 render.py ../timing-strobe-board.kicad_pcb pcb/doc       # pictures (KiCad's 3D renderer)
sh fab.sh O                                                      # out/fabO/: Gerbers, drill, kit parts list, placement list
```

- `outline.py` holds the board size, the layer count and the block moves of the second layout (`BLOCKS`); `parts.py` the LCSC numbers; `lcsc_prices.csv` the prices and stock read on 17 and 18 December 2026 (`kit.py` uses them).
- The router gives the same tracks for the same netlist and placement (`PYTHONHASHSEED=0`), but a small change of placement can change the result; when two nets keep taking each other's place, the rip-up widens (rev O).
- `finish.py` places the FlopShot artwork with `logo.py` (from `art/flopshot-logo.json`, no font needed). `brand.py` is the original source of the artwork; after a change there, run `logo.py --extract` on a board that `brand.py` printed.
- `eye_safety_revJ.py` and `eye_safety_shot_pattern.py` are not steps of the sequence. They are the eye-safety calculations of `docs/safety.md` (repository root), which apply to rev N and to rev O. Their name gives the revision where the calculation was first made.
- The rev N scripts are in `archive/rev-N/generator/`. The paragraphs below describe them.
- The scripts that only an earlier revision used are in the `generator/` folder of that revision in `archive/` (issue #373): `archive/rev-G/generator/` (`place_new.py`, `route_2layer_attempt.py`), `archive/rev-H/generator/` (`eye_safety_revH.py`), `archive/rev-J/generator/revJ/` (`clusters.py`, `migrate.py`), `archive/rev-K/generator/` (`netplot.py`) and `archive/rev-N/generator/` (`syncvalues.py`, `jlcfab.py`, `measure.py`). The README of an archived revision names the scripts where they were at that revision, in `generator/`. No script of the rev O sequence uses them.

### Regenerating rev N (archived scripts)

These need KiCad 7 or later with its Python module (`pcbnew`) and `kicad-cli`. The silkscreen step also needs the Python packages `shapely` and `fonttools` and the Montserrat variable font; set its path at the top of `brand.py`. `design.py` reads the CH224K symbol from `GolfSim.kicad_sym` in the project folder.

`archive/rev-N/generator/` has only the rev N scripts that rev O changed or does not use: `design.py`, `pcbgen.py`, `route.py`, `finish.py`, `run_all.sh`, `fab.sh`, `jlcfab.py`, `measure.py` and `syncvalues.py`. The other scripts (for example `verify.py`, `bom.py`, `pcbcheck.py`, `projset.py`, `drc.py`, `compare.py` and `dangle.py`) are only in `generator/`, and some of them (`bom.py`, `pcbcheck.py`, `projset.py`, `compare.py`) changed for rev O. The commands below, run from `generator/` as it is now, thus use the rev O scripts. To build rev N again, copy the scripts of `archive/rev-N/generator/` over a copy of `generator/` and run the commands in that copy. The other scripts in that copy are possibly a later version than the rev N scripts, so the result is not necessarily equal to the rev N board.

```
python3 design.py out
kicad-cli sch export netlist --format kicadsexpr -o out/board.net out/timing-strobe-board.kicad_sch
python3 verify.py out
python3 bom.py out/board.net ../docs/bom.csv

python3 pcbgen.py out/board.net .. placed.kicad_pcb     # footprints, placement, strobe loop copper
python3 pcbcheck.py placed.kicad_pcb                    # overlaps and edge distances
python3 route.py placed.kicad_pcb routed.kicad_pcb      # remaining tracks and the ground plane, about 2 minutes
python3 finish.py routed.kicad_pcb final.kicad_pcb      # silkscreen: artwork (brand.py), names, labels
python3 mock.py final.kicad_pcb ../docs/preview         # pictures of the finished board
python3 projset.py final.kicad_pro ../timing-strobe-board.kicad_pro
python3 drc.py final.kicad_pcb                          # KiCad design rule check
```

The router does not give the same tracks on every run. The rev N board (`archive/rev-N/timing-strobe-board.kicad_pcb`; the board in this folder is rev O) is the run of 6 December 2026 for rev N (1,552 track segments, 326 vias). In `archive/rev-N/generator/`: `run_all.sh` runs every step from the netlist to the checks (it also calls scripts that are only in `generator/`), `fab.sh N` writes the fabrication files, `measure.py` prints the figures the rev F review measured, and `jlcfab.py` writes the JLCPCB files. `syncvalues.py` (also in `archive/rev-N/generator/`) is not used for rev N as it now stands; it copies changed values onto a routed board without routing again. In `generator/`: `compare.py` checks the board against the netlist, `crop.py` draws a close-up of any area, and `dangle.py` also trims the hand-drawn crossings of the socket row to the points where the router joined them. `archive/rev-G/generator/route_2layer_attempt.py` is the two-layer router that was tried for rev G, kept for reference; it is not the router of rev O.

Placement lives in the tables at the top of `pcbgen.py`, in millimetres from the board's top-left corner. `route.py` works on a 0.1 mm grid, sends each ground pad to the back plane through a via, and rips up and re-routes nets that block each other. The same netlist file gives the same board. A change to `design.py` gives every part a new identifier, so the board must then be built again from the start, and the router can give slightly different tracks.
