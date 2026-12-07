# Design review brief: FlopShot timing and strobe board, rev N (follow-up review of the changes since rev M)

You are one of three independent reviewers. Each has a different slice. Read this brief fully, then your own assignment (in the message that started you).

The design is produced by scripts written by an AI assistant working with the owner. Rev M of this board was reviewed by ten independent reviewers on 6 December 2026. Rev N is the designer's answer to that review: parts were added, one test point was removed, and the board was placed and routed again. **Nobody independent has looked at rev N.** Nothing has been built or powered. Treat every statement in the project's documents, and in this brief, as a claim to check, not as a fact.

Your job is the changes and what they may have broken. You do not need to repeat the whole rev M review, but the routing is all new, so anything that depends on where copper runs is in scope again.

## What the board is

FlopShot is a home-built golf launch monitor. This board sits beside the ball, about 0.5 m away. It lights the ball with short infrared flashes, triggers two USB cameras, and carries the sensors that detect the swing and the impact.

- **Power in.** USB-C receptacle J1, USB PD sink controller U10 (CH224A) asking for 15 V, fuse F1, series diode D1, TVS D2 (SMAJ20A in rev N), net `+15V`. R5 and R6 are 0 ohm links on `/VBUS`.
- **Capacitor bank.** R2 and R3 (68 ohm 2 W each, in parallel) charge the bank from `+15V`. Bank: C3, C4 (1000 uF 25 V), C5 to C8. Net `/VBANK`, about 14.5 V. R4 4.7 k bleeds it.
- **Emitters.** D10 to D21, twelve 850 nm emitters, six strings of two in series, each string with a 3.0 ohm resistor (R10 to R15) to the switched bus `/SW`. About 2.4 A per string during a flash.
- **Switch.** Q1 (AOD4184A) connects `/SW` to ground through R23 (10 milliohm, net `/ISENSE`). U1 (UCC27511A) drives the gate (`/GATE_Q`). D4 (SS34) clamps `/SW` to `/VBANK`. Snubber R24, C22.
- **Flash limiter.** The controller's flash pin (`/FLASH_MCU`) goes through R30 to `/FLASH_CMD`. U2 (74LVC1G123) makes a pulse of at most about 47 us (`/OS1_Q`). U5 (74LVC1G123) makes a hold-off of about 300 us (`/HOLD`). U3 (74LVC1G10) and U4 (74LVC1G02) combine them: `GATE_LOGIC = FLASH_CMD and OS1_Q and ARM and not HOLD`. `/GATE_LOGIC` goes through C103 (22 nF, AC coupling, with R34 10 k) to the gate driver. `/ARM` comes from the controller pin `/ARM_MCU` through R102 (470 ohm), is pulled down by R32 (10 k), lights D5 (ARMED) through R36 (1 k), and can be shorted to ground by a shunt on J10 pins 1-2 (SAFE). These four chips and their parts sit between the two socket rows, under the controller board.
- **Controller.** An ESP32-S3 development board (DevKitC-1 pin order) on two 1x22 socket strips: J2 (inner row, every signal) and J3 (outer row, ground only). The owner solders J2 and J3 by hand, from the back.
- **Cameras.** J4, J5 (JST PH side entry). Trigger outputs from two controller pins through 0 ohm links; strobe inputs with pull-ups.
- **Impact trigger.** MEMS microphone MK1, amplifier U11, window comparator U9 (LM393, open collector), trimmer RV1.
- **Side radar.** A1 RFbeam K-LC2 24 GHz module (through-hole, hand-fitted, sits on its back cover). U14 78M05 makes `/RAD_5V`. U12 (MCP6022) amplifies I and Q by 101. U13 (PCM1808) converts to I2S.
- **Board.** 99 x 99 mm, four copper layers (front, two inner ground planes, back), 1.6 mm, all parts on the front.

## What changed from rev M to rev N (the designer's list: check it)

