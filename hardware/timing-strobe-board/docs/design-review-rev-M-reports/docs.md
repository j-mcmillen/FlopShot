# Reviewer `docs`: do the words match the design? (rev M)

Positions are in mm from the top left corner of the board, front view (file origin 100.55, 100.00 subtracted).
Truth used: `context/netlist_by_part.txt`, `netlist_by_net.txt`, the board file read with pcbnew, and the Gerbers in `fab/rev-M/`.
Scratch work (board dump, renders, datasheet crops) is in `/home/claude/reviewM/docs/work/`.

## Summary

No BLOCKER and no MAJOR in this slice. I found no wrong pin, level or polarity in the firmware pin map, in the
silkscreen pin legends, in the BOM tables or in the reference designators of the procedures.
What I found are ten MINOR items (two of them touch a safety check or a hand-fitted part) and some notes.
All can be fixed in text or silkscreen before the order; none needs a circuit change.

## Findings, ranked

### 1. MINOR, VERIFIED. The firmware safety gate names a test point that cannot show ARM while the SAFE shunt is on
- Text: `repo-docs/docs/critical-path.md` line 131 (Stage 2, "Complete when"): "With the SAFE shunt installed, the
  signals on TP7 and TP11 obey all the rules for the strobe."
- Design: TP11 is on net `/ARM` (TP11.1, J10.1, R32.1, R36.1, R102.2, U2.3, U3.3). The shunt on J10 pins 1-2 ties
  `/ARM` to GND, so TP11 reads 0 V whatever GPIO9 does, and D5 (ARMED) stays dark. The controller's ARM output is
  net `/ARM_MCU` (J2.15, R102.1); it has no test point.
- Effect: the rule "set ARM high only when the flash command is low" (hardware-interface.md section 4) passes this
  check with any firmware. The builder then removes the shunt believing the ARM timing was verified. The hardware
  limiter still caps the result at one 47 us flash, so this is a void check, not an unbounded hazard.
- Fix (text only): "probe GPIO9 on the controller board's own pin 9, or J2 pin 15 from the back (printed ARM_MCU / IO9
  at x = 79.1), and TP7". Optional while the files are open: a test point on `/ARM_MCU` in the row.

### 2. MINOR, VERIFIED. The schematic sheet tells the builder to fit the radar module the other way up
- Text: schematic block K note (`timing-strobe-board.kicad_sch`, and the PDF in `project/docs/`): "A1 is soldered in
  by hand, antenna facing out, pin row at the top."
- Design: A1 pins are at y = 25.63, the printed module outline runs y = 1.85 to 26.95 (x = 1.2 to 26.3). The pin row
  is at the bottom of the module. `hardware-design.md` section 9 step 5 and the README say "bottom"; they are right.
  The note is a leftover from rev J (the module was turned 180 degrees in rev K).
- Effect if the note is followed: the module body hangs down over U14/U12, module pin 2 (VCC) lands on pad 4 (GND)
  and pin 4 on pad 2 (`/RAD_5V`): reversed supply on a hand-fitted module. The silkscreen outline makes this
  unlikely, but the three documents disagree on a hand-assembly step.
- Fix: change the note in `generator/design.py` to "pin row at the bottom, next to U12". Same sheet, same pass:
  title-block comment 1 still reads "Rev J: twelve JNJ 3838 emitters ... Board placed again from the start", block D
  says "Q1 switches all enabled strings" (no enable links since rev L), block M says 0.25 ms where the documents say
  0.2 ms, block A says 13.5 V where the documents say 13 V.

### 3. MINOR, VERIFIED. Hand-install text gives pad widths that the emitter does not have
- Text: `hardware-design.md` section 9, emitter steps, step 2: "The cathode pad is the outer pad that is 0.5 mm wide.
  The other outer pad is 0.4 mm wide."
- Datasheet: JNJ-3838JID0113B90/42mil, page 3, pad view (file `/mnt/user-data/uploads/be41dbff-C19185848.pdf`).
  Measured on a 500 dpi render: pad 1 = 92 px, pad 3 = 92 px, pad 2 = 231 px (1.0 mm), so both outer pads are 0.4 mm.
  The two "0.5" dimensions are the gap between pad 2 and pad 3 and the distance from pad 3 to the body edge
  (0.5 + 0.4 + 0.5 + 1.0 + 0.5 + 0.4 + 0.5 = 3.8 mm, the body width). The underside is symmetric.
