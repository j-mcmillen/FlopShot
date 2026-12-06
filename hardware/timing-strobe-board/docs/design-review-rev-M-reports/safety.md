# Reviewer `safety`: FlopShot timing and strobe board, rev M

Slice: safety of people and of the home. Eye safety case and the hardware that enforces it, heat and fire under faults, touch and handling.
All positions are in mm from the top left corner of the board, front view.
Calculations: `calc/exposure.py` (output `calc/exposure_out.txt`) and `calc/extra.py` (output `calc/extra_out.txt`).

## 0. Answer to the lead's main worry

- **No error found in the project's eye safety arithmetic.** My independent calculation reproduces its numbers within a few percent (one flash 2.3 % of the retinal limit at 100 mm against the project's 2.2 %; continuous fault 60 W/m2 at 100 mm, 100 W/m2 at 77 mm, the same as the project).
- **Formal result (IEC 62471:2006 limits as given in AN090, assessed at the standard's 200 mm): Exempt group, in normal use and in every single fault I looked at, on a 15 V source.** By calculation only; nothing was measured.
- **But the result depends on distance, and 100 mm is not enforced by anything.** Any continuous-emission state gives 136 to 222 W/m2 at 50 mm and 565 to 921 W/m2 at 20 mm (typical to unfavourable parts) against the long-exposure cornea and lens limit of 100 W/m2. Allowed exposure is then about 6 to 11 minutes at 50 mm and about 53 to 101 seconds at 20 mm. This state needs no hardware fault: firmware that flashes at the fastest rate the limiter allows gives nearly the same average as a shorted MOSFET. It is invisible, nothing indicates it, nothing detects it, and the fuse does not open.
- **The retina is not the problem.** All retinal limits hold with margin at every distance an eye can focus, including in the fault with the worst current sharing between strings.
- **The fix is a resistor value, before ordering:** R2 and R3 from 68 ohm to several hundred ohm (table in section 3). 2 x 680 ohm puts the continuous fault under 100 W/m2 at 20 mm and removes the heat problem of finding 2 at the same time.

## 1. Inputs, worked out from the netlist and the datasheets

| Input | Value | Source |
|---|---|---|
| Emitters | 12 (D10 to D21), 6 strings of 2, one 3.0 ohm per string (R10 to R15) | netlist |
| Layout | 6 columns at 6 mm (x 34.45 to 64.45), 2 rows at 7 mm (y 79.5 and 86.5) | board file |
| Bank voltage | 14.6 V typical; 15.44 V high (PD 15 V + 5 %, D1 and R2||R3 drop at the 3 mA idle load of R4) | netlist, calculation |
| Forward voltage | Table: 2.8 V at 350 mA, 3.0 V at 1 A typical (max 3.4 and 3.6); no minimum given. Extrapolated two ways: straight line through the two table points (3.41 V at 2.3 A) and a log fit to Fig. 2 plus series resistance (3.22 V at 2.4 A). Unfavourable side for exposure = lower voltage, so I also take 0.3 V below typical | JNJ datasheet p. 4, 5 |
| Shared resistance | Q1 5.8 to 7 mohm at 10 V, R23 10 mohm, bank ESR and copper: 60 mohm typical, 30 mohm minimum assumed (ESR not verified) | AOD4184A datasheet, assumption |
| **String current** | **2.3 to 2.4 A typical, 2.8 to 3.0 A at the high corner; I use 3.1 A.** Project: 2.46 A and 2.9 A | calculation |
| Radiant intensity | 0.72 W/sr per A typical at 1 A and 0.714 at 350 mA (linear). Minimum 600 mW/sr at 1 A; no maximum. Above 1 A: straight-line extrapolation with no droop (unfavourable). Brightest part: 0.95 W/sr per A (typ x 1.2, the typ/min ratio, x 1.1 test tolerance). Same as the project's assumption. At 50 mA: 1.0 W/sr per A | JNJ datasheet p. 4 |
| Beam | 90 degrees full angle; modelled as cos^2 | JNJ datasheet p. 4, 5 |
| Apparent source | Bare chip, 42 mil = 1.07 mm square: the smallest it can be, so the highest radiance. AN090's own method (A_LED = A_chip x I_LED / I_chip, I_chip = flux/pi) gives 1.4 to 1.7 mm, which would lower the retinal percentages by 1.3 to 1.6 times | AN090; datasheet flux 860 mW at 1 A |
| Flash length | U2: R33 4.7 k x C30 10 nF. TI gives tw = 100 to 110 us for 10 k and 10 nF at 3.3 V, so K = 1.0 to 1.1: 44 to 55 us. I use 52 us for the limits (as the project) and 54.8 us for duty | TI SN74LVC1G123 datasheet |
| Hold-off | U5: R35 30 k x C34 10 nF: 282 to 350 us | same |
| Worst duty and rate | 54.8 / (54.8 + 282) = 16.3 %, 2968 Hz. Project: 14.8 % | calculation |
| Stuck limiter output | C103 22 nF x R34 10 k, driver falling threshold 1.2 V typical, 1.0 V limit: one pulse of 223 us typical, 313 us worst, then dark | TI UCC27511A datasheet |
| Continuous current | (supply - bank) / (R2||R3 = 34 ohm): 0.264 A typical (44 mA per emitter, bank at 5.5 V), 0.310 A high corner. Project: 0.30 A | calculation |
| Weighting | R(850 nm) = 10^((700-850)/500) = 0.501 | AN090 |

Limits used (AN090, which restates IEC 62471:2006; I could not open the standard itself):
- Cornea and lens, 780 to 3000 nm: E <= 18000 t^-0.75 W/m2 for t <= 1000 s; 100 W/m2 for t > 1000 s.
- Retina, thermal: L_R <= 50000 / (alpha t^0.25) W/m2/sr for 10 us to 10 s.
- Retina, weak visual stimulus, t > 10 s: L_IR <= 6000 / alpha.
- alpha between alpha_min (0.0017 rad to 0.25 s, 0.011 rad from 10 s) and 0.1 rad.
- Risk groups at 200 mm: Exempt E <= 100 W/m2 (1000 s), L_IR <= 6000/alpha (1000 s), L_R <= 28000/alpha (10 s). RG1: 570 W/m2 (100 s). RG2: 3200 W/m2 (10 s).

## 2. Results

### 2.1 Retina (one emitter, chip-size source; percent of the limit)

| Case | 200 mm | 100 mm | 70 mm | 50 mm | 20 mm (cannot be focused) |
|---|---|---|---|---|---|
| One flash, typical (2.43 A, 0.72 W/sr/A) | 0.7 | 1.4 | 2.0 | 2.8 | 7.0 |
| One flash, high corner (3.1 A, 0.95) | 1.2 | 2.3 | 3.3 | 4.7 | 11.7 |
| One flash, worst group of emitters (a row of 4 at 200 mm, 2 at 100 mm) | 2.5 | 2.7 | 3.3 | 4.7 | 11.7 |
| One flash on a 20 V source (4.5 A) | 1.7 | 3.4 | 4.9 | 6.8 | 17 |
| Limiter output stuck high: one pulse of 0.31 ms | 1.8 | 3.7 | 5.2 | 7.3 | 18 |
| Fastest burst, averaged over 10 ms | 0.6 | 1.3 | 1.8 | 2.6 | 6.4 |
| Continuous, equal sharing, t > 10 s | 4.1 | 4.1 | 5.8 | 8.1 | 20 |
| Continuous, one string 0.3 V low per emitter (takes half the current) | 13 | 13 | 17 | 24 | 60 |
| Continuous, one string takes all the current (bound) | 25 | 25 | 35 | 48 | 121 |

The retinal hazard does not grow inside the eye's near point (about 100 mm for an adult by the laser standard's convention; a small child can focus closer, perhaps 50 to 70 mm; general knowledge, not looked up). At 20 mm the image is blurred, so the 20 mm column is an upper bound that does not apply. Using the AN090 apparent source instead of the bare chip would lower every figure by 1.3 to 1.6 times.

