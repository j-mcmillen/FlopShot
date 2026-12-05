# FlopShot timing and strobe board: design review of rev F

4 December 2026. Covers the schematic, BOM and PCB as they stand in this folder, and the system design document.

**Verdict: do not order rev F as it stands. Nothing found would stop the board working, but two parts cannot be bought as specified and about a dozen changes are worth making first. Make them as rev G.**

- No pin-number, pad-numbering or polarity error was found on any part that could be checked against a datasheet. That includes the SuperMini sockets, the K-LC2 and the microphone.
- The hand-drawn strobe loop is sound: widths, vias and an unbroken ground plane under it.
- The ESP32-C3 can do what the board assumes, on the pins chosen.
- The findings are about buying parts, safety margins during firmware development, autorouter quality outside the strobe loop, and access for bring-up.

## How the review was done

Six independent reviewers each took one slice: pinouts and footprints, the power and strobe circuit, the analog and controller side, the PCB copper, the BOM and manufacturing, and bring-up and development. Each worked from the project files and manufacturers' datasheets. The lead reviewer then re-checked the significant findings against the netlist, the board file, datasheets and JLCPCB's own parts search.

Each finding below says how far it was checked:

- **Confirmed**: re-checked by the lead reviewer.
- **Reviewer-verified**: the reviewer showed a datasheet reference, a measurement from the board file or a calculation, and it was not re-checked.
- **Suspected**: plausible but needs a measurement or a document nobody could open.

Coordinates are in mm from the board's top-left corner.

## A. Change before ordering

### A1. The PD controller (CH224K) is out of stock at JLCPCB and is being superseded

- **Evidence (confirmed, JLCPCB parts search, 4 Dec 2026):** CH224K (C970725) shows 0 in stock with a 13 day lead time. CH224A (C42459160) shows 13,641 in stock.
- **Evidence (confirmed, WCH CH224 datasheet V2):** the CH224K section says "It is recommended to upgrade to CH224A chip". The CH224A is described as pin-compatible with the CH224K, replacing peripheral components without changing the PCB.
- **Change:** fit CH224A. Per WCH section 7.2.1, both series resistors become 0 ohm: R5 (1k, 1206) and R6 (10k, 0603). R7 stays 56k, which still selects 15 V. Pin 1 becomes the supply pin, rated 32 V, so C9 then sits on VBUS; its 50 V rating covers that.
- **Still to check by eye:** WCH's figure for the swap (which resistor is which), and that the CH224A is in resistor mode with CFG2 and CFG3 left open. The datasheet says those two pins have internal pull-ups and double as an I2C port.
- **Unknown:** what a CH224A requests with CFG1 open. The CH224K requests 20 V (see A6).

### A2. The emitters cannot be bought from JLCPCB stock, and the look-alike part must not be used

- **Evidence (confirmed):** SFH 4715AS A01 is C2900408. JLCPCB shows 4 in stock at $4.64. The board needs 8.
- **Evidence (reviewer-verified):** Digi-Key lists several thousand. The plain SFH 4715AS (C2880156) is rated 3 A surge; the A01 is rated 5 A (confirmed in the A01 datasheet v1.5: 5 A, tp up to 3 ms, duty up to 0.004). The board runs about 3 A per string.
- **Change:** put C2900408 and "A01 only, no substitute" on the BOM line. Use JLCPCB's global sourcing or consigned parts, and ask for the emitters to be baked (moisture level 2).
- **Fallback:** hand-fitting needs paste and a hot plate. An iron cannot reach the centre pad.

### A3. The +15 V track runs under the USB-C receptacle's body

- **Evidence (confirmed in the board file):** a 0.5 mm +15V track at x = 5.2 runs from y = 23.4 to 36.7, between the receptacle's grounded shell tabs at (2.85 and 6.78, 24.89 and 35.11). Only solder mask separates the rail from the steel shell.
- **Risk:** low probability. A short would sit behind the fuse and could only be repaired by removing the receptacle.
- **Change:** route the feed east of U10 and add a no-track area under J1.

### A4. About 130 vias sit at the edge of the pad they serve

