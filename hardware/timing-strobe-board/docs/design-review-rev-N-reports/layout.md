# Rev N layout review (reviewer: layout)

Scope: the copper of rev N, measured from `timing-strobe-board.kicad_pcb` with my own scripts (pcbnew 7.0.11 plus shapely), not the designer's. Coordinates are millimetres from the board's top-left corner (page minus 100). "Bare" means a pad with a solder mask opening; "covered" means copper under solder mask.

## Verdict

- **No blocker and no major finding in the copper.** The board passes an independent design rule check, every net is fully joined, and the Gerber copper matches the board file.
- **Every claim under "Placement and copper" that I could measure is correct**, with three qualifications given in section 3 (ground fill, the 5 V rail, and the heat copper at R3).
- **The lead's main worry (a bridge that defeats the flash limit):** I found no new way to defeat the 47 us limit at the socket row or under the controller board. The adjacent-pin bridges on J2 and the five crossings all fail in a safe direction.
- **The one place where a single bridge gives continuous emission is at the gate driver, not the limiter.** A pad of the driver's input net sits 0.60 mm from a 12 V pad (finding 1). It is unchanged from rev M and no rev M reviewer flagged it. It costs nothing to fix while the files are open.
- **The re-route made seven things slightly worse than rev M** (findings 2 to 7 and 11). All are minor.

## 1. Findings

### Finding 1. The driver input pad is 0.60 mm from a 12 V pad; one bridge there lights the emitters continuously
- **Severity:** MINOR (safety-relevant; fix before ordering). **Confidence:** VERIFIED for the geometry; LIKELY for the consequence.
- **Evidence:**
  - C103 pad 2 (`/GATE_DRV`, at 61.82, 61.10) and C20 pad 1 (`/DRV_VDD`, 12 V, at 61.85, 59.30) are 0.60 mm apart, edge to edge. Both are bare.
  - `/GATE_DRV` is the net after the AC coupling capacitor. 12 V on it holds U1's input high for as long as the bridge lasts. The limiter, ARM, the SAFE shunt and C103 are all upstream and cannot stop it. Only R2 and R3 then limit the light (the documented fault case).
  - The 12 V feed to U1 pin 1 also runs up the middle of U1, between its two pin rows (x 58.8, y 61.3 to 64.4), 0.25 mm from the OUTH and OUTL pads and 0.46 mm from the `/GATE_DRV` pad. That copper is covered.
  - Rev M has the same two features (same 0.60 mm). The rev M bring-up report (N8) advised measuring the driver supply at C20, which is exactly this pad.
- **Fix:**
  - Swap the two nets of C20 in `pcbgen.py` (turn it half a turn), so its ground pad faces `/GATE_DRV` and its 12 V pad faces `/GATE_LOGIC`. A 12 V to `/GATE_LOGIC` bridge is safe: U4 holds the node low through R101 (1 k) and the driver loses its supply. Or move C103 and R34 1 mm away.
  - Bring the 12 V feed to U1 pin 1 from outside the package, not between the pin rows.
  - Until then: measure the driver supply at R101 pad 2 (68.0, 65.3), never at C20. On the first board, before 15 V, check with an ohmmeter that R34 pad 1 (61.8, 62.8) reads about 10 k to ground and is not joined to R101 pad 2.

### Finding 2. A 3.3 V via sits 0.26 mm from the ARM test pad
- **Severity:** MINOR. **Confidence:** VERIFIED (geometry).
- **Evidence:**
  - TP11 (`/ARM`, 85.6, 46.4): a `+3V3` via at (85.5, 47.7) has its ring 0.26 mm from the pad edge, and a `+3V3` track at x 84.3 (y 38.3 to 47.3) runs between TP9 and TP11, 0.42 mm from TP11. Both are covered; the via is tented only by mask.
  - `+3V3` is the one net that makes ARM true without the firmware. A probe tip that breaks the tent while on TP11 arms the limiter (SAFE shunt off) or shorts 3.3 V to ground (shunt on). It does not fire a flash by itself.
  - R5 pad 1 (`/VBUS`, bare) is 2.57 mm from TP11, just outside the 2.5 mm sweep. 15 V on ARM would overstress U2 and U3.
  - Rev M had the `+15V` pad TP17 1.4 mm away; rev N removed it and the router put 3.3 V closer.
