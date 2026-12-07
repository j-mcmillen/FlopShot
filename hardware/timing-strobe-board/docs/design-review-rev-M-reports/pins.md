# Reviewer `pins`: pin numbers, polarity and land patterns, rev M

Positions are in mm from the top left corner of the board, front view.

## Result in one paragraph

No swapped, mirrored or mis-numbered pin was found on any part in this slice. Every IC's pin numbers match the
maker's pin table for the package ordered, every diode, LED and polarised capacitor is the right way round in the
netlist and on its pads, and the two custom footprints in this slice (microphone, and the CH224A pin order) match
their datasheets. What is left is not a design fault but a gap in checking: whether JLCPCB places each polarised or
symmetric part the same way round as the pads expect. That cannot be settled from the files; the table in section 4
says what to look for in the placement preview.

## 1. Findings, ranked

### F1. MINOR, SUSPECTED: MK1 (microphone) placement rotation has no check and a wrong one fits silently
- MK1 uses a project footprint (`GolfSim:ZillTek_ZTS6117_2.75x1.85mm`). `generator/jlcfab.py` has no rotation rule
  for it, so `jlcpcb-cpl.csv` carries KiCad's own value (-90). The only other project footprint placed by JLCPCB, the
  emitter, needed a quarter-turn correction, so "no rule" is not evidence of "no offset".
- The four lands are at (+-0.525, +-0.965) mm: the pattern is the same after a half turn. A part placed 180 degrees
  out fits the lands, passes JLCPCB's checks, and has VDD on a ground land, a ground pad on the 3.3 V feed (through
  R77, 1 k) and OUT on ground. The microphone would be dead; R77 limits the current to about 3 mA.
- Not a blocker: J6 takes an external microphone module.
- To confirm: in JLCPCB's preview, pin 1 (OUT) must be the upper right land, at (6.73, 58.38); the silkscreen dot is
  at (7.02, 57.56). On the delivered board the sound hole in the lid must be in the right-hand half of the part
  (toward U11), at (6.27, 58.91). If it is in the left half, the part is reversed.
- Fix: add MK1 to `assembly-notes.txt` and check it in the preview. No board change.

### F2. MINOR, SUSPECTED: seventeen other parts fit their lands at 180 degrees; none has been seen in the preview
- Two-pad polarised parts: D1, D2, D4 (SMA), D6, D7 (SOD-123), D3, D5 (0603 LED), C3, C4 (cans).
  Symmetric IC packages: U1, U3 (SOT-23-6), U2, U5 (VSSOP-8), U9, U12 (SOIC-8), U13 (TSSOP-14), U10 (ESSOP-10).
- The rotation rules in `jlcfab.py` (SOT-23 +180, SOIC/TSSOP/VSSOP/ESSOP +270, CP_Elec +180, nothing for diodes and
  LEDs) are the usual community values, but the brief states none was compared with JLCPCB's footprints. I could not
  compare them either (JLCPCB/EasyEDA footprint data cannot be fetched from here).
- The one with the worst outcome is the `CP_Elec` +180 rule: if it is wrong, C3 and C4 sit reversed across 15 V.
- Fix: check each line of the table in section 4 in the preview before paying. No board change.
- Parts that cannot be placed wrongly without it showing: U4, U11, U15 (SOT-23-5), Q1, U14 (TO-252), RV1, J1, J4, J5.

