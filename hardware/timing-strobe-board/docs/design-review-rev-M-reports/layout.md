# Layout review (reviewer `layout`): FlopShot timing and strobe board, rev M

All positions are in mm from the top left corner of the board, front view. All measurements were taken from
`timing-strobe-board.kicad_pcb` with pcbnew 7.0.11 and shapely (scripts and pictures are in this folder).
Assumed copper: 35 um outer, 17.5 um inner (JLCPCB's default inner weight is 0.5 oz,
https://jlcpcb.com/capabilities/pcb-capabilities). Assumed front-to-plane spacing 0.2 mm: I could not confirm
JLCPCB's stack-up figure, so every inductance below scales with it.

## Verdict

No blocker and no major finding in the copper. The hand-drawn flash loop is sound. The autorouter put nothing
beside or under the switched bus, the gate or Q1, nothing foreign through the radar or microphone front ends,
and the limiter's timing nodes are short and protected by their own 10 nF capacitors. What remains is a list of
minor items, two of them worth acting on before first power (probe-slip hazards, and the hand-solder row).

## Design rule check, re-run

- Copy of board, project file and `.kicad_dru` in `drc/`. `pcbnew.WriteDRCReport`, all track errors:
  0 violations, 0 unconnected, 0 footprint errors, both with the stored fill and after refilling.
  Refill leaves the fill areas unchanged (F 6209 mm2 in 43 pieces, In1 and In2 9228 mm2 in 1 piece each,
  B 8701 mm2 in 3 pieces).
- The project sets `min_connection` to 0, which switches the neck-width test off. With it at 0.25 mm (`drc2/`):
  13 warnings, all fill necks of 0.20 to 0.25 mm in the ground fills. Harmless.
- Against JLCPCB's stated limits (same URL): track and gap 0.25/0.20 mm (limit 0.09/0.09), vias 0.6/0.3 and
  0.8/0.4 mm (limit 0.25/0.15), copper to edge 0.5 mm (limit 0.2), smallest pad-to-pad gap 0.20 mm at J1, U2,
  U5 (mask bridge limit 0.10). One figure is under: J1's two 0.65 mm peg holes are 0.19 mm from J1's own
  ground pads (JLCPCB: "NPTH to Track 0.2 mm"). It is GCT's land pattern and both pads are ground. NOTE only.

## Findings, ranked

### L1. MINOR. Bare test pads where one probe slip does damage or fires the emitters. VERIFIED (distances), consequence by calculation.
- **TP17 (+15 V) is in the logic test row.** TP17 (87.95, 46.4) to TP11 ARM (85.05, 46.4): 1.40 mm bare pad to
  bare pad. To J10 pin 1 (ARM, 91.35, 46.3): 1.80 mm. The first-power procedure (`hardware-design.md` line 294)
  has the owner put a meter probe on TP17. A slip puts 15 V on ARM, which goes to U2 pin 3, U3 pin 3 and,
  through R102 1 k, the controller's GPIO9. Those are 3.3 V logic inputs (I did not open their datasheets for
  the absolute maximum). A dead U2 or U3 means a new board under the no-rework rule.
- **TP3 (SW) and TP2 (gate).** TP3 (43.45, 61.7) to R23 pad 1 (ISENSE): 1.27 mm. To TP4: 2.10 mm. To the bare
  drain tab of Q1: 2.35 mm. TP2 (54.85, 65.2) to the drain tab: 1.75 mm (and 0.30 mm to the SW bus, which is
  under mask). SW to ISENSE or SW to ground bypasses Q1 and the whole limiter; gate to drain turns Q1 on as a
  diode. Either way the bank empties through the six strings: about (14.4 - 7.5) V / 0.5 ohm = 14 A at first,
  falling with a time constant near 1 ms (0.5 ohm x 2 mF), then about 0.24 A for as long as the short lasts.
  That is roughly 20 times the energy of one 47 us flash, with no limiter. For the eye-safety reviewer.
- **Fix without a new board:** read +15 V on the lower pads of D1 (74.15, 62.0) or D2 (69.75, 62.0), both
  +15 V and 1.8 x 2.5 mm, not on TP17; put polyimide tape over TP17 after that. Cover the emitters whenever a
  probe is on TP2, TP3 or TP4, and tape over Q1's tab before probing TP2. **With the files open:** move TP17
  out of the logic row; move TP3 5 mm from R23 and TP4.

