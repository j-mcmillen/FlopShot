# rf-emc review: FlopShot timing and strobe board, rev M

Reviewer slice: interference inside the board and through its cables.
All positions are in mm from the top left corner of the board, front view.
Scripts used (all in this folder): `fp.py` (parts), `tr.py` (track lengths), `prox.py` (track adjacency),
`ant.py` (copper and parts at the antenna), `swd.py` (distances), `gnd.py` (ground pads and vias),
`plane.py` (ground sheet potential during a flash), `slot.py` and `map.py` (plane continuity).

## 0. Summary

Nothing here is a blocker. The board's own electrical isolation of the flash is good: the bank is behind 34 ohm,
the radar has its own RC filter and linear regulator, the flash loop lies on the front copper over two unbroken
planes, and the sensitive tracks are short. Three things are weaker than the documents say:

1. The flash does reach the radar signal, through the resistance of the ground planes, at a level near the
   calculated ball signal. The README's estimate of "around a microvolt" covers magnetic pickup only.
2. The radio is the larger threat to the radar. The radar chain has no RF filtering, sits 17 to 25 mm from a
   +20 dBm antenna, and has a gain of 101 after a diode mixer. The planned link is USB, so the cure is free:
   keep the radio off.
3. The firmware rules do not yet say that the radar and microphone must be masked around each flash, and one
   rule ("use the first change to low") is wrong for the main sequence, where flashes come before the impact.

## 1. Findings

### F1. MINOR, LIKELY: the flash puts a pulse into both radar channels through ground-plane resistance

Evidence
- The 15 A flash current enters the ground system at R23 pad 2 (37.98, 58.0) through three vias at
  (36.14, 56.9 / 58.0 / 59.1) and leaves at the bank capacitors C4 pad 2 (15.45, 92.0) and C3 pad 2 (83.45, 92.0).
- Each radar amplifier is single ended. Its input is referred to the module's ground pin A1.4 (11.21, 25.63).
  Its gain leg returns to ground somewhere else: C83.2 (37.25, 34.5) for Q, 26 mm from A1.4, and C87.2
  (17.85, 33.3) for I. Any voltage between those two ground points is amplified 101 times.
- Calculation (`plane.py`): finite-difference solution of a 99 x 99 mm resistive sheet, 15 A in at R23, 7.5 A
  out at each can. Two bounds for the sheet: all four copper layers in parallel (0.164 milliohm per square) and
  the two inner planes alone (0.49 milliohm per square). Assumed stack: 35 um outer copper (README), 17.5 um
  inner copper and about 0.2 mm front-to-plane spacing (JLCPCB's usual 4-layer stack, not stated in the files).

  | Quantity | 4 layers | inner planes only |
  |---|---|---|
  | A1.4 to C83.2 (Q channel), at the input | 43 uV | 129 uV |
  | Q channel at the converter (x101) | 4.4 mV | 13 mV |
  | A1.4 to C87.2 (I channel), at the input | 22 uV | 64 uV |
  | I channel at the converter (x101) | 2.2 mV | 6.5 mV |

- These are steady-state figures. The return current needs time to spread from under the strobe copper into the
  whole plane (a thin copper sheet lets the current pattern move at about 2Rs/u0, roughly 260 to 780 m/s here,
  so 12 to 37 mm in 47 us). Expect a third to a half of the table: roughly 1 to 6 mV in Q and half that in I,
  as a 47 us pulse per flash.
- Compare: the README's calculated ball signal is about 6 mV at the converter and the noise about 0.2 mV. The
  README says of strobe noise "I estimate the pickup at the amplifier input at around a microvolt". My magnetic
  estimate agrees with that (about 1 to 5 uV); the ground resistance path is 20 to 100 times larger.
- I and Q get different amplitudes, so I/Q processing does not cancel it. The converter delays it by 17.4/fs =
  363 us (TI PCM1808 datasheet) and its filter spreads it over roughly 1 ms.

Consequence. Not a self-trigger by itself, because the first flash always follows the radar trigger. It does
corrupt the Doppler record during the flash train (the club and ball speed data), and it will retrigger a naive
detector unless the firmware masks it.

Fix
- No new board: firmware. Disarm the radar detector from the first flash until at least 20 ms after the last
  (the 16 Hz high-pass needs that long). For speed data, cut out each flash from 0.3 ms to about 1.5 ms after
  its start (converter delay plus filter ringing) before any spectrum is taken.
- Next spin: return C83, C87, C89 and R97 to one small ground island tied to the planes only at A1.4, and place
  the amplifier so that island is short. A differential amplifier per channel does the same job.
- Confirm on the first board: scope TP19 and TP20 while flashing with nothing moving. A 47 us pulse of a few
  millivolts, larger on TP20 (Q), confirms it.

### F2. MINOR as long as the radio stays off, MAJOR if Wi-Fi or Bluetooth must run during capture. LIKELY: radio bursts will appear in the radar signal

Evidence
- Distances from the antenna outline (x 36.35 to 42.15, y 6.2 to 24.2, about 13 mm above the board; `swd.py`):

  | Item | Plan | 3-D |
  |---|---|---|
  | Radar module body edge (x = 26.8) | 9.6 mm | 11 mm |
  | Radar IF pins A1.1 (18.83, 25.63), A1.3 (13.75, 25.63) | 17.6, 22.6 mm | 20, 25 mm |
  | Open VCO pin A1.5 (8.67, 25.63) | 27.7 mm | 30 mm |
  | TP20, RAD_QA (39.75, 37.0) | 12.8 mm | 18 mm |
  | U12 MCP6022 (27.55, 37.7), its Q input pin 3 | 16.1, 14.3 mm | 20, 18 mm |
  | U13 PCM1808 (56.55, 38.2) | 20 mm | 23 mm |
  | U9 LM393 (27.75, 54.1) | 31 mm | 33 mm |
  | J9 gain header (15.6, 53.0) | 36 mm | 36 mm |
  | U11 LMV321 (12.21, 58.46) | 42 mm | 44 mm |
  | MK1 microphone (5.77, 58.9) | 46 mm | 48 mm |

- Field: the module's Wi-Fi output is 20.5 dBm typical (802.11b) and Bluetooth LE up to 20 dBm (Espressif
  ESP32-S3-WROOM-1 datasheet, tables 7-2 and 7-7). With E = sqrt(30 P G)/r and G = 2 that is about 120 V/m at
  20 mm and 55 V/m at 45 mm (order of magnitude only: 20 mm is at the edge of the near field).
