# Enclosure, version 1

This document is for the first enclosure of FlopShot. [Enclosure version 2](README-v2.md) is a new design with other positions of the cameras and with the radar module on its own board (issue #621). It is not built.
Version 1 is an open frame. It has no front cover.
It holds the timing and strobe board and the two cameras in a fixed position. You put it on the ground.

![The frame with the board and the two cameras](enclosure-v1-front-iso.png)

## Status

The board of revision N exists and is in use since 26 December 2026. No person recorded a measurement of its dimensions.
The owner printed the camera bar of revision 2 and installed the two cameras in it. A camera calibration measured the arrangement of these cameras on 12 December 2026 (section "Measured arrangement").
The owner printed camera bar revision 3 and tower revision 2 (issue #282) with no change, and uses them with the board of revision N (told by the owner on 31 December 2026). The shots of 29 and 30 December 2026 come from this unit. No person recorded a measurement of the dimensions of these two printed parts.
In revision 3 the board is on the camera bar, upside down, with the emitters level with the cameras. The camera mounts are the same as in revision 2.
The dimensions of the board come from the KiCad file of revision N. The script reads the positions from this file.
Revision O of the board (150 mm x 100 mm, second layout of 18 December 2026) does not fit camera bar revision 3. It needs a new camera bar (issue #321). On that bar, revision O mounts the right way up: its emitters are at the top edge, J4 (CAM A) on the right and J5 (CAM B) on the left, seen from the front. The board README (section "Second layout") gives the positions and the requirements for the new bar. This script is not changed.
The dimensions of the camera come from the drawing in the manual of the Innomaker U20CAM-9281M.
The positions of the cameras come from [the camera geometry study](../../software/docs/camera-geometry-study.md), section 13 (requirements E1 to E4 and E10). Revision 1 of the camera bar had a baseline of 200 mm and is not in this folder.
A screw M2 goes through the holes of the camera of the owner and a screw M3 does not (11 December 2026).

**After the cameras move to this bar, do the camera calibration again (issue #283).** The calibration of 12 December 2026 is for the cameras on camera bar revision 2.

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. VERSION 1 HAS NO FRONT COVER. IT DOES NOT KEEP THE EYES OF PERSONS AND ANIMALS 100 MM FROM THE EMITTERS. READ [THE SAFETY DOCUMENT](../../docs/safety.md). DO NOT USE VERSION 1 WHERE CHILDREN OR ANIMALS CAN COME NEAR THE UNIT.**

**WARNING: IN REVISION 3 THE EMITTERS ARE 130 MM ABOVE THE GROUND, LEVEL WITH THE CAMERAS, AND THEY POINT LEVEL TO THE FRONT. THIS IS THE HEIGHT OF THE EYES OF A CRAWLING CHILD, A PET OR A PERSON WHO KNEELS NEAR THE UNIT. IN REVISION 2 THE EMITTERS WERE 20 MM TO 28 MM ABOVE THE GROUND, BEHIND THE EDGE OF THE MAT. KEEP THE EYES OF PERSONS AND ANIMALS 100 MM OR MORE FROM THE EMITTERS ([SAFETY DOCUMENT](../../docs/safety.md), SECTION 2). IF A FAILURE KEEPS THE EMITTERS ON, THE RADIATION CAN BE DANGEROUS TO THE EYES AT LESS THAN 77 MM (SECTION 2.1). DO NOT LOOK INTO THE EMITTERS FROM THE FRONT OF THE UNIT.**

## Parts

| File | Part | Quantity |
| --- | --- | --- |
| `enclosure-v1-camera-bar-r3.stl` | Camera bar, revision 3: holds camera A, camera B and the board | 1 |
| `enclosure-v1-tower-r2.stl` | Tower, revision 2: base, rear wall, gussets. It holds the bar. It has loops and slots for cable ties | 1 |
| `insert-test-coupon.stl` | Small part to test the holes for the inserts | 1 |
| `enclosure-v1-camera-bar-r3.step`, `enclosure-v1-tower-r2.step` | The same parts for a CAD program | - |
| `enclosure-v1-assembly.step` | Bar revision 3 and tower revision 2 with models of the board, its parts, its leads, the plugs and the cameras | - |
| `enclosure-v1-front-iso.png`, `enclosure-v1-rear-iso.png`, `enclosure-v1-front.png`, `enclosure-v1-top.png` | Pictures of the assembly (the script makes them with `--render`) | - |
| `make_enclosure.py` | Python script that makes the files above | - |
| `enclosure-v1-camera-bar-r2.stl`, `.step` | Camera bar, revision 2 (the earlier unit of the owner) | - |
| `enclosure-v1-tower.stl`, `.step` | Tower, revision 1 (the earlier unit of the owner): the board is on the tower | - |

- The script of this commit makes only camera bar revision 3 and tower revision 2.
- The files of camera bar revision 2 and tower revision 1 come from commit 6dbb457 (the script of that commit makes them). Keep them until the parts of revision 3 are printed and the cameras are calibrated on them (issue #283).
- Use bar revision 3 only with tower revision 2, and bar revision 2 only with tower revision 1. The screw positions and the board supports are different.

The two cameras and the board are on one part. Thus the position of camera B relative to camera A, and the position of the strobe relative to the cameras, do not change when you remove the bar from the tower, if the bar is flat. A printed bar that is not flat can bend a little when you screw it on, so calibrate again after you install it (see "Use").

## Geometry

| Parameter | Value | Name in the script |
| --- | --- | --- |
| Distance between the optical centres of the cameras (baseline) | 250 mm (E1) | `BASELINE` |
| Optical centre | 10 mm in front of the rear face of the camera board (first value of the study) | `OPTICAL_CENTRE_DEPTH` |
| Height of the optical centres above the ground | 130 mm | `LENS_HEIGHT` |
| Turn of each camera toward the centre | 11.77 degrees. The two optical axes cross 0.60 m in front of the centre of the baseline (E3). | `CONVERGE_DIST` |
| Tilt of each camera | 0 degrees: the cameras are level (E3) | `PITCH` |
| Board | On the camera bar, vertical, turned 180 degrees in its plane (upside down). The parts side is to the front. Centred between the cameras. | `PCB_X` |
| Height of the board | The centre of the two emitter rows is at `LENS_HEIGHT`. It is 16.0 mm below the top edge of the turned board. Thus the board is from 47.0 mm to 146.0 mm above the ground. | `PCB_TOP_Z`, `PCB_BOTTOM_Z` |
| Space behind the board | 8 mm from the front face of the bar plate. A pocket 2 mm deep in the plate is behind the radar pins. | `PCB_STANDOFF`, `RELIEF_DEPTH` |
| Space in front of the board | 18 mm for the parts (the controller board with a plug: about 17.5 mm). The front of this space is 3.7 mm behind the front face of the lenses. | `PCB_PARTS_H` |
| Size of the camera bar | 300 mm x 121 mm (x 16.5 mm) | - |
| Size of the assembled frame | 300 mm x 110 mm x 151 mm (width x depth x height) | - |

Positions that the script calculates from the KiCad file (x to the right seen from the front, z above the ground):

| Item | x | z |
| --- | --- | --- |
| Board edges | −49.5 mm to 49.5 mm | 47.0 mm to 146.0 mm |
| Centre of the emitter rows (D10 to D21) | 0.05 mm | 130.0 mm (rows at 126.5 mm and 133.5 mm) |
| Radar module A1 (footprint turned 180 degrees): pin row / centre of the module | 30.7 mm to 40.8 mm / 35.8 mm | 72.6 mm / 61.1 mm (module 48.9 mm to 73.9 mm) |
| J4 (CAM A) | 44.1 mm (camera A side) | 122.5 mm |
| J5 (CAM B) | −44.0 mm (camera B side) | 122.5 mm |
| J1 (USB-C, 15 V) | −46.3 mm (left edge) | 104.0 mm |
| Controller board (J2, J3), USB end at the left edge | to −47.4 mm (last pin) | 49.5 mm to 74.9 mm (the two socket rows) |

- **The strobe position** (the centre of the two emitter rows, on the front face of the board) relative to the centre of the baseline: x = 0.1 mm, y = +8.2 mm (8.2 mm behind the optical centres), z = 0.0 mm. The strobe is level with the baseline. The analysis uses this position. This position is on the front face of the board. The emitting surface of the emitters is a few millimetres farther to the front. Issue #283 measures it on the unit.
- The camera geometry study did not calculate this strobe position. It used a strobe 50 mm above the baseline (E6, first value) and, in section 19, a strobe 100 mm below the baseline (camera bar revision 2 with tower revision 1).
- If the optical centre is 22.3 mm in front of the camera board (a calculation of the study, section 13.1), the strobe is 20.2 mm behind the optical centres.
- Camera B is on the left, seen from the front. Camera A is on the right. For a right-handed player, camera B is then on the side of the target (E2). The analysis uses the nominal mounting only if camera B is on that side.
- The study gives a height of 100 mm above the mat (E4). The bar holds the optical centres 130 mm above the ground. This is 100 mm above a mat that is 30 mm thick, when the unit is on the floor.
- If the unit is at the level of the top of the mat, the height is 130 mm. The study gives a pass at 100 mm and a fail at 200 mm for the view of the calibration fixture at 0.5 m. No calculation exists for 130 mm. To change the height, change `LENS_HEIGHT` and the bar. The board moves with the cameras.
- The pin row of the radar module A1 is 72.6 mm above the ground (revision 2: 81.4 mm). The footprint of A1 is turned 180 degrees on the board. Thus, on the turned board, the module is below its pin row (z = 48.9 mm to 73.9 mm). The centre of the module is approximately 61 mm above the ground (revision 2: approximately 93 mm, above its pin row). The antenna is thus approximately 32 mm lower than in revision 2. The module also moves approximately 71.5 mm to the side, toward camera A (centre x = +35.8 mm; revision 2: −35.8 mm). With a mat of 30 mm, the centre of the module is approximately 31 mm above the top of the mat (revision 2: approximately 63 mm). These values come from the KiCad file with the rotation of the footprint. Issue #284 examines the radar at this position.

## Connections

- Connect camera A to J4 and camera B to J5. The firmware has a different trigger pin and a different strobe input for each camera.
- With the board upside down, J4 is on the right edge of the board, on the side of camera A, and J5 is on the left edge, on the side of camera B. The two camera cables do not cross.
- Each camera cable goes from the connector of the camera, in front of the bar plate and between the two rims, to J4 or J5. The distance is approximately 70 mm (from the model, not measured). A cable of 300 mm fits: tie the extra length to the slots near the camera. A shorter cable is possible. Measure it on the unit before you make it.
- The USB-C socket J1 (15 V) and the USB sockets of the controller board are on the left edge of the board. The script keeps a box free for each plug and the first 30 mm of its cable (plug 12.5 mm x 6.5 mm x 25 mm). The smallest gap from these boxes to a part is 1.75 mm (J1 cable to the bottom rim of the bar). The bottom rim is lower (11 mm in place of 14 mm) from x = −80 mm to x = −55 mm for the plug of J1.
- The USB cable of each camera goes through the opening in the bar to the rear of the bar.
- On camera bar revision 3 the board is upside down. Seen from the front, the red lamp IR ON (D8) is to the right of the emitters and below them (x = 23.1 mm, z = 119.2 mm). All the silkscreen text is upside down. On J10, the SAFE position (pins 1-2) is the two pins nearer the centre of the board (pin 1 at x = −41.9 mm, pin 3 at x = −46.9 mm).

## Cable ties

Use cable ties of 5 mm width or less. All slots are 8 mm x 3 mm.

![The rear of the frame with the loops and the slots](enclosure-v1-rear-iso.png)

| Where | Slots | Use |
| --- | --- | --- |
| Bar, near camera A (x = 98 mm) and camera B (x = −98 mm), z = 120 mm | 1 pair each | The cable of the camera near the camera: in front of the plate (trigger and strobe cable) or behind it (USB cable). Tie the extra length of a 300 mm cable here. |
| Bar, near J4 (x = 72 mm) and J5 (x = −72 mm), z = 120 mm | 1 pair each | The camera cable after the plug and its wires (26 mm from the board edge) |
| Bar arms, next to the tower (x = 62 mm and x = −62 mm), z = 135 mm | 1 pair each | The cables on the rear of the bar, before they cross a gusset to the loops of the tower |
| Wing of the bar, left of the tower (x = −67.5 mm), z = 100 mm | 1 pair | The cable of J1, on the rear face of the wing |
| Wing of the bar, left of the tower (x = −67.5 mm), z = 62 mm | 1 pair | The USB cable of the controller board, on the rear face of the wing |
| Rear face of the tower wall, centre, z = 135, 100, 65 and 30 mm | 4 loops | The bundle of all the cables, down the rear of the tower |
| Base, rear, x = ±8 mm, y = 46 and 66 mm | 2 pairs | The bundle, where it goes to the rear, to the computer |
| Base, x = ±20 mm, y = 58 and 66 mm | 2 pairs | As in revision 1 |

The path of the cables:

1. Camera trigger and strobe cables: from each camera to J4 or J5 on its own side, in front of the bar plate. Tie each cable near the camera and near J4 or J5.
2. Camera USB cables: from each camera through the opening in the bar to the rear. Tie each cable behind the bar near the camera and at the slots on the arm next to the tower (x = ±62 mm). Then cross the gusset near its top and go to the top loop of the tower.
3. USB cables of the board (J1 and the controller board): from the left edge of the board to the left for approximately 55 mm, then turn to the rear, around the left edge of the wing. The plug of J1 is in front of the wing and the slots are on the rear face. Make a wide loop for the J1 cable below the camera B arm, to the left of the wing. Do not bend the cable sharply around the edge of the wing. Tie the cables on the rear face of the wing. Then cross the left gusset near its top (tie the cables at the slots on the left arm, x = −62 mm, if necessary) and go to the top loop or to the second loop of the tower.
4. All the cables: down the rear of the tower through the four loops, as one bundle. Then on the base to the rear, through the two pairs of slots at x = ±8 mm, to the computer and to the power supply.

A pull on the bundle at the rear of the base does not pull the connectors.

## Measured arrangement

These values are for camera bar revision 2. Do the calibration again on revision 3 (issue #283).

Two camera calibrations of the printed camera bar of revision 2 gave these values on 12 December 2026 (issue #75; each: 20 pairs of frames of the printed calibration target, square 23.90 mm measured with a caliper). The first was in room light without the 850 nm filters. The second was with the 850 nm filters and a continuous infrared lamp, after the owner set the focus of the two lenses; issue #219 has its values with all digits. The table gives the second calibration. The standard deviation is in brackets.

| Parameter | Measured | Design |
| --- | --- | --- |
| Baseline | 245.4 mm (0.03); room light: 245.6 mm (0.3) | 250 mm |
| Turn of each camera toward the centre | 11.7 degrees (camera A) and 10.7 degrees (camera B); room light: 12.0 and 10.8 degrees | 11.77 degrees |
| The two optical axes cross | 0.62 m in front of the baseline | 0.60 m |
| Tilt of each camera | 0.1 degree down and 0.0 degree (one view of the target on its holder, room light) | 0 degrees |
| Height of the optical centres above the ground | 123 mm and 127 mm (the same view) | 130 mm |

- The baseline is 4.6 mm less than the design. A possible cause is the value `OPTICAL_CENTRE_DEPTH` (10 mm, first value): with a turn of 11.77 degrees, an optical centre that is 11.3 mm farther to the front gives 4.6 mm less baseline. This is a calculation. No person measured the position of the optical centre.
- The arrangement did not change between the two calibrations: the baseline agrees to 0.2 mm and the turns to 0.3 degrees.
- The analysis must use the measured values of the camera calibration, not the design values.

## Hardware

| Item | Quantity | Use |
| --- | --- | --- |
| Heat-set insert M3 | 8 | All in the bar: 4 in the posts for the board, 4 in the rear face for the tower screws |
| Heat-set insert M2 | 8 | 4 for each camera |
| Screw M3 x 6 | 4 | Board to bar. A nylon screw is better at H1, near the antenna. |
| Screw M3 x 8 | 4 | Tower to bar, from the rear |
| Screw M2 x 5 | 8 | Cameras |
| Cable tie, 5 mm wide or less | approximately 16 | See "Cable ties" |

The tower of revision 2 has no inserts.

The holes of the camera are 2.1 mm in diameter (manual of the camera). An M3 screw does not go through them. Thus the cameras use M2 screws and M2 inserts.
The 3D model of the manufacturer shows holes of 3.0 mm. This is not correct for the camera of the owner.

| Hole for an insert | Diameter in the model | Applicable insert |
| --- | --- | --- |
| M3 | 4.0 mm (`M3_INSERT_HOLE_D`) | Outside diameter 4.5 mm to 4.6 mm |
| M2 | 3.2 mm (`M2_INSERT_HOLE_D`) | Outside diameter 3.5 mm to 3.6 mm |

Print the test coupon first. Install one M3 insert and one M2 insert in it.
If an insert is loose or does not go in, change the diameter in the script and make the files again.

## Print

1. Use PETG or PLA. A matte black material decreases reflections of the strobe.
2. Tower: print it upright, with the base on the print bed. Supports are not necessary. The loops on the rear of the wall have a chamfer below them.
3. Camera bar: print it with the flat rear face on the print bed. The camera supports and the posts for the board point up. Supports are not necessary. The only bridges are the ends of the four insert holes in the rear face (4 mm).
4. The camera bar is 300 mm long and 121 mm wide at the centre. On the Bambu Lab P1S (print bed of 256 mm x 256 mm), put it on the diagonal from the rear left corner to the front right corner (E10): camera A end to the rear left, camera B end to the front right, the central plate to the rear right corner. Then the front left corner, where the printer cannot print (18 mm x 28 mm), stays free. With a margin of 5 mm at each edge, 4.1 mm stay. Do not use a brim.
5. Use a layer height of 0.2 mm, 4 perimeters and 20 % infill or more.

## Assemble

Do the steps in this sequence.

1. **Inserts.** Install the four M3 inserts in the rear face of the camera bar, and the four M3 inserts in the posts for the board (from the front). Install the eight M2 inserts in the camera supports. Hold the soldering iron in line with the hole. Each insert must be level with the face or a little below it.
2. **Board on the bar.** Turn the board upside down: the emitters at the top, J1 and the USB end of the controller board on the left (seen from the front). Put the board on its four posts. Install four M3 x 6 screws (nylon at H1). Do not tighten them with force. Three round pads behind the board have no screw: two behind the sockets of the controller board and one behind the radar module. They hold the board when you push the controller board into its sockets.
3. **Cameras.** Install each camera with four M2 screws. The side with the STROBE and FSIN holes is up. Connect the camera cable to the camera before you install it.
4. **Bar on the tower.** Put the rear face of the bar on the front face of the tower wall. The tops are level. Install four M3 x 8 screws from the rear of the tower. A screwdriver can reach the screws with the board installed.
5. **Cables and cable ties.** Put the shunt on J10 pins 1-2 (SAFE) or disconnect the USB-C power supply before you work on the cameras, the lenses, the filters or the cables. Connect camera A to J4 and camera B to J5. Connect the USB cables. Attach the cables with cable ties as the section "Cable ties" tells.
6. **Calibration.** Put the shunt on J10 pins 1-2 (SAFE) or disconnect the USB-C power supply before you work on the cameras, the lenses, the filters or the cables. Do the camera calibration again (issue #283).

If the image of a camera is upside down, set the rotation of this camera to 180 in the settings of the capture app. If the image is turned by 90 degrees, remove the camera, turn it and install it again. The four holes are in a square.

## Use

- Put the unit on the ground, 0.5 m to 0.7 m from the ball, with the front to the ball.
- Do the camera calibration after you install the cameras, and again each time you loosen a camera screw.
- Do the camera calibration again each time you remove the bar from the tower. A bar that is not fully flat can bend a small quantity when you screw it on the tower, and this can change the turns of the cameras.
- Put the shunt on J10 pins 1-2 (SAFE) or disconnect the USB-C power supply before you work on the cameras, the lenses, the filters or the cables.
- Rubber feet below the base prevent movement. The base has four holes of 4.5 mm for screws or pins. The cable ties below the base need the space of the rubber feet.

## Change the dimensions

1. Open `make_enclosure.py`.
2. Change the values in the section `PARAMETERS`.
3. Run `python3 make_enclosure.py` (add `--render` for the pictures). The script needs `cadquery`, `trimesh` and `shapely`. It reads the board of revision N, `../timing-strobe-board/archive/rev-N/timing-strobe-board.kicad_pcb`. The project folder holds revision O, which does not fit this enclosure.
4. The script makes the files again and does the checks. A check that fails stops the script with an error.

The checks of the script (77 checks in this commit; all pass):

| Check | Result (this commit) |
| --- | --- |
| Each part is one valid solid; each STL file is watertight and one body | Pass |
| The board, its component envelope, its leads behind the board (radar pins 4.6 mm, the other through-hole leads 3.0 mm), the USB plugs and the plugs of the camera cables do not touch the bar, the tower or the cameras | Pass. Smallest gap 1.12 mm (the leads of J10 to the post at H2) |
| View of each camera (a pyramid of 25.0 degrees x 16.2 degrees about the turned axis, to 2 m): no part of the bar, the tower, the board, its envelope or the plugs is in it | Pass. Smallest margin 45.8 degrees (the component envelope) |
| The camera ends of the bar (x beyond ±104 mm) are the same as `enclosure-v1-camera-bar-r2.step` | Pass (difference 0.0000 mm³) |
| The camera geometry: baseline, turn, crossing point, E2 | Pass |
| The posts, the three support pads, the bar screws and the space for a screwdriver behind each bar screw. Each support pad is 1 mm or more from each through-hole pad and lead (in the plane of the board) | Pass. Smallest distance 4.50 mm (pad 1 to J3 pin 20) |
| The slots are open, the tower does not close the rear of a slot, and each slot is at 2 mm or more from a post, a pad, a screw boss or a camera support | Pass (16 slots) |
| The camera bar fits the bed of the P1S (5 mm margin, front left area) | Pass. 4.15 mm spare |
| No downward surface steeper than 50 degrees from the vertical, except bridges shorter than 10 mm | Pass. Longest bridge 4.0 mm |

## Later

- A front cover that keeps the eyes 100 mm from the emitters.
- Seats for the 850 nm filters in the front cover.
- The measured size of the camera board and the real place of its optical centre (open item O8 of the study).
- The height of the cameras for the real mat.