### L2. MINOR. Limiter nets thread the socket row the owner solders by hand. VERIFIED.
Gaps from mask-covered track to a J2 pad:
| Net | Layer | Passes between | Gap |
|---|---|---|---|
| /OS1_Q (to TP8) | back (solder side) | J2.13 and J2.14 at x 75.25 | 0.225 mm to J2.13 |
| /HOLD (to TP9) | back (solder side) | J2.14 and J2.15 (ARM_MCU) at x 77.85 | 0.285 and 0.305 mm |
| /GATE_LOGIC | front | J2.16 and J2.17 (FSIN_B_CMD) at x 82.95 | 0.305 and 0.285 mm |
| /FLASH_CMD | front | J2.11 and J2.12 at x 70.25 | 0.305 and 0.285 mm |
| /ARM | front | J2.15 and J2.16 at x 80.45 | 0.345 and 0.245 mm |
| /RAD_5V | back | along J2.1 to J2.7 at y 29.3 | 0.30 mm |
| +3V3 | back | between A1.2 and A1.3 at x 15.05 | 0.265 and 0.325 mm |
Only solder mask stands between these and a hand-made joint. A bridge from HOLD to J2.15 would let the
controller's ARM pin fight the hold-off output; GATE_LOGIC to J2.17 would let the camera B trigger pin drive
the gate path. Unlikely, but these are the safety nets.
- **Fix without a new board:** before the controller is first fitted, meter check for no continuity:
  J2.13 and J2.14 to TP8; J2.14 and J2.15 to TP9; J2.16 and J2.17 to TP10; J2.11 and J2.12 to TP7.
- **With the files open:** take OS1_Q and HOLD to their test points without crossing the J2 row on the back
  (or centre them: 0.295 mm each side is available), and keep GATE_LOGIC off the row.

### L3. MINOR. /FSIN_B_CMD runs under U10, 0.224 mm from its soldered centre pad. VERIFIED.
Track (85.85, 48.3) to (85.85, 58.3), 4.35 mm of it between U10 pad 11 (GND, the chip's only ground, gets
paste) and pins 6 to 10 (gap 0.35 mm to the pins, CC1 and CC2 among them). Under mask, so it passes DRC. A
solder bridge would hold camera B's trigger at ground: no damage, camera B never fires, and it cannot be
reworked. **Fix:** with the files open, route it outside U10 (the same net already passes 0.265 mm from
J12 pin 1). Without: check J2.17 to ground reads open before first power.

### L4. MINOR. Decoupling capacitors that are close in a straight line but far along the copper. VERIFIED.
| Supply pin | Nearest capacitor | Straight | Along copper |
|---|---|---|---|
| U13.4 (PCM1808 3.3 V) | C97 100 nF | 2.4 mm | 16.3 mm, two vias, 0.25 mm track |
| U2.8 (first one-shot) | C31 100 nF | 3.1 mm | 8.7 mm, two vias |
| U5.8 (hold-off one-shot) | C32 (C35 is 10.1 mm) | 4.8 mm | 7.0 mm |
| U4.5 | C33 | 2.9 mm | 2.1 mm (good) |
| U3.5 | C33, C32 | 2.8 mm | 2.3, 3.1 mm (good) |
The router joined U13.4 and C97 only through the back layer. About 6 nH in the loop. These are slow, low
current parts, so I expect them to work. **Fix (files open):** join U13 pin 4 to C97 pad 1 directly on the
front (they are 2.4 mm apart); feed U2 pin 8 through C31. Full table in the section on power below.

### L5. MINOR. Sense path: the narrowest neck in the 15 A loop, and what TP4 really reads. VERIFIED (geometry), calculation.
- Q1 source (47.17, 56.36) to R23 pad 1: one 1.0 mm track, 2.05 mm between pad edges. About 1 milliohm and
  1 nH, inside both the power loop and the gate loop. Heating per flash is 0.04 K (adiabatic), so it is safe.
  **Fix (files open):** widen to 2.2 mm (the pad is 2.2 mm tall).
