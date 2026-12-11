# Enclosure, version 1

This folder contains the print files for the first enclosure of FlopShot.
Version 1 is an open frame. It has no front cover.
It holds the timing and strobe board and the two cameras in a fixed position. You put it on the ground.

![The frame with the board and the two cameras](enclosure-v1-front-iso.png)

## Status

No person printed the parts at this time. No person measured the board or the cameras.
The dimensions of the board come from the KiCad files of revision N.
The dimensions of the camera come from the drawing in the manual of the Innomaker U20CAM-9281M.
The camera geometry study (issue #74) is not complete. Thus the positions of the cameras are first values.

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. VERSION 1 HAS NO FRONT COVER. IT DOES NOT KEEP THE EYES OF PERSONS AND ANIMALS 100 MM FROM THE EMITTERS. READ [THE SAFETY DOCUMENT](../../docs/safety.md). DO NOT USE VERSION 1 WHERE CHILDREN OR ANIMALS CAN COME NEAR THE UNIT.**

## Parts

| File | Part | Quantity |
| --- | --- | --- |
| `enclosure-v1-tower.stl` | Tower: base, rear wall and the four supports for the board | 1 |
| `enclosure-v1-camera-bar.stl` | Camera bar: holds camera A and camera B | 1 |
| `insert-test-coupon.stl` | Small part to test the holes for the inserts | 1 |
| `enclosure-v1-tower.step`, `enclosure-v1-camera-bar.step` | The same parts for a CAD program | - |
| `enclosure-v1-assembly.step` | The two parts with models of the board and the cameras | - |
| `make_enclosure.py` | Python script that makes all the files | - |

The two cameras are on one part. Thus the position of camera B relative to camera A does not change when you remove the bar from the tower.

## Geometry

| Parameter | Value | Name in the script |
| --- | --- | --- |
| Distance between the cameras (baseline) | 200 mm | `BASELINE` |
| Height of the lens centre above the ground | 130 mm | `LENS_HEIGHT` |
| Turn of each camera toward the centre | 9.46 degrees. The two optical axes cross at approximately 0.6 m. | `CONVERGE_DIST` |
| Tilt of each camera | 3 degrees down | `PITCH` |
| Board | Vertical, top edge up. The bottom edge is 8 mm above the ground. | `PCB_BOTTOM_Z` |
| Space behind the board | 8 mm | `PCB_STANDOFF` |
| Size of the assembled frame | 244 mm x 110 mm x 151 mm (width x depth x height) | - |

- Camera A is on the left, seen from the front. This is the side of the connector CAM A (J4). Camera B is on the right.
- For a right-handed player, camera A is then on the side of the target. The camera calibration gives the real position of camera B. No software change is necessary.
- The baseline of 200 mm is the largest value for a bar that most printers can print in one piece. The vision design shows that a larger baseline gives a better horizontal launch angle.
- The turn of the cameras keeps the common view of the two cameras: approximately 0.49 m wide at 0.5 m and 0.61 m wide at 0.7 m (calculated).
- The view of each camera at 0.5 m is from approximately 50 mm below the ground level of the unit to 250 mm above it (calculated).

## Hardware

| Item | Quantity | Use |
| --- | --- | --- |
| Heat-set insert M3 | 8 | 4 in the tower for the board, 4 in the bar |
| Heat-set insert M2 | 8 | 4 for each camera |
| Screw M3 x 6 | 4 | Board to tower. A nylon screw is better at H1, near the antenna. |
| Screw M3 x 8 | 4 | Tower to bar, from the rear |
| Screw M2 x 5 | 8 | Cameras |

The holes of the camera are 2.1 mm in diameter (manual of the camera). An M3 screw does not go through them. Thus the cameras use M2 screws and M2 inserts.
The 3D model of the manufacturer shows holes of 3.0 mm. Measure the holes of your camera. If they are 3.2 mm or larger, change the camera supports to M3.

| Hole for an insert | Diameter in the model | Applicable insert |
| --- | --- | --- |
| M3 | 4.0 mm (`M3_INSERT_HOLE_D`) | Outside diameter 4.5 mm to 4.6 mm |
| M2 | 3.2 mm (`M2_INSERT_HOLE_D`) | Outside diameter 3.5 mm to 3.6 mm |

Print the test coupon first. Install one M3 insert and one M2 insert in it.
If an insert is loose or does not go in, change the diameter in the script and make the files again.

## Print

1. Use PETG or PLA. A matte black material decreases reflections of the strobe.
2. Tower: print it upright, with the base on the print bed. Supports are not necessary. Each support for the board has a rib below it.
3. Camera bar: print it with the flat rear face on the print bed. The camera supports point up. Supports are not necessary.
4. The camera bar is 244 mm long. On a print bed of 220 mm x 220 mm, turn it 45 degrees.
5. Use a layer height of 0.2 mm, 4 perimeters and 20 % infill or more.

## Assemble

1. Install the four M3 inserts in the rear face of the camera bar. Each insert must be level with the face or a little below it.
2. Install the four M3 inserts in the supports of the tower, and the eight M2 inserts in the camera supports. Hold the soldering iron in line with the hole.
3. Put the rear face of the bar on the front face of the tower, at the top. Install four M3 x 8 screws from the rear of the tower.
4. Put the board on its four supports with the top edge up. Install four M3 x 6 screws. Do not tighten them with force.
5. Install each camera with four M2 screws. The side with the STROBE and FSIN holes is up.
6. Connect the cables. The cable of each camera can go to the rear through the opening in the bar.
7. Attach the cables to the slots in the base with cable ties. Thus a pull on a cable does not move the unit.

Two round pads behind the board have no screw. They hold the board when you push the controller board into its sockets.

If the image of a camera is not upright, remove the camera, turn it and install it again. The four holes are in a square.

## Use

- Put the unit on the ground, 0.5 m to 0.7 m from the ball, with the front to the ball.
- Do the camera calibration after you install the cameras, and again each time you loosen a camera screw.
- Rubber feet below the base prevent movement. The base has four holes of 4.5 mm for screws or pins.

## Change the dimensions

1. Open `make_enclosure.py`.
2. Change the values in the section `PARAMETERS`.
3. Run `python3 make_enclosure.py`. The script needs `cadquery`.
4. The script makes the files again and does the checks. A check that fails stops the script.

## Later

- A front cover that keeps the eyes 100 mm from the emitters.
- Seats for the 850 nm filters in the front cover.
- The final positions of the cameras from the camera geometry study (issue #74).
