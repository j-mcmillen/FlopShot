# Design review brief: FlopShot timing and strobe board, rev M

You are one of ten independent reviewers. Each has a different slice. Read this brief fully, then your own assignment (in the message that started you).

The design was produced by scripts written by an AI assistant working with the owner. Nobody independent has reviewed it since rev F, and the board has changed completely since then. Nothing has been built or powered. Treat every statement in the project's own documents as a claim to test, not as a fact.

## What the board is

FlopShot is a home-built golf launch monitor. This board sits beside the ball, about 0.5 m away, looking across it. It lights the ball with short infrared flashes, triggers two USB cameras, and carries the sensors that detect the swing and the impact. The values below were read from the rev M design files (netlist and parts list), not from the documents.

- **Power in.** USB-C receptacle J1 (GCT USB4110, power only). U10 CH224A is a USB PD sink controller; R7 56 k on its CFG1 pin asks for 15 V. Its DP and DM pins are left open. F1 is a 0.5 A resettable fuse, D1 SS34 a series diode, D2 SMAJ16A a TVS, C1 10 uF. D3 (yellow LED) with D6 (11 V zener) lights when the rail is near 15 V. Net `+15V`.
- **Capacitor bank.** R2 and R3 (68 ohm 2 W each, in parallel) charge the bank from `+15V`. Bank: C3 and C4 (1000 uF 25 V electrolytic cans) and C5 to C8 (10 uF 50 V). Net `/VBANK`. R103 100 k and R104 15 k divide the bank voltage for a controller ADC pin, with C104.
- **Emitters.** D10 to D21: twelve JNJ-3838JID0113B90/42mil 850 nm emitters (double junction, rated 1 A continuous, 3 A pulse at 100 us and 10 % duty, 5 V reverse). Six strings of two in series. Each string has one 3.0 ohm 2 W 2512 resistor (R10 to R15) to the switched node `/SW`.
- **Switch.** Q1 AOD4184A (TO-252) connects `/SW` to ground through R23 (10 milliohm sense resistor, test point TP4). U1 UCC27511A drives the gate through R20 4.7 ohm (on) and R21 2.2 ohm (off). U1's supply comes from `+15V` through R101 1 k and is clamped by D7 (12 V zener). D4 SS34 is across the strings. R24 10 ohm and C22 1 nF are a snubber. The intended flash current is about 2.4 A per string, about 15 A in total.
- **Flash limiter.** The controller's flash pin goes through R30 to a chain of two 74LVC1G123 one-shots (U2, U5) and two gates (U3 74LVC1G10, U4 74LVC1G02). The intent: no flash longer than about 47 us and a hold-off of about 0.3 ms before the next one, whatever the firmware does; and no flash unless ARM is high. The limiter's output (`/GATE_LOGIC`) reaches U1 through C103 (22 nF) with R34 (10 k) to ground at the driver. J10 (SAFE) is a 3-pin header: a shunt on pins 1-2 ties ARM to ground; R102 1 k is between the controller's ARM pin and that node. D5 (red LED) shows ARMED.
- **Controller.** An ESP32-S3 development board (ESP32-S3-WROOM-1 N16R8 module, DevKitC-1 pin order, two USB-C sockets) plugs into two 1x22 socket strips, J2 (inner row) and J3 (outer row, only its ground pins are used). It is powered from its own USB cable. The board's 3.3 V and 5 V logic rails come from the controller board's 3V3 and 5V pins. Inner row, from the antenna end: 3V3, 3V3, RST, GPIO4, 5, 6, 7, 15, 16, 17, 18, 8, 3, 46, 9, 10, 11, 12, 13, 14, 5V, GND. Used: GPIO4 I2S data in, GPIO5 bit clock, GPIO6 word clock, GPIO7 master clock out (through R100), GPIO15 and GPIO16 camera strobe inputs, GPIO17 camera A trigger, GPIO18 microphone trigger (active low), GPIO8 flash, GPIO9 ARM, GPIO10 bank voltage, GPIO11 camera B trigger, GPIO12 to 14 on the debug header J12. Firmware does not exist yet.
- **Cameras.** Two Innomaker U20CAM-9281M (OV9281, global shutter, USB). Per the camera's datasheet: the trigger input is an optocoupler LED with 200 ohm on the camera, for 3.3 V to 5 V, rising edge; the strobe output is an optocoupler transistor that conducts while the shutter is open. Each camera has two separate 2-pin headers. On the board, J4 and J5 are 4-pin JST PH side-entry sockets: pin 1 trigger, 2 ground, 3 strobe, 4 ground. The controller pin drives the trigger directly through a 0 ohm part (R51, R52). Each strobe line has a 4.7 k pull-up to 3.3 V (R111, R112) and 1 k in series to the controller (R54, R56). The owner will make the cables.
- **Impact trigger.** MK1 ZTS6117 top-port MEMS microphone into U11 LMV321 (gain about 5, 23 or 105, chosen by a shunt on J9), then U9 LM393 comparator with trimmer RV1 for the threshold. J6 is a 4-pin header: 3V3, signal to the comparator chain, onboard microphone output, ground; a shunt on pins 2-3 selects the onboard microphone.
- **Side radar.** A1 RFbeam K-LC2 24 GHz Doppler module (through-hole, hand-fitted, sits on its back cover, VCO pin open). U14 78M05 makes 5 V for it from `+15V` through R98 (68 ohm 2 W). U12 MCP6022 amplifies I and Q. U13 PCM1808 converts both to I2S for the controller. The radar is meant to see the club before impact and give club speed.
- **Sync out.** U15 74AHCT1G125 buffers a sync signal to J13 (JST PH, through-hole).
- **Board.** 99 x 99 mm, four copper layers (front, two inner ground planes, back), 1.6 mm. All parts on the front. The controller board is along the top edge; the flash limiter's parts sit under it, between the two socket strips. The radar module is in the top left corner. The emitters are at the bottom centre with the bank capacitors in the bottom corners. Camera sockets are on the left and right edges. The USB-C power input is on the right edge. Four M3 mounting holes.