- **Evidence (confirmed in the board file):** 129 of 391 vias have their hole within 0.16 mm of the surface-mount pad on the same net; 68 are within 0.10 mm. Examples: U11 pin 4 (0.06 mm), U13 pin 10 (0.075 mm), U2 pins 1, 4 and 5, U5 pin 4, U1 pin 4, and microphone pad 2 with a via under the microphone body.
- **Risk:** the mask web is too thin to cover the hole reliably, and the hole can draw solder from the joint. The worst cases are the 0.5 mm pitch one-shots, which are the safety limiter.
- **Change:** lengthen the router's stubs so the via ring clears the pad by 0.3 mm (0.4 mm at fine-pitch parts and the microphone), then route again.

### A5. The gate drive is not AC-coupled, although the system document says it is

- **Evidence (confirmed in the netlist):** net GATE_LOGIC joins U4 pin 4 directly to U1 pin 6, with R34, TP10 and U5 pin 1. There is no series capacitor.
- **What is covered:** a flash pin stuck high. U2 is edge-triggered, so that gives one 47 us flash and nothing more.
- **What is not covered:** U4 stuck high, a probe slip from TP10 to 3.3 V, or R33 open, C30 shorted or U2 stuck with the pin held high. Each gives continuous light, and the last group is invisible in normal use.
- **What still limits it:** R2 and R3 hold the total to about 0.26 A, about 66 mA per emitter. The emitters survive.
- **Change (reviewer-verified values):** 22 nF in series between U4 pin 4 and U1 pin 6, with R34 changed to 10k. The driver input still sits at 2.6 V at the end of a 52 us flash, and the gate turns off about 0.25 ms after a stuck input. The UCC27511A input accepts the negative swing (rated to -5 V). Fit a 0 ohm link until it has been tried on the bench.
- **Not removed by this:** a failed driver or a shorted MOSFET. Use the 0.26 A continuous case in the eye-safety calculation.

### A6. A missing R7 puts 20 V on parts rated for 20 V

- **Evidence (confirmed, CH224K datasheet):** with CFG1 open "20V may be requested".
- **Consequence (reviewer-verified):** the rail is about 19.6 V. U1 is at its 20 V absolute maximum, the MOSFET gate is at its 20 V limit, the strings run at about 5 A, and D3 lights normally so nothing shows. The TVS clamps at 26 V, so it does not protect U1.
- **Change:** feed U1's supply (with C20 and C21) through about 470 ohm with a 12 V zener to ground. A 12 V gate drive costs nothing; the MOSFET is specified at 10 V. Add a test point on +15V and the bring-up rule "measure the rail before fitting the controller".

### A7. No way to disable the strobe in hardware

- **Evidence (confirmed in the netlist):** net ARM is J2 pin 6, R32, R36, TP11, U2 pin 3 and U3 pin 3. There is no jumper and no series resistor at the controller pin. The bank charges whenever the radar is powered.
- **Consequence:** all radar and camera firmware work is done with a charged bank and one GPIO between a bug and a full-current invisible flash.
- **Change:** 1k in series with J2 pin 6 and a 2-pin header from ARM to ground marked SAFE. Shunt fitted means strobe off and D5 dark.
- **Related (reviewer-verified):** the 100k pull-downs on FLASH_CMD, ARM and FSIN_CMD (R31, R32, R50) lose to the ESP32's 45k internal pull-up, giving 2.28 V, which reads as high. Change them to 10k.

### A8. CH224K: D+ and D- should be shorted together at the chip

- **Evidence (confirmed, CH224K datasheet section 5.5):** for PD-only use the DP pin "is required to be shorted to the DM". The board leaves U10 pins 4 and 5 separately open.
- **Change:** add a 0 ohm link position between the two pins. Fit it for a CH224K. The CH224A datasheet gives no PD-only guidance for these pins, so leave the choice open for that part.

### A9. Firmware cannot see anything about the strobe or the supply

- **Evidence (reviewer-verified from the netlist):** all 11 usable pins are assigned. Only GPIO8 and GPIO9 are free, both are boot-strapping pins, and neither leaves the socket. The current sense, the limiter outputs, the bank voltage and the PD power-good pin reach no controller pin.
- **Consequence:** firmware cannot tell that 15 V arrived, that the charger gave 9 or 12 V, that a commanded flash was blocked by the hold-off, or that the limiter still works. There is no pin for a scope trigger.
- **Change:**
  - A divider from VBANK (100k and 15k, 100 nF) to GPIO0 through a 3-pin jumper. GPIO0 is the optical gate input, which version 1 does not use.
  - GPIO8 and GPIO9 to a 4-pin header with 3.3 V and ground and pull-up positions. I2C idles high, which is what both pins need at reset.
  - Pads or a small header for the limiter's NX and HOLD signals.