### 2.2 Cornea and lens, continuous emission (switch stuck on, or flashing for ever at the fastest rate)

Sum over the 12 emitters at their real positions with a cos^2 beam; point-source value in brackets.

| Distance | Typical: W/m2 | allowed time | Unfavourable: W/m2 | allowed time |
|---|---|---|---|---|
| 200 mm | 9 (10) | no limit | 15 (15) | no limit |
| 100 mm | 37 (38) | no limit | 60 (62) | no limit |
| 77 mm | 61 | no limit | 100 | no limit |
| 70 mm | 73 | no limit | 119 | 13 min |
| 50 mm | 136 (152) | 11 min | 222 (248) | 6 min (351 s) |
| 30 mm | 321 | 214 s | 524 | 112 s |
| 20 mm | 565 (950) | 101 s | 921 (1549) | 53 s |
| 10 mm | 1087 | 42 s | 1773 | 22 s |

- 100 W/m2 is reached at 59 mm (typical) to 77 mm (unfavourable); 94 mm on a 20 V source.
- The RG1 figure of 570 W/m2 is reached at 20 to 28 mm; the RG2 figure of 3200 W/m2 only at 3 to 4 mm (7 mm on 20 V).
- One flash and the fastest burst are far below the short-time cornea limits (52 500 W/m2 at 20 mm against 2.9e7 W/m2 for 52 us).

