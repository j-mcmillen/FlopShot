# FlopShot timing and strobe board: assembly guide for revision O

Applies to: timing and strobe board, revision O (design of 17 December 2026, corrected on 18 December 2026 after the
review of pull request #315).

## 1. About this document

This guide tells a person with little experience of surface-mount soldering how to assemble the
timing and strobe board, revision O, by hand. It tells the tools, the sequence of assembly, the
checks before power and the first power-up.

The text obeys the writing rules of ASD-STE100, Simplified Technical English. An STE checker tool did
not examine the text.

## 2. Status

- **Revision O is a design. No board of revision O exists. No person did the procedures in this
  guide.** The values that show "(calculated)" come from datasheets and from arithmetic.
- Revision N is the revision that the owner ordered (JLCPCB, with assembly). Do not use this guide for
  revision N. For revision N, use section 9 and section 10 of [the hardware design](hardware-design.md).
- [The bill of materials](bom.md) gives the parts. The file `fab/rev-O/kit-parts-list.csv` in the
  KiCad project folder gives the LCSC part number, the quantity and the unit price of each part.

## 3. Safety

**WARNING: THE EMITTERS GIVE INFRARED RADIATION THAT YOU CANNOT SEE. DO NOT LOOK AT THE EMITTERS WHEN
THE BOARD HAS POWER. LOOK AT THEM ONLY THROUGH A CAMERA. PUT A COVER ON THE EMITTERS DURING THE
PROCEDURES OF SECTION 9.**

**WARNING: THE HOT PLATE AND THE SOLDER ARE HOT ENOUGH TO CAUSE BURNS. USE THE HOT PLATE ON A SURFACE
THAT CANNOT BURN. LET THE BOARD BECOME COOL ON THE HOT PLATE OR ON A METAL SURFACE. DO NOT TOUCH IT.**

**CAUTION: SOLDER PASTE AND FLUX FUMES ARE DANGEROUS TO BREATHE. WORK IN AN AREA WITH A FLOW OF AIR.
WASH YOUR HANDS AFTER YOU USE SOLDER PASTE. LEADED PASTE CONTAINS LEAD: DO NOT EAT OR DRINK AT THE BENCH.**

- Read [the safety document](../../docs/safety.md) before the first power-up.
- Keep the shunt on the SAFE header (J10 pins 1-2) until section 9.4 tells you to move it.

## 4. Tools and materials

| Item | Use | Note |
| --- | --- | --- |
| Hot plate, 200 x 200 mm or larger, with temperature control | Reflow of all surface-mount parts in one pass | The board is 150 x 100 mm. The owner's limit for the board is 190 x 190 mm, so a 200 x 200 mm plate is sufficient for every board of this design. |
| Hot-air tool (optional) | Correction of one part, removal of an emitter | |
| Stencil for the front side (stainless steel, from the board maker) | Solder paste on the pads | Order it with the bare board. It uses the front paste layer (`F_Paste`). Three round copper marks (FID1 to FID3) help to align it. |
| Solder paste, type 4: **leaded (Sn63Pb37) or low-temperature (Sn42Bi58)** | | See section 6.3. Lead-free SAC305 paste is not recommended: its usual peak temperature is at the limit of the emitters. |
| Soldering iron with a fine chisel tip, 0.8 to 1.6 mm, temperature control | Through-hole parts, corrections | |
| Solder wire, 0.5 to 0.8 mm, with flux core | Through-hole parts | |
| Fine tweezers (curved) | Put the parts on the paste | |
| Magnifier or a microscope, 5x to 10x | Inspection of the joints | |
| Flux pen and solder wick (desoldering braid) | Removal of solder bridges | |
| Kapton tape | Holds the stencil; covers stencil openings of optional parts that you do not install | |
| Multimeter | Checks before power | |
| Laboratory power supply with a current limit | First power (section 9.1) | |
| Logic analyser (or an oscilloscope) | Flash limiter check (section 9.4) | A low-cost 8-channel USB logic analyser is sufficient. |
| Telephone with a camera | Polarity check of the emitters (section 8.3) | A telephone camera shows infrared radiation as a dim light. |
| JST PH crimp tool, or cables with crimped contacts | Camera cables (JST PH housings PHR-4) | The kit has housings and contacts. Cables with crimped contacts are an alternative to the tool. |
| Isopropyl alcohol and a brush | Removal of flux residue | |

## 5. Before you start

1. Count the parts against the kit parts list. Put the parts of each value in a separate box with a
   label. Many 0805 resistors and capacitors have no marks. Do not mix them.
2. Find the optional sections that you do not need. The board shows each optional section with a
   dashed line and the word OPTIONAL. Section 7 tells you which parts are in each section. You can
   leave all the parts of an optional section out. **R59, R60, R65 and R66 are not optional: always install them.**
   The clock, data and I2C resistors of the radar ports at the controller pins (R40, R43, R44, R100, R45 to R48,
   R61, R62) are outside the dashed boxes. They are optional with their radar port (section 7).
3. Read the reference and the value beside each part on the board (for example "R33 4.53k"). Where only
   the reference is shown, use the parts list. Where a reference is far from its part, a thin line joins
   it to the part. The test points show their number and, where there was space, the signal name (for
   example "TP3 SW"). The file `fab/rev-O/placement-smd-front.csv` gives the position of each surface-mount
   part, in millimetres from the upper-left corner of the board (y down).
   In this guide, "top", "bottom", "left" and "right" are for the board with the text "THIS EDGE UP" at the
   top (the emitters at the top). This is also the position of the board on the camera bar.
4. Find these polarity marks:
   - Emitters D10 to D21: a short white line on the cathode side of each footprint (the lower pad, with
     the text "THIS EDGE UP" at the top).
   - LEDs D3, D5, D8 and the diodes D1, D2, D4, D6, D7: the bar of the print is on the cathode side.
     The cathode of each LED has a green mark or a line on the part.
   - ICs U1 to U4, U9 to U11, U15: pin 1 has a dot or a notch on the part and a dot or an arrow on the board.
   - Bank capacitors C3 and C4: the long lead (+) goes into the square pad. The "+" on the board is
     on the side of the emitters.
   - Microphone MK1: the square pad is the minus pin. Find the minus pin with the multimeter: it has a
     connection (0 ohm) to the metal case of the capsule.

## 6. Surface-mount parts (paste and hot plate)

### 6.1 Paste

1. Clean the bare board with isopropyl alcohol.
2. Put the board on a flat surface. Put two spare boards or strips of the same thickness against
   its edges, so that the stencil stays flat.
3. If you leave an optional section out, put Kapton tape on the stencil openings of its surface-mount
   parts (or remove the paste from these pads with a cotton bud after step 5). Paste on an empty pad
   becomes a ball of solder that can move and cause a short circuit.
4. Align the stencil with the pads and with the three marks FID1 to FID3. Hold it with Kapton tape.
5. Put a line of paste above the openings. Pull it across the openings in one movement with a
   metal or plastic card at approximately 45 degrees.
6. Lift the stencil straight up. Look at the pads with the magnifier. Each pad must have a clean,
   flat layer of paste. If not, clean the board and do the steps again.

### 6.2 Put the parts on the paste

Put the parts in this sequence: small and low parts first, then tall parts. Work from one side of
the board to the other, so that your hand does not touch parts that are already on the paste.

1. ICs: U2 (SOIC-16), U9 (SOIC-8), U10 (ESSOP-10, the PD controller, with its pad under the body),
   U1, U3, U4, U11, U15 (SOT-23). Make sure of pin 1.
2. Resistors and capacitors (0805, 1206), including those of the radar ports if you install them:
   R40, R43, R44, R100 (port 1), R45 to R48 (port 2), R61, R62 (I2C), and always R65 and R66.
3. Resettable fuses F1 to F7 (F2 to F7 only with the radar ports).
4. Diodes D1, D2, D4, D6, D7 and the LEDs D3, D5, D8.
5. The power parts: Q1 (TO-252), R2, R3, R10 to R15, R23, and R63, R64 (radar ports) (2512).
6. The USB-C receptacle J1. All its pads are surface-mount (GCT drawing USB4135, revision A2: no pegs and no
   holes). Align its six contacts with the six small pads.
7. The emitters D10 to D21 last (section 6.3).

### 6.3 The emitters

- The emitters (JNJ 3838) allow **245 C for 10 seconds at most, and one reflow only** (JNJ datasheet).
- Use leaded paste (Sn63Pb37, melts at 183 C, peak approximately 215 C to 225 C) or low-temperature paste
  (Sn42Bi58, melts at 138 C, peak approximately 170 C to 180 C). Lead-free SAC305 paste melts at
  approximately 217 C and needs a peak of approximately 235 C to 245 C: that is at the limit of the emitters.
  If you must use it, measure the temperature at the emitters (not only the plate) and keep it below 245 C
  for less than 10 seconds.
- Before you put them on the paste, use the diode function of the multimeter on one emitter. The
  narrow strip that you see through the lens is on the side of the cathode.
- Put each emitter with its cathode pad on the side of the white line. All twelve point in the same
  direction.
- Do not push on the lens. Hold the emitter at its sides.

### 6.4 Reflow on the hot plate

1. Put the board on the cold hot plate.
2. Heat to approximately 150 C (leaded paste) or 120 C (low-temperature paste) and hold for 60 to 90
   seconds (preheat).
3. Heat to the peak temperature of the paste (section 6.3). Watch the paste. When all the paste is bright
   and liquid, count 10 seconds at most.
4. Stop the heat. Let the board become cool on the plate. Do not move it until the solder is solid.
5. Examine each joint with the magnifier. Remove a bridge between two pins with flux and solder wick.
   Look specially at: the two centre pads of J1 (CC1 and CC2, 1.0 mm apart), U10, and pins 14 and 15 of U2
   (section 8.1).

### 6.5 An emitter in the wrong direction

An emitter in the wrong direction is a short circuit across its footprint (section 8.3). If you find one:

1. Remove that emitter with hot air. Do not heat the other emitters for long.
2. Install a new emitter. Do not use the removed emitter again: it had a second reflow.
3. Do the polarity check of section 8.3 again.
4. If the board had 15 V before you found the fault, the other emitter of the same string and its string
   resistor can have damage. Replace them also.

## 7. Through-hole parts (soldering iron)

Solder the through-hole parts after the reflow. Solder the low parts first.

1. Headers J6 (1 x 4), J9 (1 x 3), J10 (1 x 3, SAFE), J12 (1 x 6, DEBUG). Cut them from a 1 x 40
   strip.
2. Microphone MK1 (electret capsule): the minus pin (case) in the square pad. Keep the iron on each
   pin for less than 3 seconds: heat can damage the capsule.
3. Trimmer RV1.
4. Camera connectors J4 (CAM A) and J5 (CAM B). The opening of each connector points to the board edge.
5. Optional sections, if you need them:

   | Section | Parts |
   | --- | --- |
   | Cameras C and D | J7, J8, and the surface-mount parts R53, R55, R57, R58, R113, R114 (section 6). R59 and R60 are not optional. |
   | Radar port 1 | J14, and the surface-mount parts F2, F3, F4, R63, R40, R43, R44, R100, R61, R62 |
   | Radar port 2 | J15, and the surface-mount parts F5, F6, F7, R64, R45, R46, R47, R48, R61, R62 |
   | Sync output | J13, and the surface-mount parts U15, C105, R107 |

   The box header of each radar port has a key slot. The slot is on the side of the odd pins (1, 3, 5 ...),
   the upper side (away from the bottom edge of the board). Install the header with the slot on that side.
6. The two socket strips J2 and J3 (1 x 22). Put the controller board in the two strips before you
   solder them. Then the pins align. Solder one pin at each end, make sure that the strips are flat
   on the board, then solder the other pins. Remove the controller board before power.
7. The bank capacitors C3 and C4 last: the long lead (+) into the square pad, on the side of the
   emitters. They are 16 mm tall. Push each capacitor flat on the board before you solder it: a capacitor
   that stands higher can shade the beam of the emitters.
8. Put a shunt on J10 pins 1-2 (SAFE). Put a shunt on J6 pins 2-3 (INT): this connects the microphone
   on the board.
9. Clean the flux from the board with isopropyl alcohol and a brush. Let it dry.

## 8. Checks before power

No person did these checks on a real board.

### 8.1 Bridges at fine pins

1. J1: measure the resistance between its two centre pads (CC1 and CC2). It must be more than 100 kilohm.
   Measure also between VBUS (the two pads next to the centre pads) and ground (the outer pads): more than
   1 kilohm.
2. U2: measure the resistance between pin 15 (RC1) and pin 14 (ground). It must not be 0 ohm (a bridge
   there removes the 50 microsecond limit of the flash). Do the same for pin 7 (RC2) and pin 6.

### 8.2 Resistance checks

1. Measure the resistance of R7. It must be approximately 56 kilohm.
2. Measure the resistance between TP1 (VBANK) and TP6 (ground). The value changes while the bank
   charges from the meter. A stable value of less than 100 ohm shows a fault.
3. Measure the resistance between TP1 (VBANK) and TP3 (SW). Then change the positions of the two
   probes and measure again. A value of approximately 3 ohm in the two directions shows that the two
   emitters of one string are in the incorrect direction. Some kilohms are normal (lamp D8 with R39).
4. Measure the resistance between the upper pad of R34 and ground. It must be approximately 10 kilohm.
   R34 is below C103, left of the gate driver U1. A value of less than 1 kilohm is a fault that can
   keep the emitters on: do not apply power.
5. Measure the resistance between the +15V rail (the left pad of R2) and ground. It must be more
   than 1 kilohm after the bank is charged by the meter.
6. Measure the resistance between each pin of the socket strips J2 and J3 and its two adjacent pins.
   No two adjacent pins may show a connection, except the ground pins (G) and the two 3V3 pins.
7. Radar ports, if installed (J14 and J15): measure between pin 1 and pin 4, between pin 4 and pin 5, and
   from each of pins 1, 4 and 5 to pin 2 (ground). No value may be less than 10 ohm. Pin 1 to ground
   reads like the 15 V rail (it changes while the bank charges). A value near 0 ohm is a solder bridge or a
   wrong part.

### 8.3 Polarity check of the emitters

**WARNING: DO NOT LOOK AT THE EMITTERS DURING THIS CHECK. USE THE CAMERA OF A TELEPHONE.**

1. Set a laboratory power supply to 5.0 V. Set its current limit to 50 mA.
2. Connect the positive output to TP1 (VBANK). Connect the negative output to TP3 (SW). TP3 is at
   the right end of the emitter block, below the lamp D8 (IR ON). Do not use TP4 (ISENSE) or the
   ground post TP24: they are near the MOSFET Q1.
3. Look at the emitters through the camera of a telephone, in a room with little light. Compare also the
   brightness of the twelve emitters. All twelve must be approximately equal. An emitter that is darker
   than the others possibly has damage from the reflow heat. Write the result in your notes.

| Result | Cause |
| --- | --- |
| All twelve emitters give a dim light. The power supply shows 5.0 V or a small quantity less. | The polarity is correct. |
| The power supply shows approximately 0 V at the current limit. No emitter gives light. | The two emitters of one string, or all the emitters, are in the incorrect direction. |
| The power supply shows approximately 2.6 V. One emitter gives a bright light and eleven are dark. | One emitter is in the incorrect direction. The bright emitter is in the same string. Do section 6.5. |
| The two emitters of one string are dark and the others give a dim light. | A bad solder joint in that string. Do step 5. |

4. Look at the lamp IR ON (D8) and at the voltage of the power supply:

   | Power supply | Lamp D8 | Cause |
   | --- | --- | --- |
   | 5.0 V | Red light | Normal |
   | Approximately 2.6 V | Dim red light | One emitter is in the incorrect direction |
   | Approximately 0 V | Dark | A string has a short circuit, or the two probes are in the incorrect positions |
   | 5.0 V | Dark | D8 or R39 has a fault, or D8 is in the incorrect direction. Do not use this lamp as a safety aid. |

5. Measure the voltage across each of the resistors R10 to R15. Each resistor must show a voltage of
   some millivolts. A resistor that shows 0 mV is in a string with no current. Use this step also if you
   have no camera.
6. Disconnect the power supply. Do not continue until the result is correct.

## 9. First power-up

**Keep the shunt on J10 pins 1-2 (SAFE) for all of this section until step 9.4.** With the shunt on
pins 1-2, ARM is held at ground and no flash can be commanded. The shunt does not stop a fault in the
switch (a shorted MOSFET, a stuck gate driver or a solder bridge at the gate driver). The lamp IR ON
(D8) shows such a fault.

### 9.1 From a laboratory power supply

1. Do not install the controller board. Put a cover on the emitters.
2. Put tape on TP3 (SW), so that no probe can touch it by accident.
3. Set the laboratory power supply to 0 V. Set its current limit to 100 mA.
4. Connect the positive output to the left pad of R2 (+15V), with a short soldered wire. Connect
   the negative output to a ground post (TP23 to TP26).
5. Increase the voltage slowly to 15 V. The current must decrease after the bank is charged. If the
   power supply stays at the current limit, stop and find the fault.
6. Measure TP1. It must be almost equal to the supply voltage.
7. D3 (15V OK) must come on above approximately 13 V. D8 (IR ON) must stay dark. A very dim light
   that you see only in a dark room is the leakage current of Q1. A light that you see in room light
   is a fault: remove the power.
8. Measure the gate driver supply at the right pad of R101 (DRV_VDD). It must be between 11 V and 12.6 V.
9. If the radar ports are installed: measure pin 1 of J14 and J15 against ground (pin 2). It must be
   almost equal to the supply voltage.
10. Set the supply to 0 V and disconnect it. Wait 30 seconds. TP1 must be less than 1 V.

### 9.2 From the USB-C power supply

1. Connect the USB-C power supply (USB PD, 15 V level, 30 W or more) to J1.
2. Measure the +15V rail at the cathode pad of D2. It must be between 13.5 V and 15.5 V. If it is
   more than 16 V, disconnect immediately and examine R7.
3. Measure TP1. It must be between 13.5 V and 15.5 V. A value of approximately 6 V shows that the
   emitters are on: disconnect immediately.
4. Disconnect. Wait 30 seconds. TP1 must be less than 1 V.

The fuse F1 holds 0.75 A. The two radar ports together may take 0.3 A at most (0.15 A each). The bank
charge current is up to 0.44 A for a short time after the power comes on.

### 9.3 Controller board

1. Connect the controller board to the computer alone (not on the board). Measure its 5V pin from
   each of its USB sockets: 4.5 V to 5.0 V.
2. Before the first time, compare the pin labels of the controller board with the pin names printed beside
   the two socket rows (both rows, also the outer row J3). The order of the outer row was not checked on a real
   board.
3. Install the controller board in J2 and J3. Its USB sockets are at the left edge. The antenna end
   is at the text "ANTENNA END >" (the right end of the socket rows).
4. Connect the controller board to the computer. Do not connect the USB-C power supply.
5. The firmware for revision N operates cameras A and B, the flash, ARM, the bank sense and the
   microphone trigger on revision O without a change (the same pins). If no radar daughterboard is
   connected, set the firmware setting `radar_enable` to 0. The firmware does not use cameras C and D,
   radar port 2 or the I2C pins at this time.

### 9.4 Flash limiter (the first ARM)

This is the first time that ARM goes high. The bank must be empty.

1. Make sure that the USB-C power supply is disconnected and that TP1 is less than 1 V.
2. Move the shunt from J10 pins 1-2 to pins 2-3 (PARK).
3. Let the firmware set ARM high (console command `arm bench 600`). TP11 must be 2.5 V or more (calculated: 2.9 V). The lamp ARMED (D5)
   comes on (dim: approximately 0.5 mA).
4. Connect the logic analyser to TP7 (FLASH_CMD), TP8, TP9 and TP10 (GATE_LOGIC). Let the firmware hold
   the flash command high for 1 millisecond (console command `hold`). The pulse at TP10 must stop without a command from the
   firmware. Its length must be between 40 and 51 microseconds (calculated limits of the SN74LV123A
   with R33 and C30). TP8 shows the same pulse at the output of U2. The time in which TP9 is high
   (no new flash possible) must be between 300 and 382 microseconds.
5. Do step 4 again with the radio of the controller board on (Wi-Fi active). This step is not possible with
   the present firmware (0.13.0): it does not start Wi-Fi or Bluetooth.
6. Install the shunt on J10 pins 1-2 (SAFE) again.

### 9.5 First flashes

Do section 10.4 of [the hardware design](hardware-design.md) (first flashes, from 6 V to 15 V, with
the bank voltage check). Keep the tape on TP3 and the cover on the emitters. The values there apply to
revision O also: the emitters, the string resistors, the bank and the switch are the same.

## 10. Items that are not known

- No person assembled a board of this design. The hot plate profile above is a general profile for
  this type of paste, not a measured profile for this board.
- The electret capsule (MK1) gives approximately the same sensitivity as the microphone of revision N
  (datasheet values). The trigger levels of the gain header were not measured.
- The bank capacitors are 16 mm tall. Calculated (second layout, `generator/shading.py`): nothing shades the
  beam inside 50 degrees from the axis, against the 45 degree half-intensity angle. A can of 20 mm would shade
  from 42.7 degrees. Not measured.
- The order of the outer pin row (J3) of the controller board was taken from the seller's sheet. Check it on
  the real board before you install it.