- R23 pad 2 reaches ground through three 0.8 mm stubs to three 0.8/0.4 vias at x 36.1 (about 0.2 milliohm),
  and the plane itself drops 2.9 mV between those vias and the ground post TP24 during a flash (plane
  simulation, `planesim.py`, 0.5 milliohm per square). TP4 against TP24 reads up to about 4 to 5 % high; against
  TP25 or TP26 up to about 6 % (less if the outer fills share the current). **No board change needed:** use TP24 as the scope ground and note the offset.

### L6. MINOR. Controller antenna over solid copper and beside the radar inputs. SUSPECTED.
From the README's own figures the antenna overhangs this board at about x 37 to 42, 8.5 to 10 mm above four
solid copper layers, about 10 mm from the radar module's can, with the H1 screw head about 3 mm away in plan. Espressif
advises placing the antenna outside the base board or cutting the board away under it
(https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32s3/pcb-layout-design.html).
Expect reduced radio range. The radar I and Q inputs (15.6 and 20.9 mm of track into a gain of 101, no RF
filter) are 10 to 25 mm from that antenna, so transmit bursts may show as steps on TP19 and TP20.
**Confirm:** scope TP19 and TP20 with the radio transmitting. **Fix without a board:** firmware keeps the
radio silent while it samples the radar, or uses USB only.

### L7. NOTE. The 2 W resistors have almost no copper. VERIFIED.
R2 and R3: pad 1 on a 0.5 mm track, pad 2 on a 1.0 mm track, 3.5 mm long. R98: 0.5 mm tracks. In normal use
they dissipate little. With Q1 stuck on they carry about 0.12 A each, about 1 W each, continuously, on pads
with no heat spreading. Add copper to their pads when the files are open.

### L8. NOTE. Front fill islands on one via. VERIFIED.
The front fill is 43 pieces. None is floating. 22 of the 42 small ones are tied by a single via, the largest
being 110 mm2 (x 40.6 to 68.3, y 44.1 to 52.4, one via at (56.25, 47.1) plus J13 pin 2). The 20.2 x 19.6 mm
ground patch under the radar module is tied by four 0.4 mm spokes and has no via. Add vias when the files
are open. The README sentence "each ground pad on the front has a short stub and a via" is not exact:
15 surface-mount ground pads rely on the fill or a neighbour (list in `spokes.py` output).

### L9. NOTE. U10's centre pad has two open 0.6/0.3 vias in it. VERIFIED.
At (84.45, 55.35) and (84.45, 57.15). They are the only vias inside a pasted pad on the board. JLCPCB fills
and caps vias in pads by default only from six layers up (same capabilities page), so some paste will wick
into them, and this pad is the chip's only ground. The joint cannot be inspected. If D3 does not light on a
PD charger, suspect this first. Files open: move the vias just outside the pad.

### L10. NOTE. Small router artefacts. VERIFIED.
- Five 45 degree forks outside pads: +3V3 (62.05, 36.8), /ARM (74.05, 14.0), /OS1_Q (76.95, 12.9),
  /VBUS (88.45, 59.1), GND (12.21, 62.7). No dangling ends, no zero-length segments.
- +3V3 crosses J10 between pin 1 (ARM) and pin 2 at 0.225 mm, on the front.
- /MIC_TRIG_N runs 10 mm within 1.2 mm of /MIC_IN and passes between U9's pin rows. I estimate 0.014 pF from
  the routing, small against the capacitance between U9's own pins 1 and 2. The comparator has no hysteresis,
  so expect several edges per trigger whatever the layout: firmware should act on the first edge.

## Answers to the six questions