- **Fix:** keep `+3V3` and `+5V` copper 1.5 mm from TP11, TP27 and J10 pin 1 (a keep-away box in `route.py`).

### Finding 3. `/GATE_LOGIC` now threads between the two pads of three parts
- **Severity:** MINOR. **Confidence:** VERIFIED (geometry); LIKELY (consequences).
- **Evidence (rev M had one such place, under R35):**
  - C20 (0805): the track passes under the body at x 62.7, 0.225 mm from the 12 V pad and 0.425 mm from the ground pad. Rev M came to C103 from the other side and passed no 12 V copper.
  - R37: at y 23.2, 0.375 mm from the `/OS1_Q` pad and 0.225 mm from the `/OS1_TP` pad.
  - R38: at y 24.2, 0.275 mm from the `/HOLD` pad and 0.325 mm from the `/HOLD_TP` pad.
  - The track is covered, so a bridge needs a mask defect. A bridge to 12 V or to `/OS1_Q` is safe. A bridge to `/HOLD` joins two outputs and could weaken the 300 us hold-off.
- **Fix:** forbid foreign tracks between the pads of C20, R37 and R38 (the router already has per-part rules), or shift R37 and R38 0.6 mm.

### Finding 4. `/RAD_REF` crosses the radar module's pin row and takes a 38 mm detour
- **Severity:** MINOR. **Confidence:** VERIFIED.
- **Evidence (the brief says nothing about this route):**
  - From R42 pad (12.6, 28.7) the track goes up at x 13.0 **between A1 pin 3 (`/RAD_I`) and pin 4 (GND)**, 0.325 mm and 0.265 mm from their pads, on the front under the module.
  - It then runs along y 24.4 for 7.6 mm, 0.255 mm above pins 1, 2 and 3, in the 0.85 mm channel between the pin row and the ground patch, and on to x 37.2, then down to C83. That branch is 37.7 mm; the branch to C87 is 8.9 mm.
  - The J2 row was given 0.395 mm crossings with chosen neighbours. This hand-soldered row got a routed crossing at 0.265 mm. Rev M had nothing closer than 0.395 mm on the front here.
  - Consequences are mild: a bridge to pin 4 only bypasses R42; a bridge to pin 3 grounds the I output; a bridge to pin 2 shorts the 5 V regulator through R42. The module hides all of it.
  - It is electrically single-point: `/RAD_REF` has only C83 pad 2, C87 pad 2 and R42 pad 1, no via, 48.8 mm of front track, and stays 0.255 mm or more from all other copper. Nothing else ties the gain legs to ground.
- **Fix:** draw `/RAD_REF` by hand from R42 eastward below the pin row (y about 30 to 32) to both capacitors. No track should pass between A1 pins.

### Finding 5. The 5 V rail now hugs the debug header pins
- **Severity:** MINOR. **Confidence:** VERIFIED.
- **Evidence:**
  - `+5V` (0.5 mm) leaves J2 pin 21, drops at x 98.8 and runs west along y 33.9 from x 98.8 to 87.5, on the front.
  - It is 0.30 to 0.32 mm from the front pads of J12 pins 2, 3 and 4 (`/IO12` to `/IO14`, 3.3 V controller pins) and 0.24 mm from pin 6.
  - J12 is hand-soldered. Solder comes through to the front pads. Rev M had `+3V3` at 0.225 mm in this place, which could not harm a pin.
- **Fix:** take `+5V` past J12 on the back with the header gap, or 1 mm lower on the front.

### Finding 6. Bare pad pairs under 2.5 mm that matter (the sweep asked for)
- **Severity:** MINOR as a group. **Confidence:** VERIFIED (distances); LIKELY (consequences, by calculation).