### A10. Test points are hard to use, and the radar section has none

- **Evidence (reviewer-verified from the board file):** all 16 test points are flat 1.5 mm pads. The only ground pads are TP5 (87.5, 44.5) and TP6 (20.0, 49.0), so the nearest ground is 9 to 31 mm away for all but one. There is no test point below y = 70, and none on +15V, VBUS, the radar 5 V, the radar outputs after the amplifier, the 12 MHz clock, or camera B's trigger.
- **Also:** the radar amplifier (x 43 to 58, y 78 to 90) lies under the SuperMini's USB plug, so it cannot be probed while the controller is connected.
- **Change:** loop test points with a ground loop beside each group (gate, switch node, current sense, limiter, bank). New points for the nets listed above, outside the USB plug's footprint. Take the current sense from the inner edges of R23's pads to a 2-pin point; as built, expect about 1 V edge spikes on a 130 mV signal.

### A11. No timing output for the planned behind-the-ball radar unit

- **Evidence (confirmed):** the only off-board timing signals are the camera triggers. J7 lets a second unit send a trigger in; nothing goes out.
- **Change:** one buffer from GATE_LOGIC with 470 ohm in series to a locking 4-pin connector: ground, SYNC_OUT, TRIG_IN, and 5 V through an unfitted link. GATE_LOGIC is the real flash, costs no GPIO, and the idle flashes give the second unit a continuous time reference.

### A12. Camera interface

- **Connector (confirmed from the camera listing photos):** each camera has two 2-pin connectors. STROBE: plus is the sensor's strobe pin, minus is ground. FSIN: plus is the trigger input, 3.3 to 5 V, minus is ground. So no straight 4-wire cable exists. The board's order (1 FSIN, 2 ground, 3 STROBE, 4 ground) suits a harness from one 4-pin PH housing to two 2-pin plugs. The harness has to be made.
- **Trigger level (reviewer-verified circuit, suspected hazard):** FSIN is driven at 5 V through 100 ohm with no option. With the controller powered and a camera unpowered, that can push about 44 mA into the camera's input.
- **Routing (reviewer-verified, effect suspected):** the trigger branch to camera B's buffer runs 7.2 mm at 0.425 mm beside the 13 A switch-node bus, around (57 to 64, 40.3). The estimate is 0.4 to 0.5 V induced against a 0.8 V logic threshold, which risks a false trigger edge on camera B at each flash.
- **Change:** R51 and R52 to 1k. Unfitted resistor positions from each FSIN line to ground (to set 3.3 V or 1.8 V) and from each STROBE line to 3.3 V (in case the output is open-drain). Route the camera B branch at y = 47 or lower. Add a test point on FSIN_B and print the pinout beside J4 and J5.

### A13. Seven BOM lines give only a value

Left generic, four of these change how the board behaves. The proposed numbers were opened on JLCPCB's pages by the BOM reviewer and show as available for Economic assembly; they were not re-checked.

| Parts | Why it matters | Specify | Proposed JLCPCB number |
|---|---|---|---|
| C3, C4, 1000 uF 25 V | ESR sets the flash current: about 7 % sag with a 60 milliohm can, 15 to 25 % with a generic one | 10 x 10.5 mm, 105 C, ESR 80 milliohm or less, ripple 0.8 A or more | C401766 (Panasonic EEEFT1E102UP) |
| C30, C34, C76, 10 nF | An X7R part moves the 47 us safety limit, and is what ZillTek forbids at C76 | C0G, 5 %, 50 V, 0603 | C2894187 (Walsin) or C45616352 (Yageo) |
| R2, R3, R98, 68 ohm | Most 2512 parts are 1 W; R2 and R3 run at 1.2 W each with the switch stuck on | 2512, 2 W | C7468384 or C876271 |
| R10 to R13, 2.4 ohm | Must not be wirewound | 2512 thick film or metal strip | C49196886 |
| R23, 10 milliohm | Thick-film parts have several nH against a 130 mV signal | 2512 metal strip, 1 % | C2903468 or C375691 |
| F1, 0.5 A hold | 1812 fuses are sold from 6 V upward | 1812, 30 V | C883141 or C151168 |
| Sockets and headers | Socket height sets the module height | 2.54 mm straight | C27438, C49257, C492405 |

