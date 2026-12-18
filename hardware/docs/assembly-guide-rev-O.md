# FlopShot timing and strobe board: assembly guide for revision O

Applies to: timing and strobe board, revision O (design of 17 December 2026).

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
WASH YOUR HANDS AFTER YOU USE SOLDER PASTE.**

- Read [the safety document](../../docs/safety.md) before the first power-up.
- Keep the shunt on the SAFE header (J10 pins 1-2) until section 9.4 tells you to move it.

## 4. Tools and materials

| Item | Use | Note |
| --- | --- | --- |
| Hot plate, 200 x 200 mm or larger, with temperature control | Reflow of all surface-mount parts in one pass | The board is 130 x 110 mm. The owner's limit for the board is 190 x 190 mm, so a 200 x 200 mm plate is sufficient for every board of this design. |
| Hot-air tool (optional) | Correction of one part | Not necessary if the paste is applied correctly. |
| Stencil for the front side (stainless steel, from the board maker) | Solder paste on the pads | Order it with the bare board. It uses the front paste layer (`F_Paste`). |
| Solder paste, lead-free (SAC305) or leaded (Sn63Pb37), type 4 | | Leaded paste melts at a lower temperature. It is easier for the emitters (section 6.3). |
| Soldering iron with a fine chisel tip, 0.8 to 1.6 mm, temperature control | Through-hole parts, corrections | |
| Solder wire, 0.5 to 0.8 mm, with flux core | Through-hole parts | |
| Fine tweezers (curved) | Put the parts on the paste | |
| Magnifier or a microscope, 5x to 10x | Inspection of the joints | |
| Flux pen and solder wick (desoldering braid) | Removal of solder bridges | |
| Multimeter | Checks before power | |
| Laboratory power supply with a current limit | First power (section 9.1) | |
| Telephone with a camera | Polarity check of the emitters (section 8.2) | A telephone camera shows infrared radiation as a dim light. |
| Isopropyl alcohol and a brush | Removal of flux residue | |
| Kapton tape | Holds the stencil | |

## 5. Before you start

1. Count the parts against the kit parts list. Put the parts of each value in a separate box with a
   label. Many 0805 resistors and capacitors have no marks. Do not mix them.
2. Find the optional sections that you do not need. The board shows each optional section with a
   dashed line and the word OPTIONAL. Section 7 tells you which parts are in each section. You can
   leave all the parts of an optional section out.
3. Read the value beside each part on the board. The board shows the reference and the value (for
   example "R33 4.53k") where there was space. Where only the reference is shown, use the parts list.
   Four parts have no print because there was no space:
   - F5 (0.2 A fuse of radar port 2): the upright part directly below pin 1 of J15, left of F6.
   - R47 (47 ohm): the upright part right of R46, below J15, at the outer socket row pin GPIO39.
   - R114 (4.7 kilohm pull-up of camera D): the part above R58, beside J8.
   - U15 (74AHCT1G125, sync buffer): the SOT-23 part inside the box OPTIONAL: SYNC, right of C105.
   The file `fab/rev-O/placement-smd-front.csv` gives the position of each surface-mount part.
4. Find these polarity marks:
   - Emitters D10 to D21: a short white line on the cathode side of each footprint (the upper pad when
     the text "IR STROBE" is at the bottom).
   - LEDs D3, D5, D8 and the diodes D1, D2, D4, D6, D7: the bar or the "K" side of the print is the
     cathode. The cathode of each LED has a green mark or a line on the part.
   - ICs U1 to U4, U9 to U11, U15: pin 1 has a dot or a notch on the part and a dot or an arrow on the board.
   - Bank capacitors C3 and C4: the long lead (+) goes into the square pad. The "+" on the board is
     on the side of the emitters.
   - Microphone MK1: the square pad is the minus pin. It connects to the metal case of the capsule.

## 6. Surface-mount parts (paste and hot plate)

### 6.1 Paste

1. Clean the bare board with isopropyl alcohol.
2. Put the board on a flat surface. Put two spare boards or strips of the same thickness against
   its edges, so that the stencil stays flat.
3. Align the stencil with the pads. Hold it with Kapton tape.
4. Put a line of paste above the openings. Pull it across the openings in one movement with a
   metal or plastic card at approximately 45 degrees.
5. Lift the stencil straight up. Look at the pads with the magnifier. Each pad must have a clean,
   flat layer of paste. If not, clean the board and do the steps again.

### 6.2 Put the parts on the paste

Put the parts in this sequence: small and low parts first, then tall parts. Work from one side of
the board to the other, so that your hand does not touch parts that are already on the paste.