| Pair | Distance | New in N? | What a slip or bridge does |
|---|---|---|---|
| C22 pad 1 (`/SNUB`) to TP4 (`/ISENSE`) | 1.18 mm | No, not flagged in M | R24 (10 ohm) joins `/SW` to ground: all strings lit dimly and continuously while it lasts, about 0.27 A total, about 0.7 W in an 0805 |
| R24 pad 2 (`/SNUB`) to TP4 | 1.67 mm | No | Same |
| R5 pad 1 (`/VBUS`) to TP9 (`/HOLD_TP`) | 1.36 mm | Net changed | About 1 mA through R38 into U5's output: forces hold-off, safe |
| R5 pad 1 to TP8 (`/OS1_TP`) | 2.02 mm | Net changed | About 1 mA through R37: U2 holds its output, safe |
| C105 pad 1 (`+5V`) to TP2 (`/GATE_Q`) | 2.42 mm | Yes | 5 V on the gate against the driver: strings on while it lasts |
| C99 pad 1 (`/RAD_VIN`, about 11 V) to TP19 (`/RAD_IA`) | 2.39 mm | No, not flagged in M | Up to about 0.14 A into U12's output and the 5 V analog rail: U12 lost, rail lifted |
| TP2 to R22 pad 2, TP26, C105 pad 2 (all GND) | 1.65, 1.80, 2.18 mm | Yes | Gate to ground: safe |
| TP4 to C22 pad 2, R23 pad 2, TP24 (all GND) | 1.38, 1.73, 2.35 mm | No | Shorts the sense resistor: reading lost, safe |
| R20 and R21 pad 2 (`/GATE_Q`) to Q1 tab (`/SW`) | 0.93 mm | No | Gate to drain: strings on through the driver |
| Q1 gate or source pad to Q1 tab | 2.00 mm | No | Package spacing |
| TP3 (`/SW`) | nothing of another net within 3.87 mm | Moved | Clean; the nearest other bare pad is D8 pad 2 (`/IR_LED`) |
| D8, R39 | 0.70 and 0.85 mm (own pads only) | New | No ground or low-voltage bare pad within 2.5 mm |
| TP27 (`/ARM_MCU`) to TP11, J10 pin 1 (`/ARM`) | 1.40, 1.80 mm | New | Bypasses R102: harmless |

- No test pad, header pin or socket pin of a low-voltage net is within 2.5 mm of a bare pad of `+15V`, `/VBANK`, `/SW`, `/DRV_VDD`, `/VIN_F` or any emitter string net. The USB-C socket's own contacts (0.20 mm, the part's pitch) are the only other hits.
- On the back, no bare pad of a net above 5 V exists at all.
- **Fix:** tape over C22 and R24 when probing TP4 (as the rev M procedure does for the SW pad); move C105 or TP2 0.5 mm; move TP19 1 mm from C99 if the files are open.

### Finding 7. A 3.3 V track runs 0.40 mm from the new lamp's `/SW` and `/VBANK` pads
- **Severity:** NOTE. **Confidence:** VERIFIED.
- **Evidence:** `+3V3` at x 26.0 (y 60.9 to 77.5, the camera A pull-up feed) passes D8 pad 1 (`/SW`), D8 pad 2 and R39 pad 2 (`/IR_LED`) and R39 pad 1 (`/VBANK`) at 0.40 mm, covered. In rev M nothing outside the power stage was within 2.3 mm of `/SW`. A bridge would put the bank on the 3.3 V rail.
- **Fix:** place D8 and R39 at x 28 (1 mm nearer D4), or keep `+3V3` 1 mm away.

### Finding 8. The rule file overrides the front fill's own clearance; ground fill is 0.20 mm from every hand-soldered pin
- **Severity:** NOTE. **Confidence:** VERIFIED (I refilled with and without the rule file).
- **Evidence:**
  - The unconditional rule "copper clearance 0.2 mm" in `.kicad_dru` overrides the front zone's own 0.3 mm setting. With the rule the front fill is 5,949 mm2 in 43 pieces at 0.2005 mm; without it, 5,528 mm2 in 60 pieces at the zone's own 0.3 mm.
  - The keep-off claim is true for tracks and vias. Ground fill, under mask, is 0.20 mm from every J2, J3, A1 and header pad on front and back, and passes between J2 pins on all four layers. A bridge to ground is the safe direction for every signal on J2.
- **Fix:** none needed. Say "tracks and vias" where the documents say "copper".

### Finding 9. The J2 oval pads exist only in the board file
- **Severity:** NOTE. **Confidence:** LIKELY (I cannot run KiCad 10).
- **Evidence:** the script reshapes J2's pads after loading the stock footprint. "Update footprints from library" in KiCad would restore 1.7 mm round pads. The crossings would then be 0.295 mm from the pads and still pass the 0.2 mm rule, with no warning.
- **Fix:** put the oval-pad socket in `GolfSim.pretty`, or add a rule that demands 0.39 mm between a track and a J2 pad.

