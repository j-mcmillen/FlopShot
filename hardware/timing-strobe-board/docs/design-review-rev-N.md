# FlopShot timing and strobe board: follow-up review of rev N

6 December 2026. Three independent reviewers looked at what changed between rev M and rev N: the changed parts and nets, the new copper, and what goes to JLCPCB. This is a follow-up to `design-review-rev-M.md`, not a second full review.

**Verdict: no blocker and no major finding. Rev N can be ordered as it stands, but one more small layout pass is recommended first.** The reviewers found one place where a single solder bridge or probe slip would light the emitters continuously (item A1). It was already in rev M and nobody saw it. It costs one capacitor turned half a turn.

- The netlist change from rev M is exactly the declared one: 11 parts added, 1 removed, 2 values changed, 7 pins moved. 209 parts, 518 pins.
- The placement file is right for all 169 parts on all 55 part numbers, checked from scratch against JLCPCB's own footprints. The check was proved on rev M first: it reproduces the ten known rev M errors.
- An independent design rule check passes (0 violations, 0 unconnected), and the checker was proved with injected faults. The Gerber and drill files regenerate identically from the board.
- Every copper claim made for rev N was measured and is correct, with three small qualifications (section F).
- JLCPCB has stock of every line today.

**Owner's decision, 6 December 2026:** no further layout pass. Rev N is ordered as it stands. Items A1 and B1 to B9 stay listed here for a later revision. The first-power procedure carries the precautions for A1. After this review the owner ran KiCad 10.0.8 on rev N: design rules 0; electrical rules 0 errors and 22 library warnings.

**Corrections after the review, 6 December 2026:** (1) Price: section F says the rails take the panel over a 100 x 100 mm low-price size. JLCPCB's $2 offer does not apply to a 4-layer board above 50 x 50 mm in any case; read the price in the quote. (2) Rails: ask for them on the top and bottom edges; the left and right edges carry J4, J5 and J1. The assembly notes now say so. (3) Item C5: a very dim glow of D8 seen only in the dark is MOSFET leakage, not a fault; the procedure now says so.

**Order, 6 December 2026:** the owner ordered rev N from JLCPCB with Economic assembly (255 +/- 5 C), not the Standard assembly this review recommended, and accepted the risk to the emitters (rated 245 C for 10 s). The first-board checks now include a brightness comparison of the twelve emitters.

## How the review was done

| Reviewer | Slice |
|---|---|
| pins | Changed parts and nets against their datasheets; netlist compared with rev M pin by pin; the IR ON lamp in every state |
| layout | The copper, measured with the reviewer's own scripts; a sweep of every bare pad above 5 V against every low-voltage pad; comparison with rev M |
| manufacturing | Placement file against JLCPCB's footprints, parts file, Gerber and drill files, assembly notes, stock |

Each reviewer started cold, with one written brief and no view of the design conversation. The lead then re-checked the findings the owner would act on.

- **Confirmed:** re-checked by the lead from the board file or from the source data.
- **Reviewer-verified:** the reviewer showed a datasheet reference, a measurement or a calculation, and the lead did not re-check it.
- **Suspected:** plausible, but needs a measurement or a document nobody could open.

**Limit of this review:** the lead also designed rev N. The lead's re-checks confirm numbers; they are not a second independent opinion. The raw reports are in `design-review-rev-N-reports/`.

Coordinates are millimetres from the board's top-left corner (page coordinate minus 100).

## A. Change before ordering (recommended; none is a blocker)

All of section A and B needs the board routed once more, so they go together or not at all.

### A1. The gate driver's input pad is 0.60 mm from a 12 V pad. Confirmed (geometry).

- C103 pad 2 (`/GATE_DRV`, at 61.8, 61.1) and C20 pad 1 (`/DRV_VDD`, 12 V, at 61.85, 59.3) are 0.600 mm apart, edge to edge. Both are bare.
- `/GATE_DRV` is the driver's input, after the AC coupling capacitor. 12 V on it holds the driver on for as long as the bridge lasts. The flash limiter, ARM, the SAFE shunt and the AC coupling are all upstream and cannot stop it. Only R2 and R3 then limit the light: the documented fault case. The IR ON lamp would show it.
- The 12 V feed also runs up the middle of U1 between its pin rows, 0.25 mm from the output pads, under mask.
- Rev M has the same spacing. The rev M bring-up advice was to measure the driver supply at C20, which is this pad.
- **Fix:** turn C20 half a turn, so its ground pad faces `/GATE_DRV`. Bring 12 V to U1 pin 1 from outside the package.
- **Until then:** measure the driver supply at R101 (the pad at 68.0, 65.3), never at C20. Before the first 15 V, check with an ohmmeter that R34's pad at (61.8, 62.8) reads about 10 k to ground.

