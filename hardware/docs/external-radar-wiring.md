# Radar board with a cable: build sheet

This sheet is for a K-LC2 module on its own small board, with a cable to the header of the module on the timing and strobe board of revision N (issue #621). The main board does not change. [Enclosure version 2](../enclosure/README-v2.md) holds the radar board.

Status: 31 December 2026. Design only. Not built, not measured.

![Wires between the main board and the radar board](../../software/docs/unit-geometry-study/radar-wiring.png)

## Pin table

Checked in the revision N board file and in the K-LC2 datasheet, revision 2.3.

| Pin | Function | Wire | On the main board |
| --- | --- | --- | --- |
| 1 | Q signal | Pair 1, coloured wire | 100 pF to ground, 1 uF into the amplifier |
| 2 | +5 V (4.75 V to 5.25 V) | Pair 2, coloured wire | Regulator U14, test point TP18 |
| 3 | I signal | Pair 3, coloured wire | 100 pF to ground, 1 uF into the amplifier |
| 4 | Ground | The striped wires of pairs 1, 2 and 3, and the shield | Ground |
| 5 | VCO | **NO WIRE** | 100 pF to ground |

Pin 5 changes the transmit frequency by 55 MHz for each volt. A wire on it can collect noise. The datasheet permits an open pin.

Seen from the front of the present unit (main board upside down), pin 1 is on the LEFT.

## WARNING: the plug must not go in the wrong way round

Pins 2 and 4 are symmetrical. A reversed plug puts +5 V and ground on the wrong pins and can destroy the module.
Block hole 5 of the main board header with a small piece of plastic. Cut pin 5 off the plug. A reversed plug then does not fit.

**This does not stop a plug that is moved by one pin.** The +5 V then goes to a signal pin of the module, and the module has no ground. Before EACH power-on, look at the plug: pins 1 to 4 are in holes 1 to 4, and no pin is outside the header. When all the tests pass, attach the plug with a small drop of hot glue.

The socket on the perfboard also has no key. The body of the module is BELOW the pin row, and it is inside the retainer.

## Parts

| Part | Quantity |
| --- | --- |
| K-LC2 (use a spare; keep the present one unchanged) | 1 |
| Double-sided perfboard, 2.54 mm, 50 mm x 70 mm x 1.6 mm, with tinned holes | 1 |
| Female header, 5 pins, 2.54 mm, body 8.5 mm high (measured by the owner) | 1 |
| Male header, 5 pins, 2.54 mm | 1 |
| Shielded Cat5e or Cat6 patch cable with stranded wires | 200 mm |
| Ceramic capacitors with leads: 100 nF (104), 100 pF (101), and 10 uF (106) for 16 V or more | 1 of each |
| Heat-shrink tube, cable ties | - |

## Assembly

Static: the module withstands only 250 V. Wear a grounded wrist strap. Keep the module in its bag until the last step. Do all soldering with the module NOT installed.

Before the soldering, make the four holes of the perfboard. Put the socket into the perfboard (not soldered), the module into the socket, and the retainer over the module. Mark the four holes of the retainer. Put the module back into its bag. Drill the holes with 3.2 mm and remove all metal particles. Keep the area below the frame of the retainer (48 mm x 42 mm) free of joints on the front, and a circle of 10 mm around each hole free on the rear.

1. Solder a 5-pin female header to the perfboard. The pin row must be horizontal in the unit (the 80 degree beam is then horizontal).
2. Solder 100 nF and 10 uF between pins 2 and 4, and 100 pF between pins 5 and 4. Keep them less than 10 mm from the header. If the 10 uF part has a polarity, its + goes to pin 2.
3. Cut 200 mm of cable. Keep the pairs twisted to 10 mm from their ends. Cut the fourth pair off. If each pair has its own foil, cut the foil back at the radar end and insulate it, as the shield.
4. Solder the cable to the perfboard as in the pin table. Do not connect the shield here: insulate it.
5. Attach the cable to the perfboard with a cable tie through two holes.
6. Solder the other end to a 5-pin male header with pin 5 cut off. Connect the shield to pin 4 here. Put heat-shrink tube on each joint.
7. Block hole 5 of the main board header.

Maximum cable length: 300 mm. This is a judgement, not a measured limit.

## Checks before power

USB-C power supply disconnected, module not installed, cable not connected to the main board.

1. Pin n of the plug to pin n of the socket, pins 1 to 4: less than 1 ohm.
2. Each pin of 1 to 5 to each other pin: no connection. (The meter can show a short beep or a changing value between 2 and 4 while the capacitor charges.)
3. Shield to pin 4: connected.

Then, with the module still not installed: SAFE shunt on J10 pins 1-2, connect the cable, connect the power.

4. Socket pin 2 to pin 4: +4.75 V to +5.25 V. **If it is negative or outside these limits, disconnect the power. Do not install the module.**
5. Socket pins 1, 3 and 5 to pin 4: less than 0.1 V. Pins 1 and 3 can start at approximately 2.5 V, because each has a capacitor of 1 uF to the amplifier. Keep the meter connected for 1 minute: the value must decrease to less than 0.1 V.
6. Disconnect the power. Wait until TP18 is below 0.1 V. Install the module with pin 1 on pin 1. Connect the power again. Measure pin 2 again: +4.75 V to +5.25 V.

## Noise test

Do test A with the present module on the main board, then test B with the wired radar, on the same day, with the same lamps and fans. Nothing moves in front of the unit.
The flash test needs the shunt of J10 on pins 2-3 (PARK). Before you move it, disconnect the power and make sure that all eyes stay 100 mm or more from the emitters. Put it back on pins 1-2 (SAFE) after the test.
Record with the command `dump 10`. The reference column is from 54 records of 30 December (noise before the swing, 1.1 kHz to 8 kHz).

| Test | Reference | Pass |
| --- | --- | --- |
| Noise, no flashes, 1.1 kHz to 8 kHz | I or Q: 536 and 778 counts RMS for the two channels | B is not more than 1.4 x A (3 dB), each channel |
| Interference lines above 1 kHz | None more than 3 dB above the noise | None more than 10 dB above the noise |
| Radar starts with no movement, 5 minutes | - | 0 |
| Flash spike, strobe on | 0.9 % of full scale (median) | Not more than 3 %, and gone 0.35 ms after the start of the flash |
| Hand moves toward the radar, then away | Direction -1 | The same sign as with the present module |

WARNING for the flash test: the infrared light is invisible. Keep all eyes 100 mm or more from the emitters. Do not change the strobe limits.

If B fails: first examine the shield connection and the twist, then make the cable shorter.