### Finding 10. The crossings join the routed tracks slightly off line
- **Severity:** NOTE. **Confidence:** VERIFIED in KiCad 7; KiCad 10 behaviour SUSPECTED the same.
- **Evidence:** the hand-drawn crossings are at x 73.33, 75.87, 78.41, 80.95 and 83.49; the routed tracks they meet are on the 0.1 mm grid, 0.01 to 0.07 mm to one side. The ends overlap but do not coincide. The trimming step in `dangle.py` did nothing, because KiCad 7 already counted them as joined. Copper is sound: every net stays in one piece when all copper is shrunk by 0.1 mm per edge.
- **Fix:** none for manufacture. Expect the tracks not to drag together in the editor.

### Finding 11. Small regressions in what the analog tracks run beside
- **Severity:** NOTE. **Confidence:** VERIFIED (geometry); the effect is an estimate.
- **Evidence:**
  - `/ADC_L` has `/FSIN_A_CMD` (camera A trigger) beside it for 1.8 mm at 0.45 mm, 0.275 mm at the corner (38.9 to 41.0, 38.8). Rev M: none.
  - `/ADC_R` has `+3V3` beside it for 10.4 mm at 0.45 mm (y 42.5 and 43.2, x 42.7 to 53.1). Rev M: none.
  - Both are after the gain of 101 and behind 100 ohm, so I estimate microvolts in band.
  - `/MIC_VH` and `/MIC_VL` run on the back 0.56 mm from the sense resistor's top ground via (36.7, 56.9) and enclose a 6 mm2 piece of back fill with one via. Rev M had `/MIC_IN` and `+5V` on the back nearby, so this is no worse.
- **Fix:** none required.

### Finding 12. Smaller observations
- **Heat copper at R3 (NOTE, VERIFIED):** R2's `+15V` pad has a 4.3 x 3.25 mm block; R3's `+15V` pad has only the 1.2 mm link to R2. "Both pads of R2, R3" is not quite true. Both `/VBANK` pads and both R98 pads have their copper. All pieces end on pads and clear other copper.
- **`+5V` via under the trimmer RV1 (NOTE, SUSPECTED):** a tented `+5V` via at (27.7, 48.6) is inside RV1's outline, 0.30 mm from pad 3 (`/MIC_VL`), with a `+5V` back track under the part. I could not open a readable drawing of the Bourns TC33X-2 underside (three sources tried, including https://www.leocom.kr/datasheets/20917_TC33.pdf), so I cannot say whether metal sits there. The underside drawing would settle it.
- **Ground patch under the radar module (NOTE, unchanged from M):** the 20.2 x 19.6 mm patch has no via inside it. It is tied by one via at its corner (4.5, 3.8) and fill spokes; in rev N `/RAD_REF` removes the spokes on the pin-row side.
- **Acute corners (NOTE):** four routed 45 degree junctions outside pads (`+3V3` at 32.7, 46.5 and 57.7, 38.9; `/GATE_LOGIC` at 62.1, 49.0 and 76.5, 23.2). The hand-drawn `+3V3` link at C33 folds back at 53 degrees, inside the pad. One duplicated 0.2 mm `+3V3` segment at U5 pin 2.
- **Driver supply loop (NOTE):** C20 to U1 pin 1 is 6.6 mm of 0.25 mm track (rev M 4.7 mm); C21 to pin 1 is 1.3 mm, unchanged.

## 2. Design rule check, run independently

