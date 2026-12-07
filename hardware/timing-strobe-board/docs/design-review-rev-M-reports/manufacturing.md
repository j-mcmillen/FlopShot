# Manufacturing review: FlopShot timing and strobe board rev M (BOM, placement, Gerbers as JLCPCB will receive them)

Reviewer: `manufacturing`. Checked on 6 December 2026. Files: `/home/claude/reviewM/project/fab/rev-M/`.
Positions are in mm from the top left corner of the board, front view, unless a KiCad file coordinate is named.

## How the rotations were checked

For each JLCPCB part number I read JLCPCB's own footprint (the "JLCEDA/EasyEDA Official Library" footprint tied to that C-number) from
`https://pro.easyeda.com/api/eda/product/search?keyword=<C-number>&currPage=1&pageSize=1` (the part page is `https://jlcpcb.com/partdetail/<C-number>`).
The answer holds the footprint's pad list (number, centre x, centre y, in mil) and the symbol's pin names. I read it through the web fetch tool, which returns
text, so I saw numbers, not a drawing. `easyeda.com/api/...` and the JLCPCB footprint viewer refuse automated readers; this endpoint answered.

- Axis convention: x to the right, y up. Proof: with y up every multi-pin IC footprint numbers its pads counter-clockwise, and the footprint names agree
  (`-BL` footprints have pad 1 at negative x, negative y; `-BR` at positive x, negative y; the TO-252 `-TL` at negative x, positive y).