## The owner's constraints

These change how serious a finding is. Use them.

- **Assembly:** JLCPCB makes the board and fits every surface-mount part (single side, Economic assembly if possible). The owner solders only the through-hole parts: A1, J2, J3, J6, J9, J10, J12, J13.
- **No rework:** the owner cannot change, add or remove a surface-mount part (no hot air, no reflow). Anything that needs a surface-mount part changed after assembly means a new board order. A resistor in a cable, a shunt on a header, a wire on a through-hole pin or a test point, and firmware changes are possible.
- **No parts in advance:** the first real parts arrive on the assembled boards. On hand now: the ESP32-S3 boards (measured: 56.5 mm long, pin rows 25.4 mm apart), the two cameras and lenses. Checks must be done on paper, or planned as safe checks on the first board.
- **Tools:** a home electronics bench (bench supply, meter, oscilloscope assumed). KiCad 10.0.8 on Windows.
- **Where it is used:** in homes with children and pets who may look at the emitters from close by. Eye safety matters, including under a single fault and while firmware is being developed.

## What was already checked, and how

- KiCad 7.0.11 design rule check by script: 0 violations. KiCad 10.0.8 DRC by the owner: passed. KiCad 10 ERC: 0 errors, 21 warnings about library symbols.
- A script compared every pad on the board with the schematic netlist: 0 differences. This proves the board matches the schematic. It says nothing about whether the schematic is right.
- Against datasheets: the camera trigger and strobe circuits; the K-LC2 footprint, pin order and orientation; the emitter land pattern and which side is the cathode (datasheet drawings and JLCPCB's own footprint); the CH224A centre pad size (a WCH package sheet, text only); the controller board's pin order (seller's pinout sheet).
- The placement file's rotation for the twelve emitters was corrected today after comparing with JLCPCB's footprint. No other part's rotation has been compared with JLCPCB's footprints. Nothing has been seen in JLCPCB's placement preview.
- Not done: no simulation of any circuit, no measurement, no review by a person.

## Known open items

`project/README.md` has a list "Open items before ordering" (16 items) and sections "What rev M does not know yet" and "What rev L does not know yet". Skip these unless you have new evidence that changes their severity. In short: emitter polarity untested on a real part; PD behaviour untested; microphone and radar untested; trigger current (about 9 mA from a 3.3 V pin) and trigger-to-exposure delay unmeasured; string current is an estimate from extrapolated emitter data; eye safety is a calculation.

## Files (all read-only)

| Path | What |
|---|---|
| `/home/claude/reviewM/project/` | Frozen copy of the rev M project. `README.md` is the engineering record: long, and partly historical (it describes revs F to L as well). |
| `/home/claude/reviewM/project/timing-strobe-board.kicad_sch`, `.kicad_pcb`, `.kicad_pro`, `.kicad_dru` | Schematic, board, project rules (KiCad 7 file format) |
| `/home/claude/reviewM/project/GolfSim.kicad_sym`, `GolfSim.pretty/` | The project's own symbols and footprints |
| `/home/claude/reviewM/project/docs/` | `bom.csv`, schematic PDF, renders. `design-review-rev-F.md` is a review of a much older board: do not rely on it. |
| `/home/claude/reviewM/project/fab/rev-M/` | What goes to JLCPCB: Gerber and drill files (`gerbers/` and the zip), `jlcpcb-bom.csv`, `jlcpcb-cpl.csv` (placement), `fit-by-hand.csv`, `assembly-notes.txt` |
| `/home/claude/reviewM/project/generator/` | The scripts that made the design. `design.py` is the schematic as code. `pcbgen.py` places the parts. `route.py` is the router. `jlcfab.py` writes the JLCPCB files, with its rotation corrections. `eye_safety_revJ.py` is the eye safety calculation. |
| `/home/claude/reviewM/repo-docs/` | The repository's documents: `hardware/specifications.md`, `hardware/hardware-design.md` (procedures in sections 9 and 10), `hardware/bom.md`, `software/hardware-interface.md` (pin map for firmware), `docs/safety.md`, `docs/system-overview.md`, `docs/critical-path.md` |
| `/home/claude/reviewM/context/netlist_by_part.txt` | Every part, every pin, pin name, net |
| `/home/claude/reviewM/context/netlist_by_net.txt` | Every net and the pins on it |
| `/home/claude/reviewM/context/components.txt` | Every part: value, footprint, manufacturer part number, JLCPCB (LCSC) number, notes |
| `/home/claude/reviewM/context/schematic-1.png` | Schematic sheet at 150 dpi (large: crop it to read it) |
| `/home/claude/reviewM/context/layer-F_Cu.png`, `layer-In1_Cu.png`, `layer-In2_Cu.png`, `layer-B_Cu.png`, `silk-front.png`, `silk-back.png` | One image per copper layer and silkscreen. The back views are not mirrored except `silk-back.png`. |
| `/mnt/user-data/uploads/1ff5348f-K-LC2_Datasheet.pdf` | RFbeam K-LC2 datasheet |
| `/mnt/user-data/uploads/be41dbff-C19185848.pdf` | JNJ emitter datasheet |
| `/mnt/user-data/uploads/5e419491-9fa0ce4cc55b23b7993e5af28a05031665460942b2b5fbf7c14762d57a093f4a.pdf` | Innomaker U20CAM-9281M camera datasheet |
| `/mnt/user-data/uploads/82503644-C481300.pdf` | ZillTek ZTS6117 microphone datasheet |
| `/usr/share/kicad/` | KiCad 7 standard symbol and footprint libraries |

Board coordinates: in the `.kicad_pcb` file the board's top left corner is at (100.55, 100.00) mm and the outline runs to (199.55, 199.00). Give positions in mm from the top left corner of the board, front view, and say so.

## Tools and rules

- KiCad 7.0.11 is installed: `python3 -c "import pcbnew"` works and `kicad-cli` is on the path. `/home/claude/kicadgen/sexp.py` is a small S-expression parser you may import.
- Work only in your own scratch folder `/home/claude/reviewM/<your-name>/` (create it). Copy files there if you need to modify or re-run anything. Write nowhere else. Do not run the generator scripts in place.
- The shell has no general internet. Use the web search and web fetch tools for datasheets and vendor pages, and give the URL for anything you rely on. If you cannot open a datasheet, say so. Do not quote a pinout, a rating or a dimension from memory.
- Do not use any browser tool, any `mcp__remote-devices__*` tool, any memory, email, calendar, artifact or document tool, and do not use `git` or `gh`. Do not post or publish anything anywhere. Do not start further agents. Do not ask the user questions: state your assumption and carry on.

## What a good finding looks like

The owner will act on what you report, so a wrong finding costs more than a missed one. Check before you claim.

For each finding give:

1. **Severity:** `BLOCKER` (as built it will not work, will be damaged, or is unsafe), `MAJOR` (likely to need a part change or a new board, or will seriously slow bring-up), `MINOR` (worth fixing while the files are open), `NOTE`. Remember the no-rework constraint when you choose.
2. **Confidence:** `VERIFIED` (say how: datasheet page and URL, a measurement you took from the board file, a calculation you show), `LIKELY`, or `SUSPECTED` (say what would confirm it).
3. **Evidence:** reference designators, pin numbers, net names, coordinates, values, and the datasheet figure it conflicts with.
4. **Fix:** the smallest change that resolves it, and whether it can be done without a new board.

Also list, briefly, what you checked and found sound, and what you could not check. Coverage matters as much as findings.

## Your report

Write the full report to `/home/claude/reviewM/<your-name>/report.md` (use a shell heredoc if your file tool refuses). Then return, as your final message, the findings in ranked order with their severity, confidence, evidence and fix, followed by the "found sound" and "could not check" lists. Keep the final message under about 1,500 words: put long calculations and tables in the file and refer to them.