- Radar input network: IF pin, then 20.9 mm (Q) or 15.6 mm (I) of track, C81 or C85 (1 uF), 4.4 or 4.2 mm of
  track, op-amp input. R88 and R92 (10 k) go to the bias node. There is no series resistor and no capacitor to
  ground at the op-amp inputs or at the module pins. The feedback networks are tight (RAD_QN 5.7 mm, RAD_IN
  5.8 mm) but C82 and C86 (100 pF) pass RF from the output tracks, including TP19 and TP20, straight to the
  inverting inputs.
- The K-LC2 has no IF amplifier (mixer conversion loss -8 dB, IF bandwidth 0 to 50 MHz, datasheet page 2), so
  2.4 GHz arriving on its IF pins reaches the mixer diodes as well as the op-amp.
- Op-amp rectification: TI report SNOA497 defines EMIRR and gives about 50 dB for a standard op-amp at 900 MHz
  (80 dB for a hardened one). The offset shift is Vrf^2 / 100 mV, reduced by the EMIRR. With 10 to 100 mV of RF at the input
  (20 to 40 mV is what 100 V/m induces on a 20 mm track 0.2 mm over a plane) the shift is 3 to 300 uV at the
  input, 0.3 to 30 mV at the converter. I could not open the MCP6022 datasheet (Microchip's site refused the
  fetch), so its real EMIRR is unknown.
- Shape: each packet (0.1 to 2 ms) becomes a step in both channels that decays through the 16 Hz high-pass.
  Beacons typically repeat about ten times a second, and advertising at a similar or faster rate. Against a 6 mV ball signal that is a false club detection
  waiting to happen: radar detects, cameras and strobe fire, nobody swung.
- Microphone chain: lower risk. The ZTS6117 has a built-in EMI filter (datasheet page 1), the amplifier is 44 mm
  away, input tracks are 1.5 mm and 4.0 mm, and the comparator input has R70 and C70 (10 k, 100 pF). Same
  arithmetic gives 0.03 to 3 mV at the comparator against a smallest window of +/-79 mV. The radio also loads
  the 3.3 V rail: R71 and R72 pass 8 % of any fast 3.3 V ripple to the comparator input (4 mV for 50 mV),
  still well inside the window.
- The project already lists "compare the noise of the radar signal with the radio on and off" as open. The new
  evidence is the absence of any RF filtering and the size of the estimate.

Fix
- No new board: the planned link is USB (software-overview.md). Make "radio never initialised" a firmware rule
  and write it in hardware-interface.md. If a radio is wanted later, allow it only while the radar detector is
  disarmed, and lower the transmit power.