- Effect: nobody can find the cathode from the pad widths. The strip in the lens (page 3 top view, on the pad 3
  side) and the tape drawing (page 6, "-" away from the sprocket holes) are the only visual marks, plus a diode test.
  The owner does not fit emitters by hand, so the impact is low; but do not use this "fact" when confirming polarity
  on a real part (open item 1).
- Fix: delete step 2 or replace it with "the pads do not show the polarity; use the strip and a diode tester".
- Checked and sound in the same place: strip on the cathode side; bar above each footprint on the cathode side;
  cathode land is the upper one with IR STROBE at the bottom (pad 1 "K" at y = 85.2 / 78.2, bar at y = 84.15 / 77.15).

### 4. MINOR, VERIFIED. The front silkscreen does not show which J10 position is SAFE
- Board: front "SAFE" (1.3 mm) is centred at x = 93.88, y = 49.18, exactly under pin 2 (GND, x = 93.89). Pin 1 (ARM)
  is at 91.35, pin 3 (not connected) at 96.43. Nothing on the front marks pins 1-2 against pins 2-3.
  The back prints ARM / GND / PARK under pins 1 / 2 / 3, and "SAFE" again centred on pin 2.
- On the same board J9 prints "22" and "100" between the pin pairs and J6 prints "INT" between pins 2-3. J10, the
  safety header, is the only shunt header whose front print does not mark the positions.
- Documents all say "J10 pins 1-2 (SAFE)", which is correct against the netlist; the builder has to find pin 1 from
  the corner mark.
- Fix (`generator/finish.py`): "SAFE" centred between pins 1-2 (x about 92.6) and "RUN" between pins 2-3 (x about
  95.2), on both sides.

### 5. MINOR, VERIFIED. assembly-notes.txt: every fact is true, but the file is not written for someone who reads only it
True for rev M (checked): cathode land is the upper land; bar above each footprint; placement file gives D10 to D21
rotation 90 (`jlcpcb-cpl.csv`, and it equals board rotation 0 plus the +90 in `jlcfab.py`); strip and tape statements
(datasheet pages 3 and 6); one reflow, 24 hours (pages 6 and 8); U10 pad 11 is the only ground pin; top side only;
no empty SMD position (159 placements = 159 BOM parts); U2 to U5 and their parts are between the socket rows.
Problems for an assembler:
- Point 5 ("the emitter block is turned 180 degrees from rev J ... Do not use rev J placement notes") refers to
  revisions no assembler has seen (nothing was ever ordered). "Turned 180 degrees" directly under a polarity
  instruction invites a question or a wrong correction. Delete it.
- The header line "(paste into the order remark, and check each point in the placement preview)" is an instruction to
  the owner, not to the assembler.
- Points 3 and 4 point to `fit-by-hand.csv` and `docs/bom.csv`, which the assembler does not receive.
- Point 6 says "U2, U3, U4, U5 and the small parts around them". Twenty parts are between the rows; C40, C41
  (x about 45) and C42 (x = 95.6) are far from U2 to U5. Name them: U2 to U5, R30 to R33, R35, C30 to C35, C40, C41,
  C42, R104, C104.
- "The '+' mark" and "pin 3" statements about JLCPCB's footprint are not verifiable from the files (see "could not check").
A shorter text is proposed at the end of this report.

### 6. MINOR, VERIFIED. hardware-design.md names the rev J folder as the manufacture files
- Text: section 3 table, line 42: "`fab/rev-J/` | Files for manufacture: Gerber files, drill files, assembly parts
  list, placement file".
- Section 8 of the same file and `hardware/README.md` say `fab/rev-M/`, which is right. Fix the table.
- Related: section 8 lists `fab/rev-L/` among the old folders; the project README lists rev-K, rev-J, rev-H, rev-G
  only. (The frozen copy holds only `fab/rev-M/`, so I could not see which is true.)

### 7. MINOR, VERIFIED. specifications.md still offers an SMD part change that the design rules out
- Text: `specifications.md` section 3.4, line 102: "Links in the trigger outputs | R51 (camera A) and R52 (camera B),
  0 ohm. Install a resistor to decrease the trigger current."
