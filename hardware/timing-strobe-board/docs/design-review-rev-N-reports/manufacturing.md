# Manufacturing review: FlopShot timing and strobe board rev N (what JLCPCB will receive)

Reviewer: `manufacturing`. Checked on 6 December 2026. Files: `/home/claude/reviewN/project/fab/rev-N/`.
Coordinates are in mm, page coordinate minus 100, front view (the brief's convention).

## Verdict

**No part is turned wrongly or placed off its lands in the rev N placement file.** I checked all 169 lines from scratch against JLCPCB's own footprint for each of the 55 part numbers. Both red lamps (D5 and the new D8), every diode, both bank capacitors, the twelve emitters, every IC, Q1, U14, RV1, J1, J4, J5 and MK1 land with the right pin on the right pad. The largest pad-centre difference is 0.34 mm, and it is a difference between two land patterns for the same package, not a rotation.

No BLOCKER and no MAJOR finding. Two MINOR findings and several notes. JLCPCB has stock of every line today, including J1 and J4/J5.

The same limit as rev M still applies: nothing has been seen in JLCPCB's placement preview. I read JLCPCB's footprints as numbers through a text tool, not as drawings.

## How the placement file was checked

1. **Board side.** Every footprint, pad position, pad size and net was read from `timing-strobe-board.kicad_pcb` with pcbnew (`work/dump.py`, `work/fp.json`).
2. **JLCPCB side.** For each part number I fetched `https://pro.easyeda.com/api/eda/product/search?keyword=<C-number>&currPage=1&pageSize=1` and took the footprint's pad list (pad number, x, y, in mil, y up) and the symbol's pin number and pin name (`work/jlcfp.py`). A direct download with curl is blocked in this workspace (the proxy answers 403), so the data came through the web fetch tool, which returns text extracted by a small model. To guard against a misread I asked for the pad lines verbatim, read C2286 three times and C401766 twice, and ran the self-test in step 5.
3. **Rule.** JLCPCB's placement file help page defines the rotation column as counter-clockwise for positive values (https://jlcpcb.com/help/article/pick-place-file-for-pcb-assembly). The footprint data is y up: every IC footprint numbers its pads counter-clockwise in that frame.
4. **Calculation.** `work/rotcheck.py` and `work/table.py` turn JLCPCB's pads counter-clockwise by the file's rotation, put the footprint origin at the file's X and Y, and measure the distance from each JLCPCB pad to the board pad with the same function. Where the two libraries number pads differently the pads are matched by pin name (C2286: JLCPCB pad 2 is K; emitter: JLCPCB pad 3 is K; U14: JLCPCB pad 4 is the tab; J1: A1B12 and so on).
5. **Self-test.** The same code run on the rev M board with the rev M placement file reproduces the ten known errors with the figures the rev M review found (C3, C4 8.70 mm; J4, J5 8.37; U1, U3 2.11; RV1 2.81; Q1 2.03; U14 2.22; J1 1.43). So the method does detect a wrong rotation, and the footprint data I read today agrees with what the rev M reviewer read.
6. **Two-pad parts.** For all 139 two-pad parts the file's position is the mid-point of the two board pads and the file's rotation is the pad axis (`work/` inline check, 0 exceptions).
7. **Files against the board.** I regenerated the Gerber, drill, position, parts and placement files from the frozen board with the project's own commands. All 13 Gerber and drill files are identical apart from the date lines; `jlcpcb-bom.csv`, `jlcpcb-cpl.csv` and `fit-by-hand.csv` are byte-identical; `context/kicad-pos-all.csv` is identical to KiCad's output. The files are not stale.

## Question 1: rotation table

"Key pad lands" is where JLCPCB's pin 1 (or cathode, or positive pad) arrives. "Miss" is the distance to the board pad that should receive it; "worst" is the largest miss over all pads of the part.

| Ref | JLCPCB part and footprint | KiCad rot | File rot | Key pad lands | Board pad that should receive it | Miss | Worst | Verdict |
|---|---|---|---|---|---|---|---|---|
| C3 | C401766, CAP-SMD_BD10.0-L10.3-W10.3-FD | 0 | 0 | + (pad 1) at (75.30, 92.00) | pad 1 (75.60, 92.00) `/VBANK` | 0.30 | 0.30 | right |
| C4 | same | 180 | 180 | + (pad 1) at (24.70, 92.00) | pad 1 (24.40, 92.00) `/VBANK` | 0.30 | 0.30 | right |
| D1 | C8678, SMA_L4.3-W2.6-LS5.2-RD | 90 | 90 | K (pad 1) at (74.70, 62.20) | pad 1 (74.70, 62.00) `+15V` | 0.20 | 0.20 | right |
| D2 | C115250, SMA_L4.4-W2.6-LS5.0-RD | 90 | 90 | K (pad 1) at (70.30, 62.19) | pad 1 (70.30, 62.00) `+15V` | 0.19 | 0.19 | right |
| D3 | C89811, LED0603-RD | 0 | 0 | K (pad 1) at (68.75, 51.30) | pad 1 (68.71, 51.30) `GND` | 0.04 | 0.04 | right |
| D4 | C8678 | 90 | 90 | K (pad 1) at (30.40, 76.20) | pad 1 (30.40, 76.00) `/VBANK` | 0.20 | 0.20 | right |
| **D5** | C2286, LED-SMD_L1.6-W0.8-R-RD | 90 | 90 | K (JLCPCB pad 2) at (89.30, 41.44) | pad 1 (89.30, 41.47) `GND` | 0.04 | 0.04 | right |
| D6 | C19077409, SOD-123_L2.7-W1.6-LS3.7-RD | 180 | 180 | K (pad 1) at (75.54, 51.30) | pad 1 (75.55, 51.30) `/LED_Z` | 0.01 | 0.01 | right |
| D7 | C19077410, same footprint | 0 | 0 | K (pad 1) at (67.86, 67.80) | pad 1 (67.85, 67.80) `/DRV_VDD` | 0.01 | 0.01 | right |
| **D8** | C2286 | 270 | 270 | K (JLCPCB pad 2) at (27.00, 71.46) | pad 1 (27.00, 71.43) `/SW` | 0.04 | 0.04 | right |
| D10 to D21 | C19185848, LED-SMD_3P-L3.8-W3.8_JNJ-3838JI0113B90 | 0 | 90 | K (JLCPCB pad 3) 0.10 mm below the centre of the upper land of each part | pad 1 (upper land): D10 `/STR1_M`, D11 `/STR1_K`, and so on to D21 `/STR6_K` | 0.10 | 0.10 | right, all twelve |
| F1 | C883141, F1812 | 90 | 90 | pad 1 at (78.90, 58.85) | pad 1 (78.90, 59.14) `/VBUS` | 0.28 | 0.28 | right (not polarised) |
| J1 | C5143397, USB-C-SMD_TYPE-C-16P-USB4110-GF-A | 90 | 90 | A1B12 at (92.64, 60.20) | pad A1 (92.64, 60.20) `GND` | 0.00 | 0.00 | right; the two locating pegs also line up with the 0.65 mm holes |
| J4 | C265102, CONN-SMD_S4B-PH-SM4-TB-LF-SN | 270 | 90 | pin 1 at (8.99, 72.50) | pad 1 (8.85, 72.50) `/FSIN_A` | 0.14 | 0.14 | right, opening toward the left edge |
| J5 | same | 90 | 270 | pin 1 at (91.01, 78.50) | pad 1 (91.15, 78.50) `/FSIN_B` | 0.14 | 0.14 | right, opening toward the right edge |
| MK1 | C481300, MIC-SMD_4P-L2.8-W1.9-P1.84-TL_ZTS6117 | 270 | 270 | pin 1 OUT at (7.28, 58.38) | pad 1 (7.28, 58.38) `/MIC_OUT` | 0.00 | 0.00 | right |
| Q1 | C99124, TO-252-2_L6.6-W6.1-P4.57-LS9.9-TL-CW | 270 | 270 | pin 1 G at (52.27, 56.22) | pad 1 (52.28, 56.36) `/GATE_Q` | 0.14 | 0.14 | right, offset applied |
| RV1 | C720648, RES-ADJ-SMD_TC33X-2-104E | 0 | 270 | pin 1 at (26.70, 46.15) | pad 1 (26.50, 46.10) `/MIC_VT` | 0.21 | 0.21 | right |
| U1 | C2676982, SOT-23-6_L2.9-W1.6-P0.95-LS2.9-BL | 0 | 270 | pin 1 at (57.75, 61.05) | pad 1 (57.76, 61.05) `/DRV_VDD` | 0.01 | 0.01 | right |
| U2 | C352969, VSSOP-8_L2.3-W2.0-P0.50-LS3.1-BL | 0 | 270 | pin 1 at (73.75, 10.70) | pad 1 (73.60, 10.70) `GND` | 0.15 | 0.15 | right |
| U3 | C403721, SOT-23-6_L2.9-W1.6-P0.95-LS2.8-BL | 0 | 270 | pin 1 at (82.15, 13.95) | pad 1 (82.16, 13.95) `/OS1_Q` | 0.01 | 0.01 | right |
| U4 | C16360, SOT-23-5_L3.0-W1.7-P0.95-LS2.8-BR | 0 | 180 | pin 1 at (86.40, 15.85) | pad 1 (86.56, 15.85) `/NX` | 0.16 | 0.16 | right |
| U5 | C352969 | 0 | 270 | pin 1 at (74.75, 17.70) | pad 1 (74.60, 17.70) `/GATE_LOGIC` | 0.15 | 0.15 | right |
| U9 | C7955, SOIC-8_L5.0-W4.0-P1.27-LS6.0-BL | 0 | 270 | pin 1 at (25.59, 52.19) | pad 1 (25.83, 52.19) `/MIC_CMP_N` | 0.23 | 0.23 | right |
| U10 | C42459160, ESSOP-10_L4.9-W3.9-P1.0-LS6.0-TL-EP | 0 | 270 | pin 1 at (82.00, 54.25) | pad 1 (82.34, 54.25) `/PD_VDD` | 0.34 | 0.34 | right; centre pad 11 on the GND land |
| U11 | C7972, SOT-23-5 -BR | 90 | 270 | pin 1 at (11.81, 59.76) | pad 1 (11.81, 59.60) `/MIC_AP` | 0.16 | 0.16 | right |
| U12 | C57639, SOIC-8_L4.9-W3.9-P1.27-LS6.0-BL | 180 | 90 | pin 1 at (30.70, 39.60) | pad 1 (30.57, 39.60) `/RAD_QA` | 0.12 | 0.12 | right |
| U13 | C55513, TSSOP-14_L5.0-W4.4-P0.65-LS6.4-BL | 180 | 90 | pin 1 at (59.90, 40.15) | pad 1 (59.96, 40.15) `/ADC_VREF` | 0.06 | 0.06 | right |
| U14 | C58069, TO-252-2_L6.5-W6.1-P4.58-LS10.0-TL | 180 | 180 | pin 1 IN at (11.77, 38.99) | pad 1 (11.44, 38.98) `/RAD_VIN` | 0.33 | 0.33 | right, offset applied; tab (JLCPCB pad 4) on the GND tab land |
| U15 | C7484, SOT-23-5 -BR | 180 | 0 | pin 1 at (57.30, 49.95) | pad 1 (57.14, 49.95) `GND` | 0.16 | 0.16 | right |

Notes on the table:

- **Pin names.** For every IC, Q1, U14 and MK1 the pin names in JLCPCB's symbol agree, pin by pin, with the pin names in `context/netlist_by_part.txt` (for example U1: 1 VDD, 2 OUTH, 3 OUTL, 4 GND, 5 IN-, 6 IN+; U14: 1 IN, tab GND, 3 OUT; Q1: 1 G, 2 D, 3 S). So "pad n on pad n" also means "function on function".
- **U10 0.34 mm and U14 0.33 mm.** JLCPCB's land pattern is a little longer than KiCad's for these packages. The leads still fall on the board lands. For Q1 and U14 any alignment choice between "lead pads centred" and "tab pads centred" moves the part by at most 0.33 mm.
- **The three corrections in `jlcfab.py` for position** (Q1 and U14 1.89 mm toward the leads, J1 1.43 mm) are present in the file and correct for the rev N orientations.
- **C3 and C4.** JLCPCB's footprint has pad 1 at the left. Its silkscreen and document layers draw a "+" on the pad 1 side, and its component outline has the two chamfered corners on that side. The symbol puts the "+" mark and the straight plate at pin 1. So pad 1 is positive, and the file puts it on `/VBANK` for both parts.

## Question 2: D5 and D8 (C2286, KENTO KT-0603R)

- **Which JLCPCB pad is the cathode: pad 2.** In JLCPCB's footprint `LED-SMD_L1.6-W0.8-R-RD`, pad 2 is at x = -29.5 mil (left) and pad 1 at +29.5 mil (right). The symbol names pin 2 "K" and pin 1 "A". Three things inside the library agree: the pin names; the footprint's document layer, which draws a minus bar on the pad 2 side and a plus sign on the pad 1 side; and the symbol drawing, where the diode triangle points at the bar on the pin 2 side. Read three times, same answer each time.
- JLCPCB numbers this LED's pads the opposite way from KiCad (KiCad pad 1 is K), but the cathode is on the same side, the left, at zero rotation. So no correction is needed, and `jlcfab.py` is right to list C2286 under "no correction".
- **D5** (ARMED): KiCad 90, file 90. JLCPCB's cathode goes to the lower pad at (89.30, 41.47), which is `GND`; the anode goes to the upper pad, `/ARM_LED`. Right.
- **D8** (IR ON, new): KiCad -90, file 270. JLCPCB's cathode goes to the upper pad at (27.00, 71.43), which is `/SW`; the anode goes to the lower pad, `/IR_LED` (R39 to `/VBANK`). Right. If the file had 90 here the cathode would miss by 1.5 mm; it misses by 0.04 mm.
- The board's silkscreen agrees with the file for both: the closed end of each LED outline is at the cathode pad (D8 closed toward TP3 "SW", D5 closed toward TP27). That matters because JLCPCB states that it judges polarity mainly from the silkscreen and follows the silkscreen when the placement file disagrees (https://jlcpcb.com/help/article/pcb-assembly-faqs-part-2).
- I also looked at the silkscreen polarity mark of every other polarised part on a rendering of the front mask and legend layers (`work/c_*.png`): D1, D2, D4 (closed end at the cathode), D3, D6, D7, C3 and C4 ("+" and chamfers at pad 1), the emitters (bar at the cathode land), and a pin 1 mark at U1 to U5, U9 to U15, Q1, RV1 and MK1. None disagrees with the placement file.

## Question 3: parts file

- `jlcpcb-bom.csv`: 55 lines, 55 different part numbers, 169 designators, none repeated. The designer's count is right.
- The 169 designators are exactly the 169 footprints on the board that have the surface-mount attribute. The netlist has 209 parts and so has the board: 169 fitted, 8 hand-fitted (A1, J2, J3, J6, J9, J10, J12, J13), and 32 test points, mounting holes and tooling holes. No hand-fitted part is in the parts file. `fit-by-hand.csv` lists exactly the eight.
- `jlcpcb-cpl.csv`: 169 lines, the same 169 designators, all "Top".
- Every line agrees with `docs/bom.csv`, with the board's value and footprint, and with the netlist (0 mismatches). `context/components.txt` is the same as `docs/bom.csv` (83 lines, 0 differences).
- Every part number is the part intended. I looked up all 55 (value, package and manufacturer part number from the EasyEDA library answer and from JLCPCB's part data): all match the value and footprint in `components.txt`. The changed and added parts: D2 C115250 is MDD SMAJ20A, unidirectional, 20 V stand-off, SMA; R102, R41, R107 C23179 is 470 ohm 0603; D8 C2286; R39 C21190 1 k; R37, R38 C25804 10 k; R40 C22775 100 ohm; R42 C21189 0 ohm 0603; C106 to C108 C14858 100 pF C0G 50 V.
- Class in JLCPCB's data: 30 Basic, 25 Extended.

## Question 4: Gerber and drill files

Sound. Nothing found that would stop JLCPCB's checks.

- **Set.** 13 files; the zip holds the same bytes as `gerbers/`. Names: `.gtl` (L1), `In1_Cu.g2` (L2), `In2_Cu.g3` (L3), `.gbl` (L4), mask, paste and legend for both sides, `Edge_Cuts.gm1`, `-PTH.drl`, `-NPTH.drl`. The X2 attributes in the files give the same layer order. Metric, absolute.
- **Outline.** Four segments closing a rectangle, x 0.55 to 99.55, y 0 to 99: 99 x 99 mm, no cut-outs.
- **Drill count.** Plated: 311 of 0.3 mm and 15 of 0.4 mm (326 vias, the board has 326), 4 of 0.75 mm (J13), 69 of 1.0 mm (A1 5, J2 22, J3 22, J6 4, J9 3, J10 3, J12 6, TP23 to TP26 4). Unplated: 2 of 0.65 mm (J1 pegs), 3 of 1.152 mm, 4 of 3.2 mm. 408 holes, each matched to a board pad or via by position and size; none extra, none missing, none doubled. No slots. Smallest wall-to-wall distance 0.60 mm; nearest hole wall to the board edge 1.35 mm.
- **J2 oval pads.** All 22 pads are flashed as 1.5 x 2.0 mm ovals on all four copper layers and both mask layers, with a 1.0 mm round hole. Annular ring: 0.25 mm along the row, 0.50 mm across it. JLCPCB's capability page gives, for multilayer boards with 1 oz copper, a recommended ring of 0.20 mm or more and an absolute minimum of 0.15 mm (https://jlcpcb.com/capabilities/pcb-capabilities). So the ring is above the recommended figure. J13's ovals (1.2 x 1.75, 0.75 hole) have 0.225 mm. J3, A1 and the headers have 0.35 mm.
- **The five tracks through the J2 row.** Measured on the board: `/FLASH_CMD` at x 73.33, `/GATE_LOGIC` 75.87, `/OS1_TP` 78.41, `/ARM` 80.95, `/HOLD_TP` 83.49, all 0.25 mm wide on the front, each 0.395 mm from the pad copper on both sides. The designer's claim is right. The mask opening equals the pad (the project's mask expansion is zero), so each track is under mask.
- **Tooling holes.** TH1 (89.5, 96.0), TH2 (9.5, 96.0), TH3 (31.85, 12.5): 1.152 mm unplated, no copper, mask opening 1.448 mm on both sides. That is 0.148 mm of expansion, the form JLCPCB asks for (https://jlcpcb.com/help/article/how-to-add-tooling-holes-for-pcb-assembly-order). The rev M finding is fixed. Nearest copper is 2.75 mm from a hole centre and the nearest part outline 4.4 mm.
- **Paste.** 449 openings, each on a pad of a fitted part. Every numbered pad of every fitted part has paste except the two large tab lands of Q1 and U14, which get paste through their four windows. No paste on a test pad, a through-hole pad or A1's ground patch. U10's centre pad has paste (1.6 x 2.5 mm). The back paste file is empty.
- **Mask.** Front 546 openings and back 82, one for each pad that should have one. Vias have no opening (tented), as the README says.
- **Vias in pads.** Only the two ground vias in U10's centre pad, which are intended. No other via touches or comes within 0.15 mm of a surface-mount pad.
- **Design rules.** I ran KiCad 7's rule check on a copy with the project's rules: 0 violations, 0 unconnected, 0 footprint errors. This repeats the designer's check with the same tool; it is not an independent method.
- **Standard assembly.** JLCPCB's assembly capability table marks edge rails and fiducials "Necessary" for Standard and "Not necessary" for Economic, and gives 70 x 70 mm as the smallest single board for Standard (https://jlcpcb.com/capabilities/pcb-assembly-capabilities). The board is big enough. The files have neither rails nor fiducials. JLCPCB's FAQ says customers need not add fiducials because JLCPCB adds them (https://jlcpcb.com/help/article/pcb-assembly-faqs). Rails must be at least 5 mm wide and boards are delivered with the rails attached unless removal is requested and paid for (https://jlcpcb.com/help/article/how-to-add-edge-rails-fiducials-for-pcb-assembly-order). I could not open a page that shows the order form's "added by JLCPCB" choice for rails; I believe it exists but did not see it today. See note N3.

## Question 5: parts between the socket rows, near the radar module and near hand-soldered pins

- **Between the rows.** Exactly 22 fitted parts lie between the J3 row (y 2.5) and the J2 row (y 27.9), and they are the 22 that note 6 of `assembly-notes.txt` lists. The nearest pad to the J2 row axis is R38 at 2.45 mm (1.13 mm from the socket body outline); the nearest to J3 is C31 at 5.92 mm. No paste or part is on a socket hole. Nothing here is a problem for JLCPCB. The tallest of the 22 are 0805 capacitors and SOT-23 packages, far below a socket strip.
- **Radar module.** The K-LC2 datasheet (page 4, Fig. 3) shows a 25 x 25 mm board standing on a 20.2 x 20.2 mm back cover 2.5 mm high, pin 1 7.42 mm from the board edge. The footprint outline (x 1.75 to 26.85, y 1.85 to 26.95) agrees with that. No fitted part is inside the outline. The new parts C106, C107, C108 and R42 (y 28.7) have their pads 1.27 mm outside the outline and 1.75 mm from the A1 pin pads. A1's pins are soldered from the back, so these parts are not in the way.
- **Other hand-fitted parts.** Fitted parts within 1 mm of a hand-fitted part's body outline: R107's pad is 0.47 mm from J13's housing outline; MK1 is 0.77 mm from J6's base; R85 and R86 are 0.8 mm from J9's base; R72 0.78 mm. All are soldered from the back and none overlaps. See note N6 for J13.
- **`assembly-notes.txt`: every statement is true of the rev N board.**
  1. Emitters: twelve parts, all at KiCad rotation 0. Pin 3 is the cathode (JNJ datasheet page 3). The cathode land is the upper one with "IR STROBE" at the bottom, and the bar is above each footprint. With the file's rotation of 90, JLCPCB's pad 3 is at the top and the "+" mark of JLCPCB's footprint (drawn at the lower left after rotation) is toward the bottom edge. The strip seen through the lens is on the pad 3 side (page 3). In the tape the cathode side is away from the sprocket holes (page 6). 245 C for 10 s is in the ratings table on page 4, use within 24 hours on page 7, one reflow only on page 8.
  2. C3 positive at its left, C4 positive at its right, both facing the middle; "+" printed at each: true.
  3. J4, J5 openings outward, contact pads on the inner side: true (contact pads at x 8.85 and 91.15, body ends 1.0 and 1.1 mm inside the edges).
  4. U10's centre pad is its only ground pin (pin 11): true.
  5. Top side only, 169 parts: true.
  6. The 22 parts: true, list exact.
  7. Eight parts not fitted: true.
  8. Stock request: appropriate.
  What the notes lack is in finding 1.

## Question 6: stock

**Source and date.** JLCPCB's own part data, `https://cart.jlcpcb.com/shoppingCart/smtGood/getComponentDetail?componentCode=<C-number>`, read on 6 December 2026 (field `stockCount`; a throw-away query parameter was added so that a fresh answer was returned, not a stored copy). This is JLCPCB's assembly stock. Read through the web fetch tool; J1 and J4/J5 were read twice with the same result.

**The earlier "zero" was LCSC's stock, not JLCPCB's.** The EasyEDA library answer's `stockNumber` is 0 for C5143397 and C265102 today, and LCSC's own data also shows 0 for both (`https://wmsc.lcsc.com/ftps/wm/product/detail?productCode=C5143397`, and the same for C265102). JLCPCB's figure for the same day is 2,680 and 140. The same pattern shows on other lines (C22939: EasyEDA 0, JLCPCB 143,026). JLCPCB's FAQ says the LCSC and JLCPCB warehouses can differ.

| Ref | Part number | Part | Class | Per board | JLCPCB stock | Least billed | Attrition | For 5 boards |
|---|---|---|---|---|---|---|---|---|
| **J1** | C5143397 | GCT USB4110-GF-A | Extended | 1 | **2,680** | 1 | 0 | 5 |
| **J4, J5** | C265102 | JST S4B-PH-SM4-TB(LF)(SN) | Extended | 2 | **140** | 5 | 0 | 10 |
| **U1** | C2676982 | TI UCC27511ADBVR | Extended | 1 | **22** | 1 | 0 | 5 |
| D10 to D21 | C19185848 | JNJ-3838JID0113B90 | Extended | 12 | 1,030 | 1 | 0 | 60 |
| R2, R3, R98 | C7468384 | FOJAN FRP2512F68R0TS 68 ohm 2 W | Extended | 3 | 1,833 | 5 | 2 | 15 |
| U2, U5 | C352969 | TI SN74LVC1G123DCUR | Extended | 2 | 2,396 | 2 | 0 | 10 |
| D2 | C115250 | MDD SMAJ20A | Extended | 1 | 2,518 | 5 | 4 | 5 |
| U4 | C16360 | SN74LVC1G02DBVR | Extended | 1 | 4,980 | 5 | 4 | 5 |
| MK1 | C481300 | ZTS6117 | Extended | 1 | 5,791 | 5 | 0 | 5 |
| U12 | C57639 | MCP6022T-I/SN | Extended | 1 | 6,412 | 1 | 0 | 5 |
| U3 | C403721 | SN74LVC1G10DBVR | Extended | 1 | 6,839 | 5 | 0 | 5 |
| R10 to R15 | C42415570 | RESI 3 ohm 2 W | Extended | 6 | 8,193 | 5 | 2 | 30 |
| RV1 | C720648 | TC33X-2-203E | Extended | 1 | 8,760 | 5 | 2 | 5 |
| U10 | C42459160 | CH224A | Extended | 1 | 14,489 | 1 | 0 | 5 |
| C3, C4 | C401766 | EEEFT1E102UP | Extended | 2 | 23,801 | 2 | 0 | 10 |
| U15 | C7484 | SN74AHCT1G125DBVR | Extended | 1 | 29,994 | 5 | 2 | 5 |
| U13 | C55513 | PCM1808PWR | Extended | 1 | 41,773 | 2 | 0 | 5 |
| D6 | C19077409 | BZT52C11 | Extended | 1 | 44,462 | 15 | 4 | 5 |
| Q1 | C99124 | AOD4184A | Extended | 1 | 45,417 | 2 | 0 | 5 |
| F1 | C883141 | BSMD1812-050-30V | Extended | 1 | 58,145 | 5 | 4 | 5 |
| C30, C34, C76 | C2894187 | 10 nF C0G 0603 | Extended | 3 | 78,754 | 20 | 10 | 15 |
| D3 | C89811 | NCD0603Y2 | Extended | 1 | 104,049 | 20 | 8 | 5 |
| U14 | C58069 | L78M05ABDT-TR | Basic | 1 | 106,326 | 2 | 0 | 5 |
| R23 | C2903468 | 10 milliohm 3 W | Extended | 1 | 119,741 | 5 | 2 | 5 |
| R21 | C22939 | 2.2 ohm 0603 | Basic | 1 | 143,026 | 20 | 10 | 5 |
| U9 | C7955 | LM393DR2G | Basic | 1 | 225,538 | 1 | 1 | 5 |
| U11 | C7972 | LMV321IDBVR | Extended | 1 | 234,598 | 5 | 4 | 5 |
| D7 | C19077410 | BZT52C12 | Extended | 1 | 245,138 | 15 | 10 | 5 |
| D5, D8 | C2286 | KT-0603R | Basic | 2 | 9,437,589 | 20 | 10 | 10 |
| The other 26 lines | C23206, C23164, C23352, C23189, C21122, C17888, C8678, C4410, C22984, C22809, C17415, C28323, C13585, C23179, C14858, C25819, C1588, C15850, C22775, C15849, C25803, C21189, C23162, C21190, C14663, C25804 | 0603, 0805 and 1206 resistors and capacitors, SS34 | Basic | 1 to 21 | 573,889 or more each | 5 to 20 | 4 to 15 | at most 105 |

All 55 lines were read; the full figures are in `work/stock.txt`.

Minimum quantities and attrition for a small order:
- "Least billed" is the smallest quantity JLCPCB charges for a line (`leastNumber`); for most Basic passives it is 20 pieces, so a 5-board order pays for 20 where it uses 5. The cost is cents.
- "Attrition" (`lossNumber`) is the extra JLCPCB takes for placement losses. For the emitters, J1, J4/J5, U1, U2/U5, MK1, C3/C4 and Q1 it is 0: JLCPCB takes exactly what the boards need.
- Three lines also carry a `minPurchaseNum` larger than 1 (U1 24, J4/J5 8, the 68 ohm resistors 232). It equals the field `preMinPurchaseNum`, so I read it as the minimum for a parts pre-order, not for an assembly order. I could not confirm that.
- The emitter, the two indicator LEDs, the two zeners and the microphone are listed MSL 3; the rest MSL 1 or not stated.

## Findings

### 1. MINOR. The order notes say nothing about the two lamps or the assembly type
- **Confidence:** VERIFIED (read of `assembly-notes.txt`; JLCPCB's FAQ on how it decides polarity).
- **Evidence.** D5 at (89.3, 40.7) and D8 at (27.0, 72.2) are the same part number C2286 and are fitted opposite ways up (D5 cathode toward the bottom edge, D8 cathode toward the top edge). D8 is the safety indicator and cannot be reworked. The placement file and the silkscreen are both right for both lamps, so this is a second line of defence, not a correction. The notes also do not say which assembly type is wanted, although the README recommends Standard because of the emitters' 245 C limit.
- **Fix.** Add to `assembly-notes.txt` (no board change):
  - "D5 and D8 (C2286, red LED) are fitted opposite ways. D8: cathode on the upper pad, toward the round pad marked SW. D5: cathode on the lower pad, away from R36. The closed end of each silkscreen outline is the cathode."
  - "Standard PCBA is requested because D10 to D21 are rated 245 C. Please add edge rails and fiducials. Any edge may carry a rail; J1 overhangs the right edge by 0.5 mm."

### 2. MINOR. U1 (UCC27511ADBVR, C2676982): 22 pieces at JLCPCB
- **Confidence:** VERIFIED as a reading of JLCPCB's part data on 6 December 2026 (22; the EasyEDA/LCSC figure is 20). Whether it lasts until the order is placed is unknown.
- **Why it matters.** It is the only line where one or two other customers' orders could empty the bin. Without U1 the board cannot flash, and the part cannot be fitted afterwards. `assembly-notes.txt` point 8 already tells JLCPCB not to continue without a part, which turns an empty bin into a delay, not a bad board.
- **Fix.** Order soon, and read this line first in JLCPCB's parts step. If it shows too few: C2676984 is the same TI device in the other reel size (UCC27511ADBVT), 14 pieces at JLCPCB today; EasyEDA lists it with footprint `SOT-23-6_L2.9-W1.6-P0.95-LS2.8-BL`, the same pad layout as U3's part, so the rotation entry would be 270 as well. That needs a new entry in `jlcfab.py` and a check of that part number's footprint before use. Do not swap to the non-A part (UCC27511DBVR) without the circuit reviewer's agreement: the driver input is AC-coupled through C103, and I did not check the non-A part's input ratings.
- The next thinnest lines are J4/J5 (140, 10 needed for five boards) and the emitters (1,030, 60 needed).

### Notes

- **N1. The brief's statement "Rev N adds no part number" is wrong for D2.** Rev M used C41376405 (SMAJ16A); rev N uses C115250 (MDD SMAJ20A), which the rev M review never saw. I checked it from scratch: JLCPCB footprint `SMA_L4.4-W2.6-LS5.0-RD`, pad 1 at the left, symbol pin 1 "C" (cathode), unidirectional, 20 V stand-off, 24.5 V breakdown, 32.4 V clamp in JLCPCB's data. File rotation 90 puts the cathode on `+15V`. Right. JLCPCB lists it as Extended; README line 646 still names the SMAJ16A (C41376405) in its list of fee-free parts.
- **N2. The stock item in the README can be updated.** The "one source showed none" was LCSC's stock. JLCPCB's own figure is readable at the address given under question 6. Stock still has to be read again at upload.
- **N3. Standard assembly and price.** Rails of 5 mm on two edges make the panel 99 x 109 mm, which is over the 100 x 100 mm size the README names for JLCPCB's low prototype price. Cost only; not a file change. The board's own three tooling holes are harmless for Standard.
- **N4. Silkscreen text below JLCPCB's stated minimum height.** JLCPCB's capability page gives 1.0 mm as the minimum text height and 0.15 mm as the minimum line width. The front has 12 texts 0.8 mm high and 4 at 0.9 mm (among them "TP10", "TP27", "RAD_5V" and "PARK"); the back has 42 at 0.9 mm (the signal names beside the J2 pins and "PARK"). All strokes are 0.15 mm. "SAFE", "IR ON" and "ARMED" are 1.3 mm. The small texts may print less cleanly; nothing else follows from it.
- **N5. J1's peg holes.** The two 0.65 mm unplated holes are 0.175 mm from J1's own ground pads (GCT's land pattern; the project has a rule for it). JLCPCB's capability page mentions a 0.2 mm copper pull-back round unplated holes, so the ground pad ends may be trimmed by a few hundredths of a millimetre. Same as rev M. No action.
- **N6. J13 and R107.** R107's left pad edge is 0.47 mm from J13's housing outline at (50.4, 48.1). It clears on paper. When fitting J13, check that the housing sits flat before soldering.
- **N7. README, Ordering section:** "Rev M is 99 x 99 mm" should read rev N.
- **N8. 25 of the 55 lines are Extended in JLCPCB's data.** The README counts three "ordinary extended parts" and treats the rest as fee-free under a promotional list that I could not read. Expect the parts step to show the real fee.

## Where the designer's claims are right

- 169 parts on 55 part numbers; one line for each number; placement file has the same designators.
- Every rotation and offset entry in `jlcfab.py`, including the comment that JLCPCB numbers C2286's pads the other way with the cathode on the same side.
- Tooling-hole mask opening 1.448 mm.
- J2 pads 1.5 x 2.0 mm with 1.0 mm holes; five front tracks through the J2 row, each 0.395 mm from the pads.
- 22 parts between the socket rows; eight hand-fitted parts.
- KiCad 7 rule check: 0 violations (same tool as the designer).
- Every statement in `assembly-notes.txt`.

## What I could not check

- JLCPCB's placement preview. It is still the last check. Look at D8 and D5 first, then C3, C4, the emitters, J4, J5, U1, U3, RV1, Q1, U14 and J1.
- JLCPCB's footprints as drawings. I worked from pad coordinates, pin names and the coordinates of the marks, as returned by a text tool. A direct download was blocked.
- Whether JLCPCB's library orientation for each part matches the part in its tape. That is JLCPCB's own data and its preview is built from it.
- The order form's choice for rails added by JLCPCB, and what Standard assembly costs for five boards.
- The meaning of `minPurchaseNum` beyond what its name and its twin field suggest.
- Reflow limits of the parts other than the emitter. I did not reopen that question.
- The LCSC numbers in `fit-by-hand.csv` (C49257, C492405, C131334); they are not part of the JLCPCB order.
- Whether today's stock holds until the order.
- The board in KiCad 10.

## Scratch files (`/home/claude/reviewN/manufacturing/work/`)

`dump.py`, `fp.json` (board pads); `jlcfp.py` (JLCPCB footprints as read); `rotcheck.py`, `table.py`, `table.json` (rotation check); `bomchk.py` (parts file); `drill.py`, `gbr.py` (drill and Gerber checks); `edges.py`, `tht.py`, `ext.json` (clearances); `stock.txt` (all 55 stock readings); `regen/` (files regenerated from the frozen board); `drc/drc.rpt`; `c_*.png`, `front.png` (silkscreen and mask renderings); `emitp-3.png`, `emitp-6.png`, `klc-4.png` (datasheet pages).
