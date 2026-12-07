# Rev N review, reviewer `pins`: changed parts and nets against their datasheets

## Verdict

No BLOCKER and no MAJOR in this slice. The netlist change is exactly what the brief declares, the IR ON lamp D8 is the right way round in the schematic, on the board and in the placement file, and it lights, stays dark and survives in every state I worked through. Three MINOR items are worth fixing while the files are open; none needs a new idea, only one value, one sentence and one preview check.

The lamp cannot be dark while the emitters carry current unless D8 or R39 is itself faulty or fitted backwards. The only bench proof of that before real flashes is step 5 of the polarity check (section 9.2), and that step currently blames a dark lamp on the wrong cause (finding 2).

Coordinates are mm from the board's top-left corner (page minus 100).

## Findings

### 1. MINOR. "Rev N adds no part number" is wrong: D2 is a new JLCPCB number that nobody independent has checked

- **Confidence:** VERIFIED that the number is new. SUSPECTED (low) that its orientation could be wrong; I could not open JLCPCB's footprint.
- **Evidence:** `fab/rev-N/jlcpcb-bom.csv` has D2 = C115250 (MDD SMAJ20A). `fab/rev-M/jlcpcb-bom.csv` had D2 = C41376405. A set difference of the two files gives exactly one new number (C115250) and one gone. The rev M manufacturing reviewer's table covers C41376405 only. `generator/jlcfab.py` lists C115250 under CHECKED ("pad 1 = cathode at the left in both"); that is the designer's own reading. The placement line is unchanged (D2, rotation 90, pad 1 on `+15V` is the lower pad).
- **Part data:** LCSC and JLCPCB list C115250 as unidirectional, SMA, 20 V stand-off, 32.4 V clamp at 12.3 A, Extended (https://www.lcsc.com/product-detail/C115250.html, https://jlcpcb.com/partdetail/C115250). The value change itself is sound for a 20 V source.
- **Consequence if turned:** a unidirectional TVS backwards is a forward diode across `+15V`. Step 10.1 (bench supply, 100 mA limit) finds it without damage, but the board is then scrap under the no-rework rule.
- **Fix:** correct the sentence in the README and the brief. In JLCPCB's preview, treat D2 as an unchecked part: cathode bar at the lower pad. Section 8.3 already lists D2, so no new step is needed.

### 2. MINOR. Polarity check step 5 misreads a dark lamp, and it is the only bench test of the lamp

- **Confidence:** VERIFIED by calculation from the netlist and the LED and emitter datasheets.
- **Evidence:** `hardware-design.md` 9.2 step 5 says a dark D8 means "the power supply is not on the correct pads". With the supply on TP1 (+) and TP3 (-):

| Supply shows | D8 | Real cause |
|---|---|---|
| 5.0 V | lit, about 3.1 mA | Normal |
| about 2.6 V at the limit (one emitter turned) | lit dimly, about 0.8 mA | As the table in 9.2 says |
| about 0 V at the limit (a shorted string) | dark | Not a wiring error: row 2 of the table |
| about 0.3 V at the limit | dark | Supply reversed: D4 conducts |
| 5.0 V | **dark** | **D8 or R39 is faulty or D8 is backwards. The lamp cannot be trusted.** |

- The last row is the case that matters and the document does not have it. A backwards D8 sees at most 5.0 V in reverse in this check, which is its rating, so the check is safe for it.
- D8 itself takes about 3 mA at 5.0 V, so the supply's current display shows about 3 mA even if no emitter conducts. Step 6 (voltage across R10 to R15) still catches that.
- **Fix:** rewrite step 5 with the table above. Add to 9.1 step 2 that a reading in the kilohm range between TP1 and TP3 is normal in rev N (D8 with R39 one way, D4 the other).

### 3. MINOR. R40 at 100 ohm halves a pin conflict but does not bring it inside the converter's figures; 470 ohm would

- **Confidence:** LIKELY (calculation; the PCM1808 datasheet gives no output short-circuit figure).
- **Evidence:** PCM1808 DOUT is specified at 4 mA (VOH 2.8 V min, VOL 0.5 V max), and the only current limit in its absolute maximum table is 10 mA for any pin except supplies (https://www.ti.com/lit/ds/symlink/pcm1808.pdf). ESP32-S3 drive is typically 40 mA source at the strongest setting (https://documentation.espressif.com/esp32-s3_datasheet_en.pdf). GPIO4 driven against DOUT through R40: 3.3 V / (100 + 16 to 33 + 25 to 125 ohm) = 13 to 23 mA. With 470 ohm: 5 to 7 mA.
- **Timing is not a constraint:** DOUT is valid at most 40 ns after the falling clock edge; the controller samples half a period later (163 ns at 48 kHz). 470 ohm into about 20 pF adds about 13 ns to the threshold.
- **Levels are unaffected:** the input draws at most 50 nA, so no drop across R40. ESP32-S3 thresholds are 0.75 and 0.25 of the supply.
- **Fix:** R40 to 470 ohm (C23179, already on the list). Not worth a board on its own: a conflict needs a firmware error and 20 mA for a short time is unlikely to do damage.

### 4. NOTE. "One flash is too short to see" is probably not true, and "steady light" has a harmless grey zone

- **Confidence:** LIKELY (my estimate of visibility; confirm on the first board).
- One flash puts 12.2 mA through D8 for 47 us (0.58 uC). At the datasheet's brightness that is a few microcandela-seconds: probably a faint red blink at arm's length in a dim room, and several flashes per shot more so. This is not a fault.
- Any repeated flashing faster than about 50 per second looks steady. At 100 flashes per second the lamp averages about 57 uA and glows dimly while the emitters are at 0.5 % duty. The lamp errs on the safe side.
- **Fix (documents):** "A faint blink at each shot is normal. A light that stays on is not."

### 5. NOTE. R37 and R38 isolate fully only while the 3.3 V rail is on; ARM has no such protection 2.5 mm from the same pad

- **Confidence:** VERIFIED (TI absolute maximum tables; pad gaps measured from the board file).
- With 3.3 V on, see "sound" below. With 3.3 V off and USB-C power on (the state of step 10.2), a bridge from TP9 to R5 pad 1 (`/VBUS`, gap 1.36 mm) feeds U5 pin 5 and U4 pin 2 through 10 k. Nothing holds the node, and both pins are rated to 6.5 V absolute; the only exemption in the footnote is for negative voltage. The current is at most 1.5 mA (2 mA at 20 V), so damage is unlikely but not excluded by the datasheet.
- TP8 is 1.92 mm from the same pad (same reasoning). TP11 (`/ARM`, straight to U2 pin 3, U3 pin 3 and through 470 ohm to GPIO9) is 2.47 mm from it. That is the TP17 hazard of rev M at a larger distance.
- **Fix:** none needed for this order. If the layout is opened: move R5 or the row. Otherwise keep probes off TP9 to TP11 while only USB-C power is on.

### 6. NOTE. `/RAD_REF` passes the radar module's pins on the front at 0.26 mm

- **Confidence:** VERIFIED by measurement.
- The 0.25 mm front track runs at y 24.4 between the module's ground pad and its pin row: 0.255 mm from the pads of A1 pins 1, 2 and 3, then down between pins 3 and 4 at x 13.0 (0.265 mm from pin 4, 0.325 mm from pin 3). The brief's clearance claim for A1 covers the back only.
- A1 is soldered from the back and the track is under solder mask, so the risk is low. A bridge to pin 4 or to the module's cover is harmless (same potential). For the lead to weigh with the layout reviewer.

### 7. NOTE. Smaller points

- **R39 in a double fault.** Q1 shorted and no emitter string conducting: 12.2 mA continuous, 150 mW in a 100 mW part (https://www.lcsc.com/product-detail/C21190.html). D8 stays inside its rating. Every single fault is far below (table below).
- **Idle glow.** Q1's leakage (1 uA max at 25 C, 5 uA at 55 C, at 40 V: https://www.aosmd.com/pdfs/datasheet/AOD4184A.pdf) now returns through D8 rather than the emitters, because a red LED conducts at a lower voltage than two 2.8 V emitters. D4's reverse leakage is in parallel with D8 and normally far larger, so D8 should stay dark; no datasheet guarantees it. Look at D8 in a dark room at step 10.1.8. If it glows and the files are open: 100 k across D8 (C25803).
- **R42 is a single point.** If it is missing, both gain legs float and the two channels cross-couple. Add to 9.1: C87 pad 2 to ground reads under 1 ohm.
- **C106 is 5.5 mm of track from A1 pin 3**, C107 about 4 mm from pin 1, C108 3.3 mm from pin 5. At 2.4 GHz that length and a 100 pF 0603 above its self-resonance make the shunt modest (SUSPECTED; assumed 0.6 nH). Keep the "radio off" firmware rule.
- **J2 pin 1 is no longer a square pad** (all 22 pads are oval). The printed ANTENNA END and USB END are the only orientation marks.
- **TP27 is 1.4 mm from TP11 and 1.8 mm from J10 pin 1.** A bridge bypasses R102; with the SAFE shunt fitted GPIO9 is then shorted to ground. ARM stays low, so it fails safe.

## Answers to the six questions

### 1. Netlist regression: the designer's list is right

- I exported my own netlist from the rev N schematic with `kicad-cli` and compared it with `context/board.net` (0 differences, 518 pins) and with every pad of the board file (0 differences; 0 unconnected after a zone refill).
- Rev M to rev N, pin by pin: 11 references added (C106, C107, C108, D8, R37 to R42, TP27), 1 removed (TP17), 2 values changed (D2, R102), 2 test pads renamed with their nets (TP8 to `/OS1_TP`, TP9 to `/HOLD_TP`), and 7 existing pins moved: A1.5 to `/RAD_VCO`; C83.2 and C87.2 to `/RAD_REF`; R76.2, U9.1 and U9.7 to `/MIC_CMP_N`; U13.9 to `/ADC_DOUT`. 199 - 1 + 11 = 209 parts, 498 - 1 + 21 = 518 pins.
- Every difference is declared. Nothing declared is missing. The J1 lines differ only in order. The one wrong statement is the part-number claim (finding 1).

### 2. The lamp D8

**Orientation: correct (VERIFIED).**
- Symbol `Device:LED`: pin 1 = K, pin 2 = A. Footprint `LED_0603_1608Metric`: pad 1 at the marked end.
- Board: D8 pad 1 (K) at (27.0, 71.43) on `/SW`; pad 2 (A) at (27.0, 73.0) on `/IR_LED`; R39 pad 2 `/IR_LED`, pad 1 `/VBANK` at (27.0, 76.25). Tracks run 3 mm to D4's two pads. The print's closed end is at the top, on the cathode.
- Placement file: D8 rotation 270 for KiCad -90; D5 90 for 90. Same zero correction as D5 in rev M (180 for 180), which the rev M manufacturing reviewer confirmed against JLCPCB's footprint (cathode at the left). Consistent; I could not re-open JLCPCB's footprint myself.
- D8 and R39 are exactly in parallel with every emitter string, and D4 is anti-parallel to both.

**Ratings (KT-0603R):** 25 mA continuous, 5 V reverse, 1.6 to 2.4 V forward; peak 60 or 70 mA and 40 or 55 mW depending on the copy. Sources: https://www.lcsc.com/product-detail/C2286.html, https://jlcpcb.com/partdetail/Hubei_KENTOElec-KT0603R/C2286, and a datasheet copy at https://www.rcscomponents.kiev.ua/datasheets/KT-0603-R.pdf. The LCSC-hosted PDF would not open. I used the lower figure of each pair.

| State | Across lamp branch | D8 current | Lamp | Within ratings |
|---|---|---|---|---|
| Idle, bank at 14.5 V | about 0 V | leakage only | dark | yes |
| Bank charging from empty | about 0 V (0.2 uA through the snubber) | none | dark | yes |
| One 47 us flash | 14.25 V | 12.2 mA for 47 us | faint blink at most | yes (25 mA) |
| Fastest burst (47 us in 347 us) | 14.5 V falling to about 6.4 V | average 1.7 falling to 0.6 mA | clearly lit | yes |
| Switch stuck on | about 5.3 V | 3.4 mA | lit | yes (designer's 3.5 mA is right) |
| Stuck on, charger unplugged | 5.3 V falling | lit until about 1.8 V | lit for seconds | yes |
| Polarity check, 5.0 V 50 mA | 5.0 V | 3.1 mA | lit | yes |
| Polarity check, supply reversed | -0.3 V (D4) | none | dark | yes |
| Q1 turn-off | reverse: D4's forward drop plus a wiring spike | none | - | yes, see below |
| Bank at 20 V (wrong charger voltage), flash | 19.2 V | 17 mA | - | yes |

- **Turn-off reverse voltage:** D4 (0.55 V at 3 A: https://www.lcsc.com/product-detail/C8678.html) clamps `/SW` to `/VBANK` 3 mm from D8. My estimate is under 1 V for some tens of nanoseconds, plus a spike of a few volts for about 10 ns from D4's own inductance. R39 limits any reverse current to milliamps and, with the LED's capacitance, filters a spike that short. No DC state puts reverse voltage on D8 beyond D4's drop. LIKELY: not measurable without an oscilloscope.
- **Can it be dark while the emitters are lit?** No. Two emitters in series need about 4.6 V or more (2.8 V typical each at 350 mA, emitter datasheet); D8 lights from about 1.7 V across the same two nodes. Only a failed or reversed D8 or R39 makes it lie (finding 2).
- **Effect on the strobe:** none. No new path to ground. Flash current through Q1 rises by 12 mA in 14.4 A (0.13 mV at TP4). The snubber sees a few tens of pF behind 1 k. The eye-safety numbers do not change: lamp current does not pass through an emitter.

### 3. R37 and R38: the claim holds with the 3.3 V rail on

Datasheets: https://www.ti.com/lit/ds/symlink/sn74lvc1g123.pdf, https://www.ti.com/lit/ds/symlink/sn74lvc1g10.pdf, https://www.ti.com/lit/ds/symlink/sn74lvc1g02.pdf. Output drive: 0.4 V max at 16 mA low, 2.4 V min at 16 mA high (3 V supply), so at most 25 and 37 ohm. Thresholds 2.0 V and 0.8 V.

| At TP8 or TP9 | Current in 10 k | Shift of `/OS1_Q` or `/HOLD` | Result |
|---|---|---|---|
| Short to ground | 0.33 mA | under 15 mV | none |
| Short to 3.3 V | 0.33 mA | under 10 mV | none |
| 15 V (R5 pad) | 1.2 to 1.5 mA | under 45 mV, inside the 0.5 V output limit | none |
| 20 V | 1.7 to 2.0 mA | under 65 mV | none |
| Logic analyser, 100 k | 30 uA | under 2 mV | none |

- Both resistors sit at the chip end (R37 at (78.4, 22.3), R38 at (83.5, 23.4)). The un-isolated nets stay between the socket rows, 3.8 mm or more from any J2 pad; only the isolated branches cross the row.
- The inputs have no clamp to the supply (5.5 V tolerant, clamp current rated for negative voltage only), so the isolation rests on the driving output. That is why it fails with the rail off (finding 5).
- **Logic analyser:** reads 3.0 V for high (3.3 V x 100/110), above a 2.0 to 2.3 V threshold. LIKELY: the analyser's real input is not known. With about 30 pF the edges arrive about 0.2 us late, both alike, so a 47 us width reads right to well under 1 %. Cross-check once: TP8 and TP10 (no resistor) must show the same pulse.
- **New adjacency, checked and safe:** TP7 (`/FLASH_CMD`) is now 1.4 mm from TP10 (`/GATE_LOGIC`). A bridge cannot bypass the limiter: R30 (100 ohm) against U4's output leaves at most 0.59 V, under the gate driver's 1.0 V lower threshold (https://www.ti.com/lit/ds/symlink/ucc27511a.pdf), and the command can then never rise, so no flash at all.

### 4. R40 and R41

- **R41 (470 ohm): sound and it protects.** LM393 output low is 150 mV typical, 400 mV max at up to 4 mA (700 mV over temperature); here it sinks 0.7 mA. The pin sees that plus at most 34 mV if the 45 k internal pull-up is on: well under 0.825 V. If GPIO18 is driven high against the comparator: 6.6 mA, inside the 20 mA continuous sink rating (https://www.onsemi.com/pdf/datasheet/lm393-d.pdf). The pull-up is on the comparator side, TP16 on the controller side, as declared.
- **It is used at every power-up:** Espressif lists a high-level glitch of about 60 us on GPIO18 and a low-level one on GPIO4.
- **R40:** levels and timing sound; protection partial (finding 3).
- **R102 at 470 ohm:** ARM computes to 2.73 V (2.67 to 2.86 V over the LED's forward range) against 2.0 V. The SAFE shunt draws 7 mA from GPIO9. Sound.

### 5. Radar module

- **Pins match datasheet page 4:** 1 IF Q, 2 VCC, 3 IF I, 4 GND, 5 VCO.
- **100 pF on IF_I and IF_Q: allowed.** The outputs are 50 ohm with a 1 k typical load; the corner is 32 MHz and the phase error at 16 kHz is 0.03 degree. Nothing in the datasheet forbids it.
- **100 pF on the VCO pin: allowed, no frequency or start-up change.** The pin is an internal source of about 0.9 V behind 570 ohm, limits -0.5 to 2.0 V. A capacitor draws no DC, so the pin stays at its own voltage and the "pin open" frequency condition is kept. It charges in about 0.3 us against a turn-on time of 1 to 6 s. Below about 2.8 MHz the pin follows the module's own reference, not board ground, so flash ground shift is not coupled in. A shorted C108 would shift the carrier by about +50 MHz (-55 MHz/V x -0.9 V) without damage.
- **`/RAD_REF` through one 0 ohm link: correct.** Only C83.2, C87.2 and R42.1 are on it. R42 pad 2 has its own track to A1 pin 4, 3 mm away. No zone is on the net. Track resistance and R42 are negligible against the 1 k gain resistors (channel crosstalk through the shared link under -80 dB).
- **Anything else to move?** No. C89 (bias bypass) and R97 stay on plain ground: that path reaches the output at about 0.6 to 1.7 times in band, against 100 times for the gain legs in rev M. C106 to C108 belong on plain ground. The op-amp inputs still have no RF filter of their own (the rev M reviewer's second suggestion was not taken).

### 6. J2 pads

- **Board and Gerber agree:** all 22 pads oval, 1.5 mm along the row, 2.0 mm across, 1.0 mm hole (aperture `O,1.5X2.0`, drill T4 1.000). J3 unchanged at 1.7 mm round.
- **Annular ring:** 0.25 mm along the row, 0.5 mm across. JLCPCB's page gives 0.20 mm recommended and 0.15 mm minimum for plated holes on multilayer boards (https://jlcpcb.com/capabilities/pcb-capabilities). Acceptable.
- **Hole to track:** 0.645 mm for the five crossings against 0.28 mm minimum, 0.35 mm recommended.
- **Hand soldering:** the land is larger than the old round pad (1.73 against 1.48 mm2 outside the hole) and the gap between neighbours grew from 0.84 to 1.04 mm. Sound.

## Where the designer's claims are right

- The whole change list (parts, values, nets, counts 209 and 518).
- D8: orientation, 3.5 mA in the fault, lit when the switched bus is low, dark otherwise.
- R37 and R38 at the source end; TP9 1.4 mm from R5's pad (1.36 mm measured).
- R41 with the pull-up on the comparator side; ARM at about 2.7 V.
- R42 at the module's ground pin; C108's net has no other connection.
- J2 pad size, and 0.395 mm from crossing to pad (1.04 mm gap, 0.25 mm track).

## What I could not check

- JLCPCB's own footprints for C2286 and C115250 (the footprint service refused automated access). D8 rests on the rev M reviewer's table; D2 on nothing independent.
- The KT-0603R PDF hosted by LCSC; I used a mirror copy and the two product pages.
- Anything needing an oscilloscope: the turn-off spike across D8, real leakage, whether one flash is visible.
- The logic analyser's real input resistance and threshold.
- The K-LC2's behaviour beyond its six-page datasheet; RFbeam's amplifier note (AN-04) says nothing about the VCO pin.
- The controller board's pin order, TP2's new position and the copper claims outside my slice.

Scratch files: `/home/claude/reviewN/pins/` (`cmp.py`, `netcmp.py`, `near.py`, `d8.py`, crops, `work/my.net`).