1. ICs: U2 (SOIC-16), U9 (SOIC-8), U10 (ESSOP-10, the PD controller, with its pad under the body),
   U1, U3, U4, U11, U15 (SOT-23). Make sure of pin 1.
2. Resistors and capacitors (0805, 1206).
3. Resettable fuses F1 to F7.
4. Diodes D1, D2, D4, D6, D7 and the LEDs D3, D5, D8.
5. The power parts: Q1 (TO-252), R2, R3, R10 to R15, R23 (2512).
6. The USB-C receptacle J1. Its two small pegs go into the holes.
7. The emitters D10 to D21 last (section 6.3).

### 6.3 The emitters

- The emitters (JNJ 3838) need reflow. Their datasheet allows 245 C for 10 seconds at most and one
  reflow only. Leaded paste (Sn63Pb37, melts at 183 C) gives more margin than lead-free paste (SAC305,
  melts at approximately 217 C).
- Before you put them on the paste, use the diode function of the multimeter on one emitter. The
  narrow strip that you see through the lens is on the side of the cathode.
- Put each emitter with its cathode pad on the side of the white line. All twelve point in the same
  direction.
- Do not push on the lens. Hold the emitter at its sides.

### 6.4 Reflow on the hot plate

1. Put the board on the cold hot plate.
2. Heat to approximately 150 C and hold for 60 to 90 seconds (preheat).
3. Heat to the reflow temperature: approximately 220 C for leaded paste, approximately 240 C for
   lead-free paste. Watch the paste. When all the paste is bright and liquid, count 10 to 20 seconds.
4. Stop the heat. Let the board become cool on the plate. Do not move it until the solder is solid.
5. Examine each joint with the magnifier. Remove a bridge between two pins with flux and solder wick.
   Do not heat the emitters again (one reflow only).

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
   | Cameras C and D | J7, J8, R53, R55, R57, R58, R59, R60, R113, R114 (surface-mount: put them with the other parts in section 6) |
   | Radar port 1 | J14, F2, F3, F4, R40, R43, R44, R100, and the I2C pull-ups R61, R62 |
   | Radar port 2 | J15, F5, F6, F7, R45, R46, R47, R48, and R61, R62 |
   | Sync output | U15, C105, R107, J13 |

   The box header of each radar port has a key slot. The slot is on the side of the odd pins (1, 3, 5 ...).
   Install the header with the slot on the side of the marked pin 1.
6. The two socket strips J2 and J3 (1 x 22). Put the controller board in the two strips before you
   solder them. Then the pins align. Solder one pin at each end, make sure that the strips are flat
   on the board, then solder the other pins. Remove the controller board before power.
7. The bank capacitors C3 and C4 last: the long lead (+) into the square pad, on the side of the
   emitters. They are 16 mm tall.
8. Put a shunt on J10 pins 1-2 (SAFE). Put a shunt on J6 pins 2-3 (INT): this connects the microphone
   on the board.
9. Clean the flux from the board with isopropyl alcohol and a brush. Let it dry.

## 8. Checks before power

No person did these checks on a real board.

### 8.1 Resistance checks

1. Measure the resistance of R7. It must be approximately 56 kilohm.
2. Measure the resistance between TP1 (VBANK) and TP6 (ground). The value changes while the bank
   charges from the meter. A stable value of less than 100 ohm shows a fault.
3. Measure the resistance between TP1 (VBANK) and TP3 (SW). Then change the positions of the two
   probes and measure again. A value of approximately 3 ohm in the two directions shows that the two
   emitters of one string are in the incorrect direction. Some kilohms are normal (lamp D8 with R39).
4. Measure the resistance between the lower pad of R34 and ground. It must be approximately 10 kilohm.
   R34 is above C103, right of the gate driver U1. A value of less than 1 kilohm is a fault that can
   keep the emitters on: do not apply power.
5. Measure the resistance between the +15V rail (the right pad of R2) and ground. It must be more
   than 1 kilohm after the bank is charged by the meter.
6. Measure the resistance between each pin of the socket strips J2 and J3 and its two adjacent pins.
   No two adjacent pins may show a connection, except the ground pins (G) and the two 3V3 pins.

### 8.2 Polarity check of the emitters

**WARNING: DO NOT LOOK AT THE EMITTERS DURING THIS CHECK. USE THE CAMERA OF A TELEPHONE.**

1. Set a laboratory power supply to 5.0 V. Set its current limit to 50 mA.
2. Connect the positive output to TP1 (VBANK). Connect the negative output to TP3 (SW). TP3 is at
   the left end of the emitter block, adjacent to D4.
3. Look at the emitters through the camera of a telephone, in a room with little light.