- **Project rules as shipped, zones refilled:** 0 violations, 0 unconnected, 0 footprint errors. Same result on the file as saved.
- **I confirmed the checker works:** on a copy with an injected short, an overlapping part and a deleted track it reported 19 violations and 3 unconnected.
- **Rule file removed and every ignored check switched on:**
  - 4 hole clearance errors at the USB-C pegs (0.194 mm against 0.25 mm), the documented allowance.
  - 191 "library not configured" warnings (this machine's setup) and 3 tooling-hole library mismatches.
  - Nothing for courtyards, footprint type, or holes inside courtyards.
- **Stricter than the project:** with two thermal spokes required, one pad fails (J12 pin 5 on the front, one spoke; it also joins both inner planes). With a 0.25 mm minimum connection width, 8 narrow necks of 0.20 to 0.24 mm in the fills; by my own test no fill area over 1 mm2 depends on such a neck to reach a ground via.
- **My own geometric checks:**
  - Clearance on all four layers: nothing under 0.2 mm except the USB-C pegs.
  - Courtyards: 0 overlaps; the closest pair is C106 and C107 at 0.04 mm.
  - Connectivity: 104 nets, all in one piece, also after shrinking copper 0.1 mm per edge.
- **Fabrication files:** I plotted the four copper layers, both masks, paste and outline from the board file. Masks, paste and outline are identical to `fab/rev-N/gerbers`; the copper differs only by the drill marks my plot added. Vias have no mask opening.

## 3. The claims under "Placement and copper"

| Claim | My measurement | Result |
|---|---|---|
| J2 pads oval 1.5 x 2.0 mm, 1.0 mm hole; J3 unchanged | 22 pads 1.5 along the row, 2.0 across, 1.0 hole; J3 1.7 round | Correct |
| Five crossings, half way, 0.395 mm each side | `/FLASH_CMD` 12-13, `/GATE_LOGIC` 13-14, `/OS1_TP` 14-15, `/ARM` 15-16, `/HOLD_TP` 16-17: 0.3950 mm to both pads, all five | Correct |
| Pins 13 and 14 unconnected | Yes | Correct |
| Nothing else crosses the row, either layer | Front: only the five and each pin's own exit. Back: only pin exits and a strap joining pins 1 and 2 (both `+3V3`). Inner layers: ground only | Correct for tracks (ground fill passes between pins, finding 8) |
| Back: nothing within 1.0 mm of a J2 pin | Nearest 1.05 mm (`/RAD_5V` track, pins 1 to 7); then 1.07 and 1.10 mm | Correct (rev M 0.225 mm) |
| Back: 0.9 mm at A1 and every header | A1 0.92; J13 0.93; J12 1.01; J6 1.07; J9 1.15; J3 1.54; J10 2.85 mm | Correct |
| Front inside U10's outline: own nets only | Only `/CC1`, `/CC2`, `/PD_VDD`, `/PD_VSENSE`, `/PD_CFG` and a ground via | Correct |
| `/FSIN_B_CMD` 4.6 mm from U10 | 4.65 mm (pad 5) | Correct |
| TP3 at (30.4, 69.1), TP2 at (55.0, 55.3) | Yes; TP2 is 4.00 mm from the tab | Correct |
| Test row order and positions; R5 1.4 mm below the pad at x 82.7 | Yes; 1.36 mm, and that pad is TP9 | Correct |
| D5, R36 at x 89.3, y 36.7 to 41.5 | Yes | Correct |
| Decoupling links at U2, U5, U13 | Track lengths 1.8, 1.4, 2.4 mm, front only, pad to pad | Correct |
| Other hand-drawn links (`+3V3` at U3, C33, U4; `/NX`; `/RC2`) | All end on the right pads | Correct |
| `/ISENSE` 2.2 mm wide | Yes, 3.3 mm long, 1.46 mm from the tab | Correct |
| Heat copper at R2, R3, R98 | Present and connected | Correct, except R3's `+15V` pad (finding 12) |
| 5 V rail steered away from between the rows | It does not cross the limiter. It still enters 5.6 mm at x 95 to reach C42 | Correct in substance |

Where `/FSIN_B_CMD` runs now: pin 17, 6.0 mm on the back to a via at (82.1, 32.2), then front: down x 81.4 to y 47.1, west along y 47.7 (0.42 mm below TP8 and TP9, covered), down x 76.6 and x 77.3 to R52. 61.9 mm, one via. Its neighbours at 0.275 mm are covered `+15V`, `/VIN_F` and `/LED_Z` tracks; no bare pad above 5 V is within 0.45 mm of it.

## 4. What I checked and found sound

- **Adjacent-pin bridges on J2 (back, 1.04 mm between pads, was 0.84):** none defeats the 47 us limit.
  - 11-12 (`/MIC_TRIG_N`, `/FLASH_MCU`): mic events could trigger single 47 us flashes only with ARM true.
  - 15-16 (`/ARM_MCU`, `/VBANK_SNS`): with the controller pin driven low ARM stays at 0 V. With the pin floating ARM sits at about 0.8 V (about 1.1 V on a 20 V source), by my calculation from R103, R104, R102 and R32. That is near a logic low limit, but ARM alone fires nothing: a flash still needs a flash command, and the bank reading would be visibly wrong. Inspect this pair after soldering.
  - 12-13, 13-14, 14-15: unconnected pins.
  - 20-21 puts 5 V on a controller pin; that is the controller board's pinout.
- **Internal limiter nets stay away from fingers and irons.** `/OS1_Q`, `/HOLD`, `/NX`, `/RC1`, `/RC2` and `/GATE_DRV` are 3.2 mm or more from any hand-soldered pin or test pad. `/OS1_TP` and `/HOLD_TP` carry only R37, TP8 and R38, TP9.
- **What the limiter nets run beside:** `/RC1` and `/RC2` (4.7 and 4.5 mm, no via) have only their IC's own pins as neighbours. `/GATE_DRV` (3.8 mm) has only ground and `/GATE_LOGIC`. `/GATE_LOGIC` (83.5 mm, front only) runs beside `+5V` for 13 mm at 0.325 mm; it is a driven output.
- **Back side around the sockets:** no via within 1.0 mm of a J2, J3, J12 or J10 pad. Between the rows the back carries only 45 mm of track (`+3V3`, `/HOLD`, `/OS1_Q`, `/VBANK_SNS`, `/FLASH_MCU`, `/ARM`, `/STB_A`).
- **Strobe current loop:** hand-drawn copper identical to rev M apart from the wider sense track, the two moved test pads and the lamp links. Both inner planes are whole (no opening over 6 mm). Under the strings and buses (y above 66) the back carries one 1.4 mm stub of `/STB_B`.
- **Gate drive:** `/GATE_Q` 12.8 mm, no via, same path as rev M plus a 1.5 mm stub to TP2.
- **Radar inputs:** `/RAD_I` 14.8 mm (M 15.6), `/RAD_Q` 22.7 mm (M 20.9), front only. `/RAD_Q` beside `/RAD_5V` fell from 5.6 mm to 1.2 mm. C106, C107, C108 are 5.8, 2.9 and 2.1 mm of track from their pins.
- **Own-nets-only areas:** no foreign front track or via in any of the nine areas (rev M had the camera B trigger under U10).
- **Decoupling of every IC:** supply pin to capacitor 1.0 to 3.2 mm for U1, U2, U5, U3, U9, U10, U11, U12, U13 (all three pins), U15 and MK1; U4 to C33 4.1 mm (M 2.1); A1 6.9 mm. Every capacitor's ground pad has its own via within 0.8 to 2.0 mm, except C74 (7.1 mm, the hand-drawn microphone ground, as in M).
- **Ground:** 229 ground vias. 105 of 109 surface-mount ground pads have their own track to a via; the other four are three U14 tab pads and R42's ground pad, which goes to A1 pin 4 by the 3.1 mm hand-drawn link. All 43 front fill pieces have a via. Stitching density equals rev M.
- **Supply rails:** `+3V3` reaches the limiter through C31 first; `/RAD_5V` necks to 0.25 mm only for 2.7 mm at U13 pin 3; `+5V` is 0.5 mm throughout.
- **Long routes:** `/STB_A` 105 mm and 5 vias, `/FSIN_A_CMD` 98 mm, `/MIC_TRIG_N` 68 mm with no via (M 79 mm, 4 vias), `/VBANK_SNS` 65 mm. None is timing-critical at these lengths. Back track fell from 576 to 408 mm.

## 5. What I could not check

- **KiCad 10.** Only 7.0.11 is here. Run its rule check before ordering.
- **How JLCPCB makes the mask.** I assumed mask openings equal to the pads and vias covered by mask only. Findings 2, 3 and 7 depend on a mask defect or a pierced tent.
- **The trimmer's underside** (finding 12).
- **Coupling.** All figures are hand estimates from geometry, not field simulation.
- **Logic thresholds and driver ratings.** I relied on the rev M reviewers' datasheet figures and did not re-open those datasheets.
- **Heat.** I checked that the heat copper is connected and clear, not how well it cools.
- **Placement file and silkscreen.** Outside my slice.

## 6. Method

Scripts and outputs are in `/home/claude/reviewN/layout/`: `geom.py` (board to shapes), `drc1.py`, `myclr.py`, `conn.py`, `crt.py`, `q2.py`, `q2b.py`, `q3.py`, `near.py`, `padpairs.py`, `under.py`, `hvtrack.py`, `adj.py`, `hand.py`, `acute.py`, `decap.py`, `gnd.py`, `zonesown.py`, `routes.py`, `plot.py`, and close-up images (`lim*.png`, `drv*.png`, `rad.png`, `right.png`). Rev M was measured with the same scripts for every comparison.