**Removed**
- TP17, a test pad on `+15V` that sat 1.4 mm from the ARM test pad.

**Values changed**
- R102 1 k to 470 ohm. D2 SMAJ16A to SMAJ20A.
- R2, R3 stay 68 ohm. That is the owner's decision. Do not re-argue it.

**Parts added (ten; every one uses a part number rev M already used)**
- D8 (red 0603 LED, same part as D5) and R39 (1 k): from `/VBANK` through R39 (net `/IR_LED`) to the LED anode; LED cathode on `/SW`. Intent: a visible "IR ON" lamp that lights while the switched bus is held low, which is when the emitters carry current. One 47 us flash should be too short to see; a steady light should mean the emitters are lit continuously (a shorted Q1, a stuck driver, or firmware that flashes without end). In the designer's fault case the bank sits near 5.3 V and the lamp gets about 3.5 mA.
- R37, R38 (10 k): `/OS1_Q` to `/OS1_TP` (test pad TP8) and `/HOLD` to `/HOLD_TP` (test pad TP9). Intent: nothing that touches TP8, TP9 or their tracks can hold the limiter's internal signals.
- R40 (100 ohm): U13's data output (`/ADC_DOUT`) to the controller pin (`/I2S_DIN`, GPIO4).
- R41 (470 ohm): the comparator outputs (`/MIC_CMP_N`, with the pull-up R76 4.7 k to 3.3 V) to the controller pin (`/MIC_TRIG_N`, GPIO18). TP16 is on the controller side.
- C106, C107, C108 (100 pF C0G): from the module pins IF_I (`/RAD_I`), IF_Q (`/RAD_Q`) and VCO (`/RAD_VCO`, which has no other connection) to ground. In rev M the VCO pin was left open.
- R42 (0 ohm): the low ends of the gain-leg capacitors C83 and C87 are now on a net of their own, `/RAD_REF`, which meets ground only through R42, placed just below the module's ground pin (A1 pin 4). Intent: the flash current in the ground planes should not appear between the module's ground and the amplifier's gain reference.
- TP27: a test pad on `/ARM_MCU` (the controller side of R102).

**Placement and copper (all of it is new; these are the intended differences)**
- J2's pads are oval, 1.5 mm along the row and 2.0 mm across it, 1.0 mm hole (were 1.7 mm round). J3 is unchanged.
- Five nets cross the J2 row between two pins, on the front, each drawn by hand exactly half way between the pins: `/FLASH_CMD` between pins 12 and 13, `/GATE_LOGIC` between 13 and 14 (both unconnected pins), `/OS1_TP` between 14 and 15, `/ARM` between 15 and 16, `/HOLD_TP` between 16 and 17. Claim: 0.395 mm from each pad; nothing else crosses the row between two pins on either layer; on the back no copper of another net is within 1.0 mm of a J2 pin, 0.9 mm of an A1 pin or 0.9 mm of any header pin.
- Claim: no track of another net runs on the front inside U10's outline; camera B's trigger (`/FSIN_B_CMD`) is 4.6 mm from the nearest U10 pad.
- TP3 (`/SW`) moved to (30.4, 69.1), beside D4 and D8. TP2 (`/GATE_Q`) moved to (55.0, 55.3), beside the gate pin.
- The limiter test row at y 46.4 is now, left to right: TP7 (74.0), TP10 (76.9), TP8 (79.8), TP9 (82.7), TP11 ARM (85.6), TP27 (88.5), then J10. R5's bare `/VBUS` pad is 1.4 mm below the pad at x 82.7 (in rev M that pad was `/GATE_LOGIC`; nobody flagged it).
- D5 and R36 (ARMED lamp) moved to x 89.3, y 36.7 to 41.5, right of the logo.
- C31 and C35 moved to sit at U2 pin 8 and U5 pin 8, with hand-drawn tracks; U13 pin 4 to C97 has a hand-drawn track. Other hand-drawn limiter links: `+3V3` from U3 pin 5 to C33 to U4 pin 5; `/NX` U3 pin 4 to U4 pin 1; `/RC2` U5 pin 7 to R35 to C34.
- Heat-spreading copper (wide hand-drawn tracks) at both pads of R2, R3 and R98. The `/ISENSE` track from Q1's source to R23 is 2.2 mm wide.
- The 5 V rail is steered away from the space between the socket rows.
- SAFE header print: a bar and SAFE under pins 1-2, PARK at pin 3. "IR ON" printed at D8, "ARMED" beside D5.

