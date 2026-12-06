# FlopShot timing and strobe board: design review of rev M

6 December 2026. Covers the rev M design as merged in pull request #13 (commit acd05c5): schematic, board, parts list, the files for JLCPCB, the procedures and the documents.

**Verdict: do not order rev M with the files as they stand. The board itself (schematic and copper) has no fault that stops it working. The placement file would have seven parts fitted wrongly, two of them the bank capacitors reversed. Fix section A first. None of it needs the board re-routed.**

- No wrong pin, pad number or polarity was found in the schematic or the footprints. Every IC pin table was compared with its maker's.
- The copper is sound: the flash loop, the ground planes, and what the autorouter put near the switched node and the sensor front ends.
- No reset, boot or power-up order fires, arms or triggers anything. No single fault leaves the emitters at flash current.
- The eye safety arithmetic was reproduced independently. What it rests on (a 100 mm distance) is the weak point, and section A3 gives a cheap way to remove most of that dependence.

## How the review was done

Ten independent reviewers each took one slice and worked from a frozen copy of the design files and one shared brief. None had seen the design conversation.

| Reviewer | Slice |
|---|---|
| pins | Pin numbers, pad numbers, polarity and land patterns against datasheets |
| power | Power input, bank, strings, switch, gate drive, flash limiter, single faults |
| analog-digital | Microphone and radar chains, camera interface, controller pins at reset and boot |
| layout | Copper, measured from the board file; design rule check re-run |
| manufacturing | Part numbers, rotations and offsets against JLCPCB's own footprints, assembly rules, Gerbers |
| bring-up | Procedures traced on the netlist, test access, firmware hazards |
| mechanical | Outline, holes, plugs, heights, shadows, the radar beam |
| safety | Eye safety recalculated, single faults, heat |
| rf-emc | Flash and radio into the sensors, antenna, cables |
| docs | Documents, silkscreen and assembler notes against the netlist and board |

The lead (the same assistant that designed the board) then merged duplicates and re-checked the serious findings. Each finding below carries one of three labels:

