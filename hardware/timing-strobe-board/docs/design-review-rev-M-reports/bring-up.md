# Rev M review: bring-up, test access and procedures (reviewer `bring-up`)

Positions are in mm from the top left corner of the board, front view.
Nothing here was measured on hardware. Sources are given with each finding.

## Summary

No BLOCKER. The procedures in sections 9 and 10 are safe as far as they go: I found no step that
damages a correctly built board. The problems are (1) the very first power step relies on the one
block nobody has tested (the PD controller) and the board cannot survive the documented 20 V fault
long enough for the written check to help, (2) the emitter polarity check works, but its fault model
is wrong and three things can give a false "fail", (3) several things that would make bring-up safer
are missing from the procedures and cost nothing to add, and (4) a few test point placements invite
a probe slip into parts that cannot be replaced.

## Findings

### F1. MAJOR (procedure; LIKELY). First power is a PD plug-in, and a 20 V contract kills D2 before step 6 can help

- Section 10 step 3 is the first time the board sees power, and it comes from the PD controller, which the
  README says has never been tried and whose behaviour with R7 open is not documented.
- D2 is an SMAJ16A. Breakdown is 17.8 V min to 19.7 V max at 1 mA (Vishay SMAJ data sheet,
  https://www.vishay.com/docs/88390/smaj50a.pdf). At a 20 V contract `+15V` sits at about 19.5 V
  (20 V less D1 and F1), so D2 conducts hard. F1 (0.5 A hold) takes seconds to trip. A TVS that is
  held in breakdown normally fails short, which leaves `+15V` shorted by a part the owner cannot remove.
- D3 "15V OK" lights from about 13 V (11 V zener + about 2 V LED, calculated) and so also lights at 20 V.
  Steps 5 and 6 (meter on TP17, then "disconnect immediately") come too late.
- Everything else on the rail survives 20 V (bank cans 25 V, C1 50 V, U14 35 V max per ST, U1 behind R101/D7).
- Fix without a new board (procedure):
  1. Before any power: measure R7 in circuit with the ohmmeter (pads at (87.95, 50.7) and (87.95, 52.3)). It must not read open.
  2. Give the board its first power from the bench supply, not from PD: plus on `+15V` (a clip on the right-hand end of R2 at (78.4, 83.5) or on D1's cathode pad at (74.15, 62.0); a wire tail
     soldered to TP17 also works, but see F4: TP11 is 1.4 mm away), minus on a ground post, current limit 100 mA, ramp from 0 to 15 V. D1 blocks the
     path back to the PD chip. This proves the bank, U14, the driver supply and D3 with limited current, and it would also show a
     reversed bank capacitor or TVS as a current-limit event instead of a burst can.
  3. First PD plug-in: through an inline USB-C voltage meter, or from a source whose highest fixed voltage is 15 V.
- Fix while the files are open: use a TVS with a stand-off of 20 V or more (minimum breakdown above 21 V), so the 20 V case is survivable.

### F2. MINOR, top of the list (VERIFIED on paper / LIKELY). Emitter polarity check: safe and usable, but the fault model is wrong and it can give a false "fail"

Traced on the netlist with the bench supply plus on `/VBANK` (TP1) and minus on `/SW` (TP3), board otherwise unpowered,
no hand-fitted parts:

| Path | What it does |
|---|---|
| Six strings (2 emitters + 3 ohm) | The wanted path. |
| D4 (K on VBANK, A on SW) | Reverse biased: leakage only. |
| Q1 body diode (source/GND to drain/SW) | Conducts. Ground settles about 0.5 V above the minus lead. This closes every path below. |
| C3, C4, C5-C8 to GND | Charge to about 4.5 V through the body diode: 2040 uF x 4.5 V / 50 mA = about 0.2 s in current limit at switch-on. |
| R4 4.7 k to GND | (5.0 - 0.5) / 4.7 k = 0.96 mA. R103 + R104: 0.04 mA. |
| R2 parallel R3 to `+15V` (about 4.4 V above GND) | Feeds the three loads below. |
| R98, U14 78M05 | In drop-out. About 6 mA quiescent (ST data sheet) plus whatever U12 and U13 take at about 2 V: outside their specified range, a few mA. |
| R101, U1 | Near its UVLO (3.9 to 4.5 V): 25 to 145 uA below it, under 1 mA above it (TI). Input is low, gate stays low. |
| R1, D6, D3 | Nothing below 13 V. D2: nothing. D1: leakage into VBUS only. |
| R24, C22 snubber | Capacitor: nothing at DC. |

- **What the supply sees:** about 8 to 15 mA of "other" current (estimate), plus the strings. Reading JNJ's Fig. 2: 1 mA at 2.44 V and
  10 mA at 2.54 V per emitter. At 5.0 V a string has 2.50 V per emitter, about 4 mA, so about 24 mA for six strings; total about 30 to 40 mA.
  JNJ states +/-0.1 V on forward voltage, which moves the string current between about 0.4 mA and 40 mA.
- **Will they light at 5.0 V?** Typically yes, dimly (a few mA each). With a slightly low forward voltage the supply is already in
  current limit at 4.9 to 5.0 V. That is a normal result, but step 3 ("make sure that the power supply shows 5.0 V") then reads as a failure
  and invites the owner to raise the current limit.
- **The fault model is wrong.** The data sheet's own symbol (page 3) joins pads 1 and 2 on the anode side. The board ties the centre land and one
  outer land to the anode net. A part turned 180 degrees therefore puts JNJ pad 1 on the cathode land and pads 2 and 3 on the anode lands:
  the die has both ends on the same net and the position is a short through pads 1-2 (or open, if pad 1 is not really joined inside). It is never a
  reverse-biased diode. So "a reversed string takes about 14 V in reverse" (README), "a reversed part will be damaged at first power-on" (assembly notes)
  and the 5 V reverse-voltage reasoning in section 9 do not describe this board. What the check will really show:

| Board state | Supply | Phone camera |
|---|---|---|
| All correct | about 5.0 V, 30 to 50 mA, may sit in current limit | 12 dots |
| All 12 turned (short model) | current limit, about 0.03 V (0.5 ohm) | nothing |
| One emitter turned | collapses to about 2.6 V at 50 mA | one bright dot, eleven dark |
| D4 reversed | current limit at about 0.3 V | nothing |
| Minus lead on GND post or TP4 instead of SW | 5.0 V, about 10 mA | nothing: **false fail** |
| Phone camera with a strong infrared filter | as "all correct" | faint or nothing: **false fail** |
| C3 or C4 reversed | stays in current limit long after 0.2 s | - |

- TP24 (GND), TP4 and TP3 (SW) are in a row 3.6 to 4.1 mm apart, so the wrong-pad mistake is easy.
- Reversed supply leads are harmless: D4 conducts at about 0.3 V.
- **Fix (document only):**
  1. Add a step before the supply: ohmmeter TP1 to TP3. A few tenths of an ohm means turned emitters. Diode test, red on SW, black on VBANK: about 0.2 to 0.3 V is D4 the right way round.
  2. State the expected reading (30 to 50 mA, current limit at about 5.0 to 5.2 V is a pass) and "do not raise the current limit".
  3. Add an electrical criterion that needs no camera: with the supply on, measure the millivolts across each of R10 to R15
     (3 mV per mA). All six should read a few mV to a few tens of mV. A string with a turned emitter reads 0.0 mV or takes all the current.
  4. Say that the minus lead goes to the pad marked SW, not GND or TP4, and that the front camera of a phone usually shows 850 nm better.
  5. TP1 and TP3 are flat pads: the owner needs both hands for the probes. Solder two short wire tails, or use fine clips on the two ends of D4 at (29.85, 72.0) SW and (29.85, 76.0) VBANK.

### F3. MINOR (VERIFIED). The radar module is soldered in before its 5 V rail has ever been measured

Section 9 fits A1; section 10 step 8 first measures TP18 afterwards. The K-LC2 needs 4.75 to 5.25 V and is ESD class 0, 250 V
(RFbeam data sheet, supplied). If U14 or its placement is wrong, the module is the casualty. Fix: do section 10 steps 1 to 11
before fitting A1, check TP18 = 4.9 to 5.1 V with no load, then solder A1. In the same pass, with 15 V on and no controller, check
that no J2 socket contact is above 3.6 V (J2 pin 16 should read about 1.9 V, the rest about 0 V) and that `+3V3` (J12 pin 1) and `+5V` (J2 pin 21) read near 0 V.

### F4. MINOR, MAJOR consequence if it happens (VERIFIED geometry). 15 V copper 1.4 mm from limiter test points

- TP17 (`+15V`) at (87.95, 46.4) is 1.40 mm copper-to-copper from TP11 (`/ARM`) and 1.80 mm from J10 pin 1 (`/ARM`).
  R5 pad 1 (`/VBUS`, 15 V) at (81.75, 49.07) is 1.36 mm from TP10 (`/GATE_LOGIC`) and 1.92 mm from TP9 (`/HOLD`). Measured from the board file.
- These nets go straight to U2, U3, U4, U5 (absolute maximum input 6.5 V, TI SN74LVC1G123 data sheet) and U15. They sit under the controller and cannot be replaced.
- Section 10 step 5 has the owner put a meter probe on TP17. With the SAFE shunt fitted a slip to TP11 shorts the 15 V rail to ground through the
  0.25 mm ARM track and the shunt. With the shunt off, it puts 15 V on U2 and U3.
- Fix now: move TP17 out of the logic row (for example beside D1/TP6). After assembly: cover TP17 and R5 with polyimide tape; measure `+15V` on D1's cathode pad or R2 instead.

### F5. MINOR (VERIFIED). The front silkscreen does not show which shunt position is SAFE

Front: one word "SAFE" centred on pin 2 at (93.9, 49.2), spanning all three pins. The words ARM / GND / PARK exist only on the back.
A shunt on pins 2-3 is the armed position and looks just as "SAFE". Fix now: bracket pins 1-2 on the front and mark pin 3 "RUN".
After assembly: paint pin 3, and confirm with the meter that TP11 to ground reads 0 ohm with the shunt in place. D5 can never light in the true SAFE position.

### F6. MINOR (VERIFIED from the logic). The 47 us limit cannot be measured with the SAFE shunt fitted, and no step checks it before the first armed power-up

With ARM low, U2 is held clear, so TP8, TP9 and TP10 never move. The open-items list says "measure the maximum flash time at TP8" but not how
to do it without flashing. Safe method: disconnect the 15 V supply, wait until TP1 is under 1 V, remove the shunt, then drive ARM and the flash pin.
U1 has no supply, so the gate cannot move, and the whole limiter (TP7 to TP11, J13) works from the controller's 3.3 V. Also possible with no controller:
bench 3.3 V into J12 pin 1 (and 5 V into J2 contact 21), a signal generator into J2 contact 12, ARM from J2 contact 15. Add this as a step before step 15.

### F7. MINOR (LIKELY). No reduced-energy first flash; probing the switch node invites a long flash

- The first armed flash in the present procedure is at full bank voltage, about 15 A, on emitter data that stops at 1 A.
  With the bench supply on `+15V` the owner can start at 5 to 6 V (U1's UVLO is 4.5 V max, TI; Q1 is specified at 4.5 V gate, AOS) and step up,
  reading TP4 each time: roughly 0.15 A per string at 6 V, 0.6 A at 8 V, 1.1 A at 10 V (from JNJ Fig. 2), then on to 15 V.
- TP3 (SW) is 2.10 mm from TP4 and both are beside the ground post TP24. A probe bridging TP3 to TP4, or a ground spring touching TP3, turns the strings on
  directly: the bank empties in a millisecond or two, then about 0.27 A flows for as long as the short lasts. This happens with the owner's face over the board.
  The emitters and the eye-safety figures tolerate it, but it should not be a surprise.
- Fix (procedure): cover the emitters with an opaque cap whenever the board is powered on the bench; tape over TP3 when measuring TP4;
  never put a scope ground clip on anything but ground (clipped to SW it lights the emitters, clipped to VBANK it puts about 3 W in each of R2 and R3).

### F8. MINOR (VERIFIED by calculation). The ARMED lamp is dim and pulls the ARM level down

ARM = (3.3 V + Vf) / 2.1 with R102 1 k, R32 10 k, R36 1 k: about 2.3 to 2.5 V for a red LED at 1.6 to 1.9 V, LED current about 0.6 to 0.7 mA.
It still meets the 2.0 V input-high minimum of U2/U3 with 0.3 to 0.5 V in hand, but the owner will read 2.4 V at TP11 and suspect a fault, and the one
lamp that shows the armed state is faint. Fix now: lower R102 to about 330 ohm (ARM rises to about 2.85 V and the LED current to about 1.1 mA; the SAFE shunt then sinks 10 mA from the pin, still fine). After assembly: none needed; note the 2.4 V in the document.

### Notes

- **N1. TP4 reading (LIKELY).** TP4 is taken from the pad of R23 by its own track (good). Referred to TP24 it includes the drop from R23's ground pad into the planes (three 0.4 mm vias and thermal spokes), likely a few percent high at 15 A. Expect spikes of several hundred mV at both edges (inductance of R23). Read the flat part; for the best number probe across R23's two ends. Per-string current is available on the string resistors: (voltage at the emitter end of R10-R15 minus SW) / 3 ohm.
- **N2. No lamp shows a flash.** Use J13 (5 V pulse, 470 ohm source) as the scope trigger, a phone camera, or have the firmware stretch each flash onto an LED on J12.
- **N3. Firmware-bug contention.** U13 DOUT goes to GPIO4 and U9's outputs to GPIO18 with no series resistor. A wrong pin direction makes two outputs fight. Probably survivable, but U13 and U9 cannot be replaced: a 220 to 470 ohm series part in each is free now.
- **N4. `gpio_reset_pin()` turns on the pull-up** (ESP-IDF GPIO reference). 45 k typ (Espressif data sheet) against 10 k gives about 0.6 V on FLASH_CMD or ARM: still low, but only 0.2 V under the 0.8 V input-low maximum. Configure GPIO8 and GPIO9 without pulls.
- **N5. J12 pin 1 is `+3V3`.** 5 V from a USB-serial adapter on that pin exceeds U13's 4 V absolute maximum (TI) and the microphone's supply range. Pull that pin out of the header before soldering it, or cap it.
- **N6. Document slips.** Section 3 still gives `fab/rev-J/` for the manufacture files. The 14 to 15 V window for TP17 is tight: 15 V +/-5 % less D1 gives about 13.8 to 15.4 V. A TP1 reading near 6 V means the strings are conducting (Q1 or SW shorted): say so, and add "TP3 reads close to TP1, TP2 reads 0 V, D7 reads about 12 V".
- **N7. Silkscreen.** TP7 to TP10 and TP17 carry only numbers; "TP9" and "TP10", "TP7" and "TP8" run together; the function list is on the back.
- **N8. No test point** on the driver supply (use C20 at (61.3, 59.3) or D7), on U1's input after C103 (R34 at (61.2, 62.8)), or on `+5V`. All can be reached on part pads.
- **N9. Fit J2 and J3 with the controller plugged into them as a jig**, so the two strips stay parallel.

## Test points

All signal test points are 1.5 mm surface pads; TP23 to TP26 are 2.0 mm pads with a 1.0 mm hole (solder a wire loop in each).
None is under the controller (it covers about x 37 to 99, y 1 to 29); all can be reached with it fitted. Table matches section 6 of the document and the back silkscreen.

| TP | Net | Position | Nearest ground points |
|---|---|---|---|
| TP1 | /VBANK | (69.0, 88.2) | TP6 pad 22.7 mm |
| TP2 | /GATE_Q | (54.9, 65.2) | TP26 post 12.1 mm |
| TP3 | /SW | (43.5, 61.7) | TP24 post 7.7 mm (TP4 lies between) |
| TP4 | /ISENSE | (39.9, 61.7) | TP24 post 4.1 mm |
| TP5 | GND pad | (39.4, 32.6) | - |
| TP6 | GND pad | (75.5, 66.5) | - |
| TP7 | /FLASH_CMD | (73.5, 46.4) | TP26 post 17.5 mm |
| TP8 | /OS1_Q | (76.3, 46.4) | J10 pin 2 17.5 mm |
| TP9 | /HOLD | (79.2, 46.4) | J10 pin 2 14.6 mm |
| TP10 | /GATE_LOGIC | (82.2, 46.4) | J10 pin 2 11.7 mm |
| TP11 | /ARM | (85.0, 46.4) | J10 pin 2 8.8 mm |
| TP12 | /FSIN_A | (12.3, 72.5) | J4 pin 2 4.5 mm, TP23 post 8.3 mm |
| TP13 | /STB_A | (16.6, 76.5) | J4 pin 2 8.6 mm |
| TP14 | /STB_B | (82.2, 74.5) | J5 pin 2 8.6 mm, TP6 10.5 mm |
| TP15 | /MIC_IN | (23.8, 59.7) | J9 pin 2 10.6 mm |
| TP16 | /MIC_TRIG_N | (30.1, 61.2) | TP24 post 5.9 mm |
| TP17 | +15V | (88.0, 46.4) | J10 pin 2 5.9 mm |
| TP18 | /RAD_5V | (3.6, 29.3) | A1 pin 4 8.4 mm |
| TP19 | /RAD_IA | (18.6, 38.9) | J9 pin 2 14.4 mm |
| TP20 | /RAD_QA | (39.8, 37.0) | TP5 pad 4.4 mm |
| TP22 | /FSIN_B | (86.5, 78.5) | J5 pin 2 4.6 mm |
| TP23 | GND post | (9.3, 64.8) | - |
| TP24 | GND post | (35.9, 62.6) | - |
| TP25 | GND post | (46.5, 44.8) | - |
| TP26 | GND post | (57.5, 53.4) | - |

J10 pin 2 is under the shunt in both shunt positions, so the practical ground for the logic row is J12 pin 5 or 6 (15 to 19 mm): fine for 3.3 V logic at these speeds.
Covered by the controller: U2 to U5 and their small parts, including the two timing nodes RC1 and RC2 and the gate between U3 and U4. Their outputs are on TP8, TP9, TP10.
With the controller out and 3.3 V fed into J12 pin 1 they can be probed directly. Every J2 signal is also on the J2 solder joints on the back, and on the pin joints on top of the controller board.
Other access: 3.3 V on J12 pin 1 and J6 pin 1; microphone amplifier output on J6 pin 3; raw radar outputs on A1 pins 1 and 3; flash gate at 5 V on J13 pin 1.

## Suggested order of bring-up

0. No power. Look at C3/C4 stripe against the "+" on the board, D1, D2, D4 bands, U10's centre pad. Ohmmeter: R7; TP1 to TP3; `+15V`, `+3V3`, `+5V` to ground; TP2 to ground (10 k).
1. Emitter check (F2), bench supply 5.0 V, 50 mA, TP1 to TP3.
2. Solder J2, J3 (controller as jig), J6, J9, J10, J12, J13. Not A1. SAFE shunt on pins 1-2.
3. Bench supply on `+15V` (F1), 100 mA limit, 0 to 15 V, no controller. D3 on above about 13 V; TP1 within 0.2 V of TP17; TP18 5.0 V; D7 12 V; TP2 0 V; TP3 close to TP1; emitters dark in the phone camera; J2 contacts below 3.6 V.
4. PD source, through an inline meter. D3, TP17.
5. Power off, TP1 under 1 V. Solder A1. Power on: TP18 again, TP19 and TP20 at about 2.5 V, a tone when a hand moves. No controller needed.
6. Controller on USB only, 15 V off, shunt removed: 3.3 V on J12 pin 1; pin-toggle firmware; limiter timing on TP8, TP9, TP10, J13 (F6), with the radio on and off; ARM low blocks; shunt blocks.
7. Still no 15 V: camera triggers on TP12/TP22, strobe on TP13/TP14 (trigger-to-exposure delay); microphone on TP15/TP16, set RV1 and J9.
8. First flashes: emitters covered, `+15V` from the bench supply at 5 to 6 V, single short flashes, TP2 and TP4; step the voltage up (F7). Then the PD source.

## Firmware-development hazards (shunt off)

- Reset, crash, flashing over USB: the pins go high-impedance; R31 and R32 hold the flash command and ARM low. Espressif's power-up glitch table gives only low-level glitches on GPIO1 to 14 and 17, so the flash, ARM and camera trigger pins cannot pulse high. GPIO18 can pulse high for about 60 us against U9: harmless.
- Flash pin stuck high: one flash of the limiter's length, then nothing.
- Fastest possible toggling: the charge resistors set the ceiling. The bank sags until the average string current equals what R2/R3 deliver, about 0.27 A in total, the same as the "switch stays on" row of the safety table. R2 and R3 then run at about 1.2 W each (2 W parts). Nothing burns.
- Controller unplugged with 15 V present: the limiter loses its supply, ARM falls, U1's input is held low by R34 and is AC coupled. The only current into the dead controller is through R103: under 0.15 mA. U13 has its 5 V supply without its 3.3 V supply; TI's data sheet does not say this is a problem or that it is allowed.
- Controller powered, 15 V absent: U1 is unpowered; its inputs are rated independently of its supply (TI).
- Armed state: D5 (after the shunt, so it tells the truth), but dim (F8). Each flash: only by scope, camera or a firmware LED.

## Faults that scrap a board, and workarounds

| Fault | Found by | Workaround without rework |
|---|---|---|
| Emitters turned | F2 check | None. New board. |
| D4, C3, C4, D2 reversed | Step 0 and step 3 above | None (D2 could be cut off as a last resort) |
| PD chip gives no 15 V | D3, TP17 | Feed 15 V into TP17 from a supply, permanently |
| PD chip gives 20 V | Inline meter | None on the board; use a source without 20 V |
| Limiter time too long or short | TP8 | Firmware can only shorten. Too short: none |
| Limiter or gate driver dead, C103 coupling too weak | TP10 against TP2; R34 pad | None |
| Camera will not trigger at 9 mA / needs less | TP12, TP22 | Resistor or a small buffer in the cable (3.3 V from J12) |
| Microphone chain | TP15, TP16, J6 pin 3 | J9, RV1, external module on J6 |
| Radar gain fixed at about 101 | TP19, TP20 | Limited: a divider at A1's pins |
| Controller pin order differs | Before plugging in | Adapter wiring between sockets; ugly but possible |

## Checked and found sound

- Section 6 test point table, section 5 header table and the J9 gains (5.2, 23, 105) against the netlist.
- Discharge: R4 x 2040 uF = 9.6 s; 14.6 V to 1 V in 26 s on R4 alone, faster in practice. "Wait 30 s, then measure" is right.
- TP18 window 4.8 to 5.2 V against ST's L78M05AB figures; U14 keeps regulation with the radar at its 65 mA maximum (about 8.9 V at its input).
- SAFE shunt: holds U2 clear and blocks U3; R102 limits the pin current to 3.3 mA. Firmware cannot override it.
- Power-on and reset behaviour of GPIO8, 9, 11, 17 (Espressif table; hardware-interface section 5.4 agrees).
- No path from the 15 V side into the logic rails except R103 (100 k). Cameras are optically isolated.
- Controller plugged in reversed or one pin off: shorts the controller's own 3.3 V or 5 V output; no board part sees over-voltage (traced on J2/J3).
- Reversed bench leads in the polarity check: harmless.
- Debug access: J12 (three free pins, two grounds), both controller USB ports (console and built-in JTAG), J13. Enough to log and to trigger a scope. The 47 us limit, hold-off, total and per-string current, trigger-to-strobe delay, radar and microphone signals are all measurable.

## Could not check

- Any real part: whether pads 1 and 2 of the emitter are joined inside (taken from the data sheet symbol), how bright it is at a few mA, what a given phone camera shows.
- What the 78M05, MCP6022 and PCM1808 draw at 2 to 4 V (the "other current" in F2 is an estimate).
- What the CH224A does with R7 open, and whether a given charger offers 15 V.
- PCM1808 with only one of its two supplies present.
- The LED forward voltages (D3, D5): assumed, not from data sheets. USB PD's +/-5 % was not looked up.
- The controller clone itself (regulator, which USB port is which).
- https://www.diodes.com/part/view/SMAJ16A and the Littelfuse SMAJ page could not be read; the Vishay sheet was used.

## Sources

- TI UCC27511A: https://www.ti.com/lit/ds/symlink/ucc27511a.pdf
- TI SN74LVC1G123: https://www.ti.com/lit/ds/symlink/sn74lvc1g123.pdf
- TI PCM1808: https://www.ti.com/lit/ds/symlink/pcm1808.pdf
- Vishay SMAJ: https://www.vishay.com/docs/88390/smaj50a.pdf
- AOS AOD4184A: https://www.aosmd.com/pdfs/datasheet/AOD4184A.pdf
- ST L78M: https://www.st.com/resource/en/datasheet/l78m.pdf
- Espressif ESP32-S3 schematic checklist: https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32s3/schematic-checklist.html
- Espressif ESP32-S3 data sheet: https://documentation.espressif.com/esp32-s3_datasheet_en.pdf
- ESP-IDF GPIO reference: https://docs.espressif.com/projects/esp-idf/en/v5.1.2/esp32s3/api-reference/peripherals/gpio.html
- JNJ emitter, RFbeam K-LC2: the supplied PDFs.
