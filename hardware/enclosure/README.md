# Enclosure, version 1

This folder contains the print files for the first enclosure of FlopShot.
Version 1 is an open frame. It has no front cover.
It holds the timing and strobe board and the two cameras in a fixed position. You put it on the ground.

![The frame with the board and the two cameras](enclosure-v1-front-iso.png)

## Status

No person measured the board.
The owner printed the camera bar of revision 2 and installed the two cameras in it. A camera calibration measured the arrangement of these cameras on 12 December 2026 (section "Measured arrangement").
The dimensions of the board come from the KiCad files of revision N.
The dimensions of the camera come from the drawing in the manual of the Innomaker U20CAM-9281M.
The positions of the cameras come from [the camera geometry study](../../software/docs/camera-geometry-study.md), section 13 (requirements E1 to E4 and E10). The camera bar is revision 2. Revision 1 had a baseline of 200 mm and is not in this folder.
A screw M2 goes through the holes of the camera of the owner and a screw M3 does not (11 December 2026).

**WARNING: THE STROBE GIVES INFRARED RADIATION THAT YOU CANNOT SEE. VERSION 1 HAS NO FRONT COVER. IT DOES NOT KEEP THE EYES OF PERSONS AND ANIMALS 100 MM FROM THE EMITTERS. READ [THE SAFETY DOCUMENT](../../docs/safety.md). DO NOT USE VERSION 1 WHERE CHILDREN OR ANIMALS CAN COME NEAR THE UNIT.**

## Parts

| File | Part | Quantity |
| --- | --- | --- |
| `enclosure-v1-tower.stl` | Tower: base, rear wall and the four supports for the board | 1 |
| `enclosure-v1-camera-bar-r2.stl` | Camera bar, revision 2: holds camera A and camera B | 1 |
| `insert-test-coupon.stl` | Small part to test the holes for the inserts | 1 |
| `enclosure-v1-tower.step`, `enclosure-v1-camera-bar-r2.step` | The same parts for a CAD program | - |
| `enclosure-v1-assembly.step` | The two parts with models of the board and the cameras | - |
| `make_enclosure.py` | Python script that makes all the files | - |

The two cameras are on one part. Thus the position of camera B relative to camera A does not change when you remove the bar from the tower.

## Geometry

| Parameter | Value | Name in the script |
| --- | --- | --- |
| Distance between the optical centres of the cameras (baseline) | 250 mm (E1) | `BASELINE` |
| Optical centre | 10 mm in front of the rear face of the camera board (first value of the study) | `OPTICAL_CENTRE_DEPTH` |
| Height of the optical centres above the ground | 130 mm | `LENS_HEIGHT` |
| Turn of each camera toward the centre | 11.77 degrees. The two optical axes cross 0.60 m in front of the centre of the baseline (E3). | `CONVERGE_DIST` |
| Tilt of each camera | 0 degrees: the cameras are level (E3) | `PITCH` |
| Board | Vertical, top edge up. The bottom edge is 8 mm above the ground. | `PCB_BOTTOM_Z` |
| Space behind the board | 8 mm | `PCB_STANDOFF` |
| Size of the assembled frame | 300 mm x 110 mm x 151 mm (width x depth x height) | - |

- Camera B is on the left, seen from the front. Camera A is on the right. For a right-handed player, camera B is then on the side of the target (E2). The analysis uses the nominal mounting only if camera B is on that side.
- Camera A is then near the connector J5 (CAM B) and camera B near the connector J4 (CAM A). The firmware has a different trigger pin and a different strobe input for each camera. Thus connect camera A to J4 and camera B to J5. The two cables cross behind the tower. Make each cable approximately 300 mm long.
- The study gives a height of 100 mm above the mat (E4). The bar holds the optical centres 130 mm above the ground. This is 100 mm above a mat that is 30 mm thick, when the unit is on the floor.
- If the unit is at the level of the top of the mat, the height is 130 mm. The study gives a pass at 100 mm and a fail at 200 mm for the view of the calibration fixture at 0.5 m. No calculation exists for 130 mm. To change the height, change `LENS_HEIGHT` and the bar.
- The strobe is approximately 100 mm below the baseline. The study used a strobe 50 mm above it (E6, first value).

### Measured arrangement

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
| Heat-set insert M3 | 8 | 4 in the tower for the board, 4 in the bar |
| Heat-set insert M2 | 8 | 4 for each camera |
| Screw M3 x 6 | 4 | Board to tower. A nylon screw is better at H1, near the antenna. |
| Screw M3 x 8 | 4 | Tower to bar, from the rear |
| Screw M2 x 5 | 8 | Cameras |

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
2. Tower: print it upright, with the base on the print bed. Supports are not necessary. Each support for the board has a rib below it.
3. Camera bar: print it with the flat rear face on the print bed. The camera supports point up. Supports are not necessary.
4. The camera bar is 300 mm long and 42 mm wide. On the Bambu Lab P1S (print bed of 256 mm x 256 mm), put it on the diagonal of the print bed (E10). Use the diagonal from the rear left corner to the front right corner: the front left corner has an area where the printer cannot print. With a margin of 5 mm at each edge, 5.9 mm of length stay. Do not use a brim.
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
- The measured size of the camera board and the real place of its optical centre (open item O8 of the study).
- The height of the cameras for the real mat.