### 2.3 Risk group

At the standard's 200 mm: **Exempt** in all cases (15 W/m2 against 100; retina at most 25 %). At 100 mm: still inside every limit (60 %). Closer than about 60 to 77 mm, continuous emission is above the Exempt irradiance; from 77 mm down to about 28 mm it corresponds to RG1 and below that to RG2. A child's or a pet's face at 20 to 50 mm is credible for a board that sits on the floor beside the ball with no enclosure (system-overview.md: "Enclosure ... Not designed at this time").

## 3. Single faults (question 3)

| Fault | What the emitters do | Exposure |
|---|---|---|
| Q1 shorted drain to source (also U1 output stuck high, a gate-to-drain short, a solder bridge, or a grounded probe on TP3) | Bank dumps in a few ms, then continuous at 0.26 to 0.31 A total (44 to 52 mA per emitter), bank at 5 to 5.5 V, for as long as J1 has power. F1 (0.5 A hold) does not open. | Section 2.2. Inside all limits at 100 mm for unlimited time; above 100 W/m2 inside 59 to 77 mm. Retina 4 to 25 % |
| Limiter output stuck high | One pulse of 0.22 to 0.31 ms at about 15 to 18 A, then dark until the output goes low again | Retina 3.7 % at 100 mm. Emitters see 3 times their rated 100 us pulse length, once |
| C103 shorted | Nothing changes. The limiter still works (U2 47 us, U5 hold-off, ARM). The protection against a stuck output is lost with no sign. A second fault (output stuck high) then gives the continuous case | Normal. Latent |
| Firmware flashing at the fastest rate for ever (no fault; ARM high, SAFE shunt off) | Bank falls to about 6.1 to 6.5 V in about 10 ms and stays there; 0.26 to 0.31 A per string peak, 0.23 to 0.28 A average total | 90 % of the continuous case: section 2.2 applies. Pulse-train cross-check: 3 to 6 % of a retinal limit reduced by N^-0.25 |
| Any single part of the limiter failing (U2 stuck high, U5 dead) | Single pulses stay bounded by C103/R34 (0.31 ms; at most 33 to 44 % duty passes the capacitor); the average stays bounded by R2||R3 | At most the continuous case |

In every path the last line of defence for the average is R2||R3, as the project says. "Is 0.3 A inside the limits, and for how long": for ever at 77 mm or more; 6 to 11 minutes at 50 mm; about 1 to 1.5 minutes at 20 mm. Emitter heating in this state is small (0.12 W each, 44 to 52 mA against 1 A rated).

Effect of the value of R2||R3 (unfavourable corner, 15.4 V):