### 1. The flash loop
| Segment | Copper | Narrowest neck |
|---|---|---|
| C3+ (75.05, 92) and C4+ (23.85, 92) to the bus | pads 4.4 x 2.5 mm | full width |
| /VBANK bus, y 92, x 23.85 to 75.05 | 2.5 mm, 51.2 mm long | 2.5 mm |
| bus to each lower emitter anode | 2.0 mm, 4.2 mm long | 3 x 0.6 mm links between the two anode lands |
| emitter to emitter | 1.5 mm, 2.8 mm long | 3 x 0.5 mm fan, 1.3 mm long |
| upper emitter to its 3.0 ohm resistor | 1.5 mm | 3 x 0.5 mm fan |
| resistor to /SW bus | 1.5 mm, 1.54 mm long | 1.5 mm |
| /SW bus, y 67.5, x 29.85 to 64.45 | 2.5 mm, 34.6 mm long | 2.5 mm |
| bus to Q1 tab | two 2.5 mm tracks | 5.0 mm in total |
| Q1 source to R23 | 1.0 mm, 2.05 mm between pads | **1.0 mm** (L5) |
| R23 pad 2 to planes | 3 stubs 0.8 mm + 3 vias 0.8/0.4, 4 spokes 0.4 mm | |
| planes to C3-, C4- | 4 stubs 0.8 mm + 4 vias 0.8/0.4 each, 4 spokes | |
| C5 to C8 (10 uF) | + pad on the bus under strings 1, 2, 5, 6; - pad: one 0.8/0.4 via each | |
- No via and no other net anywhere in /VBANK, the strings or /SW. Nothing on the back under them.
- Return: both inner planes are one piece each. Under the strings and buses (x 26 to 72, y 65 to 97) the
  first plane has one opening, a 1.0 mm via clearance at the edge of that area.
- Evenness: the buses are fed from both ends and Q1 sits at the middle (x 49.45). Bus drop at 15 A is about
  21 mV to the outer strings and 20 mV to the inner ones, against about 7.2 V across each 3.0 ohm resistor.
  Imbalance from copper is under 0.1 %. Resistor tolerance and emitter voltage will dominate.
- Loop: the forward copper lies 0.2 mm above its return, about 60 to 75 mm of path, so the copper loop area
  is about 12 to 15 mm2 in section and the copper adds only about 2 nH. With typical package figures (not
  from datasheets) the whole loop is about 7 to 13 nH; L/R is about 20 ns. Q1's switching speed sets the edge.
- Current: adiabatic rise per 47 us flash is 0.002 K in the 2.5 mm bus at 7.2 A and 0.04 K in the 1.0 mm
  neck at 15 A. Average current is held under 0.44 A by R2 and R3. Recharge runs through 0.5 mm (+15V,
  20 milliohm) and 1.0 mm (to the bus) tracks: ample.
- Clamp D4 (29.85, 72 to 76) hangs on 1.5 mm tracks at the left end of both buses, about 10 nH to the far
  string. With the unclamped part (Q1, R23, capacitors, about 6 nH) I estimate 6 to 10 V above the bank at
  turn-off. Check TP3 on the first board (emitters covered).

### 2. What runs beside or under /SW, the gate track and Q1
Front layer, edge to edge, tracks only:
| Net | Nearest to /SW | Nearest to gate nets | Length within 5 mm of /SW |
|---|---|---|---|
| /VBANK_SNS | 2.40 mm (x 68.65, y 64 to 74) | 10.3 mm | 11.6 mm |
| +5V | 2.34 mm (a 0.3 mm stub at a via, 26.7, 65.1) | 2.9 mm | 1 mm |
| +15V | over 5 mm | 2.11 mm (y 52.9, x 40.8 to 55.4) | 0 |
| /FSIN_A_CMD | 3.56 mm (y 62.8, x 17 to 28) | 12.8 mm | 4.0 mm |
| /MIC_TRIG_N | 4.92 mm | 8.5 mm | 0 |
| /MIC_IN | 4.75 mm front (1.9 mm in plan on the back) | 20.8 mm | 0 front |
| /GATE_LOGIC | 4.88 mm (at C103) | 4.9 mm | 0 |
| /GATE_DRV (3.8 mm long) | 3.3 mm | 1.7 mm | 1.7 mm |
| /STB_A | 6.8 mm | 15.2 mm | 0 |
| /STB_B, /FSIN_B_CMD, /FSIN_A, /FSIN_B, /STROBE_A, /STROBE_B | 10.6 to 20.3 mm | over 16 mm | 0 |
| /RAD_I, /RAD_Q, /ADC_L, /ADC_R | over 16 mm | over 12 mm | 0 |
| I2S clocks and data | over 22 mm | over 18 mm | 0 |
Nothing but the power stage's own nets is within 2.3 mm of /SW. No back-layer track crosses under any
power-stage copper. /VBANK_SNS ends in 100 nF and /GATE_DRV sees U4 through 22 nF, so neither is at risk.