Numbers for the parts that already have a manufacturer part number: Q1 C99124, U1 C2676982, U2 and U5 C352969 (second source Nexperia 74LVC1G123DC, C77273), U3 C403721, U4 C16360, U6 and U7 C7484, U12 C57639, U13 C55513, RV1 C720648, J4 and J5 C265102.

All 33 numbers already in the BOM were confirmed by the BOM reviewer to be the parts the BOM names.

### A14. Routing outside the strobe loop

All measured from the board file by the layout reviewer. The first and sixth items were confirmed.

- **The back is not a clean ground plane.** It carries 375 mm of track on 30 nets, all below y = 42, with slots up to 28 mm. Five hops sit under the converter and seven under the microphone amplifier. Move the three long power runs to the front and keep the router off the back under U11, U12, U13 and MK1.
- **The radar bit clock runs through the microphone amplifier,** 0.265 mm from U11's inverting input, because the I2S nets are chained through header J8. Take them to J8 from the south or east. Estimated effect is a few mV against a 66 mV threshold.
- **The converter's data output runs 18.7 mm at 0.45 mm beside its own right-channel input,** and the 12 MHz clock passes under the converter 0.44 mm from its reference pin.
- **R100, the clock's series resistor, is at the far end** of a 54 mm track. It belongs beside J3 pin 6.
- **RAD_I has 4 vias and crosses the data line twice;** RAD_Q is clean. Route both the same way.
- **The +5V track on the back** runs 0.30 mm below seven header pads (J8 pins 2 to 6, J7 pins 1 and 2), two of them 3.3 V. These pads are hand-soldered from the back. Move it 1 mm away.
- **Decoupling for U3, U5 and U8** is 10 to 14 mm away by track. Connect C32 and C35 directly.
- **Mounting holes:** ground copper comes within 0.25 mm of the hole wall, so a screw head sits on mask over copper. Make the holes plated ground pads or pull the pours back to 3.5 mm radius.
- **Tooling holes:** JLCPCB requires them for Economic assembly and will place its own if none exist. The board is ground fill throughout, so add three 1.152 mm unplated holes where they suit the board.

### A15. Release state

- **Revision:** part values changed on 4 December after rev F was first issued, and the silkscreen still says REV F. Call the next issue rev G and fill in the PCB title block, which is empty.
- **Fabrication files:** there are no Gerbers, drill file or placement file. `bom.csv` is not in JLCPCB's layout: references are space-separated, unfitted parts are included, and the same number appears on several lines.
- **Placement preview:** check every polarised part in JLCPCB's preview before paying: the emitters, both cans, the diodes, both TO-252 parts, every SOT-23, the USB-C receptacle, the camera connectors and the microphone. Take the paid placement confirmation step.

## B. Worth doing while the files are open

- **Emitter strings:** order the first boards with JP2 to JP4 not fitted, so the first flash goes into one string. Add a 2-pin LOAD header across VBANK and the switch node for a dummy resistor.
- **Flash indicator:** nothing visible shows that the invisible strobe is firing. Add a pulse-stretched LED from the HOLD signal, and print ARMED beside D5, which today is labelled only "D5".
- **R2 and R3:** a shorted bank capacitor puts 3.2 W in each 2 W part and the fuse does not trip. Use 3 W parts or four resistors.
- **Microphone link JP5:** fit 2.2k in place of the 0 ohm link. A module on J6 then takes over without desoldering. As built, both outputs fight.
- **Development links:** make JP6 a 2-pin header. Add a PD voltage select that defaults safe.
- **Radar supply filter:** the filter ahead of the radar regulator has a corner near 230 to 390 Hz, and the K-LC2 rejects supply noise by only 25 dB. Add 100 uF beside C99.
- **Radar input capacitors (suspected):** C81, C85, C83 and C87 are ceramics that can act as microphones, at the point of highest gain, and the impact sound arrives while the ball is in the beam. Bench-test by tapping the board. If it shows, use 100 nF C0G with R88 and R92 at 100k, and tantalum or polymer for the 10 uF parts.
- **Radar amplifier position:** move it from under the USB cable to beside the K-LC2's pins, and add slots for a cable tie.
- **Microphone surround:** parts sit 1.5 mm from the sound port and a header pin 4 mm away, so there is no land for a gasket. Move the microphone to clear board with a 6 mm part-free ring.
- **USB-C receptacle:** it is held by solder only, on a unit that sits on the floor. Use the version with through-hole stakes or clamp the cable in the enclosure.
- **Small items:** pads for GPIO9 and ground at the board edge (the BOOT button is unreachable in the enclosure); C1 at 4.7 uF to bring the capacitance on VBUS under the 10 uF PD limit; an unfitted divider at the K-LC2's VCO pin so two radars can be offset in frequency; a STEP export for the enclosure; a written pin map.