- **Confirmed**: re-checked by the lead from a primary source (the board file, the netlist, a datasheet, JLCPCB's footprint data, or a calculation redone).
- **Reviewer-verified**: the reviewer showed a datasheet reference, a measurement or a calculation, and the lead did not repeat it.
- **Suspected**: plausible, but needs a measurement or a document nobody could open.

"× n" after a finding means n reviewers raised it without seeing each other's work.

Positions are in mm from the top left corner of the board, front view. The ten raw reports, the brief and the proposed placement file are in `docs/design-review-rev-M-reports/`.

**Limits of this review.** Nothing was built or measured. Nothing was seen in JLCPCB's placement preview. JLCPCB's stock figures could not be read. The lead designed the board, so the lead's re-checks are not independent in the way the reviewers' work is.

## A. Change before ordering

### A1. The placement file has seven wrong rotations and three wrong positions. Confirmed.

Found by the manufacturing reviewer by reading JLCPCB's own footprint for each exact part number. The lead fetched the same footprint data separately for five of the parts and compared it with the KiCad footprints with a separate script. The results agree.

| Part | What it is | File has | Needs | As filed |
|---|---|---|---|---|
| C3 | 1000 uF bank capacitor | 180 | 0 | **Reversed** |
| C4 | 1000 uF bank capacitor | 0 | 180 | **Reversed** |
| J4 | Camera A socket | -90 | 90 | Half a turn out: opening faces inward |
| J5 | Camera B socket | 90 | 270 | Half a turn out |
| U1 | Gate driver | 180 | 270 | Quarter turn out |
| U3 | Limiter gate | 180 | 270 | Quarter turn out (lead did not fetch this one; same footprint family as U1) |
| RV1 | Trimmer | 0 | 270 | Quarter turn out |

- **Why:** `jlcfab.py` corrects rotations by package name. JLCPCB has several footprints per package. For this capacitor JLCPCB's footprint has the positive pad at the left, the same as KiCad's, so the script's half turn for electrolytic cans reverses it. The two SOT-23-6 parts use a different JLCPCB footprint from the three SOT-23-5 parts. The side-entry JST socket and the trimmer had no rule.
- **Positions:** KiCad's anchor is not JLCPCB's footprint origin for three parts. Q1 and U14 sit about 1.9 mm toward their tabs (Confirmed, 1.84 mm). J1 sits 1.43 mm toward the board edge (Reviewer-verified). Corrected coordinates: Q1 Mid Y -159.510, U14 Mid X 108.290, J1 Mid X 194.895.
- **Right as filed:** the twelve emitters at 90, all diodes and both small LEDs, the microphone, Q1, U14 and J1 (rotation), U2, U4, U5, U9, U10, U11, U12, U13, U15.
- **Fix:** correct the placement file and key the corrections in `jlcfab.py` on the JLCPCB part number. No board change. A proposed file is in the reports folder.
- **Still required:** JLCPCB's placement preview is the last check. Look at every part in the table, and at C3 and C4 above all: both "+" marks face the middle of the board.

### A2. Economic assembly reflows hotter than the emitters allow. Confirmed (numbers); damage Suspected.

- JLCPCB's capabilities page: Economic "255+/-5 °C (not adjustable)", Standard "240+/-5 °C".
- JNJ data sheet: 245 °C for 10 s maximum, and one reflow only.
- So Economic runs the twelve emitters 5 to 15 °C above their rating.
- **Fix:** order Standard assembly. Standard needs edge rails and fiducials, which JLCPCB can add. Or accept the excess knowingly. This is an order option, not a file change. **Owner's decision.**

### A3. Continuous emission is bounded only by R2 and R3, and the bound is too high for a home with children. Confirmed (calculation).

- **What the numbers are.** With the emitters on continuously, R2 and R3 (68 ohm each, in parallel) let about 0.27 A flow. That is about 40 W/m² at 100 mm with typical parts, 60 W/m² with unfavourable ones. The long-exposure limit for the cornea and lens is 100 W/m². It is exceeded inside 60 to 77 mm, and at 50 mm the allowed exposure is 6 to 11 minutes.
- **How to get there.** Not only by a fault (Q1 shorted, the driver stuck on, a ground clip on the SW test point). Firmware that flashes forever at the fastest rate the limiter allows gives about 90 % of the same average, because the bank sags until the resistors set the current. The lead re-derived this: the bank settles near 6.4 V and 0.24 A.
- **Nothing shows it or stops it.** The ARMED lamp shows ARM only. The 0.5 A fuse never trips. The emission is invisible.
- **The retina is not the issue.** Single flashes and bursts stay under 12 % of the retinal limit even at 20 mm.
- **Second problem, same parts:** with the bank shorted, R2 and R3 dissipate 3.1 W each in 2 W parts, indefinitely, with no protection, on thin tracks next to a capacitor (Reviewer-verified).
- **Fix:** raise R2 and R3. It is a value change only. The cost is recharge speed, which sets the sustained flash rate:

| R2, R3 each | Continuous current | 100 W/m² reached at (typical to unfavourable) | Sustained full-power flashes | Recovery after a 10-flash burst | R2, R3 with bank shorted |
|---|---|---|---|---|---|
| 68 ohm (now) | 0.27 A | 63 to 77 mm | about 60 per second | 0.2 s | 3.1 W each (over rating) |
| 150 ohm | 0.13 A | 43 to 52 mm | about 30 per second | 0.5 s | 1.4 W each |
| 330 ohm | 0.06 A | 29 to 35 mm | about 13 per second | 1.0 s | 0.65 W each |
| 680 ohm | 0.03 A | 20 to 25 mm | about 6 per second | 2.1 s | 0.3 W each |

  A burst for one swing is unaffected in every row: the bank is not recharged inside a burst even now. With the higher values, change the bleed resistor R4 (4.7 k) to 22 k so the idle bank voltage stays near 14.4 V. **Owner's decision:** it depends on whether the strobe must run continuously (for example for aiming or ball detection) and how fast.
- **Whatever value is chosen:** firmware should treat a bank below about 12 V for more than a second while not flashing as a fault, drop ARM and tell the user to unplug the charger.

### A4. The front of the board does not show which SAFE position is safe. Confirmed. × 4

- J10 pin 1 is ARM (91.35, 46.3), pin 2 ground, pin 3 unconnected. SAFE is a shunt on pins 1-2.
- On the front, the header's printed box encloses pins 2 and 3 (the parking position), and the word SAFE spans all three pins, centred on pin 2. ARM, GND and PARK are printed only on the back.
- A shunt on the boxed pins looks safe and leaves ARM free.
- **Fix:** silkscreen only. Print SAFE between pins 1 and 2, and PARK at pin 3, on the front.

### A5. A bare +15 V test pad sits 1.4 mm from ARM. Confirmed. × 7

- TP17 (+15 V) at (87.95, 46.4) is 1.4 mm, pad edge to pad edge, from TP11 (ARM) and 1.8 mm from J10 pin 1 (ARM). The first-power procedure tells the owner to probe TP17.
- ARM goes straight to two limiter chips rated for 6.5 V. A probe slip with the shunt off puts 15 V on them, and they cannot be replaced. With the shunt on, the slip shorts the rail.
- **Fix without re-routing:** cover TP17 with solder mask (no exposed pad), and measure 15 V at D2 or C1, where the neighbouring copper is ground. Or move TP17 if the board is re-routed for another reason.

### A6. ARM only reaches about 2.4 V, and the ARMED lamp is dim. Confirmed (calculation). × 5

- R102 (1 k) from the controller pin works against R36 (1 k) plus the lamp D5. The node sits at 2.3 to 2.5 V. The limiter inputs need 2.0 V. The lamp gets about 0.6 mA.
- It works, and it fails toward disarmed. The margin is thin for a signal that sits beside a 15 A flash.
- **Fix:** R102 to 470 ohm (a value already on the parts list). ARM becomes about 2.7 V and the lamp gets about 0.9 mA. The SAFE shunt still wins.

### A7. Check stock in JLCPCB's parts step, and never let the order continue without a part. Suspected.

- One source showed no stock for J1 (USB-C socket, C5143397) and J4/J5 (camera sockets, C265102), and for three small parts. JLCPCB's own figures could not be read by the reviewer or the lead, so this is not established.
- The owner cannot fit a surface-mount part later. A board ordered without J1 has no power socket.
- **Fix:** read the stock when uploading. Pre-order anything missing and wait.

## B. Worth fixing while the files are open

**Parts and values (no re-routing)**

1. **D2 to a 20 V stand-off TVS.** If the charger ever gave 20 V, the SMAJ16A would conduct continuously and overheat. Reviewer-verified × 3. The CH224A's behaviour with a wrong or open R7 is not in its datasheet.
2. **Tooling holes.** Their mask opening does not match JLCPCB's stated form, so JLCPCB may ignore them and add its own. Reviewer-verified.
3. **Parts list form.** The same JLCPCB number sits on several lines; merge them.

**Documents and print (no re-routing)**

4. **Schematic note says the radar module's pin row is "at the top".** It is at the bottom. Followed literally, it swaps the module's supply and ground. Confirmed. The silkscreen and `hardware-design.md` are right.
5. **A reversed emitter is a short, not a reverse-biased diode.** The part's two anode pads are joined inside, and the board ties two lands to the anode net, so a part turned half a turn bridges its footprint. The statements "14 V in reverse" and "damaged at first power-on" are wrong. Confirmed from the datasheet symbol and the footprint. The polarity check must be rewritten to match (section C2).
6. **The emitter's pad widths are quoted wrongly.** Both outer pads are 0.4 mm; the underside is symmetric. Delete the step that tells the builder to tell the cathode by pad width. Confirmed. This error was the lead's.
7. **Wrong figures an enclosure would be built from.** Reviewer-verified unless marked.
   - Microphone port: at (6.27, 58.91), not 9.0 mm from the left.
   - Controller board: underside about 11 mm above the board, top about 16 mm, plugs to about 17.5 mm (the documents say 8.5 and 14).
   - USB-C power socket: stands 0.45 mm past the edge, not 1.0 mm.
   - Radar module: antenna face 6.0 mm above the board and pins about 4.6 mm out of the back (Confirmed; the lead's earlier 6.7 and 5.5 were wrong).
8. **"R7 not fitted = 20 V" in the parts list** is true of a different chip in the family. The CH224A's table has no entry for an open pin and goes up to 28 V. Reviewer-verified × 3.
9. **`critical-path.md` tells the owner to check ARM at a point the SAFE shunt holds at 0 V**, so the check passes with any firmware. There is no test point on the controller side of R102. Reviewer-verified.
10. **Assembler notes** should stand alone: drop the history in point 5, name all twenty parts between the socket rows, and add lines for C3 and C4 polarity, the camera sockets' direction and the reflow choice.
11. **Test point numbers.** The procedures use numbers that are not printed on the board. Only six pads carry a number; the rest carry net names. Add a "printed label" column.
12. **Smaller document slips:** `fab/rev-J/` in section 3 of the hardware design; "install a resistor" at R51 and R52 in the specifications; rev K and L positions in the README's description; the gain legend prints 22 and 100 for gains of 23 and 105; the 14 to 15 V window at first power is too tight.

**Copper (needs the board re-routed; collect these for the next layout pass)**

13. **The camera B trigger track runs under U10**, 0.22 mm from its soldered centre pad for 4.35 mm. Confirmed.
14. **Limiter and other nets thread the socket rows the owner solders by hand**, 0.23 to 0.31 mm from the pins. Reviewer-verified. Until then, see check C4.
15. **The SW and gate test points are 1.3 to 2.4 mm from neighbours** where a bridge fires the emitters without the limiter. Reviewer-verified.
16. **Decoupling:** U13 pin 4 reaches its capacitor through 16 mm of copper and two vias; U2 and U5 are similar. Reviewer-verified.
17. **Heat:** R2, R3 and R98 sit on thin tracks with no spreading copper. Reviewer-verified.
18. **Radar front end:** return the gain-setting parts to one ground point at the module's ground pin, and add small capacitors at the module's signal pins. See C7 and C8.
19. **Additions:** a test point on the controller side of R102; a visible lamp across the emitters; series resistors at the converter's data output and the comparator's output.

## C. Checks for the first board

Do them in this order. The bring-up reviewer's full order is in `bring-up.md`.

1. **Today, with the controller board alone on USB:** measure its 5V pin from each USB socket. Expect 4.5 to 5.0 V. Some boards of this kind give under 3 V until a solder pad on them is bridged. The board's 5 V rail (the microphone comparator and the sync buffer) comes only from this pin. Suspected.
2. **Before any power: ohmmeter, then the emitter check.** Measure R7 (56 k) and TP1 to the SW pad. Then the bench supply at 5.0 V, 50 mA limit, plus on TP1, minus on the SW pad (not on the ground post or TP4, which are in the same row).
   - Good board: all twelve glow dimly in a phone camera. The supply may sit in current limit just under 5.0 V; that is normal. For a check without a camera, read millivolts across each of R10 to R15.
   - All emitters turned: the supply sits near 0 V in current limit.
   - One turned: about 2.6 V, one bright emitter, eleven dark.
   - This replaces the text in `hardware-design.md` section 9, whose fault model is wrong.
3. **First power from the bench supply, not from a charger.** Feed +15 V at D1's cathode or R2, 100 mA limit, ramped from 0 to 15 V, no controller. A reversed capacitor or TVS then shows as a current limit, not a burst can. Make the first charger plug-in through an inline USB-C meter.
4. **After soldering the sockets, before fitting the controller:** check for no continuity between the socket pins and the limiter test points beside them (J2 pins 11 to 17 against TP7 to TP10).
5. **Measure the radar's 5 V rail before soldering the radar module**, not after.
6. **Limiter timing before the first armed power-up:** 15 V unplugged, bank under 1 V, shunt off. The driver has no supply, so no flash is possible, and the limiter runs from the controller's 3.3 V. Expect 44 to 55 us on and 282 to 350 us hold-off. Repeat with the radio on.
7. **First flashes at reduced voltage:** emitters covered, bench supply at 5 to 6 V, single flashes, then step up reading TP4 (expect 125 to 170 mV at 15 V; it reads a few percent high). Tape over the SW pad first.
8. **Sensors against the flash**, emitters covered, nothing moving:
   - Radar outputs (TP19, TP20) while flashing. One reviewer calculates a ground-shift pulse of the same order as the ball signal (Suspected; an upper bound). The fix is in firmware: ignore the radar from each flash to about 1.5 ms after it.
   - Microphone trigger (TP15, TP16) at each gain step, with and without tape over the microphone port. A MEMS microphone can respond to pulsed light. × 3 on the general risk.
   - Tap the board while watching the radar outputs (ceramic capacitors in the gain path turn shock into signal).
9. **Radar outputs with the radio on and off.** The antenna is about 10 mm from the radar module, and the radar inputs have no filtering. If the link is USB, keep the radio off as a firmware rule.
10. **ARM level at TP11** when armed: 2.3 V or more (2.7 V after A6).
11. **Camera strobe polarity and delay:** confirm which level means the shutter is open, and treat the closing edge as late by tens of microseconds.

**Firmware rules that came out of the review** (for `hardware-interface.md`):

- Flash pin low before ARM goes high. If the flash pin is already high when ARM rises, one normal flash fires. Reviewer-verified × 2.
- Set maximum drive strength on both camera trigger pins; one of them defaults to half.
- Refuse to arm unless the bank reads about 13.0 to 15.8 V.
- Ignore the microphone trigger and the radar around each flash, and for a few seconds after power-up.
- Never drive GPIO4 or GPIO18 as outputs.
- Club speed needs a fit to a chirp, not a spectrum peak: across the swing the radar never sees the full Doppler shift.

## D. Checked and found sound

- **Pins and footprints:** every footprint is pad-for-pad identical to the KiCad library or the project's own file; every IC pin table matches its maker's for the package ordered; every diode, lamp and capacitor is the right way round in the circuit; the microphone's land pattern and port match ZillTek's drawing.
- **Controller:** no used pin is a strapping, memory, USB, debug or LED pin. Reset and boot give only short low-level glitches on the flash, ARM and trigger pins. Pull-downs hold flash and ARM low with the controller absent.
- **Limiter:** the logic is what was intended; firmware cannot stretch a flash; every power-up order and every off state holds the gate off; a stuck command gives one limited flash.
- **Power:** gate drive, undervoltage behaviour, the 5 V-only charger case (no flash, nothing stressed), fuse, back-feed (only 0.1 mA through the sense divider), the radar regulator's headroom.
- **Signal chains:** the radar amplifier is AC-coupled and cannot saturate on the module's offset; its pass band covers club and ball; the converter's mode pins and clocks are right; microphone gains and thresholds match the documents.
- **Copper:** design rule check reproduced at 0 violations; planes whole; nothing beside the switched node; nothing foreign in the radar or microphone front ends; the limiter's timing nodes are short and well clear of what could move them, also under the controller board.
- **Mechanical:** nothing shadows the emitters inside 46 degrees; the controller is outside the radar's main beam; all plugs enter from outside the board; all four screws can be reached; hand-soldered ground pins have thermal spokes.
- **Eye safety arithmetic:** reproduced within a few percent, formulas and limits correct.
- **Files:** Gerbers equal a fresh plot of the board; four copper layers in order; outline closed at 99 x 99 mm; paste only where parts are assembled; the parts list documents agree with each other and with the netlist; every part number is the part intended; all 15 controller pins in the firmware pin map are right.

## E. What nobody could check, and what would settle it

| Item | What would settle it |
|---|---|
| Every rotation and position in section A1 | JLCPCB's placement preview |
| JLCPCB stock | JLCPCB's parts step at upload |
| Whether 255 °C harms the emitters | Not testable in advance; avoid by ordering Standard |
| CH224A with DP and DM open, or with R7 wrong | First charger plug-in through a USB-C meter |
| The controller board's 5V pin and underside | Check C1; look at the board |
| Emitter current and output above 1 A | TP4 on the first board; output is not measurable at home |
| Flash and radio pickup in the radar and microphone | Checks C8 and C9 |
| Wi-Fi range with the antenna over solid copper | Only matters if the radio is used |
| Which end of the JST plug is pin 1 | Buzz each cable before plugging in a camera |
| Height of the socket strips, spacing of the controller's two USB sockets | Measure the parts in hand |
| Temperatures in the fault cases | Estimates only |

## F. Findings raised and dropped, and corrections

- **Microphone rotation (pins):** raised as unchecked. The manufacturing reviewer checked it against JLCPCB's footprint: right as filed.
- **"No '+' mark on JLCPCB's emitter footprint" (manufacturing):** the owner's screenshot of JLCPCB's footprint shows it.
- **Radio interference rated MAJOR (rf-emc):** only if Wi-Fi or Bluetooth must run during capture. The planned link is USB, so it is a firmware rule and a first-board check here.
- **20 V at first power rated MAJOR (bring-up):** kept as a first-power procedure change (C3) and a part change in B, because it needs a second fault to happen.
- **Controller antenna over copper (rf-emc, layout):** real, but only matters if the radio is used.
- **Corrections to what the lead had written earlier:** the USB-C socket overhang (0.45 mm, not 1.0), the radar module's height and pin length, the emitter pad widths, the "reverse voltage" fault model for emitters, and the half-turn rule for electrolytic capacitors in the placement script.