- Contradicts `hardware-design.md` section 5 ("Permanent parts ... install a resistor in the trigger wire of the
  camera cable"), section 2 of both files ("no option that needs a change of a surface-mount part") and the BOM note.
  The project README has the same leftover at line 183 ("A resistor can be fitted in their place") against line 211.

### 8. MINOR, VERIFIED. Procedures name test points by numbers that are not printed on the board
- Board: reference text of all 25 test points is hidden. The front prints a number only at TP4, TP7, TP8, TP9, TP10
  and TP17 (the back list names the same six: ISENSE, FLASH_CMD, OS1_Q, HOLD, GATE_LOGIC, +15V, all correct).
  The other 19 pads carry only a net name: VBANK (TP1), GATE_Q (TP2), SW (TP3), GND (TP5, TP6, TP23 to TP26),
  ARM (TP11), FSIN_A (TP12), STB_A (TP13), STB_B (TP14), MIC_IN (TP15), MIC_TRIG_N (TP16), RAD_5V (TP18),
  RAD_IA (TP19), RAD_QA (TP20), FSIN_B (TP22). Every printed name matches the net on its pad.
- Text that gives a bare number: `hardware-design.md` section 10 steps 7, 8 and 11 ("TP1", "TP18"), `safety.md`
  section 3 ("TP1"), `critical-path.md` ("TP19 and TP20", "TP11"). The README says "TP4, marked ISENSE"; the front
  says "TP4".
- Fix: add a "printed on the board" column to the table in section 6 and write "TP18 (RAD_5V)", "TP1 (VBANK)".
- Clutter in the same row: the part labels "R5" (78.8, 48.8, under TP9) and "R7" (87.95, 48.4, under TP17) stand in
  the line of test point names "TP7 TP8 . . ARM .".

### 9. MINOR, VERIFIED. Gain legend on the board is "22" and "100"; the documents say 23 and 105
- Board, both sides: "GAIN x", "22" between J9 pins 1-2 (x = 14.32), "100" between pins 2-3 (x = 16.86).
  Positions are right: pin 1 is `/MIC_GM` (R85 5.6 k), pin 3 is `/MIC_GH` (R86 1 k).
- Values from the parts: 1 + 100k/24k = 5.2; 1 + 100k/(24k||5.6k) = 23.0; 1 + 100k/(24k||1k) = 105.2.
  The print is 100k/4.54k and 100k/1k without the "+1".
- `specifications.md` 3.5 and `hardware-design.md` section 5 give 23 and 105 and do not say what is printed.
  Fix either the print (finish.py) or add "(printed 22)" and "(printed 100)".

### 10. MINOR, LIKELY. First-power procedure has gaps at the supply check
- `hardware-design.md` section 10: step 5 "between 14 V and 15 V", step 6 "more than 16 V: disconnect". Nothing is
  said for 15 V to 16 V, and nothing for "D3 does not come on" in step 4 (a charger that gives 5, 9 or 12 V).
- TP17 is the charger voltage less the drop in F1 and D1 (a few tenths of a volt at the idle load of about 60 mA:
  radar section, bleed, lamp, clamp). A charger a little above 15.0 V puts TP17 above 15.0 V with nothing wrong.
  I did not look up the PD voltage tolerance; that would confirm the size of the band.
- Fix: give one window (for example 13.8 V to 15.8 V), and add "if D3 stays off, measure TP17: 5, 9 or 12 V means
  the charger has no 15 V level; stop".

### 11. MINOR (group), VERIFIED. Project README: sections that still describe rev K or rev L as if current
The README says its "Description" list "describes rev K", but it is mixed with rev M values. Items a builder could act on:

| README line | Says | Rev M files say |
|---|---|---|
| 40 | Block C: "... and a 0 ohm enable link" | No links (R10 to R15 pin 2 on `/SW`) |
| 36-49 | Twelve blocks A to L listed, "thirteen" claimed | Block M exists on the sheet |
| 467, 546 | "Five small parts" between the socket rows (C40, C41, C42, R104, C104), "each under 1 mm" | 20 parts, including U2 to U5 |
| 468 | RADAR header, GATE connector, camera strobe comparator around the controller | None of these exist |
| 469 | Camera connectors 79.5 mm from the top, contact row 8.85 mm in; USB-C 61 mm from the top, face flush | 75.5 mm; 8.3 mm (left) and 8.4 mm (right); 57.0 mm |
| 472 | "Four" test points have only a number (TP7 to TP10); TP5 and TP6 are "ground posts with a 1 mm hole" | Six (TP4, TP7 to TP10, TP17); TP5 and TP6 are plain 1.5 mm pads, only TP23 to TP26 have a hole |
| 476 | Front artwork "bottom left" | Right of centre, about x 71 to 88, y 36 to 42 |
| 477-478 | Front print: USB-C PD 15V, EXT MIC, GATE, RADAR. Back: EXT MIC, GATE, RADAR pins | Front has no power-input name at J1 (only on the back: "USB-C PD / 15 V IN"); header is "MIC SRC"; no GATE, no RADAR |
| 498 | Microphone port 9.0 mm from the left edge | MK1 centre is at x = 5.77, y = 58.91 (line 98 of the same file says the block moved 2.2 mm left) |
| 510 | Radar module 1.4 mm from the left edge, 1.5 mm from the top | 1.25 and 1.9 (line 568 of the same file is right) |
| 544 | "230 footprints" | 199 |
| 556 | 24 part labels missing from the print | 20: C22, C32, C70, C74, C80, C91, C101, C102, MK1, R20, R21, R72, R77, R83, R85, R86, R88, R93, R95, R104 |
| 567 | Parts "still to pick at order time" (AOD4184A, UCC27511A, logic, trimmer, ...) | All 159 fitted parts have a JLCPCB number in `jlcpcb-bom.csv` |

Fix: cut "Description" and "Silkscreen" down to rev M facts or mark them "rev K, historical".

### Notes

- **N1 (NOTE, VERIFIED from coordinates; outside my slice).** TP17 (+15V) is at (87.95, 46.4), between TP11 (ARM,
  85.05, pad edges 1.4 mm apart) and J10 pin 1 (ARM, 91.35, edges 1.8 mm apart). Step 5 of the first-power procedure
  sends a meter probe there. With the shunt on, a slip shorts +15V to ground through the shunt. Without the shunt a
  slip puts 15 V on `/ARM`: U2 pin 3 and U3 pin 3 sit directly on that net, and GPIO9 behind 1 k. That is the flash
  limiter, and it cannot be repaired. Worth moving TP17 out of the logic row while the files are open, or telling the
  builder to measure +15V at the lower pad of D2 (69.75, 62.0) instead.
- **N2 (NOTE, LIKELY).** The strobe level. Every document agrees (low while the shutter is open) and the circuit
  supports it (R111/R112 to 3.3 V, camera switch to ground on pin 4). But the documents cite the camera datasheet
  for "the switch is closed while the shutter is open". The datasheet (rev 1.0, sections 2.4 and 3.2) shows the
  optocoupler transistor lighting a flash LED and says a flash signal is output "when the image is output". It never
  states the level or the timing against the exposure. Treat the polarity as expected, not as given: make it a
  firmware setting and confirm it on the first board together with the trigger delay. If it were the other way,
  the "shutter opens" edge would be the slow edge.
- **N3 (NOTE, VERIFIED by logic).** `hardware-interface.md` section 4: "The hardware ignores a flash command for
  approximately 300 microseconds after each flash." Not exactly: GATE_LOGIC = FLASH_CMD and OS1_Q and ARM and not
  HOLD. A command that rises in the last 47 us of the hold-off and is still high when HOLD ends gives a late,
  shortened flash that starts at the end of the hold-off. The 400 us rule in the same section avoids it; the word
  "ignores" should become "blocks".
- **N4 (NOTE, VERIFIED calculation; outside my slice).** With ARM high, `/ARM` is not 3.3 V: R102 (1 k) feeds R32
  (10 k) and R36 (1 k) + D5. V = (3.3 + Vf)/2.1, about 2.4 V for a red LED at 1.7 to 1.8 V. The logic's high
  threshold at 3.3 V is 2.0 V, so it works with about 0.4 V of margin and fails safe. Nothing to change in the
  documents; the limiter reviewer may want it.
- **N5 (NOTE).** Front legends of J2 are directly above J12: "IO11" stands over J12 pin 1 (3V3) and "5V" over J12
  pin 5 (GND). J12's own pin names are only on the back. Low risk; a front legend for J12 would remove it.
- **N6 (NOTE).** Eight part labels stand nearer to another part than to their own (R84 near U9, C86 near C99, R96 near
  C89, C95 near C97, C76 near C78, R89 near R91, R6 near J1, C77 near R82). Matters only for probing.
- **N7 (NOTE).** `hardware-design.md` section 7 says vias are 0.6/0.3 mm; 15 of the 326 are 0.8/0.4 mm.
- **N8 (NOTE).** The bars of the lower emitter row (y = 84.15) sit directly under the labels D10 to D20 and read as
  underlines. Correct, slightly confusing.

## Checked and found sound

- **Pin map** (`hardware-interface.md` section 3, `specifications.md` 3.7 and 3.8, README table, schematic pin notes):
  all 15 GPIO rows match the netlist: J2 pins 4 to 12 and 15 to 20 = GPIO4 DIN, 5 BCLK, 6 WS, 7 MCLK (R100),
  15 STB_A, 16 STB_B, 17 FSIN_A_CMD, 18 MIC_TRIG_N, 8 FLASH_MCU, 9 ARM_MCU, 10 VBANK_SNS, 11 FSIN_B_CMD, 12 to 14 J12.
  Directions and levels: flash active high (U2 B input, rising edge); ARM active high with R32 pull-down; MIC_TRIG_N
  active low (U9 window comparator, open collector, R76 to 3.3 V); triggers active high; strobes low while open
  (see N2); I2S master with U13 in slave mode (MD0 = MD1 = FMT = GND); Q on the left input (VINL), I on the right.
  Divider 15k/(100k+15k) = 0.1304, 15 V gives 1.96 V. GPIO10 is ADC1 channel 9.
  Header order and ADC channel checked against Espressif's DevKitC-1 user guide; power-up glitch statements
  (GPIO1 to 17 low only, GPIO18 can go high) and the four strapping pins against Espressif's schematic checklist;
  PCM1808 slave mode, 256 fs, 64 bit clocks per frame, 8960/fs = 187 ms, 17.4/fs = 363 us against TI's product page;
  74LVC1G123 pin order and trigger table (CLR rising with B high triggers) against TI's datasheet page.
- **Silkscreen pin legends**: all 44 pin names on the front and 44 on the back of J2 and J3, and the 15 net names on
  the back, match (checked by script). J4: FSIN, GND, STB, GND at y = 72.5 to 78.5; J5: GND, STB, GND, FSIN (pin 1 at
  the bottom); J6: 3V3, SIG, INT, GND and front "INT" between pins 2-3; J9 positions; J10 back: ARM, GND, PARK;
  J12 back: 3V3, IO12, IO13, IO14, GND, GND; J13 back: NC, NC, GND, OUT; A1 back: VCO, GND, I, 5V, Q (pin 1 = Q,
  square pad, matches RFbeam datasheet 2.3 page 4). Test point names and the back list: all correct.
- **Polarity marks**: emitter bar on the pad 1 (cathode) side for all twelve; "+" of C3 at pad 1 (75.05, 92.0,
  `/VBANK`) and of C4 at pad 1 (23.85, 92.0, `/VBANK`); D3 and D5 cathode pads on GND; D1, D2, D4, D6, D7 pad 1 is
  the cathode net in each case. "ANTENNA END" (left) and "USB END" (right) on both sides. "REV M" on both sides.
  Infrared caution present on the front at (16 to 27, 80 to 85): warning triangle, "INVISIBLE IR / 850 nm / DO NOT STARE".
  No print on a pad (raster check of silkscreen against mask openings, both sides).
- **Gerbers are the board**: all 13 files in `fab/rev-M/gerbers/` equal a fresh plot of the board file (headers
  apart), the zip equals the folder, and `jlcpcb-cpl.csv` equals the board positions plus the rotations in `jlcfab.py`.
- **BOM**: `bom.md` table = `docs/bom.csv` on all 73 lines (references, quantity, value, footprint, part number,
  JLCPCB number, who installs). `jlcpcb-bom.csv`: 65 lines, 159 parts, same values, footprints and numbers; no
  hand-fit part in it; `fit-by-hand.csv` = A1, J2, J3, J6, J9, J10, J12, J13. Values and footprints equal the
  netlist and the board for all 199 parts. Counts 65/159, 8/8, 73/167, 199 parts, 498 pins, 1,592 segments, 326 vias,
  11 Gerber layers + 2 drill files, 0 ERC errors and 21 warnings (the uploaded ERC report) are all right.
- **Values**: 47 us = R33 4.7 k x C30 10 nF; 300 us = R35 30 k x C34 10 nF (R x C; the multiplier K is near 1, see
  below); 0.2 ms = C103 22 nF x R34 10 k; radar gain 101 and 16 Hz to 16 kHz; microphone 340 Hz to 16 kHz and gains
  5 / 23 / 105; 34 ohm charge path; 10 mV per amp at TP4; strobe pull-up current 0.7 mA; trigger current about
  10 mA less the pin drop; bleed time about 26 s through R4 (document: 30 s); D3 threshold about 13 V.
- **Mechanical numbers in specifications.md**: 99 x 99 mm; holes at (31.3, 5.0), (95.15, 39.9), (4.0, 95.0),
  (95.0, 95.0); camera connectors at y = 75.5; J1 at y = 57.0; three tooling holes; four layers, 1.6 mm.
- **Procedures** (`hardware-design.md` sections 5, 6, 9, 10): TP1 = VBANK and TP3 = SW for the polarity check (D4 is
  reverse biased in that direction; other loads take a few mA, as the text warns); eight hand-fit parts listed;
  module pin row at the bottom, next to U12; J6 pins 2-3 = INT; J10 pins 1-2 = SAFE, 2-3 = park; TP17 = +15V;
  TP18 = `/RAD_5V` (U14 output, 4.8 to 5.2 V is right); all 25 rows of the test point table.
- **Camera cable text**: pin 1 to the "+" of the trigger header, pin 3 to the "+" of the strobe header, pins 2 and 4
  to the "-" pins: agrees with the datasheet circuits (FSIN- is ground; strobe- is the emitter, to ground).
- **Other repository documents**: `system-overview.md`, `glossary.md`, `safety.md`, `hardware/README.md`,
  `README.md`, `software-overview.md`: no statement found that is false for rev M. No leftover ESP32-C3, optical
  gate, comparator, buffer, J7, J8, J11, JP or TP21 outside sentences that are marked as history.

## Could not check

- JLCPCB's own footprint for C19185848 (pads side by side, "+" at pad 1) and therefore whether rotation 90 is right.
  The three documents and the script agree with each other; none of them is evidence.
- JLCPCB part numbers against the parts they name, and stock.
- The multiplier K of the 74LVC1G123 at 3.3 V (TI gives it as a curve between about 0.9 and 1.3; I could not read
  the value), so 47 us and 300 us are R x C figures.
- Whether the PCM1808 sends the left channel with LRCK low (TI's page did not state it in text).
- The J1 overhang: documents say about 1 mm; the footprint's body outline ends 0.45 mm past the board edge.
- Which way the K-LC2's 80 degree plane lies against its pin row.
- The CH343P / CP2102 socket positions, the GitHub issue numbers, and the folders `archive/` and `fab/rev-G` to
  `rev-L` (not in the frozen copy).
- USB PD voltage tolerance (finding 10).

## Sources

- Espressif, ESP32-S3-DevKitC-1 user guide: https://docs.espressif.com/projects/esp-dev-kits/en/latest/esp32s3/esp32-s3-devkitc-1/user_guide.html
- Espressif, ESP32-S3 schematic checklist (strapping pins, power-up glitches): https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32s3/schematic-checklist.html
- TI PCM1808: https://www.ti.com/lit/ds/symlink/pcm1808.pdf
- TI SN74LVC1G123: https://www.ti.com/lit/ds/symlink/sn74lvc1g123.pdf
- Farnell, EEEFT1E102UP (10 mm diameter, 10.2 mm high): https://uk.farnell.com/panasonic/eeeft1e102up/cap-1000uf-25v-alu-elec-smd/dp/3299866
- JNJ emitter, Innomaker camera, RFbeam K-LC2 and ZillTek datasheets: the uploaded PDFs named in the brief.

## Proposed text for assembly-notes.txt

```
FlopShot timing and strobe board, rev M: notes for assembly

1. D10 to D21 (C19185848, JNJ-3838JID0113B90/42mil) are polarised. All twelve go the same way round.
   Cathode = pad 3. Anode = pads 1 and 2.
   On the board the cathode land is the upper of the three lands when the text "IR STROBE" is at the bottom.
   A short silkscreen bar above each footprint marks the cathode side.
   The placement file gives rotation 90 for these parts. Please confirm that pad 3 is at the bar.
   On the part, a narrow strip is visible through the lens, off-centre: the strip is on the cathode side.
   A reversed part is destroyed at first power-on. Reflow these parts one time only.
2. U10 (CH224A, ESSOP-10): the centre pad is the only ground connection and must be soldered.
3. Top side only. All through-hole positions (A1, J2, J3, J6, J9, J10, J12, J13) stay empty: do not fit them.
4. Fit every part in the BOM file. No surface-mount position stays empty.
5. U2, U3, U4, U5, R30 to R33, R35, C30 to C35, C40, C41, C42, R104 and C104 are between the two rows of
   holes for J2 and J3. This is intended. Fit them as placed.
```