## C. For firmware and bring-up, with no board change

### Timing target

- **The 1 ms impact-to-first-flash target cannot be met with the onboard microphone.** Sound takes 1.46 ms to cover 50 cm. The electronics add 30 to 60 us and firmware 10 to 100 us.
- **Result:** the first flash lands 1.5 to 1.75 ms after impact, with a 190 mph ball 13 to 14.5 cm downrange instead of 8 cm. Four images still fall inside the view, so the design works.
- **To do:** restate the target, and have firmware subtract the sound travel time when it timestamps impact. A microphone at the tee on J6, the optical gate or the radar would remove the delay.

### Firmware rules that follow from the hardware

- Raise ARM only while the flash pin is low. A rising ARM with the flash pin high fires one full flash.
- Leave at least 400 us from the end of one flash to the start of the next. A command inside the hold-off is dropped or cut short.
- Put the console on USB only. The UART pins are the I2S pins.
- Act on the first microphone edge, then ignore the pin for the rest of the shot. The comparator has no hysteresis.
- Do not burn any eFuses.

### Radar converter

- The ESP32-C3 can output exactly 12.288 MHz on GPIO2 as I2S master receiver: 160 MHz divided by 13 + 1/48. No audio PLL is needed.
- Use 32-bit slots, so the bit clock is the master clock divided by 4.
- Enable the channel straight after initialising it. The converter needs its bit and word clocks within 93 ms of the master clock starting.
- Data is valid 187 ms after the clock starts. Subtract the converter's 363 us filter delay from radar timestamps.
- Restart the clocks whenever the radar supply may have changed. The converter's digital supply comes from the controller and its analog supply from the PD input.
- On the first board, check that flashing over USB works with JP6 fitted. The converter holds the UART receive pin low through reset.

### What to expect on the bench

- **Flash current:** about 3.05 A per string, with corners from 2.3 to 3.9 A, not 3.3 A. It sags 3 to 12 % across an 8-flash burst.
- **Bank voltage:** TP1 reads about 14.5 V.
- **Wrong charger voltage:** at 9 V or 12 V the strobe still flashes, at about 1.0 A and 2.1 A per string, with D3 off. "D3 off" does not mean "cannot flash".
- **Microphone gain:** start with no shunt on J9. That gives a trigger range of 101 to 122 dB peak, and a driver at 50 cm is above all of it. The 100 step triggers on speech.
- **Radar level:** the README's signal estimate is about 4 times optimistic. The ball is still well above the noise.

### Bring-up order

1. Unpowered: check 56k from the PD configuration pin to ground and 10k from the gate to ground.
2. Logic alone: 3.3 V and 5 V into J8 with no controller and no PD. Check the limiter with a signal generator: one pulse of 47 to 52 us for a held-high input, and gaps of at least 300 us.
3. Controller in, PD out: repeat the limiter test from firmware.
4. Strobe at low voltage: the CH224K does not switch the power path, so a bench supply on a USB-C pigtail gives 0 to 15 V with a current limit. Start at 5 V and raise it with one string fitted.
5. PD charger with a PD meter in line: expect 15.0 V, D3 lit, and one string at about 3 A.
6. Fit the remaining strings, then the K-LC2, then the cameras. Measure the camera's trigger and strobe levels before connecting them.

### Eye safety, first estimate only