| R2, R3 each | Fault current | 100 W/m2 at | E at 20 mm | Recharge time constant | R2/R3 power, switch stuck | R2/R3 power, bank shorted | Idle bank with R4 = 4.7 k |
|---|---|---|---|---|---|---|---|
| 68 ohm (now) | 310 mA | 77 mm | 921 W/m2 | 0.07 s | 1.6 W each | 3.5 W each | 14.5 V |
| 220 ohm | 98 mA | 41 mm | 292 | 0.22 s | 0.53 | 1.1 | 14.3 V |
| 330 ohm | 66 mA | 32 mm | 196 | 0.34 s | 0.36 | 0.72 | 14.1 V |
| 470 ohm | 47 mA | 26 mm | 138 | 0.48 s | 0.25 | 0.50 | 13.9 V |
| 680 ohm | 32 mA | 19 mm | 96 | 0.69 s | 0.18 | 0.35 | 13.6 V |
| 1 k | 22 mA | 14 mm | 66 | 1.0 s | 0.12 | 0.24 | 13.2 V |

The recharge resistors do not help inside a burst even now (ten flashes take 7 mC, 3.4 V of the bank, in a few ms; 34 ohm returns under 1 mC in that time). They only set the recovery between shots: with 2 x 680 ohm, three time constants are 2 s against a shot every 5 s. If R4 stays 4.7 k the idle bank voltage falls to 13.6 V (about 9 % less flash current); R4 = 22 k restores 14.4 V but lengthens the discharge after power-off to about 2 minutes (the documents say 30 s).

## 4. Findings