- Rule applied: JLCPCB turns its footprint counter-clockwise by the placement file's rotation. Check of the rule: it reproduces the long-used community
  corrections for the packages where those are known good (SOIC +270, TSSOP +270, SOT-23-5 +180; KiBot table, https://kibot.readthedocs.io/en/latest/notes_position.html)
  and the +90 the project found today for the emitters.
- Method: `work/rotcheck.py` turns JLCPCB's pads by the rotation in `jlcpcb-cpl.csv`, puts them at the file's X/Y, and measures how far each lands from the
  KiCad land with the same function (pad numbers mapped by pin name where the two libraries number differently). Board pads from `work/fp.json` (pcbnew dump).
- Limit: nothing was seen in JLCPCB's placement preview. That is still the last check. JLCPCB says its engineers judge polarity mainly from the silkscreen and
  follow the silkscreen when it disagrees with the placement file (https://jlcpcb.com/help/article/pcb-assembly-faqs-part-2); that is a safety net, not a plan.

## Rotation table (question 1)

"Needs" is the rotation the placement file should have for JLCPCB's footprint to sit on the lands. "Miss" is the worst pad-centre error at the file's rotation.

| Ref | JLCPCB part, JLCPCB footprint | JLCPCB zero position | KiCad rot | File has | Needs | Miss as filed | Verdict |
|---|---|---|---|---|---|---|---|
| C3 | C401766, CAP-SMD_BD10.0-L10.3-W10.3-FD | pad 1 at left; "+" sign, chamfered corners and pin-1 dot all at left; symbol pin 1 is "+" | 0 | 180 | **0** | 8.7 mm (pads swapped) | **WRONG: reversed** |
| C4 | same | same | 180 | 0 | **180** | 8.7 mm | **WRONG: reversed** |
| J4 | C265102, CONN-SMD_S4B-PH-SM4-TB-LF-SN | signal pads at bottom, pad 1 at right, body and opening toward top | -90 | -90 | **90** | 8.4 mm | **WRONG: 180 out** |
| J5 | same | same | 90 | 90 | **270** | 8.4 mm | **WRONG: 180 out** |
| U1 | C2676982, SOT-23-6_L2.9-W1.6-P0.95-LS2.9-BL | pads 1-3 along the bottom, pad 1 bottom left | 0 | 180 | **270** | 2.1 mm | **WRONG: 90 out** |
| U3 | C403721, SOT-23-6_L2.9-W1.6-P0.95-LS2.8-BL | same | 0 | 180 | **270** | 2.1 mm | **WRONG: 90 out** |
| RV1 | C720648, RES-ADJ-SMD_TC33X-2-104E | pads 1 and 3 at bottom (1 at left), pad 2 at top | 0 | 0 | **270** | 2.8 mm | **WRONG: 90 out** |
| Q1 | C99124, TO-252-2_L6.6-W6.1-P4.57-LS9.9-TL-CW | tab at right, leads at left, pad 1 top left | -90 | -90 | -90 | 2.0 mm | rotation right, **centre 1.89 mm off** |
| U14 | C58069, TO-252-2_L6.5-W6.1-P4.58-LS10.0-TL (tab is pad 4) | same | 180 | 180 | 180 | 2.2 mm | rotation right, **centre 1.89 mm off** |
| J1 | C5143397, USB-C-SMD_TYPE-C-16P-USB4110-GF-A | contact pads at top, A1 at left, opening toward bottom | 90 | 90 | 90 | 1.43 mm | rotation right, **centre 1.43 mm off** |
| D1, D4 | C8678, SMA_L4.3-W2.6-LS5.2-RD | pad 1 = K at left | 90 | 90 | 90 | 0.20 | right |
| D2 | C41376405, SMA_L4.3-W2.6-LS5.0-RD | pad 1 = cathode at left | 90 | 90 | 90 | 0.40 | right |
| D6 | C19077409, SOD-123_L2.7-W1.6-LS3.7-RD | pad 1 = K at left | 180 | 180 | 180 | 0.01 | right |
| D7 | C19077410, same footprint | pad 1 = K at left | 0 | 0 | 0 | 0.01 | right |
| D3 | C89811, LED0603-RD | pad 1 = K at left | 0 | 0 | 0 | 0.04 | right |
| D5 | C2286, LED-SMD_L1.6-W0.8-R-RD | pad 2 = K at left, pad 1 = A at right (numbers opposite to KiCad, cathode on the same side) | 180 | 180 | 180 | 0.04 | right |
| U4, U11, U15 | C16360, C7972, C7484, SOT-23-5_L3.0-W1.7-P0.95-LS2.8-BR | pads 1-3 up the right side, pad 1 bottom right | 0, 90, 180 | 180, 270, 0 | same | 0.16 | right |
| U2, U5 | C352969, VSSOP-8_L2.3-W2.0-P0.50-LS3.1-BL | pads 1-4 along the bottom, pad 1 bottom left | 0 | 270 | 270 | 0.15 | right |
| U9 | C7955, SOIC-8_L5.0-W4.0-P1.27-LS6.0-BL | pad 1 bottom left | 0 | 270 | 270 | 0.23 | right |
| U12 | C57639, SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL | pad 1 bottom left | 180 | 90 | 90 | 0.12 | right |
| U10 | C42459160, ESSOP-10_L4.9-W3.9-P1.0-LS6.0-TL-EP | pad 1 bottom left by its coordinates and pad order (the name says "-TL"; the coordinates were used), pad 11 centre | 0 | 270 | 270 | 0.34 | right |
| U13 | C55513, TSSOP-14_L5.0-W4.4-P0.65-LS6.4-BL | pad 1 bottom left | 180 | 90 | 90 | 0.06 | right |
| MK1 | C481300, MIC-SMD_4P-L2.8-W1.9-P1.84-TL_ZTS6117 | pad 1 top left, 2 bottom left, 3 bottom right, 4 top right (same as ZillTek's land pattern, data sheet page 7) | -90 | -90 | -90 | 0.00 | right |
| D10-D21 | C19185848, LED-SMD_3P-L3.8-W3.8_JNJ-3838JI0113B90 | pads 1, 2, 3 left to right; symbol 1, 2 = A, 3 = K | 0 | 90 | 90 | 0.10 | right (pad 3 lands on the cathode land, the upper one) |
| F1 | C883141, F1812 | pads left and right | 90 | 90 | 90 | 0.28 | right (not polarised) |
| R2, R3, R98, R10-R15, R23 | C7468384, C42415570, C2903468, R2512 | pads left and right | various | same | same | 0.10 | right (not polarised) |

Why three "usual corrections" fail here: the package-name rules in `jlcfab.py` assume one JLCPCB footprint per package. JLCPCB's library has several per package.
SOT-23-5 parts here use a `-BR` footprint (half turn from KiCad), the two SOT-23-6 parts use a `-BL` footprint (quarter turn). The electrolytic's footprint is an
`-FD` one with the positive pad at the left, the same as KiCad's, so the +180 rule turns it the wrong way. The JST side-entry part needs the +180 the community
tables list for `^JST_PH_S` and the script has no rule for it. The trimmer has no rule anywhere.

Proposed corrected placement file: `/home/claude/reviewM/manufacturing/jlcpcb-cpl-proposed.csv` (same as the project's file except: C3 0, C4 180, J4 90, J5 270,
RV1 270, U1 270, U3 270; Q1 at Y -159.510; U14 at X 108.290; J1 at X 194.895; negative rotations written as 270). With it all 50 parts that have a JLCPCB
footprint in my table land within 0.4 mm. It has not been seen in JLCPCB's preview.

## Findings

### 1. BLOCKER. Seven parts have the wrong rotation in `jlcpcb-cpl.csv`; two of them are the 1000 uF cans, reversed
- Confidence: VERIFIED against JLCPCB's footprint data (pad coordinates and pin names for each exact C-number, table above; C401766 read twice). Not confirmed in the placement preview.
- C3 at (79.25, 92.0) and C4 at (19.65, 92.0): file rotations 180 and 0 put JLCPCB's positive pad on the GND land and the negative pad on `/VBANK`. Reversed 25 V cans on a 15 V bank fail, and can vent. The board silkscreen has a "+" by the positive land, so JLCPCB may catch it; do not count on that.
- J4 at (5.45, 75.5) and J5 at (93.45, 75.5): half a turn out. The four contacts would sit on the mounting-tab side and the opening would face inward.
- U1 at (58.35, 62.0), U3 at (82.75, 14.9), RV1 at (27.75, 47.1): a quarter turn out. They cannot be soldered that way, so someone at JLCPCB must turn them, and has two ways to do it. U1 turned the wrong way has its VDD pin on the GND land and its GND pin on the supply land.
- Fix: edit the placement file (values above). In `jlcfab.py`, key the corrections on the JLCPCB part number, not the package name. No board change.

### 2. MAJOR. J1 (USB-C) and J4/J5 (camera sockets) show no stock
- Confidence: LIKELY. LCSC's pages say "Out of Stock" for C5143397 (page copy of 4 December 2026, https://www.lcsc.com/product-detail/C5143397.html) and C265102 (copy of 29 November 2026, https://lcsc.com/product-detail/Wire-To-Board-Connector_JST-S4B-PH-SM4-TB-LF-SN_C265102.html). The EasyEDA library answer gave stock 0 for both on 6 December 2026. JLCPCB's own part pages do not show stock to an automated reader, so JLCPCB's figure itself was not seen. The same library figure tracks what the README recorded from JLCPCB on 5 December (emitters 1,030 then, 995 now; 3 ohm resistors 8,193 then, 7,855 now), so the zeros are probably real.
- Also 0 in the same source: C20 (C28323, 1 uF 50 V 0805), R21 (C22939, 2.2 ohm), and C15849 (1 uF 50 V 0603, ten per board; that answer was a copy from 27 September). Low: U1 (C2676982) 20.
- Why it matters: the owner cannot fit a surface-mount part later. An order placed with a part missing gives a board with no power socket or no camera sockets.
- Fix: read stock in JLCPCB's BOM step before paying. For a part out of stock, pre-order it through JLCPCB Parts and wait, or pick another C-number for the same manufacturer part. Do not accept "continue without this part". A different connector model needs a footprint check and may need a new layout.

### 3. MAJOR. Economic assembly reflows at 255 +/-5 C, fixed; the emitter is rated 245 C
- Confidence: VERIFIED for both numbers; the effect on the part is SUSPECTED.
- JLCPCB capabilities table: reflow temperature Economic "255+/-5 C (not adjustable)", Standard "240+/-5 C" (https://jlcpcb.com/capabilities/pcb-assembly-capabilities, read 6 December 2026).
- JNJ data sheet: maximum ratings "Circle solder Temperature 245 C for 10 sec" (page 2); reflow profile peak "245 C +/-5 C" (page 8); "Reflow soldering is only allowed once".
- So Economic runs the twelve emitters 5 to 15 C above their rating. The microphone is rated 260 C (ZillTek page 8). I could not open a Panasonic reflow limit for the cans (the FT series is titled "High Temp. Reflow").
- Fix: order Standard assembly, or accept the excess knowingly. Standard needs edge rails and fiducials ("Necessary" in the same table): choose rails added by JLCPCB on the top and bottom edges (J1 overhangs the right edge by 0.5 mm; J4 and J5 are 1.0 mm inside the left and right edges). No board change. Costs more and takes longer.

### 4. MAJOR. Q1, U14 and J1 are placed about 1.4 to 1.9 mm off centre
- Confidence: VERIFIED by measurement; whether JLCPCB corrects it unasked is not known.
- KiCad's anchor for TO-252-2 and for the USB4110 footprint is not where JLCPCB's footprint has its origin. Q1 (49.45, 61.4): JLCPCB's part sits 1.89 mm toward the tab; its gate and source pads then overlap the board's lands by about 0.75 mm of their length. U14 (5.85, 36.7): the same 1.89 mm. J1 (95.78, 57.0): 1.43 mm toward the board edge, which the two locating pegs cannot allow.
- Fix: placement file only. Q1 Mid Y -159.510; U14 Mid X 108.290; J1 Mid X 194.895 (KiCad file coordinates, as in the file). All other parts are within 0.4 mm.

### 5. MINOR. Tooling holes do not meet JLCPCB's stated form
- Confidence: VERIFIED. JLCPCB asks for 1.152 mm unplated holes with a solder mask expansion of 0.148 mm, and says holes that do not meet the requirements "will not be applied. JLC will help to add the tooling holes by default" (https://jlcpcb.com/help/article/how-to-add-tooling-holes-for-pcb-assembly-order). TH1 (88.95, 96.0), TH2 (8.95, 96.0), TH3 (31.3, 12.5) have a 1.152 mm mask opening, no expansion (`F_Mask.gts`, `B_Mask.gbs`).
- Fix: give the tooling-hole footprint a 0.148 mm mask margin and choose "added by customer", or leave it and expect JLCPCB to add its own holes where it finds room. Needs new Gerbers, not a new layout.

### 6. MINOR. Assembler notes: three lines to add, one claim I could not confirm
- Add: C3 and C4 polarity (front view: C3 "+" at its left, C4 "+" at its right, so both "+" lands face the middle of the board); J4 and J5 open toward the board edge; request for the Standard reflow profile if that is chosen.
- Note 1 says JLCPCB's footprint has a "+" mark beside pad 1. The footprint data has a pin-1 dot at the pad 1 corner and silkscreen on the pad 1 side; no "+" text was reported. The rest of note 1 agrees with the data sheet (strip on the pad 3 side, page 3; cathode away from the sprocket holes, page 6) and with the file (rotation 90).
- Notes 2 to 6 are correct. Note 2: JLCPCB's symbol for C42459160 names pad 11 GND.
- JLCPCB lists the emitter as MSL 3 and the data sheet asks for use within 24 hours of opening; JLCPCB will not confirm that. Leave the line in.

### 7. MINOR. BOM file form
- The same C-number is on several lines: C13585 (3 lines), C21190 (3), C14663, C2894187, C21189, C23162, C8678 (2 each). JLCPCB's BOM tool may warn or ask to merge. Merge them.
- 25 of the 55 part numbers are Extended in the library data (marked in the part table; the 0603 resistor lines I did not sample are assumed Basic): a loading fee each.

### 8. NOTE
- J2 and J3 (1x22 sockets) and J6 have no part number in `fit-by-hand.csv`. 1x22 is not a common length; plan to cut 1x40 strips.
- JLCPCB's listing gives the emitter 10 V reverse; the data sheet says 5 V. The data sheet governs.
- JLCPCB marks the USB-C socket and the microphone "Assembly Difficulty: High"; both are still listed "Economic and Standard".

## Part numbers (question 2): all checked lines match
Source for each: `https://pro.easyeda.com/api/eda/product/search?keyword=<C-number>&currPage=1&pageSize=1`, 6 December 2026 (stock = that source's stock field; see finding 2).

| Ref | C-number | Manufacturer part found | Package | Class | Stock | OK |
|---|---|---|---|---|---|---|
| D1, D4 | C8678 | MDD SS34, 40 V 3 A | SMA | Basic | 933,040 | yes |
| D2 | C41376405 | R+O SMAJ16A, unidirectional, 16 V standoff | SMA | Extended | 60,960 | yes |
| D3 | C89811 | Nationstar NCD0603Y2, yellow, Vf 1.6-2.6 V | 0603 | Extended | 42,680 | yes |
| D5 | C2286 | KENTO KT-0603R, red | 0603 | Basic | 3,757,800 | yes |
| D6 | C19077409 | R+O BZT52C11, 11 V 350 mW | SOD-123 | Extended | 44,450 | yes |
| D7 | C19077410 | R+O BZT52C12, 12 V 350 mW | SOD-123 | Extended | 237,295 | yes |
| D10-D21 | C19185848 | JNJ-3838JID0113B90/42mil/845-860nm | SMD3838-3P | Extended | 995 (144 needed for 12 boards) | yes |
| F1 | C883141 | BHFUSE BSMD1812-050-30V, hold 0.5 A, trip 1 A, 30 V | 1812 | Extended | 58,140 | yes |
| J1 | C5143397 | GCT USB4110-GF-A | SMD | Extended | **0** | yes |
| J4, J5 | C265102 | JST S4B-PH-SM4-TB(LF)(SN) | SMD side entry | Extended | **0** | yes |
| MK1 | C481300 | ZillTek ZTS6117 | 2.75 x 1.85 | Extended | 5,760 | yes |
| Q1 | C99124 | AOS AOD4184A, 40 V | TO-252 | Extended | 45,435 | yes |
| U14 | C58069 | ST L78M05ABDT-TR | DPAK | Basic | 49,405 | yes |
| U1 | C2676982 | TI UCC27511ADBVR | SOT-23-6 | Extended | **20** | yes |
| U2, U5 | C352969 | TI SN74LVC1G123DCUR | VSSOP-8 0.5 mm | Extended | 2,396 | yes |
| U3 | C403721 | TI SN74LVC1G10DBVR | SOT-23-6 | Extended | 6,130 | yes |
| U4 | C16360 | TI SN74LVC1G02DBVR | SOT-23-5 | Extended | 4,830 | yes |
| U9 | C7955 | onsemi LM393DR2G | SOIC-8 | Basic | 172,740 | yes |
| U10 | C42459160 | WCH CH224A | ESSOP-10 | Extended | 1,218 | yes |
| U11 | C7972 | TI LMV321IDBVR | SOT-23-5 | Extended | 180,450 | yes |
| U12 | C57639 | Microchip MCP6022T-I/SN | SOIC-8 | Extended | 6,412 | yes |
| U13 | C55513 | TI PCM1808PWR | TSSOP-14 | Extended | 41,771 | yes |
| U15 | C7484 | TI SN74AHCT1G125DBVR | SOT-23-5 | Extended | 27,785 | yes |
| C3, C4 | C401766 | Panasonic EEEFT1E102UP, 1000 uF 25 V, 10 x 10.2 | SMD can | Extended | 21,570 | yes |
| RV1 | C720648 | Bourns TC33X-2-203E, 20 k | 3.8 x 3.6 | Extended | 8,850 | yes |
| R2, R3, R98 | C7468384 | FOJAN FRP2512F68R0TS, 68 ohm 1 % 2 W thick film | 2512 | Extended | 1,830 | yes |
| R10-R15 | C42415570 | RESI MFCR2512F3R00Q9R, 3 ohm 1 % 2 W (construction not stated in the listing) | 2512 | Extended | 7,855 | yes |
| R23 | C2903468 | Milliohm HoJLR2512-3W-10mR-1%, 10 milliohm 3 W | 2512 | Extended | 118,370 | yes |
| Capacitors sampled | C13585, C14663, C15849, C28323, C1588, C2894187, C15850, C14858, C21122 | all match value, voltage, dielectric and size in the BOM | | Basic except C2894187 | C15849 **0** (27 Sept copy), C28323 **0** | yes |
| Resistors sampled | C23164 (4.7 ohm), C22939 (2.2 ohm), C17415 (10 ohm 0805), C4410 (1 k 1206), C17888 (0 ohm 1206), C23206 (56 k), C21189 (0 ohm), C23352 (24 k) | all match | | Basic | C22939 **0** | yes |
| J13 (hand) | C131334 | JST B4B-PH-K-S(LF)(SN) | through-hole | Extended | 132,520 | yes |

Not sampled: the other 0603 resistor lines (C21190, C23162, C25804, C22775, C22984, C25803, C23189, C25819, C22809, C23179).

## JLCPCB assembly rules (question 4)
From https://jlcpcb.com/capabilities/pcb-assembly-capabilities (6 December 2026): Economic takes single-sided boards of 2, 4 or 6 layers, 0.8 to 1.6 mm, 10 x 10 to 470 x 500 mm, 2 to 50 pieces,
standard stack-up only, smallest IC pin spacing 0.4 mm; edge rails and fiducials "Not necessary". This board (4 layers, 1.6 mm, 99 x 99 mm, one side, finest pitch 0.5 mm on U2, U5 and J1) fits.
The colour and finish rows the page gives for 1.6 mm Economic boards: green with HASL or ENIG, black with HASL, others limited.
- Every part page I opened (J1, J4/J5, MK1, D10, U1, C3) says "PCBA Type: Economic and Standard", SMT.
- Tooling holes: "For Economic PCBA type, tooling holes are a must" (finding 5).
- Edge distance: JLCPCB suggests parts and traces more than 0.3 mm from the edge (FAQ part 2). Nearest fitted pad copper: J4 0.85 mm, J5 0.95 mm, U14 1.39 mm, J1 1.40 mm. J1's body overhangs the right edge by 0.5 mm.
- The 20 parts between the socket rows (U2-U5, C30-C35, C40-C42, C104, R30-R33, R35, R104): nearest pad copper is 4.0 mm from the J2 socket body line and 4.5 mm from J3's. No paste or part is on a socket hole. JLCPCB leaves unused holes open.
- No fiducials on the board; needed only for Standard (JLCPCB can add them on rails).

## Gerber set (question 5): sound
- 13 files; the zip holds the same bytes as `gerbers/`. Names use Protel extensions as JLCPCB's KiCad 7 guide asks (https://jlcpcb.com/help/article/how-to-generate-gerber-and-drill-files-in-kicad-7): `.gtl` L1, `In1_Cu.g2` L2, `In2_Cu.g3` L3, `.gbl` L4 (X2 attributes agree), mask, paste and legend both sides, `Edge_Cuts.gm1`, `-PTH.drl`, `-NPTH.drl`.
- In1 and In2 are identical apart from the header: expected for two ground planes with the same holes.
- Outline: four segments closing a rectangle, 100.55 to 199.55 by 100.00 to 199.00 = 99 x 99 mm. No cut-outs.
- Drill: plated 0.3 mm x 311 and 0.4 mm x 15 (vias), 0.75 mm x 4 (J13), 1.0 mm x 69 (headers, sockets, A1 pins, TP23-26): 399 holes, each matched to a board pad or via. Unplated 0.65 mm x 2 (J1 pegs), 1.152 mm x 3, 3.2 mm x 4. Metric, decimal, absolute.
- Paste: 429 flashes, one on every pad that has paste in the board file, all on parts in the assembly BOM. None on test points, on A1's ground patch (copper only, under mask), or on any through-hole pad. Q1 and U14 tabs get paste through the footprint's four windows. U10's centre pad has paste. Back paste is empty.
- Origin: Gerbers, drill files and the placement file all use the KiCad page coordinates (X as is, Y negated). They agree.
- Silkscreen: the zero-width aperture is used only inside filled regions.

## Hand-fit list (question 6): complete
159 placed parts on 65 lines; every surface-mount footprint on the board is in both files; the eight hand-fit parts are exactly A1, J2, J3, J6, J9, J10, J12, J13. Test points, mounting holes and tooling holes are the only other footprints. Nothing surface-mount is left to the owner.

## Could not check
- JLCPCB's placement preview, and JLCPCB's own stock figures (its pages show them only in a browser).
- JLCPCB's footprint as a drawing: I worked from its pad coordinates. For the emitter I could not confirm a "+" mark.
- Whether JLCPCB's engineers would correct the rotation and offset errors unasked.
- Reflow limits of the Panasonic cans, the JST and GCT connectors and the trimmer.
- Whether JLCPCB accepts a 0.5 mm overhang at J1 in Economic panels.
- The 0603 resistor lines not sampled; prices and fees.

## Scratch files
`work/fp.json` (board pads), `work/jlcfp.py` (JLCPCB footprints as read), `work/rotcheck.py`, `work/chk.py`, `work/chk2.py`, `work/gbr.py`, `jlcpcb-cpl-proposed.csv`.