- Possible by hand, small benefit (about 6 dB because of lead inductance): leaded 100 pF C0G capacitors on the
  back across A1 pins 3-4 (IF I to ground), 1-2 (IF Q to VCC) and 5-4 (VCO to ground).
- Next spin: 100 pF C0G at each IF pin and at the VCO pin; 470 ohm to 1 k in series with 100 pF to ground at
  each op-amp non-inverting input; 100 pF at U11 pin 1.

### F3. MINOR, geometry VERIFIED, effect SUSPECTED: the antenna sits over four solid ground layers and beside the radar module

Evidence (`ant.py`)
- Under the antenna outline the front fill, both inner planes and the back fill are solid copper (front 444 of
  444 sample points filled, inner planes 444 of 444, back 432 of 444). Twelve ground vias, no part and no signal
  track are under it. A +3V3 track on the back runs along y = 24.2.
- Around it: M3 hole H1 at (31.3, 5.0), its screw-head area reaching x = 34.8, 1.6 mm from the outline in plan;
  tooling hole TH3 (31.3, 12.5) at 4 mm; the radar module's metal body at 9.6 mm; C40 and C41 at 1.0 and 1.2 mm
  (under the controller board, not under the antenna).
- Espressif (ESP32-S3 hardware design guidelines, PCB layout, "Positioning a Module on a Base Board",
  https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32s3/pcb-layout-design.html):
  put the antenna outside the base board; if that is not possible, cut the base board away on both sides of the
  antenna and below it; keep at least 15 mm clear in all directions inside the housing. The keep-out figure's
  dimensions are in an image I could not read.
