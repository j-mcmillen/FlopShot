# Mechanical review: FlopShot timing and strobe board, rev M

Reviewer: `mechanical`. All positions are in mm from the top left corner of the board, front view (x to the right, y down). Heights (z) are above the front surface of the board. Measurements were taken from `timing-strobe-board.kicad_pcb` with pcbnew (scripts in this folder: `fps.py`, `holes.py`, `edge.py`, `fpdump.py`, `under.py`, `cone.py`, `silk.py`, `therm.py`, `txt.py`).

Result in one line: no blocker and no major finding in this slice. Nothing on the board shadows the emitters inside 46 degrees off axis, the controller is outside the radar's main lobe, every plug enters from outside the board, and all four screws can be reached. The findings are a misleading SAFE legend, wrong mechanical figures in the documents, a 15 V test pad beside a logic test pad, and a list of constraints the enclosure must meet.

## Findings, ranked

### 1. MINOR (safety-relevant), VERIFIED: the front legend does not show which pins of J10 are the SAFE position
- J10 pins: 1 `/ARM` (91.35, 46.3), 2 `GND` (93.89, 46.3), 3 not connected (96.43, 46.3). SAFE is a shunt on pins 1-2 (netlist; hardware-design.md section 10; safety.md).
- Front print: the header's silkscreen box runs from x 92.62 to 97.76, so it encloses pins 2 and 3, the parking position. The word SAFE (bounding box x 91.38 to 96.37, y 48.06 to 50.29) is centred on pin 2 at x 93.9, directly under that box. Nothing on the front names pin 1 or pin 3. The back has ARM, GND, PARK, but the back is hidden once the board is mounted.
- Effect: a shunt on the two boxed pins looks safe and does nothing. ARM is then free, and the hardware interlock is silently absent while firmware is being developed.
- Fix: silkscreen only, free while the files are open: print SAFE with a bracket over pins 1-2 and PARK at pin 3 on the front. Without a new board: mark pins 1-2 with paint or a label before first power.

### 2. MINOR, VERIFIED: the documents give mechanical figures that an enclosure would be built from, and several are wrong for rev M
| Item | Documents say | Measured or calculated |
|---|---|---|
| Microphone sound port | README "Onboard microphone": 9.0 from the left, 58.9 from the top | (6.27, 58.91). Footprint F.Fab circle; port is 0.495 from the part centre toward pads 1 and 4 (ZTS6117 datasheet page 6: 0.880 from the end of a 2.75 part). 9.0 was the rev L figure. The port is 0.5 mm across, so a hole made from the README misses it by 2.7 mm. |
| Controller height | README, hardware-design.md 7: controller "about 8.5 mm above the board"; specifications.md: maximum part height "approximately 14 mm" | Socket strip 8.5 plus the 2.5 mm insulator of the controller's own pin header: underside about 11.0. Top of its USB shells and module can about 15.8 (1.6 board, 3.2 part). A USB-C plug overmould 6.5 thick reaches about 17.5. LIKELY (standard part heights, not measured). |
| J1 overhang | README and specifications.md: about 1.0 mm | 0.45 mm. The body outline of the library footprint ends at x 99.45 and the edge is at 99.00. 0.95 is the courtyard, not the part. |
| Radar pins | README: about 5.5 mm past the cover | Datasheet Fig. 3: 0.70 + 2.5 + 9.0 = 12.2 from the antenna face, cover at 6.00 +/- 0.5, so 6.2 past the cover and about 4.6 mm out of the back of a 1.6 mm board. |
| Radar antenna face | brief: 6.7 mm | 6.0 +/- 0.5 (Fig. 3 dimensions the total, board included). |
| Camera sockets | README rev K text: contact row 8.85 from the side; J1 "centred 61 mm from the top, flush" | Contact pads at x 8.30 (J4) and 90.60 (J5); J1 centred at y 57.0. |
- Fix: documents only. Section "Positions for the enclosure" below can be pasted in.