### F1. MAJOR. Continuous emission is above the long-exposure cornea and lens limit at the distance a child or pet can reach, with no indication, no detection and no shut-off
- **Confidence:** VERIFIED by calculation (section 2.2; agrees with the project's own 77 mm). The injury risk at these levels is low and time-limited; the finding is that the margin the documents claim exists only beyond 60 to 77 mm, and that distance is a sentence in a document, not hardware.
- **Evidence:** R2, R3 68 ohm (75.45, 83.5 and 75.45, 78.5); Q1; U1; netlist `+15V` to R2/R3 to `/VBANK`. Continuous 0.26 to 0.31 A. 222 W/m2 at 50 mm, 921 W/m2 at 20 mm, limit 100 W/m2 (t > 1000 s). Reached by a firmware loop with the SAFE shunt off, by a Q1 or U1 fault, or by a ground clip on TP3 (43.45, 61.7; TP4 at 39.85, 61.7 is 3.6 mm away). F1 holds 0.5 A, trips at 1 A (JLCPCB data for C883141), so it never opens. D5 shows ARM only; in the fault cases it is off while the emitters are lit. The firmware cannot remove power: nothing switches `+15V`.
- **Fix (before ordering, value change only):** R2 and R3 to 470 to 680 ohm each (same 2512 footprint), choosing the largest value the planned flash rate allows; consider R4 22 k. With 2 x 680 ohm the continuous case is under 100 W/m2 at 20 mm. **Without a new board (if rev M is ordered as is):** (a) firmware watches GPIO10: a bank below about 10 V for more than a second while not flashing means the switch is conducting or the flash rate is out of control; drop ARM, show an alarm, tell the user to unplug J1; (b) the enclosure must have a window or a guard that keeps faces 100 mm away, and the board must not be powered unattended until it exists; (c) write in safety.md that the SAFE shunt does not cover switch faults.

### F2. MAJOR. R2 and R3 are over their rating in two single faults and nothing protects them
- **Confidence:** power VERIFIED by calculation; temperature SUSPECTED (confirm on the first board with the emitters covered, TP3 linked to ground for 10 minutes, and a thermometer on R2).
- **Evidence:** Bank shorted (a cracked ceramic C5 to C8, an electrolytic C3 or C4 failed short, or D4 shorted followed by Q1): 14.5 V across each 68 ohm = 3.1 W each, 154 % of the 2 W rating, for ever. Supply current 0.43 A plus about 0.07 A for the rest of the board: at or below F1's 0.5 A hold, so F1 does not trip; the PD source allows 3 A. Switch stuck on: 1.2 to 1.6 W each (59 to 81 %); on a 20 V source 2.8 to 3.6 W each. The 2 W rating is at 70 C with 155 C maximum (FOJAN data for the sibling FRP2512 47 ohm and FPL series; the exact sheet for C7468384 was not opened), i.e. 42.5 K/W on the maker's test board. Here R2/R3 pad 1 is fed by 0.5 mm tracks and pad 2 by one 1.0 mm track (board file), the two parts are 5 mm apart, so the real figure is higher: about +50 to +100 K with the switch stuck (typical), +130 K to well over +200 K with the bank shorted (solder melts near 217 C). C3's base is 1.75 mm from R2 (R2 lower edge y 85.1, C3 base y 86.85). R98 (7.35, 42.5) has the same exposure if `/RAD_VIN` is shorted (3.1 W).
- **Fix:** the same value change as F1 (2 x 680 ohm: 0.35 W each with the bank shorted). No fix without a new board other than not leaving the board powered unattended.

### F3. MINOR. The safety documents overstate what the SAFE shunt and the 100 mm rule give, and have three factual slips
- **Confidence:** VERIFIED against the netlist, the calculation and WCH's CH224 manual V2.1.
- **Evidence and fix (documents only):**
  1. safety.md section 2: "Install a shunt on J10 pins 1-2 ... In this condition the strobe cannot flash." True for commanded flashes only. With the shunt fitted, a Q1 or U1 fault or a grounded TP3 still lights the emitters continuously. Add: the only way to make the emitters safe is to unplug J1 and wait for the bank to discharge.
  2. safety.md 2.1: "The result for one flash is the result for one emitter. The quantity of emitters does not change it." A row of emitters assessed as one oblong source gives up to 2.1 times the single-emitter percentage at 200 mm (2.5 % against 1.2 %). Harmless here, but the sentence is not correct.
  3. README "Retina: about 5 % of the long-exposure limit" assumes equal current in all six strings. At 50 mA the 3 ohm resistors drop only 0.15 V, so a string 0.3 V low per emitter takes half the current: 13 % at 100 mm, 24 % at 50 mm; bound 25 % and 48 %.
  4. safety.md section 3 and the parts list ("not fitted = 20 V"): WCH's table for the CH224A reads 6.8 k 9 V, 24 k 12 V, 56 k 15 V, 120 k 20 V, 210 k 28 V, and gives no value for an open pin; "open = 20 V" is the CH224D table. With an open R7 and a 28 V capable charger and cable, 28 V is possible (SUSPECTED). D2 then clamps and F1 trips, so the bank does not see it.
  5. No statement of the result on a 20 V source (100 W/m2 at 94 mm; 4.1 to 4.5 A per string, above the 3 A rating), no hot-surface caution for R2, R3, R98, D2, and no instruction for the user on the signs of a stuck switch (dark pictures, bank at 5 to 6.5 V at TP1, warm R2/R3).
  6. "Keep a distance of 100 mm ... The enclosure must make sure of this distance": there is no enclosure, and bench work during firmware development is the time of highest risk. Say so, and give the allowed times from section 2.2.

### F4. MINOR. On a 20 V source D2 conducts continuously and the emitters are over their rating
- **Confidence:** LIKELY (datasheet values, calculation; not simulated).
- **Evidence:** D2 SMAJ16A (69.75, 60.0) on `+15V`: breakdown 17.8 to 19.7 V at 1 mA, +0.089 %/K, 120 K/W (Vishay SMAJ datasheet). At a 19.6 to 20.6 V rail a low-breakdown part settles at 0.95 to 1.5 W and 140 to 200 C junction; a typical part at 80 to 140 C. Flash current 4.1 to 4.5 A per string. D3 lights at 15 V and at 20 V alike. The first-power procedure does catch it (step 5 and 6, meter on TP17).
- **Fix:** firmware refuses to raise ARM when GPIO10 reads a bank above 16 V (2.08 V at the pin); keep the procedure step. No board change needed.

### F5. MINOR. The ARMED lamp is weak, pulls the ARM level down, and is not an emission indicator
- **Confidence:** VERIFIED by calculation from the netlist (levels), SUSPECTED for visibility.
- **Evidence:** `/ARM` is fed by GPIO9 through R102 1 k and loaded by R32 10 k and by R36 1 k + D5. ARM high = (3.3 V + Vf) / 2.1 = 2.36 to 2.43 V for a red LED at 1.7 to 1.8 V; TI gives VIH min 2.0 V for U2 pin 3 and U3 pin 3 at 3.0 to 3.6 V. Margin 0.35 to 0.4 V; the failure direction is safe (no flash). D5 gets 0.6 to 0.7 mA. D5 open circuit gives "armed" with no lamp. Nothing on the board shows that the emitters are lit.
- **Fix (before ordering, value change):** R102 to 330 ohm gives ARM 2.84 V and 1.1 mA in D5; the SAFE shunt then sinks 10 mA from GPIO9. Next revision: a visible LED and resistor from `/VBANK` to `/SW`, which lights whenever the switch conducts. Without a new board: firmware bank watchdog as in F1.

### F6. MINOR. Test points where a slip defeats or destroys the safety logic
- **Confidence:** VERIFIED (board file distances); consequences LIKELY.
- **Evidence:** TP17 `+15V` (87.95, 46.4) lies between TP11 `/ARM` (85.05, 46.4; 1.4 mm copper gap) and J10 pin 1 `/ARM` (91.35, 46.3; 1.8 mm gap). The first-power procedure (hardware-design.md section 10, step 5) has the owner put a meter probe on TP17 with the SAFE shunt fitted: a slip shorts 15 V to ground through the shunt (F1 trips, source up to 3 A). Without the shunt it puts 15 V on U2 pin 3 and U3 pin 3 (6.5 V absolute maximum, TI) and, through R102, on GPIO9. TP3 `/SW` is 3.6 mm from TP4: an oscilloscope ground clip on TP3 lights the emitters.
- **Fix (no new board):** measure the rail at R2 or R3 pad 1 (78.4, 83.5 or 78.4, 78.5) or at D1's cathode instead of TP17; never put a ground clip on TP3; add both to the procedure. Next revision: move TP17.

### F7. NOTE. Smaller points
- J10's print says only "SAFE"; it does not mark which pair of pins is SAFE and which is the parking position. Mark the board by hand or add "SAFE 1-2 / RUN 2-3" next revision.
- C103 shorted is a latent fault: nothing in normal operation reveals it.
- Emitter stress, not a hazard to people: 3.0 to 3.1 A at the high corner against 3 A absolute maximum; burst duty up to 16.3 % against the 10 % of the rating condition; a stuck limiter output gives one 0.22 to 0.31 ms pulse against 100 us.
- J4 and J5 pin 1 go to GPIO17 and GPIO11 through 0 ohm (R51, R52) with no clamp; a home-made cable plugged in live is an ESD path to the controller. Damage only.
- The radar's 250 V figure is correct (K-LC2 datasheet, ESD rating table: human body model class 0, 250 V). The caution covers soldering only; the module stays exposed in the top left corner and should not be touched on the antenna side afterwards.
- A reversed C3 or C4 (rotations are a known open item) would be reverse-biased at up to 0.43 A and can vent. Wear glasses at first power; a low reading at TP1 in step 7 is the sign.

## 5. Line by line against `eye_safety_revJ.py` and the documents

| Item | Project | This review | Effect |
|---|---|---|---|
| Emitters | 12 | 12 | none |
| Ie per A | 0.72 typ, 0.95 assumed max | same; datasheet has no max | none; +30 % would move the 77 mm point to 88 mm |
| Apparent source | bare chip 1.07 mm | same; AN090's method gives 1.4 to 1.7 mm | project is on the safe side by 1.3 to 1.6 times |
| R(lambda) | 0.501 | 0.501 | none |
| String current | 2.46 / 2.9 / 3.0 A | 2.3 to 2.4 / 2.8 to 3.0 / 3.1 A | +3 % |
| Flash length | 52 us | 44 to 55 us (TI K = 1.0 to 1.1, parts tolerance) | under 2 % on the limit |
| Burst duty | 52/352 = 14.8 % | up to 16.3 % | +10 % on a 1.3 % figure |
| Stuck limiter output (0.2 to 0.3 ms pulse) | in the README, not in the script | 3.7 % at 100 mm | new, small |
| Continuous current | 0.30 A, 1.0 W/sr/A | 0.264 typ, 0.310 high, 1.0 W/sr/A | same |
| Cornea, continuous | point source: 15, 60 W/m2; 77 mm | geometry: 15, 60 W/m2; 77 mm (59 mm typical) | same |
| Cornea closer than 77 mm | 50 mm: 240 W/m2, 316 s; 30 mm (script only, not in the documents) | 50 mm: 222 W/m2, 351 s; 20 mm: 921 W/m2, 53 s | the documents stop at 77 mm |
| Retina, continuous | "about 5 %", fixed alpha 0.011, equal sharing | 4.1 % equal sharing; 13 to 25 % with unequal sharing; alpha grows inside 97 mm (8 % at 50 mm) | understated up to 6 times, still inside |
| Groups of emitters | "one flash is the result for one emitter" | up to 2.1 times at 200 mm | still 2.5 % |
| Risk group | not stated | Exempt at 200 mm | new |
| 20 V source | not evaluated | 100 W/m2 at 94 mm; one flash 3.4 % at 100 mm | new |
| Formulas and limits | 18000 t^-0.75, 100 W/m2, 50000/(alpha t^0.25), 6000/alpha, alpha_min 0.0017 / 0.011, alpha_max 0.1 | same, checked against AN090 | no error found. One loose line: `alpha_at` uses 0.011 for every t above 0.25 s (should rise from 0.0017); it is only used at 0.25 s and 10 ms, where it is right |

## 6. Does the limit hold independent of firmware (question 4)

Checked from the netlist and TI's datasheets:
- GATE_LOGIC = FLASH_CMD and OS1_Q and ARM and not HOLD (U3 74LVC1G10 pins 1, 3, 6 to pin 4; U4 74LVC1G02 pins 1, 2 to pin 4). Pin functions agree with TI.
- U2 is retriggerable, but a new trigger needs a rising edge on FLASH_CMD or on ARM; either needs a low first, which drops the gate and starts U5's hold-off. I found no way for firmware to stretch a flash past U2's time, apart from a runt pulse of under about 3 ns (below what the controller pin can make through R30).
- Controller unplugged or unpowered with 15 V present: R31 and R32 hold FLASH_CMD and ARM low; U2 to U5 are unpowered with outputs off (Ioff, TI); C103 blocks DC; R34 and the driver's own pull-down hold IN+ low; R22 holds the gate low; the driver holds its output low below its 4.2 V start threshold. Off.
- Logic powered before or after 15 V: no path to a sustained on state; any glitch on GATE_LOGIC is at most one pulse of 0.31 ms.
- SAFE shunt off: only the firmware rules apply, bounded by U2, U5, C103 and R2/R3.
- SAFE shunt on: ARM is 0 V against GPIO9 through R102 (3.3 mA). Holds.
- Where the limit does not apply: any fault or bridge after C103 (U1, Q1, TP3). Only R2/R3 act there (F1).
- Not checked by me: the reset and boot state of GPIO8 and GPIO9 on the ESP32-S3. The 10 k pull-downs make an internal pull-up harmless; only a pin actively driven high on both pins at once would matter.

## 7. Heat and fire (question 5), summary

| State | R2, R3 each | String resistors each | Emitters each | Protection |
|---|---|---|---|---|
| Normal use | milliwatts | under 1 mJ per flash | negligible | not needed |
| Switch stuck on, 15 V | 1.2 to 1.6 W | 6 to 8 mW | 0.12 W | none: 0.26 to 0.31 A is under F1's 0.5 A hold |
| Switch stuck on, 20 V | 2.8 to 3.6 W | 14 to 18 mW | 0.18 W | none |
| Bank shorted, 15 V | 3.1 W | 0 | 0 | none: 0.43 A + board load is at F1's hold |
| Bank shorted, 20 V | 5.7 W | 0 | 0 | uncertain: 0.58 A is between hold and trip |

Electrolytics: 14.6 to 15.4 V on 25 V parts (62 %), 20.6 V on a 20 V source (82 %): sound. They are next to R2 (1.75 mm), which is cold in normal use and hot only in the faults above.

## 8. Touch and handling (question 6), summary
- Highest voltage: 15.75 V normal; about 20 V with R7 open (possibly clamped near 20 V by D2 on a 28 V source). All below any shock limit. The switch node is clamped to the bank by D4.
- Stored energy: 0.24 J in the bank at 15.4 V; a tool across TP1 and ground gives a spark. R4 4.7 k discharges 15.4 V to 1 V in about 25 s: the "wait 30 seconds, then measure TP1" caution is correct.
- Hot parts: only in faults (F2, F4); R98 runs at 0.2 to 0.5 W in normal use.
- Board print: "INVISIBLE IR 850 nm DO NOT STARE" with a warning triangle left of the emitters; adequate for an Exempt source. J10: see F7.

## 9. Checked and found sound
- The project's exposure arithmetic, formulas, limits and weighting.
- The chip-size source assumption (safe side) and the linear extrapolation above 1 A (safe side).
- The limiter logic and its independence from firmware; power-up order; controller unplugged; floating inputs; SAFE shunt.
- C103/R34 behaviour with a stuck output (0.22 to 0.31 ms).
- Single flash and burst exposure at every distance, including 20 mm.
- Retinal limits in the continuous fault at every distance an eye can focus, including unequal current sharing.
- Bank capacitor voltage margin; discharge time; the radar's 250 V ESD figure; the radio statement (15 dBm EIRP per the K-LC2 datasheet).

## 10. Could not check
- IEC 62471:2006 itself: I used AN090's restatement, read from a copy at mikrocontroller.net whose text extraction was garbled in places (the alpha_min rule between 0.25 s and 10 s is reconstructed).
- The emitter's real output above 1 A, its maximum output, its minimum forward voltage and its apparent source size: none is in the datasheet. The datasheet is also inconsistent (flux 860 mW at 1 A against 450 mW at 350 mA, while intensity is linear).
- The exact datasheets of F1 (BSMD1812-050-30V) and R2/R3 (FRP2512F68R0TS): I used JLCPCB's listed values for F1, a Lutefuse 1812 sheet for the temperature derating, and FOJAN's sibling parts for the resistor rating.
- Any temperature: all thermal figures are estimates.
- Bank ESR and the real shared resistance of the flash loop.
- What the CH224A requests with CFG1 open.
- The ESP32-S3 pin states at reset.

## Sources
- ams-OSRAM AN090 "Eye safety of IREDs used in lamp applications": https://www.mikrocontroller.net/attachment/430118/Eye_Safety_of_IREDs_used_in_Lamp_Applications.pdf
- JNJ-3838JID0113B90/42mil datasheet: /mnt/user-data/uploads/be41dbff-C19185848.pdf (p. 3 to 5)
- RFbeam K-LC2 datasheet: /mnt/user-data/uploads/1ff5348f-K-LC2_Datasheet.pdf
- TI SN74LVC1G123: https://www.ti.com/lit/ds/sces586d/sces586d.pdf
- TI UCC27511A: https://www.ti.com/lit/ds/symlink/ucc27511a.pdf
- TI SN74LVC1G10: https://www.ti.com/lit/ds/symlink/sn74lvc1g10.pdf ; SN74LVC1G02: https://www.ti.com/lit/ds/symlink/sn74lvc1g02.pdf
- AOS AOD4184A: https://www.aosmd.com/res/datasheets/AOD4184A.pdf
- Vishay SMAJ series (SMAJ16A): https://www.vishay.com/docs/88390/smaj50a.pdf
- WCH CH224 manual V2.1 (distributor copy): https://atta.szlcsc.com/upload/public/pdf/source/20250227/6D68A1393FFD6E9F0B2393231A5DDBA5.pdf
- JLCPCB listing for F1, C883141: https://jlcpcb.com/partdetail/BSMD1812-050-30V/C883141
- Lutefuse 1812L series (derating only): https://atta.szlcsc.com/upload/public/pdf/source/20230921/7DD641C2790E7CE9D16D6F171BC589B5.pdf
- FOJAN FRP2512F47R0TS listing: https://www.lcsc.com/product-detail/C7468221.html ; FOJAN FPL series sheet: https://atta.szlcsc.com/upload/public/pdf/source/20260115/F0B86C16E84034681BAA7C755788AD1F.pdf