## B. Worth fixing in the same pass

1. **A 3.3 V via 0.25 mm from the ARM test pad.** A `+3V3` via at (85.5, 47.7) and a `+3V3` track 0.42 mm from TP11, both under mask. 3.3 V on ARM arms the limiter without the firmware; it does not fire a flash by itself. Fix: keep `+3V3` and `+5V` copper 1.5 mm from TP11, TP27 and J10 pin 1. Confirmed.
2. **`/GATE_LOGIC` runs between the two pads of three parts:** C20 (0.225 mm from its 12 V pad), R37 and R38 (0.275 mm from the `/HOLD` pad). Under mask. A bridge to `/HOLD` could weaken the 300 us hold-off; the others are safe. Fix: no foreign track between those pads. Confirmed.
3. **`/RAD_REF` crosses the radar module's pin row.** The router took it between A1 pins 3 and 4 and along the pin row at 0.255 mm, a 38 mm detour, under the module. It is electrically a true single point. A bridge there is mild (it grounds one radar output or bypasses R42). Fix: draw it by hand below the pin row. Confirmed.
4. **The 5 V rail passes the DEBUG header at 0.24 to 0.30 mm** from the front pads of J12 pins 2, 3, 4 (3.3 V controller pins) and 6. J12 is soldered by hand. Fix: take it past on the back, or 1 mm lower. Confirmed.
5. **R40: 100 ohm to 470 ohm.** If firmware ever drives GPIO4 against the converter's output, 100 ohm allows 13 to 23 mA and the converter's only stated limit is 10 mA. 470 ohm gives 5 to 7 mA. Timing is unaffected. Reviewer-verified.
6. **A resistor across the IR ON lamp (100 k).** The MOSFET's leakage now returns through the lamp or the clamp diode. The lamp should stay dark, but no datasheet guarantees it, and a part cannot be added later. The lead's recommendation; the reviewer suggested it only if the lamp is seen to glow.
7. **Spacing of four bare pads:** TP2 (gate) is 2.4 mm from a 5 V pad (C105); TP19 is 2.4 mm from an 11 V pad (C99); a 3.3 V track runs 0.40 mm from the lamp's `/SW` and `/VBANK` pads; a `+5V` via sits under the trimmer RV1, whose underside nobody could see in a drawing. Reviewer-verified.
8. **J2's oval pads exist only in the board file.** "Update footprints from library" in KiCad would restore round pads without a warning. Fix: put the oval-pad socket in the project library. Suspected (needs KiCad 10).
9. **Heat copper at R3:** its `+15V` pad has only a 1.2 mm link to R2's block. Reviewer-verified.

## C. Checks for the first board (added to the procedures)

1. **Polarity check, lamp reading.** With 5.0 V on TP1 and TP3: lamp lit means normal. Supply at 5.0 V and lamp **dark** means D8 or R39 is faulty or D8 is the wrong way round, and the lamp cannot be trusted. Supply near 0 V and lamp dark means a shorted string or a reversed supply.
2. **R42.** C87 pad 2 to ground must read under 1 ohm. If R42 is missing, both radar gain legs float.
3. **Driver input.** R34 to ground about 10 k, before 15 V (see A1).
4. **Probing.** Tape over C22 and R24 when probing TP4: a slip there joins the switched bus to ground through 10 ohm and lights the strings dimly. Keep probes off the limiter test row while only USB-C power is on.
5. **Lamp at idle.** At the first 15 V, look at D8 in a dark room: it must be dark.
6. **A faint blink of D8 at each shot is normal.** A light that stays on is not. Flashing faster than about 50 per second also looks steady, which errs on the safe side.
7. **J13.** R107's pad is 0.47 mm from J13's housing: check that the housing sits flat before soldering.

## D. Checked and found sound