| Result | Cause |
| --- | --- |
| All twelve emitters give a dim light. The power supply shows 5.0 V or a small quantity less. The lamp IR ON (D8) is on. | The polarity is correct. |
| The power supply shows approximately 0 V at the current limit. No emitter gives light. | The two emitters of one string, or all the emitters, are in the incorrect direction. |
| The power supply shows approximately 2.6 V. One emitter gives a bright light and eleven are dark. | One emitter is in the incorrect direction. The bright emitter is in the same string. |
| The two emitters of one string are dark and the others give a dim light. | A bad solder joint in that string. |

4. Disconnect the power supply. Do not continue until the result is correct.

## 9. First power-up

**Keep the shunt on J10 pins 1-2 (SAFE) for all of this section until step 9.4.** With the shunt on
pins 1-2, ARM is held at ground and no flash can be commanded. The shunt does not stop a fault in the
switch (a shorted MOSFET, a stuck gate driver or a solder bridge at the gate driver). The lamp IR ON
(D8) shows such a fault.

### 9.1 From a laboratory power supply

1. Do not install the controller board. Put a cover on the emitters.
2. Set the laboratory power supply to 0 V. Set its current limit to 100 mA.
3. Connect the positive output to the right pad of R2 (+15V), with a short soldered wire. Connect
   the negative output to a ground post (TP23 to TP26).
4. Increase the voltage slowly to 15 V. The current must decrease after the bank is charged. If the
   power supply stays at the current limit, stop and find the fault.
5. Measure TP1. It must be almost equal to the supply voltage.
6. D3 (15V OK) must come on above approximately 13 V. D8 (IR ON) must stay dark. A very dim light
   that you see only in a dark room is the leakage current of Q1. A light that you see in room light
   is a fault: remove the power.
7. Measure the gate driver supply at the left pad of R101 (DRV_VDD). It must be between 11 V and 12.6 V.
8. Set the supply to 0 V and disconnect it. Wait 30 seconds. TP1 must be less than 1 V.

### 9.2 From the USB-C power supply

1. Connect the USB-C power supply (USB PD, 15 V level, 30 W or more) to J1.
2. Measure the +15V rail at the cathode pad of D2. It must be between 13.5 V and 15.5 V. If it is
   more than 16 V, disconnect immediately and examine R7.
3. Measure TP1. It must be between 13.5 V and 15.5 V. A value of approximately 6 V shows that the
   emitters are on: disconnect immediately.
4. Disconnect. Wait 30 seconds. TP1 must be less than 1 V.

### 9.3 Controller board

1. Connect the controller board to the computer alone (not on the board). Measure its 5V pin from
   each of its USB sockets: 4.5 V to 5.0 V.
2. Install the controller board in J2 and J3. Its USB sockets are at the right edge. The antenna end
   is at the text "< ANTENNA END" (the left end of the socket rows).
3. Connect the controller board to the computer. Do not connect the USB-C power supply.
4. The firmware for revision N operates cameras A and B, the flash, ARM, the bank sense and the
   microphone trigger on revision O without a change (the same pins). The firmware does not use
   cameras C and D, radar port 2 or the I2C pins at this time.

### 9.4 Flash limiter

1. With the USB-C power supply disconnected (TP1 less than 1 V), move the shunt from J10 pins 1-2
   to pins 2-3 (PARK).
2. Let the firmware set ARM high. TP11 must be 2.3 V or more (calculated: 2.7 V). The lamp ARMED (D5)
   comes on.
3. Connect a logic analyser to TP7 (FLASH_CMD), TP8, TP9 and TP10 (GATE_LOGIC). Let the firmware hold
   the flash command high for 1 millisecond. The pulse at TP10 must stop without a command from the
   firmware. Its length must be between 40 and 51 microseconds (calculated limits of the SN74LV123A
   with R33 and C30, section "Design decisions for rev O" of the board README). The time in which TP9 is
   high (no new flash possible) must be between 300 and 382 microseconds.
4. Install the shunt on J10 pins 1-2 (SAFE) again.

### 9.5 First flashes

Do section 10.4 of [the hardware design](hardware-design.md) (first flashes, from 6 V to 15 V, with
the bank voltage check). The values there apply to revision O also: the emitters, the string
resistors, the bank and the switch are the same.

## 10. Items that are not known

- No person assembled a board of this design. The hot plate profile above is a general profile for
  this type of paste, not a measured profile for this board.
- The electret capsule (MK1) gives approximately the same sensitivity as the microphone of revision N
  (datasheet values). The trigger levels of the gain header were not measured.
- The bank capacitors are 16 mm tall. Their effect on the beam is calculated, not measured.