- **Method (reviewer estimate, not a formal assessment):** scaled from OSRAM's worked example for this emitter, in which five emitters at 1 A continuous give 97.5 W/m2 at 200 mm against a 100 W/m2 limit.
- **Hardware worst case:** about 10 W/m2 at 200 mm. The limit is reached at about 65 mm.
- **Normal use:** about 0.06 W/m2 at 200 mm.
- **What sets the bound:** R2 and R3, not the limiter. Redo the estimate if they are lowered or lenses are added.

### To buy that is not on the BOM

- **Controller:** the plain 16-pin ESP32-C3 SuperMini. Check the chip marking shows built-in flash; some ship without it. Hold it parts-up with USB toward you: the left row should read 5V, G, 3.3, 4, 3, 2, 1, 0 going away from you.
- **Charger:** one that lists 15 V on its label. Chargers of 30 W and up normally do; 18 to 25 W phone chargers normally list only 5 V and 9 V. Use a C-to-C cable.
- **Also:** a USB PD meter, PH housings and contacts for the camera harness, jumper shunts, M3 standoffs, and the K-LC2.

## D. Checked and found sound

- **Pinouts:** every IC, diode, LED, the MOSFET, the regulator, the USB-C receptacle, the microphone, the K-LC2 and the SuperMini sockets. An independent footprint of the SuperMini agrees with the board on row side, pin order and 15.24 mm row spacing.
- **Limiter logic:** no input pattern gives a flash longer than one cap period or a gap shorter than one hold-off, including retriggering. The 4.7k and 10 nF pair gives 47 to 52 us by TI's table.
- **Reset behaviour:** nothing fires at reset, in the bootloader, while flashing, or with the controller unplugged or unpowered. No rail sequence produces a flash.
- **Abuse case:** continuous flashing at the limiter's maximum rate is self-limiting. The bank settles near 6.9 V and average emitter current cannot exceed about 66 mA.
- **MOSFET and gate drive:** switching takes under 1 % of a 5 us flash, the freewheel diode is a correct path, and the estimated turn-off peak is about 25 V on a 40 V part.
- **Strobe copper:** 2.5 mm buses, 1.5 mm string tracks, three vias at the sense resistor, unbroken plane for y under 41, no reliance on thermal spokes.
- **Microphone chain:** the three gains (5.2, 23, 105), the corner frequencies, the comparator window and its input range.
- **Radar chain:** gain 101, stability, swing, drive into the converter, and the 5 V supply's headroom (8.8 V at the regulator's input at worst-case load).
- **Controller:** strapping pins handled correctly; the flash train fits one RMT channel; RMT, I2S and USB can run together.
- **Manufacturing:** the board meets JLCPCB's Economic assembly limits on every published figure. The VSSOP-8 footprint is the right package for the one-shots. Capacitor voltage ratings clear every rail.

## E. Not verified

- **Emitter pad drawing:** nobody could read the pad drawing in the SFH 4715AS A01 datasheet, so the emitter footprint's anode and cathode pads remain an open item. Settle it in the placement preview and with a diode test on the first board.
- **Camera:** Innomaker's hardware manual blocks automated access. The strobe output's voltage and type, and the trigger input's circuit, are unknown.
- **CH224K exposed pad size** and the CH224A swap figure.
- **JLCPCB stock** for parts other than the five looked up in A1, A2 and section F. The BOM reviewer's counts came from LCSC and were wrong for JLCPCB in three of five cases, so check each part at upload.
- **Capacitor DC bias** for the chosen Samsung parts. Typical parts of this kind lose about half their value at 15 V, so C5 to C8 give about 20 uF, not 40 uF.
- **Pulse rating charts** for the 2512 resistors and the emitters. Tables could be read; curves could not.
- **All coupling and pickup figures** are hand estimates.
- **The proposed part numbers in A13** were not re-checked by the lead reviewer.
- **Nothing has been built,** and the project has still not been opened in KiCad 10.

## F. Corrections to existing documents

### README.md