- **Lamp D8:** right way round in the schematic, on the board and in the placement file. Lit when the switched bus is low, dark otherwise, inside its ratings in every state (12 mA for 47 us in a flash, 3.4 mA in the fault, 17 mA on a 20 V source). It cannot be dark while the emitters carry current unless it or R39 is faulty. It does not change the strobe or the eye-safety numbers.
- **R37, R38:** with the 3.3 V rail on, a short of TP8 or TP9 to ground, 3.3 V, 15 V or 20 V shifts the limiter's signals by under 65 mV. A logic analyser reads 3.0 V for high through them.
- **R41, R102:** levels sound; R41 protects the comparator; ARM computes to 2.73 V.
- **Radar module:** 100 pF is allowed on the I and Q outputs and on the VCO pin; no change of frequency or start-up. `/RAD_REF` through one 0 ohm link is correct, and nothing else needs to move onto it.
- **J2 pads:** annular ring 0.25 mm along the row and 0.50 mm across, against JLCPCB's 0.20 mm recommended. The five crossings are 0.395 mm from each pad. Larger solder land than before.
- **Socket row:** no adjacent-pin bridge and no crossing defeats the 47 us limit. On the back, no track or via of another net is within 1.05 mm of a J2 pin (rev M: 0.225 mm).
- **Placement file:** every polarised part lands with the right pin on the right pad; largest pad-centre difference 0.34 mm, which is a land-pattern difference, not a rotation. D2's new part number was checked from scratch. The silkscreen polarity marks agree with the file.
- **Files:** 13 Gerber and drill files, 408 holes each matched to a pad or via, tooling hole openings correct, paste on every pad that needs it, nothing that would stop JLCPCB's checks.
- **Strobe loop, gate drive, radar inputs, analogue areas:** as rev M or better. Track on the back fell from 576 to 408 mm.

## E. What nobody could check

| Item | What would settle it |
|---|---|
| Rev N in KiCad 10 | The owner runs the Design Rules Checker and the Electrical Rules Checker |
| JLCPCB's placement preview | Look at D8 and D5 first, then C3, C4, the emitters, J4, J5, U1, U3, RV1, Q1, U14, J1 |
| The trimmer's underside (a 5 V via is under it) | Bourns' drawing of the TC33X-2, or item B7 |
| The turn-off spike across D8; whether one flash is visible | Needs an oscilloscope or the first board |
| How JLCPCB makes solder mask over vias and fine gaps | Items B1, B2 and B7 depend on a mask defect |
| Whether the order form lets JLCPCB add edge rails, and the price of Standard assembly | The order page |
| Whether today's stock holds | Read it again at upload |

## F. Findings raised and dropped, and corrections to the designer's statements

- **"Rev N adds no part number" was wrong.** D2 (C115250, MDD SMAJ20A) is new. Two reviewers caught it. The manufacturing reviewer and the lead each checked its footprint: cathode on pad 1, same side as KiCad's, placement right.
- **"Stock zero for J1 and J4/J5" was wrong.** That figure was LCSC's warehouse. JLCPCB's own stock on 6 December 2026: J1 2,680; J4/J5 90 to 140 (it moved during the review); emitters 1,030; **U1 (gate driver) 22**. Lead-confirmed for U1, J1 and J4/J5.
- **"No copper within 1.0 mm of a J2 pin on the back"** is true of tracks and vias. Ground fill, under mask, is 0.20 mm from every hand-soldered pin on every layer. A bridge to ground is the safe direction. The documents now say "tracks and vias".
- **"Heat copper at both pads of R2, R3 and R98"** is not quite true of R3 (item B9).
- **"The 5 V rail no longer runs between the rows"**: it does not cross the limiter, but it enters 5.6 mm at the right end to reach C42.
- **"One flash is too short to see"** is probably not true of the lamp: a faint blink is likely (item C6).
- **"Three ordinary extended parts"**: 25 of the 55 lines are Extended in JLCPCB's data. Expect the real fee in the parts step.
- **Dropped:** the crossings join their routed tracks 0.01 to 0.07 mm off line. KiCad counts them as joined and the copper holds when shrunk by 0.1 mm per edge. No action.
- **Standard assembly:** 5 mm rails make the panel 99 x 109 mm, over the 100 x 100 mm low-price size. Cost only.