Coordinates in this brief and in the project documents are millimetres from the board's top-left corner as the files draw it: page coordinate minus 100 in x and y. The board outline runs from x 0.55 to 99.55 and y 0 to 99.

## The owner's constraints

These change how serious a finding is. Use them.

- **Assembly:** JLCPCB makes the board and fits every surface-mount part (single side). The owner solders only the through-hole parts: A1, J2, J3, J6, J9, J10, J12, J13.
- **No rework:** the owner cannot change, add or remove a surface-mount part. Anything that needs a surface-mount part changed after assembly means a new board order. A resistor in a cable, a shunt on a header, a wire soldered to a large pad, and firmware are fine.
- **No parts in advance:** the first real parts arrive on the assembled boards.
- **Tools:** bench supply, multimeter, and an 8-channel 24 MHz USB logic analyser (5 V inputs). **No oscilloscope.** KiCad 10.0.8 on Windows.
- **Where it is used:** a home, with children and pets. Eye safety matters: the emitters are invisible infrared.

## What was already checked, and how

All by the designer's own scripts. Trust each only as far as its method deserves.

- KiCad 7.0.11 design rule check on the final board (`pcbnew.WriteDRCReport` after refilling zones, with the project's rules): 0 violations, 0 unconnected, 0 footprint errors.
- Board against the schematic netlist (`generator/compare.py`): 0 differences, 209 parts, 518 pins.
- Schematic check (`generator/verify.py`): no single-pin nets.
- The claims under "Placement and copper" above were each measured by a script the designer wrote, on the finished board.
- Placement file: rotations and offsets per JLCPCB part number in `generator/jlcfab.py`. They were worked out from JLCPCB's footprint data for rev M and confirmed then by the rev M manufacturing reviewer and by the lead for the ten parts that were wrong. Rev N adds no part number, but every position is new and two parts of an existing number are new or turned (D8, D5).
- Rev M was opened in KiCad 10 by the owner (DRC passed, ERC 0 errors). **Rev N has not been.**

## Known open items (skip these unless you have new evidence that changes their severity)

- R2 and R3 at 68 ohm: in a fault the emitters could exceed the long-exposure eye limit inside 77 mm. Accepted and documented.
- Nothing has been seen in JLCPCB's placement preview. Stock of J1 (C5143397) and J4/J5 (C265102) was shown as zero by one source on 6 December 2026.
- Economic assembly reflows at 255 C against the emitters' 245 C rating; the documents recommend Standard assembly.
- The first-board checks in section C of the rev M report.
- Everything in `project/docs/design-review-rev-M.md` section E ("what nobody could check").

## Files (read-only)

| Path | What it is |
|---|---|
| `/home/claude/reviewN/project/` | Frozen copy of the rev N project. `README.md` is the engineering record; its section "What changed from rev M (rev N)" is the designer's account. |
| `/home/claude/reviewN/project/timing-strobe-board.kicad_sch`, `.kicad_pcb`, `.kicad_pro`, `.kicad_dru` | Schematic, board, project rules (KiCad 7 file format) |
| `/home/claude/reviewN/project/GolfSim.kicad_sym`, `GolfSim.pretty/` | The project's own symbols and footprints |
| `/home/claude/reviewN/project/docs/` | `bom.csv`, schematic PDF, renders, `design-review-rev-M.md` (the rev M review) and its raw reports |
| `/home/claude/reviewN/project/fab/rev-N/` | What goes to JLCPCB: Gerber and drill files, `jlcpcb-bom.csv`, `jlcpcb-cpl.csv` (placement), `fit-by-hand.csv`, `assembly-notes.txt` |
| `/home/claude/reviewN/project/generator/` | The scripts that made the design. `design.py` is the schematic as code. `pcbgen.py` places the parts and draws the hand-drawn copper. `route.py` is the router. `finish.py` makes the silkscreen. `jlcfab.py` writes the JLCPCB files. |
| `/home/claude/reviewN/repo-docs/` | The repository's documents (`hardware/hardware-design.md` has the procedures; `system/safety.md`; `hardware-interface.md`) |
| `/home/claude/reviewN/context/netlist_by_part.txt` | Every part, every pin, pin name, net (rev N) |
| `/home/claude/reviewN/context/netlist_by_net.txt` | Every net and the pins on it (rev N) |
| `/home/claude/reviewN/context/components.txt` | Every part: value, footprint, manufacturer part number, JLCPCB (LCSC) number, notes |
| `/home/claude/reviewN/context/board.net` | The rev N netlist as KiCad exported it |
| `/home/claude/reviewN/context/kicad-pos-all.csv` | KiCad's own position file for rev N, before any JLCPCB correction |
| `/home/claude/reviewN/context/schematic-1.png` | Schematic sheet at 150 dpi (large: crop it to read it) |
| `/home/claude/reviewN/context/layer-F_Cu.png`, `layer-In1_Cu.png`, `layer-In2_Cu.png`, `layer-B_Cu.png`, `silk-front.png`, `silk-back.png` | One image per copper layer and per silkscreen side, 2400 px wide |
| `/home/claude/reviewM/project/` and `/home/claude/reviewM/context/` | The frozen rev M project and its netlist files, for comparison |
| `/mnt/user-data/uploads/1ff5348f-K-LC2_Datasheet.pdf` | RFbeam K-LC2 datasheet |
| `/mnt/user-data/uploads/be41dbff-C19185848.pdf` | Emitter datasheet |

## Tools and rules

- KiCad 7.0.11 is installed: `python3 -c "import pcbnew"` works and `kicad-cli` is on the path. `/home/claude/kicadgen/sexp.py` is a small S-expression parser you may import. `/home/claude/reviewN/project/generator/crop.py <board> x1 y1 x2 y2 out.png` draws a close-up of an area with pads labelled.
- Work only in your own scratch folder `/home/claude/reviewN/<your-name>/`. Copy files there to modify or re-run anything. Write nowhere else. The project is read-only.
- For datasheets and vendor pages use web search and fetch, and give the URL for anything you rely on. If you cannot open a datasheet, say so. Do not quote a pinout or rating from memory.
- Do not use browser, device, memory, email or calendar tools. Do not start further agents. Do not ask the user questions: state your assumption and carry on.

## What a good finding looks like

The owner will act on what you report, so a wrong finding costs more than a missed one. Check before you claim.

For each finding give:
1. Severity: BLOCKER (as built it will not work, will be damaged, or is unsafe), MAJOR (likely to need a bodge, a part change or a new board, or will seriously slow bring-up), MINOR (worth fixing while the files are open), NOTE.
2. Confidence: VERIFIED (say how: datasheet page and URL, a measurement you took from the board file, a calculation you show), LIKELY, or SUSPECTED (say what would confirm it).
3. Evidence: reference designators, pin numbers, net names, coordinates, values, and the datasheet figure it conflicts with.
4. Fix: the smallest change that resolves it. Remember the no-rework rule when you rate severity.

Also list, briefly, what you checked and found sound, and what you could not check. Coverage matters as much as findings. Say plainly where the designer's claims above are right.

Write the full report to `/home/claude/reviewN/<your-name>/report.md` (use a shell heredoc if your file tool refuses). Then return the whole report as your final message.