### F3. MINOR, VERIFIED: the parts list says an open R7 gives 20 V; that is the CH224K, not the CH224A
- `docs/bom.csv`, R7 note: "6.8k = 9 V, 24k = 12 V, 56k = 15 V, not fitted = 20 V".
- WCH CH224 datasheet V2.1, table 5-1 for the CH224A: 6.8 k 9 V, 24 k 12 V, 56 k 15 V, 120 k 20 V, 210 k 28 V; no
  entry for an open pin. "NC 20V" appears only for the CH224D.
  (https://atta.szlcsc.com/upload/public/pdf/source/20250227/6D68A1393FFD6E9F0B2393231A5DDBA5.pdf)
- The README already says this correctly ("the datasheet does not say what the CH224A does"); the parts list
  contradicts it. The CH224A is an EPR part with a 28 V step, so "20 V worst case" is not established for an open R7.
  This does not change open item 3; it corrects the text another reviewer may lean on.
- Fix: correct the note. No board change.

### F4. NOTE, VERIFIED: README gives the microphone port 2.7 mm from where it is
- README "Onboard microphone": port "9.0 mm from the left edge and 58.9 mm from the top edge".
- Measured from the rev M board file (the footprint's port circle): (6.27, 58.91). The 58.9 is right, the 9.0 is stale.
- Matters only for the enclosure opening. Fix: text.

### F5. NOTE, VERIFIED: J1 stands 0.45 mm past the board edge; GCT draws the edge flush
- The KiCad USB4110 footprint (taken from GCT's drawing) marks "PCB Edge" 3.675 mm from the footprint centre, flush
  with the connector's front. J1's centre is at x = 95.775, so the front is at 99.45; the board edge is at 99.00.
- All lands and both peg holes are on the board; the nearest land edge is 1.4 mm from the board edge.
- README already says the receptacle "overhangs more" in rev M; this is the figure. Electrically harmless.
  The README's older "Description" section still says "flush" and "61 mm from the top" (it is 57.0).

### F6. NOTE, VERIFIED (pin function), for the limiter reviewer to weigh
- TI's pin table for the SN74LVC1G123: pin 3 CLR "also can operate as rising edge sensitive input if A is held low
  and B is held high". On U2, A (pin 1) is tied low, B (pin 2) is FLASH_CMD and CLR (pin 3) is ARM.
- So if FLASH_CMD is already high when ARM rises (shunt pulled off J10 pins 1-2 with firmware holding both high, or
  firmware raising ARM after FLASH), U2 fires and U3/U4 pass one flash of the normal limited length (about 47 us).
- README line 59 ("With it fitted no flash can be commanded; U2 cannot be triggered") is true while the shunt is on.
  The single flash on removal is not mentioned. It is a limited flash, not an unlimited one.

### F7. NOTE: J4 and J5 carry no pin names on the silkscreen, and JST's drawing could not be viewed
- Silkscreen beside J4 and J5 has the pin-1 bar and nothing else. Both connectors have pin 1 on the left as you look
  into the opening from outside the board (J4 pin 1 at (8.30, 72.50), J5 pin 1 at (90.60, 78.50)), so one cable
  design serves both. Nets, footprint pads and silkscreen agree with each other.
- I could not see JST's drawing (only its text is retrievable here), so I could not confirm independently that JST's
  "Circuit No.1" is on the side the KiCad library footprint says. The footprints are the unmodified KiCad library
  ones, generated from JST's catalogue; dimension A = 6.0 and B = 11.9 (S4B) and 9.9 (B4B) agree with JST's tables.
- Because the owner makes the cables, an error here costs a re-crimp, not a board. Before plugging in a camera, buzz
  each cable from the camera end to TP12 (FSIN_A, 12.35, 72.50) / TP13 (STB_A) for J4, TP22 (FSIN_B) / TP14 (STB_B)
  for J5, and to ground.

## 2. Pin tables checked against datasheets (all sound)

| Part | Ordered part (JLCPCB page confirms number, maker, package) | Datasheet pin table | Board pads and nets |
|---|---|---|---|
| U1 | UCC27511ADBVR, C2676982, SOT-23-6 | 1 VDD, 2 OUTH, 3 OUTL, 4 GND, 5 IN-, 6 IN+ (TI) | 1 /DRV_VDD, 2 R20, 3 R21, 4 GND, 5 GND, 6 /GATE_DRV. Match |
| U2, U5 | SN74LVC1G123DCUR, C352969, VSSOP-8 | 1 A, 2 B, 3 CLR, 4 GND, 5 Q, 6 Cext, 7 Rext/Cext, 8 VCC (TI) | Match |
| U3 | SN74LVC1G10DBVR, C403721, SOT-23-6 | 1 A, 2 GND, 3 B, 4 Y, 5 VCC, 6 C (TI) | Match |
| U4 | SN74LVC1G02DBVR, C16360, SOT-23-5 | 1 A, 2 B, 3 GND, 4 Y, 5 VCC (TI, DBV column) | Match |
| U9 | LM393DR2G (onsemi), C7955, SOIC-8 | 1 OUT1, 2 IN1-, 3 IN1+, 4 GND, 5 IN2+, 6 IN2-, 7 OUT2, 8 VCC (TI table; onsemi's text consistent) | Match; window comparator sense is right (low on either limit) |
| U10 | CH224A, C42459160, ESSOP-10 | 0 GND pad, 1 VHV, 2 CFG2/SCL, 3 CFG3/SDA, 4 DP, 5 DM, 6 CC2, 7 CC1, 8 VBUS (short to VHV), 9 CFG1, 10 PG (WCH V2.1) | Match. Symbol is named CH224K but the pin numbers are the same; pad 11 is the centre pad |
| U11 | LMV321IDBVR, C7972, SOT-23-5 | 1 IN+, 2 GND, 3 IN-, 4 OUT, 5 VCC+ (TI) | Match |
| U12 | MCP6022T-I/SN, C57639, SOIC-8 | 1 VOUTA, 2 VINA-, 3 VINA+, 4 VSS, 5 VINB+, 6 VINB-, 7 VOUTB, 8 VDD (Microchip) | Match |
| U13 | PCM1808PWR, C55513, TSSOP-14 | 1 VREF, 2 AGND, 3 VCC 5 V, 4 VDD 3.3 V, 5 DGND, 6 SCKI, 7 LRCK, 8 BCK, 9 DOUT, 10 MD0, 11 MD1, 12 FMT, 13 VINL, 14 VINR (TI) | Match. MD1 = MD0 = low: slave, clock ratio auto-detected. FMT low: I2S 24 bit. VREF has 100 nF + 10 uF as TI asks |
| U14 | L78M05ABDT-TR, C58069, DPAK | 1 IN, 2 and tab GND, 3 OUT (TI LM78M TO-252 table; ST's own figure is an image I could not read) | Match |
| U15 | SN74AHCT1G125DBVR, C7484, SOT-23-5 | 1 OE (active low), 2 A, 3 GND, 4 Y, 5 VCC (TI) | Match; OE tied low |
| Q1 | AOD4184A, C99124, TO-252 | Top view label order G, D, S (AOS); 1 gate, 2 drain, 3 source (flux.ai listing) | Pad 1 /GATE_Q at (51.73, 56.36), tab /SW at (49.45, 62.66), pad 3 /ISENSE at (47.17, 56.36). Match |
| MK1 | ZTS6117, C481300 | 1 OUT, 2 GND, 3 GND, 4 VDD; land pattern page 7; port page 6 | Exact match, see section 3 |

Sources: TI https://www.ti.com/lit/ds/symlink/ucc27511a.pdf , .../sn74lvc1g123.pdf , .../sn74lvc1g10.pdf ,
.../sn74lvc1g02.pdf , .../lm393.pdf , .../lmv321.pdf , .../pcm1808.pdf , .../sn74ahct1g125.pdf ,
https://www.ti.com/lit/gpn/lm78m ; onsemi https://www.onsemi.com/download/data-sheet/pdf/lm393-d.pdf ;
Microchip (Farnell copy) https://www.farnell.com/datasheets/2299424.pdf ; AOS https://www.aosmd.com/res/datasheets/AOD4184A.pdf ,
https://www.flux.ai/jecstronic/aod4184a~qdj.md ; ST (Farnell copy, figure unreadable) https://www.farnell.com/datasheets/2581704.pdf ;
WCH (LCSC copy) as in F3; JLCPCB part pages https://jlcpcb.com/partdetail/<C number>.

Also checked locally:
- Every footprint on the board is pad-for-pad identical to the KiCad 7 library footprint of the same name (script
  `cmp_lib.py`: position, size, shape, drill of every pad), or to the project's own file. No footprint is flipped.
- Every library symbol embedded in the schematic has the same pin numbers and names as KiCad 7's own library
  (script in the session; all "pins same"). The project's own symbols (CH224K, PCM1808, ZTS6117) were checked
  against the datasheets above.

## 3. Footprint geometry against makers' land patterns

- **MK1 ZTS6117** (datasheet DS-1.1 pages 1, 6, 7, viewed as images). Package pads 0.60 x 0.54 mm, 0.45 mm apart
  across, 1.39 mm apart along: centres at (+-0.525, +-0.965). Land pattern page 7, seen from above: 1 upper left,
  4 upper right, 2 lower left, 3 lower right. The footprint has exactly these positions, sizes and numbers, and
  paste 0.025 mm smaller per side as the datasheet asks. Port: 0.880 mm from the end that carries pads 1 and 4, so
  0.495 mm from centre toward pads 1 and 4; the footprint's port circle is there. Top port: no board hole needed.
  Both ground pads are grounded ("All Ground pins must be connected to ground").
- **U2, U5 DCU**: TI's example layout gives lands 0.3 x 0.85 at 0.5 pitch, 3.1 between row centres. Footprint: 0.3 x 0.8,
  0.5 pitch, 3.1. Match.
- **J1 USB4110-GF-A**: GCT drawing rev B1 (text of https://static.chipdip.ru/lib/295/DOC043295560.pdf). Pad label
  order A1/B12, A4/B9, B8, A5, B7, A6, A7, B6, A8, B5, B4/A9, A12/B1 and the figures 6.40, 4.80, 3.50, 0.50, 0.30,
  0.60, peg holes 0.65 at 5.78: the footprint has the same order, spans 6.40 / 4.80 / 3.50, widths 0.30 and 0.60,
  holes 0.65 at 5.78. CC1 = A5, CC2 = B5, both reach U10 (crossed to pins 6 and 7, which is harmless). All four VBUS
  and all four GND contacts and the shell are connected.
- **RV1 TC33X-2**: Bourns' layout figures (https://www.bourns.com/pdfs/TC33.pdf) 1.2, 1.2, 0.8 gap, 1.5, 1.6 agree
  with the footprint (two 1.2 x 1.2 lands 0.8 apart, one 1.5 x 1.6). Terminal 2 is the wiper. The circuit ties pins
  2 and 3 together (a variable resistor), so no permutation of the three pins could stop it working.
- **C3, C4 EEEFT1E102UP** (10 x 10.2 mm, size G; JLCPCB page): Panasonic's land figures for size G are 4.6, 4.1, 2.0
  (gap, length, width; mapping not confirmed from the text): 12.8 mm overall. The KiCad 10x10.5 footprint has a
  4.0 gap, lands 4.4 x 2.5, 12.8 overall. Compatible. Pad 1 is positive and is on /VBANK on both.
- **D1, D4 SS34** (MDD, C8678): SMA (DO-214AC), as the footprint. **D2 SMAJ16A** (C41376405): SMA, unidirectional.
  **D6, D7 BZT52C11/C12** (C19077409/410): SOD-123. **D3** NCD0603Y2 yellow 0603, **D5** KT-0603R red 0603.
  **F1** BSMD1812-050-30V: 1812, 0.5 A hold, 30 V.
- **J4, J5, J13**: see F7.

## 4. Polarity: circuit, pads, and what the placement preview must show

Pad 1 is the cathode in the KiCad SMA, SOD-123 and 0603 LED footprints and the positive pad in the can footprint.

| Part | Pad 1 net, pad 2 net | Right for the circuit? | In the preview, pad 1 / pin 1 must be | CPL rotation |
|---|---|---|---|---|
| D1 SS34 | K +15V, A /VIN_F | Yes: conducts from the fuse to the rail | cathode band at the bottom, (74.15, 62.00) | 90 |
| D2 SMAJ16A | K +15V, A GND | Yes: cathode to the positive rail | cathode band at the bottom, (69.75, 62.00) | 90 |
| D4 SS34 | K /VBANK, A /SW | Yes: clamps /SW to the bank | cathode band at the bottom, (29.85, 76.00) | 90 |
| D6 BZT52C11 | K /LED_Z, A /LED_A | Yes: reverse-biased from R1 | cathode band on the right, (75.00, 51.30) | 180 |
| D7 BZT52C12 | K /DRV_VDD, A GND | Yes | cathode band on the left, (67.30, 67.80) | 0 |
| D3 yellow | K GND, A /LED_A | Yes | cathode on the left, (68.16, 51.30) | 0 |
| D5 red | K GND, A /ARM_LED | Yes | cathode on the right, (71.05, 46.40) | 180 |
| C3 | + /VBANK, - GND | Yes | positive on the left, (75.05, 92.00); black stripe on the right | 180 |
| C4 | + /VBANK, - GND | Yes | positive on the right, (23.85, 92.00); black stripe on the left | 0 |
| U1 | | | pin 1 upper left (57.21, 61.05) | 180 |
| U3 | | | pin 1 upper left (81.61, 13.95) | 180 |
| U2 / U5 | | | pin 1 upper left (73.05, 10.70) / (74.05, 17.70) | 270 |
| U9 | | | pin 1 upper left (25.28, 52.19) | 270 |
| U10 | | | pin 1 upper left (81.79, 54.25) | 270 |
| U12 | | | pin 1 lower right (30.02, 39.60) | 90 |
| U13 | | | pin 1 lower right (59.41, 40.15) | 90 |
| MK1 | | | pin 1 upper right (6.73, 58.38) | -90 |

Silkscreen cathode marks on D1 to D7 are on the pad-1 side in every case (checked in `silk-front.png`).

## 5. Pins that must not float, and pins tied against the datasheet: none found

- U1: IN- to ground (TI: tie IN- to GND for non-inverting use); IN+ has R34 to ground. TI allows -5 V on the
  inputs (absolute -6 V), which covers the negative swing after C103.
- U2, U5: Cext (pin 6) is tied to board ground and the timing capacitor returns to ground. TI's pin table says Cext
  "connects only to the external capacitor"; TI's logic support states for this part "That is ok. That pin is
  internally connected to GND anyways"
  (https://e2e.ti.com/support/logic-group/logic/f/logic-forum/1504693/sn74lvc1g123-i-connect-cext-to-gnd-is-it-ok-or-problem-something).
  Rext/Cext is not tied directly to a rail (TI forbids that). R33 4.7 k and R35 30 k are above TI's 1 k minimum at 3 V and up.
- U3, U4, U15: every input driven or tied. U9, U12: both halves used.
- U13: MD0, MD1, FMT tied to ground (they also have internal pull-downs).
- U10: CFG2 and CFG3 open is allowed in single-resistor mode (WCH V2.1). DP and DM open: the datasheet is silent
  (already open item 3). PG is open-drain, open.
- MK1: both grounds connected. J1: D+, D-, SBU open, which is normal for a power-only sink.
- Header pin functions (J6, J9, J10, J12, J13) agree with `specifications.md`; the GAIN "22"/"100" and "INT" marks sit
  beside the right pin pairs.

## 6. Could not check

- JST's drawings for S4B-PH-SM4-TB and B4B-PH-K (which end is Circuit No.1): text only. See F7.
- JLCPCB's own footprint orientation for any part: not retrievable. See F1, F2.
- ST's DPAK figure for the L78M05 and AOS's package figure as pictures; I relied on TI's table for the same
  regulator family and package, and on AOS's label order plus a third-party pin listing.
- GCT's and Bourns' drawings as pictures: I matched the numbers and label order in their text, not the layout.
- Panasonic's land-pattern table: the three numbers were read, their meaning (gap, length, width) is assumed.
- What a CH224A does with DP/DM open and with CFG1 open: the datasheet does not say.
- Controller socket pin order, K-LC2, emitters, CH224A centre pad: not repeated; I saw nothing that contradicts them.