### 3. The limiter
- /RC1: 4.7 mm long (U2.7, R33.2, C30.1). /RC2: 4.8 mm (U5.7, R35.2, C34.1). No vias.
- Beside /RC1: +3V3 0.20 mm (the IC's own pin 8), /OS1_Q 0.70 mm, /FLASH_CMD 0.92 mm (4.8 mm within 2 mm),
  /ARM 1.66 mm. Beside /RC2: +3V3 0.20 mm, /GATE_LOGIC 0.27 mm (1.7 mm within 0.5 mm, 6.2 mm within 1 mm),
  /HOLD 0.70 mm.
- Each node carries 10 nF. Even 1 pF of coupling to a 3.3 V edge moves it 0.3 mV, about 0.02 % of the
  threshold; the real coupling is about 0.01 to 0.1 pF. Timing error from crosstalk is negligible.
- Under them on the back: /OS1_Q (x 75.25, y 12.9 to 29.1), /HOLD (x 77.85 and y 18.4), /FLASH_MCU
  (x 71.85) and two short +3V3 straps. Two ground planes lie between.
- Timing capacitor grounds: C30 pad 2 and U2 pin 6 use separate vias 7 mm apart; C34 pad 2 and U5 pin 6
  likewise about 4 mm apart. Acceptable.
- /GATE_LOGIC, 86.3 mm, front only: beside +3V3 (0.25 mm, 3.7 mm within 0.5 mm, inside the limiter); /ARM
  0.45 mm for 13.6 mm (x 83.0, y 31.8 to 45.3); /FSIN_B_CMD 0.55 to 0.8 mm for 12.3 mm on the other side
  over the same stretch; /VBANK_SNS 0.45 mm for 10.9 mm (y 48.1, x 69.3 to 80.1); +15V 0.33 mm for 2.5 mm
  (x 64.2, y 52 to 54.4); the TP7 to TP9 pads 0.82 mm. It is a driven logic output: expected crosstalk is
  tens of millivolts against a driver threshold above 1 V.

### 4. The inner planes
- One piece each, no track on either. Largest openings: mounting holes 3.71 mm; two of 2.96 mm where a via
  clearance merges with a J2 pin's (at J2.7 and J2.12); every other one 2.6 mm or less.
- No slot. J2 and J3 pins have 2.11 mm clearances at 2.54 mm pitch, leaving 0.43 mm webs (0.20 mm at the
  narrowest, beside a via). The radar pin row leaves 0.33 to 0.43 mm webs. The test row vias are separate.
- Flash return (plane simulation, 15 A in at R23, out at C3 and C4, 0.5 milliohm per square, outer fills
  ignored): 7.5 mV between R23's vias and C4's ground pad. Between the comparator's ground and the microphone
  amplifier's ground 1.2 mV. Across the radar front end (A1 pin 4 to C87, C83, C89) at most 0.11 mV, which
  is about 11 mV at the converter after the gain of 101, and only during a flash. Controller ground to
  camera sockets 0.7 and 2.0 mV. At high frequency the return stays under the loop, in the lower half.

### 5. Power distribution
| Rail | Width | Farthest load | Path | Resistance |
|---|---|---|---|---|
| +3V3 from J2.1, J2.2 | 0.25 mm throughout; 244 mm front, 116 mm back, 27 vias | R112 | 130 mm | 0.26 ohm |
| | | U2.8 (last on the limiter chain U5, U3, U4, U2) | 78 mm | 0.16 ohm |
| | | U11.5, microphone amplifier | 81 mm | 0.16 ohm |
| +5V from J2.21 | 0.5 mm; 29 mm front, 107 mm back | U9.8 | 126 mm | 0.13 ohm |
| +15V from D1 | 0.5 mm | R98 (radar feed) | 86 mm | 0.09 ohm |
| | | R2, R3 | 18 to 20 mm | 0.02 ohm |
| /RAD_5V from U14.3 | 0.5 mm, 0.4 mm, last 2 mm 0.25 mm | U13.3 | 63 mm | 0.07 ohm |
| | | A1 pin 2 | 12.7 mm | 0.014 ohm |
Loads are milliamps, so the drops are millivolts. Capacitor to supply pin along copper: U1.1 C21 1.3 mm;
U9.8 C73 3.2 mm; U10.1 C9 3.2 mm; U11.5 C78 1.1 mm; U12.8 C90 1.5 mm; U13.3 C95 1.8 mm; U13.1 C93 2.4 mm;
U14.1 C100 4.6 mm; U14.3 C101 2.2 mm; U15.5 C105 1.9 mm; A1.2 C92 5.1 mm; MK1.4 C74 1.0 mm; J2.1 C41 5.0 mm;
J2.21 C42 5.0 mm. The weak ones are in L4. All four controller ground pins are used.

### 6. Manufacturability of the copper
- Edges: fills 0.50 mm from every edge. Nearest pads: J4 mounting pads 0.85 mm, J5 0.95 mm; J2.22 and J12.6
  1.24 mm; edge vias 1.20 mm. The README's figures are right. Only J1 overhangs (to x 99.98).
- Thermal relief: every through-hole ground pin has four spokes on each of the four layers (0.4 mm front,
  0.6 mm elsewhere; six pins have three on the front). Hand-solderable. C3, C4, R23 and C5 to C8 are
  relieved from the front fill but carry their current through dedicated 0.8 mm stubs and vias.
- Vias in pads: only U10 (L9). Twenty more sit 0.17 to 0.20 mm from a pad of their own net, tented.
- Mask: smallest pad gap 0.20 mm. Mounting holes: outer copper 1.87 mm and inner planes 0.25 mm from the
  hole wall; nearest track 4.9 mm from a hole centre.

## Checked and found sound
- DRC with the project's rules: 0 violations, reproduced.
- The flash loop: widths, symmetry, return plane, via counts, no foreign copper.
- Nothing foreign within 2.3 mm of /SW or 2.1 mm of the gate nets; nothing under the power stage.
- Radar front end: only radar nets beside /RAD_I, /RAD_Q and the amplifier input nodes. Nearest outsiders are
  /FSIN_A_CMD 0.27 mm and /STB_A 0.42 mm from /RAD_QA (an amplifier output) and 0.78 mm from /ADC_L (100 ohm
  source). I and Q run 4.5 mm side by side at 0.39 mm.
- Microphone front end: /FSIN_A_CMD passes /MIC_IN at 0.27 mm for 1.2 mm; /MIC_IN has 100 pF, so about 1 mV.
- /FSIN_A_CMD beside /STB_A 18.5 mm at 0.45 mm: about 0.1 pF, about 50 mV on a 3.3 V input.
- I2S: 3.4 to 11.6 mm each, R100 4 mm from the controller pin, converter inputs three grounded pins away.
- Limiter timing nodes and /GATE_LOGIC (question 3). Inner planes whole (question 4).
- Supply track widths against current; rail resistances (question 5).
- README's "measured on the routed board" table: every length and via count I re-measured agrees.

## Could not check
- JLCPCB's real dielectric thickness, so inductances are estimates. Package inductances are typical values.
- Radio pickup into the radar amplifier and the antenna detuning (L6): needs the first board.
- Whether solder wicks into U10's two vias (L9); JLCPCB's DFM reaction to J1's 0.19 mm peg clearance.
- Absolute maximum input voltage of U2 and U3 (L1): I did not open the datasheets.
- Turn-off overshoot at /SW: an estimate; Q1's ratings belong to another reviewer.
- Gerbers against the board file, footprints against datasheets, courtyards and silkscreen: not my slice.

## Files in this folder
`geo.py` (geometry extraction), `neigh.py`, `pairs.py`, `pairgap.py` (spacing and parallel runs),
`netgraph.py`, `decoup.py` (rail paths), `spokes.py`, `islands.py`, `planes.py`, `planesim.py`,
`neighbours_1mm.txt`, `drc/` and `drc2/` (DRC reports), `v_*.png` and `m_*.png` (annotated pictures).