- Height: about 11 mm to the underside of the controller board (owner's figure) plus the two board thicknesses,
  so about 13 mm, or 0.11 wavelength. That is inside the 15 mm figure and inside the reactive near field
  (wavelength / 2 pi = 19.5 mm).

How much it matters. The controller board itself follows the rule (its antenna overhangs its own board). This
board adds a ground sheet 13 mm behind the antenna. Image theory for a current parallel to a ground sheet gives
a field factor 2 sin(2 pi h / wavelength) = 1.24 straight out of the board face and a null along the board
plane; the antenna is also detuned. My expectation is a radio that works across a room, a few decibels worse
than the bare controller board, weakest toward anything behind or level with the board. Not measured.

Fix
- No new board: none needed if the radio is unused (F2).
- Next spin, if a radio is wanted: remove copper on all four layers under the antenna outline plus about 5 mm,
  or move the controller so the antenna overhangs an edge, and move H1.

### F4. MINOR (documents and firmware), VERIFIED as a conflict in the documents: sensor masking around the flash is not specified, and the 0.3 ms hold-off does not provide it

Evidence
- system-overview.md section 5: the radar triggers, the strobe flashes two or more times, and "the microphone
  gives the time of the impact". So flashes precede the impact.
- hardware-interface.md section 5.1: "Use the first change to low. Then ignore the pin until the shot is
  complete." Any comparator output during a flash would be taken as the impact time.
- What the hold-off does: U5 (R35 30 k, C34 10 nF) blocks a new flash for about 0.3 ms after one ends. It bounds
  the duty cycle of the emitters and the light dose. It gates nothing on the microphone or the radar.
- What outlasts it: the converter's 363 us delay plus about 1 ms of filter ringing (F1); the microphone
  amplifier's recovery (C76 with R87 is 0.47 ms; C77 with R86 is 1 ms at the 100 step).
- Electrical coupling into the microphone chain is small but not zero (`plane.py`): at the 100 step the ground
  drop between MK1 (4.81, 58.9) and the gain-leg ground J9.2 (15.59, 53.0) is 0.16 to 0.47 mV, which is 14 to
  41 mV at the comparator (steady-state upper bound) against a smallest window of +/-79 mV (RV1 at minimum;
  +/-0.85 V at maximum). At the 22 step 3 to 9 mV, with no shunt under 2 mV. The comparator's own reference
  grounds C71.2 and C72.2 sit 1.5 to 3 mm from the R23 vias and move 0.6 to 2.7 mV against the input reference,
  which is harmless.

Fix (no new board): in hardware-interface.md, replace the rule with: ignore MIC_TRIG_N from each flash start
until 1.5 ms after it; take the first low outside those windows; record whether the pin was low inside a
window. Add the radar masking from F1. On the first board, scope TP15 and TP16 while flashing in a quiet room
at each gain step with RV1 at minimum.

### F5. NOTE, SUSPECTED: the microphone may respond to the infrared flash itself

- MEMS microphones give an electrical output when modulated light reaches the die or diaphragm through the
  sound port; a 980 nm infrared laser limited to 5 mW injected voice commands into a smart speaker (Sugawara et al., "Light Commands",
  https://arxiv.org/pdf/2006.11946). The ZTS6117 datasheet says nothing about light.
- MK1 is a top-port part at (5.77, 58.9), 35 mm from the nearest emitter D21 (34.45, 79.5), facing the same way
  as twelve emitters of about 21 W/sr (README figure), with an opening in the enclosure above the port
  (hardware-design.md). Direct light is at 90 degrees to the beam, but a window, the mat or the ball returns
  some of it.
- Confirm: flash with and without opaque tape over the port and compare TP15. If it shows, shade the port with
  a short tube or put the microphone opening behind a baffle; firmware masking (F4) covers the rest.

### F6. NOTE: camera cables

- VERIFIED from the camera datasheet (sections 2.3 and 2.4): the trigger input is an optocoupler LED and the
  strobe output is a TLP281 optocoupler. So J4 and J5 pins 2 and 4 do not join this board's ground to the
  camera's USB ground, and the cameras add no ground loop. Check once with a meter: no continuity between
  FSIN- or STROBE- and the camera's USB shell.
- Build each cable as two twisted pairs: pins 1 and 2 (trigger and return), pins 3 and 4 (strobe and return).
  In a flat or loose 4-wire cable the trigger edge couples into the strobe wire, which is a 4.7 k node: about
  1 V for 0.3 us with 20 pF between the wires and 40 pF to ground (estimate for 0.5 m). On the board the same
  pair of nets (FSIN_A_CMD and STB_A) run 0.7 mm apart for 39.6 mm, which adds only about 30 mV.
- Protection on the pins: none on the trigger pins (R51 and R52 are 0 ohm, straight to GPIO17 and GPIO11);
  4.7 k and 1 k on the strobe pins; 470 ohm on J13; the TVS D2 on the 15 V rail; the USB-C shell tied straight
  to ground. A static discharge into a camera cable goes into the controller pin. The controller board is
  socketed and replaceable, so this is a note, not a fault. Touch the board's ground before plugging cables.

### F7. NOTE, SUSPECTED: class 2 ceramics at the input of the radar amplifier

C81 and C85 (1 uF X5R) carry about 2.5 V across them and feed a gain of 101; C83 and C87 (10 uF X5R) sit in the
gain legs with 2.5 V across them. Class 2 ceramics under bias turn board vibration into voltage. The README
already flags this for C77 in the microphone amplifier; the radar amplifier has the same parts at a more
sensitive point. The shock of the impact arrives after the radar trigger but during the ball-speed record.
Confirm with a tap test on TP19 and TP20. Next spin: film or C0G parts with larger resistors.

### F8. NOTE: ground paths through the USB cables, and the radar supply at less than 15 V

- The flash current does not leave the board: its source and sink are both on it. During a flash the connector
  ground pins differ by 0.1 to 1.3 mV (`plane.py`: camera A to camera B 0.4 to 1.3 mV, USB-C input to controller
  ground pin J2.22 0.3 to 0.9 mV). The only flash current in a cable is the bank recharge through the USB-C
  input: about 0.35 V / 34 ohm = 10 mA per flash, decaying over 69 ms.
- The 15 V input and the controller's USB cable join grounds on this board. If the 15 V comes from a port on
  the same computer, dock or monitor, that is a loop; its current crosses the right edge of the board (J1 at
  (92, 60) to J2.22 at (96.9, 27.9)), away from the radar and microphone on the left. A separate wall charger
  avoids the loop.
- The radar's immunity to the 15 V rail depends on U14 staying in regulation (dropout 2 V typical, ST L78M
  datasheet). At 15 V it has margin. If the charger settles on 12 V and the module draws its maximum 65 mA, U14
  has 6.4 V at its input; at 9 V it is out of regulation at any current. The module then sees the rail's ripple
  with only its own 25 dB of rejection. Treat "D3 off" as "radar data invalid".

## 2. Checked and found sound

- **Radar supply path from the flash (calculated).** Bank droop 15 A x 47 us / 2020 uF = 0.35 V; recharge step
  10 mA through R2 and R3; rail dip about 10 mV for 1 ohm of source, fuse and diode; R98 with C99 (corner about
  230 Hz); 78M05 rejection 62 dB at 120 Hz (ST datasheet); module rejection 25 dB; gain 101. Result: under
  0.1 mV at the converter. The 78M05's own noise (40 uV, 10 Hz to 100 kHz) adds about 0.1 mV at the converter
  against about 0.4 mV from the module (31 nV/rtHz).
- **Flash loop and emissions.** The loop is front copper over In1; both inner planes are 99.4 % filled under the
  strobe block (x 12 to 88, y 55 to 97) and 96 % over the board, with copper between every pair of socket pins
  (`slot.py`, `map.py`). Magnetic pickup at the radar input from the edges: about 1 to 5 uV after the 16 kHz
  filter, in line with the README. Gate drive track 12.2 mm; driver decoupling C21 and C20 within 5 mm of U1.
- **Capacitive coupling from the switched node /SW.** Nearest sensitive copper is MIC_IN at 3.3 mm (28.6, 64.4);
  under 1 mV on a +/-79 mV window. No radar input, amplifier or converter-input net is within 12 mm of /SW, VBANK, the gate or the sense node.
- **Comparator layout.** MIC_IN runs 0.7 mm from its own output MIC_TRIG_N for 8 mm and from FSIN_A_CMD for
  6 mm: about 1 mV each.
- **Limiter under the controller board.** RC1 is 4.7 mm of track, RC2 4.8 mm, each with a 10 nF C0G to ground
  within 5 mm, so they are low impedance for anything fast. A 5 V edge 8 mm above couples a few femtofarads:
  microvolts on 10 nF, where 12 mV would be needed to move the 47 us limit by 1 %. A false flash needs a rising
  edge on FLASH_CMD (10 k to ground, 100 ohm from the pin) with ARM high (10 k to ground); the worst crosstalk
  I find is about 80 mV (ARM beside FLASH_CMD for 9.6 mm, ARM beside GATE_LOGIC for 22 mm). Keep the planned
  check at TP8 with the radio on; I expect no change.
- **I2S master clock.** GPIO7 pin, 3.4 mm, R100, 5.7 mm, U13. As short as it can be.
- **Radar module surroundings.** Datasheet 2.3 gives no supply-filter or keep-clear requirement beyond 4.75 to
  5.25 V and the 25 dB figure. The wide 80 degree beam lies along the pin row, so it points along the board's
  x axis toward the controller board, which starts about 67 degrees off the radar's axis: outside the beam, and
  it does not move. Keep cables from hanging in front of the board face: a moving cable is a Doppler target.
- **Radio into the microphone and comparator:** low risk (F2).

## 3. Could not check

- MCP6022, LMV321, LM393, 74LVC1G123, UCC27511A and AOD4184A datasheets were not opened (Microchip refused the
  fetch; the others were not needed for a rating). The EMIRR of U11 and U12 and the strobe edge times (taken as
  10 to 30 ns) are assumptions.
- The dimensions in Espressif's antenna keep-out figure (image only).
- JLCPCB's inner copper weight and layer spacing (assumed 17.5 um and 0.2 mm). F1 and F4 scale with them.
- The controller board clone: what is on its underside, its regulator type, how its 3.3 V rail behaves during
  transmit bursts.
- Real antenna performance, the enclosure, any window in front of the radar or the emitters.
- The effect of the ESP32-S3's fractional master clock (13 + 1/48 divider, so about 6 ns of period jitter) on
  the PCM1808's noise floor. The signal needs only about 70 dB, so I expect it to be adequate.
- The resistance of F1 and of the charger and cable, which set the 15 V dip.

## 4. Sources

- RFbeam K-LC2 datasheet rev 2.3 (uploaded file), pages 2 to 4.
- Innomaker U20CAM-9281M datasheet (uploaded file), sections 2.3, 2.4.
- ZillTek ZTS6117 datasheet (uploaded file), page 1.
- Espressif ESP32-S3 hardware design guidelines, PCB layout: https://docs.espressif.com/projects/esp-hardware-design-guidelines/en/latest/esp32s3/pcb-layout-design.html
- Espressif ESP32-S3-WROOM-1 datasheet: https://documentation.espressif.com/esp32-s3-wroom-1_wroom-1u_datasheet_en.pdf
- ST L78M datasheet: https://www.st.com/resource/en/datasheet/l78m.pdf
- TI PCM1808 datasheet: https://www.ti.com/lit/ds/symlink/pcm1808.pdf
- TI SNOA497 (AN-1698), EMI-hardened op-amps: https://ti.com/lit/pdf/snoa497
- Sugawara et al., Light Commands: https://arxiv.org/pdf/2006.11946