| README says | Correct |
|---|---|
| "The back carries no parts, only the ground plane" and "One back-side track" | The back carries 375 mm of track on 30 nets |
| Microphone: "every amplifier track is on the front with no vias" | Three amplifier nets have two vias each and a back-side hop |
| K-LC2: "no tracks run under it on the front" | True under the cover; both radar outputs run inside the module outline |
| U2 limits a flash to 47 us "(10 k x 4.7 nF)" | The fitted parts are 4.7k and 10 nF; the result is the same |
| From a 5 V charger nothing flashes | True at 5 V only; at 9 V and 12 V the strobe flashes with D3 off |
| TP1 reads about 14.7 V | About 14.5 V |
| Microphone trigger ranges 98 to 119, 85 to 106, 72 to 93 dB | Those are for a steady tone; add 3 dB for a peak. Start with no shunt, not the 22 step |
| Radar: about 0.2 mV at the module's output | Nearer 0.06 mV by the datasheet's sensitivity figure |
| (not mentioned) | D5 is the ARM indicator |

The first three are wrong for rev F as delivered; they described an earlier revision and were not updated when the board was re-routed.

### Stock figures reported during the review

JLCPCB's own search on 4 December 2026 showed the USB-C receptacle (C5143397) at 2,710 and the 10 uF 1206 capacitor (C13585) at 3.4 million. Neither is a concern.

### System design document

| Document says | Board |
|---|---|
| Gate drive is AC-coupled | No capacitor in the path (A5) |
| GPIO2 not connected; 10 of 13 pins used | GPIO2 is the converter clock; 11 pins used |
| GPIO8's onboard LED is the armed indicator | D5 on the ARM net; GPIO8 is unconnected |
| 12 V supply, 22 ohm charge resistor, 0.5 A average | USB-C PD at 15 V, 34 ohm, about 0.26 A |
| A fuse limits average emitter current | The fuse never trips on a strobe fault; R2 and R3 are the limit |
| Under 1 ms from impact to first flash | 1.5 to 1.75 ms (section C) |
| Copper kept clear under the antenna | Ground on both layers there |
| 2-pin PH leads for the camera | 4-pin PH headers on the board, 2-pin on the camera |

### Pin map as built

| Pin | Function | On the board |
|---|---|---|
| GPIO0 | Optical gate input | 10k pull-up |
| GPIO1 | I2S word clock | |
| GPIO2 | Converter master clock out | 10k pull-up |
| GPIO3 | Microphone trigger, active low | 4.7k pull-up |
| GPIO4 | Flash | 100k pull-down |
| GPIO5 | Camera trigger, both cameras | 100k pull-down, 5 V buffers |
| GPIO6 | Camera A strobe, high while the shutter is open | 4.7k pull-up |
| GPIO7 | Camera B strobe, high while the shutter is open | 4.7k pull-up |
| GPIO8, GPIO9 | Not connected | |
| GPIO10 | ARM | 100k pull-down, LED D5 |
| GPIO20 | I2S data in | |
| GPIO21 | I2S bit clock | |

## Sources

- WCH CH224 datasheet V2 (CH224A and CH224K): https://datasheet.lcsc.com/datasheet/pdf/f56dde934d16c45798d3e354825a31c3.pdf
- WCH CH224K datasheet, English copy (DP/DM and CFG1 rules): https://uelectronics.com/wp-content/uploads/2025/04/ch224k-Datasheet.pdf
- TI SN74LVC1G123: https://www.ti.com/lit/ds/symlink/sn74lvc1g123.pdf
- TI UCC27511A: https://www.ti.com/lit/ds/symlink/ucc27511a.pdf
- TI PCM1808: https://www.ti.com/lit/ds/symlink/pcm1808.pdf
- ams-OSRAM SFH 4715AS A01: https://look.ams-osram.com/m/17f34037dffb9adb/original/SFH-4715AS-A01.pdf
- Espressif ESP32-C3 datasheet: https://documentation.espressif.com/esp32-c3_datasheet_en.pdf
- Espressif ESP-IDF I2S driver: https://docs.espressif.com/projects/esp-idf/en/stable/esp32c3/api-reference/peripherals/i2s.html
- JLCPCB assembly capabilities: https://jlcpcb.com/capabilities/pcb-assembly-capabilities
- JLCPCB tooling holes: https://jlcpcb.com/help/article/How-to-add-tooling-holes-for-PCB-assembly-order
- JLCPCB parts search (stock figures, 4 Dec 2026): https://jlcpcb.com/parts
- RFbeam K-LC2 and ZillTek ZTS6117 datasheets, and the camera listing photos: supplied by the owner