### 3. MINOR, VERIFIED: TP17 (+15 V) is in the logic test point row, 1.4 mm from TP11 (ARM)
- TP17 pad at (87.95, 46.4), 1.5 mm across. TP11 `/ARM` at (85.05, 46.4): 1.4 mm copper to copper. J10 pin 1 `/ARM` pad edge at x 90.50: 1.8 mm.
- `/ARM` goes straight to U3 pin 3 and U2 pin 3. SN74LVC1G10 absolute maximum input is 6.5 V (TI datasheet section 5.1, https://www.ti.com/lit/ds/symlink/sn74lvc1g10.pdf).
- Step 5 of the first-power procedure probes TP17, and README open item 3 proposes soldering a bench supply wire to it. With the SAFE shunt fitted a slip only shorts the rail to ground through the shunt. Without it, a slip or a solder bridge puts 15 V on the limiter's inputs, and the limiter cannot be replaced.
- Fix: with the files open, move TP17 at least 5 mm from any logic pad (for example beside F1 or D1). On this board: keep the SAFE shunt on pins 1-2 whenever TP17 is probed, cover TP11 with tape, and do not solder to TP17.

### 4. MINOR, LIKELY: the hole pattern leaves the controller's USB end unsupported
- Holes: H1 (31.30, 5.00), H2 (95.15, 39.90), H3 (4.00, 95.00), H4 (95.00, 95.00). Sides: H3-H4 91.0, H4-H2 55.1, H2-H1 72.8, H1-H3 94.0 mm.
- The top right corner is 36.9 mm outside the line H1-H2. That corner carries the USB end of the controller: socket pins 15 to 22 of both strips, the two USB plugs and the controller's buttons. The top left corner is 31.4 mm outside H1-H3 but carries only the radar module, which takes no force.
- Pressing the controller into 44 socket contacts with the board held only by its screws bends that corner. Rough estimate for 30 N at 35 mm on a 50 mm wide strip of 1.6 mm FR4: about 1 mm deflection (F L^3 / 3EI, E = 22 GPa). The flash limiter's capacitors and resistors are under that corner. The insertion force is a guess, so this is an order of magnitude, not a measurement.
- Fix without a new board: fit and remove the controller with the board flat on a bench, or give the enclosure an unscrewed support pad against the back near (93, 12) and one under the radar near (14, 14). With the files open, nothing sensible can be moved: the corner is taken by J3 pin 22.
- The fourth hole: with printed bosses level to 0.2 mm over these spans the strain is small (about 130 microstrain by the same beam formula). The pattern is acceptable.

### 5. NOTE, VERIFIED: what the enclosure must provide
All five cable connectors are on the left and right edges and every plug moves in the plane of the board.
- Right wall: three USB-C plugs and the camera B plug. J1 body front at x 99.45 (0.45 past the edge), centred y 57.0, opening centre about z 1.6 (GCT: profile 3.26 mm, body length 7.35 mm, https://gct.co/connector/usb4110). The controller's two sockets reach about x 99.7, somewhere between y 1.2 and 29.2, centre about z 14.2. J5 body y 69.55 to 81.45, front face x 97.85. Cut-outs must be overmould size (about 13 x 7.5 mm) or the wall must be thin, or the plugs lose engagement.
- Left wall: camera A plug, J4 body y 69.55 to 81.45, front face x 1.05.
- A 6.5 mm overmould on J1 reaches from z +4.9 to z -1.6, level with the back of the board. It stays outside the edge, so it does not touch the board.
- Behind the board: at least 5.5 mm clear at the radar pins (x 8.67 to 18.83, y 25.63), or trim them after soldering. Other through-hole pins stand about 1.5 mm out.
- Above the board: at least 18 mm to clear the controller and a plug; more over J12 and J6 if jumper wires are fitted (about 16.5 mm tall).
- Openings in the front: emitters, x 32.55 to 66.35, y 77.6 to 88.4, top at z 2.29, growing by 1 mm per mm of lid height for the 45 degree half angle; radar face x 1.25 to 26.25, y 1.9 to 27.1, at z 6.0; microphone port (6.27, 58.91) at z 0.9; ARMED lamp D5 (70.26, 46.40); 15 V lamp D3 (68.95, 51.30); trimmer RV1 (27.75, 47.10); SAFE header J10.
- The lower emitter row is 12.5 mm from the bottom edge. A bottom wall that rises more than about 14 mm above the emitters clips the downward 45 degree ray. That light is outside the cameras' field (about +/- 26 degrees for a 4 mm lens on a 3.84 mm wide sensor), so it costs nothing, but it lights the wall.
- Mount the board with its top edge up or down, not on its side: the radar's 80 degree plane is the board's left-right axis (finding 7).
- README open item 11 already says to leave room for three USB-C plugs. This list adds the numbers.

### 6. NOTE, VERIFIED: H1 sits in a 10.3 mm slot between the radar and the controller's antenna
- Radar body edge at x 26.25 (about 6 mm tall). Antenna tip at about x 36.6, from z 11 upward (pin 1 at 43.57, less 1.58 to the board end, less 5.4). H1 is 5.05 mm from the radar and 5.3 mm from the antenna tip.
- A screw head 6 mm across clears the radar by 2.05 mm; a 7 mm washer by 1.55 mm. A driver shaft up to about 8 mm passes. A 10 to 11 mm bit holder touches the antenna end: use a slim driver or fit this screw before the controller.
- A steel screw 2.3 mm in plan from the tip of the Wi-Fi antenna is not ideal. A nylon screw at H1 costs nothing. SUSPECTED effect, not calculated.

### 7. NOTE, VERIFIED: radar beam and what stands near it
- Datasheet Fig. 2 draws the 80 degree arrow parallel to the pin row and the 34 degree arrow across it. On this board the pin row runs left-right (pins at y 25.63, x 8.67 to 18.83), so the wide plane is the board's x axis and the narrow plane is its y axis. Pin 1 is on the right (x 18.83), which agrees with the datasheet's antenna-side view turned half a turn.
- The controller is in the wide plane. From the array centre (13.75, 14.4, z 6.0) to the antenna tip (36.6, z about 13): 22.9 mm across, 7 mm up, 73 degrees off boresight; 69 degrees from the nearest patch. The -3 dB edge is at 40 degrees. Read from the datasheet's plot, the two-way response at 70 to 75 degrees is about -22 to -28 dB. So the controller is outside the main lobe but not invisible. It is a fixed object and gives no Doppler unless it shakes.
- The H1 screw head, U14, the headers and the bank capacitors are all below or far outside the beam (J6 with jumper housings: 71 to 75 degrees off, mostly in the narrow plane).
- Camera A's socket is on the same side as the radar. Route its cable, and the USB cables, so that none lies in front of the radar face: a loose cable 10 to 20 mm from the face moves when the club hits.

### 8. NOTE, VERIFIED: front print collisions in the test point row
- TP9 and TP10 run into the underside of the title TIMING+STROBE REV M (their boxes overlap it by 0.1 to 0.35 mm over 3 mm of width, at y 43.4 to 45.1); the reference J10 runs into REV M; ARMED, TP7, TP8 and R5 run together at y 47.7 to 49.4; TP17 is 0.8 mm text. 31 overlapping pairs of front text in all (`silk.py`).
- TP7 to TP10 and TP17 carry only their numbers on the front. Their names are in a list on the back, which is hidden when the board is mounted.
- Fix with the files open: move the title up 2 mm and print the net names beside the pads.

### 9. NOTE, LIKELY: microphone
- Nothing is over the port. The nearest tall part is J6's body, 0.87 mm from the microphone body (J6 x 0.98 to 3.52; MK1 x 4.39 to 7.14) and 2.75 mm from the port. A shunt on J6 pins 2-3 ends at y 56.91 and does not cover it.
- The port faces up beside a header that is soldered by hand. Do not wash or spray the board after soldering; cover the port with tape while soldering J6.
- Under an 18 mm lid the port is at the bottom of a deep hole. A narrow tube 17 mm long resonates near 5 kHz (c / 4L, 343 m/s). Make the opening wide, or bring a short gasketed tube down to the part.

## Answers to the six questions

1. **Holes.** Four 3.2 mm unplated holes, no copper ring; courtyard 6.9 mm across. Copper fill is pulled back to 3.47 mm from each centre on both outer layers; inner planes come to 1.85 mm (0.25 mm from the hole wall). Within 3.5 mm of any centre, on either side: no part, no pad, no exposed copper, no track, no via. Nearest items: H1, radar outline print 5.05 mm; H2, +3V3 track 4.92 mm on the front, J10 pads 5.57 mm, J10 body 5.13 mm, J12 body 6.13 mm, back print (J12 pin names) 3.37 mm; H3, a covered ground via 4.23 mm, tooling hole 4.39 mm; H4, tooling hole 5.49 mm, back print (test point list) 3.15 mm. Edge distances: H2 3.85 mm, H3 and H4 4.0 mm, H1 5.0 mm. All four can be driven with the modules fitted (H1: see finding 6). The bank capacitors are 10.5 mm or more from H3 and H4. The Gerber outline and the unplated drill file agree with the board file.
2. **Right edge.** J1's plug occupies y 51 to 63 outside the edge at z -1.6 to +4.9. The controller's plugs are between y 1.2 and 29.2 at z 11 to 17.5. H2's screw head is at y 36.9 to 42.9 and J10 at y 45.0 to 47.6, both inside the edge. No plug can touch the screw, the header or another plug's level. The one thing not determined is the spacing of the controller's own two sockets (see "could not check"). J1: the library footprint, which cites GCT's drawing, puts the board edge at the front of the body; rev M's edge is 0.45 mm behind that. All four shell pads (x 91.67 to 97.60) and both peg holes are on the board. Acceptable.
3. **Camera sockets.** Both open outward: contact tails on the inner side (x 8.30 and 90.60), mounting tabs on the outer side, body front 1.05 mm (J4) and 1.15 mm (J5) inside the edge. The plug comes in from beyond the edge and never crosses the board; the bank capacitors (y 86.85 and below) are not in its path. Pin 1 is at the top on J4 and at the bottom on J5, so one cable design fits both. Tab copper is 0.85 and 0.95 mm from the edge; the ground fill is 0.50 mm. JLCPCB asks for 0.2 mm from a routed edge and 0.4 mm from a V-cut, with an outline tolerance of +/- 0.2 mm (https://jlcpcb.com/capabilities/pcb-capabilities). Acceptable. J6: pad copper 1.40 mm from the edge, body 0.98 mm; acceptable.
4. **Shadows.** See `cone.py`. The capacitor cans first cut a ray from the two outer emitters of the lower row (D20 and D10) at 52.7 degrees off axis measured from the lens apex, 48.5 from the near edge of the lens, 46 degrees on the most pessimistic assumption. Every other emitter is clear beyond 55 degrees. Everything else is beyond 62 degrees: camera sockets 78 to 82, J13 with plug 75 to 78, controller with plugs 71 to 73, J6 with jumper housings 67 to 70. The half-intensity angle is 45 degrees (datasheet), so nothing stands inside the stated beam. Radar: finding 7.
5. **Under the modules.** Between the socket strips: U2 to U5, R30 to R35, R104, C30 to C35, C40 to C42, C104; tallest 1.45 mm, against about 11 mm of room. Under the radar's cover (20.2 mm square, about x 3.65 to 23.85, y 3.7 to 23.9 from the datasheet drawing): only the ground patch (pad 4, front copper only, no mask opening) and one covered ground via at (3.95, 3.80). No test point, no exposed copper, no other net. The I and Q tracks at y 26.3 to 27.0 are under the module's pin header, which stands 2.8 mm clear, not under the cover. Microphone: finding 9.
6. **Hand soldering and use.** The back carries no parts, so every through-hole joint is open to an iron. Ground pins have thermal spokes on all four layers. Shunts on J6, J9 and J10 are in the open with the controller fitted (controller edge at y 29.2; J10 is 2.1 mm from the H2 screw head). GAIN 22 and 100 sit over their pin pairs; INT sits between J6 pins 2 and 3. Labels that fail: SAFE (finding 1) and the test point row (finding 8). The pin names between the sockets are hidden by the controller, as expected.

## Positions for the enclosure (rev M)

| Feature | x | y | z or size |
|---|---|---|---|
| H1, H2, H3, H4 | 31.30, 95.15, 4.00, 95.00 | 5.00, 39.90, 95.00, 95.00 | 3.2 mm holes |
| Radar module body | 1.25 to 26.25 | 1.9 to 27.1 | face at 6.0 +/- 0.5; pins 4.6 out of the back |
| Controller board (estimate) | 42.0 to 98.5, antenna to 36.6, USB to 99.7 | 1.2 to 29.2 | underside 11.0, top about 15.8 |
| J12 debug header | 82.94 to 98.18 | 31.23 to 33.77 | 8.6 |
| J10 SAFE header | 90.08 to 97.70 | 45.03 to 47.57 | 8.6 |
| J1 USB-C | body 92.10 to 99.45 | centre 57.0 | 3.26 tall |
| J4 camera A | body 1.05 to 8.65 | 69.55 to 81.45 | opens to the left |
| J5 camera B | body 90.25 to 97.85 | 69.55 to 81.45 | opens to the right |
| J6 microphone source | 0.98 to 3.52 | 49.29 to 59.45 | 8.6 |
| J9 gain | 11.78 to 19.40 | 51.73 to 54.27 | 8.6 |
| Microphone port | 6.27 | 58.91 | 0.9 |
| J13 sync | 39.5 to 49.4 | 47.7 to 52.2 | top entry |
| Emitters | 32.55 to 66.35 | 77.60 to 88.40 | 2.29 |
| Bank capacitors | 14.5 to 24.8 and 74.1 to 84.4 | 86.85 to 97.15 | 10.5 |
| D5 ARMED, D3 15 V | 70.26, 68.95 | 46.40, 51.30 | lamps |
| RV1 trimmer | 27.75 | 47.10 | top adjust |

## Checked and found sound
- Outline 99.00 x 99.00 mm, four straight edges; the Gerber outline and the drill files match the board file.
- Mounting holes and their keep-outs (answer 1).
- Copper to edge everywhere (minimum 0.50 mm fill, 0.85 mm pads).
- J1 position against the library footprint's edge mark; peg holes and shell pads on the board.
- Camera sockets open outward; cable pinout the same for both.
- Emitter cone against every tall part.
- Radar: footprint against datasheet Fig. 3 (body, pin pitch, 7.42 mm corner distance, pin 1 side), beam orientation, nothing exposed under the cover, the module's overhang clears everything.
- Socket strips: rows 25.40 mm apart (y 2.50 and 27.90), 22 positions, pin 1 at the antenna end; the row order on the board (3V3 row at the bottom, GND/TX row at the top) is right for antenna left, USB right, parts up.
- Controller overhangs: antenna tip 10.3 mm from the radar; USB sockets 0.7 mm past the edge; nothing tall under either.
- Thermal relief on every ground through-hole pad.
- Clearances around J12, J10, J13, J9, RV1 for plugs, shunts and a screwdriver.

## Could not check
- **The two USB-C sockets on the controller relative to each other.** Their spacing is a property of the controller board, which is not in the files. The owner has the board: plug two cables in side by side. This takes a minute and is the only open part of question 2.
- **GCT's own drawing.** gct.co refuses automated fetches and a mirror (https://static.chipdip.ru/lib/295/DOC043295560.pdf) gave numbers without their labels. The edge position rests on KiCad's library footprint, which cites that drawing, and on GCT's product page.
- **JST's dimensions for the mated plug.** The PH data sheet (https://www.jst-mfg.com/product/pdf/eng/ePH.pdf) came through as text without the drawing. It lists "7.5 min." and "2 max." in the side-entry surface-mount layout, which I could not assign. So the room needed beside the board for the camera plugs (my estimate: 10 mm or more) and whether the plug rides clear of the 1.05 mm of board in front of the socket are LIKELY, not verified. Check with the first board.
- **Placement rotation and origin of J1, J4 and J5** in JLCPCB's preview. A half turn would put the socket openings inward; the pads would then not match, so the preview shows it.
- **Socket strip height.** J2 and J3 have no part number. All heights above assume 8.5 mm strips. 1x22 is an unusual length; a 1x40 strip cut down is the usual answer.
- **The underside of the controller board** (assumed bare) and its real width (28 mm assumed from 25.4 mm rows).
- **The enclosure, the camera mount and the 100 mm eye distance.** None is designed. The safety documents require the enclosure to keep faces 100 mm from the emitters; nothing on the board can provide that.
- **Wi-Fi performance** with the antenna 11 to 13 mm above this board's ground planes and 10 mm from the radar's metal cover.
