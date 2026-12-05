# FlopShot timing and strobe board

KiCad project for the FlopShot golf launch monitor's timing and strobe board. The schematic is complete and checked. The board (rev F) is placed and routed and passes KiCad's design rule check. It takes its power from a USB-C port with USB Power Delivery at 15 V, and carries a top-port microphone with a gain header and a side-looking 24 GHz radar section. It has not been built, and the routing has not been reviewed by a person.

## What is here

| File | What it is |
| --- | --- |
| `timing-strobe-board.kicad_pro` | Project file. Open this in KiCad. |
| `timing-strobe-board.kicad_sch` | Schematic, one A1 sheet, twelve labelled blocks. |
| `timing-strobe-board.kicad_pcb` | The board, rev F: 100 x 100 mm, two layers, all parts on the front. |
| `timing-strobe-board.kicad_dru` | Board rules (0.2 mm copper clearance, and an allowance for the USB-C receptacle's own peg holes). KiCad loads this file with the board. |
| `docs/preview-front.png`, `docs/preview-back.png` | Each side as it should look when made: green mask, white print. The back is shown as you see it from the back. |
| `docs/board-front.png`, `docs/board-back.png` | Copper and print of each side. |
| `docs/board-rev-A-front.png` | The first layout, kept for comparison. |
| `docs/timing-strobe-board-schematic.pdf` | The schematic as a PDF. |
| `docs/bom.csv` | Bill of materials grouped by value and footprint, with the JLCPCB part number (LCSC column) where one has been chosen. |
| `GolfSim.pretty/` | Project footprint library: the emitter, the PD controller's package, the microphone and the radar module. |
| `GolfSim.kicad_sym` | Project symbol library: the CH224K PD controller, the ZTS6117 microphone, the K-LC2 radar module and the PCM1808 converter. |
| `fp-lib-table`, `sym-lib-table` | Tell KiCad where the two project libraries are. |
| `generator/` | The Python scripts that produced the schematic and the board. |

The files are written in KiCad 7 format so that KiCad 7, 8, 9 and 10 can all open them. A newer KiCad will offer to convert them on first save; accept that.

## Schematic blocks

| Block | Function |
| --- | --- |
| A | USB-C PD input: receptacle, CH224K controller asking for 15 V, resettable fuse, back-feed diode, TVS, 15 V indicator |
| B | Capacitor bank: 2 x 1000 uF plus ceramics, charged through 2 x 68 ohm |
| C | Emitter strings: 4 strings of 2 x SFH 4715AS, each with a 2.4 ohm resistor and a 0 ohm enable link |
| D | Strobe switch: UCC27511A gate driver, AOD4184A MOSFET, 10 milliohm current sense |
| E | Flash limiter: hardware cap on flash length and repeat rate, plus an ARM gate |
| F | Controller: ESP32-C3 SuperMini on two 1x8 sockets |
| G | Camera interface: 5 V trigger drivers and comparators on the STROBE inputs |
| H | Microphone trigger: window comparator with one trimmer |
| I | Expansion: optical gate input, radar ADC (I2S) header, mounting holes |
| J | Onboard microphone: top-port MEMS microphone, amplifier with a three-step gain header, and the link that feeds it to block H |
| K | Side radar: K-LC2 24 GHz Doppler module and a two-channel amplifier |
| L | Side radar: stereo converter on the I2S pins, and a 5 V supply taken from the 15 V rail |

## Safety behaviour built into the hardware

- A flash can only happen while `ARM` is high. `ARM` is pulled low, so the strobe is off through reset and boot.
- U2 limits any flash to about 47 us, whatever the firmware does (10 k x 4.7 nF).
- U5 blocks a new flash for about 300 us after each one ends (30 k x 10 nF).
- R2 and R3 limit how fast the bank recharges. If the switch stuck on, total emitter current would settle near 0.3 A, with about 1.2 W in each of the two resistors.
- The strobe needs the 15 V rail. From a charger that only gives 5 V the bank sits below the emitters' forward voltage and nothing flashes.
- These limits protect the emitters. They are not an eye-safety assessment. Do an IEC 62471 exposure calculation before running at full current, and view the emitters only through a camera.

## What was checked

- Every one of the 475 pins was compared with the intended design using KiCad's own netlist export. All 95 nets match.
- Pin-type checks found no outputs tied together, no power pins on signal nets and no undriven inputs.
- All footprint names exist in the KiCad standard libraries, apart from four in the project library `GolfSim.pretty`: the emitter (`LED_SFH_4715AS_A01`), the PD controller's package (`ESSOP-10-1EP_3.9x4.9mm_P1mm_EP2.1x3.3mm`), the microphone (`ZillTek_ZTS6117_2.75x1.85mm`) and the radar module (`RFbeam_K-LC2_THT`).
- The emitter footprint's pads and solder stencil openings were compared with the recommended solder pad drawing in the SFH 4715AS A01 datasheet (version 1.5). They match.
- The microphone footprint was drawn from the land pattern on page 7 of ZillTek's ZTS6117 datasheet (DS-1.1): four 0.6 x 0.54 mm pads, 1.05 mm apart one way and 1.93 mm the other, with the paste openings 0.025 mm smaller per side as the datasheet asks. Pin numbers follow the same drawing.

## What was not checked

- KiCad's Electrical Rules Checker was run in KiCad 10 on rev A, before the emitter footprint was assigned. It gave seven library warnings and no electrical errors. The warnings say that symbols differ from, or are missing in, the KiCad 10 libraries, because the symbols embedded here come from the KiCad 7 library. Do not update U2, U3 or U5 from the library without checking that the pins stay on their wires.
- Nothing has been simulated or built. Component values are calculated, not measured.
- The Electrical Rules Checker has not been run on rev F.

## The board (rev F)

Rev B put every part on the front. Rev C replaced the 12 V jack with a USB-C PD input and added the onboard microphone. Rev E changes that microphone to a top-port part and adds the gain header; only the microphone corner was placed again. There is no rev D. Rev F grows the board from 70 to 100 mm tall and puts a side-looking radar section in the new strip along the bottom; nothing above the strip moved except the two lower mounting holes, and the board was routed again from scratch.

- **Size and stack:** 100 x 100 mm, two copper layers, four M3 mounting holes 4 mm in from each corner. Any standard 1.6 mm, 1 oz board works.
- **Everything on the front.** The back carries no parts, only the ground plane.
- **Emitters:** top centre, four columns of two, 7 mm apart. Each column is one string, running top to bottom: two emitters, the 2.4 ohm resistor, then a 0 ohm link (JP1 to JP4). Remove a link to switch that string off.
- **Strobe loop:** drawn by hand in wide copper. The VBANK bus runs across the top between the two bank capacitors and drops into each string. The switched bus (SW) runs under the links to the MOSFET on the right. The clamp diode sits on a VBANK branch beside the last string.
- **Bank capacitors:** two surface-mount cans, one at each end of the VBANK bus. They are 10.5 mm tall and sit about 10 mm clear of the nearest emitter, so they do not shade the beam inside about 50 degrees off axis.
- **Emitter thermal pads:** each emitter's centre pad is its anode. The copper under it is on the anode net, never ground.
- **Controller:** the SuperMini plugs into the two sockets centred below the emitters, parts facing up, USB socket pointing down the board. Since rev F the board continues 30 mm below it, so the USB plug and cable lie over the radar amplifier; the plug clears the board by about 10 mm and only low parts sit under it. Socket spacing is 15.24 mm, from the module datasheet. No parts sit underneath it. Its decoupling capacitors are in a column just left of its 5V and 3V3 pins.
- **Around the controller:** flash limiter logic and gate driver on the right, the camera strobe comparator in the bottom right corner, microphone trigger on the left, USB-C power input at the left edge.
- **Edges:** USB-C power port and camera A connector on the left edge, camera B connector on the right edge. The SuperMini's own USB points at the bottom edge, 30 mm above it. The camera connectors are side-entry and open outward. They mirror each other about the board's centre line: both are centred 45 mm down from the top edge with the contact row 8.85 mm in from the side, and their names are printed in matching spots. The USB-C receptacle's front face is flush with the board edge.
- **Ground:** the whole back is one ground plane, unbroken under the strobe loop. Each ground pad on the front has a short stub and a via down to it, so there are no ground tracks. The front also has a ground fill over the whole board, including between the emitter strings. The fill is tied to the plane by stitching vias about every 7 mm, and about every 4 mm between the emitter columns, where it also runs under the string resistors and links between their pads. No patch of fill is left unconnected. The copper directly under each emitter is its own anode copper, not ground.
- **Tracks:** signals are 0.25 mm with 0.2 mm spacing. Supply, gate drive and snubber tracks are 0.5 mm. Tracks run square to the board with 45 degree corners. Vias are 0.6 mm with a 0.3 mm hole.
- **Test points:** bare 1.5 mm pads on the front, labelled with their net names. Four have room only for their number (TP7, TP10, TP14, TP16); their names are listed on the back.

### Silkscreen

- **Artwork:** the FlopShot name with a wedge as its underline and a ball lobbed over the top. It is on the front, top right, 28.6 mm wide, and on the back at 62 mm wide. The lettering is Montserrat ExtraBold Italic (SIL Open Font License) converted to plain shapes, so the board does not need the font installed. The artwork is not editable as text in KiCad; change it in `generator/brand.py`.
- **Front:** connector names (USB-C PD 15V, CAM A, CAM B, MIC at the onboard microphone, EXT MIC at its header, GATE, RADAR, K-LC2 beside the radar module's outline, and 15V OK at the indicator), GAIN x 22 and 100 over the two shunt positions of the gain header, the SuperMini's pin names between its sockets with the USB end marked, test point names, an invisible-infrared caution beside the emitters, and part references.
- **Back:** the name of each SuperMini pin and the net it carries, the pins of the EXT MIC, GATE and RADAR headers, the five pins of the radar module, the gain header's two shunt positions, the power input name, the camera connector names and the test point list.
- **Sizes:** all text has 0.15 mm strokes or wider. Names are 1.0 to 1.5 mm tall. References are 1.0 mm, or 0.8 mm where space is tight. JLCPCB gives 0.15 mm stroke and 0.8 mm height as its limits and recommends 1.0 mm height.
- **Clearances:** no print lies on a pad or closer than 0.2 mm to one. Labels avoid vias where there was room.
- **Vias moved:** 26 ground stitching vias that sat under the front print were moved up to 3.5 mm to clear it. Another 20 vias that carry tracks stay under print; they are covered by solder mask and print over them may show a small dimple.

### USB-C power input

- **Port:** J1 is a GCT USB4110-GF-A, a 16-pin receptacle that is entirely surface-mount (contacts and shell tabs), with two plastic locating pegs in unplated holes. Only VBUS, ground and the two CC pins are used.
- **Controller:** U10 is a WCH CH224K. R7 (56 k) makes it ask the charger for 15 V. Other values: 6.8 k for 9 V, 24 k for 12 V, not fitted for 20 V. Never run without R7, because 20 V is above the gate driver's 18 V limit.
- **Which chargers:** 15 V is a standard USB-PD level, normally offered by chargers of about 30 W and up. The board draws well under 1 A.
- **CC pins crossed:** J1's CC1 goes to U10 pin 6 (named CC2) and CC2 to pin 7 (named CC1). The two pins do the same job, and this keeps the tracks from crossing. Both tracks are drawn by hand because the contacts are too fine for the router's grid.
- **Path:** VBUS, fuse F1, diode D1, then the 15 V rail. D1 stops the bank feeding back into the port when the cable is pulled. C1 is only 10 uF because USB-PD limits the capacitance a device may put straight on VBUS; the 2000 uF bank sits behind R2 and R3.
- **Indicator:** D3 (yellow) lights through an 11 V zener, so it shows that 15 V has arrived, not just that a cable is plugged in. The turn-on point assumes an LED that drops about 2 V; a green or white part that drops 3 V would raise it by a volt.
- **Changed for 15 V:** string resistors R10 to R13 are 2.4 ohm (was 1.5) to keep about 3.3 A per string, R2 and R3 are 68 ohm (was 47), and the TVS is an SMAJ16A.
- **Not powered from this port:** the SuperMini and the 5 V and 3.3 V logic still take power from the SuperMini's own USB socket.
- **One back-side track:** the two VBUS contacts are joined by a 5 mm track on the back, under the receptacle.

### Onboard microphone

- **Parts:** MK1 is a ZillTek ZTS6117 analog MEMS microphone (JLCPCB C481300): top port, 2.75 x 1.85 mm, -42 dBV/Pa, 130 dB SPL overload point. U11 (LMV321) amplifies it and passes sound between about 340 Hz and 16 kHz, which keeps floor thumps and radio pickup out of the trigger.
- **Where it listens:** from the front. The sound port is in the top of the part, 9.0 mm from the left edge and 60.8 mm from the top edge of the board. There is no hole in the board. Leave an opening in the enclosure above the port.
- **Gain header (J9):** one 2.54 mm shunt sets the gain. No shunt: about 5. Pins 1-2 (marked 22): about 23. Pins 2-3 (marked 100): about 105. Pin 1 is the square pad; pin 2 is ground. The steps come from R84 (24 k, always in circuit), R85 (5.6 k) and R86 (1 k) against R83 (100 k). Changing a step needs no soldering. The shunt is not on the parts list; any standard jumper cap fits.
- **Supply:** the microphone runs from 3.3 V through R77 (1 k) with C74 and C75, which filter the SuperMini's supply noise. The amplifier's mid-rail reference is filtered the same way by C79, so supply noise is not amplified with the signal.
- **Capacitor type:** C76, between the microphone and the amplifier, must be C0G/NP0. ZillTek asks for no class 2 ceramic (X7R, X5R) near the microphone, because those turn vibration into signal.
- **Choosing the source:** JP5, a 0 ohm link, connects the amplifier to the trigger comparator. It is fitted by default. To use a microphone module on the EXT MIC header (J6) instead, remove JP5 first; with both in place two outputs would fight.
- **Setting the threshold:** pick the gain step, then trim with RV1. Trigger range at the board, per step: about 98 to 119 dB SPL with no shunt, 85 to 106 at 22, and 72 to 93 at 100. Those figures are calculated from the datasheet sensitivity for a steady tone, not measured.
- **Layout:** every amplifier track is on the front with no vias. The two feedback nodes are each under 7 mm of track.

### Side radar (new in rev F)

- **What it is for:** a 24 GHz Doppler radar looking across the ball, in the same direction as the emitters. It sees the club coming before impact, which the microphone cannot, and it measures motion towards or away from the board. It does not give club speed directly, because at impact the club crosses its beam sideways.
- **Module:** A1 is an RFbeam K-LC2 (25 x 25 mm, 15 dBm, I and Q outputs, 80 x 34 degree beam). It is not on the assembler's list: solder it in by hand, back cover against the board, pin row at the top. With the pins along the top the 80 degree beam is horizontal. The module is rated to only 250 V of static, so use a grounded iron and a wrist strap.
- **Where:** bottom right, in the strip added below the controller, as far as the board allows from the strobe loop. A ground patch under solder mask sits beneath the module's cover, and no tracks run under it on the front.
- **Amplifier:** U12 (MCP6022) amplifies I and Q by 101 each, from about 16 Hz to 16 kHz. Inputs are AC coupled because the module's outputs carry up to 200 mV of offset. Outputs sit at 2.5 V.
- **Converter:** U13 (PCM1808) is a stereo converter on the I2S pins the RADAR header already used: bit clock on GPIO21, word clock on GPIO1, data on GPIO20. It needs a master clock of 256 times the sample rate (12.288 MHz at 48 kHz), which the SuperMini must output on GPIO2. I is the left channel, Q the right.
- **GPIO2:** it is a boot strapping pin that must be high at reset. R99 pulls it up, and the converter's clock input does not load it. R100 is a series resistor at the converter end of the clock track.
- **Supply:** U14 (78M05) makes a separate 5 V for the module, the amplifier and the converter's analog side from the 15 V rail. R98 (68 ohm) ahead of it drops about 4 V and takes that heat off the regulator. The radar section therefore only runs when the USB-C power input is live.
- **Switching it off:** remove R98 to cut power to the whole section. Remove JP6 to free the data pin so an external converter on the RADAR header (J8) can use it.
- **Signal levels (calculated, not measured):** a ball at half a metre should give about 0.2 mV at the module's output, which is about 20 mV at the converter, against a full scale of about 1 V. The amplifier and module noise together come to about 0.2 mV at the converter.
- **Strobe noise:** the flash switches about 13 A a few centimetres away. I estimate the pickup at the amplifier input at around a microvolt, well under the signal, but that is an estimate.

### JLCPCB part numbers

Added on 4 December 2026, after rev F was first issued. Each fitted part with a chosen JLCPCB number carries it in a hidden `LCSC` field in the schematic and in the LCSC column of `docs/bom.csv`.

- **Feeder loading fee:** JLCPCB charges about $3 for each part type that is not on its "Basic & Promotional Extended" list when the order is Economic assembly. Every number in the BOM except the three named below was found on that list on 4 December 2026. The promotional half of the list changes, so the BOM upload at order time is the final word.
- **On the list:** all the 0603, 0805 and 1206 resistors and capacitors except the 10 nF C0G, both SS34 diodes, the SMAJ16A (C41376405), the BZT52C11 (C19077409), both indicator LEDs, the LM393 (onsemi LM393DR2G, C7955), the LMV321IDBVR (C7972) and the 78M05 (C58069).
- **Numbered but ordinary extended parts:** the ZTS6117 microphone (C481300), the CH224K (C970725) and the USB4110-GF-A receptacle (C5143397, listed as hard to assemble).
- **Three changes made to get there:**
  - D3 is yellow (NCD0603Y2, C89811). No green 0603 LED is on the list. Yellow keeps the turn-on point where it was.
  - C30 is 10 nF C0G (was 4.7 nF) and R33 is 4.7k (was 10k). The flash cap stays near 47 us (calculated), and C30 now shares an order line with C34 and C76.
  - The 10 uF 1206 and 1 uF 0603 capacitors are the Basic X5R parts, rated 50 V. C76, C30 and C34 stay C0G.
- **Not on the list, and nothing on it can replace them:** the 1000 uF cans, the 10 nF C0G, the SFH 4715AS emitters, the resettable fuse, the USB-C receptacle, the camera connectors, the microphone, AOD4184A, the three 2512 resistor values, the trimmer, UCC27511A, 74LVC1G123, 74LVC1G10, 74LVC1G02, 74AHCT1G125, CH224K, MCP6022 and PCM1808. That is 20 part types, about $61 in feeder loading fees. The list has no single-gate logic, no 2512 or 1812 parts and no MOSFET in a TO-252.
- **Board:** only the value text of D3, R33 and C30 changed. Placement, tracks and silkscreen are the rev F board as first issued.

### Surface-mount and through-hole

Surface-mount, placed by the assembler: everything except the seven parts below. That includes the USB-C port, the PD controller, the two bank capacitors, both camera connectors and the four string links.

Through-hole, on the front: the two SuperMini sockets (J2, J3), the microphone, gate and radar pin headers (J6, J7, J8), and the microphone gain header (J9). They stay through-hole because they take plugging force. JLCPCB lists parts of these kinds for wave soldering, so they can be fitted as part of the same order instead of by hand. The seventh is the radar module (A1), which is marked not fitted and goes in by hand. Surface-mount versions exist if a fully surface-mount board is wanted.

The SuperMini itself needs its pin headers soldered on if it came without them.

### How the board was checked

- KiCad 7's design rule check reports 0 violations and 0 unconnected pads. One rule was relaxed to get there: the USB-C receptacle's two peg holes sit 0.19 mm from its own ground pads in GCT's land pattern, against the board's 0.25 mm hole rule. The allowance applies only between J1's own pads.
- Every pad on the board was compared with the schematic netlist. All pads are on the right nets, and every one of the 191 footprints carries its schematic symbol's identifier.
- Every ground via was checked to sit on the main body of the back-side plane after filling.
- No part other than the two sockets lies inside the SuperMini's outline.
- Part outlines were checked for overlaps and against the board edge.

### What was not checked

- The tracks apart from the strobe loop were placed by a script (`generator/route.py`), not by hand. They meet the rules, but nobody has looked at each one.
- The rule check ran in KiCad 7. Run Inspect > Design Rules Checker once in your own KiCad. Warnings that a footprint differs from the library are switched off in the project, because the footprints are embedded copies.
- "Update PCB from Schematic" has not been tried in KiCad 10. If it offers to replace footprints, cancel and choose to re-link by reference.
- Nothing mechanical has been checked against the cameras or an enclosure. The tallest parts are the SuperMini on its sockets (about 14 mm), and the bank capacitors (10.5 mm). The USB-C receptacle is about 3.3 mm tall.
- Twenty-nine reference labels (U11, C32, C41, C70, C71, C74, C76, C77, C79, C80, C95, C97, R20, R21, R30, R58, R72, R74, R76, R77, R79, R82, R83, R85, R86, R87, R88, R93, R100) are missing from the silkscreen for lack of room, most of them in the microphone block. All are on the fabrication layer.
- The silkscreen was checked by script and in rendered pictures only. How fine detail prints (the ball's dimples and the club face grooves on the small front artwork) depends on the board maker.

## Open items before ordering

1. **Emitter orientation at assembly.** Pad 1 (an outer pad) is the cathode. Pad 2 is the anode and covers the centre thermal pad and the other outer pad. The datasheet shows the two package marks on one edge of the part. That reading comes from the drawing only. Confirm it on a real part with a diode tester, and check the polarity in the assembler's placement preview.
2. **Camera trigger behaviour.** Not yet measured: the delay from trigger to exposure, the gap between exposures, and the STROBE voltage. Scope these on the bench before ordering, because they decide whether the firmware plan for the two cameras holds.
3. **PD controller wiring.** The CH224K pin numbers come from WCH's datasheet tables. The two resistor values around it (1 k to VDD, 10 k to the VBUS sense pin) come from the datasheet text; the reference drawing itself could not be read here. Compare block A with the datasheet figure before ordering.
4. **PD controller footprint.** The exposed pad is drawn 2.1 x 3.3 mm from memory of the standard ESSOP-10 pattern. Check it against WCH's package drawing. The pad is the chip's only ground, so it must solder.
5. **PD behaviour on the bench.** Not tested: what the controller does with a charger that has no 15 V level, and operation with D+ and D- left open (the board is PD only). Plug the first board into the charger you will use and check that D3 lights and TP1 reads about 14.7 V.
6. **Microphone on the bench.** Not tested: which gain step suits your room, and how the trigger behaves with real impacts. Start with the shunt on 22. The feedback capacitor C77 is a class 2 ceramic (X5R); if the trigger proves sensitive to knocks on the board at the 100 step, that capacitor is the first suspect. The header for an external microphone is still there as a fallback.
7. **Parts at the assembler.** See "JLCPCB part numbers" above for what has a number and what does not. Still to pick at order time: the SFH 4715AS emitter, AOD4184A, UCC27511A, the four single-gate logic parts, the TC33X-2-203E trimmer, the side-entry camera connector S4B-PH-SM4-TB, a 1000 uF 25 V can in the 10 x 10.5 mm size, the 2512 resistors, the 0.5 A resettable fuse, a 10 nF C0G capacitor in 0603 and the pin headers and sockets. Stock for these was not checked. The SN74LVC1G123DCUR looked scarce when last looked up.
8. **Radar module position.** RFbeam's drawing gives the pin row's position along the module's edge (pin 1 is 7.42 mm from the corner) but not its distance in from that edge. The footprint uses 1.27 mm, scaled from the drawing. Check it against the real module; it only affects where the outline is drawn and where the ground patch sits, not whether the pins fit.
9. **Radar on the bench.** Nothing in the radar section has been built or simulated. To check first: 5.0 V on the module's supply pin with R98 running warm but not hot, a clean 2.5 V at the amplifier outputs, and a tone on both channels when a hand moves in front of the module. The firmware to run the converter (master clock on GPIO2, I2S receive) is not written.
10. **Radar parts at the assembler.** The 78M05 (L78M05ABDT-TR, C58069) is a Basic part. The PCM1808PWR and the MCP6022 are not on the fee-free list, and their stock was not looked up. The MCP6002 (C7377) is fee-free and fits U12's footprint, but has about 2.5 times the noise and limits the amplifier to about 10 kHz, so it is not used.
11. **USB cable over the board.** The SuperMini's USB cable now crosses the bottom 30 mm of the board. Allow for that in the enclosure, and keep the cable from pressing on the radar module.
12. **Eye safety.** Do an IEC 62471 exposure calculation for the eight emitters at the flash pattern you use before running at full current.

## Regenerating the schematic and the board

These need KiCad 7 or later with its Python module (`pcbnew`) and `kicad-cli`. The silkscreen step also needs the Python packages `shapely` and `fonttools` and the Montserrat variable font; set its path at the top of `brand.py`. `design.py` reads the CH224K symbol from `GolfSim.kicad_sym` in the project folder. Run them from `generator/`.

```
python3 design.py out
kicad-cli sch export netlist --format kicadsexpr -o out/board.net out/timing-strobe-board.kicad_sch
python3 verify.py out
python3 bom.py out/board.net ../docs/bom.csv

python3 pcbgen.py out/board.net .. placed.kicad_pcb     # footprints, placement, strobe loop copper
python3 pcbcheck.py placed.kicad_pcb                    # overlaps and edge distances
python3 route.py placed.kicad_pcb routed.kicad_pcb      # remaining tracks and the ground plane, about 1 minute
python3 finish.py routed.kicad_pcb final.kicad_pcb      # silkscreen: artwork (brand.py), names, labels
python3 mock.py final.kicad_pcb ../docs/preview         # pictures of the finished board
python3 projset.py final.kicad_pro ../timing-strobe-board.kicad_pro
python3 drc.py final.kicad_pcb                          # KiCad design rule check
```

The router does not give the same tracks on every run. The board in this folder keeps the routing of rev F as first issued; when the part values changed on 4 December 2026, the three value fields were edited on that board instead of routing it again.

Placement lives in the tables at the top of `pcbgen.py`, in millimetres from the board's top-left corner. `route.py` works on a 0.1 mm grid, sends each ground pad to the back plane through a via, and rips up and re-routes nets that block each other. The same inputs always give the same board.
